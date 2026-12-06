"""Real child health obeys the SDK's declared link-surface wire contract."""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
from pathlib import Path

import pytest

pytest.importorskip("skulk_capability_sdk", reason="optional managed adapter")

from skulk_capability_sdk.contracts import Health, Hello, Shutdown, Startup, canonical
from skulk_capability_sdk.ipc import start_local_server
from skulk_capability_sdk.storage import open_private_create, secure_directory
from skulk_capability_sdk.wire import read_message, write_message

from foxlight_preservation_library.contracts import build_manifest


async def test_link_health_reports_url_without_a_proxy_port() -> None:
    with tempfile.TemporaryDirectory(
        prefix="mp-wire-", dir=None if sys.platform == "win32" else "/tmp"
    ) as temporary:
        root = Path(temporary) / "private"
        secure_directory(root)
        connection: asyncio.Future[
            tuple[asyncio.StreamReader, asyncio.StreamWriter]
        ] = asyncio.get_running_loop().create_future()

        def accept(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
            connection.set_result((reader, writer))

        server = await start_local_server(accept, root / "control")
        manifest = build_manifest(executable=sys.executable, executable_sha256="a" * 64)
        startup = Startup(
            socket=str(root / "control"),
            token="f" * 64,
            node_id="wire-test",
            host_id="host",
            transport_id="transport",
            manifest=manifest,
        )
        startup_fd = open_private_create(root / "startup.json", exclusive=True)
        try:
            _ = os.write(startup_fd, canonical(startup))
            os.lseek(startup_fd, 0, os.SEEK_SET)
            if sys.platform == "win32":
                process = await asyncio.create_subprocess_exec(
                    sys.executable,
                    "-m",
                    "foxlight_preservation_library.child",
                    "--config-fd",
                    "0",
                    stdin=startup_fd,
                    cwd=root,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
            else:
                process = await asyncio.create_subprocess_exec(
                    sys.executable,
                    "-m",
                    "foxlight_preservation_library.child",
                    "--config-fd",
                    str(startup_fd),
                    pass_fds=(startup_fd,),
                    cwd=root,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
        finally:
            os.close(startup_fd)
        writer: asyncio.StreamWriter | None = None
        try:
            async with asyncio.timeout(10):
                reader, writer = await connection
                assert isinstance(await read_message(reader), Hello)
                await write_message(writer, Health(nonce="health", ready=False))
                reply = await read_message(reader)
                assert isinstance(reply, Health) and reply.ready
                assert manifest.surfaces[0].kind == "link"
                assert len(reply.surfaces) == 1
                assert reply.surfaces[0].url is not None
                assert reply.surfaces[0].port is None
                await write_message(writer, Shutdown())
                assert await process.wait() == 0
        finally:
            if writer is not None:
                writer.close()
                await writer.wait_closed()
            if process.returncode is None:
                process.kill()
                await process.wait()
            server.close()
            await server.wait_closed()
