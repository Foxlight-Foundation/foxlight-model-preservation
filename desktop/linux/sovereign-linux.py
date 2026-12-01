"""Linux native lifecycle, system tray and file dialogs around the independent Library.

Only the distro Python imports GI. Model operations run in the bundled isolated
runtime. This process installs/starts no service, router or sharing worker.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import tempfile
import threading
from collections.abc import Callable, Mapping
from pathlib import Path
from urllib.parse import unquote, urlsplit

STARTUP = re.compile(r"Sovereign: (http://127\.0\.0\.1:[0-9]{1,5}/s/[0-9a-f]{64}/)\n")

AUTOSTART_FILENAME = "ai.foxlight.sovereign.desktop"
AUTOSTART_EXEC = "/usr/bin/sovereign"
LINUX_BRIDGE = """\
(() => {
  if (window.top !== window || !window.webkit || !window.webkit.messageHandlers) return;
  const raw = window.webkit.messageHandlers.sovereignNative;
  if (!raw) return;
  const pending = new Map();
  let next = 0;
  Object.defineProperty(window, '__sovereignNativeReply', {
    value: (reply) => {
      const waiting = pending.get(reply && reply.id);
      if (!waiting) return;
      pending.delete(reply.id);
      if (reply.error) waiting.reject(new Error(reply.error));
      else waiting.resolve('result' in reply ? reply.result : reply.path);
    },
  });
  const handler = (name) => Object.freeze({
    postMessage: (body) => new Promise((resolve, reject) => {
      const id = ++next;
      pending.set(id, { resolve, reject });
      raw.postMessage(JSON.stringify({ id, name, body }));
    }),
  });
  const names = [
    'chooseAdoptFolder',
    'chooseBackupFolder',
    'chooseLibraryFolder',
    'startAtSignIn',
  ];
  for (const name of names) {
    Object.defineProperty(window.webkit.messageHandlers, name, {
      value: handler(name),
    });
  }
})();
"""

SNI_OBJECT_PATH = "/StatusNotifierItem"
DBUSMENU_OBJECT_PATH = "/MenuBar"
SNI_WATCHER_NAME = "org.kde.StatusNotifierWatcher"
SNI_WATCHER_PATH = "/StatusNotifierWatcher"

MENU_OPEN_ID = 1
MENU_NOTE_ID = 2
MENU_SEPARATOR_ID = 3
MENU_QUIT_ID = 4

TRAY_MENU_ITEMS: dict[int, dict[str, str | bool]] = {
    MENU_OPEN_ID: {
        "label": "Open Sovereign",
        "enabled": True,
        "visible": True,
    },
    MENU_NOTE_ID: {
        "label": "Closing the window keeps sharing running",
        "enabled": False,
        "visible": True,
    },
    MENU_SEPARATOR_ID: {
        "type": "separator",
        "visible": True,
    },
    MENU_QUIT_ID: {
        "label": "Quit Sovereign",
        "enabled": True,
        "visible": True,
    },
}

SNI_INTROSPECTION_XML = """\
<node>
  <interface name="org.kde.StatusNotifierItem">
    <property name="Category" type="s" access="read"/>
    <property name="Id" type="s" access="read"/>
    <property name="Title" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconName" type="s" access="read"/>
    <property name="ItemIsMenu" type="b" access="read"/>
    <property name="Menu" type="o" access="read"/>
    <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
    <method name="Activate">
      <arg name="x" type="i" direction="in"/>
      <arg name="y" type="i" direction="in"/>
    </method>
    <method name="SecondaryActivate">
      <arg name="x" type="i" direction="in"/>
      <arg name="y" type="i" direction="in"/>
    </method>
    <method name="ContextMenu">
      <arg name="x" type="i" direction="in"/>
      <arg name="y" type="i" direction="in"/>
    </method>
    <method name="Scroll">
      <arg name="delta" type="i" direction="in"/>
      <arg name="orientation" type="s" direction="in"/>
    </method>
    <signal name="NewTitle"/>
    <signal name="NewIcon"/>
    <signal name="NewStatus">
      <arg name="status" type="s"/>
    </signal>
    <signal name="NewToolTip"/>
  </interface>
