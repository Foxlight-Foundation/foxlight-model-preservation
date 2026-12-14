"""Bounded receive-only downloads with pinned DNS, range resume and exact hashes."""

from __future__ import annotations

import http.client
import io
import ipaddress
import os
import socket
import ssl
import time
from collections.abc import Callable, Generator, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO, TypeVar
from urllib.parse import urlsplit

from . import __version__, safefs
from .archives import ArchiveManifest, archive_objects, verify_archive_manifest
from .i2p_http import I2PHTTPProxy, i2p_http_response
from .ledger import CreditCarry, TransferBudget, receipt_path
from .models import (
    MAX_METADATA_BYTES,
    FileIdentity,
    PreservationError,
    TrustProfile,
)
from .operations import (
    BudgetExceeded,
    DeadlineExceeded,
    OperationControl,
    OperationError,
    OperationPlan,
    StorageFailed,
)
from .signing import (
    Envelope,
    canonical_bytes,
    decode_base64,
    digest,
    strict_json,
)
from .storage import (
    CHUNK_SIZE,
    atomic_bytes,
    directory,
    file_identity,
    manifest_path,
    object_path,
    observe_objects,
    open_file,
    parent_directory,
    publish_envelope,
    read_metadata,
    verify_object,
    writer_lock,
)

if TYPE_CHECKING:
    from _typeshed import WriteableBuffer


@dataclass(frozen=True)
class TransferPolicy:
    """Explicit bounds; local/private HTTP requires deliberate opt-in."""

    max_bytes: int = 20 * 1024**3
    timeout: float = 30.0
    deadline_seconds: float = 3600.0
    allow_private: bool = False
    allow_http: bool = False
    max_sources: int = 16

    def validate(self) -> None:
        """Reject policies that would accidentally remove transfer bounds."""
        if not (0 < self.max_bytes <= 2**53 - 1):
            raise PreservationError("max_bytes must be positive and bounded")
        if not (0 < self.timeout <= 300 and 0 < self.deadline_seconds <= 86400):
            raise PreservationError("timeouts must be positive and bounded")
        if not 1 <= self.max_sources <= 64:
            raise PreservationError("source limit must be between one and 64")


@dataclass(frozen=True)
class I2PTransferPolicy(TransferPolicy):
    """Explicit I2P-only HTTP receiving; never enables public routes or seeding.

    A caller selecting this policy authorizes requests through the selected
    separately operated local proxy. CLI callers require an explicit I2P grant.
    Ordinary TransferPolicy serialization and existing receipt IDs are unchanged.
    """

    proxy: I2PHTTPProxy = I2PHTTPProxy()
    max_attempts: int = 8

    def validate(self) -> None:
        """Validate inherited bounds and the separately selected local proxy."""
        super().validate()
        self.proxy.validate()
        if type(self.max_attempts) is not int or not 1 <= self.max_attempts <= 16:
            raise PreservationError("I2P attempt limit must be between one and 16")
        if self.allow_http or self.allow_private:
            raise PreservationError(
                "I2P receiving cannot grant direct HTTP/private routes"
            )


DEFAULT_POLICY = TransferPolicy()


class MirrorHTTPError(PreservationError):
    """Retain an HTTP status for callers implementing standard metadata protocols."""

    def __init__(self, status_code: int):
        self.status_code = status_code
        super().__init__(
            f"mirror returned HTTP {status_code}; redirects are not followed"
        )


class MirrorProtocolError(PreservationError):
    """An invalid or truncated HTTP response; callers may try another supplier."""


class _InvalidFullObject(PreservationError):
    """The supplier sent every byte and the signed digest did not match."""


class SourcesExhausted(PreservationError):
    """Every given source was tried and none supplied the manifest or an object.

    Only this failure means the sources themselves ran out; a caller with a
    further stage of sources may try it. Local, policy and operation failures
    are never this.
    """


