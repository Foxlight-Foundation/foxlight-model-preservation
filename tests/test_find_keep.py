"""One exact selection across origin, mirrors and permitted peer sources."""

import threading
import time

import pytest
from test_local_openface_sharing import REV, cache
from test_local_owner import finish, submit

from foxlight_model_preservation import hub
from foxlight_model_preservation.cards import ArtifactFile, identity_json
from foxlight_model_preservation.local_host import adaptive, openface_receive
from foxlight_model_preservation.local_host import owner as host
from foxlight_model_preservation.models import PreservationError
from foxlight_model_preservation.openface_find import DEFAULT_SOURCE
from foxlight_model_preservation.operations import (
    OperationCancelled,
    OperationControl,
    StorageFailed,
)
from foxlight_model_preservation.signing import digest
from foxlight_model_preservation.transfer import SourcesExhausted

MB = 1024**2
REPO = "test/weights"
SHA = digest(b"\0")


@pytest.fixture
def owner(tmp_path):
    local = host.LocalOwner(tmp_path / "home")
    try:
        yield local
    finally:
        local.close()


def test_slow_window_is_relative_and_ignores_near_completion():
    assert not adaptive.slow(800 * MB, 800 * MB, 0, 5, 0)
    assert adaptive.slow(800 * MB, 800 * MB, MB, 6, 0)
    assert not adaptive.slow(800 * MB, MB, MB, 6, 0)
    assert not adaptive.slow(4096 * MB, 3800 * MB, 240 * MB, 6, 0)
    assert adaptive.slow(4096 * MB, 3800 * MB, 240 * MB, 6, 150 * MB)


def test_steady_origin_compares_full_restart_with_remaining_time():
    # 9 MiB/s with ~37 seconds left vs a possible six-second full fetch.
    assert adaptive.slow(384 * MB, 330 * MB, 54 * MB, 6, 0)
    # Same rate, near completion or a substantial head start from a resume.
    assert not adaptive.slow(384 * MB, 270 * MB, 54 * MB, 6, 0)
    assert not adaptive.slow(2048 * MB, 330 * MB, 54 * MB, 6, 0)


@pytest.mark.parametrize(
    "outcome", ["origin", "mirror", "missing", "cancel", "disk", "no_space"]
)
def test_slow_origin_has_one_isolated_challenger(owner, tmp_path, monkeypatch, outcome):
    monkeypatch.setattr(adaptive, "SAMPLE_SECONDS", 0.001)
    monkeypatch.setattr(
        owner.library, "free_bytes", lambda: 0 if outcome == "no_space" else 512 * MB
    )
    file = ArtifactFile(path="weights", size_bytes=128 * MB, object_id="sha256:" + SHA)
    destination = tmp_path / "saved"
    control = OperationControl()
    started = threading.Event()
    origin_stopped = threading.Event()
    alternate_stopped = threading.Event()
    calls = []

    def download(repo, revision, file, target, worker, *, partial, **kwargs):
        # Even the first progress update can observe cancellation if the
        # challenger finishes while the partial file is being written.
        try:
            partial.write_bytes(b"first")
            worker.advance(received=5)
            if outcome != "no_space":
                assert started.wait(5)
            else:
                time.sleep(0.2)
            if outcome in ("origin", "missing", "no_space"):
                partial.replace(target)
                return
            while True:
                time.sleep(0.01)
                worker.checkpoint()
        finally:
            origin_stopped.set()

    def alternate(file, target, staging, worker, *args):
        try:
            calls.append(target)
            assert target != destination
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"other")
            started.set()
            if outcome == "mirror":
                return "mirror"
            if outcome == "missing":
                raise SourcesExhausted("missing")
            if outcome == "disk":
                raise StorageFailed("write")
            if outcome == "cancel":
                control.cancel()
            while True:
                time.sleep(0.01)
                worker.checkpoint()
        finally:
            alternate_stopped.set()

    monkeypatch.setattr(host, "download_file", download)
    monkeypatch.setattr(owner, "_save_from_mirrors", alternate)

    def save():
        return owner._save_file(
            REPO,
            REV,
            file,
            destination,
            tmp_path / "work",
            control,
            deadline=time.monotonic() + 10,
        )

    if outcome in ("disk", "cancel"):
        with pytest.raises(StorageFailed if outcome == "disk" else OperationCancelled):
            save()
        assert not destination.exists()
        assert (
            owner._data() / "partials" / (SHA + ".partial")
        ).read_bytes() == b"first"
    else:
        assert save() == ("mirror" if outcome == "mirror" else "origin")
        assert destination.read_bytes() == (
            b"other" if outcome == "mirror" else b"first"
        )
        assert all(not item.exists() for item in calls)
        assert not (owner._data() / "partials" / (SHA + ".partial")).exists()
    assert len(calls) == (0 if outcome == "no_space" else 1)
    assert origin_stopped.is_set()
    assert alternate_stopped.is_set() == bool(calls)


