"""Evidence-linked mapping from observed company activity to BD Master services."""
from __future__ import annotations

import re
import tomllib
from pathlib import Path
from urllib.parse import urlparse
from typing import Any

from bd_master.qualification.decision import METRIC_EVIDENCE_CLAIMS, PIPELINE_DIMENSIONS, _source_group

DEFAULT_CATALOGUE_PATH = Path("config/services.toml")


class ServiceCatalogueError(ValueError):
    """Raised when a service catalogue is incomplete or unsafe to apply."""


def load_service_catalogue(path: str | Path = DEFAULT_CATALOGUE_PATH) -> list[dict[str, Any]]:
    """Load and validate the three approved service lines."""
    selected = Path(path)
    try:
        with selected.open("rb") as handle:
            raw = tomllib.load(handle)
    except FileNotFoundError as exc:
        raise ServiceCatalogueError(f"Service catalogue not found: {selected}") from exc
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ServiceCatalogueError(f"Cannot read service catalogue {selected}: {exc}") from exc
    services = raw.get("services")
    if not isinstance(services, list):
        raise ServiceCatalogueError("Catalogue must contain [[services]] entries")
    seen: set[str] = set()
    validated = []
    for index, item in enumerate(services):
        if not isinstance(item, dict):
            raise ServiceCatalogueError(f"services[{index}] must be a table")
        service_id = item.get("id")
        name = item.get("name")
        description = item.get("description")
        value_proposition = item.get("value_proposition")
        customer_problem = item.get("customer_problem")
        recommended_cta = item.get("recommended_cta")
        pipeline = item.get("pipeline")
        if not all(isinstance(value, str) and value.strip() for value in
                   (service_id, name, description, pipeline, value_proposition,
                    customer_problem, recommended_cta)):
            raise ServiceCatalogueError(f"services[{index}] requires id, name, description and pipeline")
        if service_id in seen:
            raise ServiceCatalogueError(f"Duplicate service id: {service_id}")
        seen.add(service_id)
        if pipeline not in PIPELINE_DIMENSIONS:
            raise ServiceCatalogueError(f"Unsupported pipeline for service {service_id}: {pipeline}")
        required = item.get("required_claims", [])
        supporting = item.get("supporting_claims", [])
        minimums = item.get("minimum_metrics", {})
        allowed_claims = set().union(*METRIC_EVIDENCE_CLAIMS[pipeline].values())
        allowed_claims.update({
            "market_expansion_activity", "commercial_capacity",
            "company_identity_and_first_party_presence",
        })
        if pipeline == "market_making_hft":
            allowed_claims.update({
                "market_making_or_hft_activity", "market_making_activity",
                "hft_activity", "cex_dex_liquidity_management",
                "institutional_or_professional_presence", "market_quality_need",
            })
        else:
            allowed_claims.update({
                "operational_business", "payment_platform_or_checkout_activity",
                "crypto_payment_product_or_infrastructure",
                
                "business_customer_or_merchant_focus", "verified_payment_activity",
            })
        if (not isinstance(required, list) or not required
                or any(not isinstance(claim, str) or claim not in allowed_claims for claim in required)):
            raise ServiceCatalogueError(f"Service {service_id} has invalid required_claims")
        if (not isinstance(supporting, list)
                or any(not isinstance(claim, str) or claim not in allowed_claims for claim in supporting)):
            raise ServiceCatalogueError(f"Service {service_id} has invalid supporting_claims")
        if not isinstance(minimums, dict):
            raise ServiceCatalogueError(f"Service {service_id} minimum_metrics must be a table")
        for metric, threshold in minimums.items():
            if metric not in PIPELINE_DIMENSIONS[pipeline]:
                raise ServiceCatalogueError(f"Service {service_id} has unsupported metric {metric}")
            if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not 0 <= threshold <= 100:
                raise ServiceCatalogueError(f"Service {service_id} metric thresholds must be 0-100")
            if not METRIC_EVIDENCE_CLAIMS[pipeline][metric].intersection(set(required) | set(supporting)):
                raise ServiceCatalogueError(
                    f"Service {service_id} threshold {metric} has no corresponding required/supporting claim"
                )
        validated.append({
            "id": service_id, "name": name.strip(), "description": description.strip(),
            "value_proposition": value_proposition.strip(), "customer_problem": customer_problem.strip(),
            "recommended_cta": recommended_cta.strip(), "pipeline": pipeline,
            "required_claims": list(dict.fromkeys(required)),
            "supporting_claims": list(dict.fromkeys(supporting)),
            "minimum_metrics": {key: float(value) for key, value in minimums.items()},
        })
    return validated


