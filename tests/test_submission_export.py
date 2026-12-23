import csv

from bd_master.exports.submission_export import export_submissions


def test_submission_export_includes_qualified_company_and_approved_contacts(tmp_path):
    destination = tmp_path / "exports" / "qualified.csv"
    submissions = [{
        "company_id": "co-1",
        "name": "Example Market Maker",
        "website": "https://example.com",
        "pipeline": "market_making_hft",
        "status": "QUALIFIED_HIGH",
        "opportunity_score": 82.5,
        "evidence_confidence": 91.0,
        "evaluated_at": "2026-12-23T10:00:00+00:00",
        "decision_maker_count": 1,
        "contacts": [{
            "full_name": "Alex Example",
            "role": "Head of Trading",
            "source_url": "https://example.com/team",
            "email": "alex@example.com",
            "publicly_listed": True,
        }],
    }]

    result = export_submissions(submissions, destination)

    assert result == destination
    with destination.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 1
    assert rows[0]["company_name"] == "Example Market Maker"
    assert rows[0]["pipeline"] == "market_making_hft"
    assert rows[0]["decision_maker_count"] == "1"
    assert "Alex Example" in rows[0]["decision_makers_json"]


def test_submission_export_creates_header_for_empty_list(tmp_path):
    destination = tmp_path / "empty.csv"
    export_submissions([], destination)
    with destination.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    assert rows[0][0] == "company_id"
    assert len(rows) == 1
