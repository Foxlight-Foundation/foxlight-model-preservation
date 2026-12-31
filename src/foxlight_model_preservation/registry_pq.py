"""Opt-in offline hybrid registry proofs for one exact card publication.

The signed policy and companions use the registry feed protocol, independent
of DSSE capture keys. Verify the original TUF chain first. Like the feed
reader, check the final root. Retired roots may predate companions.
Require all four final role companions even during optional rollout.
No networking, state updates, implicit enrollment or fallback to v1.
"""

from __future__ import annotations

import base64
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, final

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PublicKey
from pydantic import Field

from .cards import ModelCardEnvelope, identity_json
from .models import MAX_METADATA_BYTES, Digest, PreservationError, Record
from .registry_proof import (
    ProofReport,
    RegistryProof,
    VersionFloor,
    verify_registry_proof,
)
from .signing import decode_base64, digest, encode_record, strict_json

_POLICY = "pq/policy.json"
_LIMIT = 256 * 1024
_COMPANION_CONTEXT = b"foxlight-pq-companion-v1"
_POLICY_CONTEXT = b"foxlight-pq-policy-v1"


@final
class RegistryProofV2(Record):
    """A v1 proof plus exact base64 policy and companions keyed by signed name."""

    schema_version: Literal["foxlight.registry-proof.v2"]
    classical: RegistryProof
    policy: str
    companions: dict[str, str] = Field(min_length=5, max_length=5)


@dataclass(frozen=True)
class VerifiedRegistryProofV2:
    """A fresh verified publication and its authenticated receiver policy floor."""

    card: ModelCardEnvelope
    report: ProofReport
    policy_version: int
    policy_sha256: str


class _Key(Record):
    algorithm: Literal["ml-dsa-65"]
    public: str


class _Root(Record):
    format: Literal["skulk-pq-root-v1"]
    feed: Literal["registry.foxlight.ai"]
    threshold: int = Field(ge=1)
    keys: dict[Digest, _Key] = Field(min_length=1)


class _Role(Record):
    keyids: tuple[Digest, ...] = Field(min_length=1)
    threshold: int = Field(ge=1)


class _Roles(Record):
    root: _Role
    timestamp: _Role
    targets: _Role
    snapshot: _Role
    publisher: _Role | None = None


class _Policy(Record):
    format: Literal["foxlight-pq-policy-v1"]
    feed: Literal["registry.foxlight.ai"]
    version: int = Field(ge=1)
    expires: str
    required: bool
    keys: dict[Digest, _Key] = Field(min_length=1)
    roles: _Roles


class _Signature(Record):
    algorithm: str
    keyid: str
    sig: str


class _Companion(Record):
    format: Literal["foxlight-pq-companion-v1"]
    name: str
    signatures: tuple[_Signature, ...] = Field(min_length=1, max_length=64)


def _keys(entries: dict[str, _Key]) -> dict[str, MLDSA65PublicKey]:
    keys: dict[str, MLDSA65PublicKey] = {}
    for keyid, entry in entries.items():
        raw = base64.b64decode(entry.public, validate=True)
        if len(raw) != 1952 or digest(raw) != keyid:
            raise PreservationError("invalid registry ML-DSA-65 key fingerprint")
        keys[keyid] = MLDSA65PublicKey.from_public_bytes(raw)
    return keys


def _verify_companion(
    proof: RegistryProofV2,
    name: str,
    data: bytes,
    keys: dict[str, MLDSA65PublicKey],
    threshold: int,
) -> None:
    if name not in proof.companions:
        raise PreservationError(f"missing companion for {name}")
    raw = decode_base64(proof.companions[name])
    strict_json(raw, maximum_bytes=_LIMIT)
    doc = _Companion.model_validate_json(raw)
    if doc.name != name:
        raise PreservationError(f"wrong companion name for {name}")
    message = _COMPANION_CONTEXT + b"\n" + name.encode("ascii") + b"\n" + data
    context = _POLICY_CONTEXT if name == _POLICY else _COMPANION_CONTEXT
    accepted: set[str] = set()
    for entry in doc.signatures:
        key = keys.get(entry.keyid)
        if key is None or entry.keyid in accepted or entry.algorithm != "ml-dsa-65":
            continue
        try:
            signature = base64.b64decode(entry.sig, validate=True)
            key.verify(signature, message, context)
        except (ValueError, InvalidSignature):
            continue
        accepted.add(entry.keyid)
    if len(accepted) < threshold:
        raise PreservationError(f"registry PQ threshold not met for {name}")


