"""Descriptor-relative filesystem operations and verified immutable publication."""

from __future__ import annotations

import errno
import hashlib
import os
import shutil
import stat
import uuid
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

from . import safefs
from .models import (
    MAX_METADATA_BYTES,
    FileIdentity,
    Manifest,
    ManifestMember,
    PreservationError,
    Recipe,
    SourceFile,
    TrustProfile,
    canonical_path,
)
from .operations import OperationControl, OperationError, OperationPlan, RequestChanged
from .signing import (
    Envelope,
    SigningKey,
    canonical_bytes,
    decode_base64,
    digest,
    encode_record,
    public_record,
    sign_manifest,
    strict_json,
    verify_manifest,
)

CHUNK_SIZE = 1024 * 1024


def object_path(sha256: str) -> str:
    """Map a validated content digest to its portable mirror path."""
    _require_digest(sha256)
    return "objects/sha256/" + sha256


def manifest_path(manifest_id: str) -> str:
    """Map an exact manifest identity to its standard DSSE envelope path."""
    _require_digest(manifest_id)
    return "manifests/" + manifest_id + ".json"


def _require_digest(value: str) -> None:
    if len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
        raise PreservationError("expected a complete lowercase SHA-256 identity")


@contextmanager
def directory(path: Path, *, create: bool = False) -> Generator[int]:
    """Pin an explicitly selected directory; nested paths never follow symlinks."""
    if create:
        safefs.make_dir(path, parents=True, exist_ok=True)
    descriptor = safefs.open_dir(path)
    try:
        yield descriptor
    finally:
        os.close(descriptor)


@contextmanager
def parent_directory(
    root: int, path: str, *, create: bool = False
) -> Generator[tuple[int, str]]:
    """Walk canonical path components through pinned non-symlink directory handles."""
    parts = canonical_path(path).split("/")
    descriptor = os.dup(root)
    try:
        for part in parts[:-1]:
            if create:
                try:
                    safefs.mkdir_at(descriptor, part)
                    os.fsync(descriptor)
                except FileExistsError:
                    pass
            child = safefs.open_dir_at(descriptor, part)
            os.close(descriptor)
            descriptor = child
        yield descriptor, parts[-1]
    finally:
        os.close(descriptor)


@contextmanager
def open_file(root: int, path: str, *, write: bool = False) -> Generator[BinaryIO]:
    """Open only a regular file under a pinned root, rejecting every symlink."""
    with parent_directory(root, path, create=write) as (parent, name):
        flags = safefs.NONBLOCK | (os.O_RDWR | os.O_CREAT if write else os.O_RDONLY)
        descriptor = safefs.open_at(parent, name, flags)
        try:
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                raise PreservationError("only regular files can be preserved")
            stream = os.fdopen(descriptor, "r+b" if write else "rb")
        except BaseException:
            os.close(descriptor)
            raise
        with stream:
            yield stream
            if write:
                stream.flush()
                os.fsync(stream.fileno())
                os.fsync(parent)


class WriterBusy(PreservationError):
    """Another writer holds the destination lock. No transaction has started."""


@contextmanager
def writer_lock(root: int) -> Generator[None]:
    """Fence concurrent writers; kernel releases the lock after a process crash."""
    with open_file(root, ".write.lock", write=True) as stream:
        try:
            safefs.lock(stream.fileno())
        except BlockingIOError as error:
            raise WriterBusy("another writer owns this destination") from error
        try:
            yield
        finally:
            safefs.unlock(stream.fileno())


