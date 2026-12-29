"""Open Verified Weights Standard (`PMF-Verify v1` & `Verify-Before-Load v1`).

Standalone signing and pre-load verification for open AI
model directories. Supports distinct DSSE domains for upstream publisher
releases and converter claims with authenticated parent releases, optional chunked
SHA-256 Merkle proofs, pinned-handle regular-file verification (refusing
symlinks), and deterministic runtime admission receipts.

This module requires no Skulk runtime, GPU, Hugging Face account, or network
access. The caller must constrain loading to the verified snapshot. Signatures
authenticate claims about bytes, not model behavior or transformation history.
"""

from __future__ import annotations

import hashlib
import os
import stat
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO, Literal, Self, cast, final

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from pydantic import Field, JsonValue, field_validator, model_validator

from . import safefs
from .models import (
    MAX_FILES,
    MAX_METADATA_BYTES,
    MAX_TOTAL_BYTES,
    Digest,
    KeyId,
    PreservationError,
    Record,
    TrustProfile,
    canonical_path,
    check_file_paths,
)
from .operations import OperationControl, OperationError
from .pmf_models import PMF_TYPE, PMFManifest
from .signing import (
    Envelope,
    authenticated_encoding,
    canonical_bytes,
    decode_base64,
    digest,
    encode_record,
    key_identity,
    sign_record,
    strict_json,
)
from .storage import CHUNK_SIZE, directory, open_file, read_metadata

PUBLISHER_RELEASE_VERSION = "pmf.publisher-release.v1"
PUBLISHER_RELEASE_TYPE = "application/vnd.pmf.publisher-release.v1+json"

DERIVATION_RECEIPT_VERSION = "pmf.derivation-receipt.v1"
DERIVATION_RECEIPT_TYPE = "application/vnd.pmf.derivation-receipt.v1+json"

RUNTIME_POLICY_VERSION = "pmf.runtime-policy.v1"
DEFAULT_ENVELOPE_RELPATH = ".pmf/verified-release.json"

MIN_MERKLE_CHUNK_BYTES = 64 * 1024
MAX_MERKLE_CHUNK_BYTES = 64 * 1024 * 1024
DEFAULT_MERKLE_CHUNK_BYTES = 4 * 1024 * 1024

FileRole = Literal[
    "weights",
    "config",
    "tokenizer",
    "chat-template",
    "companion",
    "adapter",
    "license",
    "other",
]

TransformKind = Literal[
    "quantization",
    "format-conversion",
    "fine-tune",
    "adapter",
    "merge",
    "distillation",
]

PolicyMode = Literal["disabled", "observe", "enforce"]

AuthorityClass = Literal[
    "publisher-release",
    "derivation-receipt",
    "owner-capture",
    "none",
]

DenialCode = Literal[
    "unverified_artifact",
    "tampered_bytes",
    "companion_mismatch",
    "untrusted_signer",
    "impersonated_origin",
    "unsupported_critical_feature",
    "revoked_or_expired_trust",
    "policy_unavailable",
]

_WEIGHT_SUFFIXES = (".safetensors", ".gguf", ".bin", ".npz", ".pt", ".pth", ".onnx")
_COMPANION_MARKERS = ("mmproj", "projector", "drafter", "mtp")
_ADAPTER_MARKERS = ("adapter_model", "adapter_config", "lora")
_TOKENIZER_FILES = {
    "tokenizer.json",
    "tokenizer.model",
    "tokenizer_config.json",
    "vocab.json",
    "merges.txt",
    "special_tokens_map.json",
    "spiece.model",
    "added_tokens.json",
}
_CONFIG_FILES = {
    "config.json",
    "generation_config.json",
    "preprocessor_config.json",
    "processor_config.json",
    "model.safetensors.index.json",
    "model_index.json",
}


def _is_power_of_two(value: int) -> bool:
    return value > 0 and (value & (value - 1)) == 0


@final
class ChunkMerkleProof(Record):
    """Domain-separated SHA-256 binary Merkle root over fixed-size chunks."""

    algorithm: Literal["sha256-merkle-v1"] = "sha256-merkle-v1"
    chunk_size: int = Field(ge=MIN_MERKLE_CHUNK_BYTES, le=MAX_MERKLE_CHUNK_BYTES)
    chunk_count: int = Field(ge=1, le=10_000_000)
    root: Digest

    @field_validator("chunk_size")
    @classmethod
    def chunk_size_power_of_two(cls, value: int) -> int:
        """Require power-of-two chunk sizes for deterministic cross-engine hashing."""
        if not _is_power_of_two(value):
            raise PreservationError("merkle chunk_size must be a power of two")
        return value