</node>
"""

DBUSMENU_INTROSPECTION_XML = """\
<node>
  <interface name="com.canonical.dbusmenu">
    <property name="Version" type="u" access="read"/>
    <property name="TextDirection" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconThemePath" type="as" access="read"/>
    <method name="GetLayout">
      <arg name="parentId" type="i" direction="in"/>
      <arg name="recursionDepth" type="i" direction="in"/>
      <arg name="propertyNames" type="as" direction="in"/>
      <arg name="revision" type="u" direction="out"/>
      <arg name="layout" type="(ia{sv}av)" direction="out"/>
    </method>
    <method name="GetGroupProperties">
      <arg name="ids" type="ai" direction="in"/>
      <arg name="propertyNames" type="as" direction="in"/>
      <arg name="properties" type="a(ia{sv})" direction="out"/>
    </method>
    <method name="GetProperty">
      <arg name="id" type="i" direction="in"/>
      <arg name="name" type="s" direction="in"/>
      <arg name="value" type="v" direction="out"/>
    </method>
    <method name="Event">
      <arg name="id" type="i" direction="in"/>
      <arg name="eventId" type="s" direction="in"/>
      <arg name="data" type="v" direction="in"/>
      <arg name="timestamp" type="u" direction="in"/>
    </method>
    <method name="EventGroup">
      <arg name="events" type="a(isvu)" direction="in"/>
      <arg name="idErrors" type="ai" direction="out"/>
    </method>
    <method name="AboutToShow">
      <arg name="id" type="i" direction="in"/>
      <arg name="needUpdate" type="b" direction="out"/>
    </method>
    <method name="AboutToShowGroup">
      <arg name="ids" type="ai" direction="in"/>
      <arg name="updatesNeeded" type="ai" direction="out"/>
      <arg name="idErrors" type="ai" direction="out"/>
    </method>
    <signal name="ItemsPropertiesUpdated">
      <arg name="updatedProps" type="a(ia{sv})"/>
      <arg name="removedProps" type="a(ias)"/>
    </signal>
    <signal name="LayoutUpdated">
      <arg name="revision" type="u"/>
      <arg name="parent" type="i"/>
    </signal>
    <signal name="ItemActivationRequested">
      <arg name="id" type="i"/>
      <arg name="timestamp" type="u"/>
    </signal>
  </interface>
</node>
"""


def menu_item_properties(
    item_id: int, property_names: list[str] | tuple[str, ...] = ()
) -> dict[str, str | bool]:
    """Return the requested dbusmenu properties for a tray item."""
    if item_id == 0:
        props: dict[str, str | bool] = {"children-display": "submenu"}
    else:
        props = dict(TRAY_MENU_ITEMS.get(item_id, {}))
    if not property_names:
        return props
    wanted = set(property_names)
    return {key: value for key, value in props.items() if key in wanted}


def menu_layout(
    parent_id: int,
    recursion_depth: int,
    property_names: list[str] | tuple[str, ...] = (),
) -> tuple[
    int,
    tuple[int, dict[str, str | bool], list[tuple[int, dict[str, str | bool], list]]],
]:
    """Build the pure-Python com.canonical.dbusmenu GetLayout tree."""
    children: list[tuple[int, dict[str, str | bool], list]] = []
    if parent_id == 0 and recursion_depth != 0:
        for item_id in TRAY_MENU_ITEMS:
            children.append(
                (item_id, menu_item_properties(item_id, property_names), [])
            )
    return 1, (parent_id, menu_item_properties(parent_id, property_names), children)


def dispatch_menu_event(
    item_id: int,
    event_id: str,
    *,
    on_open: Callable[[], object],
    on_quit: Callable[[], object],
) -> bool:
    """Handle one com.canonical.dbusmenu Event call."""
    if event_id != "clicked":
        return False
    if item_id == MENU_OPEN_ID:
        on_open()
        return True
    if item_id == MENU_QUIT_ID:
        on_quit()
        return True
    return False


def should_hide_on_close(
    *, tray_active: bool, quitting: bool, running: bool, fatal_error: bool
) -> bool:
    """Hide to the tray on window close only while a tray host can reopen it."""
    return tray_active and not quitting and running and not fatal_error


def autostart_path(env: Mapping[str, str] | None = None) -> Path:
    """Per-user XDG autostart desktop file path for Sovereign."""
    source = os.environ if env is None else env
    raw = source.get("XDG_CONFIG_HOME", "").strip()
    base = Path(raw) if raw and Path(raw).is_absolute() else Path.home() / ".config"
    return base / "autostart" / AUTOSTART_FILENAME


def autostart_desktop_entry(exec_path: str = AUTOSTART_EXEC) -> str:
    """Return a standard XDG autostart entry that starts Sovereign quietly."""
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Sovereign\n"
        "Comment=Keep your own copies of AI models\n"
        f"Exec={exec_path} --background\n"
        "Icon=ai.foxlight.Sovereign\n"
        "Terminal=false\n"
        "X-GNOME-Autostart-enabled=true\n"
    )


def read_start_at_sign_in(env: Mapping[str, str] | None = None) -> bool:
    """Report whether the user's XDG autostart entry for Sovereign is enabled."""
    path = autostart_path(env)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped in {"Hidden=true", "X-GNOME-Autostart-enabled=false"}:
            return False
    return True


def write_start_at_sign_in(
    enabled: bool,
    *,
    exec_path: str = AUTOSTART_EXEC,
    env: Mapping[str, str] | None = None,
) -> bool:
    """Create or remove Sovereign's per-user XDG autostart desktop entry."""
    path = autostart_path(env)
    if not enabled:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=".sovereign-autostart-", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(autostart_desktop_entry(exec_path))
        os.chmod(tmp_name, 0o644)
        os.replace(tmp_name, path)
    except OSError:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return True


