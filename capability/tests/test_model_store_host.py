"""A page opened away from the store host can name the node that owns it."""

from __future__ import annotations

import httpx
import pytest
from pydantic import JsonValue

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


def config(store: JsonValue) -> httpx.Response:
    return httpx.Response(
        200, json={"config": {"model_store": store}, "fileExists": True}
    )


async def test_names_the_store_host_and_links_its_dashboard() -> None:
    seen: list[str] = []
    client = client_for(
        config(
            {
                "enabled": True,
                "store_host": "kite4",
                "store_http_host": "100.88.129.94",
                "store_port": 12415,
                "store_path": "/home/someone/.skulk/store",
            }
        ),
        seen,
    )
    try:
        value = await client.model_store_host()
    finally:
        await client.close()
    assert seen == ["GET /config"]
    assert value == {
        "enabled": True,
        "store_host": "kite4",
        "dashboard_url": "http://100.88.129.94:52415/",
    }
    assert "store_path" not in value


async def test_no_link_without_a_reachable_address() -> None:
    client = client_for(config({"enabled": True, "store_host": "kite4"}))
    try:
        value = await client.model_store_host()
    finally:
        await client.close()
    assert value == {"enabled": True, "store_host": "kite4", "dashboard_url": None}


async def test_ipv6_address_is_bracketed() -> None:
    client = client_for(
        config({"enabled": True, "store_host": "kite4", "store_http_host": "fd7a::5"})
    )
    try:
        value = await client.model_store_host()
    finally:
        await client.close()
    assert value["dashboard_url"] == "http://[fd7a::5]:52415/"


@pytest.mark.parametrize(
    "store",
    [
        {"enabled": True, "store_host": "kite4/../x", "store_http_host": "1.2.3.4"},
        {"enabled": True, "store_host": "kite4", "store_http_host": "evil.example/x?"},
        {"enabled": True, "store_host": "<b>", "store_http_host": "1.2.3.4"},
    ],
)
async def test_unsafe_names_and_addresses_are_dropped(
    store: dict[str, JsonValue],
) -> None:
    client = client_for(config(store))
    try:
        value = await client.model_store_host()
    finally:
        await client.close()
    assert value["dashboard_url"] is None


async def test_no_store_configured() -> None:
    client = client_for(httpx.Response(200, json={"config": {}, "fileExists": False}))
    try:
        value = await client.model_store_host()
    finally:
        await client.close()
    assert value == {"enabled": False, "store_host": None, "dashboard_url": None}


async def test_refused_config_read_is_a_bounded_code() -> None:
    client = client_for(httpx.Response(500, text="boom /secret/path"))
    try:
        with pytest.raises(CoreRefused, match="host_unavailable_or_refused"):
            await client.model_store_host()
    finally:
        await client.close()


@pytest.mark.parametrize("enabled", [False, None, "true"])
async def test_explicitly_disabled_or_invalid_store_never_opens_picker(
    enabled: JsonValue, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An omitted flag and an explicit disabled or malformed value differ."""
    import socket

    monkeypatch.setattr(socket, "gethostname", lambda: "studio.local")
    client = client_for(config({"enabled": enabled, "store_host": "studio"}))
    try:
        with pytest.raises(CoreRefused, match="folder_picker_not_local"):
            await client.choose_storage_folder()
    finally:
        await client.close()
