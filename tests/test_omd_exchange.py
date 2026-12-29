"""RFC-001 lab only. No public routers, registry or default seeds."""

from __future__ import annotations

import base64
import shutil
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from conftest import Capture
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from foxlight_model_preservation.models import TrustProfile
from foxlight_model_preservation.seed import SeedServer
from foxlight_model_preservation.signing import (
    authenticated_encoding,
    canonical_bytes,
    digest,
    load_trust,
    public_record,
    strict_json,
    verify_manifest,
    verify_payload,
)
from foxlight_model_preservation.storage import (
    manifest_path,
    object_path,
    pack,
    restore,
    verify_store,
)
from foxlight_model_preservation.transfer import (
    SourcesExhausted,
    TransferPolicy,
    fetch,
    inspect_envelope,
    response,
)

LAB = TransferPolicy(allow_http=True, allow_private=True, timeout=3)
HEAD_TYPE = "application/vnd.open-model-discovery.catalog-head.v1+json"
POLICY = digest(b"omd.model-summary.v1")


def _document(base: str, relative: str) -> bytes:
    # All documents in this synthetic one-record lab fit in 16 KiB.
    assert urlsplit(base).hostname == "127.0.0.1"
    with response(base, relative, LAB) as stream:
        data = stream.read(16385)
        assert len(data) <= 16384
        return data


@contextmanager
def _serve(server: HTTPServer) -> Iterator[str]:
    with server:
        thread = threading.Thread(target=server.serve_forever, args=(0.05,))
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join(5)


