# Local Skulk placement contract

`sovereign.skulk.v1` describes Sovereign's client and a read-only Library
projection for a connected Skulk installation. A compatible desktop exchanges
requests through private files under the same OS account. Starting Skulk,
connecting the Library and approving a model are separate decisions.
Manual folder export remains available without a connection.

## Installation and connection

An executable on PATH or a recognized desktop installation is an installation
hint. A models folder only suggests an export destination. macOS may also
identify a running desktop app through Launch Services. Neither an executable
nor a running process authorizes requests. Detection opens no app and scans
no ports. The browser receives no credentials or command line.

## Starting Skulk from Sovereign

When someone chooses **Use this model**, a compatible Skulk Desktop can
start Skulk and join its configured cluster. **Allow and start** remembers
permission for that Sovereign profile. Closing the question or choosing
**Other apps & folders** leaves permission off. Later uses can start Skulk
without prompting. **Settings → Skulk** can revoke permission even after
uninstalling Skulk. Revocation prevents future requests and does not stop a
running node. Neither opening Sovereign nor changing a setting starts Skulk.

Only the standalone operator can use `desktop-skulk-permission` with a
boolean `enabled`, or `desktop-skulk-start` with a current Library
`copy_id` and `manifest_id`. The owner checks permission and looks for a
packaged app with the `SovereignStartV1` marker in a standard install
location. A CLI, legacy app, URL, custom command or folder is insufficient.
A marker indicates compatibility. It does not authenticate a cluster or grant
access to files.

On Linux, Sovereign requests a background start so the Skulk window does
not cover the Library. Desktop starts the user service only after permission
is confirmed. This leaves the sign-in preference alone. Opening Skulk
directly still shows its window.

The apps trust the local OS account. Sovereign locks a private directory
`~/.sovereign-skulk-v1` and publishes one empty `ask-<time>-<nonce>` file.
The time is Unix seconds and the nonce is 16 random bytes as lowercase hex.
Desktop renames it to `ack` with the same suffix. Sovereign checks its saved
permission again and renames that response to `go`. Only the acknowledging
process can consume the grant within 15 seconds of the offer. It changes the
name to `starting` once, reuses a running or starting node, and reports
`ready` only on a positive dashboard health check. A failure or a 60-second
wait after submitting the grant leaves retry up to the user. Closing the
sheet does not cancel a submitted request. No model data crosses this
boundary. Processes running as the same user are inside the trust boundary.

Runtime readiness does not establish a connection or load a model. If a
trusted transport becomes available, Sovereign can inspect the exact copy.
Placement continues to require its own explicit action. Folder preparation
remains available on all versions.

See [startup tests](../tests/test_skulk_start.py) for consent, revocation,
request lifetime and failure recovery.

A trusted embedder may construct `LocalOwner` or `DesktopClient` with
`skulk_transport`, a synchronous bytes-to-bytes function scoped to a single
operator-approved installation and cluster. The embedder must authenticate
the peer, enforce permission revocation, serialize or correlate simultaneous
calls and apply timeouts. A transport must return promptly (at most five
seconds per exchange), raise an OS/timeout error on failure and never retry a
placement on another host. The browser cannot install a transport, choose an
address or supply a command line. Managed views cannot use desktop controls.

## Read-only inventory

`LocalOwner.skulk_inventory(offset=0)` returns a local `InventoryPage` with
`version`, `items`, `unavailable` and `next_offset`. Scan at most 16 journal
entries per page. Offsets are between 0 and 256. Stop at a null next offset.
This is a live listing. Refresh after Library changes. Unreadable or
unauthenticated entries contribute to the unavailable count. Reading a page
never contacts the host or writes a copy. The inventory is private to the
owner and has no public HTTP route.

An item contains the signed display name, logical member byte size, member
count and a selection. Treat all descriptive text as untrusted. No signing
keys, absolute storage paths, file lists or per-file permissions are provided.
Listing authenticates the signed manifest against retained trust. Files can
still be offline or damaged. Compatibility and readiness require separate
checks.

