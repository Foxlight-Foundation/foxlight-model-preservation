"""Plan and resolve receive-only routes independently of selection authority."""

from __future__ import annotations

import http.client
import re
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from functools import partial
from pathlib import Path

from pydantic import JsonValue

from .. import pirateface_find
from ..cards import ArtifactFile
from ..models import PreservationError
from ..sovereign_torrents import FileSwarmReceiver, SwarmRoute, SwarmSources
from ..swarm import SwarmReceiver
from ..transfer import TransferPolicy

# Bound both candidate fan-out per object and repository metadata reads per save.
_ROUTE_LIMIT = TransferPolicy().max_sources
_INFOHASH = re.compile(r"[a-f0-9]{40}")


def held_routes(
    listings: Iterable[dict[str, str]],
    wanted: set[str],
    repository: str | None,
    revision: str | None,
    *,
    sovereign: bool,
    pirate_face: bool,
) -> dict[str, JsonValue]:
    """Pin distinct permitted offers in directory order for this exact manifest.

    Preserve the first-choice fields understood by older readers. An alternate
    can supply the same selected bytes but cannot add a file or a new revision.
    """
    repositories: list[str] = []
    objects: dict[str, list[str]] = {}
    for item in listings:
        source = item.get("source")
        infohash = item.get("infohash", "")
        if not _INFOHASH.fullmatch(infohash):
            continue
        if source == "pirateface" and pirate_face and repository and revision:
            candidates = repositories
        elif source == "sovereign" and sovereign and item.get("object") in wanted:
            candidates = objects.setdefault(item["object"], [])
        else:
            continue
        if len(candidates) < _ROUTE_LIMIT and infohash not in candidates:
            candidates.append(infohash)

    routes: dict[str, JsonValue] = {}
    if repositories:
        routes["repository"] = repository
        routes["revision"] = revision
        routes["swarm"] = {"infohash": repositories[0]}
        if len(repositories) > 1:
            routes["swarm_alternates"] = list[JsonValue](repositories[1:])
    if objects:
        routes["file_swarms"] = {key: ids[0] for key, ids in objects.items()}
        extra: dict[str, JsonValue] = {
            key: list[JsonValue](ids[1:])
            for key, ids in objects.items()
            if len(ids) > 1
        }
        if extra:
            routes["file_swarm_alternates"] = extra
    return routes


def _candidates(first: JsonValue, others: JsonValue) -> list[str]:
    values = [first, *(others if isinstance(others, list) else [])]
    return list(
        dict.fromkeys(
            item
            for item in values
            if isinstance(item, str) and _INFOHASH.fullmatch(item)
        )
    )[:_ROUTE_LIMIT]


def _repository_source(
    entry: pirateface_find.SwarmEntry,
    revision: str,
    work: Path,
    deadline: float,
    *,
    tracker: Callable[[], bool] | None = None,
) -> SwarmReceiver | None:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise PreservationError("swarm_deadline_exceeded")
    policy = pirateface_find.POLICY
    try:
        torrent = pirateface_find.torrent(
            entry,
            policy=replace(
                policy,
                deadline_seconds=min(policy.deadline_seconds, remaining),
                timeout=min(policy.timeout, remaining),
            ),
        )
    except PreservationError as error:
        # Only a missing or unusable remote offer can yield to another route.
        if not entry.on_hub or str(error) not in {
            "pirate_face_not_listed",
            "pirate_face_unavailable",
            "pirate_face_torrent_invalid",
            "pirate_face_torrent_differs",
            "pirate_face_response_too_large",
        }:
            raise
        return None
    except (http.client.HTTPException, TimeoutError, ConnectionError):
        if not entry.on_hub:
            raise
        return None
    if torrent.infohash != entry.infohash or torrent.revision not in (None, revision):
        return None
    # Metadata can carry arbitrary network destinations. Preserve only a
    # verified first-party web seed for the exact reviewed commit.
    web_seed = None
    if torrent.revision == revision:
        web_seed = f"https://pirateface.co/api/ws/{entry.repository}/{revision}/"
    return SwarmReceiver(
        torrent,
        work,
        pirate_tracker=tracker if tracker and tracker() else None,
        pirate_web_seed=web_seed,
    )


def reviewed_sources(
    plan: dict[str, JsonValue],
    selected: Mapping[tuple[str, str, str], ArtifactFile],
    work: Path,
    *,
    sovereign: Callable[[], bool],
    pirate_face: Callable[[], bool],
    pirate_tracker: Callable[[], bool] | None = None,
    openface: Iterable[SwarmRoute] = (),
) -> SwarmSources | None:
    """Build lazy receivers from the pinned plan, never from a fresh search."""
    routes: list[SwarmRoute] = []
    files = plan.get("file_swarms")
    extra = plan.get("file_swarm_alternates")
    if isinstance(files, dict) and sovereign():
        # Group distinct alternatives by rank. One session serves many objects.
        tables: list[dict[str, tuple[str, int]]] = []
        for file in selected.values():
            sha = (file.object_id or "").removeprefix("sha256:")
            alternatives = extra.get(sha) if isinstance(extra, dict) else None
            for rank, infohash in enumerate(_candidates(files.get(sha), alternatives)):
                if rank == len(tables):
                    tables.append({})
                tables[rank][sha] = infohash, file.size_bytes
        for index, table in enumerate(tables):
            routes.append(
                SwarmRoute(
                    "sovereign",
                    sovereign,
                    receiver=FileSwarmReceiver(table, work / f".files-{index}"),
                )
            )

    routes.extend(openface)
    recorded = plan.get("swarm")
    repository, revision = plan.get("repository"), plan.get("revision")
    if (
        isinstance(recorded, dict)
        and isinstance(repository, str)
        and isinstance(revision, str)
        and pirate_face()
    ):
        candidates = _candidates(recorded.get("infohash"), plan.get("swarm_alternates"))
        for index, infohash in enumerate(candidates):
            entry = pirateface_find.SwarmEntry(
                repository=repository,
                revision=None,
                on_hub=plan.get("origin") != "pirateface",
                seeders=0,
                leechers=0,
                infohash=infohash,
                torrent_path=f"/api/torrents/{infohash}.torrent",
                hashes=(),
            )
            routes.append(
                SwarmRoute(
                    "pirateface",
                    pirate_face,
                    origin=(repository, revision),
                    lookup=partial(
                        _repository_source,
                        entry,
                        revision,
                        work / f".swarm-{index}",
                        tracker=pirate_tracker,
                    ),
                )
            )
    return SwarmSources(routes) if routes else None
