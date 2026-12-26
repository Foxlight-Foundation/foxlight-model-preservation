# Open Verified Weights Standard — Draft 1.0 (`PMF-Verify v1` & `Verify-Before-Load v1`)

Status: **Open Draft Specification (Apache-2.0)**

This specification defines two runtime-neutral, offline-verifiable contracts
for open AI model weights:

1. **`PMF-Verify v1` (Provenance & Derivation Profile):** cryptographically
   authenticated model closures separating upstream publisher releases,
   chained converter/quantizer derivations, and local owner captures.
2. **`Verify-Before-Load v1` (Cross-Engine Runtime Admission):** a standard,
   TOCTOU-resistant pre-load check that any inference engine (Skulk,
   `llama.cpp`, `vLLM`, `Ollama`, `mlx-lm`, or custom enterprise runtimes) can
   enforce to reject tampered or safeguard-stripped ("abliterated") weights
   before loading.

## Scope and Honest Threat Model

- **What this standard guarantees:** Any single-byte modification to weights,
  tokenizers, configs, chat templates, adapters, or required companions breaks
  the cryptographic closure and causes **deterministic refusal inside every
  conforming runtime** configured with an explicit trust policy. Re-signing a
  modified model with an arbitrary key cannot impersonate an enrolled
  publisher.
- **What this standard does not claim:** On general-purpose hardware with
  plaintext weights, a determined actor can modify bytes on disk and execute
  them in a *non-conforming or modified loader* that skips verification. This
  specification provides tamper evidence, verifiable provenance, and
  conforming-runtime admission control — not DRM, behavioral safety
  certification, or a mandatory centralized authority.
- **No compulsory trust root or telemetry:** Every operator, organization, or
  community enrolls its own trusted public keys and verifies completely
  offline.
- **OpenSSF Model Signing (OMS) interoperability:** This profile uses DSSE v1
  PAE, RFC 8785 canonical JSON, and SHA-256 digests so it can interoperate
  cleanly with OpenSSF Model Signing once tested cross-implementation vectors
  pass. Conformance to OMS is not claimed merely by sharing DSSE or Ed25519.

---

## Part 1 — `PMF-Verify v1`: Signed Closures & Chained Derivations

All signed envelopes use standard DSSE v1 Pre-Authentication Encoding (PAE)
over RFC 8785 canonical JSON bytes, with Ed25519 signatures (key IDs
`ed25519:<sha256-of-raw-32-byte-pubkey>`). Envelopes are bounded to 8 MiB.

### 1.1 Distinct Signing Domains (No Authority Conflation)

Each authority class MUST use its own DSSE `payloadType`:

| Authority Class | `schema_version` | DSSE `payloadType` | Meaning |
| --- | --- | --- | --- |
| **Publisher release** | `pmf.publisher-release.v1` | `application/vnd.pmf.publisher-release.v1+json` | Signed by the originating lab/publisher over the exact released model closure. |
| **Derivation receipt** | `pmf.derivation-receipt.v1` | `application/vnd.pmf.derivation-receipt.v1+json` | Signed by a quantizer, converter, or fine-tuner binding parent manifest digest(s), transformation details, and output closure. Never upgrades into `publisher-release` authority. |
| **Owner capture** *(existing PMF 0.1)* | `pmf.manifest.v0.1` | `application/vnd.pmf.manifest.v0.1+json` | Local backup/archival capture by an owner. Never upgrades into upstream authorship or publisher authority. |

The **manifest ID** of any signed release or derivation is the lowercase hex
SHA-256 of its canonical payload bytes.

### 1.2 Complete Workload Closure

Every file interpreted by an inference engine MUST be included in `files` by
canonical portable relative POSIX path (no absolute paths, no `..`, no
symlinks, NFC-normalized):

- `weights` (`.safetensors`, `.gguf`, `.bin`, `.npz`, `.pt`, `.pth`, `.onnx`)
- `chat-template` (`chat_template.jinja`, `chat_template.json`, etc.)
- `tokenizer` (`tokenizer.json`, `tokenizer.model`, `tokenizer_config.json`, `vocab.json`, `merges.txt`, `special_tokens_map.json`)
- `config` (`config.json`, `generation_config.json`, `preprocessor_config.json`, `model.safetensors.index.json`)
- `companion` (vision/audio projectors such as `mmproj*.gguf`, speculative drafters)
- `adapter` (`adapter_model.*`, `adapter_config.json`)
- `license` (`LICENSE*`, `NOTICE*`)
- `other`

Tampering with **either** weight matrices **or** chat templates / companions /
adapters breaks verification.

### 1.3 Optional Chunked SHA-256 Merkle Proof (`sha256-merkle-v1`)

To support fast streaming and parallel verification on multi-hundred-GB model
files while preserving canonical SHA-256 compatibility, any file entry MAY
carry an optional `merkle` record:

- `algorithm`: `"sha256-merkle-v1"`
- `chunk_size`: power of two in `[65536, 67108864]` bytes (recommended default:
  `4194304`, i.e., 4 MiB)
- `chunk_count`: `ceil(size / chunk_size)` (or `1` for an empty 0-byte file)
- `root`: lowercase hex SHA-256 Merkle root constructed with explicit RFC 6962
  domain separation:
  - Leaf hash: `SHA256(0x00 || chunk_bytes)`
  - Internal node hash: `SHA256(0x01 || left_digest_bytes || right_digest_bytes)`
  - When a level has an odd number of nodes, the trailing node is promoted
    unchanged to the next level (no leaf duplication).

