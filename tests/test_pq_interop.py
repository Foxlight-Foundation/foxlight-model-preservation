"""Read hybrid DSSE records produced independently of Sovereign's signer."""

import base64
import hashlib
import json
import runpy
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey
from jsonschema import Draft202012Validator

from foxlight_model_preservation.kits import (
    export_kit,
    import_kit,
    inspect_kit,
    verify_kit,
)
from foxlight_model_preservation.models import PreservationError
from foxlight_model_preservation.pmf import restore_pmf
from foxlight_model_preservation.signing import load_trust
from foxlight_model_preservation.storage import manifest_path, object_path
from foxlight_model_preservation.verifier import (
    RuntimeAdmissionReceipt,
    load_runtime_policy,
    verify_for_runtime,
)

VECTORS = Path("examples/conformance")


def _wire(record: dict) -> bytes:
    return json.dumps(record, sort_keys=True, separators=(",", ":")).encode()


def _hybrid(original: dict) -> tuple[dict, dict]:
    """Re-sign a public vector's unchanged payload with a fresh pair per authority."""
    payload = base64.b64decode(original["payload"], validate=True)
    kind = original["payloadType"].encode()
    pae = b"DSSEv1 %d %s %d %s" % (len(kind), kind, len(payload), payload)
    ed = Ed25519PrivateKey.generate()
    pq = MLDSA65PrivateKey.generate()
    keys = []
    signatures = []
    for alg, key, signature in (
        ("ed25519", ed, ed.sign(pae)),
        ("ml-dsa-65", pq, pq.sign(pae, context=b"dsse-v1")),
    ):
        raw = key.public_key().public_bytes_raw()
        kid = alg + ":" + hashlib.sha256(raw).hexdigest()
        keys.append({"key_id": kid, "public_key": base64.b64encode(raw).decode()})
        item = {"keyid": kid, "sig": base64.b64encode(signature).decode()}
        if alg != "ed25519":
            item["alg"] = alg
        signatures.append(item)
    profile = {
        "schema_version": "foxlight.model-preservation.trust.v2",
        "keys": keys,
        # Either key meets the total. The two independent minima require both.
        "threshold": 1,
        "minimum_signatures": {"ed25519": 1, "ml-dsa-65": 1},
        "as_of": "fixture",
    }
    return {**original, "signatures": signatures}, profile


def test_hybrid_pmf_kit_preserves_identity_and_enforces_recipient_policy(
    tmp_path: Path,
) -> None:
    """A legacy kit's candidate trust cannot lower the importer's requirements."""
    vector = json.loads((VECTORS / "pmf-v0.1.json").read_bytes())
    identity = vector["manifest_id"]
    envelope, profile = _hybrid(json.loads(base64.b64decode(vector["envelope_base64"])))
    hybrid = load_trust(_wire(profile))
    legacy = load_trust(_wire({**vector["trust"], "keys": profile["keys"][:1]}))
    source = tmp_path / "source"
    for sha, data in vector["objects_base64"].items():
        path = source / object_path(sha)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(base64.b64decode(data))
    selected = source / manifest_path(identity)
    selected.parent.mkdir()
    selected.write_bytes(_wire({**envelope, "signatures": envelope["signatures"][:1]}))
    old = tmp_path / "legacy.foxkit"
    export_kit(source, identity, legacy, old)
    assert inspect_kit(old).manifest_id == identity
    refused = tmp_path / "refused"
    with pytest.raises(PreservationError):
        import_kit(old, refused, trust=hybrid, expected_manifest_id=identity)
    assert not refused.exists()

    selected.write_bytes(_wire(envelope))
    kit = tmp_path / "hybrid.foxkit"
    export_kit(source, identity, hybrid, kit)
    # A reader still enrolled with just the Ed25519 key can read the dual envelope.
    inspected = verify_kit(kit, trust=legacy, expected_manifest_id=identity)
    assert inspected.trust == hybrid
    imported = tmp_path / "imported"
    import_kit(kit, imported, trust=hybrid, expected_manifest_id=identity)
    restored = tmp_path / "restored"
    manifest = restore_pmf(imported, identity, hybrid, restored)
    assert (restored / ".pmf/envelope.json").read_bytes() == _wire(envelope)
    for member in manifest.members:
        for file in member.files:
            restored_file = restored / "members" / member.member_id / file.path
            assert restored_file.read_bytes() == base64.b64decode(
                vector["objects_base64"][file.sha256]
            )


@pytest.mark.parametrize("role", ["release", "derivation"])
def test_runtime_requires_hybrid_signatures_for_each_authority(
    tmp_path: Path, role: str
) -> None:
    """A converter's valid signatures cannot stand in for the parent publisher."""
    vector = json.loads((VECTORS / "verified-weights-v1.json").read_bytes())
    release, publisher = _hybrid(vector["release"]["envelope"])
    conversion, converter = _hybrid(vector["derivation"]["envelope"])
    policy = load_runtime_policy(
        _wire(
            {
                **vector["policy"],
                "publisher_roots": {"example-lab": publisher},
                "converter_roots": {"example-converter": converter},
            }
        )
    )
    reader = runpy.run_path("scripts/verified_weights_schema.py")["schema"](
        legacy=False
    )
    validator = Draft202012Validator(reader)
    for wire_record in (release, conversion, policy.model_dump(mode="json")):
        validator.validate(wire_record)
    record = vector[role]
    for path, data in record["files_base64"].items():
        (tmp_path / path).write_bytes(base64.b64decode(data))
    derived = role == "derivation"

    def admit() -> RuntimeAdmissionReceipt:
        return verify_for_runtime(
            tmp_path,
            policy,
            envelope_bytes=_wire(conversion if derived else release),
            parent_envelopes=(_wire(release),) if derived else (),
            expected_manifest_id=record["manifest_id"],
        )

    result = admit()
    assert result.allowed and result.manifest_id == record["manifest_id"]
    expected = converter if derived else publisher
    assert set(result.signer_key_ids) == {key["key_id"] for key in expected["keys"]}
    if derived:
        assert result.authenticated_parent_publishers == ("example-lab",)
    authorities = (release, conversion) if derived else (release,)
    for authority in authorities:
        signatures = authority["signatures"]
        for signature in signatures:
            authority["signatures"] = [signature]
            denied = admit()
            assert not denied.allowed and denied.decision == "deny"
        authority["signatures"] = signatures

    for profile in (publisher, converter) if derived else (publisher,):
        revoked = profile["keys"][1]["key_id"]
        policy = policy.model_copy(update={"revoked_key_ids": (revoked,)})
        denied = admit()
        assert not denied.allowed and denied.decision == "deny"
        if not derived or profile is converter:
            assert denied.reason_code == "revoked_or_expired_trust"