def snapshot(sha=SHA, gated=False):
    return hub.HubSnapshot(
        REPO, REV, (hub.HubFile("model.bin", 1, sha, None),), None, gated, None, None
    )


def review(owner):
    key = cache(owner)
    owner.control("openface-source", {"enabled": True})
    return {
        "kind": "receive",
        "origin": "openface",
        "selection_id": key,
        "expected_source": DEFAULT_SOURCE,
    }


def test_archive_matches_hub_and_downloads_without_peer_permission(owner, monkeypatch):
    body = review(owner)
    monkeypatch.setattr(hub, "snapshot", lambda *a, **kw: snapshot())
    plan = owner.control("plan", body)
    assert plan["details"]["origin_check"] == "matches"
    assert "peer_sources" not in plan

    def download(repository, revision, file, target, *args, **kwargs):
        assert (repository, revision, file.object_id) == (REPO, REV, "sha256:" + SHA)
        target.write_bytes(b"\0")

    monkeypatch.setattr(host, "download_file", download)
    job = finish(owner, submit(owner, plan))
    assert job["state"] == "succeeded", job
    assert job["sources"]["origin_files"] == 1
    row = owner.control("copy-search", {})["results"][0]
    assert row["saved_selection"] == {"openface": body["selection_id"]}

    # A different, valid-looking review must never redirect this copy.
    (owner.home / "plans" / (plan["plan_id"] + ".json")).write_bytes(
        identity_json({**body, "selection_id": "b" * 64})
    )
    owner._summaries.clear()
    row = owner.control("copy-search", {})["results"][0]
    assert "saved_selection" not in row


def test_openface_never_overrides_a_denial_or_changed_file(owner, monkeypatch):
    body = review(owner)
    for pin in (snapshot("b" * 64), snapshot(gated=True)):
        monkeypatch.setattr(hub, "snapshot", lambda *a, value=pin, **kw: value)
        with pytest.raises(
            PreservationError, match="hub_access_required|openface_selection_differs"
        ):
            owner.control("plan", body)

    def failed(*args, **kwargs):
        raise PreservationError("hub_access_required")

    monkeypatch.setattr(hub, "snapshot", failed)
    with pytest.raises(PreservationError, match="hub_access_required"):
        owner.control("plan", body)


def test_unconfirmed_archive_needs_ack_even_if_peers_enabled(owner, monkeypatch):
    body = review(owner)
    owner.control("openface-swarm", {"enabled": True})

    def failed(*args, **kwargs):
        raise PreservationError("hub_not_found")

    monkeypatch.setattr(hub, "snapshot", failed)
    plan = owner.control("plan", body)
    assert plan["peer_sources"] == ["openface"]
    with pytest.raises(PreservationError, match="held_origin_acknowledgement_required"):
        submit(owner, plan)


def test_unpackaged_hub_selection_has_only_permitted_matching_routes(
    owner, monkeypatch, tmp_path
):
    key = review(owner)["selection_id"]
    monkeypatch.setattr(hub, "snapshot", lambda *a, **kw: snapshot())
    monkeypatch.setattr(
        owner.community.directory,
        "torrents",
        lambda manifest, **kw: [
            {"source": "sovereign", "object": SHA, "infohash": "b" * 40},
            {"source": "sovereign", "object": "c" * 64, "infohash": "d" * 40},
        ],
    )
    body = {
        "origin": "hub",
        "kind": "receive",
        "repository": REPO,
        "revision": REV,
        "files": ["model.bin"],
        "openface_ids": [key],
        "openface_source": DEFAULT_SOURCE,
    }
    assert "peer_sources" not in owner.control("plan", body)
    owner.control("openface-swarm", {"enabled": True})
    owner.control("sovereign-swarm", {"enabled": True})
    plan = owner.control("plan", body)
    assert plan["peer_sources"] == ["sovereign", "openface"]
    assert plan["file_swarms"] == {SHA: "b" * 40}
    assert "openface_ids" not in owner.control(
        "plan", {**body, "openface_source": "https://elsewhere.example"}
    )
    assert not openface_receive.offers(
        owner.openface, REPO, "f" * 40, [key], DEFAULT_SOURCE
    )
    (route,) = openface_receive.routes(
        owner.openface, plan, tmp_path, lambda: owner.read()["openface_swarm"]
    )
    assert not route.eligible("model.bin", 1, SHA, (REPO, "f" * 40))
    owner.control("openface-swarm", {"enabled": False})
    assert not route.eligible("model.bin", 1, SHA, (REPO, REV))
    owner.control("openface-swarm", {"enabled": True})
    owner.control("openface-source", {"enabled": False})
    assert not route.eligible("model.bin", 1, SHA, (REPO, REV))


