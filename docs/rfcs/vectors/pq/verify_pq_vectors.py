#!/usr/bin/env python3
"""Standalone reference verifier for the proposed algorithm-agile DSSE signatures.

This script implements the signature rules proposed in RFC-002 Draft 0.2 §4
and used by RFC-001 and RFC-003. It needs only the Python standard library and
``cryptography`` (46 or newer for ML-DSA). It is a reference for independent
implementers, not the Sovereign reader.

Rules, in brief:

* A key ID is ``<algorithm>:<lowercase SHA-256 hex of the raw public key>``,
  with algorithm ``ed25519`` or ``ml-dsa-65``.
* Both algorithms sign the unchanged DSSE v1 pre-authentication encoding.
  ML-DSA-65 is the pure FIPS 204 signature with the context string ``dsse-v1``.
* Legacy Ed25519 entries omit ``alg``. Every other entry carries ``alg``,
  equal to its key ID prefix.
* Entries with an unknown algorithm, an unenrolled key or a revoked key are
  ignored. They never count, and they never make an envelope invalid.
* Each valid, unrevoked enrolled key counts once toward ``threshold``. A
  ``trust.v2`` profile can add ``minimum_signatures``, a per-algorithm count
  that must also be met; ``{"ed25519": 1, "ml-dsa-65": 1}`` requires a hybrid.
* A ``trust.v1`` profile is unchanged and enrolls only Ed25519 keys.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, cast

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PublicKey

DEFAULT_VECTORS = Path(__file__).resolve().parent / "pmf-pq-v0.2.json"
TRUST_V1 = "foxlight.model-preservation.trust.v1"
TRUST_V2 = "foxlight.model-preservation.trust.v2"
ML_DSA_CONTEXT = b"dsse-v1"
MAX_ENVELOPE_BYTES = 8 * 1024 * 1024
MAX_SIGNATURES = 32
MAX_KEYS = 32
MAX_SIGNATURE_CHARS = 16384
MAX_PUBLIC_KEY_CHARS = 4096
KEY_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}:[0-9a-f]{64}$")

PUBLIC_KEY_BYTES = {"ed25519": 32, "ml-dsa-65": 1952}
SIGNATURE_BYTES = {"ed25519": 64, "ml-dsa-65": 3309}


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _decode_base64(value: object, *, limit: int, what: str) -> bytes:
    """Decode padded standard or URL-safe base64, refusing anything else."""
    _require(isinstance(value, str), f"{what} must be a string")
    text = cast(str, value)
    _require(len(text) <= limit, f"{what} is too long")
    _require(len(text) % 4 == 0, f"{what} must be padded base64")
    alphabet = text.replace("-", "+").replace("_", "/")
    try:
        return base64.b64decode(alphabet, validate=True)
    except binascii.Error as error:
        raise ValueError(f"{what} is not base64") from error


def pae(payload_type: str, payload: bytes) -> bytes:
    """Return the DSSE v1 pre-authentication encoding of a payload."""
    encoded_type = payload_type.encode("utf-8")
    return b" ".join(
        [
            b"DSSEv1",
            str(len(encoded_type)).encode("ascii"),
            encoded_type,
            str(len(payload)).encode("ascii"),
            payload,
        ]
    )


def key_id(algorithm: str, public_key: bytes) -> str:
    """Return the algorithm-tagged key ID: prefix plus SHA-256 of the raw key."""
    return f"{algorithm}:{hashlib.sha256(public_key).hexdigest()}"


def _verify_ed25519(public_key: bytes, signature: bytes, message: bytes) -> bool:
    try:
        Ed25519PublicKey.from_public_bytes(public_key).verify(signature, message)
    except InvalidSignature:
        return False
    return True


def _verify_ml_dsa_65(public_key: bytes, signature: bytes, message: bytes) -> bool:
    try:
        MLDSA65PublicKey.from_public_bytes(public_key).verify(
            signature, message, ML_DSA_CONTEXT
        )
    except InvalidSignature:
        return False
    return True


VERIFIERS: Mapping[str, Callable[[bytes, bytes, bytes], bool]] = {
    "ed25519": _verify_ed25519,
    "ml-dsa-65": _verify_ml_dsa_65,
}


class TrustedKey:
    """One enrolled public key with its recomputed, algorithm-tagged ID."""

    def __init__(self, entry: Mapping[str, Any]) -> None:
        identifier = entry.get("key_id")
        _require(
            isinstance(identifier, str)
            and KEY_ID_PATTERN.match(identifier) is not None,
            "trusted key ID is malformed",
        )
        self.key_id: str = cast(str, identifier)
        self.algorithm: str = self.key_id.split(":", 1)[0]
        _require(
            self.algorithm in VERIFIERS, f"unsupported key algorithm {self.algorithm}"
        )
        self.public_key: bytes = _decode_base64(
            entry.get("public_key"), limit=MAX_PUBLIC_KEY_CHARS, what="public key"
        )
        _require(
            len(self.public_key) == PUBLIC_KEY_BYTES[self.algorithm],
            f"{self.algorithm} public key has the wrong length",
        )
        _require(
            key_id(self.algorithm, self.public_key) == self.key_id,
            "trusted key ID does not match its public key",
        )


class Profile:
    """A validated trust profile: enrolled keys, a total threshold and minimums."""

    def __init__(self, document: Mapping[str, Any]) -> None:
        version = document.get("schema_version")
        _require(version in (TRUST_V1, TRUST_V2), "unsupported trust profile version")
        allowed = {"schema_version", "keys", "threshold", "revoked_keys", "as_of"}
        if version == TRUST_V2:
            allowed.add("minimum_signatures")
        _require(set(document) <= allowed, "unknown trust profile field")
        entries = document.get("keys")
        _require(
            isinstance(entries, list)
            and 1 <= len(cast(list[object], entries)) <= MAX_KEYS,
            "bad keys",
        )
        self.keys: list[TrustedKey] = [
            TrustedKey(entry) for entry in cast(list[Mapping[str, Any]], entries)
        ]
        if version == TRUST_V1:
            _require(
                all(key.algorithm == "ed25519" for key in self.keys),
                "trust.v1 enrolls only ed25519 keys",
            )
        identifiers = [key.key_id for key in self.keys]
        _require(
            len(set(identifiers)) == len(identifiers), "duplicate key ID in profile"
        )

        as_of = document.get("as_of")
        _require(
            isinstance(as_of, str) and 1 <= len(as_of) <= 100,
            "as_of is required",
        )
        revoked = document.get("revoked_keys", [])
        _require(isinstance(revoked, list), "revoked_keys must be a list")
        revoked_list = cast(list[object], revoked)
        _require(
            all(
                isinstance(item, str) and KEY_ID_PATTERN.match(item) is not None
                for item in revoked_list
            ),
            "revoked key ID is malformed",
        )
        _require(len(set(revoked_list)) == len(revoked_list), "duplicate revocation")
        self.revoked: frozenset[str] = frozenset(cast(list[str], revoked_list))

        threshold = document.get("threshold")
        _require(
            isinstance(threshold, int) and not isinstance(threshold, bool),
            "threshold must be an integer",
        )
        self.threshold: int = cast(int, threshold)
        _require(1 <= self.threshold <= MAX_KEYS, "threshold out of range")

        minimums = document.get("minimum_signatures", {})
        _require(isinstance(minimums, dict), "minimum_signatures must be an object")
        self.minimums: dict[str, int] = {}
        for algorithm, count in cast(dict[str, object], minimums).items():
            _require(algorithm in VERIFIERS, f"cannot meet minimum for {algorithm}")
            _require(
                isinstance(count, int) and not isinstance(count, bool) and count >= 1,
                "minimum must be a positive integer",
            )
            self.minimums[algorithm] = cast(int, count)

        live = [key for key in self.keys if key.key_id not in self.revoked]
        _require(
            len(live) >= self.threshold, "threshold cannot be met by the remaining keys"
        )
        for algorithm, count in self.minimums.items():
            _require(
                sum(1 for key in live if key.algorithm == algorithm) >= count,
                f"{algorithm} minimum cannot be met by the remaining keys",
            )

    def enrolled(self) -> dict[str, TrustedKey]:
        """Return the unrevoked keys by key ID."""
        return {key.key_id: key for key in self.keys if key.key_id not in self.revoked}


def verify_envelope(
    envelope: Mapping[str, Any],
    profile_document: Mapping[str, Any],
    *,
    payload_type: str,
    manifest_id: str,
) -> int:
    """Verify an envelope under a profile and return the number of valid keys.

    Raises ``ValueError`` when the envelope, the profile, the threshold or a
    per-algorithm minimum fails.
    """
    _require(
        len(json.dumps(envelope, separators=(",", ":")).encode("utf-8"))
        <= MAX_ENVELOPE_BYTES,
        "envelope is larger than 8 MiB",
    )
    _require(
        set(envelope) == {"payloadType", "payload", "signatures"},
        "envelope fields are wrong",
    )
    _require(envelope["payloadType"] == payload_type, "wrong payload type")
    payload = _decode_base64(
        envelope["payload"], limit=MAX_ENVELOPE_BYTES, what="payload"
    )
    _require(hashlib.sha256(payload).hexdigest() == manifest_id, "manifest ID mismatch")
    signatures = envelope["signatures"]
    _require(
        isinstance(signatures, list)
        and 1 <= len(cast(list[object], signatures)) <= MAX_SIGNATURES,
        "bad signature count",
    )

    profile = Profile(profile_document)
    enrolled = profile.enrolled()
    message = pae(payload_type, payload)
    valid: dict[str, TrustedKey] = {}
    for raw in cast(list[Mapping[str, Any]], signatures):
        fields = set(raw)
        _require(
            fields in ({"keyid", "sig"}, {"keyid", "sig", "alg"}), "bad signature entry"
        )
        identifier = raw["keyid"]
        _require(
            isinstance(identifier, str)
            and KEY_ID_PATTERN.match(identifier) is not None,
            "signature key ID is malformed",
        )
        prefix = cast(str, identifier).split(":", 1)[0]
        if prefix == "ed25519":
            _require("alg" not in raw, "legacy ed25519 entries omit alg")
        else:
            _require(raw.get("alg") == prefix, "alg must name the key ID algorithm")
        _require(
            isinstance(raw["sig"], str) and len(raw["sig"]) >= 4,
            "signature is too short",
        )
        signature = _decode_base64(
            raw["sig"], limit=MAX_SIGNATURE_CHARS, what="signature"
        )
        key = enrolled.get(cast(str, identifier))
        if key is None or key.key_id in valid:
            # Unknown algorithm, unenrolled, revoked or already counted.
            continue
        if len(signature) != SIGNATURE_BYTES[key.algorithm]:
            continue
        if VERIFIERS[key.algorithm](key.public_key, signature, message):
            valid[key.key_id] = key

    _require(len(valid) >= profile.threshold, "threshold not met")
    for algorithm, count in profile.minimums.items():
        observed = sum(1 for key in valid.values() if key.algorithm == algorithm)
        _require(observed >= count, f"{algorithm} minimum not met")
    return len(valid)


def verify_vectors_file(path: Path = DEFAULT_VECTORS) -> dict[str, str]:
    """Run every case in a vector file and return case name to observed result."""
    data = json.loads(path.read_bytes())
    results: dict[str, str] = {}
    for case in data["cases"]:
        envelope = data["envelopes"][case["envelope"]]
        profile = data["profiles"][case["profile"]]
        try:
            verify_envelope(
                envelope,
                profile,
                payload_type=data["payload_type"],
                manifest_id=data["manifest_id"],
            )
            observed = "accept"
        except ValueError as error:
            observed = f"reject: {error}"
        expected = case["expect"]
        _require(
            observed == "accept"
            if expected == "accept"
            else observed.startswith("reject"),
            f"case {case['name']}: expected {expected}, observed {observed}",
        )
        results[case["name"]] = observed
    return results


def main(argv: Sequence[str]) -> int:
    """Verify the vector file given on the command line, or the default one."""
    path = Path(argv[1]) if len(argv) > 1 else DEFAULT_VECTORS
    for name, observed in verify_vectors_file(path).items():
        print(f"{name}: {observed}")
    print("all cases matched")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
