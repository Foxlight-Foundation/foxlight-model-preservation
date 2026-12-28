"""Exchange RFC-001 publisher key hints over a BEP 10 handshake.

This is a small reference for section 6.1. It uses only the standard library and
runs beside any BitTorrent library: listen on a TCP port, announce that port for
``MEETING_POINT`` on the DHT, and call ``exchange`` for each connection. A reader
calls ``exchange`` on an outgoing connection. The keys are untrusted hints.
"""

from __future__ import annotations

import os
import socket
import struct
import time
from collections.abc import Iterable
from typing import Any, cast

MEETING_POINT = bytes.fromhex("d3e01ff89174496ee83762c3f231fd61963734c7")
MAX_KEYS = 256
MAX_MESSAGE = 16 * 1024
_PROTOCOL = b"\x13BitTorrent protocol"
_BEP10 = bytes([0, 0, 0, 0, 0, 0x10, 0, 0])


def _read(sock: socket.socket, count: int, deadline: float) -> bytes:
    data = b""
    while len(data) < count:
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError("introduction took too long")
        sock.settimeout(left)
        part = sock.recv(count - len(data))
        if not part:
            raise ConnectionError("peer closed the connection")
        data += part
    return data


def bdecode(data: bytes, at: int = 0, depth: int = 0) -> tuple[Any, int]:
    """Decode one bencoded value and return it with the offset that follows it."""
    if depth > 8:
        raise ValueError("bencoding is nested too deeply")
    kind = data[at : at + 1]
    if kind == b"i":
        end = data.index(b"e", at)
        return int(data[at + 1 : end]), end + 1
    if kind in (b"l", b"d"):
        items: list[Any] = []
        at += 1
        while data[at : at + 1] != b"e":
            item, at = bdecode(data, at, depth + 1)
            items.append(item)
        if kind == b"l":
            return items, at + 1
        names = items[::2]
        if len(items) % 2 or not all(isinstance(name, bytes) for name in names):
            raise ValueError("malformed dictionary")
        return dict(zip(names, items[1::2], strict=True)), at + 1
    colon = data.index(b":", at)
    if not data[at:colon].isdigit():
        raise ValueError("malformed string")
    end = colon + 1 + int(data[at:colon])
    if end > len(data):
        raise ValueError("truncated string")
    return data[colon + 1 : end], end


def _check(value: Any) -> list[bytes]:
    keys = cast(list[Any], value)
    if (
        not isinstance(value, list)
        or not 1 <= len(keys) <= MAX_KEYS
        or not all(isinstance(key, bytes) and len(key) == 32 for key in keys)
        or keys != sorted(set(keys))
    ):
        raise ValueError("malformed key hints")
    return keys


def exchange(
    sock: socket.socket, offer: Iterable[bytes] = (), *, seconds: float = 10.0
) -> list[bytes]:
    """Handshake on a connected socket, offer any keys and return the peer's keys.

    Offer keys only with the operator's consent. Either side can offer. An empty
    result means that the peer offered none.
    """
    deadline = time.monotonic() + seconds
    keys = sorted(set(offer))
    hints = b""
    if keys:
        strings = b"".join(b"32:" + key for key in _check(keys))
        hints = b"8:omd_keysl" + strings + b"e"
    sock.settimeout(seconds)
    sock.sendall(_PROTOCOL + _BEP10 + MEETING_POINT + b"-OM0001-" + os.urandom(12))
    hello = _read(sock, 68, deadline)
    if hello[:20] != _PROTOCOL or hello[28:48] != MEETING_POINT:
        raise ValueError("not a peer in the introduction swarm")
    if not hello[25] & 0x10:
        raise ValueError("peer does not support BEP 10")
    body = b"\x14\x00d" + hints + b"e"
    sock.sendall(struct.pack(">I", len(body)) + body)
    for _ in range(16):  # Skip a few keep-alives and unrelated messages.
        (size,) = struct.unpack(">I", _read(sock, 4, deadline))
        if size > MAX_MESSAGE:
            raise ValueError("message is too large")
        message = _read(sock, size, deadline)
        if message[:2] == b"\x14\x00":
            handshake, end = bdecode(message, 2)
            if not isinstance(handshake, dict) or end != len(message):
                raise ValueError("malformed extended handshake")
            return _check(handshake[b"omd_keys"]) if b"omd_keys" in handshake else []
    return []
