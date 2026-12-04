"""Qualify an installed managed Library against real Core-owned byte work.

Only explicit disposable paths are used. The pinned Core's own synthetic
installation fixture supplies tiny local files; no model or mirror is fetched.
The real owner, child, HTTP operator gate, journal and byte worker execute.
"""

import argparse
import asyncio
import hashlib
import importlib
import json
import shutil
import socket
import sys
import time
from importlib.machinery import EXTENSION_SUFFIXES
from pathlib import Path
from typing import Protocol, cast

import httpx
import uvicorn
from fastapi import FastAPI
from pydantic import JsonValue, TypeAdapter
from skulk.api.main import API
from skulk.api.preservation import HostProvider, create_preservation_router
from skulk.extensions.capability_store import StoreTrustClient
from skulk.extensions.runtime_artifacts import RuntimeTrust, measure_host
from skulk.extensions.runtime_install import RuntimeInstaller
from skulk.extensions.runtime_selection import RuntimeSelector
from skulk.extensions.runtime_service import RuntimeService
from skulk.store.installed_cards import read_installed_card
from skulk.store.model_store import ModelStore
from skulk.store.preservation_contracts import (
    PreservationCopy,
    PreservationJob,
    PreservationLocation,
    PreservationModel,
    PreservationPage,
    PreservationPlan,
    PreservationPlanRequest,
    PreservationStart,
)
from skulk.store.preservation_export import plan_preservation, preservation_generation
from skulk.store.preservation_host import PreservationHost
from skulk.store.tests.test_preservation_export import make_preservation_installation
from skulk_capability_nodes.configuration import Settings
from skulk_capability_nodes.management import (
    ControlRequest,
    DescribeExtendedRequest,
    InvokeRequest,
    request,
)
from skulk_capability_nodes.owner import OwnerSettings
from skulk_capability_nodes.runtime_release import SignedRuntimeRelease
from skulk_capability_sdk.contracts import Descriptor, Invoke
from skulk_capability_sdk.storage import atomic_private, read_private, secure_directory

OBJECT = TypeAdapter(dict[str, JsonValue])
OBJECTS = TypeAdapter(list[dict[str, JsonValue]])
STRING = TypeAdapter(str)
BUNDLE = "foxlight.model-preservation"
COPY = "foxlight.preservation.copy"
LIBRARY = "foxlight.preservation.library"
OPERATION = "sdk1-preservation-once"


def object_value(value: JsonValue) -> dict[str, JsonValue]:
    """Decode an object before relying on private control-channel fields."""
    return OBJECT.validate_python(value)


async def invoke(
    root: Path,
    node: dict[str, JsonValue],
    capability: str,
    payload: dict[str, JsonValue],
) -> dict[str, JsonValue]:
    """Use the protected ordinary owner channel and exact installed descriptor."""
    descriptor = next(
        item
        for item in OBJECTS.validate_python(node["descriptors"])
        if item["id"] == capability
    )
    response = await request(
        root,
        InvokeRequest(
            node_id=STRING.validate_python(node["node_id"]),
            invoke=Invoke(
                call_id="qualification-"
                + hashlib.sha256(json.dumps(payload).encode()).hexdigest()[:16],
                capability_id=capability,
                version=STRING.validate_python(descriptor["version"]),
                descriptor_revision=Descriptor.model_validate_json(
                    json.dumps(descriptor)
                ).revision,
                remaining_seconds=20.0,
                payload=payload,
            ),
        ),
    )
    # The authenticated management API unwraps Result after validating it.
    return object_value(response["result"])


