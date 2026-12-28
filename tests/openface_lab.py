"""Owned synthetic fixtures and an isolated pinned Go process for conformance."""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import os
import queue
import socket
import struct
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from foxlight_model_preservation.openface import inspect_openface
from foxlight_model_preservation.pirateface_find import SwarmTorrent, parse_torrent

REVISION = "74647592937bb662343e095d93c2b694445bafac"
MODEL_REVISION = "a" * 40
REPOSITORY = "example/synthetic"
LARGE = "weights/shard-b.safetensors"
SETTINGS = {
    "listen_interfaces": "127.0.0.1:0",
    "enable_dht": False,
    "enable_lsd": False,
    "enable_upnp": False,
    "enable_natpmp": False,
    "enable_incoming_utp": False,
    "enable_outgoing_utp": False,
    "in_enc_policy": 2,
    "out_enc_policy": 2,
    "alert_mask": 0,
}


def digest(data: bytes) -> str:
    """Identify synthetic bytes without retaining any model input."""
    return hashlib.sha256(data).hexdigest()


def wait_for(predicate, *, seconds=30):
    """Bound asynchronous native observations and return their final value."""
    deadline = time.monotonic() + seconds
    while True:
        value = predicate()
        if value:
            return value
        if time.monotonic() >= deadline:
            raise AssertionError("native observation timed out")
        time.sleep(0.05)


def check_build(binary: Path) -> None:
    """Bind the explicitly selected executable to the retained build inputs."""
    receipt = json.loads(binary.with_name("BUILD.json").read_bytes())
    assert receipt["schema_version"] == "sovereign.openface.conformance-build.v1"
    assert receipt["upstream_revision"] == REVISION
    assert receipt["go_version"] == "go1.27.5"
    assert receipt["binary"] == binary.name
    assert receipt["binary_sha256"] == digest(binary.read_bytes())
    source = Path(__file__).parent / "native/openface"
    for name in ("main.go", "isolated.go"):
        assert receipt["sources"][name] == digest((source / name).read_bytes())


@dataclass
class Archive:
    """A Go-packed original, its exact metadata and deterministic content."""

    root: Path
    name: str
    contents: dict[str, bytes]
    entry: dict
    swarm: SwarmTorrent
    receipt: dict

    def copy_to(self, parent: Path) -> Path:
        """Arrange an independent test client's synthetic source directory."""
        root = parent / self.name
        for name, data in self.contents.items():
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        return parent

    def objects(self, store: Path, names: set[str] | None = None):
        """Map only held test content onto immutable, content-addressed objects."""
        mapping = []
        for file in self.swarm.files:
            if names is not None and file.path not in names:
                continue
            data = self.contents[file.path]
            target = store / digest(data)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            target.chmod(0o444)
            mapping.append((file.index, target))
        return tuple(mapping)


def archive(
    binary: Path,
    home: Path,
    scope: str = "full",
    *,
    profile: str = "",
    files: dict[str, bytes] | None = None,
) -> Archive:
    """Generate a tiny padded hybrid archive with the actual upstream Go packer."""
    contents = (
        files
        if files is not None
        else {
            "config.json": b'{"model":"synthetic"}',
            "tokenizer.json": b'{"vocab":[]}',
            "weights/empty.bin": b"",
            "weights/shard-a.safetensors": bytes(range(256)) * 1024,
            LARGE: (bytes(range(255, -1, -1)) * 2049)[: 524288 + 17],
        }
    )
    subset, part, total, prefixes = "", 0, 0, []
    if scope != "full":
        subset, prefixes = "weights", ["weights/"]
        contents = {k: v for k, v in contents.items() if k.startswith("weights/")}
    if scope == "part":
        subset, part, total = "weights-p001-of-002", 1, 2
        contents = {
            "weights/shard-a.safetensors": contents["weights/shard-a.safetensors"]
        }
    name = REPOSITORY.replace("/", "--")
    if subset:
        name += "--" + subset
    name += "@" + MODEL_REVISION[:12]
    root = home / name
    for path, data in contents.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    result = json.loads(
        subprocess.check_output(  # noqa: S603 - explicitly selected sealed test driver
            [
                str(binary),
                "pack",
                "--directory",
                str(root),
                "--name",
                name,
                "--profile",
                profile,
            ],
            timeout=30,
        )
    )
    raw = base64.b64decode(result["TorrentBytes"], validate=True)
    model = {
        "schema_version": "openface.manifest.v1",
        "repo_type": "model",
        "repo_id": REPOSITORY,
        "revision": MODEL_REVISION,
        "subset": subset,
        "part_index": part,
        "part_total": total,
        "include_prefixes": prefixes,
        "total_size_bytes": result["TotalBytes"],
        "piece_length": result["PieceLength"],
        "infohash_v1": result["InfoHashV1"],
        "infohash_v2": result["InfoHashV2"],
        "files": [
            {
                "path": f["Path"],
                "size_bytes": f["SizeBytes"],
                "sha256": f["SHA256Hex"],
                "pieces_root": f["PiecesRootHex"],
            }
            for f in result["Files"]
        ],
    }
    if profile:
        model["packing_version"] = profile
    entry = {"manifest": model}
    receipt = inspect_openface(
        json.dumps(entry).encode(),
        raw,
        repository=REPOSITORY,
        revision=MODEL_REVISION,
        native=True,
        subset=subset,
        part_index=part,
        part_total=total,
        include_prefixes=tuple(prefixes),
    )
    assert receipt["native_table_checked"] is True
    swarm = parse_torrent(raw, result["InfoHashV1"], REPOSITORY)
    assert {f.path for f in swarm.files} == set(contents)
    return Archive(root, name, contents, entry, swarm, receipt)


