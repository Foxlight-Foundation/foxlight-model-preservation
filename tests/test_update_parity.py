"""Tests for explicit release update checks and Homebrew/winget package manifests."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from foxlight_model_preservation.local_host.owner import LocalOwner
from foxlight_model_preservation.local_host.updates import (
    RELEASE_DOWNLOAD_PREFIX,
    RELEASE_PAGE_PREFIX,
    check_for_updates,
    installed_software,
    parse_release_tag,
    select_latest_release,
)
from foxlight_model_preservation.models import PreservationError

PROJECT = Path(__file__).resolve().parents[1]


def test_parse_release_tag_covers_all_channels() -> None:
    assert parse_release_tag("macos", "sovereign-macos-v0.1.0-build24") == (0, 1, 0, 24)
    assert parse_release_tag("windows", "sovereign-windows-v0.1.0-build2") == (
        0,
        1,
        0,
        2,
    )
    assert parse_release_tag("linux", "sovereign-linux-v0.1.0-19") == (0, 1, 0, 19)
    assert parse_release_tag("library", "library-v0.35.0") == (0, 35, 0, 0)
    assert parse_release_tag("macos", "sovereign-windows-v0.1.0-build2") is None
    assert (
        parse_release_tag("macos", "sovereign-macos-publisher-v0.1.0-build24") is None
    )


@pytest.mark.parametrize(
    ("schema_version", "inputs_file", "channel", "tag_prefix"),
    [
        (
            "sovereign.desktop-build.v2",
            PROJECT / "desktop/macos/inputs.json",
            "macos",
            "sovereign-macos-v",
        ),
        (
            "sovereign.windows-build.v1",
            PROJECT / "desktop/windows/inputs.json",
            "windows",
            "sovereign-windows-v",
        ),
        (
            "sovereign.linux-build.v1",
            PROJECT / "desktop/linux/inputs.json",
            "linux",
            "sovereign-linux-v",
        ),
    ],
)
def test_installed_software_reads_native_build_receipts(
    tmp_path: Path,
    schema_version: str,
    inputs_file: Path,
    channel: str,
    tag_prefix: str,
) -> None:
    receipt = {
        "schema_version": schema_version,
        "inputs": json.loads(inputs_file.read_text(encoding="utf-8")),
    }
    (tmp_path / "build-receipt.json").write_text(json.dumps(receipt), encoding="utf-8")
    info = installed_software(tmp_path)
    assert info["channel"] == channel
    assert isinstance(info["tag"], str) and info["tag"].startswith(tag_prefix)
    assert parse_release_tag(channel, info["tag"]) is not None
    if channel == "windows":
        assert info["update_command"] is None
    else:
        assert info["update_command"]


def test_check_for_updates_detects_newer_release_and_ignores_drafts(
    tmp_path: Path,
) -> None:
    (tmp_path / "build-receipt.json").write_text(
        json.dumps(
            {
                "schema_version": "sovereign.windows-build.v1",
                "inputs": {"version": "0.1.0", "build_number": "2"},
            }
        ),
        encoding="utf-8",
    )
    sha = "a" * 64
    releases = [
        {
            "tag_name": "sovereign-windows-v0.1.0-build99",
            "draft": True,
            "html_url": RELEASE_PAGE_PREFIX + "sovereign-windows-v0.1.0-build99",
            "assets": [],
        },
        {
            "tag_name": "sovereign-windows-v0.1.0-build3",
            "draft": False,
            "published_at": "2026-12-05T00:00:00Z",
            "html_url": RELEASE_PAGE_PREFIX + "sovereign-windows-v0.1.0-build3",
            "assets": [
                {
                    "name": "Sovereign-0.1.0-build3-windows-x64.msi",
                    "browser_download_url": (
                        RELEASE_DOWNLOAD_PREFIX
                        + "sovereign-windows-v0.1.0-build3/"
                        + "Sovereign-0.1.0-build3-windows-x64.msi"
                    ),
                    "size": 34_500_000,
                    "digest": f"sha256:{sha}",
                }
            ],
        },
        {
            "tag_name": "sovereign-windows-v0.1.0-build2",
            "draft": False,
            "assets": [],
        },
    ]
    result = check_for_updates(
        tmp_path, fetcher=lambda: json.dumps(releases).encode("utf-8")
    )
    assert result["status"] == "update_available"
    latest = result["latest"]
    assert isinstance(latest, dict)
    installed = result["installed"]
    assert isinstance(installed, dict)
    assert installed["update_command"] is None
    assert latest["tag"] == "sovereign-windows-v0.1.0-build3"
    assert latest["release_url"] == RELEASE_PAGE_PREFIX + latest["tag"]
    asset = latest["asset"]
    assert isinstance(asset, dict)
    assert asset["sha256"] == sha


def test_check_for_updates_reports_up_to_date_and_rejects_untrusted_asset_urls(
    tmp_path: Path,
) -> None:
    (tmp_path / "build-receipt.json").write_text(
        json.dumps(
            {
                "schema_version": "sovereign.desktop-build.v2",
                "inputs": {"version": "0.1.0", "build_number": "24"},
            }
        ),
        encoding="utf-8",
    )
    releases = [
        {
            "tag_name": "sovereign-macos-v0.1.0-build24",
            "draft": False,
            "html_url": "https://evil.example/fake",
            "assets": [
                {
                    "name": "Sovereign-0.1.0-macos-arm64.dmg",
                    "browser_download_url": "https://evil.example/Sovereign.dmg",
                    "digest": "sha256:" + "b" * 64,
                }
            ],
        }
    ]
    result = check_for_updates(
        tmp_path, fetcher=lambda: json.dumps(releases).encode("utf-8")
    )
    assert result["status"] == "up_to_date"
    latest = result["latest"]
    assert isinstance(latest, dict)
    assert latest["release_url"] == (
        RELEASE_PAGE_PREFIX + "sovereign-macos-v0.1.0-build24"
    )
    assert latest["asset"] is None
    assert select_latest_release("linux", []) is None
    preview = select_latest_release(
        "macos",
        [{"tag_name": "sovereign-macos-v0.1.0-build26", "prerelease": True}],
    )
    assert preview is not None
    assert preview[1]["tag"] == "sovereign-macos-v0.1.0-build26"


def test_malformed_build_receipt_falls_back_cleanly(tmp_path: Path) -> None:
    (tmp_path / "build-receipt.json").write_text(
        json.dumps(
            {
                "schema_version": "sovereign.desktop-build.v2",
                "inputs": {"version": "0.1.0", "build_number": "not-an-int"},
            }
        ),
        encoding="utf-8",
    )
    info = installed_software(tmp_path)
    assert info["channel"] == "library"


def test_check_for_updates_surfaces_bounded_error_when_offline(tmp_path: Path) -> None:
    with pytest.raises(PreservationError, match="update_check_unavailable"):
        check_for_updates(tmp_path, fetcher=lambda: (_ for _ in ()).throw(OSError()))


def test_local_owner_exposes_installed_software_without_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = LocalOwner(tmp_path / "owner")
    try:
        report = owner.read()
        assert isinstance(report["software"], dict)
        assert report["software"]["channel"] in {"macos", "windows", "linux", "library"}
        monkeypatch.setattr(
            "foxlight_model_preservation.local_host.owner.check_for_updates",
            lambda: {
                "installed": report["software"],
                "status": "up_to_date",
                "latest": None,
            },
        )
        assert owner.control("update-check", {})["status"] == "up_to_date"
    finally:
        owner.close()


def test_committed_homebrew_and_winget_manifests_match_release_records() -> None:
    completed = subprocess.run(  # noqa: S603 - repository script
        [
            sys.executable,
            str(PROJECT / "scripts/generate_package_manifests.py"),
            "--check",
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr + completed.stdout


def test_stable_desktop_prefers_published_release_over_future_preview(
    tmp_path: Path,
) -> None:
    """An ordinary upgrade must not switch the user onto the testing track."""
    tag = "sovereign-macos-v1.0.0-build28"
    releases = [
        {"tag_name": "sovereign-macos-v1.1.0-build29", "prerelease": True},
        {"tag_name": tag, "prerelease": False},
        {"tag_name": "sovereign-macos-v0.1.0-build26", "prerelease": True},
    ]
    (tmp_path / "build-receipt.json").write_text(
        json.dumps(
            {
                "schema_version": "sovereign.desktop-build.v2",
                "inputs": {"version": "0.1.0", "build_number": "26"},
            }
        )
    )
    result = check_for_updates(tmp_path, fetcher=lambda: json.dumps(releases).encode())
    assert result["status"] == "update_available"
    latest = result["latest"]
    assert isinstance(latest, dict) and latest["tag"] == tag


@pytest.mark.parametrize("architecture", ["arm64", "aarch64", "riscv64"])
def test_linux_never_offers_another_architectures_installer(
    monkeypatch: pytest.MonkeyPatch, architecture: str
) -> None:
    monkeypatch.setattr("platform.machine", lambda: architecture)
    tag = "sovereign-linux-v1.0.0-23"
    name = "foxlight-sovereign_1.0.0-23_amd64.deb"
    asset = {
        "name": name,
        "browser_download_url": RELEASE_DOWNLOAD_PREFIX + tag + "/" + name,
    }
    result = select_latest_release("linux", [{"tag_name": tag, "assets": [asset]}])
    assert result is not None and result[1]["asset"] is None


def test_only_offer_the_asset_belonging_to_the_selected_release() -> None:
    tag = "sovereign-windows-v1.0.0-build6"
    name = "Sovereign-1.0.0-build6-windows-x64.msi"
    wrong = "sovereign-windows-v0.1.0-build4"
    release = {
        "tag_name": tag,
        "html_url": RELEASE_PAGE_PREFIX + wrong,
        "assets": [
            {
                "name": name,
                "browser_download_url": RELEASE_DOWNLOAD_PREFIX + wrong + "/" + name,
            }
        ],
    }
    result = select_latest_release("windows", [release])
    assert result is not None
    assert result[1]["asset"] is None
    assert result[1]["release_url"] == RELEASE_PAGE_PREFIX + tag


def test_absent_channel_does_not_assert_up_to_date(tmp_path: Path) -> None:
    with pytest.raises(PreservationError, match="update_check_unavailable"):
        check_for_updates(tmp_path, fetcher=lambda: b"[]")


@pytest.mark.parametrize(
    ("architecture", "suffix"),
    [("arm64", "arm64"), ("x86_64", "amd64"), ("AMD64", "amd64")],
)
def test_linux_offers_only_matching_asset_with_digest(
    monkeypatch: pytest.MonkeyPatch, architecture: str, suffix: str
) -> None:
    monkeypatch.setattr("platform.machine", lambda: architecture)
    tag = "sovereign-linux-v1.0.0-23"
    assets = []
    for arch in ("amd64", "arm64"):
        name = f"foxlight-sovereign_1.0.0-23_{arch}.deb"
        assets.append(
            {
                "name": name,
                "browser_download_url": RELEASE_DOWNLOAD_PREFIX + tag + "/" + name,
                "digest": "sha256:" + "b" * 64,
            }
        )
    result = select_latest_release("linux", [{"tag_name": tag, "assets": assets}])
    assert result is not None
    asset = result[1]["asset"]
    assert isinstance(asset, dict)
    assert asset["name"] == f"foxlight-sovereign_1.0.0-23_{suffix}.deb"
    assert asset["sha256"] == "b" * 64
