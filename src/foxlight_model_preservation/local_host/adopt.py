"""Adopt existing local model folders into Sovereign without re-downloading.

Inspects an owner-selected local directory (such as a GGUF folder, LM Studio /
llama.cpp directory, or a Hugging Face cache snapshot), builds a bounded review
with no network access, and stages verified copies into a fresh signed Library
archive without modifying or deleting the original files.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import cast

from pydantic import JsonValue

from ..hub import WEIGHT_SUFFIXES, repository_id
from ..licences import normalize_license
from ..models import (
    Intake,
    PreservationError,
    Recipe,
    RecipeMember,
    SourceFile,
    canonical_path,
)
from .selection import NOTICE_PATH

MAX_ADOPT_FILES = 1000
MAX_ADOPT_DEPTH = 8
MAX_HEADER_BYTES = 64 * 1024
_REVISION = re.compile(r"^[0-9a-f]{40}$")
_HF_CACHE = re.compile(r"^models--([^/]+)--([^/]+)$")
_LICENSE_LINE = re.compile(r"(?im)^\s*license\s*:\s*([A-Za-z0-9._+-]{1,80})\s*$")
_IGNORE_DIRS = {".git", "__pycache__", ".venv", "node_modules"}
_IGNORE_FILES = {".DS_Store", "Thumbs.db", "desktop.ini"}


def _detect_hf_cache(folder: Path) -> tuple[str | None, str | None, Path | None]:
    """Extract ``(owner/repo, revision, blobs_root)`` for a Hugging Face snapshot."""
    parts = folder.parts
    if len(parts) >= 3 and parts[-2] == "snapshots" and _REVISION.fullmatch(parts[-1]):
        match = _HF_CACHE.fullmatch(parts[-3])
        if match:
            candidate = f"{match.group(1)}/{match.group(2)}"
            try:
                repo = repository_id(candidate)
            except PreservationError:
                return None, None, None
            blobs = folder.parent.parent / "blobs"
            return repo, parts[-1], blobs if blobs.is_dir() else None
    return None, None, None


def _detect_format(paths: list[str]) -> str:
    lowered = [item.lower() for item in paths]
    if any(item.endswith(".gguf") for item in lowered):
        return "gguf"
    if any(item.endswith(".safetensors") for item in lowered):
        if any(item == "mlx_config.json" or "mlx" in item for item in lowered):
            return "mlx"
        return "safetensors"
    if any(item.endswith(".onnx") for item in lowered):
        return "onnx"
    return "weights"


def _read_header(path: Path) -> str:
    """Read at most ``MAX_HEADER_BYTES`` from ``path`` without loading the rest."""
    with path.open("rb") as stream:
        return stream.read(MAX_HEADER_BYTES).decode("utf-8", "ignore")


def _detect_licence(folder: Path, files: dict[str, Path]) -> str | None:
    """Best-effort SPDX licence hint from README frontmatter or LICENSE text."""
    for name in ("README.md", "readme.md"):
        source = files.get(name)
        if source is None:
            continue
        try:
            text = _read_header(source)
        except OSError:
            continue
        if text.startswith("---"):
            end = text.find("\n---", 3)
            header = text[3:end] if end != -1 else text[:2048]
            match = _LICENSE_LINE.search(header)
            if match:
                return normalize_license(match.group(1))
    for name in ("LICENSE", "LICENSE.txt", "LICENSE.md", "COPYING"):
        source = files.get(name)
        if source is None:
            continue
        try:
            text = _read_header(source)
        except OSError:
            continue
        first = text[:2000].lower()
        if "apache license" in first and "version 2.0" in first:
            return normalize_license("Apache-2.0")
        if (
            "mit license" in first
            or "permission is hereby granted, free of charge" in first
        ):
            return normalize_license("MIT")
        if "bsd 3-clause" in first:
            return normalize_license("BSD-3-Clause")
    return None


def _resolve_regular(
    entry: Path, *, blobs_root: Path | None
) -> tuple[Path, int] | None:
    """Accept a regular file, or an HF snapshot symlink targeting its own blobs/."""
    if not entry.is_symlink():
        try:
            info = entry.lstat()
        except OSError:
            return None
        if os.path.isfile(entry) and info.st_size >= 0:
            return entry, info.st_size
        return None
    if blobs_root is None:
        return None
    try:
        resolved = entry.resolve(strict=True)
        blobs_resolved = blobs_root.resolve(strict=True)
        resolved.relative_to(blobs_resolved)
        info = resolved.stat()
    except (OSError, ValueError):
        return None
    if resolved.is_file() and info.st_size >= 0:
        return resolved, info.st_size
    return None


def scan_folder(path_text: str) -> tuple[Path, dict[str, tuple[Path, int]]]:
    """Walk one owner-selected local directory without following outside symlinks.

    Returns ``(resolved_root, {relative_posix_path: (readable_source, size)})``.
    """
    if not path_text or "\0" in path_text or len(path_text) > 2048:
        raise PreservationError("adopt_folder_invalid")
    try:
        root = Path(path_text).expanduser()
        if root.is_symlink() or not root.exists() or not root.is_dir():
            raise PreservationError("adopt_folder_unavailable")
        resolved = root.resolve(strict=True)
    except OSError as error:
        raise PreservationError("adopt_folder_unavailable") from error
    _repo, _rev, blobs_root = _detect_hf_cache(resolved)
    found: dict[str, tuple[Path, int]] = {}
    stack: list[tuple[Path, int]] = [(resolved, 0)]
    while stack:
        current, depth = stack.pop()
        if depth > MAX_ADOPT_DEPTH:
            continue
        try:
            entries = sorted(current.iterdir(), key=lambda item: item.name)
        except OSError as error:
            raise PreservationError("adopt_folder_unavailable") from error
        for entry in entries:
            name = entry.name
            if name in _IGNORE_FILES or (name.startswith(".") and entry.is_dir()):
                continue
            if name in _IGNORE_DIRS and entry.is_dir():
                continue
            if entry.is_dir() and not entry.is_symlink():
                stack.append((entry, depth + 1))
                continue
            resolved_file = _resolve_regular(entry, blobs_root=blobs_root)
            if resolved_file is None:
                continue
            relative = entry.relative_to(resolved).as_posix()
            try:
                clean = canonical_path(relative)
            except PreservationError:
                continue
            if clean == NOTICE_PATH:
                continue
            found[clean] = resolved_file
            if len(found) > MAX_ADOPT_FILES:
                raise PreservationError("adopt_too_many_files")
    if not found:
        raise PreservationError("adopt_folder_empty")
    return resolved, found


def inspect_local_folder(path_text: str) -> dict[str, JsonValue]:
    """Read-only summary of a local model folder for owner review."""
    resolved, found = scan_folder(path_text)
    detected_repo, detected_rev, _blobs = _detect_hf_cache(resolved)
    paths = sorted(found)
    files_by_path = {rel: src for rel, (src, _size) in found.items()}
    fmt = _detect_format(paths)
    licence = _detect_licence(resolved, files_by_path)
    rows: list[JsonValue] = []
    for rel in paths:
        _src, size = found[rel]
        rows.append(
            {
                "path": rel,
                "size_bytes": size,
                "weight": rel.lower().endswith(WEIGHT_SUFFIXES),
            }
        )
    name = (
        detected_repo.split("/", 1)[1]
        if detected_repo
        else (resolved.name or "Local model")
    )
    total_bytes = sum(size for _src, size in found.values())
    return {
        "path": str(resolved),
        "name": name[:200],
        "detected_repository": detected_repo,
        "detected_revision": detected_rev,
        "format": fmt,
        "licence": licence,
        "files": rows,
        "default_files": cast(list[JsonValue], paths),
        "total_bytes": total_bytes,
    }


def _local_slug(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", name.strip()).strip("-.")[:90]
    return slug or "model"


def local_recipe(
    *,
    name: str,
    repository: str | None,
    revision: str | None,
    licence: str | None,
    format_name: str,
    files: list[str],
    notice_paths: list[str],
) -> Recipe:
    """Build a strict owner-capture Recipe for an adopted local model folder."""
    clean_name = name.strip()[:200]
    if not clean_name:
        raise PreservationError("invalid_control")
    if repository:
        origin_repo = repository_id(repository.strip())
    else:
        origin_repo = "local/" + _local_slug(clean_name)
    if revision:
        clean_rev = revision.strip().lower()
        if not _REVISION.fullmatch(clean_rev):
            raise PreservationError("invalid_control")
        origin_rev = clean_rev
    else:
        origin_rev = "0" * 40
    normalized_licence = normalize_license(licence) if licence else None
    license_id = normalized_licence or "unspecified"
    terms_ref = (
        notice_paths[0]
        if notice_paths
        else f"local-adoption:{origin_repo}@{origin_rev}"
    )
    member_files = tuple(
        SourceFile(path=canonical_path(path)) for path in sorted(set(files))
    )
    if not member_files:
        raise PreservationError("adopt_folder_empty")
    selected_notices = tuple(sorted(set(notice_paths)))
    member = RecipeMember(
        member_id="weights",
        artifact_identity=f"{origin_repo}@{origin_rev}",
        role="weights",
        format=format_name[:40] or "weights",
        origin_repository=origin_repo,
        origin_revision=origin_rev,
        retained_card={
            "source": "local-adoption",
            "repository": origin_repo,
            "revision": origin_rev,
            "name": clean_name,
            "format": format_name,
            **({"license": normalized_licence} if normalized_licence else {}),
        },
        intake=Intake(
            audience="private",
            license_id=license_id,
            terms_reference=terms_ref,
            decision=(
                "Adopted from an existing local folder by the owner; "
                "re-verified byte for byte before storing."
            ),
            notice_paths=selected_notices,
        ),
        files=member_files,
    )
    return Recipe(
        schema_version="foxlight.model-preservation.v1",
        name=clean_name,
        root_member="weights",
        workloads=("text",),
        runtime_requirements=(),
        members=(member,),
    )
