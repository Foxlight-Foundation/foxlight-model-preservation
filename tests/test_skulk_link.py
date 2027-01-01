"""A simulated, already authorized Skulk adapter. No network or real inference."""

import json
import plistlib
from contextlib import closing

import pytest
from test_phase2_bridge import _adopt_sample_copy

from foxlight_model_preservation import runtime_handoff
from foxlight_model_preservation.archives import verify_archive
from foxlight_model_preservation.local_host import skulk_link
from foxlight_model_preservation.local_host.owner import LocalOwner
from foxlight_model_preservation.models import PreservationError
from foxlight_model_preservation.signing import digest
from foxlight_model_preservation.storage import manifest_path, object_path


class Host:
    """Only the registered inventory identity can be reviewed or started."""

    cluster = "a" * 64
    card = "b" * 64
    instance = "c" * 64
    version = skulk_link.VERSION
    connected = True
    state = "available"
    mutation = None
    failed = False
    diagnosis = "unsupported_projector"

    def __init__(self):
        self.calls = []
        self.registered = None

    def __call__(self, payload):
        request = json.loads(payload)
        assert request.pop("version") == skulk_link.VERSION
        action = request.pop("action")
        self.calls.append(action)
        reply = {"version": self.version}
        if action == "hello":
            assert not request
            if not self.connected:
                return json.dumps(dict(reply, state="running")).encode()
            return json.dumps(
                dict(reply, state="connected", cluster_id=self.cluster, label="Studio")
            ).encode()
        target = dict(
            cluster_id=self.cluster, card_id=self.card, selection=self.registered
        )
        if action == "diagnose":
            assert self.state == "failed"
            assert request["target"] == target
            assert request["instance_id"] == self.instance
            if self.diagnosis == "old":
                raise TimeoutError
            request.update(
                self.diagnosis
                if isinstance(self.diagnosis, dict)
                else {"reason": self.diagnosis}
            )
            return json.dumps(dict(reply, action=action, **request)).encode()
        if action == "inspect":
            assert request["selection"] == self.registered
            assert request["cluster_id"] == self.cluster
        else:
            assert action in ("place", "approve", "observe")
            assert request["target"] == target
            if action in ("place", "approve"):
                assert self.state == (
                    "approval_required" if action == "approve" else "available"
                )
                self.state = "starting"
            else:
                self.state = "failed" if self.failed else "ready"
        reply.update(
            state=self.state, target=target, operation_id=request["operation_id"]
        )
        if self.state in ("starting", "ready", "failed"):
            reply["instance_id"] = self.instance
        if self.mutation:
            self.mutation(reply)
        return json.dumps(reply).encode()


@pytest.fixture
def connected(tmp_path):
    host = Host()
    with closing(LocalOwner(tmp_path / "owner", skulk_transport=host)) as owner:
        copy_id, manifest_id, store = _adopt_sample_copy(owner, tmp_path)
        before = owner.read()["copies"]
        page = owner.skulk_inventory()
        assert not host.calls
        assert page.version == skulk_link.VERSION and page.next_offset is None
        assert owner.read()["copies"] == before
        assert str(tmp_path) not in page.model_dump_json()
        assert not any(
            key in page.model_dump_json()
            for key in ("trust", "gguf", "LICENSE", "Intake")
        )
        (item,) = page.items
        assert item.selection.copy_id == copy_id
        assert item.selection.manifest_id == manifest_id
        host.registered = item.selection.model_dump()
        inspect = dict(
            action="inspect",
            cluster_id=host.cluster,
            copy_id=copy_id,
            manifest_id=manifest_id,
        )
        yield owner, host, inspect, store


def test_owner_approval_cannot_be_implied_by_place_or_observe(connected):
    owner, host, inspect, _ = connected
    host.state = "approval_required"
    review = owner.control("skulk", inspect)
    assert review["state"] == "approval_required"
    op = review["operation_id"]

    def command(action):
        return owner.control("skulk", dict(action=action, operation_id=op))["state"]

    assert command("place") == command("observe") == "approval_required"
    assert not set(host.calls).intersection({"place", "observe", "approve"})
    assert command("approve") == command("approve") == "starting"
    assert command("observe") == "ready"
    assert host.calls.count("approve") == 1


