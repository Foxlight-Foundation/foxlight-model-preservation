"""Typed controls for the optional managed mirror's OpenFace interface."""

from __future__ import annotations

from typing import Annotated, Final, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    ValidationError,
)

from .client import CoreClient, CoreRefused
from .contracts import Contract

SCHEMA: Final = "sovereign.openface-sharing.v1"


def _repository(value: str) -> str:
    if ".." in value:
        raise ValueError("invalid repository")
    return value


type _Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
type _Revision = Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]
type _Repository = Annotated[
    str,
    Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}/[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$"),
    AfterValidator(_repository),
]
type _Source = Annotated[str, Field(pattern=r"^https?://[^\s@?#%]+$", max_length=2048)]
type _Count = Annotated[int, Field(ge=0, le=2**53 - 1)]


class _Page(Contract):
    offset: int = Field(default=0, ge=0, le=100_000)


class _Binding(Contract):
    binding_id: _Digest


class _FilePage(_Binding):
    offset: int = Field(default=0, ge=0, le=10_000)


class _Cancel(Contract):
    request_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")


class _Discovery(_Cancel):
    # Comparisons only. The mirror derives the catalog and query from its own
    # settings and the eligible public manifest before any network request.
    expected_source: _Source
    manifest: _Digest
    offline: bool


class _Search(_Discovery, _Page):
    query: _Repository
    revision: _Revision


class _Lookup(_Discovery):
    selection_id: _Digest


class _Selected(Contract):
    manifest: _Digest
    selection_id: _Digest


class _Review(_Selected):
    offset: int = Field(default=0, ge=0, le=10_000)


class _Approval(_Selected):
    plan_id: _Digest
    public_peers: bool


class _View(BaseModel):
    # Only return fields the UI uses, never an entire host response.
    model_config = ConfigDict(strict=True, extra="ignore")


class _Model(_View):
    repository: _Repository
    revision: _Revision
    manifest: _Digest


class _Scope(_View):
    repository: _Repository
    revision: _Revision
    subset: str = Field(max_length=80)
    part_index: _Count
    part_total: _Count


class _Coverage(_View):
    held_files: int = Field(ge=1, le=10_000)
    archive_files: int = Field(ge=1, le=10_000)
    source: _Source


class _Offer(_Scope, _Coverage):
    manifest: _Digest
    binding_id: _Digest
    selection_id: _Digest
    status: Literal["sharing", "checking", "paused", "error"]


class _Status(_View):
    available: bool
    can_add: bool
    choices: list[_Offer] = Field(max_length=32)


class _Models(_View):
    models: list[_Model] = Field(max_length=32)
    next_offset: _Count | None
    openface_search: bool
    openface_source: _Source


class _Match(_Scope):
    selection_id: _Digest
    size_bytes: _Count


class _Matches(_View):
    results: list[_Match] = Field(max_length=100)
    next_offset: _Count | None


class _Listing(_View):
    selection_id: _Digest


class _File(_View):
    path: str = Field(min_length=1, max_length=1024)
    size_bytes: _Count


class _Details(_View):
    files: list[_File] = Field(max_length=50)
    next_offset: _Count | None


class _Plan(_Details, _Coverage):
    manifest: _Digest
    selection_id: _Digest
    plan_id: _Digest
    selection: _Scope
    already_shared: bool
    size_bytes: _Count
    consent_expires: _Count
    daily_upload_bytes: _Count | None
    monthly_upload_bytes: _Count | None


class _Started(_View):
    binding_id: _Digest


class _Stopped(_View):
    withdrawn: bool


_CONTROLS: Final[dict[str, tuple[type[Contract], type[_View]]]] = {
    "read": (Contract, _Status),
    "models": (_Page, _Models),
    "search": (_Search, _Matches),
    "lookup": (_Lookup, _Listing),
    "cancel": (_Cancel, _View),
    "review": (_Review, _Plan),
    "approve": (_Approval, _Started),
    "files": (_FilePage, _Details),
    "stop": (_Binding, _Stopped),
    "stop-all": (Contract, _Stopped),
}


async def managed_openface(
    client: CoreClient, body: dict[str, JsonValue]
) -> dict[str, JsonValue]:
    """Forward only reviewed controls, binding each receipt to this mirror owner."""
    action = body.get("action")
    if not isinstance(action, str) or action not in _CONTROLS:
        raise CoreRefused("invalid_control")
    inputs, outputs = _CONTROLS[action]
    try:
        decision = inputs.model_validate(
            {k: v for k, v in body.items() if k != "action"}
        )
    except ValidationError as error:
        raise CoreRefused("invalid_control") from error
    if isinstance(decision, _Approval) and not decision.public_peers:
        raise CoreRefused("openface_sharing_consent_required")
    envelope: dict[str, JsonValue] = {
        "schema_version": SCHEMA,
        "owner_id": client.mirror_owner_id,
        "action": action,
    }
    result = await client.request(
        "POST",
        "mirror/openface",
        {**envelope, "input": decision.model_dump(mode="json")},
    )
    if any(result.get(key) != value for key, value in envelope.items()):
        raise CoreRefused("invalid_host_response")
    payload = result.get("result")
    if not isinstance(payload, dict):
        raise CoreRefused("invalid_host_response")
    if (
        isinstance(decision, _Binding)
        and payload.get("binding_id") != decision.binding_id
    ):
        raise CoreRefused("invalid_host_response")
    if isinstance(decision, _Approval) and payload.get("plan_id") != decision.plan_id:
        raise CoreRefused("invalid_host_response")
    try:
        view = outputs.model_validate(payload)
    except ValidationError as error:
        raise CoreRefused("invalid_host_response") from error
    if isinstance(view, _Stopped) and not view.withdrawn:
        raise CoreRefused("mirror_stop_incomplete")
    if (
        isinstance(view, (_Plan, _Listing))
        and view.selection_id != body["selection_id"]
    ):
        raise CoreRefused("openface_sharing_plan_changed")
    if isinstance(view, _Plan) and view.manifest != body["manifest"]:
        raise CoreRefused("openface_sharing_plan_changed")
    return view.model_dump(mode="json")
