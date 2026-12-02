"""Opt-in "Also mirror to Hugging Face" bridge (strictly AND, never ONLY).

Publishes a verified Sovereign archive as an explicitly labelled preserved
mirror to an owner's own Hugging Face repository using an owner-supplied scoped
write token, with zero ``huggingface_hub`` runtime dependency. Always embeds
``SOVEREIGN_PROVENANCE.md`` and ``sovereign-manifest.json`` pointing back to
independent verification and decentralized preservation on Sovereign and Pirate
Face. Never impersonates upstream authorship and never runs without review.
"""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, cast

from pydantic import JsonValue

from .archives import ArchiveManifest, verify_archive_contents
from .hub import repository_id
from .licences import DEFAULT_LICENSES, normalize_license
from .models import ManifestMember, PreservationError, TrustProfile, canonical_path
from .operations import OperationControl
from .pmf_models import PMFMember
from .storage import directory, object_path, open_file

HF_API_BASE = "https://huggingface.co"
LFS_THRESHOLD_BYTES = 5 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class HTTPResult:
    """Minimal HTTP response envelope for pluggable offline-testable transport."""

    status: int
    body: bytes


BodyPayload = bytes | BinaryIO | None
TransportFunc = Callable[[str, str, dict[str, str], BodyPayload, float], HTTPResult]


