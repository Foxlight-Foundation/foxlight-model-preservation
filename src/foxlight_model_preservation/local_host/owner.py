"""Durable private model custody for the independent Sovereign application.

Only explicit submissions start finite work. A restarted owner records interrupted
jobs and never silently replays networking. Closing the view leaves jobs running;
closing the application requests a cooperative stop and retains its journal.
"""

from __future__ import annotations

import base64
import contextlib
import errno
import http.client
import os
import re
import stat
import threading
import time
import uuid
from collections.abc import Generator, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import BinaryIO, Literal, cast
from urllib.parse import urlsplit

from pydantic import Field, JsonValue, ValidationError

from .. import hub, pirateface_find, safefs, sovereign_listing
from ..archives import (
    ArchiveManifest,
    published_archive_manifest,
    verify_archive,
    verify_archive_manifest,
)
from ..cards import ArtifactFile, ModelCardEnvelope, identity_json
from ..collections import BudgetStrategy, plan_collection_budget, verify_collection
from ..hf_mirror import publish_hf_mirror, review_hf_mirror, validate_write_token
from ..input_resolver import (
    DedupFile,
    preview_deduplication,
    require_search_terms,
    resolve_input,
)
from ..ipfs_car import export_car_v1
from ..kits import export_kit, import_kit, inspect_kit, read_kit_envelope
from ..ledger import TransferBudget
from ..licences import (
    LICENCE_DEFINITION_VERSION,
    TermsAcceptance,
    member_terms,
    terms_review,
)
from ..mirror_directory import fetch_with_mirrors, load_seeds, permitted
from ..mirror_holdings import fetch_held_manifest, holding, read_held_manifest
from ..mirror_models import MirrorObservation
from ..mirror_state import reenroll
from ..models import (
    MAX_TOTAL_BYTES,
    FileIdentity,
    Manifest,
    ManifestMember,
    PreservationError,
    Recipe,
    Record,
    TrustProfile,
)
from ..openface_sharing import checked_archive
from ..operations import (
    OperationCancelled,
    OperationControl,
    OperationError,
    Progress,
    StorageFailed,
    failure_code,
)
from ..pmf import restore_pmf
from ..pmf_models import PMFManifest
from ..pmf_preservation import import_preservation, pack_download
from ..portable_drive import (
    PortableCopyInput,
    export_portable_drive,
    verify_portable_drive,
)
from ..runtime_handoff import (
    SUPPORTED_RUNTIMES,
    detect_local_runtimes,
    export_for_runtime,
)
from ..signing import (
    create_key,
    digest,
    encode_record,
    load_key,
    load_trust,
    strict_json,
)
from ..sovereign_torrents import SwarmSources
from ..storage import (
    atomic_bytes,
    directory,
    manifest_path,
    object_path,
    pack,
    read_metadata,
    writer_lock,
)
from ..transfer import SourcesExhausted, TransferPolicy, fetch_object
from . import adaptive, openface_receive, skulk_link, skulk_start, source_choice
from .adopt import (
    confirm_local_hf_origin,
    discover_local_models,
    inspect_local_folder,
    local_recipe,
    scan_folder,
)
from .backups import Backups
from .catalog import RegistryCatalog, with_licence
from .community import CommunityMirror
from .compiled_card import compiler_inventory, with_owner_card
from .impact import build_impact_summary, scarcity_info
from .library import Library, move_tree
from .openface import OpenFaceDiscovery
from .openface_sharing import control as openface_sharing_control
from .presentation import (
    PURPOSE_WORDS,
    adapter_base,
    adapter_only,
    captured_card_metadata,
    card_license,
    card_summary,
    copy_metadata,
    manifest_summary,
    metadata_page,
    search_words,
    signature_requirements,
    upstream_coding,
)
from .recovery import Recovery, review_request, same_selection
from .selection import (
    NOTICE,
    NOTICE_PATH,
    OriginHTTPError,
    download_file,
    held_recipe,
    hub_listing_files,
    hub_recipe,
    listing_selection,
    registry_file_map,
    registry_recipe,
)
from .sharing import Sharing
from .sources import HandoffReference, SourceLibrary
from .swarm_routes import held_routes, reviewed_sources
from .updates import check_for_updates, installed_software
from .weight_layout import CONSOLIDATED, preferred_files


def recipe_task(plan: dict[str, JsonValue]) -> str | None:
    """The Hub task a plan was reviewed with, if any."""
    details = plan.get("details")
    task = details.get("task") if isinstance(details, dict) else None
    return task if isinstance(task, str) else None


JobKind = Literal[
    "catalog_refresh",
    "receive",
    "kit_export",
    "restore",
    "kit_import",
    "source_refresh",
    "source_metadata",
    "source_receive",
    "backup",
    "publish",
    "share",
    "portable_export",
    "car_export",
    "hf_mirror",
]


class Copy(Record):
    """One completed exact PMF generation and independently selected capture keys."""

    copy_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    manifest_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    name: str
    size_bytes: int
    member_count: int
    trust: TrustProfile


class Job(Record):
    """Private immutable request binding with a durable, bounded outcome receipt."""

    job_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    operation_id: str
    plan_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    kind: JobKind
    state: Literal[
        "queued", "running", "succeeded", "failed", "cancelled", "interrupted"
    ]
    created_at: float
    name: str
    error_code: str | None = None
    copy_id: str | None = None
    output: str | None = None
    receipt: dict[str, JsonValue] | None = None
    request_sha256: str | None = None

    @property
    def activity_id(self) -> str:
        """A resumed save has a fresh request receipt but one Activity row."""
        if self.kind == "receive" and self.receipt:
            parent = self.receipt.get("download_id")
            if isinstance(parent, str):
                return parent
        return self.job_id


class Journal(Record):
    """Versioned local ownership; unrelated Skulk and mirror state is untouched."""

    schema_version: Literal["sovereign.local-owner.v2"] = "sovereign.local-owner.v2"
    copies: tuple[Copy, ...] = Field(default=(), max_length=256)
    jobs: tuple[Job, ...] = Field(default=(), max_length=256)


# Consecutive origin attempts that add no bytes before mirrors are tried.
ORIGIN_STALLS = 4
# Progress is measured against the selected size. Direct downloads verify the
# staged objects during signing. Store then publishes the completed directory.
FINISHING_WORK = {"verify": 1, "sign": 1, "store": 1}


def working_space(size: int) -> int:
    """Free space a save needs: the model once, plus headroom.

    Downloads are moved, not copied, into the saved copy on the same drive, so
    no second copy is made; a little headroom covers metadata and documents.
    """
    return size + size // 20 + 64 * 1024**2


# The stages a save shows in Activity, in order.
SAVE_STAGES = {
    "receive": ("download", "sign", "store"),
    # A catalog source's download ends by checking every object it fetched.
    "source_receive": ("download", "verify", "store"),
}
# A copy already in PMF is kept exactly as fetched: nothing to store again.
PMF_SOURCE_STAGES = ("download", "verify")


def _job_binding(operation_id: str, plan_id: str) -> bytes:
    return identity_json({"operation_id": operation_id, "plan_id": plan_id})


def _size(path: Path) -> int:
    try:
        return os.stat(path).st_size
    except OSError:
        return 0


class _BufferSizes:
    """Sizes of download buffers, read off the path that answers the window.

    On some drives (exFAT on macOS) asking a file's size waits for a write in
    progress, often a second or two each time, so progress views never ask
    themselves: they take the size last read, and one background read per file
    fetches the next. A file seen for the first time is waited on briefly.
    """

    FIRST_READ_SECONDS = 0.25
    MAX_FILES = 256

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._known: dict[Path, int] = {}
        self._reading: dict[Path, threading.Event] = {}

    def size(self, path: Path) -> int:
        with self._lock:
            known = self._known.get(path)
            done = self._reading.get(path)
            if done is None:
                done = self._reading[path] = threading.Event()
                threading.Thread(
                    target=self._read, args=(path, done), daemon=True
                ).start()
        if known is None:
            done.wait(self.FIRST_READ_SECONDS)
            with self._lock:
                known = self._known.get(path)
        return known or 0

    def _read(self, path: Path, done: threading.Event) -> None:
        size = _size(path)
        with self._lock:
            if len(self._known) >= self.MAX_FILES and path not in self._known:
                self._known.clear()
            self._known[path] = size
            del self._reading[path]
        done.set()


def _pause(control: OperationControl, deadline: float, seconds: float) -> None:
    """Wait before a retry, still honouring cancellation and the deadline."""
    end = min(time.monotonic() + seconds, deadline)
    while time.monotonic() < end:
        control.checkpoint()
        time.sleep(min(0.5, max(0.0, end - time.monotonic())))


def _check_write_failure(error: OSError) -> None:
    """Keep local write failures out of the network retry loop."""
    if error.errno in (
        errno.ENOSPC,
        errno.EIO,
        errno.EROFS,
        errno.EFBIG,
        getattr(errno, "EDQUOT", errno.ENOSPC),
    ):
        raise StorageFailed("receiver storage failed") from error


