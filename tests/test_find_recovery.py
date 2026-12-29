"""A fresh Find review recovers work without replaying a grant or a download."""

import http.client
import http.server
import socket
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest
from test_find_keep import review, snapshot
from test_local_owner import accepted_catalog, finish, submit
from test_origin_resume import Hub

from foxlight_model_preservation import hub, transfer
from foxlight_model_preservation.archives import verify_archive
from foxlight_model_preservation.cards import ArtifactFile
from foxlight_model_preservation.local_host import adaptive, library, selection
from foxlight_model_preservation.local_host import owner as host
from foxlight_model_preservation.models import PreservationError
from foxlight_model_preservation.operations import OperationCancelled, OperationControl
from foxlight_model_preservation.signing import digest
from foxlight_model_preservation.storage import manifest_path, object_path


def test_project_finish_from_kept_bytes_and_current_rate():
    # Half again as fast still won't make up an eighty percent head start.
    assert not adaptive.keep_both(1000, 800, 150, 100, 150)
    assert adaptive.keep_both(1000, 300, 150, 100, 150)
    assert adaptive.keep_both(1000, 990, 2, 0, 1)
    assert not adaptive.keep_both(1000, 110, 100, 50, 50)


@pytest.mark.parametrize("headers", [True, False])
def test_stop_interrupts_a_blocked_http_read_and_keeps_a_prefix(
    tmp_path, monkeypatch, headers
):
    started, release = threading.Event(), threading.Event()
    body = b"partial data"

    class Stalled(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if headers:
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body[:3])
            else:
                started.set()
            release.wait(10)

    def progress(value):
        if value.bytes_received:
            started.set()

    control = OperationControl(progress, interval_seconds=0)
    partial = tmp_path / "pending"
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Stalled) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        monkeypatch.setattr(
            selection,
            "PinnedConnection",
            lambda *a, **kw: http.client.HTTPConnection(
                "127.0.0.1", server.server_port, timeout=10
            ),
        )
        with ThreadPoolExecutor(1) as pool:
            job = pool.submit(
                selection.download_file,
                "test/model",
                "a" * 40,
                ArtifactFile(
                    path="weights",
                    size_bytes=len(body),
                    object_id="sha256:" + digest(body),
                ),
                tmp_path / "out",
                control.fork(),
                deadline=time.monotonic() + 20,
                partial=partial,
            )
            try:
                assert started.wait(4)
                control.cancel()
                with pytest.raises(OperationCancelled):
                    job.result(timeout=2)
                assert not (tmp_path / "out").exists()
                if headers:
                    assert partial.read_bytes() == body[:3]
            finally:
                release.set()
                server.shutdown()
                thread.join(5)


def test_controlled_read_preserves_split_headers_body_and_original_timeout():
    client, server = socket.socketpair()
    with client, server, closing(http.client.HTTPConnection("local")) as connection:
        client.settimeout(5)
        connection.sock = client
        connection.request("GET", "/")

        def send():
            server.sendall(b"HTTP/1.1 200 OK\r\nContent-")
            time.sleep(0.35)
            server.sendall(b"Length: 4\r\n\r\na")
            time.sleep(0.35)
            server.sendall(b"bcd")

        with ThreadPoolExecutor(1) as pool:
            task = pool.submit(send)
            with transfer.read_response(connection, OperationControl()) as reply:
                assert reply.read() == b"abcd"
            task.result()
        assert client.gettimeout() == 5


def test_controlled_read_times_out_when_the_server_stays_silent():
    client, server = socket.socketpair()
    with client, server, closing(http.client.HTTPConnection("local")) as connection:
        client.settimeout(0.45)
        connection.sock = client
        connection.request("GET", "/")
        with (
            pytest.raises(TimeoutError),
            transfer.read_response(connection, OperationControl()),
        ):
            pytest.fail("no headers sent")


def _plan(owner, repo):
    return owner.control(
        "plan",
        {
            "kind": "receive",
            "catalog_id": digest(repo.target),
            "card_id": repo.card.card_id,
        },
    )


def test_completed_copy_stays_active_until_activity_can_be_removed(
    tmp_path, monkeypatch
):
    catalog, repo, data = accepted_catalog(tmp_path, companion=False)
    entered = threading.Event()
    release = threading.Event()

    def download(repo, rev, file, target, worker, **kwargs):
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    monkeypatch.setattr(host, "download_file", download)
    with closing(host.LocalOwner(tmp_path / "home", catalog=catalog)) as owner:
        discard = owner._discard_work

        def pause(job_ids):
            entered.set()
            assert release.wait(10)
            discard(job_ids)

        monkeypatch.setattr(owner, "_discard_work", pause)
        plan = _plan(owner, repo)
        receipt = submit(owner, plan)
        job_id = receipt["job_id"]
        try:
            assert entered.wait(10)
            assert owner.read()["jobs"][0]["state"] == "running"
            assert owner.control("job-read", {"job_id": job_id})["state"] == "running"
            assert submit(owner, plan, receipt["operation_id"])["state"] == "running"
            owner.control("activity-remove", {"job_ids": [job_id]})
            assert owner.read()["jobs"]
        finally:
            release.set()
        assert finish(owner, receipt)["state"] == "succeeded"
        owner.control("activity-remove", {"job_ids": [job_id]})
        assert not owner.read()["jobs"]
        assert len(owner.read()["copies"]) == 1


