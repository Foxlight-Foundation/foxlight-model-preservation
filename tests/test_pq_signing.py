"""Signing policy, migration and compatibility checks with ephemeral keys."""

import base64
import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey
from jsonschema import Draft202012Validator

from foxlight_model_preservation.archives import reattest_archive, verify_archive
from foxlight_model_preservation.cli import Arguments, argument_parser, run
from foxlight_model_preservation.handoffs import Handoff
from foxlight_model_preservation.invitations import accept_model_keys, create_invitation
from foxlight_model_preservation.kits import export_kit
from foxlight_model_preservation.models import TRUST_V1, TRUST_V2, PreservationError
from foxlight_model_preservation.signing import (
    Envelope,
    Signature,
    encode_record,
    load_trust,
    public_record,
    sign_manifest,
    verify_manifest,
)
from foxlight_model_preservation.storage import manifest_path, object_path, pack


def _policy(*keys, threshold=1, both=True):
    record = {
        "schema_version": TRUST_V2,
        "keys": [public_record(key).model_dump() for key in keys],
        "as_of": "test",
        "threshold": threshold,
    }
    if both:
        record["minimum_signatures"] = {"ed25519": 1, "ml-dsa-65": 1}
    return load_trust(json.dumps(record).encode())


def test_frozen_v1_envelope_and_trust_round_trip_without_new_fields():
    vector = json.loads(Path("examples/conformance/pmf-v0.1.json").read_bytes())
    envelope = base64.b64decode(vector["envelope_base64"])
    trust = json.dumps(vector["trust"], separators=(",", ":"), sort_keys=True).encode()
    assert encode_record(Envelope.model_validate_json(envelope)) == envelope
    assert encode_record(load_trust(trust)) == trust
    for name, data in (("TrustProfile", trust), ("Envelope", envelope)):
        schema = json.loads(Path(f"docs/schemas/{name}.json").read_bytes())
        Draft202012Validator(schema).validate(json.loads(data))


def test_hybrid_signing_requires_distinct_keys_per_algorithm(capture):
    ed, pq = capture.key, MLDSA65PrivateKey.generate()
    other = Ed25519PrivateKey.generate()
    manifest = verify_archive(capture.store, capture.identity, capture.trust)
    trust = _policy(ed, other, pq, threshold=2)
    assert load_trust(encode_record(trust)) == trust
    assert json.loads(encode_record(trust))["minimum_signatures"] == {
        "ed25519": 1,
        "ml-dsa-65": 1,
    }
    for keys in ((ed, other), (pq, pq), (ed, MLDSA65PrivateKey.generate())):
        with pytest.raises(PreservationError, match="threshold"):
            verify_manifest(
                encode_record(sign_manifest(manifest, keys)), trust, capture.identity
            )
    envelope = sign_manifest(manifest, (ed, pq))
    data = encode_record(envelope)
    assert verify_manifest(data, trust, capture.identity) == manifest
    assert verify_manifest(data, capture.trust, capture.identity) == manifest
    assert verify_manifest(data, _policy(pq, both=False), capture.identity) == manifest
    with pytest.raises(PreservationError, match="threshold"):
        verify_manifest(
            encode_record(sign_manifest(manifest, (pq, pq))),
            _policy(ed, pq, both=False, threshold=2),
            capture.identity,
        )
    chosen = accept_model_keys(
        envelope, capture.identity, trust, tuple(s.keyid for s in envelope.signatures)
    )
    assert chosen.minimum_signatures == trust.minimum_signatures
    with pytest.raises(PreservationError, match="policy"):
        accept_model_keys(
            envelope, capture.identity, trust, tuple(k.key_id for k in trust.keys[:2])
        )


def test_context_and_algorithm_binding(capture):
    pq = MLDSA65PrivateKey.generate()
    trust = _policy(capture.key, pq)
    manifest = verify_archive(capture.store, capture.identity, capture.trust)
    signed = sign_manifest(manifest, (capture.key, pq))
    kind = signed.payloadType.encode()
    payload = base64.b64decode(signed.payload)
    message = b"DSSEv1 %d %s %d %s" % (len(kind), kind, len(payload), payload)
    entry = signed.signatures[1]
    raw = base64.b64decode(entry.sig)
    pq.public_key().verify(raw, message, context=b"dsse-v1")
    for invalid in (
        pq.sign(message),
        pq.sign(message, context=b"other"),
        bytes(len(raw)),
    ):
        data = json.loads(encode_record(signed))
        data["signatures"][1]["sig"] = base64.b64encode(invalid).decode()
        with pytest.raises(PreservationError, match="threshold"):
            verify_manifest(json.dumps(data).encode(), trust, capture.identity)
    for fields in ({}, {"alg": "ed25519"}, {"alg": "unknown"}):
        with pytest.raises(ValueError, match="algorithm"):
            Signature.model_validate({"keyid": entry.keyid, "sig": entry.sig, **fields})