_EXTERNAL_PROVIDER_REQUEST_CONTEXT = re.compile(
    r"\b(?:seeking|looking for|evaluating|selecting|procuring|requesting|"
    r"inviting proposals from)\b(?:\W+\w+){0,10}\W*$",
    re.IGNORECASE,
)
_LIQUIDITY_PROVIDER = (
    r"\b(?:we|our company|our team)\s+(?:provide|offers?|delivers?|operates?)\b.{0,100}\b(?:market[ -]making|liquidity provision|liquidity management)\b",
    r"\b(?:we|our company|our team) (?:are|is) (?:a|an) (?:professional )?(?:crypto )?(?:market[ -]maker|liquidity provider)\b",
    r"\b(?:market[ -]making|liquidity provision) services? (?:provider|company|firm)\b",
)
_OBSERVED_TRADING_ACTIVITY = (
    r"\b(?:the company|the firm|the protocol|the exchange|it) (?:operates?|runs?|maintains?)\b.{0,100}\b(?:market[ -]making|liquidity provision|market[ -]maker)\b",
    r"\b(?:operates?|runs?)\b.{0,100}\b(?:high[ -]frequency trading|HFT|low[ -]latency execution)\b",
    r"\b(?:high[ -]frequency trading|HFT) (?:desk|operations|infrastructure|systems)\b",
)
_LIQUIDITY_INTERNAL_BUILD = (
    r"\b(?:hiring|recruiting)\b.{0,120}\b(?:quant(?:itative)? traders?|market makers?|liquidity traders?|trading engineers?|low[ -]latency(?: market[ -]making)? engineers?|market[ -]making engineers?|liquidity engineers?|HFT engineers?|trading infrastructure engineers?)\b",
    r"\b(?:hiring|recruiting)\b.{0,120}\b(?:head|lead|director|senior|staff|principal)\b.{0,80}\b(?:liquidity|market structure|market[ -]making|trading|HFT|quantitative)\b",
    r"\b(?:build|building|expand|expanding)\b.{0,100}\b(?:in[ -]house )?(?:HFT|high[ -]frequency trading|market[ -]making|liquidity|quantitative trading) (?:team|desk|capability|platform|infrastructure)\b",
)
_LIQUIDITY_PARTNER_CHANNEL = (
    r"\b(?:market[ -]maker|liquidity provider) (?:program|programme)\b",
    r"\b(?:maker|fee) rebates? (?:for|to) (?:eligible )?(?:market[ -]makers?|liquidity providers?)\b",
    r"\b(?:liquidity )?partners? (?:are|is) invited to apply\b",
    r"\binviting (?:professional )?(?:liquidity )?partners? to apply\b",
)
_MARKET_EXPANSION = (
    r"\btoken generation event\b", r"\bTGE\b", r"\btoken launch\b",
    r"\bexchange listing\b", r"\bnew trading pairs?\b",
    r"\bexpand(?:ing)? to (?:new |additional )?(?:CEX|DEX|exchanges|trading venues)\b",
    r"\badditional trading venues\b",
)
_MARKET_QUALITY = (
    r"\bthin liquidity\b", r"\blow (?:order[ -]book )?(?:market )?depth\b",
    r"\bwide bid[ -]ask spreads?\b", r"\bfragmented liquidity\b",
    r"\bpoor market depth\b", r"\bshallow order books?\b",
    r"\bhigh slippage\b",
)
_CEX_DEX_ACTIVITY = (
    r"\bCEX/DEX liquidity management\b",
    r"\b(?:CEX|DEX) liquidity management\b",
    r"\b(?:manages?|provides?)\b.{0,80}\b(?:CEX|DEX)(?:\s*(?:and|/)\s*(?:CEX|DEX))?\b.{0,40}\bliquidity\b",
    r"\bliquidity management across (?:CEX|DEX)(?: and (?:CEX|DEX))? venues\b",
    r"\bliquidity management (?:for|across) (?:CEX|DEX|centralized|decentralized) exchanges?\b",
    r"\bcentralized and decentralized exchange liquidity management\b",
)


