"""Local Library controls for exact, separately approved OpenFace sharing."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import TYPE_CHECKING

from pydantic import JsonValue

from ..mirror_holdings import held_manifest
from ..mirror_models import MirrorState
from ..mirror_state import MirrorLedger
from ..models import PreservationError
from ..openface_sharing import (
    approve,
    member_origin,
    prepare,
    read_mapping,
    withdraw,
    withdraw_all,
)
from ..openface_sharing_models import OpenFaceShare
from ..pirateface_find import SwarmTorrent, parse_torrent
from ..signing import canonical_bytes, digest
from .openface import OpenFaceDiscovery

if TYPE_CHECKING:
    from .community import CommunityMirror, Holding


def status(
    state: MirrorState,
    *,
    running: bool,
    ready: frozenset[str],
    paused: bool,
) -> list[JsonValue]:
    """Report only live, checked offers as sharing. Keep paused choices stoppable."""
    rows: list[JsonValue] = []
    for key, record in state.openface.items():
        if not record.enabled:
            continue
        selection = record.selection
        held = state.models.get(record.manifest)
        if record.error or (held and held.error):
            phase = "error"
        elif (
            not running
            or paused
            or not state.native_policy
            or not state.native_policy.openface
            or not held
            or held.blocked
            or held.state != "retained"
        ):
            phase = "paused"
        elif record.verified and key in ready:
            phase = "sharing"
        else:
            phase = "checking"
        rows.append(
            {
                "binding_id": key,
                "manifest": record.manifest,
                "selection_id": selection.key,
                "repository": selection.repository,
                "revision": selection.revision,
                "subset": selection.subset,
                "part_index": selection.part_index,
                "part_total": selection.part_total,
                "held_files": sum(item is not None for item in record.objects),
                "archive_files": len(record.objects),
                "source": record.source,
                "status": phase,
            }
        )
    return rows


def _eligible(mirror: CommunityMirror, copies: Sequence[Holding]) -> set[str]:
    policy = mirror.policy()
    if not mirror.consented(policy) or not policy.bittorrent_consent:
        raise PreservationError("community_consent_required")
    manifests: set[str] = set()
    for copy in copies:
        row = mirror.candidate(copy)
        if row["status"] == "sharing":
            manifests.add(str(row["public_manifest_id"]))
    return manifests


def _key(value: JsonValue) -> str:
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
        raise PreservationError("invalid_control")
    return value


def _models(
    ledger: MirrorLedger, eligible: set[str], offset: int
) -> dict[str, JsonValue]:
    state = ledger.read()
    rows: list[JsonValue] = []
    seen: set[tuple[str, str, str]] = set()
    for identity in sorted(eligible):
        held = state.models.get(identity)
        if not held or held.error or held.blocked or held.state != "retained":
            continue
        document = held_manifest(ledger.path / "store", identity)
        if not document:
            continue
        for member in document.members:
            repository, revision = member_origin(member)
            if (
                not repository
                or not revision
                or not re.fullmatch("[0-9a-f]{40}", revision)
            ):
                continue
            key = identity, repository, revision
            if key in seen:
                continue
            seen.add(key)
            if len(seen) <= offset:
                continue
            if len(rows) == 32:
                return {"models": rows, "next_offset": offset + len(rows)}
            rows.append(
                {"manifest": identity, "repository": repository, "revision": revision}
            )
    return {"models": rows, "next_offset": None}


def _file_page(
    swarm: SwarmTorrent, share: OpenFaceShare, offset: JsonValue
) -> dict[str, JsonValue]:
    if type(offset) is not int or not 0 <= offset <= 10_000:
        raise PreservationError("invalid_control")
    files = [
        file
        for file, owned in zip(swarm.files, share.objects, strict=True)
        if owned is not None
    ]
    page = files[offset : offset + 50]
    end = offset + len(page)
    return {
        "size_bytes": sum(file.size_bytes for file in files),
        "files": [{"path": file.path, "size_bytes": file.size_bytes} for file in page],
        "next_offset": end if end < len(files) else None,
    }


def control(
    mirror: CommunityMirror,
    discovery: OpenFaceDiscovery,
    copies: Sequence[Holding],
    action: str,
    body: dict[str, JsonValue],
    *,
    epoch: str,
    preflight: bool = False,
) -> dict[str, JsonValue]:
    """Use only the owner's current mirror, catalogue and cached originals.

    The page supplies opaque identities, never a source URL, file path, byte
    mapping, or a replacement transport policy. Stop needs neither discovery
    metadata nor a current sharing grant.
    """
    if action not in {"files", "stop", "stop-all"} and not mirror.consented():
        raise PreservationError("community_consent_required")
    try:
        ledger = mirror.existing_ledger()
    except FileNotFoundError as exc:
        raise PreservationError("openface_sharing_not_enabled") from exc
    if action == "stop" and set(body) == {"binding_id"}:
        withdraw(ledger, _key(body["binding_id"]))
        return {"withdrawn": True}
    if action == "stop-all" and not body:
        withdraw_all(ledger)
        return {"withdrawn": True}
    if action == "files" and {"binding_id"} <= set(body) <= {"binding_id", "offset"}:
        record = ledger.read().openface.get(_key(body["binding_id"]))
        if record is None or not record.enabled:
            raise PreservationError("openface_sharing_unknown")
        return _file_page(read_mapping(ledger, record), record, body.get("offset", 0))
    eligible = _eligible(mirror, copies)
    if action == "models" and set(body) <= {"offset"}:
        offset = body.get("offset", 0)
        if type(offset) is not int or not 0 <= offset <= 100_000:
            raise PreservationError("invalid_control")
        return {**_models(ledger, eligible, offset), **discovery.read()}

    required = {"manifest", "selection_id"}
    if action == "approve":
        if (
            set(body) != required | {"plan_id", "public_peers"}
            or body["public_peers"] is not True
        ):
            raise PreservationError("openface_sharing_consent_required")
    elif action != "review" or not required <= set(body) <= required | {"offset"}:
        raise PreservationError("invalid_control")
    manifest = _key(body["manifest"])
    if manifest not in eligible:
        raise PreservationError("openface_sharing_copy_unavailable")
    policy = mirror.policy()
    state = ledger.read()
    if not state.native_policy or not state.native_policy.file_torrents:
        raise PreservationError("openface_sharing_not_enabled")
    with discovery.cached(_key(body["selection_id"])) as candidate:
        plan = prepare(
            ledger,
            manifest,
            candidate.selection,
            entry=candidate.entry,
            metainfo=candidate.metainfo,
            source=candidate.source,
        )
        # Bind the on-screen limits and expiry as well as ledger authority.
        review_id = digest(
            canonical_bytes(
                {
                    "domain": "sovereign.library.openface.v1",
                    "plan": plan.review_id,
                    "community": policy.model_dump(mode="json"),
                    "epoch": epoch,
                }
            )
        )
        # A catalog can change its health observations without changing
        # this torrent. Never present two Stop buttons for that same offer.
        already_shared = any(
            item.enabled
            and item.manifest == manifest
            and item.selection == candidate.selection
            for item in state.openface.values()
        )
        if action == "approve":
            if _key(body["plan_id"]) != review_id or already_shared:
                raise PreservationError("openface_sharing_plan_changed")
            if not preflight:
                approve(
                    ledger, plan, acknowledge_public_peers=True, enable_transport=True
                )
            return {"binding_id": plan.share.key}

        swarm = parse_torrent(
            plan.metainfo,
            plan.share.selection.infohash_v1,
            plan.share.selection.repository,
        )
        return {
            **plan.view(),
            "plan_id": review_id,
            "already_shared": already_shared,
            "daily_upload_bytes": policy.daily_upload_bytes,
            "monthly_upload_bytes": policy.monthly_upload_bytes,
            "consent_expires": policy.consent_expires,
            **_file_page(swarm, plan.share, body.get("offset", 0)),
        }
