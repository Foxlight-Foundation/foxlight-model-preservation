"""Finite metadata retention, integrity, isolation and scratch recovery."""

import json

import pytest

from foxlight_model_preservation import openface_cache
from foxlight_model_preservation.models import PreservationError
from foxlight_model_preservation.openface_cache import OpenFaceCache


def test_cache_is_finite_and_eviction_does_not_touch_other_files(tmp_path, monkeypatch):
    monkeypatch.setattr(openface_cache, "MAX_CACHE_BYTES", 10)
    cache = OpenFaceCache(tmp_path / "cache")
    cache.put("a" * 64, {"search": b"123456"}, "now", namespace="1" * 64)
    (cache.home / "unrelated.txt").write_bytes(b"keep me")
    (cache.home / (".pending-" + "b" * 32)).write_bytes(b"orphaned")
    cache.put("b" * 64, {"search": b"abcdef"}, "later", namespace="2" * 64)
    assert cache.get("a" * 64) is None
    assert cache.get("b" * 64) == ({"search": b"abcdef"}, "later")
    assert cache.records("1" * 64) == []
    assert not list(cache.home.glob(".pending-*"))
    cache.clear()
    assert cache.get("b" * 64) is None
    assert (cache.home / "unrelated.txt").read_bytes() == b"keep me"


def test_corruption_is_not_accepted_as_retained_evidence(tmp_path):
    cache = OpenFaceCache(tmp_path / "cache")
    cache.put(
        "a" * 64, {"entry": b"entry", "torrent": b"torrent"}, "now", namespace="1" * 64
    )
    (cache.home / ("a" * 64 + ".torrent")).write_bytes(b"changed")
    with pytest.raises(PreservationError, match="openface_cache_invalid"):
        cache.get("a" * 64)
    with pytest.raises(PreservationError):
        cache.put("../outside", {"search": b"no"}, "now", namespace="1" * 64)


def test_cache_record_count_is_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(openface_cache, "MAX_CACHE_RECORDS", 2)
    cache = OpenFaceCache(tmp_path / "cache")
    for letter in "abc":
        cache.put(letter * 64, {"search": b"{}"}, "now", namespace="1" * 64)
    index = json.loads((cache.home / "index.json").read_bytes())
    assert [r["key"] for r in index["rows"]] == ["b" * 64, "c" * 64]
    assert len(list(cache.home.glob("*.search"))) == 2
