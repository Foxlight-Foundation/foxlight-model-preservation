# Changes

## Unreleased

## 1.1.3 (source preview)

- Read legacy and hybrid Ed25519 and ML-DSA-65 signatures, enforce independent
  algorithm requirements and verify offline registry proofs with a pinned
  post-quantum root. Ordinary capture signing still uses Ed25519.
- Add encrypted signing identities, key rotation and explicit re-attestation
  for eligible local captures. Upgrading does not migrate existing copies.
- Let a connected desktop Library request a safe explanation for a failed
  Skulk placement without repeating the original start. Older Skulk versions
  still return the original result.

## Sovereign desktop 1.1.10

- Mac build 44, Windows build 23 and Linux revision 30 include Library 1.1.10
  and Core 1.1.2. Both Ubuntu installers select revision 30.

## 1.1.2

- Sovereign can check newer OpenFace archives with numbered padding, nested
  folders and larger pieces. Older archives remain supported. Missing file
  hashes still prevent saving an unverified copy.
- Added compatibility tests with OpenFace and Pirate Face using synthetic files.

## Sovereign desktop 1.1.9

- Mac build 43, Windows build 22 and Linux revision 29 include Library 1.1.9
  with Core 1.1.1.

## 1.1.1

- Find checks a saved model list once and reuses that work while the list is
  unchanged, instead of checking it again on every search. A changed list,
  proof or licence file is still checked again or refused.

- Keep a copy can save one complete set of Mistral weights when the publisher
  provides both a single file and indexed parts. Find checks the index and
  tensor headers before choosing the parts. You can still select individual
  files on Hugging Face or review the full OpenFace archive. Existing copies
  stay intact.

- Folders on a macOS network share can be set up as a Library. The share's
  64-bit file numbers no longer exceed what the state files can keep.

- Sharing on Windows finds a port even when the system has reserved a block of
  neighbouring ones, as Hyper-V does.

- Core can separately review and approve exact OpenFace mappings of files
  already held by a mirror, with native piece checks and no missing-file
  downloads. Matching Pirate Face mappings share one upload handle and
  allowance; withdrawing either choice preserves independently allowed bytes.
  The standalone owner now supports a separate per-copy review, live
  status and withdrawal in Sharing. Managed controls and receiving remain
  separate.

- Persistent sharing applies its shared upload rate to local peers and retains
  the final payload count when stopping. A pinned, optional OpenFace Go/Core
  conformance harness exercises synthetic transfers and failure/stop behavior
  without public discovery; OpenFace Find remains metadata-only.

- Find groups Sovereign, Pirate Face and OpenFace entries by repository while
  keeping exact versions and source reviews distinct. OpenFace search is a
  separate opt-in and supports bounded, cancellable metadata lookup, named
  subset/partition review and a finite offline metadata cache. Its witness
  signatures are checked separately from independently enrolled witness policy;
  no publisher authority, model download, sharing or reporting is granted.

- OpenFace offline inspection supports explicitly selected model subsets and
  numbered partitions, preserving their prefixes and part identities in the
  receipt. Different selections and files outside declared prefixes refuse;
  the inspector still starts no transfers or trust enrollment.

- Sovereign peer listings and downloads have their own permission. The existing
  Pirate Face download preference stays with Pirate Face. Enable Sovereign peer
  downloads separately to use those listings and file swarms.
- Saves can try alternate torrents for a reviewed file under a shared fallback
  allowance. Activity distinguishes the peers that delivered files from the
  evidence used to check the copy. Signed manifests and kits are unchanged.

- `model-preserve openface-inspect` checks a local OpenFace full-model entry
  against its hybrid torrent and an exact requested revision. No peers,
  model downloads or trust decisions are involved.

- Windows update checks keep the release link and MSI checksum and omit the
  unavailable WinGet command. Existing builds should use the signed MSI.

- Library saves check each swarm against the selected file before requesting
  it. A failed source can still give way to another. Cancellation, a full
  disk or an expired deadline stops the attempt.

## Sovereign desktop 1.0.0

- Mac build 28, Windows build 6 and Linux revision 23 include Library 0.38.1
  with Core 0.41.1. Both Ubuntu setup tools check the attested revision 23
  package for amd64 or arm64 before requesting system permission.
- The Skulk Store distributes Sovereign 0.38.1 separately. Skulk provides
  the preservation service for that capability.

## 0.41.1

- Update checks only offer assets from the selected release and for the
  current Linux architecture. Future 1.x previews stay out of ordinary
  update recommendations. A missing release listing now reports an
  unavailable check instead of claiming the installation is current.

- Multi-file swarm saves keep a connected source between file requests,
  avoiding needless reconnect delays when only one peer is available.

- Library impact checks saved copies even when they are outside the first
  500 search results. Find and collection planning count each reporting key
  once per manifest across mirror addresses and peer listings. These are
  observations, not a measure of independent backups.

- Pirate Face recovery now keeps the full file list and native file indices
  when a torrent includes alignment padding. Oversized tables and conflicting
  file hashes are rejected before file selection.

- Security: the Foxlight model registry moved to root version 2, whose root key
  is held offline; version 1's key was kept on the registry server and has been
  destroyed. The packaged registry roots are now versions 1 and 2. The registry
  catalog starts every update from version 2, so a retired root key cannot vouch
  for a forged successor on a new installation. Registry proofs stay anchored
  at version 1, so they verify in releases that package only version 1, and
  carry version 2 in their root chain taken from the package, since an update
  that starts at version 2 never stores version 1. `verify_registry_proof` and
  `inspect_member_evidence` take `known_roots`, and the catalog refuses a proof
  whose chain carries a different version 2. A private registry passed as
  `anchor` keeps the single-root behaviour.

- Security: require python-tuf 7.0.1 (core and Library locks) for
  GHSA-qp9x-wp8f-qgjj / CVE-2026-123806. python-tuf 6 matched delegation path
  patterns case-insensitively on Windows, so Sovereign on Windows was the
  affected client. python-tuf 7 makes the Updater's `bootstrap` argument
  required; the registry catalog reader now starts from its embedded anchor
  instead of the cached `root.json`, replaying roots it already verified.

- Pin the Sovereign Mac build27, Linux revision 22 and Windows build5 recipes to
  the authenticated Library 0.38.0 installation archive (sha256 `a23b3471…`,
  source `57e8146b`; its desktop lock carries core 0.41.0 and libtorrent
  2.0.14). Native signing, notarization, apt publication and qualification
  remain separate gates.

- Install docs point at the public 0.41.0 cohort: core 0.41.0, Library 0.37.0,
  Mac build 26, Windows build 4, Linux revision 21 (guided setup 0.1.19,
  graphical setup 0.1.21) and `sovereign-mirror:0.41.0`.

- Guided Linux setup 0.1.19 and graphical setup 0.1.21 install revision 21
  (core 0.41.0 / Library 0.37.0), now served by the signed apt channel; package
  pins amd64 `901bef7c…` and arm64 `32d3016b…`, documented bootstrap hash
  `99abf508…`.

- Pin Sovereign Mac build 26, Linux revision 21 and Windows build 4 to the
  authenticated Library 0.37.0 installation archive (sha256 `5057ff42…`,
  source `d10a64f2`; its desktop lock carries core 0.41.0 and libtorrent
  2.0.14). Native signing, notarization, apt publication and qualification
  remain separate gates.

## 0.41.0