class PinnedConnection(http.client.HTTPConnection):
    """Connect to a validated resolved address, preserving TLS hostname checks."""

    def __init__(
        self,
        host: str,
        port: int,
        policy: TransferPolicy,
        *,
        tls: bool,
        control: OperationControl | None = None,
    ):
        super().__init__(host, port, timeout=policy.timeout)
        self._policy = policy
        self._tls = tls
        self._control = control

    def checkpoint(self) -> float:
        """Honor optional caller control and bound the next socket stage."""
        timeout = self._policy.timeout
        if self._control is None:
            return timeout
        self._control.checkpoint()
        remaining = self._control.remaining_seconds()
        if remaining is not None:
            if remaining <= 0:
                raise DeadlineExceeded("transfer deadline exceeded")
            timeout = min(timeout, remaining)
        if self.sock is not None:
            self.sock.settimeout(timeout)
        return timeout

    def connect(self) -> None:
        """Resolve once and pin the actual socket, preventing DNS rebind bypass."""
        self.checkpoint()
        addresses = socket.getaddrinfo(self.host, self.port, type=socket.SOCK_STREAM)
        self.checkpoint()
        last_error: OSError | None = None
        for family, kind, protocol, _name, address in addresses:
            timeout = self.checkpoint()
            host = str(address[0]).split("%", 1)[0]
            ip = ipaddress.ip_address(host)
            if ip.is_multicast or ip.is_unspecified or ip.is_reserved:
                continue
            if not self._policy.allow_private and not ip.is_global:
                continue
            connection = socket.socket(family, kind, protocol)
            connection.settimeout(timeout)
            try:
                connection.connect(address)
                self.sock = (
                    ssl.create_default_context().wrap_socket(
                        connection, server_hostname=self.host
                    )
                    if self._tls
                    else connection
                )
                self.checkpoint()
                return
            except OSError as error:
                connection.close()
                last_error = error
                self.checkpoint()
            except OperationError:
                if self.sock is not None:
                    self.sock.close()
                    self.sock = None
                else:
                    connection.close()
                raise
        raise PreservationError(
            "no permitted reachable address for mirror"
        ) from last_error


class _DownloadReader(io.RawIOBase):
    """Keep the original idle timeout but check Stop during a stalled read.

    On Windows, shutting down the socket need not wake a waiting reader.
    Retry inside the raw read, before a timeout can invalidate the buffered
    HTTP parser. Only the downloading thread touches the socket, including TLS.
    """

    def __init__(self, channel: socket.socket, control: OperationControl):
        super().__init__()
        self._channel = channel
        self._control = control
        self._timeout = channel.gettimeout()

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: WriteableBuffer, /) -> int:
        self._control.checkpoint()
        remaining = self._timeout if self._timeout is not None else float("inf")
        end = time.monotonic() + remaining
        while True:
            interval = min(remaining, 0.2)
            if self._channel.gettimeout() != interval:
                self._channel.settimeout(interval)
            try:
                return self._channel.recv_into(buffer)
            except TimeoutError:
                self._control.checkpoint()
                remaining = end - time.monotonic()
                if remaining <= 0:
                    raise

    def close(self) -> None:
        if not self.closed and self._channel.fileno() != -1:
            self._channel.settimeout(self._timeout)
        super().close()


@contextmanager
def read_response(
    connection: http.client.HTTPConnection, control: OperationControl | None
) -> Generator[http.client.HTTPResponse]:
    """Check for cancellation during both HTTP headers and body reads."""
    channel = getattr(connection, "sock", None)
    with ExitStack() as scope:
        if control is not None and isinstance(channel, socket.socket):
            reader = _DownloadReader(channel, control)

            class DownloadResponse(http.client.HTTPResponse):
                def begin(self) -> None:
                    # Keep the original file alive. HTTPConnection releases
                    # its socket as soon as a Connection: close reply begins.
                    scope.callback(self.fp.close)
                    self.fp = io.BufferedReader(reader)
                    super().begin()

            scope.callback(
                setattr, connection, "response_class", connection.response_class
            )
            connection.response_class = DownloadResponse
        try:
            received = connection.getresponse()
            scope.callback(received.close)
            yield received
        except (OSError, http.client.HTTPException):
            if control is not None:
                control.checkpoint()
            raise


