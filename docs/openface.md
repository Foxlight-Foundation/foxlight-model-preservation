# Inspect OpenFace model metadata offline

The source preview accepts a local OpenFace API **repository entry** (JSON
with a `manifest` field) and the matching hybrid `.torrent` file. Select the
expected repository and full revision yourself. The current entry for a
repository may change. A different revision requires a new review.

From this checkout, with both files already available, run

```sh
uv run model-preserve openface-inspect hexgrad/Kokoro-82M \
  --revision f3ff3571791e39611d31c381e3a41a3af07b4987 \
  --entry entry.json --metainfo archive.torrent
```

The inspector itself is offline. Installing the Python environment can
require network access. With the optional BitTorrent dependency installed,
add `--native` to compare both torrent identities and the native file table,
including original indices across padding. This creates no peer session.

## Reading the result

A successful JSON receipt reports the declared file count and size, hashes
of both input documents, and the v1 and v2 hashes of the exact torrent info
bytes. The two documents can change independently of the torrent identity.
Keep both originals. The inspector compares the file table, paths, sizes,
alignment padding, v2 file tree and piece layers. It checks one-block file
roots against the listed SHA-256. A larger file's full SHA-256 cannot be
derived from the torrent's Merkle root.

`metadata_consistency_only` means the inputs agree on the checked fields.
The inspector does not authenticate witnesses, confirm publisher identity,
check model bytes, choose a source or authorize any transfer. It ignores
tracker and web download hints. No account, GPU, Skulk service or OpenFace
daemon is needed.

## Supported scope

The input is a model archive using `openface.manifest.v1` and the
[OpenFace hybrid packing layout](https://github.com/openface-ai/openface/blob/fd43c9f529bcc5f47255fa095e47f30b333817f7/spec/CANONICAL_PACKING.md).
The command and Python inspector limit each input to 8 MiB and support up to
10,000 real files, 20,000 total rows and 128 declared include prefixes.
Unsupported layouts, datasets and differing selections stop inspection. No file
subset is guessed.

For a subset or numbered partition, explicitly select every declared scope
field as well as the full repository revision. Scoped entries currently need
a canonical nonempty subset label; unnamed prefix-only entries are unsupported.
For example, a local entry
declaring `weights-p002-of-004`, part 2 of 4 and the literal prefix `weights/`
requires these additional arguments:

```sh
--subset weights-p002-of-004 --part-index 2 --part-total 4 \
  --include-prefix weights/
```

Repeat `--include-prefix` for multiple prefixes. OpenFace prefixes are literal:
`weights/` selects paths within that directory; `weights` also matches a
filename beginning with those characters. The inspector checks every listed
file against the declared prefixes. Empty, unsafe, duplicate or noncanonical
declarations are rejected. Omitting scope arguments selects an unpartitioned
repository entry and refuses a subset or partition instead of substituting it.
The Python API uses `subset`, `part_index`, `part_total` and `include_prefixes`.

The receipt retains these scope fields and both original document digests.
It checks only the selected archive: it does not establish that other parts
exist, that the original repository is complete, or that the model will run.
Witness authentication and all transfer/sharing permissions remain separate.

To reproduce the local checks with synthetic metadata, run
`uv run pytest tests/test_openface.py`. Add `--extra bittorrent` to
`uv run` to include the optional native comparison.
