# Two-client conformance test

Build the [isolated OpenFace driver](../openface/README.md) first. Use a
separate checkout and environment for Pirate Face 0.4.1. From the preservation
repository root, with the BitTorrent extra installed, run the following using
a fresh scratch directory and the local driver path.

```sh
lab=$(mktemp -d)
git clone --depth 1 --branch v0.4.1 https://github.com/pirateface/pirateface_cli.git "$lab/pf"
test "$(git -C "$lab/pf" rev-parse HEAD)" = 3ecb138ecd766d6b18471d61eaf8f522c7670bcb || exit 1
(cd "$lab/pf" && uv sync --frozen --no-dev --python 3.13)
export SOVEREIGN_OPENFACE_CONFORMANCE=/path/to/openface-conformance
export SOVEREIGN_PIRATEFACE_PYTHON="$lab/pf/.venv/bin/python"
uv run --frozen --extra bittorrent pytest -q tests/test_repository_clients_native.py
```

Only setup downloads development dependencies. The tests use tiny synthetic
files, an ephemeral signing key and literal loopback peers. Neither client
is packaged with the product. Both environment variables are required.

Each client packs the same local tree. The tests check both torrent IDs,
restore a signed PMF capture, then explicitly map only the restored files
into the local sharing session. OpenFace uses its Go engine. Pirate Face
uses its hybrid packer, cached listing check, file selection, piece
priorities, transfer and disk flush in a separate Python process. The driver
supplies a local session, original torrent and peer. It omits online lookup,
secondary per-file swarms, web seed reconnection and status display.
The Pirate Face peer then supplies Q4 to a fresh Sovereign receiver.

The ordinary indexed layout shares one transport. The empty and aligned
file case and the legacy layout require separate torrents. For partial
captures, only Q4, the notice and the configuration should arrive. Pirate
Face can create sparse placeholders for unselected files. The driver checks
zero completed bytes on those files as well as checking the selected data.

This is a transport and storage test. It does not exercise production
discovery, public peers, a packaged app or automatic sharing after restore.
