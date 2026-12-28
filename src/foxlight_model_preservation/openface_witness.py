"""OpenFace witness verification, separate from publisher and runtime authority.

This bounded profile implements the Go manifest/v1 digest and witness/v2 domain
at upstream 74647592937bb662343e095d93c2b694445bafac. No keys are enrolled by
an endpoint, environment variable, embedded attestation or upstream default.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .models import MAX_METADATA_BYTES, MAX_TOTAL_BYTES, JsonValue, PreservationError
from .signing import strict_json

_HEX_KEY = r"^[a-fA-F0-9]{64}$"
_HEX_SIGNATURE = r"^[a-fA-F0-9]{128}$"
_TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?(?:Z|[+-]\d\d:\d\d)")
_TORSION = {
    "0100000000000000000000000000000000000000000000000000000000000000",
    "0100000000000000000000000000000000000000000000000000000000000080",
    "ecffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff7f",
    "ecffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff",
    "0000000000000000000000000000000000000000000000000000000000000000",
    "0000000000000000000000000000000000000000000000000000000000000080",
    "c7176a703d4dd84fba3c0b760d10670f2a2053fa2c39ccc64ec7fd7792ac037a",
    "c7176a703d4dd84fba3c0b760d10670f2a2053fa2c39ccc64ec7fd7792ac03fa",
    "26e8958fc2b227b045c3f489f2ef98f0d5dfac05d3c63339b13802886d53fc05",
    "26e8958fc2b227b045c3f489f2ef98f0d5dfac05d3c63339b13802886d53fc85",
}


def _point(raw: bytes) -> bool:
    return (
        len(raw) == 32
        and int.from_bytes(raw, "little") & (2**255 - 1) < 2**255 - 19
        and raw.hex() not in _TORSION
    )


def _utc_second(value: str) -> str:
    if not _TIME.fullmatch(value):
        raise ValueError("unsupported OpenFace timestamp")
    if value[-1] != "Z" and (int(value[-5:-3]) > 23 or int(value[-2:]) > 59):
        raise ValueError("invalid timezone")
    return (
        datetime.fromisoformat(value)
        .astimezone(UTC)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


class _Closed(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class _SignedFile(_Closed):
    path: str
    size_bytes: int = Field(ge=0, le=MAX_TOTAL_BYTES)
    sha256: str
    pieces_root: str = ""
    format: str = ""


class _Security(_Closed):
    status: str = ""
    has_pickle_files: bool = False
    pickle_files: list[str] | None = None
    has_python_code: bool = False
    python_files: list[str] | None = None
    notes: str = ""


class _Attestation(_Closed):
    witness_id: str = Field(max_length=256)
    public_key_hex: str = Field(pattern=_HEX_KEY)
    signature_hex: str = Field(pattern=_HEX_SIGNATURE)
    signature_v2_hex: str = Field(default="", pattern=r"^([a-fA-F0-9]{128})?$")
    signed_at: str


class _Manifest(_Closed):
    # Declaration order and omitempty behavior below are part of Go's digest.
    schema_version: Literal["openface.manifest.v1"]
    packing_version: Literal["", "1.0", "1.1"] = ""
    repo_id: str
    repo_type: Literal["model", "dataset"]
    revision: str
    subset: str = ""
    include_prefixes: list[str] | None = None
    part_index: int = 0
    part_total: int = 0
    upstream_url: str = ""
    license: str = ""
    tier: int = 0
    tags: list[str] | None = None
    summary: str = ""
    total_size_bytes: int = Field(ge=0, le=MAX_TOTAL_BYTES)
    piece_length: int = Field(ge=0, le=MAX_TOTAL_BYTES)
    infohash_v1: str
    infohash_v2: str
    magnet_uri: str = ""
    webseeds: list[str] | None = None
    trackers: list[str] | None = None
    files: list[_SignedFile] = Field(min_length=1, max_length=10_000)
    security: _Security
    attestations: list[_Attestation] | None = Field(default=None, max_length=32)
    created_at: str


def _read(data: bytes) -> _Manifest:
    if len(data) > MAX_METADATA_BYTES:
        raise PreservationError("openface_metadata_too_large")
    try:
        return _Manifest.model_validate(strict_json(data))
    except (ValidationError, ValueError) as exc:
        raise PreservationError("openface_witness_profile_invalid") from exc


def _canonical(model: _Manifest) -> bytes:
    value = model.model_dump(exclude={"attestations", "summary"})
    value["tier"] = 0
    value["created_at"] = _utc_second(model.created_at)
    for name in (
        "packing_version",
        "subset",
        "include_prefixes",
        "part_index",
        "part_total",
        "upstream_url",
        "license",
        "tags",
        "webseeds",
        "trackers",
    ):
        if not value[name]:
            del value[name]
    value["files"] = [
        {
            k: v
            for k, v in f.model_dump().items()
            if k not in {"pieces_root", "format"} or v
        }
        for f in model.files
    ]
    value["security"] = {
        k: v
        for k, v in model.security.model_dump().items()
        if k in {"status", "has_pickle_files"} or v
    }
    # encoding/json escapes HTML and these two Unicode separators even in UTF-8.
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    for char, escaped in (
        ("<", r"\u003c"),
        (">", r"\u003e"),
        ("&", r"\u0026"),
        ("\u2028", r"\u2028"),
        ("\u2029", r"\u2029"),
    ):
        text = text.replace(char, escaped)
    return text.encode("utf-8")


def witness_digest(manifest: bytes) -> bytes:
    """Compute OpenFace's distinct Go digest; confer no signature authority."""
    try:
        return hashlib.sha256(_canonical(_read(manifest))).digest()
    except (ValueError, UnicodeError, OverflowError) as exc:
        raise PreservationError("openface_witness_profile_invalid") from exc


