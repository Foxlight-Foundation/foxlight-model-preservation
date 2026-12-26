"""Exercise Find version negotiation and capability-owned controls."""

import asyncio
import json

import httpx
import pytest

from foxlight_preservation_library.client import CoreClient, CoreRefused
from foxlight_preservation_library.contracts import Settings
from foxlight_preservation_library.server import LibraryServer


async def test_only_managed_find_uses_the_versioned_host_route():
    supported = None
    sent = []

    def respond(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            assert request.url.path == "/preservation/library"
            return httpx.Response(200, json={"jobs": [], "sovereign_find": supported})
        assert request.url.path == "/preservation/find"
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"results": []})

    client = CoreClient(
        Settings(), "test-owner", transport=httpx.MockTransport(respond)
    )
    server = LibraryServer(object(), client, asyncio.get_running_loop())
    try:
        for supported in (None, True, "sovereign.find.v2", "sovereign.find.v1", None):
            await server.dispatch("library?offset=0", {})
            if supported == "sovereign.find.v1":
                await server.dispatch("desktop-search", {"query": "model.gguf"})
                for action in (
                    "desktop-reveal",
                    "desktop-skulk-start",
                    "desktop-hub-token-set",
                    "desktop-community-configure",
                ):
                    with pytest.raises(CoreRefused, match="operator_screen_required"):
                        await server.dispatch(action, {})
            else:
                with pytest.raises(CoreRefused, match="operator_screen_required"):
                    await server.dispatch("desktop-search", {})
        assert sent == [
            {
                "owner_id": client.discovery_owner_id,
                "schema_version": "sovereign.find.v1",
                "action": "search",
                "input": {"query": "model.gguf"},
            }
        ]
    finally:
        await client.close()


def test_connect_needs_live_offer_and_revokes_per_library(tmp_path, monkeypatch):
    from foxlight_model_preservation.models import PreservationError

    from foxlight_preservation_library.skulk_connection import Offer, SkulkConnection

    home = tmp_path / "desktop"
    other = tmp_path / "other"
    home.mkdir(mode=0o700)
    other.mkdir(mode=0o700)
    root = tmp_path / "mailbox"
    link = SkulkConnection(home, root)
    second = SkulkConnection(other, root)
    offer = Offer(installation="a" * 64, cluster_id="b" * 64, label="Test node")
    approval = {"enabled": True, "connection": offer.model_dump()}
    assert not link.connected()
    with pytest.raises(PreservationError, match="skulk_disconnected"):
        link.permission(approval)
    link._offer = offer

    def changed_target(_message):
        link._offer = offer.model_copy(update={"cluster_id": "c" * 64})
        return b"{}"

    monkeypatch.setattr(link, "exchange", changed_target)
    with pytest.raises(PreservationError, match="skulk_disconnected"):
        link.permission(approval)
    assert not link.connected()
    link._offer = offer
    monkeypatch.setattr(link, "exchange", lambda _: b"{}")
    assert link.permission(approval) == {"enabled": True}
    assert link.connected() and not second.connected()
    second.permission({"enabled": False})
    assert link.connected()
    link.permission({"enabled": False})
    assert not link.connected()


async def test_find_host_waits_for_each_long_running_control():
    from foxlight_preservation_library.server import CONTROL_TIMEOUTS

    def respond(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                200, json={"jobs": [], "sovereign_find": "sovereign.find.v1"}
            )
        assert request.url.path == "/preservation/find"
        action = json.loads(request.content)["action"]
        expected = {
            "held-refresh": 90,
            "pirate-face-review": 60,
            "plan": 120,
            "search": 60,
            "held-search": 45,
        }[action]
        assert request.extensions["timeout"]["read"] == expected
        assert expected >= CONTROL_TIMEOUTS.get("desktop-" + action, 12)
        return httpx.Response(200, json={})

    client = CoreClient(
        Settings(), "test-owner", transport=httpx.MockTransport(respond)
    )
    server = LibraryServer(object(), client, asyncio.get_running_loop())
    try:
        await server.dispatch("library?offset=0", {})
        for action in (
            "held-refresh",
            "pirate-face-review",
            "plan",
            "search",
            "held-search",
        ):
            await server.dispatch("desktop-" + action, {})
    finally:
        await client.close()


