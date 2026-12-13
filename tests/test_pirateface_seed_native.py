"""Seeding a Pirate Face torrent from stored objects, over isolated loopback."""

from __future__ import annotations

import hashlib
import os
import threading
import time
from pathlib import Path

import pytest
from test_mirror import cycle, mirror

from foxlight_model_preservation.mirror_native import NativeMirrors, configure
from foxlight_model_preservation.mirror_state import MirrorLedger
from foxlight_model_preservation.models import PreservationError
from foxlight_model_preservation.operations import OperationControl
from foxlight_model_preservation.pirateface_find import SwarmEntry, parse_torrent
from foxlight_model_preservation.pirateface_seed import (
    TORRENTS_DIRECTORY,
    PirateFaceSeeder,
    refresh,
    seeded,
)
from foxlight_model_preservation.storage import object_path
from foxlight_model_preservation.torrent_binding import torrent_engine

pytest.importorskip("libtorrent", reason="optional native BitTorrent extra")

SETTINGS = {
    "listen_interfaces": "127.0.0.1:0",
    "enable_dht": False,
    "enable_lsd": False,
    "enable_upnp": False,
    "enable_natpmp": False,
    "enable_incoming_utp": False,
    "enable_outgoing_utp": False,
    "alert_mask": 0,
}


def _torrent(source: Path, names: list[str], *, hybrid: bool = False):
    engine = torrent_engine()
    files = engine.file_storage()
    for name in names:
        files.add_file(source.name + "/" + name, (source / name).stat().st_size)
    creator = engine.create_torrent(
        files, 16384, 0 if hybrid else engine.create_torrent.v1_only
    )
    engine.set_piece_hashes(creator, str(source.parent), lambda _piece: None)
    data = engine.bencode(creator.generate())
    infohash = str(engine.torrent_info(engine.bdecode(data)).info_hashes().v1)
    return parse_torrent(data, infohash, "test/" + source.name)


def _store(tmp_path: Path, contents: dict[str, bytes]) -> tuple[Path, list[str]]:
    store = tmp_path / "store"
    mapping = []
    for data in contents.values():
        sha256 = hashlib.sha256(data).hexdigest()
        target = store / object_path(sha256)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        target.chmod(0o444)
        mapping.append(sha256)
    return store, mapping


def _repository(tmp_path: Path) -> tuple[Path, dict[str, bytes]]:
    source = tmp_path / "source" / "weights"
    source.mkdir(parents=True)
    contents = {
        "config.json": b'{"model": "test"}',
        "model.safetensors": os.urandom(300_000),
    }
    for name, data in contents.items():
        (source / name).write_bytes(data)
    return source, contents


def _leech(swarm, port: int, destination: Path):
    engine = torrent_engine()
    session = engine.session(SETTINGS)
    handle = session.add_torrent(
        {
            "ti": engine.torrent_info(engine.bdecode(swarm.data)),
            "save_path": str(destination),
            "flags": 0,
        }
    )
    handle.connect_peer(("127.0.0.1", port))
    return session, handle


def _assert_download(path: Path, expected: bytes) -> None:
    """Wait for asynchronous disk writes, then require the exact file digest."""
    # Native progress can reach 100% before the last write is readable,
    # especially on Windows. Avoid rendering a huge binary diff on failure.
    digest = hashlib.sha256(expected).hexdigest()
    deadline = time.monotonic() + 5
    while True:
        actual = (
            hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
        )
        if actual == digest or time.monotonic() >= deadline:
            break
        time.sleep(0.05)
    assert actual == digest, path.name


def test_stored_objects_are_seeded_without_a_copy_or_a_write(tmp_path) -> None:
    source, contents = _repository(tmp_path)
    swarm = _torrent(source, list(contents))
    store, mapping = _store(tmp_path, contents)
    home = tmp_path / "home"
    home.mkdir()
    before = {path: path.stat().st_mtime_ns for path in store.rglob("*")}
    seeder = PirateFaceSeeder(
        swarm,
        store,
        mapping,
        home,
        verified=False,
        upload_rate=10 * 1024**2,
        max_seconds=60,
        stop_after_bytes=sum(map(len, contents.values())),
        settings=SETTINGS,
    )
    checked = threading.Event()
    sent: list[int] = []
    control = OperationControl()
    runner = threading.Thread(
        target=lambda: sent.append(seeder.run(control, verified=checked.set))
    )
    runner.start()
    try:
        assert checked.wait(20)
        session, handle = _leech(swarm, seeder.port, tmp_path / "leech")
        deadline = time.monotonic() + 30
        while not handle.status().is_seeding and time.monotonic() < deadline:
            time.sleep(0.05)
        assert handle.status().is_seeding
        handle.flush_cache()
        for name, data in contents.items():
            _assert_download(tmp_path / "leech" / "weights" / name, data)
        runner.join(30)
        assert sent and sent[0] >= sum(map(len, contents.values()))
    finally:
        control.cancel()
        runner.join(10)
        seeder.close()
    assert list(home.iterdir()) == []
    assert {path: path.stat().st_mtime_ns for path in store.rglob("*")} == before