def create_registry_proof_v2(
    proof: RegistryProof, *, policy: bytes, companions: Mapping[str, bytes]
) -> RegistryProofV2:
    """Package unverified bytes. Companion names exclude the .mldsa suffix.

    Supply pq/policy.json and <version>.<role>.json companions for the
    final root, timestamp, snapshot and targets. Neither trust pin travels
    with the proof. Use verify_registry_proof_v2 before trusting the result.
    """
    if len(companions) != 5:
        raise PreservationError("expected five registry companions")
    for raw in (policy, *companions.values()):
        strict_json(raw, maximum_bytes=_LIMIT)
    result = RegistryProofV2(
        schema_version="foxlight.registry-proof.v2",
        classical=proof,
        policy=base64.b64encode(policy).decode("ascii"),
        companions={
            name: base64.b64encode(data).decode("ascii")
            for name, data in companions.items()
        },
    )
    if len(encode_record(result)) > MAX_METADATA_BYTES:
        raise PreservationError("encoded proof exceeds metadata limit")
    return result


def verify_registry_proof_v2(
    data: bytes,
    trusted_root: bytes,
    expected_card_id: str,
    *,
    trusted_pq_root: bytes,
    minimum_policy_version: int = 1,
    minimum_versions: VersionFloor | None = None,
    known_roots: tuple[bytes, ...] = (),
    reference_time: datetime | None = None,
) -> VerifiedRegistryProofV2:
    """Verify fresh TUF and ML-DSA evidence under independent receiver pins.

    Supply a skulk-pq-root-v1 registry root from outside the archive. Retain
    the returned policy version and TUF versions as floors on later checks.
    No historical mode or unauthenticated policy can relax these requirements.
    """
    if type(minimum_policy_version) is not int or minimum_policy_version < 1:
        raise PreservationError("invalid registry policy version floor")
    now = reference_time or datetime.now(UTC)
    try:
        proof = RegistryProofV2.model_validate_json(identity_json(strict_json(data)))
        classical = proof.classical
        verified = verify_registry_proof(
            encode_record(classical),
            trusted_root,
            expected_card_id,
            minimum_versions=minimum_versions,
            known_roots=known_roots,
            reference_time=now,
        )
        strict_json(trusted_pq_root, maximum_bytes=_LIMIT)
        root = _Root.model_validate_json(trusted_pq_root)
        raw = decode_base64(proof.policy)
        strict_json(raw, maximum_bytes=_LIMIT)
        _verify_companion(proof, _POLICY, raw, _keys(root.keys), root.threshold)
        policy = _Policy.model_validate_json(raw)
        if policy.version < minimum_policy_version:
            raise PreservationError("registry policy below receiver version floor")
        expires = datetime.fromisoformat(policy.expires)
        if expires.tzinfo is None or expires <= now:
            raise PreservationError("invalid or expired registry policy")
        keys = _keys(policy.keys)
        roles = policy.roles
        for assignment in (
            roles.root,
            roles.timestamp,
            roles.snapshot,
            roles.targets,
            roles.publisher,
        ):
            if assignment is None:
                continue
            ids = set(assignment.keyids)
            if (
                len(ids) != len(assignment.keyids)
                or assignment.threshold > len(ids)
                or not ids.issubset(keys)
            ):
                raise PreservationError("invalid registry policy role keys")
        version = verified.report.versions
        final_root = (
            decode_base64(classical.root_chain[-1])
            if classical.root_chain
            else trusted_root
        )
        for name, role, payload in (
            (f"{version.root}.root.json", roles.root, final_root),
            (
                f"{version.timestamp}.timestamp.json",
                roles.timestamp,
                decode_base64(classical.timestamp),
            ),
            (
                f"{version.snapshot}.snapshot.json",
                roles.snapshot,
                decode_base64(classical.snapshot),
            ),
            (
                f"{version.targets}.targets.json",
                roles.targets,
                decode_base64(classical.targets),
            ),
        ):
            trusted = {kid: keys[kid] for kid in role.keyids}
            _verify_companion(proof, name, payload, trusted, role.threshold)
        return VerifiedRegistryProofV2(
            verified.card, verified.report, policy.version, digest(raw)
        )
    except PreservationError:
        raise
    except (ValueError, KeyError, UnsupportedAlgorithm) as error:
        raise PreservationError("invalid hybrid registry evidence") from error