@contextmanager
def response(
    source: str,
    relative: str,
    policy: TransferPolicy,
    *,
    offset: int = 0,
    authorization: str | None = None,
    control: OperationControl | None = None,
) -> Generator[http.client.HTTPResponse]:
    """Request fixed paths without redirects, proxies or telemetry.

    ``authorization`` is sent only to ``source`` itself; redirects are never
    followed, so it cannot reach another host. It is refused for plain HTTP.
    An optional control checks cancellation/deadline between DNS results and
    HTTP setup stages. The operating system's DNS call remains uninterruptible.
    """
    if isinstance(policy, I2PTransferPolicy):
        if control is not None:
            control.checkpoint()
        if authorization is not None:
            raise PreservationError("credentials require HTTPS")
        policy.validate()
        try:
            with i2p_http_response(
                source, relative, policy.proxy, policy.timeout, offset=offset
            ) as received:
                if control is not None:
                    control.checkpoint()
                if received.status not in {200, 206}:
                    raise MirrorHTTPError(received.status)
                yield received
        except http.client.HTTPException as error:
            raise MirrorProtocolError("I2P HTTP response framing failed") from error
        return
    parsed = urlsplit(source)
    if parsed.hostname and parsed.hostname.rstrip(".").lower().endswith(
        (".i2p", ".i2p.alt", ".onion")
    ):
        raise PreservationError(
            "private-network names require their explicit transport"
        )
    if (
        parsed.scheme not in {"https", "http"}
        or parsed.hostname is None
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or any(char in source for char in "\r\n\\")
        or (parsed.scheme == "http" and not policy.allow_http)
    ):
        raise PreservationError(
            "mirror must be credential-free HTTPS or explicitly allowed HTTP"
        )
    if control is None:
        connection = PinnedConnection(
            parsed.hostname,
            parsed.port or (443 if parsed.scheme == "https" else 80),
            policy,
            tls=parsed.scheme == "https",
        )
    else:
        connection = PinnedConnection(
            parsed.hostname,
            parsed.port or (443 if parsed.scheme == "https" else 80),
            policy,
            tls=parsed.scheme == "https",
            control=control,
        )
    headers = {
        "Accept-Encoding": "identity",
        "User-Agent": "model-preserve/" + __version__,
    }
    if offset:
        headers["Range"] = f"bytes={offset}-"
    if authorization is not None:
        if parsed.scheme != "https" or any(char in authorization for char in "\r\n"):
            raise PreservationError("credentials require HTTPS")
        headers["Authorization"] = authorization
    path = parsed.path.rstrip("/") + "/" + relative
    try:
        if control is not None:
            connection.checkpoint()
        connection.request("GET", path, headers=headers)
        if control is not None:
            connection.checkpoint()
        with read_response(connection, control) as received:
            if control is not None:
                connection.checkpoint()
            if received.status not in {200, 206}:
                raise MirrorHTTPError(received.status)
            if received.getheader("Content-Encoding", "identity") != "identity":
                raise PreservationError("encoded mirror responses are not supported")
            yield received
    except http.client.HTTPException as error:
        raise MirrorProtocolError("mirror HTTP response framing failed") from error
    finally:
        connection.close()


def _is_remote(source: str) -> bool:
    return "://" in source


def _remaining_policy(policy: TransferPolicy, deadline: float) -> TransferPolicy:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise DeadlineExceeded("transfer deadline exceeded")
    return replace(policy, timeout=min(policy.timeout, remaining))


