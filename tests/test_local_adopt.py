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
