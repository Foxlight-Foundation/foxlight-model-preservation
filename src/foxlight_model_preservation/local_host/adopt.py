"""Adopt existing local model folders into Sovereign without re-downloading.

Inspects an owner-selected local directory (such as a Skulk, GGUF, LM Studio,
llama.cpp, MLX, Ollama, or Hugging Face cache snapshot), optionally discovers
models already on disk in standard local runtime locations, builds a bounded
review with no network access by default, and stages verified CoW-cloned copies
into a fresh signed Library archive without modifying or deleting the originals.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from collections.abc import Iterable
from pathlib import Path
from typing import cast

from pydantic import JsonValue

from .. import hub
from ..hub import WEIGHT_SUFFIXES, git_blob_id, repository_id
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
MAX_OLLAMA_MANIFEST_BYTES = 64 * 1024
MAX_DISCOVERED_MODELS = 100
MAX_DISCOVER_DEPTH = 6
MAX_GIT_BLOB_BYTES = 16 * 1024 * 1024
_REVISION = re.compile(r"^[0-9a-f]{40}$")
_HEX_64 = re.compile(r"^[0-9a-f]{64}$")
_HF_CACHE = re.compile(r"^models--([^/]+)--([^/]+)$")
_LICENSE_LINE = re.compile(r"(?im)^\s*license\s*:\s*([A-Za-z0-9._+-]{1,80})\s*$")
_IGNORE_DIRS = {".git", "__pycache__", ".venv", "node_modules"}
_IGNORE_FILES = {".DS_Store", "Thumbs.db", "desktop.ini"}
_OLLAMA_MODEL_MEDIA = "application/vnd.ollama.image.model"
_OLLAMA_LICENSE_MEDIA = "application/vnd.ollama.image.license"
_OLLAMA_TEMPLATE_MEDIA = "application/vnd.ollama.image.template"
_OLLAMA_PARAMS_MEDIA = "application/vnd.ollama.image.params"
_OLLAMA_SYSTEM_MEDIA = "application/vnd.ollama.image.system"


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


def _ollama_root_for_manifest(path: Path) -> tuple[Path, str] | None:
    """Return ``(models_root, model_label)`` if ``path`` is an Ollama manifest file."""
    parts = path.parts
    for index in range(len(parts) - 2, -1, -1):
        if parts[index] == "manifests":
            models_root = Path(*parts[:index]) if index > 0 else Path("/")
            blobs = models_root / "blobs"
            if blobs.is_dir() and not blobs.is_symlink():
                rel = parts[index + 1 :]
                if len(rel) >= 2:
                    tag = rel[-1]
                    model_name = rel[-2]
                    namespace = rel[-3] if len(rel) >= 3 else "library"
                    label = (
                        f"{model_name}:{tag}"
                        if namespace == "library"
                        else f"{namespace}/{model_name}:{tag}"
                    )
                    return models_root, label
    return None


def _scan_ollama_manifest(
    manifest_file: Path,
) -> tuple[Path, dict[str, tuple[Path, int]], str] | None:
    """Parse one Ollama manifest JSON and resolve its regular blob layers."""
    info_root = _ollama_root_for_manifest(manifest_file)
    if info_root is None:
        return None
    models_root, label = info_root
    try:
        st = manifest_file.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_size > MAX_OLLAMA_MANIFEST_BYTES:
            return None
        raw = json.loads(manifest_file.read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(raw, dict):
        return None
    manifest_obj = cast(dict[str, object], raw)
    layers_raw = manifest_obj.get("layers")
    if not isinstance(layers_raw, list) or not layers_raw:
        return None
    layers_list = cast(list[object], layers_raw)
    blobs_dir = (models_root / "blobs").resolve(strict=True)
    slug = _local_slug(label.replace(":", "-").replace("/", "-"))
    found: dict[str, tuple[Path, int]] = {}
    layer_index = 0

    def _resolve_blob(digest_text: object) -> tuple[Path, int] | None:
        if not isinstance(digest_text, str) or not digest_text.startswith("sha256:"):
            return None
        hex_digest = digest_text[7:].lower()
        if not _HEX_64.fullmatch(hex_digest):
            return None
        blob = blobs_dir / f"sha256-{hex_digest}"
        try:
            blob_stat = blob.lstat()
        except OSError:
            return None
        if not stat.S_ISREG(blob_stat.st_mode) or blob_stat.st_size < 0:
            return None
        return blob, blob_stat.st_size

    config_raw = manifest_obj.get("config")
    if isinstance(config_raw, dict):
        cfg_obj = cast(dict[str, object], config_raw)
        cfg_blob = _resolve_blob(cfg_obj.get("digest"))
        if cfg_blob is not None:
            found["config.json"] = cfg_blob

    model_count = 0
    for layer_raw in layers_list:
        if not isinstance(layer_raw, dict):
            continue
        layer = cast(dict[str, object], layer_raw)
        resolved_blob = _resolve_blob(layer.get("digest"))
        if resolved_blob is None:
            raise PreservationError("adopt_file_missing")
        media_raw = layer.get("mediaType")
        media = media_raw if isinstance(media_raw, str) else ""
        if media == _OLLAMA_MODEL_MEDIA:
            name = f"{slug}.gguf" if model_count == 0 else f"{slug}-{model_count}.gguf"
            model_count += 1
        elif media == _OLLAMA_LICENSE_MEDIA and "LICENSE" not in found:
            name = "LICENSE"
        elif media == _OLLAMA_TEMPLATE_MEDIA and "ollama-template.txt" not in found:
            name = "ollama-template.txt"
        elif media == _OLLAMA_PARAMS_MEDIA and "ollama-params.json" not in found:
            name = "ollama-params.json"
        elif media == _OLLAMA_SYSTEM_MEDIA and "ollama-system.txt" not in found:
            name = "ollama-system.txt"
        else:
            layer_index += 1
            name = f"layer-{layer_index:02d}.bin"
        found[canonical_path(name)] = resolved_blob

    if not found or model_count == 0:
        return None
    return manifest_file.resolve(strict=True), found, label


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
    del folder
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


def _same_volume(path_a: Path, path_b: Path | None) -> bool | None:
    """Return True when ``path_a`` and ``path_b`` reside on the same device."""
    if path_b is None:
        return None
    try:
        return os.stat(path_a).st_dev == os.stat(path_b).st_dev
    except OSError:
        return None


def scan_folder(path_text: str) -> tuple[Path, dict[str, tuple[Path, int]]]:
    """Walk one owner-selected local directory or Ollama manifest without escapes.

    Returns ``(resolved_root, {relative_posix_path: (readable_source, size)})``.
    """
    if not path_text or "\0" in path_text or len(path_text) > 2048:
        raise PreservationError("adopt_folder_invalid")
    try:
        root = Path(path_text).expanduser()
        if root.is_symlink() or not root.exists():
            raise PreservationError("adopt_folder_unavailable")
        if root.is_file():
            ollama = _scan_ollama_manifest(root)
            if ollama is not None:
                return ollama[0], ollama[1]
            if root.name.lower().endswith(WEIGHT_SUFFIXES):
                info = root.lstat()
                if stat.S_ISREG(info.st_mode) and info.st_size >= 0:
                    resolved_file = root.resolve(strict=True)
                    clean = canonical_path(resolved_file.name)
                    return resolved_file, {clean: (resolved_file, info.st_size)}
            raise PreservationError("adopt_folder_unavailable")
        if not root.is_dir():
            raise PreservationError("adopt_folder_unavailable")
        resolved = root.resolve(strict=True)
    except PreservationError:
        raise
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


def inspect_local_folder(
    path_text: str, *, library_root: Path | None = None
) -> dict[str, JsonValue]:
    """Read-only summary of a local model folder or Ollama manifest for review."""
    resolved, found = scan_folder(path_text)
    ollama_info = _ollama_root_for_manifest(resolved) if resolved.is_file() else None
    detected_repo, detected_rev, _blobs = (
        (None, None, None) if ollama_info is not None else _detect_hf_cache(resolved)
    )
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
    if ollama_info is not None:
        name = ollama_info[1]
    elif resolved.is_file():
        name = resolved.stem or resolved.name or "Local model"
    elif detected_repo:
        name = detected_repo.split("/", 1)[1]
    else:
        name = resolved.name or "Local model"
    total_bytes = sum(size for _src, size in found.values())
    same_vol = _same_volume(resolved, library_root)
    result: dict[str, JsonValue] = {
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
    if ollama_info is not None:
        result["source_runtime"] = "ollama"
    elif detected_repo is not None:
        result["source_runtime"] = "huggingface"
    if same_vol is not None:
        result["same_volume"] = same_vol
    return result


def _standard_runtime_roots(home: Path) -> list[tuple[str, Path]]:
    """Standard read-only local model roots for major inference runtimes."""
    roots: list[tuple[str, Path]] = []
    skulk_env = os.environ.get("SKULK_MODELS_DIR")
    if skulk_env:
        roots.append(("skulk", Path(skulk_env).expanduser()))
    roots.extend(
        [
            ("skulk", home / "Library" / "Application Support" / "Skulk" / "models"),
            ("skulk", home / ".local" / "share" / "skulk" / "models"),
            ("skulk", home / ".skulk" / "models"),
        ]
    )
    hf_hub_cache = os.environ.get("HF_HUB_CACHE")
    hf_home = os.environ.get("HF_HOME")
    if hf_hub_cache:
        roots.append(("huggingface", Path(hf_hub_cache).expanduser()))
    if hf_home:
        roots.append(("huggingface", Path(hf_home).expanduser() / "hub"))
    roots.append(("huggingface", home / ".cache" / "huggingface" / "hub"))
    roots.extend(
        [
            ("lmstudio", home / ".lmstudio" / "models"),
            ("lmstudio", home / ".cache" / "lm-studio" / "models"),
        ]
    )
    ollama_env = os.environ.get("OLLAMA_MODELS")
    if ollama_env:
        roots.append(("ollama", Path(ollama_env).expanduser()))
    roots.append(("ollama", home / ".ollama" / "models"))
    roots.extend(
        [
            ("llamacpp", home / "Library" / "Caches" / "llama.cpp"),
            ("llamacpp", home / ".cache" / "llama.cpp"),
            ("mlx", home / ".cache" / "mlx"),
        ]
    )
    return roots


def _has_weight_file(folder: Path) -> bool:
    """Return True if ``folder`` directly contains at least one regular weight file."""
    try:
        for entry in folder.iterdir():
            if entry.is_symlink() or not entry.is_file():
                continue
            if entry.name.lower().endswith(WEIGHT_SUFFIXES):
                return True
    except OSError:
        return False
    return False


def _discover_hf_root(root: Path, *, limit: int) -> list[Path]:
    """Find Hugging Face snapshot folders inside a ``hub/`` cache directory."""
    candidates: list[Path] = []
    try:
        entries = sorted(root.iterdir(), key=lambda item: item.name)
    except OSError:
        return candidates
    for entry in entries:
        if len(candidates) >= limit:
            break
        if entry.is_symlink() or not entry.is_dir():
            continue
        if not _HF_CACHE.fullmatch(entry.name):
            continue
        snaps = entry / "snapshots"
        if snaps.is_symlink() or not snaps.is_dir():
            continue
        try:
            snap_entries = sorted(snaps.iterdir(), key=lambda item: item.name)
        except OSError:
            continue
        for snap in snap_entries:
            if len(candidates) >= limit:
                break
            if (
                not snap.is_symlink()
                and snap.is_dir()
                and _REVISION.fullmatch(snap.name)
            ):
                candidates.append(snap)
    return candidates


def _discover_ollama_root(root: Path, *, limit: int) -> list[Path]:
    """Find Ollama manifest files under ``<root>/manifests/``."""
    manifests_dir = root / "manifests"
    if manifests_dir.is_symlink() or not manifests_dir.is_dir():
        return []
    candidates: list[Path] = []
    stack: list[tuple[Path, int]] = [(manifests_dir, 0)]
    while stack and len(candidates) < limit:
        current, depth = stack.pop()
        if depth > MAX_DISCOVER_DEPTH:
            continue
        try:
            entries = sorted(current.iterdir(), key=lambda item: item.name)
        except OSError:
            continue
        for entry in entries:
            if len(candidates) >= limit:
                break
            if entry.is_symlink() or entry.name in _IGNORE_FILES:
                continue
            if entry.is_dir():
                if not entry.name.startswith("."):
                    stack.append((entry, depth + 1))
            elif entry.is_file():
                candidates.append(entry)
    return candidates


def _discover_weight_folders(root: Path, *, limit: int) -> list[Path]:
    """Find leaf model directories containing weight files under ``root``."""
    candidates: list[Path] = []
    stack: list[tuple[Path, int]] = [(root, 0)]
    while stack and len(candidates) < limit:
        current, depth = stack.pop()
        if depth > MAX_DISCOVER_DEPTH:
            continue
        if _has_weight_file(current):
            candidates.append(current)
            continue
        try:
            entries = sorted(current.iterdir(), key=lambda item: item.name)
        except OSError:
            continue
        for entry in entries:
            if len(candidates) >= limit:
                break
            if entry.is_symlink() or not entry.is_dir():
                continue
            if entry.name.startswith(".") or entry.name in _IGNORE_DIRS:
                continue
            stack.append((entry, depth + 1))
    return candidates


def discover_local_models(
    home: Path | None = None,
    *,
    library_root: Path | None = None,
    saved_names: set[str] | None = None,
    extra_roots: Iterable[tuple[str, Path]] = (),
    include_defaults: bool = True,
) -> dict[str, JsonValue]:
    """Scan local runtime directories read-only for models ready to adopt.

    Never modifies or downloads anything, never follows escaping symlinks, and
    caps total returned entries at ``MAX_DISCOVERED_MODELS``.
    """
    base_home = Path.home() if home is None else home
    roots: list[tuple[str, Path]] = list(extra_roots)
    if include_defaults:
        roots.extend(_standard_runtime_roots(base_home))

    seen_roots: set[Path] = set()
    seen_targets: set[Path] = set()
    scanned_roots: list[JsonValue] = []
    discovered: list[dict[str, JsonValue]] = []
    truncated = False
    saved_lower = {name.strip().lower() for name in (saved_names or set())}

    for runtime, raw_root in roots:
        if len(discovered) >= MAX_DISCOVERED_MODELS:
            truncated = True
            break
        try:
            if raw_root.is_symlink() or not raw_root.exists() or not raw_root.is_dir():
                continue
            resolved_root = raw_root.resolve(strict=True)
        except OSError:
            continue
        if resolved_root in seen_roots:
            continue
        seen_roots.add(resolved_root)
        scanned_roots.append({"runtime": runtime, "path": str(resolved_root)})

        remaining = MAX_DISCOVERED_MODELS - len(discovered) + 1
        if runtime == "huggingface":
            targets = _discover_hf_root(resolved_root, limit=remaining)
        elif runtime == "ollama":
            targets = _discover_ollama_root(resolved_root, limit=remaining)
        else:
            targets = _discover_weight_folders(resolved_root, limit=remaining)

        for target in targets:
            if len(discovered) >= MAX_DISCOVERED_MODELS:
                truncated = True
                break
            try:
                resolved_target = target.resolve(strict=True)
            except OSError:
                continue
            if resolved_target in seen_targets:
                continue
            seen_targets.add(resolved_target)
            try:
                summary = inspect_local_folder(
                    str(resolved_target), library_root=library_root
                )
            except PreservationError:
                continue
            files = cast(list[dict[str, JsonValue]], summary["files"])
            if not any(bool(row.get("weight")) for row in files):
                continue
            name_text = str(summary["name"])
            repo_text = summary.get("detected_repository")
            already_saved = name_text.lower() in saved_lower or (
                isinstance(repo_text, str) and repo_text.lower() in saved_lower
            )
            discovered.append(
                {
                    "path": summary["path"],
                    "name": name_text,
                    "source_runtime": runtime,
                    "format": summary["format"],
                    "detected_repository": summary["detected_repository"],
                    "detected_revision": summary["detected_revision"],
                    "licence": summary["licence"],
                    "file_count": len(files),
                    "total_bytes": summary["total_bytes"],
                    "same_volume": summary.get("same_volume"),
                    "already_saved": already_saved,
                }
            )

    discovered.sort(
        key=lambda item: (
            bool(item["already_saved"]),
            -int(cast(int, item["total_bytes"])),
            str(item["name"]).lower(),
        )
    )
    return {
        "models": cast(list[JsonValue], discovered),
        "scanned_roots": scanned_roots,
        "truncated": truncated,
    }


def _file_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            hasher.update(chunk)
    return hasher.hexdigest()


def confirm_local_hf_origin(
    path_text: str,
    *,
    repository: str,
    revision: str | None = None,
    token: str | None = None,
) -> dict[str, JsonValue]:
    """Verify local folder files against upstream Hugging Face commit metadata.

    Downloads only commit metadata (never model weight bytes). LFS files are
    checked by full local SHA-256; non-LFS Git files up to ``MAX_GIT_BLOB_BYTES``
    are checked via ``git_blob_id``.
    """
    _resolved, scanned = scan_folder(path_text)
    clean_repo = repository_id(repository.strip())
    pinned_rev = (
        revision.strip().lower()
        if revision and _REVISION.fullmatch(revision.strip().lower())
        else None
    )
    pinned = hub.snapshot(clean_repo, pinned_rev, token=token)
    upstream = {item.path: item for item in pinned.files}
    matched: list[str] = []
    mismatched: list[str] = []
    unverified: list[str] = []
    extra_local: list[str] = []

    for rel, (src_path, local_size) in sorted(scanned.items()):
        remote = upstream.get(rel)
        if remote is None:
            extra_local.append(rel)
            continue
        if remote.size_bytes != local_size:
            mismatched.append(rel)
            continue
        if remote.sha256 is not None:
            if _file_sha256(src_path) == remote.sha256.lower():
                matched.append(rel)
            else:
                mismatched.append(rel)
        elif remote.blob_id is not None and local_size <= MAX_GIT_BLOB_BYTES:
            if git_blob_id(src_path.read_bytes()) == remote.blob_id.lower():
                matched.append(rel)
            else:
                mismatched.append(rel)
        else:
            unverified.append(rel)

    missing_upstream = sorted(path for path in upstream if path not in scanned)
    confirmed = bool(matched) and not mismatched and not unverified and not extra_local
    return {
        "confirmed": confirmed,
        "repository": pinned.repository,
        "revision": pinned.revision,
        "matched_files": len(matched),
        "mismatched_files": cast(list[JsonValue], mismatched),
        "unverified_files": cast(list[JsonValue], unverified),
        "extra_local_files": cast(list[JsonValue], extra_local),
        "missing_upstream_files": cast(list[JsonValue], missing_upstream),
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