def _metadata(
    source: str,
    relative: str,
    policy: TransferPolicy,
    deadline: float,
    control: OperationControl,
) -> bytes:
    control.checkpoint()
    policy = _remaining_policy(policy, deadline)
    if not _is_remote(source):
        with directory(Path(source)) as root:
            return read_metadata(root, relative)
    with response(source, relative, policy) as received:
        if received.status != 200:
            raise PreservationError("partial metadata is not accepted")
        data = b""
        while len(data) <= MAX_METADATA_BYTES:
            _remaining_policy(policy, deadline)
            chunk = received.read1(min(65536, MAX_METADATA_BYTES + 1 - len(data)))
            if not chunk:
                break
            data += chunk
            control.checkpoint()
    if len(data) > MAX_METADATA_BYTES:
        raise PreservationError("metadata exceeds size limit")
    return data


_T = TypeVar("_T")


def _local(action: Callable[[], _T]) -> _T:
    """Run one receiver-side storage step; its OS failure is never a supplier's.

    A full disk, a failed write, sync or rename, or an unsafe entry on the
    destination becomes :class:`StorageFailed`, which propagates at once
    instead of being counted against the source being read and ending as
    :class:`SourcesExhausted`. Only destination steps are wrapped, so every
    failure here is the receiver's.
    """
    try:
        return action()
    except OperationError:
        raise
    except (OSError, ValueError) as error:
        raise StorageFailed("receiver storage failed") from error


def _bounded_copy(
    origin: BinaryIO | http.client.HTTPResponse,
    output: BinaryIO,
    count: int,
    deadline: float,
    budget: TransferBudget,
    control: OperationControl,
) -> None:
    remaining = count
    while remaining:
        if time.monotonic() > deadline:
            raise DeadlineExceeded("transfer deadline exceeded")
        control.checkpoint()
        if budget.remaining <= 0:
            raise BudgetExceeded("cumulative transfer budget exceeded")
        amount = min(65536, remaining, budget.remaining)
        _local(lambda size=amount: budget.reserve(size))  # A durable receipt write.
        try:
            chunk = (
                origin.read1(amount)
                if isinstance(origin, http.client.HTTPResponse)
                else origin.read(amount)
            )
        except BaseException:
            budget.abandon()
            raise
        if not chunk:
            control.checkpoint()
            raise PreservationError("mirror ended before the expected file length")
        budget.consume(len(chunk))
        control.advance(received=len(chunk))
        _local(lambda data=chunk: output.write(data))
        remaining -= len(chunk)
    # HTTP framing was checked against the exact signed size; filesystem input
    # has its full length checked separately. No unbudgeted overrun probe.


def _download(
    source: str,
    file: FileIdentity,
    target: int,
    policy: TransferPolicy,
    deadline: float,
    budget: TransferBudget,
    control: OperationControl,
) -> None:
    control.checkpoint()
    policy = _remaining_policy(policy, deadline)
    pending = ".partial/" + file.sha256
    # Every step on the destination goes through ``_local``; only reading
    # from the source can fail as the supplier's fault.
    with ExitStack() as stack:
        output = _local(
            lambda: stack.enter_context(open_file(target, pending, write=True))
        )
        offset = _local(lambda: output.seek(0, os.SEEK_END))
        if offset == file.size:
            observed = _local(
                lambda: file_identity(target, pending, file.size, control=control)
            )
            if observed.sha256 == file.sha256:
                _publish_partial(target, pending, file, control)
                return
        if offset >= file.size:
            _local(lambda: (output.seek(0), output.truncate()))
            offset = 0
        if not _is_remote(source):
            with (
                directory(Path(source)) as root,
                open_file(root, object_path(file.sha256)) as origin,
            ):
                if os.fstat(origin.fileno()).st_size != file.size:
                    raise PreservationError(
                        "mirror object length differs from signed size"
                    )
                origin.seek(offset)
                _bounded_copy(
                    origin, output, file.size - offset, deadline, budget, control
                )
                if os.fstat(origin.fileno()).st_size != file.size:
                    raise PreservationError(
                        "mirror object changed length during transfer"
                    )
        else:
            with response(
                source, object_path(file.sha256), policy, offset=offset, control=control
            ) as received:
                if received.status == 200:
                    offset = 0
                    _local(lambda: (output.seek(0), output.truncate()))
                else:
                    expected = f"bytes {offset}-{file.size - 1}/{file.size}"
                    if received.getheader("Content-Range") != expected:
                        raise PreservationError(
                            "mirror returned an inconsistent content range"
                        )
                length = received.getheader("Content-Length")
                if (
                    length is None
                    or not length.isdecimal()
                    or int(length) != file.size - offset
                ):
                    raise PreservationError(
                        "mirror returned an inconsistent content length"
                    )
                _bounded_copy(
                    received, output, file.size - offset, deadline, budget, control
                )
        _local(lambda: (output.flush(), os.fsync(output.fileno())))
    control.phase("checking")
    observed = _local(lambda: file_identity(target, pending, control=control))
    if (observed.size, observed.sha256) != (file.size, file.sha256):
        _local(lambda: _truncate(target, pending))
        error = _InvalidFullObject if offset == 0 else PreservationError
        raise error("mirror object hash differs from signed identity")
    _publish_partial(target, pending, file, control)


