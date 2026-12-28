"""Actual pinned OpenFace/Go ↔ Sovereign/libtorrent exchange on loopback only."""

from __future__ import annotations

import base64
import errno
import json
import time
from dataclasses import replace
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
    policy_id,
    restart_allowed,
)
from foxlight_model_preservation.models import FileIdentity
from foxlight_model_preservation.openface import OpenFaceSelection
from foxlight_model_preservation.openface_sharing import approve, prepare, withdraw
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


def approve_held_archive(home, packed, *, partial=False, pirate=False):
    from openface_sharing_lab import held_copy

    from foxlight_model_preservation.mirror_models import PirateFaceSeed
    from foxlight_model_preservation.pirateface_seed import TORRENTS_DIRECTORY

    model = packed.entry["manifest"]
    model.update(
        created_at="2026-12-12T00:00:00Z",
        security={"status": "unknown", "has_pickle_files": False},
    )
    contents = {LARGE: packed.contents[LARGE]} if partial else packed.contents
    ledger, identity = held_copy(
        home, contents, repository=model["repo_id"], revision=model["revision"]
    )
    configure(ledger, openface=True, pirate_face=pirate)
    selection = OpenFaceSelection(
        repository=model["repo_id"],
        revision=model["revision"],
        infohash_v1=model["infohash_v1"],
        infohash_v2=model["infohash_v2"],
        subset=model["subset"],
        part_index=model["part_index"],
        part_total=model["part_total"],
        include_prefixes=tuple(model["include_prefixes"]),
    )
    plan = prepare(
        ledger,
        identity,
        selection,
        entry=json.dumps(packed.entry).encode(),
        metainfo=packed.swarm.data,
        source="https://catalog.example",
    )
    approved = approve(ledger, plan, acknowledge_public_peers=True)
    if pirate:
        home = ledger.path / TORRENTS_DIRECTORY
        home.mkdir(parents=True, exist_ok=True)
        (home / (packed.swarm.infohash + ".torrent")).write_bytes(packed.swarm.data)
        ledger.update(
            lambda state: state.model_copy(
                update={
                    "pirate_face": {
                        identity: PirateFaceSeed(
                            repository=selection.repository,
                            checked_at=state.clock_floor,
                            listed=True,
                            infohash=selection.infohash_v1,
                            objects=approved.objects,
                        )
                    }
                }
            )
        )
    grant_restart(ledger, int(time.time()) + 3600)
    return ledger, identity, approved


@pytest.mark.parametrize(
    "scope,partial",
    [("full", False), ("full", True), ("weights", False), ("part", False)],
)
@pytest.mark.parametrize("profile", ["", "1.1"])
def test_explicit_openface_held_sharing_reaches_real_go_peer(
    tmp_path, binary, profile, scope, partial
):
    packed = archive(binary, tmp_path / "source", scope, profile=profile)
    ledger, _identity, approved = approve_held_archive(
        tmp_path / "held", packed, partial=partial
    )
    before = stored_snapshot(ledger.path / "store")
    manager = NativeMirrors(ledger, authorized=restart_allowed, file_settings=SETTINGS)
    manager.tick()
    owner = manager.files
    assert owner is not None
    try:

        def ready():
            manager.tick()
            return ledger.read().openface[approved.key].verified

        wait_for(ready)
        assert owner.status()["openface"] == 1
        assert owner.status()["pirate_face"] == 0
        with Peer(binary, tmp_path / "reader") as peer:
            peer.add(packed)
            peer.call("connect", peer=f"127.0.0.1:{owner.sharer.port()}")
            for path in (
                contents := (
                    {LARGE: packed.contents[LARGE]} if partial else packed.contents
                )
            ):
                target = tmp_path / "received" / path
                peer.result(peer.fetch(packed, path, target), seconds=35)
                assert digest(target.read_bytes()) == digest(contents[path])
            handle = owner.sharer._pirate_face[packed.swarm.infohash][0]
            assert handle.status().total_payload_download == 0
            assert handle.status().total_payload_upload > 0
            assert ledger.read().egress_day_used > 0
        withdraw(ledger, approved.key)
        wait_for(lambda: not owner.sharer.repository_shared(), seconds=3)
        assert restart_allowed(ledger.read())
    finally:
        manager.close()
    assert stored_snapshot(ledger.path / "store") == before


