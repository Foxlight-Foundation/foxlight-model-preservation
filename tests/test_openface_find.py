"""Read-only exact OpenFace discovery, bounded HTTP and retained offline review."""

import copy
import json
import socket
import threading
from contextlib import contextmanager
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from test_openface import REPO, REV, _encode, _example, _scoped_example

from foxlight_model_preservation import openface_find
from foxlight_model_preservation.models import PreservationError
from foxlight_model_preservation.openface import OpenFaceSelection
from foxlight_model_preservation.openface_cache import OpenFaceCache
from foxlight_model_preservation.operations import (
    BudgetExceeded,
    DeadlineExceeded,
    OperationCancelled,
    OperationControl,
)

LOCAL = replace(openface_find.POLICY, allow_http=True, allow_private=True)


@pytest.fixture
def service():
    entry, torrent = _encode(*_example())
    parsed = json.loads(entry)
    parsed["manifest"].update(
        security={"status": "unknown", "has_pickle_files": False},
        created_at="2026-12-12T00:00:00Z",
    )
    parsed["seeder_count"] = 0
    manifest = parsed["manifest"]
    selection = OpenFaceSelection(
        repository=REPO,
        revision=REV,
        infohash_v1=manifest["infohash_v1"],
        infohash_v2=manifest["infohash_v2"],
    )
    state = {
        "entry": parsed,
        "torrent": torrent,
        "selection": selection,
        "requests": [],
        "status": 200,
    }
    state["page"] = {
        "items": [parsed],
        "count": 1,
        "total": 1,
        "offset": 0,
        "limit": 24,
    }

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            state["requests"].append(self.path)
            current_hash = state["entry"]["manifest"]["infohash_v2"]
            if self.path.startswith("/api/v1/repos?"):
                data = json.dumps(state["page"]).encode()
            elif self.path.startswith("/api/v1/repos/model/"):
                data = json.dumps(state["entry"]).encode()
            elif self.path == f"/api/v1/torrents/{current_hash}.torrent":
                data = state["torrent"]
            else:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(state["status"])
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    runner = threading.Thread(target=server.serve_forever, daemon=True)
    runner.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", state
    finally:
        server.shutdown()
        server.server_close()
        runner.join(timeout=2)


def test_search_and_review_retain_exact_originals_without_peer_sessions(
    service, tmp_path, monkeypatch
):
    engine = pytest.importorskip("libtorrent")
    monkeypatch.setattr(
        engine, "session", lambda *_a, **_k: pytest.fail("peer session")
    )
    source, state = service
    cache = OpenFaceCache(tmp_path / "cache")
    result = openface_find.search("  demo ", source=source, policy=LOCAL, cache=cache)
    assert len(result["results"]) == 1 and result["next_offset"] is None
    row = result["results"][0]
    assert row["reported_full_copies"] is None
    assert row["reported_replication"] == 0
    assert row["reported_partial_copies"] is None
    assert row["verification"] == "discovery_claim_only"
    assert (
        openface_find.cached_selection(cache, row["selection_id"], source=source)
        == state["selection"]
    )
    candidate = openface_find.lookup(
        state["selection"], source=source, policy=LOCAL, cache=cache
    )
    assert candidate.entry == json.dumps(state["entry"]).encode()
    assert candidate.metainfo == state["torrent"]
    review = candidate.view()
    assert review["file_count"] == len(review["files"]) == 2
    assert review["witness_verification"]["status"] == "unsigned"
    assert review["witness_signatures_checked"] is True
    assert review["authority"] == "none"
    assert review["file_bytes_checked"] is False
    assert review["peer_network_started"] is review["sharing_started"] is False
    assert state["requests"] == [
        "/api/v1/repos?type=model&slim=1&limit=24&offset=0&q=demo",
        f"/api/v1/repos/model/{REPO}?subset=",
        f"/api/v1/torrents/{state['selection'].infohash_v2}.torrent",
    ]


def test_full_and_partial_counts_do_not_inherit_aggregate_replication(service):
    source, state = service
    state["entry"].update(
        seeder_count=5, slice_health={"full_seeders": 0, "partial_seeders": 2}
    )
    row = openface_find.search("demo", source=source, policy=LOCAL)["results"][0]
    assert row["reported_full_copies"] == 0
    assert row["reported_partial_copies"] == 2
    assert row["reported_replication"] == 5