def publish_envelope(
    root: int,
    manifest_id: str,
    envelope: bytes,
    *,
    local_signers: frozenset[str] = frozenset(),
) -> None:
    """Publish an authenticated envelope without discarding other signers.

    When the store already holds a parseable envelope for the identical payload,
    its signatures are retained after the new ones, so a re-signed capture or a
    fetch under a different trust profile cannot strip another holder's
    signatures. Unverifiable extra signatures are ignored by every verifier.
    Only the local signing operation can replace its own randomized signatures.
    Never let an unverified key ID in a fetch displace an existing signature.
    Anything unparseable, oversized or for a different payload is replaced.
    """
    path = manifest_path(manifest_id)
    try:
        with open_file(root, path) as stream:
            existing = stream.read(MAX_METADATA_BYTES + 1)
        retained = Envelope.model_validate_json(canonical_bytes(strict_json(existing)))
    except (OSError, ValueError):
        retained = None
    if retained is not None:
        incoming = Envelope.model_validate_json(canonical_bytes(strict_json(envelope)))
        try:
            # DSSE allows standard or URL-safe base64: compare the signed bytes.
            same = retained.payloadType == incoming.payloadType and decode_base64(
                retained.payload
            ) == decode_base64(incoming.payload)
        except ValueError:
            same = False
        if same:
            signatures = list(incoming.signatures)
            signatures.extend(
                item
                for item in retained.signatures
                if item not in signatures and item.keyid not in local_signers
            )
            if len(signatures) > 32:
                raise PreservationError(
                    "retaining archive signatures exceeds signature limit"
                )
            envelope = encode_record(
                incoming.model_copy(update={"signatures": tuple(signatures)})
            )
            if len(envelope) > MAX_METADATA_BYTES:
                raise PreservationError(
                    "retaining archive signatures exceeds metadata limit"
                )
    atomic_bytes(root, path, envelope)


def atomic_bytes(root: int, path: str, data: bytes) -> None:
    """Durably publish exact bytes by same-directory replacement after fsync."""
    with parent_directory(root, path, create=True) as (parent, name):
        temporary = ".pending-" + uuid.uuid4().hex
        descriptor = safefs.open_at(
            parent, temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL
        )
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            safefs.replace_at(parent, temporary, parent, name)
            os.fsync(parent)
        finally:
            try:
                safefs.unlink_at(parent, temporary)
            except FileNotFoundError:
                pass


def read_metadata(root: int, path: str) -> bytes:
    """Read bounded regular metadata without trusting its reported file size."""
    with open_file(root, path) as stream:
        data = stream.read(MAX_METADATA_BYTES + 1)
    if len(data) > MAX_METADATA_BYTES:
        raise PreservationError("metadata size exceeds limit")
    return data


