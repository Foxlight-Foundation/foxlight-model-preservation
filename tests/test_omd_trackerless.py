"""Draft 0.3 byte-level example. Dictionaries stand in for DHT and swarm I/O.

No sockets or production client. Only the one-row public fixture and single-block
v2 fallback torrents are supported here. Never use test identities for real data.
"""

from __future__ import annotations

import base64
import hashlib
import json
import struct
from collections.abc import Callable
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from test_omd_rfc_vectors import _validator

from foxlight_model_preservation.models import (
    FileIdentity,
    PreservationError,
    TrustProfile,
)
from foxlight_model_preservation.signing import (
    BUNDLE_TYPE,
    authenticated_encoding,
    canonical_bytes,
    digest,
    load_trust,
    public_record,
    strict_json,
    verify_manifest,
)

WIRE = _validator()
HEAD_TYPE = "application/vnd.open-model-discovery.catalog-head.v1+json"
SALT = b"omd.catalog-head.v1"
POLICY = digest(b"omd.swarm-summary.v1")
NOW = 1_800_000_000  # fixed lab clock
FIXTURE = Path(__file__).resolve().parents[1] / "examples/conformance/v1.json"


def _sha1(data: bytes) -> bytes:
    # BEP 3 and BEP 44 routing addresses.
    return hashlib.sha1(data, usedforsecurity=False).digest()


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _meeting_point() -> bytes:
    return _sha1(
        WIRE.bencode(
            {
                b"length": 1,
                b"name": b"omd-rendezvous-v1",
                b"piece length": 16384,
                b"pieces": _sha1(b"\0"),
            }
        )
    )


def _file_torrent(
    sha: str, size: int, name: str | None = None, piece: int = 1048576
) -> tuple[str, bytes]:
    # Here every public fixture file fits in a single 16 KiB block, so its
    # BEP 52 root is exactly its SHA-256. Larger files need the full Merkle tree.
    # The defaults build the required file torrent. Other names and piece sizes
    # stand in for a public torrent that already existed.
    assert 0 < size <= 16384
    raw_name = (name or sha).encode("utf-8")
    attrs = {b"length": size, b"pieces root": bytes.fromhex(sha)}
    info = {
        b"file tree": {raw_name: {b"": attrs}},
        b"meta version": 2,
        b"name": raw_name,
        b"piece length": piece,
    }
    return digest(WIRE.bencode(info)), WIRE.bencode(
        {b"info": info, b"piece layers": {}}
    )


def _routes(manifest: dict) -> list[dict]:
    mappings = {}
    for member in manifest["members"]:
        for file in member["files"]:
            sha = file["sha256"]
            _, raw = _file_torrent(sha, file["size"])
            route = mappings.setdefault(
                sha,
                {
                    "metainfo": _b64(raw),
                    "metainfo_sha256": digest(raw),
                    "files": [],
                },
            )
            route["files"].append(
                {
                    "member_id": member["member_id"],
                    "path": file["path"],
                    "index": 0,
                }
            )
    for route in mappings.values():
        route["files"].sort(key=lambda f: (f["member_id"], f["path"]))
    return sorted(mappings.values(), key=lambda route: route["metainfo_sha256"])


def _described(manifest: dict) -> dict:
    """Derive the row's search fields, so any reader can check them later."""
    (root,) = [
        m for m in manifest["members"] if m["member_id"] == manifest["root_member"]
    ]
    return {
        "name": manifest["name"],
        "origin_repository": root["origin_repository"],
        "origin_revision": root["origin_revision"],
        "format": root["format"],
        "total_size": sum(f["size"] for m in manifest["members"] for f in m["files"]),
    }


