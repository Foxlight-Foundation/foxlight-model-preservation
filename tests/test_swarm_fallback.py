"""A source can offer bytes only for the exact file the owner reviewed."""

from __future__ import annotations

import errno
import hashlib
import time

import pytest

from foxlight_model_preservation.cards import ArtifactFile
from foxlight_model_preservation.local_host.owner import LocalOwner
from foxlight_model_preservation.models import PreservationError
from foxlight_model_preservation.operations import (
    BudgetExceeded,
    OperationCancelled,
    OperationControl,
    StorageFailed,
)
from foxlight_model_preservation.pirateface_find import SwarmTorrent, TorrentFile
from foxlight_model_preservation.sovereign_torrents import SwarmSources
from foxlight_model_preservation.swarm import SwarmReceiver
from foxlight_model_preservation.transfer import SourcesExhausted

DATA = b"selected weights"
SHA = hashlib.sha256(DATA).hexdigest()
FILE = ArtifactFile(path="model.bin", size_bytes=len(DATA), object_id="sha256:" + SHA)


class Source:
    def __init__(self, *, size=FILE.size_bytes, error=None):
        self.size = size
        self.error = error
        self.requests = []
        self.closed = False

    def has(self, path, size, sha256=None):
        return (path, size, sha256) == (FILE.path, self.size, SHA)

    def fetch(self, path, sha256, destination, control, *, deadline):
        self.requests.append((path, sha256, control, deadline))
        if self.error:
            raise self.error
        destination.write_bytes(DATA)

    def close(self):
        self.closed = True


@pytest.fixture
def save(tmp_path, monkeypatch):
    owner = LocalOwner(tmp_path / "home")

    def offline(*args):
        raise SourcesExhausted("origin_unavailable")

    monkeypatch.setattr(owner, "_save_from_mirrors", offline)

    def run(*sources, control=None, deadline=None, mirror_error=None):
        if mirror_error is not None:

            def fail(*args):
                raise mirror_error

            monkeypatch.setattr(owner, "_save_from_mirrors", fail)
        swarm = SwarmSources(sources)
        try:
            return owner._save_file(
                "example/model",
                "b" * 40,
                FILE,
                tmp_path / FILE.path,
                tmp_path / "staging",
                control or OperationControl(),
                deadline=time.monotonic() + 60 if deadline is None else deadline,
                swarm=swarm,
                origin=False,
            )
        finally:
            swarm.close()

    yield run
    owner.close()


def test_aggregate_match_does_not_authorize_wrong_size(save, tmp_path):
    first = Source(error=SourcesExhausted("swarm_unavailable"))
    wrong = Source(size=len(DATA) + 1)
    last = Source()
    control = OperationControl()
    deadline = time.monotonic() + 30
    assert save(first, wrong, last, control=control, deadline=deadline) == "swarm"
    assert wrong.requests == []
    assert first.requests == last.requests == [(FILE.path, SHA, control, deadline)]
    assert (tmp_path / FILE.path).read_bytes() == DATA
    assert first.closed and wrong.closed and last.closed


@pytest.mark.parametrize(
    "error",
    [
        OSError(errno.ENOSPC, "disk full"),
        ValueError("invalid policy"),
        PreservationError("swarm_deadline_exceeded"),
        PreservationError("source_review_changed"),
        OperationCancelled(),
        BudgetExceeded(),
        StorageFailed(),
    ],
)
def test_terminal_error_never_contacts_next_source(save, error):
    first, second = Source(error=error), Source()
    with pytest.raises(type(error)) as failure:
        save(first, second)
    assert failure.value is error
    assert len(first.requests) == 1
    assert not second.requests
    assert first.closed and second.closed


def test_cancel_between_sources_stops_before_contact(save):
    class Interrupted(Source):
        def fetch(self, path, sha256, destination, control, *, deadline):
            control.cancel()
            raise SourcesExhausted("swarm_unavailable")

    second = Source()
    with pytest.raises(OperationCancelled):
        save(Interrupted(), second)
    assert not second.requests


def test_expired_deadline_contacts_no_source(save):
    source = Source()
    with pytest.raises(PreservationError, match="swarm_deadline_exceeded"):
        save(source, deadline=time.monotonic() - 1)
    assert not source.requests


@pytest.mark.parametrize("error", [PermissionError(), PreservationError("policy")])
def test_mirror_storage_or_policy_failure_stops_before_swarm(save, error):
    source = Source()
    with pytest.raises(type(error)) as failure:
        save(source, mirror_error=error)
    assert failure.value is error
    assert not source.requests


def test_wrong_size_repository_never_starts_a_peer_session(save, tmp_path, monkeypatch):
    torrent = SwarmTorrent(
        "a" * 40, b"", "model", (TorrentFile(FILE.path, 0, 0),), "b" * 40
    )
    wrong = SwarmReceiver(torrent, tmp_path / "repository")
    monkeypatch.setattr(wrong, "_start", lambda: pytest.fail("wrong torrent started"))
    first = Source(error=SourcesExhausted("swarm_file_mismatch"))
    with pytest.raises(SourcesExhausted, match="swarm_file_mismatch"):
        save(first, wrong)
    assert not (tmp_path / FILE.path).exists()


