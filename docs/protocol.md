# Portable model preservation v1

This is the implemented v1 contract. The Python models in
`src/foxlight_model_preservation/models.py` and the published JSON schemas define
accepted fields. Unknown manifest/envelope fields and versions fail closed.
Retained descriptive model-card bodies have an extensible reader contract,
described below; this does not extend the interpreted manifest or artifact format.
A future incompatible format requires a new schema version and signing domain.

[Portable Model Format draft 0.1](portable-model-format.md) is a separate,
explicitly versioned meta-format with its own signing domain. The implemented
bridge preserves this v1 contract, original envelope bytes and existing kits;
it does not reinterpret released v1 payloads or require their migration.

A preservation set describes **one declared workload closure**. Every member has
an exact origin repository and 40-hex revision, an artifact identity, a role,
format, optional loader root, retained original card, intake declaration, and
explicit files. Dependencies reference other member IDs. The graph must be
acyclic and every member reachable from the root. Completeness is relative to
this selection; pack cannot infer an omitted projector, tokenizer or engine.

A file identity is its canonical relative path, integer byte length and SHA-256.
Member directories prevent collisions between repositories. Paths reject
traversal, absolute paths, symlinks, non-portable aliases, case collisions and
file/directory overlap. Files are regular files only. Metadata is bounded to
8 MiB, members to 256, total files to 100,000, paths to 64 components, and byte
counts to the RFC 8785 safe integer range. An envelope's base64 overhead counts
toward the metadata limit.

## Identity and signatures

