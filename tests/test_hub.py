"""Hugging Face as a Find source: search, exact snapshots and saves."""

from __future__ import annotations

import hashlib
import http.server
import json
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
from test_catalog_mirror_fallback import _origin_down, _seeds

from foxlight_model_preservation import hub
from foxlight_model_preservation.local_host import owner as owner_module
from foxlight_model_preservation.local_host.owner import LocalOwner
from foxlight_model_preservation.models import PreservationError
from foxlight_model_preservation.operations import OperationControl
from foxlight_model_preservation.signing import digest
from foxlight_model_preservation.transfer import TransferPolicy

LAB = TransferPolicy(allow_http=True, allow_private=True, timeout=5)
REPO = "example-org/tiny-model"
REVISION = "a" * 40
WEIGHTS = b"weights " * 4096
CONFIG = b'{"model_type": "tiny"}'


def _sibling(path: str, data: bytes, *, lfs: bool) -> dict[str, object]:
    entry: dict[str, object] = {
        "rfilename": path,
        "size": len(data),
        "blobId": hub.git_blob_id(data),
    }
    if lfs:
        entry["lfs"] = {"sha256": digest(data), "size": len(data)}
    return entry


class FakeHub:
    """A minimal Hub: search, model info with blobs, and raw small files."""

    def __init__(self) -> None:
        self.files: dict[str, tuple[bytes, bool]] = {
            "config.json": (CONFIG, False),
            "model.safetensors": (WEIGHTS, True),
            "pytorch_model.bin": (b"same weights again", True),
            "README.md": (b"# tiny\n", False),
        }
        self.config: dict[str, object] = {}
        self.raw_override: dict[str, bytes] = {}
        self.requests: list[str] = []
        hub_state = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:
                pass

            def do_GET(self) -> None:
                hub_state.requests.append(self.path)
                parts = urlsplit(self.path)
                path = unquote(parts.path)
                if path == "/api/models":
                    query = parse_qs(parts.query)["search"][0]
                    body = (
                        [
                            {
                                "id": REPO,
                                "downloads": 10,
                                "likes": 1,
                                "private": False,
                                "pipeline_tag": "text-generation",
                                "library_name": "transformers",
                            },
                            {"id": "x/private", "private": True},
                            {"id": "../escape"},
                        ]
                        if "tiny" in query
                        else []
                    )
                    return self._send(json.dumps(body).encode())
                if path == f"/api/models/{REPO}" or path.startswith(
                    f"/api/models/{REPO}/revision/"
                ):
                    info = {
                        "id": REPO,
                        "sha": REVISION,
                        "private": False,
                        "gated": False,
                        "pipeline_tag": "text-generation",
                        "library_name": "transformers",
                        "config": hub_state.config,
                        "cardData": {"license": "apache-2.0"},
                        "siblings": [
                            _sibling(name, data, lfs=lfs)
                            for name, (data, lfs) in hub_state.files.items()
                        ],
                    }
                    return self._send(json.dumps(info).encode())
                prefix = f"/{REPO}/raw/{REVISION}/"
                if path.startswith(prefix):
                    name = path[len(prefix) :]
                    if name in hub_state.raw_override:
                        return self._send(hub_state.raw_override[name])
                    if name in hub_state.files:
                        return self._send(hub_state.files[name][0])
                self.send_response(404)
                self.end_headers()

            def _send(self, body: bytes) -> None:
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)


@pytest.fixture
def fake_hub(monkeypatch: pytest.MonkeyPatch):
    server = FakeHub()
    monkeypatch.setattr(hub, "HUB", server.url)
    monkeypatch.setattr(hub, "HUB_POLICY", LAB)
    yield server
    server.close()


def test_search_keeps_only_public_exact_repositories(fake_hub: FakeHub) -> None:
    results = hub.search("tiny model")
    assert [item.repository for item in results] == [REPO]
    assert results[0].view()["source"] == "huggingface"
    assert hub.search("   ") == []


