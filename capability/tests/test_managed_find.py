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
            "search": 45,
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
        for action in ("held-refresh", "pirate-face-review", "plan", "search"):
            await server.dispatch("desktop-" + action, {})
    finally:
        await client.close()
