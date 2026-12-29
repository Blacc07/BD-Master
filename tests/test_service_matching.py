import pytest

from bd_master.qualification.service_matching import (
    ServiceCatalogueError,
    load_service_catalogue,
    match_services_to_qualified_decision,
    match_services_to_prospect_evidence,
    classify_liquidity_opportunity_signal,
    rank_service_contacts,
)


def _decision(*, eligible=True, pipeline="market_making_hft"):
    if pipeline == "market_making_hft":
        evidence = [
            {"claim": "market_making_or_hft_activity", "source_url": "https://maker.example/markets", "excerpt": "Provides market making across multiple venues."},
            {"claim": "market_making_or_hft_activity", "source_url": "https://research.example/reports/maker", "excerpt": "Independent report identifies the company as an active market maker."},
            {"claim": "institutional_or_professional_presence", "source_url": "https://maker.example/institutional", "excerpt": "Professional trading business."},
            {"claim": "market_quality_need", "source_url": "https://venue.example/markets", "excerpt": "Observed market depth and spread issue."},
            {"claim": "buying_signals", "source_url": "https://maker.example/partners", "excerpt": "Seeking liquidity partners for new markets."},
        ]
        metrics = {"liquidity_and_trading_activity": 82.0, "market_quality_need": 74.0, "professional_maturity": 80.0, "buying_signals": 85.0, "ability_to_pay": 80.0}
    else:
        evidence = [
            {"claim": "crypto_payment_integration_intent", "source_url": "https://pay.example/product", "excerpt": "Plans to integrate stablecoin payments into its platform."},
            {"claim": "crypto_payment_product_or_infrastructure", "source_url": "https://payments-journal.example/company-profile", "excerpt": "Independent coverage describes the company's payment infrastructure."},
            {"claim": "operational_business", "source_url": "https://pay.example/about", "excerpt": "Operating payment company serving business customers."},
            {"claim": "business_customer_or_merchant_focus", "source_url": "https://pay.example/merchants", "excerpt": "Supports merchants and business customers."},
            {"claim": "business_customer_or_merchant_focus", "source_url": "https://payments-journal.example/merchant-profile", "excerpt": "Independent coverage describes the provider's merchant network."},
            {"claim": "buying_signals", "source_url": "https://pay.example/news", "excerpt": "Expanding merchant and settlement partnerships."},
            {"claim": "verified_payment_activity", "source_url": "https://payments-registry.example/activity", "excerpt": "External reporting verifies the company's payment activity."},
        ]
        metrics = {"payment_activity": 82.0, "operational_maturity": 80.0, "expansion_and_adoption": 78.0, "crypto_payment_fit": 85.0, "buying_signals": 85.0, "ability_to_pay": 80.0}
    return {"pipeline": pipeline, "submission_eligible": eligible, "score_breakdown": metrics, "evidence": evidence}


def test_catalogue_contains_exactly_the_three_user_approved_services():
    catalogue = load_service_catalogue()
    assert {item["id"] for item in catalogue} == {
        "hft-market-making", "cex-dex-liquidity-management", "crypto-payment-infrastructure",
    }
    assert len(catalogue) == 3


def test_market_making_hft_pipeline_matches_the_two_distinct_liquidity_services():
    matches = match_services_to_qualified_decision(_decision(), load_service_catalogue())
    assert {item["service_id"] for item in matches} == {
        "hft-market-making", "cex-dex-liquidity-management",
    }
    for item in matches:
        assert item["matched_claims"] and item["evidence_sources"] and item["matched_metrics"]
        assert item["pitch_brief"]["business_need_to_validate"]
        assert item["pitch_brief"]["recommended_service"] == item["service_name"]
        assert item["service_fit_score"] == round(sum(
            metric["value"] for metric in item["matched_metrics"].values()
        ) / len(item["matched_metrics"]), 1)
        assert item["service_fit_score_method"].startswith("ARITHMETIC_MEAN")


def test_hft_and_market_making_are_separate_opportunity_types_under_one_service():
    decision = _decision()
    decision["evidence"].extend([
        {"claim": "market_making_activity", "source_url": "https://maker.example/markets",
         "excerpt": "Provides market making across multiple venues."},
        {"claim": "hft_activity", "source_url": "https://maker.example/technology",
         "excerpt": "Operates high-frequency trading and low-latency execution systems."},
        {"claim": "buying_signals", "source_url": "https://maker.example/careers",
         "excerpt": "We intend to engage an external low-latency execution provider for our trading venue."},
    ])
    matches = match_services_to_prospect_evidence(
        "market_making_hft", decision["evidence"], decision["score_breakdown"],
        load_service_catalogue(),
    )
    market_opportunities = [
        item for item in matches if item["service_id"] == "hft-market-making"
    ]
    assert {item["opportunity_type"] for item in market_opportunities} == {
        "market_making", "hft",
    }
    assert len({item["service_fit_score"] for item in market_opportunities}) == 2
    assert all(item["opportunity_type_claim"] == "buying_signals" for item in market_opportunities)
    assert all(item["pitch_brief"]["opportunity_type"] == item["opportunity_type"] for item in market_opportunities)
    assert any(item["opportunity_type"] == "cex_dex_liquidity" for item in matches)


