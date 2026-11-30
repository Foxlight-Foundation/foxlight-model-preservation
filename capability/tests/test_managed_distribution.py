"""The protected distribution plan must preserve source and sequence authority."""

import os
import subprocess
import sys
from pathlib import Path
from typing import cast

import pytest
import yaml

pytestmark = pytest.mark.skipif(
    sys.platform == "win32",
    reason="Managed distribution jobs run on macOS/Linux, not Windows or WSL.",
)


@pytest.mark.parametrize(
    ("override", "accepted"),
    [
        ({}, True),
        ({"SOURCE_REVISION": "main"}, False),
        ({"SOURCE_REVISION": ""}, False),
        ({"GITHUB_REF": "refs/heads/feature/unreviewed"}, False),
        ({"GITHUB_EVENT_NAME": "pull_request"}, False),
        ({"GITHUB_REPOSITORY": "another/repository"}, False),
        ({"GITHUB_RUN_ATTEMPT": "2"}, False),
        ({"SIGNING_ENVIRONMENT": ""}, False),
        ({"DISTRIBUTION": "false", "SIGNING_ENVIRONMENT": ""}, True),
    ],
)
def test_distribution_plan_refuses_unreviewed_or_repeated_runs(
    tmp_path: Path,
    override: dict[str, str],
    accepted: bool,
) -> None:
    """Execute the actual release plan before any protected signer can run."""
    workflow = Path(__file__).parents[2] / ".github/workflows/managed-candidate.yml"
    document = cast(dict[str, object], yaml.safe_load(workflow.read_text()))
    jobs = cast(dict[str, dict[str, object]], document["jobs"])
    steps = cast(list[dict[str, object]], jobs["plan"]["steps"])
    output = tmp_path / "outputs"
    environment = (
        os.environ
        | {
            "DISTRIBUTION": "true",
            "SOURCE_REVISION": "a" * 40,
            "GITHUB_REF": "refs/heads/main",
            "GITHUB_EVENT_NAME": "workflow_dispatch",
            "GITHUB_REPOSITORY": "Foxlight-Foundation/skulk-capability-nodes",
            "GITHUB_RUN_ATTEMPT": "1",
            "GITHUB_RUN_ID": "123456789",
            "GITHUB_OUTPUT": str(output),
            "SIGNING_ENVIRONMENT": "protected-review",
        }
        | override
    )
    result = subprocess.run(
        ["bash", "-c", str(steps[0]["run"])],
        env=environment,
        capture_output=True,
        check=False,
    )
    assert (result.returncode == 0) is accepted, result.stderr.decode()
    if accepted:
        expected = (
            "foxlight" if environment["DISTRIBUTION"] == "true" else "qualification"
        )
        assert f"publisher={expected}\n" in output.read_text()
        assert "source-revision=" + "a" * 40 + "\n" in output.read_text()


@pytest.mark.parametrize("attempt", ["1", "2"])
def test_attempt_guard_runs_before_any_application_checkout(
    tmp_path: Path, attempt: str
) -> None:
    """A fresh runner can execute the guard without a capability directory."""
    workflow = Path(__file__).parents[2] / ".github/workflows/managed-build-runtime.yml"
    document = cast(dict[str, object], yaml.safe_load(workflow.read_text()))
    jobs = cast(dict[str, dict[str, object]], document["jobs"])
    steps = cast(list[dict[str, object]], jobs["build"]["steps"])
    guard = steps[0]
    assert guard["working-directory"] == "${{ github.workspace }}"
    assert not (tmp_path / "capability").exists()
    result = subprocess.run(
        ["bash", "-c", str(guard["run"])],
        cwd=tmp_path,
        env=os.environ | {"GITHUB_RUN_ATTEMPT": attempt},
        capture_output=True,
        check=False,
    )
    assert (result.returncode == 0) is (attempt == "1")
