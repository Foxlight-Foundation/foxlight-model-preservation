"""A first browse is a disclosed receive decision, independent of sharing."""

import pytest

from foxlight_model_preservation.local_host.owner import LocalOwner
from foxlight_model_preservation.models import PreservationError

SOURCES = {
    "openface_search",
    "openface_swarm",
    "openface_tracker",
    "pirate_face_search",
    "pirate_face_swarm",
    "pirate_face_tracker",
    "sovereign_swarm",
    "hub_search",
}


def test_all_sources_is_one_time_and_individual_choices_win(tmp_path):
    home = tmp_path / "local"
    owner = LocalOwner(home)
    try:
        page = owner.read()
        assert page["source_choice_pending"] is True
        assert {key for key in SOURCES if page[key]} == {"hub_search"}
        owner.control("browse-sources", {"choice": "all"})
        page = owner.read()
        assert all(page[key] is True for key in SOURCES)
        assert not page["source_choice_pending"]
        assert not owner.community.consented()
        owner.control("pirate-face-tracker", {"enabled": False})
        assert owner.read()["pirate_face_swarm"] and owner.read()["openface_tracker"]
        owner.control("pirate-face-tracker", {"enabled": True})
        owner.control("pirate-face-swarm", {"enabled": False})
        owner.control("pirate-face-swarm", {"enabled": True})
        owner.control("openface-source", {"enabled": False})
        owner.control("sovereign-swarm", {"enabled": False})
    finally:
        owner.close()
    owner = LocalOwner(home)
    try:
        page = owner.read()
        assert {key for key in SOURCES if not page[key]} == {
            "pirate_face_tracker",
            "openface_search",
            "sovereign_swarm",
        }
        with pytest.raises(PreservationError, match="invalid_control"):
            owner.control("browse-sources", {"choice": "all"})
    finally:
        owner.close()


@pytest.mark.parametrize("reason", ["custom", "upgrade", "individual"])
def test_existing_source_choices_cannot_be_replaced(tmp_path, reason):
    home = tmp_path / "local"
    owner = LocalOwner(home)
    try:
        if reason == "upgrade":
            owner.close()
            (home / "browse-sources-v1.json").unlink()
            owner = LocalOwner(home)
        elif reason == "individual":
            owner.control("pirate-face-consent", {"enabled": False})
        else:
            for payload in ({"choice": "yes"}, {"choice": "all", "share": True}, {}):
                with pytest.raises(PreservationError, match="invalid_control"):
                    owner.control("browse-sources", payload)
            owner.control("browse-sources", {"choice": "custom"})
        assert not owner.read()["source_choice_pending"]
        with pytest.raises(PreservationError, match="invalid_control"):
            owner.control("browse-sources", {"choice": "all"})
        with pytest.raises(PreservationError, match="invalid_control"):
            owner.control("pirate-face-tracker", {"enabled": True})
        page = owner.read()
        assert {key for key in SOURCES if page[key]} == {"hub_search"}
    finally:
        owner.close()
