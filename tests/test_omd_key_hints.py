"""Exercise the RFC-001 key hint example over real loopback sockets."""

from __future__ import annotations

import importlib.util
import socket
import struct
import threading
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest

EXAMPLE = (
    Path(__file__).resolve().parents[1] / "docs" / "rfcs" / "examples"
) / "omd_key_hints.py"


def load_example() -> ModuleType:
    """Load the published example without packaging the docs directory."""
    spec = importlib.util.spec_from_file_location("omd_key_hints", EXAMPLE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


HINTS = load_example()


def _against(peer: Callable[[socket.socket], object], offer: list[bytes]) -> list:
    with socket.create_server(("127.0.0.1", 0)) as server:

        def serve() -> None:
            connection, _ = server.accept()
            with connection:
                peer(connection)

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        try:
            with socket.create_connection(server.getsockname(), 5) as sock:
                return HINTS.exchange(sock, offer, seconds=3)
        finally:
            thread.join(5)


def test_both_sides_can_offer_keys_on_one_connection() -> None:
    """A home publisher can hand over its key on an outgoing connection."""
    theirs = [bytes([n]) * 32 for n in range(256)]
    mine = [b"\xaa" * 32]
    seen: list[list[bytes]] = []
    peer = lambda sock: seen.append(HINTS.exchange(sock, theirs))  # noqa: E731
    assert _against(peer, mine) == theirs
    assert seen == [mine]
    # A receive-only reader offers nothing.
    assert _against(peer, []) == theirs
    assert seen[-1] == []


def _raw(message: bytes) -> Callable[[socket.socket], object]:
    def peer(sock: socket.socket) -> None:
        sock.sendall(
            b"\x13BitTorrent protocol"
            + bytes([0, 0, 0, 0, 0, 0x10, 0, 0])
            + HINTS.MEETING_POINT
            + b"-XX0000-"
            + bytes(12)
        )
        sock.sendall(message)
        while sock.recv(4096):
            pass

    return peer


def _framed(body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + body


def test_the_published_example_bytes_are_accepted() -> None:
    """Match the one-key message printed in section 6.1, after a keep-alive."""
    key = bytes(range(32))
    message = _framed(b"\x14\x00d8:omd_keysl32:" + key + b"ee")
    assert _against(_raw(bytes(4) + message), []) == [key]


@pytest.mark.parametrize(
    "message",
    [
        _framed(b"\x14\x00d8:omd_keysl31:" + bytes(31) + b"ee"),
        _framed(b"\x14\x00d8:omd_keysl32:" + bytes(32) + b"32:" + bytes(32) + b"ee"),
        _framed(b"\x14\x00d8:omd_keyslee"),
        _framed(b"\x14\x00d8:omd_keysi1ee"),
        _framed(b"\x14\x00" + b"l" * 5000),
        _framed(b"\x14\x00d-1:"),
        struct.pack(">I", 1 << 20),
    ],
    ids=["short", "repeated", "empty", "type", "nested", "negative", "oversized"],
)
def test_malformed_hints_are_discarded(message: bytes) -> None:
    with pytest.raises(ValueError):
        _against(_raw(message), [])
