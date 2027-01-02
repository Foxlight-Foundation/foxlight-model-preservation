# Use Sovereign in Skulk

Sovereign adds a model library, guided preservation and recovery, sharing
controls and an Activity view to Skulk. The Sovereign Library keeps the
copies you save. Skulk's Model Store manages models for inference. Each can
live on its own computer and drive.

## Before you install

Use the [Skulk Store](https://apps.foxlight.ai/capabilities/foxlight.model-preservation/)
to install Sovereign 1.1.10. Use Skulk 2.6.1 or later on every computer in
the cluster to save newer OpenFace archives. Skulk provides the service
that checks these archives. Updating the capability alone leaves that
service unchanged. The package itself accepts Skulk
`>=2.0.3,<3` and runs on Apple silicon Macs, Linux x86-64 and ARM64 (glibc 2.34
or newer) and Windows x64.

To update an earlier version, open **Plugins**, choose **Sovereign** and install
the update. Your Library stays where it is.

To use Sovereign without Skulk, see the [desktop app guide](sovereign-desktop.md).

## Choose where the Library lives

Choosing the computer and drive requires Skulk 2.6 or later.
Earlier versions use the Model Store computer for the managed Library.

Install Sovereign on any supported computer in the cluster. A Mac or Linux
computer running Skulk can hold the Library, even if the capability runs
elsewhere. You can open Sovereign from Windows and use the same Library.
For a Windows-only setup, use the [standalone app](windows-distribution.md).

Connect the external drive or mount the network share on the computer
where you want the Library. Skulk must be able to create a private folder
there. If you already have a Library, check **Storage** for its computer and
destination. Changing Skulk's Model Store leaves your Library in place.

## Install and open

1. In Skulk, open **Plugins → Browse**, find **Sovereign** and choose **Install**.
2. Review the permission to read local preservation inventory and control
   explicitly requested Core preservation jobs. Install and enable the capability.
   The first-run Plugins flow sets up the plugin service if it is absent.
3. Open the **Sovereign** application surface. Keep the default local Skulk API
   address unless this host uses a different local API port. The configuration
   accepts only a loopback HTTP address.
4. For a new Library, select a drive under the computer you want. Check
   its free space and choose **Create Library**. Sovereign creates a
   **Sovereign Library** folder there. **Choose a folder** is available
   when the browser and capability are both on that computer.
5. Open **Find** and choose **Keep a copy** on a model you want.
   If setup interrupts **Keep a copy**, creating the Library takes you back
   to the same model and quantization for review in that tab. Check the
   destination and choose **Start download** when ready. You can follow
   the work in **Activity**.

**Your Library** shows copies saved in Sovereign. Installing a model in
Skulk alone does not add it to this list. Older copies saved with **Preserve**
remain available. Scroll to load more copies, activity or sharing entries.
To recover a retained mirror copy, open **Sharing**.

Installing and enabling Sovereign does not start a model download, preserve
anything, publish model files or start sharing. Those are separate reviewed
choices. A capture signature identifies its capture; it does not establish
upstream model authorship or permission to redistribute it.

## Find a model and use it in Skulk

These steps are for Sovereign 1.1.10 with Skulk 2.6 or later. Earlier versions
lack some of these choices.

After you choose sources, opening **Find** refreshes the shared Foxlight catalog
if it is missing or over 24 hours old. You can search the saved listings while
it updates. Choose **Refresh catalog** to update sooner or **Search saved
listings only** to pause automatic updates in this view.

1. Choose your search sources in **Find**. Search by name or paste an
   [OpenFace link](openface.md) with OpenFace search enabled. Search and
   peer downloads have separate controls.
2. Choose **Keep a copy**. Use **Versions and files** to change the selection.
   Check the size and terms, then choose **Start download** when ready.
   If you already have that exact selection, choose **Open in Library**.
3. When Activity shows the save is complete, open **Library** and
   choose **Use this model** on the copy you want.
4. Check the model name. Choose **Use in Skulk** for a matching registry
   copy or **Approve and start** to add a Library-signed copy as a custom
   model on this cluster. If the registry already uses the same name,
   Skulk shows the separate name it will use. Wait for **Ready in Skulk**.

You can start a saved model from
another computer in the same cluster, including Windows. Open Sovereign
directly from Skulk. You can also open **Model Store → From Sovereign** and
press Play. Skulk sends your selection to the computer that holds your
Library and chooses a compatible computer to run it. The saved copy stays
in your Library. Nothing is added to Model Store.

If the Library computer goes offline, reconnect it to the same cluster.
Use **Check status** if a start was already sent. This checks the original
request without starting the model again.

If you close the review while the model loads, keep Sovereign open in the
same tab. A message names your copy and reports how the start ends. If the
engine cannot read the model's vision projector, update llama.cpp on the
computer loading the model or choose a compatible model. Older Skulk versions
may provide only a general failure notice. Check the failed placement in
Skulk for more detail.

**Use this model** reads the selected copy from your Sovereign Library.
The computer running the model may need temporary disk space for the files.
Keep the Library drive connected. If a computer with a compatible engine
is unavailable, connect one or use **Find other versions**.

The Library computer downloads new copies to your selected Sovereign
folder. Check that folder in **Storage** if a save stops. Keep the local
API setting on the computer running the capability.

## Keep a recovery kit

From a saved copy, choose **Save recovery kit** and download the `.foxkit` to
another drive or another computer. A kit contains the selected model files and
verification evidence. Keep it separate from the machine and storage it protects.
Use **Restore** to inspect a kit and review the recovery. Model-code permission,
where Core requires it, is a separate choice. Recovery does not start inference.
For file-only recovery without Skulk, use [standalone Sovereign](sovereign-desktop.md).

## Jobs, restart and sharing

Closing this page or restarting the capability does not cancel a job already
accepted by Core. Reopen **Activity** to inspect its retained identity and result.
A Core restart interrupts uncertain work for explicit review; it does not silently
replay byte work. Inspect its status before starting another copy. Use **Stop job**
for work you intend to cancel.

![Activity in the managed Sovereign application, with no job running.](images/managed-sovereign-activity.png)

**Keep a copy** in Find saves a private copy. This version of the capability
can use that copy in Skulk but cannot publish it directly. **Turn on** appears
when a public copy is available for sharing. You can import a public bundle,
receive a shared model or choose **More actions → Publish** for a copy made
with **Preserve**. Review what you want to share before you start.
The [capability guide](../capability/README.md) describes each supported transport
and its limits. Saving a recovery kit does not start a listener or grant public
access to your archive.

To check what you are sharing, open **Sharing**. Use **Stop sharing** for
one offer or **Stop all on OpenFace** to withdraw every OpenFace offer.
If the Library is unreachable, reconnect and check the sharing status again.
Keep the Library computer available until it confirms the change. Your
saved copies stay in the Library.

## Storage and disconnections

Open **Storage** on any computer to see where copies go. On the Library
computer, choose **Add storage** to select another drive for new copies.
Earlier copies stay where they are. **Keep a copy** uses the selected destination.

If the computer is offline, start Skulk there and check that both computers
belong to the same cluster. If the drive is unavailable, reconnect it and
check **Storage**. Refreshing checks the current location without repeating
a download or choosing a different drive.

## If setup is not ready

- **Plugin service is absent:** finish the normal Plugins service setup on this host.
- **Core API is unavailable:** check Skulk is running locally and the configured
  loopback API port is correct. Do not enter a remote machine address.
- **Empty Library** — Choose **Find a model** to save your first copy, or open a recovery kit.
- **Not enough archive space:** choose an appropriate local/mounted destination
  and review the required bytes. Installing Sovereign does not reserve storage.
- **Work was interrupted:** inspect Activity and the retained outcome before a
  separate explicit retry. Do not assume a lost response means no work started.

## Release and developer details

The managed release uses SDK **1.0.4**, owner **0.18.3** and kernel **0.7.2**.
Its bundle identity remains `foxlight.model-preservation`. Standalone Sovereign
retains its own dependencies and releases.

See the [SDK1 managed build and qualification guide](../capability/managed/README.md)
for public authoring, immutable runtime dependencies, installed job/restart checks
and the protected release pipeline. The application and public preservation core
are Apache-2.0; model materials retain their own licenses and terms.

### Connected desktop Library

With the standalone Library 1.1.11 and Skulk 2.6.2, the desktop app asks
for a reason only after Skulk reports that the exact start failed. This
read uses the same connection and cannot repeat a placement. If you close
the review, keep the Library open to see the result. Older versions may
show a general failure. Open **Recent model failures** in Skulk to check
the latest attempt. A missing answer is not evidence of a memory shortage.