@final
class VerifiedFileEntry(Record):
    """One file in a signed model closure with exact size, SHA-256, and role."""

    path: str
    size: int = Field(ge=0, le=MAX_TOTAL_BYTES)
    sha256: Digest
    role: FileRole = "other"
    merkle: ChunkMerkleProof | None = None

    _canonical_path = field_validator("path")(canonical_path)

    @model_validator(mode="after")
    def merkle_matches_size(self) -> Self:
        """Keep declared Merkle chunk count consistent with declared byte size."""
        if self.merkle is not None:
            expected_chunks = (
                1
                if self.size == 0
                else (self.size + self.merkle.chunk_size - 1) // self.merkle.chunk_size
            )
            if self.merkle.chunk_count != expected_chunks:
                raise PreservationError("merkle chunk_count disagrees with file size")
        return self


def _validate_closure_files(files: tuple[VerifiedFileEntry, ...]) -> None:
    check_file_paths([entry.path for entry in files])
    total = 0
    for entry in files:
        if entry.path.split("/", 1)[0].casefold() == ".pmf":
            raise PreservationError("closure must not include .pmf metadata files")
        total += entry.size
    if total > MAX_TOTAL_BYTES:
        raise PreservationError("closure total bytes exceed supported limit")


@final
class PublisherRelease(Record):
    """Upstream publisher-signed release closure covering weights and companions."""

    schema_version: Literal["pmf.publisher-release.v1"] = PUBLISHER_RELEASE_VERSION
    model_name: str = Field(min_length=1, max_length=200)
    publisher_id: str = Field(min_length=1, max_length=200)
    version: str = Field(min_length=1, max_length=100)
    license_id: str = Field(min_length=1, max_length=200)
    files: tuple[VerifiedFileEntry, ...] = Field(min_length=1, max_length=MAX_FILES)
    required_features: tuple[str, ...] = Field(default=(), max_length=100)
    annotations: dict[str, JsonValue] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_closure(self) -> Self:
        """Reject duplicate paths, .pmf self-inclusion, or oversize totals."""
        _validate_closure_files(self.files)
        return self


@final
class DerivationParent(Record):
    """Exact upstream parent bound into a signed derivation receipt."""

    manifest_id: Digest
    publisher_id: str = Field(min_length=1, max_length=200)
    relationship: Literal["base-model", "merged-parent", "adapter-base"] = "base-model"


@final
class DerivationReceipt(Record):
    """Signed transformation record for quantizations, conversions, or fine-tunes."""

    schema_version: Literal["pmf.derivation-receipt.v1"] = DERIVATION_RECEIPT_VERSION
    model_name: str = Field(min_length=1, max_length=200)
    converter_id: str = Field(min_length=1, max_length=200)
    parents: tuple[DerivationParent, ...] = Field(min_length=1, max_length=32)
    transform_kind: TransformKind
    transform_tool: str = Field(min_length=1, max_length=200)
    transform_parameters: dict[str, JsonValue] = Field(default_factory=dict)
    license_id: str = Field(min_length=1, max_length=200)
    files: tuple[VerifiedFileEntry, ...] = Field(min_length=1, max_length=MAX_FILES)
    required_features: tuple[str, ...] = Field(default=(), max_length=100)
    annotations: dict[str, JsonValue] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_closure(self) -> Self:
        """Reject duplicate paths, .pmf self-inclusion, or oversize totals."""
        _validate_closure_files(self.files)
        return self


@final
class RuntimeTrustPolicy(Record):
    """Operator-owned policy enforced by conforming runtimes before loading weights."""

    schema_version: Literal["pmf.runtime-policy.v1"] = RUNTIME_POLICY_VERSION
    mode: PolicyMode = "enforce"
    policy_version: int = Field(default=1, ge=1)
    publisher_roots: dict[str, TrustProfile] = Field(default_factory=dict)
    converter_roots: dict[str, TrustProfile] = Field(default_factory=dict)
    owner_capture_roots: tuple[TrustProfile, ...] = Field(default=(), max_length=64)
    allow_derivations: bool = True
    allow_owner_captures: bool = False
    revoked_manifest_ids: tuple[Digest, ...] = Field(default=(), max_length=10_000)
    revoked_key_ids: tuple[KeyId, ...] = Field(default=(), max_length=10_000)
    reject_unlisted_files: bool = True


@final
class FileSystemFingerprint(Record):
    """Pinned OS file identity captured during verification for TOCTOU checks."""

    path: str
    size: int = Field(ge=0)
    dev: int
    ino: int
    mtime_ns: int
    change_time_ns: int