class LocalOwner:
    """Own local storage and bounded background work with one process writer."""

    _seeds_learned_at = float("-inf")
    # Reaching community mirrors for their holdings: public HTTPS only.
    _held_policy = TransferPolicy(timeout=15, deadline_seconds=60)

    def __init__(
        self,
        home: Path,
        *,
        catalog: RegistryCatalog | None = None,
        skulk_transport: skulk_link.Transport | None = None,
    ) -> None:
        self.home = home.absolute()
        self._skulk = skulk_link.SkulkLink(skulk_transport)
        self._stack = ExitStack()
        try:
            self._root = self._stack.enter_context(directory(self.home, create=True))
            if not safefs.private(self._root):
                raise PreservationError("sovereign_owner_directory_must_be_private")
            self._stack.enter_context(writer_lock(self._root))
            self._identity = self._fingerprint()
            self.catalog = catalog or RegistryCatalog(home / "registry")
            self.library = Library(self.home)
            self.sources = SourceLibrary(self.home)
            self.openface = OpenFaceDiscovery(self.home)
            self._stack.callback(self.openface.close)
            self.backups = Backups(self.home)
            self.sharing = Sharing(self.home, self.library)
            self.community = CommunityMirror(self.home, self.sharing)
            self._community_wake = threading.Event()
            self._community_control: OperationControl | None = None
            self._community_thread: threading.Thread | None = None
            self._gossip_thread: threading.Thread | None = None
            self._gossip_control: OperationControl | None = None
            self._gossip_wake = threading.Event()
            self._withdraw_thread: threading.Thread | None = None
            self._move_thread: threading.Thread | None = None
            self._move_control: OperationControl | None = None
            self._move: dict[str, JsonValue] | None = None
            # Set while the community pool itself is being moved.
            self._community_hold = False
            self._openface_pause: threading.Event | None = None
            self._openface_epoch = uuid.uuid4().hex
            # Set by each worker once it has fully stopped touching the pool.
            self._community_parked = threading.Event()
            self._gossip_parked = threading.Event()
            self._withdraw_control: OperationControl | None = None
            self._stopping = threading.Event()
            self._lock = threading.RLock()
            self._idle = threading.Condition(self._lock)
            self._backup_calls = 0
            self._closing = False
            self._catalog_lock = threading.RLock()
            # The Hugging Face token, read from the keychain at most once.
            self._token_lock = threading.Lock()
            self._token_cache: tuple[str | None] | None = None
            self._executor = ThreadPoolExecutor(
                max_workers=1, thread_name_prefix="sovereign"
            )
            self._sharing_executor = ThreadPoolExecutor(
                max_workers=1, thread_name_prefix="sovereign-sharing"
            )
            self._sharing_observations: dict[str, MirrorObservation] = {}
            self._sharing_files: dict[str, str] = {}
            self._controls: dict[str, OperationControl] = {}
            self._progress: dict[str, Progress] = {}
            self._totals: dict[str, int | None] = {}
            self._resume_choices: dict[str, bool] = {}
            self._archive_index: dict[str, tuple[str, str | None]] = {}
            # In-memory-only per-job write tokens (never persisted on disk).
            self._ephemeral_tokens: dict[str, str] = {}
            # Per running save: bytes of finished files, and the resume buffer
            # of the file in progress (its size is what is kept so far).
            self._kept: dict[str, tuple[int, Path | None]] = {}
            self._challenger_progress: dict[str, int] = {}
            self._buffer_sizes = _BufferSizes()
            # The finishing stage a downloaded save is in, after its download.
            self._finishing: dict[str, str] = {}
            # A save's own stage list when it differs from its kind's, and
            # the hashed count at which a fetch's own check began.
            self._stage_names: dict[str, tuple[str, ...]] = {}
            self._stage_base: dict[str, int] = {}
            self._resume_base: dict[str, int] = {}
            self._summaries: dict[str, dict[str, JsonValue]] = {}
            self._search_metadata: dict[str, str] = {}
            self._closed = False
            try:
                raw = read_metadata(self._root, "journal.json")
                value = strict_json(raw)
                legacy = isinstance(value, dict) and value.get("schema_version") == (
                    "sovereign.local-owner.v1"
                )
                if legacy and isinstance(value, dict):
                    value = {**value, "schema_version": "sovereign.local-owner.v2"}
                self._journal = Journal.model_validate_json(identity_json(value))
                if legacy:
                    # Only owner metadata migrates. Signed archives, kits and
                    # all original cards stay untouched; older owners refuse v2.
                    try:
                        read_metadata(self._root, "journal-before-v2.json")
                    except FileNotFoundError:
                        atomic_bytes(self._root, "journal-before-v2.json", raw)
            except FileNotFoundError:
                self._journal = Journal()
                source_choice.initialize(self._root)
            self._journal = self._journal.model_copy(
                update={
                    "jobs": tuple(
                        job.model_copy(
                            update={
                                "state": "interrupted",
                                "error_code": "owner_restarted",
                            }
                        )
                        if job.state in {"queued", "running"}
                        else job
                        for job in self._journal.jobs
                    )
                }
            )
            self._save()
            # The owner's single standing consent resumes serving after restart.
            if self.community.consented():
                self._community_refresh()
            else:
                # A withdrawal that failed before the last shutdown resumes.
                self._bucket_withdrawal()
            # Earlier releases kept each finished save's working files (a full
            # second copy of the model); clear them in the background.
            saved = [copy.copy_id for copy in self._journal.copies]
            if saved:
                threading.Thread(
                    target=self._discard_work,
                    args=(saved,),
                    name="sovereign-work-cleanup",
                    daemon=True,
                ).start()
        except BaseException:
            self._stack.close()
            raise

    def _data(self) -> Path:
        """The library folder new copies and their working data go to."""
        return self.library.root()

    def _uploads(self, identifier: str | None = None) -> Path:
        """Where a new upload goes, or where an existing one already is."""
        if identifier is None:
            return self._data() / "uploads"
        return self.library.find("uploads/" + identifier + ".json").parent

    def _work(self, job_id: str) -> Path:
        # Resumed work stays where it started; new work uses the library folder.
        return self.library.find("work/" + job_id)

    def _copy_store(self, copy_id: str) -> Path:
        """Where a saved copy is: the library folder first, then earlier ones."""
        return self.library.find("copies/" + copy_id)

    def _library_view(self) -> dict[str, JsonValue]:
        # The move's state first: a move seen as finished has already removed
        # what it moved, so the scan below can't count it as still elsewhere.
        with self._lock:
            move = None if self._move is None else dict(self._move)
        view = self.library.view()
        elsewhere: list[tuple[str, Path]] = []
        if view["available"]:
            with contextlib.suppress(OSError, ValueError):
                elsewhere = self._elsewhere()
        moved = {
            relative.removeprefix("copies/")
            for relative, _ in elsewhere
            if relative.startswith("copies/")
        }
        return {
            **view,
            "elsewhere_copies": len(moved),
            # Published copies' stores and the community pool still to move.
            "elsewhere_other": len(elsewhere) - len(moved),
            "elsewhere_bytes": sum(
                copy.size_bytes
                for copy in self._journal.copies
                if copy.copy_id in moved
            ),
            "move": move,
        }

    def _elsewhere(self) -> list[tuple[str, Path]]:
        """Library entries kept outside the current library folder, copies first."""
        current = self.library.root()
        found: list[tuple[str, Path]] = []
        for copy in self._journal.copies:
            store = self._copy_store(copy.copy_id)
            if store.parent.parent != current and store.is_dir():
                found.append(("copies/" + copy.copy_id, store))
        # Mirror stores need owner-only folders; on a drive that can't keep
        # them they stay where they are (see Library.private_root).
        mirror_root = self.library.private_root()
        for root in self.library.roots():
            mirrors = root / "sharing/mirrors"
            if root == mirror_root or not mirrors.is_dir():
                continue
            for name in sorted(os.listdir(mirrors)):
                relative = "sharing/mirrors/" + name
                if re.fullmatch(r"[0-9a-f]{64}", name) and (
                    self.library.find(relative) == mirrors / name
                ):
                    found.append((relative, mirrors / name))
        # The community pool goes last: its objects link to the moved copies.
        pool = self.library.find("sharing/community/mirror")
        if pool.parent.parent.parent != mirror_root and pool.is_dir():
            found.append(("sharing/community/mirror", pool))
        return found

    def _library_control(
        self, action: str, body: dict[str, JsonValue]
    ) -> dict[str, JsonValue] | None:
        if action == "library-review":
            path = body.get("path")
            if set(body) != {"path"} or not isinstance(path, str):
                raise PreservationError("invalid_control")
            # A NAS can block filesystem calls: never under the owner lock.
            with self._backup_call():
                return self.library.review(path)
        if action == "library-setup":
            if set(body) != {"review_id", "confirmed"} or body["confirmed"] is not True:
                raise PreservationError("invalid_control")
            with self._lock:
                if self._move_thread is not None:
                    raise PreservationError("library_moving")
            with self._backup_call():
                self.library.setup(str(body["review_id"]))
            with self._lock:
                return self._library_view()
        if action == "library-use-home":
            if body:
                raise PreservationError("invalid_control")
            with self._lock:
                self._check()
                if self._move_thread is not None:
                    raise PreservationError("library_moving")
                self.library.use_home()
                return self._library_view()
        if action == "library-move-stop":
            if body:
                raise PreservationError("invalid_control")
            with self._lock:
                if self._move_control is not None:
                    self._move_control.cancel()
                return self._library_view()
        if action != "library-move":
            return None
        if body:
            raise PreservationError("invalid_control")
        with self._lock:
            self._check()
            if self._closing:
                raise PreservationError("sovereign_owner_closing")
            if self._move_thread is not None:
                return self._library_view()
            # Moving a copy that a save, export or sharing session is reading
            # would break it: wait until nothing else is running.
            if self._controls:
                raise PreservationError("library_busy_try_again")
            items = self._elsewhere()
            if not items:
                return self._library_view()
            total = 0
            for _relative, source in items:
                for folder, _folders, files in os.walk(source):
                    total += sum(
                        os.lstat(Path(folder) / name).st_size for name in files
                    )
            control = OperationControl()
            self._move_control = control
            self._move = {
                "state": "moving",
                "items_done": 0,
                "items_total": len(items),
                "bytes_done": 0,
                "bytes_total": total,
                "error": None,
            }
            self._move_thread = threading.Thread(
                target=self._move_library,
                args=(items, control),
                name="sovereign-library-move",
                daemon=True,
            )
            self._move_thread.start()
            return self._library_view()

    def _move_library(
        self, items: list[tuple[str, Path]], control: OperationControl
    ) -> None:
        """Copy, verify, switch, then remove each entry; stops cleanly any time."""
        links: dict[str, Path] = {}
        copies = {copy.copy_id: copy for copy in self._journal.copies}

        def progress(size: int) -> None:
            with self._lock:
                if self._move is not None:
                    self._move["bytes_done"] = (
                        cast(int, self._move["bytes_done"]) + size
                    )

        state, error = "done", None
        try:
            for relative, source in items:
                control.checkpoint()
                current = (
                    self.library.root()
                    if relative.startswith("copies/")
                    else self.library.private_root()
                )
                target = current / relative
                with directory(target.parent, create=True):
                    pass
                staging = target.parent / (".moving-" + target.name)
                pool = relative == "sharing/community/mirror"
                if pool:
                    # Serving and announcing write the pool's ledger and
                    # holdings: stop both, and wait until they have drained,
                    # before copying it.
                    with self._lock:
                        self._community_hold = True
                        self._community_parked.clear()
                        self._gossip_parked.clear()
                        if self._community_control is not None:
                            self._community_control.cancel()
                        if self._gossip_control is not None:
                            self._gossip_control.cancel()
                        workers = (
                            (self._community_thread, self._community_parked),
                            (self._gossip_thread, self._gossip_parked),
                        )
                    self._community_wake.set()
                    self._gossip_wake.set()
                    try:
                        for thread, parked in workers:
                            end = time.monotonic() + 120
                            while thread is not None and thread.is_alive():
                                control.checkpoint()
                                if parked.wait(0.5):
                                    break
                                if time.monotonic() > end:
                                    raise PreservationError("library_busy_try_again")
                    except BaseException:
                        with self._lock:
                            self._community_hold = False
                        self._community_wake.set()
                        self._gossip_wake.set()
                        raise
                try:
                    move_tree(source, staging, links, control, progress)
                    copy_id = relative.removeprefix("copies/")
                    if relative.startswith("copies/") and copy_id in copies:
                        copy = copies[copy_id]
                        verify_archive(
                            staging,
                            copy.manifest_id,
                            copy.trust,
                            control=control.fork(),
                        )
                    if (staging / "mirror.json").is_file():
                        # A mirror's ledger pins its folders' identities; the
                        # verified new folders become its enrolled ones.
                        reenroll(staging)
                    with self._lock:
                        os.rename(staging, target)
                        with directory(target.parent) as parent:
                            os.fsync(parent)
                    for key, value in list(links.items()):
                        if staging in value.parents:
                            links[key] = target / value.relative_to(staging)
                except BaseException:
                    with contextlib.suppress(OSError):
                        safefs.remove_tree(staging)
                    raise
                finally:
                    if pool:
                        with self._lock:
                            self._community_hold = False
                        self._community_wake.set()
                        self._gossip_wake.set()
                # The new copy is found first from now on; the old one goes.
                safefs.remove_tree(source)
                with self._lock:
                    if self._move is not None:
                        self._move["items_done"] = (
                            cast(int, self._move["items_done"]) + 1
                        )
            settings = self.library.settings()
            for location in settings.previous:
                root = Path(location.path)
                # Kits, restores, uploads and resumable work stay findable too.
                if (
                    not any(
                        (root / folder).is_dir() and os.listdir(root / folder)
                        for folder in (
                            "copies",
                            "sharing/mirrors",
                            "sharing/work",
                            "kits",
                            "restored",
                            "uploads",
                            "work",
                        )
                    )
                    and not (root / "sharing/community/mirror").exists()
                ):
                    self.library.forget_previous(location.path)
        except OperationCancelled:
            state = "stopped"
        except (OSError, ValueError) as caught:
            code = str(caught)
            if isinstance(caught, PreservationError) and code in {
                "insufficient_space",
                "library_move_unsupported_file",
                "library_move_verification_failed",
                "library_busy_try_again",
                "library_storage_unavailable",
                "library_folder_inside_sovereign",
                "safe_temporary_cleanup_unavailable",
            }:
                state, error = "failed", code
            else:
                state, error = "failed", failure_code(caught)
        finally:
            with self._lock:
                if self._move is not None:
                    self._move["state"] = state
                    self._move["error"] = error
                self._move_thread = None
                self._move_control = None
                self._summaries.clear()

    def _fingerprint(self) -> tuple[int, int]:
        value = os.stat(self.home, follow_symlinks=False)
        return safefs.identity(value)

    def _check(self) -> None:
        if self._closed or self._fingerprint() != self._identity:
            raise PreservationError("sovereign_storage_changed")

    def _save(self) -> None:
        self._check()
        atomic_bytes(self._root, "journal.json", encode_record(self._journal))

    def close(self) -> None:
        """Stop finite work, wait for its terminal receipt and release ownership."""
        with self._idle:
            if self._closed:
                return
            if self._closing:
                self._idle.wait_for(lambda: self._closed)
                return
            self._closing = True
            self.openface.close()
            self._idle.notify_all()
            for control in self._controls.values():
                control.cancel()
            self._ephemeral_tokens.clear()
            community = self._community_thread
            gossip = self._gossip_thread
            withdraw = self._withdraw_thread
            mover = self._move_thread
            if self._move_control is not None:
                self._move_control.cancel()
            self._stopping.set()
            self._gossip_wake.set()
            if self._gossip_control is not None:
                self._gossip_control.cancel()
            if self._withdraw_control is not None:
                self._withdraw_control.cancel()
            self._community_wake.set()
            if self._community_control is not None:
                self._community_control.cancel()
        if community is not None:
            community.join()
        if gossip is not None:
            gossip.join()
        if withdraw is not None:
            withdraw.join()
        if mover is not None:
            mover.join()
        self._executor.shutdown(wait=True)
        self._sharing_executor.shutdown(wait=True)
        with self._idle:
            # NAS syscalls cannot always be cancelled. Keep exclusive ownership
            # until every accepted out-of-lock call has completed its writes.
            self._idle.wait_for(lambda: self._backup_calls == 0)
            self._closed = True
            self._stack.close()
            self._idle.notify_all()

    @contextmanager
    def _backup_call(self) -> Generator[None]:
        with self._idle:
            self._check()
            if self._closing:
                raise PreservationError("sovereign_owner_closing")
            self._backup_calls += 1
        try:
            yield
        finally:
            with self._idle:
                self._backup_calls -= 1
                self._idle.notify_all()

    def read(self, offset: int = 0) -> dict[str, JsonValue]:
        """Read compact receipts; paths and complete trust history stay private."""
        # Asked of the library drive before taking the owner lock: a drive
        # that stops answering must never hold up saves or other screens.
        library = self._library_view()
        with self._lock:
            self._check()
            if not 0 <= offset <= 2**31:
                raise PreservationError("invalid_page")
            # The last attempt represents the whole download. Keep all request
            # receipts so repeated Start requests still return their own outcome.
            latest = {job.activity_id: job for job in self._journal.jobs}
            recent = sorted(
                latest.values(), key=lambda job: job.created_at, reverse=True
            )
            seen = set(latest)
            history: list[str] = []
            for name, (group, _) in self._history().items():
                if group not in seen:
                    history.append(name)
                    seen.add(group)
            selected = recent[offset : offset + 48]
            if len(selected) < 48:
                start = max(0, offset - len(recent))
                with directory(self.home / "history/receipts", create=True) as archived:
                    selected.extend(
                        Job.model_validate_json(read_metadata(archived, name))
                        for name in history[start : start + 48 - len(selected)]
                    )
            uploads: list[JsonValue] = []
            # A disconnected library drive hides pending uploads; it never
            # stops the Library screen from reading.
            for folder in self.library.roots():
                if not (folder / "uploads").is_dir():
                    continue
                with directory(folder / "uploads") as source:
                    for name in sorted(safefs.list_dir(source)):
                        if re.fullmatch(r"[0-9a-f]{32}\.json", name):
                            uploads.append(self._upload(name[:-5]))
            jobs = metadata_page(
                [
                    {
                        **self._visible_job(item).model_dump(mode="json"),
                        "can_resume": self._can_resume(item),
                        "stage": self._progress[item.job_id].stage
                        if item.job_id in self._progress
                        else item.state,
                        "bytes_received": self._progress[item.job_id].bytes_received
                        if item.job_id in self._progress
                        else 0,
                        # Bytes kept from an earlier attempt count as done.
                        "bytes_reused": self._progress[item.job_id].bytes_reused
                        if item.job_id in self._progress
                        else 0,
                        # Each stage of a save, so Activity shows where it is.
                        "stages": self._stages_view(item),
                        "bytes_total": self._job_total(item),
                        "bytes_done": self._job_done(item),
                        "temporary_sharing_files": item.kind == "publish"
                        and item.job_id not in self._controls
                        and self.sharing.work_exists(item.job_id),
                        "sharing": {
                            **self._sharing_observations[item.job_id].model_dump(
                                mode="json"
                            ),
                            "handoff_ready": self._handoff_ready(item),
                        }
                        if item.job_id in self._sharing_observations
                        else None,
                        "sources": self._job_sources(item.job_id)
                        if item.kind == "receive" and item.state == "succeeded"
                        else None,
                    }
                    for item in selected
                ],
                max_rows=48,
                byte_limit=32_000,
            )
            copies = metadata_page(
                (
                    item.model_dump(mode="json", exclude={"trust"})
                    for item in self._journal.copies
                ),
                byte_limit=16_000,
            )
            return {
                "host_kind": "sovereign",
                "software": installed_software(),
                "source_choice_pending": source_choice.pending(self._root),
                "pirate_face_tracker": self.pirate_face_enabled("tracker"),
                "hub_search": self.hub_search_enabled(),
                "skulk_start": self._enabled(skulk_start.PERMISSION),
                **self.openface.read(),
                "openface_swarm": self._enabled("openface-swarm.json"),
                "openface_tracker": self._enabled("openface-tracker.json"),
                "library": library,
                "pirate_face_search": self.pirate_face_enabled(),
                "pirate_face_swarm": self.pirate_face_enabled("swarm"),
                "sovereign_swarm": self.sovereign_swarm_enabled(),
                "keep_available_ask": self._keep_available_ask(),
                "hub_token": self._hub_token_user(),
                "locations": [],
                "models": [],
                "copies": cast(list[JsonValue], copies),
                "copy_count": len(self._journal.copies),
                "copies_next_offset": len(copies)
                if len(copies) < len(self._journal.copies)
                else None,
                "jobs": cast(list[JsonValue], jobs),
                "uploads": uploads,
                "active_count": len(self._controls),
                "next_offset": offset + len(jobs)
                if offset + len(jobs) < len(recent) + len(history)
                else None,
                "storage_label": "Sovereign on this device",
            }

    def _saved_plan_id(self, copy_id: str) -> str | None:
        """Keep Find independent of the visible Activity history."""
        try:
            job = self._job(copy_id)
        except PreservationError:
            raw = read_metadata(self._root, "history/copy-plans/" + copy_id + ".json")
            if digest(raw) != copy_id:
                return None
            binding = strict_json(raw)
            key = binding.get("plan_id") if isinstance(binding, dict) else None
            if isinstance(key, str) and re.fullmatch(r"[a-f0-9]{64}", key):
                return key
            return None
        if (
            job.kind == "receive"
            and job.state == "succeeded"
            and job.copy_id == copy_id
            and digest(_job_binding(job.operation_id, job.plan_id)) == copy_id
        ):
            return job.plan_id
        return None

    def _saved_selection(self, item: Copy) -> dict[str, JsonValue] | None:
        """Identify a completed local Find selection for display only.

        Match the original review by its digest. A provider used to transport
        a different selection is never evidence that its entire archive was
        saved. Missing receipts and imported archives keep manifest matching.
        """
        try:
            plan_id = self._saved_plan_id(item.copy_id)
            if not plan_id:
                return None
            raw = read_metadata(self._root, "plans/" + plan_id + ".json")
            if digest(raw) != plan_id:
                return None
            plan = strict_json(raw)
        except (OSError, ValueError):
            return None
        if not isinstance(plan, dict) or plan.get("kind") != "receive":
            return None
        selection: dict[str, JsonValue] = {}
        if plan.get("origin") == "openface":
            key = plan.get("selection_id")
            if isinstance(key, str) and re.fullmatch(r"[a-f0-9]{64}", key):
                if not plan.get("alternate_bytes"):
                    return {"openface": key}
                selection["openface_model"] = key
        listing = plan.get("listing") or plan
        if isinstance(listing, dict):
            catalog, card = listing.get("catalog_id"), listing.get("card_id")
            if isinstance(catalog, str) and isinstance(card, str):
                selection.update(catalog_id=catalog, card_id=card)
        # hub_recipe pins one repository, commit and exact set of paths.
        # A rescue additionally has to match the original Pirate Face torrent.
        recipe = plan.get("recipe")
        members = recipe.get("members") if isinstance(recipe, dict) else None
        if (
            isinstance(members, list)
            and len(members) == 1
            and isinstance(members[0], dict)
        ):
            artifact = members[0].get("artifact_identity")
            if isinstance(artifact, str) and re.fullmatch(
                r"hub:[a-f0-9]{64}", artifact
            ):
                if plan.get("origin") == "hub" or "openface_model" in selection:
                    selection["files"] = artifact
                elif plan.get("origin") == "pirateface":
                    swarm = plan.get("swarm")
                    torrent = swarm.get("infohash") if isinstance(swarm, dict) else None
                    if isinstance(torrent, str) and re.fullmatch(
                        r"[a-f0-9]{40}", torrent
                    ):
                        selection["files"] = torrent + ":" + artifact
        return selection or None

    def _copy_view(self, item: Copy) -> dict[str, JsonValue]:
        # Immutable identities make this a display cache, never an authority or
        # a journal migration. Actual export/restore still reverify every byte.
        if item.copy_id not in self._summaries:
            summary: dict[str, JsonValue]
            try:
                summary, searchable = copy_metadata(
                    self._copy_store(item.copy_id), item.manifest_id, item.trust
                )
            except (ValueError, OSError):
                summary = {"metadata_status": "unavailable"}
                searchable = ""
            # A local save is separate from the signed model description.
            view: dict[str, JsonValue] = {"details": summary}
            selection = self._saved_selection(item)
            if selection is not None:
                view["saved_selection"] = selection
            self._summaries[item.copy_id] = view
            self._search_metadata[item.copy_id] = searchable
        return {
            **item.model_dump(mode="json", exclude={"trust"}),
            **self._summaries[item.copy_id],
        }

    def _search_copies(
        self, query: str, purpose: str, offset: int
    ) -> dict[str, JsonValue]:
        """Search retained metadata locally with bounded copy pages."""
        selected = list(self._journal.copies)
        if query or purpose:
            terms = query.casefold().split()
            matched: list[Copy] = []
            for item in selected:
                details = cast(dict[str, JsonValue], self._copy_view(item)["details"])
                categories = details.get("purposes", [])
                if purpose and (
                    not isinstance(categories, list) or purpose not in categories
                ):
                    continue
                text = (
                    item.name
                    + " "
                    + self._search_metadata[item.copy_id]
                    + " "
                    + search_words(details)
                ).casefold()
                if all(term in text for term in terms):
                    matched.append(item)
            selected = matched
        rows = metadata_page(self._copy_view(item) for item in selected[offset:])
        return {
            "results": cast(list[JsonValue], rows),
            "total": len(selected),
            "stored_total": len(self._journal.copies),
            "next_offset": offset + len(rows)
            if offset + len(rows) < len(selected)
            else None,
        }

    def _history(self) -> dict[str, tuple[str, str | None]]:
        """Index immutable receipts newest first without retaining full jobs.

        Only the first observation of an archived receipt reads it. Activity
        paging, retry and removal all need the same grouping across rollover.
        """
        with self._lock, directory(self.home / "history/receipts", create=True) as root:
            current = {job.job_id for job in self._journal.jobs}
            index: dict[str, tuple[str, str | None]] = {}
            for name in sorted(safefs.list_dir(root), reverse=True):
                if (
                    not re.fullmatch(r"[0-9]{20}-[0-9a-f]{64}\.json", name)
                    or name[21:85] in current
                ):
                    continue
                cached = self._archive_index.get(name)
                if cached is None:
                    job = Job.model_validate_json(read_metadata(root, name))
                    if job.job_id != name[21:85]:
                        raise PreservationError("invalid_job_identity")
                    stopped = job.kind == "receive" and job.state in {
                        "failed",
                        "cancelled",
                        "interrupted",
                    }
                    cached = (job.activity_id, job.name if stopped else None)
                index[name] = cached
            self._archive_index = index
            return index

    def _latest_attempt(self, job: Job) -> bool:
        """Reject a second resume from an old tab, including after rollover."""
        for current in reversed(self._journal.jobs):
            if current.activity_id == job.activity_id:
                return current.job_id == job.job_id
        for name, (group, _) in self._history().items():
            if group == job.activity_id:
                return name[21:85] == job.job_id
        return False

    def _job_done(self, job: Job) -> int | None:
        """Bytes of a running save that are actually kept: finished files plus
        the current file's buffer (a restart shrinks it; mirror bytes count
        when their file finishes)."""
        if job.state not in {"queued", "running"} or job.job_id not in self._kept:
            return None
        finished, partial = self._kept[job.job_id]
        if partial is None:
            return finished
        # Never read on this path: on some drives it waits for the download's
        # own writes, and the window gives up on answers that take too long.
        return finished + max(
            self._buffer_sizes.size(partial),
            self._challenger_progress.get(job.job_id, 0),
        )

    def _follow_fetch(
        self, job_id: str, previous: Progress | None, snapshot: Progress
    ) -> None:
        """A fetch checks every object after its downloads ("verifying"): show
        that as its own stage, counted from where it began; a retry goes back
        to downloading. Called under the owner lock."""
        current = self._finishing.get(job_id)
        if current is None and snapshot.stage == "verifying":
            self._finishing[job_id] = "verify"
            # Hashing reported before this point belongs to the downloads.
            self._stage_base[job_id] = (
                previous.bytes_hashed if previous is not None else 0
            )
        elif current == "verify" and snapshot.stage in {"downloading", "mirroring"}:
            del self._finishing[job_id]
            self._stage_base.pop(job_id, None)

    def _follow_resume(
        self, job_id: str, previous: Progress | None, snapshot: Progress
    ) -> None:
        """A resumed download re-reads its kept bytes ("resuming"): the
        Download ring counts that re-check from where it began. Called under
        the owner lock."""
        if snapshot.stage == "resuming" and (
            previous is None or previous.stage != "resuming"
        ):
            self._resume_base[job_id] = (
                previous.bytes_hashed if previous is not None else 0
            )

    def _begin_stage(self, job: Job, name: str) -> None:
        """Mark a save's next finishing stage; its own counters start at zero."""
        with self._lock:
            self._finishing[job.job_id] = name
            progress = self._progress.get(job.job_id)
            if progress is not None:
                self._progress[job.job_id] = progress.model_copy(
                    update={"bytes_hashed": 0, "bytes_copied": 0, "bytes_reused": 0}
                )

    def _stages_view(self, job: Job) -> JsonValue:
        """Each stage of a running save: done, active or waiting, with progress.

        The download counts kept bytes against the reviewed size. Each later
        stage reports the bytes processed by its own operation.
        """
        names = self._stage_names.get(job.job_id) or SAVE_STAGES.get(job.kind)
        if names is None or job.state not in {"queued", "running"}:
            return None
        size = self._job_total(job)
        current = (
            -1
            if job.state == "queued"
            else names.index(self._finishing[job.job_id])
            if self._finishing.get(job.job_id) in names
            else 0
        )
        progress = self._progress.get(job.job_id)
        stages: list[JsonValue] = []
        for index, name in enumerate(names):
            total = (
                size
                if name == "download"
                else (size * FINISHING_WORK[name] if size else None)
            )
            if index < current:
                state, done = "done", total or 0
            elif index > current or current < 0:
                state, done = "waiting", 0
            elif (
                name == "download"
                and progress is not None
                and progress.stage == "resuming"
                and job.job_id in self._kept
            ):
                # Re-reading what an earlier attempt kept: earlier files, then
                # this file's bytes checked so far.
                state = "active"
                done = self._kept[job.job_id][0] + max(
                    0, progress.bytes_hashed - self._resume_base.get(job.job_id, 0)
                )
            elif name == "download":
                # Saves that don't track kept bytes count what has arrived.
                kept = self._job_done(job)
                state, done = (
                    "active",
                    kept
                    if kept is not None
                    else progress.bytes_received + progress.bytes_reused
                    if progress is not None
                    else 0,
                )
            elif name == "verify":
                state = "active"
                done = (
                    max(0, progress.bytes_hashed - self._stage_base.get(job.job_id, 0))
                    if progress is not None
                    else 0
                )
            else:
                state = "active"
                done = (
                    progress.bytes_hashed
                    + progress.bytes_copied
                    + progress.bytes_reused
                    if progress is not None
                    else 0
                )
            stages.append({"name": name, "state": state, "done": done, "total": total})
        return stages

    def _job_total(self, job: Job) -> int | None:
        """The reviewed size of a running save, for "X of Y" progress."""
        if job.state not in {"queued", "running"} or job.kind not in {
            "receive",
            "source_receive",
        }:
            return None
        if job.job_id not in self._totals:
            try:
                plan = strict_json(
                    read_metadata(self._root, "plans/" + job.plan_id + ".json")
                )
            except (OSError, PreservationError):
                return None
            size = plan.get("size_bytes") if isinstance(plan, dict) else None
            self._totals[job.job_id] = size if type(size) is int and size > 0 else None
        return self._totals[job.job_id]

    def _visible_job(self, job: Job) -> Job:
        """Report success only once the caller can clear the Activity entry."""
        # _record_copy commits the copy and its success receipt together for
        # crash recovery. The worker still owns its files until _finish.
        if job.state == "succeeded" and job.job_id in self._controls:
            return job.model_copy(update={"state": "running"})
        return job

    def _remove_activity(self, body: dict[str, JsonValue]) -> dict[str, JsonValue]:
        """Remove finished entries from Activity, with what only they use.

        ``{"job_ids": [...]}`` removes those entries; ``{"finished": true}``
        removes every finished one. Running work is never touched. Saved copies,
        restored folders and backups on other drives are kept; an exported kit
        file, a failed save's working files and a failed publication's
        temporary files go with their entry. A removed request still can't be
        replayed: its operation receipt stays.
        """
        identifiers = body.get("job_ids")
        history = self._history()
        if body == {"finished": True}:
            groups = {job.activity_id for job in self._journal.jobs}
            groups.update(group for group, _ in history.values())
        elif (
            set(body) == {"job_ids"}
            and isinstance(identifiers, list)
            and 0 < len(identifiers) <= 256
            and all(isinstance(item, str) for item in identifiers)
        ):
            groups = {self._job(str(item)).activity_id for item in identifiers}
        else:
            raise PreservationError("invalid_control")
        active = {
            job.activity_id
            for job in self._journal.jobs
            if job.state in {"queued", "running"} or job.job_id in self._controls
        }
        groups.difference_update(active)
        removed: set[str] = set()
        with directory(self.home / "history/receipts", create=True) as root:
            # Remove older attempts first, so a partial cleanup cannot expose
            # a previous attempt in place of the one the person selected.
            for name, (group, _) in reversed(history.items()):
                if group not in groups:
                    continue
                prior = Job.model_validate_json(read_metadata(root, name))
                if prior.job_id != name[21:85] or prior.activity_id != group:
                    raise PreservationError("invalid_job_identity")
                self._remove_job_files(prior)
                safefs.unlink_at(root, name)
        for job in self._journal.jobs:
            if job.activity_id not in groups:
                continue
            # Archived requests already have this durable replay binding.
            atomic_bytes(
                self._root,
                "history/operations/" + digest(job.operation_id.encode()) + ".json",
                encode_record(job),
            )
            self._remove_job_files(job)
            removed.add(job.job_id)
        if removed:
            self._journal = self._journal.model_copy(
                update={
                    "jobs": tuple(
                        job for job in self._journal.jobs if job.job_id not in removed
                    )
                }
            )
            self._save()
        return {"removed": len(groups)}

    def _discard_work(self, job_ids: Sequence[str]) -> None:
        """Delete finished jobs' working folders; never a saved copy itself."""
        for job_id in job_ids:
            with contextlib.suppress(OSError, PreservationError):
                for root in self.library.roots():
                    work = root / "work" / job_id
                    if (
                        work.is_dir()
                        and not work.is_symlink()
                        and safefs.TREE_REMOVAL_SAFE
                    ):
                        safefs.remove_tree(work)

    def _remove_job_files(self, job: Job) -> None:
        """Delete the files only this finished entry uses; keep everything else."""
        for relative in (
            ("kits/" + job.job_id + ".foxkit",) if job.kind == "kit_export" else ()
        ):
            with contextlib.suppress(OSError, PreservationError):
                self.library.find(relative).unlink(missing_ok=True)
        self._discard_work([job.job_id])
        saved = {copy.copy_id for copy in self._journal.copies}
        if (
            job.kind == "receive"
            and job.state == "succeeded"
            and job.job_id == job.copy_id
            and job.job_id in saved
        ):
            # The replay receipt is keyed by operation. Keep just its lookup
            # by copy until removal, without keeping an entry in Activity.
            with contextlib.suppress(OSError, PreservationError):
                atomic_bytes(
                    self._root,
                    "history/copy-plans/" + job.job_id + ".json",
                    _job_binding(job.operation_id, job.plan_id),
                )
        if job.kind in {"receive", "source_receive", "kit_import"} and (
            job.job_id not in saved
        ):
            # A failed save can leave a partial store under its own job ID
            # (native receives write straight into it); no copy refers to it.
            with contextlib.suppress(OSError, PreservationError):
                for root in self.library.roots():
                    partial = root / "copies" / job.job_id
                    if (
                        partial.is_dir()
                        and not partial.is_symlink()
                        and safefs.TREE_REMOVAL_SAFE
                    ):
                        safefs.remove_tree(partial)
        if job.kind == "publish":
            with contextlib.suppress(OSError, PreservationError):
                self.sharing.remove_work(job.job_id)
        with contextlib.suppress(OSError):
            with directory(self.home / "job-sources", create=True) as root:
                safefs.unlink_at(root, job.job_id + ".json")
        self._progress.pop(job.job_id, None)

    def _remove_copy(self, body: dict[str, JsonValue]) -> dict[str, JsonValue]:
        """Delete one saved copy and its files, after an explicit confirmation.

        Refused while any running job uses it or copies are being moved. It
        stops being shared at the next sync unless another copy provides the
        same model; backups and kits already written elsewhere are kept.
        """
        if set(body) != {"copy_id", "confirmed"} or body["confirmed"] is not True:
            raise PreservationError("invalid_control")
        copy = self._copy(str(body["copy_id"]))
        if self._move_thread is not None:
            raise PreservationError("library_moving")
        for job in self._journal.jobs:
            if job.job_id not in self._controls:
                continue
            try:
                plan = strict_json(
                    read_metadata(self._root, "plans/" + job.plan_id + ".json")
                )
            except (OSError, PreservationError):
                continue
            if isinstance(plan, dict):
                plan_copy_ids = plan.get("copy_ids")
                if plan.get("copy_id") == copy.copy_id or (
                    isinstance(plan_copy_ids, list) and copy.copy_id in plan_copy_ids
                ):
                    raise PreservationError("copy_busy_try_again")
        store = self._copy_store(copy.copy_id)
        if not store.is_dir() or store.is_symlink():
            # Its drive is unplugged (or the store is gone): keep the entry so
            # removal can finish once the drive is back.
            raise PreservationError("library_storage_unavailable")
        if not safefs.TREE_REMOVAL_SAFE:
            raise PreservationError("safe_temporary_cleanup_unavailable")
        # Files first: if deleting fails part way, the entry stays and
        # removing it again finishes the job.
        safefs.remove_tree(store)
        self._journal = self._journal.model_copy(
            update={
                "copies": tuple(
                    item
                    for item in self._journal.copies
                    if item.copy_id != copy.copy_id
                )
            }
        )
        self._save()
        self.community.forget(copy.copy_id)
        with contextlib.suppress(OSError, PreservationError):
            with directory(self.home / "history/copy-plans") as bindings:
                safefs.unlink_at(bindings, copy.copy_id + ".json")
        self._summaries.pop(copy.copy_id, None)
        self._search_metadata.pop(copy.copy_id, None)
        self._discard_work([copy.copy_id])
        if self.community.consented():
            self._community_refresh()
        return {"removed": copy.copy_id}

    def _job(self, identifier: str) -> Job:
        if not re.fullmatch(r"[0-9a-f]{64}", identifier):
            raise PreservationError("invalid_job_identity")
        for job in self._journal.jobs:
            if job.job_id == identifier:
                return job
        with directory(self.home / "history/receipts", create=True) as root:
            for name in safefs.list_dir(root):
                if re.fullmatch(r"[0-9]{20}-" + identifier + r"\.json", name):
                    result = Job.model_validate_json(read_metadata(root, name))
                    if result.job_id != identifier:
                        raise PreservationError("invalid_job_identity")
                    return result
        raise PreservationError("job_unavailable")

    def _archive_history(self) -> None:
        if len(self._journal.jobs) < 256:
            return
        moved = tuple(
            job
            for job in self._journal.jobs
            if job.state not in {"queued", "running"}
            and job.job_id not in self._controls
        )[:128]
        if not moved:
            raise PreservationError("sovereign_job_capacity_reached")
        for job in moved:
            stamp = str(int(job.created_at * 1_000_000)).zfill(20)
            atomic_bytes(
                self._root,
                "history/receipts/" + stamp + "-" + job.job_id + ".json",
                encode_record(job),
            )
            atomic_bytes(
                self._root,
                "history/operations/" + digest(job.operation_id.encode()) + ".json",
                encode_record(job),
            )
        identities = {job.job_id for job in moved}
        self._journal = self._journal.model_copy(
            update={
                "jobs": tuple(
                    job for job in self._journal.jobs if job.job_id not in identities
                )
            }
        )

    def _copy(self, identifier: str) -> Copy:
        return (
            next(
                (item for item in self._journal.copies if item.copy_id == identifier),
                None,
            )
            or self._missing()
        )

    @staticmethod
    def _missing() -> Copy:
        raise PreservationError("sovereign_copy_unavailable")

    def _accept_terms(
        self,
        plan: dict[str, JsonValue],
        plan_id: str,
        operation_id: str,
        accepted: JsonValue,
    ) -> None:
        """Require the reviewed terms to be accepted, and record it before work.

        Mirrors the Hugging Face gate: a model whose licence has use
        restrictions or conditions to pass on is kept only after the person
        ticks "I accept these terms" for exactly those licences. The record is
        written before the job starts, beside the job it belongs to.
        """
        terms = plan.get("terms")
        required = terms.get("accept") if isinstance(terms, dict) else None
        wanted = (
            sorted(str(item) for item in required) if isinstance(required, list) else []
        )
        job_id = digest(_job_binding(operation_id, plan_id))
        if any(job.job_id == job_id for job in self._journal.jobs):
            return  # A replay of a started job; its acceptance is on record.
        if accepted is None:
            if wanted:
                raise PreservationError("terms_acceptance_required")
            return
        if (
            not isinstance(accepted, list)
            or not all(isinstance(item, str) for item in accepted)
            or sorted(cast(list[str], accepted)) != wanted
        ):
            raise PreservationError("terms_acceptance_required")
        if not wanted or not isinstance(terms, dict):
            return
        record = TermsAcceptance(
            plan_id=plan_id,
            job_id=job_id,
            name=str(plan.get("name", ""))[:1000] or "model",
            definition=cast(int, terms.get("definition", LICENCE_DEFINITION_VERSION)),
            accepted=tuple(wanted),
            accepted_at=int(time.time()),
        )
        atomic_bytes(
            self._root, "terms-acceptance/" + job_id + ".json", encode_record(record)
        )

    @staticmethod
    def _try_origin(plan: dict[str, JsonValue]) -> bool:
        return plan.get("origin") != "pirateface" and not (
            plan.get("origin") == "openface"
            and plan.get("origin_confirmed") is not True
        )

    def _plan(
        self,
        value: dict[str, JsonValue],
        *,
        download: tuple[Recipe, dict[tuple[str, str, str], ArtifactFile]] | None = None,
    ) -> dict[str, JsonValue]:
        if value.get("kind") in {"receive", "source_receive"}:
            # This is the same conservative reserve enforced again by the
            # worker, observed now so the person can choose before downloading.
            selected_bytes = cast(int, value["size_bytes"])
            free = self.library.free_bytes()
            required = working_space(selected_bytes)
            if download is not None and free is not None and free < required:
                retained, _ = self._recovery(value).retained_bytes(
                    *download,
                    origin=self._try_origin(value),
                    mirrors=value.get("origin_only") is not True,
                    needed=required - free,
                )
                required -= retained
            value = {
                **value,
                "required_free_bytes": required,
                "free_bytes": free,
            }
        if value.get("kind") == "receive":
            peer_sources: list[JsonValue] = []
            if value.get("file_swarms"):
                peer_sources.append("sovereign")
            if value.get("openface_ids"):
                peer_sources.append("openface")
            if value.get("swarm"):
                peer_sources.append("pirateface")
            if peer_sources:
                value["peer_sources"] = peer_sources
        return self._store_review({**value, "expires_at": int(time.time()) + 600})

    def _store_review(self, value: dict[str, JsonValue]) -> dict[str, JsonValue]:
        from ..models import MAX_METADATA_BYTES

        if (
            "compiler_inventory" in value
            and len(identity_json(value)) > MAX_METADATA_BYTES
        ):
            value.pop("compiler_inventory")
        if len(identity_json(value)) > MAX_METADATA_BYTES:
            raise PreservationError("metadata_preview_too_large")
        plan_id = digest(identity_json(value))
        atomic_bytes(self._root, "plans/" + plan_id + ".json", identity_json(value))
        return {
            **{
                key: item
                for key, item in value.items()
                if key
                not in {
                    "recipe",
                    "compiler_inventory",
                    "trust",
                    "selection",
                    "source_policy",
                    "public_manifest",
                    "publication_request",
                    "decisions",
                    "additional_locations",
                }
            },
            "plan_id": plan_id,
        }

    def _skulk_item(self, copy: Copy, verify: bool) -> skulk_link.InventoryItem:
        store = self._copy_store(copy.copy_id)
        if verify:
            control = OperationControl()
            control.limit_deadline(time.monotonic() + 270)
            manifest = verify_archive(
                store, copy.manifest_id, copy.trust, control=control
            )
        else:
            with directory(store) as source:
                manifest = verify_archive_manifest(
                    read_metadata(source, manifest_path(copy.manifest_id)),
                    copy.trust,
                    copy.manifest_id,
                )
        return skulk_link.InventoryItem(
            selection=skulk_link.selection(copy.copy_id, copy.manifest_id, manifest),
            name=manifest.name,
            size_bytes=sum(f.size for m in manifest.members for f in m.files),
            member_count=len(manifest.members),
        )

    def skulk_inventory(self, offset: int = 0) -> skulk_link.InventoryPage:
        """Read one local metadata page. Never connect, publish or admit models."""
        if type(offset) is not int or not 0 <= offset <= 256:
            raise PreservationError("invalid_page")
        with self._backup_call():
            with self._lock:
                copies = self._journal.copies
            page = copies[offset : offset + 16]
            items: list[skulk_link.InventoryItem] = []
            for copy in page:
                try:
                    items.append(self._skulk_item(copy, False))
                except (ValueError, OSError):
                    continue
            return skulk_link.InventoryPage(
                items=tuple(items),
                unavailable=len(page) - len(items),
                next_offset=offset + 16 if offset + 16 < len(copies) else None,
            )

    def _skulk_selection(self, identifier: str, verify: bool) -> skulk_link.Selection:
        with self._lock:
            copy = self._copy(identifier)
        item = self._skulk_item(copy, verify)
        with self._lock:
            if (
                self._closing
                or self._move_thread is not None
                or self._copy(identifier) != copy
            ):
                raise PreservationError("sovereign_copy_unavailable")
        return item.selection

    def control(self, action: str, body: dict[str, JsonValue]) -> dict[str, JsonValue]:
        """Validate explicit view controls; never accept arbitrary API forwarding."""
        # An unavailable NAS can block OS filesystem calls. Do not hold the
        # owner's receipt/search lock while inspecting an explicitly chosen path.
        if action == "plan" and set(body) == {"resume_job_id"}:
            return self._resume_plan(str(body["resume_job_id"]))
        if action == "resolve-input" and set(body) == {"query"}:
            if not isinstance(body["query"], str):
                raise PreservationError("invalid_control")
            with self._backup_call():
                resolved = resolve_input(body["query"], check_filesystem=True)
            result = resolved.view()
            if resolved.kind == "manifest_id" and resolved.manifest_id is not None:
                with self._lock:
                    self._check()
                    match = next(
                        (
                            item
                            for item in self._journal.copies
                            if item.manifest_id == resolved.manifest_id
                        ),
                        None,
                    )
                result["already_saved"] = match is not None
                if match is not None:
                    result["matching_copy_id"] = match.copy_id
                    result["matching_copy_name"] = match.name
            return result
        if action == "collection-plan":
            allowed_keys = {
                "envelope_json",
                "trust_json",
                "budget_bytes",
                "strategy",
                "max_single_model_bytes",
            }
            if (
                not set(body) <= allowed_keys
                or not {"envelope_json", "trust_json", "budget_bytes"} <= set(body)
                or not isinstance(body["envelope_json"], str)
                or not isinstance(body["trust_json"], str)
                or not isinstance(body["budget_bytes"], int)
                or isinstance(body["budget_bytes"], bool)
            ):
                raise PreservationError("invalid_control")
            strategy_raw = body.get("strategy", "rarest_first")
            if strategy_raw not in {"rarest_first", "compact_first", "listed_order"}:
                raise PreservationError("invalid_control")
            max_single_raw = body.get("max_single_model_bytes")
            if max_single_raw is not None and (
                not isinstance(max_single_raw, int)
                or isinstance(max_single_raw, bool)
                or max_single_raw < 1
            ):
                raise PreservationError("invalid_control")
            with self._lock:
                self._check()
                saved_manifests = [item.manifest_id for item in self._journal.copies]
            with self._backup_call():
                try:
                    trust = load_trust(body["trust_json"].encode("utf-8"))
                except (ValidationError, PreservationError) as exc:
                    raise PreservationError("collection_invalid") from exc
                _digest, collection = verify_collection(
                    body["envelope_json"].encode("utf-8"), trust
                )
                copies_seen = self.community.directory.held_counts(
                    [entry.manifest_id for entry in collection.entries],
                    policy=self._held_policy,
                )
            return plan_collection_budget(
                collection,
                budget_bytes=body["budget_bytes"],
                strategy=cast(BudgetStrategy, strategy_raw),
                saved_manifests=saved_manifests,
                copies_seen_by_manifest=copies_seen,
                max_single_model_bytes=max_single_raw,
            )
        if action == "portable-drive-export":
            if (
                not set(body) <= {"copy_ids", "destination", "label", "operation_id"}
                or "copy_ids" not in body
                or not isinstance(body["copy_ids"], list)
                or not body["copy_ids"]
                or not all(isinstance(cid, str) for cid in body["copy_ids"])
                or (
                    body.get("destination") is not None
                    and not isinstance(body.get("destination"), str)
                )
                or (
                    body.get("label") is not None
                    and not isinstance(body.get("label"), str)
                )
                or (
                    body.get("operation_id") is not None
                    and not isinstance(body.get("operation_id"), str)
                )
            ):
                raise PreservationError("invalid_control")
            dest_raw = body.get("destination")
            if isinstance(dest_raw, str) and dest_raw.strip():
                if "\0" in dest_raw or len(dest_raw) > 2048:
                    raise PreservationError("invalid_control")
                explicit_dest: Path | None = Path(dest_raw.strip()).expanduser()
            else:
                explicit_dest = None
            label_raw = body.get("label")
            label_str = (
                str(label_raw).strip()[:120]
                if isinstance(label_raw, str) and label_raw.strip()
                else "Sovereign Portable Offline Library"
            )
            op_id = (
                str(body["operation_id"])
                if isinstance(body.get("operation_id"), str)
                else None
            )
            with self._lock:
                self._check()
                data_root = self._data()
                unique_ids: list[str] = []
                for cid in dict.fromkeys(cast(list[str], body["copy_ids"])):
                    copy = self._copy(cid)
                    unique_ids.append(copy.copy_id)
                req_hash = digest(
                    identity_json(
                        {
                            "kind": "portable_export",
                            "copy_ids": cast(list[JsonValue], unique_ids),
                            "destination": (
                                str(explicit_dest)
                                if explicit_dest is not None
                                else None
                            ),
                            "label": label_str,
                        }
                    )
                )
                replay = self._find_tracked_replay(op_id, "portable_export", req_hash)
                if replay is not None:
                    return replay
                if explicit_dest is not None and (
                    explicit_dest.exists() or explicit_dest.is_symlink()
                ):
                    raise PreservationError("portable_destination_exists")
                dest_path = (
                    explicit_dest
                    if explicit_dest is not None
                    else (
                        data_root
                        / "exports"
                        / "portable"
                        / f"sovereign-offline-{uuid.uuid4().hex[:8]}"
                    )
                )
                return self._submit_tracked(
                    "portable_export",
                    label_str,
                    {
                        "copy_ids": cast(list[JsonValue], unique_ids),
                        "destination": str(dest_path),
                        "label": label_str,
                    },
                    operation_id=op_id,
                    request_sha256=req_hash,
                )
        if action == "portable-drive-verify" and set(body) == {"path"}:
            if not isinstance(body["path"], str) or "\0" in body["path"]:
                raise PreservationError("invalid_control")
            with self._backup_call():
                return verify_portable_drive(Path(body["path"].strip()).expanduser())
        if action == "runtimes-detect" and not body:
            with self._backup_call():
                return {
                    "runtimes": cast(JsonValue, detect_local_runtimes()),
                    "skulk": self._skulk.status(),
                    "startup": {
                        "available": skulk_start.desktop() is not None,
                        "allowed": self._enabled(skulk_start.PERMISSION),
                    },
                }
        if action == "skulk-permission":
            if set(body) != {"enabled"} or type(body["enabled"]) is not bool:
                raise PreservationError("invalid_control")
            with self._lock:
                self._check()
                atomic_bytes(self._root, skulk_start.PERMISSION, identity_json(body))
                return {"enabled": body["enabled"]}
        if action == "skulk-start":
            identifier = body.get("copy_id")
            if set(body) != {"copy_id", "manifest_id"} or not isinstance(
                identifier, str
            ):
                raise PreservationError("invalid_control")
            with self._backup_call():
                with self._lock:
                    if self._copy(identifier).manifest_id != body["manifest_id"]:
                        raise PreservationError("invalid_control")

                def allowed() -> bool:
                    return not self._closing and self._enabled(skulk_start.PERMISSION)

                return {"state": skulk_start.start(allowed)}
        if action == "skulk":
            with self._backup_call():
                return self._skulk.control(body, self._skulk_selection)
        if action == "runtime-handoff":
            if (
                set(body) - {"destination"} != {"copy_id", "runtime"}
                or not isinstance(body.get("copy_id"), str)
                or not isinstance(body.get("runtime"), str)
                or (
                    body.get("destination") is not None
                    and not isinstance(body.get("destination"), str)
                )
            ):
                raise PreservationError("invalid_control")
            runtime_str = str(body["runtime"])
            if runtime_str not in SUPPORTED_RUNTIMES:
                raise PreservationError("invalid_control")
            with self._lock:
                self._check()
                copy = self._copy(str(body["copy_id"]))
                store = self._copy_store(copy.copy_id)
                data_root = self._data()
            dest_raw = body.get("destination")
            if isinstance(dest_raw, str) and dest_raw.strip():
                if "\0" in dest_raw or len(dest_raw) > 2048:
                    raise PreservationError("invalid_control")
                dest_path = Path(dest_raw.strip()).expanduser()
            else:
                slug = (
                    re.sub(r"[^A-Za-z0-9._-]+", "-", copy.name.strip()).strip("-.")[:60]
                    or "model"
                )
                dest_path = (
                    data_root
                    / "handoffs"
                    / runtime_str
                    / f"{slug}-{uuid.uuid4().hex[:8]}"
                )
            with self._backup_call():
                return export_for_runtime(
                    store,
                    copy.manifest_id,
                    copy.trust,
                    dest_path,
                    runtime=runtime_str,
                    model_name=copy.name,
                )
        if action == "car-export":
            if (
                set(body) - {"output_path", "operation_id"} != {"copy_id"}
                or not isinstance(body.get("copy_id"), str)
                or (
                    body.get("output_path") is not None
                    and not isinstance(body.get("output_path"), str)
                )
                or (
                    body.get("operation_id") is not None
                    and not isinstance(body.get("operation_id"), str)
                )
            ):
                raise PreservationError("invalid_control")
            out_raw = body.get("output_path")
            if isinstance(out_raw, str) and out_raw.strip():
                if "\0" in out_raw or len(out_raw) > 2048:
                    raise PreservationError("invalid_control")
                explicit_out: Path | None = Path(out_raw.strip()).expanduser()
            else:
                explicit_out = None
            op_id = (
                str(body["operation_id"])
                if isinstance(body.get("operation_id"), str)
                else None
            )
            with self._lock:
                self._check()
                copy = self._copy(str(body["copy_id"]))
                req_hash = digest(
                    identity_json(
                        {
                            "kind": "car_export",
                            "copy_id": copy.copy_id,
                            "output_path": (
                                str(explicit_out) if explicit_out is not None else None
                            ),
                        }
                    )
                )
                replay = self._find_tracked_replay(op_id, "car_export", req_hash)
                if replay is not None:
                    return replay
                if explicit_out is not None and (
                    explicit_out.exists() or explicit_out.is_symlink()
                ):
                    raise PreservationError("car_output_exists")
                data_root = self._data()
                if explicit_out is not None:
                    out_path = explicit_out
                else:
                    slug = (
                        re.sub(r"[^A-Za-z0-9._-]+", "-", copy.name.strip()).strip("-.")[
                            :60
                        ]
                        or "model"
                    )
                    out_path = (
                        data_root
                        / "exports"
                        / "ipfs"
                        / f"{slug}-{copy.manifest_id[:12]}-{uuid.uuid4().hex[:6]}.car"
                    )
                return self._submit_tracked(
                    "car_export",
                    copy.name,
                    {
                        "copy_id": copy.copy_id,
                        "output_path": str(out_path),
                    },
                    operation_id=op_id,
                    request_sha256=req_hash,
                )
        if action == "hf-mirror-review":
            if (
                set(body) - {"private"} != {"copy_id", "target_repository"}
                or not isinstance(body.get("copy_id"), str)
                or not isinstance(body.get("target_repository"), str)
                or (
                    body.get("private") is not None
                    and not isinstance(body.get("private"), bool)
                )
            ):
                raise PreservationError("invalid_control")
            with self._lock:
                self._check()
                copy = self._copy(str(body["copy_id"]))
                store = self._copy_store(copy.copy_id)
            with self._backup_call():
                return review_hf_mirror(
                    store,
                    copy.manifest_id,
                    copy.trust,
                    target_repository=str(body["target_repository"]),
                    private=bool(body.get("private", False)),
                )
        if action == "hf-mirror-publish":
            if (
                set(body) - {"private", "token", "operation_id"}
                != {"copy_id", "target_repository", "confirmed"}
                or not isinstance(body.get("copy_id"), str)
                or not isinstance(body.get("target_repository"), str)
                or body.get("confirmed") is not True
                or (
                    body.get("private") is not None
                    and not isinstance(body.get("private"), bool)
                )
                or (
                    body.get("token") is not None
                    and not isinstance(body.get("token"), str)
                )
                or (
                    body.get("operation_id") is not None
                    and not isinstance(body.get("operation_id"), str)
                )
            ):
                raise PreservationError("invalid_control")
            clean_repo = hub.repository_id(str(body["target_repository"]).strip())
            token_raw = body.get("token")
            token_override = (
                validate_write_token(str(token_raw))
                if isinstance(token_raw, str) and token_raw.strip()
                else None
            )
            if token_override is None:
                validate_write_token(self._hub_token() or "")
            op_id = (
                str(body["operation_id"])
                if isinstance(body.get("operation_id"), str)
                else None
            )
            with self._lock:
                self._check()
                copy = self._copy(str(body["copy_id"]))
                req_hash = digest(
                    identity_json(
                        {
                            "kind": "hf_mirror",
                            "copy_id": copy.copy_id,
                            "target_repository": clean_repo,
                            "private": bool(body.get("private", False)),
                            "confirmed": True,
                        }
                    )
                )
                return self._submit_tracked(
                    "hf_mirror",
                    f"{copy.name} -> {clean_repo}",
                    {
                        "copy_id": copy.copy_id,
                        "target_repository": clean_repo,
                        "private": bool(body.get("private", False)),
                        "confirmed": True,
                    },
                    operation_id=op_id,
                    request_sha256=req_hash,
                    ephemeral_token=token_override,
                )
        if action == "impact-read" and not body:
            with self._lock:
                self._check()
                copies = tuple(self._journal.copies)
            with self._backup_call():
                community_view = self.community.read(copies)
                rows = community_view.get("copies")
                community_copies = (
                    cast(list[dict[str, JsonValue]], rows)
                    if isinstance(rows, list)
                    else []
                )
                wanted = {item.manifest_id for item in copies}
                for row in community_copies:
                    public = row.get("public_manifest_id")
                    if isinstance(public, str):
                        wanted.add(public)
                held_rows = self.community.directory.held_models(
                    policy=self._held_policy,
                    manifests=frozenset(wanted),
                    limit=len(wanted),
                )
            pf_raw = community_view.get("pirate_face")
            pf_seeding = pf_raw.get("seeding") if isinstance(pf_raw, dict) else None
            pf_sharing = pf_seeding if isinstance(pf_seeding, int) else 0
            today_raw = community_view.get("uploaded_today_bytes")
            month_raw = community_view.get("uploaded_this_month_bytes")
            return build_impact_summary(
                copies,
                community_copies=community_copies,
                held_rows=held_rows,
                uploaded_today_bytes=int(today_raw)
                if isinstance(today_raw, int)
                else 0,
                uploaded_this_month_bytes=int(month_raw)
                if isinstance(month_raw, int)
                else 0,
                sharing_running=bool(community_view.get("running")),
                pirate_face_sharing_count=pf_sharing,
            )
        if action == "adopt-discover" and not body:
            with self._lock:
                self._check()
                saved_names = {item.name for item in self._journal.copies}
                library_root = self._data()
            with self._backup_call():
                return discover_local_models(
                    library_root=library_root, saved_names=saved_names
                )
        if action == "adopt-review" and set(body) == {"path"}:
            if not isinstance(body["path"], str):
                raise PreservationError("invalid_control")
            with self._lock:
                self._check()
                library_root = self._data()
            with self._backup_call():
                return inspect_local_folder(body["path"], library_root=library_root)
        if action == "adopt-confirm-origin":
            if (
                set(body) - {"revision"} != {"path", "repository"}
                or not isinstance(body.get("path"), str)
                or not isinstance(body.get("repository"), str)
                or (
                    body.get("revision") is not None
                    and not isinstance(body.get("revision"), str)
                )
            ):
                raise PreservationError("invalid_control")
            self._open_check()
            rev_val = body.get("revision")
            with self._backup_call():
                return confirm_local_hf_origin(
                    str(body["path"]),
                    repository=str(body["repository"]),
                    revision=str(rev_val) if isinstance(rev_val, str) else None,
                    token=self._hub_token(),
                )
        if action == "backup-review" and set(body) == {"path", "label"}:
            if not isinstance(body["path"], str) or not isinstance(body["label"], str):
                raise PreservationError("invalid_control")
            with self._backup_call():
                return self.backups.review(body["path"], body["label"])
        if action == "backup-setup" and set(body) == {"review_id", "confirmed"}:
            if body["confirmed"] is not True:
                raise PreservationError("invalid_control")
            with self._backup_call():
                return self.backups.setup(str(body["review_id"]))
        if action == "community-check-address" and not body:
            # A best-effort request to the owner's own address; never hold the
            # owner lock across the network.
            with self._backup_call():
                return self.community.check_address()
        if action == "update-check" and not body:
            # Explicit operator check against GitHub Releases; never hold the
            # owner lock across the network and never run automatically.
            with self._backup_call():
                return check_for_updates()
        if action in {"community-bucket-connect", "community-bucket-disconnect"}:
            # Checking a bucket uploads and downloads over the network; do not
            # hold the owner lock meanwhile.
            with self._backup_call():
                if action == "community-bucket-connect":
                    result = self.community.connect_bucket(body)
                elif not body:
                    self.community.disconnect_bucket()
                    result = {"status": "disconnected"}
                else:
                    raise PreservationError("invalid_control")
                with self._lock:
                    self._check()
                    if self._closing:
                        raise PreservationError("sovereign_owner_closing")
                    # The next discovery round uploads to the new bucket and
                    # announces its address.
                    if self._gossip_control is not None:
                        self._gossip_control.cancel()
                    self._gossip_wake.set()
                    return {**result, **self.community.read(self._journal.copies)}
        library_result = self._library_control(action, body)
        if library_result is not None:
            return library_result
        if action == "browse-sources":
            if set(body) != {"choice"}:
                raise PreservationError("invalid_control")
            with self._lock:
                self._check()
                source_choice.choose(self._root, body["choice"])
            return {"source_choice_pending": False}
        if action in {
            "pirate-face-tracker",
            "pirate-face-swarm",
            "sovereign-swarm",
            "openface-swarm",
            "openface-tracker",
        }:
            if set(body) != {"enabled"} or type(body["enabled"]) is not bool:
                raise PreservationError("invalid_control")
            with self._lock:
                self._check()
                if (
                    action == "openface-tracker"
                    and body["enabled"]
                    and not (
                        self._enabled("openface-swarm.json")
                        and openface_receive.official_search(self.openface)
                    )
                ):
                    raise PreservationError("invalid_control")
                if (
                    action == "pirate-face-tracker"
                    and body["enabled"]
                    and not self.pirate_face_enabled("swarm")
                ):
                    raise PreservationError("invalid_control")
                if (
                    action in {"openface-swarm", "pirate-face-swarm"}
                    and not body["enabled"]
                ):
                    atomic_bytes(
                        self._root,
                        action.removesuffix("-swarm") + "-tracker.json",
                        identity_json({"enabled": False}),
                    )
                atomic_bytes(
                    self._root,
                    f"{action}.json",
                    identity_json({"enabled": body["enabled"]}),
                )
            return {action.replace("-", "_"): body["enabled"]}
        if action.startswith("community-openface-"):
            return self._openface_sharing(
                action.removeprefix("community-openface-"), body
            )
        if action.startswith("openface-"):
            self._open_check()
            result = self.openface.control(action, body)
            if result is not None:
                return result
        hub_result = self._hub_control(action, body)
        if hub_result is not None:
            return hub_result
        with self._lock:
            self._check()
            if self._closing:
                raise PreservationError("sovereign_owner_closing")
            if action == "backup-read" and set(body) <= {"offset"}:
                offset = body.get("offset", 0)
                if type(offset) is not int or not 0 <= offset <= 16:
                    raise PreservationError("invalid_control")
                return self.backups.read(offset)
            if action == "sharing-work-remove" and set(body) == {"job_id"}:
                job = self._job(str(body["job_id"]))
                if job.kind != "publish" or job.job_id in self._controls:
                    raise PreservationError("sharing_busy_try_again")
                self.sharing.remove_work(job.job_id)
                return {"removed": True}
            if action == "community-read" and not body:
                return self.community.read(self._journal.copies)
            if action == "community-bucket-contents" and set(body) <= {"offset"}:
                offset = body.get("offset", 0)
                if type(offset) is not int or not 0 <= offset <= 1000:
                    raise PreservationError("invalid_control")
                return self.community.bucket_contents(offset)
            if action == "community-bucket-keys" and set(body) == {"manifest_id"}:
                manifest_id = body["manifest_id"]
                if not isinstance(manifest_id, str):
                    raise PreservationError("invalid_control")
                return self.community.bucket_model_keys(manifest_id)
            if action == "community-configure":
                try:
                    if "enabled" in body:
                        self._openface_epoch = uuid.uuid4().hex
                    policy = self.community.configure(body)
                finally:
                    # Any policy change re-runs discovery under the new choice,
                    # and an opt-out leaves the DHT immediately.
                    if self._gossip_control is not None:
                        self._gossip_control.cancel()
                    self._gossip_wake.set()
                    # Seeding on Pirate Face changes the mirror's transports,
                    # which only a stopped controller may do: restart it.
                    if (
                        "seed_pirate_face" in body
                        and self._community_control is not None
                    ):
                        self._community_control.cancel()
                        self._community_wake.set()
                    # Turning sharing off always stops the running mirror, even
                    # if saving or revoking failed part-way.
                    if not self.community.consented():
                        self._bucket_withdrawal()
                        if self._community_control is not None:
                            self._community_control.cancel()
                        # Opting out also stops discovery traffic in progress.
                        if self._gossip_control is not None:
                            self._gossip_control.cancel()
                        self._community_wake.set()
                if policy.enabled:
                    self._community_refresh()
                return self.community.read(self._journal.copies)
            if action == "community-asked" and not body:
                # Answered once, either way: the question after a save is
                # never asked again. Sharing stays a choice made in its sheet.
                atomic_bytes(
                    self._root,
                    "keep-available-asked.json",
                    identity_json({"asked": True}),
                )
                return {"keep_available_ask": False}
            if action == "community-choose" and set(body) == {
                "copy_id",
                "chosen",
                "withheld",
            }:
                copy = self._copy(str(body["copy_id"]))
                chosen, withheld = body["chosen"], body["withheld"]
                if not isinstance(chosen, bool) or not isinstance(withheld, bool):
                    raise PreservationError("invalid_control")
                self.community.choose(copy.copy_id, chosen=chosen, withheld=withheld)
                if self.community.consented():
                    self._community_refresh()
                return self.community.read(self._journal.copies)
            if action == "sharing-read" and set(body) <= {"offset"}:
                offset = body.get("offset", 0)
                if type(offset) is not int or not 0 <= offset <= 256:
                    raise PreservationError("invalid_control")
                return self.sharing.read(offset)
            if action == "sharing-review" and set(body) == {"copy_id"}:
                copy = self._copy(str(body["copy_id"]))
                return self.sharing.review(
                    self._copy_store(copy.copy_id), copy.manifest_id, copy.trust
                )
            if action == "backup-forget" and set(body) == {"destination_id"}:
                if any(
                    job.kind == "backup" and job.job_id in self._controls
                    for job in self._journal.jobs
                ):
                    raise PreservationError("backup_busy_try_again")
                return self.backups.forget(str(body["destination_id"]))
            if action == "activity-remove":
                return self._remove_activity(body)
            if action == "copy-remove":
                return self._remove_copy(body)
            if action == "job-read" and set(body) == {"job_id"}:
                job = self._job(str(body["job_id"]))
                return {
                    **self._visible_job(job).model_dump(mode="json"),
                    "stage": self._progress[job.job_id].stage
                    if job.job_id in self._progress
                    else job.state,
                }
            if action == "copy-recovery-info" and set(body) == {"copy_id"}:
                copy = self._copy(str(body["copy_id"]))
                return {
                    "name": copy.name,
                    "manifest_id": copy.manifest_id,
                    **signature_requirements(copy.trust),
                    "keys": [key.key_id for key in copy.trust.keys],
                    "revoked_keys": list(copy.trust.revoked_keys),
                }
            if action == "source-read" and not body:
                return self.sources.read()
            if action == "source-search":
                return self.sources.search(body)
            if action in {"source-review", "handoff-review"} and set(body) == {
                "upload_id"
            }:
                from ..discovery_models import MAX_STATE_BYTES
                from ..storage import open_file

                uploaded = self._upload(str(body["upload_id"]))
                if (
                    not uploaded["complete"]
                    or cast(int, uploaded["size_bytes"]) > MAX_STATE_BYTES
                ):
                    raise PreservationError("source_document_too_large")
                with (
                    directory(self._uploads(str(body["upload_id"]))) as root,
                    open_file(root, str(body["upload_id"])) as stream,
                ):
                    document = stream.read(MAX_STATE_BYTES + 1)
                if action == "handoff-review":
                    return self.sources.review_handoff(document)
                return self.sources.review(document)
            if action in {"source-follow", "source-remove"}:
                if any(
                    job.kind in {"source_refresh", "source_metadata"}
                    and job.job_id in self._controls
                    for job in self._journal.jobs
                ):
                    raise PreservationError("discovery_busy_try_again")
                if action == "source-follow":
                    return self.sources.follow(body)
                if set(body) == {"source_id"}:
                    return self.sources.remove(str(body["source_id"]))
                raise PreservationError("invalid_control")
            if action == "source-reference" and set(body) == {"job_id"}:
                job = self._job(str(body["job_id"]))
                if job.kind != "source_metadata" or job.state != "succeeded":
                    raise PreservationError("model_metadata_unavailable")
                return self.sources.preview(job.job_id)
            if action in {"search", "copy-search"}:
                if (
                    set(body)
                    - (
                        {"query", "offset", "purpose", "ready_only"}
                        if action == "search"
                        else {"query", "offset", "purpose"}
                    )
                    or type(body.get("ready_only", False)) is not bool
                    or not isinstance(body.get("query", ""), str)
                    or len(str(body.get("query", ""))) > 500
                    or body.get("purpose", "") not in ("", *PURPOSE_WORDS)
                ):
                    raise PreservationError("invalid_control")
                offset = body.get("offset", 0)
                if type(offset) is not int or not 0 <= offset <= 100_000:
                    raise PreservationError("invalid_control")
                if action == "copy-search":
                    return self._search_copies(
                        str(body.get("query", "")), str(body.get("purpose", "")), offset
                    )
                return self.catalog.search(
                    str(body.get("query", "")),
                    offset,
                    str(body.get("purpose", "")),
                    body.get("ready_only") is True,
                )
            if action == "refresh":
                if body and (set(body) != {"if_stale"} or body["if_stale"] is not True):
                    raise PreservationError("invalid_control")
                if body and source_choice.pending(self._root):
                    return {"started": False}
                # A second window can open Find before the first job is visible.
                for job in reversed(self._journal.jobs):
                    if job.kind == "catalog_refresh" and job.state in {
                        "queued",
                        "running",
                    }:
                        return self._visible_job(job).model_dump(mode="json")
                if body and not self.catalog.refresh_due():
                    return {"started": False}
                return self._start(
                    self._plan(
                        {
                            "kind": "catalog_refresh",
                            "name": "Update public model listings",
                        }
                    ),
                    str(uuid.uuid4()),
                )
            if action == "plan":
                kind = body.get("kind")
                if kind == "publish" and set(body) == {"kind", "copy_id", "decisions"}:
                    copy = self._copy(str(body["copy_id"]))
                    return self._plan(
                        {
                            "kind": "publish",
                            "copy_id": copy.copy_id,
                            **self.sharing.plan(
                                self._copy_store(copy.copy_id),
                                copy.manifest_id,
                                copy.trust,
                                body["decisions"],
                            ),
                        }
                    )
                if kind == "share" and {"kind", "public_id"} <= set(body) <= {
                    "kind",
                    "public_id",
                    "advertised_address",
                }:
                    return self._plan(
                        self.sharing.session_plan(
                            str(body["public_id"]), body.get("advertised_address")
                        )
                    )
                if kind in {"source_refresh", "source_metadata"}:
                    return self._plan(self.sources.plan(body))
                if kind == "source_receive":
                    identifier = str(body.get("reference_job_id"))
                    record, _, _, _ = self.sources.reference(identifier)
                    if not isinstance(record, HandoffReference):
                        job = self._job(identifier)
                        if job.kind != "source_metadata" or job.state != "succeeded":
                            raise PreservationError("model_metadata_unavailable")
                    return self._plan(self.sources.receive_plan(body))
                if kind == "receive" and body.get("origin") == "local":
                    allowed_keys = {
                        "kind",
                        "origin",
                        "path",
                        "name",
                        "files",
                        "repository",
                        "revision",
                        "licence",
                        "format",
                    }
                    if (
                        not {"kind", "origin", "path", "name", "files"}
                        <= set(body)
                        <= allowed_keys
                    ):
                        raise PreservationError("invalid_control")
                    path_text = body["path"]
                    name_text = body["name"]
                    raw_files = body["files"]
                    if (
                        not isinstance(path_text, str)
                        or not isinstance(name_text, str)
                        or not isinstance(raw_files, list)
                        or not raw_files
                        or not all(isinstance(item, str) for item in raw_files)
                    ):
                        raise PreservationError("invalid_control")
                    repo_value = body.get("repository")
                    rev_value = body.get("revision")
                    lic_value = body.get("licence")
                    fmt_value = body.get("format")
                    if (
                        (repo_value is not None and not isinstance(repo_value, str))
                        or (rev_value is not None and not isinstance(rev_value, str))
                        or (lic_value is not None and not isinstance(lic_value, str))
                        or (fmt_value is not None and not isinstance(fmt_value, str))
                    ):
                        raise PreservationError("invalid_control")
                    resolved, scanned = scan_folder(path_text)
                    selected_paths: list[str] = []
                    total_bytes = 0
                    for rel in cast(list[str], raw_files):
                        if rel not in scanned:
                            raise PreservationError("adopt_file_missing")
                        selected_paths.append(rel)
                        total_bytes += scanned[rel][1]
                    notice_paths = [
                        rel
                        for rel in selected_paths
                        if Path(rel).name.lower()
                        in {"license", "license.txt", "license.md", "copying", "notice"}
                    ]
                    if not notice_paths:
                        selected_with_notice = [*selected_paths, NOTICE_PATH]
                        notice_list = [NOTICE_PATH]
                    else:
                        selected_with_notice = selected_paths
                        notice_list = notice_paths
                    recipe = local_recipe(
                        name=name_text,
                        repository=repo_value.strip() if repo_value else None,
                        revision=rev_value.strip() if rev_value else None,
                        licence=lic_value.strip() if lic_value else None,
                        format_name=(fmt_value or "weights").strip(),
                        files=selected_with_notice,
                        notice_paths=notice_list,
                    )
                    member = recipe.members[0]
                    member_licence = (
                        member.intake.license_id
                        if member.intake.license_id != "unspecified"
                        else None
                    )
                    return self._plan(
                        {
                            "kind": "receive",
                            "origin": "local",
                            "path": str(resolved),
                            "name": recipe.name,
                            "recipe": recipe.model_dump(mode="json"),
                            "details": {
                                "source_repository": member.origin_repository,
                                "format": member.format,
                                "license": member_licence,
                            },
                            "terms": terms_review(
                                member_terms(
                                    recipe.members,
                                    fallback=member_licence or "",
                                )
                            ),
                            "file_count": len(selected_paths),
                            "members": [member.origin_repository],
                            "size_bytes": total_bytes,
                            "source": "local folder on this computer",
                        }
                    )
                if kind == "receive" and set(body) == {"kind", "catalog_id", "card_id"}:
                    with self._catalog_lock:
                        card, proof = self.catalog.select(
                            str(body["catalog_id"]), str(body["card_id"])
                        )
                        metadata = captured_card_metadata(proof, card)
                        licence = self._registry_licence(
                            str(body["catalog_id"]), card, metadata
                        )
                    recipe = registry_recipe(card, proof, licence=licence)
                    selected_files = registry_file_map(card)
                    vision = card.card.get("vision")
                    projector = (
                        vision.get("projector_file")
                        if isinstance(vision, dict)
                        else None
                    )
                    # An offline snapshot never silently acquires freshness.
                    try:
                        self.catalog.verify_current(proof, card.card_id)
                        historical = False
                    except PreservationError:
                        historical = True
                    details = card_summary(
                        card,
                        metadata=with_licence(metadata, licence),
                        selected_files=(
                            path
                            for repository, revision, path in selected_files
                            if (repository, revision)
                            == (
                                card.artifact.repository,
                                card.artifact.revision,
                            )
                        ),
                    )
                    card_license = details.get("license")
                    return self._plan(
                        {
                            "kind": "receive",
                            "name": recipe.name,
                            "catalog_id": body["catalog_id"],
                            "card_id": card.card_id,
                            "recipe": recipe.model_dump(mode="json"),
                            "details": details,
                            "terms": terms_review(
                                member_terms(
                                    recipe.members,
                                    fallback=card_license
                                    if isinstance(card_license, str)
                                    else "",
                                    # Only the card's own artifact inherits its
                                    # licence; companions keep their own.
                                    fallback_origin=(
                                        card.artifact.repository,
                                        card.artifact.revision,
                                    ),
                                )
                            ),
                            "historical": historical,
                            "file_count": len(selected_files),
                            "projector_included": isinstance(projector, str)
                            and (
                                card.artifact.repository,
                                card.artifact.revision,
                                projector,
                            )
                            in selected_files,
                            "members": [
                                item.origin_repository for item in recipe.members
                            ],
                            "size_bytes": sum(
                                selected_files[
                                    (
                                        member.origin_repository,
                                        member.origin_revision,
                                        file.path,
                                    )
                                ].size_bytes
                                for member in recipe.members
                                for file in member.files
                                if file.path != NOTICE_PATH
                            ),
                            "source": "huggingface.co and public HTTPS CDN redirects",
                        },
                        download=(recipe, selected_files),
                    )
                if kind in {"kit_export", "restore"} and set(body) == {
                    "kind",
                    "copy_id",
                }:
                    copy = self._copy(str(body["copy_id"]))
                    return self._plan(
                        {
                            "kind": kind,
                            "copy_id": copy.copy_id,
                            "name": copy.name,
                            "manifest_id": copy.manifest_id,
                            "size_bytes": copy.size_bytes,
                            "details": self._copy_view(copy)["details"],
                            "member_count": copy.member_count,
                            "keys": [key.key_id for key in copy.trust.keys],
                        }
                    )
                if kind == "backup" and set(body) == {
                    "kind",
                    "copy_id",
                    "destination_id",
                }:
                    copy = self._copy(str(body["copy_id"]))
                    return self._plan(
                        {
                            "kind": "backup",
                            "copy_id": copy.copy_id,
                            "name": copy.name,
                            "manifest_id": copy.manifest_id,
                            "size_bytes": copy.size_bytes,
                            "member_count": copy.member_count,
                            **self.backups.selection(str(body["destination_id"])),
                            "details": self._copy_view(copy)["details"],
                        }
                    )
                if kind == "kit_import" and set(body) == {"kind", "upload_id"}:
                    uploaded = self._upload(str(body["upload_id"]))
                    info = inspect_kit(
                        self._uploads(str(body["upload_id"])) / str(body["upload_id"])
                    )
                    if uploaded["offset"] != uploaded["size_bytes"]:
                        raise PreservationError("kit_upload_incomplete")
                    return self._plan(
                        {
                            "kind": kind,
                            "upload_id": body["upload_id"],
                            "name": info.manifest.name,
                            "details": manifest_summary(info.manifest)
                            if isinstance(info.manifest, PMFManifest)
                            else None,
                            "manifest_id": info.manifest_id,
                            "envelope_sha256": digest(
                                read_kit_envelope(
                                    self._uploads(str(body["upload_id"]))
                                    / str(body["upload_id"])
                                )
                            ),
                            **signature_requirements(info.trust),
                            "revoked_keys": list(info.trust.revoked_keys),
                            "trust": info.trust.model_dump(mode="json"),
                            "size_bytes": info.manifest.total_bytes,
                            "member_count": len(info.manifest.members),
                            "keys": [key.key_id for key in info.trust.keys],
                        }
                    )
                raise PreservationError("invalid_control")
            if (
                action == "start"
                and set(body) - {"accepted_terms", "accept_unconfirmed_origin"}
                == {"plan_id", "operation_id", "confirmed"}
                and body["confirmed"] is True
                and body.get("accept_unconfirmed_origin", False) in (True, False)
            ):
                plan_id = str(body["plan_id"])
                if not re.fullmatch(r"[0-9a-f]{64}", plan_id):
                    raise PreservationError("invalid_control")
                plan = strict_json(
                    read_metadata(self._root, "plans/" + plan_id + ".json")
                )
                if not isinstance(plan, dict) or digest(identity_json(plan)) != plan_id:
                    raise PreservationError("plan_changed")
                self._accept_terms(
                    plan, plan_id, str(body["operation_id"]), body.get("accepted_terms")
                )
                details = plan.get("details")
                if (
                    plan.get("origin") in {"mirror", "pirateface", "openface"}
                    and isinstance(details, dict)
                    and details.get("origin_check") != "matches"
                    and body.get("accept_unconfirmed_origin") is not True
                ):
                    # Nothing independent vouches for these bytes; the owner
                    # must say so explicitly, and the copy records it.
                    raise PreservationError("held_origin_acknowledgement_required")
                return self._start(
                    {**plan, "plan_id": plan_id}, str(body["operation_id"])
                )
            if action == "cancel" and set(body) == {"job_id"}:
                control = self._controls.get(str(body["job_id"]))
                if control:
                    control.cancel()
                return {"stop_requested": control is not None}
            if action == "upload-status" and set(body) == {"upload_id"}:
                # A page that lost a chunk's reply asks how far the transfer got.
                return self._upload(str(body["upload_id"]))
            if action == "upload-remove" and set(body) == {"upload_id"}:
                identifier = str(body["upload_id"])
                self._upload(identifier)
                for job in self._journal.jobs:
                    if job.kind == "kit_import" and job.state in {"queued", "running"}:
                        plan = strict_json(
                            read_metadata(self._root, "plans/" + job.plan_id + ".json")
                        )
                        if (
                            not isinstance(plan, dict)
                            or plan.get("upload_id") == identifier
                        ):
                            raise PreservationError("kit_upload_in_use")
                with directory(self._uploads(identifier)) as root:
                    names = [
                        name
                        for name in (identifier, identifier + ".json")
                        if self._exists_regular(root, name)
                    ]
                    for name in names:
                        safefs.unlink_at(root, name)
                    os.fsync(root)
                return {"removed": True}
            if action == "upload-create" and set(body) == {"size_bytes"}:
                size = body["size_bytes"]
                if type(size) is not int or not 0 < size <= 2**50:
                    raise PreservationError("invalid_control")
                uploads = self._uploads()
                with directory(uploads, create=True) as root:
                    if (
                        sum(
                            bool(re.fullmatch(r"[0-9a-f]{32}\.json", name))
                            for name in safefs.list_dir(root)
                        )
                        >= 8
                    ):
                        raise PreservationError("remove_unused_kit_uploads")
                    name = uuid.uuid4().hex
                    atomic_bytes(
                        root, name + ".json", identity_json({"size_bytes": size})
                    )
                    atomic_bytes(root, name, b"")
                return {
                    "upload_id": name,
                    "size_bytes": size,
                    "offset": 0,
                    "complete": False,
                }
            raise PreservationError("sovereign_operation_unavailable")

    @staticmethod
    def _exists_regular(root: int, name: str) -> bool:
        try:
            value = safefs.stat_at(root, name)
        except FileNotFoundError:
            return False
        if not stat.S_ISREG(value.st_mode):
            raise PreservationError("unsafe_upload_transfer")
        return True

    def _upload(self, identifier: str) -> dict[str, JsonValue]:
        if not re.fullmatch(r"[0-9a-f]{32}", identifier):
            raise PreservationError("invalid_upload")
        from ..storage import open_file

        with directory(self._uploads(identifier)) as root:
            meta = strict_json(read_metadata(root, identifier + ".json"))
            if not isinstance(meta, dict):
                raise PreservationError("invalid_upload")
            try:
                with open_file(root, identifier) as stream:
                    offset = os.fstat(stream.fileno()).st_size
            except FileNotFoundError:
                offset = 0
        return {
            "upload_id": identifier,
            "size_bytes": meta["size_bytes"],
            "offset": offset,
            "complete": offset == meta["size_bytes"],
        }

    def upload(
        self, identifier: str, offset: int, content: bytes
    ) -> dict[str, JsonValue]:
        """Append one bounded exact-offset kit chunk without a weight-sized buffer."""
        from ..storage import open_file

        with self._lock:
            self._check()
            status = self._upload(identifier)
            if (
                not 0 < len(content) <= 4 * 1024**2
                or status["offset"] != offset
                or offset + len(content) > cast(int, status["size_bytes"])
            ):
                raise PreservationError("kit_transfer_refused")
            with (
                directory(self._uploads(identifier)) as root,
                open_file(root, identifier, write=True) as stream,
            ):
                stream.seek(offset)
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            return self._upload(identifier)

    def _find_tracked_replay(
        self,
        operation_id: str | None,
        kind: JobKind,
        request_sha256: str,
    ) -> dict[str, JsonValue] | None:
        """Return an existing tracked job for a matching replayed ``operation_id``."""
        if operation_id is None:
            return None
        if not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", operation_id):
            raise PreservationError("invalid_operation_identity")
        existing = next(
            (job for job in self._journal.jobs if job.operation_id == operation_id),
            None,
        )
        if existing is None:
            try:
                existing = Job.model_validate_json(
                    read_metadata(
                        self._root,
                        "history/operations/" + digest(operation_id.encode()) + ".json",
                    )
                )
            except FileNotFoundError:
                return None
        if existing.kind != kind or existing.request_sha256 != request_sha256:
            raise PreservationError("request_changed")
        return {
            **self._visible_job(existing).model_dump(mode="json"),
            "stage": self._progress[existing.job_id].stage
            if existing.job_id in self._progress
            else existing.state,
        }

    def _submit_tracked(
        self,
        kind: JobKind,
        name: str,
        payload: dict[str, JsonValue],
        *,
        operation_id: str | None = None,
        request_sha256: str,
        ephemeral_token: str | None = None,
    ) -> dict[str, JsonValue]:
        """Record an immutable plan (never secrets) and enqueue a tracked job."""
        replay = self._find_tracked_replay(operation_id, kind, request_sha256)
        if replay is not None:
            return replay
        op_id = operation_id if operation_id is not None else uuid.uuid4().hex
        if not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", op_id):
            raise PreservationError("invalid_operation_identity")
        raw_plan: dict[str, JsonValue] = {
            "kind": kind,
            "name": name,
            **payload,
            "expires_at": int(time.time()) + 600,
        }
        from ..models import MAX_METADATA_BYTES

        encoded = identity_json(raw_plan)
        if len(encoded) > MAX_METADATA_BYTES:
            raise PreservationError("metadata_preview_too_large")
        plan_id = digest(encoded)
        atomic_bytes(self._root, "plans/" + plan_id + ".json", encoded)
        return self._start(
            {**raw_plan, "plan_id": plan_id},
            op_id,
            request_sha256=request_sha256,
            ephemeral_token=ephemeral_token,
        )

    def _start(
        self,
        plan: dict[str, JsonValue],
        operation_id: str,
        *,
        request_sha256: str | None = None,
        ephemeral_token: str | None = None,
    ) -> dict[str, JsonValue]:
        if not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", operation_id):
            raise PreservationError("invalid_operation_identity")
        plan_id = str(plan["plan_id"])
        previous = next(
            (job for job in self._journal.jobs if job.operation_id == operation_id),
            None,
        )
        if previous is None:
            try:
                previous = Job.model_validate_json(
                    read_metadata(
                        self._root,
                        "history/operations/" + digest(operation_id.encode()) + ".json",
                    )
                )
            except FileNotFoundError:
                pass
        if previous:
            if previous.operation_id != operation_id or previous.plan_id != plan_id:
                raise PreservationError("request_changed")
            return self._visible_job(previous).model_dump(mode="json")
        if cast(int, plan["expires_at"]) <= time.time():
            raise PreservationError("plan_missing_or_expired")
        if len(self._controls) >= 4:
            raise PreservationError("sovereign_job_capacity_reached")
        if self._move_thread is not None:
            raise PreservationError("library_moving")
        if plan["kind"] == "share" and any(
            job.kind == "share" and job.job_id in self._controls
            for job in self._journal.jobs
        ):
            raise PreservationError("sharing_busy_try_again")
        if (
            plan["kind"] in {"receive", "kit_import", "source_receive"}
            and len(self._journal.copies)
            + sum(
                job.kind in {"receive", "kit_import", "source_receive"}
                and job.state in {"queued", "running"}
                for job in self._journal.jobs
            )
            >= 256
        ):
            raise PreservationError("sovereign_library_capacity_reached")
        receipt: dict[str, JsonValue] | None = None
        if plan["kind"] == "receive" and "resume_job_id" in plan:
            prior = self._job(str(plan["resume_job_id"]))
            if self._stopped_plan(prior) is None or not self._latest_attempt(prior):
                raise PreservationError("plan_changed")
            receipt = {"download_id": prior.activity_id}
        self._archive_history()
        job = Job(
            job_id=digest(_job_binding(operation_id, plan_id)),
            operation_id=operation_id,
            plan_id=plan_id,
            kind=cast(JobKind, plan["kind"]),
            state="queued",
            created_at=time.time(),
            name=str(plan["name"]),
            request_sha256=request_sha256,
            receipt=receipt,
        )
        self._journal = self._journal.model_copy(
            update={"jobs": (*self._journal.jobs, job)}
        )
        self._save()

        def observe(snapshot: Progress) -> None:
            with self._lock:
                previous = self._progress.get(job.job_id)
                self._progress[job.job_id] = snapshot
                if job.kind == "source_receive":
                    self._follow_fetch(job.job_id, previous, snapshot)
                self._follow_resume(job.job_id, previous, snapshot)

        control = OperationControl(observe)
        self._progress[job.job_id] = control.progress
        self._controls[job.job_id] = control
        if ephemeral_token is not None:
            self._ephemeral_tokens[job.job_id] = ephemeral_token
        executor = self._sharing_executor if job.kind == "share" else self._executor
        executor.submit(self._run, job, plan, control)
        return {**job.model_dump(mode="json"), "stage": control.progress.stage}

    def _update(self, job: Job, **changes: JsonValue) -> Job:
        with self._lock:
            current = next(
                item for item in self._journal.jobs if item.job_id == job.job_id
            )
            job = current.model_copy(update=changes)
            self._journal = self._journal.model_copy(
                update={
                    "jobs": tuple(
                        job if item.job_id == job.job_id else item
                        for item in self._journal.jobs
                    )
                }
            )
            self._save()
            return job

    def _finish(self, job: Job, **changes: JsonValue) -> None:
        """Publish a terminal outcome and its inactive controls atomically."""
        with self._lock:
            self._controls.pop(job.job_id, None)
            self._progress.pop(job.job_id, None)
            self._finishing.pop(job.job_id, None)
            self._stage_names.pop(job.job_id, None)
            self._stage_base.pop(job.job_id, None)
            self._update(job, **changes)

    def _run(
        self, job: Job, plan: dict[str, JsonValue], control: OperationControl
    ) -> None:
        try:
            job = self._update(job, state="running")
            control.checkpoint()
            if job.kind == "catalog_refresh":
                with self._catalog_lock:
                    self.catalog.refresh(control=control)
            elif job.kind == "receive":
                self._receive(job, plan, control)
            elif job.kind == "kit_import":
                self._import(job, plan, control)
            elif job.kind in {"source_refresh", "source_metadata"}:
                self.sources.run(job.job_id, plan, control)
            elif job.kind == "source_receive":
                self._source_receive(job, plan, control)
            elif job.kind == "share":

                def observe(value: MirrorObservation) -> None:
                    with self._lock:
                        self._sharing_observations[job.job_id] = value

                def ready(identity: str | None) -> None:
                    with self._lock:
                        if identity is None:
                            self._sharing_files.pop(job.job_id, None)
                        else:
                            self._sharing_files[job.job_id] = identity

                self.sharing.serve(job.job_id, plan, control, observe, ready)
            elif job.kind == "portable_export":
                with self._lock:
                    inputs: list[PortableCopyInput] = []
                    for cid in cast(list[str], plan["copy_ids"]):
                        copy = self._copy(cid)
                        inputs.append(
                            PortableCopyInput(
                                store=self._copy_store(copy.copy_id),
                                manifest_id=copy.manifest_id,
                                trust=copy.trust,
                                name=copy.name,
                            )
                        )
                receipt = export_portable_drive(
                    inputs,
                    Path(str(plan["destination"])),
                    label=str(plan["label"]),
                    control=control.fork(),
                )
                job = self._update(
                    job,
                    output=str(receipt["destination"]),
                    receipt=receipt,
                )
            elif job.kind == "car_export":
                with self._lock:
                    copy = self._copy(str(plan["copy_id"]))
                    store = self._copy_store(copy.copy_id)
                receipt = export_car_v1(
                    store,
                    copy.manifest_id,
                    copy.trust,
                    Path(str(plan["output_path"])),
                    control=control.fork(),
                )
                job = self._update(
                    job,
                    copy_id=copy.copy_id,
                    output=str(receipt["output_path"]),
                    receipt=receipt,
                )
            elif job.kind == "hf_mirror":
                with self._lock:
                    copy = self._copy(str(plan["copy_id"]))
                    store = self._copy_store(copy.copy_id)
                    ephemeral = self._ephemeral_tokens.pop(job.job_id, None)
                token_val = (
                    ephemeral if ephemeral is not None else (self._hub_token() or "")
                )
                receipt = publish_hf_mirror(
                    store,
                    copy.manifest_id,
                    copy.trust,
                    target_repository=str(plan["target_repository"]),
                    token=token_val,
                    confirmed=True,
                    private=bool(plan.get("private", False)),
                    control=control.fork(),
                )
                job = self._update(
                    job,
                    copy_id=copy.copy_id,
                    output=str(receipt["commit_url"]),
                    receipt=receipt,
                )
            else:
                with self._lock:
                    copy = self._copy(str(plan["copy_id"]))
                store = self._copy_store(copy.copy_id)
                verify_archive(
                    store, copy.manifest_id, copy.trust, control=control.fork()
                )
                if job.kind == "publish":
                    self.sharing.publish(
                        job.job_id,
                        copy.copy_id,
                        store,
                        copy.manifest_id,
                        copy.trust,
                        plan,
                        control.fork(),
                    )
                    output = None
                elif job.kind == "backup":
                    output = self.backups.write(
                        plan,
                        store,
                        copy.manifest_id,
                        copy.trust,
                        job.job_id,
                        control.fork(),
                    )
                elif job.kind == "kit_export":
                    with directory(self._data() / "kits", create=True):
                        pass
                    output = self._data() / "kits" / (job.job_id + ".foxkit")
                    export_kit(
                        store,
                        copy.manifest_id,
                        copy.trust,
                        output,
                        control=control.fork(),
                    )
                else:
                    with directory(self._data() / "restored", create=True):
                        pass
                    output = self._data() / "restored" / job.job_id
                    restore_pmf(
                        store,
                        copy.manifest_id,
                        copy.trust,
                        output,
                        control=control.fork(),
                    )
                job = self._update(job, output=str(output) if output else None)
            self._finish(job, state="succeeded")
        except Exception as error:
            code = failure_code(error)
            if job.kind == "backup" and isinstance(error, OSError):
                code = "backup_destination_unavailable"
            if job.kind == "portable_export" and isinstance(error, OSError):
                code = "portable_drive_unavailable"
            if isinstance(error, PreservationError) and str(error) in {
                "insufficient_space",
                "selected_kit_envelope_changed",
                "sovereign_capture_trust_missing",
                "plan_changed",
                "source_review_changed",
                "source_model_reference_changed",
                "source_update_failed",
                "backup_destination_changed",
                "public_copy_review_changed",
                "public_copy_capacity",
                "sharing_address_required",
                "origin_unavailable",
                "adopt_file_missing",
                "adopt_folder_unavailable",
                "adopt_folder_empty",
                "library_storage_unavailable",
                "pirate_face_unavailable",
                "pirate_face_rate_limited",
                "pirate_face_not_listed",
                "pirate_face_torrent_invalid",
                "pirate_face_torrent_differs",
                "pirate_face_hashes_missing",
                "swarm_unavailable",
                "swarm_file_mismatch",
                "swarm_deadline_exceeded",
                "swarm_file_unknown",
                "car_output_exists",
                "car_verification_failed",
                "hf_mirror_confirmation_required",
                "hf_mirror_unavailable",
                "hf_mirror_repo_create_failed",
                "hf_mirror_visibility_mismatch",
                "hf_mirror_upload_failed",
                "hf_mirror_commit_failed",
                "hub_token_invalid",
                "portable_destination_exists",
                "portable_verification_failed",
                "portable_drive_unavailable",
            }:
                code = str(error)
            self._finish(
                job,
                state="cancelled" if failure_code(error) == "cancelled" else "failed",
                error_code=code,
            )
        finally:
            with self._lock:
                self._controls.pop(job.job_id, None)
                self._progress.pop(job.job_id, None)
                self._ephemeral_tokens.pop(job.job_id, None)

    def _capture_trust(self) -> TrustProfile:
        with self._lock:
            try:
                return TrustProfile.model_validate_json(
                    read_metadata(self._root, "capture-trust.json")
                )
            except FileNotFoundError:
                key_path = self.home / "capture-key.pem"
                if key_path.exists():
                    raise PreservationError("sovereign_capture_trust_missing") from None
                trust = create_key(key_path, None)
                atomic_bytes(self._root, "capture-trust.json", encode_record(trust))
                return trust

    def _source_receive(
        self, job: Job, plan: dict[str, JsonValue], control: OperationControl
    ) -> None:
        record, envelope, selected, candidates = self.sources.reference(
            str(plan["reference_job_id"])
        )
        if (
            record.envelope_sha256 != plan["envelope_sha256"]
            or record.manifest_id != plan["manifest_id"]
            or digest(encode_record(record)) != plan["reference_sha256"]
            or list(self.sources.http_mirrors(record.mirrors)) != plan["mirrors"]
        ):
            raise PreservationError("source_model_reference_changed")
        trust = TrustProfile.model_validate_json(identity_json(plan["trust"]))
        free = self.library.free_bytes()
        # Unknown (the drive didn't answer in time): each write checks again.
        if free is not None and free < working_space(cast(int, plan["size_bytes"])):
            raise PreservationError("insufficient_space")
        # The approved hints are bound above; discovered mirrors are only ever
        # appended after them, under the same receive policy, and never change
        # which keys are trusted. Learning reads only the approved mirrors' own
        # peers documents: no DHT, relay or announcement. Starter mirrors are
        # asked only after the approved and known mirrors all failed.
        approved = tuple(cast(list[str], plan["mirrors"]))
        policy = TransferPolicy(
            max_bytes=cast(int, plan["max_bytes"]),
            deadline_seconds=86400,
            allow_http=plan["allow_http"] is True,
            allow_private=plan["allow_private"] is True,
        )
        operation_id = "receive_" + job.job_id[:56]
        if isinstance(selected, PMFManifest):
            # A public PMF is kept exactly as published, under the publisher
            # keys this user accepted. Its identity is shared by every mirror
            # holding it, so this copy can later help keep it available.
            with self._lock:
                self._stage_names[job.job_id] = PMF_SOURCE_STAGES
            destination = self._data() / "copies" / job.job_id
            with directory(destination.parent, create=True):
                pass
            manifest = self._fetch_with_mirrors(
                record.manifest_id,
                trust,
                approved,
                destination,
                policy,
                control.fork(),
                operation_id,
                envelope,
            )
            self._record_copy(
                job,
                Copy(
                    copy_id=job.job_id,
                    manifest_id=record.manifest_id,
                    name=manifest.name,
                    size_bytes=manifest.total_bytes,
                    member_count=len(manifest.members),
                    trust=trust,
                ),
            )
            return
        original = self._work(job.job_id) / "original"
        self._fetch_with_mirrors(
            record.manifest_id,
            trust,
            approved,
            original,
            policy,
            control.fork(),
            operation_id,
            envelope,
        )
        owner_trust = self._capture_trust()
        destination = self._data() / "copies" / job.job_id
        with directory(destination.parent, create=True):
            pass
        self._begin_stage(job, "store")
        self._stage_base.pop(job.job_id, None)
        # The fetched store is this save's scratch: its objects move into the
        # copy, which hashes every one before it is published.
        conversion = import_preservation(
            original,
            record.manifest_id,
            trust,
            destination,
            (load_key(self.home / "capture-key.pem", None),),
            source_key_candidates=candidates,
            control=control.fork(),
            consume=True,
        )
        manifest = published_archive_manifest(
            destination, conversion.output_identity, owner_trust
        )
        self._record_copy(
            job,
            Copy(
                copy_id=job.job_id,
                manifest_id=conversion.output_identity,
                name=manifest.name,
                size_bytes=manifest.total_bytes,
                member_count=len(manifest.members),
                trust=owner_trust,
            ),
        )

    def _fetch_with_mirrors(
        self,
        manifest_id: str,
        trust: TrustProfile,
        approved: tuple[str, ...],
        destination: Path,
        policy: TransferPolicy,
        control: OperationControl,
        operation_id: str,
        envelope: bytes,
    ) -> ArchiveManifest:
        """Receive from approved hints and known mirrors, then starters; score them."""
        try:
            seeds = load_seeds()
        except (OSError, ValueError):
            seeds = ()  # An unreadable seed list never blocks an approved receive.
        return fetch_with_mirrors(
            manifest_id,
            trust,
            approved,
            destination,
            policy,
            mirrors=self.community.directory,
            seeds=seeds,
            control=control,
            operation_id=operation_id,
            envelope=envelope,
        )

    def _registry_licence(
        self,
        catalog_id: str,
        card: ModelCardEnvelope,
        metadata: dict[str, JsonValue],
    ) -> str | None:
        """The one licence used to show, review and record a card without its own.

        Precedence matches what the listing shows: the card's own licence (kept
        in the retained card, so nothing extra is recorded), then the catalog's
        metadata, then the registry's separate signed licence file.
        """
        if card_license(card.card):
            return None
        named = metadata.get("license")
        if isinstance(named, str) and named:
            return named
        return self.catalog.licences(catalog_id).get(card.card_id)

    def _job_sources(self, job_id: str) -> JsonValue:
        """Which sources supplied a finished save: origin files and mirror hosts.

        Kept beside the journal rather than in it, so older versions can still
        read the journal. Only host names are reported, never paths.
        """
        try:
            with directory(self.home / "job-sources") as root:
                value = strict_json(read_metadata(root, job_id + ".json"))
        except (FileNotFoundError, PreservationError, ValueError):
            return None
        if not isinstance(value, dict):
            return None
        counts = {
            str(source): count
            for source, count in value.items()
            if type(count) is int and count > 0
        }
        mirrors = sorted(
            {
                urlsplit(source).hostname or "mirror"
                for source in counts
                if source not in {"origin", "swarm", "local"}
            }
        )[:4]
        result: dict[str, JsonValue] = {
            "origin_files": counts.get("origin", 0),
            "mirror_files": sum(
                n
                for source, n in counts.items()
                if source not in {"origin", "swarm", "local"}
            ),
            "mirrors": cast(list[JsonValue], mirrors),
        }
        if counts.get("swarm", 0):
            result["swarm_files"] = counts["swarm"]
            providers = value.get("swarm_providers")
            if isinstance(providers, dict):
                for provider in ("sovereign", "pirateface", "openface"):
                    number = providers.get(provider)
                    if type(number) is int and 0 < number <= counts["swarm"]:
                        result[provider + "_files"] = number
        if counts.get("local", 0):
            result["local_files"] = counts["local"]
        return result

    def _reuse_local_object(
        self,
        expected_sha256: str,
        expected_size: int,
        destination: Path,
        control: OperationControl,
    ) -> bool:
        """Stage and SHA-256-verify an already-stored local object into ``destination``.

        Prefers an isolated copy-on-write clone (APFS/Btrfs/XFS) and falls back
        to a regular copy. Always verifies actual bytes against ``expected_sha256``
        and ``expected_size`` before returning True; corrupt candidates are
        discarded so normal network download proceeds.
        """
        if not re.fullmatch(r"[0-9a-f]{64}", expected_sha256):
            return False
        import hashlib

        from ..storage import parent_directory

        for root in self._local_store_roots():
            candidate = root / "objects" / "sha256" / expected_sha256
            try:
                info = os.lstat(candidate)
            except OSError:
                continue
            if not stat.S_ISREG(info.st_mode) or info.st_size != expected_size:
                continue
            control.checkpoint()
            destination.parent.mkdir(parents=True, exist_ok=True)
            with contextlib.suppress(FileNotFoundError):
                destination.unlink()
            try:
                cloned = False
                with candidate.open("rb") as origin_stream:
                    with directory(destination.parent) as target_dir:
                        with parent_directory(target_dir, destination.name) as (
                            parent_fd,
                            leaf_name,
                        ):
                            cloned = safefs.clone_file_at(
                                origin_stream.fileno(), parent_fd, leaf_name
                            )
                    if not cloned:
                        with destination.open("wb") as out_stream:
                            while chunk := origin_stream.read(1024 * 1024):
                                control.checkpoint()
                                out_stream.write(chunk)
                hasher = hashlib.sha256()
                actual_size = 0
                with destination.open("rb") as verify_stream:
                    while chunk := verify_stream.read(1024 * 1024):
                        control.checkpoint()
                        hasher.update(chunk)
                        actual_size += len(chunk)
                if (
                    actual_size == expected_size
                    and hasher.hexdigest() == expected_sha256
                ):
                    control.advance(reused=expected_size)
                    return True
            except OSError as error:
                _check_write_failure(error)
            with contextlib.suppress(OSError):
                destination.unlink()
        return False

    def _stopped_plan(self, job: Job) -> dict[str, JsonValue] | None:
        """Read the original review for an inactive, unpublished Find download."""
        if (
            job.kind != "receive"
            or job.state not in {"failed", "cancelled", "interrupted"}
            or job.job_id in self._controls
            or any(copy.copy_id == job.job_id for copy in self._journal.copies)
        ):
            return None
        try:
            raw = read_metadata(self._root, "plans/" + job.plan_id + ".json")
            previous = strict_json(raw)
        except (OSError, ValueError):
            return None
        if (
            isinstance(previous, dict)
            and digest(raw) == job.plan_id
            and previous.get("kind") == "receive"
            and previous.get("origin") != "local"
        ):
            return previous
        return None

    def _can_resume(self, job: Job) -> bool:
        # Activity polls frequently. Read large, immutable plans once, then
        # revalidate the actual request on click.
        if job.kind != "receive" or job.state not in {
            "failed",
            "cancelled",
            "interrupted",
        }:
            return False
        if job.job_id not in self._resume_choices:
            self._resume_choices[job.job_id] = (
                review_request(self._stopped_plan(job) or {}) is not None
            )
        return self._resume_choices[job.job_id]

    def _resume_plan(self, identifier: str) -> dict[str, JsonValue]:
        with self._lock:
            self._check()
            prior = self._job(identifier)
            if not self._latest_attempt(prior):
                raise PreservationError("plan_changed")
            previous = self._stopped_plan(prior)
            request = review_request(previous) if previous else None
            if previous is None or request is None:
                raise PreservationError("job_unavailable")
        # All network work, including fresh access checks, is outside the lock.
        self._data()
        current = self.control("plan", request)
        if not same_selection(previous, current):
            raise PreservationError("plan_changed")
        key = str(current["plan_id"])
        raw = read_metadata(self._root, "plans/" + key + ".json")
        full = strict_json(raw)
        if not isinstance(full, dict) or digest(raw) != key:
            raise PreservationError("plan_changed")
        return self._store_review({**full, "resume_job_id": identifier})

    def _recovery(self, plan: dict[str, JsonValue]) -> Recovery:
        """Limit reuse to the current drive and stopped saves of this selection."""
        stopped: list[str] = []

        def consider(prior: Job) -> None:
            previous = self._stopped_plan(prior)
            if previous is not None and same_selection(previous, plan):
                stopped.append(prior.job_id)

        with self._lock:
            for prior in reversed(self._journal.jobs):
                if prior.name == plan["name"]:
                    consider(prior)
            with directory(self.home / "history/receipts", create=True) as root:
                for name, (_, stopped_name) in self._history().items():
                    if stopped_name == plan["name"]:
                        consider(Job.model_validate_json(read_metadata(root, name)))
        return Recovery(self._data(), tuple(stopped))

    def _save_file(
        self,
        repository: str,
        revision: str,
        file: ArtifactFile,
        destination: Path,
        staging: Path,
        control: OperationControl,
        *,
        deadline: float,
        preferred: tuple[str, ...] = (),
        swarm: SwarmSources | None = None,
        origin: bool = True,
        origin_only: bool = False,
        job_id: str | None = None,
        recovery: Recovery | None = None,
        mirror_credit: int = 0,
    ) -> str:
        """Download one signed catalog file, falling back to mirrors by its hash.

        If an already-saved Library store holds a verified object matching the
        signed SHA-256 and byte length, it is cloned/copied and re-verified
        locally with zero network transfer, returning ``"local"``. Otherwise the
        origin is tried first, then mirrors, then permitted peer routes.
        """
        # A file with a signed hash resumes from a buffer kept in the library
        # folder under that hash, so saving again after a failure continues
        # where it stopped. Other files resume within this job only.
        key = (file.object_id or "").removeprefix("sha256:") or digest(
            file.path.encode()
        )

        def check_drive() -> None:
            if recovery is not None and self._data() != recovery.library:
                raise StorageFailed("library_storage_unavailable")

        check_drive()
        if file.object_id is not None and file.object_id.startswith("sha256:"):
            if recovery is not None and recovery.take(
                destination.relative_to(staging.parent).as_posix(),
                key,
                file.size_bytes,
                destination,
                control,
            ):
                return "local"
            if not mirror_credit and self._reuse_local_object(
                key, file.size_bytes, destination, control
            ):
                return "local"
        with contextlib.ExitStack() as held:
            partial = staging / "partial" / (key + ".partial")
            if file.object_id is not None and file.object_id.startswith("sha256:"):
                shared = self._shared_partial(key, held, destination)
                partial = shared or partial
                if shared is not None and origin and not mirror_credit:
                    # Kept from an earlier save of this file: already done.
                    control.advance(reused=_size(shared))
            if job_id is not None:
                # Progress reads what this file's buffer actually holds, so a
                # restarted or discarded download never counts twice.
                finished = self._kept.get(job_id, (0, None))[0]
                self._kept[job_id] = (finished, partial)
            origin_error: BaseException | None = None
            signed = bool(file.object_id and file.object_id.startswith("sha256:"))
            budget = TransferBudget(
                min(MAX_TOTAL_BYTES, file.size_bytes * 4 + 64 * 1024**2)
            )

            # A retry may restart at zero when an origin ignores Range.
            # Convert cumulative network traffic back to bytes actually kept.
            base = _size(partial)

            def primary(worker: OperationControl) -> str:
                nonlocal origin_error

                def starting_at(offset: int) -> None:
                    nonlocal base
                    base = offset - worker.progress.bytes_received

                stalls = 0
                while stalls < ORIGIN_STALLS:
                    worker.checkpoint()
                    if origin_error is not None:
                        check_drive()
                    before = _size(partial)
                    try:
                        download_file(
                            repository,
                            revision,
                            file,
                            destination,
                            worker,
                            deadline=deadline,
                            partial=partial,
                            token=self._hub_token(),
                            on_offset=starting_at,
                        )
                        return "origin"
                    except OperationError:
                        raise
                    except OriginHTTPError as error:
                        if error.status_code in {401, 403}:
                            raise PreservationError("hub_access_required") from error
                        origin_error = error
                        if error.status_code < 500 and error.status_code not in {
                            408,
                            429,
                        }:
                            # Missing or refused: mirrors, not a retry.
                            break
                    except (OSError, ValueError, http.client.HTTPException) as error:
                        if isinstance(error, OSError):
                            _check_write_failure(error)
                        origin_error = error
                    check_drive()
                    # Large files over home connections drop now and then: keep
                    # resuming while each attempt gets further, and give up only
                    # after several attempts in a row add nothing.
                    stalls = 0 if _size(partial) > before else stalls + 1
                    if stalls < ORIGIN_STALLS:
                        # Reconnect quickly after a productive transfer. Keep
                        # the longer backoff for an explicit server refusal.
                        delay = 0.25 if not stalls else 2.0 ** (stalls - 1)
                        if isinstance(origin_error, OriginHTTPError):
                            delay = min(60.0, 5.0 * 2**stalls)
                        _pause(worker, deadline, delay)
                raise SourcesExhausted("origin_unavailable") from origin_error

            # Reuse this file's exclusions if the origin fails after a probe.
            rejected: set[str] = set()

            def fallback(target: Path, worker: OperationControl) -> str:
                worker.checkpoint()
                check_drive()
                if recovery is not None:
                    recovery.resume_mirror(
                        key,
                        file.size_bytes,
                        staging / "mirror" / ".partial" / key,
                        required=mirror_credit,
                    )
                try:
                    return self._save_from_mirrors(
                        file,
                        target,
                        staging,
                        worker,
                        deadline,
                        preferred,
                        origin_error,
                        rejected,
                        budget,
                    )
                except SourcesExhausted:
                    if swarm is None or not swarm.has(
                        file.path, file.size_bytes, key, origin=(repository, revision)
                    ):
                        raise
                    pending = staging / "mirror" / ".partial" / key
                    worker.phase("downloading")
                    swarm.fetch(
                        file.path,
                        key,
                        target,
                        worker,
                        size=file.size_bytes,
                        deadline=deadline,
                        origin=(repository, revision),
                        budget=budget,
                        before_transfer=lambda: pending.unlink(missing_ok=True),
                    )
                    return "swarm"

            challenger = staging / "alternate" / key

            def challenge(worker: OperationControl) -> str:
                try:
                    try:
                        return fallback(challenger, worker)
                    finally:
                        if swarm is not None:
                            swarm.stop_transfers()
                except (OperationCancelled, SourcesExhausted):
                    challenger.unlink(missing_ok=True)
                    raise

            def observe_alternate(received: int) -> None:
                if job_id is not None:
                    # Never add two counts of the same file or show completion
                    # before the receiver has checked the full object.
                    self._challenger_progress[job_id] = min(
                        file.size_bytes - 1, received
                    )

            def room() -> bool:
                free = self.library.free_bytes()
                return free is not None and free >= 2 * file.size_bytes + 64 * 1024**2

            if origin and not mirror_credit:
                remaining = file.size_bytes - base
                try:
                    if origin_only or not signed or remaining < adaptive.MINIMUM_FILE:
                        return primary(control)
                    previous = dict(swarm.supplied) if swarm is not None else {}
                    try:
                        source = adaptive.compete(
                            control,
                            deadline=deadline,
                            size=file.size_bytes,
                            origin_base=lambda: base,
                            origin=primary,
                            alternate=challenge,
                            can_compete=room,
                            observe_alternate=observe_alternate,
                        )
                    finally:
                        if job_id is not None:
                            self._challenger_progress.pop(job_id, None)
                    if source == "origin":
                        if swarm is not None:
                            swarm.supplied = previous
                        challenger.unlink(missing_ok=True)
                        (staging / "mirror" / ".partial" / key).unlink(missing_ok=True)
                    else:
                        with directory(destination.parent, create=True):
                            pass
                        os.replace(challenger, destination)
                        partial.unlink(missing_ok=True)
                    return source
                except SourcesExhausted:
                    # A parked or timed-out probe cannot rule out a supplier
                    # under the normal timeout. Keep the same budget and any
                    # resumable mirror prefix when the origin also fails.
                    control.checkpoint()
            if origin_only or not signed:
                raise PreservationError("origin_unavailable") from origin_error
            if partial == staging / "partial" / (key + ".partial"):
                partial.unlink(missing_ok=True)
        if not mirror_credit:
            self._room_for_fallback(key, file.size_bytes, destination)
        source = fallback(destination, control)
        self._release_origin_buffer(key, destination)
        return source

    def _release_origin_buffer(self, key: str, destination: Path) -> None:
        """Delete this file's kept origin buffer, under its lock."""
        with contextlib.ExitStack() as held:
            shared = self._shared_partial(key, held, destination)
            if shared is not None:
                with contextlib.suppress(OSError):
                    shared.unlink(missing_ok=True)

    def _room_for_fallback(self, key: str, size: int, destination: Path) -> None:
        """Release this file's kept origin buffer when a second copy won't fit.

        A mirror or swarm download lands beside the buffer, which is removed
        only once that succeeds (so a failed fallback can still resume from
        it). The save's space check counts the model once, so on a drive
        without room for both the buffer goes first; a later save then starts
        this one file again.
        """
        with contextlib.ExitStack() as held:
            shared = self._shared_partial(key, held, destination)
            if shared is None or not shared.exists():
                return
            free = self.library.free_bytes()
            # Unknown (the drive didn't answer in time): keep it; writes check.
            if free is not None and free < size + 64 * 1024**2:
                shared.unlink(missing_ok=True)

    def _shared_partial(
        self, key: str, held: contextlib.ExitStack, destination: Path
    ) -> Path | None:
        """The library-wide resume buffer for one hash, if no other save has it.

        Only when it sits on the same filesystem as the file's destination: a
        finished buffer is renamed into place, which can't cross drives (for
        example after the Library moved to another drive mid-save).
        """
        try:
            folder = self._data() / "partials"
            with directory(folder, create=True):
                pass
            existing = destination.parent
            while not existing.exists() and existing != existing.parent:
                existing = existing.parent
            if os.stat(folder).st_dev != os.stat(existing).st_dev:
                return None
            lock = held.enter_context(open(folder / (key + ".lock"), "a+b"))
            safefs.lock(lock.fileno())
        except (BlockingIOError, OSError, PreservationError):
            return None  # Another save is downloading it: resume within this job.
        held.callback(safefs.unlock, lock.fileno())
        return folder / (key + ".partial")

    def _save_from_mirrors(
        self,
        file: ArtifactFile,
        destination: Path,
        staging: Path,
        control: OperationControl,
        deadline: float,
        preferred: tuple[str, ...],
        origin_error: BaseException | None,
        rejected: set[str],
        budget: TransferBudget,
    ) -> str:
        """Fetch one file by SHA-256 from community mirrors."""
        key = (file.object_id or "").removeprefix("sha256:")
        mirror_store = staging / "mirror"
        # The origin may have left a partial file in place; mirror bytes
        # replace it. A resumable origin buffer is kept until a mirror succeeds.
        destination.unlink(missing_ok=True)
        competing = destination.parent == staging / "alternate"
        policy = TransferPolicy(timeout=3) if competing else TransferPolicy()
        seeds = load_seeds()[:4]
        mirrors = self.community.directory
        sha256 = key
        if not competing and seeds and time.monotonic() - self._seeds_learned_at > 3600:
            # Read the seeds' own cards and signed object coverage (at most
            # one hourly, bounded, never expanding past them) so mirrors that
            # claim this file can be asked first.
            self._seeds_learned_at = time.monotonic()
            try:
                mirrors.crawl(
                    seeds,
                    TransferPolicy(deadline_seconds=20, timeout=5),
                    max_documents=len(seeds),
                    expand=False,
                    control=control.fork(),
                )
            except OperationError:
                raise
            except (OSError, ValueError, http.client.HTTPException):
                pass
        claimed = mirrors.object_sources(sha256, policy=policy, limit=4)
        known = sorted(
            address
            for address in mirrors.card_addresses()
            if address not in seeds
            and address not in claimed
            and permitted(address, policy)
        )[:4]
        # Mirrors holding this exact copy first, then those claiming the file,
        # then seeds, then other known ones.
        held = tuple(address for address in preferred if permitted(address, policy))
        sources = tuple(dict.fromkeys((*held, *claimed, *seeds, *known)))
        if not sources:
            raise SourcesExhausted("origin_unavailable") from origin_error
        control.phase("mirroring")
        identity = FileIdentity(
            path=file.path,
            size=file.size_bytes,
            sha256=key,
        )
        outcomes: dict[str, bool] = {}
        try:
            with directory(mirror_store, create=True) as root:
                used = fetch_object(
                    sources,
                    identity,
                    root,
                    policy,
                    deadline=deadline,
                    budget=budget,
                    control=control,
                    source_outcome=outcomes.__setitem__,
                    rejected=rejected,
                )
        except SourcesExhausted:
            raise SourcesExhausted("origin_unavailable") from origin_error
        finally:
            self.community.directory.record_many(outcomes, seeds=seeds)
        destination.parent.mkdir(parents=True, exist_ok=True)
        os.replace(mirror_store / object_path(identity.sha256), destination)
        control.phase("downloading")
        return used

    def _receive(
        self, job: Job, plan: dict[str, JsonValue], control: OperationControl
    ) -> None:
        # Mirrors that hold this exact copy are asked first for its files.
        holders = tuple(
            str(address) for address in cast(list[JsonValue], plan.get("holders") or [])
        )
        if plan.get("origin") == "local":
            recipe = Recipe.model_validate_json(identity_json(plan["recipe"]))
            selected_bytes = cast(int, plan["size_bytes"])
            free = self.library.free_bytes()
            if free is not None and free < working_space(selected_bytes):
                raise PreservationError("insufficient_space")
            work = self._work(job.job_id)
            with directory(work, create=True):
                pass
            _resolved, scanned = scan_folder(str(plan["path"]))
            local_sources: dict[str, Path] = {}
            local_count = 0
            control.phase("copying")
            for member in recipe.members:
                selected = work / member.member_id
                with directory(selected, create=True) as target_root:
                    local_sources[member.member_id] = selected
                    for file in member.files:
                        control.checkpoint()
                        if file.path == NOTICE_PATH:
                            (selected / file.path).write_bytes(NOTICE)
                            continue
                        if file.path not in scanned:
                            raise PreservationError("adopt_file_missing")
                        src_path, src_size = scanned[file.path]
                        dest = selected / file.path
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        # Prefer an isolated CoW clone on the same volume; fall
                        # back to copying so the user's original files stay intact.
                        cloned = False
                        with src_path.open("rb") as origin_stream:
                            from ..storage import parent_directory

                            with parent_directory(
                                target_root, file.path, create=True
                            ) as (parent_fd, leaf_name):
                                cloned = safefs.clone_file_at(
                                    origin_stream.fileno(), parent_fd, leaf_name
                                )
                            if not cloned:
                                with dest.open("wb") as out_stream:
                                    while chunk := origin_stream.read(1024 * 1024):
                                        control.checkpoint()
                                        out_stream.write(chunk)
                                        control.advance(copied=len(chunk))
                            else:
                                control.advance(copied=src_size)
                        local_count += 1
                        finished = self._kept.get(job.job_id, (0, None))[0]
                        self._kept[job.job_id] = (finished + src_size, None)
            with directory(self.home / "job-sources", create=True) as root:
                atomic_bytes(
                    root,
                    job.job_id + ".json",
                    identity_json(cast(JsonValue, {"local": local_count})),
                )
            trust = self._capture_trust()
            key = load_key(self.home / "capture-key.pem", None)
            legacy = work / "original"
            self._begin_stage(job, "sign")
            identity = pack(
                recipe,
                local_sources,
                legacy,
                (key,),
                control=control.fork(),
                consume=False,
                clone=True,
            )
            destination = self._data() / "copies" / job.job_id
            with directory(destination.parent, create=True):
                pass
            self._begin_stage(job, "store")
            conversion = import_preservation(
                legacy,
                identity,
                trust,
                destination,
                (key,),
                control=control.fork(),
                consume=True,
            )
            manifest_id = conversion.output_identity
            manifest = published_archive_manifest(destination, manifest_id, trust)
            self._record_copy(
                job,
                Copy(
                    copy_id=job.job_id,
                    manifest_id=manifest_id,
                    name=manifest.name,
                    size_bytes=manifest.total_bytes,
                    member_count=len(manifest.members),
                    trust=trust,
                ),
            )
            return
        if plan.get("origin") in {"mirror", "pirateface", "openface"}:
            # The plan holds the exact recipe and files reviewed; the job
            # verifies every byte against them.
            recipe = Recipe.model_validate_json(identity_json(plan["recipe"]))
            selected_files = {
                (str(row[0]), str(row[1]), str(row[2])): ArtifactFile(
                    path=str(row[2]),
                    size_bytes=cast(int, row[3]),
                    object_id=str(row[4]),
                )
                for row in cast(list[list[JsonValue]], plan["files"])
            }
        elif plan.get("origin") == "hub":
            # The reviewed plan carries the exact commit, paths, sizes and
            # SHA-256s; the recipe is rebuilt from them and must match.
            exact = {
                path: (cast(int, value[0]), cast(str, value[1]))
                for path, value in cast(
                    dict[str, list[JsonValue]], plan["files"]
                ).items()
            }
            recipe, selected_files = hub_recipe(
                str(plan["repository"]),
                str(plan["revision"]),
                exact,
                licence=cast(dict[str, JsonValue], plan["details"]).get("license")  # pyright: ignore[reportArgumentType]
                if isinstance(plan.get("details"), dict)
                else None,
                task=recipe_task(plan),
            )
            if recipe.model_dump(mode="json") != plan["recipe"]:
                raise PreservationError("plan_changed")
        else:
            with self._catalog_lock:
                card, proof = self.catalog.select(
                    str(plan["catalog_id"]), str(plan["card_id"])
                )
                licence = self._registry_licence(
                    str(plan["catalog_id"]), card, captured_card_metadata(proof, card)
                )
            recipe = registry_recipe(card, proof, licence=licence)
            selected_files = registry_file_map(card)
            if recipe.model_dump(mode="json") != plan["recipe"]:
                raise PreservationError("plan_changed")
            if not plan["historical"]:
                self.catalog.verify_current(proof, card.card_id)
        selected_bytes = cast(int, plan["size_bytes"])
        free = self.library.free_bytes()
        recovery = self._recovery(plan)
        required = working_space(selected_bytes)
        # A fresh review cannot reserve bytes. Recheck the drive and scratch.
        mirror_resumes: dict[str, int] = {}
        if free is not None and free < required:
            retained, mirror_resumes = recovery.retained_bytes(
                recipe,
                selected_files,
                origin=self._try_origin(plan),
                mirrors=plan.get("origin_only") is not True,
                needed=required - free,
            )
            if free + retained < required:
                raise PreservationError("insufficient_space")
        work = recovery.library / "work" / job.job_id
        with directory(work, create=True):
            pass
        sources: dict[str, Path] = {}
        supplied: dict[str, int] = {}
        deadline = time.monotonic() + 86400
        control.phase("downloading")
        swarm = reviewed_sources(
            plan,
            selected_files,
            work,
            sovereign=self.sovereign_swarm_enabled,
            pirate_face=lambda: self.pirate_face_enabled("swarm"),
            pirate_tracker=lambda: (
                self.pirate_face_enabled("swarm")
                and self.pirate_face_enabled("tracker")
            ),
            openface=openface_receive.routes(
                self.openface,
                plan,
                work,
                lambda: self._enabled("openface-swarm.json"),
                tracker=lambda: self._enabled("openface-tracker.json"),
            ),
        )
        try:
            for member in recipe.members:
                selected = work / member.member_id
                with directory(selected, create=True):
                    pass
                sources[member.member_id] = selected
                for file in member.files:
                    control.checkpoint()
                    if file.path == NOTICE_PATH:
                        (selected / file.path).write_bytes(NOTICE)
                        continue
                    # The trusted descriptor, not a response header, bounds
                    # every object.
                    original = selected_files[
                        (member.origin_repository, member.origin_revision, file.path)
                    ]
                    source = self._save_file(
                        member.origin_repository,
                        member.origin_revision,
                        original,
                        selected / file.path,
                        work / ".staging",
                        control,
                        deadline=deadline,
                        preferred=holders,
                        swarm=swarm,
                        # Hugging Face no longer has a rescued model.
                        origin=self._try_origin(plan),
                        origin_only=plan.get("origin_only") is True,
                        job_id=job.job_id,
                        recovery=recovery,
                        mirror_credit=mirror_resumes.get(
                            f"{member.member_id}/{file.path}", 0
                        ),
                    )
                    supplied[source] = supplied.get(source, 0) + 1
                    finished = self._kept.get(job.job_id, (0, None))[0]
                    self._kept[job.job_id] = (finished + original.size_bytes, None)
        finally:
            if swarm is not None:
                swarm.close()
        # These counts describe delivery only. Keep the old aggregate for
        # older readers and keep transport evidence out of signed provenance.
        receipt: dict[str, JsonValue] = dict(supplied)
        if swarm is not None and swarm.supplied:
            receipt["swarm_providers"] = dict(swarm.supplied)
        with directory(self.home / "job-sources", create=True) as root:
            atomic_bytes(root, job.job_id + ".json", identity_json(receipt))
        trust = self._capture_trust()
        key = load_key(self.home / "capture-key.pem", None)
        recipe = with_owner_card(recipe, sources, selected_files, plan, control)
        destination = self._data() / "copies" / job.job_id
        with directory(destination.parent, create=True):
            pass
        self._begin_stage(job, "sign")
        manifest_id = pack_download(
            recipe,
            sources,
            work / "original",
            destination,
            (key,),
            trust,
            control=control.fork(),
            on_store=lambda: self._begin_stage(job, "store"),
        )
        manifest = published_archive_manifest(destination, manifest_id, trust)
        self._record_copy(
            job,
            Copy(
                copy_id=job.job_id,
                manifest_id=manifest_id,
                name=manifest.name,
                size_bytes=manifest.total_bytes,
                member_count=len(manifest.members),
                trust=trust,
            ),
        )

    # Hugging Face is a Find source like any other; nothing here holds the
    # owner lock across the network.
    def hub_search_enabled(self) -> bool:
        """Whether Find also sends search words to huggingface.co.

        On unless the person turned it off (Find and Settings say where the
        words go); a saved choice, either way, is always kept.
        """
        try:
            value = strict_json(read_metadata(self._root, "hub-search.json"))
        except FileNotFoundError:
            return True
        except (OSError, PreservationError):
            return False
        return isinstance(value, dict) and value.get("enabled") is True

    def _keep_available_ask(self) -> bool:
        """Whether a finished save may ask "Help keep this model available?".

        Asked once, and only while sharing is off: nothing is shared until
        the person agrees in the sharing sheet the question opens.
        """
        try:
            value = strict_json(read_metadata(self._root, "keep-available-asked.json"))
        except FileNotFoundError:
            value = None
        except (OSError, PreservationError):
            return False
        if isinstance(value, dict) and value.get("asked") is True:
            return False
        try:
            return not self.community.consented()
        except (OSError, ValueError, PreservationError):
            return False

    def pirate_face_enabled(self, choice: str = "search") -> bool:
        """Whether the person chose Pirate Face search, or swarm downloads.

        Search sends search words to pirateface.co. Swarm downloads show this
        computer's address to peers in a public swarm. Each is a separate,
        one-time choice.
        """
        return self._enabled(f"pirate-face-{choice}.json")

    def sovereign_swarm_enabled(self) -> bool:
        """Whether the owner opted into Sovereign peer listings and downloads."""
        return self._enabled("sovereign-swarm.json")

    def _enabled(self, name: str) -> bool:
        try:
            value = strict_json(read_metadata(self._root, name))
        except FileNotFoundError:
            return source_choice.included(self._root, name)
        except (OSError, PreservationError):
            return False
        return isinstance(value, dict) and value.get("enabled") is True

    def _pirate_face_control(
        self, action: str, body: dict[str, JsonValue]
    ) -> dict[str, JsonValue] | None:
        if action == "pirate-face-consent":
            if set(body) != {"enabled"} or type(body["enabled"]) is not bool:
                raise PreservationError("invalid_control")
            with self._lock:
                self._check()
                atomic_bytes(
                    self._root,
                    "pirate-face-search.json",
                    identity_json({"enabled": body["enabled"]}),
                )
            return {"pirate_face_search": body["enabled"]}
        if action == "pirate-face-search":
            query = body.get("query")
            organization = body.get("listing") == "organization"
            if (
                set(body) != ({"query", "listing"} if organization else {"query"})
                or not isinstance(query, str)
                or len(query) > 200
            ):
                raise PreservationError("invalid_control")
            if not self.pirate_face_enabled():
                raise PreservationError("pirate_face_search_not_enabled")
            require_search_terms(query)
            self._open_check()
            # Independent requests let either index return first. Names are
            # discovery hints only, never evidence for a download.
            if organization:
                return {
                    "source": "pirateface",
                    "results": [],
                    "organization_repositories": cast(
                        JsonValue, pirateface_find.organization_repositories(query)
                    ),
                }
            hits = pirateface_find.search(query)
            return {
                "source": "pirateface",
                "results": [cast(JsonValue, item.view()) for item in hits],
            }
        if action == "pirate-face-review":
            if body.get("discovery") is True:
                repository = body.get("repository")
                if set(body) != {"repository", "discovery"} or not isinstance(
                    repository, str
                ):
                    raise PreservationError("invalid_control")
                if not self.pirate_face_enabled():
                    raise PreservationError("pirate_face_search_not_enabled")
                self._open_check()
                # The publisher's file index is sufficient for hints. No torrent,
                # Hub request, peer contact or save authorization on this path.
                entry = pirateface_find.lookup(hub.repository_id(repository))
                if entry is None or not entry.revision:
                    return {"repository": repository, "variants": []}
                return {
                    "repository": repository,
                    "revision": entry.revision,
                    "infohash": entry.infohash,
                    "variants": cast(
                        JsonValue, hub.gguf_variants(path for path, _ in entry.hashes)
                    ),
                }
            repository, variant = body.get("repository"), body.get("variant")
            if (
                set(body) - {"variant"} != {"repository"}
                or not isinstance(repository, str)
                or (variant is not None and not isinstance(variant, str))
            ):
                raise PreservationError("invalid_control")
            if not self.pirate_face_enabled():
                raise PreservationError("pirate_face_search_not_enabled")
            self._open_check()
            entry = pirateface_find.lookup(hub.repository_id(repository))
            if entry is None:
                return {"listed": False, "repository": repository}
            swarm = pirateface_find.torrent(entry)
            view: dict[str, JsonValue] = {
                "listed": True,
                **cast(dict[str, JsonValue], entry.view()),
                "revision": entry.revision or swarm.revision,
            }
            if entry.on_hub:
                return view
            pinned = self._rescued_snapshot(entry, swarm)
            return {
                **view,
                **cast(dict[str, JsonValue], pinned.view()),
                "default_files": cast(
                    JsonValue, pinned.default_selection(variant or None)
                ),
                "dedup": self._dedup_preview(pinned.files),
            }
        if action == "pirate-face-rescue":
            # Sent only when the person clicks "Ask Pirate Face to rescue this".
            repository = body.get("repository")
            if set(body) != {"repository"} or not isinstance(repository, str):
                raise PreservationError("invalid_control")
            self._open_check()
            pirateface_find.request_rescue(repository)
            return {"requested": True}
        return None

    def _local_store_roots(self) -> list[Path]:
        """Existing local PMF object store roots for read-only dedup previews."""
        with self._lock:
            self._check()
            copy_ids = [item.copy_id for item in self._journal.copies]
        roots: list[Path] = []
        for copy_id in copy_ids:
            with contextlib.suppress(OSError, ValueError):
                candidate = self._copy_store(copy_id)
                if candidate.is_dir():
                    roots.append(candidate)
        return roots

    def _dedup_preview(self, files: tuple[hub.HubFile, ...]) -> dict[str, JsonValue]:
        """Compute local content-addressed byte reuse for a planned file list."""
        planned = (
            DedupFile(path=item.path, size_bytes=item.size_bytes, sha256=item.sha256)
            for item in files
        )
        return preview_deduplication(self._local_store_roots(), planned).view()

    @staticmethod
    def _rescued_snapshot(
        entry: pirateface_find.SwarmEntry, swarm: pirateface_find.SwarmTorrent
    ) -> hub.HubSnapshot:
        """A rescued model's files: those in its torrent with a recorded SHA-256."""
        revision = entry.revision or swarm.revision
        if revision is None:
            raise PreservationError("pirate_face_revision_unknown")
        hashes = dict(entry.hashes)
        files = tuple(
            hub.HubFile(
                path=item.path,
                size_bytes=item.size_bytes,
                sha256=hashes[item.path],
                blob_id=None,
            )
            for item in swarm.files
            if item.path in hashes
        )
        if not files:
            raise PreservationError("pirate_face_hashes_missing")
        return hub.HubSnapshot(
            repository=entry.repository,
            revision=revision,
            files=files,
            licence=None,
            gated=False,
            task=None,
            library=None,
        )

    def _pirate_plan(self, repository: str, files: list[str]) -> dict[str, JsonValue]:
        """Save a model Hugging Face no longer has, from the Pirate Face swarm."""
        if not self.pirate_face_enabled("swarm"):
            raise PreservationError("pirate_face_swarm_not_enabled")
        entry = pirateface_find.lookup(hub.repository_id(repository))
        if entry is None:
            raise PreservationError("pirate_face_not_listed")
        if entry.on_hub:
            raise PreservationError("pirate_face_use_hub")
        swarm = pirateface_find.torrent(entry)
        pinned = self._rescued_snapshot(entry, swarm)
        selected = sorted(set(files))
        exact: dict[str, tuple[int, str]] = {}
        for path in selected:
            item = pinned.file(path)
            exact[path] = (item.size_bytes, cast(str, item.sha256))
        decision = (
            f"Kept from the Pirate Face swarm (torrent {entry.infohash}). "
            f"Hugging Face no longer has {entry.repository}; files were checked "
            "against the SHA-256s Pirate Face recorded from Hugging Face. "
            "Kept only after the owner acknowledged that its origin could not be "
            "confirmed. Explicit private preservation; no redistribution grant."
        )
        recipe, selected_files = hub_recipe(
            pinned.repository, pinned.revision, exact, decision=decision
        )
        size = sum(size for size, _ in exact.values())
        return self._plan(
            {
                "kind": "receive",
                "compiler_inventory": compiler_inventory(pinned),
                "origin": "pirateface",
                "name": recipe.name,
                "repository": pinned.repository,
                "revision": pinned.revision,
                "recipe": recipe.model_dump(mode="json"),
                "files": [
                    [key[0], key[1], key[2], value.size_bytes, value.object_id]
                    for key, value in sorted(selected_files.items())
                ],
                "swarm": {"infohash": entry.infohash},
                "details": {
                    "license": None,
                    "origin_check": "unconfirmed",
                    "seeders": entry.seeders,
                    "file_list": "pirateface",
                },
                "terms": terms_review(
                    member_terms(
                        recipe.members,
                        fallback="",
                        fallback_origin=(pinned.repository, pinned.revision),
                    )
                ),
                "historical": False,
                "file_count": len(exact),
                "projector_included": any("mmproj" in path.lower() for path in exact),
                "members": [pinned.repository],
                "size_bytes": size,
                "source": "the Pirate Face swarm (public BitTorrent peers)",
            },
            download=(recipe, selected_files),
        )

    @staticmethod
    def _dependency_summary(pinned: hub.HubSnapshot) -> dict[str, JsonValue]:
        if pinned.draft_only and not any(
            item.path.lower().endswith(".gguf") for item in pinned.files
        ):
            return {"draft_only": True}
        if not adapter_only(item.path for item in pinned.files):
            parent = upstream_coding(pinned.repository)
            if parent and pinned.task == "text-generation":
                return {"upstream_coding": parent, "purposes": ["chat", "coding"]}
            return {}
        return {"adapter": True, "base_model": adapter_base(pinned.base_model)}

    def _hub_control(
        self, action: str, body: dict[str, JsonValue]
    ) -> dict[str, JsonValue] | None:
        swarm = self._pirate_face_control(action, body)
        if swarm is not None:
            return swarm
        if action == "hub-consent":
            if set(body) != {"enabled"} or type(body["enabled"]) is not bool:
                raise PreservationError("invalid_control")
            with self._lock:
                self._check()
                atomic_bytes(
                    self._root,
                    "hub-search.json",
                    identity_json({"enabled": body["enabled"]}),
                )
            return {"hub_search": body["enabled"]}
        if action == "hub-token-set":
            token = body.get("token")
            if set(body) != {"token"} or not isinstance(token, str):
                raise PreservationError("invalid_control")
            self._open_check()
            # Checked with Hugging Face before it is kept; never echoed back.
            user = hub.whoami(token)
            hub.save_token(token)
            with self._lock:
                self._check()
                atomic_bytes(
                    self._root, "hub-token.json", identity_json({"user": user})
                )
            with self._token_lock:
                self._token_cache = (token,)
            return {"hub_token": user}
        if action == "hub-token-remove":
            if body:
                raise PreservationError("invalid_control")
            self._open_check()
            hub.delete_token()
            with self._lock:
                self._check()
                atomic_bytes(
                    self._root, "hub-token.json", identity_json({"user": None})
                )
            with self._token_lock:
                self._token_cache = (None,)
            return {"hub_token": None}
        if action == "held-refresh":
            if body:
                raise PreservationError("invalid_control")
            self._open_check()
            # Bounded discovery from the seed mirrors, expanding to the mirrors
            # they know, so community holdings are findable without sharing.
            started = time.monotonic()
            with contextlib.suppress(OSError, ValueError, http.client.HTTPException):
                self.community.directory.crawl(
                    load_seeds()[:4],
                    TransferPolicy(deadline_seconds=60, timeout=8),
                    max_documents=16,
                    expand=True,
                    control=OperationControl(),
                )
            # Computers that share over BitTorrent, maybe with no address:
            # their listings are read through the DHT and the swarm, which
            # shows this computer's address, so only with swarm downloads on.
            # Both phases share one budget, inside the window's own limit.
            left = self._refresh_seconds - (time.monotonic() - started)
            read = (
                self._read_listings(min(self._listing_seconds, left))
                if self.sovereign_swarm_enabled() and left > 5
                else 0
            )
            return {
                "mirrors": len(self.community.directory.read().mirrors),
                "listings": read,
            }
        if action == "held-search":
            query = body.get("query", "")
            if set(body) - {"query"} or not isinstance(query, str) or len(query) > 200:
                raise PreservationError("invalid_control")
            self._open_check()
            rows = self.community.directory.held_models(query, policy=self._held_policy)
            enriched: list[JsonValue] = []
            for row in rows:
                m_raw = row.get("mirror_count")
                c_raw = row.get("computers")
                enriched.append(
                    {
                        **row,
                        "scarcity": scarcity_info(
                            int(m_raw) if isinstance(m_raw, int) else 0,
                            int(c_raw) if isinstance(c_raw, int) else 0,
                        ),
                    }
                )
            return {
                "source": "mirrors",
                "results": enriched,
            }
        if action == "hub-search":
            query = body.get("query")
            if set(body) != {"query"} or not isinstance(query, str) or len(query) > 200:
                raise PreservationError("invalid_control")
            if not self.hub_search_enabled():
                raise PreservationError("hub_search_not_enabled")
            require_search_terms(query)
            self._open_check()
            return {
                "source": "huggingface",
                "results": [
                    item.view()  # pyright: ignore[reportReturnType]
                    for item in hub.search(query, token=self._hub_token())
                ],
            }
        if action == "hub-review":
            repository = body.get("repository")
            if body.get("discovery") is True:
                if set(body) != {"repository", "discovery"} or not isinstance(
                    repository, str
                ):
                    raise PreservationError("invalid_control")
                if not self.hub_search_enabled():
                    raise PreservationError("hub_search_not_enabled")
                self._open_check()
                # Background discovery only reads public file metadata. Leave
                # credentials, local deduplication and file selection to review.
                pinned = hub.snapshot(hub.repository_id(repository))
                return {
                    "repository": repository,
                    "revision": pinned.revision,
                    "variants": cast(JsonValue, pinned.variants()),
                    **self._dependency_summary(pinned),
                }
            if set(body) - {"repository", "revision", "variant"} or not isinstance(
                repository, str
            ):
                raise PreservationError("invalid_control")
            revision, variant = body.get("revision"), body.get("variant")
            if (revision is not None and not isinstance(revision, str)) or (
                variant is not None and not isinstance(variant, str)
            ):
                raise PreservationError("invalid_control")
            self._open_check()
            pinned = hub.snapshot(
                hub.repository_id(repository), revision, token=self._hub_token()
            )
            return cast(
                dict[str, JsonValue],
                {
                    **pinned.view(),
                    **self._dependency_summary(pinned),
                    "default_files": preferred_files(
                        pinned, pinned.default_selection(variant), self._hub_token()
                    ),
                    "dedup": self._dedup_preview(pinned.files),
                },
            )
        if action != "plan":
            return None
        if body.get("kind") == "receive" and body.get("origin") == "mirror":
            manifest = body.get("manifest")
            if (
                set(body) != {"kind", "origin", "manifest"}
                or not isinstance(manifest, str)
                or not re.fullmatch(r"[0-9a-f]{64}", manifest)
            ):
                raise PreservationError("invalid_control")
            self._open_check()
            return self._held_plan(manifest)
        if body.get("kind") == "receive" and body.get("origin") == "openface":
            key, source = body.get("selection_id"), body.get("expected_source")
            if (
                set(body) - {"prefer_indexed"}
                != {"kind", "origin", "selection_id", "expected_source"}
                or not isinstance(body.get("prefer_indexed", False), bool)
                or not isinstance(key, str)
                or not re.fullmatch(r"[a-f0-9]{64}", key)
                or not isinstance(source, str)
            ):
                raise PreservationError("invalid_control")
            self._open_check()
            return self._openface_plan(
                key, source, prefer_indexed=body.get("prefer_indexed") is True
            )
        if body.get("kind") == "receive" and body.get("origin") == "pirateface":
            if set(body) != {"kind", "origin", "repository", "files"}:
                raise PreservationError("invalid_control")
            repository, files = body["repository"], body["files"]
            if (
                not isinstance(repository, str)
                or not isinstance(files, list)
                or not files
                or len(files) > hub.MAX_FILES
                or not all(isinstance(item, str) for item in files)
            ):
                raise PreservationError("invalid_control")
            self._open_check()
            return self._pirate_plan(repository, cast(list[str], files))
        if body.get("kind") == "receive" and body.get("origin") == "hub":
            if set(body) - {"openface_ids", "openface_source"} != {
                "kind",
                "origin",
                "repository",
                "revision",
                "files",
            }:
                raise PreservationError("invalid_control")
            repository, revision, files = (
                body["repository"],
                body["revision"],
                body["files"],
            )
            if (
                not isinstance(repository, str)
                or not isinstance(revision, str)
                or not isinstance(files, list)
                or not files
                or len(files) > hub.MAX_FILES
                or not all(isinstance(item, str) for item in files)
            ):
                raise PreservationError("invalid_control")
            self._open_check()
            pinned = hub.snapshot(
                hub.repository_id(repository), revision, token=self._hub_token()
            )
            return self._hub_plan(
                pinned,
                cast(list[str], files),
                openface_ids=body.get("openface_ids"),
                openface_source=body.get("openface_source"),
            )
        if body.get("kind") == "receive" and set(body) == {
            "kind",
            "catalog_id",
            "card_id",
        }:
            # A listing without its own complete file list is saved from the
            # exact revision it pins, with the file list Hugging Face gives
            # for that commit. Nothing about the listing is removed or changed.
            with self._catalog_lock:
                card, proof = self.catalog.select(
                    str(body["catalog_id"]), str(body["card_id"])
                )
                bundle = card.artifact.bundle
                if card.card.get("image") or (
                    bundle is not None
                    and all(
                        (f.object_id or "").startswith("sha256:") for f in bundle.files
                    )
                ):
                    return None
                # Unsupported companion declarations are refused before any
                # request reaches Hugging Face.
                hub_listing_files(card)
                metadata = captured_card_metadata(proof, card)
                # This path retains no card, so the listing's own licence is
                # carried explicitly; only without one do the catalog and
                # registry licence file apply. Hub metadata is never preferred.
                licence = card_license(card.card) or self._registry_licence(
                    str(body["catalog_id"]), card, metadata
                )
            self._open_check()
            pinned = hub.snapshot(
                card.artifact.repository,
                card.artifact.revision,
                token=self._hub_token(),
            )
            return self._hub_plan(
                pinned,
                listing_selection(card, pinned),
                licence=licence,
                listing={
                    "catalog_id": str(body["catalog_id"]),
                    "card_id": card.card_id,
                    "name": card.alias,
                },
            )
        return None

    def _origin_check(self, manifest: PMFManifest | Manifest) -> str:
        """Compare every member's files with Hugging Face at its own revision.

        "matches" only when every member could be checked and all match;
        "differs" when any file is missing or different; otherwise
        "unconfirmed". Never a gate: the result is shown and recorded.
        """
        results: list[str] = []
        for member in manifest.members:
            if isinstance(member, ManifestMember):
                repository, revision = member.origin_repository, member.origin_revision
            else:
                origin = member.origin
                repository = origin.repository if origin is not None else None
                revision = origin.revision if origin is not None else None
            listed = {
                file.path: file.sha256
                for file in member.files
                if file.path != NOTICE_PATH
            }
            if not repository or not revision or not listed:
                results.append("unconfirmed")
                continue
            try:
                pinned = hub.snapshot(repository, revision, token=self._hub_token())
                exact = hub.exact_hashes(
                    pinned, listed, OperationControl(), token=self._hub_token()
                )
                results.append(
                    "matches"
                    if all(exact[path][1] == sha for path, sha in listed.items())
                    else "differs"
                )
            except PreservationError as error:
                results.append(
                    "differs"
                    if str(error) in {"hub_file_unknown", "hub_file_changed"}
                    else "unconfirmed"
                )
        if "differs" in results:
            return "differs"
        return "matches" if results and set(results) == {"matches"} else "unconfirmed"

    # Listings read per refresh, and the time they may take together; the
    # whole refresh (crawl, then listings) stays within the window's limit.
    _listings_per_refresh = 4
    _listing_seconds = 60.0
    _refresh_seconds = 80.0

    def _read_listings(self, seconds: float) -> int:
        """Read a few computers' listings that are due; return how many."""
        store = self.community.directory
        due = store.listings_to_read(self._listings_per_refresh)
        if not due:
            return 0
        try:
            reader = self._listing_reader()
        except (PreservationError, OSError, RuntimeError):
            return 0  # no BitTorrent component: listings stay unread
        read = 0
        deadline = time.monotonic() + seconds
        try:
            for card in due:
                left = deadline - time.monotonic()
                if left <= 0 or not self.sovereign_swarm_enabled():
                    break
                store.note_listing_tried(card)
                public = base64.b64decode(card.mirror_key.public_key)
                with contextlib.suppress(PreservationError, OSError, RuntimeError):
                    files = reader.read(public, seconds=min(left, 30))
                    if files is not None and store.keep_listing(card, files):
                        read += 1
        finally:
            reader.close()
        return read

    def _listing_reader(self) -> sovereign_listing.ListingReader:
        return sovereign_listing.ListingReader(self._data() / "listing-reads")

    def _held_plan(self, manifest_id: str) -> dict[str, JsonValue]:
        """Plan saving a copy that community mirrors keep, by its content address.

        The manifest's identity proves its file list; no signer is trusted.
        The origin it claims is checked against Hugging Face when possible,
        and the result is recorded with the copy rather than gating it.
        """
        holders = self.community.directory.holders(
            manifest_id, policy=self._held_policy
        )
        listed = self.community.directory.listed_manifest(manifest_id)
        try:
            if not holders:
                raise PreservationError("held_copy_unavailable")
            manifest, signers = fetch_held_manifest(
                manifest_id, holders, self._held_policy
            )
        except PreservationError:
            if listed is None:
                raise
            # No mirror answered (or none keeps it): computers sharing it
            # over BitTorrent do, and their listing carries its signed
            # manifest; its files come from swarms.
            if not self.sovereign_swarm_enabled():
                raise PreservationError("held_copy_needs_swarm") from None
            manifest, signers = read_held_manifest(manifest_id, listed)
            holders = []
        described = holding(manifest_id, manifest)
        repository, revision = described.origin_repository, described.origin_revision
        check = self._origin_check(manifest)
        hosts = sorted({urlsplit(address).hostname or address for address in holders})
        origin_text = (
            f"{repository}@{revision}" if repository and revision else "not stated"
        )
        kept_from = (
            f"Copy listed by community mirrors ({', '.join(hosts[:8])}). "
            if hosts
            else "Copy listed by computers sharing it over BitTorrent. "
        )
        decision = (
            kept_from
            + f"Claimed origin {origin_text}: "
            + {
                "matches": "matches Hugging Face.",
                "differs": "differs from Hugging Face.",
                "unconfirmed": "not confirmed (Hugging Face unavailable).",
            }[check]
            + f" Original signer {', '.join(signers[:4])}. "
            + (
                ""
                if check == "matches"
                else "Kept only after the owner acknowledged that its origin could "
                "not be confirmed. "
            )
            + "Explicit private preservation; no redistribution grant."
        )
        recipe, selected = held_recipe(manifest, decision)
        licence = described.licence
        # Only routes permitted at review can enter the plan. Re-read grants
        # before resolving an offer and again before any native transfer.
        swarm = held_routes(
            self.community.directory.torrents(manifest_id, policy=self._held_policy),
            {
                (file.object_id or "").removeprefix("sha256:")
                for file in selected.values()
            },
            repository,
            revision,
            sovereign=self.sovereign_swarm_enabled(),
            pirate_face=self.pirate_face_enabled("swarm"),
        )
        return self._plan(
            {
                "kind": "receive",
                "origin": "mirror",
                "name": recipe.name,
                "manifest": manifest_id,
                **swarm,
                "holders": cast(JsonValue, list(holders[:8])),
                "recipe": recipe.model_dump(mode="json"),
                "files": [
                    [repo, rev, path, file.size_bytes, file.object_id or ""]
                    for (repo, rev, path), file in sorted(selected.items())
                ],
                "details": {
                    "license": licence,
                    "origin_repository": repository,
                    "origin_revision": revision,
                    "origin_check": check,
                    "mirrors": cast(JsonValue, hosts[:8]),
                    # Computers whose listings keep it (over BitTorrent).
                    "computers": self.community.directory.listing_computers(
                        manifest_id
                    ),
                    "signers": cast(JsonValue, list(signers[:4])),
                    "file_list": "mirror",
                },
                "terms": terms_review(
                    member_terms(
                        recipe.members,
                        fallback=licence or "",
                        fallback_origin=(repository or "", revision or ""),
                    )
                ),
                "historical": False,
                "file_count": len(selected),
                "projector_included": any(
                    "mmproj" in path.lower() for (_r, _v, path) in selected
                ),
                "members": [member.origin_repository for member in recipe.members],
                "size_bytes": sum(file.size_bytes for file in selected.values()),
                "source": (
                    "community mirrors"
                    if holders
                    else "computers sharing it over BitTorrent"
                )
                + ", and huggingface.co while it still has the same files",
            },
            download=(recipe, selected),
        )

    def _hub_token_user(self) -> str | None:
        """The Hugging Face account a stored token belongs to, if any."""
        try:
            value = strict_json(read_metadata(self._root, "hub-token.json"))
        except (OSError, PreservationError):
            return None
        user = value.get("user") if isinstance(value, dict) else None
        return user if isinstance(user, str) else None

    def _hub_token(self) -> str | None:
        """The stored token, read from the keychain at most once.

        An unavailable keychain means downloads proceed without a token rather
        than fail; the person still sees their account under Source and privacy.
        """
        with self._token_lock:
            if self._token_cache is None:
                token = None
                if self._hub_token_user() is not None:
                    try:
                        token = hub.load_token()
                    except PreservationError:
                        token = None
                self._token_cache = (token,)
            return self._token_cache[0]

    def _open_check(self) -> None:
        with self._lock:
            self._check()
            if self._closing:
                raise PreservationError("sovereign_owner_closing")

    def _peer_offers(
        self, repository: str, revision: str, exact: dict[str, tuple[int, str]]
    ) -> dict[str, JsonValue]:
        """Find matching object torrents even for a previously unpackaged model."""
        result: dict[str, JsonValue] = {}
        if self.sovereign_swarm_enabled():
            with contextlib.suppress(OSError, ValueError):
                result.update(
                    held_routes(
                        self.community.directory.torrents(
                            None, policy=self._held_policy
                        ),
                        {sha for _, sha in exact.values()},
                        repository,
                        revision,
                        sovereign=True,
                        pirate_face=False,
                    )
                )
        if self.pirate_face_enabled("swarm"):
            with contextlib.suppress(OSError, ValueError):
                # A slow optional catalog must not hold up the original host.
                entry = pirateface_find.lookup(
                    repository, policy=TransferPolicy(timeout=3, deadline_seconds=5)
                )
                if (
                    entry is not None
                    and entry.repository == repository
                    and entry.revision in (None, revision)
                ):
                    result["swarm"] = {"infohash": entry.infohash}
        return result

    def _openface_plan(
        self, key: str, source: str, *, prefer_indexed: bool = False
    ) -> dict[str, JsonValue]:
        """Review one archive. A different upstream file is never substituted."""
        candidate = self.openface.for_download(key, source, time.monotonic() + 30)
        selected = candidate.selection
        repository, revision = selected.repository, selected.revision
        _, exact = checked_archive(candidate.entry, candidate.metainfo, selected)
        try:
            pinned = hub.snapshot(repository, revision, token=self._hub_token())
        except PreservationError as error:
            if str(error) not in {
                "hub_not_found",
                "hub_unavailable",
                "hub_rate_limited",
            }:
                raise
            pinned = None
        if pinned is not None:
            if pinned.gated:
                raise PreservationError("hub_access_required")
            if (pinned.repository, pinned.revision) != (
                repository,
                revision,
            ) or hub.exact_hashes(
                pinned, sorted(exact), OperationControl(), token=self._hub_token()
            ) != exact:
                raise PreservationError("openface_selection_differs")
        licence = pinned.licence if pinned else None
        evidence = (
            "Files matched the selected Hugging Face revision."
            if pinned
            else "The owner accepted that Hugging Face could not confirm this origin."
        )
        # Validate the entire source first. Only an ordinary model save can
        # select less than an exact archive, never an explicit archive request.
        alternate: dict[str, JsonValue] = {}
        if (
            prefer_indexed
            and pinned
            and not selected.subset
            and CONSOLIDATED in exact
            and CONSOLIDATED
            not in preferred_files(pinned, sorted(exact), self._hub_token())
        ):
            alternate["alternate_bytes"] = exact[CONSOLIDATED][0]
            exact = {path: fact for path, fact in exact.items() if path != CONSOLIDATED}
            evidence += " Indexed model files only. Excludes consolidated.safetensors."
        decision = (
            f"OpenFace selection {key}. Entry SHA-256 {digest(candidate.entry)}. "
            f"Torrent SHA-256 {digest(candidate.metainfo)}. {evidence} "
            "Explicit private preservation. No redistribution grant."
        )
        recipe, files = hub_recipe(
            repository,
            revision,
            exact,
            licence=licence,
            task=pinned.task if pinned else None,
            decision=decision,
        )
        routes = self._peer_offers(repository, revision, exact)
        if self._enabled("openface-swarm.json"):
            routes.update(
                openface_receive.offers(
                    self.openface, repository, revision, [key], source
                )
            )
        return self._plan(
            {
                "kind": "receive",
                "compiler_inventory": compiler_inventory(pinned),
                "origin": "openface",
                **alternate,
                "selection_id": key,
                "expected_source": source,
                "name": recipe.name,
                "repository": repository,
                "revision": revision,
                "recipe": recipe.model_dump(mode="json"),
                "files": [
                    [k[0], k[1], k[2], file.size_bytes, file.object_id]
                    for k, file in sorted(files.items())
                ],
                **routes,
                "entry_sha256": digest(candidate.entry),
                "metainfo_sha256": digest(candidate.metainfo),
                "origin_confirmed": pinned is not None,
                "details": {
                    "license": licence,
                    "origin_check": "matches" if pinned else "unconfirmed",
                    "file_list": "openface_model" if alternate else "openface",
                    "subset": selected.subset,
                    "part_index": selected.part_index,
                    "part_total": selected.part_total,
                },
                "terms": terms_review(
                    member_terms(
                        recipe.members,
                        fallback=licence or "",
                        fallback_origin=(repository, revision),
                    )
                ),
                "historical": False,
                "file_count": len(exact),
                "projector_included": any("mmproj" in path.lower() for path in exact),
                "members": [repository],
                "size_bytes": sum(size for size, _ in exact.values()),
                "source": "OpenFace archive",
            },
            download=(recipe, files),
        )

    def _hub_plan(
        self,
        pinned: hub.HubSnapshot,
        files: list[str],
        *,
        licence: str | None = None,
        listing: dict[str, str] | None = None,
        openface_ids: JsonValue = None,
        openface_source: JsonValue = None,
    ) -> dict[str, JsonValue]:
        selected = sorted(set(files))
        for path in selected:
            pinned.file(path)
        exact = hub.exact_hashes(
            pinned, selected, OperationControl(), token=self._hub_token()
        )
        licence = licence or pinned.licence
        recipe, selected_files = hub_recipe(
            pinned.repository,
            pinned.revision,
            exact,
            licence=licence,
            task=pinned.task,
        )
        size = sum(size for size, _ in exact.values())
        routes = (
            {}
            if pinned.gated
            else self._peer_offers(pinned.repository, pinned.revision, exact)
        )
        if not pinned.gated and self._enabled("openface-swarm.json"):
            routes.update(
                openface_receive.offers(
                    self.openface,
                    pinned.repository,
                    pinned.revision,
                    openface_ids,
                    openface_source,
                )
            )
        return self._plan(
            {
                "kind": "receive",
                "compiler_inventory": compiler_inventory(pinned),
                "origin": "hub",
                "origin_only": pinned.gated,
                **routes,
                "name": listing["name"] if listing else recipe.name,
                "repository": pinned.repository,
                "revision": pinned.revision,
                "files": {path: [size, sha] for path, (size, sha) in exact.items()},
                "recipe": recipe.model_dump(mode="json"),
                "listing": cast(JsonValue, listing),
                "details": {
                    "license": licence,
                    "task": pinned.task,
                    "library": pinned.library,
                    **self._dependency_summary(pinned),
                    "gated": pinned.gated,
                    "file_list": "huggingface",
                },
                "terms": terms_review(
                    member_terms(
                        recipe.members,
                        fallback=licence or "",
                        fallback_origin=(pinned.repository, pinned.revision),
                    )
                ),
                "historical": False,
                "file_count": len(exact),
                "projector_included": any("mmproj" in path.lower() for path in exact),
                "members": [pinned.repository],
                "size_bytes": size,
                "source": "huggingface.co and public HTTPS CDN redirects",
            },
            download=(recipe, selected_files),
        )

    def _record_copy(self, job: Job, copy: Copy) -> None:
        with self._lock:
            self._check()
            self._journal = self._journal.model_copy(
                update={"copies": (*self._journal.copies, copy)}
            )
            self._update(job, copy_id=copy.copy_id, state="succeeded")
            # A new backup joins the community mirror with no per-model step.
            if self.community.consented():
                self._community_refresh()
        # The verified copy is complete: its downloads and packed original in
        # the job's working folder are a redundant second copy.
        self._discard_work([job.job_id])

    def _openface_sharing(
        self, action: str, body: dict[str, JsonValue]
    ) -> dict[str, JsonValue]:
        """Serialize approvals with pool moves, policy changes and controller runs.

        Only approval needs the service lock. Drain the existing owner outside
        the UI lock so a Stop can still win. Recompute the complete decision
        after the drain and always release the worker, even on refusal.
        """

        def apply(*, preflight: bool = False) -> dict[str, JsonValue]:
            self._open_check()
            if self._move_thread is not None:
                raise PreservationError("library_moving")
            return openface_sharing_control(
                self.community,
                self.openface,
                self._journal.copies,
                action,
                body,
                epoch=self._openface_epoch,
                preflight=preflight,
            )

        with self._lock:
            if action == "stop-all":
                # Fence even an approval for a previously unshared copy
                # that is waiting for the controller to drain.
                self._openface_epoch = uuid.uuid4().hex
            if action != "approve":
                return apply()
            if self._openface_pause is not None:
                raise PreservationError("sharing_busy_try_again")
            # Refuse stale or malformed requests before disrupting service.
            apply(preflight=True)
            parked = self._openface_pause = threading.Event()
            if not self._community_thread or not self._community_thread.is_alive():
                parked.set()
            if self._community_control is not None:
                self._community_control.cancel()
            self._community_wake.set()
        try:
            if not parked.wait(15):
                raise PreservationError("sharing_busy_try_again")
            with self._lock:
                return apply()
        finally:
            with self._lock:
                self._openface_pause = None
                self._community_wake.set()
                if not self._closing and self.community.consented():
                    self._community_refresh()

    def _community_refresh(self) -> None:
        """Re-sync and restart the community mirror, starting it if needed."""
        with self._lock:
            if self._closing:
                return
            self._community_wake.set()
            if self._community_control is not None:
                self._community_control.cancel()
            if self._community_thread is None or not self._community_thread.is_alive():
                self._community_thread = threading.Thread(
                    target=self._community_loop,
                    name="sovereign-community",
                    daemon=True,
                )
                self._community_thread.start()
            if self._gossip_thread is None or not self._gossip_thread.is_alive():
                self._gossip_thread = threading.Thread(
                    target=self._gossip_loop, name="sovereign-gossip", daemon=True
                )
                self._gossip_thread.start()

    # Seconds before retrying a bucket sync that failed; doubles up to a round.
    _bucket_retry = 30.0

    def _gossip_loop(self) -> None:
        """Every 15 minutes while sharing: announce, find and check mirrors.

        A round whose bucket upload or withdrawal failed (other than at the
        owner's upload limit, which renews by itself) comes back sooner, backing
        off from ``_bucket_retry`` seconds, so one refused request does not keep
        a model off the bucket until the next discovery round.
        """
        retry = self._bucket_retry
        try:
            while not self._stopping.is_set() and self.community.consented():
                control = OperationControl()
                with self._lock:
                    if self._stopping.is_set():
                        return
                    held = self._community_hold
                if held:
                    # Announcing writes the pool's holdings; wait for its move.
                    self._gossip_parked.set()
                    self._gossip_wake.wait(5)
                    self._gossip_wake.clear()
                    continue
                self._gossip_parked.clear()
                with self._lock:
                    if self._stopping.is_set():
                        return
                    # Retained so shutdown can cancel a round in progress.
                    self._gossip_control = control
                try:
                    self.community.gossip(control)
                except (ValueError, OSError):
                    pass  # Discovery is best effort; serving never depends on it.
                finally:
                    with self._lock:
                        self._gossip_control = None
                # DHT entries expire after about half an hour; re-announce sooner.
                # A policy change wakes this worker at once, so opting out or
                # turning the DHT off takes effect immediately.
                delay = 900.0
                try:
                    bucket = self.community.bucket()
                except (ValueError, OSError):
                    bucket = None
                if (
                    bucket is not None
                    and bucket.last_error is not None
                    and bucket.last_error != "bucket_upload_limit_reached"
                ):
                    delay, retry = retry, min(retry * 2, 900.0)
                else:
                    retry = self._bucket_retry
                self._gossip_wake.wait(delay)
                self._gossip_wake.clear()
        finally:
            self.community.close_rendezvous()
            # Sharing was turned off: withdraw models from a connected bucket
            # too, so it stops offering them.
            self._bucket_withdrawal()

    def _bucket_selection_changed(
        self, before: frozenset[str], after: frozenset[str]
    ) -> None:
        """Bring a connected bucket up to date with what is served now.

        New models upload now rather than at the next discovery round, and a
        failed upload is retried once the mirror has applied changed settings
        such as upload limits. When a model stops being served, an upload in
        progress is cancelled so the withdrawal happens first, not after hours
        of uploading, and that model's upload is never finished.
        """
        bucket = self.community.bucket()
        if bucket is None:
            return
        if before - after:
            with self._lock:
                if self._gossip_control is not None:
                    self._gossip_control.cancel()
        if before != after or bucket.last_error is not None:
            self._gossip_wake.set()

    # Seconds before retrying a withdrawal the bucket refused; doubles.
    _withdraw_retry = 30.0

    def _bucket_withdrawal(self) -> None:
        """Start withdrawing from the bucket while sharing is off, if needed."""
        with self._lock:
            if self._closing or self.community.consented():
                return
            if self._withdraw_thread is not None and self._withdraw_thread.is_alive():
                return
            self._withdraw_thread = threading.Thread(
                target=self._withdraw_loop, name="sovereign-withdraw", daemon=True
            )
            self._withdraw_thread.start()

    def _withdraw_loop(self) -> None:
        """Retry until the bucket offers nothing, sharing resumes, or shutdown.

        Opting out must stop the bucket offering models even if it was briefly
        unreachable, and even across restarts, without renewed consent.
        """
        delay = self._withdraw_retry
        while not self._stopping.is_set() and not self.community.consented():
            state = self.community.bucket()
            if state is None or not (state.synced or state.pending):
                return
            control = OperationControl()
            with self._lock:
                if self._stopping.is_set():
                    return
                self._withdraw_control = control
            try:
                self.community.sync_bucket(control)
            except (ValueError, OSError):
                pass  # Recorded on the bucket state; retried below.
            finally:
                with self._lock:
                    self._withdraw_control = None
            state = self.community.bucket()
            if state is None or not (state.synced or state.pending):
                return
            self._stopping.wait(delay)
            delay = min(delay * 2, 900.0)

    def _community_loop(self) -> None:
        while True:
            control = OperationControl()
            copies: tuple[Copy, ...] = ()
            with self._lock:
                held = self._community_hold and not self._closing
            if held:
                # The pool is moving to the library folder. Serving has
                # returned (it drained before this loop came round), so the
                # move may copy the ledger; resume after.
                self._community_parked.set()
                self._community_wake.wait(5)
                self._community_wake.clear()
                continue
            self._community_parked.clear()
            with self._lock:
                self._community_wake.clear()
                stop = self._closing or not self.community.consented()
                pause = self._openface_pause
                if pause is not None:
                    pause.set()
                if stop or pause is not None:
                    self._community_control = None
                else:
                    self._community_control = control
                    copies = self._journal.copies
            if stop:
                # The controller has drained. Retry clearing a standing grant
                # that a concurrent upload reservation kept from clearing, unless
                # sharing has been turned back on meanwhile.
                for _attempt in range(10):
                    if self.community.consented() or self.community.revoke_grant():
                        break
                    time.sleep(0.5)
                with self._lock:
                    # A refresh that arrived while this worker was retiring saw
                    # it alive; keep serving instead of dropping that request.
                    if not self._closing and self.community.consented():
                        continue
                    self.community.last_error = None
                    self._community_thread = None
                return
            if pause is not None:
                self._community_wake.wait(5)
                continue
            try:
                before = self.community.held()
                self.community.sync(copies, control)
                after = self.community.held()
                self._bucket_selection_changed(before, after)
                if after and not before:
                    # The DHT announces only while something is served: the
                    # first served model starts a discovery round at once.
                    self._gossip_wake.set()
                if not self._community_wake.is_set():
                    self.community.last_error = None
                    try:
                        self.community.announce()
                    except (ValueError, OSError):
                        pass  # Serving does not depend on announcing.
                    self.community.serve(control)
            except OperationCancelled:
                continue
            except (ValueError, OSError) as error:
                code = str(error)
                self.community.last_error = (
                    code
                    if isinstance(error, PreservationError)
                    and code
                    in {
                        "community_nothing_to_share",
                        "insufficient_space",
                        "library_storage_unavailable",
                        "sharing_address_required",
                        "community_address_invalid",
                        "community_address_required",
                    }
                    else failure_code(error)
                )
                # Retry after a quiet interval, or as soon as anything changes.
                self._community_wake.wait(300)

    def _import(
        self, job: Job, plan: dict[str, JsonValue], control: OperationControl
    ) -> None:
        destination = self._data() / "copies" / job.job_id
        with directory(destination.parent, create=True):
            pass
        trust = TrustProfile.model_validate_json(identity_json(plan["trust"]))
        uploaded = self._uploads(str(plan["upload_id"])) / str(plan["upload_id"])
        envelope = read_kit_envelope(uploaded)
        if digest(envelope) != plan["envelope_sha256"]:
            raise PreservationError("selected_kit_envelope_changed")
        inspection = inspect_kit(uploaded)
        from ..pmf_models import PMFManifest

        if isinstance(inspection.manifest, Manifest):
            work = self._work(job.job_id)
            with directory(work, create=True):
                pass
            original = work / "original"
            import_kit(
                uploaded,
                original,
                trust=trust,
                expected_manifest_id=str(plan["manifest_id"]),
                expected_envelope=envelope,
                control=control.fork(),
            )
            owner_trust = self._capture_trust()
            conversion = import_preservation(
                original,
                inspection.manifest_id,
                trust,
                destination,
                (load_key(self.home / "capture-key.pem", None),),
                source_key_candidates=trust,
                control=control.fork(),
            )
            manifest_id, copy_trust = conversion.output_identity, owner_trust
        else:
            import_kit(
                uploaded,
                destination,
                trust=trust,
                expected_manifest_id=str(plan["manifest_id"]),
                expected_envelope=envelope,
                control=control.fork(),
            )
            manifest_id, copy_trust = inspection.manifest_id, trust
        manifest = verify_archive(
            destination, manifest_id, copy_trust, control=control.fork()
        )
        if not isinstance(manifest, PMFManifest):
            raise PreservationError("pmf_capture_required")
        self._record_copy(
            job,
            Copy(
                copy_id=job.job_id,
                manifest_id=manifest_id,
                name=manifest.name,
                size_bytes=manifest.total_bytes,
                member_count=len(manifest.members),
                trust=copy_trust,
            ),
        )

    def open_kit(self, job_id: str) -> BinaryIO:
        """Open an exact successful kit export; callers never supply a path."""
        with self._lock:
            self._check()
            job = self._job(job_id)
            if job.kind != "kit_export" or job.state != "succeeded":
                raise PreservationError("kit_not_ready")
            descriptor = safefs.open_path(
                self.library.find("kits/" + job_id + ".foxkit"),
                os.O_RDONLY | safefs.NONBLOCK,
            )
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                os.close(descriptor)
                raise PreservationError("kit_not_ready")
            return os.fdopen(descriptor, "rb")

    def publication_review(self, plan_id: str) -> bytes:
        """Return only a hash-bound public descriptor and decoded original cards."""
        with self._lock:
            self._check()
            if re.fullmatch(r"[0-9a-f]{64}", plan_id) is None:
                raise PreservationError("invalid_control")
            plan = strict_json(read_metadata(self._root, "plans/" + plan_id + ".json"))
            if (
                not isinstance(plan, dict)
                or digest(identity_json(plan)) != plan_id
                or plan.get("kind") != "publish"
            ):
                raise PreservationError("plan_changed")
            document = self.sharing.preview(plan)
            if digest(document) != plan["public_review_sha256"]:
                raise PreservationError("public_copy_review_changed")
            return document

    def bucket_handoff(self, manifest_id: str) -> bytes:
        """Return the one-file handoff for one model the connected bucket serves.

        Public metadata only: the signed manifest, the public trust profile of
        its signing key and the bucket's public address. Never a bucket key.
        """
        with self._lock:
            self._check()
            return self.community.bucket_handoff(manifest_id)

    def _handoff_ready(self, job: Job) -> bool:
        if (
            job.job_id not in self._sharing_files
            or job.kind != "share"
            or job.state != "running"
        ):
            return False
        try:
            plan = strict_json(
                read_metadata(self._root, "plans/" + job.plan_id + ".json")
            )
            if not isinstance(plan, dict) or digest(identity_json(plan)) != job.plan_id:
                return False
            self.sharing.require_session(plan)
            return True
        except (ValueError, OSError):
            return False

    def open_handoff(self, job_id: str) -> BinaryIO:
        """Read one current explicit sharing session's verified metadata file."""
        with self._lock:
            self._check()
            job = self._job(job_id)
            observed = self._sharing_observations.get(job_id)
            if (
                job.kind != "share"
                or job.state != "running"
                or observed is None
                or not observed.running
                or not self._handoff_ready(job)
            ):
                raise PreservationError("sharing_not_ready")
            descriptor = safefs.open_path(
                self.home / "sharing/handoffs" / (job_id + ".foxhandoff"),
                os.O_RDONLY | safefs.NONBLOCK,
            )
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                os.close(descriptor)
                raise PreservationError("sharing_not_ready")
            stream = os.fdopen(descriptor, "rb")
            try:
                from ..models import MAX_METADATA_BYTES

                data = stream.read(MAX_METADATA_BYTES + 1)
                if (
                    len(data) > MAX_METADATA_BYTES
                    or digest(data) != self._sharing_files[job_id]
                ):
                    raise PreservationError("sharing_not_ready")
                stream.seek(0)
                return stream
            except BaseException:
                stream.close()
                raise

    def restored_directory(self, job_id: str) -> Path:
        """Resolve only a successful own-job restore, for an explicit reveal action."""
        with self._lock:
            self._check()
            job = self._job(job_id)
            if job.kind != "restore" or job.state != "succeeded":
                raise PreservationError("restore_not_ready")
            output = self.library.find("restored/" + job_id)
            with directory(output):
                pass
            return output

    def artifact_directory(self, job_id: str) -> Path:
        """Resolve an own completed restore, backup, or export folder."""
        with self._lock:
            self._check()
            job = self._job(job_id)
            if job.kind == "portable_export":
                if job.state != "succeeded" or not job.output:
                    raise PreservationError("reveal_unavailable")
                target = Path(job.output)
                with directory(target):
                    pass
                return target
            if job.kind == "car_export":
                if job.state != "succeeded" or not job.output:
                    raise PreservationError("reveal_unavailable")
                parent = Path(job.output).parent
                with directory(parent):
                    pass
                return parent
            if job.kind != "backup":
                return self.restored_directory(job_id)
            if job.state != "succeeded":
                raise PreservationError("backup_not_ready")
            plan = strict_json(
                read_metadata(self._root, "plans/" + job.plan_id + ".json")
            )
            if not isinstance(plan, dict) or digest(identity_json(plan)) != job.plan_id:
                raise PreservationError("plan_changed")
        return self.backups.folder(plan)
