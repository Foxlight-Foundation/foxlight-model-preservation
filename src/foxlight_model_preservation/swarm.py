"""Receive selected files from a public BitTorrent swarm, verified by SHA-256.

Used for Pirate Face and sanitized OpenFace torrents after opt-in (peers
in a public swarm can see this computer's address). One session serves one
save: files are requested as the save needs them, each is checked against its
expected SHA-256 before it is accepted, and the session ends with the save.

Receiving never starts sharing: the session never unchokes a peer (no upload
slots), so this computer downloads from seeders and web seeds without serving
anyone, and nothing is seeded after the save.
"""

from __future__ import annotations

import hashlib
import ipaddress
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from . import safefs
from .models import PreservationError
from .operations import OperationControl
from .pirateface_find import SwarmTorrent
from .storage import CHUNK_SIZE
from .torrent_binding import listen_interfaces, torrent_engine
from .transfer import SourcesExhausted

# Never use a tracker supplied by a catalog, torrent or caller. Only the
# separately authorized provider can enable its own brief lookup.
_PIRATE_TRACKER = "udp://tracker.pirateface.co:6969/announce"
_OPENFACE_TRACKER = "udp://tracker.openface.co:6969/announce"


def _public_peers(engine: Any) -> Any:
    """Keep addresses returned by the public directory off private networks."""
    rules = engine.ip_filter()
    for prefix in (
        "0.0.0.0/8",
        "10.0.0.0/8",
        "100.64.0.0/10",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "172.16.0.0/12",
        "192.0.0.0/24",
        "192.0.2.0/24",
        "192.168.0.0/16",
        "198.18.0.0/15",
        "198.51.100.0/24",
        "203.0.113.0/24",
        "224.0.0.0/3",
        "::/3",
        "4000::/2",
        "8000::/1",
        "2001:db8::/32",
        "2002::/16",
    ):
        network = ipaddress.ip_network(prefix)
        rules.add_rule(str(network.network_address), str(network.broadcast_address), 1)
    return rules


# A swarm that delivers nothing for this long is given up for this file.
STALL_SECONDS = 180
# Allow a disconnected source that lost a piece a short chance to recover
# when another reviewed route can supply this exact file.
CORRUPT_IDLE_SECONDS = 6
# Receive only. No peer is ever unchoked, and the fast extension's
# "allowed fast" pieces (which a choked peer may still request) are off, so
# nothing is uploaded to the swarm.
RECEIVE_ONLY: dict[str, str | int | bool] = {
    "unchoke_slots_limit": 0,
    "allowed_fast_set_size": 0,
}
# libtorrent can report a piece before its bytes reach the file; the check is
# retried briefly after flushing before a mismatch counts.
FLUSH_RETRIES = 10
# How long libtorrent may take to point a file at its destination.
RENAME_SECONDS = 10


def _hash(path: Path, control: OperationControl) -> str:
    value = hashlib.sha256()
    with open(path, "rb") as stream:
        while chunk := stream.read(CHUNK_SIZE):
            control.checkpoint()
            value.update(chunk)
    return value.hexdigest()


def no_unchoke_bypass(session: Any) -> None:
    """Make "never unchoke" hold for every peer class.

    libtorrent always unchokes local-network peers (the "local" peer class
    ignores unchoke slots by default), so a receive-only session clears that
    on every class.
    """
    for name in (
        "global_peer_class_id",
        "tcp_peer_class_id",
        "local_peer_class_id",
    ):
        identifier = getattr(session, name)
        peer_class = dict(session.get_peer_class(identifier))
        if peer_class.get("ignore_unchoke_slots"):
            session.set_peer_class(
                identifier, {**peer_class, "ignore_unchoke_slots": False}
            )


