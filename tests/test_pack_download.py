"""A direct save is identical to a two-step conversion and reads each object once."""

import hashlib
import os
from pathlib import Path

import pytest
from conftest import Capture
from test_consume_moves import _scratch

from foxlight_model_preservation import storage
from foxlight_model_preservation.archives import verify_archive
from foxlight_model_preservation.models import PreservationError
from foxlight_model_preservation.operations import OperationCancelled, OperationControl
from foxlight_model_preservation.pmf_preservation import (
    import_preservation,
    pack_download,
)
from foxlight_model_preservation.storage import object_path


def test_download_publishes_identical_pmf_in_one_pass(
    tmp_path: Path, capture: Capture, monkeypatch: pytest.MonkeyPatch
) -> None:
    keys = (capture.key,)
    recipe, sources = _scratch(capture, tmp_path / "inputs")
    legacy = tmp_path / "baseline"
    legacy_id = storage.pack(
        recipe, _scratch(capture, tmp_path / "other")[1], legacy, keys, consume=True
    )
    expected = tmp_path / "expected"
    previous = import_preservation(
        legacy, legacy_id, capture.trust, expected, keys, consume=True
    )
    destination = tmp_path / "direct"
    scratch = tmp_path / "work" / "original"
    scratch.parent.mkdir()
    data = (sources["weights"] / "model.bin").read_bytes()
    weight = object_path(hashlib.sha256(data).hexdigest())
    before = os.stat(sources["weights"] / "model.bin")
    reads = []
    read = storage.file_identity

    def observe(root, path, *args, **kwargs):
        result = read(root, path, *args, **kwargs)
        reads.append(path)
        return result

    def publishing() -> None:
        assert not destination.exists()
        assert (scratch / weight).is_file()

    monkeypatch.setattr(storage, "file_identity", observe)
    result = pack_download(
        recipe,
        sources,
        scratch,
        destination,
        keys,
        capture.trust,
        control=OperationControl(),
        on_store=publishing,
    )
    assert reads.count(weight) == 1
    assert not scratch.exists()
    assert result == previous.output_identity
    assert os.path.samestat(before, os.stat(destination / weight))

    def archive_files(folder):
        return {
            p.relative_to(folder): p.read_bytes()
            for p in folder.rglob("*")
            if p.is_file()
        }

    assert archive_files(expected) == archive_files(destination)
    verify_archive(destination, result, capture.trust)


@pytest.mark.parametrize("damage", [True, False])
def test_download_failure_leaves_only_recoverable_scratch(
    tmp_path: Path, capture: Capture, damage: bool
) -> None:
    recipe, sources = _scratch(capture, tmp_path / "inputs")
    weights = sources["weights"] / "model.bin"
    data = weights.read_bytes()
    key = hashlib.sha256(data).hexdigest()
    if damage:
        weights.write_bytes(bytes(len(data)))
    control = OperationControl()
    destination = tmp_path / "completed"
    scratch = tmp_path / "original"
    with pytest.raises(PreservationError if damage else OperationCancelled):
        pack_download(
            recipe,
            sources,
            scratch,
            destination,
            (capture.key,),
            capture.trust,
            control=control,
            on_store=control.cancel,
        )
    assert not destination.exists()
    assert (scratch / object_path(key)).is_file()


def test_origin_download_checks_the_saved_payload_once(tmp_path, monkeypatch):
    from test_origin_resume import Hub, _catalog_hub, _save

    from foxlight_model_preservation.local_host.owner import LocalOwner

    hub = Hub(b"")
    catalog, repo, data = _catalog_hub(tmp_path, monkeypatch, hub)
    weight = object_path(hashlib.sha256(data).hexdigest())
    reads = []
    read = storage.file_identity

    def observe(root, path, *args, **kwargs):
        result = read(root, path, *args, **kwargs)
        if path == weight:
            reads.append(path)
        return result

    monkeypatch.setattr(storage, "file_identity", observe)
    owner = LocalOwner(tmp_path / "owner", catalog=catalog)
    try:
        job = _save(owner, repo)
        assert job["state"] == "succeeded"
        assert len(hub.requests) == 1
        assert reads == [weight]
    finally:
        owner.close()
