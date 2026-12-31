"""Offline registry companion conformance with independent synthetic signers."""

import base64
import json
from datetime import timedelta

import pytest
from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey
from securesystemslib.signer import CryptoSigner
from test_cards_proofs import NOW, Repository

from foxlight_model_preservation.models import PreservationError
from foxlight_model_preservation.registry_pq import (
    create_registry_proof_v2,
    verify_registry_proof_v2,
)
from foxlight_model_preservation.registry_proof import (
    VersionFloor,
    verify_registry_proof,
)
from foxlight_model_preservation.signing import digest, encode_record


def _json(obj):
    return (json.dumps(obj, indent=2, sort_keys=True) + "\n").encode()


def _public(key):
    return key.public_key().public_bytes_raw()


def _id(key):
    return digest(_public(key))


def _keys(*keys):
    return {
        _id(k): {
            "algorithm": "ml-dsa-65",
            "public": base64.b64encode(_public(k)).decode(),
        }
        for k in keys
    }


def _sign(name, data, key, context=b"foxlight-pq-companion-v1"):
    message = b"foxlight-pq-companion-v1\n" + name.encode() + b"\n" + data
    return _json(
        {
            "format": "foxlight-pq-companion-v1",
            "name": name,
            "signatures": [
                {
                    "algorithm": "ml-dsa-65",
                    "keyid": _id(key),
                    "sig": base64.b64encode(key.sign(message, context)).decode(),
                }
            ],
        }
    )


class HybridRepository(Repository):
    """A real Ed25519 TUF publication with independent offline and online PQ keys."""

    def __init__(self, now=NOW, *, rotate=False):
        super().__init__(catalog=True)
        expires = now + timedelta(days=1)
        self.root.signed.expires = expires
        self.root.sign(self.signers[0])
        current = self.root
        if rotate:
            new_signer = CryptoSigner.generate_ed25519()
            current = self.new_root(2, [new_signer])
            current.signed.expires = expires
            current.sign(new_signer)
            current.sign(self.signers[0], append=True)
            self.root_chain = (current.to_bytes(),)
            self.signers = [new_signer]
        self.refresh(expires=expires)
        self.offline = MLDSA65PrivateKey.generate()
        self.online = MLDSA65PrivateKey.generate()
        self.pq_root = _json(
            {
                "format": "skulk-pq-root-v1",
                "feed": "registry.foxlight.ai",
                "threshold": 1,
                "keys": _keys(self.offline),
            }
        )
        self.companions = {}
        for role, metadata in [
            ("root", current),
            ("snapshot", self.snapshot),
            ("targets", self.targets),
            ("timestamp", self.timestamp),
        ]:
            name = f"{metadata.signed.version}.{role}.json"
            key = self.offline if role == "root" else self.online
            self.companions[name] = _sign(name, metadata.to_bytes(), key)
        online = {"threshold": 1, "keyids": [_id(self.online)]}
        self.sign_policy(
            {
                "format": "foxlight-pq-policy-v1",
                "feed": "registry.foxlight.ai",
                "version": 7,
                "expires": expires.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "required": False,
                "keys": _keys(self.offline, self.online),
                "roles": {
                    "root": {"threshold": 1, "keyids": [_id(self.offline)]},
                    "timestamp": online,
                    "snapshot": online,
                    "targets": online,
                },
            }
        )

    def sign_policy(self, policy):
        self.policy = _json(policy)
        self.companions["pq/policy.json"] = _sign(
            "pq/policy.json", self.policy, self.offline, b"foxlight-pq-policy-v1"
        )

    def hybrid_proof(self):
        return create_registry_proof_v2(
            self.proof(), policy=self.policy, companions=self.companions
        )

    def check(self, **kwargs):
        return verify_registry_proof_v2(
            encode_record(self.hybrid_proof()),
            self.root.to_bytes(),
            self.card.card_id,
            trusted_pq_root=self.pq_root,
            reference_time=NOW,
            **kwargs,
        )


@pytest.mark.parametrize("rotate", [False, True])
def test_hybrid_fresh_proof_and_no_implicit_fallback(rotate):
    repo = HybridRepository(rotate=rotate)
    result = repo.check(minimum_policy_version=7, known_roots=repo.root_chain)
    assert result.card == repo.card
    assert result.report.versions.root == (2 if rotate else 1)
    assert result.report.provenance == "community"
    assert result.policy_sha256 == digest(repo.policy)
    assert result.policy_version == 7
    assert repo.verify().card == repo.card
    with pytest.raises(ValueError):
        verify_registry_proof(
            encode_record(repo.hybrid_proof()),
            repo.root.to_bytes(),
            repo.card.card_id,
            reference_time=NOW,
        )
    with pytest.raises(PreservationError):
        verify_registry_proof_v2(
            encode_record(repo.proof()),
            repo.root.to_bytes(),
            repo.card.card_id,
            trusted_pq_root=repo.pq_root,
            reference_time=NOW,
        )