def test_offline_query_can_change_and_review_rechecks_retained_documents(
    service, tmp_path, monkeypatch
):
    source, state = service
    cache = OpenFaceCache(tmp_path / "cache")
    openface_find.search("demo", source=source, policy=LOCAL, cache=cache)
    original = openface_find.lookup(
        state["selection"], source=source, policy=LOCAL, cache=cache
    )
    monkeypatch.setattr(
        openface_find, "response", lambda *_a, **_k: pytest.fail("network refresh")
    )
    results = openface_find.search("example", source=source, offline=True, cache=cache)
    assert results["cached"] is True and results["total"] == 1
    retained = openface_find.lookup(
        state["selection"], source=source, offline=True, cache=cache
    )
    assert retained.cached and retained.observed_at == original.observed_at
    assert retained.inspection == original.inspection
    assert (
        openface_find.search("missing", source=source, offline=True, cache=cache)[
            "total"
        ]
        == 0
    )
    assert (
        openface_find.search(
            "example", source="https://other.invalid", offline=True, cache=cache
        )["total"]
        == 0
    )
    cache.clear()
    with pytest.raises(PreservationError, match="openface_not_cached"):
        openface_find.lookup(
            state["selection"], source=source, offline=True, cache=cache
        )


@pytest.mark.parametrize(
    "change",
    [
        {"revision": "b" * 40},
        {"subset": "another"},
        {"infohash_v1": "c" * 40},
        {"infohash_v2": "d" * 64},
    ],
)
def test_current_endpoint_cannot_substitute_another_selection(service, change):
    source, state = service
    state["entry"]["manifest"].update(change)
    with pytest.raises(PreservationError, match="openface_selection_differs"):
        openface_find.lookup(state["selection"], source=source, policy=LOCAL)
    assert len(state["requests"]) == 1


@pytest.mark.parametrize(
    "field,value",
    [("count", True), ("count", 2), ("total", -1), ("limit", 25), ("offset", True)],
)
def test_search_requires_consistent_bounded_page_metadata(service, field, value):
    source, state = service
    state["page"][field] = value
    with pytest.raises(PreservationError, match="openface_response_invalid"):
        openface_find.search("demo", source=source, policy=LOCAL)


def test_mixed_catalog_keeps_pins_and_pages_by_source_offset(service, tmp_path):
    source, state = service
    cache = OpenFaceCache(tmp_path / "cache")
    items = [copy.deepcopy(state["entry"]) for _ in range(24)]
    items[0]["manifest"]["revision"] = "main"
    for index, item in enumerate(items[1:], 1):
        item["manifest"]["revision"] = f"{index:040x}"
    state["page"].update(items=items, count=24, total=28)
    page = openface_find.search("muse", source=source, policy=LOCAL, cache=cache)
    assert page["next_offset"] == 24 and page["skipped"] == 1
    assert len(page["results"]) == 23
    row = page["results"][-1]
    assert (
        openface_find.cached_selection(
            cache, row["selection_id"], source=source
        ).revision
        == f"{23:040x}"
    )
    offline = openface_find.search("", source=source, offline=True, cache=cache)
    assert {r["selection_id"] for r in offline["results"]} == {
        r["selection_id"] for r in page["results"]
    }
    state["page"].update(items=items[1:5], count=4, offset=24)
    last = openface_find.search("muse", source=source, policy=LOCAL, offset=24)
    assert len(last["results"]) == 4 and last["next_offset"] is None
    assert "offset=24" in state["requests"][-1]


def test_unusable_page_advances_and_review_stays_strict(service, tmp_path):
    source, state = service
    bad = copy.deepcopy(state["entry"])
    bad["manifest"]["total_size_bytes"] = -1
    state["entry"]["manifest"]["revision"] = "main"
    state["page"].update(items=[None, state["entry"], bad], count=3, total=4)
    cache = OpenFaceCache(tmp_path / "cache")
    page = openface_find.search("demo", source=source, policy=LOCAL, cache=cache)
    assert page["results"] == []
    offline = openface_find.search("", source=source, cache=cache, offline=True)
    assert offline["results"] == []
    with pytest.raises(PreservationError, match="openface_not_cached"):
        openface_find.cached_selection(cache, state["selection"].key, source=source)
    assert page["skipped"] == 3 and page["next_offset"] == 3
    with pytest.raises(PreservationError, match="openface_response_invalid"):
        openface_find.lookup(state["selection"], source=source, policy=LOCAL)


def test_versions_are_distinct_and_duplicate_exact_rows_collapse(service, tmp_path):
    source, state = service
    another = copy.deepcopy(state["entry"])
    another["manifest"]["revision"] = "b" * 40
    state["page"].update(items=[state["entry"], another], count=2, total=3)
    page = openface_find.search("demo", source=source, policy=LOCAL)
    assert page["next_offset"] == 2
    assert len({r["selection_id"] for r in page["results"]}) == 2
    cache = OpenFaceCache(tmp_path / "cache")
    state["page"]["items"] = [state["entry"], state["entry"]]
    repeated = openface_find.search("demo", source=source, policy=LOCAL, cache=cache)
    assert repeated["next_offset"] == 2 and repeated["skipped"] == 1
    assert len(repeated["results"]) == 1
    offline = openface_find.search("", source=source, cache=cache, offline=True)
    assert offline["results"] == repeated["results"]