def test_a_copy_whose_pieces_differ_is_never_seeded(tmp_path) -> None:
    source, contents = _repository(tmp_path)
    swarm = _torrent(source, list(contents))
    changed = dict(contents)
    original = contents["model.safetensors"]
    changed["model.safetensors"] = bytes([original[0] ^ 1]) + original[1:]
    store, mapping = _store(tmp_path, changed)
    home = tmp_path / "home"
    home.mkdir()
    seeder = PirateFaceSeeder(
        swarm,
        store,
        mapping,
        home,
        verified=False,
        upload_rate=1024**2,
        max_seconds=60,
        stop_after_bytes=1,
        settings=SETTINGS,
    )
    try:
        with pytest.raises(PreservationError, match="pirate_face_copy_differs"):
            seeder.run(OperationControl())
    finally:
        seeder.close()
    target = store / object_path(mapping[1])
    assert target.read_bytes() == changed["model.safetensors"]


def test_mirror_looks_up_checks_and_lists_a_matching_torrent(
    tmp_path, capture, monkeypatch
) -> None:
    ledger, _ = mirror(tmp_path, capture)
    cycle(ledger)
    names = ["LICENSE", "model.bin"]
    swarm = _torrent(capture.sources["weights"], names)
    hashes = {
        name: hashlib.sha256(
            (capture.sources["weights"] / name).read_bytes()
        ).hexdigest()
        for name in names
    }
    entry = SwarmEntry(
        repository="test/weights",
        revision=None,
        on_hub=True,
        seeders=1,
        leechers=0,
        infohash=swarm.infohash,
        torrent_path=f"/api/torrents/{swarm.infohash}.torrent",
        hashes=tuple(sorted(hashes.items())),
    )
    lookups = []
    monkeypatch.setattr(
        "foxlight_model_preservation.pirateface_seed.lookup",
        lambda repository, **_kwargs: lookups.append(repository) or entry,
    )
    monkeypatch.setattr(
        "foxlight_model_preservation.pirateface_seed.torrent",
        lambda _entry, **_kwargs: swarm,
    )
    configure(ledger, pirate_face=True, max_active=1, session_seconds=1)
    manager = NativeMirrors(
        MirrorLedger(ledger.path),
        lambda _state: True,
        pirate_face_settings=SETTINGS,
    )
    manifest = capture.identity
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            manager.tick()
            record = ledger.read().pirate_face.get(manifest)
            if record is not None and record.verified:
                break
            time.sleep(0.05)
    finally:
        manager.close()
    record = ledger.read().pirate_face[manifest]
    assert lookups == ["test/weights"]
    assert record.verified and record.error is None and record.sessions >= 1
    assert record.objects == tuple(hashes.values())
    assert [item.infohash for item in seeded(ledger.read(), [manifest])] == [
        swarm.infohash
    ]
    # Nothing but the torrent file was written beside the stored objects.
    assert sorted(
        path.name for path in (ledger.path / TORRENTS_DIRECTORY).iterdir()
    ) == [swarm.infohash + ".torrent"]
    # The next lookup of the same listing keeps the check.
    assert refresh(ledger, manifest, "test/weights").verified