@final
class RuntimeAdmissionReceipt(Record):
    """Deterministic pre-load decision emitted by Verify-Before-Load v1."""

    schema_version: Literal["pmf.runtime-admission.v1"] = "pmf.runtime-admission.v1"
    allowed: bool
    mode: PolicyMode
    decision: Literal["allow", "observe_only", "deny"]
    reason_code: DenialCode | None
    detail: str
    authority_class: AuthorityClass
    manifest_id: Digest | None = None
    signer_key_ids: tuple[str, ...] = ()
    publisher_id: str | None = None
    converter_id: str | None = None
    parent_manifest_ids: tuple[Digest, ...] = ()
    authenticated_parent_publishers: tuple[str, ...] = ()
    capture_manifest_id: Digest | None = None
    verified_files: int = 0
    verified_bytes: int = 0
    policy_version: int = 1
    checked_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    fingerprints: tuple[FileSystemFingerprint, ...] = ()


def classify_file_role(relpath: str) -> FileRole:
    """Classify a canonical model file path into its closure verification role."""
    name = relpath.rsplit("/", 1)[-1].lower()
    if "chat_template" in name:
        return "chat-template"
    if any(marker in name for marker in _ADAPTER_MARKERS):
        return "adapter"
    if any(marker in name for marker in _COMPANION_MARKERS):
        return "companion"
    if name in _TOKENIZER_FILES or name.endswith(".tiktoken"):
        return "tokenizer"
    if name in _CONFIG_FILES or (name.endswith(".json") and "config" in name):
        return "config"
    if name.startswith(("license", "notice", "copying")):
        return "license"
    if name.endswith(_WEIGHT_SUFFIXES):
        return "weights"
    return "other"


def _reduce_merkle_leaves(leaves: list[bytes]) -> str:
    if not leaves:
        return hashlib.sha256(b"\x00").hexdigest()
    level = leaves
    while len(level) > 1:
        next_level: list[bytes] = []
        index = 0
        count = len(level)
        while index < count:
            if index + 1 < count:
                pair = hashlib.sha256(
                    b"\x01" + level[index] + level[index + 1]
                ).digest()
                next_level.append(pair)
            else:
                next_level.append(level[index])
            index += 2
        level = next_level
    return level[0].hex()


def hash_and_merkle_stream(
    stream: BinaryIO,
    *,
    merkle_chunk_size: int | None = None,
    control: OperationControl | None = None,
) -> tuple[int, str, ChunkMerkleProof | None]:
    """Compute exact byte count, SHA-256, and optional Merkle proof in one pass."""
    if merkle_chunk_size is not None:
        if not (
            MIN_MERKLE_CHUNK_BYTES <= merkle_chunk_size <= MAX_MERKLE_CHUNK_BYTES
            and _is_power_of_two(merkle_chunk_size)
        ):
            raise PreservationError("unsupported merkle chunk_size")
    whole = hashlib.sha256()
    total = 0
    leaves: list[bytes] = []
    leaf_hasher = hashlib.sha256(b"\x00") if merkle_chunk_size is not None else None
    leaf_bytes = 0
    read_size = min(CHUNK_SIZE, merkle_chunk_size) if merkle_chunk_size else CHUNK_SIZE

    while True:
        if control is not None:
            control.checkpoint()
        chunk = stream.read(read_size)
        if not chunk:
            break
        whole.update(chunk)
        total += len(chunk)
        if merkle_chunk_size is not None and leaf_hasher is not None:
            offset = 0
            while offset < len(chunk):
                room = merkle_chunk_size - leaf_bytes
                piece = chunk[offset : offset + room]
                leaf_hasher.update(piece)
                leaf_bytes += len(piece)
                offset += len(piece)
                if leaf_bytes == merkle_chunk_size:
                    leaves.append(leaf_hasher.digest())
                    leaf_hasher = hashlib.sha256(b"\x00")
                    leaf_bytes = 0

    merkle_proof: ChunkMerkleProof | None = None
    if merkle_chunk_size is not None and leaf_hasher is not None:
        if leaf_bytes > 0 or not leaves:
            leaves.append(leaf_hasher.digest())
        merkle_proof = ChunkMerkleProof(
            algorithm="sha256-merkle-v1",
            chunk_size=merkle_chunk_size,
            chunk_count=len(leaves),
            root=_reduce_merkle_leaves(leaves),
        )
    return total, whole.hexdigest(), merkle_proof


