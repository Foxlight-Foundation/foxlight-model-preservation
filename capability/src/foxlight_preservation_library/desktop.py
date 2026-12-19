"""Independent Sovereign Library; public core owns jobs without Skulk or an SDK."""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import shutil
import subprocess
import sys
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO, NoReturn

import httpx
from pydantic import JsonValue

from .client import CoreClient, CoreRefused
from .contracts import HostReport, LibraryCall
from .server import LibraryServer
from .stopping import stop_on_signals, stop_when_input_closes


class DesktopClient(CoreClient):
    """Adapt local public-core ownership to the same ticket-scoped view server."""

    def __init__(
        self,
        home: Path,
        *,
        skulk_transport: Callable[[bytes], bytes] | None = None,
        link_root: Path | None = None,
    ) -> None:
        # Optional import: managed Library remains usable with Core alone.
        from foxlight_model_preservation.local_host.owner import LocalOwner

        self._connection = None
        if link_root is not None:
            from .skulk_connection import SkulkConnection

            self._connection = SkulkConnection(home, link_root)
            skulk_transport = self._connection.exchange
        self.owner = (
            LocalOwner(home)
            if skulk_transport is None
            else LocalOwner(home, skulk_transport=skulk_transport)
        )
        self.owner_id = "sovereign-local"
        self.sharing_owner_id = "sovereign-local-sharing"
        self.discovery_owner_id = "sovereign-local-discovery"
        self.mirror_owner_id = "sovereign-local-mirror"
        self._picker: asyncio.subprocess.Process | None = None
        self._picker_lock = asyncio.Lock()
        self._closing = False
        self.http = httpx.AsyncClient(
            base_url="http://sovereign.invalid",
            transport=httpx.MockTransport(lambda _: httpx.Response(403)),
            trust_env=False,
        )

    async def library(self, call: LibraryCall) -> HostReport:
        """Read local receipts without probing or configuring Skulk Core."""
        from foxlight_model_preservation.models import PreservationError

        try:
            page = await asyncio.to_thread(self.owner.read, call.offset)
            if self._connection:
                page["skulk_access"] = await asyncio.to_thread(
                    self._connection.connected
                )
            return HostReport(report=page)
        except PreservationError as error:
            self._refuse(error)

    async def request(
        self,
        method: str,
        path: str,
        body: dict[str, JsonValue] | None = None,
        *,
        content: bytes | None = None,
    ) -> dict[str, JsonValue]:
        """Forward only explicit independent controls or bounded kit chunks."""
        from foxlight_model_preservation.models import PreservationError

        try:
            if method == "POST" and path == "desktop-folder-choose" and body == {}:
                return await self._choose_folder()
            if (
                method == "POST"
                and path == "desktop-library-folder-choose"
                and body == {}
            ):
                return await self._choose_folder(library=True)
            if (
                method == "POST"
                and path == "desktop-adopt-folder-choose"
                and body == {}
            ):
                return await self._choose_folder(raw=True)
            if (
                method == "POST"
                and path == "desktop-reveal"
                and body is not None
                and set(body) == {"job_id"}
            ):
                output = await asyncio.to_thread(
                    self.owner.artifact_directory, str(body["job_id"])
                )
                if not output.is_dir():
                    raise CoreRefused("reveal_unavailable")
                try:
                    await asyncio.to_thread(_reveal_directory, output)
                except (OSError, subprocess.SubprocessError) as error:
                    raise CoreRefused("reveal_unavailable") from error
                return {"opened": True}
            if method == "POST" and self._connection is not None:
                if path == "desktop-skulk-access":
                    return await asyncio.to_thread(
                        self._connection.permission, body or {}
                    )
                if path == "desktop-runtimes-detect" and not body:
                    result = await asyncio.to_thread(
                        self.owner.control, "runtimes-detect", {}
                    )
                    result["connection_offer"] = self._connection.offer()
                    return result
            if method == "POST" and path.startswith("desktop-"):
                return await asyncio.to_thread(self.owner.control, path[8:], body or {})
            upload = re.fullmatch(
                r"kit-uploads/([0-9a-f]{32})\?offset=([0-9]{1,13})", path
            )
            if method == "PUT" and upload and content is not None:
                return await asyncio.to_thread(
                    self.owner.upload, upload[1], int(upload[2]), content
                )
            raise CoreRefused("sovereign_operation_unavailable")
        except PreservationError as error:
            self._refuse(error)

    @staticmethod
    def _refuse(error: Exception) -> NoReturn:
        code = str(error)
        allowed = {
            "complete_signed_file_map_required",
            "complete_signed_companion_map_required",
            "hub_search_not_enabled",
            "hub_access_required",
            "hub_not_found",
            "hub_rate_limited",
            "hub_unavailable",
            "hub_metadata_invalid",
            "hub_metadata_too_large",
            "hub_repository_invalid",
            "hub_revision_invalid",
            "hub_revision_mismatch",
            "hub_file_unknown",
            "hub_file_changed",
            "hub_small_files_too_large",
            "hub_selection_empty",
            "hub_token_invalid",
            "held_copy_unavailable",
            "held_copy_needs_swarm",
            "held_origin_acknowledgement_required",
            "update_check_unavailable",
            "held_copy_origin_unknown",
            "held_manifest_mismatch",
            "held_manifest_unsupported",
            "hub_keychain_unavailable",
            "openface_sharing_consent_required",
            "openface_sharing_plan_changed",
            "openface_sharing_copy_unavailable",
            "openface_sharing_copy_unreadable",
            "openface_sharing_revision_differs",
            "openface_sharing_file_differs",
            "openface_sharing_no_held_files",
            "openface_sharing_not_enabled",
            "openface_sharing_metadata_limit",
            "openface_sharing_disk_full",
            "openface_sharing_unknown",
            "openface_source_invalid",
            "openface_source_changed",
            "openface_search_not_enabled",
            "openface_busy_try_again",
            "openface_cancelled",
            "openface_deadline_exceeded",
            "openface_metadata_budget_exceeded",
            "openface_link_ambiguous",
            "openface_not_cached",
            "openface_cache_invalid",
            "openface_cache_capacity",
            "openface_cache_storage_unavailable",
            "openface_not_listed",
            "openface_rate_limited",
            "openface_unavailable",
            "openface_response_invalid",
            "openface_metadata_too_large",
            "openface_query_invalid",
            "openface_selection_differs",
            "openface_entry_invalid",
            "openface_torrent_differs",
            "openface_file_layout_invalid",
            "openface_size_invalid",
            "openface_file_table_differs",
            "openface_piece_layers_invalid",
            "openface_file_outside_scope",
            "openface_witness_profile_invalid",
            "openface_witness_invalid",
            "openface_witness_policy_invalid",
            "openface_witness_threshold_not_met",
            "pirate_face_search_not_enabled",
            "pirate_face_swarm_not_enabled",
            "pirate_face_not_listed",
            "pirate_face_use_hub",
            "pirate_face_unavailable",
            "pirate_face_rate_limited",
            "pirate_face_response_invalid",
            "pirate_face_response_too_large",
            "pirate_face_torrent_invalid",
            "pirate_face_torrent_differs",
            "pirate_face_revision_unknown",
            "pirate_face_hashes_missing",
            "swarm_unavailable",
            "swarm_file_mismatch",
            "swarm_deadline_exceeded",
            "swarm_file_unknown",
            "companion_adapter_required",
            "invalid_control",
            "invalid_job_identity",
            "invalid_operation_identity",
            "invalid_upload",
            "kit_upload_incomplete",
            "kit_transfer_refused",
            "terms_acceptance_required",
            "restore_not_ready",
            "backup_not_ready",
            "reveal_unavailable",
            "sovereign_operation_unavailable",
            "adopt_folder_invalid",
            "adopt_folder_unavailable",
            "adopt_folder_empty",
            "adopt_too_many_files",
            "adopt_file_missing",
            "input_invalid",
            "input_unrecognized",
            "handoff_destination_exists",
            "car_output_exists",
            "car_verification_failed",
            "hf_mirror_confirmation_required",
            "hf_mirror_unavailable",
            "hf_mirror_repo_create_failed",
            "hf_mirror_visibility_mismatch",
            "hf_mirror_upload_failed",
            "hf_mirror_commit_failed",
            "collection_signing_key_required",
            "collection_metadata_too_large",
            "collection_invalid",
            "portable_destination_exists",
            "portable_verification_failed",
            "portable_drive_unavailable",
            "portable_manifest_missing",
            "portable_manifest_invalid",
            "plan_changed",
            "plan_missing_or_expired",
            "request_changed",
            "sovereign_storage_changed",
            "sovereign_copy_unavailable",
            "sovereign_job_capacity_reached",
            "sovereign_library_capacity_reached",
            "kit_upload_in_use",
            "remove_unused_kit_uploads",
            "source_document_too_large",
            "source_transport_unavailable",
            "handoff_transport_unavailable",
            "source_trust_confirmation_required",
            "source_review_changed",
            "source_no_longer_followed",
            "source_model_reference_changed",
            "source_update_failed",
            "discovery_busy_try_again",
            "candidate_bundle_keys_required",
            "public_model_mirror_required",
            "receiving_allowance_too_small",
            "model_metadata_unavailable",
            "metadata_preview_too_large",
            "backup_destination_changed",
            "backup_requires_empty_private_folder",
            "backup_destination_capacity",
            "backup_busy_try_again",
            "library_storage_unavailable",
            "library_folder_unavailable",
            "library_folder_inside_sovereign",
            "library_folder_not_empty",
            "library_folder_not_yours",
            "library_folder_belongs_to_another",
            "library_folder_changed",
            "library_moving",
            "copy_busy_try_again",
            "job_unavailable",
            "library_location_limit",
            "library_busy_try_again",
            "library_move_unsupported_file",
            "library_move_verification_failed",
            "sharing_projection_unavailable",
            "public_copy_review_changed",
            "sharing_busy_try_again",
            "sharing_not_ready",
            "public_copy_capacity",
            "public_copy_unavailable",
            "sharing_http_only_required",
            "sharing_single_selection_required",
            "sovereign_owner_closing",
            "safe_temporary_cleanup_unavailable",
            "sharing_address_required",
            "sharing_address_invalid",
            "community_consent_required",
            "community_license_unidentified",
            "community_relay_invalid",
            "community_nothing_to_share",
            "community_address_invalid",
            "community_address_port_invalid",
            "community_address_required",
            "community_upload_limit_invalid",
            "community_policy_version",
            "bucket_details_incomplete",
            "bucket_details_invalid",
            "bucket_account_id_invalid",
            "bucket_credentials_invalid",
            "bucket_keychain_unavailable",
            "bucket_public_url_invalid",
            "bucket_model_unavailable",
            "bucket_handoff_unavailable",
            "insufficient_space",
        }
        raise CoreRefused(code if code in allowed else "invalid_or_unsafe") from None

    async def local_artifact(self, job_id: str) -> BinaryIO:
        """Open only one successful local recovery-kit receipt for streaming."""
        return await asyncio.to_thread(self.owner.open_kit, job_id)

    async def local_handoff(self, job_id: str) -> BinaryIO:
        """Open metadata only from this owner's currently running sharing job."""
        return await asyncio.to_thread(self.owner.open_handoff, job_id)

    async def metadata(
        self, method: str, path: str, body: dict[str, JsonValue] | None = None
    ) -> bytes:
        """Read one bounded own public-review document outside compact controls."""
        from foxlight_model_preservation.models import PreservationError

        handoff = re.fullmatch(r"desktop-bucket-handoff/([0-9a-f]{64})", path)
        if method == "GET" and handoff is not None and body is None:
            try:
                return await asyncio.to_thread(self.owner.bucket_handoff, handoff[1])
            except PreservationError as error:
                code = str(error)
                raise CoreRefused(
                    code
                    if code
                    in {"bucket_model_unavailable", "bucket_handoff_unavailable"}
                    else "invalid_or_unsafe"
                ) from None
        match = re.fullmatch(r"desktop-public-review/([0-9a-f]{64})", path)
        if method != "GET" or match is None or body is not None:
            raise CoreRefused("sovereign_operation_unavailable")
        try:
            return await asyncio.to_thread(self.owner.publication_review, match[1])
        except PreservationError as error:
            self._refuse(error)

    @staticmethod
    async def _stop_picker(process: asyncio.subprocess.Process) -> None:
        if process.returncode is None:
            try:
                process.terminate()
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(process.wait(), timeout=2)
            except TimeoutError:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                await process.wait()

    async def _choose_folder(
        self, *, library: bool = False, raw: bool = False
    ) -> dict[str, JsonValue]:
        if self._closing:
            raise CoreRefused("sovereign_owner_closing")
        if raw:
            title = "Choose a local model folder to review"
        elif library:
            title = "Choose where Sovereign keeps model copies"
        else:
            title = "Choose a backup drive or folder"
        command = _folder_picker(title)
        if command is None:
            raise CoreRefused("folder_picker_unavailable")
        if self._picker_lock.locked():
            raise CoreRefused("folder_picker_busy")
        async with self._picker_lock:
            process = await asyncio.create_subprocess_exec(
                *command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            self._picker = process
            try:
                if self._closing:
                    raise CoreRefused("sovereign_owner_closing")
                output, _ = await asyncio.wait_for(process.communicate(), timeout=600)
                if process.returncode == 1:
                    return {"path": None}
                if process.returncode != 0 or not output.strip() or len(output) > 4096:
                    raise CoreRefused("folder_picker_unavailable")
                chosen = Path(output.decode().removesuffix("\n"))
                if raw:
                    return {"path": str(chosen)}
                subfolder = "Sovereign Library" if library else "Sovereign Backups"
                marker = (
                    ".sovereign-library.json" if library else ".sovereign-backup.json"
                )
                if chosen.name == subfolder or (chosen / marker).is_file():
                    resolved = chosen
                else:
                    resolved = chosen / subfolder
                return {"path": str(resolved)}
            except TimeoutError as error:
                raise CoreRefused("folder_picker_timed_out") from error
            finally:
                await self._stop_picker(process)
                if self._picker is process:
                    self._picker = None

    async def model_store_host(self) -> dict[str, JsonValue]:
        """Sovereign owns its own library; there is no Skulk store host to name."""
        raise CoreRefused("sovereign_operation_unavailable")

    async def close(self) -> None:
        """Finish cooperative local shutdown and retain durable receipts."""
        self._closing = True
        if self._picker is not None:
            await self._stop_picker(self._picker)
        # A spawn can be awaiting its result before _picker is assigned. The
        # accepted request retains this lock through termination and reaping.
        async with self._picker_lock:
            pass
        await asyncio.to_thread(self.owner.close)
        await self.http.aclose()


OSASCRIPT = Path("/usr/bin/osascript")


def _reveal_directory(directory: Path) -> None:
    """Open an existing local folder in the platform's file manager."""
    if sys.platform == "win32":
        os.startfile(str(directory))  # noqa: S606 - validated local directory
        return
    subprocess.run(  # noqa: S603 - fixed platform launcher and validated directory
        ["/usr/bin/open" if sys.platform == "darwin" else "xdg-open", str(directory)],
        check=True,
        timeout=10,
    )


def _folder_picker(title: str) -> list[str] | None:
    """The system's own folder chooser, run by the owner on this computer.

    The page can't ask a browser for a folder's path, but the owner runs on
    the same computer as the person, so it opens the system dialog itself:
    macOS's "choose folder" (osascript activates itself, so the dialog comes to
    the front without any automation permission) or zenity on Linux. Both
    print the chosen folder and exit 1 when the person cancels.
    """
    if sys.platform == "darwin" and OSASCRIPT.is_file():
        return [
            str(OSASCRIPT),
            "-e",
            "activate",
            "-e",
            f'POSIX path of (choose folder with prompt "{title}")',
        ]
    if sys.platform == "linux":
        binary = shutil.which("zenity", path="/usr/bin:/bin")
        if binary is not None:
            return [binary, "--file-selection", "--directory", f"--title={title}"]
    return None


def default_home() -> Path:
    """Use the platform's per-user data directory without requiring a terminal."""
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Foxlight/Sovereign"
    if sys.platform == "win32":
        # Local, never roaming: OneDrive and roaming profiles never sync it.
        local = os.environ.get("LOCALAPPDATA")
        base = Path(local) if local else Path.home() / "AppData/Local"
        return base / "Foxlight/Sovereign"
    return (
        Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local/share")))
        / "foxlight/sovereign"
    )


async def run(
    home: Path, *, open_browser: bool, stop_on_input_close: bool = False
) -> None:
    """Run the independent owner and its local screen until the app is closed."""
    client = DesktopClient(home, link_root=Path.home() / ".sovereign-skulk-library-v1")
    server = LibraryServer(None, client, asyncio.get_running_loop())
    stopped = asyncio.Event()
    loop = asyncio.get_running_loop()
    remove_handlers = None
    try:
        server.start()
        remove_handlers = stop_on_signals(loop, stopped)
        if stop_on_input_close:
            stop_when_input_closes(loop, stopped)
        print("Sovereign: " + server.url, flush=True)
        if open_browser:
            await asyncio.to_thread(webbrowser.open, server.url)
        await stopped.wait()
    finally:
        if remove_handlers is not None:
            remove_handlers()
        await asyncio.to_thread(server.close)
        await client.close()


def main() -> None:
    """Open independent Sovereign; no Core, SDK, account, GPU or registry required."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, default=default_home())
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument(
        "--stop-on-input-close",
        action="store_true",
        help="stop when standard input closes (used by the Windows app)",
    )
    args = parser.parse_args()
    try:
        asyncio.run(
            run(
                args.home,
                open_browser=not args.no_browser,
                stop_on_input_close=args.stop_on_input_close,
            )
        )
    except KeyboardInterrupt:
        raise SystemExit(130) from None
    except ImportError:
        print(
            "Sovereign needs its matching public preservation core. Use the "
            "self-contained application or install both public packages. Guide: "
            "https://github.com/Foxlight-Foundation/"
            "foxlight-model-preservation/blob/main/docs/sovereign-desktop.md",
            file=sys.stderr,
        )
        raise SystemExit(1) from None
    except (ValueError, OSError) as error:
        print(
            "Sovereign could not open its private storage. " + type(error).__name__,
            file=sys.stderr,
        )
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
