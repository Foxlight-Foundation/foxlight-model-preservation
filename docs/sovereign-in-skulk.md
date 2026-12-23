# Use Sovereign in Skulk

Sovereign adds a model library, guided preservation and recovery, sharing
controls and an Activity view to Skulk. This is the managed application:
Skulk Core owns its model storage and durable jobs; the capability owns its
interface and submits only the actions you review.

## Before you install

Use the [Skulk Store](https://apps.foxlight.ai/capabilities/foxlight.model-preservation/)
on a compatible Skulk host. The signed 0.38.1 release specifies
`>=2.0.3,<3` and includes packages for Apple silicon, Linux x86-64 and ARM64
(glibc 2.34 or newer), and Windows x64. Check that your Store offers the
package for your host.

Installed tests on Mac and Linux covered file operations. The Windows
capability checks covered installation, settings and restart. For standalone
Windows installation, see [the signed MSI guide](windows-distribution.md).

For managed preservation, use a Mac or Linux computer as the store owner.
The Windows capability can open on a different computer in that cluster
when the host supports forwarding. Windows cannot own the managed
preservation journal. For a Windows-only setup, use the
[standalone app](windows-distribution.md). Changing the store setting
does not move a Library. Keep your previous store and backups available.

Skulk's plugin service must be ready on the computer where you install
Sovereign. On hosts with preservation forwarding, you can open it on another
computer in the same cluster as your model store. Skulk forwards requests to
the store owner, where the files and signing key stay. On older hosts open
Sovereign on the store owner itself.

If Sovereign can't reach the store, make sure Skulk is running on the store
computer and both computers belong to the same cluster. A shared network
drive alone does not connect two clusters. Open Sovereign in the cluster
that owns the store or choose a local cluster store in Skulk Settings.
Choose **Try again** to reload the Library. This does not repeat a write.
You need enough storage for your copies. You can preserve files without a GPU
or a running model.

## Install and open

1. In Skulk, open **Plugins → Browse**, find **Sovereign** and choose **Install**.
2. Review the permission to read local preservation inventory and control
   explicitly requested Core preservation jobs. Install and enable the capability.
   The first-run Plugins flow sets up the plugin service if it is absent.
3. Open the **Sovereign** application surface. Keep the default local Skulk API
   address unless this host uses a different local API port. The configuration
   accepts only a loopback HTTP address.
4. Check where new copies will go. With Sovereign 1.1 on Skulk 2.6, choose
   **Use the model store host** to keep them on the computer that runs
   the store. That can be this computer or another one in your cluster.
   Check the available space there. Changing the destination leaves earlier
   copies where they are.
5. Open **Find** to get a model, or select an installed model to preserve.
   Review the selection and destination before you confirm. You can follow
   the work in **Activity**.

Installing and enabling Sovereign does not start a model download, preserve
anything, publish model files or start sharing. Those are separate reviewed
choices. A capture signature identifies its capture; it does not establish
upstream model authorship or permission to redistribute it.

## Find a model and use it in Skulk

These steps are for the 1.1 capability with Skulk 2.6. If your Store still
offers 0.38.1, some of these choices will be absent.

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
3. When Activity shows the save is complete, open **Library**. Under
   **Saved from Find**, choose **Use this model** on the copy you want.
4. Check the model name. Choose **Use in Skulk** for a matching registry
   copy or **Approve and start** to add a Library-signed copy as a custom
   model on this cluster. If the registry already uses the same name,
   Skulk shows the separate name it will use. Wait for **Ready in Skulk**.

With Skulk 2.6 and the updated capability, you can start a saved model from
another computer in the same cluster, including Windows. Open Sovereign
directly from Skulk. You can also open **Model Store → From Sovereign** and
press Play. Skulk sends your selection to the computer that holds your
Library and chooses a compatible computer to run it. The saved copy stays
in your Library. Nothing is added to Model Store.

If the Library computer goes offline, reconnect it to the same cluster.
Use **Check status** if a start was already sent. This checks the original
request without starting the model again.

**Use this model** reads the selected copy from your Sovereign Library.
The computer running the model may need temporary disk space for the files.
Keep the Library drive connected. If a computer with a compatible engine
is unavailable, connect one or use **Find other versions**.

When the store is remote, the host uses its connection to save new copies
in your selected Sovereign folder. Check that folder in **Storage** if a
save stops. If the host belongs to a different cluster, open Sovereign in
the cluster that owns the store. Keep the local API setting on this computer.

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
If the store is unreachable, reconnect and check the sharing status again.
Keep the model store host available until it confirms the change. Your
saved copies stay in the Library.

## If setup is not ready

- **Plugin service is absent:** finish the normal Plugins service setup on this host.
- **Core API is unavailable:** check Skulk is running locally and the configured
  loopback API port is correct. Do not enter a remote machine address.
- **No model to preserve:** choose a locally installed model, follow a reviewed
  source, or inspect an existing recovery kit; installation does not download models.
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
