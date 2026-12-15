"""Private, finite startup request to the installed Skulk desktop operator."""

from __future__ import annotations

import contextlib
import os
import secrets
import stat
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

from .. import safefs
from ..models import PreservationError
from ..runtime_handoff import is_skulk_bundle
from ..storage import atomic_bytes, directory, writer_lock

PERMISSION = "skulk-start.json"
_MARKER = "SovereignStartV1"
_STATES = ("ask", "ack", "go", "starting", "ready", "failed")
_START_WINDOW = 15
_READY_WAIT = 60
_STARTING = threading.Lock()


def _packaged(app: Path, marker: Path) -> bool:
    return (
        app.is_absolute()
        and not app.is_symlink()
        and app.is_file()
        and os.access(app, os.X_OK)
        and not marker.is_symlink()
        and marker.is_file()
        and marker.stat().st_size == 0
    )


def desktop() -> Path | None:
    """Find a cooperating packaged app. Never run a PATH or browser suggestion."""
    home = Path.home()
    try:
        if sys.platform == "darwin":
            for base in (Path("/Applications"), home / "Applications"):
                bundle = base / "Skulk.app"
                if (
                    not bundle.is_symlink()
                    and is_skulk_bundle(bundle)
                    and _packaged(
                        bundle / "Contents/MacOS/SkulkDesktop",
                        bundle / "Contents/Resources" / _MARKER,
                    )
                ):
                    return bundle
        elif sys.platform == "win32":
            local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData/Local")
            app = local / "Programs/Skulk/Skulk.exe"
            if _packaged(app, app.with_name(_MARKER)):
                return app
        elif sys.platform == "linux":
            app = Path("/usr/bin/skulk-desktop-linux")
            if _packaged(app, Path("/usr/share/doc/skulk-desktop") / _MARKER):
                return app
    except OSError:
        return None
    return None


def _open(app: Path) -> None:
    if desktop() != app:
        raise OSError("Skulk changed")
    if sys.platform == "darwin":
        subprocess.run(  # noqa: S603
            ["/usr/bin/open", "-g", str(app)],
            check=True,
            timeout=4,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return
    # Do not pass Sovereign tokens, Python overrides or cluster settings.
    keep = {
        "HOME",
        "USER",
        "LOGNAME",
        "PATH",
        "LANG",
        "DISPLAY",
        "WAYLAND_DISPLAY",
        "XAUTHORITY",
        "DBUS_SESSION_BUS_ADDRESS",
        "XDG_RUNTIME_DIR",
        "XDG_DATA_HOME",
        "XDG_CONFIG_HOME",
        "XDG_STATE_HOME",
        "XDG_CACHE_HOME",
        "XDG_CURRENT_DESKTOP",
        "XDG_SESSION_TYPE",
        "XDG_DATA_DIRS",
        "SYSTEMROOT",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "TEMP",
        "TMP",
        "PROGRAMDATA",
        "PROGRAMFILES",
        "COMSPEC",
        "WINDIR",
        "USERNAME",
    }
    process = subprocess.Popen(  # noqa: S603
        [str(app), "--sovereign-start"] if sys.platform == "linux" else [str(app)],
        cwd=app.parent,
        # Sovereign for Windows ends its Library job on exit. Skulk has its
        # own supervisor and must outlive that job.
        creationflags=(
            subprocess.CREATE_BREAKAWAY_FROM_JOB if sys.platform == "win32" else 0
        ),
        start_new_session=True,
        close_fds=True,
        env={k: v for k, v in os.environ.items() if k.upper() in keep},
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    threading.Thread(target=process.wait, daemon=True).start()


def _present(root: int, name: str) -> bool:
    try:
        info = safefs.stat_at(root, name)
        return stat.S_ISREG(info.st_mode) and info.st_size == 0
    except FileNotFoundError:
        return False


def _exchange(root: int, app: Path, allowed: Callable[[], bool]) -> str:
    # A running Desktop can answer the offer before we even open the app.
    # Only that instance can consume the matching go during its brief window.
    token = f"-{int(time.time())}-{secrets.token_hex(16)}"
    began = time.monotonic()
    opened = False
    submitted = False
    deadline = began + _START_WINDOW
    try:
        atomic_bytes(root, "ask" + token, b"")
        while time.monotonic() < deadline:
            if not allowed():
                return "denied"
            if submitted:
                for state in ("ready", "failed"):
                    if _present(root, state + token):
                        return state
            elif _present(root, "ack" + token):
                safefs.rename_at(root, "ack" + token, root, "go" + token)
                submitted = True
                deadline = time.monotonic() + _READY_WAIT
            # Only the Windows tray needs a health tick to answer before
            # launch. macOS reuses an open app. Linux runs a one-shot helper.
            elif not opened and (
                sys.platform != "win32" or time.monotonic() - began >= 2.5
            ):
                _open(app)
                opened = True
            time.sleep(0.15)
        return "timeout" if submitted else "unavailable"
    finally:
        for state in _STATES:
            with contextlib.suppress(FileNotFoundError):
                safefs.unlink_at(root, state + token)


def start(allowed: Callable[[], bool]) -> str:
    """Start only on explicit, still permitted requests. Never retry a start."""
    if not _STARTING.acquire(blocking=False):
        return "busy"
    try:
        if not allowed():
            return "denied"
        app = desktop()
        if app is None:
            return "unavailable"
        with directory(Path.home() / ".sovereign-skulk-v1", create=True) as root:
            if not safefs.private(root):
                return "unavailable"
            with writer_lock(root):
                return _exchange(root, app, allowed)
    except (OSError, PreservationError, subprocess.SubprocessError):
        return "unavailable"
    finally:
        _STARTING.release()
