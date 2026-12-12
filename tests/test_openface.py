"""Offline OpenFace interoperability using synthetic metadata and no peers."""

import hashlib
import json
import socket

import pytest
from test_pirateface_find import bencode

from foxlight_model_preservation.cli import Arguments, argument_parser, run
from foxlight_model_preservation.models import PreservationError
from foxlight_model_preservation.openface import inspect_openface
from foxlight_model_preservation.signing import digest

REPO = "example/demo"
REV = "a" * 40
PIECE = 262144


def _example(paths=("config.json", "tokenizer.json")):
    rows = []
    tree = {}
    files = []
    for index, path in enumerate(paths):
        data = bytes([index])
        parts = path.split("/")
        rows.append({"length": 1, "path": parts})
        node = tree
        for part in parts:
            node = node.setdefault(part, {})
        node[""] = {"length": 1, "pieces root": hashlib.sha256(data).digest()}
        files.append(
            {
                "path": path,
                "size_bytes": 1,
                "sha256": digest(data),
                "pieces_root": digest(data),
            }
        )
        if index + 1 < len(paths):
            rows.append(
                {"length": PIECE - 1, "path": [".pad", str(PIECE - 1)], "attr": "p"}
            )
    info = {
        "name": "example--demo@" + REV[:12],
        "files": rows,
        "file tree": tree,
        "piece length": PIECE,
        "pieces": b"x" * 20 * len(paths),
        "meta version": 2,
    }
    model = {
        "schema_version": "openface.manifest.v1",
        "repo_type": "model",
        "repo_id": REPO,
        "revision": REV,
        "files": files,
        "total_size_bytes": len(paths),
        "piece_length": PIECE,
    }
    return model, info


def _encode(model, info):
    body = bencode(info)
    model["infohash_v1"] = hashlib.sha1(body, usedforsecurity=False).hexdigest()
    model["infohash_v2"] = digest(body)
    return json.dumps({"manifest": model}).encode(), bencode(
        {"info": info, "url-list": ["https://never.invalid/"], "piece layers": {}}
    )


def _inspect(model, info, **changes):
    entry, meta = _encode(model, info)
    model.update(changes)
    if changes:
        entry = json.dumps({"manifest": model}).encode()
    return inspect_openface(entry, meta, repository=REPO, revision=REV)


def test_inspect_offline_never_infers_trust(tmp_path, monkeypatch):
    entry, meta = _encode(*_example())
    (tmp_path / "entry.json").write_bytes(entry)
    (tmp_path / "archive.torrent").write_bytes(meta)
    monkeypatch.setattr(socket, "socket", lambda *_a, **_kw: pytest.fail("network"))
    args = argument_parser().parse_args(
        [
            "openface-inspect",
            REPO,
            "--revision",
            REV,
            "--entry",
            str(tmp_path / "entry.json"),
            "--metainfo",
            str(tmp_path / "archive.torrent"),
        ],
        namespace=Arguments(),
    )
    result = run(args)
    assert result["file_count"] == 2 and result["total_bytes"] == 2
    assert result["authority"] == "none"
    assert result["metainfo_sha256"] == digest(meta)
    assert result["entry_sha256"] == digest(entry)
    assert not any(
        result[k]
        for k in (
            "native_table_checked",
            "file_bytes_checked",
            "witness_signatures_checked",
            "peer_network_started",
            "sharing_started",
        )
    )


def test_real_native_reader_agrees_without_a_session(monkeypatch):
    engine = pytest.importorskip("libtorrent")
    monkeypatch.setattr(engine, "session", lambda *_: pytest.fail("session"))
    result = inspect_openface(
        *_encode(*_example()), repository=REPO, revision=REV, native=True
    )
    assert result["native_table_checked"] is True


@pytest.mark.parametrize(
    "changes",
    [
        {"repo_id": "other/demo"},
        {"revision": REV[:12] + "b" * 28},
        {"repo_type": "dataset"},
        {"subset": "en"},
        {"part_index": 1, "part_total": 3},
        {"include_prefixes": ["en"]},
        {"infohash_v1": "b" * 40},
        {"infohash_v2": "c" * 64},
        {"total_size_bytes": 3},
        {"schema_version": "openface.manifest.v2"},
        {"piece_length": 0},
    ],
)
def test_refuse_different_selections_and_hashes(changes):
    with pytest.raises(PreservationError):
        _inspect(*_example(), **changes)


