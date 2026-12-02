"""Dependency-light deterministic IPFS CAR v1 exporter and verifier.

Builds spec-compliant CAR v1 archives containing UnixFS DAG-PB directories and
raw-leaf CIDv1 (sha2-256) blocks directly from a verified Sovereign archive,
with zero external runtime dependencies. Optionally imports a verified CAR into
an owner's explicit loopback Kubo API (never auto-discovering external daemons).
"""

from __future__ import annotations

import base64
import hashlib
import http.client
import json
import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, cast
from urllib.parse import urlparse

from pydantic import JsonValue

from .archives import verify_archive_contents
from .models import PreservationError, TrustProfile, canonical_path
from .operations import OperationControl
from .storage import directory, object_path, open_file

CAR_VERSION = 1
CODEC_RAW = 0x55
CODEC_DAG_PB = 0x70
MULTIHASH_SHA2_256 = 0x12
CHUNK_SIZE = 256 * 1024
MAX_FANOUT = 174


def _uvarint(value: int) -> bytes:
    """Encode a non-negative integer as unsigned LEB128 varint."""
    if value < 0:
        raise ValueError("varint must be non-negative")
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def _read_uvarint(stream: BinaryIO) -> int | None:
    """Read an unsigned LEB128 varint from ``stream``; return None on clean EOF."""
    shift = 0
    result = 0
    for _ in range(10):
        chunk = stream.read(1)
        if not chunk:
            if shift == 0:
                return None
            raise PreservationError("car_truncated")
        byte = chunk[0]
        result |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            return result
        shift += 7
    raise PreservationError("car_invalid_varint")


def cid_v1_bytes(codec: int, payload: bytes) -> bytes:
    """Compute binary CIDv1 (version 1, ``codec``, sha2-256 multihash)."""
    digest = hashlib.sha256(payload).digest()
    return (
        _uvarint(1)
        + _uvarint(codec)
        + _uvarint(MULTIHASH_SHA2_256)
        + _uvarint(len(digest))
        + digest
    )


def cid_to_base32(cid_raw: bytes) -> str:
    """Encode binary CIDv1 into canonical multibase base32lower (``b...``)."""
    return "b" + base64.b32encode(cid_raw).decode("ascii").rstrip("=").lower()


def _pb_bytes(field_number: int, data: bytes) -> bytes:
    tag = (field_number << 3) | 2
    return _uvarint(tag) + _uvarint(len(data)) + data


def _pb_varint(field_number: int, value: int) -> bytes:
    tag = (field_number << 3) | 0
    return _uvarint(tag) + _uvarint(value)


@dataclass(frozen=True, slots=True)
class _Link:
    cid: bytes
    name: str
    tsize: int


def _encode_pb_node(links: list[_Link], data: bytes) -> bytes:
    """Encode a canonical DAG-PB PBNode (Links sorted by UTF-8 Name before Data)."""
    ordered = sorted(links, key=lambda item: item.name.encode("utf-8"))
    parts: list[bytes] = []
    for link in ordered:
        link_payload = (
            _pb_bytes(1, link.cid)
            + _pb_bytes(2, link.name.encode("utf-8"))
            + _pb_varint(3, link.tsize)
        )
        parts.append(_pb_bytes(2, link_payload))
    parts.append(_pb_bytes(1, data))
    return b"".join(parts)


def _unixfs_dir_data() -> bytes:
    return _pb_varint(1, 1)  # Type = Directory


def _unixfs_file_data(total_size: int, block_sizes: list[int]) -> bytes:
    parts = [_pb_varint(1, 2), _pb_varint(3, total_size)]
    for size in block_sizes:
        parts.append(_pb_varint(4, size))
    return b"".join(parts)


def _encode_car_header(root_cid: bytes) -> bytes:
    """Encode canonical DAG-CBOR CAR v1 header with one root CID."""
    cid_tagged = b"\x00" + root_cid
    if len(cid_tagged) < 24:
        bstr_prefix = bytes([0x40 + len(cid_tagged)])
    elif len(cid_tagged) < 256:
        bstr_prefix = bytes([0x58, len(cid_tagged)])
    else:
        raise PreservationError("car_invalid_cid")
    return (
        b"\xa2"
        + b"\x65roots"
        + b"\x81"
        + b"\xd8\x2a"
        + bstr_prefix
        + cid_tagged
        + b"\x67version"
        + b"\x01"
    )


