"""Opt-in Pirate Face 0.4.1 process for tiny, isolated conformance fixtures."""

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from importlib.metadata import version
from pathlib import Path
from unittest.mock import patch

import libtorrent as lt
from pirateface.client import alerts, torrent
from pirateface.client.files import _relative, real_files
from pirateface.client.torrent import handle as lifecycle
from pirateface.client.torrent.session import _alert_mask
from pirateface.seed.hybrid import build


def _pack(request):
    raw, v1, v2 = build(
        request["root"], ["http://127.0.0.1:1/disabled"], request["paths"]
    )
    # Strip routing hints before either peer sees the torrent.
    meta = lt.bdecode(raw)
    meta.pop(b"announce")
    meta.pop(b"announce-list")
    Path("pirateface.torrent").write_bytes(lt.bencode(meta))
    print(json.dumps([v1, v2]))


def _receive(request):
    raw = Path("receive.torrent").read_bytes()
    meta = lt.bdecode(raw)
    if not set(meta) <= {b"info", b"piece layers"}:
        raise ValueError("unexpected transport hints")
    info = lt.torrent_info(raw)
    if info.total_size() > 16 * 1024**2 or info.num_files() > 32:
        raise ValueError("only small fixtures are allowed")
    settings = {
        "listen_interfaces": "127.0.0.1:0",
        "outgoing_interfaces": "127.0.0.1",
        "enable_dht": False,
        "enable_lsd": False,
        "enable_upnp": False,
        "enable_natpmp": False,
        "enable_incoming_utp": False,
        "enable_outgoing_utp": False,
        "max_pex_peers": 0,
        "alert_mask": _alert_mask(False),
    }
    session = lt.session(settings)
    alerts.start_pump(session, False)
    try:
        flags = lt.torrent_flags
        params = lt.add_torrent_params()
        params.ti = info
        params.save_path = str(Path.cwd() / "received")
        params.flags = (
            flags.default_dont_download
            | flags.disable_pex
            | flags.disable_dht
            | flags.disable_lsd
        )
        repo = "example/synthetic"
        magnet = f"magnet:?xt=urn:btih:{info.info_hashes().v1}"
        # Use the local torrent as a cached listing. Keep Pirate Face's own
        # listing checks, piece selection, wait and disk flush behavior.
        with (
            patch.object(lifecycle, "_get_session", return_value=session),
            patch.object(
                lifecycle,
                "_torrent_params",
                return_value=(params, Path("receive.torrent")),
            ),
            patch.object(lifecycle, "_show_status"),
            patch.object(
                torrent,
                "_revive_if_finished",
                side_effect=lambda _, h, *args, **kwargs: h,
            ),
            patch.object(torrent.per_file, "fetch", return_value=False),
        ):
            handle = lifecycle._handle(repo, magnet=magnet)
            handle.resume()
            with ThreadPoolExecutor(max_workers=8) as pool:
                tasks = [
                    pool.submit(
                        torrent.fetch_file, repo, path, stall_timeout=12, magnet=magnet
                    )
                    for path in request["paths"]
                ]
                handle.connect_peer(("127.0.0.1", request["port"]))
                for task in tasks:
                    task.result()
            progress = handle.file_progress(lt.torrent_handle.piece_granularity)
            for i in real_files(info.files()):
                expected = (
                    info.files().file_size(i)
                    if _relative(info, i) in request["paths"]
                    else 0
                )
                assert progress[i] == expected
            assert handle.status().total_payload_download > 0
            # Keep this exact handle alive for a return transfer on loopback.
            # An atomic readiness marker avoids a partial port number.
            Path("peer.tmp").write_text(str(session.listen_port()))
            Path("peer.tmp").rename("peer.ready")
            deadline = time.monotonic() + 30
            while not Path("peer.done").exists():
                if time.monotonic() >= deadline:
                    raise TimeoutError("Sovereign did not finish the return transfer")
                time.sleep(0.05)
            assert handle.status().total_payload_upload > 0
    finally:
        session.pause()
        alerts.stop_pump()


if __name__ == "__main__":
    if version("pirateface") != "0.4.1":
        raise RuntimeError("expected Pirate Face 0.4.1")
    task = json.load(sys.stdin)
    {"pack": _pack, "receive": _receive}[task["action"]](task)
