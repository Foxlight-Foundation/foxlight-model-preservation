"""Built-in registry discovery with pinned TUF trust and local-only search.

The preset supplies discovery, not executable model authorization. Original
catalog bytes and proof roles are retained for independent offline verification.
"""

from __future__ import annotations

import copy
import json
import re
import sys
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from pydantic import JsonValue
from tuf.api.exceptions import DownloadError, DownloadHTTPError, RepositoryError
from tuf.ngclient.config import UpdaterConfig
from tuf.ngclient.fetcher import FetcherInterface

from .. import safefs
from ..cards import ModelCardEnvelope, identity_json, load_card
from ..models import MAX_METADATA_BYTES, PreservationError
from ..operations import OperationControl, OperationError
from ..registry_proof import (
    RegistryProof,
    VersionFloor,
    create_registry_proof,
    packaged_registry_roots,
    registry_root_version,
    verify_registry_proof,
)
from ..search_rank import MATCH_ORDER, registry_match
from ..signing import digest, encode_record, strict_json
from ..storage import atomic_bytes, directory, read_metadata
from ..transfer import MirrorHTTPError, TransferPolicy, response
from ..tuf_client import TufUpdater

_ROOT_HISTORY = re.compile(r"root_history/[1-9][0-9]{0,15}\.root\.json")


def _current_root(root: int) -> str:
    """The ``root_history`` file ``root.json`` stands for: a link, or a copy."""
    try:
        name = safefs.readlink_at(root, "root.json")
        if sys.platform == "win32":
            name = name.replace("\\", "/")
    except FileNotFoundError:
        raise
    except OSError:
        if sys.platform != "win32":
            raise
        # A copy (see _Updater): its own version names the history file.
        data = read_metadata(root, "root.json")
        value = strict_json(data)
        signed = value.get("signed") if isinstance(value, dict) else None
        version = signed.get("version") if isinstance(signed, dict) else None
        if type(version) is not int or version < 1:
            raise PreservationError("unsafe TUF root history") from None
        name = f"root_history/{version}.root.json"
        if read_metadata(root, name) != data:
            raise PreservationError("unsafe TUF root history") from None
    if not _ROOT_HISTORY.fullmatch(name):
        raise PreservationError("unsafe TUF root history")
    return name


REGISTRY_URL = "https://registry.foxlight.ai/"
VIRTUAL_URL = "https://registry.sovereign.invalid/"
CATALOG_PATH = "v1/catalog.json"
# Card licences ride in their own signed target so registry readers that
# validate the catalog strictly (older Skulk) never see an unknown field.
LICENCES_PATH = "v1/card-licences.json"
MAX_LICENCES_BYTES = 1024**2
_LICENCE_ID = re.compile(r"[a-z0-9][a-z0-9.+-]{0,63}")


class RegistryFetcher(FetcherInterface):
    """Fetch only bounded top-level registry roles and the selected catalog."""

    def __init__(self, endpoint: str, control: OperationControl | None = None) -> None:
        self.control = control or OperationControl()
        self.endpoint = endpoint
        self.remaining = 32 * 1024**2
        self.requests = 40
        self.deadline = time.monotonic() + 90

    def _fetch(self, url: str) -> Iterator[bytes]:
        self.control.checkpoint()
        relative = url.removeprefix(VIRTUAL_URL)
        if not url.startswith(VIRTUAL_URL) or not re.fullmatch(
            r"(?:metadata/(?:[1-9][0-9]{0,15}\.)?(?:root|timestamp|snapshot|targets)\.json|targets/v1/(?:[0-9a-f]{64}\.)?(?:catalog|card-licences)\.json)",
            relative,
        ):
            raise PreservationError("unsupported registry metadata route")
        if self.requests <= 0 or time.monotonic() >= self.deadline:
            raise PreservationError("registry update allowance exhausted")
        self.requests -= 1
        policy = TransferPolicy(timeout=min(15, self.deadline - time.monotonic()))
        try:
            with response(self.endpoint, relative, policy) as stream:
                count = 0
                while chunk := stream.read(64 * 1024):
                    self.control.checkpoint()
                    count += len(chunk)
                    self.remaining -= len(chunk)
                    if count > MAX_METADATA_BYTES or self.remaining < 0:
                        raise PreservationError("registry metadata exceeds allowance")
                    if time.monotonic() >= self.deadline:
                        raise PreservationError("registry update deadline exceeded")
                    yield chunk
        except MirrorHTTPError as error:
            raise DownloadHTTPError(
                "registry metadata unavailable", error.status_code
            ) from error


