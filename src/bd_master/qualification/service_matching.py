"""Configurable, evidence-linked mapping from qualified prospects to sellable services."""
from __future__ import annotations

import tomllib
import re
from pathlib import Path
from urllib.parse import urlparse
from typing import Any

from bd_master.qualification.decision import METRIC_EVIDENCE_CLAIMS, PIPELINE_DIMENSIONS, _source_group


DEFAULT_CATALOGUE_PATH = Path("config/services.toml")


class ServiceCatalogueError(ValueError):
    """Raised when a service catalogue is incomplete or unsafe to apply."""


def load_service_catalogue(path: str | Path = DEFAULT_CATALOGUE_PATH) -> list[dict[str, Any]]:
    """Load and validate a TOML catalogue. No implicit service recommendations."""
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
        allowed_claims.update({"buying_signals", "commercial_capacity",
                               "company_identity_and_first_party_presence"})
        if pipeline == "market_making_hft":
            allowed_claims.update({
                "market_making_or_hft_activity",
                "institutional_or_professional_presence", "market_quality_need",
            })
        else:
            allowed_claims.update({
                "operational_business", "crypto_payment_product_or_infrastructure", "crypto_payment_integration_intent",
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
            "id": service_id,
            "name": name.strip(),
            "description": description.strip(),
            "value_proposition": value_proposition.strip(),
            "customer_problem": customer_problem.strip(),
            "recommended_cta": recommended_cta.strip(),
            "pipeline": pipeline,
            "required_claims": list(dict.fromkeys(required)),
            "supporting_claims": list(dict.fromkeys(supporting)),
            "minimum_metrics": {key: float(value) for key, value in minimums.items()},
        })
    return validated



_LIQUIDITY_PARTNER_CHANNEL_PATTERNS = (
    r"\b(?:market[ -]maker|liquidity provider) (?:program|programme)\b",
    r"\b(?:actively )?(?:seeking|inviting|welcoming|accepting) (?:applications? from )?(?:professional )?(?:market[ -]makers?|liquidity providers?)\b",
    r"\b(?:apply|application) (?:to join|for) (?:our|the) (?:market[ -]maker|liquidity provider) (?:program|programme)\b",
    r"\b(?:professional )?(?:market[ -]making|liquidity) partners? (?:are )?(?:invited|welcome|encouraged) to apply\b",
    r"\b(?:onboard|onboarding) (?:external )?(?:market[ -]makers?|liquidity providers?)\b",
    r"\b(?:eligible|professional|institutional) market makers? (?:from other exchanges )?(?:may|can|are invited to) (?:migrate|join|participate)\b",
    r"\b(?:maker|fee) rebates? (?:for|to) (?:eligible )?(?:market[ -]makers?|liquidity providers?)\b",
    r"\b(?:maker|fee) rebates? (?:are|will be) (?:available|offered) to (?:eligible )?(?:professional )?(?:market[ -]makers?|liquidity providers?)\b",
)

_LIQUIDITY_INTERNAL_BUILD_PATTERNS = (
    r"\b(?:hiring|recruiting) (?:a |an )?(?:(?:senior|staff|lead|principal|experienced) )?(?:quant(?:itative)? (?:traders?|researchers?)|market makers?|liquidity traders?|trading engineers?|low[ -]latency engineers?|(?:low[ -]latency|HFT|high[ -]frequency trading) infrastructure engineers?|(?:low[ -]latency )?market[ -]making engineers?)\b",
    r"\b(?:hiring|recruiting) (?:a |an )?(?:head|director|lead|manager) of (?:liquidity|market structure|trading and liquidity)\b",
    r"\b(?:hiring|recruiting) (?:a |an )?(?:trading and liquidity strategy lead|liquidity strategy lead|market structure lead)\b",
    r"\b(?:hiring|recruiting) (?:(?:senior[ /-]+staff|senior|staff|lead|principal) )?(?:software|systems|backend|infrastructure) engineers? (?:for|to join) (?:our|its|the) liquidity platform\b",
    r"\b(?:build|building|expand|expanding) (?:our|its|the) (?:in[ -]house )?(?:HFT|high[ -]frequency trading|low[ -]latency trading|market[ -]making|liquidity|quantitative trading) (?:execution )?(?:team|desk|capability|platform|infrastructure)\b",
)