def _publish(
    envelope: dict,
    objects: dict[str, bytes],
    signer_keys: list[str],
    routes: list[dict] | None = None,
) -> tuple[dict, dict]:
    """Rebuild the index and transfer metadata without any old publisher key."""
    manifest = strict_json(base64.b64decode(envelope["payload"]))
    mid = digest(canonical_bytes(manifest))
    swarms = {}
    for sha, data in objects.items():
        assert digest(data) == sha
        swarms[_file_torrent(sha, len(data))[0]] = data

    def put(name: str, data: bytes) -> str:
        infohash = WIRE.bep52_v2_infohash(name, data)
        swarms[infohash] = data
        return infohash

    bundle = canonical_bytes(
        {
            "schema_version": "omd.evidence-bundle.v1",
            "manifest_envelope": envelope,
            "signer_keys": sorted(signer_keys),
            "torrents": _routes(manifest) if routes is None else routes,
        }
    )
    row = {
        "schema_version": "omd.swarm-summary.v1",
        **_described(manifest),
        "manifest_id": mid,
        "manifest_evidence_id": digest(canonical_bytes(envelope)),
        "bundle_v2": put("omd-v1-bundle.json", bundle),
        "bundle_size": len(bundle),
        "bundle_sha256": digest(bundle),
    }
    chunk = canonical_bytes(row) + b"\n"
    bucket = digest(mid.encode("ascii"))[:2]
    key = Ed25519PrivateKey.generate()
    pub = public_record(key)
    raw_key = base64.b64decode(pub.public_key)
    payload = canonical_bytes(
        {
            "schema_version": "omd.catalog-head.v1",
            "publisher_key_id": pub.key_id,
            "publisher_public_key": pub.public_key,
            "issued_at": NOW,
            "expires_at": NOW + 3600,
            "seq": 1,
            "projection_policy_id": POLICY,
            "record_count": 1,
            "bucket_urls": [],
            "deltas": [],
            "chunks": [
                {
                    "id": bucket,
                    "record_count": 1,
                    "size_bytes": len(chunk),
                    "sha256": digest(chunk),
                    "torrent_v2": put(f"omd-v1-chunk-{bucket}.jsonl", chunk),
                }
            ],
        }
    )
    sig = key.sign(authenticated_encoding(HEAD_TYPE, payload))
    head = canonical_bytes(
        {
            "payloadType": HEAD_TYPE,
            "payload": _b64(payload),
            "signatures": [{"keyid": pub.key_id, "sig": _b64(sig)}],
        }
    )
    pointer = (
        b"omd-head-v1:"
        + bytes.fromhex(digest(head))
        + bytes.fromhex(put("omd-v1-head.json", head))
        + struct.pack(">QQ", 1, NOW + 3600)
    )
    signed = WIRE.bencode({b"salt": SALT, b"seq": 1, b"v": pointer})[1:-1]
    # Simulate get_peers returning a listener, then its BEP 10 handshake.
    hello = bytes([20, 0]) + WIRE.bencode({b"omd_keys": [raw_key]})
    dht = {
        _meeting_point(): lambda: hello,
        _sha1(raw_key + SALT): (1, pointer, key.sign(signed)),
    }
    return dht, swarms


def _signers(bundle: dict, row: dict) -> TrustProfile:
    """Check every supplied key against the envelope. This grants no trust."""
    envelope = canonical_bytes(bundle["manifest_envelope"])
    keys = [
        {
            "key_id": WIRE.key_id_for_public_key(base64.b64decode(key, validate=True)),
            "public_key": key,
        }
        for key in bundle["signer_keys"]
    ]
    assert keys and bundle["signer_keys"] == sorted(set(bundle["signer_keys"]))
    profile = load_trust(
        canonical_bytes(
            {
                "schema_version": "foxlight.model-preservation.trust.v1",
                "keys": keys,
                "as_of": "one capture only",
                "threshold": len(keys),
            }
        )
    )
    verify_manifest(envelope, profile, row["manifest_id"])
    return profile


def _fetch(
    routes: list[dict], member_id: str, file: FileIdentity, swarms: dict
) -> bytes:
    """Try the file torrent first, then any other verified route to the file."""
    first, _ = _file_torrent(file.sha256, file.size)
    target = {"member_id": member_id, "path": file.path, "index": 0}
    others = [
        _file_torrent(file.sha256, file.size, "model.bin", 65536)[0]
        for route in routes
        if target in route["files"]
        and b"9:model.bin" in base64.b64decode(route["metainfo"])
    ]
    for infohash in (first, *others):
        if infohash in swarms:
            return swarms[infohash]
    raise KeyError(first)


def _check_routes(routes: list[dict], manifest: dict) -> None:
    """Require every file torrent. Check any extra route to an existing torrent."""
    order = [route["metainfo_sha256"] for route in routes]
    assert order == sorted(set(order))
    required = _routes(manifest)
    for route in required:
        assert route in routes, "missing file torrent"
    sizes = {
        (m["member_id"], f["path"]): (f["sha256"], f["size"])
        for m in manifest["members"]
        for f in m["files"]
    }
    for route in routes:
        if route in required:
            continue
        # This lab recognizes one extra layout: a renamed single-file torrent.
        raw = base64.b64decode(route["metainfo"], validate=True)
        assert digest(raw) == route["metainfo_sha256"]
        targets = [(f["member_id"], f["path"]) for f in route["files"]]
        assert targets == sorted(set(targets)), "repeated target"
        for target in targets:
            sha, size = sizes[target]
            assert raw == _file_torrent(sha, size, "model.bin", 65536)[1]
            assert all(f["index"] == 0 for f in route["files"])