def classify_liquidity_opportunity_signal(excerpt: str) -> str:
    """Classify observed liquidity activity; provider-seeking is deliberately unclassified."""
    if not isinstance(excerpt, str) or not excerpt.strip():
        return "unclassified"
    text = excerpt.strip()
    if _EXTERNAL_PROVIDER_REQUEST_CONTEXT.search(text):
        return "unclassified"
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in _LIQUIDITY_PROVIDER):
        return "provider_activity"
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in _OBSERVED_TRADING_ACTIVITY):
        return "observed_trading_activity"
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in _LIQUIDITY_INTERNAL_BUILD):
        return "internal_build"
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in _LIQUIDITY_PARTNER_CHANNEL):
        return "partner_channel"
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in _CEX_DEX_ACTIVITY):
        return "cex_dex_liquidity_activity"
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in _MARKET_QUALITY):
        return "market_quality_observation"
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in _MARKET_EXPANSION):
        return "market_expansion_activity"
    return "unclassified"


_CRYPTO_PAYMENT_PROVIDER = (
    r"\b(?:we|our company|our platform|our app) (?:provide|offers?|process|accept|support|enable|power)\w* .{0,100}\b(?:crypto|stablecoin|digital[ -]asset) payments?\b",
    r"\b(?:already|currently) (?:accept|process|support|offer|provide)\w* .{0,60}\b(?:crypto|stablecoin|digital[ -]asset) payments?\b",
    r"\b(?:launched|launching|rolled out|introduced) (?:its )?(?:crypto|stablecoin|digital[ -]asset) payment (?:service|platform|product|infrastructure)\b",
)
_PAYMENT_PLATFORM_ACTIVITY = (
    r"(?<!crypto )(?<!cryptocurrency )(?<!stablecoin )\bpayment (?:platform|gateway|processing|processor|infrastructure|API)\b",
    r"\bmerchant checkout\b", r"\bonline checkout\b", r"\bcard payments?\b",
    r"\bbank transfer payments?\b", r"\bmerchant acquiring\b",
    r"\bmerchant settlement\b", r"\bbusiness payouts?\b",
    r"(?<!crypto )(?<!cryptocurrency )(?<!stablecoin )\bpayment rails?\b",
)
_PAYMENT_ROADMAP = (
    r"\b(?:plan|plans|planning|intend|intends|intending) to (?:integrate|add|adopt|introduce|enable|accept|support)\b.{0,80}\b(?:crypto|cryptocurrency|stablecoin) payments?\b",
    r"\b(?:building|developing|launching)\b.{0,80}\b(?:crypto|stablecoin) payment (?:service|platform|product|infrastructure)\b",
)


def classify_crypto_payment_opportunity_signal(excerpt: str) -> str:
    """Classify payment-platform activity without inferring that the company wants a vendor."""
    if not isinstance(excerpt, str) or not excerpt.strip():
        return "unclassified"
    text = excerpt.strip()
    if _EXTERNAL_PROVIDER_REQUEST_CONTEXT.search(text):
        return "unclassified"
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in _CRYPTO_PAYMENT_PROVIDER):
        return "provider_activity"
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in _PAYMENT_PLATFORM_ACTIVITY):
        return "payment_platform_activity"
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in _PAYMENT_ROADMAP):
        return "product_roadmap_activity"
    return "unclassified"


