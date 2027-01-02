"""Run installed reader checks with a staged app's own isolated interpreter."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile


def check_bundle(resources: Path, archive: Path, revision: str) -> dict[str, str]:
    """Bind installed application files to the selected Library and Core wheels."""
    receipt = json.loads((resources / "build-receipt.json").read_bytes())
    inputs = receipt["inputs"]
    pin = inputs["library"]
    data = archive.read_bytes()
    if hashlib.sha256(data).hexdigest() != pin["sha256"]:
        raise ValueError("unexpected native Library archive")
    with ZipFile(io.BytesIO(data)) as bundle:
        library = json.loads(bundle.read("INSTALL.json"))
        (core,) = library["components"]
        if not (
            library == receipt["software"]
            and inputs["version"] == library["version"]
            and library["project"] == "foxlight-preservation-library"
            and core["project"] == "foxlight-model-preservation"
            and pin["source_revision"]
            == library["source_revision"]
            == core["source_revision"]
            == revision
        ):
            raise ValueError("unexpected native reader revision or receipt")
        site = resources / "site-packages"
        if site.resolve() != site:
            raise ValueError("external site-packages")
        for component, package in (
            (library, "foxlight_preservation_library"),
            (core, "foxlight_model_preservation"),
        ):
            wheel = bundle.read(component["wheel"])
            if hashlib.sha256(wheel).hexdigest() != component["wheel_sha256"]:
                raise ValueError("unexpected native wheel digest")
            with ZipFile(io.BytesIO(wheel)) as files:
                # -B suppresses writes but Python still loads existing caches.
                # Require the exact source-only package tree before any imports.
                expected = {
                    name
                    for name in files.namelist()
                    if name.startswith(package + "/") and not name.endswith("/")
                }
                root = site / package
                if root.is_symlink() or f"{package}/__init__.py" not in expected:
                    raise ValueError(f"invalid package root for {package}")
                actual = set()
                for path in root.rglob("*"):
                    if path.is_symlink():
                        raise ValueError(f"unexpected link in {package}")
                    if path.is_file():
                        actual.add(path.relative_to(site).as_posix())
                if actual != expected or any(
                    name.lower().endswith((".pyc", ".pyo")) for name in actual
                ):
                    raise ValueError(
                        f"unexpected installed file inventory for {package}"
                    )
                for name in expected:
                    if (site / name).read_bytes() != files.read(name):
                        raise ValueError(f"installed app differs from wheel at {name}")
    return {
        "source_revision": revision,
        "core_sha256": core["wheel_sha256"],
        "library_sha256": library["wheel_sha256"],
        "profile": receipt["schema_version"],
    }


_PROBE = """
import json, runpy, sys
from importlib.util import find_spec
from pathlib import Path
site, script, result = sys.argv[1:]
sys.path.insert(0, site)
for package in ("foxlight_model_preservation", "foxlight_preservation_library"):
    spec = find_spec(package)
    if not spec or Path(spec.origin).resolve() != Path(site, package, "__init__.py"):
        raise RuntimeError("reader must load from installed app")
runpy.run_path(script)["qualify_reader"](json.loads(result))
"""


def qualify_native_reader(resources: Path, archive: Path, revision: str) -> None:
    """Exercise the installed runtime outside the checkout without writing caches."""
    resources = resources.resolve()
    result = check_bundle(resources, archive, revision)
    runtime = (
        resources / "python" / ("python.exe" if os.name == "nt" else "bin/python3")
    )
    if not runtime.resolve().is_relative_to(resources):
        raise ValueError("external interpreter")
    with TemporaryDirectory(prefix="native-reader-") as folder:
        subprocess.run(  # noqa: S603 - fixed arguments to the installed app runtime
            [
                str(runtime),
                "-I",
                "-B",
                "-c",
                _PROBE,
                str(resources / "site-packages"),
                str(Path(__file__).resolve().with_name("qualify_installed_reader.py")),
                json.dumps(result),
            ],
            cwd=folder,
            check=True,
            timeout=180,
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resources", type=Path, required=True)
    parser.add_argument("--library-archive", type=Path, required=True)
    parser.add_argument("--revision", required=True)
    args = parser.parse_args()
    qualify_native_reader(args.resources, args.library_archive, args.revision)
