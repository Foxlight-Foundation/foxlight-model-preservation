"""Actual standalone local server; no Core socket, SDK or model execution."""

import asyncio
import sys

import httpx
import pytest

pytest.importorskip("foxlight_model_preservation")
from foxlight_preservation_library.desktop import DesktopClient
from foxlight_preservation_library.server import LibraryServer

# These simulate the macOS and Linux pickers, which print POSIX paths; Windows
# has no system picker on the owner side (the Windows app supplies one).
POSIX_PICKER = pytest.mark.skipif(
    sys.platform == "win32", reason="simulates a macOS or Linux folder picker"
)


async def test_openface_controls_preserve_ticket_consent_and_large_review_boundary(
    tmp_path, monkeypatch
):
    from foxlight_model_preservation import openface_find

    searches = []
    monkeypatch.setattr(
        openface_find,
        "search",
        lambda *args, **kwargs: (
            searches.append((args, kwargs))
            or {"results": [], "total": 0, "next_offset": None}
        ),
    )
    monkeypatch.setattr(openface_find, "cached_selection", lambda *_a, **_kw: "pinned")

    class Candidate:
        def view(self, **_kwargs):
            return {
                "file_count": 100,
                "files": [
                    {
                        "path": ("p" * 180 + "/") * 5 + f"file-{i}.bin",
                        "sha256": "a" * 64,
                        "size_bytes": 1,
                    }
                    for i in range(100)
                ],
            }

    monkeypatch.setattr(openface_find, "lookup", lambda *_a, **_kw: Candidate())
    client = DesktopClient(tmp_path / "owner")
    server = LibraryServer(None, client, asyncio.get_running_loop())
    server.start()
    try:
        async with httpx.AsyncClient(trust_env=False) as browser:
            page = (await browser.get(server.url + "api/library?offset=0")).json()
            assert (
                page["openface_discovery"] is True and page["openface_search"] is False
            )
            source = server.url + "api/desktop-openface-source"
            assert (
                await browser.post(source, json={"enabled": True})
            ).status_code == 400
            headers = {"X-Preservation-Action": "operator"}
            forbidden = await browser.post(
                source,
                json={"enabled": True},
                headers={**headers, "Origin": "https://attacker.invalid"},
            )
            assert forbidden.status_code == 403
            peers = server.url + "api/desktop-openface-swarm"
            tracker = server.url + "api/desktop-openface-tracker"
            assert page["openface_tracker"] is False
            assert (
                await browser.post(tracker, json={"enabled": True})
            ).status_code == 400
            assert (
                await browser.post(
                    tracker,
                    json={"enabled": True},
                    headers={**headers, "Origin": "https://attacker.invalid"},
                )
            ).status_code == 403
            assert page["openface_swarm"] is False
            assert (
                await browser.post(peers, json={"enabled": True})
            ).status_code == 400
            assert (
                await browser.post(peers, json={"enabled": True}, headers=headers)
            ).json() == {"openface_swarm": True}
            page = (await browser.get(server.url + "api/library?offset=0")).json()
            assert page["openface_swarm"] is True
            assert not page["openface_search"] and not page["sovereign_swarm"]
            assert page["openface_tracker"] is False
            assert (
                await browser.post(source, json={"enabled": True}, headers=headers)
            ).is_success
            assert (
                await browser.post(tracker, json={"enabled": True}, headers=headers)
            ).json() == {"openface_tracker": True}
            assert (
                await browser.post(source, json={"enabled": False}, headers=headers)
            ).is_success
            assert (
                await browser.post(peers, json={"enabled": False}, headers=headers)
            ).json() == {"openface_swarm": False}
            page = (await browser.get(server.url + "api/library?offset=0")).json()
            assert page["openface_tracker"] is False
            search = server.url + "api/desktop-openface-search"
            refused = await browser.post(
                search, json={"query": "demo", "request_id": "before"}, headers=headers
            )
            assert (
                refused.status_code >= 400
                and refused.json()["error"] == "openface_search_not_enabled"
            )
            assert not searches
            assert (
                await browser.post(source, json={"enabled": True}, headers=headers)
            ).status_code == 200
            assert (
                await browser.post(
                    search,
                    json={"query": "demo", "request_id": "after"},
                    headers=headers,
                )
            ).status_code == 200
            assert len(searches) == 1
            assert page["openface_links"] is True
            linked = await browser.post(
                server.url + "api/desktop-openface-link",
                json={
                    "repository": "example/demo",
                    "expected_source": page["openface_source"],
                    "request_id": "link",
                },
                headers=headers,
            )
            assert linked.status_code == 200 and len(linked.content) > 64 * 1024
            assert len(linked.json()["files"]) == 100
            reviewed = await browser.post(
                server.url + "api/desktop-openface-review",
                json={"selection_id": "b" * 64, "request_id": "review"},
                headers=headers,
            )
            assert reviewed.status_code == 200 and len(reviewed.content) > 64 * 1024
            assert len(reviewed.json()["files"]) == 100
            assert (
                await browser.post(
                    server.url + "api/desktop-openface-cache-clear",
                    json={},
                    headers=headers,
                )
            ).status_code == 200
            assert (
                client.owner.read()["jobs"] == []
                and client.owner.read()["copies"] == []
            )
    finally:
        await asyncio.to_thread(server.close)
        await client.close()


