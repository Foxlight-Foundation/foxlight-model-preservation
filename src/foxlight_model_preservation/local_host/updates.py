"""Explicit, opt-in release update checks for Sovereign desktop apps and Library.

No update check runs automatically on startup. Only an explicit operator click
contacts GitHub Releases over HTTPS without redirects, compares the installed
release tag against the latest published release for the same distribution
channel, and returns verification metadata (tag, release page URL, installer
filename, size, SHA-256 digest and platform upgrade command). Nothing is
downloaded or executed by this module.
"""

from __future__ import annotations

import functools
import importlib.metadata
import json
import platform
import re
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import cast

from pydantic import JsonValue

from .. import __version__ as CORE_VERSION
from ..models import PreservationError
from ..transfer import TransferPolicy, response

RELEASE_REPO = "Foxlight-Foundation/foxlight-model-preservation"
RELEASES_API_ORIGIN = "https://api.github.com"
RELEASES_API_PATH = f"repos/{RELEASE_REPO}/releases?per_page=100"
RELEASE_PAGE_PREFIX = f"https://github.com/{RELEASE_REPO}/releases/tag/"
RELEASE_DOWNLOAD_PREFIX = f"https://github.com/{RELEASE_REPO}/releases/download/"
MAX_RELEASES_BYTES = 2 * 1024 * 1024

_TAG_PATTERNS: dict[str, re.Pattern[str]] = {
    "macos": re.compile(r"^sovereign-macos-v(\d+)\.(\d+)\.(\d+)-build(\d+)$"),
    "windows": re.compile(r"^sovereign-windows-v(\d+)\.(\d+)\.(\d+)-build(\d+)$"),
    "linux": re.compile(r"^sovereign-linux-v(\d+)\.(\d+)\.(\d+)-(\d+)$"),
    "library": re.compile(r"^library-v(\d+)\.(\d+)\.(\d+)$"),
}


def _library_version() -> str | None:
    try:
        return importlib.metadata.version("foxlight-preservation-library")
    except importlib.metadata.PackageNotFoundError:
        return None


def parse_release_tag(channel: str, tag: str) -> tuple[int, int, int, int] | None:
    """Parse one Sovereign release tag into a comparable version/build tuple."""
    pattern = _TAG_PATTERNS.get(channel)
    if pattern is None:
        return None
    match = pattern.fullmatch(tag)
    if match is None:
        return None
    major, minor, patch = int(match[1]), int(match[2]), int(match[3])
    build = int(match[4]) if pattern.groups >= 4 else 0
    return (major, minor, patch, build)


def _receipt_candidates(cwd: Path | None) -> list[Path]:
    if cwd is not None:
        return [cwd / "build-receipt.json"]
    candidates: list[Path] = [Path.cwd() / "build-receipt.json"]
    try:
        exe_parents = Path(sys.executable).resolve().parents
    except OSError:
        exe_parents = ()
    for parent in exe_parents[:3]:
        candidate = parent / "build-receipt.json"
        if candidate not in candidates:
            candidates.append(candidate)
    return candidates


@functools.lru_cache(maxsize=1)
def _cached_default_software() -> dict[str, JsonValue]:
    return _read_installed_software(None)


def installed_software(cwd: Path | None = None) -> dict[str, JsonValue]:
    """Identify the installed Sovereign app or Library from local files only."""
    if cwd is None:
        return dict(_cached_default_software())
    return _read_installed_software(cwd)