_LIQUIDITY_PROVIDER_ACTIVITY_PATTERNS = (
    r"\b(?:we|our company|our team)\s+(?:provide|offers?|delivers?|operates?)\b.{0,100}\b(?:market[ -]making|liquidity provision|liquidity management)\b",
    r"\b(?:we|our company|our team) (?:are|is) (?:a|an) (?:professional )?(?:crypto )?(?:market[ -]maker|liquidity provider)\b",
    r"\b(?:market[ -]making|liquidity provision) services? (?:provider|company|firm)\b",
    r"\b(?:existing|current) (?:DYDX )?market[ -]maker (?:agreement|contract)\b",
    r"\bmarket[ -]maker (?:agreement|contract)\b.{0,120}\b(?:renew(?:ed|al)|extend(?:ed|s|ing))\b",
    r"\b(?:renew(?:ed|al)|extend(?:ed|s|ing))\b.{0,120}\b(?:market[ -]maker|market[ -]making) (?:agreement|contract|loan[ -]option)\b",
    r"\bdesignated market[ -]maker\b",
)

# Explicit procurement language must remain eligible for the paid-buyer
# matcher even when the same excerpt also contains "seeking market makers".
_LIQUIDITY_BUYER_PROCUREMENT_PATTERNS = (
    r"\bseeking (?:an? )external (?:market[ -]makers?|liquidity providers?)\b",
    r"\bseeking (?:an? )?(?:external )?(?:market[ -]making|liquidity management) as a service\b",
    r"\blooking for (?:an? )?(?:external )?(?:market[ -]making|liquidity management) as a service provider\b",
    r"\b(?:need|needs|require|requires) (?:external )?(?:market[ -]making|liquidity management) as a service\b",
    r"\bseeking (?:a )?liquidity partners? for (?:its )?(?:(?:new|additional) )?(?:token )?(?:markets|trading pairs|exchange listings|order books|venues)\b",
    r"\bseeking (?:professional )?market[ -]makers? for (?:our|its|the) (?:new )?[\w./:-]+ trading pairs?\b",
    r"\bseeking (?:professional )?(?:market[ -]makers?|liquidity providers?) for (?:its )?(?:(?:new|additional) )?(?:token )?(?:markets|trading pairs|exchange listings|order books|venues)\b",
    r"\b(?:appoint|engage|select|onboard|contract)\w* (?:an? )?(?:external )?(?:market[ -]makers?|liquidity provider)\b",
    r"\b(?:market[ -]making|liquidity) (?:services? )?(?:RFP|request for proposal|mandate)\b",
    r"\b(?:two|multiple|competing|external) (?:bids?|proposals?)\b.{0,180}\b(?:market[ -]makers?|liquidity providers?|market[ -]making)\b",
    r"\b(?:need|needs|require|requires|looking for) (?:an? )?(?:external )?(?:market[ -]makers?|liquidity provider|liquidity support)\b",
    r"\b(?:improv(?:e|ing)|strengthen(?:ing)?|expand(?:ing)?) (?:its )?(?:market )?liquidity (?:depth|coverage|across venues)\b",
)


def classify_liquidity_opportunity_signal(excerpt: str) -> str:
    """Classify liquidity-related evidence without conflating partner onboarding with paid buyer intent.

    Returns one of: partner_channel, internal_build, provider_activity, or unclassified.
    This is a research triage label, not a qualification decision.
    """
    if not isinstance(excerpt, str) or not excerpt.strip():
        return "unclassified"
    text = excerpt.strip()
    # A concrete external procurement mandate takes precedence over broad
    # internal-build/provider descriptions in the same excerpt.
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in _LIQUIDITY_BUYER_PROCUREMENT_PATTERNS):
        return "unclassified"
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in _LIQUIDITY_INTERNAL_BUILD_PATTERNS):
        return "internal_build"
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in _LIQUIDITY_PROVIDER_ACTIVITY_PATTERNS):
        return "provider_activity"
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in _LIQUIDITY_PARTNER_CHANNEL_PATTERNS):
        return "partner_channel"
    return "unclassified"



