"""Conformance and adversarial tests for Open Verified Weights (PMF-Verify v1)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from foxlight_model_preservation.models import FileIdentity, Intake, TrustProfile
from foxlight_model_preservation.pmf import pack_pmf, restore_pmf
from foxlight_model_preservation.pmf_models import PMFManifest, PMFMember
from foxlight_model_preservation.signing import (
    create_key,
    digest,
    encode_record,
    load_key,
    public_record,
)
from foxlight_model_preservation.verifier import (
    DEFAULT_ENVELOPE_RELPATH,
    DerivationParent,
    DerivationReceipt,
    PublisherRelease,
    RuntimeTrustPolicy,
    build_file_entries,
    check_fingerprints_unchanged,
    sign_derivation_receipt,
    sign_publisher_release,
    verify_for_runtime,
)


def _make_model_dir(base: Path, *, weight_bytes: bytes = b"WEIGHTS-V1" * 10000) -> Path:
    model_dir = base / "demo-model"
    model_dir.mkdir(parents=True)
    (model_dir / "model.safetensors").write_bytes(weight_bytes)
    (model_dir / "config.json").write_text('{"architectures": ["DemoLM"]}\n')
    (model_dir / "tokenizer.json").write_text('{"version": "1.0"}\n')
    (model_dir / "chat_template.jinja").write_text(
        "{% for m in messages %}{{ m.content }}{% endfor %}\n"
    )
    (model_dir / "LICENSE").write_text("Apache-2.0\n")
    return model_dir


def _make_keypair(tmp_path: Path, name: str) -> tuple[Ed25519PrivateKey, TrustProfile]:
    key_path = tmp_path / f"{name}.pem"
    profile = create_key(key_path, password=None)
    return load_key(key_path, password=None), profile


def _revoke_first(trust: TrustProfile) -> TrustProfile:
    """Retain a second active key so the profile itself is valid."""
    return TrustProfile(
        schema_version=trust.schema_version,
        keys=(*trust.keys, public_record(Ed25519PrivateKey.generate())),
        revoked_keys=(trust.keys[0].key_id,),
        as_of=trust.as_of,
        threshold=1,
    )


def _write_sidecar(model_dir: Path, envelope: bytes) -> None:
    sidecar = model_dir / DEFAULT_ENVELOPE_RELPATH
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    sidecar.write_bytes(envelope)


def test_authentic_publisher_release_passes_with_merkle_and_toctou_check(
    tmp_path: Path,
) -> None:
    model_dir = _make_model_dir(tmp_path, weight_bytes=b"A" * (140 * 1024))
    pub_key, pub_trust = _make_keypair(tmp_path, "publisher")

    files = build_file_entries(model_dir, include_merkle=True, chunk_size=64 * 1024)
    assert any(entry.role == "weights" and entry.merkle is not None for entry in files)
    assert any(entry.role == "chat-template" for entry in files)

    release = PublisherRelease(
        model_name="Demo-7B",
        publisher_id="acme-lab",
        version="1.0.0",
        license_id="Apache-2.0",
        files=files,
    )
    manifest_id, envelope = sign_publisher_release(release, (pub_key,))
    _write_sidecar(model_dir, envelope)

    policy = RuntimeTrustPolicy(
        mode="enforce",
        policy_version=3,
        publisher_roots={"acme-lab": pub_trust},
    )
    receipt = verify_for_runtime(model_dir, policy, expected_manifest_id=manifest_id)
    assert receipt.allowed is True
    assert receipt.decision == "allow"
    assert receipt.reason_code is None
    assert receipt.authority_class == "publisher-release"
    assert receipt.manifest_id == manifest_id
    assert receipt.publisher_id == "acme-lab"
    assert receipt.verified_files == 5
    assert check_fingerprints_unchanged(model_dir, receipt.fingerprints) is True

    # Post-verification weight swap must be caught by TOCTOU fingerprint check.
    (model_dir / "model.safetensors").write_bytes(b"B" * (140 * 1024))
    assert check_fingerprints_unchanged(model_dir, receipt.fingerprints) is False


def test_one_byte_weight_edit_is_rejected(
    tmp_path: Path,
) -> None:
    model_dir = _make_model_dir(tmp_path, weight_bytes=b"\x01\x02\x03\x04" * 20_000)
    pub_key, pub_trust = _make_keypair(tmp_path, "publisher")

    files = build_file_entries(model_dir, include_merkle=True, chunk_size=64 * 1024)
    release = PublisherRelease(
        model_name="Demo-7B",
        publisher_id="acme-lab",
        version="1.0.0",
        license_id="Apache-2.0",
        files=files,
    )
    _, envelope = sign_publisher_release(release, (pub_key,))
    _write_sidecar(model_dir, envelope)

    # Flip one byte inside the weight tensor file.
    weights_path = model_dir / "model.safetensors"
    tampered = bytearray(weights_path.read_bytes())
    tampered[4096] ^= 0x01
    weights_path.write_bytes(bytes(tampered))

    enforce_policy = RuntimeTrustPolicy(
        mode="enforce",
        publisher_roots={"acme-lab": pub_trust},
    )
    denied = verify_for_runtime(model_dir, enforce_policy)
    assert denied.allowed is False
    assert denied.decision == "deny"
    assert denied.reason_code == "tampered_bytes"

    observe_policy = RuntimeTrustPolicy(
        mode="observe",
        publisher_roots={"acme-lab": pub_trust},
    )
    observed = verify_for_runtime(model_dir, observe_policy)
    assert observed.allowed is True
    assert observed.decision == "observe_only"
    assert observed.reason_code == "tampered_bytes"


def test_chat_template_tamper_and_unlisted_adapter_injection_rejected(
    tmp_path: Path,
) -> None:
    model_dir = _make_model_dir(tmp_path)
    pub_key, pub_trust = _make_keypair(tmp_path, "publisher")
    files = build_file_entries(model_dir)
    release = PublisherRelease(
        model_name="Demo-7B",
        publisher_id="acme-lab",
        version="1.0.0",
        license_id="Apache-2.0",
        files=files,
    )
    _, envelope = sign_publisher_release(release, (pub_key,))
    _write_sidecar(model_dir, envelope)
    policy = RuntimeTrustPolicy(mode="enforce", publisher_roots={"acme-lab": pub_trust})

    # 1. Inject an unlisted LoRA adapter into the model folder.
    injected = model_dir / "adapter_model.safetensors"
    injected.write_bytes(b"ROGUE-ADAPTER")
    res_inject = verify_for_runtime(model_dir, policy)
    assert res_inject.allowed is False
    assert res_inject.reason_code == "companion_mismatch"
    injected.unlink()

    # 2. Modify the chat template (e.g., removing safety system prompt framing).
    (model_dir / "chat_template.jinja").write_text("{{ messages[-1].content }}\n")
    res_template = verify_for_runtime(model_dir, policy)
    assert res_template.allowed is False
    assert res_template.reason_code == "companion_mismatch"


def test_resigned_modified_copy_cannot_impersonate_publisher(
    tmp_path: Path,
) -> None:
    model_dir = _make_model_dir(tmp_path)
    _, pub_trust = _make_keypair(tmp_path, "publisher")
    attacker_key, _ = _make_keypair(tmp_path, "attacker")

    # Attacker modifies weights and re-signs claiming to be "acme-lab".
    (model_dir / "model.safetensors").write_bytes(b"ABLITERATED-WEIGHTS")
    files = build_file_entries(model_dir)
    forged = PublisherRelease(
        model_name="Demo-7B",
        publisher_id="acme-lab",
        version="1.0.0",
        license_id="Apache-2.0",
        files=files,
    )
    _, forged_env = sign_publisher_release(forged, (attacker_key,))
    _write_sidecar(model_dir, forged_env)

    policy = RuntimeTrustPolicy(mode="enforce", publisher_roots={"acme-lab": pub_trust})
    receipt = verify_for_runtime(model_dir, policy)
    assert receipt.allowed is False
    assert receipt.reason_code == "impersonated_origin"

    # Attacker signs under their own unknown publisher_id -> untrusted_signer.
    unknown = PublisherRelease(
        model_name="Demo-7B-Abliterated",
        publisher_id="rogue-lab",
        version="1.0.0",
        license_id="Apache-2.0",
        files=files,
    )
    _, unknown_env = sign_publisher_release(unknown, (attacker_key,))
    _write_sidecar(model_dir, unknown_env)
    receipt_unknown = verify_for_runtime(model_dir, policy)
    assert receipt_unknown.allowed is False
    assert receipt_unknown.reason_code == "untrusted_signer"


def test_legitimate_quantizer_derivation_chain_and_policy_gates(
    tmp_path: Path,
) -> None:
    pub_key, pub_trust = _make_keypair(tmp_path, "publisher")
    conv_key, conv_trust = _make_keypair(tmp_path, "converter")

    base_dir = _make_model_dir(tmp_path / "base")
    base_release = PublisherRelease(
        model_name="Demo-7B",
        publisher_id="acme-lab",
        version="1.0.0",
        license_id="Apache-2.0",
        files=build_file_entries(base_dir),
    )
    parent_id, parent_env = sign_publisher_release(base_release, (pub_key,))

    quant_dir = tmp_path / "quant"
    quant_dir.mkdir()
    (quant_dir / "demo-7b-q4_k_m.gguf").write_bytes(b"GGUF-QUANTIZED-BYTES")
    (quant_dir / "LICENSE").write_text("Apache-2.0\n")

    derivation = DerivationReceipt(
        model_name="Demo-7B-Q4_K_M",
        converter_id="trusted-quantizer",
        parents=(
            DerivationParent(
                manifest_id=parent_id,
                publisher_id="acme-lab",
                relationship="base-model",
            ),
        ),
        transform_kind="quantization",
        transform_tool="llama.cpp-b11669",
        transform_parameters={"quant": "Q4_K_M"},
        license_id="Apache-2.0",
        files=build_file_entries(quant_dir),
    )
    deriv_id, deriv_env = sign_derivation_receipt(derivation, (conv_key,))
    _write_sidecar(quant_dir, deriv_env)

    # A converter assertion alone cannot authenticate a publisher release.
    policy = RuntimeTrustPolicy(
        mode="enforce",
        publisher_roots={"acme-lab": pub_trust},
        converter_roots={"trusted-quantizer": conv_trust},
        allow_derivations=True,
    )
    assert not verify_for_runtime(quant_dir, policy).allowed
    ok = verify_for_runtime(quant_dir, policy, parent_envelopes=(parent_env,))
    assert ok.publisher_id is None
    assert ok.authenticated_parent_publishers == ("acme-lab",)
    wrong_id, wrong = sign_publisher_release(
        base_release.model_copy(update={"version": "2.0.0"}), (pub_key,)
    )
    assert wrong_id != parent_id
    for invalid in ((wrong,), (deriv_env,), (parent_env, parent_env)):
        denied = verify_for_runtime(quant_dir, policy, parent_envelopes=invalid)
        assert denied.reason_code == "unverified_artifact"
    forged = sign_publisher_release(base_release, (conv_key,))[1]
    assert (
        verify_for_runtime(quant_dir, policy, parent_envelopes=(forged,)).reason_code
        == "impersonated_origin"
    )
    for field, name, root in [
        ("publisher_roots", "acme-lab", pub_trust),
        ("converter_roots", "trusted-quantizer", conv_trust),
    ]:
        denied = verify_for_runtime(
            quant_dir,
            policy.model_copy(update={field: {name: _revoke_first(root)}}),
            parent_envelopes=(parent_env,),
        )
        assert denied.reason_code == "revoked_or_expired_trust"
        assert not denied.allowed

    assert ok.allowed is True
    assert ok.authority_class == "derivation-receipt"
    assert ok.manifest_id == deriv_id
    assert ok.converter_id == "trusted-quantizer"
    assert ok.parent_manifest_ids == (parent_id,)

    # Fails if derivations are disabled in policy.
    no_deriv = RuntimeTrustPolicy(
        mode="enforce",
        publisher_roots={"acme-lab": pub_trust},
        converter_roots={"trusted-quantizer": conv_trust},
        allow_derivations=False,
    )
    assert verify_for_runtime(quant_dir, no_deriv).reason_code == "untrusted_signer"

    # Fails if parent publisher is revoked (parent_id in revoked_manifest_ids).
    revoked_parent = RuntimeTrustPolicy(
        mode="enforce",
        publisher_roots={"acme-lab": pub_trust},
        converter_roots={"trusted-quantizer": conv_trust},
        revoked_manifest_ids=(parent_id,),
    )
    assert (
        verify_for_runtime(quant_dir, revoked_parent).reason_code
        == "revoked_or_expired_trust"
    )

    # Fails if converter signing key is revoked.
    revoked_key = RuntimeTrustPolicy(
        mode="enforce",
        publisher_roots={"acme-lab": pub_trust},
        converter_roots={"trusted-quantizer": conv_trust},
        revoked_key_ids=(public_record(conv_key).key_id,),
    )
    assert (
        verify_for_runtime(quant_dir, revoked_key).reason_code
        == "revoked_or_expired_trust"
    )


def test_owner_capture_pmf_never_upgrades_to_publisher_authority(
    tmp_path: Path,
) -> None:
    owner_key, owner_trust = _make_keypair(tmp_path, "owner")
    source_dir = tmp_path / "src"
    source_dir.mkdir()
    weight_bytes = b"OWNER-CAPTURED-WEIGHTS"
    license_bytes = b"Apache-2.0\n"
    (source_dir / "model.gguf").write_bytes(weight_bytes)
    (source_dir / "LICENSE").write_bytes(license_bytes)

    manifest = PMFManifest(
        schema_version="pmf.manifest.v0.1",
        name="Local-Backup",
        root_member="model",
        members=(
            PMFMember(
                member_id="model",
                role="model",
                format="gguf",
                files=(
                    FileIdentity(
                        path="model.gguf",
                        size=len(weight_bytes),
                        sha256=digest(weight_bytes),
                    ),
                    FileIdentity(
                        path="LICENSE",
                        size=len(license_bytes),
                        sha256=digest(license_bytes),
                    ),
                ),
                intake=Intake(
                    audience="private",
                    license_id="Apache-2.0",
                    terms_reference="https://example.invalid/apache-2.0",
                    decision="local backup",
                    notice_paths=("LICENSE",),
                ),
            ),
        ),
    )
    store = tmp_path / "store"
    manifest_id = pack_pmf(manifest, {"model": source_dir}, {}, store, (owner_key,))
    restored = tmp_path / "restored"
    restore_pmf(store, manifest_id, owner_trust, restored)

    # Owner capture must be refused when allow_owner_captures=False (default).
    strict_policy = RuntimeTrustPolicy(
        mode="enforce",
        publisher_roots={"owner": owner_trust},
        owner_capture_roots=(owner_trust,),
        allow_owner_captures=False,
    )
    refused = verify_for_runtime(
        restored, strict_policy, envelope_path=restored / ".pmf" / "envelope.json"
    )
    assert refused.allowed is False
    assert refused.authority_class == "owner-capture"
    assert refused.reason_code == "untrusted_signer"

    # Passes only when explicitly opted into allow_owner_captures=True.
    opt_in_policy = RuntimeTrustPolicy(
        mode="enforce",
        owner_capture_roots=(owner_trust,),
        allow_owner_captures=True,
    )
    accepted = verify_for_runtime(
        restored, opt_in_policy, envelope_path=restored / ".pmf" / "envelope.json"
    )
    assert accepted.allowed is True
    assert accepted.authority_class == "owner-capture"

    def verify_owner(policy: RuntimeTrustPolicy):
        return verify_for_runtime(
            restored, policy, envelope_path=restored / ".pmf/envelope.json"
        )

    revoked = opt_in_policy.model_copy(
        update={"owner_capture_roots": (_revoke_first(owner_trust),)}
    )
    assert verify_owner(revoked).reason_code == "revoked_or_expired_trust"
    (restored / "members/model/extra.gguf").write_bytes(b"unlisted")
    assert verify_owner(opt_in_policy).reason_code == "companion_mismatch"
    assert verify_owner(
        opt_in_policy.model_copy(update={"reject_unlisted_files": False})
    ).allowed


def test_symlink_inside_model_directory_is_refused(tmp_path: Path) -> None:
    if sys.platform == "win32":
        pytest.skip("POSIX symlink refusal check")
    model_dir = _make_model_dir(tmp_path)
    pub_key, pub_trust = _make_keypair(tmp_path, "publisher")
    release = PublisherRelease(
        model_name="Demo-7B",
        publisher_id="acme-lab",
        version="1.0.0",
        license_id="Apache-2.0",
        files=build_file_entries(model_dir),
    )
    _, envelope = sign_publisher_release(release, (pub_key,))
    _write_sidecar(model_dir, envelope)

    outside = tmp_path / "outside.txt"
    outside.write_text("secret")
    os.symlink(outside, model_dir / "escape.link")

    policy = RuntimeTrustPolicy(mode="enforce", publisher_roots={"acme-lab": pub_trust})
    receipt = verify_for_runtime(model_dir, policy)
    assert receipt.allowed is False
    assert receipt.reason_code == "companion_mismatch"


def test_cli_release_sign_and_verify_runtime_exit_codes(tmp_path: Path) -> None:
    model_dir = _make_model_dir(tmp_path)
    key_path = tmp_path / "pub.pem"
    pub_trust = create_key(key_path, password=None)
    policy_path = tmp_path / "policy.json"
    policy = RuntimeTrustPolicy(mode="enforce", publisher_roots={"acme-lab": pub_trust})
    policy_path.write_bytes(encode_record(policy))

    env = dict(os.environ)
    repo_src = str(Path(__file__).resolve().parents[1] / "src")
    env["PYTHONPATH"] = (
        f"{repo_src}{os.pathsep}{env['PYTHONPATH']}"
        if env.get("PYTHONPATH")
        else repo_src
    )

    signed = subprocess.run(  # noqa: S603
        [
            sys.executable,
            "-m",
            "foxlight_model_preservation.cli",
            "release-sign",
            "--model-dir",
            str(model_dir),
            "--publisher-id",
            "acme-lab",
            "--model-name",
            "Demo-7B",
            "--version",
            "1.0.0",
            "--license-id",
            "Apache-2.0",
            "--key",
            str(key_path),
            "--unencrypted",
            "--merkle",
        ],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )
    sign_receipt = json.loads(signed.stdout)
    assert sign_receipt["authority_class"] == "publisher-release"
    assert sign_receipt["merkle_enabled"] is True

    # Authentic model -> exit 0, allowed=True.
    ok = subprocess.run(  # noqa: S603
        [
            sys.executable,
            "-m",
            "foxlight_model_preservation.cli",
            "verify-runtime",
            "--model-dir",
            str(model_dir),
            "--policy",
            str(policy_path),
        ],
        capture_output=True,
        text=True,
        env=env,
    )
    assert ok.returncode == 0
    ok_receipt = json.loads(ok.stdout)
    assert ok_receipt["allowed"] is True
    assert ok_receipt["manifest_id"] == sign_receipt["manifest_id"]

    # Modified weights -> exit 2, allowed=False, tampered_bytes.
    (model_dir / "model.safetensors").write_bytes(b"TAMPERED")
    denied = subprocess.run(  # noqa: S603
        [
            sys.executable,
            "-m",
            "foxlight_model_preservation.cli",
            "verify-runtime",
            "--model-dir",
            str(model_dir),
            "--policy",
            str(policy_path),
        ],
        capture_output=True,
        text=True,
        env=env,
    )
    assert denied.returncode == 2
    denied_receipt = json.loads(denied.stdout)
    assert denied_receipt["allowed"] is False
    assert denied_receipt["reason_code"] == "tampered_bytes"


def test_unknown_required_feature_and_disabled_mode(tmp_path: Path) -> None:
    model_dir = _make_model_dir(tmp_path)
    pub_key, pub_trust = _make_keypair(tmp_path, "publisher")
    files = build_file_entries(model_dir)
    release = PublisherRelease(
        model_name="Demo-7B",
        publisher_id="acme-lab",
        version="1.0.0",
        license_id="Apache-2.0",
        files=files,
        required_features=("future-pq-only-v9",),
    )
    from foxlight_model_preservation.signing import sign_record
    from foxlight_model_preservation.verifier import PUBLISHER_RELEASE_TYPE

    env_bytes = encode_record(sign_record(release, (pub_key,), PUBLISHER_RELEASE_TYPE))
    _write_sidecar(model_dir, env_bytes)

    enforce = RuntimeTrustPolicy(
        mode="enforce", publisher_roots={"acme-lab": pub_trust}
    )
    refused = verify_for_runtime(model_dir, enforce)
    assert refused.allowed is False
    assert refused.reason_code == "unsupported_critical_feature"

    disabled = RuntimeTrustPolicy(mode="disabled")
    skipped = verify_for_runtime(model_dir, disabled)
    assert skipped.allowed is True
    assert skipped.decision == "allow"
    assert skipped.authority_class == "none"


def test_merkle_root_deterministic_golden_vector() -> None:
    import hashlib
    import io

    from foxlight_model_preservation.verifier import hash_and_merkle_stream

    # Two full 64 KiB chunks plus one 1-byte trailing chunk -> 3 leaves.
    chunk0 = b"\x11" * (64 * 1024)
    chunk1 = b"\x22" * (64 * 1024)
    chunk2 = b"\x33"
    data = chunk0 + chunk1 + chunk2

    size, sha, proof = hash_and_merkle_stream(
        io.BytesIO(data), merkle_chunk_size=64 * 1024
    )
    assert size == len(data)
    assert sha == hashlib.sha256(data).hexdigest()
    assert proof is not None
    assert proof.chunk_count == 3

    leaf0 = hashlib.sha256(b"\x00" + chunk0).digest()
    leaf1 = hashlib.sha256(b"\x00" + chunk1).digest()
    leaf2 = hashlib.sha256(b"\x00" + chunk2).digest()
    node01 = hashlib.sha256(b"\x01" + leaf0 + leaf1).digest()
    expected_root = hashlib.sha256(b"\x01" + node01 + leaf2).hexdigest()
    assert proof.root == expected_root
