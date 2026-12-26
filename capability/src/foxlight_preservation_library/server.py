"""Ticket-scoped operator UI with bounded threads and same-origin controls."""

from __future__ import annotations

import asyncio
import concurrent.futures
import http.server
import ipaddress
import json
import mimetypes
import re
import secrets
import socket
import socketserver
import threading
from importlib.resources import files
from typing import TYPE_CHECKING, Final, cast
from urllib.parse import urlsplit

import httpx
from pydantic import JsonValue

if TYPE_CHECKING:
    from skulk_capability_sdk.contracts import Startup

from .client import FIND_TIMEOUTS, CoreClient, CoreRefused
from .compatibility import check_core
from .contracts import (
    DefaultStorageInput,
    DeliveryInput,
    FolderConfirmationInput,
    FolderReviewInput,
    HandoffInput,
    LibraryCall,
    SharingInput,
    SharingReferenceInput,
)
from .discovery import discovery_control
from .library_host import LIBRARY_CREATE_TIMEOUT, LibraryPlacement, library_control
from .managed_openface import SCHEMA as OPENFACE_SCHEMA
from .managed_openface import managed_openface
from .mirrors import mirror_control, prepared_mirror_kit
from .sharing_switch import ShareSwitch, share_control
from .terms import accepted_terms, with_terms

#: The exact built interface files this screen serves. A ``None`` type uses the
#: platform registry; fonts are explicit because ``mimetypes`` may not know
#: ``.woff2``. Every asset is local: the page makes no external requests.
STATIC_ASSETS: Final[dict[str, str | None]] = {
    "index.html": None,
    "assets/library.js": None,
    "assets/index.css": None,
    "assets/sovereign-light-navbar.svg": "image/svg+xml",
    "assets/sovereign-dark-navbar.svg": "image/svg+xml",
    "assets/sovereign-light-symbol.svg": "image/svg+xml",
    "assets/sovereign-dark-symbol.svg": "image/svg+xml",
    "assets/sovereign-icon.svg": "image/svg+xml",
    "assets/starry_bg.webp": "image/webp",
    "assets/instrument-sans-latin-wght-normal.woff2": "font/woff2",
    "assets/jetbrains-mono-latin-wght-normal.woff2": "font/woff2",
    "THIRD_PARTY_NOTICES.txt": None,
    "LICENSE.txt": None,
}
#: Bounded file and copy lists that may exceed the ordinary response size.
LARGE_CONTROL_ACTIONS: Final[frozenset[str]] = frozenset(
    {
        "mirror-openface",
        "desktop-find-page",
        "desktop-plan",
        "desktop-adopt-discover",
        "desktop-adopt-review",
        "desktop-hub-review",
        "desktop-pirate-face-search",
        "desktop-pirate-face-review",
        "desktop-openface-link",
        "desktop-openface-review",
        "desktop-community-read",
        "desktop-community-openface-files",
        "desktop-community-openface-review",
        "desktop-held-search",
        "desktop-hf-mirror-review",
        "desktop-collection-plan",
    }
)
LARGE_CONTROL_RESPONSE_LIMIT: Final = 512 * 1024

#: Per-asset size bound; larger built files are refused rather than served.
STATIC_ASSET_LIMIT: Final = 2 * 1024 * 1024
# Seconds a control may take before the page is told the host is unavailable.
# Choosing a folder waits on the person; a bucket check makes bounded network
# requests (about 45 s) and keychain calls (30 s each), so the page waits for
# the real outcome rather than reporting a failure while the check continues.
CONTROL_TIMEOUTS: Final[dict[str, float]] = {
    "folder-choose": 630,
    "library-choose": 630,
    "library-create": LIBRARY_CREATE_TIMEOUT + 5,
    "desktop-folder-choose": 610,
    "desktop-library-folder-choose": 610,
    "desktop-adopt-folder-choose": 610,
    # A library or backup folder on a NAS can be slow to inspect, create or remove.
    "desktop-library-review": 60,
    "desktop-library-setup": 60,
    "desktop-library-move": 60,
    "desktop-backup-review": 60,
    "desktop-backup-setup": 60,
    "desktop-copy-remove": 60,
    "desktop-activity-remove": 60,
    "desktop-adopt-discover": 60,
    "desktop-adopt-review": 60,
    "desktop-adopt-confirm-origin": 120,
    "desktop-resolve-input": 15,
    "desktop-impact-read": 30,
    "desktop-runtimes-detect": 15,
    "desktop-runtime-handoff": 300,
    "desktop-skulk": 300,
    "managed-use-review": 100,
    "managed-use-place": 100,
    "managed-use-status": 100,
    "desktop-skulk-permission": 15,
    "desktop-skulk-start": 90,
    "desktop-car-export": 30,
    "desktop-hf-mirror-review": 120,
    "desktop-hf-mirror-publish": 30,
    "desktop-collection-plan": 30,
    "desktop-portable-drive-export": 30,
    "desktop-portable-drive-verify": 300,
    "desktop-update-check": 30,
    "desktop-community-bucket-connect": 150,
    "desktop-community-bucket-disconnect": 60,
    "desktop-community-check-address": 45,
    # Hugging Face search and review make bounded Hub requests; a Hub save plan
    # also fetches the commit's small files to hash them before any download.
    "desktop-hub-search": 30,
    # The first search after a start checks every signed listing, which takes
    # several seconds on a small computer. Later searches reuse that work.
    "desktop-search": 60,
    **{"desktop-" + name: seconds for name, seconds in FIND_TIMEOUTS.items()},
    "desktop-held-search": 30,
    "desktop-hub-review": 30,
    # Pirate Face search and review make bounded requests to pirateface.co;
    # a review also fetches the model's torrent file.
    "desktop-openface-search": 35,
    "desktop-openface-link": 35,
    "desktop-openface-review": 35,
    "desktop-community-openface-approve": 60,
    "desktop-community-openface-files": 35,
    "desktop-community-openface-review": 35,
    "desktop-pirate-face-search": 30,
    "desktop-pirate-face-rescue": 30,
    # Checking a token with Hugging Face, then keychain writes (30 s each).
    "desktop-hub-token-set": 120,
    "desktop-hub-token-remove": 60,
    # Reviewing every public copy's signed terms can take several Core reads.
    "mirror-openface": 60,
    "mirror-share-review": 60,
    "mirror-share-stop": 60,
}


