from pathlib import Path


def test_daily_discovery_runs_company_domain_research_and_owner_delivery():
    workflow = Path(".github/workflows/daily-discovery.yml").read_text(encoding="utf-8")
    assert "Discover company domains and research first-party service evidence" in workflow
    assert "python -m bd_master research-discovered-company-domains" in workflow
    assert "--web-search --research-domains --persist" in workflow
    assert "--limit 20 --max-queries 12 --search-results-per-query 10" in workflow
    assert "Deliver company service-research candidates to owner Telegram" in workflow
    assert "scripts/send_telegram_company_prospects.py" in workflow
    assert "BD_MASTER_TELEGRAM_BOT_TOKEN: ${{ secrets.BD_MASTER_TELEGRAM_BOT_TOKEN }}" in workflow
    assert "BD_MASTER_TELEGRAM_CHAT_ID: ${{ secrets.BD_MASTER_TELEGRAM_CHAT_ID }}" in workflow


def test_company_domain_reports_are_included_in_encrypted_run_artifact():
    workflow = Path(".github/workflows/daily-discovery.yml").read_text(encoding="utf-8")
    for filename in (
        "company-domain-prospect-report.json",
        "company-telegram-delivery-report.json",
    ):
        assert filename in workflow

    assert workflow.index("Deliver company service-research candidates to owner Telegram") < workflow.index(
        "Research exact-address multichain markets"
    )