def handle_native_message(
    raw: str,
    *,
    uri: str,
    base: str,
    env: Mapping[str, str] | None = None,
    exec_path: str = AUTOSTART_EXEC,
    allow_autostart: bool = True,
) -> dict[str, object] | None:
    """Validate and answer one JSON bridge message from the Sovereign page."""
    try:
        message = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(message, dict):
        return None
    msg_id = message.get("id")
    if type(msg_id) is not int:
        return None
    if not permitted(base, uri):
        return {
            "id": msg_id,
            "error": "Native actions are available only from Sovereign.",
        }
    if message.get("name") != "startAtSignIn":
        return {"id": msg_id, "error": "Unsupported native action."}
    body = message.get("body")
    if not isinstance(body, dict):
        return {"id": msg_id, "error": "Invalid start-at-sign-in request."}
    if not allow_autostart:
        if not body:
            return {
                "id": msg_id,
                "result": {
                    "supported": False,
                    "enabled": False,
                    "requiresApproval": False,
                },
            }
        return {
            "id": msg_id,
            "error": "Start at sign-in is only available for your default Library.",
        }
    if not body:
        return {
            "id": msg_id,
            "result": {
                "supported": True,
                "enabled": read_start_at_sign_in(env),
                "requiresApproval": False,
            },
        }
    if len(body) == 1 and isinstance(body.get("enabled"), bool):
        try:
            state = write_start_at_sign_in(
                body["enabled"], exec_path=exec_path, env=env
            )
        except OSError:
            return {
                "id": msg_id,
                "error": "Could not update the desktop autostart entry.",
            }
        return {
            "id": msg_id,
            "result": {
                "supported": True,
                "enabled": state,
                "requiresApproval": False,
            },
        }
    return {"id": msg_id, "error": "Invalid start-at-sign-in request."}


def permitted(base: str, address: str) -> bool:
    """Keep page navigation and downloads inside this owner's exact ticket."""
    try:
        origin, target = urlsplit(base), urlsplit(address)
        path = unquote(target.path)
        return (
            target.scheme == origin.scheme == "http"
            and target.hostname == origin.hostname == "127.0.0.1"
            and target.port == origin.port
            and target.username is None
            and target.password is None
            and path.startswith(origin.path)
            and not any(part in (".", "..") for part in path.split("/"))
            and "\\" not in path
        )
    except ValueError:
        return False


FOLDER_ACTIONS: dict[str, tuple[str, str | None, str | None]] = {
    "chooseLibraryFolder": (
        "Choose a connected drive, network share or folder for model copies",
        "Sovereign Library",
        ".sovereign-library.json",
    ),
    "chooseBackupFolder": (
        "Choose a connected drive or folder for backups",
        "Sovereign Backups",
        ".sovereign-backup.json",
    ),
    "chooseAdoptFolder": (
        "Choose a local model folder to review",
        None,
        None,
    ),
}


def resolve_folder_path(chosen: Path, action: str) -> str:
    """Resolve the target directory for a folder choice without doubling suffixes."""
    _, subfolder, marker = FOLDER_ACTIONS[action]
    if subfolder is None:
        return str(chosen)
    if chosen.name == subfolder or (marker is not None and (chosen / marker).is_file()):
        return str(chosen)
    return str(chosen / subfolder)


def parse_folder_request(
    raw: str, *, uri: str, base: str
) -> tuple[int, str] | dict[str, object] | None:
    """Return ``(msg_id, action)`` for a valid folder request, or an error/None."""
    try:
        message = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(message, dict):
        return None
    msg_id = message.get("id")
    if type(msg_id) is not int:
        return None
    name = message.get("name")
    if name not in FOLDER_ACTIONS:
        return None
    if not permitted(base, uri):
        return {
            "id": msg_id,
            "error": "Folder selection is available only from Sovereign.",
        }
    body = message.get("body")
    if not isinstance(body, dict) or body:
        return {
            "id": msg_id,
            "error": "Folder selection is available only from Sovereign.",
        }
    return (msg_id, str(name))


def owner_environment() -> dict[str, str]:
    """Omit ambient Python, proxies and loaders from the owned child runtime."""
    environment = {
        "HOME": str(Path.home()),
        "PATH": "/usr/bin:/bin",
        "LANG": "C.UTF-8",
    }
    # Preserve explicit per-user storage choices and desktop folder/dialog support.
    for name in (
        "XDG_DATA_HOME",
        "XDG_CONFIG_HOME",
        "XDG_DATA_DIRS",
        "XDG_RUNTIME_DIR",
        "XDG_CURRENT_DESKTOP",
        "XDG_SESSION_TYPE",
        "DISPLAY",
        "XAUTHORITY",
        "WAYLAND_DISPLAY",
        "DBUS_SESSION_BUS_ADDRESS",
    ):
        if name in os.environ:
            environment[name] = os.environ[name]
    return environment


