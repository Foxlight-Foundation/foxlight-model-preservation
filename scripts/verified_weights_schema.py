"""Emit the RFC-003 wire schema from the implementation's public models."""

import json
from pathlib import Path

from pydantic import TypeAdapter

from foxlight_model_preservation.pmf_models import PMFProfile
from foxlight_model_preservation.signing import Envelope
from foxlight_model_preservation.verifier import (
    DerivationReceipt,
    PublisherRelease,
    RuntimeAdmissionReceipt,
    RuntimeTrustPolicy,
)


def schema() -> dict[str, object]:
    """Include the version and mode requirements enforced when reading wire JSON."""
    models = TypeAdapter(
        PublisherRelease
        | DerivationReceipt
        | RuntimeTrustPolicy
        | RuntimeAdmissionReceipt
        | Envelope
        | PMFProfile
    )
    result = models.json_schema()
    result["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    result["title"] = "Open Verified Weights Standard · Draft 0.1"
    definitions = result["$defs"]
    for name in ("PublisherRelease", "DerivationReceipt", "RuntimeAdmissionReceipt"):
        definitions[name]["required"].append("schema_version")
    definitions["RuntimeTrustPolicy"]["required"] = ["schema_version", "mode"]
    definitions["PMFProfile"]["properties"]["profile_id"]["const"] = "pmf.verify.v1"
    definitions["PMFProfile"]["properties"]["required"]["const"] = False
    definitions["PMFProfile"]["properties"]["documents"]["maxItems"] = 33
    return result


if __name__ == "__main__":
    target = Path(__file__).resolve().parents[1] / "docs/schemas/VerifiedWeightsV1.json"
    target.write_bytes((json.dumps(schema(), indent=2, sort_keys=True) + "\n").encode())
