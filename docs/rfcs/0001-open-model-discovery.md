# RFC-001 · Open Model Discovery

**Draft 0.2** · 27 December 2026 · Foxlight Foundation · Apache-2.0
**For review** · No deployed OMD wire contract. Independent implementations and co-authors welcome.

**Remove Foxlight, the model hub, the original publisher and the largest directory. Can a new user still find a model by name, verify its history and recover its files? Can a new publisher still make another model discoverable?**

Open Model Discovery (OMD) proposes a way for independent peers to answer both questions. Any participant can build a searchable catalog from public evidence, sign it with their own key and tell other peers where to find it. Readers combine catalogs locally and decide which capture signers and curators to trust. No common operator has to approve a publisher, issue an account or agree on a global list.

A working network needs a way in, surviving evidence and reachable copies of every selected file. A user can start with an address from another participant. No bootstrap contact has to be trusted to authenticate model files. A clean install with no contacts, no reachable network and no imported data has no way to discover anything.

**What works today.** The [loopback experiment](../../tests/test_omd_exchange.py) exercises a fresh reader, a peer that supplies only an address, and a previously unknown catalog publisher. It restores a synthetic capture separately from two replicas after deleting the source store. A second test publishes a new capture while the original source is absent. A reader finds it even when the first contact omits it. Both routes run on one machine. Public discovery, independent operators and sustained availability still need field testing. Sovereign already supports [mirror discovery](../mirror-discovery.md) under its own protocol. This RFC does not change that protocol.

