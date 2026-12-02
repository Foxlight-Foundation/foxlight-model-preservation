"""Local model folder adoption: zero re-download into verified Library copies."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_local_owner import finish, submit

from foxlight_model_preservation.local_host.adopt import inspect_local_folder
from foxlight_model_preservation.local_host.owner import LocalOwner
from foxlight_model_preservation.models import PreservationError


def test_inspect_detects_gguf_licence_and_hf_cache_snapshot(tmp_path: Path) -> None:
    commit = "a" * 40
    cache = tmp_path / "models--acme--tiny-gguf"
    blobs = cache / "blobs"
    snap = cache / "snapshots" / commit
    blobs.mkdir(parents=True)
    snap.mkdir(parents=True)

    weight_blob = blobs / ("b" * 64)
    weight_blob.write_bytes(b"gguf-bytes-1234")
    (snap / "tiny-Q4_K_M.gguf").symlink_to(weight_blob)
    (snap / "README.md").write_text("---\nlicense: apache-2.0\n---\n# Tiny\n")
    # Symlink outside blobs/ is ignored cleanly.
    outside = tmp_path / "secret.txt"
    outside.write_text("nope")
    (snap / "escape.txt").symlink_to(outside)

    info = inspect_local_folder(str(snap))
    assert info["detected_repository"] == "acme/tiny-gguf"
    assert info["detected_revision"] == commit
    assert info["format"] == "gguf"
    assert info["licence"] == "apache-2.0"
    paths = [row["path"] for row in info["files"]]
    assert paths == ["README.md", "tiny-Q4_K_M.gguf"]
    assert "escape.txt" not in paths


def test_adopt_local_folder_creates_verified_copy_without_modifying_source(
    tmp_path: Path,
) -> None:
    folder = tmp_path / "my-local-model"
    folder.mkdir()
    (folder / "model.gguf").write_bytes(b"weights-payload" * 100)
    (folder / "LICENSE").write_text("Apache License\nVersion 2.0\n")
    before = (folder / "model.gguf").read_bytes()

    owner = LocalOwner(tmp_path / "home")
    try:
        review = owner.control("adopt-review", {"path": str(folder)})
        assert review["format"] == "gguf"
        assert review["licence"] == "apache-2.0"
        plan = owner.control(
            "plan",
            {
                "kind": "receive",
                "origin": "local",
                "path": str(folder),
                "name": "My Local Model",
                "repository": "acme/my-local-model",
                "licence": "Apache-2.0",
                "format": "gguf",
                "files": ["LICENSE", "model.gguf"],
            },
        )
        assert plan["origin"] == "local"
        assert plan["file_count"] == 2
        job = finish(owner, submit(owner, plan), seconds=60)
        assert job["state"] == "succeeded", job
        page = owner.read()
        assert len(page["copies"]) == 1
        assert page["copies"][0]["name"] == "My Local Model"
        # Original local folder stays completely intact.
        assert (folder / "model.gguf").read_bytes() == before
        # Job source attribution records local folder.
        done = next(item for item in page["jobs"] if item["job_id"] == job["job_id"])
        assert done["sources"]["local_files"] == 2
        # Because Apache-2.0 is open, community sharing immediately sees it as eligible.
        community = owner.control("community-read", {})
        assert community["copies"][0]["status"] == "eligible"
    finally:
        owner.close()


def test_adopt_refuses_symlink_root_and_empty_folder(tmp_path: Path) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(PreservationError, match="adopt_folder_empty"):
        inspect_local_folder(str(empty))
    link = tmp_path / "link"
    link.symlink_to(empty, target_is_directory=True)
    with pytest.raises(PreservationError, match="adopt_folder_unavailable"):
        inspect_local_folder(str(link))


def test_adopt_licence_detection_bounds_read_to_max_header_bytes(
    tmp_path: Path,
) -> None:
    """Large README/LICENSE files only read up to MAX_HEADER_BYTES."""
    from foxlight_model_preservation.local_host.adopt import (
        MAX_HEADER_BYTES,
        _read_header,
    )

    folder = tmp_path / "huge-readme"
    folder.mkdir()
    readme = folder / "README.md"
    # Write a 1 MiB README with licence frontmatter at the top.
    readme.write_bytes(b"---\nlicense: mit\n---\n" + b"x" * (1024 * 1024))
    (folder / "model.gguf").write_bytes(b"weights")
    assert len(_read_header(readme)) == MAX_HEADER_BYTES
    info = inspect_local_folder(str(folder))
    assert info["licence"] == "mit"


def _write_ollama_model(
    ollama_root: Path,
    *,
    namespace: str = "library",
    model: str = "llama3.2",
    tag: str = "latest",
    weights: bytes = b"GGUF-ollama-weights-payload",
    license_text: bytes = b"Apache License\nVersion 2.0\n",
) -> Path:
    import hashlib
    import json

    blobs = ollama_root / "blobs"
    blobs.mkdir(parents=True, exist_ok=True)
    w_hash = hashlib.sha256(weights).hexdigest()
    l_hash = hashlib.sha256(license_text).hexdigest()
    (blobs / f"sha256-{w_hash}").write_bytes(weights)
    (blobs / f"sha256-{l_hash}").write_bytes(license_text)

    manifest_path = (
        ollama_root / "manifests" / "registry.ollama.ai" / namespace / model / tag
    )
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(
            {
                "schemaVersion": 2,
                "layers": [
                    {
                        "mediaType": "application/vnd.ollama.image.model",
                        "digest": f"sha256:{w_hash}",
                        "size": len(weights),
                    },
                    {
                        "mediaType": "application/vnd.ollama.image.license",
                        "digest": f"sha256:{l_hash}",
                        "size": len(license_text),
                    },
                ],
            }
        )
    )
    return manifest_path


def test_discover_local_models_finds_skulk_hf_lmstudio_ollama_and_marks_saved(
    tmp_path: Path,
) -> None:
    from foxlight_model_preservation.local_host.adopt import discover_local_models

    home = tmp_path / "user-home"
    # 1. Skulk model
    skulk_model = home / ".skulk" / "models" / "qwen-skulk"
    skulk_model.mkdir(parents=True)
    (skulk_model / "qwen.gguf").write_bytes(b"skulk-weights" * 50)
    # 2. HF cache model
    commit = "c" * 40
    hf_cache = home / ".cache" / "huggingface" / "hub" / "models--org--hf-model"
    (hf_cache / "blobs").mkdir(parents=True)
    blob = hf_cache / "blobs" / ("d" * 64)
    blob.write_bytes(b"hf-weights" * 40)
    snap = hf_cache / "snapshots" / commit
    snap.mkdir(parents=True)
    (snap / "model.safetensors").symlink_to(blob)
    # 3. LM Studio model
    lms = home / ".lmstudio" / "models" / "bartowski" / "tiny-lm"
    lms.mkdir(parents=True)
    (lms / "tiny.gguf").write_bytes(b"lms-weights" * 20)
    # 4. Ollama model
    ollama_manifest = _write_ollama_model(home / ".ollama" / "models")

    result = discover_local_models(
        home=home,
        library_root=tmp_path,
        saved_names={"qwen-skulk"},
    )
    models = result["models"]
    assert isinstance(models, list)
    by_runtime = {row["source_runtime"]: row for row in models}
    assert set(by_runtime) == {"skulk", "huggingface", "lmstudio", "ollama"}
    assert by_runtime["skulk"]["already_saved"] is True
    assert by_runtime["huggingface"]["detected_repository"] == "org/hf-model"
    assert by_runtime["huggingface"]["detected_revision"] == commit
    assert by_runtime["huggingface"]["already_saved"] is False
    assert by_runtime["ollama"]["name"] == "llama3.2:latest"
    assert by_runtime["ollama"]["licence"] == "apache-2.0"
    assert by_runtime["ollama"]["path"] == str(ollama_manifest.resolve())
    assert by_runtime["lmstudio"]["same_volume"] is True


def test_adopt_ollama_manifest_end_to_end(tmp_path: Path) -> None:
    manifest = _write_ollama_model(tmp_path / "ollama" / "models")
    owner = LocalOwner(tmp_path / "home")
    try:
        review = owner.control("adopt-review", {"path": str(manifest)})
        assert review["source_runtime"] == "ollama"
        assert review["format"] == "gguf"
        assert review["licence"] == "apache-2.0"
        files = [row["path"] for row in review["files"]]
        assert "llama3.2-latest.gguf" in files
        assert "LICENSE" in files
        plan = owner.control(
            "plan",
            {
                "kind": "receive",
                "origin": "local",
                "path": str(manifest),
                "name": str(review["name"]),
                "licence": "Apache-2.0",
                "format": "gguf",
                "files": files,
            },
        )
        job = finish(owner, submit(owner, plan), seconds=60)
        assert job["state"] == "succeeded", job
        page = owner.read()
        assert len(page["copies"]) == 1
        assert page["copies"][0]["name"] == "llama3.2:latest"
    finally:
        owner.close()


def test_confirm_local_hf_origin_verifies_lfs_and_git_blobs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hashlib

    from foxlight_model_preservation import hub
    from foxlight_model_preservation.local_host.adopt import confirm_local_hf_origin

    folder = tmp_path / "hf-local"
    folder.mkdir()
    weight_bytes = b"verified-weight-payload"
    config_bytes = b'{"model_type": "qwen2"}\n'
    (folder / "model.gguf").write_bytes(weight_bytes)
    (folder / "config.json").write_bytes(config_bytes)

    snapshot = hub.HubSnapshot(
        repository="acme/tiny",
        revision="f" * 40,
        files=(
            hub.HubFile(
                path="model.gguf",
                size_bytes=len(weight_bytes),
                sha256=hashlib.sha256(weight_bytes).hexdigest(),
                blob_id=None,
            ),
            hub.HubFile(
                path="config.json",
                size_bytes=len(config_bytes),
                sha256=None,
                blob_id=hub.git_blob_id(config_bytes),
            ),
        ),
        licence="apache-2.0",
        gated=False,
        task="text-generation",
        library="gguf",
    )
    monkeypatch.setattr(hub, "snapshot", lambda repo, rev=None, token=None: snapshot)

    ok = confirm_local_hf_origin(str(folder), repository="acme/tiny", revision="f" * 40)
    assert ok["confirmed"] is True
    assert ok["matched_files"] == 2
    assert ok["mismatched_files"] == []

    # Mutate weight file -> confirmation must fail cleanly.
    (folder / "model.gguf").write_bytes(b"tampered-weight-payload")
    bad = confirm_local_hf_origin(str(folder), repository="acme/tiny")
    assert bad["confirmed"] is False
    assert bad["mismatched_files"] == ["model.gguf"]


def test_pack_clone_keeps_isolated_inode_when_source_mutates(tmp_path: Path) -> None:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    from foxlight_model_preservation.local_host.adopt import local_recipe
    from foxlight_model_preservation.models import TrustProfile
    from foxlight_model_preservation.signing import public_record
    from foxlight_model_preservation.storage import pack, verify_store

    src = tmp_path / "src"
    src.mkdir()
    payload = b"cow-clone-isolation-payload" * 500
    src_file = src / "model.gguf"
    src_file.write_bytes(payload)
    (src / "LICENSE").write_text("Apache-2.0\n")
    store = tmp_path / "store"
    key = Ed25519PrivateKey.generate()
    trust = TrustProfile(
        schema_version="foxlight.model-preservation.trust.v1",
        keys=(public_record(key),),
        threshold=1,
        as_of="2026-12-01T00:00:00Z",
    )
    recipe = local_recipe(
        name="Clone Test",
        repository=None,
        revision=None,
        licence="Apache-2.0",
        format_name="gguf",
        files=["LICENSE", "model.gguf"],
        notice_paths=["LICENSE"],
    )
    identity = pack(recipe, {"weights": src}, store, (key,), clone=True)
    # Mutating and deleting the original source must never corrupt the store.
    src_file.write_bytes(b"corrupted" * 10)
    src_file.unlink()
    verify_store(store, identity, trust)


def test_adopt_single_gguf_file_and_reuse_local_object_offline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hashlib
    import time

    from foxlight_model_preservation.cards import ArtifactFile
    from foxlight_model_preservation.local_host import owner as owner_mod
    from foxlight_model_preservation.operations import OperationControl

    payload = b"single-gguf-reusable-weights" * 200
    payload_sha = hashlib.sha256(payload).hexdigest()
    gguf_file = tmp_path / "tiny-q4.gguf"
    gguf_file.write_bytes(payload)

    owner = LocalOwner(tmp_path / "home")
    try:
        review = owner.control("adopt-review", {"path": str(gguf_file)})
        assert review["name"] == "tiny-q4"
        assert review["format"] == "gguf"
        assert [row["path"] for row in review["files"]] == ["tiny-q4.gguf"]
        plan = owner.control(
            "plan",
            {
                "kind": "receive",
                "origin": "local",
                "path": str(gguf_file),
                "name": "tiny-q4",
                "licence": "Apache-2.0",
                "format": "gguf",
                "files": ["tiny-q4.gguf"],
            },
        )
        job = finish(owner, submit(owner, plan), seconds=60)
        assert job["state"] == "succeeded", job

        # Prove _save_file reuses this verified local object with zero network calls.
        def _forbid_download(*_args: object, **_kwargs: object) -> None:
            raise AssertionError("network download must not run when cached locally")

        monkeypatch.setattr(owner_mod, "download_file", _forbid_download)
        reused_dest = tmp_path / "reused" / "tiny-q4.gguf"
        control = OperationControl()
        source = owner._save_file(
            "acme/other",
            "a" * 40,
            ArtifactFile(
                path="tiny-q4.gguf",
                size_bytes=len(payload),
                object_id=f"sha256:{payload_sha}",
            ),
            reused_dest,
            tmp_path / "staging",
            control,
            deadline=time.monotonic() + 30,
        )
        assert source == "local"
        assert reused_dest.read_bytes() == payload
    finally:
        owner.close()
