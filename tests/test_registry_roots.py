"""Packaged registry roots: refresh from the newest, anchor proofs at the first."""

import base64
from datetime import UTC, datetime, timedelta

import pytest
from securesystemslib.signer import CryptoSigner
from test_cards_proofs import Repository
from test_local_owner import accepted_catalog
from tuf.api.exceptions import DownloadHTTPError
from tuf.api.metadata import Metadata, Root
from tuf.ngclient.fetcher import FetcherInterface

from foxlight_model_preservation.local_host.catalog import VIRTUAL_URL, RegistryCatalog
from foxlight_model_preservation.models import PreservationError
from foxlight_model_preservation.registry_proof import (
    packaged_registry_roots,
    registry_root_version,
)
from foxlight_model_preservation.signing import digest


def _successor(repository, signers, *, expires):
    """Return root version 2 for ``signers``, vouched for by the version 1 keys."""
    successor = Repository.new_root(2, signers)
    successor.signed.expires = expires
    successor.signatures.clear()
    for signer in (*signers, *repository.signers):
        successor.sign(signer, append=True)
    return successor


def test_packaged_registry_roots_are_a_consecutive_signed_chain():
    roots = [Metadata[Root].from_bytes(data) for data in packaged_registry_roots()]
    assert [root.signed.version for root in roots] == list(range(1, len(roots) + 1))
    assert len(roots) >= 2
    for previous, successor in zip(roots, roots[1:], strict=False):
        previous.signed.verify_delegate(
            "root", successor.signed_bytes, successor.signatures
        )
        successor.signed.verify_delegate(
            "root", successor.signed_bytes, successor.signatures
        )


def test_default_catalog_refreshes_from_newest_and_anchors_at_first(tmp_path):
    roots = packaged_registry_roots()
    catalog = RegistryCatalog(tmp_path / "registry")
    assert catalog.anchor == roots[0]
    assert catalog.bootstrap == roots[-1]
    assert catalog.known_roots == roots
    explicit = RegistryCatalog(tmp_path / "private", anchor=roots[0])
    assert (explicit.anchor, explicit.bootstrap, explicit.known_roots) == (
        roots[0],
        roots[0],
        (),
    )


def test_known_roots_refuse_a_substituted_successor():
    repository = Repository()
    genuine_signers = [CryptoSigner.generate_ed25519()]
    genuine = _successor(
        repository, genuine_signers, expires=repository.root.signed.expires
    )
    known = (repository.root.to_bytes(), genuine.to_bytes())
    repository.root_chain = (genuine.to_bytes(),)
    repository.refresh(signers=genuine_signers)
    assert repository.verify(known_roots=known).report.versions.root == 2

    # A retired root key signs an alternative version 2 for an attacker key.
    attacker = [CryptoSigner.generate_ed25519()]
    forged = _successor(repository, attacker, expires=repository.root.signed.expires)
    repository.root_chain = (forged.to_bytes(),)
    repository.refresh(signers=attacker)
    assert repository.verify().report.versions.root == 2
    with pytest.raises(PreservationError, match="substitutes a known root"):
        repository.verify(known_roots=known)
    assert registry_root_version(forged.to_bytes()) == 2
    with pytest.raises(PreservationError, match="integer version"):
        registry_root_version(b'{"signed": {}}')


def test_fresh_refresh_from_a_later_packaged_root_keeps_proofs_on_the_first(
    tmp_path, monkeypatch
):
    _catalog, repo, _data = accepted_catalog(tmp_path)
    later = datetime.now(UTC) + timedelta(days=365)
    successors = [CryptoSigner.generate_ed25519()]
    successor = _successor(repo, successors, expires=later)
    repo.refresh(signers=successors, expires=datetime.now(UTC) + timedelta(days=1))
    first, second = repo.root.to_bytes(), successor.to_bytes()
    routes = {
        "metadata/timestamp.json": repo.timestamp.to_bytes(),
        "metadata/3.snapshot.json": repo.snapshot.to_bytes(),
        "metadata/4.targets.json": repo.targets.to_bytes(),
        "targets/v1/" + digest(repo.target) + ".catalog.json": repo.target,
    }

    class MemoryFetcher(FetcherInterface):
        def __init__(self, *args):
            pass

        def _fetch(self, url):
            path = url.removeprefix(VIRTUAL_URL)
            if path not in routes:
                raise DownloadHTTPError("not found", 404)
            yield routes[path]

    monkeypatch.setattr(
        "foxlight_model_preservation.local_host.catalog.RegistryFetcher", MemoryFetcher
    )
    monkeypatch.setattr(
        "foxlight_model_preservation.local_host.catalog.packaged_registry_roots",
        lambda: (first, second),
    )
    catalog = RegistryCatalog(tmp_path / "fresh-catalog")
    assert catalog.refresh()["total"] == 1
    # A refresh that starts at version 2 never stores version 1 in root_history.
    assert not (catalog.cache / "metadata/root_history/1.root.json").exists()
    _raw, proof = catalog.snapshot()
    assert proof.anchor_sha256 == digest(first)
    assert proof.root_chain == (base64.b64encode(second).decode(),)
    catalog.verify_current(proof, repo.card.card_id)
