# RFC-003 · Open Verified Weights Standard

**Standards proposal · Draft 0.2** · 31 December 2026 · Apache-2.0

Foxlight proposes an open standard for checking model files before an inference engine loads them. A publisher signs a release. A converter can sign a separate account of how it produced another version. The operator chooses which identities to trust and what the runtime should do when evidence is missing.

**Suppose you download a quantized GGUF from a community mirror.** The original lab released the model in another format. Whose signature should you expect on the GGUF? What can you establish about its origin? What happens if the chat template changes?

Any publisher, converter or runtime can implement these checks offline. **PMF-Verify is optional.** It carries the same evidence in a [Portable Model Format archive (RFC-002)](https://docs.foxlight.ai/rfcs/portable-model-format/). A standalone directory and its signed records are sufficient for Verify-Before-Load.

[Example](#1-follow-a-conversion) · [Releases](#3-publisher-releases) · [DSSE envelope](#dsse-envelope) · [Derivations](#4-derivation-receipts) · [Policy](#7-runtime-policy) · [PMF-Verify](#9-optional-pmf-verify-profile) · [CLI examples](#cli-examples) · [Test vector](#11-test-an-implementation) · [Schema](#appendix-a-normative-json-schema)

## 1. Follow a conversion

The lab signs a release. A converter publishes a smaller model and names that release as its parent. A user has already enrolled the lab’s release key and the converter’s key separately.

| Check | What the reader learns |
| --- | --- |
| Authenticate the release | The lab signed the exact parent manifest. |
| Authenticate the receipt | The converter signed a claim linking its output to that parent. |
| Check the local files | The weights, template, tokenizer and other selected files match the converter’s output. |
| Apply local policy | This runtime may proceed, must refuse or will only report the result. |

The lab did not sign the conversion. Checking both signatures still leaves the converter responsible for the account of how the output was produced. Independently reproducing the transformation would supply additional evidence.

If someone replaces the chat template while leaving the weights intact, an enforcing runtime refuses the selection. The same verification can succeed for an intentionally modified model whose publisher and exact release the operator accepts. **Verification establishes file integrity and who signed each claim. It cannot tell how a model will behave.**

## 2. Roles and identities

Implementations declare the roles they support. A publisher signs original releases. A converter signs derivations. A verifier checks evidence and bytes. A runtime controls what its loader can consume. An archive adapter can preserve the evidence for later use.

Uppercase requirements follow [RFC 2119](https://www.rfc-editor.org/rfc/rfc2119) and [RFC 8174](https://www.rfc-editor.org/rfc/rfc8174). Draft 0.2 identifies this proposal. The v1 identifiers below distinguish the proposed record encodings.

| Authority | Signed schema | DSSE payload type |
| --- | --- | --- |
| Publisher | `pmf.publisher-release.v1` | `application/vnd.pmf.publisher-release.v1+json` |
| Converter | `pmf.derivation-receipt.v1` | `application/vnd.pmf.derivation-receipt.v1+json` |
| Archive owner | `pmf.manifest.v0.1` | `application/vnd.pmf.manifest.v0.1+json` |

Use the [DSSE and identity rules of RFC-002 §4](https://docs.foxlight.ai/rfcs/portable-model-format/#4-verify-identity-and-signatures) for each record, substituting the exact payload type from the table. Sign the [RFC 8785](https://www.rfc-editor.org/rfc/rfc8785) canonical JSON bytes using DSSE v1 and the [signature algorithms of RFC-002 §4](https://docs.foxlight.ai/rfcs/portable-model-format/#signature-algorithms). Publishers and converters SHOULD sign new records with both Ed25519 and ML-DSA-65. Released verifiers accept Ed25519 only, so ML-DSA-65 entries are a Draft 0.2 proposal until readers ship ([release status](https://docs.foxlight.ai/rfcs/portable-model-format/#release-status-of-these-rules)). The manifest ID is the lowercase hexadecimal SHA-256 of those payload bytes. Reject a mismatched expected ID, wrong domain, noncanonical payload, duplicate JSON keys, unknown structural fields or unsupported version. Each envelope including base64 overhead is limited to 8 MiB.

The operator supplies the trusted keys. A key in a downloaded file, a publisher name, a catalog entry or an archive signature alone cannot authorize a publisher release.

## 3. Publisher releases

A publisher binds its `publisher_id`, model name, version, license identifier and complete selected file set in one signed payload. The following is the full release payload from the [synthetic test vector](../../examples/conformance/verified-weights-v1.json), indented for readability.

```json
{
  "annotations": {},
  "files": [
    {
      "merkle": null,
      "path": "model.gguf",
      "role": "weights",
      "sha256": "93d6b1eb7b6bca56a4e3c72ee9104945c27941fad6bc401d0aa2d666bbc8e58f",
      "size": 17
    },
    {
      "merkle": null,
      "path": "LICENSE",
      "role": "license",
      "sha256": "d86c70ca4c00f83ea6d79cd9746f2cf915a6268fb56d36d5114a56d86ea023a4",
      "size": 20
    }
  ],
  "license_id": "Apache-2.0",
  "model_name": "Example",
  "publisher_id": "example-lab",
  "required_features": [],
  "schema_version": "pmf.publisher-release.v1",
  "version": "1"
}
```

### DSSE envelope

Here is the signed envelope for the release above. Decode `payload` from base64 to recover the exact canonical JSON bytes. The signature covers those bytes and the `payloadType` using DSSE pre-authentication encoding. Use `keyid` to look up an independently enrolled key.

```json
{
  "payload": "eyJhbm5vdGF0aW9ucyI6e30sImZpbGVzIjpbeyJtZXJrbGUiOm51bGwsInBhdGgiOiJtb2RlbC5nZ3VmIiwicm9sZSI6IndlaWdodHMiLCJzaGEyNTYiOiI5M2Q2YjFlYjdiNmJjYTU2YTRlM2M3MmVlOTEwNDk0NWMyNzk0MWZhZDZiYzQwMWQwYWEyZDY2NmJiYzhlNThmIiwic2l6ZSI6MTd9LHsibWVya2xlIjpudWxsLCJwYXRoIjoiTElDRU5TRSIsInJvbGUiOiJsaWNlbnNlIiwic2hhMjU2IjoiZDg2YzcwY2E0YzAwZjgzZWE2ZDc5Y2Q5NzQ2ZjJjZjkxNWE2MjY4ZmI1NmQzNmQ1MTE0YTU2ZDg2ZWEwMjNhNCIsInNpemUiOjIwfV0sImxpY2Vuc2VfaWQiOiJBcGFjaGUtMi4wIiwibW9kZWxfbmFtZSI6IkV4YW1wbGUiLCJwdWJsaXNoZXJfaWQiOiJleGFtcGxlLWxhYiIsInJlcXVpcmVkX2ZlYXR1cmVzIjpbXSwic2NoZW1hX3ZlcnNpb24iOiJwbWYucHVibGlzaGVyLXJlbGVhc2UudjEiLCJ2ZXJzaW9uIjoiMSJ9",
  "payloadType": "application/vnd.pmf.publisher-release.v1+json",
  "signatures": [
    {
      "keyid": "ed25519:cf53529b14aa00f3829d16f89960e180c72d2afc38e2b7b2f61b6be39f8d88f7",
      "sig": "kl9v7vUZJB2LwApfUGL8mIJRNdvCR/ahqAv29AP/idwrUNL0nosN0mZQlEGQM59tBY2C1qZrOohaG2kvOIPbAg=="
    }
  ]
}
```

Store the envelope at `.pmf/verified-release.json` or pass it separately. A standalone release needs no PMF manifest. The [DSSE envelope schema](../schemas/Envelope.json) checks the structure of the outer record. Signature verification and the payload rules in §2 still apply.

## 4. Derivation receipts

A receipt describes the output in its own right. The converter identifies each parent by manifest ID and publisher ID, specifies the transformation and signs the output file set. In the example the license is unchanged, while the model file has a different length and digest.

```json
{
  "annotations": {},
  "converter_id": "example-converter",
  "files": [
    {
      "merkle": null,
      "path": "model.gguf",
      "role": "weights",
      "sha256": "596367b3f56fdabf31a69187ce14bf196d7fe8d151a105b7c2ef9d96e862e1f0",
      "size": 21
    },
    {
      "merkle": null,
      "path": "LICENSE",
      "role": "license",
      "sha256": "d86c70ca4c00f83ea6d79cd9746f2cf915a6268fb56d36d5114a56d86ea023a4",
      "size": 20
    }
  ],
  "license_id": "Apache-2.0",
  "model_name": "Example-Q4",
  "parents": [
    {
      "manifest_id": "4204ff9c6583d704dc3f05efd9da92a7984556d4bded7075d834d7d95a68971a",
      "publisher_id": "example-lab",
      "relationship": "base-model"
    }
  ],
  "required_features": [],
  "schema_version": "pmf.derivation-receipt.v1",
  "transform_kind": "quantization",
  "transform_parameters": {},
  "transform_tool": "synthetic-example"
}
```

The verifier MUST authenticate the converter under its own enrolled identity and require exactly one signed publisher release for each parent, in receipt order. Verify each release independently under the named publisher’s policy. Require the exact parent ID and publisher ID to match. Check revocations on the output, every parent and the keys used for each signature.

This draft accepts one to 32 direct publisher parents. It does not recursively process other derivations as parents. A missing parent release fails verification even if its publisher is enrolled. Verifying a parent release authenticates its manifest. The parent weights need not be present and the reader must not report that it inspected them.

## 5. Files and dependencies

A signer MUST include every file the intended load can consult, including weight shards, indexes, tokenizer assets, configuration, templates, projectors, adapters and companions. Include applicable licenses and notices. Each entry gives a portable relative path, integer byte length, lowercase SHA-256 and an optional role. The default role is `other`.

Apply the [portable path rules](https://docs.foxlight.ai/rfcs/portable-model-format/#portable-paths) from RFC-002. Reserve the top-level `.pmf` directory for metadata. Reject aliases, duplicate paths, file and directory collisions, symbolic links and special files in the selection. A release or derivation contains 1–100,000 files totaling at most 9,007,199,254,740,991 bytes.

The optional `sha256-merkle-v1` record adds a chunk tree. Choose a power-of-two chunk size from 65,536 through 67,108,864 bytes. Process chunks in order, treating an empty file as one empty chunk. Hash each chunk with a leading zero byte. For each adjacent pair hash a byte of value one followed by both raw digests in order. Promote a final unpaired digest unchanged. Repeat until one root remains. Check the chunk count, root and whole-file SHA-256 whenever this record is present.

## 6. Verify before load

1. Read the operator’s policy and determine the requested mode. In enforcing mode, a missing or invalid policy MUST block loading.
2. Select the envelope and expected ID independently of any untrusted filename. Decode it under the limits in §2. Reject unsupported required features. This draft defines none.
3. Authenticate the selected authority under §7. For a derivation, also apply §4. For an explicitly selected PMF profile, apply §9.
4. Enumerate the selected directory. Check each regular file through a stable open handle. Verify length, digest and any chunk tree, and reject changes during the read.
5. Return a decision and its evidence. In enforcing mode the runtime MUST obtain a successful result before making the files available to the engine.

The runtime MUST restrict the loader to the verified selection. Use an immutable snapshot or equivalent control over the exact bytes consumed. A runtime that reopens paths must detect substitution and recheck before use. A file fingerprint helps detect drift. A successful CLI invocation alone cannot prevent a later change or stop a loader from discovering an extra adapter.

## 7. Runtime policy

Use an operator-controlled `pmf.runtime-policy.v1` record with an explicit `mode`. The [test vector](../../examples/conformance/verified-weights-v1.json) includes a complete example policy with public fixture keys. Never install fixture keys as production trust roots.

| Mode | Result when verification fails |
| --- | --- |
| `enforce` | Deny the load and report a reason. |
| `observe` | Report the reason and permit the load with `observe_only`. |
| `disabled` | Skip verification. Report no authenticated authority. |

For each named publisher or converter consult only its matching entry in `publisher_roots` or `converter_roots`. Each entry is a trust profile of RFC-002 §4. Validate key fingerprints and count distinct valid keys toward that profile’s threshold and any per-algorithm minimums of a proposed `trust.v2` profile. The proposed [Draft 0.2 schema](../schemas/proposed/VerifiedWeightsV2.json) accepts either profile version in each root. Exclude keys revoked by **either** the profile’s `revoked_keys` or the operator’s `revoked_key_ids`. Apply the same rule to each owner profile separately. Never pool signatures across profiles. Reject identities on `revoked_manifest_ids`.

A policy can disable derivations with `allow_derivations: false`. An owner capture by itself requires `allow_owner_captures: true` and a matching `owner_capture_roots` profile. That choice grants only owner authority. Always check all declared member files and documents, even when the policy allows unlisted files.

By default `reject_unlisted_files` is true. Reject unexpected files outside the reserved metadata directory, including additions under restored PMF member and document directories. When false, any extra files remain outside the verified selection and MUST be inaccessible to the loader.

## 8. Admission receipts

The `pmf.runtime-admission.v1` receipt records the mode, decision, allowed flag, reason, authority class, policy version and check time. A successful check includes the selected ID, accepted signing keys, verified file count, byte count and file fingerprints. A converter receipt identifies the converter and lists authenticated parent publishers in parent order. Only a direct publisher release identifies a publisher of the output.

| Reason | Meaning |
| --- | --- |
| `policy_unavailable` | The operator’s policy could not be read or validated. |
| `unverified_artifact` | Required evidence is absent, malformed or has an unexpected identity. |
| `untrusted_signer` | The relevant authority is unenrolled or disallowed. |
| `impersonated_origin` | A claimed identity conflicts with the authenticated evidence or its enrolled signature threshold is unmet. |
| `revoked_or_expired_trust` | A revoked manifest or signer prevents acceptance. This draft does not infer expiration from the snapshot label. |
| `unsupported_critical_feature` | A required feature or signing domain is unsupported. |
| `tampered_bytes` | A declared weight file fails verification. |
| `companion_mismatch` | Another required file, directory entry or profile binding fails verification. |

Read `decision` together with `mode` and `authority_class`. An `allowed` flag alone can also mean verification was disabled or the operator chose observation. Treat the receipt as a report of one check, never as reusable authorization.

## 9. Optional PMF-Verify profile

**A generic PMF reader can preserve all of this evidence without interpreting it.** Under [RFC-002 §7](https://docs.foxlight.ai/rfcs/portable-model-format/#7-interpret-source-documents) it still verifies and restores each document byte for byte. A runtime explicitly asked to apply PMF-Verify MUST fail verification if the evidence is missing, ambiguous or invalid. It cannot fall back to owner-only acceptance.

Use a single `pmf.verify.v1` profile with `required` false. For the converted model above, a one-member capture could contain this profile.

```json
{
  "profile_id": "pmf.verify.v1",
  "member_id": "model",
  "documents": ["claim", "parent"],
  "required": false
}
```

1. Store the exact output envelope as the first document with role `verified-release`. For a derivation append the signed publisher releases in parent order with role `parent-release`. Use `application/json` for each. The profile carries at most 33 documents totaling at most 8 MiB.
2. Bind every referenced document to the same member as its profile. In a single-member capture a member-bound profile interprets signed paths relative to `members/<member_id>/`. A capture-wide profile omits the member binding and signs full paths such as `members/model/model.gguf`. Multiple members require this capture-wide form.
3. Select the expected PMF capture ID and authenticate its owner independently. Verify the document digests and interpret only the records bound by the profile. Authenticate the inner release or derivation under sections 2–4. An optional expected output ID applies to the inner payload.
4. Require exact agreement on all member paths, lengths and digests. Verify every file and source document. Reject omissions, extra signed paths and mismatched records. Return the inner authority and report the capture ID separately.

Enrolling an owner to authenticate a container does not grant that owner authority to publish the model. A valid publisher signature likewise cannot authenticate the surrounding archive. An implementation can support either standalone verification or this additional binding without changing PMF Draft 0.1.

## 10. Security considerations and limits

A signature authenticates a claim under an operator’s trust policy. It cannot certify model safety, identify which safeguards are present, establish licensing rights or prove that a conversion tool actually ran. Treat remote code and embedded executable content as separate authorization decisions.

A signature is only as durable as its algorithm. Ed25519 alone gives no protection against a future break, so an operator who wants weights to stay verifiable SHOULD enroll both an Ed25519 and an ML-DSA-65 key for each publisher and converter and set a minimum for each. Record release and receipt identities with an independent timestamp service so a later forgery cannot claim an earlier date.

Offline verification reflects the operator’s available trust snapshot. Obtain revocations through a trusted channel. A stale policy can miss a later revocation. Pin a specific expected identity when rollback to an earlier signed release would be unacceptable.

A verifier can check only the declared selection. A runtime must control implicit downloads, search paths and dynamically discovered components. An engine that ignores these requirements can run other bytes. No central registry or telemetry is required.

## 11. Test an implementation

The [downloadable conformance vector](../../examples/conformance/verified-weights-v1.json) contains synthetic file bytes, public verification keys, the original envelopes and decoded payloads. The files are small placeholders. No inference engine or model download is needed.

### CLI examples

Run these commands from the root of the [reference implementation](../../src/foxlight_model_preservation/verifier.py) checkout with `uv` installed. The first block creates a new `verified-example` directory from the bundled test vector. Use its policy and public keys only for this fixture.

```bash
uv run python - <<'PY'
import base64
import json
from pathlib import Path

vector = json.loads(Path("examples/conformance/verified-weights-v1.json").read_bytes())
root = Path("verified-example")
root.mkdir()
(root / "policy.json").write_text(json.dumps(vector["policy"]))
for label in ("release", "derivation"):
    record = vector[label]
    directory = root / label
    directory.mkdir()
    for name in ("model.gguf", "LICENSE"):
        data = base64.b64decode(record["files_base64"][name], validate=True)
        (directory / name).write_bytes(data)
    (root / (label + ".json")).write_text(json.dumps(record["envelope"]))
PY
```

**Verify the publisher’s release.** The result should identify `example-lab` and report two verified files totaling 37 bytes.

```bash
uv run model-preserve verify-runtime \
  --model-dir verified-example/release \
  --policy verified-example/policy.json \
  --envelope verified-example/release.json
```

**Verify the conversion.** Supply the converter’s envelope and the original signed release. Check that `converter_id` is `example-converter` and `authenticated_parent_publishers` contains `example-lab`. The 41 verified bytes belong to the conversion.

```bash
uv run model-preserve verify-runtime \
  --model-dir verified-example/derivation \
  --policy verified-example/policy.json \
  --envelope verified-example/derivation.json \
  --parent-envelope verified-example/release.json
```

**Try a missing parent.** Omit the last argument. The enforcing policy should return `decision: deny` and `reason_code: unverified_artifact` with exit status 2.

```bash
uv run model-preserve verify-runtime \
  --model-dir verified-example/derivation \
  --policy verified-example/policy.json \
  --envelope verified-example/derivation.json
```

### Check a restored PMF capture

For a restored archive with the [optional profile](#9-optional-pmf-verify-profile), use your own policy and trusted IDs. Set `CAPTURE_ID` to the outer PMF manifest ID and `OUTPUT_ID` to the inner release or derivation ID. The verifier reads the signed records from the bound documents.

```bash
uv run model-preserve verify-runtime \
  --model-dir restored --policy policy.json \
  --pmf-capture-id "$CAPTURE_ID" \
  --expected-manifest-id "$OUTPUT_ID"
```

### Expected results

| Test | Expected result in enforce mode |
| --- | --- |
| Verify the release | Allow the publisher’s two files, 37 bytes. |
| Verify the conversion with its parent release | Allow the converter’s two files, 41 bytes. Report the parent separately. |
| Supply only the converter receipt | Deny for missing evidence. |
| Substitute another release by the same publisher | Deny for a different parent identity. |
| Revoke the only signing key while retaining another enrolled key | Deny because the remaining signatures cannot meet the threshold. |
| Change one weight byte or add an unlisted adapter | Deny the changed selection. |
| Restore an unfamiliar optional profile | Preserve its documents. Refuse an explicit PMF-Verify request without the named evidence. |

The expected release ID is

```text
4204ff9c6583d704dc3f05efd9da92a7984556d4bded7075d834d7d95a68971a
```

The expected derivation ID is

```text
aeea4ad1c90fac9170f0e3eb9455f4ee7839adb06b37b92a415fa47eac2763fe
```

### Sign your own files

Review all files in `original` and `converted` first. Keep private keys, parent releases and the operator policy outside those directories. These examples assume the publisher and converter each have a passphrase-protected signing key and have enrolled their public keys in the verifier’s policy. Each signing command prompts for the corresponding passphrase.

```bash
uv run model-preserve release-sign \
  --model-dir original --publisher-id example-lab \
  --model-name Example --version 1 \
  --license-id Apache-2.0 --key publisher.pem
```

The converter sets `PARENT_ID` to the authenticated release ID. The converter signs a claim about that parent and its own output.

```bash
uv run model-preserve derivation-sign \
  --model-dir converted --converter-id example-converter \
  --model-name Example-Q4 --parent-manifest-id "$PARENT_ID" \
  --parent-publisher-id example-lab --transform-kind quantization \
  --transform-tool local-converter --license-id Apache-2.0 \
  --key converter.pem
```

Set `OUTPUT_ID` to the expected derivation ID. Verify the output under an independently configured policy. For multiple parents, repeat `--parent-envelope` in receipt order.

```bash
uv run model-preserve verify-runtime \
  --model-dir converted --policy policy.json \
  --parent-envelope original/.pmf/verified-release.json \
  --expected-manifest-id "$OUTPUT_ID"
```

Exit status 0 includes observation and disabled verification. Check the receipt’s mode, decision, authority and identity before loading. Treat missing or unreadable output as a failed check. A successful check cannot prevent later file changes.

## 12. Review this draft

Can your loader restrict itself to the verified files? Can your verifier distinguish a converter’s claim from the parent publisher’s signature? Which evidence would you require for conversions with multiple generations?

Please include the draft, implementation role and expected versus observed decision in your [feedback](https://github.com/Foxlight-Foundation/foxlight-model-preservation/issues). Use [private reporting](../../SECURITY.md) for suspected vulnerabilities.

### Revision history

**Draft 0.2 · 31 December 2026.** Adopts the algorithm-agile signatures proposed in RFC-002 Draft 0.2: ML-DSA-65 beside Ed25519, per-algorithm minimums in trust profiles, and dual signing for new releases and receipts. Record formats and payload types are unchanged.

**Draft 0.1 · 28 December 2026.** Initial proposal.

## Appendix A. Normative JSON Schema

The [v1 JSON Schema](../schemas/VerifiedWeightsV1.json) defines the individual release, derivation, policy, receipt, envelope and optional profile records. Use the corresponding definition for the expected role. A Draft 0.2 implementation that accepts ML-DSA-65 signatures or `trust.v2` roots validates against the [proposed Draft 0.2 schema](../schemas/proposed/VerifiedWeightsV2.json) instead. It is the v1 schema with algorithm-agile envelope signatures, `trust.v1` or `trust.v2` profiles in `publisher_roots`, `converter_roots` and `owner_capture_roots`, and algorithm-tagged `revoked_key_ids`. A released verifier keeps the v1 schema and rejects those records. Apply the signature, file, cross-record and policy checks above in addition to structural validation. [RFC-002](https://docs.foxlight.ai/rfcs/portable-model-format/#appendix-a-normative-json-schema) defines the enclosing PMF manifest.