def test_internal_hft_hiring_cannot_create_paid_hft_opportunity():
    evidence = [
        {
            "claim": "company_identity_and_first_party_presence",
            "source_url": "https://exchange.example/about",
            "excerpt": "Example Exchange operates a digital-asset trading platform.",
        },
        {
            "claim": "institutional_or_professional_presence",
            "source_url": "https://industry.example/profile/exchange",
            "excerpt": "The company serves institutional trading clients.",
        },
        {
            "claim": "buying_signals",
            "source_url": "https://exchange.example/careers",
            "excerpt": "Hiring low-latency engineers to build HFT infrastructure.",
        },
    ]
    matches = match_services_to_prospect_evidence(
        "market_making_hft", evidence,
        {"buying_signals": 85.0, "professional_maturity": 75.0,
         "commercial_capacity": 70.0},
        load_service_catalogue(),
    )
    assert not [
        item for item in matches
        if item["service_id"] == "hft-market-making"
        and item["opportunity_type"] == "hft"
    ]


def test_hft_buyer_can_qualify_without_already_operating_hft():
    evidence = [
        {"claim": "company_identity_and_first_party_presence",
         "source_url": "https://exchange.example/about",
         "excerpt": "Example Exchange operates a digital-asset trading platform."},
        {"claim": "institutional_or_professional_presence",
         "source_url": "https://industry.example/profile/exchange",
         "excerpt": "The company serves institutional trading clients."},
        {"claim": "buying_signals",
         "source_url": "https://exchange.example/careers",
         "excerpt": "We intend to engage an external low-latency execution provider for our trading platform."},
    ]
    matches = match_services_to_prospect_evidence(
        "market_making_hft", evidence,
        {"buying_signals": 85.0, "professional_maturity": 75.0},
        load_service_catalogue(),
    )
    assert len(matches) == 1
    assert matches[0]["service_id"] == "hft-market-making"
    assert matches[0]["opportunity_type"] == "hft"
    assert "market_making_or_hft_activity" not in matches[0]["matched_claims"]


def test_crypto_payment_pipeline_matches_only_crypto_payment_infrastructure():
    matches = match_services_to_qualified_decision(_decision(pipeline="crypto_payments"), load_service_catalogue())
    assert [item["service_id"] for item in matches] == ["crypto-payment-infrastructure"]

@pytest.mark.parametrize(
    ("opportunity_type", "excerpt", "metrics"),
    [
        (
            "market_making",
            "The foundation is inviting proposals for an external market-making mandate.",
            {"buying_signals": 78.0, "market_quality_need": 74.0,
             "professional_maturity": 72.0, "commercial_capacity": 70.0},
        ),
        (
            "market_making",
            "We are seeking market makers for its trading pairs.",
            {"buying_signals": 78.0, "market_quality_need": 74.0,
             "professional_maturity": 72.0, "commercial_capacity": 70.0},
        ),
        (
            "market_making",
            "We need market-making as a service for our new token.",
            {"buying_signals": 78.0, "market_quality_need": 74.0,
             "professional_maturity": 72.0, "commercial_capacity": 70.0},
        ),
        (
            "market_making",
            "We intend to appoint an external liquidity provider for the new token markets.",
            {"buying_signals": 78.0, "market_quality_need": 74.0,
             "professional_maturity": 72.0, "commercial_capacity": 70.0},
        ),
        (
            "hft",
            "We intend to appoint an external low-latency execution provider.",
            {"buying_signals": 78.0, "professional_maturity": 72.0,
             "commercial_capacity": 70.0},
        ),
        (
            "hft",
            "We need HFT as a service for our digital-asset trading platform.",
            {"buying_signals": 78.0, "professional_maturity": 72.0,
             "commercial_capacity": 70.0},
        ),
        (
            "hft",
            "The company is outsourcing its high-frequency trading infrastructure.",
            {"buying_signals": 78.0, "professional_maturity": 72.0,
             "commercial_capacity": 70.0},
        ),
    ],
)
def test_explicit_external_provider_mandates_are_recognized_as_buyer_intent(
    opportunity_type, excerpt, metrics,
):
    evidence = [
        {
            "claim": "company_identity_and_first_party_presence",
            "source_url": "https://company.example/about",
            "excerpt": "Example company operates a digital-asset business.",
        },
        {
            "claim": "institutional_or_professional_presence",
            "source_url": "https://independent.example/profile/company",
            "excerpt": "Independent coverage identifies Example as a professional digital-asset business.",
        },
        {
            "claim": "buying_signals",
            "source_url": "https://company.example/news",
            "excerpt": excerpt,
        },
    ]
    matches = match_services_to_prospect_evidence(
        "market_making_hft", evidence, metrics, load_service_catalogue(),
    )
    assert any(
        item["service_id"] == "hft-market-making"
        and item["opportunity_type"] == opportunity_type
        for item in matches
    )