@pytest.mark.parametrize("corrupt", [False, True])
def test_restart_checks_and_reclaims_completed_files_only_on_new_review(
    tmp_path, monkeypatch, corrupt
):
    catalog, repo, data = accepted_catalog(
        tmp_path, companion=False, primary_paths=("first", "nested/second")
    )
    home = tmp_path / "home"
    calls = []

    def download(repo, rev, file, target, worker, **kwargs):
        calls.append(file.path)
        if len(calls) == 2:
            worker.cancel()
            worker.checkpoint()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    monkeypatch.setattr(host, "download_file", download)
    with closing(host.LocalOwner(home, catalog=catalog)) as owner:
        job = finish(owner, submit(owner, _plan(owner, repo)))
        assert job["state"] == "cancelled" and job["can_resume"]
        scratch = owner._work(job["job_id"]) / "base/first"
        assert scratch.read_bytes() == data
        if corrupt:
            scratch.write_bytes(b"x" * len(data))
        # Simulate a process exit mid-download, before the terminal receipt.
        owner._update(owner._job(job["job_id"]), state="running", error_code=None)
    with closing(host.LocalOwner(home, catalog=catalog)) as restarted:
        assert restarted.read()["jobs"][0]["state"] == "interrupted"
        if not corrupt:
            # The other file and headroom fit, but a second full copy does not.
            free = host.working_space(2 * len(data)) - len(data)
            monkeypatch.setattr(restarted.library, "free_bytes", lambda: free)
        plan = restarted.control("plan", {"resume_job_id": job["job_id"]})
        if not corrupt:
            assert plan["required_free_bytes"] == free
        assert calls == ["first", "nested/second"]
        assert not restarted.read()["copies"]
        saved = finish(restarted, submit(restarted, plan))
        assert saved["state"] == "succeeded", saved
        assert calls[2:] == (
            ["first", "nested/second"] if corrupt else ["nested/second"]
        )
        assert saved["sources"].get("local_files", 0) == int(not corrupt)
        selection = restarted.control("copy-search", {})["results"][0]
        assert selection["saved_selection"] == {
            "catalog_id": digest(repo.target),
            "card_id": repo.card.card_id,
        }
        assert scratch.exists() == corrupt
        assert [j["job_id"] for j in restarted.read()["jobs"]] == [saved["job_id"]]
        with pytest.raises(PreservationError, match="plan_changed"):
            submit(restarted, plan)
        with pytest.raises(PreservationError, match="job_unavailable"):
            restarted.control("plan", {"resume_job_id": saved["job_id"]})
        restarted.control("activity-remove", {"job_ids": [saved["job_id"]]})
        assert not restarted.read()["jobs"]
        assert len(restarted.read()["copies"]) == 1

    with closing(host.LocalOwner(home, catalog=catalog)) as reopened:
        row = reopened.control("copy-search", {})["results"][0]
        assert row["saved_selection"] == selection["saved_selection"]
        assert not reopened.read()["jobs"]

    binding = home / "history/copy-plans" / (saved["job_id"] + ".json")
    binding.write_bytes(b"{}")
    with closing(host.LocalOwner(home, catalog=catalog)) as reopened:
        row = reopened.control("copy-search", {})["results"][0]
        assert "saved_selection" not in row