class _CarWriter:
    """Deduplicating block collector that spools CAR v1 block frames to disk.

    Retains only seen 36-byte CIDs in memory so exporting multi-gigabyte models
    uses O(block_count) RAM rather than holding raw model payloads in memory.
    """

    def __init__(self, spool_path: Path) -> None:
        self._spool_path = spool_path
        self._spool: BinaryIO | None = None
        self._seen: set[bytes] = set()
        self._block_count = 0

    def __enter__(self) -> _CarWriter:
        fd = os.open(
            self._spool_path,
            os.O_RDWR | os.O_CREAT | os.O_EXCL,
            0o600,
        )
        try:
            self._spool = os.fdopen(fd, "w+b")
        except BaseException:
            os.close(fd)
            self._spool_path.unlink(missing_ok=True)
            raise
        return self

    def __exit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc_value: BaseException | None,
        _exc_tb: object,
    ) -> None:
        if self._spool is not None:
            self._spool.close()
            self._spool = None
        self._spool_path.unlink(missing_ok=True)

    @property
    def block_count(self) -> int:
        return self._block_count

    def add_block(self, codec: int, payload: bytes) -> tuple[bytes, int]:
        if self._spool is None:
            raise RuntimeError("_CarWriter must be used as a context manager")
        cid = cid_v1_bytes(codec, payload)
        if cid not in self._seen:
            self._seen.add(cid)
            section_len = len(cid) + len(payload)
            self._spool.write(_uvarint(section_len))
            self._spool.write(cid)
            self._spool.write(payload)
            self._block_count += 1
        return cid, len(payload)

    def add_file_stream(
        self, stream: BinaryIO, *, control: OperationControl
    ) -> tuple[bytes, int, int]:
        """Chunk ``stream`` into 256 KiB raw leaves and wrap multi-chunk UnixFS DAG."""
        leaves: list[tuple[bytes, int, int]] = []  # (cid, raw_size, tsize)
        total_size = 0
        while True:
            control.checkpoint()
            chunk = stream.read(CHUNK_SIZE)
            if not chunk:
                break
            cid, block_len = self.add_block(CODEC_RAW, chunk)
            leaves.append((cid, len(chunk), block_len))
            total_size += len(chunk)
        if not leaves:
            cid, block_len = self.add_block(CODEC_RAW, b"")
            return cid, 0, block_len
        if len(leaves) == 1:
            return leaves[0]

        current = leaves
        while len(current) > 1:
            next_level: list[tuple[bytes, int, int]] = []
            for start in range(0, len(current), MAX_FANOUT):
                group = current[start : start + MAX_FANOUT]
                group_data_size = sum(item[1] for item in group)
                links = [_Link(cid=item[0], name="", tsize=item[2]) for item in group]
                node_bytes = _encode_pb_node(
                    links,
                    _unixfs_file_data(group_data_size, [item[1] for item in group]),
                )
                node_cid, node_len = self.add_block(CODEC_DAG_PB, node_bytes)
                cumulative = node_len + sum(item[2] for item in group)
                next_level.append((node_cid, group_data_size, cumulative))
            current = next_level
        return current[0]

    def write_car(
        self,
        destination: Path,
        root_cid: bytes,
        *,
        control: OperationControl | None = None,
    ) -> int:
        if self._spool is None:
            raise RuntimeError("_CarWriter must be used as a context manager")
        header = _encode_car_header(root_cid)
        self._spool.flush()
        self._spool.seek(0)
        total_written = 0
        with destination.open("wb") as out:
            header_frame = _uvarint(len(header)) + header
            out.write(header_frame)
            total_written += len(header_frame)
            while True:
                if control is not None:
                    control.checkpoint()
                chunk = self._spool.read(1024 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                total_written += len(chunk)
            out.flush()
            os.fsync(out.fileno())
        return total_written


def _build_directory_node(
    writer: _CarWriter, tree: dict[str, object]
) -> tuple[bytes, int]:
    """Recursively encode a nested directory dict into UnixFS DAG-PB nodes."""
    links: list[_Link] = []
    for name in sorted(tree):
        entry = tree[name]
        if isinstance(entry, dict):
            child_cid, child_tsize = _build_directory_node(
                writer, cast(dict[str, object], entry)
            )
            links.append(_Link(cid=child_cid, name=name, tsize=child_tsize))
        else:
            leaf_cid, leaf_tsize = cast(tuple[bytes, int], entry)
            links.append(_Link(cid=leaf_cid, name=name, tsize=leaf_tsize))
    node_bytes = _encode_pb_node(links, _unixfs_dir_data())
    node_cid, node_len = writer.add_block(CODEC_DAG_PB, node_bytes)
    cumulative = node_len + sum(link.tsize for link in links)
    return node_cid, cumulative


def _choose_provenance_path(tree: dict[str, object]) -> str:
    """Pick a collision-free root path for CAR provenance metadata."""
    existing_lower = {key.lower() for key in tree}
    if "sovereign-manifest.json" not in existing_lower:
        return "sovereign-manifest.json"
    candidate = ".sovereign-car-provenance.json"
    suffix = 2
    while candidate.lower() in existing_lower:
        candidate = f".sovereign-car-provenance-{suffix}.json"
        suffix += 1
    return candidate


def _insert_tree(
    tree: dict[str, object], relative_path: str, leaf: tuple[bytes, int]
) -> None:
    parts = canonical_path(relative_path).split("/")
    cursor = tree
    for part in parts[:-1]:
        existing = cursor.get(part)
        if existing is None:
            child: dict[str, object] = {}
            cursor[part] = child
            cursor = child
        elif isinstance(existing, dict):
            cursor = cast(dict[str, object], existing)
        else:
            raise PreservationError("car_path_collision")
    cursor[parts[-1]] = leaf


def export_car_v1(
    store: Path,
    manifest_id: str,
    trust: TrustProfile,
    output_path: Path,
    *,
    control: OperationControl | None = None,
) -> dict[str, JsonValue]:
    """Export a verified Sovereign archive as a deterministic IPFS CAR v1 file.

    Verifies every stored object by SHA-256 first, builds a UnixFS directory
    containing all model files plus ``sovereign-manifest.json``, writes the CAR
    atomically, and verifies every block CID on readback before publishing.
    """
    if output_path.exists() or output_path.is_symlink():
        raise PreservationError("car_output_exists")

    with (control or OperationControl()).operation("kit_export") as active:
        manifest = verify_archive_contents(store, manifest_id, trust, active)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        spool_path = output_path.parent / f".sovereign-car-spool-{uuid.uuid4().hex}.tmp"
        temp_path = output_path.parent / f".sovereign-car-{uuid.uuid4().hex}.tmp"
        tree: dict[str, object] = {}
        single_member = len(manifest.members) == 1
        file_count = 0

        with _CarWriter(spool_path) as writer:
            active.phase("copying")
            with directory(store) as source_fd:
                for member in manifest.members:
                    for item in member.files:
                        rel = (
                            canonical_path(item.path)
                            if single_member
                            else canonical_path(f"{member.member_id}/{item.path}")
                        )
                        with open_file(source_fd, object_path(item.sha256)) as stream:
                            cid, _size, tsize = writer.add_file_stream(
                                stream, control=active
                            )
                        _insert_tree(tree, rel, (cid, tsize))
                        file_count += 1

            provenance_bytes = (
                json.dumps(
                    {
                        "schema_version": "foxlight.sovereign.ipfs-car.v1",
                        "manifest_id": manifest_id,
                        "name": manifest.name,
                        "file_count": file_count,
                    },
                    indent=2,
                    sort_keys=True,
                )
                + "\n"
            ).encode("utf-8")
            provenance_path = _choose_provenance_path(tree)
            prov_cid, prov_len = writer.add_block(CODEC_RAW, provenance_bytes)
            _insert_tree(tree, provenance_path, (prov_cid, prov_len))

            root_cid, _root_tsize = _build_directory_node(writer, tree)
            block_count = writer.block_count
            try:
                car_bytes = writer.write_car(temp_path, root_cid, control=active)
                active.phase("checking")
                verified = verify_car_v1(temp_path)
                if verified["root_cid"] != cid_to_base32(root_cid):
                    raise PreservationError("car_verification_failed")
                if output_path.exists() or output_path.is_symlink():
                    raise PreservationError("car_output_exists")
                temp_path.rename(output_path)
                active.mark_committed()
            except BaseException:
                temp_path.unlink(missing_ok=True)
                raise

    root_b32 = cid_to_base32(root_cid)
    return {
        "manifest_id": manifest_id,
        "name": manifest.name,
        "output_path": str(output_path),
        "root_cid": root_b32,
        "ipfs_uri": f"ipfs://{root_b32}",
        "car_bytes": car_bytes,
        "block_count": block_count,
        "file_count": file_count,
        "provenance_path": provenance_path,
    }


def _parse_car_header_root(header: bytes) -> bytes:
    """Validate minimal CAR v1 DAG-CBOR header and extract its single root CID."""
    # Exact canonical encoding produced by _encode_car_header:
    # 0xa2 'roots' [ Tag(42) bstr(0x00 + cid) ] 'version' 1
    prefix = b"\xa2\x65roots\x81\xd8\x2a"
    suffix = b"\x67version\x01"
    if not header.startswith(prefix) or not header.endswith(suffix):
        raise PreservationError("car_header_invalid")
    body = header[len(prefix) : len(header) - len(suffix)]
    if len(body) < 3:
        raise PreservationError("car_header_invalid")
    first = body[0]
    if 0x40 <= first <= 0x57:
        length = first - 0x40
        raw_tagged = body[1:]
    elif first == 0x58:
        length = body[1]
        raw_tagged = body[2:]
    else:
        raise PreservationError("car_header_invalid")
    if len(raw_tagged) != length or not raw_tagged.startswith(b"\x00"):
        raise PreservationError("car_header_invalid")
    return raw_tagged[1:]


def verify_car_v1(car_path: Path) -> dict[str, JsonValue]:
    """Verify CAR v1 framing, root CID presence, and every block's sha2-256 digest."""
    with car_path.open("rb") as stream:
        header_len = _read_uvarint(stream)
        if header_len is None or header_len == 0 or header_len > 1024 * 1024:
            raise PreservationError("car_header_invalid")
        header = stream.read(header_len)
        if len(header) != header_len:
            raise PreservationError("car_truncated")
        root_cid = _parse_car_header_root(header)

        block_count = 0
        saw_root = False
        while True:
            section_len = _read_uvarint(stream)
            if section_len is None:
                break
            if section_len < 36:
                raise PreservationError("car_block_invalid")
            section = stream.read(section_len)
            if len(section) != section_len:
                raise PreservationError("car_truncated")
            # Parse CIDv1: version(1) + codec + 0x12 + 0x20 + 32-byte sha256
            if section[0] != 1:
                raise PreservationError("car_cid_unsupported")
            codec = section[1]
            if codec not in {CODEC_RAW, CODEC_DAG_PB}:
                raise PreservationError("car_cid_unsupported")
            if section[2] != MULTIHASH_SHA2_256 or section[3] != 32:
                raise PreservationError("car_cid_unsupported")
            cid_bytes = section[:36]
            digest_bytes = section[4:36]
            payload = section[36:]
            if hashlib.sha256(payload).digest() != digest_bytes:
                raise PreservationError("car_block_corrupt")
            if cid_bytes == root_cid:
                saw_root = True
            block_count += 1

    if not saw_root or block_count == 0:
        raise PreservationError("car_root_missing")
    root_b32 = cid_to_base32(root_cid)
    return {
        "valid": True,
        "root_cid": root_b32,
        "ipfs_uri": f"ipfs://{root_b32}",
        "block_count": block_count,
    }


def import_car_to_kubo(
    car_path: Path, *, api_url: str = "http://127.0.0.1:5001", timeout: float = 30.0
) -> dict[str, JsonValue]:
    """Import and pin a verified CAR v1 archive into an explicit loopback Kubo API.

    Restricts ``api_url`` strictly to loopback addresses so this helper never
    transmits local model archives to unverified remote hosts.
    """
    parsed = urlparse(api_url)
    if parsed.scheme != "http" or parsed.hostname not in {
        "127.0.0.1",
        "::1",
        "localhost",
    }:
        raise PreservationError("kubo_loopback_required")
    port = parsed.port or 5001
    verified = verify_car_v1(car_path)
    boundary = f"sovereign-{uuid.uuid4().hex}"
    disposition = (
        f'Content-Disposition: form-data; name="file"; filename="{car_path.name}"\r\n'
    )
    body = (
        (
            f"--{boundary}\r\n"
            + disposition
            + "Content-Type: application/vnd.ipld.car\r\n\r\n"
        ).encode()
        + car_path.read_bytes()
        + f"\r\n--{boundary}--\r\n".encode()
    )
    conn = http.client.HTTPConnection(parsed.hostname, port, timeout=timeout)
    try:
        conn.request(
            "POST",
            "/api/v0/dag/import?pin-roots=true",
            body=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        response = conn.getresponse()
        raw = response.read(64 * 1024)
    except OSError as error:
        raise PreservationError("kubo_unavailable") from error
    finally:
        conn.close()
    if response.status >= 400:
        raise PreservationError("kubo_import_failed")
    return {
        "pinned": True,
        "root_cid": verified["root_cid"],
        "ipfs_uri": verified["ipfs_uri"],
        "kubo_response": raw.decode("utf-8", "replace").strip(),
    }