def _walk_regular_files(root_fd: int, prefix: str = "") -> list[str]:
    """List canonical relative paths under a pinned root, refusing symlinks."""
    found: list[str] = []
    for name in sorted(safefs.list_dir(root_fd)):
        rel = canonical_path(name if not prefix else f"{prefix}/{name}")
        info = safefs.stat_at(root_fd, name, follow=False)
        if rel == ".pmf" and stat.S_ISDIR(info.st_mode):
            continue
        if stat.S_ISLNK(info.st_mode):
            raise PreservationError(f"symlink refused inside verified model dir: {rel}")
        if stat.S_ISDIR(info.st_mode):
            child_fd = safefs.open_dir_at(root_fd, name)
            try:
                found.extend(_walk_regular_files(child_fd, rel))
            finally:
                os.close(child_fd)
        elif stat.S_ISREG(info.st_mode):
            found.append(canonical_path(rel))
        else:
            raise PreservationError(
                f"non-regular file refused inside verified model dir: {rel}"
            )
    return found


def build_file_entries(
    model_dir: Path,
    *,
    include_merkle: bool = False,
    chunk_size: int = DEFAULT_MERKLE_CHUNK_BYTES,
    control: OperationControl | None = None,
) -> tuple[VerifiedFileEntry, ...]:
    """Hash every regular file in ``model_dir`` via pinned handles (no symlinks)."""
    entries: list[VerifiedFileEntry] = []
    with directory(model_dir) as root_fd:
        relpaths = _walk_regular_files(root_fd)
        if not relpaths:
            raise PreservationError("model directory contains no regular files")
        if len(relpaths) > MAX_FILES:
            raise PreservationError("model directory exceeds maximum file count")
        for rel in relpaths:
            with open_file(root_fd, rel) as stream:
                size, sha256, merkle = hash_and_merkle_stream(
                    stream,
                    merkle_chunk_size=chunk_size if include_merkle else None,
                    control=control,
                )
            entries.append(
                VerifiedFileEntry(
                    path=rel,
                    size=size,
                    sha256=sha256,
                    role=classify_file_role(rel),
                    merkle=merkle,
                )
            )
    return tuple(entries)


def sign_publisher_release(
    release: PublisherRelease, keys: tuple[Ed25519PrivateKey, ...]
) -> tuple[str, bytes]:
    """Validate and sign an upstream PublisherRelease in its DSSE domain."""
    if not keys:
        raise PreservationError("at least one signing key is required")
    if release.required_features:
        raise PreservationError("unsupported required publisher-release feature")
    payload = encode_record(release)
    manifest_id = digest(payload)
    envelope = encode_record(sign_record(release, keys, PUBLISHER_RELEASE_TYPE))
    if len(envelope) > MAX_METADATA_BYTES:
        raise PreservationError("signed publisher release exceeds metadata size limit")
    return manifest_id, envelope


def sign_derivation_receipt(
    receipt: DerivationReceipt, keys: tuple[Ed25519PrivateKey, ...]
) -> tuple[str, bytes]:
    """Validate and sign a converter/quantizer DerivationReceipt in its DSSE domain."""
    if not keys:
        raise PreservationError("at least one signing key is required")
    if receipt.required_features:
        raise PreservationError("unsupported required derivation-receipt feature")
    payload = encode_record(receipt)
    manifest_id = digest(payload)
    envelope = encode_record(sign_record(receipt, keys, DERIVATION_RECEIPT_TYPE))
    if len(envelope) > MAX_METADATA_BYTES:
        raise PreservationError("signed derivation receipt exceeds metadata size limit")
    return manifest_id, envelope


def load_runtime_policy(data: bytes) -> RuntimeTrustPolicy:
    """Parse and validate an operator-supplied Verify-Before-Load policy."""
    value = strict_json(data)
    if not isinstance(value, dict) or not {"mode", "schema_version"} <= value.keys():
        raise PreservationError("policy requires explicit mode and version")
    policy = RuntimeTrustPolicy.model_validate_json(canonical_bytes(value))
    all_profiles = (
        *policy.publisher_roots.values(),
        *policy.converter_roots.values(),
        *policy.owner_capture_roots,
    )
    for profile in all_profiles:
        for key in profile.keys:
            raw = decode_base64(key.public_key)
            if len(raw) != 32 or key_identity(raw) != key.key_id:
                raise PreservationError("policy trust key fingerprint mismatch")
    return policy


