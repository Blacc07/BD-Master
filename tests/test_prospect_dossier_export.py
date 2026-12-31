import json

import pytest

from bd_master.exports.prospect_dossier_export import export_prospect_dossiers


def queue():
    return {
        "record_type": "MULTICHAIN_TOKEN_RESEARCH_REVIEW_QUEUE",
        "candidates": [
            {"prospect_dossier": {
                "record_type": "BD_MASTER_PROSPECT_RESEARCH_DOSSIER",
                "lead_status": "RESEARCH_ONLY_REVIEW_REQUIRED",
                "qualification_usable": False,
                "candidate": {"name": "Example", "network": "eip155:1"},
            }},
            {"prospect_dossier": {
                "record_type": "BD_MASTER_PROSPECT_RESEARCH_DOSSIER",
                "lead_status": "RESEARCH_ONLY_REVIEW_REQUIRED",
                "qualification_usable": False,
                "candidate": {"name": "Other", "network": "solana"},
            }},
        ],
    }


def test_export_writes_one_review_only_dossier_per_line(tmp_path):
    path = export_prospect_dossiers(queue(), tmp_path / "out" / "dossiers.jsonl")
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 2
    assert {row["candidate"]["network"] for row in rows} == {"eip155:1", "solana"}
    assert all(row["qualification_usable"] is False for row in rows)
    assert all(row["lead_status"] == "RESEARCH_ONLY_REVIEW_REQUIRED" for row in rows)


def test_export_rejects_non_queue_input(tmp_path):
    with pytest.raises(ValueError, match="multi-chain token research review queue"):
        export_prospect_dossiers({}, tmp_path / "out.jsonl")


def test_export_fails_closed_if_dossier_is_marked_qualified(tmp_path):
    data = queue()
    data["candidates"][0]["prospect_dossier"]["qualification_usable"] = True
    with pytest.raises(ValueError, match="unqualified and review-only"):
        export_prospect_dossiers(data, tmp_path / "out.jsonl")