def fetch_object(
    sources: Sequence[str],
    file: FileIdentity,
    target: int,
    policy: TransferPolicy,
    *,
    deadline: float,
    budget: TransferBudget,
    control: OperationControl,
    source_outcome: Callable[[str, bool], None] | None = None,
    rejected: set[str] | None = None,
) -> str:
    """Fetch one object by its signed hash from the first source that has it.

    No manifest is needed: the caller already holds the exact size and SHA-256
    from signed evidence (for example a registry card), and the bytes are
    published under ``objects/sha256/<sha>`` in ``target`` only after they
    match. Skip a 404 or a bad digest on a full response immediately. A caller
    can share a rejected set across attempts for this object to skip suppliers
    that sent a corrupt full response. Other failures, including an ambiguous
    digest mismatch after a resume, get one retry. Cancellation,
    deadlines, budgets and receiver storage failures are never retried.
    Returns the source that supplied the object.
    """
    if rejected is None:
        rejected = set()
    for source in sources:
        if source in rejected:
            continue
        for _attempt in range(2):
            try:
                _download(source, file, target, policy, deadline, budget, control)
            except OperationError:
                raise
            except _InvalidFullObject:
                rejected.add(source)
                if source_outcome is not None:
                    source_outcome(source, False)
                break
            except MirrorHTTPError as error:
                if source_outcome is not None:
                    source_outcome(source, False)
                if error.status_code == 404:
                    break
                continue
            except (OSError, ValueError, http.client.HTTPException):
                if source_outcome is not None:
                    source_outcome(source, False)
                continue
            if source_outcome is not None:
                source_outcome(source, True)
            return source
    raise SourcesExhausted("no mirror supplied a complete verified object")


def _truncate(target: int, pending: str) -> None:
    with open_file(target, pending, write=True) as output:
        output.truncate(0)


def _publish_partial(
    target: int, pending: str, file: FileIdentity, control: OperationControl
) -> None:
    control.checkpoint()
    _local(lambda: _publish(target, pending, file, control))


def _publish(
    target: int, pending: str, file: FileIdentity, control: OperationControl
) -> None:
    with parent_directory(target, pending) as (pending_parent, pending_name):
        with parent_directory(target, object_path(file.sha256), create=True) as (
            parent,
            name,
        ):
            safefs.replace_at(pending_parent, pending_name, parent, name)
            os.fsync(parent)
    try:
        verify_object(target, file, control=control)
    except OperationError:
        raise
    except PreservationError as error:
        # The bytes were verified before the rename: a mismatch now is the
        # receiver's storage, never the supplier's.
        raise StorageFailed("receiver storage changed a verified object") from error


