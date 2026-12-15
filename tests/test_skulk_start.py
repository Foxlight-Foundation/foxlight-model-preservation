"""The operator can request Desktop startup without acquiring placement rights."""

import json
import plistlib
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_phase2_bridge import _adopt_sample_copy

from foxlight_model_preservation.local_host import skulk_start
from foxlight_model_preservation.local_host.owner import LocalOwner
from foxlight_model_preservation.models import PreservationError


def test_supported_package_required(tmp_path, monkeypatch):
    monkeypatch.setattr(skulk_start, "sys", SimpleNamespace(platform="darwin"))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    verify = skulk_start.is_skulk_bundle
    bundle = tmp_path / "Applications/Skulk.app"
    monkeypatch.setattr(
        skulk_start, "is_skulk_bundle", lambda p: p == bundle and verify(p)
    )

    binary = bundle / "Contents/MacOS/SkulkDesktop"
    binary.parent.mkdir(parents=True)
    binary.write_bytes(b"fixture")
    binary.chmod(0o755)
    info = bundle / "Contents/Info.plist"
    info.write_bytes(
        plistlib.dumps(
            dict(
                CFBundleIdentifier="ai.foxlight.skulk.desktop",
                CFBundleExecutable="SkulkDesktop",
            )
        )
    )
    assert skulk_start.desktop() is None
    marker = bundle / "Contents/Resources/SovereignStartV1"
    marker.parent.mkdir()
    marker.touch()
    assert skulk_start.desktop() == bundle
    info.write_bytes(b"wrong package")
    assert skulk_start.desktop() is None


@pytest.fixture
def operator(tmp_path, monkeypatch):
    # Model the two processes on a virtual clock. Never run the installed app.
    monkeypatch.setattr(skulk_start, "sys", SimpleNamespace(platform="linux"))
    state = SimpleNamespace(now=0, opened=[], answer="ready", go=0, on_ack=None)
    root = tmp_path / ".sovereign-skulk-v1"

    def tick(seconds):
        state.now += seconds
        if not state.opened or state.answer == "absent":
            return
        for ask in root.glob("ask-*"):
            ask.rename(root / ask.name.replace("ask-", "ack-"))
            if state.on_ack:
                state.on_ack()
        for go in root.glob("go-*"):
            go.rename(root / go.name.replace("go-", "starting-"))
            state.go += 1
        for pending in root.glob("starting-*"):
            if state.answer != "timeout":
                pending.rename(
                    root / pending.name.replace("starting-", state.answer + "-")
                )

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    monkeypatch.setattr(skulk_start, "desktop", lambda: tmp_path / "Skulk")
    monkeypatch.setattr(skulk_start, "_open", state.opened.append)
    monkeypatch.setattr(
        skulk_start,
        "time",
        SimpleNamespace(
            time=lambda: 1700000000 + state.now, monotonic=lambda: state.now, sleep=tick
        ),
    )
    return state


def test_only_explicit_permission_and_current_copy(tmp_path, operator):
    home = tmp_path / "owner"
    with closing(LocalOwner(home)) as owner:
        copy_id, manifest_id, _ = _adopt_sample_copy(owner, tmp_path)
        body = dict(copy_id=copy_id, manifest_id=manifest_id)
        assert owner.read()["skulk_start"] is False
        assert owner.control("runtimes-detect", {})["startup"] == {
            "available": True,
            "allowed": False,
        }
        assert owner.control("skulk-start", body) == {"state": "denied"}
        for extra in ({"enabled": 1}, {"enabled": True, "app": "untrusted"}):
            with pytest.raises(PreservationError):
                owner.control("skulk-permission", extra)
        owner.control("skulk-permission", {"enabled": True})
        for extra in (
            {"manifest_id": "0" * 64},
            {"path": "untrusted"},
            {"action": "place"},
        ):
            with pytest.raises(PreservationError):
                owner.control("skulk-start", {**body, **extra})
        assert not operator.opened
    with closing(LocalOwner(home)) as owner:
        assert owner.read()["skulk_start"] is True
        assert owner.control("skulk-start", body) == {"state": "ready"}
        assert operator.go == 1 and len(operator.opened) == 1
        assert owner.control("runtimes-detect", {})["skulk"] is None
        owner.control("skulk-permission", {"enabled": False})
        assert owner.control("skulk-start", body) == {"state": "denied"}
        assert json.loads((home / skulk_start.PERMISSION).read_text()) == {
            "enabled": False
        }
        assert operator.go == 1


@pytest.mark.parametrize("reply", ["ready", "failed", "timeout", "absent"])
def test_bounded_handshake(tmp_path, operator, reply):
    operator.answer = reply
    root = tmp_path / ".sovereign-skulk-v1"
    assert skulk_start.start(lambda: True) == (
        "unavailable" if reply == "absent" else reply
    )
    assert operator.opened == [tmp_path / "Skulk"]
    assert operator.go == (0 if reply == "absent" else 1)
    assert operator.now < 76
    assert set(p.name for p in root.iterdir()) == {".write.lock"}


@pytest.mark.parametrize("platform", ["linux", "darwin", "win32"])
def test_only_windows_waits_for_the_tray(monkeypatch, operator, platform):
    monkeypatch.setattr(skulk_start, "sys", SimpleNamespace(platform=platform))
    assert skulk_start.start(lambda: True) == "ready"
    assert (operator.now >= 2.5) == (platform == "win32")


def test_revocation_and_overlapping_use(operator):
    allowed = True

    def revoke():
        nonlocal allowed
        assert skulk_start.start(lambda: True) == "busy"
        allowed = False

    operator.on_ack = revoke
    assert skulk_start.start(lambda: allowed) == "denied"
    assert operator.go == 0


@pytest.mark.parametrize("platform", ["darwin", "linux", "win32"])
def test_launch_uses_only_the_detected_app(tmp_path, monkeypatch, platform):
    app = tmp_path / "Skulk"
    monkeypatch.setattr(skulk_start, "sys", SimpleNamespace(platform=platform))
    monkeypatch.setattr(skulk_start, "desktop", lambda: app)
    monkeypatch.setenv("HF_TOKEN", "private")
    monkeypatch.setenv("SKULK_LIBP2P_NAMESPACE", "unrelated")
    calls = []

    def launch(command, **options):
        calls.append((command, options))
        return SimpleNamespace(wait=lambda: 0)

    monkeypatch.setattr(skulk_start.subprocess, "Popen", launch)
    monkeypatch.setattr(skulk_start.subprocess, "run", launch)
    monkeypatch.setattr(
        skulk_start.subprocess, "CREATE_BREAKAWAY_FROM_JOB", 0x01000000, raising=False
    )
    with pytest.raises(OSError):
        skulk_start._open(tmp_path / "other")
    assert not calls
    skulk_start._open(app)
    ((command, options),) = calls
    if platform == "darwin":
        assert command == ["/usr/bin/open", "-g", str(app)]
    else:
        args = ["--sovereign-start"] if platform == "linux" else []
        assert command == [str(app), *args]
        assert not {"HF_TOKEN", "SKULK_LIBP2P_NAMESPACE"} & options["env"].keys()
        assert options["creationflags"] == (0x01000000 if platform == "win32" else 0)
    assert not options.get("shell")
