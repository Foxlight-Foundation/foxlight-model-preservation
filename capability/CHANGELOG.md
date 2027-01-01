# Library changes

Skulk Library is versioned separately from the portable core. Releases are
tagged `library-v*`; versions without a tag are source previews installed from
`main` (see [README](README.md)).

## Unreleased

## 1.1.11 (source preview)

- Pair the independent desktop reader with Core 1.1.3. Review required
  signature algorithms and revoked keys before accepting a handoff or
  restoring a recovery kit. Existing copies keep their original signatures.
- Show the model name, cause and next step when Skulk cannot load a saved
  copy. Keep the result visible if you close the review while it starts.
- Show general advice when the connected computer cannot provide a diagnosis.
  The managed capability and the standalone Library have separate updates.

## Sovereign desktop 1.1.10

- Mac build 44, Windows build 23 and Linux revision 30 include Library 1.1.10
  and Core 1.1.2. Both Ubuntu installers select revision 30.

## 1.1.10

- Sovereign can check newer OpenFace archives with numbered padding, nested
  folders and larger pieces. Older archives remain supported. Missing file
  hashes still prevent saving an unverified copy.
- Added compatibility tests with OpenFace and Pirate Face using synthetic files.

## Sovereign desktop 1.1.9

- Mac build 43, Windows build 22 and Linux revision 29 include Library 1.1.9
  with Core 1.1.1. Upgrading keeps your saved copies.

## 1.1.9

- Sovereign 1.1.9 opens Find reliably on slower computers. The first search
  after a start has time to finish, and later searches are much faster.

- Sovereign 1.1.8 preview keeps usable OpenFace results when another listing
  is incomplete. In Find, More models distinguishes new models from updates
  to existing ones and takes you to the visible card. Status messages and
  buttons stay aligned, including when you retry a failed page.

- Sovereign 1.1.7 preview checks whether a Mistral model offers the same
  layout in one file and in numbered parts. Keep a copy can save just the
  complete numbered set. You can still choose files or review a full archive.
  Your existing copies stay intact.

- Sovereign 1.1.6 preview keeps your place in Find when you visit Activity.
  Stop a search without losing results, track an active save on its model,
  and return to the exact copy in Library. Find tools explain their actions
  on hover or keyboard focus.
- Both interfaces show available space on the Library drive, describe model
  uses in more detail and identify confirmed DFlash2 drafts. The Skulk
  capability explains which copies can be shared.

- Managed Sovereign 1.1.5 and the standalone Library preview explain when
  a copy needs a base model before saving it. Adapter-only copies keep
  their Library controls without offering to start them on their own.
  Find checks for an exact saved selection again before downloading.

- Managed Sovereign 1.1.4 shows only saved copies in the Library on Skulk 2.6.
  Scroll to load more in Library, Activity and Sharing. Previously preserved
  copies remain available. Mirror recovery lives under Sharing.

- Managed Sovereign 1.1.3 can choose a computer and drive for the Library
  independently of Skulk’s Model Store on compatible Skulk 2.6 builds.
  Storage shows that destination across the cluster. The standalone app
  continues to manage its Library independently.

- In Sovereign, **Sharing → OpenFace** shows the models you choose to share
  there. Check for an exact match, review the files and stop one or all
  OpenFace shares without deleting your backups. Requires a matching standalone
  owner. Managed Library and older owners keep their existing controls.

- On hosts with separate peer permissions, Settings and Find distinguish
  Sovereign peer downloads from Pirate Face downloads. The save review names
  possible peer sources. Activity reports which networks actually supplied files
  when that information is available. Older hosts retain their existing control.

## Sovereign desktop 1.0.0

- Mac build 28, Windows build 6 and Linux revision 23 include Library 0.38.1
  with Core 0.41.1. Both Ubuntu setup tools check the attested revision 23
  package for amd64 or arm64 before requesting system permission.
- The Skulk Store distributes Sovereign 0.38.1 separately. Skulk provides
  the preservation service for that capability.

## 0.38.1

- The Pirate Face sharing review now describes the metadata lookup, reuse
  of the original swarm, and what other peers can see. The permissions and
  sharing defaults are unchanged.

- The independent desktop profile bundles preservation core 0.41.1. It
  keeps large Pirate Face file lists complete, retains a peer between
  consecutive file requests, and counts distinct reports of available
  copies. It also includes registry trust and release-check corrections.
  Existing managed installations continue using their host's engine.