def with_licence(
    metadata: dict[str, JsonValue] | None, licence: str | None
) -> dict[str, JsonValue] | None:
    """Add the signed registry licence to catalog metadata that names none."""
    if licence is None or (metadata is not None and metadata.get("license")):
        return metadata
    return {**(metadata or {}), "license": licence}


def result_order(
    row: dict[str, JsonValue], *, browsing: bool
) -> tuple[bool, bool, int, str]:
    """Order search results: saveable models first, then smallest first.

    When browsing without a search or a chosen use, chat models come before
    the rest, since that is what most newcomers look for first.
    """
    details = row.get("details")
    purposes: JsonValue = details.get("purposes") if isinstance(details, dict) else None
    chat = isinstance(purposes, list) and "chat" in purposes
    size = row.get("size_bytes")
    return (
        row.get("download_support") != "ready",
        browsing and not chat,
        size if type(size) is int else 2**53,
        str(row.get("name")),
    )


def _include_quantizations(
    page: list[dict[str, JsonValue]],
    remaining: list[dict[str, JsonValue]],
    budget: int,
) -> None:
    """Expose later ready choices without paging through unrelated models.

    Only signed card IDs and display fields travel with the first matching
    listing. Keep the original rows, order, offsets and response bound intact.
    """

    def group(row: dict[str, JsonValue]) -> tuple[str, ...] | None:
        details = row.get("details")
        repository = details.get("repository") if isinstance(details, dict) else None
        if not repository or not row.get("quantization"):
            return None
        return (
            str(repository),
            str(row["format"]),
            str(row.get("search_match")),
            str(row["workloads"]),
        )

    visible: dict[tuple[str, ...], dict[str, JsonValue]] = {}
    for row in page:
        if (key := group(row)) is not None:
            visible.setdefault(key, row)
    if not visible:
        return
    for row in remaining:
        if row["download_support"] != "ready":
            continue
        key = group(row)
        if key is None or key not in visible:
            continue
        first = visible[key]
        choice = {
            k: row[k]
            for k in ("card_id", "quantization", "size_bytes", "complete_file_map")
        }
        size = len(json.dumps(choice, separators=(",", ":"))) + 1
        if "quantization_choices" not in first:
            size += len(',"quantization_choices":[]')
        if size > budget:
            break
        budget -= size
        choices = cast(list[JsonValue], first.setdefault("quantization_choices", []))
        choices.append(choice)


@dataclass(frozen=True)
class _Accepted:
    """One catalog that passed every check, with the exact bytes it was read from."""

    raw: bytes
    encoded_proof: bytes
    proof: RegistryProof
    cards: tuple[ModelCardEnvelope, ...]


@dataclass(frozen=True)
class _Listing:
    """What search needs from one card, independent of any query."""

    card: ModelCardEnvelope
    details: dict[str, JsonValue]
    words: str
    claims: JsonValue
    row: dict[str, JsonValue]


@dataclass(frozen=True)
class _Listings:
    """Prepared listings, with the exact inputs they were built from."""

    accepted: _Accepted
    licences: dict[str, str]
    items: tuple[_Listing, ...]