class Peer:
    """Own one Go peer process, its lifetime pipe, responses and error log."""

    def __init__(
        self, binary: Path, home: Path, *, seed: bool = False, upload_rate: int = 0
    ):
        home.mkdir(parents=True, exist_ok=True)
        self.errors = (home / "driver.log").open("wb")
        self.process = subprocess.Popen(  # noqa: S603 - explicit sealed test executable
            [
                str(binary),
                "node",
                "--directory",
                str(home),
                "--seed=" + str(seed).lower(),
                "--upload-rate",
                str(upload_rate),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self.errors,
            text=True,
            bufsize=1,
        )
        self.messages = queue.Queue()
        self.pending = {}
        self.sequence = 0
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        try:
            ready = self.messages.get(timeout=15)
            assert ready["type"] == "ready" and ready["revision"] == REVISION
            assert ready["loopback_only"] and not ready["discovery"]
            assert not ready["webseeds"]
            self.port = ready["port"]
        except BaseException:
            self.close()
            raise

    def _read(self):
        assert self.process.stdout is not None
        try:
            for line in self.process.stdout:
                self.messages.put(json.loads(line))
        finally:
            self.messages.put({"eof": True})

    def send(self, action: str, **values) -> str:
        """Start one bounded driver operation without blocking other observations."""
        self.sequence += 1
        identifier = str(self.sequence)
        request = {"id": identifier, "action": action, **values}
        assert self.process.stdin is not None
        self.process.stdin.write(json.dumps(request) + "\n")
        self.process.stdin.flush()
        return identifier

    def result(self, identifier: str, *, seconds: float = 15, error=False):
        """Collect exactly one response while retaining other in-flight results."""
        deadline = time.monotonic() + seconds
        while identifier not in self.pending:
            message = self.messages.get(timeout=max(0.01, deadline - time.monotonic()))
            assert not message.get("eof"), "Go test peer exited before replying"
            self.pending[message["id"]] = message
        message = self.pending.pop(identifier)
        if error:
            assert "error" in message
            return message["error"]
        assert "error" not in message, message
        return message["result"]

    def call(self, action: str, **values):
        """Issue one short driver command, including stats during a fetch."""
        return self.result(self.send(action, **values))

    def add(self, packed: Archive, *, seed=False):
        """Load original Go metadata, never an implicit latest lookup or magnet."""
        return self.call(
            "add", torrent=base64.b64encode(packed.swarm.data).decode(), seed=seed
        )

    def fetch(self, packed: Archive, path: str, target: Path, *, seconds=30):
        """Start upstream FetchFileWithTorrent with its expected file hashes."""
        return self.send(
            "fetch", entry=packed.entry, path=path, target=str(target), seconds=seconds
        )

    def close(self):
        """Close the lifetime pipe and require bounded native process shutdown."""
        try:
            if self.process.stdin is not None:
                with contextlib.suppress(OSError):
                    self.process.stdin.close()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
                raise AssertionError("Go peer exceeded its shutdown bound") from None
        finally:
            if self.process.stdout is not None:
                self.process.stdout.close()
            self.reader.join(timeout=2)
            self.errors.close()
        assert self.process.returncode == 0, "Go peer failed; inspect driver.log"
        assert not self.reader.is_alive(), "Go response reader survived its peer"

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()


def stored_snapshot(store: Path):
    """Capture object identities, lengths and mtimes to detect any native write."""
    return {
        str(p.relative_to(store)): (
            p.stat().st_size,
            p.stat().st_mtime_ns,
            digest(p.read_bytes()),
        )
        for p in store.rglob("*")
        if p.is_file()
    }


def selected_binary() -> Path | None:
    """Return only the explicitly selected test build; never install or fetch one."""
    value = os.environ.get("SOVEREIGN_OPENFACE_CONFORMANCE")
    return Path(value).resolve() if value else None


class CorruptingRelay:
    """Change real plaintext peer-wire piece blocks, never torrent metadata.

    This owned TCP relay has one literal loopback destination. Both real clients
    still perform their own native piece checks. No fake downloader or HTTP path
    can make a corrupted transfer appear to pass.
    """

    def __init__(self, port: int, *, once: bool = True):
        self.destination = port
        self.once = once
        self.corruptions = 0
        self.payload_bytes = 0
        self.errors = []
        self.sockets = []
        self.workers = []
        self.stopped = threading.Event()
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.port = self.listener.getsockname()[1]
        self.listener.listen()
        self.listener.settimeout(0.2)
        self.acceptor = threading.Thread(target=self._accept, daemon=True)
        self.acceptor.start()

    def _accept(self):
        while not self.stopped.is_set():
            try:
                client, _address = self.listener.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            worker = threading.Thread(
                target=self._connection, args=(client,), daemon=True
            )
            self.workers.append(worker)
            worker.start()

    def _read(self, source):
        while not self.stopped.is_set():
            try:
                return source.recv(65536)
            except TimeoutError:
                continue
        return b""

    def _connection(self, client):
        upstream = None
        backward = None
        try:
            upstream = socket.create_connection(
                ("127.0.0.1", self.destination), timeout=2
            )
            client.settimeout(0.2)
            upstream.settimeout(0.2)
            self.sockets.extend((client, upstream))

            def copy_requests():
                with contextlib.suppress(OSError):
                    while data := self._read(client):
                        upstream.sendall(data)

            backward = threading.Thread(target=copy_requests, daemon=True)
            backward.start()
            pending = bytearray()
            handshaken = False
            while chunk := self._read(upstream):
                pending.extend(chunk)
                if not handshaken:
                    if len(pending) < 68:
                        continue
                    assert pending[:20] == b"\x13BitTorrent protocol", (
                        "relay needs the explicit plaintext test profile"
                    )
                    client.sendall(pending[:68])
                    del pending[:68]
                    handshaken = True
                while len(pending) >= 4:
                    length = struct.unpack_from(">I", pending)[0]
                    assert length <= 4 * 1024**2, "oversized peer-wire test frame"
                    if len(pending) < 4 + length:
                        break
                    frame = bytearray(pending[: 4 + length])
                    del pending[: 4 + length]
                    if length > 9 and frame[4] == 7:
                        self.payload_bytes += length - 9
                        if not self.once or self.corruptions == 0:
                            frame[13] ^= 0x80
                            self.corruptions += 1
                    client.sendall(frame)
        except OSError:
            pass  # A real peer may drop/ban the corrupt connection.
        except BaseException as exc:
            self.errors.append(exc)
        finally:
            for connection in (client, upstream):
                if connection is not None:
                    with contextlib.suppress(OSError):
                        connection.shutdown(socket.SHUT_RDWR)
                    connection.close()
            if backward is not None:
                backward.join(timeout=2)

    def close(self):
        """End every accepted stream and worker within a finite teardown window."""
        self.stopped.set()
        self.listener.close()
        self.acceptor.join(timeout=2)
        for connection in self.sockets:
            with contextlib.suppress(OSError):
                connection.shutdown(socket.SHUT_RDWR)
                connection.close()
        for worker in self.workers:
            worker.join(timeout=3)
            assert not worker.is_alive(), "relay worker outlived teardown"
        assert not self.acceptor.is_alive()
        assert not self.errors, self.errors

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()


def port_closed(port: int) -> bool:
    """Observe native listener shutdown without retaining its session object."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.2):
            return False
    except OSError:
        return True