Manifest payloads use [RFC 8785 canonical JSON](https://www.rfc-editor.org/rfc/rfc8785).
The manifest ID is the lowercase SHA-256 of those exact canonical payload bytes.
A [DSSE v1 envelope](https://github.com/secure-systems-lab/dsse/blob/master/protocol.md)
contains the base64 payload, `payloadType`, and Ed25519 signatures. Signing uses
the standard DSSE pre-authentication encoding:

```
DSSEv1 <UTF-8 type byte length> <type> <payload byte length> <payload>
```

Bundle type: `application/vnd.foxlight.model-preservation.v1+json`.
Catalog type: `application/vnd.foxlight.model-preservation.catalog.v1+json`.
Each legacy signature's `keyid` is `ed25519:` plus SHA-256 of the raw 32-byte public key.
The key ID is a lookup hint, never a trust grant. A verifier checks the fingerprint
against independently enrolled public keys and counts distinct valid non-revoked
keys toward the explicit threshold. It checks the expected payload digest,
signing domain, canonical encoding and strict semantics. Duplicate JSON keys,
unknown versions and changed files fail verification.

The owner signature authenticates an **owner capture**. Retaining a registry card
or writing an origin revision does not prove upstream authorship, turn legacy
bytes into a registry-verified artifact, or qualify inference. A newly computed
hash is an exact local identity, not new upstream evidence. Intake is an
operator's recorded audience/terms decision, not a license grant.

### Experimental hybrid verification

The Python API can also read and sign with ML-DSA-65. Upgrade readers first.
Sovereign 1.1.10 rejects a dual-signed envelope even when it has a valid
Ed25519 signature. The default key generator and CLI signing path still use
Ed25519. The published v1 schemas describe the original wire format.

A `foxlight.model-preservation.trust.v2` profile keeps the existing flat key
list, revocations and total threshold. To require a valid signature from each
algorithm, add this field to the independently enrolled profile.

```json
{"minimum_signatures": {"ed25519": 1, "ml-dsa-65": 1}}
```

Both minimums and the total threshold must hold. For example, two valid
Ed25519 signatures cannot satisfy the ML-DSA-65 requirement. Each active key
counts once. Without minimums, the total threshold alone applies. Adding a
signature to an envelope cannot change the recipient's policy.

An ML-DSA-65 entry carries `"alg": "ml-dsa-65"`. Its key ID is `ml-dsa-65:`
followed by the lowercase SHA-256 hex digest of its 1,952 raw public key
bytes. Pure ML-DSA-65 signs the same DSSE pre-authentication encoding with
the ASCII context `dsse-v1`. The 3,309 signature bytes use base64. Ed25519
entries must omit `alg`. The algorithm must match the key ID prefix.
Unknown algorithms and unenrolled keys never count.

`archives.reattest_archive` takes a store, exact manifest ID, current trust,
signing keys and a separate `target_trust`. It checks all objects before
signing the existing payload and verifies both policies before replacing the
outer envelope. The manifest ID and any embedded source evidence stay intact.
The envelope bytes change, so keep any copies or recovery kits that pin the
original wrapper. Enrolling the new public keys is a separate decision.

## Storage and publication

```
manifests/<manifest-sha256>.json    # DSSE envelope
objects/sha256/<file-sha256>        # exact file bytes
```

The manifest identity excludes transport URLs. The same bytes can be hosted by
any ordinary static HTTPS server or filesystem. A signed catalog has unique
entry IDs, exact manifest IDs and replaceable mirror hints; it has a separate
signing domain. The reference client pins the catalog digest explicitly. It does
not treat a pinned historical catalog as fresh update metadata or perform an
implicit latest-version lookup. Use separate owner/catalog trust files for
separate roles. `fetch-catalog` accepts a distinct `--bundle-trust` for model
signers; absent that option, the explicitly supplied trust profile authorizes
both domains. There is no compulsory Foxlight key, online catalog or account.

The separate [followed-source profile](discovery.md) uses stock TUF top-level
metadata to authenticate updates to a target named `catalog.json`. Its explicit
source/catalog-target/cache versions leave this immutable catalog v1 unchanged.
Discovery authority can list exact candidates and supplier hints; it cannot
enroll model signers, change original cards or grant runtime execution. Search
uses locally accepted metadata and never performs an implicit network refresh.

The optional [peer source profile](peer-discovery.md) wraps the original source
bootstrap with a pinned IPNS key and immutable snapshot hints. Its published
[JSON schema](../src/foxlight_model_preservation/resources/peer_source_v1.json)
is derived from `PeerSource`. IPNS/UnixFS locate content; the same TUF and model
authorities authenticate it. No v1 manifest or catalog semantics change.

The separately versioned [handoff wrapper](handoffs.md) carries one unchanged
HTTP invitation, peer model invitation or peer source and bounded numeric
starting contacts. Its routing identity grants no trust, network participation
or serving permission. The signed model/source identities stay unchanged.

Pack and fetch write content to private temporary files, check the actual
length/hash, fsync, and replace within the selected store. A nonblocking kernel
writer lock fences concurrent writers. The envelope is published last, after
all required objects pass read verification. Partial objects alone are not a
complete generation. When the store already holds an envelope for the identical
payload, pack and fetch keep its signatures after the new ones (within the
32-signature and metadata limits), so re-signing a capture or fetching under a
lower threshold cannot strip another signer. A local signer may replace its
own signature. If the combined signatures exceed either limit, publication
fails and keeps the previous envelope. An unparseable or different
envelope is replaced. Verify always rehashes actual stored bytes. A previously
verified store can later be corrupted and must be checked again.

An explicitly selected mirror can recover an interrupted completion offline with
`mirror recover`. It checks the original accepted authority and every actual
object before publishing a missing intake wrapper and the retained receipt.
Partial bytes are never promoted. This local operation changes no signed format
or identity, starts no networking, and preserves operator block/pin and resource
policy. See [mirror recovery](persistent-mirrors.md#inspect-and-recover-retained-copies).

Mirror owner-state v5 separately retains original authenticated source wrappers
and a private selection-authority binding before receiving objects. Source,
catalog/entry attribution, trust/terms and transfer allowance stay with that exact
wrapper. This metadata is not a published generation or public route. Older mirror
owners refuse v5; unchanged complete stores and kits remain independently usable
by existing archive readers. Legacy source selections without an original private
record still require their published wrapper for offline recovery.

Owner-state v9 adds independent exact OpenFace held-file sharing choices. Its
local binding digest uses the `sovereign.openface-sharing.v1` domain and includes
the selected repository/revision/scope, both torrent identities, original
metadata digests and lengths, source and exact manifest/object mapping.
Checking receipts grant no authority. Disabling a binding narrows the existing
restart grant; a fresh explicit approval is required to re-enable it and clears
restart permission. A separate `sovereign.openface-sharing-review.v1` digest
binds the exact binding, policy and monotonic local decision counter, so an
older review cannot undo a later withdrawal. The counter stays outside binding
and restart identity. Older owners refuse v9. With OpenFace unused, legacy wire
encodings and policy IDs remain unchanged. This local extension changes no
signed archive, kit, publisher-trust or public-listing format. See the
[operator preview](openface.md#operator-preview-share-an-exact-held-copy).

Restore verifies the store, copies and verifies each declared file into a fresh
private tree, then publishes that tree into a newly reserved empty destination.
It refuses existing destinations and never adds files to an existing installation.
It emits `members/<id>/<path>` plus `.preservation/envelope.json`. Runtime
requirements are recorded separately; restore does not install engines, import
code, execute models, or register cards with an inference runtime.

POSIX descriptor-relative operations and writer locks currently require Linux
or macOS and a filesystem implementing ordinary rename/fsync/flock semantics.
Mounted NAS support depends on those semantics; there is no automatic mount or
volume-sentinel management. Use an explicit verified mount. Restore uses isolated
copies or copy-on-write clones (`fclonefileat` on macOS APFS, `FICLONE` on Linux
Btrfs/XFS, each producing a distinct inode and verified by SHA-256 readback),
never hardlinks or symlinks back into a mutable source.

The separate optional [I2P pilot](i2p.md) wraps one unchanged signed recovery
kit in a bounded unsigned I2P-only offer. Independent model trust and exact
original envelope/closure verification still apply. Receiving can upload and
requires separate explicit I2P and payload-sharing grants; no existing download
implicitly starts this transport. No model or catalog signing domain changes.

The independent app's private `sovereign.local-owner.v2` journal separately
records backup, publication and finite sharing jobs. Validated v1 owner metadata
is retained before upgrade; older owners refuse v2. Signed archives and kits
are unchanged. See [the independent app](sovereign-desktop.md#backup-folders-and-public-sharing).

Recovery-kit export additionally reopens and hashes the completed output before
publishing it. `model-preserve kit-verify MANIFEST --kit FILE --trust TRUST`
authenticates and streams every kit object without creating an imported store.
`kit-inspect` remains metadata-only. Embedded candidate keys never substitute
for the independent trust supplied to `kit-verify`.

## Transfer and serving

Fetch authenticates the exact manifest before requesting model bytes. It tries
only supplied sources, resumes hash-named partial objects, validates exact HTTP
ranges/lengths, and verifies complete hashes before publication. Bad prefixes
are discarded and a clean retry is permitted. Both declared bundle size and
actual object bytes across retries have a cap (default 20 GiB). Metadata has its
own per-source 8 MiB cap; source count is bounded. Disk space is checked with a
16 MiB reserve. There is no automatic storage purchase, eviction or repair job.

HTTPS uses the system certificate store and hostname verification. The actual
connection is pinned to a validated DNS result. Non-global addresses and plain
HTTP require separate explicit flags. No redirects, credentials, proxy environment
variables, encoded responses or upstream file-list lookups are used. The client
makes direct connections: it is **not a proxy or anonymity client**. Socket
operations have timeouts and a deadline is checked between reads/attempts. OS DNS
resolution and local filesystem stalls are not interruptible by this deadline.
Budgets count application object bytes, excluding HTTP/TLS overhead and metadata.

`seed` is an explicitly started, bounded reference HTTP(S) server. It verifies
selected bundles before listening, serves only exact selected manifest/object
paths, supports one byte range, limits worker count and reserves an upload budget
before each response. Interrupted responses consume their reserved budget. It has
no upload, discovery, directory-listing, administration or proxy endpoints. It
keeps no request-history log. It does not reload new bundles automatically. The separately opted-in
[persistent mirror controller](persistent-mirrors.md) adds verified selection
reconciliation, conservative durable budgets and operator-controlled retention.
It does not change signed manifests, discovery authority or runtime trust.
The owner's v3 mirror-state profile also permits independently reviewed local
public selections without a catalog. It pins the original wrapper hash, records
no fabricated source identity and grants no network retry route. New selections
invalidate standing restart permission; existing v1/v2 policy identities remain
unchanged. This owner-state extension does not extend the signed v1 transport
domain or flatten PMF into it.
The optional owner-state v4 profile separately binds HTTP serving enablement.
Disabling it opens no HTTP listener and grants no native participation. Its
configuration clears restart permission; legacy v1/v2/v3 wire state and policy
identities remain unchanged. This does not change outbound source permissions,
signed archive domains or the explicit native sharing/retention boundary.
Public binding additionally requires every member's audience to be `public`.
An ordinary read-only static HTTPS server is the preferred durable hosting path.

## Optional local worker controls (0.2.0)

Read-only plans, bounded progress/cancellation and per-operation transfer receipts
are library/client controls; they do not change v1 signed bundle payloads, IDs or
public transport paths. `.operations/` is trusted local accounting and is never
served by the reference seed. A named transfer reserves object-byte credit before
reading and retains conservative charges across restarts. Without an operation
ID, the existing per-invocation actual-byte policy applies. All required file
hashes still verify before final publication. See [worker controls](jobs.md) for
accounting exclusions, cancellation/commit semantics and host responsibilities.

## Optional retained public cards (0.3.0)

The existing `retained_card` object can carry the typed
`foxlight.retained-card.v1` profile: an existing public model-card envelope and
an optional `foxlight.registry-proof.v1` archive. This does not change the bundle
v1 signing domain, identity, paths or owner-capture attestation. The receiver
must independently verify registry evidence; preserving arbitrary metadata or
serializing a verification label never grants registry authority. See
[cards and provenance](cards-and-provenance.md) for exact encoding, trust and
historical-recovery semantics.

When Find saves a single, supported model from a pinned file selection,
the owner can compile a card from the reviewed inventory and downloaded
headers before signing. The bundle must fit the selected files and account
for every selected weight. The owner records the exact bundle identifier,
loader root and format in the existing member. This uses the same retained
card encoding, with no registry proof. It requires no additional remote
lookup during packing and grants no permission to run or publish the model.

Ambiguous or unsupported files can still be preserved as files. Previously
retained cards and registry proofs keep their exact encoding. A later
reader must verify the capture and apply its own execution policy.

## Additive card metadata

The preservation card reader accepts new descriptive properties, including nested
properties and string vocabulary names. It retains their exact JSON values in the
card identity and retained base64 payload. It does not discard unknown properties,
fill in new defaults, migrate old identities, or interpret new runtime behavior.
Known fields retain their structural constraints. Receiver-only `registry_*`,
`is_custom` and `qualification_only` projections remain prohibited.

The frozen original writer schema remains available. The published
[preservation reader schema](schemas/PreservedModelCardBodyV1.json) documents this
additive contract. Existing cards and signed captures keep their identities and
continue to verify. Readers released before this additive contract can still
reject newer cards; consumers must update once to obtain this reader behavior.

Selected artifact envelopes, bundle/file selection, signed manifests, trust
records and schema versions remain closed. Changing their interpreted semantics
requires an explicitly supported format version. A new descriptive property
cannot amend the manifest's file graph. Completeness and file-evidence coverage
are relative to the explicit selection, never inferred from unfamiliar metadata.
Preserving and restoring a newer card does not establish that an older inference
runtime can install or execute it. That runtime must validate its own supported
semantics and dependencies before use.

## Public publication and optional BitTorrent adapter

A separate reviewed public publication removes recognized private operational
evidence and requires explicit retained-member terms plus a distinct publishing
key. It uses the existing v1 format and signing domain; it does not relabel a
private envelope, invent registry authority or start serving.

The optional libtorrent adapter exports only authenticated public selections as
standard torrent metainfo and a public mirror tree. Export does not participate
in a network. Explicit seeding starts one seed-only session; ordinary receiving
and verification remain unchanged. The torrent's transfer identity is distinct
from the signed preservation identity. Verification of the expected manifest and
all actual SHA-256 file bytes remains mandatory. See [public sharing](public-sharing.md)
for privacy, stop/limit semantics and external-client receiving instructions.

## Public invitations (0.6.0)

`foxlight.model-preservation.invitation.v1` carries an exact public manifest ID,
the original DSSE envelope, candidate `TrustProfile` and 1–16 unsigned HTTP(S)
mirror bases. The complete canonical wrapper is bounded to 8 MiB, including
base64 overhead. Unknown wrapper fields/versions and duplicate JSON keys refuse.
Every member must already have public audience. Embedded candidate keys can
validate self-signatures but do not authenticate an owner. Receiving requires
independently selected trust or an explicit first-contact fingerprint choice;
it grants neither registry authority nor code consent. Mirror hints contain no
credentials, query, fragment or local path. They cannot amend the signed model
identity. Inspection/export are metadata-only and start no network. Actual
receiving uses the same pinned-DNS, finite-budget, full-byte-verification fetcher.
See [invitations](invitations.md) for CLI and application use.

Publication requests may optionally include bounded publisher-supplied UTF-8
notices. Each creates a new `NOTICE.publisher.txt` object bound into that member's
public file table and notice list. It cannot replace a source file or remove an
original required notice. It is owner evidence, not original upstream evidence;
changing its contents changes the public manifest identity. This is additive to
the publication request; existing v1 manifests, envelopes and identities remain
unchanged. Pure metadata review and actual publication are separate checks.

## Self-contained recovery kits (v1)

A `.foxkit` file transports one complete existing signed manifest without changing
its identity. It does not enroll a publisher or confer registry/code authority.
The byte format is deliberately sequential: ASCII `FOXLIGHT-RECOVERY-KIT`, NUL,
byte `01`, CR LF; two unsigned 64-bit big-endian lengths (public TrustProfile JSON,
DSSE envelope JSON); those exact metadata byte strings; then each unique object
in ascending lowercase SHA-256 order. Object sizes come exclusively from the
verified manifest. Both metadata lengths are limited to 8 MiB. The exact total
file length must match; extra/missing bytes, bad signatures, unknown schemas,
conflicting sizes and any bad object hash refuse import. There are no embedded
paths, compression, links, extraction extensions or executable hooks.

The public trust snapshot is **candidate trust**. `kit-inspect` verifies only
bounded metadata and reports fingerprints; it does not check weights or establish
publisher identity. Import requires independently enrolled trust and the expected
manifest ID, or deliberate `--accept-kit-key` for an explicitly selected local
kit. An attacker replacing a kit and its keys can create a different self-signed
capture. Keep a separate fingerprint/manifest record when feasible. Original
registry proof, when present, is independently checked against the receiver's
registry root by the evidence tools; capture-key acceptance cannot create it.
A receiver that already holds later roots of the same registry may pass them
as `known_roots`: a proof's root chain may then not carry a different document
for any of those versions, because a retired root key can sign an alternative
successor that verifies against the older root alone. The proof format is
unchanged.

Export reads only the selected manifest and its exact unique objects, hashes
while copying, and publishes a new file without replacement. It never selects
private signing keys, other generations or unselected archive files. Existing
signed private evidence remains evidence, not receiver authorization. Import
hashes the complete stream into private staging, flushes objects/envelope/public
trust, then publishes a new portable store atomically. A failure before publication exposes no store. A directory-flush failure
after publication can leave a complete store with uncertain durability; inspect
and verify the existing destination before retrying to a new destination. The
brief exclusive empty-directory reservation has no signed manifest and cannot be
admitted as a complete generation by the verifier. Save the completed kit outside the original Core/archive's failure
domain. The kit is not encrypted; use encrypted storage for confidentiality.

### Card evolution and retained evidence

Kit verification/import and generic file restoration do not deserialize retained
cards through today's runtime ModelCard. The signed manifest's retained evidence
remains intact, including an unfamiliar future evidence profile. Card byte strings
are retained as base64 so JSON numeric representations and signatures are not
rewritten by the container's RFC 8785 encoding. A runtime projection is separate:
a reader may preserve and verify a kit whose card or required operation it cannot
yet interpret. This does not authorize executing an unknown card. Use a compatible
reader/adapter for runtime admission. Public `card-create`/`card-verify` describe
their packaged structural profile, while container validity is independent of
that profile. Existing envelope/card versions and original identities remain
unchanged by kit import.

## PMF recovery kits (v2)

Kit export/import/inspection also support draft PMF 0.1. The v2 magic is
`FOXLIGHT-RECOVERY-KIT`, NUL, byte `02`, CR LF. All length bounds, independent
trust requirements, atomic publication and SHA-256 streaming checks remain the
same as v1. The closure additionally includes every PMF source document object,
deduplicated with member objects and sorted by SHA-256. The kit version must
match the signed manifest domain; unknown domains and mixed versions refuse.
Legacy captures still export byte-for-byte v1 kits. Older readers refuse v2.

`read_kit_document` is an adapter helper that authenticates a selected kit and
seeks over signed lengths to read one bounded source record. It checks the
record's actual digest; skipped weights remain unverified until full import.
It starts no network or runtime. Candidate kit keys remain candidates.

`archives.verify_archive_manifest` dispatches only explicit authenticated
domains; `verify_archive` hashes the complete legacy or PMF object closure.
The common archive/kit modules require neither Skulk nor a model-card profile.
