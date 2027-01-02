from bd_master import token_project_prospecting as research


def _candidate():
    return {
        "token_name": "Example Project",
        "token_symbol": "EXM",
        "chain_id": "eip155:1",
        "token_address": "0x1111111111111111111111111111111111111111",
        "project_url": "https://example.org",
        "observed_at": "2026-12-31T10:00:00+00:00",
        "source_urls": ["https://api.example.test/token/EXM"],
        "market_observations": {
            "market_cap_usd": 50_000_000,
            "cex_spread_bps_max": 250,
            "cex_depth_1pct_usd_min": 10_000,
            "cex_asset_mapping_verified": True,
        },
    }


def test_token_project_prospect_research_does_not_require_company_identity(monkeypatch):
    monkeypatch.setattr(research, "inspect_first_party_page", lambda *a, **k: {
        "source_url": "https://example.org/",
        "page_title": "Example Project",
        "text": "Example Project is a blockchain protocol.",
        "retrieved_at": "2026-12-31T10:01:00+00:00",
    })
    monkeypatch.setattr(research, "detect_liquidity_need_candidate", lambda *a, **k: {"findings": []})
    monkeypatch.setattr(research, "assess_hft_first_party_observation", lambda *a, **k: {"findings": []})
    monkeypatch.setattr(research, "assess_crypto_payment_first_party_observation", lambda *a, **k: {
        "potential_crypto_payment_integration_fit": False, "findings": [],
    })
    monkeypatch.setattr(research, "discover_company_contact_channels", lambda **k: {
        "candidate_count": 1, "pages_inspected": 2,
        "candidates": [{"channel_type": "OFFICIAL_TELEGRAM", "channel_value": "https://t.me/example"}],
        "errors": [],
    })

    report = research.research_token_project_prospects([_candidate()])

    assert report["prospect_count"] == 1
    prospect = report["prospects"][0]
    assert prospect["project_name"] == "Example Project"
    assert prospect["service_opportunities"][0]["service"] == "CEX_MARKET_MAKING_AND_LIQUIDITY_MANAGEMENT"
    assert prospect["public_contacts"][0]["channel_type"] == "OFFICIAL_TELEGRAM"
    assert prospect["decision_maker_verification_status"] == "UNREVIEWED_ROLE_AND_IDENTITY_CANDIDATES"
    assert prospect["decision_maker_candidate_count"] == 0
    assert report["safety"]["legal_entity_identity_required"] is False
    assert report["safety"]["token_to_company_attribution_required"] is False
    assert prospect["qualification_usable"] is False
    assert prospect["outreach_sent"] is False
    assert "company_id" not in prospect
    assert "company_attribution" not in prospect


def test_project_without_reviewable_weakness_is_not_promoted(monkeypatch):
    monkeypatch.setattr(research, "detect_market_gap_signals", lambda *a, **k: {"signals": []})
    monkeypatch.setattr(research, "inspect_first_party_page", lambda *a, **k: {
        "source_url": "https://example.org/", "page_title": "Example",
        "text": "A project.", "retrieved_at": "2026-12-31T10:01:00+00:00",
    })
    monkeypatch.setattr(research, "detect_liquidity_need_candidate", lambda *a, **k: {"findings": []})
    monkeypatch.setattr(research, "assess_hft_first_party_observation", lambda *a, **k: {"findings": []})
    monkeypatch.setattr(research, "assess_crypto_payment_first_party_observation", lambda *a, **k: {
        "potential_crypto_payment_integration_fit": False, "findings": [],
    })
    def contacts_must_not_be_fetched(**kwargs):
        raise AssertionError("contacts should be collected only for a reviewable prospect")
    monkeypatch.setattr(research, "discover_company_contact_channels", contacts_must_not_be_fetched)

    report = research.research_token_project_prospects([_candidate()])

    assert report["prospect_count"] == 0
    assert report["projects"][0]["prospect_status"] == "NO_SERVICE_RELEVANT_WEAKNESS_FOUND"


def test_project_research_errors_are_privacy_safe(monkeypatch):
    monkeypatch.setattr(research, "inspect_first_party_page", lambda *a, **k: (_ for _ in ()).throw(
        RuntimeError("private URL and token must not appear")
    ))
    report = research.research_token_project_prospects([_candidate()])
    assert report["errors"] == [{
        "token_symbol": "EXM", "stage": "FIRST_PARTY_RESEARCH", "error_type": "RuntimeError",
    }]
    assert "private URL" not in str(report)



