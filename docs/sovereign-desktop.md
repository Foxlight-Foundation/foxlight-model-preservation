# Independent Sovereign Library

For the everyday install/find/preserve/share/recover journey, start with
[Getting started](getting-started.md). This page covers Sovereign 1.1.10
with Core 1.1.2 and Library 1.1.10 on Mac (build 44), Windows (build 23) and
Linux (revision 30). It includes guided
entry choices, separate kit/public-mirror sharing, copyable recipient
verification instructions, backup folders and **Help keep models available**
with cloud storage, a public address, DHT/Nostr choices and receiving through
discovered mirrors. An installed app does not gain new controls merely because
this document or the source changed; install the matching release.

Sovereign can browse the public model catalog, privately preserve a supported
exact model selection, save a portable recovery kit and restore its files without
Skulk Core, a managed capability SDK, a GPU or a hosted account. The native macOS
shell uses the same Library interface as the public local launcher, and so
does the [Windows app](windows-distribution.md). The public Python installation archive provides this interface; signed native
Mac, Windows and APT releases have separate publication and qualification gates.

The [Linux desktop recipe](linux-distribution.md) builds offline Debian candidates
with a native GTK/WebKit window and bundled public runtime. Signed APT publication
and its broader installed qualification remain separate from those candidates.

## Model information

Core 0.24 / Library 0.20 describe model uses from captured tasks, capabilities,
pipeline tags, structured source claims and declared input/output types. Library
0.20 adds the Sovereign Horizon interface. The native build 6 recipe pins that
same authenticated public cohort. Native signing,
notarization, installation and public final-container publication remain
separate checks; Python releases do not silently replace an installed app.

Find accepts everyday terms such as **writing**, **images**, **voice** or a model
name. **What would you like to do?** filters declared uses. Matching descriptions
share a card on each results page; file format, precision and file label still
identify each independently reviewable version. Counts refer to model versions,
not unique model families. No variant is recommended or downloaded automatically.

Library searches the descriptions already saved on the device. **About this
model** shows available source, base model, stated text context, listed languages,
license and runtime notes. Common PMF metadata works without a Skulk profile;
recognized retained cards add their existing metadata. Missing descriptions or
unreadable optional details remain explicit. These excerpts never rewrite the
original cards, unknown properties, signed wrappers or recovery data.

**Works with** and **Produces** distinguish understanding pictures from creating
them, video understanding from video generation, and speech input from speech
output. Reasoning and document-search uses remain visible alongside other model
capabilities. Names, file sizes and a coarse text-compatibility flag do not invent
uses. A source listing can declare `image-text-to-text` without requiring Skulk.

Main capability labels use the captured model card and structured source/file
evidence. **About this model** names those information sources. Additional
automated interpretations remain attributed, with bounded unverified notes when
available; they do not supply capability labels or input/output types. They can
describe an internal component rather than a usable model feature, and may be
mistaken. Sovereign does not rewrite the original claims or their confidence.

A reported image companion that is not listed with a selected download is
explained separately, with help describing image projectors. A repository listing
or a claim marked `complete` does not prove that the selected download contains
that companion. Missing-file-map and unsupported-companion guards stay in force.
The review remains authoritative about the exact selection being preserved.
For saved copies, presence caveats use the archive's root-member file list,
including additional captured files, rather than the earlier download's map.
File presence is still distinct from registry coverage or usable runtime support.
An exact card-selected projector already in the file map is not treated as
missing merely because a repository inventory lists alternative projector
precisions. Other incomplete or missing-file claims remain visible.
Explicit input/output direction survives preservation; only independently added
PMF workloads contribute additional default modalities.

Saved-copy descriptions can read original retained-card documents up to the
existing 8 MiB metadata limit, accommodating ordinary registry publication proofs
larger than the former 512 KiB preview cap. These reads remain optional, local and
independent of restoring/verifying the copy; no weight file is read to describe it.
The display summary stays bounded to 1,536 serialized JSON bytes. Original card,
catalog and proof bytes, unknown properties, archive identities and trust checks
remain unchanged. Core-backed pages use the same presentation when their host
supplies the optional details; older hosts retain task-based descriptions.

**Verification details** explains why an exact digital fingerprint is retained.
Info buttons work on hover, keyboard focus and touch. Accepting a sender's key
still requires an independent trusted comparison; descriptions and signed
listings do not establish quality, safety, current registry approval or runtime
compatibility. Data size means storage, not the memory needed to run a model.

## Everyday use