def _verify_envelope_against_profile(
    envelope: Envelope,
    payload: bytes,
    profile: TrustProfile,
    revoked_keys: frozenset[str],
) -> tuple[tuple[str, ...], bool]:
    """Return verified non-revoked signer key IDs and whether a revoked key signed."""
    message = authenticated_encoding(envelope.payloadType, payload)
    accepted: set[str] = set()
    saw_revoked = False
    for key in profile.keys:
        raw = decode_base64(key.public_key)
        if len(raw) != 32 or key_identity(raw) != key.key_id:
            raise PreservationError("trust key fingerprint mismatch")
        public = Ed25519PublicKey.from_public_bytes(raw)
        for signature in envelope.signatures:
            if signature.keyid != key.key_id:
                continue
            try:
                public.verify(decode_base64(signature.sig), message)
            except (InvalidSignature, PreservationError):
                continue
            if key.key_id in revoked_keys or key.key_id in profile.revoked_keys:
                saw_revoked = True
            else:
                accepted.add(key.key_id)
            break
    return tuple(sorted(accepted)), saw_revoked


def _read_bounded_envelope(
    model_dir: Path,
    *,
    envelope_bytes: bytes | None,
    envelope_path: Path | None,
) -> bytes:
    if envelope_bytes is not None:
        if envelope_path is not None:
            raise PreservationError("choose exactly one envelope source")
        if len(envelope_bytes) > MAX_METADATA_BYTES:
            raise PreservationError("signed envelope exceeds metadata size limit")
        return envelope_bytes
    if envelope_path is not None:
        with directory(envelope_path.parent) as parent:
            return read_metadata(parent, envelope_path.name)
    with directory(model_dir) as root_fd:
        with open_file(root_fd, DEFAULT_ENVELOPE_RELPATH) as stream:
            data = stream.read(MAX_METADATA_BYTES + 1)
    if len(data) > MAX_METADATA_BYTES:
        raise PreservationError("signed envelope exceeds metadata size limit")
    return data


def _verify_closure_on_disk(
    model_dir: Path,
    files: tuple[VerifiedFileEntry, ...],
    *,
    reject_unlisted_files: bool,
    control: OperationControl | None,
) -> tuple[
    DenialCode | None,
    str,
    int,
    int,
    tuple[FileSystemFingerprint, ...],
]:
    expected_by_path = {entry.path: entry for entry in files}
    fingerprints: list[FileSystemFingerprint] = []
    verified_bytes = 0
    try:
        with directory(model_dir) as root_fd:
            if reject_unlisted_files:
                actual_paths = set(_walk_regular_files(root_fd))
                extras = sorted(actual_paths - set(expected_by_path))
                if extras:
                    return (
                        "companion_mismatch",
                        f"unlisted file present in model directory: {extras[0]}",
                        0,
                        0,
                        (),
                    )
            for entry in files:
                try:
                    with open_file(root_fd, entry.path) as stream:
                        fd = stream.fileno()
                        before_stat = os.fstat(fd)
                        if before_stat.st_size != entry.size:
                            raise PreservationError("file length differs from manifest")
                        before_id = safefs.identity(before_stat)
                        before_ctime = safefs.change_time(fd)
                        merkle_size = (
                            entry.merkle.chunk_size
                            if entry.merkle is not None
                            else None
                        )
                        actual_size, actual_sha, actual_merkle = hash_and_merkle_stream(
                            stream,
                            merkle_chunk_size=merkle_size,
                            control=control,
                        )
                        after_stat = os.fstat(fd)
                        after_id = safefs.identity(after_stat)
                        after_ctime = safefs.change_time(fd)
                except OperationError:
                    raise
                except (OSError, PreservationError) as error:
                    code: DenialCode = (
                        "tampered_bytes"
                        if entry.role == "weights"
                        else "companion_mismatch"
                    )
                    return (
                        code,
                        f"missing or unreadable file {entry.path}: {error}",
                        0,
                        0,
                        (),
                    )

                if (
                    before_id != after_id
                    or before_ctime != after_ctime
                    or before_stat.st_size != after_stat.st_size
                ):
                    code = (
                        "tampered_bytes"
                        if entry.role == "weights"
                        else "companion_mismatch"
                    )
                    return (
                        code,
                        f"concurrent file modification during verify: {entry.path}",
                        0,
                        0,
                        (),
                    )

                if actual_size != entry.size or actual_sha != entry.sha256:
                    code = (
                        "tampered_bytes"
                        if entry.role == "weights"
                        else "companion_mismatch"
                    )
                    return (
                        code,
                        f"byte digest mismatch for {entry.role} file: {entry.path}",
                        0,
                        0,
                        (),
                    )

                if entry.merkle is not None:
                    if actual_merkle is None or actual_merkle.root != entry.merkle.root:
                        code = (
                            "tampered_bytes"
                            if entry.role == "weights"
                            else "companion_mismatch"
                        )
                        return (
                            code,
                            f"merkle root mismatch for {entry.role} file: {entry.path}",
                            0,
                            0,
                            (),
                        )

                fingerprints.append(
                    FileSystemFingerprint(
                        path=entry.path,
                        size=after_stat.st_size,
                        dev=after_id[0],
                        ino=after_id[1],
                        mtime_ns=after_stat.st_mtime_ns,
                        change_time_ns=after_ctime,
                    )
                )
                verified_bytes += actual_size
    except OperationError:
        raise
    except (OSError, PreservationError) as error:
        return (
            "companion_mismatch",
            f"unsafe or unreadable model directory: {error}",
            0,
            0,
            (),
        )
    return None, "all files verified", len(files), verified_bytes, tuple(fingerprints)