_PAYMENT_BUYER_PROCUREMENT_PATTERNS = (
    r"\b(?:RFP|request for proposal|vendor selection|procurement|tender)\b.{0,120}\b(?:crypto|stablecoin|digital[ -]asset) payment (?:provider|processor|gateway|integration|infrastructure)\b",
            r"\b(?:seeking|looking for|need|needs|require|requires|appoint|engage|select|onboard|contract)\w* .{0,80}\b(?:external|third[ -]party) (?:crypto(?:currency)?|stablecoin|digital[ -]asset) payment (?:provider|processor|gateway|integration|infrastructure)\b",
    r"\b(?:seeking|looking for|need|needs|require|requires)\b.{0,80}\b(?:crypto|stablecoin|digital[ -]asset) payment (?:provider|processor|gateway|integration)\b",
)

_PAYMENT_PROVIDER_ACTIVITY_PATTERNS = (
    r"\b(?:we|our company|our platform|our app) (?:provide|offers?|process|accept|support|enable|power)\w* .{0,100}\b(?:crypto|stablecoin|digital[ -]asset) payments?\b",
    r"\b(?:already|currently) (?:accept|process|support|offer|provide)\w* .{0,60}\b(?:crypto|stablecoin|digital[ -]asset) payments?\b",
    r"\b(?:launched|launching|rolled out|rollout of|introduced|introducing) (?:its )?(?:crypto|stablecoin|digital[ -]asset) payment (?:service|platform|product|infrastructure)\b",
    r"\b(?:completed|conducted|ran|launched|demonstrated|piloted) (?:a |the )?.{0,80}?\b(?:stablecoin|crypto) payment (?:checkout )?(?:POC|pilot|proof of concept|integration)\b",
    r"\bcommercial rollout of [\w -]{0,60}(?:stablecoin|crypto) payment (?:service|platform|product)\b",
    r"\b(?:stablecoin[ -]based|crypto) payment (?:service|platform|product|infrastructure) (?:is|are) (?:live|available|launched)\b",
)

_PAYMENT_PARTNER_CHANNEL_PATTERNS = (
    r"\b(?:joined|joins|joining) (?:the )?(?:Circle Alliance(?: Program)?|Circle Payments Network|x402 Foundation)\b",
    r"\b(?:MOU|memorandum of understanding|strategic alliance|strategic partnership)\b.{0,120}\b(?:Circle|Fireblocks|Bridge|BVNK|stablecoin|crypto payment)\b",
    r"\bpartner(?:ed|ing)? with (?:Circle|Fireblocks|Bridge|BVNK)\b",
)

_PAYMENT_INTERNAL_BUILD_PATTERNS = (
    r"\b(?:build|building|develop|developing|launch|launching|create|creating|implement|implementing)\b.{0,100}\b(?:stablecoin[ -]based|crypto|digital[ -]asset) (?:domestic )?payments? (?:services?|platform|infrastructure|capabilit\w*)\b",
    r"\bconnect\w* (?:a |the )?(?:global )?stablecoin network (?:to|with) (?:its |their )?(?:existing )?(?:mobile )?(?:payment|payments|PG) infrastructure\b",
    r"\b(?:in[ -]house|internally) (?:build|develop|operate)\w* .{0,100}\b(?:stablecoin|crypto) payments?\b",
)


def classify_crypto_payment_opportunity_signal(excerpt: str) -> str:
    """Distinguish payment buyers from internal product builds and existing providers.

    Returns partner_channel, internal_build, provider_activity or unclassified.
    Explicit supplier procurement takes precedence and remains eligible for the
    buyer matcher. Internal-build and partner signals remain reviewable
    integration candidates; existing provider activity is not a buyer signal.
    """
    if not isinstance(excerpt, str) or not excerpt.strip():
        return "unclassified"
    text = excerpt.strip()
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in _PAYMENT_BUYER_PROCUREMENT_PATTERNS):
        return "unclassified"
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in _PAYMENT_PROVIDER_ACTIVITY_PATTERNS):
        return "provider_activity"
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in _PAYMENT_PARTNER_CHANNEL_PATTERNS):
        return "partner_channel"
    if any(re.search(pattern, text, re.IGNORECASE) for pattern in _PAYMENT_INTERNAL_BUILD_PATTERNS):
        return "internal_build"
    return "unclassified"