def test_contingent_governance_authorized_market_making_mandate_is_buyer_signal():
    evidence = [
        {
            "claim": "company_identity_and_first_party_presence",
            "source_url": "https://lido.fi/about",
            "excerpt": "Lido is a decentralized staking protocol governed by Lido DAO.",
        },
        {
            "claim": "institutional_or_professional_presence",
            "source_url": "https://research.example/profiles/lido",
            "excerpt": "Independent research identifies Lido as an institutional DeFi protocol.",
        },
        {
            "claim": "market_quality_need",
            "source_url": "https://research.lido.fi/t/authorize-a-contingent-ldo-cex-liquidity-market-making-mandate/11839",
            "excerpt": "The proposal cites declining trading volume and risk of LDO pair degradation or delisting on centralized exchanges.",
        },
        {
            "claim": "buying_signals",
            "source_url": "https://research.lido.fi/t/authorize-a-contingent-ldo-cex-liquidity-market-making-mandate/11839",
            "excerpt": (
                "This proposal asks Lido DAO to authorize a contingent LDO CEX liquidity "
                "market-making mandate and authorizes the Growth Committee to negotiate "
                "with professional market makers if liquidity becomes insufficient."
            ),
        },
    ]
    metrics = {
        "buying_signals": 82.0,
        "market_quality_need": 80.0,
        "professional_maturity": 85.0,
        "commercial_capacity": 90.0,
        "liquidity_and_trading_activity": 80.0,
    }
    matches = match_services_to_prospect_evidence(
        "market_making_hft", evidence, metrics, load_service_catalogue(),
    )
    assert any(
        item["service_id"] == "hft-market-making"
        and item["opportunity_type"] == "market_making"
        for item in matches
    )


def test_provider_self_promotion_is_not_mistaken_for_a_buyer_mandate():
    evidence = [
        {
            "claim": "company_identity_and_first_party_presence",
            "source_url": "https://provider.example/about",
            "excerpt": "Example provides digital-asset execution services.",
        },
        {
            "claim": "institutional_or_professional_presence",
            "source_url": "https://independent.example/profile/provider",
            "excerpt": "Independent coverage identifies Example as a trading technology provider.",
        },
        {
            "claim": "buying_signals",
            "source_url": "https://provider.example/services",
            "excerpt": "We provide outsourced high-frequency trading infrastructure to exchanges.",
        },
        {
            "claim": "hft_activity",
            "source_url": "https://provider.example/services",
            "excerpt": "Our team operates HFT systems for clients.",
        },
    ]
    matches = match_services_to_prospect_evidence(
        "market_making_hft", evidence,
        {"buying_signals": 95.0, "professional_maturity": 95.0,
         "commercial_capacity": 95.0},
        load_service_catalogue(),
    )
    assert not [
        item for item in matches
        if item["service_id"] == "hft-market-making"
        and item["opportunity_type"] == "hft"
    ]




def test_unqualified_prospects_never_receive_service_recommendations():
    assert match_services_to_qualified_decision(_decision(eligible=False), load_service_catalogue()) == []


def test_service_matching_rejects_missing_required_evidence_and_metric_floor():
    decision = _decision()
    decision["evidence"] = [item for item in decision["evidence"] if item["claim"] != "market_making_or_hft_activity"]
    matches = match_services_to_qualified_decision(decision, load_service_catalogue())
    assert "hft-market-making" not in {item["service_id"] for item in matches}
    decision = _decision()
    decision["score_breakdown"]["buying_signals"] = 40
    matches = match_services_to_qualified_decision(decision, load_service_catalogue())
    assert "hft-market-making" not in {item["service_id"] for item in matches}


def test_payment_service_matching_rejects_missing_service_specific_claims():
    decision = _decision(pipeline="crypto_payments")
    decision["evidence"] = [item for item in decision["evidence"] if item["claim"] != "business_customer_or_merchant_focus"]
    assert match_services_to_qualified_decision(decision, load_service_catalogue()) == []

    decision = _decision(pipeline="crypto_payments")
    decision["evidence"] = [item for item in decision["evidence"] if item["claim"] != "crypto_payment_integration_intent"]
    assert match_services_to_qualified_decision(decision, load_service_catalogue()) == []


def test_crypto_payment_signal_classifier_distinguishes_buyers_partners_and_providers():
    from bd_master.qualification.service_matching import classify_crypto_payment_opportunity_signal

    cases = [
        ("We provide stablecoin payment processing to merchants.", "provider_activity"),
        ("KSNET completed a Crypto.com Pay stablecoin payment checkout POC with Shinhan Bank.", "provider_activity"),
        ("The company announced commercial rollout of its DG Stablecoin Payment Service.", "provider_activity"),
        ("We have joined the Circle Alliance Program to build stablecoin payment services.", "partner_channel"),
        ("We plan to develop stablecoin-based domestic payment services.", "internal_build"),
        ("We are seeking an external stablecoin payment processor for our platform.", "unclassified"),
        ("Plans to integrate stablecoin payments.", "unclassified"),
    ]
    for excerpt, expected in cases:
        assert classify_crypto_payment_opportunity_signal(excerpt) == expected