def check_fingerprints_unchanged(
    model_dir: Path, fingerprints: tuple[FileSystemFingerprint, ...]
) -> bool:
    """Confirm pinned files on disk still match their verified OS identities."""
    try:
        with directory(model_dir) as root_fd:
            for item in fingerprints:
                with open_file(root_fd, item.path) as stream:
                    fd = stream.fileno()
                    info = os.fstat(fd)
                    dev, ino = safefs.identity(info)
                    ctime = safefs.change_time(fd)
                    if (
                        dev != item.dev
                        or ino != item.ino
                        or info.st_size != item.size
                        or info.st_mtime_ns != item.mtime_ns
                        or ctime != item.change_time_ns
                    ):
                        return False
    except (OSError, PreservationError):
        return False
    return True


PMF_VERIFY_PROFILE = "pmf.verify.v1"


class _Refusal(PreservationError):
    def __init__(self, code: DenialCode, detail: str) -> None:
        super().__init__(detail)
        self.code: DenialCode = code


@dataclass(frozen=True)
class _Evidence:
    envelope: Envelope
    payload: bytes
    identity: str


def _decode(raw: bytes, policy: RuntimeTrustPolicy, expected: str | None) -> _Evidence:
    envelope = Envelope.model_validate_json(canonical_bytes(strict_json(raw)))
    payload = decode_base64(envelope.payload)
    decoded = strict_json(payload)
    if not isinstance(decoded, dict) or "schema_version" not in decoded:
        raise PreservationError("signed record must have a schema version")
    if canonical_bytes(decoded) != payload:
        raise PreservationError("signed payload must be canonical JSON")
    identity = digest(payload)
    if expected is not None and identity != expected:
        raise PreservationError("unexpected manifest ID")
    if identity in policy.revoked_manifest_ids:
        raise _Refusal("revoked_or_expired_trust", "manifest ID revoked")
    return _Evidence(envelope, payload, identity)


def _authenticate(
    evidence: _Evidence,
    profiles: tuple[TrustProfile, ...],
    policy: RuntimeTrustPolicy,
    *,
    named: bool = True,
) -> tuple[str, ...]:
    revoked = frozenset(policy.revoked_key_ids)
    saw_revoked = False
    for profile in profiles:
        keys, invalidated = _verify_envelope_against_profile(
            evidence.envelope, evidence.payload, profile, revoked
        )
        if len(keys) >= profile.threshold:
            return keys
        saw_revoked |= invalidated
    if saw_revoked:
        raise _Refusal(
            "revoked_or_expired_trust", "revoked signer cannot meet threshold"
        )
    if named and profiles:
        raise _Refusal(
            "impersonated_origin", "signature threshold for claimed identity not met"
        )
    raise _Refusal("untrusted_signer", "no matching enrolled authority")


def _publisher(
    evidence: _Evidence, policy: RuntimeTrustPolicy
) -> tuple[PublisherRelease, tuple[str, ...]]:
    if evidence.envelope.payloadType != PUBLISHER_RELEASE_TYPE:
        raise PreservationError("expected publisher release")
    release = PublisherRelease.model_validate_json(evidence.payload)
    if release.required_features:
        raise _Refusal("unsupported_critical_feature", "unsupported publisher feature")
    profile = policy.publisher_roots.get(release.publisher_id)
    keys = _authenticate(evidence, (profile,) if profile else (), policy)
    return release, keys


