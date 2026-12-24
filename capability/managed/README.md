# Sovereign managed capability on SDK1

Sovereign's optional managed Library controls Skulk Core's preservation service.
The capability owns its interface and translates reviewed requests; Core retains
storage, keys, durable jobs and byte workers. Closing or restarting Library does
not cancel a Core job. Preserving never starts model inference or sharing.

The managed capability and standalone Library are versioned independently.
The managed manifest follows the version in `managed/pyproject.toml`. The
standalone wheel follows `capability/pyproject.toml`.

The 1.1.4 candidate uses the public SDK **1.0.4**, public author
tools **0.2.5**, owner **0.18.3**, and native kernel **0.7.2**. These are
immutable published packages. See [the installation guide](../../docs/sovereign-in-skulk.md).
The managed runtime targets CPython 3.13 on macOS ARM64, glibc Linux x86_64/ARM64
(glibc 2.34 or newer), and Windows x86_64, with Skulk `>=2.0.3,<3`.

The standalone Library 1.1.1 uses Core 1.1.0. Its base and desktop
wheel dependencies do not include the SDK, owner, kernel or publisher. SDK and
publisher acquisition are opt-in groups using exact public asset URLs and
hash-locked dependencies. The separate `managed/uv.lock` is the managed runtime
recipe; its opt-in `qualification` group adds the disposable driver's HTTP server
without including it in the shipped runtime closure. No private repository
credential is required.

## Optional OpenFace sharing interface

The source adapter in [managed_openface.py](../src/foxlight_preservation_library/managed_openface.py)
reuses the Sharing screen when the first managed mirror page explicitly returns
`openface_sharing: "sovereign.openface-sharing.v1"`. Without this marker the
controls stay hidden and no OpenFace requests are made. The adapter tests use
a synthetic host. The 0.38.1 Store capability lacks this operation.

The adapter uses the existing operator ticket and local Core client. Each
`POST /preservation/mirror/openface` carries `schema_version` (the marker),
`owner_id` (derived from the Library owner), `action` and a strict `input`.
The response echoes the first three fields and carries a bounded `result`.
The [contract tests](../tests/test_managed_openface.py) give request and
response examples. The host must enforce these rules independently.

- `read` returns availability, permission to add and all current offers,
  including paused and failed offers. `models` lists eligible public holdings.
  Neither operation contacts a catalog.
- `search` and `lookup` are explicit metadata requests. Compare the selected
  public manifest, member and catalog with the owner's records before any
  network access. Derive the destination from host settings and the query
  from the eligible copy. Respect offline mode and owner policy. `cancel`
  targets a single request.
- `review` binds the manifest, exact selection, held files, exposure, limits,
  expiry and current permission to a plan. `approve` rechecks these choices,
  requires explicit public peer consent and returns the accepted plan ID and
  binding ID. Use the existing mirror, byte checks and upload budget.
- `files` and `stop` echo the binding ID. `stop-all` applies only to OpenFace.
  Keep both stop operations available without a current grant or cached
  listing. Confirm withdrawal only once the live offer and restart permission
  are removed. Keep the copy and unrelated sharing intact.

## Contributor checks

From `capability/`, run:

```sh
uv sync --frozen --all-extras --group managed --group author
uv run --no-sync ruff check
uv run --no-sync ruff format --check
uv run --no-sync basedpyright
uv run --no-sync pytest
```

The `desktop` extra allows checking the standalone adapter as well. To work only
on the optional managed adapter, omit `--all-extras`; desktop-only tests then
report their explicit skips.

The original SDK0.5.0/Pydantic2.14.1 manifest and settings are retained in
`tests/fixtures/sdk050-managed-contracts.json`. Both descriptors, permissions,
Steward declarations, bounds and configuration remain unchanged. The new
`runtime_dependencies` field explicitly declares HTTPX, Pydantic and PyYAML;
these are packaging roots, not new capabilities or permissions. The public
archive test imports the actual packed child in an isolated interpreter and
checks the bundled licence definition. The managed spec lists all required
non-code resources, including that definition and the unchanged interface.

## Candidate packaging and installed qualification

The **Sovereign managed SDK1 candidate** workflow:

1. Runs native managed and standalone-adapter source checks on all four
   supported managed platforms (`macos-arm64`, `linux-glibc-x86_64`,
   `linux-glibc-aarch64`, and `windows-x86_64`).
2. Installs a separate hash-locked public author environment without the
   application, Core, owner or kernel. Builds each complete platform runtime
   and an independent macOS reference. The build job imports only the selected
   application source; a separate frozen Core verifies the result.
3. Verifies the complete frozen dependency closure against the independent
   reference and signs a candidate feed using a disposable qualification key.
   Direct qualification output is explicitly **unsigned for production
   distribution**. The central protected distribution call described below
   signs only after its separate environment review. There is no Store-upload step.
4. Installs the actual signed candidate through the pinned Core's normal
   installer, selection and supervisor, with real compiled Core bindings.
   The installed child plans and submits a real preservation job over the
   normal protected owner channel and loopback operator API. Tiny synthetic
   local model and companion fixtures exercise the actual Core byte worker;
   no model, mirror or account is downloaded or connected.
5. Reopens the same completed job after owner restart and Core journal reopen,
   verifying its identity, result, configuration and host identity. The
   selector is disabled and all owned services close afterward. Only a bounded
   receipt is uploaded, without service roots, keys or bearer URLs.

Each platform checks both the [2.0.3 baseline](skulk-baseline.json) and
the [2.6.0 candidate](skulk-candidate.json). On Windows this exercise
covers installation, restart and a host without a local preservation
service. Only macOS and Linux run the preservation job in steps 4 and 5.
Matched host packages and final release qualification remain separate gates.

A candidate test uses disposable trust. Only a separately signed and
published Store release can be installed from the production feed.

## Production distribution

The managed application uses public SDK 1.0.4, tools 0.2.5, kernel 0.7.2 and
owner 0.18.3. The installed checks use the two pinned hosts above.
The signed Store lists host compatibility. Publishing the capability does
not release Skulk or change standalone Sovereign dependencies.

The central capability publisher dispatches this reviewed workflow by full
commit, builds all four platforms and an independent rebuild, then verifies
and signs using its existing protected environment. The signing job imports
only the hash-locked public tools, never the application, Core, owner or kernel.
Production keys are not copied to the public source repository. Public PRs and
direct qualification dispatches keep disposable trust and are not installable
Store releases. The first attempt alone may build a sequence; start a new run
after a failure rather than replacing its bytes. Store upload is a separate
protected approval after verifying the signed feed.
