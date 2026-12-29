"""The selected copy, consenting owner and successful supplier are independent."""

from __future__ import annotations

import hashlib
import time

import pytest

from foxlight_model_preservation.cards import ArtifactFile
from foxlight_model_preservation.ledger import TransferBudget
from foxlight_model_preservation.local_host import swarm_routes as routes
from foxlight_model_preservation.local_host.owner import LocalOwner
from foxlight_model_preservation.models import PreservationError
from foxlight_model_preservation.operations import (
    BudgetExceeded,
    OperationCancelled,
    OperationControl,
)
from foxlight_model_preservation.pirateface_find import SwarmTorrent, TorrentFile
from foxlight_model_preservation.transfer import SourcesExhausted

REPO = "example/model"
REV = "a" * 40
PAYLOAD = b"the selected file"
SIZE = len(PAYLOAD)
SHA = hashlib.sha256(PAYLOAD).hexdigest()
FILE = ArtifactFile(path="model.bin", size_bytes=SIZE, object_id="sha256:" + SHA)
SELECTED = {(REPO, REV, FILE.path): FILE}
FIRST, NEXT = "1" * 40, "2" * 40
LISTINGS = [
    {"source": "pirateface", "infohash": FIRST},
    {"source": "pirateface", "infohash": FIRST},
    {"source": "openface", "infohash": "4" * 40},
    {"source": "sovereign", "object": SHA, "infohash": "3" * 40},
    {"source": "sovereign", "object": "c" * 64, "infohash": "5" * 40},
    {"source": "pirateface", "infohash": NEXT},
    {"source": "sovereign", "object": SHA, "infohash": "6" * 40},
]


def test_grants_are_private_independent_and_survive_restart(tmp_path):
    home = tmp_path / "home"
    owner = LocalOwner(home)
    try:
        for value in (1, "yes", None, []):
            with pytest.raises(PreservationError, match="invalid_control"):
                owner.control("sovereign-swarm", {"enabled": value})
        owner.control("pirate-face-swarm", {"enabled": True})
        assert owner.read()["sovereign_swarm"] is False
    finally:
        owner.close()
    owner = LocalOwner(home)
    try:
        assert owner.read()["pirate_face_swarm"] is True
        assert not owner.read()["sovereign_swarm"]
        owner.control("sovereign-swarm", {"enabled": True})
        owner.control("pirate-face-swarm", {"enabled": False})
        state = owner.read()
        assert state["sovereign_swarm"] is True
        assert not state["pirate_face_swarm"] and not state["pirate_face_search"]
    finally:
        owner.close()


@pytest.mark.parametrize("sovereign", [True, False])
@pytest.mark.parametrize("pirate", [True, False])
def test_plan_keeps_only_reviewed_distinct_offers_in_order(sovereign, pirate):
    plan = routes.held_routes(
        LISTINGS, {SHA}, REPO, REV, sovereign=sovereign, pirate_face=pirate
    )
    expected = {}
    if sovereign:
        expected.update(
            file_swarms={SHA: "3" * 40}, file_swarm_alternates={SHA: ["6" * 40]}
        )
    if pirate:
        expected.update(
            repository=REPO,
            revision=REV,
            swarm={"infohash": FIRST},
            swarm_alternates=[NEXT],
        )
    assert plan == expected
    assert not routes.held_routes(
        LISTINGS, set(), None, None, sovereign=True, pirate_face=True
    )


def test_many_reports_cannot_force_unbounded_lookups():
    rows = [{"source": "pirateface", "infohash": f"{n:040x}"} for n in range(200)]
    plan = routes.held_routes(rows, {SHA}, REPO, REV, sovereign=False, pirate_face=True)
    assert plan["swarm_alternates"] == [f"{n:040x}" for n in range(1, 16)]


@pytest.fixture
def offers(tmp_path, monkeypatch):
    effects = []
    grants = {"sovereign": False, "pirate": True}
    control = OperationControl()
    deadline = time.monotonic() + 20
    failures = {}

    def torrent(entry, *, policy):
        assert 0 < policy.timeout <= policy.deadline_seconds <= 20
        effects.append(("lookup", entry.infohash))
        problem = failures.get("metadata")
        if entry.infohash == FIRST and problem:
            if isinstance(problem, Exception):
                raise problem
            problem()
        return SwarmTorrent(
            entry.infohash,
            b"",
            "model",
            (TorrentFile(FILE.path, SIZE, 0),),
            failures.get("revision", REV) if entry.infohash == FIRST else REV,
        )

    class Peer:
        def __init__(self, listing, work, *, pirate_tracker=None, pirate_web_seed=None):
            self.identity = (
                listing[SHA][0] if isinstance(listing, dict) else listing.infohash
            )
            self.work = work

        def has(self, path, size, sha256=None):
            return (path, size, sha256) == (FILE.path, SIZE, SHA)

        def fetch(self, path, sha256, destination, op, *, deadline):
            assert op is control and deadline == end
            assert (path, sha256) == (FILE.path, SHA)
            effects.append(("fetch", self.identity))
            if self.identity in failures:
                raise failures[self.identity]
            destination.write_bytes(PAYLOAD)

        def close(self):
            effects.append(("stop", self.identity))

    end = deadline
    monkeypatch.setattr(routes.pirateface_find, "torrent", torrent)
    monkeypatch.setattr(routes, "SwarmReceiver", Peer)
    monkeypatch.setattr(routes, "FileSwarmReceiver", Peer)
    opened = []

    def review(plan=None):
        if plan is None:
            plan = routes.held_routes(
                LISTINGS,
                {SHA},
                REPO,
                REV,
                sovereign=grants["sovereign"],
                pirate_face=grants["pirate"],
            )
        sources = routes.reviewed_sources(
            plan,
            SELECTED,
            tmp_path,
            sovereign=lambda: grants["sovereign"],
            pirate_face=lambda: grants["pirate"],
        )
        assert sources is not None
        opened.append(sources)

        def receive(*, origin=(REPO, REV), budget=None, before_transfer=None):
            sources.fetch(
                FILE.path,
                SHA,
                tmp_path / "result",
                control,
                size=SIZE,
                deadline=deadline,
                origin=origin,
                budget=budget,
                before_transfer=before_transfer,
            )
            assert (tmp_path / "result").read_bytes() == PAYLOAD
            return sources.supplied

        return receive

    yield review, grants, effects, failures, control
    for source in opened:
        source.close()


