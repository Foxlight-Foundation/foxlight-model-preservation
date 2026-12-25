"""Conservative, exact registry selections for standalone private preservation."""

from __future__ import annotations

import hashlib
import http.client
import os
import re
import time
from collections.abc import Callable, Generator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import cast
from urllib.parse import quote, urljoin, urlsplit

from pydantic import JsonValue

from .. import hub, safefs
from ..assurance import retain_card
from ..cards import ArtifactFile, ModelCardEnvelope, identity_json
from ..models import (
    Intake,
    Manifest,
    ManifestMember,
    PreservationError,
    Recipe,
    RecipeMember,
    SourceFile,
)
from ..operations import OperationControl
from ..pmf_models import PMFManifest
from ..registry_proof import RegistryProof
from ..transfer import PinnedConnection, TransferPolicy, read_response

NOTICE = (
    b"Private owner capture. Registry publication and signed file hashes "
    b"do not establish runtime qualification or redistribution rights. "
    b"Original cards and registry proof are retained.\n"
)
NOTICE_PATH = ".sovereign-capture-notice.txt"
# Where a held copy's original documents are kept, by document ID.
HELD_DOCUMENTS = ".sovereign-held-documents/"


def _registry_groups(
    card: ModelCardEnvelope,
) -> dict[tuple[str, str], tuple[str, dict[str, ArtifactFile]]]:
    bundle = card.artifact.bundle
    if bundle is None:
        raise PreservationError("complete_signed_file_map_required")
    groups: dict[tuple[str, str], tuple[str, dict[str, ArtifactFile]]] = {
        (card.artifact.repository, card.artifact.revision): (
            "base",
            {file.path: file for file in bundle.files},
        )
    }
    image = card.card.get("image")
    if image is not None:
        if not isinstance(image, dict) or not isinstance(image.get("components"), list):
            raise PreservationError("companion_adapter_required")
        for component in cast(list[JsonValue], image["components"]):
            if not isinstance(component, dict):
                raise PreservationError("companion_adapter_required")
            repo, revision, selected = (
                component.get("repository"),
                component.get("revision"),
                component.get("files"),
            )
            if (
                not isinstance(repo, str)
                or not isinstance(revision, str)
                or not isinstance(selected, list)
            ):
                raise PreservationError("companion_adapter_required")
            role = str(component.get("role", "companion"))
            _, mapped = groups.setdefault((repo, revision), (role, {}))
            for item in selected:
                file = ArtifactFile.model_validate_json(identity_json(item))
                previous = mapped.setdefault(file.path, file)
                if previous != file:
                    raise PreservationError("conflicting companion file identities")
            if component.get("entry_file") not in mapped:
                raise PreservationError("complete_signed_companion_map_required")
    for (repository, revision), (_role, mapped) in groups.items():
        if not mapped or any(
            not file.object_id or not file.object_id.startswith("sha256:")
            for file in mapped.values()
        ):
            raise PreservationError("complete_signed_file_map_required")
        if not re.fullmatch(
            r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository
        ) or not re.fullmatch(r"[0-9a-f]{40}", revision):
            raise PreservationError("unsupported artifact origin")
        if NOTICE_PATH in mapped:
            raise PreservationError("capture notice collides with selected files")
    return groups


def registry_file_map(
    card: ModelCardEnvelope,
) -> dict[tuple[str, str, str], ArtifactFile]:
    """Resolve the card's exact signed files and check its named companions.

    Descriptive sections do not themselves imply extra downloads. Every named
    file must already have its exact source, length and SHA-256 in the selected
    bundle or an explicit image component map. Whole external repositories
    without an understood complete mapping remain unsupported.
    """
    groups = _registry_groups(card)
    files = {
        (repository, revision, path): file
        for (repository, revision), (_, selected) in groups.items()
        for path, file in selected.items()
    }
    check_companions(card, files)
    return files