def match_services_to_qualified_decision(
    decision: dict[str, Any],
    catalogue: list[dict[str, Any]],
    *,
    allow_prospect: bool = False,
) -> list[dict[str, Any]]:
    """Recommend services only for eligible decisions or explicitly admitted prospect evidence."""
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
        # A service match must be supported by at least two distinct publisher
        # groups across its required claims. Subdomains/shared hosting collapse
        # through the same conservative grouping used by qualification confidence.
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
                f"Evidence-backed {pipeline} service prospect; required claims are present and "
                "all configured service metric thresholds are met, and required claims "
                "are represented across at least two distinct publisher groups."
            ),
            "pitch_brief": {
                "business_need_to_validate": service["customer_problem"],
                "recommended_service": service["name"],
                "value_proposition": service["value_proposition"],
                "outreach_angle": (
                    "Reference the verified need or intent evidence below, then ask whether the "
                    "stated business priority is currently relevant. Do not present "
                    "the inferred need as a confirmed pain point."
                ),
                "opening_evidence": sources[0] if sources else None,
                "recommended_cta": service["recommended_cta"],
                "decision_maker": {
                    "status": "NOT_ESTABLISHED_BY_SERVICE_MATCH",
                    "instruction": "Use only a separately verified contact record; do not infer a person's identity or role."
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
    """Match buyer-side needs, not merely companies already operating the service."""
    if pipeline not in PIPELINE_DIMENSIONS or not isinstance(evidence, list) or not isinstance(metrics, dict):
        return []
    evidence_by_claim: dict[str, list[dict[str, Any]]] = {}
    for item in evidence:
        if isinstance(item, dict) and isinstance(item.get("claim"), str):
            evidence_by_claim.setdefault(item["claim"], []).append(item)

    excluded_buyer_dispositions = {
        "partner_channel", "internal_build", "provider_activity",
    }
    candidate = {
        "pipeline": pipeline,
        "prospect_eligible": True,
        "submission_eligible": False,
        "evidence": evidence,
        "score_breakdown": metrics,
    }

    if pipeline == "crypto_payments":
        # A claim label alone is not proof of buyer intent. Require the
        # underlying excerpt to describe the prospect adding or procuring
        # crypto/stablecoin payment capability, not merely operating payments.
        payment_intent_patterns = (
            r"\b(?:plans?|planning|intend(?:s)?|intending|looking|want(?:s)?|would like) to (?:integrate|add|adopt|introduce|enable|accept|support) (?:[a-z -]+ )?(?:crypto(?:currency)?|stablecoin|digital[ -]asset) payments?\b",
            r"\b(?:seeking|looking) to (?:integrate|add|enable|accept|support) (?:[a-z -]+ )?(?:crypto(?:currency)?|stablecoin|digital[ -]asset) payments?\b",
            r"\b(?:seeking|looking for|evaluating|exploring|requesting) (?:an? )?(?:crypto(?:currency)?|stablecoin|digital[ -]asset) payment (?:provider|processor|integration|infrastructure|solution|rails?)\b",
            r"\b(?:seeking|looking for|need|needs|require|requires|appoint|engage|select|onboard|contract)\w* .{0,80}\b(?:external|third[ -]party) (?:crypto(?:currency)?|stablecoin|digital[ -]asset) payment (?:provider|processor|gateway|integration|infrastructure)\b",
            r"\b(?:integrat(?:e|ing)|add(?:ing)?|launch(?:ing)?|enable|enabling) (?:crypto(?:currency)?|stablecoin|digital[ -]asset) (?:payment|checkout|settlement|payout) (?:capabilit(?:y|ies)|support|rails?|integration)\b",
            r"\b(?:RFP|request for proposal|vendor selection)\b.{0,100}\b(?:crypto|stablecoin) payments?\b",
            r"\b(?:build|develop|launch|introduce)\w* (?:a )?(?:stablecoin[ -]based|crypto) (?:domestic )?payments? (?:services?|platform|infrastructure)\b",
            r"\bconnect\w* (?:a |the )?(?:global )?stablecoin network (?:to|with) (?:its |their )?(?:existing )?(?:mobile )?(?:payment|payments|PG) infrastructure\b",
        )
        intent_evidence = [
            item for item in evidence_by_claim.get("crypto_payment_integration_intent", [])
            if classify_crypto_payment_opportunity_signal(item.get("excerpt", ""))
            != "provider_activity"
        ]
        if not any(
            isinstance(item.get("excerpt"), str)
            and any(re.search(pattern, item["excerpt"], re.IGNORECASE) for pattern in payment_intent_patterns)
            for item in intent_evidence
        ):
            return []
        payment_services = [
            item for item in catalogue if item.get("id") == "crypto-payment-infrastructure"
        ]
        matches = match_services_to_qualified_decision(
            candidate, payment_services, allow_prospect=True,
        )
        for match in matches:
            match["opportunity_type"] = "crypto_payments_integration"
            match["pitch_brief"]["opportunity_type"] = "crypto_payments_integration"
        return matches

    # CEX/DEX matching requires an actual procurement/need signal. A market
    # quality observation plus a generic "partnerships" label is insufficient.
    cex_buyer_intent_patterns = (
        r"\bseeking (?:an? )?(?:external )?(?:market makers?|liquidity providers?)\b",
        r"\bseeking (?:professional )?market makers? for (?:our|its|the) (?:new )?[\w./:-]+ trading pairs?\b",
        r"\bseeking (?:professional )?(?:market makers?|liquidity providers?) for (?:its )?(?:(?:new|additional) )?(?:token )?(?:markets|trading pairs|exchange listings|order books|venues)\b",
        r"\bseeking (?:an? )?(?:external )?liquidity partners? for (?:its )?(?:(?:new|additional) )?(?:token )?(?:markets|trading pairs|exchange listings|order books|venues)\b",
        r"\b(?:seeking|looking for|need|needs|require|requires) (?:an? )?(?:external )?(?:(?:CEX|DEX|on[ -]chain|DeFi) )?liquidity manager\b",
        r"\b(?:appoint|engage|select|onboard|contract)\w* (?:an? )?(?:external )?(?:(?:CEX|DEX|on[ -]chain|DeFi) )?liquidity manager\b",
        r"\b(?:RFP|request for proposal|tender)\b.{0,100}\b(?:(?:CEX|DEX|on[ -]chain|DeFi) )?liquidity manager\b",
        r"\b(?:appoint|engage|select|onboard|contract)\w* (?:an? )?(?:external )?(?:market maker|liquidity provider)\b",
        r"\b(?:market[ -]making|liquidity) (?:services? )?(?:RFP|request for proposal|mandate)\b",
        r"\b(?:two|multiple|competing|external) (?:bids?|proposals?)\b.{0,180}\b(?:market[ -]makers?|liquidity providers?|market[ -]making)\b",
        r"\b(?:need|needs|require|requires|looking for) (?:an? )?(?:external )?(?:market maker|liquidity provider|liquidity support)\b",
        r"\b(?:improv(?:e|ing)|strengthen(?:ing)?|expand(?:ing)?) (?:its )?(?:market )?liquidity (?:depth|coverage|across venues)\b",
    )
    cex_buying_evidence = [
        item for item in evidence_by_claim.get("buying_signals", [])
        if classify_liquidity_opportunity_signal(item.get("excerpt", ""))
        not in excluded_buyer_dispositions
    ]
    if not any(
        isinstance(item.get("excerpt"), str)
        and any(re.search(pattern, item["excerpt"], re.IGNORECASE) for pattern in cex_buyer_intent_patterns)
        for item in cex_buying_evidence
    ):
        cex_services = []
    else:
        cex_services = [
            item for item in catalogue
            if item.get("id") == "cex-dex-liquidity-management"
        ]
    matches = match_services_to_qualified_decision(
        candidate, cex_services, allow_prospect=True,
    )
    for match in matches:
        match["opportunity_type"] = "cex_dex_liquidity"
        match["pitch_brief"]["opportunity_type"] = "cex_dex_liquidity"

    # HFT & Market Making is a buyer-side service line. A prospect does not
    # need to already be an HFT firm or market maker: explicit buying intent,
    # professional context, independent corroboration and metric floors suffice.
    service = next(
        (item for item in catalogue if item.get("id") == "hft-market-making"),
        None,
    )
    if service is None:
        return matches
    buying_evidence = [
        item for item in evidence_by_claim.get("buying_signals", [])
        if classify_liquidity_opportunity_signal(item.get("excerpt", ""))
        not in excluded_buyer_dispositions
    ]
    market_making_patterns = (
        r"\bseeking (?:a )?(?:market makers?|liquidity providers?)\b",
        r"\blooking for (?:a )?(?:market makers?|liquidity providers?)\b",
        r"\bseeking (?:a )?liquidity partners? for (?:its )?(?:(?:new|additional) )?(?:token )?(?:markets|trading pairs|exchange listings|order books|venues)\b",
        r"\blooking for (?:a )?liquidity partners? for (?:its )?(?:(?:new|additional) )?(?:token )?(?:markets|trading pairs|exchange listings|order books|venues)\b",
        r"\b(?:need|needs|require|requires) (?:a )?(?:market maker|liquidity provider)\b",
        r"\b(?:appoint|engage|select|onboard|contract)\w* (?:an? )?(?:external )?(?:market maker|liquidity provider)\b",
        r"\b(?:external|third[ -]party|outsourced) (?:market[ -]making|liquidity provider)\b",
        r"\b(?:market[ -]making|liquidity) (?:services? )?(?:RFP|request for proposal|mandate)\b",
        r"\b(?:two|multiple|competing|external) (?:bids?|proposals?)\b.{0,180}\b(?:market[ -]makers?|liquidity providers?|market[ -]making)\b",
        r"\binvit(?:e|ing) (?:proposals?|bids?) (?:for|from) (?:market[ -]making|liquidity)\b",
        r"\boutsourc\w* (?:its |our )?(?:market[ -]making|liquidity management)\b",
        r"\b(?:seeking|need|needs|require|requires|looking for) (?:an? )?(?:external )?(?:market[ -]making|liquidity management) as a service\b",
    )
    market_launch_patterns = (
        r"\btoken generation event\b", r"\bTGE\b", r"\btoken launch\b",
        r"\bexchange listing\b", r"\bnew trading pair\b",
    )
    hft_need_patterns = (
        r"\b(?:hiring|recruiting) (?:quantitative researchers?|low[ -]latency engineers?|execution traders?|systematic traders?)\b",
        r"\bseeking (?:HFT|high[ -]frequency trading|low[ -]latency) (?:technology|infrastructure|partners?|execution)\b",
        r"\bbuilding (?:an? )?(?:HFT|high[ -]frequency trading) (?:team|infrastructure|platform|desk)\b",
        r"\bexpanding (?:its )?(?:HFT|high[ -]frequency trading|low[ -]latency trading) (?:team|infrastructure|operations)\b",
        r"\b(?:engage|appoint|select|onboard|contract)\w* (?:an? )?(?:external )?(?:HFT|high[ -]frequency trading|low[ -]latency execution) (?:provider|partner|team|specialist)\b",
        r"\b(?:external|third[ -]party|outsourced) (?:HFT|high[ -]frequency trading|low[ -]latency execution) (?:services?|provider|partner|capability)\b",
        r"\boutsourc\w* (?:its |our )?(?:HFT|high[ -]frequency trading|low[ -]latency execution)\b",
        r"\b(?:seeking|need|needs|require|requires|looking for) (?:an? )?(?:external )?(?:HFT|high[ -]frequency trading) as a service\b",
    )

    def build_buyer_match(
        opportunity_type: str,
        signal_patterns: tuple[str, ...],
        required_metrics: dict[str, float],
        optional_metrics: tuple[str, ...],
        context_claims: tuple[str, ...],
        *,
        launch_requires_market_quality: bool = False,
        exclude_signal_patterns: tuple[str, ...] = (),
    ) -> dict[str, Any] | None:
        signal_evidence = [
            item for item in buying_evidence
            if isinstance(item.get("excerpt"), str)
            and any(re.search(pattern, item["excerpt"], re.IGNORECASE) for pattern in signal_patterns)
            and not any(re.search(pattern, item["excerpt"], re.IGNORECASE)
                        for pattern in exclude_signal_patterns)
        ]
        if not signal_evidence:
            return None
        if launch_requires_market_quality and not evidence_by_claim.get("market_quality_need"):
            if not any(
                re.search(pattern, item["excerpt"], re.IGNORECASE)
                for item in signal_evidence for pattern in market_making_patterns
            ):
                return None
        if any(
            isinstance(metrics.get(name), bool)
            or not isinstance(metrics.get(name), (int, float))
            or metrics[name] < threshold
            for name, threshold in required_metrics.items()
        ):
            return None
        matched_claims = ["buying_signals"] + [
            claim for claim in context_claims if evidence_by_claim.get(claim)
        ]
        source_items = [
            item for claim in matched_claims for item in evidence_by_claim.get(claim, [])
            if isinstance(item.get("source_url"), str)
        ]
        source_groups = set()
        for item in source_items:
            parsed = urlparse(item["source_url"])
            if parsed.scheme == "https" and parsed.hostname:
                source_groups.add(_source_group(parsed.hostname))
        if len(source_groups) < 2:
            return None
        metric_names = list(required_metrics) + [
            name for name in optional_metrics
            if isinstance(metrics.get(name), (int, float)) and not isinstance(metrics.get(name), bool)
        ]
        matched_metrics = {
            name: {
                "value": float(metrics[name]),
                **({"minimum": required_metrics[name]} if name in required_metrics else {}),
            }
            for name in metric_names
        }
        score = round(sum(metrics[name] for name in metric_names) / len(metric_names), 1)
        sources = []
        seen_urls = set()
        for item in source_items:
            url = item.get("source_url")
            if url and url not in seen_urls:
                sources.append({
                    "claim": item.get("claim"),
                    "source_url": url,
                    "excerpt": item.get("excerpt", ""),
                })
                seen_urls.add(url)
        result = {
            "service_id": service["id"],
            "service_name": service["name"],
            "description": service["description"],
            "opportunity_type": opportunity_type,
            "opportunity_type_claim": "buying_signals",
            "fit": "STRONG" if len(matched_claims) >= 3 else "DIRECT",
            "service_fit_score": score,
            "service_fit_score_method": "ARITHMETIC_MEAN_OF_OPPORTUNITY_TYPE_METRICS_V1; NOT A PROBABILITY",
            "matched_claims": matched_claims,
            "independent_required_source_groups": sorted(source_groups),
            "matched_metrics": matched_metrics,
            "evidence_sources": sources,
            "reason": (
                f"Buyer-side {opportunity_type} need is explicitly signalled, "
                "supported by independent sources and meets the service metric floors. "
                "Existing HFT or market-making activity is not required."
            ),
            "pitch_brief": {
                "business_need_to_validate": service["customer_problem"],
                "recommended_service": service["name"],
                "opportunity_type": opportunity_type,
                "value_proposition": service["value_proposition"],
                "outreach_angle": (
                    "Reference the prospect's public buying signal and independently "
                    "corroborated business context. Validate whether the need is current "
                    "and whether external support is being considered."
                ),
                "opening_evidence": sources[0] if sources else None,
                "recommended_cta": service["recommended_cta"],
                "decision_maker": {
                    "status": "NOT_ESTABLISHED_BY_SERVICE_MATCH",
                    "instruction": "Use only a separately verified contact record; do not infer a person's identity or role.",
                },
            },
        }
        return result

    market_match = build_buyer_match(
        "market_making",
        market_making_patterns + market_launch_patterns,
        {"buying_signals": 60},
        ("market_quality_need", "professional_maturity", "commercial_capacity",
         "liquidity_and_trading_activity"),
        ("company_identity_and_first_party_presence", "market_quality_need",
         "institutional_or_professional_presence", "commercial_capacity",
         "market_making_activity"),
        launch_requires_market_quality=True,
    )
    if market_match:
        matches.append(market_match)

    hft_match = build_buyer_match(
        "hft",
        hft_need_patterns,
        {"buying_signals": 60, "professional_maturity": 65},
        ("liquidity_and_trading_activity", "commercial_capacity"),
        ("company_identity_and_first_party_presence",
         "institutional_or_professional_presence", "commercial_capacity", "hft_activity",
         "market_making_or_hft_activity"),
        exclude_signal_patterns=(
            r"\b(?:we|our company|our team)\s+(?:provide|offers?|delivers?|operates?)\b",
            r"\bprovides?\b.{0,80}\b(?:to clients|for clients|to exchanges)\b",
        ),
    )
    if hft_match:
        matches.append(hft_match)
    return sorted(matches, key=lambda item: item.get("service_fit_score", 0), reverse=True)


_SERVICE_BUYER_ROLE_PATTERNS = {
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


_OPPORTUNITY_BUYER_ROLE_PATTERNS = {
    "hft": (
        r"\b(?:CEO|chief executive officer|founder|co-founder|CIO|chief investment officer)\b",
        r"\b(?:CTO|chief technology officer|head of trading|head of execution|head of quant|quantitative research)\b",
        r"\b(?:low[ -]latency|trading infrastructure|execution systems)\b",
    ),
    "market_making": (
        r"\b(?:CEO|chief executive officer|founder|co-founder|COO|chief operating officer)\b",
        r"\b(?:head of liquidity|liquidity director|head of markets|market structure)\b",
        r"\b(?:head of listings|exchange partnerships|tokenomics|treasury|ecosystem director)\b",
    ),
    "cex_dex_liquidity_management": (
        r"\b(?:CEO|chief executive officer|founder|co-founder|COO|chief operating officer)\b",
        r"\b(?:head of liquidity|liquidity director|head of markets|market structure|liquidity operations)\b",
        r"\b(?:head of listings|exchange partnerships|tokenomics|treasury|ecosystem director|DEX partnerships)\b",
    ),
}


def rank_service_contacts(service_id: str, contacts: list[dict[str, Any]], opportunity_type: str | None = None) -> list[dict[str, Any]]:
    """Rank only source-attributed public contacts by published role alignment, never authority."""
    patterns = (
        _OPPORTUNITY_BUYER_ROLE_PATTERNS.get(opportunity_type)
        if service_id == "hft-market-making" and opportunity_type in _OPPORTUNITY_BUYER_ROLE_PATTERNS
        else _SERVICE_BUYER_ROLE_PATTERNS.get(service_id)
    )
    if patterns is None or not isinstance(contacts, list):
        return []
    ranked = []
    for contact in contacts:
        if not isinstance(contact, dict):
            continue
        role = contact.get("role")
        full_name = contact.get("full_name")
        source_url = contact.get("source_url")
        if (not isinstance(role, str) or not role.strip()
                or not isinstance(full_name, str) or not full_name.strip()
                or not isinstance(source_url, str) or not source_url.strip()):
            continue
        try:
            parsed_source = urlparse(source_url.strip())
            safe_source = (
                parsed_source.scheme in {"http", "https"}
                and bool(parsed_source.hostname)
                and parsed_source.username is None
                and parsed_source.password is None
            )
        except ValueError:
            safe_source = False
        if not safe_source:
            continue
        alignment = "HIGH" if any(
            re.search(pattern, role, re.IGNORECASE) for pattern in patterns
        ) else "UNRANKED"
        ranked.append({
            **contact,
            "service_role_alignment": alignment,
            "selection_basis": (
                "Published role title matches the service's target buyer-role patterns."
                if alignment == "HIGH"
                else "No direct service-role pattern match; retain as an unranked public contact."
            ),
            "buying_authority_established": False,
        })
    ranked.sort(key=lambda item: (item["service_role_alignment"] != "HIGH", item["role"].casefold(), item["full_name"].casefold()))
    return ranked