def test_lazy_lookup_and_alternate_share_the_exact_selection(offers):
    review, grants, effects, failures, _ = offers
    receive = review()
    grants["sovereign"] = True  # too late to add a route
    with pytest.raises(SourcesExhausted):
        receive(origin=("other/companion", REV))
    with pytest.raises(SourcesExhausted):
        receive(origin=(REPO, "c" * 40))
    assert not effects
    failures[FIRST] = SourcesExhausted("swarm_file_mismatch")
    assert receive() == {"pirateface": 1}
    assert effects == [
        ("lookup", FIRST),
        ("fetch", FIRST),
        ("stop", FIRST),
        ("lookup", NEXT),
        ("fetch", NEXT),
    ]
    receive()
    assert effects.count(("lookup", FIRST)) == effects.count(("lookup", NEXT)) == 1


def test_object_routes_reuse_only_the_selected_bytes(offers):
    review, grants, effects, failures, _ = offers
    grants["sovereign"] = True
    failures["3" * 40] = SourcesExhausted("swarm_unavailable")
    receive = review()
    assert receive() == {"sovereign": 1}
    assert effects == [("fetch", "3" * 40), ("stop", "3" * 40), ("fetch", "6" * 40)]
    grants["sovereign"] = False
    assert receive() == {"sovereign": 1, "pirateface": 1}


def test_legacy_single_offer_does_not_expand_and_uses_current_grant(offers):
    review, grants, effects, failures, _ = offers
    receive = review(
        {"swarm": {"infohash": FIRST}, "repository": REPO, "revision": REV}
    )
    failures[FIRST] = SourcesExhausted("swarm_unavailable")
    with pytest.raises(SourcesExhausted):
        receive()
    assert effects == [("lookup", FIRST), ("fetch", FIRST), ("stop", FIRST)]
    effects.clear()
    grants["pirate"] = False
    with pytest.raises(SourcesExhausted):
        receive()
    assert not effects


@pytest.mark.parametrize("mode", ["missing", "different_revision"])
def test_only_eligible_metadata_reaches_the_receiver(offers, mode):
    review, _, effects, failures, _ = offers
    if mode == "missing":
        failures["metadata"] = PreservationError("pirate_face_not_listed")
    else:
        failures["revision"] = "0" * 40
    assert review()() == {"pirateface": 1}
    assert effects == [("lookup", FIRST), ("lookup", NEXT), ("fetch", NEXT)]


@pytest.mark.parametrize("mode", ["cancel", "revoke", "policy", "disk"])
def test_local_stop_during_lookup_cannot_contact_a_peer(offers, mode):
    review, grants, effects, failures, control = offers
    failures["metadata"], error = {
        "cancel": (control.cancel, OperationCancelled),
        "revoke": (lambda: grants.update(pirate=False), SourcesExhausted),
        "policy": (PreservationError("policy"), PreservationError),
        "disk": (PermissionError(), PermissionError),
    }[mode]
    with pytest.raises(error):
        review()()
    assert effects == [("lookup", FIRST)]


def test_alternate_has_no_fresh_byte_allowance(offers):
    review, _, effects, failures, _ = offers
    failures[FIRST] = SourcesExhausted("swarm_unavailable")
    budget = TransferBudget(SIZE)
    with pytest.raises(BudgetExceeded):
        review()(budget=budget)
    assert budget.remaining == 0
    assert ("lookup", NEXT) not in effects
    assert ("fetch", NEXT) not in effects


def test_failed_metadata_does_not_discard_mirror_partial(offers):
    review, _, effects, failures, _ = offers
    failures["metadata"] = PreservationError("pirate_face_torrent_invalid")
    receive = review(
        {"swarm": {"infohash": FIRST}, "repository": REPO, "revision": REV}
    )
    with pytest.raises(SourcesExhausted):
        receive(before_transfer=lambda: pytest.fail("discarded resumable file"))
    assert effects == [("lookup", FIRST)]


def test_one_partial_cleanup_and_one_budget_for_multiple_sources(offers):
    review, _, effects, failures, _ = offers
    failures[FIRST] = SourcesExhausted("swarm_unavailable")
    budget = TransferBudget(3 * SIZE)
    budget.consume(SIZE)  # Mirror payload already received.
    review()(budget=budget, before_transfer=lambda: effects.append("cleanup"))
    assert budget.remaining == 0
    assert effects.count("cleanup") == 1
    assert effects.index(("lookup", FIRST)) < effects.index("cleanup")
    assert effects.index("cleanup") < effects.index(("fetch", FIRST))