def test_a_real_mirror_must_finish_and_verify_before_a_slow_origin_stops(
    owner, tmp_path, monkeypatch
):
    from test_catalog_mirror_fallback import _seeds, _store

    good = bytes(range(256)) * 4096
    sha = digest(good)
    corrupt = _store(tmp_path / "corrupt", b"x" * len(good), name=sha)
    valid = _store(tmp_path / "verified", good)
    _seeds(monkeypatch, corrupt, valid)
    monkeypatch.setattr(adaptive, "MINIMUM_FILE", 1)
    monkeypatch.setattr(adaptive, "SAMPLE_SECONDS", 0.01)
    monkeypatch.setattr(owner.library, "free_bytes", lambda: 200 * MB)
    file = ArtifactFile(
        path="model.bin", size_bytes=len(good), object_id="sha256:" + sha
    )
    stopped = threading.Event()

    def trickle(repository, revision, file, target, worker, *, partial, **kwargs):
        try:
            with partial.open("wb") as buffer:
                for byte in good:
                    buffer.write(bytes([byte]))
                    worker.advance(received=1)
                    time.sleep(0.01)
        finally:
            stopped.set()

    monkeypatch.setattr(host, "download_file", trickle)
    output = tmp_path / "saved"
    source = owner._save_file(
        REPO,
        REV,
        file,
        output,
        tmp_path / "staging",
        OperationControl(),
        deadline=time.monotonic() + 10,
    )
    assert source == str(valid)
    assert stopped.is_set()
    assert output.read_bytes() == good
    assert not (owner._data() / "partials" / (sha + ".partial")).exists()


def test_gated_and_access_refused_files_never_get_public_fallback(
    owner, tmp_path, monkeypatch
):
    owner.control("sovereign-swarm", {"enabled": True})
    owner.control("pirate-face-swarm", {"enabled": True})
    monkeypatch.setattr(
        host.pirateface_find, "lookup", lambda *a: pytest.fail("public lookup")
    )
    plan = owner._hub_plan(snapshot(gated=True), ["model.bin"])
    assert plan["origin_only"] and "peer_sources" not in plan
    monkeypatch.setattr(owner, "_save_from_mirrors", lambda *a: pytest.fail("mirror"))

    def refused(*a, **kw):
        raise host.OriginHTTPError(403)

    monkeypatch.setattr(host, "download_file", refused)
    file = ArtifactFile(path="model.bin", size_bytes=1, object_id="sha256:" + SHA)
    with pytest.raises(PreservationError, match="hub_access_required"):
        owner._save_file(
            REPO,
            REV,
            file,
            tmp_path / "out",
            tmp_path / "staging",
            OperationControl(),
            deadline=time.monotonic() + 5,
        )


@pytest.mark.parametrize("drop", [False, True])
def test_a_losing_challenger_stops_early_but_can_resume_on_origin_failure(
    owner, tmp_path, monkeypatch, drop
):
    monkeypatch.setattr(adaptive, "SAMPLE_SECONDS", 0.12)
    monkeypatch.setattr(owner.library, "free_bytes", lambda: 512 * MB)
    file = ArtifactFile(path="weights", size_bytes=128 * MB, object_id="sha256:" + SHA)
    stopped = threading.Event()
    budgets = []

    def primary(repo, revision, file, target, worker, **kwargs):
        until = time.monotonic() + 5
        while not stopped.wait(0.01):
            assert time.monotonic() < until
            worker.advance(received=1024)
        if drop:
            raise host.OriginHTTPError(404)
        target.write_bytes(b"origin")

    def backup(file, target, stage, worker, *args):
        budgets.append(args[-1])
        if len(budgets) == 1:
            try:
                while True:
                    worker.advance(received=1)
                    time.sleep(0.01)
            finally:
                stopped.set()
        target.write_bytes(b"mirror")
        return "mirror"

    monkeypatch.setattr(host, "download_file", primary)
    monkeypatch.setattr(owner, "_save_from_mirrors", backup)
    target = tmp_path / "saved"
    result = owner._save_file(
        REPO,
        REV,
        file,
        target,
        tmp_path / "work",
        OperationControl(),
        deadline=time.monotonic() + 10,
    )
    assert result == ("mirror" if drop else "origin")
    assert target.read_bytes() == result.encode()
    assert len(budgets) == (2 if drop else 1)
    assert budgets[0] is budgets[-1]


