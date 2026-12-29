"""Read-only OpenFace discovery with exact review and retained original evidence.

Search claims are not validated archives. Reviewing one pins the complete scope
and both torrent hashes, compares the original documents and checks witnesses.
Only constructed GET paths on the chosen source are used. No hinted URL, peer,
WebSeed, reporting endpoint or upstream daemon is contacted by this adapter.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import cast
from urllib.parse import quote, urlencode, urlsplit

from pydantic import JsonValue, ValidationError

from .hub import repository_id
from .models import MAX_METADATA_BYTES, MAX_TOTAL_BYTES, PreservationError
from .openface import OpenFaceSelection, inspect_openface
from .openface_cache import OpenFaceCache
from .openface_witness import WitnessPolicy, verify_witnesses
from .operations import (
    BudgetExceeded,
    DeadlineExceeded,
    OperationControl,
    OperationError,
)
from .signing import canonical_bytes, digest, strict_json
from .transfer import MirrorHTTPError, TransferPolicy, response

DEFAULT_SOURCE = "https://openface.co"
POLICY = TransferPolicy(max_bytes=16 * 1024**2, timeout=5, deadline_seconds=25)
MAX_SEARCH_BYTES = 2 * 1024**2


def source_url(source: str) -> str:
    """Validate a credential-free catalog base without contacting it."""
    try:
        parsed = urlsplit(source)
        if (
            not source.isascii()
            or len(source) > 2048
            or parsed.scheme not in {"https", "http"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or any(ord(c) <= 32 or ord(c) == 127 for c in source)
            or any(c in source for c in "\\\r\n\0%")
            or any(p in {".", ".."} for p in parsed.path.split("/"))
            or parsed.port == 0
        ):
            raise ValueError("invalid source")
    except ValueError as exc:
        raise PreservationError("openface_source_invalid") from exc
    return source.rstrip("/")


def _object(data: bytes) -> dict[str, JsonValue]:
    value = strict_json(data)
    if not isinstance(value, dict):
        raise PreservationError("openface_response_invalid")
    return value


def _number(value: JsonValue) -> int:
    if type(value) is not int or not 0 <= value <= MAX_TOTAL_BYTES:
        raise PreservationError("openface_response_invalid")
    return value


def _selection(entry: dict[str, JsonValue]) -> OpenFaceSelection:
    raw = entry.get("manifest")
    if (
        not isinstance(raw, dict)
        or raw.get("repo_type") != "model"
        or raw.get("schema_version") != "openface.manifest.v1"
    ):
        raise PreservationError("openface_response_invalid")
    try:
        prefixes = raw.get("include_prefixes")
        if prefixes is not None and not isinstance(prefixes, list):
            raise ValueError("invalid prefixes")
        return OpenFaceSelection.model_validate(
            {
                "repository": raw.get("repo_id"),
                "revision": raw.get("revision"),
                "infohash_v1": raw.get("infohash_v1"),
                "infohash_v2": raw.get("infohash_v2"),
                "subset": raw.get("subset", ""),
                "part_index": raw.get("part_index", 0),
                "part_total": raw.get("part_total", 0),
                "include_prefixes": tuple(prefixes or ()),
            }
        )
    except (ValidationError, TypeError, ValueError) as exc:
        raise PreservationError("openface_response_invalid") from exc


def _listing(
    entry: dict[str, JsonValue], observed: str, source: str, selected: OpenFaceSelection
) -> dict[str, JsonValue]:
    model = cast(dict[str, JsonValue], entry["manifest"])
    slices = entry.get("slice_health")
    if slices is not None and not isinstance(slices, dict):
        raise PreservationError("openface_response_invalid")
    # seeder_count is effective replication: it can be the bottleneck across
    # several partial peers, rather than a count of complete held copies.
    full = slices.get("full_seeders") if isinstance(slices, dict) else None
    partial = slices.get("partial_seeders") if isinstance(slices, dict) else None
    return {
        "selection": selected.model_dump(mode="json"),
        "selection_id": selected.key,
        "source": "openface",
        "source_url": source,
        "repository": selected.repository,
        "size_bytes": _number(model.get("total_size_bytes")),
        "reported_full_copies": _number(full) if full is not None else None,
        "reported_partial_copies": _number(partial) if partial is not None else None,
        "reported_replication": _number(entry["seeder_count"])
        if entry.get("seeder_count") is not None
        else None,
        "observed_at": observed,
        "verification": "discovery_claim_only",
    }


def _page(data: bytes, limit: int, offset: int) -> tuple[list[JsonValue], int]:
    raw = _object(data)
    items = raw.get("items")
    if items is None:
        items = []
    if (
        not isinstance(items, list)
        or len(items) > limit
        or raw.get("limit") != limit
        or type(raw.get("limit")) is not int
        or raw.get("offset") != offset
        or type(raw.get("offset")) is not int
        or _number(raw.get("count")) != len(items)
    ):
        raise PreservationError("openface_response_invalid")
    total = _number(raw.get("total"))
    if items and total < offset + len(items):
        raise PreservationError("openface_response_invalid")
    return items, total


def _search_rows(
    items: list[JsonValue], observed: str, source: str
) -> Iterator[tuple[OpenFaceSelection, dict[str, JsonValue]]]:
    # A catalog can mix pinned revisions with moving branches. Apply the same
    # row checks to the original cached page as to the live response. Archive
    # review and individual cached records still require exact identities.
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            selected = _selection(item)
            row = _listing(item, observed, source, selected)
        except PreservationError:
            continue
        key = selected.key
        if key in seen:
            continue
        seen.add(key)
        yield selected, row


def _retained_rows(
    blobs: dict[str, bytes], observed: str, source: str
) -> Iterator[tuple[OpenFaceSelection, dict[str, JsonValue]]]:
    if "search" in blobs:
        items = _object(blobs["search"]).get("items")
        if items is None:
            return
        if not isinstance(items, list):
            raise PreservationError("openface_cache_invalid")
        yield from _search_rows(items, observed, source)
    else:
        entry = _object(blobs.get("entry", b"{}"))
        selected = _selection(entry)
        yield selected, _listing(entry, observed, source, selected)


class _Reader:
    def __init__(self, source: str, policy: TransferPolicy, control: OperationControl):
        policy.validate()
        self.source, self.policy, self.control = source_url(source), policy, control
        self.received = 0
        control.limit_deadline(control.deadline_after(policy.deadline_seconds))

    def read(self, path: str, bound: int) -> bytes:
        self.control.checkpoint()
        left = self.control.remaining_seconds()
        if left is None or left <= 0:
            raise DeadlineExceeded("OpenFace metadata deadline exceeded")
        policy = replace(self.policy, timeout=min(self.policy.timeout, left))
        try:
            with response(self.source, path, policy, control=self.control) as received:
                if received.status != 200:
                    raise PreservationError("openface_response_invalid")
                length = received.getheader("Content-Length")
                if length is not None and (
                    len(length) > 20
                    or not length.isascii()
                    or not length.isdecimal()
                    or int(length) > bound
                ):
                    raise PreservationError("openface_metadata_too_large")
                data = bytearray()
                while True:
                    self.control.checkpoint()
                    chunk = received.read1(
                        min(
                            65536,
                            bound + 1 - len(data),
                            self.policy.max_bytes + 1 - self.received,
                        )
                    )
                    self.received += len(chunk)
                    self.control.advance(received=len(chunk))
                    if self.received > self.policy.max_bytes:
                        raise BudgetExceeded("OpenFace metadata budget exceeded")
                    data.extend(chunk)
                    if len(data) > bound:
                        raise PreservationError("openface_metadata_too_large")
                    if not chunk:
                        break
                if length is not None and len(data) != int(length):
                    raise PreservationError("openface_response_invalid")
                return bytes(data)
        except OperationError:
            raise
        except MirrorHTTPError as exc:
            code = {404: "openface_not_listed", 429: "openface_rate_limited"}.get(
                exc.status_code, "openface_unavailable"
            )
            raise PreservationError(code) from exc
        except OSError as exc:
            self.control.checkpoint()
            raise PreservationError("openface_unavailable") from exc


def search(
    query: str,
    *,
    source: str = DEFAULT_SOURCE,
    limit: int = 24,
    offset: int = 0,
    offline: bool = False,
    cache: OpenFaceCache | None = None,
    policy: TransferPolicy = POLICY,
    control: OperationControl | None = None,
) -> dict[str, JsonValue]:
    """Read one explicit catalog page, or search only retained source metadata.

    Online search sends words to the selected source. Offline search considers
    previously observed entries only and never silently refreshes them.
    """
    source = source_url(source)
    if (
        len(query) > 200
        or type(limit) is not int
        or not 1 <= limit <= 100
        or type(offset) is not int
        or not 0 <= offset <= 10_000
    ):
        raise PreservationError("openface_query_invalid")
    words = " ".join(query.split())
    control = control or OperationControl()
    skipped = 0
    with control.operation("openface_search"):
        if offline:
            rows: dict[str, dict[str, JsonValue]] = {}
            for blobs, observed in (
                cache.records(digest(source.encode())) if cache else []
            ):
                control.checkpoint()
                for selected, row in _retained_rows(blobs, observed, source):
                    if all(
                        word in (selected.repository + " " + selected.subset).casefold()
                        for word in words.casefold().split()
                    ):
                        rows[selected.key] = row
            matches = sorted(
                rows.values(),
                key=lambda r: str(r["repository"]) + str(r["selection_id"]),
            )
            results, total = matches[offset : offset + limit], len(matches)
        else:
            reader = _Reader(source, policy, control)
            path = "api/v1/repos?" + urlencode(
                {
                    "type": "model",
                    "slim": "1",
                    "limit": limit,
                    "offset": offset,
                    "q": words,
                }
            )
            data = reader.read(path, MAX_SEARCH_BYTES)
            entries, total = _page(data, limit, offset)
            observed = datetime.now(UTC).isoformat()
            results = [row for _, row in _search_rows(entries, observed, source)]
            skipped = len(entries) - len(results)
            control.checkpoint()
            if cache:
                cache.put(
                    digest(
                        canonical_bytes(
                            {
                                "source": source,
                                "query": words,
                                "limit": limit,
                                "offset": offset,
                            }
                        )
                    ),
                    {"search": data},
                    observed,
                    namespace=digest(source.encode()),
                )
        control.checkpoint()
        next_offset = offset + len(results) + skipped
        return {
            "source": "openface",
            "source_url": source,
            "cached": offline,
            "results": cast(list[JsonValue], results),
            "total": total,
            "skipped": skipped,
            "next_offset": next_offset
            if offset < next_offset < total and next_offset <= 10_000
            else None,
        }


@dataclass(frozen=True)
class OpenFaceCandidate:
    """Original exact documents and checks; no download or sharing permission."""

    selection: OpenFaceSelection
    entry: bytes
    metainfo: bytes
    observed_at: str
    source: str
    cached: bool
    inspection: dict[str, JsonValue]
    witnesses: dict[str, JsonValue]

    def view(self, *, files_offset: int = 0) -> dict[str, JsonValue]:
        """Return an explicitly paged metadata review without omitting file count."""
        if type(files_offset) is not int or not 0 <= files_offset <= 10_000:
            raise PreservationError("openface_query_invalid")
        raw = _object(self.entry)
        model = cast(dict[str, JsonValue], raw["manifest"])
        files = cast(list[JsonValue], model["files"])
        selected: list[JsonValue] = [
            {k: f[k] for k in ("path", "size_bytes", "sha256")}
            for f in files[files_offset : files_offset + 100]
            if isinstance(f, dict)
        ]
        end = files_offset + len(selected)
        return {
            **_listing(raw, self.observed_at, self.source, _selection(raw)),
            **self.inspection,
            "witness_verification": self.witnesses,
            "witness_signatures_checked": True,
            "cached": self.cached,
            "files": selected,
            "files_next_offset": end if end < len(files) else None,
        }


@dataclass(frozen=True)
class OpenFaceLink:
    """A model page names a repository and scope, usually without a revision."""

    repository: str
    subset: str = ""
    revision: str | None = None

    def __post_init__(self) -> None:
        """Allow only fields used to construct a model catalog request."""
        repository_id(self.repository)
        if (
            self.subset
            and not re.fullmatch(
                r"[A-Za-z0-9_](?:[A-Za-z0-9._-]{0,78}[A-Za-z0-9_])?", self.subset
            )
        ) or (
            self.revision is not None
            and not re.fullmatch(r"[a-f0-9]{40}", self.revision)
        ):
            raise PreservationError("openface_query_invalid")

    def matches(self, selection: OpenFaceSelection) -> bool:
        """Never resolve a different repository, archive part or pinned revision."""
        return (
            self.repository == selection.repository
            and self.subset == selection.subset
            and self.revision in (None, selection.revision)
        )

    def cached_selection(
        self, cache: OpenFaceCache | None, source: str, control: OperationControl
    ) -> OpenFaceSelection:
        """Offline, require one unambiguous previously checked version."""
        found = None
        for blobs, _ in cache.records(digest(source.encode())) if cache else []:
            control.checkpoint()
            if "entry" not in blobs:
                continue
            selected = _selection(_object(blobs["entry"]))
            if self.matches(selected):
                if found is not None and selected != found:
                    raise PreservationError("openface_link_ambiguous")
                found = selected
        if found is None:
            raise PreservationError("openface_not_cached")
        return found


def _review_key(source: str, selection: OpenFaceSelection) -> str:
    return digest(
        canonical_bytes(
            {"source": source, "selection": selection.model_dump(mode="json")}
        )
    )


def lookup(
    selection: OpenFaceSelection | OpenFaceLink,
    *,
    source: str = DEFAULT_SOURCE,
    offline: bool = False,
    cache: OpenFaceCache | None = None,
    policy: TransferPolicy = POLICY,
    witness_policy: WitnessPolicy | None = None,
    control: OperationControl | None = None,
) -> OpenFaceCandidate:
    """Pin the exact catalog selection for a link or check an existing pin.

    Resolve the entry once. Its scope and hashes govern both inspection and
    the cache key used by subsequent reviews and saves.

    Offline review reruns consistency and current witness policy on original
    cached bytes. Search, review and cache access never create peer sessions.
    """
    source = source_url(source)
    if witness_policy:
        witness_policy.validate()
    control = control or OperationControl()
    with control.operation("openface_lookup"):
        if offline:
            if isinstance(selection, OpenFaceLink):
                selection = selection.cached_selection(cache, source, control)
            kept = cache.get(_review_key(source, selection)) if cache else None
            if kept is None:
                raise PreservationError("openface_not_cached")
            blobs, observed = kept
            if set(blobs) != {"entry", "torrent"}:
                raise PreservationError("openface_cache_invalid")
            entry, torrent = blobs["entry"], blobs["torrent"]
            if _selection(_object(entry)) != selection:
                raise PreservationError("openface_selection_differs")
        else:
            reader = _Reader(source, policy, control)
            entry = reader.read(
                "api/v1/repos/model/"
                + quote(selection.repository, safe="/")
                + "?"
                + urlencode({"subset": selection.subset}),
                MAX_METADATA_BYTES,
            )
            listed = _selection(_object(entry))
            if isinstance(selection, OpenFaceLink):
                if not selection.matches(listed):
                    raise PreservationError("openface_selection_differs")
                selection = listed
            elif listed != selection:
                raise PreservationError("openface_selection_differs")
            torrent = reader.read(
                "api/v1/torrents/" + selection.infohash_v2 + ".torrent",
                MAX_METADATA_BYTES,
            )
            observed = datetime.now(UTC).isoformat()
        inspection = inspect_openface(
            entry,
            torrent,
            repository=selection.repository,
            revision=selection.revision,
            subset=selection.subset,
            part_index=selection.part_index,
            part_total=selection.part_total,
            include_prefixes=selection.include_prefixes,
        )
        model = _object(entry)["manifest"]
        witnesses = verify_witnesses(
            json.dumps(model, ensure_ascii=False, separators=(",", ":")).encode(),
            witness_policy,
        )
        control.checkpoint()
        if cache and not offline:
            cache.put(
                _review_key(source, selection),
                {"entry": entry, "torrent": torrent},
                observed,
                namespace=digest(source.encode()),
            )
        control.checkpoint()
        return OpenFaceCandidate(
            selection, entry, torrent, observed, source, offline, inspection, witnesses
        )


def cached_selection(
    cache: OpenFaceCache, selection_id: str, *, source: str = DEFAULT_SOURCE
) -> OpenFaceSelection:
    """Resolve a previously displayed exact selection without a network lookup."""
    source = source_url(source)
    for blobs, observed in cache.records(digest(source.encode())):
        for selected, _ in _retained_rows(blobs, observed, source):
            if selected.key == selection_id:
                return selected
    raise PreservationError("openface_not_cached")