def hub_listing_files(card: ModelCardEnvelope) -> tuple[ArtifactFile, ...]:
    """Select exactly the signed paths for a listing that needs Hub metadata.

    A legacy listing has no bundle. A mixed bundle binds small Git files to
    their original IDs and sizes. Keep every SHA-256 and reject unknown IDs,
    external companions and oversized Git files before contacting the Hub.
    """
    check_companions(card, None)
    bundle = card.artifact.bundle
    if bundle is None:
        return ()
    files = bundle.files
    if not files or card.card.get("image") or any(f.path == NOTICE_PATH for f in files):
        raise PreservationError("complete_signed_file_map_required")
    total = 0
    for item in files:
        oid = item.object_id or ""
        if re.fullmatch(r"sha256:[a-f0-9]{64}", oid):
            continue
        if not re.fullmatch(r"git-sha1:[a-f0-9]{40}", oid):
            raise PreservationError("complete_signed_file_map_required")
        total += item.size_bytes
        if item.size_bytes > hub.MAX_SMALL_FILE or total > hub.MAX_SMALL_TOTAL:
            raise PreservationError("hub_small_files_too_large")
    check_companions(
        card,
        {
            (card.artifact.repository, card.artifact.revision, item.path): item
            for item in files
        },
    )
    return tuple(files)


def listing_selection(card: ModelCardEnvelope, pinned: hub.HubSnapshot) -> list[str]:
    """Use the exact listed bundle, falling back to defaults only without one."""
    if (pinned.repository, pinned.revision) != (
        card.artifact.repository,
        card.artifact.revision,
    ):
        raise PreservationError("hub_file_changed")
    signed = hub_listing_files(card)
    if signed:
        indexed = {f.path: f for f in pinned.files}
        for item in signed:
            source = indexed.get(item.path)
            if source is None or source.size_bytes != item.size_bytes:
                raise PreservationError("hub_file_changed")
            # exact_hashes verifies the bytes for each Git blob before
            # deriving its SHA-256. An LFS pointer is not that Git blob.
            expected = (
                "sha256:" + source.sha256
                if source.sha256
                else "git-sha1:" + str(source.blob_id)
            )
            if item.object_id != expected:
                raise PreservationError("hub_file_changed")
        return sorted(item.path for item in signed)

    gguf = card.card.get("gguf_file")
    files = set(pinned.default_selection(gguf if isinstance(gguf, str) else None))
    named = companion_files(card)
    if any("mmproj" in path.lower() for path in named):
        files = {path for path in files if "mmproj" not in path.lower()}
    available = {item.path for item in pinned.files}
    files |= {path for path in named if path in available}
    check_companions(
        card,
        {
            (pinned.repository, pinned.revision, item.path): ArtifactFile(
                path=item.path, size_bytes=item.size_bytes
            )
            for item in pinned.files
            if item.path in files
        },
    )
    return sorted(files)


def companion_files(card: ModelCardEnvelope) -> list[str]:
    """Base-repository paths a card names as required companions."""
    named: list[str] = []
    vision = card.card.get("vision")
    if isinstance(vision, dict) and isinstance(vision.get("projector_file"), str):
        named.append(cast(str, vision["projector_file"]))
    runtime = card.card.get("runtime")
    if isinstance(runtime, dict):
        if isinstance(runtime.get("served_spec_draft_file"), str):
            named.append(cast(str, runtime["served_spec_draft_file"]))
        if runtime.get("mtp_sidecar_repo") and runtime.get("mtp_heads"):
            named.extend(("mtp.safetensors", "config.json"))
    video = card.card.get("video")
    companions = video.get("companions") if isinstance(video, dict) else None
    if isinstance(companions, list):
        for companion in cast(list[JsonValue], companions):
            if isinstance(companion, dict) and isinstance(companion.get("path"), str):
                named.append(cast(str, companion["path"]))
    return named


