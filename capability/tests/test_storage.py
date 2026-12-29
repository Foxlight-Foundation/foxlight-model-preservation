"""Real ticket-scoped setup controls preserve the governed copy boundary."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from foxlight_preservation_library.client import CoreClient, CoreRefused
from foxlight_preservation_library.contracts import CopyInput, Settings
from foxlight_preservation_library.server import LibraryServer


async def test_exact_operator_folder_controls_cross_the_real_local_listener() -> None:
    seen: list[tuple[str, object]] = []

    def core(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"location_id": "folder_abc"})

    client = CoreClient(
        Settings(), "library-local", transport=httpx.MockTransport(core)
    )
    server = LibraryServer(None, client, asyncio.get_running_loop())
    server.start()
    try:
        async with httpx.AsyncClient(trust_env=False) as browser:
            for action, body, target in (
                (
                    "folder-review",
                    {"path": "/mounted/private-models", "label": "My NAS"},
                    "setup/folder/review",
                ),
                (
                    "folder-setup",
                    {"review_id": "a" * 64, "confirmed": True},
                    "setup/folder",
                ),
                ("storage-default", {"location_id": "folder_abc"}, "setup/default"),
            ):
                reply = await browser.post(
                    server.url + "api/" + action,
                    json=body,
                    headers={"X-Preservation-Action": "operator"},
                )
                assert reply.status_code == 200
                assert seen[-1] == ("/preservation/" + target, body)
            for action, body in (
                (
                    "folder-setup",
                    {"review_id": "a" * 64, "confirmed": True, "path": "/another"},
                ),
                ("storage-default", {"location_id": "../outside"}),
                (
                    "folder-review",
                    {
                        "path": "/mounted/private-models",
                        "label": "My NAS",
                        "owner_id": "arbitrary",
                    },
                ),
            ):
                reply = await browser.post(
                    server.url + "api/" + action,
                    json=body,
                    headers={"X-Preservation-Action": "operator"},
                )
                assert reply.status_code == 409
            assert len(seen) == 3
            assert not any(path.endswith("/jobs") for path, _ in seen)
            assert "path" not in CopyInput.model_fields
    finally:
        await asyncio.to_thread(server.close)
        await client.close()


@pytest.mark.parametrize(
    "path", ["setup/folder/review", "setup/folder", "setup/default"]
)
async def test_older_core_storage_routes_explain_upgrade(path: str) -> None:
    client = CoreClient(
        Settings(),
        "library-local",
        transport=httpx.MockTransport(lambda _: httpx.Response(404)),
    )
    try:
        with pytest.raises(CoreRefused, match="core_upgrade_required"):
            await client.request("POST", path, {})
    finally:
        await client.close()


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ({"detail": "storage_unavailable"}, "storage_unavailable"),
        (
            {"error": {"message": "storage_unavailable", "type": "Conflict"}},
            "storage_unavailable",
        ),
        (
            {"error": {"message": "private path /operator/keys"}},
            "host_unavailable_or_refused",
        ),
    ],
)
async def test_actual_core_and_legacy_error_envelopes_keep_only_bounded_codes(
    body: dict[str, object], expected: str
) -> None:
    client = CoreClient(
        Settings(),
        "library-local",
        transport=httpx.MockTransport(lambda _: httpx.Response(409, json=body)),
    )
    try:
        with pytest.raises(CoreRefused, match=expected):
            await client.request("POST", "plans", {})
    finally:
        await client.close()


def placement(name: str, *, local: bool) -> dict[str, object]:
    """The selected Library can be on a node with no Model Store."""
    return {
        "state": "ready" if name else "unreachable",
        "revision": 2,
        "host": {
            "name": name,
            "this_node": local,
            "online": True,
            "can_hold": True,
            "install_id": "b" * 32,
            "dashboard_url": "http://192.0.2.18:52415/",
        }
        if name
        else None,
        "computers": [],
    }


async def test_local_picker_uses_the_system_dialog_before_any_setup(
    tmp_path, monkeypatch
) -> None:
    """An operator can choose a mounted volume without sending Core a path."""
    import socket
    import sys

    from foxlight_preservation_library import folder_picker

    seen: list[str] = []
    commands: list[tuple[str, ...]] = []
    local = True
    selected = tmp_path / "My drive"
    selected.mkdir()

    def core(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(200, json=placement("studio", local=local))

    spawn = asyncio.create_subprocess_exec

    async def choose(*args, **kwargs):
        commands.append(args)
        return await spawn(
            sys.executable,
            "-c",
            # Both native pickers emit UTF-8 plus LF, even when the test
            # harness itself runs on Windows with CRLF text streams.
            "import sys; sys.stdout.buffer.write(sys.argv[1].encode() + bytes([10]))",
            str(selected),
            **kwargs,
        )

    monkeypatch.setattr(socket, "gethostname", lambda: "unrelated-name")
    monkeypatch.setattr(
        folder_picker, "_folder_picker", lambda title: ["dialog", title]
    )
    monkeypatch.setattr(asyncio, "create_subprocess_exec", choose)
    client = CoreClient(
        Settings(), "library-local", transport=httpx.MockTransport(core)
    )
    server = LibraryServer(None, client, asyncio.get_running_loop())
    server.start()
    try:
        url = server.url + "api/folder-choose"
        async with httpx.AsyncClient(trust_env=False) as browser:
            headers = {"X-Preservation-Action": "operator"}
            bad = await browser.post(url, json={"path": "/other"}, headers=headers)
            assert bad.status_code == 409
            assert not seen and not commands
            reply = await browser.post(url, json={}, headers=headers)
            assert reply.status_code == 200
            assert reply.json() == {"path": str(selected / "Sovereign Library")}
            assert list(selected.iterdir()) == []
            assert seen == ["/store/sovereign/host"]
            assert commands == [("dialog", "Choose where Sovereign keeps model copies")]
            local = False
            refused = await browser.post(url, json={}, headers=headers)
            assert refused.status_code == 409
            assert refused.json() == {"error": "folder_picker_not_local"}
            assert len(commands) == 1
    finally:
        await asyncio.to_thread(server.close)
        await client.close()


async def test_managed_storage_checks_the_browser_on_every_change(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A different computer may inspect the Library but cannot redirect new saves."""
    import socket
    import socketserver

    pytest.importorskip("skulk_capability_sdk")
    from skulk_capability_sdk.contracts import Startup

    from foxlight_preservation_library.contracts import build_manifest

    host = "studio"
    peer = "127.0.0.1"
    accept = socketserver.TCPServer.get_request

    def incoming(
        server: socketserver.TCPServer,
    ) -> tuple[socket.socket, tuple[str, int]]:
        connection, _ = accept(server)
        return connection, (peer, 54321)

    monkeypatch.setattr(socketserver.TCPServer, "get_request", incoming)
    writes: list[str] = []

    def core(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/store/sovereign/host":
            return httpx.Response(200, json=placement(host, local=host == "studio"))
        if request.method == "POST":
            writes.append(request.url.path)
        return httpx.Response(200, json={"jobs": [], "locations": []})

    client = CoreClient(Settings(), "owner", transport=httpx.MockTransport(core))
    startup = Startup(
        socket="/tmp/unused-test-socket",
        token="f" * 64,
        node_id="test",
        host_id="host",
        transport_id="transport",
        manifest=build_manifest(executable="/bin/known", executable_sha256="a" * 64),
    )
    server = LibraryServer(startup, client, asyncio.get_running_loop())
    monkeypatch.setattr(server, "_bind_hosts", lambda: ("127.0.0.1",))
    monkeypatch.setattr(server, "advertised_host", lambda: "127.0.0.1")
    monkeypatch.setattr(server, "peer_allowed", lambda address: address == peer)
    monkeypatch.setattr(socket, "gethostname", lambda: "studio.local")
    server.start()
    try:
        async with httpx.AsyncClient(
            base_url=server.url + "api/",
            trust_env=False,
            headers={"X-Preservation-Action": "operator"},
        ) as browser:
            assert (await browser.get("library-host")).json()[
                "storage_access"
            ] == "local"
            assert (await browser.post("setup", json={})).status_code == 200
            assert writes == ["/preservation/setup/device"]
            writes.clear()
            proxied = await browser.post(
                "setup", json={}, headers={"Forwarded": "for=192.0.2.18"}
            )
            assert proxied.status_code == 403
            # A screen opened before the host changed has no lasting authority.
            host = "another-computer"
            assert (await browser.get("library?offset=0")).status_code == 200
            assert (await browser.get("library-host")).json()[
                "storage_access"
            ] == "read"
            for action in (
                "setup",
                "folder-choose",
                "folder-review",
                "folder-setup",
                "storage-default",
            ):
                response = await browser.post(action, json={})
                assert response.status_code == 403
                assert response.json() == {"error": "storage_host_required"}
            assert not writes
            # The capability runs separately. Only the configured IP may type
            # a path. A graphical chooser must never open on the other computer.
            peer = "192.0.2.19"
            assert (await browser.post("setup", json={})).status_code == 403
            peer = "192.0.2.18"
            assert (await browser.get("library-host")).json()[
                "storage_access"
            ] == "manual"
            assert (await browser.post("folder-choose", json={})).status_code == 409
            assert not writes
            assert (await browser.post("setup", json={})).status_code == 200
            host = ""
            assert (await browser.post("setup", json={})).status_code == 403
            assert writes == ["/preservation/setup/device"]
    finally:
        await asyncio.to_thread(server.close)
        await client.close()