def _derivation(
    evidence: _Evidence, policy: RuntimeTrustPolicy, parents: tuple[bytes | Path, ...]
) -> tuple[DerivationReceipt, tuple[str, ...]]:
    receipt = DerivationReceipt.model_validate_json(evidence.payload)
    if receipt.required_features:
        raise _Refusal("unsupported_critical_feature", "unsupported derivation feature")
    if not policy.allow_derivations:
        raise _Refusal("untrusted_signer", "policy disallows derivations")
    profile = policy.converter_roots.get(receipt.converter_id)
    keys = _authenticate(evidence, (profile,) if profile else (), policy)
    for parent in receipt.parents:
        if parent.manifest_id in policy.revoked_manifest_ids:
            raise _Refusal("revoked_or_expired_trust", "parent release revoked")
        if parent.publisher_id not in policy.publisher_roots:
            raise _Refusal("untrusted_signer", "parent publisher is not enrolled")
    if len(parents) != len(receipt.parents):
        raise PreservationError(
            "supply one signed publisher release per parent in order"
        )
    for parent, raw in zip(receipt.parents, parents, strict=True):
        if isinstance(raw, Path):
            with directory(raw.parent) as root:
                raw = read_metadata(root, raw.name)
        release, _ = _publisher(_decode(raw, policy, parent.manifest_id), policy)
        if release.publisher_id != parent.publisher_id:
            raise _Refusal(
                "impersonated_origin", "publisher differs from signed parent"
            )
    return receipt, keys


def _capture_entries(manifest: PMFManifest) -> tuple[VerifiedFileEntry, ...]:
    members = tuple(
        VerifiedFileEntry(
            path=f"members/{member.member_id}/{item.path}",
            size=item.size,
            sha256=item.sha256,
            role=classify_file_role(item.path),
        )
        for member in manifest.members
        for item in member.files
    )
    documents = tuple(
        VerifiedFileEntry(
            path=f"documents/{doc.document_id}", size=doc.size, sha256=doc.sha256
        )
        for doc in manifest.documents
    )
    return members + documents


def _profile_evidence(
    model_dir: Path, manifest: PMFManifest
) -> tuple[str, bytes, tuple[bytes, ...]]:
    """Read only explicitly bound evidence, preserving document order."""
    matches = [p for p in manifest.profiles if p.profile_id == PMF_VERIFY_PROFILE]
    if len(matches) != 1 or len(matches[0].documents) > 33:
        raise PreservationError("expected one PMF-Verify profile with 1–33 documents")
    profile = matches[0]
    if profile.member_id is not None and len(manifest.members) != 1:
        raise PreservationError("member-scoped evidence requires a single member")
    prefix = f"members/{profile.member_id}/" if profile.member_id else ""
    docs = {doc.document_id: doc for doc in manifest.documents}
    if sum(docs[name].size for name in profile.documents) > MAX_METADATA_BYTES:
        raise PreservationError("profile evidence exceeds metadata limit")
    records: list[bytes] = []
    with directory(model_dir) as root:
        for index, name in enumerate(profile.documents):
            doc = docs[name]
            role = "parent-release" if index else "verified-release"
            if doc.role != role or doc.media_type != "application/json":
                raise PreservationError(
                    "unexpected PMF-Verify evidence role or media type"
                )
            raw = read_metadata(root, f"documents/{name}")
            if len(raw) != doc.size or digest(raw) != doc.sha256:
                raise _Refusal("companion_mismatch", "PMF-Verify evidence differs")
            records.append(raw)
    return prefix, records[0], tuple(records[1:])


def _bind_profile(
    manifest: PMFManifest, prefix: str, files: tuple[VerifiedFileEntry, ...]
) -> tuple[VerifiedFileEntry, ...]:
    """Require exact coverage, then verify each object only once on disk."""
    selected = {prefix + f.path: f for f in files}
    result: list[VerifiedFileEntry] = []
    for entry in _capture_entries(manifest):
        if entry.path.startswith("documents/"):
            result.append(entry)
            continue
        signed = selected.pop(entry.path, None)
        if signed is None or (signed.size, signed.sha256) != (entry.size, entry.sha256):
            raise _Refusal("companion_mismatch", "signed files differ from PMF members")
        result.append(signed.model_copy(update={"path": entry.path}))
    if selected:
        raise _Refusal("companion_mismatch", "PMF omits signed files")
    return tuple(result)


