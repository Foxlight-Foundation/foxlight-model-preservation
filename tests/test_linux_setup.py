"""The guided bootstrap must fail before elevation or package execution."""

import hashlib
import importlib.util
import io
import json
import os
import stat
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest
from platforms import linux_only

pytestmark = linux_only

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "linux_setup", ROOT / "scripts/install_sovereign_linux.py"
)
assert spec and spec.loader
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


@pytest.fixture
def configured(tmp_path, monkeypatch):
    key = tmp_path / "key.gpg"
    source = tmp_path / "sovereign.list"
    monkeypatch.setattr(setup, "KEY_PATH", key)
    monkeypatch.setattr(setup, "SOURCE_PATH", source)
    monkeypatch.setattr(setup, "KEY_SHA256", hashlib.sha256(b"key").hexdigest())
    monkeypatch.setattr(setup, "SOURCE", b"scoped source\n")
    original_stat = Path.stat

    def root_owned(path, **kwargs):
        value = original_stat(path, **kwargs)
        if path in (key, source):
            fields = list(value)
            fields[4] = 0
            return os.stat_result(fields)
        return value

    monkeypatch.setattr(Path, "stat", root_owned)
    return key, source


@pytest.fixture
def user_flow(monkeypatch, configured):
    monkeypatch.setattr(setup, "architecture", lambda: "amd64")
    monkeypatch.setattr(setup.os, "geteuid", lambda: 1000)
    monkeypatch.setattr("sys.argv", ["install_sovereign_linux.py"])
    commands = Mock()
    monkeypatch.setattr(setup, "run", commands)
    return commands


@pytest.mark.parametrize(
    "system,arch",
    [
        ("Darwin", "amd64"),
        ("Linux", "i386"),
    ],
)
def test_incompatible_platform_stops(system, arch, monkeypatch):
    monkeypatch.setattr(setup.platform, "system", lambda: system)
    monkeypatch.setattr(setup.os, "access", lambda *a: True)
    monkeypatch.setattr(setup.subprocess, "check_output", lambda *a, **k: arch)
    with pytest.raises(setup.SetupError):
        setup.architecture()


@pytest.mark.parametrize("arch", ["amd64", "arm64"])
@pytest.mark.parametrize(
    "release",
    [
        {"ID": "ubuntu", "VERSION_ID": "22.04"},
        {"ID": "ubuntu", "VERSION_ID": "24.04"},
        {"ID": "ubuntu", "VERSION_ID": "99.10"},
        {"ID": "debian", "VERSION_ID": "13"},
        {"ID": "linuxmint", "VERSION_ID": "22"},
        {},
    ],
)
def test_requirements_allow_untested_release_and_derivative(arch, release, monkeypatch):
    monkeypatch.setattr(setup.platform, "system", lambda: "Linux")
    monkeypatch.setattr(
        setup.platform,
        "freedesktop_os_release",
        lambda: release,
    )
    monkeypatch.setattr(setup.os, "access", lambda *a: True)
    monkeypatch.setattr(setup.subprocess, "check_output", lambda *a, **k: arch + "\n")
    assert setup.architecture() == arch


@pytest.mark.parametrize("program", ["apt-get", "dpkg", "dpkg-query", "python3"])
def test_missing_package_tools_stop_before_architecture_query(program, monkeypatch):
    monkeypatch.setattr(setup.platform, "system", lambda: "Linux")
    monkeypatch.setattr(
        setup.os, "access", lambda path, _: path != "/usr/bin/" + program
    )
    child = Mock()
    monkeypatch.setattr(setup.subprocess, "check_output", child)
    with pytest.raises(setup.SetupError, match=program):
        setup.architecture()
    child.assert_not_called()


def test_missing_python_feature_requirement_stops(monkeypatch):
    monkeypatch.setattr(setup.platform, "system", lambda: "Linux")
    monkeypatch.setattr(setup.sys, "version_info", (3, 10))
    with pytest.raises(setup.SetupError, match="Python 3.11"):
        setup.architecture()


def test_cancel_and_check_never_download_or_elevate(user_flow, monkeypatch):
    download = Mock(side_effect=AssertionError("must not download"))
    monkeypatch.setattr(setup, "download", download)
    monkeypatch.setattr("builtins.input", lambda _: "no")
    assert setup.main() == 0
    monkeypatch.setattr("sys.argv", ["installer", "--check"])
    assert setup.main() == 0
    download.assert_not_called()
    user_flow.assert_not_called()


@pytest.mark.parametrize("name", ["key", "package"])
def test_changed_download_never_elevates(name, user_flow, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _: "install")
    calls = []

    def corrupt(url, destination, expected, limit):
        calls.append(url)
        if name == "key" or len(calls) == 2:
            destination.write_bytes(b"changed bytes")
            setup.validate_file(destination, expected)

    monkeypatch.setattr(setup, "download", corrupt)
    assert setup.main() == 1
    assert len(calls) == (1 if name == "key" else 2)
    user_flow.assert_not_called()


