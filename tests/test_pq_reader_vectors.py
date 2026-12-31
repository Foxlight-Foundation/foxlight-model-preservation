"""Exercise Sovereign's public readers directly against the Draft 0.2 wire data."""

import base64
import json
from pathlib import Path

import jsonschema
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey
from pydantic import ValidationError

from foxlight_model_preservation.models import (
    TRUST_V2,
    PreservationError,
    SignatureMinimums,
    TrustProfile,
)
from foxlight_model_preservation.pmf import sign_pmf_manifest, verify_pmf_manifest
from foxlight_model_preservation.signing import (
    SigningKey,
    encode_record,
    load_trust,
    public_record,
)
from foxlight_model_preservation.verifier import (
    DerivationReceipt,
    PublisherRelease,
    RuntimeTrustPolicy,
    load_runtime_policy,
    serialize_receipt,
    sign_derivation_receipt,
    sign_publisher_release,
    verify_for_runtime,
)

ROOT = Path(__file__).resolve().parents[1]
VECTORS = json.loads((ROOT / "docs/rfcs/vectors/pq/pmf-pq-v0.2.json").read_bytes())
SCHEMAS = ROOT / "docs/schemas/proposed"


@pytest.mark.parametrize("case", VECTORS["cases"], ids=lambda case: case["name"])
def test_sovereign_reads_rfc_vectors(case: dict[str, str]) -> None:
    """Apply the independent trust profile and pinned PMF identity to each case."""
    profile = json.dumps(VECTORS["profiles"][case["profile"]]).encode()
    envelope = json.dumps(VECTORS["envelopes"][case["envelope"]]).encode()
    identity = VECTORS["manifest_id"]
    if case["profile"] in {"hybrid_zero_minimum_v2", "hybrid_revoked_ml_dsa_v2"}:
        # Both profiles are unsatisfiable before the reader sees an envelope.
        assert case["expect"] == "reject"
        with pytest.raises(ValidationError):
            load_trust(profile)
        return

    trust = load_trust(profile)
    if case["expect"] == "reject":
        with pytest.raises((PreservationError, ValidationError)):
            verify_pmf_manifest(envelope, trust, identity)
    else:
        assert case["expect"] == "accept"
        manifest = verify_pmf_manifest(envelope, trust, identity)
        assert encode_record(manifest) == base64.b64decode(
            VECTORS["envelopes"]["legacy"]["payload"]
        )


def _authority() -> tuple[tuple[SigningKey, ...], TrustProfile]:
    keys = (Ed25519PrivateKey.generate(), MLDSA65PrivateKey.generate())
    trust = TrustProfile(
        schema_version=TRUST_V2,
        keys=tuple(public_record(key) for key in keys),
        threshold=2,
        minimum_signatures=SignatureMinimums.model_validate(
            {"ed25519": 1, "ml-dsa-65": 1}
        ),
        as_of="fixture",
    )
    return keys, trust


def test_fresh_pmf_records_match_draft_schemas() -> None:
    """Re-sign the public PMF and round-trip both fresh wire records."""
    identity = VECTORS["manifest_id"]
    original = verify_pmf_manifest(
        json.dumps(VECTORS["envelopes"]["legacy"]).encode(),
        load_trust(json.dumps(VECTORS["profiles"]["legacy_v1"]).encode()),
        identity,
    )
    keys, trust = _authority()
    fresh_id, envelope = sign_pmf_manifest(original, keys)
    assert fresh_id == identity
    profile = encode_record(trust)
    for schema, record in (("EnvelopeV2", envelope), ("TrustProfileV2", profile)):
        draft = json.loads((SCHEMAS / f"{schema}.json").read_bytes())
        jsonschema.validate(json.loads(record), draft)
    assert verify_pmf_manifest(envelope, load_trust(profile), identity) == original


def test_fresh_verified_weights_records_match_draft_schema(tmp_path: Path) -> None:
    """Check both authorities, the emitted runtime policy and a real admission."""
    draft = json.loads((SCHEMAS / "VerifiedWeightsV2.json").read_bytes())
    vector = json.loads(
        (ROOT / "examples/conformance/verified-weights-v1.json").read_bytes()
    )
    release = PublisherRelease.model_validate_json(
        json.dumps(vector["release"]["payload"])
    )
    derived = vector["derivation"]
    receipt = DerivationReceipt.model_validate_json(json.dumps(derived["payload"]))
    publisher_keys, publisher = _authority()
    converter_keys, converter = _authority()
    parent_id, parent = sign_publisher_release(release, publisher_keys)
    identity, envelope = sign_derivation_receipt(receipt, converter_keys)
    assert parent_id == vector["release"]["manifest_id"]
    assert identity == derived["manifest_id"]
    policy = RuntimeTrustPolicy(
        publisher_roots={release.publisher_id: publisher},
        converter_roots={receipt.converter_id: converter},
    )
    wire_policy = encode_record(policy)
    jsonschema.validate(json.loads(wire_policy), draft)
    for signed in (parent, envelope):
        record = json.loads(signed)
        jsonschema.validate(record, draft)
        jsonschema.validate(json.loads(base64.b64decode(record["payload"])), draft)
    for path, data in derived["files_base64"].items():
        (tmp_path / path).write_bytes(base64.b64decode(data))
    decision = verify_for_runtime(
        tmp_path,
        load_runtime_policy(wire_policy),
        envelope_bytes=envelope,
        parent_envelopes=(parent,),
        expected_manifest_id=identity,
    )
    assert decision.allowed and decision.decision == "allow"
    jsonschema.validate(serialize_receipt(decision), draft)
