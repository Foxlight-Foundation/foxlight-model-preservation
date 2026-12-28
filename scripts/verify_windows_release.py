#!/usr/bin/env python3
"""Verify the reviewed signed Windows MSI before attestation or publication.

This verifies an existing Azure Artifact Signing release. It never signs,
rebuilds, grants model authority, opens an operator Library or downloads model
weights. Signatures are read with Windows' own Get-AuthenticodeSignature.

Azure's signing certificates last three days, so the record pins what stays
the same across them: the exact subject, the identity-validation usage Azure
writes into every certificate for this validated publisher, and Microsoft's
identity-verification root. Windows itself decides each signature is valid,
which an RFC 3161 timestamp keeps true after the certificate expires.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import importlib.util
import json
import os
import platform
import re
import subprocess
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
RECORD = PROJECT / "desktop/windows/releases/1.1.10-build23.json"
SIGNING = PROJECT / "desktop/windows/releases/1.1.10-build23-signing-record.json"
APP = "Sovereign"

SIGNATURES = r"""
param([string]$List, [string]$Out)
$ErrorActionPreference = 'Stop'
$paths = [IO.File]::ReadAllLines($List, [Text.Encoding]::UTF8)
$results = foreach ($path in $paths) {
    $signature = Get-AuthenticodeSignature -LiteralPath $path
    $certificate = $signature.SignerCertificate
    $root = ''
    $usages = @()
    if ($certificate) {
        $chain = New-Object Security.Cryptography.X509Certificates.X509Chain
        $chain.ChainPolicy.RevocationMode = 'NoCheck'
        $chain.ChainPolicy.VerificationFlags = 'IgnoreNotTimeValid'
        [void]$chain.Build($certificate)
        $last = $chain.ChainElements.Count - 1
        if ($last -ge 0) {
            $root = $chain.ChainElements[$last].Certificate.Subject
        }
        $usage = [Security.Cryptography.X509Certificates.X509EnhancedKeyUsageExtension]
        $usages = @($certificate.Extensions | Where-Object { $_ -is $usage } |
            ForEach-Object { $_.EnhancedKeyUsages } | ForEach-Object { $_.Value })
    }
    [pscustomobject]@{
        path = $path
        status = [string]$signature.Status
        subject = if ($certificate) { $certificate.Subject } else { '' }
        usages = $usages
        timestamped = [bool]$signature.TimeStamperCertificate
        root = $root
    }
}
$json = ConvertTo-Json -InputObject @($results) -Depth 4 -Compress
[IO.File]::WriteAllText($Out, $json, [Text.Encoding]::UTF8)
"""


def digest(path: Path) -> str:
    """Hash a regular retained file without following a substituted symlink."""
    if path.is_symlink() or not path.is_file():
        raise ValueError("release assets must be regular files")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_assets(directory: Path, record: dict) -> None:
    """Require the closed, reviewed MSI before reading anything inside it."""
    if {p.name for p in directory.iterdir()} != set(record["artifacts"]):
        raise ValueError("expected exactly the reviewed MSI")
    for name, expected in record["artifacts"].items():
        if Path(name).name != name or digest(directory / name) != expected:
            raise ValueError("MSI digest differs from the reviewed record")


def check_records(record: dict, signing: dict, signing_bytes: bytes) -> None:
    """The publication record and the signing record describe the same build."""
    (name, value), *rest = record["artifacts"].items()
    if (
        rest
        or hashlib.sha256(signing_bytes).hexdigest()
        != record["signing"]["record_sha256"]
        or signing.get("schema_version") != "foxlight.sovereign-windows-signing.v1"
        or signing.get("source_revision") != record["source_revision"]
        or signing.get("msi") != {"file": name, "sha256": value}
        or common_name(record["publisher"]["subject"]) != signing.get("publisher")
    ):
        raise ValueError("signing record differs from the publication record")


def common_name(subject: object) -> str:
    match = re.search(r"(?:^|,\s*)CN=(\"[^\"]*\"|[^,]*)", str(subject))
    return match[1].strip('"') if match else ""


def is_pe(path: Path) -> bool:
    """A Windows PE image: an MZ header pointing at a PE signature."""
    with path.open("rb") as stream:
        header = stream.read(64)
        if len(header) < 64 or header[:2] != b"MZ":
            return False
        stream.seek(int.from_bytes(header[60:64], "little"))
        return stream.read(4) == b"PE\0\0"


def organization(subject: object) -> str:
    match = re.search(r"(?:^|,\s*)O=(\"[^\"]*\"|[^,]*)", str(subject))
    return match[1].strip('"') if match else ""


def check_signature(item: dict, record: dict, *, ours: bool) -> None:
    """Valid and timestamped; ours must be the validated publisher exactly.

    Microsoft's runtime files keep Microsoft's signature. Windows may report
    the file's own signature or a system catalog's, so any Microsoft
    Corporation signer is accepted for them; Windows still decides validity.
    """
    name = Path(item["path"]).name
    if item.get("status") != "Valid" or not item.get("timestamped"):
        raise ValueError(f"{name}: signature {item.get('status')}, or no timestamp")
    publisher = record["publisher"]
    if ours and (
        item.get("subject") != publisher["subject"]
        or publisher["identity_validation_eku"] not in item.get("usages", [])
        or item.get("root") != publisher["root"]
    ):
        raise ValueError(f"{name}: not signed by the validated publisher")
    if not ours and organization(item.get("subject")) != "Microsoft Corporation":
        raise ValueError(f"{name}: signed by {item.get('subject')!r}, not Microsoft")


def signatures(paths: list[Path], scratch: Path) -> dict[str, dict]:
    """Get-AuthenticodeSignature for each path, keyed by the path string."""
    script = scratch / "signatures.ps1"
    listing = scratch / "signature-paths.txt"
    output = scratch / "signatures.json"
    script.write_text(SIGNATURES, encoding="utf-8")
    listing.write_text("\n".join(str(p) for p in paths), encoding="utf-8")
    output.unlink(missing_ok=True)
    run(
        [
            str(
                Path(os.environ["SystemRoot"])
                / "System32/WindowsPowerShell/v1.0/powershell.exe"
            ),
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script),
            "-List",
            str(listing),
            "-Out",
            str(output),
        ]
    )
    items = json.loads(output.read_text(encoding="utf-8-sig"))
    return {item["path"]: item for item in items}


def run(arguments: list[str], **options: object) -> str:
    """Run a fixed platform tool, preserving failures and diagnostics."""
    result = subprocess.run(  # noqa: S603 - fixed tools, digest-verified inputs
        arguments, text=True, capture_output=True, timeout=600, check=False, **options
    )
    if result.returncode:
        raise RuntimeError(result.stdout + result.stderr)
    return result.stdout + result.stderr


def check_inventory(app: Path, signing: dict) -> dict[str, Path]:
    """Every PE file is one the signing record lists, byte for byte."""
    expected = {
        item["path"]: item
        for item in signing["files"]
        if item["path"].startswith(APP + "/")
    }
    found: dict[str, Path] = {}
    for path in sorted(app.rglob("*")):
        if path.is_symlink():
            raise ValueError("the app contains a link")
        if path.is_file() and is_pe(path):
            found[APP + "/" + path.relative_to(app).as_posix()] = path
    if set(found) != set(expected):
        raise ValueError(
            "PE files differ from the signing record: "
            f"{sorted(set(found) ^ set(expected))[:10]}"
        )
    for name, path in found.items():
        if digest(path) != expected[name]["sha256"]:
            raise ValueError(f"{name} differs from the signed file")
    return found


def check_app_signatures(app: Path, record: dict, signing: dict, scratch: Path) -> int:
    """Windows accepts every PE file's signature, by the signer recorded."""
    found = check_inventory(app, signing)
    listed = {item["path"]: item for item in signing["files"]}
    results = signatures(list(found.values()), scratch)
    for name, path in found.items():
        check_signature(results[str(path)], record, ours=listed[name]["signed_here"])
    return len(found)


