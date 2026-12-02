"""Tests for universal model input resolution and local deduplication preview."""

from __future__ import annotations

import base64
import hashlib
import os
from pathlib import Path

import pytest

from foxlight_model_preservation.hub import HubFile
from foxlight_model_preservation.input_resolver import (
    DedupFile,
    preview_deduplication,
    resolve_input,
)
from foxlight_model_preservation.local_host.owner import LocalOwner
from foxlight_model_preservation.models import PreservationError

_CID_V0 = "QmYwAPJzv5CZsnA625s3Xf2nemtYgPpHdWEz79ojWnPbdG"
_CID_V1 = "bafybeigdyrzt5sfp7udm7hu76uh7y26nf3efuylqabf3oclgtqy55fbzdi"
_MANIFEST_HEX = "a" * 64
_BTIH_HEX = "0123456789abcdef0123456789abcdef01234567"


def test_resolve_huggingface_variants() -> None:
    bare = resolve_input("Qwen/Qwen2.5-7B-Instruct")
    assert bare.kind == "huggingface"
    assert bare.repository == "Qwen/Qwen2.5-7B-Instruct"
    assert bare.revision is None
    assert bare.display_name == "Qwen2.5-7B-Instruct"

    pinned = resolve_input("bartowski/Qwen2.5-7B-Instruct-GGUF@main")
    assert pinned.kind == "huggingface"
    assert pinned.repository == "bartowski/Qwen2.5-7B-Instruct-GGUF"
    assert pinned.revision == "main"

    tree = resolve_input(
        "https://huggingface.co/Qwen/Qwen2.5-7B-Instruct/tree/a1b2c3d4"
    )
    assert tree.kind == "huggingface"
    assert tree.repository == "Qwen/Qwen2.5-7B-Instruct"
    assert tree.revision == "a1b2c3d4"
    assert tree.file_path is None

    file_url = resolve_input(
        "https://hf.co/bartowski/Qwen2.5-7B-Instruct-GGUF/resolve/main/Q4_K_M/model.gguf?download=true"
    )
    assert file_url.kind == "huggingface"
    assert file_url.repository == "bartowski/Qwen2.5-7B-Instruct-GGUF"
    assert file_url.revision == "main"
    assert file_url.file_path == "Q4_K_M/model.gguf"


def test_resolve_rejects_reserved_hf_sections() -> None:
    for raw in (
        "https://huggingface.co/datasets/org/data",
        "https://huggingface.co/spaces/org/app",
        "https://hf.co/docs/transformers/index",
        "datasets/org",
    ):
        with pytest.raises(PreservationError):
            resolve_input(raw)


def test_resolve_pirateface_variants() -> None:
    url = resolve_input("https://pirateface.co/models/meta-llama/Llama-3.1-8B")
    assert url.kind == "pirateface"
    assert url.repository == "meta-llama/Llama-3.1-8B"
    assert url.display_name == "Llama-3.1-8B"

    scheme = resolve_input("pirateface:org/removed-model@deadbeef")
    assert scheme.kind == "pirateface"
    assert scheme.repository == "org/removed-model"
    assert scheme.revision == "deadbeef"


def test_resolve_magnet_v1_hex_base32_and_v2() -> None:
    raw = (
        f"magnet:?xt=urn:btih:{_BTIH_HEX.upper()}"
        "&dn=Qwen2.5-7B%20GGUF"
        "&tr=https://tracker.example/announce"
        "&tr=https://user:secret@tracker.bad/announce"
        "&ws=https://mirror.example/weights/"
    )
    resolved = resolve_input(raw)
    assert resolved.kind == "magnet"
    assert resolved.infohash == _BTIH_HEX
    assert resolved.display_name == "Qwen2.5-7B GGUF"
    assert resolved.trackers == ("https://tracker.example/announce",)
    assert resolved.web_seeds == ("https://mirror.example/weights/",)

    b32 = base64.b32encode(bytes.fromhex(_BTIH_HEX)).decode("ascii")
    resolved_b32 = resolve_input(f"magnet:?xt=urn:btih:{b32}")
    assert resolved_b32.kind == "magnet"
    assert resolved_b32.infohash == _BTIH_HEX

    v2 = resolve_input(f"magnet:?xt=urn:btmh:1220{_MANIFEST_HEX}")
    assert v2.kind == "magnet"
    assert v2.infohash is None
    assert v2.infohash_v2 == _MANIFEST_HEX

    with pytest.raises(PreservationError, match="input_invalid"):
        resolve_input("magnet:?dn=missing-xt")