When present, a conforming verifier MUST verify **both** the exact whole-file
`sha256` and the `merkle.root` (computed in a single streaming pass).

### 1.4 Critical Extension Guard (`required_features`)

Both `PublisherRelease` and `DerivationReceipt` carry `required_features`. Any
verifier that encounters an unrecognized entry in `required_features` MUST fail
closed with `unsupported_critical_feature`.

### 1.5 Default Sidecar Location

For standalone model directories, the default signed envelope path is
`.pmf/verified-release.json`. Runtimes MAY also accept an explicit external
envelope path or inline bytes.

---

## Part 2 — `Verify-Before-Load v1`: Cross-Engine Runtime Admission

### 2.1 Policy Modes (`pmf.runtime-policy.v1`)

| Mode | Behavior |
| --- | --- |
| `disabled` | No verification performed; returns `allowed=true, decision="allow"`. |
| `observe` | Runs the complete verification pipeline, records exact denial reason if verification fails, returns `allowed=true, decision="observe_only"`. |
| `enforce` | Fail closed before engine initialization unless verification succeeds under enrolled trust; returns `allowed=false, decision="deny"` with canonical `reason_code`. |

### 2.2 Trust Enforcement Rules

1. **No "any valid signature passes" mode:** A valid signature from a key not
   enrolled in the matching `publisher_roots` or `converter_roots` MUST fail.
2. **Impersonation detection:** If a `publisher-release` claims a
   `publisher_id` that *is* enrolled in `publisher_roots`, but its signature
   does not verify against that publisher's enrolled keys, the verifier MUST
   report `impersonated_origin`.
3. **Chained derivation validation:** A `derivation-receipt` passes only when:
   - `allow_derivations` is `true`,
   - its `converter_id` is enrolled in `converter_roots` and its signature
     meets that converter's threshold,
   - every declared parent's `publisher_id` is enrolled in `publisher_roots`
     (and no parent `manifest_id` is revoked), and
   - every file in the derived output closure verifies byte-for-byte.
4. **Owner captures never upgrade:** A `pmf.manifest.v0.1` capture MUST NOT be
   accepted as a `publisher-release`; it is rejected unless the operator
   explicitly enables `allow_owner_captures=true` and enrolls the owner's key.
5. **Unlisted-file refusal (`reject_unlisted_files=true` by default):** Any
   unexpected extra file inside the model directory (outside `.pmf/`) — such
   as an injected LoRA adapter or rogue `chat_template.jinja` — MUST be
   refused with `companion_mismatch`.
6. **Symlink & TOCTOU discipline:** Every directory traversal and file open
   MUST use pinned directory handles (`O_NOFOLLOW` / regular files only),
   refusing symlinks and special files. The verifier emits per-file
   `FileSystemFingerprint` tuples (`path`, `size`, `dev`, `ino`, `mtime_ns`,
   `change_time_ns`) so runtimes can detect post-verification substitution
   before/during load.

### 2.3 Canonical Refusal Taxonomy

| `reason_code` | Meaning |
| --- | --- |
| `unverified_artifact` | Missing/unreadable signed envelope, malformed JSON/envelope, or manifest ID mismatch. |
| `tampered_bytes` | A declared `weights` or core model file failed size, SHA-256, or Merkle verification (including abliteration / weight edits). |
| `companion_mismatch` | Missing, modified, or unlisted non-weight file (chat template, tokenizer, config, projector, adapter, companion) or unsafe symlink/non-regular file. |
| `untrusted_signer` | Signer key or publisher/converter identity is not enrolled in the active policy, or authority class is disallowed. |
| `impersonated_origin` | Envelope claims an enrolled publisher/converter identity but fails verification against that identity's keys. |
| `unsupported_critical_feature` | Envelope declares a `required_features` entry or DSSE payload type unsupported by this verifier. |
| `revoked_or_expired_trust` | Manifest ID, parent manifest ID, or signing key is explicitly revoked in policy. |
| `policy_unavailable` | Policy file is missing, unreadable, or fails strict validation. |

---

## Reference CLI Usage

```bash
# 1. Upstream publisher signs a model directory (with optional 4 MiB Merkle proofs)
model-preserve release-sign \
  --model-dir ./my-model \
  --publisher-id example-lab \
  --model-name Example-7B \
  --version 1.0.0 \
  --license-id Apache-2.0 \
  --key ./publisher.pem \
  --merkle

# 2. Quantizer signs a derived GGUF directory chained to the upstream manifest ID
model-preserve derivation-sign \
  --model-dir ./my-model-q4 \
  --converter-id example-quantizer \
  --model-name Example-7B-Q4_K_M \
  --parent-manifest-id <upstream-manifest-sha256> \
  --parent-publisher-id example-lab \
  --transform-kind quantization \
  --transform-tool llama.cpp-b11669 \
  --license-id Apache-2.0 \
  --key ./converter.pem

# 3. Any conforming runtime checks the model directory before loading weights
model-preserve verify-runtime \
  --model-dir ./my-model \
  --policy ./runtime-policy.json
```

Exit code `0` indicates `allowed=true` (`allow` or `observe_only`); exit code
`2` indicates an `enforce` refusal (`allowed=false`) with the full structured
`RuntimeAdmissionReceipt` JSON printed to stdout.