def test_existing_crypto_payment_provider_activity_is_not_a_buyer_match():
    evidence = [
        {
            "claim": "company_identity_and_first_party_presence",
            "source_url": "https://payments.example/about",
            "excerpt": "Example Payments operates a digital payment platform.",
        },
        {
            "claim": "crypto_payment_integration_intent",
            "source_url": "https://payments.example/products/stablecoin",
            "excerpt": "We provide stablecoin payment processing to merchants.",
        },
        {
            "claim": "operational_business",
            "source_url": "https://payments.example/about",
            "excerpt": "The company serves merchant customers.",
        },
        {
            "claim": "business_customer_or_merchant_focus",
            "source_url": "https://industry.example/profile/payments",
            "excerpt": "The company supports enterprise merchants.",
        },
    ]
    metrics = {
        "operational_maturity": 80.0,
        "crypto_payment_fit": 85.0,
        "expansion_and_adoption": 78.0,
        "ability_to_pay": 80.0,
    }
    matches = match_services_to_prospect_evidence(
        "crypto_payments", evidence, metrics, load_service_catalogue(),
    )
    assert matches == []


def test_payment_integration_requires_explicit_buyer_intent_in_excerpt():
    evidence = [
        {"claim": "crypto_payment_integration_intent",
         "source_url": "https://pay.example/product",
         "excerpt": "We support stablecoin payments for our existing merchants."},
        {"claim": "operational_business",
         "source_url": "https://pay.example/about",
         "excerpt": "We operate a payments platform."},
        {"claim": "business_customer_or_merchant_focus",
         "source_url": "https://industry.example/profile",
         "excerpt": "The platform serves business merchants."},
    ]
    metrics = {"operational_maturity": 80.0, "crypto_payment_fit": 85.0,
               "expansion_and_adoption": 78.0}
    assert match_services_to_prospect_evidence(
        "crypto_payments", evidence, metrics, load_service_catalogue(),
    ) == []


def test_payment_integration_accepts_explicit_platform_integration_intent():
    evidence = [
        {"claim": "crypto_payment_integration_intent",
         "source_url": "https://pay.example/roadmap",
         "excerpt": "The platform plans to integrate stablecoin payments into checkout."},
        {"claim": "operational_business",
         "source_url": "https://pay.example/about",
         "excerpt": "We operate a payments platform."},
        {"claim": "business_customer_or_merchant_focus",
         "source_url": "https://industry.example/profile",
         "excerpt": "The platform serves business merchants."},
    ]
    metrics = {"operational_maturity": 80.0, "crypto_payment_fit": 85.0,
               "expansion_and_adoption": 78.0}
    matches = match_services_to_prospect_evidence(
        "crypto_payments", evidence, metrics, load_service_catalogue(),
    )
    assert [item["service_id"] for item in matches] == ["crypto-payment-infrastructure"]


def test_payment_matching_recognizes_stablecoin_network_integration_into_existing_pg():
    evidence = [
        {
            "claim": "crypto_payment_integration_intent",
            "source_url": "https://kgfinancial.example/news/stablecoin",
            "excerpt": (
                "KG Financial plans to develop stablecoin-based domestic payment services "
                "and connect the global stablecoin network with its existing mobile payment "
                "and PG infrastructure."
            ),
        },
        {
            "claim": "operational_business",
            "source_url": "https://kgfinancial.example/about",
            "excerpt": "KG Financial operates mobile payment and electronic payment gateway services.",
        },
        {
            "claim": "business_customer_or_merchant_focus",
            "source_url": "https://industry.example/profile/kg-financial",
            "excerpt": "The company serves merchants through its payment gateway network.",
        },
    ]
    metrics = {
        "operational_maturity": 80.0,
        "crypto_payment_fit": 85.0,
        "expansion_and_adoption": 78.0,
        "ability_to_pay": 80.0,
    }
    matches = match_services_to_prospect_evidence(
        "crypto_payments", evidence, metrics, load_service_catalogue(),
    )
    assert [item["service_id"] for item in matches] == ["crypto-payment-infrastructure"]


def test_cex_dex_liquidity_requires_specific_buyer_signal_not_generic_partnerships():
    evidence = [
        {"claim": "market_quality_need", "source_url": "https://exchange.example/markets",
         "excerpt": "Observed thin market depth on listed pairs."},
        {"claim": "buying_signals", "source_url": "https://exchange.example/news",
         "excerpt": "The exchange is expanding strategic partnerships."},
    ]
    metrics = {"market_quality_need": 80.0, "buying_signals": 80.0}
    matches = match_services_to_prospect_evidence(
        "market_making_hft", evidence, metrics, load_service_catalogue(),
    )
    assert "cex-dex-liquidity-management" not in {item["service_id"] for item in matches}


