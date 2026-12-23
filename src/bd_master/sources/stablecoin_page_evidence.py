"""Bridge explicitly fetched first-party pages into stablecoin evidence candidates.

The adapter extracts bounded excerpts from existing first-party page observations.
It does not discover URLs, crawl sites, authenticate documents, or qualify assets.
"""
from __future__ import annotations

from datetime import datetime
from urllib.parse import urlparse

from bd_master.sources.stablecoin_evidence import assess_stablecoin_evidence


class StablecoinPageEvidenceError(ValueError):
    """A first-party page observation cannot safely support the requested evidence."""


def _page(page: dict, label: str) -> tuple[str, str, str, str]:
    if not isinstance(page, dict):
        raise StablecoinPageEvidenceError(f"{label} page observation must be an object")
    if page.get("review_status") != "UNREVIEWED" or page.get("qualification_effect") != "NONE_REQUIRES_HUMAN_EVIDENCE_CAPTURE":
        raise StablecoinPageEvidenceError(f"{label} must be an unreviewed first-party research page observation")
    url, title, text, observed = (page.get("source_url"), page.get("page_title"),
                                  page.get("text"), page.get("retrieved_at"))
    parsed = urlparse(url) if isinstance(url, str) else None
    if not parsed or parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise StablecoinPageEvidenceError(f"{label} source_url must be a credential-free HTTPS URL")
    if not isinstance(title, str) or not title.strip():
        raise StablecoinPageEvidenceError(f"{label} page_title is required")
    if not isinstance(text, str) or not text.strip() or len(text) > 20000:
        raise StablecoinPageEvidenceError(f"{label} text must contain at most 20,000 characters")
    if not isinstance(observed, str):
        raise StablecoinPageEvidenceError(f"{label} retrieved_at is required")
    try:
        timestamp = datetime.fromisoformat(observed.replace("Z", "+00:00"))
    except ValueError as exc:
        raise StablecoinPageEvidenceError(f"{label} retrieved_at must be ISO-8601") from exc
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise StablecoinPageEvidenceError(f"{label} retrieved_at must include a timezone")
    return url, title.strip(), text, timestamp.isoformat()


def _bounded_excerpt(text: str, terms: tuple[str, ...], label: str, anchor: str | None = None) -> str:
    folded = text.casefold()
    if anchor:
        start = folded.find(anchor.casefold())
        if start < 0:
            raise StablecoinPageEvidenceError(f"{label} page does not contain the exact anchor reference")
        left, right = max(0, start - 2500), min(len(text), start + len(anchor) + 2500)
    else:
        positions = [folded.find(term.casefold()) for term in terms]
        if any(position < 0 for position in positions):
            raise StablecoinPageEvidenceError(f"{label} page is missing one or more exact evidence references")
        left, right = max(0, min(positions) - 1200), min(len(text), max(positions) + 1200)
    excerpt = text[left:right].strip()
    excerpt_folded = excerpt.casefold()
    missing = [term for term in terms if term.casefold() not in excerpt_folded]
    if missing:
        raise StablecoinPageEvidenceError(f"{label} references are not present together in one bounded excerpt")
    if len(excerpt) < 30:
        raise StablecoinPageEvidenceError(f"{label} extracted excerpt is too short")
    return excerpt[:6000]


def build_issuer_disclosure_from_page(*, issuer_name: str, official_site_url: str,
                                      page_observation: dict, asset_name: str,
                                      chain_id: str, token_contract: str,
                                      backing_type: str = "UNKNOWN") -> dict:
    """Build issuer evidence only when the exact asset, chain and address co-occur."""
    url, title, text, retrieved = _page(page_observation, "issuer")
    if not isinstance(issuer_name, str) or not issuer_name.strip() or not isinstance(asset_name, str) or not asset_name.strip():
        raise StablecoinPageEvidenceError("issuer_name and asset_name are required")
    excerpt = _bounded_excerpt(text, (asset_name, chain_id, token_contract), "issuer", token_contract)
    return {
        "issuer_name": issuer_name.strip(), "asset_name": asset_name.strip(),
        "official_site_url": official_site_url, "source_page_url": url,
        "source_page_title": title, "excerpt": excerpt, "observed_at": retrieved,
        "chain_id": chain_id, "token_contract": token_contract, "backing_type": backing_type,
        "page_observation_status": "UNREVIEWED",
    }


def build_reserve_attestation_from_page(*, provider_name: str, page_observation: dict,
                                        issuer_name: str, asset_name: str, chain_id: str,
                                        token_contract: str, published_at: str,
                                        report_period_end: str) -> dict:
    """Build a report-reference candidate; report dates/provider are caller supplied."""
    url, title, text, _ = _page(page_observation, "reserve report")
    excerpt = _bounded_excerpt(text, (issuer_name, asset_name, chain_id, token_contract),
                               "reserve report", token_contract)
    return {
        "provider_name": provider_name, "source_url": url, "report_title": title,
        "excerpt": excerpt, "published_at": published_at, "report_period_end": report_period_end,
        "issuer_name": issuer_name, "asset_name": asset_name, "chain_id": chain_id,
        "token_contract": token_contract, "page_observation_status": "UNREVIEWED",
    }


def build_redemption_disclosure_from_page(*, page_observation: dict,
                                          issuer_name: str, asset_name: str) -> dict:
    """Build an issuer redemption-terms candidate from one fetched issuer page."""
    url, title, text, retrieved = _page(page_observation, "redemption")
    folded = text.casefold()
    if not any(term in folded for term in ("redeem", "redemption")):
        raise StablecoinPageEvidenceError("Redemption page does not mention redemption")
    excerpt = _bounded_excerpt(text, (issuer_name, asset_name), "redemption")
    return {
        "issuer_name": issuer_name, "asset_name": asset_name,
        "source_page_url": url, "source_page_title": title,
        "excerpt": excerpt, "observed_at": retrieved,
        "page_observation_status": "UNREVIEWED",
    }


def assess_stablecoin_page_observations(*, issuer_name: str, official_site_url: str,
                                        asset_name: str, chain_id: str, token_contract: str,
                                        issuer_page: dict, reserve_page: dict | None,
                                        redemption_page: dict | None, provider_name: str | None,
                                        reserve_published_at: str | None,
                                        reserve_period_end: str | None, assessed_at: str) -> dict:
    """Build and assess evidence from explicit page observations; missing pages stay missing."""
    issuer = build_issuer_disclosure_from_page(
        issuer_name=issuer_name, official_site_url=official_site_url, page_observation=issuer_page,
        asset_name=asset_name, chain_id=chain_id, token_contract=token_contract,
    )
    reserve = None
    if reserve_page is not None:
        if not provider_name or not reserve_published_at or not reserve_period_end:
            raise StablecoinPageEvidenceError("Reserve provider and report dates are required with a reserve page")
        reserve = build_reserve_attestation_from_page(
            provider_name=provider_name, page_observation=reserve_page, issuer_name=issuer_name,
            asset_name=asset_name, chain_id=chain_id, token_contract=token_contract,
            published_at=reserve_published_at, report_period_end=reserve_period_end,
        )
    redemption = (build_redemption_disclosure_from_page(
        page_observation=redemption_page, issuer_name=issuer_name, asset_name=asset_name,
    ) if redemption_page is not None else None)
    result = assess_stablecoin_evidence(
        issuer_disclosure=issuer, reserve_attestation=reserve,
        redemption_disclosure=redemption, assessed_at=assessed_at,
    )
    result["page_research_integration"] = "EXPLICIT_URLS_ONLY"
    result["source_page_observations_reviewed"] = False
    result["qualification_usable"] = False
    return result
