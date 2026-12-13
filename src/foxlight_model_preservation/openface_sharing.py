"""Review and share exact OpenFace mappings of bytes already held by a mirror.

These offline operations never look up a repository, acquire model bytes or
report availability. The existing native owner checks pieces before uploading.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
from dataclasses import dataclass
from typing import cast

from pydantic import JsonValue

from . import safefs
from .mirror_holdings import held_manifest
from .mirror_models import MirrorState
from .mirror_native import native_area
from .mirror_state import MirrorLedger, policy_id
from .models import MAX_METADATA_BYTES, Digest, ManifestMember, PreservationError
from .openface import OpenFaceSelection, inspect_openface
from .openface_find import source_url
from .openface_sharing_models import OpenFaceShare
from .openface_witness import verify_witnesses
from .pirateface_find import SwarmTorrent, parse_torrent
from .pmf_models import PMFMember
from .repository_torrent import read_repository_torrent
from .signing import canonical_bytes, digest, strict_json
from .storage import atomic_bytes
from .torrent_binding import torrent_engine

DIRECTORY = "openface"
MAX_RECORDS = 32
MAX_BYTES = 32 * 1024**2


def member_origin(member: ManifestMember | PMFMember) -> tuple[str | None, str | None]:
    """Return the recorded repository and revision without guessing either."""
    if isinstance(member, ManifestMember):
        return member.origin_repository, member.origin_revision
    return (
        member.origin.repository if member.origin else None,
        member.origin.revision if member.origin else None,
    )


@dataclass(frozen=True)
class OpenFaceSharingPlan:
    """An offline review tied to the current local authority and original bytes."""

    policy: Digest
    share: OpenFaceShare
    entry: bytes
    metainfo: bytes
    generation: int = 0

    @property
    def review_id(self) -> str:
        """Bind the review to the latest local decision, including withdrawal."""
        return digest(
            canonical_bytes(
                {
                    "domain": "sovereign.openface-sharing-review.v1",
                    "binding": self.share.key,
                    "policy": self.policy,
                    "generation": self.generation,
                }
            )
        )

    def view(self) -> dict[str, JsonValue]:
        """Describe the exact choice and its effects without starting a session."""
        return {
            "plan_id": self.review_id,
            "binding_id": self.share.key,
            "policy_id": self.policy,
            "manifest": self.share.manifest,
            "source": self.share.source,
            "selection": self.share.selection.model_dump(mode="json"),
            "held_files": sum(item is not None for item in self.share.objects),
            "archive_files": len(self.share.objects),
            "complete": all(item is not None for item in self.share.objects),
            "public_peer_visibility": True,
            "piece_check_required": True,
            "model_download_started": False,
            "network_started": False,
            "availability_reporting": False,
        }


def checked_archive(
    entry: bytes, metainfo: bytes, selection: OpenFaceSelection
) -> tuple[SwarmTorrent, dict[str, tuple[int, str]]]:
    """Check both transport identities and return the exact file commitments."""
    inspect_openface(
        entry,
        metainfo,
        repository=selection.repository,
        revision=selection.revision,
        subset=selection.subset,
        part_index=selection.part_index,
        part_total=selection.part_total,
        include_prefixes=selection.include_prefixes,
    )
    value = cast(dict[str, JsonValue], strict_json(entry))
    model = cast(dict[str, JsonValue], value["manifest"])
    if (
        model["infohash_v1"] != selection.infohash_v1
        or model["infohash_v2"] != selection.infohash_v2
    ):
        raise PreservationError("openface_selection_differs")
    verify_witnesses(
        json.dumps(model, ensure_ascii=False, separators=(",", ":")).encode()
    )
    files = cast(list[dict[str, JsonValue]], model["files"])
    recorded = {
        cast(str, file["path"]): (
            cast(int, file["size_bytes"]),
            cast(str, file["sha256"]),
        )
        for file in files
    }
    return parse_torrent(
        metainfo, selection.infohash_v1, selection.repository
    ), recorded


def _mapping(
    ledger: MirrorLedger,
    state: MirrorState,
    manifest: str,
    selection: OpenFaceSelection,
    swarm: SwarmTorrent,
    recorded: dict[str, tuple[int, str]],
) -> tuple[str | None, ...]:
    held = state.models.get(manifest)
    if (
        held is None
        or held.blocked
        or held.error
        or held.state not in {"retained", "pending"}
    ):
        raise PreservationError("openface_sharing_copy_unavailable")
    document = held_manifest(ledger.path / "store", manifest)
    if document is None:
        raise PreservationError("openface_sharing_copy_unreadable")
    members = [
        member
        for member in document.members
        if member_origin(member) == (selection.repository, selection.revision)
    ]
    if not members:
        raise PreservationError("openface_sharing_revision_differs")
    by_path: dict[str, set[tuple[int, str]]] = {}
    for member in members:
        for file in member.files:
            by_path.setdefault(file.path, set()).add((file.size, file.sha256))
    objects: list[str | None] = []
    for file in swarm.files:
        expected = recorded[file.path]
        owned = by_path.get(file.path)
        if owned is not None and owned != {expected}:
            raise PreservationError("openface_sharing_file_differs")
        objects.append(expected[1] if owned == {expected} else None)
    if not any(objects):
        raise PreservationError("openface_sharing_no_held_files")
    return tuple(objects)


def prepare(
    ledger: MirrorLedger,
    manifest: str,
    selection: OpenFaceSelection,
    *,
    entry: bytes,
    metainfo: bytes,
    source: str,
) -> OpenFaceSharingPlan:
    """Review original metadata against this exact held revision, offline.

    Every mapped file must match the held member's path, length and SHA-256.
    Unheld files remain absent; neither a name nor an old swarm grant suffices.
    Witness signatures are checked with no automatic key enrollment and grant
    no model-publisher or execution authority.
    """
    state = ledger.read()
    swarm, recorded = checked_archive(entry, metainfo, selection)
    objects = _mapping(ledger, state, manifest, selection, swarm, recorded)
    share = OpenFaceShare(
        manifest=manifest,
        source=source_url(source),
        selection=selection,
        entry_sha256=digest(entry),
        torrent_sha256=digest(metainfo),
        entry_bytes=len(entry),
        torrent_bytes=len(metainfo),
        objects=objects,
    )
    previous = state.openface.get(share.key)
    return OpenFaceSharingPlan(
        policy_id(state), share, entry, metainfo, previous.generation if previous else 0
    )


def _current_review(state: MirrorState, plan: OpenFaceSharingPlan) -> bool:
    record = state.openface.get(plan.share.key)
    return (
        policy_id(state) == plan.policy
        and (record.generation if record else 0) == plan.generation
    )


def approve(
    ledger: MirrorLedger,
    plan: OpenFaceSharingPlan,
    *,
    acknowledge_public_peers: bool = False,
    enable_transport: bool = False,
) -> OpenFaceShare:
    """Keep a reviewed mapping under the separate OpenFace transport choice.

    By default the operator configures OpenFace in ``mirror transports``.
    A host already sharing files can explicitly enable the transport with
    this one binding in the same transaction. Dormant grants cannot ride
    along on that change. Approval clears restart authority. A new run
    or restart grant is required.
    It writes only finite metadata, while the service is stopped, and starts no
    networking. Re-enabling a withdrawn mapping requires this same new review.
    """
    if not acknowledge_public_peers:
        raise PreservationError("openface_sharing_consent_required")
    with ledger.service_lock():
        current = ledger.read()
        native = current.native_policy
        if native is None or (
            not native.openface
            and not (
                enable_transport
                and native.file_torrents
                and not any(item.enabled for item in current.openface.values())
            )
        ):
            raise PreservationError("openface_sharing_not_enabled")
        if not _current_review(current, plan):
            raise PreservationError("openface_sharing_plan_changed")
        checked = prepare(
            ledger,
            plan.share.manifest,
            plan.share.selection,
            entry=plan.entry,
            metainfo=plan.metainfo,
            source=plan.share.source,
        )
        if checked != plan:
            raise PreservationError("openface_sharing_plan_changed")
        key = plan.share.key
        if key not in current.openface and len(current.openface) >= MAX_RECORDS:
            raise PreservationError("openface_sharing_metadata_limit")
        with native_area(ledger) as native:
            try:
                safefs.mkdir_at(native, DIRECTORY)
            except FileExistsError:
                pass
            home = safefs.open_dir_at(native, DIRECTORY)
            try:
                names = safefs.list_dir(home)
                if len(names) > 2 * MAX_RECORDS:
                    raise PreservationError("openface_sharing_metadata_limit")
                used = 0
                for name in names:
                    info = safefs.stat_at(home, name)
                    if not stat.S_ISREG(info.st_mode):
                        raise PreservationError("openface_sharing_metadata_invalid")
                    used += info.st_size
                targets = {key + ".entry": plan.entry, key + ".torrent": plan.metainfo}
                replaced = sum(
                    safefs.stat_at(home, name).st_size
                    for name in targets
                    if name in names
                )
                total = len(plan.entry) + len(plan.metainfo)
                addition = max(0, total - replaced)
                peak = addition + max(len(plan.entry), len(plan.metainfo))
                if (
                    len(set(names) | targets.keys()) > 2 * MAX_RECORDS
                    or used - replaced + total > MAX_BYTES
                    or ledger.usage() + peak > current.disk_bytes
                ):
                    raise PreservationError("openface_sharing_metadata_limit")
                if shutil.disk_usage(ledger.path).free < peak + 16 * 1024**2:
                    raise PreservationError("openface_sharing_disk_full")
                atomic_bytes(home, key + ".entry", plan.entry)
                atomic_bytes(home, key + ".torrent", plan.metainfo)

                def commit(state: MirrorState) -> MirrorState:
                    # Other local controls can change the ledger while metadata
                    # is written. Never approve against an earlier authority.
                    if not _current_review(state, plan):
                        raise PreservationError("openface_sharing_plan_changed")
                    if (
                        _mapping(
                            ledger,
                            state,
                            checked.share.manifest,
                            checked.share.selection,
                            *checked_archive(
                                plan.entry, plan.metainfo, checked.share.selection
                            ),
                        )
                        != checked.share.objects
                    ):
                        raise PreservationError("openface_sharing_mapping_differs")
                    policy = state.native_policy
                    if policy is None or (
                        not policy.openface
                        and any(item.enabled for item in state.openface.values())
                    ):
                        raise PreservationError("openface_sharing_plan_changed")
                    return state.model_copy(
                        update={
                            "native_policy": policy.model_copy(
                                update={"openface": True}
                            ),
                            "openface": {
                                **state.openface,
                                key: checked.share.model_copy(
                                    update={"generation": checked.generation + 1}
                                ),
                            },
                            "restart": None,
                        }
                    )

                ledger.update(commit)
            finally:
                os.close(home)
    return checked.share.model_copy(update={"generation": checked.generation + 1})


def withdraw(ledger: MirrorLedger, key: str) -> None:
    """Stop one exact binding without withdrawing other providers' authority.

    Original metadata and held bytes stay retained. The disabled authority is
    kept as a bounded tombstone; enabling it again needs a fresh approval.
    """

    ledger.update(lambda state: _withdraw(state, key))


def _withdraw(state: MirrorState, key: str) -> MirrorState:
    record = state.openface.get(key)
    if record is None:
        raise PreservationError("openface_sharing_unknown")
    return state.model_copy(
        update={
            "openface": {
                **state.openface,
                key: record.model_copy(
                    update={
                        "enabled": False,
                        "verified": False,
                        "generation": record.generation + 1,
                    }
                ),
            }
        }
    )


def withdraw_all(ledger: MirrorLedger) -> None:
    """Revoke all enabled OpenFace choices together, leaving other grants intact."""

    def apply(state: MirrorState) -> MirrorState:
        for key, item in state.openface.items():
            if item.enabled:
                state = _withdraw(state, key)
        return state

    ledger.update(apply)


def read_mapping(ledger: MirrorLedger, record: OpenFaceShare) -> SwarmTorrent:
    """Recheck retained originals and their exact mapping before native use."""
    with native_area(ledger) as native:
        home = safefs.open_dir_at(native, DIRECTORY)
        try:
            blobs: list[bytes] = []
            for suffix, expected in (
                ("entry", record.entry_sha256),
                ("torrent", record.torrent_sha256),
            ):
                descriptor = safefs.open_at(
                    home, record.key + "." + suffix, os.O_RDONLY
                )
                with os.fdopen(descriptor, "rb") as stream:
                    data = stream.read(MAX_METADATA_BYTES + 1)
                if len(data) > MAX_METADATA_BYTES or digest(data) != expected:
                    raise PreservationError("openface_sharing_metadata_differs")
                blobs.append(data)
        finally:
            os.close(home)
    swarm, recorded = checked_archive(blobs[0], blobs[1], record.selection)
    actual = _mapping(
        ledger, ledger.read(), record.manifest, record.selection, swarm, recorded
    )
    if actual != record.objects:
        raise PreservationError("openface_sharing_mapping_differs")
    return swarm


def transport(swarm: SwarmTorrent, repository: str) -> SwarmTorrent:
    """Strip every outer network hint while preserving the original info bytes."""
    engine = torrent_engine()
    top = engine.bdecode(swarm.data)
    kept = {name: top[name] for name in (b"info", b"piece layers") if name in top}
    data = bytes(engine.bencode(kept))
    original = read_repository_torrent(swarm.data)
    rewritten = read_repository_torrent(data)
    sanitized = parse_torrent(data, swarm.infohash, repository)
    if (original.v1, original.v2) != (
        rewritten.v1,
        rewritten.v2,
    ) or sanitized.files != swarm.files:
        raise PreservationError("openface_sharing_transport_differs")
    return sanitized


def record_status(
    ledger: MirrorLedger, key: str, *, verified: bool, error: str | None = None
) -> None:
    """Record checking results only for the still-enabled exact choice."""

    def apply(state: MirrorState) -> MirrorState:
        record = state.openface.get(key)
        if record is None or not record.enabled:
            return state
        updated = record.model_copy(update={"verified": verified, "error": error})
        if updated == record:
            return state
        return state.model_copy(update={"openface": {**state.openface, key: updated}})

    ledger.update(apply)