def test_unknown_algorithms_are_bounded_and_never_count(capture):
    data = json.loads((capture.store / manifest_path(capture.identity)).read_bytes())
    unknown = {"keyid": "future:" + "f" * 64, "sig": "A" * 16384, "alg": "future"}
    data["signatures"].append(unknown)
    verify_manifest(json.dumps(data).encode(), capture.trust, capture.identity)
    trust = _policy(capture.key, MLDSA65PrivateKey.generate(), threshold=2, both=False)
    with pytest.raises(PreservationError, match="threshold"):
        verify_manifest(json.dumps(data).encode(), trust, capture.identity)
    for patch in (
        {"sig": "A" * 16385},
        {"sig": "!!!!"},
        {"sig": "A"},
        {"sig": "a" * 7},
        {"keyid": "future:x"},
        {"alg": "a" * 33, "keyid": "a" * 33 + ":" + "a" * 64},
    ):
        with pytest.raises(ValueError):
            Signature.model_validate({**unknown, **patch})


def test_invalid_enrollment_fails_before_verification(capture):
    pq = MLDSA65PrivateKey.generate()
    hybrid = json.loads(encode_record(_policy(capture.key, pq)))
    for patch in (
        {"schema_version": TRUST_V1},
        {"minimum_signatures": None},
        {"minimum_signatures": {"ml-dsa-65": 2}},
        {"minimum_signatures": {"ml-dsa-65": 0}},
        {"minimum_signatures": {"ed25519": None}},
        {"minimum_signatures": {"other": 1}},
        {"revoked_keys": [public_record(pq).key_id]},
        {
            "keys": [
                hybrid["keys"][0],
                {**hybrid["keys"][1], "public_key": hybrid["keys"][0]["public_key"]},
            ]
        },
    ):
        with pytest.raises(ValueError):
            load_trust(json.dumps({**hybrid, **patch}).encode())
    with pytest.raises(ValueError):
        load_trust(
            json.dumps(
                {
                    **capture.trust.model_dump(mode="json"),
                    "minimum_signatures": {"ed25519": 1},
                }
            ).encode()
        )


def test_reattest_is_idempotent_and_preserves_other_signers(capture):
    path = capture.store / manifest_path(capture.identity)
    original = json.loads(path.read_bytes())
    pq = MLDSA65PrivateKey.generate()
    target = _policy(capture.key, pq)
    args = (capture.store, capture.identity, capture.trust, (pq,))
    result = reattest_archive(*args, target_trust=target)
    assert verify_archive(capture.store, capture.identity, target) == result
    updated = path.read_bytes()
    dual = json.loads(updated)
    assert dual["payload"] == original["payload"]
    assert dual["signatures"][:1] == original["signatures"]
    assert reattest_archive(*args, target_trust=target) == result
    assert path.read_bytes() == updated
    for _ in range(3):
        assert (
            pack(capture.recipe, capture.sources, capture.store, (pq,))
            == capture.identity
        )
        assert len(json.loads(path.read_bytes())["signatures"]) == 2
        assert verify_archive(capture.store, capture.identity, target) == result


def test_failed_reattestation_preserves_original(capture):
    path = capture.store / manifest_path(capture.identity)
    original = path.read_bytes()
    pq = MLDSA65PrivateKey.generate()
    args = (capture.store, capture.identity, capture.trust, (pq,))
    target = _policy(capture.key, pq)
    with pytest.raises(PreservationError, match="active target"):
        reattest_archive(*args, target_trust=capture.trust)
    with pytest.raises(PreservationError, match="threshold"):
        reattest_archive(*args, target_trust=_policy(Ed25519PrivateKey.generate(), pq))
    assert path.read_bytes() == original
    manifest = verify_archive(capture.store, capture.identity, capture.trust)
    (capture.store / object_path(manifest.members[0].files[0].sha256)).write_bytes(
        b"corrupt"
    )
    with pytest.raises(PreservationError):
        reattest_archive(*args, target_trust=target)
    assert path.read_bytes() == original


