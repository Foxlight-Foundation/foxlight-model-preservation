"""Build an optional isolated test driver from immutable OpenFace sources.

This downloads development sources/dependencies only after an explicit choice.
It never starts a peer, installs a runtime/service, or publishes an artifact.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

OPENFACE_REVISION = "9f08b54b074d5fda180979219d8cdb173f6b5544"
GO_VERSION = "go1.27.5"


def build(destination: Path, go: str) -> Path:
    """Build into a fresh owned directory and retain a content-addressed receipt."""
    destination = destination.resolve()
    destination.mkdir(mode=0o700)
    environment = dict(os.environ)
    for name in (
        "GOFLAGS",
        "GOTOOLCHAIN",
        "GOWORK",
        "GOENV",
        "GOPRIVATE",
        "GONOPROXY",
        "GONOSUMDB",
        "GOINSECURE",
    ):
        environment.pop(name, None)
    environment.update(
        GOTOOLCHAIN="local",
        GOWORK="off",
        GOENV="off",
        GOPROXY="https://proxy.golang.org",
        GOSUMDB="sum.golang.org",
        CGO_ENABLED="0",
    )

    def run(arguments: list[str], cwd: Path) -> str:
        return subprocess.check_output(  # noqa: S603 - explicit executables, no shell
            arguments, cwd=cwd, env=environment, text=True
        ).strip()

    executable = shutil.which(go)
    if executable is None:
        raise ValueError("the explicitly selected Go executable was not found")
    version = run([executable, "env", "GOVERSION"], destination)
    if version != GO_VERSION:
        raise ValueError(f"conformance build requires {GO_VERSION}")
    source = destination / "source"
    source.mkdir()
    run(["git", "init", "--quiet"], source)
    run(
        [
            "git",
            "-c",
            "http.version=HTTP/1.1",
            "fetch",
            "--depth=1",
            "https://github.com/openface-ai/openface.git",
            OPENFACE_REVISION,
        ],
        source,
    )
    run(["git", "checkout", "--detach", "FETCH_HEAD"], source)
    if run(["git", "rev-parse", "HEAD"], source) != OPENFACE_REVISION:
        raise ValueError("OpenFace source revision differs")
    helper = Path(__file__).resolve().parent.parent / "tests/native/openface"
    target = source / "cmd/sovereign-conformance"
    target.mkdir()
    shutil.copyfile(helper / "main.go", target / "main.go")
    shutil.copyfile(helper / "isolated.go", source / "pkg/p2p/sovereign_conformance.go")
    binary = destination / (
        "openface-conformance.exe" if os.name == "nt" else "openface-conformance"
    )
    run(
        [
            executable,
            "build",
            "-mod=readonly",
            "-trimpath",
            "-buildvcs=false",
            "-o",
            str(binary),
            "./cmd/sovereign-conformance",
        ],
        source,
    )
    run([executable, "mod", "verify"], source)
    sources = {
        name: hashlib.sha256((helper / name).read_bytes()).hexdigest()
        for name in ("main.go", "isolated.go")
    }
    receipt = {
        "schema_version": "sovereign.openface.conformance-build.v1",
        "upstream_revision": OPENFACE_REVISION,
        "go_version": version,
        "go_mod_sha256": hashlib.sha256((source / "go.mod").read_bytes()).hexdigest(),
        "go_sum_sha256": hashlib.sha256((source / "go.sum").read_bytes()).hexdigest(),
        "sources": sources,
        "binary": binary.name,
        "binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
    }
    shutil.copyfile(source / "LICENSE", destination / "OPENFACE-LICENSE.txt")
    (destination / "BUILD.json").write_text(
        json.dumps(receipt, sort_keys=True, separators=(",", ":")) + "\n"
    )
    return binary


def main() -> None:
    """Require explicit development source downloads; never launch the result."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--go", required=True)
    parser.add_argument("--allow-source-download", action="store_true")
    arguments = parser.parse_args()
    if not arguments.allow_source_download:
        parser.error("building requires --allow-source-download")
    binary = build(arguments.directory, arguments.go)
    print("Local test build only; not an upstream attestation or installed runtime.")
    print(binary)


if __name__ == "__main__":
    main()
