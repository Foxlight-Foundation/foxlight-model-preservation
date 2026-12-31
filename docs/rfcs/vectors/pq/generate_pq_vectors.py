#!/usr/bin/env python3
"""Regenerate the proposed post-quantum DSSE test vector (``pmf-pq-v0.2.json``).

The vector reuses the payload and the original Ed25519 signature of the PMF
Draft 0.1 conformance example, so its manifest ID is unchanged: adding an
ML-DSA-65 signature re-attests an existing capture. The ML-DSA-65 test keys
come from fixed, published seeds. They are test keys only; never enroll them.

ML-DSA signing is randomized, so regenerating produces different signature
bytes with the same verification results. Run ``verify_pq_vectors.py`` after
regenerating.
"""

from __future__ import annotations

import base64
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from verify_pq_vectors import ML_DSA_CONTEXT, key_id, pae  # noqa: E402

ROOT = HERE.parents[3]
SOURCE = ROOT / "examples" / "conformance" / "pmf-v0.1.json"
OUTPUT = HERE / "pmf-pq-v0.2.json"
SEED_A = hashlib.sha256(
    b"PMF post-quantum test key A. Test only, never trust."
).digest()
SEED_B = hashlib.sha256(
    b"PMF post-quantum test key B. Test only, never trust."
).digest()


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _ml_entry(key: MLDSA65PrivateKey, message: bytes, context: bytes) -> dict[str, str]:
    public = key.public_key().public_bytes_raw()
    return {
        "keyid": key_id("ml-dsa-65", public),
        "alg": "ml-dsa-65",
        "sig": _b64(key.sign(message, context)),
    }


