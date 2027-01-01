"""Sovereign's side of a versioned, explicitly connected Skulk session.

Only an owner-supplied authenticated transport can exchange messages. No URL,
credential, local path or arbitrary command is accepted from a view. Discovery
does not establish a connection or grant access to the Library.
"""

from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Callable
from typing import Annotated, Literal, cast

from pydantic import Field, JsonValue

from ..archives import ArchiveManifest
from ..models import Digest, PreservationError, Record
from ..signing import canonical_bytes, digest, strict_json

VERSION = "sovereign.skulk.v1"
Transport = Callable[[bytes], bytes]
Label = Annotated[
    str, Field(min_length=1, max_length=96, pattern=r"^[^\p{Cc}\p{Cf}]+$")
]


class Selection(Record):
    """Opaque local copy, exact signed capture and independent file layout."""

    copy_id: Digest
    manifest_id: Digest
    layout_id: Digest


def selection(copy_id: str, manifest_id: str, manifest: ArchiveManifest) -> Selection:
    """Fingerprint every member, companion and file, independent of list order."""
    members: list[JsonValue] = []
    for member in sorted(manifest.members, key=lambda m: m.member_id):
        files: list[JsonValue] = [
            [file.path, file.size, file.sha256]
            for file in sorted(member.files, key=lambda f: f.path)
        ]
        members.append(
            {
                "member": member.member_id,
                "role": member.role,
                "format": member.format,
                "loader_root": member.loader_root,
                "dependencies": [d for d in sorted(member.dependencies)],
                "files": files,
            }
        )
    layout = canonical_bytes({"root": manifest.root_member, "members": members})
    return Selection(
        copy_id=copy_id,
        manifest_id=manifest_id,
        layout_id=digest(b"sovereign.skulk.layout.v1\0" + layout),
    )


class InventoryItem(Record):
    """Authenticated metadata only. Placement separately verifies file bytes."""

    selection: Selection
    name: str = Field(max_length=200)
    size_bytes: int = Field(ge=0)
    member_count: int = Field(ge=1, le=256)


class InventoryPage(Record):
    """One read-only page. Unreadable entries remain in their owner's Library."""

    version: Literal["sovereign.skulk.v1"] = VERSION
    items: tuple[InventoryItem, ...] = Field(max_length=16)
    unavailable: int = Field(ge=0, le=16)
    next_offset: int | None


class _Disconnected(PreservationError):
    pass


class _Session(Record):
    version: Literal["sovereign.skulk.v1"]
    state: Literal["running", "connected"]
    cluster_id: Digest | None = None
    label: Label | None = None


class _Target(Record):
    cluster_id: Digest
    selection: Selection
    card_id: Digest


class _Reply(Record):
    version: Literal["sovereign.skulk.v1"]
    operation_id: Digest
    state: Literal[
        "unavailable", "available", "approval_required", "starting", "ready", "failed"
    ]
    target: _Target | None = None
    instance_id: Digest | None = None


class _Diagnosis(Record):
    """Optional status detail, bound to the already failed exchange."""

    version: Literal["sovereign.skulk.v1"]
    action: Literal["diagnose"]
    operation_id: Digest
    target: _Target
    instance_id: Digest | None
    reason: Literal[
        "unsupported_projector",
        "unsupported_architecture",
        "insufficient_memory",
        "engine_start_timeout",
        "engine_start_failed",
        "placement_failed",
        "node_unavailable",
        "runner_crashed",
        "runner_unresponsive",
        "runner_wedged",
        "engine_install_failed",
        "download_failed",
        "model_trust_rejected",
    ]


class _Inspect(Record):
    action: Literal["inspect"]
    cluster_id: Digest
    copy_id: Digest
    manifest_id: Digest


class _Follow(Record):
    action: Literal["place", "approve", "observe"]
    operation_id: Digest


class _Plan(Record):
    session: _Session
    reply: _Reply
    expires: float


def _fields(record: Record) -> dict[str, JsonValue]:
    return cast(dict[str, JsonValue], record.model_dump(mode="json"))


