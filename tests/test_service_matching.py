import pytest

from bd_master.qualification.service_matching import (
    ServiceCatalogueError,
    classify_crypto_payment_opportunity_signal,
    classify_liquidity_opportunity_signal,
    load_service_catalogue,
    match_services_to_prospect_evidence,
    rank_service_contacts,
)


def _evidence(claim, url, excerpt):
    return {
        "claim": claim,
        "source_name": "Verified source",
        "source_url": url,
        "excerpt": excerpt,
        "source_reliability": 0.95,
        "observed_at": "2026-12-31T09:00:00+00:00",
    }


def _payment_evidence():
    return [
        _evidence("company_identity_and_first_party_presence", "https://commerce.example/about",
                  "Example Commerce is the verified operating company."),
        _evidence("payment_platform_or_checkout_activity", "https://commerce.example/payments",
                  "Example Commerce operates a payment gateway and merchant checkout platform."),
        _evidence("operational_business", "https://commerce.example/about",
                  "Example Commerce is an operating business serving merchants."),
        _evidence("business_customer_or_merchant_focus", "https://industry.example/profile/commerce",
                  "Independent coverage confirms the platform serves business merchants."),
    ]


def _liquidity_evidence():
    return [
        _evidence("company_identity_and_first_party_presence", "https://project.example/about",
                  "Example Project is the verified operating company."),
        _evidence("market_making_activity", "https://project.example/markets",
                  "The company operates market making across several digital-asset venues."),
        _evidence("market_making_or_hft_activity", "https://project.example/markets",
                  "The company operates market making across several digital-asset venues."),
        _evidence("institutional_or_professional_presence", "https://research.example/profile/project",
                  "Independent research identifies institutional trading operations."),
        _evidence("market_quality_need", "https://project.example/markets",
                  "The company reports thin liquidity and wide bid-ask spreads."),
        _evidence("cex_dex_liquidity_management", "https://project.example/liquidity",
                  "The company manages CEX and DEX liquidity across venues."),
    ]


def test_catalogue_contains_only_the_three_approved_service_lines():
    services = load_service_catalogue()
    assert {item["id"] for item in services} == {
        "hft-market-making",
        "cex-dex-liquidity-management",
        "crypto-payment-infrastructure",
    }


def test_catalogue_rejects_unknown_or_unmapped_metric_claims(tmp_path):
    path = tmp_path / "services.toml"
    path.write_text(
        '[[services]]\nid="x"\nname="X"\ndescription="x"\n'
        'value_proposition="x"\ncustomer_problem="x"\nrecommended_cta="x"\n'
        'pipeline="crypto_payments"\nrequired_claims=["payment_platform_or_checkout_activity"]\n'
        'supporting_claims=[]\n[services.minimum_metrics]\nunknown_metric=50\n',
        encoding="utf-8",
    )
    with pytest.raises(ServiceCatalogueError):
        load_service_catalogue(path)


@pytest.mark.parametrize(
    ("excerpt", "expected"),
    [
        ("We provide professional market-making and liquidity services to exchanges.", "provider_activity"),
        ("Hiring a Low Latency Market Making Engineer to build quote generation.", "internal_build"),
        ("Professional liquidity partners are invited to apply.", "partner_channel"),
        ("The company manages CEX and DEX liquidity across venues.", "cex_dex_liquidity_activity"),
        ("The token has thin liquidity and wide bid-ask spreads.", "market_quality_observation"),
        ("We are seeking an external market maker for our token.", "unclassified"),
        ("The project announced a token launch and new trading pairs.", "market_expansion_activity"),
    ],
)
def test_liquidity_activity_classification_separates_service_fit_from_provider_seeking(excerpt, expected):
    assert classify_liquidity_opportunity_signal(excerpt) == expected


@pytest.mark.parametrize(
    ("excerpt", "expected"),
    [
        ("Our platform provides payment processing for merchants.", "payment_platform_activity"),
        ("We currently process stablecoin payments for merchants.", "provider_activity"),
        ("We are seeking an external stablecoin payment gateway.", "unclassified"),
        ("The company operates an online checkout for business merchants.", "payment_platform_activity"),
    ],
)
def test_payment_activity_classification_distinguishes_platform_activity_and_existing_provider(excerpt, expected):
    assert classify_crypto_payment_opportunity_signal(excerpt) == expected


