"""Link a reviewed selection to receive-only peers without trusting discovery."""

from __future__ import annotations

import contextlib
import time
from collections.abc import Callable, Iterator
from functools import partial
from pathlib import Path

from pydantic import JsonValue

from ..models import PreservationError
from ..openface_find import DEFAULT_SOURCE
from ..openface_sharing import checked_archive, transport
from ..signing import digest
from ..sovereign_torrents import SwarmRoute
from ..swarm import SwarmReceiver
from .openface import OpenFaceDiscovery


def official_search(discovery: OpenFaceDiscovery) -> bool:
    """Only the built-in catalog can use its public peer directory."""
    state = discovery.read()
    return (
        state["openface_search"] is True and state["openface_source"] == DEFAULT_SOURCE
    )


def offers(
    discovery: OpenFaceDiscovery,
    repository: str,
    revision: str,
    keys: JsonValue,
    source: JsonValue,
) -> dict[str, JsonValue]:
    """Pin displayed matches without delaying an ordinary Hub save for networking."""
    if not isinstance(keys, list) or len(keys) > 4 or not isinstance(source, str):
        return {}
    matched: list[JsonValue] = []
    for key in keys:
        if not isinstance(key, str) or key in matched:
            continue
        with contextlib.suppress(OSError, ValueError):
            selection = discovery.selection(key, source)
            if (selection.repository, selection.revision) == (repository, revision):
                matched.append(selection.key)
    return {"openface_ids": matched, "openface_source": source} if matched else {}


def routes(
    discovery: OpenFaceDiscovery,
    plan: dict[str, JsonValue],
    work: Path,
    enabled: Callable[[], bool],
    *,
    tracker: Callable[[], bool] | None = None,
) -> Iterator[SwarmRoute]:
    """Use only the reviewed catalog while both search and downloads are allowed."""
    keys, source = plan.get("openface_ids"), plan.get("openface_source")
    repository, revision = plan.get("repository"), plan.get("revision")
    if (
        not isinstance(keys, list)
        or not isinstance(source, str)
        or not isinstance(repository, str)
        or not isinstance(revision, str)
    ):
        return

    def allowed() -> bool:
        state = discovery.read()
        return (
            enabled()
            and state["openface_search"] is True
            and state["openface_source"] == source
        )

    def tracker_allowed() -> bool:
        return (
            source == DEFAULT_SOURCE and tracker is not None and tracker() and allowed()
        )

    def resolve(key: str, deadline: float) -> SwarmReceiver | None:
        if not allowed():
            return None
        try:
            candidate = discovery.for_download(
                key, str(source), min(deadline, time.monotonic() + 12)
            )
            selected = candidate.selection
            if (selected.repository, selected.revision) != (
                repository,
                revision,
            ) or selected.key != key:
                return None
            if plan.get("origin") == "openface" and (
                digest(candidate.entry) != plan.get("entry_sha256")
                or digest(candidate.metainfo) != plan.get("metainfo_sha256")
            ):
                return None
            archive, exact = checked_archive(
                candidate.entry, candidate.metainfo, selected
            )
            safe = transport(archive, selected.repository)
        except (PreservationError, OSError):
            # An optional catalog miss or a changed document is never a new selection.
            return None
        return SwarmReceiver(
            safe,
            work / (".openface-" + selected.key),
            fingerprints=exact,
            openface_tracker=tracker_allowed if tracker_allowed() else None,
        )

    if allowed():
        for key in keys[:4]:
            if isinstance(key, str):
                yield SwarmRoute(
                    "openface",
                    allowed,
                    origin=(repository, revision),
                    lookup=partial(resolve, key),
                )
