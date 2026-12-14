"""Owner consent, host support, request cancellation and unchanged saved state."""

import threading
from contextlib import closing

import pytest

from foxlight_model_preservation import hub, openface_find, pirateface_find
from foxlight_model_preservation.local_host.owner import LocalOwner
from foxlight_model_preservation.models import PreservationError


def test_discovery_is_off_until_chosen_and_older_permissions_do_not_grant_it(
    tmp_path, monkeypatch
):
    calls = []
    monkeypatch.setattr(
        openface_find,
        "search",
        lambda *_a, **kw: (
            calls.append(kw) or {"results": [], "next_offset": None, "total": 0}
        ),
    )
    with closing(LocalOwner(tmp_path / "owner")) as owner:
        page = owner.read()
        assert page["openface_discovery"] is True
        assert page["openface_search"] is False
        for action in ["pirate-face-consent", "pirate-face-swarm", "sovereign-swarm"]:
            owner.control(action, {"enabled": True})
        with pytest.raises(PreservationError, match="openface_search_not_enabled"):
            owner.control("openface-search", {"query": "model", "request_id": "one"})
        assert not calls
        owner.control("openface-source", {"enabled": True})
        owner.control("openface-search", {"query": "model", "request_id": "two"})
        assert len(calls) == 1 and calls[0]["source"] == "https://openface.co"
        owner.control("openface-source", {"enabled": False})
        owner.control(
            "openface-search",
            {"query": "model", "offline": True, "request_id": "three"},
        )
        assert calls[-1]["offline"] is True
        assert owner.read()["copies"] == page["copies"]
        assert owner.read()["jobs"] == page["jobs"]
    with closing(LocalOwner(tmp_path / "owner")) as owner:
        assert owner.read()["openface_search"] is False


def test_disabling_search_cancels_inflight_requests_and_clear_waits_for_stop(
    tmp_path, monkeypatch
):
    started, finish = threading.Event(), threading.Event()
    errors = []

    def waiting(*_args, **kwargs):
        started.set()
        assert finish.wait(3)
        kwargs["control"].checkpoint()
        return {"results": []}

    monkeypatch.setattr(openface_find, "search", waiting)
    with closing(LocalOwner(tmp_path / "owner")) as owner:
        owner.control("openface-source", {"enabled": True})

        def request():
            try:
                owner.control(
                    "openface-search", {"query": "model", "request_id": "first"}
                )
            except PreservationError as exc:
                errors.append(str(exc))

        thread = threading.Thread(target=request)
        thread.start()
        assert started.wait(3)
        try:
            with pytest.raises(PreservationError, match="openface_busy_try_again"):
                owner.control("openface-cache-clear", {})
            owner.control("openface-source", {"enabled": False})
        finally:
            finish.set()
            thread.join(timeout=3)
        assert not thread.is_alive()
        assert errors == ["openface_cancelled"]
        assert owner.control("openface-cache-clear", {}) == {"cleared": True}


def test_source_configuration_does_not_contact_or_enroll_its_endpoint(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(
        openface_find, "response", lambda *_a, **_k: pytest.fail("network")
    )
    with closing(LocalOwner(tmp_path / "owner")) as owner:
        updated = owner.control(
            "openface-source",
            {"source": "https://catalog.example/metadata/", "enabled": True},
        )
        assert updated["openface_source"] == "https://catalog.example/metadata"
        for source in [
            "http://catalog.example",
            "https://user:password@example.test",
            "https://example.test/?token=secret",
        ]:
            with pytest.raises(PreservationError, match="openface_source_invalid"):
                owner.control("openface-source", {"source": source})
        assert not owner.read()["pirate_face_swarm"]
        assert not owner.read()["sovereign_swarm"]
        with pytest.raises(PreservationError):
            owner.control("plan", {"kind": "receive", "origin": "openface"})


def test_corrupt_new_settings_do_not_break_existing_library(tmp_path):
    home = tmp_path / "owner"
    with closing(LocalOwner(home)) as owner:
        (home / "openface-source.json").write_bytes(b'{"enabled":"wrong"}')
        page = owner.read()
        assert page["openface_source_error"] is True
        assert page["openface_search"] is False
        owner.control(
            "openface-source", {"source": "https://catalog.example", "enabled": False}
        )
        assert owner.read()["openface_source_error"] is False


def test_online_search_rejects_links_before_contacting_any_provider(
    tmp_path, monkeypatch
):
    def unexpected(*args, **kwargs):
        pytest.fail("raw reference reached online search")

    for provider in (hub, pirateface_find, openface_find):
        monkeypatch.setattr(provider, "search", unexpected)
    with closing(LocalOwner(tmp_path / "owner")) as owner:
        for action in ("hub-consent", "pirate-face-consent", "openface-source"):
            owner.control(action, {"enabled": True})
        for query in (
            "https://openface.co/example/demo?key=private#fragment",
            "see HTTPS://huggingface.co/example/demo",
            "magnet:?xt=urn:btih:private",
            "s3://private/model.gguf",
            "file:///models/model.gguf?key=private",
            "file:///models/model.gguf",
            "//host.invalid/path",
            "example.org/path?key=private",
            "example.org?key=private",
            "example.org:443/path?key=private",
            "mailto:private@example.org",
            "ipfs://example",
        ):
            for action in ("hub-search", "pirate-face-search", "openface-search"):
                body = {"query": query}
                if action == "openface-search":
                    body["request_id"] = "private"
                with pytest.raises(PreservationError, match="invalid_control"):
                    owner.control(action, body)


def test_link_control_requires_explicit_source_and_never_accepts_a_url(
    tmp_path, monkeypatch
):
    with closing(LocalOwner(tmp_path / "owner")) as owner:
        assert owner.read()["openface_links"] is True
        request = {
            "repository": "example/demo",
            "request_id": "one",
            "expected_source": "https://openface.co",
        }
        with pytest.raises(PreservationError, match="openface_search_not_enabled"):
            owner.control("openface-link", request)
        with pytest.raises(PreservationError, match="openface_not_cached"):
            owner.control("openface-link", {**request, "offline": True})
        owner.control("openface-source", {"enabled": True})
        monkeypatch.setattr(
            openface_find, "lookup", lambda *a, **kw: pytest.fail("unexpected contact")
        )
        for altered in (
            {"url": "https://elsewhere.invalid"},
            {"expected_source": "https://elsewhere.invalid"},
            {"repository": "../demo"},
            {"revision": "main"},
            {"subset": "part?secret"},
            {"offline": 1},
        ):
            with pytest.raises(PreservationError):
                owner.control("openface-link", {**request, **altered})
