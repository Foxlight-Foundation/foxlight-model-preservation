"""The local system dialog shared by Sovereign and its managed Library."""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
from pathlib import Path

from pydantic import JsonValue

from .contracts import CoreRefused

OSASCRIPT = Path("/usr/bin/osascript")


class FolderPicker:
    """Own at most one native folder dialog until completion or shutdown."""

    def __init__(self) -> None:
        self._picker: asyncio.subprocess.Process | None = None
        self._picker_lock = asyncio.Lock()
        self._closing = False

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

    async def choose(
        self, *, library: bool = False, raw: bool = False, managed: bool = False
    ) -> dict[str, JsonValue]:
        """Prompt for a folder without creating anything or changing settings."""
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
                # A managed selection is only a suggestion. Core reviews the
                # mount and folder. Never probe a NAS on the owner event loop.
                if chosen.name == subfolder or (
                    not managed and (chosen / marker).is_file()
                ):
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

    async def close(self) -> None:
        """Reap the dialog even if shutdown races with startup."""
        self._closing = True
        if self._picker is not None:
            await self._stop_picker(self._picker)
        # A spawn can be awaiting its result before _picker is assigned. The
        # accepted request retains this lock through termination and reaping.
        async with self._picker_lock:
            pass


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
    # A managed Linux service may have Zenity installed but no display.
    # Its startup failure exits with the same status as Cancel.
    if sys.platform == "linux" and (
        os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    ):
        binary = shutil.which("zenity", path="/usr/bin:/bin")
        if binary is not None:
            return [binary, "--file-selection", "--directory", f"--title={title}"]
    return None