def test_tuf_verification_and_receiver_floors_come_first():
    repo = HybridRepository()
    with pytest.raises(PreservationError, match="policy below"):
        repo.check(minimum_policy_version=8)
    repo.pq_root = b"{}"
    with pytest.raises(PreservationError, match="rollback floors"):
        repo.check(minimum_versions=VersionFloor(timestamp=3))
    repo.target += b" "
    with pytest.raises(PreservationError, match="registry proof verification failed"):
        repo.check()


@pytest.mark.parametrize(
    "role",
    [
        "1.root.json",
        "2.timestamp.json",
        "3.snapshot.json",
        "4.targets.json",
        "pq/policy.json",
    ],
)
def test_companions_required_even_for_optional_policy(role):
    repo = HybridRepository()
    doc = json.loads(encode_record(repo.hybrid_proof()))
    doc["companions"].pop(role)
    with pytest.raises(PreservationError):
        verify_registry_proof_v2(
            _json(doc),
            repo.root.to_bytes(),
            repo.card.card_id,
            trusted_pq_root=repo.pq_root,
            reference_time=NOW,
        )
    with pytest.raises(PreservationError, match="missing companion"):
        repo.companions["other"] = repo.companions.pop(role)
        repo.check()


@pytest.mark.parametrize(
    "fault",
    [
        "wrong_root",
        "wrong_feed",
        "wrong_context",
        "mismatched_key",
        "role_key",
        "renamed",
        "expired",
        "naive",
        "timestamp_absent",
        "altered_bytes",
        "duplicate_signature",
        "duplicate_id",
        "undefined_publisher",
        "impossible_threshold",
        "policy_bytes",
        "policy_duplicate",
        "unknown_algorithm",
    ],
)
def test_hybrid_rejects_invalid_evidence(fault):
    repo = HybridRepository()
    policy = json.loads(repo.policy)
    name = "2.timestamp.json"
    if fault == "wrong_root":
        repo.pq_root = HybridRepository().pq_root
    elif fault == "wrong_feed":
        policy["feed"] = "skulkapps.foxlight.ai"
    elif fault == "wrong_context":
        repo.companions[name] = _sign(
            name, repo.timestamp.to_bytes(), repo.online, b"foxlight-pq-policy-v1"
        )
    elif fault == "mismatched_key":
        policy["keys"][_id(repo.online)] = policy["keys"][_id(repo.offline)]
    elif fault == "role_key":
        repo.companions[name] = _sign(name, repo.timestamp.to_bytes(), repo.offline)
    elif fault == "renamed":
        repo.companions[name] = repo.companions["3.snapshot.json"]
    elif fault == "expired":
        policy["expires"] = NOW.isoformat()
    elif fault == "naive":
        policy["expires"] = "2099-01-01T00:00:00"
    elif fault == "timestamp_absent":
        del policy["roles"]["timestamp"]
    elif fault == "altered_bytes":
        repo.companions[name] = _sign(
            name, repo.timestamp.to_bytes() + b" ", repo.online
        )
    elif fault == "duplicate_signature":
        policy["roles"]["timestamp"] = {
            "threshold": 2,
            "keyids": [_id(repo.online), _id(repo.offline)],
        }
        companion = json.loads(repo.companions[name])
        companion["signatures"] *= 2
        repo.companions[name] = _json(companion)
    elif fault == "duplicate_id":
        policy["roles"]["timestamp"]["keyids"] *= 2
    elif fault == "undefined_publisher":
        policy["roles"]["publisher"] = {"threshold": 1, "keyids": ["0" * 64]}
    elif fault == "impossible_threshold":
        policy["roles"]["timestamp"]["threshold"] = 2
    elif fault == "unknown_algorithm":
        companion = json.loads(repo.companions[name])
        companion["signatures"][0]["algorithm"] = "future"
        repo.companions[name] = _json(companion)
    repo.sign_policy(policy)
    if fault == "policy_bytes":
        repo.policy += b" "
    if fault == "policy_duplicate":
        repo.policy = b'{"version":5,' + repo.policy[1:]
        repo.companions["pq/policy.json"] = _sign(
            "pq/policy.json", repo.policy, repo.offline, b"foxlight-pq-policy-v1"
        )
    with pytest.raises(PreservationError):
        repo.check()


def test_distinct_threshold_signatures_and_required_policy():
    repo = HybridRepository()
    policy = json.loads(repo.policy)
    policy["required"] = True
    policy["roles"]["timestamp"] = {
        "threshold": 2,
        "keyids": [_id(repo.online), _id(repo.offline)],
    }
    repo.sign_policy(policy)
    name = "2.timestamp.json"
    doc = json.loads(repo.companions[name])
    doc["signatures"].extend(
        json.loads(_sign(name, repo.timestamp.to_bytes(), repo.offline))["signatures"]
    )
    repo.companions[name] = _json(doc)
    assert repo.check().card == repo.card
