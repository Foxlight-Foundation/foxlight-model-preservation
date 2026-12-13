"""Actual pinned OpenFace/Go ↔ Sovereign/libtorrent exchange on loopback only."""

from __future__ import annotations

import base64
import errno
import time
from pathlib import Path

import pytest
from openface_lab import (
    LARGE,
    SETTINGS,
    CorruptingRelay,
    Peer,
    archive,
    check_build,
    digest,
    port_closed,
    selected_binary,
    stored_snapshot,
    wait_for,
)

from foxlight_model_preservation.ledger import TransferBudget
from foxlight_model_preservation.mirror_native import NativeMirrors, configure
from foxlight_model_preservation.mirror_state import (
    MirrorLedger,
    grant_restart,
    restart_allowed,
)
from foxlight_model_preservation.models import FileIdentity
from foxlight_model_preservation.operations import (
    BudgetExceeded,
    OperationCancelled,
    OperationControl,
)
from foxlight_model_preservation.sovereign_torrents import (
    UPLOAD_HEADROOM,
    FileSharer,
    FileSharing,
    SwarmRoute,
    SwarmSources,
    build_torrent,
)
from foxlight_model_preservation.storage import directory, object_path
from foxlight_model_preservation.swarm import (
    RECEIVE_ONLY,
    SwarmReceiver,
    no_unchoke_bypass,
)
from foxlight_model_preservation.transfer import TransferPolicy, fetch_object

lt = pytest.importorskip("libtorrent", reason="optional native BitTorrent extra")
pytestmark = pytest.mark.skipif(
    selected_binary() is None,
    reason="explicit pinned OpenFace conformance build was not selected",
)


@pytest.fixture(scope="module")
def binary():
    binary = selected_binary()
    assert binary is not None
    check_build(binary)
    return binary


def test_go_driver_refuses_external_peers_and_routing_hints(tmp_path, binary):
    packed = archive(binary, tmp_path / "source")
    with Peer(binary, tmp_path / "client") as peer:
        hinted = lt.bdecode(packed.swarm.data)
        hinted[b"announce"] = b"http://192.0.2.1:1/forbidden"
        error = peer.result(
            peer.send("add", torrent=base64.b64encode(lt.bencode(hinted)).decode()),
            error=True,
        )
        assert "refuses hinted network destinations" in error
        peer.add(packed)
        for address in ("192.0.2.1:1", "localhost:1", "127.0.0.1:0"):
            error = peer.result(peer.send("connect", peer=address), error=True)
            assert "literal loopback peers only" in error
        assert peer.call("stats")["read"] == 0


@pytest.mark.parametrize(
    "scope,reverse",
    [("full", False), ("full", True), ("weights", False), ("part", False)],
)
def test_go_packed_selected_files_reach_sovereign_receive_only(
    tmp_path, binary, scope, reverse
):
    packed = archive(binary, tmp_path / "source", scope)
    before = stored_snapshot(packed.root)
    with Peer(binary, packed.root.parent, seed=True) as source:
        source.add(packed, seed=True)
        wait_for(
            lambda: (
                source.call("stats")["completed"]
                == sum(map(len, packed.contents.values()))
            )
        )
        receiver = SwarmReceiver(
            packed.swarm,
            tmp_path / "staging",
            peers=(("127.0.0.1", source.port),),
            settings=SETTINGS,
            stall_seconds=20,
        )
        try:
            control = OperationControl()
            paths = list(packed.contents)
            if reverse:
                paths.reverse()
            for path in paths:
                target = tmp_path / "received" / path
                receiver.fetch(
                    path,
                    digest(packed.contents[path]),
                    target,
                    control,
                    deadline=time.monotonic() + 30,
                )
                assert digest(target.read_bytes()) == digest(packed.contents[path])
            assert receiver._handle.status().total_payload_upload == 0
            assert receiver._handle.status().total_payload_download > 0
            assert not any((tmp_path / "staging").rglob("*.safetensors"))
        finally:
            receiver.close()
        assert receiver._session is None
        assert stored_snapshot(packed.root) == before


