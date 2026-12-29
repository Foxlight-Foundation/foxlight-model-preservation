# Verify model files before loading

[RFC-003 · Open Verified Weights Standard](rfcs/0003-open-verified-weights.md) proposes the verification rules. These examples use the draft reference CLI on local files. The verifier neither loads nor runs a model.

## Try the signed fixture

Follow the [inline CLI examples in RFC-003 §11](rfcs/0003-open-verified-weights.md#cli-examples) to unpack the synthetic fixture, check a publisher release and verify a conversion. The examples also include a missing-parent case that should return an enforcing denial.

## Sign a directory

The [signing examples](rfcs/0003-open-verified-weights.md#sign-your-own-files) cover `release-sign`, `derivation-sign` and the corresponding `verify-runtime` check. Signing records the converter’s statement. Verifying the derivation additionally requires the signed parent.

## Verify a restored PMF capture

Enroll the archive owner separately from the publisher and converter. Use the [PMF-Verify command](rfcs/0003-open-verified-weights.md#check-a-restored-pmf-capture) to check the evidence preserved with the files.

To check owner authority alone, select `--envelope restored/.pmf/envelope.json` and the expected capture ID instead. This requires explicit permission for owner captures and does not establish publisher or converter authority.

## Read the result

Exit status 2 indicates a denied load when the command returned a JSON admission receipt. Status 0 includes successful checks, observation and disabled verification. Require a valid receipt with the expected mode, authority and identity before relying on the result. Treat input errors, interruption, missing output or unreadable receipts as unsuccessful checks.