@pytest.mark.parametrize(
    "remove_marker", [True] if sys.platform == "win32" else [True, False]
)
def test_drive_disconnect_does_not_retry_elsewhere_then_reconnect_resumes(
    tmp_path, monkeypatch, remove_marker
):
    catalog, repo, data = accepted_catalog(tmp_path, companion=False)
    drive, detached = tmp_path / "drive", tmp_path / "disconnected"
    drive.mkdir()
    with closing(host.LocalOwner(tmp_path / "home", catalog=catalog)) as owner:
        location = owner.control("library-review", {"path": str(drive / "library")})
        owner.control(
            "library-setup", {"review_id": location["review_id"], "confirmed": True}
        )
        # Windows holds the partial-file lock open under the drive. A
        # directory containing that lock cannot be renamed. Withdraw the
        # Library marker there to exercise the same drive identity check.
        missing = drive / "library" / library.MARKER if remove_marker else drive
        attempts = []

        def drop(*args, partial, **kwargs):
            attempts.append(partial)
            partial.write_bytes(data[:8])
            missing.rename(detached)
            raise ConnectionResetError()

        monkeypatch.setattr(host, "download_file", drop)
        monkeypatch.setattr(
            owner,
            "_save_from_mirrors",
            lambda *a: pytest.fail("fallback while unplugged"),
        )
        stopped = finish(owner, submit(owner, _plan(owner, repo)))
        assert stopped["error_code"] == "library_storage_unavailable", stopped
        assert not missing.exists() and len(attempts) == 1
        assert not (owner.home / "copies").exists()
        request = {"resume_job_id": stopped["job_id"]}
        with pytest.raises(PreservationError, match="library_storage_unavailable"):
            owner.control("plan", request)
        detached.rename(missing)
        origin = Hub(data)
        monkeypatch.setattr(selection, "PinnedConnection", origin.connection)
        monkeypatch.setattr(host, "download_file", selection.download_file)
        available = host.working_space(len(data)) - 8
        monkeypatch.setattr(owner.library, "free_bytes", lambda: available)
        plan = owner.control("plan", request)
        assert plan["required_free_bytes"] == available
        resumed = finish(owner, submit(owner, plan))
        assert resumed["state"] == "succeeded", resumed
        assert [h.get("Range") for h in origin.requests] == ["bytes=8-"]


@pytest.mark.parametrize("tight", [False, True])
def test_stopped_mirror_prefix_is_resumed_and_verified(tmp_path, monkeypatch, tight):
    catalog, repo, data = accepted_catalog(tmp_path, companion=False)
    source = tmp_path / "mirror"
    obj = source / object_path(digest(data))
    obj.parent.mkdir(parents=True)
    obj.write_bytes(data)
    monkeypatch.setattr(host, "load_seeds", lambda: (str(source),))
    monkeypatch.setattr(
        host,
        "download_file",
        lambda *a, **kw: (_ for _ in ()).throw(host.OriginHTTPError(404)),
    )
    original = transfer._bounded_copy
    counts = []

    def interrupted(origin, output, count, deadline, budget, control):
        counts.append(count)
        if len(counts) == 1:
            output.write(origin.read(5))
            raise OperationCancelled("cancel")
        return original(origin, output, count, deadline, budget, control)

    monkeypatch.setattr(transfer, "_bounded_copy", interrupted)
    with closing(host.LocalOwner(tmp_path / "owner", catalog=catalog)) as owner:
        owner._seeds_learned_at = time.monotonic()
        stopped = finish(owner, submit(owner, _plan(owner, repo)))
        assert stopped["state"] == "cancelled"
        request = {"resume_job_id": stopped["job_id"]}
        if tight:
            free = host.working_space(len(data)) - 5
            monkeypatch.setattr(owner.library, "free_bytes", lambda: free)
            # The shorter Hub prefix overlaps with the five bytes from the mirror.
            (owner._data() / "partials" / (digest(data) + ".partial")).write_bytes(
                data[:2]
            )
            monkeypatch.setattr(
                host,
                "download_file",
                lambda *a, **kw: pytest.fail("no room for a second transfer"),
            )
        plan = owner.control("plan", request)
        if tight:
            assert plan["required_free_bytes"] == free
            # A disappeared mirror buffer cannot grant its old space credit.
            pending = (
                owner._work(stopped["job_id"])
                / ".staging/mirror/.partial"
                / digest(data)
            )
            pending.write_bytes(data[:3])
            short = finish(owner, submit(owner, plan))
            assert short["error_code"] == "insufficient_space"
            pending.write_bytes(data[:5])
            plan = owner.control("plan", {"resume_job_id": short["job_id"]})
        saved = finish(owner, submit(owner, plan))
        assert saved["state"] == "succeeded", saved
        assert counts == [len(data), len(data) - 5]


