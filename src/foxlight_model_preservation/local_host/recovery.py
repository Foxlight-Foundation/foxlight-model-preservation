"""Reclaim a stopped Find save's scratch on the same Library drive."""

from __future__ import annotations

import os
import stat
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from pydantic import JsonValue

from .. import safefs
from ..cards import ArtifactFile
from ..models import PreservationError, Recipe
from ..operations import OperationControl, OperationError, StorageFailed
from ..storage import directory, file_identity, object_path, parent_directory
from .selection import NOTICE_PATH


def review_request(plan: dict[str, JsonValue]) -> dict[str, JsonValue] | None:
    """Rebuild the ordinary Find review inputs, never a previous grant."""
    origin = plan.get("origin")
    listing = plan.get("listing")
    if not isinstance(listing, dict):
        listing = plan
    if "catalog_id" in listing and "card_id" in listing:
        return {
            "kind": "receive",
            "catalog_id": listing["catalog_id"],
            "card_id": listing["card_id"],
        }
    request: dict[str, JsonValue] = {"kind": "receive", "origin": origin}
    files = plan.get("files")
    if origin == "hub" and isinstance(files, dict):
        request.update(
            repository=plan["repository"], revision=plan["revision"], files=list(files)
        )
        if "openface_ids" in plan:
            request.update(
                openface_ids=plan["openface_ids"],
                openface_source=plan["openface_source"],
            )
    elif origin == "mirror":
        request["manifest"] = plan["manifest"]
    elif origin == "openface" and "selection_id" in plan:
        request.update(
            selection_id=plan["selection_id"], expected_source=plan["expected_source"]
        )
    elif origin == "pirateface" and isinstance(files, list):
        request.update(
            repository=plan["repository"],
            files=[row[2] for row in cast(list[list[JsonValue]], files)],
        )
    else:
        return None
    return request


def same_selection(first: dict[str, JsonValue], second: dict[str, JsonValue]) -> bool:
    """Allow changes to availability, terms and permissions, never file identity."""
    return all(
        first.get(key) == second.get(key)
        for key in (
            "origin",
            "catalog_id",
            "card_id",
            "repository",
            "revision",
            "files",
            "manifest",
            "entry_sha256",
            "metainfo_sha256",
        )
    )


@dataclass(frozen=True)
class Recovery:
    """Scratch locations for stopped, unpublished jobs with the same recipe.

    A path is only a hint. Check the selected hash and length again before
    taking a file. Never read another job's permissions or transport choices.
    """

    library: Path
    stopped: tuple[str, ...]

    def candidates(self, relative: str, key: str) -> Iterator[str]:
        """Find completed downloads, including ones moved into a signing job."""
        for job in self.stopped:
            work = f"work/{job}/"
            yield work + relative
            yield work + ".staging/alternate/" + key
            yield work + ".staging/mirror/" + object_path(key)
            yield work + "original/" + object_path(key)

    def retained_bytes(
        self,
        recipe: Recipe,
        files: dict[tuple[str, str, str], ArtifactFile],
        *,
        origin: bool,
    ) -> int:
        """Estimate space recoverable by rename, never by copying or trusting bytes.

        Only used on a tight drive. Count each physical buffer at most once,
        even if several files have identical content. Writes and verification
        still run normally if a buffer disappears or proves corrupt.
        """
        seen: set[str] = set()
        total = 0
        with directory(self.library) as root:
            device = os.fstat(root).st_dev
            for member in recipe.members:
                for selected in member.files:
                    key = selected.expected_sha256
                    if not key or selected.path == NOTICE_PATH:
                        continue
                    file = files[
                        member.origin_repository, member.origin_revision, selected.path
                    ]
                    relative = f"{member.member_id}/{file.path}"
                    prefix = f"partials/{key}.partial"
                    for candidate in (
                        *self.candidates(relative, key),
                        *([prefix] if origin else []),
                    ):
                        if candidate in seen:
                            continue
                        try:
                            with parent_directory(root, candidate) as (parent, name):
                                info = safefs.stat_at(parent, name)
                        except (OSError, PreservationError):
                            continue
                        if (
                            stat.S_ISREG(info.st_mode)
                            and info.st_dev == device
                            and (
                                info.st_size == file.size_bytes
                                or (
                                    candidate == prefix
                                    and info.st_size < file.size_bytes
                                )
                            )
                        ):
                            total += info.st_size
                            seen.add(candidate)
                            break
        return total

    def take(
        self,
        relative: str,
        key: str,
        size: int,
        destination: Path,
        control: OperationControl,
    ) -> bool:
        """Move one verified file into the current save without a second copy."""
        if not self.stopped:
            return False
        with directory(self.library) as root:
            for candidate in self.candidates(relative, key):
                control.checkpoint()
                try:
                    with parent_directory(root, candidate) as (parent, name):
                        info = safefs.stat_at(parent, name)
                        if not stat.S_ISREG(info.st_mode) or info.st_size != size:
                            continue
                        control.phase("resuming")
                        try:
                            actual = file_identity(parent, name, size, control=control)
                        finally:
                            control.phase("downloading")
                        if actual.sha256 != key:
                            continue
                        with parent_directory(
                            root,
                            destination.relative_to(self.library).as_posix(),
                            create=True,
                        ) as (target, leaf):
                            control.checkpoint()
                            safefs.rename_at(parent, name, target, leaf)
                            os.fsync(target)
                            os.fsync(parent)
                except OperationError:
                    raise
                except (FileNotFoundError, NotADirectoryError, PreservationError):
                    # Activity cleanup or a concurrent retry can take it first.
                    continue
                except OSError as error:
                    raise StorageFailed("receiver storage failed") from error
                control.advance(reused=size)
                return True
        return False

    def resume_mirror(self, key: str, size: int, pending: Path) -> None:
        """Return a mirror prefix to the mirror receiver for full verification."""
        if not self.stopped:
            return
        relative = pending.relative_to(self.library).as_posix()
        with directory(self.library) as root:
            for job in self.stopped:
                prior = f"work/{job}/.staging/mirror/.partial/{key}"
                try:
                    with parent_directory(root, prior) as (parent, name):
                        info = safefs.stat_at(parent, name)
                        if (
                            not stat.S_ISREG(info.st_mode)
                            or not 0 < info.st_size <= size
                        ):
                            continue
                        with parent_directory(root, relative, create=True) as (
                            target,
                            leaf,
                        ):
                            try:
                                safefs.stat_at(target, leaf)
                            except FileNotFoundError:
                                safefs.rename_at(parent, name, target, leaf)
                            return
                except (FileNotFoundError, NotADirectoryError, PreservationError):
                    continue