class SwarmReceiver:
    """One download-only session for one torrent, started on first use."""

    def __init__(
        self,
        swarm: SwarmTorrent,
        staging: Path,
        *,
        fingerprints: dict[str, tuple[int, str]] | None = None,
        stall_seconds: float = STALL_SECONDS,
        settings: dict[str, str | int | bool] | None = None,
        peers: tuple[tuple[str, int], ...] = (),
        openface_tracker: Callable[[], bool] | None = None,
        pirate_tracker: Callable[[], bool] | None = None,
        pirate_web_seed: str | None = None,
    ) -> None:
        self.swarm = swarm
        self._fingerprints = fingerprints
        self.staging = staging
        self.stall_seconds = stall_seconds
        self._settings = settings
        self._peers = peers
        self._tracker_allowed = openface_tracker or pirate_tracker
        self._tracker_url = _OPENFACE_TRACKER if openface_tracker else _PIRATE_TRACKER
        self._pirate_web_seed = pirate_web_seed
        self._tracker_until: float | None = None
        self._session: Any = None
        self._handle: Any = None
        # Native indices count padding files too; never the filtered position.
        self._files = {item.path: item for item in swarm.files}

    def has(self, path: str, size: int, sha256: str | None = None) -> bool:
        """Whether this torrent holds the file at that path and size."""
        item = self._files.get(path)
        return (
            item is not None
            and item.size_bytes == size
            and (
                self._fingerprints is None
                or self._fingerprints.get(path) == (size, sha256)
            )
        )

    def _start(self) -> None:
        engine = torrent_engine()
        top = engine.bdecode(self.swarm.data)
        clean = {key: top[key] for key in (b"info", b"piece layers") if key in top}
        seeds = top.get(b"url-list")
        if self._pirate_web_seed:
            expected = self._pirate_web_seed.encode()
            if seeds == expected or (isinstance(seeds, list) and expected in seeds):
                clean[b"url-list"] = [expected]
        native = cast(Any, engine).torrent_info(clean)
        if str(native.info_hashes().v1) != self.swarm.infohash:
            raise PreservationError("pirate_face_torrent_differs")
        safefs.make_dir(self.staging, parents=True, exist_ok=True)
        settings = self._settings
        if settings is None:
            settings = {
                "listen_interfaces": listen_interfaces(
                    "0.0.0.0",  # noqa: S104 - the consented public swarm
                    "[::]",
                ),
                "enable_dht": True,
                "enable_lsd": False,
                "enable_upnp": False,
                "enable_natpmp": False,
                "alert_mask": 0,
            }
        # Between two fetches all wanted pieces can briefly be complete.
        # Dropping the only peer here incurs a reconnect delay per file.
        # Retain it for this repository receiver's lifetime only.
        if len(self._files) > 1:
            settings = {**settings, "close_redundant_connections": False}
        session = cast(Any, engine).session({**settings, **RECEIVE_ONLY})
        # libtorrent always unchokes local-network peers ("local" peer class
        # ignores unchoke slots by default); no class may do so here.
        no_unchoke_bypass(session)
        if self._tracker_allowed is not None or b"url-list" in clean:
            session.set_ip_filter(_public_peers(engine))
        flags = cast(Any, engine).torrent_flags
        handle = session.add_torrent(
            {
                "ti": native,
                "save_path": str(self.staging),
                "flags": flags.default_dont_download | flags.disable_lsd,
            }
        )
        for peer in self._peers:
            handle.connect_peer(peer)
        self._session, self._handle = session, handle

    def _lookup_peers(self) -> None:
        # Start only at the first actual file request. Keep DHT available
        # when no tracker replies. A completed lookup needs no reannounce.
        if self._tracker_allowed is None or not self._tracker_allowed():
            return
        self._tracker_until = time.monotonic() + 12
        self._handle.add_tracker({"url": self._tracker_url, "tier": 0})

    def _finish_lookup(self, *, stop: bool = False) -> None:
        if self._tracker_until is not None and (
            stop
            or time.monotonic() >= self._tracker_until
            or self._tracker_allowed is None
            or not self._tracker_allowed()
            or any(entry.get("verified") for entry in self._handle.trackers())
        ):
            self._handle.replace_trackers([])
            self._tracker_until = None

    def fetch(
        self,
        path: str,
        sha256: str,
        destination: Path,
        control: OperationControl,
        *,
        deadline: float,
        has_backup: Callable[[], bool] | None = None,
    ) -> None:
        """Download one file straight into ``destination`` and check its hash.

        libtorrent writes the file where the save keeps it, so the model is on
        disk once (no staged copy beside it). The session is closed before the
        save hashes every file again while moving it into the signed store.
        """
        item = self._files.get(path)
        if item is None or not self.has(path, item.size_bytes, sha256):
            raise SourcesExhausted("swarm_file_unknown")
        index, size = item.index, item.size_bytes
        control.checkpoint()
        if time.monotonic() >= deadline:
            raise PreservationError("swarm_deadline_exceeded")
        if size == 0:
            # No peer can supply a different digest for an empty companion.
            if sha256 != hashlib.sha256(b"").hexdigest():
                raise PreservationError("swarm_file_mismatch")
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.unlink(missing_ok=True)
            destination.write_bytes(b"")
            return
        destination.parent.mkdir(parents=True, exist_ok=True)
        first_request = self._handle is None
        if first_request:
            self._start()
        handle: Any = self._handle
        # Whatever was there (an origin or mirror attempt) is replaced.
        destination.unlink(missing_ok=True)
        handle.rename_file(index, str(destination))
        renamed_by = time.monotonic() + RENAME_SECONDS
        while handle.torrent_file().files().file_path(index) != str(destination):
            control.checkpoint()
            if time.monotonic() > renamed_by:
                raise SourcesExhausted("swarm_unavailable")
            time.sleep(0.05)
        # The native failure counter spans all files in this session.
        prior_failures = handle.status().total_failed_bytes if has_backup else 0
        handle.file_priority(index, 4)
        if first_request:
            self._lookup_peers()
        handle.resume()
        last, progress_at = -1, time.monotonic()
        while True:
            control.checkpoint()
            self._finish_lookup()
            done = handle.file_progress()[index]
            if done != last:
                control.advance(received=max(0, done - max(last, 0)))
                last, progress_at = done, time.monotonic()
            if done >= size:
                break
            now = time.monotonic()
            if now > deadline:
                raise PreservationError("swarm_deadline_exceeded")
            if now - progress_at > self.stall_seconds:
                raise SourcesExhausted("swarm_unavailable")
            if has_backup is not None and now - progress_at >= CORRUPT_IDLE_SECONDS:
                status = handle.status()
                if status.total_failed_bytes > prior_failures and not status.num_peers:
                    # Looking up the next route can take time. Don't abandon
                    # this one if a peer returned or the download advanced.
                    ready = has_backup()
                    has_backup = None
                    if (
                        ready
                        and not handle.status().num_peers
                        and handle.file_progress()[index] == done
                    ):
                        raise SourcesExhausted("swarm_unavailable")
            time.sleep(0.25)
        self._finish_lookup(stop=True)
        handle.flush_cache()
        for attempt in range(FLUSH_RETRIES):
            if destination.is_file() and _hash(destination, control) == sha256:
                break
            if attempt + 1 == FLUSH_RETRIES:
                destination.unlink(missing_ok=True)
                raise SourcesExhausted("swarm_file_mismatch")
            time.sleep(0.5)
        # Done with this file: pieces it shares with another wanted file go
        # to libtorrent's part file, not into it.
        handle.file_priority(index, 0)

    def close(self) -> None:
        """End the session; nothing keeps seeding after the save."""
        session, handle = self._session, self._handle
        if session is None:
            self._handle = self._tracker_until = None
            return
        try:
            self._finish_lookup(stop=True)
        finally:
            self._session = self._handle = self._tracker_until = None
            try:
                session.remove_torrent(handle)
            finally:
                session.pause()
                del session