def test_partial_pirate_face_torrent_shares_held_files_without_writing_missing(
    tmp_path,
) -> None:
    """A single-quantization save shares its held files in a multi-file repo torrent."""
    source = tmp_path / "source" / "repo"
    source.mkdir(parents=True)
    q4 = os.urandom(256 * 1024)
    q8 = os.urandom(256 * 1024)
    (source / "model-q4.gguf").write_bytes(q4)
    (source / "model-q8.gguf").write_bytes(q8)
    swarm = _torrent(source, ["model-q4.gguf", "model-q8.gguf"])
    # Store holds ONLY model-q4.gguf (not model-q8.gguf).
    store, mapping_q4 = _store(tmp_path, {"model-q4.gguf": q4})
    partial_mapping: tuple[str | None, ...] = (mapping_q4[0], None)
    home = tmp_path / "home"
    home.mkdir()
    before = {path: path.stat().st_mtime_ns for path in store.rglob("*")}
    seeder = PirateFaceSeeder(
        swarm,
        store,
        partial_mapping,
        home,
        verified=False,
        upload_rate=10 * 1024**2,
        max_seconds=60,
        stop_after_bytes=len(q4),
        settings=SETTINGS,
    )
    checked = threading.Event()
    sent: list[int] = []
    control = OperationControl()
    runner = threading.Thread(
        target=lambda: sent.append(seeder.run(control, verified=checked.set))
    )
    runner.start()
    try:
        assert checked.wait(20)
        engine = torrent_engine()
        dl_dir = tmp_path / "leech"
        dl_dir.mkdir()
        session = engine.session(SETTINGS)
        handle = session.add_torrent(
            {
                "ti": engine.torrent_info(engine.bdecode(swarm.data)),
                "save_path": str(dl_dir),
                "flags": engine.torrent_flags.default_dont_download,
            }
        )
        handle.file_priority(0, 4)
        handle.resume()
        handle.connect_peer(("127.0.0.1", seeder.port))
        deadline = time.monotonic() + 30
        while handle.file_progress()[0] < len(q4) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert handle.file_progress()[0] >= len(q4)
        handle.flush_cache()
        _assert_download(dl_dir / "repo" / "model-q4.gguf", q4)
        session.pause()
        runner.join(30)
        assert sent and sent[0] >= len(q4)
    finally:
        control.cancel()
        runner.join(10)
        seeder.close()
    assert list(home.iterdir()) == []
    assert {path: path.stat().st_mtime_ns for path in store.rglob("*")} == before


@pytest.mark.parametrize("hybrid", [False, True], ids=["v1", "hybrid"])
def test_unified_session_shares_sovereign_files_and_pirate_face_together(
    tmp_path, capture, monkeypatch, hybrid
) -> None:
    """One persistent FileSharer shares Sovereign per-file and Pirate Face torrents."""
    ledger, _ = mirror(tmp_path, capture)
    cycle(ledger)
    names = ["LICENSE", "model.bin"]
    swarm = _torrent(capture.sources["weights"], names, hybrid=hybrid)
    hashes = {
        name: hashlib.sha256(
            (capture.sources["weights"] / name).read_bytes()
        ).hexdigest()
        for name in names
    }
    entry = SwarmEntry(
        repository="test/weights",
        revision=None,
        on_hub=True,
        seeders=1,
        leechers=0,
        infohash=swarm.infohash,
        torrent_path=f"/api/torrents/{swarm.infohash}.torrent",
        hashes=tuple(sorted(hashes.items())),
    )
    monkeypatch.setattr(
        "foxlight_model_preservation.pirateface_seed.lookup",
        lambda _repository, **_kwargs: entry,
    )
    monkeypatch.setattr(
        "foxlight_model_preservation.pirateface_seed.torrent",
        lambda _entry, **_kwargs: swarm,
    )
    configure(ledger, file_torrents=True, pirate_face=True)
    manager = NativeMirrors(
        MirrorLedger(ledger.path),
        lambda _state: True,
        file_settings=SETTINGS,
    )
    manifest = capture.identity
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            manager.tick()
            record = ledger.read().pirate_face.get(manifest)
            status = manager.files.status() if manager.files else {}
            if (
                record is not None
                and record.verified
                and status.get("files", 0) >= 2
                and status.get("pirate_face", 0) == 1
            ):
                break
            time.sleep(0.05)
        assert manager.files is not None
        status = manager.files.status()
        assert status["files"] >= 2
        assert status["pirate_face"] == 1
        assert manager.sessions == {}
        # NativePolicy.upload_rate is preserved on the Pirate Face handle.
        assert manager.files.sharer is not None
        handle, _complete = manager.files.sharer._pirate_face[swarm.infohash]
        assert handle.upload_limit() == 1024**2
        # A peer following the original magnet must find exactly the same
        # swarm, even when Sovereign already shares its own file torrents.
        original = torrent_engine().torrent_info(swarm.data).info_hashes()
        active = handle.info_hashes()
        assert str(active.v1) == str(original.v1) == swarm.infohash
        if hybrid:
            assert original.has_v2()
            assert str(active.v2) == str(original.v2)
        assert handle.status().total_payload_download == 0
        # Live upload_rate updates apply to active Pirate Face handles on tick.
        configure(ledger, file_torrents=True, pirate_face=True, upload_rate=256 * 1024)
        manager.tick()
        assert handle.upload_limit() == 256 * 1024
    finally:
        manager.close()