def test_resolve_ipfs_variants_and_rejections() -> None:
    native = resolve_input(f"ipfs://{_CID_V0}")
    assert native.kind == "ipfs"
    assert native.cid == _CID_V0
    assert native.subpath is None

    path_style = resolve_input(f"/ipfs/{_CID_V1}/weights/model.gguf")
    assert path_style.kind == "ipfs"
    assert path_style.cid == _CID_V1
    assert path_style.subpath == "weights/model.gguf"
    assert path_style.display_name == "model.gguf"

    gateway = resolve_input(f"https://ipfs.io/ipfs/{_CID_V1}/config.json")
    assert gateway.kind == "ipfs"
    assert gateway.cid == _CID_V1
    assert gateway.subpath == "config.json"

    subdomain = resolve_input(f"https://{_CID_V1}.ipfs.dweb.link/model.gguf")
    assert subdomain.kind == "ipfs"
    assert subdomain.cid == _CID_V1
    assert subdomain.subpath == "model.gguf"

    for bad in (
        "ipfs://not-a-valid-cid",
        f"ipfs://{_CID_V1}/../etc/passwd",
        f"https://ipfs.io/ipfs/{_CID_V1}/../../escape",
    ):
        with pytest.raises(PreservationError, match="input_invalid"):
            resolve_input(bad)


def test_resolve_buckets_and_mirrors() -> None:
    bucket = resolve_input("s3://foxlight-models/releases/qwen")
    assert bucket.kind == "bucket"
    assert bucket.scheme == "s3"
    assert bucket.bucket == "foxlight-models"
    assert bucket.prefix == "releases/qwen"

    r2 = resolve_input("r2://community-mirror")
    assert r2.kind == "bucket"
    assert r2.scheme == "r2"
    assert r2.bucket == "community-mirror"
    assert r2.prefix is None

    mirror = resolve_input("https://mirror.example.org/sovereign/")
    assert mirror.kind == "mirror"
    assert mirror.url == "https://mirror.example.org/sovereign/"

    for bad in (
        "s3://BAD_BUCKET/path",
        "s3://valid-bucket/../escape",
        "https://user:pass@mirror.example.org/models",
        "javascript:alert(1)",
        "file:///etc/passwd",
        "ftp://mirror.example.org/model.gguf",
    ):
        with pytest.raises(PreservationError, match="input_invalid"):
            resolve_input(bad)


def test_resolve_manifest_ids() -> None:
    for raw in (
        _MANIFEST_HEX.upper(),
        f"sha256:{_MANIFEST_HEX}",
        f"sovereign:manifest:{_MANIFEST_HEX}",
        f"pmf:{_MANIFEST_HEX}",
    ):
        resolved = resolve_input(raw)
        assert resolved.kind == "manifest_id"
        assert resolved.manifest_id == _MANIFEST_HEX

    with pytest.raises(PreservationError, match="input_invalid"):
        resolve_input("sovereign:manifest:nothex")


def test_resolve_local_paths_and_refuse_symlinks(tmp_path: Path) -> None:
    model_dir = tmp_path / "my-model"
    model_dir.mkdir()
    gguf = model_dir / "model.gguf"
    gguf.write_bytes(b"GGUF")
    torrent = tmp_path / "model.torrent"
    torrent.write_bytes(b"d4:infod4:name4:teste")
    link = tmp_path / "linked-model"
    os.symlink(model_dir, link)

    resolved_dir = resolve_input(str(model_dir))
    assert resolved_dir.kind == "local_folder"
    assert resolved_dir.exists is True

    resolved_file = resolve_input(str(gguf))
    assert resolved_file.kind == "local_file"
    assert resolved_file.exists is True

    resolved_torrent = resolve_input(str(torrent))
    assert resolved_torrent.kind == "torrent_file"
    assert resolved_torrent.exists is True

    resolved_link = resolve_input(str(link))
    assert resolved_link.exists is False

    missing = resolve_input(str(tmp_path / "does-not-exist"))
    assert missing.kind == "local_folder"
    assert missing.exists is False