def build() -> dict[str, Any]:
    """Build the complete vector document."""
    source = json.loads(SOURCE.read_bytes())
    original = json.loads(base64.b64decode(source["envelope_base64"]))
    payload_type: str = original["payloadType"]
    payload = base64.b64decode(original["payload"])
    manifest_id: str = source["manifest_id"]
    if hashlib.sha256(payload).hexdigest() != manifest_id:
        raise ValueError("source manifest ID mismatch")

    ed_entry: dict[str, str] = original["signatures"][0]
    ed_key: dict[str, str] = source["trust"]["keys"][0]
    key_a = MLDSA65PrivateKey.from_seed_bytes(SEED_A)
    key_b = MLDSA65PrivateKey.from_seed_bytes(SEED_B)
    public_a = key_a.public_key().public_bytes_raw()
    public_b = key_b.public_key().public_bytes_raw()
    ml_key_a = {"key_id": key_id("ml-dsa-65", public_a), "public_key": _b64(public_a)}
    ml_key_b = {"key_id": key_id("ml-dsa-65", public_b), "public_key": _b64(public_b)}

    message = pae(payload_type, payload)
    ml_a = _ml_entry(key_a, message, ML_DSA_CONTEXT)
    no_alg = {"keyid": ml_a["keyid"], "sig": ml_a["sig"]}
    unknown = {
        "keyid": "slh-dsa-shake-128s:" + hashlib.sha256(b"unknown").hexdigest(),
        "alg": "slh-dsa-shake-128s",
        "sig": _b64(hashlib.sha256(b"not a signature").digest() * 4),
    }
    other_type = pae("application/vnd.pmf.publisher-release.v1+json", payload)
    tampered = payload.replace(b'"', b"'", 1)

    def envelope(
        signatures: list[dict[str, str]], body: bytes = payload
    ) -> dict[str, Any]:
        return {
            "payloadType": payload_type,
            "payload": _b64(body),
            "signatures": signatures,
        }

    def trust_v2(
        keys: list[dict[str, str]],
        threshold: int,
        minimums: dict[str, int] | None = None,
        revoked: list[str] | None = None,
    ) -> dict[str, Any]:
        profile: dict[str, Any] = {
            "schema_version": "foxlight.model-preservation.trust.v2",
            "keys": keys,
            "threshold": threshold,
            "revoked_keys": revoked or [],
            "as_of": "2026-12-31T00:00:00Z",
        }
        if minimums is not None:
            profile["minimum_signatures"] = minimums
        return profile

    hybrid_minimums = {"ed25519": 1, "ml-dsa-65": 1}
    envelopes = {
        "legacy": original,
        "hybrid": envelope([ed_entry, ml_a]),
        "ml_only": envelope([ml_a]),
        "hybrid_with_unknown_algorithm": envelope([ed_entry, unknown, ml_a]),
        "hybrid_wrong_context": envelope([ed_entry, _ml_entry(key_a, message, b"")]),
        "hybrid_wrong_payload_type": envelope(
            [ed_entry, _ml_entry(key_a, other_type, ML_DSA_CONTEXT)]
        ),
        "hybrid_duplicate_ml_dsa": envelope([ed_entry, ml_a, ml_a]),
        "hybrid_missing_alg": envelope([ed_entry, no_alg]),
        "hybrid_explicit_ed25519_alg": envelope([{**ed_entry, "alg": "ed25519"}, ml_a]),
        "hybrid_tampered_payload": envelope([ed_entry, ml_a], tampered),
    }
    profiles = {
        "legacy_v1": source["trust"],
        "ed25519_v2": trust_v2([ed_key], 1),
        "ml_dsa_v2": trust_v2([ml_key_a], 1),
        "hybrid_v2": trust_v2([ed_key, ml_key_a], 2, hybrid_minimums),
        "hybrid_minimums_threshold_1_v2": trust_v2(
            [ed_key, ml_key_a], 1, hybrid_minimums
        ),
        "hybrid_zero_minimum_v2": trust_v2(
            [ed_key, ml_key_a], 1, {"ed25519": 1, "ml-dsa-65": 0}
        ),
        "hybrid_two_ml_dsa_v2": trust_v2(
            [ed_key, ml_key_a, ml_key_b], 3, {"ed25519": 1, "ml-dsa-65": 2}
        ),
        "hybrid_revoked_ml_dsa_v2": trust_v2(
            [ed_key, ml_key_a], 2, hybrid_minimums, [ml_key_a["key_id"]]
        ),
    }
    cases = [
        ("legacy_envelope_legacy_profile", "legacy", "legacy_v1", "accept"),
        ("legacy_envelope_ed25519_v2_profile", "legacy", "ed25519_v2", "accept"),
        ("hybrid_envelope_legacy_profile", "hybrid", "legacy_v1", "accept"),
        ("hybrid_envelope_hybrid_profile", "hybrid", "hybrid_v2", "accept"),
        ("missing_ml_dsa_under_hybrid_profile", "legacy", "hybrid_v2", "reject"),
        ("missing_ed25519_under_hybrid_profile", "ml_only", "hybrid_v2", "reject"),
        (
            "minimum_rejects_even_when_threshold_is_met",
            "legacy",
            "hybrid_minimums_threshold_1_v2",
            "reject",
        ),
        ("ml_dsa_only_profile", "ml_only", "ml_dsa_v2", "accept"),
        (
            "unknown_algorithm_is_ignored",
            "hybrid_with_unknown_algorithm",
            "hybrid_v2",
            "accept",
        ),
        ("ml_dsa_wrong_context", "hybrid_wrong_context", "hybrid_v2", "reject"),
        (
            "ml_dsa_wrong_payload_type",
            "hybrid_wrong_payload_type",
            "hybrid_v2",
            "reject",
        ),
        (
            "duplicate_key_counts_once",
            "hybrid_duplicate_ml_dsa",
            "hybrid_two_ml_dsa_v2",
            "reject",
        ),
        ("revoked_ml_dsa_key", "hybrid", "hybrid_revoked_ml_dsa_v2", "reject"),
        ("ml_dsa_entry_without_alg", "hybrid_missing_alg", "hybrid_v2", "reject"),
        ("tampered_payload", "hybrid_tampered_payload", "hybrid_v2", "reject"),
        (
            "explicit_ed25519_alg",
            "hybrid_explicit_ed25519_alg",
            "hybrid_v2",
            "reject",
        ),
        ("zero_minimum", "hybrid", "hybrid_zero_minimum_v2", "reject"),
    ]
    return {
        "description": (
            "Proposed algorithm-agile DSSE signatures (RFC-002 Draft 0.2 section 4). "
            "Test keys only: never enroll them."
        ),
        "payload_type": payload_type,
        "manifest_id": manifest_id,
        "ml_dsa_context": ML_DSA_CONTEXT.decode("ascii"),
        "test_keys": {
            "ed25519": ed_key,
            "ml_dsa_65_a": {**ml_key_a, "seed_hex": SEED_A.hex()},
            "ml_dsa_65_b": {**ml_key_b, "seed_hex": SEED_B.hex()},
        },
        "envelopes": envelopes,
        "profiles": profiles,
        "cases": [
            {"name": name, "envelope": env, "profile": prof, "expect": expect}
            for name, env, prof, expect in cases
        ],
    }


def main() -> int:
    """Write the vector file next to this script."""
    OUTPUT.write_text(
        json.dumps(build(), indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"wrote {OUTPUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
