from bd_master.database.repository import SQLiteRepository
import bd_master.database.repository as repository_module


def _evidence(claim, url, excerpt):
    return {
        "claim": claim,
        "source_name": "Verified source",
        "source_url": url,
        "excerpt": excerpt,
        "source_reliability": 0.95,
        "observed_at": "2026-12-31T09:00:00+00:00",
    }


def _company():
    return {
        "company_id": "co-1",
        "name": "Example Commerce",
        "website": "https://commerce.example",
        "country": "GB",
    }


def _payment_payload(existing_provider=False):
    evidence = [
        _evidence("company_identity_and_first_party_presence", "https://commerce.example/about",
                  "Example Commerce operates a B2B commerce platform."),
        _evidence("payment_platform_or_checkout_activity", "https://commerce.example/payments",
                  "The platform operates a payment gateway and merchant checkout."),
        _evidence("operational_business", "https://commerce.example/about",
                  "Example Commerce is an operating business serving merchants."),
        _evidence("business_customer_or_merchant_focus", "https://industry.example/profile/commerce",
                  "Independent coverage confirms the platform serves business merchants."),
    ]
    if existing_provider:
        evidence.append(_evidence(
            "crypto_payment_product_or_infrastructure",
            "https://commerce.example/crypto",
            "The platform already supports stablecoin payments for merchants.",
        ))
    return {
        "identity_status": "VERIFIED",
        "evidence": evidence,
        "commercial_metrics": {},
        "stale_evidence": [],
        "stale_metrics": [],
        "unavailable_sources": [],
    }


def _setup_repo(monkeypatch, tmp_path, payload, metrics, contacts=None, reviewed_metrics=None):
    repo = SQLiteRepository(tmp_path / "prospects.sqlite3")
    monkeypatch.setattr(repo, "list_companies", lambda: [_company()])
    monkeypatch.setattr(repo, "list_reviewed_commercial_metrics", lambda *args: reviewed_metrics or {})
    monkeypatch.setattr(repo, "list_contacts", lambda company_id: contacts or [])
    monkeypatch.setattr(
        repository_module, "build_reviewed_evidence_payload",
        lambda _repo, _company, _pipeline, selected_metrics: {
            **payload, "commercial_metrics": selected_metrics,
        },
    )
    monkeypatch.setattr(
        repository_module, "build_automated_commercial_metrics",
        lambda *args: {key: {"value": value} for key, value in metrics.items()},
    )
    return repo


def test_payment_platform_activity_creates_reviewable_integration_opportunity(monkeypatch, tmp_path):
    payload = _payment_payload()
    repo = _setup_repo(monkeypatch, tmp_path, payload, {
        "operational_maturity": 80,
        "crypto_payment_fit": 75,
        "expansion_and_adoption": 72,
    }, contacts=[{
        "full_name": "Alex Example",
        "role": "Head of Payments",
        "source_url": "https://commerce.example/team",
        "email": None,
    }])

    prospects = repo.list_service_prospect_candidates("crypto_payments")

    assert len(prospects) == 1
    prospect = prospects[0]
    assert prospect["service_id"] == "crypto-payment-infrastructure"
    assert prospect["opportunity_type"] == "crypto_payments_integration"
    assert prospect["submission_eligible"] is False
    assert prospect["outreach_authorized"] is False
    assert prospect["status"] == "SERVICE_PROSPECT_CANDIDATE_REQUIRES_ANALYST_REVIEW"
    assert prospect["evidence"]
    assert prospect["service_recommendations"][0]["pitch_brief"]["decision_maker"]["contacts"][0]["service_role_alignment"] == "HIGH"


def test_existing_crypto_payment_provider_is_not_created_as_integration_gap(monkeypatch, tmp_path):
    payload = _payment_payload(existing_provider=True)
    repo = _setup_repo(monkeypatch, tmp_path, payload, {
        "operational_maturity": 80,
        "crypto_payment_fit": 75,
        "expansion_and_adoption": 72,
    })
    assert repo.list_service_prospect_candidates("crypto_payments") == []


