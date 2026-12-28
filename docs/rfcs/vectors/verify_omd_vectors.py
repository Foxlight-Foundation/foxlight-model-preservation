#!/usr/bin/env python3
"""Standalone reference validator for Open Model Discovery (omd.v1) golden vectors."""

from __future__ import annotations

import base64
import hashlib
import json
import struct
import sys
from pathlib import Path
from typing import Any, cast

import rfc8785
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

DEFAULT_VECTORS = Path(__file__).resolve().parent / "omd-v1-golden-vectors.json"
BEP44_MAGIC = b"omd-head-v1:"
BEP44_LENGTH = 92
BEP52_BLOCK_BYTES = 16384
BEP52_PIECE_LENGTH = 65536


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def bencode(value: Any) -> bytes:
    """Encode integers, bytes, lists, and byte-keyed dicts using BitTorrent bencode."""
    if isinstance(value, int) and not isinstance(value, bool):
        return b"i" + str(value).encode("ascii") + b"e"
    if isinstance(value, bytes):
        return str(len(value)).encode("ascii") + b":" + value
    if isinstance(value, list):
        return b"l" + b"".join(bencode(item) for item in value) + b"e"
    if isinstance(value, dict):
        items = cast(dict[bytes, Any], value)
        return (
            b"d"
            + b"".join(bencode(k) + bencode(items[k]) for k in sorted(items))
            + b"e"
        )
    raise TypeError(f"unsupported bencode value type: {type(value).__name__}")


def bep52_pieces_root(data: bytes, piece_length: int = BEP52_PIECE_LENGTH) -> bytes:
    """Compute the BEP 52 Merkle pieces root for a single file."""
    if not data:
        return b""
    leaves = [
        hashlib.sha256(data[i : i + BEP52_BLOCK_BYTES]).digest()
        for i in range(0, len(data), BEP52_BLOCK_BYTES)
    ]
    blocks_per_piece = piece_length // BEP52_BLOCK_BYTES
    if len(leaves) == 1:
        return leaves[0]

    def _merkle(nodes: list[bytes], pad_node: bytes) -> bytes:
        size = 1
        while size < len(nodes):
            size <<= 1
        layer = nodes + [pad_node] * (size - len(nodes))
        while len(layer) > 1:
            layer = [
                hashlib.sha256(layer[i] + layer[i + 1]).digest()
                for i in range(0, len(layer), 2)
            ]
        return layer[0]

    if len(leaves) <= blocks_per_piece:
        return _merkle(leaves, b"\x00" * 32)
    piece_hashes: list[bytes] = []
    for i in range(0, len(leaves), blocks_per_piece):
        chunk = leaves[i : i + blocks_per_piece]
        chunk += [b"\x00" * 32] * (blocks_per_piece - len(chunk))
        piece_hashes.append(_merkle(chunk, b"\x00" * 32))
    pad_piece = _merkle([b"\x00" * 32] * blocks_per_piece, b"\x00" * 32)
    return _merkle(piece_hashes, pad_piece)


def bep52_v2_infohash(
    filename: str, data: bytes, piece_length: int = BEP52_PIECE_LENGTH
) -> str:
    """Compute the canonical BEP 52 v2-only single-file infohash (64 lowercase hex)."""
    name_bytes = filename.encode("utf-8")
    attr: dict[bytes, Any] = {b"length": len(data)}
    if data:
        attr[b"pieces root"] = bep52_pieces_root(data, piece_length)
    info: dict[bytes, Any] = {
        b"file tree": {name_bytes: {b"": attr}},
        b"meta version": 2,
        b"name": name_bytes,
        b"piece length": piece_length,
    }
    return hashlib.sha256(bencode(info)).hexdigest()


def key_id_for_public_key(public_key_raw: bytes) -> str:
    """Derive the canonical Ed25519 key identifier from raw 32-byte key material."""
    _require(len(public_key_raw) == 32, "Ed25519 public key must be 32 bytes")
    return "ed25519:" + hashlib.sha256(public_key_raw).hexdigest()