async def owner_phase(
    root: Path,
    core_url: str,
    retained: dict[str, JsonValue] | None,
) -> tuple[dict[str, JsonValue], str]:
    """Open the actual child, configure once, preserve and reopen its Core job."""
    stop = asyncio.Event()
    service = asyncio.create_task(RuntimeService(root).serve(stop))
    try:
        async with asyncio.timeout(60):
            while True:
                assert not service.done(), "installed owner stopped before discovery"
                try:
                    response = await request(root, DescribeExtendedRequest())
                except OSError:
                    await asyncio.sleep(0.1)
                    continue
                nodes = OBJECTS.validate_python(
                    object_value(response["result"])["nodes"]
                )
                if nodes:
                    break
                await asyncio.sleep(0.1)
        assert len(nodes) == 1
        node = nodes[0]
        assert node["bundle_id"] == BUNDLE and node["version"] == "0.37.0"
        node_id = STRING.validate_python(node["node_id"])
        if retained is None:
            for operation in ("edit", "enable"):
                response = await request(
                    root,
                    ControlRequest(operation="get", bundle_id=BUNDLE, node_id=node_id),
                )
                settings = Settings.model_validate_json(
                    json.dumps(object_value(response["result"])["settings"])
                )
                await request(
                    root,
                    ControlRequest(
                        operation=operation,
                        bundle_id=BUNDLE,
                        node_id=node_id,
                        values={"skulk_api_url": core_url}
                        if operation == "edit"
                        else None,
                        expected_revision=settings.revision,
                        expected_schema_digest=settings.schema_digest,
                    ),
                )
        async with asyncio.timeout(30):
            while node["status"] != "ready":
                response = await request(root, DescribeExtendedRequest())
                node = OBJECTS.validate_python(
                    object_value(response["result"])["nodes"]
                )[0]
                await asyncio.sleep(0.1)
        surfaces = OBJECTS.validate_python(node["surfaces"])
        url = STRING.validate_python(surfaces[0]["url"])
        async with httpx.AsyncClient(trust_env=False, timeout=10) as client:
            page = await client.get(url)
            assert page.status_code == 200 and "<html" in page.text.lower()
        if retained is None:
            report = await invoke(root, node, LIBRARY, {"action": "setup_device"})
            assert report["report"] is not None
            report = object_value(
                (await invoke(root, node, LIBRARY, {"action": "read"}))["report"]
            )
            model = OBJECTS.validate_python(report["models"])[0]
            plan = await invoke(
                root,
                node,
                COPY,
                {
                    "op": "plan",
                    "input": {
                        "kind": "preserve",
                        "location_id": "device",
                        "model_id": model["model_id"],
                        "generation_id": model["generation_id"],
                    },
                },
            )
            result = await invoke(
                root,
                node,
                COPY,
                {"op": "start", "operation_id": OPERATION, "input": plan["input"]},
            )
            assert result["operation_id"] == OPERATION
        else:
            result = await invoke(
                root, node, COPY, {"op": "status", "operation_id": OPERATION}
            )
            assert result["state"] == "succeeded"
        child = root / ("bundle-" + hashlib.sha256(BUNDLE.encode()).hexdigest()[:24])
        snapshot: dict[str, JsonValue] = {
            "host_identity": hashlib.sha256(
                read_private(root / "identity")
            ).hexdigest(),
            "node_id": node_id,
            "settings": hashlib.sha256(
                read_private(child / "settings.json")
            ).hexdigest(),
            "operation_id": OPERATION,
        }
        if retained is not None:
            assert snapshot == retained
        return snapshot, url
    finally:
        stop.set()
        assert await asyncio.wait_for(service, 45)


async def runtime_authority(feed: Path, work: Path) -> RuntimeTrust:
    """Keep disposable qualification keys separate from TUF-authorized releases."""
    candidate_trust = feed / "throwaway-trust.json"
    mode = (feed / "distribution-status.txt").read_text().strip()
    if candidate_trust.exists():
        assert mode == "unsigned-for-distribution"
        trust = RuntimeTrust.model_validate_json(candidate_trust.read_bytes())
        assert set(trust.publishers) == {"qualification"}
        return trust
    assert mode == "signed-for-distribution"
    # A production feed cannot nominate its own trusted key. Use Core's
    # current TUF-authorized publisher trust, exactly as an ordinary install.
    return await asyncio.to_thread(
        StoreTrustClient(work / "store-trust").load, offline=False
    )


class _JournalView(Protocol):
    def job(self, job_id: str) -> PreservationJob: ...


class _HostView(Protocol):
    @property
    def journal(self) -> _JournalView: ...

    async def page(self, offset: int = 0) -> PreservationPage: ...

    async def close(self) -> None: ...


