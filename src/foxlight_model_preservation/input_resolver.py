"""Universal model reference resolver and local deduplication preview.

Classifies owner-pasted references across Hugging Face, Pirate Face, BitTorrent
magnets and torrent files, IPFS CIDs, cloud buckets, community mirrors, exact
Sovereign manifest IDs, and local paths without performing network requests.
Also computes a read-only preview of how many planned model bytes are already
stored locally under content-addressed ``objects/sha256/<digest>`` trees.
"""

from __future__ import annotations

import base64
import binascii
import os
import re
import stat
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qs, unquote, urlparse

from pydantic import JsonValue

from .hub import repository_id
from .models import PreservationError, canonical_path

InputKind = Literal[
    "huggingface",
    "pirateface",
    "magnet",
    "torrent_file",
    "ipfs",
    "bucket",
    "mirror",
    "manifest_id",
    "local_folder",
    "local_file",
]

MAX_INPUT_LENGTH = 2048
MAX_TRACKERS = 32
MAX_WEB_SEEDS = 16

_HEX_64 = re.compile(r"^[0-9a-fA-F]{64}$")
_HEX_40 = re.compile(r"^[0-9a-fA-F]{40}$")
_BASE32_32 = re.compile(r"^[A-Z2-7]{32}$")
_REVISION = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_BUCKET_NAME = re.compile(r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")
_CID_V0 = re.compile(r"^Qm[1-9A-HJ-NP-Za-km-z]{44}$")
_CID_V1 = re.compile(
    r"^(?:b[a-z2-7]{20,120}|z[1-9A-HJ-NP-Za-km-z]{20,120}|f[0-9a-f]{20,128})$"
)
_WINDOWS_DRIVE = re.compile(r"^[A-Za-z]:[\\/]")
_RESERVED_HF_SECTIONS = frozenset(
    {
        "datasets",
        "spaces",
        "collections",
        "docs",
        "settings",
        "organizations",
        "blog",
        "posts",
        "papers",
        "tasks",
        "pricing",
        "enterprise",
    }
)
_MODEL_FILE_SUFFIXES = (
    ".gguf",
    ".safetensors",
    ".bin",
    ".onnx",
    ".pt",
    ".pth",
    ".pmf",
    ".tar",
    ".zip",
)


@dataclass(frozen=True, slots=True)
class ResolvedInput:
    """Normalized classification of a single owner-supplied model reference."""

    kind: InputKind
    raw: str
    normalized: str
    display_name: str
    repository: str | None = None
    revision: str | None = None
    file_path: str | None = None
    manifest_id: str | None = None
    infohash: str | None = None
    infohash_v2: str | None = None
    trackers: tuple[str, ...] = ()
    web_seeds: tuple[str, ...] = ()
    cid: str | None = None
    subpath: str | None = None
    scheme: str | None = None
    bucket: str | None = None
    prefix: str | None = None
    url: str | None = None
    local_path: str | None = None
    exists: bool | None = None

    def view(self) -> dict[str, JsonValue]:
        """Serialize into a bounded JSON-safe dictionary for UI and API callers."""
        data: dict[str, JsonValue] = {
            "kind": self.kind,
            "normalized": self.normalized,
            "display_name": self.display_name,
        }
        if self.repository is not None:
            data["repository"] = self.repository
        if self.revision is not None:
            data["revision"] = self.revision
        if self.file_path is not None:
            data["file_path"] = self.file_path
        if self.manifest_id is not None:
            data["manifest_id"] = self.manifest_id
        if self.infohash is not None:
            data["infohash"] = self.infohash
        if self.infohash_v2 is not None:
            data["infohash_v2"] = self.infohash_v2
        if self.trackers:
            data["trackers"] = list(self.trackers)
        if self.web_seeds:
            data["web_seeds"] = list(self.web_seeds)
        if self.cid is not None:
            data["cid"] = self.cid
        if self.subpath is not None:
            data["subpath"] = self.subpath
        if self.scheme is not None:
            data["scheme"] = self.scheme
        if self.bucket is not None:
            data["bucket"] = self.bucket
        if self.prefix is not None:
            data["prefix"] = self.prefix
        if self.url is not None:
            data["url"] = self.url
        if self.local_path is not None:
            data["local_path"] = self.local_path
        if self.exists is not None:
            data["exists"] = self.exists
        return data


@dataclass(frozen=True, slots=True)
class DedupFile:
    """One planned file evaluated against local content-addressed stores."""

    path: str
    size_bytes: int
    sha256: str | None = None


@dataclass(frozen=True, slots=True)
class DedupPreview:
    """Summary of planned bytes already present locally vs needing transfer."""

    total_files: int
    total_bytes: int
    reused_files: int
    reused_bytes: int
    download_files: int
    download_bytes: int
    unknown_hash_files: int
    reused_paths: tuple[str, ...] = ()

    def view(self) -> dict[str, JsonValue]:
        """Serialize into a JSON-safe summary for review sheets."""
        return {
            "total_files": self.total_files,
            "total_bytes": self.total_bytes,
            "reused_files": self.reused_files,
            "reused_bytes": self.reused_bytes,
            "download_files": self.download_files,
            "download_bytes": self.download_bytes,
            "unknown_hash_files": self.unknown_hash_files,
            "reused_paths": list(self.reused_paths),
        }


def _clean_subpath(raw_path: str) -> str | None:
    stripped = raw_path.strip("/")
    if not stripped:
        return None
    try:
        return canonical_path(stripped)
    except PreservationError as error:
        raise PreservationError("input_invalid") from error


def _validate_cid(value: str) -> str:
    if _CID_V0.fullmatch(value) or _CID_V1.fullmatch(value):
        return value
    raise PreservationError("input_invalid")


def _parse_manifest_id(text: str) -> ResolvedInput | None:
    candidate = text
    lower = text.lower()
    for prefix in ("sovereign:manifest:", "pmf:", "sha256:"):
        if lower.startswith(prefix):
            candidate = text[len(prefix) :]
            if not _HEX_64.fullmatch(candidate):
                raise PreservationError("input_invalid")
            normalized = candidate.lower()
            return ResolvedInput(
                kind="manifest_id",
                raw=text,
                normalized=normalized,
                display_name=f"Manifest {normalized[:12]}",
                manifest_id=normalized,
            )
    if _HEX_64.fullmatch(candidate):
        normalized = candidate.lower()
        return ResolvedInput(
            kind="manifest_id",
            raw=text,
            normalized=normalized,
            display_name=f"Manifest {normalized[:12]}",
            manifest_id=normalized,
        )
    return None


def _parse_magnet(text: str) -> ResolvedInput | None:
    if not text.lower().startswith("magnet:?"):
        return None
    query = parse_qs(text[8:], keep_blank_values=False, strict_parsing=False)
    xt_values = query.get("xt", [])
    infohash: str | None = None
    infohash_v2: str | None = None
    for xt in xt_values:
        lower_xt = xt.lower()
        if lower_xt.startswith("urn:btih:"):
            raw_hash = xt[9:]
            if _HEX_40.fullmatch(raw_hash):
                infohash = raw_hash.lower()
            elif _BASE32_32.fullmatch(raw_hash.upper()):
                try:
                    decoded = base64.b32decode(raw_hash.upper(), casefold=False)
                except binascii.Error as error:
                    raise PreservationError("input_invalid") from error
                if len(decoded) != 20:
                    raise PreservationError("input_invalid")
                infohash = decoded.hex()
            else:
                raise PreservationError("input_invalid")
        elif lower_xt.startswith("urn:btmh:1220"):
            raw_v2 = xt[13:]
            if not _HEX_64.fullmatch(raw_v2):
                raise PreservationError("input_invalid")
            infohash_v2 = raw_v2.lower()
    if infohash is None and infohash_v2 is None:
        raise PreservationError("input_invalid")
    dn_values = query.get("dn", [])
    display = unquote(dn_values[0]).strip()[:200] if dn_values else ""
    if not display:
        short = (infohash or infohash_v2 or "")[:12]
        display = f"Torrent {short}"
    trackers: list[str] = []
    for raw_tr in query.get("tr", [])[:MAX_TRACKERS]:
        parsed_tr = urlparse(raw_tr)
        if (
            parsed_tr.scheme.lower() in {"http", "https", "udp", "wss"}
            and parsed_tr.netloc
        ):
            if not parsed_tr.username and not parsed_tr.password:
                trackers.append(raw_tr)
    web_seeds: list[str] = []
    for raw_ws in query.get("ws", [])[:MAX_WEB_SEEDS]:
        parsed_ws = urlparse(raw_ws)
        if parsed_ws.scheme.lower() in {"http", "https"} and parsed_ws.netloc:
            if not parsed_ws.username and not parsed_ws.password:
                web_seeds.append(raw_ws)
    primary = infohash or infohash_v2 or ""
    normalized = (
        f"magnet:?xt=urn:btih:{infohash}"
        if infohash
        else f"magnet:?xt=urn:btmh:1220{infohash_v2}"
    )
    return ResolvedInput(
        kind="magnet",
        raw=text,
        normalized=normalized,
        display_name=display or f"Torrent {primary[:12]}",
        infohash=infohash,
        infohash_v2=infohash_v2,
        trackers=tuple(trackers),
        web_seeds=tuple(web_seeds),
    )


def _parse_ipfs(text: str) -> ResolvedInput | None:
    lower = text.lower()
    if lower.startswith("ipfs://"):
        remainder = text[7:]
        parts = remainder.split("/", 1)
        cid = _validate_cid(parts[0])
        subpath = _clean_subpath(parts[1]) if len(parts) == 2 else None
        normalized = f"ipfs://{cid}" + (f"/{subpath}" if subpath else "")
        display = subpath.rsplit("/", 1)[-1] if subpath else f"IPFS {cid[:12]}"
        return ResolvedInput(
            kind="ipfs",
            raw=text,
            normalized=normalized,
            display_name=display[:200],
            cid=cid,
            subpath=subpath,
        )
    if text.startswith("/ipfs/"):
        remainder = text[6:]
        parts = remainder.split("/", 1)
        cid = _validate_cid(parts[0])
        subpath = _clean_subpath(parts[1]) if len(parts) == 2 else None
        normalized = f"ipfs://{cid}" + (f"/{subpath}" if subpath else "")
        display = subpath.rsplit("/", 1)[-1] if subpath else f"IPFS {cid[:12]}"
        return ResolvedInput(
            kind="ipfs",
            raw=text,
            normalized=normalized,
            display_name=display[:200],
            cid=cid,
            subpath=subpath,
        )
    return None


def _parse_bucket(text: str) -> ResolvedInput | None:
    parsed = urlparse(text)
    scheme = parsed.scheme.lower()
    if scheme not in {"s3", "r2", "gs"}:
        return None
    if parsed.username or parsed.password or not parsed.hostname:
        raise PreservationError("input_invalid")
    bucket = parsed.hostname.lower()
    if not _BUCKET_NAME.fullmatch(bucket) or ".." in bucket:
        raise PreservationError("input_invalid")
    prefix = _clean_subpath(parsed.path) if parsed.path else None
    normalized = f"{scheme}://{bucket}" + (f"/{prefix}" if prefix else "")
    display = prefix.rsplit("/", 1)[-1] if prefix else bucket
    return ResolvedInput(
        kind="bucket",
        raw=text,
        normalized=normalized,
        display_name=display[:200],
        scheme=scheme,
        bucket=bucket,
        prefix=prefix,
    )


def _parse_pirateface_scheme(text: str) -> ResolvedInput | None:
    if not text.lower().startswith("pirateface:"):
        return None
    rest = text[len("pirateface:") :].strip()
    repo_part, sep, rev_raw = rest.partition("@")
    try:
        repo = repository_id(repo_part)
    except PreservationError as error:
        raise PreservationError("input_invalid") from error
    revision: str | None = None
    if sep:
        if not _REVISION.fullmatch(rev_raw):
            raise PreservationError("input_invalid")
        revision = rev_raw
    normalized = repo + (f"@{revision}" if revision else "")
    return ResolvedInput(
        kind="pirateface",
        raw=text,
        normalized=normalized,
        display_name=repo.split("/", 1)[1],
        repository=repo,
        revision=revision,
    )


def _parse_http_url(text: str) -> ResolvedInput | None:
    parsed = urlparse(text)
    scheme = parsed.scheme.lower()
    if not scheme:
        return None
    if scheme not in {"http", "https"}:
        raise PreservationError("input_invalid")
    if parsed.username or parsed.password or not parsed.hostname:
        raise PreservationError("input_invalid")
    host = parsed.hostname.lower().removeprefix("www.")
    parts = [segment for segment in parsed.path.split("/") if segment]

    if host in {"huggingface.co", "hf.co"}:
        if not parts or parts[0].lower() in _RESERVED_HF_SECTIONS:
            raise PreservationError("input_invalid")
        start = 1 if parts[0].lower() in {"models", "model"} else 0
        if len(parts) < start + 2:
            raise PreservationError("input_invalid")
        candidate = f"{parts[start]}/{parts[start + 1]}"
        try:
            repo = repository_id(candidate)
        except PreservationError as error:
            raise PreservationError("input_invalid") from error
        revision: str | None = None
        file_path: str | None = None
        tail = parts[start + 2 :]
        if len(tail) >= 2 and tail[0].lower() in {"tree", "blob", "resolve"}:
            if not _REVISION.fullmatch(tail[1]):
                raise PreservationError("input_invalid")
            revision = tail[1]
            if tail[0].lower() in {"blob", "resolve"} and len(tail) >= 3:
                file_path = _clean_subpath("/".join(tail[2:]))
        normalized = f"https://huggingface.co/{repo}" + (
            f"/tree/{revision}" if revision and not file_path else ""
        )
        return ResolvedInput(
            kind="huggingface",
            raw=text,
            normalized=normalized,
            display_name=repo.split("/", 1)[1],
            repository=repo,
            revision=revision,
            file_path=file_path,
            url=text,
        )

    if host == "pirateface.co":
        start = 1 if parts and parts[0].lower() in {"models", "model"} else 0
        if len(parts) < start + 2:
            raise PreservationError("input_invalid")
        candidate = f"{parts[start]}/{parts[start + 1]}"
        try:
            repo = repository_id(candidate)
        except PreservationError as error:
            raise PreservationError("input_invalid") from error
        revision = None
        tail = parts[start + 2 :]
        if len(tail) >= 2 and tail[0].lower() in {"tree", "revision", "rev"}:
            if not _REVISION.fullmatch(tail[1]):
                raise PreservationError("input_invalid")
            revision = tail[1]
        return ResolvedInput(
            kind="pirateface",
            raw=text,
            normalized=f"https://pirateface.co/{repo}",
            display_name=repo.split("/", 1)[1],
            repository=repo,
            revision=revision,
            url=text,
        )

    if len(parts) >= 2 and parts[0].lower() == "ipfs":
        cid = _validate_cid(parts[1])
        subpath = _clean_subpath("/".join(parts[2:])) if len(parts) > 2 else None
        normalized = f"ipfs://{cid}" + (f"/{subpath}" if subpath else "")
        display = subpath.rsplit("/", 1)[-1] if subpath else f"IPFS {cid[:12]}"
        return ResolvedInput(
            kind="ipfs",
            raw=text,
            normalized=normalized,
            display_name=display[:200],
            cid=cid,
            subpath=subpath,
            url=text,
        )

    host_labels = host.split(".")
    if len(host_labels) >= 3 and host_labels[1] == "ipfs":
        cid = _validate_cid(host_labels[0])
        subpath = _clean_subpath("/".join(parts)) if parts else None
        normalized = f"ipfs://{cid}" + (f"/{subpath}" if subpath else "")
        display = subpath.rsplit("/", 1)[-1] if subpath else f"IPFS {cid[:12]}"
        return ResolvedInput(
            kind="ipfs",
            raw=text,
            normalized=normalized,
            display_name=display[:200],
            cid=cid,
            subpath=subpath,
            url=text,
        )

    display = parts[-1] if parts else host
    return ResolvedInput(
        kind="mirror",
        raw=text,
        normalized=text,
        display_name=display[:200],
        scheme=scheme,
        url=text,
    )


def _looks_like_local_path(text: str) -> bool:
    if text.startswith(("/", "~/", "./", "../", "\\\\")):
        return True
    if _WINDOWS_DRIVE.match(text):
        return True
    lower = text.lower()
    if lower.endswith(".torrent") or lower.endswith(_MODEL_FILE_SUFFIXES):
        return True
    return False


def _parse_local_path(text: str, *, check_filesystem: bool) -> ResolvedInput | None:
    if not _looks_like_local_path(text):
        return None
    lower = text.lower()
    expanded = Path(text).expanduser()
    exists: bool | None = None
    is_dir = False
    is_file = False
    if check_filesystem:
        try:
            info = expanded.lstat()
        except OSError:
            exists = False
        else:
            if stat.S_ISLNK(info.st_mode):
                # Do not follow external symlinks during passive resolution.
                exists = False
            elif stat.S_ISDIR(info.st_mode):
                exists = True
                is_dir = True
            elif stat.S_ISREG(info.st_mode):
                exists = True
                is_file = True
            else:
                exists = False
    if lower.endswith(".torrent"):
        kind: InputKind = "torrent_file"
    elif is_dir:
        kind = "local_folder"
    elif is_file or lower.endswith(_MODEL_FILE_SUFFIXES):
        kind = "local_file"
    else:
        kind = "local_folder"
    display = expanded.name or str(expanded)
    return ResolvedInput(
        kind=kind,
        raw=text,
        normalized=str(expanded),
        display_name=display[:200],
        local_path=str(expanded),
        exists=exists,
    )


def _parse_bare_repository(text: str) -> ResolvedInput | None:
    if " " in text or "\t" in text or "://" in text:
        return None
    if text.startswith(("/", "~", ".")):
        return None
    repo_part, sep, rev_raw = text.partition("@")
    if repo_part.count("/") != 1:
        return None
    owner, _name = repo_part.split("/", 1)
    if owner.lower() in _RESERVED_HF_SECTIONS:
        return None
    try:
        repo = repository_id(repo_part)
    except PreservationError:
        return None
    revision: str | None = None
    if sep:
        if not _REVISION.fullmatch(rev_raw):
            raise PreservationError("input_invalid")
        revision = rev_raw
    normalized = repo + (f"@{revision}" if revision else "")
    return ResolvedInput(
        kind="huggingface",
        raw=text,
        normalized=normalized,
        display_name=repo.split("/", 1)[1],
        repository=repo,
        revision=revision,
    )


def require_search_terms(query: str) -> None:
    """Keep pasted links out of online provider searches, including older UIs."""
    text = query.strip()
    if re.search(
        r"//|\b(?:https?|magnet|ipfs|s3|gs|r2|file|pirateface|sovereign|pmf|data|mailto):"
        r"|^/ipfs/|(?:^|\s)[^\s/]+\.[a-z]{2,}(?::\d+)?(?:/\S*)?[?#]",
        text,
        re.I,
    ):
        raise PreservationError("invalid_control")


def resolve_input(raw: str, *, check_filesystem: bool = True) -> ResolvedInput:
    """Classify one owner-supplied model reference without network access.

    Rejects empty, oversized, control-character, credential-bearing, or
    path-traversal inputs with ``PreservationError("input_invalid")``, and
    unrecognized free-text search queries with
    ``PreservationError("input_unrecognized")``.
    """
    text = raw.strip()
    if not text or len(text) > MAX_INPUT_LENGTH:
        raise PreservationError("input_invalid")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        raise PreservationError("input_invalid")

    for parser in (
        _parse_manifest_id,
        _parse_magnet,
        _parse_ipfs,
        _parse_bucket,
        _parse_pirateface_scheme,
    ):
        found = parser(text)
        if found is not None:
            return found

    if "://" in text or text.lower().startswith(
        ("javascript:", "data:", "file:", "ftp:")
    ):
        if _WINDOWS_DRIVE.match(text):
            pass
        else:
            found = _parse_http_url(text)
            if found is not None:
                return found

    local = _parse_local_path(text, check_filesystem=check_filesystem)
    if local is not None:
        return local

    repo = _parse_bare_repository(text)
    if repo is not None:
        return repo

    raise PreservationError("input_unrecognized")


def _has_verified_object_size(
    store_roots: tuple[Path, ...], sha256: str, expected_size: int
) -> bool:
    """Return True if any local store holds a regular object matching size."""
    for root in store_roots:
        candidate = root / "objects" / "sha256" / sha256
        try:
            info = os.lstat(candidate)
        except OSError:
            continue
        if stat.S_ISREG(info.st_mode) and info.st_size == expected_size:
            return True
    return False


def preview_deduplication(
    store_roots: Iterable[Path], files: Iterable[DedupFile]
) -> DedupPreview:
    """Estimate bytes already present locally for a planned file selection.

    Checks ``objects/sha256/<digest>`` across ``store_roots`` with non-following
    ``lstat`` and exact byte length matching. Actual SHA-256 verification still
    runs during save/pack before any copy is published.
    """
    roots = tuple(dict.fromkeys(Path(root) for root in store_roots))
    total_files = 0
    total_bytes = 0
    reused_files = 0
    reused_bytes = 0
    download_files = 0
    download_bytes = 0
    unknown_hash_files = 0
    reused_paths: list[str] = []
    cache: dict[tuple[str, int], bool] = {}

    for item in files:
        size = max(0, int(item.size_bytes))
        total_files += 1
        total_bytes += size
        digest = item.sha256.lower() if item.sha256 else None
        if digest is None or not _HEX_64.fullmatch(digest):
            unknown_hash_files += 1
            download_files += 1
            download_bytes += size
            continue
        key = (digest, size)
        present = cache.get(key)
        if present is None:
            present = _has_verified_object_size(roots, digest, size)
            cache[key] = present
        if present:
            reused_files += 1
            reused_bytes += size
            reused_paths.append(item.path)
        else:
            download_files += 1
            download_bytes += size

    return DedupPreview(
        total_files=total_files,
        total_bytes=total_bytes,
        reused_files=reused_files,
        reused_bytes=reused_bytes,
        download_files=download_files,
        download_bytes=download_bytes,
        unknown_hash_files=unknown_hash_files,
        reused_paths=tuple(reused_paths),
    )