def main() -> None:
    """Open the window, keep sharing running in the tray, and stop cleanly on Quit."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-directory", type=Path)
    parser.add_argument(
        "--background",
        action="store_true",
        help="start quietly in the system tray when a tray host is available",
    )
    args = parser.parse_args()
    if args.data_directory is not None and not args.data_directory.is_absolute():
        parser.error("data directory must be absolute")
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("WebKit2", "4.1")
    from gi.repository import Gio, GLib, Gtk, WebKit2

    GLib.set_prgname("ai.foxlight.Sovereign")
    GLib.set_application_name("Sovereign")

    def to_variant_props(props: dict[str, str | bool]) -> dict[str, GLib.Variant]:
        return {
            key: (
                GLib.Variant("b", value)
                if isinstance(value, bool)
                else GLib.Variant("s", value)
            )
            for key, value in props.items()
        }

    def layout_tuple(
        node: tuple[int, dict[str, str | bool], list],
    ) -> tuple[int, dict[str, GLib.Variant], list[GLib.Variant]]:
        node_id, props, children = node
        return (
            node_id,
            to_variant_props(props),
            [GLib.Variant("(ia{sv}av)", layout_tuple(child)) for child in children],
        )

    class StatusNotifierTray:
        """Native StatusNotifierItem + dbusmenu over Gio.DBus with no extra packages."""

        def __init__(
            self,
            on_open: Callable[[], object],
            on_quit: Callable[[], object],
        ) -> None:
            self.on_open = on_open
            self.on_quit = on_quit
            self.active = False
            self._registered = False
            self._connection = None
            self._sni_reg = 0
            self._menu_reg = 0
            self._watch_id = 0
            self._signal_sub = 0
            try:
                connection = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            except GLib.Error:
                return
            self._connection = connection
            sni_info = Gio.DBusNodeInfo.new_for_xml(SNI_INTROSPECTION_XML)
            menu_info = Gio.DBusNodeInfo.new_for_xml(DBUSMENU_INTROSPECTION_XML)
            try:
                self._sni_reg = connection.register_object(
                    SNI_OBJECT_PATH,
                    sni_info.interfaces[0],
                    self._sni_method,
                    self._sni_get_property,
                    None,
                )
                self._menu_reg = connection.register_object(
                    DBUSMENU_OBJECT_PATH,
                    menu_info.interfaces[0],
                    self._menu_method,
                    self._menu_get_property,
                    None,
                )
            except GLib.Error:
                self.close()
                return
            self._signal_sub = connection.signal_subscribe(
                SNI_WATCHER_NAME,
                SNI_WATCHER_NAME,
                None,
                SNI_WATCHER_PATH,
                None,
                Gio.DBusSignalFlags.NONE,
                self._watcher_signal,
            )
            self._watch_id = Gio.bus_watch_name_on_connection(
                connection,
                SNI_WATCHER_NAME,
                Gio.BusNameWatcherFlags.NONE,
                self._watcher_appeared,
                self._watcher_vanished,
            )

        def _watcher_appeared(self, connection, _name, _owner) -> None:
            connection.call(
                SNI_WATCHER_NAME,
                SNI_WATCHER_PATH,
                SNI_WATCHER_NAME,
                "RegisterStatusNotifierItem",
                GLib.Variant("(s)", (SNI_OBJECT_PATH,)),
                None,
                Gio.DBusCallFlags.NONE,
                5000,
                None,
                self._register_done,
            )

        def _register_done(self, connection, result) -> None:
            try:
                connection.call_finish(result)
            except GLib.Error:
                self._registered = False
                self.active = False
                return
            self._registered = True
            self._check_host_registered()

        def _check_host_registered(self) -> None:
            if self._connection is None or not self._registered:
                self.active = False
                return
            self._connection.call(
                SNI_WATCHER_NAME,
                SNI_WATCHER_PATH,
                "org.freedesktop.DBus.Properties",
                "Get",
                GLib.Variant(
                    "(ss)", (SNI_WATCHER_NAME, "IsStatusNotifierHostRegistered")
                ),
                GLib.VariantType.new("(v)"),
                Gio.DBusCallFlags.NONE,
                5000,
                None,
                self._host_checked,
            )

        def _host_checked(self, connection, result) -> None:
            try:
                answer = connection.call_finish(result)
                self.active = bool(answer.unpack()[0]) and self._registered
            except GLib.Error:
                self.active = False

        def _watcher_signal(
            self, _connection, _sender, _path, _iface, signal_name, _params
        ) -> None:
            if signal_name in (
                "StatusNotifierHostRegistered",
                "StatusNotifierHostUnregistered",
            ):
                self._check_host_registered()

        def _watcher_vanished(self, _connection, _name) -> None:
            self._registered = False
            self.active = False

        def _sni_get_property(
            self, _connection, _sender, _path, _iface, prop_name
        ) -> GLib.Variant | None:
            values = {
                "Category": GLib.Variant("s", "ApplicationStatus"),
                "Id": GLib.Variant("s", "ai.foxlight.Sovereign"),
                "Title": GLib.Variant("s", "Sovereign"),
                "Status": GLib.Variant("s", "Active"),
                "IconName": GLib.Variant("s", "ai.foxlight.Sovereign"),
                "ItemIsMenu": GLib.Variant("b", False),
                "Menu": GLib.Variant("o", DBUSMENU_OBJECT_PATH),
                "ToolTip": GLib.Variant(
                    "(sa(iiay)ss)",
                    (
                        "ai.foxlight.Sovereign",
                        [],
                        "Sovereign",
                        "Closing the window keeps sharing running",
                    ),
                ),
            }
            return values.get(prop_name)

        def _sni_method(
            self, _connection, _sender, _path, _iface, method_name, _params, invocation
        ) -> None:
            if method_name in ("Activate", "SecondaryActivate"):
                GLib.idle_add(self._call_open)
            invocation.return_value(None)

        def _menu_get_property(
            self, _connection, _sender, _path, _iface, prop_name
        ) -> GLib.Variant | None:
            values = {
                "Version": GLib.Variant("u", 3),
                "TextDirection": GLib.Variant("s", "ltr"),
                "Status": GLib.Variant("s", "normal"),
                "IconThemePath": GLib.Variant("as", []),
            }
            return values.get(prop_name)

        def _menu_method(
            self, _connection, _sender, _path, _iface, method_name, params, invocation
        ) -> None:
            if method_name == "GetLayout":
                parent_id, depth, prop_names = params.unpack()
                revision, tree = menu_layout(parent_id, depth, prop_names)
                invocation.return_value(
                    GLib.Variant("(u(ia{sv}av))", (revision, layout_tuple(tree)))
                )
            elif method_name == "GetGroupProperties":
                ids, prop_names = params.unpack()
                items = [
                    (
                        item_id,
                        to_variant_props(menu_item_properties(item_id, prop_names)),
                    )
                    for item_id in ids
                ]
                invocation.return_value(GLib.Variant("(a(ia{sv}))", (items,)))
            elif method_name == "GetProperty":
                item_id, prop_name = params.unpack()
                props = to_variant_props(menu_item_properties(item_id, [prop_name]))
                value = props.get(prop_name, GLib.Variant("s", ""))
                invocation.return_value(GLib.Variant("(v)", (value,)))
            elif method_name == "Event":
                item_id, event_id, _data, _timestamp = params.unpack()
                dispatch_menu_event(
                    item_id,
                    event_id,
                    on_open=lambda: GLib.idle_add(self._call_open),
                    on_quit=lambda: GLib.idle_add(self._call_quit),
                )
                invocation.return_value(None)
            elif method_name == "EventGroup":
                (events,) = params.unpack()
                for item_id, event_id, _data, _timestamp in events:
                    dispatch_menu_event(
                        item_id,
                        event_id,
                        on_open=lambda: GLib.idle_add(self._call_open),
                        on_quit=lambda: GLib.idle_add(self._call_quit),
                    )
                invocation.return_value(GLib.Variant("(ai)", ([],)))
            elif method_name == "AboutToShow":
                invocation.return_value(GLib.Variant("(b)", (False,)))
            elif method_name == "AboutToShowGroup":
                invocation.return_value(GLib.Variant("(aiai)", ([], [])))
            else:
                invocation.return_value(None)

        def _call_open(self) -> bool:
            self.on_open()
            return False

        def _call_quit(self) -> bool:
            self.on_quit()
            return False

        def close(self) -> None:
            self.active = False
            self._registered = False
            if self._watch_id:
                Gio.bus_unwatch_name(self._watch_id)
                self._watch_id = 0
            if self._connection is not None:
                if self._signal_sub:
                    self._connection.signal_unsubscribe(self._signal_sub)
                    self._signal_sub = 0
                if self._sni_reg:
                    self._connection.unregister_object(self._sni_reg)
                    self._sni_reg = 0
                if self._menu_reg:
                    self._connection.unregister_object(self._menu_reg)
                    self._menu_reg = 0

    class Window:
        def __init__(self, application: Gtk.Application) -> None:
            self.application = application
            self.base = ""
            self.quitting = False
            self.fatal_error = False
            self.process = None
            self.active_downloads: dict[int, tuple[object, str]] = {}
            self.quit_after_saves = False
            self._quit_prompt_open = False
            self.window = Gtk.ApplicationWindow(
                application=application, title="Sovereign"
            )
            self.window.set_default_size(1180, 820)
            self.window.set_size_request(720, 520)
            self.window.set_icon_name("ai.foxlight.Sovereign")
            self.window.connect("delete-event", self.on_delete)
            self.status = Gtk.Label(label="Opening your Library…")
            self.window.add(self.status)
            self.start_hidden = bool(args.background)
            if not self.start_hidden:
                self.window.show_all()
            self.tray = StatusNotifierTray(
                on_open=self.present_window,
                on_quit=self.quit,
            )
            if self.start_hidden:
                # If no tray host registers shortly after sign-in, reveal the
                # window so the user is never left with an invisible process.
                GLib.timeout_add_seconds(3, self.reveal_if_no_tray)
            self.application.hold()
            resources = Path(__file__).resolve().parent
            command = [
                str(resources / "python/bin/python3"),
                "-I",
                "-B",
                str(resources / "native-cli.py"),
                "foxlight-sovereign",
                "--no-browser",
                "--stop-on-input-close",
            ]
            if args.data_directory is not None:
                command.extend(["--home", str(args.data_directory)])
            try:
                self.process = subprocess.Popen(  # noqa: S603 - fixed installed child
                    command,
                    cwd=resources,
                    env=owner_environment(),
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                )
            except OSError:
                self.fatal_error = True
                self.status.set_text(
                    "Sovereign could not start. Reinstall the application. "
                    "Your saved copies are kept."
                )
                self.present_window()
                return
            threading.Thread(target=self.observe, daemon=True).start()
            GLib.timeout_add_seconds(30, self.startup_timeout)

        def present_window(self) -> None:
            self.start_hidden = False
            self.window.show_all()
            self.window.present()

        def reveal_if_no_tray(self) -> bool:
            if self.start_hidden and not self.tray.active and not self.quitting:
                self.present_window()
            return False

        def update_title(self) -> None:
            if not self.active_downloads:
                self.window.set_title("Sovereign")
            elif len(self.active_downloads) == 1:
                _, label = next(iter(self.active_downloads.values()))
                self.window.set_title(f"Sovereign — Saving {label}…")
            else:
                self.window.set_title(
                    f"Sovereign — Saving {len(self.active_downloads)} files…"
                )

        def observe(self) -> None:
            # Read bounded startup lines, then drain stdout to EOF so child
            # prints never block or trigger SIGPIPE.
            if self.process is None or self.process.stdout is None:
                return
            resolved = False
            while not resolved:
                line = self.process.stdout.readline(4097)
                if not line:
                    break
                match = STARTUP.fullmatch(line.decode("utf-8", errors="replace"))
                if match:
                    try:
                        port = urlsplit(match[1]).port
                    except ValueError:
                        port = None
                    if port is not None and 0 < port <= 65535:
                        resolved = True
                        GLib.idle_add(self.ready, match[1])
            while self.process.stdout.read(4096):
                pass
            self.process.stdout.close()
            self.process.wait()
            GLib.idle_add(self.stopped)

        def startup_timeout(self) -> bool:
            if (
                not self.base
                and self.process is not None
                and self.process.poll() is None
            ):
                self.fatal_error = True
                self.status.set_text(
                    "Opening is taking longer than expected. You can close this "
                    "window safely; your saved copies are kept."
                )
                self.present_window()
            return False

        def ready(self, address: str) -> bool:
            if self.quitting:
                return False
            self.base = address
            context = WebKit2.WebContext.new_ephemeral()
            # GTK contexts need explicit sandbox enrollment before any web
            # process exists. Never inherit a distro-dependent default here.
            context.set_sandbox_enabled(True)
            if not context.get_sandbox_enabled():
                self.fatal_error = True
                self.status.set_text(
                    "Sovereign could not enable its browser sandbox. "
                    "Your saved copies are kept. Close this window to stop."
                )
                self.present_window()
                return False
            # Never persist the session ticket or relax TLS.
            context.connect("download-started", self.download)
            manager = WebKit2.UserContentManager()
            manager.register_script_message_handler("sovereignNative")
            manager.connect(
                "script-message-received::sovereignNative", self.native_message
            )
            manager.add_script(
                WebKit2.UserScript(
                    LINUX_BRIDGE,
                    WebKit2.UserContentInjectedFrames.TOP_FRAME,
                    WebKit2.UserScriptInjectionTime.START,
                    None,
                    None,
                )
            )
            self.view = WebKit2.WebView(
                web_context=context, user_content_manager=manager
            )
            # This metadata/file-management UI needs no GPU. Keep it usable on
            # software-rendered desktops and avoid partial accelerated frames.
            self.view.get_settings().set_hardware_acceleration_policy(
                WebKit2.HardwareAccelerationPolicy.NEVER
            )
            self.view.connect("decide-policy", self.policy)
            self.view.connect(
                "permission-request", lambda _, request: request.deny() or True
            )
            self.window.remove(self.status)
            self.window.add(self.view)
            self.view.show()
            if not self.start_hidden:
                self.window.show_all()
            self.view.load_uri(address)
            return False

        def send_native_reply(self, reply: dict[str, object]) -> None:
            script = f"window.__sovereignNativeReply({json.dumps(reply)})"
            if hasattr(self.view, "evaluate_javascript"):
                self.view.evaluate_javascript(script, -1, None, None, None, None, None)
            else:
                self.view.run_javascript(script, None, None, None)

        def native_message(self, _manager, result) -> None:
            try:
                raw = result.get_js_value().to_string()
            except AttributeError:
                return
            uri = self.view.get_uri() or ""
            folder_req = parse_folder_request(raw, uri=uri, base=self.base)
            if isinstance(folder_req, dict):
                self.send_native_reply(folder_req)
                return
            if isinstance(folder_req, tuple):
                msg_id, action = folder_req
                title, _, _ = FOLDER_ACTIONS[action]
                dialog = Gtk.FileChooserDialog(
                    title=title,
                    transient_for=self.window,
                    modal=True,
                    action=Gtk.FileChooserAction.SELECT_FOLDER,
                )
                dialog.set_local_only(True)
                dialog.add_buttons(
                    "Cancel",
                    Gtk.ResponseType.CANCEL,
                    "Choose",
                    Gtk.ResponseType.ACCEPT,
                )

                def on_folder_response(chooser, response_id) -> None:
                    chosen_path: str | None = None
                    if response_id == Gtk.ResponseType.ACCEPT:
                        filename = chooser.get_filename()
                        if filename is not None:
                            chosen_path = resolve_folder_path(Path(filename), action)
                    chooser.destroy()
                    self.send_native_reply({"id": msg_id, "path": chosen_path})

                dialog.connect("response", on_folder_response)
                dialog.show()
                return
            reply = handle_native_message(
                raw,
                uri=uri,
                base=self.base,
                allow_autostart=args.data_directory is None,
            )
            if reply is None:
                return
            self.send_native_reply(reply)

        def policy(self, view, decision, kind) -> bool:
            if kind in (
                WebKit2.PolicyDecisionType.NAVIGATION_ACTION,
                WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION,
            ):
                action = decision.get_navigation_action()
                address = action.get_request().get_uri()
                if permitted(self.base, address):
                    if kind == WebKit2.PolicyDecisionType.NAVIGATION_ACTION:
                        decision.use()
                    else:
                        decision.ignore()
                        view.load_uri(address)
                else:
                    decision.ignore()
                    try:
                        scheme = urlsplit(address).scheme.lower()
                    except ValueError:
                        scheme = ""
                    if action.is_user_gesture() and scheme == "https":
                        try:
                            Gio.AppInfo.launch_default_for_uri(address, None)
                        except GLib.Error:
                            pass
            elif kind == WebKit2.PolicyDecisionType.RESPONSE:
                if not permitted(self.base, decision.get_response().get_uri()):
                    decision.ignore()
                elif decision.is_mime_type_supported():
                    decision.use()
                else:
                    decision.download()
            else:
                decision.ignore()
            return True

        def _finish_download(self, item, failed: bool = False) -> None:
            entry = self.active_downloads.pop(id(item), None)
            self.update_title()
            if failed and entry is not None and not self.quitting:
                notice = Gtk.MessageDialog(
                    transient_for=self.window,
                    modal=True,
                    message_type=Gtk.MessageType.WARNING,
                    buttons=Gtk.ButtonsType.OK,
                    text="Could not finish saving the file",
                )
                notice.format_secondary_text(
                    "Check free disk space and folder permissions, "
                    "then try saving again."
                )
                notice.connect("response", lambda d, _r: d.destroy())
                notice.show()
            if self.quit_after_saves and not self.active_downloads:
                self.quit_after_saves = False
                self._begin_quit()

        def download(self, context, download) -> None:
            # Only exact authenticated local artifacts can reach a native Save.
            if not permitted(self.base, download.get_request().get_uri()):
                download.cancel()
                return

            def destination(item, suggested) -> bool:
                if not permitted(self.base, item.get_response().get_uri()):
                    item.cancel()
                    return True
                is_handoff = suggested.endswith(".foxhandoff")
                label = "sharing file" if is_handoff else "recovery kit"
                dialog = Gtk.FileChooserDialog(
                    title="Save sharing file" if is_handoff else "Save recovery kit",
                    transient_for=self.window,
                    modal=True,
                    action=Gtk.FileChooserAction.SAVE,
                )
                dialog.set_local_only(True)
                dialog.add_buttons(
                    "Cancel", Gtk.ResponseType.CANCEL, "Save", Gtk.ResponseType.ACCEPT
                )
                file_filter = Gtk.FileFilter()
                if is_handoff:
                    file_filter.set_name("Sovereign sharing handoff (*.foxhandoff)")
                    file_filter.add_pattern("*.foxhandoff")
                else:
                    file_filter.set_name("Sovereign recovery kit (*.foxkit)")
                    file_filter.add_pattern("*.foxkit")
                dialog.add_filter(file_filter)
                dialog.set_do_overwrite_confirmation(True)
                dialog.set_current_name(
                    "Sovereign-sharing.foxhandoff"
                    if is_handoff
                    else "Sovereign-recovery.foxkit"
                )

                def on_save_response(chooser, response_id) -> None:
                    filename = (
                        chooser.get_filename()
                        if response_id == Gtk.ResponseType.ACCEPT
                        else None
                    )
                    chooser.destroy()
                    if filename is not None:
                        item.set_allow_overwrite(True)
                        item.set_destination(Path(filename).as_uri())
                        self.active_downloads[id(item)] = (item, label)
                        self.update_title()
                        item.connect(
                            "finished",
                            lambda d: self._finish_download(d, failed=False),
                        )
                        item.connect(
                            "failed",
                            lambda d, _err: self._finish_download(d, failed=True),
                        )
                    else:
                        item.cancel()

                dialog.connect("response", on_save_response)
                dialog.show()
                return True

            download.connect("decide-destination", destination)

        def on_delete(self, *_args) -> bool:
            running = self.process is not None and self.process.poll() is None
            if should_hide_on_close(
                tray_active=self.tray.active,
                quitting=self.quitting or self.quit_after_saves,
                running=running,
                fatal_error=self.fatal_error,
            ):
                self.window.hide()
                return True
            return self.quit()

        def force_kill(self) -> bool:
            if self.process is not None and self.process.poll() is None:
                self.process.kill()
            return False

        def _begin_quit(self) -> None:
            if self.quitting:
                return
            self.quitting = True
            self.tray.close()
            self.window.set_sensitive(False)
            if self.process is not None and self.process.poll() is None:
                if self.process.stdin is not None:
                    try:
                        self.process.stdin.close()
                    except OSError:
                        pass
                self.process.terminate()
                GLib.timeout_add_seconds(30, self.force_kill)
            else:
                self.application.release()
                self.application.quit()

        def quit(self, *_args) -> bool:
            if self.quitting:
                return True
            if self.active_downloads and not self._quit_prompt_open:
                self._quit_prompt_open = True
                self.present_window()
                prompt = Gtk.MessageDialog(
                    transient_for=self.window,
                    modal=True,
                    message_type=Gtk.MessageType.WARNING,
                    buttons=Gtk.ButtonsType.NONE,
                    text="A save is still finishing",
                )
                prompt.format_secondary_text(
                    "Sovereign is still writing a recovery kit or sharing file. "
                    "Quitting now will cancel it."
                )
                prompt.add_button("Wait for it", 1)
                prompt.add_button("Quit now", 2)
                prompt.add_button("Cancel", Gtk.ResponseType.CANCEL)

                def on_quit_choice(dialog, response_id) -> None:
                    self._quit_prompt_open = False
                    dialog.destroy()
                    if response_id == 1:
                        self.quit_after_saves = True
                        if not self.active_downloads:
                            self.quit_after_saves = False
                            self._begin_quit()
                    elif response_id == 2:
                        for item, _ in list(self.active_downloads.values()):
                            item.cancel()
                        self.active_downloads.clear()
                        self.quit_after_saves = False
                        self._begin_quit()
                    else:
                        self.quit_after_saves = False

                prompt.connect("response", on_quit_choice)
                prompt.show()
                return True
            if self._quit_prompt_open:
                return True
            self._begin_quit()
            return True

        def stopped(self) -> bool:
            if self.quitting:
                self.application.release()
                self.application.quit()
            else:
                self.fatal_error = True
                if hasattr(self, "view"):
                    self.window.remove(self.view)
                    self.window.add(self.status)
                self.status.set_text(
                    "Sovereign stopped. Your saved copies are kept. Reopen to "
                    "continue. Another copy may already own this Library."
                )
                self.present_window()
            return False

    flags = (
        Gio.ApplicationFlags.NON_UNIQUE
        if args.data_directory is not None
        else Gio.ApplicationFlags.FLAGS_NONE
    )
    application = Gtk.Application(application_id="ai.foxlight.Sovereign", flags=flags)
    try:
        application.register(None)
        if args.background and application.get_is_remote():
            return
    except GLib.Error:
        pass
    state: dict[str, Window] = {}

    def on_activate(app: Gtk.Application) -> None:
        if "window" in state:
            state["window"].present_window()
            return
        state["window"] = Window(app)

    application.connect("activate", on_activate)
    for event in (signal.SIGTERM, signal.SIGINT):
        GLib.unix_signal_add(
            GLib.PRIORITY_DEFAULT,
            event,
            lambda: (
                (state["window"].quit() if "window" in state else application.quit())
                and False
            ),
        )
    application.run([])


if __name__ == "__main__":
    main()
