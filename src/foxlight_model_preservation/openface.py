"""Inspect a local OpenFace model entry and its hybrid torrent without joining it.

The original records stay with the caller. An inspection checks consistency of
untrusted metadata only. It cannot authorize acquisition, serving or execution.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any, Literal, cast

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    ValidationError,
    model_validator,
)

from .hub import repository_id
from .models import (
    MAX_METADATA_BYTES,
    MAX_TOTAL_BYTES,
    Digest,
    PreservationError,
    Record,
    canonical_path,
    check_file_paths,
)
from .repository_torrent import (
    MAX_TORRENT_FILES,
    RepositoryTorrent,
    read_repository_torrent,
)
from .signing import canonical_bytes, digest, strict_json
from .torrent_binding import torrent_engine, torrent_path


class _File(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True)
    path: str
    size_bytes: int = Field(ge=0, le=MAX_TOTAL_BYTES)
    sha256: Digest
    pieces_root: str = Field(default="", pattern=r"^([a-f0-9]{64})?$")


class _Scope(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True)
    subset: str = Field(default="", max_length=80)
    part_index: int = Field(default=0, ge=0, le=MAX_TOTAL_BYTES)
    part_total: int = Field(default=0, ge=0, le=MAX_TOTAL_BYTES)
    include_prefixes: list[str] = Field(default_factory=list, max_length=128)

    @model_validator(mode="after")
    def exact_scope(self) -> _Scope:
        """Accept canonical labels and prefixes without guessing a selection."""
        if self.subset and (
            not re.fullmatch(r"[A-Za-z0-9._-]+", self.subset)
            or self.subset.startswith(("-", "."))
            or self.subset.endswith(("-", "."))
        ):
            raise ValueError("subset must be a canonical OpenFace label")
        if self.include_prefixes != sorted(set(self.include_prefixes)):
            raise ValueError("prefixes must be unique and sorted")
        for prefix in self.include_prefixes:
            if (
                not prefix
                or len(prefix) > 1024
                or prefix != prefix.strip()
                or "," in prefix
            ):
                raise ValueError("invalid include prefix")
            # A final literal prefix is not a complete filename: "model."
            # and "CON" can match portable "model.json" and "CONfig.json".
            # Directory components still obey the ordinary path contract.
            canonical_path(prefix[:-1] if prefix.endswith("/") else prefix + "x")
        if (
            self.include_prefixes or self.part_index or self.part_total
        ) and not self.subset:
            raise ValueError("a scoped archive requires an explicit subset label")
        if self.part_index or self.part_total:
            if not 1 <= self.part_index <= self.part_total or self.part_total < 2:
                raise ValueError("invalid partition position")
            width = 4 if self.part_total >= 1000 else 3
            numbers = f"{self.part_index:0{width}d}-of-{self.part_total:0{width}d}"
            if self.subset != "part-" + numbers and not self.subset.endswith(
                "-p" + numbers
            ):
                raise ValueError("partition label and position differ")
        return self


class OpenFaceSelection(Record):
    """One exact model revision, archive scope and pair of transport identities.

    A selection is descriptive metadata, never a transfer or authority grant.
    Its key distinguishes revisions and subsets even within one repository.
    """

    repository: str
    revision: str = Field(pattern=r"^[a-f0-9]{40}$")
    infohash_v1: str = Field(pattern=r"^[a-f0-9]{40}$")
    infohash_v2: Digest
    subset: str = Field(default="", max_length=80)
    part_index: int = Field(default=0, ge=0, le=MAX_TOTAL_BYTES)
    part_total: int = Field(default=0, ge=0, le=MAX_TOTAL_BYTES)
    include_prefixes: tuple[str, ...] = Field(default=(), max_length=128)

    @model_validator(mode="after")
    def valid_repository(self) -> OpenFaceSelection:
        """Require a portable exact repository identifier."""
        repository_id(self.repository)
        _Scope(
            subset=self.subset,
            part_index=self.part_index,
            part_total=self.part_total,
            include_prefixes=list(self.include_prefixes),
        )
        return self

    @property
    def key(self) -> str:
        """Return the cache identity of this complete immutable selection."""
        return digest(canonical_bytes(self.model_dump(mode="json")))


class _Model(_Scope):
    # Project only the fields we can check. Never reconstruct witness input
    # from this projection or use optional ratings or links as policy.
    model_config = ConfigDict(strict=True, frozen=True)
    schema_version: Literal["openface.manifest.v1"]
    packing_version: Literal["", "1.0", "1.1"] = ""
    repo_type: Literal["model"]
    repo_id: str
    revision: str = Field(pattern=r"^[a-f0-9]{40}$")
    total_size_bytes: int = Field(gt=0, le=MAX_TOTAL_BYTES)
    piece_length: int = Field(ge=16384, le=256 * 1024**2)
    infohash_v1: str = Field(pattern=r"^[a-f0-9]{40}$")
    infohash_v2: Digest
    files: list[_File] = Field(min_length=1, max_length=MAX_TORRENT_FILES)


def _piece_root(layer: bytes, piece: int) -> bytes:
    """Fold a BEP 52 piece layer using the zero subtree at the piece level."""
    pad = bytes(32)
    for _ in range((piece // 16384).bit_length() - 1):
        pad = hashlib.sha256(pad + pad).digest()
    hashes = [layer[i : i + 32] for i in range(0, len(layer), 32)]
    while len(hashes) > 1:
        if len(hashes) % 2:
            hashes.append(pad)
        hashes = [
            hashlib.sha256(hashes[i] + hashes[i + 1]).digest()
            for i in range(0, len(hashes), 2)
        ]
        pad = hashlib.sha256(pad + pad).digest()
    return hashes[0]


def _check_files(model: _Model, torrent: RepositoryTorrent) -> None:
    """Require identical v1 rows, v2 tree, padding, and piece layer roots."""
    paths = [canonical_path(item.path) for item in model.files]
    check_file_paths(paths)
    # BEP 52 traverses each directory before its next sibling, so a/b
    # precedes a.txt. Compare components without reordering signed rows.
    if paths != sorted(paths, key=lambda path: path.split("/")) or any(
        p.split("/")[0].casefold() == ".pad" for p in paths
    ):
        raise PreservationError("openface_file_layout_invalid")
    total = sum(item.size_bytes for item in model.files)
    piece = model.piece_length
    if model.packing_version != "1.1" and piece > 32 * 1024**2:
        raise PreservationError("openface_size_invalid")
    if total != model.total_size_bytes or piece & (piece - 1):
        raise PreservationError("openface_size_invalid")
    layers_raw = torrent.top.get(b"piece layers", {})
    if not isinstance(layers_raw, dict):
        raise PreservationError("openface_piece_layers_invalid")
    layers = cast(dict[bytes, object], layers_raw)
    checked: dict[bytes, int] = {}
    objects: dict[str, tuple[int, str]] = {}
    tree: dict[bytes, object] = {}
    rows: list[dict[bytes, object]] = []
    remaining = total
    piece_count = 0
    indexed = model.packing_version == "1.1"
    for position, item in enumerate(model.files, start=1):
        if model.include_prefixes and not any(
            item.path.startswith(prefix) for prefix in model.include_prefixes
        ):
            raise PreservationError("openface_file_outside_scope")
        size = item.size_bytes
        identity = (size, item.pieces_root)
        if objects.setdefault(item.sha256, identity) != identity:
            raise PreservationError("openface_conflicting_object")
        parts = [part.encode() for part in item.path.split("/")]
        node = tree
        for part in parts:
            node = cast(dict[bytes, object], node.setdefault(part, {}))
        leaf: dict[bytes, object] = {b"length": size}
        node[b""] = leaf
        root = bytes.fromhex(item.pieces_root)
        if bool(size) != bool(root) or (
            0 < size <= 16384 and root.hex() != item.sha256
        ):
            raise PreservationError("openface_file_root_invalid")
        if size == 0 and item.sha256 != digest(b""):
            raise PreservationError("openface_empty_file_invalid")
        if root:
            leaf[b"pieces root"] = root
        count = (size + piece - 1) // piece
        piece_count += count
        if count > 1:
            layer = layers.get(root)
            if not isinstance(layer, bytes) or len(layer) != 32 * count:
                raise PreservationError("openface_piece_layers_invalid")
            if root not in checked:
                if _piece_root(layer, piece) != root:
                    raise PreservationError("openface_piece_layers_invalid")
                checked[root] = size
            elif checked[root] != size:
                raise PreservationError("openface_piece_layers_invalid")
        rows.append({b"length": size, b"path": parts})
        remaining -= size
        pad = (-size) % piece
        # OpenFace 1.1 numbers by real file position, including empty and
        # aligned files. Only multi-file archives pad the final file.
        # Legacy entries use bare lengths and omit the final pad.
        needs_pad = len(model.files) > 1 if indexed else remaining > 0
        if pad and needs_pad:
            label = f"{position}-{pad}" if indexed else str(pad)
            rows.append(
                {b"length": pad, b"attr": b"p", b"path": [b".pad", label.encode()]}
            )
    if layers.keys() != checked.keys():
        raise PreservationError("openface_piece_layers_invalid")
    pieces = torrent.info.get(b"pieces")
    if (
        not isinstance(pieces, bytes)
        or len(pieces) != 20 * piece_count
        or torrent.info
        != {
            b"meta version": 2,
            b"name": torrent.name.encode(),
            b"piece length": piece,
            b"pieces": pieces,
            b"files": rows,
            b"file tree": tree,
        }
    ):
        raise PreservationError("openface_file_table_differs")


def _check_native(data: bytes, torrent: RepositoryTorrent) -> None:
    """Compare the optional native parser's indices without creating a session."""
    engine = cast(Any, torrent_engine())
    try:
        info = engine.torrent_info(data)
        files = info.files()
        hashes = info.info_hashes()
        native = [
            (i, torrent_path(files, i), files.file_size(i))
            for i in range(files.num_files())
            if not (files.file_flags(i) & files.flag_pad_file)
        ]
    except (ValueError, RuntimeError, OverflowError) as exc:
        raise PreservationError("openface_native_parse_failed") from exc
    if (
        str(hashes.v1) != torrent.v1
        or str(hashes.v2) != torrent.v2
        or native
        != [
            (item.index, torrent.name + "/" + item.path, item.size_bytes)
            for item in torrent.files
        ]
    ):
        raise PreservationError("openface_native_table_differs")


