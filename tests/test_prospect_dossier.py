from bd_master.research.prospect_dossier import build_prospect_dossier


def sample():
    return {
        "candidate": {
            "name": "Example Token", "symbol": "EXT",
            "chain_id": "eip155:1", "token_address": "0xabc",
        },
        "market_research": {
            "source_name": "DEX Screener",
            "pairs": [{
                "dex_id": "uniswap", "volume_24h_usd": 12000,
                "liquidity_usd": None, "url": "https://dexscreener.com/ethereum/0xabc",
            }],
        },
        "market_summary": {
            "observed_pair_count": 1, "venue_count": 1,
            "venues": ["uniswap"], "highest_reported_pool_liquidity_usd": None,
            "highest_reported_pool_volume_24h_usd": 12000,
            "market_metrics_status": "OBSERVED",
        },
        "identity_research": {
            "status": "IDENTITY_CANDIDATE_FOUND",
            "token_issuer_ownership": "UNVERIFIED",
        },
        "first_party_research": {
            "observations": [{
                "page_category": "decision_makers",
                "text_excerpt": "Founder profile",
                "source_url": "https://example.org/team",
                "retrieved_at": "2026-12-30T07:00:00+00:00",
            }],
            "commercial_claim_reviews": [{
                "review_status": "UNREVIEWED_FIRST_PARTY_DISCLOSURE",
                "independent_corroboration": False,
                "qualification_effect": "NONE",
            }],
            "service_aligned_public_contacts": {"hft_market_making": []},
            "decision_maker_candidates": [],
        },
        "commercial_qualification": {
            "missing_requirements": ["independent corroboration", "commercial capacity"],
        },
    }


def test_dossier_preserves_source_attribution_and_unknown_metrics():
    dossier = build_prospect_dossier(sample())
    assert dossier["record_type"] == "BD_MASTER_PROSPECT_RESEARCH_DOSSIER"
    assert dossier["candidate"]["network"] == "eip155:1"
    market = next(item for item in dossier["evidence_observations"] if item["category"] == "DEX_MARKET" and item["metric"] == "liquidity_usd")
    assert market["value"] is None
    assert market["source_provider"] == "DEX Screener"
    assert market["source_url"] == "https://dexscreener.com/ethereum/0xabc"
    assert all(item["qualification_effect"] == "NONE" for item in dossier["evidence_observations"])


def test_dossier_does_not_promote_first_party_claims_or_contacts_to_qualification():
    dossier = build_prospect_dossier(sample())
    assert dossier["evidence_checks"]["issuer_ownership"] is False
    assert dossier["evidence_checks"]["independent_buying_signal"] is False
    assert dossier["evidence_checks"]["commercial_capacity"] is False
    assert dossier["lead_status"] == "RESEARCH_ONLY_REVIEW_REQUIRED"
    assert dossier["qualification_usable"] is False
    assert dossier["submission_created"] is False
    assert dossier["outreach_performed"] is False
    assert dossier["data_policy"]["paid_enrichment_used"] is False


def test_dossier_rejects_missing_exact_token_identity():
    data = sample()
    data["candidate"]["token_address"] = ""
    try:
        build_prospect_dossier(data)
    except ValueError as exc:
        assert "exact chain identifier" in str(exc)
    else:
        raise AssertionError("missing token identity must fail closed")


def test_dossier_exposes_pipeline_specific_claim_counts_and_reviewer_actions():
    data = sample()
    data["first_party_research"]["commercial_claim_reviews"] = [
        {"pipeline": "market_making_hft", "review_status": "UNREVIEWED_FIRST_PARTY_DISCLOSURE"},
        {"pipeline": "crypto_payments", "review_status": "UNREVIEWED_FIRST_PARTY_DISCLOSURE"},
        {"pipeline": "market_making_hft", "review_status": "UNREVIEWED_FIRST_PARTY_DISCLOSURE"},
    ]
    data["first_party_research"]["service_aligned_public_contacts"] = {
        "hft": [{"service_role_alignment": "HIGH", "buying_authority_established": False}],
        "crypto_payment_infrastructure": [
            {"service_role_alignment": "UNRANKED", "buying_authority_established": False}
        ],
    }
    dossier = build_prospect_dossier(data)
    assert dossier["commercial_claim_review_counts_by_pipeline"] == {
        "market_making_hft": 2, "crypto_payments": 1,
    }
    assert dossier["evidence_checks"]["service_aligned_hft_contact"] is True
    assert dossier["evidence_checks"]["service_aligned_payment_contact"] is False
    assert dossier["evidence_checks"]["independent_corroboration"] is False
    assert len(dossier["reviewer_next_steps"]) == 6
    assert dossier["qualification_usable"] is False


