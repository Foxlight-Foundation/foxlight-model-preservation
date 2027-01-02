# Run a persistent mirror

A mirror is a separately chosen public role. It follows operator-selected signed
sources, admits complete public models under independently supplied model keys
and reviewed terms, retains their original signed data, and serves verified
copies. It needs Python 3.11+ on Linux/macOS, ordinary POSIX filesystem semantics
and the standalone package. Skulk, its SDK, GPUs and hosted accounts are optional.

Installing the software is receive-only. Nothing is followed, served or
announced until you review one policy and consent to public serving. Public
serving is not anonymous: anyone can see and contact a public mirror, and the
sources and peers it contacts see its address. It makes no censorship-resistance
qualification.

Mirrors carry both public preservation-v1 bundles and draft
[PMF](portable-model-format.md) archives natively (see
[PMF over the network](#pmf-over-the-network)). Standalone 0.13 and later include
separately opted-in [persistent IPFS/BitTorrent sessions](persistent-peers.md).

For a provider walkthrough (server choice, firewall, DNS, Docker and costs),
see [host a server mirror on Hetzner](mirror-hosting/hetzner-server.md) and
[where to host a mirror](mirror-hosting/README.md).

## Quickstart: one reviewed collection file

A **collection file** bundles everything an operator must independently review
before following a source. Obtain it, and the source document it names, from
someone you trust, and check them yourself:

```json
{
  "schema_version": "sovereign.mirror-collection.v1",
  "title": "Example public models",
  "source": {"file": "example.foxsource"},
  "expected_bootstrap_id": "BOOTSTRAP_SHA256",
  "trust": {
    "schema_version": "foxlight.model-preservation.trust.v1",
    "keys": [{"key_id": "ed25519:KEY_SHA256", "public_key": "BASE64_KEY"}],
    "threshold": 1,
    "as_of": "2026-11-01"
  },
  "terms": [
    {"license_id": "Apache-2.0", "terms_reference": "EXACT_SIGNED_REFERENCE"}
  ]
}
```

| Field | Meaning |
| --- | --- |
| `schema_version` | Exactly `sovereign.mirror-collection.v1`. |
| `title` | A label shown in the review (1-200 characters). |
| `source` | Exactly one of `file` (a path beside the collection file; absolute paths and `..` are refused) or `inline` (the source document's JSON object). |
| `expected_bootstrap_id` | The whole source document's independently authenticated bootstrap ID. |
| `trust` | The model-signing trust profile. Key IDs must match their keys. |
| `terms` | 1-100 exact license/reference pairs you reviewed for redistribution. |
| `max_bytes` | Optional per-model byte limit (default: derived from the disk budget). |
| `allow_http` | Optional; `true` permits plaintext source/model connections. |

The parser is strict: duplicate keys, unknown fields and other versions refuse.
A collection grants nothing by itself. A source's own candidate keys are never
accepted; only the `trust` you reviewed is.

```sh
mkdir -m 0700 ~/sovereign-mirrors
model-preserve mirror quickstart --dir ~/sovereign-mirrors/example \
  --collection collection.json --disk-bytes 500G \
  --public-url https://mirror.example.org
```

Quickstart prints one review: source name and IDs, model key fingerprints and
threshold, accepted terms, per-model limit, every budget, listener, public URL,
announcement choices, how long the restart grant lasts, and what is exposed. It
then asks you to type `serve`. For non-interactive use, read the review with
`--plan-only` (which changes nothing) and consent with
`--yes-i-consent-to-public-serving`. Without consent nothing is written.

After consent it runs `init` (or `config` on an existing mirror), `follow` and
`grant-resume` in one step, still offline. Add `--run` to start serving
immediately under the new grant, or start the [service](#run-as-a-service).
Re-running quickstart is safe and records a fresh grant each time. A changed
setting clears the old grant; unchanged settings change nothing else. A source
already followed under the same bootstrap keeps the roots and catalog its later
refreshes accepted: quickstart applies the reviewed grant without reimporting
the collection's possibly older snapshot. Quickstart refuses to resume a
paused mirror or rejoin one that left. The default grant lasts 180 days
(`--resume-for`, at most 366 days).

Sizes everywhere accept bytes or binary units: `K`, `M`, `G`, `T` and `P` are
powers of 1024 (`100G` is 100 × 1024³ bytes; `GiB`/`GB` spellings are the same).
`--name` defaults to the host name.

Upload caps are opt-in. A new mirror from quickstart (or `init`) has no daily
or monthly upload cap unless you pass `--egress-daily` and `--egress-monthly`:
uploads, over the web and BitTorrent alike, are still counted and reported, but
never refused. **If your hosting bills for traffic, set a monthly cap**: an
uncapped mirror can upload a great deal, and that costs money. To make that
hard to miss:

- the review ends with a boxed **NO MONTHLY UPLOAD CAP** warning that gives the
  exact command (`mirror config --dir DIR --egress-monthly 1T`);
- an interactive quickstart asks for a monthly cap (for example `1T`; press
  Enter for none);
- `mirror status` shows `uploads`: today's and this month's bytes beside the
  caps, with the one-line way to add one while there is none;
- while it runs, an uncapped mirror logs a `mirror_upload_notice` each time its
  uploads pass another TiB in a month.

The disk budget is always bounded, and the daily download budget
(`--ingress-daily`, 50G by default) protects your own connection. An existing
mirror keeps the caps it already has when quickstart runs again without them;
pass `none` (for example `--egress-daily none`) to remove one.

### Add the starter collection

Quickstart can also import the [starter collection](starter-collection.md):
a signed list of the open models the community runs most, in small (about
10.6 GB), standard (about 78 GB) and large (about 310 GB) tiers, with an
opt-in Apple MLX add-on (`--starter-formats gguf,mlx`). Gated licences need your acceptance
(`--accept-starter-terms`). Add `--starter-list FILE`
`--expected-starter-list-id LIST_SHA256` and optionally `--starter-tier
standard` or `large`; with a starter list, `--collection` is optional. The starter review
is shown with the mirror review and covered by the same consent. On an
existing mirror, `mirror import-starter` does the same on its own.

It is a **one-time import**, not a followed source: each model becomes your own
local selection, and nothing published later (a newer list, a list that omits a
model) can stop, change or remove it. Quickstart downloads the starter models
after consent, so unlike the rest of quickstart it uses the network.

## Choose how to run it

There are three ways to keep a mirror running. Pick whichever suits the
machine; each one runs the same `mirror run --resume` under your reviewed
grant, so they differ only in how the process is packaged and isolated.

| Option | Suits | Proxy |
| --- | --- | --- |
| [Container](#run-in-a-container) | A VPS or any host with Docker. The simplest route. | Caddy in the same compose project |
| [System service](#system-service-optional) (optional) | Always-on Linux servers and NAS boxes without Docker | The distro's Caddy package with the same Caddyfile |
| [User service](#user-service-desktop) | A desktop or laptop you use yourself | Any TLS reverse proxy you run |

What each one isolates:

- **Container.** The mirror runs as an unprivileged account inside its own
  filesystem, process and network namespaces, with Docker's default capability
  and system call restrictions. It sees only its data volume and the read-only
  collection directory; Caddy shares only its network namespace. The Docker
  daemon itself runs as root, and a kernel bug is shared with the host.
- **System service.** The mirror runs as the dedicated `sovereign` system
  account with no login shell, no capabilities and a system call filter. It
  cannot see `/home` or `/root`, sees the rest of the filesystem read-only and
  can write only its own state directory. It shares the host's network and can
  still read world-readable files outside home directories (for example most
  of `/etc`).
- **User service.** The mirror runs as your login account, with only
  `NoNewPrivileges`. A bug in this internet-facing process could reach
  everything your account can: your home directory, SSH keys, browser
  profiles and other files. That is a reasonable trade on a desktop you
  attend; on an always-on machine the system service or the container keeps
  the mirror away from your own files.

Synology, QNAP and TrueNAS manage their own system services and file layout,
so on those NAS systems the container route (Container Manager, Container
Station or TrueNAS apps) is usually the practical one.

## Run in a container

[`deploy/mirror/`](../deploy/mirror/README.md) packages a multi-arch image
(amd64 and arm64) and a compose file with Caddy. Caddy obtains a certificate for
your domain and reverse-proxies to the mirror, which listens on loopback inside
the same network namespace. Caddy's access log stays off. Each core release
publishes the image as `ghcr.io/foxlight-foundation/sovereign-mirror:VERSION`
with a signed build provenance attestation; verify it first as shown in the
[deploy README](../deploy/mirror/README.md#container), or add `--build` to
build this checkout instead.

```sh
cp deploy/mirror/mirror.env.example deploy/mirror/mirror.env   # edit it
mkdir deploy/mirror/collection
cp collection.json example.foxsource deploy/mirror/collection/
docker compose --env-file deploy/mirror/mirror.env \
  -f deploy/mirror/compose.yaml up -d
docker compose --env-file deploy/mirror/mirror.env \
  -f deploy/mirror/compose.yaml logs mirror   # read the review
```

`SOVEREIGN_MIRROR_DOMAIN`, `SOVEREIGN_MIRROR_CONTACT`, `SOVEREIGN_MIRROR_BUDGET`,
the collection directory and `SOVEREIGN_MIRROR_CONSENT` configure it. The
[starter collection](starter-collection.md#with-quickstart-or-the-container) is
opt-in with `SOVEREIGN_MIRROR_STARTER_LIST`, `SOVEREIGN_MIRROR_STARTER_LIST_ID`
and `SOVEREIGN_MIRROR_STARTER_TIER`; with it, `collection.json` is optional. Upload
caps (`SOVEREIGN_MIRROR_EGRESS_DAILY`, `SOVEREIGN_MIRROR_EGRESS_MONTHLY`) are
unset by default, so a new container mirror has none; set them to cap uploads,
or to `none` to remove caps an existing mirror already has. Until
`SOVEREIGN_MIRROR_CONSENT=yes-i-consent-to-public-serving` is set, the container
runs plan-only: it prints the review and serves nothing. With consent, every
start re-applies the collection and policy, renews the grant and serves. A
setup refusal (an invalid collection, a paused or departed mirror, an
interrupted init) is printed and the container idles instead of looping; use
`docker compose exec mirror model-preserve mirror ...` to inspect or
`mirror resume`, then restart it.

## Run as a service

### System service (optional)

[`sovereign-mirror@.service`](../deploy/mirror/sovereign-mirror@.service) is
an optional systemd system unit for always-on Linux hosts without Docker. It
runs as the unprivileged `sovereign` system account with the hardening listed
in the unit (`ProtectSystem=strict`, `ProtectHome=yes`, no capabilities, a
`@system-service` system call filter, `MemoryDenyWriteExecute` and more);
`systemd-analyze security` rates it 1.1 ("OK") on systemd 257, the remainder
being the network access a mirror exists to use. The layout follows the
[installer](installation.md):

| Path | Holds |
| --- | --- |
| `/opt/sovereign/<version>` | The release, installed with `install.py --directory` (root-owned). |
| `/opt/sovereign/current` | A link to the version in use; repoint it and restart to upgrade. |
| `/etc/sovereign/mirrors/<instance>` | The reviewed collection file and its source file (read-only). |
| `/var/lib/sovereign/mirrors/<instance>` | The mirror's state (`StateDirectory=`, mode 0700). |

Nothing installs or enables it unless you choose to. The setup script
[`install-system-service.sh`](../deploy/mirror/install-system-service.sh), run
as root, prints each step. Before changing anything it authenticates the
release archive with `gh attestation verify` (or an independently obtained
SHA-256) and refuses an unverified one, prints the `mirror quickstart` review
and asks you to type `serve`. Then it creates the account, installs the
release, sets up the mirror as `sovereign`, installs the unit and enables
`sovereign-mirror@<instance>`. Running it again is safe; use it to upgrade or
to change settings.

```sh
sudo deploy/mirror/install-system-service.sh \
  --archive foxlight-model-preservation-0.28.1-install.zip \
  --bundle release.sigstore.json \
  --collection collection.json --instance example \
  -- --public-url https://mirror.example.org --disk-bytes 500G
journalctl -u sovereign-mirror@example
```

It needs Python 3.11+ outside `/home` and `/root` (the distro's `python3`),
`uv`, `unzip` and, for `--bundle`, the GitHub CLI. The default
`requirements-mirror.lock` profile includes libtorrent; choose
`--requirements requirements.lock` where no libtorrent wheel exists. Add
`-- --plan-only` to read the review only: nothing on the host changes and a
running service keeps running.

The mirror listens on `127.0.0.1:8080`. Use the distro's Caddy package with the
repository's [Caddyfile](../deploy/mirror/Caddyfile) rather than writing
another: copy it to `/etc/caddy/Caddyfile` (or merge its site block into the
existing one) and give Caddy the domain with `systemctl edit caddy`:

```ini
[Service]
Environment=SOVEREIGN_MIRROR_DOMAIN=mirror.example.org
```

then `systemctl restart caddy`. Ports 80 and 443 must reach the host. Caddy
writes no access log unless you add a `log` directive.

### User service (desktop)

The [systemd user unit](../deploy/mirror/model-preserve-mirror@.service) matches
the [installer](installation.md): software in `~/sovereign` (a link to the
installed release) and mirrors in `~/sovereign-mirrors/<instance>`. It runs as
your login account (see [what each option isolates](#choose-how-to-run-it)).

```sh
install -Dm0644 deploy/mirror/model-preserve-mirror@.service \
  ~/.config/systemd/user/model-preserve-mirror@.service
loginctl enable-linger "$USER"
systemctl --user daemon-reload
systemctl --user enable --now model-preserve-mirror@example
```

The intended layout keeps the mirror on loopback behind a TLS reverse proxy
(such as Caddy) that you run separately. The Python server does not terminate
TLS itself.

Both units only run `mirror run --resume`, which refuses without a current
restart grant. A refusal is logged and retried a few times, then the unit stays
failed rather than looping; a grant that runs out ends serving cleanly. Renew
it with `mirror grant-resume` or by running quickstart again.

## Change configuration later

```sh
model-preserve mirror config --dir ~/sovereign-mirrors/example \
  --disk-bytes 2T --egress-monthly 4T --port 8081
```

`config` changes the name, budgets, bind (`127.0.0.1`, `::1`, `0.0.0.0` or `::`),
port, UTC serving window, refresh interval, public URL, contact, announcement
choices and whether to [follow catalog withdrawals](#catalog-withdrawal-is-advisory-takedown-is-yours). `--egress-daily none` or `--egress-monthly none` removes an upload cap. Stop the controller first. Any effective change alters the policy
identity and clears the standing restart grant; grant it again after review.
Retained bytes are never touched. Per-model limits that were derived from the
old disk budget follow the new one; limits set explicitly stay.

An announcement policy, `--follow-withdrawals on` and the deferred and
withdrawal-advisory receipts below are written to the owner state only when used, so an unchanged mirror keeps its exact encoding
and restart grant across this upgrade. A release that predates them refuses such
a ledger rather than silently ignoring it. Likewise, "no upload cap" and a
standing intake policy need the `foxlight.mirror-state.v6` owner profile, which
the mirror writes only when one of them is chosen; older releases refuse a v6
ledger outright instead of misreading it. Existing caps stay exactly as they
were until you change them.

## Licences travel with every copy

Public intake requires each member to name its licence, a terms reference and
at least one notice file (the upstream `LICENSE`/`NOTICE`), and a manifest whose
notice files aren't among the member's files is refused. A mirror serves a
model's notice files with its weights, so every copy downloaded from it carries
its licence. A quantized or otherwise converted model is a *modified* work:
licences that require marking changes (for example Llama's or the Apache
licence's) apply to such conversions, and their notices must say so. The
licence families describe common terms in plain words; they are not legal
advice, and operators are responsible for the law where they run a mirror. A
public mirror is not anonymous.

## Standing intake policy

Without a standing policy, every local selection (`mirror retain`) is part of
the restart grant's policy identity, so retaining a new copy clears the grant
and serving needs fresh consent. A **standing intake policy** lets an owner
consent once to a rule instead:

```sh
model-preserve mirror config --dir ~/sovereign-mirrors/example \
  --share all --licence-families permissive,attribution,copyleft,responsible-ai \
  --licenses eupl-1.2
model-preserve mirror grant-resume --dir ~/sovereign-mirrors/example \
  --for 365d --confirm-resume
```

- `--share all` admits every local public selection whose reviewed terms all
  name a selected licence; `--share chosen` keeps consenting to each copy
  separately. `--licence-families` expands the [licence families](sovereign-desktop.md#help-keep-models-available)
  (`permissive`, `attribution`, `copyleft`, `responsible-ai`, `custom`) and
  `--licenses` adds exact identifiers; without either, the default families
  are used. Identifiers that name no licence (`unknown`, `other`, blank) are
  refused. The policy stores the resolved list and the licence-definition
  version it was reviewed under, so a later definition never widens it.
- The grant's policy identity includes the standing policy as a whole, not each
  selection it covers. Retaining a copy the policy covers keeps the grant: stop
  the controller, `mirror retain` it (still exact, public intake only and fully
  verified before serving), and `mirror run --resume` continues under the same
  consent. A copy the policy does not cover is bound individually and clears
  the grant, as before.
- Changing the share mode or licences, adopting a policy on an existing mirror,
  or clearing it (`--clear-intake`) changes what the grant covers, so it clears
  the grant and serving needs fresh consent.
- `mirror withhold --manifest ID` keeps a copy back: it is blocked from serving
  and, if not yet retained, will be admitted blocked. `mirror release` shares it
  again. Withholding only narrows, so it never clears the grant.

## Announce the mirror

With a public URL, a running mirror signs a short-lived (7-day) mirror card with
its own mirror key (`mirror-key.pem` in the mirror directory, never a model or
source key). The card names the URL, an optional contact, the followed catalog
IDs and a filter of the verified selections it serves. It is published, with
peers this mirror has spot-checked, at `/.well-known/sovereign/peers.json`. Each
cycle the mirror learns peers from followed catalogs' mirror hints, checks that
they serve bytes they claim, and republishes. Gossip is charged 64 MiB of ingress
per round and skipped when the daily budget cannot cover it. Every read in a
round is capped to fit that reservation: at most 8 peers documents, 2
spot-checked mirrors and 18 MiB of relay frames. HTTP headers and DHT datagrams
are outside it. Serving, withdrawal advisories and the card are renewed every cycle from
verified retained copies, even when source refresh or intake fails on budget. See
[mirror discovery](mirror-discovery.md) for how clients use cards.

HTTPS is preferred; an `http://` URL is accepted with a warning.

- **Nostr, on by default.** With a public URL, the card is also posted to
  public Nostr relays every cycle, so Sovereign apps can find the mirror. The
  relays see the server's address, which the card publishes anyway, so no
  further confirmation is needed. `--no-announce-nostr` turns it off;
  `--nostr-relay wss://...` (repeatable, at most 8) replaces the default five
  relays. An existing announcement keeps its choice unless one is given.
- **The DHT, opt-in.** `--announce-dht` announces the address on the public
  BitTorrent DHT (needs the `bittorrent` extra) and needs
  `--confirm-public-announcement`. The DHT can only express a plain-HTTP root
  URL, so an HTTPS URL behind a proxy is not announced there.

## Share over BitTorrent

Quickstart and `init` also turn on BitTorrent sharing by default, when the
`bittorrent` extra is installed (without it, sharing stays off and the review
says so):

- **Sovereign's own swarms** (`--file-torrents`): every held file is shared as
  its deterministic per-file torrent, the same one every Sovereign computer
  holding that file shares. The mirror also shares its listing (its signed
  coverage, holdings, torrents and manifests) under a DHT pointer signed with
  its mirror key, and a listing card naming that key, carried in its peers
  document and on the same Nostr relays. Anyone can look up on the DHT which
  models the mirror shares.
- **Pirate Face** (`--pirate-face`): each held model is looked up on
  pirateface.co, and a matching torrent is shared straight from the stored
  files after every piece is checked (see [persistent peers](persistent-peers.md)).

Peers in those swarms see the server's address, and uploads count toward the
upload caps. `--no-file-torrents` and `--no-pirate-face` turn either part off
(`mirror config` changes one without the other, and keeps transports enrolled
with `mirror transports`). `mirror run --torrent-port PORT` fixes the port
sharing listens on (by default the system picks one); open it in your firewall.
A server never asks a router to forward a port.

An unreleased [OpenFace operator preview](openface.md#operator-preview-share-an-exact-held-copy)
adds a separate, off-by-default exact mapping of already held files. It requires
its own metadata review and approval; the desktop's Find action remains metadata-only.

Sovereign, Pirate Face and approved OpenFace mappings share one persistent BitTorrent session and one
upload allowance. The session starts paused. Its watchdog checks the current
run permission before resuming and while uploading, including when the mirror
already reserved credit. If permission expires or the ledger cannot be read,
the watchdog pauses the session. A completed reservation stays charged.
These checks are cooperative. A stalled system can delay them, and peers can
still receive bytes already buffered for delivery. If a disconnect interrupts
a socket write, the native engine can miss its completion. During a pause or
withdrawal Sovereign accounts conservatively for writes it sees in flight,
up to the smaller of the occupied buffer and its bandwidth grant. The final
counter covers any part that did complete. This can charge some unsent bytes
when a write is interrupted. A peer waiting for bandwidth adds no such charge.

`mirror config --clear-public-url` stops announcing and removes the peers
document; an already published card lapses when it expires. The desktop
community mirror announces the same way. [Bucket mirrors](bucket-mirrors.md) are
static: they never crawl, spot-check or gossip, and their peers document changes
only when a running host publishes it.

## Catalog withdrawal is advisory; takedown is yours

Catalogs are discovery, not authority. No catalog publisher, Foxlight
included, can make a mirror stop serving a copy it already holds. A remote
"stop serving" lever would be a single choke point over every mirror, which is
what Sovereign avoids. Each operator is responsible for what they host and for
responding to legal notices in their own jurisdiction. Sovereign provides no
network-wide off switch, and it makes no anonymity or censorship-resistance
claims: a mirror's address and probable holdings are public.

A source withdraws a listing by publishing a new signed catalog without it.
When the selection's own source has a current (authenticated, unexpired)
catalog that no longer lists it, and no other followed source's current catalog
lists it, the mirror records a **withdrawal advisory**: which source withdrew it,
the exact catalog version (`catalog_id`) and when it was first seen. The
retained, verified copy keeps serving. Its signed manifest, licence and notices
do not depend on the catalog. `mirror status` lists each advisory under
`withdrawal_advisories` ("a publisher withdrew this listing; you decide") with
the exact `mirror block` command for that copy. Each source's withdrawals are
recorded as soon as its refresh is accepted, even if a later source's refresh
fails on budget in the same cycle.

An advisory stays until a current followed catalog lists the copy again. If the
withdrawing catalog later expires or disappears, it stays. Expiry is different:
a catalog that merely expires, a source that cannot be reached, or a refresh that
fails says nothing about withdrawal. That is an availability problem, and it
neither records nor clears an advisory.

To stop serving a copy, for example after a legal notice, block it. Blocking
takes effect on the next request or chunk, persists across restarts, and no
catalog change undoes it. A [withheld](#standing-intake-policy) copy is
always blocked. An advisory or an acknowledgement never makes a blocked or
withheld copy serve. Retained bytes stay under the ordinary retention rules
(pin, block and explicit prune):

```sh
model-preserve mirror block --dir ~/sovereign-mirrors/example --manifest MANIFEST_SHA256
```

`mirror acknowledge --manifest ...` records that you reviewed an advisory and
keep serving that copy. `mirror unwithdraw` is a deprecated alias of it. It no
longer has anything to undo, since withdrawal no longer stops serving on its
own.

### Optional: follow withdrawals automatically

If you prefer, you can choose to let followed catalogs' withdrawals withhold
your copies:

```sh
model-preserve mirror config --dir ~/sovereign-mirrors/example --follow-withdrawals on
```

This is your setting, off by default, never a publisher's. With it on, a copy
under an unacknowledged advisory stops being served on the next cycle: its
public links are removed and requests, IPFS and BitTorrent sessions are refused.
Bytes are kept. A relisting by a current catalog resumes serving; expiry, a lost
source or one source's budget failure never withholds a copy. An acknowledged
copy is your per-copy exception and keeps serving until it is relisted and then
withdrawn again. The setting is part of the reviewed policy, so changing it
clears the standing restart grant; review and grant again. `mirror quickstart`
takes the same `--follow-withdrawals on|off`, shows it in its review and checks
it with the other settings before writing anything. An existing mirror keeps
its choice unless you give one. The container reads
`SOVEREIGN_MIRROR_FOLLOW_WITHDRAWALS`.

### Upgrading from an earlier release

Earlier releases stopped serving a withdrawn copy and stored `withdrawn: true`.
This release reads that as an advisory whose catalog version and time are
unknown, which the next cycle fills in from current evidence. Unless
`--follow-withdrawals on` is set, **those copies serve again**. The first ledger
write after upgrade stores the new form and logs a warning that lists them, with
the `block` and `--follow-withdrawals on` commands. The controller makes that
write when it starts, and the policy identity and restart grant do not change. To keep them
withheld, block them or turn the setting on before running. An earlier release
refuses a ledger with advisories or the setting rather than ignoring them.

## Budgets that defer, failures that wait

When the daily ingress budget or the disk budget cannot admit a selection now,
it is recorded as **deferred**, not failed. A later cycle retries it
automatically once an offline estimate says the budget could admit it; until
then no supplier is contacted. Reservations already made stay charged and are
never refunded or charged twice. Raising a budget with `mirror config` lets the
next cycle continue. Every other failure (signatures, terms, corrupt bytes, the
per-model limit) stays a recorded error until an explicit `mirror retry`.

`mirror retry --adopt-source-grant` (with the controller stopped) replaces a
selection's original keys, terms and limit with its source's current grant,
after you re-followed that source with a changed policy. A pinned original
wrapper must still authenticate under the adopted keys and terms. If adoption
changes anything the transfer receipt binds (keys, connection permissions or
the limit), it starts a new, separately charged ingress operation.

## Set up manually

Quickstart wraps these steps; they remain available individually. Use a disk
whose rename, fsync and flock behavior is reliable. A missing/replaced enrolled
directory is refused. Keep the owner-only state on durable storage; retaining
only weights loses source floors, policy and accounting.

```sh
model-preserve mirror init --dir ~/sovereign-mirrors/example \
  --disk-bytes 100G --ingress-daily 50G   # add --egress-daily/--egress-monthly to cap uploads
```

The parent must exist and belong to you; the selected directory must be new.
Init creates private `mirror.json`, `discovery/`, `store/`, `public/`, `scratch/`
and enrolls their device/inode identities. It opens no listener and obtains no
software or models. The default HTTP bind is `127.0.0.1:8080`. Choose
`--bind 0.0.0.0` or `--bind ::` explicitly for other hosts. Arrange
routing/firewall/TLS separately; a bind does not establish public reachability.
HTTP clients need explicit plaintext/private-address grants where applicable.

Obtain a source/cache file and authenticate its whole bootstrap identity
independently. Separately obtain the model-signing trust file. A source's bundled
candidate model keys are never silently accepted. Create `terms.json` with exact
license/reference pairs whose redistribution terms you have reviewed:

```json
[{"license_id":"YOUR_REVIEWED_LICENSE","terms_reference":"EXACT_SIGNED_REFERENCE"}]
```

```sh
model-preserve mirror follow --dir ~/sovereign-mirrors/example \
  --source-file chosen.foxsource --expected-bootstrap-id BOOTSTRAP_SHA256 \
  --bundle-trust model-trust.json --terms-file terms.json --confirm-redistribution
model-preserve mirror plan --dir ~/sovereign-mirrors/example
```

Follow and plan stay offline. The model-key and terms policy authorizes intake
for this mirror only; it grants no restore, registry or runtime authority. A
public label/SPDX name is not a grant of rights. Every member must have public
intake and match an explicitly reviewed license/reference pair before model
bytes are requested. Required notices and companions remain in the signed
closure. Unfamiliar cards/properties/provenance are retained unchanged.

Use `--allow-http`, `--allow-private`, and `--allow-local` on **follow** only when
those source/model connections are intended. `--max-bytes` sets the fixed
per-model object transfer allowance, including retries; by default it is the
disk budget less 256 MiB of headroom, so any model the disk could hold is
admitted. The stored grant includes all these choices. Re-following changes
policy, preserves source floors and invalidates any standing restart grant. Stop
the controller before changing sources; pause/block/pin are separate live local
controls.

## Retain a public copy you already have

`mirror retain` copies one exact public preservation-v1 or PMF archive into this mirror
without a catalog, registry, source publisher or network connection. Supply the
exact manifest, independently accepted model keys, and terms you reviewed for
every member:

```sh
model-preserve mirror retain --dir ~/sovereign-mirrors/example \
  --store /path/to/verified-public-archive --manifest MANIFEST_SHA256 \
  --bundle-trust model-trust.json --terms-file terms.json \
  --confirm-redistribution
model-preserve mirror status --dir ~/sovereign-mirrors/example
```

A public kit can first be imported using the ordinary independently trusted
`kit-import` workflow. `mirror import-starter` retains every model of a signed
[starter list](starter-collection.md) the same way, after one review. The input must already declare every member public; this
command does not turn a private capture into a public publication or establish
redistribution rights. It authenticates the selected manifest and terms, copies
and verifies all required objects, and keeps the exact original signed wrapper,
cards and companions. It neither starts sharing nor imports a source's keys or
network permissions. Later HTTP/IPFS/BitTorrent sessions use the same retained
selection and require their normal explicit serving policy.

Local admission upgrades owner state to `foxlight.mirror-state.v3`; older tools
refuse that profile. Existing v1/v2 state remains readable without migration.
The selection records local custody rather than inventing a source identity. Its
original wrapper hash and independently accepted keys/terms are immutable. A new
selection clears standing restart permission; grant it again deliberately after
review. Repeating the same completed selection preserves its pin, block and
existing policy. Changed keys, terms or wrapper bytes cannot replace its accepted
authority silently.

Stop the controller before admission. Disk limits include retained and partial
copies; local copying spends no network ingress allowance. A failed copy stays
unserved and needs `mirror retry --manifest ...` followed by the same `mirror
retain` command. The original remaining limits and deletion tombstones stay in
place. The same explicit retry can repair a damaged destination wrapper only
from bytes matching the originally pinned wrapper hash and accepted authority.
A complete selected closure interrupted immediately before its receipt
can recover offline; incomplete local custody never acquires a catalog/network
repair route. Source loss never deletes this copy. Ordinary block/pin/pause and
explicit stopped-owner prune still apply.

Before copying, the owner privately retains the authenticated wrapper under
`scratch/local-intake/`. This is selection metadata, not a published complete
archive or an HTTP route. It permits explicit prune of partial local custody
after input loss. Prune rechecks its exact hash, signatures and terms and protects
objects shared by other complete or partial local selections. Its write-ahead
deletion journal remains resumable if removal is interrupted.
The signed metadata is durable before the selection enters the ledger, so a
crash can leave unselected private metadata but no admitted partial selection
without its authenticated file table. Unselected metadata owns no model objects,
cannot be served, and counts toward disk usage.

A removed local selection stays a tombstone: ordinary `mirror retry` refuses
instead of turning it into a partial copy without metadata. To deliberately
copy it again, repeat its original `mirror retain` command with the separate
`--confirm-reintake` flag. The original keys, terms, wrapper, block and accounting
remain; restart consent is cleared. Unblock and grant serving separately if
desired. Retrying one removed selection cannot prevent pruning a different model.

### PMF over the network

A PMF archive travels under its own identity, never converted into another
one. It uses the same `manifests/<id>.json` and `objects/sha256/<hash>` layout as
a preservation-v1 bundle. Fetch, `mirror retain`, source following, serving,
prune and recovery all read the signed payload type and verify that format; a
failed PMF verification is never retried as another format. A PMF archive's
objects are its member files plus every source document (cards, the original
signed preservation envelope and any optional profile records), so each is
fetched, hashed and served like a model file. Prune protects objects shared
between formats.

The public intake rule is unchanged: every PMF member must declare public
intake under terms you reviewed. A private owner backup is refused before any
mirror change, so a private copy is never served unchanged; publish a public
copy first. PMF remains a draft: an incompatible change needs a new payload type.

## Original source metadata before downloading

From standalone 0.20, source-fed admission authenticates the original wrapper and
every member's public terms before object work. It durably writes that exact
wrapper under private `scratch/source-intake/`, then pins its digest and a small
authority record to the original selection. The source ID, catalog ID and entry,
mirror hints, independently accepted model trust/terms, operation and original
allowance remain bound. Historical source selections have no invented catalog ID.
Retry reuses this original wrapper; it cannot silently substitute another valid
supplier's signatures or normalize away original metadata.

Private metadata and partial objects count toward disk usage. Metadata publication
or owner-state failure prevents object receiving. A crash can leave an unpinned
private record; it grants no recovery, object ownership or serving authority.
Only a verified complete closure publishes a store manifest. Inspection/recovery
still needs the accepted owner ledger, and partial bytes cannot become a kit.

Owner-state **v5** makes this custody explicit. Older owners refuse it rather than
ignoring unfinished source references while pruning another model. Existing v1-v4
wire encodings and restart identities remain unchanged until explicit source
configuration, manual startup or a renewed restart grant upgrades the owner.
Legacy unattended resume refuses before listeners/network workers; grant restart
again with the current tool or start manually. Native/local/HTTP settings preserve
v5, including disabled HTTP. Normal source intake within an already approved v5
policy retains that grant; source following still grants no new model trust.
There is no downgrade of an upgraded owner directory. Unchanged recovery kits and
portable complete stores continue to work with older compatible archive readers.

## Inspect and recover retained copies

A retained model does not depend on its original catalog, publisher or Library
import record. Inspect an exact identity directly, regardless of list pages:

```sh
model-preserve mirror selection --dir ~/sovereign-mirrors/example \
  --manifest MANIFEST_SHA256
model-preserve mirror inspect --dir ~/sovereign-mirrors/example \
  --manifest MANIFEST_SHA256
model-preserve mirror export-kit --dir ~/sovereign-mirrors/example \
  --manifest MANIFEST_SHA256 --output /separate-disk/model.foxkit
```

`selection` reads bounded local state and distinguishes an unknown selection
from pending, retained and deliberately removed selections. An unavailable or
invalid owner ledger refuses; it is not reported as an empty mirror. This read
does not rely on source freshness, an application receipt or pagination.

`inspect` authenticates the bounded original signed manifest against this
selection's accepted keys, exact identity and every member's reviewed public
terms. It returns all original card data, opaque extensions, companions and
notice metadata without opening or hashing weight objects. A pending local or
v5 source intake can supply its authenticated private intent before publication;
inspection does not claim its payload is complete or uncorrupted. Removed
selections cannot supply inspection metadata after deliberate deletion.

If interruption left a selection **pending** although its complete bytes are
already on disk, stop the mirror controller, then recover that exact selection
without starting a service or contacting a source:

```sh
model-preserve mirror recover --dir ~/sovereign-mirrors/example \
  --manifest MANIFEST_SHA256 --progress
```

`recover` authenticates the original model identity, accepted keys and every
member's reviewed public terms, then hashes every actual object. A local or v5
source write-ahead record can restore the exact original wrapper if the crash
preceded its publication. This works after the original input, publisher,
registry or catalog disappears. Missing or damaged bytes refuse recovery and
remain on disk; this command does not fetch, retry a transfer, sign, delete,
unblock or re-admit a removed selection. Complete pending copies become retained
and can use `export-kit` below. Their pin/block settings, accepted policy and
resource accounting stay unchanged; the old failure and restart grant are
cleared. Sharing requires a subsequent explicit Start or new restart grant.
An already retained copy is reverified without rewriting its receipt. Progress
is bounded metadata on stderr; Ctrl-C/termination cooperatively stops hashing.
Cancellation before the completion receipt keeps the selection pending. A crash
between wrapper publication and receipt commit can leave a complete pending
store; rerun this same offline command rather than deleting it. A historical
source intake that lost its wrapper before this feature cannot reconstruct
provenance from bare weights; recovery correctly refuses that missing evidence.

Application hosts can run `mirror_recovery.recover_selection` in a durable
cancellable worker. Inspection remains metadata-only and does not perform this
promotion implicitly. Library 0.15 provides the pending-copy action on compatible
Core hosts. The new source write-ahead path requires a host using standalone 0.20;
installing this CLI does not upgrade an existing Core host or its pinned library.

`export-kit` requires a retained selection and creates a new self-contained
[recovery kit](protocol.md#self-contained-recovery-kits-v1). It preserves the
exact original signed wrapper and streams every selected object through
length/hash checks. It refuses a
replaced enrolled store, changed wrapper, unsatisfied signer/terms policy,
damaged bytes or an existing output file. Cancellation or a failed copy leaves
no published partial kit. It does not need to stop HTTP/native sharing, alter
budgets or restart permission, sign new provenance, delete retained copies or
start network participation. Concurrent removal can make preparation refuse;
an already exported separate kit remains under its own operator's control.

The kit's public keys are candidates. A recipient can inspect its fingerprints,
then import with independently selected keys and the exact identity into a new
destination:

```sh
model-preserve kit-inspect --kit model.foxkit
model-preserve kit-import --kit model.foxkit \
  --expected-manifest-id MANIFEST_SHA256 --trust independently-accepted-keys.json \
  --output /path/to/new-recovered-archive
```

The kit profile also supports a deliberate first-contact key decision, which
does not establish publisher identity. Model, source, registry and runtime
authority remain separate. No private signing key or mirror policy is exported.
These tools recover both public preservation-v1 and PMF selections; a PMF
selection exports as a PMF (v2) recovery kit.


## Run manually, then choose restart permission separately

HTTP serving is a separate choice from native peer transports. It remains enabled
for existing mirrors. To run IPFS/BitTorrent without an HTTP listener, stop the
controller and choose:

```sh
model-preserve mirror http --dir ~/sovereign-mirrors/example --disable
```

Then explicitly configure at least one native transport as described in
[persistent peers](persistent-peers.md). HTTP can be restored with `--enable`.
Either change is offline, retains copies/caches/accounting and clears standing
restart permission. It upgrades owner state to v4; older tools refuse rather
than ignoring a disabled transport. Existing v1/v2/v3 state and its policy
identities remain unchanged until this explicit configuration is selected.
Disabling HTTP serving changes no source-update/download permissions, starts no
router, and is not a privacy mode. It cannot stop an independently operated
static server or recall copies another operator retained.

```sh
model-preserve mirror run --dir ~/sovereign-mirrors/example --public --seconds 3600
```

This is a fresh finite manual public grant, at most 24 hours. It refreshes source
metadata, selects at most 1,000 exact cached candidates in deterministic
mirror-specific order and admits only fresh followed-source selections. Failed
admissions retain a reason and require explicit `retry`; budget refusals are
[deferred](#budgets-that-defer-failures-that-wait) instead. A full
1,000-selection ledger refuses new intake while continuing existing retries and
verification; removed tombstones also occupy ledger slots. Status reports
capacity. Retain that ledger and use a separately configured state directory for
additional intake rather than erasing deletion/accounting history. There is no
default catalog or compulsory Foxlight key/service. Existing verified retained
models remain available when catalogs expire, disappear or
[withdraw them](#catalog-withdrawal-is-advisory-takedown-is-yours); a withdrawal
stops serving only if you follow withdrawals. Catalogs still decide discovery: a
withdrawn entry is not newly admitted, and a pending one is not fetched. A completed pending local or v5 source capture can be
recovered without its publisher once all original objects are present.
Receiving remaining objects still requires the original source freshness, route
permissions and bounded operation policy.

The `ready` receipt identifies a local listening port; it does not mean models
have finished downloading or that the port is publicly reachable. Use status.
With HTTP disabled, startup reports `port: null` and `http_enabled: false` for
the owned controller, without constructing an HTTP listener. Native publication
readiness remains a separate observation. Running with neither HTTP nor a
selected native transport refuses before starting byte workers or networking.
Startup reads and validates the selected policy under the owner lock, so a
completed configuration change cannot leave an old transport choice in effect.
Every cycle re-verifies retained closures, publishes objects before envelopes,
and serves only exact manifest/object paths and the peers document. There is no
upload, directory listing, admin HTTP endpoint, request-history log or implicit
proxy. Public hardlinks avoid duplicate model allocation; they are not an
integrity boundary. Clients independently verify exact identities, signatures
and file hashes.

Stop with Ctrl-C, SIGTERM, or your service manager. The process retains ownership
until byte work and actual HTTP handlers drain. Stop actively shuts down accepted
sockets, including incomplete request headers, before joining handlers. An OS
filesystem stall may delay that drain; cancellation does not interrupt the
filesystem. A forced process kill releases the kernel lock and stops its
in-process HTTP threads, but does not reset reservations or authorize a restart.
No separate native daemon is started.

Unattended serving requires a **separate** expiring restart grant, valid for at
most 366 days:

```sh
model-preserve mirror grant-resume --dir ~/sovereign-mirrors/example \
  --for 365d --confirm-resume
model-preserve mirror run --dir ~/sovereign-mirrors/example --resume
```

`--expires UTC_UNIX_EXPIRY` remains available instead of `--for`. This grant
binds directory identities, sources/model keys/terms, transports, limits,
listener, announcement and serving policy. Changes invalidate it. `--resume`
refuses without it, after expiry, clock rollback or durable pause/leave. **Do not
configure a service manager to replay `--public`**: that is a new manual grant on
each invocation. Use only `--resume` with the separate standing grant, as the
[service](#run-as-a-service) and the container do. The recipes do not create
users, mount disks or grant consent.

## Observe, stop serving, retain

Use `mirror run --observe` with the ordinary explicit `--public` or `--resume`
choice for a live JSON-lines activity feed. The initial startup receipt remains
first; additional `mirror_status` events contain `running`, `http_port` and
`native_workers`. Events are emitted at most once per second, plus a final
`running: false`/zero-worker event after owned work and listeners drain. The
final command receipt follows it. No peer/request history is collected.

An HTTP port describes the owned local listener. Native workers include
preparation, serving and draining; their count is not a reachable replica count.
Saved publication IDs/ports in offline status are historical data, not live
reachability evidence. The Python `run_mirror` API exposes the same typed feed
through its optional `observe` callback. Callbacks run synchronously, must be
short, and confer no permission; a callback failure stops and drains the role.

A trusted Python embedding host can supply `native_peer_runner=serve_peer` from
`foxlight_model_preservation.peer_runtime` to `run_mirror`. That host must own a
dedicated process group, provide its own parent-EOF lifetime fence, and confirm
the whole group has drained before reporting Stop. The adapter runs the qualified
native executable directly, so a frozen application need not emulate Python's
`-m` module launch. Native command helpers stay in their caller's group. This
programmatic choice is never read from cards, archives or source listings and
does not change explicit participation, profile checks, finite limits, original
evidence or operator retention/deletion. Ordinary callers retain the default
standalone subprocess supervisor; no Skulk dependency is introduced.

```sh
model-preserve mirror status --dir ~/sovereign-mirrors/example
model-preserve mirror pause --dir ~/sovereign-mirrors/example
model-preserve mirror resume --dir ~/sovereign-mirrors/example
model-preserve mirror revoke-resume --dir ~/sovereign-mirrors/example
model-preserve mirror leave --dir ~/sovereign-mirrors/example
model-preserve mirror pin --dir ~/sovereign-mirrors/example --manifest MANIFEST_SHA256
model-preserve mirror block --dir ~/sovereign-mirrors/example --manifest MANIFEST_SHA256
```

Status/plan read local state and authenticated cached listings. They contact no
suppliers. `controller_active` observes the kernel lock; it is not a public
reachability or independent-custody claim. Status includes original admission
policy, reasons, last verification, last cycle, UTC window labels, conservative
reservations and logical disk usage.

Pause stops public work; resume clears the pause but does not itself start a
listener or supply a missing restart grant. Leave also revokes restart consent.
Block stops new responses for that model, with in-flight chunk checks; shared
objects may remain served for another unblocked model. Every already reserved
response stays charged. Pin protects the retained copy from explicit prune.
None of these operations deletes models, public verification data or partial
work. `unblock`, `unpin` and `retry` are explicit matching controls. Retry keeps
the original trust, sources, policy, operation and remaining allowance; it never
refills the operation's spent credit.

A saved copy's terms and trust remain its original accepted policy. Re-following
with different keys does not silently rewrite retained model authority; adopt
the new grant explicitly with `mirror retry --adopt-source-grant`. Block a
retained copy explicitly if you no longer wish to serve it. A catalog withdrawal
is advisory and, like expiry, a budget shortage or a missing source, has no
deletion power.

## Budgets and windows

Disk admission counts regular logical bytes once per inode, including state,
source cache, retained objects, partial work and staging. Shared objects and
public hardlinks are not charged twice. New model admission checks missing
bytes plus 256 MiB headroom, both against the configured budget and observed free
space. It refuses new work at capacity; it performs no automatic eviction or
storage purchase. Admission cannot reserve space against unrelated writers or
supply a hard filesystem quota. Enforce hard limits with operator OS/provider
controls. The controller has no native torrent/IPFS blockstore in this release.

Ingress reserves bounded metadata headroom before first contact, then the
per-model object retry allowance before fetching objects, plus 32 MiB before each
source refresh. Object allowance scales to three complete copies plus 16 MiB,
capped by the reviewed maximum. The exact allowance is retained across retries.
These are intentionally conservative reservations, not received-byte counters.
They include unused and uncertain credit, survive crashes and are not refunded
on retry, deferral, withdrawal or prune. Selected HTTP response bodies are fully reserved
and fsynced before sending; interrupted responses keep the entire reservation.
Headers, TLS/TCP overhead and HTTP error responses are outside that body budget.
Upload caps are optional: without one, response reservations are still recorded
(for status), but uploads are never refused for volume. Native BitTorrent/IPFS
sessions keep their explicit per-session byte threshold and rate; uncapped,
each new session's reservation is always granted.
Daily/monthly windows use UTC; forward rollover resets only its own window.
Clock rollback refuses new credit rather than reopening an earlier window.

An optional UTC serving window is selected at init or with `mirror config`
using `--serve-start HOUR` and `--serve-end HOUR`; equal values mean all day and overnight ranges work.
Budget (when capped)/window/pause/grant refusal returns 503 with `Retry-After`
and an empty body. The server checks local policy between chunks. Metadata acquisition and
model object budgets remain distinct; no hard total wire quota is claimed.

## Delete only when you choose

Stop the controller and explicitly unblock its pin protection before physical
removal; keeping it blocked prevents serving and automatic re-admission:

```sh
model-preserve mirror block --dir ~/sovereign-mirrors/example --manifest MANIFEST_SHA256
model-preserve mirror unpin --dir ~/sovereign-mirrors/example --manifest MANIFEST_SHA256
model-preserve mirror prune --dir ~/sovereign-mirrors/example \
  --manifest MANIFEST_SHA256 --confirm-manifest MANIFEST_SHA256
```

Prune requires an exact confirmation, a blocked unpinned model and an idle service
lock. It verifies other retained manifests before deleting unshared objects;
shared bytes remain. Unknown store manifests refuse deletion. It writes and
fsyncs `prune.json` before effects. An interrupted prune blocks serving and
requires rerunning the same confirmed command; restart never completes deletion
implicitly. Do not delete the journal to bypass that fence. The completed
operator removal leaves a tombstone, preserving accounting/audit receipts and
preventing catalog updates from quietly re-downloading the removed model.

Do not attach an unmanaged static server directly to `public/` if you expect the
controller's live pause/grant/budget enforcement. A static host supplies its own
policy and quotas. Retain the complete state/software/trust and test recovery on
your actual filesystem. Ordinary HTTP hosting is visible and not anonymous.

## Slow recipients and upload reservations

The HTTP mirror reads storage in bounded chunks and writes the network in
16 KiB segments. A slow recipient can continue making progress without having
to drain a 1 MiB socket write within the 30-second socket timeout. A stalled
write still times out; worker concurrency stays bounded. During a slow transfer,
the handler rechecks serving authority between writes at least every 0.1 seconds
of active processing and at each disk-chunk boundary. A blocked write can delay
that check until it finishes or times out; controller Stop also interrupts owned
connections. There is no guarantee that bytes already buffered in the transport
can be recalled.

Each response reserves its full body allowance before any body is sent. A
disconnected, paused or revoked response retains that reservation; range retries
need allowance for their own remaining response. The counter is conservative
budget usage, not actual peer receipt or wire traffic. None of these events
deletes retained models.
