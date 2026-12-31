"""Opt-in encrypted local signing identities, separate from receiver enrollment.

One private store holds both roles. Its atomic public history selects the latest
complete generation per role. Retired generations remain encrypted with their
original passwords. The caller protects the store and its backups from rollback.
"""

from __future__ import annotations

import os
import re
from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey

from . import safefs
from .models import (
    MAX_METADATA_BYTES,
    TRUST_V1,
    TRUST_V2,
    PreservationError,
    Record,
    SignatureMinimums,
    TrustProfile,
)
from .signing import canonical_bytes, digest, encode_record, public_record, strict_json
from .storage import atomic_bytes, directory, open_file, writer_lock

Role = Literal["capture", "publisher"]
_Pair = tuple[Ed25519PrivateKey, MLDSA65PrivateKey]
_INDEX = "identities.json"
_MINIMUMS = SignatureMinimums.model_validate({"ed25519": 1, "ml-dsa-65": 1})


@dataclass(frozen=True, slots=True)
class Identity:
    """An unlocked local signing pair and its public snapshot for one role."""

    role: Role
    generation: str
    keys: _Pair = field(repr=False)
    trust: TrustProfile = field(repr=False)


class _Generation(Record):
    role: Role
    trust: TrustProfile

    @property
    def name(self) -> str:
        return digest(encode_record(self))


class _History(Record):
    generations: tuple[_Generation, ...]

    def current(self, role: Role) -> _Generation | None:
        return next((g for g in reversed(self.generations) if g.role == role), None)

    def require_current(self, role: Role, expected_generation: str) -> _Generation:
        entry = self.current(role)
        if entry is None or entry.name != expected_generation:
            raise PreservationError("expected signing generation is not current")
        return entry

    def validate_keys(self) -> None:
        seen: set[str] = set()
        for entry in self.generations:
            trust = entry.trust
            if (
                trust.schema_version != TRUST_V2
                or trust.minimum_signatures != _MINIMUMS
                or trust.threshold != 2
                or len(trust.keys) != 2
                or trust.revoked_keys
            ):
                raise PreservationError("unexpected signing identity policy")
            for key in trust.keys:
                if key.key_id in seen:
                    raise PreservationError("key already used in signing history")
                seen.add(key.key_id)


def _check(role: Role, password: object) -> None:
    if role not in ("capture", "publisher"):
        raise PreservationError("invalid signing role")
    if not isinstance(password, bytes) or not password:
        raise PreservationError("a nonempty signing password is required")


def _read(fd: int, name: str) -> bytes:
    with open_file(fd, name) as stream:
        if not safefs.private(stream.fileno()):
            raise PreservationError("signing identity files must be private")
        data = stream.read(MAX_METADATA_BYTES + 1)
    if len(data) > MAX_METADATA_BYTES:
        raise PreservationError("signing identity metadata exceeds size limit")
    return data


@contextmanager
def _store(root: Path, *, create: bool = False) -> Generator[tuple[int, _History]]:
    with directory(root, create=create) as fd:
        if not safefs.private(fd):
            raise PreservationError("signing directory must be private")
        with writer_lock(fd):
            if create and set(safefs.list_dir(fd)) == {".write.lock"}:
                history = _History(generations=())
            else:
                try:
                    history = _History.model_validate_json(
                        canonical_bytes(strict_json(_read(fd, _INDEX)))
                    )
                except (FileNotFoundError, ValueError):
                    raise PreservationError(
                        "missing or invalid signing history"
                    ) from None
                if not history.generations:
                    raise PreservationError("empty signing history")
                history.validate_keys()
            yield fd, history


def _unlock(fd: int, entry: _Generation, password: bytes) -> Identity:
    child = safefs.open_dir_at(fd, entry.name)
    try:
        if not safefs.private(child):
            raise PreservationError("signing generation must be private")
        if _read(child, "trust.json") != encode_record(entry.trust):
            raise PreservationError("signing trust snapshot changed")
        try:
            ed = serialization.load_pem_private_key(
                _read(child, "ed25519.pem"), password
            )
            pq = serialization.load_pem_private_key(
                _read(child, "ml-dsa-65.pem"), password
            )
        except (TypeError, ValueError, UnsupportedAlgorithm):
            raise PreservationError("cannot unlock signing identity") from None
        if (
            not isinstance(ed, Ed25519PrivateKey)
            or not isinstance(pq, MLDSA65PrivateKey)
            or (public_record(ed), public_record(pq)) != entry.trust.keys
        ):
            raise PreservationError("signing keys differ from trust snapshot")
        return Identity(entry.role, entry.name, (ed, pq), entry.trust)
    finally:
        os.close(child)