def _read_installed_software(cwd: Path | None) -> dict[str, JsonValue]:
    library_version = _library_version()
    receipt: dict[str, object] | None = None
    for receipt_path in _receipt_candidates(cwd):
        try:
            loaded: object = json.loads(receipt_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(loaded, dict):
            receipt = cast(dict[str, object], loaded)
            break

    if receipt is not None:
        schema = receipt.get("schema_version")
        raw_inputs = receipt.get("inputs")
        if isinstance(raw_inputs, dict):
            inputs = cast(dict[str, object], raw_inputs)
            version = str(inputs.get("version") or "0.1.0")
            build_number = inputs.get("build_number")
            revision = inputs.get("revision")
            try:
                if schema == "sovereign.desktop-build.v2" and build_number:
                    build = int(str(build_number))
                    tag = f"sovereign-macos-v{version}-build{build}"
                    if parse_release_tag("macos", tag) is not None:
                        return {
                            "channel": "macos",
                            "label": f"Sovereign for Mac {version} build {build}",
                            "tag": tag,
                            "core_version": CORE_VERSION,
                            "library_version": library_version,
                            "update_command": (
                                "brew upgrade --cask "
                                "Foxlight-Foundation/skulk/sovereign"
                            ),
                        }
                if schema == "sovereign.windows-build.v1" and build_number:
                    build = int(str(build_number))
                    tag = f"sovereign-windows-v{version}-build{build}"
                    if parse_release_tag("windows", tag) is not None:
                        return {
                            "channel": "windows",
                            "label": f"Sovereign for Windows {version} build {build}",
                            "tag": tag,
                            "core_version": CORE_VERSION,
                            "library_version": library_version,
                            # Local manifests do not imply a public WinGet listing.
                            # Keep the verified release page and MSI as the update path.
                            "update_command": None,
                        }
                if schema == "sovereign.linux-build.v1" and revision:
                    rev = int(str(revision))
                    tag = f"sovereign-linux-v{version}-{rev}"
                    if parse_release_tag("linux", tag) is not None:
                        return {
                            "channel": "linux",
                            "label": f"Sovereign for Linux {version}-{rev}",
                            "tag": tag,
                            "core_version": CORE_VERSION,
                            "library_version": library_version,
                            "update_command": "sudo apt update && sudo apt upgrade",
                        }
            except (TypeError, ValueError):
                pass

    tag = f"library-v{library_version}" if library_version else None
    label = (
        f"Library {library_version} (core {CORE_VERSION})"
        if library_version
        else f"Core {CORE_VERSION}"
    )
    return {
        "channel": "library",
        "label": label,
        "tag": tag,
        "core_version": CORE_VERSION,
        "library_version": library_version,
        "update_command": None,
    }


def _primary_asset(
    channel: str, tag: str, assets: object
) -> dict[str, JsonValue] | None:
    if not isinstance(assets, list):
        return None
    entries = cast(list[object], assets)
    arch = platform.machine().lower()
    # Never fall back to a package for another processor during a partial
    # release. The release page remains available for manual inspection.
    linux_suffixes = {
        "aarch64": ("_arm64.deb",),
        "arm64": ("_arm64.deb",),
        "x86_64": ("_amd64.deb",),
        "amd64": ("_amd64.deb",),
    }.get(arch, ())
    suffixes = {
        "macos": (".dmg",),
        "windows": (".msi",),
        "linux": linux_suffixes,
        "library": ("-install.zip",),
    }.get(channel, ())
    for suffix in suffixes:
        for raw_item in entries:
            if not isinstance(raw_item, dict):
                continue
            item = cast(dict[str, object], raw_item)
            name = item.get("name")
            url = item.get("browser_download_url")
            if (
                isinstance(name, str)
                and name.endswith(suffix)
                and isinstance(url, str)
                and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name)
                and url == f"{RELEASE_DOWNLOAD_PREFIX}{tag}/{name}"
            ):
                raw_digest = item.get("digest")
                sha256: str | None = None
                if isinstance(raw_digest, str) and raw_digest.startswith("sha256:"):
                    candidate = raw_digest.removeprefix("sha256:").lower()
                    if re.fullmatch(r"[0-9a-f]{64}", candidate):
                        sha256 = candidate
                size = item.get("size")
                return {
                    "name": name,
                    "url": url,
                    "size_bytes": (
                        size
                        if isinstance(size, int)
                        and not isinstance(size, bool)
                        and size >= 0
                        else None
                    ),
                    "sha256": sha256,
                }
    return None


