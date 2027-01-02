"""Exercise the installed Core reader with public fixtures and disposable keys.

Run with the hash-locked installation's Python in isolated mode. No weights,
credentials, network access, model execution or persistent enrollment are needed.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import secrets
import sys
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey
from pydantic import ValidationError

import foxlight_model_preservation as core
from foxlight_model_preservation.kits import export_kit, import_kit
from foxlight_model_preservation.models import TRUST_V1, TRUST_V2, PreservationError
from foxlight_model_preservation.pmf import (
    restore_pmf,
    sign_pmf_manifest,
    verify_pmf_manifest,
)
from foxlight_model_preservation.signing import (
    create_key,
    load_key,
    load_trust,
    public_record,
    sign_payload,
)
from foxlight_model_preservation.storage import manifest_path, object_path
from foxlight_model_preservation.verifier import load_runtime_policy, verify_for_runtime

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "examples/conformance"
PROJECT = "foxlight-model-preservation"


def _require(ok: bool, reason: str) -> None:
    if not ok:
        raise RuntimeError(reason)


def _installed(revision: str) -> dict[str, object]:
    prefix = Path(sys.prefix).resolve()
    package = Path(core.__file__).resolve().parent
    _require(
        sys.flags.isolated and package.is_relative_to(prefix),
        "use installed Python with -I",
    )
    receipt = json.loads((prefix / "sovereign-install.json").read_bytes())
    entries = [receipt, *receipt["components_installed"]]
    (component,) = [item for item in entries if item["project"] == PROJECT]
    _require(
        receipt["source_revision"] == component["source_revision"] == revision
        and version(PROJECT) == component["version"],
        "unexpected reader revision or version",
    )
    archive = prefix / "sovereign-release" / component["wheel"]
    fingerprint = hashlib.sha256(archive.read_bytes()).hexdigest()
    _require(fingerprint == component["wheel_sha256"], "retained Core wheel changed")
    with ZipFile(archive) as wheel:
        for name in wheel.namelist():
            if name.startswith("foxlight_model_preservation/") and name.endswith(".py"):
                _require(
                    (package.parent / name).read_bytes() == wheel.read(name),
                    f"installed reader differs from wheel at {name}",
                )
    return {
        "source_revision": revision,
        "core_sha256": fingerprint,
        "profile": receipt["requirements_profile"],
        "offline_install": receipt["offline"],
    }


def _wire(record: dict) -> bytes:
    return json.dumps(record, sort_keys=True, separators=(",", ":")).encode()


def _cases(vector: dict) -> int:
    cases = vector["cases"]
    _require(
        len({entry["name"] for entry in cases}) == len(cases) >= 17,
        "missing or duplicate RFC cases",
    )
    for entry in cases:
        profile = _wire(vector["profiles"][entry["profile"]])
        signed = _wire(vector["envelopes"][entry["envelope"]])
        try:
            trust = load_trust(profile)
            verify_pmf_manifest(signed, trust, vector["manifest_id"])
        except (PreservationError, ValidationError):
            decision = "reject"
        else:
            decision = "accept"
        _require(
            decision == entry["expect"], f"unexpected decision for {entry['name']}"
        )
    return len(cases)


def _recover(root: Path, vector: dict, name: str, profile: str) -> None:
    original = json.loads((FIXTURES / "pmf-v0.1.json").read_bytes())
    identity = original["manifest_id"]
    _require(identity == vector["manifest_id"], "PMF identity changed")
    signed = _wire(vector["envelopes"][name])
    trust = load_trust(_wire(vector["profiles"][profile]))
    store = root / "store"
    for key, data in original["objects_base64"].items():
        path = store / object_path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(base64.b64decode(data, validate=True))
    source = store / manifest_path(identity)
    source.parent.mkdir()
    source.write_bytes(signed)
    kit = root / "test.foxkit"
    export_kit(store, identity, trust, kit)
    imported = root / "import"
    import_kit(kit, imported, trust=trust, expected_manifest_id=identity)
    restored = root / "restored"
    manifest = restore_pmf(imported, identity, trust, restored)
    _require(
        (restored / ".pmf/envelope.json").read_bytes() == signed, "lost signed wrapper"
    )
    for member in manifest.members:
        for file in member.files:
            contents = (
                restored / "members" / member.member_id / file.path
            ).read_bytes()
            _require(
                hashlib.sha256(contents).hexdigest() == file.sha256,
                "restored file changed",
            )
    for doc in manifest.documents:
        contents = (restored / "documents" / doc.document_id).read_bytes()
        _require(
            hashlib.sha256(contents).hexdigest() == doc.sha256,
            "restored evidence changed",
        )
    if name == "legacy":
        # Reader-first rollout must leave the default signing format unchanged.
        key_path = root / "disposable.pem"
        password = secrets.token_hex(32).encode("ascii")
        local = create_key(key_path, password)
        written_id, encoded = sign_pmf_manifest(
            manifest, (load_key(key_path, password),)
        )
        _require(
            local.schema_version == TRUST_V1 and written_id == identity,
            "legacy writer changed",
        )
        _require(
            set(json.loads(encoded)["signatures"][0]) == {"keyid", "sig"},
            "unexpected writer fields",
        )
        verify_pmf_manifest(encoded, local, identity)


def _admission(root: Path) -> None:
    vector = json.loads((FIXTURES / "verified-weights-v1.json").read_bytes())
    release = vector["release"]
    for name, data in release["files_base64"].items():
        _require(Path(name).name == name, "expected a flat release fixture")
        (root / name).write_bytes(base64.b64decode(data, validate=True))
    envelope = release["envelope"]
    pq = MLDSA65PrivateKey.generate()
    public = public_record(pq)
    policy = vector["policy"]
    profile = policy["publisher_roots"][release["payload"]["publisher_id"]]
    profile.update(
        schema_version=TRUST_V2,
        threshold=1,
        minimum_signatures={"ed25519": 1, "ml-dsa-65": 1},
    )
    profile["keys"].append(public.model_dump(mode="json"))
    enrolled = load_runtime_policy(_wire(policy))
    payload = base64.b64decode(envelope["payload"], validate=True)
    extra = sign_payload(payload, (pq,), envelope["payloadType"])
    added = extra.signatures[0].model_dump(mode="json")
    dual = [*envelope["signatures"], added]
    for signatures, expected in (
        (dual, "allow"),
        (dual[:1], "deny"),
        (dual[1:], "deny"),
    ):
        decision = verify_for_runtime(
            root,
            enrolled,
            envelope_bytes=_wire({**envelope, "signatures": signatures}),
            expected_manifest_id=release["manifest_id"],
        )
        _require(
            decision.decision == expected and decision.allowed == (expected == "allow"),
            "unexpected runtime admission",
        )


def main() -> None:
    """Verify the selected package, PMF recovery and RFC-003 admission offline."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", required=True)
    args = parser.parse_args()
    qualify_reader(_installed(args.revision))


def qualify_reader(result: dict[str, object]) -> None:
    """Run the same offline checks in a verified installation or native bundle."""
    vector = json.loads((ROOT / "docs/rfcs/vectors/pq/pmf-pq-v0.2.json").read_bytes())
    result["python"] = sys.version.split()[0]
    result["rfc_cases"] = _cases(vector)
    with TemporaryDirectory(prefix="sovereign-reader-") as folder:
        root = Path(folder)
        _recover(root / "legacy", vector, "legacy", "legacy_v1")
        _recover(root / "hybrid", vector, "hybrid", "hybrid_v2")
        model = root / "model"
        model.mkdir()
        _admission(model)
    result.update(
        legacy_and_hybrid_recovery=True,
        legacy_writer=True,
        required_signatures_enforced=True,
    )
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