def test_explicit_launch_is_verified_and_repeat_safe(connected):
    owner, host, inspect, _ = connected
    session = owner.control("runtimes-detect", {})["skulk"]
    assert session == dict(state="connected", cluster_id=host.cluster, label="Studio")
    assert host.calls == ["hello"]
    result = owner.control("skulk", inspect)
    assert result["state"] == "available" and "place" not in host.calls
    op = result["operation_id"]
    place = dict(action="place", operation_id=op)
    observe = dict(action="observe", operation_id=op)
    assert owner.control("skulk", observe) == result
    assert (
        owner.control("skulk", {**place, "url": "http://example.invalid"})["state"]
        == "unavailable"
    )
    assert owner.control("skulk", place)["state"] == "starting"
    assert owner.control("skulk", place)["state"] == "starting"
    assert owner.control("skulk", observe)["state"] == "ready"
    assert owner.control("skulk", place)["state"] == "ready"
    assert owner.control("skulk", inspect)["state"] == "ready"
    assert host.calls.count("place") == 1


def test_no_adapter_or_running_only_never_exposes_a_copy(tmp_path, connected):
    owner, host, inspect, _ = connected
    host.connected = False
    assert owner.control("runtimes-detect", {})["skulk"] == {"state": "running"}
    assert owner.control("skulk", inspect)["state"] == "disconnected"
    assert set(host.calls) == {"hello"}
    host.connected = True
    host.version = "other"
    assert owner.control("runtimes-detect", {})["skulk"] is None
    with closing(LocalOwner(tmp_path / "other")) as offline:
        assert offline.control("runtimes-detect", {})["skulk"] is None
        assert offline.control("skulk", inspect)["state"] == "unavailable"
        with pytest.raises(PreservationError):
            offline.skulk_inventory(True)


@pytest.mark.parametrize("change", ["cluster", "bytes", "disk", "expired", "removed"])
def test_changes_before_place_refuse_submission(connected, monkeypatch, change):
    owner, host, inspect, store = connected
    review = owner.control("skulk", inspect)
    if change == "cluster":
        host.cluster = "9" * 64
    elif change == "bytes":
        payload = store / object_path(digest(b"GGUF-WEIGHT-BLOCK-" * 20_000))
        payload.write_bytes(b"x" * payload.stat().st_size)
    elif change == "disk":
        (store / manifest_path(inspect["manifest_id"])).unlink()
        assert owner.skulk_inventory().unavailable == 1
    elif change == "expired":
        clock = skulk_link.time.monotonic()
        monkeypatch.setattr(skulk_link.time, "monotonic", lambda: clock + 601)
    else:
        owner.control("copy-remove", dict(copy_id=inspect["copy_id"], confirmed=True))
    result = owner.control(
        "skulk", dict(action="place", operation_id=review["operation_id"])
    )
    assert result["state"] in ("unavailable", "expired", "disconnected")
    assert "place" not in host.calls


@pytest.mark.parametrize(
    "field",
    [
        "manifest_id",
        "layout_id",
        "copy_id",
        "cluster_id",
        "version",
        "operation_id",
        "extra",
        "ready",
    ],
)
def test_foreign_or_ambiguous_review_has_no_launch_control(connected, field):
    owner, host, inspect, _ = connected

    def mutate(reply):
        if field in host.registered:
            reply["target"]["selection"][field] = "d" * 64
        elif field == "cluster_id":
            reply["target"][field] = "d" * 64
        elif field == "ready":
            reply["state"] = "ready"
        else:
            reply[field] = "d" * 64

    host.mutation = mutate
    assert owner.control("skulk", inspect) == {"state": "unavailable"}
    assert "place" not in host.calls


def test_lost_response_never_replays_a_start(connected):
    owner, host, inspect, _ = connected
    result = owner.control("skulk", inspect)
    place = dict(action="place", operation_id=result["operation_id"])

    def drop(reply):
        raise TimeoutError

    host.mutation = drop
    assert owner.control("skulk", place)["state"] == "unavailable"
    assert owner.control("skulk", place)["state"] == "expired"
    assert host.calls.count("place") == 1


@pytest.mark.parametrize("field", ["card_id", "instance_id"])
def test_observation_cannot_redirect_the_target(connected, field):
    owner, host, inspect, _ = connected
    review = owner.control("skulk", inspect)
    op = review["operation_id"]
    assert (
        owner.control("skulk", dict(action="place", operation_id=op))["state"]
        == "starting"
    )
    if field == "card_id":
        host.mutation = lambda reply: reply["target"].update(card_id="d" * 64)
    else:
        host.instance = "d" * 64
    assert (
        owner.control("skulk", dict(action="observe", operation_id=op))["state"]
        == "unavailable"
    )