def test_short_mirror_probe_miss_does_not_prevent_normal_fallback(
    owner, tmp_path, monkeypatch
):
    from test_catalog_mirror_fallback import _seeds, _store

    good = b"verified after a longer wait"
    _seeds(monkeypatch, _store(tmp_path / "mirror", good))
    monkeypatch.setattr(adaptive, "MINIMUM_FILE", 1)
    monkeypatch.setattr(adaptive, "SAMPLE_SECONDS", 0.01)
    monkeypatch.setattr(owner.library, "free_bytes", lambda: 200 * MB)
    owner._seeds_learned_at = time.monotonic()
    miss = threading.Event()
    attempts = []
    fetch = host.fetch_object

    def slow_origin(*args, **kwargs):
        assert miss.wait(5)
        raise host.OriginHTTPError(404)

    def mirror(sources, identity, root, policy, **kwargs):
        budget = kwargs["budget"]
        attempts.append((policy.timeout, budget, budget.remaining))
        if policy.timeout < host.TransferPolicy().timeout:
            budget.consume(1)
            miss.set()
            raise SourcesExhausted("probe timed out")
        return fetch(sources, identity, root, policy, **kwargs)

    monkeypatch.setattr(host, "download_file", slow_origin)
    monkeypatch.setattr(host, "fetch_object", mirror)
    file = ArtifactFile(
        path="weights", size_bytes=len(good), object_id="sha256:" + digest(good)
    )
    target = tmp_path / "saved"
    owner._save_file(
        REPO,
        REV,
        file,
        target,
        tmp_path / "staging",
        OperationControl(),
        deadline=time.monotonic() + 10,
    )
    probe, normal = attempts
    assert probe[0] < normal[0] == host.TransferPolicy().timeout
    assert probe[1] is normal[1] and normal[2] == probe[2] - 1
    assert target.read_bytes() == good


def test_tracker_is_opt_in_scoped_and_checked_at_use(owner, monkeypatch, tmp_path):
    # Exercise permission changes without requiring the optional native
    # codec. Native tests separately verify transport hints and tracker I/O.
    monkeypatch.setattr(openface_receive, "transport", lambda archive, repo: archive)
    body = review(owner)
    assert owner.read()["openface_tracker"] is False
    for invalid in (
        {"enabled": True},
        {"enabled": "yes"},
        {"enabled": True, "url": "https://other.example"},
    ):
        with pytest.raises(PreservationError, match="invalid_control"):
            owner.control("openface-tracker", invalid)
    owner.control("openface-swarm", {"enabled": True})
    monkeypatch.setattr(hub, "snapshot", lambda *_a, **_k: snapshot())
    plan = owner.control("plan", body)

    def lookup():
        (route,) = openface_receive.routes(
            owner.openface,
            plan,
            tmp_path,
            lambda: owner.read()["openface_swarm"],
            tracker=lambda: owner.read()["openface_tracker"],
        )
        return route.resolve(time.monotonic() + 10)

    assert lookup()._tracker_allowed is None
    owner.control("openface-tracker", {"enabled": True})
    receiver = lookup()
    assert receiver._tracker_allowed()
    assert not owner.read()["pirate_face_swarm"] and not owner.read()["sovereign_swarm"]
    owner.control("openface-source", {"source": "https://other.example"})
    assert not receiver._tracker_allowed()
    with pytest.raises(PreservationError, match="invalid_control"):
        owner.control("openface-tracker", {"enabled": True})
    owner.control("openface-source", {"source": DEFAULT_SOURCE, "enabled": True})
    owner.control("openface-tracker", {"enabled": False})
    assert not receiver._tracker_allowed()
    assert owner.read()["openface_swarm"] is True
    owner.control("openface-tracker", {"enabled": True})
    owner.control("openface-swarm", {"enabled": False})
    assert not owner.read()["openface_tracker"]
    assert not receiver._tracker_allowed()
