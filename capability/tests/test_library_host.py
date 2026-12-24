"""Managed Library discovery never infers storage from the inference Model Store."""

from __future__ import annotations

import httpx
import pytest

from foxlight_preservation_library.client import CoreClient, CoreRefused
from foxlight_preservation_library.contracts import Settings


def client_for(reply: httpx.Response, seen: list[str] | None = None) -> CoreClient:
    def respond(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request.method + " " + request.url.path)
        return reply

    return CoreClient(
        Settings(), "library-local", transport=httpx.MockTransport(respond)
    )


def status(state="ready", local=False):
    return {
        "state": state,
        "revision": 3,
        "host": {
            "install_id": "a" * 32,
            "name": "Studio Mac",
            "this_node": local,
            "online": True,
            "can_hold": True,
            "dashboard_url": "http://192.0.2.10:52415/",
        }
        if state == "ready"
        else None,
        "computers": [],
    }


async def test_discovers_library_without_reading_store_config() -> None:
    seen: list[str] = []
    client = client_for(httpx.Response(200, json=status()), seen)
    try:
        placement = await client.library_host()
        assert placement.host.name == "Studio Mac"
        assert not placement.host.this_node
        assert seen == ["GET /store/sovereign/host"]
    finally:
        await client.close()


@pytest.mark.parametrize("state", ["unreachable", "conflict", "unconfigured", "ready"])
async def test_remote_or_unavailable_owner_never_opens_picker(state) -> None:
    client = client_for(httpx.Response(200, json=status(state)))
    try:
        with pytest.raises(CoreRefused, match="folder_picker_not_local"):
            await client.choose_storage_folder()
    finally:
        await client.close()


@pytest.mark.parametrize(
    "change",
    [
        {"host": None},
        {"revision": True},
        {"state": "unconfigured"},
        {"state": "other"},
        {"host": {"name": "here", "install_id": "a" * 32, "this_node": "true"}},
        {
            "computers": [
                {
                    "name": "Mac",
                    "install_id": "abc",
                    "this_node": False,
                    "online": True,
                    "can_hold": True,
                }
            ]
            * 2
        },
    ],
)
async def test_invalid_inventory_is_never_treated_as_first_run(change) -> None:
    client = client_for(httpx.Response(200, json=status() | change))
    try:
        with pytest.raises(CoreRefused, match="invalid_host_response"):
            await client.library_host()
    finally:
        await client.close()


@pytest.mark.parametrize(
    "code,error",
    [
        (404, "library_host_update_required"),
        (409, "library_host_changed"),
        (409, "library_drive_unavailable"),
        (409, "library_drive_unsupported"),
        (503, "library_host_unreachable"),
    ],
)
async def test_only_known_refusals_reach_the_screen(code, error) -> None:
    client = client_for(httpx.Response(code, json={"error": {"message": error}}))
    try:
        with pytest.raises(CoreRefused, match=error):
            await client.library_host()
    finally:
        await client.close()


async def test_no_fallback_after_failed_host_read() -> None:
    seen: list[str] = []
    client = client_for(httpx.Response(500, json={"detail": "unsafe /path"}), seen)
    try:
        with pytest.raises(CoreRefused, match="^host_unavailable_or_refused$"):
            await client.library_host()
        assert seen == ["GET /store/sovereign/host"]
    finally:
        await client.close()


async def test_two_installations_follow_one_library_when_the_store_moves() -> None:
    """Both plugin processes ask their own Core, never the machine with the store."""
    config = {"store_host": "inference"}
    calls: list[str] = []

    def client_on(node: str) -> CoreClient:
        def endpoint(request: httpx.Request) -> httpx.Response:
            calls.append(request.url.path)
            if request.url.path == "/config":
                return httpx.Response(200, json={"config": {"model_store": config}})
            assert request.url.path == "/store/sovereign/host"
            return httpx.Response(200, json=status(local=node == "library"))

        return CoreClient(Settings(), node, transport=httpx.MockTransport(endpoint))

    owner, other = client_on("library"), client_on("other")
    try:
        for store in ("inference", "other", None):
            config["store_host"] = store
            on_drive = await owner.library_host()
            remote = await other.library_host()
            assert on_drive.host.this_node and not remote.host.this_node
            assert on_drive.host.install_id == remote.host.install_id == "a" * 32
            assert on_drive.host.name == remote.host.name == "Studio Mac"
        assert calls == ["/store/sovereign/host"] * 6
    finally:
        await owner.close()
        await other.close()


async def test_desktop_never_contacts_skulk_for_its_library_computer() -> None:
    """The independent desktop profile does not participate in host discovery."""
    from foxlight_preservation_library.desktop import DesktopClient

    # Refusal must happen before any use of a configured network client.
    desktop = DesktopClient.__new__(DesktopClient)
    with pytest.raises(CoreRefused, match="sovereign_operation_unavailable"):
        await desktop.library_host()