def test_openface_withdrawal_keeps_same_pirateface_handle_and_accounting(
    tmp_path, binary
):
    packed = archive(binary, tmp_path / "source")
    ledger, identity, approved = approve_held_archive(
        tmp_path / "held", packed, pirate=True
    )
    owner = FileSharing(ledger, authorized=restart_allowed, settings=SETTINGS)
    try:

        def ready():
            owner.tick(ledger.read(), lambda _: True)
            return (
                ledger.read().openface[approved.key].verified
                and ledger.read().pirate_face[identity].verified
            )

        wait_for(ready)
        handle = owner.sharer._pirate_face[packed.swarm.infohash][0]
        assert owner.sharer.repository_shared() == {packed.swarm.infohash}
        before = policy_id(ledger.read())
        withdraw(ledger, approved.key)
        wait_for(lambda: not owner.sharer.repository_shared("openface"), seconds=3)
        owner.tick(ledger.read(), lambda _: True)
        assert owner.sharer._pirate_face[packed.swarm.infohash][0] == handle
        assert owner.sharer.pirate_face_shared() == {packed.swarm.infohash}
        assert policy_id(ledger.read()) == before and restart_allowed(ledger.read())
        with Peer(binary, tmp_path / "reader") as peer:
            peer.add(packed)
            peer.call("connect", peer=f"127.0.0.1:{owner.sharer.port()}")
            target = tmp_path / "received"
            peer.result(peer.fetch(packed, LARGE, target), seconds=35)
            assert digest(target.read_bytes()) == digest(packed.contents[LARGE])
            assert owner.sharer.uploaded() >= len(packed.contents[LARGE])
        assert ledger.read().egress_day_used >= owner.sharer.uploaded()
    finally:
        owner.close()


def test_openface_outer_network_hints_are_removed_without_identity_change(
    tmp_path, binary
):
    from foxlight_model_preservation.openface_sharing import read_mapping, transport
    from foxlight_model_preservation.repository_torrent import read_repository_torrent

    packed = archive(binary, tmp_path / "source")
    top = lt.bdecode(packed.swarm.data)
    top.update(
        {
            b"announce": b"https://tracker.example/announce",
            b"url-list": [b"https://web.example/"],
            b"nodes": [[b"node.example", 1]],
            b"comment": b"untrusted",
        }
    )
    packed.swarm = replace(packed.swarm, data=bytes(lt.bencode(top)))
    ledger, _identity, approved = approve_held_archive(tmp_path / "held", packed)
    original = read_mapping(ledger, approved)
    sanitized = transport(original, approved.selection.repository)
    assert original.data == packed.swarm.data
    assert digest(original.data) == approved.torrent_sha256
    assert (
        read_repository_torrent(original.data).v2
        == read_repository_torrent(sanitized.data).v2
    )
    assert set(lt.bdecode(sanitized.data)) <= {b"info", b"piece layers"}
    assert original.infohash == sanitized.infohash


def test_corrupt_held_openface_object_cannot_enable_sharing(tmp_path, binary):
    packed = archive(binary, tmp_path / "source")
    ledger, _identity, approved = approve_held_archive(tmp_path / "held", packed)
    target = ledger.path / "store" / object_path(digest(packed.contents[LARGE]))
    target.chmod(0o600)
    target.write_bytes(b"x" * len(packed.contents[LARGE]))
    owner = FileSharing(ledger, authorized=restart_allowed, settings=SETTINGS)
    try:

        def refused():
            owner.tick(ledger.read(), lambda _: True)
            return ledger.read().openface[approved.key].error

        assert "copy_differs" in wait_for(refused)
        assert not owner.sharer.repository_shared()
        assert owner.sharer.uploaded() == 0
    finally:
        owner.close()


