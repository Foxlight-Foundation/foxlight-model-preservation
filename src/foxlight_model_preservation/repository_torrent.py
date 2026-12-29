"""Shared, offline decoding for repository torrents with native file indices."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import cast

from .models import PreservationError

MAX_TORRENT_BYTES = 16 * 1024 * 1024
MAX_TORRENT_FILES = 10_000


def _bdecode(
    data: bytes, index: int, depth: int, span: list[int]
) -> tuple[object, int]:
    """Strict bencode; returns (value, next index). Dict keys must be sorted."""
    if depth > 64:
        raise PreservationError("repository_torrent_invalid")
    try:
        lead = data[index : index + 1]
        if lead == b"i":
            end = data.index(b"e", index)
            digits = data[index + 1 : end]
            if not re.fullmatch(rb"-?(0|[1-9][0-9]{0,18})", digits) or digits == b"-0":
                raise PreservationError("repository_torrent_invalid")
            return int(digits), end + 1
        if lead == b"l":
            items: list[object] = []
            index += 1
            while data[index : index + 1] != b"e":
                value, index = _bdecode(data, index, depth + 1, span)
                items.append(value)
            return items, index + 1
        if lead == b"d":
            mapping: dict[bytes, object] = {}
            index += 1
            previous: bytes | None = None
            while data[index : index + 1] != b"e":
                key, index = _bdecode(data, index, depth + 1, span)
                if not isinstance(key, bytes) or (
                    previous is not None and key <= previous
                ):
                    raise PreservationError("repository_torrent_invalid")
                start = index
                mapping[key], index = _bdecode(data, index, depth + 1, span)
                if key == b"info" and depth == 0:
                    span.extend((start, index))
                previous = key
            return mapping, index + 1
        colon = data.index(b":", index)
        length = data[index:colon]
        if not re.fullmatch(rb"0|[1-9][0-9]{0,9}", length):
            raise PreservationError("repository_torrent_invalid")
        end = colon + 1 + int(length)
        if end > len(data):
            raise PreservationError("repository_torrent_invalid")
        return data[colon + 1 : end], end
    except ValueError as error:
        raise PreservationError("repository_torrent_invalid") from error


@dataclass(frozen=True)
class TorrentFile:
    """One file in a torrent, by its path inside the model repository."""

    path: str
    size_bytes: int
    # Position in the torrent's own file table, padding files included; this
    # is the index libtorrent uses for priorities and progress.
    index: int


@dataclass(frozen=True)
class RepositoryTorrent:
    """Transport facts from the original bytes, without any model authority."""

    name: str
    files: tuple[TorrentFile, ...]
    top: dict[bytes, object]
    info: dict[bytes, object]
    v1: str
    v2: str


def _text(value: object) -> str:
    if not isinstance(value, bytes):
        raise PreservationError("repository_torrent_invalid")
    try:
        return value.decode("utf-8")
    except UnicodeDecodeError as error:
        raise PreservationError("repository_torrent_invalid") from error


def read_repository_torrent(
    data: bytes, *, max_files: int = MAX_TORRENT_FILES
) -> RepositoryTorrent:
    """Read a bounded multi-file table and hash the exact encoded info span.

    The caller must match the required transport hashes and apply its own
    source-specific file, provenance and network policy before use.
    """
    if not 0 < max_files <= MAX_TORRENT_FILES or len(data) > MAX_TORRENT_BYTES:
        raise PreservationError("repository_torrent_invalid")
    span: list[int] = []
    decoded, end = _bdecode(data, 0, 0, span)
    if end != len(data) or not isinstance(decoded, dict) or len(span) != 2:
        raise PreservationError("repository_torrent_invalid")
    top = cast(dict[bytes, object], decoded)
    info = top.get(b"info")
    if not isinstance(info, dict):
        raise PreservationError("repository_torrent_invalid")
    raw_info = data[span[0] : span[1]]
    fields = cast(dict[bytes, object], info)
    name = _text(fields.get(b"name"))
    listed = fields.get(b"files")
    # A hybrid torrent can have an alignment row for every real file.
    # Refuse an oversized table intact. Slicing before removing padding can
    # silently drop the final files from a rescue or a mirror's object map.
    rows = cast(list[object], listed) if isinstance(listed, list) else []
    if len(rows) > 2 * max_files:
        raise PreservationError("repository_torrent_invalid")
    files: list[TorrentFile] = []
    for position, item in enumerate(rows):
        if not isinstance(item, dict):
            raise PreservationError("repository_torrent_invalid")
        record = cast(dict[bytes, object], item)
        length, parts = record.get(b"length"), record.get(b"path")
        if type(length) is not int or length < 0 or not isinstance(parts, list):
            raise PreservationError("repository_torrent_invalid")
        attributes = record.get(b"attr", b"")
        if not isinstance(attributes, bytes):
            raise PreservationError("repository_torrent_invalid")
        if b"p" in attributes:
            continue  # BEP 47 padding, never a model file
        if len(files) >= max_files:
            raise PreservationError("repository_torrent_invalid")
        path = "/".join(_text(part) for part in cast(list[object], parts))
        if (
            not path
            or len(path) > 1024
            or path.startswith("/")
            or "\\" in path
            or any(part in {"", ".", ".."} for part in path.split("/"))
            or any(ord(char) < 32 for char in path)
        ):
            raise PreservationError("repository_torrent_invalid")
        files.append(TorrentFile(path, length, position))
    if not files or len({item.path for item in files}) != len(files):
        raise PreservationError("repository_torrent_invalid")

    return RepositoryTorrent(
        name,
        tuple(files),
        top,
        fields,
        hashlib.sha1(raw_info, usedforsecurity=False).hexdigest(),
        hashlib.sha256(raw_info).hexdigest(),
    )