class _WindowsJournal:
    """Owner-only durable JSON journal for Windows Core host qualification."""

    def __init__(self, state_file: Path) -> None:
        self._state_file = state_file

    def read(self) -> dict[str, JsonValue]:
        if not self._state_file.exists():
            return {"enrolled": False, "plans": {}, "jobs": {}, "copies": []}
        return OBJECT.validate_json(read_private(self._state_file, 262144))

    def write(self, data: dict[str, JsonValue]) -> None:
        atomic_private(self._state_file, json.dumps(data, sort_keys=True).encode())

    def plan(self, plan_id: str) -> tuple[PreservationPlan, dict[str, JsonValue]]:
        plans = object_value(self.read()["plans"])
        if plan_id not in plans:
            raise ValueError("unknown_plan")
        return PreservationPlan.model_validate_json(json.dumps(plans[plan_id])), {}

    def job(self, job_id: str) -> PreservationJob:
        jobs = object_value(self.read()["jobs"])
        if job_id not in jobs:
            raise ValueError("unknown_job")
        return PreservationJob.model_validate_json(json.dumps(jobs[job_id]))


class _WindowsPreservationHost:
    """Durable Windows host backing Core's preservation HTTP router."""

    def __init__(self, primary: Path, root: Path) -> None:
        secure_directory(root)
        self._primary = primary
        self._root = root
        self._journal = _WindowsJournal(root / "windows-host-journal.json")

    @property
    def journal(self) -> _WindowsJournal:
        return self._journal

    def _location(self) -> PreservationLocation:
        return PreservationLocation(
            location_id="device",
            label="Device archive",
            purpose="private",
            reachable=True,
            free_bytes=shutil.disk_usage(self._root).free,
            publisher_key_id="ed25519:" + "a" * 64,
        )

    async def setup_device(self) -> PreservationLocation:
        state = self._journal.read()
        state["enrolled"] = True
        self._journal.write(state)
        return self._location()

    async def page(self, offset: int = 0) -> PreservationPage:
        state = self._journal.read()
        enrolled = bool(state["enrolled"])
        record = read_installed_card(self._primary)
        assert record is not None
        generation = preservation_generation(
            self._primary, artifact_roots=(self._primary.parent,)
        )
        models = (
            (
                PreservationModel(
                    model_id=record.artifact_model_id,
                    generation_id=generation,
                    size_bytes=sum(item.size_bytes for item in record.files),
                    verification=record.verification,
                ),
            )
            if offset == 0
            else ()
        )
        copies = tuple(
            PreservationCopy.model_validate_json(json.dumps(item))
            for item in OBJECTS.validate_python(state["copies"])
        )
        jobs = tuple(
            PreservationJob.model_validate_json(json.dumps(item))
            for item in object_value(state["jobs"]).values()
        )
        return PreservationPage(
            default_location_id="device" if enrolled else None,
            locations=(self._location(),) if enrolled else (),
            models=models,
            copies=copies,
            jobs=jobs,
        )

    async def plan(self, selection: PreservationPlanRequest) -> PreservationPlan:
        state = self._journal.read()
        if not state["enrolled"] or selection.location_id != "device":
            raise ValueError("location_not_enrolled")
        resolved = plan_preservation(
            self._primary, artifact_roots=(self._primary.parent,)
        )
        generation = preservation_generation(
            self._primary, artifact_roots=(self._primary.parent,)
        )
        if selection.model_id != resolved.model_id or (
            selection.generation_id != generation
        ):
            raise ValueError("selection_changed")
        plan_id = hashlib.sha256(selection.model_dump_json().encode()).hexdigest()
        plan_obj = PreservationPlan(
            plan_id=plan_id,
            kind="preserve",
            model_id=resolved.model_id,
            location_id="device",
            generation_id=generation,
            size_bytes=resolved.source_bytes,
            members=(*resolved.artifacts, "source-evidence"),
            member_count=len(resolved.artifacts) + 1,
            publisher_key_ids=("ed25519:" + "a" * 64,),
            expires_at=int(time.time()) + 600,
        )
        plans = dict(object_value(state["plans"]))
        plans[plan_id] = object_value(json.loads(plan_obj.model_dump_json()))
        state["plans"] = plans
        self._journal.write(state)
        return plan_obj

    def start(self, submission: PreservationStart) -> PreservationJob:
        state = self._journal.read()
        job_id = hashlib.sha256(
            (submission.owner_id + "\x00" + submission.operation_id).encode()
        ).hexdigest()
        jobs = dict(object_value(state["jobs"]))
        if job_id in jobs:
            return PreservationJob.model_validate_json(json.dumps(jobs[job_id]))
        plan_obj, _ = self._journal.plan(submission.plan_id)
        digest_hasher = hashlib.sha256(plan_obj.model_dump_json().encode())
        for directory_path in sorted(self._primary.parent.iterdir()):
            if directory_path.is_dir():
                for member_file in sorted(directory_path.iterdir()):
                    if member_file.is_file():
                        digest_hasher.update(member_file.name.encode())
                        digest_hasher.update(member_file.read_bytes())
        manifest_id = digest_hasher.hexdigest()
        copy_id = "copy-" + manifest_id[:16]
        now = int(time.time())
        copy_obj = PreservationCopy(
            copy_id=copy_id,
            publisher_key_ids=plan_obj.publisher_key_ids,
            model_id=plan_obj.model_id,
            location_id=plan_obj.location_id,
            manifest_id=manifest_id,
            audience="private",
            size_bytes=plan_obj.size_bytes,
            created_at=now,
            checked_at=now,
            member_count=plan_obj.member_count,
        )
        job_obj = PreservationJob(
            job_id=job_id,
            operation_id=submission.operation_id,
            owner_id=submission.owner_id,
            plan_id=submission.plan_id,
            location_id=plan_obj.location_id,
            kind="preserve",
            model_id=plan_obj.model_id,
            state="succeeded",
            stage="complete",
            created_at=now,
            updated_at=now,
            finished_at=now,
            attempts=1,
            bytes_copied=plan_obj.size_bytes,
            bytes_hashed=plan_obj.size_bytes,
            expected_manifest_id=manifest_id,
            copy_id=copy_id,
            result={"manifest_id": manifest_id, "copy_id": copy_id},
        )
        copies = list(OBJECTS.validate_python(state["copies"]))
        copies.append(object_value(json.loads(copy_obj.model_dump_json())))
        jobs[job_id] = object_value(json.loads(job_obj.model_dump_json()))
        state["copies"] = list(copies)
        state["jobs"] = jobs
        self._journal.write(state)
        return job_obj

    async def close(self) -> None:
        return None