@pytest.mark.parametrize(
    "scope,partial",
    [("full", False), ("full", True), ("weights", False), ("part", False)],
)
def test_go_receives_only_held_objects_from_one_persistent_session(
    tmp_path, binary, scope, partial
):
    packed = archive(binary, tmp_path / "source", scope)
    selected = {LARGE} if partial else set(packed.contents)
    store = tmp_path / "objects"
    mapping = packed.objects(store, selected)
    before = stored_snapshot(store)
    sharer = FileSharer(tmp_path / "sharing", open_router=False, settings=SETTINGS)
    try:
        sharer.share_pirate_face(
            packed.swarm.infohash,
            packed.swarm.data,
            mapping,
            complete=not partial,
            verified=False,
        )
        wait_for(lambda: sharer.pirate_face_check(packed.swarm.infohash)[1])
        with Peer(binary, tmp_path / "go-receiver") as destination:
            destination.add(packed)
            destination.call("connect", peer=f"127.0.0.1:{sharer.port()}")
            for path in sorted(selected):
                target = tmp_path / "received" / path
                call = destination.fetch(packed, path, target)
                destination.result(call, seconds=35)
                assert digest(target.read_bytes()) == digest(packed.contents[path])
            stats = destination.call("stats")
            assert stats["read"] > 0
            handle, _complete = sharer._pirate_face[packed.swarm.infohash]
            assert handle.status().total_payload_download == 0
            assert handle.status().total_payload_upload > 0
    finally:
        sharer.close()
    assert stored_snapshot(store) == before
    assert {p.name for p in store.iterdir()} == {
        digest(packed.contents[p]) for p in selected
    }


def test_corrupted_go_piece_is_rejected_then_a_clean_route_supplies_the_same_copy(
    tmp_path, binary
):
    packed = archive(binary, tmp_path / "source")
    with (
        Peer(binary, packed.root.parent, seed=True) as first,
        Peer(binary, packed.copy_to(tmp_path / "clean"), seed=True) as clean,
    ):
        first.add(packed, seed=True)
        clean.add(packed, seed=True)
        wait_for(lambda: first.call("stats")["completed"] > 0)
        wait_for(lambda: clean.call("stats")["completed"] > 0)
        with CorruptingRelay(first.port) as relay:

            class ObservedReceiver(SwarmReceiver):
                def close(self):
                    if self._handle is not None:
                        observed = self._handle.status()
                        self.failed_bytes = observed.total_failed_bytes
                        self.payload = observed.total_payload_download
                        self.uploaded = observed.total_payload_upload
                    super().close()

            bad = ObservedReceiver(
                packed.swarm,
                tmp_path / "bad",
                settings=SETTINGS,
                peers=(("127.0.0.1", relay.port),),
                stall_seconds=1,
            )
            good = SwarmReceiver(
                packed.swarm,
                tmp_path / "good",
                settings=SETTINGS,
                peers=(("127.0.0.1", clean.port),),
                stall_seconds=10,
            )
            routes = SwarmSources(
                [
                    SwarmRoute("pirateface", lambda: True, receiver=bad),
                    SwarmRoute("pirateface", lambda: True, receiver=good),
                ]
            )
            target = tmp_path / "out"
            budget = TransferBudget(2 * len(packed.contents[LARGE]))
            try:
                routes.fetch(
                    LARGE,
                    digest(packed.contents[LARGE]),
                    target,
                    OperationControl(),
                    size=len(packed.contents[LARGE]),
                    deadline=time.monotonic() + 20,
                    budget=budget,
                )
                assert relay.corruptions == 1
                assert bad.failed_bytes > 0 and bad.payload > 0 and bad.uploaded == 0
                assert bad._session is None
                assert digest(target.read_bytes()) == digest(packed.contents[LARGE])
                assert good._handle.status().total_payload_upload == 0
                assert budget.remaining == 0
            finally:
                routes.close()