def match_services_to_qualified_decision(
    decision: dict[str, Any],
    catalogue: list[dict[str, Any]],
    *,
    allow_prospect: bool = False,
) -> list[dict[str, Any]]:
    """Recommend service lines only when required evidence and metric floors are met."""
    if not isinstance(decision, dict):
        return []
    if decision.get("submission_eligible") is not True and not (
        allow_prospect and decision.get("prospect_eligible") is True
    ):
        return []
    pipeline = decision.get("pipeline")
    evidence = decision.get("evidence", [])
    if not isinstance(evidence, (list, tuple)):
        return []
    evidence_by_claim: dict[str, list[dict[str, Any]]] = {}
    for item in evidence:
        if isinstance(item, dict) and isinstance(item.get("claim"), str):
            evidence_by_claim.setdefault(item["claim"], []).append(item)
    metrics = decision.get("score_breakdown", {})
    if not isinstance(metrics, dict):
        metrics = {}
    matches = []
    for service in catalogue:
        if service.get("pipeline") != pipeline:
            continue
        required = service.get("required_claims", [])
        if any(claim not in evidence_by_claim for claim in required):
            continue
        required_sources = [
            item for claim in required for item in evidence_by_claim.get(claim, [])
            if isinstance(item.get("source_url"), str)
        ]
        source_groups = set()
        for item in required_sources:
            parsed = urlparse(item["source_url"])
            if parsed.scheme == "https" and parsed.hostname:
                source_groups.add(_source_group(parsed.hostname))
        if len(source_groups) < 2:
            continue
        minimums = service.get("minimum_metrics", {})
        if any(
            isinstance(metrics.get(name), bool)
            or not isinstance(metrics.get(name), (int, float))
            or metrics[name] < threshold
            for name, threshold in minimums.items()
        ):
            continue
        service_fit_score = round(
            sum(float(metrics[name]) for name in minimums) / len(minimums), 1
        ) if minimums else None
        matched_claims = list(dict.fromkeys(
            required + [claim for claim in service.get("supporting_claims", [])
                        if claim in evidence_by_claim]
        ))
        sources = []
        seen_sources = set()
        for claim in matched_claims:
            for item in evidence_by_claim.get(claim, []):
                url = item.get("source_url")
                if isinstance(url, str) and url not in seen_sources:
                    seen_sources.add(url)
                    sources.append({"claim": claim, "source_url": url, "excerpt": item.get("excerpt", "")})
        matches.append({
            "service_id": service["id"],
            "service_name": service["name"],
            "description": service["description"],
            "fit": "STRONG" if len(matched_claims) >= len(required) + 1 else "DIRECT",
            "service_fit_score": service_fit_score,
            "service_fit_score_method": "ARITHMETIC_MEAN_OF_CONFIGURED_SERVICE_METRICS_V1; NOT A PROBABILITY",
            "matched_claims": matched_claims,
            "independent_required_source_groups": sorted(source_groups),
            "matched_metrics": {
                name: {"value": metrics[name], "minimum": threshold}
                for name, threshold in minimums.items()
            },
            "evidence_sources": sources,
            "reason": (
                f"Evidence-backed {pipeline} service prospect; required activity claims are present, "
                "configured service metric thresholds are met, and required claims span "
                "at least two distinct publisher groups."
            ),
            "pitch_brief": {
                "business_need_to_validate": service["customer_problem"],
                "recommended_service": service["name"],
                "value_proposition": service["value_proposition"],
                "review_prompt": (
                    "Validate the observed activity and any measurable market or product weakness. "
                    "Do not treat an unobserved capability as proof of absence."
                ),
                "opening_evidence": sources[0] if sources else None,
                "recommended_cta": service["recommended_cta"],
                "decision_maker": {
                    "status": "NOT_ESTABLISHED_BY_SERVICE_MATCH",
                    "instruction": "Use only a separately verified public contact record; do not infer authority.",
                },
            },
        })
    return matches