def dsse_pae(payload_type: str, payload: bytes) -> bytes:
    """Build standard DSSE v1 Pre-Authentication Encoding bytes."""
    encoded_type = payload_type.encode("utf-8")
    return (
        b"DSSEv1 %d " % len(encoded_type)
        + encoded_type
        + b" %d " % len(payload)
        + payload
    )


def leading_zero_bits(digest: bytes) -> int:
    """Count leading zero bits in a raw hash digest."""
    bits = 0
    for byte in digest:
        if byte == 0:
            bits += 8
        else:
            bits += 8 - byte.bit_length()
            break
    return bits


def verify_dsse_envelope(
    envelope: dict[str, Any],
    public_key_b64: str,
    expected_evidence_id: str,
    expected_schema: str,
    role: str,
    expected_payload_sha256: str | None = None,
) -> dict[str, Any]:
    """Verify DSSE v1 signature, RFC 8785 Evidence ID, and canonical payload hash."""
    public_raw = base64.b64decode(public_key_b64, validate=True)
    expected_kid = key_id_for_public_key(public_raw)

    envelope_canon = rfc8785.dumps(envelope)
    actual_evidence_id = hashlib.sha256(envelope_canon).hexdigest()
    _require(
        actual_evidence_id == expected_evidence_id,
        f"evidence_id mismatch: {actual_evidence_id} != {expected_evidence_id}",
    )

    payload_bytes = base64.b64decode(envelope["payload"], validate=True)
    if expected_payload_sha256 is not None:
        actual_payload_sha = hashlib.sha256(payload_bytes).hexdigest()
        _require(
            actual_payload_sha == expected_payload_sha256,
            f"payload sha256 mismatch: {actual_payload_sha}",
        )

    payload_obj = cast(dict[str, Any], json.loads(payload_bytes.decode("utf-8")))
    _require(
        rfc8785.dumps(payload_obj) == payload_bytes,
        "decoded payload bytes are not RFC 8785 canonical JSON",
    )

    expected_type = (
        "application/vnd.open-model-discovery."
        + expected_schema.removeprefix("omd.")
        + "+json"
    )
    _require(envelope["payloadType"] == expected_type, "unexpected signing domain")
    _require(payload_obj["schema_version"] == expected_schema, "schema mismatch")
    _require(payload_obj[role + "_key_id"] == expected_kid, "issuer mismatch")
    _require(payload_obj[role + "_public_key"] == public_key_b64, "key mismatch")
    pae = dsse_pae(str(envelope["payloadType"]), payload_bytes)
    pub = Ed25519PublicKey.from_public_bytes(public_raw)
    signatures = cast(list[dict[str, Any]], envelope["signatures"])
    matched = False
    for entry in signatures:
        if entry.get("keyid") == expected_kid:
            sig_bytes = base64.b64decode(str(entry["sig"]), validate=True)
            pub.verify(sig_bytes, pae)
            matched = True
            break
    _require(matched, f"no valid signature matching {expected_kid}")
    return payload_obj


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    _require(len(result) == len(pairs), "duplicate JSON key")
    return result


