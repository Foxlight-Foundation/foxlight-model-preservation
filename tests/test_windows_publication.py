"""The public Windows lane refuses substituted installers, files and signers."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location(
    "verify_windows_release", ROOT / "scripts/verify_windows_release.py"
)
assert spec and spec.loader
verify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verify)

RECORD = json.loads(verify.RECORD.read_bytes())
SIGNING_BYTES = verify.SIGNING.read_bytes()
SIGNING = json.loads(SIGNING_BYTES)
WORKFLOW = (ROOT / ".github/workflows/windows-release.yml").read_text()


def ours(**changes: object) -> dict:
    item = {
        "path": "C:/x/Sovereign.exe",
        "status": "Valid",
        "timestamped": True,
        "subject": RECORD["publisher"]["subject"],
        "usages": ["1.3.6.1.5.5.7.3.3", RECORD["publisher"]["identity_validation_eku"]],
        "root": RECORD["publisher"]["root"],
    }
    return {**item, **changes}


def test_records_agree_with_each_other_and_the_recipe():
    verify.check_records(RECORD, SIGNING, SIGNING_BYTES)
    current = json.loads((ROOT / "desktop/windows/inputs.json").read_bytes())
    assert RECORD["inputs"]["schema_version"] == current["schema_version"]
    assert RECORD["inputs"]["architecture"] == current["architecture"]
    assert int(current["build_number"]) >= int(RECORD["inputs"]["build_number"])
    assert RECORD["tag"] == "sovereign-windows-v1.1.10-build23"
    assert RECORD["predicate_type"] in WORKFLOW
    assert verify.common_name(RECORD["publisher"]["subject"]) == "FoxlightAI Inc"
    with pytest.raises(ValueError, match="signing record"):
        verify.check_records(RECORD, SIGNING, SIGNING_BYTES + b" ")
    other = {**SIGNING, "source_revision": "f" * 40}
    with pytest.raises(ValueError, match="signing record"):
        verify.check_records(RECORD, other, SIGNING_BYTES)


def test_every_pe_file_and_the_msi_are_in_the_signing_record():
    files = SIGNING["files"]
    app = [f for f in files if f["path"].startswith("Sovereign/")]
    assert [f for f in files if not f["path"].startswith("Sovereign/")] == [
        {
            "path": SIGNING["msi"]["file"],
            "sha256": SIGNING["msi"]["sha256"],
            "signed_here": True,
            "signer": "FoxlightAI Inc",
        }
    ]
    assert len(app) == 63
    assert sum(f["signed_here"] for f in app) == 61
    assert {f["signer"] for f in app if not f["signed_here"]} == {
        "Microsoft Windows Software Compatibility Publisher"
    }
    assert all(f["signer"] == "FoxlightAI Inc" for f in files if f["signed_here"])


def test_closed_assets_refuse_tampering_extra_or_symlink(tmp_path):
    asset = tmp_path / "Sovereign.msi"
    asset.write_bytes(b"reviewed final bytes")
    record = {"artifacts": {asset.name: hashlib.sha256(asset.read_bytes()).hexdigest()}}
    verify.check_assets(tmp_path, record)
    asset.write_bytes(b"substituted")
    with pytest.raises(ValueError, match="digest"):
        verify.check_assets(tmp_path, record)
    asset.unlink()
    asset.symlink_to(ROOT / "README.md")
    with pytest.raises(ValueError, match="regular"):
        verify.check_assets(tmp_path, record)
    (tmp_path / "unexpected").touch()
    with pytest.raises(ValueError, match="exactly"):
        verify.check_assets(tmp_path, record)


def test_signatures_must_be_valid_timestamped_and_the_validated_publisher():
    verify.check_signature(ours(), RECORD, ours=True)
    refusals = [
        ours(status="NotSigned"),
        ours(status="HashMismatch"),
        ours(timestamped=False),
        # Same name from another validation: the identity usage differs.
        ours(usages=["1.3.6.1.5.5.7.3.3", "1.3.6.1.4.1.311.97.1.2.3.4"]),
        ours(subject="CN=FoxlightAI Inc., O=FoxlightAI Inc, L=Frisco, S=Texas, C=US"),
        ours(root="CN=Some Other Root, O=Example, C=US"),
    ]
    for item in refusals:
        with pytest.raises(ValueError, match="Sovereign.exe"):
            verify.check_signature(item, RECORD, ours=True)
    for subject in (
        "CN=Microsoft Windows, O=Microsoft Corporation, L=Redmond, S=Washington, C=US",
        "CN=Microsoft Windows Software Compatibility Publisher, "
        "O=Microsoft Corporation, L=Redmond, S=Washington, C=US",
    ):
        verify.check_signature(ours(subject=subject), RECORD, ours=False)
    with pytest.raises(ValueError, match="not Microsoft"):
        verify.check_signature(ours(), RECORD, ours=False)
    with pytest.raises(ValueError, match="not Microsoft"):
        verify.check_signature(
            ours(subject="CN=Microsoft Windows, O=Microsoft Corp Ltd"),
            RECORD,
            ours=False,
        )


def pe(data: bytes = b"") -> bytes:
    return b"MZ" + b"\0" * 58 + (64).to_bytes(4, "little") + b"PE\0\0" + data


def test_inventory_requires_exactly_the_signed_files(tmp_path):
    app = tmp_path / "Sovereign"
    (app / "python").mkdir(parents=True)
    (app / "Sovereign.exe").write_bytes(pe(b"shell"))
    (app / "python/python.exe").write_bytes(pe(b"runtime"))
    (app / "build-receipt.json").write_text("{}")
    signing = {
        "files": [
            {
                "path": f"Sovereign/{name}",
                "sha256": hashlib.sha256((app / name).read_bytes()).hexdigest(),
            }
            for name in ("Sovereign.exe", "python/python.exe")
        ]
        + [{"path": "Sovereign-1.1.10-build23-windows-x64.msi", "sha256": "0" * 64}]
    }
    assert set(verify.check_inventory(app, signing)) == {
        "Sovereign/Sovereign.exe",
        "Sovereign/python/python.exe",
    }
    (app / "python/python.exe").write_bytes(pe(b"substituted"))
    with pytest.raises(ValueError, match="differs from the signed"):
        verify.check_inventory(app, signing)
    (app / "python/python.exe").write_bytes(pe(b"runtime"))
    (app / "python/extra.dll").write_bytes(pe(b"unsigned"))
    with pytest.raises(ValueError, match="PE files differ"):
        verify.check_inventory(app, signing)


def test_receipt_binds_recipe_and_inputs(tmp_path):
    receipt = {
        "schema_version": "sovereign.windows-build.v1",
        "source_revision": RECORD["source_revision"],
        "source_dirty": False,
        "inputs": RECORD["inputs"],
        "distribution": "unsigned-candidate",
        "library_archive_sha256": RECORD["inputs"]["library"]["sha256"],
        "software": {"source_revision": RECORD["inputs"]["library"]["source_revision"]},
    }
    path = tmp_path / "build-receipt.json"
    path.write_text(json.dumps(receipt))
    verify.check_receipt(tmp_path, RECORD)
    for key, value in (
        ("source_revision", "f" * 40),
        ("source_dirty", True),
        ("distribution", "checkout-preview"),
    ):
        path.write_text(json.dumps({**receipt, key: value}))
        with pytest.raises(ValueError, match="receipt"):
            verify.check_receipt(tmp_path, RECORD)


def test_workflow_publishes_only_from_the_publisher_tag_with_the_phrase():
    assert (
        "test \"$CONFIRMATION\" = 'verify Sovereign for Windows 1.1.10 build 23'"
        in WORKFLOW
    )
    assert "NATIVE_TAG: sovereign-windows-v1.1.10-build23" in WORKFLOW
    assert "VERIFIER_TAG: sovereign-windows-publisher-v1.1.10-build23" in WORKFLOW
    assert f"desktop/windows/releases/{verify.RECORD.name}" in WORKFLOW
    assert next(iter(RECORD["artifacts"])) in WORKFLOW
    assert f"= {RECORD['source_revision']}" in WORKFLOW
    assert "runs-on: windows-2025" in WORKFLOW
    assert "--deny-self-hosted-runners" in WORKFLOW
    assert "--draft=false --prerelease=false --latest=false" in WORKFLOW