def test_teardown_closes_remaining_receivers_if_one_close_fails():
    class Broken(Source):
        def close(self):
            raise OSError("close failed")

    before, after = Source(), Source()
    with pytest.raises(OSError, match="close failed"):
        SwarmSources([before, Broken(), after]).close()
    assert before.closed and after.closed


def test_empty_repository_file_needs_the_empty_digest_and_no_session(
    tmp_path, monkeypatch
):
    torrent = SwarmTorrent(
        "a" * 40, b"", "model", (TorrentFile("empty", 0, 0),), "b" * 40
    )
    receiver = SwarmReceiver(torrent, tmp_path / "repository")
    started = []
    monkeypatch.setattr(receiver, "_start", lambda: started.append(True))
    destination = tmp_path / "out" / "empty"
    deadline = time.monotonic() + 60
    with pytest.raises(PreservationError, match="swarm_file_mismatch"):
        receiver.fetch("empty", SHA, destination, OperationControl(), deadline=deadline)
    assert not destination.exists()
    receiver.fetch(
        "empty",
        hashlib.sha256(b"").hexdigest(),
        destination,
        OperationControl(),
        deadline=deadline,
    )
    assert destination.read_bytes() == b""
    assert not started


@pytest.mark.parametrize(
    "case",
    [
        "corrupt",
        "healthy",
        "connected",
        "progress",
        "revoked",
        "different_revision",
        "wrong_size",
        "no_credit",
        "reconnected",
        "withdrawn",
        "new_progress",
        "cancelled",
    ],
)
def test_corrupt_idle_route_only_yields_to_an_exact_permitted_backup(
    tmp_path, monkeypatch, case
):
    from types import SimpleNamespace

    from foxlight_model_preservation import swarm
    from foxlight_model_preservation.ledger import TransferBudget
    from foxlight_model_preservation.sovereign_torrents import SwarmRoute

    elapsed = 0.0
    control = OperationControl()
    target = tmp_path / "out"
    lookups = []
    alternate = Source(size=len(DATA) + (case == "wrong_size"))
    origin = ("example/model", "b" * 40)

    def advance(seconds):
        nonlocal elapsed
        elapsed += seconds
        if elapsed > 10:
            control.cancel()

    class Handle:
        def status(self):
            return SimpleNamespace(
                total_failed_bytes=4096
                + (0 if case == "healthy" or not elapsed else 32),
                num_peers=int(
                    case == "connected" or (case == "reconnected" and bool(lookups))
                ),
            )

        def file_progress(self):
            return [
                int(elapsed)
                if case == "progress"
                else int(case == "new_progress" and bool(lookups))
            ]

        def torrent_file(self):
            return self

        def files(self):
            return self

        def file_path(self, index):
            return str(target)

        def rename_file(self, *args):
            pass

        def file_priority(self, *args):
            pass

        def resume(self):
            pass

    def resolve(deadline):
        lookups.append(elapsed)
        if case == "cancelled":
            control.cancel()
        return alternate

    monkeypatch.setattr(
        swarm, "time", SimpleNamespace(monotonic=lambda: elapsed, sleep=advance)
    )
    torrent = SwarmTorrent(
        "a" * 40, b"", "model", (TorrentFile(FILE.path, len(DATA), 0),), "b" * 40
    )
    first = SwarmReceiver(torrent, tmp_path / "repository")
    first._handle = Handle()
    backup = SwarmRoute(
        "openface",
        lambda: case != "revoked" and not (case == "withdrawn" and lookups),
        origin=("example/model", "c" * 40) if case == "different_revision" else origin,
        lookup=resolve,
    )
    sources = SwarmSources(
        [SwarmRoute("openface", lambda: True, origin=origin, receiver=first), backup]
    )
    budget = TransferBudget(len(DATA) * (1 if case == "no_credit" else 2))

    def attempt():
        sources.fetch(
            FILE.path,
            SHA,
            target,
            control,
            size=len(DATA),
            deadline=time.monotonic() + 30,
            origin=origin,
            budget=budget,
        )

    try:
        if case == "corrupt":
            attempt()
            assert 6 <= elapsed < 10
            assert first._handle is None
            assert target.read_bytes() == DATA
            assert len(alternate.requests) == 1
            assert budget.remaining == 0
        else:
            with pytest.raises(OperationCancelled):
                attempt()
            assert not alternate.requests
            assert not target.exists()
        assert len(lookups) == int(
            case
            in (
                "wrong_size",
                "reconnected",
                "withdrawn",
                "new_progress",
                "cancelled",
                "corrupt",
            )
        )
    finally:
        sources.close()