async def test_review_and_create_through_operator_screen(monkeypatch) -> None:
    """A remote screen selects a drive by ID, without changing the Model Store."""
    import asyncio
    import json

    pytest.importorskip("skulk_capability_sdk")
    from skulk_capability_sdk.contracts import Startup

    from foxlight_preservation_library.contracts import build_manifest
    from foxlight_preservation_library.server import CONTROL_TIMEOUTS, LibraryServer

    owner = status()["host"] | {"install_id": "id?&=", "name": "Studio"}
    local = status(local=True)["host"] | {"name": "Office"}
    state = status("unconfigured") | {
        "computers": [owner, local],
        "other_libraries": [],
    }
    target = {"install_id": owner["install_id"]}
    drive = {
        "drive_id": "external",
        "name": "Big Drive",
        "kind": "external",
        "free_bytes": 2000,
        "total_bytes": 4000,
        "can_hold": True,
        "reason": None,
    }
    review = target | {
        "computer": "Studio",
        "drive": "Big Drive",
        "folder": "Sovereign Library",
        "creates_folder": True,
        "review_id": "review:a",
        "free_bytes": 2000,
        "expires_at": 1880000000,
    }
    confirmed = target | {"review_id": "review:a", "expected_revision": 3}
    effects = []

    def endpoint(req: httpx.Request) -> httpx.Response:
        assert req.url.path.startswith("/store/sovereign/host")
        path = req.url.path.removeprefix("/store/sovereign/host")
        if path == "":
            assert req.method == "GET"
            return httpx.Response(200, json=state)
        if path == "/drives":
            assert req.method == "GET" and dict(req.url.params) == target
            return httpx.Response(200, json=target | {"drives": [drive]})
        body = json.loads(req.content)
        effects.append((path, body))
        if path == "/review":
            assert req.extensions["timeout"]["read"] == 10
            assert body == target | {"drive_id": "external"}
            return httpx.Response(200, json=review)
        assert path == "/create" and body == confirmed
        assert (
            req.extensions["timeout"]["read"] == 30 < CONTROL_TIMEOUTS["library-create"]
        )
        state.update(state="ready", revision=4, host=owner)
        return httpx.Response(200, json=state)

    client = CoreClient(Settings(), "operator", transport=httpx.MockTransport(endpoint))
    startup = Startup(
        socket="/tmp/unused-test-socket",
        token="f" * 64,
        node_id="test",
        host_id="host",
        transport_id="transport",
        manifest=build_manifest(executable="/bin/known", executable_sha256="a" * 64),
    )
    app = LibraryServer(startup, client, asyncio.get_running_loop())
    monkeypatch.setattr(app, "_bind_hosts", lambda: ("127.0.0.1",))
    monkeypatch.setattr(app, "advertised_host", lambda: "127.0.0.1")
    monkeypatch.setattr(app, "peer_allowed", lambda address: address == "127.0.0.1")
    app.start()
    try:
        async with httpx.AsyncClient(
            base_url=app.url + "api/",
            trust_env=False,
            headers={"X-Preservation-Action": "operator"},
        ) as screen:
            first = await screen.get("library-host")
            assert "dashboard_url" not in first.text
            assert first.json()["can_choose"] is True
            assert [c["can_pick"] for c in first.json()["computers"]] == [False, True]
            assert (await screen.post("library-drives", json=target)).json()[
                "drives"
            ] == [drive]
            assert (await screen.post("library-choose", json=target)).json() == {
                "error": "folder_picker_not_local"
            }
            assert (
                await screen.post(
                    "library-review", json=target | {"path": "/not-allowed"}
                )
            ).is_error
            assert (
                await screen.post("library-create", json=confirmed | {"replace": True})
            ).is_error
            assert (
                await screen.post(
                    "library-create", json=confirmed, headers={"Forwarded": "for=local"}
                )
            ).status_code == 403
            assert not effects
            choice = target | {"drive_id": "external"}
            assert (await screen.post("library-review", json=choice)).json() == review
            assert (await screen.post("library-create", json=confirmed)).json() == {
                "created": True
            }
            after = (await screen.get("library-host")).json()
            assert after["name"] == "Studio" and after["storage_access"] == "read"
            assert (await screen.post("library-create", json=confirmed)).json() == {
                "error": "library_host_changed"
            }
            assert (
                await screen.post(
                    "library-create", json=confirmed | {"expected_revision": 4}
                )
            ).status_code == 403
            assert effects == [("/review", choice), ("/create", confirmed)]
    finally:
        await asyncio.to_thread(app.close)
        await client.close()


@pytest.mark.parametrize("cancel", [True, False])
async def test_local_review_only_uses_the_native_choice(monkeypatch, cancel) -> None:
    """A cancelled chooser never contacts the review or create endpoint."""
    import json

    from foxlight_preservation_library.library_host import library_control

    local = status(local=True)["host"]
    target = {"install_id": local["install_id"]}
    seen = []

    def endpoint(req: httpx.Request) -> httpx.Response:
        if req.method == "GET":
            return httpx.Response(
                200, json=status("unconfigured") | {"computers": [local]}
            )
        assert req.url.path == "/store/sovereign/host/review"
        seen.append(json.loads(req.content))
        return httpx.Response(
            200,
            json=target
            | {
                "computer": "Studio",
                "drive": "Drive",
                "folder": "Sovereign Library",
                "creates_folder": True,
                "free_bytes": 30,
                "expires_at": 123,
                "review_id": "r",
            },
        )

    async def pick(*, library: bool, managed: bool):
        assert library and managed
        return {"path": None if cancel else "/mounted/Sovereign Library"}

    client = CoreClient(Settings(), "test", transport=httpx.MockTransport(endpoint))
    monkeypatch.setattr(client.folders, "choose", pick)
    try:
        result = await library_control(
            client.http, client.folders, "library-choose", target
        )
        if cancel:
            assert result == {"cancelled": True}
            assert not seen
        else:
            assert result["review_id"] == "r" and "path" not in result
            assert seen == [target | {"path": "/mounted/Sovereign Library"}]
    finally:
        await client.close()
