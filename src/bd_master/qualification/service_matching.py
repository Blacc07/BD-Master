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
    """Match reviewed, source-backed buyer evidence without requiring legacy activity qualification.

    This creates a distinct service-prospect queue. It does not mark a company as
    a qualified submission, approve outreach, or bypass identity/evidence review.
    """
    if pipeline not in PIPELINE_DIMENSIONS:
        return []
    if not isinstance(evidence, list) or not isinstance(metrics, dict):
        return []
    candidate = {
        "pipeline": pipeline,
        "prospect_eligible": True,
        "submission_eligible": False,
        "evidence": evidence,
        "score_breakdown": metrics,
    }
    base_matches = match_services_to_qualified_decision(
        candidate, catalogue, allow_prospect=True,
    )
    if pipeline == "crypto_payments":
        for match in base_matches:
            match["opportunity_type"] = "crypto_payments_integration"
            match["pitch_brief"]["opportunity_type"] = "crypto_payments_integration"
        return base_matches

    evidence_by_claim: dict[str, list[dict[str, Any]]] = {}
    for item in evidence:
        if isinstance(item, dict) and isinstance(item.get("claim"), str):
            evidence_by_claim.setdefault(item["claim"], []).append(item)

    opportunity_specs = {
        "market_making": {
            "claim": "market_making_activity",
            "legacy_patterns": (r"\bmarket[ -]making\b", r"\bmarket[ -]maker\b",
                                r"\bliquidity provider\b", r"\bprovide(?:s|d|ing)? liquidity\b"),
            "metrics": ("liquidity_and_trading_activity", "buying_signals"),
            "optional_metrics": ("market_quality_need",),
        },
        "hft": {
            "claim": "hft_activity",
            "legacy_patterns": (r"\bhigh[ -]frequency trading\b", r"\bHFT (?:trading|strategies|systems|infrastructure|firm)\b",
                                r"\blow[ -]latency trading\b"),
            "metrics": ("liquidity_and_trading_activity", "professional_maturity", "buying_signals"),
            "optional_metrics": (),
        },
    }
    expanded = []
    for match in base_matches:
        if match.get("service_id") == "cex-dex-liquidity-management":
            item = dict(match)
            item["opportunity_type"] = "cex_dex_liquidity"
            item["pitch_brief"] = dict(match["pitch_brief"])
            item["pitch_brief"]["opportunity_type"] = "cex_dex_liquidity"
            expanded.append(item)
            continue
        if match.get("service_id") != "hft-market-making":
            continue
        for opportunity_type, spec in opportunity_specs.items():
            supporting = list(evidence_by_claim.get(spec["claim"], []))
            if not supporting:
                # Backward compatibility for already-reviewed records created
                # before the two explicit activity claims were introduced.
                supporting = [
                    item for item in evidence_by_claim.get("market_making_or_hft_activity", [])
                    if isinstance(item.get("excerpt"), str)
                    and any(re.search(pattern, item["excerpt"], re.IGNORECASE)
                            for pattern in spec["legacy_patterns"])
                ]
            if not supporting:
                continue
            type_metrics = {
                name: {"value": float(metrics[name])}
                for name in spec["metrics"]
                if name in metrics
                and isinstance(metrics[name], (int, float))
                and not isinstance(metrics[name], bool)
            }
            if len(type_metrics) != len(spec["metrics"]):
                continue
            for name in spec["optional_metrics"]:
                if (name in metrics and isinstance(metrics[name], (int, float))
                        and not isinstance(metrics[name], bool)):
                    type_metrics[name] = {"value": float(metrics[name])}
            recommendation = dict(match)
            recommendation["opportunity_type"] = opportunity_type
            recommendation["opportunity_type_claim"] = spec["claim"]
            recommendation["matched_claims"] = list(dict.fromkeys(
                [*match.get("matched_claims", []), spec["claim"]]
            ))
            recommendation["matched_metrics"] = type_metrics
            recommendation["service_fit_score"] = round(
                sum(item["value"] for item in type_metrics.values()) / len(type_metrics), 1,
            )
            recommendation["service_fit_score_method"] = (
                "ARITHMETIC_MEAN_OF_OPPORTUNITY_TYPE_METRICS_V1; NOT A PROBABILITY"
            )
            sources = list(match.get("evidence_sources", []))
            known_urls = {item.get("source_url") for item in sources}
            for item in supporting:
                url = item.get("source_url")
                if isinstance(url, str) and url not in known_urls:
                    sources.append({
                        "claim": spec["claim"],
                        "source_url": url,
                        "excerpt": item.get("excerpt", ""),
                    })
                    known_urls.add(url)
            recommendation["evidence_sources"] = sources
            recommendation["reason"] = (
                f"{opportunity_type} opportunity: separate service-specific activity evidence, "
                "professional context and buying signals are present."
            )
            recommendation["pitch_brief"] = dict(match["pitch_brief"])
            recommendation["pitch_brief"]["opportunity_type"] = opportunity_type
            expanded.append(recommendation)
    return expanded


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


def rank_service_contacts(service_id: str, contacts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Rank only source-attributed public contacts by published role alignment, never authority."""
    patterns = _SERVICE_BUYER_ROLE_PATTERNS.get(service_id)
    if patterns is None or not isinstance(contacts, list):
        return []
    ranked = []
    for contact in contacts:
        if not isinstance(contact, dict):
            continue
        role = contact.get("role")
        full_name = contact.get("full_name")
        if (not isinstance(role, str) or not role.strip()
                or not isinstance(full_name, str) or not full_name.strip()):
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
