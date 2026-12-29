"""Tests for Phase 2: runtime handoff (Skulk first), IPFS CAR v1, and HF mirroring."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_local_owner import finish, submit

from foxlight_model_preservation.hf_mirror import (
    HTTPResult,
    publish_hf_mirror,
    review_hf_mirror,
)
from foxlight_model_preservation.ipfs_car import (
    export_car_v1,
    import_car_to_kubo,
    verify_car_v1,
)
from foxlight_model_preservation.local_host.owner import LocalOwner
from foxlight_model_preservation.models import PreservationError
from foxlight_model_preservation.runtime_handoff import (
    SUPPORTED_RUNTIMES,
    detect_local_runtimes,
    export_for_runtime,
)


def _adopt_sample_copy(owner: LocalOwner, tmp_path: Path) -> tuple[str, str, Path]:
    src = tmp_path / "sample-model"
    src.mkdir(exist_ok=True)
    # Write a weight file larger than 256 KiB so IPFS CAR exercises multi-chunk UnixFS.
    (src / "tiny-q4.gguf").write_bytes(b"GGUF-WEIGHT-BLOCK-" * 20_000)
    (src / "config.json").write_text('{"model_type": "qwen2"}\n')
    (src / "LICENSE").write_text("Apache License\nVersion 2.0\n")
    plan = owner.control(
        "plan",
        {
            "kind": "receive",
            "origin": "local",
            "path": str(src),
            "name": "Tiny Qwen 4B",
            "repository": "acme/tiny-qwen",
            "licence": "Apache-2.0",
            "format": "gguf",
            "files": ["LICENSE", "config.json", "tiny-q4.gguf"],
        },
    )
    job = finish(owner, submit(owner, plan), seconds=60)
    assert job["state"] == "succeeded", job
    page = owner.read()
    copy = page["copies"][0]
    copy_id = str(copy["copy_id"])
    manifest_id = str(copy["manifest_id"])
    return copy_id, manifest_id, owner._copy_store(copy_id)


def test_detect_local_runtimes_lists_skulk_first(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        "foxlight_model_preservation.runtime_handoff._skulk_installed", lambda _: False
    )
    monkeypatch.delenv("SKULK_MODELS_DIR", raising=False)
    fake_home = tmp_path / "home"
    (fake_home / ".skulk" / "models").mkdir(parents=True)
    runtimes = detect_local_runtimes(home=fake_home)
    ids = [row["id"] for row in runtimes]
    assert tuple(ids) == SUPPORTED_RUNTIMES
    assert ids[0] == "skulk"
    assert runtimes[0]["detected"] is False
    assert runtimes[0]["default_dir"] == str(fake_home / ".skulk" / "models")


def test_runtime_handoff_skulk_ollama_llamacpp_and_refuses_existing(
    tmp_path: Path,
) -> None:
    owner = LocalOwner(tmp_path / "sovereign-home")
    try:
        copy_id, manifest_id, store = _adopt_sample_copy(owner, tmp_path)
        copy = owner._copy(copy_id)

        # 1. Skulk handoff writes verified files + .sovereign-handoff.json.
        skulk_dest = tmp_path / "handoff-skulk"
        res_skulk = export_for_runtime(
            store,
            manifest_id,
            copy.trust,
            skulk_dest,
            runtime="skulk",
            model_name=copy.name,
        )
        assert res_skulk["runtime"] == "skulk"
        assert res_skulk["file_count"] == 3
        assert (skulk_dest / "tiny-q4.gguf").is_file()
        descriptor = json.loads((skulk_dest / ".sovereign-handoff.json").read_text())
        assert descriptor["manifest_id"] == manifest_id
        assert descriptor["runtime"] == "skulk"

        # Existing destination must be refused cleanly.
        with pytest.raises(PreservationError, match="handoff_destination_exists"):
            export_for_runtime(
                store, manifest_id, copy.trust, skulk_dest, runtime="skulk"
            )

        # 2. Ollama handoff via LocalOwner control generates a valid Modelfile.
        ollama_dest = tmp_path / "handoff-ollama"
        res_ollama = owner.control(
            "runtime-handoff",
            {
                "copy_id": copy_id,
                "runtime": "ollama",
                "destination": str(ollama_dest),
            },
        )
        assert res_ollama["runtime"] == "ollama"
        assert "ollama create tiny-qwen-4b -f" in str(res_ollama["command"])
        modelfile = (ollama_dest / "Modelfile").read_text()
        assert "FROM ./tiny-q4.gguf" in modelfile
        assert manifest_id in modelfile

        # 3. llama.cpp handoff emits exact llama-server command.
        res_llama = owner.control(
            "runtime-handoff",
            {"copy_id": copy_id, "runtime": "llamacpp"},
        )
        assert "llama-server -m" in str(res_llama["command"])
        assert Path(str(res_llama["destination"])).is_dir()
    finally:
        owner.close()


def test_ipfs_car_v1_export_is_deterministic_verifiable_and_rejects_tampering(
    tmp_path: Path,
) -> None:
    owner = LocalOwner(tmp_path / "sovereign-home")
    try:
        copy_id, manifest_id, store = _adopt_sample_copy(owner, tmp_path)
        copy = owner._copy(copy_id)
        car_a = tmp_path / "export-a.car"
        car_b = tmp_path / "export-b.car"

        car_op = "car-export-op-1234567890"
        car_job = owner.control(
            "car-export",
            {
                "copy_id": copy_id,
                "output_path": str(car_a),
                "operation_id": car_op,
            },
        )
        assert car_job["kind"] == "car_export"
        finished_car = finish(owner, car_job, seconds=60)
        assert finished_car["state"] == "succeeded", finished_car
        res_a = finished_car["receipt"]
        assert isinstance(res_a, dict)
        # Replaying the same operation_id returns the completed receipt cleanly.
        replayed_car = owner.control(
            "car-export",
            {
                "copy_id": copy_id,
                "output_path": str(car_a),
                "operation_id": car_op,
            },
        )
        assert replayed_car["job_id"] == car_job["job_id"]
        assert replayed_car["state"] == "succeeded"
        # Reusing the same operation_id with different parameters must refuse.
        with pytest.raises(PreservationError, match="request_changed"):
            owner.control(
                "car-export",
                {
                    "copy_id": copy_id,
                    "output_path": str(car_b),
                    "operation_id": car_op,
                },
            )
        assert owner.artifact_directory(str(car_job["job_id"])) == car_a.parent

        res_b = export_car_v1(store, manifest_id, copy.trust, car_b)

        # Deterministic root CID and exact byte-for-byte CAR output.
        assert res_a["root_cid"] == res_b["root_cid"]
        assert str(res_a["root_cid"]).startswith("b")
        assert car_a.read_bytes() == car_b.read_bytes()
        assert (
            int(res_a["block_count"]) >= 4
        )  # multi-chunk weight + config + prov + dir

        verified = verify_car_v1(car_a)
        assert verified["valid"] is True
        assert verified["root_cid"] == res_a["root_cid"]

        # Tampering with a single byte inside a block must fail verification.
        tampered = tmp_path / "tampered.car"
        raw = bytearray(car_a.read_bytes())
        raw[-5] ^= 0xFF
        tampered.write_bytes(bytes(raw))
        with pytest.raises(PreservationError, match="car_block_corrupt"):
            verify_car_v1(tampered)

        # Kubo helper must refuse non-loopback hosts (SSRF guard).
        with pytest.raises(PreservationError, match="kubo_loopback_required"):
            import_car_to_kubo(car_a, api_url="http://example.com:5001")
    finally:
        owner.close()


def test_hf_mirror_review_and_publish_offline_with_provenance(tmp_path: Path) -> None:
    owner = LocalOwner(tmp_path / "sovereign-home")
    try:
        copy_id, manifest_id, store = _adopt_sample_copy(owner, tmp_path)
        copy = owner._copy(copy_id)

        review = owner.control(
            "hf-mirror-review",
            {
                "copy_id": copy_id,
                "target_repository": "my-user/tiny-qwen-mirror",
                "private": False,
            },
        )
        assert review["target_repository"] == "my-user/tiny-qwen-mirror"
        assert review["licence"] == "apache-2.0"
        assert review["licence_open_default"] is True
        assert manifest_id in str(review["provenance_preview"])
        assert "independent preserved mirror" in str(review["provenance_preview"])
        assert "sovereign.foxlight.ai" in str(review["provenance_preview"])

        # Publish refuses without explicit confirmation.
        with pytest.raises(PreservationError, match="hf_mirror_confirmation_required"):
            publish_hf_mirror(
                store,
                manifest_id,
                copy.trust,
                target_repository="my-user/tiny-qwen-mirror",
                token="hf_" + "A" * 30,
                confirmed=False,
            )

        # Publish with mocked HTTPS transport verifies create + commit + provenance.
        calls: list[tuple[str, str, bytes]] = []

        def _mock_transport(
            method: str,
            url: str,
            _headers: dict[str, str],
            body: object,
            _timeout: float,
        ) -> HTTPResult:
            raw_body = (
                body.read()
                if hasattr(body, "read")
                else (body if isinstance(body, bytes) else b"")
            )
            calls.append((method, url, raw_body))
            if url.endswith("/api/repos/create"):
                return HTTPResult(
                    status=200,
                    body=b'{"url":"https://huggingface.co/my-user/tiny-qwen-mirror"}',
                )
            if "/commit/main" in url:
                return HTTPResult(
                    status=200,
                    body=b'{"commitUrl":"https://huggingface.co/my-user/tiny-qwen-mirror/commit/abc123"}',
                )
            raise AssertionError(f"unexpected URL: {url}")

        published = publish_hf_mirror(
            store,
            manifest_id,
            copy.trust,
            target_repository="my-user/tiny-qwen-mirror",
            token="hf_" + "A" * 30,
            confirmed=True,
            transport=_mock_transport,
        )
        assert published["published"] is True
        assert published["commit_url"] == (
            "https://huggingface.co/my-user/tiny-qwen-mirror/commit/abc123"
        )
        assert len(calls) == 2
        commit_lines = [
            json.loads(line)
            for line in calls[1][2].decode("utf-8").strip().splitlines()
        ]
        paths = [
            entry["value"]["path"]
            for entry in commit_lines
            if entry["key"] in {"file", "lfsFile"}
        ]
        assert "tiny-q4.gguf" in paths
        assert "SOVEREIGN_PROVENANCE.md" in paths
        assert "sovereign-manifest.json" in paths

        # Verify review_hf_mirror works directly too.
        direct_review = review_hf_mirror(
            store,
            manifest_id,
            copy.trust,
            target_repository="my-user/tiny-qwen-mirror",
        )
        assert direct_review["file_count"] == 3
    finally:
        owner.close()


def test_car_writer_spools_blocks_to_disk_and_cleans_up(tmp_path: Path) -> None:
    from foxlight_model_preservation.ipfs_car import CODEC_RAW, _CarWriter

    spool = tmp_path / "spool.tmp"
    car_out = tmp_path / "streamed.car"
    payload = b"SOVEREIGN-BLOCK-" * 4096
    with _CarWriter(spool) as writer:
        cid, size = writer.add_block(CODEC_RAW, payload)
        assert size == len(payload)
        assert writer.block_count == 1
        # Spool file holds raw bytes on disk; writer keeps no in-memory payload list.
        assert spool.is_file()
        assert not hasattr(writer, "_blocks")
        writer.write_car(car_out, cid)
    assert not spool.exists()
    verified = verify_car_v1(car_out)
    assert verified["valid"] is True
    assert verified["block_count"] == 1


def test_hf_mirror_verifies_existing_repo_visibility_on_409(tmp_path: Path) -> None:
    owner = LocalOwner(tmp_path / "sovereign-home")
    try:
        copy_id, manifest_id, store = _adopt_sample_copy(owner, tmp_path)
        copy = owner._copy(copy_id)

        # Existing public repo must refuse a private=True mirror before uploading.
        public_calls: list[tuple[str, str]] = []

        def _existing_public(
            method: str,
            url: str,
            _headers: dict[str, str],
            _body: object,
            _timeout: float,
        ) -> HTTPResult:
            public_calls.append((method, url))
            if url.endswith("/api/repos/create"):
                return HTTPResult(status=409, body=b'{"error":"already exists"}')
            if url.endswith("/api/models/my-user/existing-repo"):
                return HTTPResult(status=200, body=b'{"private": false}')
            raise AssertionError(f"should not upload or commit on mismatch: {url}")

        with pytest.raises(PreservationError, match="hf_mirror_visibility_mismatch"):
            publish_hf_mirror(
                store,
                manifest_id,
                copy.trust,
                target_repository="my-user/existing-repo",
                token="hf_" + "A" * 30,
                confirmed=True,
                private=True,
                transport=_existing_public,
            )
        assert len(public_calls) == 2

        # Existing private repo succeeds when private=True matches.
        def _existing_private(
            method: str,
            url: str,
            _headers: dict[str, str],
            _body: object,
            _timeout: float,
        ) -> HTTPResult:
            if url.endswith("/api/repos/create"):
                return HTTPResult(status=409, body=b'{"error":"already exists"}')
            if url.endswith("/api/models/my-user/existing-private"):
                return HTTPResult(status=200, body=b'{"private": true}')
            if "/commit/main" in url:
                return HTTPResult(
                    status=200,
                    body=b'{"commitUrl":"https://huggingface.co/my-user/existing-private/commit/ok1"}',
                )
            raise AssertionError(f"unexpected URL: {method} {url}")

        published = publish_hf_mirror(
            store,
            manifest_id,
            copy.trust,
            target_repository="my-user/existing-private",
            token="hf_" + "A" * 30,
            confirmed=True,
            private=True,
            transport=_existing_private,
        )
        assert published["published"] is True
        assert published["private"] is True
    finally:
        owner.close()


def test_runtime_handoff_preserves_captured_modelfile_and_descriptor(
    tmp_path: Path,
) -> None:
    owner = LocalOwner(tmp_path / "sovereign-home")
    try:
        src = tmp_path / "captured-with-helpers"
        src.mkdir()
        original_modelfile = (
            "FROM ./tiny-q4.gguf\nPARAMETER temperature 0.2\nTEMPLATE {{ .Prompt }}\n"
        )
        original_descriptor = '{"captured": "keep-me-intact"}\n'
        (src / "tiny-q4.gguf").write_bytes(b"GGUF-DATA" * 100)
        (src / "Modelfile").write_bytes(original_modelfile.encode("utf-8"))
        (src / ".sovereign-handoff.json").write_bytes(
            original_descriptor.encode("utf-8")
        )
        plan = owner.control(
            "plan",
            {
                "kind": "receive",
                "origin": "local",
                "path": str(src),
                "name": "Custom Modelfile Model",
                "repository": "acme/custom-modelfile",
                "licence": "Apache-2.0",
                "format": "gguf",
                "files": [".sovereign-handoff.json", "Modelfile", "tiny-q4.gguf"],
            },
        )
        job = finish(owner, submit(owner, plan), seconds=60)
        assert job["state"] == "succeeded", job
        copy_id = str(owner.read()["copies"][0]["copy_id"])

        dest = tmp_path / "handoff-preserve"
        res = owner.control(
            "runtime-handoff",
            {"copy_id": copy_id, "runtime": "ollama", "destination": str(dest)},
        )
        assert (dest / "Modelfile").read_bytes().decode("utf-8") == original_modelfile
        assert (dest / ".sovereign-handoff.json").read_bytes().decode(
            "utf-8"
        ) == original_descriptor
        assert res["helper_files"] == []
        assert "ollama create custom-modelfile-model -f" in str(res["command"])
    finally:
        owner.close()


def test_car_and_hf_mirror_preserve_captured_provenance_files(tmp_path: Path) -> None:
    owner = LocalOwner(tmp_path / "sovereign-home")
    try:
        src = tmp_path / "re-mirrored-model"
        src.mkdir()
        captured_manifest = '{"captured_manifest": true}\n'
        captured_prov = "# Original captured provenance\n"
        (src / "tiny.gguf").write_bytes(b"GGUF-WEIGHTS" * 100)
        (src / "sovereign-manifest.json").write_bytes(captured_manifest.encode("utf-8"))
        (src / "SOVEREIGN_PROVENANCE.md").write_bytes(captured_prov.encode("utf-8"))
        plan = owner.control(
            "plan",
            {
                "kind": "receive",
                "origin": "local",
                "path": str(src),
                "name": "Re-Mirrored Model",
                "repository": "acme/re-mirrored",
                "licence": "Apache-2.0",
                "format": "gguf",
                "files": [
                    "SOVEREIGN_PROVENANCE.md",
                    "sovereign-manifest.json",
                    "tiny.gguf",
                ],
            },
        )
        job = finish(owner, submit(owner, plan), seconds=60)
        assert job["state"] == "succeeded", job
        copy_id = str(owner.read()["copies"][0]["copy_id"])
        copy = owner._copy(copy_id)
        store = owner._copy_store(copy_id)

        # 1. CAR export uses collision-free provenance path and keeps captured file.
        car_out = tmp_path / "re-mirrored.car"
        car_res = export_car_v1(store, copy.manifest_id, copy.trust, car_out)
        assert car_res["provenance_path"] == ".sovereign-car-provenance.json"
        assert verify_car_v1(car_out)["valid"] is True
        raw_car = car_out.read_bytes()
        assert captured_manifest.encode("utf-8") in raw_car
        assert b".sovereign-car-provenance.json" in raw_car

        # 2. HF mirror commit emits each captured provenance path once with
        # its original captured bytes.
        commit_bodies: list[bytes] = []

        def _transport(
            _method: str,
            url: str,
            _headers: dict[str, str],
            body: object,
            _timeout: float,
        ) -> HTTPResult:
            if url.endswith("/api/repos/create"):
                return HTTPResult(
                    status=200, body=b'{"url":"https://huggingface.co/u/m"}'
                )
            if "/commit/main" in url:
                assert isinstance(body, bytes)
                commit_bodies.append(body)
                return HTTPResult(
                    status=200,
                    body=b'{"commitUrl":"https://huggingface.co/u/m/commit/1"}',
                )
            raise AssertionError(f"unexpected URL: {url}")

        published = publish_hf_mirror(
            store,
            copy.manifest_id,
            copy.trust,
            target_repository="u/m",
            token="hf_" + "A" * 30,
            confirmed=True,
            transport=_transport,
        )
        assert published["embedded_files"] == []
        entries = [
            json.loads(line)
            for line in commit_bodies[0].decode("utf-8").strip().splitlines()
            if json.loads(line)["key"] == "file"
        ]
        paths = [entry["value"]["path"] for entry in entries]
        assert paths.count("sovereign-manifest.json") == 1
        assert paths.count("SOVEREIGN_PROVENANCE.md") == 1
        by_path = {
            entry["value"]["path"]: entry["value"]["content"] for entry in entries
        }
        import base64

        assert (
            base64.b64decode(by_path["sovereign-manifest.json"]).decode("utf-8")
            == captured_manifest
        )
        assert (
            base64.b64decode(by_path["SOVEREIGN_PROVENANCE.md"]).decode("utf-8")
            == captured_prov
        )
    finally:
        owner.close()


def test_hf_mirror_tracked_job_never_persists_write_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import foxlight_model_preservation.local_host.owner as owner_mod

    owner = LocalOwner(tmp_path / "sovereign-home")
    try:
        copy_id, manifest_id, _store = _adopt_sample_copy(owner, tmp_path)
        secret_token = "hf_" + "Z" * 32

        def _fake_publish(
            _store_path: Path,
            m_id: str,
            _trust: object,
            *,
            target_repository: str,
            token: str,
            confirmed: bool,
            private: bool = False,
            control: object = None,
        ) -> dict[str, object]:
            assert m_id == manifest_id
            assert token == secret_token
            assert confirmed is True
            assert private is True
            assert control is not None
            return {
                "published": True,
                "manifest_id": m_id,
                "target_repository": target_repository,
                "repository_url": f"https://huggingface.co/{target_repository}",
                "commit_url": f"https://huggingface.co/{target_repository}/commit/abc9",
                "private": private,
                "uploaded_lfs_files": 1,
                "uploaded_inline_files": 2,
                "embedded_files": [
                    "SOVEREIGN_PROVENANCE.md",
                    "sovereign-manifest.json",
                ],
            }

        monkeypatch.setattr(owner_mod, "publish_hf_mirror", _fake_publish)
        started = owner.control(
            "hf-mirror-publish",
            {
                "copy_id": copy_id,
                "target_repository": "my-user/tiny-private",
                "private": True,
                "confirmed": True,
                "token": secret_token,
            },
        )
        assert started["kind"] == "hf_mirror"
        done = finish(owner, started, seconds=60)
        assert done["state"] == "succeeded", done
        receipt = done["receipt"]
        assert isinstance(receipt, dict)
        assert receipt["commit_url"] == (
            "https://huggingface.co/my-user/tiny-private/commit/abc9"
        )
        # Ensure the secret token was never written anywhere inside sovereign-home.
        for path in (tmp_path / "sovereign-home").rglob("*"):
            if path.is_file():
                assert secret_token.encode("utf-8") not in path.read_bytes(), path
    finally:
        owner.close()
