"""The retained public vector can be verified by independent implementations."""

import base64
import json
from pathlib import Path

import pytest

from foxlight_model_preservation.signing import (
    canonical_bytes,
    load_trust,
    verify_manifest,
)
from foxlight_model_preservation.storage import (
    manifest_path,
    object_path,
    restore,
    verify_store,
)


def test_public_vector(tmp_path: Path) -> None:
    vector = json.loads(Path("examples/conformance/v1.json").read_bytes())
    trust = load_trust(canonical_bytes(vector["trust"]))
    identity = vector["manifest"]
    envelope = canonical_bytes(vector["envelope"])
    manifest = verify_manifest(envelope, trust, identity)
    root = tmp_path / "store"
    for file_hash, data in vector["objects_base64"].items():
        output = root / object_path(file_hash)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(base64.b64decode(data))
    selected = root / manifest_path(identity)
    selected.parent.mkdir()
    selected.write_bytes(envelope)
    assert verify_store(root, identity, trust) == manifest
    restore(root, identity, trust, tmp_path / "restored")
    selected.write_bytes(envelope[:-1])
    with pytest.raises(ValueError):
        verify_store(root, identity, trust)


def test_public_invitation_vector_preserves_original_signed_identity() -> None:
    from foxlight_model_preservation.invitations import (
        authenticate_invitation,
        read_invitation,
    )

    original = json.loads(Path("examples/conformance/v1.json").read_bytes())
    invitation = read_invitation(
        Path("examples/conformance/invitation-v1.json").read_bytes()
    )
    # Use the original independent vector trust, not the invitation's candidates.
    trust = load_trust(canonical_bytes(original["trust"]))
    authenticated = authenticate_invitation(invitation, trust)
    assert authenticated == verify_manifest(
        canonical_bytes(original["envelope"]), trust, original["manifest"]
    )
    assert invitation.envelope.payload == original["envelope"]["payload"]
    assert invitation.manifest_id == original["manifest"]


def test_rfc_002_pmf_recovery_kit(tmp_path: Path) -> None:
    """Build the draft's exact example independently of the kit writer."""
    import hashlib
    import struct

    from foxlight_model_preservation.kits import import_kit, inspect_kit, verify_kit
    from foxlight_model_preservation.pmf import restore_pmf

    vector = json.loads(Path("examples/conformance/pmf-v0.1.json").read_bytes())
    trust_bytes = canonical_bytes(vector["trust"])
    envelope = base64.b64decode(vector["envelope_base64"], validate=True)
    objects = b"".join(
        base64.b64decode(data, validate=True)
        for _, data in sorted(vector["objects_base64"].items())
    )
    kit = tmp_path / "fixture.foxkit"
    content = (
        b"FOXLIGHT-RECOVERY-KIT\x00\x02\r\n"
        + struct.pack(">QQ", len(trust_bytes), len(envelope))
        + trust_bytes
        + envelope
        + objects
    )
    assert len(content) == 3040
    assert hashlib.sha256(content).hexdigest() == (
        "caaccfb151c9d5765cf86c7706e0bd7bf005562932c9b3a466f6c78312f0d877"
    )
    kit.write_bytes(content)
    identity = vector["manifest_id"]
    trust = load_trust(trust_bytes)
    store = tmp_path / "imported"
    import_kit(kit, store, trust=trust, expected_manifest_id=identity)
    output = tmp_path / "restored"
    manifest = restore_pmf(store, identity, trust, output)
    assert manifest.total_bytes == 191
    for member in manifest.members:
        for file in member.files:
            restored = output / "members" / member.member_id / file.path
            assert restored.read_bytes() == base64.b64decode(
                vector["objects_base64"][file.sha256]
            )
    for document in manifest.documents:
        restored = output / "documents" / document.document_id
        assert restored.read_bytes() == base64.b64decode(
            vector["objects_base64"][document.sha256]
        )
    assert (output / ".pmf/envelope.json").read_bytes() == envelope

    # A single changed object byte survives metadata inspection only.
    kit.write_bytes(content[:-1] + bytes([content[-1] ^ 1]))
    assert inspect_kit(kit).manifest_id == identity
    with pytest.raises(ValueError, match="integrity"):
        verify_kit(kit, trust=trust, expected_manifest_id=identity)


def test_rfc_002_manifest_example() -> None:
    """Check the complete printed example against both the schema and signed fixture."""
    from jsonschema import Draft202012Validator

    from foxlight_model_preservation.pmf import load_pmf

    draft = Path("docs/rfcs/0002-portable-model-format.md").read_text(encoding="utf-8")
    section = draft.split("### Complete JSON example", 1)[1].split("### ", 1)[0]
    example = json.loads(section.split("```json\n", 1)[1].split("\n```", 1)[0])
    schema = json.loads(Path("docs/schemas/PMFManifestV0_1.json").read_bytes())
    Draft202012Validator(schema).validate(example)
    payload = canonical_bytes(example)
    load_pmf(payload)
    vector = json.loads(Path("examples/conformance/pmf-v0.1.json").read_bytes())
    envelope = json.loads(base64.b64decode(vector["envelope_base64"], validate=True))
    assert payload == base64.b64decode(envelope["payload"], validate=True)