def _default_transport(
    method: str,
    url: str,
    headers: dict[str, str],
    body: BodyPayload,
    timeout: float,
) -> HTTPResult:
    if not url.startswith("https://"):
        raise PreservationError("hf_mirror_unavailable")
    req = urllib.request.Request(  # noqa: S310 - HTTPS scheme verified above
        url, data=body, headers=headers, method=method
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            return HTTPResult(status=int(resp.status), body=resp.read(1024 * 1024))
    except urllib.error.HTTPError as error:
        return HTTPResult(status=int(error.code), body=error.read(64 * 1024))
    except OSError as error:
        raise PreservationError("hf_mirror_unavailable") from error


def _member_origin(member: ManifestMember | PMFMember) -> tuple[str | None, str | None]:
    if isinstance(member, PMFMember):
        if member.origin is None:
            return None, None
        return member.origin.repository, member.origin.revision
    return member.origin_repository, member.origin_revision


def _extract_licence(manifest: ArchiveManifest) -> str | None:
    for member in manifest.members:
        lic = member.intake.license_id
        if lic and lic.lower() != "unspecified":
            return normalize_license(lic)
        if isinstance(member, ManifestMember) and isinstance(
            member.retained_card, dict
        ):
            card_lic = member.retained_card.get("license")
            if isinstance(card_lic, str) and card_lic:
                return normalize_license(card_lic)
    return None


def _layout(manifest: ArchiveManifest) -> list[tuple[str, str, int]]:
    single = len(manifest.members) == 1
    files: list[tuple[str, str, int]] = []
    seen: set[str] = set()
    for member in manifest.members:
        for item in member.files:
            rel = (
                canonical_path(item.path)
                if single
                else canonical_path(f"{member.member_id}/{item.path}")
            )
            if rel in seen:
                rel = canonical_path(f"{member.member_id}/{item.path}")
            seen.add(rel)
            files.append((rel, item.sha256, item.size))
    return files


def build_provenance_markdown(
    manifest: ArchiveManifest,
    manifest_id: str,
    *,
    target_repository: str,
    licence: str | None,
    files: list[tuple[str, str, int]],
) -> str:
    """Build an honest Preserved Mirror provenance card pointing back to Sovereign."""
    origins: list[str] = []
    for member in manifest.members:
        orig_repo, orig_rev = _member_origin(member)
        if orig_repo and orig_rev:
            origins.append(f"- `{orig_repo}` at `{orig_rev}`")
        elif orig_repo:
            origins.append(f"- `{orig_repo}`")
    origins_block = "\n".join(origins) if origins else "- Local owner capture"
    file_rows = "\n".join(
        f"| `{path}` | {size} | `{sha256}` |" for path, sha256, size in files[:100]
    )
    extra_note = (
        f"\n_(Showing first 100 of {len(files)} verified files; see "
        "`sovereign-manifest.json` for the complete list.)_\n"
        if len(files) > 100
        else ""
    )
    return (
        f"# Preserved Mirror: {manifest.name}\n\n"
        "> **Notice:** This repository (`"
        f"{target_repository}`) is an **independent preserved mirror**, not an "
        "official release from the original model author. Signing or mirroring a "
        "capture does not establish upstream authorship or runtime qualification.\n\n"
        "## Independent Verification & Decentralized Preservation\n\n"
        f"- **Sovereign manifest ID:** `{manifest_id}`\n"
        f"- **Detected licence:** `{licence or 'unspecified'}`\n"
        "- **Original recorded source(s):**\n"
        f"{origins_block}\n\n"
        "This copy was verified byte-for-byte with **Sovereign by Foxlight** "
        "(https://sovereign.foxlight.ai). If this Hugging Face mirror is ever "
        "removed or unavailable, paste the exact manifest ID above into Sovereign "
        "to verify or recover the identical bytes from community mirrors or "
        "Pirate Face.\n\n"
        "## Verified Files\n\n"
        "| Path | Bytes | SHA-256 |\n"
        "| --- | ---: | --- |\n"
        f"{file_rows}\n"
        f"{extra_note}"
    )


def build_sovereign_manifest_json(
    manifest: ArchiveManifest,
    manifest_id: str,
    *,
    target_repository: str,
    licence: str | None,
    files: list[tuple[str, str, int]],
) -> bytes:
    """Build machine-readable provenance JSON embedded alongside mirrored files."""
    origin_rows: list[dict[str, JsonValue]] = []
    for member in manifest.members:
        orig_repo, orig_rev = _member_origin(member)
        origin_rows.append(
            {
                "member_id": member.member_id,
                "repository": orig_repo,
                "revision": orig_rev,
                "format": member.format,
            }
        )
    payload: dict[str, JsonValue] = {
        "schema_version": "foxlight.sovereign.hf-mirror.v1",
        "preserved_mirror": True,
        "manifest_id": manifest_id,
        "name": manifest.name,
        "target_repository": target_repository,
        "licence": licence,
        "origins": cast(list[JsonValue], origin_rows),
        "files": [
            {"path": path, "sha256": sha256, "size_bytes": size}
            for path, sha256, size in files
        ],
    }
    return (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")


def review_hf_mirror(
    store: Path,
    manifest_id: str,
    trust: TrustProfile,
    *,
    target_repository: str,
    private: bool = False,
    control: OperationControl | None = None,
) -> dict[str, JsonValue]:
    """Review an opt-in Hugging Face mirror publication offline."""
    clean_repo = repository_id(target_repository.strip())
    with (control or OperationControl()).operation("verify") as active:
        manifest = verify_archive_contents(store, manifest_id, trust, active)
    files = _layout(manifest)
    licence = _extract_licence(manifest)
    is_open = licence is not None and licence in DEFAULT_LICENSES
    warnings: list[str] = [
        (
            "You are publishing this mirror under your own Hugging Face account "
            "and are responsible for complying with the model's licence and "
            "Hugging Face's terms."
        ),
        (
            "Hugging Face mirroring is an additional copy alongside local and "
            "decentralized sharing. Keep Help keep models available on so the "
            "model stays reachable even if Hugging Face removes this repo."
        ),
    ]
    if licence is None:
        warnings.append(
            "No licence identifier was detected in this archive. Confirm that "
            "redistribution is allowed before publishing publicly."
        )
    elif not is_open:
        warnings.append(
            f"Detected licence ({licence}) is not in Sovereign's default open "
            "redistribution list. Check its exact redistribution terms first."
        )
    provenance_md = build_provenance_markdown(
        manifest,
        manifest_id,
        target_repository=clean_repo,
        licence=licence,
        files=files,
    )
    return {
        "manifest_id": manifest_id,
        "name": manifest.name,
        "target_repository": clean_repo,
        "private": bool(private),
        "licence": licence,
        "licence_open_default": is_open,
        "file_count": len(files),
        "total_bytes": sum(size for _p, _s, size in files),
        "warnings": cast(list[JsonValue], warnings),
        "provenance_preview": provenance_md,
        "files": [
            {"path": path, "sha256": sha256, "size_bytes": size}
            for path, sha256, size in files
        ],
    }


def validate_write_token(token: str) -> str:
    """Validate that an explicit Hugging Face write token is well-formed."""
    cleaned = token.strip()
    if not cleaned.startswith("hf_") or len(cleaned) < 20 or len(cleaned) > 256:
        raise PreservationError("hub_token_invalid")
    if any(ord(ch) <= 32 or ord(ch) >= 127 for ch in cleaned):
        raise PreservationError("hub_token_invalid")
    return cleaned


_validate_write_token = validate_write_token


def _upload_lfs_object(
    *,
    api_base: str,
    repository: str,
    sha256: str,
    size: int,
    stream: BinaryIO,
    auth_headers: dict[str, str],
    transport: TransportFunc,
    timeout: float,
) -> None:
    batch_body = json.dumps(
        {
            "operation": "upload",
            "transfers": ["basic"],
            "objects": [{"oid": sha256, "size": size}],
        }
    ).encode("utf-8")
    batch_res = transport(
        "POST",
        f"{api_base}/{repository}.git/info/lfs/objects/batch",
        {
            **auth_headers,
            "Accept": "application/vnd.git-lfs+json",
            "Content-Type": "application/vnd.git-lfs+json",
        },
        batch_body,
        timeout,
    )
    if batch_res.status in {401, 403}:
        raise PreservationError("hub_token_invalid")
    if batch_res.status >= 400:
        raise PreservationError("hf_mirror_upload_failed")
    parsed_raw = json.loads(batch_res.body.decode("utf-8"))
    if not isinstance(parsed_raw, dict):
        raise PreservationError("hf_mirror_upload_failed")
    parsed_dict = cast(dict[str, object], parsed_raw)
    objects_raw = parsed_dict.get("objects")
    if not isinstance(objects_raw, list) or not objects_raw:
        raise PreservationError("hf_mirror_upload_failed")
    first_obj = cast(list[object], objects_raw)[0]
    if not isinstance(first_obj, dict):
        raise PreservationError("hf_mirror_upload_failed")
    actions_raw = cast(dict[str, object], first_obj).get("actions")
    if not isinstance(actions_raw, dict):
        # Object already exists in HF LFS storage; no upload needed.
        return
    actions = cast(dict[str, object], actions_raw)
    upload_raw = actions.get("upload")
    if not isinstance(upload_raw, dict):
        return
    upload = cast(dict[str, object], upload_raw)
    upload_href = upload.get("href")
    if not isinstance(upload_href, str):
        return
    raw_headers = upload.get("header")
    put_headers = (
        {str(k): str(v) for k, v in cast(dict[object, object], raw_headers).items()}
        if isinstance(raw_headers, dict)
        else {}
    )
    put_headers.setdefault("Content-Length", str(size))
    put_res = transport("PUT", upload_href, put_headers, stream, timeout)
    if put_res.status >= 400:
        raise PreservationError("hf_mirror_upload_failed")
    verify_raw = actions.get("verify")
    if isinstance(verify_raw, dict):
        verify = cast(dict[str, object], verify_raw)
        verify_href = verify.get("href")
        if isinstance(verify_href, str):
            raw_v_headers = verify.get("header")
            verify_headers = (
                {
                    str(k): str(v)
                    for k, v in cast(dict[object, object], raw_v_headers).items()
                }
                if isinstance(raw_v_headers, dict)
                else {}
            )
            verify_headers.setdefault("Content-Type", "application/json")
            v_res = transport(
                "POST",
                verify_href,
                verify_headers,
                json.dumps({"oid": sha256, "size": size}).encode("utf-8"),
                timeout,
            )
            if v_res.status >= 400:
                raise PreservationError("hf_mirror_upload_failed")


def publish_hf_mirror(
    store: Path,
    manifest_id: str,
    trust: TrustProfile,
    *,
    target_repository: str,
    token: str,
    confirmed: bool,
    private: bool = False,
    api_base: str = HF_API_BASE,
    transport: TransportFunc = _default_transport,
    timeout: float = 60.0,
    control: OperationControl | None = None,
) -> dict[str, JsonValue]:
    """Publish a verified Sovereign copy as an honest mirror on Hugging Face.

    Requires explicit ``confirmed=True`` and an explicit Hugging Face write
    token. Always embeds ``SOVEREIGN_PROVENANCE.md`` and
    ``sovereign-manifest.json`` pointing back to decentralized verification.
    """
    if confirmed is not True:
        raise PreservationError("hf_mirror_confirmation_required")
    clean_token = _validate_write_token(token)
    clean_repo = repository_id(target_repository.strip())
    owner_ns, repo_name = clean_repo.split("/", 1)

    with (control or OperationControl()).operation("bucket_publish") as active:
        manifest = verify_archive_contents(store, manifest_id, trust, active)
        files = _layout(manifest)
        licence = _extract_licence(manifest)
        provenance_md = build_provenance_markdown(
            manifest,
            manifest_id,
            target_repository=clean_repo,
            licence=licence,
            files=files,
        ).encode("utf-8")
        manifest_json = build_sovereign_manifest_json(
            manifest,
            manifest_id,
            target_repository=clean_repo,
            licence=licence,
            files=files,
        )

        auth_headers = {
            "Authorization": f"Bearer {clean_token}",
            "User-Agent": "foxlight-sovereign-mirror/1",
        }
        # 1. Ensure target repository exists (409 Conflict = already exists).
        create_payload = json.dumps(
            {
                "type": "model",
                "name": repo_name,
                "organization": owner_ns,
                "private": bool(private),
            }
        ).encode("utf-8")
        create_res = transport(
            "POST",
            f"{api_base}/api/repos/create",
            {**auth_headers, "Content-Type": "application/json"},
            create_payload,
            timeout,
        )
        if create_res.status in {401, 403}:
            raise PreservationError("hub_token_invalid")
        if create_res.status == 409:
            meta_res = transport(
                "GET",
                f"{api_base}/api/models/{clean_repo}",
                auth_headers,
                None,
                timeout,
            )
            if meta_res.status in {401, 403}:
                raise PreservationError("hub_token_invalid")
            if meta_res.status >= 400:
                raise PreservationError("hf_mirror_repo_create_failed")
            try:
                meta = json.loads(meta_res.body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise PreservationError("hf_mirror_repo_create_failed") from exc
            existing_private: object = (
                cast(dict[object, object], meta).get("private")
                if isinstance(meta, dict)
                else None
            )
            if not isinstance(existing_private, bool) or existing_private != bool(
                private
            ):
                raise PreservationError("hf_mirror_visibility_mismatch")
        elif create_res.status >= 400:
            raise PreservationError("hf_mirror_repo_create_failed")

        # 2. Build NDJSON commit operations (LFS for files >= LFS_THRESHOLD_BYTES).
        ndjson_lines: list[str] = [
            json.dumps(
                {
                    "key": "header",
                    "value": {
                        "summary": f"Mirror verified Sovereign copy {manifest_id[:12]}",
                        "description": (
                            f"Preserved mirror of {manifest.name} "
                            f"(Sovereign manifest {manifest_id})."
                        ),
                    },
                }
            )
        ]

        uploaded_lfs = 0
        uploaded_inline = 0
        active.phase("copying")
        with directory(store) as source_fd:
            for rel, sha256, size in files:
                active.checkpoint()
                with open_file(source_fd, object_path(sha256)) as stream:
                    if size >= LFS_THRESHOLD_BYTES:
                        _upload_lfs_object(
                            api_base=api_base,
                            repository=clean_repo,
                            sha256=sha256,
                            size=size,
                            stream=stream,
                            auth_headers=auth_headers,
                            transport=transport,
                            timeout=timeout,
                        )
                        ndjson_lines.append(
                            json.dumps(
                                {
                                    "key": "lfsFile",
                                    "value": {
                                        "path": rel,
                                        "algo": "sha256",
                                        "oid": sha256,
                                        "size": size,
                                    },
                                }
                            )
                        )
                        uploaded_lfs += 1
                    else:
                        data = stream.read()
                        if len(data) != size:
                            raise PreservationError(
                                "stored object failed integrity verification"
                            )
                        ndjson_lines.append(
                            json.dumps(
                                {
                                    "key": "file",
                                    "value": {
                                        "path": rel,
                                        "content": base64.b64encode(data).decode(
                                            "ascii"
                                        ),
                                        "encoding": "base64",
                                    },
                                }
                            )
                        )
                        uploaded_inline += 1

        # Embed provenance markdown and machine-readable Sovereign manifest
        # without ever colliding with or overwriting captured archive files.
        captured_lower = {rel.lower() for rel, _s, _sz in files}
        captured_top_dirs = {
            rel.split("/", 1)[0].lower() for rel, _s, _sz in files if "/" in rel
        }
        embedded_files: list[str] = []
        for extra_path, extra_bytes in (
            ("SOVEREIGN_PROVENANCE.md", provenance_md),
            ("sovereign-manifest.json", manifest_json),
        ):
            key = extra_path.lower()
            if key in captured_lower or key in captured_top_dirs:
                continue
            ndjson_lines.append(
                json.dumps(
                    {
                        "key": "file",
                        "value": {
                            "path": extra_path,
                            "content": base64.b64encode(extra_bytes).decode("ascii"),
                            "encoding": "base64",
                        },
                    }
                )
            )
            embedded_files.append(extra_path)

        active.phase("publishing")
        commit_body = ("\n".join(ndjson_lines) + "\n").encode("utf-8")
        commit_res = transport(
            "POST",
            f"{api_base}/api/models/{clean_repo}/commit/main",
            {**auth_headers, "Content-Type": "application/x-ndjson"},
            commit_body,
            timeout,
        )
        if commit_res.status in {401, 403}:
            raise PreservationError("hub_token_invalid")
        if commit_res.status >= 400:
            raise PreservationError("hf_mirror_commit_failed")
        commit_url = f"{api_base}/{clean_repo}"
        try:
            parsed_commit = json.loads(commit_res.body.decode("utf-8"))
            if isinstance(parsed_commit, dict):
                raw_url = cast(dict[str, object], parsed_commit).get("commitUrl")
                if isinstance(raw_url, str):
                    commit_url = raw_url
        except (UnicodeDecodeError, json.JSONDecodeError):
            pass
        active.mark_committed()

    return {
        "published": True,
        "manifest_id": manifest_id,
        "target_repository": clean_repo,
        "repository_url": f"{api_base}/{clean_repo}",
        "commit_url": commit_url,
        "private": bool(private),
        "uploaded_lfs_files": uploaded_lfs,
        "uploaded_inline_files": uploaded_inline,
        "embedded_files": cast(list[JsonValue], embedded_files),
    }
