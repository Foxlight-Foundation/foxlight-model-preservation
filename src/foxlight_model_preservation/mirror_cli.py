"""Operator-only mirror controls; ordinary receiving remains receive-only."""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Literal, cast

from pydantic import JsonValue, TypeAdapter

from .licences import (
    DEFAULT_LICENSES,
    LICENCE_DEFINITION_VERSION,
    definition,
    identified_licences,
)
from .mirror import (
    configure_http,
    configure_intake,
    configure_mirror,
    derived_model_limit,
    follow,
    model_action,
    plan,
    retry_selection,
    run_mirror,
    withhold,
)
from .mirror_announce import DISCLOSURE, mirror_key_id
from .mirror_cards import base_url
from .mirror_intake import retain_local
from .mirror_models import (
    AnnouncePolicy,
    IntakePolicy,
    MirrorObservation,
    MirrorState,
    SourceGrant,
    Terms,
    upgrade_profile,
)
from .mirror_native import (
    configure,
    export_reference,
    set_sharing,
    sharing_available,
    write_reference,
)
from .mirror_prune import prune
from .mirror_quickstart import (
    CONSENT_FLAG,
    QuickstartSettings,
    apply_quickstart,
    default_name,
    load_collection,
    parse_duration,
    parse_size,
    review,
)
from .mirror_recovery import (
    export_selection_kit,
    inspect_selection,
    recover_selection,
    selection_status,
)
from .mirror_state import MAX_STATE, MirrorLedger, grant_restart
from .models import PreservationError
from .operations import OperationControl
from .signing import load_trust
from .starter import (
    STARTER_CONSENT_FLAG,
    TIERS,
    ImportOptions,
    StarterList,
    StarterPlan,
    Tier,
    addon_bytes,
    import_starter,
    parse_formats,
    plan_import,
    review_import,
    select_tier,
    verify_starter_list,
)


class MirrorArguments(argparse.Namespace):
    """Typed standalone mirror subcommands, with no implicit hosted dependencies."""

    mirror_action: str
    mirror_dir: Path
    mirror_name: str | None
    disk_bytes: int | None
    ingress_daily: int | None
    egress_daily: int | Literal["none"] | None
    egress_monthly: int | Literal["none"] | None
    intake_share: Literal["all", "chosen"] | None
    intake_licenses: str | None
    licence_families: str | None
    clear_intake: bool
    mirror_bind: str | None
    mirror_port: int | None
    serve_start: int | None
    serve_end: int | None
    refresh_seconds: int | None
    follow_withdrawals: str | None
    public_url: str | None
    clear_public_url: bool
    contact: str | None
    announce_nostr: bool | None
    announce_dht: bool | None
    # Defaults keep programmatic callers that predate these choices working.
    nostr_relays: list[str] | None = None
    share_files: bool | None = None
    share_pirate_face: bool | None = None
    torrent_port: int | None = None
    confirm_public_announcement: bool
    collection: Path | None
    # Defaults keep programmatic callers that predate the starter list working.
    starter_list: Path | None = None
    starter_tier: Tier = "small"
    expected_list_id: str | None = None
    list_trust: Path | None = None
    starter_mirror: tuple[str, ...] | list[str] = ()
    accept_starter: bool = False
    starter_staging: Path | None = None
    starter_accept: tuple[str, ...] | list[str] = ()
    starter_formats: str = "gguf"
    resume_for: int | None
    plan_only: bool
    consent_public_serving: bool
    run_after: bool
    adopt_source_grant: bool
    source_file: Path
    local_store: Path
    expected_bootstrap_id: str
    mirror_trust: Path
    terms_file: Path
    confirm_redistribution: bool
    confirm_reintake: bool
    http_enabled: bool
    observe_mirror: bool
    allow_http: bool
    allow_private: bool
    allow_local: bool
    model_max_bytes: int | None
    public: bool
    resume: bool
    seconds: int
    mirror_manifest: str
    confirm_manifest: str
    resume_expires: int | None
    confirm_resume: bool
    ipfs_binary: str | None
    ipfs_sha256: str | None
    torrent: bool
    pirate_face: bool = False
    openface: bool = False
    openface_selection: Path
    openface_entry: Path
    openface_metainfo: Path
    openface_source: str
    openface_binding: str
    expected_plan: str | None = None
    expected_policy: str | None = None
    confirm_public_peers: bool = False
    file_torrents: bool = False
    bootstrap: list[str]
    allow_private_peers: bool
    max_active: int
    session_seconds: int
    session_bytes: int
    upload_rate: int
    export_kind: str
    export_output: Path