def test_receive_only_stays_closed_to_competing_go_peer_on_lan(tmp_path, binary):
    packed = archive(binary, tmp_path / "source")
    with Peer(binary, packed.root.parent, seed=True) as source:
        source.add(packed, seed=True)
        receiver = SwarmReceiver(
            packed.swarm,
            tmp_path / "staging",
            settings=SETTINGS,
            peers=(("127.0.0.1", source.port),),
            stall_seconds=20,
        )
        try:
            receiver.fetch(
                LARGE,
                digest(packed.contents[LARGE]),
                tmp_path / "ours",
                OperationControl(),
                deadline=time.monotonic() + 30,
            )
            source.call("drop")
            port = receiver._session.listen_port()
            with Peer(binary, tmp_path / "competing") as competing:
                competing.add(packed)
                competing.call("connect", peer=f"127.0.0.1:{port}")
                request = competing.fetch(
                    packed, LARGE, tmp_path / "not-supplied", seconds=10
                )
                wait_for(lambda: competing.call("stats")["peers"] > 0, seconds=5)
                time.sleep(2)
                assert competing.call("stats")["read"] == 0
                assert receiver._handle.status().total_payload_upload == 0
                competing.call("cancel", target=request)
                competing.close()
                assert competing.process.returncode == 0
                wait_for(lambda: port_closed(competing.port), seconds=5)
                assert not (tmp_path / "not-supplied").exists()
        finally:
            receiver.close()
        wait_for(lambda: port_closed(port), seconds=5)


def test_cancellation_after_real_payload_stops_the_native_receiver(tmp_path, binary):
    packed = archive(binary, tmp_path / "source")
    with Peer(binary, packed.root.parent, seed=True, upload_rate=32 * 1024) as source:
        source.add(packed, seed=True)
        control = None

        def cancel_after_progress(progress):
            if progress.bytes_received:
                control.cancel()

        control = OperationControl(cancel_after_progress, interval_seconds=0)
        receiver = SwarmReceiver(
            packed.swarm,
            tmp_path / "staging",
            settings=SETTINGS,
            peers=(("127.0.0.1", source.port),),
            stall_seconds=20,
        )
        try:
            with pytest.raises(OperationCancelled):
                receiver.fetch(
                    LARGE,
                    digest(packed.contents[LARGE]),
                    tmp_path / "out",
                    control,
                    deadline=time.monotonic() + 20,
                )
            assert control.progress.bytes_received > 0
            assert receiver._handle.status().total_payload_download > 0
            assert receiver._handle.status().total_payload_upload == 0
            port = receiver._session.listen_port()
        finally:
            receiver.close()
        wait_for(lambda: port_closed(port), seconds=5)


def test_failed_native_attempt_consumes_allowance_before_another_route(
    tmp_path, binary
):
    packed = archive(binary, tmp_path / "source")
    size = len(packed.contents[LARGE])
    with (
        Peer(binary, packed.root.parent, seed=True) as bad,
        Peer(binary, packed.copy_to(tmp_path / "good"), seed=True) as good,
    ):
        bad.add(packed, seed=True)
        good.add(packed, seed=True)
        with CorruptingRelay(bad.port, once=False) as relay:
            first = SwarmReceiver(
                packed.swarm,
                tmp_path / "first",
                settings=SETTINGS,
                peers=(("127.0.0.1", relay.port),),
                stall_seconds=1,
            )
            second = SwarmReceiver(
                packed.swarm,
                tmp_path / "second",
                settings=SETTINGS,
                peers=(("127.0.0.1", good.port),),
                stall_seconds=10,
            )
            routes = SwarmSources(
                [
                    SwarmRoute("pirateface", lambda: True, receiver=first),
                    SwarmRoute("pirateface", lambda: True, receiver=second),
                ]
            )
            budget = TransferBudget(size)
            try:
                with pytest.raises(BudgetExceeded):
                    routes.fetch(
                        LARGE,
                        digest(packed.contents[LARGE]),
                        tmp_path / "out",
                        OperationControl(),
                        size=size,
                        deadline=time.monotonic() + 10,
                        budget=budget,
                    )
                assert relay.corruptions > 0
                assert budget.remaining == 0
                assert good.call("stats")["written"] == 0
                assert first._session is second._session is None
            finally:
                routes.close()