class _Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], app: LibraryServer) -> None:
        self.app = app
        self.slots = threading.BoundedSemaphore(24)
        if ":" in address[0]:
            self.address_family = socket.AF_INET6
        super().__init__(address, _Handler)

    def server_bind(self) -> None:
        """Bind the authorized address without an incidental reverse lookup.

        Called during construction; returns None after recording the numeric
        listener and actual port. Host/Origin and peer checks remain unchanged.
        """
        socketserver.TCPServer.server_bind(self)
        self.server_name = str(self.server_address[0])
        self.server_port = int(self.server_address[1])

    def process_request(
        self,
        request: socket.socket | tuple[bytes, socket.socket],
        client_address: tuple[str, int],
    ) -> None:
        """Bound admitted request threads before spawning, including slow clients."""
        if not isinstance(request, socket.socket):
            request[1].close()
            return
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        request.settimeout(10)
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(
        self,
        request: socket.socket | tuple[bytes, socket.socket],
        client_address: tuple[str, int],
    ) -> None:
        """Release admission after this bounded request completes."""
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


class LibraryServer:
    """Serve only SDK-authorized addresses; close does not cancel Core work."""

    def __init__(
        self,
        startup: Startup | None,
        client: CoreClient,
        loop: asyncio.AbstractEventLoop,
    ) -> None:
        self.startup = startup
        self.client = client
        self.loop = loop
        self.prefix = "/s/" + secrets.token_hex(32) + "/"
        self.servers: list[_Server] = []
        self.threads: list[threading.Thread] = []
        self.static = files("foxlight_preservation_library").joinpath("static")
        self.sharing = ShareSwitch(client)
        self._openface_available = False
        self._find_available = False

    def _bind_hosts(self) -> tuple[str, ...]:
        if self.startup is None:
            return ("127.0.0.1",)
        from skulk_capability_sdk.serving import bind_hosts

        return bind_hosts(self.startup)

    def advertised_host(self) -> str:
        """Return the bound local host or the managed owner-authorized host."""
        if self.startup is None:
            return "127.0.0.1"
        from skulk_capability_sdk.serving import advertised_host

        return advertised_host(self.startup)

    def peer_allowed(self, address: str) -> bool:
        """Limit the public launcher to loopback and preserve managed peer policy."""
        if self.startup is None:
            return ipaddress.ip_address(address).is_loopback
        from skulk_capability_sdk.serving import peer_allowed

        return peer_allowed(address)

    def start(self) -> None:
        """Start local screen listeners without any model/mirror/swarm listener."""
        port = 0
        try:
            for host in self._bind_hosts():
                server = _Server((host, port), self)
                port = server.server_port
                self.servers.append(server)
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                self.threads.append(thread)
                thread.start()
        except BaseException:
            self.close()
            raise

    @property
    def url(self) -> str:
        """Report the volatile SDK screen URL; never embed Core credentials."""
        return f"http://{self.advertised_host()}:{self.servers[0].server_port}{self.prefix}"

    def close(self) -> None:
        """Stop this child's UI listeners only; durable Core jobs are retained."""
        for server in self.servers:
            server.shutdown()
            server.server_close()
        for thread in self.threads:
            thread.join(timeout=2)
        self.servers.clear()
        self.threads.clear()

    async def dispatch(
        self, action: str, body: dict[str, JsonValue]
    ) -> dict[str, JsonValue]:
        """Allow exact UI controls; only explicit folder review accepts a host path."""
        if action in {
            "library-drives",
            "library-review",
            "library-choose",
            "library-create",
        }:
            if self.startup is None:
                raise CoreRefused("direct_operator_required")
            return await library_control(
                self.client.http, self.client.folders, action, body
            )
        if action in {"managed-use-review", "managed-use-place", "managed-use-status"}:
            if not self._find_available:
                raise CoreRefused("placement_update_required")
            return await self.client.placement(
                action.removeprefix("managed-use-"), body
            )
        if action.startswith("desktop-"):
            if self._find_available:
                control = action.removeprefix("desktop-")
                if control not in {
                    "find-page",
                    "search",
                    "refresh",
                    "copy-search",
                    "resolve-input",
                    "hub-consent",
                    "hub-search",
                    "hub-review",
                    "pirate-face-consent",
                    "pirate-face-search",
                    "pirate-face-review",
                    "pirate-face-swarm",
                    "pirate-face-rescue",
                    "sovereign-swarm",
                    "held-search",
                    "held-refresh",
                    "openface-search",
                    "openface-review",
                    "openface-link",
                    "openface-source",
                    "openface-swarm",
                    "openface-tracker",
                    "pirate-face-tracker",
                    "browse-sources",
                    "openface-cancel",
                    "plan",
                    "start",
                    "cancel",
                    "job-read",
                }:
                    raise CoreRefused("operator_screen_required")
                return await self.client.request(
                    "POST",
                    "find",
                    {
                        "schema_version": "sovereign.find.v1",
                        "owner_id": self.client.discovery_owner_id,
                        "action": control,
                        "input": body,
                    },
                )
            if self.startup is not None:
                raise CoreRefused("operator_screen_required")
            return await self.client.request("POST", action, body)
        if action == "mirror-openface":
            if not self._openface_available:
                raise CoreRefused("core_upgrade_required")
            return await managed_openface(self.client, body)
        if action in {
            "mirror-copy-review",
            "mirror-read",
            "mirror-history",
            "mirror-start",
            "mirror-observe",
            "mirror-stop",
            "mirror-selection",
            "mirror-retained-review",
            "mirror-kit-latest",
            "mirror-recovery-latest",
            "mirror-prepare",
            "mirror-recover",
            "mirror-kit-remove",
        }:
            result = await mirror_control(self.client, action, body)
            if action == "mirror-read" and body.get("offset", 0) == 0:
                # Interface discovery only. The owner rechecks every permission.
                self._openface_available = (
                    result.get("openface_sharing") == OPENFACE_SCHEMA
                )
            return result
        if action in {
            "mirror-share-read",
            "mirror-share-review",
            "mirror-share-start",
            "mirror-share-stop",
        }:
            return await share_control(self.sharing, action, body)
        if action in {
            "peer-read",
            "peer-setup",
            "peer-runtime-read",
            "peer-runtime-start",
            "peer-runtime-stop",
            "discovery-read",
            "discovery-search",
            "discovery-start",
            "discovery-observe",
            "discovery-cancel",
            "source-review",
            "source-follow",
            "source-remove",
        }:
            return await discovery_control(self.client, action, body)
        if action == "folder-choose":
            if body:
                raise CoreRefused("invalid_control")
            return await self.client.choose_storage_folder()
        if action == "folder-review":
            selection = FolderReviewInput.model_validate(body)
            return await self.client.request(
                "POST", "setup/folder/review", selection.model_dump(mode="json")
            )
        if action == "folder-setup":
            confirmation = FolderConfirmationInput.model_validate(body)
            return await self.client.request(
                "POST", "setup/folder", confirmation.model_dump(mode="json")
            )
        if action == "storage-default":
            selected_storage = DefaultStorageInput.model_validate(body)
            return await self.client.request(
                "POST", "setup/default", selected_storage.model_dump(mode="json")
            )
        if action == "setup":
            return (
                await self.client.library(LibraryCall(action="setup_device"))
            ).report
        if action == "plan":
            return await self.client.request("POST", "plans", body)
        if action == "sharing-plan":
            selected = SharingInput.model_validate(body)
            return await self.client.request(
                "POST",
                "plans",
                selected.model_dump(
                    mode="json",
                    exclude={"allow_peer_network", "peer_setup_id"}
                    if selected.kind != "peer_share"
                    else set(),
                ),
            )
        if action == "core-features":
            if body:
                raise ValueError("empty feature read required")
            return cast(dict[str, JsonValue], await check_core(self.client))
        if action == "sharing-reference":
            selected_job = SharingReferenceInput.model_validate(body)
            job = await self.client.request("GET", "jobs/" + selected_job.job_id)
            if (
                job.get("owner_id") != self.client.sharing_owner_id
                or job.get("kind") != "peer_share"
            ):
                raise CoreRefused("job_owner_changed")
            plan_id = job.get("plan_id")
            if (
                not isinstance(plan_id, str)
                or re.fullmatch(r"[0-9a-f]{64}", plan_id) is None
            ):
                raise CoreRefused("invalid_job_identity")
            plan = await self.client.request("GET", "plans/" + plan_id)
            copy_id, manifest_id = plan.get("copy_id"), plan.get("manifest_id")
            if plan.get("kind") != "peer_share" or any(
                not isinstance(value, str)
                or re.fullmatch(r"[0-9a-f]{64}", value) is None
                for value in (copy_id, manifest_id)
            ):
                raise CoreRefused("public_metadata_refused")
            return {"copy_id": copy_id, "manifest_id": manifest_id}
        if action == "delivery-plan":
            delivery = DeliveryInput.model_validate(body)
            return with_terms(
                await self.client.request(
                    "POST",
                    "plans",
                    delivery.model_dump(mode="json", exclude_unset=True),
                )
            )
        if action == "publisher-setup":
            if body:
                raise CoreRefused("invalid_submission")
            return await self.client.request("POST", "setup/publisher", {})
        if action in {"publication-source", "invitation-inspect", "receive-preview"}:
            field = {
                "publication-source": "copy_id",
                "invitation-inspect": "upload_id",
                "receive-preview": "job_id",
            }[action]
            identifier = body.get(field)
            width = 32 if field == "upload_id" else 64
            if (
                set(body) != {field}
                or not isinstance(identifier, str)
                or re.fullmatch(r"[0-9a-f]{" + str(width) + "}", identifier) is None
            ):
                raise CoreRefused("invalid_submission")
            if action == "receive-preview":
                job = await self.client.request("GET", "jobs/" + identifier)
                if (
                    job.get("owner_id") != self.client.sharing_owner_id
                    or job.get("kind") != "receive"
                ):
                    raise CoreRefused("job_owner_changed")
            path = (
                "copies/" + identifier + "/publication"
                if action == "publication-source"
                else "kit-uploads/" + identifier + "/invitation"
                if action == "invitation-inspect"
                else "jobs/" + identifier + "/invitation"
            )
            return await self.client.request("GET", path)
        if action in {"start", "resume-receive"}:
            job_id = body.get("job_id")
            if action == "resume-receive":
                if (
                    not isinstance(job_id, str)
                    or re.fullmatch(r"[0-9a-f]{64}", job_id) is None
                ):
                    raise CoreRefused("invalid_job_identity")
                body = {key: value for key, value in body.items() if key != "job_id"}
            if (
                not {"plan_id", "operation_id"}.issubset(body)
                or set(body)
                - {
                    "plan_id",
                    "operation_id",
                    "accept_owner_capture",
                    "allow_repository_code",
                    "restore_deleted",
                    "public_participation",
                    "accepted_terms",
                }
                or any(
                    type(body[key]) is not bool
                    for key in (
                        "accept_owner_capture",
                        "allow_repository_code",
                        "restore_deleted",
                        "public_participation",
                    )
                    if key in body
                )
            ):
                raise CoreRefused("invalid_submission")
            plan_id = body.get("plan_id")
            if (
                not isinstance(plan_id, str)
                or re.fullmatch(r"[0-9a-f]{64}", plan_id) is None
            ):
                raise CoreRefused("invalid_submission")
            selected_plan = await self.client.request("GET", "plans/" + plan_id)
            body = accepted_terms(selected_plan, body)
            owner = (
                self.client.sharing_owner_id
                if selected_plan.get("kind")
                in {
                    "mirror_import",
                    "http_share",
                    "torrent_share",
                    "peer_share",
                    "publish",
                    "receive",
                }
                else self.client.owner_id
            )
            if action == "resume-receive":
                if (
                    selected_plan.get("kind") != "receive"
                    or selected_plan.get("resume_job_id") != job_id
                ):
                    raise CoreRefused("invalid_submission")
                original = await self.client.request("GET", "jobs/" + cast(str, job_id))
                if (
                    original.get("owner_id") != self.client.sharing_owner_id
                    or original.get("kind") != "receive"
                ):
                    raise CoreRefused("job_owner_changed")
                return await self.client.request(
                    "POST",
                    "jobs/" + cast(str, job_id) + "/resume",
                    {**body, "owner_id": owner},
                )
            return await self.client.request(
                "POST", "jobs", {**body, "owner_id": owner}
            )
        if action == "cancel":
            job_id = body.get("job_id")
            if (
                set(body) != {"job_id"}
                or not isinstance(job_id, str)
                or len(job_id) != 64
                or any(c not in "0123456789abcdef" for c in job_id)
            ):
                raise CoreRefused("invalid_job_identity")
            return await self.client.cancel_job(job_id)
        if action == "upload-create":
            purpose = body.get("purpose", "kit")
            if (
                "size_bytes" not in body
                or set(body) - {"size_bytes", "purpose"}
                or not isinstance(purpose, str)
                or purpose not in {"kit", "invitation", "publication", "source"}
            ):
                raise CoreRefused("invalid_upload")
            return await self.client.request("POST", "kit-uploads", body)
        if action in {"upload-status", "upload-remove"}:
            upload_id = body.get("upload_id")
            if (
                set(body) != {"upload_id"}
                or not isinstance(upload_id, str)
                or re.fullmatch(r"[0-9a-f]{32}", upload_id) is None
            ):
                raise CoreRefused("invalid_upload")
            return await self.client.request(
                "GET" if action == "upload-status" else "DELETE",
                "kit-uploads/" + upload_id,
            )
        if action in {"reclaim", "work-preview", "reclaim-work"}:
            job_id = body.get("job_id")
            if (
                set(body) != {"job_id"}
                or not isinstance(job_id, str)
                or re.fullmatch(r"[0-9a-f]{64}", job_id) is None
            ):
                raise CoreRefused("invalid_job_identity")
            job = await self.client.request("GET", "jobs/" + job_id)
            permitted = {self.client.owner_id}
            if action != "reclaim":
                permitted.add(self.client.sharing_owner_id)
            if job.get("owner_id") not in permitted:
                raise CoreRefused("job_owner_changed")
            if action == "work-preview":
                return await self.client.request(
                    "GET", "jobs/" + job_id + "/temporary-files"
                )
            return await self.client.request(
                "POST",
                "jobs/"
                + job_id
                + "/"
                + ("reclaim" if action == "reclaim" else "reclaim-work"),
                {},
            )
        if action == "retry-plan":
            job_id = body.get("job_id")
            if (
                set(body) != {"job_id"}
                or not isinstance(job_id, str)
                or re.fullmatch(r"[0-9a-f]{64}", job_id) is None
            ):
                raise CoreRefused("invalid_job_identity")
            job = await self.client.request("GET", "jobs/" + job_id)
            if job.get("owner_id") != self.client.owner_id:
                raise CoreRefused("job_owner_changed")
            previous = await self.client.request(
                "GET", "plans/" + cast(str, job["plan_id"])
            )
            return await self.client.request(
                "POST",
                "plans",
                {
                    key: previous[key]
                    for key in (
                        "kind",
                        "location_id",
                        "model_id",
                        "generation_id",
                        "copy_id",
                        "upload_id",
                        "historical",
                    )
                    if previous.get(key) is not None
                },
            )
        if action.startswith("library"):
            parsed = urlsplit(action)
            if parsed.path != "library" or (
                parsed.query and not parsed.query.startswith("offset=")
            ):
                raise CoreRefused("invalid_page")
            offset = int(parsed.query.removeprefix("offset=") or "0")
            report = (await self.client.library(LibraryCall(offset=offset))).report
            if self.startup is not None:
                report["managed_storage"] = True
            self._find_available = report.get("sovereign_find") == "sovereign.find.v1"
            return report
        raise CoreRefused("unknown_control")


