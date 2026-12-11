"""Tests for local-only impact counters and passive scarcity cues."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from foxlight_model_preservation.local_host.impact import (
    build_impact_summary,
    scarcity_info,
)
from foxlight_model_preservation.local_host.owner import LocalOwner


@dataclass(frozen=True)
class _FakeCopy:
    copy_id: str
    manifest_id: str
    size_bytes: int


def test_scarcity_tiers_are_honest_and_never_say_seeding() -> None:
    local_only = scarcity_info(0, 0, sharing_locally=False)
    assert local_only["tier"] == "local_only"
    assert local_only["copies_seen"] == 0
    assert "seeding" not in str(local_only["label"]).lower()

    local_shared = scarcity_info(0, 0, sharing_locally=True)
    assert local_shared["tier"] == "local_only"
    assert "sharing" in str(local_shared["label"]).lower()

    rare = scarcity_info(1, 1)
    assert rare["tier"] == "rare"
    assert rare["copies_seen"] == 2
    assert "Rare" in str(rare["label"])

    mid = scarcity_info(3, 2)
    assert mid["tier"] == "needs_copies"
    assert mid["copies_seen"] == 5

    healthy = scarcity_info(6, 5)
    assert healthy["tier"] == "well_mirrored"
    assert healthy["copies_seen"] == 11


def test_build_impact_summary_aggregates_bytes_scarcity_and_sharing() -> None:
    m_rare = "a" * 64
    m_healthy = "b" * 64
    m_pub = "c" * 64
    copies = [
        _FakeCopy("1" * 64, m_rare, 4_000_000_000),
        _FakeCopy("2" * 64, m_healthy, 8_000_000_000),
    ]
    summary = build_impact_summary(
        copies,
        community_copies=[
            {
                "copy_id": "1" * 64,
                "status": "sharing",
                "public_manifest_id": m_pub,
            },
            {
                "copy_id": "2" * 64,
                "status": "eligible",
            },
        ],
        held_rows=[
            {"manifest": m_pub, "mirror_count": 1, "computers": 0},
            {"manifest": m_healthy, "mirror_count": 7, "computers": 5},
        ],
        uploaded_today_bytes=123_456,
        uploaded_this_month_bytes=9_876_543,
        sharing_running=True,
        pirate_face_sharing_count=1,
    )
    assert summary["saved_copies"] == 2
    assert summary["saved_bytes"] == 12_000_000_000
    assert summary["sharing_copies"] == 1
    assert summary["rare_saved_copies"] == 1
    assert summary["uploaded_today_bytes"] == 123_456
    assert summary["uploaded_this_month_bytes"] == 9_876_543
    assert summary["sharing_running"] is True
    assert summary["pirate_face_sharing_count"] == 1
    assert summary["checked_models"] == 2

    by_copy = summary["by_copy"]
    assert isinstance(by_copy, dict)
    assert by_copy["1" * 64]["tier"] == "rare"
    assert by_copy["1" * 64]["sharing_locally"] is True
    assert by_copy["2" * 64]["tier"] == "well_mirrored"
    assert by_copy["2" * 64]["copies_seen"] == 12


def test_local_owner_impact_read_runs_offline(tmp_path: Path) -> None:
    owner = LocalOwner(tmp_path / "home")
    try:
        impact = owner.control("impact-read", {})
        assert impact["saved_copies"] == 0
        assert impact["saved_bytes"] == 0
        assert impact["rare_saved_copies"] == 0
        assert impact["uploaded_today_bytes"] == 0
        assert impact["uploaded_this_month_bytes"] == 0
        assert isinstance(impact["by_copy"], dict)
    finally:
        owner.close()


def test_impact_never_combines_channel_highs_from_different_manifest_ids():
    copy = _FakeCopy("a" * 64, "b" * 64, 100)
    other = "c" * 64
    summary = build_impact_summary(
        [copy],
        community_copies=[{"copy_id": copy.copy_id, "public_manifest_id": other}],
        held_rows=[
            {"manifest": copy.manifest_id, "mirror_count": 2, "computers": 0},
            {"manifest": other, "mirror_count": 0, "computers": 1},
        ],
    )
    assert summary["by_copy"][copy.copy_id]["copies_seen"] == 2
    assert summary["rare_saved_copies"] == 1