def check_companions(  # noqa: C901, PLR0912
    card: ModelCardEnvelope,
    files: dict[tuple[str, str, str], ArtifactFile] | None,
) -> None:
    """Refuse a card whose declared companions are not understood and complete.

    With ``files``, every companion file the card names must be selected with
    its declared size. Without, only the declarations are checked: each must
    be in the card's own repository and revision.
    """
    base = (card.artifact.repository, card.artifact.revision)

    def understood_sources(section: dict[str, JsonValue], known: set[str]) -> None:
        for field, value in section.items():
            if (
                value
                and field.endswith(("_repo", "_repository"))
                and field not in known
            ):
                raise PreservationError("companion_adapter_required")

    def source(section: dict[str, JsonValue], field: str) -> tuple[str, str]:
        repository = section.get(field) or base[0]
        revision = section.get(field.removesuffix("_repo") + "_revision")
        if repository != base[0] or revision not in (None, base[1]):
            raise PreservationError("companion_adapter_required")
        return base

    def required_file(
        origin: tuple[str, str], path: JsonValue, size: JsonValue = None
    ) -> None:
        if not isinstance(path, str):
            raise PreservationError("complete_signed_companion_map_required")
        if files is None:
            return
        selected = files.get((*origin, path))
        if selected is None or (size is not None and size != selected.size_bytes):
            raise PreservationError("complete_signed_companion_map_required")

    vision = card.card.get("vision")
    if isinstance(vision, dict):
        understood_sources(vision, {"weights_repo", "processor_repo"})
        for field in ("weights_repo", "processor_repo"):
            source(vision, field)
        if vision.get("projector_file") is not None:
            required_file(base, vision["projector_file"], vision.get("projector_size"))
        elif vision.get("projector_size") is not None:
            raise PreservationError("complete_signed_companion_map_required")
    runtime = card.card.get("runtime")
    if isinstance(runtime, dict):
        known = {
            "mtp_sidecar_repo",
            "assistant_model_repo",
            "served_spec_draft_repo",
            "vllm_spec_draft_repo",
        }
        understood_sources(runtime, known)
        for field, value in runtime.items():
            if value and field.endswith(("_repo", "_repository")):
                source(runtime, field)
        if (
            runtime.get("served_spec_draft_repo")
            and runtime.get("served_spec_draft_file") is None
        ):
            raise PreservationError("complete_signed_companion_map_required")
        if runtime.get("served_spec_draft_file") is not None:
            required_file(
                source(runtime, "served_spec_draft_repo"),
                runtime["served_spec_draft_file"],
            )
        if runtime.get("mtp_sidecar_repo") and runtime.get("mtp_heads"):
            required_file(base, "mtp.safetensors")
            required_file(base, "config.json")
    video = card.card.get("video")
    if isinstance(video, dict):
        understood_sources(video, set())
        companions = video.get("companions", [])
        if not isinstance(companions, list):
            raise PreservationError("companion_adapter_required")
        for companion in companions:
            if not isinstance(companion, dict):
                raise PreservationError("companion_adapter_required")
            repository = companion.get("repo") or base[0]
            revision = companion.get("revision") or (
                base[1] if repository == base[0] else None
            )
            if not isinstance(repository, str) or not isinstance(revision, str):
                raise PreservationError("companion_adapter_required")
            if files is None and (repository, revision) != base:
                # A Hub-backed save takes one repository at one commit.
                raise PreservationError("companion_adapter_required")
            required_file(
                (repository, revision),
                companion.get("path"),
                companion.get("size_bytes"),
            )
    audio = card.card.get("audio")
    if isinstance(audio, dict):
        understood_sources(audio, set())


