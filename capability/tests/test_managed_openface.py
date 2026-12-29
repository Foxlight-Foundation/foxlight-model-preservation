"""Exercise the managed adapter against a synthetic host, without public peers."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from foxlight_preservation_library.client import CoreClient, CoreRefused
from foxlight_preservation_library.contracts import Settings
from foxlight_preservation_library.managed_openface import SCHEMA
from foxlight_preservation_library.server import LibraryServer

MANIFEST, SELECTION, BINDING, PLAN = (c * 64 for c in "abcd")
PUBLIC = {"manifest": MANIFEST, "repository": "example/model", "revision": "b" * 40}
SELECTED = {"manifest": MANIFEST, "selection_id": SELECTION}
APPROVAL = {**SELECTED, "plan_id": PLAN, "public_peers": True}
CATALOG = "https://catalog.example"
DISCOVERY = {
    "manifest": MANIFEST,
    "expected_source": CATALOG,
    "offline": True,
    "request_id": "opaque",
}
SCOPE = {**PUBLIC, "subset": "", "part_index": 0, "part_total": 0}
OFFER = {
    **SCOPE,
    **SELECTED,
    "binding_id": BINDING,
    "source": CATALOG,
    "held_files": 1,
    "archive_files": 2,
    "status": "paused",
}
FILES = {"files": [{"path": "model.bin", "size_bytes": 10}], "next_offset": None}
REVIEW = {
    **OFFER,
    **FILES,
    "selection": SCOPE,
    "size_bytes": 10,
    "plan_id": PLAN,
    "consent_expires": 2000000000,
    "already_shared": False,
    "daily_upload_bytes": 1024,
    "monthly_upload_bytes": None,
}


@pytest.fixture
async def mirror():
    state = {"page": {"openface_sharing": SCHEMA}, "sent": [], "reply": {}, "echo": {}}

    def respond(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            assert request.url.path == "/preservation/mirror"
            return httpx.Response(200, json=state["page"])
        assert request.method == "POST"
        assert request.url.path == "/preservation/mirror/openface"
        body = json.loads(request.content)
        assert set(body) == {"schema_version", "owner_id", "action", "input"}
        assert body["owner_id"] == client.mirror_owner_id
        assert body["schema_version"] == SCHEMA
        state["sent"].append(body.copy())
        del body["input"]
        return httpx.Response(
            200, json={**body, **state["echo"], "result": state["reply"]}
        )

    client = CoreClient(
        Settings(), "local-owner", transport=httpx.MockTransport(respond)
    )
    server = LibraryServer(object(), client, asyncio.get_running_loop())
    try:
        yield server, state
    finally:
        await client.close()


async def test_only_exact_support_enables_the_managed_controls(mirror):
    server, host = mirror
    for page in ({}, {"openface_sharing": True}, {"openface_sharing": "v2"}):
        host["page"] = page
        await server.dispatch("mirror-read", {"offset": 0})
        with pytest.raises(CoreRefused, match="core_upgrade_required"):
            await server.dispatch("mirror-openface", {"action": "read"})
    with pytest.raises(CoreRefused, match="operator_screen_required"):
        await server.dispatch("desktop-community-openface-approve", APPROVAL)
    assert not host["sent"]


@pytest.mark.parametrize(
    "body",
    [
        {"action": "approve", **APPROVAL, "public_peers": item}
        for item in [1, "true", False, None]
    ]
    + [
        {"action": "approve", **SELECTED, "public_peers": True},
        {"action": "approve", **APPROVAL, "selection_id": "not-an-id"},
        {"action": "models", "offset": True},
        {"action": "read", "owner_id": "another"},
        {"action": "stop", "binding_id": "z" * 64},
        {"action": "stop-all", "binding_id": BINDING},
        {"action": "lookup", **DISCOVERY, "selection_id": SELECTION, "url": CATALOG},
        {"action": "search", **DISCOVERY, "query": "../file", "revision": "b" * 40},
        {"action": "files", "binding_id": BINDING, "offset": 10001},
        {"action": "desktop-openface-source", "source": CATALOG},
    ],
)
async def test_invalid_browser_controls_never_reach_the_host(mirror, body):
    server, host = mirror
    await server.dispatch("mirror-read", {})
    with pytest.raises(CoreRefused):
        await server.dispatch("mirror-openface", body)
    assert not host["sent"]


async def test_managed_review_approval_and_independent_stop(mirror):
    server, host = mirror
    await server.dispatch("mirror-read", {})

    async def control(action, body, reply):
        host["reply"] = {**reply, "private_field": "must not reach the page"}
        result = await server.dispatch("mirror-openface", {"action": action, **body})
        assert "private_field" not in result
        assert host["sent"][-1]["action"] == action
        assert host["sent"][-1]["input"] == body
        return result

    state = {"available": False, "can_add": False, "choices": [OFFER]}
    assert await control("read", {}, state) == state
    models = {
        "models": [PUBLIC],
        "openface_source": CATALOG,
        "openface_search": False,
        "next_offset": None,
    }
    assert await control("models", {"offset": 0}, models) == models
    search = {
        **DISCOVERY,
        "query": PUBLIC["repository"],
        "revision": PUBLIC["revision"],
        "offset": 0,
    }
    hits = {"results": [{**OFFER, "size_bytes": 12}], "next_offset": None}
    assert (await control("search", search, hits))["results"][0][
        "selection_id"
    ] == SELECTION
    await control("cancel", {"request_id": "opaque"}, {})
    await control("lookup", {**DISCOVERY, "selection_id": SELECTION}, SELECTED)
    plan = await control("review", {**SELECTED, "offset": 0}, REVIEW)
    assert plan["plan_id"] == PLAN and plan["held_files"] == 1
    binding = {"binding_id": BINDING}
    assert await control("approve", APPROVAL, {**binding, "plan_id": PLAN}) == binding
    assert (
        await control("files", {**binding, "offset": 0}, {**binding, **FILES}) == FILES
    )
    assert (await control("stop", binding, {**binding, "withdrawn": True}))["withdrawn"]
    assert (await control("stop-all", {}, {"withdrawn": True}))["withdrawn"]
    host["page"] = {}
    await server.dispatch("mirror-read", {})
    with pytest.raises(CoreRefused, match="core_upgrade_required"):
        await server.dispatch("mirror-openface", {"action": "approve", **APPROVAL})


@pytest.mark.parametrize(
    ("body", "reply", "echo"),
    [
        ({"action": "stop-all"}, {"withdrawn": True}, {"owner_id": "another"}),
        ({"action": "stop-all"}, {"withdrawn": True}, {"action": "stop"}),
        ({"action": "stop-all"}, {"withdrawn": True}, {"schema_version": "other"}),
        ({"action": "stop-all"}, {"withdrawn": False}, {}),
        ({"action": "stop-all"}, {"withdrawn": 1}, {}),
        ({"action": "stop", "binding_id": BINDING}, {"withdrawn": True}, {}),
        ({"action": "review", **SELECTED}, {**REVIEW, "manifest": PLAN}, {}),
        ({"action": "review", **SELECTED}, {**REVIEW, "selection_id": PLAN}, {}),
        ({"action": "review", **SELECTED}, {**REVIEW, "daily_upload_bytes": -1}, {}),
        (
            {"action": "approve", **APPROVAL},
            {"binding_id": BINDING, "plan_id": MANIFEST},
            {},
        ),
        ({"action": "read"}, {"available": True, "can_add": True, "choices": [{}]}, {}),
        ({"action": "read"}, {"too_large": "x" * (512 * 1024)}, {}),
    ],
)
async def test_mismatched_or_incomplete_receipts_are_refused(mirror, body, reply, echo):
    server, host = mirror
    await server.dispatch("mirror-read", {})
    host.update(reply=reply, echo=echo)
    with pytest.raises(CoreRefused):
        await server.dispatch("mirror-openface", body)