def request_digest(
    manifest_id: str,
    trust: TrustProfile,
    sources: tuple[str, ...],
    destination: Path,
    policy: TransferPolicy,
) -> str:
    """Bind exact content, trust, source order, destination and policy without leaks."""
    return digest(
        canonical_bytes(
            {
                "manifest": manifest_id,
                "trust": trust.model_dump(mode="json"),
                "sources": list(sources),
                "destination": str(destination.resolve()),
                "policy": asdict(policy),
            }
        )
    )


def _load_manifest(
    manifest_id: str,
    trust: TrustProfile,
    sources: tuple[str, ...],
    policy: TransferPolicy,
    deadline: float,
    control: OperationControl,
    failure: Callable[[str], None] | None = None,
) -> tuple[ArchiveManifest, bytes]:
    policy.validate()
    if not sources or len(sources) > policy.max_sources:
        raise PreservationError("supply a bounded nonempty mirror list")
    relative = manifest_path(manifest_id)
    control.phase("inventory")
    failures: list[str] = []
    for index, source in enumerate(sources):
        try:
            envelope = _metadata(source, relative, policy, deadline, control)
            manifest = verify_archive_manifest(envelope, trust, manifest_id)
            if sum(file.size for file in archive_objects(manifest)) > policy.max_bytes:
                raise BudgetExceeded(
                    "signed bundle exceeds the selected transfer budget"
                )
            control.checkpoint()
            return manifest, envelope
        except OperationError:
            raise
        except (OSError, ValueError, http.client.HTTPException) as error:
            failures.append(f"source {index + 1}: {type(error).__name__}")
            if failure is not None:
                failure(source)
    raise SourcesExhausted(
        "no authenticated manifest available; " + "; ".join(failures)
    )


def inspect_manifest(
    manifest_id: str,
    trust: TrustProfile,
    sources: tuple[str, ...],
    policy: TransferPolicy = DEFAULT_POLICY,
    *,
    control: OperationControl | None = None,
) -> ArchiveManifest:
    """Authenticate bounded metadata without weights, writes or implicit trust.

    The signed payload type selects preservation-v1 or draft PMF verification.
    """
    envelope = inspect_envelope(manifest_id, trust, sources, policy, control=control)
    return verify_archive_manifest(envelope, trust, manifest_id)


def inspect_envelope(
    manifest_id: str,
    trust: TrustProfile,
    sources: tuple[str, ...],
    policy: TransferPolicy = DEFAULT_POLICY,
    *,
    control: OperationControl | None = None,
) -> bytes:
    """Authenticate and return original bounded wrapper bytes without weights.

    Retaining these bytes does not establish complete custody or enroll a signer.
    A host may persist them privately before calling fetch with this exact wrapper.
    """
    with (control or OperationControl()).operation("plan_fetch") as active:
        deadline = active.deadline_after(policy.deadline_seconds)
        _manifest, envelope = _load_manifest(
            manifest_id, trust, sources, policy, deadline, active
        )
        return envelope


def _partial_size(target: int, file: FileIdentity) -> int:
    try:
        with open_file(target, ".partial/" + file.sha256) as stream:
            return os.fstat(stream.fileno()).st_size
    except FileNotFoundError:
        return 0


