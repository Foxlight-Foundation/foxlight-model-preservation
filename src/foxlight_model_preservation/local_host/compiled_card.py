"""Retain owner model facts inside a private capture without granting execution."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import cast

from foxlight_card_compiler.canonical import canonical_card_bytes
from foxlight_card_compiler.domain import ArtifactBundleFile
from foxlight_card_compiler.snapshot import (
    Snapshot,
    compile_selection,
    observe_selection,
)
from pydantic import JsonValue

from ..assurance import retain_card
from ..cards import ArtifactFile, identity_json, load_card
from ..hub import HubSnapshot
from ..models import MAX_METADATA_BYTES, Recipe
from ..operations import OperationControl, OperationError
from ..storage import directory, open_file
from .selection import NOTICE_PATH


def compiler_inventory(snapshot: HubSnapshot | None) -> JsonValue:
    """Keep original object IDs and sibling names for deterministic variant aliases."""
    if snapshot is None:
        return None
    return {
        "library": snapshot.library,
        "base_model": snapshot.base_model,
        "tags": list(snapshot.tags),
        "files": [
            [
                item.path,
                item.size_bytes,
                "sha256:" + item.sha256
                if item.sha256
                else "git-sha1:" + item.blob_id
                if item.blob_id
                else None,
            ]
            for item in snapshot.files
        ],
    }


def _snapshot(
    recipe: Recipe, plan: dict[str, JsonValue], files: dict[str, ArtifactFile]
) -> Snapshot:
    member = recipe.members[0]
    inventory = plan.get("compiler_inventory")
    task = recipe.workloads[0] if recipe.workloads else ""
    library = inventory.get("library") if isinstance(inventory, dict) else None
    base_model = inventory.get("base_model") if isinstance(inventory, dict) else None
    raw_tags = inventory.get("tags") if isinstance(inventory, dict) else None
    tags = (
        tuple(t for t in raw_tags if isinstance(t, str))
        if isinstance(raw_tags, list)
        else ()
    )
    raw = inventory.get("files") if isinstance(inventory, dict) else None
    if isinstance(raw, list):
        entries = tuple(
            ArtifactBundleFile(
                path=str(row[0]),
                size_bytes=cast(int, row[1]),
                object_id=cast(str | None, row[2]),
            )
            for row in raw
            if isinstance(row, list) and len(row) == 3
        )
    else:
        entries = tuple(
            ArtifactBundleFile(
                path=file.path, size_bytes=file.size_bytes, object_id=file.object_id
            )
            for file in files.values()
        )
    # The reviewed SHA-256s still bind every byte. Git IDs on ordinary Hub
    # files were checked at review and are retained for Scout card identity.
    for item in entries:
        selected = files.get(item.path)
        if selected and (
            selected.size_bytes != item.size_bytes
            or (
                item.object_id
                and item.object_id.startswith("sha256:")
                and selected.object_id != item.object_id
            )
        ):
            raise ValueError("file identity changed")
    return Snapshot(
        member.origin_repository,
        member.origin_revision,
        entries,
        pipeline=task if task and task != "model" else None,
        library=library if isinstance(library, str) else None,
        tags=tags,
        base_model=base_model if isinstance(base_model, str) else None,
    )


def with_owner_card(
    recipe: Recipe,
    sources: dict[str, Path],
    selected_files: dict[tuple[str, str, str], ArtifactFile],
    plan: dict[str, JsonValue],
    control: OperationControl,
) -> Recipe:
    """Attach one unambiguous card to a reviewed download before signing.

    Retained evidence and multi-member recipes are immutable. Unknown formats
    remain preservable, as do incomplete selections and older resumed jobs.
    """
    if (
        "compiler_inventory" not in plan
        or len(recipe.members) != 1
        or plan.get("origin")
        not in (
            "hub",
            "openface",
            "pirateface",
        )
    ):
        return recipe
    member = recipe.members[0]
    if member.retained_card is not None or member.format != "huggingface":
        return recipe
    files = {
        f.path: selected_files[
            (member.origin_repository, member.origin_revision, f.path)
        ]
        for f in member.files
        if f.path != NOTICE_PATH
    }
    try:
        snapshot = _snapshot(recipe, plan, files)
        selected = frozenset(files)
        with directory(sources[member.member_id]) as root:

            async def read(path: str, offset: int, length: int) -> bytes:
                control.checkpoint()
                with open_file(root, path) as stream:
                    stream.seek(offset)
                    return stream.read(length)

            observation = asyncio.run(observe_selection(snapshot, selected, read))
        control.checkpoint()
        compiled = compile_selection(observation, selected)
        card = load_card(canonical_card_bytes(compiled))
        bundle = card.artifact.bundle
        if (
            bundle is None
            or card.artifact.repository != member.origin_repository
            or card.artifact.revision != member.origin_revision
        ):
            return recipe
        updated = member.model_copy(
            update={
                "artifact_identity": bundle.bundle_id,
                "loader_root": bundle.root,
                "format": card.artifact.format,
                "retained_card": retain_card(card).model_dump(mode="json"),
            }
        )
        result = recipe.model_copy(update={"members": (updated,)})
        if len(identity_json(result.model_dump(mode="json"))) > MAX_METADATA_BYTES // 2:
            return recipe
        return result
    except OperationError:
        raise
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        return recipe
