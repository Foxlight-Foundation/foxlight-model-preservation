"""Linux ticket confinement and ambient-runtime separation without a GUI import."""

import importlib.util
from pathlib import Path

import pytest

SHELL = Path(__file__).resolve().parents[1] / "desktop/linux/sovereign-linux.py"
spec = importlib.util.spec_from_file_location("sovereign_linux", SHELL)
assert spec is not None and spec.loader is not None
shell = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shell)
BASE = "http://127.0.0.1:43123/s/" + "a" * 64 + "/"


@pytest.mark.parametrize(
    "address",
    [BASE, BASE + "api/library?offset=0", BASE + "#library"],
)
def test_navigation_keeps_exact_origin_and_ticket(address):
    assert shell.permitted(BASE, address)


@pytest.mark.parametrize(
    "address",
    [
        "https://example.invalid/",
        BASE.replace(":43123", ":43124"),
        BASE.replace("127.0.0.1", "localhost"),
        BASE.replace("127.0.0.1", "127.0.0.1.example.invalid"),
        BASE.replace("/s/", "/another/"),
        BASE[:-1] + "suffix",
        BASE.replace("a" * 64, "b" * 64),
        BASE + "../other-ticket/",
        BASE + "%2e%2e/other-ticket/",
        BASE + "api%2f..%2fother/",
        BASE + "api%5c..%5cother/",
        BASE.replace("http://", "http://attacker@"),
        BASE.replace(":43123", ":70000"),
        "file:///etc/passwd",
        "javascript:alert(1)",
    ],
)
def test_other_origins_tickets_and_schemes_refuse(address):
    assert not shell.permitted(BASE, address)


def test_child_omits_ambient_python_proxy_and_loader(monkeypatch):
    for name in ("PYTHONPATH", "PYTHONHOME", "LD_PRELOAD", "HTTPS_PROXY"):
        monkeypatch.setenv(name, "/untrusted")
    monkeypatch.setenv("XDG_DATA_HOME", "/owned/data")
    result = shell.owner_environment()
    assert result["XDG_DATA_HOME"] == "/owned/data"
    assert result["PATH"] == "/usr/bin:/bin"
    for name in ("PYTHONPATH", "PYTHONHOME", "LD_PRELOAD", "HTTPS_PROXY"):
        assert name not in result


def test_installer_cache_paths_and_stale_stub_records_are_not_packaged(
    tmp_path, monkeypatch
):
    monkeypatch.syspath_prepend(str(SHELL.parents[2] / "scripts"))
    from build_linux import normalize_installer_metadata

    site = tmp_path / "site-packages"
    metadata = site / "example-1.dist-info"
    metadata.mkdir(parents=True)
    (site / "bin").mkdir()
    (site / "bin/example").write_text("#!/temporary/build/python\n")
    for name in ("uv_cache.json", "direct_url.json"):
        (metadata / name).write_text('{"build_specific":true}')
    (metadata / "RECORD").write_text(
        "example.py,sha256=preserve,12\n"
        "example-1.dist-info/uv_cache.json,,\n"
        "example-1.dist-info/direct_url.json,,\n"
        "../bin/example,,\n"
        "bin/another-stub,,\n"
        "example-1.dist-info/RECORD,,\n"
    )
    normalize_installer_metadata(site)
    assert not (site / "bin").exists()
    assert {path.name for path in metadata.iterdir()} == {"RECORD"}
    assert (metadata / "RECORD").read_text() == (
        "example.py,sha256=preserve,12\nexample-1.dist-info/RECORD,,\n"
    )


def test_tray_introspection_xml_is_valid():
    import xml.etree.ElementTree as ET

    sni = ET.fromstring(shell.SNI_INTROSPECTION_XML)  # noqa: S314 - constant XML
    assert sni.find("./interface[@name='org.kde.StatusNotifierItem']") is not None
    menu = ET.fromstring(shell.DBUSMENU_INTROSPECTION_XML)  # noqa: S314 - constant XML
    assert menu.find("./interface[@name='com.canonical.dbusmenu']") is not None