def test_high_volume_to_liquidity_ratio_alone_is_not_treated_as_a_weakness():
    opportunities = research._service_opportunities(
        {"signals": [{
            "code": "HIGH_VOLUME_TO_POOL_LIQUIDITY",
            "severity": "MEDIUM",
            "interpretation": "High volume to liquidity ratio; investigate further.",
        }]},
        {"findings": []},
        {"potential_crypto_payment_integration_fit": False},
    )
    assert opportunities == []


def test_official_website_link_is_preferred_over_chart_page_url():
    candidate = {
        "project_url": "https://dexscreener.com/ethereum/0x123",
        "links": [
            {"type": "twitter", "url": "https://x.com/example"},
            {"type": "website", "url": "https://example.org"},
        ],
    }
    assert research._project_url(candidate) == "https://example.org"


def test_chart_page_is_not_accepted_as_official_project_website():
    candidate = {"project_url": "https://dexscreener.com/ethereum/0x123"}
    assert research._project_url(candidate) is None


def test_market_data_can_surface_a_prospect_without_an_official_website(monkeypatch):
    candidate = {
        "token_name": "No Homepage Project",
        "token_symbol": "NHP",
        "chain_id": "eip155:1",
        "token_address": "0x" + "c" * 40,
        "project_url": "https://dexscreener.com/ethereum/0x123",
        "observed_at": "2026-12-31T10:00:00+00:00",
        "source_urls": ["https://api.dexscreener.com/latest/dex/tokens/0x123"],
        "links": [{"type": "telegram", "url": "https://t.me/nohomepage"}],
        "market_observations": {
            "market_cap_usd": 50_000_000,
            "dex_pool_liquidity_usd": 10_000,
            "dex_pool_volume_24h_usd": 20_000,
        },
    }
    monkeypatch.setattr(research, "inspect_first_party_page", lambda *a, **k: (
        (_ for _ in ()).throw(AssertionError("No website should be fetched"))
    ))
    report = research.research_token_project_prospects([candidate])
    assert report["projects_researched"] == 1
    assert report["official_website_count"] == 0
    assert report["missing_official_website_count"] == 1
    assert report["prospect_count"] == 1
    prospect = report["prospects"][0]
    assert prospect["service_opportunities"][0]["service"] == "CEX_DEX_LIQUIDITY_PROVISION_AND_MANAGEMENT"
    assert prospect["public_contacts"][0]["channel_value"] == "https://t.me/nohomepage"
    assert prospect["first_party_research"]["status"] == "NO_OFFICIAL_WEBSITE_IN_DISCOVERY_METADATA"
    assert prospect["qualification_usable"] is False
    assert prospect["outreach_sent"] is False


def test_market_data_prospect_survives_first_party_website_fetch_failure(monkeypatch):
    candidate = _candidate()
    monkeypatch.setattr(research, "inspect_first_party_page", lambda *a, **k: (
        (_ for _ in ()).throw(RuntimeError("private request URL"))
    ))
    report = research.research_token_project_prospects([candidate])
    assert report["prospect_count"] == 1
    assert report["projects"][0]["official_website_status"] == "FETCH_FAILED"
    assert report["projects"][0]["service_opportunities"][0]["service"] == "CEX_MARKET_MAKING_AND_LIQUIDITY_MANAGEMENT"
    assert report["errors"] == [{
        "token_symbol": "EXM", "stage": "FIRST_PARTY_RESEARCH", "error_type": "RuntimeError",
    }]


def test_project_research_candidate_limit_is_bounded_to_twenty():
    import pytest
    with pytest.raises(ValueError, match="between 1 and 20"):
        research.research_token_project_prospects([], max_candidates=21)


def test_web_link_type_is_recognized_as_official_project_website():
    candidate = {
        "project_url": "https://dexscreener.com/ethereum/0x123",
        "links": [
            {"type": "telegram", "url": "https://t.me/example"},
            {"type": "web", "url": "https://example.org"},
        ],
    }
    assert research._project_url(candidate) == "https://example.org"