def _recover(
    dht: dict,
    swarms: dict,
    query: str,
    trust: TrustProfile | None = None,
    *,
    known_id: str | None = None,
    accept_unknown: Callable[[dict], bool] = lambda _notice: False,
) -> tuple[dict, dict]:
    """Start with no publisher identity, manifest ID or transfer hash.

    Recovery needs one basis from section 5.2: an enrolled signer, a manifest ID
    the user already had, or an explicit choice to accept an unknown signer.
    """

    def get(name: str, infohash: str) -> bytes:
        data = swarms[infohash]
        assert WIRE.bep52_v2_infohash(name, data) == infohash
        return data

    hello = dht[_meeting_point()]()
    # Fixed one-key example only, not a general bencode decoder.
    prefix = b"\x14\x00d8:omd_keysl32:"
    assert hello.startswith(prefix) and hello.endswith(b"ee")
    hint = hello[len(prefix) : -2]
    assert len(hint) == 32
    seq, pointer, sig = dht[_sha1(hint + SALT)]
    signed = WIRE.bencode({b"salt": SALT, b"seq": seq, b"v": pointer})[1:-1]
    Ed25519PublicKey.from_public_bytes(hint).verify(sig, signed)
    magic, identity, torrent, inner, expiry = struct.unpack(">12s32s32sQQ", pointer)
    assert magic == b"omd-head-v1:" and inner == seq
    head = strict_json(get("omd-v1-head.json", torrent.hex()))
    payload = WIRE.verify_dsse_envelope(
        head, _b64(hint), identity.hex(), "omd.catalog-head.v1", "publisher"
    )
    assert payload["seq"] == seq and payload["projection_policy_id"] == POLICY
    assert payload["issued_at"] <= NOW < expiry == payload["expires_at"]
    (desc,) = payload["chunks"]
    bucket = desc["id"]
    chunk = get(f"omd-v1-chunk-{bucket}.jsonl", desc["torrent_v2"])
    assert len(chunk) == desc["size_bytes"] and digest(chunk) == desc["sha256"]
    row = strict_json(chunk)
    assert canonical_bytes(row) + b"\n" == chunk
    assert row["schema_version"] == "omd.swarm-summary.v1"
    assert digest(row["manifest_id"].encode("ascii"))[:2] == bucket
    assert query.casefold() in row["name"].casefold()
    raw = get("omd-v1-bundle.json", row["bundle_v2"])
    assert digest(raw) == row["bundle_sha256"] and len(raw) == row["bundle_size"]
    bundle = strict_json(raw)
    assert bundle["schema_version"] == "omd.evidence-bundle.v1"
    envelope = bundle["manifest_envelope"]
    assert digest(canonical_bytes(envelope)) == row["manifest_evidence_id"]
    signers = _signers(bundle, row)
    raw_manifest = strict_json(base64.b64decode(envelope["payload"]))
    described = _described(raw_manifest)
    assert {key: row[key] for key in described} == described
    _check_routes(bundle["torrents"], raw_manifest)

    # Decide before touching a model swarm.
    if known_id is not None:
        assert known_id == row["manifest_id"], "not the ID the user has"
        basis = signers
    elif trust is not None:
        basis = trust
    else:
        notice = {"signers": [k.key_id for k in signers.keys], **row}
        if not accept_unknown(notice):
            raise PreservationError("no accepted signer")
        basis = signers
    manifest = verify_manifest(canonical_bytes(envelope), basis, row["manifest_id"])
    recovered = {}
    for member in manifest.members:
        for file in member.files:
            data = _fetch(bundle["torrents"], member.member_id, file, swarms)
            assert len(data) == file.size and digest(data) == file.sha256, "bad file"
            recovered[file.sha256] = data
    return envelope, recovered


def _sample() -> tuple[dict, TrustProfile, dict[str, bytes], list[str]]:
    sample = json.loads(FIXTURE.read_bytes())
    trust = load_trust(canonical_bytes(sample["trust"]))
    objects = {k: base64.b64decode(v) for k, v in sample["objects_base64"].items()}
    return sample["envelope"], trust, objects, [k.public_key for k in trust.keys]