@pytest.mark.parametrize(
    "status,code",
    [
        (404, "not_listed"),
        (429, "rate_limited"),
        (503, "unavailable"),
        (302, "unavailable"),
    ],
)
def test_http_errors_have_safe_codes_and_redirects_are_not_followed(
    service, status, code
):
    source, state = service
    state["status"] = status
    with pytest.raises(PreservationError, match="openface_" + code):
        openface_find.search("demo", source=source, policy=LOCAL)
    assert len(state["requests"]) == 1


def test_private_http_requires_both_explicit_grants(service):
    source, state = service
    for policy in [
        openface_find.POLICY,
        replace(LOCAL, allow_private=False),
        replace(LOCAL, allow_http=False),
    ]:
        with pytest.raises(PreservationError):
            openface_find.search("demo", source=source, policy=policy)
    assert state["requests"] == []


def test_cancel_before_request_and_between_lookup_documents(service):
    source, state = service
    control = OperationControl()
    control.cancel()
    with pytest.raises(OperationCancelled):
        openface_find.search("demo", source=source, policy=LOCAL, control=control)
    assert state["requests"] == []
    control = OperationControl(
        lambda progress: control.cancel() if progress.bytes_received else None,
        interval_seconds=0,
    )
    with pytest.raises(OperationCancelled):
        openface_find.lookup(
            state["selection"], source=source, policy=LOCAL, control=control
        )
    assert len(state["requests"]) == 1
    assert control.progress.stage == "cancelled"


def test_shared_metadata_budget_stops_before_second_document_finishes(
    service, tmp_path
):
    source, state = service
    entry_size = len(json.dumps(state["entry"]).encode())
    control = OperationControl()
    with pytest.raises(BudgetExceeded):
        openface_find.lookup(
            state["selection"],
            source=source,
            policy=replace(LOCAL, max_bytes=entry_size + 1),
            cache=OpenFaceCache(tmp_path / "cache"),
            control=control,
        )
    assert control.progress.bytes_received <= entry_size + 2
    assert list((tmp_path / "cache").glob("*")) == []


def test_dripping_response_cannot_extend_deadline(monkeypatch):
    clock = [0.0]
    closed = []
    monkeypatch.setattr(
        "foxlight_model_preservation.operations.time.monotonic", lambda: clock[0]
    )

    class Drip:
        status = 200

        def getheader(self, _name):
            return None

        def read1(self, _size):
            clock[0] += 0.4
            return b" "

    @contextmanager
    def received(*_args, **_kwargs):
        try:
            yield Drip()
        finally:
            closed.append(True)

    monkeypatch.setattr(openface_find, "response", received)
    control = OperationControl()
    with pytest.raises(DeadlineExceeded):
        openface_find.search(
            "demo", policy=replace(LOCAL, deadline_seconds=1), control=control
        )
    assert closed == [True] and clock[0] < 2


def test_oversized_response_is_refused_before_body_read(monkeypatch):
    class Huge:
        status = 200

        def getheader(self, _name):
            return str(openface_find.MAX_SEARCH_BYTES + 1)

        def read1(self, _size):
            pytest.fail("oversized response body")

    @contextmanager
    def received(*_args, **_kwargs):
        yield Huge()

    monkeypatch.setattr(openface_find, "response", received)
    with pytest.raises(PreservationError, match="openface_metadata_too_large"):
        openface_find.search("demo")


@pytest.mark.parametrize("cancel", [False, True])
def test_connection_attempts_share_deadline_and_cancellation(monkeypatch, cancel):
    from foxlight_model_preservation import transfer

    clock = [0.0]
    attempts, timeouts, closed = [], [], []
    control = OperationControl()
    monkeypatch.setattr(
        "foxlight_model_preservation.operations.time.monotonic", lambda: clock[0]
    )
    monkeypatch.setattr(
        transfer.socket,
        "getaddrinfo",
        lambda *_a, **_k: [
            (socket.AF_INET, socket.SOCK_STREAM, 0, "", (address, 443))
            for address in ["8.8.8.8", "1.1.1.1", "9.9.9.9"]
        ],
    )

    class Unreachable:
        def settimeout(self, value):
            timeouts.append(value)

        def connect(self, address):
            attempts.append(address)
            clock[0] += 0.6
            if cancel:
                control.cancel()
            raise OSError("synthetic unreachable address")

        def close(self):
            closed.append(True)

    monkeypatch.setattr(transfer.socket, "socket", lambda *_a, **_kw: Unreachable())
    with pytest.raises(OperationCancelled if cancel else DeadlineExceeded):
        openface_find.search(
            "demo", policy=replace(LOCAL, deadline_seconds=1), control=control
        )
    assert len(attempts) == (1 if cancel else 2)
    assert len(closed) == len(attempts)
    assert timeouts == ([1] if cancel else [1, pytest.approx(0.4)])