def inspect_openface(
    entry: bytes,
    metainfo: bytes,
    *,
    repository: str,
    revision: str,
    native: bool = False,
    subset: str = "",
    part_index: int = 0,
    part_total: int = 0,
    include_prefixes: tuple[str, ...] = (),
) -> dict[str, JsonValue]:
    """Compare an explicitly selected model archive with local torrent bytes.

    Subsets and numbered partitions require the exact scope from the caller.
    Prefixes use OpenFace's literal path-prefix semantics. No network access,
    key enrollment, signature verification or payload transfer is performed.
    """
    if len(entry) > MAX_METADATA_BYTES or len(metainfo) > MAX_METADATA_BYTES:
        raise PreservationError("openface_metadata_too_large")
    raw = strict_json(entry)
    if not isinstance(raw, dict):
        raise PreservationError("openface_entry_invalid")
    try:
        model = _Model.model_validate(raw.get("manifest"))
        expected_scope = _Scope(
            subset=subset,
            part_index=part_index,
            part_total=part_total,
            include_prefixes=sorted(include_prefixes),
        )
    except ValidationError as exc:
        raise PreservationError("openface_entry_invalid") from exc
    if any(
        getattr(model, name) != getattr(expected_scope, name)
        for name in ("subset", "part_index", "part_total", "include_prefixes")
    ):
        raise PreservationError("openface_selection_differs")
    if model.repo_id != repository_id(repository) or model.revision != revision:
        raise PreservationError("openface_selection_differs")
    torrent = read_repository_torrent(metainfo)
    expected_name = repository.replace("/", "--")
    if subset:
        expected_name += "--" + subset
    expected_name += "@" + revision[:12]
    if (
        torrent.name != expected_name
        or torrent.v1 != model.infohash_v1
        or torrent.v2 != model.infohash_v2
    ):
        raise PreservationError("openface_torrent_differs")
    _check_files(model, torrent)
    if native:
        _check_native(metainfo, torrent)
    return {
        "repository": repository,
        "revision": revision,
        "subset": model.subset,
        "part_index": model.part_index,
        "part_total": model.part_total,
        "include_prefixes": list(model.include_prefixes),
        "source": "openface",
        "entry_sha256": digest(entry),
        "metainfo_sha256": digest(metainfo),
        "infohash_v1": torrent.v1,
        "infohash_v2": torrent.v2,
        "file_count": len(model.files),
        "total_bytes": model.total_size_bytes,
        "native_table_checked": native,
        "verification": "metadata_consistency_only",
        "witness_signatures_checked": False,
        "file_bytes_checked": False,
        "authority": "none",
        "peer_network_started": False,
        "sharing_started": False,
    }
