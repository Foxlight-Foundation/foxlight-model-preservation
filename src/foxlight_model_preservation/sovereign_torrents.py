"""Sovereign's own torrents: one per stored file, the same on every computer.

People save different selections of a model (one quantization or another), so
a torrent per saved copy would split every model into many small swarms. A
torrent per file doesn't: it is built from that file alone, by fixed rules, so
everyone who holds the file joins one swarm for it, whatever else they saved.

The rules (they decide the infohash, so changing them splits every swarm):

- the torrent's name is the file's SHA-256 (hex), nothing else, so the same
  bytes give the same torrent whatever the file was called;
- the piece size depends only on the file's size (:func:`piece_length`);
- BitTorrent hybrid v1 + v2 (BEP 52), one file, no padding;
- nothing else enters the info dictionary. Trackers, web seeds, a creator or a
  creation date never do (they would not change the infohash anyway).

Trust never comes from a torrent: a receiver checks every file against a
SHA-256 it already trusts. Building reads the stored file in place through a
link, and sharing maps the torrent onto that same file, so no second copy is
written. Sharing is upload-only: stored files are never written.
"""

from __future__ import annotations

import contextlib
import os
import re
import secrets
import shutil
import tempfile
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol, cast

from . import safefs
from .ledger import TransferBudget
from .models import PreservationError
from .operations import BudgetExceeded, OperationCancelled, OperationControl
from .signing import digest
from .sovereign_listing import (
    LISTING_SALT,
    Listing,
    current_listing,
    dht_keys,
    pointer_value,
    previous_listing,
)
from .storage import object_path
from .torrent_binding import listen_interfaces, torrent_engine
from .transfer import SourcesExhausted

if TYPE_CHECKING:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from .mirror_models import MirrorState
    from .mirror_state import MirrorLedger
    from .pirateface_seed import SeededTorrent

# Where a mirror keeps its built torrents and its sharing session's scratch.
FILES_DIRECTORY = "scratch/native/files"
# With upload totals set, allowance is reserved in steps of at most this, and
# only from what is left; without totals, uploads are charged as they happen.
RESERVE_BYTES = 64 * 1024**2
# The watchdog is cooperative. Native bandwidth grants and queued blocks can
# outlive a rate update, so keep a conservative tail unused under upload totals.
UPLOAD_HEADROOM = 64 * 1024
# How often the upload watchdog checks.
WATCH_SECONDS = 0.2
# Without totals, uploads are charged once this much is owed, or a few seconds
# after the last charge, so an idle or quiet mirror isn't rewriting its ledger.
CHARGE_BYTES = 8 * 1024**2
CHARGE_SECONDS = 5.0
# How often the listing's DHT pointer is stored again (items last ~2 hours).
POINTER_SECONDS = 30 * 60

MIN_PIECE = 256 * 1024
MAX_PIECE = 16 * 1024**2
# Pieces per file the size rule aims for: few enough to keep metadata small.
TARGET_PIECES = 2048
_SHA256 = re.compile(r"[0-9a-f]{64}")


def piece_length(size: int) -> int:
    """The piece size for a file of ``size`` bytes: a power of two from 256 KiB
    to 16 MiB, the smallest that keeps the file within about 2,048 pieces."""
    if size < 0:
        raise PreservationError("file size must not be negative")
    length = MIN_PIECE
    while length < MAX_PIECE and size > length * TARGET_PIECES:
        length *= 2
    return length


def torrent_name(sha256: str) -> str:
    """The torrent's name: the file's SHA-256, so identical bytes always give
    the same torrent (an extension would split ``LICENSE`` from ``LICENSE.txt``)."""
    if not _SHA256.fullmatch(sha256):
        raise PreservationError("a file torrent needs the file's SHA-256")
    return sha256


@dataclass(frozen=True)
class FileTorrent:
    """One file's torrent: its bytes, and the infohashes peers know it by."""

    sha256: str
    size: int
    name: str
    infohash: str  # v1, 40 hex characters (what the DHT and most clients use)
    infohash_v2: str  # 64 hex characters
    data: bytes


def _parse(data: bytes) -> tuple[Any, str, str]:
    engine = cast(Any, torrent_engine())
    info = engine.torrent_info(engine.bdecode(data))
    hashes = info.info_hashes()
    if not hashes.has_v1() or not hashes.has_v2():
        raise PreservationError("a file torrent must be hybrid v1 + v2")
    return info, str(hashes.v1), str(hashes.v2)


def read_torrent(data: bytes, sha256: str, size: int) -> FileTorrent:
    """Check that ``data`` is exactly the torrent these rules give this file."""
    info, v1, v2 = _parse(data)
    files = info.files()
    name = torrent_name(sha256)
    if (
        files.num_files() != 1
        or files.file_size(0) != size
        or info.name() != name
        or info.piece_length() != piece_length(size)
    ):
        raise PreservationError("not this file's torrent")
    return FileTorrent(sha256, size, name, v1, v2, data)