def registry_recipe(
    card: ModelCardEnvelope, proof: RegistryProof, *, licence: str | None = None
) -> Recipe:
    """Retain the full card and complete understood, hash-bound companion closure.

    Missing named files and unsupported external repositories refuse before any
    download. A model is never silently reduced to its base weights.

    ``licence`` is the signed registry licence for the card's own artifact. It
    is recorded in the base member's intake, so the saved copy carries it
    without the registry; companions from other repositories never inherit it.
    """
    registry_file_map(card)
    groups = _registry_groups(card)
    bundle = card.artifact.bundle
    if bundle is None:
        raise PreservationError("complete_signed_file_map_required")
    members: list[RecipeMember] = []
    names = ["base", *(f"companion-{index}" for index in range(1, len(groups)))]
    for index, ((repository, revision), (role, mapped)) in enumerate(groups.items()):
        members.append(
            RecipeMember(
                member_id=names[index],
                role=role,
                format=card.artifact.format if index == 0 else "companion",
                origin_repository=repository,
                origin_revision=revision,
                artifact_identity=bundle.bundle_id
                if index == 0
                else card.card_id + ":" + names[index],
                loader_root=bundle.root if index == 0 else None,
                dependencies=tuple(names[1:]) if index == 0 else (),
                retained_card=retain_card(card, registry_proof=proof).model_dump(
                    mode="json"
                )
                if index == 0
                else None,
                intake=Intake(
                    audience="private",
                    license_id=licence
                    if index == 0 and licence
                    else "see-original-card",
                    terms_reference=f"https://huggingface.co/{repository}/tree/{revision}",
                    decision="Explicit private preservation; no redistribution grant.",
                    notice_paths=(NOTICE_PATH,),
                ),
                files=(
                    *tuple(
                        SourceFile(
                            path=file.path,
                            expected_sha256=file.object_id.removeprefix("sha256:"),
                        )
                        for file in mapped.values()
                        if file.object_id
                    ),
                    SourceFile(
                        path=NOTICE_PATH,
                        expected_sha256=hashlib.sha256(NOTICE).hexdigest(),
                    ),
                ),
            )
        )
    tasks = card.card.get("tasks")
    return Recipe(
        schema_version="foxlight.model-preservation.v1",
        name=card.alias[:200],
        root_member="base",
        members=tuple(members),
        workloads=tuple(str(value) for value in tasks)
        if isinstance(tasks, list) and tasks
        else ("model",),
        runtime_requirements=(
            "Runtime compatibility and code authorization are not assessed.",
        ),
    )


class OriginHTTPError(PreservationError):
    """The origin answered a model download with an unusable HTTP status."""

    def __init__(self, status_code: int) -> None:
        self.status_code = status_code
        super().__init__("model source unavailable")


def _partial_prefix(
    partial: Path,
    size: int,
    update: Callable[[bytes], None],
    control: OperationControl | None = None,
) -> int:
    """Feed the bytes an earlier attempt kept to ``update``; return their count.

    A resume therefore still hashes the whole file. Re-reading a large kept
    prefix takes minutes on a slow drive, so it is reported as its own
    "resuming" stage, counted as it goes, and Stop is honoured. A complete
    prefix is returned as is (the caller checks its hash); an overlong one is
    discarded and 0 is returned, so the caller starts a fresh hash.
    """
    count = 0
    entered = False
    try:
        with partial.open("rb") as stream:
            if control is not None:
                control.phase("resuming")
                entered = True
            while chunk := stream.read(1024 * 1024):
                if control is not None:
                    control.checkpoint()
                    control.advance(hashed=len(chunk))
                count += len(chunk)
                update(chunk)
    except FileNotFoundError:
        return 0
    finally:
        if control is not None and entered:
            control.phase("downloading")
    if count > size:
        partial.unlink()
        return 0
    return count


def _place(partial: Path, destination: Path) -> None:
    """Rename a complete, matching download into place and sync its folder."""
    from ..storage import directory

    with (
        directory(partial.parent) as staging,
        directory(destination.parent) as parent,
    ):
        safefs.replace_at(staging, partial.name, parent, destination.name)
        os.fsync(parent)


def _check_origin(repository: str, revision: str) -> None:
    if not re.fullmatch(
        r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository
    ) or not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise PreservationError("an immutable repository/revision is required")


