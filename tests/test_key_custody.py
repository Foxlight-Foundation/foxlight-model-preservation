"""Disposable local signing identities and generation failure boundaries."""

import json
import os
import secrets

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from foxlight_model_preservation import key_custody
from foxlight_model_preservation.key_custody import (
    create_identity,
    load_identity,
    rotate_identity,
    signing_session,
)
from foxlight_model_preservation.models import PreservationError
from foxlight_model_preservation.signing import (
    encode_record,
    public_record,
    sign_manifest,
    verify_manifest,
)
from foxlight_model_preservation.storage import WriterBusy, manifest_path


def _password():
    return secrets.token_hex(24).encode()


def test_independent_hybrid_roles_and_rotation_keep_old_evidence(tmp_path, capture):
    root = tmp_path / "identities"
    first, second, third = _password(), _password(), _password()
    old = create_identity(root, "capture", first)
    publisher = create_identity(root, "publisher", second)
    original = verify_manifest(
        (capture.store / manifest_path(capture.identity)).read_bytes(),
        capture.trust,
        capture.identity,
    )
    signed = encode_record(sign_manifest(original, old.keys))
    files = {p: p.read_bytes() for p in (root / old.generation).iterdir()}
    assert len(files) == 3
    for path, data in files.items():
        if path.suffix == ".pem":
            assert data.startswith(b"-----BEGIN ENCRYPTED PRIVATE KEY-----")
        assert first not in data
        if os.name != "nt":
            assert not path.stat().st_mode & 0o077
    assert "keys=" not in repr(old) and first.decode() not in repr(old)
    assert old.trust.threshold == 2
    assert old.trust.minimum_signatures.model_dump() == {"ed25519": 1, "ml-dsa-65": 1}
    with pytest.raises(PreservationError, match="threshold"):
        verify_manifest(signed, publisher.trust, capture.identity)

    current = rotate_identity(
        root, "capture", first, expected_generation=old.generation, new_password=third
    )
    assert current.generation != old.generation
    assert len({k.key_id for i in (old, current, publisher) for k in i.trust.keys}) == 6
    assert all(p.read_bytes() == data for p, data in files.items())
    assert verify_manifest(signed, old.trust, capture.identity) == original
    assert load_identity(root, "capture", third).trust == current.trust
    assert load_identity(root, "publisher", second).trust == publisher.trust
    with pytest.raises(PreservationError, match="cannot unlock") as error:
        load_identity(root, "capture", first)
    assert first.decode() not in str(error.value)
    with pytest.raises(PreservationError, match="not current"):
        rotate_identity(root, "capture", third, expected_generation=old.generation)
    with pytest.raises(PreservationError, match="already exists"):
        create_identity(root, "capture", third)


def test_legacy_requires_independent_trust_and_never_crosses_roles(tmp_path, capture):
    root = tmp_path / "identities"
    password = _password()
    legacy = {"legacy_key": capture.key, "legacy_trust": capture.trust}
    for invalid in (
        {"legacy_key": capture.key},
        {"legacy_trust": capture.trust},
        {**legacy, "legacy_key": Ed25519PrivateKey.generate()},
    ):
        with pytest.raises(PreservationError, match="independent"):
            create_identity(root, "capture", password, **invalid)
    assert not root.exists()
    initial = create_identity(root, "capture", password, **legacy)
    assert public_record(initial.keys[0]) == capture.trust.keys[0]
    with pytest.raises(PreservationError, match="already used"):
        create_identity(root, "publisher", password, **legacy)
    rotate_identity(root, "capture", password, expected_generation=initial.generation)
    with pytest.raises(PreservationError, match="already used"):
        create_identity(root, "publisher", password, **legacy)


def test_bad_input_or_missing_history_never_regenerates(tmp_path):
    root = tmp_path / "identities"
    password = _password()
    with pytest.raises(PreservationError, match="role"):
        create_identity(root, "../capture", password)
    with pytest.raises(PreservationError, match="nonempty"):
        create_identity(root, "publisher", b"")
    assert not root.exists()
    first = create_identity(root, "publisher", password)
    with pytest.raises(PreservationError, match="nonempty"):
        rotate_identity(
            root,
            "publisher",
            password,
            expected_generation=first.generation,
            new_password=b"",
        )
    with pytest.raises(PreservationError, match="cannot unlock"):
        rotate_identity(
            root, "publisher", _password(), expected_generation=first.generation
        )
    assert load_identity(root, "publisher", password).generation == first.generation
    (root / "identities.json").unlink()
    with pytest.raises(PreservationError, match="history"):
        create_identity(root, "publisher", password)