def test_layout_binds_file_paths_sizes_and_companions(capture):
    manifest = verify_archive(capture.store, capture.identity, capture.trust)

    def layout(m):
        return skulk_link.selection("1" * 64, capture.identity, m).layout_id

    before = layout(manifest)
    assert before == layout(
        manifest.model_copy(update={"members": manifest.members[::-1]})
    )
    assert len(manifest.members) > 1
    for member in manifest.members:
        file, *rest = member.files
        for fields in (
            {"path": "other.gguf"},
            {"size": file.size + 1},
            {"sha256": "f" * 64},
        ):
            changed = member.model_copy(
                update={"files": (file.model_copy(update=fields), *rest)}
            )
            members = tuple(changed if m is member else m for m in manifest.members)
            assert layout(manifest.model_copy(update={"members": members})) != before


def test_bundle_and_cli_detection_require_executable_evidence(tmp_path, monkeypatch):
    app = tmp_path / "Skulk.app"
    binary = app / "Contents/MacOS/SkulkDesktop"
    binary.parent.mkdir(parents=True)
    info = app / "Contents/Info.plist"
    info.write_bytes(
        plistlib.dumps(
            dict(
                CFBundleIdentifier="ai.foxlight.skulk.desktop",
                CFBundleExecutable="SkulkDesktop",
            )
        )
    )
    assert not runtime_handoff.is_skulk_bundle(app)
    binary.write_bytes(b"synthetic")
    binary.chmod(0o755)
    assert runtime_handoff.is_skulk_bundle(app)
    info.write_bytes(b"<plist>")
    assert not runtime_handoff.is_skulk_bundle(app)
    monkeypatch.setattr(
        runtime_handoff.shutil,
        "which",
        lambda name: "skulk" if name == "skulk" else None,
    )
    assert runtime_handoff._skulk_installed(tmp_path)


def test_bad_transport_never_establishes_a_connection():
    for body in (
        b"{}",
        b"x" * 4097,
        b'{"version":"sovereign.skulk.v1","state":"running","state":"running"}',
    ):
        link = skulk_link.SkulkLink(lambda _, data=body: data)
        assert link.status() is None


def test_two_windows_cannot_place_the_same_selection_twice(connected):
    owner, host, inspect, _ = connected
    first = owner.control("skulk", inspect)
    second = owner.control("skulk", inspect)
    for review, expected in ((first, "starting"), (second, "expired")):
        result = owner.control(
            "skulk", dict(action="place", operation_id=review["operation_id"])
        )
        assert result["state"] == expected
    assert host.calls.count("place") == 1


def test_same_name_different_copy_cannot_substitute_for_the_review(connected, tmp_path):
    from test_local_owner import finish, submit

    owner, host, inspect, _ = connected
    src = tmp_path / "other-version"
    src.mkdir()
    (src / "tiny-q8.gguf").write_bytes(b"other quantization")
    plan = owner.control(
        "plan",
        dict(
            kind="receive",
            origin="local",
            path=str(src),
            name="Tiny Qwen 4B",
            repository="acme/tiny-qwen",
            licence="Apache-2.0",
            format="gguf",
            files=["tiny-q8.gguf"],
        ),
    )
    assert finish(owner, submit(owner, plan))["state"] == "succeeded"
    a, b = owner.skulk_inventory().items
    assert a.name == b.name and a.selection.layout_id != b.selection.layout_id
    other = next(i for i in (a, b) if i.selection.copy_id != inspect["copy_id"])
    assert owner.control("skulk", {**inspect, "copy_id": other.selection.copy_id}) == {
        "state": "unavailable"
    }
    assert "inspect" not in host.calls
    assert owner.control("skulk", inspect)["state"] == "available"


@pytest.mark.parametrize(
    "detail",
    [
        "unsupported_projector",
        "old",
        "/private/log",
        {"reason": "engine_start_failed", "operation_id": "e" * 64},
        {"reason": "engine_start_failed", "instance_id": "e" * 64},
        {"reason": "engine_start_failed", "target": None},
    ],
)
def test_failure_detail_never_changes_outcome_or_replays_start(connected, detail):
    owner, host, inspect, _ = connected
    host.failed = True
    host.diagnosis = detail
    op = owner.control("skulk", inspect)["operation_id"]
    assert (
        owner.control("skulk", dict(action="place", operation_id=op))["state"]
        == "starting"
    )
    observed = owner.control("skulk", dict(action="observe", operation_id=op))
    expected = dict(operation_id=op, state="failed")
    if detail == "unsupported_projector":
        expected["reason"] = detail
    assert observed == expected
    assert host.calls[-2:] == ["observe", "diagnose"]
    assert host.calls.count("place") == 1