def fetch(
    manifest_id: str,
    trust: TrustProfile,
    sources: tuple[str, ...],
    destination: Path,
    policy: TransferPolicy = DEFAULT_POLICY,
    *,
    control: OperationControl | None = None,
    operation_id: str | None = None,
    expected_directory: tuple[int, int] | None = None,
    envelope: bytes | None = None,
    source_outcome: Callable[[str, bool], None] | None = None,
    manifest_failure: Callable[[str], None] | None = None,
    request_sources: tuple[str, ...] | None = None,
    allowance: TransferBudget | None = None,
    carry: CreditCarry | None = None,
) -> ArchiveManifest:
    """Receive exact trusted content with optional control and persistent allowance.

    Reuse the same operation_id and immutable inputs after interruption. Local
    charges persist before object reads; a new ID is a new authorized allowance.
    No operation_id retains the original per-invocation accounting behavior.
    An optional original envelope is reauthenticated locally before object work;
    it avoids another metadata request and is published byte-for-byte. A different
    valid destination wrapper refuses rather than stripping any earlier signers.
    Ordinary fetch retains its existing signature-merging publication behavior.
    Draft PMF archives travel natively: the same store layout and object rules
    apply, and every PMF member file and source document is fetched and hashed.
    An optional source_outcome callback learns, per object attempt, whether each
    source delivered verified bytes, so callers can score mirrors honestly. An
    optional manifest_failure callback learns each source that was asked for the
    signed manifest and could not supply an authentic one.

    ``request_sources`` is for a caller that receives in recorded stages: it
    names the leading sources an operation's receipt binds, and must be a
    prefix of ``sources``. A later stage then extends the same bound request
    with sources the caller fixed durably when it first used them, so a resume
    keeps one allowance. By default the receipt binds ``sources`` exactly.
    Without an operation ID, ``allowance`` lets several calls draw on one
    in-memory allowance (``TransferBudget(policy.max_bytes)``), so staged
    calls together never move more than ``policy.max_bytes`` of objects.
    With an operation ID, ``carry`` hands this call's unused durable
    reservation credit to the next call of the same receive in this process,
    while the receipt is unchanged, so a staged receive does not lose it.

    Failures of the destination's own storage raise :class:`StorageFailed` at
    once; :class:`SourcesExhausted` means only the sources failed.
    """
    if allowance is not None and operation_id is not None:
        raise PreservationError("a named operation keeps its own durable allowance")
    bound = sources if request_sources is None else request_sources
    if sources[: len(bound)] != bound:
        raise PreservationError("a staged request must extend its bound sources")
    with (control or OperationControl()).operation("fetch") as active:
        policy.validate()
        if operation_id is not None:
            receipt_path(operation_id)
        # A caller's deadline (a staged receive's shared one) bounds this too,
        # so every request's timeout is cut to what is left of it.
        deadline = active.deadline_after(policy.deadline_seconds)
        active.limit_deadline(deadline)
        if envelope is None:
            manifest, envelope = _load_manifest(
                manifest_id, trust, sources, policy, deadline, active, manifest_failure
            )
            original_wrapper = False
        else:
            if not sources or len(sources) > policy.max_sources:
                raise PreservationError("supply a bounded nonempty mirror list")
            manifest = verify_archive_manifest(envelope, trust, manifest_id)
            if sum(f.size for f in archive_objects(manifest)) > policy.max_bytes:
                raise BudgetExceeded(
                    "signed bundle exceeds the selected transfer budget"
                )
            original_wrapper = True
        files = archive_objects(manifest)
        active.checkpoint()
        with directory(destination, create=expected_directory is None) as target:
            pinned = os.fstat(target)
            if (
                expected_directory is not None
                and safefs.identity(pinned) != expected_directory
            ):
                raise PreservationError("destination directory identity changed")
            with writer_lock(target):
                if original_wrapper:
                    try:
                        existing = read_metadata(target, manifest_path(manifest_id))
                    except FileNotFoundError:
                        pass
                    else:
                        if existing != envelope:
                            incoming = Envelope.model_validate_json(
                                canonical_bytes(strict_json(envelope))
                            )
                            try:
                                previous = Envelope.model_validate_json(
                                    canonical_bytes(strict_json(existing))
                                )
                                same_payload = (
                                    previous.payloadType == incoming.payloadType
                                    and digest(decode_base64(previous.payload))
                                    == manifest_id
                                )
                            except ValueError:
                                same_payload = False
                            if same_payload:
                                raise PreservationError(
                                    "destination holds a different signed wrapper"
                                )
                binding = digest(
                    canonical_bytes(
                        {
                            "request": request_digest(
                                manifest_id, trust, bound, destination, policy
                            ),
                            "device": str(pinned.st_dev),
                            "inode": str(pinned.st_ino),
                        }
                    )
                )
                budget = (
                    allowance
                    if allowance is not None
                    else TransferBudget(
                        policy.max_bytes,
                        root=target,
                        operation_id=operation_id,
                        request_digest=binding,
                        carry=carry,
                    )
                )
                missing, _reused, partial = observe_objects(
                    target, files, active, include_partials=True
                )
                additional = sum(file.size for file in missing) - partial
                if missing and safefs.free_bytes(target) < additional + 16 * CHUNK_SIZE:
                    raise PreservationError("destination has insufficient free space")
                for file in missing:
                    complete = False
                    for source in sources:
                        # A corrupt resumed prefix permits one clean retry from
                        # this supplier. Cancellation/deadlines/budgets never retry.
                        attempts = (
                            policy.max_attempts
                            if isinstance(policy, I2PTransferPolicy)
                            else 2
                        )
                        stalled = 0
                        for _attempt in range(attempts):
                            previous = (
                                _partial_size(target, file)
                                if isinstance(policy, I2PTransferPolicy)
                                else 0
                            )
                            active.phase("downloading")
                            try:
                                _download(
                                    source,
                                    file,
                                    target,
                                    policy,
                                    deadline,
                                    budget,
                                    active,
                                )
                                complete = True
                                if source_outcome is not None:
                                    source_outcome(source, True)
                                break
                            except OperationError:
                                raise
                            except (
                                OSError,
                                ValueError,
                                http.client.HTTPException,
                            ) as error:
                                if source_outcome is not None:
                                    source_outcome(source, False)
                                if isinstance(error, _InvalidFullObject):
                                    break
                                if isinstance(policy, I2PTransferPolicy):
                                    current = _partial_size(target, file)
                                    stalled = 0 if current > previous else stalled + 1
                                    if stalled >= 2:
                                        break
                                continue
                        if complete:
                            break
                    if not complete:
                        raise SourcesExhausted(
                            "no mirror supplied a complete verified object"
                        )
                # Distinct from each object's own check while downloading, so
                # a host can show this whole-model check as its own stage.
                active.phase("verifying")
                for file in files:
                    verify_object(target, file, control=active)
                active.phase("publishing")
                if original_wrapper:
                    atomic_bytes(target, manifest_path(manifest_id), envelope)
                else:
                    publish_envelope(target, manifest_id, envelope)
                active.mark_committed()
        return manifest