def _introducer(*bases: str) -> HTTPServer:
    # No model bytes, catalog keys or trust profile reach the contact.
    class Contact(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            """Supply only untrusted address hints."""
            if self.path != "/peers.json":
                self.send_error(404)
                return
            data = canonical_bytes(
                {"schema_version": "omd.peers.v1", "bases": list(bases)}
            )
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return HTTPServer(("127.0.0.1", 0), Contact)


def _publish(store: Path, mid: str, trust: TrustProfile) -> SeedServer:
    # A new catalog publisher has no access to the capture signing key.
    key = Ed25519PrivateKey.generate()
    signer = public_record(key)
    envelope = (store / manifest_path(mid)).read_bytes()
    row = {
        "schema_version": "omd.model-summary.v1",
        "name": verify_store(store, mid, trust).name,
        "manifest_id": mid,
        "manifest_evidence_id": digest(canonical_bytes(strict_json(envelope))),
    }
    chunk = canonical_bytes(row) + b"\n"
    chunk_hash = digest(chunk)
    descriptor = {
        "id": digest(mid.encode("ascii"))[:2],
        "sha256": chunk_hash,
        "size_bytes": len(chunk),
        "record_count": 1,
    }
    now = int(time.time())
    payload = canonical_bytes(
        {
            "schema_version": "omd.catalog-head.v1",
            "publisher_key_id": signer.key_id,
            "publisher_public_key": signer.public_key,
            "issued_at": now,
            "expires_at": now + 3600,
            "seq": 1,
            "projection_policy_id": POLICY,
            "chunks": [descriptor],
            "record_count": 1,
            "bucket_urls": [],
            "deltas": [],
        }
    )
    signature = key.sign(authenticated_encoding(HEAD_TYPE, payload))
    head = canonical_bytes(
        {
            "payloadType": HEAD_TYPE,
            "payload": base64.b64encode(payload).decode(),
            "signatures": [
                {"keyid": signer.key_id, "sig": base64.b64encode(signature).decode()}
            ],
        }
    )
    (store / "head").write_bytes(head)
    (store / "chunk").write_bytes(chunk)
    server = SeedServer(("127.0.0.1", 0), store, (mid,), trust)
    server.documents = {
        "/catalog/head.json": store / "head",
        f"/catalog/chunks/{chunk_hash}.jsonl": store / "chunk",
    }
    return server


def _read_one(base: str) -> tuple[dict, str]:
    # Only for the single-row fixture. Self-signature checks catalog continuity.
    raw = _document(base, "catalog/head.json")
    envelope = strict_json(raw)
    payload = base64.b64decode(envelope["payload"], validate=True)
    head = strict_json(payload)
    publisher = load_trust(
        canonical_bytes(
            {
                "schema_version": "foxlight.model-preservation.trust.v1",
                "keys": [
                    {
                        "key_id": head["publisher_key_id"],
                        "public_key": head["publisher_public_key"],
                    }
                ],
                "as_of": "lab",
                "threshold": 1,
            }
        )
    )
    verify_payload(raw, publisher, digest(payload), HEAD_TYPE)
    assert head["schema_version"] == "omd.catalog-head.v1"
    assert head["issued_at"] <= int(time.time()) < head["expires_at"]
    assert head["projection_policy_id"] == POLICY
    (descriptor,) = head["chunks"]
    assert head["record_count"] == descriptor["record_count"] == 1
    chunk = _document(base, f"catalog/chunks/{descriptor['sha256']}.jsonl")
    assert len(chunk) == descriptor["size_bytes"]
    assert digest(chunk) == descriptor["sha256"]
    row = strict_json(chunk)
    assert canonical_bytes(row) + b"\n" == chunk
    assert row["schema_version"] == "omd.model-summary.v1"
    assert digest(row["manifest_id"].encode("ascii"))[:2] == descriptor["id"]
    return row, head["publisher_key_id"]


def _find(contacts: tuple[str, ...], query: str) -> list[tuple[str, dict, str]]:
    # No trust, publisher, model ID or object location supplied by the caller.
    catalog = []
    for contact in contacts:
        hints = strict_json(_document(contact, "peers.json"))
        assert hints["schema_version"] == "omd.peers.v1"
        for base in hints["bases"]:
            row, publisher = _read_one(base)
            catalog.append((base, row, publisher))
    return [
        entry for entry in catalog if query.casefold() in entry[1]["name"].casefold()
    ]


def _receive(
    contact: str, query: str, owner: TrustProfile, dest: Path
) -> tuple[str, str]:
    ((base, row, publisher),) = _find((contact,), query)
    return _restore(base, row, owner, dest), publisher


def _restore(base: str, row: dict, owner: TrustProfile, dest: Path) -> str:
    mid = row["manifest_id"]
    envelope = inspect_envelope(mid, owner, (base,), LAB)
    assert digest(canonical_bytes(strict_json(envelope))) == row["manifest_evidence_id"]
    assert verify_manifest(envelope, owner, mid).name == row["name"]
    fetch(mid, owner, (base,), dest, LAB, envelope=envelope)
    restore(dest, mid, owner, dest.parent / "restored")
    return mid


def test_new_reader_recovers_after_either_publisher_disappears(
    tmp_path: Path, capture: Capture
) -> None:
    """Alternate isolated contact and publisher pairs with cold client state."""
    replicas = [tmp_path / name for name in ("a", "b")]
    for store in replicas:
        shutil.copytree(capture.store, store)
    shutil.rmtree(capture.store)
    publishers = set()
    for store in replicas:
        # Only this route runs. No listener or cache survives between runs.
        server = _publish(store, capture.identity, capture.trust)
        with _serve(server) as base:
            with _serve(_introducer(base)) as address:
                dest = tmp_path / ("client-" + store.name)
                mid, key = _receive(address, "FIXTURE", capture.trust, dest / "store")
                assert mid == capture.identity
                publishers.add(key)
                for member in ("weights", "tokenizer"):
                    restored = dest / "restored" / "members" / member
                    for name in ("model.bin", "LICENSE"):
                        expected = capture.sources[member] / name
                        assert (restored / name).read_bytes() == expected.read_bytes()

                # The signed record stays discoverable after an object is lost.
                data = (capture.sources["tokenizer"] / "model.bin").read_bytes()
                (store / object_path(digest(data))).unlink()
                with pytest.raises(SourcesExhausted):
                    _receive(
                        address, "fixture", capture.trust, dest / "empty" / "store"
                    )
                assert not (dest / "empty" / "restored").exists()
    assert len(publishers) == 2


def test_new_publication_survives_an_omitting_contact(
    tmp_path: Path, capture: Capture
) -> None:
    """After losing the source, introduce a new publisher and a new capture."""
    shutil.rmtree(capture.store)
    with _serve(_introducer()) as silent:
        key = Ed25519PrivateKey.generate()
        new_trust = capture.trust.model_copy(update={"keys": (public_record(key),)})
        recipe = capture.recipe.model_copy(update={"name": "later release"})
        store = tmp_path / "new"
        mid = pack(recipe, capture.sources, store, (key,))
        assert mid != capture.identity
        with (
            _serve(_publish(store, mid, new_trust)) as base,
            _serve(_introducer(base)) as other,
        ):
            assert _find((silent,), "later") == []
            ((source, row, _),) = _find((silent, other), "later")
            assert row["manifest_id"] == mid
            # Finding a previously unknown signer cannot automatically enroll it.
            with pytest.raises(SourcesExhausted):
                _restore(source, row, capture.trust, tmp_path / "rejected" / "store")
            assert not (tmp_path / "rejected" / "store").exists()
            assert (
                _restore(source, row, new_trust, tmp_path / "accepted" / "store") == mid
            )
