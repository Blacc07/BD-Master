from pathlib import Path


def test_daily_discovery_keeps_token_project_identity_boundary():
    workflow = Path(".github/workflows/daily-discovery.yml").read_text(encoding="utf-8")
    assert "Discover tokens and research project weaknesses without company identity" in workflow
    assert "Deliver reviewable project prospects to owner Telegram" in workflow
    assert "research-discovered-company-domains" not in workflow
    assert "company-prospects" not in workflow
    assert "group: bd-master-production-state" in workflow


def test_company_discovery_runs_domain_research_and_owner_delivery_separately():
    workflow = Path(".github/workflows/company-discovery.yml").read_text(encoding="utf-8")
    assert "Discover company domains and research first-party service evidence" in workflow
    assert "python -m bd_master research-discovered-company-domains" in workflow
    assert "--limit 20 --max-queries 12 --search-results-per-query 10" in workflow
    assert "--web-search --research-domains --persist" in workflow
    assert "Deliver company service-research candidates to owner Telegram" in workflow
    assert "scripts/send_telegram_company_prospects.py" in workflow
    assert "BD_MASTER_TELEGRAM_BOT_TOKEN: ${{ secrets.BD_MASTER_TELEGRAM_BOT_TOKEN }}" in workflow
    assert "BD_MASTER_TELEGRAM_CHAT_ID: ${{ secrets.BD_MASTER_TELEGRAM_CHAT_ID }}" in workflow
    assert "group: bd-master-production-state" in workflow


def test_company_reports_are_encrypted_before_artifact_publication():
    workflow = Path(".github/workflows/company-discovery.yml").read_text(encoding="utf-8")
    for filename in (
        "company-domain-prospect-report.json",
        "company-telegram-delivery-report.json",
        "company-report-sha256.txt",
    ):
        assert filename in workflow
    encryption = workflow.index("Encrypt company research reports for public-repository storage")
    artifact = workflow.index("Publish encrypted lead report artifact")
    assert encryption < artifact
    assert "bd-master-encrypted-company-reports" in workflow
    assert "BD_MASTER_REPORT_ENCRYPTION_KEY" in workflow
    assert "BD_MASTER_PRODUCTION_STATE_KEY" in workflow