def test_market_making_and_cex_dex_liquidity_are_separate_opportunities(monkeypatch, tmp_path):
    payload = {
        "identity_status": "VERIFIED",
        "evidence": [
            _evidence("company_identity_and_first_party_presence", "https://project.example/about",
                      "The project operates a digital-asset business."),
            _evidence("market_making_or_hft_activity", "https://project.example/markets",
                      "The company operates market making across multiple trading venues."),
            _evidence("market_making_activity", "https://project.example/markets",
                      "The company operates market making across multiple trading venues."),
            _evidence("cex_dex_liquidity_management", "https://project.example/liquidity",
                      "The company manages CEX and DEX liquidity across venues."),
            _evidence("institutional_or_professional_presence", "https://research.example/profile/project",
                      "Independent research identifies institutional trading operations."),
            _evidence("market_quality_need", "https://project.example/markets",
                      "The company reports thin liquidity and wide bid-ask spreads."),
        ],
        "commercial_metrics": {},
        "stale_evidence": [],
        "stale_metrics": [],
        "unavailable_sources": [],
    }
    repo = _setup_repo(monkeypatch, tmp_path, payload, {
        "liquidity_and_trading_activity": 82,
        "professional_maturity": 80,
    }, reviewed_metrics={"market_quality_need": {
        "value": 70, "source_url": "https://project.example/markets",
        "observed_at": "2026-12-31T09:00:00+00:00",
        "method": "HUMAN_REVIEWED_MARKET_DATA_V1",
    }})
    prospects = repo.list_service_prospect_candidates("market_making_hft")
    assert {item["opportunity_type"] for item in prospects} == {
        "market_making", "cex_dex_liquidity",
    }


def test_hft_prospect_requires_independent_account_and_trading_evidence(monkeypatch, tmp_path):
    payload = {
        "identity_status": "VERIFIED",
        "evidence": [
            _evidence("company_identity_and_first_party_presence", "https://firm.example/about",
                      "Example Firm operates a digital-asset trading business."),
            _evidence("market_making_or_hft_activity", "https://firm.example/technology",
                      "The firm operates high-frequency trading infrastructure."),
            _evidence("hft_activity", "https://firm.example/technology",
                      "The firm operates high-frequency trading infrastructure."),
            _evidence("institutional_or_professional_presence", "https://research.example/firm",
                      "Independent coverage identifies professional trading operations."),
            _evidence("market_quality_need", "https://firm.example/markets",
                      "The company reports thin liquidity and wide bid-ask spreads."),
            _evidence("company_exchange_account_control", "https://exchange-proof.example/accounts",
                      "Independent evidence verifies company exchange-account control."),
            _evidence("verified_company_trading_activity", "https://activity-proof.example/trades",
                      "Independent records verify trading activity attributable to the company."),
        ],
        "commercial_metrics": {},
        "stale_evidence": [],
        "stale_metrics": [],
        "unavailable_sources": [],
    }
    repo = _setup_repo(monkeypatch, tmp_path, payload, {
        "liquidity_and_trading_activity": 85,
        "professional_maturity": 82,
    }, reviewed_metrics={"market_quality_need": {
        "value": 70, "source_url": "https://firm.example/markets",
        "observed_at": "2026-12-31T09:00:00+00:00",
        "method": "HUMAN_REVIEWED_MARKET_DATA_V1",
    }})
    prospects = repo.list_service_prospect_candidates("market_making_hft")
    assert any(item["opportunity_type"] == "hft" for item in prospects)


def test_hft_is_not_created_when_independent_sources_are_missing(monkeypatch, tmp_path):
    payload = {
        "identity_status": "VERIFIED",
        "evidence": [
            _evidence("company_identity_and_first_party_presence", "https://firm.example/about",
                      "Example Firm operates a digital-asset trading business."),
            _evidence("market_making_or_hft_activity", "https://firm.example/technology",
                      "The firm operates high-frequency trading infrastructure."),
            _evidence("hft_activity", "https://firm.example/technology",
                      "The firm operates high-frequency trading infrastructure."),
            _evidence("institutional_or_professional_presence", "https://research.example/firm",
                      "Independent coverage identifies professional trading operations."),
        ],
        "commercial_metrics": {},
        "stale_evidence": [],
        "stale_metrics": [],
        "unavailable_sources": [],
    }
    repo = _setup_repo(monkeypatch, tmp_path, payload, {
        "liquidity_and_trading_activity": 85,
        "professional_maturity": 82,
    })
    prospects = repo.list_service_prospect_candidates("market_making_hft")
    assert not any(item["opportunity_type"] == "hft" for item in prospects)


def test_service_prospect_parser_accepts_four_opportunity_types():
    from bd_master import __main__ as cli
    for opportunity_type in (
        "hft", "market_making", "cex_dex_liquidity", "crypto_payments_integration",
    ):
        args = cli.build_parser().parse_args([
            "service-prospects", "--opportunity-type", opportunity_type,
        ])
        assert args.opportunity_type == opportunity_type
