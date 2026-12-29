"""Bounded private OpenFace metadata cache, never model storage or authority."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from . import safefs
from .models import MAX_METADATA_BYTES, Digest, PreservationError, Record
from .signing import digest, encode_record, strict_json
from .storage import atomic_bytes, directory, read_metadata, writer_lock

MAX_CACHE_BYTES = 32 * 1024**2
MAX_CACHE_RECORDS = 32
_CACHE_FILE = re.compile(
    r"(?:[a-f0-9]{64}\.(?:entry|torrent|search)|\.pending-[a-f0-9]{32})"
)


class _Blob(Record):
    suffix: Literal["entry", "torrent", "search"]
    sha256: Digest
    size: int = Field(ge=0, le=MAX_METADATA_BYTES)


class _Row(Record):
    key: Digest
    namespace: Digest
    observed_at: str = Field(max_length=64)
    blobs: tuple[_Blob, ...] = Field(min_length=1, max_length=2)

    @model_validator(mode="after")
    def layout(self) -> _Row:
        if tuple(b.suffix for b in self.blobs) not in {
            ("search",),
            ("entry", "torrent"),
        }:
            raise ValueError("invalid OpenFace cache layout")
        return self


class _Index(Record):
    schema_version: Literal["sovereign.openface.cache.v1"] = (
        "sovereign.openface.cache.v1"
    )
    rows: tuple[_Row, ...] = Field(default=(), max_length=MAX_CACHE_RECORDS)

    @model_validator(mode="after")
    def bounded(self) -> _Index:
        if (
            len({r.key for r in self.rows}) != len(self.rows)
            or sum(b.size for r in self.rows for b in r.blobs) > MAX_CACHE_BYTES
        ):
            raise ValueError("invalid OpenFace cache bounds")
        return self


def _index(root: int) -> _Index:
    try:
        data = read_metadata(root, "index.json")
        strict_json(data)
        return _Index.model_validate_json(data)
    except FileNotFoundError:
        return _Index()


class OpenFaceCache:
    """Retain exact search/entry/torrent bytes under finite, recoverable limits.

    Every read rechecks digests; callers must still revalidate scope and current
    witness policy. Cache eviction never removes a model object or saved copy.
    """

    def __init__(self, home: Path) -> None:
        self.home = home

    def get(self, key: str) -> tuple[dict[str, bytes], str] | None:
        """Read one retained exact request without any implicit network refresh."""
        try:
            with directory(self.home) as root, writer_lock(root):
                row = next((r for r in _index(root).rows if r.key == key), None)
                if row is None:
                    return None
                return _read_row(root, row), row.observed_at
        except FileNotFoundError:
            return None

    def records(self, namespace: str) -> list[tuple[dict[str, bytes], str]]:
        """Read retained observations for one source for local-only searching."""
        try:
            with directory(self.home) as root, writer_lock(root):
                return [
                    (_read_row(root, r), r.observed_at)
                    for r in _index(root).rows
                    if r.namespace == namespace
                ]
        except FileNotFoundError:
            return []

    def put(
        self, key: str, blobs: dict[str, bytes], observed_at: str, *, namespace: str
    ) -> None:
        """Atomically retain original metadata, evicting oldest cache records.

        Withdraw evicted index rows before deleting their files. Publish the new
        row last. A stopped writer can leave only unreferenced scratch metadata,
        which the next writer removes before consuming more storage.
        """
        try:
            row = _Row.model_validate(
                {
                    "key": key,
                    "namespace": namespace,
                    "observed_at": observed_at,
                    "blobs": tuple(
                        {"suffix": k, "sha256": digest(v), "size": len(v)}
                        for k, v in blobs.items()
                    ),
                }
            )
        except ValueError as exc:
            raise PreservationError("openface_cache_invalid") from exc
        with directory(self.home, create=True) as root, writer_lock(root):
            previous = _index(root)
            rows = [r for r in previous.rows if r.key != key]
            incoming = sum(b.size for b in row.blobs)
            if incoming > MAX_CACHE_BYTES:
                raise PreservationError("openface_cache_capacity")
            while (
                len(rows) >= MAX_CACHE_RECORDS
                or sum(b.size for r in rows for b in r.blobs) + incoming
                > MAX_CACHE_BYTES
            ):
                rows.pop(0)
            retained = {f"{r.key}.{b.suffix}" for r in rows for b in r.blobs}
            atomic_bytes(root, "index.json", encode_record(_Index(rows=tuple(rows))))
            for name in safefs.list_dir(root):
                if _CACHE_FILE.fullmatch(name) and name not in retained:
                    safefs.unlink_at(root, name)
            os.fsync(root)
            if safefs.free_bytes(root) < incoming + 16 * 1024**2:
                raise PreservationError("openface_cache_storage_unavailable")
            for suffix, data in blobs.items():
                atomic_bytes(root, f"{key}.{suffix}", data)
            atomic_bytes(root, "index.json", encode_record(_Index(rows=(*rows, row))))

    def clear(self) -> None:
        """Remove only this cache's recognized metadata files, never model data."""
        with directory(self.home, create=True) as root, writer_lock(root):
            atomic_bytes(root, "index.json", encode_record(_Index()))
            for name in safefs.list_dir(root):
                if _CACHE_FILE.fullmatch(name):
                    safefs.unlink_at(root, name)
            os.fsync(root)


def _read_row(root: int, row: _Row) -> dict[str, bytes]:
    result: dict[str, bytes] = {}
    for blob in row.blobs:
        data = read_metadata(root, f"{row.key}.{blob.suffix}")
        if len(data) != blob.size or digest(data) != blob.sha256:
            raise PreservationError("openface_cache_invalid")
        result[blob.suffix] = data
    return result
