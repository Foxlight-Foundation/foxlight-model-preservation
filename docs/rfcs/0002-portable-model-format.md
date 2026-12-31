# RFC-002 · Portable Model Format

**Standards proposal · Draft 0.2** · 31 December 2026 · Apache-2.0

Foxlight proposes **Portable Model Format (PMF)** as an open meta-format for preserving AI models across ecosystems. A signed manifest describes the files, their dependencies and the original source documents. Each file keeps its native format. Optional profiles tell readers how to interpret the documents.

**Sovereign is the reference implementation of PMF Draft 0.1.** Draft 0.2 proposes post-quantum signatures (§4) that released Sovereign does not yet read. Anyone can implement a writer, verifier or restorer independently. The common format requires no Foxlight software, account, model hub or model runtime. This experimental draft is open for review.

**Can a reader recover a model whose card schema it has never seen?** Try the [public PMF vector](../../examples/conformance/pmf-v0.1.json) and compare your output with [§11](#11-test-an-implementation). The reader should be able to authenticate the capture and restore the card exactly, even if it cannot interpret a single field in it.

[Walkthrough](#1-recover-a-model) · [Manifest](#3-read-the-manifest) · [JSON example](#complete-json-example) · [Schema](#appendix-a-normative-json-schema) · [Signatures](#4-verify-identity-and-signatures) · [Recovery kits](#6-read-a-recovery-kit) · [Profiles](#7-interpret-source-documents) · [Tests](#11-test-an-implementation) · [Review](#12-review-this-draft)

## 1. Recover a model

An archivist saves a set of SafeTensors weights, a tokenizer in JSON and a model card from the publisher. Years later the hub is gone. Another team has the archive, the expected manifest ID and the archivist’s public key.

The team’s reader follows the dependency from the weights to the tokenizer. It verifies the signature, checks every file and restores the card in its original encoding. The team can open the weights with a SafeTensors reader today and interpret the card later, when it has software for that profile.

The public test vector uses small synthetic files so you can try recovery without downloading weights. It links two members and one source document.

```text
model                          root member
  files        weights/model.bin, LICENSE
  depends on   tokenizer
  document     foreign-card     optional profile example.card.v99

tokenizer                      companion member
  files        tokenizer.json, LICENSE
```

Both copies of `LICENSE` have the same digest. A store can keep one copy. A restorer must still put a copy in each member’s directory. The card gets its own object and is part of every complete recovery. Only its interpretation is optional.

## 2. Choose an implementation role

The common format covers the signed manifest and all objects it identifies. A writer can produce PMF directly from local files. It does not need a pre-existing archive or a converter.

| Role | What an implementation must do |
| --- | --- |
| Writer | Select the full dependency graph, hash the original bytes, validate the manifest and sign its canonical encoding. |
| Verifier | Check the expected identity, signer policy, manifest rules and every file and document object. |
| Restorer | Verify the capture and reproduce every declared path and document with its original bytes. |
| Profile reader | Apply a named interpretation to specific documents and distinguish its conclusions from the common verification result. |

State which roles and optional profiles you support. Sections 5 and 6 describe interoperable storage and transport choices. Neither is a prerequisite for implementing the common manifest. Section 9 gives an example of a converter.

Uppercase requirements use [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) and [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174).

## 3. Read the manifest

The [JSON Schema in Appendix A](#appendix-a-normative-json-schema) defines field types, lengths and defaults. A reader MUST also check the relationships and limits below. Reject unknown structural fields, duplicate JSON keys, type coercion and unsupported versions.

### Complete JSON example

This is the complete manifest from the [PMF test vector](../../examples/conformance/pmf-v0.1.json) in [§11](#11-test-an-implementation). Follow the dependency from `model` to `tokenizer` and the profile reference to `foreign-card`. The document bytes and model files are stored separately.

The example uses indentation for readability. To reproduce the manifest ID, canonicalize the JSON as described in [§4](#4-verify-identity-and-signatures) before hashing it.

```json
{
  "schema_version": "pmf.manifest.v0.1",
  "name": "PMF standalone conformance fixture",
  "root_member": "model",
  "members": [
    {
      "member_id": "model",
      "role": "primary",
      "format": "synthetic",
      "origin": null,
      "artifact_identity": null,
      "loader_root": "weights",
      "dependencies": [
        "tokenizer"
      ],
      "files": [
        {
          "path": "weights/model.bin",
          "size": 33,
          "sha256": "ab292e62a07fd9e552f5831cd5888a5cdae7696c6c717277bc72acc425c0acdd"
        },
        {
          "path": "LICENSE",
          "size": 41,
          "sha256": "fa30eda40527d84dcb5814a40bb87d639cb860c6fdc0e9c00cb9cc80ddc68995"
        }
      ],
      "intake": {
        "audience": "public",
        "license_id": "Apache-2.0",
        "terms_reference": "LICENSE",
        "decision": "Synthetic public test fixture",
        "notice_paths": [
          "LICENSE"
        ]
      }
    },
    {
      "member_id": "tokenizer",
      "role": "tokenizer",
      "format": "json",
      "origin": null,
      "artifact_identity": null,
      "loader_root": null,
      "dependencies": [],
      "files": [
        {
          "path": "tokenizer.json",
          "size": 19,
          "sha256": "cb8daed7b30399a1c3c8b83b3b7bee4b774a30fc389afc1d375e4c23a3cc4ae8"
        },
        {
          "path": "LICENSE",
          "size": 41,
          "sha256": "fa30eda40527d84dcb5814a40bb87d639cb860c6fdc0e9c00cb9cc80ddc68995"
        }
      ],
      "intake": {
        "audience": "public",
        "license_id": "Apache-2.0",
        "terms_reference": "LICENSE",
        "decision": "Synthetic public test fixture",
        "notice_paths": [
          "LICENSE"
        ]
      }
    }
  ],
  "documents": [
    {
      "document_id": "foreign-card",
      "member_id": "model",
      "role": "source-card",
      "media_type": "application/json",
      "schema_version": "example.card.v99",
      "sha256": "b3b8518ce4a440b8f68acf284b1f85b88e9e1f7f44e3625f56c8bc6e74c0ec20",
      "size": 57
    }
  ],
  "profiles": [
    {
      "profile_id": "example.card.v99",
      "member_id": "model",
      "documents": [
        "foreign-card"
      ],
      "required": false
    }
  ],
  "workloads": [],
  "runtime_requirements": [],
  "attestation": "owner-capture",
  "required_features": [],
  "annotations": {
    "description": "Synthetic conformance fixture; no runtime or model card standard is required."
  }
}
```

### Members and dependencies

The required top-level fields are `schema_version` (exactly `pmf.manifest.v0.1`), `name`, `root_member` and `members`. The sole attestation in this draft is `owner-capture`. It records what the signer preserved.

Each member has a unique `member_id`, a `role`, a `format`, a nonempty `files` array and an `intake` record. The format label describes the native representation. A reader can preserve an unfamiliar format without decoding it.

- Member and document IDs match `^[a-z][a-z0-9_-]{0,63}$`. The root MUST identify a member. Follow `dependencies` from the root. Reject missing targets, repeated edges, cycles and unreachable members.
- Each file supplies `path`, integer byte `size` and `sha256` as 64 lowercase hexadecimal digits. An optional `loader_root` MUST name a directory with at least one declared file beneath it.
- Record `audience` (private, restricted or public), `license_id`, `terms_reference`, `decision` and one or more distinct `notice_paths` in `intake`. Each notice MUST be a file of that member. The declaration alone grants no right to redistribute it.
- The optional `origin` can identify a repository. Supply `revision` and `revision_scheme` together or omit both. Preserve an upstream `artifact_identity` if known. A release label need not be a Git commit.

### Documents and profiles

A `documents` entry binds a unique `document_id` to exact bytes by `size` and `sha256`. Include `role` and `media_type`. An optional `schema_version` identifies the original document schema. A `member_id` binds the document to an existing member. Without one, the document belongs to the capture as a whole.

Each entry in `profiles` names a `profile_id` and a nonempty list of distinct document IDs. The pair of profile ID and member binding MUST be unique. Each document MUST exist and have the same member binding as the profile, including the case where neither names a member.

Drafts 0.1 and 0.2 define no additional required features or required profiles. Implementations of this draft MUST refuse to pack, verify or restore a manifest with a nonempty `required_features` array or any profile marked `required: true`. See [§7](#7-interpret-source-documents) for optional profiles.

### Limits

Allow up to 256 members, 100,000 files across all members, 1,024 documents and 1,024 profiles. Each document may contain up to 8 MiB. Count all file and document lengths **before deduplication**. The sum MUST be at most 9,007,199,254,740,991 bytes. Reject negative lengths and conflicting lengths for a single digest.

### Portable paths

Use NFC Unicode, forward slashes and at most 2,048 characters and 64 components. Reject absolute paths, empty components, `.`, `..`, backslashes, ASCII control characters and DEL. Reject components ending in a dot or space, and any containing `:`, `*`, `?`, `"`, `<`, `>` or `|`.

Reserve `CON`, `PRN`, `AUX`, `NUL`, `COM1` through `COM9` and `LPT1` through `LPT9`, case-insensitively, even with extensions. Within a member, reject duplicate or case-folding collisions in file names, differently cased spellings of the same directory, and paths that use a file as a parent directory. Reject unsafe names before writing anything. Never silently rename a signed path.

## 4. Verify identity and signatures

The **manifest ID** is the lowercase SHA-256 digest of the exact [RFC 8785 canonical JSON](https://www.rfc-editor.org/rfc/rfc8785) payload bytes. A change to a declared dependency or notice changes the identity. Adding a signature over the same payload leaves the manifest ID unchanged.

The [envelope](../schemas/Envelope.json) contains `payloadType`, the base64 payload and 1–32 signatures. The draft PMF payload type is unregistered. Use the exact value below.

```text
application/vnd.pmf.manifest.v0.1+json
```

A writer signs the [DSSE v1](https://github.com/secure-systems-lab/dsse/blob/master/protocol.md) pre-authentication encoding. Concatenate the following fields with one ASCII space between them, using decimal byte lengths and no trailing separator.

```text
DSSEv1 <type length> <UTF-8 type> <payload length> <raw payload bytes>
```

Use standard or URL-safe base64 with the required padding. Encode the public key, the payload and each signature separately. A key ID is the algorithm name, a colon and the lowercase SHA-256 of the raw public key. Use `keyid` to look up a key in the receiver’s trust profile. A matching ID alone grants no authority.

### Signature algorithms

Draft 0.2 defines two algorithms. Both sign the unchanged pre-authentication encoding above.

| Algorithm | Key ID prefix | Public key | Signature | Signing rule |
| --- | --- | --- | --- | --- |
| Ed25519 | `ed25519:` | 32 bytes | 64 bytes | [RFC 8032](https://www.rfc-editor.org/rfc/rfc8032) |
| ML-DSA-65 | `ml-dsa-65:` | 1,952 bytes | 3,309 bytes | Pure [FIPS 204](https://csrc.nist.gov/pubs/fips/204/final) signature with the context string `dsse-v1` (seven ASCII bytes) |

An Ed25519 entry contains `keyid` and `sig` and omits `alg`, exactly as in Draft 0.1. Every other entry MUST also contain `alg`, equal to its key ID prefix:

```json
{"keyid": "ml-dsa-65:<64 hex>", "alg": "ml-dsa-65", "sig": "<4,412 base64 characters>"}
```

A key ID prefix has 1–32 characters from `a`–`z`, `0`–`9` and `-`. A signature has at most 16,384 base64 characters. A reader MUST ignore an entry whose algorithm it does not implement, whose key is not enrolled or whose key is revoked. Such an entry never counts and never invalidates the envelope. A malformed entry, or an entry whose `alg` does not match its key ID, makes the envelope invalid.

**New captures SHOULD carry both an Ed25519 and an ML-DSA-65 signature.** On 30 December 2026 the US government’s [joint statement on post-quantum cryptography](https://www.nsa.gov/Press-Room/Press-Releases-Statements/Press-Release-View/Article/4687735/usg-follow-up-joint-statement-on-post-quantum-cryptography/) named Ed25519 among the algorithms to retire early. An archive is meant to outlive its keys, and a hybrid signature stays valid while either algorithm holds. Adding a signature leaves the payload, and so the manifest ID, unchanged, so an existing capture can be re-attested without rewriting it.

### Trust profiles

A [`trust.v1` profile](../schemas/TrustProfile.json) enrolls Ed25519 keys only and is unchanged. The proposed [`trust.v2` profile](../schemas/proposed/TrustProfileV2.json) enrolls keys of either algorithm and may require a minimum number of signatures per algorithm. This profile requires one signature of each kind:

```json
{
  "schema_version": "foxlight.model-preservation.trust.v2",
  "keys": [
    {"key_id": "ed25519:<64 hex>", "public_key": "<base64>"},
    {"key_id": "ml-dsa-65:<64 hex>", "public_key": "<base64>"}
  ],
  "threshold": 2,
  "minimum_signatures": {"ed25519": 1, "ml-dsa-65": 1},
  "revoked_keys": [],
  "as_of": "2026-12-31T00:00:00Z"
}
```

`threshold` counts distinct valid keys of every algorithm. Each entry in `minimum_signatures` must also be met. A receiver that wants protection if Ed25519 is broken requires an ML-DSA-65 minimum. One that wants protection if ML-DSA-65 is broken also keeps an Ed25519 minimum.

### Verification procedure

1. Bound each metadata document to 8 MiB (8,388,608 bytes), including base64 overhead. Reject duplicate JSON keys, invalid encodings, unknown envelope fields and the wrong payload type.
2. Decode the payload. Require its digest to match the selected manifest ID. Preserve the bytes exactly.
3. Check the independently selected trust profile. Recompute each key fingerprint from its public key. Reject duplicate key IDs, duplicate revocation entries, a minimum for an algorithm you do not implement, and a threshold or minimum that cannot be met by the remaining keys.
4. Verify the signed bytes under each matching enrolled, unrevoked key with that key’s algorithm. Count each valid key once, however many entries repeat it. The count MUST meet the threshold and every per-algorithm minimum. Extra or unknown signatures cannot lower either.
5. Parse the payload strictly, require its canonical encoding to equal the signed bytes, and validate §3. Reject unknown manifest fields and unsupported versions. Never insert defaults into the signed bytes.

A valid signature authenticates the signer’s account of the capture. Attributing the files to an upstream developer requires independent evidence (§7).

### Release status of these rules

The algorithm rules above are a **proposal in Draft 0.2**. Released Sovereign readers implement Draft 0.1, which accepts only Ed25519 and rejects an envelope containing any other entry ([Envelope.json](../schemas/Envelope.json)). Readers that accept the proposed [EnvelopeV2](../schemas/proposed/EnvelopeV2.json) must ship before writers add ML-DSA-65 signatures. Until then, writers produce Ed25519-only envelopes, which both drafts accept.

### Timestamps

`as_of` in a trust profile is chosen by the operator, and nothing in an envelope proves when it was signed. If a signature algorithm is broken, a forged capture can claim any date. Archives SHOULD record each manifest ID in an independent timestamp service or transparency log soon after signing, so a later reader can tell a capture that existed before a break from one made after it. This draft does not define that record.

## 5. Store a portable copy

The PMF directory layout addresses signed envelopes by manifest ID and both files and documents by SHA-256. Both paths use lowercase hexadecimal digests.

```text
manifests/<manifest-id>.json
objects/sha256/<sha256>
```

An object contains the original file or document bytes and can serve multiple paths and captures. Moving a store or changing a mirror URL leaves the capture identity unchanged.

Check each object against its declared length and digest before making the envelope available as a complete generation. A partial transfer MUST stay separate. When retaining additional signatures for an existing payload, preserve existing valid evidence within the envelope limits and verify the resulting envelope under the required policy. Rehash stored objects on subsequent verification to detect changes since the last check.

## 6. Read a recovery kit

A v2 `.foxkit` contains one signed capture and all its objects in a sequential, uncompressed file. The manifest supplies the paths and object lengths. The container has no separate filename records or executable hooks.

| Offset in bytes | Length | Content |
| --- | --- | --- |
| 0 | 25 | ASCII `FOXLIGHT-RECOVERY-KIT` followed by bytes `00 02 0D 0A` in hexadecimal |
| 25 | 8 | Trust record length T |
| 33 | 8 | Envelope length E |
| 41 | T | Public trust profile JSON |
| 41 + T | E | Original DSSE envelope JSON |
| 41 + T + E | Remaining bytes | One copy of each distinct object |

The container version is 2. The enclosed manifest MUST use the PMF Draft 0.1 payload type. Reject a mismatch between the container version and the signed type.

Both lengths are unsigned 64-bit big-endian integers between 1 and 8,388,608 inclusive. The trust profile and envelope occupy exactly those lengths. No alignment padding separates records.

The embedded profile carries public keys, key IDs, a threshold, a snapshot label and any revocations. The reader MUST verify the envelope against this profile to check internal consistency.

To authenticate the capture, the reader MUST also check the expected manifest ID and apply the receiver’s trust policy (§4). A receiver may explicitly accept a particular local kit’s key after inspection. That choice applies only to the selected capture and provides no independent evidence of the owner’s identity.

Derive object lengths only from the authenticated manifest. Group file and document entries by identical digest, reject conflicting sizes and order unique objects by ascending lowercase hexadecimal digest. Consume exactly the stated bytes of each, even for a zero-length object. Check every digest and require end of file immediately after the last object.

**Inspection and verification.** A one-byte change to the weights leaves the header, signatures and total kit length intact. Metadata inspection can therefore succeed on a damaged kit. Full verification detects the change when it checks the object digest.

## 7. Interpret source documents

The following profile comes from the test vector. The document it names is bound to the `model` member.

```json
{
  "profile_id": "example.card.v99",
  "member_id": "model",
  "documents": ["foreign-card"],
  "required": false
}
```

A reader that has never encountered `example.card.v99` MUST still check and restore `foreign-card`. It can report “document verified, profile unknown” and leave interpretation to another tool. A reader that recognizes the profile can additionally parse the card and report the result separately.

The card in the test vector contains this line followed by a single LF byte.

```json
{"schema":99,"strength":1.0,"int64":9223372036854775807}
```

Rewriting `1.0` as `1` changes the digest. Parsing the 64-bit integer as a double can lose precision. A PMF reader can avoid both problems by copying all 57 bytes unchanged. Use `annotations` for descriptive metadata that can tolerate canonical JSON encoding. Keep authoritative originals in `documents`.

A profile label cannot authenticate a publisher. A reader evaluating a retained signature needs the original verification rules and an independently trusted key for that purpose. Report whose signature was checked and which bytes it covered.

## 8. Restore the files

Verify the manifest before using its paths. Write regular files beneath a fresh destination, verify lengths and digests while copying and expose the completed tree only when every object has passed. A failed restore MUST NOT replace a working copy.

The reference layout uses `members/<member_id>/<path>` for files and `documents/<document_id>` for source documents. Preserve the exact signed envelope at `.pmf/envelope.json`. The test vector produces this tree.

```text
members/
  model/
    weights/model.bin     33 bytes
    LICENSE               41 bytes
  tokenizer/
    tokenizer.json        19 bytes
    LICENSE               41 bytes
documents/
  foreign-card            57 bytes
.pmf/
  envelope.json        2,574 bytes
```

A complete restore establishes that the recovered bytes match the signed selection. The signer may have omitted a dependency that the runtime needs. Only a separate runtime evaluation can establish whether the model loads and behaves as expected.

## 9. Compatibility with preservation v1

[Preservation v1](../protocol.md) is an existing archive format with its own signed payload type, manifest IDs and version 1 recovery kits. Existing archives remain usable without migration. Its optional PMF profile illustrates how another ecosystem can preserve its original evidence.

1. Sovereign’s [converter](../../src/foxlight_model_preservation/pmf_preservation.py) verifies the original capture under its own trust policy. It maps members, dependencies, files, notices and intake decisions into PMF.
2. It stores the original signed envelope byte for byte as an `original-signed-archive` document under the optional `foxlight.preservation.v1` profile. It also preserves retained cards as documents. A recognized Skulk card can carry the optional `skulk.retained-card.v1` profile.
3. The converter signs the new PMF payload. Its manifest ID identifies the new capture. The original v1 ID and signatures remain verifiable against the retained envelope.
4. To reproduce the original archive, verify both captures with their respective expected IDs and trust policies. Check that the common fields, retained documents and selected objects exactly match the conversion. Refuse a lossless export if anything would be discarded or changed.

A PMF reader can restore this capture without implementing the converter. A newly authored PMF archive need never contain a v1 envelope.

[Open Model Discovery (RFC-001)](https://docs.foxlight.ai/rfcs/open-model-discovery/) describes discovery and retrieval using preservation v1. This proposal leaves that protocol unchanged. PMF verification works offline, independently of how a reader obtained the archive.

## 10. Protect the reader and the archive

Treat every input as untrusted, including signed paths, filenames and media types. Enforce size limits before allocating memory. Check free space against the expanded output. Reject symlinks, special files and destination collisions. Keep filesystem operations confined to the selected directory even if a path changes while copying.

A verifier MUST NOT run model code or fetch dependencies to validate a capture. Treat `workloads`, `runtime_requirements` and loader hints as the signer’s descriptions. Restoring bytes confers no installation or execution permission.

Inspect source documents for secrets, private URLs and redistribution restrictions before sharing. A signature makes the contents attributable to a key. It provides no confidentiality.

## 11. Test an implementation

Start with the [PMF Draft 0.1 test vector](../../examples/conformance/pmf-v0.1.json). It contains a public test trust profile, an envelope, a decoded manifest for comparison and objects keyed by digest. For this fixture only, use the supplied `trust` and the expected manifest ID below.

```text
0a94fc4f2fdc74166354b501adad07b01483e2469cb208a124a2a633f142a238
```

1. Decode `envelope_base64`. Verify its signed payload as described in §4. Compare the decoded result with `manifest`. Hash the signed payload bytes, never a reserialization of the comparison field.
2. Decode each value in `objects_base64`. Verify all four distinct objects, including the source card. Expect 150 stored object bytes and 191 logical bytes before counting the envelope.
3. Restore the tree in §8. Compare each file and the card byte for byte with its object. An independent reader can stop here if it implements only the common format.

### Optional recovery kit test

Encode `trust` as RFC 8785 canonical JSON. Use those 275 bytes, the original 2,574 envelope bytes and the four objects in the order specified in §6. The resulting v2 kit is 3,040 bytes long and has the following SHA-256 digest.

```text
caaccfb151c9d5765cf86c7706e0bd7bf005562932c9b3a466f6c78312f0d877
```

This digest identifies this exact kit encoding. Other valid encodings of the trust record can change the kit digest without changing the manifest ID.

### Post-quantum signature test

The [post-quantum vector](vectors/pq/pmf-pq-v0.2.json) reuses this example’s payload and its original Ed25519 signature, adds an ML-DSA-65 signature from a published test seed, and lists 17 envelope and profile pairs with the expected result. Check your verifier against each pair, or run the [reference verifier](vectors/pq/verify_pq_vectors.py):

```bash
uv run python docs/rfcs/vectors/pq/verify_pq_vectors.py
```

It must accept the hybrid envelope under the hybrid profile and the Draft 0.1 envelope under the Draft 0.1 profile. It must reject a missing ML-DSA-65 signature under a profile with an ML-DSA-65 minimum, the wrong ML-DSA context, a signature over another payload type, a repeated key counted twice, a revoked key, an ML-DSA entry without `alg`, an Ed25519 entry with `alg` and a zero minimum. It must ignore an entry with an unknown algorithm. Never enroll the test keys.

### Failure cases

| Change to the example | Expected result |
| --- | --- |
| Leave the optional profile unknown | Restore the exact document and report no interpretation. |
| Remove the card object | Fail full verification, even though the profile is optional. |
| Remove the tokenizer member | Reject the missing dependency. |
| Require the unknown profile, add an unsupported required feature or change the manifest version | Reject the manifest. |
| Present a PMF envelope to a preservation v1 reader | Reject the payload type. |
| Flip the final byte of the kit | Metadata inspection can succeed. Full verification MUST fail. |

Test structural changes on the unsigned manifest or sign a new test payload with your own test key and update the expected identity. Otherwise an earlier signature or identity check can hide the rule you meant to exercise.

Sovereign uses the [PMF core](../../src/foxlight_model_preservation/pmf.py) in its [save and restore workflows](../../src/foxlight_model_preservation/local_host/owner.py). Compare your results with the [validation rules](../../src/foxlight_model_preservation/pmf_models.py), [PMF tests](../../tests/test_pmf.py) and [kit example](../../tests/test_conformance.py). Independent implementations and cross-reader results are welcome.

## 12. Review this draft

Can you represent a model from your ecosystem without inventing an origin, rewriting its card or converting its weights? Which information needs a profile? Could a second implementation restore your files using only the common fields?

Please include the draft number, the section you tried and any difference between expected and observed results in your [feedback](https://github.com/Foxlight-Foundation/foxlight-model-preservation/issues). Use the [private reporting process](../../SECURITY.md) for suspected vulnerabilities. [Project governance](../../GOVERNANCE.md) describes how maintainers review changes.

### Revision history

**Draft 0.2 · 31 December 2026.** Proposes algorithm-agile signatures: ML-DSA-65 beside Ed25519 with algorithm-tagged key IDs, a `trust.v2` profile with per-algorithm minimums, rules for ignoring unknown algorithms, a recommendation to dual-sign and timestamp new captures, and [test vectors](vectors/pq/pmf-pq-v0.2.json) with a [reference verifier](vectors/pq/verify_pq_vectors.py). The manifest format and payload type are unchanged.

**Draft 0.1 · 28 December 2026.** Initial proposal for the [Portable Model Format draft](../portable-model-format.md), including the common manifest, optional profiles and a reproducible offline recovery example.

## Appendix A. Normative JSON Schema

The [PMF Draft 0.1 schema](../schemas/PMFManifestV0_1.json) defines the structure of `pmf.manifest.v0.1`. Validate the [complete example](#complete-json-example) against this schema, then apply the [additional checks in §3](#3-read-the-manifest). For example, a dependency can be a valid identifier even if the member it names is missing.
