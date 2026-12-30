from bd_master.research import company_payment_prospecting as research


def test_payment_research_separates_provider_and_potential_buyer(monkeypatch):
    def fake_fetch(website, **kwargs):
        return {
            "candidate_pages_attempted": 2,
            "pages": {"payment_infrastructure": [
                {"observation": {
                    "purpose": "payment_infrastructure",
                    "source_url": website + "/payments",
                    "page_title": "Payments",
                    "text": "Our crypto payment gateway processes stablecoin payments for merchants.",
                    "retrieved_at": "2026-12-30T10:00:00+00:00",
                }},
                {"observation": {
                    "purpose": "payment_infrastructure",
                    "source_url": website + "/roadmap",
                    "page_title": "Roadmap",
                    "text": "We are evaluating stablecoin payment providers for our marketplace.",
                    "retrieved_at": "2026-12-30T10:00:00+00:00",
                }},
            ]},
        }

    monkeypatch.setattr(research, "fetch_discovered_research_pages", fake_fetch)
    report = research.research_company_payment_opportunities([{
        "company_name": "Example Co", "official_website": "https://example.org",
    }])
    company = report["companies"][0]
    assert company["payment_provider_candidate"] is True
    assert company["potential_crypto_payment_buyer"] is True
    assert company["purchase_intent_confirmed"] is False
    assert company["qualification_effect"] == "NONE"
    assert company["qualification_usable"] is False
    assert any(
        "stablecoin payment providers" in item["signal_phrase"]
        for item in company["potential_buyer_findings"][0]["buyer_fit_signals"]
    )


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
    assert company["payment_provider_candidate"] is False
    assert company["potential_crypto_payment_buyer"] is False
    assert company["source_status"] == "OK"


def test_payment_research_bounds_company_and_page_limits():
    import pytest
    with pytest.raises(ValueError):
        research.research_company_payment_opportunities([], max_companies=101)
    with pytest.raises(ValueError):
        research.research_company_payment_opportunities([], max_pages_per_company=4)

def test_marketplace_fit_context_does_not_create_potential_buyer(monkeypatch):
    monkeypatch.setattr(research, "fetch_discovered_research_pages", lambda *a, **k: {
        "candidate_pages_attempted": 1,
        "pages": {"payment_infrastructure": [{
            "observation": {
                "purpose": "payment_infrastructure",
                "source_url": "https://example.org/business",
                "page_title": "Business",
                "text": "We operate a global marketplace with cross-border payments.",
                "retrieved_at": "2026-12-30T10:00:00+00:00",
            },
        }]},
    })
    company = research.research_company_payment_opportunities([{
        "company_name": "Example Co", "official_website": "https://example.org",
    }])["companies"][0]
    assert company["buyer_context_candidate"] is True
    assert company["potential_crypto_payment_buyer"] is False
    assert company["potential_buyer_findings"] == []