def test_local_full_disk_refusal_never_tries_a_second_peer(
    tmp_path, binary, monkeypatch
):
    packed = archive(binary, tmp_path / "source")
    with Peer(binary, packed.root.parent, seed=True) as source:
        source.add(packed, seed=True)
        first = SwarmReceiver(
            packed.swarm,
            tmp_path / "first",
            settings=SETTINGS,
            peers=(("127.0.0.1", source.port),),
        )
        second = SwarmReceiver(
            packed.swarm,
            tmp_path / "second",
            settings=SETTINGS,
            peers=(("127.0.0.1", source.port),),
        )
        routes = SwarmSources([first, second])
        target = tmp_path / "full-disk" / "out"
        original = Path.mkdir

        def no_space(path, *args, **kwargs):
            if path == target.parent:
                raise OSError(errno.ENOSPC, "injected full disk")
            return original(path, *args, **kwargs)

        monkeypatch.setattr(Path, "mkdir", no_space)
        try:
            with pytest.raises(OSError) as failed:
                routes.fetch(
                    LARGE,
                    digest(packed.contents[LARGE]),
                    target,
                    OperationControl(),
                    size=len(packed.contents[LARGE]),
                    deadline=time.monotonic() + 10,
                )
            assert failed.value.errno == errno.ENOSPC
            assert first._session is second._session is None
            assert source.call("stats")["written"] == 0
        finally:
            routes.close()


def test_go_rejects_corrupted_shared_content_before_a_clean_client_can_recover(
    tmp_path, binary
):
    packed = archive(binary, tmp_path / "source")
    store = tmp_path / "objects"
    mapping = packed.objects(store)
    before = stored_snapshot(store)
    sharer = FileSharer(tmp_path / "sharing", open_router=False, settings=SETTINGS)
    try:
        sharer.share_pirate_face(
            packed.swarm.infohash,
            packed.swarm.data,
            mapping,
            complete=True,
            verified=False,
        )
        wait_for(lambda: sharer.pirate_face_check(packed.swarm.infohash)[1])
        with CorruptingRelay(sharer.port(), once=False) as relay:
            with Peer(binary, tmp_path / "corrupt-client") as receiving:
                receiving.add(packed)
                receiving.call("connect", peer=f"127.0.0.1:{relay.port}")
                target = tmp_path / "not-published"
                receiving.fetch(packed, LARGE, target, seconds=5)
                wait_for(lambda: relay.corruptions > 0)
                time.sleep(1)
                assert not target.exists()
                assert receiving.call("stats")["read"] > 0
                port = receiving.port
            wait_for(lambda: port_closed(port), seconds=5)
        with Peer(binary, tmp_path / "clean-client") as receiving:
            receiving.add(packed)
            receiving.call("connect", peer=f"127.0.0.1:{sharer.port()}")
            target = tmp_path / "verified"
            receiving.result(receiving.fetch(packed, LARGE, target), seconds=35)
            assert digest(target.read_bytes()) == digest(packed.contents[LARGE])
        assert (
            sharer._pirate_face[packed.swarm.infohash][0]
            .status()
            .total_payload_download
            == 0
        )
    finally:
        sharer.close()
    assert stored_snapshot(store) == before


