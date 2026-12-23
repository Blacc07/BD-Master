import pytest

from bd_master.sources.stablecoin_page_evidence import (
    StablecoinPageEvidenceError,
    assess_stablecoin_page_observations,
    build_issuer_disclosure_from_page,
    build_redemption_disclosure_from_page,
    build_reserve_attestation_from_page,
)

ADDR = "0x" + "a" * 40
NOW = "2026-12-23T12:00:00+00:00"


def page(url, text, title="Example page"):
    return {"source_url": url, "page_title": title, "text": text,
            "retrieved_at": "2026-12-20T10:00:00+00:00", "review_status": "UNREVIEWED",
            "qualification_effect": "NONE_REQUIRES_HUMAN_EVIDENCE_CAPTURE"}


def test_issuer_page_extracts_only_exact_asset_chain_and_contract_context():
    p = page("https://issuer.example/assets",
             f"Example Issuer asset register: Example Dollar is issued on chain 1 at contract {ADDR}.")
    result = build_issuer_disclosure_from_page(
        issuer_name="Example Issuer", official_site_url="https://issuer.example",
        page_observation=p, asset_name="Example Dollar", chain_id="1", token_contract=ADDR,
    )
    assert result["token_contract"] == ADDR
    assert result["backing_type"] == "UNKNOWN"
    assert ADDR in result["excerpt"]


def test_issuer_page_rejects_missing_exact_contract():
    p = page("https://issuer.example/assets", "Example Dollar is available on chain 1 for customers.")
    with pytest.raises(StablecoinPageEvidenceError, match="anchor"):
        build_issuer_disclosure_from_page(issuer_name="Example Issuer",
            official_site_url="https://issuer.example", page_observation=p,
            asset_name="Example Dollar", chain_id="1", token_contract=ADDR)


def test_reserve_page_extracts_exact_asset_references():
    p = page("https://assurance.example/report",
             f"Example Issuer reserve report for Example Dollar, chain 1, contract {ADDR}; balances reported.")
    result = build_reserve_attestation_from_page(provider_name="Assurance LLP", page_observation=p,
        issuer_name="Example Issuer", asset_name="Example Dollar", chain_id="1",
        token_contract=ADDR, published_at="2026-11-15T00:00:00+00:00", report_period_end="2026-10-31")
    assert result["provider_name"] == "Assurance LLP"
    assert ADDR in result["excerpt"]


def test_redemption_page_requires_actual_redemption_reference():
    p = page("https://issuer.example/legal", "Example Issuer terms for Example Dollar and customer conversion.")
    with pytest.raises(StablecoinPageEvidenceError, match="does not mention redemption"):
        build_redemption_disclosure_from_page(page_observation=p,
            issuer_name="Example Issuer", asset_name="Example Dollar")


def test_only_first_party_research_observations_are_accepted():
    p = page("https://issuer.example/assets", f"Example Dollar chain 1 contract {ADDR}.")
    p["review_status"] = "APPROVED"
    with pytest.raises(StablecoinPageEvidenceError, match="unreviewed"):
        build_issuer_disclosure_from_page(issuer_name="Example Issuer",
            official_site_url="https://issuer.example", page_observation=p,
            asset_name="Example Dollar", chain_id="1", token_contract=ADDR)


def test_full_page_assessment_remains_non_qualifying_and_unreviewed():
    issuer_page = page("https://issuer.example/assets",
        f"Example Issuer Example Dollar chain 1 contract {ADDR}; asset register.")
    reserve_page = page("https://assurance.example/report",
        f"Example Issuer Example Dollar chain 1 contract {ADDR}; reserves reported.")
    redemption_page = page("https://issuer.example/redeem",
        "Example Issuer explains redemption of Example Dollar subject to terms.")
    result = assess_stablecoin_page_observations(
        issuer_name="Example Issuer", official_site_url="https://issuer.example",
        asset_name="Example Dollar", chain_id="1", token_contract=ADDR,
        issuer_page=issuer_page, reserve_page=reserve_page, redemption_page=redemption_page,
        provider_name="Assurance LLP", reserve_published_at="2026-11-15T00:00:00+00:00",
        reserve_period_end="2026-10-31", assessed_at=NOW,
    )
    assert result["assessment_status"] == "ASSESSMENT_SUPPORTED"
    assert result["page_research_integration"] == "EXPLICIT_URLS_ONLY"
    assert result["source_page_observations_reviewed"] is False
    assert result["qualification_usable"] is False


def test_missing_reserve_page_is_incomplete_not_rejected():
    issuer_page = page("https://issuer.example/assets",
        f"Example Issuer Example Dollar chain 1 contract {ADDR}; asset register.")
    result = assess_stablecoin_page_observations(
        issuer_name="Example Issuer", official_site_url="https://issuer.example",
        asset_name="Example Dollar", chain_id="1", token_contract=ADDR,
        issuer_page=issuer_page, reserve_page=None, redemption_page=None,
        provider_name=None, reserve_published_at=None, reserve_period_end=None, assessed_at=NOW,
    )
    assert result["assessment_status"] == "INCOMPLETE_OR_STALE"
    assert result["qualification_usable"] is False
