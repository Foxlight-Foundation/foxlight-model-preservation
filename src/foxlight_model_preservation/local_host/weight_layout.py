"""Choose the indexed Transformers layout for ordinary Mistral saves.

This is a file-selection preference, never a claim that two weight payloads
are byte-identical. Explicit file lists and exact archives bypass it.
"""

from __future__ import annotations

import http.client
import re
import time
from concurrent.futures import ThreadPoolExecutor
from typing import cast

from ..hub import HubFile, HubSnapshot, git_blob_id
from ..operations import OperationControl
from ..signing import digest, strict_json
from .selection import hub_stream

CONSOLIDATED = "consolidated.safetensors"
_INDEX = "model.safetensors.index.json"
_PREFIX = 128 * 1024
_MAX_PARTS = 32

_NAMES = {
    "tok_embeddings": "model.embed_tokens",
    "output": "lm_head",
    "norm": "model.norm",
    "attention.wq": "self_attn.q_proj",
    "attention.wk": "self_attn.k_proj",
    "attention.wv": "self_attn.v_proj",
    "attention.wo": "self_attn.o_proj",
    "attention_norm": "input_layernorm",
    "ffn_norm": "post_attention_layernorm",
    "feed_forward.w1": "mlp.gate_proj",
    "feed_forward.w2": "mlp.down_proj",
    "feed_forward.w3": "mlp.up_proj",
}


def _name(name: str) -> str:
    match = re.fullmatch(r"(layers\.\d+\.)?([a-z0-9_.]+)\.weight", name)
    if not match:
        raise ValueError("unknown tensor")
    layer, suffix = match.groups()
    prefix = "model." + layer if layer else ""
    return prefix + _NAMES[suffix] + ".weight"


def _prefix(
    snapshot: HubSnapshot, item: HubFile, token: str | None, deadline: float
) -> bytes:
    control = OperationControl()
    control.limit_deadline(deadline)
    end = min(item.size_bytes, _PREFIX) - 1
    with hub_stream(
        snapshot.repository,
        snapshot.revision,
        item.path,
        control,
        deadline=deadline,
        token=token,
        byte_range=f"bytes=0-{end}",
    ) as stream:
        if stream.status == 206:
            if stream.getheader("Content-Range") != f"bytes 0-{end}/{item.size_bytes}":
                raise ValueError("unexpected range")
        elif stream.status != 200 or stream.getheader("Content-Length") != str(
            item.size_bytes
        ):
            raise ValueError("unexpected length")
        # Read only the metadata even if the server ignored Range.
        if item.path == _INDEX:
            data = stream.read(item.size_bytes)
            if len(data) != item.size_bytes or not (
                digest(data) == item.sha256
                if item.sha256
                else git_blob_id(data) == item.blob_id
            ):
                raise ValueError("index changed")
            return data
        first = stream.read(8)
        size = int.from_bytes(first, "little")
        if len(first) != 8 or not 0 < size <= end - 7:
            raise ValueError("unsupported header")
        header = stream.read(size)
        if len(header) != size:
            raise ValueError("incomplete header")
        return header


def _tensors(header: bytes, item: HubFile) -> dict[str, tuple[str, tuple[int, ...]]]:
    raw = strict_json(header)
    if not isinstance(raw, dict):
        raise ValueError("missing header")
    tensors: dict[str, tuple[str, tuple[int, ...]]] = {}
    spans: list[tuple[int, int]] = []
    for name, value in raw.items():
        if name == "__metadata__":
            continue
        if not isinstance(value, dict):
            raise ValueError("missing tensor descriptor")
        dtype, shape, offsets = (
            value.get("dtype"),
            value.get("shape"),
            value.get("data_offsets"),
        )
        if (
            not isinstance(dtype, str)
            or dtype not in {"BF16", "F16", "F32"}
            or not isinstance(shape, list)
            or not 1 <= len(shape) <= 4
            or not all(type(dim) is int and 0 < dim < 2**32 for dim in shape)
            or not isinstance(offsets, list)
            or len(offsets) != 2
            or not all(type(n) is int for n in offsets)
        ):
            raise ValueError("unsupported tensor")
        start, end = cast(list[int], offsets)
        dims = tuple(cast(list[int], shape))
        length = 4 if dtype == "F32" else 2
        for dim in dims:
            length *= dim
        if end - start != length:
            raise ValueError("invalid tensor size")
        spans.append((start, end))
        tensors[name] = (dtype, dims)
    cursor = 0
    for start, end in sorted(spans):
        if start != cursor:
            raise ValueError("invalid tensor offsets")
        cursor = end
    if not tensors or cursor + len(header) + 8 != item.size_bytes:
        raise ValueError("incomplete tensor file")
    return tensors


def preferred_files(
    snapshot: HubSnapshot, paths: list[str], token: str | None
) -> list[str]:
    """Omit only Mistral's alternate layout after checking the complete indexed set."""
    if (
        not snapshot.repository.lower().startswith("mistralai/")
        or CONSOLIDATED not in paths
        or _INDEX not in paths
    ):
        return paths
    selected = set(paths)
    weights = {item.path for item in snapshot.files if item.is_weight}
    parts = weights - {CONSOLIDATED}
    if (
        not 2 <= len(parts) <= _MAX_PARTS
        or not weights <= selected
        or parts
        != {
            f"model-{n:05d}-of-{len(parts):05d}.safetensors"
            for n in range(1, len(parts) + 1)
        }
    ):
        return paths
    items = {
        item.path: item for item in snapshot.files if item.path in weights | {_INDEX}
    }
    if (
        _INDEX not in items
        or CONSOLIDATED not in items
        or not 0 < items[_INDEX].size_bytes <= _PREFIX
        or not all(
            items[name].sha256 and items[name].size_bytes > 8 for name in weights
        )
    ):
        return paths
    deadline = time.monotonic() + 10
    try:
        index = strict_json(_prefix(snapshot, items[_INDEX], token, deadline))
        mapping = index.get("weight_map") if isinstance(index, dict) else None
        if not isinstance(mapping, dict) or not mapping:
            return paths

        def read(name: str) -> tuple[str, dict[str, tuple[str, tuple[int, ...]]]]:
            item = items[name]
            return name, _tensors(_prefix(snapshot, item, token, deadline), item)

        with ThreadPoolExecutor(max_workers=4) as pool:
            layouts = dict(pool.map(read, sorted(weights)))
        combined = layouts.pop(CONSOLIDATED)
        indexed = {
            key: value
            for name, tensors in layouts.items()
            for key, value in tensors.items()
            if mapping.get(key) == name
        }
        if len(indexed) != len(mapping) or len(indexed) != sum(
            map(len, layouts.values())
        ):
            return paths
        if (
            len(combined) != len(indexed)
            or {_name(k): v for k, v in combined.items()} != indexed
        ):
            return paths
    except (KeyError, ValueError, OSError, http.client.HTTPException):
        return paths
    return [path for path in paths if path != CONSOLIDATED]