def _sharing_ledger(tmp_path, daily, monthly):
    ledger = MirrorLedger.initialize(
        tmp_path / "mirror",
        name="Synthetic conformance",
        disk_bytes=256 * 1024**2,
        ingress_daily=32 * 1024**2,
        egress_daily=daily,
        egress_monthly=monthly,
        port=0,
    )
    configure(ledger, file_torrents=True, pirate_face=True)
    return ledger


@pytest.mark.parametrize("stop", ["budget", "expiry"])
def test_two_go_readers_and_a_sovereign_reader_share_one_grant(tmp_path, binary, stop):
    packed = archive(binary, tmp_path / "source")
    store = tmp_path / "objects"
    mapping = packed.objects(store)
    before = stored_snapshot(store)
    identity = digest(packed.contents[LARGE])
    built = build_torrent(store / identity, identity)
    # The budget case has less than one transfer left. In the expiry case
    # even three complete transfers could not exhaust the reservation.
    prior = 64 * 1024
    limit = 448 * 1024 if stop == "budget" else 4 * 1024**2
    ledger = _sharing_ledger(tmp_path, 2 * limit, limit)
    assert ledger.reserve(prior)
    expires = int(time.time()) + 3600
    grant_restart(ledger, expires)
    now = expires - 1
    owner = NativeMirrors(
        ledger,
        lambda state: restart_allowed(state, now=now),
        file_settings={**SETTINGS, "allow_multiple_connections_per_ip": True},
    )
    own = lt.session({**SETTINGS, **RECEIVE_ONLY})
    no_unchoke_bypass(own)
    try:
        owner.tick()
        manager = owner.files
        assert manager is not None and manager.sharer is not None
        watchdog = manager._watch
        assert watchdog and watchdog.is_alive()
        manager.sharer.share_pirate_face(
            packed.swarm.infohash,
            packed.swarm.data,
            mapping,
            complete=True,
            verified=False,
            upload_rate=64 * 1024 if stop == "expiry" else 0,
        )
        manager.sharer.share(built, store / identity)
        if stop == "expiry":
            # Pace both senders so all readers have an unfinished request
            # at expiry, without throttling reads of already-buffered data.
            manager.sharer._handles[identity].set_upload_limit(64 * 1024)
        wait_for(lambda: manager.sharer.pirate_face_check(packed.swarm.infohash)[1])
        port = manager.sharer.port()
        held = own.add_torrent(
            {
                "ti": lt.torrent_info(lt.bdecode(built.data)),
                "save_path": str(tmp_path / "sovereign-out"),
            }
        )
        with Peer(binary, tmp_path / "a") as a, Peer(binary, tmp_path / "b") as b:
            for peer in (a, b):
                peer.add(packed)
            for peer, destination in ((a, "out-a"), (b, "out-b")):
                peer.call("connect", peer=f"127.0.0.1:{port}")
                peer.fetch(packed, LARGE, tmp_path / destination, seconds=60)
            held.connect_peer(("127.0.0.1", port))

            def counters():
                reads = (
                    a.call("stats")["read"],
                    b.call("stats")["read"],
                    held.status().total_payload_download,
                )
                uploaded = manager.sharer.uploaded()
                state = ledger.read()
                assert prior + uploaded <= state.egress_month_used <= limit, (
                    reads,
                    uploaded,
                )
                assert state.egress_day_used == state.egress_month_used
                assert held.status().total_payload_upload == 0
                return reads

            def stopped():
                counters()
                return manager.paused and manager.sharer.active_peers() == 0

            try:
                wait_for(lambda: all(counters()), seconds=15)
                if stop == "expiry":
                    # Hold the controller between ticks and advance only the
                    # restart grant clock. Keep real accounting and peer I/O.
                    assert not manager.paused
                    now = expires
                wait_for(stopped, seconds=5 if stop == "expiry" else 40)
            except AssertionError as error:
                raise AssertionError(
                    f"{stop}: received={counters()}, "
                    f"uploaded={manager.sharer.uploaded()}, "
                    f"reserved={manager._charged}, paused={manager.paused}"
                ) from error
            sent = manager.sharer.uploaded()
            # A peer can still consume bytes already in its socket after the
            # sender pauses. Observe both ends disconnect before comparing.
            wait_for(
                lambda: (
                    not held.status().num_peers
                    and not a.call("stats")["peers"]
                    and not b.call("stats")["peers"]
                ),
                seconds=5,
            )
            settled = counters()
            time.sleep(1)
            assert counters() == settled and manager.paused
            assert sum(settled) <= sent == manager.sharer.uploaded()
            remaining = manager._charged - sent
            if stop == "expiry":
                assert remaining > UPLOAD_HEADROOM
            else:
                assert remaining <= UPLOAD_HEADROOM
            assert not (tmp_path / "out-a").exists()
            assert not (tmp_path / "out-b").exists()
            assert not held.status().is_seeding
            started = time.monotonic()
            owner.close()
            assert time.monotonic() - started < 5
            assert manager.sharer is None and manager._watch is None
            assert not watchdog.is_alive()
            wait_for(lambda: port_closed(port), seconds=5)
            final = ledger.read()
            assert prior + sum(settled) <= final.egress_month_used <= limit
            assert final.egress_day_used == final.egress_month_used
    finally:
        owner.close()
        own.pause()
        del own
    assert stored_snapshot(store) == before