@contextmanager
def hub_stream(
    repository: str,
    revision: str,
    path: str,
    control: OperationControl,
    *,
    deadline: float,
    token: str | None,
    byte_range: str | None,
) -> Generator[http.client.HTTPResponse]:
    """Apply one redirect policy to Hub metadata and model downloads."""
    _check_origin(repository, revision)
    url = f"https://huggingface.co/{repository}/resolve/{revision}/" + quote(
        path, safe="/"
    )
    for _hop in range(6):
        control.checkpoint()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise PreservationError("download deadline exceeded")
        parts = urlsplit(url)
        if (
            parts.scheme != "https"
            or not parts.hostname
            or parts.username
            or parts.password
            or parts.fragment
        ):
            raise PreservationError("unsafe model download redirect")
        connection = PinnedConnection(
            parts.hostname,
            parts.port or 443,
            TransferPolicy(timeout=min(15, remaining)),
            tls=True,
            control=control,
        )
        with ExitStack() as scope:
            scope.callback(connection.close)
            headers = {
                "User-Agent": "Foxlight-Sovereign/0.21",
                "Accept-Encoding": "identity",
            }
            if byte_range:
                headers["Range"] = byte_range
            if token is not None and parts.hostname == "huggingface.co":
                headers["Authorization"] = "Bearer " + token
            connection.request(
                "GET",
                parts.path + ("?" + parts.query if parts.query else ""),
                headers=headers,
            )
            stream = scope.enter_context(read_response(connection, control))
            if stream.status in {301, 302, 303, 307, 308}:
                location = stream.getheader("Location")
                if not location or len(location) > 8192:
                    raise PreservationError("invalid model download redirect")
                url = urljoin(url, location)
                continue
            if stream.getheader("Content-Encoding", "identity") != "identity":
                raise PreservationError("model source unavailable")
            yield stream
            return
    raise PreservationError("model download redirect limit exceeded")


def download_file(
    repository: str,
    revision: str,
    file: ArtifactFile,
    destination: Path,
    control: OperationControl,
    *,
    deadline: float,
    partial: Path,
    token: str | None = None,
    on_offset: Callable[[int], None] | None = None,
) -> None:
    """Stream one pinned, hash-bound Hub file over public HTTPS, then fsync it.

    Hub CDNs use redirects. Every hop is separately DNS-pinned, public-address
    only, HTTPS and credential-free; headers and ambient proxies are not forwarded.
    The original signed length/hash remain authoritative across redirects.

    Bytes go to ``partial`` first, a staging path the caller keeps outside
    every selected file's namespace (so a listed ``x.partial`` can never be
    mistaken for ``x``'s resume buffer). A later call with the same ``partial``
    resumes from that prefix with an HTTP range request; the prefix is hashed
    again, so the finished file is still checked in full. Only a complete,
    matching file is renamed into place.

    ``token`` (a Hugging Face access token) is sent only on a hop whose host is
    exactly ``huggingface.co``; CDN redirect targets never receive it.
    """
    from ..storage import directory

    _check_origin(repository, revision)
    with (
        directory(destination.parent, create=True),
        directory(partial.parent, create=True),
    ):
        pass
    sha = hashlib.sha256()
    offset = _partial_prefix(partial, file.size_bytes, sha.update, control)
    if offset == file.size_bytes and partial.exists():
        # An earlier attempt finished this file but stopped before moving it:
        # keep it when its bytes match, with no network at all.
        if file.object_id == "sha256:" + sha.hexdigest():
            _place(partial, destination)
            return
        partial.unlink(missing_ok=True)
        offset = 0
    if not offset:
        sha = hashlib.sha256()
    with hub_stream(
        repository,
        revision,
        file.path,
        control,
        deadline=deadline,
        token=token,
        byte_range=f"bytes={offset}-" if offset else None,
    ) as stream:
        if stream.status == 200 and offset:
            # The origin ignored the range: start over from the first byte.
            offset, sha = 0, hashlib.sha256()
            partial.unlink(missing_ok=True)
        elif stream.status == 206 and offset:
            expected = f"bytes {offset}-{file.size_bytes - 1}/{file.size_bytes}"
            if stream.getheader("Content-Range") != expected:
                raise PreservationError("model source returned a different range")
        elif stream.status != 200:
            raise OriginHTTPError(stream.status)
        if stream.getheader("Content-Length") not in {
            None,
            str(file.size_bytes - offset),
        }:
            raise PreservationError("model source length changed")
        if on_offset is not None:
            on_offset(offset)
        count = offset
        with directory(partial.parent) as parent:
            descriptor = safefs.open_at(
                parent, partial.name, os.O_WRONLY | os.O_CREAT | os.O_APPEND
            )
        with os.fdopen(descriptor, "ab") as output:
            # A trickling response must reach cancellation and rate checks
            # without waiting to fill a whole application buffer.
            while chunk := stream.read1(min(256 * 1024, file.size_bytes - count + 1)):
                control.checkpoint()
                if time.monotonic() >= deadline:
                    raise PreservationError("download deadline exceeded")
                count += len(chunk)
                if count > file.size_bytes:
                    raise PreservationError("model source exceeds selected length")
                sha.update(chunk)
                output.write(chunk)
                control.advance(received=len(chunk))
            output.flush()
            os.fsync(output.fileno())
        # Stop can coincide with the last read or an early EOF.
        control.checkpoint()
        if count < file.size_bytes:
            # The host closed the connection early (Hugging Face's CDN
            # does after a few minutes): the kept prefix resumes.
            raise PreservationError("model download interrupted")
        if file.object_id != "sha256:" + sha.hexdigest():
            partial.unlink(missing_ok=True)
            raise PreservationError("model bytes differ from signed file identity")
        _place(partial, destination)
        return


