"""Format dispatch for authenticated archives; no runtime/card interpretation."""

from __future__ import annotations

import os
from pathlib import Path

from .models import (
    MAX_METADATA_BYTES,
    FileIdentity,
    Manifest,
    PreservationError,
    TrustProfile,
)
from .operations import OperationControl
from .pmf import verify_pmf_manifest
from .pmf_models import PMF_TYPE, PMFManifest, pmf_objects
from .signing import (
    Envelope,
    SigningKey,
    canonical_bytes,
    decode_base64,
    digest,
    encode_record,
    public_record,
    sign_payload,
    strict_json,
    verified_signers,
    verify_manifest,
)
from .storage import (
    atomic_bytes,
    directory,
    manifest_path,
    object_path,
    open_file,
    read_metadata,
    unique_objects,
    verify_object,
    writer_lock,
)

ArchiveManifest = Manifest | PMFManifest


def verify_archive_manifest(
    envelope: bytes, trust: TrustProfile, expected_manifest_id: str
) -> ArchiveManifest:
    """Dispatch explicit signing domains, retaining exact identity and trust checks.

    Unknown domains are refused by the legacy verifier. Never retry a failed
    PMF verification as another format, or reinterpret a signed payload.
    """
    signed = Envelope.model_validate_json(canonical_bytes(strict_json(envelope)))
    if signed.payloadType == PMF_TYPE:
        return verify_pmf_manifest(envelope, trust, expected_manifest_id)
    return verify_manifest(envelope, trust, expected_manifest_id)


def archive_objects(manifest: ArchiveManifest) -> tuple[FileIdentity, ...]:
    """Return each exact object once, including PMF's opaque source documents."""
    if isinstance(manifest, PMFManifest):
        return tuple({file.sha256: file for file in pmf_objects(manifest)}.values())
    return unique_objects(manifest)


def verify_archive_contents(
    store: Path, manifest_id: str, trust: TrustProfile, control: OperationControl
) -> ArchiveManifest:
    """Verify a legacy or PMF archive inside a caller-owned operation.

    Network serving and export paths use this so a PMF archive is checked as
    completely as a preservation-v1 bundle: every member file and every source
    document object is hashed before anything is published or listed.
    """
    control.phase("checking")
    with directory(store) as source:
        manifest = verify_archive_manifest(
            read_metadata(source, manifest_path(manifest_id)), trust, manifest_id
        )
        for file in archive_objects(manifest):
            verify_object(source, file, control=control)
        return manifest


def published_archive_manifest(
    store: Path, manifest_id: str, trust: TrustProfile
) -> ArchiveManifest:
    """The verified manifest of a tree whose writer hashed every object first.

    Only for a tree this process just published after hashing each object
    (``import_preservation(consume=True)``): the signed manifest, its trust and
    every object's size are checked, without reading the bytes a second time.
    """
    with directory(store) as source:
        manifest = verify_archive_manifest(
            read_metadata(source, manifest_path(manifest_id)), trust, manifest_id
        )
        for file in archive_objects(manifest):
            with open_file(source, object_path(file.sha256)) as stream:
                if os.fstat(stream.fileno()).st_size != file.size:
                    raise PreservationError(
                        "stored object failed integrity verification"
                    )
        return manifest


def verify_archive(
    store: Path,
    manifest_id: str,
    trust: TrustProfile,
    *,
    control: OperationControl | None = None,
) -> ArchiveManifest:
    """Authenticate a selected legacy or PMF archive and hash every actual object."""
    with (control or OperationControl()).operation("verify") as active:
        return verify_archive_contents(store, manifest_id, trust, active)


def reattest_archive(
    store: Path,
    manifest_id: str,
    trust: TrustProfile,
    keys: tuple[SigningKey, ...],
    *,
    target_trust: TrustProfile,
    expected_envelope_sha256: str | None = None,
    control: OperationControl | None = None,
) -> ArchiveManifest:
    """Add enrolled signatures to a verified archive without changing its identity.

    Authenticate the old and proposed outer envelopes under independent policies.
    Retain embedded source documents and signatures from other signers. Never
    persist private keys or alter the operator's enrolled trust.
    """
    ids = {public_record(key).key_id for key in keys}
    eligible = {key.key_id for key in target_trust.keys} - set(
        target_trust.revoked_keys
    )
    if not ids or len(ids) != len(keys) or not ids <= eligible:
        raise PreservationError("supply distinct active target signing keys")
    path = manifest_path(manifest_id)
    with (
        (control or OperationControl()).operation("reattest") as active,
        directory(store) as root,
        writer_lock(root),
    ):
        active.phase("checking")
        original = read_metadata(root, path)
        if (
            expected_envelope_sha256 is not None
            and digest(original) != expected_envelope_sha256
        ):
            raise PreservationError("archive differs from the reviewed envelope")
        manifest = verify_archive_manifest(original, trust, manifest_id)
        for file in archive_objects(manifest):
            verify_object(root, file, control=active)
        envelope = Envelope.model_validate_json(original)
        payload = decode_base64(envelope.payload)
        signed, _ = verified_signers(envelope, payload, target_trust)
        pending = ids - signed
        if not pending:
            verify_archive_manifest(original, target_trust, manifest_id)
            return manifest
        retained = tuple(s for s in envelope.signatures if s.keyid not in pending)
        if len(retained) + len(pending) > 32:
            raise PreservationError("re-attestation exceeds signature limit")
        active.checkpoint()
        added = sign_payload(
            payload,
            tuple(key for key in keys if public_record(key).key_id in pending),
            envelope.payloadType,
        )
        updated = encode_record(
            envelope.model_copy(update={"signatures": retained + added.signatures})
        )
        if len(updated) > MAX_METADATA_BYTES:
            raise PreservationError("re-attestation exceeds metadata limit")
        verify_archive_manifest(updated, trust, manifest_id)
        verify_archive_manifest(updated, target_trust, manifest_id)
        active.phase("publishing")
        if read_metadata(root, path) != original:
            raise PreservationError("archive changed during re-attestation")
        atomic_bytes(root, path, updated)
        active.mark_committed()
        return manifest