def plan_fetch(
    manifest_id: str,
    trust: TrustProfile,
    sources: tuple[str, ...],
    destination: Path,
    policy: TransferPolicy = DEFAULT_POLICY,
    *,
    control: OperationControl | None = None,
) -> OperationPlan:
    """Authenticate metadata and observe space without fetching weights or writing.

    Remote sources require bounded metadata requests. Partial bytes are only
    potential space reuse; their integrity is not established by this plan.
    """
    with (control or OperationControl()).operation("plan_fetch") as active:
        deadline = active.deadline_after(policy.deadline_seconds)
        active.limit_deadline(deadline)
        manifest, envelope = _load_manifest(
            manifest_id, trust, sources, policy, deadline, active
        )
        files = archive_objects(manifest)
        reused = partial = 0
        if destination.exists() or destination.is_symlink():
            with directory(destination) as root:
                _missing, reused, partial = observe_objects(
                    root, files, active, include_partials=True
                )
        unique = sum(file.size for file in files)
        return OperationPlan(
            operation="fetch",
            manifest_id=manifest_id,
            request_digest=request_digest(
                manifest_id, trust, sources, destination, policy
            ),
            logical_bytes=manifest.total_bytes,
            unique_bytes=unique,
            reused_bytes=reused,
            partial_bytes=partial,
            additional_bytes=unique - reused - partial,
            metadata_bytes=len(envelope),
            reserve_bytes=16 * CHUNK_SIZE,
        )
