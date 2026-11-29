# Sovereign managed capability: SDK1 candidate

Sovereign's optional managed Library controls Skulk Core's preservation service.
The capability owns its interface and translates reviewed requests; Core retains
storage, keys, durable jobs and byte workers. Closing or restarting Library does
not cancel a Core job. Preserving never starts model inference or sharing.

This SDK1 consumer candidate uses the public SDK **1.0.1**, public author
tools **0.2.0**, owner **0.18.1**, and native kernel **0.7.0**. These are
immutable published packages; the managed application remains a release candidate.
The managed runtime targets CPython3.13 on macOS ARM64 and glibc Linux x86_64/ARM64
(glibc2.34 or newer), with Skulk `>=2.0.3,<3`. Windows standalone desktop support
does not imply Windows managed capability hosting.

The standalone core remains0.38.1 and Library remains0.34.1. Its base and desktop
wheel dependencies do not include the SDK, owner, kernel or publisher. SDK and
publisher acquisition are opt-in groups using exact public asset URLs and
hash-locked dependencies. The separate `managed/uv.lock` is the managed runtime
recipe; its opt-in `qualification` group adds the disposable driver's HTTP server
without including it in the shipped runtime closure. No private repository
credential is required. The tools0.2.0 wheel retains its original `v1.0.0`
release URL; SDK1.0.1 does not replace that immutable asset.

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

1. Runs native managed and standalone-adapter source checks on all three
   supported managed platforms.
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

The Core source is pinned in `skulk-baseline.json` to accepted `dev` commit
`0873655451d66ed54a76153b3df5ffa0d55cf30b` (2.0.3, bindings 0.2.13).
Matched host packages and final release
qualification remain separate gates.

This is the first managed runtime qualification for this wrapper. It does not
claim an upgrade from an issued managed Store package or replace an independent
Sovereign desktop release. Production signing, Store publication and the final
coordinated release remain ahead.

## Production distribution

The managed application uses public SDK 1.0.1, tools 0.2.0, kernel 0.7.0 and
owner 0.18.1. Its current installed comparison is the accepted Skulk `dev`
commit `0873655451d66ed54a76153b3df5ffa0d55cf30b` (2.0.3, bindings 0.2.13).
The matching Skulk preview host is required; publishing this capability does
not publish a stable Skulk release or change standalone Sovereign dependencies.
The first managed listing and application surface use the **Sovereign** product
name. Only these display titles change; the complete descriptor, settings,
governance and state contracts retain their measured original meanings.

The central capability publisher dispatches this reviewed workflow by full
commit, builds all three platforms and an independent rebuild, then verifies
and signs using its existing protected environment. The signing job imports
only the hash-locked public tools, never the application, Core, owner or kernel.
Production keys are not copied to the public source repository. Public PRs and
direct qualification dispatches keep disposable trust and are not installable
Store releases. The first attempt alone may build a sequence; start a new run
after a failure rather than replacing its bytes. Store upload is a separate
protected approval after verifying the signed feed. This is the first managed
Store release; no historical managed upgrade is invented.