def test_dossier_reads_canonical_hft_contact_route_from_research_output():
    data = sample()
    data["first_party_research"]["service_aligned_public_contacts"] = {
        "hft_market_making": [{
            "full_name": "Alex Example", "role": "Head of Trading",
            "source_url": "https://example.org/team",
            "service_role_alignment": "HIGH",
            "buying_authority_established": False,
        }],
        "market_making": [],
        "cex_dex_liquidity_management": [],
        "crypto_payment_infrastructure": [],
    }
    dossier = build_prospect_dossier(data)
    assert dossier["evidence_checks"]["service_aligned_hft_contact"] is True
    assert dossier["service_opportunity_reviews"]["market_making_hft"]["high_alignment_public_contact"] is True
    assert dossier["service_opportunity_reviews"]["market_making_hft"]["status"] == "RESEARCH_ONLY_REVIEW_REQUIRED"
    assert dossier["qualification_usable"] is False


def test_dossier_keeps_market_making_and_payment_opportunities_separate():
    data = sample()
    data["first_party_research"]["commercial_claim_reviews"] = [
        {"pipeline": "market_making_hft", "review_status": "UNREVIEWED_FIRST_PARTY_DISCLOSURE"},
        {"pipeline": "crypto_payments", "review_status": "UNREVIEWED_FIRST_PARTY_DISCLOSURE"},
    ]
    data["first_party_research"]["service_aligned_public_contacts"] = {
        "hft_market_making": [{
            "full_name": "Alex Example", "role": "Head of Trading",
            "source_url": "https://example.org/team", "service_role_alignment": "HIGH",
        }],
        "crypto_payment_infrastructure": [{
            "full_name": "Jamie Example", "role": "Payments Director",
            "source_url": "https://example.org/team", "service_role_alignment": "HIGH",
        }],
    }
    dossier = build_prospect_dossier(data)
    market = dossier["service_opportunity_reviews"]["market_making_hft"]
    payments = dossier["service_opportunity_reviews"]["crypto_payments"]
    assert market["first_party_claim_count"] == 1
    assert market["high_alignment_public_contact"] is True
    assert payments["first_party_claim_count"] == 1
    assert payments["high_alignment_public_contact"] is True
    assert market["independent_buying_signal_verified"] is False
    assert payments["operational_payment_activity_verified"] is False
    assert dossier["qualification_usable"] is False


def test_dossier_preserves_first_party_claim_excerpt_as_unreviewed_evidence_observation():
    data = sample()
    data["first_party_research"]["commercial_claim_reviews"] = [{
        "pipeline": "market_making_hft",
        "source_url": "https://example.org/markets",
        "retrieved_at": "2026-12-30T07:00:00+00:00",
        "review_status": "UNREVIEWED_FIRST_PARTY_DISCLOSURE",
        "independent_corroboration": False,
        "qualification_effect": "NONE",
        "claims": [{
            "claim": "market_expansion_activity",
            "matched_phrase": "market expansion activity",
            "excerpt": "Example Protocol is expanding its trading pairs and adding new venues.",
        }],
    }]
    dossier = build_prospect_dossier(data)
    observation = next(
        item for item in dossier["evidence_observations"]
        if item["category"] == "FIRST_PARTY_COMMERCIAL_DISCLOSURE"
    )
    assert observation["metric"] == "market_expansion_activity"
    assert observation["value"] == "Example Protocol is expanding its trading pairs and adding new venues."
    assert observation["source_url"] == "https://example.org/markets"
    assert observation["review_status"] == "UNREVIEWED_FIRST_PARTY_DISCLOSURE"
    assert observation["independent_corroboration"] is False
    assert observation["qualification_effect"] == "NONE"


def test_dossier_preserves_external_publication_candidates_without_qualifying_them():
    data = sample()
    data["external_corroboration"] = {
        "status": "CANDIDATES_FOUND",
        "candidate_count": 1,
        "qualification_usable": False,
        "candidates": [{
            "record_type": "INDEPENDENT_ACTIVITY_CORROBORATION_CANDIDATE",
            "pipeline": "market_making_hft",
            "source_name": "Industry publication",
            "publisher": "Example Research",
            "source_url": "https://industry.example/articles/example-token",
            "title": "Example Token expands liquidity programme",
            "summary": "The project is expanding liquidity provision.",
            "published_at": "2026-12-29T10:00:00+00:00",
            "observed_at": "2026-12-30T07:00:00+00:00",
            "matched_claims": [{
                "claim_category": "DIRECT_MARKET_MAKING",
                "matched_phrases": ["liquidity provision"],
            }],
            "status": "INDEPENDENT_SUPPORT_CANDIDATE",
            "review_status": "UNREVIEWED",
            "qualification_usable": False,
        }],
    }
    dossier = build_prospect_dossier(data)
    assert dossier["external_corroboration_candidate_count"] == 1
    assert dossier["external_corroboration_candidates"][0]["publisher"] == "Example Research"
    observation = next(
        item for item in dossier["evidence_observations"]
        if item["category"] == "EXTERNAL_PUBLICATION_SIGNAL"
    )
    assert observation["source_url"] == "https://industry.example/articles/example-token"
    assert observation["publisher"] == "Example Research"
    assert observation["review_status"] == "UNREVIEWED_EXTERNAL_CORROBORATION_CANDIDATE"
    assert observation["qualification_usable"] is False
    assert observation["qualification_effect"] == "NONE"
    assert dossier["evidence_checks"]["independent_corroboration"] is False
    assert dossier["qualification_usable"] is False
    assert len(dossier["reviewer_next_steps"]) == 6
