"""Portable offline USB / external drive kit exporter and standalone verifier.

Writes one or more verified Sovereign Library copies onto a fresh directory
(such as a USB stick or external SSD) alongside standard SHA256SUMS, a
machine-readable PORTABLE_MANIFEST.json, plain-English README.txt instructions
(Skulk first, then Ollama, llama.cpp, LM Studio, and MLX), and a zero-dependency
``verify_offline.py`` script that verifies every byte offline without requiring
Sovereign to be installed.
"""

from __future__ import annotations

import hashlib
import json
import re
import shlex
import shutil
import stat
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from pydantic import JsonValue

from .archives import verify_archive_contents
from .models import PreservationError, TrustProfile, canonical_path
from .operations import OperationControl
from .storage import (
    atomic_bytes,
    directory,
    file_identity,
    materialize_object,
    object_path,
)

PORTABLE_SCHEMA = "foxlight.sovereign.portable-drive.v1"

_OFFLINE_VERIFIER_SCRIPT = '''#!/usr/bin/env python3
"""Standalone zero-dependency SHA-256 verifier for a Sovereign Portable Drive."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path


def main() -> int:
    root = Path(__file__).resolve().parent
    manifest_file = root / "PORTABLE_MANIFEST.json"
    if manifest_file.is_symlink() or not manifest_file.is_file():
        print("ERROR: PORTABLE_MANIFEST.json not found.", file=sys.stderr)
        return 1
    try:
        data = json.loads(manifest_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print(f"ERROR: invalid PORTABLE_MANIFEST.json: {exc}", file=sys.stderr)
        return 1
    if not isinstance(data, dict) or not isinstance(data.get("models"), list):
        print("ERROR: malformed PORTABLE_MANIFEST.json.", file=sys.stderr)
        return 1
    total = 0
    failed = 0
    for model in data["models"]:
        if not isinstance(model, dict) or not isinstance(model.get("files"), list):
            print(
                "ERROR: malformed model entry in PORTABLE_MANIFEST.json.",
                file=sys.stderr,
            )
            return 1
        for entry in model["files"]:
            if not isinstance(entry, dict):
                print(
                    "ERROR: malformed file entry in PORTABLE_MANIFEST.json.",
                    file=sys.stderr,
                )
                return 1
            rel = entry.get("drive_path")
            expected_sha = entry.get("sha256")
            expected_size = entry.get("size_bytes")
            total += 1
            if (
                not isinstance(rel, str)
                or not isinstance(expected_sha, str)
                or not isinstance(expected_size, int)
                or isinstance(expected_size, bool)
                or expected_size < 0
                or not rel
                or rel.startswith("/")
                or "\\\\" in rel
                or ".." in Path(rel).parts
            ):
                print(f"INVALID PATH OR METADATA: {rel!r}", file=sys.stderr)
                failed += 1
                continue
            target = root / rel
            if target.is_symlink() or not target.is_file():
                print(f"MISSING: {rel}", file=sys.stderr)
                failed += 1
                continue
            try:
                resolved = target.resolve(strict=True)
            except OSError:
                print(f"MISSING: {rel}", file=sys.stderr)
                failed += 1
                continue
            if not resolved.is_relative_to(root):
                print(f"ESCAPES DRIVE ROOT: {rel}", file=sys.stderr)
                failed += 1
                continue
            hasher = hashlib.sha256()
            size = 0
            with target.open("rb") as stream:
                while chunk := stream.read(1024 * 1024):
                    hasher.update(chunk)
                    size += len(chunk)
            if size != expected_size or hasher.hexdigest() != expected_sha:
                print(f"MISMATCH: {rel}", file=sys.stderr)
                failed += 1
            else:
                print(f"OK: {rel}")
    if total == 0:
        print("ERROR: PORTABLE_MANIFEST.json lists zero files.", file=sys.stderr)
        return 1
    if failed:
        print(
            f"Verification FAILED: {failed} of {total} files failed.",
            file=sys.stderr,
        )
        return 1
    print(f"Verification PASSED: all {total} files matched SHA-256.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


@dataclass(frozen=True, slots=True)
class PortableCopyInput:
    """One verified local Sovereign archive to include on a portable drive."""

    store: Path
    manifest_id: str
    trust: TrustProfile
    name: str | None = None


def _slug(name: str) -> str:
    cleaned = re.sub(r"[^a-z0-9._-]+", "-", name.strip().lower()).strip("-._")[:60]
    return cleaned or "model"


def _build_readme(label: str, models: list[dict[str, JsonValue]]) -> str:
    lines = [
        f"{label}",
        "=" * len(label),
        "",
        "This portable folder contains verified open AI model weights exported by",
        "Sovereign by Foxlight (https://sovereign.foxlight.ai). Every file was",
        "checked by SHA-256 before writing and can be verified completely offline.",
        "",
        "Included models:",
    ]
    for model in models:
        lines.append(
            f"  - {model['name']} ({model['file_count']} files, "
            f"{model['total_bytes']} bytes)"
        )
        lines.append(f"    Folder:   {model['folder']}")
        lines.append(f"    Manifest: {model['manifest_id']}")
    lines.extend(
        [
            "",
            "1. Verify every file offline before use",
            "   Option A (Python 3):  python3 verify_offline.py",
            "   Option B (macOS/Linux): sha256sum -c SHA256SUMS",
            "                           (or: shasum -a 256 -c SHA256SUMS)",
            "",
            "2. Use with any compatible inference platform",
            "   - Skulk: import a model folder under models/ directly in Skulk.",
            "   - Ollama: for GGUF models, write a Modelfile with",
            "     `FROM ./models/<folder>/<file>.gguf` and run `ollama create`.",
            "   - llama.cpp, LM Studio, or MLX: point directly at the folder",
            "     under models/.",
            "",
            "3. Privacy & honesty note",
            "   Files on this drive are unencrypted so they can be verified and used",
            "   offline with standard tools. Use OS disk encryption (FileVault, LUKS,",
            "   BitLocker) if you need physical drive confidentiality.",
            "",
        ]
    )
    return "\n".join(lines)


def export_portable_drive(
    copies: Sequence[PortableCopyInput],
    destination: Path,
    *,
    label: str = "Sovereign Portable Offline Library",
    control: OperationControl | None = None,
) -> dict[str, JsonValue]:
    """Verify and export one or more saved copies into a self-contained offline folder.

    Refuses existing destination paths, verifies every archive and materialized
    file by SHA-256 readback, writes ``PORTABLE_MANIFEST.json``, ``SHA256SUMS``,
    ``README.txt``, and ``verify_offline.py``, and verifies the complete output
    before renaming it into place.
    """
    if not copies:
        raise PreservationError("invalid_control")
    if destination.exists() or destination.is_symlink():
        raise PreservationError("portable_destination_exists")

    clean_label = label.strip()[:120] or "Sovereign Portable Offline Library"
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = destination.parent / f".sovereign-portable-{uuid.uuid4().hex}"

    with (control or OperationControl()).operation("kit_export") as active:
        exported_models: list[dict[str, JsonValue]] = []
        sha_lines: list[str] = []
        total_files = 0
        total_bytes = 0
        used_folders: set[str] = set()

        try:
            with directory(staging, create=True) as target_fd:
                for index, item in enumerate(copies):
                    manifest = verify_archive_contents(
                        item.store, item.manifest_id, item.trust, active
                    )
                    display = (
                        item.name or manifest.name or f"model-{index + 1}"
                    ).strip()
                    folder_name = f"{_slug(display)}-{item.manifest_id[:10]}"
                    if folder_name in used_folders:
                        folder_name = f"{folder_name}-{index + 1}"
                    used_folders.add(folder_name)

                    model_files: list[dict[str, JsonValue]] = []
                    model_bytes = 0
                    single_member = len(manifest.members) == 1

                    active.phase("copying")
                    with directory(item.store) as source_fd:
                        for member in manifest.members:
                            for f_item in member.files:
                                rel_inside = (
                                    canonical_path(f_item.path)
                                    if single_member
                                    else canonical_path(
                                        f"{member.member_id}/{f_item.path}"
                                    )
                                )
                                drive_rel = canonical_path(
                                    f"models/{folder_name}/{rel_inside}"
                                )
                                materialize_object(
                                    source_fd,
                                    object_path(f_item.sha256),
                                    target_fd,
                                    drive_rel,
                                    f_item.size,
                                    control=active,
                                )
                                observed = file_identity(
                                    target_fd, drive_rel, f_item.size, control=active
                                )
                                if (observed.size, observed.sha256) != (
                                    f_item.size,
                                    f_item.sha256,
                                ):
                                    raise PreservationError(
                                        "portable_verification_failed"
                                    )
                                model_files.append(
                                    {
                                        "path": rel_inside,
                                        "drive_path": drive_rel,
                                        "size_bytes": f_item.size,
                                        "sha256": f_item.sha256,
                                    }
                                )
                                sha_lines.append(f"{f_item.sha256}  {drive_rel}")
                                model_bytes += f_item.size
                                total_files += 1
                                total_bytes += f_item.size

                    exported_models.append(
                        {
                            "manifest_id": item.manifest_id,
                            "name": display,
                            "folder": f"models/{folder_name}",
                            "file_count": len(model_files),
                            "total_bytes": model_bytes,
                            "files": cast(list[JsonValue], model_files),
                        }
                    )

                manifest_doc: dict[str, JsonValue] = {
                    "schema_version": PORTABLE_SCHEMA,
                    "label": clean_label,
                    "model_count": len(exported_models),
                    "total_files": total_files,
                    "total_bytes": total_bytes,
                    "models": cast(list[JsonValue], exported_models),
                }
                atomic_bytes(
                    target_fd,
                    "PORTABLE_MANIFEST.json",
                    (
                        json.dumps(manifest_doc, indent=2, sort_keys=True) + "\n"
                    ).encode(),
                )
                atomic_bytes(
                    target_fd,
                    "SHA256SUMS",
                    ("\n".join(sorted(sha_lines)) + "\n").encode(),
                )
                atomic_bytes(
                    target_fd,
                    "README.txt",
                    _build_readme(clean_label, exported_models).encode(),
                )
                atomic_bytes(
                    target_fd,
                    "verify_offline.py",
                    _OFFLINE_VERIFIER_SCRIPT.encode(),
                )

            active.phase("checking")
            verified = verify_portable_drive(staging)
            if not verified["valid"]:
                raise PreservationError("portable_verification_failed")
            if destination.exists() or destination.is_symlink():
                raise PreservationError("portable_destination_exists")
            staging.rename(destination)
            active.mark_committed()
        except BaseException:
            shutil.rmtree(staging, ignore_errors=True)
            raise

    return {
        "destination": str(destination),
        "label": clean_label,
        "model_count": len(exported_models),
        "total_files": total_files,
        "total_bytes": total_bytes,
        "manifest_path": str(destination / "PORTABLE_MANIFEST.json"),
        "verifier_script": str(destination / "verify_offline.py"),
        "verifier_command": (
            f"python3 {shlex.quote(str(destination / 'verify_offline.py'))}"
        ),
    }


def verify_portable_drive(drive_dir: Path) -> dict[str, JsonValue]:
    """Verify every file listed in ``PORTABLE_MANIFEST.json`` by SHA-256 offline."""
    if drive_dir.is_symlink() or not drive_dir.is_dir():
        raise PreservationError("portable_drive_unavailable")
    manifest_file = drive_dir / "PORTABLE_MANIFEST.json"
    if manifest_file.is_symlink() or not manifest_file.is_file():
        raise PreservationError("portable_manifest_missing")
    try:
        raw = json.loads(manifest_file.read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PreservationError("portable_manifest_invalid") from exc
    if not isinstance(raw, dict):
        raise PreservationError("portable_manifest_invalid")
    doc = cast(dict[str, object], raw)
    if doc.get("schema_version") != PORTABLE_SCHEMA:
        raise PreservationError("portable_manifest_invalid")
    models_raw = doc.get("models")
    if not isinstance(models_raw, list) or not models_raw:
        raise PreservationError("portable_manifest_invalid")

    checked_files = 0
    checked_bytes = 0
    resolved_root = drive_dir.resolve(strict=True)

    for model_raw in cast(list[object], models_raw):
        if not isinstance(model_raw, dict):
            raise PreservationError("portable_manifest_invalid")
        files_raw = cast(dict[str, object], model_raw).get("files")
        if not isinstance(files_raw, list) or not files_raw:
            raise PreservationError("portable_manifest_invalid")
        for file_raw in cast(list[object], files_raw):
            if not isinstance(file_raw, dict):
                raise PreservationError("portable_manifest_invalid")
            entry = cast(dict[str, object], file_raw)
            rel_raw = entry.get("drive_path")
            sha_raw = entry.get("sha256")
            size_raw = entry.get("size_bytes")
            if (
                not isinstance(rel_raw, str)
                or not isinstance(sha_raw, str)
                or not isinstance(size_raw, int)
                or isinstance(size_raw, bool)
                or size_raw < 0
            ):
                raise PreservationError("portable_manifest_invalid")
            clean_rel = canonical_path(rel_raw)
            target = drive_dir / clean_rel
            try:
                st = target.lstat()
            except OSError as error:
                raise PreservationError("portable_verification_failed") from error
            if not stat.S_ISREG(st.st_mode) or st.st_size != size_raw:
                raise PreservationError("portable_verification_failed")
            resolved_target = target.resolve(strict=True)
            if not resolved_target.is_relative_to(resolved_root):
                raise PreservationError("portable_verification_failed")
            hasher = hashlib.sha256()
            actual_size = 0
            with target.open("rb") as stream:
                while chunk := stream.read(1024 * 1024):
                    hasher.update(chunk)
                    actual_size += len(chunk)
            if actual_size != size_raw or hasher.hexdigest() != sha_raw:
                raise PreservationError("portable_verification_failed")
            checked_files += 1
            checked_bytes += actual_size

    return {
        "valid": True,
        "model_count": len(cast(list[object], models_raw)),
        "checked_files": checked_files,
        "checked_bytes": checked_bytes,
    }
