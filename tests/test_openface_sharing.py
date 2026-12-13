"""Independent OpenFace approval, exact owned bytes and unchanged legacy grants."""

import socket
import sys
from dataclasses import replace

import pytest
from openface_sharing_lab import held_copy
from test_openface import REPO, REV, _encode, _example

from foxlight_model_preservation.mirror_native import configure
from foxlight_model_preservation.mirror_state import (
    encode_state,
    grant_restart,
    policy_id,
    restart_allowed,
)
from foxlight_model_preservation.models import PreservationError
from foxlight_model_preservation.openface import OpenFaceSelection
from foxlight_model_preservation.openface_sharing import (
    approve,
    prepare,
    read_mapping,
    withdraw,
)
from foxlight_model_preservation.signing import strict_json


@pytest.fixture
def selection(tmp_path):
    model, info = _example()
    model.update(
        created_at="2026-12-12T00:00:00Z",
        security={"status": "unknown", "has_pickle_files": False},
    )
    entry, metainfo = _encode(model, info)
    selected = OpenFaceSelection(
        repository=REPO,
        revision=REV,
        infohash_v1=model["infohash_v1"],
        infohash_v2=model["infohash_v2"],
    )
    ledger, identity = held_copy(
        tmp_path,
        {"config.json": b"\x00", "tokenizer.json": b"\x01"},
        repository=REPO,
        revision=REV,
    )
    return ledger, identity, selected, entry, metainfo


def review(parts):
    ledger, identity, selected, entry, metainfo = parts
    return prepare(
        ledger,
        identity,
        selected,
        entry=entry,
        metainfo=metainfo,
        source="https://catalog.example",
    )


def native_without_peer(ledger):
    # Configuring an inactive native area is offline and needs no optional engine.
    configure(ledger)
    ledger.update(
        lambda state: state.model_copy(
            update={
                "native_policy": state.native_policy.model_copy(
                    update={"openface": True}
                ),
                "restart": None,
            }
        )
    )


def test_review_is_offline_and_never_widens_a_legacy_choice(selection, monkeypatch):
    ledger, *_ = selection
    before = encode_state(ledger.read())
    monkeypatch.setattr(socket.socket, "connect", lambda *_a: pytest.fail("network"))
    plan = review(selection)
    assert plan.view()["held_files"] == 2
    assert plan.view()["piece_check_required"]
    assert not plan.view()["network_started"]
    assert encode_state(ledger.read()) == before
    with pytest.raises(PreservationError, match="consent_required"):
        approve(ledger, plan)
    with pytest.raises(PreservationError, match="not_enabled"):
        approve(ledger, plan, acknowledge_public_peers=True)


def test_old_wire_identity_survives_unused_openface_fields(selection):
    ledger, *_ = selection
    old = encode_state(ledger.read())
    value = strict_json(old)
    assert "openface" not in value
    assert encode_state(type(ledger.read()).model_validate_json(old)) == old
    native_without_peer(ledger)
    assert ledger.read().schema_version == "foxlight.mirror-state.v9"


def test_exact_approval_clears_restart_and_withdrawal_only_narrows(selection):
    ledger, *_ = selection
    native_without_peer(ledger)
    grant_restart(ledger, ledger.read().clock_floor + 3600)
    plan = review(selection)
    approve(ledger, plan, acknowledge_public_peers=True)
    assert not restart_allowed(ledger.read())
    grant_restart(ledger, ledger.read().clock_floor + 3600)
    before = policy_id(ledger.read())
    key = plan.share.key
    assert (
        read_mapping(ledger, ledger.read().openface[key]).infohash
        == plan.share.selection.infohash_v1
    )
    withdraw(ledger, key)
    assert policy_id(ledger.read()) == before
    assert restart_allowed(ledger.read())
    assert not ledger.read().openface[key].enabled
    approve(ledger, review(selection), acknowledge_public_peers=True)
    assert not restart_allowed(ledger.read())


def test_tampered_or_stale_plan_refuses(selection):
    ledger, *_ = selection
    native_without_peer(ledger)
    plan = review(selection)
    with pytest.raises(PreservationError):
        approve(
            ledger,
            replace(plan, entry=plan.entry + b"x"),
            acknowledge_public_peers=True,
        )
    ledger.update(lambda state: state.model_copy(update={"egress_daily": 100000}))
    with pytest.raises(PreservationError, match="plan_changed"):
        approve(ledger, plan, acknowledge_public_peers=True)


@pytest.mark.parametrize("change", ["revision", "hash", "partial"])
def test_only_exact_owned_files_map(selection, tmp_path, change):
    _ledger, _identity, selected, entry, meta = selection
    contents = {"config.json": b"\x00"}
    if change == "hash":
        contents["config.json"] = b"x"
    ledger, identity = held_copy(
        tmp_path / "other",
        contents,
        repository=REPO,
        revision="b" * 40 if change == "revision" else REV,
    )
    if change == "partial":
        plan = prepare(
            ledger,
            identity,
            selected,
            entry=entry,
            metainfo=meta,
            source="https://catalog.example",
        )
        assert plan.share.objects[0] is not None and plan.share.objects[1] is None
        assert not plan.view()["complete"]
    else:
        with pytest.raises(PreservationError, match="differs"):
            prepare(
                ledger,
                identity,
                selected,
                entry=entry,
                metainfo=meta,
                source="https://catalog.example",
            )


