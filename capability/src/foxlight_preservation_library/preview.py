"""Install and explicitly launch an isolated, pinned preservation preview."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import shlex
import shutil
import socket
import stat
import subprocess
import sys
import zipfile
from collections.abc import Generator
from contextlib import contextmanager
from importlib.metadata import Distribution, distribution
from pathlib import Path, PurePosixPath
from typing import cast

import httpx
import yaml

if sys.platform == "win32":
    raise SystemExit("foxlight-preservation-preview is supported on POSIX only")

import fcntl  # noqa: E402

# Updated only after the compatible Core candidate is integrated and verified.
CORE_REVISION = "2cb8c3c29ac936cc2749302a4e3a4d73aa25de86"
CORE_INSTALLER_SHA256 = (
    "24cc7d0c3e33cb562883050def7a9f64c0e3abfdf15820bf8b21e8cc02c951b3"
)
PUBLIC_REPOSITORY = (
    "https://github.com/Foxlight-Foundation/foxlight-model-preservation.git"
)


class PreviewRefused(ValueError):
    """Actionable local setup refusal without deleting existing software or state."""


def _local_release_source(installed: Distribution) -> str | None:
    """Reuse retained hash-checked release evidence without forging a download URL.

    The operator authenticates release assets before running their installer.
    This local continuity check binds the retained wheel to installed package
    bytes; it does not mint software, model or registry signing authority.
    """
    root = Path(sys.prefix)
    receipt = root / "sovereign-install.json"
    if not receipt.exists():
        return None
    try:
        info = root.lstat()
        if (
            not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o022
        ):
            raise ValueError("unsafe installed release directory")
        if receipt.is_symlink() or receipt.stat().st_size > 65536:
            raise ValueError("unsafe installed release receipt")
        raw_value: object = json.loads(receipt.read_text())
        if not isinstance(raw_value, dict):
            raise ValueError("invalid installed release receipt")
        value = cast(dict[str, object], raw_value)
        if value.get("project") != "foxlight-preservation-library":
            return None
        version, revision, wheel_hash = (
            value.get("version"),
            value.get("source_revision"),
            value.get("wheel_sha256"),
        )
        if (
            value.get("schema_version")
            not in {"foxlight.software-install.v1", "foxlight.software-install.v2"}
            or version != installed.version
            or not isinstance(revision, str)
            or re.fullmatch(r"[a-f0-9]{40}", revision) is None
            or not isinstance(wheel_hash, str)
            or re.fullmatch(r"[a-f0-9]{64}", wheel_hash) is None
        ):
            raise ValueError("invalid installed release receipt")
        wheel_name = (
            "foxlight_preservation_library-" + str(version) + "-py3-none-any.whl"
        )
        if value.get("wheel") != wheel_name:
            raise ValueError("unexpected release wheel")
        if value["schema_version"] == "foxlight.software-install.v2":
            raw_components = value.get("components")
            if not isinstance(raw_components, list):
                raise ValueError("invalid desktop component record")
            components = cast(list[object], raw_components)
            if len(components) != 1:
                raise ValueError("invalid desktop component record")
            component: object = components[0]
            if not isinstance(component, dict):
                raise ValueError("invalid desktop component record")
            component = cast(dict[str, object], component)
            core_version = component.get("version")
            core_hash = component.get("wheel_sha256")
            if (
                set(component)
                != {"project", "version", "source_revision", "wheel", "wheel_sha256"}
                or component.get("project") != "foxlight-model-preservation"
                or component.get("source_revision") != revision
                or not isinstance(core_version, str)
                or re.fullmatch(r"[0-9][0-9A-Za-z.+!_-]*", core_version) is None
                or component.get("wheel")
                != "foxlight_model_preservation-" + core_version + "-py3-none-any.whl"
                or not isinstance(core_hash, str)
                or re.fullmatch(r"[0-9a-f]{64}", core_hash) is None
            ):
                raise ValueError("invalid desktop component binding")
        evidence = root / "sovereign-release"
        if evidence.is_symlink() or not evidence.is_dir():
            raise ValueError("missing retained release evidence")
        original = evidence / "INSTALL.json"
        if (
            original.is_symlink()
            or not original.is_file()
            or original.stat().st_size > 65536
        ):
            raise ValueError("missing retained installation record")
        original_value: object = json.loads(original.read_text())
        if not isinstance(original_value, dict):
            raise ValueError("invalid retained installation record")
        original_record = cast(dict[str, object], original_value)
        fields = (
            "schema_version",
            "project",
            "version",
            "source_revision",
            "wheel",
            "wheel_sha256",
        )
        if value["schema_version"] == "foxlight.software-install.v2":
            fields += ("components", "python_min", "requirements")
        if any(value.get(field) != original_record.get(field) for field in fields):
            raise ValueError("installation continuity record changed")
        wheel = evidence / wheel_name
        if (
            wheel.is_symlink()
            or not wheel.is_file()
            or wheel.stat().st_size > 64 * 1024**2
        ):
            raise ValueError("unsafe retained release wheel")
        if hashlib.sha256(wheel.read_bytes()).hexdigest() != wheel_hash:
            raise ValueError("retained release wheel changed")
        with zipfile.ZipFile(wheel) as archive:
            entries = [
                entry
                for entry in archive.infolist()
                if entry.filename.startswith("foxlight_preservation_library/")
                and not entry.is_dir()
            ]
            if (
                not entries
                or len(entries) > 512
                or sum(entry.file_size for entry in entries) > 64 * 1024**2
                or "foxlight_preservation_library/preview.py"
                not in [entry.filename for entry in entries]
            ):
                raise ValueError("invalid retained package closure")
            for entry in entries:
                relative = PurePosixPath(entry.filename)
                if ".." in relative.parts or relative.is_absolute():
                    raise ValueError("unsafe retained package path")
                actual = Path(str(installed.locate_file(entry.filename)))
                if (
                    actual.is_symlink()
                    or not actual.is_file()
                    or actual.read_bytes() != archive.read(entry)
                ):
                    raise ValueError("installed release package changed")
        return "git+" + PUBLIC_REPOSITORY + "@" + revision + "#subdirectory=capability"
    except (OSError, ValueError, zipfile.BadZipFile) as error:
        raise PreviewRefused(
            "Retained Library release evidence changed; keep it for inspection "
            "and reinstall the authenticated cohort."
        ) from error


def _library_source() -> str:
    """Reuse a resolved public Git commit or the actually installed release URL.

    Version numbers alone do not establish a public cohort. The release helper
    can retain verified wheel evidence; ordinary local/editable/index installs
    remain usable with an existing Core without adopting an unknown cohort.
    """
    installed = distribution("foxlight-preservation-library")
    retained = _local_release_source(installed)
    if retained is not None:
        return retained
    record = installed.read_text("direct_url.json")
    refusal = (
        "Preview setup needs an immutable public Library install. "
        "Use the public source installation command; local installs can still "
        "connect to an existing compatible Core."
    )
    if record is None:
        raise PreviewRefused(refusal)
    try:
        metadata: object = json.loads(record)
    except json.JSONDecodeError as error:
        raise PreviewRefused("Library installation metadata is unreadable.") from error
    match metadata:
        case {
            "url": str(url),
            "subdirectory": "capability",
            "vcs_info": {"vcs": "git", "commit_id": str(revision)},
        }:
            if (
                url not in {PUBLIC_REPOSITORY, PUBLIC_REPOSITORY.removesuffix(".git")}
                or re.fullmatch(r"[0-9a-f]{40}", revision) is None
            ):
                raise PreviewRefused(refusal)
            return (
                "git+" + PUBLIC_REPOSITORY + "@" + revision + "#subdirectory=capability"
            )
        case {"url": str(url), "archive_info": object()}:
            release = installed.version
            if re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", release) is not None:
                expected = (
                    "https://github.com/Foxlight-Foundation/foxlight-model-preservation/releases/download/library-v"
                    + release
                    + "/foxlight_preservation_library-"
                    + release
                    + "-py3-none-any.whl"
                )
                if url == expected:
                    return url
            raise PreviewRefused(refusal)
        case _:
            raise PreviewRefused(refusal)


def _write(path: Path, content: str) -> None:
    descriptor = os.open(
        path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600
    )
    with os.fdopen(descriptor, "w") as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())


def _receipt(root: Path) -> dict[str, str | int]:
    info = root.lstat()
    if (
        not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.getuid()
        or info.st_mode & 0o077
    ):
        raise PreviewRefused(
            "Use the original private preview directory, "
            "not a symlink or shared folder."
        )
    descriptor = os.open(
        root / "preview.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    )
    with os.fdopen(descriptor, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise PreviewRefused(
                "The preview receipt is unavailable. "
                "Keep this directory for inspection."
            )
        raw = stream.read(65537)
    if len(raw) > 65536:
        raise PreviewRefused(
            "The preview receipt is too large. Keep this directory for inspection."
        )
    value: object = json.loads(raw)
    if not isinstance(value, dict):
        raise PreviewRefused(
            "The preview receipt is invalid. Keep this directory for inspection."
        )
    receipt = cast(dict[str, str | int], value)
    if (
        receipt.get("format") != 1
        or any(
            type(receipt.get(field)) is not int
            for field in ("format", "device", "inode", "store_device", "store_inode")
        )
        or receipt.get("core_revision") != CORE_REVISION
        or (receipt.get("device"), receipt.get("inode")) != (info.st_dev, info.st_ino)
        or not isinstance(receipt.get("namespace"), str)
        or len(str(receipt["namespace"])) != 64
    ):
        raise PreviewRefused(
            "This directory does not match this pinned preview. "
            "Keep its contents and select a new directory."
        )
    try:
        store_info = (root / "model-store").lstat()
    except OSError as error:
        raise PreviewRefused(
            "The preview's recorded Model Store is unavailable. "
            "Reconnect the original store or choose a new preview. "
            "It was not recreated."
        ) from error
    if not stat.S_ISDIR(store_info.st_mode) or (
        receipt["store_device"],
        receipt["store_inode"],
    ) != (store_info.st_dev, store_info.st_ino):
        raise PreviewRefused(
            "The preview's recorded Model Store was replaced. "
            "Keep its data and choose a new preview directory."
        )
    return receipt


@contextmanager
def _preview_lock(
    root: Path, *, exclusive: bool, name: str = "preview.lock"
) -> Generator[None]:
    descriptor = os.open(
        root / name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600
    )
    try:
        info = os.fstat(descriptor)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
        ):
            raise PreviewRefused("The preview lock is not a private regular file.")
        try:
            fcntl.flock(
                descriptor,
                (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB,
            )
        except BlockingIOError as error:
            raise PreviewRefused(
                "This preview is in use. Stop its runtimes before setup, "
                "or wait for the current setup to finish."
            ) from error
        yield
    finally:
        os.close(descriptor)


def _install_core(command: list[str], root: Path, environment: dict[str, str]) -> None:
    descriptor = os.open(
        root / "installation.log",
        os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW,
        0o600,
    )
    with os.fdopen(descriptor, "a") as log:
        with subprocess.Popen(
            command,
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        ) as process:
            assert process.stdout is not None
            postamble = False
            for line in process.stdout:
                log.write(line)
                log.flush()
                plain = re.sub(r"\x1b\[[0-9;]*m", "", line)
                if plain.startswith(
                    "[skulk-install] install complete. Start a node with:"
                ):
                    postamble = True
                if not postamble:
                    print(line, end="", flush=True)
            status = process.wait()
            if status:
                raise subprocess.CalledProcessError(status, command)


def _environment(root: Path, receipt: dict[str, str | int]) -> dict[str, str]:
    environment = dict(os.environ)
    for key in ("VIRTUAL_ENV", "CONDA_PREFIX", "UV_ACTIVE"):
        environment.pop(key, None)
    return {
        **environment,
        "SKULK_HOME": str(root / "state"),
        "SKULK_MODELS_DIR": str(root / "worker-models"),
        "SKULK_LIBP2P_NAMESPACE": str(receipt["namespace"]),
        "UV_NO_DEV": "1",
        "UV_PROJECT_ENVIRONMENT": str(root / "core" / ".venv"),
        "UV_PROJECT": str(root / "core"),
        "SKULK_MODELS_PATH": str(root / "staging"),
        "SKULK_BOOTSTRAP_PEERS": "",
        "UV_TOOL_DIR": str(root / "tools"),
        "UV_TOOL_BIN_DIR": str(root / "bin"),
    }


def _validate_configuration(root: Path) -> None:
    _receipt(root)
    for leaf in ("state", "model-store", "staging", "worker-models"):
        selected = root / leaf
        if selected.is_symlink() or (selected.exists() and not selected.is_dir()):
            raise PreviewRefused(
                "An isolated preview data path was replaced by a symlink or file. "
                "Keep it for inspection; no runtime was started."
            )
    descriptor = os.open(
        root / "core" / "skulk.yaml",
        os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
    )
    with os.fdopen(descriptor, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise PreviewRefused("The preview configuration is not a regular file.")
        raw = stream.read(65537)
    if len(raw) > 65536:
        raise PreviewRefused("The preview configuration exceeds its expected limit.")
    try:
        loaded: object = yaml.safe_load(raw)
    except yaml.YAMLError as error:
        raise PreviewRefused(
            "The preview configuration cannot be read safely."
        ) from error
    configuration = cast(dict[str, object], loaded) if isinstance(loaded, dict) else {}
    value = configuration.get("model_store")
    store = cast(dict[str, object], value) if isinstance(value, dict) else {}
    value = store.get("staging")
    staging = cast(dict[str, object], value) if isinstance(value, dict) else {}
    if (
        store.get("enabled", True) is not True
        or store.get("store_host") != socket.gethostname().split(".")[0]
        or store.get("store_port") != 13415
        or store.get("store_path") != str(root / "model-store")
        or store.get("nodes", {}) != {}
        or staging.get("node_cache_path") != str(root / "staging")
    ):
        raise PreviewRefused(
            "Preview storage settings no longer match this isolated profile. "
            "Restore its original Model Store and staging settings or choose a "
            "new preview directory. No runtime was started."
        )


def _clean_checkout(core: Path) -> None:
    if core.is_symlink() or (core / ".git").is_symlink():
        raise PreviewRefused("The preview checkout changed. Keep its contents.")
    if not (core / ".git").exists():
        return
    head = subprocess.run(
        ["git", "-C", str(core), "rev-parse", "--verify", "HEAD"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if head.returncode == 0:
        # The canonical dashboard builder may rewrite its own lock file.
        clean = subprocess.run(
            [
                "git",
                "-C",
                str(core),
                "diff",
                "--quiet",
                "HEAD",
                "--",
                ".",
                ":!dashboard-react/package-lock.json",
            ],
            check=False,
        )
        untracked = subprocess.check_output(
            ["git", "-C", str(core), "ls-files", "--others", "--exclude-standard"],
            text=True,
        )
        if clean.returncode or untracked.strip():
            raise PreviewRefused(
                "The preview checkout has local edits. "
                "Keep them and select a new preview directory."
            )


def setup(root: Path, *, resume: bool, with_dashboard: bool) -> None:
    """Install the pinned public Core and Library without starting either.

    Only a newly created private directory or an explicitly resumed matching
    preview is used. Existing installations, pairing and cluster state are not
    selected. The canonical Core installer still owns dependency/build handling.
    """
    for command in ("git", "uv", "bash"):
        if shutil.which(command) is None:
            raise PreviewRefused(
                "Install "
                + command
                + " first, then rerun setup. See the preview installation guide."
            )
    if root.exists() or root.is_symlink():
        if not resume:
            raise PreviewRefused(
                "That directory already exists. Choose a new directory, "
                "or --resume only your matching preview."
            )
        receipt = _receipt(root)
    else:
        if resume:
            raise PreviewRefused("No preview exists there. Run setup without --resume.")
        # Refuse an unavailable cohort before creating a profile or running
        # Core's installer.
        _library_source()
        root.mkdir(mode=0o700)
        (root / "model-store").mkdir(mode=0o700)
        store_info = (root / "model-store").stat()
        info = root.stat()
        receipt = {
            "format": 1,
            "core_revision": CORE_REVISION,
            "device": info.st_dev,
            "inode": info.st_ino,
            "store_device": store_info.st_dev,
            "store_inode": store_info.st_ino,
            "namespace": secrets.token_hex(32),
        }
        _write(root / "preview.json", json.dumps(receipt, sort_keys=True) + "\n")
    with _preview_lock(root, exclusive=True):
        _setup(root, receipt, with_dashboard=with_dashboard)


def _setup(root: Path, receipt: dict[str, str | int], *, with_dashboard: bool) -> None:
    environment = _environment(root, receipt)
    library_source = _library_source()
    core = root / "core"
    if core.is_symlink():
        raise PreviewRefused("The preview checkout is a symlink. No installer was run.")
    if not core.exists():
        core.mkdir(mode=0o700)
    _clean_checkout(core)
    config = core / "skulk.yaml"
    if config.is_symlink() or (config.exists() and not config.is_file()):
        raise PreviewRefused("The preview configuration changed. Keep its contents.")
    if not config.exists():
        _write(
            config,
            json.dumps(
                {
                    "model_store": {
                        "store_host": socket.gethostname().split(".")[0],
                        "store_port": 13415,
                        "store_http_host": "127.0.0.1",
                        "store_path": str(root / "model-store"),
                        "staging": {"node_cache_path": str(root / "staging")},
                    }
                },
                indent=2,
            )
            + "\n",
        )
    _validate_configuration(root)
    # Verify the exact immutable installer before executing it. A redirect or
    # oversized response never becomes shell input, and nothing is piped to bash.
    installer = bytearray()
    with httpx.Client(trust_env=False, follow_redirects=False, timeout=60) as client:
        with client.stream(
            "GET",
            "https://raw.githubusercontent.com/Foxlight-Foundation/Skulk/"
            + CORE_REVISION
            + "/install.sh",
        ) as response:
            response.raise_for_status()
            for chunk in response.iter_bytes():
                installer.extend(chunk)
                if len(installer) > 1024 * 1024:
                    raise PreviewRefused(
                        "The pinned Core installer exceeded its expected limit."
                    )
    if hashlib.sha256(installer).hexdigest() != CORE_INSTALLER_SHA256:
        raise PreviewRefused(
            "The pinned Core installer checksum did not match. No installer was run."
        )
    installer_path = root / "install-core.sh"
    if installer_path.exists() or installer_path.is_symlink():
        descriptor = os.open(
            installer_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        )
        with os.fdopen(descriptor, "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode) or stream.read(
                1024 * 1024 + 1
            ) != bytes(installer):
                raise PreviewRefused(
                    "The retained installer changed. "
                    "Keep this directory for inspection."
                )
    else:
        _write(installer_path, installer.decode("utf-8"))
    print(
        "Installing compatible Core preview "
        + CORE_REVISION
        + ". Native prerequisites and compilation may take several minutes.",
        flush=True,
    )
    _install_core(
        [
            "bash",
            str(installer_path),
            "--dir",
            str(core),
            "--ref",
            CORE_REVISION,
            *([] if with_dashboard else ["--headless"]),
        ],
        root,
        environment,
    )
    actual = subprocess.check_output(
        ["git", "-C", str(core), "rev-parse", "HEAD"], text=True
    ).strip()
    if actual != CORE_REVISION:
        raise PreviewRefused(
            "Core did not resolve to the pinned revision. No runtime was started."
        )
    _validate_configuration(root)
    subprocess.run(
        ["uv", "tool", "install", "--force", "--python", "3.13", library_source],
        env=environment,
        check=True,
    )
    executable = shlex.quote(str(root / "bin" / "foxlight-preservation-preview"))
    directory = shlex.quote(str(root))
    print(
        "Preview installed. Start Core explicitly:\n  "
        + executable
        + " core --directory "
        + directory
        + "\nThen open Library in another terminal:\n  "
        + executable
        + " library --directory "
        + directory,
        flush=True,
    )


def launch(root: Path, action: str) -> None:
    """Explicitly launch only this preview with isolated state and cluster identity."""
    receipt = _receipt(root)
    with _preview_lock(root, exclusive=False):
        if action == "core":
            with _preview_lock(root, exclusive=True, name="core.lock"):
                _launch(root, action, receipt)
        else:
            _launch(root, action, receipt)


def _launch(root: Path, action: str, receipt: dict[str, str | int]) -> None:
    environment = _environment(root, receipt)
    if action == "core":
        _validate_configuration(root)
        _clean_checkout(root / "core")
        actual = subprocess.check_output(
            ["git", "-C", str(root / "core"), "rev-parse", "HEAD"], text=True
        ).strip()
        if actual != CORE_REVISION:
            raise PreviewRefused(
                "The preview checkout revision changed. No runtime was started."
            )
        command = [
            "uv",
            "run",
            "--frozen",
            "skulk",
            "--api-port",
            "53415",
            "--libp2p-port",
            "0",
        ]
        subprocess.run(command, cwd=root / "core", env=environment, check=True)
    else:
        subprocess.run(
            [
                str(root / "bin" / "foxlight-preservation-library"),
                "--core-url",
                "http://127.0.0.1:53415",
            ],
            env=environment,
            check=True,
        )


def main() -> None:
    """Provide public setup and explicit Core/Library launch commands."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("setup", "core", "library"))
    parser.add_argument(
        "--directory", type=Path, default=Path.home() / "foxlight-sovereign-preview"
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Resume a matching preview setup; never adopt an existing installation.",
    )
    parser.add_argument(
        "--with-dashboard",
        action="store_true",
        help="Also build Core’s dashboard; Library includes its own interface.",
    )
    arguments = parser.parse_args()
    try:
        selected = arguments.directory.expanduser().absolute()
        root = selected.parent.resolve(strict=True) / selected.name
        if arguments.action == "setup":
            setup(
                root, resume=arguments.resume, with_dashboard=arguments.with_dashboard
            )
        else:
            launch(root, arguments.action)
    except (
        PreviewRefused,
        OSError,
        ValueError,
        httpx.HTTPError,
        subprocess.SubprocessError,
    ) as error:
        print(
            "Preview could not finish: "
            + str(error)
            + "\nYour retained files were kept. Resolve the error and explicitly "
            "resume setup, or select a new directory.",
            file=sys.stderr,
        )
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