@pytest.mark.parametrize(
    "error,expected",
    [
        (
            "complete_signed_companion_map_required",
            "complete_signed_companion_map_required",
        ),
        ("internal_failure_detail", "invalid_or_unsafe"),
    ],
)
async def test_companion_refusal_crosses_only_the_allowed_error_boundary(
    tmp_path,
    monkeypatch,
    error,
    expected,
):
    from foxlight_model_preservation.models import PreservationError

    from foxlight_preservation_library.client import CoreRefused

    client = DesktopClient(tmp_path / "owner")

    def refuse(*args):
        raise PreservationError(error)

    monkeypatch.setattr(client.owner, "control", refuse)
    try:
        with pytest.raises(CoreRefused, match=expected):
            await client.request("POST", "desktop-plan", {"kind": "receive"})
    finally:
        await client.close()


async def test_independent_owner_opens_empty_offline_and_keeps_ticket_boundary(
    tmp_path, monkeypatch
):
    client = DesktopClient(tmp_path / "owner")
    server = LibraryServer(None, client, asyncio.get_running_loop())
    server.start()
    try:
        async with httpx.AsyncClient(trust_env=False) as browser:
            response = await browser.get(server.url + "api/library?offset=0")
            assert response.status_code == 200
            assert response.json()["host_kind"] == "sovereign"
            assert response.json()["jobs"] == []
            path = server.url + "api/desktop-search"
            assert (await browser.post(path, json={})).status_code == 400
            response = await browser.post(
                path,
                json={"query": "model"},
                headers={"X-Preservation-Action": "operator"},
            )
            assert response.status_code == 200
            assert response.json()["total"] == 0
            for action, expected in (
                ("desktop-source-read", {"sources": []}),
                (
                    "desktop-backup-read",
                    {"destinations": [], "total": 0, "next_offset": None},
                ),
                (
                    "desktop-sharing-read",
                    {"public_copies": [], "total": 0, "next_offset": None},
                ),
                (
                    "desktop-source-search",
                    {"results": [], "total": 0, "next_offset": None},
                ),
            ):
                path = server.url + "api/" + action
                assert (await browser.post(path, json={})).status_code == 400
                response = await browser.post(
                    path, json={}, headers={"X-Preservation-Action": "operator"}
                )
                assert response.status_code == 200
                assert response.json() == expected
                assert (
                    await browser.post(
                        path,
                        json={},
                        headers={
                            "X-Preservation-Action": "operator",
                            "Origin": "https://attacker.invalid",
                        },
                    )
                ).status_code == 403
            assert (
                await browser.get(
                    server.url + "api/library", headers={"Host": "attacker.invalid"}
                )
            ).status_code == 403
            assert (
                await browser.post(
                    path,
                    json={},
                    headers={
                        "Origin": "https://attacker.invalid",
                        "X-Preservation-Action": "operator",
                    },
                )
            ).status_code == 403
    finally:
        await asyncio.to_thread(server.close)
        await client.close()


