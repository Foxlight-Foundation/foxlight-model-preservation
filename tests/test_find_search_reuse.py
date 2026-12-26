"""Find checks a retained catalog once, and again whenever its bytes change."""

from __future__ import annotations

import pytest
from test_local_owner import accepted_catalog

from foxlight_model_preservation.local_host import catalog as catalog_module
from foxlight_model_preservation.models import PreservationError
from foxlight_model_preservation.signing import digest


@pytest.fixture
def checks(monkeypatch):
    """Count the complete signature checks a search causes."""
    calls: list[str] = []
    original = catalog_module.verify_registry_proof

    def counted(*args, **kwargs):
        calls.append(str(args[2]))
        return original(*args, **kwargs)

    monkeypatch.setattr(catalog_module, "verify_registry_proof", counted)
    return calls


def test_repeated_searches_check_an_unchanged_catalog_once(tmp_path, checks):
    catalog, _repo, _data = accepted_catalog(
        tmp_path, companion=False, licences="apache-2.0"
    )
    checks.clear()
    first = catalog.search()
    assert first["total"] == 1
    assert catalog.search() == first
    assert catalog.search("no such model anywhere")["total"] == 0
    assert catalog.search() == first
    assert len(checks) <= 1


def test_changed_catalog_bytes_are_refused_after_a_good_search(tmp_path):
    catalog, repo, _data = accepted_catalog(tmp_path, companion=False)
    assert catalog.search()["total"] == 1
    path = catalog.cache / "catalogs" / (digest(repo.target) + ".json")
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(PreservationError, match="registry cache changed"):
        catalog.search()


def test_a_changed_proof_is_checked_again(tmp_path, checks):
    catalog, repo, _data = accepted_catalog(tmp_path, companion=False)
    assert catalog.search()["total"] == 1
    checks.clear()
    path = catalog.cache / "proofs" / (digest(repo.target) + ".json")
    path.write_bytes(b"{}")
    with pytest.raises(ValueError):
        catalog.search()
    assert checks == []


def test_a_licence_file_that_goes_away_leaves_the_results(tmp_path):
    catalog, repo, _data = accepted_catalog(
        tmp_path, companion=False, licences="apache-2.0"
    )
    assert catalog.search()["results"][0]["details"]["license"] == "apache-2.0"
    (catalog.cache / "licences" / (digest(repo.target) + ".json")).unlink()
    assert catalog.search()["results"][0]["details"]["license"] is None


def test_a_caller_cannot_change_later_results(tmp_path):
    catalog, _repo, _data = accepted_catalog(tmp_path, companion=False)
    found = catalog.search()
    found["results"][0]["details"].clear()
    found["results"][0]["name"] = "changed"
    again = catalog.search()["results"][0]
    assert again["details"] and again["name"] != "changed"