async def test_managed_placement_is_local_and_uses_only_receipts():
    calls = []
    receipt = {"copy_id": "a" * 64, "manifest_id": "b" * 64}
    review = {"review_id": "c" * 64, "requires_owner_approval": True}

    def respond(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                200, json={"jobs": [], "sovereign_find": "sovereign.find.v1"}
            )
        calls.append((request.url.path, json.loads(request.content)))
        return httpx.Response(
            200,
            json=review
            if request.url.path.endswith("/review")
            else {"state": "starting"},
        )

    client = CoreClient(Settings(), "test", transport=httpx.MockTransport(respond))
    server = LibraryServer(None, client, asyncio.get_running_loop())
    try:
        with pytest.raises(CoreRefused, match="placement_update_required"):
            await server.dispatch("managed-use-review", receipt)
        await server.dispatch("library?offset=0", {})
        server.start()
        async with httpx.AsyncClient(
            base_url=server.url,
            trust_env=False,
            headers={"X-Preservation-Action": "operator"},
        ) as screen:
            path = "api/managed-use-review"
            assert (
                await screen.post(
                    path, json=receipt, headers={"Forwarded": "for=other"}
                )
            ).status_code == 403
            assert (
                await screen.post(path, json={**receipt, "path": "elsewhere"})
            ).status_code == 409
            assert not calls
            assert (await screen.post(path, json=receipt)).json() == review
            assert len(calls) == 1
            place = {"review_id": review["review_id"], "approve_owner_copy": True}
            assert (
                await screen.post(
                    "api/managed-use-place",
                    json={**place, "approve_owner_copy": "true"},
                )
            ).status_code == 409
            assert (
                await screen.post("api/managed-use-place", json=place)
            ).status_code == 200
            status = {"review_id": review["review_id"]}
            assert (
                await screen.post("api/managed-use-status", json=status)
            ).status_code == 200
            assert calls == [
                ("/store/sovereign/review", receipt),
                ("/store/sovereign/place", place),
                ("/store/sovereign/status", status),
            ]
    finally:
        await asyncio.to_thread(server.close)
        await client.close()


async def test_remote_managed_start_checks_screen_before_using_local_core(monkeypatch):
    """An SDK-admitted peer can act through its own screen, never a proxy."""
    import http.server

    serving = pytest.importorskip("skulk_capability_sdk.serving")
    peer = "100.88.129.94"
    calls = []
    receipt = {"copy_id": "1" * 64, "manifest_id": "2" * 64}
    token = {"review_id": "3" * 64}
    approved = {**token, "approve_owner_copy": True}

    def respond(request):
        if request.method == "GET":
            return httpx.Response(
                200, json={"jobs": [], "sovereign_find": "sovereign.find.v1"}
            )
        assert "origin" not in request.headers
        calls.append((request.url.path, json.loads(request.content)))
        return httpx.Response(
            200,
            json={
                "/store/sovereign/review": {**token, "requires_owner_approval": True},
                "/store/sovereign/place": {"state": "starting"},
                "/store/sovereign/status": {"state": "ready"},
            }[request.url.path],
        )

    # Use real HTTP on loopback. Supply the transport's peer separately so
    # the real SDK policy runs on every platform without needing a tailnet.
    accept = http.server.ThreadingHTTPServer.get_request

    def simulated_accept(listener):
        sock, address = accept(listener)
        return sock, (peer, address[1])

    monkeypatch.setattr(
        http.server.ThreadingHTTPServer, "get_request", simulated_accept
    )
    monkeypatch.setattr(serving, "bind_hosts", lambda _: ("127.0.0.1",))
    monkeypatch.setattr(serving, "advertised_host", lambda _: "127.0.0.1")
    client = CoreClient(Settings(), "test", transport=httpx.MockTransport(respond))
    server = LibraryServer(object(), client, asyncio.get_running_loop())
    try:
        await server.dispatch("library?offset=0", {})
        server.start()
        async with httpx.AsyncClient(
            base_url=server.url,
            trust_env=False,
            headers={
                "X-Preservation-Action": "operator",
                "Origin": server.url.split("/s/")[0],
            },
        ) as screen:
            for action, body in (
                ("review", receipt),
                ("place", approved),
                ("status", token),
            ):
                path = "api/managed-use-" + action
                for header in (
                    "Forwarded",
                    "X-Forwarded-For",
                    "X-Real-IP",
                    "True-Client-IP",
                    "CF-Connecting-IP",
                    "Origin",
                ):
                    assert (
                        await screen.post(
                            path, json=body, headers={header: "https://other.invalid"}
                        )
                    ).status_code == 403
                peer = "203.0.113.42"
                assert (await screen.post(path, json=body)).status_code == 403
                peer = "100.88.129.94"
                result = await screen.post(path, json=body)
                assert result.status_code == 200
                if action == "status":
                    assert result.json()["state"] == "ready"
            assert calls == [
                ("/store/sovereign/review", receipt),
                ("/store/sovereign/place", approved),
                ("/store/sovereign/status", token),
            ]
    finally:
        await asyncio.to_thread(server.close)
        await client.close()