@dataclass(frozen=True)
class WitnessPolicy:
    """Independently chosen metadata-witness keys, threshold and revocations.

    Empty keys/zero threshold permit untrusted metadata inspection only. This
    role never authorizes a model publisher, transfer, execution or sharing.
    """

    keys: tuple[str, ...] = ()
    threshold: int = 0
    revoked: tuple[str, ...] = ()

    def validate(self) -> None:
        """Refuse malformed, duplicate, weak or impossible enrollment policies."""
        try:
            all_keys = self.keys + self.revoked
            if len(all_keys) > 64 or any(
                not re.fullmatch(_HEX_KEY, k)
                or k != k.lower()
                or not _point(bytes.fromhex(k))
                for k in all_keys
            ):
                raise ValueError("invalid witness key")
            if len(set(self.keys)) != len(self.keys) or len(set(self.revoked)) != len(
                self.revoked
            ):
                raise ValueError("duplicate witness key")
            active = set(self.keys) - set(self.revoked)
            if (
                type(self.threshold) is not int
                or (not self.keys and self.threshold != 0)
                or (self.keys and not 1 <= self.threshold <= len(active))
            ):
                raise ValueError("invalid witness threshold")
        except (TypeError, ValueError) as exc:
            raise PreservationError("openface_witness_policy_invalid") from exc


def verify_witnesses(
    manifest: bytes, policy: WitnessPolicy | None = None
) -> dict[str, JsonValue]:
    """Check all bounded attestations and an explicitly supplied metadata policy.

    Valid signatures from unenrolled keys remain untrusted. Legacy labels and
    dates are not authenticated; v2 binds both. Reject a present bad v2 rather
    than falling back to its legacy signature. Original bytes stay with caller.
    """
    policy = policy or WitnessPolicy()
    policy.validate()
    model = _read(manifest)
    value = witness_digest(manifest)
    valid: set[str] = set()
    witnesses: list[JsonValue] = []
    try:
        for att in model.attestations or []:
            key, signature = (
                bytes.fromhex(att.public_key_hex),
                bytes.fromhex(att.signature_hex),
            )
            if not _point(key) or not _point(signature[:32]):
                raise ValueError("invalid Ed25519 point")
            public = Ed25519PublicKey.from_public_bytes(key)
            public.verify(signature, value)
            _utc_second(att.signed_at)
            bound = bool(att.signature_v2_hex)
            if bound:
                stamp = _utc_second(att.signed_at)
                if stamp == "0001-01-01T00:00:00Z" or any(
                    c in att.witness_id for c in "\r\n\0"
                ):
                    raise ValueError("invalid witness v2 context")
                message = (
                    f"openface-witness-v2\n{att.witness_id}\n{stamp}\n{value.hex()}"
                ).encode()
                signature_v2 = bytes.fromhex(att.signature_v2_hex)
                if not _point(signature_v2[:32]):
                    raise ValueError("invalid Ed25519 point")
                public.verify(signature_v2, message)
            fingerprint = "ed25519:" + hashlib.sha256(key).hexdigest()
            key_hex = key.hex()
            valid.add(key_hex)
            witnesses.append(
                {
                    "fingerprint": fingerprint,
                    "label": att.witness_id if bound else fingerprint,
                    "label_bound": bound,
                    "signed_at": _utc_second(att.signed_at) if bound else None,
                    "enrolled": key_hex in policy.keys
                    and key_hex not in policy.revoked,
                }
            )
    except (InvalidSignature, ValueError, UnicodeError, OverflowError) as exc:
        raise PreservationError("openface_witness_invalid") from exc
    trusted = valid.intersection(policy.keys).difference(policy.revoked)
    if policy.threshold and len(trusted) < policy.threshold:
        raise PreservationError("openface_witness_threshold_not_met")
    return {
        "manifest_digest": value.hex(),
        "status": "unsigned"
        if not witnesses
        else "enrolled"
        if trusted
        else "unenrolled",
        "valid_key_count": len(valid),
        "enrolled_key_count": len(trusted),
        "threshold": policy.threshold,
        "witnesses": witnesses,
        "publisher_authority": False,
        "execution_authority": False,
    }
