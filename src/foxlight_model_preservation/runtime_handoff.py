"""Explicit zero-copy runtime handoff for verified Sovereign archives.

Detects locally installed inference platforms (Skulk first, then Ollama,
llama.cpp, LM Studio, and MLX) and explicitly materializes a verified,
isolated copy-on-write handoff folder with runtime helper files (such as a
Skulk handoff descriptor or an Ollama Modelfile). Never starts inference,
never installs software, and never overwrites an existing destination.
"""

from __future__ import annotations

import json
import os
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Literal, cast
from xml.parsers.expat import ExpatError

from pydantic import JsonValue

from .archives import ArchiveManifest, verify_archive_contents
from .models import ManifestMember, PreservationError, TrustProfile, canonical_path
from .operations import OperationControl
from .pmf_models import PMFMember
from .storage import (
    atomic_bytes,
    directory,
    file_identity,
    materialize_object,
    object_path,
)

RuntimeTarget = Literal["skulk", "ollama", "llamacpp", "lmstudio", "mlx", "folder"]

SUPPORTED_RUNTIMES: tuple[RuntimeTarget, ...] = (
    "skulk",
    "ollama",
    "llamacpp",
    "lmstudio",
    "mlx",
    "folder",
)


def _slug(name: str) -> str:
    cleaned = re.sub(r"[^a-z0-9._-]+", "-", name.strip().lower()).strip("-._")[:64]
    return cleaned or "sovereign-model"


def is_skulk_bundle(bundle: Path) -> bool:
    """Require the desktop identifier and executable, even for an empty bundle."""
    executable = bundle / "Contents/MacOS/SkulkDesktop"
    if not executable.is_file() or not os.access(executable, os.X_OK):
        return False
    try:
        with (bundle / "Contents/Info.plist").open("rb") as stream:
            raw = stream.read(256 * 1024 + 1)
        if len(raw) > 256 * 1024:
            return False
        info = cast(JsonValue, plistlib.loads(raw))
        return (
            isinstance(info, dict)
            and info.get("CFBundleIdentifier") == "ai.foxlight.skulk.desktop"
            and info.get("CFBundleExecutable") == "SkulkDesktop"
        )
    except (
        OSError,
        ValueError,
        OverflowError,
        ExpatError,
        plistlib.InvalidFileException,
    ):
        return False


def _skulk_installed(home: Path) -> bool:
    if shutil.which("skulk"):
        return True
    if sys.platform == "darwin":
        return any(
            is_skulk_bundle(parent / "Skulk.app")
            for parent in (Path("/Applications"), home / "Applications")
        )
    if sys.platform == "win32":
        local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData/Local")
        return (local / "Programs/Skulk/Skulk.exe").is_file()
    return bool(shutil.which("skulk-desktop-linux"))