def match_services_to_prospect_evidence(
    pipeline: str,
    evidence: list[dict[str, Any]],
    metrics: dict[str, float],
    catalogue: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Match service-fit opportunities from observable company activity, never procurement intent."""
    if pipeline not in PIPELINE_DIMENSIONS or not isinstance(evidence, list) or not isinstance(metrics, dict):
        return []
    if not any(
        isinstance(item, dict) and item.get("claim") == "company_identity_and_first_party_presence"
        for item in evidence
    ):
        return []
    if pipeline == "crypto_payments" and any(
        isinstance(item, dict) and item.get("claim") == "crypto_payment_product_or_infrastructure"
        for item in evidence
    ):
        return []
    clean = []
    for item in evidence:
        if not isinstance(item, dict):
            continue
        claim, excerpt = item.get("claim"), item.get("excerpt", "")
        if claim in {"market_making_or_hft_activity", "market_making_activity",
                     "hft_activity", "cex_dex_liquidity_management"}:
            disposition = classify_liquidity_opportunity_signal(excerpt)
            if disposition in {
                "unclassified", "provider_activity", "internal_build", "partner_channel",
            }:
                continue
        if claim == "payment_platform_or_checkout_activity":
            if classify_crypto_payment_opportunity_signal(excerpt) != "payment_platform_activity":
                continue
        clean.append(item)
    candidate = {
        "pipeline": pipeline, "prospect_eligible": True,
        "submission_eligible": False, "evidence": clean,
        "score_breakdown": metrics,
    }
    matches = []
    for service in catalogue:
        if service.get("pipeline") != pipeline:
            continue
        service_matches = match_services_to_qualified_decision(
            candidate, [service], allow_prospect=True,
        )
        for match in service_matches:
            if service["id"] == "hft-market-making":
                claims = {item.get("claim") for item in clean}
                hft_independent_claims = {
                    "company_exchange_account_control", "verified_company_trading_activity",
                }
                identity_groups = {
                    _source_group(urlparse(item["source_url"]).hostname)
                    for item in clean
                    if item.get("claim") == "company_identity_and_first_party_presence"
                    and isinstance(item.get("source_url"), str)
                    and urlparse(item["source_url"]).hostname
                }
                account_groups = {
                    _source_group(urlparse(item["source_url"]).hostname)
                    for item in clean
                    if item.get("claim") == "company_exchange_account_control"
                    and isinstance(item.get("source_url"), str)
                    and urlparse(item["source_url"]).hostname
                } - identity_groups
                trading_groups = {
                    _source_group(urlparse(item["source_url"]).hostname)
                    for item in clean
                    if item.get("claim") == "verified_company_trading_activity"
                    and isinstance(item.get("source_url"), str)
                    and urlparse(item["source_url"]).hostname
                } - identity_groups
                if (
                    "hft_activity" in claims
                    and hft_independent_claims.issubset(claims)
                    and account_groups and trading_groups
                    and account_groups.isdisjoint(trading_groups)
                ):
                    hft = dict(match)
                    hft["opportunity_type"] = "hft"
                    hft["pitch_brief"] = {**match["pitch_brief"], "opportunity_type": "hft"}
                    matches.append(hft)
                explicit_market_making = any(
                    item.get("claim") == "market_making_activity"
                    or (
                        item.get("claim") == "market_making_or_hft_activity"
                        and re.search(r"\bmarket[ -]making\b", item.get("excerpt", ""), re.IGNORECASE)
                    )
                    for item in clean
                )
                if explicit_market_making:
                    market = dict(match)
                    market["opportunity_type"] = "market_making"
                    market["pitch_brief"] = {**match["pitch_brief"], "opportunity_type": "market_making"}
                    matches.append(market)
            elif service["id"] == "cex-dex-liquidity-management":
                match["opportunity_type"] = "cex_dex_liquidity"
                match["pitch_brief"]["opportunity_type"] = "cex_dex_liquidity"
                matches.append(match)
            elif service["id"] == "crypto-payment-infrastructure":
                match["opportunity_type"] = "crypto_payments_integration"
                match["pitch_brief"]["opportunity_type"] = "crypto_payments_integration"
                matches.append(match)
    return sorted(matches, key=lambda item: item.get("service_fit_score", 0), reverse=True)


_SERVICE_ROLE_PATTERNS = {
    "hft-market-making": (
        r"\b(?:CEO|chief executive officer|founder|co-founder|CIO|chief investment officer)\b",
        r"\b(?:CTO|chief technology officer|head of trading|head of execution|head of markets)\b",
        r"\b(?:head of liquidity|liquidity director|head of quantitative research|head of quant)\b",
        r"\b(?:institutional trading|digital assets director|trading director)\b",
    ),
    "cex-dex-liquidity-management": (
        r"\b(?:CEO|chief executive officer|founder|co-founder|COO|chief operating officer)\b",
        r"\b(?:head of liquidity|liquidity director|head of markets|market structure)\b",
        r"\b(?:head of listings|exchange partnerships|tokenomics|treasury)\b",
        r"\b(?:ecosystem director|protocol operations|business development)\b",
    ),
    "crypto-payment-infrastructure": (
        r"\b(?:CEO|chief executive officer|founder|co-founder|COO|chief operating officer)\b",
        r"\b(?:CTO|chief technology officer|chief product officer|CPO)\b",
        r"\b(?:head of payments|payments director|payment partnerships|payment integrations)\b",
        r"\b(?:head of engineering|integrations director|treasury|finance director|global expansion)\b",
    ),
}


def rank_service_contacts(
    service_id: str, contacts: list[dict[str, Any]], opportunity_type: str | None = None,
) -> list[dict[str, Any]]:
    """Rank public contacts by published role relevance, never assert authority."""
    patterns = _SERVICE_ROLE_PATTERNS.get(service_id)
    if service_id == "hft-market-making" and opportunity_type == "hft":
        patterns = (
            r"\b(?:CEO|chief executive officer|founder|co-founder|CIO|chief investment officer)\b",
            r"\b(?:CTO|chief technology officer|head of trading|head of execution|head of electronic trading)\b",
            r"\b(?:head of quantitative research|head of quant|quantitative trading director)\b",
        )
    elif service_id == "hft-market-making" and opportunity_type == "market_making":
        patterns = (
            r"\b(?:CEO|chief executive officer|founder|co-founder|COO|chief operating officer)\b",
            r"\b(?:head of liquidity|liquidity director|head of markets|head of market making|head of token operations)\b",
            r"\b(?:head of listings|listing partnerships|growth director|tokenomics|treasury)\b",
        )
    elif service_id == "hft-market-making" and opportunity_type in {"cex_dex_liquidity", "cex_dex_liquidity_management"}:
        patterns = (
            r"\b(?:CEO|chief executive officer|founder|co-founder|COO|chief operating officer)\b",
            r"\b(?:head of liquidity|liquidity director|head of markets|market structure)\b",
            r"\b(?:head of listings|exchange partnerships|tokenomics|treasury|ecosystem director|protocol operations)\b",
        )
    if patterns is None or not isinstance(contacts, list):
        return []
    ranked = []
    for contact in contacts:
        if not isinstance(contact, dict):
            continue
        role, full_name, source_url = (
            contact.get("role"), contact.get("full_name"), contact.get("source_url"),
        )
        if (not isinstance(role, str) or not role.strip()
                or not isinstance(full_name, str) or not full_name.strip()
                or not isinstance(source_url, str) or not source_url.strip()):
            continue
        try:
            parsed = urlparse(source_url.strip())
            safe = (
                parsed.scheme in {"http", "https"} and bool(parsed.hostname)
                and parsed.username is None and parsed.password is None
            )
        except ValueError:
            safe = False
        if not safe:
            continue
        alignment = "HIGH" if any(re.search(pattern, role, re.IGNORECASE) for pattern in patterns) else "UNRANKED"
        ranked.append({
            **contact,
            "service_role_alignment": alignment,
            "selection_basis": (
                "Published role title matches service-relevant operational responsibility; authority is not established."
                if alignment == "HIGH" else
                "No direct service-role pattern match; retain as an unranked public contact."
            ),
            "decision_authority_established": False,
        })
    ranked.sort(key=lambda item: (
        item["service_role_alignment"] != "HIGH",
        item["role"].casefold(), item["full_name"].casefold(),
    ))
    return ranked
