"""Local-only impact counters and passive scarcity cues across checked sources.

Computes verified bytes safeguarded, local sharing totals, and honest copy-count
scarcity badges strictly from local state and cached mirror/peer listings.
Never makes network requests, never phones home, and never claims global
omniscience.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Protocol, cast

from pydantic import JsonValue


class CopyRecord(Protocol):
    """Minimal copy metadata needed for local impact and scarcity calculations."""

    @property
    def copy_id(self) -> str: ...

    @property
    def manifest_id(self) -> str: ...

    @property
    def size_bytes(self) -> int: ...


def scarcity_info(
    mirror_count: int,
    computer_count: int,
    *,
    sharing_locally: bool = False,
) -> dict[str, JsonValue]:
    """Classify observed copy scarcity across checked sources with honest labels."""
    mirrors = max(0, int(mirror_count))
    computers = max(0, int(computer_count))
    copies_seen = mirrors + computers
    if copies_seen == 0:
        tier = "local_only"
        label = (
            "Only copy seen · you're sharing it"
            if sharing_locally
            else "Only copy seen"
        )
    elif copies_seen <= 2:
        tier = "rare"
        noun = "copy" if copies_seen == 1 else "copies"
        label = f"Rare · {copies_seen} {noun} seen"
    elif copies_seen <= 9:
        tier = "needs_copies"
        label = f"{copies_seen} copies seen"
    else:
        tier = "well_mirrored"
        label = f"Well mirrored · {copies_seen} copies seen"
    return {
        "tier": tier,
        "label": label,
        "copies_seen": copies_seen,
        "mirror_count": mirrors,
        "computer_count": computers,
        "sharing_locally": sharing_locally,
        "scope_note": "Observed across checked sources on this device.",
    }


def build_impact_summary(
    copies: Sequence[CopyRecord],
    *,
    community_copies: Iterable[Mapping[str, JsonValue]],
    held_rows: Iterable[Mapping[str, JsonValue]],
    uploaded_today_bytes: int = 0,
    uploaded_this_month_bytes: int = 0,
    sharing_running: bool = False,
    pirate_face_sharing_count: int = 0,
) -> dict[str, JsonValue]:
    """Build local-only impact totals and per-copy scarcity badges."""
    held_counts: dict[str, tuple[int, int]] = {}
    checked_models = 0
    for row in held_rows:
        manifest = row.get("manifest")
        if not isinstance(manifest, str):
            continue
        checked_models += 1
        m_count = row.get("mirror_count")
        c_count = row.get("computers")
        mirrors = int(m_count) if isinstance(m_count, int) else 0
        computers = int(c_count) if isinstance(c_count, int) else 0
        held_counts[manifest] = max(
            held_counts.get(manifest, (0, 0)), (mirrors, computers), key=sum
        )

    sharing_by_copy: dict[str, tuple[bool, str | None]] = {}
    for row in community_copies:
        cid = row.get("copy_id")
        if not isinstance(cid, str):
            continue
        is_sharing = row.get("status") == "sharing"
        pub = row.get("public_manifest_id")
        sharing_by_copy[cid] = (is_sharing, pub if isinstance(pub, str) else None)

    by_copy: dict[str, JsonValue] = {}
    rare_saved = 0
    sharing_count = 0
    saved_bytes = 0

    for copy in copies:
        saved_bytes += max(0, int(copy.size_bytes))
        is_sharing, pub_manifest = sharing_by_copy.get(copy.copy_id, (False, None))
        if is_sharing:
            sharing_count += 1
        private_m, private_c = held_counts.get(copy.manifest_id, (0, 0))
        pub_m, pub_c = held_counts.get(pub_manifest, (0, 0)) if pub_manifest else (0, 0)
        # Keep one observation intact. A private and a public manifest can
        # describe the same files and be reported by the same mirror.
        mirrors, computers = max((private_m, private_c), (pub_m, pub_c), key=sum)
        info = scarcity_info(mirrors, computers, sharing_locally=is_sharing)
        if info["tier"] in {"local_only", "rare"}:
            rare_saved += 1
        by_copy[copy.copy_id] = info

    return {
        "saved_copies": len(copies),
        "saved_bytes": saved_bytes,
        "sharing_copies": sharing_count,
        "rare_saved_copies": rare_saved,
        "uploaded_today_bytes": max(0, int(uploaded_today_bytes)),
        "uploaded_this_month_bytes": max(0, int(uploaded_this_month_bytes)),
        "sharing_running": sharing_running,
        "pirate_face_sharing_count": max(0, int(pirate_face_sharing_count)),
        "checked_models": checked_models,
        "scope_note": (
            "Measured locally on this device and across checked community sources. "
            "No usage data is ever sent to Foxlight."
        ),
        "by_copy": cast(JsonValue, by_copy),
    }
