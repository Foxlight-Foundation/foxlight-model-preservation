"""Find ranks visible model identities before incidental references."""

from test_cards_proofs import body
from test_local_owner import accepted_catalog

from foxlight_model_preservation.cards import create_card, identity_json
from foxlight_model_preservation.search_rank import holding_match
from foxlight_model_preservation.signing import digest, encode_record
from foxlight_model_preservation.storage import atomic_bytes, directory


def test_registry_search_ranks_before_pagination_and_ignores_reviewer(tmp_path):
    catalog, repo, _ = accepted_catalog(tmp_path)
    image = repo.card.card["image"]
    image["components"][0]["repository"] = "example/Qwen3-encoder"
    cards = [
        create_card({**repo.card.card, "model_id": "example/Picture", "image": image}),
        create_card({**body(), "model_id": "example/HTDemucs"}),
        create_card({**body(), "model_id": "example/Renamed", "family": "qwen3"}),
        create_card({**body(), "model_id": "example/Distill-Qwen"}),
        *[
            create_card({**body(), "model_id": f"example/Qwen-{i:02}"})
            for i in range(25)
        ],
        create_card(
            {**body(), "model_id": "example/Qwen", "storage_size": {"in_bytes": 99999}}
        ),
    ]
    repo.card = cards[0]
    repo.target = identity_json(
        {
            "cards": [item.model_dump(mode="json") for item in cards],
            "card_metadata": {
                item.card_id: {
                    "provenance": "community",
                    "capability_claims": [{"reviewer_model": "review/Qwen"}],
                }
                for item in cards
            },
        }
    )
    repo.refresh()
    with directory(catalog.cache) as root:
        identity = digest(repo.target)
        atomic_bytes(root, f"catalogs/{identity}.json", repo.target)
        atomic_bytes(root, f"proofs/{identity}.json", encode_record(repo.proof()))
        atomic_bytes(root, "accepted.json", identity_json({"catalog_id": identity}))
    first = catalog.search("  QwEn ")
    assert first["total"] == 29
    assert first["next_offset"] == 24
    last = catalog.search("qwen", offset=24)
    rows = first["results"] + last["results"]
    assert [item["search_match"] for item in rows] == [
        "exact",
        *(["prefix"] * 25),
        "contains",
        "family",
        "component",
    ]
    assert rows[0]["name"] == "Qwen"
    assert rows[-1]["matched_component"] == "tokenizer"
    assert not any(item["name"] == "HTDemucs" for item in rows)
    assert catalog.search("reviewer_model")["total"] == 0
    assert catalog.search("HTDemucs")["total"] == 1
    assert catalog.search("model.bin")["total"] == 1


def test_mirror_component_is_not_a_model_name():
    assert holding_match(["qwen"], "Small", "example/Qwen3") == "prefix"
    assert holding_match(["qwen"], "Small", "example/Distill-Qwen3") == "contains"
    assert (
        holding_match(["qwen"], "Image (Qwen encoder + VAE)", "ex/Image") == "component"
    )


def test_only_named_backbone_fields_are_searchable_in_claims(tmp_path):
    catalog, _, _ = accepted_catalog(
        tmp_path,
        companion=False,
        catalog_metadata={
            "capability_claims": [
                {
                    "reviewer_model": "review/Unrelated",
                    "details": {
                        "text_backbone": "qwen3_5_moe_text",
                        "evidence": "Unrelated",
                    },
                }
            ]
        },
    )
    assert catalog.search("unrelated")["total"] == 0
    (row,) = catalog.search("qwen")["results"]
    assert row["search_match"] == "component"
    assert row["matched_component"] == "text backbone"


def test_music_encoder_is_related_not_a_primary_model(tmp_path):
    catalog, _, _ = accepted_catalog(
        tmp_path,
        companion=False,
        metadata={
            "music": {
                "family": "ace_step_1_5",
                "lyrics": "optional",
                "min_seconds": 10,
                "max_seconds": 120,
                "native": {
                    "text_encoder": {
                        "artifact_bundle": {
                            "files": [{"path": "Qwen3-Embedding/config.json"}]
                        }
                    }
                },
            }
        },
    )
    (row,) = catalog.search("qwen")["results"]
    assert row["search_match"] == "component"
    assert row["matched_component"] == "text encoder"


def test_quantization_choices_cross_pages_but_not_repositories(tmp_path):
    catalog, repo, _ = accepted_catalog(tmp_path)
    cards = [
        create_card(
            {
                **body(),
                "model_id": f"example/{name}",
                "gguf_file": f"model-Q{i}.gguf",
                "quantization": f"Q{i}",
                "storage_size": {"in_bytes": i + 1},
            },
            alias=f"example/{name}-Q{i}",
        )
        for i in range(26)
        for name in (["Qwen", "Qwen-Other"] if i == 25 else ["Qwen"])
    ]
    repo.card = cards[0]
    repo.target = identity_json(
        {
            "cards": [c.model_dump(mode="json") for c in cards],
            "card_metadata": {c.card_id: {"provenance": "community"} for c in cards},
        }
    )
    repo.refresh()
    with directory(catalog.cache) as root:
        identity = digest(repo.target)
        atomic_bytes(root, f"catalogs/{identity}.json", repo.target)
        atomic_bytes(root, f"proofs/{identity}.json", encode_record(repo.proof()))
        atomic_bytes(root, "accepted.json", identity_json({"catalog_id": identity}))
    page = catalog.search("Qwen", ready_only=True)
    assert page["next_offset"] == 24
    choices = [
        x for row in page["results"] for x in row.get("quantization_choices", [])
    ]
    assert [x["card_id"] for x in choices] == [cards[24].card_id, cards[25].card_id]
    assert len(identity_json(page["results"])) <= 58000
    assert (
        catalog.search("Qwen", offset=24)["results"][0]["card_id"] == cards[24].card_id
    )