def test_withdrawing_unique_openface_files_rebuilds_a_smaller_pirateface_mapping(
    tmp_path, binary
):
    packed = archive(binary, tmp_path / "source")
    ledger, identity, approved = approve_held_archive(
        tmp_path / "held", packed, pirate=True
    )

    def narrow(state):
        record = state.pirate_face[identity]
        objects = tuple(
            None if file.path == LARGE else item
            for file, item in zip(packed.swarm.files, record.objects, strict=True)
        )
        return state.model_copy(
            update={
                "pirate_face": {
                    identity: record.model_copy(update={"objects": objects})
                }
            }
        )

    ledger.update(narrow)
    owner = FileSharing(ledger, authorized=restart_allowed, settings=SETTINGS)
    try:

        def ready():
            owner.tick(ledger.read(), lambda _: True)
            return ledger.read().openface[approved.key].verified

        wait_for(ready)
        before = owner.sharer._pirate_face[packed.swarm.infohash][0]
        withdraw(ledger, approved.key)
        wait_for(lambda: not owner.sharer.repository_shared(), seconds=3)

        def rebuilt():
            owner.tick(ledger.read(), lambda _: True)
            return owner.sharer.pirate_face_check(packed.swarm.infohash)[1]

        wait_for(rebuilt)
        assert owner.sharer._pirate_face[packed.swarm.infohash][0] != before
        assert (
            len(owner.sharer._pirate_face_mappings[packed.swarm.infohash])
            == len(packed.contents) - 1
        )
        with Peer(binary, tmp_path / "reader") as peer:
            peer.add(packed)
            peer.call("connect", peer=f"127.0.0.1:{owner.sharer.port()}")
            request = peer.fetch(packed, LARGE, tmp_path / "not-allowed", seconds=10)
            wait_for(lambda: peer.call("stats")["peers"] > 0, seconds=5)
            time.sleep(1)
            assert peer.call("stats")["read"] == 0
            peer.call("cancel", target=request)
        assert (
            owner.sharer._pirate_face[packed.swarm.infohash][0]
            .status()
            .total_payload_download
            == 0
        )
    finally:
        owner.close()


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
@pytest.mark.parametrize("profile", ["", "1.1"])
def test_go_packed_selected_files_reach_sovereign_receive_only(
    tmp_path, binary, profile, scope, reverse
):
    packed = archive(binary, tmp_path / "source", scope, profile=profile)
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
                # Use the shipped timeout. Another route is already approved.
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
    staging = ".openface-p2p-*.tmp"
    wait_for(lambda: tuple(tmp_path.glob(staging)))
    port = receiving.port
    started = time.monotonic()
    receiving.close()
    assert receiving.process.returncode == 0
    assert not receiving.reader.is_alive()
    assert time.monotonic() - started < 5
    wait_for(lambda: port_closed(port), seconds=3)
    assert not (tmp_path / "never-arrived").exists()
    assert not tuple(tmp_path.glob(staging))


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
    budget = TransferBudget(2 * len(data))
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
        assert len(bad_requests) == len(good_requests) == 1
    assert (
        digest((tmp_path / "received" / object_path(identity)).read_bytes()) == identity
    )
    assert control.progress.bytes_received == 2 * len(data)
    assert budget.remaining == 0