def _publish(
    fd: int, history: _History, role: Role, password: bytes, ed: Ed25519PrivateKey
) -> Identity:
    pq = MLDSA65PrivateKey.generate()
    trust = TrustProfile(
        schema_version=TRUST_V2,
        keys=(public_record(ed), public_record(pq)),
        threshold=2,
        minimum_signatures=_MINIMUMS,
        as_of=datetime.now(UTC).isoformat(),
    )
    entry = _Generation(role=role, trust=trust)
    updated = _History(generations=(*history.generations, entry))
    updated.validate_keys()
    index = encode_record(updated)
    if len(index) > MAX_METADATA_BYTES:
        raise PreservationError("signing history exceeds size limit")
    try:
        encryption = serialization.BestAvailableEncryption(password)
        encrypted = {
            name: key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                encryption,
            )
            for name, key in (("ed25519.pem", ed), ("ml-dsa-65.pem", pq))
        }
    except (TypeError, ValueError, UnsupportedAlgorithm):
        raise PreservationError("cannot encrypt signing identity") from None
    # Reserve a fresh directory. Never write through an existing generation.
    safefs.mkdir_at(fd, entry.name)
    child = safefs.open_dir_at(fd, entry.name)
    try:
        if not safefs.private(child):
            raise PreservationError("signing generation must be private")
        for name, data in encrypted.items():
            atomic_bytes(child, name, data)
        atomic_bytes(child, "trust.json", encode_record(trust))
    finally:
        os.close(child)
    identity = _unlock(fd, entry, password)
    os.fsync(fd)
    # Only this replacement activates the verified pair. A directory sync can
    # fail after replacement, so never delete a potentially active generation.
    atomic_bytes(fd, _INDEX, index)
    return identity


def create_identity(
    root: Path,
    role: Role,
    password: bytes,
    *,
    legacy_key: Ed25519PrivateKey | None = None,
    legacy_trust: TrustProfile | None = None,
) -> Identity:
    """Initialize one role in a dedicated private store shared by both roles.

    To retain an Ed25519 identity, supply its key and an independently verified
    single-key v1 snapshot. Existing PEMs and trust files remain untouched.
    """
    _check(role, password)
    if legacy_key is not None or legacy_trust is not None:
        if (
            not isinstance(legacy_key, Ed25519PrivateKey)
            or legacy_trust is None
            or legacy_trust.schema_version != TRUST_V1
            or legacy_trust.keys != (public_record(legacy_key),)
            or legacy_trust.threshold != 1
            or legacy_trust.revoked_keys
        ):
            raise PreservationError("legacy key requires matching independent v1 trust")
    with _store(root, create=True) as (fd, history):
        if history.current(role) is not None:
            raise PreservationError("signing role already exists")
        if legacy_key is not None:
            # An incomplete restore or interrupted write can leave generations
            # outside the index. Do not assume a legacy key was never used.
            present = {
                name
                for name in safefs.list_dir(fd)
                if re.fullmatch(r"[0-9a-f]{64}", name)
            }
            if present != {entry.name for entry in history.generations}:
                raise PreservationError("incomplete signing history for legacy key")
        return _publish(
            fd, history, role, password, legacy_key or Ed25519PrivateKey.generate()
        )


def load_identity(root: Path, role: Role, password: bytes) -> Identity:
    """Unlock only the active generation, without fallback or key creation."""
    _check(role, password)
    with _store(root) as (fd, history):
        entry = history.current(role)
        if entry is None:
            raise PreservationError("signing role is not initialized")
        return _unlock(fd, entry, password)


def rotate_identity(
    root: Path,
    role: Role,
    password: bytes,
    *,
    expected_generation: str,
    new_password: bytes | None = None,
) -> Identity:
    """Replace both signers after unlocking the exact expected generation.

    Rotation changes no archives, remote enrollment, or prior trust snapshots.
    """
    _check(role, password)
    replacement = password if new_password is None else new_password
    _check(role, replacement)
    with _store(root) as (fd, history):
        _unlock(fd, history.require_current(role, expected_generation), password)
        return _publish(fd, history, role, replacement, Ed25519PrivateKey.generate())


@contextmanager
def signing_session(
    root: Path,
    role: Role,
    password: bytes,
    *,
    expected_generation: str,
) -> Generator[Identity]:
    """Hold the local rotation lock while using an explicitly selected generation.

    Use the unlocked pair only inside this context. Recheck the generation for
    each operation, including retries after an interruption.
    """
    _check(role, password)
    with _store(root) as (fd, history):
        yield _unlock(fd, history.require_current(role, expected_generation), password)