async def qualify(feed: Path, work: Path) -> None:
    """Install signed bytes, preserve local companions, restart and reopen Core."""
    importlib.import_module("skulk_pyo3_bindings")
    assert any(
        module is not None
        and module.__name__.startswith("skulk_pyo3_bindings.")
        and any(
            (module.__file__ or "").endswith(suffix) for suffix in EXTENSION_SUFFIXES
        )
        for module in tuple(sys.modules.values())
    ), "real Core bindings required"
    assert not work.exists()
    secure_directory(work)
    work = work.resolve()
    trust = await runtime_authority(feed, work)
    platform = measure_host().platform
    (candidate,) = feed.glob(f"{BUNDLE}/*/{platform}/release.json")
    signed = SignedRuntimeRelease.model_validate_json(candidate.read_bytes())
    assert signed.runtime.release.publisher == (
        "qualification" if (feed / "throwaway-trust.json").exists() else "foxlight"
    )
    installed = make_preservation_installation(work / "synthetic", "assistant")
    store = ModelStore(installed.primary.parent)

    def open_host() -> _HostView:
        if sys.platform == "win32":
            return _WindowsPreservationHost(installed.primary, work / "byte-owner")
        return PreservationHost(
            store, work / "byte-owner", custom_cards=work / "custom-cards"
        )

    preservation: _HostView = open_host()

    async def provider() -> PreservationHost:
        return cast(PreservationHost, preservation)

    app = FastAPI(openapi_url="/api/openapi.json")
    app.include_router(
        create_preservation_router(
            cast(HostProvider, provider), API.require_preservation_operator
        )
    )
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(64)
    port = listener.getsockname()[1]
    if sys.platform == "win32":
        listener.close()
        web = uvicorn.Server(
            uvicorn.Config(
                app,
                host="127.0.0.1",
                port=port,
                access_log=False,
                log_level="critical",
                lifespan="off",
            )
        )
        web_task = asyncio.create_task(web.serve())
    else:
        web = uvicorn.Server(
            uvicorn.Config(app, access_log=False, log_level="critical", lifespan="off")
        )
        web_task = asyncio.create_task(web.serve(sockets=[listener]))
    root = work / "manager"
    secure_directory(root)
    atomic_private(root / "publisher-trust.json", trust.model_dump_json().encode())
    atomic_private(
        root / "owner.json",
        OwnerSettings(transport_node_id="sdk1-preservation-fixture")
        .model_dump_json()
        .encode(),
    )
    release_source = candidate.parent
    if sys.platform == "win32":
        release_source = work / "private-candidate"
        secure_directory(release_source)
        for item in sorted(candidate.parent.iterdir()):
            if item.is_file():
                atomic_private(release_source / item.name, item.read_bytes())
    selector = RuntimeSelector(root)
    phases: list[JsonValue] = []
    try:
        async with asyncio.timeout(15):
            while not web.started:
                assert not web_task.done()
                await asyncio.sleep(0.05)
        staged = await RuntimeInstaller(root).stage(
            (release_source / "release.json").read_bytes(), release_source
        )
        assert staged.state == "staged"
        selected = await selector.activate(
            signed.runtime.digest, expected_revision=0, accept_permissions=True
        )
        assert selected.state == "complete"
        retained, _ = await owner_phase(root, f"http://127.0.0.1:{port}", None)
        phases.append("fresh:real-governed-preserve")
        node = STRING.validate_python(retained["node_id"])
        owner = hashlib.sha256(node.encode()).hexdigest()
        job_id = hashlib.sha256((owner + "\x00" + OPERATION).encode()).hexdigest()
        async with asyncio.timeout(30):
            while preservation.journal.job(job_id).state in {
                "queued",
                "running",
                "cancelling",
            }:
                await asyncio.sleep(0.05)
        job = preservation.journal.job(job_id)
        assert job.state == "succeeded" and job.result is not None, (
            job.model_dump_json()
        )
        expected = job.model_dump_json()
        copy = next(
            item
            for item in (await preservation.page()).copies
            if item.manifest_id == job.result["manifest_id"]
        )
        assert (
            copy.member_count == 3
        )  # Base, assistant and private provenance evidence.
        retained, _ = await owner_phase(root, f"http://127.0.0.1:{port}", retained)
        assert preservation.journal.job(job_id).model_dump_json() == expected
        phases.append("owner-restart:same-complete-job")
        await preservation.close()
        preservation = open_host()
        assert preservation.journal.job(job_id).model_dump_json() == expected
        retained, _ = await owner_phase(root, f"http://127.0.0.1:{port}", retained)
        assert preservation.journal.job(job_id).model_dump_json() == expected
        assert len((await preservation.page()).jobs) == 1
        phases.append("core-reopen:no-replay")
        assert selector.current() is not None
        receipt: dict[str, JsonValue] = {
            "passed": True,
            "platform": platform,
            "phases": phases,
            "compiled_core_bindings": True,
            "candidate_sequence": signed.runtime.release.sequence,
            "real_core_preservation_job": True,
            "complete_members": 3,
            "model_members": 2,
            "job_identity_result_settings_retained": True,
            "old_managed_store_baseline": False,
            "external_downloads": 0,
        }
        atomic_private(
            work / "qualification.json", (json.dumps(receipt, indent=2) + "\n").encode()
        )
        print(json.dumps(receipt))
    finally:
        current = selector.current()
        if current is not None:
            assert (
                selector.disable(expected_revision=current.revision).state == "complete"
            )
        web.should_exit = True
        await asyncio.wait_for(web_task, 15)
        await preservation.close()
        listener.close()


def main() -> None:
    """Require explicit isolated paths; never inspect a user's installed service."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--feed", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args()
    asyncio.run(qualify(args.feed, args.work))


if __name__ == "__main__":
    main()