A selection contains three lowercase 64-hex fields.

| Field | Meaning |
|---|---|
| `copy_id` | Opaque local Library record |
| `manifest_id` | Exact signed manifest payload digest, including source and revision statements |
| `layout_id` | SHA-256 of the versioned member layout described below |

The layout hashes the ASCII bytes `sovereign.skulk.layout.v1`, one zero byte
and RFC 8785 JSON for an object containing `root` (root member ID) and
`members` in ascending member ID order. Each member has `member` (ID),
`role`, `format`, `loader_root` (string or null), `dependencies` (sorted
member IDs) and `files` (arrays of relative path, integer byte size and
SHA-256 hex, sorted by Unicode scalar path order). This includes companions.
Use the layout to find candidates only. Never substitute a different
manifest, copy, card or cluster based on a matching name or layout.
There is no change to archive formats, trust or signing domains.

## Exchange

Requests use UTF-8 RFC 8785 JSON. Replies must be strict JSON objects up to
4096 bytes. Every message includes `version` equal to `sovereign.skulk.v1`.
Unknown fields, duplicate keys and unsupported versions are refused.
All identifiers below are lowercase SHA-256 hex or opaque 64-hex handles.
A target contains the complete selection, `cluster_id` and `card_id` for
the exact authorized runtime configuration.

| Request action | Additional request fields | Reply |
|---|---|---|
| `hello` | None | `state` of `running` or `connected`. A connection requires `cluster_id` and a display `label` up to 96 characters. |
| `inspect` | `operation_id`, `cluster_id`, `selection` | Echo `operation_id`, return `state` and the matched `target`. A registry match returns `available`. An eligible copy signed by the local Library returns `approval_required`. Existing placements can report `starting` or `ready`. Use `unavailable` without a target when unmatched. |
| `place` | `operation_id`, `target` | Echo operation and target, report `starting`, `ready` or `failed`. |
| `approve` | Same as place | Explicitly approve the reviewed local copy for this cluster and request placement. Only valid after `approval_required`. |
| `observe` | Same as place | Same response, without starting anything. |

A ready reply requires `instance_id` for a serving instance. A starting
reply may bind it earlier. Once bound it must stay the same. The host must
independently verify authorization, compatibility, admission, file identity
and availability at execution, enforce the reviewed mapping atomically,
and deduplicate by operation and active target across reconnects. An
acknowledged request alone cannot establish readiness. A missing companion,
new permission, unapproved download or installation must prevent automatic
placement. Inventory does not grant access to model bytes.

## Desktop controls

The ticket-scoped operator screen uses `desktop-runtimes-detect` and
`desktop-skulk`. Inspection takes `action` of `inspect`, the selected
`copy_id`, `manifest_id` and the connected `cluster_id`. The owner creates
a random operation ID and keeps up to 64 reviews in memory for ten minutes.
Only the matching action with the reviewed operation ID can request a start.
Use `place` for a registry match and `approve` for an owner copy. Older clients
that do not recognize the approval state cannot start that copy.
The host checks the local signing profile and saved receipt. It accepts a
complete GGUF or MLX text bundle without repository code. Hosts that support
companions can also stage an exact pinned MTP sidecar, assistant or draft
included in the same signed copy. A missing companion requires recovery.
The host binds the
exact custom card to this review and refuses a conflicting alias. Approval
adds the model to the cluster and makes no registry publication claim.
Disconnecting blocks new requests. Existing imports and running models remain.
The owner rechecks the session and verifies the complete archive, including
PMF source documents, with a 270-second verification deadline. An interrupted
or unavailable check cannot authorize placement. The owner consumes pending
reviews of the same selection before sending the request. A lost reply
requires a fresh inspection. Closing the view stops polling and does not
cancel an already submitted start. Observation takes only `action` of
`observe` and the operation ID. Alternative apps and verified folder export
remain available without connecting.

See [client tests](../tests/test_skulk_link.py) for the executable host
simulation and [desktop tests](../capability/web/tests/sovereign-phase2.spec.ts)
for both themes and the manual path.
