"""Exact local OpenFace sharing choices, separate from discovery and receiving."""

from __future__ import annotations

from typing import Self

from pydantic import Field, model_validator

from .models import MAX_METADATA_BYTES, Digest, PreservationError, Record
from .openface import OpenFaceSelection
from .signing import canonical_bytes, digest


class OpenFaceShare(Record):
    """One explicit held-copy mapping; native verification is a live receipt."""

    manifest: Digest
    source: str = Field(max_length=2048)
    selection: OpenFaceSelection
    entry_sha256: Digest
    torrent_sha256: Digest
    entry_bytes: int = Field(gt=0, le=MAX_METADATA_BYTES)
    torrent_bytes: int = Field(gt=0, le=MAX_METADATA_BYTES)
    objects: tuple[Digest | None, ...] = Field(min_length=1, max_length=10_000)
    enabled: bool = True
    generation: int = Field(default=0, ge=0, le=2**53 - 1)
    verified: bool = False
    error: str | None = Field(default=None, max_length=400)

    @model_validator(mode="after")
    def valid_source(self) -> Self:
        """Keep an exact credential-free source and at least one held object."""
        from .openface_find import source_url

        if source_url(self.source) != self.source or not any(self.objects):
            raise PreservationError("openface_sharing_mapping_invalid")
        return self

    @property
    def key(self) -> str:
        """Bind original evidence, scope and exact held bytes without live status."""
        return digest(
            canonical_bytes(
                {
                    "domain": "sovereign.openface-sharing.v1",
                    **self.model_dump(
                        mode="json",
                        exclude={"enabled", "generation", "verified", "error"},
                    ),
                }
            )
        )
