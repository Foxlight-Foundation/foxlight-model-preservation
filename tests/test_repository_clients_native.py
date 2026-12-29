"""Optional signed PMF restore and cross-client qualification on loopback."""

import json
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from openface_lab import (
    MODEL_REVISION,
    REPOSITORY,
    SETTINGS,
    Peer,
    archive,
    check_build,
    digest,
    selected_binary,
    wait_for,
)
from test_pmf import new_trust

from foxlight_model_preservation.models import FileIdentity, Intake
from foxlight_model_preservation.operations import OperationControl
from foxlight_model_preservation.pirateface_find import parse_torrent
from foxlight_model_preservation.pmf import pack_pmf, restore_pmf
from foxlight_model_preservation.pmf_models import (
    PMF_VERSION,
    PMFManifest,
    PMFMember,
    PMFOrigin,
)
from foxlight_model_preservation.repository_torrent import read_repository_torrent
from foxlight_model_preservation.sovereign_torrents import FileSharer
from foxlight_model_preservation.swarm import SwarmReceiver

PF_DRIVER = Path(__file__).parent / "native/pirateface/client.py"


def _pf(python, home, action, **request):
    return subprocess.check_output(  # noqa: S603 - opt-in local test interpreter
        [python, "-I", str(PF_DRIVER)],
        cwd=home,
        input=json.dumps({"action": action, **request}).encode(),
        timeout=60,
        env={**os.environ, "HOME": str(home), "USERPROFILE": str(home)},
    )


def _round_trip(python, home, port, selection, swarm):
    (home / "receive.torrent").write_bytes(swarm.data)
    with ThreadPoolExecutor(max_workers=1) as pool:
        client = pool.submit(
            _pf, python, home, "receive", port=port, paths=list(selection)
        )
        try:
            ready = home / "peer.ready"
            wait_for(lambda: ready.exists() or client.done())
            if client.done():
                client.result()
            receiver = SwarmReceiver(
                swarm,
                home / "return-staging",
                peers=(("127.0.0.1", int(ready.read_text())),),
                settings=SETTINGS,
                stall_seconds=12,
            )
            try:
                target = home / "returned.gguf"
                data = selection["q4.gguf"]
                receiver.fetch(
                    "q4.gguf",
                    digest(data),
                    target,
                    OperationControl(),
                    deadline=time.monotonic() + 20,
                )
                assert target.read_bytes() == data
                status = receiver._handle.status()
                assert status.total_payload_download > 0
                assert status.total_payload_upload == 0
            finally:
                receiver.close()
        finally:
            (home / "peer.done").touch()
        client.result()


def _restore(home, selection):
    # A new fixture-only key for each round trip. No sharing session exists yet.
    key = Ed25519PrivateKey.generate()
    source = home / "source"
    for name, data in selection.items():
        target = source / name
        target.parent.mkdir(exist_ok=True, parents=True)
        target.write_bytes(data)
    member = PMFMember(
        member_id="weights",
        role="primary",
        format="synthetic",
        origin=PMFOrigin(
            repository=REPOSITORY, revision=MODEL_REVISION, revision_scheme="git"
        ),
        intake=Intake(
            audience="public",
            license_id="test-only",
            terms_reference="LICENSE",
            decision="synthetic fixture on loopback",
            notice_paths=("LICENSE",),
        ),
        files=tuple(
            FileIdentity(path=k, size=len(v), sha256=digest(v))
            for k, v in sorted(selection.items())
        ),
    )
    manifest = PMFManifest(
        schema_version=PMF_VERSION,
        name="Synthetic selection",
        root_member="weights",
        members=(member,),
    )
    store = home / "pmf"
    identity = pack_pmf(manifest, {"weights": source}, {}, store, (key,))
    dest = home / "restored"
    assert restore_pmf(store, identity, new_trust(key), dest) == manifest
    root = dest / "members/weights"
    for name, data in selection.items():
        assert (root / name).read_bytes() == data
    return root


