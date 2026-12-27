# RFC-001: Open Model Discovery (`omd.v1`)

**Status:** Draft 0.1 (Request for Comments, non-final, no deployed wire contract)
**Date:** 2026-12-27
**Editors:** Foxlight Foundation (seeking independent co-authors and reviewers)
**License:** Apache-2.0
**Golden test vectors:** [omd-v1-golden-vectors.json](vectors/omd-v1-golden-vectors.json) · [verify_omd_vectors.py](vectors/verify_omd_vectors.py)

> **Questions for Community Reviewers (Draft 0.1):**
> 1. **Chunking & compression profile:** Is 256 deterministic prefix chunks the right default, and should BitTorrent chunk payloads stay canonical uncompressed `.jsonl` (100% cross-implementation deterministic; HTTP uses `Content-Encoding: gzip`) or define a pinned `zstd` compression profile in Draft 0.2?
> 2. **Hash encoding:** Benchmarks below show lowercase hex is only ~8.8% larger than base64url after `gzip`. Do implementers prefer keeping lowercase hex everywhere?
> 3. **Intake anti-abuse:** Is domain-separated SHA-256 Hashcash (20 to 22 bits, ~0.2 to 1.1 s solve vs. 0.3 us verify) acceptable alongside per-subnet rate limits, or should a memory-hard option also be specified?
> 4. **Direct zero-VPS desktop handshake (§7):** Should the peer-to-peer listing handshake target an HTTP locator first, a BitTorrent BEP 10 extension, or libp2p?
> 5. **Curator key lifecycle (§6):** Is the explicit key-rotation and recovery-key model below lightweight enough for independent university and community archivists to operate?

---

## 1. Problem Statement & Conformance Profiles

Open AI model weights are preserved across many ecosystems: hosted hubs (such as Hugging Face), BitTorrent communities (such as Pirate Face and OpenFace), IPFS/Filecoin networks, institutional mirrors, and personal computers.

Hosted catalogs and centralized BitTorrent trackers are convenient for fast search and bootstrapping, **but** they share two structural fragilities:

1. **Single-domain survival failure:** If a hosted search directory or tracker domain goes offline, changes policy, or loses funding, users can no longer discover models or locate surviving peers even when thousands of verified copies still exist on disks around the world.
2. **Centralized metadata concentration:** Live keyword search against a central site exposes every user's queries and IP address to one operator; centralized trackers observe `(IP, model, timestamp)` across every sharer and downloader.

**Open Model Discovery (`omd.v1`)** defines one unified, vendor-neutral, zero-cryptocurrency protocol that **any** model catalog, archive, mirror, or local client can publish into and read from. No single company, foundation, domain, tracker, or curator is required to keep discovery, verification, and recovery working.

### Conformance Profiles (All Specified in This Document)

Rather than fragmenting the specification across multiple documents, `omd.v1` defines three modular profiles inside this RFC so each implementation only builds the role it needs:

1. **Core Profile (§3-§4, Required):** Immutable DSSE/RFC 8785 Evidence envelopes, Portable Catalog Evidence Bundles, chunked canonical `.jsonl` projections, deterministic BEP 52 v2 chunk/head torrents, signed `omd.catalog-head.v1`, 92-byte BEP 44 mutable pointers, read-only HTTP endpoints, local SQLite FTS5 indexing, and the `KS-1` through `KS-5` Kill Switch test suite.
2. **Discovery Relay Profile (§5, Optional):** For 24/7 volunteer relays and mirrors that accept bounded Hashcash-gated `POST /announce-listing` pushes from NATted home sharers, harvest and verify listing torrents, enforce Two-Partition storage and local operator blocklists/licence filters, and emit incremental deltas.
3. **Curator & Key Lifecycle Profile (§6, Optional):** For independent archivists and multi-curator trust packs publishing signed origin attestations, withdrawal tombstones, equivocation quarantine, and explicit key rotation/revocation.

Direct peer-to-peer desktop rendezvous without HTTP relays is documented as an **Open Extension Area (§7)** for Draft 0.2 feedback.

### Normative Language
The key words `MUST`, `MUST NOT`, `REQUIRED`, `SHALL`, `SHALL NOT`, `SHOULD`, `SHOULD NOT`, `RECOMMENDED`, `MAY`, and `OPTIONAL` in this document are to be interpreted as described in [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) and [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174).

---

## 2. Design Principles & Kill Switch Invariant

### Four Separated Planes

`omd.v1` separates model discovery into four decoupled planes so no single transport or operator becomes a trust authority:

```mermaid
flowchart TD
  A["Sharer / Archivist"] --> D["1. Discovery (DHT / Nostr / HTTPS / Offline Import)"]
  A --> E["2. Immutable Signed Evidence (DSSE + RFC 8785)"]
  D --> R["Optional Relays, Mirrors & Helpers"]
  E --> R
  R --> C["Rebuildable Catalog Projection (Chunked .jsonl)"]
  R --> O["3. Content-Addressed Distribution (BitTorrent / Buckets / HTTP)"]
  C --> B["4. Local Decision (Offline SQLite FTS5 Find + Local Trust)"]
  O --> V["Local Cryptographic Verification"]
  B --> V
  V --> W["Reachable Weight Holders (Trackerless DHT / Mirrors)"]
```

