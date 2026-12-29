"""Pirate Face as a Find source: search, torrent entries and rescue requests.

The explicit CLI lookup and offline import live in ``pirateface`` and
``pirateface_import``; this module is what Find uses.

Pirate Face (pirateface.co) indexes Hugging Face models as community torrents
and hosts no files. Sovereign uses only the interfaces Pirate Face documents or
its clients use: keyword search, the organization listing, one model’s entry
``/api/torrents?repo=``, that entry's ``.torrent`` file and ``/api/rescue``.

Searching sends the search words to pirateface.co, so it is a one-time choice,
as for Hugging Face. A rescue request is sent only when the person asks.
Everything here is hostile input: responses are size-bounded, parsed strictly,
and a torrent file is accepted only when its v1 infohash matches the entry.
Nothing here grants trust; files are checked against fingerprints before they
are kept, like any other save.
"""

from __future__ import annotations

import http.client
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import cast
from urllib.parse import quote, unquote, urlencode, urlsplit

from .hub import repository_id
from .models import PreservationError
from .pirateface import DEFAULT_SOURCE as PIRATE_FACE
from .repository_torrent import (
    MAX_TORRENT_BYTES as MAX_TORRENT_BYTES,
)
from .repository_torrent import (
    MAX_TORRENT_FILES as MAX_TORRENT_FILES,
)
from .repository_torrent import (
    TorrentFile as TorrentFile,
)
from .repository_torrent import (
    read_repository_torrent,
)
from .transfer import (
    MirrorHTTPError,
    PinnedConnection,
    TransferPolicy,
    response,
)

SEARCH_LIMIT = 24
MAX_SEARCH_BYTES = 512 * 1024
MAX_ENTRY_BYTES = 4 * 1024 * 1024
POLICY = TransferPolicy(timeout=15, deadline_seconds=60)

_INFOHASH = re.compile(r"[0-9a-f]{40}")
_REVISION = re.compile(r"[0-9a-f]{40}")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_LINE = re.compile(
    r"(?P<repository>\S+)\s+(?P<size>\d+(?:\.\d+)?)\s(?P<unit>(?:[KMGT]i?)?B)\s+"
    r"(?P<seeds>\d+) seeds?\s+(?P<magnet>magnet:\?\S+)"
)
_UNITS = {
    "B": 1,
    "KB": 10**3,
    "MB": 10**6,
    "GB": 10**9,
    "TB": 10**12,
    "KiB": 1024,
    "MiB": 1024**2,
    "GiB": 1024**3,
    "TiB": 1024**4,
}


def _read(
    source: str | None, relative: str, bound: int, policy: TransferPolicy | None
) -> bytes:
    try:
        with response(source or PIRATE_FACE, relative, policy or POLICY) as received:
            data = received.read(bound + 1)
    except MirrorHTTPError as error:
        if error.status_code == 404:
            raise PreservationError("pirate_face_not_listed") from error
        if error.status_code == 429:
            raise PreservationError("pirate_face_rate_limited") from error
        raise PreservationError("pirate_face_unavailable") from error
    except (OSError, PreservationError) as error:
        raise PreservationError("pirate_face_unavailable") from error
    if len(data) > bound:
        raise PreservationError("pirate_face_response_too_large")
    return data


def _web_seed_revision(url: str, repository: str) -> str | None:
    """The exact commit a Pirate Face web-seed URL names, if it names one."""
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.hostname != "pirateface.co":
        return None
    prefix = "/api/ws/" + repository + "/"
    path = unquote(parsed.path)
    if not path.startswith(prefix):
        return None
    revision = path[len(prefix) :].strip("/")
    return revision if _REVISION.fullmatch(revision) else None


@dataclass(frozen=True)
class SwarmResult:
    """One Pirate Face search hit; descriptive only."""

    repository: str
    size_bytes: int
    seeds: int
    infohash: str
    revision: str | None

    def view(self) -> dict[str, object]:
        """Return the JSON shape Find shows."""
        return {
            "source": "pirateface",
            "repository": self.repository,
            "name": self.repository.split("/", 1)[1],
            "owner": self.repository.split("/", 1)[0],
            "size_bytes": self.size_bytes,
            "seeds": self.seeds,
            "infohash": self.infohash,
            "revision": self.revision,
        }


def _result(line: str) -> SwarmResult | None:
    match = _LINE.fullmatch(line.strip())
    if match is None:
        return None
    try:
        repository = repository_id(match["repository"])
    except PreservationError:
        return None
    query = urlsplit(match["magnet"]).query
    infohash, revision = None, None
    for part in query.split("&"):
        key, _, value = part.partition("=")
        if key == "xt" and value.lower().startswith("urn:btih:"):
            candidate = value[9:].lower()
            infohash = candidate if _INFOHASH.fullmatch(candidate) else infohash
        elif key == "ws":
            revision = _web_seed_revision(unquote(value), repository)
    if infohash is None:
        return None
    return SwarmResult(
        repository=repository,
        size_bytes=int(float(match["size"]) * _UNITS[match["unit"]]),
        seeds=int(match["seeds"]),
        infohash=infohash,
        revision=revision,
    )