def test_cancellation_during_connect_closes_before_sending_http(monkeypatch):
    from foxlight_model_preservation import transfer

    control, closed = OperationControl(), []
    monkeypatch.setattr(
        transfer.socket,
        "getaddrinfo",
        lambda *_a, **_k: [
            (socket.AF_INET, socket.SOCK_STREAM, 0, "", ("8.8.8.8", 80))
        ],
    )

    class Connected:
        def settimeout(self, _value):
            pass

        def connect(self, _address):
            control.cancel()

        def sendall(self, _bytes):
            pytest.fail("HTTP sent after cancellation")

        def close(self):
            closed.append(True)

    monkeypatch.setattr(transfer.socket, "socket", lambda *_a, **_kw: Connected())
    with pytest.raises(OperationCancelled):
        openface_find.search(
            "demo", source="http://example.test", policy=LOCAL, control=control
        )
    assert closed == [True]


def test_model_link_pins_exact_part_and_reuses_checked_documents(service, tmp_path):
    source, state = service
    cache = OpenFaceCache(tmp_path / "cache")
    subset = "weights-p001-of-004"
    entry, torrent = _scoped_example(subset, 1, 4, ("weights/",))
    state["entry"], state["torrent"] = json.loads(entry), torrent
    manifest = state["entry"]["manifest"]
    manifest["security"] = {"status": "unknown", "has_pickle_files": False}
    manifest["created_at"] = "2026-12-12T00:00:00Z"
    link = openface_find.OpenFaceLink(REPO, subset)
    result = openface_find.lookup(link, source=source, policy=LOCAL, cache=cache)
    assert state["requests"] == [
        f"/api/v1/repos/model/{REPO}?subset={subset}",
        f"/api/v1/torrents/{manifest['infohash_v2']}.torrent",
    ]
    row = result.view()
    assert (
        row["repository"],
        row["revision"],
        row["subset"],
        row["part_index"],
        row["part_total"],
    ) == (REPO, REV, subset, 1, 4)
    assert (
        openface_find.cached_selection(cache, row["selection_id"], source=source)
        == result.selection
    )
    assert (
        openface_find.lookup(link, source=source, cache=cache, offline=True).selection
        == result.selection
    )
    with pytest.raises(PreservationError, match="openface_not_cached"):
        openface_find.lookup(
            link, source="https://elsewhere.invalid", cache=cache, offline=True
        )
    assert len(state["requests"]) == 2
    manifest["revision"] = "b" * 40
    with pytest.raises(PreservationError, match="openface_selection_differs"):
        openface_find.lookup(result.selection, source=source, cache=cache, policy=LOCAL)
    assert len(state["requests"]) == 3


def test_link_rejects_wrong_model_part_or_revision_before_torrent(service):
    source, state = service
    for link in (
        openface_find.OpenFaceLink("other/model"),
        openface_find.OpenFaceLink(REPO, "weights"),
        openface_find.OpenFaceLink(REPO, revision="c" * 40),
    ):
        with pytest.raises(PreservationError, match="openface_selection_differs"):
            openface_find.lookup(link, source=source, policy=LOCAL)
    assert len(state["requests"]) == 3
    assert all(path.startswith("/api/v1/repos/model/") for path in state["requests"])


def test_offline_link_never_guesses_between_cached_revisions(service, tmp_path):
    source, state = service
    cache = OpenFaceCache(tmp_path / "cache")
    link = openface_find.OpenFaceLink(REPO)
    first = openface_find.lookup(link, source=source, policy=LOCAL, cache=cache)
    model, info = _example()
    model["security"] = {"status": "unknown", "has_pickle_files": False}
    model.update(revision="c" * 40, created_at="2026-12-12T00:00:00Z")
    info["name"] = "example--demo@" + "c" * 12
    entry, state["torrent"] = _encode(model, info)
    state["entry"] = json.loads(entry)
    openface_find.lookup(link, source=source, policy=LOCAL, cache=cache)
    with pytest.raises(PreservationError, match="openface_link_ambiguous"):
        openface_find.lookup(link, source=source, offline=True, cache=cache)
    pinned = openface_find.OpenFaceLink(REPO, revision=REV)
    assert (
        openface_find.lookup(pinned, source=source, cache=cache, offline=True).selection
        == first.selection
    )
    assert len(state["requests"]) == 4