def build_torrent(
    source: Path,
    sha256: str,
    scratch: Path | None = None,
    *,
    control: OperationControl | None = None,
) -> FileTorrent:
    """Build one stored file's torrent by reading it in place.

    A stored object is already named as the torrent says (its SHA-256) and is
    hashed where it is. Any other file is reached through a symbolic link with
    that name, so nothing is copied; the link lives in ``scratch`` (default:
    the system's temporary folder), which must be able to hold symbolic links
    even when the store can't (an exFAT library drive). Reading reports its progress as
    hashed bytes and stops on cancellation.
    """
    active = control or OperationControl()
    size = os.stat(source).st_size
    name = torrent_name(sha256)
    length = piece_length(size)
    engine = cast(Any, torrent_engine())
    files = engine.file_storage()
    files.add_file(name, size)
    creator = engine.create_torrent(files, length)  # default: hybrid v1 + v2
    resolved = source.resolve()
    if resolved.name == name:
        # A stored object is already named by its SHA-256: hash it in place.
        # (Windows lets only privileged accounts create symbolic links.)
        folder, temporary = resolved.parent, None
        if scratch is not None:
            safefs.make_dir(scratch, parents=True, exist_ok=True)
    elif scratch is None:
        folder = temporary = Path(tempfile.mkdtemp(prefix="sovereign-torrent-"))
    else:
        folder = temporary = scratch / ("build-" + secrets.token_hex(8))
        safefs.make_dir(folder, parents=True)
    try:
        if temporary is not None:
            os.symlink(resolved, folder / name)
        stopped: list[BaseException] = []

        def progress(_piece: int) -> None:
            if stopped:
                return
            try:
                active.advance(hashed=length)
            except BaseException as error:  # noqa: BLE001 - re-raised below
                stopped.append(error)
                raise

        engine.set_piece_hashes(creator, str(folder), progress)
        if stopped:
            raise stopped[0]
        active.checkpoint()
        data = bytes(engine.bencode(creator.generate()))
    finally:
        if temporary is not None:
            shutil.rmtree(temporary, ignore_errors=True)
    return read_torrent(data, sha256, size)


