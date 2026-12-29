"""CLI commands for Open Verified Weights (PMF-Verify v1 & Verify-Before-Load v1)."""

from __future__ import annotations

import argparse
import getpass
from collections.abc import Callable
from pathlib import Path

from pydantic import JsonValue

from .models import MAX_METADATA_BYTES, PreservationError
from .operations import OperationControl
from .signing import load_key
from .storage import atomic_bytes, directory
from .verifier import (
    DEFAULT_ENVELOPE_RELPATH,
    DEFAULT_MERKLE_CHUNK_BYTES,
    DerivationParent,
    DerivationReceipt,
    PublisherRelease,
    RuntimeAdmissionReceipt,
    TransformKind,
    build_file_entries,
    load_runtime_policy,
    serialize_receipt,
    sign_derivation_receipt,
    sign_publisher_release,
    verify_for_runtime,
)

VERIFY_COMMANDS = (
    "release-sign",
    "derivation-sign",
    "verify-runtime",
)

_TRANSFORM_KINDS: tuple[TransformKind, ...] = (
    "quantization",
    "format-conversion",
    "fine-tune",
    "adapter",
    "merge",
    "distillation",
)


class VerifyArguments:
    """Typed parser fields for verified-weights CLI subcommands."""

    command: str
    verify_model_dir: Path
    verify_publisher_id: str
    verify_converter_id: str
    verify_model_name: str
    verify_version: str
    verify_license_id: str
    verify_parent_manifest_id: str
    verify_parent_publisher_id: str
    verify_transform_kind: TransformKind
    verify_transform_tool: str
    verify_merkle: bool = False
    verify_chunk_size: int = DEFAULT_MERKLE_CHUNK_BYTES
    verify_output: Path | None = None
    verify_parent_envelopes: list[Path] | None = None
    verify_pmf_capture_id: str | None = None
    verify_policy: Path
    verify_envelope: Path | None = None
    verify_expected_manifest_id: str | None = None
    key: Path
    passphrase_file: Path | None = None
    unencrypted: bool = False


def _read_bounded(path: Path) -> bytes:
    with path.open("rb") as stream:
        data = stream.read(MAX_METADATA_BYTES + 1)
    if len(data) > MAX_METADATA_BYTES:
        raise PreservationError("input exceeds metadata size limit")
    return data


def _resolve_password(arguments: VerifyArguments) -> bytes | None:
    if arguments.unencrypted:
        return None
    if arguments.passphrase_file is not None:
        supplied = _read_bounded(arguments.passphrase_file).rstrip(b"\r\n")
        if not supplied:
            raise PreservationError("passphrase file must not be empty")
        return supplied
    password = getpass.getpass("Key passphrase: ")
    if not password:
        raise PreservationError("an encrypted key needs a nonempty passphrase")
    return password.encode("utf-8")


def _add_key_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--key", type=Path, required=True)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--passphrase-file", type=Path)
    group.add_argument(
        "--unencrypted",
        action="store_true",
        help="explicit local/test key without passphrase protection",
    )


def register_verify_commands(
    add_parser: Callable[..., argparse.ArgumentParser],
) -> None:
    """Register open verified-weights signing and Verify-Before-Load subcommands."""
    release = add_parser(
        "release-sign",
        help="sign a model directory as a publisher release",
    )
    release.add_argument(
        "--model-dir", dest="verify_model_dir", type=Path, required=True
    )
    release.add_argument("--publisher-id", dest="verify_publisher_id", required=True)
    release.add_argument("--model-name", dest="verify_model_name", required=True)
    release.add_argument("--version", dest="verify_version", required=True)
    release.add_argument("--license-id", dest="verify_license_id", required=True)
    release.add_argument("--output", dest="verify_output", type=Path, default=None)
    release.add_argument(
        "--merkle",
        dest="verify_merkle",
        action="store_true",
        help="include a sha256-merkle-v1 chunk tree root",
    )
    release.add_argument(
        "--chunk-size",
        dest="verify_chunk_size",
        type=int,
        default=DEFAULT_MERKLE_CHUNK_BYTES,
    )
    _add_key_flags(release)

    derivation = add_parser(
        "derivation-sign",
        help="sign a derived/quantized model directory with a parent release claim",
    )
    derivation.add_argument(
        "--model-dir", dest="verify_model_dir", type=Path, required=True
    )
    derivation.add_argument("--converter-id", dest="verify_converter_id", required=True)
    derivation.add_argument("--model-name", dest="verify_model_name", required=True)
    derivation.add_argument(
        "--parent-manifest-id", dest="verify_parent_manifest_id", required=True
    )
    derivation.add_argument(
        "--parent-publisher-id", dest="verify_parent_publisher_id", required=True
    )
    derivation.add_argument(
        "--transform-kind",
        dest="verify_transform_kind",
        choices=_TRANSFORM_KINDS,
        required=True,
    )
    derivation.add_argument(
        "--transform-tool", dest="verify_transform_tool", required=True
    )
    derivation.add_argument("--license-id", dest="verify_license_id", required=True)
    derivation.add_argument("--output", dest="verify_output", type=Path, default=None)
    derivation.add_argument(
        "--merkle",
        dest="verify_merkle",
        action="store_true",
        help="include a sha256-merkle-v1 chunk tree root",
    )
    derivation.add_argument(
        "--chunk-size",
        dest="verify_chunk_size",
        type=int,
        default=DEFAULT_MERKLE_CHUNK_BYTES,
    )
    _add_key_flags(derivation)

    verify = add_parser(
        "verify-runtime",
        help="verify a model directory under Verify-Before-Load v1 runtime policy",
    )
    verify.add_argument(
        "--model-dir", dest="verify_model_dir", type=Path, required=True
    )
    verify.add_argument("--policy", dest="verify_policy", type=Path, required=True)
    verify.add_argument(
        "--parent-envelope",
        dest="verify_parent_envelopes",
        type=Path,
        action="append",
        help="signed parent release, repeated in receipt order for a derivation",
    )
    verify.add_argument(
        "--pmf-capture-id",
        dest="verify_pmf_capture_id",
        help="select PMF-Verify evidence from this exact restored PMF capture",
    )
    verify.add_argument("--envelope", dest="verify_envelope", type=Path, default=None)
    verify.add_argument(
        "--expected-manifest-id",
        dest="verify_expected_manifest_id",
        default=None,
    )