def _skulk_desktop_running() -> bool:
    """A local Launch Services observation, never proof of placement access."""
    if sys.platform != "darwin":
        return False
    try:
        result = subprocess.run(
            ["/usr/bin/lsappinfo", "find", "bundleID=ai.foxlight.skulk.desktop"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=1,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return result.stdout.strip().startswith(b"ASN:")


def _detect_one_runtime(runtime: RuntimeTarget, home: Path) -> dict[str, JsonValue]:
    if runtime == "skulk":
        env_dir = os.environ.get("SKULK_MODELS_DIR")
        candidates = [
            *([] if not env_dir else [Path(env_dir).expanduser()]),
            home / "Library" / "Application Support" / "Skulk" / "models",
            home / ".local" / "share" / "skulk" / "models",
            home / ".skulk" / "models",
        ]
        app_present = _skulk_installed(home)
        models_dir = next((p for p in candidates if p.is_dir()), None)
        return {
            "id": "skulk",
            "label": "Skulk",
            "detected": app_present,
            "running": app_present and _skulk_desktop_running(),
            "default_dir": str(models_dir) if models_dir else None,
            "summary": ("Prepare a folder for Skulk. This won’t start the model."),
        }
    if runtime == "ollama":
        env_dir = os.environ.get("OLLAMA_MODELS")
        models_dir = (
            Path(env_dir).expanduser()
            if env_dir and Path(env_dir).expanduser().is_dir()
            else (
                home / ".ollama" / "models"
                if (home / ".ollama" / "models").is_dir()
                else None
            )
        )
        detected = (
            bool(shutil.which("ollama"))
            or Path("/Applications/Ollama.app").is_dir()
            or models_dir is not None
        )
        return {
            "id": "ollama",
            "label": "Ollama",
            "detected": detected,
            "default_dir": str(models_dir) if models_dir else None,
            "summary": (
                "Prepares verified GGUF weights plus a ready Modelfile and the exact "
                "ollama create command."
            ),
        }
    if runtime == "llamacpp":
        candidates = [
            home / "Library" / "Caches" / "llama.cpp",
            home / ".cache" / "llama.cpp",
        ]
        models_dir = next((p for p in candidates if p.is_dir()), None)
        detected = (
            bool(shutil.which("llama-server"))
            or bool(shutil.which("llama-cli"))
            or models_dir is not None
        )
        return {
            "id": "llamacpp",
            "label": "llama.cpp",
            "detected": detected,
            "default_dir": str(models_dir) if models_dir else None,
            "summary": (
                "Prepares verified GGUF weights and the exact llama-server command."
            ),
        }
    if runtime == "lmstudio":
        candidates = [
            home / ".lmstudio" / "models",
            home / ".cache" / "lm-studio" / "models",
        ]
        models_dir = next((p for p in candidates if p.is_dir()), None)
        detected = (
            Path("/Applications/LM Studio.app").is_dir() or models_dir is not None
        )
        return {
            "id": "lmstudio",
            "label": "LM Studio",
            "detected": detected,
            "default_dir": str(models_dir) if models_dir else None,
            "summary": (
                "Prepares a clean model folder ready to load in LM Studio without "
                "duplicating disk blocks."
            ),
        }
    if runtime == "mlx":
        mlx_dir = home / ".cache" / "mlx"
        detected = bool(shutil.which("mlx_lm.generate")) or mlx_dir.is_dir()
        return {
            "id": "mlx",
            "label": "MLX",
            "detected": detected,
            "default_dir": str(mlx_dir) if mlx_dir.is_dir() else None,
            "summary": (
                "Prepares verified safetensors and config files ready for mlx_lm."
            ),
        }
    return {
        "id": "folder",
        "label": "Any inference platform (plain folder)",
        "detected": True,
        "default_dir": None,
        "summary": (
            "Materializes clean verified model files into a new folder for any tool."
        ),
    }


def detect_local_runtimes(home: Path | None = None) -> list[dict[str, JsonValue]]:
    """Detect installed inference platforms on this machine (Skulk listed first)."""
    base_home = Path.home() if home is None else home
    return [_detect_one_runtime(runtime, base_home) for runtime in SUPPORTED_RUNTIMES]


def _pick_primary_gguf(files: list[str]) -> str | None:
    ggufs = [path for path in files if path.lower().endswith(".gguf")]
    if not ggufs:
        return None
    # Prefer non-mmproj model weights first.
    non_mmproj = [path for path in ggufs if "mmproj" not in path.lower()]
    return non_mmproj[0] if non_mmproj else ggufs[0]


def _layout_paths(manifest: ArchiveManifest) -> list[tuple[str, str, str, int]]:
    """Return ``(relative_output_path, member_id, sha256, size)`` for every file."""
    single_member = len(manifest.members) == 1
    rows: list[tuple[str, str, str, int]] = []
    seen: set[str] = set()
    for member in manifest.members:
        for item in member.files:
            rel = (
                canonical_path(item.path)
                if single_member
                else canonical_path(f"{member.member_id}/{item.path}")
            )
            if rel in seen:
                rel = canonical_path(f"{member.member_id}/{item.path}")
            seen.add(rel)
            rows.append((rel, member.member_id, item.sha256, item.size))
    return rows


def _member_origin(member: ManifestMember | PMFMember) -> tuple[str | None, str | None]:
    if isinstance(member, PMFMember):
        if member.origin is None:
            return None, None
        return member.origin.repository, member.origin.revision
    return member.origin_repository, member.origin_revision


def export_for_runtime(
    store: Path,
    manifest_id: str,
    trust: TrustProfile,
    destination: Path,
    *,
    runtime: RuntimeTarget,
    model_name: str | None = None,
    control: OperationControl | None = None,
) -> dict[str, JsonValue]:
    """Verify an archive and materialize an isolated CoW handoff for ``runtime``.

    Uses APFS ``fclonefileat`` / Linux ``FICLONE`` copy-on-write cloning on the
    same volume (distinct isolated inodes, zero extra disk blocks) with full
    SHA-256 readback verification of every materialized file. Refuses any
    existing destination path and never starts inference.
    """
    if runtime not in SUPPORTED_RUNTIMES:
        raise PreservationError("invalid_control")
    if destination.exists() or destination.is_symlink():
        raise PreservationError("handoff_destination_exists")

    with (control or OperationControl()).operation("restore") as active:
        manifest = verify_archive_contents(store, manifest_id, trust, active)
        layout = _layout_paths(manifest)
        if not layout:
            raise PreservationError("archive_empty")

        destination.parent.mkdir(parents=True, exist_ok=True)
        staging = destination.parent / f".sovereign-handoff-{uuid.uuid4().hex}"
        cloned_files = 0
        copied_files = 0
        materialized_paths: list[str] = []

        try:
            with (
                directory(store) as source_fd,
                directory(staging, create=True) as target_fd,
            ):
                active.phase("copying")
                for rel, _member_id, sha256, size in layout:
                    used_clone = materialize_object(
                        source_fd,
                        object_path(sha256),
                        target_fd,
                        rel,
                        size,
                        control=active,
                    )
                    if used_clone:
                        cloned_files += 1
                    else:
                        copied_files += 1
                    materialized_paths.append(rel)

                active.phase("checking")
                for rel, _member_id, sha256, size in layout:
                    observed = file_identity(target_fd, rel, size, control=active)
                    if (observed.size, observed.sha256) != (size, sha256):
                        raise PreservationError(
                            "materialized handoff file failed integrity verification"
                        )

                display_name = (
                    model_name or manifest.name or "Sovereign model"
                ).strip()
                slug = _slug(display_name)
                primary_gguf = _pick_primary_gguf(materialized_paths)
                captured_by_lower = {rel.lower(): rel for rel, _m, _s, _sz in layout}
                captured_top_dirs = {
                    rel.split("/", 1)[0].lower()
                    for rel, _m, _s, _sz in layout
                    if "/" in rel
                }
                helper_files: list[str] = []
                command: str | None = None
                instructions: str

                # Write a clean provenance/handoff descriptor for Skulk and
                # auditing without ever overwriting a captured archive file.
                member_rows: list[dict[str, JsonValue]] = []
                for member in manifest.members:
                    orig_repo, orig_rev = _member_origin(member)
                    member_rows.append(
                        {
                            "member_id": member.member_id,
                            "origin_repository": orig_repo,
                            "origin_revision": orig_rev,
                            "format": member.format,
                        }
                    )
                descriptor: dict[str, JsonValue] = {
                    "schema_version": "foxlight.sovereign.runtime-handoff.v1",
                    "runtime": runtime,
                    "manifest_id": manifest_id,
                    "name": display_name,
                    "members": cast(list[JsonValue], member_rows),
                    "files": [
                        {"path": rel, "sha256": sha256, "size_bytes": size}
                        for rel, _m, sha256, size in layout
                    ],
                }
                if (
                    ".sovereign-handoff.json" not in captured_by_lower
                    and ".sovereign-handoff.json" not in captured_top_dirs
                ):
                    atomic_bytes(
                        target_fd,
                        ".sovereign-handoff.json",
                        (
                            json.dumps(descriptor, indent=2, sort_keys=True) + "\n"
                        ).encode("utf-8"),
                    )
                    helper_files.append(".sovereign-handoff.json")

                quoted_dest = shlex.quote(str(destination))
                if runtime == "skulk":
                    instructions = (
                        "Your verified folder is ready. Skulk still needs a compatible "
                        "model configuration to run this copy."
                    )
                elif runtime == "ollama":
                    existing_modelfile = captured_by_lower.get("modelfile")
                    if existing_modelfile is not None:
                        modelfile_path = shlex.quote(
                            str(destination / existing_modelfile)
                        )
                        command = f"ollama create {slug} -f {modelfile_path}"
                        instructions = (
                            "Run the command below to register these verified weights "
                            "in Ollama using the archive's captured Modelfile."
                        )
                    elif primary_gguf is not None:
                        modelfile_name = (
                            "Modelfile"
                            if "modelfile" not in captured_top_dirs
                            else "Modelfile.sovereign"
                        )
                        if (
                            modelfile_name.lower() not in captured_by_lower
                            and modelfile_name.lower() not in captured_top_dirs
                        ):
                            modelfile_body = (
                                "# Generated by Sovereign from manifest "
                                f"{manifest_id}\n"
                                f"FROM ./{primary_gguf}\n"
                            )
                            atomic_bytes(
                                target_fd,
                                modelfile_name,
                                modelfile_body.encode("utf-8"),
                            )
                            helper_files.append(modelfile_name)
                        modelfile_path = shlex.quote(str(destination / modelfile_name))
                        command = f"ollama create {slug} -f {modelfile_path}"
                        instructions = (
                            "Run the command below to register these verified GGUF "
                            "weights in Ollama."
                        )
                    else:
                        instructions = (
                            "This archive does not contain a .gguf file for Ollama. "
                            "Verified model files were still exported to this folder."
                        )
                elif runtime == "llamacpp":
                    if primary_gguf is not None:
                        gguf_path = shlex.quote(str(destination / primary_gguf))
                        command = f"llama-server -m {gguf_path}"
                        instructions = (
                            "Run llama-server or llama-cli with the verified GGUF "
                            "file path below."
                        )
                    else:
                        instructions = (
                            "This archive does not contain a .gguf file for llama.cpp. "
                            "Verified model files were still exported to this folder."
                        )
                elif runtime == "lmstudio":
                    instructions = (
                        "Open or load this verified model folder in LM Studio "
                        f"({destination})."
                    )
                elif runtime == "mlx":
                    command = f"mlx_lm.generate --model {quoted_dest}"
                    instructions = (
                        "Run mlx_lm directly against this verified model directory."
                    )
                else:
                    instructions = (
                        f"Verified model files are ready in {destination} for any "
                        "compatible inference platform."
                    )

            active.phase("publishing")
            if destination.exists() or destination.is_symlink():
                raise PreservationError("handoff_destination_exists")
            staging.rename(destination)
            active.mark_committed()
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise

    return {
        "runtime": runtime,
        "manifest_id": manifest_id,
        "name": display_name,
        "destination": str(destination),
        "file_count": len(layout),
        "total_bytes": sum(size for _r, _m, _s, size in layout),
        "cloned_files": cloned_files,
        "copied_files": copied_files,
        "zero_copy": cloned_files > 0 and copied_files == 0,
        "primary_file": primary_gguf,
        "helper_files": cast(list[JsonValue], helper_files),
        "command": command,
        "instructions": instructions,
    }
