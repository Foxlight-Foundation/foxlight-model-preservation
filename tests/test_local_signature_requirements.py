"""Independent desktop review of the published Draft 0.2 hybrid PMF."""

import base64
import json
from pathlib import Path

import pytest
from test_local_handoffs import review
from test_local_owner import finish, submit

from foxlight_model_preservation.invitations import create_invitation
from foxlight_model_preservation.kits import export_kit
from foxlight_model_preservation.local_host.owner import LocalOwner
from foxlight_model_preservation.models import PreservationError
from foxlight_model_preservation.signing import encode_record, load_trust
from foxlight_model_preservation.storage import manifest_path, object_path


def test_hybrid_review_and_recovery_require_both_algorithms(tmp_path: Path) -> None:
    """The total threshold alone cannot authorize either key to stand in for both."""
    vector = json.loads(Path("docs/rfcs/vectors/pq/pmf-pq-v0.2.json").read_bytes())
    original = json.loads(Path("examples/conformance/pmf-v0.1.json").read_bytes())
    identity = vector["manifest_id"]
    profile = vector["profiles"]["hybrid_minimums_threshold_1_v2"]
    trust = load_trust(json.dumps(profile).encode())
    store = tmp_path / "store"
    for sha, data in original["objects_base64"].items():
        path = store / object_path(sha)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(base64.b64decode(data))
    manifest = store / manifest_path(identity)
    manifest.parent.mkdir()
    manifest.write_bytes(json.dumps(vector["envelopes"]["hybrid"]).encode())
    kit = tmp_path / "copy.foxkit"
    export_kit(store, identity, trust, kit)
    invitation = create_invitation(store, identity, trust, ("https://mirror.example",))

    owner = LocalOwner(tmp_path / "recipient")
    try:
        preview = review(owner, encode_record(invitation))
        request = {
            "kind": "source_receive",
            "reference_job_id": preview["reference_job_id"],
            "keys": preview["keys"],
            "allow_http": False,
            "allow_private": False,
            "max_bytes": preview["size_bytes"],
        }
        for key in preview["keys"]:
            with pytest.raises(PreservationError, match="trust policy"):
                owner.control("plan", {**request, "keys": [key]})
        receive = owner.control("plan", request)
        data = kit.read_bytes()
        upload = owner.control("upload-create", {"size_bytes": len(data)})
        owner.upload(upload["upload_id"], 0, data)
        plan = owner.control(
            "plan", {"kind": "kit_import", "upload_id": upload["upload_id"]}
        )
        assert not owner.read()["jobs"]
        job = finish(owner, submit(owner, plan))
        assert job["state"] == "succeeded"
        recovery = owner.control("copy-recovery-info", {"copy_id": job["copy_id"]})
        for response in (preview, receive, plan, recovery):
            assert response["manifest_id"] == identity
            assert response["keys"] == [key.key_id for key in trust.keys]
            assert response["threshold"] == 1
            assert response["minimum_signatures"] == {"ed25519": 1, "ml-dsa-65": 1}
            assert "trust" not in response
    finally:
        owner.close()
