"""Model saves select one layout. Exact archive and file requests stay exact."""

import io
import json
from contextlib import contextmanager
from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_local_owner import finish, submit

from foxlight_model_preservation import hub
from foxlight_model_preservation.local_host import owner as host
from foxlight_model_preservation.local_host import recovery, weight_layout
from foxlight_model_preservation.signing import digest

FIRST = "model-00001-of-00002.safetensors"
LAST = "model-00002-of-00002.safetensors"
OTHER = "consolidated.safetensors"
INDEX = "model.safetensors.index.json"
REV = "a" * 40


def weights(*names):
    header = json.dumps(
        {
            name: {"shape": [1], "dtype": "BF16", "data_offsets": [n * 2, n * 2 + 2]}
            for n, name in enumerate(names)
        }
    ).encode()
    return len(header).to_bytes(8, "little") + header + b"ab" * len(names)


@pytest.fixture
def layout(monkeypatch):
    blobs = {
        INDEX: json.dumps(
            {"weight_map": {"model.norm.weight": FIRST, "lm_head.weight": LAST}}
        ).encode(),
        FIRST: weights("model.norm.weight"),
        LAST: weights("lm_head.weight"),
        OTHER: weights("norm.weight", "output.weight"),
        "config.json": b"{}",
        "LICENSE": b"terms",
    }
    calls = []

    @contextmanager
    def stream(repo, rev, path, control, *, deadline, token, byte_range):
        assert rev == REV
        data = blobs[path]
        assert byte_range == f"bytes=0-{len(data) - 1}"
        calls.append(path)
        result = io.BytesIO(data)
        result.status = 206
        result.getheader = lambda key: f"bytes 0-{len(data) - 1}/{len(data)}"
        yield result
        if path != INDEX:
            assert (
                result.tell() == len(data) - 4
                if path == OTHER
                else result.tell() == len(data) - 2
            )

    monkeypatch.setattr(weight_layout, "hub_stream", stream)
    return blobs, calls


def snapshot(data):
    return hub.HubSnapshot(
        "mistralai/fixture",
        REV,
        tuple(
            hub.HubFile(path, len(value), digest(value), None)
            for path, value in data.items()
        ),
        "apache-2.0",
        False,
        None,
        None,
    )


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "other",
        "shape",
        "mixed",
        "wrong_index",
        "timeout",
        "outside",
        "malformed",
        "partial",
    ],
)
def test_unproven_selection_is_unchanged(layout, monkeypatch, fault):
    data, calls = layout
    if fault == "missing":
        del data[FIRST]
    if fault == "other":
        data[OTHER] = weights("norm.weight", "another.weight")
    if fault == "shape":
        data[OTHER] = data[OTHER].replace(b"[1]", b"[2]")
    if fault == "mixed":
        data["adapter.safetensors"] = weights("extra")
    if fault == "wrong_index":
        data[INDEX] = data[INDEX].replace(FIRST.encode(), LAST.encode())
    if fault == "malformed":
        data[OTHER] = b"\xff" * 20
    if fault == "timeout":

        def fail(*args, **kwargs):
            raise TimeoutError

        monkeypatch.setattr(weight_layout, "hub_stream", fail)
    pin = snapshot(data)
    if fault == "outside":
        pin = replace(pin, repository="other/fixture")
    paths = pin.default_selection()
    if fault == "partial":
        paths.remove(FIRST)
    assert weight_layout.preferred_files(pin, paths, None) == paths
    if fault in {"mixed", "missing", "outside", "partial"}:
        assert not calls


def test_default_full_and_retry(tmp_path, layout, monkeypatch):
    data, calls = layout
    pin = snapshot(data)
    monkeypatch.setattr(hub, "snapshot", lambda *a, **kw: pin)
    owner = host.LocalOwner(tmp_path / "home")
    try:
        monkeypatch.setattr(owner, "_hub_token", lambda: None)
        model = owner.control("hub-review", {"repository": pin.repository})
        assert set(model["default_files"]) == set(data) - {OTHER}
        assert set(calls) == {INDEX, FIRST, LAST, OTHER}
        assert {row["path"] for row in model["files"]} == set(data)
        hub_request = {
            "kind": "receive",
            "origin": "hub",
            "repository": pin.repository,
            "revision": REV,
        }
        assert set(
            owner.control("plan", {**hub_request, "files": list(data)})["files"]
        ) == set(data)
        reduced = owner.control(
            "plan", {**hub_request, "files": model["default_files"]}
        )
        key = "1" * 64
        source = "https://openface.co"
        candidate = SimpleNamespace(
            entry=b"entry",
            metainfo=b"meta",
            selection=SimpleNamespace(
                repository=pin.repository,
                revision=REV,
                subset="",
                part_index=0,
                part_total=0,
            ),
        )
        monkeypatch.setattr(owner.openface, "for_download", lambda *a: candidate)
        exact = {path: (len(blob), digest(blob)) for path, blob in data.items()}
        monkeypatch.setattr(host, "checked_archive", lambda *a: (None, exact))
        request = {
            "kind": "receive",
            "origin": "openface",
            "selection_id": key,
            "expected_source": source,
        }
        calls.clear()
        full = owner.control("plan", request)
        assert not calls and {row[2] for row in full["files"]} == set(data)
        chosen = owner.control("plan", {**request, "prefer_indexed": True})
        assert chosen["alternate_bytes"] == len(data[OTHER])
        assert (
            chosen["size_bytes"]
            == reduced["size_bytes"]
            == full["size_bytes"] - len(data[OTHER])
        )
        assert {row[2] for row in chosen["files"]} == set(data) - {OTHER}
        assert not recovery.same_selection(chosen, full)
        assert recovery.same_selection(
            chosen, owner.control("plan", recovery.review_request(chosen))
        )
        assert recovery.review_request(full) == request
        assert OTHER in exact

        def download(repository, revision, file, target, *args, **kwargs):
            assert file.path != OTHER
            target.write_bytes(data[file.path])

        monkeypatch.setattr(host, "download_file", download)
        job = finish(owner, submit(owner, chosen))
        assert job["state"] == "succeeded", job
        assert job["sources"]["origin_files"] == len(data) - 1
        saved = owner.control("copy-search", {})["results"][0]["saved_selection"]
        assert saved["openface_model"] == key
        assert saved["files"].startswith("hub:")
        assert "openface" not in saved
    finally:
        owner.close()
