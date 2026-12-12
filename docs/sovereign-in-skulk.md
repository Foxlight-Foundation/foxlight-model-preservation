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

Skulk's plugin service must be ready on the computer that owns the model store.
Sovereign controls that computer's local Core API. It does not connect to an
arbitrary remote Core. A GPU or inference model placement is not needed to
preserve files, but you need enough storage for the copies you request.

## Install and open

1. In Skulk, open **Plugins → Browse**, find **Sovereign** and choose **Install**.
2. Review the permission to read local preservation inventory and control
   explicitly requested Core preservation jobs. Install and enable the capability.
   The first-run Plugins flow sets up the plugin service if it is absent.
3. Open the **Sovereign** application surface. Keep the default local Skulk API
   address unless this host uses a different local API port. The configuration
   accepts only a loopback HTTP address.
4. Follow the guided first setup. Review the proposed local or mounted archive
   location and available storage before choosing **Use this device**.
5. Select an installed model or an existing saved copy. Review the complete
   selection and destination, then explicitly choose the preservation or recovery
   action. Follow the work under **Activity**.

Installing and enabling Sovereign does not start a model download, preserve
anything, publish model files or start sharing. Those are separate reviewed
choices. A capture signature identifies its capture; it does not establish
upstream model authorship or permission to redistribute it.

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

Sharing starts only after its own review. Private captures, public publication,
trusted model keys, network access and hosted sessions are separate decisions.
The [capability guide](../capability/README.md) describes each supported transport
and its limits. Saving a recovery kit does not start a listener or grant public
access to your archive.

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
