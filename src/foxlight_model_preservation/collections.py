"""Decentralized signed model collections and budget-aware preservation planner.

A collection is a small DSSE-signed JSON document published by any Ed25519 key
(Foxlight Foundation, a research lab, a community group, or any individual)
listing exact model manifest IDs, sizes, tags, and rationales. Subscribing to
a collection only curates candidates; every model still undergoes Sovereign's
exact manifest ID and origin verification rules before being saved or shared.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Literal, cast

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydantic import Field, JsonValue, ValidationError, model_validator

from .models import MAX_METADATA_BYTES, PreservationError, Record, TrustProfile
from .signing import (
    Envelope,
    canonical_bytes,
    decode_base64,
    digest,
    encode_record,
    sign_record,
    strict_json,
    verify_payload,
)

COLLECTION_SCHEMA = "foxlight.model-preservation.collection.v1"
COLLECTION_TYPE = "application/vnd.foxlight.model-preservation.collection.v1+json"
MAX_COLLECTION_ENTRIES = 500
BudgetStrategy = Literal["rarest_first", "compact_first", "listed_order"]


class CollectionEntry(Record):
    """One exact model candidate in a signed preservation collection."""

    manifest_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    name: str = Field(min_length=1, max_length=200)
    total_bytes: int = Field(ge=1, le=2**53 - 1)
    format: str = Field(default="weights", min_length=1, max_length=40)
    repository: str | None = Field(default=None, min_length=1, max_length=200)
    revision: str | None = Field(default=None, pattern=r"^[0-9a-f]{40}$")
    licence: str | None = Field(default=None, min_length=1, max_length=120)
    tags: tuple[str, ...] = Field(default=(), max_length=16)
    rationale: str = Field(default="", max_length=500)
    mirror_hints: tuple[str, ...] = Field(default=(), max_length=16)
    pirateface_hint: str | None = Field(default=None, min_length=1, max_length=200)


class CollectionManifest(Record):
    """Signed decentralized list of open models recommended for safekeeping."""

    schema_version: Literal["foxlight.model-preservation.collection.v1"] = (
        COLLECTION_SCHEMA
    )
    collection_id: str = Field(pattern=r"^[a-z0-9][a-z0-9._-]{1,95}$")
    title: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=1000)
    curator: str = Field(min_length=1, max_length=160)
    issued_at: str = Field(min_length=10, max_length=64)
    entries: tuple[CollectionEntry, ...] = Field(
        min_length=1, max_length=MAX_COLLECTION_ENTRIES
    )

    @model_validator(mode="after")
    def unique_manifests(self) -> CollectionManifest:
        seen: set[str] = set()
        for entry in self.entries:
            if entry.manifest_id in seen:
                raise ValueError(
                    f"duplicate manifest_id in collection: {entry.manifest_id}"
                )
            seen.add(entry.manifest_id)
        return self


def sign_collection(
    collection: CollectionManifest, keys: tuple[Ed25519PrivateKey, ...]
) -> tuple[str, bytes]:
    """Sign a canonical collection manifest in its own explicit DSSE domain.

    Returns ``(payload_sha256, encoded_envelope_bytes)``.
    """
    if not keys:
        raise PreservationError("collection_signing_key_required")
    payload_bytes = encode_record(collection)
    payload_digest = digest(payload_bytes)
    envelope = sign_record(collection, keys, COLLECTION_TYPE)
    encoded = encode_record(envelope)
    if len(encoded) > MAX_METADATA_BYTES:
        raise PreservationError("collection_metadata_too_large")
    return payload_digest, encoded


def verify_collection(
    envelope_bytes: bytes,
    trust: TrustProfile,
    *,
    expected_digest: str | None = None,
) -> tuple[str, CollectionManifest]:
    """Authenticate a signed collection against an independently supplied trust profile.

    Rejects tampered payloads, untrusted or revoked keys, unmet thresholds,
    non-canonical JSON, and wrong DSSE payload domains.
    """
    if len(envelope_bytes) > MAX_METADATA_BYTES:
        raise PreservationError("collection_metadata_too_large")
    try:
        envelope = Envelope.model_validate_json(
            canonical_bytes(strict_json(envelope_bytes))
        )
    except ValidationError as exc:
        raise PreservationError("collection_invalid") from exc
    if envelope.payloadType != COLLECTION_TYPE:
        raise PreservationError("unsupported signed payload type")
    raw_payload = decode_base64(envelope.payload)
    actual_digest = digest(raw_payload)
    target_digest = expected_digest if expected_digest is not None else actual_digest
    verified_payload = verify_payload(
        envelope_bytes, trust, target_digest, COLLECTION_TYPE
    )
    try:
        manifest = CollectionManifest.model_validate_json(verified_payload)
    except ValidationError as exc:
        raise PreservationError("collection_invalid") from exc
    return actual_digest, manifest


def plan_collection_budget(
    collection: CollectionManifest,
    *,
    budget_bytes: int,
    strategy: BudgetStrategy = "rarest_first",
    saved_manifests: Iterable[str] = (),
    copies_seen_by_manifest: Mapping[str, int] | None = None,
    max_single_model_bytes: int | None = None,
) -> dict[str, JsonValue]:
    """Select collection candidates that fit strictly within ``budget_bytes``.

    Never evicts already-saved copies. Skips manifests already safeguarded in
    the local Library and prioritizes remaining candidates by ``strategy``:

    - ``rarest_first``: fewest observed copies across checked sources first,
      breaking ties by smallest size.
    - ``compact_first``: smallest models first to maximize model coverage.
    - ``listed_order``: curator's declared order.
    """
    if budget_bytes < 0:
        raise PreservationError("invalid_control")
    if strategy not in {"rarest_first", "compact_first", "listed_order"}:
        raise PreservationError("invalid_control")

    saved_set = {m.lower() for m in saved_manifests}
    seen_map = {
        k.lower(): max(0, int(v)) for k, v in (copies_seen_by_manifest or {}).items()
    }

    already_saved: list[dict[str, JsonValue]] = []
    candidates: list[tuple[int, CollectionEntry]] = []
    skipped_too_large: list[dict[str, JsonValue]] = []

    for index, entry in enumerate(collection.entries):
        if entry.manifest_id in saved_set:
            already_saved.append(
                {
                    "manifest_id": entry.manifest_id,
                    "name": entry.name,
                    "total_bytes": entry.total_bytes,
                }
            )
            continue
        if (
            max_single_model_bytes is not None
            and entry.total_bytes > max_single_model_bytes
        ):
            skipped_too_large.append(
                {
                    "manifest_id": entry.manifest_id,
                    "name": entry.name,
                    "total_bytes": entry.total_bytes,
                    "reason": "exceeds_single_model_limit",
                }
            )
            continue
        candidates.append((index, entry))

    if strategy == "rarest_first":
        candidates.sort(
            key=lambda pair: (
                seen_map.get(pair[1].manifest_id, 0),
                pair[1].total_bytes,
                pair[0],
            )
        )
    elif strategy == "compact_first":
        candidates.sort(key=lambda pair: (pair[1].total_bytes, pair[0]))

    selected: list[dict[str, JsonValue]] = []
    skipped_over_budget: list[dict[str, JsonValue]] = []
    used_bytes = 0

    for _index, entry in candidates:
        if used_bytes + entry.total_bytes <= budget_bytes:
            used_bytes += entry.total_bytes
            selected.append(
                {
                    "manifest_id": entry.manifest_id,
                    "name": entry.name,
                    "total_bytes": entry.total_bytes,
                    "format": entry.format,
                    "repository": entry.repository,
                    "revision": entry.revision,
                    "licence": entry.licence,
                    "tags": list(entry.tags),
                    "rationale": entry.rationale,
                    "copies_seen": seen_map.get(entry.manifest_id, 0),
                }
            )
        else:
            skipped_over_budget.append(
                {
                    "manifest_id": entry.manifest_id,
                    "name": entry.name,
                    "total_bytes": entry.total_bytes,
                    "reason": "exceeds_remaining_budget",
                }
            )

    return {
        "collection_id": collection.collection_id,
        "title": collection.title,
        "curator": collection.curator,
        "strategy": strategy,
        "budget_bytes": budget_bytes,
        "planned_bytes": used_bytes,
        "remaining_budget_bytes": budget_bytes - used_bytes,
        "selected": cast(list[JsonValue], selected),
        "already_saved": cast(list[JsonValue], already_saved),
        "skipped": cast(list[JsonValue], skipped_too_large + skipped_over_budget),
        "trust_note": (
            "Collection lists curate candidates only. Every selected model still "
            "verifies against its exact manifest ID and origin rules before saving."
        ),
    }
