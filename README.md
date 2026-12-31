# Foxlight model preservation

Keep a model available from storage you control. Package complete model
files into a signed bundle, download from interchangeable mirrors, and restore
without a model hub, Foxlight account, GPU or Skulk cluster.

The Apache-2.0 reference core provides Ed25519-signed bundles, a standalone
verifier/downloader, signed portable catalogs, and opt-in read-only mirrors.
Model bytes are addressed by SHA-256. Locations can change without changing the
model's identity or granting a mirror the power to replace it.

A separately chosen [persistent mirror](docs/persistent-mirrors.md) can follow
authenticated sources or retain an exact public copy you already have, then serve
verified models under explicit model/terms policy. Choose HTTP independently of
[persistent IPFS/BitTorrent sessions](docs/persistent-peers.md). Restart consent
is separate, budgets are durable and deletion stays with the operator. Skulk is
optional.

## Use Sovereign

The Sovereign app helps you find a model, keep your own complete copy and recover
its files, companions and signed provenance if the original host disappears.
No Skulk, hosted account, GPU or manual Python setup is required by the native app.

New here? Follow [your first model with Sovereign](docs/getting-started.md):
install, find, preserve, send a kit and recover on another computer.

- **Mac (Apple silicon):** [download Sovereign 1.1.10 build 44](https://github.com/Foxlight-Foundation/foxlight-model-preservation/releases/tag/sovereign-macos-v1.1.10-build44),
  open the DMG and drag **Sovereign** to **Applications**. The app requires
  macOS 13 or later. For Pirate Face swarm downloads and BitTorrent sharing,
  use macOS 14 or later.
  [Verification and installation](docs/macos-distribution.md).
- **Windows 11 (x64):** [download Sovereign 1.1.10 build 23](https://github.com/Foxlight-Foundation/foxlight-model-preservation/releases/tag/sovereign-windows-v1.1.10-build23),
  open the MSI and start **Sovereign** from the Start menu. It installs for
  your account only and is signed by FoxlightAI Inc.
  [Verification and installation](docs/windows-distribution.md).
- **Linux / APT (amd64 or arm64):** [graphical setup](docs/linux-distribution.md#graphical-setup-recommended) detects your processor and configures signed app updates. Guided terminal setup, manual apt and verified Debian packages are also available.
  Ubuntu 24.04 is the tested baseline. Check the [desktop requirements](docs/linux-distribution.md#requirements-and-tested-systems), including AppArmor 4 and WebKitGTK 4.1, on other APT systems.
  Then open **Sovereign** from your applications menu.

In a new Library, choose **Use all sources** for broad discovery or
**Choose sources** to pick them individually. Earlier versions show
**Browse public models**. Use **Open a recovery kit**
to recover a copy you already have. **Library** keeps your saved copies searchable.
**Settings → Storage → Backup folders** remembers backup drives; **Sharing**
offers a one-hour public copy with a one-file recipient handoff, and the standing
**Help keep models available** choice. Downloading a model does not turn on
sharing. If you opt in, opening the app resumes sharing during the one-year
consent period, including any public announcements or port mapping you
approved. Sharing all eligible models can include future saves. Find also
searches Hugging Face unless you turn it off. Review
[what becomes public and how to turn it off](docs/getting-started.md#what-becomes-public-and-how-to-turn-it-off).

### Working with Pirate Face

[Pirate Face](https://pirateface.co/) publishes model torrents. Sovereign
can contribute matching files to the original swarm so people using the
same magnet can help one another across clients. It checks the pieces
against the torrent before offering them. A model name alone cannot establish
a match.

Pirate Face search, swarm downloads, rescue requests and public sharing are
separate choices. Search sends your query to Pirate Face. A swarm download
sends no model data to peers, but peers can see your IP address. Inside
the sharing review, **Also share on Pirate Face** is selected by default
when BitTorrent is available. You can clear it before consenting.

A matching hash confirms file integrity against the selected record. A
capture signature identifies the key that signed the copy. Neither proves
who trained the model or whether it is safe to run. Check the model's
licence before redistributing it.

The [independent Library](docs/sovereign-desktop.md) also supports signed catalog
browsing, independent source following and offline search. The public Library
1.1.10 installation archive includes Core 1.1.2 and the independent interface.
For the independent interface, authenticate and extract the
[Library 1.1.10 archive](https://github.com/Foxlight-Foundation/foxlight-model-preservation/releases/tag/library-v1.1.10),
then select its desktop profile:

```sh
python3 install.py --directory "$HOME/sovereign-desktop" \
  --requirements requirements-desktop.lock
"$HOME/sovereign-desktop/bin/foxlight-sovereign"
```

This Python installation path needs Python 3.13+ and uv. Follow the
[verification and offline installation guide](docs/installation.md) before
executing the helper. The 1.1.10 desktop profile offers first-launch choices for **Browse public models**,
**Open a recovery kit** and **Open a sharing file**, with reusable **Getting started** help.
**Share** separates a kit to send from public-mirror review; **Recovery instructions**
provides the saved copy’s public verification identifiers for separate comparison. No Skulk or managed SDK is required.

## Post-quantum signatures

Sovereign is adding ML-DSA-65 post-quantum signatures beside Ed25519. Our
target is to finish by mid-February 2027; each release ships when its testing
passes.

- **Users:** update Sovereign and your offline recovery tools as new versions
  become available. Older versions can still read existing copies, but may
  reject copies with the new signatures. We plan to let Sovereign add a
  post-quantum signature to eligible copies you saved locally after you unlock
  your local signing key. Model files and original publisher signatures stay
  as they are; only a publisher can update its own signature.
- **Implementers:** [RFC-002 Draft 0.2 section 4](https://docs.foxlight.ai/rfcs/portable-model-format/)
  proposes hybrid signatures and trust profiles. Deploy a compatible reader
  before you enable dual signing, and test it against the 17 cases linked from
  section 11.

Read [what changes and when](https://foxlight.ai/security/post-quantum/) and the
[developer guide](https://developers.foxlight.ai/post-quantum/).

## Sovereign releases

- **Sovereign 1.1.10** for Mac (build 44), Windows (build 23) and Linux
  (revision 30) includes Library 1.1.10 and Core 1.1.2. The graphical and
  terminal Ubuntu installers both install revision 30. Sovereign can now
  verify newer OpenFace archives with nested folders and larger pieces.
  Upgrading keeps your saved copies.
- **[Sovereign in Skulk](docs/sovereign-in-skulk.md)** is available separately
  as capability 1.1.10. For the same OpenFace fix in Skulk, update the
  host to Skulk 2.6.1 as well.

- **Library 1.1.10** includes Core 1.1.2 in its independent desktop profile.
- **Library 0.38.1** includes Core 0.41.1 in its independent desktop profile.
  It keeps Pirate Face file lists complete when torrents include padding,
  reuses connected peers across files and explains what sharing exposes.
- **Standalone 0.41.0** includes persistent HTTP/IPFS/BitTorrent mirrors,
  offline local-copy intake, portable handoffs, signed source following,
  retained-copy inspection/recovery-kit export, offline completion recovery,
  PirateFace lookup/intake and
  the separately opted-in I2P pilots.
- **Standalone 0.41.0 / Library 0.37.0** add instant paste-anything intake and
  zero-copy local runtime discovery/adoption, explicit **Use this model**
  runtime handoffs (Skulk first, then Ollama, llama.cpp, LM Studio, MLX, or a
  plain folder), deterministic IPFS CAR v1 export, opt-in **Also mirror to
  Hugging Face** with provenance cards, decentralized signed collections with
  disk-budget planning, portable offline USB drive kits with
  `verify_offline.py`, and tracked background Activity export jobs (carried by
  Mac build 26, Windows build 4 and Linux revision 21). They publish
  `ghcr.io/foxlight-foundation/sovereign-mirror:0.41.0`.
- **Standalone 0.40.0 / Library 0.36.0** add system tray / menu bar parity on
  Windows and Linux alongside macOS, optional **Start Sovereign when I sign in**,
  explicit **Settings → Updates** checking, native folder pickers across all
  three desktops, active-download quit protection, and desktop/backend/UI
  stability polish (carried by Mac build 25, Windows build 3 and Linux
  revision 20). They publish `ghcr.io/foxlight-foundation/sovereign-mirror:0.40.0`.
- **Standalone 0.39.0 / Library 0.35.0** turn on **Also share on Pirate Face**
  by default inside desktop sharing consent (with partial-repository sharing
  inside one persistent BitTorrent session), streamline **Help keep models
  available** setup, add direct URL paste in Find, **Library → Add from
  folder**, copy-on-write restores with runner hints, and a macOS menu bar
  status item (carried by Mac build 24, Windows build 2 and Linux revision 19).
  They publish `ghcr.io/foxlight-foundation/sovereign-mirror:0.39.0`.
- **Standalone 0.38.1 / Library 0.34.1** run the Library on Windows, carried
  by the first Windows app (Sovereign for Windows 0.1.0 build 1), and a mirror
  asked for a file it is withdrawing answers 404 instead of closing the
  connection. They publish
  `ghcr.io/foxlight-foundation/sovereign-mirror:0.38.1`.
- **Standalone 0.38.0 / Library 0.34.0** run the core on Windows too (there
  is no Windows app yet). Server mirrors announce on Nostr and share over
  BitTorrent, including Pirate Face, by default, and warn plainly when no
  monthly upload cap is set. The desktop switch is now **Also share on Pirate
  Face**, and Find counts the computers sharing a Pirate Face torrent. They
  publish `ghcr.io/foxlight-foundation/sovereign-mirror:0.38.0`.
- **Standalone 0.37.1 / Library 0.33.1** say plainly that sharing over
  BitTorrent lists the shared models on the public BitTorrent DHT, and Find's
  search line names the sources that need the internet. They publish
  `ghcr.io/foxlight-foundation/sovereign-mirror:0.37.1`.
- **Standalone 0.37.0 / Library 0.33.0** share model files over BitTorrent
  once sharing is turned on: one swarm per file, an optional router port
  mapping, and a signed listing other computers find through the BitTorrent
  DHT and Nostr even without a reachable address. With swarm downloads on,
  Find lists and saves models those computers keep. After a save, the app
  asks once whether to help keep that model available, and it no longer
  briefly reports it isn't responding while a slow drive is busy. They
  publish `ghcr.io/foxlight-foundation/sovereign-mirror:0.37.0`.
- **Standalone 0.36.0 / Library 0.32.0** save a model with one copy of disk
  space instead of three (downloads move into the Library, and mirror and swarm
  fallbacks keep to it) and carry a UX pass: the app's own dropdowns, switches
  and loading spinners, in-app third-party notices and spacing fixes. They
  publish `ghcr.io/foxlight-foundation/sovereign-mirror:0.36.0`.
- **Standalone 0.35.0 / Library 0.31.0** show each stage of a save in
  Activity (download, check and sign, store, final check) as a ring with its
  percentage, keep a save from freezing when a library drive stops answering,
  and let mirrors also seed matching Pirate Face torrents from the files they
  share (opt-in, after a full piece check). They publish
  `ghcr.io/foxlight-foundation/sovereign-mirror:0.35.0`.
- **Standalone 0.34.1 / Library 0.30.1** keep large Hugging Face downloads
  resuming while they make progress (and across saves), stop keeping a second
  copy of each saved model, and add removing Activity entries and saved models,
  a Settings area and download progress with time left. They publish
  `ghcr.io/foxlight-foundation/sovereign-mirror:0.34.1`.
- **Standalone 0.34.0 / Library 0.30.0** keep model copies on any connected
  drive, NAS or folder (existing copies move with read-back verification; an
  unplugged drive pauses saving instead of filling the system drive) and search
  Pirate Face from Find, keeping models Hugging Face removed from its swarm
  (download-only, after an opt-in, each file checked against the hash Pirate
  Face recorded). They publish `ghcr.io/foxlight-foundation/sovereign-mirror:0.34.0`.
- **Standalone 0.33.0 / Library 0.29.0** find models community mirrors keep:
  mirrors publish a signed list of their copies, Find searches those lists on
  the device ("Kept by N mirrors"), and a copy is saved by its exact identity
  with its origin checked against Hugging Face, so models stay findable and
  savable after their original host removes them. They publish
  `ghcr.io/foxlight-foundation/sovereign-mirror:0.33.0`.
- **Standalone 0.32.0 / Library 0.28.0** search Hugging Face from Find (a
  one-time choice, because search words go to huggingface.co), so any public
  model can be kept: it is pinned to an exact version, every file is checked
  against its fingerprint, its licence is recorded, and community mirrors can
  supply the same files. Registry listings without their own file list become
  savable, and an optional Hugging Face token (kept in the OS keychain, sent only
  to huggingface.co) gives faster and gated downloads. They publish
  `ghcr.io/foxlight-foundation/sovereign-mirror:0.32.0`.
- **Standalone 0.31.0 / Library 0.27.0** fall back to community mirrors when
  saving from Find: Hugging Face is still tried first, and if it can't provide a
  file, Sovereign fetches the same file by its signed hash from the starter mirror
  and other mirrors it knows, verified before it is kept. Mirrors publish signed
  coverage of the files they hold, Hugging Face downloads resume after a dropped
  connection, each save records its sources, and cloud bucket uploads survive
  slow or flaky connections. They publish
  `ghcr.io/foxlight-foundation/sovereign-mirror:0.31.0`.
- **Standalone 0.30.0 / Library 0.26.0** add the starter collection and a
  starter mirror fallback (`https://starter.foxlight.ai`), plainer first-time
  wording with one confirmation to keep a copy, and model licences from the
  registry's signed licence file, recorded with each saved copy so mirrors can
  decide what to share offline. They publish
  `ghcr.io/foxlight-foundation/sovereign-mirror:0.30.0`.
- **Standalone 0.29.0 / Library 0.25.0** make catalog withdrawal advisory (a
  catalog dropping a model never stops a mirror's verified copy; takedown stays
  with each operator), add licence families on by default with opt-in upload
  caps and licence acceptance where needed, bring Skulk users the one-switch
  sharing flow, add Hetzner Object Storage, and publish
  `ghcr.io/foxlight-foundation/sovereign-mirror:0.29.0`.
- **Standalone 0.28.1** adds the signed headless mirror container image,
  `ghcr.io/foxlight-foundation/sovereign-mirror:0.28.1` (linux/amd64 and arm64,
  with build provenance), and a 180-day default restart grant for headless mirrors.
- **Standalone 0.28.0 / Library 0.24.0** make hosting and finding mirrors
  easy: downloads also try mirrors found through discovery; the desktop
  mirror can keep a copy in the owner's own cloud bucket (Cloudflare R2,
  Backblaze B2, Amazon S3, Wasabi or any S3-compatible service), so even a
  computer behind a router is discoverable; setup takes a public address and
  explains the DHT and Nostr choices; the desktop profile bundles the
  BitTorrent DHT binding; and `mirror quickstart` with a container and Caddy
  sets up a headless HTTPS mirror in one command.
- **Standalone 0.27.0 / Library 0.23.0** add the community mirror network:
  PMF archives travel natively, public copies share one identity per model and
  terms, the desktop app's **Help keep models available** mirror shares every
  eligible backup under one standing consent, and mirrors find each other
  through signed cards, gossip, the BitTorrent DHT and Nostr relays.
- **Library 0.22.0** added independent source review/update/search and separate
  capture-key acceptance to Find/Library/Activity through
  its `requirements-desktop.lock` installation profile. The default profile keeps
  the local interface through its separately pinned compatible Skulk Core. That
  Core-backed mode includes PMF preservation/recovery, one-file sharing,
  peer setup/receiving, persistent mirror controls and explicit I2P
  source/receiving controls. Installing the Library does not set up Skulk Core
  or start model transfers or sharing. Retained recovery-kit preparation, native download
  and explicit earlier-kit cleanup work from Library/Guided. Pending copies
  also offer a durable offline local-byte check before kit preparation, without
  receiving, sharing or new trust.
- The desktop apps and Ubuntu setup tools are stable releases. The standalone
  Python packages retain their own pre-release tags. The v1 preservation format
  keeps its compatibility commitment. PMF remains a separately versioned draft.
  Persistent mirrors serve public v1 bundles and public PMF archives natively.

Ordinary IPFS/BitTorrent participation is not anonymous. The
[I2P HTTP](docs/i2p-http.md) pilot is receive-only at the application level and
uses a separately operated local proxy with no direct fallback. The distinct
[I2PSnark recovery-kit pilot](docs/i2p.md) can upload pieces while receiving and
requires explicit sharing consent. Neither pilot establishes anonymity or
censorship resistance for at-risk users.

## Install

For the Sovereign app, [download the desktop installer](https://sovereign.foxlight.ai/download/).
To use Sovereign inside Skulk, [install the capability](docs/sovereign-in-skulk.md).

For the standalone Python command-line tools, use Python 3.11 or later on
Linux or an Apple silicon Mac. Download the
[Core 1.1.1 installation archive](https://github.com/Foxlight-Foundation/foxlight-model-preservation/releases/tag/v1.1.1)
and its detached attestation bundle. [Verify the archive](docs/installation.md)
before extracting it, then install into a new directory:

```sh
python3 install.py --directory "$HOME/sovereign-1.1.1"
"$HOME/sovereign-1.1.1/bin/model-preserve" --help
```

The archive contains the exact package wheel, source, hash-locked dependencies
and source revision. Installation starts no service and grants no model trust.
[Offline installation](docs/installation.md#retain-a-wheelhouse-and-install-offline)
uses retained dependency wheels with no index/cache fallback. No package has
been published to PyPI. Source development installation remains available:

```sh
git clone https://github.com/Foxlight-Foundation/foxlight-model-preservation.git
cd foxlight-model-preservation
uv sync --locked --no-dev
uv run model-preserve --help
```

## Verify a release

[Releases](https://github.com/Foxlight-Foundation/foxlight-model-preservation/releases)
after `v0.6.0` and `library-v0.6.0` are built from their tag and attested by the
[release workflow](.github/workflows/release.yml); earlier ones have checksums only.
With the files and `SHA256SUMS` in one directory:

```sh
sha256sum -c SHA256SUMS
gh attestation verify FILE --repo Foxlight-Foundation/foxlight-model-preservation \
  --signer-workflow Foxlight-Foundation/foxlight-model-preservation/.github/workflows/release.yml \
  --source-ref refs/tags/TAG
```

A pass binds the file to this repository's release workflow at that tag, not to a
maintainer's offline key. PyPI publishing is not enabled yet. [Verifying a release](docs/releases.md)
covers what each check proves, offline evidence and installing a verified wheel.

## Learn the system

| I want to… | Guide |
| --- | --- |
| Try a complete example without downloading a model | [Synthetic walkthrough](docs/quickstart.md) |
| Understand identity, signatures, files and mirrors | [How it works](docs/how-it-works.md) |
| Embed the current library in an application | [Python API and runtime boundary](docs/python-api.md) |
| Plan, observe, cancel or resume bounded worker operations | [Worker controls](docs/jobs.md) |
| Keep a store healthy and recover from failures | [Operations](docs/operations.md) |
| Host a copy for others | [Mirror guide](docs/mirrors.md) |
| Follow sources, search offline and fetch an exact model | [Standalone discovery](docs/discovery.md) |
| Find source updates and model providers without a central service | [Optional IPFS/IPNS peer discovery](docs/peer-discovery.md) |
| Compare a local OpenFace model entry and torrent (source preview) | [Offline OpenFace inspection](docs/openface.md) |
| Look up a PirateFace candidate and verify an existing repository download | [Standalone PirateFace interoperability](docs/pirateface.md) |
| Pilot an explicitly opted-in I2P-only recovery-kit transfer | [Standalone I2P pilot and its limits](docs/i2p.md) |
| Set up optional peer support without a system installer | [Pinned native acquisition, including offline setup](docs/peer-discovery.md#install-and-start-a-receiver) |
| Refresh signed sources or receive over I2P HTTP | [I2P HTTP pilot](docs/i2p-http.md) |
| Send or receive a public model with an offline preview | [Public invitations](docs/invitations.md) |
| Share one exact public copy and receive using one file | [Portable handoffs and finite peer sharing](docs/handoffs.md) |
| Create a public-only publication or opt in to BitTorrent seeding | [Public sharing](docs/public-sharing.md) |
| Retain independent trust and offline recovery material | [Trust and recovery](docs/trust-and-recovery.md) |
| Check a downloaded release before installing it | [Verifying a release](docs/releases.md) |
| Publish an open model card or retain registry evidence | [Public cards and offline provenance](docs/cards-and-provenance.md) |
| Use draft PMF or round-trip an existing Skulk/preservation archive | [Portable Model Format](docs/portable-model-format.md) |
| Review how peers could discover and recover a model after the original directory disappears | [RFC-001 · Open Model Discovery (Draft 0.2)](docs/rfcs/0001-open-model-discovery.md) |

## Download, verify, restore

First obtain a trusted public-key profile and exact manifest ID through an
independently authenticated reference. A mirror supplying its own key and checksum
does not establish trust. Replace the example IDs, URLs and paths below:

```sh
model-preserve fetch MANIFEST_SHA256 --trust bundle-trust.json \
  --mirror https://mirror-a.example/models \
  --mirror https://mirror-b.example/models --store ./preserved

model-preserve verify MANIFEST_SHA256 --trust bundle-trust.json --store ./preserved

model-preserve restore MANIFEST_SHA256 --trust bundle-trust.json \
  --store ./preserved --output ./restored-model
```

Fetch checks signatures before requesting model bytes and checks every file
before publishing completion. It resumes interrupted transfers, tries permitted
alternate sources, and caps object transfers at 20 GiB by default (`--max-bytes`
changes the cap). Each invocation stops after one hour by default
(`--deadline-seconds`, up to 24 hours); running the same command again resumes.
Fetching never starts sharing or advertises possession.

After the given mirrors, fetch also tries a few mirrors those mirrors vouch for
in their signed peers documents. These are kept in a private local directory and
scored by what they deliver. They pass the same HTTPS/private-address policy and
never affect trust. `--no-discovered-mirrors` turns this off. The public DHT and
Nostr relays are asked only with `--look-further`, which shows your IP address
to strangers. See [mirror discovery](docs/mirror-discovery.md).

A local folder or mounted NAS can replace either mirror URL. Restore writes a new
`members/<member-id>/` layout with the exact selected files; it refuses an existing
output directory. It does not install engines or execute model code.

A signed catalog can carry the exact model list and mirrors:

```sh
model-preserve fetch-catalog CATALOG_SHA256 --index catalog.json \
  --trust catalog-trust.json --bundle-trust bundle-trust.json \
  --entry my-model --store ./preserved
```

## Preserve and contribute a copy

```sh
model-preserve keygen --key owner.pem --trust-out owner-trust.json

model-preserve pack --recipe recipe.json --member weights=/path/to/model \
  --member notices=/path/to/notices --store /path/to/preserved --key owner.pem
```

The key is encrypted using the prompted passphrase and stored with private file
permissions. Keep it separate from mirrors and model backups. Pack prints the
exact manifest ID. A recipe explicitly selects every required file/member,
dependency, original revision and usage/redistribution declaration. It never
exports a repository glob or quietly upgrades provenance.

[Exact-revision seed recipes](examples/recipes) cover small GGUF, MLX, and a
vision model with its required projector. The [seed guide](docs/seed-collection.md)
explains their inputs and limits. The [starter collection](docs/starter-collection.md)
is a signed one-time import list of the open models the community runs most,
which a mirror can import in one reviewed step. Model weights and private keys are not shipped
in this repository. These recipes are examples of owner captures, not registry
publication or inference qualification.

Any ordinary static HTTPS server can host the `manifests/` and `objects/sha256/`
directories. No special store server or Foxlight signing key is needed. The
[mirror guide](docs/mirrors.md) also covers the bounded `seed` command and signed
catalogs. Only start public sharing after checking redistribution rights and
notices for every member.

## What this release establishes

The tests exercise signatures, complete dependency closure, unsafe paths,
corruption, mirror failover, HTTP ranges, TLS certificates, interruption/resume,
resource limits and fresh-directory restoration. The real-artifact recovery drill
covers GGUF, MLX and a required vision projector with central endpoints unavailable.
All drill endpoints are locally controlled; inference is a separate check.

This is an initial public reference implementation. External independent custody,
broader public-network peer qualification, stable/frozen Core distribution, a public hosted weight archive,
and censorship/privacy qualification are not included. Direct HTTPS mirrors see
the client's IP and requested files. This release makes no anonymity or
censorship-resistance claim.

Read the [protocol](docs/protocol.md), [trust and recovery guide](docs/trust-and-recovery.md),
[security reporting process](SECURITY.md), and [contribution guide](CONTRIBUTING.md).
The [public conformance vector](examples/conformance/v1.json) contains synthetic
files and public verification material; its private signing key was discarded.

## Skulk Library

The separate [Library application](capability/README.md) connects Guided setup,
Library and Activity to Skulk Core's durable preservation jobs. It preserves and
checks complete supported model closures, saves portable recovery kits, restores
them through the live store owner, and explicitly clears unused interrupted
restore files before fresh review. The public local launcher installs with public
dependencies and includes its interface. A compatible local Core is required.
The optional managed capability adapter retains its separately supplied SDK.
Library 0.12 includes reviewed local or mounted NAS/remote storage, durable
defaults and a [compatible isolated Core preview](capability/preview.md). Run the
installed launcher with `--check` to inspect the actual owner API before use.
Publishing and receiving retain separately reviewed, bounded HTTP/BitTorrent
sessions with explicit stop and public-key/torrent downloads. One-file sharing,
source following, offline search and native peer setup/receiving use Core-owned
jobs and explicit consent. See [peer setup and receiving](capability/README.md#receive-through-peers-library-09010-source-preview)
and [I2P source/receiving controls](capability/README.md#i2p-source-and-receiving-controls).
The I2P HTTP pilot needs a separately operated proxy/router; Library does not
install one or provide an application-wide anonymity mode.

The compatible Core preview builds pinned native source and remains separate
from stable/frozen distribution. Standalone persistent mirrors and peer tools
remain independently usable; they are not Library's unattended hosting mode.
Public reachability and custody remain operator-owned.

### Recover after losing the original host

Save a self-contained kit to storage separate from the original host:

```sh
model-preserve kit-export MANIFEST_SHA256 --store archive --trust owner-trust.json --output model.foxkit
model-preserve kit-inspect --kit model.foxkit
```

The kit includes the complete signed model/companion closure and public capture
keys. Keep its manifest ID and key fingerprints separately when possible. It
contains no private signing key and needs no registry connection to import:

```sh
model-preserve kit-import --kit model.foxkit --expected-manifest-id MANIFEST_SHA256 --trust owner-trust.json --output recovered-archive
model-preserve verify MANIFEST_SHA256 --store recovered-archive --trust recovered-archive/kit-trust.json
```

If the independently retained trust file is also lost, review `kit-inspect` and
use `--accept-kit-key` instead of `--trust` only for a kit you deliberately choose
to trust. Self-signature checks cannot identify its original owner. The imported
store works with the ordinary `restore`, evidence inspection and receiving tools.
Metadata inspection alone does not verify weights. See [the format and trust
contract](docs/protocol.md#self-contained-recovery-kits-v1).

Library's [PMF preservation and recovery](capability/README.md#pmf-source-preview-library-07)
uses PMF automatically for Preserve and Restore with a compatible pinned Core.
Its self-contained PMF kits also work with the independent tools; Skulk is not
required to recover the archived files/cards/provenance. Earlier kits retain
their own identities and verification. PMF preservation/recovery is included in
Library 0.12.0; generic PMF public transport adapters remain separate work.

## License, governance and names

Apache-2.0 ([LICENSE](LICENSE), [NOTICE](NOTICE)), published by FoxlightAI Inc.
Contributions are under Apache-2.0 ([CONTRIBUTING.md](CONTRIBUTING.md)).
How decisions and format changes are made is in [GOVERNANCE.md](GOVERNANCE.md);
the code is free to fork, and the Sovereign and Foxlight names are covered by
[TRADEMARKS.md](TRADEMARKS.md).
