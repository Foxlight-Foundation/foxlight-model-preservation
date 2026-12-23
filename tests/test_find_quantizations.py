"""Background discovery reads only enabled sources' public metadata."""

from pathlib import Path

import pytest

from foxlight_model_preservation import hub, pirateface_find
from foxlight_model_preservation.local_host.owner import LocalOwner
from foxlight_model_preservation.models import PreservationError


def test_discovery_is_consent_scoped_and_does_not_review_or_download(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = "Qwen/demo"
    revision = "a" * 40
    calls: list[str] = []
    paths = [
        "demo-Q4.gguf",
        "demo-Q8-00001-of-00002.gguf",
        "demo-Q8-00002-of-00002.gguf",
        "mmproj-f16.gguf",
        "config.json",
    ]

    def snapshot(repository: str) -> hub.HubSnapshot:
        calls.append("hub")
        return hub.HubSnapshot(
            repository,
            revision,
            tuple(hub.HubFile(p, 1, None, None) for p in paths),
            None,
            False,
            None,
            None,
        )

    def lookup(repository: str) -> pirateface_find.SwarmEntry:
        calls.append("pirate")
        return pirateface_find.SwarmEntry(
            repository,
            revision,
            True,
            1,
            0,
            "b" * 40,
            "",
            tuple((path, "c" * 64) for path in paths),
        )

    def unexpected(*_: object) -> None:
        pytest.fail("background discovery contacted a download or credential path")

    monkeypatch.setattr(hub, "snapshot", snapshot)
    monkeypatch.setattr(pirateface_find, "lookup", lookup)
    monkeypatch.setattr(pirateface_find, "torrent", unexpected)
    monkeypatch.setattr(LocalOwner, "_hub_token", unexpected)
    monkeypatch.setattr(LocalOwner, "_dedup_preview", unexpected)
    owner = LocalOwner(tmp_path / "owner")
    try:
        owner.control("hub-consent", {"enabled": False})
        for source, expected in (("pirate-face", "pirate"), ("hub", "hub")):
            action = source + "-review"
            with pytest.raises(PreservationError, match="search_not_enabled"):
                owner.control(action, {"repository": repo, "discovery": True})
            assert not calls
            owner.control(source + "-consent", {"enabled": True})
            with pytest.raises(PreservationError, match="invalid_control"):
                owner.control(
                    action, {"repository": repo, "discovery": True, "variant": paths[0]}
                )
            data = owner.control(action, {"repository": repo, "discovery": True})
            assert calls == [expected]
            calls.clear()
            assert data["variants"] == paths[:2]
            assert data["revision"] == revision
            assert "files" not in data and "default_files" not in data
            owner.control(source + "-consent", {"enabled": False})
    finally:
        owner.close()
