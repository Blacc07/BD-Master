import json

from scripts.summarize_autonomous_errors import summarize


def test_summary_exposes_stage_and_safe_error_category_without_raw_details(tmp_path):
    report = tmp_path / "run.json"
    report.write_text(json.dumps({
        "errors": [
            "web_discovery: HTTPError: 429 Too Many Requests at https://private.example/search?token=secret",
            "research: TimeoutError: company-domain timeout",
            {
                "company_id": "private-company-id",
                "pipeline": "MARKET_MAKING_HFT",
                "error": "ValueError: private company name and source URL",
            },
        ]
    }), encoding="utf-8")

    result = summarize(report)

    assert result == [
        {"stage": "web_discovery", "error_type": "HTTPError", "category": "RATE_LIMIT"},
        {"stage": "research", "error_type": "TimeoutError", "category": "TIMEOUT"},
        {"stage": "qualification", "error_type": "ValueError", "category": "UNCLASSIFIED"},
    ]
    serialized = json.dumps(result)
    assert "private.example" not in serialized
    assert "secret" not in serialized
    assert "private-company-id" not in serialized
    assert "private company name" not in serialized


def test_summary_handles_unclassified_errors_without_leaking_message(tmp_path):
    report = tmp_path / "run.json"
    report.write_text(json.dumps({"errors": ["unknown-stage: CustomFailure: private details"]}), encoding="utf-8")

    result = summarize(report)

    assert result == [
        {"stage": "orchestration", "error_type": "OtherError", "category": "UNCLASSIFIED"}
    ]
