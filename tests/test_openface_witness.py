"""Independent upstream Go vectors and negative witness-authority checks."""

import copy
import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from foxlight_model_preservation.models import PreservationError
from foxlight_model_preservation.openface_witness import (
    WitnessPolicy,
    verify_witnesses,
    witness_digest,
)


@pytest.fixture
def vector():
    return json.loads(
        (Path(__file__).parent / "vectors/openface-witness.json").read_bytes()
    )


def encode(value):
    return json.dumps(value, ensure_ascii=False).encode()


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_original_go_digest_and_signatures_without_automatic_trust(vector, version):
    document = encode(vector[version])
    assert witness_digest(document).hex() == vector["manifest_digest"]
    report = verify_witnesses(document)
    assert report["valid_key_count"] == 1
    assert report["enrolled_key_count"] == 0
    assert report["status"] == "unenrolled"
    assert report["publisher_authority"] is report["execution_authority"] is False
    policy = WitnessPolicy((vector["public_key_hex"],), threshold=1)
    trusted = verify_witnesses(document, policy)
    assert trusted["status"] == "enrolled"
    witness = trusted["witnesses"][0]
    assert witness["label_bound"] is (version == "v2")
    assert witness["label"] == (
        "fixture-witness" if version == "v2" else witness["fingerprint"]
    )
    assert witness["signed_at"] == ("2026-12-12T23:00:00Z" if version == "v2" else None)


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_mutating_signed_file_content_is_rejected(vector, version):
    model = vector[version]
    model["files"][0]["sha256"] = "a" * 64
    with pytest.raises(PreservationError, match="openface_witness_invalid"):
        verify_witnesses(encode(model))


def test_editorial_updates_do_not_authenticate_new_editorial_claims(vector):
    model = vector["v2"]
    model["summary"], model["tier"] = "different editorial claim", 123
    assert witness_digest(encode(model)).hex() == vector["manifest_digest"]
    assert verify_witnesses(encode(model))["valid_key_count"] == 1


def test_legacy_label_and_date_are_never_displayed_as_authenticated(vector):
    model = vector["v1"]
    model["attestations"][0].update(
        witness_id="arbitrary publisher name", signed_at="2000-01-01T00:00:00Z"
    )
    witness = verify_witnesses(encode(model))["witnesses"][0]
    assert witness["label"].startswith("ed25519:")
    assert witness["signed_at"] is None
    assert witness["label_bound"] is False


@pytest.mark.parametrize(
    "field,value",
    [
        ("witness_id", "another witness"),
        ("signed_at", "2000-01-01T00:00:00Z"),
        ("signature_v2_hex", "ab" * 64),
    ],
)
def test_present_bad_v2_never_falls_back_to_legacy(vector, field, value):
    model = vector["v2"]
    model["attestations"][0][field] = value
    with pytest.raises(PreservationError, match="openface_witness_invalid"):
        verify_witnesses(encode(model))


def test_v2_authenticates_the_utc_second_only(vector):
    model = vector["v2"]
    model["attestations"][0]["signed_at"] = "2026-12-12T23:00:00.999999999Z"
    witness = verify_witnesses(encode(model))["witnesses"][0]
    assert witness["signed_at"] == "2026-12-12T23:00:00Z"


def test_threshold_counts_distinct_active_keys(vector):
    model = vector["v2"]
    model["attestations"].append(copy.deepcopy(model["attestations"][0]))
    other = Ed25519PrivateKey.generate().public_key().public_bytes_raw().hex()
    policy = WitnessPolicy((vector["public_key_hex"], other), threshold=2)
    with pytest.raises(PreservationError, match="threshold_not_met"):
        verify_witnesses(encode(model), policy)
    revoked = WitnessPolicy(
        (vector["public_key_hex"], other),
        threshold=1,
        revoked=(vector["public_key_hex"],),
    )
    with pytest.raises(PreservationError, match="threshold_not_met"):
        verify_witnesses(encode(model), revoked)


@pytest.mark.parametrize(
    "point", ["01" + "00" * 31, "ee" + "ff" * 30 + "7f", "00" * 32]
)
def test_noncanonical_and_small_order_keys_and_signature_points_refuse(vector, point):
    model = vector["v2"]
    for field, value in [
        ("public_key_hex", point),
        ("signature_hex", point + "00" * 32),
    ]:
        changed = copy.deepcopy(model)
        changed["attestations"][0][field] = value
        with pytest.raises(PreservationError, match="openface_witness_invalid"):
            verify_witnesses(encode(changed))
    with pytest.raises(PreservationError, match="policy_invalid"):
        verify_witnesses(encode(model), WitnessPolicy((point,), threshold=1))


def test_unsigned_metadata_has_no_enrolled_authority(vector):
    model = vector["v2"]
    model.pop("attestations")
    assert verify_witnesses(encode(model))["status"] == "unsigned"
    with pytest.raises(PreservationError, match="threshold_not_met"):
        verify_witnesses(
            encode(model), WitnessPolicy((vector["public_key_hex"],), threshold=1)
        )


def test_bounds_unknown_fields_and_duplicate_json_keys_refuse(vector):
    model = vector["v2"]
    model["future_signed_field"] = True
    with pytest.raises(PreservationError, match="profile_invalid"):
        verify_witnesses(encode(model))
    model.pop("future_signed_field")
    model["attestations"] *= 33
    with pytest.raises(PreservationError, match="profile_invalid"):
        verify_witnesses(encode(model))
    with pytest.raises(PreservationError):
        verify_witnesses(b'{"files":[],"files":[]}')


def test_signed_packing_version_is_bound_and_legacy_omission_is_preserved():
    # Generated by openface v0.5.1 Manifest.Sign with a disposable witness
    # using the existing v2 example and PackingVersion set to "1.1".
    document = (
        Path(__file__).parent / "vectors/openface-packing-1.1.json"
    ).read_bytes()
    assert witness_digest(document).hex() == (
        "36d72bf50186e028a268f1971ed161725d365ce511c635c0365dfcfc0b40ab42"
    )
    assert verify_witnesses(document)["valid_key_count"] == 1
    model = json.loads(document)
    for version in ("1.0", ""):
        model["packing_version"] = version
        with pytest.raises(PreservationError, match="openface_witness_invalid"):
            verify_witnesses(encode(model))
    del model["packing_version"]
    with pytest.raises(PreservationError, match="openface_witness_invalid"):
        verify_witnesses(encode(model))
    model["packing_version"] = "1.2"
    with pytest.raises(PreservationError, match="openface_witness_profile_invalid"):
        verify_witnesses(encode(model))