def test_cex_dex_liquidity_does_not_treat_passive_thin_depth_as_buyer_intent():
    evidence = [
        {"claim": "market_quality_need", "source_url": "https://exchange.example/markets",
         "excerpt": "Observed thin market depth on listed pairs."},
        {"claim": "buying_signals", "source_url": "https://research.example/report",
         "excerpt": "The report notes thin order-book liquidity across several token pairs."},
    ]
    metrics = {"market_quality_need": 80.0, "buying_signals": 80.0}
    matches = match_services_to_prospect_evidence(
        "market_making_hft", evidence, metrics, load_service_catalogue(),
    )
    assert "cex-dex-liquidity-management" not in {item["service_id"] for item in matches}


def test_cex_dex_partner_market_maker_programme_is_not_a_paid_buyer():
    evidence = [
        {"claim": "company_identity_and_first_party_presence",
         "source_url": "https://exchange.example/about",
         "excerpt": "Example Exchange operates a digital-asset venue."},
        {"claim": "institutional_or_professional_presence",
         "source_url": "https://industry.example/profile/exchange",
         "excerpt": "The venue serves institutional trading firms."},
        {"claim": "market_quality_need",
         "source_url": "https://exchange.example/markets",
         "excerpt": "The venue has thin order-book depth on several listed pairs."},
        {"claim": "buying_signals",
         "source_url": "https://partners.example/market-maker-program",
         "excerpt": "We are actively seeking professional market makers globally for our venue programme."},
    ]
    metrics = {
        "market_quality_need": 80.0,
        "buying_signals": 80.0,
        "professional_maturity": 80.0,
        "commercial_capacity": 80.0,
        "liquidity_and_trading_activity": 80.0,
    }
    matches = match_services_to_prospect_evidence(
        "market_making_hft", evidence, metrics, load_service_catalogue(),
    )
    assert "cex-dex-liquidity-management" not in {item["service_id"] for item in matches}


def test_pair_specific_market_maker_request_matches_cex_dex_liquidity():
    evidence = [
        {"claim": "company_identity_and_first_party_presence",
         "source_url": "https://foundation.example/about",
         "excerpt": "Example Foundation operates a token ecosystem."},
        {"claim": "institutional_or_professional_presence",
         "source_url": "https://industry.example/profile/foundation",
         "excerpt": "The foundation supports institutional market participants."},
        {"claim": "market_quality_need",
         "source_url": "https://foundation.example/markets",
         "excerpt": "The foundation reports thin depth on its XYZ/USDC trading pair."},
        {"claim": "buying_signals",
         "source_url": "https://governance.example/proposal",
         "excerpt": "We are seeking market makers for our new XYZ/USDC trading pair."},
    ]
    metrics = {
        "market_quality_need": 80.0,
        "buying_signals": 80.0,
        "professional_maturity": 80.0,
        "commercial_capacity": 80.0,
        "liquidity_and_trading_activity": 80.0,
    }
    matches = match_services_to_prospect_evidence(
        "market_making_hft", evidence, metrics, load_service_catalogue(),
    )
    assert "cex-dex-liquidity-management" in {item["service_id"] for item in matches}


def test_dex_liquidity_manager_rfp_matches_cex_dex_service():
    evidence = [
        {"claim": "company_identity_and_first_party_presence",
         "source_url": "https://protocol.example/about",
         "excerpt": "Example Protocol operates a decentralized exchange."},
        {"claim": "institutional_or_professional_presence",
         "source_url": "https://industry.example/profile/protocol",
         "excerpt": "The protocol supports institutional liquidity providers."},
        {"claim": "market_quality_need",
         "source_url": "https://protocol.example/markets",
         "excerpt": "The Uniswap v4 pool has shallow liquidity and high slippage."},
        {"claim": "buying_signals",
         "source_url": "https://dao-governance.example/proposals/liquidity-rfp",
         "excerpt": "The DAO issued an RFP to appoint an external liquidity manager for its Uniswap v4 pool."},
    ]
    metrics = {
        "market_quality_need": 80.0,
        "buying_signals": 80.0,
        "professional_maturity": 80.0,
        "commercial_capacity": 80.0,
        "liquidity_and_trading_activity": 80.0,
    }
    matches = match_services_to_prospect_evidence(
        "market_making_hft", evidence, metrics, load_service_catalogue(),
    )
    assert "cex-dex-liquidity-management" in {item["service_id"] for item in matches}


def test_cex_dex_liquidity_accepts_explicit_external_provider_requirement():
    evidence = [
        {"claim": "market_quality_need", "source_url": "https://token.example/markets",
         "excerpt": "Observed thin market depth on the token's primary pair."},
        {"claim": "buying_signals", "source_url": "https://foundation.example/news",
         "excerpt": "The foundation is seeking an external liquidity provider for its token markets."},
    ]
    metrics = {"market_quality_need": 80.0, "buying_signals": 80.0}
    matches = match_services_to_prospect_evidence(
        "market_making_hft", evidence, metrics, load_service_catalogue(),
    )
    assert "cex-dex-liquidity-management" in {item["service_id"] for item in matches}


