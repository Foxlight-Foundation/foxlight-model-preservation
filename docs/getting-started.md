# Your first model with Sovereign

Sovereign helps you find a model, keep its complete files, and recover them if
their original host disappears. You do not need Skulk, an account or a GPU to
keep or recover a model. Running it later needs a compatible model application.

These instructions cover Sovereign 1.1.10 on Mac (build 44), Windows (build 23)
and Linux (revision 30). Each includes Core 1.1.2 and Library 1.1.10.
Older installers may have different controls. The independent [Python desktop profile](installation.md#select-the-independent-desktop-profile)
is also available without a native app or Skulk.

## Install and open

- **Apple silicon Mac:** download the DMG from the
  [public Mac release](https://github.com/Foxlight-Foundation/foxlight-model-preservation/releases/tag/sovereign-macos-v1.1.10-build44),
  open it, drag **Sovereign** to **Applications**, then open Sovereign normally.
  macOS checks the app's Developer ID and notarization. See
  [Mac installation](macos-distribution.md) for supported systems and independent
  release verification. Intel Macs are not supported. The app requires macOS
  13 or later. The bundled BitTorrent component targets macOS 14 or later.
  Use macOS 14 or later for Pirate Face swarm downloads and sharing.
- **Windows 11, x64 (build 22000 or later):** download the MSI from the
  [public Windows release](https://github.com/Foxlight-Foundation/foxlight-model-preservation/releases/tag/sovereign-windows-v1.1.10-build23),
  open it, then start **Sovereign** from the Start menu. It installs for your
  account only, with no administrator prompt, and Windows shows **FoxlightAI
  Inc** as the publisher. See [Windows installation](windows-distribution.md)
  for independent release verification. Use the signed MSI for upgrades even
  if an older app suggests WinGet. Windows on ARM and Windows 10 are unsupported.
- **Ubuntu 24.04, amd64 or arm64:** follow the
  [graphical setup](linux-distribution.md#graphical-setup-recommended), then open
  **Sovereign** from your applications menu. Setup checks the app and update key,
  then Ubuntu checks signed software updates. No Terminal commands, Skulk or
  Python setup are required. The guide also explains how to independently verify
  the initial setup download; that optional advanced check uses Terminal.

Installation and first launch start no model download or sharing. Choose what
you want to do: browse models, open a recovery kit, or receive a sharing file.
The **Getting started** info button keeps the complete journey available later.
Existing saved models reopen in **Library**.

## Find something useful and keep it

1. Choose **Use all sources** to include all the [search sites and peer
   networks](#search-sources), including both trackers. **Choose sources**
   starts with all the same options checked. Uncheck any you don’t want,
   then select **Save choices**. Earlier versions show **Browse public models**.
   Browsing requests signed descriptions and file information from Foxlight. Other publishers
   can provide independent source files or sharing files. Searching the saved
   Foxlight listings happens on your device and works offline. Find also sends
   your search words to Hugging Face unless you turn that off (see
   [Search sources](#search-sources)), and it reads the lists community mirrors
   publish (see [Models kept by community mirrors](#models-kept-by-community-mirrors)).
2. Search by a name or a use such as writing, images or voice. Read **Works with**
   and **Produces**: understanding a picture differs from generating one. Check
   the supplied description and limitations. A signed listing does not test the
   model's quality or whether it runs on your computer.
3. Check the suggested version. For a different format, size or quantization,
   open **Versions and files**. If you already have the exact selection,
   **Open in Library** takes you to that copy. Other versions stay available.
   Find shows only listings Sovereign can save completely. Turn on **Also show
   listings Sovereign can't save yet** to see the others; a supplier can still
   be offline.
4. Choose **Keep a copy**. **Review before saving** shows the whole model,
   required companions, download size and free working space. Download size is
   storage, not runtime memory. If a licence has conditions, such as
   non-commercial use, tick its acceptance under **Terms to accept**.
5. Confirm the selection in the review. For a network download, choose
   **Start download** when it appears. **Activity**
   shows the work and outcome. Files and signatures are checked before a
   complete copy appears in Library. A failed check cannot be bypassed. Saving
   starts no sharing or model code.

### Follow a save in Activity

Each save shows a ring for every stage, for example **Download**, **Check &
sign** and **Store**. The current stage shows its percentage, how much is done,
the download speed and about how much time is left. **Stop** ends the save.

If a save was interrupted, choose **Keep a copy** on the same model again. It
picks up where it stopped: Sovereign first reads back the part it already
downloaded, to confirm every byte, then downloads only the rest. **Stop** works
during that check too.

Finished entries stay in Activity until you remove them. **Remove from
Activity** removes one; **Clear finished** removes every finished entry after a
second click. Neither deletes a saved model. Removing a finished **Save
recovery kit** entry also deletes the kit file Sovereign kept for that
download.

After a save of a model whose licence allows sharing, Activity asks once:
**Help keep this model available?** It asks only while sharing is off.
**Review sharing** opens the [sharing review](#help-keep-models-available) with
that model in mind; nothing is shared until you agree there. **Not now** never
asks again.

### Search sources

Find searches the saved Foxlight listings on your device.
Under **Also search**, choose which sites may receive your search.

- **Hugging Face** is on by default. Your search words go to huggingface.co.
  You can find public models beyond the saved listings.
- **Pirate Face** lists community torrents of
  Hugging Face models, including models Hugging Face has removed. With it on,
  your search words go to pirateface.co.
- On versions with **OpenFace**, turn it on to search its catalog or check
  an [OpenFace model link](openface.md). A link can point to
  the current version, so check the version and files before saving. If the
  link specifies an exact revision, Find checks that revision.

Under **Settings → Search sources and privacy** you can choose which
peer networks may supply files. You can search Pirate Face and OpenFace
even if you turn their peer downloads off.

- **Sovereign peer downloads** lets Find read peer listings and lets saves
  download matching files from Sovereign peers.
- **Pirate Face downloads** lets saves use Pirate Face torrents. Searching
  Pirate Face and requesting a rescue remain separate choices.
- **OpenFace peer downloads** lets you receive matching files from OpenFace peers.
  You can search OpenFace with peer downloads off.

**Ask OpenFace for more peers** and **Ask Pirate Face for more peers** let
their trackers see your IP address, the model you want and transfer counts.
You can switch each off and keep downloading from peers. Pirate Face can
also supply files directly and see which files you request.

Peers can see your computer's address. Receiving never uploads model data or
turns on sharing. Earlier hosts show **Swarm downloads**. When upgrading, your
existing choice stays with Pirate Face. To use Sovereign peer listings and
downloads, turn on the new Sovereign switch separately.

Paste a model link into **Find** to check it. An OpenFace link goes only to
the selected OpenFace catalog. A filename such as `model.gguf` searches the
sites you enabled. If you paste a local path such as `/models/model.gguf`,
Find keeps it private unless you explicitly choose **Search online** for
that text. To add files from your computer, use **Library**.

BitTorrent magnet links, IPFS CIDs, cloud bucket URIs, and raw mirror URLs are
shown as recognized-reference cards (displaying their parsed infohash or CID and
pointing you to the matching verified flow, since Sovereign requires exact
manifest and SHA-256 verification before downloading weights).

Already have models downloaded for Ollama, LM Studio, llama.cpp, or the Hugging
Face cache? Open **Library → Add from folder** and choose **Scan this computer**
(or pick a folder directly) to adopt existing weights into verified Library
copies without re-downloading or modifying the original files.

To save a curated set within a fixed disk limit, open **Plan a collection** in
Find or Library, paste a DSSE-signed collection document alongside the curator's
independent trust profile, choose your GiB budget and priority rule
(**Prioritize rarest copies seen**, **Compact models first**, or **Curator's
listed order**), and review each model before saving. Sovereign never evicts
existing copies and still verifies every model by its exact manifest ID.

Choose **Choose files** on a Hugging Face result. Sovereign pins the model to
its current exact version and shows its licence and files. For a GGUF model, pick a version
(Q4_K_M is a good balance of size and quality); otherwise Sovereign selects the
model's files and skips extra copies of the same weights in other formats. You
can change the selection. **Keep a copy** then opens the same review as any
other save. Every file is checked against the fingerprint Hugging Face lists for
that exact version, and if Hugging Face can't provide a file, Sovereign asks
community mirrors for the same file by its fingerprint.

A model straight from Hugging Face isn't a reviewed listing. Some models ask for
a Hugging Face account and permission first. If you've been given access, add
your Hugging Face token under **Settings → Search sources and privacy**: create a
**read** token at
huggingface.co under Settings → Access Tokens and paste it in. A token also
raises Hugging Face's download limits. Sovereign checks it with Hugging Face,
keeps it in your computer's keychain, shows only your account name afterwards,
and sends it only to huggingface.co, never to mirrors. Remove it there at any
time.

### Models kept by community mirrors

People running Sovereign mirrors publish a signed list of the models they keep,
so a model stays findable after its original host removes it. The first time
Find shows its model list in a session, Sovereign reads these lists; those
mirrors can see your computer's address. Find then shows the models, marked
**Kept by N mirrors**. Searching the lists happens on your device.

With **Sovereign peer downloads** on, Find also reads the lists of computers that share
models over BitTorrent without an address anyone can reach, marked **Kept by N
computers over BitTorrent**. Reading those lists joins the public BitTorrent
network (its DHT and the list's swarm), which shows your computer's address to
other people there.

Choosing **Keep a copy** checks where the copy says it came from against
Hugging Face. The review tells you whether the files match, differ, or couldn't
be confirmed because Hugging Face no longer has them. Every file is checked
against its fingerprint while it downloads, and the copy is kept under your own
key.

If a listing cannot be downloaded completely, choose another ready version or
ask its publisher for a complete kit. Installing Skulk is not required to use
Sovereign's independent recovery path.

## Protect it beyond this computer

In **Library**, choose **Save recovery kit**. Save the resulting `.foxkit` on
another drive. This one file contains the complete captured model, companions,
original model cards, unknown card properties and signed provenance.

Alternatively, add a connected drive or mounted NAS folder under **Settings →
Storage → Backup folders → Add backup folder**. Then choose **Back up** on a
saved model and review that destination. A completed backup is read back and
verified. Remembering a folder does not schedule backups automatically. A missing
drive stops the operation; it does not redirect it somewhere else.

To carry one or more models on a USB stick or external drive that anyone can
verify without installing Sovereign, open **Library → Portable drive** (**Save
to USB / Offline Drive**). Choose the verified copies to include, give the kit a
label and an optional new folder path on your drive, and start the export.
Sovereign writes a self-contained, readback-verified folder containing the model
files, `PORTABLE_MANIFEST.json`, `SHA256SUMS`, plain-English `README.txt`
instructions (Skulk, Ollama, llama.cpp, LM Studio, MLX), and a zero-dependency
`verify_offline.py` script. Large exports run in the background in **Activity**
with **Stop** and a saved folder path and verification command once complete.

A kit or portable drive folder is not encrypted. Use OS disk encryption
(FileVault, LUKS, or BitLocker) if you need confidentiality on a physical drive.
A second file on the same device does not protect against losing that device.
Original files and older backups remain under your control.

## Use a saved model in a local runner

Saving a copy does not run it. When you are ready, open **Library**,
find the version you want and choose **Use this model**.

### Start it in Skulk

With Sovereign 1.1 and a compatible Skulk 2.6 installation, you can use an
eligible text model directly.

1. If Skulk is closed, you can open it yourself or choose **Allow and start**
   when prompted. Sovereign remembers that choice. You can turn off
   **Start Skulk when I use a model** in **Settings → Skulk** later.
2. Check the cluster name before you choose **Connect to Skulk**. This lets
   Skulk show eligible Library copies in Model Store. You still decide
   which model to start.
3. Check the exact copy. Choose **Use in Skulk** for a matching registry
   model. For an eligible copy signed by your Library, **Approve and start**
   adds it to Skulk as a custom model and starts it. Wait for **Ready in Skulk**.

Keep the Library drive connected. If a start fails, check the space on the
destination computer and the memory available to Skulk, then choose
**Check again**. A check alone does not start a model. You can
disconnect your Library in **Settings → Skulk** to stop new requests. Models
already imported into Skulk stay there.

### Use another app or prepare a folder

Choose **Other apps** or **Other apps & folders** if prompted. Pick a
runtime or a plain folder. Choose a new folder or leave the destination
blank. Sovereign verifies the files and prepares a separate folder with
instructions for that runtime. It never overwrites an existing folder.
Allow space for a full copy if your drive cannot share the file data.
This works without connecting to Skulk.

### If you saved a model in Sovereign 1.0

Before upgrading, save a recovery kit on another drive and keep a backup of
your original Library. In 1.1, open **Library** and check the version you
saved. Some older copies lack enough information for Skulk to run them
directly. You can still prepare a folder without downloading the model again.
If you return to 1.0, use the pre-upgrade backup. Keep the newer Library
separate so that you can recover copies you added after upgrading.

## Your Library and Settings

**Library** lists your saved models. **Remove from Library** on a saved model
deletes that copy and its files after you confirm; it can't be undone. Recovery
kits and backups on other drives are kept, so you can bring the model back from
one of those. If the model was shared through **Help keep models available**,
Sovereign stops sharing it unless another saved copy provides the same model.

**Settings** has these choices, plus a **Sharing** link to the Sharing screen:

- **Storage → Library location:** where model copies are kept. Choose **Change
  location** to use any connected drive, mounted network share (NAS) or folder.
  New saves go there. Copies you already have keep working where they are, and
  Sovereign offers to move them: each file is read back from the new drive
  before the original is removed. If the drive is disconnected, saving stops
  and asks you to connect it; Sovereign never falls back to this computer's
  drive unless you choose that.
- **Storage → Backup folders:** the drives and folders **Back up** can use.
- **Search sources and privacy:** Hugging Face search, your Hugging Face token,
  Pirate Face search and separate peer download settings.
- **Appearance → Theme:** light or dark.

## Send a copy to someone

**Share → Save kit to send** prepares a complete kit for your own drive or
file-transfer service. Review the capture before sending: its original documents
and metadata may contain private details. The recipient can recover after your
computer goes offline. Sovereign sends no message and starts no mirror for you.

**Recovery instructions** gives you the exact archive and public verification-key
identifiers for this saved copy, with a copy control for your own note. Keep the
instructions separately. Confirm the full key with the recipient through an
existing trusted conversation. A key delivered beside an unfamiliar kit does not
prove who sent it. These public identifiers reveal no private signing key.

For a separate public mirror, choose **Share → Review public mirror**. You must
review public files and redistribution terms before preparing a public copy,
then separately review and approve a one-hour serving session. A mirror needs a
reachable, awake computer. Direct HTTP sharing is not encrypted or anonymous.
For this one-hour session Sovereign does not configure your router or prove
external reachability. (**Help keep models available**, below, is different: it
can ask your router to open a port.) A `.foxhandoff` sharing file refers to a
supplier; it does not contain model files and cannot replace an offline
recovery kit.

Inside **Share**, Sovereign also offers two optional bridge exports below
decentralized sharing, both running as tracked cancellable background jobs in
**Activity**:

- **Export IPFS CAR v1:** writes a deterministic, readback-verified `.car`
  archive and gives you its exact root CIDv1 and `ipfs://` URI so you can pin or
  share the copy on Kubo, Storacha, or any IPFS node.
- **Also mirror to your Hugging Face account:** optionally publishes an
  additional verified mirror to a repository under your own Hugging Face
  namespace while keeping decentralized sharing as your primary safeguard. Enter
  your target `username/repo` and choose public or private, click **Review
  mirror & licence** to inspect the detected licence, warnings, and
  `SOVEREIGN_PROVENANCE.md` preview, paste a Hugging Face **write** token (a
  token entered in the mirror sheet stays strictly in memory and is never
  written to disk or job receipts; or leave it blank to reuse a Settings token
  stored in your OS keychain), confirm
  responsibility, and choose **Publish mirror to Hugging Face**. Every mirror
  embeds `SOVEREIGN_PROVENANCE.md` and `sovereign-manifest.json` so visitors
  clearly see it is an independent preserved mirror and can recover the exact
  manifest ID on Sovereign or Pirate Face if Hugging Face ever removes the repo.

## Help keep models available

**Help keep models available**, on the **Sharing** screen, lets this computer
share your saved models with anyone who wants their own verified copy, for as
long as you keep it on. It is off until you turn it on. Everyone who downloads
checks every byte, so nobody has to trust your computer.

**Turn on** opens **Share your backups with everyone**. It has these steps:

1. **What to share:** every saved model whose licence allows it (new ones join
   on their own, and you can keep any one back), or only the ones you choose.
2. **Licences that allow sharing:** a model is shared only if every part has a
   licence that is switched on. Licences are grouped in families such as
   permissive, copyleft and non-commercial. Models with no licence, or an
   unknown one, always stay private.
3. **How people find this computer:**
   - **Public address (optional):** only if people outside your network reach
     this computer through an address of your own, such as a port forward or a
     reverse proxy. Leave it empty otherwise.
   - **Announce on the BitTorrent DHT** (on by default): publishes this
     computer's public address and mirror port on the public BitTorrent DHT as
     a Sovereign mirror, only while people outside your network can reach it.
   - **Publish to Nostr relays** (on by default): publishes this computer's
     signed card, with its address (and your cloud storage address, if any), to
     the public Nostr relays listed there, when it can be reached. While models
     are shared over BitTorrent, it also publishes a signed listing card saying
     which models this computer shares, even when it can't be reached directly.
     The relays see your computer's address when it publishes or reads.
4. **Pirate Face:** **Also share on Pirate Face**, on by default when the
   BitTorrent component is included. Sovereign requests metadata from
   [Pirate Face](https://pirateface.co/) for the models you choose to share.
   It checks the pieces against the original torrent and offers matching files
   in that same swarm. People using the original magnet can get those pieces
   even if you only kept one variant. Sovereign uses your stored bytes and
   does not fetch missing model files to share. Peers see your computer's
   address. Clear this option to leave Pirate Face sharing off.
5. **What others can see:**
   - Anyone who connects can download the shared models and sees this
     computer's address. Direct sharing isn't anonymous or encrypted.
   - Shared models are also shared over BitTorrent, one file at a time, so
     people can download them even when your computer can't be reached
     directly. People downloading that way see your computer's address too.
   - **Limit uploads** is off by default: uploads are counted but never
     stopped. Turn it on to set a daily and a monthly limit, which covers
     direct and BitTorrent sharing alike; sharing pauses when one is reached
     and resumes when it renews.
   - **Ask my router to open port …** (on by default, shown only when you
     didn't enter a public address): Sovereign asks your router (UPnP /
     NAT-PMP) to forward the sharing port, and the port BitTorrent sharing uses,
     to this computer while sharing is on. Turn it off to leave your router
     exactly as it is.
   - Sharing keeps running after you restart this computer, for one year, then
     asks again.

On first setup, a single summary card and one consent line appear at the top
(with **Customize licences, limits & network** underneath for changing any of
the five steps above), for example: "Keep sharing these models from this
computer until I turn it off, and share them over BitTorrent, listed on the
BitTorrent DHT, and announce this computer publicly on the BitTorrent DHT and
5 Nostr relays, and share matching Pirate Face torrents, and ask my router to
open
port 8743." **Start sharing** is available once you tick it.

Once BitTorrent sharing is on, two things happen whatever you chose under **How
people find this computer**: your computer takes part in the public BitTorrent
DHT, so anyone looking up one of the shared files finds your computer among the
people sharing it; and the files you share are listed on the DHT under this
computer's own key, so anyone can look up which models it shares. The DHT
switch covers only announcing this computer's address as a mirror.

While sharing, the panel says how many models and files are shared, how much
was uploaded today and this month, whether the router opened the port, refused,
or opened it behind an internet provider that shares one address among many
customers (so people outside still can't reach this computer directly), and
whether each announcement is happening. **Change what's shared** reopens the
same steps. **Turn off** stops sharing at once; nothing is deleted.

The consent lasts one year. Until it ends or you turn it off, opening Sovereign
resumes sharing, the router request and the announcements without asking again.

If you agreed to sharing in an earlier version, the panel shows **Review
sharing over BitTorrent**: nothing is shared over BitTorrent until you agree to
it there.

## What becomes public, and how to turn it off

| What | Who can see it | On by default? | How to turn it off |
| --- | --- | --- | --- |
| Hugging Face search | huggingface.co sees your search words and your computer's address | Yes | **Also search: Hugging Face** in Find, or **Settings → Search sources and privacy** |
| Pirate Face search | pirateface.co sees your search words and your computer's address | No | **Also search: Pirate Face** in Find, or **Settings → Search sources and privacy** |
| Sovereign peer downloads | Public BitTorrent peers see your address when reading listings or downloading files | No | **Settings → Search sources and privacy → Sovereign peer downloads** |
| Pirate Face downloads | Pirate Face sees torrent requests and public BitTorrent peers see your address | No | **Settings → Search sources and privacy → Pirate Face downloads** |
| BitTorrent sharing and its DHT listing | Anyone can look up which models your computer shares; people downloading see its address | Only after you agree to **Help keep models available** | **Turn off** under **Sharing → Help keep models available** |
| DHT mirror announcement | Anyone can look up your computer's public address as a Sovereign mirror | Yes, inside the sharing consent | **Announce on the BitTorrent DHT** under **Change what's shared** |
| Nostr cards and listing cards | Anyone can read your mirror's address, or which models your computer shares; relays see your address | Yes, inside the sharing consent | **Publish to Nostr relays** under **Change what's shared** |
| Pirate Face sharing | pirateface.co sees lookups for shared repositories. Peers in the swarm see your address | Yes, inside the sharing consent (when BitTorrent is included) | **Also share on Pirate Face** under **Change what's shared** |
| Router port mapping | Your router opens ports so people outside can reach this computer | Yes, inside the sharing consent, when no public address is entered | **Ask my router to open port …** under **Change what's shared** |
| One-hour public copy | Anyone who can reach the address can download that copy and sees your computer's address | No | **Stop** in Activity; it also ends on its own after one hour |
| Also mirror to Hugging Face | huggingface.co receives the mirrored model files, `SOVEREIGN_PROVENANCE.md`, and `sovereign-manifest.json` under your account (public or private, as you choose); a token entered in the mirror sheet stays in memory only (a reused Settings token stays in your OS keychain) | No | Opt-in per copy inside **Share**; **Stop** cancels an active upload, and you control or delete the repo on Hugging Face |

After you choose sources, opening **Find** refreshes Foxlight listings older
than 24 hours from registry.foxlight.ai. **Search saved listings only** pauses
automatic updates. Reading community mirror lists shows your address to those
mirrors. Every download shows your address to the site that sends the files. Saving or restoring a model does not turn on public sharing. If you
already chose to share all eligible models, a new eligible copy can join
automatically under that choice. Review the selection in **Sharing**.

## Recover, including on a replacement computer

1. Install Sovereign and choose **Open recovery kit**, or **Choose a recovery
   kit** on the first-launch screen. Select the `.foxkit` file. The original
   registry, sender and Skulk Core can all be unavailable.
2. Compare the complete verification key with the sender through a separately
   trusted channel. Review the exact capture, then explicitly accept that key
   for this copy. Software signing and capture acceptance are separate. This
   choice grants no registry approval, upstream authorship or code permission.
3. Choose **Import verified copy**. After all checks succeed, open **Library**.
4. Choose **Restore files**. Activity offers **Open restored folder** on success.
   The folder contains the captured model, companions, cards and evidence. No
   existing installation is replaced and no runtime is installed or executed.

A sharing file follows a different path: opening it is offline, but obtaining
its model needs a reviewed connection to a reachable supplier and separate
capture-key acceptance. After receiving, save a complete recovery kit if you want
to recover without that supplier later.

## When something goes wrong

- **Not enough working space:** free space or choose a smaller complete model,
  then review again. Do not confuse storage with model-running memory.
- **Interrupted work:** Activity records what happened. Reopening never silently
  repeats a download; choose **Keep a copy** again to continue a save. Reopening
  starts sharing only if **Help keep models available** is on. Completed copies
  remain available.
- **Disconnected backup drive:** reconnect the original drive and review again.
  Your Library copy is kept.
- **Unfamiliar or changed verification information:** confirm it independently.
  Do not accept a key merely to get past a prompt. Invalid signatures or damaged
  files cannot be treated as a complete recovery.

The current releases are previews. Successful technical tests are distinct from
observed ease of use with nontechnical participants and from runtime, privacy or
community-mirror qualification.
