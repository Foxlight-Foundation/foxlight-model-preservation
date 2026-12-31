"""Preservation can carry hybrid source evidence through a PMF conversion."""

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey

from foxlight_model_preservation.archives import reattest_archive
from foxlight_model_preservation.models import (
    TRUST_V1,
    TRUST_V2,
    PreservationError,
    SignatureMinimums,
    TrustProfile,
)
from foxlight_model_preservation.pmf import sign_pmf_manifest, verify_pmf
from foxlight_model_preservation.pmf_preservation import (
    SOURCE_KEYS_DOCUMENT,
    export_preservation,
    import_preservation,
    inspect_preservation_pmf,
    read_source_key_candidates,
)
from foxlight_model_preservation.signing import encode_record, public_record
from foxlight_model_preservation.storage import manifest_path, pack


def _hybrid_trust(ed, pq):
    return TrustProfile(
        schema_version=TRUST_V2,
        keys=(public_record(ed), public_record(pq)),
        threshold=1,
        minimum_signatures=SignatureMinimums.model_validate(
            {"ed25519": 1, "ml-dsa-65": 1}
        ),
        as_of="2026-10-19T00:00:00Z",
    )


@pytest.mark.parametrize("source_version", [TRUST_V1, TRUST_V2])
def test_hybrid_conversion_preserves_source_evidence(tmp_path, capture, source_version):
    source, identity, candidates = capture.store, capture.identity, capture.trust
    if source_version == TRUST_V2:
        source = tmp_path / "dual"
        keys = (capture.key, MLDSA65PrivateKey.generate())
        candidates = _hybrid_trust(*keys)
        identity = pack(capture.recipe, capture.sources, source, keys)
        assert identity == capture.identity
    original = (source / manifest_path(identity)).read_bytes()
    converter = (Ed25519PrivateKey.generate(), MLDSA65PrivateKey.generate())
    trust = _hybrid_trust(*converter)
    store = tmp_path / "pmf"
    converted = import_preservation(
        source,
        identity,
        capture.trust,
        store,
        converter,
        source_key_candidates=candidates,
    )
    manifest = verify_pmf(store, converted.output_identity, trust)
    assert read_source_key_candidates(manifest, encode_record(candidates)) == candidates
    with pytest.raises(PreservationError, match="differ from PMF document"):
        read_source_key_candidates(manifest, encode_record(trust))
    assert (
        inspect_preservation_pmf(manifest, original, source_trust=capture.trust)[0]
        == identity
    )
    restored = tmp_path / "restored"
    export_preservation(
        store,
        converted.output_identity,
        trust,
        restored,
        source_trust=capture.trust,
        expected_source_manifest_id=identity,
    )
    assert (restored / manifest_path(identity)).read_bytes() == original
    assert (restored / "source-key-candidates.json").read_bytes() == encode_record(
        candidates
    )


@pytest.mark.parametrize("declared_version", [TRUST_V1, TRUST_V2])
def test_export_refuses_mislabeled_candidates(tmp_path, capture, declared_version):
    source = tmp_path / "dual"
    keys = (capture.key, MLDSA65PrivateKey.generate())
    identity = pack(capture.recipe, capture.sources, source, keys)
    candidates = _hybrid_trust(*keys) if declared_version == TRUST_V1 else capture.trust
    store = tmp_path / "pmf"
    converted = import_preservation(
        source, identity, capture.trust, store, keys, source_key_candidates=candidates
    )
    manifest = verify_pmf(store, converted.output_identity, capture.trust)
    documents = tuple(
        doc.model_copy(update={"schema_version": declared_version})
        if doc.document_id == SOURCE_KEYS_DOCUMENT
        else doc
        for doc in manifest.documents
    )
    new_id, signed = sign_pmf_manifest(
        manifest.model_copy(update={"documents": documents}), keys
    )
    (store / manifest_path(new_id)).write_bytes(signed)
    restored = tmp_path / "restored"
    with pytest.raises(PreservationError, match="schema version mismatch"):
        export_preservation(
            store,
            new_id,
            capture.trust,
            restored,
            source_trust=capture.trust,
            expected_source_manifest_id=identity,
        )
    assert not restored.exists()


def test_candidate_algorithm_minimum_applies_to_original_envelope(tmp_path, capture):
    store = tmp_path / "pmf"
    keys = (capture.key, MLDSA65PrivateKey.generate())
    with pytest.raises(PreservationError, match="threshold"):
        import_preservation(
            capture.store,
            capture.identity,
            capture.trust,
            store,
            keys,
            source_key_candidates=_hybrid_trust(*keys),
        )
    assert not store.exists()


def test_reattest_pmf_keeps_embedded_v1_evidence(tmp_path, capture):
    store = tmp_path / "pmf"
    original = (capture.store / manifest_path(capture.identity)).read_bytes()
    converted = import_preservation(
        capture.store,
        capture.identity,
        capture.trust,
        store,
        (capture.key,),
        source_key_candidates=capture.trust,
    )
    identity = converted.output_identity
    before = verify_pmf(store, identity, capture.trust)
    pq = MLDSA65PrivateKey.generate()
    target = _hybrid_trust(capture.key, pq)
    assert (
        reattest_archive(store, identity, capture.trust, (pq,), target_trust=target)
        == before
    )
    assert verify_pmf(store, identity, target) == before
    restored = tmp_path / "restored"
    export_preservation(
        store,
        identity,
        target,
        restored,
        source_trust=capture.trust,
        expected_source_manifest_id=capture.identity,
    )
    assert (restored / manifest_path(capture.identity)).read_bytes() == original
    assert (restored / "source-key-candidates.json").read_bytes() == encode_record(
        capture.trust
    )