def test_retained_original_corruption_refuses(selection):
    ledger, *_ = selection
    native_without_peer(ledger)
    plan = review(selection)
    approve(ledger, plan, acknowledge_public_peers=True)
    target = ledger.path / "scratch/native/openface" / (plan.share.key + ".entry")
    target.write_bytes(b"{}")
    with pytest.raises(PreservationError, match="metadata_differs"):
        read_mapping(ledger, ledger.read().openface[plan.share.key])


def test_approval_rechecks_authority_after_metadata_writes(selection, monkeypatch):
    import foxlight_model_preservation.openface_sharing as sharing

    ledger, *_ = selection
    native_without_peer(ledger)
    plan = review(selection)
    original = sharing.atomic_bytes

    def change_policy(*args):
        original(*args)
        ledger.update(
            lambda state: state.model_copy(
                update={"egress_daily": state.egress_daily - 1}
            )
        )

    monkeypatch.setattr(sharing, "atomic_bytes", change_policy)
    with pytest.raises(PreservationError, match="plan_changed"):
        approve(ledger, plan, acknowledge_public_peers=True)
    assert not ledger.read().openface


def test_cli_requires_reviewed_plan_before_approval(
    selection, tmp_path, monkeypatch, capsys
):
    from foxlight_model_preservation.cli import main

    ledger, identity, selected, entry, meta = selection
    native_without_peer(ledger)
    for name, data in (
        ("selection", selected.model_dump_json().encode()),
        ("entry", entry),
        ("torrent", meta),
    ):
        (tmp_path / name).write_bytes(data)
    args = [
        "model-preserve",
        "mirror",
        "openface-share",
        "--dir",
        str(ledger.path),
        "--manifest",
        identity,
        "--selection",
        str(tmp_path / "selection"),
        "--entry",
        str(tmp_path / "entry"),
        "--metainfo",
        str(tmp_path / "torrent"),
        "--source",
        "https://catalog.example",
    ]
    monkeypatch.setattr(sys, "argv", args)
    assert main() == 0
    receipt = strict_json(capsys.readouterr().out.encode())
    assert not ledger.read().openface
    monkeypatch.setattr(sys, "argv", args + ["--confirm-public-peers"])
    assert main() != 0
    capsys.readouterr()
    monkeypatch.setattr(
        sys,
        "argv",
        args
        + [
            "--confirm-public-peers",
            "--expected-plan",
            receipt["plan_id"],
            "--expected-policy",
            receipt["policy_id"],
        ],
    )
    assert main() == 0
    assert ledger.read().openface[receipt["binding_id"]].enabled
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "model-preserve",
            "mirror",
            "openface-withdraw",
            "--dir",
            str(ledger.path),
            "--binding",
            receipt["binding_id"],
        ],
    )
    assert main() == 0
    assert not ledger.read().openface[receipt["binding_id"]].enabled


@pytest.mark.parametrize("limit", ["records", "bytes"])
def test_metadata_is_finite_and_refusal_adds_no_authority(
    selection, monkeypatch, limit
):
    import foxlight_model_preservation.openface_sharing as sharing

    ledger, identity, selected, entry, meta = selection
    native_without_peer(ledger)
    if limit == "records":
        approve(ledger, review(selection), acknowledge_public_peers=True)
        monkeypatch.setattr(sharing, "MAX_RECORDS", 1)
    else:
        monkeypatch.setattr(sharing, "MAX_BYTES", 1)
    before = encode_state(ledger.read())
    plan = prepare(
        ledger,
        identity,
        selected,
        entry=entry,
        metainfo=meta,
        source="https://other.example",
    )
    with pytest.raises(PreservationError, match="metadata_limit"):
        approve(ledger, plan, acknowledge_public_peers=True)
    assert encode_state(ledger.read()) == before


def test_old_state_profile_refuses_openface_authority(selection):
    import json

    ledger, *_ = selection
    native_without_peer(ledger)
    state = ledger.read()
    value = state.model_dump(mode="json")
    value["schema_version"] = "foxlight.mirror-state.v8"
    with pytest.raises(ValueError, match="requires state v9"):
        type(state).model_validate_json(json.dumps(value))


@pytest.mark.parametrize("during_write", [False, True])
def test_withdrawal_invalidates_a_preceding_review_without_invalidating_other_grants(
    selection, monkeypatch, during_write
):
    import foxlight_model_preservation.openface_sharing as sharing

    ledger, *_ = selection
    native_without_peer(ledger)
    approve(ledger, review(selection), acknowledge_public_peers=True)
    grant_restart(ledger, ledger.read().clock_floor + 3600)
    stale = review(selection)
    before = policy_id(ledger.read())
    original = sharing.atomic_bytes
    withdrawn = False

    def withdraw_during_write(*args):
        nonlocal withdrawn
        original(*args)
        if not withdrawn:
            withdraw(ledger, stale.share.key)
            withdrawn = True

    if during_write:
        monkeypatch.setattr(sharing, "atomic_bytes", withdraw_during_write)
    else:
        withdraw(ledger, stale.share.key)
    with pytest.raises(PreservationError, match="plan_changed"):
        approve(ledger, stale, acknowledge_public_peers=True)
    assert not ledger.read().openface[stale.share.key].enabled
    assert policy_id(ledger.read()) == before and restart_allowed(ledger.read())
    assert review(selection).review_id != stale.review_id
    monkeypatch.setattr(sharing, "atomic_bytes", original)
    approve(ledger, review(selection), acknowledge_public_peers=True)
    assert ledger.read().openface[stale.share.key].generation == 3
    assert not restart_allowed(ledger.read())
    with pytest.raises(PreservationError, match="plan_changed"):
        approve(ledger, stale, acknowledge_public_peers=True)
