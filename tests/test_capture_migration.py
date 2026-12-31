"""Offline reader-first rollout tests with synthetic, independently held keys."""

import json
import secrets

import pytest

from foxlight_model_preservation.key_custody import create_identity, rotate_identity
from foxlight_model_preservation.local_host.capture_migration import (
    migrate_capture,
    plan_capture,
)
from foxlight_model_preservation.models import PreservationError
from foxlight_model_preservation.pmf import verify_pmf
from foxlight_model_preservation.pmf_preservation import (
    export_preservation,
    import_preservation,
    publish_network_pmf,
)
from foxlight_model_preservation.storage import manifest_path, object_path


@pytest.fixture
def migration(tmp_path, capture):
    root = tmp_path / "custody"
    password = secrets.token_bytes(32)
    identity = create_identity(
        root, "capture", password, legacy_key=capture.key, legacy_trust=capture.trust
    )
    store = tmp_path / "copy"
    mid = import_preservation(
        capture.store, capture.identity, capture.trust, store, (capture.key,)
    ).output_identity
    return root, password, identity, store, mid


def test_reader_gate_and_repeat_migration_preserve_original(
    tmp_path, capture, migration
):
    root, password, identity, store, mid = migration
    path = store / manifest_path(mid)
    original = path.read_bytes()
    plan = plan_capture(store, mid, capture.trust, identity.trust)
    assert plan.status == "add_signature"
    assert path.read_bytes() == original
    args = (store, plan, capture.trust, root, password)
    with pytest.raises(PreservationError, match="readers"):
        migrate_capture(*args, expected_generation=identity.generation)
    assert path.read_bytes() == original
    target = migrate_capture(
        *args, expected_generation=identity.generation, readers_ready=True
    )
    dual = path.read_bytes()
    assert target == identity.trust and verify_pmf(store, mid, target) == verify_pmf(
        store, mid, capture.trust
    )
    assert len(json.loads(dual)["signatures"]) == 2
    new = plan_capture(store, mid, capture.trust, target)
    assert new.status == "already_signed"
    migrate_capture(
        store,
        new,
        capture.trust,
        root,
        password,
        expected_generation=identity.generation,
        readers_ready=True,
    )
    assert path.read_bytes() == dual
    out = tmp_path / "export"
    export_preservation(
        store,
        mid,
        target,
        out,
        source_trust=capture.trust,
        expected_source_manifest_id=capture.identity,
    )
    rel = manifest_path(capture.identity)
    assert (out / rel).read_bytes() == (capture.store / rel).read_bytes()


@pytest.mark.parametrize(
    "fault", ["rotated", "changed", "corrupt", "wrong-password", "publisher"]
)
def test_migration_never_replaces_a_changed_or_unverified_capture(
    tmp_path, capture, migration, fault
):
    root, password, identity, store, mid = migration
    path = store / manifest_path(mid)
    plan = plan_capture(store, mid, capture.trust, identity.trust)
    if fault == "rotated":
        rotate_identity(
            root, "capture", password, expected_generation=identity.generation
        )
    elif fault == "changed":
        path.write_bytes(path.read_bytes() + b"\n")
    elif fault == "corrupt":
        doc = verify_pmf(store, mid, capture.trust).documents[0]
        (store / object_path(doc.sha256)).write_bytes(b"damaged")
    elif fault == "wrong-password":
        password = secrets.token_bytes(32)
    else:
        identity = create_identity(root, "publisher", password)
    before = path.read_bytes()
    with pytest.raises(PreservationError):
        migrate_capture(
            store,
            plan,
            capture.trust,
            root,
            password,
            expected_generation=identity.generation,
            readers_ready=True,
        )
    assert path.read_bytes() == before


def test_migration_refuses_third_party_and_public_network_copies(
    tmp_path, capture, migration
):
    root, password, identity, store, mid = migration
    publisher = create_identity(root, "publisher", password)
    with pytest.raises(PreservationError, match="same owner"):
        plan_capture(store, mid, capture.trust, publisher.trust)
    network = tmp_path / "network"
    public_id = publish_network_pmf(
        capture.store, capture.identity, capture.trust, network, (capture.key,)
    )
    with pytest.raises(PreservationError, match="local preservation"):
        plan_capture(network, public_id, capture.trust, identity.trust)
