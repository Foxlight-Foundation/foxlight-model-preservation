# Model preservation core

This standalone public core implements portable signed model preservation.
Keep runtime dependencies independent of Skulk, Hugging Face, a GPU, and hosted
accounts. Internal strategy, plans and operations belong in private foxlight-docs.

- Read docs/protocol.md before changing the format or trust semantics.
- Never commit private keys, credentials, real operator inventories or weights.
- Signing a capture does not establish upstream authorship or qualification.
- Require independent trust and exact manifest identity before fetching weights.
  A copy found in community mirror holdings is identified by its exact
  manifest ID; it may be saved when its origin is confirmed against Hugging
  Face, or after the owner explicitly acknowledges that it could not be. The
  acknowledgement is required by Core and recorded in the copy (Tom, 2026-11-13).
  The same applies to a model Hugging Face no longer has, saved from the
  Pirate Face swarm against the hashes Pirate Face recorded (foxlight-docs#714).
- Pirate Face search, swarm downloads and rescue requests are separate explicit
  choices; a swarm receive never uploads and nothing seeds after the save.
- A mirror shares Pirate Face torrents only under its owner's explicit choice,
  from stored objects after a piece check (supporting both complete and
  partial-repository sharing in upload mode inside the unified persistent
  BitTorrent session), within the mirror's existing limits. Both desktop
  sharing (**Help keep models available**) and server mirrors set up from the
  command line or Docker have Pirate Face sharing on by default inside the
  explicit sharing review they consent to (Tom, 2026-11-17 / 2026-11-29).
  Lookup receipts never change restart identity. Users never see the word
  "seeding".
- Keep consumers receive-only. Serving and public intake are explicit choices.
- Publish complete generations only after all required bytes pass verification.
- Public functions/classes require useful docstrings and precise types.
- Validate with `uv run ruff check`, `uv run ruff format --check`,
  `uv run basedpyright`, and `uv run pytest` before committing.
- Use branches and ready PRs. Follow the [PR review loop](CONTRIBUTING.md#pull-request-review-loop)
  after opening or updating a PR. Watch checks and reviews through completion.
  Fix severity 4–5 findings, explain lower-severity deferrals and resolve every
  thread. Recheck the current head and base before merging.
- Merge only when authorized by the user or an applicable standing policy.
- A task that uses a linked worktree owns removal after merge and verification;
  never force-remove dirty, locked or active work.

Cross-project strategy and the initiative live in the private
Foxlight-Foundation/foxlight-docs repository. Public docs describe this core's
implemented format, behavior, limits and reproducible verification.

## Optional managed Library SDK1 candidate

The managed adapter lives under `capability/`, separate from standalone core and
desktop dependencies. Use its public hash-locked SDK/author groups; never restore
the old private SDK git pin. From that directory, full adapter validation uses
`uv sync --frozen --all-extras --group managed --group author`, then its Ruff,
basedpyright and pytest commands. The standalone wheel remains SDK-free.

`capability/managed/` owns the separate POSIX runtime recipe and acceptance
driver; `.github/workflows/managed-*.yml` build and verify disposable candidates.
Never replace issued assets or present qualification signatures as production
Store authority. Keep both complete descriptors/settings and standalone release
identities intact. Core owns preservation jobs; no model/mirror download or
sharing is part of SDK migration. See `capability/managed/README.md`.