@pytest.mark.parametrize(
    "limit,stop",
    [(None, "close"), (128 * 1024, "close"), (None, "revoke")],
    ids=["stop-under-load", "shared-budget", "revoked-under-load"],
)
def test_persistent_owner_stops_under_load_and_charges_its_real_go_peer(
    tmp_path, binary, limit, stop
):
    packed = archive(binary, tmp_path / "source")
    store = tmp_path / "objects"
    mapping = packed.objects(store)
    before = stored_snapshot(store)
    ledger = _sharing_ledger(tmp_path, limit, limit)
    manager = FileSharing(ledger, settings=SETTINGS)
    manager.tick(ledger.read(), lambda _identity: True)
    try:
        assert manager.sharer is not None
        manager.sharer.share_pirate_face(
            packed.swarm.infohash,
            packed.swarm.data,
            mapping,
            complete=True,
            verified=False,
            upload_rate=64 * 1024,
        )
        wait_for(lambda: manager.sharer.pirate_face_check(packed.swarm.infohash)[1])
        if limit is not None:
            wait_for(lambda: manager._charged > 0)
        port = manager.sharer.port()
        with Peer(binary, tmp_path / "receiving") as receiving:
            receiving.add(packed)
            receiving.call("connect", peer=f"127.0.0.1:{port}")
            target = tmp_path / "out"
            receiving.fetch(packed, LARGE, target, seconds=60)
            wait_for(lambda: receiving.call("stats")["read"] > 0)
            sovereign_bytes = 0
            if limit is not None:

                def drained():
                    # Rate updates leave a conservative tail. Native bandwidth
                    # is granted in quanta; draining the last usable credit is
                    # separate from the five-second shutdown bound below.
                    uploaded = manager.sharer.uploaded()
                    charged = ledger.read().egress_day_used
                    assert uploaded <= limit, (uploaded, charged, limit)
                    assert charged <= limit, (uploaded, charged, limit)
                    return manager.paused

                try:
                    wait_for(drained, seconds=40)
                except AssertionError as error:
                    raise AssertionError(
                        f"budget did not settle: uploaded={manager.sharer.uploaded()}, "
                        f"reserved={manager._charged}, "
                        f"peer={receiving.call('stats')}, paused={manager.paused}"
                    ) from error
                assert not target.exists()
            else:
                # The same owner also serves a Sovereign file torrent, with
                # both providers contributing to its final payload counter.
                identity = digest(packed.contents[LARGE])
                built = build_torrent(store / identity, identity)
                manager.sharer.share(built, store / identity)
                own = lt.session({**SETTINGS, **RECEIVE_ONLY})
                no_unchoke_bypass(own)
                try:
                    held = own.add_torrent(
                        {
                            "ti": lt.torrent_info(lt.bdecode(built.data)),
                            "save_path": str(tmp_path / "sovereign-out"),
                        }
                    )
                    held.connect_peer(("127.0.0.1", port))
                    output = tmp_path / "sovereign-out" / built.name
                    wait_for(
                        lambda: (
                            held.status().is_seeding
                            and output.exists()
                            and digest(output.read_bytes()) == identity
                        ),
                        seconds=15,
                    )
                    assert held.status().total_payload_upload == 0
                    sovereign_bytes = built.size
                    assert manager.sharer.shared() == {identity}
                    assert manager.sharer.pirate_face_shared() == {
                        packed.swarm.infohash
                    }
                finally:
                    own.pause()
                    del own
            started = time.monotonic()
            if stop == "revoke":
                configure(ledger, file_torrents=False, pirate_face=False)
                manager.tick(ledger.read(), lambda _identity: True)
            else:
                manager.close()
            assert time.monotonic() - started < 5
            assert manager.sharer is None and manager._watch is None
            wait_for(lambda: port_closed(port), seconds=5)
            received = receiving.call("stats")["read"]
            time.sleep(0.5)
            assert receiving.call("stats")["read"] == received
            assert ledger.read().egress_day_used >= received + sovereign_bytes
            if limit is not None:
                assert ledger.read().egress_day_used <= limit
    finally:
        manager.close()
    assert stored_snapshot(store) == before