def test_catalogue_rejects_invalid_metric_and_duplicate_service_ids(tmp_path):
    path = tmp_path / "invalid-services.toml"
    path.write_text(
        '[[services]]\nid="bad"\nname="Bad"\npipeline="market_making_hft"\n'
        'description="Bad config"\nvalue_proposition="VP"\n'
        'customer_problem="Need to validate"\nrecommended_cta="Ask a question"\n'
        'required_claims=["market_making_or_hft_activity"]\n'
        '[services.minimum_metrics]\nunknown_metric=50\n',
        encoding="utf-8",
    )
    with pytest.raises(ServiceCatalogueError, match="unsupported metric"):
        load_service_catalogue(path)


def test_generic_liquidity_channel_partnership_is_not_buyer_intent():
    evidence = _decision()["evidence"]
    evidence = [
        {
            **item,
            "excerpt": "We are seeking liquidity partners to distribute our execution technology to exchanges.",
        } if item["claim"] == "buying_signals" else item
        for item in evidence
    ]
    matches = match_services_to_prospect_evidence(
        "market_making_hft", evidence,
        {"liquidity_and_trading_activity": 82.0, "market_quality_need": 74.0,
         "professional_maturity": 80.0, "buying_signals": 85.0, "ability_to_pay": 80.0},
        load_service_catalogue(),
    )
    assert not {
        item["service_id"] for item in matches
    }.intersection({"hft-market-making", "cex-dex-liquidity-management"})


def test_service_match_requires_two_independent_required_claim_source_groups():
    decision = _decision()
    decision["evidence"] = [
        item for item in decision["evidence"]
        if item["source_url"] != "https://research.example/reports/maker"
    ]
    matches = match_services_to_qualified_decision(decision, load_service_catalogue())
    assert "hft-market-making" not in {item["service_id"] for item in matches}


def test_subdomains_of_same_publisher_do_not_count_as_independent():
    decision = _decision()
    decision["evidence"] = [
        item for item in decision["evidence"]
        if item["claim"] != "market_making_or_hft_activity"
        or item["source_url"] == "https://maker.example/markets"
    ]
    decision["evidence"].append({
        "claim": "market_making_or_hft_activity",
        "source_url": "https://research.maker.example/report",
        "excerpt": "Market making activity.",
    })
    matches = match_services_to_qualified_decision(decision, load_service_catalogue())
    assert "hft-market-making" not in {item["service_id"] for item in matches}


@pytest.mark.parametrize(
    ("excerpt", "expected"),
    [
        ("We are actively seeking professional market makers globally.", "partner_channel"),
        ("Our Market Maker Program invites liquidity providers to apply.", "partner_channel"),
        ("Eligible market makers from other exchanges can migrate to GRVT and receive maker rebates.", "partner_channel"),
        ("Maker rebates are available to professional liquidity providers.", "partner_channel"),
        ("Professional liquidity partners are invited to apply.", "partner_channel"),
        ("We are seeking market makers for its trading pairs.", "unclassified"),
        ("We are seeking an external market maker.", "unclassified"),
        ("Hiring a quantitative trader to build our in-house market-making desk.", "internal_build"),
        ("Hiring an experienced Quant Trader to own our market making and OTC quoting.", "internal_build"),
        ("Hiring a Low Latency Market Making Engineer to build quote generation and order execution.", "internal_build"),
        ("Hiring a Lead Low-Latency Infrastructure Engineer for our HFT trading stack.", "internal_build"),
        ("Hiring Senior Staff Software Engineers for our Liquidity Platform.", "internal_build"),
        ("Hiring a Head of Liquidity & Market Structure to manage market-maker relationships.", "internal_build"),
        ("Hiring a Trading and Liquidity Strategy Lead to improve order-book depth.", "internal_build"),
        ("Building our in-house HFT execution platform.", "internal_build"),
        ("We provide market-making services to exchanges.", "provider_activity"),
        ("We are a professional crypto market maker.", "provider_activity"),
        ("We provide market-making as a service for token projects.", "provider_activity"),
        ("We are seeking market-making as a service for our token project.", "unclassified"),
        ("We need market-making as a service for our new token.", "unclassified"),
        ("We offer liquidity provision as a service.", "provider_activity"),
        ("We provide market-making services, but are seeking an external market maker under an RFP.", "unclassified"),
        ("Hiring a quantitative trader while seeking an external liquidity provider.", "unclassified"),
        ("The exchange is expanding strategic partnerships.", "unclassified"),
        ("", "unclassified"),
        (None, "unclassified"),
    ],
)
def test_liquidity_channel_triage_keeps_partner_channels_separate_from_buyers(
    excerpt, expected,
):
    assert classify_liquidity_opportunity_signal(excerpt) == expected


