"""Rank model identities before descriptions and bundled companions in Find."""

from __future__ import annotations

from collections.abc import Iterable

from pydantic import JsonValue

from .cards import ModelCardEnvelope

# Shared with the UI so independently paged providers can be interleaved.
MATCH_ORDER = ("exact", "prefix", "contains", "family", "details", "component")


def _matches(terms: list[str], text: str) -> bool:
    folded = text.casefold()
    return all(term in folded for term in terms)


def _name_match(terms: list[str], repository: str) -> str | None:
    name = repository.rsplit("/", 1)[-1].casefold()
    query = " ".join(terms)
    if query in (name, repository.casefold()):
        return "exact"
    if name.startswith(query):
        return "prefix"
    if _matches(terms, name):
        return "contains"
    return None


def _words(values: Iterable[JsonValue]) -> str:
    return " ".join(
        item
        for value in values
        for item in (value if isinstance(value, list) else [value])
        if isinstance(item, str)
    )


def _object(value: JsonValue) -> dict[str, JsonValue]:
    return value if isinstance(value, dict) else {}


def _items(value: JsonValue) -> Iterable[dict[str, JsonValue]]:
    if isinstance(value, list):
        for item in value:
            if isinstance(item, dict):
                yield item


def _file_names(files: JsonValue) -> str:
    return _words(item.get("path") for item in _items(files))


def _components(
    card: ModelCardEnvelope, claims: JsonValue
) -> Iterable[tuple[str, str]]:
    body = card.card
    for part in _items(_object(body.get("image")).get("components")):
        role = part.get("role")
        label = role.replace("_", " ") if isinstance(role, str) else "component"
        yield (
            label,
            _words(
                [
                    part.get("repository"),
                    part.get("entry_file"),
                    _file_names(part.get("files")),
                ]
            ),
        )
    native = _object(_object(body.get("music")).get("native"))
    for key in ("text_encoder", "autoencoder"):
        part = _object(native.get(key))
        if part:
            bundle = _object(part.get("artifact_bundle"))
            yield (
                key.replace("_", " "),
                _words([part.get("repo"), _file_names(bundle.get("files"))]),
            )
    for part in _items(_object(body.get("video")).get("companions")):
        yield (
            "video component",
            _words([part.get("repo"), part.get("name"), part.get("path")]),
        )
    vision = _object(body.get("vision"))
    if vision:
        yield (
            "vision component",
            _words(
                [
                    vision.get("processor_repo"),
                    vision.get("weights_repo"),
                    vision.get("projector_file"),
                ]
            ),
        )
    # Only the named model components of a claim are relevant. Its reviewer,
    # evidence, prompt and other administrative fields are never search terms.
    for claim in _items(claims):
        details = _object(claim.get("details"))
        backbone = _words(
            [details.get("text_backbone"), details.get("decoder_model_type")]
        )
        if backbone:
            yield "text backbone", backbone


def registry_match(
    terms: list[str],
    card: ModelCardEnvelope,
    details: dict[str, JsonValue],
    purpose_words: str,
    claims: JsonValue = None,
) -> tuple[str, str | None] | None:
    """Search only model-facing fields. Never index the review or raw signed record."""
    artifact = card.artifact
    direct = _name_match(terms, artifact.repository)
    if direct:
        return direct, None
    identity = _words(
        [
            artifact.repository,
            card.alias,
            card.card.get("family"),
            details.get("base_model"),
        ]
    )
    if _matches(terms, identity):
        return "family", None
    # A companion filename can also occur in the main bundle or description.
    # Identify that relationship before treating it as a generic metadata hit.
    fields = _words(
        [
            identity,
            artifact.format,
            artifact.quantization,
            purpose_words,
            *(
                details.get(key)
                for key in (
                    "purposes",
                    "workloads",
                    "capabilities",
                    "languages",
                    "license",
                    "input_modalities",
                    "output_modalities",
                )
            ),
        ]
    )
    if _matches(terms, fields):
        return "details", None
    for role, component in _components(card, claims):
        if _matches(terms, f"{fields} {role} {component}"):
            return "component", role[:64]
    files = " ".join(f.path for f in artifact.bundle.files) if artifact.bundle else ""
    text = _words([fields, details.get("description"), artifact.selected_file, files])
    return ("details", None) if _matches(terms, text) else None


def holding_match(terms: list[str], name: str, repository: str) -> str:
    """Classify a matching mirror listing without promoting its bundle description."""
    title = name.partition("(")[0].partition(" + ")[0].strip()
    direct = _name_match(terms, repository or title)
    if direct:
        return direct
    if _matches(terms, title):
        return "family"
    if _matches(terms, name) and title != name:
        return "component"
    return "details"