def test_snapshot_pins_the_commit_and_names_every_file(fake_hub: FakeHub) -> None:
    pinned = hub.snapshot(REPO)
    assert pinned.revision == REVISION
    assert pinned.licence == "apache-2.0"
    assert pinned.file("model.safetensors").sha256 == digest(WEIGHTS)
    assert pinned.file("config.json").sha256 is None
    # Safetensors present: the .bin copy of the same weights is not taken.
    assert pinned.default_selection() == [
        "README.md",
        "config.json",
        "model.safetensors",
    ]
    with pytest.raises(PreservationError, match="hub_revision_mismatch"):
        hub.snapshot(REPO, "b" * 40)


def test_small_files_must_match_their_git_blob(fake_hub: FakeHub) -> None:
    pinned = hub.snapshot(REPO)
    exact = hub.exact_hashes(
        pinned, ["config.json", "model.safetensors"], OperationControl()
    )
    assert exact["config.json"] == (len(CONFIG), hashlib.sha256(CONFIG).hexdigest())
    fake_hub.raw_override["config.json"] = b'{"model_type": "evil"}'
    with pytest.raises(PreservationError, match="hub_file_changed"):
        hub.exact_hashes(pinned, ["config.json"], OperationControl())


def test_gguf_defaults_take_one_quant_its_parts_and_one_projector() -> None:
    files = tuple(
        hub.HubFile(path, 1, "0" * 64, None)
        for path in (
            "README.md",
            "m-Q8_0.gguf",
            "Q4_K_M/m-Q4_K_M-00001-of-00002.gguf",
            "Q4_K_M/m-Q4_K_M-00002-of-00002.gguf",
            "mmproj-F32.gguf",
            "mmproj-F16.gguf",
        )
    )
    pinned = hub.HubSnapshot(REPO, REVISION, files, None, False, None, None)
    assert pinned.variants() == ["Q4_K_M/m-Q4_K_M-00001-of-00002.gguf", "m-Q8_0.gguf"]
    assert pinned.default_selection() == [
        "Q4_K_M/m-Q4_K_M-00001-of-00002.gguf",
        "Q4_K_M/m-Q4_K_M-00002-of-00002.gguf",
        "README.md",
        "mmproj-F16.gguf",
    ]
    assert "m-Q8_0.gguf" in pinned.default_selection("m-Q8_0.gguf")


def _finish(owner: LocalOwner, receipt: dict[str, object], seconds: float = 60) -> dict:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        for job in owner.read()["jobs"]:
            if job["job_id"] == receipt["job_id"] and job["state"] not in {
                "queued",
                "running",
            }:
                return job
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def _serve_origin(monkeypatch: pytest.MonkeyPatch, fake: FakeHub) -> None:
    def from_fake(
        repository,
        revision,
        file,
        destination,
        control,
        *,
        deadline,
        partial,
        token,
        on_offset,
    ):
        assert (repository, revision) == (REPO, REVISION)
        on_offset(0)
        destination.write_bytes(fake.files[file.path][0])

    monkeypatch.setattr(owner_module, "download_file", from_fake)