- Portable drive, IPFS CAR and Hugging Face mirror exports run as durable,
  cancellable Activity jobs (`portable_export`, `car_export`, `hf_mirror`)
  with receipts and idempotent `operation_id` replays instead of long
  synchronous requests. A Hugging Face write token stays in memory only, and
  a copy in use by an active portable export cannot be removed (#294).

- Decentralized signed collections and portable offline drive kits (#292):
  - Signed collection manifests in their own DSSE domain
    (`collections.py`: `sign_collection`, `verify_collection`) and a
    budget planner that picks models strictly within a disk budget
    (`rarest_first`, `compact_first`, `listed_order`), never evicts saved
    copies and keeps exact manifest and origin checks (`collection-plan`).
  - `export_portable_drive` writes a self-contained, readback-verified folder
    with `PORTABLE_MANIFEST.json`, `SHA256SUMS`, a plain-English `README.txt`
    and a dependency-free `verify_offline.py`; `verify_portable_drive` checks
    one offline (`portable-drive-export`, `portable-drive-verify`).

- Explicit runtime handoff and network bridges (#291):
  - **Use this model** detects installed runtimes (Skulk first, then Ollama,
    llama.cpp, LM Studio, MLX, plain folder) and materializes a verified,
    isolated copy-on-write handoff folder with `.sovereign-handoff.json` and
    exact run commands (`runtime_handoff`, `desktop-runtimes-detect`,
    `desktop-runtime-handoff`). It never starts inference or overwrites a
    folder.
  - Deterministic IPFS CAR v1 export with readback verification (`ipfs_car`,
    `desktop-car-export`) and an opt-in, owner-confirmed **Also mirror to
    Hugging Face** with licence review and embedded Sovereign provenance
    (`hf_mirror`), alongside decentralized sharing rather than instead of it.

- Paste-anything resolver, zero-copy local adoption and local impact (#290):
  - `input_resolver` classifies Hugging Face, Pirate Face, BitTorrent, IPFS,
    bucket, mirror, manifest and local-path references offline
    (`desktop-resolve-input`), and Hugging Face and Pirate Face reviews show
    the bytes already on disk.
  - Opt-in copy-on-write fast path in `storage.copy_verified_object` and
    `storage.pack` with full SHA-256 readback; read-only discovery of local
    runtime model folders (`discover_local_models`, native Ollama manifests);
    explicit Hugging Face origin confirmation without downloading weights
    (`desktop-adopt-confirm-origin`).
  - Strictly local impact counters and scarcity cues (`local_host/impact.py`,
    `desktop-impact-read`), with no telemetry.

- A kit, invitation, publication or source upload no longer fails when one
  chunk's connection drops (#277). The page asks the host how far the
  transfer got (`upload-status`, now also answered by the local owner) and
  continues from there, retrying a dropped chunk up to five times with
  backoff; a chunk the host refuses is not sent again.

- Install docs point at the public 0.40.0 cohort: core 0.40.0, Library 0.36.0,
  Mac build 25, Windows build 3, Linux revision 20 (guided setup 0.1.18,
  graphical setup 0.1.20) and `sovereign-mirror:0.40.0`.

- Guided Linux setup 0.1.18 and graphical setup 0.1.20 install revision 20
  (core 0.40.0 / Library 0.36.0), now served by the signed apt channel; package
  pins amd64 `7078d1ec…` and arm64 `793073c4…`, documented bootstrap hash
  `eff8c6bd…`.

- Pin Sovereign Mac build 25, Linux revision 20 and Windows build 3 to the
  authenticated Library 0.36.0 installation archive (sha256 `890dbf4b…`,
  source `1b1bc6b2`; its desktop lock carries core 0.40.0 and libtorrent
  2.0.14). Native signing, notarization, apt publication and qualification
  remain separate gates.

## 0.40.0

- Backend error fidelity, timeouts, and shutdown/move hardening:
  - Preserve bespoke user-facing error codes across `LocalOwner` (`_move_library`, `_run`, `_save_file`, `_community_loop`), `CommunityMirror.sync()`, `hub.py`, `pirateface_find.py`, and `adopt.py`; guard `update-check`, `community-check-address`, and `community-bucket-connect/disconnect` with `_backup_call()` / closing checks; wake gossip in `_move_library`'s `finally:` block; clear `community.last_error` on opt-out.
  - Cache default `installed_software()`, enforce a 20-second deadline across paginated GitHub Releases fetches in `updates.py`, and return `"status": "unknown"` when an untagged build compares against published releases.

- Desktop shell stability and parity hardening across macOS, Windows, and Linux:
  - macOS (`desktop/macos/Sources/Sovereign/main.swift`): open external `target="_blank"` HTTPS links (`WKUIDelegate.createWebViewWith`), allow replacing existing `.foxkit`/`.foxhandoff` saves safely, track active downloads with failure alerts and quit confirmation, use single-window `Window` scene with clean exit on fatal errors, drain stdout to EOF with `--stop-on-input-close` + 30s startup/quit timeouts, enforce strict `permitted()` path checks, and avoid doubling `Sovereign Library`/`Sovereign Backups` in folder pickers.
  - Windows (`desktop/windows/shell/src/main.rs`, `capability/src/foxlight_preservation_library/desktop.py`): fix **Open backup/restored folder** (`desktop-reveal`) on Windows via `os.startfile`, exit cleanly on `WM_ENDSESSION` so MSI/`winget` upgrades don't stall while in the tray, skip the global single-instance mutex on `--data-directory`, preserve maximized window state on tray click, add 30s startup timeout + strict `permitted()`/download URI checks + `chooseAdoptFolder` + folder deduplication, and remove raw HRESULTs from fatal dialogs.
  - Linux (`desktop/linux/sovereign-linux.py`, `desktop/linux/sovereign.desktop`): add native modal GTK folder pickers (`chooseLibraryFolder`, `chooseBackupFolder`, `chooseAdoptFolder`), track active downloads with async save dialogs and quit confirmation, drain stdout to EOF with `--stop-on-input-close` + 30s quit timeout, preserve `XAUTHORITY`/`XDG_*` in `owner_environment()`, reveal `--background` startup errors, fix Wayland/GNOME Dock icon matching (`prgname` + `StartupWMClass`), and suppress duplicate `--background` activation.

- Signed update parity for macOS and Windows:
  - Settings adds an explicit, on-demand **Updates** section (**Check for updates**, never running automatically on startup) that identifies the installed Sovereign release from its bundled `build-receipt.json`, checks GitHub Releases over redirect-free HTTPS, displays the published SHA-256 checksum and release link, and shows the matching package-manager upgrade command (`brew upgrade`, `winget upgrade`, or `apt upgrade`).
  - Added deterministic Homebrew Cask (`desktop/macos/homebrew/sovereign.rb`) and Windows `winget` (`desktop/windows/winget/Foxlight.Sovereign*.yaml`) manifest generation (`scripts/generate_package_manifests.py`) verified against the reviewed Mac and Windows release records.

- Optional **Start Sovereign when I sign in** setting across all three native desktop shells (off by default, launching quietly into the menu bar or system tray without starting any download or sharing on its own):
  - macOS (`SMAppService.mainApp` Login Items + quiet `--background`/login-item start),
  - Windows (`HKCU\Software\Microsoft\Windows\CurrentVersion\Run` + `--background`, cleaned up automatically on MSI uninstall),
  - Linux (per-user XDG autostart `~/.config/autostart/ai.foxlight.sovereign.desktop` + `--background` with automatic window reveal if no tray host registers).

- Desktop shell tray parity across Windows, Linux, and macOS:
  - Windows (`desktop/windows/shell`) adds a native system tray icon (`Shell_NotifyIconW`) with **Open Sovereign**, **Closing the window keeps sharing running**, and **Quit Sovereign**, hides to the tray on window close (with safe quit fallback if no tray exists), recovers the icon on Explorer restarts, restores hidden windows on relaunch, and stops cleanly on Windows sign-out (`WM_ENDSESSION`).
  - Linux (`desktop/linux/sovereign-linux.py`) adds a dependency-free `StatusNotifierItem` + `com.canonical.dbusmenu` tray icon over `Gio.DBus` with single-instance `Gtk.Application` reactivation and safe quit fallback when no tray host is registered.
  - macOS (`desktop/macos/Sources/Sovereign/main.swift`) intercepts window close to hide rather than destroy the live SwiftUI `WKWebView` window so **Open Sovereign** in the menu bar and the Dock icon always reopen cleanly without reloading, and surfaces the window if the bundled runtime stops unexpectedly.

- Install docs point at the public 0.39.0 cohort: core 0.39.0, Library 0.35.0,
  Mac build 24, Windows build 2, Linux revision 19 (guided setup 0.1.17,
  graphical setup 0.1.19) and `sovereign-mirror:0.39.0`.

- Guided Linux setup 0.1.17 and graphical setup 0.1.19 install revision 19
  (core 0.39.0 / Library 0.35.0), now served by the signed apt channel; package
  pins amd64 `49e5cdd8…` and arm64 `46aa7315…`, documented bootstrap hash
  `1754192e…`.

- Pin Sovereign Mac build 24, Linux revision 19 and Windows build 2 to the
  authenticated Library 0.35.0 installation archive (sha256 `59fd8403…`,
  source `6d9b0bf2`; its desktop lock carries core 0.39.0 and libtorrent
  2.0.14). Native signing, notarization, apt publication and qualification
  remain separate gates.

## 0.39.0

- Effortless sharing & Pirate Face interoperability:
  - Desktop **Help keep models available** now enables **Also share on Pirate Face** by default inside the explicit sharing consent (matching server mirrors), with a streamlined single-screen setup summary and collapsible **Customize licences, limits & network** drawer.
  - Pirate Face mirror sharing now supports **partial-repository sharing** in `upload_mode` (so single-quantization GGUF or pruned Safetensors saves share their verified pieces without requiring every file in the repository), pools held files across active copies from the same repository, and runs persistently inside the unified `FileSharer` session (sharing its router-mapped port and uncapped/policy-driven upload accounting).
  - **Library → Share** now leads with one-switch **Help keep models available** alongside recovery kits and one-hour direct links.
  - **Find** supports pasting a Hugging Face URL, Pirate Face URL, or `owner/model` directly (with one-click Pirate Face fallback on Hugging Face 404), one-step **Turn on swarm downloads & review** for rescued/swarm-only models, and clear low-share badges.
  - **Library → Add from folder** adopts existing local model folders (GGUF, LM Studio / llama.cpp, or Hugging Face cache snapshots) into verified Library copies without re-downloading or modifying source files.
  - Same-filesystem restores use isolated copy-on-write clones (`fclonefileat` on macOS APFS, `FICLONE` on Linux Btrfs/XFS) with full SHA-256 readback verification; Activity shows copyable restored paths, runner snippets (`llama.cpp`, LM Studio, Ollama), and swarm/local source attribution.
  - The macOS shell adds a menu bar status item so closing the window keeps sharing running quietly until **Quit Sovereign**.

- Install docs point at the public 0.38.1 cohort: core 0.38.1, Library 0.34.1,
  Mac build 23, Linux revision 18 (guided setup 0.1.16, graphical setup 0.1.18)
  and `sovereign-mirror:0.38.1`.

- Guided Linux setup 0.1.16 and graphical setup 0.1.18 install revision 18
  (core 0.38.1 / Library 0.34.1), now served by the signed apt channel; package
  pins amd64 fd2c852b… and arm64 f7a6632c…, documented bootstrap hash 3ccc6b7a….

- Pin Sovereign Mac build 23, Linux revision 18 and the Windows app's first
  build to the authenticated Library 0.34.1 installation archive (sha256
  f6c57f22…, source 07086189; its desktop lock carries core 0.38.1 and
  libtorrent 2.0.14). Native signing, notarization, apt publication and
  qualification remain separate gates.

## 0.38.1

- Sovereign for Windows, unsigned build lane (installer note
  foxlight-docs#769, step 2): a small Rust window around WebView2
  (`desktop/windows/shell`), pinned inputs (`desktop/windows/inputs.json`),
  a per-user WiX MSI (`desktop/windows/Sovereign.wxs`), and
  `scripts/build_windows.py` / `scripts/qualify_windows.py`. CI builds the
  MSI, installs it per user, runs the Library, upgrades and uninstalls it.
  Until a Library release carries the Windows fixes, CI builds the Library
  from the checkout and marks the result `checkout-preview`. Signing comes
  with the signing lane.

- A mirror or seed asked for a file it is withdrawing answers 404 instead of
  closing the connection with no reply. The mirror removes a withdrawn file's
  public link a moment before it drops the path from what it serves; a
  request in that gap used to see the connection closed with no reply.
- Install docs point at the public 0.38.0 cohort: core 0.38.0, Library 0.34.0,
  Mac build 22, Linux revision 17 (guided setup 0.1.15, graphical setup 0.1.17)
  and `sovereign-mirror:0.38.0`.

- Windows port: CI runs the whole suite and the BitTorrent lab on Windows,
  and type-checks the whole project for Windows. Starting the managed peer
  runtime on Windows refuses with a clear error instead of failing on a
  POSIX-only call. The DHT lab tests now run in the macOS and Linux
  BitTorrent lane too.
- Windows: verifying a file notices a same-size rewrite that restores its
  modification time. It compared `st_ctime`, which is the creation time on
  Windows; the storage seam's `change_time` reads NTFS's change time there.
- Guided Linux setup 0.1.15 and graphical setup 0.1.17 install revision 17
  (core 0.38.0 / Library 0.34.0), now served by the signed apt channel; package
  pins amd64 ce8fbc26… and arm64 4c06d2a9…, documented bootstrap hash c979dd7e….

- Pin Sovereign Mac build 22 and Linux revision 17 to the authenticated
  Library 0.34.0 installation archive (sha256 573a6cfd…, source e2982df0; its
  desktop lock carries core 0.38.0 and libtorrent 2.0.14). Native signing,
  notarization, apt publication and qualification remain separate gates.

## 0.38.0

- Windows port, step 2 (foxlight-docs#768):
  - Secrets (the Hugging Face token, bucket keys) are kept in Windows
    Credential Manager, per user and this computer only, through
    `CredWriteW`/`CredReadW`/`CredDeleteW` in-process: no command line or
    helper sees them, and failures carry only an error code.
  - The handoff file and the I2P qualification event log are created
    through the storage seam with private access, so Windows gives them an
    owner-only access list (they were created with POSIX modes, which
    Windows ignores).
  - Stopping or pausing a mirror wakes connections still sending headers on
    Windows too, where `shutdown` does not wake a worker waiting to read.
  - Tests: Credential Manager round trip, privacy checks through the seam,
    short IDs for long text parameters (Windows caps `PYTEST_CURRENT_TEST`),
    and loopback DHT lab settings that libtorrent's per-address limit can't
    ban (every lab node is 127.0.0.1). The macOS app launcher tests are
    macOS packaging.
- Windows port, step 1 (foxlight-docs#768): the core runs its own work on
  Windows. Fixes found there, several of which affected every platform:
  - BitTorrent listens on one chosen port on every network adapter. libtorrent
    opens a socket per adapter and, asked for any port, gave each its own, so
    the reported, router-mapped and recorded port was wrong for the others.
  - python-tuf links `root.json` to the current root with a symbolic link,
    which Windows lets only privileged accounts create; catalog and discovery
    refreshes keep a copy there instead, and the catalog reads either form.
  - File torrents hash stored objects in place rather than through a symbolic
    link in scratch.
  - libtorrent file paths are compared with `/` separators on every platform.
  - Kept listing copies are no longer named with the key's `:` (a hidden data
    stream on Windows); older copies are pruned.
  - Local discovery endpoints given as Windows folders are kept as `C:/...`.
  - Removing scratch trees, saved copies and moved library folders uses the
    storage seam's link-safe removal (`safefs.remove_tree`), since
    `shutil.rmtree` resists links only on POSIX; a removed folder is gone
    before removal returns.
  - The storage seam takes one plain name per call on every platform, so a
    link in a middle folder can't be followed; the one caller that passed a
    path now walks to it.
  - The library view reads a move's state as a snapshot, so a finished move
    never reports a copy as still elsewhere.
  - Tests: owner-only and shared access through a cross-platform helper, and
    platform-only suites (Linux and macOS packaging, the Docker entrypoint,
    the managed peer and I2P runtimes) skip on Windows with a reason.
- Windows side of the storage seam (foxlight-docs#768). On Windows, `safefs`
  opens every path inside a store one component at a time with `NtCreateFile`
  relative to a pinned folder handle, opening any link (symbolic link,
  junction, cloud placeholder) as itself and refusing it. Names must be one
  plain component (no path, stream or trailing dot), and an opened entry must
  have exactly the requested name, so case and 8.3 short-name aliases find
  nothing. Renames, links and deletes use POSIX semantics, so a file another
  handle has open can still be replaced; a brief hold by another program
  (Defender, the indexer) is retried for up to two seconds. Private folders
  get a protected access list for the user and SYSTEM only, and everything the
  process creates is owned by the user, even when it runs elevated. Writer
  locks are `LockFileEx` on a byte past the end of the file. exFAT and FAT32
  drives work without owners, access lists or hard links: nothing there is
  private, and files there belong to whoever uses the drive. The POSIX calls
  moved to `_posixfs`, unchanged. A Windows CI job runs the seam's tests.
  `model-preserve` now starts on Windows; the rest of the suite follows in the
  next steps.
- First step toward Windows (foxlight-docs#768): every filesystem call the
  stores' safety rests on (opening relative to a pinned folder without
  following links, renames and links between pinned folders, folder listing,
  writer locks, owner-only checks and private folder creation) now goes through
  one module, `safefs`. On macOS and Linux it makes exactly the calls made
  before, so nothing changes; `tests/test_safefs.py` states the guarantees
  every platform must meet and fails if other code bypasses the module.
- Server mirrors announce and share by default (foxlight-docs#767). With a
  public URL, `mirror quickstart`, `init` and the Docker image post the mirror
  card to Nostr relays (`--no-announce-nostr` / `SOVEREIGN_MIRROR_NOSTR=off`;
  `--nostr-relay` / `SOVEREIGN_MIRROR_NOSTR_RELAYS` replace the default
  relays) with no extra confirmation, since serving already publishes the
  address; DHT announcing stays opt-in. They also share held files over
  BitTorrent in Sovereign's own per-file swarms, with the mirror's listing,
  its DHT pointer and a listing card in the peers document and on Nostr
  (`--no-file-torrents` / `SOVEREIGN_MIRROR_BITTORRENT=off`), and share
  matching Pirate Face torrents (`--no-pirate-face` /
  `SOVEREIGN_MIRROR_PIRATE_FACE=off`). The review discloses each. Without the
  BitTorrent component, sharing stays off with a warning. `mirror config`
  changes one choice and keeps other enrolled transports; `mirror transports`
  gains `--file-torrents`; `mirror run --torrent-port` fixes the sharing port,
  which the Docker image publishes (6881 TCP and UDP). The container re-runs
  quickstart at each start, so an existing Docker mirror picks the defaults up
  on upgrade; a command-line mirror keeps its policy until changed. A mirror
  with no public URL still publishes its listing (no listing card), and
  `mirror init` refuses an unavailable sharing request before creating
  anything.
- Still no default upload cap, now hard to miss: the review ends with a boxed
  NO MONTHLY UPLOAD CAP warning giving the exact command, an interactive
  quickstart asks for a monthly cap, `mirror status` reports `uploads` against
  the caps (and `nostr` and `bittorrent` state), an uncapped running mirror
  logs a `mirror_upload_notice` for each further TiB uploaded in a month, and
  the cap settings come first in `mirror.env.example`.
- The desktop switch is now **Also share on Pirate Face**, and Find counts the
  computers sharing a Pirate Face torrent; users no longer see "seed".

- Install docs point at the public 0.37.1 cohort: core 0.37.1, Library 0.33.1,
  Mac build 21, Linux revision 16 (guided setup 0.1.14, graphical setup 0.1.16)
  and `sovereign-mirror:0.37.1`.

- Guided Linux setup 0.1.14 and graphical setup 0.1.16 install revision 16
  (core 0.37.1 / Library 0.33.1), now served by the signed apt channel; package
  pins amd64 32230e5c… and arm64 c28e1358…, documented bootstrap hash 47a14301….

- Pin Sovereign Mac build 21 and Linux revision 16 to the authenticated
  Library 0.33.1 installation archive (sha256 b8ce486e…, source 838b505d; its
  desktop lock carries core 0.37.1 and libtorrent 2.0.14). Native signing,
  notarization, apt publication and qualification remain separate gates.

## 0.37.1

- The Library's Find search line no longer says search works offline while
  Hugging Face or Pirate Face search is on; it names the source that needs the
  internet.
- Sharing now says plainly that sharing over BitTorrent lists the shared models
  on the public BitTorrent DHT under this computer's key, whatever the
  "Announce on the BitTorrent DHT" choice (which covers only announcing the
  mirror's address). The consent line, the "What others can see" step, the
  "Review sharing over BitTorrent" prompt and the sharing status all say so;
  the status no longer reads "Not announced on the BitTorrent DHT" while the
  listing is there. Hugging Face errors name the current controls ("Also
  search: Hugging Face", Settings → Search sources and privacy).

- Install docs point at the public 0.37 cohort: core 0.37.0, Library 0.33.0,
  Mac build 20, Linux revision 15 (guided setup 0.1.13, graphical setup 0.1.15)
  and `sovereign-mirror:0.37.0`.

- Guided Linux setup 0.1.13 and graphical setup 0.1.15 install revision 15
  (core 0.37.0 / Library 0.33.0), now served by the signed apt channel; package
  pins amd64 47a16341… and arm64 3aa1afe7…, documented bootstrap hash b535f7df….

- Pin Sovereign Mac build 20 and Linux revision 15 to the authenticated
  Library 0.33.0 installation archive (sha256 5004dd29…, source 31dbf59a; its
  desktop lock carries core 0.37.0 and libtorrent 2.0.14). Native signing,
  notarization, apt publication and qualification remain separate gates.

## 0.37.0

- After a save, the desktop app may ask once "Help keep this model
  available?": only while sharing is off, and only for a model whose licence
  is on the sharing list. The page read says whether it may ask
  (`keep_available_ask`); `community-asked` records the answer either way, so
  it is never asked again. Answering shares nothing: agreeing opens the
  existing sharing review, and sharing starts only once the person agrees
  there.

- Find reads the listings of computers that share over BitTorrent with no
  address anyone can reach. With swarm downloads on, each Find refresh reads
  up to four due listings (named by listing cards, through each key's DHT
  pointer; receive only, with the listing torrent's metadata checked before
  anything downloads), and keeps only what that key signed: its holdings, its
  torrent list, and the manifests of copies its holdings name (each hashing to
  its identity), within 128 MiB, re-read every six hours. Their copies appear
  in Find with how many computers keep them (`computers`), and a copy only
  computers keep is saved from its file swarms using the listing's signed
  manifest (`held_copy_needs_swarm` until swarm downloads are on).

- Listing cards: how people learn of computers that share over BitTorrent with
  no address anyone can reach. A listing card is signed by the mirror key it
  names (whose DHT pointer leads to that computer's listing), says which copies
  it probably holds (a coverage filter), expires within 14 days and grants
  nothing. A sharing computer publishes its card to Nostr relays (topic
  `sovereign-listing-v1`, under the existing Nostr choice) and in its own peers
  document; mirrors keep the cards they learn and relay up to 32 in their
  peers documents after their mirror cards, where older apps skip them.
  Standalone mirrors read them from relays within their existing round budget.

- A computer sharing files over BitTorrent also publishes its signed listing
  as a small torrent of its own: its holdings, its torrent list, its object
  coverage and the signed manifests of the copies it shares, all signed as
  served over HTTP. A signed pointer to the current listing is stored in the
  BitTorrent DHT under its mirror key (BEP 44, mutable item, salt
  `sovereign.listing.v1`), from the sharing session that already takes part
  in the DHT. So a computer nobody can reach directly can still be found by
  anyone who knows its key. The listing is rebuilt only when what is shared
  changes, or daily so its signatures never lapse; the previous generation is
  kept for readers still fetching it. Reading listings comes next.

- BitTorrent sharing follows the router choice too: when the owner kept
  **Ask my router to open port …** on (and gave no address of their own), the
  sharing session also asks the router to forward its BitTorrent port, so
  people outside can connect to it directly. Turning the choice off, or giving
  an address, stops asking.

- Downloading to a drive formatted exFAT (common for external drives) no
  longer makes the app flash "Sovereign on this computer isn't responding".
  Progress read the download's size on every refresh, and on exFAT under macOS
  that waits for the download's own writes, a second or two each time, until
  the window gave up. Progress now uses the size last read in the background.

- Sovereign's own torrents, one per stored file: the same file gives the same
  torrent on every computer (name = its SHA-256 alone, piece size from
  its size alone, BitTorrent hybrid v1 + v2), so everyone holding it joins one
  swarm whatever else they saved. Mirrors build them by reading each stored file
  in place once, share them from the stored files in one upload-only session
  (no rate limit; egress reserved from the existing daily/monthly allowance,
  pausing when it is reached), and list them in their signed `torrents.json`
  (`"source": "sovereign"`, with the file's SHA-256). Desktop sharing turns this
  on with its consent; the mirror state moves to v8 so older apps refuse it.
  Someone who agreed to sharing before the consent mentioned BitTorrent isn't
  shared that way until they agree to it (the panel asks). Stopping sharing
  counts every byte already sent toward the day's and month's totals.
- Sharing from home: while sharing is on, the app asks the home router to
  forward the mirror's port (UPnP / NAT-PMP, through libtorrent's own port
  mapping), as the sharing consent now says. **Ask my router to open port …**
  turns it off. When the router agrees, the mirror publishes the router's
  outside address and forwarded port, and announces that port on the DHT; a
  refusal, or a provider-shared address (carrier-grade NAT), is said plainly
  and nothing is published. An owner who turned DHT announcements off doesn't
  join the DHT for this. Someone already sharing before this change was told
  the router is never changed, so nothing is forwarded until they choose it in
  the sharing settings. Only a TCP mapping of exactly the mirror's port counts
  (libtorrent's own listener mappings are never published). Tests never touch
  a real router.

- Find reads the torrents community mirrors list (their signed `torrents.json`,
  kept only when the mirror's own card key signed it). A copy a mirror keeps
  and also shares as a torrent gets that swarm as one more source, after
  Hugging Face and the mirrors, used only with swarm downloads turned on;
  every file is still checked against the copy's signed fingerprints.

- Docs no longer claim Intel Mac support: core's `cryptography>=50` has no
  Intel Mac wheels and the installation helper accepts only prebuilt wheels.
  The README's download link and current-release line name Mac build 19 and
  core 0.36.0.

- Install docs point at the public 0.36 cohort: core 0.36.0, Library 0.32.0,
  Mac build 19, Linux revision 14 (guided setup 0.1.12, graphical setup 0.1.14)
  and `sovereign-mirror:0.36.0`.

- Guided Linux setup 0.1.12 and graphical setup 0.1.14 install revision 14
  (core 0.36.0 / Library 0.32.0), now served by the signed apt channel; package
  pins amd64 347769e5… and arm64 d754d3fe…, documented bootstrap hash 133e4362….

- Pin Sovereign Mac build 19 and Linux revision 14 to the authenticated
  Library 0.32.0 installation archive (sha256 d81df1c6…, source 80f8e72f; its
  desktop lock carries core 0.36.0 and libtorrent 2.0.14). Native signing,
  notarization, apt publication and qualification remain separate gates.

## 0.36.0

- Fallback downloads keep the one-copy promise. Pirate Face swarm downloads
  are written in place (libtorrent renames each file to its destination before
  fetching it) instead of copied out of a staging folder; a file's kept Hugging
  Face buffer is released before a mirror or swarm fallback when the drive
  can't hold both, and after a swarm completes the file; a mirror's leftover
  partial is removed before the swarm starts.

- A save needs one copy of the model on disk instead of three, and reads it
  about twice instead of about nine times. Downloads are moved, not copied,
  into the signed store and then into the saved copy (on the same drive;
  another drive falls back to a checked copy), and each step hashes every
  object once before it publishes. `pack(consume=True)` takes each file's
  identity from its reviewed SHA-256 and actual size; `import_preservation(
  consume=True)` hashes every moved object before the tree is published, so
  the separate final check reads only the signed manifest and object sizes.
  The space a save asks for drops from four times the model to the model plus
  5% and 64 MiB. Activity's stages are now Download, Check & sign and Store.

- Hugging Face search in Find is on by default (a choice saved earlier, either
  way, is kept). Nothing is contacted until the person searches: on first
  launch, community mirror lists are read only with the first search words.

- Install docs point at the public 0.35 cohort: core 0.35.0, Library 0.31.0,
  Mac build 18, Linux revision 13 (guided setup 0.1.11, graphical setup 0.1.13)
  and `sovereign-mirror:0.35.0`.

- Guided Linux setup 0.1.11 and graphical setup 0.1.13 install revision 13
  (core 0.35.0 / Library 0.31.0), now served by the signed apt channel; package
  pins amd64 a228c46b… and arm64 3de30683…, documented bootstrap hash 934af14d….

- Pin Sovereign Mac build 18 and Linux revision 13 to the authenticated
  Library 0.31.0 installation archive (sha256 e31793dc…, source 37423b8a; its
  desktop lock carries core 0.35.0 and libtorrent 2.0.14). Native signing,
  notarization, apt publication and qualification remain separate gates.

## 0.35.0

- Running saves report each stage (download, then checking and signing,
  storing and a final check; a catalog save's download check is its own
  stage) with that stage's own work done and total, so progress after the
  download is visible. A fetch's final whole-model check reports a distinct
  `verifying` stage.

- A drive that stops answering can no longer freeze a save. Free-space probes
  run on their own thread and give up after two seconds (reporting the space
  as unknown, one probe per drive at a time), and the Library screen asks the
  drive before taking the owner lock that a running save needs to report its
  progress. Seen with an exFAT library on macOS 26, where a free-space request
  to the FSKit exFAT driver never completed.

- Mirrors can also seed Pirate Face torrents ("Also seed on Pirate Face" in
  Help keep models available; `mirror transports --pirate-face`). Off by
  default. Matching torrents are seeded straight from the stored files after a
  full piece check, never downloading or copying; verified torrents are listed
  in a signed `/.well-known/sovereign/torrents.json`. Mirror ledger v7.

- Install docs point at the public 0.34.1 cohort: core 0.34.1, Library 0.30.1,
  Mac build 17, Linux revision 12 (guided setup 0.1.10, graphical setup 0.1.12)
  and `sovereign-mirror:0.34.1`.

- Guided Linux setup 0.1.10 and graphical setup 0.1.12 install revision 12
  (core 0.34.1 / Library 0.30.1), now served by the signed apt channel; package
  pins amd64 2e411251… and arm64 2d9ee511…, documented bootstrap hash 9f9c8e2c….

- Pin Sovereign Mac build 17 and Linux revision 12 to the authenticated
  Library 0.30.1 installation archive (sha256 d142afdc…, source 639c7291; its
  desktop lock carries core 0.34.1 and libtorrent 2.0.14). Native signing,
  notarization, apt publication and qualification remain separate gates.

## 0.34.1

- Running saves report their reviewed total and the bytes kept from an earlier
  attempt, so the Library can show how much is left.

- Library: one **Settings** area gathers storage (where model copies are kept,
  backup folders), search sources and privacy (Hugging Face search and token,
  Pirate Face search, swarm downloads), a link to sharing settings and the
  theme. The Backups tab and Find's Source and privacy panel move into it.

- Finished Activity entries can be removed (one at a time, or every finished
  entry at once); running work is never touched, saved copies, restored
  folders and backups are kept, and an exported kit file or a failed save's
  working files go with their entry. Removed requests still can't be replayed.
  A saved copy can be removed from the Library after an explicit
  confirmation, unless a running job uses it; it stops being shared unless
  another copy provides the same model.
- A finished save no longer keeps its working folder, which held a full second
  copy of the model (downloaded files and a packed original); leftovers from
  earlier releases are cleared in the background at startup. Removing a copy
  also removes its working folder, and removing a failed save from Activity
  releases the partial store it wrote.

- Large Hugging Face downloads no longer fail after two dropped connections:
  a file keeps resuming while each attempt makes progress, and gives up (to
  mirrors) only after several attempts in a row add nothing, with growing
  pauses between them; timeouts and rate limits (408/429) are retried too. The
  resume buffer lives in the library folder under the file's SHA-256, so
  saving again after a failure continues where it stopped instead of starting
  over (a 30 GB file failed twice at about 10 GB).

- Install docs point at the public 0.34 cohort: core 0.34.0, Library 0.30.0,
  Mac build 16, Linux revision 11 (guided setup 0.1.9, graphical setup 0.1.11)
  and `sovereign-mirror:0.34.0`.

- Guided Linux setup 0.1.9 and graphical setup 0.1.11 install revision 11
  (core 0.34 / Library 0.30), now served by the signed apt channel; package pins
  amd64 bbede318… and arm64 7b196c01…, documented bootstrap hash 6a96850c….

- Pin Sovereign Mac build 16 and Linux revision 11 to the authenticated
  Library 0.30 installation archive (sha256 6ef98d6f…, source 2bc5f8a4; its
  desktop lock carries core 0.34.0 and libtorrent 2.0.14), which adds model
  copies on any drive or NAS and Pirate Face in Find. Native signing,
  notarization, apt publication and qualification remain separate gates.

## 0.34.0

- Model copies can be kept on any connected drive, NAS or folder (Library →
  Where model copies are kept). New saves, downloads in progress, uploads,
  exported kits, restores and published copies' stores use the chosen folder,
  and free space is checked there. Existing copies keep working and can be
  moved: each is read back from the new drive and its signatures checked before
  the original is removed. An unplugged drive stops saving instead of falling
  back to the system drive; a folder marked by another Sovereign is refused.
  The pool **Help keep models available** keeps for others lives there too.

- Find searches Pirate Face (opt-in: search words go to pirateface.co). A model
  on both Hugging Face and Pirate Face shows once with its seed count. Models
  Hugging Face has removed ("Rescued") can be kept from the Pirate Face swarm
  after turning on swarm downloads (peers can see this computer's address):
  only files Pirate Face recorded a Hugging Face SHA-256 for are offered, each
  is checked before it's kept, the save needs the unconfirmed-origin
  acknowledgement, and the copy records it. With swarm downloads on, a Hub save
  also uses a listed torrent as its last source. Swarm receives are
  download-only (no upload slots) and nothing seeds afterwards. A model Pirate
  Face doesn't list can be offered for rescue with a button; nothing is sent
  otherwise.

- Install docs point at the public 0.33 cohort: core 0.33.0, Library 0.29.0,
  Mac build 15, Linux revision 10 (guided setup 0.1.8, graphical setup 0.1.10)
  and `sovereign-mirror:0.33.0`.

- The I2P pilot launcher reports the RPC port it bound at start. A status
  written during shutdown could record Jetty's closed-connector value (-2),
  which failed status validation; this made the native pilot check flaky.
  Pilot runtimes built from the previous launcher are refused as unsupported
  and need rebuilding with `scripts/build_i2p_runtime.py`.

- Guided Linux setup 0.1.8 and graphical setup 0.1.10 install revision 10
  (core 0.33 / Library 0.29), now served by the signed apt channel; package pins
  amd64 15e7ccf3… and arm64 949da3ea…, documented bootstrap hash fa79ef17….

- Pin Sovereign Mac build 15 and Linux revision 10 to the authenticated
  Library 0.29 installation archive (sha256 ae9467bf…, source c300dd6e; its
  desktop lock carries core 0.33.0 and libtorrent 2.0.14), which adds mirror
  holdings in Find. Native signing, notarization, apt publication and
  qualification remain separate gates.

## 0.33.0

- Mirror holdings in Find. Community, bucket and standalone mirrors (and the
  starter mirror) publish a signed list of the copies they keep at
  `/.well-known/sovereign/holdings.json` (`sovereign.mirror-holdings.v1`: name,
  claimed origin repository and revision, format, size, licence, uses; signed
  by the mirror key, short-lived, at most 1 MiB). Crawls keep a list only when
  the card's own key signed it, and search them on the device: one result per
  copy, with every mirror that keeps it. Saving a held copy fetches its
  manifest by content address (no signer needs to be trusted), checks its
  claimed origin against Hugging Face (matches, differs or unconfirmed), and
  downloads every file by hash with the usual mirror fallback, repacked under
  the owner's own key with the provenance recorded in the copy. A copy whose
  origin is not confirmed (unconfirmed or differs) is saved only after the
  owner explicitly acknowledges that (`accept_unconfirmed_origin`), which Core
  requires and the copy records; AGENTS.md's trust rule says so. New
  `mirror_holdings` module; owner controls `held-refresh`, `held-search` and a
  `receive` plan with `origin: mirror`; the gossip reservation grows by the
  holdings reads (72 MiB).

- Install docs point at the public 0.32 cohort: core 0.32.0, Library 0.28.0,
  Mac build 14, Linux revision 9 (guided setup 0.1.7, graphical setup 0.1.9)
  and `sovereign-mirror:0.32.0`.

- Guided Linux setup 0.1.7 and graphical setup 0.1.9 install revision 9
  (core 0.32 / Library 0.28), now served by the signed apt channel; package pins
  amd64 662d5494… and arm64 ce7ad19d…, documented bootstrap hash 74c6c907….

- Pin Sovereign Mac build 14 and Linux revision 9 to the authenticated
  Library 0.28 installation archive (sha256 8ee926d2…, source d8055f4f; its
  desktop lock carries core 0.32.0 and libtorrent 2.0.14), which adds Hugging
  Face search in Find, savable listings without their own file list and an
  optional Hugging Face token. Native signing, notarization, apt publication
  and qualification remain separate gates.

## 0.32.0

- Optional Hugging Face token. Under Source and privacy, a person can add a
  Hugging Face access token for Hugging Face's higher rate limits and for gated
  models they have been granted. Sovereign checks it with Hugging Face
  (`whoami`) before keeping it, stores it in the OS keychain (macOS Keychain or
  Secret Service), and shows only the account name afterwards; it can be
  removed in one step. It is sent only to huggingface.co itself: Hub API
  requests, and the first hop of a download, never a CDN redirect target, a
  mirror, plain HTTP or I2P. It is never written to plans, logs or errors; an
  unavailable keychain means downloads continue without it. New
  `keychain` module (shared with bucket credentials); `transfer.response`
  takes an `authorization` sent only to its exact HTTPS source; owner controls
  `hub-token-set` and `hub-token-remove`; `read()` reports `hub_token` (the
  account name).

- Find searches Hugging Face, not only saved listings. Searching Hugging Face
  is a one-time choice ("Also search Hugging Face?"), because the search words
  go to huggingface.co; it can be turned off under Source and privacy, and it
  works before any registry catalog is loaded. A chosen repository is pinned to
  its current commit. Large files carry their SHA-256 in Hub metadata; the few
  small git files are fetched from that commit, checked against their git blob
  ID and hashed, so every selected file has an exact hash before any download.
  The save then uses the same verification, resume and community-mirror
  fallback as registry saves, and records the model's licence. GGUF
  repositories default to one quant (Q4_K_M when present), its split parts and
  one projector; other repositories skip duplicate encodings of the same
  weights. Every default can be changed in the file review. Gated models are
  shown with a note that Hugging Face asks for access. New core module `hub`
  (`search`, `snapshot`, `exact_hashes`) and `selection.hub_recipe`; owner
  controls `hub-consent`, `hub-search`, `hub-review` and a `receive` plan with
  `origin: hub`.

- Registry listings without their own file list (about half of the current
  catalog, mostly mlx-community) can be saved: Sovereign builds the file list
  for the exact revision the listing pins from Hugging Face's metadata for
  that commit. The registry and Skulk are unchanged. Search rows report
  `file_list` (`registry` or `huggingface`).

- Install docs point at the public 0.31 cohort: core 0.31.0, Library 0.27.0,
  Mac build 13, Linux revision 8 (guided setup 0.1.6, graphical setup 0.1.8)
  and `sovereign-mirror:0.31.0`.

- Guided Linux setup 0.1.6 and graphical setup 0.1.8 install revision 8
  (core 0.31 / Library 0.27), now served by the signed apt channel; package pins
  amd64 00ea5294… and arm64 1cc98f06…, documented bootstrap hash 949d5c30….

- Pin Sovereign Mac build 13 and Linux revision 8 to the authenticated
  Library 0.27 installation archive (sha256 40ddc68b…, source ec4f166a; its
  desktop lock carries core 0.31.0 and libtorrent 2.0.14), which adds catalog
  saves that fall back to community mirrors, signed mirror object coverage,
  resumable Hugging Face downloads with per-save sources and bucket upload
  retries. Native signing, notarization, apt publication and qualification
  remain separate gates.

## 0.31.0

- Bucket uploads survive slow or flaky connections. The bucket client's
  timeout is 300 s (was 60 s), and idempotent requests (HEAD, PUT, DELETE and
  each multipart part) are repeated with exponential backoff, up to 6 attempts,
  after a timeout, a dropped connection or a provider "try again" status (408,
  429, 5xx). Security and validation failures, and multipart create/complete,
  are never repeated. This replaces the local retry wrapper used for the
  starter mirror.

- Hugging Face downloads resume. A save writes each file to `<file>.partial`
  and, when a transfer drops or the origin errors, retries once with an HTTP
  range from the verified prefix (re-hashed, so the finished file is still
  checked in full). A refusal (4xx, including 429) goes straight to the mirror
  fallback. Each finished save records which sources supplied its files
  (beside the journal, so older versions still read it), reported as
  `sources` on the job.

- Mirrors publish signed **object coverage** (`/.well-known/sovereign/objects.json`,
  `sovereign.mirror-objects.v1`): a Bloom filter of the file hashes they serve,
  signed by the mirror key and short-lived like a card, kept separate so strict
  card readers are unaffected. Community, persistent and bucket mirrors (and the
  starter publish script) write it. Crawls keep coverage only when the card's key
  signed it, and a catalog save that falls back asks mirrors claiming the file
  first, then seeds, then other known mirrors. HTTP mirrors answer `HEAD` for
  served files without charging the upload allowance.

- Saving from Find falls back to mirrors. Hugging Face is still tried first; if it
  can't provide a file, Sovereign fetches the same file by its signed SHA-256
  from the starter mirror and mirrors it already knows (HTTPS, public addresses
  only), verified before it is kept. Activity shows "Getting a file from
  community mirrors…", and a save no source can supply fails plainly with
  `origin_unavailable`. New `transfer.fetch_object` fetches one object by hash
  from a list of sources.

- Install docs point at the public 0.30 cohort: core 0.30.0, Library 0.26.0,
  Mac build 12, Linux revision 7 (guided setup 0.1.5, graphical setup 0.1.7)
  and `sovereign-mirror:0.30.0`, and name the 0.30 buttons.

- Guided Linux setup 0.1.5 and graphical setup 0.1.7 install revision 7
  (core 0.30 / Library 0.26), now served by the signed apt channel; package pins
  amd64 8bb8da99… and arm64 8045ccf9…, documented bootstrap hash 05979b41….
  The setup's closing message uses the 0.30 button names.

- Pin Sovereign Mac build 12 and Linux revision 7 to the authenticated
  Library 0.26 installation archive (sha256 20f5b71a…, source e09221be; its
  desktop lock carries core 0.30.0 and libtorrent 2.0.14), which adds the
  starter mirror fallback and starter collection, plainer first-time wording
  and registry card licences. Native signing, notarization, apt publication and
  qualification remain separate gates.

## 0.30.0

- Catalog updates also fetch the registry's signed card-licence file
  (`v1/card-licences.json`), checked offline against the retained signed
  targets. Listings and the save review show that licence when the card names
  none, and saving writes it into the saved copy's own signed record, so
  "Help keep models available" can share it without the registry. The
  registry publishes the file separately from catalog metadata, so it needs
  no Skulk release. A companion from another repository never inherits it, a
  licence the card names itself still wins, and a missing or unusable file
  never blocks a catalog update.

- Catalog browsing without a search or chosen use lists saveable chat models
  first (`result_order`), then the rest smallest first.

- A card that names no licence takes the licence its signed catalog metadata
  records (the registry's `license`), both in the save review and when Help
  keep models available decides what may be shared. The evidence travels in
  the backup's retained registry proof, so sharing decisions stay offline.
  A genuinely unknown licence now reads "Licence not named".

- The shipped starter (seed) mirror list now names `https://starter.foxlight.ai`,
  Foxlight's R2 bucket mirror of the starter collection. It is contacted only
  after a receive's own and discovered mirrors fail.

- The starter collection: a signed, one-time import list of the open models
  the community runs most, chosen by sustained interest (Hugging Face base and
  conversion downloads, Ollama and LM Studio). There are three tiers, each
  including the smaller ones: small (default, about 10.6 GB), standard (about
  78 GB) and large (about 310 GB), all builds that run on any platform. The
  Apple-only builds (MLX 4-bit Qwen3.8 27B and Gemma 4 E4B, and the MLX
  Parakeet checkpoint) are an opt-in Apple add-on: entries
  carry a strict `format` (`gguf` or `mlx`), and `--formats gguf,mlx`
  (`--starter-formats`, `SOVEREIGN_MIRROR_STARTER_FORMATS`) adds them for the
  selected tiers; the review shows the add-on's size. Its 38 recipes in `examples/recipes/starter/` pin exact revisions
  and every file's SHA-256. They carry the base model's LICENSE, NOTICE and
  usage policy, added from pinned sources where a conversion ships none,
  including the Gemma Terms of Use with its NOTICE line and Prohibited Use
  Policy, the Llama licences with "Built with Llama", and CC BY attribution.
  Licences are resolved from the base model, and a conversion whose tag
  disagrees is refused. Llama 3.1/3.2, Gemma 3, SDXL and XTTS v2 sit behind the
  acceptance gate. `mirror import-starter` verifies the list
  (`sovereign.starter-list.v1`, DSSE-signed, pinned by `--expected-list-id`),
  shows one review of models, licences, gates, signing keys and total size
  against the disk budget, needs consent, then retains each bundle as an
  ordinary local selection. Gated licences need exactly the reviewed
  acceptance (`--accept-terms`, `--accept-starter-terms`,
  `SOVEREIGN_MIRROR_STARTER_ACCEPT_TERMS`), recorded first. Re-running is
  idempotent, removed models are never re-imported, and nothing published
  later can stop or change an imported copy. `mirror quickstart --starter-list`
  (where `--collection` is now optional) and the container's
  `SOVEREIGN_MIRROR_STARTER_LIST`, `_LIST_ID` and `_TIER` opt in.
  `scripts/build_starter_collection.py` checks every pin against the Hub
  without downloading weights, then packs, signs and publishes the collection
  to a bucket mirror. `scripts/derive_starter_signals.py` recomputes the
  interest signals each quarter and proposes a diff, with promotion after
  three months on two signals and demotion after two weak quarters; operators
  choose what to import. Not legal advice; operators are responsible for
  their jurisdiction.

- Starter (seed) mirrors are now only a fallback. A receive first contacts
  just its approved or signed hints and the mirrors its private directory
  already knows; it reads seeds' peers documents, or tries seeds as sources,
  only after all of those failed for that manifest (or there were none). Before,
  unscored seeds were offered and asked up front, showing every receiver's IP
  address to seed operators even when the named mirrors worked. The CLI
  receives and the app's Library receive follow the same rule. Bounds are
  unchanged (`max_sources`, the HTTPS policy, crawl caps and one deadline for
  the whole receive). With `--operation-id`, the fallback stage is fixed once
  beside the receipt (`.operations/<id>.fallback.json`) and extends the same
  bound request, so a resume reuses it and never trips the changed-request
  check. Each fallback is noted in the private directory's `fallbacks.json`
  and listed by `mirrors list` as `starter_fallbacks`. `--look-further` is
  unchanged. New API: `mirror_directory.plan_fallback`,
  `MirrorDirectory.read_fallbacks`/`note_fallback`,
  `transfer.SourcesExhausted`, `fetch(..., request_sources=...)` and
  provisional child controls (`OperationControl.fork(provisional=True)`,
  `resume_after`, `settle`, `conclude`). Progress observers, including the
  Library and `--progress`, never see the primary stage's failure as terminal;
  only the receive's final outcome is. The caller's control always ends with that real
  outcome (stage, bytes, commitment, error code), including when the primary
  stage was final or planning failed. Without `--operation-id` both stages
  share one in-memory `max_bytes` allowance. A failure of the receiver's own
  storage (full disk, failed write or sync) now raises
  `operations.StorageFailed` (`storage_error`) at once instead of counting
  against the source being read, so it never triggers the fallback.
  The fallback stage gets only what is left of the receive's deadline: its
  seed crawl and fetch cut every request timeout to that remainder, and with
  none left no seed is contacted. Nested crawls, spot checks, discovered
  fetches and manifest reads likewise never run past a deadline their
  control already carries (`OperationControl.deadline_after`).
  A named receive's fallback stage keeps the primary stage's unused durable
  reservation in the same process (`ledger.CreditCarry`), only while the
  receipt on disk is unchanged; reservations are still never refunded.
- Publish Sovereign Mac build 11 (core 0.29 / Library 0.25): Developer ID signed
  and Apple notarized (app 7504d452…, DMG 5cfd0510…), DMG f97edfe6… and ZIP
  2dbbc527…. Install docs, download pages and the mirror deploy files now point
  at core 0.29.0, Library 0.25.0, Mac build 11 and the 0.29.0 mirror image.

- Guided setup 0.1.4 and graphical setup 0.1.6 install Linux revision 6
  (core 0.29 / Library 0.25), now served by the signed apt channel; package pins
  amd64 61d9198e… and arm64 31fe8dde…, documented bootstrap hash 5f3c50b5….

- Prepare Mac build 11 and Linux revision 6 from the authenticated core 0.29 /
  Library 0.25 installation archive (sha256 8c7b1030…, source d66ab33f), which
  adds one-switch sharing for Skulk, licence families and opt-in upload caps,
  advisory catalog withdrawal, the Hetzner preset and bucket fixes. Native
  signing, notarization, apt publication and qualification remain separate gates.

## 0.29.0

- Catalog withdrawal is now advisory: no catalog publisher, Foxlight
  included, can take down a mirror's copies. Catalogs are discovery, not
  authority. When a followed catalog stops listing a retained copy, the mirror
  keeps serving it. It records which source withdrew it, the exact catalog ID
  and when, and `mirror status` lists it under `withdrawal_advisories` with the
  `mirror block` command for that copy. Takedown stays with each operator:
  `mirror block` is immediate and persistent. `mirror config
  --follow-withdrawals on` (also on `mirror quickstart` and
  `SOVEREIGN_MIRROR_FOLLOW_WITHDRAWALS` in the container) is an opt-in, off by default, that restores the
  previous behaviour with its safeguards. It is reviewed policy and clears the
  restart grant. The new `mirror acknowledge` records that you reviewed an
  advisory, and that copy then keeps serving even with following on.
  `mirror unwithdraw` is a deprecated alias. Discovery is unchanged: a
  withdrawn entry is not newly admitted or fetched. **Upgrade:** a ledger's old
  `withdrawn: true` receipts are read as advisories, so those copies serve
  again unless you block them or follow withdrawals. The first write after
  upgrade stores the new form and logs a warning listing them. Earlier releases
  refuse a ledger with an advisory or the setting.

- Licences come in one canonical, versioned family definition
  (`foxlight_model_preservation.licences`, `licence_families_v1.json`). The
  defaults follow Hugging Face: Permissive, Attribution, Copyleft, Responsible
  AI, a new Non-commercial family (switch it off for a commercial mirror) and
  makers' own terms that allow redistribution (Llama 2 to 4, Gemma 1 to 3,
  Qwen, Tongyi Qianwen) are on. Grok 2, DeepFloyd IF and Apple's research
  licence stay off because we couldn't confirm they allow redistribution. Llama
  3.2 and Llama 4 have their own switches and an EU notice. Unknown, "other"
  and blank licences still never match. Policies saved earlier keep their
  exact licence lists. This is not legal advice; operators are responsible
  for their jurisdiction.

- Keeping or downloading a model whose licence has use restrictions or
  conditions to pass on (or can't be identified) now asks, as Hugging Face's
  gated models do, for an explicit "I accept these terms" after showing each
  licence's name, a plain summary and a link to its full text. Sovereign
  refuses a start without exactly that acceptance (`terms_acceptance_required`)
  and records it in `terms-acceptance/<job>.json` before any download. Receive
  plans carry a `terms` review. Plain permissive licences need no tick.

- Upload caps are opt-in and off by default for the desktop community mirror,
  the CLI persistent mirror, quickstart and the container. "No cap" is `None`
  in the community policy (`sovereign.community-mirror.v2`) and the mirror
  ledger (`foxlight.mirror-state.v6`); uploads are still counted, but never
  refused or answered with 503 for volume. Pass `--egress-daily none` (or the
  `none` environment value) to remove a cap. Stored policies and ledgers keep
  the caps they have; older releases refuse the new formats rather than
  misread them. The disk budget and the daily download budget stay bounded.

- The persistent mirror can keep a standing intake policy (`mirror config
  --share all|chosen --licence-families ... --licenses ...`, `mirror
  withhold`/`release`). The restart grant covers the policy as a whole, so
  retaining a newly matching public copy keeps the grant; changing the policy,
  or adopting one on an existing mirror, clears it and needs fresh consent.
  Withholding a copy only narrows and never clears the grant.

- `mirror quickstart` is now all or nothing on an existing mirror. It checks
  the settings, the source's bootstrap ID, disk admission under the new budget
  and the grant length before writing anything, and restores the previous
  ledger if a later step still refuses. A refused reconfiguration (for example
  a new source with a disk budget below what is already retained) previously
  cleared the restart grant, so the existing service could no longer resume.

- Add an optional hardened systemd system service for the headless mirror,
  `deploy/mirror/sovereign-mirror@.service`, for always-on Linux servers and
  NAS boxes without Docker. It runs as the unprivileged `sovereign` system
  account from `/opt/sovereign/current`, keeps state in
  `/var/lib/sovereign/mirrors/<instance>` and cannot see home directories or
  write outside its state. `deploy/mirror/install-system-service.sh` sets it
  up as root, refusing an unauthenticated release archive. The container and
  the per-user unit are unchanged; the docs now compare what each of the three
  options isolates.

- The Amazon S3 bucket preset takes an optional public address, such as a
  CloudFront distribution in front of a private bucket (Origin Access
  Control). Uploads still go to S3; the setup check downloads through that
  address, so **ready** proves the whole CDN path. It must be a plain
  `https://` address (`bucket_public_url_invalid` otherwise). Left empty, the
  public bucket's own address is used as before. Presets now say which
  answers are optional.
- The Cloudflare R2 preset takes an optional jurisdiction (`eu`, `fedramp` or
  `us`) and uses that jurisdiction's S3 endpoint,
  `https://ACCOUNT_ID.JURISDICTION.r2.cloudflarestorage.com`. Nothing new is
  stored: the jurisdiction is part of the saved endpoint.
- The Cloud storage panel lists the models the bucket serves (name, manifest
  ID, size, upload time) from the app's own records, and **Export
  verification info** saves the ordinary one-file handoff for each one: the
  signed manifest, its signer's public trust profile and the bucket's public
  address, with no keys or local paths.
- The bucket state records upload times as `sovereign.community-bucket.v2`.
  A state without them is still written as version 1, unchanged; older
  versions refuse a version 2 file rather than misread it.

- Add a Hetzner Object Storage bucket preset (`hetzner`): the location code
  (`fsn1`, `nbg1` or `hel1`) gives the endpoint, signing region and public
  address. A bucket target saved with it is not readable by older versions.

## 0.28.1

- The mirror's default standing restart grant (quickstart, the container's
  `SOVEREIGN_MIRROR_GRANT` and `--resume-for`) is now 180 days, up from 90.
  The 366-day cap is unchanged.

- Publish the headless mirror image to
  `ghcr.io/foxlight-foundation/sovereign-mirror:VERSION` for each core release
  tag, with a signed build provenance attestation bound to that tag (the first
  is 0.28.1). `compose.yaml` now pulls that image by default and
  `SOVEREIGN_MIRROR_IMAGE` pins a verified digest; `up --build` still builds the
  checkout.

- Publish Sovereign Mac build 10 (core 0.28 / Library 0.24): Developer ID
  signed and Apple notarized (app 088a3489…, DMG 995d3735…), DMG d02c319a… and
  ZIP c116c0f5…. Download pages now point at build 10.

- Guided setup 0.1.3 and graphical setup 0.1.5 install Linux revision 5
  (core 0.28 / Library 0.24), now served by the signed apt channel; their
  package pins are amd64 7af93ed5… and arm64 16738ce7…, and the documented
  bootstrap hash is 29a601e8….

- Prepare Mac build 10 and Linux revision 5 from the authenticated core 0.28 /
  Library 0.24 installation archive (sha256 49c28e28…, source b3e5511a), which
  adds cloud bucket mirrors, a public address and DHT/Nostr choices in setup,
  downloads that use discovered mirrors and the bundled BitTorrent DHT binding.
  Native signing, notarization, apt publication and qualification remain
  separate gates.

## 0.28.0

- Threads of one app now take turns on a mirror's ledger instead of refusing
  each other. Bucket uploads charging the upload limits could otherwise make
  the mirror record a spurious failure and briefly stop serving a healthy
  model, which also withdrew it from a connected bucket. Separate processes
  are still fenced by the file lock.

- Help keep models available says how the mirror is found. Setup adds an
  optional public address (HTTPS preferred, plain HTTP warned) and toggles for
  announcing on the BitTorrent DHT and publishing to Nostr relays. Both stay on
  by default, but each now says before consent that it publishes this
  computer's address publicly as a Sovereign mirror and is not anonymous, and
  the consent line names the announcements that are on. The status reports
  `dht_available`, `dht_announcing`, `nostr_publishing` and the reasons when
  either is not announcing. **Check address** fetches the public address's
  peers document from this computer only, labelled as a best-effort check. The
  DHT now announces only while something is shared. A consent given before
  this disclosure keeps sharing but announces nothing on the DHT or Nostr
  until the owner reviews **Choose how people find this computer**; the
  review is recorded beside the policy, which keeps its format.
  A public address with an unusable port is refused; one stored earlier is
  set aside and reported rather than breaking the status, and the address
  check stops at its deadline however slowly the endpoint answers.
- Bundle the BitTorrent DHT binding in the desktop profile. The Library's
  `desktop` extra is now `foxlight-model-preservation[bittorrent]==<core>`, so
  `requirements-desktop.lock` and the Mac and Linux apps built from it include
  libtorrent 2.0.14 and the community mirror's DHT rendezvous can run. Turning
  on Help keep models available then also announces a reachable mirror on the
  public BitTorrent DHT, which reveals this computer's public IP address and
  mirror port as a Sovereign mirror to anyone who looks; it is not anonymous.
  The Mac wheelhouse now selects libtorrent's macOS 14.0 build and the Mac
  builder refuses bundled native code that needs a newer macOS; the DHT binding
  is not supported on macOS 13. Linux needs no new apt dependency. Both
  builds ship libtorrent's upstream BSD-3-Clause notice (v2.0.14 `LICENSE`).
- Help keep models available can keep a copy in the owner's own cloud bucket.
  Connecting checks upload and anonymous public download before anything is
  saved; keys go only to the OS keychain. Shared models upload as soon as they
  join, withheld ones are withdrawn, and turning sharing off withdraws them all.
  The mirror's signed card then points at the bucket, so a computer behind a
  router is still discoverable. Disconnecting forgets the keys and leaves the
  bucket's contents alone.
- Receives now use discovered mirrors. `fetch`, `fetch-invitation`,
  `source-fetch` and `handoff-fetch` read the peers documents of the mirrors they
  already use, then add up to eight mirrors whose cards claim the model (sampled
  at random within score bands) and not-yet-scored seeds, after the explicit or
  signed hints. Discovered sources pass the receiver's policy (HTTPS only unless
  `--allow-http`, no private routes unless `--allow-private`, bounded
  `max_sources`), never affect trust, and are scored by what they delivered.
  `--no-discovered-mirrors` opts out. A resumed `--operation-id` keeps its
  sources. Receiving still never contacts the DHT or Nostr relays unless
  `--look-further` is given, which discloses the computer's IP address to
  strangers. Add `model-preserve mirrors list|import|export|crawl` for the
  private directory and an untrusted, currently empty seed list
  (`resources/seed-mirrors.json`, extendable with `--seed-mirrors`). The app's
  source and handoff receives use the same path and score what they used.
- Prepare Mac build 9 from the authenticated public core 0.27 / Library 0.23
  installation archive, which adds Help keep models available. Native signing,
  notarization and publication remain separate gates. The publication record
  pins the Apple-accepted, stapled DMG and ZIP for the native release lane.
- Publish Linux revision 4 from the same core 0.27 / Library 0.23 archive and
  pin guided setup 0.1.2 and graphical setup 0.1.4 to its attested packages.

- Add bucket mirrors (`bucket`). A public-read bucket at Cloudflare R2, Backblaze
  B2, Amazon S3, Wasabi or any S3-compatible service becomes a complete mirror
  with no server or open port. Provider presets need only a few answers; keys
  live in the OS keychain and never in files or logs. A setup check proves
  upload and anonymous public download before anything is shared. Uploads
  verify every object first, skip what the bucket already holds, use multipart
  for large files and publish the signed manifest last. Private archives are
  refused. Requests use AWS Signature Version 4 from the standard library.

- Make a headless public mirror a one-command job. `mirror quickstart` reads one
  strict, versioned collection file (`sovereign.mirror-collection.v1`: source,
  expected bootstrap ID, model trust and terms), prints a single review and,
  after typed or `--yes-i-consent-to-public-serving` consent, runs init, follow
  and grant-resume. `--plan-only` changes nothing.
- Add `deploy/mirror/`: a multi-arch (amd64/arm64) image with hash-locked
  dependencies and the `bittorrent` extra, and a compose file with Caddy
  automatic TLS (access log off) in front of a loopback mirror. Without the
  consent variable the container is plan-only and serves nothing. A CI workflow
  builds the image without pushing; publishing and signing are not set up yet.
  The systemd unit is now a user unit whose paths match the installer.
- Mirror sizes accept binary units (`500G`, `2T`); `--name` defaults to the host
  name; `grant-resume --for 365d` keeps the 366-day cap; `--bind` also accepts
  `::` and `::1`. The per-model limit now defaults to the disk budget less
  headroom instead of 20 GiB.
- Add `mirror config` for name, budgets, bind, port, serving window, refresh and
  announcement. Any effective change clears the restart grant.
- Ingress and disk budget refusals are now deferred and retried automatically
  in a later cycle, without new contact until the budget could admit them and
  without refunding or double-charging reservations. Other failures still need
  `mirror retry`, which can now `--adopt-source-grant` after a re-follow.
- A selection withdrawn from every current followed catalog stops being served
  automatically (bytes are retained); this is the takedown path. Withdrawal
  persists until a current catalog relists the model or `mirror unwithdraw`,
  even if the withdrawing catalog later expires. An expired or unreachable
  catalog is availability, not withdrawal.
- `MirrorDirectory.spot_check(max_checks=...)` and `nostr.find_cards` /
  `publish_card(max_bytes=...)` add optional bounds (defaults unchanged), so a
  gossip round's reads stay within its ingress reservation.
- With `--public-url`, a CLI mirror signs a mirror card with its own key, serves
  `/.well-known/sovereign/peers.json` and gossips like the desktop community
  mirror. Nostr publishing and DHT announcing are separate opt-ins that require
  acknowledging that they publish the address. Serving is not anonymous.

## 0.27.0

- Add Nostr relays as a discovery channel (`nostr`). Mirrors publish their
  signed cards as replaceable kind-30471 events to several independent relays,
  and clients query any relays they choose. Events are checked with BIP340
  (validated against the official test vectors) and the card inside is still
  verified with its own mirror key, so relays can drop cards but not forge them.
  The app's mirror publishes and reads when reachable and `publish_nostr` is on,
  to `wss://` relays it can change. No new dependency is required.
- Add the BitTorrent DHT rendezvous (`mirror_rendezvous`, optional `bittorrent`
  extra). Mirrors announce their HTTP port under one well-known key on the public
  mainline DHT, so a client with no contacts can find a first mirror and then
  follow signed peers documents. The app's mirror announces only when reachable
  and `announce_dht` is on, re-announces every 15 minutes, and uses lookups to
  find other mirrors. UPnP, NAT-PMP and local service discovery stay off.
- Add decentralized mirror discovery. Each mirror signs short-lived,
  self-certifying mirror cards (addresses plus a Bloom filter of what it holds)
  with its own mirror key, and serves `/.well-known/sovereign/peers.json` with
  its card and the peers it has itself spot-checked. Clients keep their own
  scored directory, crawl outward from any mirror they know, sample untrusted
  candidates at random, and fetch from whichever deliver verified bytes
  (`mirror_directory.fetch_discovered`). The app's community mirror announces
  itself when reachable (a declared `public_url` or a public address), gossips
  every 15 minutes over public routes only, and learns from the mirrors a user
  already approved when downloading. No mirror list is required.
- Add **Help keep models available** to the desktop owner: one long-lived
  mirror of every backup whose licence is in one permissive, widenable policy
  (Apache-2.0, MIT, BSD and OpenRAIL-M by default; licences come from the backup
  or its original model card). New backups join on their own, there is no hour
  limit, and serving resumes after a restart under one standing, revocable
  consent. Upload caps still apply. A backup with no identifiable licence stays
  private. Withholding or turning it off blocks serving and deletes nothing.
- Link immutable store objects instead of copying them when publishing and
  mirroring on the same filesystem, so sharing a backup needs almost no extra
  space. Ordinary verified copies remain the fallback.
- Make public copies network PMF archives (`foxlight.public-preservation.v1`)
  whose identity depends only on the public selection, never on its signer.
  People who share the same model under the same terms converge on one identity,
  so their mirrors serve each other's recipients. The desktop app receives public
  PMF archives directly, and a received public copy can be shared again under
  its exact identity with no new publication.
- Carry draft PMF archives natively over the network. Fetch, invitations and
  handoffs, persistent mirrors (retain, follow, serve, prune, recovery and kit
  export), HTTP seeding, IPFS sessions and BitTorrent export dispatch on the
  signed payload type, with no conversion into another identity. PMF source
  documents travel and verify as objects. Public intake on every member is still
  required, so private backups are never served unchanged.
- Prepare Mac build 8 / Linux revision 3 from the authenticated public core 0.26
  / Library 0.22 installation archive. Native signing/publication and signed apt
  indexes remain distinct gates. Require the new first-launch controls during
  native Linux qualification and use their recovery-kit entry for GUI recovery.

## 0.26.0

- Expose saved-copy public verification instructions without granting trust or
  returning private keys. Keep original card and provenance bytes unchanged.
- Include the existing conservative working-space reserve and observed free
  space in independent download reviews; enforce the same reserve again in the
  worker. No lower-space or integrity bypass is added.

- Align the Mac build 7 and Linux revision 2 recipes with authenticated public
  core 0.25.0 / Library 0.21.0 bytes and their exact source revision. Native
  signing, publication and installed-app qualification remain separate.
- Handle automatically removed AppleDouble metadata while replacing generated
  Mac console stubs. Keep unexpected-directory refusal.

## 0.25.0

- Start independent Find with complete signed selections ready for review, while
  keeping every supported signed listing inspectable and showing honest counts.
- Offer explicitly reviewed alternate HTTP routes from followed sources for the
  same exact manifest. Keep supplier statements and the selected model-key policy
  separate; recheck statements before networking. Cached hints imply no health or
  independent custody. Protected/peer routes never become implicit gateways.
- Show metadata connection choices before contacting HTTP mirrors; retain separate
  local-network, capture-key, byte-limit and private-receiving decisions.
- Keep original already-public payload identities when defaults were omitted,
  preserve selected Linux folder whitespace, and return to actual visited Sharing
  and source-result page offsets.

- Add independent Horizon backup folders, complete recovery-kit readback and
  standalone `kit-verify`; pin the original destination and refuse missing mounts,
  changed markers, replacement folders and overwrite attempts. Forgetting a
  destination keeps its files; no automatic retention or deletion is added.
- Open HTTP sharing files offline in the independent app, retaining separate
  exact-copy key acceptance, connection permissions and verified PMF custody.
- Prepare separate public copies through the existing public-only projection,
  preserving original card extensions and signed evidence. Require separate
  consent for finite HTTP mirror sessions, retain durable upload accounting and
  expose a recipient handoff only after verified serving selection. Stop keeps
  copies; restart opens no listener. Native peer sharing remains separate.
- Decode original cards for public-content review without changing signed bytes;
  keep large proofs outside compact controls and reject changed preview metadata.
  Fence abandoned backup reviews, report selected-drive space, keep Linux pickers
  alive for bounded interaction and terminate them on cancellation/quit.
- Refuse native peer policies in HTTP-only app sessions, permit a separately
  reviewed IPv4 route for isolated LANs, and withdraw handoffs on deselection.
- Drain accepted backup review/setup calls before releasing owner exclusivity;
  page long Unicode destinations, refuse broader mirror selections, and expose
  explicit interrupted-staging cleanup while retaining all saved copies.
- Advance only the independent owner's private journal to v2, retaining validated
  prior metadata. Signed card/archive/kit formats and trust roles are unchanged.
- Add a narrowly scoped native Mac backup-folder picker and Linux picker
  dependency; preserve correct `.foxhandoff` filenames in native save dialogs.

- Preserve complete signed selections with vision/audio/video metadata, named
  projectors, video companions and same-repository draft/active MTP files.
  Refuse missing or size-conflicting companions before downloading; keep whole
  external repositories without complete understood maps unsupported.
- Share one exact source/revision/path file map between review and download,
  keeping original cards, extensions, registry proofs and recovery identities.
- Show legacy reference-audio inputs and video soundtracks without inventing
  transcription, audio understanding or independent music-generation features.
- Target native Mac build 6 at the attested core 0.24 / Library 0.20 cohort,
  bringing the Sovereign Horizon interface to the native app. Native signing,
  installation and publication remain separate from this recipe update.
- Target native Mac build 5 at the attested core 0.24 / Library 0.19 cohort,
  including multimodal descriptions, declared input/output direction and
  selected-file caveats. Native signing, installation and publication remain
  separate from this recipe update.

## 0.24.0

- Describe model uses and input/output direction from complete captured tasks,
  structured capability claims and modalities, including image-text-to-text,
  reasoning and video understanding. Do not infer capabilities from model names
  or turn text compatibility flags on embedding models into chat support.
- Include the exact selected card’s signed-catalog sidecar in local Find/review
  and saved-copy search. Retain claim source and selected-file limitations; a
  repository projector inventory is not proof it is in a selected download.
- Read original retained-card documents up to the existing 8 MiB metadata limit
  for optional descriptions, accommodating normal publication proofs above the
  former 512 KiB preview limit. Keep 1,536-byte display summaries, complete
  original objects, archive identities, trust checks and owner journals unchanged.

- Target native Mac build 4 at the attested core 0.23 / Library 0.18 cohort,
  including the human-centered browsing, metadata and recovery interface. Native
  signing, notarization, installation and public final-container publication
  remain separate from this recipe update.

## 0.23.0

- Expose the bounded pure model metadata projection for hosts with installed cards
  that lack portable envelopes or pinned revisions. No card identity or trust is
  manufactured, and original metadata remains unchanged.

- Add bounded descriptive views of preserved PMF metadata and original retained
  cards for the independent Library. Keep descriptions, tasks, origin, license
  attribution, text context and runtime notes separate from verification and
  execution authority. Unknown profiles stay opaque; original objects and the
  versioned owner journal are unchanged.
- Support local everyday-purpose search and filters in the saved registry
  catalog. Bound descriptive responses inside the existing control-plane limit
  with exact forward pagination. Display reads fetch no weights or metadata.
- Expose the actual active operation stage for plain-language progress; retain
  explicit starts, per-copy key acceptance and complete export/restore checks.

## 0.22.0

- Follow independently reviewed HTTP(S) source bootstraps and offline caches from
  the independent local owner. Keep explicit authenticated updates, local search,
  model-metadata inspection and copy-scoped key acceptance separate.
- Preserve complete source-fed models and companions into PMF, pinning the
  original signed wrapper and reviewed mirror routes before any object fetch.
  Keep durable cancellation/history and no automatic network replay or sharing.
- Retain public original-capture key candidates, thresholds and revocations in
  the optional `foxlight.preservation-source-keys.v1` PMF profile. Default
  conversion identities remain unchanged; old generic PMF readers preserve the
  optional record. Reverse conversion still requires independent original trust.
- Add `pmf-import-preservation --retain-source-keys` and preserve the candidate
  record in a reverse-conversion sidecar. Never turn embedded keys into authority.
- Add relocatable bundled Mac commands and a separate final-container verification
  and attestation publication lane. Python releases and recipes do not themselves
  publish a signed native app. Existing archive/kit identities remain unchanged.
- New source job kinds require the updated independent owner for Activity history.
  Older owners refuse unknown journal records; this does not invalidate portable
  archives or authorize resetting local state during a downgrade.

## 0.21.0

- Add the independent Sovereign local owner: authenticated preset discovery,
  offline search, exact complete model/companion downloading and private PMF
  custody without Skulk, a managed SDK, GPU or account. Retain all original card
  data and signed registry evidence, including unknown properties.
- Journal finite work before starting; never replay downloads after restart.
  Keep completed receipts in paginated private history with durable request
  bindings. Explicit input-transfer cleanup keeps originals, saved copies and
  kits, and refuses transfers needed by active imports.
- Preserve exact reviewed kit signature wrappers and capture thresholds during
  fresh-owner import/restore. Check publication freshness against observed TUF
  rollback floors. No model execution or sharing starts automatically.
- Add the two-wheel public desktop installation profile. The Library archive
  includes its exactly pinned core from the same release source, separate hashed
  dependency locks, normal/offline installation and SDK-free local-host checks.
  Existing v1 core installation records and model/archive wire formats remain.

## 0.20.0

- Save source-fed mirror intake's original authenticated signed wrapper privately
  before receiving objects. Pin its exact bytes, source/catalog/entry attribution,
  independently selected trust/terms and original transfer allowance. Retry uses
  that wrapper rather than replacing provenance from an available supplier.
- Extend offline inspection/recovery and explicit operator prune to these
  unfinished source copies. Complete bytes can recover after source/catalog loss;
  partial, corrupt, changed-authority and removed selections refuse. Shared objects
  remain protected by other unfinished selections; no deletion or sharing is
  automatic. Existing recovery kits and signed archive identities stay unchanged.
- Require owner-state v5 for source metadata custody so older mirror owners refuse
  instead of ignoring partial source references during deletion. Existing v1-v4
  wire/policy identities stay unchanged; local/native/HTTP configuration cannot
  downgrade v5. Legacy unattended restart requires a renewed explicit grant;
  ordinary manual startup can upgrade before any listener/worker starts.
- Add `transfer.inspect_envelope` and optional exact original-wrapper fetch.
  Supplied metadata is reauthenticated before any objects; a different valid
  destination wrapper refuses rather than stripping its existing signatures.

## 0.19.0

- Add explicit offline `mirror recover` and its cancellable embedding API for
  complete pending copies after an interrupted intake/receipt. Authenticate
  original model keys, exact identity and all public terms; verify every actual
  object before promoting. A retained local intent can restore the unchanged
  original signed wrapper after publisher/input loss.
- Keep missing/corrupt/removed copies unpromoted, preserve block/pin/policy and
  accounting, and clear restart permission after pending recovery. This starts
  no networking or sharing, enrolls no keys, deletes nothing and does not bypass
  separate recipient, registry or runtime trust. Library pending-copy adoption
  remains separate from its released retained recovery-kit controls.

## 0.18.0

- Inspect exact retained mirror state independently of catalog/application
  receipts or pagination with `mirror selection`. Corrupt/unavailable state
  refuses instead of appearing empty. `mirror inspect` authenticates original
  signed metadata and complete card/companion terms without scanning weights;
  a pending local intent is metadata, not proof of complete payload bytes.
- Export a complete retained copy with `mirror export-kit` and the reusable
  standalone recovery API. Original wrapper bytes, every opaque card/companion
  and candidate public trust survive; every object is verified while copying
  into an atomic, non-overwriting kit. Existing serving need not stop. No new
  signer, network, runtime or recipient trust authority is granted.
- Let enrolled hosts optionally pin the source store's device/inode during kit
  export, refusing a replaced directory before reading its metadata or objects.
  This changes no signed archive/kit format or existing identities.

## 0.17.1

- Allow a trusted embedding process owner to select the direct native peer
  session adapter without a nested Python module launcher. Qualified native
  command helpers remain in the caller's owned process group; standalone callers
  keep their default EOF-fenced supervisor. No model, network or restart
  authority is added by this programmatic adapter.
- Isolate a direct runner's data deadline from its controller while sharing
  cancellation, so normal expiry and slow daemon teardown allow the next
  finite native session without marking the retained model failed.

## 0.17.0

- Choose HTTP serving independently of persistent IPFS/BitTorrent sessions with
  `mirror http --enable` or `--disable`. Disabled HTTP constructs no listener;
  native-only sessions keep their existing trust, budgets, Stop and retention.
- Bind the choice into explicit owner-state v4 and clear restart permission when
  it changes. Older v1/v2/v3 state and restart policy identities remain unchanged;
  local admission and native configuration preserve v4 without downgrading it.
- Native-only startup reports no HTTP port. It does not grant an unconfigured
  native transport, change outbound source permissions or start a router. A run
  with no selected serving transport refuses before worker/network effects.
- Read startup policy under the owner lock. Add optional typed live activity
  observations and `mirror run --observe`, with bounded events and a final
  drained status. Worker/listener activity is not public reachability evidence.

## 0.16.0

- Admit an independently trusted exact public copy into a persistent mirror
  offline, without creating or following a catalog. `mirror retain` copies and
  verifies complete companions and original card/provenance bytes, pins the exact
  signed wrapper, and preserves operator pin/block/deletion policy.
- New local selections invalidate standing restart consent and require explicit
  serving grants. Partial failures retain bytes but acquire no network repair
  authority. The owner-state v3 profile preserves legacy v1/v2 policy identities;
  unchanged HTTP/IPFS/BitTorrent sessions can serve the retained public v1 copy.
  PMF network transport remains separate and fails closed before local admission.
- Retain signed intake metadata privately before copying, permitting exact
  operator prune of interrupted local copies after input loss while protecting
  shared objects. Explicit retry can restore a damaged wrapper only from the
  independently authenticated, originally pinned bytes.
- Keep removed local selections as tombstones. Re-admission requires separate
  `--confirm-reintake`, keeps their block/accounting and clears restart consent.
  Persist signed metadata before ledger selection so interrupted admission or
  removed-copy retry cannot wedge deletion of another retained model.

- Add bounded private per-attempt client/origin observations to the explicit
  synthetic public I2P drill. Controlled faults distinguish header/body timeouts,
  short bodies and invalid resume ranges without URL or exception-text logging.
  Ordinary transfers and immutable 0.15.1 artifacts remain unchanged.

## 0.15.1

- Bound mirror network writes separately from disk reads so continuously
  progressing slow HTTP receivers can complete and resume byte ranges without
  draining a 1 MiB write inside a single socket timeout. Request/concurrency
  limits and full-response upload reservations remain unchanged.
- Recheck persistent mirror serving authority during slow writes. Revocation
  interrupts transfer, a stalled receiver still times out, and interruptions
  never refund a conservatively reserved response.

## 0.15.0

- Add explicit receive-only I2P HTTP catalog refresh and trusted legacy archive
  downloads through a selected numeric loopback proxy. Hash-addressed I2P routes
  only; no DNS, redirects, address helpers, ambient proxies or direct fallback.
- Preserve enrolled TUF authority, root/version floors, last-good offline search,
  independent model trust, exact envelopes, companion completeness, byte budgets
  and range recovery. Ordinary transfer receipt identities remain unchanged.
- I2P downloads can resume progressing interruptions within an explicit bounded
  attempt count; two stalled attempts stop a supplier. Cancellation, original
  signatures, final-object hashes and cumulative byte/deadline bounds remain.
- Direct transports refuse I2P/onion names before DNS. This is a pilot boundary,
  not qualified public-network anonymity. The separately operated router can
  relay other traffic; see [I2P HTTP](docs/i2p-http.md).

## 0.14.0

- Add an optional standalone I2PSnark recovery-kit pilot: offline I2P-only offers,
  independently authenticated receiving and finite opt-in hosting, with original
  legacy/PMF evidence preserved. Receive requires separate payload-sharing
  consent. Native software is explicitly built/selected, controller loss fences
  the owned client and local inputs are retained. Public-network privacy and
  Library integration are unqualified; see [pilot limits](docs/i2p.md).

- Explicit PirateFace exact-repository lookup records bounded untrusted routing
  candidates without rescue requests, hooks, account enrollment or peer sessions.
- Offline original-repository torrent intake authenticates the original legacy
  or PMF capture under independent trust and verifies every file, companion and
  source document before publishing a new complete archive. Signatures and card
  data stay unchanged; nothing uploads, executes, deletes inputs or grants trust.
  See [PirateFace interoperability](docs/pirateface.md) for workflow and limits.

## 0.13.0

- Explicit persistent IPFS/BitTorrent mirrors use isolated per-model native
  custody, bounded rotating sessions and durable upload reservations. Public
  transport configuration invalidates restart consent; receive-only defaults,
  independently supplied model/terms policy and original signed evidence remain.
- Block/pause/expiry and abrupt controller loss stop native serving while keeping
  caches/pins. Journaled exact operator prune includes selected native custody.
  Offline exports provide standard torrents and original-evidence peer handoffs.
- A combined optional `requirements-mirror.lock` covers peer/BitTorrent Python
  dependencies without Skulk; native Kubo software remains separately selected.
  See [persistent peer mirrors](docs/persistent-peers.md) for bounds and exposure.

## 0.12.0

- Release installation archives include exact runtime versions/hashes, the wheel,
  source, source-revision record and an installer that starts no services. The
  workflow attests the archive and retained verification bundle; offline install
  uses a retained wheelhouse without indexes/cache fallback. Skulk remains optional.

- Persistent standalone HTTP mirrors follow authenticated sources under separate
  model keys and exact reviewed terms. Explicit manual serving and a distinct
  expiring restart grant preserve operator control; durable UTC budgets survive
  crashes and refusal/withdrawal/expiry never delete retained models or pins.
- Offline mirror plan/status, pause/block/pin/retry, completed-intent recovery and
  explicit stopped-controller prune preserve shared objects and interrupted
  deletion intent. No Skulk dependency, automatic eviction or native seeding.
  See [persistent mirrors](docs/persistent-mirrors.md) and the systemd recipe.

- Portable `.foxhandoff` wrappers retain original signed model/source references
  and bounded numeric peer contacts. `handoff-create`/`handoff-inspect` work
  offline; `handoff-fetch`/`handoff-follow`/`handoff-refresh` keep independent
  model/source trust and explicit network permissions. Skulk remains optional.
- `peer-share` verifies one complete public closure and publishes its handoff in
  a finite, separately opted-in native session. Stop, expiry and caller loss
  stop the daemon and retain the operator's archive; no automatic deletion,
  eviction, restart or persistent service is introduced.

- Releases are built, checked and attested by `.github/workflows/release.yml`
  from the pushed `v*` or `library-v*` tag. GitHub build-provenance attestations
  cover the wheel, sdist and `SHA256SUMS`; see [verifying a release](docs/releases.md).
  PyPI Trusted Publishing is prepared but not enabled.
- Peer receiving fails over to the next IPFS content root after a root serves
  bytes that fail verification; previously every later root failed at once.
  `OperationControl.fork()` gives each nested attempt its own control while
  sharing the parent's stop request and deadline.
- `fetch`, `fetch-catalog`, `plan-fetch` and `source-fetch` accept
  `--deadline-seconds` (default 3,600, at most 86,400). Rerunning resumes.
- Pack and fetch keep an existing envelope's signatures for the identical
  payload, so re-signing or a lower-threshold fetch cannot strip another signer.
- Newly initialized peer profiles run no circuit-relay or AutoNAT service and
  do not announce private/loopback addresses unless private peers are allowed.
  Existing profiles keep their recorded configuration.
- A provably stale Kubo API marker (dead loopback port, held writer lock) is
  cleared instead of blocking `peer-run` and `peer-bootstrap-set`.
- `kit-export`/`kit-import` stop cooperatively on Ctrl-C, and no command prints
  a traceback when interrupted.

## 0.10.0

- Add `peer-runtime-plan` and `peer-runtime-install`: pinned, verified Kubo
  0.43.1 acquisition for macOS/Linux ARM64/AMD64 into a private directory, with
  packaged archive/executable identities and no PATH or system changes.

## 0.9.1

- Add portable `.foxpeer-model` invitations, offline peer model review and
  durable, resumable peer receiving into the selected store volume.

## 0.9.0

- Add optional IPFS/IPNS peer discovery (`peer` extra, separately installed Kubo):
  `.foxpeer` source files, dedicated receive-only or mirror node profiles and
  the same TUF and model trust as direct sources. No default bootstrap list.

## 0.8.0

- Add followed-source discovery: stock-TUF-authenticated listings over the
  signed catalog, an owner-only offline cache, offline search, explicit refresh
  with rollback floors, and the `source-*` commands. Following grants listing
  authority only; model downloads still need independent bundle trust.

## 0.7.1

- Support PMF recovery kits (kit v2) and authenticated archive dispatch between
  legacy v1 and PMF manifests. Legacy captures still export byte-identical v1 kits.

## 0.7.0

- Add the draft Portable Model Format 0.1 schema, local `pmf-*` pack/verify/restore
  commands and a lossless round trip for existing preservation-v1/Skulk archives.

## 0.6.0

- Add portable public invitations with the original signed manifest, offline
  candidate-signature inspection and explicitly trusted bounded mirror receiving.
  Embedded keys never enroll themselves or grant registry authority. New CLI
  commands: `invite`, `inspect-invitation` and `fetch-invitation`.
- Add pure metadata-only publication review and optional bounded, explicitly
  supplied publisher notices. Original required notices remain intact; supplied
  text does not become original signed upstream evidence. Full publication still
  checks all source/output bytes and the exact reviewed identity.
- Preserve existing bundle identities, opaque future card metadata and
  receive-only defaults. No new account, hosted resolver or network transport.

## 0.5.3

- Bind HTTP mirrors without the standard server's incidental reverse-DNS lookup.
  Numeric loopback and public listeners no longer depend on reverse name service
  during startup. Selected signed files, budgets and protocol paths are unchanged.

## 0.5.2

- Expose read-only HTTP mirror response-budget reservations for host-owned
  progress and stop controls. Charges remain conservative after interrupted
  responses; this does not change wire formats, receiving or public consent.

## 0.5.1

- Retain additive model-card properties and new string vocabulary names without
  changing existing card identities. Keep known structural validation and closed,
  versioned artifact/manifest contracts; runtime admission remains separate.

## 0.4.0

- Add reviewed public-only publication under a separate signing identity, retaining
  required model data/original notices and excluding private installed evidence.
- Add optional libtorrent metainfo/web-seed export and explicit seed-only sessions,
  with native rate/concurrency limits, monitored lifetime and an observed payload
  stop threshold. Default receiving/verification still import no native binding.
- Add standalone plan/publish/export/seed commands and real local peer tests.
  No anonymity, durable daily upload quota or default torrent receiving is claimed.
- Mark the public Python API as typed (PEP 561) so strict runtime consumers can
  validate the shipped annotations without copied or incomplete type stubs.

## 0.3.0

- Publish the open model-card envelope/body profile and content-identity reader
  without a Skulk runtime dependency. Any publisher can create and retain cards.
- Add bounded offline TUF proofs for exact card publication, independent root
  enrollment, consecutive threshold-verified rotations and receiver rollback floors.
- Keep fresh and explicitly historical verification separate. Historical recovery
  does not discover later revocations or turn expired metadata into a fresh update.
- Add typed retained cards and per-member publication/file-evidence reports.
  Missing signed SHA-256 evidence stays visible; owner hashes never acquire
  registry authority. Contradictory evidence fails without silent downgrade.
- Add standalone card/proof commands and byte-verifying evidence inspection.
  Runtime installation, repository-code permission and qualification remain
  separate; this release does not yet install models into Skulk.

## 0.2.0

- Add read-only pack, fetch and restore plans with separate logical, unique,
  verified reuse and unverified partial-file accounting.
- Add bounded progress, cooperative cancellation and structured failure codes to
  worker entry points; expose planning/progress and Ctrl-C handling in the CLI.
- Add explicit operation IDs and durable object-byte reservations across process
  restarts, bound to exact request/trust/policy and pinned destination identity.
- Reject dot-only paths and reuse verified objects before copy-capacity checks.
- Preserve v1 bundle identities, independent owner trust, receive-only operation
  and publish-last verification. No registry proof or runtime integration added.

## 0.1.0

Initial standalone signed bundle, verification, receive/restore, catalog and
opt-in mirror core. Synthetic conformance and controlled model recovery;
independent custody, runtime integration and privacy qualification remain separate.