def test_tray_menu_layout_and_event_dispatch():
    revision, (root_id, root_props, children) = shell.menu_layout(0, -1, [])
    assert revision == 1
    assert root_id == 0
    assert root_props == {"children-display": "submenu"}
    assert [child[0] for child in children] == [
        shell.MENU_OPEN_ID,
        shell.MENU_NOTE_ID,
        shell.MENU_SEPARATOR_ID,
        shell.MENU_QUIT_ID,
    ]
    assert children[0][1]["label"] == "Open Sovereign"
    assert children[1][1]["enabled"] is False
    assert children[2][1]["type"] == "separator"
    assert children[3][1]["label"] == "Quit Sovereign"

    # Filtered properties and depth=0 obey com.canonical.dbusmenu rules.
    assert shell.menu_item_properties(shell.MENU_OPEN_ID, ["label"]) == {
        "label": "Open Sovereign"
    }
    _, (_, _, shallow_children) = shell.menu_layout(0, 0, [])
    assert shallow_children == []

    events: list[str] = []
    assert shell.dispatch_menu_event(
        shell.MENU_OPEN_ID,
        "clicked",
        on_open=lambda: events.append("open"),
        on_quit=lambda: events.append("quit"),
    )
    assert shell.dispatch_menu_event(
        shell.MENU_QUIT_ID,
        "clicked",
        on_open=lambda: events.append("open"),
        on_quit=lambda: events.append("quit"),
    )
    assert not shell.dispatch_menu_event(
        shell.MENU_NOTE_ID,
        "clicked",
        on_open=lambda: events.append("open"),
        on_quit=lambda: events.append("quit"),
    )
    assert not shell.dispatch_menu_event(
        shell.MENU_OPEN_ID,
        "hovered",
        on_open=lambda: events.append("open"),
        on_quit=lambda: events.append("quit"),
    )
    assert events == ["open", "quit"]


def test_close_hides_to_tray_only_when_tray_host_is_active():
    assert shell.should_hide_on_close(
        tray_active=True, quitting=False, running=True, fatal_error=False
    )
    assert not shell.should_hide_on_close(
        tray_active=False, quitting=False, running=True, fatal_error=False
    )
    assert not shell.should_hide_on_close(
        tray_active=True, quitting=True, running=True, fatal_error=False
    )
    assert not shell.should_hide_on_close(
        tray_active=True, quitting=False, running=False, fatal_error=False
    )
    assert not shell.should_hide_on_close(
        tray_active=True, quitting=False, running=True, fatal_error=True
    )


def test_xdg_autostart_roundtrip_and_bridge_confinement(tmp_path):
    import json

    env = {"XDG_CONFIG_HOME": str(tmp_path / "xdg-config")}
    assert not shell.read_start_at_sign_in(env)

    # Read status through the bridge.
    status = shell.handle_native_message(
        json.dumps({"id": 1, "name": "startAtSignIn", "body": {}}),
        uri=BASE,
        base=BASE,
        env=env,
    )
    assert status == {
        "id": 1,
        "result": {"supported": True, "enabled": False, "requiresApproval": False},
    }

    # Enable start at sign-in -> writes per-user XDG autostart desktop file.
    enabled = shell.handle_native_message(
        json.dumps({"id": 2, "name": "startAtSignIn", "body": {"enabled": True}}),
        uri=BASE + "#/settings",
        base=BASE,
        env=env,
    )
    assert enabled == {
        "id": 2,
        "result": {"supported": True, "enabled": True, "requiresApproval": False},
    }
    desktop = shell.autostart_path(env)
    assert desktop.is_file()
    text = desktop.read_text(encoding="utf-8")
    assert "Exec=/usr/bin/sovereign --background\n" in text
    assert shell.read_start_at_sign_in(env)

    # Hidden=true or X-GNOME-Autostart-enabled=false counts as disabled.
    desktop.write_text(text + "Hidden=true\n", encoding="utf-8")
    assert not shell.read_start_at_sign_in(env)

    # Disable removes the file cleanly.
    disabled = shell.handle_native_message(
        json.dumps({"id": 3, "name": "startAtSignIn", "body": {"enabled": False}}),
        uri=BASE,
        base=BASE,
        env=env,
    )
    assert disabled == {
        "id": 3,
        "result": {"supported": True, "enabled": False, "requiresApproval": False},
    }
    assert not desktop.exists()

    # Untrusted origins and malformed payloads are refused without touching disk.
    refused = shell.handle_native_message(
        json.dumps({"id": 4, "name": "startAtSignIn", "body": {"enabled": True}}),
        uri="https://example.invalid/",
        base=BASE,
        env=env,
    )
    assert refused and "error" in refused
    assert not desktop.exists()
    bad_payload = shell.handle_native_message(
        json.dumps(
            {
                "id": 5,
                "name": "startAtSignIn",
                "body": {"enabled": True, "extra": 1},
            }
        ),
        uri=BASE,
        base=BASE,
        env=env,
    )
    assert bad_payload and "error" in bad_payload
    assert not desktop.exists()