class RegistryCatalog:
    """One optional preset with authenticated updates and retained offline browse."""

    def __init__(
        self, cache: Path, *, anchor: bytes | None = None, endpoint: str = REGISTRY_URL
    ) -> None:
        self.cache = cache
        # The packaged history anchors proofs at its first root, which every
        # release can verify, and starts refreshes from its newest root, so a
        # retired root key cannot vouch for a forged successor. An explicit
        # anchor keeps the single-root behaviour for private registries.
        self.known_roots: tuple[bytes, ...]
        if anchor is None:
            packaged = packaged_registry_roots()
            self.known_roots = packaged
            self.anchor, self.bootstrap = packaged[0], packaged[-1]
        else:
            self.known_roots = ()
            self.anchor = self.bootstrap = anchor
        self.endpoint = endpoint
        # Checking a complete catalog takes seconds on a small computer, and
        # Find searches on every change of the query. Each read still compares
        # the retained files' bytes; only unchanged bytes reuse earlier work.
        self._reuse = threading.RLock()
        self._accepted: _Accepted | None = None
        self._listings: _Listings | None = None
        with directory(cache, create=True):
            pass

    def refresh_due(self) -> bool:
        """The accepted pointer is replaced only after a verified catalog update."""
        with directory(self.cache) as root:
            try:
                accepted = safefs.stat_at(root, "accepted.json").st_mtime
            except FileNotFoundError:
                return True
        return time.time() - accepted > 24 * 60 * 60

    def refresh(
        self, *, control: OperationControl | None = None
    ) -> dict[str, JsonValue]:
        """Update metadata; keep the last accepted snapshot on failure."""
        metadata = self.cache / "metadata"
        targets = self.cache / "targets"
        with directory(metadata, create=True) as root:
            try:
                safefs.stat_at(root, "root.json")
            except FileNotFoundError:
                atomic_bytes(root, "root.json", self.bootstrap)
        with directory(targets, create=True):
            pass
        updater = TufUpdater(
            str(metadata),
            VIRTUAL_URL + "metadata/",
            str(targets),
            VIRTUAL_URL + "targets/",
            fetcher=RegistryFetcher(self.endpoint, control),
            config=UpdaterConfig(max_root_rotations=32),
            # Start from the embedded anchor rather than the cached root.json;
            # python-tuf replays newer roots it already verified into
            # root_history, so rotations survive without trusting the cache.
            bootstrap=self.bootstrap,
        )
        updater.refresh()
        target = updater.get_targetinfo(CATALOG_PATH)
        if target is None or target.length > MAX_METADATA_BYTES:
            raise PreservationError("registry catalog missing or too large")
        path = Path(updater.download_target(target))
        raw = path.read_bytes()
        target.verify_length_and_hashes(raw)
        with directory(metadata) as root:
            root_name = _current_root(root)
            current = strict_json(read_metadata(root, root_name))
            if not isinstance(current, dict) or not isinstance(current["signed"], dict):
                raise PreservationError("invalid root")
            version = current["signed"]["version"]
            anchor = strict_json(self.anchor)
            if not isinstance(anchor, dict) or not isinstance(
                anchor.get("signed"), dict
            ):
                raise PreservationError("invalid registry anchor")
            initial = cast(dict[str, JsonValue], anchor["signed"]).get("version")
            if (
                type(initial) is not int
                or type(version) is not int
                or not initial <= version <= initial + 32
            ):
                raise PreservationError("unsupported root rotation count")
            # Packaged roots come from the package, not the cache: a refresh
            # that starts from a later packaged root never writes the earlier
            # ones to root_history.
            packaged = {registry_root_version(item): item for item in self.known_roots}
            roots = tuple(
                packaged.get(index)
                or read_metadata(root, f"root_history/{index}.root.json")
                for index in range(initial + 1, version + 1)
            )
            proof = create_registry_proof(
                trusted_root=self.anchor,
                root_chain=roots,
                timestamp=read_metadata(root, "timestamp.json"),
                snapshot=read_metadata(root, "snapshot.json"),
                targets=read_metadata(root, "targets.json"),
                target_path=CATALOG_PATH,
                target=raw,
            )
        cards = self._cards(raw)
        if not cards:
            raise PreservationError("registry catalog contains no cards")
        # Validate the complete proof before publishing a browser-visible head.
        verify_registry_proof(
            encode_record(proof),
            self.anchor,
            cards[0].card_id,
            known_roots=self.known_roots,
        )
        identity = digest(raw)
        licences = self._download_licences(updater, raw, proof)
        with directory(self.cache) as root:
            atomic_bytes(root, "catalogs/" + identity + ".json", raw)
            atomic_bytes(root, "proofs/" + identity + ".json", encode_record(proof))
            if licences is not None:
                atomic_bytes(root, "licences/" + identity + ".json", licences)
            atomic_bytes(root, "accepted.json", identity_json({"catalog_id": identity}))
        return self.search()

    @staticmethod
    def _download_licences(
        updater: TufUpdater, catalog: bytes, proof: RegistryProof
    ) -> bytes | None:
        """Fetch the signed card-licence target, or None when this head has none.

        A missing or unusable licence file never blocks a catalog update:
        listings then simply name no licence, as before the file existed.
        """
        target = updater.get_targetinfo(LICENCES_PATH)
        if target is None or target.length > MAX_LICENCES_BYTES:
            return None
        try:
            raw = Path(updater.download_target(target)).read_bytes()
            target.verify_length_and_hashes(raw)
            RegistryCatalog._licences(raw, catalog, proof)
        except OperationError:
            # Cancellation and operation budgets still stop the whole update.
            raise
        except (
            PreservationError,
            ValueError,
            OSError,
            DownloadError,
            RepositoryError,
        ):
            return None
        return raw

    @staticmethod
    def _licences(raw: bytes, catalog: bytes, proof: RegistryProof) -> dict[str, str]:
        """Check retained licence bytes offline against the proof's signed targets.

        The proof already carries the complete signed ``targets.json``, so the
        file's length and hash are re-checked without contacting the registry.
        It must describe the same snapshot as the catalog it sits beside.
        """
        from tuf.api.metadata import (
            Metadata,
            Targets,  # pyright: ignore[reportPrivateImportUsage]
        )

        from ..signing import decode_base64

        targets = Metadata[Targets].from_bytes(decode_base64(proof.targets)).signed
        info = targets.targets.get(LICENCES_PATH)
        if info is None or "sha256" not in info.hashes:
            raise PreservationError("card licences are not signed")
        info.verify_length_and_hashes(raw)
        value = strict_json(raw)
        listing = strict_json(catalog)
        if (
            not isinstance(value, dict)
            or value.get("schema_version") != 1
            or not isinstance(listing, dict)
            or value.get("snapshot_id") != listing.get("snapshot_id")
            or not isinstance(value.get("licences"), dict)
        ):
            raise PreservationError("invalid card licences")
        return {
            str(card_id): licence
            for card_id, licence in cast(
                dict[str, JsonValue], value["licences"]
            ).items()
            if isinstance(licence, str) and _LICENCE_ID.fullmatch(licence)
        }

    def licences(self, identity: str | None = None) -> dict[str, str]:
        """Each card's signed registry licence for an accepted snapshot, offline."""
        # The catalog itself must authenticate; only the licence file is optional.
        raw, proof = self.snapshot(identity)
        try:
            with directory(self.cache) as root:
                licences = read_metadata(root, "licences/" + digest(raw) + ".json")
            return self._licences(licences, raw, proof)
        except (PreservationError, ValueError, OSError, RepositoryError):
            return {}

    @staticmethod
    def _cards(raw: bytes) -> tuple[ModelCardEnvelope, ...]:
        value = strict_json(raw)
        if not isinstance(value, dict) or not isinstance(value.get("cards"), list):
            raise PreservationError("invalid registry catalog")
        cards: list[ModelCardEnvelope] = []
        for card in cast(list[JsonValue], value["cards"]):
            try:
                cards.append(load_card(identity_json(card)))
            except ValueError:
                # Unknown profiles remain in the exact retained catalog. They do
                # not become downloadable selections through an older adapter.
                continue
        if len({card.card_id for card in cards}) != len(cards):
            raise PreservationError("ambiguous registry cards")
        return tuple(cards)

    def snapshot(self, identity: str | None = None) -> tuple[bytes, RegistryProof]:
        """Load an accepted exact snapshot without contacting the registry."""
        accepted = self._load(identity)
        return accepted.raw, accepted.proof

    def _load(self, identity: str | None = None) -> _Accepted:
        """Authenticate the retained files, or reuse that work for the same bytes."""
        with self._reuse:
            with directory(self.cache) as root:
                if identity is None:
                    selected = strict_json(read_metadata(root, "accepted.json"))
                    if not isinstance(selected, dict):
                        raise PreservationError("invalid registry cache")
                    identity = str(selected.get("catalog_id"))
                if not re.fullmatch(r"[0-9a-f]{64}", identity):
                    raise PreservationError("invalid catalog identity")
                raw = read_metadata(root, "catalogs/" + identity + ".json")
                encoded = read_metadata(root, "proofs/" + identity + ".json")
            known = self._accepted
            if (
                known is not None
                and known.raw == raw
                and known.encoded_proof == encoded
                and digest(raw) == identity
            ):
                return known
            proof = RegistryProof.model_validate_json(encoded)
            if digest(raw) != identity:
                raise PreservationError("registry cache changed")
            cards = self._cards(raw)
            if not cards:
                raise PreservationError("registry cache contains no supported cards")
            verified = verify_registry_proof(
                encode_record(proof),
                self.anchor,
                cards[0].card_id,
                mode="historical",
                known_roots=self.known_roots,
            )
            if verified.report.target_sha256 != identity:
                raise PreservationError("registry cache proof changed")
            self._accepted = _Accepted(raw, encoded, proof, cards)
            return self._accepted

    def select(
        self, identity: str, card_id: str
    ) -> tuple[ModelCardEnvelope, RegistryProof]:
        """Authenticate a selected original card against the application's anchor."""
        _raw, proof = self.snapshot(identity)
        card = verify_registry_proof(
            encode_record(proof),
            self.anchor,
            card_id,
            mode="historical",
            known_roots=self.known_roots,
        ).card
        return card, proof

    def verify_current(self, proof: RegistryProof, card_id: str) -> None:
        """Check fresh publication against this owner's already observed TUF floors.

        A retained proof cannot regain current assurance after a newer verified
        root or role was observed, including an update whose catalog was rejected.
        Historical inspection remains separately available for exact old data.
        """
        floors: dict[str, int] = {}
        metadata = self.cache / "metadata"
        if metadata.exists():
            with directory(metadata) as root:
                for role in ("root", "timestamp", "snapshot", "targets"):
                    name = role + ".json"
                    try:
                        if role == "root":
                            name = _current_root(root)
                        value = strict_json(read_metadata(root, name))
                    except FileNotFoundError:
                        continue
                    signed = value.get("signed") if isinstance(value, dict) else None
                    version = (
                        signed.get("version") if isinstance(signed, dict) else None
                    )
                    if type(version) is not int or version < 1:
                        raise PreservationError("invalid retained update floor")
                    floors[role] = version
        verify_registry_proof(
            encode_record(proof),
            self.anchor,
            card_id,
            minimum_versions=VersionFloor(**floors),
            known_roots=self.known_roots,
        )

    def _prepared(self) -> _Listings:
        """Describe every accepted card once for each exact catalog and licence set."""
        from .presentation import card_summary, search_words
        from .selection import hub_listing_files, registry_file_map, registry_recipe

        with self._reuse:
            accepted = self._load()
            licences = self.licences(digest(accepted.raw))
            known = self._listings
            if (
                known is not None
                and known.accepted is accepted
                and known.licences == licences
            ):
                return known
            parsed = strict_json(accepted.raw)
            captured_metadata = (
                parsed.get("card_metadata") if isinstance(parsed, dict) else None
            )
            items: list[_Listing] = []
            for card in accepted.cards:
                # Display the same selected base-origin paths as download review.
                # Unsupported selections remain browsable with their original map.
                try:
                    selected = registry_file_map(card)
                except PreservationError:
                    selected = None
                captured = (
                    captured_metadata.get(card.card_id)
                    if isinstance(captured_metadata, dict)
                    else None
                )
                metadata = with_licence(
                    captured if isinstance(captured, dict) else None,
                    licences.get(card.card_id),
                )
                details = card_summary(
                    card,
                    metadata=metadata,
                    selected_files=(
                        path
                        for repository, revision, path in selected
                        if (repository, revision)
                        == (card.artifact.repository, card.artifact.revision)
                    )
                    if selected is not None
                    else None,
                )
                bundle = card.artifact.bundle
                file_list = "registry"
                try:
                    registry_recipe(card, accepted.proof)
                    support = "ready"
                except PreservationError as error:
                    support = str(error)
                    # Missing lists and small Git blobs need a pinned Hub review.
                    if (
                        support == "complete_signed_file_map_required"
                        and not card.card.get("image")
                    ):
                        try:
                            # Declared companions must be in this one repository.
                            hub_listing_files(card)
                            support, file_list = "ready", "huggingface"
                        except PreservationError as companion:
                            support = str(companion)
                row: dict[str, JsonValue] = {
                    "card_id": card.card_id,
                    "name": card.artifact.repository.rsplit("/", 1)[-1].replace(
                        "-", " "
                    ),
                    "selection": card.alias,
                    "file_label": (
                        card.artifact.selected_file.rsplit("/", 1)[-1][:240]
                        if card.artifact.selected_file
                        else None
                    ),
                    "publisher": card.artifact.repository.split("/", 1)[0],
                    "download_support": support,
                    "file_list": file_list,
                    "details": details,
                    "format": card.artifact.format,
                    "quantization": card.artifact.quantization,
                    "size_bytes": sum(file.size_bytes for file in selected.values())
                    if selected is not None
                    else bundle.download_size
                    if bundle
                    else _storage_size(card.card),
                    "workloads": details.get("workloads", []),
                    "complete_file_map": bool(bundle)
                    and all(
                        file.object_id is not None
                        and file.object_id.startswith("sha256:")
                        for file in bundle.files
                    )
                    if bundle
                    else False,
                }
                claims = metadata.get("capability_claims") if metadata else None
                items.append(
                    _Listing(card, details, search_words(details), claims, row)
                )
            self._listings = _Listings(accepted, licences, tuple(items))
            return self._listings

    def search(
        self,
        query: str = "",
        offset: int = 0,
        purpose: str = "",
        ready_only: bool = False,
    ) -> dict[str, JsonValue]:
        """Search accepted local data only; queries never go to suppliers."""
        try:
            prepared = self._prepared()
        except FileNotFoundError:
            return {"catalog_id": None, "results": [], "total": 0, "next_offset": None}
        raw, proof = prepared.accepted.raw, prepared.accepted.proof
        rows: list[dict[str, JsonValue]] = []
        terms = query.casefold().split()
        for item in prepared.items:
            if purpose and purpose not in cast(
                list[str], item.details.get("purposes", [])
            ):
                continue
            match_fields: dict[str, JsonValue] = {}
            if terms:
                match = registry_match(
                    terms, item.card, item.details, item.words, item.claims
                )
                if match is None:
                    continue
                match_fields["search_match"] = match[0]
                if match[1]:
                    match_fields["matched_component"] = match[1]
            rows.append({**match_fields, **item.row})
        browsing = not terms and not purpose
        rows.sort(
            key=lambda row: (
                MATCH_ORDER.index(str(row["search_match"])) if terms else 0,
                result_order(row, browsing=browsing),
            )
        )
        matching_total = len(rows)
        ready_total = sum(row["download_support"] == "ready" for row in rows)
        if ready_only:
            rows = [row for row in rows if row["download_support"] == "ready"]
        page: list[dict[str, JsonValue]] = []
        page_bytes = 0
        for row in rows[offset : offset + 24]:
            size = len(json.dumps(row, separators=(",", ":"))) + 1
            if page_bytes + size > 58_000:
                break
            # Callers own their results; the prepared listing stays unchanged.
            page.append(copy.deepcopy(row))
            page_bytes += size
        _include_quantizations(page, rows[offset + len(page) :], 58_000 - page_bytes)
        if not page and rows[offset:]:
            raise PreservationError("metadata_preview_too_large")
        return {
            "catalog_id": digest(raw),
            "results": cast(list[JsonValue], page),
            "total": len(rows),
            "matching_total": matching_total,
            "ready_total": ready_total,
            "next_offset": offset + len(page)
            if offset + len(page) < len(rows)
            else None,
            "source": "Foxlight public registry",
            "anchor_sha256": proof.anchor_sha256,
            "freshness": "saved",
            "note": "Saved signed metadata. Download review checks freshness.",
        }


def _storage_size(card: dict[str, JsonValue]) -> int | None:
    """A legacy card's declared size, when it states one."""
    storage = card.get("storage_size")
    size = storage.get("in_bytes") if isinstance(storage, dict) else None
    return size if type(size) is int and size > 0 else None