async def test_interactive_folder_selection_can_take_longer_than_control_timeout(
    tmp_path, monkeypatch
):
    client = DesktopClient(tmp_path / "owner")

    async def delayed():
        await asyncio.sleep(13)
        return {"path": "/controlled/backup/Sovereign Backups"}

    monkeypatch.setattr(client.folders, "choose", delayed)
    server = LibraryServer(None, client, asyncio.get_running_loop())
    server.start()
    try:
        async with httpx.AsyncClient(trust_env=False, timeout=20) as browser:
            reply = await browser.post(
                server.url + "api/desktop-folder-choose",
                json={},
                headers={"X-Preservation-Action": "operator"},
            )
        assert reply.status_code == 200
        assert reply.json()["path"] == "/controlled/backup/Sovereign Backups"
    finally:
        await asyncio.to_thread(server.close)
        await client.close()


@pytest.mark.parametrize("stop", ["cancel_request", "close_application"])
async def test_cancelled_folder_picker_is_owned_and_terminated(
    tmp_path, monkeypatch, stop
):
    import sys

    import foxlight_preservation_library.folder_picker as picker
    from foxlight_preservation_library.client import CoreRefused

    client = DesktopClient(tmp_path / "owner")
    original = asyncio.create_subprocess_exec
    started = asyncio.Event()
    children = []

    async def spawn(*args, **kwargs):
        process = await original(
            sys.executable,
            "-c",
            "import time; time.sleep(60)",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        children.append(process)
        started.set()
        return process

    monkeypatch.setenv("DISPLAY", ":1")
    monkeypatch.setattr(picker.sys, "platform", "linux")
    monkeypatch.setattr(picker.shutil, "which", lambda *a, **kw: "/usr/bin/zenity")
    monkeypatch.setattr(picker.asyncio, "create_subprocess_exec", spawn)
    task = asyncio.create_task(client.request("POST", "desktop-folder-choose", {}))
    try:
        await asyncio.wait_for(started.wait(), 5)
        with pytest.raises(CoreRefused, match="folder_picker_busy"):
            await client.request("POST", "desktop-folder-choose", {})
        if stop == "cancel_request":
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            await client.close()
            await asyncio.gather(task, return_exceptions=True)
        assert children[0].returncode is not None
        assert client.folders._picker is None
    finally:
        if stop != "close_application":
            await client.close()


async def test_public_review_metadata_is_separate_from_compact_controls(
    tmp_path, monkeypatch
):
    client = DesktopClient(tmp_path / "owner")
    document = b'{"synthetic_review":"' + b"x" * 80_000 + b'"}'
    identity = "a" * 64

    def selected(plan):
        assert plan == identity
        return document

    monkeypatch.setattr(client.owner, "publication_review", selected)
    server = LibraryServer(None, client, asyncio.get_running_loop())
    server.start()
    try:
        async with httpx.AsyncClient(trust_env=False) as browser:
            response = await browser.get(
                server.url + "api/desktop-public-review/" + identity
            )
            assert response.status_code == 200
            assert response.content == document
            assert (
                await browser.get(
                    server.url + "api/desktop-public-review/" + identity,
                    headers={"Origin": "https://attacker.invalid"},
                )
            ).status_code == 403
    finally:
        await asyncio.to_thread(server.close)
        await client.close()


async def test_shutdown_drains_delayed_chooser_spawn_and_refuses_new_choosers(
    tmp_path, monkeypatch
):
    import sys

    import foxlight_preservation_library.folder_picker as picker
    from foxlight_preservation_library.client import CoreRefused

    client = DesktopClient(tmp_path / "owner")
    original = asyncio.create_subprocess_exec
    started, release = asyncio.Event(), asyncio.Event()
    children = []

    async def delayed(*args, **kwargs):
        process = await original(
            sys.executable,
            "-c",
            "import time; time.sleep(60)",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        children.append(process)
        started.set()
        await release.wait()
        return process

    monkeypatch.setenv("DISPLAY", ":1")
    monkeypatch.setattr(picker.sys, "platform", "linux")
    monkeypatch.setattr(picker.shutil, "which", lambda *a, **kw: "/usr/bin/zenity")
    monkeypatch.setattr(picker.asyncio, "create_subprocess_exec", delayed)
    request = asyncio.create_task(client.request("POST", "desktop-folder-choose", {}))
    await asyncio.wait_for(started.wait(), 5)
    closing = asyncio.create_task(client.close())
    try:
        await asyncio.sleep(0)
        assert (
            client.folders._closing
            and not closing.done()
            and client.folders._picker is None
        )
        with pytest.raises(CoreRefused, match="sovereign_owner_closing"):
            await client.request("POST", "desktop-folder-choose", {})
        assert len(children) == 1
        release.set()
        await asyncio.wait_for(closing, 5)
        with pytest.raises(CoreRefused, match="sovereign_owner_closing"):
            await request
        assert children[0].returncode is not None and client.folders._picker is None
    finally:
        release.set()
        await asyncio.gather(request, closing, return_exceptions=True)
        await client.close()


@POSIX_PICKER
async def test_linux_folder_selection_keeps_unicode_and_trailing_spaces(
    tmp_path, monkeypatch
):
    import sys

    import foxlight_preservation_library.folder_picker as picker

    original = asyncio.create_subprocess_exec
    client = DesktopClient(tmp_path / "owner")

    async def selected(*args, **kwargs):
        return await original(
            sys.executable,
            "-c",
            "import sys; sys.stdout.write('/controlled/備份  \\n')",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )

    monkeypatch.setenv("DISPLAY", ":1")
    monkeypatch.setattr(picker.sys, "platform", "linux")
    monkeypatch.setattr(picker.shutil, "which", lambda *a, **kw: "/usr/bin/zenity")
    monkeypatch.setattr(picker.asyncio, "create_subprocess_exec", selected)
    try:
        reply = await client.request("POST", "desktop-folder-choose", {})
        assert reply["path"] == "/controlled/備份  /Sovereign Backups"
        # The Library location gets its own dedicated folder name.
        reply = await client.request("POST", "desktop-library-folder-choose", {})
        assert reply["path"] == "/controlled/備份  /Sovereign Library"
    finally:
        await client.close()


def test_bucket_checks_get_time_for_their_real_outcome() -> None:
    """The page waits out the core's bounded bucket check and keychain calls.

    Reporting a timeout while the check carries on would let a bucket connect
    after the owner was told it failed.
    """
    from foxlight_preservation_library.server import CONTROL_TIMEOUTS

    # Three requests of at most 15 s each, then up to two 30 s keychain calls.
    assert CONTROL_TIMEOUTS["desktop-community-bucket-connect"] > 3 * 15 + 2 * 30
    assert CONTROL_TIMEOUTS["desktop-community-bucket-disconnect"] > 30


async def test_bucket_handoff_downloads_as_a_file_and_refuses_plainly(
    tmp_path, monkeypatch
):
    """The bucket's verification file is a download; failures stay stable codes."""
    from foxlight_model_preservation.models import PreservationError

    client = DesktopClient(tmp_path / "owner")
    document = b'{"schema_version":"foxlight.model-preservation.handoff.v1"}'
    identity = "ab" * 32
    asked: list[str] = []

    def handoff(manifest_id):
        asked.append(manifest_id)
        if manifest_id == "c" * 64:
            raise PreservationError("bucket_model_unavailable")
        if manifest_id == "d" * 64:
            raise PreservationError("private detail /Users/someone")
        return document

    monkeypatch.setattr(client.owner, "bucket_handoff", handoff)
    server = LibraryServer(None, client, asyncio.get_running_loop())
    server.start()
    try:
        async with httpx.AsyncClient(trust_env=False) as browser:
            path = server.url + "api/desktop-bucket-handoff/"
            response = await browser.get(path + identity)
            assert response.status_code == 200
            assert response.content == document
            assert response.headers["Content-Disposition"] == (
                'attachment; filename="Sovereign-bucket-'
                + identity[:12]
                + '.foxhandoff"'
            )
            assert response.headers["Cache-Control"] == "no-store"
            missing = await browser.get(path + "c" * 64)
            assert missing.status_code == 409
            assert missing.json() == {"error": "bucket_model_unavailable"}
            hidden = await browser.get(path + "d" * 64)
            assert hidden.json() == {"error": "invalid_or_unsafe"}
            assert (await browser.get(path + "not-an-id")).status_code != 200
            assert (
                await browser.get(
                    path + identity, headers={"Origin": "https://attacker.invalid"}
                )
            ).status_code == 403
            assert asked == [identity, "c" * 64, "d" * 64]
    finally:
        await asyncio.to_thread(server.close)
        await client.close()


async def test_bucket_contents_is_an_allowed_control(tmp_path):
    client = DesktopClient(tmp_path / "owner")
    server = LibraryServer(None, client, asyncio.get_running_loop())
    server.start()
    try:
        async with httpx.AsyncClient(trust_env=False) as browser:
            response = await browser.post(
                server.url + "api/desktop-community-bucket-contents",
                json={"offset": 0},
                headers={"X-Preservation-Action": "operator"},
            )
            assert response.status_code == 200
            assert response.json() == {
                "models": [],
                "total": 0,
                "offset": 0,
                "next_offset": None,
                "public_url": None,
            }
    finally:
        await asyncio.to_thread(server.close)
        await client.close()


@POSIX_PICKER
async def test_macos_folder_choice_comes_from_the_system_dialog(tmp_path, monkeypatch):
    import sys

    import foxlight_preservation_library.folder_picker as picker

    client = DesktopClient(tmp_path / "owner")
    original = asyncio.create_subprocess_exec
    commands: list[tuple[str, ...]] = []
    answers = iter([("/Volumes/Models/\n", 0), ("", 1)])

    async def spawn(*args, **kwargs):
        commands.append(args)
        printed, code = next(answers)
        return await original(
            sys.executable,
            "-c",
            f"import sys; sys.stdout.write({printed!r}); sys.exit({code})",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )

    monkeypatch.setattr(picker.sys, "platform", "darwin")
    osascript = tmp_path / "osascript"
    osascript.write_text("")
    monkeypatch.setattr(picker, "OSASCRIPT", osascript)
    monkeypatch.setattr(picker.asyncio, "create_subprocess_exec", spawn)
    try:
        chosen = await client.request("POST", "desktop-library-folder-choose", {})
        assert chosen == {"path": "/Volumes/Models/Sovereign Library"}
        # Cancelling the dialog chooses nothing.
        assert await client.request("POST", "desktop-library-folder-choose", {}) == {
            "path": None
        }
    finally:
        await client.close()
    assert commands[0][0] == str(osascript)
    assert "choose folder with prompt" in commands[0][-1]


def test_zenity_needs_an_active_display(monkeypatch):
    import foxlight_preservation_library.folder_picker as picker

    monkeypatch.setattr(picker.sys, "platform", "linux")
    monkeypatch.setattr(picker.shutil, "which", lambda *a, **kw: "/usr/bin/zenity")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    assert picker._folder_picker("Choose") is None
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    assert picker._folder_picker("Choose") is not None


def test_without_a_system_dialog_the_path_is_typed(monkeypatch):
    import foxlight_preservation_library.folder_picker as picker

    monkeypatch.setattr(picker.sys, "platform", "win32")
    assert picker._folder_picker("Choose") is None


def test_reveal_directory_uses_startfile_on_windows(tmp_path, monkeypatch):
    import foxlight_preservation_library.desktop as desktop

    opened: list[str] = []
    monkeypatch.setattr(desktop.sys, "platform", "win32")
    monkeypatch.setattr(desktop.os, "startfile", opened.append, raising=False)
    desktop._reveal_directory(tmp_path)
    assert opened == [str(tmp_path)]


async def test_desktop_reveal_turns_launcher_errors_into_core_refused(
    tmp_path, monkeypatch
):
    import subprocess

    import foxlight_preservation_library.desktop as desktop
    from foxlight_preservation_library.client import CoreRefused

    client = DesktopClient(tmp_path / "owner")
    folder = tmp_path / "restored"
    folder.mkdir()
    monkeypatch.setattr(client.owner, "artifact_directory", lambda _job: folder)

    def boom(_path):
        raise subprocess.CalledProcessError(1, "xdg-open")

    monkeypatch.setattr(desktop, "_reveal_directory", boom)
    try:
        with pytest.raises(CoreRefused, match="reveal_unavailable"):
            await client.request("POST", "desktop-reveal", {"job_id": "abc"})
    finally:
        await client.close()


@pytest.mark.parametrize(
    "code",
    [
        "adopt_folder_unavailable",
        "adopt_too_many_files",
        "adopt_file_missing",
        "held_copy_needs_swarm",
        "terms_acceptance_required",
        "community_upload_limit_invalid",
        "reveal_unavailable",
        "invalid_upload",
    ],
)
async def test_desktop_client_allows_user_facing_refusal_codes(
    tmp_path, monkeypatch, code
):
    from foxlight_model_preservation.models import PreservationError

    from foxlight_preservation_library.client import CoreRefused

    client = DesktopClient(tmp_path / "owner")
    monkeypatch.setattr(
        client.owner,
        "control",
        lambda *_args: (_ for _ in ()).throw(PreservationError(code)),
    )
    try:
        with pytest.raises(CoreRefused, match=code):
            await client.request("POST", "desktop-plan", {"kind": "receive"})
    finally:
        await client.close()


async def test_desktop_client_library_wraps_preservation_error(tmp_path, monkeypatch):
    from foxlight_model_preservation.models import PreservationError

    from foxlight_preservation_library.client import CoreRefused, LibraryCall

    client = DesktopClient(tmp_path / "owner")
    monkeypatch.setattr(
        client.owner,
        "read",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            PreservationError("sovereign_owner_closing")
        ),
    )
    try:
        with pytest.raises(CoreRefused, match="sovereign_owner_closing"):
            await client.library(LibraryCall(offset=0))
    finally:
        await client.close()


async def test_server_allows_large_review_responses_and_surfaces_put_refusals(
    tmp_path, monkeypatch
):
    from foxlight_model_preservation.models import PreservationError

    client = DesktopClient(tmp_path / "owner")
    server = LibraryServer(None, client, asyncio.get_running_loop())
    server.start()
    try:
        repositories = [f"publisher/model-version-{i:04d}" for i in range(2500)]
        big_files = [
            {"path": f"shard-{i:04d}.safetensors", "size": 1024} for i in range(4000)
        ]
        monkeypatch.setattr(
            client.owner,
            "control",
            lambda action, _body: (
                {"files": big_files}
                if action == "hub-review"
                else {"organization_repositories": repositories}
                if action == "pirate-face-search"
                else {"blob": "x" * 150_000}
            ),
        )
        monkeypatch.setattr(
            client.owner,
            "upload",
            lambda *_args: (_ for _ in ()).throw(PreservationError("invalid_upload")),
        )
        async with httpx.AsyncClient(trust_env=False) as browser:
            ok = await browser.post(
                server.url + "api/desktop-hub-review",
                json={"repository": "org/huge"},
                headers={"X-Preservation-Action": "operator"},
            )
            assert ok.status_code == 200
            assert len(ok.json()["files"]) == 4000

            listing = await browser.post(
                server.url + "api/desktop-pirate-face-search",
                json={"query": "publisher", "listing": "organization"},
                headers={"X-Preservation-Action": "operator"},
            )
            assert listing.status_code == 200
            assert len(listing.content) > 65536
            assert listing.json()["organization_repositories"] == repositories

            too_big = await browser.post(
                server.url + "api/desktop-search",
                json={"query": "x"},
                headers={"X-Preservation-Action": "operator"},
            )
            assert too_big.status_code == 409
            assert too_big.json()["error"] == "host_response_too_large"

            bad_put = await browser.put(
                server.url + "api/upload/" + "a" * 32 + "?offset=0",
                content=b"abc",
                headers={
                    "X-Preservation-Action": "operator",
                    "Content-Type": "application/octet-stream",
                },
            )
            assert bad_put.status_code == 409
            assert bad_put.json()["error"] == "invalid_upload"
    finally:
        server.close()
        await client.close()


async def test_peer_controls_change_only_the_selected_network(tmp_path):
    client = DesktopClient(tmp_path / "owner")
    server = LibraryServer(None, client, asyncio.get_running_loop())
    server.start()
    try:
        async with httpx.AsyncClient(trust_env=False) as browser:
            for name, field, value in [
                ("pirate-face", "pirate_face_swarm", True),
                ("sovereign", "sovereign_swarm", True),
                ("pirate-face", "pirate_face_swarm", False),
            ]:
                response = await browser.post(
                    server.url + f"api/desktop-{name}-swarm",
                    json={"enabled": value},
                    headers={"X-Preservation-Action": "operator"},
                )
                assert response.status_code == 200
                assert response.json() == {field: value}
            state = client.owner.read()
            assert state["sovereign_swarm"] is True
            assert state["pirate_face_swarm"] is False
            assert state["pirate_face_search"] is False
    finally:
        await asyncio.to_thread(server.close)
        await client.close()


async def test_openface_sharing_is_a_separate_operator_only_control(tmp_path):
    client = DesktopClient(tmp_path / "owner")
    server = LibraryServer(None, client, asyncio.get_running_loop())
    server.start()
    try:
        async with httpx.AsyncClient(trust_env=False) as browser:
            headers = {"X-Preservation-Action": "operator"}
            base = server.url + "api/desktop-community-"
            report = await browser.post(base + "read", json={}, headers=headers)
            assert report.json()["openface_sharing"]["choices"] == []
            for action in ("models", "review", "approve", "files", "stop", "stop-all"):
                url = base + "openface-" + action
                assert (await browser.post(url, json={})).status_code == 400
                response = await browser.post(url, json={}, headers=headers)
                assert response.status_code == 409
                assert response.json()["error"] in {
                    "community_consent_required",
                    "openface_sharing_not_enabled",
                }
            assert not (client.owner.home / "sharing/community/mirror").exists()
    finally:
        await asyncio.to_thread(server.close)
        await client.close()


async def test_skulk_operations_are_local_ticket_controls_only(tmp_path):
    import json

    actions = []

    def transport(payload):
        actions.append(json.loads(payload)["action"])
        return b'{"state":"running","version":"sovereign.skulk.v1"}'

    client = DesktopClient(tmp_path / "owner", skulk_transport=transport)
    server = LibraryServer(None, client, asyncio.get_running_loop())
    server.start()
    try:
        async with httpx.AsyncClient(trust_env=False) as browser:
            headers = {"X-Preservation-Action": "operator"}
            url = server.url + "api/desktop-skulk"
            body = {"action": "place", "operation_id": "1" * 64}
            assert (await browser.post(url, json=body)).status_code == 400
            assert (
                await browser.post(
                    url,
                    json=body,
                    headers={**headers, "Origin": "https://invalid.example"},
                )
            ).status_code == 403
            assert (await browser.post(url, json=body, headers=headers)).json() == {
                "state": "expired"
            }
            assert actions == []
            status = await browser.post(
                server.url + "api/desktop-runtimes-detect", json={}, headers=headers
            )
            assert status.json()["skulk"] == {"state": "running"}
            assert actions == ["hello"]
            for control, data in (
                ("skulk-permission", {"enabled": True}),
                ("skulk-start", {"copy_id": "a" * 64, "manifest_id": "b" * 64}),
            ):
                endpoint = server.url + "api/desktop-" + control
                assert (await browser.post(endpoint, json=data)).status_code == 400
                assert (
                    await browser.post(
                        endpoint,
                        json=data,
                        headers={**headers, "Origin": "https://invalid.example"},
                    )
                ).status_code == 403
            assert client.owner.read()["skulk_start"] is False
            assert actions == ["hello"]
    finally:
        await asyncio.to_thread(server.close)
        await client.close()


async def test_browse_permission_requires_operator_and_can_be_narrowed(tmp_path):
    client = DesktopClient(tmp_path / "owner")
    server = LibraryServer(None, client, asyncio.get_running_loop())
    server.start()
    try:
        async with httpx.AsyncClient(trust_env=False) as browser:
            url = server.url + "api/desktop-browse-sources"
            state = server.url + "api/library?offset=0"
            grant = {"choice": "all"}
            headers = {"X-Preservation-Action": "operator"}
            assert (await browser.get(state)).json()["source_choice_pending"]
            assert (await browser.post(url, json=grant)).status_code == 400
            assert (
                await browser.post(
                    url,
                    json=grant,
                    headers={**headers, "Origin": "https://attacker.invalid"},
                )
            ).status_code == 403
            assert (await browser.post(url, json=grant, headers=headers)).is_success
            page = (await browser.get(state)).json()
            assert (
                page["pirate_face_tracker"]
                and page["openface_tracker"]
                and page["sovereign_swarm"]
            )
            assert not page["source_choice_pending"]
            assert (
                await browser.post(
                    server.url + "api/desktop-pirate-face-tracker",
                    json={"enabled": False},
                    headers=headers,
                )
            ).is_success
            page = (await browser.get(state)).json()
            assert (
                not page["pirate_face_tracker"]
                and page["pirate_face_swarm"]
                and page["openface_tracker"]
            )
    finally:
        await asyncio.to_thread(server.close)
        await client.close()