def search(
    query: str,
    *,
    limit: int = SEARCH_LIMIT,
    source: str | None = None,
    policy: TransferPolicy | None = None,
) -> list[SwarmResult]:
    """Search Pirate Face's listed torrents; the words go to pirateface.co."""
    words = [word for word in " ".join(query.split())[:200].split(" ") if word]
    if not words:
        return []
    path = "s/" + "+".join(quote(word, safe="") for word in words)
    try:
        text = _read(source, path, MAX_SEARCH_BYTES, policy).decode("utf-8")
    except UnicodeDecodeError as error:
        raise PreservationError("pirate_face_response_invalid") from error
    except PreservationError as error:
        if str(error) == "pirate_face_not_listed":
            return []
        raise
    results: list[SwarmResult] = []
    seen: set[str] = set()
    for line in text.splitlines():
        found = _result(line)
        if found is not None and found.repository not in seen:
            seen.add(found.repository)
            results.append(found)
        if len(results) >= max(1, min(limit, 100)):
            break
    return results


def organization_repositories(
    query: str,
    *,
    source: str | None = None,
    policy: TransferPolicy | None = None,
) -> list[str]:
    """Return matching publisher names only. File and version review stays separate."""
    words = query.lower().split()
    if not words or not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,95}", words[0]):
        return []
    if any("/" in word or "\\" in word or ":" in word for word in words):
        return []
    publisher = words[0]
    path = "api/orgs/listing?" + urlencode({"namespaces": publisher})
    try:
        data = _read(source, path, MAX_SEARCH_BYTES, policy)
    except PreservationError as error:
        if str(error) == "pirate_face_not_listed":
            return []
        raise
    try:
        listing = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError) as error:
        raise PreservationError("pirate_face_response_invalid") from error
    if not isinstance(listing, dict):
        raise PreservationError("pirate_face_response_invalid")
    ids = cast(dict[str, object], listing).get("ids")
    if not isinstance(ids, list):
        raise PreservationError("pirate_face_response_invalid")

    # The host returns compact IDs once. Both UIs page the same list locally.
    # Keep enough room in the 512 KiB control response for JSON framing.
    matches: list[str] = []
    seen: set[str] = set()
    remaining = 480 * 1024
    for raw in cast(list[object], ids):
        if not isinstance(raw, str):
            continue
        try:
            repo = repository_id(raw)
        except PreservationError:
            continue
        owner, name = repo.lower().split("/")
        if owner != publisher or repo in seen or not all(w in name for w in words[1:]):
            continue
        remaining -= len(repo) + 4
        if remaining < 0:
            raise PreservationError("pirate_face_response_too_large")
        seen.add(repo)
        matches.append(repo)
    # Preserve the publisher's ordering within each relevance tier.
    return sorted(matches, key=lambda repo: publisher not in repo.split("/")[1].lower())


@dataclass(frozen=True)
class SwarmEntry:
    """Pirate Face's entry for one repository (or one per-quant torrent)."""

    repository: str
    revision: str | None
    on_hub: bool
    seeders: int
    leechers: int
    infohash: str
    torrent_path: str
    # SHA-256s Pirate Face recorded from Hugging Face, by path.
    hashes: tuple[tuple[str, str], ...]

    def view(self) -> dict[str, object]:
        """Return the JSON shape Find shows."""
        return {
            "repository": self.repository,
            "revision": self.revision,
            "on_hub": self.on_hub,
            "seeders": self.seeders,
            "leechers": self.leechers,
            "infohash": self.infohash,
        }


def _count(value: object) -> int:
    return value if type(value) is int and value >= 0 else 0


