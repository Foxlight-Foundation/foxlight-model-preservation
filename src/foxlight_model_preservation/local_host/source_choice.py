"""A first-browse decision for new Libraries. Individual settings always win."""

from __future__ import annotations

from .. import safefs
from ..models import PreservationError
from ..signing import strict_json
from ..storage import atomic_bytes, read_metadata

_FILE = "browse-sources-v1.json"
_CHOICES = {
    "openface-source.json",
    "openface-swarm.json",
    "openface-tracker.json",
    "pirate-face-search.json",
    "pirate-face-swarm.json",
    "pirate-face-tracker.json",
    "sovereign-swarm.json",
}


def _read(root: int) -> object:
    try:
        return strict_json(read_metadata(root, _FILE))
    except (OSError, PreservationError, ValueError):
        return None


def _untouched(root: int) -> bool:
    for name in _CHOICES | {"hub-search.json"}:
        try:
            safefs.stat_at(root, name)
        except FileNotFoundError:
            continue
        except OSError:
            return False
        return False
    return True


def initialize(root: int) -> None:
    """Only a brand-new journal without prior source choices gets this offer."""
    if _untouched(root):
        try:
            safefs.stat_at(root, _FILE)
        except FileNotFoundError:
            atomic_bytes(root, _FILE, b'{"choice":"pending"}')


def pending(root: int) -> bool:
    """Hide the offer after any individual decision, including a refusal."""
    return _read(root) == {"choice": "pending"} and _untouched(root)


def choose(root: int, choice: object) -> None:
    """Record all disclosed receive choices together without granting publication."""
    if choice not in ("all", "custom") or not pending(root):
        raise PreservationError("invalid_control")
    atomic_bytes(
        root, _FILE, b'{"choice":"all"}' if choice == "all" else b'{"choice":"custom"}'
    )


def included(root: int, name: str) -> bool:
    """Apply a recorded all-sources decision only for a missing individual setting."""
    return name in _CHOICES and _read(root) == {"choice": "all"}