def verify_for_runtime(
    model_dir: Path,
    policy: RuntimeTrustPolicy,
    *,
    envelope_bytes: bytes | None = None,
    envelope_path: Path | None = None,
    expected_manifest_id: str | None = None,
    parent_envelopes: tuple[bytes | Path, ...] = (),
    pmf_capture_id: str | None = None,
    control: OperationControl | None = None,
) -> RuntimeAdmissionReceipt:
    """Check a standalone release, derivation, owner capture or explicit PMF profile.

    The optional capture ID selects restored PMF evidence. The expected manifest
    ID always pins the selected runtime claim, including inside that profile.
    """
    if policy.mode == "disabled":
        return RuntimeAdmissionReceipt(
            allowed=True,
            mode="disabled",
            decision="allow",
            reason_code=None,
            detail="verification disabled",
            authority_class="none",
            policy_version=policy.policy_version,
        )
    authority: AuthorityClass = "none"
    identity: str | None = None
    publisher: str | None = None
    converter: str | None = None
    parent_ids: tuple[str, ...] = ()
    parent_publishers: tuple[str, ...] = ()
    capture: PMFManifest | None = None
    prefix = ""
    try:
        if pmf_capture_id is not None:
            if (
                envelope_path is not None
                or envelope_bytes is not None
                or parent_envelopes
            ):
                raise PreservationError(
                    "PMF-Verify evidence must come from the capture"
                )
            with directory(model_dir) as root:
                outer = _decode(
                    read_metadata(root, ".pmf/envelope.json"), policy, pmf_capture_id
                )
            if outer.envelope.payloadType != PMF_TYPE:
                raise PreservationError("expected PMF owner capture")
            _authenticate(outer, policy.owner_capture_roots, policy, named=False)
            capture = _read_capture(outer)
            prefix, raw, parent_envelopes = _profile_evidence(model_dir, capture)
        else:
            raw = _read_bounded_envelope(
                model_dir, envelope_bytes=envelope_bytes, envelope_path=envelope_path
            )
        evidence = _decode(raw, policy, expected_manifest_id)
        identity = evidence.identity
        domain = evidence.envelope.payloadType
        if parent_envelopes and domain != DERIVATION_RECEIPT_TYPE:
            raise PreservationError("only derivations take parent evidence")
        if domain == PUBLISHER_RELEASE_TYPE:
            authority = "publisher-release"
            release, keys = _publisher(evidence, policy)
            publisher = release.publisher_id
            files = release.files
            detail = "verified publisher release and selected files"
        elif domain == DERIVATION_RECEIPT_TYPE:
            authority = "derivation-receipt"
            derivation, keys = _derivation(evidence, policy, parent_envelopes)
            converter = derivation.converter_id
            parent_ids = tuple(p.manifest_id for p in derivation.parents)
            parent_publishers = tuple(p.publisher_id for p in derivation.parents)
            files = derivation.files
            detail = (
                "Verified converter, output files and parent signatures. "
                "The converter attests to the transformation."
            )
        elif domain == PMF_TYPE and capture is None:
            authority = "owner-capture"
            if not policy.allow_owner_captures:
                raise _Refusal(
                    "untrusted_signer", "owner captures disallowed by policy"
                )
            keys = _authenticate(
                evidence, policy.owner_capture_roots, policy, named=False
            )
            files = _capture_entries(_read_capture(evidence))
            detail = "verified explicitly permitted owner capture"
        else:
            raise _Refusal(
                "unsupported_critical_feature", "unsupported signed payload type"
            )
        if capture is not None:
            files = _bind_profile(capture, prefix, files)
        code, message, count, size, fingerprints = _verify_closure_on_disk(
            model_dir,
            files,
            reject_unlisted_files=policy.reject_unlisted_files,
            control=control,
        )
        if code is not None:
            raise _Refusal(code, message)
    except OperationError:
        raise
    except (ValueError, OSError) as error:
        observe = policy.mode == "observe"
        return RuntimeAdmissionReceipt(
            allowed=observe,
            mode=policy.mode,
            decision="observe_only" if observe else "deny",
            reason_code=error.code
            if isinstance(error, _Refusal)
            else "unverified_artifact",
            detail=str(error),
            authority_class=authority,
            manifest_id=identity,
            policy_version=policy.policy_version,
        )
    return RuntimeAdmissionReceipt(
        allowed=True,
        mode=policy.mode,
        decision="allow",
        reason_code=None,
        detail=detail,
        authority_class=authority,
        manifest_id=identity,
        signer_key_ids=keys,
        publisher_id=publisher,
        converter_id=converter,
        parent_manifest_ids=parent_ids,
        authenticated_parent_publishers=parent_publishers,
        capture_manifest_id=pmf_capture_id,
        verified_files=count,
        verified_bytes=size,
        policy_version=policy.policy_version,
        fingerprints=fingerprints,
    )


def _read_capture(evidence: _Evidence) -> PMFManifest:
    manifest = PMFManifest.model_validate_json(evidence.payload)
    if manifest.required_features or any(p.required for p in manifest.profiles):
        raise _Refusal(
            "unsupported_critical_feature", "unsupported required PMF semantics"
        )
    return manifest


def serialize_receipt(receipt: RuntimeAdmissionReceipt) -> dict[str, JsonValue]:
    """Return strict JSON-serializable receipt data for CLI or runtime callers."""
    return cast(dict[str, JsonValue], receipt.model_dump(mode="json"))