def hub_recipe(
    repository: str,
    revision: str,
    exact: dict[str, tuple[int, str]],
    *,
    licence: str | None = None,
    task: str | None = None,
    decision: str | None = None,
) -> tuple[Recipe, dict[tuple[str, str, str], ArtifactFile]]:
    """Build a save recipe for selected Hub files at one pinned commit.

    ``exact`` maps each selected path to its size and SHA-256 (see
    :func:`foxlight_model_preservation.hub.exact_hashes`). The returned file
    map has the same shape as :func:`registry_file_map`, so the download
    loop, resume and mirror fallback are shared with registry saves.
    """
    if not exact:
        raise PreservationError("hub_selection_empty")
    files = {
        (repository, revision, path): ArtifactFile(
            path=path, size_bytes=size, object_id="sha256:" + sha256
        )
        for path, (size, sha256) in sorted(exact.items())
    }
    selection = hashlib.sha256(
        identity_json(
            cast(
                JsonValue,
                {
                    "repository": repository,
                    "revision": revision,
                    "files": sorted(exact),
                },
            )
        )
    ).hexdigest()
    member = RecipeMember(
        member_id="base",
        role="base",
        format="huggingface",
        origin_repository=repository,
        origin_revision=revision,
        artifact_identity="hub:" + selection,
        loader_root=None,
        dependencies=(),
        retained_card=None,
        intake=Intake(
            audience="private",
            license_id=licence or "see-original-card",
            terms_reference=f"https://huggingface.co/{repository}/tree/{revision}",
            decision=decision
            or "Explicit private preservation; no redistribution grant.",
            notice_paths=(NOTICE_PATH,),
        ),
        files=(
            *(
                SourceFile(path=path, expected_sha256=sha256)
                for path, (_, sha256) in sorted(exact.items())
            ),
            SourceFile(
                path=NOTICE_PATH, expected_sha256=hashlib.sha256(NOTICE).hexdigest()
            ),
        ),
    )
    recipe = Recipe(
        schema_version="foxlight.model-preservation.v1",
        name=repository[:200],
        root_member="base",
        members=(member,),
        workloads=(task,) if task else ("model",),
        runtime_requirements=(
            "Runtime compatibility and code authorization are not assessed.",
        ),
    )
    return recipe, files


