import csv

from bd_master.__main__ import build_parser, normalize_argv
from bd_master.exports.signal_export import export_signals


def test_review_cli_parses_list_and_promotion_commands():
    parser = build_parser()
    listing = parser.parse_args(["review", "--db", "queue.sqlite3", "list", "--state", "NEW"])
    assert listing.command == "review"
    assert listing.review_command == "list"
    assert listing.db == "queue.sqlite3"
    assert listing.state == "NEW"

    promotion = parser.parse_args([
        "review", "promote", "signal-1",
        "--company-name", "Example",
        "--website", "https://example.com",
        "--evidence-url", "https://example.com/about",
        "--evidence-excerpt", "Official company profile",
        "--actor", "reviewer",
    ])
    assert promotion.review_command == "promote"
    assert promotion.signal_id == "signal-1"
    assert promotion.actor == "reviewer"


def test_signal_csv_export_includes_provenance_and_review_state(tmp_path):
    destination = export_signals([{
        "signal_id": "signal-1",
        "pipeline": "crypto_payments",
        "review_state": "NEW",
        "source_name": "Example feed",
        "publisher": "Publisher",
        "title": "Stablecoin payments",
        "summary": "Merchant payment article",
        "article_url": "https://publisher.example/article",
        "feed_url": "https://publisher.example/rss",
        "published_at": "2026-12-22T10:00:00Z",
        "matched_terms": ["stablecoin", "merchant"],
        "observed_at": "2026-12-22T11:00:00+00:00",
        "review_notes": None,
        "company_id": None,
    }], tmp_path / "exports" / "queue.csv")
    with destination.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["article_url"] == "https://publisher.example/article"
    assert rows[0]["review_state"] == "NEW"
    assert rows[0]["matched_terms"] == "stablecoin; merchant"



def test_legacy_discovery_invocation_is_preserved():
    assert normalize_argv(["--db", "leads.sqlite3"]) == ["discover", "--db", "leads.sqlite3"]
    assert normalize_argv(["--pipeline", "crypto_payments"]) == ["discover", "--pipeline", "crypto_payments"]
    assert normalize_argv(["review", "list"]) == ["review", "list"]



def test_evidence_and_qualification_cli_commands_parse():
    parser = build_parser()
    evidence = parser.parse_args([
        "evidence", "--db", "leads.sqlite3", "add", "company-1",
        "--pipeline", "crypto_payments",
        "--source-name", "Official docs",
        "--source-url", "https://example.com/product",
        "--claim", "crypto_payment_product_or_infrastructure",
        "--excerpt", "The company provides stablecoin settlement.",
        "--actor", "analyst",
    ])
    assert evidence.command == "evidence"
    assert evidence.evidence_command == "add"
    assert evidence.pipeline == "crypto_payments"

    qualification = parser.parse_args([
        "qualify", "company-1", "--pipeline", "crypto_payments", "--actor", "analyst"
    ])
    assert qualification.command == "qualify"
    assert qualification.company_id == "company-1"



def test_public_contact_cli_parses_add_and_list():
    parser = build_parser()
    add = parser.parse_args([
        "contact", "--db", "leads.sqlite3", "add", "company-1",
        "--full-name", "Alex Example",
        "--role", "Head of Trading",
        "--source-url", "https://example.com/team",
        "--actor", "analyst",
    ])
    assert add.command == "contact"
    assert add.contact_command == "add"
    assert add.full_name == "Alex Example"
    listing = parser.parse_args(["contact", "list", "company-1"])
    assert listing.contact_command == "list"
