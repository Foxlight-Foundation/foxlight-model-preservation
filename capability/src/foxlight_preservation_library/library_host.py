"""Explicit drive selection for the managed Library, independent of the Model Store."""

from __future__ import annotations

import json
from typing import Annotated, Literal

import httpx
from pydantic import Field, JsonValue

from .contracts import Contract, CoreRefused
from .folder_picker import FolderPicker

OpaqueId = Annotated[str, Field(min_length=1, max_length=512)]
Revision = Annotated[int, Field(ge=0, le=2**53 - 1)]
Name = Annotated[str, Field(min_length=1, max_length=256)]
Size = Annotated[int, Field(ge=0)]
_HOST = "/store/sovereign/host"
LIBRARY_CREATE_TIMEOUT = 30.0


class Target(Contract):
    """Stable installation identity, never a network destination."""

    install_id: OpaqueId


class DriveChoice(Target):
    """Only Core-issued drive identifiers may come from a browser."""

    drive_id: OpaqueId


class Confirmation(Target):
    """Confirm the exact review against the generation shown on screen."""

    review_id: OpaqueId
    expected_revision: Revision


class LibraryIdentity(Target):
    """Display name for an inactive Library."""

    name: Name


class LibraryComputer(LibraryIdentity):
    """Locality is relative to the capability's connection to Core."""

    this_node: bool
    online: bool
    can_hold: bool
    reason: Literal["unsupported_system", "offline", "update_required"] | None = None
    dashboard_url: str | None = Field(default=None, max_length=512)


class LibraryPlacement(Contract):
    """One cluster choice, including the absence of an unambiguous owner."""

    state: Literal["unconfigured", "ready", "unreachable", "conflict"]
    revision: Revision
    host: LibraryComputer | None
    computers: list[LibraryComputer] = Field(max_length=256)
    other_libraries: list[LibraryIdentity] = Field(default_factory=list, max_length=256)


class Drive(Contract):
    """A drive as reported by the selected computer."""

    drive_id: OpaqueId
    name: Name
    kind: Literal["internal", "external", "network"]
    free_bytes: Size
    total_bytes: Size
    can_hold: bool
    reason: (
        Literal["read_only", "unsupported_format", "not_private", "no_permission"]
        | None
    ) = None


class Inventory(Target):
    """Only drives of one specific installation."""

    drives: list[Drive] = Field(max_length=256)


class Review(Target):
    """Display information and a short-lived confirmation, never a writable path."""

    review_id: OpaqueId
    computer: Name
    drive: Name
    folder: str = Field(min_length=1, max_length=4096)
    free_bytes: Size
    creates_folder: bool
    expires_at: int | float


async def _request[T: Contract](
    http: httpx.AsyncClient,
    suffix: str,
    model: type[T],
    *,
    params: dict[str, str] | None = None,
    body: dict[str, JsonValue] | None = None,
) -> T:
    try:
        async with http.stream(
            "GET" if body is None else "POST",
            _HOST + suffix,
            params=params,
            json=body,
            timeout=LIBRARY_CREATE_TIMEOUT if suffix == "/create" else http.timeout,
        ) as response:
            if response.status_code in {404, 405}:
                raise CoreRefused("library_host_update_required")
            data = bytearray()
            async for chunk in response.aiter_bytes():
                data.extend(chunk)
                if len(data) > 65536:
                    raise CoreRefused("host_response_too_large")
            if response.status_code not in {200, 201}:
                error: JsonValue = json.loads(data)
                if isinstance(error, dict):
                    detail = error.get("detail")
                    wrapped = error.get("error")
                    if isinstance(wrapped, dict):
                        detail = wrapped.get("message")
                    if isinstance(detail, str) and detail in {
                        "library_host_changed",
                        "library_host_unsupported",
                        "library_drive_unavailable",
                        "library_drive_unsupported",
                        "storage_folder_not_empty",
                        "storage_private_folder_required",
                        "storage_unavailable",
                        "library_host_unreachable",
                        "library_not_configured",
                        "library_host_conflict",
                        "direct_operator_required",
                        "library_already_configured",
                        "storage_review_changed",
                        "storage_review_expired",
                        "folder_picker_not_local",
                        "storage_host_required",
                        "storage_disconnected",
                    }:
                        raise CoreRefused(detail)
                raise CoreRefused("host_unavailable_or_refused")
            return model.model_validate_json(bytes(data))
    except CoreRefused:
        raise
    except httpx.HTTPError as exc:
        raise CoreRefused("host_unavailable") from exc
    except ValueError as exc:
        raise CoreRefused("invalid_host_response") from exc


async def library_placement(http: httpx.AsyncClient) -> LibraryPlacement:
    """Do not guess the owner from node names or fall back to the Model Store."""
    result = await _request(http, "", LibraryPlacement)
    if (
        (result.state == "ready" and result.host is None)
        or (result.state == "unconfigured" and result.host is not None)
        or len({c.install_id for c in result.computers}) != len(result.computers)
        or sum(c.this_node for c in result.computers) > 1
    ):
        raise CoreRefused("invalid_host_response")
    return result


async def library_control(
    http: httpx.AsyncClient,
    folders: FolderPicker,
    action: str,
    body: dict[str, JsonValue],
) -> dict[str, JsonValue]:
    """Relay one typed request. Only a native dialog can supply a local path."""
    if action == "library-drives":
        target = Target.model_validate(body)
        inventory = await _request(
            http, "/drives", Inventory, params={"install_id": target.install_id}
        )
        if inventory.install_id != target.install_id or len(
            {d.drive_id for d in inventory.drives}
        ) != len(inventory.drives):
            raise CoreRefused("invalid_host_response")
        return inventory.model_dump(mode="json")
    if action == "library-create":
        confirmation = Confirmation.model_validate(body)
        placement = await _request(
            http, "/create", LibraryPlacement, body=confirmation.model_dump(mode="json")
        )
        if (
            placement.state != "ready"
            or not placement.host
            or placement.host.install_id != confirmation.install_id
        ):
            raise CoreRefused("library_host_changed")
        return {"created": True}
    if action == "library-choose":
        target = Target.model_validate(body)
        placement = await library_placement(http)
        if not any(
            c.install_id == target.install_id
            and c.this_node
            and c.online
            and c.can_hold
            for c in placement.computers
        ):
            raise CoreRefused("folder_picker_not_local")
        path = (await folders.choose(library=True, managed=True)).get("path")
        if path is None:
            return {"cancelled": True}
        if not isinstance(path, str) or not path:
            raise CoreRefused("invalid_storage_selection")
        selection: dict[str, JsonValue] = {
            "install_id": target.install_id,
            "path": path,
        }
    elif action == "library-review":
        target = DriveChoice.model_validate(body)
        selection = target.model_dump(mode="json")
    else:
        raise CoreRefused("invalid_control")
    review = await _request(http, "/review", Review, body=selection)
    if review.install_id != target.install_id:
        raise CoreRefused("invalid_host_response")
    return review.model_dump(mode="json")
