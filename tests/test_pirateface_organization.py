"""Keyword and publisher lookups share consent but execute independently."""

import json
from pathlib import Path

import pytest
from pydantic import JsonValue

from foxlight_model_preservation import pirateface_find as pf
from foxlight_model_preservation.local_host.owner import LocalOwner
from foxlight_model_preservation.models import PreservationError


def test_independent_publisher_and_keyword_lookups_require_consent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    direct = False
    ids = [f"Qwen/Qwen-{n}" for n in range(301)]

    def read(_source: object, path: str, bound: int, _policy: object) -> bytes:
        calls.append(path)
        assert bound == pf.MAX_SEARCH_BYTES
        if path == "s/QwEn":
            if direct:
                return b"Qwen/Test 1 GB 2 seeds magnet:?xt=urn:btih:" + b"1" * 40
            return b'No torrents match "QwEn" yet.'
        assert path == "api/orgs/listing?namespaces=qwen"
        return json.dumps({"ids": ids}).encode()

    monkeypatch.setattr(pf, "_read", read)
    owner = LocalOwner(tmp_path / "home")
    try:
        action = "pirate-face-search"
        body: dict[str, JsonValue] = {"query": "QwEn"}
        with pytest.raises(PreservationError, match="pirate_face_search_not_enabled"):
            owner.control(action, body)
        publisher: dict[str, JsonValue] = {**body, "listing": "organization"}
        with pytest.raises(PreservationError, match="pirate_face_search_not_enabled"):
            owner.control(action, publisher)
        assert not calls
        owner.control("pirate-face-consent", {"enabled": True})
        page = owner.control(action, body)
        assert page["results"] == []
        assert "organization_repositories" not in page
        assert calls == ["s/QwEn"]
        assert owner.control(action, publisher)["organization_repositories"] == ids
        with pytest.raises(PreservationError, match="invalid_control"):
            owner.control(action, {**body, "listing": "other"})
        assert calls == ["s/QwEn", "api/orgs/listing?namespaces=qwen"]
        calls.clear()
        direct = True
        page = owner.control(action, body)
        assert page["results"] and "organization_repositories" not in page
        assert calls == ["s/QwEn"]
    finally:
        owner.close()


def test_publisher_filters_words_and_rejects_unrelated_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ids = [
        "Qwen/Other-27B",
        "Qwen/Qwen3.8-27B",
        "Qwen/Qwen3.8-27B",
        "Qwen/Qwen4-35B",
        "Someone/Qwen-27B",
        "Qwen/../27B",
        None,
        "Qwen/27B?link",
    ]

    def read(*_: object) -> bytes:
        return json.dumps({"ids": ids}).encode()

    monkeypatch.setattr(pf, "_read", read)
    assert pf.organization_repositories("QWEN 27b") == [
        "Qwen/Qwen3.8-27B",
        "Qwen/Other-27B",
    ]
    for query in ("", "Qwen/Qwen3", "/Volumes/test", "Qwen?x", "Qwen folder/file"):
        assert not pf.organization_repositories(query)


@pytest.mark.parametrize("reply", [b"not json", b"[]", b'{"ids": "Qwen"}'])
def test_invalid_publisher_response(
    monkeypatch: pytest.MonkeyPatch, reply: bytes
) -> None:
    def read(*_: object) -> bytes:
        return reply

    monkeypatch.setattr(pf, "_read", read)
    with pytest.raises(PreservationError, match="pirate_face_response_invalid"):
        pf.organization_repositories("Qwen")