def _release_label(channel: str, parsed: tuple[int, int, int, int]) -> str:
    major, minor, patch, build = parsed
    version = f"{major}.{minor}.{patch}"
    if channel == "macos":
        return f"Sovereign for Mac {version} build {build}"
    if channel == "windows":
        return f"Sovereign for Windows {version} build {build}"
    if channel == "linux":
        return f"Sovereign for Linux {version}-{build}"
    return f"Library {version}"


def select_latest_release(
    channel: str, releases: list[object]
) -> tuple[tuple[int, int, int, int], dict[str, JsonValue]] | None:
    """Select the latest stable release, allowing the historical 0.x previews."""
    best_key: tuple[int, int, int, int] | None = None
    best_info: dict[str, JsonValue] | None = None
    for raw_entry in releases:
        if not isinstance(raw_entry, dict):
            continue
        entry = cast(dict[str, object], raw_entry)
        if entry.get("draft") is True:
            continue
        tag = entry.get("tag_name")
        if not isinstance(tag, str):
            continue
        parsed = parse_release_tag(channel, tag)
        if parsed is None:
            continue
        # Historical 0.x installers use GitHub's prerelease flag. Keep those
        # visible to existing installations until their first stable release.
        if parsed[0] >= 1 and entry.get("prerelease") is True:
            continue
        if best_key is not None and parsed <= best_key:
            continue
        published_at = entry.get("published_at")
        best_key = parsed
        best_info = {
            "tag": tag,
            "label": _release_label(channel, parsed),
            "release_url": RELEASE_PAGE_PREFIX + tag,
            "published_at": published_at if isinstance(published_at, str) else None,
            "asset": _primary_asset(channel, tag, entry.get("assets")),
        }
    if best_key is None or best_info is None:
        return None
    return best_key, best_info


def _fetch_releases_json() -> bytes:
    policy = TransferPolicy(timeout=10, deadline_seconds=20)
    deadline = time.monotonic() + policy.deadline_seconds
    chunks: list[bytes] = []
    total = 0
    with response(RELEASES_API_ORIGIN, RELEASES_API_PATH, policy) as received:
        while True:
            if time.monotonic() > deadline:
                raise PreservationError("update_check_unavailable")
            chunk = received.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_RELEASES_BYTES:
                raise PreservationError("update_check_unavailable")
            chunks.append(chunk)
    return b"".join(chunks)


def check_for_updates(
    cwd: Path | None = None,
    *,
    fetcher: Callable[[], bytes] | None = None,
) -> dict[str, JsonValue]:
    """Check GitHub Releases for a newer published Sovereign release.

    Never runs automatically; callers invoke this only after an explicit user
    click. Returns the installed version, the latest published version for the
    same channel, and whether a newer release is available.
    """
    installed = installed_software(cwd)
    channel = str(installed["channel"])
    current_tag = installed.get("tag")
    current_key = (
        parse_release_tag(channel, current_tag)
        if isinstance(current_tag, str)
        else None
    )
    fetch = _fetch_releases_json if fetcher is None else fetcher
    try:
        raw = fetch()
        payload = json.loads(raw.decode("utf-8"))
    except (PreservationError, OSError, ValueError, UnicodeDecodeError) as error:
        raise PreservationError("update_check_unavailable") from error
    if not isinstance(payload, list):
        raise PreservationError("update_check_unavailable")
    selected = select_latest_release(channel, cast(list[object], payload))
    if selected is None:
        # The bounded response can be empty or omit the requested channel.
        raise PreservationError("update_check_unavailable")
    latest_key, latest_info = selected
    if current_key is None:
        status = "unknown"
    elif latest_key > current_key:
        status = "update_available"
    else:
        status = "up_to_date"
    return {
        "installed": installed,
        "status": status,
        "latest": latest_info,
    }
