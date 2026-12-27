import csv
import sqlite3

import pytest

from bd_master.telegram_handoff import deliver_csv, format_lead


def _csv(path, rows):
    fields = ["opportunity_id", "company_name", "website", "service_name", "status",
              "evidence_confidence", "service_fit_score", "next_action",
              "decision_maker_candidates_json", "service_recommendation_json"]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def test_format_lead_requires_opportunity_id():
    with pytest.raises(ValueError, match="opportunity_id"):
        format_lead({"company_name": "Example"})


def test_format_lead_explicitly_disallows_outreach():
    message = format_lead({"opportunity_id": "opp-1", "company_name": "Example"})
    assert "HUMAN REVIEW REQUIRED" in message
    assert "Outreach authorized: NO" in message


def test_delivery_is_idempotent_for_same_group(tmp_path):
    csv_path = tmp_path / "leads.csv"
    db_path = tmp_path / "state.sqlite3"
    _csv(csv_path, [{"opportunity_id": "opp-1", "company_name": "Example"}])
    messages = []

    def sender(token, chat_id, message):
        messages.append((chat_id, message))

    first = deliver_csv(csv_path, db_path, token="test-token", chat_id="-100123", sender=sender, pause_seconds=0)
    second = deliver_csv(csv_path, db_path, token="test-token", chat_id="-100123", sender=sender, pause_seconds=0)

    assert first == {"sent": 1, "skipped": 0}
    assert second == {"sent": 0, "skipped": 1}
    assert len(messages) == 1
    with sqlite3.connect(db_path) as connection:
        assert connection.execute("SELECT count(*) FROM telegram_delivery_log").fetchone()[0] == 1


def test_delivery_rejects_csv_without_opportunity_id(tmp_path):
    csv_path = tmp_path / "leads.csv"
    csv_path.write_text("company_name\nExample\n", encoding="utf-8")
    with pytest.raises(ValueError, match="opportunity_id"):
        deliver_csv(csv_path, tmp_path / "state.sqlite3", token="x", chat_id="y", pause_seconds=0)