@pytest.mark.parametrize("hybrid", [False, True], ids=["unaligned-v1", "hybrid"])
def test_revoking_copy_drops_its_objects_from_active_pirate_face_mapping(
    tmp_path, capture, monkeypatch, hybrid
) -> None:
    """Reconciliation filters Pirate Face mappings to allowed copies' objects."""
    from foxlight_model_preservation.pirateface_seed import record_seed

    ledger, _ = mirror(tmp_path, capture)
    cycle(ledger)
    # Build a 3-file torrent where the third file is NOT owned by capture.
    extra = capture.sources["weights"] / "blocked-extra.bin"
    extra.write_bytes(b"blocked-copy-bytes" * 4096)
    extra_sha = hashlib.sha256(extra.read_bytes()).hexdigest()
    # Place the extra object in the store as if another (now-blocked) copy owned it.
    extra_stored = ledger.path / "store" / object_path(extra_sha)
    extra_stored.parent.mkdir(parents=True, exist_ok=True)
    extra_stored.write_bytes(extra.read_bytes())

    # The two allowed files together are smaller than a 16 KiB piece.
    # In v1, every piece overlaps the blocked file. Hybrid padding lets
    # libtorrent verify the two allowed files independently.
    names = ["LICENSE", "model.bin", "blocked-extra.bin"]
    swarm = _torrent(capture.sources["weights"], names, hybrid=hybrid)
    hashes = {
        name: hashlib.sha256(
            (capture.sources["weights"] / name).read_bytes()
        ).hexdigest()
        for name in names
    }
    entry = SwarmEntry(
        repository="test/weights",
        revision=None,
        on_hub=True,
        seeders=1,
        leechers=0,
        infohash=swarm.infohash,
        torrent_path=f"/api/torrents/{swarm.infohash}.torrent",
        hashes=tuple(sorted(hashes.items())),
    )
    monkeypatch.setattr(
        "foxlight_model_preservation.pirateface_seed.lookup",
        lambda _repository, **_kwargs: entry,
    )
    monkeypatch.setattr(
        "foxlight_model_preservation.pirateface_seed.torrent",
        lambda _entry, **_kwargs: swarm,
    )
    configure(ledger, file_torrents=False, pirate_face=True)
    manifest = capture.identity
    record = refresh(ledger, manifest, "test/weights")
    # Hybrid torrents can reorder files and insert alignment padding.
    assert record.objects == tuple(
        None if file.path == extra.name else hashes[file.path] for file in swarm.files
    )

    # Even if a stale persisted record included the unowned/blocked object,
    # active reconciliation must filter it out before sharing.
    record_seed(
        ledger,
        manifest,
        objects=tuple(hashes[file.path] for file in swarm.files),
    )
    manager = NativeMirrors(
        MirrorLedger(ledger.path),
        lambda _state: True,
        file_settings=SETTINGS,
    )
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            manager.tick()
            outcome = ledger.read().pirate_face[manifest]
            if outcome.verified or outcome.error is not None:
                break
            time.sleep(0.05)
        assert manager.files is not None
        sharer = manager.files.sharer
        assert sharer is not None
        # Check the settled result, not a transient handle during piece checks.
        if not hybrid:
            assert outcome.error == "pirate_face_copy_differs"
            assert swarm.infohash not in sharer.pirate_face_shared()
            return
        assert outcome.verified and outcome.error is None
        # Reconcile between controller ticks too: a stale record's unowned
        # object must not make the watchdog stop this valid filtered mapping.
        manager.files.spend(sharer)
        active = sharer._pirate_face_mappings[swarm.infohash]
        assert active == tuple(
            (
                file.index,
                str((ledger.path / "store" / object_path(hashes[file.path])).resolve()),
            )
            for file in swarm.files
            if file.path != extra.name
        )
        assert len(active) == 2
    finally:
        manager.close()