class SkulkLink:
    """Keep reviews private to one owner and serialize explicit placement requests."""

    def __init__(self, transport: Transport | None) -> None:
        self._transport = transport
        self._lock = threading.Lock()
        self._plans: dict[str, _Plan] = {}

    def _exchange(self, action: str, **fields: JsonValue) -> JsonValue:
        if self._transport is None:
            raise PreservationError("skulk_disconnected")
        return strict_json(
            self._transport(
                canonical_bytes({"version": VERSION, "action": action, **fields})
            ),
            maximum_bytes=4096,
        )

    def _hello(self) -> _Session:
        session = _Session.model_validate(self._exchange("hello"))
        if session.state == "connected" and (
            not session.cluster_id or not session.label or not session.label.strip()
        ):
            raise PreservationError("skulk_disconnected")
        return session

    def status(self) -> dict[str, JsonValue] | None:
        """Report a live session independently of local installation hints."""
        if self._transport is None:
            return None
        try:
            session = self._hello()
        except (OSError, ValueError):
            return None
        if session.state == "connected":
            return {
                "state": "connected",
                "label": session.label,
                "cluster_id": session.cluster_id,
            }
        return {"state": "running"}

    def _inspect(
        self, request: _Inspect, lookup: Callable[[str, bool], Selection]
    ) -> _Plan:
        session = self._hello()
        if session.state != "connected" or session.cluster_id != request.cluster_id:
            raise _Disconnected
        item = lookup(request.copy_id, False)
        if item.manifest_id != request.manifest_id:
            raise PreservationError("selection_changed")
        op = secrets.token_hex(32)
        reply = _Reply.model_validate(
            self._exchange(
                "inspect",
                operation_id=op,
                cluster_id=session.cluster_id,
                selection=_fields(item),
            )
        )
        if (
            reply.operation_id != op
            or reply.target is None
            or reply.target.selection != item
            or reply.target.cluster_id != session.cluster_id
            or reply.state
            not in ("available", "approval_required", "starting", "ready")
        ):
            raise PreservationError("no_exact_match")
        return _Plan(session=session, reply=reply, expires=time.monotonic() + 600)

    def _follow(
        self, request: _Follow, plan: _Plan, lookup: Callable[[str, bool], Selection]
    ) -> _Plan:
        previous = plan.reply
        target = previous.target
        if target is None or self._hello() != plan.session:
            raise _Disconnected
        op = request.operation_id
        if request.action in ("place", "approve"):
            if previous.state != (
                "approval_required" if request.action == "approve" else "available"
            ):
                return plan
            if lookup(target.selection.copy_id, True) != target.selection:
                raise PreservationError("selection_changed")
            if self._hello() != plan.session:
                raise _Disconnected
            if time.monotonic() >= plan.expires:
                raise PreservationError("review_expired")
            # Invalidate every outstanding review of this copy before sending.
            # A timeout, double click or second window must not replay a start.
            self._plans = {
                key: other
                for key, other in self._plans.items()
                if other.reply.state not in ("available", "approval_required")
                or other.reply.target is None
                or other.reply.target.selection != target.selection
            }
        elif previous.state != "starting":
            return plan
        reply = _Reply.model_validate(
            self._exchange(request.action, operation_id=op, target=_fields(target))
        )
        if (
            reply.operation_id != op
            or reply.target != target
            or reply.state not in ("starting", "ready", "failed")
            or (previous.instance_id and previous.instance_id != reply.instance_id)
        ):
            raise PreservationError("placement_changed")
        return _Plan(session=plan.session, reply=reply, expires=plan.expires)

    def _diagnosis(self, reply: _Reply) -> str | None:
        # Older hosts understand only the original, strict placement replies.
        # No optional detail may change the outcome or resubmit the start.
        if reply.target is None:
            return None
        try:
            detail = _Diagnosis.model_validate(
                self._exchange(
                    "diagnose",
                    operation_id=reply.operation_id,
                    target=_fields(reply.target),
                    instance_id=reply.instance_id,
                )
            )
        except (ValueError, OSError):
            return None
        if (
            detail.operation_id != reply.operation_id
            or detail.target != reply.target
            or detail.instance_id != reply.instance_id
        ):
            return None
        return detail.reason

    def control(
        self, body: dict[str, JsonValue], lookup: Callable[[str, bool], Selection]
    ) -> dict[str, JsonValue]:
        """Inspect, place once or observe. Never convert an observation into a start."""
        if not self._lock.acquire(blocking=False):
            return {"state": "busy"}
        try:
            now = time.monotonic()
            self._plans = {k: p for k, p in self._plans.items() if p.expires > now}
            if body.get("action") == "inspect":
                plan = self._inspect(_Inspect.model_validate(body), lookup)
            else:
                request = _Follow.model_validate(body)
                current = self._plans.get(request.operation_id)
                if current is None:
                    return {"state": "expired"}
                plan = self._follow(request, current, lookup)
            reply = plan.reply
            if reply.state == "ready" and reply.instance_id is None:
                return {"state": "unavailable"}
            if (
                reply.state in ("available", "approval_required")
                and reply.instance_id is not None
            ):
                return {"state": "unavailable"}
            op = reply.operation_id
            if len(self._plans) >= 64 and op not in self._plans:
                self._plans.pop(next(iter(self._plans)))
            self._plans[op] = plan
            result: dict[str, JsonValue] = {"state": reply.state, "operation_id": op}
            if reply.state == "failed":
                reason = self._diagnosis(reply)
                if reason is not None:
                    result["reason"] = reason
            return result
        except _Disconnected:
            return {"state": "disconnected"}
        except (ValueError, OSError):
            return {"state": "unavailable"}
        finally:
            self._lock.release()