def test_custom_configuration_is_retained(configured):
    key, source = configured
    key.write_bytes(b"operator key")
    source.write_bytes(b"operator source")
    with pytest.raises(setup.SetupError, match="custom settings"):
        setup.check_configuration()
    assert key.read_bytes() == b"operator key"
    assert source.read_bytes() == b"operator source"


def test_matching_manual_configuration_is_reused_without_rewrite(configured):
    key, source = configured
    key.write_bytes(b"key")
    source.write_bytes(setup.SOURCE)
    key.chmod(0o644)
    source.chmod(0o644)
    before = (key.stat().st_mtime_ns, source.stat().st_mtime_ns)
    setup.check_configuration()
    assert before == (key.stat().st_mtime_ns, source.stat().st_mtime_ns)
    assert key.read_bytes() == b"key" and source.read_bytes() == setup.SOURCE


@pytest.mark.parametrize(
    "kind", ["key-link", "source-link", "parent-link", "unsafe-mode"]
)
def test_unsafe_configuration_is_not_replaced(kind, configured, tmp_path, monkeypatch):
    key, source = configured
    key.write_bytes(b"key")
    source.write_bytes(setup.SOURCE)
    key.chmod(0o644)
    source.chmod(0o644)
    if kind.endswith("-link") and kind != "parent-link":
        path = key if kind == "key-link" else source
        path.unlink()
        path.symlink_to(tmp_path / "missing")
    elif kind == "parent-link":
        (tmp_path / "link").symlink_to(tmp_path, target_is_directory=True)
        monkeypatch.setattr(setup, "SOURCE_PATH", tmp_path / "link/sovereign.list")
    else:
        key.chmod(0o666)
    with pytest.raises(setup.SetupError):
        setup.check_configuration()


def root_install(stage, monkeypatch):
    """Load the exact by-value helper with inert privileged system commands."""
    monkeypatch.setattr(setup.os, "geteuid", lambda: 0)
    monkeypatch.setattr(setup.platform, "system", lambda: "Linux")
    monkeypatch.setattr(setup.os, "access", lambda *a: True)
    monkeypatch.setattr(
        setup.platform,
        "freedesktop_os_release",
        lambda: {"ID": "debian", "VERSION_ID": "13"},
    )
    monkeypatch.setattr(
        setup.subprocess,
        "check_output",
        lambda command, **k: (
            "amd64\n"
            if command[0].endswith("/dpkg")
            else "install ok installed " + setup.VERSION
        ),
    )
    monkeypatch.setitem(setup.PACKAGES, "amd64", hashlib.sha256(b"package").hexdigest())
    command = setup.system_command(stage, "amd64")
    assert command[:4] == ["/usr/bin/sudo", "/usr/bin/python3", "-I", "-c"]
    namespace = {"__name__": "root_helper_test"}
    exec(compile(command[4], "by-value-root-helper", "exec"), namespace)  # noqa: S102 - exact owned helper, system calls replaced before use
    return lambda: namespace["install"](json.loads(command[5]), str(stage))


@pytest.mark.parametrize("failure", ["digest", "update", "dependencies"])
def test_privileged_failure_never_executes_package(
    failure, configured, tmp_path, monkeypatch
):
    key, _ = configured
    stage = tmp_path / "stage"
    stage.mkdir()
    (stage / key.name).write_bytes(b"key")
    package = stage / ("foxlight-sovereign_" + setup.VERSION + "_amd64.deb")
    package.write_bytes(b"package")
    install = root_install(stage, monkeypatch)
    failure_result = subprocess.CalledProcessError(1, "apt " + failure)
    commands = Mock(
        side_effect=[None, failure_result]
        if failure == "dependencies"
        else failure_result
    )
    monkeypatch.setattr(setup.subprocess, "run", commands)
    if failure == "digest":
        package.write_bytes(b"changed")
    with pytest.raises((RuntimeError, subprocess.CalledProcessError)):
        install()
    if failure == "digest":
        commands.assert_not_called()
        assert not key.exists()
    elif failure == "update":
        assert commands.call_count == 1
        assert commands.call_args.args[0][-1] == "update"
        assert "APT::Update::Error-Mode=any" in commands.call_args.args[0]
        assert "Acquire::Check-Valid-Until=true" in commands.call_args.args[0]
    else:
        assert commands.call_count == 2
        command = commands.call_args.args[0]
        assert "--no-remove" in command
        assert command[-4:-1] == ["--no-remove", "install", "-y"]
        assert "APT::Get::AllowUnauthenticated=false" in command


