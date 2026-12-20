# Isolated OpenFace conformance driver

This optional development harness builds the real OpenFace packer and peer
engine at v0.5.0 commit `9f08b54b074d5fda180979219d8cdb173f6b5544`, using Go 1.27.5
and the upstream locked modules (including anacrolix/torrent 1.66.0).
It is not shipped in the Sovereign wheel, Library or app. Building downloads
public development sources; running tests transfers generated synthetic bytes
only. No model weights, public node, gateway, account or GPU is required.

```sh
uv sync --frozen --dev --extra bittorrent
python scripts/build_openface_conformance.py \
  --directory /tmp/openface-build --go /path/to/go \
  --allow-source-download
SOVEREIGN_OPENFACE_CONFORMANCE=/tmp/openface-build/openface-conformance \
  uv run --extra bittorrent pytest -ra tests/test_openface_native.py
```

Use a fresh build directory. On Windows, select the resulting `.exe` and set
the environment variable with your shell's syntax. Without an explicitly
selected binary these tests skip; normal test collection builds nothing and
starts no Go process. `BUILD.json` records the upstream revision, Go version,
module-file digests, helper-source digests and executable digest. The tests
check the selected binary and helper digests. This is local build provenance,
not an upstream signature or a production runtime attestation.

The build adds `main.go` as a new upstream command and `isolated.go` as a
test-only constructor in `pkg/p2p`. These helper files are original project
code under this repository's license. Upstream code remains MIT licensed;
the recipe retains its LICENSE beside the binary. No upstream packing,
selection, file verification, serving or fetching algorithm is replaced.

The constructor binds TCP to literal IPv4 loopback and disables DHT, PEX,
trackers, WebSeeds, WebTorrent, uTP, IPv6 and router mapping. Driver requests
refuse non-loopback peer addresses and torrent routing hints. The mutable
upstream default tracker roster is cleared before engine calls. Because the
packer requires a nonempty tracker list, it receives an inert loopback hint;
the driver then strips only outer routing fields, preserving original raw
info bytes and both torrent identities. Peer-wire encryption is disabled
in this test profile so a loopback relay can alter a real piece block.
These are isolation choices, not production transport settings.

The Python suite uses Core's actual optional libtorrent engine, per-save
receivers and persistent sharing/accounting owner. Lower-level mapping cases
use `share_pirate_face`; the operator-preview cases instead retain a real signed
synthetic Sovereign copy, review exact OpenFace originals, approve its separate
binding and run `FileSharing`. These cover withdrawal with shared and unique
files, preserved Pirate Face authority, corrupted held bytes and removal of
outer routing hints. They do not qualify desktop/managed controls. Full repositories, named
subsets and numbered parts are packed by Go; complete and partial object
mappings are read from immutable synthetic objects. Padding retains native
indices. Data is checked independently by SHA-256 in both directions.

Corruption is injected into actual peer-wire piece messages. Tests distinguish
payload counters from accepted bytes, verify receive-only behavior with a
competing Go reader, cancel after payload arrives, exhaust a cumulative
object allowance before a second route, inject a local ENOSPC refusal, and
stop the persistent owner under load. Ordinary Core HTTP hash recovery is
tested independently against loopback servers. It is not an OpenFace `/ws/`
gateway, redirect, WebSeed, public-network or fresh-app acceptance test.

The mixed-load cases require payload at two independent Go readers of one
repository torrent and one receive-only libtorrent reader of a Sovereign
file torrent. All three request the same synthetic object from one mirror.
The owner allows multiple connections from the same loopback address for
these cases. Both use supplied metainfo and start with prior egress charged.

* The tighter monthly allowance leaves 384 KiB for all three readers combined.
  The test checks the owner's payload against its durable reservation and
  checks both ledger totals through pause and final shutdown.
* The expiry case leaves enough credit for three complete transfers. Once
  every reader receives payload, the test advances only the restart grant's
  clock to its expiry and withholds further controller ticks. The watchdog
  must pause within five seconds with usable credit left. The test checks
  for stable counters after disconnect, unchanged objects and bounded teardown.

Upstream `FetchFileWithTorrent` can remain blocked after its context is
cancelled while waiting for an unavailable piece: it closes the reader but
waits for its copying goroutine. The harness ends the entire owned engine
and requires its process/listener/response thread to stop within five seconds;
repeated EOF tests observe an active temporary fetch first. This does not
qualify upstream per-file cancellation or optional managed Go services.
Sovereign receiving uses its own cancellation path and uploads no payload.

The fallback allowance conservatively charges the selected object's length
for each attempted peer source, including failure. It is not wire billing;
hash-failed blocks, protocol overhead and native payload totals are distinct.
Upload accounting uses the persistent native owner's actual payload totals.
The owner applies its global rate class to LAN peers too, pauses before
spending the final 64 KiB of reserved credit, and retains counters after close.
Budget drainage gets up to 40 seconds while the Go request stays active for
60 seconds. Every observation checks the payload and ledger caps. Native rate
quanta can make the last usable credit slow to drain; the five-second owner
shutdown bound is measured separately after the stop request.
This cooperative watchdog is not a hard wire-level ceiling under arbitrary
process stalls. Simultaneous Sovereign traffic in this harness uses supplied
metainfo; magnet-first metadata/reconnect latency is outside this profile.
No public reachability, all-peer budget bound, installed-app journey or model
qualification claim follows from a synthetic loopback pass.