@pytest.mark.parametrize("partial", [True, False])
@pytest.mark.parametrize("layout", ["common", "boundary", "legacy"])
def test_signed_selection_with_both_upstream_clients(tmp_path, layout, partial):
    binary = selected_binary()
    python = os.environ.get("SOVEREIGN_PIRATEFACE_PYTHON")
    if not binary or not python:
        pytest.skip("select both isolated upstream conformance clients")
    check_build(binary)
    contents = {
        "LICENSE": b"synthetic loopback fixture\n",
        "model/config.json": b"{}",
        "model.txt": b"synthetic",
        "q4.gguf": b"GGUF" + b"a" * 320001,
        "q8.gguf": b"GGUF" + b"b" * 640003,
    }
    if layout == "boundary":
        contents.update({"A.bin": b"x" * 262144, "B.empty": b""})
    packed = archive(
        binary,
        tmp_path / "original",
        files=contents,
        profile="1.0" if layout == "legacy" else "1.1",
    )
    pf_ids = json.loads(
        _pf(python, tmp_path, "pack", root=str(packed.root), paths=list(contents))
    )
    pf_raw = (tmp_path / "pirateface.torrent").read_bytes()
    pf_info = read_repository_torrent(pf_raw)
    assert pf_ids == [pf_info.v1, pf_info.v2]
    pf_swarm = parse_torrent(pf_raw, pf_info.v1, REPOSITORY)
    original = read_repository_torrent(packed.swarm.data)
    assert (original.v1 == pf_info.v1) == (layout == "common")
    assert (original.v2 == pf_info.v2) == (layout == "common")
    selection = (
        {k: contents[k] for k in ("LICENSE", "model/config.json", "q4.gguf")}
        if partial
        else contents
    )
    root = _restore(tmp_path, selection)
    if partial:
        assert not (root / "q8.gguf").exists()
    # Explicit test-only permission for the two original torrents. Use one
    # handle only if the files, transport and info identities actually match.
    sharer = FileSharer(tmp_path / "sharing", open_router=False, settings=SETTINGS)
    try:
        for provider, swarm in (
            ("openface", packed.swarm),
            ("pirateface", pf_swarm),
        ):
            mapping = [
                (f.index, root / f.path) for f in swarm.files if f.path in selection
            ]
            sharer.share_repository(
                swarm.infohash,
                swarm.data,
                mapping,
                complete=not partial,
                verified=False,
                providers=frozenset({provider}),
            )
            wait_for(lambda key=swarm.infohash: sharer.pirate_face_check(key)[1])
            handle, complete = sharer._pirate_face[swarm.infohash]
            assert complete == (not partial)
            assert handle.status().is_seeding == (not partial)
            for f in swarm.files:
                assert handle.file_progress()[f.index] == len(
                    selection.get(f.path, b"")
                )
        assert len(sharer._pirate_face) == (1 if layout == "common" else 2)
        with Peer(binary, tmp_path / "go") as peer:
            peer.add(packed)
            peer.call("connect", peer=f"127.0.0.1:{sharer.port()}")
            for name, data in selection.items():
                target = tmp_path / "go-output" / name
                peer.result(peer.fetch(packed, name, target), seconds=35)
                assert target.read_bytes() == data
            assert peer.call("stats")["read"] > 0
        _round_trip(python, tmp_path, sharer.port(), selection, pf_swarm)
        received = tmp_path / "received" / packed.name
        for name, data in selection.items():
            assert (received / name).read_bytes() == data
            assert (root / name).read_bytes() == data
        if partial:
            # Pirate Face enables all files before prioritizing pieces.
            # libtorrent can create sparse placeholders for unselected files.
            # The client also checks zero completed bytes at piece granularity.
            for name in contents.keys() - selection.keys():
                skipped = received / name
                assert not skipped.exists() or not any(skipped.read_bytes())
            assert not (tmp_path / "go-output/q8.gguf").exists()
        for handle, _ in sharer._pirate_face.values():
            assert handle.status().total_payload_download == 0
            assert handle.status().total_payload_upload > 0
    finally:
        sharer.close()
