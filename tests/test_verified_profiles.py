"""Public RFC-003 vector, standalone CLI and optional PMF-Verify binding."""

import base64
import json
import runpy
import subprocess
import sys
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from jsonschema import Draft202012Validator

from foxlight_model_preservation.kits import export_kit, import_kit
from foxlight_model_preservation.models import FileIdentity, Intake, TrustProfile
from foxlight_model_preservation.pmf import pack_pmf, restore_pmf
from foxlight_model_preservation.pmf_models import (
    PMF_VERSION,
    PMFDocument,
    PMFManifest,
    PMFMember,
    PMFProfile,
)
from foxlight_model_preservation.signing import (
    canonical_bytes,
    digest,
    encode_record,
    public_record,
)
from foxlight_model_preservation.verifier import (
    PMF_VERIFY_PROFILE,
    PublisherRelease,
    VerifiedFileEntry,
    load_runtime_policy,
    serialize_receipt,
    sign_publisher_release,
    verify_for_runtime,
)

VECTOR = json.loads(Path("examples/conformance/verified-weights-v1.json").read_bytes())
POLICY = load_runtime_policy(canonical_bytes(VECTOR["policy"]))
RELEASE = VECTOR["release"]
DERIVED = VECTOR["derivation"]
SCHEMA = json.loads(Path("docs/schemas/VerifiedWeightsV1.json").read_bytes())


def _materialize(root: Path, record: dict) -> None:
    root.mkdir()
    for name, content in record["files_base64"].items():
        (root / name).write_bytes(base64.b64decode(content, validate=True))