@pytest.mark.parametrize("profile", ["", "1.1"])
def test_find_openface_to_private_kit_and_fresh_restore(
    binary, tmp_path, monkeypatch, profile
):
    """Go seed → actual reviewed download → offline recovery without a peer."""
    import uuid

    from test_local_backups import destination
    from test_local_owner import finish, submit

    from foxlight_model_preservation import hub
    from foxlight_model_preservation.local_host import openface_receive
    from foxlight_model_preservation.local_host.owner import LocalOwner
    from foxlight_model_preservation.models import PreservationError
    from foxlight_model_preservation.openface_find import DEFAULT_SOURCE
    from foxlight_model_preservation.signing import canonical_bytes
    from foxlight_model_preservation.transfer import SourcesExhausted

    packed = archive(binary, tmp_path / "source", profile=profile)
    model = packed.entry["manifest"]
    model.update(
        created_at="2026-12-12T00:00:00Z",
        security={"status": "unknown", "has_pickle_files": False},
    )
    selection = OpenFaceSelection(
        repository=model["repo_id"],
        revision=model["revision"],
        infohash_v1=model["infohash_v1"],
        infohash_v2=model["infohash_v2"],
    )
    key = digest(
        canonical_bytes(
            {"source": DEFAULT_SOURCE, "selection": selection.model_dump(mode="json")}
        )
    )
    owner = LocalOwner(tmp_path / "owner")

    def unavailable(*args, **kwargs):
        raise PreservationError("hub_not_found")

    def missing(*args, **kwargs):
        raise SourcesExhausted("none")

    monkeypatch.setattr(hub, "snapshot", unavailable)
    monkeypatch.setattr(owner, "_save_from_mirrors", missing)
    try:
        owner.openface.cache.put(
            key,
            {"entry": json.dumps(packed.entry).encode(), "torrent": packed.swarm.data},
            "2026-12-12T00:00:00Z",
            namespace=digest(DEFAULT_SOURCE.encode()),
        )
        owner.control("openface-source", {"enabled": True})
        owner.control("openface-swarm", {"enabled": True})
        received = []
        with Peer(binary, packed.root.parent, seed=True) as source:
            source.add(packed, seed=True)
            wait_for(
                lambda: (
                    source.call("stats")["completed"]
                    == sum(map(len, packed.contents.values()))
                )
            )

            def local_receiver(*args, **kwargs):
                receiver = SwarmReceiver(
                    *args,
                    **kwargs,
                    settings=SETTINGS,
                    peers=(("127.0.0.1", source.port),),
                    stall_seconds=20,
                )
                assert not receiver.has(
                    "config.json", len(packed.contents["config.json"]), "f" * 64
                )
                received.append(receiver)
                return receiver

            monkeypatch.setattr(openface_receive, "SwarmReceiver", local_receiver)
            plan = owner.control(
                "plan",
                {
                    "kind": "receive",
                    "origin": "openface",
                    "selection_id": selection.key,
                    "expected_source": DEFAULT_SOURCE,
                },
            )
            assert not received
            job = finish(
                owner,
                owner.control(
                    "start",
                    {
                        "plan_id": plan["plan_id"],
                        "operation_id": str(uuid.uuid4()),
                        "confirmed": True,
                        "accept_unconfirmed_origin": True,
                        "accepted_terms": plan["terms"]["accept"] or None,
                    },
                ),
            )
            assert job["state"] == "succeeded", job
            assert job["sources"]["openface_files"] == len(packed.contents)
            assert len(received) == 1 and received[0]._session is None
        target = destination(owner, tmp_path / "backup")
        plan = owner.control(
            "plan",
            {
                "kind": "backup",
                "copy_id": job["copy_id"],
                "destination_id": target["destination_id"],
            },
        )
        backup = finish(owner, submit(owner, plan))
        assert backup["state"] == "succeeded", backup
        kit = Path(backup["output"]).read_bytes()
    finally:
        owner.close()
    fresh = LocalOwner(tmp_path / "fresh")
    try:
        upload = fresh.control("upload-create", {"size_bytes": len(kit)})
        fresh.upload(upload["upload_id"], 0, kit)
        plan = fresh.control(
            "plan", {"kind": "kit_import", "upload_id": upload["upload_id"]}
        )
        imported = finish(fresh, submit(fresh, plan))
        assert imported["state"] == "succeeded", imported
        plan = fresh.control(
            "plan", {"kind": "restore", "copy_id": imported["copy_id"]}
        )
        restored = finish(fresh, submit(fresh, plan))
        assert restored["state"] == "succeeded", restored
        root = fresh.restored_directory(restored["job_id"]) / "members/base"
        for path, content in packed.contents.items():
            assert (root / path).read_bytes() == content
    finally:
        fresh.close()