@pytest.mark.parametrize("iteration", range(3))
def test_repeated_go_eof_with_pending_fetch_releases_listener_and_worker(
    tmp_path, binary, iteration
):
    packed = archive(binary, tmp_path / "source")
    receiving = Peer(binary, tmp_path / f"client-{iteration}")
    receiving.add(packed)
    receiving.fetch(packed, LARGE, tmp_path / "never-arrived", seconds=60)
    # Observe the upstream worker's open temporary file before ending its owner.
    # Sending JSON alone is not evidence that the goroutine entered the fetch.
    wait_for(lambda: tuple(tmp_path.glob("never-arrived.*.p2p.tmp")))
    port = receiving.port
    started = time.monotonic()
    receiving.close()
    assert receiving.process.returncode == 0
    assert not receiving.reader.is_alive()
    assert time.monotonic() - started < 5
    wait_for(lambda: port_closed(port), seconds=3)
    assert not (tmp_path / "never-arrived").exists()


def test_http_recovery_of_go_packed_file_is_independent_of_peer_success(
    tmp_path, binary
):
    from test_discovery import mirror as serving

    packed = archive(binary, tmp_path / "source")
    data = packed.contents[LARGE]
    identity = digest(data)
    good, bad = tmp_path / "http-good", tmp_path / "http-bad"
    for home, contents in ((good, data), (bad, b"x" * len(data))):
        target = home / object_path(identity)
        target.parent.mkdir(parents=True)
        target.write_bytes(contents)
    control = OperationControl()
    policy = TransferPolicy(
        allow_http=True, allow_private=True, timeout=3, deadline_seconds=10
    )
    budget = TransferBudget(4 * len(data))
    with (
        serving(bad) as (bad_url, bad_requests),
        serving(good) as (good_url, good_requests),
    ):
        with directory(tmp_path / "received", create=True) as root:
            chosen = fetch_object(
                (bad_url, good_url),
                FileIdentity(path=LARGE, size=len(data), sha256=identity),
                root,
                policy,
                deadline=time.monotonic() + 10,
                budget=budget,
                control=control,
            )
        assert chosen == good_url
        assert len(bad_requests) == 2 and len(good_requests) == 1
    assert (
        digest((tmp_path / "received" / object_path(identity)).read_bytes()) == identity
    )
    assert control.progress.bytes_received >= 3 * len(data)
    assert budget.remaining <= len(data)