def test_partner_channel_triage_does_not_create_paid_service_match():
    evidence = [
        {
            "claim": "buying_signals",
            "source_url": "https://venue.example/market-maker-program",
            "excerpt": "We are actively seeking professional market makers globally.",
        },
        {
            "claim": "institutional_or_professional_presence",
            "source_url": "https://industry.example/venue-profile",
            "excerpt": "The venue serves institutional trading firms.",
        },
        {
            "claim": "company_identity_and_first_party_presence",
            "source_url": "https://venue.example/about",
            "excerpt": "The venue operates a digital asset exchange.",
        },
    ]
    matches = match_services_to_prospect_evidence(
        "market_making_hft", evidence,
        {"buying_signals": 90.0, "professional_maturity": 90.0,
         "commercial_capacity": 90.0, "market_quality_need": 80.0},
        load_service_catalogue(),
    )
    assert not [
        item for item in matches
        if item["service_id"] == "hft-market-making"
        and item["opportunity_type"] == "market_making"
    ]
    assert classify_liquidity_opportunity_signal(evidence[0]["excerpt"]) == "partner_channel"


def test_competing_market_maker_bids_with_retainer_are_external_procurement():
    excerpt = (
        "Two competing bids were submitted for consideration by the DAO. "
        "Both proposals are from external market makers and include a monthly retainer."
    )
    assert classify_liquidity_opportunity_signal(excerpt) == "unclassified"

    evidence = [
        {"claim": "company_identity_and_first_party_presence",
         "source_url": "https://cryptex.finance/about",
         "excerpt": "Cryptex Finance operates a token ecosystem."},
        {"claim": "institutional_or_professional_presence",
         "source_url": "https://industry.example/cryptex-profile",
         "excerpt": "The DAO manages treasury assets and exchange liquidity."},
        {"claim": "market_making_or_hft_activity",
         "source_url": "https://forum.cryptex.finance/t/market-making-proposal",
         "excerpt": "The DAO contributor says avoiding interruption to its existing market-making services is a priority."},
        {"claim": "market_quality_need",
         "source_url": "https://forum.cryptex.finance/t/market-making-proposal",
         "excerpt": "The DAO seeks to improve CTX liquidity and trading conditions."},
        {"claim": "buying_signals",
         "source_url": "https://forum.cryptex.finance/t/market-making-proposal",
         "excerpt": excerpt},
    ]
    metrics = {
        "market_quality_need": 80.0,
        "buying_signals": 85.0,
        "professional_maturity": 80.0,
        "commercial_capacity": 80.0,
        "liquidity_and_trading_activity": 80.0,
    }
    matches = match_services_to_prospect_evidence(
        "market_making_hft", evidence, metrics, load_service_catalogue(),
    )
    assert "hft-market-making" in {item["service_id"] for item in matches}
    assert any(item.get("opportunity_type") == "market_making" for item in matches)


def test_existing_or_renewed_market_maker_agreements_are_provider_activity():
    renewal = (
        "Our existing DYDX Market Maker agreement with Pulsar expired in April. "
        "This grant renews our loan-option agreement for an additional 12 months."
    )
    concluded_program = (
        "This month concludes our designated market maker for long-tail markets on dYdX. "
        "We partnered with RavenDAO and Velar Technologies."
    )
    assert classify_liquidity_opportunity_signal(renewal) == "provider_activity"
    assert classify_liquidity_opportunity_signal(concluded_program) == "provider_activity"

def test_contingent_budgeted_market_making_mandate_is_buyer_signal():
    excerpt = (
        "The DAO authorized a contingent CEX market-making mandate. "
        "The Foundation has received more favorable quotes below the cap and "
        "the Growth Committee may negotiate with professional market makers. "
        "No deployment occurs until the Committee formally activates the mandate."
    )
    evidence = [
        {"claim": "company_identity_and_first_party_presence",
         "source_url": "https://lido.fi/about",
         "excerpt": "Lido DAO governs the LDO ecosystem."},
        {"claim": "institutional_or_professional_presence",
         "source_url": "https://independent-research.example/lido",
         "excerpt": "Independent coverage describes Lido DAO as a professional crypto staking protocol with an active treasury and governance process."},
        {"claim": "market_making_or_hft_activity",
         "source_url": "https://research.lido.fi/t/authorize-a-contingent-ldo-cex-liquidity-market-making-mandate/11839",
         "excerpt": "The Foundation does not currently engage any market makers on LDO pairs."},
        {"claim": "market_quality_need",
         "source_url": "https://research.lido.fi/t/authorize-a-contingent-ldo-cex-liquidity-market-making-mandate/11839",
         "excerpt": "The proposal addresses deterioration in spreads, order-book depth and market-maker uptime."},
        {"claim": "buying_signals",
         "source_url": "https://app.kvorum.watch/daos/lido/proposals/snapshot/0x71b50a792e4606e593ff4502b1753aa3fb894a0bf994d6a5f1d42cee9c94a594",
         "excerpt": "Snapshot vote succeeded on September 21, 2026: 54.7M LDO FOR, 0 AGAINST. It authorized a contingent LDO CEX market-making mandate but did not activate the programme or transfer funds."},
    ]
    metrics = {
        "market_quality_need": 85.0,
        "buying_signals": 90.0,
        "professional_maturity": 90.0,
        "commercial_capacity": 90.0,
        "liquidity_and_trading_activity": 80.0,
    }
    matches = match_services_to_prospect_evidence(
        "market_making_hft", evidence, metrics, load_service_catalogue(),
    )
    assert "hft-market-making" in {item["service_id"] for item in matches}