class _Handler(http.server.BaseHTTPRequestHandler):
    # Largest request body the screen ever accepts (a kit upload chunk).
    BODY_LIMIT = 4 * 1024 * 1024
    _body_read = False

    def log_message(self, format: str, *args: object) -> None:
        """Keep ticket paths, operator addresses and model choices out of logs."""

    def parse_request(self) -> bool:
        self._body_read = False
        return super().parse_request()

    def _read_body(self, length: int) -> bytes:
        self._body_read = True
        return self.rfile.read(length)

    def _discard_body(self) -> None:
        """Read a refused request's bounded body before replying.

        Closing a socket with unread received bytes makes Windows send a reset
        that can discard the reply before the browser reads it, so a refusal
        would arrive as a dropped connection instead of its status.
        """
        if self._body_read:
            return
        self._body_read = True
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if not 0 < length <= self.BODY_LIMIT:
            if length:
                self.close_connection = True
            return
        previous = self.connection.gettimeout()
        try:
            self.connection.settimeout(2)
            while length > 0:
                part = self.rfile.read(min(length, 65536))
                if not part:
                    break
                length -= len(part)
        except OSError:
            pass
        finally:
            self.connection.settimeout(previous)
            self.close_connection = True

    def _reply(
        self,
        status: int,
        data: bytes,
        content_type: str = "application/json",
        *,
        attachment: int | None = None,
    ) -> None:
        """Send a bounded reply with fixed security headers.

        ``attachment`` makes the browser save the reply as
        ``Sovereign-bucket-<12 hex digits>.foxhandoff``. The name is formatted
        from a 48-bit integer under a fixed template, so no request text can
        reach the header (no CR/LF, quotes or other separators).
        """
        self._discard_body()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        if attachment is not None:
            if not 0 <= attachment < 1 << 48:
                raise ValueError("attachment name out of range")
            self.send_header(
                "Content-Disposition",
                f'attachment; filename="Sovereign-bucket-{attachment:012x}.foxhandoff"',
            )
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            (
                "default-src 'self'; script-src 'self'; style-src 'self'; "
                "connect-src 'self'; img-src 'self' data:; "
                "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
            ),
        )
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _app(self) -> tuple[LibraryServer, str] | None:
        server = cast(_Server, self.server)
        app = server.app
        host = self.headers.get("Host", "")
        allowed = {
            f"127.0.0.1:{server.server_port}",
            f"localhost:{server.server_port}",
            f"{app.advertised_host()}:{server.server_port}",
        }
        if (
            not app.peer_allowed(self.client_address[0])
            or host not in allowed
            or not self.path.startswith(app.prefix)
        ):
            self._reply(403, b'{"error":"operator_screen_required"}')
            return None
        if self.headers.get("Origin") not in {None, "http://" + host}:
            self._reply(403, b'{"error":"same_origin_required"}')
            return None
        return app, self.path[len(app.prefix) :]

    def do_GET(self) -> None:
        """Serve bounded static assets or the exact private inventory read."""
        selected = self._app()
        if selected is None:
            return
        app, relative = selected
        if re.fullmatch(r"api/desktop-kit/[0-9a-f]{64}", relative):
            self._local_download(app, relative.rsplit("/", 1)[1])
            return
        if re.fullmatch(r"api/desktop-handoff/[0-9a-f]{64}", relative):
            self._local_download(app, relative.rsplit("/", 1)[1], handoff=True)
            return
        bucket_handoff = re.fullmatch(
            r"api/desktop-bucket-handoff/([0-9a-f]{64})", relative
        )
        if bucket_handoff is not None:
            if app.startup is not None:
                self._reply(403, b'{"error":"operator_screen_required"}')
            else:
                identity = bucket_handoff[1]
                self._metadata(
                    app,
                    "GET",
                    "desktop-bucket-handoff/" + identity,
                    # Only a number derived from the validated identity names
                    # the file; the request text never reaches a header.
                    attachment=int(identity[:12], 16),
                )
            return
        if re.fullmatch(r"api/desktop-public-review/[0-9a-f]{64}", relative):
            if app.startup is not None:
                self._reply(403, b'{"error":"operator_screen_required"}')
            else:
                self._metadata(app, "GET", relative[4:])
            return
        if re.fullmatch(r"api/mirror-kit/[0-9a-f]{64}", relative):
            self._mirror_download(app, relative.rsplit("/", 1)[1])
            return
        if re.fullmatch(r"api/manifest/[0-9a-f]{64}", relative):
            self._metadata(
                app, "GET", "plans/" + relative.rsplit("/", 1)[1] + "/public-manifest"
            )
            return
        if re.fullmatch(r"api/trust/[0-9a-f]{64}", relative):
            self._trust(app, relative.rsplit("/", 1)[1])
            return
        if re.fullmatch(r"api/torrent/[0-9a-f]{64}", relative):
            self._download(app, relative.rsplit("/", 1)[1], torrent=True)
            return
        if re.fullmatch(r"api/download/[0-9a-f]{64}", relative):
            self._download(app, relative.rsplit("/", 1)[1])
            return
        if relative == "api/library" or relative.startswith("api/library?"):
            self._control(app, relative.removeprefix("api/"), {})
            return
        if relative == "api/library-host":
            self._library_host(app)
            return
        name = relative or "index.html"
        if (
            "?" in name
            or "\\" in name
            or any(part in {"", ".", ".."} for part in name.split("/"))
        ):
            self._reply(404, b'{"error":"not_found"}')
            return
        if name not in STATIC_ASSETS:
            self._reply(404, b'{"error":"not_found"}')
            return
        path = app.static.joinpath(name)
        if not path.is_file():
            self._reply(404, b'{"error":"not_found"}')
            return
        data = path.read_bytes()
        if len(data) > STATIC_ASSET_LIMIT:
            self._reply(413, b'{"error":"asset_too_large"}')
            return
        self._reply(
            200,
            data,
            STATIC_ASSETS[name]
            or mimetypes.guess_type(name)[0]
            or "application/octet-stream",
        )

    def do_POST(self) -> None:
        """Require same-origin typed JSON controls; no cross-origin action form."""
        selected = self._app()
        if selected is None:
            return
        app, relative = selected
        invitation = re.fullmatch(r"api/invitation/([0-9a-f]{64})", relative)
        handoff = re.fullmatch(r"api/handoff/([0-9a-f]{64})", relative)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if (
                self.headers.get("X-Preservation-Action") != "operator"
                or self.headers.get_content_type() != "application/json"
                or not 0 < length <= 65536
                or (
                    invitation is None
                    and handoff is None
                    and relative
                    not in {
                        "api/peer-read",
                        "api/core-features",
                        "api/desktop-find-page",
                        "api/library-drives",
                        "api/library-review",
                        "api/library-choose",
                        "api/library-create",
                        "api/managed-use-review",
                        "api/managed-use-place",
                        "api/managed-use-status",
                        "api/desktop-search",
                        "api/desktop-hub-consent",
                        "api/desktop-hub-search",
                        "api/desktop-held-refresh",
                        "api/desktop-held-search",
                        "api/desktop-hub-review",
                        "api/desktop-pirate-face-consent",
                        "api/desktop-pirate-face-swarm",
                        "api/desktop-sovereign-swarm",
                        "api/desktop-openface-swarm",
                        "api/desktop-openface-tracker",
                        "api/desktop-pirate-face-tracker",
                        "api/desktop-browse-sources",
                        "api/desktop-openface-source",
                        "api/desktop-openface-search",
                        "api/desktop-openface-link",
                        "api/desktop-openface-review",
                        "api/desktop-openface-cancel",
                        "api/desktop-openface-cache-clear",
                        "api/desktop-pirate-face-search",
                        "api/desktop-pirate-face-review",
                        "api/desktop-pirate-face-rescue",
                        "api/desktop-hub-token-set",
                        "api/desktop-hub-token-remove",
                        "api/desktop-update-check",
                        "api/desktop-copy-search",
                        "api/desktop-copy-recovery-info",
                        "api/desktop-job-read",
                        "api/desktop-activity-remove",
                        "api/desktop-copy-remove",
                        "api/desktop-source-read",
                        "api/desktop-source-search",
                        "api/desktop-source-review",
                        "api/desktop-handoff-review",
                        "api/desktop-backup-read",
                        "api/desktop-backup-review",
                        "api/desktop-backup-setup",
                        "api/desktop-adopt-discover",
                        "api/desktop-adopt-review",
                        "api/desktop-adopt-confirm-origin",
                        "api/desktop-resolve-input",
                        "api/desktop-impact-read",
                        "api/desktop-runtimes-detect",
                        "api/desktop-runtime-handoff",
                        "api/desktop-skulk-access",
                        "api/desktop-skulk",
                        "api/desktop-skulk-permission",
                        "api/desktop-skulk-start",
                        "api/desktop-car-export",
                        "api/desktop-hf-mirror-review",
                        "api/desktop-hf-mirror-publish",
                        "api/desktop-collection-plan",
                        "api/desktop-portable-drive-export",
                        "api/desktop-portable-drive-verify",
                        "api/desktop-backup-forget",
                        "api/desktop-folder-choose",
                        "api/desktop-adopt-folder-choose",
                        "api/desktop-library-folder-choose",
                        "api/desktop-library-review",
                        "api/desktop-library-setup",
                        "api/desktop-library-use-home",
                        "api/desktop-library-move",
                        "api/desktop-library-move-stop",
                        "api/desktop-sharing-read",
                        "api/desktop-sharing-review",
                        "api/desktop-sharing-work-remove",
                        "api/desktop-community-read",
                        "api/desktop-community-openface-models",
                        "api/desktop-community-openface-files",
                        "api/desktop-community-openface-review",
                        "api/desktop-community-openface-approve",
                        "api/desktop-community-openface-stop",
                        "api/desktop-community-openface-stop-all",
                        "api/desktop-community-configure",
                        "api/desktop-community-choose",
                        "api/desktop-community-asked",
                        "api/desktop-community-bucket-connect",
                        "api/desktop-community-bucket-disconnect",
                        "api/desktop-community-bucket-contents",
                        "api/desktop-community-bucket-keys",
                        "api/desktop-community-check-address",
                        "api/desktop-source-follow",
                        "api/desktop-source-remove",
                        "api/desktop-source-reference",
                        "api/desktop-refresh",
                        "api/desktop-plan",
                        "api/desktop-reveal",
                        "api/desktop-start",
                        "api/desktop-cancel",
                        "api/desktop-upload-create",
                        "api/desktop-upload-status",
                        "api/desktop-upload-remove",
                        "api/mirror-copy-review",
                        "api/mirror-read",
                        "api/mirror-openface",
                        "api/mirror-history",
                        "api/mirror-start",
                        "api/mirror-observe",
                        "api/mirror-stop",
                        "api/mirror-selection",
                        "api/mirror-retained-review",
                        "api/mirror-kit-latest",
                        "api/mirror-recovery-latest",
                        "api/mirror-prepare",
                        "api/mirror-recover",
                        "api/mirror-kit-remove",
                        "api/mirror-share-read",
                        "api/mirror-share-review",
                        "api/mirror-share-start",
                        "api/mirror-share-stop",
                        "api/peer-setup",
                        "api/peer-runtime-read",
                        "api/peer-runtime-start",
                        "api/peer-runtime-stop",
                        "api/discovery-read",
                        "api/discovery-search",
                        "api/discovery-start",
                        "api/discovery-observe",
                        "api/discovery-cancel",
                        "api/source-review",
                        "api/source-follow",
                        "api/source-remove",
                        "api/setup",
                        "api/folder-choose",
                        "api/folder-review",
                        "api/folder-setup",
                        "api/storage-default",
                        "api/plan",
                        "api/sharing-plan",
                        "api/sharing-reference",
                        "api/start",
                        "api/cancel",
                        "api/upload-create",
                        "api/upload-status",
                        "api/upload-remove",
                        "api/retry-plan",
                        "api/reclaim",
                        "api/work-preview",
                        "api/reclaim-work",
                        "api/delivery-plan",
                        "api/publisher-setup",
                        "api/publication-source",
                        "api/invitation-inspect",
                        "api/receive-preview",
                        "api/resume-receive",
                    }
                )
            ):
                raise ValueError("invalid control")
            body: JsonValue = json.loads(self._read_body(length))
            if not isinstance(body, dict):
                raise ValueError("invalid object")
        except (ValueError, OSError):
            self._reply(400, b'{"error":"invalid_control"}')
            return
        if handoff is not None:
            try:
                if set(body) not in ({"mirrors"}, {"sharing_job_id"}):
                    raise ValueError("one handoff route required")
                value = HandoffInput.model_validate(body)
                if not value.mirrors and value.sharing_job_id is None:
                    raise ValueError("handoff route required")
            except ValueError:
                self._reply(400, b'{"error":"invalid_control"}')
                return
            self._metadata(
                app,
                "POST",
                "public-copies/" + handoff[1] + "/handoff",
                value.model_dump(mode="json", exclude_unset=True),
            )
            return
        if invitation is not None:
            if set(body) != {"mirrors"}:
                self._reply(400, b'{"error":"invalid_control"}')
                return
            self._metadata(
                app, "POST", "public-copies/" + invitation[1] + "/invitation", body
            )
            return
        if relative.startswith(("api/library-", "api/managed-use-")):
            # _app already checked the peer against the SDK's managed screen
            # policy, the ticket, Host and Origin. Never relay a proxy's request
            # to the private local Core connection as a direct operator.
            if self._proxied_screen():
                self._reply(403, b'{"error":"direct_operator_required"}')
                return
        if relative.startswith("api/library-"):
            if app.startup is None:
                self._reply(403, b'{"error":"direct_operator_required"}')
                return
            if relative == "api/library-choose" and not self._local_screen():
                self._reply(409, b'{"error":"folder_picker_not_local"}')
                return
            if relative == "api/library-create":
                current = self._storage_host(app)
                if current is None:
                    return
                if current["revision"] != body.get("expected_revision"):
                    self._reply(409, b'{"error":"library_host_changed"}')
                    return
                if current["state"] != "unconfigured" and (
                    current["storage_access"] == "read"
                    or current["install_id"] != body.get("install_id")
                ):
                    self._reply(403, b'{"error":"storage_host_required"}')
                    return
        if relative in {
            "api/setup",
            "api/folder-choose",
            "api/folder-review",
            "api/folder-setup",
            "api/storage-default",
        }:
            # Recheck on every change. Never trust a screen's earlier permission
            # or allow a picker to open on a different computer.
            if app.startup is not None:
                store = self._storage_host(app)
                if store is None:
                    return
                access = store["storage_access"]
                if access == "read":
                    self._reply(403, b'{"error":"storage_host_required"}')
                    return
                if relative == "api/folder-choose" and access != "local":
                    self._reply(409, b'{"error":"folder_picker_not_local"}')
                    return
            elif relative == "api/folder-choose" and not self._local_screen():
                self._reply(409, b'{"error":"folder_picker_not_local"}')
                return
        self._control(app, relative.removeprefix("api/"), body)

    def _proxied_screen(self) -> bool:
        return len(self.headers.get_all("Origin", [])) > 1 or any(
            name.lower()
            in {"forwarded", "x-real-ip", "cf-connecting-ip", "true-client-ip"}
            or name.lower().startswith("x-forwarded-")
            for name in self.headers
        )

    def _local_screen(self) -> bool:
        peer = ipaddress.ip_address(self.client_address[0])
        return peer.is_loopback or peer == ipaddress.ip_address(
            self.connection.getsockname()[0]
        )

    def _storage_access(self, placement: LibraryPlacement) -> str:
        """Only a direct screen on the Library computer may change its settings."""
        host = placement.host
        if placement.state != "ready" or not host or self._proxied_screen():
            return "read"
        if host.this_node:
            return "local" if self._local_screen() else "read"
        if not self._local_screen() and host.dashboard_url:
            try:
                url = urlsplit(host.dashboard_url)
                address = ipaddress.ip_address(url.hostname or "")
                if (
                    url.scheme in {"http", "https"}
                    and url.username is None
                    and not address.is_loopback
                    and address == ipaddress.ip_address(self.client_address[0])
                ):
                    return "manual"
            except ValueError:
                pass
        return "read"

    def _library_host(self, app: LibraryServer) -> None:
        """Expose only this Library's state and the controls allowed on this screen."""
        value = self._storage_host(app)
        if value is not None:
            self._reply(200, json.dumps(value).encode(), "application/json")

    def _storage_host(self, app: LibraryServer) -> dict[str, JsonValue] | None:
        future = asyncio.run_coroutine_threadsafe(app.client.library_host(), app.loop)
        try:
            placement = future.result(timeout=12)
            access = self._storage_access(placement)
            return {
                "state": placement.state,
                "revision": placement.revision,
                "name": placement.host.name if placement.host else None,
                "storage_access": access,
                "can_choose": app.startup is not None
                and not self._proxied_screen()
                and placement.state == "unconfigured",
                "install_id": placement.host.install_id if placement.host else None,
                "computers": [
                    {
                        **c.model_dump(
                            mode="json", exclude={"this_node", "dashboard_url"}
                        ),
                        "can_pick": c.this_node
                        and self._local_screen()
                        and not self._proxied_screen(),
                    }
                    for c in placement.computers
                ],
                "other_libraries": [
                    c.model_dump(mode="json") for c in placement.other_libraries
                ],
            }
        except concurrent.futures.TimeoutError:
            _ = future.cancel()
            self._reply(503, b'{"error":"host_unavailable"}')
        except (CoreRefused, ValueError, OSError) as error:
            code = str(error) if isinstance(error, CoreRefused) else "host_unavailable"
            self._reply(409, json.dumps({"error": code}).encode())
        return None

    def _metadata(
        self,
        app: LibraryServer,
        method: str,
        path: str,
        body: dict[str, JsonValue] | None = None,
        *,
        attachment: int | None = None,
    ) -> None:
        """Serve bounded public metadata; the private screen URL is never shared.

        ``attachment`` makes the browser save the reply (see ``_reply``).
        """
        future = asyncio.run_coroutine_threadsafe(
            app.client.metadata(method, path, body), app.loop
        )
        try:
            data = future.result(timeout=12)
            if attachment is not None:
                self._reply(
                    200, data, "application/octet-stream", attachment=attachment
                )
                return
            self._reply(200, data, "application/json")
        except concurrent.futures.TimeoutError:
            _ = future.cancel()
            self._reply(503, b'{"error":"host_unavailable"}')
        except (CoreRefused, ValueError, OSError) as error:
            code = str(error) if isinstance(error, CoreRefused) else "host_unavailable"
            self._reply(409, json.dumps({"error": code}).encode())

    def do_PUT(self) -> None:
        """Proxy one bounded binary chunk separately from SDK/control JSON."""
        selected = self._app()
        if selected is None:
            return
        app, relative = selected
        future: concurrent.futures.Future[dict[str, JsonValue]] | None = None
        match = re.fullmatch(
            r"api/upload/([0-9a-f]{32})\?offset=([0-9]{1,13})", relative
        )
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if (
                match is None
                or self.headers.get("X-Preservation-Action") != "operator"
                or self.headers.get_content_type() != "application/octet-stream"
                or not 0 < length <= 4 * 1024 * 1024
            ):
                raise ValueError("invalid kit chunk")
            content = self._read_body(length)
            if len(content) != length:
                raise ValueError("truncated chunk")
            future = asyncio.run_coroutine_threadsafe(
                app.client.request(
                    "PUT",
                    "kit-uploads/" + match[1] + "?offset=" + match[2],
                    content=content,
                ),
                app.loop,
            )
            result = future.result(timeout=12)
            self._reply(200, json.dumps(result).encode())
        except concurrent.futures.TimeoutError:
            if future is not None:
                _ = future.cancel()
            self._reply(503, b'{"error":"host_unavailable"}')
        except CoreRefused as error:
            self._reply(409, json.dumps({"error": str(error)}).encode())
        except (ValueError, OSError):
            self._reply(409, b'{"error":"kit_transfer_refused"}')

    def _trust(self, app: LibraryServer, copy_id: str) -> None:
        """Download only public verification material; never a private key."""
        try:
            future = asyncio.run_coroutine_threadsafe(
                app.client.request("GET", "public-copies/" + copy_id + "/trust"),
                app.loop,
            )
            encoded = json.dumps(future.result(timeout=12)).encode()
            self._reply(200, encoded, "application/json")
        except (CoreRefused, ValueError, OSError, concurrent.futures.TimeoutError):
            self._reply(409, b'{"error":"public_copy_unavailable"}')

    def do_HEAD(self) -> None:
        """Inspect a sealed retained kit through the same private screen scope."""
        selected = self._app()
        if selected is None:
            return
        app, relative = selected
        if re.fullmatch(r"api/mirror-kit/[0-9a-f]{64}", relative):
            self._mirror_download(app, relative.rsplit("/", 1)[1], head=True)
            return
        self._reply(404, b'{"error":"not_found"}')

    def _mirror_download(
        self, app: LibraryServer, job_id: str, *, head: bool = False
    ) -> None:
        """Stream a sealed own-job artifact with bounded IO and exact resume.

        Validate ownership, seal and every response header before sending any
        artifact headers. Core owns the descriptor/fingerprint check; this bridge
        never buffers or rehashes a complete kit, or grants recipient trust.
        """
        started = False
        future = asyncio.run_coroutine_threadsafe(
            prepared_mirror_kit(app.client, job_id), app.loop
        )
        try:
            kit = future.result(timeout=12)
            etag = '"sha256-' + kit.sha256 + '"'
            headers = {"Accept-Encoding": "identity"}
            byte_range = None if head else self.headers.get("Range")
            if_range = self.headers.get("If-Range")
            if byte_range is not None:
                if (
                    len(byte_range) > 160
                    or re.fullmatch(r"bytes=[0-9]*-[0-9]*", byte_range) is None
                ):
                    raise CoreRefused("invalid_range")
                headers["Range"] = byte_range
            if if_range is not None:
                if len(if_range) > 160:
                    raise CoreRefused("invalid_range")
                headers["If-Range"] = if_range
            requested = byte_range if if_range in {None, etag} else None
            expected: tuple[int, int] | None = (0, kit.size_bytes)
            if requested is not None:
                first_text, last_text = requested.removeprefix("bytes=").split("-")
                if first_text:
                    first = int(first_text)
                    end = (
                        min(kit.size_bytes, int(last_text) + 1)
                        if last_text
                        else kit.size_bytes
                    )
                    expected = (first, end) if first < end else None
                else:
                    suffix = int(last_text or "0")
                    expected = (
                        (max(0, kit.size_bytes - suffix), kit.size_bytes)
                        if suffix
                        else None
                    )
            with (
                httpx.Client(
                    base_url=app.client.http.base_url,
                    trust_env=False,
                    follow_redirects=False,
                    timeout=30,
                ) as transfer,
                transfer.stream(
                    "HEAD" if head else "GET",
                    "/preservation/mirror/kits/" + job_id,
                    headers=headers,
                ) as response,
            ):
                content_range = response.headers.get("Content-Range")
                if response.status_code == 416:
                    if (
                        expected is not None
                        or content_range != f"bytes */{kit.size_bytes}"
                    ):
                        raise CoreRefused("invalid_range")
                    self.send_response(416)
                    self.send_header("Content-Range", content_range)
                    self.send_header("Content-Length", "0")
                    self.send_header("Cache-Control", "private, no-store")
                    self.send_header("Referrer-Policy", "no-referrer")
                    self.end_headers()
                    return
                if (
                    response.status_code not in {200, 206}
                    or response.headers.get("ETag") != etag
                    or response.headers.get("Content-Encoding")
                    not in {None, "identity"}
                ):
                    raise CoreRefused("kit_download_refused")
                length = int(response.headers.get("Content-Length", "0"))
                if response.status_code == 200:
                    if (
                        requested is not None
                        or length != kit.size_bytes
                        or content_range is not None
                    ):
                        raise CoreRefused("invalid_kit_length")
                else:
                    match = re.fullmatch(
                        r"bytes ([0-9]{1,16})-([0-9]{1,16})/([0-9]{1,16})",
                        content_range or "",
                    )
                    if match is None or byte_range is None or head:
                        raise CoreRefused("invalid_range")
                    first, last, total = map(int, match.groups())
                    if not (
                        total == kit.size_bytes
                        and 0 <= first <= last < total
                        and expected == (first, last + 1)
                        and length == last - first + 1
                        and (if_range is None or if_range == etag)
                    ):
                        raise CoreRefused("invalid_range")
                self.send_response(response.status_code)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Length", str(length))
                self.send_header(
                    "Content-Disposition",
                    'attachment; filename="sovereign-'
                    + kit.manifest_id[:12]
                    + '.foxkit"',
                )
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("ETag", etag)
                self.send_header("Cache-Control", "private, no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Content-Type-Options", "nosniff")
                if content_range is not None:
                    self.send_header("Content-Range", content_range)
                self.end_headers()
                started = True
                if head:
                    return
                sent = 0
                for chunk in response.iter_raw(chunk_size=1024**2):
                    sent += len(chunk)
                    if sent > length:
                        raise CoreRefused("kit_length_changed")
                    self.wfile.write(chunk)
                if sent != length:
                    self.close_connection = True
        except (ValueError, OSError, httpx.HTTPError, concurrent.futures.TimeoutError):
            _ = future.cancel()
            if not started:
                self._reply(409, b'{"error":"kit_download_refused"}')
            self.close_connection = True

    def _local_download(
        self, app: LibraryServer, job_id: str, *, handoff: bool = False
    ) -> None:
        """Stream an independent own-job kit or handoff through its private ticket."""
        if app.startup is not None:
            self._reply(403, b'{"error":"operator_screen_required"}')
            return
        future = asyncio.run_coroutine_threadsafe(
            app.client.local_handoff(job_id)
            if handoff
            else app.client.local_artifact(job_id),
            app.loop,
        )
        try:
            stream = future.result(timeout=12)
        except (ValueError, OSError, CoreRefused, concurrent.futures.TimeoutError):
            self._reply(409, b'{"error":"kit_not_ready"}')
            return
        import os

        with stream:
            length = os.fstat(stream.fileno()).st_size
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(length))
            self.send_header(
                "Content-Disposition",
                'attachment; filename="Sovereign-sharing.foxhandoff"'
                if handoff
                else 'attachment; filename="Sovereign-recovery.foxkit"',
            )
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            try:
                while chunk := stream.read(256 * 1024):
                    self.wfile.write(chunk)
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                return

    def _download(
        self, app: LibraryServer, job_id: str, *, torrent: bool = False
    ) -> None:
        """Stream a completed own-job kit without buffering it in the UI child."""
        started = False
        try:
            future = asyncio.run_coroutine_threadsafe(
                app.client.request("GET", "jobs/" + job_id), app.loop
            )
            job = future.result(timeout=12)
            if (
                job.get("owner_id")
                not in {app.client.owner_id, app.client.sharing_owner_id}
                or job.get("kind") != ("torrent_share" if torrent else "kit_export")
                or (not torrent and job.get("state") != "succeeded")
            ):
                raise CoreRefused("kit_not_ready")
            headers = {"Accept-Encoding": "identity"}
            byte_range = self.headers.get("Range")
            if byte_range is not None:
                if re.fullmatch(r"bytes=[0-9]{0,13}-[0-9]{0,13}", byte_range) is None:
                    raise CoreRefused("invalid_range")
                headers["Range"] = byte_range
            with (
                httpx.Client(
                    base_url=app.client.http.base_url,
                    trust_env=False,
                    follow_redirects=False,
                    timeout=30,
                ) as transfer,
                transfer.stream(
                    "GET",
                    "/preservation/" + ("torrents/" if torrent else "kits/") + job_id,
                    headers=headers,
                ) as response,
            ):
                if response.status_code not in {200, 206} or response.headers.get(
                    "Content-Encoding"
                ) not in {None, "identity"}:
                    raise CoreRefused("kit_download_refused")
                length = int(response.headers.get("Content-Length", "0"))
                if not 0 < length <= (8 * 1024**2 if torrent else 8 * 1024**4):
                    raise CoreRefused("invalid_kit_length")
                self.send_response(response.status_code)
                self.send_header(
                    "Content-Type",
                    "application/x-bittorrent"
                    if torrent
                    else "application/octet-stream",
                )
                self.send_header("Content-Length", str(length))
                self.send_header(
                    "Content-Disposition",
                    'attachment; filename="'
                    + ("model-" if torrent else "recovery-")
                    + job_id
                    + ('.torrent"' if torrent else '.foxkit"'),
                )
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Content-Type-Options", "nosniff")
                if response.status_code == 206:
                    content_range = response.headers.get("Content-Range", "")
                    if (
                        re.fullmatch(
                            r"bytes [0-9]{1,13}-[0-9]{1,13}/[0-9]{1,13}", content_range
                        )
                        is None
                    ):
                        raise CoreRefused("invalid_range")
                    self.send_header("Content-Range", content_range)
                self.end_headers()
                started = True
                sent = 0
                for chunk in response.iter_raw(chunk_size=1024 * 1024):
                    sent += len(chunk)
                    if sent > length:
                        raise CoreRefused("kit_length_changed")
                    self.wfile.write(chunk)
                if sent != length:
                    self.close_connection = True
        except (
            CoreRefused,
            ValueError,
            OSError,
            httpx.HTTPError,
            concurrent.futures.TimeoutError,
        ):
            if not started:
                self._reply(409, b'{"error":"kit_download_refused"}')
            self.close_connection = True

    def _control(
        self, app: LibraryServer, action: str, body: dict[str, JsonValue]
    ) -> None:
        future = asyncio.run_coroutine_threadsafe(app.dispatch(action, body), app.loop)
        try:
            result = future.result(timeout=CONTROL_TIMEOUTS.get(action, 12))
            encoded = json.dumps(result, separators=(",", ":")).encode()
            limit = (
                LARGE_CONTROL_RESPONSE_LIMIT
                if action in LARGE_CONTROL_ACTIONS
                else 65536
            )
            if len(encoded) > limit:
                raise CoreRefused("host_response_too_large")
            self._reply(200, encoded)
        except concurrent.futures.TimeoutError:
            _ = future.cancel()
            self._reply(503, b'{"error":"host_unavailable"}')
        except (CoreRefused, ValueError, OSError) as error:
            code = str(error) if isinstance(error, CoreRefused) else "host_unavailable"
            self._reply(409, json.dumps({"error": code}).encode())
