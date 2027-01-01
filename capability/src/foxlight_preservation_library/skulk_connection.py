"""Private desktop handoff. Installed and running never imply Library access."""

from __future__ import annotations

import contextlib
import secrets
import threading
import time
from pathlib import Path
from typing import Literal

from foxlight_model_preservation import safefs
from foxlight_model_preservation.local_host.library import Library
from foxlight_model_preservation.local_host.skulk_link import Label
from foxlight_model_preservation.models import Digest, PreservationError, Record
from foxlight_model_preservation.signing import (
    canonical_bytes,
    encode_record,
    strict_json,
)
from foxlight_model_preservation.storage import (
    atomic_bytes,
    directory,
    read_metadata,
    writer_lock,
)
from pydantic import JsonValue

GRANT = "library-access.json"
REQUEST = "request.json"
RESPONSE = "response.json"


class Offer(Record):
    """Bind the permission prompt to one installation and cluster."""

    installation: Digest
    cluster_id: Digest
    label: Label


class _Grant(Record):
    connection: Offer
    generation: Digest
    home: str
    owner: Digest


class _Reply(Record):
    version: Literal["sovereign.local.v1"]
    request_id: Digest
    connection: Offer
    message: dict[str, JsonValue]


class SkulkConnection:
    """Exchange bounded messages in a private directory for this OS account."""

    def __init__(self, home: Path, root: Path) -> None:
        self.home = home.absolute()
        self.root = root
        self._lock = threading.Lock()
        self._offer: Offer | None = None

    def _grant(self, root: int) -> _Grant | None:
        try:
            value = _Grant.model_validate_json(read_metadata(root, GRANT))
        except FileNotFoundError:
            return None
        return (
            value
            if value.home == str(self.home)
            and value.owner == Library(self.home).owner_id()
            else None
        )

    def connected(self) -> bool:
        """Read local permission only, without probing Skulk or starting it."""
        try:
            with directory(self.root) as root:
                return safefs.private(root) and self._grant(root) is not None
        except (ValueError, OSError):
            return False

    def offer(self) -> dict[str, JsonValue] | None:
        """Return the live target to display without exposing a path or credential."""
        value = self._offer
        if not value:
            return None
        return {
            "installation": value.installation,
            "cluster_id": value.cluster_id,
            "label": value.label,
        }

    def permission(self, body: dict[str, JsonValue]) -> dict[str, JsonValue]:
        """Approve the last live offer or revoke during placement."""
        with directory(self.root, create=True) as root:
            if not safefs.private(root):
                raise PreservationError("skulk_disconnected")
            if set(body) == {"enabled"} and body["enabled"] is False:
                if self._grant(root) is not None:
                    safefs.unlink_at(root, GRANT)
                return {"enabled": False}
            if body.get("enabled") is not True or set(body) != {
                "enabled",
                "connection",
            }:
                raise PreservationError("invalid_control")
            offer = Offer.model_validate(body["connection"])
            if offer != self._offer:
                raise PreservationError("skulk_disconnected")
            self.exchange(
                canonical_bytes({"action": "hello", "version": "sovereign.skulk.v1"})
            )
            if offer != self._offer:
                raise PreservationError("skulk_disconnected")
            atomic_bytes(
                root,
                GRANT,
                encode_record(
                    _Grant(
                        connection=offer,
                        home=str(self.home),
                        generation=secrets.token_hex(32),
                        owner=Library(self.home).owner_id(),
                    )
                ),
            )
            return {"enabled": True}

    def exchange(self, payload: bytes) -> bytes:
        """Send a fresh request. Timeouts and lost replies never resubmit a start."""
        message = strict_json(payload, maximum_bytes=4096)
        if not isinstance(message, dict):
            raise PreservationError("invalid_control")
        hello = message.get("action") == "hello"
        with self._lock, directory(self.root, create=True) as root:
            if not safefs.private(root):
                raise PreservationError("skulk_disconnected")
            with writer_lock(root):
                grant = self._grant(root)
                if not hello and grant is None:
                    raise PreservationError("skulk_disconnected")
                if hello:
                    self._offer = None
                request_id = secrets.token_hex(32)
                # Optional diagnostics can go unanswered on older Skulk hosts.
                quick = hello or message.get("action") == "diagnose"
                deadline = time.monotonic() + (2 if quick else 120)
                atomic_bytes(
                    root,
                    REQUEST,
                    canonical_bytes(
                        {
                            "version": "sovereign.local.v1",
                            "request_id": request_id,
                            "sent_at": int(time.time()),
                            "generation": grant.generation if grant else None,
                            "message": message,
                        }
                    ),
                )
                try:
                    while time.monotonic() < deadline:
                        try:
                            reply = _Reply.model_validate_json(
                                read_metadata(root, RESPONSE)
                            )
                        except FileNotFoundError:
                            reply = None
                        if reply is not None and reply.request_id == request_id:
                            if hello:
                                self._offer = reply.connection
                            if not hello or reply.message.get("state") == "connected":
                                if (
                                    grant is None
                                    or grant.connection != reply.connection
                                    or grant != self._grant(root)
                                ):
                                    raise PreservationError("skulk_disconnected")
                            return canonical_bytes(reply.message)
                        time.sleep(0.05)
                    raise PreservationError("skulk_disconnected")
                finally:
                    for name in (REQUEST, RESPONSE):
                        with contextlib.suppress(FileNotFoundError):
                            safefs.unlink_at(root, name)
