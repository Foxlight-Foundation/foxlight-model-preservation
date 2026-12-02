"""Regression tests for backend error fidelity, update checks, and adopt safety."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from foxlight_model_preservation import hub, pirateface_find
from foxlight_model_preservation.local_host import adopt
from foxlight_model_preservation.local_host.owner import LocalOwner
from foxlight_model_preservation.local_host.updates import (
    RELEASE_PAGE_PREFIX,
    check_for_updates,
)
from foxlight_model_preservation.models import PreservationError


def test_check_for_updates_reports_unknown_for_untagged_dev_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "foxlight_model_preservation.local_host.updates.installed_software",
        lambda _dir=None: {
            "channel": "macos",
            "label": "Sovereign for Mac (dev)",
            "tag": None,
            "core_version": "0.39.0",
            "library_version": "0.35.0",
            "update_command": None,
        },
    )
    releases = [
        {
            "tag_name": "sovereign-macos-v0.1.0-build25",
            "draft": False,
            "html_url": RELEASE_PAGE_PREFIX + "sovereign-macos-v0.1.0-build25",
            "assets": [],
        }
    ]
    result = check_for_updates(
        tmp_path, fetcher=lambda: json.dumps(releases).encode("utf-8")
    )
    assert result["status"] == "unknown"
    latest = result["latest"]
    assert isinstance(latest, dict)
    assert latest["tag"] == "sovereign-macos-v0.1.0-build25"


def test_hub_and_pirate_face_translate_preservation_errors_to_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def boom(*_args: object, **_kwargs: object) -> object:
        raise PreservationError("tls_handshake_failed")

    monkeypatch.setattr(hub, "response", boom)
    monkeypatch.setattr(pirateface_find, "response", boom)

    with pytest.raises(PreservationError, match="hub_unavailable"):
        hub.search("llama")
    with pytest.raises(PreservationError, match="pirate_face_unavailable"):
        pirateface_find.search("llama")


def test_adopt_review_wraps_path_oserror_as_adopt_folder_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken_resolve(self: Path, strict: bool = False) -> Path:
        raise PermissionError("denied")

    monkeypatch.setattr(Path, "resolve", broken_resolve)
    with pytest.raises(PreservationError, match="adopt_folder_unavailable"):
        adopt.scan_folder(str(tmp_path / "unreadable"))


def test_community_opt_out_clears_last_error(tmp_path: Path) -> None:
    owner = LocalOwner(tmp_path / "owner")
    try:
        owner.community.last_error = "insufficient_space"
        state = owner.control("community-configure", {"enabled": False})
        assert state["last_error"] is None
    finally:
        owner.close()
