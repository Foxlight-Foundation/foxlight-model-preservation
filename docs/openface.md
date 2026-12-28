# OpenFace discovery, downloads and sharing

This document describes the **unreleased source preview**. OpenFace discovery
requires a matching owner that advertises `openface_discovery`; older owners
keep their existing Find controls. No app or Store update is published by
building this source.

## Search and review in Find

In a new Library, [Use all sources](sovereign-desktop.md) includes
**Also search → OpenFace**. You can also choose it separately.
Enabling it permits search words and metadata requests to the selected catalog.
The source defaults to `https://openface.co`; configure a different credential-free
HTTPS base under **Settings → Search sources and privacy → Search OpenFace**.
Saving an address contacts no endpoint and enrolls no witness key. Requests use
the existing pinned-DNS connection policy without redirects, environment proxies
or credentials. Plain HTTP/private addresses are not enabled by these controls.

Find groups repository claims in one card across Sovereign, Pirate Face,
OpenFace and Hugging Face. Each exact version, subset and saved capture keeps
its own evidence. **Keep a copy** opens the save review for the usual
selection. **Versions and files** lets you inspect other copies and select
a specific archive or variant. Discovery and review alone cannot start a
download, join a swarm, enable sharing or report availability.

Online search reads one bounded model page at a time. **More OpenFace versions**
requests the next page explicitly. A review resolves the exact previously
observed revision, subset/part, prefixes and v1/v2 hashes; the current repository
endpoint cannot substitute a newer entry. The adapter fetches only constructed
catalog and torrent-document paths on the selected source. WebSeeds, trackers,
links and DHT hints in returned records are not contacted.

**Search saved listings only** sits beside the search controls. It pauses
online searches and mirror refreshes without changing your source switches.
You can search previously saved repository and subset names and review
cached OpenFace results even with online search disabled. Clearing the
checkbox resumes searches for words still in the box. Pasted links and local
paths keep their own privacy rules.

A cached review rechecks both original documents and the current witness policy. Observed counts retain their
date and may be stale. Full-copy reports, partial-copy reports and aggregate
replication are distinct; aggregate replication can be composed of partial peers
and is never displayed as a full-copy count. Missing counts remain unknown.

The private cache retains at most 32 records and 32 MiB of response data, plus
small index/scratch overhead. It stores original entry/torrent bytes, validates
their digests on read and isolates catalogs by source. Eviction affects metadata
only. **Clear saved OpenFace metadata** cancels outstanding requests and requires
them to finish stopping before erasing records. It never deletes a saved model.
An evicted selection requires an explicit fresh search/review; offline lookup
never falls back to the current remote entry.

The adapter's default operation limit is 25 seconds, with five-second socket
timeouts and a shared 16 MiB metadata allowance. Search responses are capped at
2 MiB, entry/torrent documents at 8 MiB each, pages at 100 entries and offsets
at 10,000. Cancellation/deadline checks span connection attempts and body reads.
OS DNS resolution and filesystem stalls remain uninterruptible. New query,
opt-out and owner close cancel outstanding OpenFace requests cooperatively;
late browser replies cannot replace a newer query. No partial response becomes
an accepted candidate.

## Paste a model link

Copy a model link from OpenFace and paste it in **Find**. With OpenFace
search on, the standalone app checks that model directly with the configured
catalog. It sends the model name and archive part only. Other search sites
do not receive the query. Extra link parameters or a fragment can prompt
**Check on OpenFace** before the lookup. The address itself stays local.

An OpenFace share link such as `https://openface.co/?repo=model%2Fexample%2Fdemo`
usually identifies a model and optionally a `subset`. It does not freeze the
revision at the time the link was copied. Find shows the exact version
listed when it checks the link. A link with a full 40-character commit in
`revision` or `rev` must match that commit. A part is labeled separately.

Choose **Keep a copy** to review that selection, or **Open in Library** if
you already saved that exact archive. **Versions and files** includes the
full revision, files and a separate search for other versions. Changing the
catalog, editing the link or switching to saved listings discards the old
result. Saved-only mode can show one unambiguous previously checked version
from that catalog. It never contacts the catalog or starts a download.

## Keep a copy

The standalone owner advertises this path with the boolean `openface_swarm`.
**Use all sources** includes **OpenFace peer downloads**. You can change
this under **Settings → Search sources and privacy**. Leave it on only if
you are comfortable with public BitTorrent
peers seeing your internet address. This is separate from search, other peer
networks and sharing. Search and peer downloads must both be on to use
OpenFace peers. **Search saved listings only** stays read-only.

