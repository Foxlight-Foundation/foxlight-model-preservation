"""Choosing one port that BitTorrent and uTP can both use."""

from __future__ import annotations

import socket
from typing import Self

import pytest

from foxlight_model_preservation import torrent_binding


def test_a_reserved_block_of_ports_does_not_stop_sharing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    handed_out = iter(range(50_000, 50_400))

    class Socket:
        """Windows: neighbouring TCP ports, and a UDP block reserved."""

        def __init__(self, _family: int, kind: int) -> None:
            self.udp = kind == socket.SOCK_DGRAM
            self.port = 0

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *_error: object) -> None:
            return None

        def bind(self, address: tuple[str, int]) -> None:
            self.port = address[1] or next(handed_out)
            if self.udp and 50_000 <= self.port < 50_400:
                raise PermissionError

        def getsockname(self) -> tuple[str, int]:
            return "127.0.0.1", self.port

    monkeypatch.setattr(torrent_binding.socket, "socket", Socket)
    host, _, port = torrent_binding.listen_interfaces("127.0.0.1").partition(":")
    assert host == "127.0.0.1"
    assert 49_152 <= int(port) < 65_536
    assert not 50_000 <= int(port) < 50_400


def test_the_chosen_port_is_free() -> None:
    port = int(torrent_binding.listen_interfaces("127.0.0.1").split(":")[1])
    for kind in (socket.SOCK_STREAM, socket.SOCK_DGRAM):
        with socket.socket(socket.AF_INET, kind) as found:
            found.bind(("127.0.0.1", port))
