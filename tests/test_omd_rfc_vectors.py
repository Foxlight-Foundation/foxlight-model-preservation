"""Verify Open Model Discovery (RFC-001) golden test vectors stay valid."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import ModuleType

import pytest
from cryptography.exceptions import InvalidSignature

ROOT = Path(__file__).resolve().parents[1]
VALIDATOR_PATH = ROOT / "docs" / "rfcs" / "vectors" / "verify_omd_vectors.py"
VECTORS_PATH = ROOT / "docs" / "rfcs" / "vectors" / "omd-v1-golden-vectors.json"


def _validator() -> ModuleType:
    spec = importlib.util.spec_from_file_location("verify_omd_vectors", VALIDATOR_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_omd_rfc_001_golden_vectors_verify() -> None:
    """All five RFC-001 golden test vectors must pass independent verification."""
    summary = _validator().verify_vectors_file(VECTORS_PATH)
    assert len(summary) == 5
    assert summary["vector_5_pow_digest"].startswith("00000")


@pytest.mark.parametrize(
    "field",
    ["seq", "salt_ascii", "target_hex", "publisher_pubkey_hex", "signature_hex"],
)
def test_outer_item_is_bound_to_signed_head(field: str, tmp_path: Path) -> None:
    """A good DSSE head cannot make a mismatched DHT item valid."""
    data = json.loads(VECTORS_PATH.read_bytes())
    item = data["vector_4_catalog_head_and_bep44"]["bep44"]
    if field == "seq":
        item[field] += 1
    else:
        item[field] = "0" * len(item[field])
    path = tmp_path / "mismatch.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(InvalidSignature if field == "signature_hex" else ValueError):
        _validator().verify_vectors_file(path)


def test_unrelated_claim_cannot_supply_record_evidence(tmp_path: Path) -> None:
    """Check cross-vector references before comparing chunk digests."""
    data = json.loads(VECTORS_PATH.read_bytes())
    record = data["vector_3_catalog_record"]["record"]
    record["evidence"][1]["sha256"] = record["manifest_id"]
    path = tmp_path / "wrong-reference.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="evidence reference mismatch"):
        _validator().verify_vectors_file(path)