def file_identity(
    root: int,
    path: str,
    expected_size: int | None = None,
    *,
    control: OperationControl | None = None,
) -> FileIdentity:
    """Hash a stable source snapshot and reject mutation during the read.

    Creating or removing another hardlink to an immutable store object changes
    only its link count and change time (ctime; NTFS ChangeTime). When that is
    the only change, the whole file is hashed again (a few times at most) until
    one complete read is stable, so a concurrent link never fails verification
    while any change to size, mtime or identity still refuses.
    """
    for attempt in range(4):
        if control is not None:
            control.checkpoint()
        with open_file(root, path) as stream:
            before = os.fstat(stream.fileno())
            changed_before = safefs.change_time(stream.fileno())
            if expected_size is not None and before.st_size != expected_size:
                raise PreservationError("file length differs from signed size")
            hasher = hashlib.sha256()
            size = 0
            while chunk := stream.read(min(CHUNK_SIZE, before.st_size + 1 - size)):
                hasher.update(chunk)
                size += len(chunk)
                if control is not None:
                    control.advance(hashed=len(chunk))
            after = os.fstat(stream.fileno())
            changed_after = safefs.change_time(stream.fileno())
        content = (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
        if (
            content
            != (
                after.st_dev,
                after.st_ino,
                after.st_size,
                after.st_mtime_ns,
            )
            or size != before.st_size
        ):
            break
        if changed_before == changed_after:
            return FileIdentity(path=path, size=size, sha256=hasher.hexdigest())
        if before.st_nlink == after.st_nlink or attempt == 3:
            break
        # Only the link count and ctime moved: a hardlink came or went. Reread.
    raise PreservationError("source file changed while being captured")


def verify_object(
    root: int, file: FileIdentity, *, control: OperationControl | None = None
) -> None:
    """Verify actual bytes, including length, before a complete-generation claim."""
    observed = file_identity(root, object_path(file.sha256), file.size, control=control)
    if observed.size != file.size or observed.sha256 != file.sha256:
        raise PreservationError("stored object failed integrity verification")


def unique_objects(manifest: Manifest) -> tuple[FileIdentity, ...]:
    """Deduplicate content while rejecting conflicting signed size declarations."""
    files: dict[str, FileIdentity] = {}
    for member in manifest.members:
        for file in member.files:
            previous = files.get(file.sha256)
            if previous is not None and previous.size != file.size:
                raise PreservationError("conflicting sizes for one content identity")
            files[file.sha256] = file
    return tuple(files.values())


def observe_objects(
    root: int,
    files: tuple[FileIdentity, ...],
    control: OperationControl,
    *,
    include_partials: bool = False,
) -> tuple[tuple[FileIdentity, ...], int, int]:
    """Read missing objects, verified reuse bytes and unverified partial bytes.

    The caller pins the root. This observation creates no files or locks and
    cannot reserve capacity or prove that a partial prefix is correct.
    """
    control.phase("checking")
    missing: list[FileIdentity] = []
    reused = 0
    partial = 0
    for file in files:
        try:
            verify_object(root, file, control=control)
        except OperationError:
            raise
        except (FileNotFoundError, PreservationError):
            missing.append(file)
            if include_partials:
                try:
                    with open_file(root, ".partial/" + file.sha256) as stream:
                        partial += min(os.fstat(stream.fileno()).st_size, file.size)
                except FileNotFoundError:
                    pass
        else:
            reused += file.size
            control.advance(reused=file.size)
    return tuple(missing), reused, partial


def plan_pack(
    recipe: Recipe,
    sources: dict[str, Path],
    destination: Path,
    *,
    control: OperationControl | None = None,
) -> OperationPlan:
    """Hash sources and observe reuse without signing or writing a store."""
    with (control or OperationControl()).operation("plan_pack") as active:
        for source in sources.values():
            if destination.resolve().is_relative_to(source.resolve()):
                raise PreservationError(
                    "destination must not be inside a captured source"
                )
        manifest = _capture_manifest(recipe, sources, active)
        files = unique_objects(manifest)
        reused = 0
        if destination.exists() or destination.is_symlink():
            with directory(destination) as root:
                _missing, reused, _partial = observe_objects(root, files, active)
        identity = digest(encode_record(manifest))
        request = digest(
            canonical_bytes(
                {
                    "operation": "pack",
                    "manifest": identity,
                    "sources": {
                        name: str(path.resolve()) for name, path in sources.items()
                    },
                    "destination": str(destination.resolve()),
                }
            )
        )
        unique = sum(file.size for file in files)
        return OperationPlan(
            operation="pack",
            manifest_id=identity,
            request_digest=request,
            logical_bytes=manifest.total_bytes,
            unique_bytes=unique,
            reused_bytes=reused,
            partial_bytes=0,
            additional_bytes=unique - reused,
            metadata_bytes=len(encode_record(manifest)),
            reserve_bytes=16 * CHUNK_SIZE,
        )


def plan_restore(
    store: Path,
    manifest_id: str,
    trust: TrustProfile,
    destination: Path,
    *,
    control: OperationControl | None = None,
) -> OperationPlan:
    """Verify a source and report copy space without creating an output tree."""
    with (control or OperationControl()).operation("plan_restore") as active:
        if destination.exists() or destination.is_symlink():
            raise PreservationError("restore destination already exists")
        manifest = verify_store_contents(store, manifest_id, trust, active)
        with directory(store) as root:
            metadata = read_metadata(root, manifest_path(manifest_id))
        request = digest(
            canonical_bytes(
                {
                    "operation": "restore",
                    "manifest": manifest_id,
                    "trust": trust.model_dump(mode="json"),
                    "source": str(store.resolve()),
                    "destination": str(destination.resolve()),
                }
            )
        )
        return OperationPlan(
            operation="restore",
            manifest_id=manifest_id,
            request_digest=request,
            logical_bytes=manifest.total_bytes,
            unique_bytes=sum(file.size for file in unique_objects(manifest)),
            reused_bytes=0,
            partial_bytes=0,
            additional_bytes=manifest.total_bytes,
            metadata_bytes=len(metadata),
            reserve_bytes=16 * CHUNK_SIZE,
        )


def copy_exact(
    origin: BinaryIO,
    output: BinaryIO,
    count: int,
    *,
    control: OperationControl | None = None,
) -> None:
    """Copy exactly the declared size, rejecting truncated or growing files."""
    remaining = count
    if control is not None:
        control.checkpoint()
    while remaining:
        chunk = origin.read(min(CHUNK_SIZE, remaining))
        if not chunk:
            raise PreservationError("source ended before the declared length")
        output.write(chunk)
        remaining -= len(chunk)
        if control is not None:
            control.advance(copied=len(chunk))
    if origin.read(1):
        raise PreservationError("source exceeds the declared length")


def materialize_object(
    source: int,
    source_path: str,
    target: int,
    relative: str,
    size: int,
    *,
    control: OperationControl | None = None,
) -> bool:
    """Materialize an object into ``target/relative`` using CoW cloning when supported.

    Tries an isolated copy-on-write clone (APFS ``fclonefileat`` on macOS,
    ``FICLONE`` on Linux Btrfs/XFS) so restoring onto the same volume uses no
    extra disk blocks while keeping the restored file fully isolated from the
    store. Falls back to an exact byte copy whenever cloning is unsupported or
    across filesystems. Returns True if cloned, False if copied.
    """
    if control is not None:
        control.checkpoint()
    with open_file(source, source_path) as origin:
        with parent_directory(target, relative, create=True) as (parent, name):
            if safefs.clone_file_at(origin.fileno(), parent, name):
                os.fsync(parent)
                if control is not None:
                    control.advance(copied=size)
                return True
        with open_file(target, relative, write=True) as output:
            copy_exact(origin, output, size, control=control)
            output.flush()
            os.fsync(output.fileno())
    return False


def copy_verified_object(
    source: int,
    source_path: str,
    target: int,
    file: FileIdentity,
    control: OperationControl,
    *,
    verify_reused_source: bool = False,
    link: bool = False,
    move: bool = False,
    clone: bool = False,
) -> None:
    """Copy a checked object; optionally verify each input even when deduplicated.

    A content-store caller can reuse an authenticated target object. A capture
    caller promising that every supplied local path matches must additionally
    request source verification on that reuse path.

    ``link`` is only for copies between content stores, whose objects are never
    modified in place: the target then shares the source's immutable object on
    the same filesystem instead of duplicating its bytes. The linked object is
    still hashed before and after publication, and any filesystem that cannot
    link falls back to an ordinary copy. Never link a user's own source files.

    ``move`` is only for a caller's own scratch input that is discarded
    afterwards (a save's downloaded files, or its temporary preservation
    store): on the same filesystem the input is renamed into place, so nothing
    is written or hashed here, and the caller must hash every object before it
    publishes anything that names them. Across filesystems it falls back to an
    ordinary checked copy. Never move a user's own source files.

    ``clone`` attempts an isolated copy-on-write clone (APFS ``fclonefileat``
    on macOS, ``FICLONE`` on Linux Btrfs/XFS) into pending work before falling
    back to an ordinary copy. The clone gets a distinct inode and is still
    hashed before and after publication.
    """
    control.phase("checking")
    try:
        verify_object(target, file, control=control)
    except OperationError:
        raise
    except (FileNotFoundError, PreservationError):
        pass
    else:
        if verify_reused_source:
            observed = file_identity(source, source_path, file.size, control=control)
            if observed.sha256 != file.sha256:
                raise PreservationError(
                    "deduplicated source failed integrity verification"
                )
        control.advance(reused=file.size)
        return
    # Verified content needs no copy; missing or corrupt content needs a full
    # temporary replacement while any old object remains in place.
    pending = ".pending/" + uuid.uuid4().hex
    try:
        # The link/clone is created inside the cleanup-protected region, so a
        # cancellation at any later checkpoint never leaves it behind.
        moved = move and _move_object(source, source_path, target, pending, file)
        linked = (
            not moved and link and _link_object(source, source_path, target, pending)
        )
        cloned = (
            not moved
            and not linked
            and clone
            and _clone_object(source, source_path, target, pending)
        )
        placed = moved or linked or cloned
        if cloned and safefs.free_bytes(target) < 16 * CHUNK_SIZE:
            raise PreservationError("destination has insufficient free space")
        if not placed and safefs.free_bytes(target) < file.size + 16 * CHUNK_SIZE:
            raise PreservationError("destination has insufficient free space")
        control.phase("copying")
        if not placed:
            with (
                open_file(source, source_path) as origin,
                open_file(target, pending, write=True) as output,
            ):
                copy_exact(origin, output, file.size, control=control)
        elif cloned:
            control.advance(copied=file.size)
        control.phase("checking")
        if not moved:
            observed = file_identity(target, pending, control=control)
            if (observed.size, observed.sha256) != (file.size, file.sha256):
                raise PreservationError("source changed between inventory and copy")
        with parent_directory(target, pending) as (pending_parent, pending_name):
            with parent_directory(target, object_path(file.sha256), create=True) as (
                parent,
                name,
            ):
                control.checkpoint()
                safefs.replace_at(pending_parent, pending_name, parent, name)
                os.fsync(parent)
        if not moved:
            verify_object(target, file, control=control)
    finally:
        try:
            with parent_directory(target, pending) as (parent, name):
                safefs.unlink_at(parent, name)
                os.fsync(parent)
        except FileNotFoundError:
            pass


def _move_object(
    source: int, source_path: str, target: int, pending: str, file: FileIdentity
) -> bool:
    """Rename scratch input into pending work, or report False (another drive).

    Only a regular file of the declared size is taken; its bytes are hashed by
    the caller before anything naming them is published.
    """
    try:
        with (
            parent_directory(source, source_path) as (source_parent, source_name),
            parent_directory(target, pending, create=True) as (parent, name),
        ):
            info = safefs.stat_at(source_parent, source_name)
            if not stat.S_ISREG(info.st_mode) or info.st_size != file.size:
                raise PreservationError("file length differs from signed size")
            safefs.rename_at(source_parent, source_name, parent, name)
            # Its data must be durable before anything naming it is published,
            # as a copy's is (the scratch writer may never have synced it).
            safefs.sync_at(parent, name)
            os.fsync(parent)
            os.fsync(source_parent)
            return True
    except PreservationError:
        raise
    except OSError as error:
        if error.errno == errno.EXDEV:
            return False
        raise


def _link_object(source: int, source_path: str, target: int, pending: str) -> bool:
    """Hardlink an immutable store object into pending work, or report False."""
    try:
        with (
            parent_directory(source, source_path) as (source_parent, source_name),
            parent_directory(target, pending, create=True) as (parent, name),
        ):
            safefs.link_at(source_parent, source_name, parent, name)
            return True
    except OSError:
        return False


def _clone_object(source: int, source_path: str, target: int, pending: str) -> bool:
    """Create an isolated CoW clone into pending work, or report False."""
    try:
        with open_file(source, source_path) as origin:
            with parent_directory(target, pending, create=True) as (parent, name):
                if safefs.clone_file_at(origin.fileno(), parent, name):
                    os.fsync(parent)
                    return True
    except OSError:
        return False
    return False


def pack(
    recipe: Recipe,
    sources: dict[str, Path],
    destination: Path,
    keys: tuple[SigningKey, ...],
    *,
    control: OperationControl | None = None,
    expected_manifest_id: str | None = None,
    consume: bool = False,
    clone: bool = False,
) -> str:
    """Capture selected complete members and publish the signed manifest last.

    ``consume`` is for the caller's own scratch files (a save's downloads,
    discarded afterwards): every selected file must carry its expected SHA-256,
    which the manifest takes after checking the file's size, and the files are
    moved into the store instead of copied. Every stored object is still
    hashed before the manifest is published.

    ``clone`` attempts isolated copy-on-write cloning (distinct inode, zero
    extra disk blocks on APFS/Btrfs/XFS) before falling back to a regular copy.
    """
    with (control or OperationControl()).operation("pack") as active:
        manifest = _capture_manifest(recipe, sources, active, declared=consume)
        manifest_id = digest(encode_record(manifest))
        if expected_manifest_id is not None and expected_manifest_id != manifest_id:
            raise RequestChanged("source differs from the planned manifest")
        for source in sources.values():
            if destination.resolve().is_relative_to(source.resolve()):
                raise PreservationError(
                    "destination must not be inside a captured source"
                )
        envelope = encode_record(sign_manifest(manifest, keys))
        if len(envelope) > MAX_METADATA_BYTES:
            raise PreservationError("signed envelope exceeds metadata size limit")
        active.checkpoint()
        with directory(destination, create=True) as target, writer_lock(target):
            _stage_objects(
                manifest, sources, target, active, consume=consume, clone=clone
            )
            active.phase("publishing")
            publish_envelope(
                target,
                manifest_id,
                envelope,
                local_signers=frozenset(public_record(key).key_id for key in keys),
            )
            active.mark_committed()
        return manifest_id


def stage_download(
    recipe: Recipe, sources: dict[str, Path], target: int, control: OperationControl
) -> Manifest:
    """Move private downloads to an unpublished tree and verify its stored bytes."""
    manifest = _capture_manifest(recipe, sources, control, declared=True)
    _stage_objects(manifest, sources, target, control, consume=True, clone=False)
    return manifest


def _stage_objects(
    manifest: Manifest,
    sources: dict[str, Path],
    target: int,
    active: OperationControl,
    *,
    consume: bool,
    clone: bool,
) -> None:
    for member in manifest.members:
        with directory(sources[member.member_id]) as source:
            for file in member.files:
                copy_verified_object(
                    source,
                    file.path,
                    target,
                    file,
                    active,
                    move=consume,
                    clone=clone,
                )
    active.phase("checking")
    for file in unique_objects(manifest):
        verify_object(target, file, control=active)


def _capture_manifest(
    recipe: Recipe,
    sources: dict[str, Path],
    control: OperationControl,
    *,
    declared: bool = False,
) -> Manifest:
    control.phase("inventory")
    if set(sources) != {member.member_id for member in recipe.members}:
        raise PreservationError("provide exactly one directory per member")
    members: list[ManifestMember] = []
    for member in recipe.members:
        identities: list[FileIdentity] = []
        with directory(sources[member.member_id]) as source:
            for selected in member.files:
                if declared:
                    # The caller hashed these bytes as it wrote them; the
                    # stored objects are hashed again before publication.
                    identity = _declared_identity(source, selected.path, selected)
                    identities.append(identity)
                    continue
                identity = file_identity(source, selected.path, control=control)
                if (
                    selected.expected_sha256 is not None
                    and identity.sha256 != selected.expected_sha256
                ):
                    raise PreservationError("source does not match its expected hash")
                identities.append(identity)
        metadata = member.model_dump(exclude={"files"})
        members.append(ManifestMember(**metadata, files=tuple(identities)))
    metadata = recipe.model_dump(exclude={"members"})
    return Manifest(**metadata, members=tuple(members))


def _declared_identity(root: int, path: str, selected: SourceFile) -> FileIdentity:
    """A selected file's identity from its expected hash and actual size."""
    if selected.expected_sha256 is None:
        raise PreservationError("moving captured files requires their expected hashes")
    with open_file(root, path) as stream:
        size = os.fstat(stream.fileno()).st_size
    return FileIdentity(path=path, size=size, sha256=selected.expected_sha256)


def verify_store(
    destination: Path,
    manifest_id: str,
    trust: TrustProfile,
    *,
    control: OperationControl | None = None,
) -> Manifest:
    """Verify the selected signed generation and every actual required object."""
    with (control or OperationControl()).operation("verify") as active:
        return verify_store_contents(destination, manifest_id, trust, active)


def verify_store_contents(
    destination: Path, manifest_id: str, trust: TrustProfile, control: OperationControl
) -> Manifest:
    """Verify inside a caller-owned operation without opening another invocation."""
    control.phase("checking")
    with directory(destination) as root:
        manifest = verify_manifest(
            read_metadata(root, manifest_path(manifest_id)), trust, manifest_id
        )
        for file in unique_objects(manifest):
            verify_object(root, file, control=control)
    return manifest


def restore(
    store: Path,
    manifest_id: str,
    trust: TrustProfile,
    destination: Path,
    *,
    control: OperationControl | None = None,
) -> Manifest:
    """Materialize a verified member layout into a new directory; never overwrite."""
    with (control or OperationControl()).operation("restore") as active:
        return _restore(store, manifest_id, trust, destination, active)


def _restore(
    store: Path,
    manifest_id: str,
    trust: TrustProfile,
    destination: Path,
    control: OperationControl,
) -> Manifest:
    if destination.exists() or destination.is_symlink():
        raise PreservationError("restore destination already exists")
    parent = destination.parent
    pending = parent / (".restore-" + uuid.uuid4().hex)
    manifest = verify_store_contents(store, manifest_id, trust, control)
    control.phase("copying")
    parent.mkdir(parents=True, exist_ok=True)
    safefs.make_dir(pending)
    try:
        with directory(store) as source, directory(pending) as target:
            for member in manifest.members:
                for file in member.files:
                    relative = "members/" + member.member_id + "/" + file.path
                    materialize_object(
                        source,
                        object_path(file.sha256),
                        target,
                        relative,
                        file.size,
                        control=control,
                    )
                    copied = file_identity(target, relative, control=control)
                    if (copied.size, copied.sha256) != (file.size, file.sha256):
                        raise PreservationError("restored file failed verification")
            atomic_bytes(
                target,
                ".preservation/envelope.json",
                read_metadata(source, manifest_path(manifest_id)),
            )
        # Reserve the name exclusively, then atomically replace our empty
        # reservation with the complete tree. Readers never see a partial tree.
        control.phase("publishing")
        with directory(parent) as parent_descriptor:
            safefs.mkdir_at(parent_descriptor, destination.name)
            reservation = safefs.stat_at(
                parent_descriptor, destination.name, follow=True
            )
            try:
                safefs.rename_at(
                    parent_descriptor, pending.name, parent_descriptor, destination.name
                )
                os.fsync(parent_descriptor)
                control.mark_committed()
            except BaseException:
                current = safefs.stat_at(
                    parent_descriptor, destination.name, follow=True
                )
                if safefs.identity(current) == safefs.identity(reservation):
                    try:
                        safefs.rmdir_at(parent_descriptor, destination.name)
                    except OSError:
                        pass
                raise
    except BaseException:
        shutil.rmtree(pending, ignore_errors=True)
        raise
    return manifest