def test_search_waits_for_consent_and_a_hub_save_completes(
    tmp_path: Path, fake_hub: FakeHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    _serve_origin(monkeypatch, fake_hub)
    owner = LocalOwner(tmp_path / "owner")
    try:
        # On by default; turning it off stops every request.
        assert owner.read()["hub_search"] is True
        owner.control("hub-consent", {"enabled": False})
        assert owner.read()["hub_search"] is False
        with pytest.raises(PreservationError, match="hub_search_not_enabled"):
            owner.control("hub-search", {"query": "tiny"})
        assert not fake_hub.requests  # nothing left this computer
        owner.control("hub-consent", {"enabled": True})
        found = owner.control("hub-search", {"query": "tiny"})["results"]
        assert [item["repository"] for item in found] == [REPO]
        review = owner.control("hub-review", {"repository": REPO})
        plan = owner.control(
            "plan",
            {
                "kind": "receive",
                "origin": "hub",
                "repository": REPO,
                "revision": review["revision"],
                "files": review["default_files"],
            },
        )
        assert plan["file_count"] == 3 and plan["details"]["license"] == "apache-2.0"
        job = _finish(
            owner,
            owner.control(
                "start",
                {
                    "plan_id": plan["plan_id"],
                    "operation_id": str(uuid.uuid4()),
                    "confirmed": True,
                },
            ),
        )
        assert job["state"] == "succeeded", job
        assert job["sources"]["origin_files"] == 3
        assert owner.read()["copies"][0]["name"] == REPO
        row = owner.control("copy-search", {})["results"][0]
        key = json.dumps(
            dict(
                files=sorted(review["default_files"]),
                repository=REPO,
                revision=REVISION,
            ),
            separators=(",", ":"),
        )
        assert row["saved_selection"] == {"files": "hub:" + digest(key.encode())}
    finally:
        owner.close()


def test_a_hub_save_falls_back_to_mirrors_by_hash(
    tmp_path: Path, fake_hub: FakeHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    _origin_down(monkeypatch)
    seed = tmp_path / "seed"
    for data in (WEIGHTS, CONFIG, b"# tiny\n"):
        _store_more(seed, data)
    _seeds(monkeypatch, seed)
    owner = LocalOwner(tmp_path / "owner")
    try:
        review = owner.control("hub-review", {"repository": REPO})
        plan = owner.control(
            "plan",
            {
                "kind": "receive",
                "origin": "hub",
                "repository": REPO,
                "revision": review["revision"],
                "files": review["default_files"],
            },
        )
        job = _finish(
            owner,
            owner.control(
                "start",
                {
                    "plan_id": plan["plan_id"],
                    "operation_id": str(uuid.uuid4()),
                    "confirmed": True,
                },
            ),
        )
        assert job["state"] == "succeeded", job
        assert job["sources"]["mirror_files"] == 3
    finally:
        owner.close()


def _store_more(root: Path, data: bytes) -> Path:
    path = root / "objects/sha256" / digest(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return root


def test_a_hub_plan_refuses_files_the_commit_does_not_have(
    tmp_path: Path, fake_hub: FakeHub
) -> None:
    owner = LocalOwner(tmp_path / "owner")
    try:
        with pytest.raises(PreservationError, match="hub_file_unknown"):
            owner.control(
                "plan",
                {
                    "kind": "receive",
                    "origin": "hub",
                    "repository": REPO,
                    "revision": REVISION,
                    "files": ["missing.bin"],
                },
            )
    finally:
        owner.close()


def test_defaults_keep_weights_that_are_not_duplicate_encodings() -> None:
    files = tuple(
        hub.HubFile(path, 1, "0" * 64, None)
        for path in (
            "config.json",
            "model.safetensors",
            "pytorch_model.bin",
            "rust_model.ot",
            "onnx/model.onnx",
            "voices/af.pt",
            "unet/diffusion_pytorch_model.bin",
            "unet/diffusion_pytorch_model.safetensors",
        )
    )
    pinned = hub.HubSnapshot(REPO, REVISION, files, None, False, None, None)
    assert pinned.default_selection() == [
        "config.json",
        "model.safetensors",
        "unet/diffusion_pytorch_model.safetensors",
        "voices/af.pt",
    ]


def test_a_legacy_listing_keeps_its_own_licence_over_hub_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import UTC, datetime, timedelta

    from test_cards_proofs import body
    from test_local_owner import accepted_catalog

    from foxlight_model_preservation.cards import create_card, identity_json
    from foxlight_model_preservation.signing import encode_record
    from foxlight_model_preservation.storage import atomic_bytes, directory

    catalog, repo, _ = accepted_catalog(tmp_path, companion=False)
    legacy = create_card({**body(), "license": {"name": "listing-own-licence"}})
    repo.target = identity_json(
        {
            "cards": [legacy.model_dump(mode="json")],
            "card_metadata": {legacy.card_id: {"provenance": "community"}},
        }
    )
    repo.refresh(expires=datetime.now(UTC) + timedelta(days=1))
    with directory(catalog.cache) as root:
        atomic_bytes(root, "catalogs/" + digest(repo.target) + ".json", repo.target)
        atomic_bytes(
            root, "proofs/" + digest(repo.target) + ".json", encode_record(repo.proof())
        )
        atomic_bytes(
            root, "accepted.json", identity_json({"catalog_id": digest(repo.target)})
        )
    pinned = hub.HubSnapshot(
        legacy.artifact.repository,
        legacy.artifact.revision,
        (hub.HubFile("model.safetensors", len(WEIGHTS), digest(WEIGHTS), None),),
        "apache-2.0",
        False,
        None,
        None,
    )
    monkeypatch.setattr(hub, "snapshot", lambda *a, **k: pinned)
    owner = LocalOwner(tmp_path / "owner", catalog=catalog)
    try:
        listing = owner.control("search", {})
        plan = owner.control(
            "plan",
            {
                "kind": "receive",
                "catalog_id": listing["catalog_id"],
                "card_id": legacy.card_id,
            },
        )
        assert plan["origin"] == "hub"
        assert plan["details"]["license"] == "listing-own-licence"
    finally:
        owner.close()


def _legacy_catalog(tmp_path: Path, card_body: dict):
    from datetime import UTC, datetime, timedelta

    from test_local_owner import accepted_catalog

    from foxlight_model_preservation.cards import create_card, identity_json
    from foxlight_model_preservation.signing import encode_record
    from foxlight_model_preservation.storage import atomic_bytes, directory

    catalog, repo, _ = accepted_catalog(tmp_path, companion=False)
    legacy = create_card(card_body)
    repo.target = identity_json(
        {
            "cards": [legacy.model_dump(mode="json")],
            "card_metadata": {legacy.card_id: {"provenance": "community"}},
        }
    )
    repo.refresh(expires=datetime.now(UTC) + timedelta(days=1))
    with directory(catalog.cache) as root:
        atomic_bytes(root, "catalogs/" + digest(repo.target) + ".json", repo.target)
        atomic_bytes(
            root, "proofs/" + digest(repo.target) + ".json", encode_record(repo.proof())
        )
        atomic_bytes(
            root, "accepted.json", identity_json({"catalog_id": digest(repo.target)})
        )
    return catalog, legacy


def test_a_legacy_listing_with_a_companion_elsewhere_is_not_saveable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_cards_proofs import body

    catalog, legacy = _legacy_catalog(
        tmp_path, {**body(), "vision": {"weights_repo": "other/vision-tower"}}
    )
    asked: list[object] = []
    monkeypatch.setattr(hub, "snapshot", lambda *a, **k: asked.append(a))
    owner = LocalOwner(tmp_path / "owner", catalog=catalog)
    try:
        listing = owner.control("search", {})
        assert listing["results"][0]["download_support"] == "companion_adapter_required"
        with pytest.raises(PreservationError, match="companion_adapter_required"):
            owner.control(
                "plan",
                {
                    "kind": "receive",
                    "catalog_id": listing["catalog_id"],
                    "card_id": legacy.card_id,
                },
            )
        assert asked == []  # Hugging Face was never contacted
    finally:
        owner.close()


def test_a_legacy_listing_saves_the_projector_it_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_cards_proofs import body

    catalog, legacy = _legacy_catalog(
        tmp_path,
        {
            **body(),
            "gguf_file": "m-Q4_K_M.gguf",
            "vision": {"projector_file": "mmproj-F32.gguf"},
        },
    )
    pinned = hub.HubSnapshot(
        legacy.artifact.repository,
        legacy.artifact.revision,
        tuple(
            hub.HubFile(path, 10, "0" * 64, None)
            for path in ("m-Q4_K_M.gguf", "mmproj-F16.gguf", "mmproj-F32.gguf")
        ),
        None,
        False,
        None,
        None,
    )
    monkeypatch.setattr(hub, "snapshot", lambda *a, **k: pinned)
    owner = LocalOwner(tmp_path / "owner", catalog=catalog)
    try:
        listing = owner.control("search", {})
        assert listing["results"][0]["download_support"] == "ready"
        plan = owner.control(
            "plan",
            {
                "kind": "receive",
                "catalog_id": listing["catalog_id"],
                "card_id": legacy.card_id,
            },
        )
        assert sorted(plan["files"]) == ["m-Q4_K_M.gguf", "mmproj-F32.gguf"]
    finally:
        owner.close()


def test_a_hub_save_names_each_finishing_step_after_the_download(
    tmp_path: Path, fake_hub: FakeHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    _serve_origin(monkeypatch, fake_hub)
    owner = LocalOwner(tmp_path / "owner")
    seen: list[object] = []

    original = owner_module.pack_download
    work: list[tuple[int, int]] = []

    def observe_stage():
        running = [job for job in owner.read()["jobs"] if job["state"] == "running"]
        stages = running[0]["stages"]
        seen.append([(stage["name"], stage["state"]) for stage in stages])
        active = [stage for stage in stages if stage["state"] == "active"]
        assert active and active[0]["done"] == 0 and active[0]["total"] > 0

    def watched(*args, on_store, control, **kwargs):
        observe_stage()

        def store():
            on_store()
            observe_stage()

        result = original(*args, on_store=store, control=control, **kwargs)
        work.append((control.progress.bytes_hashed, control.progress.bytes_copied))
        return result

    monkeypatch.setattr(owner_module, "pack_download", watched)
    try:
        owner.control("hub-consent", {"enabled": True})
        review = owner.control("hub-review", {"repository": REPO})
        plan = owner.control(
            "plan",
            {
                "kind": "receive",
                "origin": "hub",
                "repository": REPO,
                "revision": review["revision"],
                "files": review["default_files"],
            },
        )
        job = _finish(
            owner,
            owner.control(
                "start",
                {
                    "plan_id": plan["plan_id"],
                    "operation_id": str(uuid.uuid4()),
                    "confirmed": True,
                },
            ),
        )
        assert job["state"] == "succeeded", job
        assert job["stages"] is None
    finally:
        owner.close()
    order = ("download", "sign", "store")

    def at(active: int) -> list[tuple[str, str]]:
        return [
            (name, "done" if i < active else "active" if i == active else "waiting")
            for i, name in enumerate(order)
        ]

    assert seen == [at(1), at(2)]
    # Both stages share one verification pass over the downloaded files.
    size = plan["size_bytes"]
    [(hashed, copied)] = work
    assert copied == 0
    assert size <= hashed < size + 64 * 1024


def test_a_download_without_kept_bytes_counts_what_arrived(tmp_path: Path) -> None:
    from foxlight_model_preservation.local_host.owner import Job
    from foxlight_model_preservation.operations import OperationControl

    owner = LocalOwner(tmp_path / "owner")
    try:
        job = Job(
            job_id="a" * 64,
            operation_id="op",
            plan_id="b" * 64,
            kind="source_receive",
            state="running",
            created_at=0.0,
            name="catalog model",
        )
        owner._progress[job.job_id] = OperationControl().progress.model_copy(
            update={"bytes_received": 5_000, "bytes_reused": 1_000}
        )
        stages = owner._stages_view(job)
        assert isinstance(stages, list)
        assert [stage["name"] for stage in stages] == ["download", "verify", "store"]
        assert stages[0]["state"] == "active" and stages[0]["done"] == 6_000
        assert all(stage["state"] == "waiting" for stage in stages[1:])
    finally:
        owner.close()


def test_a_catalog_save_shows_its_download_check_as_a_stage(tmp_path: Path) -> None:
    from foxlight_model_preservation.local_host.owner import PMF_SOURCE_STAGES, Job
    from foxlight_model_preservation.operations import OperationControl

    owner = LocalOwner(tmp_path / "owner")
    try:
        job = Job(
            job_id="c" * 64,
            operation_id="op",
            plan_id="d" * 64,
            kind="source_receive",
            state="running",
            created_at=0.0,
            name="catalog model",
        )
        owner._totals[job.job_id] = 1_000
        base = OperationControl().progress

        def report(stage: str, hashed: int) -> None:
            with owner._lock:
                previous = owner._progress.get(job.job_id)
                snapshot = base.model_copy(
                    update={"stage": stage, "bytes_hashed": hashed}
                )
                owner._progress[job.job_id] = snapshot
                owner._follow_fetch(job.job_id, previous, snapshot)

        def states() -> list[tuple[str, str, int]]:
            stages = owner._stages_view(job)
            assert isinstance(stages, list)
            return [(s["name"], s["state"], s["done"]) for s in stages]

        report("downloading", 600)
        # Each object's own check while downloading stays part of Download.
        report("checking", 1_000)
        report("downloading", 1_000)
        assert states()[0][:2] == ("download", "active")
        # The fetch's final check of every object: counted from where it began.
        report("verifying", 1_000)
        report("verifying", 1_250)
        assert states()[:2] == [("download", "done", 1_000), ("verify", "active", 250)]
        # A retry goes back to downloading.
        report("downloading", 900)
        assert states()[1][1] == "waiting"
        # A copy already in PMF has nothing to store again.
        owner._stage_names[job.job_id] = PMF_SOURCE_STAGES
        report("verifying", 950)
        assert [name for name, _, _ in states()] == ["download", "verify"]
    finally:
        owner.close()


def test_a_resumed_download_shows_its_re_check_in_the_download_ring(tmp_path):
    from foxlight_model_preservation.local_host.owner import Job
    from foxlight_model_preservation.operations import OperationControl

    owner = LocalOwner(tmp_path / "owner")
    try:
        job = Job(
            job_id="e" * 64,
            operation_id="op",
            plan_id="f" * 64,
            kind="receive",
            state="running",
            created_at=0.0,
            name="hub model",
        )
        owner._totals[job.job_id] = 1_000
        buffer = tmp_path / "kept.partial"
        buffer.write_bytes(b"x" * 600)
        # One 300-byte file already finished; this file kept 600 bytes.
        owner._kept[job.job_id] = (300, buffer)
        base = OperationControl().progress

        def report(stage: str, hashed: int) -> None:
            with owner._lock:
                previous = owner._progress.get(job.job_id)
                snapshot = base.model_copy(
                    update={"stage": stage, "bytes_hashed": hashed}
                )
                owner._progress[job.job_id] = snapshot
                owner._follow_resume(job.job_id, previous, snapshot)

        def download() -> tuple[str, int]:
            stages = owner._stages_view(job)
            assert isinstance(stages, list)
            return stages[0]["state"], stages[0]["done"]

        report("downloading", 40)  # hashing before the re-check isn't counted
        assert download() == ("active", 900)  # kept bytes on disk
        report("resuming", 40)
        assert download() == ("active", 300)  # the re-check starts at zero
        report("resuming", 340)
        assert download() == ("active", 600)  # earlier file + 300 re-checked
        report("downloading", 640)
        assert download() == ("active", 900)  # back to what is kept
    finally:
        owner.close()


def test_keep_a_copy_retains_scout_card_under_owner_trust(
    tmp_path: Path, fake_hub: FakeHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    from foxlight_model_preservation.assurance import load_retained_card
    from foxlight_model_preservation.local_host.sharing import Sharing

    config = {
        "architectures": ["Qwen2ForCausalLM"],
        "model_type": "qwen2",
        "num_hidden_layers": 4,
        "hidden_size": 128,
        "num_attention_heads": 4,
        "num_key_value_heads": 2,
        "max_position_embeddings": 4096,
        "torch_dtype": "float16",
        "quantization_config": {"quant_method": "mlx", "bits": 4, "group_size": 64},
    }
    header = json.dumps(
        {
            "model.layers.0.self_attn.q_proj.weight": {
                "dtype": "U32",
                "shape": [16, 16],
                "data_offsets": [0, 1024],
            }
        }
    ).encode()
    fake_hub.files = {
        "config.json": (json.dumps(config).encode(), False),
        "model.safetensors": (
            len(header).to_bytes(8, "little") + header + bytes(1024),
            True,
        ),
    }
    _serve_origin(monkeypatch, fake_hub)
    owner = LocalOwner(tmp_path / "owner")
    try:
        plan = owner.control(
            "plan",
            {
                "kind": "receive",
                "origin": "hub",
                "repository": REPO,
                "revision": REVISION,
                "files": list(fake_hub.files),
            },
        )
        assert "compiler_inventory" not in plan
        job = _finish(
            owner,
            owner.control(
                "start",
                {
                    "plan_id": plan["plan_id"],
                    "operation_id": str(uuid.uuid4()),
                    "confirmed": True,
                },
            ),
        )
        assert job["state"] == "succeeded", job
        copy = owner._copy(job["copy_id"])
        store = owner._copy_store(copy.copy_id)
        owner_module.verify_archive(store, copy.manifest_id, copy.trust)
        _, manifest, _, _ = Sharing._origin(store, copy.manifest_id, copy.trust)
        member = manifest.members[0]
        assert member.format == "mlx"
        retained = load_retained_card(json.dumps(member.retained_card).encode())
        assert retained.registry_proof is None
        assert (
            retained.envelope.card_id
            == "card_pou525bjpnuh7cyiwj4leu2ibne7rh6c7bprqgeipl3uzszntanq"
        )
        bundle = retained.envelope.artifact.bundle
        assert bundle and member.artifact_identity == bundle.bundle_id
        assert {f.path for f in bundle.files} == set(fake_hub.files)
        assert owner.control("copy-search", {})["results"][0]["saved_selection"][
            "files"
        ].startswith("hub:")
    finally:
        owner.close()


@pytest.mark.parametrize("mismatch", ["", "size", "git", "weight", "bytes", "revision"])
def test_mixed_listing_uses_only_signed_paths(tmp_path, monkeypatch, mismatch):
    """Mixed registry bundles resolve small Git files at the pinned revision."""
    from test_cards_proofs import body

    from foxlight_model_preservation.cards import ArtifactFile, bundle_identity

    git = hub.git_blob_id(CONFIG)
    signed = (
        ArtifactFile(
            path="config.json", size_bytes=len(CONFIG), object_id="git-sha1:" + git
        ),
        ArtifactFile(
            path="model.safetensors",
            size_bytes=len(WEIGHTS),
            object_id="sha256:" + digest(WEIGHTS),
        ),
    )
    catalog, card = _legacy_catalog(
        tmp_path,
        {
            **body(),
            "artifact_bundle": {
                "bundle_id": bundle_identity(signed),
                "download_size": sum(x.size_bytes for x in signed),
                "files": [f.model_dump(mode="json") for f in signed],
            },
        },
    )

    def snapshot(repository, revision, **kwargs):
        assert (repository, revision) == (
            card.artifact.repository,
            card.artifact.revision,
        )
        return hub.HubSnapshot(
            repository,
            "d" * 40 if mismatch == "revision" else revision,
            (
                hub.HubFile(
                    "config.json",
                    len(CONFIG) + int(mismatch == "size"),
                    None,
                    "f" * 40 if mismatch == "git" else git,
                ),
                hub.HubFile(
                    "model.safetensors",
                    len(WEIGHTS),
                    "f" * 64 if mismatch == "weight" else digest(WEIGHTS),
                    None,
                ),
                hub.HubFile("other.safetensors", 110, "e" * 64, None),
            ),
            None,
            False,
            None,
            None,
        )

    def read(source, path, *args, **kwargs):
        assert path.endswith("/raw/" + card.artifact.revision + "/config.json")
        return b"x" * len(CONFIG) if mismatch == "bytes" else CONFIG

    monkeypatch.setattr(hub, "snapshot", snapshot)
    monkeypatch.setattr(hub, "_read", read)
    owner = LocalOwner(tmp_path / "owner", catalog=catalog)
    try:
        owner.control("hub-consent", {"enabled": False})
        result = owner.control("search", {})
        assert result["results"][0]["download_support"] == "ready"
        body_ = {
            "kind": "receive",
            "card_id": card.card_id,
            "catalog_id": result["catalog_id"],
        }
        if mismatch:
            with pytest.raises(PreservationError, match="hub_file_changed"):
                owner.control("plan", body_)
        else:
            review = owner.control("plan", body_)
            assert review["file_count"] == 2
            assert review["files"] == {
                "config.json": [len(CONFIG), digest(CONFIG)],
                "model.safetensors": [len(WEIGHTS), digest(WEIGHTS)],
            }
            assert review["listing"]["card_id"] == card.card_id
    finally:
        owner.close()


def test_draft_only_from_pinned_and_saved_config(
    tmp_path: Path, fake_hub: FakeHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    _serve_origin(monkeypatch, fake_hub)
    fake_hub.config = {"architectures": ["DFlash2DraftModel"]}
    fake_hub.files["config.json"] = (json.dumps(fake_hub.config).encode(), False)
    owner = LocalOwner(tmp_path / "owner")
    try:
        hint = owner.control("hub-review", {"repository": REPO, "discovery": True})
        assert hint["draft_only"] is True
        review = owner.control("hub-review", {"repository": REPO})
        plan = owner.control(
            "plan",
            {
                "kind": "receive",
                "origin": "hub",
                "repository": REPO,
                "revision": REVISION,
                "files": review["default_files"],
            },
        )
        assert plan["details"]["draft_only"] is True
        job = _finish(
            owner,
            owner.control(
                "start",
                {
                    "plan_id": plan["plan_id"],
                    "operation_id": str(uuid.uuid4()),
                    "confirmed": True,
                },
            ),
        )
        assert job["state"] == "succeeded"
    finally:
        owner.close()
    fake_hub.requests.clear()
    owner = LocalOwner(tmp_path / "owner")
    try:
        saved = owner.control("copy-search", {"query": "draft"})
        assert saved["results"][0]["details"]["draft_only"] is True
        assert not fake_hub.requests
    finally:
        owner.close()


def test_adapter_save_describes_base_and_supports_existing_managed_search(
    tmp_path: Path, fake_hub: FakeHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    _serve_origin(monkeypatch, fake_hub)
    fake_hub.files = {
        "adapter_config.json": (
            b'{"peft_type":"LORA","base_model_name_or_path":"Example/Base"}',
            False,
        ),
        "adapter_model.safetensors": (WEIGHTS, True),
    }
    owner = LocalOwner(tmp_path / "adapter")
    try:
        hint = owner.control("hub-review", {"repository": REPO, "discovery": True})
        assert hint["adapter"] is True
        review = owner.control("hub-review", {"repository": REPO})
        plan = owner.control(
            "plan",
            {
                "kind": "receive",
                "origin": "hub",
                "repository": REPO,
                "revision": REVISION,
                "files": review["default_files"],
            },
        )
        assert plan["details"]["adapter"] is True
        job = _finish(
            owner,
            owner.control(
                "start",
                {
                    "plan_id": plan["plan_id"],
                    "operation_id": str(uuid.uuid4()),
                    "confirmed": True,
                },
            ),
        )
        assert job["state"] == "succeeded"
        query = '"path":"adapter_config.json" "path":"adapter_model.'
        row = owner.control("copy-search", {"query": query})["results"][0]
        assert row["details"]["adapter_kind"] == "lora"
        assert row["details"]["base_model"] == "Example/Base"
        assert (
            owner.control("copy-search", {"query": '"path":"config.json"'})["total"]
            == 0
        )
        assert row["saved_selection"]["files"].startswith("hub:")
    finally:
        owner.close()


def test_adapter_classification_does_not_hide_models_or_expose_private_paths() -> None:
    from foxlight_model_preservation.local_host.presentation import (
        adapter_base,
        adapter_only,
    )

    paths = ["adapter_config.json", "adapter_model.bin"]
    assert adapter_only(paths)
    assert not adapter_only([*paths, "model.safetensors"])
    assert not adapter_only([*paths, "weights.gguf"])
    assert not adapter_only([*paths, "config.json"])
    assert adapter_base("/home/user/my-model") is None
    assert adapter_base("../model") is None
    assert adapter_base("Example/Base-1") == "Example/Base-1"