def test_active_low_liquidity_dex_pool_maps_to_liquidity_service_review():
    opportunities = research._service_opportunities(
        {"signals": [{
            "code": "ACTIVE_LOW_LIQUIDITY_DEX_POOL",
            "severity": "MEDIUM",
            "evidence_scope": "INDIVIDUAL_DEX_POOL",
            "interpretation": "Observed active pool with low reported liquidity.",
            "observed_value": {"pool_liquidity_usd": 80_000, "volume_24h_usd": 500_000},
        }]},
        {"findings": []},
        {"potential_crypto_payment_integration_fit": False},
    )
    assert len(opportunities) == 1
    assert opportunities[0]["service"] == "CEX_DEX_LIQUIDITY_PROVISION_AND_MANAGEMENT"
    assert opportunities[0]["qualification_usable"] is False
    assert opportunities[0]["human_review_required"] is True


def test_payment_activity_is_combined_across_bounded_first_party_pages(monkeypatch):
    candidate = _candidate()
    candidate["market_observations"] = {}
    monkeypatch.setattr(research, "inspect_first_party_page", lambda *a, **k: {
        "source_url": "https://example.org/",
        "page_title": "Example homepage",
        "text": "Example runs payment infrastructure.",
        "retrieved_at": "2027-01-02T10:00:00+00:00",
    })
    monkeypatch.setattr(research, "detect_liquidity_need_candidate", lambda *a, **k: {"findings": []})
    monkeypatch.setattr(research, "assess_hft_first_party_observation", lambda *a, **k: {"findings": []})

    def payment_assessment(observation, **kwargs):
        if observation["source_url"].endswith("/payments"):
            findings = [{
                "activity_category": "MERCHANT_OR_B2B_ACTIVITY",
                "activity_phrase": "merchants",
                "excerpt": "Our merchants use the platform.",
            }]
        else:
            findings = [{
                "activity_category": "PAYMENT_PLATFORM_OR_CHECKOUT_ACTIVITY",
                "activity_phrase": "payment infrastructure",
                "excerpt": "We run payment infrastructure.",
            }]
        return {
            "source_url": observation["source_url"],
            "page_title": observation["page_title"],
            "retrieved_at": observation["retrieved_at"],
            "findings": findings,
            "potential_crypto_payment_integration_fit": False,
        }

    monkeypatch.setattr(research, "assess_crypto_payment_first_party_observation", payment_assessment)
    monkeypatch.setattr(research, "fetch_discovered_research_pages", lambda *a, **k: {
        "pages": {
            "payment_infrastructure": [{
                "status": "FETCHED_UNREVIEWED",
                "observation": {
                    "purpose": "payment_infrastructure",
                    "source_url": "https://example.org/payments",
                    "page_title": "Payments",
                    "text": "Our merchants use the platform.",
                    "retrieved_at": "2027-01-02T10:01:00+00:00",
                },
            }],
            "market_activity": [],
        },
    })
    monkeypatch.setattr(research, "discover_company_contact_channels", lambda **k: {
        "candidates": [{
            "channel_type": "OFFICIAL_EMAIL",
            "channel_value": "partnerships@example.org",
        }],
        "pages_inspected": 1,
        "errors": [],
    })

    report = research.research_token_project_prospects([candidate])
    assert report["prospect_count"] == 1
    prospect = report["prospects"][0]
    assert prospect["service_opportunities"][0]["service"] == "CRYPTO_PAYMENT_INTEGRATION"
    assert prospect["service_opportunities"][0]["source_url"] == "https://example.org/"
    assert prospect["first_party_research"]["related_pages"][0]["source_url"] == "https://example.org/payments"
    assert report["first_party_pages_fetched"] == 2
    assert prospect["qualification_usable"] is False


def test_first_party_hft_activity_is_mapped_to_review_only_service_fit():
    opportunities = research._service_opportunities(
        {"signals": []},
        {"findings": []},
        {"potential_crypto_payment_integration_fit": False},
        {"source_url": "https://example.org/markets", "page_title": "Markets",
         "retrieved_at": "2027-01-02T10:00:00+00:00", "findings": [
            {"activity_category": "HIGH_FREQUENCY_TRADING",
             "activity_phrase": "high-frequency trading",
             "excerpt": "We operate high-frequency trading infrastructure."},
            {"activity_category": "MARKET_MAKING",
             "activity_phrase": "market making",
             "excerpt": "We provide market making."},
            {"activity_category": "PROPRIETARY_TRADING",
             "activity_phrase": "proprietary trading",
             "excerpt": "We run proprietary trading strategies."},
         ]},
    )
    assert [item["service"] for item in opportunities] == [
        "HFT_EXECUTION_INFRASTRUCTURE_REVIEW",
        "MARKET_MAKING_AND_LIQUIDITY_MANAGEMENT",
    ]
    assert all(item["severity"] == "ACTIVITY_FIT_REVIEW" for item in opportunities)
    assert all(item["qualification_usable"] is False for item in opportunities)
    assert all(item["qualification_effect"] == "NONE" for item in opportunities)
    assert all(item["human_review_required"] is True for item in opportunities)
    assert opportunities[0]["source_url"] == "https://example.org/markets"
    assert "does not establish a weakness" in opportunities[0]["interpretation"]