def test_native_bridge_disables_autostart_for_isolated_data_directory(
    tmp_path: Path,
) -> None:
    import json

    env = {"XDG_CONFIG_HOME": str(tmp_path)}
    status = shell.handle_native_message(
        json.dumps({"id": 10, "name": "startAtSignIn", "body": {}}),
        uri=BASE,
        base=BASE,
        env=env,
        allow_autostart=False,
    )
    assert status == {
        "id": 10,
        "result": {"supported": False, "enabled": False, "requiresApproval": False},
    }
    refused = shell.handle_native_message(
        json.dumps({"id": 11, "name": "startAtSignIn", "body": {"enabled": True}}),
        uri=BASE,
        base=BASE,
        env=env,
        allow_autostart=False,
    )
    assert refused and "error" in refused
    assert not shell.autostart_path(env).exists()


def test_folder_picker_request_validation_and_deduplication(tmp_path: Path) -> None:
    import json

    req = shell.parse_folder_request(
        json.dumps({"id": 20, "name": "chooseLibraryFolder", "body": {}}),
        uri=BASE,
        base=BASE,
    )
    assert req == (20, "chooseLibraryFolder")
    adopt_req = shell.parse_folder_request(
        json.dumps({"id": 21, "name": "chooseAdoptFolder", "body": {}}),
        uri=BASE,
        base=BASE,
    )
    assert adopt_req == (21, "chooseAdoptFolder")
    refused = shell.parse_folder_request(
        json.dumps({"id": 22, "name": "chooseBackupFolder", "body": {}}),
        uri="https://example.invalid/",
        base=BASE,
    )
    assert isinstance(refused, dict) and "error" in refused

    # Fresh directory appends dedicated Sovereign subfolder; Adopt keeps raw path.
    assert shell.resolve_folder_path(tmp_path, "chooseLibraryFolder") == str(
        tmp_path / "Sovereign Library"
    )
    assert shell.resolve_folder_path(tmp_path, "chooseBackupFolder") == str(
        tmp_path / "Sovereign Backups"
    )
    assert shell.resolve_folder_path(tmp_path, "chooseAdoptFolder") == str(tmp_path)

    # Re-attaching an existing Library or Backup folder never doubles the suffix.
    named_lib = tmp_path / "Sovereign Library"
    assert shell.resolve_folder_path(named_lib, "chooseLibraryFolder") == str(named_lib)
    marked_lib = tmp_path / "custom-lib"
    marked_lib.mkdir()
    (marked_lib / ".sovereign-library.json").write_text("{}", encoding="utf-8")
    assert shell.resolve_folder_path(marked_lib, "chooseLibraryFolder") == str(
        marked_lib
    )


def test_owner_environment_preserves_desktop_dialog_vars(monkeypatch) -> None:
    monkeypatch.setenv("XAUTHORITY", "/run/user/1000/xauth")
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "GNOME")
    monkeypatch.setenv("PYTHONPATH", "/evil")
    env = shell.owner_environment()
    assert env["XAUTHORITY"] == "/run/user/1000/xauth"
    assert env["XDG_CURRENT_DESKTOP"] == "GNOME"
    assert "PYTHONPATH" not in env
