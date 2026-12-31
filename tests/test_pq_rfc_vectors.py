"""Check the proposed post-quantum DSSE vectors and schemas (RFC-002 Draft 0.2)."""

from __future__ import annotations

import base64
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any, cast

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[1]
VECTOR_DIR = ROOT / "docs" / "rfcs" / "vectors" / "pq"
VECTORS_PATH = VECTOR_DIR / "pmf-pq-v0.2.json"
SCHEMA_DIR = ROOT / "docs" / "schemas" / "proposed"


def _load(name: str) -> ModuleType:
    sys.path.insert(0, str(VECTOR_DIR))
    try:
        spec = importlib.util.spec_from_file_location(name, VECTOR_DIR / f"{name}.py")
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(str(VECTOR_DIR))


def _vectors() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(VECTORS_PATH.read_bytes()))


def test_every_case_matches_its_expected_result() -> None:
    """The reference verifier reproduces every expected accept and reject."""
    results = _load("verify_pq_vectors").verify_vectors_file(VECTORS_PATH)
    expected = {case["name"]: case["expect"] for case in _vectors()["cases"]}
    assert set(results) == set(expected)
    for name, observed in results.items():
        assert observed.startswith(expected[name]), name


def test_missing_post_quantum_signature_fails_under_hybrid_policy() -> None:
    """An Ed25519-only capture cannot satisfy a profile that requires both."""
    results = _load("verify_pq_vectors").verify_vectors_file(VECTORS_PATH)
    assert results["missing_ml_dsa_under_hybrid_profile"].startswith("reject")
    assert results["minimum_rejects_even_when_threshold_is_met"] == (
        "reject: ml-dsa-65 minimum not met"
    )


def test_re_attestation_keeps_the_manifest_id_and_original_signature() -> None:
    """Adding ML-DSA-65 reuses the Draft 0.1 payload and its Ed25519 signature."""
    data = _vectors()
    source = json.loads((ROOT / "examples/conformance/pmf-v0.1.json").read_bytes())
    original = json.loads(base64.b64decode(source["envelope_base64"]))
    hybrid = data["envelopes"]["hybrid"]
    assert data["manifest_id"] == source["manifest_id"]
    assert hybrid["payload"] == original["payload"]
    assert hybrid["signatures"][0] == original["signatures"][0]


def test_envelopes_and_profiles_match_the_proposed_schemas() -> None:
    """Every vector envelope and v2 profile validates against its proposed schema."""
    data = _vectors()
    envelope_schema = json.loads((SCHEMA_DIR / "EnvelopeV2.json").read_bytes())
    trust_schema = json.loads((SCHEMA_DIR / "TrustProfileV2.json").read_bytes())
    for name, envelope in data["envelopes"].items():
        if name in ("hybrid_missing_alg", "hybrid_explicit_ed25519_alg"):
            with pytest.raises(jsonschema.ValidationError):
                jsonschema.validate(envelope, envelope_schema)
        else:
            jsonschema.validate(envelope, envelope_schema)
    for name, profile in data["profiles"].items():
        if name == "hybrid_zero_minimum_v2":
            with pytest.raises(jsonschema.ValidationError):
                jsonschema.validate(profile, trust_schema)
        elif profile["schema_version"].endswith(".v2"):
            jsonschema.validate(profile, trust_schema)


def test_draft_0_1_envelope_schema_rejects_hybrid_envelopes() -> None:
    """Released Draft 0.1 readers refuse ML-DSA entries, so readers ship first."""
    legacy_schema = json.loads((ROOT / "docs/schemas/Envelope.json").read_bytes())
    data = _vectors()
    jsonschema.validate(data["envelopes"]["legacy"], legacy_schema)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(data["envelopes"]["hybrid"], legacy_schema)


def test_test_keys_derive_from_their_published_seeds() -> None:
    """The ML-DSA-65 test keys are reproducible from the seeds in the vector."""
    from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey

    verifier = _load("verify_pq_vectors")
    for name in ("ml_dsa_65_a", "ml_dsa_65_b"):
        entry = _vectors()["test_keys"][name]
        key = MLDSA65PrivateKey.from_seed_bytes(bytes.fromhex(entry["seed_hex"]))
        public = key.public_key().public_bytes_raw()
        assert base64.b64encode(public).decode("ascii") == entry["public_key"]
        assert verifier.key_id("ml-dsa-65", public) == entry["key_id"]


def test_proposed_verified_weights_schema_accepts_hybrid_policy_roots() -> None:
    """RFC-003 Draft 0.2 policies hold trust.v2 roots; the v1 schema refuses them."""
    proposed = json.loads((SCHEMA_DIR / "VerifiedWeightsV2.json").read_bytes())
    released = json.loads((ROOT / "docs/schemas/VerifiedWeightsV1.json").read_bytes())
    jsonschema.Draft202012Validator.check_schema(proposed)
    vector = json.loads(
        (ROOT / "examples/conformance/verified-weights-v1.json").read_bytes()
    )
    policy = cast(dict[str, Any], vector["policy"])
    hybrid = _vectors()["profiles"]["hybrid_v2"]
    hybrid_policy = {
        **policy,
        "publisher_roots": dict.fromkeys(policy["publisher_roots"], hybrid),
    }

    def policy_schema(document: dict[str, Any]) -> dict[str, Any]:
        return {"$defs": document["$defs"], "$ref": "#/$defs/RuntimeTrustPolicy"}

    jsonschema.validate(policy, policy_schema(proposed))
    jsonschema.validate(hybrid_policy, policy_schema(proposed))
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(hybrid_policy, policy_schema(released))
