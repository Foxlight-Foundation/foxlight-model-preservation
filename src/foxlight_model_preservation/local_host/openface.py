"""Independent read-only discovery controls, consent, cache and cancellation."""

from __future__ import annotations

import re
import threading
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from pydantic import JsonValue, field_validator

from .. import openface_find as provider
from ..input_resolver import require_search_terms
from ..models import PreservationError, Record
from ..openface import OpenFaceSelection
from ..openface_cache import OpenFaceCache
from ..operations import (
    BudgetExceeded,
    DeadlineExceeded,
    OperationCancelled,
    OperationControl,
)
from ..signing import encode_record, strict_json
from ..storage import atomic_bytes, directory, read_metadata
from . import source_choice


class _Settings(Record):
    enabled: bool = False
    source: str = provider.DEFAULT_SOURCE

    @field_validator("source")
    @classmethod
    def endpoint(cls, value: str) -> str:
        value = provider.source_url(value)
        if not value.startswith("https://"):
            raise ValueError("OpenFace discovery requires an explicit HTTPS source")
        return value


class OpenFaceDiscovery:
    """Own finite metadata requests without coupling them to preservation jobs."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self.cache = OpenFaceCache(home / "openface-cache")
        self._lock = threading.RLock()
        self._active: dict[str, tuple[str, OperationControl]] = {}
        self._closing = False

    def _settings(self) -> _Settings:
        try:
            with directory(self.home) as root:
                return _Settings.model_validate(
                    strict_json(read_metadata(root, "openface-source.json"))
                )
        except FileNotFoundError:
            with directory(self.home) as root:
                return _Settings(
                    enabled=source_choice.included(root, "openface-source.json")
                )
        except ValueError as exc:
            raise PreservationError("openface_source_invalid") from exc

    def read(self) -> dict[str, JsonValue]:
        """Describe support and the saved search choice, without networking."""
        with self._lock:
            invalid = False
            try:
                settings = self._settings()
            except (PreservationError, OSError):
                settings, invalid = _Settings(), True
            return {
                "openface_discovery": True,
                "openface_links": True,
                "openface_search": settings.enabled,
                "openface_source": settings.source,
                "openface_source_error": invalid,
            }

    @contextmanager
    def _request(
        self, request_id: str, kind: str, offline: bool, expected_source: JsonValue
    ) -> Generator[tuple[_Settings, OperationControl]]:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", request_id):
            raise PreservationError("invalid_control")
        with self._lock:
            if self._closing:
                raise PreservationError("sovereign_owner_closing")
            settings = self._settings()
            if expected_source is not None and expected_source != settings.source:
                raise PreservationError("openface_source_changed")
            if not offline and not settings.enabled:
                raise PreservationError("openface_search_not_enabled")
            for old_kind, control in self._active.values():
                if old_kind == kind:
                    control.cancel()
            if request_id in self._active or len(self._active) >= 2:
                raise PreservationError("openface_busy_try_again")
            control = OperationControl()
            self._active[request_id] = kind, control
        try:
            yield settings, control
            control.checkpoint()
        except OperationCancelled as exc:
            raise PreservationError("openface_cancelled") from exc
        except DeadlineExceeded as exc:
            raise PreservationError("openface_deadline_exceeded") from exc
        except BudgetExceeded as exc:
            raise PreservationError("openface_metadata_budget_exceeded") from exc
        finally:
            with self._lock:
                self._active.pop(request_id, None)

    def control(
        self, action: str, body: dict[str, JsonValue]
    ) -> dict[str, JsonValue] | None:
        """Handle only explicit metadata actions; return None for other controls."""
        if not action.startswith("openface-"):
            return None
        with self._lock:
            if self._closing:
                raise PreservationError("sovereign_owner_closing")
        if action == "openface-source":
            if not body or set(body) - {"enabled", "source"}:
                raise PreservationError("invalid_control")
            with self._lock:
                try:
                    current = self._settings()
                except PreservationError:
                    if "source" not in body:
                        raise
                    current = _Settings()
                try:
                    settings = _Settings.model_validate(
                        {**current.model_dump(), **body}
                    )
                except ValueError as exc:
                    raise PreservationError("openface_source_invalid") from exc
                for _kind, control in self._active.values():
                    control.cancel()
                with directory(self.home) as root:
                    atomic_bytes(root, "openface-source.json", encode_record(settings))
                return self.read()
        if action == "openface-cache-clear" and not body:
            with self._lock:
                for _kind, control in self._active.values():
                    control.cancel()
                if self._active:
                    raise PreservationError("openface_busy_try_again")
                self.cache.clear()
            return {"cleared": True}
        if action == "openface-cancel" and set(body) == {"request_id"}:
            request_id = body["request_id"]
            if not isinstance(request_id, str):
                raise PreservationError("invalid_control")
            with self._lock:
                active = self._active.get(request_id)
                if active:
                    active[1].cancel()
            return {"cancel_requested": active is not None}
        if action == "openface-link":
            repository, subset, revision = (
                body.get("repository"),
                body.get("subset", ""),
                body.get("revision"),
            )
            request_id, offline, source = (
                body.get("request_id"),
                body.get("offline", False),
                body.get("expected_source"),
            )
            if (
                set(body)
                - {
                    "repository",
                    "subset",
                    "revision",
                    "request_id",
                    "offline",
                    "expected_source",
                }
                or not isinstance(repository, str)
                or not isinstance(subset, str)
                or (revision is not None and not isinstance(revision, str))
                or not isinstance(request_id, str)
                or type(offline) is not bool
                or not isinstance(source, str)
            ):
                raise PreservationError("invalid_control")
            link = provider.OpenFaceLink(repository, subset, revision)
            with self._request(request_id, action, offline, source) as (
                settings,
                control,
            ):
                return provider.lookup(
                    link,
                    source=settings.source,
                    offline=offline,
                    cache=self.cache,
                    control=control,
                ).view()
        allowed = (
            {"request_id", "offline", "query", "offset"}
            if action == "openface-search"
            else {"request_id", "offline", "selection_id", "files_offset"}
        )
        allowed.add("expected_source")
        if action not in {"openface-search", "openface-review"} or set(body) - allowed:
            raise PreservationError("invalid_control")
        request_id, offline = body.get("request_id"), body.get("offline", False)
        offset = body.get(
            "offset" if action == "openface-search" else "files_offset", 0
        )
        if (
            not isinstance(request_id, str)
            or type(offline) is not bool
            or type(offset) is not int
            or not 0 <= offset <= 10_000
        ):
            raise PreservationError("invalid_control")
        with self._request(
            request_id, action, offline, body.get("expected_source")
        ) as (settings, control):
            if action == "openface-search":
                query = body.get("query")
                if not isinstance(query, str) or len(query) > 200:
                    raise PreservationError("invalid_control")
                if not offline:
                    require_search_terms(query)
                result = provider.search(
                    query,
                    source=settings.source,
                    offset=offset,
                    offline=offline,
                    cache=self.cache,
                    control=control,
                )
                rows = result.get("results")
                if isinstance(rows, list):
                    for row in rows:
                        if isinstance(row, dict):
                            row.pop("source_url", None)
                            # Older owners require an exact archive request.
                            row["supports_indexed_save"] = True
                            selected = row.pop("selection", None)
                            if isinstance(selected, dict):
                                row.update(
                                    {
                                        k: selected[k]
                                        for k in (
                                            "revision",
                                            "subset",
                                            "part_index",
                                            "part_total",
                                        )
                                    }
                                )
                return result
            selection_id = body.get("selection_id")
            if not isinstance(selection_id, str) or not re.fullmatch(
                r"[a-f0-9]{64}", selection_id
            ):
                raise PreservationError("invalid_control")
            selection = provider.cached_selection(
                self.cache, selection_id, source=settings.source
            )
            control.checkpoint()
            return provider.lookup(
                selection,
                source=settings.source,
                offline=offline,
                cache=self.cache,
                control=control,
            ).view(files_offset=offset)

    def selection(self, key: str, source: str) -> OpenFaceSelection:
        """Resolve a displayed selection only in the still-enabled catalog."""
        with self._lock:
            settings = self._settings()
            if self._closing or not settings.enabled or settings.source != source:
                raise PreservationError("openface_source_changed")
            return provider.cached_selection(self.cache, key, source=source)

    def for_download(
        self, key: str, source: str, deadline: float
    ) -> provider.OpenFaceCandidate:
        """Fetch the exact selection only when local documents are missing."""
        selected = self.selection(key, source)
        with self._request(
            uuid.uuid4().hex, "openface-download-" + key[:16], False, source
        ) as (_, control):
            control.limit_deadline(deadline)
            try:
                return provider.lookup(
                    selected,
                    source=source,
                    offline=True,
                    cache=self.cache,
                    control=control.fork(),
                )
            except PreservationError as exc:
                if str(exc) != "openface_not_cached":
                    raise
            return provider.lookup(
                selected, source=source, cache=self.cache, control=control.fork()
            )

    @contextmanager
    def cached(self, selection_id: str) -> Generator[provider.OpenFaceCandidate]:
        """Pin the selected catalog through an offline sharing decision."""
        with self._lock:
            if self._closing:
                raise PreservationError("sovereign_owner_closing")
            source = self._settings().source
            selection = provider.cached_selection(
                self.cache, selection_id, source=source
            )
            yield provider.lookup(
                selection, source=source, offline=True, cache=self.cache
            )

    def close(self) -> None:
        """Refuse new calls and cooperatively cancel every outstanding request."""
        with self._lock:
            self._closing = True
            for _kind, control in self._active.values():
                control.cancel()
