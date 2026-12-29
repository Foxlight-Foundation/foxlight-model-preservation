# Verify model files before loading

[RFC-003 · Open Verified Weights Standard](rfcs/0003-open-verified-weights.md) proposes the verification rules. These examples use the draft reference CLI on local files. The verifier neither loads nor runs a model.

## Try the signed fixture

Run the following from the repository root in a checkout with the development dependencies installed. This creates a new directory named `verified-example`. The public keys below are for the synthetic fixture only.

```sh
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

uv run model-preserve verify-runtime --model-dir verified-example/release \
  --policy verified-example/policy.json --envelope verified-example/release.json

uv run model-preserve verify-runtime --model-dir verified-example/derivation \
  --policy verified-example/policy.json --envelope verified-example/derivation.json \
  --parent-envelope verified-example/release.json
```

The first check authenticates the lab’s release. The second authenticates the converter’s output and the signed parent manifest. Remove the parent argument to see an enforcing denial. For a receipt with multiple parents, repeat the flag once per parent in receipt order.

## Sign a directory

Use your own keys and an independently configured policy for real data. Review every file before signing. Keep the keys, policy and parent releases outside the selected directory.

```sh
model-preserve release-sign --model-dir original --publisher-id example-lab \
  --model-name Example --version 1 --license-id Apache-2.0 --key publisher.pem

model-preserve derivation-sign --model-dir converted --converter-id example-converter \
  --model-name Example-Q4 --parent-manifest-id "$PARENT_ID" \
  --parent-publisher-id example-lab --transform-kind quantization \
  --transform-tool local-converter --license-id Apache-2.0 --key converter.pem

model-preserve verify-runtime --model-dir converted --policy policy.json \
  --parent-envelope original/.pmf/verified-release.json \
  --expected-manifest-id "$OUTPUT_ID"
```

Use the IDs from the respective signing receipts after authenticating the intended selections. Signing records the converter’s statement. Verifying the derivation additionally requires the signed parent. A runtime must pin the actual files it loads or otherwise prevent changes after verification.

## Verify a restored PMF capture

Use the [optional profile in §9](rfcs/0003-open-verified-weights.md#9-optional-pmf-verify-profile) to bind the original envelopes as exact PMF documents. Enroll the archive owner separately from the publisher and converter. After restoring the archive, request this profile explicitly.

```sh
model-preserve verify-runtime --model-dir restored --policy policy.json \
  --pmf-capture-id "$CAPTURE_ID" --expected-manifest-id "$OUTPUT_ID"
```

To check owner authority alone, select `--envelope restored/.pmf/envelope.json` and the expected capture ID instead. This requires explicit permission for owner captures and does not establish publisher or converter authority.

## Read the result

Exit status 2 indicates a denied load when the command returned a JSON admission receipt. Status 0 includes successful checks, observation and disabled verification. Require a valid receipt with the expected mode, authority and identity before relying on the result. Treat input errors, interruption, missing output or unreadable receipts as unsuccessful checks.
