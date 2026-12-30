from urllib.parse import urlparse

from bd_master.research.procurement_discovery import (
    _classify_status, _liquidity_subcategory, _matches_service,
    discover_procurement_candidates,
)


class SearchProvider:
    def __init__(self, results):
        self.results = results

    def search(self, query, limit=10):
        return self.results


def _run(company_name, opportunity_type, title, body, monkeypatch, url, published_at="2026-12-30T10:00:00+00:00"):
    monkeypatch.setattr(
        "bd_master.research.procurement_discovery.inspect_first_party_page",
        lambda _official, page_url, _purpose: {
            "source_url": page_url,
            "page_title": title,
            "text": body,
            "retrieved_at": "2026-12-30T12:00:00+00:00",
            "published_at": published_at,
        },
    )
    return discover_procurement_candidates(
        company_id="fixture-company",
        company_name=company_name,
        official_website="https://example.org",
        opportunity_type=opportunity_type,
        trusted_source_domains=(urlparse(url).hostname,),
        provider=SearchProvider([{"title": title, "url": url, "snippet": "Discovery only"}]),
    )


def test_lido_contingent_market_making_mandate_is_not_active_procurement(monkeypatch):
    body = (
        "This proposal asks Lido DAO to authorize a contingent LDO centralized-exchange "
        "liquidity mandate. The Growth Committee has authority to negotiate favorable "
        "conditions with market makers. No deployment occurs unless the Committee "
        "determines CEX liquidity is insufficient. The authorization has a two-year shelf life."
    )
    report = _run(
        "Lido", "market_making",
        "Authorize a Contingent LDO CEX Liquidity Market-Making Mandate",
        body, monkeypatch,
        "https://research.lido.fi/t/authorize-a-contingent-mandate",
    )
    candidate = report["candidates"][0]
    assert candidate["procurement_status"] == "MANDATE_AUTHORIZED_CONTINGENT"
    assert candidate["buying_intent_class"] == "MANDATE_AUTHORIZED_CONTINGENT"
    assert candidate["external_provider_required"] is True
    assert candidate["hard_gate_satisfied"] is False


def test_curve_risk_assessment_and_market_monitoring_is_not_active_liquidity_management(monkeypatch):
    body = (
        "The DAO needs replacement coverage for risk assessment and ongoing market monitoring "
        "across Curve primitives. Teams should submit proposals within two weeks. The selected "
        "team will monitor active markets, assess collateral quality and publish risk reports."
    )
    report = _run(
        "Curve", "cex_dex_liquidity",
        "Call for Proposals: Curve Risk Assessment and Market Monitoring",
        body, monkeypatch,
        "https://gov.curve.finance/t/call-for-proposals-curve-risk-assessment-and-market-monitoring/11106",
        published_at="2026-07-07T20:40:00+00:00",
    )
    candidate = report["candidates"][0]
    assert candidate["procurement_status"] == "HISTORICAL"
    assert candidate["buying_intent_class"] == "HISTORICAL_NEED"
    assert candidate["opportunity_subcategory"] == "LIQUIDITY_MONITORING"
    assert candidate["service_attribution_verified"] is False
    assert candidate["service_attribution_reason"] == "MONITORING_OR_ADVISORY_ONLY_NOT_ACTIVE_MANAGEMENT"
    assert candidate["hard_gate_satisfied"] is False
    assert candidate["qualification_effect"] == "NONE"


def test_olympus_gsr_market_making_partner_is_existing_provider_not_new_buyer(monkeypatch):
    body = (
        "Olympus DAO's proposal outlines an agreement for market making services, to be provided by GSR. "
        "The proposal asks to approve GSR as an official market making partner of OHM and "
        "authorizes a treasury loan to GSR for market-making purposes."
    )
    report = _run(
        "Olympus DAO", "market_making",
        "Market Making Proposal from GSR",
        body, monkeypatch,
        "https://forum.olympusdao.finance/d/535-market-making-proposal-from-gsr",
    )
    candidate = report["candidates"][0]
    assert candidate["procurement_status"] == "EXISTING_PROVIDER"
    assert candidate["buying_intent_class"] == "EXISTING_PROVIDER"
    assert candidate["external_provider_required"] is None
    assert candidate["hard_gate_satisfied"] is False


def test_uniswap_tendering_procedure_is_not_a_service_specific_buying_mandate():
    generic = (
        "The DAO can identify a need, define requirements, create a formal tender, "
        "and invite external service providers to submit bids."
    )
    assert _classify_status(generic) == "OPEN_TENDER"
    assert _liquidity_subcategory(generic) == "UNKNOWN"
    assert not _matches_service(generic, "cex_dex_liquidity")
    assert not _matches_service(generic, "market_making")
    assert not _matches_service(generic, "hft")
    assert not _matches_service(generic, "crypto_payments_integration")


def test_liquidity_subcategory_distinguishes_active_management_monitoring_and_advisory():
    assert _liquidity_subcategory("We seek an external liquidity manager to manage liquidity.") == "ACTIVE_LIQUIDITY_MANAGEMENT"
    assert _liquidity_subcategory("Call for proposals for market monitoring and liquidity monitoring.") == "LIQUIDITY_MONITORING"
    assert _liquidity_subcategory("Risk assessment and liquidity advisory services.") == "LIQUIDITY_ADVISORY"
    assert _liquidity_subcategory("A liquidity strategy for treasury allocation.") == "LIQUIDITY_STRATEGY"
