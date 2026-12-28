# RFC-001 · Open Model Discovery

**Standards proposal · Draft 0.3** · 27 December 2026 · Apache-2.0

**Every model hub, search site, tracker and service run by the original developers has gone offline. A user opens a newly installed client and types a model name. Can they still find the right revision and download it?**

Open Model Discovery (OMD) proposes an open standard for sharing open-weight models over BitTorrent. A computer sharing even one model can publish a signed listing. Other clients discover those listings through the BitTorrent distributed hash table (DHT), search them locally and fetch verified files from the people who still have them. Anyone can rebuild a catalog from surviving listings.

**Trackerless recovery is mandatory.** A client claiming full support must complete that journey with every hosted directory, tracker and web download disabled. It must also find new publications made during the outage. Section 9 defines the test.

**Open for public review.** This draft proposes how to connect existing BitTorrent mechanisms. The [fixtures](#11-run-the-existing-fixtures) exercise parts of the design. A complete recovery across independent operators remains to be demonstrated. Independent implementations and co-authors are welcome.

[Walkthrough](#1-start-with-one-recovery) · [Identifiers](#2-know-which-identifier-you-have) · [Snapshots](#3-publish-and-sync-a-snapshot) · [Recovery](#5-resolve-evidence-and-recover-files) · [BitTorrent](#6-trackerless-discovery-and-transfer) · [Tests](#9-redundancy-and-recovery-tests)

## 1. Start with one recovery

A **capture** is the set of files and dependencies described by a signed manifest. Its identity is independent of who shares it or how it is packaged for transfer.

A researcher knows a model by name. Two archivists still share the signed manifest, weights, tokenizer and notices. Neither runs a website. Their clients can create fresh listings under their own keys even if every previous search index has disappeared.

| Step | What the client does | What the user learns |
| --- | --- | --- |
| Join | Join the BitTorrent DHT through an ordinary routing contact. Look up the fixed meeting point in §6.1. | Which peers can introduce publishers? |
| Discover | Ask several peers for publisher keys. Resolve each signed pointer to a small index called a **head**. Fetch the catalog chunks it identifies over BitTorrent. | Which captures do those publishers list? |
| Search | Search the local index, even while disconnected. Show matching names, manifest IDs and sources. | Which exact capture should I inspect? |
| Inspect | Fetch the selected evidence bundle from peers. Check the signed manifest and the mapping from files to public torrents. | Who signed this capture? What supports its claimed origin? |
| Decide | Apply independently enrolled capture trust, check terms and obtain transfer consent. | Which files and routes have I approved? |
| Recover | Find peers for each required torrent through the DHT. Verify pieces and every file against the manifest before publishing the local copy. | Did I get the complete selection? |

The user can then **choose** to share the verified copy. With permission, the client advertises the same public swarms and can issue its own listing. The next reader can succeed even after both archivists leave. Receiving alone never authorizes sharing.

### What has to survive

- **A way into the network.** A fresh client needs at least one reachable DHT node. It can use replaceable bootstrap contacts or a numeric address supplied by another user. No particular service, publisher key, magnet link or model ID is required. A DHT node need not know anything about models.
- **A way to learn what is available.** Reachable participants must introduce publishers and serve current listings, or regenerate them from retained signed manifests and files. Ordinary torrent clients can supply bytes. A collection of unadvertised files alone cannot answer a name search.
- **Evidence, trust and bytes.** Someone must retain the signed manifest. The reader needs an independent basis for trusting its signer before downloading weights. The surviving peers must collectively supply all required pieces, including dependencies and notices.

If a holder disconnects, keep the search result and try other permitted sources. If the tokenizer is missing everywhere tried, name it and report incomplete recovery. Never substitute a similarly named revision. Distinguish a network failure, no observed matches, missing evidence and insufficient trust.

### Four responsibilities

| Responsibility | Required behavior for the peer network |
| --- | --- |
| Discovery | Peers introduce publisher keys. Signed DHT pointers identify current listings. No operator controls admission. |
| Evidence | Preserve exact signed captures and independently verifiable links to torrent metadata. A catalog is a rebuildable search index. |
| Distribution | Public BitTorrent swarms carry heads, chunks, evidence and model files. Any willing holder can keep the same swarms alive. |
| Local decisions | Readers choose sources, search offline, verify provenance and control every disclosure and upload. |

### Roles and conformance

A **full recovery client** MUST implement the reader side of the peer path in §§1–6, the protections in §10 and the trackerless path in §9. A receive-only client can qualify without ever publishing. A **publisher** MUST support publishing a fresh head, chunks and evidence through that path. A **holder** supplies pieces and can also publish. An **introducer** offers publisher keys at the shared meeting point. One computer can perform all three sharing roles with consent. No permanent relay is required.

An offline reader, HTTPS mirror, curator or partial adapter can implement a subset and state its role. None of those capabilities alone qualifies as full recovery. Authoring new listings and reading them MUST remain possible without anyone else's catalog signing key.

A discovered key identifies a candidate catalog. First contact can be misleading. Keep the publisher identity with each result, check any existing pins and allow the user to compare independent views. A hostile peer can hide records or flood a neighborhood with invented identities. Bounded traversal and multiple independent routes reduce exposure. No participant can prove a search found every copy in the world.

### Status and scope

The peer path MUST work from a generic DHT contact. Test it independently of HTTPS, DNS, imported catalogs and any defaults. A deployment claiming decentralized sharing MUST pass §9 across separately administered participants. Independent mirrors that can only replay one operator's old index fail the new-publication test.

This draft uses [Portable Model Preservation v1](../protocol.md) for signed manifests and stored files. Its rules for signatures, object identity and recovery kits remain unchanged. Clients that [follow a source for updates](../discovery.md) must continue to perform all required checks under The Update Framework (TUF). An OMD head cannot replace those checks.

**Changes for reviewers.** Draft 0.3 restores BitTorrent to the core and requires recovery without trackers. It proposes a first-contact exchange (§6.1) and a portable evidence bundle (§5.1). It retains the two manifest identities, stable search rows, atomic updates, offline search, operator-removal drills and optional digest-addressed HTTPS paths from Draft 0.2. Existing signatures and fixtures keep their original meanings. Relay intake and curation remain optional.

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

For a preservation manifest, require the exact DSSE `payloadType` specified as the [v1 bundle type](../protocol.md#identity-and-signatures) and the exact `schema_version` constant in the [v1 manifest schema](../schemas/Manifest.json). Preserve both values when exchanging signed manifests.

For signed objects defined by OMD, substitute the suffix below into `application/vnd.open-model-discovery.<suffix>+json` and `omd.<suffix>`.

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

Each publisher writes one canonical `omd.swarm-summary.v1` line per listed capture. This example uses the [public preservation fixture](../../examples/conformance/v1.json) and the single-file fallback in §6.3. It is formatted here for reading.

```json
{
  "schema_version": "omd.swarm-summary.v1",
  "name": "fixture",
  "manifest_id": "68cee7acba51b5857d06a1a09aff78f17fbef7703e3592357aa1cb4aef940142",
  "manifest_evidence_id": "3d896fd69ce8677de0089f4cafac172e20d0adeb631473b1ce51314f95897e58",
  "bundle_v2": "025903a2591721c6516dda5e817d0d968a6e80b3c48e1018bf3921ccb0ebf82f",
  "bundle_sha256": "19e9fded25ce04884459af0864c9cc8a3a37cbfb666f97f509686d2807844c31",
  "bundle_size": 4105
}
```

The row has exactly these seven fields. The head signature covers the chunk digest, which commits to all of them. Draft 0.2 directory and HTTPS readers can still use `omd.model-summary.v1`, which omits the three bundle fields below.

| Field | Meaning |
| --- | --- |
| `bundle_v2` | Full 64-character lowercase hex v2 infohash for the §5.1 evidence bundle torrent |
| `bundle_sha256` | SHA-256 of the canonical bundle bytes |
| `bundle_size` | Exact byte length, 1 through 67,108,864 |

Use the same bundle across publishers when possible. The row remains stable when a peer joins or leaves the swarm. An unchanged capture may have several valid routes. Keep alternate bundle references from different publishers even when the user sees only one result.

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

For either snapshot format, sign a canonical `omd.catalog-head.v1` payload with these required fields only.

| Fields | Meaning |
| --- | --- |
| `schema_version`, `publisher_key_id`, `publisher_public_key` | Exact schema name and signing identity from §2 |
| `seq`, `issued_at`, `expires_at` | Increasing sequence per publisher, valid when `issued_at <= now < expires_at`. Reject a lifetime over seven days. |
| `projection_policy_id` | Lowercase hex SHA-256 of the ASCII row schema name. Require `omd.swarm-summary.v1` for the peer path. The older `omd.model-summary.v1` policy identifies a directory or HTTPS snapshot only. Reject mixed or unknown policies. |
| `record_count`, `chunks` | Sum of the counts and the complete array of nonempty descriptors |
| `bucket_urls`, `deltas` | Both empty arrays for these snapshots. No redirects or deltas are required. |

Use one publisher key for this head. Include exactly `payloadType`, `payload` and a one-element `signatures` array containing `keyid` and `sig` in the DSSE envelope. A publisher can issue fresh heads over unchanged immutable data. Every renewal, including an expiry-only change, MUST advance the sequence. A replica can issue its own head even when the original publisher disappears.

Each nonempty chunk has a unique two-hex-digit `id`, positive `record_count`, `size_bytes` and `sha256`. Peer heads MUST include `torrent_v2`, the full lowercase hex v2 infohash of the §6.2 chunk torrent. A directory-only head can omit it. Order descriptors by ID. Hash and count the **uncompressed** bytes. HTTP gzip is a transport choice.

The descriptor below comes from vector 4, which exercises the earlier record policy and the torrent binding. Do not combine its digest with the seven-field example above.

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

Keep state per publisher key. Use different keys for different projection policies. A publisher needs a separate key for each independent head stream under the fixed DHT salt.

1. Authenticate the head and check its time window. Check any DHT binding in §6. An expired head can describe an archived snapshot. Never present it as current.
2. Compare with durable state. A lower sequence is stale. Equal sequence and identical signed payload is a retry. Equal sequence with different valid payloads is a conflict. Quarantine the competing versions and flag the publisher. A rewrapped identical payload still has to satisfy any exact envelope reference.
3. Validate the descriptor list and total counts. Stage the new generation. Reuse only chunks matching the requested digest and size. Validate every fetched chunk's size, hash, line encoding, schema, ordering, IDs, bucket membership and count.
4. Atomically switch the index and committed sequence after all checks pass. On failure keep the previous generation, label its age and retry another permitted source. Track pending heads separately so a failed transfer can be retried. Never mix generations or advance committed state on a pointer alone.

A fresh installation cannot infer that the first valid unexpired head it sees is the newest one. Report its timestamp and compare independent sources where available.

## 4. Search without sending a query

Once a snapshot is installed, searching it MUST work with networking disabled. A query must not trigger remote autocomplete, analytics, lazy chunk downloads or a background lookup of a matching ID. Sync, remote search, evidence retrieval and model transfer are separate actions with separate disclosure.

Both summary formats support name search and exact ID lookup. For richer metadata, import the example in vector 3 or index verified manifest fields. Never silently initiate a network request to fill in missing fields. For a small implementation, create a fresh SQLite FTS5 index per staged snapshot. This example stores its own indexed text. Keep signed objects and trust decisions separately.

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

After the user authorizes evidence retrieval, fetch `bundle_v2` using §6.2. Check the torrent identity, `bundle_size` and `bundle_sha256` before accepting the contents. A head can name a bundle even if the publisher has gone offline. Any peer with a copy can supply it.

**Portable evidence bundle.** The torrent contains one canonical JSON object, no trailing newline, with exactly the following fields. Use the encodings and limits in §2. The bundle contains no model bytes, credentials, private routes or trust grants.

| Field | Value |
| --- | --- |
| `schema_version` | `omd.evidence-bundle.v1` |
| `manifest_envelope` | Complete signed preservation envelope as a JSON object, at most 8 MiB canonical |
| `torrents` | Nonempty array of public torrent mappings sorted by unique `metainfo_sha256` |

Each mapping has exactly `metainfo_sha256`, `metainfo` (padded base64 of the complete bencoded metainfo, at most 8 MiB decoded) and `files` (a nonempty array). Hash the raw decoded metainfo and compare. Compute the applicable infohashes over the original encoded `info` dictionary. The signed snapshot binds the mappings through the bundle digest. Standalone signed mapping claims in §2 remain an optional extension.

Each file entry has exactly `member_id`, `path` and `index`. The first two select a signed manifest file and therefore its length and SHA-256. The index is a zero-based integer in the original torrent file order, including explicit padding entries. Use 0 for a single file, the v1 file list for v1 or hybrid torrents and depth-first bytewise key order in the file tree for v2-only torrents. Sort entries by UTF-8 member ID then UTF-8 path, both in ascending byte order.

1. Check the envelope's canonical digest against `manifest_evidence_id`, the canonical payload digest against `manifest_id` and the signed name against the displayed hint. On mismatch reject that source. Apply §5.3 before contacting any model swarm.
2. Validate all mappings against §6.3. Require exact coverage of all nonempty files in the selected manifest, once per member and path, with matching lengths. Reject unknown, missing or duplicate targets, bad indexes and padding targets. Several targets can use one torrent file only when their signed size and digest agree. Never write to a torrent-supplied path.
3. Preserve the verified bundle for offline inspection and possible republication. Alternate bundles require full verification against the selection. Switching to a different signed envelope also requires a fresh trust decision. Fail explicitly on an oversized bundle. Larger split bundles remain open for review.

The manifest signer authenticates the capture. The catalog publisher is responsible for the suggested routes. A misleading route can waste time, but it cannot change the selected bytes. An expired catalog cannot establish current availability.

**Optional HTTPS route.** Request `manifests/<manifest_id>.json` from an approved base that listed the capture. Apply the same identity, name and trust checks. After §5.3 authorization, try `objects/sha256/<file_sha256>` at permitted stores. A metadata-only catalog may introduce serving peers in `peers.json`. A matching summary alone cannot establish custody.

### Reading the earlier vectors

The record in vector 3 uses the field name `sha256` for different things. Interpret it by `kind` when reading that fixture.

| Reference | Expected value | How to check it |
| --- | --- | --- |
| `kind: manifest` | `manifest_id` | Verify the preservation envelope and hash its canonical payload |
| `kind: holding` or `attestation` | `evidence_id` | Hash the canonical envelope, verify its signature and require the same manifest ID |
| `mapping_sha256` | Mapping envelope ID in this proposal | Verify the signed mapping before using its metainfo |
| `bundle_v2` | BitTorrent v2 infohash for an evidence package | Locate a candidate package and verify each referenced object independently |

The new row makes both manifest digests explicit. A manifest-only lookup can return another signature over the same payload. It MUST NOT satisfy a request for a different exact envelope. Switching envelope IDs requires separately verifying the new evidence. Vector 3 has no exact manifest envelope or retrievable bundle attached.

### 5.2 Optional directory and HTTPS exchange

A directory or a selected peer base can carry the same snapshot. Append one slash and the relative path, retaining the base path. A reader may use the optional introduction path to discover another base. The HTTP fixture uses the head, chunk, manifest and object paths. The evidence and torrent paths are optional extensions.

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

**Open.** A complete offline archive including model files still needs an inventory schema with paths, lengths, raw file digests and reference types, a defined archive encoding and a multi-file torrent fixture. A directory is sufficient for the first exchange. The fixture's `bundle_v2` alone does not define a package. An evidence-only package cannot restore absent weights.

#### Optional HTTPS introductions

**Reader.** When the user enables HTTPS, start with independently chosen contacts. Request `peers.json` and/or `catalog/head.json` at each base. A contact may serve only introductions. A catalog can also serve its own peer list. A missing peer list does not invalidate a head. An empty reply, omission, timeout or expired head at one source MUST NOT suppress another source. A user can supply a new address at any time. No default contact or publisher key is mandatory.

**Publisher.** Generate a catalog key locally. Choose public captures, publish the snapshot in §3 and give the base URL to peers. A reachable publisher can introduce itself directly. A participant behind NAT can arrange for another peer to retain the evidence and publish an independent snapshot. A signed offer alone cannot create a route to unreachable files.

**HTTPS peer list.** An introduction is an untrusted, replaceable list of candidate service bases. A peer can publish the following document under `peers.json` without a key or an inventory.

```json
{
  "schema_version": "omd.peers.v1",
  "bases": ["https://archive.example.org/omd", "https://mirror.example.net"]
}
```

For this experiment use at most 64 KiB, exactly these two fields and up to 32 distinct ASCII HTTPS URLs, each at most 2,048 bytes, without trailing slash, credentials, query or fragment. Plain HTTP on loopback is confined to isolated tests. Apply §10 before each connection. By default visit at most 32 bases in two referral hops, deduplicate normalized URLs, reserve capacity for each user-supplied contact and stop on a total deadline. Never forward secrets or let a referral enroll keys. Publish only opted-in service bases. Never expose a private address book or automatically republish addresses learned from clients.

### 5.3 Decide before fetching weights

1. Lock in the selected `manifest_id`. Verify the preservation signature threshold using independently enrolled, non-revoked capture keys. Validate the declared member graph, paths, lengths, file digests and required notices. The publisher's key does not authorize a model signer.
2. Evaluate origin evidence separately. Show whether it derives from a prior local pin, an observation by a named followed curator, or an unconfirmed claim. A valid capture signature alone cannot establish upstream authorship. A discovered publisher cannot add itself to the capture trust profile. Without independent capture trust, discovery remains possible but recovery stops before weight transfer. Where policy permits saving an unconfirmed origin, obtain and record explicit acknowledgment for this capture. Never bypass required signature or integrity checks.
3. Obtain consent for the selected network route. Prefer already verified local objects. For each missing file, try permitted stores or an authenticated transfer mapping. An offer can expire or a peer can disappear between these steps.
4. Stage regular files under their manifest member namespaces. Verify the exact length and SHA-256 of **each** file, including companions and notices. Reuse identical objects across sources. Publish the generation atomically only after the complete selection verifies. Never execute downloaded code as part of recovery.

If no trusted signer is available, report the trust decision. If a route fails, report what was unreachable. If bytes disagree, reject that candidate and try another authorized copy. Preserve the user's existing verified generation on every failure.

## 6. Trackerless discovery and transfer

### 6.1 Find an unfamiliar publisher

The [Mainline DHT](https://www.bittorrent.org/beps/bep_0005.html) returns peer addresses for a known torrent. It cannot look up a model name. [BEP 44](https://www.bittorrent.org/beps/bep_0044.html) can locate a signed update once the client knows a publisher key. The following proposed convention supplies the missing introduction using the existing [BEP 10 extended handshake](https://www.bittorrent.org/beps/bep_0010.html).

**One common meeting point.** Use a public, trackerless v1 torrent containing a single zero byte. Its canonical bencoded `info` dictionary has exactly these fields. Everyone can construct it locally.

| Key | Value |
| --- | --- |
| `name` | ASCII `omd-rendezvous-v1` |
| `length` | Integer 1 |
| `piece length` | Integer 16384 |
| `pieces` | Raw 20-byte SHA-1 of the single byte 0x00 |

The v1 infohash is `d3e01ff89174496ee83762c3f231fd61963734c7`. This public constant identifies an introduction swarm. It carries no publisher authority, model names or per-model queries.

1. **Introduce.** With explicit consent, a reachable participant joins this swarm and periodically announces its BitTorrent TCP listening port via BEP 5. It may introduce its own key, other public keys or both. A home publisher can send its own key in an outbound handshake. Willing introducers can verify the resulting pointer and head, then pass that public key on to later readers. Forward only keys explicitly offered for public introduction. Receiving an introduction never obliges a peer to forward it. No particular introducer is required.
2. **Discover.** From a generic routing contact use BEP 5 `get_peers` for that infohash. Connect to several returned peers using the ordinary BitTorrent handshake for that swarm. Require BEP 10. Readers can initiate outbound connections without announcing or uploading. A routing contact and a BitTorrent listener are different roles.
3. **Exchange key hints.** In the introduction swarm only, introducers MUST include `omd_keys` in the top-level bencoded extended handshake (message 20, extended ID 0). Its value is a list of 1–32 distinct raw 32-byte Ed25519 publisher keys, sorted bytewise. No new message ID or piece request is needed. A peer that accepts incoming introductions should sample sources independently and verify the signed pointers before forwarding keys. Receivers omit the field unless explicitly offering introductions. Ignore unsupported peers and discard malformed hints. Never infer key ownership or trust from this exchange.
4. **Resolve.** For each candidate key, verify its signed BEP 44 pointer and head as specified below. Fetch the chunks over §6.2. Merge independently verified views locally. A missing, stale or conflicting answer from one source MUST NOT veto another. An introducer can rotate the subset it advertises across connections. No reader can infer global completeness.
5. **Bound the work.** Limit the extended handshake to 16 KiB before decoding. Enforce §10 on every endpoint and bound contacts, distinct keys, concurrent lookups, traffic and elapsed time across the whole refresh. Reserve capacity for additional sources. Stop with an explicit partial view if a budget is exhausted.

**Example handshake.** With one key, the minimal extended message after the four-byte length prefix is bytes `14 00` (hex), then ASCII `d8:omd_keysl32:`, the 32 raw key bytes and ASCII `ee`. Clients may include other standard fields. A key is a lookup hint. Someone replaying or forwarding it need not possess the signing key.

**If the meeting point is blocked or flooded.** Full clients MUST also accept a user-supplied numeric BitTorrent peer address for the same handshake without looking up the introduction swarm. This fallback still needs a working DHT for pointers and transfer peers. Test it separately. Never use a supplied publisher key or direct address to pass the generic cold-start test. A client cut off from all relevant peers must report discovery unavailable. One fixed rendezvous is easy to identify and target. This draft makes no guarantee against an adversary that controls a client’s entire view of the DHT.

**Follow the signed pointer.** For a [BEP 44 mutable item](https://www.bittorrent.org/beps/bep_0044.html), use the 32-byte publisher public key and the 19 ASCII bytes `omd.catalog-head.v1` as the salt. The lookup target is SHA-1 of the raw key concatenated with that salt, as required by BEP 44. Use the standard mutable-item signature over salt, outer sequence and bencoded value. The signature on the head is a separate check.

| Offset | Bytes | Value |
| --- | --- | --- |
| 0 | 12 | ASCII `omd-head-v1:` |
| 12 | 32 | Raw SHA-256 of the canonical signed head envelope |
| 44 | 32 | Raw v2 infohash of the head torrent |
| 76 | 8 | Head sequence, unsigned big-endian |
| 84 | 8 | Head expiration in UTC seconds, unsigned big-endian |

The 92-byte value is a byte string. Its bencoded form begins with `92:`. Verify the mutable item against the expected key and salt. Require **outer sequence = pointer sequence = signed head sequence**. Verify exact length, magic, time bounds, head envelope digest, v2 infohash, DSSE signature, publisher identity and matching expiry. Apply §3.3. A valid pointer without a retrievable head is an unavailable route.

A publisher must refresh the signed DHT item and keep the head and chunks available. A willing peer may republish the same signed item while it is current. Only the signer can advance its sequence. Once the signed head expires, retaining its bytes supports historical inspection only. An independent publisher can build a fresh catalog from retained evidence under its own identity. It cannot renew someone else's offer.

### 6.2 Fetch heads, chunks and evidence

For each full v2 infohash, use its first 20 bytes for DHT peer lookup and the BitTorrent v2 handshake. Require the entire 32-byte hash when validating the exact `info` bytes. Use [BEP 9](https://www.bittorrent.org/beps/bep_0009.html) for the info dictionary and BEP 52 hash requests and proofs for missing hash layers. BEP 9 alone does not carry the outer piece layers. Reject excessive sizes before allocating or requesting content. Enforce 256 KiB for a head, 8 MiB per chunk, 64 MiB for a bundle, plus aggregate limits. Verify the expected filename, layout, piece length, size, public status and full identity before accepting content. Check the payload digests and signatures separately.

Only resolve protocol metadata swarms under the public convention below. Never announce just to read. Drop private or unexpected metadata. For **model** swarms the full metainfo must already have passed §5.1 and §6.3 before even a peer lookup.

Use [BEP 52](https://www.bittorrent.org/beps/bep_0052.html) v2-only single-file torrents for chunks, heads and evidence bundles. The filenames are `omd-v1-chunk-<id>.jsonl`, `omd-v1-head.json` and `omd-v1-bundle.json` respectively. Use uncompressed canonical chunk bytes, the canonical signed head envelope or the canonical bundle bytes. The bencoded `info` dictionary contains exactly these keys.

| Key | Value |
| --- | --- |
| `file tree` | Filename → empty byte-string key → file properties containing `length` and the raw BEP 52 `pieces root` for a nonempty file |
| `meta version` | Integer 2 |
| `name` | Same UTF-8 filename |
| `piece length` | Integer 65,536 |

Compute the full v2 infohash as SHA-256 of the canonical bencoded `info` dictionary. Use BEP 52's 16 KiB blocks. When exchanging complete metainfo, include and verify the top-level `piece layers` dictionary, with the required layer for each file larger than one piece. It sits outside `info`. A matching infohash alone does not validate those layers.

### 6.3 Recover the model over public swarms

Recovery clients MUST locate and download public BitTorrent v2 model torrents without trackers. Use BEP 5 for the verified infohash, then ordinary BitTorrent peer connections. For v2 use the truncation and full verification rules above. A reader may use peer exchange after joining. Keep all tracker, WebSeed, web fallback and unauthorized discovery routes disabled throughout the mandatory test. Ignore embedded network hints, including bootstrap nodes, when loading metainfo.

Prefer existing compatible public torrents so current holders can participate unchanged. For new material without a usable public torrent, publishers MUST support this fallback. Make one v2-only torrent per distinct nonempty file using the §6.2 dictionary layout, the lowercase file SHA-256 as the filename and a piece length of 1,048,576 bytes. Include the complete `piece layers` dictionary in the metainfo, empty when appropriate. Include only `info` and `piece layers` at the top level. Reuse index 0 for identical files. For empty files verify the empty digest and materialize locally, omitting them from the mapping. This profile requires at least one nonempty file.

Implementations may also support v1 and hybrid torrents. For a v1 route use the full v1 infohash. For hybrid routes validate both identities and layouts. Advertise any additional formats required to recover a particular capture. A v1-only exchange cannot substitute for the required v2 test. Use the verified mapping from §5.1. Reject unsupported layouts before attempting a transfer. Where a piece covers unselected data, require approval for the extra bytes or choose a different route. Never publish unselected data. Treat mapping claims as untrusted until checked against both the manifest and the actual metainfo.

Before any public lookup or connection for a model torrent, inspect verified metainfo. Reject unsafe paths and inconsistent hybrid layouts. Disable all embedded trackers, WebSeeds and other network hints before passing a torrent to a client. Reject the route if the client cannot enforce this. Never rewrite hashed `info`. For `private=1`, [BEP 27](https://www.bittorrent.org/beps/bep_0027.html) permits only the private tracker and peers it returns. Exclude that torrent from public discovery, DHT, peer exchange and local discovery. An absent private flag still requires policy approval.

A peer can supply one file or many. Verify transfer pieces and then verify the recovered files against the manifest. A partial swarm can contribute to recovery without making a complete-copy claim.

### 6.4 Publish again after the original services disappear

A willing holder can publish a one-row snapshot. Verify the retained manifest and file bytes, check redistribution terms and obtain explicit permission. Reuse the existing public metainfo when available. Otherwise reconstruct the fallback torrents from verified files, retaining the original manifest and signatures. Build the evidence bundle and publish its swarm and the available model pieces. Construct the row, publish its chunk, then publish the signed head torrent and update the signed pointer last. Offer the new publisher key through §6.1.

Other participants can retain and serve the signed evidence, regenerate the index and issue their own heads. They need neither the original publisher's private key nor permission from a registry. Reissue heads before expiry and refresh DHT announcements while sharing is enabled. Stop local announcements and uploads on withdrawal. No participant can revoke copies already retained by others.

A participant behind restrictive NAT may need a reachable volunteer to retain and serve a copy. Announcing a key cannot make an unreachable peer reachable. If no permitted route supplies a required piece, report incomplete recovery. Never report an offer or a peer count as a verified replica.

## 7. Offers, provenance and changes over time

**Optional design under review.** A peer row already identifies a transferable evidence bundle. Expiring availability statements and curator observations can augment it independently.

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

For the peer path a relay can learn a publisher key through §6.1, follow the verified pointer and retrieve the bundle named in the row. It must apply independent policy before republication.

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

**Mandatory isolation.** Simultaneously block all model hubs, original publishers, hosted indexes, application backends, HTTP(S) mirrors, external relays, trackers, WebSeeds and DNS. Disable automatic fallbacks. Allow only declared BitTorrent peers and DHT traffic in an isolated network. The generic routing node MUST NOT serve as an introducer, publisher or model holder in the cold-start test. Keep independent observers outside the client. Treat any attempted fallback as a failed run, even if the eventual download succeeds. Run any online comparisons separately. Capture outbound traffic and service logs, including DNS. Clear client caches between runs except where the test explicitly supplies state. Declare timeouts in advance.

| ID | Exercise | Pass condition | Negative control |
| --- | --- | --- | --- |
| **RR-1 · Find** | Compare an online baseline with an isolated run using only surviving peers. Sync before entering a query. Disconnect before typing. | Both searches return the exact manifest ID. No search traffic leaves the device. | A matching name with a different ID cannot satisfy the selection. |
| **RR-2 · Verify evidence** | Retrieve the original manifest envelope and all referenced claims, mappings and metainfo over BitTorrent from an independent replica. Repeat separately for offline import if supported. | Every referenced ID, signature, role, scope and mapping checks out. | Missing evidence stays unresolved. A substituted envelope fails an exact envelope request. |
| **RR-3 · Recover** | Start with no local files. Discover the public model swarms via the DHT and recover from peers alone. Trackers and hosted downloads MUST remain blocked. | Every required file matches its path, size and SHA-256 before the generation becomes visible. Record which routes supplied bytes. | Remove one required file from all sources, then test a corrupt copy. Neither run publishes a complete generation. |
| **RR-4 · Check origin** | Present the same valid capture with a prior origin pin, with a followed curator observation if supported, and without either. | The client identifies each source of evidence and applies local policy. | Removing curator trust removes its endorsement. Neither popularity nor successful recovery upgrades an unknown origin. |
| **RR-5 · Start fresh** | Start with empty client and DHT state. Supply only a generic numeric DHT routing contact, the query and independent capture trust. Withhold publisher keys, catalogs, magnets, model IDs and peer addresses for introductions or files. | Use §6.1 to discover an unfamiliar publisher, search by name and recover the exact selection through RR-2 to RR-4. Repeat through a different routing contact. | An introducer withholding a key cannot veto another route. No route means discovery unavailable. An offline import cannot pass this test. |

### Demonstrate independence

Run all cases under the same isolation. Report results by route and failure domain.

1. **Remove each operator in turn.** Disable A and recover through B, then reverse the outage from a fresh client. Include each bootstrap provider, catalog signer, metadata host, object store, tracker and shared service in the failure matrix. Trace DNS, ownership, storage and credentials. Two endpoints under one administrative account cannot count as independent operators.
2. **Wait out the original head.** Use a controlled clock or wait for expiry. Remove every prebuilt catalog, including surviving cached heads and chunks. From the surviving holders’ signed manifests and files, rebuild listings using §6.4 and require an independently signed current head. Repeat once without original torrent metadata. A permanent cache of expired snapshots only demonstrates archival access.
3. **Publish during the outage.** Generate a new catalog key and a previously unseen capture after disabling the original infrastructure. Introduce the new publisher through a surviving peer, without a vendor-issued credential, registry write or global approval. A separate clean reader must discover the new entry by name. Explicitly enroll capture trust through another channel before recovery. Repeat with one introducer omitting the new key and another providing it.
4. **Remove the last required copy.** Leave one participant with only the weights and another with only the tokenizer. Joint recovery can succeed, but neither participant alone provides redundancy. Verify honest failure after either loss.
5. **Hand the model on.** After verified recovery, confirm the receiver has uploaded and announced nothing. Obtain explicit sharing consent. Remove both initial holders. A second clean reader must discover and recover the same capture through the new holder. Verify that stopping sharing stops that holder's announcements and uploads.
6. **Lose the shared introduction route.** Suppress replies for the meeting-point infohash while leaving ordinary DHT lookups available. Repeat with a separately supplied introduction peer. Remove that fallback too and require an honest failure. This test cannot replace RR-5.

**Pass rule.** Full recovery conformance MUST include RR-1 through RR-5, their negative controls for supported features and all six independence cases across separately administered participants. For a receive-only client, use a separate consenting publisher to perform the sharing part of the handoff. HTTPS, imported data, known magnets and known publisher keys can demonstrate separate capabilities. None can substitute for trackerless discovery and recovery. A missing test means conformance has yet to be demonstrated.

Record the build, fixture ID, independent trust inputs, initial state, injected failure, surviving routes, observed outcome, elapsed time, verified file count and network isolation evidence. Redact sensitive addresses. A timeout, missing route or mutually unreachable peers means unavailable from this client in this run. It cannot establish global loss.

## 10. Privacy and operator controls

- **Receive-only by default.** Obtain separate consent before public announcements, serving metadata, uploading weights or opening ports. Disable automatic swarm uploads and announcements in receive-only mode. If a transport cannot enforce this policy, do not use it in that mode.
- **Network visibility.** Local queries stay local. Requests for evidence and files can reveal interest in a model. Peers, DHT participants and servers can observe network identifiers. Explain this before connecting.
- **Untrusted routes.** For automatic public fetches, restrict schemes and ports, validate resolved addresses at connection time and bind the connection to the validated destination. Reject loopback, private, link-local, reserved, metadata-service and mapped equivalents. Disable redirects or revalidate every hop. Never forward credentials. For optional web requests prefer configured HTTPS. Apply address checks to DHT results, peer introductions and peer exchange before dialing. Private test addresses are confined to an isolated lab. An HTTP locator and a matching key seen over HTTPS cannot independently establish first-contact trust.
- **Bound the whole operation.** Enforce per-object and aggregate byte limits, including decompression, parser depth, time, concurrency and staging space. A cap on one chunk is insufficient. Abort oversized generations explicitly. Never truncate and claim completeness.
- **Local control.** Users can remove default sources and curator keys without losing verified files. Serving requires review of redistribution terms for every member. Published metadata may persist after withdrawal. No global recall is promised.

## 11. Run the existing fixtures

From the repository root with the development dependencies installed, run the [validator](vectors/verify_omd_vectors.py) and [exchange test](../../tests/test_omd_exchange.py).

```sh
uv run python docs/rfcs/vectors/verify_omd_vectors.py
uv run pytest tests/test_omd_rfc_vectors.py tests/test_omd_exchange.py tests/test_omd_trackerless.py
```

The [five vectors](vectors/omd-v1-golden-vectors.json) use public test identities. Never enroll them in production. Vectors 1 and 2 exercise signed holdings and observations. Vector 3 has a canonical record of 1,182 bytes. Add one LF for the 1,183-byte chunk in vector 4. Vector 4 checks the signed head, 92-byte pointer, salted BEP 44 target and outer signature. Vector 5 checks one proof-of-work frame. These are fixed encoding examples, so the validator does not require that their timestamps are current.

The loopback test uses live HTTP listeners, fresh signing keys and the existing preservation verifier. The contact serves only an introduction. Each publisher serves a new head, a stable summary, the original envelope and a separate copy of the files. The client starts with no catalog key or manifest ID. It restores both members and their notices. Removing the tokenizer object prevents recovery even though discovery still succeeds.

The second test packs a new capture with a fresh signer during the outage. One contact returns an empty list. A second contact introduces the new publisher. Search succeeds, but recovery with the old trust profile fails. Only the separately supplied new trust profile permits recovery.

The [trackerless fixture](../../tests/test_omd_trackerless.py) derives the meeting-point infohash and a complete example from the public preservation fixture. It checks the path from a signed publisher pointer to the selected files using in-memory lookups. The HTTP tests exercise an optional route. None of these exercises a live DHT, actual swarm transfer, independent administration or the complete §9 suite.

### Questions for implementers

1. Can two independent clients exchange publisher hints using the BEP 10 handshake in §6.1? Measure startup time, diversity of results and behavior under omission or flooding.
2. Can a home user behind NAT introduce a new listing during the outage? Report which participants had to be reachable, which metadata they retained and how long the listing remained visible.
3. What percentage of existing public torrents can be reused safely? Measure especially large metainfo, hybrid padding, partial selections and the cost of rebuilding a missing torrent.
4. How should new readers obtain withdrawal history and compare conflicting sources? Measure the cost of refreshing separate offers without changing stable search rows.

### How to contribute

The most useful first contribution is an independent reader or publisher. Start from an ordinary DHT contact, find a new listing by name and try to recover it without any hosted services. Repeat with one required file missing. Report the draft version, the trust inputs, the results of both runs and any decisions the specification left unclear. Use the [full test suite](#9-redundancy-and-recovery-tests) when evaluating a deployment across independent operators.