def test_project_report_explains_insufficient_evidence_and_coverage(monkeypatch):
    candidate = _candidate()
    candidate["market_observations"] = {}
    monkeypatch.setattr(research, "detect_market_gap_signals", lambda *a, **k: {"signals": []})
    monkeypatch.setattr(research, "inspect_first_party_page", lambda *a, **k: {
        "source_url": "https://example.org/", "page_title": "Example",
        "text": "A protocol.", "retrieved_at": "2027-01-02T10:00:00+00:00",
    })
    monkeypatch.setattr(research, "detect_liquidity_need_candidate", lambda *a, **k: {"findings": []})
    monkeypatch.setattr(research, "assess_hft_first_party_observation", lambda *a, **k: {"findings": []})
    monkeypatch.setattr(research, "assess_crypto_payment_first_party_observation", lambda *a, **k: {
        "potential_crypto_payment_integration_fit": False, "findings": [],
    })
    monkeypatch.setattr(research, "fetch_discovered_research_pages", lambda *a, **k: {
        "pages": {"market_activity": [], "payment_infrastructure": []}
    })
    report = research.research_token_project_prospects([candidate])
    project = report["projects"][0]
    assert report["prospect_count"] == 0
    assert report["no_opportunity_reason_counts"] == {
        "NO_RELEVANT_SIGNAL_OBSERVED_IN_AVAILABLE_EVIDENCE": 1
    }
    assert report["research_coverage_counts"]["with_first_party_page"] == 1
    assert project["research_coverage"]["first_party_page_fetched"] is True
    assert project["research_coverage"]["market_data_available"] is False


def test_public_procurement_signal_is_reported_separately_from_market_readiness(monkeypatch):
    monkeypatch.setattr(research, "detect_market_gap_signals", lambda *a, **k: {"signals": []})
    monkeypatch.setattr(research, "inspect_first_party_page", lambda *a, **k: {
        "source_url": "https://example.org/market-making",
        "page_title": "Market making",
        "text": "We are seeking a market-making partner for our upcoming token launch.",
        "retrieved_at": "2027-01-02T10:01:00+00:00",
    })
    monkeypatch.setattr(research, "detect_liquidity_need_candidate", lambda *a, **k: {"findings": []})
    monkeypatch.setattr(research, "assess_hft_first_party_observation", lambda *a, **k: {"findings": []})
    monkeypatch.setattr(research, "assess_crypto_payment_first_party_observation", lambda *a, **k: {
        "potential_crypto_payment_integration_fit": False, "findings": [],
    })

    report = research.research_token_project_prospects([_candidate()])
    project = report["projects"][0]
    assert project["buying_intent_signal_count"] == 1
    signal = project["buying_intent_signals"][0]
    assert signal["classification"] == "ACTIVE_PROCUREMENT"
    assert signal["published_at"] is None
    assert signal["qualification_effect"] == "NONE"
    assert project["prospect_status"] == "NO_SERVICE_RELEVANT_WEAKNESS_FOUND"
    assert report["buying_intent_signal_count"] == 1
    assert project["buyer_readiness"]["record_type"] == "PUBLIC_BUYER_READINESS_EVIDENCE_PROFILE"
    assert project["buyer_readiness"]["dimensions"]["budget"]["status"] == "UNKNOWN"


def test_token_project_dossier_includes_exact_asset_market_history():
    candidate = _candidate()
    candidate.pop("project_url")
    candidate["network_id"] = "eip155:1"
    network_id = candidate["network_id"]
    asset_identifier = candidate["token_address"]
    history = [{
        "network_id": network_id,
        "asset_identifier": asset_identifier,
        "venue_id": "dexscreener",
        "provider_id": "dexscreener",
        "metric_name": "volume_24h_usd",
        "metric_value": "100000",
        "unit": "USD",
        "provider_id": "dexscreener",
        "retrieved_at": "2027-01-01T10:00:00+00:00",
        "source_url": "https://data.example.org/volume",
        "freshness_status": "FRESH",
        "verification_status": "UNVERIFIED",
        "period_start": None,
        "period_end": None,
    }]
    report = research.research_token_project_prospects(
        [candidate],
        market_history_by_asset={f"{network_id}|{asset_identifier}": history},
    )
    profile = report["projects"][0]["market_quality_profile"]
    assert profile["history_available"] is True
    assert profile["network_id"] == network_id
    assert profile["asset_identifier"] == asset_identifier
    assert profile["metric_groups"][0]["sample_count"] == 1
    assert profile["metric_groups"][0]["coefficient_of_variation_pct"] is None
    assert profile["qualification_effect"] == "NONE"