Select `requirements-desktop.lock` from a verified v2 Library installation
archive ([instructions](installation.md#select-the-independent-desktop-profile)),
then launch `foxlight-sovereign` with both public packages installed,
or open the self-contained Mac app built below. First launch opens **Find**. Once you have saved copies, reopening starts
in **Library**.
A new Library offers **Use all sources** and **Choose sources** before
the first browse. **Use all sources** includes the signed Foxlight catalog,
Sovereign mirror and peer listings, searches on Hugging Face, OpenFace and
Pirate Face, peer downloads on all three networks, and the optional OpenFace
and Pirate Face trackers. These trackers help locate peers during a download.
Each can see your IP address, the requested torrent and transfer counts.
The third-party searches send your search words to their respective sites.
Choosing all sources never enables sharing, uploading or rescue requests.

**Choose sources** starts with the same search sites, downloads and trackers
checked. Uncheck anything you don’t want and select **Save choices**. Going
back discards the draft. You can change these choices later in **Settings**.
On a managed installation the operator makes the choice for the store host
and can adjust search switches and **Peer downloads** in Find. An existing
Library keeps its settings and skips the new prompt. An old peer permission
alone does not grant either of the new tracker permissions.

No bootstrap file or account is needed. Searching the
registry listings uses the accepted signed catalog on this device and continues
to work offline. After you choose sources, opening **Find** refreshes the
Foxlight catalog if the last successful update was over 24 hours ago. You can
keep searching the saved catalog during the update or choose **Refresh catalog**
to check sooner. **Search saved listings only** pauses automatic refreshes.
The first-launch screen contacts nothing.

In **Find**, choose Hugging Face, Pirate Face and
[OpenFace](openface.md) independently under **Also search**. Start typing a
model name to search those sites. A blank search shows the registry and
Sovereign listings. **Across model networks** groups results with the same
repository name on one card. Look for the source names on the card and open
**Versions and files** to review each source’s copy.

Find ranks the results it has received across sources. Exact names come first,
then names starting with your search, then names containing it. Family names,
aliases and descriptive matches follow. For example, searching for `Qwen`
shows Qwen models before DeepSeek distillations with Qwen in the name.
Open **Related models** at the bottom to see packages that only match through
a component such as a Qwen text encoder. The registry ignores internal review
records. Loading more results adds them in relevance order.

The line below the switches shows where your search words go. **Search saved listings only** pauses online searches without
changing those choices. Clear the search box before resuming if you want
to keep the current words private.

Type a filename like `model.gguf` or a repository name like `owner/model`
to search the selected networks. To inspect a local file, include its path,
such as `./model.gguf` or `models/model.gguf`. Find keeps recognizable paths
on this device unless you choose **Search online**. That sends the path as
search text to the sites shown beside the button. Editing the text or
changing your source choices resets this permission.

Paste an [OpenFace model link](openface.md#paste-a-model-link) into Find.
With OpenFace on, Sovereign checks the model and archive part with that
catalog alone. Check the version shown and choose **Keep a copy**.
**Versions and files** shows the full revision and file list.

Pasted addresses stay on this device. For recognized Hugging Face and
Pirate Face links, choose **Search online** to send only the model name,
such as `owner/model`, to your selected sites. If Find cannot pick out a
model name, type it into the search box instead.

Find groups results from the same repository. When it recognizes the exact
archive or file selection you saved, choose **Open in Library** to go straight
to that copy. This checks the saved copy on your device and starts no
download. Choose **Show all saved models** to see the rest of your Library.

**A version is in your Library** means you have a related copy. The format
and compression beside the note describe your saved copy. A repository or
model name alone cannot identify the exact files. Find checks the Sovereign
archive ID or a saved record of the exact OpenFace selection or registry
listing. For Hugging Face and Pirate Face, Find can recognize a saved
selection once you review the revision and files. If several saved versions
match, choose the one you want.

When Find knows about several quantizations, select **Choose quantization**,
pick one, then select **Keep a copy**. Use **Change** to switch before saving.
For results from enabled Hugging Face and Pirate Face searches, Find checks
public file metadata for visible models and the next few as you scroll. It asks
each site only about its own matches. These checks do not start a download
or contact peers or trackers. Find remembers the choices briefly in memory.
If a check fails, **Keep a copy** checks the files when you ask to save.
Choosing a quantization starts no download. You can review the size and destination before saving.

Use **Versions and files** for other revisions, sources and individual files.
Searching and opening a saved copy leave your peer and sharing settings alone.

To offer a backup you already share, choose **Sharing → OpenFace → Add a
model**. Review the matching files and choose **Share on OpenFace**.
Each choice has a visible status and **Stop** button, even while paused.
Stopping leaves your files and other networks alone. See
[OpenFace sharing](openface.md#share-from-sovereign) and the separate
[download choice](openface.md#keep-a-copy).

Search in Find is not entirely local, though. Unless turned off, the same search
words go to Hugging Face (see [Hugging Face as a source](#hugging-face-as-a-source)),
and the first time Find shows its model list in a session it reads community
mirrors' signed lists (see [Community mirror holdings](#community-mirror-holdings)).
**Also search: Hugging Face / Pirate Face** switches sit beside the search box;
the same choices are under **Settings → Search sources and privacy**.

The registry section shows only listings with a complete supported signed file selection,
including required companions. **Also show listings Sovereign can't save yet**
keeps incomplete or unsupported selections inspectable with their explanation.
This is a preservation-format check, not a host reachability test or a claim
that the model runs on this device. Saving still checks freshness, storage and
connection permissions. Changing filters starts no connections.

Choose **Keep a copy** for a supported selection. **Review before saving**
includes the exact card, full selected companion repositories, download size,
free working space, verified file count, publication freshness and connection
disclosure. When the exact selection contains its card-selected image projector,
the review explicitly says that image companion is included. **Keep a copy** at
the bottom of the review is the confirmation and starts a finite, private
background job. Licence terms with conditions, a copy whose origin couldn't be
confirmed, or a historical selection each ask for their own tick first. Each file must match its original signed size
and SHA-256. The original model card, all properties and signed publication proof
are retained in the PMF capture. No model code or runtime is executed.

**Library** contains complete saved PMF copies. **Save recovery kit** prepares a
kit and opens a download/save dialog. **Restore files** verifies the copy and
writes a fresh private folder, including all captured members and source
documents. **Remove from Library** deletes one saved copy and its files after an
explicit confirmation; recovery kits and backups on other drives are kept, and
a model shared through **Help keep models available** stops being shared unless
another saved copy provides it. **Activity** retains outcomes and provides the
completed kit download or **Open restored folder** action after the original
view closes.

A running save shows a ring per stage (for example Download, Check & sign and
Store), the active stage's percentage, bytes, speed and estimated time left, and
**Stop**. After a restart or a lost connection, choose **Resume download**
in **Activity** to review the same Find selection again. Reconnect the Library
drive first if needed. Reopening the app never restarts a download by itself.
Sovereign checks access, terms and source permissions again. If the selection
has changed, return to Find.

On the same drive, Sovereign checks finished files against their expected
length and SHA-256 before moving them into the new save. A partial download
can continue from the first missing byte when the server supports it.
If space is tight, Sovereign counts overlapping bytes only once. When only
the remainder of a mirror download fits, it resumes that transfer directly.
Gated models still use Hugging Face only. Sovereign checks the whole file
before saving it. A server that ignores a
range request or a file that fails verification may require a fresh download.
Keep the stopped entry until the save finishes. **Remove from Activity**
discards that job’s working files and any kit prepared for download.
**Clear finished** removes all finished entries after a second click.
Neither deletes a saved copy. After a
save of a model whose licence is on the sharing list, while sharing is off,
Activity asks once **Help keep this model available?**: **Review sharing**
opens the sharing review for that model, **Not now** is never asked again, and
neither answer shares anything.

**Open recovery kit** works without the original Core or registry. Its review
shows the exact archive and capture-key fingerprints. A kit's self-signature
does not establish authorship: independently check those fingerprints before
accepting them. Acceptance permits verification of this exact capture; it grants
neither registry authority nor permission to run code. Legacy preservation kits
are losslessly converted to PMF; existing PMF kits keep their original identity.
Unknown card data and source documents remain opaque and are preserved.

## Other listed copies from followed sources

Independent-source results show how many followed sources list the exact same
manifest and how many direct addresses they suggest. Matching a friendly name
alone does not combine copies. These are saved supplier hints, not observations
that bytes are online or independently operated.

In **Review signed details**, **Other listed copies** offers an unchecked choice
to also try routes from other sources you already follow. Changing that choice
requires a new review showing the actual selected addresses. The app permits at
most sixteen direct routes and retains each supplier statement separately. It
rechecks those exact saved statements before the metadata request; changing or
stopping a selected source invalidates the review before connecting.

Only the original selected source's candidate model-key policy is used. Another
source's keys do not become model or registry authority. The original signed
envelope is inspected before a separate exact-copy key choice and private model
transfer. A different-name or same-name listing with another manifest cannot
substitute for the selected copy. Metadata requests download no model weights;
receiving still verifies every selected object and retains the original card,
unknown fields and provenance documents.

Connection choices remain explicit. HTTP is unencrypted; permission for private
network addresses permits a nearby computer or NAS, not anonymity. HTTP-only
addresses cannot start their request while HTTP is blocked. Peer/protected hints
are retained in their supplier statements but are not translated to gateways or
contacted by this screen. If the primary listing has only peer routes, an
explicitly reviewed direct route from another followed source can still supply
the same exact model. Standalone peer tools remain available separately.

Once independently accepted metadata is retained, stopping a source does not
revoke a saved model, delete its files or change its signing policy. Neither this
flow nor following/searching a source starts sharing, seeding or model execution.

## Settings

**Settings** gathers every choice in one place:

- **Storage:** where model copies are kept (**Library location**), and
  **Backup folders**.
- **Search sources and privacy:** Hugging Face search (on by default), the
  Hugging Face token, Pirate Face and OpenFace search, and separate choices
  for Sovereign, OpenFace and Pirate Face peer downloads. You can turn each
  tracker off without losing peer downloads. Turning off a network’s peer
  downloads also clears its tracker permission.
- **Sharing:** a link to **Help keep models available** and its options, which
  stay together under Sharing.
- **Appearance:** **Theme**, light or dark.

Find has the same Hugging Face and Pirate Face switches beside its search box
(**Also search**), and asks before the first swarm download; the Library page
says where copies are kept, with a link to change it.

## Where model copies are kept

By default, model copies live in Sovereign's own data folder on the system drive.
In **Settings → Storage → Where model copies are kept → Change location**, choose any
connected drive, mounted network share (NAS) or folder. Sovereign creates one
dedicated folder there (or uses an empty one you pick) and marks it as this
Sovereign's Library. From then on, new saves, downloads in progress, uploaded
kits, exported kits, restored folders and published copies' stores go there, and
the free-space check before a save measures that drive. Keys, settings and the
activity journal stay on this computer.

Copies you already have keep working where they are. The Library offers to
move them: each copy is copied to the new folder, every file is read back from
the new drive and the copy's signatures are checked before the switch, and only
then is the original removed. A move waits until no save, export or sharing
session is running, and new saves wait while it runs. Stopping a move keeps
whatever has not been moved yet where it was.

If the drive is unplugged, saving stops with a message to connect it; Sovereign
never recreates the folder or falls back to the system drive on its own. Copies
on other connected folders keep working. **Keep new copies on this computer**
switches back without moving or deleting anything, and choosing the same
folder again reattaches it with its copies.

A Library folder belongs to one Sovereign. A folder holding another Sovereign's
marker is refused, so two computers can't write to the same folder on a NAS.
Drive formats and shares that can't hold owner-only permissions (for example
exFAT, or some network shares) are accepted, and the Library says that other
people who can use that drive can read the copies; every file is checked
against its fingerprint before it is shared or exported. Copies kept by **Help
keep models available** for other people live in the Library folder too; moving
them pauses serving only while that pool itself is copied and checked.

## Backup folders and public sharing

These controls are included in Sovereign 1.1.10 and Library 1.1.10.
**Help keep models available** first appeared in Library 0.23;
cloud storage, the public address, the DHT/Nostr choices and the bundled DHT
binding arrived in Library 0.24. Earlier native apps and Python archives do not
acquire them automatically.

### Keep a complete backup on another drive

In **Settings → Storage → Backup folders → Add backup folder**, choose a connected
drive or mounted NAS.
The Mac shell offers a native folder picker; the Linux desktop package includes
Zenity for folder selection. Its interactive request permits up to ten minutes;
cancelling the request or quitting stops its owned picker process. Ordinary
controls keep their short timeout. The local browser launcher also accepts a path.
Review the name, exact folder, that destination’s observed free space and encryption disclosure,
then confirm. Setup creates at most one private folder directly inside an
existing parent; it never mounts a drive, creates missing parent paths, changes
shared-folder permissions or copies a model automatically.

In **Library → Back up**, choose a remembered folder and review the exact kit
and destination. Long Unicode destination lists are paged without probing drives.
Closing the app waits for accepted folder review/setup calls before releasing
its exclusive Library ownership; an unavailable NAS can delay that shutdown.
The durable job writes a new `.foxkit`, reads back every object
and verifies its hash before publishing the file. Original folder identities
and the destination marker must still match. A missing or replaced drive stops
the job; the original Library copy stays intact. Activity records success only
after readback. Each backup is a new file; earlier kits are not overwritten.

The backup is complete: weights, companions, cards, unknown card properties and
signed evidence travel together. Open it on a fresh device through **Open
recovery kit**, independently confirm its capture keys, and **Restore files**
even when the original app, Core and registry are gone. No private signing key,
model execution or Skulk installation is required. Kits are not encrypted by
this feature; use the drive's own encryption and access controls.

**Forget folder** removes only this device's settings, without contacting the
drive or deleting a file. Old kits and archive retention remain under the
operator's control. Folder connectivity is checked during the explicit operation,
not while browsing the locally saved list. A folder on the same filesystem is
identified as such; it does not protect against losing that drive. Different
filesystems alone do not establish independent operators or failure domains.
This adds secondary backups; the primary Library and private keys remain in
its local home. NAS use still depends on the filesystem semantics described in
the [protocol](protocol.md#storage-and-publication).

### Prepare a public copy, then choose when to serve it

In **Library → Share**, inspect the redistribution terms for each data member.
A public copy is a network PMF (the `foxlight.public-preservation.v1` profile in
[PMF](portable-model-format.md#public-network-profile)) signed by this computer's
separate publishing key. Its identity depends only on the public selection, so
everyone who shares the same model under the same terms shares one identity and
their mirrors serve each other's recipients. A private capture's installed-record
history and owner-only capture notices are excluded. Public original card fields,
unknown card properties and retained signed registry evidence remain unchanged.
An already-public original keeps its exact signed payload inside the PMF, including
payloads that omit optional default-valued fields, so its original identity stays
recoverable. A copy received from another person's mirror is already public:
sharing it keeps its exact identity and signer, with no new publication. Common
PMF archives without a supported projection remain restorable and are refused
for sharing rather than silently flattened.

Review the complete public descriptor, file list, decoded original card fields
(including unknown properties) and terms, then choose **Create public copy**.
Readable cards and the unchanged descriptor use a separate hash-bound metadata
response within the existing 8 MiB limit, so ordinary signed registry proofs do
not overflow compact controls. A missing or changed review cannot reach consent. A publisher declaration does not establish
upstream authorship, a redistribution license, registry approval or runtime
compatibility. The original private archive stays intact. Complete verified
public bytes are retained by the public mirror core; no listener or public
listing starts as a side effect of creating that copy.

After the retained mirror and its receipt are durable, Sovereign removes only
its disposable publication staging copies. Failed or interrupted staging remains
private until you choose **Remove temporary sharing files** in Activity. Active
publication work cannot be removed. That control keeps Library copies, retained
public mirrors and every recovery kit.

In **Sharing → Review sharing**, separately approve a one-hour HTTP session.
Additional model selections, followed sources or native peer policies configured
through standalone tools refuse in this single-model HTTP review. The broader
operator configuration is kept for review with those tools.
A mirror configured for native peers or with HTTP disabled is refused rather
than inheriting permission or changing the operator’s transport choices.
Its daily and monthly UTC upload allowances are shown and retained across
sessions. Starting again does not reset those counters. A second simultaneous
session is refused; private download, kit and restore jobs can continue while
the mirror runs. **Stop** drains its owned connections and retains all copies.
Quit stops sharing safely; reopening never silently resumes a one-hour
session. Only the separate standing consent of **Help keep models available**
resumes serving after a restart. Advanced
operator-controlled retention uses the existing [persistent mirror
commands](persistent-mirrors.md), with no remote deletion path.

After the exact public closure has verified for serving, **Activity → Save
sharing file for recipient** downloads one `.foxhandoff`. Send it through a
channel you choose; Sovereign sends no messages. The file contains public
metadata, candidate keys and a direct HTTP route, not private keys or weights.
Its suggested address is this computer's locally selected network address; it
is not a reachability test, public listing, NAT traversal or router setup. The
computer must remain awake and reachable while the recipient downloads. A new
session needs a fresh sharing file because its listener port can change.
The app offers the file only while that original session is active and its
exact selection remains admitted and verified for serving. Blocking a model or
excluding it after integrity failure revokes the action.

Usually leave the optional recipient address empty. On an isolated LAN without
a default route, enter this computer’s reachable IPv4 address from Network
settings, choose **Review address change**, then give fresh session consent.
An explicitly reviewed address needs no external route lookup. Failure of
automatic address selection stops the session and asks for that review; it does
not switch transport or configure a router.

### Help keep models available

One switch, **Help keep models available**, turns this computer into a
long-lived mirror of its backups. There is one choice, not a step per model:

- **Share every backed-up model whose licence allows it** (the default), or
  **only the models I choose**. With the first, new backups join on their own.
- **One licence policy** covers every model. Licences come in families, each
  with its own switch and a checklist of its exact identifiers:
  **Permissive** (Apache-2.0, MIT, the BSD licences, 0BSD, ISC, zlib, the
  Unlicense, CC0-1.0), **Attribution** (CC-BY-4.0, CC-BY-3.0), **Copyleft**
  (GPL-2.0, GPL-3.0, LGPL-2.1, LGPL-3.0, AGPL-3.0, MPL-2.0, CC-BY-SA-4.0),
  **Responsible AI** (the OpenRAIL family and BLOOM RAIL), **Non-commercial**
  (CC-BY-NC-4.0, CC-BY-NC-SA-4.0, the Qwen and Tongyi Qianwen research licences
  and the FAIR non-commercial research licence) and **Custom model terms**
  (Llama 2, 3, 3.1, 3.2, 3.3 and 4, Gemma, Qwen and Tongyi Qianwen).
  - The defaults follow Hugging Face: a model Hugging Face hosts publicly, gated
    behind a licence acceptance or not, is not restricted further here. Every
    family is on, including makers' own terms that allow redistribution.
  - Switch **Non-commercial** off if you run the mirror commercially.
  - Grok 2, DeepFloyd IF and Apple's research licence are listed but off: we
    couldn't confirm their terms let anyone redistribute the model, and each says
    so.
  - Llama 3.2 and Llama 4 have their own switches. Meta's terms don't license
    the Llama 3.2 vision models or Llama 4 to people or companies based in the
    EU, so the sheet shows that notice while either is on; operators in the EU
    should switch them off.
  - The `gemma` identifier covers Gemma 1 to 3. Gemma 4 is Apache-2.0, so it
    counts as permissive.
  - A **custom licence id** field adds any other identifier, and the sheet shows
    how many of your backups match. Matching is exact and case-insensitive on the
    licence identifier; the licence comes from the backup itself, or from its
    original model card for registry backups, and common spelled-out names such
    as "MIT License" are recognized. Eligibility follows the licence, never
    whether the original download was gated. A backup with no identifiable
    licence ("unknown", "other" or blank), or with any member outside the policy,
    always stays private. You can keep any single backup back. A policy saved by
    an earlier version keeps exactly the licences it had.
  - The families describe common terms in plain words. This is not legal
    advice: operators are responsible for the terms that apply where they run a
    mirror.
- **No hour limit.** Turning the switch on records one standing consent for a
  year; serving, the router port mapping (if allowed) and the chosen
  announcements then resume whenever the app opens, with no further step.
  Turning it off revokes that consent at once.
- **Upload limits are opt-in.** A new setup has no daily or monthly upload
  limit: uploads are counted and shown, but never stopped. **Limit uploads**
  reveals daily and monthly limits; sharing then pauses for the day or month
  once one is reached. Serving popular models without a limit can use a lot of
  bandwidth, and on a metered connection that can cost money. A policy saved by
  an earlier version keeps the limits it had (20 GiB a day and 300 GiB a month
  were the old defaults); turn **Limit uploads** off in **Change what's
  shared** to remove them. The policy file is then saved in a new format
  (`sovereign.community-mirror.v2`) that older versions refuse rather than
  misread.

### Accepting a model's terms

Keeping or downloading a model works like Hugging Face's gated models. When a
model's licence has use restrictions or conditions to pass on (responsible-AI,
non-commercial or a maker's own terms), or its licence can't be identified, the
download review lists each licence with:

- its name;
- a short plain summary, such as "Non-commercial use only" or "Meta's
  acceptable use policy applies; attribution 'Built with Llama' required";
- a link to its full text, which is also carried in the bundle.

**Keep a copy** stays disabled until you tick the acceptance under **Terms to
accept** ("I accept the …", naming each licence). Sovereign records the acceptance
(`terms-acceptance/<job>.json`: the licences, the definition version and when)
before any byte is fetched; the job links it to the copy it creates. Plain
permissive, attribution and copyleft licences are listed but need no tick. This
describes the terms; it is not legal advice.

Each eligible backup joins as a signed public network PMF, exactly as **Create
public copy** would make it, and the same people sharing the same model and
terms share one identity. On the same disk the mirror links the backup's bytes
instead of copying them, so sharing needs almost no extra space. Withholding a
backup, narrowing the policy or turning the switch off blocks serving; nothing
is ever deleted.

Shared models are also shared over BitTorrent, as Sovereign's own torrents: one
per file, built the same way on every computer, so everyone holding a file helps
the same swarm. They are shared from the stored files (no second copy), upload
only, with no rate limit; daily or monthly upload totals, if you set them, pause
it when reached. People downloading through BitTorrent see this computer's
address, as with direct sharing. Mirrors list these torrents in their signed
`torrents.json`, which Find reads.
If you agreed to sharing before the consent mentioned BitTorrent, nothing is
shared that way until you agree to it: the panel asks, under **Review sharing
over BitTorrent**.

BitTorrent sharing runs a libtorrent session with the public BitTorrent DHT
turned on, whatever **Announce on the BitTorrent DHT** says: that choice covers
only announcing the mirror's own address (below). Each shared file's swarm is
announced on the DHT, so anyone looking up a file finds this computer among its
peers. The session also publishes this computer's signed **listing** as a small
torrent (its holdings, torrent list, object coverage and the signed manifests of
the shared copies) and stores a signed pointer to it in the DHT under the mirror
key (BEP 44). Anyone who knows that key can therefore look up which models this
computer shares. See [listings for computers nobody can
reach](mirror-discovery.md#listings-for-computers-nobody-can-reach).

The mirror serves HTTP on a fixed port (8743 by default) on every network
interface. Sovereign says plainly whether this computer has a public address or
sits behind a router, and asks no outside service. While sharing, it asks the
router to forward that port, and the BitTorrent sharing session's port, to this
computer (UPnP / NAT-PMP), as the sharing consent says. **Ask my router to open
port …**, shown only when no public address is entered and on by default, turns
this off and leaves the router exactly as it is. Someone who started sharing
before this choice existed isn't forwarded until they choose it under **Change
what’s shared**. When the router agrees, the mirror publishes the
router's outside address and forwarded port. A router that refuses, or an
internet provider that shares one public address among customers (carrier-grade
NAT), is reported as such, and the mirror stays reachable from its own network
only, unless you forward a port or run a proxy and enter that **public address**
during setup, or keep a copy in Cloud storage. HTTPS is preferred; a plain
`http://` address gets a warning because downloads are then unencrypted. Direct
HTTP is not anonymous or encrypted: recipients see this computer's address.

Setup also asks, before you consent, whether to **announce on the BitTorrent
DHT** and **publish to Nostr relays**. Both are on by default and each says
plainly what it reveals: this computer's address, published publicly as a
Sovereign mirror, which is not anonymous. Nostr publishing sends the mirror's
signed card (its address, and the cloud storage address if any) when the
computer can be reached. While models are shared over BitTorrent, it also
publishes a signed **listing card** naming this computer's mirror key and the
copies it probably holds, even when the computer has no reachable address, so
anyone can read which models it shares. Relays see the address of whoever
publishes and whoever reads; the sheet lists the default relays. The consent
line names the announcements that are on. While sharing, the status says in
plain sentences
whether each announcement is happening and, if not, why: it is turned off,
nothing is shared yet, there is no reachable address, an `https://` address
cannot be carried by the DHT, or this copy of Sovereign lacks the DHT
component. The DHT announces only while something is actually shared.

The app records which announcement disclosure a consent was given under
(`announce-review.json`, beside the unchanged policy file, so older versions
still read the policy). A consent given in an earlier version, which turned both
announcements on without this disclosure, keeps sharing exactly as before, but
announces nothing on the DHT or Nostr: the status says both are waiting for your
review, and **Choose how people find this computer** shows the same disclosure
and toggles. Saving turns on exactly what you chose, without asking you to
consent to sharing again. Consenting again without the disclosure, for example
in an older version, needs a new review.

**Check address** fetches `/.well-known/sovereign/peers.json` from your public
address, from this computer, and says whether this mirror answered there. It
contacts no other service and, like any visitor, follows public routes only.
It is a best-effort check: success from inside your own network cannot prove
that people elsewhere can reach the address, and many routers cannot loop back
to their own public address, so a failure is not proof either.

**Turning the switch on also announces this mirror on the public BitTorrent
DHT.** Mac and Linux apps built from Library releases after 0.23 bundle the DHT
binding (libtorrent 2.0; not supported on macOS 13). When the mirror is
reachable (this computer has a public address, the router forwarded its port,
or you declared a plain `http://` public URL) and the `announce_dht` mirror
setting is on (the default), it announces its HTTP port under Sovereign's one
well-known rendezvous key every 15 minutes and looks up other mirrors there.
That publishes this computer's public IP address and mirror port, and the fact
that it runs a Sovereign mirror, to DHT nodes and to anyone who looks the key
up. Joining also relays a small amount of DHT traffic for others. The DHT
carries only addresses; every card and byte is still verified. Nothing about
this is anonymous or hidden.

A mirror nobody can reach makes no rendezvous announcement, and turning
`announce_dht` off stops it. Neither keeps this computer off the DHT while it
shares over BitTorrent: the sharing session takes part in the DHT and stores
the listing pointer described above whatever this choice says. Turning **Help
keep models available** off ends that session too. See [mirror
discovery](mirror-discovery.md) for the protocol.

### Open a sharing file without Skulk

In **Find → Independent sources → Open sharing file**, select a `.foxhandoff`
or legacy HTTP invitation. The first review is offline: it authenticates the
included candidate signatures without accepting their keys, following a source,
resolving a host, downloading weights or starting sharing. Confirm capture-key
fingerprints separately with the sender, then choose which keys to accept for
this exact copy. Thresholds and revocations still apply. Review mirrors,
companions, byte allowance and the separate HTTP/private-address permissions
before explicitly starting the download. All selected bytes verify before its
private PMF copy appears in Library. Kit export and file restore then work
without the sender or registry.

This independent app screen currently accepts direct HTTP(S) model handoffs.
Peer/source handoffs remain available through the [standalone handoff
commands](handoffs.md); the screen refuses them explicitly and never substitutes
a gateway or silently joins a swarm. Followed sources remain searchable offline
through the independent-source controls below. Direct HTTP sharing and receiving
are neither encrypted nor anonymous: participants and network observers can
learn network addresses and requested models. These local tests establish no
public-network privacy qualification or independently operated replica count.

The private owner journal advances to `sovereign.local-owner.v2` to represent
backup/publication/sharing jobs. A v1 journal is validated and its original
metadata saved as `journal-before-v2.json` before the new journal is committed.
No weights, card, archive, signature, kit or signed format is migrated. Older
owners refuse the new journal; standalone readers can still verify the unchanged
archives and kits. Copying the old journal over a live newer owner is not a
supported downgrade procedure.

## Trust, privacy and limits

### Follow independent sources

Independent source following requires matching core **0.22.0** and Library
**0.17.0** packages. Earlier published 0.21/0.16 installations retain their
registry catalog and recovery features; they do not include these new controls.
A Python package release does not publish a new signed native application.

In **Find → Independent sources**, choose **Add source file**. The desktop
accepts a direct HTTP(S) source bootstrap or exported offline source cache up to
32 MiB. Opening the file inspects it locally. Check its bootstrap fingerprint,
root keys and threshold with its publisher before choosing **Follow source**.
Source trust authorizes listings only; it does not accept model keys or confer
registry authority. Following a bootstrap offers an update review without
starting a connection. An imported cache is searchable as historical evidence.

**Sources & updates → Review update** starts a finite authenticated TUF metadata
job only after confirmation. Failed updates preserve the last accepted listings
and rollback floors. Search stays on the device, including after restart and
when source hosts are unavailable. Results retain their individual source
attribution and exact manifest IDs. **Stop following** hides that source's
listings and prevents updates; it keeps rollback protection, already inspected
model references, saved copies and recovery kits. No automatic eviction or
deletion is added.

**Review signed details** contacts the selected mirrors for the original signed
manifest, using source-supplied candidate keys only to inspect its signatures.
It fetches no weights and enrolls no model signer. Open the successful metadata
job in **Activity → Review signed model**, independently check the capture-key
fingerprints, and select which keys to accept for that exact copy. The original
threshold and revocations still apply. Review the complete selected byte count,
companions, mirrors and received-byte allowance before **Download & preserve**.
The original signed envelope is pinned byte for byte across this review and
download. Every file verifies before a PMF copy appears in Library; the complete
original archive and signed evidence remain inside it. Existing kit export and
offline restore then work without the source, registry or original host.
The original public capture-key candidates, threshold and revocations travel in
an optional PMF document too. They can be checked after recovery, but remain
candidates requiring independent fingerprint authentication, not inherited trust.

HTTP and private-address permissions are separate for source updates, model
details and weight downloads. Changing metadata connection settings requires a
new review before starting. Direct mirrors see the recipient's address and
requested paths. None of these operations starts serving, a swarm, a router,
runtime execution or global model-key enrollment. The desktop source adapter
accepts direct HTTP(S) sources with v1 signed preservation manifests or public
PMF archives. A received PMF is kept exactly as published, under the publisher
keys you accept.
Peer/I2P source following remains a separate command/Core adapter;
unsupported routes are never silently enabled. Skulk's
existing source interface and admission checks remain separate.

### Hugging Face as a source

Find also searches Hugging Face directly, unless the person turned it off; the
search words go to huggingface.co, which Find says next to the results, and it
can be turned off (or back on) under **Search sources and privacy** in Settings.
A choice saved by an earlier version, either way, is kept. A chosen repository is pinned to its current commit. Large (LFS)
files carry their SHA-256 in Hub metadata; small git files are fetched from that
commit, must match their git blob ID, and are hashed. Every selected file
therefore has an exact size and SHA-256 before any download, and the save uses
the same verification, resume and community-mirror fallback as a registry save.
The model's declared licence is recorded in the copy. This is not registry
review: it establishes exactly which bytes were kept, not who should be trusted.

Sovereign first reuses a verified local file. For a public model it tries
Hugging Face before asking other suppliers. The repository need never have
been packaged. A mirror or an enabled peer can supply a file with that same
fingerprint and length. Gated Hub selections stay on Hugging Face.

With at least 16 MiB left at the start, Sovereign samples the download in
six-second windows. With more than 30 seconds left, it can try one additional
transfer if the rate falls below 8 MiB/s or a third of the previous peak.
For a steady faster origin, it also considers whether a full restart at a
reference speed of 64 MiB/s could finish in a third of the time remaining.
That speed is an estimate used to decide whether to try. The decision to
continue uses observed speeds. This needs free space for two copies of
that file plus 64 MiB. The additional path tries community mirrors and then
permitted peers under one allowance. It can use extra bandwidth. After the second
transfer starts delivering bytes, Sovereign compares both rates every two
seconds. If the second transfer trails a moving origin, it must project
more than a ten percent speed advantage for the remaining work to continue.
The comparison accounts for bytes kept before a restart. A later origin
failure can still trigger ordinary fallback within the remaining transfer
allowance. A mirror that sent an entire file with the wrong hash is skipped
for that file during this save. A bad resumed file can get one clean retry
because the saved prefix may have been corrupt. The first
complete, verified file wins. Sovereign stops the other transfer and keeps
a single copy. It never combines unverified fragments from different sources.
With less room, small files or healthy speeds, the ordinary resume and
fallback path still works without simultaneous downloads.

An optional Hugging Face access token raises Hugging Face's rate limits and
opens gated models the person was granted. It is checked with Hugging Face
before it is kept, stored in the OS keychain (macOS Keychain or Secret
Service), and sent only to `huggingface.co` itself: API requests and the first
hop of each download. It never follows a redirect to a CDN, never goes to a
mirror, plain HTTP or I2P, and is never written to plans, logs or errors.

Registry listings that pin a revision but carry no file list of their own are
saved the same way: Sovereign takes Hugging Face's file list for the exact
revision the listing pins. The registry listing and Skulk are unchanged.

### Community mirror holdings

Mirrors publish `/.well-known/sovereign/holdings.json`, a signed list of the
copies they keep (`sovereign.mirror-holdings.v1`). Sovereign reads these lists
from the starter mirror and the mirrors it names once per session, when Find
first shows its model list (never on the first-launch screen). Those mirrors see
this computer's address; search words are not sent. It keeps a list only when
the mirror card's own key signed it, and searches them on the device. With **Sovereign
peer downloads** on, the same refresh also reads the listings of computers that share
over BitTorrent with no reachable address, which joins the public DHT and each
listing's swarm (see [Find reads
listings](mirror-discovery.md#listings-for-computers-nobody-can-reach)). A held
copy is saved by its manifest's content address: the file list is exactly the listed copy,
whoever signed it. Its claimed origin is checked against Hugging Face and the
result (matches, differs, unconfirmed) is recorded in the copy, which is
repacked under the owner's key. A list grants no trust.

### Choosing peer sources in the source preview

The original **Swarm downloads** control also enabled Sovereign listings
and file swarms. Its consent text named Pirate Face. The new owner keeps
that preference for **Pirate Face downloads** only. Turn on **Sovereign
peer downloads** separately to allow the public listing lookup and per-file
BitTorrent transfers. Older hosts show their original control. Neither
preference authorizes uploads, OpenFace access or automatic rescue requests.

The save review names the eligible peer networks. A reviewed plan can use
fewer sources if you turn one off. To add a network, review a new save.
Permissions are checked before a new lookup and before a file transfer.
Cancel the active save to interrupt a transfer already in progress.

For a community copy, the plan pins the exact manifest and keeps distinct
offers in directory order, up to 16 per object and 16 repository torrents.
Sovereign file swarms match by SHA-256 and length. A Pirate Face torrent is
restricted to the selected repository and revision. Its file path and size
must agree, and a different declared revision rules it out. Pirate Face
torrent metadata for fallback is fetched only if needed. Every delivered file
must match the selected digest. If the origin is unconfirmed, the existing
acknowledgement is still required.

Mirrors and peer attempts share a fallback allowance per file of four times
its size plus 64 MiB, capped at the supported byte limit. Each attempted
native transfer costs the full file size, even on a stalled download or hash
failure. This limits selected payload attempts and excludes protocol traffic.
All files share the save deadline. Cancellation, an exhausted allowance or a
local write error stops fallback.

Activity uses local counts from successful transfers. Older receipts can
only say “community swarm.” A supplier does not establish upstream authorship,
licensing, model safety or runtime compatibility. The signed capture format
and trust rules are unchanged.

### Pirate Face as a source

Pirate Face (pirateface.co) lists community torrents of Hugging Face models.
Use **Also search → Pirate Face** in Find or **Settings → Search sources
and privacy** to control whether search words go to pirateface.co. You can also paste a Hugging Face URL,
Pirate Face URL, or `owner/model` directly into Find to inspect that model (and
if Hugging Face no longer has it, jump straight to checking Pirate Face).
Find searches Pirate Face by keyword and checks its publisher listing in parallel,
using the first word as a possible publisher name. For example, `Qwen 27B` looks up Qwen and
filters those repository names for `27B` on your device. This finds the publisher’s
own listings. Other publishers’ conversions may still require a direct link.
**More models** shows additional names. A publisher listing does not confirm
availability. Sovereign checks the exact version and files when you review it.

A torrent file is accepted only
when its v1 infohash is the one the entry names; its paths must be safe, and a
Pirate Face web-seed URL names the exact commit.

A model still on Hugging Face is reviewed and saved as a Hub model at the
commit its torrent names. A model Hugging Face no longer has ("Rescued") can be
kept from the swarm: only files Pirate Face recorded a Hugging Face SHA-256 for
are offered, each file is checked against it, and the save needs the same
acknowledgement as an unconfirmed mirror copy, which the copy records.

**Ask Pirate Face for more peers** lets the receiver ask
`tracker.pirateface.co` over UDP for peers. It ignores bundled tracker
addresses. With the tracker off, public peer discovery and an exact HTTPS
file source on `pirateface.co` can still work. The file server sees the
requesting address and files. Turn off **Pirate Face downloads** to avoid
both routes. Search is separate.

**Pirate Face downloads** is a separate choice under **Settings → Search sources and privacy**, also offered inline in
Find before the first swarm save (**Turn on swarm downloads & review**). Peers
in a public swarm can see this computer's address. A swarm receive is
download-only: the session never unchokes a peer, so nothing is uploaded, and it
ends with the save. With **Pirate Face downloads** on, a Hub save also uses a listed
torrent of the same commit as its last source, after Hugging Face and community
mirrors. **Ask Pirate Face to rescue this** appears on a reviewed model Pirate
Face doesn't list and sends only the model's name, only when clicked. Counts are
Pirate Face's own observations and never rank or hide anything.

### Mirrors sharing on Pirate Face

**Help keep models available** includes **Also share on Pirate Face**, on by
default inside the explicit sharing consent when the BitTorrent component is
present (and toggleable inside **Customize licences, limits & network** or
**Change what's shared**). Turning sharing on presents a single-screen summary
and consent checkbox with sensible defaults, while keeping all licence, upload
limit and network controls in **Customize licences, limits & network**. With
Pirate Face sharing on, the mirror looks up each shared model's origin
repository on Pirate Face (one lookup at a time, at most one every 30 seconds;
daily for a listed model, weekly otherwise, hourly after a failure).

Files are matched across all active shared copies from that repository — first
by the SHA-256 Pirate Face recorded for each file, or else a unique held file at
the same path and size. Both complete and **partial-repository** matches are
supported: if you saved a single GGUF quantization from a multi-quantization
repository, only the files you hold are mapped onto the mirror's stored objects
(`objects/sha256/<hash>`) with no second copy written, while unheld files stay
at priority zero in `upload_mode` and are never downloaded or written.
libtorrent verifies piece hashes against the stored bytes before uploading; a
copy with conflicting bytes or zero complete verified pieces is never shared and
is not checked again until Pirate Face lists a different torrent.

Matched Pirate Face torrents run persistently inside the same unified
BitTorrent session as Sovereign's own per-file torrents, sharing its
router-mapped port (UPnP / NAT-PMP when enabled), serving hours, and
daily/monthly upload limits with no artificial per-session byte cap. If Pirate
Face's site is unreachable, or stops listing the model, a torrent that already
passed its check keeps sharing. Turning the choice on or off restarts serving
briefly. Peers in the public swarm see this computer's address.

### Adopting existing local models and restoring without doubling disk space

In **Find**, pasting a reference is classified offline (`desktop-resolve-input`):

- A Hugging Face URL or `owner/model`, a Pirate Face URL, an exact manifest ID
  (jumping straight to Library if already safeguarded or looking up community
  mirrors otherwise), or a local folder or file path opens the matching file
  picker, community-mirror review, or local adoption flow directly.
- A BitTorrent magnet URI or `.torrent` reference, an IPFS CID/URI, a cloud
  bucket URI, or a raw mirror URL displays a recognized-reference card with its
  parsed infohash or CID and guides you to the matching verified flow (searching
  by model name, Pirate Face, a signed sharing file, or a signed peer source)
  rather than starting an unverified download.

In **Library → Add from folder**, you can choose **Scan this computer** (which
discovers local model folders read-only across common runtime locations and
native Ollama manifests without contacting the network) or point Sovereign at a
folder you already downloaded (such as a GGUF directory, LM Studio / llama.cpp
folder, or a Hugging Face cache snapshot under
`~/.cache/huggingface/hub/models--…/snapshots/…`). Sovereign hashes every
selected file locally, optionally confirms origin hashes against Hugging Face
without re-downloading weights (`desktop-adopt-confirm-origin`), and stores a
verified Library copy (using copy-on-write cloning with full SHA-256 readback
where the filesystem supports it) without modifying or deleting your original
files. If **Help keep models available** is on and the licence allows sharing,
the adopted copy joins Sovereign and Pirate Face sharing automatically with zero
re-download.

When restoring files onto the same APFS (macOS) or Btrfs/XFS (Linux) filesystem,
Sovereign uses isolated copy-on-write clones (`fclonefileat` / `FICLONE`) before
verifying every file's SHA-256, avoiding duplicate disk usage while keeping the
Library store completely isolated from changes. On macOS, Windows, and Linux,
closing the Sovereign window leaves it running quietly from the menu bar or
system tray so sharing and active jobs continue until you choose **Quit
Sovereign**.

### Use this model (explicit runtime handoff)

On any saved copy in **Library**, **Use this model** opens the runtime handoff
sheet. You can also prepare a folder for another app. **Installed** needs
an executable or recognizable app bundle. A leftover models folder alone
doesn’t count. On macOS, **Running** means the desktop app was observed.
Neither state means Sovereign can start a model.

Choose **Use this model** and check the copy and cluster. If prompted,
[connect your Library](skulk-link.md). A registry match offers **Use in Skulk**.
For an eligible copy signed by your Library, **Approve and start** adds that
copy to the cluster as a custom model and asks Skulk to start it. This can
require space for a local copy. Wait for **Ready in Skulk** before using it.

If startup fails, reconnect the Library drive and check the destination
computer. Skulk 2.6 keeps 10 GiB free on the staging drive in addition to
any files it needs to copy. Make room there and check available memory.
Choose **Check again** to review the copy. This check does not start the
model or approve it again.

If Skulk cannot confirm the copy, choose **Other apps** to prepare a folder.
Disconnecting prevents new requests and leaves imported models in Skulk.

- Sovereign detects installed local inference platforms on this machine and
  presents **Skulk** first, followed by **Ollama**, **llama.cpp**, **LM
  Studio**, **MLX**, and **Any inference platform (plain folder)**.
- Preparing a folder verifies every stored object by SHA-256 and creates a
  fresh, isolated handoff folder (refusing existing directories so nothing is
  ever overwritten) with `.sovereign-handoff.json`, platform helper files (such
  as an Ollama `Modelfile`), and exact copyable run commands.
- Folder preparation uses copy-on-write clones where supported and may need
  extra space for file copies. It never installs a runtime, starts inference
  or executes model code.

### IPFS CAR export and Also mirror to Hugging Face

Inside **Library → Share**, below the primary decentralized sharing controls,
Sovereign provides two optional bridge exports that run as durable, cancellable
Activity jobs (`car_export`, `hf_mirror`) with idempotent `operation_id` replay
protection:

- **Export IPFS CAR v1 (`desktop-car-export`):** builds a deterministic,
  self-verified IPFS CAR v1 archive (`.car`), verifies every exported block on
  readback, and records the output file path, exact root CIDv1, and `ipfs://`
  URI in both the Share sheet and **Activity** so you can pin or distribute it
  through Kubo, Storacha, or any IPFS node.
- **Also mirror to your Hugging Face account (`desktop-hf-mirror-review`,
  `desktop-hf-mirror-publish`):** strictly opt-in alongside decentralized
  preservation (never instead of it).
  1. Enter a target repository under your own Hugging Face namespace
     (`username/repo`) and choose whether to create it as private or public.
  2. Choose **Review mirror & licence**. Sovereign verifies the archive offline,
     checks the detected licence against its default open-redistribution list,
     surfaces responsibility warnings, and previews `SOVEREIGN_PROVENANCE.md`.
  3. Supply a scoped Hugging Face **write** token (`hf_…`) in the mirror sheet,
     or leave the field blank to reuse a Hugging Face token with write scope
     already saved under **Settings → Search sources and privacy**, and tick the
     explicit confirmation checkbox. A token entered in the mirror sheet stays
     strictly in memory for the active job and is never written to disk; a
     reused Settings token remains stored in your computer's OS keychain. In
     either case, the token is never written to logs or Activity job receipts.
  4. Choose **Publish mirror to Hugging Face**. Sovereign talks directly to
     `https://huggingface.co` over HTTPS (zero `huggingface_hub` dependency),
     refuses to publish if an existing target repository's public/private
     visibility differs from your selection (`hf_mirror_visibility_mismatch`),
     uploads files of 5 MiB or larger through Git LFS batch transfers (skipping
     objects already stored on HF LFS), and publishes one atomic NDJSON commit
     embedding `SOVEREIGN_PROVENANCE.md` and `sovereign-manifest.json` (never
     overwriting captured archive files).
  5. Both embedded files clearly label the repository as an **independent
     preserved mirror** (not an official author release) and record the exact
     Sovereign manifest ID and file SHA-256 hashes so visitors can independently
     verify or recover the copy from Sovereign mirrors or Pirate Face if Hugging
     Face removes it. Activity retains the resulting repository and commit URL
     receipt.

### Portable offline USB drives and signed collections

- **Save to USB / Offline Drive (`desktop-portable-drive-export`, CLI
  `portable-drive-export` / `portable-drive-verify`):** from **Library →
  Portable drive**, select one or more verified copies and an optional new
  folder on a USB stick or external drive. The tracked `portable_export`
  Activity job copies every verified object, writes `PORTABLE_MANIFEST.json`,
  `SHA256SUMS`, a plain-English `README.txt` with usage notes for Skulk, Ollama,
  llama.cpp, LM Studio, and MLX, and a zero-dependency `verify_offline.py`
  script, then reads back and checks every byte before finishing. A Library copy
  in use by an active portable export cannot be removed until the job finishes
  or is stopped. Anyone can verify the drive offline with `python3
  verify_offline.py` without installing Sovereign. Portable folders are
  unencrypted; use OS disk encryption (FileVault, LUKS, or BitLocker) when
  physical confidentiality is needed.
- **Signed collections & budget planner (`desktop-collection-plan`, CLI
  `collection-plan`):** from **Plan a collection**, paste a DSSE-signed
  collection manifest (in its own collection domain) alongside the curator's
  independent trust profile JSON, set a disk budget in GiB, and choose a
  priority rule (`rarest_first`, `compact_first`, or `listed_order`). Sovereign
  verifies the signature offline, reports which models are already safeguarded
  in your Library, selects candidates strictly within your budget without ever
  evicting existing copies, highlights rare copies, and lets you open the normal
  exact-manifest review for each selected model. Local impact counters and
  scarcity cues (`desktop-impact-read`) are computed strictly locally with zero
  telemetry.

Mirrors list the torrents they share at
`/.well-known/sovereign/torrents.json` (`sovereign.mirror-torrents.v1`,
signed by the mirror card's key). Each entry names the manifest, the v1
infohash and a source: `"source":"pirateface"` for a Pirate Face torrent that
passed its check, or `"source":"sovereign"` for one of Sovereign's own per-file
torrents, which also names the file's SHA-256 (`object`). It is separate from
holdings, which earlier releases read with strict fields. The standalone mirror
chooses Pirate Face sharing with `model-preserve mirror transports
--pirate-face`; using it raises the mirror ledger to v7. Per-file BitTorrent
sharing or router port mapping, which desktop sharing turns on with its
consent, raise it to v8. Earlier releases refuse a ledger newer than they know.
Ledgers without these choices encode exactly as before, and lookup results
never change the restart identity.

The command-line `model-preserve pirateface` adapter ([PirateFace
interoperability](pirateface.md)) is separate and unchanged.

### Built-in registry source

The bundled registry roots ([version 1](../src/foxlight_model_preservation/resources/foxlight_registry_root.json)
and [version 2](../src/foxlight_model_preservation/resources/foxlight_registry_root_v2.json))
are a preset supplied by the application, not keys obtained from the endpoint.
Updates start from the newest bundled root, so a retired root key cannot vouch
for a forged successor on a new installation. Registry proofs stay anchored at
version 1, which every release can verify, and carry the later bundled roots in
their root chain; a proof whose chain carries a different document for a
bundled version is refused. Stock TUF verifies current updates and rollback
protection. Original accepted
snapshots retain their exact catalog and proof bytes. A historical snapshot can
be browsed, but an expired publication or one older than already observed TUF
metadata requires explicit historical acceptance
before downloading. A failed update does not erase the accepted catalog.

The first standalone registry adapter requires complete SHA-256 file maps. It
supports primary selections and explicitly mapped image companions. Vision,
audio and video metadata do not by themselves require an extra repository.
Named projectors, video companions and same-repository draft/active MTP files
must already appear in the exact signed file selection, with matching declared
sizes where supplied. Review and download resolve the same source/revision/path
map. A missing named companion blocks the download rather than producing a
silently reduced copy. Whole external vision/processor/speculation repositories
without an understood complete map remain unsupported; no Hub listing or
automated capability claim fills a hash gap. It refuses unsupported selections
or missing hashes before fetching objects. Unsupported cards stay browsable. Existing
portable kits and standalone command-line adapters remain usable independently
of this registry adapter. Neither listing nor successful capture establishes
runtime compatibility or redistribution rights.

Legacy audio-input/reference-audio flags remain visible as input types without
inventing transcription or audio understanding. A declared video soundtrack
adds audio output to video generation without creating a separate music feature.
Explicit portable input/output declarations take precedence over these fallbacks.

Updating contacts `registry.foxlight.ai`. Search terms are not sent there. Direct
model downloads contact the pinned Hugging Face repository/revision and its
HTTPS CDNs. Each redirect is independently checked for credential-free HTTPS
and public destination addresses. Suppliers can see the client's address and
requested files. Saving a model starts no sharing, public listener, router port
mapping or telemetry, and joins a public swarm only with swarm downloads on;
only the separate **Help keep models available** consent shares, maps router
ports or announces anything. The local view uses a private loopback ticket,
Host/Origin checks and bounded same-origin controls.

A private process lock fences the owner. Jobs and immutable review bindings are
journaled before work. Closing the view leaves the application working; quitting
requests cooperative cancellation. Reopening records unfinished jobs as
interrupted and never replays network work automatically. Complete copies are
indexed only after verification. Partial work stays private and is not a model
copy. The app retains existing generations, kits and interrupted work. It has
no automatic retention policy. Older completed job receipts move to private
history, remain browsable in Activity, and retain their request identity so a
repeated submission cannot restart them. Receipt history does not consume active
queue slots. **Remove transfer** in Activity explicitly removes only this app's
input copy of a recovery kit; it keeps the original file, saved model copies and
completed kits, and refuses removal while an import needs it. Eight input
transfers, four active jobs and 256 saved copies are the current limits. Reaching the
saved-copy limit does not block exporting or restoring existing copies. It writes to its dedicated private home, fresh recovery destinations and
explicitly enrolled backup folders.

Default data locations are `~/Library/Application Support/Foxlight/Sovereign` on
macOS, `%LOCALAPPDATA%\Foxlight\Sovereign` on Windows (local, never roaming)
and `$XDG_DATA_HOME/foxlight/sovereign` (normally
`~/.local/share/foxlight/sovereign`) on Linux. `--home` selects a dedicated private
folder; model copies can live elsewhere (see Where model copies are kept).
Concurrent owners or changed storage identities are refused. Original
runtime-owned stores are not modified. Capturing can require several times the
selected bytes for private working copies; insufficient local space refuses the
download before object requests. On macOS and Linux, storage needs normal POSIX
rename/fsync/flock semantics. On Windows, every path inside a store is opened
one component at a time, and a symbolic link, junction or cloud placeholder is
refused rather than followed. The [Windows app's limits](windows-distribution.md#limits)
list what is not yet qualified there.

See [upgrade and downgrade boundaries](installation.md#upgrade-and-downgrade-boundaries)
before changing the software that owns an existing private home. Archive recovery
compatibility does not make an older application a reader for new Activity kinds.

## Reproducible local Mac preview

For a release-mode candidate with hash-pinned public inputs and the separate
Developer ID/notarization procedure, see [macOS distribution](macos-distribution.md).
The following flexible builder remains a local preview tool.

Build on macOS with Swift, uv and a portable CPython 3.13 runtime. End users of
the assembled application need neither Python nor a developer checkout. Build
the frontend, public core wheel and Library wheel from the same revision, then
export and install the hash-locked desktop dependencies into a clean directory:

```sh
npm ci --prefix capability/web
npm run build --prefix capability/web
uv build --wheel --out-dir dist-core
uv build --project capability --wheel --out-dir dist-library
uv export --project capability --extra desktop --no-dev --no-emit-project \
  --no-emit-package foxlight-model-preservation --format requirements-txt \
  --output-file desktop-requirements.txt
uv pip install --python /absolute/portable-python/bin/python3 \
  --target /absolute/clean-site --require-hashes -r desktop-requirements.txt
```

Run `python scripts/package_desktop.py --help` for the explicit runtime, clean
site, two wheel, source-revision, build-directory and new output `.app` arguments.
The app bundles the runtime, both public packages and their local assets. The isolated runtime disables bytecode writes inside the sealed application. Its
build receipt records input wheel and runtime-file identities. No private SDK,
Core checkout or model data belongs in those inputs. Packaging applies an ad hoc
local signature; it does not claim Developer ID signing, notarization,
Gatekeeper acceptance or clean-machine qualification. `--data-directory` on the
native executable selects isolated storage for acceptance testing.
