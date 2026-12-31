"""The CLI never falls back to a v1 proof when given PQ requirements."""

from datetime import UTC, datetime

import pytest
from test_registry_pq import HybridRepository

from foxlight_model_preservation.cli import Arguments, argument_parser, run
from foxlight_model_preservation.signing import digest, encode_record


def test_offline_registry_proof_cli(tmp_path):
    repo = HybridRepository(now=datetime.now(UTC))

    def save(name, data):
        path = tmp_path / name
        path.write_bytes(data)
        return str(path)

    def invoke(*args):
        return run(argument_parser().parse_args(args, namespace=Arguments()))

    base = [
        "--root",
        save("root", repo.root.to_bytes()),
        "--card-id",
        repo.card.card_id,
    ]
    pin = ["--pq-root", save("pq-root", repo.pq_root)]
    companions = []
    for i, (name, data) in enumerate(repo.companions.items()):
        companions.extend(["--pq-companion", name + "=" + save(str(i), data)])
    path = tmp_path / "hybrid.json"
    create = [
        "proof-create",
        *base,
        "--timestamp",
        save("timestamp", repo.timestamp.to_bytes()),
        "--snapshot",
        save("snapshot", repo.snapshot.to_bytes()),
        "--targets",
        save("targets", repo.targets.to_bytes()),
        "--target",
        save("target", repo.target),
        "--target-path",
        repo.path,
        "--output",
        str(path),
        "--pq-policy",
        save("policy", repo.policy),
    ]
    for opts in [
        companions,
        [*pin, *companions[:-2]],
        [*pin, *companions[:-2], *companions[:2]],
        [*pin, *companions, "--minimum-policy-version", "8"],
    ]:
        with pytest.raises(ValueError):
            invoke(*create, *opts)
        assert not path.exists()
    report = invoke(*create, *pin, *companions)
    assert path.read_bytes() == encode_record(repo.hybrid_proof())
    assert report["pq_policy_version"] == 7
    assert report["pq_policy_sha256"] == digest(repo.policy)
    verify = ["proof-verify", *base, "--proof", str(path)]
    checked = invoke(*verify, *pin, "--minimum-policy-version", "7")
    assert datetime.fromisoformat(checked.pop("checked_at")) >= datetime.fromisoformat(
        report.pop("checked_at")
    )
    assert checked == report
    for opts in [
        [],
        [*pin, "--historical"],
        [*pin, "--minimum-policy-version", "8"],
        [*pin, "--minimum-policy-version", "0"],
    ]:
        with pytest.raises(ValueError):
            invoke(*verify, *opts)
    path.write_bytes(encode_record(repo.proof()))
    assert "pq_policy_version" not in invoke(*verify)
    with pytest.raises(ValueError):
        invoke(*verify, *pin)
    with pytest.raises(ValueError):
        invoke(*verify, "--minimum-policy-version", "1")