def check_receipt(app: Path, record: dict) -> None:
    """Bind the recipe source and the public inputs the app was built from."""
    receipt = json.loads((app / "build-receipt.json").read_bytes())
    if (
        receipt.get("schema_version") != "sovereign.windows-build.v1"
        or receipt.get("source_revision") != record["source_revision"]
        or receipt.get("source_dirty") is not False
        or receipt.get("inputs") != record["inputs"]
        or receipt.get("distribution") != "unsigned-candidate"
        or receipt.get("library_archive_sha256")
        != record["inputs"]["library"]["sha256"]
        or receipt.get("software", {}).get("source_revision")
        != record["inputs"]["library"]["source_revision"]
    ):
        raise ValueError("app build receipt differs from the reviewed record")


def extract(package: Path, scratch: Path) -> Path:
    """Unpack the MSI with an administrative image: files only, nothing runs."""
    target = scratch / "image"
    target.mkdir()
    msiexec = Path(os.environ["SystemRoot"]) / "System32/msiexec.exe"
    log = scratch / "extract.log"
    result = subprocess.run(  # noqa: S603 - the system installer, fixed arguments
        [
            str(msiexec),
            "/a",
            str(package),
            "/qn",
            f"TARGETDIR={target}",
            "/l*v",
            str(log),
        ],
        check=False,
        timeout=600,
    )
    if result.returncode:
        raise RuntimeError(f"administrative image failed ({result.returncode})")
    apps = [p.parent for p in target.rglob("build-receipt.json")]
    if (
        len(apps) != 1
        or apps[0].name != APP
        or not (apps[0] / "Sovereign.exe").is_file()
    ):
        raise ValueError("unexpected MSI file layout")
    return apps[0]