def held_recipe(
    manifest: PMFManifest | Manifest, decision: str
) -> tuple[Recipe, dict[tuple[str, str, str], ArtifactFile]]:
    """Rebuild a held copy's recipe so it can be saved and repacked locally.

    Every member keeps its exact files (path, size, SHA-256), origin and
    licence; the copy is repacked under this owner's own key. ``decision``
    records where it came from and what the origin check found.
    """
    members: list[RecipeMember] = []
    files: dict[tuple[str, str, str], ArtifactFile] = {}
    notice = SourceFile(
        path=NOTICE_PATH, expected_sha256=hashlib.sha256(NOTICE).hexdigest()
    )
    for member in manifest.members:
        if isinstance(member, ManifestMember):
            repository, revision = member.origin_repository, member.origin_revision
            identity, card = member.artifact_identity, member.retained_card
        else:
            origin = member.origin
            repository = origin.repository if origin is not None else None
            revision = origin.revision if origin is not None else None
            identity, card = member.artifact_identity or member.member_id, None
        if (
            not repository
            or not revision
            or not re.fullmatch(r"[0-9a-f]{40}", revision)
        ):
            raise PreservationError("held_copy_origin_unknown")
        sources = [
            SourceFile(path=file.path, expected_sha256=file.sha256)
            for file in member.files
            if file.path != NOTICE_PATH
        ]
        for file in member.files:
            if file.path != NOTICE_PATH:
                files[(repository, revision, file.path)] = ArtifactFile(
                    path=file.path,
                    size_bytes=file.size,
                    object_id="sha256:" + file.sha256,
                )
        members.append(
            RecipeMember(
                member_id=member.member_id,
                role=member.role,
                format=member.format,
                origin_repository=repository,
                origin_revision=revision,
                artifact_identity=identity,
                loader_root=member.loader_root,
                dependencies=member.dependencies,
                retained_card=card,
                intake=Intake(
                    audience="private",
                    license_id=member.intake.license_id,
                    terms_reference=member.intake.terms_reference,
                    decision=decision[:4096]
                    if member.member_id == manifest.root_member
                    else "Companion of a copy kept from community mirrors.",
                    notice_paths=(NOTICE_PATH,),
                ),
                files=(*sources, notice),
            )
        )
    if isinstance(manifest, PMFManifest) and manifest.documents:
        # Original cards, registry evidence and source documents travel with
        # the copy: each is kept by its hash beside the member it belongs to.
        owners = {member.member_id: member for member in members}
        for document in manifest.documents:
            target = owners.get(document.member_id or "", owners[manifest.root_member])
            # A copy repacked before already carries earlier documents here;
            # each later generation gets its own folder so both are kept.
            taken = {file.path.casefold() for file in target.files}
            path = HELD_DOCUMENTS + document.document_id
            generation = 2
            while path.casefold() in taken:
                path = f"{HELD_DOCUMENTS}{generation}/{document.document_id}"
                generation += 1
            files[(target.origin_repository, target.origin_revision, path)] = (
                ArtifactFile(
                    path=path,
                    size_bytes=document.size,
                    object_id="sha256:" + document.sha256,
                )
            )
            owners[target.member_id] = target.model_copy(
                update={
                    "files": (
                        *target.files,
                        SourceFile(path=path, expected_sha256=document.sha256),
                    )
                }
            )
        members = [owners[member.member_id] for member in members]
    recipe = Recipe(
        schema_version="foxlight.model-preservation.v1",
        name=manifest.name[:200],
        root_member=manifest.root_member,
        members=tuple(members),
        workloads=tuple(manifest.workloads) or ("model",),
        runtime_requirements=tuple(manifest.runtime_requirements)
        or ("Runtime compatibility and code authorization are not assessed.",),
    )
    return recipe, files