def test_resolve_rejects_free_text_and_control_chars() -> None:
    with pytest.raises(PreservationError, match="input_unrecognized"):
        resolve_input("qwen 2.5 7b instruct")
    for bad in ("", "   ", "org/model\nnewline", "org/model\x00nul", "a" * 3000):
        with pytest.raises(PreservationError, match="input_invalid"):
            resolve_input(bad)


def test_preview_deduplication_counts_reused_and_rejects_symlinks_or_size_mismatch(
    tmp_path: Path,
) -> None:
    store_a = tmp_path / "store-a"
    store_b = tmp_path / "store-b"
    (store_a / "objects" / "sha256").mkdir(parents=True)
    (store_b / "objects" / "sha256").mkdir(parents=True)

    payload_a = b"tokenizer-bytes"
    hash_a = hashlib.sha256(payload_a).hexdigest()
    (store_a / "objects" / "sha256" / hash_a).write_bytes(payload_a)

    payload_b = b"weight-shard-bytes-1234"
    hash_b = hashlib.sha256(payload_b).hexdigest()
    (store_b / "objects" / "sha256" / hash_b).write_bytes(payload_b)

    # Size-mismatched object must NOT be counted as reusable.
    hash_bad_size = hashlib.sha256(b"expected-longer").hexdigest()
    (store_a / "objects" / "sha256" / hash_bad_size).write_bytes(b"short")

    # Symlinked object must NOT be counted as reusable.
    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"symlink-payload")
    hash_symlink = hashlib.sha256(b"symlink-payload").hexdigest()
    os.symlink(outside, store_a / "objects" / "sha256" / hash_symlink)

    preview = preview_deduplication(
        [store_a, store_b],
        [
            DedupFile("tokenizer.json", len(payload_a), hash_a),
            DedupFile("model.safetensors", len(payload_b), hash_b),
            DedupFile("bad-size.bin", len(b"expected-longer"), hash_bad_size),
            DedupFile("linked.bin", len(b"symlink-payload"), hash_symlink),
            DedupFile("missing.bin", 100, "b" * 64),
            DedupFile("unhashed.txt", 42, None),
        ],
    )
    assert preview.total_files == 6
    assert preview.reused_files == 2
    assert preview.reused_bytes == len(payload_a) + len(payload_b)
    assert preview.reused_paths == ("tokenizer.json", "model.safetensors")
    assert preview.download_files == 4
    assert (
        preview.download_bytes
        == len(b"expected-longer") + len(b"symlink-payload") + 100 + 42
    )
    assert preview.unknown_hash_files == 1


def test_local_owner_resolve_input_and_dedup_preview(tmp_path: Path) -> None:
    owner = LocalOwner(tmp_path / "home")
    try:
        resolved = owner.control(
            "resolve-input", {"query": f"ipfs://{_CID_V1}/model.gguf"}
        )
        assert resolved["kind"] == "ipfs"
        assert resolved["cid"] == _CID_V1
        assert resolved["subpath"] == "model.gguf"

        manifest_res = owner.control("resolve-input", {"query": _MANIFEST_HEX})
        assert manifest_res["kind"] == "manifest_id"
        assert manifest_res["already_saved"] is False

        dedup = owner._dedup_preview(
            (HubFile(path="config.json", size_bytes=12, sha256="c" * 64, blob_id=None),)
        )
        assert dedup["total_files"] == 1
        assert dedup["reused_files"] == 0
        assert dedup["download_bytes"] == 12
    finally:
        owner.close()