def qualify_windows():
    """The recipe's own installed-app checks (Windows only: it reads winreg)."""
    spec = importlib.util.spec_from_file_location(
        "qualify_windows", PROJECT / "scripts/qualify_windows.py"
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("qualify_windows.py missing")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def offline_cli(install: Path, scratch: Path) -> dict:
    """Verify, restore and refuse a tampered public PMF vector offline."""
    root = scratch / "offline-cli"
    root.mkdir()
    outside = root / "working-directory"
    outside.mkdir()
    flag = root / "ambient-code-ran"
    (outside / "sitecustomize.py").write_text(
        "import os, pathlib\npathlib.Path(os.environ['TEST_FLAG']).touch()\n"
    )
    environment = {
        **os.environ,
        "PYTHONPATH": str(outside),
        "PYTHONHOME": str(outside / "not-a-runtime"),
        "PYTHONUTF8": "1",
        "TEST_FLAG": str(flag),
    }
    start = (
        "import sys; sys.path.insert(0, sys.argv.pop(1)); "
        "from foxlight_model_preservation.cli import main; "
        "sys.argv[0] = 'model-preserve'; raise SystemExit(main())"
    )

    def cli(*arguments: str, succeeds: bool = True) -> str:
        result = subprocess.run(  # noqa: S603 - the installed runtime, fixed code
            [
                str(install / "python/python.exe"),
                "-I",
                "-B",
                "-c",
                start,
                str(install / "site-packages"),
                *arguments,
            ],
            cwd=outside,
            env=environment,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if (succeeds and result.returncode != 0) or (
            not succeeds and result.returncode != 1
        ):
            raise RuntimeError(result.stdout + result.stderr)
        return result.stdout if succeeds else result.stderr

    cli("--help")
    absent = subprocess.run(  # noqa: S603 - the installed runtime, fixed code
        [
            str(install / "python/python.exe"),
            "-I",
            "-B",
            "-c",
            "import importlib.util, sys; sys.path.insert(0, sys.argv[1]); "
            "raise SystemExit(any(importlib.util.find_spec(n) is not None "
            "for n in ('skulk', 'skulk_capability_sdk')))",
            str(install / "site-packages"),
        ],
        check=False,
        timeout=60,
    )
    if absent.returncode:
        raise ValueError("the independent app contains Skulk or its SDK")
    vector = json.loads((PROJECT / "examples/conformance/pmf-v0.1.json").read_bytes())
    store = root / "store"
    (store / "manifests").mkdir(parents=True)
    (store / "objects/sha256").mkdir(parents=True)
    envelope = base64.b64decode(vector["envelope_base64"])
    (store / "manifests" / (vector["manifest_id"] + ".json")).write_bytes(envelope)
    for identity, encoded in vector["objects_base64"].items():
        (store / "objects/sha256" / identity).write_bytes(base64.b64decode(encoded))
    trust = root / "fixture-public-trust.json"
    trust.write_text(json.dumps(vector["trust"]))
    common = [vector["manifest_id"], "--store", str(store), "--trust", str(trust)]
    verified = json.loads(cli("pmf-verify", *common))
    if (
        verified["verification"] != "complete"
        or verified["authority"] != "owner-capture"
    ):
        raise ValueError("the bundled CLI did not verify the PMF vector")
    restored = root / "restored"
    cli("pmf-restore", *common, "--output", str(restored))
    manifest = vector["manifest"]
    expected = {
        "members/" + member["member_id"] + "/" + item["path"]: base64.b64decode(
            vector["objects_base64"][item["sha256"]]
        )
        for member in manifest["members"]
        for item in member["files"]
    }
    expected.update(
        {
            "documents/" + item["document_id"]: base64.b64decode(
                vector["objects_base64"][item["sha256"]]
            )
            for item in manifest["documents"]
        }
    )
    expected[".pmf/envelope.json"] = envelope
    actual = {
        path.relative_to(restored).as_posix(): path.read_bytes()
        for path in restored.rglob("*")
        if path.is_file()
    }
    if actual != expected:
        raise ValueError("restored files, cards or signed envelope changed")
    identity = manifest["members"][0]["files"][0]["sha256"]
    (store / "objects/sha256" / identity).write_bytes(b"tampered fixture")
    refused = root / "refused-restore"
    failure = json.loads(
        cli("pmf-restore", *common, "--output", str(refused), succeeds=False)
    )
    if not failure.get("code") or refused.exists():
        raise ValueError("a tampered PMF was restored")
    if flag.exists():
        raise ValueError("ambient Python ran inside the bundled runtime")
    return {
        "members": len(manifest["members"]),
        "restored_files": len(expected),
        "original_signed_envelope_and_opaque_cards": True,
        "tampered_copy_refused": True,
        "ambient_python_ignored": True,
        "skulk_or_sdk_required": False,
        "network_denied": False,
    }


def install_and_run(package: Path, record: dict, signing: dict, scratch: Path) -> dict:
    """Install per user on this fresh runner, run it, then remove it."""
    qualify = qualify_windows()
    install = qualify.INSTALL
    logs = scratch / "installer-logs"
    logs.mkdir()
    if install.exists() or qualify.installed_products():
        raise ValueError("verify on a Windows without Sovereign installed")
    qualify.msiexec("/i", str(package), log=logs / "install.log")
    try:
        if not qualify.SHORTCUT.is_file() or len(qualify.installed_products()) != 1:
            raise ValueError("expected one installed Sovereign with a Start menu entry")
        check_receipt(install, record)
        installed = check_app_signatures(install, record, signing, scratch)
        before = qualify.inventory(install)
        if qualify.shell_check(missing=True) != 3:
            raise ValueError(
                "the WebView2 test switch did not report a missing runtime"
            )
        webview2 = qualify.shell_check(missing=False)
        if webview2 not in (0, 3):
            raise ValueError(f"the WebView2 check failed ({webview2})")
        run(
            [
                str(install / "python/python.exe"),
                "-I",
                "-B",
                "-c",
                "import sys; sys.path.insert(0, sys.argv[1]); "
                "import libtorrent, cryptography.hazmat.bindings._rust, pydantic_core, "
                "tkinter; import foxlight_model_preservation, "
                "foxlight_preservation_library.desktop",
                str(install / "site-packages"),
            ]
        )
        qualify.run_library()
        cli = offline_cli(install, scratch)
        if qualify.inventory(install) != before:
            raise ValueError("running the app wrote into its install folder")
    finally:
        qualify.msiexec("/x", str(package), log=logs / "uninstall.log")
    if (install / "Sovereign.exe").exists() or qualify.installed_products():
        raise ValueError("uninstall left the app behind")
    if not qualify.HOME.is_dir():
        raise ValueError("uninstall removed the Library's data")
    return {
        "per_user_install": True,
        "installed_pe_files_signed": installed,
        "webview2": "available" if webview2 == 0 else "absent",
        "native_modules_loaded": True,
        "library_page_served_and_stopped": True,
        "install_folder_unchanged_by_running": True,
        "offline_cli": cli,
        "uninstall_kept_library_data": True,
        "window_opened": False,
        "upgrade_exercised": False,
    }


def verify_package(directory: Path, record: dict, signing: dict, scratch: Path) -> dict:
    """The MSI's signature, every file in it, its receipt, then a real install."""
    package = directory / next(iter(record["artifacts"]))
    check_signature(signatures([package], scratch)[str(package)], record, ours=True)
    app = extract(package, scratch)
    check_receipt(app, record)
    signed = check_app_signatures(app, record, signing, scratch)
    return {
        "msi_signature": "valid, timestamped, validated publisher",
        "pe_files_signed": signed,
        "installed": install_and_run(package, record, signing, scratch),
    }


def main() -> None:
    """Hash only for intake; otherwise produce a verification predicate and sums."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--hash-only", action="store_true")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--scratch", type=Path)
    args = parser.parse_args()
    record = json.loads(RECORD.read_bytes())
    signing_bytes = SIGNING.read_bytes()
    signing = json.loads(signing_bytes)
    check_records(record, signing, signing_bytes)
    check_assets(args.directory, record)
    if args.hash_only:
        print("Exact reviewed MSI and digest accepted")
        return
    if (
        sys.platform != "win32"
        or platform.machine() not in {"AMD64", "x86_64"}
        or args.output is None
        or args.output.exists()
        or args.scratch is None
        or args.scratch.exists()
    ):
        parser.error("verification requires Windows x64 and two new directories")
    revision = run(["git", "-C", str(PROJECT), "rev-parse", "HEAD"]).strip()
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("verification source must be exact")
    args.scratch.mkdir(parents=True)
    checks = verify_package(
        args.directory.resolve(), record, signing, args.scratch.resolve()
    )
    args.output.mkdir(parents=True)
    # The MSI stays immutable in place; the workflow copies it to the output
    # after verification, and the checksum list covers that same inventory.
    (args.output / "windows-release.json").write_bytes(RECORD.read_bytes())
    (args.output / "signing-record.json").write_bytes(signing_bytes)
    predicate = {
        "schema_version": "sovereign.windows-verification.v1",
        "binary_source_revision": record["source_revision"],
        "verification_source_revision": revision,
        "release": record,
        "host": {"os": platform.version(), "architecture": platform.machine()},
        "checks": checks,
        "assertion": "Existing signed MSI verified; not a native build attestation.",
    }
    (args.output / "verification.json").write_text(
        json.dumps(predicate, indent=2) + "\n"
    )
    hashes = {
        **record["artifacts"],
        **{
            name: digest(args.output / name)
            for name in (
                "windows-release.json",
                "signing-record.json",
                "verification.json",
            )
        },
    }
    (args.output / "SHA256SUMS").write_text(
        "".join(f"{value}  {name}\n" for name, value in sorted(hashes.items())),
        newline="\n",
    )
    print(
        json.dumps(
            {
                "accepted": True,
                "binary_source": record["source_revision"],
                "verifier_source": revision,
            }
        )
    )


if __name__ == "__main__":
    main()