def test_market_making_and_cex_dex_are_separate_opportunities():
    matches = match_services_to_prospect_evidence(
        "market_making_hft",
        _liquidity_evidence(),
        {"liquidity_and_trading_activity": 82, "market_quality_need": 70, "professional_maturity": 80},
        load_service_catalogue(),
    )
    assert {item["opportunity_type"] for item in matches} == {
        "market_making", "cex_dex_liquidity",
    }
    assert all(item["evidence_sources"] for item in matches)
    assert all(item["matched_metrics"] for item in matches)


def test_payment_platform_with_merchant_context_is_a_reviewable_integration_candidate():
    matches = match_services_to_prospect_evidence(
        "crypto_payments",
        _payment_evidence(),
        {"operational_maturity": 80, "crypto_payment_fit": 75, "expansion_and_adoption": 72},
        load_service_catalogue(),
    )
    assert len(matches) == 1
    assert matches[0]["service_id"] == "crypto-payment-infrastructure"
    assert matches[0]["opportunity_type"] == "crypto_payments_integration"
    assert matches[0]["matched_claims"]


def test_existing_crypto_payment_provider_is_not_mislabeled_as_an_integration_gap():
    evidence = _payment_evidence() + [
        _evidence("crypto_payment_product_or_infrastructure", "https://commerce.example/crypto",
                  "The platform already supports stablecoin payments for merchants."),
    ]
    matches = match_services_to_prospect_evidence(
        "crypto_payments",
        evidence,
        {"operational_maturity": 80, "crypto_payment_fit": 75, "expansion_and_adoption": 72},
        load_service_catalogue(),
    )
    assert matches == []


def test_hft_requires_distinct_independent_account_and_trading_evidence():
    evidence = [
        _evidence("company_identity_and_first_party_presence", "https://firm.example/about",
                  "The verified operating company is Example Firm."),
        _evidence("market_making_or_hft_activity", "https://firm.example/about",
                  "The company operates high-frequency trading systems."),
        _evidence("institutional_or_professional_presence", "https://research.example/firm",
                  "The firm serves institutional trading clients."),
        _evidence("market_quality_need", "https://firm.example/markets",
                  "The firm reports thin liquidity and wide bid-ask spreads."),
        _evidence("hft_activity", "https://firm.example/technology",
                  "The firm operates high-frequency trading infrastructure."),
        _evidence("company_exchange_account_control", "https://exchange-proof.example/accounts",
                  "Independent evidence verifies control of the firm's exchange account."),
        _evidence("verified_company_trading_activity", "https://activity-proof.example/trades",
                  "Independent records verify trading activity attributable to the firm."),
    ]
    matches = match_services_to_prospect_evidence(
        "market_making_hft", evidence,
        {"liquidity_and_trading_activity": 85, "market_quality_need": 70, "professional_maturity": 80},
        load_service_catalogue(),
    )
    assert any(item["opportunity_type"] == "hft" for item in matches)


def test_hft_is_not_inferred_from_token_or_generic_exchange_activity():
    evidence = [
        _evidence("market_making_or_hft_activity", "https://firm.example/about",
                  "The company operates a digital-asset platform."),
        _evidence("institutional_or_professional_presence", "https://research.example/firm",
                  "The company serves professional clients."),
        _evidence("hft_activity", "https://firm.example/careers",
                  "The company is hiring for its trading systems."),
    ]
    matches = match_services_to_prospect_evidence(
        "market_making_hft", evidence,
        {"liquidity_and_trading_activity": 85, "professional_maturity": 80},
        load_service_catalogue(),
    )
    assert not any(item["opportunity_type"] == "hft" for item in matches)


def test_contact_ranker_scores_published_role_without_asserting_decision_authority():
    contacts = [{
        "full_name": "Alex Example",
        "role": "Head of Payments",
        "source_url": "https://commerce.example/team",
    }]
    ranked = rank_service_contacts("crypto-payment-infrastructure", contacts)
    assert ranked[0]["service_role_alignment"] == "HIGH"
    assert ranked[0]["decision_authority_established"] is False


def test_contact_ranker_rejects_untrusted_or_malformed_profile_urls():
    contacts = [{
        "full_name": "Alex Example",
        "role": "Head of Payments",
        "source_url": "javascript:alert(1)",
    }]
    assert rank_service_contacts("crypto-payment-infrastructure", contacts) == []
