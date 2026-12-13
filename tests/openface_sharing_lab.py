"""Real signed synthetic held copies for OpenFace sharing checks."""

import json

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from foxlight_model_preservation.mirror_intake import retain_local
from foxlight_model_preservation.mirror_models import SourceGrant, Terms
from foxlight_model_preservation.mirror_state import MirrorLedger
from foxlight_model_preservation.models import Recipe, TrustProfile
from foxlight_model_preservation.signing import public_record
from foxlight_model_preservation.storage import pack


def held_copy(home, contents, *, repository, revision):
    source = home / "input"
    for name, data in contents.items():
        target = source / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    recipe = Recipe.model_validate_json(
        json.dumps(
            {
                "schema_version": "foxlight.model-preservation.v1",
                "name": "Synthetic sharing fixture",
                "root_member": "model",
                "workloads": ["test-only"],
                "runtime_requirements": ["not an inference fixture"],
                "members": [
                    {
                        "member_id": "model",
                        "role": "primary",
                        "format": "test-fixture",
                        "origin_repository": repository,
                        "origin_revision": revision,
                        "artifact_identity": "synthetic:sharing",
                        "retained_card": {"verification_class": "legacy"},
                        "intake": {
                            "audience": "public",
                            "license_id": "test-only",
                            "terms_reference": "synthetic-fixture",
                            "decision": "test-only",
                            "notice_paths": [min(contents)],
                        },
                        "files": [{"path": name} for name in sorted(contents)],
                    }
                ],
            }
        )
    )
    key = Ed25519PrivateKey.generate()
    trust = TrustProfile(
        schema_version="foxlight.model-preservation.trust.v1",
        keys=(public_record(key),),
        threshold=1,
        as_of="synthetic-sharing-test",
    )
    origin = home / "origin"
    identity = pack(recipe, {"model": source}, origin, (key,))
    ledger = MirrorLedger.initialize(
        home / "mirror",
        name="Synthetic",
        disk_bytes=2 * 1024**3,
        ingress_daily=32 * 1024**2,
        egress_daily=32 * 1024**2,
        egress_monthly=64 * 1024**2,
        port=0,
    )
    retain_local(
        ledger,
        origin,
        identity,
        SourceGrant(
            trust=trust,
            terms=(Terms(license_id="test-only", terms_reference="synthetic-fixture"),),
        ),
    )
    return ledger, identity