def test_full_envelope_refuses_to_discard_evidence(capture):
    path = capture.store / manifest_path(capture.identity)
    data = json.loads(path.read_bytes())
    data["signatures"] += [
        {"alg": "future", "keyid": f"future:{i:064x}", "sig": "AQID"} for i in range(31)
    ]
    original = json.dumps(data).encode()
    path.write_bytes(original)
    pq = MLDSA65PrivateKey.generate()
    with pytest.raises(PreservationError, match="signature limit"):
        reattest_archive(
            capture.store,
            capture.identity,
            capture.trust,
            (pq,),
            target_trust=_policy(capture.key, pq),
        )
    with pytest.raises(PreservationError, match="signature limit"):
        pack(capture.recipe, capture.sources, capture.store, (pq,))
    assert path.read_bytes() == original


def test_optional_minimums_and_tagged_revocations_round_trip(capture):
    pq = MLDSA65PrivateKey.generate()
    data = json.loads(encode_record(_policy(capture.key, pq)))
    data["minimum_signatures"] = {"ml-dsa-65": 1}
    data["revoked_keys"] = ["future:" + "a" * 64]
    assert json.loads(encode_record(load_trust(json.dumps(data).encode()))) == data
    original = json.loads(
        (capture.store / manifest_path(capture.identity)).read_bytes()
    )
    with pytest.raises(ValueError, match="omit"):
        Signature.model_validate({**original["signatures"][0], "alg": "ed25519"})


@pytest.mark.parametrize("role", ["release", "derivation"])
def test_rfc003_dual_signature_matches_public_identity(role):
    from foxlight_model_preservation.verifier import (
        DerivationReceipt,
        PublisherRelease,
        sign_derivation_receipt,
        sign_publisher_release,
    )

    vector = json.loads(
        Path("examples/conformance/verified-weights-v1.json").read_bytes()
    )[role]
    original = vector["envelope"]
    payload = base64.b64decode(original["payload"])
    ed, pq = Ed25519PrivateKey.generate(), MLDSA65PrivateKey.generate()
    if role == "release":
        identity, data = sign_publisher_release(
            PublisherRelease.model_validate_json(payload), (ed, pq)
        )
    else:
        identity, data = sign_derivation_receipt(
            DerivationReceipt.model_validate_json(payload), (ed, pq)
        )
    assert identity == vector["manifest_id"]
    envelope = json.loads(data)
    assert envelope["payload"] == original["payload"]
    kind = original["payloadType"].encode()
    pae = b"DSSEv1 %d %s %d %s" % (len(kind), kind, len(payload), payload)
    first, second = envelope["signatures"]
    ed.public_key().verify(base64.b64decode(first["sig"]), pae)
    pq.public_key().verify(base64.b64decode(second["sig"]), pae, context=b"dsse-v1")


def test_cli_reports_candidate_minima_even_when_threshold_is_one(capture, tmp_path):
    pq = MLDSA65PrivateKey.generate()
    trust = _policy(capture.key, pq)
    store = tmp_path / "dual"
    identity = pack(capture.recipe, capture.sources, store, (capture.key, pq))
    invitation = create_invitation(store, identity, trust, ("https://mirror.example",))
    path = tmp_path / "invitation.json"
    path.write_bytes(encode_record(invitation))
    handoff = tmp_path / "handoff.json"
    handoff.write_bytes(encode_record(Handoff(reference=invitation)))
    kit = tmp_path / "copy.foxkit"
    export_kit(store, identity, trust, kit)
    enrolled = tmp_path / "trusted.json"
    enrolled.write_bytes(encode_record(trust))
    parser = argument_parser()
    for command in (
        ["inspect-invitation", path],
        ["handoff-inspect", "--handoff", handoff],
        ["kit-inspect", "--kit", kit],
        ["kit-verify", identity, "--trust", enrolled, "--kit", kit],
    ):
        result = run(parser.parse_args(list(map(str, command)), namespace=Arguments()))
        assert result["candidate_threshold"] == 1
        assert result["candidate_minimum_signatures"] == {"ed25519": 1, "ml-dsa-65": 1}
        assert not result.get("publisher_authenticated")