def verify_vectors_file(path: Path = DEFAULT_VECTORS) -> dict[str, str]:
    """Validate all five OMD v1 golden test vectors and return summary digests."""
    raw = cast(
        dict[str, Any],
        json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique),
    )
    keys = cast(dict[str, dict[str, str]], raw["keys"])

    for role, info in keys.items():
        derived = key_id_for_public_key(
            base64.b64decode(info["public_key_b64"], validate=True)
        )
        _require(derived == info["key_id"], f"{role} key_id mismatch")

    # Vector 1: Holding evidence
    v1 = cast(dict[str, Any], raw["vector_1_holding_evidence"])
    p1 = verify_dsse_envelope(
        v1["envelope"],
        keys["publisher"]["public_key_b64"],
        v1["evidence_id"],
        "omd.evidence.holding.v1",
        "issuer",
        v1["canonical_payload_sha256"],
    )
    _require(p1["schema_version"] == "omd.evidence.holding.v1", "v1 schema mismatch")
    _require(p1["issuer_key_id"] == keys["publisher"]["key_id"], "v1 issuer mismatch")

    # Vector 2: Curator attestation evidence
    v2 = cast(dict[str, Any], raw["vector_2_curator_attestation"])
    p2 = verify_dsse_envelope(
        v2["envelope"],
        keys["curator"]["public_key_b64"],
        v2["evidence_id"],
        "omd.evidence.curator-attestation.v1",
        "curator",
        v2["canonical_payload_sha256"],
    )
    _require(
        p2["schema_version"] == "omd.evidence.curator-attestation.v1",
        "v2 schema mismatch",
    )
    _require(p2["curator_key_id"] == keys["curator"]["key_id"], "v2 curator mismatch")

    # Vector 3: Derived catalog record
    v3 = cast(dict[str, Any], raw["vector_3_catalog_record"])
    record = v3["record"]
    mid = record["manifest_id"]
    _require(record["schema_version"] == "omd.catalog-record.v1", "wrong record")
    _require(mid == p1["manifest_id"] == p2["manifest_id"], "manifest mismatch")
    refs = [(entry["kind"], entry["sha256"]) for entry in record["evidence"]]
    _require(
        refs
        == [
            ("manifest", mid),
            ("holding", v1["evidence_id"]),
            ("attestation", v2["evidence_id"]),
        ],
        "evidence reference mismatch",
    )
    record_canon = rfc8785.dumps(v3["record"])
    _require(
        len(record_canon) == v3["canonical_bytes_len"],
        "v3 canonical length mismatch",
    )
    _require(
        hashlib.sha256(record_canon).hexdigest() == v3["canonical_sha256"],
        "v3 canonical sha256 mismatch",
    )

    # Vector 4: Signed catalog head + 92-byte BEP 44 pointer
    v4 = cast(dict[str, Any], raw["vector_4_catalog_head_and_bep44"])
    p4 = verify_dsse_envelope(
        v4["envelope"],
        keys["relay"]["public_key_b64"],
        v4["head_evidence_id"],
        "omd.catalog-head.v1",
        "publisher",
    )
    _require(p4["schema_version"] == "omd.catalog-head.v1", "v4 schema mismatch")
    expected_chunk_id = hashlib.sha256(
        str(v3["record"]["manifest_id"]).encode("ascii")
    ).hexdigest()[:2]
    expected_chunk_bytes = record_canon + b"\n"
    chunks = cast(list[dict[str, Any]], p4["chunks"])
    _require(len(chunks) == 1, "v4 must contain exactly 1 chunk")
    _require(
        chunks[0]["id"] == expected_chunk_id,
        f"v4 chunk id mismatch: {chunks[0]['id']} != {expected_chunk_id}",
    )
    _require(
        chunks[0]["size_bytes"] == len(expected_chunk_bytes),
        "v4 chunk uncompressed size mismatch",
    )
    _require(
        chunks[0]["sha256"] == hashlib.sha256(expected_chunk_bytes).hexdigest(),
        "v4 chunk canonical sha256 mismatch",
    )
    expected_chunk_v2 = bep52_v2_infohash(
        f"omd-v1-chunk-{expected_chunk_id}.jsonl", expected_chunk_bytes
    )
    _require(
        chunks[0]["torrent_v2"] == expected_chunk_v2,
        f"v4 chunk BEP 52 torrent_v2 mismatch: {chunks[0]['torrent_v2']}",
    )
    bep44 = cast(dict[str, Any], v4["bep44"])
    expected_head_v2 = bep52_v2_infohash(
        "omd-v1-head.json", rfc8785.dumps(v4["envelope"])
    )
    _require(
        bep44["head_torrent_v2_hex"] == expected_head_v2,
        "BEP 44 head_torrent_v2_hex does not match canonical BEP 52 v2 infohash",
    )
    bep_bytes = bytes.fromhex(str(bep44["value_hex"]))
    _require(len(bep_bytes) == BEP44_LENGTH, "BEP 44 pointer must be 92 bytes")
    _require(
        len(bep_bytes) == bep44["value_len_bytes"],
        "BEP 44 value_len_bytes mismatch",
    )
    _require(bep_bytes[:12] == BEP44_MAGIC, "BEP 44 magic prefix mismatch")
    _require(
        bep_bytes[12:44].hex() == v4["head_evidence_id"],
        "BEP 44 head_evidence_id mismatch",
    )
    _require(
        bep_bytes[44:76].hex() == bep44["head_torrent_v2_hex"],
        "BEP 44 head_torrent_v2 mismatch",
    )
    seq, expires_at = struct.unpack(">QQ", bep_bytes[76:92])
    _require(seq == p4["seq"], "BEP 44 seq mismatch")
    _require(expires_at == p4["expires_at"], "BEP 44 expires_at mismatch")

    # A BEP 44 mutable item has its own signature outside the DSSE head.
    public = base64.b64decode(keys["relay"]["public_key_b64"], validate=True)
    salt = b"omd.catalog-head.v1"
    _require(bep44["salt_ascii"].encode("ascii") == salt, "unexpected salt")
    _require(bep44["publisher_pubkey_hex"] == public.hex(), "publisher mismatch")
    _require(bep44["seq"] == seq, "outer sequence mismatch")
    target = hashlib.sha1(public + salt).hexdigest()  # noqa: S324 - BEP 44 address
    _require(bep44["target_hex"] == target, "BEP 44 target mismatch")
    signed = bencode({b"salt": salt, b"seq": seq, b"v": bep_bytes})[1:-1]
    signature = bytes.fromhex(bep44["signature_hex"])
    Ed25519PublicKey.from_public_bytes(public).verify(signature, signed)

    # Vector 5: 20-bit Hashcash listing announce frame
    v5 = cast(dict[str, Any], raw["vector_5_pow_announce_frame"])
    frame = cast(dict[str, Any], v5["frame"])
    _require(frame["schema_version"] == "omd.listing-announce.v1", "wrong frame")
    _require(frame["evidence_id"] == v1["evidence_id"], "announcement mismatch")
    _require(frame["pow_bits"] == 20, "unexpected fixture difficulty")
    frame_canon = rfc8785.dumps(frame)
    _require(len(frame_canon) == v5["frame_bytes_len"], "v5 frame byte length mismatch")
    verify_dsse_envelope(
        frame["listing_envelope"],
        keys["publisher"]["public_key_b64"],
        frame["evidence_id"],
        "omd.evidence.holding.v1",
        "issuer",
    )
    pow_input = (
        b"omd.listing-announce.v1:"
        + bytes.fromhex(str(frame["evidence_id"]))
        + b":"
        + str(frame["epoch_day"]).encode("ascii")
        + b":"
        + str(frame["audience"]).encode("ascii")
        + b":"
        + str(frame["pow_nonce"]).encode("ascii")
    )
    pow_digest = hashlib.sha256(pow_input).digest()
    _require(
        pow_digest.hex() == v5["pow_digest_sha256"],
        "v5 PoW digest mismatch",
    )
    actual_bits = leading_zero_bits(pow_digest)
    _require(
        actual_bits >= int(frame["pow_bits"])
        and actual_bits == v5["leading_zero_bits"],
        f"v5 PoW leading zero bits mismatch: {actual_bits}",
    )

    return {
        "vector_1_evidence_id": str(v1["evidence_id"]),
        "vector_2_evidence_id": str(v2["evidence_id"]),
        "vector_3_canonical_sha256": str(v3["canonical_sha256"]),
        "vector_4_head_evidence_id": str(v4["head_evidence_id"]),
        "vector_5_pow_digest": pow_digest.hex(),
    }


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for verifying OMD v1 golden test vectors."""
    args = sys.argv[1:] if argv is None else argv
    target = Path(args[0]) if args else DEFAULT_VECTORS
    summary = verify_vectors_file(target)
    print(f"Verified all 5 OMD v1 golden vectors in {target}:")
    for name, digest in summary.items():
        print(f"  {name}: {digest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