def _cli(root: Path, policy: Path, *options: str) -> dict:
    result = subprocess.run(  # noqa: S603 - fixed local Python CLI, no shell
        [
            sys.executable,
            "-m",
            "foxlight_model_preservation.cli",
            "verify-runtime",
            "--model-dir",
            str(root),
            "--policy",
            str(policy),
            *options,
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode in (0, 2), result.stderr
    receipt = json.loads(result.stdout)
    assert result.returncode == (0 if receipt["allowed"] else 2)
    return receipt


def test_public_schema_and_vector(tmp_path: Path) -> None:
    assert runpy.run_path("scripts/verified_weights_schema.py")["schema"]() == SCHEMA
    Draft202012Validator.check_schema(SCHEMA)
    validator = Draft202012Validator(SCHEMA)
    validator.validate(VECTOR["policy"])
    parent = canonical_bytes(RELEASE["envelope"])
    for name, record in (("publisher", RELEASE), ("converter", DERIVED)):
        validator.validate(record["payload"])
        validator.validate(record["envelope"])
        assert canonical_bytes(record["payload"]) == base64.b64decode(
            record["envelope"]["payload"]
        )
        root = tmp_path / name
        _materialize(root, record)
        receipt = verify_for_runtime(
            root,
            POLICY,
            envelope_bytes=canonical_bytes(record["envelope"]),
            expected_manifest_id=record["manifest_id"],
            parent_envelopes=(parent,) if name == "converter" else (),
        )
        validator.validate(serialize_receipt(receipt))
        assert receipt.allowed and receipt.verified_files == 2
        assert receipt.publisher_id == ("example-lab" if name == "publisher" else None)


def test_cli_requires_parent_and_explicit_policy(tmp_path: Path) -> None:
    root = tmp_path / "files"
    _materialize(root, DERIVED)
    policy = tmp_path / "policy.json"
    output = tmp_path / "output.json"
    parent = tmp_path / "parent.json"
    output.write_bytes(canonical_bytes(DERIVED["envelope"]))
    parent.write_bytes(canonical_bytes(RELEASE["envelope"]))
    args = ("--envelope", str(output))
    policy.write_bytes(b"{}")
    assert _cli(root, policy, *args)["reason_code"] == "policy_unavailable"
    policy.write_bytes(encode_record(POLICY))
    assert _cli(root, policy, *args)["decision"] == "deny"
    ok = _cli(root, policy, *args, "--parent-envelope", str(parent))
    assert ok["authenticated_parent_publishers"] == ["example-lab"]
    assert ok["publisher_id"] is None


@pytest.mark.parametrize(
    "kind", ["release", "derivation", "opaque", "mismatch", "global"]
)
def test_optional_profile_survives_kit(tmp_path: Path, kind: str) -> None:
    owner = Ed25519PrivateKey.generate()
    trust = TrustProfile(
        schema_version="foxlight.model-preservation.trust.v1",
        keys=(public_record(owner),),
        threshold=1,
        as_of="fixture",
    )
    record = DERIVED if kind in {"derivation", "mismatch"} else RELEASE
    root = tmp_path / "source"
    _materialize(root, record)
    files = tuple(
        FileIdentity(path=p.name, size=p.stat().st_size, sha256=digest(p.read_bytes()))
        for p in sorted(root.iterdir())
    )
    member = PMFMember(
        member_id="model",
        role="primary",
        format="synthetic",
        files=files,
        intake=Intake(
            audience="public",
            license_id="Apache-2.0",
            terms_reference="LICENSE",
            decision="synthetic",
            notice_paths=("LICENSE",),
        ),
    )
    docs = []
    paths = {}
    binding = None if kind == "global" else "model"
    records = [RELEASE if kind == "mismatch" else record]
    if kind == "derivation":
        records.append(RELEASE)
    for idx, item in enumerate(records):
        name = "parent" if idx else "claim"
        raw = canonical_bytes(item["envelope"])
        paths[name] = tmp_path / name
        paths[name].write_bytes(raw)
        docs.append(
            PMFDocument(
                document_id=name,
                member_id=binding,
                role="parent-release" if idx else "verified-release",
                media_type="application/json",
                size=len(raw),
                sha256=digest(raw),
            )
        )
    profile = PMFProfile(
        profile_id="unknown.v9" if kind == "opaque" else PMF_VERIFY_PROFILE,
        member_id=binding,
        documents=tuple(paths),
    )
    if kind != "opaque":
        Draft202012Validator(SCHEMA).validate(profile.model_dump(mode="json"))
    manifest = PMFManifest(
        schema_version=PMF_VERSION,
        name="fixture",
        root_member="model",
        members=(member,),
        documents=tuple(docs),
        profiles=(profile,),
    )
    store = tmp_path / "store"
    capture = pack_pmf(manifest, {"model": root}, paths, store, (owner,))
    kit = tmp_path / "portable.foxkit"
    export_kit(store, capture, trust, kit)
    imported = tmp_path / "imported"
    import_kit(kit, imported, trust=trust, expected_manifest_id=capture)
    restored = tmp_path / "restored"
    restore_pmf(imported, capture, trust, restored)
    policy = POLICY.model_copy(update={"owner_capture_roots": (trust,)})
    owner_policy = policy.model_copy(update={"allow_owner_captures": True})
    outer = restored / ".pmf/envelope.json"
    assert verify_for_runtime(restored, owner_policy, envelope_path=outer).allowed
    assert not verify_for_runtime(restored, policy, envelope_path=outer).allowed
    result = verify_for_runtime(restored, policy, pmf_capture_id=capture)
    if kind in {"opaque", "mismatch", "global"}:
        # Unknown interpretation, different output, or inappropriate path scope.
        assert not result.allowed
        assert not verify_for_runtime(
            restored, owner_policy, pmf_capture_id=capture
        ).allowed
        return
    assert result.allowed and result.capture_manifest_id == capture
    assert result.manifest_id == record["manifest_id"]
    assert result.verified_files == 2 + len(docs)
    assert not verify_for_runtime(restored, policy, pmf_capture_id="0" * 64).allowed
    assert not verify_for_runtime(restored, POLICY, pmf_capture_id=capture).allowed
    assert not verify_for_runtime(
        restored, policy, pmf_capture_id=capture, expected_manifest_id=capture
    ).allowed
    policy_file = tmp_path / "policy.json"
    policy_file.write_bytes(encode_record(policy))
    assert _cli(restored, policy_file, "--pmf-capture-id", capture)["allowed"]
    extra = restored / "documents/extra"
    extra.write_bytes(b"undeclared")
    assert not verify_for_runtime(restored, owner_policy, envelope_path=outer).allowed
    assert not verify_for_runtime(restored, policy, pmf_capture_id=capture).allowed
    extra.unlink()
    (restored / "documents/claim").write_bytes(b"changed")
    assert not verify_for_runtime(restored, owner_policy, envelope_path=outer).allowed
    assert not verify_for_runtime(restored, policy, pmf_capture_id=capture).allowed


def test_global_profile_requires_all_members_and_independent_authority(tmp_path: Path):
    owner, publisher = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()

    def trust(key):
        return TrustProfile(
            schema_version="foxlight.model-preservation.trust.v1",
            keys=(public_record(key),),
            threshold=1,
            as_of="fixture",
        )

    source = {}
    entries = []
    members = []
    for name in ("model", "tokenizer"):
        folder = tmp_path / name
        folder.mkdir()
        source[name] = folder
        files = []
        for filename, content in [("data", name.encode()), ("LICENSE", b"Example")]:
            (folder / filename).write_bytes(content)
            files.append(
                FileIdentity(path=filename, size=len(content), sha256=digest(content))
            )
            entries.append(
                VerifiedFileEntry(
                    path=f"members/{name}/{filename}",
                    size=len(content),
                    sha256=digest(content),
                )
            )
        members.append(
            PMFMember(
                member_id=name,
                role=name,
                format="fixture",
                files=tuple(files),
                dependencies=("tokenizer",) if name == "model" else (),
                intake=Intake(
                    audience="private",
                    license_id="fixture",
                    terms_reference="LICENSE",
                    decision="local",
                    notice_paths=("LICENSE",),
                ),
            )
        )
    release = PublisherRelease(
        model_name="Example",
        publisher_id="example-lab",
        version="1",
        license_id="fixture",
        files=tuple(entries),
    )
    mid, raw = sign_publisher_release(release, (publisher,))
    evidence = tmp_path / "claim"
    evidence.write_bytes(raw)
    descriptor = PMFManifest(
        schema_version=PMF_VERSION,
        root_member="model",
        name="global",
        members=tuple(members),
        documents=(
            PMFDocument(
                document_id="claim",
                role="verified-release",
                media_type="application/json",
                size=len(raw),
                sha256=digest(raw),
            ),
        ),
        profiles=(PMFProfile(profile_id=PMF_VERIFY_PROFILE, documents=("claim",)),),
    )
    store = tmp_path / "store"
    capture = pack_pmf(descriptor, source, {"claim": evidence}, store, (owner,))
    restored = tmp_path / "restored"
    restore_pmf(store, capture, trust(owner), restored)
    policy = POLICY.model_copy(
        update={
            "owner_capture_roots": (trust(owner),),
            "publisher_roots": {"example-lab": trust(publisher)},
        }
    )
    receipt = verify_for_runtime(
        restored, policy, pmf_capture_id=capture, expected_manifest_id=mid
    )
    assert receipt.allowed and receipt.verified_files == 5
    wrong = policy.model_copy(update={"publisher_roots": {"example-lab": trust(owner)}})
    assert (
        verify_for_runtime(restored, wrong, pmf_capture_id=capture).reason_code
        == "impersonated_origin"
    )
    (restored / "members/tokenizer/data").write_bytes(b"changed")
    assert not verify_for_runtime(restored, policy, pmf_capture_id=capture).allowed


def test_rfc_examples_match_signed_payloads_and_profile() -> None:
    text = Path("docs/rfcs/0003-open-verified-weights.md").read_text(encoding="utf-8")
    release, envelope, derived, profile = [
        json.loads(block.split("\n```", 1)[0]) for block in text.split("```json\n")[1:]
    ]
    assert release == RELEASE["payload"] and derived == DERIVED["payload"]
    assert envelope == RELEASE["envelope"]
    assert base64.b64decode(envelope["payload"], validate=True) == canonical_bytes(
        release
    )
    envelope_schema = json.loads(Path("docs/schemas/Envelope.json").read_bytes())
    Draft202012Validator(envelope_schema).validate(envelope)
    assert RELEASE["manifest_id"] in text and DERIVED["manifest_id"] in text
    Draft202012Validator(SCHEMA).validate(profile)
    assert profile["profile_id"] == PMF_VERIFY_PROFILE
