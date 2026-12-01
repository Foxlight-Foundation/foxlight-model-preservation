"""Help keep models available: one switch, one licence policy, no per-model steps."""

from __future__ import annotations

import http.client
import os
import socket
import threading
import time
from pathlib import Path

import pytest
from conftest import Capture
from test_local_backups import saved
from test_publication import private_capture

from foxlight_model_preservation.local_host.community import (
    DEFAULT_LICENSES,
    CommunityPolicy,
)
from foxlight_model_preservation.local_host.owner import LocalOwner
from foxlight_model_preservation.mirror_state import MirrorLedger
from foxlight_model_preservation.models import PreservationError
from foxlight_model_preservation.signing import digest
from foxlight_model_preservation.storage import manifest_path, object_path


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def wait_for(predicate, seconds: float = 30.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = predicate()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError("condition not reached")


def status(owner: LocalOwner, copy_id: str) -> str:
    rows = owner.control("community-read", {})["copies"]
    return next(row["status"] for row in rows if row["copy_id"] == copy_id)


def _try(action) -> bool:
    try:
        action()
    except PreservationError:
        return False
    return True


def served(port: int, identity: str) -> int:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        connection.request("GET", "/" + manifest_path(identity))
        response = connection.getresponse()
        response.read()
        return response.status
    except (OSError, http.client.HTTPException):
        # A listener that is restarting may cut a response short.
        return 0
    finally:
        connection.close()


def enable(owner: LocalOwner, port: int) -> dict:
    return owner.control(
        "community-configure",
        {
            "enabled": True,
            "consent": True,
            "port": port,
            "licenses": [*DEFAULT_LICENSES, "test-only"],
            # Tests never join the public BitTorrent DHT or public relays.
            "announce_dht": False,
            "publish_nostr": False,
        },
    )


def test_policy_is_permissive_by_default_and_refuses_unidentified_licences() -> None:
    policy = CommunityPolicy()
    assert not policy.enabled and policy.share == "eligible"
    assert {"apache-2.0", "mit", "bsd-3-clause", "openrail-m"} <= set(policy.licenses)
    assert CommunityPolicy(licenses=("Apache-2.0", "apache-2.0")).licenses == (
        "apache-2.0",
    )
    for unidentified in ("unknown", "other", "", "see-original-card"):
        with pytest.raises(ValueError):
            CommunityPolicy(licenses=(unidentified,))


def test_licence_policy_decides_eligibility_without_per_model_steps(
    tmp_path: Path, capture: Capture
) -> None:
    owner = LocalOwner(tmp_path / "owner")
    try:
        copy = saved(owner, tmp_path, capture)
        # The fixture's synthetic licence is not in the permissive default set.
        assert status(owner, copy["copy_id"]) == "license_not_selected"
        with pytest.raises(PreservationError, match="community_consent_required"):
            owner.control("community-configure", {"enabled": True})
        owner.control(
            "community-configure", {"licenses": [*DEFAULT_LICENSES, "test-only"]}
        )
        assert status(owner, copy["copy_id"]) == "eligible"
        owner.control(
            "community-choose",
            {"copy_id": copy["copy_id"], "chosen": False, "withheld": True},
        )
        assert status(owner, copy["copy_id"]) == "withheld"
        owner.control("community-configure", {"share": "chosen"})
        owner.control(
            "community-choose",
            {"copy_id": copy["copy_id"], "chosen": False, "withheld": False},
        )
        assert status(owner, copy["copy_id"]) == "not_chosen"
        # Nothing is published or served while the switch is off.
        assert not (owner.home / "sharing/community/mirror").exists()
    finally:
        owner.close()


def test_switch_shares_every_eligible_backup_across_restarts(
    tmp_path: Path, capture: Capture
) -> None:
    port = free_port()
    home = tmp_path / "owner"
    owner = LocalOwner(home)
    try:
        first = saved(owner, tmp_path, capture)
        view = enable(owner, port)
        assert view["consented"] and view["policy"]["consent_expires"] > time.time()
        identity = wait_for(
            lambda: next(
                (
                    row["public_manifest_id"]
                    for row in owner.control("community-read", {})["copies"]
                    if row["status"] == "sharing"
                ),
                None,
            )
        )
        wait_for(lambda: served(port, identity) == 200)
        # Sharing a backup does not copy its bytes: the mirror links them.
        ledger = MirrorLedger(home / "sharing/community/mirror")
        held = next(iter(ledger.read().models))
        assert held == identity
        weights = digest((capture.sources["weights"] / "model.bin").read_bytes())
        sample = home / "copies" / first["copy_id"] / object_path(weights)
        linked = home / "sharing/community/mirror/store" / object_path(weights)
        assert os.stat(linked).st_ino == os.stat(sample).st_ino

        # A new backup joins on its own, with no per-model step.
        (tmp_path / "second").mkdir()
        saved(owner, tmp_path / "second", private_capture(capture, tmp_path))
        second = next(
            item
            for item in owner.read()["copies"]
            if item["copy_id"] != first["copy_id"]
        )
        joined = wait_for(
            lambda: next(
                (
                    row["public_manifest_id"]
                    for row in owner.control("community-read", {})["copies"]
                    if row["copy_id"] == second["copy_id"]
                    and row["status"] == "sharing"
                ),
                None,
            ),
            seconds=60,
        )
        assert joined != identity
        wait_for(lambda: served(port, joined) == 200)
        # Withholding one backup stops serving it and keeps every byte.
        owner.control(
            "community-choose",
            {"copy_id": first["copy_id"], "chosen": False, "withheld": True},
        )
        wait_for(lambda: served(port, identity) == 404)
        wait_for(lambda: served(port, joined) == 200)
        assert ledger.read().models[identity].blocked
    finally:
        owner.close()
    assert served(port, joined) == 0

    # The standing consent resumes serving after a restart, with no new step.
    owner = LocalOwner(home)
    try:
        wait_for(lambda: served(port, joined) == 200)
        view = owner.control("community-configure", {"enabled": False})
        assert not view["consented"] and view["policy"]["consent_expires"] is None
        wait_for(lambda: served(port, joined) == 0)
    finally:
        owner.close()
    owner = LocalOwner(home)
    try:
        time.sleep(0.5)
        assert served(port, joined) == 0
        assert MirrorLedger(home / "sharing/community/mirror").read().restart is None
    finally:
        owner.close()


def test_backup_without_identifiable_licence_is_never_served(
    tmp_path: Path, capture: Capture
) -> None:
    unresolved = capture.recipe.model_copy(
        update={
            "members": tuple(
                member.model_copy(
                    update={
                        "intake": member.intake.model_copy(
                            update={"license_id": "unknown", "audience": "private"}
                        ),
                        "retained_card": None,
                    }
                )
                for member in capture.recipe.members
            )
        }
    )
    from foxlight_model_preservation.storage import pack

    store = tmp_path / "unresolved"
    identity = pack(unresolved, capture.sources, store, (capture.key,))
    port = free_port()
    owner = LocalOwner(tmp_path / "owner")
    try:
        copy = saved(
            owner,
            tmp_path,
            Capture(
                unresolved, capture.sources, capture.key, capture.trust, store, identity
            ),
        )
        enable(owner, port)
        assert status(owner, copy["copy_id"]) == "no_license"
        time.sleep(0.5)
        ledger = owner.home / "sharing/community/mirror"
        assert not ledger.exists() or not MirrorLedger(ledger).read().models
        assert owner.control("community-read", {})["sharing_count"] == 0
    finally:
        owner.close()


def test_a_card_without_a_licence_uses_the_catalogs_recorded_licence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The registry's catalog licence makes a licence-less card shareable.

    Most published cards name no licence themselves; the signed catalog
    metadata records it. It travels with the backup inside the retained
    registry proof, so the sharing decision needs no network.
    """
    from test_local_owner import accepted_catalog, finish, submit

    catalog, repo, data = accepted_catalog(
        tmp_path, companion=False, catalog_metadata={"license": "apache-2.0"}
    )

    def download(repository, revision, file, destination, control, **kwargs):
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)

    monkeypatch.setattr(
        "foxlight_model_preservation.local_host.owner.download_file", download
    )
    owner = LocalOwner(tmp_path / "owner", catalog=catalog)
    try:
        listing = owner.control("search", {})
        plan = owner.control(
            "plan",
            {
                "kind": "receive",
                "catalog_id": listing["catalog_id"],
                "card_id": repo.card.card_id,
            },
        )
        # Apache-2.0 is shown and asks for no acceptance.
        assert plan["terms"]["accept"] == []
        assert [row["license_id"] for row in plan["terms"]["licences"]] == [
            "apache-2.0"
        ]
        assert finish(owner, submit(owner, plan))["state"] == "succeeded"
        copy = owner.read()["copies"][0]
        assert status(owner, copy["copy_id"]) == "eligible"
    finally:
        owner.close()


@pytest.mark.parametrize(
    ("card_license", "expected"),
    [
        ({"name": "Apache License 2.0", "spdx_id": "Apache-2.0"}, "eligible"),
        ({"name": "MIT License"}, "eligible"),
        ({"name": "Llama 3 Community License"}, "license_not_selected"),
        (None, "no_license"),
    ],
)
def test_registry_backup_licence_comes_from_its_original_model_card(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    card_license: object,
    expected: str,
) -> None:
    from test_local_owner import accepted_catalog, finish, submit

    catalog, repo, data = accepted_catalog(
        tmp_path,
        companion=False,
        metadata={} if card_license is None else {"license": card_license},
    )

    def download(repository, revision, file, destination, control, **kwargs):
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)

    monkeypatch.setattr(
        "foxlight_model_preservation.local_host.owner.download_file", download
    )
    owner = LocalOwner(tmp_path / "owner", catalog=catalog)
    try:
        listing = owner.control("search", {})
        received = finish(
            owner,
            submit(
                owner,
                owner.control(
                    "plan",
                    {
                        "kind": "receive",
                        "catalog_id": listing["catalog_id"],
                        "card_id": repo.card.card_id,
                    },
                ),
            ),
        )
        assert received["state"] == "succeeded", received
        copy = owner.read()["copies"][0]
        # The permissive default set applies with no per-model review.
        assert status(owner, copy["copy_id"]) == expected
        if expected == "eligible":
            port = free_port()
            owner.control(
                "community-configure",
                {
                    "enabled": True,
                    "consent": True,
                    "port": port,
                    "announce_dht": False,
                    "publish_nostr": False,
                },
            )
            identity = wait_for(
                lambda: next(
                    (
                        row["public_manifest_id"]
                        for row in owner.control("community-read", {})["copies"]
                        if row["status"] == "sharing"
                    ),
                    None,
                )
            )
            wait_for(lambda: served(port, identity) == 200)
    finally:
        owner.close()


def test_one_damaged_backup_never_takes_healthy_models_offline(
    tmp_path: Path, capture: Capture
) -> None:
    port = free_port()
    owner = LocalOwner(tmp_path / "owner")
    try:
        healthy = saved(owner, tmp_path, capture)
        (tmp_path / "second").mkdir()
        saved(owner, tmp_path / "second", private_capture(capture, tmp_path))
        damaged = next(
            item
            for item in owner.read()["copies"]
            if item["copy_id"] != healthy["copy_id"]
        )
        # Corrupt the damaged copy's private evidence object, which only it has.
        evidence = digest(b"private installed paths and old grants\n")
        target = owner.home / "copies" / damaged["copy_id"] / object_path(evidence)
        target.chmod(0o600)
        target.write_bytes(b"damaged")
        enable(owner, port)
        wait_for(lambda: status(owner, damaged["copy_id"]) == "failed", seconds=60)
        identity = wait_for(
            lambda: next(
                (
                    row["public_manifest_id"]
                    for row in owner.control("community-read", {})["copies"]
                    if row["copy_id"] == healthy["copy_id"]
                    and row["status"] == "sharing"
                ),
                None,
            )
        )
        wait_for(lambda: served(port, identity) == 200)
    finally:
        owner.close()


def test_interrupted_intake_is_retried_before_the_copy_counts_as_joined(
    tmp_path: Path, capture: Capture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from foxlight_model_preservation import mirror_intake

    real = mirror_intake.copy_verified_object
    allow_retry = threading.Event()

    def interrupted(*args: object, **kwargs: object) -> None:
        if not allow_retry.is_set():
            raise OSError("interrupted intake")
        real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(mirror_intake, "copy_verified_object", interrupted)
    port = free_port()
    owner = LocalOwner(tmp_path / "owner")
    try:
        copy = saved(owner, tmp_path, capture)
        enable(owner, port)
        wait_for(lambda: status(owner, copy["copy_id"]) == "failed")
        ledger = MirrorLedger(owner.home / "sharing/community/mirror")
        (held,) = ledger.read().models.values()
        assert held.error and held.state != "retained"
        # The next sync retries the interrupted intake and only then joins.
        allow_retry.set()
        owner.control(
            "community-choose",
            {"copy_id": copy["copy_id"], "chosen": False, "withheld": False},
        )
        identity = wait_for(
            lambda: next(
                (
                    row["public_manifest_id"]
                    for row in owner.control("community-read", {})["copies"]
                    if row["status"] == "sharing"
                ),
                None,
            )
        )
        assert ledger.read().models[identity].state == "retained"
        wait_for(lambda: served(port, identity) == 200)
    finally:
        owner.close()


def test_turning_off_stops_serving_even_if_revocation_must_wait(
    tmp_path: Path, capture: Capture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from foxlight_model_preservation.local_host.community import CommunityMirror

    port = free_port()
    owner = LocalOwner(tmp_path / "owner")
    try:
        saved(owner, tmp_path, capture)
        enable(owner, port)
        identity = wait_for(
            lambda: next(
                (
                    row["public_manifest_id"]
                    for row in owner.control("community-read", {})["copies"]
                    if row["status"] == "sharing"
                ),
                None,
            )
        )
        wait_for(lambda: served(port, identity) == 200)
        real = CommunityMirror.revoke_grant
        blocked = {"left": 1}

        def busy(self: CommunityMirror) -> bool:
            # The first attempt loses to an upload reservation's ledger lock.
            if blocked["left"]:
                blocked["left"] -= 1
                return False
            return real(self)

        monkeypatch.setattr(CommunityMirror, "revoke_grant", busy)
        owner.control("community-configure", {"enabled": False})
        wait_for(lambda: served(port, identity) == 0)
        ledger = MirrorLedger(owner.home / "sharing/community/mirror")
        wait_for(lambda: ledger.read().restart is None)
    finally:
        owner.close()


def test_reachable_mirror_announces_a_signed_card_for_what_it_serves(
    tmp_path: Path, capture: Capture
) -> None:
    from foxlight_model_preservation.mirror_cards import read_peers, verify_card

    port = free_port()
    owner = LocalOwner(tmp_path / "owner")
    try:
        saved(owner, tmp_path, capture)
        owner.control(
            "community-configure", {"public_url": f"http://127.0.0.1:{port}/"}
        )
        enable(owner, port)
        identity = wait_for(
            lambda: next(
                (
                    row["public_manifest_id"]
                    for row in owner.control("community-read", {})["copies"]
                    if row["status"] == "sharing"
                ),
                None,
            )
        )

        def card() -> bytes | None:
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
            try:
                connection.request("GET", "/.well-known/sovereign/peers.json")
                response = connection.getresponse()
                body = response.read()
            except OSError:
                return None
            finally:
                connection.close()
            if response.status != 200:
                return None
            cards = read_peers(body)
            return cards[0] if cards else None

        announced = verify_card(wait_for(card))
        assert announced.addresses == (f"http://127.0.0.1:{port}",)
        assert announced.covers(identity)
        assert announced.coverage_count == 1
        # The mirror key is separate from every publishing or capture key.
        assert announced.mirror_key.key_id not in {
            key.key_id for key in capture.trust.keys
        }
    finally:
        owner.close()


def test_mirror_behind_a_router_announces_no_card(
    tmp_path: Path, capture: Capture
) -> None:
    from foxlight_model_preservation.mirror_cards import read_peers

    owner = LocalOwner(tmp_path / "owner")
    try:
        saved(owner, tmp_path, capture)
        port = free_port()
        enable(owner, port)
        wait_for(lambda: owner.control("community-read", {})["sharing_count"] == 1)
        if owner.community.reachability()["status"] == "public_address":
            pytest.skip("this test host has a public address")
        owner.community.announce()
        document = (owner.home / "sharing/community/mirror/peers.json").read_bytes()
        assert read_peers(document) == []
    finally:
        owner.close()


def test_turning_back_on_while_the_old_worker_retires_keeps_serving(
    tmp_path: Path, capture: Capture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from foxlight_model_preservation.local_host.community import CommunityMirror

    port = free_port()
    owner = LocalOwner(tmp_path / "owner")
    try:
        saved(owner, tmp_path, capture)
        enable(owner, port)
        identity = wait_for(
            lambda: next(
                (
                    row["public_manifest_id"]
                    for row in owner.control("community-read", {})["copies"]
                    if row["status"] == "sharing"
                ),
                None,
            )
        )
        wait_for(lambda: served(port, identity) == 200)
        # Revocation keeps losing a lock race, so the old worker retires slowly.
        monkeypatch.setattr(CommunityMirror, "revoke_grant", lambda self: False)
        owner.control("community-configure", {"enabled": False})
        wait_for(lambda: served(port, identity) == 0)
        enable(owner, port)
        wait_for(lambda: served(port, identity) == 200, seconds=30)
    finally:
        owner.close()


def test_a_transient_verification_error_does_not_end_serving_for_good(
    tmp_path: Path, capture: Capture
) -> None:
    from foxlight_model_preservation.mirror import record_model

    port = free_port()
    owner = LocalOwner(tmp_path / "owner")
    try:
        copy = saved(owner, tmp_path, capture)
        enable(owner, port)
        identity = wait_for(
            lambda: next(
                (
                    row["public_manifest_id"]
                    for row in owner.control("community-read", {})["copies"]
                    if row["status"] == "sharing"
                ),
                None,
            )
        )
        wait_for(lambda: served(port, identity) == 200)
        ledger = MirrorLedger(owner.home / "sharing/community/mirror")
        # A concurrent reader once failed: the model is marked with an error.
        # The running controller may hold the ledger's writer lock briefly.
        wait_for(
            lambda: _try(
                lambda: record_model(
                    ledger, identity, {"error": "transient: changed while read"}
                )
            )
        )
        wait_for(lambda: served(port, identity) != 200)
        # The next sync retries it; every byte is verified before serving again.
        owner.control(
            "community-choose",
            {"copy_id": copy["copy_id"], "chosen": False, "withheld": False},
        )
        wait_for(lambda: served(port, identity) == 200)
        assert not ledger.read().models[identity].error
    finally:
        owner.close()


def test_reachable_mirror_publishes_its_card_to_the_chosen_relays(
    tmp_path: Path, capture: Capture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from foxlight_model_preservation.local_host import community as module
    from foxlight_model_preservation.mirror_cards import CARD_TYPE, verify_card
    from foxlight_model_preservation.operations import OperationControl
    from foxlight_model_preservation.signing import Envelope

    published: list[tuple[bytes, tuple[str, ...]]] = []
    queried: list[tuple[str, ...]] = []
    monkeypatch.setattr(
        module,
        "publish_card",
        lambda card, secret, relays, policy, control=None: (
            published.append((card, tuple(relays))) or len(relays)
        ),
    )
    monkeypatch.setattr(
        module,
        "find_cards",
        lambda relays, policy, control=None, topic=None: (
            queried.append(tuple(relays)) or []
        ),
    )
    port = free_port()
    relays = ["wss://relay.one.example", "wss://relay.two.example"]
    owner = LocalOwner(tmp_path / "owner")
    try:
        saved(owner, tmp_path, capture)
        enable(owner, port)
        wait_for(lambda: owner.control("community-read", {})["sharing_count"] == 1)
        owner.control(
            "community-configure",
            {
                "public_url": f"http://127.0.0.1:{port}",
                "publish_nostr": True,
                "nostr_relays": relays,
                "announce_disclosure": 1,
            },
        )
        published.clear()
        queried.clear()
        owner.community.gossip(OperationControl())
        assert queried and all(used == tuple(relays) for used in queried)
        # With the optional BitTorrent binding, this round also publishes a
        # listing envelope. Select signed mirror-card types rather than assume
        # that the last announcement is the HTTP mirror card.
        cards = [
            (verify_card(card), used)
            for card, used in published
            if Envelope.model_validate_json(card).payloadType == CARD_TYPE
        ]
        assert cards
        for card, used in cards:
            assert used == tuple(relays)
            assert card.addresses == (f"http://127.0.0.1:{port}",)
        with pytest.raises(PreservationError, match="relay_invalid"):
            owner.control(
                "community-configure", {"nostr_relays": ["https://x.example"]}
            )
    finally:
        owner.close()


def test_gossip_rereads_nostr_relays_from_the_same_policy_snapshot(
    tmp_path: Path, capture: Capture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Changing nostr_relays while a gossip round is in flight never leaks defaults."""
    from foxlight_model_preservation.local_host import community as module
    from foxlight_model_preservation.operations import OperationControl

    queried: list[tuple[str, ...]] = []
    published: list[tuple[str, ...]] = []
    monkeypatch.setattr(
        module,
        "find_cards",
        lambda relays, policy, control=None, topic=None: (
            queried.append(tuple(relays)) or []
        ),
    )
    monkeypatch.setattr(
        module,
        "publish_card",
        lambda card, secret, relays, policy, control=None: (
            published.append(tuple(relays)) or len(relays)
        ),
    )
    port = free_port()
    relays = ["wss://relay.one.example", "wss://relay.two.example"]
    owner = LocalOwner(tmp_path / "owner")
    try:
        saved(owner, tmp_path, capture)
        enable(owner, port)
        wait_for(lambda: owner.control("community-read", {})["sharing_count"] == 1)

        # Simulate community-configure updating publish_nostr and nostr_relays
        # after _gossip() read the initial policy snapshot at the start of the round.
        reconfigured = False
        real_close = owner.community._close_rendezvous

        def configure_mid_round() -> None:
            nonlocal reconfigured
            real_close()
            if not reconfigured:
                reconfigured = True
                owner.community.configure(
                    {
                        "public_url": f"http://127.0.0.1:{port}",
                        "publish_nostr": True,
                        "nostr_relays": relays,
                        "announce_disclosure": 1,
                    }
                )

        monkeypatch.setattr(owner.community, "_close_rendezvous", configure_mid_round)
        owner.community.gossip(OperationControl())
        assert queried and all(used == tuple(relays) for used in queried)
        assert published and all(used == tuple(relays) for used in published)
    finally:
        owner.close()


def test_closing_the_owner_cancels_a_gossip_round_in_progress(
    tmp_path: Path, capture: Capture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from foxlight_model_preservation.local_host.community import CommunityMirror
    from foxlight_model_preservation.operations import OperationControl

    started = threading.Event()

    def slow_round(self: CommunityMirror, control: OperationControl) -> None:
        started.set()
        while True:  # A long crawl that only cancellation can end.
            control.checkpoint()
            time.sleep(0.05)

    monkeypatch.setattr(CommunityMirror, "gossip", slow_round)
    owner = LocalOwner(tmp_path / "owner")
    saved(owner, tmp_path, capture)
    enable(owner, free_port())
    assert started.wait(30)
    begun = time.monotonic()
    owner.close()
    assert time.monotonic() - begun < 10


def test_turning_sharing_off_stops_a_gossip_round_in_progress(
    tmp_path: Path, capture: Capture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from foxlight_model_preservation.local_host.community import CommunityMirror
    from foxlight_model_preservation.operations import OperationControl

    started, stopped = threading.Event(), threading.Event()

    def slow_round(self: CommunityMirror, control: OperationControl) -> None:
        started.set()
        try:
            while True:
                control.checkpoint()
                time.sleep(0.05)
        finally:
            stopped.set()

    monkeypatch.setattr(CommunityMirror, "gossip", slow_round)
    owner = LocalOwner(tmp_path / "owner")
    try:
        saved(owner, tmp_path, capture)
        enable(owner, free_port())
        assert started.wait(30)
        owner.control("community-configure", {"enabled": False})
        assert stopped.wait(10)
    finally:
        owner.close()


def test_status_says_whether_and_why_the_mirror_announces(tmp_path: Path) -> None:
    from foxlight_model_preservation.mirror_rendezvous import rendezvous_available

    owner = LocalOwner(tmp_path / "owner")
    try:
        state = owner.control("community-read", {})
        assert state["dht_available"] is rendezvous_available()
        assert state["dht_announcing"] is False
        assert state["nostr_publishing"] is False
        reasons = state["announce_reasons"]
        # On by default, but nothing is announced before consent or a model.
        assert {"not_sharing", "nothing_shared"} <= set(reasons["dht"])
        assert {"not_sharing", "nothing_shared"} <= set(reasons["nostr"])
        if owner.community.reachability()["status"] != "public_address":
            assert "no_reachable_address" in reasons["dht"]
        # The DHT records a plain port; an HTTPS address cannot be expressed.
        state = owner.control(
            "community-configure", {"public_url": "https://mirror.example.org"}
        )
        assert "address_not_plain_http" in state["announce_reasons"]["dht"]
        assert "no_reachable_address" not in state["announce_reasons"]["nostr"]
        state = owner.control(
            "community-configure", {"announce_dht": False, "publish_nostr": False}
        )
        assert state["announce_reasons"] == {
            "dht": ["turned_off"],
            "nostr": ["turned_off"],
        }
    finally:
        owner.close()


def test_public_address_is_validated_and_required_for_a_check(
    tmp_path: Path,
) -> None:
    owner = LocalOwner(tmp_path / "owner")
    try:
        for bad in ("ftp://mirror.example.org", "https://user:pw@example.org"):
            with pytest.raises(PreservationError, match="community_address_invalid"):
                owner.control("community-configure", {"public_url": bad})
        for bad in (
            "http://mirror.example.org:abc",
            "http://mirror.example.org:99999",
            "https://mirror.example.org:0",
        ):
            with pytest.raises(
                PreservationError, match="community_address_port_invalid"
            ):
                owner.control("community-configure", {"public_url": bad})
        with pytest.raises(PreservationError, match="community_address_required"):
            owner.control("community-check-address", {})
        with pytest.raises(PreservationError, match="sovereign_operation_unavailable"):
            owner.control("community-check-address", {"url": "https://x.example"})
    finally:
        owner.close()


def test_an_unusable_stored_address_is_set_aside_not_fatal(tmp_path: Path) -> None:
    import json

    owner = LocalOwner(tmp_path / "owner")
    try:
        owner.control(
            "community-configure",
            {"public_url": "http://mirror.example.org:8080", "port": 18743},
        )
        # What an earlier version could store: a port that cannot be used.
        path = owner.home / "sharing/community/policy.json"
        stored = json.loads(path.read_bytes())
        path.write_text(
            json.dumps({**stored, "public_url": "http://mirror.example.org:99999"})
        )
        state = owner.control("community-read", {})
        assert state["address_invalid"] is True
        assert state["policy"]["public_url"] is None
        assert state["policy"]["port"] == 18743  # Other choices are kept.
        assert "address_invalid" in state["announce_reasons"]["dht"]
        assert "address_invalid" in state["announce_reasons"]["nostr"]
        assert owner.community.dht_port() is None
        with pytest.raises(PreservationError, match="community_address_required"):
            owner.control("community-check-address", {})
        # Setting a good address again clears it.
        state = owner.control(
            "community-configure", {"public_url": "https://mirror.example.org"}
        )
        assert state["address_invalid"] is False
        # Any other damage to the policy still refuses as before.
        path.write_text(json.dumps({**stored, "port": "not-a-port"}))
        with pytest.raises(ValueError):
            owner.control("community-read", {})
    finally:
        owner.close()


def test_a_slow_streaming_address_cannot_stretch_the_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import http.server
    from dataclasses import replace

    from foxlight_model_preservation.local_host import community

    stop = threading.Event()

    class Trickle(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Length", str(1024 * 1024))
            self.end_headers()
            # One byte at a time, each well inside the socket timeout.
            while not stop.is_set():
                try:
                    self.wfile.write(b" ")
                    self.wfile.flush()
                except OSError:
                    return
                time.sleep(0.05)

        def log_message(self, *args: object) -> None: ...

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Trickle)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(
        community,
        "ADDRESS_CHECK_POLICY",
        replace(
            community.ADDRESS_CHECK_POLICY,
            allow_private=True,
            timeout=2,
            deadline_seconds=1,
        ),
    )
    owner = LocalOwner(tmp_path / "owner")
    try:
        owner.control(
            "community-configure",
            {"public_url": f"http://127.0.0.1:{server.server_address[1]}"},
        )
        started = time.monotonic()
        result = owner.control("community-check-address", {})
        assert result["outcome"] == "too_slow"
        assert time.monotonic() - started < 4
    finally:
        stop.set()
        owner.close()
        server.shutdown()
        server.server_close()


def test_address_check_finds_this_mirror_card_and_refuses_private_routes(
    tmp_path: Path, capture: Capture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dataclasses import replace

    from foxlight_model_preservation.local_host import community

    port = free_port()
    owner = LocalOwner(tmp_path / "owner")
    try:
        saved(owner, tmp_path, capture)
        owner.control(
            "community-configure", {"public_url": f"http://127.0.0.1:{port}/"}
        )
        enable(owner, port)
        wait_for(lambda: owner.control("community-read", {})["sharing_count"] == 1)
        # Like any visitor, the check never follows a route to a private address.
        assert owner.control("community-check-address", {}) == {
            "address": f"http://127.0.0.1:{port}",
            "outcome": "private_address",
            "http_status": None,
        }
        monkeypatch.setattr(
            community,
            "ADDRESS_CHECK_POLICY",
            replace(community.ADDRESS_CHECK_POLICY, allow_private=True),
        )
        owner.community.announce()
        # A copy counts as sharing once joined, slightly before the listener
        # binds; until then the address honestly reports unreachable.
        wait_for(
            lambda: (
                owner.control("community-check-address", {})["outcome"] == "this_mirror"
            )
        )
        assert owner.community._peers_outcome(b"<html></html>") == "not_a_mirror"
        other = community.issue_card(
            community.Ed25519PrivateKey.generate(),
            ("https://other.example.org",),
            {"a" * 64},
        )
        assert (
            owner.community._peers_outcome(community.build_peers(other, ()))
            == "other_mirror"
        )
        assert (
            owner.community._peers_outcome(community.build_peers(None, ())) == "no_card"
        )
        owner.control(
            "community-configure", {"public_url": f"http://127.0.0.1:{free_port()}"}
        )
        assert owner.control("community-check-address", {})["outcome"] == (
            "unreachable"
        )
    finally:
        owner.close()


def test_a_consent_given_before_the_disclosure_announces_nothing_until_reviewed(
    tmp_path: Path, capture: Capture, monkeypatch: pytest.MonkeyPatch
) -> None:
    from foxlight_model_preservation.local_host import community as module
    from foxlight_model_preservation.operations import OperationControl

    published: list[tuple[str, ...]] = []
    queried: list[tuple[str, ...]] = []
    joined: list[int] = []
    monkeypatch.setattr(
        module,
        "publish_card",
        lambda card, key, relays, policy, control=None: published.append(tuple(relays)),
    )
    monkeypatch.setattr(
        module,
        "find_cards",
        lambda relays, policy, control=None, topic=None: (
            queried.append(tuple(relays)) or []
        ),
    )
    monkeypatch.setattr(module, "rendezvous_available", lambda: True)

    class Lab:
        def __init__(self, **kwargs: object) -> None:
            joined.append(1)
            self.open_port = kwargs.get("open_port")
            self.dht = kwargs.get("dht", True)

        def router(self) -> dict[str, object]:
            return {"external_port": None, "external_address": None, "error": None}

        def announce(self, *args: object, **kwargs: object) -> None: ...

        def lookup(self, *args: object, **kwargs: object) -> tuple[str, ...]:
            return ()

        def close(self) -> None: ...

    monkeypatch.setattr(module, "Rendezvous", Lab)
    port = free_port()
    owner = LocalOwner(tmp_path / "owner")
    try:
        saved(owner, tmp_path, capture)
        # What an earlier app stored: consent with both announcements on by
        # default, and no record of having shown what they reveal.
        owner.control(
            "community-configure",
            {
                "enabled": True,
                "consent": True,
                "port": port,
                "public_url": f"http://127.0.0.1:{port}",
                "licenses": [*DEFAULT_LICENSES, "test-only"],
            },
        )
        wait_for(lambda: owner.control("community-read", {})["sharing_count"] == 1)
        stored = (owner.home / "sharing/community/policy.json").read_bytes()
        # The policy format is unchanged, so older apps still read it.
        assert b"disclosure" not in stored
        state = owner.control("community-read", {})
        assert state["announce_review_required"] is True
        assert state["announce_reasons"] == {
            "dht": ["awaiting_review"],
            "nostr": ["awaiting_review"],
        }
        assert state["dht_announcing"] is False
        assert state["nostr_publishing"] is False
        expires = state["policy"]["consent_expires"]
        published.clear()
        queried.clear()
        joined.clear()
        owner.community.gossip(OperationControl())
        assert (published, queried, joined) == ([], [], [])
        assert owner.community.dht_port() is None
        # Serving itself is untouched.
        assert owner.control("community-read", {})["sharing_count"] == 1
        # Reviewing turns on exactly what was chosen, without a new consent.
        state = owner.control(
            "community-configure",
            {"announce_dht": False, "publish_nostr": True, "announce_disclosure": 1},
        )
        assert state["announce_review_required"] is False
        assert state["policy"]["consent_expires"] == expires
        assert state["announce_reasons"]["dht"] == ["turned_off"]
        owner.community.gossip(OperationControl())
        assert published and queried and joined == []
        with pytest.raises(PreservationError, match="invalid_control"):
            owner.control("community-configure", {"announce_disclosure": 2})
        # A consent given again without the disclosure needs a new review.
        owner.control("community-configure", {"enabled": False})
        state = owner.control("community-configure", {"enabled": True, "consent": True})
        assert state["announce_review_required"] is True
    finally:
        owner.close()


def test_seeding_on_pirate_face_restarts_serving_with_the_new_choice(
    tmp_path: Path, capture: Capture, monkeypatch
) -> None:
    # No libtorrent or Pirate Face here: lookups are recorded, never sent.
    monkeypatch.setattr(
        "foxlight_model_preservation.local_host.community.rendezvous_available",
        lambda: True,
    )
    monkeypatch.setattr(
        "foxlight_model_preservation.mirror_native.torrent_engine", lambda: None
    )

    def missing() -> None:
        raise PreservationError("the optional bittorrent dependency is missing")

    # Without the BitTorrent component, per-file sharing stays off and HTTP
    # sharing carries on.
    monkeypatch.setattr(
        "foxlight_model_preservation.sovereign_torrents.torrent_engine", missing
    )
    lookups: list[str] = []
    monkeypatch.setattr(
        "foxlight_model_preservation.pirateface_seed.lookup",
        lambda repository, **_kwargs: lookups.append(repository),
    )
    port = free_port()
    home = tmp_path / "owner"
    owner = LocalOwner(home)
    try:
        saved(owner, tmp_path, capture)
        # Offered at first setup, before any mirror exists.
        first = owner.control("community-read", {})["pirate_face"]
        assert first["available"] is True and first["on"] is False
        assert not (home / "sharing/community/mirror").exists()
        view = enable(owner, port)
        # Sharing turns Pirate Face sharing on by default when BitTorrent is available.
        assert view["policy"]["seed_pirate_face"] is True
        identity = wait_for(
            lambda: next(
                (
                    row["public_manifest_id"]
                    for row in owner.control("community-read", {})["copies"]
                    if row["status"] == "sharing"
                ),
                None,
            )
        )
        wait_for(lambda: served(port, identity) == 200)
        ledger = MirrorLedger(home / "sharing/community/mirror")
        native = ledger.read().native_policy
        assert native is not None and native.file_torrents and native.pirate_face
        # The shared model is looked up on Pirate Face (where it isn't listed).
        assert ledger.read().restart is not None
        wait_for(lambda: "test/weights" in lookups)
        status = wait_for(
            lambda: (
                (value := owner.control("community-read", {})["pirate_face"])["checked"]
                and value
            )
        )
        assert status == {
            "available": True,
            "on": True,
            "checked": 1,
            "listed": 0,
            "matched": 0,
            "seeding": 0,
            "partial": 0,
            "differs": 0,
        }
        # Turning Pirate Face off restarts serving cleanly and respects the opt-out.
        owner.control("community-configure", {"seed_pirate_face": False})
        wait_for(lambda: not ledger.read().native_policy.pirate_face)
        wait_for(lambda: served(port, identity) == 200)
        # Turning it back on restarts serving with Pirate Face enabled again.
        view = owner.control("community-configure", {"seed_pirate_face": True})
        assert view["policy"]["seed_pirate_face"] is True
        wait_for(
            lambda: (
                (policy := ledger.read().native_policy) is not None
                and policy.pirate_face
            )
        )
        wait_for(lambda: served(port, identity) == 200)
    finally:
        owner.close()


def test_someone_sharing_from_before_bittorrent_shares_files_that_way_only_once_they_agree(  # noqa: E501
    tmp_path: Path, capture: Capture, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Turning file sharing on needs the BitTorrent component itself.
    pytest.importorskip("libtorrent", reason="optional native BitTorrent extra")
    from foxlight_model_preservation.local_host import community as module

    monkeypatch.setattr(module, "rendezvous_available", lambda: True)
    owner = LocalOwner(tmp_path / "owner")
    try:
        saved(owner, tmp_path, capture)
        community = owner.community
        # Agreed before the consent said anything about BitTorrent.
        earlier = community.policy().model_copy(
            update={
                "enabled": True,
                "consent_expires": int(time.time()) + 3600,
                "bittorrent_consent": False,
            }
        )
        community._save(earlier)
        assert community.consented()
        ledger = community.ledger()
        community._apply_pirate_face(ledger, earlier)
        native = ledger.read().native_policy
        assert native is None or not native.file_torrents
        # Agreeing to the consent as it reads now is agreeing to BitTorrent too.
        agreed = community.configure({"enabled": True, "consent": True})
        assert agreed.bittorrent_consent is True
        community._apply_pirate_face(ledger, agreed)
        native = ledger.read().native_policy
        assert native is not None and native.file_torrents
        # The router is asked to forward the sharing port only under the
        # owner's router choice, and never when they gave their own address.
        assert not native.map_ports
        routed = community.configure({"open_router_port": True})
        community._apply_pirate_face(ledger, routed)
        native = ledger.read().native_policy
        assert native is not None and native.file_torrents and native.map_ports
        addressed = community.configure({"public_url": "https://mirror.example.org"})
        community._apply_pirate_face(ledger, addressed)
        native = ledger.read().native_policy
        assert native is not None and native.file_torrents and not native.map_ports
        # Turning sharing off withdraws it; turning it on again asks again.
        assert community.configure({"enabled": False}).bittorrent_consent is False
    finally:
        owner.close()


def test_agreeing_to_bittorrent_while_sharing_applies_at_once(
    tmp_path: Path, capture: Capture
) -> None:
    pytest.importorskip("libtorrent", reason="optional native BitTorrent extra")
    port = free_port()
    home = tmp_path / "owner"
    owner = LocalOwner(home)
    try:
        saved(owner, tmp_path, capture)
        enable(owner, port)

        def files_shared() -> bool:
            try:
                native = MirrorLedger(owner.community._mirror()).read().native_policy
            except (OSError, PreservationError):
                return False  # no mirror yet
            return native is not None and native.file_torrents

        wait_for(files_shared)
        # Someone who agreed before the consent mentioned BitTorrent.
        community = owner.community
        community._save(
            community.policy().model_copy(update={"bittorrent_consent": False})
        )
        owner.control("community-configure", {"seed_pirate_face": False})
        wait_for(lambda: not files_shared())
        identity = wait_for(
            lambda: next(
                (
                    row["public_manifest_id"]
                    for row in owner.control("community-read", {})["copies"]
                    if row["status"] == "sharing"
                ),
                None,
            )
        )
        # Agreeing again applies at once: saving restarts the running mirror.
        owner.control("community-configure", {"enabled": True, "consent": True})
        wait_for(files_shared)
        wait_for(lambda: served(port, identity) == 200)
    finally:
        owner.close()


def test_a_save_asks_once_to_help_keep_it_available_and_only_while_sharing_is_off(
    tmp_path: Path,
) -> None:
    owner = LocalOwner(tmp_path / "owner")
    try:
        assert owner.read()["keep_available_ask"] is True
        # Sharing already on: there is nothing to ask.
        enable(owner, free_port())
        assert owner.read()["keep_available_ask"] is False
        owner.control("community-configure", {"enabled": False})
        assert owner.read()["keep_available_ask"] is True
        with pytest.raises(PreservationError):
            owner.control("community-asked", {"copy_id": "x"})
        # Answered either way, it is never asked again, and nothing is shared.
        assert owner.control("community-asked", {}) == {"keep_available_ask": False}
        assert owner.read()["keep_available_ask"] is False
        assert not owner.control("community-read", {})["consented"]
    finally:
        owner.close()
    reopened = LocalOwner(tmp_path / "owner")
    try:
        assert reopened.read()["keep_available_ask"] is False
    finally:
        reopened.close()