def _size(text: str) -> int:
    try:
        return parse_size(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


UNCAPPED = ("none", "off", "unlimited")


def _cap(text: str) -> int | Literal["none"]:
    """An upload cap: a size, or "none" for no cap (uploads are still counted)."""
    if text.strip().casefold() in UNCAPPED:
        return "none"
    return _size(text)


def _resolved_cap(value: int | Literal["none"] | None) -> int | None:
    """None and "none" both mean no cap where nothing else applies."""
    return None if value is None or value == "none" else value


def _duration(text: str) -> int:
    try:
        return parse_duration(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


SIZE_HELP = "bytes, or a binary size such as 500G or 2T (1G = 1024^3 bytes)"
# The disk budget is always bounded, and the download budget protects the
# operator's own connection. Upload caps are opt-in: none unless one is given.
BUDGETS = (
    ("disk-bytes", 100 * 1024**3, "total retained-byte budget"),
    ("ingress-daily", 50 * 1024**3, "download reservation per UTC day"),
)
UPLOAD_CAPS = (
    ("egress-daily", "optional upload cap per UTC day"),
    ("egress-monthly", "optional upload cap per UTC month"),
)
UNCAPPED_NOTE = (
    "no monthly upload cap: this mirror uploads as much as people ask for, "
    "over the web and BitTorrent; on hosting that bills for traffic that can "
    "cost a lot. Cap it with --egress-monthly 1T"
)
CAP_HELP = (
    'a size such as 50G, or "none" for no cap (the default for a new mirror; '
    "uploads are still counted, and uncapped serving can use a lot of "
    "bandwidth, which costs money on metered hosting)"
)
BINDS = ["127.0.0.1", "::1", "0.0.0.0", "::"]  # noqa: S104 - explicit choices


def _policy_arguments(command: argparse.ArgumentParser, *, config: bool) -> None:
    """Shared listener, budget and announcement flags; config defaults to keep."""
    command.add_argument(
        "--name",
        dest="mirror_name",
        default=None,
        help="mirror label (default: this host's name)",
    )
    for flag, default, purpose in BUDGETS:
        command.add_argument(
            "--" + flag,
            type=_size,
            default=None if config else default,
            help=f"{purpose}; {SIZE_HELP}",
        )
    for flag, purpose in UPLOAD_CAPS:
        command.add_argument(
            "--" + flag,
            type=_cap,
            default=None,
            help=f"{purpose}; {CAP_HELP}"
            + ("; unchanged unless given" if config else ""),
        )
    command.add_argument(
        "--bind",
        dest="mirror_bind",
        choices=BINDS,
        default=None if config else "127.0.0.1",
        help="listener address; loopback behind a TLS reverse proxy is intended",
    )
    command.add_argument(
        "--port", dest="mirror_port", type=int, default=None if config else 8080
    )
    command.add_argument(
        "--public-url", help="announced HTTPS base URL of this mirror (http:// warns)"
    )
    command.add_argument("--contact", help="optional contact in the mirror card")
    nostr = command.add_mutually_exclusive_group()
    nostr.add_argument(
        "--announce-nostr",
        dest="announce_nostr",
        action="store_true",
        default=None,
        help="publish the mirror card to public Nostr relays (the default "
        "whenever there is a public URL"
        + ("; an existing mirror keeps its choice unless given)" if config else ")"),
    )
    nostr.add_argument(
        "--no-announce-nostr",
        dest="announce_nostr",
        action="store_false",
        help="don't publish the mirror card to Nostr relays",
    )
    command.add_argument(
        "--nostr-relay",
        dest="nostr_relays",
        action="append",
        default=None,
        help="wss:// relay to use instead of the default five (repeat for "
        "more, at most 8)",
    )
    files = command.add_mutually_exclusive_group()
    files.add_argument(
        "--file-torrents",
        dest="share_files",
        action="store_true",
        default=None,
        help="share held files over BitTorrent in Sovereign's own per-file "
        "swarms, with this mirror's listing (the default"
        + ("; unchanged unless given)" if config else ")"),
    )
    files.add_argument(
        "--no-file-torrents",
        dest="share_files",
        action="store_false",
        help="don't share held files in Sovereign's own swarms",
    )
    pirate = command.add_mutually_exclusive_group()
    pirate.add_argument(
        "--pirate-face",
        dest="share_pirate_face",
        action="store_true",
        default=None,
        help="also share each held model's matching Pirate Face torrent from "
        "the stored files, looked up on pirateface.co (the default"
        + ("; unchanged unless given)" if config else ")"),
    )
    pirate.add_argument(
        "--no-pirate-face",
        dest="share_pirate_face",
        action="store_false",
        help="don't look up or share Pirate Face torrents",
    )
    dht = command.add_mutually_exclusive_group()
    dht.add_argument(
        "--announce-dht",
        dest="announce_dht",
        action="store_true",
        default=None,
        help="also announce a plain-HTTP public URL on the BitTorrent DHT",
    )
    if config:
        dht.add_argument("--no-announce-dht", dest="announce_dht", action="store_false")
        command.add_argument(
            "--clear-public-url",
            action="store_true",
            help="stop announcing and remove this mirror's peers document",
        )
    command.add_argument(
        "--confirm-public-announcement",
        action="store_true",
        help="acknowledge that DHT announcing publishes this address and "
        "port on the public DHT (Nostr needs no extra confirmation: serving "
        "already publishes the address)",
    )


def register_mirror_commands(
    add_parser: Callable[..., argparse.ArgumentParser],
) -> None:
    """Register explicit init/follow/run/retention and separate resume-grant actions."""
    mirror = add_parser("mirror", help="operate a standalone persistent HTTP mirror")
    actions = mirror.add_subparsers(dest="mirror_action", required=True)
    for name in (
        "init",
        "config",
        "quickstart",
        "follow",
        "retain",
        "withhold",
        "release",
        "http",
        "plan",
        "status",
        "run",
        "pause",
        "resume",
        "leave",
        "grant-resume",
        "revoke-resume",
        "pin",
        "unpin",
        "block",
        "unblock",
        "retry",
        "acknowledge",
        "unwithdraw",
        "prune",
        "transports",
        "openface-share",
        "openface-withdraw",
        "export",
        "selection",
        "inspect",
        "export-kit",
        "recover",
        "import-starter",
    ):
        command = actions.add_parser(
            name,
            help={
                "acknowledge": "acknowledge a catalog withdrawal advisory and "
                "keep serving the copy (block it to stop serving)",
                "unwithdraw": "deprecated alias of acknowledge",
                "import-starter": "one-time import of a signed starter list's "
                "bundles as your own local selections (no follow relationship)",
            }.get(name),
        )
        command.add_argument("--dir", dest="mirror_dir", type=Path, required=True)
        if name == "recover":
            command.add_argument("--progress", action="store_true")
        if name == "http":
            http = command.add_mutually_exclusive_group(required=True)
            http.add_argument("--enable", dest="http_enabled", action="store_true")
            http.add_argument("--disable", dest="http_enabled", action="store_false")
        if name == "export":
            command.add_argument(
                "--kind", dest="export_kind", choices=["peer", "torrent"], required=True
            )
            command.add_argument(
                "--output", dest="export_output", type=Path, required=True
            )
        if name == "export-kit":
            command.add_argument(
                "--output", dest="export_output", type=Path, required=True
            )
        if name == "transports":
            command.add_argument("--ipfs", dest="ipfs_binary")
            command.add_argument("--ipfs-sha256")
            command.add_argument("--torrent", action="store_true")
            command.add_argument(
                "--openface",
                action="store_true",
                help="allow separately reviewed OpenFace mappings of held files",
            )
            command.add_argument(
                "--pirate-face",
                action="store_true",
                help="also share each held copy's matching Pirate Face torrent "
                "from the stored files (looked up on pirateface.co)",
            )
            command.add_argument(
                "--file-torrents",
                action="store_true",
                help="share every held file in Sovereign's own per-file swarms",
            )
            command.add_argument("--bootstrap", action="append", default=[])
            command.add_argument("--allow-private-peers", action="store_true")
            command.add_argument("--max-active", type=int, default=2)
            command.add_argument("--session-seconds", type=int, default=3600)
            command.add_argument("--session-bytes", type=int, default=64 * 1024**2)
            command.add_argument("--upload-rate", type=int, default=1024**2)
            command.add_argument(
                "--confirm-public-transports", action="store_true", required=True
            )
        if name == "openface-share":
            command.add_argument("--manifest", dest="mirror_manifest", required=True)
            command.add_argument(
                "--selection", dest="openface_selection", type=Path, required=True
            )
            command.add_argument(
                "--entry", dest="openface_entry", type=Path, required=True
            )
            command.add_argument(
                "--metainfo", dest="openface_metainfo", type=Path, required=True
            )
            command.add_argument("--source", dest="openface_source", required=True)
            command.add_argument("--expected-plan")
            command.add_argument("--expected-policy")
            command.add_argument("--confirm-public-peers", action="store_true")
        if name == "openface-withdraw":
            command.add_argument("--binding", dest="openface_binding", required=True)
        if name in ("init", "config", "quickstart"):
            _policy_arguments(command, config=name == "config")
        if name == "config":
            command.add_argument(
                "--share",
                dest="intake_share",
                choices=["all", "chosen"],
                default=None,
                help="standing public intake: every licence-eligible local copy "
                "joins under the restart grant (all), or each copy is consented "
                "to separately (chosen); changing it clears the restart grant",
            )
            command.add_argument(
                "--licenses",
                "--licences",
                dest="intake_licenses",
                default=None,
                help="comma-separated licence identifiers the standing intake "
                "admits (default: the default families)",
            )
            command.add_argument(
                "--licence-families",
                "--license-families",
                dest="licence_families",
                default=None,
                help="comma-separated licence families to include: "
                + ", ".join(family.id for family in definition().families),
            )
            command.add_argument(
                "--clear-intake",
                action="store_true",
                help="remove the standing intake policy (clears the restart grant)",
            )
        if name in ("init", "config"):
            command.add_argument(
                "--serve-start",
                type=int,
                default=None if name == "config" else 0,
                help="UTC hour inclusive",
            )
            command.add_argument(
                "--serve-end",
                type=int,
                default=None if name == "config" else 0,
                help="UTC hour exclusive; equal means all day",
            )
            command.add_argument(
                "--refresh-seconds",
                type=int,
                default=None if name == "config" else 21600,
            )
        if name in ("config", "quickstart"):
            command.add_argument(
                "--follow-withdrawals",
                choices=["on", "off"],
                default=None,
                help="on: stop serving copies a followed catalog withdrew (your "
                "choice, never a publisher's); off (default): withdrawal is only "
                "an advisory in status. Changing it clears the restart grant"
                + (
                    "; unchanged unless given"
                    if name == "config"
                    else "; an existing mirror keeps its setting unless given"
                ),
            )
        if name == "quickstart":
            command.add_argument(
                "--collection",
                type=Path,
                default=None,
                help="reviewable collection file (sovereign.mirror-collection.v1); "
                "optional with --starter-list",
            )
            command.add_argument(
                "--resume-for",
                type=_duration,
                default=180 * 86400,
                help="standing restart grant, at most 366d (default 180d)",
            )
            command.add_argument(
                "--max-bytes",
                dest="model_max_bytes",
                type=_size,
                default=None,
                help="per-model limit (default: the collection's, else disk budget)",
            )
            command.add_argument(
                "--plan-only",
                action="store_true",
                help="print the review and change nothing",
            )
            command.add_argument(
                CONSENT_FLAG,
                dest="consent_public_serving",
                action="store_true",
                help="consent non-interactively to the printed review",
            )
            command.add_argument(
                "--run",
                dest="run_after",
                action="store_true",
                help="then serve under the new restart grant until stopped",
            )
        if name in ("quickstart", "import-starter"):
            _starter_arguments(command, quickstart=name == "quickstart")
        if name == "import-starter":
            command.add_argument(
                "--plan-only",
                action="store_true",
                help="print the review and change nothing",
            )
            command.add_argument(
                STARTER_CONSENT_FLAG,
                dest="accept_starter",
                action="store_true",
                help="consent non-interactively to the printed import review",
            )
            for flag in ("allow-http", "allow-private"):
                command.add_argument(
                    "--" + flag,
                    action="store_true",
                    help="permit plaintext or private-address mirror hints",
                )
            command.add_argument(
                "--staging",
                dest="starter_staging",
                type=Path,
                default=None,
                help="download staging directory on the mirror's filesystem "
                "(default: beside the mirror directory)",
            )
        if name in ("follow", "retain"):
            command.add_argument(
                "--bundle-trust", dest="mirror_trust", type=Path, required=True
            )
            command.add_argument("--terms-file", type=Path, required=True)
            command.add_argument(
                "--confirm-redistribution", action="store_true", required=True
            )
            command.add_argument(
                "--max-bytes",
                dest="model_max_bytes",
                type=_size,
                default=None,
                help="per-model limit (default: disk budget less headroom); "
                + SIZE_HELP,
            )
        if name == "follow":
            command.add_argument("--source-file", type=Path, required=True)
            command.add_argument("--expected-bootstrap-id", required=True)
            for flag in ("allow-http", "allow-private", "allow-local"):
                command.add_argument("--" + flag, action="store_true")
        if name == "retain":
            command.add_argument(
                "--store", dest="local_store", type=Path, required=True
            )
            command.add_argument(
                "--confirm-reintake",
                action="store_true",
                help="separately authorize copying a removed exact selection again",
            )
        if name == "run":
            choice = command.add_mutually_exclusive_group(required=True)
            choice.add_argument(
                "--public",
                action="store_true",
                help="fresh manual public grant, at most 24 hours",
            )
            choice.add_argument(
                "--resume",
                action="store_true",
                help="require the separate standing resume grant",
            )
            command.add_argument("--seconds", type=int, default=3600)
        if name in ("run", "quickstart"):
            command.add_argument(
                "--torrent-port",
                type=int,
                default=None,
                help="port BitTorrent sharing listens on (default: any free "
                "port); a container publishes this one",
            )
            command.add_argument(
                "--observe",
                dest="observe_mirror",
                action="store_true",
                help="emit bounded live controller activity without peer history",
            )
        if name in (
            "pin",
            "unpin",
            "block",
            "unblock",
            "withhold",
            "release",
            "retry",
            "acknowledge",
            "unwithdraw",
            "prune",
            "export",
            "retain",
            "selection",
            "inspect",
            "export-kit",
            "recover",
        ):
            command.add_argument("--manifest", dest="mirror_manifest", required=True)
        if name == "prune":
            command.add_argument("--confirm-manifest", required=True)
        if name == "retry":
            command.add_argument(
                "--adopt-source-grant",
                action="store_true",
                help="replace this selection's keys/terms with its source's current "
                "grant (after re-following); stop the controller first",
            )
        if name == "grant-resume":
            expiry = command.add_mutually_exclusive_group(required=True)
            expiry.add_argument(
                "--expires",
                dest="resume_expires",
                type=int,
                help="UTC Unix seconds, within 366 days",
            )
            expiry.add_argument(
                "--for",
                dest="resume_for",
                type=_duration,
                help="duration such as 365d, at most 366d",
            )
            command.add_argument("--confirm-resume", action="store_true", required=True)


def _starter_arguments(command: argparse.ArgumentParser, *, quickstart: bool) -> None:
    """The signed starter list, its tier and its independently obtained ID."""
    prefix = "starter-" if quickstart else ""
    command.add_argument(
        "--starter-list" if quickstart else "--list",
        dest="starter_list",
        type=Path,
        required=not quickstart,
        default=None,
        help="signed starter list (sovereign.starter-list.v1); a one-time import"
        + (", optional" if quickstart else ""),
    )
    command.add_argument(
        f"--{prefix}tier",
        dest="starter_tier",
        choices=list(TIERS),
        default="small",
        help="small (default) or standard (includes small)",
    )
    command.add_argument(
        "--expected-starter-list-id" if quickstart else "--expected-list-id",
        dest="expected_list_id",
        required=not quickstart,
        default=None,
        help="the list's SHA-256 identity, obtained independently",
    )
    command.add_argument(
        f"--{prefix}list-trust",
        dest="list_trust",
        type=Path,
        default=None,
        help="optional independently enrolled keys the list signature must meet",
    )
    command.add_argument(
        f"--{prefix}formats",
        dest="starter_formats",
        default="gguf",
        help="gguf (default) or gguf,mlx: mlx adds the Apple silicon MLX "
        "builds of the selected tiers",
    )
    command.add_argument(
        "--accept-starter-terms" if quickstart else "--accept-terms",
        dest="starter_accept",
        action="append",
        default=[],
        help="accept these gated licences (comma-separated, exactly as the "
        "review lists them) for the models this import keeps",
    )
    command.add_argument(
        f"--{prefix}mirror",
        dest="starter_mirror",
        action="append",
        default=[],
        help="extra source for the bundles (URL or local store), tried first",
    )


def _load_starter(arguments: MirrorArguments) -> tuple[StarterList, str] | None:
    """Authenticate the selected starter list against its expected ID."""
    if arguments.starter_list is None:
        if arguments.expected_list_id is not None:
            raise PreservationError("an expected starter list ID needs a list")
        return None
    if arguments.expected_list_id is None:
        raise PreservationError("a starter list needs its expected list ID")
    trust = (
        load_trust(_input(arguments.list_trust))
        if arguments.list_trust is not None
        else None
    )
    starter = verify_starter_list(
        _input(arguments.starter_list), arguments.expected_list_id, trust=trust
    )
    return starter, arguments.expected_list_id


def _accepted(arguments: MirrorArguments) -> tuple[str, ...]:
    """The gated licences accepted on the command line, once each."""
    return tuple(
        dict.fromkeys(
            item.strip()
            for value in arguments.starter_accept
            for item in value.split(",")
            if item.strip()
        )
    )


def _ask_terms(accept: tuple[str, ...], given: tuple[str, ...]) -> tuple[str, ...]:
    """Ask interactively for gated terms not already accepted by flag."""
    if not accept or given or not sys.stdin.isatty():
        return given
    print(
        "\nThese models' licences need your acceptance: "
        + ", ".join(accept)
        + ".\nType 'I accept these terms' to accept exactly them: ",
        end="",
        file=sys.stderr,
        flush=True,
    )
    return accept if sys.stdin.readline().strip() == "I accept these terms" else ()


def _import_starter(
    arguments: MirrorArguments, control: OperationControl
) -> dict[str, JsonValue]:
    """Review a verified starter list, require consent, then import once."""
    loaded = _load_starter(arguments)
    if loaded is None:  # pragma: no cover - argparse requires the list
        raise PreservationError("a starter list is required")
    starter, list_id = loaded
    ledger = MirrorLedger(arguments.mirror_dir)
    plan = plan_import(
        ledger,
        starter,
        list_id,
        arguments.starter_tier,
        parse_formats(arguments.starter_formats),
    )
    text, summary = review_import(starter, plan)
    print(text, file=sys.stderr, flush=True)
    if arguments.plan_only:
        return {"review": summary, "consented": False, "changed": False}
    consented = arguments.accept_starter
    if not consented and sys.stdin.isatty():
        print(
            "\nType 'import' to import these models as reviewed: ",
            end="",
            file=sys.stderr,
            flush=True,
        )
        consented = sys.stdin.readline().strip() == "import"
    accepted = _ask_terms(plan.accept, _accepted(arguments)) if consented else ()
    receipt = import_starter(
        ledger,
        starter,
        list_id,
        arguments.starter_tier,
        consented=consented,
        formats=parse_formats(arguments.starter_formats),
        accepted=accepted,
        options=ImportOptions(
            mirrors=tuple(arguments.starter_mirror),
            allow_http=arguments.allow_http,
            allow_private=arguments.allow_private,
            staging=arguments.starter_staging,
        ),
        control=control,
    )
    return {"review": summary, "consented": True, **receipt}


def _input(path: Path) -> bytes:
    with path.open("rb") as stream:
        data = stream.read(MAX_STATE + 1)
    if len(data) > MAX_STATE:
        raise PreservationError("mirror input exceeds its bound")
    return data


def _observation(status: MirrorObservation) -> None:
    print(
        json.dumps(
            {"event": "mirror_status", "status": status.model_dump(mode="json")}
        ),
        flush=True,
    )


def _prepared(port: int | None) -> None:
    receipt: dict[str, JsonValue] = {"ready": True, "port": port, "anonymous": False}
    if port is None:
        receipt["http_enabled"] = False
    print(json.dumps(receipt), flush=True)


def _announce(
    arguments: MirrorArguments, current: AnnouncePolicy | None
) -> AnnouncePolicy | None:
    """Combine announcement flags with the current policy; opt-ins need a URL."""
    if getattr(arguments, "clear_public_url", False):
        if (
            arguments.public_url
            or arguments.contact
            or arguments.announce_nostr
            or arguments.announce_dht
        ):
            raise PreservationError("clearing the public URL takes no other announce")
        return None
    url = base_url(arguments.public_url) if arguments.public_url else None
    relays = getattr(arguments, "nostr_relays", None)
    if current is None and url is None:
        if (
            arguments.contact
            or arguments.announce_nostr
            or arguments.announce_dht
            or relays
        ):
            raise PreservationError("announcement options need --public-url")
        return None
    previous = current or AnnouncePolicy(public_url=url or "")
    # Nostr is on by default for a new announcement: serving already
    # publishes the address, and relays only make the mirror findable.
    nostr = (
        (previous.nostr if current is not None else True)
        if arguments.announce_nostr is None
        else arguments.announce_nostr
    )
    dht = previous.dht if arguments.announce_dht is None else arguments.announce_dht
    newly_dht = dht and (current is None or not previous.dht)
    contact = arguments.contact if arguments.contact else previous.contact
    if newly_dht and not arguments.confirm_public_announcement:
        raise PreservationError(
            DISCLOSURE + " Add --confirm-public-announcement to proceed."
        )
    return AnnouncePolicy(
        public_url=url or previous.public_url,
        contact=contact,
        nostr=nostr,
        dht=dht,
        relays=tuple(relays) if relays is not None else previous.relays,
    )


def _sharing(
    arguments: MirrorArguments, *, default: bool, warnings: list[JsonValue]
) -> tuple[bool | None, bool | None]:
    """The BitTorrent sharing choices: on by default for a new setup.

    ``default`` is False for ``config``, where an unset flag keeps the
    mirror's choice (None). Without the optional BitTorrent component a
    default stays off with a warning; an explicit request is refused.
    """
    files = getattr(arguments, "share_files", None)
    pirate = getattr(arguments, "share_pirate_face", None)
    if default:
        files = True if files is None else files
        pirate = True if pirate is None else pirate
    if (files or pirate) and not sharing_available():
        if getattr(arguments, "share_files", None) or getattr(
            arguments, "share_pirate_face", None
        ):
            raise PreservationError(
                "BitTorrent sharing needs the optional bittorrent dependency"
            )
        warnings.append(
            "BitTorrent sharing is off: this installation doesn't include the "
            "BitTorrent component (install the bittorrent extra to turn it on)"
        )
        return (False if files is not None else None), (
            False if pirate is not None else None
        )
    return files, pirate


def _notice(event: dict[str, JsonValue]) -> None:
    """Print an owner-facing notice where the operator's logs will show it."""
    print(json.dumps(event), file=sys.stderr, flush=True)


def _ask_cap(arguments: MirrorArguments, monthly: int | None) -> int | None:
    """Offer a monthly upload cap at an interactive quickstart with none."""
    if (
        monthly is not None
        or arguments.egress_monthly is not None
        or arguments.plan_only
        or arguments.consent_public_serving
        or not sys.stdin.isatty()
    ):
        return monthly
    print(
        "\nThis mirror has no monthly upload cap: it will upload as much as "
        "people ask for.\nIf your hosting bills for traffic, set a cap now. "
        "Monthly upload cap (for example 1T; press Enter for no cap): ",
        end="",
        file=sys.stderr,
        flush=True,
    )
    while True:
        answer = sys.stdin.readline().strip()
        if not answer or answer.casefold() in UNCAPPED:
            return None
        try:
            return parse_size(answer)
        except ValueError:
            print(
                "Enter a size such as 500G or 1T, or press Enter for no cap: ",
                end="",
                file=sys.stderr,
                flush=True,
            )


def _warnings(announce: AnnouncePolicy | None) -> list[JsonValue]:
    if announce is not None and announce.public_url.startswith("http://"):
        return ["public URL uses plain http://; prefer https:// behind a TLS proxy"]
    return []


def _intake(
    arguments: MirrorArguments, current: IntakePolicy | None
) -> IntakePolicy | None:
    """Combine intake flags with the current policy; withheld copies are kept."""
    if arguments.clear_intake:
        if (
            arguments.intake_share
            or arguments.intake_licenses
            or (arguments.licence_families)
        ):
            raise PreservationError("clearing the intake policy takes no other choice")
        return None
    if not (
        arguments.intake_share
        or arguments.intake_licenses
        or arguments.licence_families
    ):
        return current
    licences: list[str] = []
    if arguments.licence_families:
        families = {family.id: family for family in definition().families}
        for name in arguments.licence_families.split(","):
            family = families.get(name.strip())
            if family is None:
                raise PreservationError(f"unknown licence family: {name.strip()}")
            licences += [licence.id for licence in family.licences]
    if arguments.intake_licenses:
        licences += [
            item for item in arguments.intake_licenses.split(",") if item.strip()
        ]
    if not licences:
        licences = list(current.licenses if current else DEFAULT_LICENSES)
    share = (
        ("eligible" if arguments.intake_share == "all" else "chosen")
        if arguments.intake_share
        else current.share
        if current
        else "eligible"
    )
    return IntakePolicy(
        share=share,
        licenses=identified_licences(licences),
        definition=LICENCE_DEFINITION_VERSION,
        withheld=current.withheld if current else (),
    )


def _model_limit(arguments: MirrorArguments, ledger: MirrorLedger) -> int:
    """An explicit per-model limit, else what the disk budget could ever admit."""
    if arguments.model_max_bytes is not None:
        return arguments.model_max_bytes
    return derived_model_limit(ledger.read().disk_bytes)


def _quickstart(
    arguments: MirrorArguments, control: OperationControl
) -> dict[str, JsonValue]:
    """Review one collection and/or starter list, require consent, then set up.

    A starter list is imported once after setup (it downloads), then the
    restart grant is recorded again so it covers the imported selections. An
    entry that fails to import is reported; re-running quickstart retries it.
    """
    if arguments.collection is None and arguments.starter_list is None:
        raise PreservationError("quickstart needs --collection or --starter-list")
    collection, document = (
        load_collection(arguments.collection)
        if arguments.collection is not None
        else (None, None)
    )
    starter = _load_starter(arguments)
    # Quickstart states the whole policy: no public URL means no announcement.
    announce = _announce(arguments, None)
    # Upload caps are opt-in. An existing mirror keeps the caps it has unless
    # a value (or "none") is given; a new one has none unless one is given.
    existing = (
        MirrorLedger(arguments.mirror_dir).read()
        if (arguments.mirror_dir / "mirror.json").exists()
        else None
    )
    daily, monthly = (
        _resolved_cap(arguments.egress_daily)
        if arguments.egress_daily is not None or existing is None
        else existing.egress_daily,
        _resolved_cap(arguments.egress_monthly)
        if arguments.egress_monthly is not None or existing is None
        else existing.egress_monthly,
    )
    monthly = _ask_cap(arguments, monthly)
    notes: list[JsonValue] = []
    share_files, pirate_face = _sharing(arguments, default=True, warnings=notes)
    settings = QuickstartSettings(
        name=arguments.mirror_name or default_name(),
        disk_bytes=arguments.disk_bytes or BUDGETS[0][1],
        ingress_daily=arguments.ingress_daily or BUDGETS[1][1],
        egress_daily=daily,
        egress_monthly=monthly,
        share_files=share_files,
        pirate_face=pirate_face,
        bind=arguments.mirror_bind or "127.0.0.1",
        port=8080 if arguments.mirror_port is None else arguments.mirror_port,
        announce=announce,
        resume_seconds=arguments.resume_for or 180 * 86400,
        max_bytes=arguments.model_max_bytes,
        # Off unless chosen; an existing mirror keeps the choice it has.
        follow_withdrawals=follow == "on"
        if (follow := getattr(arguments, "follow_withdrawals", None)) is not None
        else existing is not None and existing.follow_withdrawals,
    )
    text, summary = review(collection, document, settings)
    if notes:
        text += "\n" + "\n".join(f"  ! {note}" for note in notes)
        earlier = summary["warnings"]
        summary["warnings"] = [
            *(earlier if isinstance(earlier, list) else []),
            *notes,
        ]
    if starter is not None:
        starter_text, starter_summary = _starter_review(
            arguments, existing, starter, settings.disk_bytes
        )
        text += "\n\n" + starter_text
        summary["starter"] = starter_summary
    print(text, file=sys.stderr, flush=True)
    if arguments.plan_only:
        return {
            "review": summary,
            "consented": False,
            "changed": False,
            "network_started": False,
        }
    consented = arguments.consent_public_serving
    if not consented and sys.stdin.isatty():
        print(
            "\nType 'serve' to consent to public serving as reviewed: ",
            end="",
            file=sys.stderr,
            flush=True,
        )
        consented = sys.stdin.readline().strip() == "serve"
    ledger, receipt = apply_quickstart(
        arguments.mirror_dir, collection, document, settings, consented=consented
    )
    result: dict[str, JsonValue] = {
        "review": summary,
        "consented": True,
        **receipt,
        "mirror_key": mirror_key_id(ledger) if announce else None,
    }
    if starter is not None:
        pending = plan_import(
            ledger,
            starter[0],
            starter[1],
            arguments.starter_tier,
            parse_formats(arguments.starter_formats),
        )
        result["starter"] = import_starter(
            ledger,
            starter[0],
            starter[1],
            arguments.starter_tier,
            consented=True,
            formats=parse_formats(arguments.starter_formats),
            accepted=_ask_terms(pending.accept, _accepted(arguments)),
            options=ImportOptions(
                mirrors=tuple(arguments.starter_mirror), keep_going=True
            ),
            control=control,
        )
        # The import adds selections; grant again so the grant covers them.
        expires = receipt["restart_expires"]
        if isinstance(expires, int):
            grant_restart(ledger, expires)
    if arguments.run_after:
        result["run"] = run_mirror(
            ledger,
            resume=True,
            control=control,
            prepared=_prepared,
            torrent_port=arguments.torrent_port,
            notice=_notice,
        )
    return result


def _starter_review(
    arguments: MirrorArguments,
    existing: MirrorState | None,
    starter: tuple[StarterList, str],
    disk_bytes: int,
) -> tuple[str, dict[str, JsonValue]]:
    """Review a starter import against the disk budget quickstart will set."""
    if existing is not None:
        ledger = MirrorLedger(arguments.mirror_dir)
        plan = plan_import(
            ledger,
            starter[0],
            starter[1],
            arguments.starter_tier,
            parse_formats(arguments.starter_formats),
        )
        plan = StarterPlan(
            list_id=plan.list_id,
            tier=plan.tier,
            entries=plan.entries,
            status=plan.status,
            new_bytes=plan.new_bytes,
            usage=plan.usage,
            disk_bytes=disk_bytes,
            formats=plan.formats,
            addon_bytes=plan.addon_bytes,
        )
    else:
        formats = parse_formats(arguments.starter_formats)
        entries = select_tier(starter[0], arguments.starter_tier, formats)
        plan = StarterPlan(
            list_id=starter[1],
            tier=arguments.starter_tier,
            entries=entries,
            status={entry.entry_id: "new" for entry in entries},
            new_bytes=sum(entry.size_bytes for entry in entries),
            usage=0,
            disk_bytes=disk_bytes,
            formats=formats,
            addon_bytes=addon_bytes(starter[0], arguments.starter_tier),
        )
    # An upper estimate that does not fit is not a refusal: the import's exact
    # check (each missing file once) decides after setup and reports it.
    given = _accepted(arguments)
    if not arguments.plan_only and (given or not sys.stdin.isatty()):
        # Refuse before quickstart changes anything, not after setup. An
        # interactive run with no flag is asked after the review instead.
        try:
            plan.check_acceptance(given)
        except PreservationError as error:
            raise PreservationError(
                f"{error}; pass --accept-starter-terms with exactly those licences"
            ) from error
    return review_import(starter[0], plan)


def run_mirror_command(
    arguments: MirrorArguments, control: OperationControl
) -> dict[str, JsonValue]:
    """Execute exactly one local mirror action; init/follow/plan never connect."""
    action = arguments.mirror_action
    if action == "init":
        announce = _announce(arguments, None)
        # Resolved (and an unavailable explicit request refused) before
        # anything is created, so a refusal leaves no half-set-up mirror.
        warnings = _warnings(announce)
        share_files, pirate_face = _sharing(arguments, default=True, warnings=warnings)
        ledger = MirrorLedger.initialize(
            arguments.mirror_dir,
            name=arguments.mirror_name or default_name(),
            disk_bytes=arguments.disk_bytes,
            ingress_daily=arguments.ingress_daily,
            egress_daily=_resolved_cap(arguments.egress_daily),
            egress_monthly=_resolved_cap(arguments.egress_monthly),
            bind=arguments.mirror_bind,
            port=arguments.mirror_port,
            serve_start=arguments.serve_start,
            serve_end=arguments.serve_end,
            refresh_seconds=arguments.refresh_seconds,
            announce=announce,
        )
        set_sharing(
            ledger, file_torrents=bool(share_files), pirate_face=bool(pirate_face)
        )
        if ledger.read().egress_monthly is None:
            warnings.append(UNCAPPED_NOTE)
        return {
            "initialized": True,
            "network_started": False,
            "warnings": warnings,
            "policy": plan(ledger),
        }
    if action == "quickstart":
        return _quickstart(arguments, control)
    if action == "import-starter":
        return _import_starter(arguments, control)
    ledger = MirrorLedger(arguments.mirror_dir)
    if action == "config":
        before = ledger.read()
        announce = _announce(arguments, before.announce)
        changes: dict[str, object] = {
            key: value
            for key, value in {
                "name": arguments.mirror_name,
                "disk_bytes": arguments.disk_bytes,
                "ingress_daily": arguments.ingress_daily,
                "egress_daily": arguments.egress_daily,
                "egress_monthly": arguments.egress_monthly,
                "bind": arguments.mirror_bind,
                "port": arguments.mirror_port,
                "serve_start": arguments.serve_start,
                "serve_end": arguments.serve_end,
                "refresh_seconds": arguments.refresh_seconds,
                "follow_withdrawals": None
                if arguments.follow_withdrawals is None
                else arguments.follow_withdrawals == "on",
            }.items()
            if value is not None
        }
        for key in ("egress_daily", "egress_monthly"):
            if changes.get(key) == "none":
                changes[key] = None  # Explicitly no upload cap.
        if announce != before.announce:
            changes["announce"] = announce
        intake = _intake(arguments, before.intake)
        warnings = _warnings(announce)
        share_files, pirate_face = _sharing(arguments, default=False, warnings=warnings)
        # Preflight: settings, caps and the intake policy validate together
        # before anything is written; a later refusal restores the ledger.
        MirrorState.model_validate(
            upgrade_profile(
                before.model_copy(update={**changes, "intake": intake})
            ).model_dump()
        )
        try:
            after = configure_mirror(ledger, changes) if changes else before
            if intake != before.intake:
                after = configure_intake(ledger, intake)
                changes["intake"] = True
            if share_files is not None or pirate_face is not None:
                native = after.native_policy
                if set_sharing(
                    ledger,
                    file_torrents=bool(native and native.file_torrents)
                    if share_files is None
                    else share_files,
                    pirate_face=bool(native and native.pirate_face)
                    if pirate_face is None
                    else pirate_face,
                ):
                    changes["bittorrent"] = True
                    after = ledger.read()
        except BaseException:
            if ledger.read() != before:
                restored = before
                with ledger.service_lock():
                    ledger.update(lambda _current: restored)
            raise
        return {
            "configured": [cast(JsonValue, key) for key in sorted(changes)],
            "network_started": False,
            "restart_grant_invalidated": before.restart is not None
            and after.restart is None,
            "warnings": [
                *warnings,
                *([UNCAPPED_NOTE] if after.egress_monthly is None else []),
            ],
            "policy": plan(ledger),
        }
    if action in ("plan", "status"):
        return plan(ledger)
    if action == "selection":
        selected = selection_status(ledger, arguments.mirror_manifest)
        return {
            "manifest": arguments.mirror_manifest,
            "selected": selected is not None,
            "state": selected.state if selected is not None else None,
            "origin": selected.origin if selected is not None else None,
            "pinned": selected.pinned if selected is not None else False,
            "blocked": selected.blocked if selected is not None else False,
            "network_started": False,
        }
    if action == "inspect":
        metadata = inspect_selection(ledger, arguments.mirror_manifest)
        return {
            "manifest": arguments.mirror_manifest,
            "metadata": metadata.model_dump(mode="json"),
            "payload_bytes_verified": False,
            "network_started": False,
        }
    if action == "export-kit":
        kit = export_selection_kit(
            ledger,
            arguments.mirror_manifest,
            arguments.export_output,
            control=control,
        )
        return {
            "manifest": arguments.mirror_manifest,
            "members": len(kit.manifest.members),
            "kit_bytes": kit.kit_bytes,
            "exported": True,
            "network_started": False,
            "grants_imported": False,
        }
    if action == "recover":
        manifest = recover_selection(ledger, arguments.mirror_manifest, control=control)
        return {
            "manifest": arguments.mirror_manifest,
            "members": len(manifest.members),
            "state": "retained",
            "payload_bytes_verified": True,
            "network_started": False,
            "grants_imported": False,
        }
    if action == "http":
        state = configure_http(ledger, enabled=arguments.http_enabled)
        return {
            "http_enabled": state.http_enabled,
            "network_started": False,
            "restart_grant_invalidated": True,
        }
    if action == "retain":
        manifest = retain_local(
            ledger,
            arguments.local_store,
            arguments.mirror_manifest,
            SourceGrant(
                trust=load_trust(_input(arguments.mirror_trust)),
                terms=TypeAdapter(tuple[Terms, ...]).validate_json(
                    _input(arguments.terms_file)
                ),
                max_bytes=_model_limit(arguments, ledger),
            ),
            control=control,
            confirm_reintake=arguments.confirm_reintake,
        )
        return {
            "manifest": arguments.mirror_manifest,
            "members": len(manifest.members),
            "retained": True,
            "network_started": False,
            "grants_imported": False,
        }
    if action == "follow":
        terms = TypeAdapter(tuple[Terms, ...]).validate_json(
            _input(arguments.terms_file)
        )
        source = follow(
            ledger,
            _input(arguments.source_file),
            arguments.expected_bootstrap_id,
            SourceGrant(
                trust=load_trust(_input(arguments.mirror_trust)),
                terms=terms,
                max_bytes=_model_limit(arguments, ledger),
                allow_http=arguments.allow_http,
                allow_private=arguments.allow_private,
                allow_local=arguments.allow_local,
            ),
        )
        return {
            "source_id": source,
            "network_started": False,
            "model_authority": "mirror only",
        }
    if action == "run":
        return run_mirror(
            ledger,
            public=arguments.public,
            resume=arguments.resume,
            seconds=arguments.seconds,
            control=control,
            prepared=_prepared,
            observe=_observation if arguments.observe_mirror else None,
            torrent_port=arguments.torrent_port,
            notice=_notice,
        )
    if action == "transports":
        configure(
            ledger,
            ipfs_binary=arguments.ipfs_binary,
            ipfs_sha256=arguments.ipfs_sha256,
            torrent=arguments.torrent,
            bootstrap=tuple(arguments.bootstrap),
            allow_private_peers=arguments.allow_private_peers,
            max_active=arguments.max_active,
            session_seconds=arguments.session_seconds,
            session_bytes=arguments.session_bytes,
            upload_rate=arguments.upload_rate,
            pirate_face=arguments.pirate_face,
            openface=arguments.openface,
            file_torrents=arguments.file_torrents,
        )
        return {
            "configured": True,
            "network_started": False,
            "restart_grant_invalidated": True,
        }
    if action == "openface-share":
        from .models import MAX_METADATA_BYTES
        from .openface import OpenFaceSelection
        from .openface_sharing import approve, prepare

        def bounded(path: Path) -> bytes:
            with path.open("rb") as stream:
                data = stream.read(MAX_METADATA_BYTES + 1)
            if len(data) > MAX_METADATA_BYTES:
                raise PreservationError("openface_sharing_metadata_limit")
            return data

        reviewed = prepare(
            ledger,
            arguments.mirror_manifest,
            OpenFaceSelection.model_validate_json(
                bounded(arguments.openface_selection)
            ),
            entry=bounded(arguments.openface_entry),
            metainfo=bounded(arguments.openface_metainfo),
            source=arguments.openface_source,
        )
        if not arguments.confirm_public_peers:
            return reviewed.view()
        if (arguments.expected_plan, arguments.expected_policy) != (
            reviewed.review_id,
            reviewed.policy,
        ):
            raise PreservationError("openface_sharing_plan_changed")
        approved = approve(ledger, reviewed, acknowledge_public_peers=True)
        return {
            "binding": approved.key,
            "network_started": False,
            "restart_grant_invalidated": True,
        }
    if action == "openface-withdraw":
        from .openface_sharing import withdraw

        withdraw(ledger, arguments.openface_binding)
        return {
            "binding": arguments.openface_binding,
            "withdrawn": True,
            "retained_bytes_deleted": False,
        }
    if action == "export":
        data = export_reference(
            ledger, arguments.mirror_manifest, arguments.export_kind
        )
        write_reference(arguments.export_output, data)
        return {"exported": True, "network_started": False, "grants_imported": False}
    if action == "grant-resume":
        expires = (
            arguments.resume_expires
            if arguments.resume_expires is not None
            else int(time.time()) + (arguments.resume_for or 0)
        )
        state = grant_restart(ledger, expires)
        return {
            "action": action,
            "restart_expires": expires,
            "policy_id": state.restart.policy_id if state.restart else None,
            "retained_bytes_deleted": False,
            "recorded_at": int(time.time()),
        }
    if action == "retry":
        retry_selection(
            ledger,
            arguments.mirror_manifest,
            adopt_source_grant=arguments.adopt_source_grant,
        )
    elif action == "revoke-resume":
        ledger.update(lambda s: s.model_copy(update={"restart": None}))
    elif action in ("pause", "resume", "leave"):
        ledger.update(
            lambda s: s.model_copy(
                update={
                    "paused": action != "resume",
                    "left": action == "leave",
                    "restart": None if action == "leave" else s.restart,
                }
            )
        )
    elif action in ("withhold", "release"):
        withhold(ledger, arguments.mirror_manifest, withheld=action == "withhold")
    elif action == "prune":
        return TypeAdapter(dict[str, JsonValue]).validate_python(
            prune(ledger, arguments.mirror_manifest, arguments.confirm_manifest)
        )
    else:
        model_action(ledger, arguments.mirror_manifest, action)
    receipt: dict[str, JsonValue] = {
        "action": action,
        "retained_bytes_deleted": action == "prune",
        "recorded_at": int(time.time()),
    }
    if action == "unwithdraw":
        receipt["deprecated"] = "use 'mirror acknowledge'; withdrawal is advisory"
    return receipt
