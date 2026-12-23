"""Bounded HTTP control of local Core; no verifier, key or byte worker lives here."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import socket
import time
from typing import TYPE_CHECKING, BinaryIO, Final, cast

import httpx
from pydantic import JsonValue

if TYPE_CHECKING:
    from skulk_capability_sdk.contracts import Contract
    from skulk_capability_sdk.operations import OperationCall, OperationStatus

from .contracts import CopyInput, HostReport, LibraryCall, Settings
from .contracts import CoreRefused as CoreRefused
from .folder_picker import FolderPicker

# Both the UI and the managed host request must allow time for mirror
# discovery, torrent metadata and hashing small files during plan review.
FIND_TIMEOUTS: Final[dict[str, float]] = {
    "held-refresh": 90,
    "pirate-face-review": 60,
    "plan": 120,
}

# A Skulk node name and a reachable store address, as shown to the operator.
_NODE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,62}")
_ADDRESS = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}|[0-9A-Fa-f:]{2,39}")


class CoreClient:
    """Translate SDK controls to the one canonical durable Core journal."""

    def __init__(
        self,
        settings: Settings,
        owner_id: str,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.folders = FolderPicker()
        self.owner_id = owner_id
        # Keep public sessions outside the existing governed copy operation's
        # immutable input/result contract while retaining one Library inventory.
        self.sharing_owner_id = hashlib.sha256(
            (owner_id + "\x00sharing").encode()
        ).hexdigest()
        self.discovery_owner_id = hashlib.sha256(
            (owner_id + "\x00discovery").encode()
        ).hexdigest()
        self.mirror_owner_id = hashlib.sha256(
            (owner_id + "\x00persistent-mirror").encode()
        ).hexdigest()
        self.http = httpx.AsyncClient(
            base_url=settings.skulk_api_url,
            timeout=10,
            trust_env=False,
            transport=transport,
            follow_redirects=False,
        )

    async def close(self) -> None:
        """Close HTTP controls; Core jobs continue independently of this child."""
        await self.folders.close()
        await self.http.aclose()

    async def placement(
        self, action: str, body: dict[str, JsonValue]
    ) -> dict[str, JsonValue]:
        """Relay only a managed receipt, approval or status to local Skulk."""
        fields = {
            "review": {"copy_id", "manifest_id"},
            "place": {"review_id", "approve_owner_copy"},
            "status": {"review_id"},
        }
        if action not in fields or set(body) != fields[action]:
            raise CoreRefused("invalid_control")
        for key, value in body.items():
            if key == "approve_owner_copy":
                if not isinstance(value, bool):
                    raise CoreRefused("invalid_control")
            elif not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
                raise CoreRefused("invalid_control")
        try:
            async with self.http.stream(
                "POST", "/store/sovereign/" + action, json=body, timeout=90
            ) as response:
                if response.status_code in {404, 405}:
                    raise CoreRefused("placement_update_required")
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > 16384:
                        raise CoreRefused("host_response_too_large")
                value = cast(JsonValue, json.loads(data))
                if not isinstance(value, dict):
                    raise CoreRefused("host_unavailable")
                if response.status_code != 200:
                    error = value.get("error")
                    message = (
                        error.get("message")
                        if isinstance(error, dict)
                        else value.get("detail")
                    )
                    if isinstance(message, str) and message in {
                        "no_compatible_worker",
                        "needs_vllm_gpu",
                        "copy_unavailable",
                        "selection_changed",
                        "library_unavailable",
                        "library_not_local",
                        "model_store_host_unreachable",
                        "start_unconfirmed",
                        "review_expired",
                        "placement_conflict",
                        "sovereign_disconnected",
                    }:
                        raise CoreRefused(message)
                    raise CoreRefused("placement_refused")
                return value
        except (httpx.HTTPError, json.JSONDecodeError, UnicodeError) as error:
            raise CoreRefused("host_unavailable") from error

    async def request(
        self,
        method: str,
        path: str,
        body: dict[str, JsonValue] | None = None,
        *,
        content: bytes | None = None,
    ) -> dict[str, JsonValue]:
        """Read a bounded safe control response; never transfer artifact bytes."""
        # A complete offer list or a page of file paths can exceed 64 KiB.
        extended = path in {"mirror/openface", "find"}
        timeout = 45.0 if extended else self.http.timeout
        if path == "find" and body and isinstance(action := body.get("action"), str):
            timeout = FIND_TIMEOUTS.get(action, 45.0)
        try:
            async with self.http.stream(
                method,
                "/preservation/" + path,
                timeout=timeout,
                json=body,
                content=content,
                headers={"Content-Type": "application/octet-stream"}
                if content is not None
                else None,
            ) as response:
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > (512 * 1024 if extended else 65536):
                        raise CoreRefused("host_response_too_large")
                if response.status_code == 404 and (
                    path in {"mirror", "mirror/jobs"}
                    or path.startswith(("mirror?", "mirror/jobs?"))
                    or path.startswith(
                        (
                            "kit-uploads",
                            "kits/",
                            "setup/folder",
                            "setup/default",
                            "discovery",
                        )
                    )
                    or path.endswith(
                        (
                            "/reclaim",
                            "/temporary-files",
                            "/reclaim-work",
                            "/publication",
                            "/invitation",
                            "/resume",
                            "setup/publisher",
                        )
                    )
                ):
                    raise CoreRefused("core_upgrade_required")
                if response.status_code not in {200, 202, 204}:
                    try:
                        failure: JsonValue = json.loads(data)
                        detail = (
                            failure.get("detail") if isinstance(failure, dict) else None
                        )
                        wrapped = (
                            failure.get("error") if isinstance(failure, dict) else None
                        )
                        if detail is None and isinstance(wrapped, dict):
                            detail = wrapped.get("message")
                    except (ValueError, AttributeError):
                        detail = None
                    if (
                        isinstance(detail, str)
                        and len(detail) < 80
                        and all(c.islower() or c == "_" for c in detail)
                    ):
                        raise CoreRefused(detail)
                    raise CoreRefused("host_unavailable_or_refused")
                if response.status_code == 204:
                    return {}
                value: JsonValue = json.loads(data)
                if not isinstance(value, dict):
                    raise CoreRefused("invalid_host_response")
                return value
        except httpx.HTTPError as error:
            raise CoreRefused("host_unavailable") from error

    async def library(self, call: LibraryCall) -> HostReport:
        """Read this owner's activity or enroll storage; neither starts a job."""
        if call.action == "setup_device":
            return HostReport(report=await self.request("POST", "setup/device", {}))
        report = await self.request("GET", f"library?offset={call.offset}")
        jobs = report.get("jobs")
        if not isinstance(jobs, list):
            raise CoreRefused("invalid_host_page")
        report["jobs"] = [
            job
            for job in jobs
            if isinstance(job, dict)
            and job.get("owner_id") in {self.owner_id, self.sharing_owner_id}
        ]
        return HostReport(report=report)

    async def local_artifact(self, job_id: str) -> BinaryIO:
        """Refuse independent filesystem artifacts in a Core-backed client."""
        raise CoreRefused("sovereign_operation_unavailable")

    async def local_handoff(self, job_id: str) -> BinaryIO:
        """Refuse independent session files in a Core-backed client."""
        raise CoreRefused("sovereign_operation_unavailable")

    async def metadata(
        self, method: str, path: str, body: dict[str, JsonValue] | None = None
    ) -> bytes:
        """Read at most 8 MiB of public metadata outside the control plane.

        Only the server's fixed invitation/manifest routes call this. It never
        accepts an arbitrary URL, transfers weights or exposes private keys.
        """
        try:
            async with self.http.stream(
                method, "/preservation/" + path, json=body
            ) as response:
                if response.status_code == 404:
                    raise CoreRefused("core_upgrade_required")
                if response.status_code != 200:
                    raise CoreRefused("public_metadata_refused")
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > 8 * 1024**2:
                        raise CoreRefused("public_metadata_too_large")
                return bytes(data)
        except httpx.HTTPError as error:
            raise CoreRefused("host_unavailable") from error

    async def model_store_host(self) -> dict[str, JsonValue]:
        """Name the node that owns this cluster's model store.

        Preservation runs only on that node, so after Core refuses with
        ``configure_model_store_on_this_host`` the page uses this to point the
        operator there. It reads Skulk's existing ``/config`` (which strips
        secrets) and returns only the node name, whether a store is enabled
        and a dashboard link built from the store's reachable address and this
        node's Skulk port. It never returns the store path.
        """
        try:
            async with self.http.stream("GET", "/config") as response:
                if response.status_code != 200:
                    raise CoreRefused("host_unavailable_or_refused")
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > 1024**2:
                        raise CoreRefused("host_response_too_large")
        except httpx.HTTPError as error:
            raise CoreRefused("host_unavailable") from error
        try:
            value: JsonValue = json.loads(data)
        except ValueError as error:
            raise CoreRefused("invalid_host_response") from error
        config = value.get("config") if isinstance(value, dict) else None
        store = config.get("model_store") if isinstance(config, dict) else None
        if not isinstance(store, dict):
            return {"enabled": False, "store_host": None, "dashboard_url": None}
        name = store.get("store_host")
        address = store.get("store_http_host")
        port = self.http.base_url.port
        host = name if isinstance(name, str) and _NODE_NAME.fullmatch(name) else None
        reachable = (
            address
            if isinstance(address, str) and _ADDRESS.fullmatch(address)
            else None
        )
        if reachable is not None and ":" in reachable:
            reachable = "[" + reachable + "]"
        return {
            # Skulk writes no enabled flag on first run. Its ModelStoreConfig
            # defaults to true when a store is configured.
            "enabled": store.get("enabled", host is not None) is True,
            "store_host": host,
            "dashboard_url": f"http://{reachable}:{port}/"
            if host is not None and reachable is not None and port is not None
            else None,
        }

    @staticmethod
    def local_store(store: dict[str, JsonValue]) -> bool:
        """Match the configured host to the computer running this capability."""
        host = store.get("store_host")
        name = socket.gethostname().lower().rstrip(".")
        short = name.partition(".")[0]
        return (
            store.get("enabled") is True
            and isinstance(host, str)
            and bool(short)
            and host.lower().rstrip(".") in {name, short, short + ".local"}
        )

    async def choose_storage_folder(self) -> dict[str, JsonValue]:
        """Show a dialog only where a local selection names the Store's files."""
        if not self.local_store(await self.model_store_host()):
            raise CoreRefused("folder_picker_not_local")
        return await self.folders.choose(library=True, managed=True)

    async def cancel_job(self, job_id: str) -> dict[str, JsonValue]:
        """Check the immutable owner binding before forwarding a stop effect."""
        job = await self.request("GET", "jobs/" + job_id)
        if job.get("owner_id") not in {self.owner_id, self.sharing_owner_id}:
            raise CoreRefused("job_owner_changed")
        return await self.request("POST", "jobs/" + job_id + "/cancel", {})

    def _job_id(self, operation_id: str) -> str:
        return hashlib.sha256(
            (self.owner_id + "\x00" + operation_id).encode()
        ).hexdigest()

    def _input(self, plan: dict[str, JsonValue]) -> dict[str, JsonValue]:
        value = {
            field: plan.get(field)
            for field in (
                "kind",
                "location_id",
                "model_id",
                "generation_id",
                "copy_id",
                "upload_id",
                "historical",
            )
        }
        value["historical"] = plan.get("historical", False)
        value["plan_digest"] = plan["plan_id"]
        return cast(
            dict[str, JsonValue],
            CopyInput.model_validate(value).model_dump(mode="json", exclude_none=True),
        )

    async def _status(self, job: dict[str, JsonValue]) -> OperationStatus:
        from skulk_capability_sdk.operations import OperationStatus, input_digest

        plan = await self.request("GET", "plans/" + cast(str, job["plan_id"]))
        bound_input = self._input(plan)
        for permission in (
            "accept_owner_capture",
            "allow_repository_code",
            "restore_deleted",
        ):
            if job.get(permission):
                bound_input[permission] = job[permission]
        state = job.get("state")
        if state not in {
            "queued",
            "running",
            "cancelling",
            "succeeded",
            "failed",
            "cancelled",
            "interrupted",
        }:
            raise CoreRefused("invalid_host_job")
        # The SDK has no cancelling state: expose running plus the exact stage.
        values = {
            "operation_id": job["operation_id"],
            "state": "running" if state == "cancelling" else state,
            "submission": "accepted",
            "stage": "cancelling" if state == "cancelling" else job["stage"],
            "submitted_at": job["created_at"],
            "updated_at": job["updated_at"],
            "finished_at": job.get("finished_at"),
            "stale": time.time() - cast(int, job["updated_at"]) > 120
            and state in {"queued", "running", "cancelling"},
            "input_digest": input_digest(
                self.owner_id + "/foxlight.preservation.copy@0.2.0", bound_input
            ),
            "input": bound_input,
            "backend_reference": job["job_id"],
            "result": job.get("result"),
            "error": job.get("error_code"),
        }
        return OperationStatus.model_validate_json(json.dumps(values))

    async def operation(self, call: OperationCall) -> Contract:
        """Use SDK plan/start/status/list/cancel/log without a second job runner."""
        from skulk_capability_sdk.operations import (
            OperationLog,
            OperationPage,
            OperationPlan,
        )

        if call.op in {"plan", "start"}:
            selection = CopyInput.model_validate(call.input)
            if call.op == "plan":
                value = cast(
                    dict[str, JsonValue],
                    selection.model_dump(
                        mode="json",
                        exclude={
                            "plan_digest",
                            "accept_owner_capture",
                            "allow_repository_code",
                            "restore_deleted",
                        },
                        exclude_none=True,
                    ),
                )
                plan = await self.request("POST", "plans", value)
                reviewed = CopyInput.model_validate(self._input(plan))
                return OperationPlan(
                    plan_digest=cast(str, plan["plan_id"]),
                    summary=(
                        f"{selection.kind.capitalize()} {plan['model_id']} "
                        f"with {plan['member_count']} required members "
                        f"({plan['size_bytes']} bytes). "
                        f"Publication: {plan.get('publication') or 'not assessed'}. "
                        "Capture acceptance required: "
                        f"{bool(plan.get('requires_owner_acceptance'))}; "
                        "repository code permission required: "
                        f"{bool(plan.get('requires_code_permission'))}. "
                        "Removed aliases needing confirmation: "
                        f"{plan.get('deleted_aliases', [])}. "
                        "Capture keys: "
                        f"{json.dumps(plan.get('publisher_key_ids', []))}."
                    ),
                    expires_at=cast(int, plan["expires_at"]),
                    input=cast(
                        dict[str, JsonValue],
                        reviewed.model_dump(mode="json", exclude_none=True),
                    ),
                )
            if selection.plan_digest is None or call.operation_id is None:
                raise CoreRefused("reviewed_plan_and_operation_id_required")
            retained = await self.request("GET", "plans/" + selection.plan_digest)
            if any(
                retained.get(field, False if field == "historical" else None)
                != getattr(selection, field)
                for field in (
                    "kind",
                    "location_id",
                    "model_id",
                    "generation_id",
                    "copy_id",
                    "upload_id",
                    "historical",
                )
            ):
                raise CoreRefused("reviewed_selection_changed")
            return await self._status(
                await self.request(
                    "POST",
                    "jobs",
                    {
                        "plan_id": selection.plan_digest,
                        "operation_id": call.operation_id,
                        "owner_id": self.owner_id,
                        **(
                            {"accept_owner_capture": True}
                            if selection.accept_owner_capture
                            else {}
                        ),
                        **(
                            {"allow_repository_code": True}
                            if selection.allow_repository_code
                            else {}
                        ),
                        **(
                            {"restore_deleted": True}
                            if selection.restore_deleted
                            else {}
                        ),
                    },
                )
            )
        if call.op == "list":
            page = await self.request("GET", f"library?offset={call.offset or 0}")
            jobs = page.get("jobs")
            if not isinstance(jobs, list):
                raise CoreRefused("invalid_host_page")
            selected = [
                job
                for job in jobs
                if isinstance(job, dict) and job.get("owner_id") == self.owner_id
            ]
            observations = await asyncio.gather(
                *(self._status(cast(dict[str, JsonValue], job)) for job in selected)
            )
            statuses = tuple(
                observation.model_copy(
                    update={"backend_reference": None, "result": None, "input": None}
                )
                for observation in observations
            )

            return OperationPage(
                operations=statuses,
                next_offset=cast(int | None, page.get("next_offset")),
                active=sum(job.state in {"queued", "running"} for job in statuses),
                outstanding=sum(job.state == "interrupted" for job in statuses),
            )
        if call.operation_id is None:
            raise CoreRefused("operation_id_required")
        job_id = self._job_id(call.operation_id)
        job = (
            await self.cancel_job(job_id)
            if call.op == "cancel"
            else await self.request("GET", "jobs/" + job_id)
        )
        if job.get("owner_id") != self.owner_id:
            raise CoreRefused("job_owner_changed")
        if call.op == "log":
            # Core retains safe status rather than arbitrary worker stdout.
            text = (
                f"{job['state']}: {job['stage']}\n" if (call.offset or 0) == 0 else ""
            )
            return OperationLog(
                operation_id=call.operation_id,
                offset=call.offset or 0,
                next_offset=(call.offset or 0) + len(text.encode()),
                truncated=False,
                text=text,
            )
        return await self._status(job)