def test_first_party_hft_need_is_extracted_and_classified_separately():
    signals = research._public_buying_intent_candidates({
        "source_url": "https://example.org/markets",
        "page_title": "Markets",
        "text": "We need low-latency execution infrastructure for high-frequency trading.",
        "retrieved_at": "2027-01-02T10:00:00+00:00",
    }, source_type="FIRST_PARTY_PROJECT_RESEARCH_PAGE")
    assert signals
    assert signals[0]["classification"] == "EXPLICIT_NEED"
    assert signals[0]["service"] == "hft"


def test_first_party_weak_orderbook_excerpt_is_extracted_as_inferred_need():
    signals = research._public_buying_intent_candidates({
        "source_url": "https://example.org/markets",
        "page_title": "Markets",
        "text": "The token has thin order-book liquidity across venues.",
        "retrieved_at": "2027-01-02T10:00:00+00:00",
    }, source_type="FIRST_PARTY_PROJECT_RESEARCH_PAGE")
    assert signals
    assert signals[0]["classification"] == "INFERRED_NEED"
    assert signals[0]["service"] == "cex_dex_liquidity"



def test_market_history_uses_canonical_network_for_discovery_chain_slug(monkeypatch):
    def offline_page(*args, **kwargs):
        raise RuntimeError("offline")
    monkeypatch.setattr(research, "inspect_first_party_page", offline_page)
    candidate = _candidate()
    candidate["chain_id"] = "ethereum"
    history_key = f"eip155:1|{candidate['token_address']}"
    report = research.research_token_project_prospects(
        [candidate],
        market_history_by_asset={history_key: [{
            "network_id": "eip155:1",
            "asset_identifier": candidate["token_address"],
            "venue_id": "dex:uniswap:pool",
            "metric_name": "dex_volume_24h_usd",
            "metric_value": "100000",
            "unit": "USD/24h",
            "provider_id": "dexscreener",
            "source_url": "https://api.dexscreener.com/token-pairs/v1/ethereum/token",
            "retrieved_at": "2027-01-02T10:00:00+00:00",
            "freshness_status": "FRESH",
            "verification_status": "UNVERIFIED",
            "period_start": "2027-01-01T10:00:00+00:00",
            "period_end": "2027-01-02T10:00:00+00:00",
        }]},
    )
    profile = report["projects"][0]["market_quality_profile"]
    assert profile["network_id"] == "eip155:1"
    assert profile["history_available"] is True


def test_no_demonstrated_need_observations_do_not_inflate_buying_intent_signal_count(monkeypatch):
    monkeypatch.setattr(research, "detect_market_gap_signals", lambda *a, **k: {"signals": []})
    monkeypatch.setattr(research, "inspect_first_party_page", lambda *a, **k: {
        "source_url": "https://example.org/",
        "page_title": "Project",
        "text": "Our project has a market maker and a liquidity pool.",
        "retrieved_at": "2027-01-02T10:01:00+00:00",
        "structured_data": [],
    })
    monkeypatch.setattr(research, "fetch_discovered_research_pages", lambda *a, **k: {
        "pages": {}, "candidate_pages_attempted": 0, "candidate_pages_fetched": 0, "errors": [],
    })
    monkeypatch.setattr(research, "detect_liquidity_need_candidate", lambda *a, **k: {"findings": []})
    monkeypatch.setattr(research, "assess_hft_first_party_observation", lambda *a, **k: {"findings": []})
    monkeypatch.setattr(research, "assess_crypto_payment_first_party_observation", lambda *a, **k: {
        "potential_crypto_payment_integration_fit": False, "findings": [],
    })

    report = research.research_token_project_prospects([_candidate()])
    project = report["projects"][0]
    assert project["buying_intent_assessment_count"] >= 1
    assert project["buying_intent_signal_count"] == 0
    assert report["buying_intent_signal_count"] == 0
    assert report["buying_intent_assessment_count"] >= 1
