"""Tests for Phase 3: decentralized signed collections and portable offline drives."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from test_local_owner import finish, submit

from foxlight_model_preservation.collections import (
    CollectionEntry,
    CollectionManifest,
    plan_collection_budget,
    sign_collection,
    verify_collection,
)
from foxlight_model_preservation.local_host.owner import LocalOwner
from foxlight_model_preservation.models import PreservationError, TrustProfile
from foxlight_model_preservation.portable_drive import (
    PortableCopyInput,
    export_portable_drive,
    verify_portable_drive,
)
from foxlight_model_preservation.signing import encode_record, public_record


def _make_collection() -> CollectionManifest:
    return CollectionManifest(
        collection_id="compact-offline-essentials",
        title="Compact Offline Essentials",
        description="Small open models for modest hardware and offline use.",
        curator="Community Preservation Collective",
        issued_at="2026-12-01T00:00:00Z",
        entries=(
            CollectionEntry(
                manifest_id="a" * 64,
                name="Popular Big Model",
                total_bytes=6_000_000_000,
                format="gguf",
                licence="apache-2.0",
                tags=("chat", "multilingual"),
                rationale="Widely mirrored baseline model.",
            ),
            CollectionEntry(
                manifest_id="b" * 64,
                name="Rare Medical Compact",
                total_bytes=3_000_000_000,
                format="gguf",
                licence="mit",
                tags=("medical", "compact"),
                rationale="Few mirrors keep this compact reference model.",
            ),
            CollectionEntry(
                manifest_id="c" * 64,
                name="Tiny Code Helper",
                total_bytes=2_000_000_000,
                format="gguf",
                licence="apache-2.0",
                tags=("coding", "compact"),
                rationale="Runs on 4 GB RAM.",
            ),
        ),
    )


def test_signed_collection_verifies_and_rejects_tampering_or_untrusted_key() -> None:
    key = Ed25519PrivateKey.generate()
    other_key = Ed25519PrivateKey.generate()
    trust = TrustProfile(
        schema_version="foxlight.model-preservation.trust.v1",
        keys=(public_record(key),),
        threshold=1,
        as_of="2026-12-01T00:00:00Z",
    )
    wrong_trust = TrustProfile(
        schema_version="foxlight.model-preservation.trust.v1",
        keys=(public_record(other_key),),
        threshold=1,
        as_of="2026-12-01T00:00:00Z",
    )
    collection = _make_collection()
    digest_hex, envelope = sign_collection(collection, (key,))

    verified_digest, verified = verify_collection(
        envelope, trust, expected_digest=digest_hex
    )
    assert verified_digest == digest_hex
    assert verified.collection_id == "compact-offline-essentials"
    assert len(verified.entries) == 3

    with pytest.raises(PreservationError, match="trusted signature threshold not met"):
        verify_collection(envelope, wrong_trust)

    import base64
    import json

    parsed_env = json.loads(envelope.decode("utf-8"))
    raw_payload = base64.b64decode(parsed_env["payload"])
    parsed_env["payload"] = base64.b64encode(
        raw_payload.replace(b"Compact", b"Tampered")
    ).decode("ascii")
    tampered = json.dumps(parsed_env).encode("utf-8")
    with pytest.raises(PreservationError, match="trusted signature threshold not met"):
        verify_collection(tampered, trust)


def test_collection_budget_planner_prioritizes_rarest_and_respects_saved(
    tmp_path: Path,
) -> None:
    collection = _make_collection()
    plan = plan_collection_budget(
        collection,
        budget_bytes=5_500_000_000,
        strategy="rarest_first",
        saved_manifests={"c" * 64},
        copies_seen_by_manifest={
            "a" * 64: 15,
            "b" * 64: 1,
            "c" * 64: 4,
        },
    )
    assert [row["name"] for row in plan["already_saved"]] == ["Tiny Code Helper"]
    assert [row["name"] for row in plan["selected"]] == ["Rare Medical Compact"]
    assert plan["planned_bytes"] == 3_000_000_000
    assert plan["remaining_budget_bytes"] == 2_500_000_000
    assert [row["name"] for row in plan["skipped"]] == ["Popular Big Model"]

    # Also test end-to-end via LocalOwner.control("collection-plan", ...).
    key = Ed25519PrivateKey.generate()
    trust = TrustProfile(
        schema_version="foxlight.model-preservation.trust.v1",
        keys=(public_record(key),),
        threshold=1,
        as_of="2026-12-01T00:00:00Z",
    )
    _digest, envelope = sign_collection(collection, (key,))
    owner = LocalOwner(tmp_path / "home")
    try:
        owner_plan = owner.control(
            "collection-plan",
            {
                "envelope_json": envelope.decode("utf-8"),
                "trust_json": encode_record(trust).decode("utf-8"),
                "budget_bytes": 5_500_000_000,
                "strategy": "compact_first",
            },
        )
        # Compact first selects 2 GB + 3 GB = 5 GB <= 5.5 GB.
        assert [row["name"] for row in owner_plan["selected"]] == [
            "Tiny Code Helper",
            "Rare Medical Compact",
        ]
        assert owner_plan["planned_bytes"] == 5_000_000_000
    finally:
        owner.close()


def test_portable_drive_export_offline_verifier_and_tamper_detection(
    tmp_path: Path,
) -> None:
    src = tmp_path / "offline-src"
    src.mkdir()
    (src / "model.gguf").write_bytes(b"OFFLINE-PORTABLE-WEIGHTS" * 500)
    (src / "LICENSE").write_bytes(b"Apache License\nVersion 2.0\n")

    owner = LocalOwner(tmp_path / "home")
    try:
        plan = owner.control(
            "plan",
            {
                "kind": "receive",
                "origin": "local",
                "path": str(src),
                "name": "Field Guide 3B",
                "licence": "Apache-2.0",
                "format": "gguf",
                "files": ["LICENSE", "model.gguf"],
            },
        )
        job = finish(owner, submit(owner, plan), seconds=60)
        assert job["state"] == "succeeded", job
        copy_id = str(owner.read()["copies"][0]["copy_id"])

        usb_dir = tmp_path / "usb-stick" / "sovereign-kit"
        export_op = "portable-export-op-123456"
        started = owner.control(
            "portable-drive-export",
            {
                "copy_ids": [copy_id],
                "destination": str(usb_dir),
                "label": "Clinic Offline Kit",
                "operation_id": export_op,
            },
        )
        assert started["kind"] == "portable_export"
        done_job = finish(owner, started, seconds=60)
        assert done_job["state"] == "succeeded", done_job
        exported = done_job["receipt"]
        assert isinstance(exported, dict)
        assert exported["model_count"] == 1
        assert exported["total_files"] == 2
        assert "verify_offline.py" in str(exported["verifier_command"])
        assert owner.artifact_directory(str(started["job_id"])) == usb_dir

        # Replaying the same operation_id returns the completed receipt cleanly.
        replayed = owner.control(
            "portable-drive-export",
            {
                "copy_ids": [copy_id],
                "destination": str(usb_dir),
                "label": "Clinic Offline Kit",
                "operation_id": export_op,
            },
        )
        assert replayed["job_id"] == started["job_id"]
        assert replayed["state"] == "succeeded"

        assert (usb_dir / "SHA256SUMS").is_file()
        assert (usb_dir / "README.txt").is_file()
        assert "Skulk" in (usb_dir / "README.txt").read_text()

        # Verify via Core helper AND via the generated zero-dependency Python script!
        verified = owner.control("portable-drive-verify", {"path": str(usb_dir)})
        assert verified["valid"] is True
        assert verified["checked_files"] == 2

        proc = subprocess.run(  # noqa: S603 - test-generated local verifier script
            [sys.executable, str(usb_dir / "verify_offline.py")],
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, proc.stderr
        assert "Verification PASSED" in proc.stdout

        # Tampering with a model byte must fail both verify_portable_drive and script.
        gguf_exported = next(usb_dir.rglob("model.gguf"))
        gguf_exported.write_bytes(b"CORRUPTED" * 10)
        with pytest.raises(PreservationError, match="portable_verification_failed"):
            verify_portable_drive(usb_dir)
        bad_proc = subprocess.run(  # noqa: S603 - test-generated local verifier script
            [sys.executable, str(usb_dir / "verify_offline.py")],
            capture_output=True,
            text=True,
            check=False,
        )
        assert bad_proc.returncode == 1

        # Also prove export_portable_drive refuses existing destination.
        copy = owner._copy(copy_id)
        with pytest.raises(PreservationError, match="portable_destination_exists"):
            export_portable_drive(
                [
                    PortableCopyInput(
                        owner._copy_store(copy_id), copy.manifest_id, copy.trust
                    )
                ],
                usb_dir,
            )
    finally:
        owner.close()


def test_mirror_directory_held_counts_does_not_truncate_requested_manifests(
    tmp_path: Path,
) -> None:
    from foxlight_model_preservation.mirror_directory import MirrorDirectory

    directory = MirrorDirectory(tmp_path / "dir")
    counts = directory.held_counts(["a" * 64, "b" * 64])
    assert counts == {"a" * 64: 0, "b" * 64: 0}
    assert directory.held_counts([]) == {}
