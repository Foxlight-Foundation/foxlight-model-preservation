"""Reconcile exact provider choices into one native repository upload handle."""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from . import safefs
from .mirror_models import MirrorState
from .mirror_state import withdrawal_withholds
from .models import PreservationError
from .openface_sharing import read_mapping, record_status, transport
from .pirateface_find import MAX_TORRENT_BYTES, SwarmTorrent, parse_torrent
from .pirateface_seed import TORRENTS_DIRECTORY, record_seed, seedable
from .repository_torrent import read_repository_torrent
from .storage import directory, object_path

if TYPE_CHECKING:
    from pathlib import Path

    from .mirror_state import MirrorLedger
    from .sovereign_torrents import FileSharer


@dataclass(frozen=True)
class _Choice:
    provider: str
    key: str
    manifest: str
    objects: tuple[str | None, ...]
    verified: bool
    contribution: tuple[str | None, ...] = ()


@dataclass(frozen=True)
class _Active:
    infohash: str
    choices: tuple[_Choice, ...]
    objects: tuple[str | None, ...]
    hints: bool


class RepositorySharing:
    """Pool currently allowed objects once, preserving separate provider grants."""

    def __init__(
        self,
        ledger: MirrorLedger,
        owned: Callable[[Path, str], frozenset[str]],
    ) -> None:
        self.ledger = ledger
        self.owned = owned
        self._pf: dict[str, SwarmTorrent] = {}
        self._of: dict[str, SwarmTorrent] = {}
        self._active: tuple[_Active, ...] = ()
        self.ready_openface: frozenset[str] = frozenset()
        # Native handles and their allowed mapping snapshot move together.
        # The watchdog must never prune a newly rebuilt handle using an old union.
        self._lock = threading.RLock()

    def _allowed(self, choice: _Choice, infohash: str, state: MirrorState) -> bool:
        held = state.models.get(choice.manifest)
        native = state.native_models.get(choice.manifest)
        if (
            held is None
            or held.blocked
            or held.error
            or held.state != "retained"
            or withdrawal_withholds(state, held)
            or (native and native.error)
        ):
            return False
        if choice.provider == "pirateface":
            record = state.pirate_face.get(choice.key)
            return bool(
                seedable(state, choice.manifest)
                and record
                and record.infohash == infohash
                and record.objects == choice.objects
            )
        record = state.openface.get(choice.key)
        return bool(
            state.native_policy
            and state.native_policy.openface
            and record
            and record.enabled
            and record.error is None
            and record.objects == choice.objects
        )

    def prune(self, sharer: FileSharer, state: MirrorState) -> bool:
        """Stop a withdrawn mapping between ticks without doing metadata I/O.

        An unchanged union can remain active through provider withdrawal. A
        smaller union or revoked routing hints stops that handle until the
        controller rebuilds it from the remaining choices.
        Return false while reconciliation is busy: the caller must pause
        uploads rather than wait behind controller metadata or filesystem I/O.
        """
        if not self._lock.acquire(blocking=False):
            return False
        try:
            self._prune(sharer, state)
            return True
        finally:
            self._lock.release()

    def _prune(self, sharer: FileSharer, state: MirrorState) -> None:
        for group in self._active:
            kept = tuple(
                c for c in group.choices if self._allowed(c, group.infohash, state)
            )
            objects: list[str | None] = [None] * len(group.objects)
            for choice in kept:
                for index, identity in enumerate(choice.contribution):
                    if identity is not None and objects[index] is None:
                        objects[index] = identity
            providers = frozenset(c.provider for c in kept)
            if tuple(objects) != group.objects or (
                group.hints and "pirateface" not in providers
            ):
                sharer.stop_repository(group.infohash)
            else:
                sharer.repository_providers(group.infohash, providers)

    def _status(
        self,
        infohash: str,
        choice: _Choice,
        *,
        verified: bool,
        error: str | None = None,
    ) -> None:
        if choice.provider == "pirateface":
            current = self.ledger.read().pirate_face.get(choice.key)
            receipt: dict[str, object] = {}
            if verified and current is not None and not current.verified:
                receipt = {
                    "last_started": int(time.time()),
                    "sessions": current.sessions + 1,
                }
            record_seed(
                self.ledger,
                choice.key,
                checked=(infohash, choice.objects),
                verified=verified,
                error=error,
                **receipt,
            )
        else:
            record_status(self.ledger, choice.key, verified=verified, error=error)

    def tick(
        self, sharer: FileSharer, state: MirrorState, allowed: Callable[[str], bool]
    ) -> None:
        """Check the union of live choices before removing or offering any bytes."""
        with self._lock:
            self._tick(sharer, state, allowed)

    def _tick(
        self, sharer: FileSharer, state: MirrorState, allowed: Callable[[str], bool]
    ) -> None:
        groups: dict[str, tuple[SwarmTorrent, list[_Choice]]] = {}
        store = self.ledger.path / "store"
        if state.native_policy and state.native_policy.pirate_face:
            for manifest in sorted(state.models):
                if not allowed(manifest) or not seedable(state, manifest):
                    continue
                record = state.pirate_face[manifest]
                if record.infohash is None:
                    continue
                swarm = self._pf.get(record.infohash)
                if swarm is None:
                    try:
                        with directory(self.ledger.path / TORRENTS_DIRECTORY) as root:
                            descriptor = safefs.open_at(
                                root, record.infohash + ".torrent", os.O_RDONLY
                            )
                            with os.fdopen(descriptor, "rb") as stream:
                                data = stream.read(MAX_TORRENT_BYTES + 1)
                        swarm = parse_torrent(data, record.infohash, record.repository)
                    except (ValueError, OSError):
                        continue
                    self._pf[record.infohash] = swarm
                groups.setdefault(swarm.infohash, (swarm, []))[1].append(
                    _Choice(
                        "pirateface",
                        manifest,
                        manifest,
                        record.objects,
                        record.verified,
                    )
                )
        if state.native_policy and state.native_policy.openface:
            for key, record in sorted(state.openface.items()):
                if not record.enabled or record.error or not allowed(record.manifest):
                    continue
                try:
                    swarm = self._of.get(key)
                    if swarm is None:
                        swarm = transport(
                            read_mapping(self.ledger, record),
                            record.selection.repository,
                        )
                        self._of[key] = swarm
                    if swarm.infohash in groups:
                        existing = read_repository_torrent(
                            groups[swarm.infohash][0].data
                        )
                        proposed = read_repository_torrent(swarm.data)
                        if (existing.v1, existing.v2) != (proposed.v1, proposed.v2):
                            raise PreservationError(
                                "openface_sharing_transport_differs"
                            )
                    groups.setdefault(swarm.infohash, (swarm, []))[1].append(
                        _Choice(
                            "openface",
                            key,
                            record.manifest,
                            record.objects,
                            record.verified,
                        )
                    )
                except (ValueError, OSError, RuntimeError) as error:
                    record_status(
                        self.ledger, key, verified=False, error=str(error)[:400]
                    )
        active: list[_Active] = []
        ready_keys: set[str] = set()
        for infohash, (swarm, choices) in groups.items():
            objects: list[str | None] = [None] * len(swarm.files)
            accepted: list[_Choice] = []
            for choice in choices:
                if len(choice.objects) != len(objects):
                    continue
                owned = self.owned(store, choice.manifest)
                contribution = tuple(
                    item if item in owned else None for item in choice.objects
                )
                if not any(contribution):
                    continue
                if choice.provider == "openface" and any(
                    old is not None and new is not None and old != new
                    for old, new in zip(objects, contribution, strict=True)
                ):
                    self._status(
                        infohash,
                        choice,
                        verified=False,
                        error="openface_sharing_mapping_conflict",
                    )
                    continue
                for index, identity in enumerate(contribution):
                    if objects[index] is None:
                        objects[index] = identity
                accepted.append(replace(choice, contribution=contribution))
            mapping = tuple(
                (file.index, store / object_path(identity))
                for file, identity in zip(swarm.files, objects, strict=True)
                if identity is not None
            )
            if not mapping:
                continue
            complete = all(item is not None for item in objects)
            try:
                sharer.share_repository(
                    infohash,
                    swarm.data,
                    mapping,
                    complete=complete,
                    verified=complete
                    and all(
                        c.verified and c.objects == tuple(objects) for c in accepted
                    ),
                    upload_rate=state.native_policy.upload_rate
                    if state.native_policy
                    else 0,
                    providers=frozenset(c.provider for c in accepted),
                )
                checking, ready, errored, _pieces = sharer.pirate_face_check(infohash)
            except (ValueError, OSError, RuntimeError) as error:
                for choice in accepted:
                    self._status(
                        infohash, choice, verified=False, error=str(error)[:400]
                    )
                continue
            if errored or (not checking and not ready):
                sharer.stop_repository(infohash)
                for choice in accepted:
                    error = (
                        "pirate_face_copy_differs"
                        if choice.provider == "pirateface"
                        else "openface_sharing_copy_differs"
                    )
                    self._status(infohash, choice, verified=False, error=error)
                continue
            if not checking and ready:
                for choice in accepted:
                    if choice.provider == "openface":
                        ready_keys.add(choice.key)
                    if not choice.verified:
                        self._status(infohash, choice, verified=True)
            hints = any(
                read_repository_torrent(swarm.data).top.get(key)
                for key in (
                    b"announce",
                    b"announce-list",
                    b"url-list",
                    b"httpseeds",
                    b"nodes",
                )
            )
            active.append(_Active(infohash, tuple(accepted), tuple(objects), hints))
        wanted = frozenset(group.infohash for group in active)
        for infohash in sharer.repository_shared() - wanted:
            sharer.stop_repository(infohash)
        self._active = tuple(active)
        self.ready_openface = frozenset(ready_keys)