1. **Discovery plane:** Locates candidate publishers, relays, and signed head pointers (Mainline DHT, HTTPS mirrors, optional Nostr relays, DNS hints, or offline peer files).
2. **Evidence plane:** Portable, immutable, cryptographically signed facts (manifests, holding offers, torrent mappings, curator attestations, withdrawals, and key transitions). Every piece of evidence retains its complete original envelope.
3. **Distribution plane:** Moves immutable catalog chunks, evidence bundles, and model weights over interchangeable transports (BitTorrent, static object buckets, HTTPS mirrors, or offline drives).
4. **Local decision plane:** Runs search 100% locally on the user's device, evaluates provenance strictly against the user's own enrolled keys/curators, and requires explicit user consent before network disclosure or unconfirmed-origin saves.

### Core Invariants
- **No cryptocurrency or global consensus:** Model holdings are additive facts keyed by exact `manifest_id`. There is no double-spend problem to order globally, and no token, mining, or global ledger is used.
- **Catalogs are rebuildable projections, never trust authorities:** A catalog record is a display and routing hint. Conformant clients `MUST` verify exact manifest identities and every downloaded file's SHA-256 digest independently before accepting model bytes.
- **No compulsory root authority:** Implementations `MUST` allow users to remove any default curator or seed operator and operate with independent keys and peers.
- **Honest privacy and safety boundaries:** Syncing a whole compact catalog enables **private local search** (zero search words leave the device while typing), **not** anonymous BitTorrent downloading. Clearnet BitTorrent peers, DHT nodes, and HTTP servers still observe network addresses and requested objects. Neither a valid signature nor a valid hash implies model behavioral safety or legal redistribution permission.

### Kill Switch Acceptance Suite (`KS-1` through `KS-5`)

To claim `omd.v1` survival conformance, an implementation `SHOULD` pass all five automated acceptance gates with all named centralized origins, registries, and trackers blocked at the network layer (verified via packet capture):

| Gate | Requirement |
| --- | --- |
| **`KS-1` Discovery** | Local Find locates an exact `manifest_id` from a surviving independent participant with all named hosted catalogs blocked. Test both an online sharer and an offline sharer whose evidence is retained by another participant. |
| **`KS-2` Evidence** | Client retrieves the complete canonical manifest envelope, original signed claim, and torrent metainfo from independent peers or an imported portable evidence bundle, verifying canonical digests and signatures. |
| **`KS-3` Recovery** | With all hosted origins, central trackers, and WebSeeds blocked, client retrieves all selected model bytes from reachable independent holders and verifies every file against expected SHA-256 digests. |
| **`KS-4` Authenticity** | With upstream origins offline, client clearly distinguishes anchored provenance (previously pinned origin evidence or explicitly trusted curator attestation) from unreviewed copies, never promoting an unanchored claim to confirmed origin. |
| **`KS-5` Cold start** | A clean install with empty application and DHT state bootstraps via a surviving independent DHT entry route or an explicitly imported peer list / evidence bundle, with no required vendor server or baked-in trust root. |

Negative tests `MUST` surface honest `unavailable` or `unknown` states when no reachable peer holds all required bytes, when no bootstrap route is reachable, or when both endpoints sit behind mutually unreachable NATs.

---

## 3. Cryptographic Primitives & Canonical Encoding

`omd.v1` reuses standard, language-neutral primitives already deployed in [Portable Model Preservation v1](../protocol.md):