When you select an archive, Sovereign checks its documents and asks Hugging
Face about that exact revision. If the selected files match, it tries the
original host first. A different file or access refusal stops the review.
If the version cannot be confirmed because the host no longer lists it or
is unavailable, the review requires your acknowledgement before saving.
The copy records the selection, document fingerprints and origin decision.
A recorded fingerprint identifies bytes. It cannot establish authorship.

For [a Hugging Face selection](sovereign-desktop.md#hugging-face-as-a-source),
Find can include up to four matching OpenFace selections from the enabled
catalog. The owner checks the repository and exact revision before adding a
route. It obtains the archive documents only if the route is needed, checks
the pinned identities and requires matching path, size and SHA-256 for each
file. Native sessions use the original torrent info and piece layers with
outer network hints removed. No gateway WebSeed or tracker from a listing is followed.

### Ask OpenFace for more peers

The first-browse **Use all sources** choice includes this switch. Otherwise
it stays off until you choose it. In **Settings → Search sources and privacy**,
turn on OpenFace search and **OpenFace peer downloads** with the standard
catalog to see it. The managed Library shows the choice under **Peer downloads**
on a host that supports it. Turning off OpenFace peer downloads clears the choice.

A tracker is a directory of peers. If a save needs OpenFace peers, this
choice lets Sovereign ask `tracker.openface.co` for addresses. That service
can see the requesting computer’s IP address, the torrent identifier, a peer
identifier, port and transfer counts. Peers can learn the address too.
The tracker does not receive your files. Searching, reviewing and switching
the option on do not make a tracker request. Switching it off cannot recall
information that has already been sent.

Sovereign still uses its own signed mirror and listing cards, including
cards distributed over Nostr. OpenFace peers can be absent from those
listings. With this option off, public OpenFace peer downloads can still
use the BitTorrent DHT. Tracker access never enables sharing or rescue requests.

The receiver closes before packing the verified copy. Saving never enables
sharing. Availability depends on matching bytes and reachable suppliers.

## Share from Sovereign

In a matching standalone app, open **Sharing → OpenFace → Add a model**.
Only backups you already share through **Help keep models available** with
BitTorrent enabled are eligible. Turning that switch on does not opt any
model into OpenFace. Older owners without `openface_sharing` keep their
existing controls.

1. Choose **Check for a match** beside a model. With Search OpenFace off,
   Sovereign uses saved listings only. With it on, the selected repository
   name goes to the displayed catalog. If several archives match the same
   revision, choose the part you want to review.
2. Check the file count, size, public exposure, upload limits and end date.
   **Files and details** lists the matching files. Only **Share on OpenFace**
   approves them. The mirror briefly restarts to apply the change. Peers
   can see your IP address and which model you share. Missing files are
   never downloaded.
3. See **Checking**, **Sharing**, **Paused** or **Check failed** beside each
   choice. Sharing means a checked offer in the local session. It does not
   promise a reachable peer or a download. **Files and details** shows your
   shared files even after you clear search history. Choose **Stop** beside any entry,
   or **Stop all on OpenFace** for several. A stopped choice needs a new
   review. The saved files and independent sharing permissions remain.

Approval binds the exact held public manifest, catalog evidence, file
mapping, current policy and this owner's review. The owner rechecks these
after the controller drains. Sharing can resume under the existing community
consent until it expires. Renewing that consent or turning it off clears
OpenFace approvals. A withheld or ineligible model cannot serve. Stopping
also works after clearing the search cache. It withdraws authority immediately,
with the native session reconciling cooperatively. Buffered data can still
arrive. Identical files may still be offered under a separate permission.
The [operator limits](#operator-preview-share-an-exact-held-copy) also apply.

## Witness evidence

`openface_witness.verify_witnesses` implements the closed Go manifest/v1 digest
and legacy/v2 Ed25519 witness domains at
[OpenFace v0.5.1](https://github.com/openface-ai/openface/tree/74647592937bb662343e095d93c2b694445bafac/pkg/manifest).
This digest is distinct from Sovereign signed identities. It includes Go's
field order, omitted empty fields, HTML escaping and UTC whole-second creation
time. OpenFace excludes attestations and editorial summary/tier changes from
that digest. Unknown signed-profile fields refuse rather than being silently
projected out. At most 32 attestations are processed; bad signatures, weak or
noncanonical keys/points and a present invalid v2 signature refuse review.

Legacy signatures authenticate the manifest digest, not the witness's claimed
name or date. Their display uses the key fingerprint. V2 additionally binds
the witness name and UTC whole-second signing time. Neither form establishes
upstream authorship, runtime safety or permission to execute repository code.

The default review enrolls **no keys**, including keys embedded in the response,
upstream defaults and environment settings. A mathematically valid signature is
reported as unenrolled. Programmatic callers can supply a separate
`WitnessPolicy(keys=(...), threshold=..., revoked=(...))` for metadata witnesses.
Only distinct enrolled, non-revoked keys count; failure to meet a requested
threshold refuses review. It confers no model-publisher or execution authority.
This role never changes an existing Sovereign trust profile.

`openface_find.search` and `lookup` expose the same read-only contracts for
adapters, with `OpenFaceSelection`, `OpenFaceCache`, `TransferPolicy` and
`OperationControl`. `OpenFaceCandidate` retains exact original documents;
its review pages file metadata explicitly instead of truncating the inventory.
Dataset discovery and unnamed prefix-only scopes remain unsupported.

## Offline inspector

The source preview accepts a local OpenFace API **repository entry** (JSON
with a `manifest` field) and the matching hybrid `.torrent` file. Select the
expected repository and full revision yourself. The current entry for a
repository may change. A different revision requires a new review.

From this checkout, with both files already available, run

```sh
uv run model-preserve openface-inspect hexgrad/Kokoro-82M \
  --revision f3ff3571791e39611d31c381e3a41a3af07b4987 \
  --entry entry.json --metainfo archive.torrent
```

The inspector itself is offline. Installing the Python environment can
require network access. With the optional BitTorrent dependency installed,
add `--native` to compare both torrent identities and the native file table,
including original indices across padding. This creates no peer session.

## Reading the result

A successful JSON receipt reports the declared file count and size, hashes
of both input documents, and the v1 and v2 hashes of the exact torrent info
bytes. The two documents can change independently of the torrent identity.
Keep both originals. The inspector compares the file table, paths, sizes,
alignment padding, v2 file tree and piece layers. It checks one-block file
roots against the listed SHA-256. A larger file's full SHA-256 cannot be
derived from the torrent's Merkle root.

`metadata_consistency_only` means the inputs agree on the checked fields.
The inspector does not authenticate witnesses, confirm publisher identity,
check model bytes, choose a source or authorize any transfer. It ignores
tracker and web download hints. No account, GPU, Skulk service or OpenFace
daemon is needed.

## Supported scope

The input is a model archive using `openface.manifest.v1` and the
[OpenFace hybrid packing layout](https://github.com/openface-ai/openface/blob/74647592937bb662343e095d93c2b694445bafac/spec/CANONICAL_PACKING.md).
Sovereign checks paths one component at a time, so `a/b` comes before
`a.txt`. An absent or empty `packing_version` and explicit `1.0` use the
legacy layout. Version `1.1` numbers padding by real file position and
pads the last file of a multi-file archive when needed. An explicit
version is part of the witness digest. Unknown versions fail review.

[Pirate Face 1.2](https://github.com/pirateface/pirateface_cli/blob/3ecb138ecd766d6b18471d61eaf8f522c7670bcb/docs/PACKING_SPEC.md)
numbers padding by the number of pads emitted. Empty files and files
ending exactly on a piece boundary can therefore give identical content
different torrent identities. Retain each source's original metadata.
Only verified pieces of held files are eligible under a sharing grant.

The inspector accepts power-of-two piece sizes from 16 KiB through 256 MiB
for packing 1.1 and through 32 MiB for older archives.
The command and Python inspector limit each input to 8 MiB and support up to
10,000 real files, 20,000 total rows and 128 declared include prefixes.
Unsupported layouts, datasets and differing selections stop inspection. No file
subset is guessed.

For a subset or numbered partition, explicitly select every declared scope
field as well as the full repository revision. Scoped entries currently need
a canonical nonempty subset label; unnamed prefix-only entries are unsupported.
For example, a local entry
declaring `weights-p002-of-004`, part 2 of 4 and the literal prefix `weights/`
requires these additional arguments:

```sh
--subset weights-p002-of-004 --part-index 2 --part-total 4 \
  --include-prefix weights/
```

Repeat `--include-prefix` for multiple prefixes. OpenFace prefixes are literal:
`weights/` selects paths within that directory; `weights` also matches a
filename beginning with those characters. The inspector checks every listed
file against the declared prefixes. Empty, unsafe, duplicate or noncanonical
declarations are rejected. Omitting scope arguments selects an unpartitioned
repository entry and refuses a subset or partition instead of substituting it.
The Python API uses `subset`, `part_index`, `part_total` and `include_prefixes`.

The receipt retains these scope fields and both original document digests.
It checks only the selected archive: it does not establish that other parts
exist, that the original repository is complete, or that the model will run.
Witness authentication and all transfer/sharing permissions remain separate.

To reproduce the local checks with synthetic metadata, run
`uv run pytest tests/test_openface*.py`. Add `--extra bittorrent` to
`uv run` to include the optional native comparison.

## Optional cross-client regression harness

The [isolated native harness](../tests/native/openface/README.md) reproducibly
builds a pinned OpenFace Go packer/peer and exchanges synthetic full, subset
and part archives with Core's libtorrent adapter in both directions. It runs
only with an explicitly selected local test binary. Normal tests never fetch
the Go sources or launch that process. The dedicated CI workflow exercises
the same loopback profile on Linux, macOS and Windows.

An [optional two-client test](../tests/native/pirateface/README.md) checks
full and selected PMF restores against OpenFace and Pirate Face together.

The harness covers real corrupt-piece traffic, receive-only behavior under a
competing reader, cancellation, conservative failed-attempt allowances,
immutable object mappings, shared upload accounting and bounded teardown.
Core HTTP recovery is exercised independently. OpenFace's upstream per-file
Go cancellation remains limited; ending the entire isolated engine is a
separate lifecycle check. See the harness record for exact bounds.

The Find regression uses a real Go peer over loopback, saves synthetic
files through the standalone owner, exports a kit and restores each file
in a fresh library. Public network performance, managed downloads and
installed app qualification are outside this test.

## Operator preview: share an exact held copy

Core's unreleased operator API can share files that a mirror already holds in
an explicitly reviewed OpenFace archive. It neither acquires missing files nor
reports availability to OpenFace. OpenFace is off by default, independent of
Sovereign and Pirate Face. Public peers can see the mirror's address and the
torrent it participates in. This does not provide anonymity.

Stop the mirror before configuring or approving. With the `bittorrent` extra,
`mirror transports --dir MIRROR --openface --confirm-public-transports` allows
this transport. This command replaces the native transport configuration;
also name any other transports and limits you intend to keep. It starts no
network session and clears the restart grant.

Keep the original entry and metainfo from a reviewed catalog response, plus
its exact `OpenFaceSelection` JSON (repository, full revision, scope/prefixes
and both infohashes). Review them against the held Sovereign manifest:

```sh
model-preserve mirror openface-share --dir MIRROR --manifest MANIFEST \
  --selection selection.json --entry entry.json --metainfo archive.torrent \
  --source https://openface.co
```

The offline receipt includes `plan_id`, `binding_id`, `policy_id`, mapped file counts and
public-peer consequences. To approve that exact review, repeat the command
with `--expected-plan PLAN_ID --expected-policy POLICY_ID
--confirm-public-peers`. A changed plan or policy refuses approval. A fresh
explicit run or restart grant is required before uploading begins. The Python
API provides the same `prepare`, `approve` and `withdraw` operations in
`openface_sharing`; no download permission is inferred from this choice.

Every mapped path, length and SHA-256 must belong to a held member with the
exact repository and revision. Unheld files stay unmapped. Core checks original
metadata and witness mathematics without enrolling keys, then checks actual
torrent pieces before offering them. A partial archive can offer only complete
verified pieces of its held files. No model-publisher or execution authority
is granted. Outer tracker, WebSeed and bootstrap hints are stripped from the
native OpenFace transport; both original documents are retained unchanged.
The torrent's exact info bytes and v1/v2 identities are preserved. The ordinary
native session's public DHT/discovery remains subject to the explicit transport
choice; the loopback test profile disables it entirely.

Identical Pirate Face/OpenFace mappings use one handle and one upload counter
inside the existing persistent session. `mirror openface-withdraw --dir MIRROR
--binding BINDING_ID` disables that binding without deleting held files or
invalidating other providers' restart authority. The watchdog removes its
permission between controller ticks. If another permission covers exactly the
same files and routing, the handle continues. A smaller remaining mapping stops
until rebuilt; withdrawing Pirate Face routing hints also forces a rebuild.
Cooperative checks cannot retract already buffered traffic.
While reconciliation is busy, the watchdog pauses uploads instead of waiting
behind controller metadata or filesystem work.

Original metadata and disabled bindings remain in a finite private store:
32 bindings and 32 MiB of document data, charged against mirror disk limits
with write headroom. Withdrawal does not free a slot. Re-enabling requires a
fresh explicit review and invalidates restart authority. A monotonic local
decision counter ensures an earlier review cannot undo a
later withdrawal, including during metadata writes. Owner-state v9
expresses these choices; older owners refuse it. Unused OpenFace fields do not
change older wire encodings or policy IDs. Signed archives, kits and public
listing schemas are unchanged. OpenFace gateway publication and heartbeat are
not implemented by this preview.