def test_privileged_processor_mismatch_stops_before_staging(
    configured, tmp_path, monkeypatch
):
    stage = tmp_path / "missing-inputs"
    install = root_install(stage, monkeypatch)
    monkeypatch.setattr(setup.subprocess, "check_output", lambda *a, **k: "arm64")
    commands = Mock()
    monkeypatch.setattr(setup.subprocess, "run", commands)
    with pytest.raises(RuntimeError, match="processor architecture"):
        install()
    commands.assert_not_called()
    assert not configured[0].exists()


def test_user_replacement_during_update_cannot_change_installed_bytes(
    configured, tmp_path, monkeypatch
):
    key, source = configured
    stage = tmp_path / "incoming"
    stage.mkdir()
    (stage / key.name).write_bytes(b"key")
    package = stage / ("foxlight-sovereign_" + setup.VERSION + "_amd64.deb")
    package.write_bytes(b"package")
    install = root_install(stage, monkeypatch)
    consumed = []

    def apt(command, **kwargs):
        if command[-1] == "update":
            package.write_bytes(b"ATTACK: unverified maintainer scripts")
            (stage / key.name).write_bytes(b"ATTACK: different key")
        else:
            protected = Path(command[-1])
            assert protected.parent != stage
            assert stat.S_IMODE(protected.stat().st_mode) == 0o644
            assert stat.S_IMODE(protected.parent.stat().st_mode) == 0o755
            consumed.append(protected.read_bytes())

    monkeypatch.setattr(setup.subprocess, "run", apt)
    install()
    assert consumed == [b"package"]
    assert key.read_bytes() == b"key"
    assert source.read_bytes() == setup.SOURCE
    assert package.read_bytes().startswith(b"ATTACK:")


@pytest.mark.parametrize(
    "body,limit,expected,https",
    [
        (b"key", 2, b"key", True),
        (b"changed", 100, b"key", True),
        (b"key", 100, b"key", False),
    ],
)
def test_download_size_digest_and_https_are_required(
    body, limit, expected, https, tmp_path, monkeypatch
):
    response = io.BytesIO(body)
    response.url = "https://example.org/key" if https else "http://example.org/key"
    monkeypatch.setattr(setup.urllib.request, "urlopen", lambda *a, **k: response)
    with pytest.raises(setup.SetupError):
        setup.download(
            "https://example.org/key",
            tmp_path / "key",
            hashlib.sha256(expected).hexdigest(),
            limit,
        )


def test_verification_uses_reviewed_native_release():
    import json

    manifest = json.loads((ROOT / "desktop/linux/inputs.json").read_text())
    version, revision = setup.VERSION.rsplit("-", 1)
    # Keep setup on the last published package until the 1.1.9 APT index is live.
    candidate = f"{manifest['version']}-{manifest['revision']}"
    if candidate == "1.1.9-29" and setup.VERSION == "1.0.0-23":
        assert (
            manifest["library"]["source_revision"]
            == "f489fbf2aaa5a6ee09b37dcede10515e28e02e18"
        )
    else:
        assert version == manifest["version"]
        # A new package recipe may lead the signed APT index by one revision.
        assert int(manifest["revision"]) - int(revision) in (0, 1)
    for workflow in ("apt-install.yml", "linux-setup.yml", "linux-graphical-setup.yml"):
        text = (ROOT / ".github/workflows" / workflow).read_text()
        assert 'foxlight-sovereign)" = ' + setup.VERSION + "\n" in text
    assert all(len(value) == 64 for value in setup.PACKAGES.values())
    assert setup.SOURCE == (
        b"deb [signed-by=/usr/share/keyrings/sovereign-archive-keyring.gpg] "
        b"https://apt.foxlight.ai sovereign main\n"
    )


@pytest.mark.parametrize("changed", [False, True])
def test_actual_documented_bootstrap_authenticates_before_execution(
    changed, monkeypatch
):
    import shlex

    guide = (ROOT / "docs/linux-distribution.md").read_text()
    block = (
        guide.split("## Guided setup (terminal)", 1)[1]
        .split("```sh\n", 1)[1]
        .split("```", 1)[0]
    )
    command = shlex.split(block)
    assert command[:3] == ["python3", "-I", "-c"]
    original = (ROOT / "scripts/install_sovereign_linux.py").read_bytes()
    assert hashlib.sha256(original).hexdigest() in command[3]
    response = io.BytesIO(original + b"changed" if changed else original)
    monkeypatch.setattr("urllib.request.urlopen", lambda *a, **k: response)
    child = Mock(return_value=0)
    monkeypatch.setattr("subprocess.call", child)
    with pytest.raises(SystemExit) as result:
        exec(compile(command[3], "documented-bootstrap", "exec"), {})  # noqa: S102 - owned documentation, inert download and process canaries
    if changed:
        assert "verification failed" in str(result.value)
        child.assert_not_called()
    else:
        assert result.value.code == 0
        assert child.call_args.args[0][1:3] == ["-I", "-c"]
        assert child.call_args.args[0][3] == original.decode()
