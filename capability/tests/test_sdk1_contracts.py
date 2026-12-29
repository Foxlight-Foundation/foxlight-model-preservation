"""Keep the actual old-SDK descriptor, authority and settings contracts intact."""

import json
from pathlib import Path

import pytest

pytest.importorskip("skulk_capability_sdk", reason="optional managed adapter")
from foxlight_preservation_library.contracts import (
    BUNDLE_VERSION,
    Settings,
    build_manifest,
)


def test_complete_contract_matches_original_sdk050() -> None:
    """Compare complete measured original SDK0.5.0/Pydantic2.14.1 declarations."""
    baseline = json.loads(
        (Path(__file__).parent / "fixtures/sdk050-managed-contracts.json").read_text()
    )
    original = baseline["manifest"]
    manifest = build_manifest(
        executable=original["executable"],
        executable_sha256=original["executable_sha256"],
    )
    current = json.loads(manifest.model_dump_json())
    assert current.pop("runtime_dependencies") == ["httpx", "pydantic", "pyyaml"]
    assert current["bundle_version"] == BUNDLE_VERSION
    assert original["bundle_version"] == "0.34.1"
    current["bundle_version"] = original["bundle_version"]
    assert current["title"] == "Sovereign"
    assert original["title"] == "Model Preservation"
    current["title"] = original["title"]
    assert current["surfaces"][0]["title"] == "Sovereign"
    assert original["surfaces"][0]["title"] == "Model Preservation"
    current["surfaces"][0]["title"] = original["surfaces"][0]["title"]
    # Protocol 4 carries settings across a description change. Keep every
    # other field, including the address and validation rules, identical.
    setting = current["configuration_schema"]["properties"]["skulk_api_url"]
    previous = original["configuration_schema"]["properties"]["skulk_api_url"]
    assert current["protocol"] >= 3
    assert "model-store-owning host" in previous["description"]
    assert "on this computer" in setting["description"]
    assert "model-store-owning host" not in setting["description"]
    setting["description"] = previous["description"]
    assert current == original
    assert json.loads(Settings().model_dump_json()) == baseline["settings"]