@pytest.mark.parametrize(
    "paths",
    [
        ("A", "a"),
        ("X/y", "x/z"),
        ("a", "a/b"),
        ("../a",),
        ("COM1",),
        ("a", "a"),
        (".pad/a",),
        ("z", "a"),
        ("a//b",),
        ("e\u0301",),
    ],
)
def test_reject_ambiguous_file_layouts(paths):
    with pytest.raises(PreservationError):
        _inspect(*_example(paths))


def test_reject_blank_or_duplicate_envelope():
    entry, meta = _encode(*_example())
    for raw in (b"{}", b'{"manifest":{},' + entry[1:]):
        with pytest.raises(PreservationError):
            inspect_openface(raw, meta, repository=REPO, revision=REV)


@pytest.mark.parametrize(
    "change", ["padding", "tree", "link", "length", "root", "piece", "name"]
)
def test_even_matching_infohashes_cannot_hide_table_disagreement(change):
    model, info = _example()
    if change == "padding":
        info["files"][1]["length"] -= 1
    elif change == "tree":
        del info["file tree"]["config.json"]
    elif change == "link":
        info["files"][0]["attr"] = "l"
    elif change == "length":
        info["files"][0]["length"] = 2
    elif change == "root":
        model["files"][0]["pieces_root"] = "b" * 64
    elif change == "piece":
        info["pieces"] = b""
    else:
        info["name"] = "example--other@" + REV[:12]
    with pytest.raises(PreservationError):
        _inspect(model, info)


def test_zero_byte_files_and_nested_paths():
    model, info = _example(("config.json", "nested/empty", "tokenizer.json"))
    model["total_size_bytes"] -= 1
    model["files"][1].update(size_bytes=0, sha256=digest(b""), pieces_root="")
    info["file tree"]["nested"]["empty"][""] = {"length": 0}
    info["files"][2]["length"] = 0
    del info["files"][3]
    info["pieces"] = b"a" * 40
    assert _inspect(model, info)["file_count"] == 3


def test_piece_layer_must_match_its_root():
    model, info = _example(("weights",))
    size = PIECE * 2 + 1
    model["total_size_bytes"] = size
    leaves = [hashlib.sha256(bytes([v])).digest() for v in range(3)]

    def pair(x, y):
        return hashlib.sha256(x + y).digest()

    padding = bytes(32)
    for _ in range(4):
        padding = pair(padding, padding)
    root = pair(pair(leaves[0], leaves[1]), pair(leaves[2], padding))
    model["files"][0].update(size_bytes=size, pieces_root=root.hex())
    info["pieces"] = b"x" * 60
    info["file tree"]["weights"][""] = {"length": size, "pieces root": root}
    info["files"][0]["length"] = size
    entry, _ = _encode(model, info)

    def layered(data):
        return (
            b"d4:info"
            + bencode(info)
            + b"12:piece layersd"
            + bencode(root)
            + bencode(data)
            + b"ee"
        )

    layer = b"".join(leaves)
    assert (
        inspect_openface(entry, layered(layer), repository=REPO, revision=REV)[
            "total_bytes"
        ]
        == size
    )
    for wrong in (layer[:-1], layer[::-1]):
        with pytest.raises(PreservationError, match="piece_layers"):
            inspect_openface(entry, layered(wrong), repository=REPO, revision=REV)


def test_one_object_cannot_have_two_layouts():
    model, info = _example()
    model["files"][1]["sha256"] = model["files"][0]["sha256"]
    with pytest.raises(PreservationError, match="conflicting_object"):
        _inspect(model, info)


def test_tracker_change_preserves_both_transport_ids_and_changes_evidence_digest():
    entry, metainfo = _encode(*_example())
    first = inspect_openface(entry, metainfo, repository=REPO, revision=REV)
    alternate = b"d8:announce" + bencode("https://example.invalid/") + metainfo[1:]
    second = inspect_openface(entry, alternate, repository=REPO, revision=REV)
    for key in ("infohash_v1", "infohash_v2"):
        assert first[key] == second[key]
    assert first["metainfo_sha256"] != second["metainfo_sha256"]