def _write_envelope(model_dir: Path, output: Path | None, envelope: bytes) -> Path:
    if output is not None:
        with directory(output.parent, create=True) as parent_fd:
            atomic_bytes(parent_fd, output.name, envelope)
        return output
    with directory(model_dir) as root_fd:
        atomic_bytes(root_fd, DEFAULT_ENVELOPE_RELPATH, envelope)
    return model_dir / DEFAULT_ENVELOPE_RELPATH


def run_verify_command(
    arguments: VerifyArguments, control: OperationControl
) -> dict[str, JsonValue]:
    """Dispatch release-sign, derivation-sign, and verify-runtime commands."""
    if arguments.command == "release-sign":
        files = build_file_entries(
            arguments.verify_model_dir,
            include_merkle=arguments.verify_merkle,
            chunk_size=arguments.verify_chunk_size,
            control=control,
        )
        release = PublisherRelease(
            model_name=arguments.verify_model_name,
            publisher_id=arguments.verify_publisher_id,
            version=arguments.verify_version,
            license_id=arguments.verify_license_id,
            files=files,
        )
        key = load_key(arguments.key, _resolve_password(arguments))
        manifest_id, envelope = sign_publisher_release(release, (key,))
        written = _write_envelope(
            arguments.verify_model_dir, arguments.verify_output, envelope
        )
        return {
            "manifest_id": manifest_id,
            "authority_class": "publisher-release",
            "publisher_id": release.publisher_id,
            "envelope_path": str(written),
            "file_count": len(files),
            "total_bytes": sum(entry.size for entry in files),
            "merkle_enabled": arguments.verify_merkle,
        }

    if arguments.command == "derivation-sign":
        files = build_file_entries(
            arguments.verify_model_dir,
            include_merkle=arguments.verify_merkle,
            chunk_size=arguments.verify_chunk_size,
            control=control,
        )
        derivation = DerivationReceipt(
            model_name=arguments.verify_model_name,
            converter_id=arguments.verify_converter_id,
            parents=(
                DerivationParent(
                    manifest_id=arguments.verify_parent_manifest_id,
                    publisher_id=arguments.verify_parent_publisher_id,
                ),
            ),
            transform_kind=arguments.verify_transform_kind,
            transform_tool=arguments.verify_transform_tool,
            license_id=arguments.verify_license_id,
            files=files,
        )
        key = load_key(arguments.key, _resolve_password(arguments))
        manifest_id, envelope = sign_derivation_receipt(derivation, (key,))
        written = _write_envelope(
            arguments.verify_model_dir, arguments.verify_output, envelope
        )
        return {
            "manifest_id": manifest_id,
            "authority_class": "derivation-receipt",
            "converter_id": derivation.converter_id,
            "parent_manifest_id": arguments.verify_parent_manifest_id,
            "envelope_path": str(written),
            "file_count": len(files),
            "total_bytes": sum(entry.size for entry in files),
            "merkle_enabled": arguments.verify_merkle,
        }

    try:
        policy = load_runtime_policy(_read_bounded(arguments.verify_policy))
    except (ValueError, OSError):
        return serialize_receipt(
            RuntimeAdmissionReceipt(
                allowed=False,
                mode="enforce",
                decision="deny",
                reason_code="policy_unavailable",
                detail="cannot load or validate the runtime trust policy",
                authority_class="none",
            )
        )
    receipt = verify_for_runtime(
        arguments.verify_model_dir,
        policy,
        envelope_path=arguments.verify_envelope,
        parent_envelopes=tuple(arguments.verify_parent_envelopes or ()),
        pmf_capture_id=arguments.verify_pmf_capture_id,
        expected_manifest_id=arguments.verify_expected_manifest_id,
        control=control,
    )
    return serialize_receipt(receipt)