class TorrentCache:
    """Built torrents kept by file SHA-256, so each file is read once."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def get(self, sha256: str, size: int) -> FileTorrent | None:
        """The kept torrent for this file, if one was built and still matches."""
        try:
            data = (self.path / (sha256 + ".torrent")).read_bytes()
            return read_torrent(data, sha256, size)
        except (FileNotFoundError, PreservationError, RuntimeError, ValueError):
            return None

    def put(self, torrent: FileTorrent) -> None:
        """Keep a built torrent (written whole, then renamed into place)."""
        safefs.make_dir(self.path, parents=True, exist_ok=True)
        pending = self.path / (torrent.sha256 + ".torrent." + secrets.token_hex(4))
        pending.write_bytes(torrent.data)
        os.replace(pending, self.path / (torrent.sha256 + ".torrent"))


class FileSharer:
    """One upload-only BitTorrent session sharing stored files.

    Each torrent is mapped onto the stored file itself and added in seed and
    upload mode: libtorrent checks a piece the first time a peer asks for it,
    and never writes. ``open_router`` lets libtorrent ask the home router to
    forward its port (the owner's sharing choice). ``upload_rate`` is bytes
    per second; 0 means no limit (the default).
    """

    def __init__(
        self,
        home: Path,
        *,
        open_router: bool,
        upload_rate: int = 0,
        settings: dict[str, str | int | bool] | None = None,
    ) -> None:
        if upload_rate < 0:
            raise PreservationError("upload rate must not be negative")
        engine = cast(Any, torrent_engine())
        self._engine = engine
        self._home = home
        safefs.make_dir(home, parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._handles: dict[str, Any] = {}
        # Pirate Face torrents in this same session: infohash -> (handle, complete).
        self._pirate_face: dict[str, tuple[Any, bool]] = {}
        self._pirate_face_mappings: dict[str, tuple[tuple[int, str], ...]] = {}
        self._repository_profiles: dict[str, tuple[str, str]] = {}
        self._repository_providers: dict[str, frozenset[str]] = {}
        # This computer's own signed listing, shared beside its files.
        self._listings: dict[str, Any] = {}
        self._current: str | None = None
        # Payload bytes uploaded by files no longer shared in this session.
        self._earlier = 0
        self.session = engine.session(
            {
                "listen_interfaces": listen_interfaces(
                    "0.0.0.0",  # noqa: S104 - the consented public swarm
                    "[::]",
                ),
                "enable_dht": True,
                "enable_lsd": False,
                "enable_upnp": open_router,
                "enable_natpmp": open_router,
                "alert_mask": 0,
                **(settings or {}),
                "upload_rate_limit": upload_rate,
                # Upload mode forbids model acquisition. Peer requests and
                # acknowledgements must still arrive without a one-byte/s
                # throttle when all addresses join the global rate class.
                "download_rate_limit": 0,
            }
        )
        # Local peers otherwise bypass the global bandwidth class, so the
        # owner's one shared upload allowance would not apply on a LAN.
        peers = engine.ip_filter()
        mask = 1 << self.session.global_peer_class_id
        peers.add_rule("0.0.0.0", "255.255.255.255", mask)  # noqa: S104 - IP filter
        peers.add_rule("::", "ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff", mask)
        self.session.set_peer_class_filter(peers)

    def port(self) -> int:
        """The listening port, for status and tests."""
        with self._lock:
            return int(self.session.listen_port())

    def share(self, torrent: FileTorrent, stored: Path) -> None:
        """Share ``stored`` (the file itself) as ``torrent``; already shared is fine."""
        with self._lock:
            if torrent.sha256 in self._handles:
                return
            info, _v1, _v2 = _parse(torrent.data)
            flags = self._engine.torrent_flags
            self._handles[torrent.sha256] = self.session.add_torrent(
                {
                    "ti": info,
                    "save_path": str(self._home),
                    "renamed_files": {0: str(stored.resolve())},
                    "flags": flags.upload_mode | flags.seed_mode,
                }
            )

    def stop(self, sha256: str) -> None:
        """Stop sharing one file; its stored bytes are untouched."""
        with self._lock:
            handle = self._handles.pop(sha256, None)
            if handle is not None:
                self._remove(handle)

    def shared(self) -> frozenset[str]:
        """SHA-256s of the files this session shares."""
        with self._lock:
            return frozenset(self._handles)

    def share_listing(
        self, listing: Listing | None, previous: Listing | None = None
    ) -> None:
        """Share this listing generation, and the one it replaced while it is
        kept (readers that found the older pointer finish fetching it); stop
        sharing any other. ``None`` shares none."""
        wanted = {
            item.infohash_v2: item
            for item in (listing, previous if listing is not None else None)
            if item is not None
        }
        with self._lock:
            for v2 in [v2 for v2 in self._listings if v2 not in wanted]:
                handle = self._listings.pop(v2)
                self._remove(handle)
            for v2, item in wanted.items():
                if v2 in self._listings:
                    continue
                info, _v1, _v2 = _parse(item.data)
                flags = self._engine.torrent_flags
                self._listings[v2] = self.session.add_torrent(
                    {
                        "ti": info,
                        "save_path": str(item.folder),
                        "flags": flags.upload_mode | flags.seed_mode,
                    }
                )
            self._current = listing.infohash_v2 if listing is not None else None

    def put_pointer(
        self, secret: bytes, public: bytes, salt: bytes, value: bytes
    ) -> bool:
        """Store a signed mutable DHT item (BEP 44) from this session.

        False while the session's DHT hasn't started: libtorrent silently
        drops requests made before then, so the caller asks again later.
        """
        with self._lock:
            if not self.session.is_dht_running():
                return False
            self.session.dht_put_mutable_item(secret, public, value, salt)
            return True

    def listing(self) -> str | None:
        """The v2 infohash of the current listing this session shares, if any."""
        with self._lock:
            return self._current

    def listings(self) -> frozenset[str]:
        """Every listing generation this session shares (current and previous)."""
        with self._lock:
            return frozenset(self._listings)

    def share_pirate_face(
        self,
        infohash: str,
        data: bytes,
        mapping: Iterable[tuple[int, Path]],
        *,
        complete: bool,
        verified: bool,
        upload_rate: int = 0,
    ) -> None:
        """Keep the released Pirate Face entry point on the common upload owner."""
        self.share_repository(
            infohash,
            data,
            mapping,
            complete=complete,
            verified=verified,
            upload_rate=upload_rate,
            providers=frozenset({"pirateface"}),
        )

    def share_repository(
        self,
        infohash: str,
        data: bytes,
        mapping: Iterable[tuple[int, Path]],
        *,
        complete: bool,
        verified: bool,
        upload_rate: int = 0,
        providers: frozenset[str] = frozenset({"pirateface"}),
    ) -> None:
        """Share one repository torrent for its currently authorized providers.

        Maps only held files onto stored objects via ``renamed_files``; missing
        files stay unmapped with ``default_dont_download`` and are never written.
        ``upload_rate`` is a per-torrent cap in bytes per second (0 = uncapped).
        """
        if not providers or not providers <= {"pirateface", "openface"}:
            raise PreservationError("repository_provider_invalid")
        if upload_rate < 0:
            raise PreservationError("upload rate must not be negative")
        resolved = tuple((index, str(path.resolve())) for index, path in mapping)
        if not resolved:
            raise PreservationError("pirate_face_mapping_invalid")
        limit = upload_rate if upload_rate > 0 else -1
        top = self._engine.bdecode(data)
        native = self._engine.torrent_info(top)
        if str(native.info_hashes().v1) != infohash:
            raise PreservationError("pirate_face_torrent_differs")
        profile = (
            digest(bytes(self._engine.bencode(top[b"info"]))),
            digest(
                bytes(
                    self._engine.bencode(
                        {
                            key: top[key]
                            for key in (
                                b"announce",
                                b"announce-list",
                                b"url-list",
                                b"httpseeds",
                                b"nodes",
                            )
                            if key in top
                        }
                    )
                )
            ),
        )
        with self._lock:
            existing = self._pirate_face.get(infohash)
            if (
                existing is not None
                and self._pirate_face_mappings.get(infohash) == resolved
                and self._repository_profiles.get(infohash) == profile
            ):
                self._repository_providers[infohash] = providers
                existing[0].set_upload_limit(limit)
                return
            if existing is not None:
                self.stop_pirate_face(infohash)
            flags = self._engine.torrent_flags
            mode = (
                flags.upload_mode | (flags.seed_mode if verified else 0)
                if complete
                else flags.upload_mode | flags.default_dont_download
            )
            pf_home = self._home / "pirateface"
            safefs.make_dir(pf_home, parents=True, exist_ok=True)
            handle = self.session.add_torrent(
                {
                    "ti": native,
                    "save_path": str(pf_home),
                    "renamed_files": dict(resolved),
                    "flags": mode,
                }
            )
            handle.set_upload_limit(limit)
            self._pirate_face[infohash] = (handle, complete)
            self._pirate_face_mappings[infohash] = resolved
            self._repository_profiles[infohash] = profile
            self._repository_providers[infohash] = providers

    def stop_pirate_face(self, infohash: str) -> None:
        """Stop sharing one Pirate Face torrent; stored objects are untouched."""
        with self._lock:
            entry = self._pirate_face.pop(infohash, None)
            self._pirate_face_mappings.pop(infohash, None)
            self._repository_profiles.pop(infohash, None)
            self._repository_providers.pop(infohash, None)
            if entry is not None:
                handle, _complete = entry
                self._remove(handle)

    def pirate_face_shared(self) -> frozenset[str]:
        """Infohashes of Pirate Face torrents currently in this session."""
        with self._lock:
            return frozenset(
                key
                for key, providers in self._repository_providers.items()
                if "pirateface" in providers
            )

    def repository_shared(self, provider: str | None = None) -> frozenset[str]:
        """Count each native torrent once, optionally filtered by provider."""
        with self._lock:
            return frozenset(
                key
                for key, providers in self._repository_providers.items()
                if provider is None or provider in providers
            )

    def repository_providers(self, infohash: str, providers: frozenset[str]) -> None:
        """Narrow live attribution after a provider withdrawal with identical bytes."""
        with self._lock:
            if infohash in self._repository_providers:
                self._repository_providers[infohash] = providers

    def stop_repository(self, infohash: str) -> None:
        """Remove one native repository handle after its last allowed mapping ends."""
        self.stop_pirate_face(infohash)

    def pirate_face_check(self, infohash: str) -> tuple[bool, bool, bool, int]:
        """Return ``(checking, ready, errored, num_pieces)`` for a Pirate Face item."""
        with self._lock:
            entry = self._pirate_face.get(infohash)
            if entry is None:
                return False, False, False, 0
            handle, complete = entry
            status = handle.status()
            checking_states = {
                self._engine.torrent_status.checking_files,
                self._engine.torrent_status.checking_resume_data,
            }
            checking = status.state in checking_states
            errored = bool(status.errc.value())
            pieces = int(status.num_pieces)
            ready = (
                not checking
                and not errored
                and (bool(status.is_seeding) if complete else pieces > 0)
            )
            return checking, ready, errored, pieces

    def active_peers(self) -> int:
        """Number of currently connected peers across all shared torrents."""
        with self._lock:
            return sum(int(handle.status().num_peers) for handle in self._all())

    def _all(self) -> list[Any]:
        return [
            *self._handles.values(),
            *(handle for handle, _complete in self._pirate_face.values()),
            *self._listings.values(),
        ]

    def uploaded(self) -> int:
        """Payload charged since start, including interrupted socket writes."""
        with self._lock:
            return self._earlier + sum(
                int(handle.status().total_payload_upload) for handle in self._all()
            )

    def set_upload_rate(self, rate: int) -> None:
        """Bytes per second; 0 means no limit."""
        with self._lock:
            self.session.apply_settings({"upload_rate_limit": max(0, rate)})

    @staticmethod
    def _issued(handle: Any) -> int:
        """Bound writes issued to the socket but absent from the payload counter."""
        # libtorrent 2.0.14 skips on_sent when a disconnect wins the write
        # callback. Only cover an actual network write, never the whole queue
        # or a peer still waiting for bandwidth. A write cannot exceed either
        # the occupied buffer or its current grant.
        status = handle.status()
        if not status.num_peers:
            return 0
        issued = sum(
            min(int(peer.used_send_buffer), int(peer.send_quota))
            for peer in handle.get_peer_info()
            if peer.write_state & peer.bw_network
            and (peer.total_upload or peer.upload_queue_length)
        )
        return int(status.total_payload_upload) + issued if issued else 0

    def _remove(self, handle: Any) -> None:
        """Reconcile a single withdrawal before invalidating its counters."""
        issued = 0
        with contextlib.suppress(RuntimeError):
            issued = self._issued(handle)
        handle.pause()
        self._earlier += max(issued, int(handle.status().total_payload_upload))
        self.session.remove_torrent(handle)

    def pause(self) -> None:
        """Stop uploading and retain only the uncovered part of issued writes."""
        with self._lock:
            pending: list[tuple[Any, int]] = []
            try:
                # Keep withdrawal prompt even with thousands of idle files.
                deadline = time.monotonic() + WATCH_SECONDS / 4
                for handle in self._all():
                    if time.monotonic() >= deadline:
                        break
                    if issued := self._issued(handle):
                        pending.append((handle, issued))
            except RuntimeError:
                # A diagnostic failure must never prevent revocation.
                pass
            finally:
                self.session.pause()
            for handle, issued in pending:
                self._earlier += max(
                    0, issued - int(handle.status().total_payload_upload)
                )

    def resume(self) -> None:
        """Upload again."""
        with self._lock:
            self.session.resume()

    def connect(self, peer: tuple[str, int]) -> None:
        """Connect every shared file to a known peer (a lab network, or tests)."""
        with self._lock:
            for handle in self._all():
                handle.connect_peer(peer)

    def close(self) -> None:
        """Stop sharing everything now, not when this object is collected."""
        with self._lock:
            self.pause()
            for handle in self._all():
                # status() runs after the pause on the native thread. Retain
                # its final counter before removal invalidates the handle.
                self._earlier += int(handle.status().total_payload_upload)
                self.session.remove_torrent(handle)
            self._handles.clear()
            self._pirate_face.clear()
            self._pirate_face_mappings.clear()
            self._repository_profiles.clear()
            self._repository_providers.clear()
            self._listings.clear()
            self._current = None


def held_files(store: Path, manifest: str) -> tuple[tuple[str, int, str], ...]:
    """Every file of one held copy: (SHA-256, size, path), from its manifest."""
    from .mirror_holdings import held_manifest

    document = held_manifest(store, manifest)
    if document is None:
        return ()
    return tuple(
        (file.sha256, file.size, file.path)
        for member in document.members
        for file in member.files
    )


def listed(ledger: MirrorLedger, held: Iterable[str]) -> list[SeededTorrent]:
    """The Sovereign torrents a mirror shares, for its signed torrents list.

    A copy is listed once every one of its files has a built torrent, one entry
    per file. Nothing is listed while per-file sharing is off.
    """
    from .pirateface_seed import SeededTorrent

    policy = ledger.read().native_policy
    if policy is None or not policy.file_torrents:
        return []
    cache = TorrentCache(ledger.path / FILES_DIRECTORY / "torrents")
    store = ledger.path / "store"
    entries: list[SeededTorrent] = []
    for manifest in sorted(held):
        files = held_files(store, manifest)
        built = [cache.get(sha256, size) for sha256, size, _path in files]
        if files and all(built):
            entries.extend(
                SeededTorrent(
                    manifest=manifest,
                    infohash=torrent.infohash,
                    source="sovereign",
                    object=torrent.sha256,
                )
                for torrent in built
                if torrent is not None
            )
    return entries


class FileSharing:
    """Keep one mirror's per-file sharing in step with what it may serve.

    Each tick: work out every file of every copy it may serve, share the ones
    whose torrent is built, stop the rest, and build one missing torrent at a
    time in the background (reading the stored file once). Upload is reserved
    from the mirror's egress allowance in steps ahead of what is sent; when the
    owner's daily or monthly total is reached, sharing pauses until it frees.
    The controller supplies its run authorization check so the watchdog can
    enforce expiry between ticks, including while spending reserved credit.
    """

    def __init__(
        self,
        ledger: MirrorLedger,
        *,
        authorized: Callable[[MirrorState], bool] | None = None,
        settings: dict[str, str | int | bool] | None = None,
        listing_key: Callable[[], Ed25519PrivateKey] | None = None,
    ) -> None:
        self.ledger = ledger
        self._authorized = authorized
        self.listing_key = listing_key
        # The listing the DHT pointer last named, and when it was stored.
        self._pointed: tuple[str, float] | None = None
        self.settings = settings
        self.home = ledger.path / FILES_DIRECTORY
        self.cache = TorrentCache(self.home / "torrents")
        self.sharer: FileSharer | None = None
        self.paused = False
        # Set when the BitTorrent component can't start: sharing stays off,
        # and the mirror's other transports carry on.
        self.unavailable = False
        self.failed: dict[str, str] = {}
        self._charged = 0
        # The accounting day and month the outstanding credit belongs to.
        self._period: tuple[str, str] | None = None
        self._charged_at = float("-inf")
        self._router = False
        self._build: threading.Thread | None = None
        self._control = OperationControl()
        self._watch: threading.Thread | None = None
        self._watching = threading.Event()
        from .repository_sharing import RepositorySharing

        self.repositories = RepositorySharing(ledger, self._owned_objects)
        # Immutable manifest digest -> object digests owned by that manifest.
        self._manifest_objects: dict[str, frozenset[str]] = {}

    def tick(self, state: MirrorState, allowed: Callable[[str], bool]) -> None:
        """Bring sharing in line with the policy and the copies it may serve."""
        policy = state.native_policy
        if (
            policy is None
            or not (policy.file_torrents or policy.pirate_face or policy.openface)
            or (self._authorized is not None and not self._authorized(state))
        ):
            self.stop()
            return
        store = self.ledger.path / "store"
        if self.sharer is not None and self._router != policy.map_ports:
            self.stop()  # the router choice changed: start a fresh session
        if self.sharer is None:
            if self.unavailable:
                return
            try:
                self.sharer = FileSharer(
                    self.home / "session",
                    open_router=policy.map_ports,
                    settings=self.settings,
                )
            except (PreservationError, OSError, RuntimeError):
                self.unavailable = True
                return
            self._router = policy.map_ports
            self._charged = 0
            # No handles can upload before the watchdog checks the current
            # grant and installs the rate for the first reservation.
            self.sharer.pause()
            self.paused = True
            self._watching.set()
            self._watch = threading.Thread(target=self._watchdog, daemon=True)
            self._watch.start()
        sharer = self.sharer
        if policy.file_torrents:
            wanted: dict[str, int] = {}
            for manifest in sorted(state.models):
                if allowed(manifest):
                    for sha256, size, _path in held_files(store, manifest):
                        wanted.setdefault(sha256, size)
            for sha256 in sharer.shared() - wanted.keys():
                sharer.stop(sha256)
            missing: list[str] = []
            shared = sharer.shared()  # once per tick, not once per file
            for sha256, size in wanted.items():
                if sha256 in shared or sha256 in self.failed:
                    continue
                torrent = self.cache.get(sha256, size)
                if torrent is not None:
                    sharer.share(torrent, store / object_path(sha256))
                else:
                    missing.append(sha256)
            # The signed listing the owner's app published in this mirror's root,
            # and its signed pointer in the DHT this session already takes part in.
            listing = current_listing(self.ledger.path)
            sharer.share_listing(listing, previous_listing(self.ledger.path))
            self._point(sharer, listing)
            if missing and (self._build is None or not self._build.is_alive()):
                sha256 = missing[0]
                self._build = threading.Thread(
                    target=self._make,
                    args=(store / object_path(sha256), sha256),
                    daemon=True,
                )
                self._build.start()
        else:
            for sha256 in sharer.shared():
                sharer.stop(sha256)
            sharer.share_listing(None)
        self.repositories.tick(sharer, state, allowed)

    def _owned_objects(self, store: Path, manifest: str) -> frozenset[str]:
        """Return object digests owned by ``manifest`` (manifests are immutable)."""
        owned = self._manifest_objects.get(manifest)
        if owned is None:
            owned = frozenset(
                sha256 for sha256, _size, _path in held_files(store, manifest)
            )
            if owned:
                self._manifest_objects[manifest] = owned
        return owned

    def _point(self, sharer: FileSharer, listing: Listing | None) -> None:
        """Store the DHT pointer to the current listing: when it changes, and
        again before stored items lapse (they last about two hours)."""
        if listing is None or self.listing_key is None:
            return
        now = time.monotonic()
        if self._pointed is not None and (
            self._pointed[0] == listing.infohash_v2
            and now - self._pointed[1] < POINTER_SECONDS
        ):
            return
        try:
            secret, public = dht_keys(self.listing_key())
            if not sharer.put_pointer(
                secret, public, LISTING_SALT, pointer_value(listing.infohash_v2)
            ):
                return  # the DHT is still starting: try again next tick
        except (PreservationError, OSError, RuntimeError, ValueError):
            return
        self._pointed = (listing.infohash_v2, now)

    def _watchdog(self) -> None:
        while self._watching.is_set():
            sharer = self.sharer
            if sharer is not None:
                try:
                    self.spend(sharer)
                except (ValueError, OSError, RuntimeError):
                    # A failed ledger read or reservation leaves no current
                    # evidence that uploading may continue. Retry while paused.
                    self._pause(sharer)
            time.sleep(WATCH_SECONDS)

    def _can_upload(self, state: MirrorState, now: int | None) -> bool:
        return _serving(state, now) and (
            self._authorized is None or self._authorized(state)
        )

    def spend(self, sharer: FileSharer, now: int | None = None) -> None:
        """Charge uploads to the mirror's allowance, within its limits.

        Without upload totals, what was sent is charged as it happens and the
        rate is never limited. With totals, allowance is reserved from what is
        left, in small steps. Rate updates leave room for queued native blocks;
        the final small tail stays reserved but unused. This is a cooperative
        payload bound, not a hard packet or operating-system traffic meter.
        Serving hours and a paused mirror pause sharing too.
        """
        uploaded = sharer.uploaded()
        state = self.ledger.read()
        if not self.repositories.prune(sharer, state):
            self._pause(sharer)
            return
        if not self._can_upload(state, now):
            # A prior reservation never extends the owner's grant.
            self._pause(sharer)
            return
        period = _period(now)
        if period != self._period:
            # Credit reserved in an earlier day or month was charged there; it
            # never carries over on top of the new period's allowance.
            self._charged = min(self._charged, uploaded)
            self._period = period
        left = _allowance_left(state, now)
        if left is None:
            owed = max(0, uploaded - self._charged)
            if owed >= CHARGE_BYTES or (
                owed > 0 and time.monotonic() - self._charged_at >= CHARGE_SECONDS
            ):
                if not self.ledger.reserve(owed, now=now, authorized=self._authorized):
                    self._pause(sharer)
                    return
                self._charged += owed
                self._charged_at = time.monotonic()
            self._apply_rate(sharer, 0, now)
            return
        credit = self._charged - uploaded
        if credit < RESERVE_BYTES // 4 and left > 0:
            step = min(RESERVE_BYTES, left)
            if not self.ledger.reserve(step, now=now, authorized=self._authorized):
                self._pause(sharer)
                return
            self._charged += step
            credit += step
        if credit <= UPLOAD_HEADROOM:
            self._pause(sharer)
            return
        # A block can already have bandwidth granted when the next update
        # arrives. Do not spend the tail by rounding a tiny credit up forever.
        self._apply_rate(sharer, max(1024, (credit - UPLOAD_HEADROOM) // 2), now)

    def _pause(self, sharer: FileSharer) -> None:
        if not self.paused:
            sharer.pause()
            self.paused = True

    def _apply_rate(self, sharer: FileSharer, rate: int, now: int | None) -> None:
        sharer.set_upload_rate(rate)
        # A durable reservation can finish after the grant has changed.
        # Recheck before activating a new or previously paused session.
        if self.paused and self._can_upload(self.ledger.read(), now):
            sharer.resume()
            self.paused = False

    def _make(self, stored: Path, sha256: str) -> None:
        try:
            self.cache.put(build_torrent(stored, sha256, control=self._control))
        except OperationCancelled:
            pass
        except (PreservationError, OSError, RuntimeError, ValueError) as error:
            # One unreadable file never stops the others; it isn't retried
            # until the mirror restarts.
            self.failed[sha256] = type(error).__name__

    def status(self) -> dict[str, int | bool]:
        """Count shared files, Pirate Face torrents, connected peers and pause state."""
        return {
            "unavailable": self.unavailable,
            "files": len(self.sharer.shared()) if self.sharer else 0,
            "pirate_face": len(self.sharer.pirate_face_shared()) if self.sharer else 0,
            "openface": len(self.sharer.repository_shared("openface"))
            if self.sharer
            else 0,
            "peers": self.sharer.active_peers() if self.sharer else 0,
            "listing": bool(self.sharer and self.sharer.listing()),
            "uploaded_bytes": self.sharer.uploaded() if self.sharer else 0,
            "paused": self.paused,
        }

    def stop(self) -> None:
        """Stop sharing (the stored files and built torrents are kept)."""
        self._watching.clear()
        if self._watch is not None:
            self._watch.join(timeout=5)
            self._watch = None
        if self.sharer is not None:
            sharer = self.sharer
            sharer.close()  # nothing more goes out
            # Bytes already sent but not yet charged (uncapped sharing charges
            # in batches) are recorded, even when serving was just revoked.
            owed = sharer.uploaded() - self._charged
            if owed > 0:
                with contextlib.suppress(PreservationError, OSError, ValueError):
                    self.ledger.record_sent(owed)
            self._charged = 0
            self.sharer = None

    def close(self) -> None:
        """Stop sharing and any torrent being built."""
        self._control.cancel()
        if self._build is not None:
            self._build.join(timeout=30)
        self.stop()


def _serving(state: MirrorState, now: int | None = None) -> bool:
    """Whether the mirror may upload now, read without writing anything."""
    from .mirror_state import serving_hour

    instant = int(time.time()) if now is None else now
    moment = datetime.fromtimestamp(instant, UTC)
    return bool(
        not state.paused
        and not state.left
        and instant >= state.clock_floor
        and serving_hour(state, moment.hour)
    )


def _period(now: int | None = None) -> tuple[str, str]:
    """The ledger's accounting day and month for ``now`` (UTC)."""
    moment = datetime.fromtimestamp(int(time.time()) if now is None else now, UTC)
    return moment.strftime("%Y-%m-%d"), moment.strftime("%Y-%m")


def _allowance_left(state: MirrorState, now: int | None = None) -> int | None:
    """Upload bytes the mirror may still send today and this month; None if
    no total is set. Mirrors the ledger's own day and month rollover."""
    if state.egress_daily is None and state.egress_monthly is None:
        return None
    instant = int(time.time()) if now is None else now
    moment = datetime.fromtimestamp(instant, UTC)
    day, month = moment.strftime("%Y-%m-%d"), moment.strftime("%Y-%m")
    used_day = state.egress_day_used if day == state.day else 0
    used_month = state.egress_month_used if month == state.month else 0
    limits = [
        limit - used
        for limit, used in (
            (state.egress_daily, used_day),
            (state.egress_monthly, used_month),
        )
        if limit is not None
    ]
    return max(0, min(limits))


class FileSwarmReceiver:
    """Receive files through their Sovereign torrents; download only.

    Each file is fetched as a magnet from the infohash a signed listing named.
    Its metadata comes from peers and must be exactly what the rules give that
    file (named by its SHA-256, its size, its piece size, hybrid v1 + v2)
    before anything downloads; the file is then written straight to its
    destination and its SHA-256 checked, as for every save. Nothing is shared
    back: receiving never starts sharing.
    """

    def __init__(
        self,
        files: dict[str, tuple[str, int]],
        staging: Path,
        *,
        stall_seconds: float = 180,
        settings: dict[str, str | int | bool] | None = None,
        peers: tuple[tuple[str, int], ...] = (),
    ) -> None:
        self._files = files  # SHA-256 -> (infohash, size)
        self.staging = staging
        self.stall_seconds = stall_seconds
        self._settings = settings
        self._peers = peers
        self._session: Any = None

    def has(self, path: str, size: int, sha256: str | None = None) -> bool:
        """Whether a listed torrent carries this file (by SHA-256) at this size."""
        known = self._files.get(sha256 or "")
        return known is not None and known[1] == size

    def _start(self) -> Any:
        from .swarm import RECEIVE_ONLY, no_unchoke_bypass

        engine = cast(Any, torrent_engine())
        safefs.make_dir(self.staging, parents=True, exist_ok=True)
        self._session = engine.session(
            {
                "listen_interfaces": listen_interfaces(
                    "0.0.0.0",  # noqa: S104 - the consented public swarm
                    "[::]",
                ),
                "enable_dht": True,
                "enable_lsd": False,
                "enable_upnp": False,
                "enable_natpmp": False,
                "alert_mask": 0,
                **(self._settings or {}),
                **RECEIVE_ONLY,
            }
        )
        # Receiving never shares, local-network peers included.
        no_unchoke_bypass(self._session)
        return engine

    def fetch(
        self,
        path: str,
        sha256: str,
        destination: Path,
        control: OperationControl,
        *,
        deadline: float,
    ) -> None:
        """Download one file to ``destination`` and check its SHA-256."""
        import hashlib

        known = self._files.get(sha256)
        if known is None:
            raise SourcesExhausted("swarm_file_unknown")
        infohash, size = known
        engine = cast(Any, torrent_engine())
        if self._session is None:
            engine = self._start()
        session = cast(Any, self._session)
        params = engine.parse_magnet_uri("magnet:?xt=urn:btih:" + infohash)
        params.save_path = str(self.staging)
        # Nothing downloads until the metadata is checked and the file points
        # at its destination.
        params.flags |= engine.torrent_flags.default_dont_download
        handle = session.add_torrent(params)
        try:
            for peer in self._peers:
                handle.connect_peer(peer)
            self._wait(lambda: handle.status().has_metadata, control, deadline)
            info = handle.torrent_file()
            files = info.files()
            hashes = info.info_hashes()
            if (
                files.num_files() != 1
                or files.file_size(0) != size
                or info.name() != torrent_name(sha256)
                or info.piece_length() != piece_length(size)
                or not hashes.has_v2()
            ):
                raise SourcesExhausted("swarm_file_mismatch")
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.unlink(missing_ok=True)
            handle.rename_file(0, str(destination))
            self._wait(
                lambda: handle.torrent_file().files().file_path(0) == str(destination),
                control,
                deadline,
            )
            handle.file_priority(0, 4)
            handle.resume()
            done = 0

            def progressed() -> bool:
                nonlocal done
                now = int(handle.file_progress()[0])
                if now > done:
                    control.advance(received=now - done)
                    done = now
                return now >= size

            self._wait(progressed, control, deadline, moving=lambda: done)
            handle.flush_cache()
            for _attempt in range(10):
                if destination.is_file():
                    digest = hashlib.sha256()
                    with destination.open("rb") as stream:
                        while chunk := stream.read(1024 * 1024):
                            control.checkpoint()
                            digest.update(chunk)
                    if digest.hexdigest() == sha256:
                        return
                time.sleep(0.5)
            destination.unlink(missing_ok=True)
            raise SourcesExhausted("swarm_file_mismatch")
        finally:
            session.remove_torrent(handle)

    def _wait(
        self,
        ready: Callable[[], bool],
        control: OperationControl,
        deadline: float,
        *,
        moving: Callable[[], int] | None = None,
    ) -> None:
        """Wait for ``ready``; give up past the deadline or when nothing moves."""
        last, moved_at = -1, time.monotonic()
        while not ready():
            control.checkpoint()
            now = time.monotonic()
            if now > deadline:
                raise PreservationError("swarm_deadline_exceeded")
            current = moving() if moving is not None else -1
            if current != last:
                last, moved_at = current, now
            if now - moved_at > self.stall_seconds:
                raise SourcesExhausted("swarm_unavailable")
            time.sleep(0.1)

    def close(self) -> None:
        """End the session; nothing keeps running after the save."""
        if self._session is not None:
            self._session.pause()
            self._session = None


class SwarmSource(Protocol):
    """One receive-only source with a local inventory and a verified fetch."""

    def has(self, path: str, size: int, sha256: str | None = None) -> bool:
        """Check the reviewed file against this source's available metadata."""
        ...

    def fetch(
        self,
        path: str,
        sha256: str,
        destination: Path,
        control: OperationControl,
        *,
        deadline: float,
    ) -> None:
        """Verify the file or signal a retryable miss with SourcesExhausted."""
        ...

    def close(self) -> None:
        """Stop any work still owned by this source."""
        ...


@dataclass
class SwarmRoute:
    """A reviewed transport hint. Only a matching, permitted file may open it."""

    provider: Literal["sovereign", "pirateface", "openface"]
    allowed: Callable[[], bool]
    # Repository torrents must not be tried for a different companion member.
    # Object torrents are addressed by digest and length across all members.
    origin: tuple[str, str] | None = None
    receiver: SwarmSource | None = None
    lookup: Callable[[float], SwarmSource | None] | None = None

    def eligible(
        self, path: str, size: int, sha256: str, origin: tuple[str, str] | None
    ) -> bool:
        """Require a matching local inventory or a pending lookup for this origin."""
        if self.origin is not None and self.origin != origin:
            return False
        if self.lookup is None and (
            self.receiver is None or not self.receiver.has(path, size, sha256)
        ):
            return False
        return self.allowed()

    def resolve(self, deadline: float) -> SwarmSource | None:
        """Look up a permitted candidate at most once per save, including misses."""
        if self.lookup is not None:
            self.receiver = self.lookup(deadline)
            self.lookup = None
        return self.receiver

    def close(self) -> None:
        """Stop the receiver and release the cached inventory."""
        if self.receiver is not None:
            self.receiver.close()
            self.receiver = None
        self.lookup = None


class SwarmSources:
    """Try reviewed receive-only sources under the same deadline and allowance."""

    def __init__(self, receivers: Iterable[SwarmSource | SwarmRoute]) -> None:
        self._receivers = tuple(receivers)
        self.supplied: dict[str, int] = {}

    def has(
        self,
        path: str,
        size: int,
        sha256: str,
        *,
        origin: tuple[str, str] | None = None,
    ) -> bool:
        """Whether any source can be tried, without fetching remote metadata."""
        return any(
            item.eligible(path, size, sha256, origin)
            if isinstance(item, SwarmRoute)
            else item.has(path, size, sha256)
            for item in self._receivers
        )

    def fetch(
        self,
        path: str,
        sha256: str,
        destination: Path,
        control: OperationControl,
        *,
        size: int,
        deadline: float,
        origin: tuple[str, str] | None = None,
        budget: TransferBudget | None = None,
        before_transfer: Callable[[], None] | None = None,
    ) -> None:
        """Check each offer against the selection. Only a source miss can retry."""

        def checkpoint() -> None:
            control.checkpoint()
            if time.monotonic() >= deadline:
                raise PreservationError("swarm_deadline_exceeded")

        def has_backup(start: int) -> bool:
            # Look up metadata only after a failed piece and a stall. Do not
            # start another transfer, spend its allowance or skip consent.
            checkpoint()
            if budget is not None and size > budget.remaining:
                return False
            for other in self._receivers[start:]:
                if not isinstance(other, SwarmRoute) or not other.eligible(
                    path, size, sha256, origin
                ):
                    continue
                candidate = other.resolve(deadline)
                checkpoint()
                if (
                    candidate is not None
                    and other.allowed()
                    and candidate.has(path, size, sha256)
                ):
                    return True
            return False

        from .swarm import SwarmReceiver

        failure: SourcesExhausted | None = None
        for position, item in enumerate(self._receivers):
            checkpoint()
            if isinstance(item, SwarmRoute):
                if not item.eligible(path, size, sha256, origin):
                    continue
                if budget is not None and size > budget.remaining:
                    raise BudgetExceeded("cumulative transfer budget exceeded")
                receiver = item.resolve(deadline)
                checkpoint()
                if receiver is None or not item.allowed():
                    continue
            else:
                receiver = item
            if not receiver.has(path, size, sha256):
                continue
            if budget is not None:
                # A native attempt may write the entire file before failing its
                # hash. Charge the full selection before starting any peer.
                budget.reserve(size)
            if before_transfer is not None:
                before_transfer()
                before_transfer = None
            checkpoint()
            if budget is not None:
                budget.consume(size)
            try:
                if (
                    isinstance(item, SwarmRoute)
                    and isinstance(receiver, SwarmReceiver)
                    and position + 1 < len(self._receivers)
                ):
                    receiver.fetch(
                        path,
                        sha256,
                        destination,
                        control,
                        deadline=deadline,
                        has_backup=partial(has_backup, position + 1),
                    )
                else:
                    receiver.fetch(
                        path, sha256, destination, control, deadline=deadline
                    )
            except SourcesExhausted as error:
                failure = error
                # A stalled repository handle may still be writing. Shut it
                # down before the next route opens this same destination.
                if isinstance(item, SwarmRoute):
                    receiver.close()
                continue
            if isinstance(item, SwarmRoute):
                self.supplied[item.provider] = self.supplied.get(item.provider, 0) + 1
            return
        checkpoint()
        raise failure or SourcesExhausted("swarm_file_unknown")

    def stop_transfers(self) -> None:
        """Quiesce native writers before moving a raced file. Keep future routes."""
        with contextlib.ExitStack() as cleanup:
            for item in self._receivers:
                receiver = item.receiver if isinstance(item, SwarmRoute) else item
                if receiver is not None:
                    cleanup.callback(receiver.close)

    def close(self) -> None:
        """Close every receiver even if a previous close fails."""
        with contextlib.ExitStack() as cleanup:
            for item in self._receivers:
                cleanup.callback(item.close)
