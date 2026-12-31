from bd_master.research import company_payment_prospecting as research


def test_payment_research_reports_platform_fit_without_buyer_intent(monkeypatch):
    def fake_fetch(website, **kwargs):
        return {
            "candidate_pages_attempted": 2,
            "pages": {"payment_infrastructure": [
                {"observation": {
                    "purpose": "payment_infrastructure",
                    "source_url": website + "/payments",
                    "page_title": "Payments",
                    "text": "Our online checkout supports card payments and bank transfers for merchants.",
                    "retrieved_at": "2026-12-30T10:00:00+00:00",
                }},
                {"observation": {
                    "purpose": "payment_infrastructure",
                    "source_url": website + "/crypto",
                    "page_title": "Digital Assets",
                    "text": "Our crypto payment gateway processes stablecoin payments for merchants.",
                    "retrieved_at": "2026-12-30T10:00:00+00:00",
                }},
            ]},
        }

    monkeypatch.setattr(research, "fetch_discovered_research_pages", fake_fetch)
    report = research.research_company_payment_opportunities([{
        "company_name": "Example Co", "official_website": "https://example.org",
    }])
    company = report["companies"][0]
    assert company["payment_platform_activity_candidate"] is True
    assert company["crypto_payment_support_observed"] is True
    assert company["crypto_payment_integration_fit_candidate"] is False
    assert company["qualification_effect"] == "NONE"
    assert company["qualification_usable"] is False
    assert "potential_crypto_payment_buyer" not in company


def test_payment_research_keeps_companies_with_no_payment_language(monkeypatch):
    monkeypatch.setattr(research, "fetch_discovered_research_pages", lambda *a, **k: {
        "candidate_pages_attempted": 1,
        "pages": {"payment_infrastructure": [{
            "observation": {
                "purpose": "payment_infrastructure",
                "source_url": "https://example.org/payments",
                "page_title": "Payments",
                "text": "We build software for businesses.",
                "retrieved_at": "2026-12-30T10:00:00+00:00",
            },
        }]},
    })
    report = research.research_company_payment_opportunities([{
        "company_name": "Example Co", "official_website": "https://example.org",
    }])
    company = report["companies"][0]
    assert company["payment_platform_activity_candidate"] is False
    assert company["crypto_payment_integration_fit_candidate"] is False
    assert company["source_status"] == "OK"


def test_payment_research_bounds_company_and_page_limits():
    import pytest
    with pytest.raises(ValueError):
        research.research_company_payment_opportunities([], max_companies=101)
    with pytest.raises(ValueError):
        research.research_company_payment_opportunities([], max_pages_per_company=4)

def test_payment_platform_without_observed_crypto_support_is_a_review_candidate(monkeypatch):
    monkeypatch.setattr(research, "fetch_discovered_research_pages", lambda *a, **k: {
        "candidate_pages_attempted": 1,
        "pages": {"payment_infrastructure": [{
            "observation": {
                "purpose": "payment_infrastructure",
                "source_url": "https://example.org/checkout",
                "page_title": "Checkout",
                "text": "Our online checkout supports card payments and bank transfers for merchants.",
                "retrieved_at": "2026-12-30T10:00:00+00:00",
            },
        }]},
    })
    company = research.research_company_payment_opportunities([{
        "company_name": "Example Co", "official_website": "https://example.org",
    }])["companies"][0]
    assert company["payment_platform_activity_candidate"] is True
    assert company["crypto_payment_support_observed"] is False
    assert company["crypto_payment_integration_fit_candidate"] is True
    assert company["qualification_usable"] is False