def test_republish_without_original_index_or_publisher() -> None:
    """A second willing holder can rebuild the route using the recovered copy."""
    assert _meeting_point().hex() == "d3e01ff89174496ee83762c3f231fd61963734c7"
    original, trust, objects, keys = _sample()
    dht, swarms = _publish(original, objects, keys)
    # Pin the published example independently of the ephemeral publisher.
    chunk_id = "9d8f831ad2e1a8e0b6185b0630782096a31a8c9e7a653bf7adfd826ab2326cfa"
    rfc = FIXTURE.parents[2] / "docs/rfcs/0001-open-model-discovery.md"
    example = rfc.read_text(encoding="utf-8").split("### 3.1 Build the chunks")[1]
    row = json.loads(example.split("```json")[1].split("```")[0])
    assert swarms[chunk_id] == canonical_bytes(row) + b"\n"
    wrong = trust.model_copy(
        update={"keys": (public_record(Ed25519PrivateKey.generate()),)}
    )
    with pytest.raises(PreservationError, match="trusted signature threshold"):
        _recover(dht, swarms, "fixture", wrong)
    envelope, files = _recover(dht, swarms, "fixture", trust)
    assert files == objects and envelope == original
    new_dht, new_swarms = _publish(envelope, files, keys)
    assert new_dht[_meeting_point()]() != dht[_meeting_point()]()
    assert _recover(new_dht, new_swarms, "FIXTURE", trust) == (envelope, objects)

    # No holder means no pieces. A changed file of the same size also fails.
    sha = max(files, key=lambda k: len(files[k]))
    target, _ = _file_torrent(sha, len(files[sha]))
    del new_swarms[target]
    with pytest.raises(KeyError) as missing:
        _recover(new_dht, new_swarms, "fixture", trust)
    assert missing.value.args == (target,)
    new_swarms[target] = bytes(len(files[sha]))
    with pytest.raises(AssertionError, match="bad file"):
        _recover(new_dht, new_swarms, "fixture", trust)


def test_new_user_can_accept_an_unknown_signer() -> None:
    """A user with no enrolled signers decides before any file is fetched."""
    original, _, objects, keys = _sample()
    dht, swarms = _publish(original, objects, keys)
    without_files = {k: v for k, v in swarms.items() if digest(v) not in objects}
    # Declining is the default. It is reached with every model swarm absent.
    with pytest.raises(PreservationError, match="no accepted signer"):
        _recover(dht, without_files, "fixture")
    shown: list[dict] = []

    def accept(notice: dict) -> bool:
        shown.append(notice)
        return True

    assert _recover(dht, swarms, "fixture", accept_unknown=accept)[1] == objects
    (notice,) = shown
    assert notice["signers"] == [WIRE.key_id_for_public_key(base64.b64decode(keys[0]))]
    assert notice["origin_repository"] == "test/weights"
    # Accepting an unknown signer does not excuse a key that signed nothing.
    stranger = public_record(Ed25519PrivateKey.generate()).public_key
    fake_dht, fake_swarms = _publish(original, objects, [stranger])
    with pytest.raises(PreservationError, match="trusted signature threshold"):
        _recover(fake_dht, fake_swarms, "fixture", accept_unknown=lambda _: True)


def test_known_manifest_id_selects_only_that_capture() -> None:
    """An ID from elsewhere is enough, and a similarly named decoy fails."""
    original, _, objects, keys = _sample()
    payload = base64.b64decode(original["payload"])
    known = digest(payload)
    dht, swarms = _publish(original, objects, keys)
    assert _recover(dht, swarms, "fixture", known_id=known)[1] == objects

    decoy = strict_json(payload)
    decoy["runtime_requirements"] = ["decoy"]
    data = canonical_bytes(decoy)
    key = Ed25519PrivateKey.generate()
    signature = {
        "keyid": public_record(key).key_id,
        "sig": _b64(key.sign(authenticated_encoding(BUNDLE_TYPE, data))),
    }
    envelope = {
        "payloadType": BUNDLE_TYPE,
        "payload": _b64(data),
        "signatures": [signature],
    }
    dht, swarms = _publish(envelope, objects, [public_record(key).public_key])
    with pytest.raises(AssertionError, match="not the ID the user has"):
        _recover(dht, swarms, "fixture", known_id=known)


def test_existing_torrent_is_an_extra_route() -> None:
    """A bundle can add an existing swarm but cannot omit the file torrents."""
    original, trust, objects, keys = _sample()
    manifest = strict_json(base64.b64decode(original["payload"]))
    required = _routes(manifest)
    sha = max(objects, key=lambda k: len(objects[k]))
    infohash, raw = _file_torrent(sha, len(objects[sha]), "model.bin", 65536)
    target, _ = _file_torrent(sha, len(objects[sha]))
    assert infohash != target
    files = [{"member_id": "tokenizer", "path": "model.bin", "index": 0}]
    extra = {"metainfo": _b64(raw), "metainfo_sha256": digest(raw), "files": files}

    def ordered(routes: list[dict]) -> list[dict]:
        return sorted(routes, key=lambda route: route["metainfo_sha256"])

    dht, swarms = _publish(original, objects, keys, ordered([*required, extra]))
    # Only the holders of the older torrent are still online for this file.
    swarms[infohash] = swarms.pop(target)
    assert _recover(dht, swarms, "fixture", trust)[1] == objects

    partial = [
        r
        for r in required
        if sha not in base64.b64decode(r["metainfo"]).decode("latin-1")
    ]
    assert len(partial) == len(required) - 1
    dht, swarms = _publish(original, objects, keys, ordered([*partial, extra]))
    with pytest.raises(AssertionError, match="missing file torrent"):
        _recover(dht, swarms, "fixture", trust)