[Walkthrough](#1-start-with-one-recovery) · [Identifiers](#2-know-which-identifier-you-have) · [Catalog sync](#3-publish-and-sync-a-snapshot) · [Recovery](#5-resolve-evidence-and-recover-files) · [Test suite](#9-redundancy-and-recovery-tests) · [Fixtures](#11-run-the-existing-fixtures)

## 1. Start with one recovery

A researcher gets a contact address from another archivist. The contact returns several possible catalog addresses. The researcher already has the public key of a capture signer they trust. They have no model ID, catalog key or preloaded search results. Here is what happens when they want a particular model.

| Step | What the client reads | What it can now say |
| --- | --- | --- |
| Sync | A publisher's signed index of catalog files, called a **head**, and the files it lists, called **chunks** | “This publisher listed this model.” |
| Search | The local index, with networking disabled | “This name matches. Here is its exact manifest ID.” |
| Inspect | The signed manifest and any available offers or curator observations | “These files belong to this capture. Here is who signed it and what evidence supports its origin.” |
| Decide | Local trust settings, terms and the user's transfer choices | “This source and transfer method are permitted.” |
| Recover | Every file in the selected manifest, including dependencies and notices | “All required lengths and SHA-256 digests match.” |

If the original holder disconnects after sync, **keep the search result**. Show the last observation and try other permitted routes. If the tokenizer is missing everywhere tried, report the incomplete recovery and name the missing file. Never substitute another revision with a similar name.

### Choose a role

| I am building… | Start here | I can skip… |
| --- | --- | --- |
| An offline catalog reader | Import a snapshot, validate its head and chunks, search locally (§§2–4) | A public server, DHT and model transfers |
| A publisher or static mirror | Publish a snapshot and its supporting evidence, or copy an existing one unchanged (§§2–5) | Intake from strangers and storage of weights |
| A recovery client | Add manifest verification, local policy and exact file recovery (§5) | Serving, announcing and public intake |
| A peer transport | Implement the BitTorrent and DHT bindings (§6) | Running a central directory |
| A curator or volunteer relay | Add observations or collect and republish listings (§§7–8) | Becoming a mandatory trust authority |

### Join without asking a directory for permission

**Reader.** Start with contacts from independently chosen participants, for example a university archive and a community mirror. Request `peers.json` and/or `catalog/head.json` at each base. A contact may serve only introductions. A catalog can also serve its own peer list. A missing peer list does not invalidate a head. An empty reply, omission, timeout or expired head at one source MUST NOT suppress another source. A user can supply a new address at any time. No default contact or publisher key is mandatory.

**Publisher.** Generate a catalog key locally. Choose public captures, publish the snapshot in §3 and give the base URL to peers. A reachable publisher can introduce itself directly. A participant behind NAT can arrange for another peer to retain the evidence and publish an independent snapshot. A signed offer alone cannot create a route to unreachable files.

**Peer exchange.** An introduction is an untrusted, replaceable list of candidate service bases. A peer can publish the following document under `peers.json` without a key or an inventory.

```json
{
  "schema_version": "omd.peers.v1",
  "bases": ["https://archive.example.org/omd", "https://mirror.example.net"]
}
```

For this experiment use at most 64 KiB, exactly these two fields and up to 32 distinct ASCII HTTPS URLs, each at most 2,048 bytes, without trailing slash, credentials, query or fragment. Plain HTTP on loopback is confined to isolated tests. Apply §10 before each connection. By default visit at most 32 bases in two referral hops, deduplicate normalized URLs, reserve capacity for each user-supplied contact and stop on a total deadline. Never forward secrets or let a referral enroll keys. Publish only opted-in service bases. Never expose a private address book or automatically republish addresses learned from clients.

A discovered key identifies a candidate catalog. First contact can be misleading. Keep the publisher identity with each result, check any existing pins and allow the user to compare independent views. A hostile peer can hide records or flood a neighborhood with invented identities. Bounded traversal and multiple independent routes reduce exposure. No participant can prove a search found every copy in the world.

### What counts as decentralized

A deployment claiming decentralized discovery and recovery MUST demonstrate the live tests in §9 across independent operators. Repeat after removing every default contact and the original publisher. The surviving network must accept new publications, refresh its own catalogs and recover existing captures without the missing parties' signing keys. A centralized service behind many mirrors still fails if only that service can update the shared index.

**Remaining dependencies.** The HTTPS experiment uses whatever DNS, certificate authorities and network routes the participants choose. Separately operated peers can still share a registrar, cloud account or CA. Name those dependencies in the report. A successful HTTPS exchange cannot establish that recovery survives loss of DNS or the public certificate system. The trackerless case must be measured separately.

### Status and scope

This revision builds on [Draft 0.1](https://github.com/Foxlight-Foundation/foxlight-model-preservation/blob/a3a5024188abbb3aef7dfc2e58ced3fbdd03a9cc/docs/rfcs/0001-open-model-discovery.md) and the existing [Portable Model Preservation v1 contract](../protocol.md). It leaves preservation manifests, signatures, stored objects, recovery kits and existing [followed-source update verification](../discovery.md) unchanged. An OMD head cannot replace a required TUF update check.

**Changes for reviewers.** This proposal separates reader and transport roles, adds digest-addressed exchange paths, defines snapshot retry behavior and makes independent failure tests explicit. The five fixtures retain the Draft 0.1 examples with an added outer BEP 44 signature. Their field names remain documented for comparison.

The minimum live exchange uses the introductions in §1, signed snapshots in §§2–3, local search in §4 and recovery in §5. A recovery claim requires the applicable tests in §9. The first live profile uses HTTPS. BitTorrent, relay intake and curator services are optional. Report exactly which ones were exercised. SQLite is an implementation example.

Uppercase requirement words follow [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) and [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174). They describe the **proposed** behavior of each role. Sections marked **Open** have no interoperable wire format yet. New wire conventions in this draft need review and fixtures before release.

## 2. Know which identifier you have

A preservation manifest describes one selected set of files. A signed envelope wraps a payload and its signatures. A catalog record is a compact summary that points back to those objects.

| Identifier | Compute it over | Use it to answer |
| --- | --- | --- |
| `manifest_id` | SHA-256 of the exact canonical manifest payload | Which capture did the user choose? |
| `evidence_id` | SHA-256 of the canonical JSON of a complete signed envelope | Which signed statement did I receive? |
| File SHA-256 | Exact file bytes | Did I recover the right file? |
| Chunk SHA-256 | Uncompressed canonical JSON Lines, including the final LF | Did I download the chunk named by the head? |
| Torrent infohash | The bencoded `info` dictionary, using the torrent version's algorithm | Which swarm can I ask? |
| Metainfo SHA-256 | The entire original `.torrent` file | Did I get the exact metainfo the mapping named? |

Two people can sign the same manifest payload. They produce the same `manifest_id` and can produce different `evidence_id` values. Conversely, two captures can contain identical weights but different dependencies or terms and therefore have different manifest IDs. Deduplicate file bytes by file digest. Keep the captures and their evidence distinct.

### Verifying signed objects

1. Apply size limits before parsing. Reject duplicate keys, invalid UTF-8, unsupported versions and ambiguous fields. Use [RFC 8785 canonical JSON (JCS)](https://www.rfc-editor.org/rfc/rfc8785). Signed payload bytes MUST already be canonical. Preserve the received signed envelope.
2. Check the expected [DSSE](https://github.com/secure-systems-lab/dsse/blob/master/protocol.md) `payloadType` **and** its matching payload schema. Verify Ed25519 over DSSE v1 pre-authentication encoding using byte lengths. Verify the exact decoded bytes before acting on the claim.
3. Derive `ed25519:` followed by lowercase hexadecimal SHA-256 of the raw 32-byte public key. Match the derived fingerprint, role and signature. A valid signature establishes which key signed the claim. Only independent enrollment can grant authority for a role.
4. Verify the referenced digest and the selected manifest ID wherever applicable. Enforce role, time, sequence and local revocation rules before changing state.

OMD uses 64 lowercase hexadecimal characters for SHA-256 in JSON, standard padded base64 for new Ed25519 keys and DSSE binary fields, and integer UTC seconds for time. Counts, sizes, sequences and times MUST be integers from 0 through 9,007,199,254,740,991. Pointer fields have the same range even when stored in eight bytes. Existing preservation objects retain their own decoding rules.

The preservation manifest keeps `application/vnd.foxlight.model-preservation.v1+json` and `foxlight.model-preservation.v1`. For OMD signed objects substitute the suffix below into `application/vnd.open-model-discovery.<suffix>+json` and `omd.<suffix>`.

| Suffix | Signer and content | Status |
| --- | --- | --- |
| `catalog-head.v1` | Publisher signs one catalog generation | Vector 4 |
| `evidence.holding.v1` | Holder offers a manifest until an expiry time | Vector 1 |
| `evidence.curator-attestation.v1` | Curator records a scoped origin observation | Vector 2 |
| `evidence.torrent-mapping.v1` | Mapper binds a manifest selection to torrent files | Open schema |
| `evidence.withdrawal.v1` | Authorized signer withdraws a specific claim | Open schema |
| `evidence.key-transition.v1` | Authorized keys describe rotation or revocation | Open schema |

Use the actual role fields. Holdings carry `issuer_key_id` and `issuer_public_key`, attestations use `curator_*`, and heads use `publisher_*`. A key transition need not concern a model. A head covers many models.

## 3. Publish and sync a snapshot

### 3.1 Build the chunks

For a minimal interoperable experiment, each `omd.model-summary.v1` line has exactly four fields. This example comes from the [public preservation fixture](../../examples/conformance/v1.json), formatted here for reading.

```json
{
  "schema_version": "omd.model-summary.v1",
  "name": "fixture",
  "manifest_id": "68cee7acba51b5857d06a1a09aff78f17fbef7703e3592357aa1cb4aef940142",
  "manifest_evidence_id": "3d896fd69ce8677de0089f4cafac172e20d0adeb631473b1ce51314f95897e58"
}
```

Publish at most one row per manifest per snapshot. `name` is the manifest's name (1–200 Unicode code points). Treat it as a hint until verified. Both IDs must be full lowercase hex SHA-256 values as defined in §2. `manifest_evidence_id` identifies the chosen signed manifest envelope. The publisher can change without changing the record. Merge matching manifest IDs for display while retaining distinct evidence IDs and source identities across publishers.

**Keep availability separate.** A publisher can renew the head, a peer can change address and a holder can renew an offer without rewriting any summary. At 256 uniformly distributed buckets, 500 changed rows touch about 220 buckets in expectation, calculated as `256 × (1 − (255/256)^500)`. Embedding short-lived offers could make routine renewals expensive. Measure actual refresh bytes before choosing an incremental offer format. The older, richer `omd.catalog-record.v1` in vector 3 remains an encoding example (§5.1).

Use the following recipe for the 256 logical buckets. The first byte comes from hashing the **ASCII hex string** again. The example above belongs in bucket `e4`. The older vector 3 starts with `4f` and belongs in bucket `96`.

```python
from hashlib import sha256
import rfc8785


def bucket(manifest_id):
    return sha256(manifest_id.encode("ascii")).hexdigest()[:2]


def chunk_bytes(records):
    ordered = sorted(records, key=lambda row: row["manifest_id"])
    return b"".join(rfc8785.dumps(row) + b"\n" for row in ordered)
```

Validate IDs, bucket membership and uniqueness before encoding. Sort records in ascending ASCII order. Each line ends with one LF, with no BOM, CR or extra blank line. Omit empty buckets from the head. On a complete snapshot, an absent bucket is empty.

Canonical JSON preserves array order. Never reorder arrays in received evidence. Identical chunk bytes permit shared swarms. Different publisher policies can still produce different chunks.

### 3.2 Publish the head last

For the minimal exchange, sign a canonical `omd.catalog-head.v1` payload with these required fields only.

| Fields | Meaning |
| --- | --- |
| `schema_version`, `publisher_key_id`, `publisher_public_key` | Exact schema name and signing identity from §2 |
| `seq`, `issued_at`, `expires_at` | Increasing sequence per publisher, valid when `issued_at <= now < expires_at`. Reject a lifetime over seven days. |
| `projection_policy_id` | Lowercase hex SHA-256 of the ASCII string `omd.model-summary.v1` for this experiment. Reject other policies in this reader. |
| `record_count`, `chunks` | Sum of the counts and the complete array of nonempty descriptors |
| `bucket_urls`, `deltas` | Both empty arrays for the minimal exchange. No redirects or deltas are required. |

Use one publisher key for this head. Include exactly `payloadType`, `payload` and a one-element `signatures` array containing `keyid` and `sig` in the DSSE envelope. A publisher can issue fresh heads over unchanged immutable data. Every renewal, including an expiry-only change, MUST advance the sequence. A replica can issue its own head even when the original publisher disappears.

Each nonempty chunk has a unique two-hex-digit `id`, positive `record_count`, `size_bytes` and `sha256`. Include `torrent_v2` when advertising the swarm binding. Order descriptors by ID. Hash and count the **uncompressed** bytes. HTTP gzip is a transport choice.

The descriptor below comes from vector 4, which exercises the earlier record policy and optional torrent binding. Do not combine its digest with the four-field example above.

```json
{
  "id": "96",
  "record_count": 1,
  "sha256": "192c195d5d53da8c2d83526cc9473cfbb2a1ed09e08cbd33eb58303fcfe86dd9",
  "size_bytes": 1183,
  "torrent_v2": "7e0d7ab4dcadb74f449e743e4691d0718c1ce6b62441c8febd1fe60c187a5b6c"
}
```

Publish immutable objects first, check that they are retrievable, then publish the signed head. Retain prior objects long enough for in-flight readers. A mirror copying the signed generation needs no publisher signing key. A mirror changing a record publishes its own head.

### 3.3 Install one complete generation

Keep state per publisher key. A publisher needs a separate key for each independent head stream under the fixed DHT salt.

1. Authenticate the head and check its time window. Check any DHT binding in §6. An expired head can describe an archived snapshot. Never present it as current.
2. Compare with durable state. A lower sequence is stale. Equal sequence and identical signed payload is a retry. Equal sequence with different valid payloads is a conflict. Quarantine the competing versions and flag the publisher. A rewrapped identical payload still has to satisfy any exact envelope reference.
3. Validate the descriptor list and total counts. Stage the new generation. Reuse only chunks matching the requested digest and size. Validate every fetched chunk's size, hash, line encoding, schema, ordering, IDs, bucket membership and count.
4. Atomically switch the index and committed sequence after all checks pass. On failure keep the previous generation, label its age and retry another permitted source. Track pending heads separately so a failed transfer can be retried. Never mix generations or advance committed state on a pointer alone.

A fresh installation cannot infer that the first valid unexpired head it sees is the newest one. Report its timestamp and compare independent sources where available.

## 4. Search without sending a query

Once a snapshot is installed, searching it MUST work with networking disabled. A query must not trigger remote autocomplete, analytics, lazy chunk downloads or a background lookup of a matching ID. Sync, remote search, evidence retrieval and model transfer are separate actions with separate disclosure.

The four-field summary supports name search and exact ID lookup. For richer metadata, import the example in vector 3 or index verified manifest fields. Never silently initiate a network request to fill in missing fields. For a small implementation, create a fresh SQLite FTS5 index per staged snapshot. This example stores its own indexed text. Keep signed objects and trust decisions separately.

```sql
CREATE VIRTUAL TABLE models_fts USING fts5(
  manifest_id UNINDEXED, name, origin_repository, format, licence_hint, workloads,
  tokenize='unicode61 remove_diacritics 2'
);
INSERT INTO models_fts VALUES (?, ?, ?, ?, ?, ?);
SELECT manifest_id, name FROM models_fts
WHERE models_fts MATCH ? ORDER BY rank, manifest_id LIMIT 50;
```

Bind each value. For a simple search box, split on whitespace, double embedded double quotes, wrap each term in double quotes and join terms with ` AND `. Handle an empty query separately. SQL parameter binding alone still lets FTS interpret punctuation as query syntax. For an [external-content index](https://www.sqlite.org/fts5.html#external_content_tables), rebuild after bulk import and maintain it on later writes.

A useful result might read **“Origin observed by one curator you follow · Last offer expired yesterday · No files checked yet.”** Keep publisher, origin, availability, verification and license information separate. Expiry changes availability, never the identity of a saved copy.

## 5. Resolve evidence and recover files

### 5.1 Resolve a selected row

After the user authorizes evidence retrieval, try permitted sources that listed the ID. Request `manifests/<manifest_id>.json` at that same base. Check the canonical envelope against `manifest_evidence_id` and verify the payload against `manifest_id` under the user's capture trust. Compare the signed name with the displayed hint. On mismatch, flag the source and require a fresh selection. After the authorization checks in §5.3, the same base is a candidate store for `objects/sha256/<file_sha256>`. Missing objects can be supplied by other permitted stores. A metadata-only catalog should introduce serving peers independently through `peers.json`. Do not treat a matching summary as proof of custody.

### Reading the earlier vectors

The record in vector 3 uses the field name `sha256` for different things. Interpret it by `kind` when reading that fixture.

| Reference | Expected value | How to check it |
| --- | --- | --- |
| `kind: manifest` | `manifest_id` | Verify the preservation envelope and hash its canonical payload |
| `kind: holding` or `attestation` | `evidence_id` | Hash the canonical envelope, verify its signature and require the same manifest ID |
| `mapping_sha256` | Mapping envelope ID in this proposal | Verify the signed mapping before using its metainfo |
| `bundle_v2` | BitTorrent v2 infohash for an evidence package | Locate a candidate package and verify each referenced object independently |

The minimal format makes both digests explicit. A manifest-only lookup can return another signature over the same payload. It MUST NOT satisfy a request for a different exact envelope. Switching envelope IDs requires separately verifying the new evidence. Vector 3 has no exact manifest envelope or retrievable bundle attached.

### 5.2 Minimal exchange over a directory or HTTPS

A directory or a selected peer base can carry the same snapshot. Append one slash and the relative path, retaining the base path. A reader may use the optional introduction path to discover another base. The minimal recovery test uses the head, chunk, manifest and object paths. The evidence and torrent paths are optional extensions.

| Relative path | Contents | Proposed decoded limit |
| --- | --- | --- |
| `peers.json` | Optional peer introductions | 64 KiB |
| `catalog/head.json` | Canonical signed head envelope | 256 KiB |
| `catalog/chunks/<sha256>.jsonl` | Immutable chunk named by its full digest | 8 MiB |
| `evidence/<evidence_id>.json` | Original signed envelope, including an exact manifest envelope when requested | 8 MiB |
| `manifests/<manifest_id>.json` | Preservation v1 manifest envelope | 8 MiB |
| `torrents/<metainfo_sha256>.torrent` | Complete metainfo bytes | 8 MiB |
| `objects/sha256/<file_sha256>` | File at an authorized preservation store | Exact manifest length and local budget |

Draft 0.1 used `catalog/chunks/<00..ff>.jsonl` and `torrents/<infohash>.torrent`. Those can be compatibility aliases if every response matches the requested generation and metainfo digest. An alias may change under an older reader. Retry a pinned path or resync on mismatch. Never accept a mismatched object.

For example, in a store serving the older test vectors, a client reads `catalog/head.json`, finds descriptor `96`, and fetches `catalog/chunks/192c195d5d53da8c2d83526cc9473cfbb2a1ed09e08cbd33eb58303fcfe86dd9.jsonl`. After search, the selected manifest begins with `4f0a9056`. Its holding envelope begins with `aa14ae9d`. These short forms are display abbreviations only. Use all 64 hexadecimal characters in requests.

**Offline exchange.** Copy the head, chunks and referenced evidence into the directory. Retain original envelopes, exact metainfo where applicable and plain-text verification instructions. Import without network access. Treat directories and archives as untrusted. Reject path escapes, links, aliases and duplicate entries. Bound file count, nesting, decoded sizes and total disk use. Keep peer contacts separate and opt-in. Never export credentials, private keys or private operational history.

**Open.** A portable archive still needs an inventory schema with paths, lengths, raw file digests and reference types, a defined archive encoding and a multi-file torrent fixture. A directory is sufficient for the first exchange. The fixture's `bundle_v2` alone does not define a package. An evidence-only package cannot restore absent weights.

### 5.3 Decide before fetching weights

1. Lock in the selected `manifest_id`. Verify the preservation signature threshold using independently enrolled, non-revoked capture keys. Validate the declared member graph, paths, lengths, file digests and required notices. The publisher's key does not authorize a model signer.
2. Evaluate origin evidence separately. Show whether it derives from a prior local pin, an observation by a named followed curator, or an unconfirmed claim. A valid capture signature alone cannot establish upstream authorship. A discovered publisher cannot add itself to the capture trust profile. Without independent capture trust, discovery remains possible but recovery stops before weight transfer. Where policy permits saving an unconfirmed origin, obtain and record explicit acknowledgment for this capture. Never bypass required signature or integrity checks.
3. Obtain consent for the selected network route. Prefer already verified local objects. For each missing file, try permitted stores or an authenticated transfer mapping. An offer can expire or a peer can disappear between these steps.
4. Stage regular files under their manifest member namespaces. Verify the exact length and SHA-256 of **each** file, including companions and notices. Reuse identical objects across sources. Publish the generation atomically only after the complete selection verifies. Never execute downloaded code as part of recovery.

If no trusted signer is available, report the trust decision. If a route fails, report what was unreachable. If bytes disagree, reject that candidate and try another authorized copy. Preserve the user's existing verified generation on every failure.

## 6. Optional peer transport

### 6.1 Follow a publisher over the DHT

A [Mainline DHT](https://www.bittorrent.org/beps/bep_0005.html) routing contact lets a client query a known target. It does not enumerate OMD publishers. A client can learn a new key from a signed head found through peer exchange (§1), then follow that specific key in the DHT. For a fresh installation using only BEP 44, provide a reachable DHT entry point **and** a publisher key. Keep introductions available even when the DHT is unreachable.

**Open experiment for first contact.** A separate shared rendezvous could use BEP 5 `get_peers` under SHA-1 of the ASCII string `omd.catalog-rendezvous.v1`. An endpoint is only an IP and port. Before claiming this path works, specify and test the endpoint protocol, opt-in publication, privacy limits, replay checks and how it supplies publisher keys. Do not assume an arbitrary returned port serves HTTP. A shared topic can be crowded out or censored. Direct introductions must remain usable without that topic.

For a [BEP 44 mutable item](https://www.bittorrent.org/beps/bep_0044.html), use the 32-byte publisher public key and the 19 ASCII bytes `omd.catalog-head.v1` as the salt. The lookup target is SHA-1 of the raw key concatenated with that salt, as required by BEP 44. Use the standard mutable-item signature over salt, outer sequence and bencoded value. The signature on the head is a separate check.

| Offset | Bytes | Value |
| --- | --- | --- |
| 0 | 12 | ASCII `omd-head-v1:` |
| 12 | 32 | Raw SHA-256 of the canonical signed head envelope |
| 44 | 32 | Raw v2 infohash of the head torrent |
| 76 | 8 | Head sequence, unsigned big-endian |
| 84 | 8 | Head expiration in UTC seconds, unsigned big-endian |

The 92-byte value is a byte string. Its bencoded form begins with `92:`. Verify the mutable item against the expected key and salt. Require **outer sequence = pointer sequence = signed head sequence**. Verify exact length, magic, time bounds, head envelope digest, v2 infohash, DSSE signature, publisher identity and matching expiry. Apply §3.3. A valid pointer without a retrievable head is an unavailable route.

A publisher must refresh DHT storage and keep the head and chunks available. Once the signed head expires, retaining its bytes supports historical inspection only. An independent publisher can build a fresh catalog from retained evidence under its own identity. It cannot renew someone else's offer.

### 6.2 Reproduce a catalog swarm

Use [BEP 52](https://www.bittorrent.org/beps/bep_0052.html) v2-only single-file torrents for catalog chunks and heads. The filenames are `omd-v1-chunk-<id>.jsonl` and `omd-v1-head.json`. Use canonical uncompressed chunk bytes or the canonical signed head envelope. The bencoded `info` dictionary contains exactly these keys.

| Key | Value |
| --- | --- |
| `file tree` | Filename → empty byte-string key → file properties containing `length` and the raw BEP 52 `pieces root` for a nonempty file |
| `meta version` | Integer 2 |
| `name` | Same UTF-8 filename |
| `piece length` | Integer 65,536 |

Compute the full v2 infohash as SHA-256 of the canonical bencoded `info` dictionary. Use BEP 52's 16 KiB blocks. When exchanging complete metainfo, include and verify the top-level `piece layers` dictionary, with the required layer for each file larger than one piece. It sits outside `info`. A matching infohash alone does not validate those layers.

### 6.3 Use an existing model swarm

Third-party model torrents can be v1, v2 or hybrid. Keep their original transfer identities. Require a verified mapping that binds the manifest to the exact metainfo SHA-256, applicable infohashes and each selected torrent path or index, member ID, target path, size and file SHA-256. Treat mapping claims as untrusted until checked against both the manifest and the actual metainfo.

Before any public lookup or connection for a model torrent, inspect verified metainfo. Reject unsafe paths, inconsistent hybrid layouts and unauthorized trackers or WebSeeds. Never rewrite hashed `info`. For `private=1`, [BEP 27](https://www.bittorrent.org/beps/bep_0027.html) permits only the private tracker and peers it returns. Exclude that torrent from public discovery, DHT, peer exchange and local discovery. An absent private flag still requires policy approval.

A peer can supply one file or many. Verify transfer pieces and then verify the recovered files against the manifest. A partial swarm can contribute to recovery without making a complete-copy claim.

**Open.** Standardize the exact mapping payload, padding and partial-selection rules, metainfo delivery and the route from a signed offer to independently retrievable evidence. Until then, label adapters as implementation-specific.

## 7. Offers, provenance and changes over time

**Optional design under review.** The minimal reader does not need an offer, curator or key transition to locate a signed capture.

A **holding** is a dated statement about what someone offers. A **curator attestation** records what someone observed about an origin. An offer is not a reachability check. An observation about one upstream revision cannot establish the origin of unrelated dependencies.

For a holding, check the issuer, `manifest_id`, scope, sequence and validity interval. The existing fixture uses `scope = complete`. A complete claim covers the declared manifest selection. A partial claim needs an explicit file selection before it can guide recovery.

For a curator observation, check the curator, manifest, repository, exact revision, scope, method and observation time against the relevant member. Count distinct locally followed, non-revoked keys. Show which ones and what they checked. Never infer independent operators from a key count. Trust decisions do not establish behavioral safety or permission to redistribute.

### Proposed reconciliation rules

- Retain immutable evidence by envelope ID, subject to local policy. Determine active state separately. Removing a record from one catalog does not withdraw another operator's statement.
- Order complete holdings per `(issuer key, manifest ID, holding)`. Order curator observations separately per `(curator key, manifest ID, repository, revision, scope)`. A withdrawal identifies its target stream and prior evidence ID, is authorized for that stream and advances its sequence.
- Equal sequence and different valid signed payloads in one stream constitute a conflict. Preserve the evidence and suppress the disputed claim pending resolution. Do not fall back to an older offer when the latest one expires or is withdrawn.
- Reject future-dated and overlong offers under a bounded policy. Persist withdrawal markers and highest accepted sequences across restarts. Retain them for at least the maximum accepted offer lifetime plus allowed clock skew after observing the withdrawal. Keep durable state for non-expiring claims or require a trusted checkpoint before pruning.
- Planned rotation requires authorization from the old key and proof of possession of the new one. Inheriting trust requires explicit policy. For loss or compromise, use a previously enrolled recovery authority or a local user decision. Offline peers may have stale information. Never promise universal recall.

**Open.** Agree on maximum offer lifetimes, clock skew, recovery from conflicts, partial-offer stream IDs, signed withdrawal and transition schemas, and how a newly installed client obtains withdrawal history. A client seeing only one old but valid statement cannot prove no later withdrawal exists.

## 8. Optional relay intake

No submission service sits on the required publication path. A relay can retain evidence and publish catalogs without storing model weights. A home sharer can submit an offer through an outbound request. This makes an offer visible even when the relay cannot connect back to the sharer. It does not make the files reachable.

The experimental Draft 0.1 `POST announce-listing` example carries `schema_version`, `audience`, `epoch_day`, `evidence_id`, `listing_envelope`, `pow_bits` and `pow_nonce`. The frame contains **no listing torrent locator**. A relay can validate and queue the offer. It cannot derive a torrent infohash from the evidence ID. Until a signed locator or a separate upload format exists, stop at verified intake unless the relay already has an authorized source.

### Processing an announcement

1. Cap the body at 4 KiB before parsing. Apply global and subnet budgets. Validate the schema, types, bounded nonce, configured canonical relay audience and UTC day (current day ±1).
2. For the proof-of-work profile, enforce the relay's minimum. The actual number of leading zero bits must meet both the declared difficulty and the minimum. Vector 5 uses 20 bits. Concatenate the following bytes, with no line breaks or implicit separators.

```text
ASCII("omd.listing-announce.v1:") || raw32(evidence_id) || ASCII(":") ||
ASCII(decimal_epoch_day) || ASCII(":") || UTF8(audience) || ASCII(":") || ASCII(pow_nonce)
```

3. In that profile, hash the input with SHA-256 and check the work. For every profile, consult the cache of **accepted** IDs without marking a new request accepted. Recompute the canonical envelope ID, verify the holding signature, schema, scope, sequence and expiry, then apply local filters.
4. Atomically record acceptance and enqueue at most one outstanding job for the same evidence ID. Coalesce repeats across adjacent days. An invalid request must never reserve a valid ID. Bound both retries and retained state.

Proof of work is an optional admission cost. It cannot establish identity or control downstream transfer costs. Example starting budgets from Draft 0.1 are 10 requests/hour per IPv4 /24 or IPv6 /48, 200/minute globally, four concurrent fetches and 16 MiB or 20 seconds per unverified job. Tune for shared networks. Apply total storage, ingress and egress caps. Protect pinned material from general-cache eviction. Enforce local blocks and license filters on every import and publication path.

**Open.** Define canonical audience and nonce syntax, accepted response codes, retry behavior and signed evidence delivery before standardizing this endpoint. Do not advertise a public well-known path until the [registration requirements](https://www.rfc-editor.org/rfc/rfc8615.html) are met. Configured base URLs work for experiments.

## 9. Redundancy and Recovery Tests

**What still works when the usual services disappear?** Run these drills against disposable fixtures. Simulate outages at the test network boundary. Leave real services, keys and saved models untouched.

Create a small manifest with at least two required files, a known signing key and a similarly named decoy with a different ID. Record expected digests outside the system under test. Set up independent participants A and B, each with a copy of the complete fixture and supporting evidence. Document shared dependencies such as storage accounts, DNS, network paths and signing infrastructure.

Block the original model hub, vendor APIs, primary directory, central trackers and WebSeeds. Allow only declared surviving routes. Capture outbound traffic and service logs, including DNS. Clear client caches between runs except where the test explicitly supplies state. Declare timeouts in advance.

| ID | Exercise | Pass condition | Negative control |
| --- | --- | --- | --- |
| **RR-1 · Find** | Sync from an independent participant, first with the original holder online, then with only retained evidence from that holder. Disconnect before typing. | Both searches return the exact manifest ID. No search traffic leaves the device. | A matching name with a different ID cannot satisfy the selection. |
| **RR-2 · Verify evidence** | Retrieve the original manifest envelope and all referenced claims, mappings and metainfo from an independent replica. Repeat separately for offline import if supported. | Every referenced ID, signature, role, scope and mapping checks out. | Missing evidence stays unresolved. A substituted envelope fails an exact envelope request. |
| **RR-3 · Recover** | Start with no local model files. Restore from surviving holders. Run the trackerless case with all hosted weight sources blocked. | Every required file matches its path, size and SHA-256 before the generation becomes visible. Record which routes supplied bytes. | Remove one required file from all sources, then test a corrupt copy. Neither run publishes a complete generation. |
| **RR-4 · Check origin** | Present the same valid capture with a prior origin pin, with a followed curator observation if supported, and without either. | The client identifies each source of evidence and applies local policy. | Removing curator trust removes its endorsement. Neither popularity nor successful recovery upgrades an unknown origin. |
| **RR-5 · Start fresh** | Clear the client, publisher keys, cached catalogs, bundled contacts and DHT state. Supply only an independent entry contact and separate capture trust. Withhold the target ID, publisher key and model location. | Discover an unfamiliar publisher, search by name and recover the exact selection over a live route. Repeat through a different entry contact. | A contact that omits the model cannot veto another route. No route means discovery unavailable. An offline import cannot pass this test. |

### Demonstrate independence

Run the following cases in addition to the five tests. Report results by route and failure domain.

1. **Remove each operator in turn.** Disable A and recover through B, then reverse the outage from a fresh client. Include each bootstrap provider, catalog signer, metadata host, object store, tracker and shared service in the failure matrix. Trace DNS, ownership, storage and credentials. Two endpoints under one administrative account cannot count as independent operators.
2. **Wait out the original head.** Use a controlled clock or wait for expiry. Require an independently signed current head from retained evidence. A permanent cache of expired snapshots only demonstrates archival access.
3. **Publish during the outage.** Generate a new catalog key and a previously unseen capture after disabling the original infrastructure. Introduce the new publisher through a surviving peer, without a vendor-issued credential, registry write or global approval. A separate clean reader must discover the new entry by name. Explicitly enroll capture trust through another channel before recovery. Repeat with the first contact withholding the entry and a second contact introducing it.
4. **Remove the last required copy.** Leave one participant with only the weights and another with only the tokenizer. Joint recovery can succeed, but neither participant alone provides redundancy. Verify honest failure after either loss.

A claim of live decentralized discovery and recovery requires RR-1 through RR-5, their applicable negative controls and all four independence cases across separately administered participants. Run the trackerless variant when claiming trackerless support. The HTTPS variant may use independently operated peer servers. For a peer-only BitTorrent claim, block HTTP fallbacks throughout. Offline recovery, live peer introductions, DHT discovery and recovery from a known publisher are separate results.

Record the build, fixture ID, independent trust inputs, initial state, injected failure, surviving routes, observed outcome, elapsed time, verified file count and network isolation evidence. Redact sensitive addresses. A timeout, missing route or mutually unreachable peers means unavailable from this client in this run. It cannot establish global loss.

## 10. Privacy and operator controls

- **Receive-only by default.** Obtain separate consent before public announcements, serving metadata, uploading weights or opening ports. Disable automatic swarm uploads and announcements in receive-only mode. If a transport cannot enforce this policy, do not use it in that mode.
- **Network visibility.** Local queries stay local. Requests for evidence and files can reveal interest in a model. Peers, DHT participants and servers can observe network identifiers. Explain this before connecting.
- **Untrusted routes.** For automatic public fetches, restrict schemes and ports, validate resolved addresses at connection time and bind the connection to the validated destination. Reject loopback, private, link-local, reserved, metadata-service and mapped equivalents. Disable redirects or revalidate every hop. Never forward credentials. Prefer configured HTTPS. An HTTP locator and a matching key seen over HTTPS cannot independently establish first-contact trust.
- **Bound the whole operation.** Enforce per-object and aggregate byte limits, including decompression, parser depth, time, concurrency and staging space. A cap on one chunk is insufficient. Abort oversized generations explicitly. Never truncate and claim completeness.
- **Local control.** Users can remove default sources and curator keys without losing verified files. Serving requires review of redistribution terms for every member. Published metadata may persist after withdrawal. No global recall is promised.

## 11. Run the existing fixtures

From the repository root with the development dependencies installed, run the [validator](vectors/verify_omd_vectors.py) and [exchange test](../../tests/test_omd_exchange.py).

```sh
uv run python docs/rfcs/vectors/verify_omd_vectors.py
uv run pytest tests/test_omd_rfc_vectors.py tests/test_omd_exchange.py
```

The [five vectors](vectors/omd-v1-golden-vectors.json) use public test identities. Never enroll them in production. Vectors 1 and 2 exercise signed holdings and observations. Vector 3 has a canonical record of 1,182 bytes. Add one LF for the 1,183-byte chunk in vector 4. Vector 4 checks the signed head, 92-byte pointer, salted BEP 44 target and outer signature. Vector 5 checks one proof-of-work frame. These are fixed encoding examples, so the validator does not require that their timestamps are current.

The loopback test uses live HTTP listeners, fresh signing keys and the existing preservation verifier. The contact serves only an introduction. Each publisher serves a new head, a stable summary, the original envelope and a separate copy of the files. The client starts with no catalog key or manifest ID. It restores both members and their notices. Removing the tokenizer object prevents recovery even though discovery still succeeds.

The second test packs a new capture with a fresh signer during the outage. One contact returns an empty list. A second contact introduces the new publisher. Search succeeds, but recovery with the old trust profile fails. Only the separately supplied new trust profile permits recovery.

These tests cover a one-record exchange in one implementation. They do not demonstrate public DHT bootstrap, independent administration, censorship resistance, multi-hop behavior, long-term retention or the complete §9 suite.

### Next interoperability decisions

1. **Can two independent implementations restore the same fixture?** Publish a portable exchange directory, a separately distributed trust profile and negative fixtures for a second implementation. Specify exact-envelope references and how a holder advertises a usable route.
2. **How much data changes when offers renew?** Measure refresh traffic with frequent renewals. Compare the minimal summary against richer records and a separate, expiring offer index keyed by manifest ID. Keep uncompressed canonical chunk identity and HTTP gzip for this experiment.
3. **How do new clients learn publisher keys and withdrawals?** Compare imported contacts with signed listing cards over reachable HTTPS, a BEP 10 extension or a libp2p stream. Define the challenge, identity binding, privacy cost and fallback behavior before choosing one. A NAT traversal technique cannot guarantee connectivity.
4. **Which optional formats should ship first?** Prioritize manifest evidence, withdrawals and torrent mappings. Defer delta exchange until base digest, target digest, policy, operation ordering and atomic fallback are specified. Full verified chunks remain the fallback.

### Implementation notes

An archivist can capture a pinned repository revision and retain the files and their checksums. Public torrent communities can contribute exact mappings for eligible swarms. Static buckets, institutional mirrors, IPFS or removable drives can carry identical objects. Inference tools consume verified files subject to their own format and runtime requirements.

Sovereign is a prospective implementation. Its existing [preservation core](../protocol.md) and [public sharing workflow](../public-sharing.md) provide a starting point. An OMD relay, direct desktop handshake and full recovery suite remain proposals.
