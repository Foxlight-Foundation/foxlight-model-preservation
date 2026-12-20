"""Sovereign's Library reviews, starts and stops sharing, entirely on loopback."""

import hashlib

import pytest
from test_local_backups import saved
from test_local_community import free_port, wait_for
from test_openface import REV, _encode, _example

from foxlight_model_preservation.local_host.owner import LocalOwner
from foxlight_model_preservation.models import PreservationError
from foxlight_model_preservation.openface import OpenFaceSelection
from foxlight_model_preservation.openface_find import DEFAULT_SOURCE
from foxlight_model_preservation.signing import canonical_bytes, digest
from foxlight_model_preservation.storage import pack


def cache(owner, partial=False):
    paths = ("model.bin", "other.json") if partial else ("model.bin",)
    model, info = _example(paths)
    info["name"] = "test--weights@" + REV[:12]
    if not partial:
        info["pieces"] = hashlib.sha1(b"\0", usedforsecurity=False).digest()
    model.update(
        repo_id="test/weights",
        created_at="2026-12-12T00:00:00Z",
        security={"status": "unknown", "has_pickle_files": False},
    )
    entry, metainfo = _encode(model, info)
    selection = OpenFaceSelection(
        repository=model["repo_id"],
        revision=REV,
        infohash_v1=model["infohash_v1"],
        infohash_v2=model["infohash_v2"],
    )
    key = digest(
        canonical_bytes(
            {"source": DEFAULT_SOURCE, "selection": selection.model_dump(mode="json")}
        )
    )
    owner.openface.cache.put(
        key,
        {"entry": entry, "torrent": metainfo},
        "2026-12-12T00:00:00Z",
        namespace=digest(DEFAULT_SOURCE.encode()),
    )
    return selection.key


def choices(owner):
    return owner.control("community-read", {})["openface_sharing"]["choices"]


def wait_for_mirror(owner, *, sharing=False):
    """Preserve the observed phases if the real controller misses its deadline."""
    phases = []

    def live():
        state = owner.control("community-read", {})
        offers = state["openface_sharing"]["choices"]
        phase = offers[0]["status"] if offers else None
        sample = phase, state["running"], state["last_error"]
        if not phases or phases[-1] != sample:
            phases.append(sample)
        return phase == "sharing" if sharing else state["running"]

    try:
        wait_for(live)
    except AssertionError as exc:
        ledger = owner.community.existing_ledger().read()
        offers = [(item.verified, item.error) for item in ledger.openface.values()]
        raise AssertionError(f"OpenFace startup {phases=}, {offers=}") from exc


def call(owner, action, body=None):
    return owner.control("community-openface-" + action, body or {})


def approval(owner, request):
    review = call(owner, "review", request)
    return {**request, "plan_id": review["plan_id"], "public_peers": True}


@pytest.fixture
def sharing(tmp_path, capture):
    pytest.importorskip("libtorrent")
    owner = LocalOwner(tmp_path / "owner")
    try:
        (capture.sources["weights"] / "model.bin").write_bytes(b"\0")
        capture.store = tmp_path / "one-byte"
        capture.identity = pack(
            capture.recipe, capture.sources, capture.store, (capture.key,)
        )
        saved(owner, tmp_path, capture)
        assert choices(owner) == []
        with pytest.raises(PreservationError, match="community_consent_required"):
            call(owner, "models")
        owner.control(
            "community-configure",
            {
                "enabled": True,
                "consent": True,
                "licenses": ["test-only"],
                "port": free_port(),
                "seed_pirate_face": False,
                "open_router_port": False,
                "announce_dht": False,
                "publish_nostr": False,
            },
        )
        wait_for_mirror(owner)
        models = call(owner, "models")["models"]
        assert {m["repository"] for m in models} == {"test/weights", "test/tokenizer"}
        yield owner, {"selection_id": cache(owner), "manifest": models[0]["manifest"]}
    finally:
        owner.close()


