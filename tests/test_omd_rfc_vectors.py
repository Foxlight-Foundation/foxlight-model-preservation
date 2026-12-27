"""Verify Open Model Discovery (RFC-001) golden test vectors stay valid."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VALIDATOR_PATH = ROOT / "docs" / "rfcs" / "vectors" / "verify_omd_vectors.py"
VECTORS_PATH = ROOT / "docs" / "rfcs" / "vectors" / "omd-v1-golden-vectors.json"


def test_omd_rfc_001_golden_vectors_verify() -> None:
    """All five RFC-001 golden test vectors must pass independent verification."""
    spec = importlib.util.spec_from_file_location("verify_omd_vectors", VALIDATOR_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    summary = module.verify_vectors_file(VECTORS_PATH)
    assert len(summary) == 5
    assert summary["vector_5_pow_digest"].startswith("00000")