@pytest.mark.parametrize("fail_at", ["ml-dsa-65.pem", "identities.json"])
def test_failed_rotation_keeps_previous_generation(tmp_path, monkeypatch, fail_at):
    root = tmp_path / "identities"
    password = _password()
    current = create_identity(root, "capture", password)
    write = key_custody.atomic_bytes

    def interrupted(fd, name, data):
        if name == fail_at:
            raise OSError("interrupted")
        write(fd, name, data)

    monkeypatch.setattr(key_custody, "atomic_bytes", interrupted)
    with pytest.raises(OSError, match="interrupted"):
        rotate_identity(
            root, "capture", password, expected_generation=current.generation
        )
    assert load_identity(root, "capture", password).generation == current.generation


def test_current_key_substitution_and_missing_files_never_fall_back(tmp_path):
    root = tmp_path / "identities"
    password = _password()
    old = create_identity(root, "capture", password)
    new = rotate_identity(root, "capture", password, expected_generation=old.generation)
    current = root / new.generation / "ed25519.pem"
    current.write_bytes((root / old.generation / "ed25519.pem").read_bytes())
    with pytest.raises(PreservationError, match="differ"):
        load_identity(root, "capture", password)
    current.unlink()
    with pytest.raises(FileNotFoundError):
        load_identity(root, "capture", password)


def test_signing_session_fences_rotation_and_refuses_stale_generation(tmp_path):
    root = tmp_path / "identities"
    password = _password()
    first = create_identity(root, "capture", password)
    with signing_session(
        root, "capture", password, expected_generation=first.generation
    ) as active:
        assert active.trust == first.trust
        with pytest.raises(WriterBusy):
            rotate_identity(
                root, "capture", password, expected_generation=first.generation
            )
    rotate_identity(root, "capture", password, expected_generation=first.generation)
    with pytest.raises(PreservationError, match="not current"):
        with signing_session(
            root, "capture", password, expected_generation=first.generation
        ):
            pytest.fail("stale identity was unlocked")


def test_reported_failure_after_index_swap_preserves_new_generation(
    tmp_path, monkeypatch
):
    root = tmp_path / "identities"
    password = _password()
    current = create_identity(root, "publisher", password)
    write = key_custody.atomic_bytes

    def interrupted(fd, name, data):
        write(fd, name, data)
        if name == "identities.json":
            raise OSError("directory sync failed")

    monkeypatch.setattr(key_custody, "atomic_bytes", interrupted)
    with pytest.raises(OSError, match="directory sync"):
        rotate_identity(
            root, "publisher", password, expected_generation=current.generation
        )
    assert load_identity(root, "publisher", password).generation != current.generation
    assert (root / current.generation / "trust.json").read_bytes() == encode_record(
        current.trust
    )


@pytest.mark.skipif(os.name == "nt", reason="POSIX group permission bits")
def test_refuse_exposed_storage_or_key(tmp_path):
    root = tmp_path / "identities"
    root.mkdir(mode=0o700)
    root.chmod(0o750)
    password = _password()
    with pytest.raises(PreservationError, match="private"):
        create_identity(root, "capture", password)
    root.chmod(0o700)
    current = create_identity(root, "capture", password)
    (root / current.generation / "ml-dsa-65.pem").chmod(0o640)
    with pytest.raises(PreservationError, match="cannot unlock"):
        load_identity(root, "capture", password)


def test_partial_history_restore_blocks_legacy_reuse(tmp_path, capture):
    root = tmp_path / "identities"
    password = _password()
    legacy = {"legacy_key": capture.key, "legacy_trust": capture.trust}
    first = create_identity(root, "capture", password, **legacy)
    rotate_identity(root, "capture", password, expected_generation=first.generation)
    index = root / "identities.json"
    history = json.loads(index.read_bytes())
    history["generations"].pop(0)
    index.write_text(json.dumps(history))
    with pytest.raises(PreservationError, match="incomplete signing history"):
        create_identity(root, "publisher", password, **legacy)