def test_flutterwave_existing_stablecoin_launch_is_not_payment_supplier_procurement():
    evidence = [
        {
            "claim": "company_identity_and_first_party_presence",
            "source_url": "https://flutterwave.com/about",
            "excerpt": "Flutterwave operates a payments technology platform.",
        },
        {
            "claim": "crypto_payment_integration_intent",
            "source_url": "https://flutterwave.com/us/blog/flutterwave-partners-with-turnkey-to-power-secure-stablecoin-wallets-for-customers",
            "excerpt": (
                "Flutterwave is launching stablecoin balances for merchants and users "
                "through its collaboration with Nuvion and Turnkey to provide embedded "
                "wallet infrastructure and stablecoin payments."
            ),
        },
        {
            "claim": "operational_business",
            "source_url": "https://flutterwave.com/about",
            "excerpt": "Flutterwave serves merchants and businesses across payment markets.",
        },
        {
            "claim": "business_customer_or_merchant_focus",
            "source_url": "https://industry.example/flutterwave-profile",
            "excerpt": "Independent coverage describes Flutterwave's merchant payment network.",
        },
    ]
    metrics = {
        "operational_maturity": 90.0,
        "crypto_payment_fit": 90.0,
        "expansion_and_adoption": 90.0,
        "ability_to_pay": 90.0,
    }
    assert match_services_to_prospect_evidence(
        "crypto_payments", evidence, metrics, load_service_catalogue(),
    ) == []

@pytest.mark.parametrize(
    ("service_id", "role", "expected"),
    [
        ("hft-market-making", "Chief Technology Officer", "HIGH"),
        ("hft-market-making", "Head of Quantitative Research", "HIGH"),
        ("cex-dex-liquidity-management", "Head of Liquidity", "HIGH"),
        ("crypto-payment-infrastructure", "Head of Payments", "HIGH"),
        ("crypto-payment-infrastructure", "Chief Financial Officer", "UNRANKED"),
    ],
)
def test_contact_ranker_uses_role_fit_but_never_asserts_buying_authority(
    service_id, role, expected
):
    contacts = [{
        "full_name": "Publicly Listed Person",
        "role": role,
        "source_url": "https://company.example/team",
        "email": "person@company.example",
    }]
    ranked = rank_service_contacts(service_id, contacts)
    assert len(ranked) == 1
    assert ranked[0]["service_role_alignment"] == expected
    assert ranked[0]["buying_authority_established"] is False
    assert ranked[0]["source_url"] == contacts[0]["source_url"]


def test_contact_ranker_rejects_unattributed_or_unsafe_contact_sources():
    contacts = [
        {"full_name": "No Source", "role": "CEO"},
        {"full_name": "FTP Source", "role": "CEO", "source_url": "ftp://company.example/team"},
        {"full_name": "Credential URL", "role": "CEO", "source_url": "https://user:pass@company.example/team"},
        {"full_name": "Malformed URL", "role": "CEO", "source_url": "not-a-url"},
        {"full_name": "Malformed IPv6 URL", "role": "CEO", "source_url": "https://[invalid"},
        {"full_name": "Valid Source", "role": "CEO", "source_url": "https://company.example/team"},
    ]
    ranked = rank_service_contacts("hft-market-making", contacts)
    assert [item["full_name"] for item in ranked] == ["Valid Source"]


def test_contact_ranker_does_not_infer_buying_authority_from_seniority():
    contacts = [{
        "full_name": "Founder",
        "role": "Founder and CEO",
        "source_url": "https://company.example/about",
        "buying_authority_established": True,
    }]
    ranked = rank_service_contacts("hft-market-making", contacts)
    assert ranked[0]["buying_authority_established"] is False



def test_explicit_payment_supplier_procurement_overrides_existing_provider_activity():
    from bd_master.qualification.service_matching import classify_crypto_payment_opportunity_signal

    decision = _decision(pipeline="crypto_payments")
    intent = next(
        item for item in decision["evidence"]
        if item["claim"] == "crypto_payment_integration_intent"
    )
    intent["excerpt"] = (
        "We provide stablecoin payment processing to merchants, and are seeking "
        "an external stablecoin payment processor for our new platform."
    )

    # Existing provider activity must not suppress a separate, explicit request
    # to procure an external supplier in the same first-party disclosure.
    assert classify_crypto_payment_opportunity_signal(intent["excerpt"]) == "unclassified"
    matches = match_services_to_prospect_evidence(
        "crypto_payments", decision["evidence"],
        decision["score_breakdown"], load_service_catalogue(),
    )
    assert [item["service_id"] for item in matches] == ["crypto-payment-infrastructure"]