- Pin the Sovereign Mac build27, Linux revision 22 and Windows build5 recipes to
  the authenticated Library 0.38.0 installation archive (sha256 `a23b3471…`,
  source `57e8146b`; its desktop lock carries core 0.41.0 and libtorrent
  2.0.14). Native signing, notarization, apt publication and qualification
  remain separate gates.

## 0.38.0

- Requires core 0.41.0 (unchanged).

- The managed capability also builds and qualifies for Windows
  (`windows-x86_64`): `child.py` uses the platform-portable local connection,
  resource limits are guarded on Windows, and the managed cohort advances to
  `skulk-capability-sdk` 1.0.4 and `skulk-capability-tools` 0.2.5 (#301).

- Opening Model Preservation on a Skulk node that does not keep the model store
  now names the node that does and links to its Skulk dashboard, instead of a
  dead-end message. The Library reads the store host from Skulk's existing
  `/config` (new page route `api/model-store-host`; no store path is returned).
  With no model store configured it says to set one up.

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

## 0.37.0

- Requires core 0.41.0.

- Portable drive and bridge exports show live progress with **Stop** and
  **Track in Activity**, and Activity keeps their receipts (open folder,
  `verify_offline.py` command, root CID, Hugging Face commit) (#294).

- **Plan a collection** (`CollectionPlannerSheet`) and **Portable drive**
  export and verification (`PortableDriveSheet`) (#292).

- **Use this model** on Library copy cards (`RuntimeHandoffSheet`) and IPFS CAR
  export plus opt-in **Also mirror to Hugging Face** in the Share sheet
  (`BridgeMirrorSection`), below decentralized sharing (#291).

- Pasted references resolve immediately in `DirectFind`, `HubFiles` and
  `PirateFiles` (local paths open local adoption) and show the bytes already on
  disk; **Scan this computer**, zero-copy feedback and origin confirmation in
  `AdoptLocalSheet`; local impact summary and scarcity badges in Library and
  Find (#290).

- Kit import, recovery, invitation, publication and source uploads continue
  from the host-reported offset after a dropped chunk instead of failing the
  whole transfer (`sendRest`, `desktop-upload-status`) (#277).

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

## 0.36.0

- Requires core 0.40.0.

- Web UI polish & stability:
  - Add a native **Choose folder** button to **Library → Add from folder**, keep the sheet open on plan errors, and handle non-JSON error responses and non-finite byte counts safely (`client.ts`).
  - Fix multi-character typeahead in custom `Select`, visible `"Copied"` feedback in `CopyButton`, `Help` tooltip focus retention, decimal/Backspace editing in `UploadLimits`, danger styling on irreversible **Remove from Library**, and Horizon `Progress` bars for downloads and library moves.
  - Exclude reserved Hugging Face paths (`/datasets`, `/spaces`, `/collections`, etc.) from direct repository paste, guard chained async flows (`DirectFind`, `PirateFind`, `HeldFind`), map missing backend error codes, keep background sections mounted behind portaled sheets (`inert` via `useSheetOpen()`), show explicit expired-review notes, and surface direct installer downloads + `"unknown"` build status in **Settings → Updates**.
  - Improve responsive layout between `980px` and `1100px` and add one-click copy buttons for mirror and cloud bucket addresses.

- Desktop bridge & local HTTP server hardening (`desktop.py`, `server.py`):
  - Expand `DesktopClient.allowed` with missing user-facing refusal codes (`adopt_*`, `held_copy_needs_swarm`, `terms_acceptance_required`, `reveal_unavailable`, `community_upload_limit_invalid`, etc.), wrap `PreservationError` in `library()` and `metadata()`, and add `POST /api/desktop-adopt-folder-choose` for raw local folder selection.
  - Add per-action `CONTROL_TIMEOUTS` for slow controls (`desktop-adopt-folder-choose`, `desktop-update-check`, `desktop-backup-review/setup`, `desktop-copy-remove`, `desktop-activity-remove`, `desktop-library-move`), raise response ceiling to 512 KiB for large model-review endpoints, increase concurrent slots from 8 to 24, surface `CoreRefused` on `PUT /api/upload/<id>`, and silence benign disconnect errors on local downloads.

- Desktop bridge (`desktop.py`): fix `desktop-reveal` ("Open backup/restored folder") on Windows via `os.startfile` with safe error handling, and prevent folder pickers from doubling `Sovereign Library` / `Sovereign Backups` when re-attaching an existing folder.

- Settings adds an explicit, on-demand **Updates** section (**Check for updates** via `POST /api/desktop-update-check`) showing the installed release, release page link, installer SHA-256, and package-manager upgrade command without contacting the network automatically.

- Settings adds an optional **Start Sovereign when I sign in** switch when running inside the native macOS, Windows, or Linux desktop apps (hidden in standalone browser mode).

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

## 0.35.0

- Requires core 0.39.0.

- Effortless sharing, Pirate Face defaults, direct URL paste, local folder adoption, and runner helpers:
  - Streamlined single-screen **Help keep models available** setup with **Also share on Pirate Face** on by default inside consent, collapsible **Customize licences, limits & network** drawer, per-model Pirate Face pills, and unified **Library → Share**.
  - Direct Hugging Face / Pirate Face URL and `owner/model` paste in **Find**, HF-404 fallback to Pirate Face, and one-step **Turn on swarm downloads & review** on rescued and BitTorrent-only models.
  - **Library → Add from folder** (`POST /api/desktop-adopt-review`) to adopt existing local model directories or Hugging Face cache snapshots with zero re-download.
  - Copyable restored folder path and runner usage hints (`llama.cpp`, LM Studio, Ollama) plus swarm/local source attribution in **Activity**.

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

## 0.34.1

- Requires core 0.38.1.

- Windows: the Library starts and stops cleanly. It keeps its data in
  `%LOCALAPPDATA%\Foxlight\Sovereign`, skips the signal handlers Windows'
  event loop lacks (Ctrl+C still stops it), and a new
  `--stop-on-input-close` lets the Windows app stop it by closing its
  standard input. A refused request's body is read before the refusal is
  sent: Windows resets a socket closed with unread bytes, which could lose
  the reply. Windows CI now runs the Library's tests (`preview.py` is not
  ported yet and its tests skip there).
- Install docs point at the public 0.38.0 cohort: core 0.38.0, Library 0.34.0,
  Mac build 22, Linux revision 17 (guided setup 0.1.15, graphical setup 0.1.17)
  and `sovereign-mirror:0.38.0`.

- Guided Linux setup 0.1.15 and graphical setup 0.1.17 install revision 17
  (core 0.38.0 / Library 0.34.0), now served by the signed apt channel; package
  pins amd64 ce8fbc26… and arm64 4c06d2a9…, documented bootstrap hash c979dd7e….

- Pin Sovereign Mac build 22 and Linux revision 17 to the authenticated
  Library 0.34.0 installation archive (sha256 573a6cfd…, source e2982df0; its
  desktop lock carries core 0.38.0 and libtorrent 2.0.14). Native signing,
  notarization, apt publication and qualification remain separate gates.

## 0.34.0

- Requires core 0.38.0.

- **Also seed on Pirate Face** is now **Also share on Pirate Face**, and Find
  shows how many computers are sharing a model on Pirate Face rather than its
  "seeds". Core's server mirrors now announce on Nostr and share over
  BitTorrent by default (the desktop is unchanged).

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

## 0.33.1

- Requires core 0.37.1.

- Find's search line no longer says search works offline while Hugging Face or
  Pirate Face search is on; it names the source that needs the internet.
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

## 0.33.0

- After your first save of a model whose licence allows sharing, Activity asks
  once: "Help keep this model available?". Review sharing opens the usual
  sharing review with that model in mind (if you share only the models you
  choose, it starts with this one); Not now never asks again. Nothing is
  shared until you agree in the review.

- Find also lists models kept by computers that share over BitTorrent without
  an address anyone can reach ("Kept by 2 computers over BitTorrent"), when
  swarm downloads are on, and keeps a copy from them over their swarms.

- While your models are shared over BitTorrent, publishing to Nostr relays
  also publishes a signed card saying which models this computer shares, so
  people can find it even when it can't be reached directly. The Nostr choice
  says so.

- Help keep models available also shares your shared models over BitTorrent,
  one file at a time, so people can download them even when this computer
  can't be reached directly. The panel says how many files it shares that way.
  If you were already sharing, it asks you first: nothing goes out over
  BitTorrent until you agree.
- Help keep models available asks your router to open the sharing port, so
  people outside your network can download from this computer. It's in the
  consent, with a switch to turn it off, and the status says whether the router
  agreed.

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
- Requires core 0.37.0.

## 0.32.0

- Dropdowns are the app's own (an input-styled button and a list on the app's
  surface, usable from the keyboard) instead of the system menu.
- Public listings in Find show the model's initials tile instead of a dot.
- "Also show listings Sovereign can't save yet" is a switch on the same row as
  the Hugging Face and Pirate Face switches; Browse's search box and dropdown
  are the same height.
- Loading shows a spinner: large and centred for a whole view, inline while a
  list grows. More activity adds older jobs under the newer ones, and every
  More reloads the batches already shown, so a removed or replaced model never
  leaves a stale card.
- Third-party notices open in an in-app sheet, in the app's own typeface.
- When the page loses Sovereign, it says the app on this computer isn't
  responding (not that Skulk can't be reached) and clears once it answers.
- The header stays in place when a side sheet opens while the page is scrolled.
- Requires core 0.36.0.

- Settings' on/off choices are switches (no separate status pill and button),
  card text sits a little below its title, and section headings stand clearly
  apart from the content above them.
- More models and More saved models add the next batch under the list instead
  of replacing it; there is no Previous.

- Choose folder works on macOS from the browser too: Sovereign opens the
  system's own folder dialog (as it already did on Linux). Where no system
  dialog exists, the button steps aside and the folder path is typed, with no
  error to dismiss.

- Find's first-launch screen is just its three choices: no search and no
  network contact. Search lives in Browse: one search bar, with Hugging Face and
  Pirate Face as on/off switches beside it (each says where search words go)
  instead of separate offer cards. Find waits for the saved listings before
  choosing a view, so reloading never flashes the first-launch screen.

- The first-launch Find screen offers Open recovery kit only on its Recover card
  (the header button returns on every other screen).

- Find shows one Open a sharing file button: on the Receive card at first
  launch, and at the top of Find while browsing (where the cards are hidden),
  which now opens the file chooser directly instead of scrolling to it.

- Cards, notes and groups stacked on a page are evenly spaced instead of
  touching (for example the Hugging Face and Pirate Face offers in Find), and a
  button inside a sentence, such as "… are in Settings.", reads as a link.

- Saving a model needs about a third of the disk space it used to and finishes
  much sooner: downloaded files are moved into your Library instead of copied,
  and each step checks the model once. The free space a save asks for is the
  model plus a little headroom.

- Find searches Hugging Face by default and says so next to the results; turn
  it off under Search sources and privacy in Settings. Before Browse is chosen,
  nothing is contacted until you search.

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

## 0.31.0

- Activity shows a save as stages (Download, Check & sign, Store, Final
  check), each a ring with its percentage inside, a tick when done and the
  step number while waiting; the running stage is named with its percentage
  and time left, and a stage without a known total spins while its amount
  counts up. A save no longer sits at 100% with no sign of what it is doing.
  Requires core 0.35.0.

- A save to a library drive that stops answering (for example an exFAT drive
  on macOS 26) no longer freezes; free space shows as unknown until the drive
  answers again.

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

## 0.30.1

- Activity shows a running save's progress as "X of Y · N% · about M min left",
  with the recent download rate; a resumed download starts from what was kept.
  Requires core 0.34.1.

- **Settings** area: Storage (Library location, backup folders), Search sources
  and privacy (each with an on/off), Sharing link and Appearance. The Backups tab
  and Find's Source and privacy panel move into it; the Library page keeps a
  one-line summary of where copies are kept.

- Activity: **Remove from Activity** on finished entries and **Clear finished**
  (confirmed with a second click). Library: **Remove from Library** with a
  confirmation that explains what is kept.

- A failed download now says that what was downloaded is kept and that saving
  again continues where it stopped.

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

## 0.30.0

- Library → **Where model copies are kept**: choose any connected drive, NAS or
  folder (native folder picker on Mac and Linux), see free space there, move
  existing copies with read-back verification, and get a clear message when the
  drive is unplugged. Requires core 0.34.0.

- Find: **From Pirate Face** results and seed counts, saving rescued models from
  the swarm, swarm-download and search choices under Source and privacy, and
  **Ask Pirate Face to rescue this** on models it doesn't list.

- Install docs point at the public 0.33 cohort: core 0.33.0, Library 0.29.0,
  Mac build 15, Linux revision 10 (guided setup 0.1.8, graphical setup 0.1.10)
  and `sovereign-mirror:0.33.0`.

- Guided Linux setup 0.1.8 and graphical setup 0.1.10 install revision 10
  (core 0.33 / Library 0.29), now served by the signed apt channel; package pins
  amd64 15e7ccf3… and arm64 949da3ea…, documented bootstrap hash fa79ef17….

- Pin Sovereign Mac build 15 and Linux revision 10 to the authenticated
  Library 0.29 installation archive (sha256 ae9467bf…, source c300dd6e; its
  desktop lock carries core 0.33.0 and libtorrent 2.0.14), which adds mirror
  holdings in Find. Native signing, notarization, apt publication and
  qualification remain separate gates.

## 0.29.0

- Find shows models kept by community mirrors, found from their signed lists
  and searched on this device, with "Kept by N mirrors" (also on matching
  Hugging Face results). Keeping one checks its origin against Hugging Face
  and says what was confirmed. Discovery starts only after Browse public
  models or Hugging Face search was chosen. Requires core 0.33.0.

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

## 0.28.0

- Add or remove a Hugging Face token under Source and privacy, for faster
  downloads and gated models you've been given access to. Requires core 0.32.

- Find searches Hugging Face as well as saved listings (one-time choice), with
  a file review that pins the exact version, offers GGUF quant choices and
  hands the plan to the usual "Keep a copy" review. Listings without their own
  file list are now savable. Requires core 0.32.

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

## 0.27.0

- Activity says where a finished save's files came from: "From Hugging Face",
  or "From Hugging Face and community mirrors (starter.foxlight.ai): 3 of 10
  files".

- The save review says Sovereign asks community mirrors for the same verified
  file when Hugging Face can't provide it; Activity shows that step, and a save
  no source could supply explains itself plainly.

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

## 0.26.0

- Plainer first-time wording. The save review is titled "Keep a copy",
  explains checking and privacy without jargon, and says why saving briefly
  needs extra free space. Choosing Keep a copy is the confirmation: the
  separate "Proceed with this exact private selection" box is gone (kept only
  for an older historical selection). Each file version says which apps can
  open it ("For Macs with Apple silicon…", "For apps such as LM Studio, Ollama
  and Jan…"). Getting started is rewritten in plain words. Smaller fixes: the
  search placeholders fit, file-opening buttons share one name ("Open a
  sharing file", "Open a recovery kit"), the header button stays on one line,
  Activity no longer repeats a job's name, the Library match count is
  grammatical and only shown while searching, and Sharing explains the
  licence choice without "your list" or protocol names.

- Find is clearer for newcomers. Getting listings shows a loader instead of a
  silent wait, and the leftover "Listing update started" notice is gone.
  Browsing without a search lists saveable chat models first. The
  "Preservation support" dropdown and its count line are replaced by one
  plain option: "Also show listings Sovereign can't save yet".

- The save review no longer asks people to "accept the No identified licence".
  A listing without a licence shows "Licence not named", and its checkbox
  reads "I'll read and follow the model's own terms before using it"; the
  internal marker is no longer shown as if it were a licence.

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

## 0.25.0

- Both sharing sheets (Sovereign and Library mode) show licence families with
  a switch each, a per-licence checklist (with summaries, notes and the EU
  notice for Llama 3.2 and Llama 4), a custom licence id field and how many of
  your copies match. Defaults follow Hugging Face: every family is on,
  including Non-commercial and makers' terms that allow redistribution. The
  Library ships the core's licence definition byte for byte instead of keeping
  its own list.

- Download reviews in Sovereign (registry and independent sources) and in
  Library mode show each licence's name, a plain summary and a link to its
  full text, and ask for "I accept these terms" before downloading a model
  under use-restricted terms. In Library mode this needs a Core that reports
  member licences on receive plans (`member_terms`); the acceptance is sent as
  `accepted_terms`. Older Cores are unchanged.

- Upload limits are opt-in: **Limit uploads** is off for a new setup and
  reveals daily and monthly limits when turned on. Existing limits stay. A
  Skulk host whose Core can't store "no limit" keeps the switch on and says
  why (`Uncapped uploads` feature check).

- With a Core that keeps a standing intake policy (`Standing intake` feature
  check), Turn on saves the share mode and licence list on Core as an `intake`
  decision covered by the year's grant, and the card and sheet show the saved
  choice after a reload. Older Cores get no intake decision.

- Cloud storage: Amazon S3 takes an optional public address (for CloudFront),
  Cloudflare R2 an optional jurisdiction, and optional answers are labelled.
  A connected bucket lists the models it serves, with copyable manifest IDs,
  and **Export verification info** saves a sharing file per model and shows
  the signing key to confirm with recipients.

- Sharing in Library mode now opens on one "Help keep models available"
  switch, like Sovereign: choose what to share and a licence list, read what
  the HTTP and BitTorrent exposure reveals, then give one consent that lasts a
  year and survives restarts. It drives the host's existing persistent mirror
  (a 365-day restart grant). Existing mirror selections, settings and grants
  are kept as they are. The older mirror controls move under a collapsed
  "Advanced mirror controls".

- On phones, a light system theme now draws the light tab bar and backdrop.
  Before, only the in-app Noon choice did, so the dark starry backdrop and
  tab bar showed behind the light pages.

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

## 0.24.0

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
- Help keep models available gains Cloud storage: pick a provider (Cloudflare
  R2 is preselected), answer only what it needs, paste a key and choose Check
  and connect. A failed check explains whether the upload or the public
  download failed. Once connected the panel shows where people download from
  and how many models the bucket holds.
- Downloading a model from a followed source or a handoff now falls back to
  other mirrors that the approved mirrors vouch for, under the same HTTP and
  private-address choices, and remembers which mirrors delivered. Accepted keys
  are unchanged. No DHT or relay is asked.

- Prepare Mac build 9 from the authenticated public core 0.27 / Library 0.23
  installation archive, which adds Help keep models available. Native signing,
  notarization and publication remain separate gates. The publication record
  pins the Apple-accepted, stapled DMG and ZIP for the native release lane.
- Publish Linux revision 4 from the same core 0.27 / Library 0.23 archive and
  pin guided setup 0.1.2 and graphical setup 0.1.4 to its attested packages.

## 0.23.0

- Add **Help keep models available** to Sovereign's Sharing screen: one switch
  and one licence policy share every eligible backup from a long-lived mirror,
  with no per-model step. Setup asks once for standing consent, says plainly
  what others can see, and lets the licence list be widened as chips. The panel
  states whether this computer is reachable or behind a router, lists every
  backup's standing (sharing, kept back, licence not on the list, no licence),
  and offers Keep this one back, Change what's shared and Turn off. It hides on
  an older core that lacks the feature.
- Prepare Mac build 8 / Linux revision 3 from the authenticated public core 0.26
  / Library 0.22 installation archive. Native signing/publication and signed apt
  indexes remain distinct gates. Require the new first-launch controls during
  native Linux qualification and use their recovery-kit entry for GUI recovery.

## 0.22.0

- Add guided first-launch choices and reusable install/find/preserve/share/recover
  help, retaining Library for returning users and the Horizon interface.
- Offer sending a complete recovery kit separately from public-mirror preparation.
  Explain private metadata, encryption limits and sender reachability.
- Provide copyable recipient instructions with exact saved capture identifiers;
  opening or copying them enrolls no keys and starts no job.
- Explain download working space before consent and keep low-space starts disabled.
- Refresh saved discovery results after an explicit listing update even when
  Activity has no new visible job. Pair with independent core 0.26.0.

- Advance both independent native recipes to the published Library 0.21.0 and
  core 0.25.0 cohort. Keep runtime pins and model/source trust unchanged.

## 0.21.0

- Add Horizon backup destinations, verified complete recovery kits, separate
  public-copy review and finite HTTP sharing, and offline recipient handoff.
- Start Find with complete preservation selections and offer explicitly reviewed
  alternate routes from followed sources for the exact signed capture. Keep
  model keys, connection permissions and private receiving separate.
- Preserve original public identities with omitted defaults, Unicode backup
  paths and correct previous-page navigation. Prevent repeated More clicks
  while the requested page is loading.
- Pair independent desktop installation with public core 0.25.0. Native package
  input pins and signing/publication remain separate from this Python release.
- Advance the optional Core-backed preview to the verified companion-recovery
  and model-description host revision. The immutable installer checksum stays
  unchanged; existing preview data and separate runtime/code permissions remain.

- Explain required repository-code permission accurately for Skulk recovery and
  point to standalone files-only recovery when that permission is not desired.
  Keep the separate code/provenance gates. Unselected backup storage no longer
  implies that a model was successfully recovered.

- Explain a missing or size-conflicting signed companion while keeping its
  listing browsable and its download disabled. Preserve the Horizon interface,
  independent trust decisions and receive-only defaults.
## 0.20.0

- Apply the Sovereign Horizon design across Find, Library, Activity, reviews and
  every Core-backed area: starry backdrop and glass panel, pill navigation,
  Sovereign logo, amber primary actions and explanatory popovers. The companion
  warning keeps its full meaning in the "Companion file" popover. API calls,
  confirmations, consent and review steps are unchanged.

## 0.19.0

- Show readable uses, declared inputs and outputs in Find, Library and shared
  Core-host model information. Image understanding appears alongside text use;
  video understanding, video generation, speech directions and document-search
  models remain distinct. Older hosts keep task-based descriptions.
- Explain unlisted image companions and incomplete file-version claims without
  treating descriptions, automated interpretations or repository inventories as
  runtime qualification or verified download completeness.
- Keep additional automated interpretations in attributed, unverified notes;
  main capability labels use declared cards and structured source evidence.
- Preserve the source of capability information and unknown metadata. Pair the
  independent desktop profile with public core 0.24.0; native packaging and Core
  host adoption remain separate from this Python/UI release.

## 0.18.0

- Render optional Core-host card descriptions and saved-copy metadata in Library;
  show each source listing’s declared purposes in Find without merging its claims
  with signed cards. Older hosts keep working with honest missing-data states.
- Recognize code generation, visual question answering and reranking in source
  listings. Explain that source descriptions do not establish registry trust.

- Put model purpose and preserved descriptions before technical identity in the
  independent Find and Library screens. Add local saved-model search, everyday
  purpose filters, source/license/context details and honest missing-data states.
- Group matching descriptions on each catalog page while keeping file variants,
  exact card reviews and consent separate. Count model versions explicitly.
- Explain digital fingerprints and verification keys beside their exact values.
  Add contextual help usable by hover, keyboard and touch, and explain recovery
  kits, restored folders, storage sizes and advanced download allowances.
- Translate active stages, terminal states and unknown errors into readable
  guidance; remove authoring notes from accessible logo descriptions. Shared
  identity/help components also apply to Skulk Library. Core-host metadata
  adoption and native/public package publication remain separate deliveries.

## 0.17.0

- Add independent source/cache review, authenticated updates, offline attributed
  search and signed model-detail inspection in Sovereign's Find models area.
- Require a separate original capture-key decision before Download & preserve.
  Keep source-update, metadata and payload connection permissions separate; no
  new serving, router, runtime execution or global key enrollment starts.
- Preserve complete companion closure, original envelopes/cards and public
  source-key candidates through private PMF custody, recovery kits and restore.
- Fence delayed source responses after membership changes and dismissal. Keep
  newer navigation and trust decisions authoritative while durable jobs persist.
- Apply the supplied Sovereign branding to the independent app and Skulk Library.
  Include native icon assets in the Mac recipe; native public delivery is separate.
- Pair the independent desktop profile with core 0.22.0. Keep the existing
  Core-backed and managed interfaces with their separate compatible Core pin.

## 0.16.0

- Add independent `foxlight-sovereign` with Find models, Library and Activity.
  Start with authenticated public catalog browsing; keep search local/offline.
  Review complete mapped selections before private download/preservation.
- Open complete recovery kits, show exact capture keys/thresholds and restore
  files without Core or a registry. Save a kit with one action and native download
  dialog; reopen directly into Library once copies exist. Preserve the existing
  Core-backed launcher and managed adapter.
- Add a self-contained Mac source-preview shell, native file dialogs and safe
  owner shutdown. Disable runtime bytecode writes inside the sealed bundle.
  This does not by itself publish a notarized Mac app or an APT package.
- Include the public core wheel and hash-locked `requirements-desktop.lock` in
  v2 installation archives. Default installation remains the Core client; the
  explicitly selected desktop profile installs both verified public wheels with
  no private SDK, Python source build, runtime service, model trust or sharing.

## 0.15.0

- Check a pending mirror copy's local bytes from Library, Guided first launch
  and Sharing, using its original accepted model authority and current policy.
- Observe durable progress and Stop after client loss. Retry an ambiguous
  submission as the same check; another check names an exact terminal receipt.
- Keep pin/block and deletion choices, clear sharing restart permission, and
  receive no replacement bytes or new trust. Incomplete copies stay pending.
- Offer the existing recovery-kit journey only after retained custody and check
  completion. Preserve original envelopes, card extensions, companions and notices.
- Negotiate pending recovery separately from retained-kit support, so older hosts
  keep their existing controls. Include mirror cases in SDK-free package CI.
- Pin compatible Core `446079c2417f1b8ef5bef0934e605b73654e4e47`. Source-fed
  intake without a retained original wrapper remains a separate durability gap.
  This GUI requires compatible Core; standalone preservation remains Skulk-free.

## 0.14.0

- Recover retained mirror copies from Library, including first launch and loss of
  the original import or copy receipt. Review complete signed member metadata.
- Prepare a separate recovery kit as a durable host job, reopen its outcome,
  and stream the exact sealed file with HEAD/range/If-Range support.
- Keep preparation separate from sharing. Retry the same explicit preparation
  after a lost response without creating another kit; preparing another kit
  requires another operator decision.
- Confirm removal of one preparation's kit files separately from retained-model
  removal. No automatic cleanup, eviction or new trust grant is introduced.
- Keep earlier preparations accessible for their own download and cleanup after
  another preparation, including failed replacements, pagination and loss of
  the original import or retained-model metadata.
- Require the existing blocked, unpinned and stopped model state before offering
  mirror-copy removal, and explain the separate blocking step before deletion.
- Look up the exact retained identity before reintake, including removed records
  beyond the displayed page. Negotiate the new recovery contract separately;
  older hosts retain existing sharing and Stop controls.
- Pin integrated Core `246fe15cc8702ba7037bb967db6cf80675bc1ea5`. The GUI still
  needs compatible Core; standalone preservation does not require Skulk.

## 0.13.0

- Manage separate retained public copies from Sharing: explicit resource settings,
  HTTP/IPFS/BitTorrent choices, complete member-term review and durable jobs.
- Keep Start, Stop and expiring restart permission separate. Observe the actual
  controller after reopening Library; Stop remains available through stale or
  failed receipts and while another intake cancellation is pending.
- Add pin, block, retry and exact confirmed removal controls. Keep unavailable
  storage distinct from an empty mirror; no automatic eviction or trust grants.
- Check versioned Core authority/lifecycle schemas and complete review separately,
  preserving existing Stop when a host lacks the new intake review endpoint.
- Pin the accepted Core source for public-copy review and persistent ownership.
  Preserve original cards, companions and signed provenance; direct public PMF
  mirror transport and retained-copy recipient export remain separate work.

## 0.12.0

- Follow authenticated sources through an explicitly selected I2P HTTP proxy;
  saved source refreshes and model details bind the exact retained local policy.
- Receive through I2P with separate model-key/exact-copy and network consent.
  Resume shows the original proxy and keeps the same job, partials and allowance.
- Check actual Core schemas before offering I2P controls; refuse unsupported
  I2P-only references and mixed grants without direct fallback or payload sharing.
- Pin the compatible Core with retained receiving-policy previews. Keep the
  public Library launcher SDK-optional and standalone preservation Skulk-free.
- Document the functional pilot and its unqualified public privacy/performance
  boundaries. No router setup or application-wide anonymity mode is implied.

## 0.11.0

- Include a hash-locked public installation archive and exact source evidence.
  Local release installs can reuse the authenticated cohort for separate Core
  preview setup after checking retained wheel and actual installed bytes.

- Share an exact public copy through a finite Core-owned peer session and send
  one `.foxhandoff` file. Download remains available after reload or Stop.
- Import model/source files with reviewable contact suggestions, preserving
  original signatures and separate model, source, code and network decisions.
- Keep explicit cache cleanup, retained archives and no restart replay; preserve
  HTTP invitation compatibility with older Core. Standalone tools need no Skulk.

## 0.10.0 (source preview)

- Guide verified peer software setup: Library can install the pinned Kubo runtime
  through Core, and offers explicit repair after the runtime is lost.

## 0.9.0 (source preview)

- Connect Library and Guided to reviewed peer discovery and receiving: `.foxpeer`
  sources, starting contacts, `.foxpeer-model` invitations and resumable receives.

## 0.8.0 (source preview)

- Add source following, Sources & updates, offline search and reviewed model
  downloads from followed sources.

## 0.7.0 (source preview)

- Preserve in Portable Model Format automatically; Check, recovery kits and
  Restore detect PMF and legacy copies without a format selector.

## 0.6.0

- Add reviewed local/mounted-folder backup storage, a durable default destination,
  per-copy availability, the pinned isolated Core preview installer and `--check`.

## 0.5.0

- Add Publish, Share with someone, Receive shared model and download-resume review.

## 0.4.1

- Fix navigation out of public import; add Activity review and explicit cleanup
  of stopped sharing/import work. Saved copies, keys, kits and metainfo remain.

## 0.4.0

- Add public-only signed bundle import, bounded HTTP mirrors and opt-in BitTorrent
  sharing through Core-owned jobs, with metainfo and public-key downloads.

## 0.3.0

- Make the local launcher publicly installable without the managed SDK, and add
  explicit cleanup of unused stopped-restore files.

## 0.2.0

- Add recovery kit export/download and complete restore, including on a fresh Core.

## 0.1.0

- Initial Library capability preview: Guided setup, Library and Activity over
  Core's durable preservation jobs.
