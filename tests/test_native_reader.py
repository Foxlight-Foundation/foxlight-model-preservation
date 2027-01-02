"""Bind a native reader to both installed packages and their source revision."""

import hashlib
import io
import json
import py_compile
import runpy
from pathlib import Path
from zipfile import ZipFile

import pytest

check_bundle = runpy.run_path(
    str(Path(__file__).parents[1] / "scripts/qualify_native_reader.py")
)["check_bundle"]


def test_native_reader_requires_matching_source_archive_and_installed_files(tmp_path):
    revision = "a" * 40
    archive = tmp_path / "library.zip"
    resources = tmp_path / "app"
    site = resources / "site-packages"
    files = []

    def add_wheel(bundle, package):
        relative = package + "/__init__.py"
        path = site / relative
        path.parent.mkdir(parents=True)
        path.write_bytes(b"# fixture")
        files.append(path)
        data = io.BytesIO()
        with ZipFile(data, "w") as wheel:
            wheel.writestr(relative, path.read_bytes())
        bundle.writestr(package + ".whl", data.getvalue())
        return {
            "project": package.replace("_", "-"),
            "version": "1.0.0",
            "source_revision": revision,
            "wheel": package + ".whl",
            "wheel_sha256": hashlib.sha256(data.getvalue()).hexdigest(),
        }

    with ZipFile(archive, "w") as bundle:
        library = add_wheel(bundle, "foxlight_preservation_library")
        core = add_wheel(bundle, "foxlight_model_preservation")
        library["components"] = [core]
        bundle.writestr("INSTALL.json", json.dumps(library))
    receipt = {
        "schema_version": "sovereign.windows-build.v1",
        "software": library,
        "inputs": {
            "version": library["version"],
            "library": {
                "source_revision": revision,
                "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
            },
        },
    }
    (resources / "build-receipt.json").write_text(json.dumps(receipt))
    assert (
        check_bundle(resources, archive, revision)["core_sha256"]
        == core["wheel_sha256"]
    )
    with pytest.raises(ValueError, match="revision"):
        check_bundle(resources, archive, "b" * 40)
    for path in files:
        path.write_bytes(b"# stale")
        with pytest.raises(ValueError, match="differs from wheel"):
            check_bundle(resources, archive, revision)
        cached = Path(
            py_compile.compile(
                str(path),
                doraise=True,
                invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH,
            )
        )
        path.write_bytes(b"# fixture")
        with pytest.raises(ValueError, match="inventory"):
            check_bundle(resources, archive, revision)
        cached.unlink()
    archive.write_bytes(b"different archive")
    with pytest.raises(ValueError, match="unexpected native Library"):
        check_bundle(resources, archive, revision)