def test_real_mirror_review_run_and_independent_stop(sharing):
    owner, request = sharing
    ledger = owner.community.existing_ledger()
    before = ledger.read()
    review = call(owner, "review", request)
    assert review["files"] == [{"path": "model.bin", "size_bytes": 1}]
    assert review["held_files"] == review["archive_files"] == 1
    assert not before.native_policy.openface and choices(owner) == []
    decision = approval(owner, request)
    with pytest.raises(PreservationError, match="consent_required"):
        call(owner, "approve", {**decision, "public_peers": 1})
    result = call(owner, "approve", decision)
    wait_for_mirror(owner, sharing=True)
    after = ledger.read()
    assert after.native_policy.openface and not after.native_policy.pirate_face
    assert after.egress_daily == before.egress_daily
    assert after.restart.expires == before.restart.expires
    assert call(owner, "review", request)["already_shared"]
    owner.control("openface-cache-clear", {})
    assert call(owner, "files", result)["files"] == review["files"]
    assert call(owner, "stop", result) == {"withdrawn": True}
    with pytest.raises(PreservationError, match="sharing_unknown"):
        call(owner, "files", result)
    assert not choices(owner)
    assert ledger.read().models[request["manifest"]].state == "retained"
    assert owner.control("community-read", {})["running"]
    assert ledger.read().restart == after.restart
    cache(owner)
    with pytest.raises(PreservationError, match="plan_changed"):
        call(owner, "approve", decision)
    assert not choices(owner)


def test_partial_review_and_changed_permissions(sharing):
    owner, request = sharing
    partial = {**request, "selection_id": cache(owner, partial=True)}
    plan = call(owner, "review", partial)
    assert (plan["held_files"], plan["archive_files"]) == (1, 2)
    assert plan["files"] == [{"path": "model.bin", "size_bytes": 1}]
    decision = approval(owner, partial)
    owner.control("community-configure", {"daily_upload_bytes": 2**30})
    with pytest.raises(PreservationError, match="plan_changed"):
        call(owner, "approve", decision)
    assert not choices(owner)
    owner.control(
        "community-choose",
        {
            "copy_id": owner.read()["copies"][0]["copy_id"],
            "chosen": False,
            "withheld": True,
        },
    )
    with pytest.raises(PreservationError, match="copy_unavailable"):
        call(owner, "review", request)
    assert call(owner, "models")["models"] == []


def test_stop_all_and_renewal_do_not_replay_approval(sharing):
    owner, request = sharing
    call(owner, "approve", approval(owner, request))
    assert choices(owner)
    call(owner, "stop-all")
    assert not choices(owner)
    call(owner, "approve", approval(owner, request))
    owner.control("community-configure", {"enabled": False})
    assert not choices(owner)
    owner.control("community-configure", {"enabled": True, "consent": True})
    wait_for_mirror(owner)
    assert not choices(owner)


def test_stop_all_invalidates_open_reviews_and_source_is_pinned(sharing):
    owner, request = sharing
    decision = approval(owner, request)
    call(owner, "stop-all")
    with pytest.raises(PreservationError, match="plan_changed"):
        call(owner, "approve", decision)
    assert choices(owner) == []
    with pytest.raises(PreservationError, match="source_changed"):
        owner.control(
            "openface-search",
            {
                "query": "test/weights",
                "request_id": "stale",
                "expected_source": "https://other.example",
            },
        )
    assert owner.control("community-read", {})["running"]


def test_openface_restart_rechecks_live_offer_then_stop_survives_restart(sharing):
    owner, request = sharing
    result = call(owner, "approve", approval(owner, request))
    wait_for_mirror(owner, sharing=True)
    owner.close()
    reopened = LocalOwner(owner.home)
    try:
        wait_for_mirror(reopened, sharing=True)
        call(reopened, "stop", result)
    finally:
        reopened.close()
    reopened = LocalOwner(owner.home)
    try:
        wait_for_mirror(reopened)
        assert not choices(reopened)
    finally:
        reopened.close()