def lookup(
    repository: str,
    *,
    quant: str | None = None,
    source: str | None = None,
    policy: TransferPolicy | None = None,
) -> SwarmEntry | None:
    """One repository's torrent entry, or None when Pirate Face doesn't list it."""
    repository = repository_id(repository)
    params = {"repo": repository, **({"quant": quant} if quant else {})}
    try:
        data = _read(
            source, "api/torrents?" + urlencode(params), MAX_ENTRY_BYTES, policy
        )
    except PreservationError as error:
        if str(error) == "pirate_face_not_listed":
            return None
        raise
    try:
        parsed = json.loads(data)
    except (ValueError, UnicodeDecodeError) as error:
        raise PreservationError("pirate_face_response_invalid") from error
    if not isinstance(parsed, dict):
        raise PreservationError("pirate_face_response_invalid")
    entry = cast(dict[str, object], parsed)
    infohash, torrent = entry.get("infohash"), entry.get("torrent")
    if entry.get("repoId") != repository:
        raise PreservationError("pirate_face_response_invalid")
    if not isinstance(infohash, str) or not _INFOHASH.fullmatch(infohash):
        # Listed, but no magnet is served (e.g. licence terms to accept first).
        return None
    if torrent != f"/api/torrents/{infohash}.torrent":
        raise PreservationError("pirate_face_response_invalid")
    revision = entry.get("revision")
    hashes: dict[str, str] = {}
    files = entry.get("files")
    rows = cast(list[object], files) if isinstance(files, list) else []
    if len(rows) > MAX_TORRENT_FILES:
        raise PreservationError("pirate_face_response_invalid")
    for item in rows:
        if not isinstance(item, dict):
            continue
        record = cast(dict[str, object], item)
        path, sha256 = record.get("path"), record.get("sha256")
        if (
            isinstance(path, str)
            and isinstance(sha256, str)
            and _SHA256.fullmatch(sha256)
        ):
            if path in hashes and hashes[path] != sha256:
                raise PreservationError("pirate_face_response_invalid")
            hashes[path] = sha256
    return SwarmEntry(
        repository=repository,
        revision=revision
        if isinstance(revision, str) and _REVISION.fullmatch(revision)
        else None,
        on_hub=entry.get("hf") is not False,
        seeders=_count(entry.get("seeders")),
        leechers=_count(entry.get("leechers")),
        infohash=infohash,
        torrent_path=f"/api/torrents/{infohash}.torrent",
        hashes=tuple(sorted(hashes.items())),
    )


@dataclass(frozen=True)
class SwarmTorrent:
    """A torrent file whose v1 infohash matched the entry it came from."""

    infohash: str
    data: bytes
    name: str
    files: tuple[TorrentFile, ...]
    # The exact commit its Pirate Face web-seed names, when it has one.
    revision: str | None


def parse_torrent(data: bytes, infohash: str, repository: str) -> SwarmTorrent:
    """Accept a torrent only when its v1 infohash is the expected one."""
    try:
        decoded = read_repository_torrent(data, max_files=MAX_TORRENT_FILES)
    except PreservationError as exc:
        raise PreservationError("pirate_face_torrent_invalid") from exc
    if decoded.v1 != infohash:
        raise PreservationError("pirate_face_torrent_differs")
    seeds = decoded.top.get(b"url-list")
    urls = (
        [seeds]
        if isinstance(seeds, bytes)
        else cast(list[object], seeds)
        if isinstance(seeds, list)
        else []
    )
    revision = None
    for url in urls:
        if isinstance(url, bytes):
            try:
                revision = revision or _web_seed_revision(url.decode(), repository)
            except UnicodeDecodeError:
                continue
    return SwarmTorrent(
        infohash=infohash,
        data=data,
        name=decoded.name,
        files=decoded.files,
        revision=revision,
    )


def torrent(
    entry: SwarmEntry,
    *,
    source: str | None = None,
    policy: TransferPolicy | None = None,
) -> SwarmTorrent:
    """Fetch an entry's torrent file and check it is the one the entry names."""
    data = _read(source, entry.torrent_path.lstrip("/"), MAX_TORRENT_BYTES, policy)
    return parse_torrent(data, entry.infohash, entry.repository)


def request_rescue(
    repository: str,
    *,
    host: str = "pirateface.co",
    port: int = 443,
    policy: TransferPolicy | None = None,
    tls: bool = True,
) -> None:
    """Ask Pirate Face to add a model; sent only when the person asks."""
    body = json.dumps({"repoId": repository_id(repository)}).encode()
    connection = PinnedConnection(host, port, policy or POLICY, tls=tls)
    try:
        connection.request(
            "POST",
            "/api/rescue",
            body=body,
            headers={"Content-Type": "application/json", "Host": host},
        )
        answer = connection.getresponse()
        answer.read(64 * 1024)
    except (OSError, http.client.HTTPException, PreservationError) as error:
        raise PreservationError("pirate_face_unavailable") from error
    finally:
        connection.close()
    if answer.status == 429:
        raise PreservationError("pirate_face_rate_limited")
    if not 200 <= answer.status < 300:
        raise PreservationError("pirate_face_unavailable")


def match_files(
    swarm: SwarmTorrent, wanted: Sequence[tuple[str, int]]
) -> dict[str, str]:
    """Map each wanted (path, size) to its torrent path when the swarm has it.

    Torrent paths are relative to the repository (Pirate Face names the torrent
    folder after it). A file the torrent lacks, or holds at another size, is
    simply not a swarm source; it still comes from Hugging Face or mirrors.
    """
    sizes = {item.path: item.size_bytes for item in swarm.files}
    return {path: path for path, size in wanted if sizes.get(path) == size}