- **Canonical JSON:** All signed payloads, envelopes used for Evidence ID derivation, and catalog projection lines `MUST` be encoded using [RFC 8785 (JCS)](https://www.rfc-editor.org/rfc/rfc8785). Parsers `MUST` reject duplicate JSON object keys and unknown schema versions.
- **Digests:** All SHA-256 digests `MUST` be encoded as 64 lowercase hexadecimal characters (`^[0-9a-f]{64}$`).
- **Signing keys & fingerprints:** Signing uses Ed25519. Public keys in JSON are standard base64 of the raw 32-byte public key. Every key identifier `MUST` be formatted as:
  ```text
  ed25519:<lowercase-hex-sha256(raw_32_byte_public_key)>
  ```
  Key identifiers are lookup hints only; verifiers `MUST` compute the fingerprint from the actual 32-byte public key and match against independently enrolled trust where trust is required.
- **Signed envelopes:** Every signed `omd.v1` artifact uses a [DSSE v1 envelope](https://github.com/secure-systems-lab/dsse/blob/master/protocol.md) with Pre-Authentication Encoding (PAE):
  ```text
  DSSEv1 <UTF-8 payloadType byte length> <payloadType> <payload byte length> <payload>
  ```
- **Evidence ID:** The content-addressed identity of any signed evidence artifact is:
  ```text
  evidence_id = lowercase_hex(sha256(rfc8785(dsse_envelope)))
  ```
- **Manifest ID distinction:** For model manifests following [Portable Model Preservation v1](../protocol.md), `manifest_id` is the lowercase hex SHA-256 of the **canonical manifest payload bytes** inside the DSSE envelope (not the outer envelope hash). Implementations `MUST` preserve the complete original signed manifest envelope while comparing `manifest_id` against the canonical payload identity.

---

## 4. Core Profile: Evidence, Chunked Catalogs & Local Search

### 4.1 Immutable Evidence Types

Every evidence payload carries `schema_version`, issuer/curator public key and derived key ID, `manifest_id`, publisher-scoped monotonic `seq`, and `issued_at` (Unix seconds UTC). Verifiers `MUST` reject envelopes whose `payloadType` does not match the inner `schema_version`.

| Evidence Type | DSSE `payloadType` | Inner `schema_version` | Purpose |
| --- | --- | --- | --- |
| **Holding / Listing** | `application/vnd.open-model-discovery.evidence.holding.v1+json` | `omd.evidence.holding.v1` | Publisher's signed statement of a held model (`manifest_id`, `scope`, `issued_at`, `expires_at`, display hints). |
| **Torrent Mapping** | `application/vnd.open-model-discovery.evidence.torrent-mapping.v1+json` | `omd.evidence.torrent-mapping.v1` | Binds `manifest_id` to exact selected files, v1/v2 infohash, verified `.torrent` metainfo SHA-256, and `trackerless` eligibility. |
| **Curator Attestation** | `application/vnd.open-model-discovery.evidence.curator-attestation.v1+json` | `omd.evidence.curator-attestation.v1` | Independent archivist's signed observation of `manifest_id` against an upstream `origin_repository` and `origin_revision` (integrity/provenance only, never a model safety guarantee). |
| **Withdrawal / Correction** | `application/vnd.open-model-discovery.evidence.withdrawal.v1+json` | `omd.evidence.withdrawal.v1` | Signed monotonic tombstone withdrawing a live offer or superseding a prior attestation. |
| **Key Transition** | `application/vnd.open-model-discovery.evidence.key-transition.v1+json` | `omd.evidence.key-transition.v1` | Signed explicit key rotation or authorized revocation (never silent trust inheritance). |

#### Example: `omd.evidence.holding.v1` Payload
```json
{
  "schema_version": "omd.evidence.holding.v1",
  "issuer_key_id": "ed25519:39a29fabcd1dd03418942c3d9e8c164025f4ba814007e66f46e598fc2f0032b0",
  "issuer_public_key": "SwkaOT9pEYNqm8qLBMLulJ5Hg1tKILSelbElpn5dcek=",
  "manifest_id": "4f0a9056eff1c27b2668f8e5927d6b9219a78f18f71d610938bc26b04a625685",
  "seq": 1,
  "issued_at": 1798400000,
  "expires_at": 1799609600,
  "scope": "complete",
  "name": "DeepSeek-R1-Distill-Qwen-32B-Q4_K_M",
  "origin_repository": "bartowski/DeepSeek-R1-Distill-Qwen-32B-GGUF",
  "origin_revision": "0123456789abcdef0123456789abcdef01234567",
  "format": "gguf",
  "size_bytes": 19851349248,
  "file_count": 4,
  "licence_hint": "mit",
  "workloads": ["text-generation", "reasoning"]
}
```

#### Portable Catalog Evidence Bundle
A **Portable Catalog Evidence Bundle** packages a versioned JSON inventory with SHA-256 digests, the original signed manifest envelope, original signed holding/attestation envelopes, verified `.torrent` metainfo files, optional bootstrap peer hints, and plain-text offline verification instructions. Bundles `MUST NOT` contain private keys, credentials, or personal data, and `MUST` be extracted with path-traversal protection and bounded parser limits. Any client `MUST` be able to import a bundle offline and rebuild local search/verification state with zero network access.

### 4.2 Derived Catalog Record (`omd.catalog-record.v1`)

A catalog projection contains at most one RFC 8785 canonical JSON line per `manifest_id` inside canonical `.jsonl` chunk files. All display fields are untrusted hints until resolved against original signed evidence. Home desktop IP addresses `MUST NOT` appear in replicated catalog records.

```json
{
  "schema_version": "omd.catalog-record.v1",
  "manifest_id": "4f0a9056eff1c27b2668f8e5927d6b9219a78f18f71d610938bc26b04a625685",
  "name": "DeepSeek-R1-Distill-Qwen-32B-Q4_K_M",
  "origin_repository": "bartowski/DeepSeek-R1-Distill-Qwen-32B-GGUF",
  "origin_revision": "0123456789abcdef0123456789abcdef01234567",
  "format": "gguf",
  "size_bytes": 19851349248,
  "file_count": 4,
  "licence_hint": "mit",
  "workloads": ["text-generation", "reasoning"],
  "evidence": [
    {"kind": "manifest", "sha256": "4f0a9056...", "bundle_v2": "f7d6c130..."},
    {"kind": "holding", "sha256": "aa14ae9d...", "bundle_v2": "f7d6c130..."},
    {"kind": "attestation", "sha256": "a13e3787...", "bundle_v2": "f7d6c130..."}
  ],
  "torrent_hints": [
    {"source": "sovereign", "v1": null, "v2": "575b4a7f...", "mapping_sha256": "2ac9aaeb...", "trackerless": true}
  ]
}
```

#### BitTorrent BEP 27 & Metainfo Verification Rules
- A publisher `MUST NOT` set `"trackerless": true` on any torrent whose bencoded `info` dictionary sets `private = 1` ([BEP 27](https://www.bittorrent.org/beps/bep_0027.html)). Private torrents `MUST NEVER` be announced to public DHT discovery.
- Before joining a swarm using cached `.torrent` metainfo, a client `MUST` verify: (1) the bencoded `info` dictionary hashes to the advertised v1/v2 infohash ([BEP 52](https://www.bittorrent.org/beps/bep_0052.html)), (2) `private != 1` for trackerless mode, (3) all paths are safe relative paths, and (4) file paths and byte lengths match the verified manifest.
- Clients `MUST` strip or ignore unauthorized tracker URLs and WebSeeds from third-party metainfo unless explicitly permitted by local transfer policy, without modifying the hashed `info` dictionary.

### 4.3 Chunked Catalog Distribution & Deterministic BEP 52 v2 Torrent Profile

Independent publishers and relays may apply different local blocklists, licence filters, or retention policies, so two relays do not produce globally identical monolithic snapshots. Publishing one monolithic snapshot per relay fragments BitTorrent swarms and defeats peer-to-peer scaling during traffic spikes.

To guarantee cross-implementation byte identity and shared BitTorrent swarms:

1. **Deterministic 256-chunk partitioning:** Publishers `SHOULD` partition sorted `omd.catalog-record.v1` lines (sorted ascending by `manifest_id`, each line encoded as RFC 8785 canonical JSON terminated by a single LF `0x0a`) into **256 prefix chunks** (`"00"` through `"ff"`), assigning each record to the lowercase hex first byte of `sha256(manifest_id_ascii)`.
2. **Uncompressed canonical chunk identity:** Chunk `sha256` and `size_bytes` in `omd.catalog-head.v1` `MUST` be computed over the **canonical uncompressed RFC 8785 `.jsonl` bytes**. Because different `gzip`/DEFLATE implementations and OS header bytes produce non-identical compressed streams from identical inputs, Draft 0.1 hashes canonical uncompressed `.jsonl` for cross-language determinism. HTTP servers `SHOULD` apply standard transport compression (`Content-Encoding: gzip`).
3. **Normative BEP 52 v2-only torrent construction profile:** To guarantee that independent implementations derive identical BitTorrent v2 infohashes (`torrent_v2`) for identical chunk bytes or signed head bytes, `omd.v1` catalog and head torrents `MUST` construct a **pure BEP 52 v2-only** single-file `info` dictionary containing **only** the following four bencoded keys:
   - `file tree`: `{ <filename_utf8>: { "": { "length": <byte_length>, "pieces root": <32_byte_bep52_merkle_root> } } }` (`pieces root` omitted if and only if `length == 0`)
   - `meta version`: `2`
   - `name`: `<filename_utf8>`
   - `piece length`: `65536` (64 KiB; BEP 52 block size is fixed at 16 KiB)

   No v1 `pieces` field, no `private` field, and no vendor extension keys are permitted inside `info`. Canonical filenames `MUST` be:
   - Catalog chunk `<id>`: `omd-v1-chunk-<id>.jsonl` (e.g., `omd-v1-chunk-96.jsonl`)
   - Signed catalog head envelope (canonical RFC 8785 DSSE JSON): `omd-v1-head.json`

   The advertised `torrent_v2` is `lowercase_hex(sha256(bencode(info)))`, which matches `libtorrent` (`create_torrent.v2_only`, piece length `65536`) bit-for-bit.

#### Signed `omd.catalog-head.v1` Payload
Signed inside a DSSE envelope (`application/vnd.open-model-discovery.catalog-head.v1+json`):

```json
{
  "schema_version": "omd.catalog-head.v1",
  "publisher_key_id": "ed25519:b7c87f47...",
  "publisher_public_key": "/T949QSf1L83VnOcvBnHHuqOUdelbaRL74FM7uf6G7M=",
  "seq": 42,
  "issued_at": 1798400200,
  "expires_at": 1799005000,
  "projection_policy_id": "d0e8ba58...",
  "record_count": 1,
  "chunks": [
    {
      "id": "96",
      "record_count": 1,
      "sha256": "192c195d5d53da8c2d83526cc9473cfbb2a1ed09e08cbd33eb58303fcfe86dd9",
      "size_bytes": 1183,
      "torrent_v2": "7e0d7ab4dcadb74f449e743e4691d0718c1ce6b62441c8febd1fe60c187a5b6c"
    }
  ],
  "bucket_urls": ["https://catalog.example.org/omd/v1"],
  "deltas": []
}
```

### 4.4 BEP 44 Mutable Head Pointer (92 Bytes Fixed Binary)

To locate a publisher's newest signed `omd.catalog-head.v1` without HTTPS, publishers `MAY` store a [BEP 44](https://www.bittorrent.org/beps/bep_0044.html) mutable item in the Mainline BitTorrent DHT under their Ed25519 public key with UTF-8 salt `omd.catalog-head.v1`.

The BEP 44 value `MUST` point to the **signed head envelope** (never directly to an unsigned snapshot) using a compact 92-byte binary layout (well within BEP 44's 1,000-byte limit):

| Offset | Length | Field | Description |
| --- | --- | --- | --- |
| `0` | 12 | `magic` | ASCII literal `omd-head-v1:` |
| `12` | 32 | `head_evidence_id` | Raw 32-byte SHA-256 of canonical signed `omd.catalog-head.v1` DSSE envelope |
| `44` | 32 | `head_torrent_v2` | Raw 32-byte BEP 52 v2 infohash of `omd-v1-head.json` constructed per §4.3 |
| `76` | 8 | `seq` | Unsigned 64-bit big-endian monotonic sequence number (matching `head.seq`) |
| `84` | 8 | `expires_at` | Unsigned 64-bit big-endian Unix timestamp (matching `head.expires_at`) |

Clients `MUST` verify that the fetched signed head envelope hashes to `head_evidence_id`, matches the BEP 44 publisher public key, matches `head_torrent_v2`, `seq`, and `expires_at`, and advances monotonically over the highest persisted `seq` for that publisher key.

### 4.5 Well-Known Read-Only HTTP Endpoints (Optional Optimization)

HTTP mirrors, relays, and static buckets `MAY` expose the following read-only paths under `/.well-known/open-model-discovery/v1/`:

| Path | Recommended Cap | Content |
| --- | --- | --- |
| `peers.json` | 1 MiB | Signed mirror/relay cards for peer discovery. |
| `catalog/head.json` | 256 KiB | Signed `omd.catalog-head.v1` DSSE envelope (sized for 256 chunks, deltas, and DSSE base64 overhead). |
| `catalog/chunks/<00..ff>.jsonl` | 8 MiB uncompressed | Canonical RFC 8785 `.jsonl` chunk matching `head.chunks` (served with HTTP `Content-Encoding: gzip`). |
| `catalog/deltas/<id>.jsonl` | 4 MiB uncompressed | Optional incremental delta bound to exact base and target chunk digests (served with HTTP `Content-Encoding: gzip`). |
| `evidence/<evidence_id>.json` | 8 MiB | Immutable signed evidence envelope verified by `sha256(rfc8785(envelope)) == evidence_id`. |
| `manifests/<manifest_id>.json` | 8 MiB | Original signed manifest envelope; verify canonical payload identity == `manifest_id`. |
| `torrents/<infohash>.torrent` | 8 MiB | Verified `.torrent` metainfo blob. |

Clients `SHOULD` prefer BitTorrent swarms and static object buckets (`bucket_urls`) for bulk chunk transfers and use origin HTTP relays primarily for small heads, deltas, and on-demand evidence fetches.

### 4.6 Local SQLite FTS5 Search Index (Informative Reference)

Clients rebuild a local search index from verified chunks and local trust state. Standard SQLite FTS5 (`unicode61 remove_diacritics 2`) splits hyphenated model names (such as `DeepSeek-R1-Distill-Qwen-32B-Q4_K_M`) into searchable tokens:

```sql
CREATE TABLE models (
  manifest_id       TEXT PRIMARY KEY,
  name              TEXT NOT NULL,
  origin_repository TEXT,
  origin_revision   TEXT,
  format            TEXT NOT NULL,
  size_bytes        INTEGER NOT NULL,
  file_count        INTEGER NOT NULL,
  licence_hint      TEXT,
  workloads_json    TEXT NOT NULL,
  evidence_json     TEXT NOT NULL,
  torrents_json     TEXT NOT NULL,
  curator_count     INTEGER NOT NULL DEFAULT 0, -- counted strictly against locally followed curators
  updated_at        INTEGER NOT NULL
);

CREATE VIRTUAL TABLE models_fts USING fts5(
  name, origin_repository, format, licence_hint, workloads_json,
  content='models', content_rowid='rowid',
  tokenize='unicode61 remove_diacritics 2'
);
```

*Implementation note:* Do **not** include `-`, `_`, `.`, or `/` in FTS5 `tokenchars`; benchmarks confirmed that adding `tokenchars '-_./'` fuses hyphenated model names into single unsearchable tokens and breaks queries such as `"deepseek 32b gguf"` and `"bartowski q4_k_m"`.

Local UIs `MUST` display provenance state (e.g., confirmed by N locally followed curators vs. unreviewed claim) separately from observed network availability and licence hints.

---

## 5. Optional Profile: Discovery Relays & Bounded Intake

Volunteer **Discovery Relays** (which host zero model weights) and full mirrors bridge NATted home desktops into the 24/7 catalog mesh. Relays are optional resilience multipliers; no single relay is required.

### 5.1 Hashcash-Gated Listing Intake (`POST /.well-known/open-model-discovery/v1/announce-listing`)

To let a NATted home sharer announce its signed holding/listing evidence without relying on third-party Nostr relays, consenting relays `MAY` expose `POST /.well-known/open-model-discovery/v1/announce-listing` accepting an `omd.listing-announce.v1` JSON frame (recommended cap: **4 KiB**):

```json
{
  "schema_version": "omd.listing-announce.v1",
  "audience": "https://relay.example.org",
  "epoch_day": 20814,
  "evidence_id": "aa14ae9d3a0449445a2e0dd99d9b9d635bdece64e452ab1d14b748fd1b1c006f",
  "listing_envelope": { "...": "signed omd.evidence.holding.v1 DSSE envelope" },
  "pow_bits": 20,
  "pow_nonce": "57f18"
}
```

#### Server Verification Order (Cheap Checks First)
1. **Framing & size cap:** Reject bodies exceeding the frame limit (4 KiB) before parsing JSON.
2. **Server-enforced PoW & audience check (before Ed25519 or network fetches):**
   - `audience` `MUST` match the relay's canonical base URL.
   - `epoch_day` `MUST` be within `[-1, +1]` of the current UTC day (`floor(unix_time / 86400)`).
   - `pow_bits` `MUST` be `>=` the relay's configured server minimum (never trust a smaller caller-supplied difficulty; recommended initial baseline `20` to `22` bits).
   - Compute:
     ```text
     pow_digest = sha256(
       "omd.listing-announce.v1:" || raw_32_byte(evidence_id) || ":" ||
       ascii(epoch_day) || ":" || utf8(audience) || ":" || ascii(pow_nonce)
     )
     ```
     Verify `leading_zero_bits(pow_digest) >= server_min_pow_bits`.
3. **Replay cache:** Maintain a bounded idempotency/replay cache keyed by `(evidence_id, epoch_day)`. Replayed requests `MUST NOT` trigger repeated harvest work.
4. **Envelope & signature verify:** Confirm `sha256(rfc8785(listing_envelope)) == evidence_id` and verify the DSSE Ed25519 signature before queuing bounded DHT listing harvest.

### 5.2 Anti-Abuse Budgets, Two-Partition Storage & Incremental Deltas
- **Rate limits & harvest caps:** Relays `MUST` enforce bounded per-subnet intake limits (starting baseline: 10/hour per IPv4 `/24` or IPv6 `/48`, 200/min global, fair backpressure for shared NAT), bounded concurrent listing harvests (e.g., 4 concurrent, 16 MiB max per unverified harvest, 20 s deadline), and total disk/ingress/egress caps.
- **Two-Partition storage (recommended):** Separate protected storage (e.g., 80% for locally pinned evidence, operator-approved sources, and followed-curator-attested records) from a general bounded LRU partition (e.g., 20% for new/unreviewed claims). Unverified key-count-only claims `MUST NOT` auto-promote into protected storage or evict pinned/protected records.
- **Incremental deltas:** Relays emitting `catalog/deltas/<id>.jsonl` `MUST` bind each delta to exact base and target chunk digests plus `projection_policy_id` and ordered additions/removals so clients apply deltas atomically or fall back cleanly to chunk sync.
- **Operator agency:** Every relay `MUST` support local `manifest_id` blocklists and optional licence-family indexing filters that apply strictly to that relay's own caches and published heads without re-importing blocked entries via gossip.

---

## 6. Optional Profile: Curators, Reconciliation & Key Lifecycle

### 6.1 Multi-Curator Attestation Packs
- Independent archivists, universities, or communities `MAY` publish signed `omd.evidence.curator-attestation.v1` envelopes attesting that an exact `manifest_id` matched an upstream `origin_repository` and `origin_revision` at `observed_at` via `observation_method`.
- Curator packs are **local trust inputs only**, never global admission gates. Users `MUST` be able to add or remove any curator key independently of their saved model bytes.
- Clients `MUST` evaluate `curator_count` strictly against locally followed curator keys and never label a model "safe" or "Sybil-proof" solely from attestations or peer counts.

### 6.2 Reconciliation, Equivocation & Withdrawals
- **Immutable evidence union:** Valid signed evidence merges by `evidence_id` (commutative, associative, idempotent set union). Bounded, expiring, operator-filtered projections legitimately differ across operators while sharing identical unaffected chunks.
- **Monotonic sequence & equivocation quarantine:** For publisher-scoped offers, resolve the active offer by highest valid signed `seq`. Two valid envelopes from the same `issuer_key_id` and `manifest_id` with identical `seq` and differing payloads constitute **equivocation**: implementations `MUST` quarantine both and surface the conflict rather than silently picking one.
- **Withdrawal tombstones:** Publishers withdraw a live offer by issuing a signed `omd.evidence.withdrawal.v1` with a strictly higher `seq`. Implementations `MUST` retain per-issuer high-water sequence marks and tombstones for at least the maximum accepted offer lifetime plus bounded clock skew so stale replicas cannot resurrect withdrawn offers.

### 6.3 Key Rotation & Compromise Policy
- **Planned rotation:** An `omd.evidence.key-transition.v1` envelope `MUST` be signed by the prior key and include proof of possession of the new key. Clients `MUST` require explicit policy before inheriting curator trust across a rotation.
- **Compromise / loss:** A compromised key cannot reliably attest to its own recovery. Revocations `MUST` be signed by a previously enrolled recovery/trust key or configured explicitly by the local user. Implementations `MUST NOT` promise instantaneous global revocation.

---

## 7. Open Extension Area (Draft 0.2): Direct Desktop-to-Desktop Zero-VPS Handshake

When all HTTP relays, buckets, and Nostr relays are unavailable, Mainline DHT [BEP 5](https://www.bittorrent.org/beps/bep_0005.html) lookups against a shared listing rendezvous key (`omd.listing-rendezvous.v1`) return `(IP, port)` endpoints rather than Ed25519 signing keys, while [BEP 44](https://www.bittorrent.org/beps/bep_0044.html) mutable lookups require already knowing the publisher's public key.

To close this gap cleanly without stalling Draft 0.1, Draft 0.2 seeks community input on one interoperable direct handshake returning a signed listing card + live key-possession challenge:
- **Candidate A (Reachable HTTP locator):** Reuse a bounded read-only HTTP `/.well-known/open-model-discovery/v1/listing-card.json` endpoint on UPnP/port-mapped hosts (zero new wire protocols, works only when HTTP port is reachable).
- **Candidate B (BitTorrent BEP 10 extension):** Lightweight metadata-only extension message on the existing BitTorrent port (`ut_omd_listing`), reusing existing NAT/uTP hole-punching.
- **Candidate C (libp2p stream protocol):** Dedicated `/omd/listing/1.0.0` stream over QUIC/AutoNAT for clients already bundling libp2p.

Unreachable peers behind strict CGNAT on both sides cannot establish direct connections under any candidate; implementations `MUST` report unavailable connectivity honestly rather than masking it.

---

## 8. Empirical Benchmark Baseline (Draft 0.1 Measurements)

Measured on `macOS arm64` (10-core Apple Silicon, Python 3.11.17, SQLite 3.53.1) using deterministic synthetic catalogs containing **real high-entropy SHA-256 digests** (1 to 3 evidence references and 1 to 2 torrent hints per model).

### 8.1 Sizing & 256-Chunk Swarm Deduplication

| Dataset | Raw JSONL | `gzip -6` (B/record) | 256 Chunks Total (Median) | 500-Record Delta | Chunks Byte-Identical if Relay Blocks 1 / 50 Models |
| --- | --- | --- | --- | --- | --- |
| 10,000 models (hex) | 10.11 MB | 2.99 MB (313.5 B) | 3.18 MB (12.8 KB) | 153.7 KB | 99.61% / 82.81% |
| 10,000 models (base64url) | 8.50 MB | 2.73 MB (286.0 B) | 2.89 MB (11.4 KB) | 140.4 KB | 99.61% / 83.20% |
| **100,000 models (hex)** | **101.09 MB** | **29.85 MB (313.0 B)** | **30.16 MB (120.2 KB)** | **152.1 KB** | **99.61% / 81.25%** |
| 100,000 models (base64url) | 84.99 MB | 27.22 MB (285.5 B) | 27.49 MB (109.8 KB) | 140.0 KB | 99.61% / 82.03% |

**Key findings:**
1. Lowercase hex adds only ~8.8% over base64url after `gzip -6` (because Huffman coding already approaches the 256-bit Shannon entropy floor), justifying lowercase hex everywhere.
2. Splitting 100,000 models into 256 prefix chunks adds only **1.0%** total size overhead while keeping **99.61%** (255/256) of chunks byte-identical when an operator blocks 1 model and **81.25%** (208/256) identical even when 50 models differ.

### 8.2 Local SQLite FTS5 Index & Query Latency (200 Queries)

| Scale | Ingest + FTS5 Build | SQLite Disk Size | Query p50 | Query p95 | Query p99 |
| --- | --- | --- | --- | --- | --- |
| 10,000 models | 0.11 s | 11.28 MB (1,183 B/rec) | 0.33 ms | 1.74 ms | 4.95 ms |
| **100,000 models** | **1.08 s** | **116.77 MB (1,225 B/rec)** | **2.84 ms** | **16.10 ms** | **16.78 ms** |

### 8.3 Intake Hashcash PoW (`omd.listing-announce.v1`, ~3.35M SHA-256/s)

| Difficulty | Solve Median | Solve Mean | Solve Max | Relay Verify Median |
| --- | --- | --- | --- | --- |
| 18 bits | 0.047 s | 0.102 s | 0.552 s | 0.29 us |
| **20 bits** | **0.200 s** | **0.240 s** | **0.516 s** | **0.29 us** |
| **22 bits** | **1.076 s** | **1.292 s** | **2.691 s** | **0.30 us** |

---

## 9. Ecosystem Interoperability Mapping

`omd.v1` is additive and does not ask existing ecosystems to replace their formats or tooling:

- **Hugging Face captures:** Any client or archivist pinning a repository commit and file SHA-256 tree can emit a standard manifest + `omd.evidence.holding.v1` (and optional `omd.evidence.curator-attestation.v1` recording the observed commit).
- **Pirate Face & OpenFace:** Existing public BitTorrent swarms (`private != 1`) map directly into `omd.evidence.torrent-mapping.v1` + cached `.torrent` metainfo alongside exact file SHA-256 maps, letting those swarms remain discoverable and trackerless-recoverable even if a hosted directory or tracker goes down.
- **IPFS / Storacha / Object Buckets:** Static catalog chunks and portable evidence bundles are plain immutable files that replicate unmodified over IPFS/CAR, Cloudflare R2, S3, or institutional HTTP mirrors.
- **Local inference platforms:** Verified recovered weights hand off cleanly as plain files to any runtime (including Skulk, Ollama, llama.cpp, LM Studio, and MLX) with zero runtime lock-in.

---

## 10. Security, Privacy & Operator Policy Considerations

- **SSRF & DNS rebinding:** All automatic discovery fetches (peer cards, bucket URLs, HTTP mirrors) `MUST` validate resolved IP addresses at connection time, reject loopback/link-local/private/reserved/metadata ranges (including IPv4-mapped IPv6), restrict redirects, and never forward credentials.
- **First-contact HTTP-to-HTTPS upgrade:** If a raw-IP HTTP bootstrap endpoint (such as a port-80 `peers.json` locator) is used to discover an HTTPS mirror URL, the client `MUST` treat it as an untrusted locator and verify that the upgraded HTTPS endpoint presents the exact same signed Ed25519 identity before pinning it.
- **Bounded resources & anti-abuse:** Every parser, decompression stream, staging directory, intake queue, and cache `MUST` enforce strict size, nesting, concurrency, and timeout ceilings before committing state. Relays `MUST NOT` promote unverified key-count-only claims into protected storage partitions.
- **Receive-only honesty:** Clients in receive-only mode `MUST NOT` upload catalog chunks, model bytes, or public announcements without explicit opt-in consent.
- **Operator agency:** Relay and mirror operators `MUST` have local `manifest_id` blocklists and optional licence-family filters that govern their own indexing and published projections without blocking sibling operators. Distributed metadata cannot be globally recalled; operators and publishers `MUST` be informed of this limit before opting in.

---

## 11. Golden Test Vectors & Reference Validator

Five deterministic, test-only golden vectors are published in [omd-v1-golden-vectors.json](vectors/omd-v1-golden-vectors.json) and verified by the standalone validator [verify_omd_vectors.py](vectors/verify_omd_vectors.py) (which independently checks RFC 8785 canonicalization, DSSE v1 Ed25519 signatures, prefix chunk assignment `96`, canonical BEP 52 v2 infohashes for both `omd-v1-chunk-96.jsonl` and `omd-v1-head.json`, the 92-byte BEP 44 pointer, and the 20-bit Hashcash frame):

1. `vector_1_holding_evidence`: Signed `omd.evidence.holding.v1` DSSE envelope, canonical payload SHA-256, and Evidence ID.
2. `vector_2_curator_attestation`: Signed `omd.evidence.curator-attestation.v1` DSSE envelope and Evidence ID.
3. `vector_3_catalog_record`: Canonical RFC 8785 `omd.catalog-record.v1` projection and SHA-256.
4. `vector_4_catalog_head_and_bep44`: Signed chunked `omd.catalog-head.v1` DSSE envelope (chunk `96` with reproducible BEP 52 v2 infohash `7e0d7ab4...`) and exact 92-byte BEP 44 mutable pointer (head BEP 52 v2 infohash `55e846e8...`).
5. `vector_5_pow_announce_frame`: Valid 20-bit Hashcash `omd.listing-announce.v1` intake frame (1,393 bytes, verified SHA-256 `000008cd...`).

Run locally (requires Python 3.11+, `rfc8785`, and `cryptography`):

```sh
python docs/rfcs/vectors/verify_omd_vectors.py
```

---

## Appendix A (Non-Normative): Reference Implementation Mapping (Sovereign)

Foxlight Sovereign (`foxlight-model-preservation`) plans to serve as the first reference implementation of `omd.v1` while maintaining full backward compatibility with [Portable Model Preservation v1](../protocol.md):

- **Existing foundations reused:** RFC 8785 + DSSE v1 Ed25519 signing, self-certifying `MirrorCard`s, hybrid v1+v2 BitTorrent listing torrents + BEP 44 pointers, static R2/S3 bucket mirrors, and pinned-DNS bounded HTTP transport.
- **Participation roles:** Receive-only desktop Find (default), opt-in desktop Catalog Helper, optional lightweight Docker Discovery Relay (`SOVEREIGN_MIRROR_ROLE=relay`, zero model weights), and full Docker Sovereign Mirrors (`ghcr.io/foxlight-foundation/sovereign-mirror`).
- **Trust independence:** Foxlight keys and seed mirrors are removable; any third-party implementation or community curator can operate an independent `omd.v1` ecosystem with zero Foxlight involvement.
