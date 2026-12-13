# OpenFace witness vector

`openface-witness.json` was generated with Go 1.27.5 from the unmodified
`pkg/manifest/manifest.go` and `pkg/manifest/witness.go` at OpenFace revision
`22b196a6db34180dac74947a3e9de7b61dcc2a1f`. Only standard-library dependencies
were used. `CanonicalDigest` and upstream `VerifyAttestation` checked both
retained manifest variants. The synthetic witness private key was generated
in memory and was not retained.

The vector covers Go field order/defaults/omission, UTF-8 and HTML/U+2028/U+2029
escaping, offset/nanosecond timestamps, numbered scope, unsigned editorial
fields and both witness domains. V2 signs the UTC whole second, even when
the original timestamp has fractional seconds. Python tests verify the fixed
Go digest and original signatures without running Go or a peer engine.

The file-table hashes are synthetic witness payload, not a torrent or weights
fixture. A valid witness signature alone does not establish torrent consistency,
model-file integrity, independent trust or publisher/runtime authority.
