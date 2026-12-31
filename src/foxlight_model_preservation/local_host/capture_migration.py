"""Offline migration of a local capture, gated by an explicit reader rollout.

The Library keeps its existing journal and source trust. Nothing schedules
this operation. The caller supplies reader readiness and enrollment separately.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from ..archives import reattest_archive
from ..key_custody import signing_session
from ..models import TRUST_V1, TRUST_V2, Digest, PreservationError, Record, TrustProfile
from ..operations import OperationControl
from ..pmf import verify_pmf_manifest
from ..pmf_preservation import PRESERVATION_PROFILE, is_network_pmf
from ..signing import Envelope, decode_base64, digest, encode_record, verified_signers
from ..storage import directory, manifest_path, read_metadata


class CapturePlan(Record):
    """Public metadata only. A plan grants no trust or permission to sign."""

    manifest_id: Digest
    wrapper_sha256: Digest
    original_trust_sha256: Digest
    target_trust_sha256: Digest
    status: Literal["add_signature", "already_signed"]


def plan_capture(
    store: Path,
    manifest_id: str,
    original: TrustProfile,
    target: TrustProfile,
) -> CapturePlan:
    """Inspect one pinned local PMF wrapper without unlocking keys or writing.

    Only the single-key v1 owner carried into a hybrid capture identity can
    add a signature. A separate publisher or a received network copy cannot
    authorize that transition. Full object verification happens at execution.
    """
    minima = target.minimum_signatures
    if (
        original.schema_version != TRUST_V1
        or len(original.keys) != 1
        or original.revoked_keys
        or target.schema_version != TRUST_V2
        or len(target.keys) != 2
        or original.keys[0] not in target.keys
        or target.threshold != 2
        or target.revoked_keys
        or minima is None
        or minima.ed25519 != 1
        or minima.ml_dsa_65 != 1
    ):
        raise PreservationError(
            "migration requires the same owner and hybrid capture trust"
        )
    with directory(store) as root:
        raw = read_metadata(root, manifest_path(manifest_id))
    manifest = verify_pmf_manifest(raw, original, manifest_id)
    if is_network_pmf(manifest) or not any(
        p.profile_id == PRESERVATION_PROFILE
        and p.member_id is None
        and p.documents == ("preservation-envelope",)
        for p in manifest.profiles
    ):
        raise PreservationError("expected a local preservation capture")
    envelope = Envelope.model_validate_json(raw)
    valid, _ = verified_signers(envelope, decode_base64(envelope.payload), target)
    return CapturePlan(
        manifest_id=manifest_id,
        wrapper_sha256=digest(raw),
        original_trust_sha256=digest(encode_record(original)),
        target_trust_sha256=digest(encode_record(target)),
        status="already_signed" if target.satisfied_by(valid) else "add_signature",
    )


def migrate_capture(
    store: Path,
    plan: CapturePlan,
    original: TrustProfile,
    custody: Path,
    password: bytes,
    *,
    expected_generation: str,
    readers_ready: bool = False,
    control: OperationControl | None = None,
) -> TrustProfile:
    """Check the exact plan under the current capture generation and re-attest.

    A successful result verifies the outer envelope under both policies. Keep
    the old source trust for the embedded evidence. Caller-owned policy governs
    enrollment of the separate returned public snapshot for future reads.
    """
    if readers_ready is not True:
        raise PreservationError("upgrade all readers before migrating captures")
    with signing_session(
        custody, "capture", password, expected_generation=expected_generation
    ) as identity:
        if plan != plan_capture(store, plan.manifest_id, original, identity.trust):
            raise PreservationError("capture migration plan changed")
        reattest_archive(
            store,
            plan.manifest_id,
            original,
            (identity.keys[1],),
            target_trust=identity.trust,
            expected_envelope_sha256=plan.wrapper_sha256,
            control=control,
        )
        return identity.trust
