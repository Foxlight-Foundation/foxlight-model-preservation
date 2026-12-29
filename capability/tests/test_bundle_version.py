"""Check the managed release identity independently of the desktop wheel."""

import tomllib
from pathlib import Path

from foxlight_preservation_library.contracts import BUNDLE_VERSION


def test_managed_bundle_version_matches_runtime_recipe() -> None:
    """The SDK manifest and the frozen managed recipe must ship the same version."""
    managed = Path(__file__).parents[1] / "managed"
    project = tomllib.loads((managed / "pyproject.toml").read_text())["project"]
    packages = tomllib.loads((managed / "uv.lock").read_text())["package"]
    (workspace,) = (item for item in packages if item["name"] == project["name"])
    assert BUNDLE_VERSION == project["version"] == workspace["version"]