def test_openface_retry_refreshes_access_and_recovers_original_signed_capture_offline(
    tmp_path, monkeypatch
):
    with closing(host.LocalOwner(tmp_path / "sender")) as owner:
        request = review(owner)
        monkeypatch.setattr(hub, "snapshot", lambda *a, **kw: snapshot())
        plan = owner.control("plan", request)

        def stop(*args, **kwargs):
            raise OperationCancelled("cancel")

        monkeypatch.setattr(host, "download_file", stop)
        failed = finish(owner, submit(owner, plan))
        retry = {"resume_job_id": failed["job_id"]}

        def unavailable(*args, **kwargs):
            raise PreservationError("hub_not_found")

        monkeypatch.setattr(hub, "snapshot", unavailable)
        unconfirmed = owner.control("plan", retry)
        with pytest.raises(
            PreservationError, match="held_origin_acknowledgement_required"
        ):
            submit(owner, unconfirmed)
        monkeypatch.setattr(hub, "snapshot", lambda *a, **kw: snapshot(gated=True))
        with pytest.raises(PreservationError, match="hub_access_required"):
            owner.control("plan", retry)
        monkeypatch.setattr(hub, "snapshot", lambda *a, **kw: snapshot())
        monkeypatch.setattr(host, "download_file", selection.download_file)
        monkeypatch.setattr(selection, "PinnedConnection", Hub(b"\0").connection)
        new = owner.control("plan", retry)
        saved = finish(owner, submit(owner, new))
        assert saved["state"] == "succeeded", saved
        capture = owner._journal.copies[0]
        path = manifest_path(capture.manifest_id)
        envelope = (owner._copy_store(capture.copy_id) / path).read_bytes()
        export = owner.control(
            "plan", {"kind": "kit_export", "copy_id": capture.copy_id}
        )
        result = finish(owner, submit(owner, export))
        with owner.open_kit(result["job_id"]) as stream:
            kit = stream.read()

    monkeypatch.setattr(
        "socket.socket", lambda *a, **kw: pytest.fail("offline recovery")
    )
    with closing(host.LocalOwner(tmp_path / "recipient")) as recipient:
        upload = recipient.control("upload-create", {"size_bytes": len(kit)})
        recipient.upload(upload["upload_id"], 0, kit)
        review_kit = recipient.control(
            "plan", {"kind": "kit_import", "upload_id": upload["upload_id"]}
        )
        restored = finish(recipient, submit(recipient, review_kit))
        assert restored["state"] == "succeeded", restored
        copy = recipient._journal.copies[0]
        store = recipient._copy_store(copy.copy_id)
        assert (store / path).read_bytes() == envelope
        manifest = verify_archive(store, capture.manifest_id, capture.trust)
        for proof in (
            request["selection_id"],
            plan["entry_sha256"],
            plan["metainfo_sha256"],
        ):
            assert proof in manifest.model_dump_json()
        plan = recipient.control("plan", {"kind": "restore", "copy_id": copy.copy_id})
        restored = finish(recipient, submit(recipient, plan))
        assert restored["state"] == "succeeded", restored
        assert (
            recipient.restored_directory(restored["job_id"]) / "members/base/model.bin"
        ).read_bytes() == b"\0"


def test_resume_stays_one_row_across_archive_restart_and_removal(tmp_path, monkeypatch):
    catalog, repo, data = accepted_catalog(
        tmp_path, companion=False, primary_paths=("first", "second")
    )
    home = tmp_path / "home"
    calls = []

    def download(repo, rev, file, target, worker, **kwargs):
        calls.append(file.path)
        if len(calls) == 2:
            raise OperationCancelled("stopped")
        target.write_bytes(data)

    def fill(owner, batch):
        # Cross the real 256-entry rollover boundary without network jobs.
        jobs = owner._journal.jobs
        more = tuple(
            host.Job(
                kind="catalog_refresh",
                job_id=digest(f"job-{batch}-{n}".encode()),
                operation_id=f"refresh-operation-{batch}-{n}",
                plan_id="f" * 64,
                created_at=time.time(),
                name="Refresh",
                state="succeeded",
            )
            for n in range(256 - len(jobs))
        )
        owner._journal = owner._journal.model_copy(update={"jobs": (*jobs, *more)})

    def downloads(owner):
        rows = []
        offset = 0
        while offset is not None:
            page = owner.read(offset)
            rows.extend(
                row["job_id"] for row in page["jobs"] if row["kind"] == "receive"
            )
            offset = page["next_offset"]
        return rows

    monkeypatch.setattr(host, "download_file", download)
    with closing(host.LocalOwner(home, catalog=catalog)) as owner:
        review = _plan(owner, repo)
        first = finish(owner, submit(owner, review))
        request = {"resume_job_id": first["job_id"]}
        fill(owner, 1)
        resumed = owner.control("plan", request)
        last = finish(owner, submit(owner, resumed))
        assert last["state"] == "succeeded", last
        assert calls == ["first", "second", "second"]
        assert downloads(owner) == [last["job_id"]]
        for batch in (2, 3):
            fill(owner, batch)
            owner._archive_history()
        owner._save()
        assert not any(j.kind == "receive" for j in owner._journal.jobs)

    with closing(host.LocalOwner(home, catalog=catalog)) as owner:
        assert downloads(owner) == [last["job_id"]]
        with pytest.raises(PreservationError, match="plan_changed"):
            owner.control("plan", request)
        removed = owner.control("activity-remove", {"job_ids": [last["job_id"]]})
        assert removed == {"removed": 1}
        assert not downloads(owner)
        assert len(owner.read()["copies"]) == 1
        # Neither of the original operation bindings may replay the network.
        for job, plan in ((first, review), (last, resumed)):
            assert submit(owner, plan, job["operation_id"])["job_id"] == job["job_id"]
        assert calls == ["first", "second", "second"]
