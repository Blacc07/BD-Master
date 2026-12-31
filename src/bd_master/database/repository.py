"""SQLite persistence for companies, discovery signals, opportunities, evidence, and audit events."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4

from bd_master.discovery.review import SignalReviewState, validate_transition
from bd_master.research.chain_registry import seed_chain_registry
from bd_master.models import AuditEvent, Company, Contact, DecisionStatus, Evidence, Opportunity, Pipeline
from bd_master.qualification.decision import METRIC_EVIDENCE_CLAIMS, PIPELINE_DIMENSIONS, _source_group
from bd_master.qualification.automated_analyst import (
    ANALYST_PRINCIPAL, authenticate_automated_analyst, sign_automated_decision,
    verify_automated_decision_signature,
)
from bd_master.qualification.opportunities import build_business_opportunities
from bd_master.qualification.service_matching import (
    load_service_catalogue, match_services_to_qualified_decision,
    match_services_to_prospect_evidence, rank_service_contacts,
    classify_liquidity_opportunity_signal, classify_crypto_payment_opportunity_signal,
)
from bd_master.qualification.reviewed_evidence import build_reviewed_evidence_payload
from bd_master.qualification.automated_metrics import build_automated_commercial_metrics
from bd_master.qualification.first_party_verification import SOURCE_RELIABILITY
from bd_master.qualification.rules import qualify
from bd_master.scoring.score import score_opportunity


class IdempotencyConflictError(ValueError):
    """An idempotency key was reused with a different request or result."""


class LegacyReviewerMutationDisabled(PermissionError):
    """Raised when an unauthenticated actor-label repository mutation is invoked."""


def _reject_legacy_reviewer_mutation(operation: str) -> None:
    raise LegacyReviewerMutationDisabled(
        f"{operation} is disabled on the legacy repository API; "
        "use the authenticated reviewer mutation service"
    )


def _normalize_aware_utc_timestamp(value: str, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{label} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"{label} must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat()



def _review_first_party_verification_on_connection(
    connection: sqlite3.Connection,
    company_id: str,
    assessment_id: int,
    decision: str,
    reviewer: str,
    *,
    source_identity_confirmed: bool = False,
    claim_attribution_confirmed: bool = False,
    notes: str = "",
    reviewed_at: str | None = None,
) -> dict:
    """Apply first-party review validation and writes on the caller's transaction."""
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError("A reviewer identity is required")
    if decision not in {"APPROVE_AS_EVIDENCE", "REJECT"}:
        raise ValueError("Decision must be APPROVE_AS_EVIDENCE or REJECT")
    if not isinstance(notes, str):
        raise ValueError("Review notes must be text")
    reviewed_at = reviewed_at or datetime.now(timezone.utc).isoformat()
    row = connection.execute(
        """SELECT a.assessment_id,a.company_id,a.pipeline,a.source_url,
                  a.retrieved_at,a.assessment_status,a.verified_claim_count,
                  a.assessment_json,a.review_status,a.qualification_usable,
                  co.name,co.website
           FROM first_party_verification_assessments a
           JOIN companies co ON co.company_id=a.company_id
           WHERE a.assessment_id=? AND a.company_id=?""",
        (assessment_id, company_id),
    ).fetchone()
    if row is None:
        raise KeyError(f"Unknown first-party verification assessment: {assessment_id}")
    if row["review_status"] != "UNREVIEWED" or row["qualification_usable"] != 0:
        raise ValueError("Only unreviewed, non-qualifying first-party assessments can be reviewed")
    if connection.execute(
        "SELECT 1 FROM first_party_verification_reviews WHERE assessment_id=?",
        (assessment_id,),
    ).fetchone():
        raise ValueError("First-party verification assessment already has an immutable review decision")

    assessment = json.loads(row["assessment_json"])
    review_payload = {
        "assessment_id": assessment_id, "company_id": company_id,
        "pipeline": row["pipeline"], "decision": decision,
        "reviewer": reviewer.strip(), "reviewed_at": reviewed_at,
        "notes": notes.strip(),
    }
    evidence_ids = []

    if decision == "APPROVE_AS_EVIDENCE":
        if source_identity_confirmed is not True:
            raise ValueError("Analyst must explicitly confirm the official source and exact company identity")
        if claim_attribution_confirmed is not True:
            raise ValueError("Analyst must explicitly confirm every selected claim refers to this company")
        if (assessment.get("status") != "SOURCE_AND_IDENTITY_VERIFIED"
                or row["assessment_status"] != "SOURCE_AND_IDENTITY_VERIFIED"
                or assessment.get("qualification_usable") is not False
                or assessment.get("commercial_metrics") != {}):
            raise ValueError("Only verified, non-qualifying first-party assessments without metrics can be approved")
        if assessment.get("company_id") != company_id or assessment.get("pipeline") != row["pipeline"]:
            raise ValueError("Assessment identity or pipeline does not match its stored record")
        pipeline = row["pipeline"]
        allowed_claims = {
            "company_identity_and_first_party_presence",
            *(
                {"market_making_or_hft_activity", "market_making_activity", "hft_activity", "institutional_or_professional_presence", "market_quality_need", "buying_signals", "commercial_capacity", "external_buying_mandate", "company_exchange_symbol_attribution"}
                if pipeline == Pipeline.MARKET_MAKING_HFT.value else
                {"crypto_payment_product_or_infrastructure", "crypto_payment_integration_intent",
                 "business_customer_or_merchant_focus", "operational_business", "commercial_capacity", "external_buying_mandate"}
            ),
        }
        source = urlparse(row["source_url"])
        official = urlparse(row["website"])
        try:
            valid_ports = source.port in (None, 443) and official.port in (None, 443)
        except ValueError:
            valid_ports = False
        source_host = (source.hostname or "").lower().removeprefix("www.")
        official_host = (official.hostname or "").lower().removeprefix("www.")
        if (source.scheme != "https" or official.scheme != "https"
                or not valid_ports or not source_host or not official_host
                or (source_host != official_host and not source_host.endswith("." + official_host))):
            raise ValueError("Assessment source must remain on the recorded official HTTPS domain")
        try:
            retrieved = datetime.fromisoformat(row["retrieved_at"].replace("Z", "+00:00"))
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError("Assessment retrieval timestamp must be timezone-aware ISO-8601") from exc
        if retrieved.tzinfo is None or retrieved.utcoffset() is None:
            raise ValueError("Assessment retrieval timestamp must include a timezone")
        retrieved = retrieved.astimezone(timezone.utc)
        now_dt = datetime.now(timezone.utc)
        if retrieved > now_dt + timedelta(minutes=5) or now_dt - retrieved > timedelta(days=90):
            raise ValueError("First-party assessment must be within the 90-day evidence freshness window")
        if assessment.get("source_url") != row["source_url"]:
            raise ValueError("Assessment source URL does not match its persisted record")
        claims = assessment.get("verified_claims")
        if not isinstance(claims, list) or not claims:
            raise ValueError("Verified first-party claims are required")
        if not any(
            isinstance(item, dict)
            and item.get("claim") == "company_identity_and_first_party_presence"
            for item in claims
        ):
            raise ValueError("Verified first-party assessment must include the identity claim")

        for item in claims:
            if not isinstance(item, dict) or item.get("claim") not in allowed_claims:
                raise ValueError("Assessment contains a claim not allowed for this pipeline")
            if (item.get("source_url") != row["source_url"]
                    or not isinstance(item.get("excerpt"), str) or not item["excerpt"].strip()
                    or item.get("source_name") != "Recorded company first-party website"):
                raise ValueError("Every verified claim must retain its exact official source and excerpt")
            expected_basis = (
                "Exact recorded company name on recorded official HTTPS domain"
                if item["claim"] == "company_identity_and_first_party_presence"
                else "Explicit non-negated first-party wording; claim remains a company disclosure"
            )
            if item.get("verification_basis") != expected_basis:
                raise ValueError("Verified claim has a forged or unsupported verification basis")
            if item["claim"] == "company_exchange_symbol_attribution":
                symbol = item.get("symbol")
                if (pipeline != Pipeline.MARKET_MAKING_HFT.value
                        or item.get("exchange") != "Binance"
                        or not isinstance(symbol, str)
                        or re.fullmatch(r"[A-Z0-9]{5,20}", symbol) is None
                        or re.search(
                            r"\bBinance\s+(?:spot\s+)?(?:trading\s+)?symbol\s*(?:is|:)\s*"
                            + re.escape(symbol) + r"\b",
                            item.get("excerpt", ""),
                        ) is None):
                    raise ValueError("HFT symbol attribution must retain an explicit Binance symbol declaration")
            try:
                observed = datetime.fromisoformat(item.get("observed_at", "").replace("Z", "+00:00"))
            except (AttributeError, TypeError, ValueError) as exc:
                raise ValueError("Verified claim timestamp must be timezone-aware ISO-8601") from exc
            if observed.tzinfo is None or observed.utcoffset() is None:
                raise ValueError("Verified claim timestamp must include a timezone")
            observed = observed.astimezone(timezone.utc)
            if observed != retrieved:
                raise ValueError("Verified claim timestamp must match the page retrieval time")
            reliability = item.get("source_reliability")
            if (isinstance(reliability, bool) or not isinstance(reliability, (int, float))
                    or abs(float(reliability) - SOURCE_RELIABILITY) > 1e-9):
                raise ValueError("Verified claim source reliability must match the configured verifier value")
            evidence_claim = item["claim"]
            existing = connection.execute(
                """SELECT evidence_id,confidence,observed_at FROM evidence
                   WHERE company_id=? AND pipeline=? AND source_url=? AND claim=? AND excerpt=?""",
                (company_id, pipeline, row["source_url"], evidence_claim, item["excerpt"]),
            ).fetchone()
            normalized_observed = observed.isoformat()
            if existing is not None:
                if (abs(float(existing["confidence"]) - float(reliability)) > 1e-9
                        or existing["observed_at"] != normalized_observed):
                    raise ValueError("Existing first-party evidence conflicts with this assessment")
                evidence_id = int(existing["evidence_id"])
            else:
                connection.execute(
                    """INSERT INTO evidence(
                       company_id,pipeline,source_name,source_url,claim,excerpt,observed_at,confidence
                       ) VALUES(?,?,?,?,?,?,?,?)""",
                    (company_id, pipeline, item["source_name"], row["source_url"],
                     evidence_claim, item["excerpt"], normalized_observed, float(reliability)),
                )
                evidence_row = connection.execute(
                    """SELECT evidence_id FROM evidence
                       WHERE company_id=? AND pipeline=? AND source_url=? AND claim=? AND excerpt=?""",
                    (company_id, pipeline, row["source_url"], evidence_claim, item["excerpt"]),
                ).fetchone()
                evidence_id = int(evidence_row["evidence_id"])
            evidence_ids.append(evidence_id)

        review_payload.update({
            "source_identity_confirmed": True,
            "claim_attribution_confirmed": True,
            "source_url": row["source_url"],
            "evidence_ids": evidence_ids,
            "evidence_count": len(evidence_ids),
        })

    cursor = connection.execute(
        """INSERT INTO first_party_verification_reviews(
           assessment_id,company_id,decision,evidence_count,reviewer,
           reviewed_at,notes,review_json) VALUES(?,?,?,?,?,?,?,?)""",
        (assessment_id, company_id, decision, len(evidence_ids),
         reviewer.strip(), reviewed_at, notes.strip(),
         json.dumps(review_payload, sort_keys=True)),
    )
    review_id = int(cursor.lastrowid)

    return {
        "review_id": review_id, "assessment_id": assessment_id,
        "decision": decision, "evidence_ids": evidence_ids,
        "evidence_count": len(evidence_ids), "reviewed_by": reviewer.strip(),
        "reviewed_at": reviewed_at,
    }



def _review_hft_external_corroboration_on_connection(
    connection: sqlite3.Connection,
    company_id: str,
    corroboration_id: int,
    decision: str,
    reviewer: str,
    *,
    claim_category: str | None = None,
    metric_name: str | None = None,
    metric_value: float | None = None,
    method: str | None = None,
    evidence_confidence: float | None = None,
    company_attribution_confirmed: bool = False,
    activity_claim_attribution_confirmed: bool = False,
    independent_publisher_confirmed: bool = False,
    notes: str = "",
    reviewed_at: str | None = None,
) -> dict:
    """Apply HFT corroboration review and writes using the caller's transaction."""
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError("A reviewer identity is required")
    if decision not in {"APPROVE_AS_EVIDENCE", "REJECT"}:
        raise ValueError("Decision must be APPROVE_AS_EVIDENCE or REJECT")
    if not isinstance(notes, str):
        raise ValueError("Review notes must be text")
    reviewed_at = reviewed_at or datetime.now(timezone.utc).isoformat()
    category_map = {
        "MARKET_MAKING": ("market_making_or_hft_activity", {
            "liquidity_and_trading_activity", "market_quality_need",
        }),
        "HIGH_FREQUENCY_OR_PROPRIETARY_TRADING": ("market_making_or_hft_activity", {
            "liquidity_and_trading_activity", "market_quality_need",
        }),
        "INSTITUTIONAL_MARKET_ACTIVITY": ("institutional_or_professional_presence", {
            "professional_maturity",
        }),
    }
    row = connection.execute(
        """SELECT c.corroboration_id,c.company_id,c.source_url,c.publisher_domain,
                  c.retrieved_at,c.candidate_json,c.review_status,c.qualification_usable,
                  co.name,co.website
           FROM hft_external_corroboration c
           JOIN companies co ON co.company_id=c.company_id
           WHERE c.corroboration_id=? AND c.company_id=?""",
        (corroboration_id, company_id),
    ).fetchone()
    if row is None:
        raise KeyError(f"Unknown HFT corroboration candidate: {corroboration_id}")
    if row["review_status"] != "UNREVIEWED" or row["qualification_usable"] != 0:
        raise ValueError("Only unreviewed, non-qualifying HFT candidates can be reviewed")
    if connection.execute(
        "SELECT 1 FROM hft_external_corroboration_reviews WHERE corroboration_id=?",
        (corroboration_id,),
    ).fetchone():
        raise ValueError("HFT corroboration candidate already has an immutable review decision")
    candidate = json.loads(row["candidate_json"])
    review_payload = {
        "corroboration_id": corroboration_id,
        "decision": decision,
        "reviewer": reviewer.strip(),
        "reviewed_at": reviewed_at,
        "notes": notes.strip(),
    }
    metric_id = evidence_id = None

    if decision == "APPROVE_AS_EVIDENCE":
        if company_attribution_confirmed is not True:
            raise ValueError("Analyst must explicitly confirm exact company attribution")
        if activity_claim_attribution_confirmed is not True:
            raise ValueError("Analyst must explicitly confirm the selected activity excerpt refers to this company")
        if independent_publisher_confirmed is not True:
            raise ValueError("Analyst must explicitly confirm independent publisher ownership/editorial control")
        if candidate.get("record_type") != "HFT_EXTERNAL_CORROBORATION_CANDIDATE":
            raise ValueError("Stored HFT corroboration candidate is invalid")
        if candidate.get("status") != "EXTERNAL_HFT_ACTIVITY_CANDIDATE" or candidate.get("freshness") != "FRESH":
            raise ValueError("Only fresh, explicit HFT activity candidates can be approved")
        if candidate.get("review_status") != "UNREVIEWED" or candidate.get("qualification_usable") is not False:
            raise ValueError("Candidate must remain unreviewed and non-qualifying before analyst approval")
        if candidate.get("company_id") != company_id or candidate.get("company_name") != row["name"]:
            raise ValueError("Candidate company identity does not match the registered company")
        if candidate.get("company_official_website") != row["website"]:
            raise ValueError("Candidate official website does not match the registered company")
        provenance = candidate.get("source_provenance")
        if (not isinstance(provenance, dict)
                or provenance.get("relationship_status") != "DIFFERENT_DOMAIN_INDEPENDENCE_UNVERIFIED"
                or provenance.get("independent_publisher_verified") is not False):
            raise ValueError("Candidate has a known non-independent or invalid source relationship")
        parsed = urlparse(row["source_url"])
        official = urlparse(row["website"])
        try:
            valid_ports = parsed.port in (None, 443) and official.port in (None, 443)
        except ValueError:
            valid_ports = False
        publisher = (parsed.hostname or "").lower().removeprefix("www.")
        official_host = (official.hostname or "").lower().removeprefix("www.")
        if (parsed.scheme != "https" or official.scheme != "https" or not valid_ports
                or not publisher or not official_host
                or publisher == official_host or publisher.endswith("." + official_host)
                or official_host.endswith("." + publisher)):
            raise ValueError("Article and official company sources must be separate standard-port HTTPS domains")
        if publisher != row["publisher_domain"] or candidate.get("publisher_domain") != publisher:
            raise ValueError("Publisher domain does not match the stored article URL")
        try:
            published = datetime.fromisoformat(candidate["published_at"].replace("Z", "+00:00"))
        except (KeyError, AttributeError, TypeError, ValueError) as exc:
            raise ValueError("A published article timestamp is required for HFT evidence") from exc
        if published.tzinfo is None or published.utcoffset() is None:
            raise ValueError("Published article timestamp must include a timezone")
        published = published.astimezone(timezone.utc)
        now_dt = datetime.now(timezone.utc)
        if published > now_dt + timedelta(minutes=5) or now_dt - published > timedelta(days=90):
            raise ValueError("HFT article must be published within the last 90 days")
        if claim_category not in category_map:
            raise ValueError("Unsupported HFT activity claim category")
        evidence_claim, allowed_metrics = category_map[claim_category]
        if metric_name not in allowed_metrics:
            raise ValueError("Commercial metric is not supported by the selected HFT activity claim")
        claims = candidate.get("activity_claims")
        selected = next((
            item for item in claims if isinstance(item, dict)
            and item.get("claim_category") == claim_category
            and item.get("review_status") == "UNREVIEWED"
            and item.get("qualification_usable") is False
            and isinstance(item.get("excerpt"), str) and item["excerpt"].strip()
        ), None) if isinstance(claims, list) else None
        if selected is None:
            raise ValueError("Selected activity claim is not present in the stored candidate")
        if isinstance(metric_value, bool) or not isinstance(metric_value, (int, float)) or not 0 <= metric_value <= 100:
            raise ValueError("Reviewed metric value must be a number from 0 to 100")
        if not isinstance(method, str) or not method.strip():
            raise ValueError("A reviewer-authored metric calculation method is required")
        if isinstance(evidence_confidence, bool) or not isinstance(evidence_confidence, (int, float)) or not 0 <= evidence_confidence <= 1:
            raise ValueError("Evidence confidence must be a number from 0 to 1")
        normalized_observed = published.isoformat()
        evidence_row = connection.execute(
            """SELECT evidence_id,confidence,observed_at FROM evidence
               WHERE company_id=? AND pipeline='market_making_hft'
                 AND source_url=? AND claim=? AND excerpt=?""",
            (company_id, row["source_url"], evidence_claim, selected["excerpt"]),
        ).fetchone()
        if evidence_row is not None and (
            abs(float(evidence_row["confidence"]) - float(evidence_confidence)) > 1e-9
            or evidence_row["observed_at"] != normalized_observed
        ):
            raise ValueError("Existing reviewed HFT evidence conflicts with this claim review")
        if evidence_row is None:
            connection.execute(
                """INSERT INTO evidence(
                   company_id,pipeline,source_name,source_url,claim,excerpt,observed_at,confidence
                   ) VALUES(?,?,?,?,?,?,?,?)""",
                (company_id, "market_making_hft", "Analyst-reviewed external HFT article",
                 row["source_url"], evidence_claim, selected["excerpt"],
                 normalized_observed, float(evidence_confidence)),
            )
            evidence_row = connection.execute(
                """SELECT evidence_id FROM evidence
                   WHERE company_id=? AND pipeline='market_making_hft'
                     AND source_url=? AND claim=? AND excerpt=?""",
                (company_id, row["source_url"], evidence_claim, selected["excerpt"]),
            ).fetchone()
        evidence_id = int(evidence_row["evidence_id"])
        metric_row = connection.execute(
            """SELECT metric_id,value,method,reviewed_by FROM reviewed_commercial_metrics
               WHERE company_id=? AND pipeline='market_making_hft' AND metric_name=?
                 AND source_url=? AND observed_at=?""",
            (company_id, metric_name, row["source_url"], normalized_observed),
        ).fetchone()
        if metric_row is not None:
            if (abs(float(metric_row["value"]) - float(metric_value)) > 1e-9
                    or metric_row["method"] != method.strip()
                    or metric_row["reviewed_by"] != reviewer.strip()):
                raise ValueError("Existing reviewed HFT metric conflicts with this claim review")
        else:
            connection.execute(
                """INSERT INTO reviewed_commercial_metrics(
                   company_id,pipeline,metric_name,value,source_url,observed_at,
                   method,reviewed_by,reviewed_at,created_at
                   ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (company_id, "market_making_hft", metric_name, float(metric_value),
                 row["source_url"], normalized_observed, method.strip(),
                 reviewer.strip(), reviewed_at, reviewed_at),
            )
            metric_row = connection.execute(
                """SELECT metric_id,value,method,reviewed_by FROM reviewed_commercial_metrics
                   WHERE company_id=? AND pipeline='market_making_hft' AND metric_name=?
                     AND source_url=? AND observed_at=?""",
                (company_id, metric_name, row["source_url"], normalized_observed),
            ).fetchone()
        metric_id = int(metric_row["metric_id"])
        review_payload.update({
            "claim_category": claim_category, "evidence_claim": evidence_claim,
            "metric_name": metric_name, "metric_value": float(metric_value),
            "evidence_confidence": float(evidence_confidence),
            "evidence_id": evidence_id, "metric_id": metric_id,
            "source_url": row["source_url"], "published_at": normalized_observed,
            "company_attribution_confirmed": True,
            "activity_claim_attribution_confirmed": True,
            "independent_publisher_confirmed": True,
            "method": method.strip(),
        })

    cursor = connection.execute(
        """INSERT INTO hft_external_corroboration_reviews(
           corroboration_id,company_id,decision,metric_id,evidence_id,
           reviewer,reviewed_at,notes,review_json
           ) VALUES(?,?,?,?,?,?,?,?,?)""",
        (corroboration_id, company_id, decision, metric_id, evidence_id,
         reviewer.strip(), reviewed_at, notes.strip(),
         json.dumps(review_payload, sort_keys=True)),
    )
    review_id = int(cursor.lastrowid)
    return {
        "review_id": review_id, "corroboration_id": corroboration_id,
        "decision": decision, "metric_id": metric_id, "evidence_id": evidence_id,
        "reviewed_by": reviewer.strip(), "reviewed_at": reviewed_at,
    }



def _review_crypto_payment_metric_claim_on_connection(
    connection: sqlite3.Connection,
    company_id: str,
    claim_id: int,
    decision: str,
    reviewer: str,
    *,
    metric_name: str | None = None,
    metric_value: float | None = None,
    evidence_claim: str | None = None,
    observed_at: str | None = None,
    method: str | None = None,
    evidence_confidence: float | None = None,
    notes: str = "",
    reviewed_at: str | None = None,
) -> dict:
    """Apply legacy payment-claim validation and writes on a caller transaction."""
    reviewed_at = reviewed_at or datetime.now(timezone.utc).isoformat()
    if not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError("A reviewer identity is required")
    if decision not in {"APPROVE_AS_METRIC", "REJECT"}:
        raise ValueError("Decision must be APPROVE_AS_METRIC or REJECT")
    if not isinstance(notes, str):
        raise ValueError("Review notes must be text")

    row = connection.execute(
        """SELECT c.claim_id,c.company_id,c.source_url,c.claim_type,
                  c.normalized_numeric_value,c.unit,c.observed_at,c.claim_json,
                  c.review_status,c.qualification_usable,co.name,co.website
           FROM crypto_payment_metric_claims c
           JOIN companies co ON co.company_id=c.company_id
           WHERE c.claim_id=? AND c.company_id=?""",
        (claim_id, company_id),
    ).fetchone()
    if row is None:
        raise KeyError(f"Unknown payment metric claim: {claim_id}")
    if row["review_status"] != "UNREVIEWED" or row["qualification_usable"] != 0:
        raise ValueError("Only unreviewed, non-qualifying payment claims can be reviewed")
    if connection.execute(
        "SELECT 1 FROM crypto_payment_metric_claim_reviews WHERE claim_id=?",
        (claim_id,),
    ).fetchone():
        raise ValueError("Payment metric claim already has an immutable review decision")
    claim = json.loads(row["claim_json"])
    metric_id = evidence_id = None
    review_payload = {
        "claim_id": claim_id, "decision": decision, "reviewer": reviewer.strip(),
        "reviewed_at": reviewed_at, "notes": notes.strip(),
    }

    if decision == "APPROVE_AS_METRIC":
        if metric_name not in {
            "crypto_payment_fit", "expansion_and_adoption",
        }:
            raise ValueError(
                "First-party payment claims may support crypto_payment_fit or expansion_and_adoption, "
                "but payment_activity requires separate external corroboration"
            )
        if evidence_claim not in {
            "crypto_payment_product_or_infrastructure",
            "business_customer_or_merchant_focus",
        }:
            raise ValueError("Unsupported payment evidence claim")
        if metric_name in {"payment_activity", "crypto_payment_fit"}:
            if evidence_claim != "crypto_payment_product_or_infrastructure":
                raise ValueError("Payment activity and fit metrics require crypto_payment_product_or_infrastructure evidence")
        elif (evidence_claim != "business_customer_or_merchant_focus"
              or row["claim_type"] != "PAYMENT_ACTIVITY_COUNT_CLAIM"
              or row["unit"] not in {"merchants", "businesses", "countries", "markets"}):
            raise ValueError("Expansion/adoption requires an explicit merchant, business, country, or market count claim")
        if claim.get("reporting_period_status") != "EXPLICIT" or not claim.get("reporting_period_text"):
            raise ValueError("A claim without an explicit reporting period cannot be promoted into a reviewed metric")
        if isinstance(metric_value, bool) or not isinstance(metric_value, (int, float)) or not 0 <= metric_value <= 100:
            raise ValueError("Reviewed metric value must be a number from 0 to 100")
        if not isinstance(method, str) or not method.strip():
            raise ValueError("A reviewer-authored metric calculation method is required")
        if isinstance(evidence_confidence, bool) or not isinstance(evidence_confidence, (int, float)) or not 0 <= evidence_confidence <= 1:
            raise ValueError("Evidence confidence must be a number from 0 to 1")
        try:
            observed = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError("Reviewed observation time must be ISO-8601") from exc
        if observed.tzinfo is None or observed.utcoffset() is None:
            raise ValueError("Reviewed observation time must include a timezone")
        normalized_observed = observed.astimezone(timezone.utc).isoformat()
        stored_observed = datetime.fromisoformat(row["observed_at"].replace("Z", "+00:00"))
        if (stored_observed.tzinfo is None or stored_observed.utcoffset() is None
                or normalized_observed != stored_observed.astimezone(timezone.utc).isoformat()):
            raise ValueError("Reviewed observation time must match the original first-party claim observation")
        now_dt = datetime.now(timezone.utc)
        if observed > now_dt + timedelta(minutes=5) or now_dt - observed > timedelta(days=90):
            raise ValueError("Reviewed observation time must be within the last 90 days and not in the future")
        metric_source = urlparse(row["source_url"])
        official = urlparse(row["website"])
        source_host = (metric_source.hostname or "").lower().removeprefix("www.")
        official_host = (official.hostname or "").lower().removeprefix("www.")
        if (metric_source.scheme != "https" or official.scheme != "https"
                or not official_host
                or (source_host != official_host and not source_host.endswith("." + official_host))):
            raise ValueError("Reviewed payment metric source must remain on the company's official HTTPS domain")

        normalized_observed = observed.astimezone(timezone.utc).isoformat()
        evidence_row = connection.execute(
            """SELECT evidence_id,confidence,observed_at FROM evidence
               WHERE company_id=? AND pipeline=? AND source_url=? AND claim=? AND excerpt=?""",
            (company_id, "crypto_payments", row["source_url"], evidence_claim, claim["excerpt"]),
        ).fetchone()
        if evidence_row is not None and (
            abs(float(evidence_row["confidence"]) - float(evidence_confidence)) > 1e-9
            or evidence_row["observed_at"] != normalized_observed
        ):
            raise ValueError("Existing reviewed evidence conflicts with this claim review")
        if evidence_row is None:
            connection.execute(
                """INSERT INTO evidence(
                   company_id,pipeline,source_name,source_url,claim,excerpt,observed_at,confidence
                   ) VALUES(?,?,?,?,?,?,?,?)""",
                (company_id, "crypto_payments", "Reviewed first-party payment metric claim",
                 row["source_url"], evidence_claim, claim["excerpt"],
                 normalized_observed, float(evidence_confidence)),
            )
            evidence_row = connection.execute(
                """SELECT evidence_id,confidence,observed_at FROM evidence
                   WHERE company_id=? AND pipeline=? AND source_url=? AND claim=? AND excerpt=?""",
                (company_id, "crypto_payments", row["source_url"], evidence_claim, claim["excerpt"]),
            ).fetchone()
        evidence_id = int(evidence_row["evidence_id"])
        metric_row = connection.execute(
            """SELECT metric_id,value,method,reviewed_by FROM reviewed_commercial_metrics
               WHERE company_id=? AND pipeline='crypto_payments' AND metric_name=?
                 AND source_url=? AND observed_at=?""",
            (company_id, metric_name, row["source_url"], normalized_observed),
        ).fetchone()
        if metric_row is not None:
            if (abs(float(metric_row["value"]) - float(metric_value)) > 1e-9
                    or metric_row["method"] != method.strip()
                    or metric_row["reviewed_by"] != reviewer.strip()):
                raise ValueError("Existing reviewed metric conflicts with this claim review")
        else:
            connection.execute(
                """INSERT INTO reviewed_commercial_metrics(
                   company_id,pipeline,metric_name,value,source_url,observed_at,
                   method,reviewed_by,reviewed_at,created_at
                   ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (company_id, "crypto_payments", metric_name, float(metric_value),
                 row["source_url"], normalized_observed, method.strip(),
                 reviewer.strip(), reviewed_at, reviewed_at),
            )
            metric_row = connection.execute(
                """SELECT metric_id,value,method,reviewed_by FROM reviewed_commercial_metrics
                   WHERE company_id=? AND pipeline='crypto_payments' AND metric_name=?
                     AND source_url=? AND observed_at=?""",
                (company_id, metric_name, row["source_url"], normalized_observed),
            ).fetchone()
        metric_id = int(metric_row["metric_id"])
        review_payload.update({
            "metric_name": metric_name, "metric_value": float(metric_value),
            "evidence_claim": evidence_claim, "evidence_id": evidence_id,
            "metric_id": metric_id, "source_url": row["source_url"],
            "observed_at": observed.astimezone(timezone.utc).isoformat(),
            "method": method.strip(), "evidence_confidence": float(evidence_confidence),
            "reporting_period_text": claim["reporting_period_text"],
        })

    cursor = connection.execute(
        """INSERT INTO crypto_payment_metric_claim_reviews(
           claim_id,company_id,decision,metric_id,evidence_id,reviewer,
           reviewed_at,notes,review_json) VALUES(?,?,?,?,?,?,?,?,?)""",
        (claim_id, company_id, decision, metric_id, evidence_id,
         reviewer.strip(), reviewed_at, notes.strip(),
         json.dumps(review_payload, sort_keys=True)),
    )
    review_id = int(cursor.lastrowid)


    return {
        "review_id": review_id, "claim_id": claim_id, "decision": decision,
        "metric_id": metric_id, "evidence_id": evidence_id,
        "reviewed_by": reviewer.strip(), "reviewed_at": reviewed_at,
        "review_payload": review_payload,
    }


class SQLiteRepository:
    def __init__(self, database_path: str | Path):
        self.database_path = str(database_path)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def _initialize(self) -> None:
        schema_path = Path(__file__).with_name("schema.sql")
        with self._connect() as connection:
            connection.executescript(schema_path.read_text(encoding="utf-8"))
            seed_chain_registry(connection, updated_at=datetime.now(timezone.utc).isoformat())
            from bd_master.research.provider_registry import seed_public_provider_registry
            seed_public_provider_registry(connection, updated_at=datetime.now(timezone.utc).isoformat())
            # CREATE TABLE IF NOT EXISTS does not update CHECK constraints on
            # existing production databases. Migrate the operation allowlist
            # explicitly so contact.create works after an in-place upgrade.
            action_request_schema = connection.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='review_action_requests'"
            ).fetchone()
            if action_request_schema is not None and "'contact.create'" not in action_request_schema["sql"]:
                connection.commit()
                connection.execute("PRAGMA foreign_keys = OFF")
                connection.executescript("""
                    BEGIN IMMEDIATE;
                    DROP TRIGGER IF EXISTS trg_review_action_requests_immutable;
                    DROP TRIGGER IF EXISTS trg_review_action_requests_no_delete;
                    DROP INDEX IF EXISTS idx_review_action_requests_pending;
                    CREATE TABLE review_action_requests_migrated (
                        request_id TEXT PRIMARY KEY,
                        maker_issuer TEXT NOT NULL,
                        maker_subject TEXT NOT NULL,
                        tenant_id TEXT NOT NULL,
                        operation TEXT NOT NULL CHECK(operation IN (
                            'signal.promote','evidence.create','reviewed_metric.create',
                            'payment_claim.review','hft_corroboration.review',
                            'crypto_payment_corroboration.review','first_party_verification.review',
                            'hft_independent_evidence.review','public_contact.review','contact.create'
                        )),
                        payload_json TEXT NOT NULL CHECK(json_valid(payload_json)),
                        notes TEXT NOT NULL DEFAULT '',
                        status TEXT NOT NULL DEFAULT 'PENDING'
                            CHECK(status IN ('PENDING','APPROVED','REJECTED')),
                        created_at TEXT NOT NULL,
                        decided_at TEXT,
                        decided_by_issuer TEXT,
                        decided_by_subject TEXT,
                        FOREIGN KEY(maker_issuer,maker_subject)
                            REFERENCES reviewer_principals(issuer,subject),
                        FOREIGN KEY(decided_by_issuer,decided_by_subject)
                            REFERENCES reviewer_principals(issuer,subject),
                        CHECK(
                            (status='PENDING' AND decided_at IS NULL
                              AND decided_by_issuer IS NULL AND decided_by_subject IS NULL)
                            OR
                            (status<>'PENDING' AND decided_at IS NOT NULL
                              AND decided_by_issuer IS NOT NULL AND decided_by_subject IS NOT NULL)
                        )
                    );
                    INSERT INTO review_action_requests_migrated
                    SELECT request_id,maker_issuer,maker_subject,tenant_id,operation,
                           payload_json,notes,status,created_at,decided_at,
                           decided_by_issuer,decided_by_subject
                    FROM review_action_requests;
                    DROP TABLE review_action_requests;
                    ALTER TABLE review_action_requests_migrated RENAME TO review_action_requests;
                    CREATE INDEX idx_review_action_requests_pending
                        ON review_action_requests(status,created_at);
                    CREATE TRIGGER trg_review_action_requests_immutable
                    BEFORE UPDATE ON review_action_requests
                    WHEN OLD.request_id IS NOT NEW.request_id
                      OR OLD.maker_issuer IS NOT NEW.maker_issuer
                      OR OLD.maker_subject IS NOT NEW.maker_subject
                      OR OLD.tenant_id IS NOT NEW.tenant_id
                      OR OLD.operation IS NOT NEW.operation
                      OR OLD.payload_json IS NOT NEW.payload_json
                      OR OLD.notes IS NOT NEW.notes
                      OR OLD.created_at IS NOT NEW.created_at
                      OR OLD.status <> 'PENDING'
                      OR NEW.status NOT IN ('APPROVED','REJECTED')
                    BEGIN
                        SELECT RAISE(ABORT, 'review action request is immutable or already decided');
                    END;
                    CREATE TRIGGER trg_review_action_requests_no_delete
                    BEFORE DELETE ON review_action_requests
                    BEGIN
                        SELECT RAISE(ABORT, 'review action requests cannot be deleted');
                    END;
                    COMMIT;
                """)
                connection.execute("PRAGMA foreign_keys = ON")
            evidence_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(evidence)").fetchall()
            }
            if "pipeline" not in evidence_columns:
                # The new HFT review table references evidence_id. On legacy
                # databases, remove its empty schema-created shell before the
                # evidence-table rebuild, then recreate it against the migrated table.
                connection.execute("PRAGMA foreign_keys = OFF")
                connection.executescript("""
                    DROP TRIGGER IF EXISTS trg_hft_independent_evidence_reviews_no_update;
                    DROP TRIGGER IF EXISTS trg_hft_independent_evidence_reviews_no_delete;
                    DROP TABLE IF EXISTS hft_independent_evidence_reviews;
                """)
                connection.execute("ALTER TABLE evidence ADD COLUMN pipeline TEXT")
                connection.executescript("""
                    CREATE TABLE evidence_migrated (
                        evidence_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        company_id TEXT NOT NULL REFERENCES companies(company_id),
                        pipeline TEXT,
                        source_name TEXT NOT NULL,
                        source_url TEXT NOT NULL,
                        claim TEXT NOT NULL,
                        excerpt TEXT NOT NULL,
                        observed_at TEXT NOT NULL,
                        confidence REAL NOT NULL CHECK(confidence >= 0 AND confidence <= 1),
                        UNIQUE(company_id, pipeline, source_url, claim, excerpt)
                    );
                    INSERT INTO evidence_migrated(
                        evidence_id,company_id,pipeline,source_name,source_url,claim,excerpt,observed_at,confidence
                    )
                    SELECT evidence_id,company_id,pipeline,source_name,source_url,claim,excerpt,observed_at,confidence
                    FROM evidence;
                    DROP TABLE evidence;
                    ALTER TABLE evidence_migrated RENAME TO evidence;
                """)
                # Re-run idempotent DDL so review tables/triggers reference the
                # fully migrated evidence table rather than its temporary predecessor.
                connection.executescript(schema_path.read_text(encoding="utf-8"))
                connection.execute("PRAGMA foreign_keys = ON")

    @staticmethod
    def _insert_audit_outbox_event(
        connection: sqlite3.Connection,
        *,
        event_id: str,
        event_type: str,
        actor_issuer: str,
        actor_subject: str,
        entity_type: str,
        entity_id: str,
        payload: Mapping[str, object],
        occurred_at: str,
    ) -> None:
        """Insert immutable audit payload and delivery state in caller's transaction.

        Protected mutations must call this before committing their own state
        change, using the same SQLite connection. This helper never opens or
        commits a transaction itself.
        """
        if not all(isinstance(value, str) and value.strip() for value in (
            event_id, event_type, actor_issuer, actor_subject,
            entity_type, entity_id, occurred_at,
        )):
            raise ValueError("Audit event identity and metadata must be non-empty strings")
        if not isinstance(payload, Mapping):
            raise ValueError("Audit payload must be a mapping")
        if any(len(value) > maximum for value, maximum in (
            (event_id, 64), (event_type, 128), (actor_issuer, 512),
            (actor_subject, 512), (entity_type, 64), (entity_id, 256),
            (occurred_at, 64),
        )):
            raise ValueError("Audit event metadata exceeds its size limit")
        payload_json = json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
            allow_nan=False,
        )
        if len(payload_json.encode("utf-8")) > 65536:
            raise ValueError("Audit payload exceeds the 64 KiB limit")
        payload_sha256 = hashlib.sha256(
            payload_json.encode("utf-8")
        ).hexdigest()
        connection.execute(
            """INSERT INTO audit_outbox_events(
                   outbox_event_id,event_type,actor_issuer,actor_subject,
                   entity_type,entity_id,payload_json,payload_sha256,occurred_at
               ) VALUES(?,?,?,?,?,?,?,?,?)""",
            (event_id, event_type, actor_issuer, actor_subject, entity_type,
             entity_id, payload_json, payload_sha256, occurred_at),
        )
        connection.execute(
            """INSERT INTO audit_outbox_delivery(
                   outbox_event_id,state,available_at,updated_at
               ) VALUES(?,'PENDING',?,?)""",
            (event_id, occurred_at, occurred_at),
        )

    def claim_audit_outbox_batch(
        self, *, worker_id: str, now: str, lease_expires_at: str, limit: int = 25,
    ) -> list[dict]:
        """Atomically lease ready audit events for one delivery worker."""
        if (not isinstance(worker_id, str) or not worker_id.strip()
                or len(worker_id) > 128 or any(ord(char) < 32 for char in worker_id)):
            raise ValueError("A bounded audit worker identity is required")
        now = _normalize_aware_utc_timestamp(now, "Audit claim time")
        lease_expires_at = _normalize_aware_utc_timestamp(lease_expires_at, "Audit lease expiry")
        if lease_expires_at <= now:
            raise ValueError("Audit lease expiry must be later than the claim time")
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 100:
            raise ValueError("Audit batch limit must be between 1 and 100")
        claimed: list[dict] = []
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            rows = connection.execute(
                """SELECT e.*,d.attempt_count + 1 AS delivery_attempt_count
                   FROM audit_outbox_events e
                   JOIN audit_outbox_delivery d USING(outbox_event_id)
                   WHERE (
                       (d.state IN ('PENDING','RETRY') AND d.available_at <= ?)
                       OR (d.state='IN_FLIGHT' AND d.lease_expires_at <= ?)
                   )
                   ORDER BY e.occurred_at,e.outbox_event_id LIMIT ?""",
                (now, now, limit),
            ).fetchall()
            for row in rows:
                cursor = connection.execute(
                    """UPDATE audit_outbox_delivery
                       SET state='IN_FLIGHT',attempt_count=attempt_count+1,
                           lease_owner=?,lease_expires_at=?,acknowledged_at=NULL,
                           sink_receipt=NULL,updated_at=?
                       WHERE outbox_event_id=? AND (
                           (state IN ('PENDING','RETRY') AND available_at <= ?)
                           OR (state='IN_FLIGHT' AND lease_expires_at <= ?)
                       )""",
                    (worker_id, lease_expires_at, now, row["outbox_event_id"], now, now),
                )
                if cursor.rowcount:
                    claimed.append(dict(row))
        return claimed

    def acknowledge_audit_outbox_event(
        self, *, event_id: str, worker_id: str, sink_receipt: str, now: str,
    ) -> bool:
        """Record a sink acknowledgement only for the worker holding a live lease."""
        if not all(isinstance(value, str) and value.strip() for value in (
            event_id, worker_id, sink_receipt,
        )):
            raise ValueError("Audit acknowledgement fields must be non-empty")
        now = _normalize_aware_utc_timestamp(now, "Audit acknowledgement time")
        if len(sink_receipt) > 512 or any(ord(char) < 32 for char in sink_receipt):
            raise ValueError("Audit sink receipt must be bounded and contain no control characters")
        with self._connect() as connection:
            cursor = connection.execute(
                """UPDATE audit_outbox_delivery
                   SET state='ACKNOWLEDGED',lease_owner=NULL,lease_expires_at=NULL,
                       acknowledged_at=?,sink_receipt=?,last_error_code=NULL,updated_at=?
                   WHERE outbox_event_id=? AND state='IN_FLIGHT'
                     AND lease_owner=? AND lease_expires_at > ?""",
                (now, sink_receipt, now, event_id, worker_id, now),
            )
        return cursor.rowcount == 1

    def retry_audit_outbox_event(
        self, *, event_id: str, worker_id: str, available_at: str,
        now: str, error_code: str,
    ) -> bool:
        """Release a worker's event for retry without storing provider error text."""
        if not all(isinstance(value, str) and value.strip() for value in (
            event_id, worker_id, error_code,
        )):
            raise ValueError("Audit retry fields must be non-empty")
        now = _normalize_aware_utc_timestamp(now, "Audit retry time")
        available_at = _normalize_aware_utc_timestamp(available_at, "Audit retry availability")
        if available_at <= now:
            raise ValueError("Audit retry availability must be later than the current time")
        if len(error_code) > 64 or not re.fullmatch(r"[A-Z0-9_]+", error_code):
            raise ValueError("Audit retry error code must be a bounded identifier")
        with self._connect() as connection:
            cursor = connection.execute(
                """UPDATE audit_outbox_delivery
                   SET state='RETRY',available_at=?,lease_owner=NULL,
                       lease_expires_at=NULL,last_error_code=?,updated_at=?
                   WHERE outbox_event_id=? AND state='IN_FLIGHT' AND lease_owner=?
                     AND lease_expires_at > ?""",
                (available_at, error_code, now, event_id, worker_id, now),
            )
        return cursor.rowcount == 1

    def dead_letter_audit_outbox_event(
        self, *, event_id: str, worker_id: str, now: str,
        error_code: str, max_attempts: int = 8,
    ) -> bool:
        """Terminally quarantine an event after a bounded number of owned attempts."""
        if not all(isinstance(value, str) and value.strip() for value in (
            event_id, worker_id, error_code,
        )):
            raise ValueError("Audit dead-letter fields must be non-empty")
        now = _normalize_aware_utc_timestamp(now, "Audit dead-letter time")
        if len(error_code) > 64 or not re.fullmatch(r"[A-Z0-9_]+", error_code):
            raise ValueError("Audit dead-letter error code must be a bounded identifier")
        if not isinstance(max_attempts, int) or isinstance(max_attempts, bool) or not 1 <= max_attempts <= 100:
            raise ValueError("Audit maximum attempts must be between 1 and 100")
        with self._connect() as connection:
            cursor = connection.execute(
                """UPDATE audit_outbox_delivery
                   SET state='DEAD_LETTER',lease_owner=NULL,lease_expires_at=NULL,
                       last_error_code=?,updated_at=?
                   WHERE outbox_event_id=? AND state='IN_FLIGHT'
                     AND lease_owner=? AND lease_expires_at > ?
                     AND attempt_count >= ?""",
                (error_code, now, event_id, worker_id, now, max_attempts),
            )
        return cursor.rowcount == 1

    @staticmethod
    def reserve_review_idempotency(
        connection: sqlite3.Connection,
        *,
        issuer: str,
        subject: str,
        idempotency_key: str,
        request_payload: Mapping[str, object],
        now: str,
    ) -> dict:
        """Bind a request key to a principal and canonical payload in caller transaction."""
        if not all(isinstance(value, str) and value.strip() for value in (
            issuer, subject, idempotency_key, now,
        )):
            raise ValueError("Idempotency identity, key and timestamp are required")
        if not re.fullmatch(r"[A-Za-z0-9._:-]{16,128}", idempotency_key):
            raise ValueError("Idempotency key must be 16 to 128 safe ASCII characters")
        if not isinstance(request_payload, Mapping):
            raise ValueError("Idempotency request payload must be a mapping")
        canonical = json.dumps(
            request_payload, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False,
        )
        if len(canonical.encode("utf-8")) > 65536:
            raise ValueError("Idempotency request exceeds the 64 KiB limit")
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        connection.execute(
            """INSERT OR IGNORE INTO review_idempotency_requests(
                   issuer,subject,idempotency_key,request_sha256,created_at
               ) VALUES(?,?,?,?,?)""",
            (issuer, subject, idempotency_key, digest, now),
        )
        row = connection.execute(
            """SELECT request_sha256 FROM review_idempotency_requests
               WHERE issuer=? AND subject=? AND idempotency_key=?""",
            (issuer, subject, idempotency_key),
        ).fetchone()
        if row is None:
            raise RuntimeError("Idempotency reservation could not be read back")
        if row["request_sha256"] != digest:
            raise IdempotencyConflictError(
                "Idempotency key was already used with a different request"
            )
        result = connection.execute(
            """SELECT response_json,completed_at FROM review_idempotency_results
               WHERE issuer=? AND subject=? AND idempotency_key=?""",
            (issuer, subject, idempotency_key),
        ).fetchone()
        return {
            "replayed": result is not None,
            "response": json.loads(result["response_json"]) if result else None,
            "completed_at": result["completed_at"] if result else None,
            "request_sha256": digest,
        }

    @staticmethod
    def complete_review_idempotency(
        connection: sqlite3.Connection,
        *,
        issuer: str,
        subject: str,
        idempotency_key: str,
        response: Mapping[str, object],
        completed_at: str,
    ) -> None:
        """Publish the immutable response in the same transaction as the decision."""
        if not all(isinstance(value, str) and value.strip() for value in (
            issuer, subject, idempotency_key, completed_at,
        )):
            raise ValueError("Idempotency completion fields are required")
        if not isinstance(response, Mapping):
            raise ValueError("Idempotency response must be a mapping")
        response_json = json.dumps(
            response, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False,
        )
        if len(response_json.encode("utf-8")) > 65536:
            raise ValueError("Idempotency response exceeds the 64 KiB limit")
        connection.execute(
            """INSERT INTO review_idempotency_results(
                   issuer,subject,idempotency_key,response_json,completed_at
               ) VALUES(?,?,?,?,?)""",
            (issuer, subject, idempotency_key, response_json, completed_at),
        )

    def get_reviewer_authorization(self, principal_id: tuple[str, str]) -> dict | None:
        """Read current reviewer enablement and capabilities by stable (issuer, subject).

        This is deliberately read-only. Provisioning and revocation belong to a
        separately authenticated administrative process; token claims alone
        never create a local reviewer assignment.
        """
        if (not isinstance(principal_id, tuple) or len(principal_id) != 2
                or any(not isinstance(value, str) or not value.strip()
                       for value in principal_id)):
            raise ValueError("A stable issuer and subject tuple is required")
        issuer, subject = principal_id
        with self._connect() as connection:
            row = connection.execute(
                """SELECT issuer,subject,tenant_id,enabled,updated_at
                   FROM reviewer_principals WHERE issuer=? AND subject=?""",
                (issuer, subject),
            ).fetchone()
            if row is None:
                return None
            capabilities = connection.execute(
                """SELECT capability FROM reviewer_capabilities
                   WHERE issuer=? AND subject=? ORDER BY capability""",
                (issuer, subject),
            ).fetchall()
        return {
            "issuer": row["issuer"],
            "subject": row["subject"],
            "tenant_id": row["tenant_id"],
            "enabled": row["enabled"] == 1,
            "capabilities": frozenset(item["capability"] for item in capabilities),
            "updated_at": row["updated_at"],
        }

    def save_signals(self, signals, actor: str = "discovery") -> int:
        """Insert signals idempotently; return the number of newly stored signals."""
        inserted = 0
        with self._connect() as connection:
            for signal in signals:
                cursor = connection.execute(
                    """INSERT OR IGNORE INTO discovery_signals(
                       signal_id,pipeline,source_name,feed_url,article_url,title,summary,
                       publisher,published_at,matched_terms_json,observed_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        signal.signal_id, signal.pipeline.value, signal.source_name,
                        signal.feed_url, signal.article_url, signal.title, signal.summary,
                        signal.publisher, signal.published_at,
                        json.dumps(list(signal.matched_terms)), signal.observed_at.isoformat(),
                    ),
                )
                if cursor.rowcount:
                    inserted += 1
                    connection.execute(
                        """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                           VALUES(?,?,?,?,?)""",
                        (signal.signal_id, "discovery_signal_saved", actor,
                         json.dumps({"pipeline": signal.pipeline.value, "article_url": signal.article_url}),
                         datetime.now(timezone.utc).isoformat()),
                    )
        return inserted

    def list_signals(self, review_state: str | None = None, pipeline: str | None = None) -> list[dict]:
        query = """SELECT signal_id,pipeline,source_name,feed_url,article_url,title,summary,
                   publisher,published_at,matched_terms_json,observed_at,review_state,
                   review_notes,company_id,reviewed_by,reviewed_at
                   FROM discovery_signals"""
        clauses: list[str] = []
        params: list[str] = []
        if review_state is not None:
            clauses.append("review_state=?")
            params.append(SignalReviewState(review_state).value)
        if pipeline is not None:
            clauses.append("pipeline=?")
            params.append(pipeline)
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY observed_at DESC, signal_id"
        with self._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["matched_terms"] = json.loads(item.pop("matched_terms_json"))
            result.append(item)
        return result

    def update_signal_review(
        self, signal_id: str, target_state: str, actor: str, notes: str | None = None
    ) -> None:
        _reject_legacy_reviewer_mutation("Signal review")
        if not actor.strip():
            raise ValueError("A reviewer actor label is required")
        with self._connect() as connection:
            row = connection.execute(
                "SELECT review_state FROM discovery_signals WHERE signal_id=?", (signal_id,)
            ).fetchone()
            if row is None:
                raise KeyError(f"Unknown discovery signal: {signal_id}")
            current, target = validate_transition(row["review_state"], target_state)
            now = datetime.now(timezone.utc).isoformat()
            connection.execute(
                """UPDATE discovery_signals SET review_state=?,review_notes=?,reviewed_by=?,reviewed_at=?
                   WHERE signal_id=?""",
                (target.value, notes, actor, now, signal_id),
            )
            connection.execute(
                """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                   VALUES(?,?,?,?,?)""",
                (signal_id, "signal_review_state_changed", actor,
                 json.dumps({"from": current.value, "to": target.value, "notes": notes}),
                 now),
            )

    def promote_signal(
        self,
        signal_id: str,
        company_name: str,
        website: str,
        first_party_evidence_url: str,
        first_party_evidence_excerpt: str,
        actor: str,
        country: str | None = None,
    ) -> str:
        _reject_legacy_reviewer_mutation("Signal promotion")
        """Create a REVIEW_REQUIRED company record from explicit human-verified details."""
        if not company_name.strip() or not first_party_evidence_excerpt.strip():
            raise ValueError("Company name and first-party evidence excerpt are required")
        if not actor.strip():
            raise ValueError("A reviewer actor label is required")
        website_parts = urlparse(website)
        evidence_parts = urlparse(first_party_evidence_url)
        if website_parts.scheme != "https" or not website_parts.hostname:
            raise ValueError("Company website must be an absolute HTTPS URL")
        if evidence_parts.scheme != "https" or not evidence_parts.hostname:
            raise ValueError("First-party evidence URL must be an absolute HTTPS URL")
        website_host = website_parts.hostname.lower().removeprefix("www.")
        evidence_host = evidence_parts.hostname.lower().removeprefix("www.")
        if evidence_host != website_host and not evidence_host.endswith("." + website_host):
            raise ValueError("First-party evidence must be hosted on the company's website domain")
        company_id = str(uuid4())
        now = datetime.now(timezone.utc)
        with self._connect() as connection:
            signal = connection.execute(
                "SELECT pipeline,review_state FROM discovery_signals WHERE signal_id=?", (signal_id,)
            ).fetchone()
            if signal is None:
                raise KeyError(f"Unknown discovery signal: {signal_id}")
            if signal["review_state"] != SignalReviewState.IN_REVIEW.value:
                raise ValueError("Signal must be IN_REVIEW before promotion")
            existing_companies = connection.execute(
                "SELECT company_id,website FROM companies"
            ).fetchall()
            for existing in existing_companies:
                existing_host = urlparse(existing["website"]).hostname
                if existing_host and existing_host.lower().removeprefix("www.") == website_host:
                    raise ValueError(f"Company website already exists as company_id {existing['company_id']}")
            connection.execute(
                "INSERT INTO companies(company_id,name,website,country,created_at) VALUES(?,?,?,?,?)",
                (company_id, company_name.strip(), website, country, now.isoformat()),
            )
            connection.execute(
                """INSERT INTO evidence(company_id,pipeline,source_name,source_url,claim,excerpt,observed_at,confidence)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (company_id, signal["pipeline"], "Company first-party source", first_party_evidence_url,
                 "company_identity_and_first_party_presence", first_party_evidence_excerpt.strip(),
                 now.isoformat(), 0.5),
            )
            connection.execute(
                """INSERT INTO opportunities(company_id,pipeline,status,score,reasons_json)
                   VALUES(?,?,?,?,?)""",
                (company_id, signal["pipeline"], DecisionStatus.REVIEW_REQUIRED.value, 0.0,
                 json.dumps(["Promoted from a discovery signal; pipeline hard gates still require research"])),
            )
            connection.execute(
                """UPDATE discovery_signals SET review_state=?,company_id=?,reviewed_by=?,reviewed_at=?,
                   review_notes=? WHERE signal_id=?""",
                (SignalReviewState.PROMOTED_TO_COMPANY.value, company_id, actor, now.isoformat(),
                 "Human supplied company identity and first-party evidence", signal_id),
            )
            connection.execute(
                """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                   VALUES(?,?,?,?,?)""",
                (company_id, "company_promoted_from_signal", actor,
                 json.dumps({"signal_id": signal_id, "pipeline": signal["pipeline"],
                             "first_party_evidence_url": first_party_evidence_url}),
                 now.isoformat()),
            )
        return company_id


    def list_pipeline_evidence(self, company_id: str, pipeline: str) -> list[dict]:
        """Return only explicitly stored, pipeline-scoped evidence records."""
        pipeline_value = Pipeline(pipeline)
        with self._connect() as connection:
            if connection.execute(
                "SELECT 1 FROM companies WHERE company_id=?", (company_id,)
            ).fetchone() is None:
                raise KeyError(f"Unknown company: {company_id}")
            rows = connection.execute(
                """SELECT e.evidence_id,e.source_name,e.source_url,e.claim,e.excerpt,e.observed_at,e.confidence,
                          r.reviewer AS independent_reviewed_by,
                          r.reviewed_at AS independent_reviewed_at,
                          r.company_attribution_confirmed,
                          r.claim_attribution_confirmed,
                          r.source_independence_confirmed
                   FROM evidence e
                   LEFT JOIN hft_independent_evidence_reviews r ON r.evidence_id=e.evidence_id
                   WHERE e.company_id=? AND e.pipeline=?
                   ORDER BY e.evidence_id""",
                (company_id, pipeline_value.value),
            ).fetchall()
        return [dict(row) for row in rows]


    def add_evidence(self, company_id: str, pipeline: str, evidence: Evidence, actor: str) -> bool:
        """Attach human-reviewed evidence to one pipeline only."""
        _reject_legacy_reviewer_mutation("add_evidence")
        if not actor.strip():
            raise ValueError("An actor label is required")
        pipeline_value = Pipeline(pipeline)
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            company = connection.execute(
                "SELECT company_id FROM companies WHERE company_id=?", (company_id,)
            ).fetchone()
            if company is None:
                raise KeyError(f"Unknown company: {company_id}")
            cursor = connection.execute(
                """INSERT OR IGNORE INTO evidence(
                   company_id,pipeline,source_name,source_url,claim,excerpt,observed_at,confidence
                   ) VALUES(?,?,?,?,?,?,?,?)""",
                (company_id, pipeline_value.value, evidence.source_name, evidence.source_url,
                 evidence.claim, evidence.excerpt, evidence.observed_at.isoformat(), evidence.confidence),
            )
            connection.execute(
                """INSERT INTO opportunities(company_id,pipeline,status,score,reasons_json)
                   VALUES(?,?,?,?,?)
                   ON CONFLICT(company_id,pipeline) DO NOTHING""",
                (company_id, pipeline_value.value, DecisionStatus.REVIEW_REQUIRED.value, 0.0,
                 json.dumps(["Evidence added; qualification has not yet been run"])),
            )
            if cursor.rowcount:
                connection.execute(
                    """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                       VALUES(?,?,?,?,?)""",
                    (company_id, "pipeline_evidence_added", actor,
                     json.dumps({"pipeline": pipeline_value.value, "claim": evidence.claim,
                                 "source_url": evidence.source_url}), now),
                )
            return bool(cursor.rowcount)


    def review_hft_independent_evidence(
        self, company_id: str, pipeline: str, claim: str, source_url: str,
        reviewer: str, *, company_attribution_confirmed: bool,
        claim_attribution_confirmed: bool, source_independence_confirmed: bool,
        notes: str,
    ) -> int:
        _reject_legacy_reviewer_mutation("HFT independent evidence review")
        """Attest to exact company attribution and source independence for one HFT evidence row."""
        allowed = {
            "company_exchange_account_control",
            "verified_company_trading_activity",
        }
        if pipeline != Pipeline.MARKET_MAKING_HFT.value or claim not in allowed:
            raise ValueError("Only the two independent HFT evidence claims can be reviewed here")
        if not isinstance(reviewer, str) or not reviewer.strip():
            raise ValueError("An authenticated reviewer identity is required")
        if (company_attribution_confirmed is not True
                or claim_attribution_confirmed is not True
                or source_independence_confirmed is not True):
            raise ValueError("All company, claim and source-independence confirmations are required")
        if not isinstance(notes, str) or len(notes.strip()) < 20:
            raise ValueError("Review notes must contain at least 20 characters")
        source = urlparse(source_url)
        try:
            standard_port = source.port in (None, 443)
        except ValueError:
            standard_port = False
        if (source.scheme != "https" or not source.hostname or source.username
                or source.password or not standard_port):
            raise ValueError("Independent evidence source must be standard-port HTTPS")
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            row = connection.execute(
                """SELECT e.evidence_id,e.source_url,e.claim,e.pipeline,c.website
                   FROM evidence e JOIN companies c ON c.company_id=e.company_id
                   WHERE e.company_id=? AND e.pipeline=? AND e.claim=? AND e.source_url=?""",
                (company_id, pipeline, claim, source_url),
            ).fetchone()
            if row is None:
                raise KeyError("The exact company, pipeline, claim and source evidence row must exist before review")
            official = urlparse(row["website"])
            official_host = (official.hostname or "").lower().removeprefix("www.")
            source_host = source.hostname.lower().removeprefix("www.")
            if (not official_host or official.scheme != "https"
                    or source_host == official_host
                    or source_host.endswith("." + official_host)
                    or official_host.endswith("." + source_host)):
                raise ValueError("Independent evidence must be hosted outside the company's official domain")
            existing = connection.execute(
                "SELECT review_id FROM hft_independent_evidence_reviews WHERE evidence_id=?",
                (row["evidence_id"],),
            ).fetchone()
            if existing:
                raise ValueError("This HFT evidence row already has an immutable review")
            cursor = connection.execute(
                """INSERT INTO hft_independent_evidence_reviews(
                   evidence_id,company_id,pipeline,claim,source_url,reviewer,reviewed_at,
                   company_attribution_confirmed,claim_attribution_confirmed,
                   source_independence_confirmed,notes
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (row["evidence_id"], company_id, pipeline, claim, source_url,
                 reviewer.strip(), now, 1, 1, 1, notes.strip()),
            )
            connection.execute(
                """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                   VALUES(?,?,?,?,?)""",
                (company_id, "hft_independent_evidence_reviewed", reviewer.strip(),
                 json.dumps({"evidence_id": row["evidence_id"], "claim": claim,
                             "source_url": source_url, "source_independence_confirmed": True}),
                 now),
            )
            return int(cursor.lastrowid)


    def save_first_party_verification(
        self, company_id: str, result: dict, actor: str = "first_party_verifier"
    ) -> int:
        """Persist an auditable first-party assessment without qualifying its claims."""
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("An actor label is required")
        if not isinstance(result, dict):
            raise ValueError("Verification result must be an object")
        if result.get("company_id") != company_id:
            raise ValueError("Verification company ID does not match the requested company")
        pipeline = Pipeline(result.get("pipeline")).value
        if result.get("status") not in {
            "SOURCE_AND_IDENTITY_VERIFIED", "IDENTITY_NOT_ESTABLISHED", "STALE",
        }:
            raise ValueError("Unsupported first-party verification status")
        if result.get("qualification_usable") is not False:
            raise ValueError("First-party verification must remain non-qualifying")
        if result.get("commercial_metrics") != {}:
            raise ValueError("First-party verification cannot supply commercial metrics")
        source_url = result.get("source_url")
        source = urlparse(source_url) if isinstance(source_url, str) else None
        try:
            source_port_ok = source.port in (None, 443) if source else False
        except ValueError:
            source_port_ok = False
        if (not source or source.scheme != "https" or not source.hostname
                or source.username or source.password or not source_port_ok):
            raise ValueError("Verification source must be standard-port HTTPS")
        retrieved_at = result.get("retrieved_at")
        try:
            parsed_time = datetime.fromisoformat(retrieved_at.replace("Z", "+00:00"))
        except (AttributeError, ValueError):
            raise ValueError("Verification requires a valid retrieval timestamp")
        if parsed_time.tzinfo is None or parsed_time.utcoffset() is None:
            raise ValueError("Verification retrieval timestamp must include a timezone")
        claims = result.get("verified_claims")
        if not isinstance(claims, list):
            raise ValueError("Verified claims must be a list")
        allowed_claims = {
            "company_identity_and_first_party_presence",
            *(
                {"market_making_or_hft_activity", "market_making_activity", "hft_activity", "institutional_or_professional_presence", "market_quality_need", "buying_signals", "commercial_capacity", "company_exchange_symbol_attribution"}
                if pipeline == Pipeline.MARKET_MAKING_HFT.value else
                {"crypto_payment_product_or_infrastructure", "business_customer_or_merchant_focus",
                 "operational_business", "commercial_capacity"}
            ),
        }
        for claim in claims:
            if not isinstance(claim, dict) or claim.get("source_url") != source_url:
                raise ValueError("Every verified claim must retain the exact assessed source URL")
            if claim.get("claim") not in allowed_claims:
                raise ValueError("Claim is not allowed for this pipeline's first-party assessment")
            if claim.get("claim") == "company_exchange_symbol_attribution":
                symbol = claim.get("symbol")
                if (pipeline != Pipeline.MARKET_MAKING_HFT.value
                        or claim.get("exchange") != "Binance"
                        or not isinstance(symbol, str)
                        or re.fullmatch(r"[A-Z0-9]{5,20}", symbol) is None
                        or re.search(
                            r"\bBinance\s+(?:spot\s+)?(?:trading\s+)?symbol\s*(?:is|:)\s*"
                            + re.escape(symbol) + r"\b",
                            claim.get("excerpt", ""),
                        ) is None):
                    raise ValueError("HFT symbol attribution must retain an explicit Binance symbol declaration")
            if not isinstance(claim.get("excerpt"), str) or not claim["excerpt"].strip():
                raise ValueError("Each verified claim must retain its source excerpt")
            reliability = claim.get("source_reliability")
            if (isinstance(reliability, bool) or not isinstance(reliability, (int, float))
                    or abs(float(reliability) - SOURCE_RELIABILITY) > 1e-9):
                raise ValueError("First-party verification source reliability must match the configured verifier value")
            expected_basis = (
                "Exact recorded company name on recorded official HTTPS domain"
                if claim["claim"] == "company_identity_and_first_party_presence"
                else "Explicit non-negated first-party wording; claim remains a company disclosure"
            )
            if (claim.get("source_name") != "Recorded company first-party website"
                    or claim.get("verification_basis") != expected_basis):
                raise ValueError("Claim source name or verification basis does not match the first-party verifier")
            try:
                claim_observed = datetime.fromisoformat(claim.get("observed_at", "").replace("Z", "+00:00"))
            except (AttributeError, TypeError, ValueError) as exc:
                raise ValueError("Claim observation timestamp must be timezone-aware ISO-8601") from exc
            if (claim_observed.tzinfo is None or claim_observed.utcoffset() is None
                    or claim_observed.astimezone(timezone.utc) != parsed_time.astimezone(timezone.utc)):
                raise ValueError("Claim observation timestamp must match the assessment retrieval time")
        if result["status"] == "SOURCE_AND_IDENTITY_VERIFIED" and not any(
            item.get("claim") == "company_identity_and_first_party_presence" for item in claims
        ):
            raise ValueError("Verified first-party assessment requires its identity claim")
        if result["status"] != "SOURCE_AND_IDENTITY_VERIFIED" and claims:
            raise ValueError("Unverified or stale assessments cannot contain verified claims")

        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            company = connection.execute(
                "SELECT website FROM companies WHERE company_id=?", (company_id,)
            ).fetchone()
            if company is None:
                raise KeyError(f"Unknown company: {company_id}")
            official = urlparse(company["website"])
            try:
                official_port_ok = official.port in (None, 443)
            except ValueError:
                official_port_ok = False
            official_host = official.hostname.lower().removeprefix("www.") if official.hostname else ""
            source_host = source.hostname.lower().removeprefix("www.")
            if (official.scheme != "https" or not official_host or official.username
                    or official.password or not official_port_ok
                    or (source_host != official_host
                        and not source_host.endswith("." + official_host))):
                raise ValueError("Verification source must belong to the recorded official domain")
            cursor = connection.execute(
                """INSERT OR IGNORE INTO first_party_verification_assessments(
                   company_id,pipeline,source_url,retrieved_at,assessment_status,
                   verified_claim_count,assessment_json,review_status,
                   qualification_usable,created_at
                   ) VALUES(?,?,?,?,?,?,?,'UNREVIEWED',0,?)""",
                (
                    company_id, pipeline, source_url, parsed_time.astimezone(timezone.utc).isoformat(),
                    result["status"], len(claims), json.dumps(result, sort_keys=True), now,
                ),
            )
            if cursor.rowcount:
                assessment_id = int(cursor.lastrowid)
                connection.execute(
                    """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                       VALUES(?,?,?,?,?)""",
                    (
                        company_id, "first_party_verification_saved", actor.strip(),
                        json.dumps({
                            "assessment_id": assessment_id,
                            "pipeline": pipeline,
                            "source_url": source_url,
                            "assessment_status": result["status"],
                            "verified_claim_count": len(claims),
                            "review_status": "UNREVIEWED",
                            "qualification_usable": False,
                        }),
                        now,
                    ),
                )
            else:
                existing = connection.execute(
                    """SELECT assessment_id FROM first_party_verification_assessments
                       WHERE company_id=? AND pipeline=? AND source_url=? AND retrieved_at=?""",
                    (
                        company_id, pipeline, source_url,
                        parsed_time.astimezone(timezone.utc).isoformat(),
                    ),
                ).fetchone()
                assessment_id = int(existing["assessment_id"]) if existing else 0
            return assessment_id


    def automatically_approve_first_party_verification(
        self, company_id: str, assessment_id: int,
    ) -> dict:
        """Promote only a fresh, immutable verifier result under the signed analyst identity."""
        if isinstance(assessment_id, bool) or not isinstance(assessment_id, int) or assessment_id < 1:
            raise ValueError("assessment_id must be a positive integer")
        now_dt = datetime.now(timezone.utc)
        now = now_dt.isoformat()
        with self._connect() as connection:
            row = connection.execute(
                """SELECT a.assessment_id,a.company_id,a.pipeline,a.source_url,
                          a.retrieved_at,a.assessment_status,a.assessment_json,
                          a.qualification_usable,co.website
                   FROM first_party_verification_assessments a
                   JOIN companies co ON co.company_id=a.company_id
                   WHERE a.assessment_id=? AND a.company_id=?""",
                (assessment_id, company_id),
            ).fetchone()
            if row is None:
                raise KeyError(f"Unknown first-party verification assessment: {assessment_id}")
            previous = connection.execute(
                "SELECT review_id,decision,reviewer,evidence_count FROM first_party_verification_reviews WHERE assessment_id=?",
                (assessment_id,),
            ).fetchone()
            if previous is not None:
                return {
                    "assessment_id": assessment_id,
                    "review_id": int(previous["review_id"]),
                    "decision": previous["decision"],
                    "analyst": previous["reviewer"],
                    "evidence_count": int(previous["evidence_count"]),
                    "status": "ALREADY_DECIDED",
                }

            assessment = json.loads(row["assessment_json"])
            if (row["assessment_status"] != "SOURCE_AND_IDENTITY_VERIFIED"
                    or assessment.get("status") != "SOURCE_AND_IDENTITY_VERIFIED"
                    or row["qualification_usable"] != 0
                    or assessment.get("qualification_usable") is not False
                    or assessment.get("commercial_metrics") != {}
                    or assessment.get("company_id") != company_id
                    or assessment.get("pipeline") != row["pipeline"]
                    or assessment.get("source_url") != row["source_url"]):
                raise ValueError("Only a matching, verified, non-qualifying first-party assessment can be promoted")
            try:
                observed = datetime.fromisoformat(row["retrieved_at"].replace("Z", "+00:00"))
            except (AttributeError, TypeError, ValueError) as exc:
                raise ValueError("Assessment timestamp must be timezone-aware ISO-8601") from exc
            if observed.tzinfo is None or observed.utcoffset() is None:
                raise ValueError("Assessment timestamp must include a timezone")
            observed = observed.astimezone(timezone.utc)
            if observed > now_dt + timedelta(minutes=5) or now_dt - observed > timedelta(days=90):
                raise ValueError("Automated evidence promotion requires a fresh assessment no older than 90 days")
            claims = assessment.get("verified_claims")
            if not isinstance(claims, list) or not claims:
                raise ValueError("Verified first-party claims are required for automated promotion")

            promotion = {
                "decision_type": "AUTOMATED_FIRST_PARTY_EVIDENCE_PROMOTION",
                "assessment_id": assessment_id,
                "company_id": company_id,
                "pipeline": row["pipeline"],
                "status": "APPROVED_AS_EVIDENCE",
                "submission_eligible": False,
                "opportunity_score": 0.0,
                "evidence_confidence": 0.0,
                "evaluated_at": now,
                "evidence": claims,
            }
            evidence_ids = []
            with connection:
                # Re-read the immutable assessment and review slot under the write
                # transaction so concurrent cycles cannot approve it twice.
                current = connection.execute(
                    """SELECT assessment_status,assessment_json,qualification_usable
                       FROM first_party_verification_assessments
                       WHERE assessment_id=? AND company_id=?""",
                    (assessment_id, company_id),
                ).fetchone()
                if current is None or current["assessment_status"] != "SOURCE_AND_IDENTITY_VERIFIED" or current["qualification_usable"] != 0:
                    raise ValueError("First-party assessment changed before automated promotion")
                if connection.execute(
                    "SELECT 1 FROM first_party_verification_reviews WHERE assessment_id=?",
                    (assessment_id,),
                ).fetchone():
                    raise ValueError("First-party assessment already has an immutable decision")
                for item in claims:
                    if (not isinstance(item, dict)
                            or item.get("source_url") != row["source_url"]
                            or not isinstance(item.get("claim"), str)
                            or not isinstance(item.get("excerpt"), str)
                            or not item["excerpt"].strip()):
                        raise ValueError("Verified claim is malformed or has mismatched source attribution")
                    cursor = connection.execute(
                        """INSERT OR IGNORE INTO evidence(
                           company_id,pipeline,source_name,source_url,claim,excerpt,observed_at,confidence
                           ) VALUES(?,?,?,?,?,?,?,?)""",
                        (
                            company_id, row["pipeline"], item["source_name"], item["source_url"],
                            item["claim"], item["excerpt"], item["observed_at"],
                            float(item["source_reliability"]),
                        ),
                    )
                    if cursor.rowcount:
                        evidence_ids.append(int(cursor.lastrowid))
                    else:
                        existing = connection.execute(
                            """SELECT evidence_id FROM evidence WHERE company_id=? AND pipeline=?
                               AND source_url=? AND claim=? AND excerpt=?""",
                            (company_id, row["pipeline"], item["source_url"], item["claim"], item["excerpt"]),
                        ).fetchone()
                        if existing:
                            evidence_ids.append(int(existing["evidence_id"]))
                review_payload = {**promotion, "evidence_ids": evidence_ids}
                signed = sign_automated_decision(review_payload)
                if not verify_automated_decision_signature(signed):
                    raise ValueError("Automated analyst signature verification failed")
                actor = signed["analyst_attribution"]["principal"]
                cursor = connection.execute(
                    """INSERT INTO first_party_verification_reviews(
                       assessment_id,company_id,decision,evidence_count,reviewer,
                       reviewed_at,notes,review_json
                       ) VALUES(?,?,'APPROVE_AS_EVIDENCE',?,?,?,?,?)""",
                    (
                        assessment_id, company_id, len(evidence_ids), actor, now,
                        "Automated analyst decision; signed attribution is retained in review_json.",
                        json.dumps(signed, sort_keys=True),
                    ),
                )
                connection.execute(
                    """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                       VALUES(?,?,?,?,?)""",
                    (
                        company_id, "first_party_evidence_automatically_promoted", actor,
                        json.dumps({
                            "assessment_id": assessment_id,
                            "pipeline": row["pipeline"],
                            "decision": "APPROVE_AS_EVIDENCE",
                            "evidence_ids": evidence_ids,
                            "analyst_attribution": signed["analyst_attribution"],
                        }, sort_keys=True), now,
                    ),
                )
            return {
                "assessment_id": assessment_id,
                "review_id": int(cursor.lastrowid),
                "decision": "APPROVE_AS_EVIDENCE",
                "analyst": actor,
                "evidence_count": len(evidence_ids),
                "status": "EVIDENCE_PROMOTED",
                "qualification_eligible": False,
            }


    def review_first_party_verification(
        self,
        company_id: str,
        assessment_id: int,
        decision: str,
        reviewer: str,
        *,
        source_identity_confirmed: bool = False,
        claim_attribution_confirmed: bool = False,
        notes: str = "",
    ) -> dict:
        _reject_legacy_reviewer_mutation("First-party verification review")
        """Legacy actor-string entry point; protected routes must use auth service."""
        with self._connect() as connection:
            result = _review_first_party_verification_on_connection(
                connection, company_id, assessment_id, decision, reviewer,
                source_identity_confirmed=source_identity_confirmed,
                claim_attribution_confirmed=claim_attribution_confirmed,
                notes=notes,
            )
            connection.execute(
                """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                   VALUES(?,?,?,?,?)""",
                (company_id, "first_party_verification_reviewed", reviewer.strip(),
                 json.dumps({"review_id": result["review_id"],
                             "assessment_id": assessment_id,
                             "decision": decision,
                             "evidence_ids": result["evidence_ids"]}, sort_keys=True),
                 result["reviewed_at"]),
            )
            return result

    def list_first_party_verifications(
        self, company_id: str, pipeline: str | None = None, *, limit: int = 50
    ) -> list[dict]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise ValueError("First-party verification page size must be between 1 and 100")
        query = """SELECT a.assessment_id,a.company_id,a.pipeline,a.source_url,a.retrieved_at,
                          a.assessment_status,a.verified_claim_count,a.assessment_json,
                          a.review_status,a.qualification_usable,a.created_at,
                          r.review_id,r.decision AS review_decision,r.evidence_count,
                          r.reviewer,r.reviewed_at,r.notes AS review_notes
                   FROM first_party_verification_assessments a
                   LEFT JOIN first_party_verification_reviews r ON r.assessment_id=a.assessment_id
                   WHERE a.company_id=?"""
        params: list[str] = [company_id]
        if pipeline is not None:
            query += " AND pipeline=?"
            params.append(Pipeline(pipeline).value)
        query += " ORDER BY a.assessment_id LIMIT ?"
        params.append(limit)
        with self._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        output = []
        for row in rows:
            item = dict(row)
            item["qualification_usable"] = bool(item["qualification_usable"])
            item["assessment"] = json.loads(item.pop("assessment_json"))
            output.append(item)
        return output

    def save_public_contact_candidates(
        self, company_id: str, result: dict, actor: str = "research_automation"
    ) -> int:
        """Persist extracted public people as isolated, unreviewed candidates."""
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("An actor label is required")
        if not isinstance(result, dict) or result.get("record_type") != "PUBLIC_DECISION_MAKER_CANDIDATES":
            raise ValueError("Expected public decision-maker candidate results")
        if result.get("persisted") is not False or result.get("qualification_effect") != "NONE":
            raise ValueError("Only non-qualifying, unpersisted candidate results may be stored")
        retrieved_at = result.get("retrieved_at")
        try:
            datetime.fromisoformat(retrieved_at.replace("Z", "+00:00"))
        except (AttributeError, ValueError):
            raise ValueError("A valid retrieval timestamp is required")
        official = urlparse(result.get("official_website", ""))
        source = urlparse(result.get("source_url", ""))
        if (official.scheme != "https" or not official.hostname or official.username or official.password
                or official.port not in (None, 443)):
            raise ValueError("Recorded company website must be standard-port HTTPS")
        if (source.scheme != "https" or not source.hostname or source.username or source.password
                or source.port not in (None, 443)):
            raise ValueError("Candidate source must be standard-port HTTPS")
        official_host = official.hostname.lower().removeprefix("www.").rstrip(".")
        source_host = source.hostname.lower().removeprefix("www.").rstrip(".")
        if source_host != official_host and not source_host.endswith("." + official_host):
            raise ValueError("Candidate source must remain on the recorded official website")
        candidates = result.get("candidates")
        if not isinstance(candidates, list):
            raise ValueError("Candidate list is required")
        inserted = 0
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            company = connection.execute(
                "SELECT website FROM companies WHERE company_id=?", (company_id,)
            ).fetchone()
            if company is None:
                raise KeyError(f"Unknown company: {company_id}")
            recorded = urlparse(company["website"])
            if (recorded.scheme != "https" or not recorded.hostname
                    or recorded.hostname.lower().removeprefix("www.").rstrip(".") != official_host):
                raise ValueError("Candidate website does not match the company's recorded official domain")
            for candidate in candidates:
                if not isinstance(candidate, dict):
                    raise ValueError("Each public person candidate must be an object")
                if (candidate.get("review_status") != "UNREVIEWED"
                        or candidate.get("qualification_effect") != "NONE"
                        or candidate.get("contact_persisted") is not False
                        or candidate.get("source_type") != "SCHEMA_ORG_PERSON_JSON_LD"):
                    raise ValueError("Candidate must remain unreviewed and non-qualifying")
                name, role = candidate.get("full_name"), candidate.get("role")
                candidate_url = candidate.get("source_url")
                email = candidate.get("email")
                if not isinstance(name, str) or not name.strip() or not isinstance(role, str) or not role.strip():
                    raise ValueError("Candidate name and role are required")
                if candidate_url != result["source_url"]:
                    raise ValueError("Candidate source URL must match the fetched page")
                if email is not None and (
                    not isinstance(email, str) or len(email) > 254 or "@" not in email
                    or any(char.isspace() for char in email)
                ):
                    raise ValueError("Candidate email must be an explicitly extracted address or null")
                cursor = connection.execute(
                    """INSERT OR IGNORE INTO public_contact_candidates(
                       company_id,full_name,role,email,source_url,source_type,retrieved_at,
                       candidate_json,review_status,qualification_effect,created_at
                       ) VALUES(?,?,?,?,?,?,?,?, 'UNREVIEWED','NONE',?)""",
                    (company_id, name.strip(), role.strip(), email, candidate_url,
                     candidate["source_type"], retrieved_at,
                     json.dumps(candidate, sort_keys=True), now),
                )
                if cursor.rowcount:
                    inserted += 1
                    connection.execute(
                        """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                           VALUES(?,?,?,?,?)""",
                        (company_id, "public_contact_candidate_saved", actor,
                         json.dumps({"candidate_id": cursor.lastrowid, "full_name": name.strip(),
                                     "role": role.strip(), "source_url": candidate_url,
                                     "email_supplied": bool(email),
                                     "review_status": "UNREVIEWED", "qualification_effect": "NONE"}),
                         now),
                    )
        return inserted

    def list_public_contact_candidates(self, company_id: str) -> list[dict]:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT p.candidate_id,p.company_id,p.full_name,p.role,p.email,p.source_url,
                          p.source_type,p.retrieved_at,p.review_status,p.qualification_effect,
                          p.candidate_json,r.decision AS review_decision,
                          r.reviewed_by,r.reviewed_at,r.notes AS review_notes
                   FROM public_contact_candidates p
                   LEFT JOIN public_contact_candidate_reviews r
                     ON r.candidate_id=p.candidate_id
                   WHERE p.company_id=? ORDER BY p.candidate_id""",
                (company_id,),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["candidate"] = json.loads(item.pop("candidate_json"))
            result.append(item)
        return result

    def review_public_contact_candidate(
        self, company_id: str, candidate_id: int, decision: str,
        actor: str, notes: str = "",
    ) -> dict:
        """Record an explicit analyst decision; approval creates a normal public contact."""
        _reject_legacy_reviewer_mutation("Public contact candidate review")
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("An actor label is required")
        if decision not in {"APPROVE_AS_CONTACT", "REJECT"}:
            raise ValueError("Decision must be APPROVE_AS_CONTACT or REJECT")
        if not isinstance(notes, str):
            raise ValueError("Review notes must be text")
        reviewed_at = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            candidate = connection.execute(
                """SELECT candidate_id,company_id,full_name,role,email,source_url,
                          review_status,qualification_effect
                   FROM public_contact_candidates
                   WHERE candidate_id=? AND company_id=?""",
                (candidate_id, company_id),
            ).fetchone()
            if candidate is None:
                raise KeyError(f"Unknown public contact candidate: {candidate_id}")
            if candidate["review_status"] != "UNREVIEWED" or candidate["qualification_effect"] != "NONE":
                raise ValueError("Candidate state is not eligible for analyst review")
            existing_review = connection.execute(
                "SELECT review_id FROM public_contact_candidate_reviews WHERE candidate_id=?",
                (candidate_id,),
            ).fetchone()
            if existing_review is not None:
                raise ValueError("Candidate has already received an analyst decision")
            cursor = connection.execute(
                """INSERT INTO public_contact_candidate_reviews(
                   candidate_id,decision,reviewed_by,reviewed_at,notes
                   ) VALUES(?,?,?,?,?)""",
                (candidate_id, decision, actor.strip(), reviewed_at, notes.strip()),
            )
            review_id = int(cursor.lastrowid)
            contact_inserted = False
            if decision == "APPROVE_AS_CONTACT":
                contact_cursor = connection.execute(
                    """INSERT OR IGNORE INTO contacts(
                       company_id,full_name,role,source_url,publicly_listed,email
                       ) VALUES(?,?,?,?,1,?)""",
                    (company_id, candidate["full_name"], candidate["role"],
                     candidate["source_url"], candidate["email"]),
                )
                contact_inserted = bool(contact_cursor.rowcount)
                if contact_inserted:
                    connection.execute(
                        """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                           VALUES(?,?,?,?,?)""",
                        (company_id, "public_contact_added", actor.strip(),
                         json.dumps({"full_name": candidate["full_name"],
                                     "role": candidate["role"],
                                     "source_url": candidate["source_url"],
                                     "email_supplied": bool(candidate["email"]),
                                     "candidate_id": candidate_id,
                                     "review_id": review_id}), reviewed_at),
                    )
            connection.execute(
                """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                   VALUES(?,?,?,?,?)""",
                (company_id, "public_contact_candidate_reviewed", actor.strip(),
                 json.dumps({"candidate_id": candidate_id, "review_id": review_id,
                             "decision": decision, "contact_inserted": contact_inserted}),
                 reviewed_at),
            )
        return {
            "candidate_id": candidate_id,
            "review_id": review_id,
            "decision": decision,
            "contact_inserted": contact_inserted,
            "qualification_effect": "NONE",
        }

    def automatically_approve_public_contact_candidate(
        self, company_id: str, candidate_id: int, *, max_age_days: int = 30,
    ) -> dict:
        """Apply a signed, deterministic policy to official-site people candidates.

        Only explicit schema.org Person records with a current, senior commercial
        or executive title are promoted. This does not affect company qualification.
        """
        if isinstance(max_age_days, bool) or not isinstance(max_age_days, int) or max_age_days < 1:
            raise ValueError("max_age_days must be a positive integer")
        identity = authenticate_automated_analyst()
        now = datetime.now(timezone.utc)
        with self._connect() as connection:
            row = connection.execute(
                """SELECT p.candidate_id,p.company_id,p.full_name,p.role,p.email,p.source_url,
                          p.source_type,p.retrieved_at,p.candidate_json,p.review_status,
                          p.qualification_effect,c.website
                   FROM public_contact_candidates p
                   JOIN companies c ON c.company_id=p.company_id
                   WHERE p.candidate_id=? AND p.company_id=?""",
                (candidate_id, company_id),
            ).fetchone()
            if row is None:
                raise KeyError(f"Unknown public contact candidate: {candidate_id}")
            existing = connection.execute(
                "SELECT decision FROM public_contact_candidate_reviews WHERE candidate_id=?",
                (candidate_id,),
            ).fetchone()
            if existing is not None:
                return {"candidate_id": candidate_id, "status": "ALREADY_REVIEWED",
                        "decision": existing["decision"], "contact_inserted": False}
            if row["review_status"] != "UNREVIEWED" or row["qualification_effect"] != "NONE":
                raise ValueError("Candidate is not in an eligible unreviewed state")

            official = urlparse(row["website"])
            source = urlparse(row["source_url"])
            official_host = (official.hostname or "").lower().removeprefix("www.").rstrip(".")
            source_host = (source.hostname or "").lower().removeprefix("www.").rstrip(".")
            source_is_official = (
                official.scheme == "https" and source.scheme == "https"
                and official.username is None and official.password is None
                and source.username is None and source.password is None
                and official.port in (None, 443) and source.port in (None, 443)
                and bool(official_host)
                and (source_host == official_host or source_host.endswith("." + official_host))
            )
            try:
                observed_at = datetime.fromisoformat(row["retrieved_at"].replace("Z", "+00:00"))
                age_days = (now - observed_at.astimezone(timezone.utc)).total_seconds() / 86400
            except (AttributeError, ValueError):
                age_days = float("inf")
            try:
                candidate_payload = json.loads(row["candidate_json"])
            except (TypeError, ValueError):
                candidate_payload = {}
            exact_record = (
                isinstance(candidate_payload, dict)
                and candidate_payload.get("full_name") == row["full_name"]
                and candidate_payload.get("role") == row["role"]
                and candidate_payload.get("source_url") == row["source_url"]
                and candidate_payload.get("source_type") == "SCHEMA_ORG_PERSON_JSON_LD"
                and candidate_payload.get("review_status") == "UNREVIEWED"
                and candidate_payload.get("qualification_effect") == "NONE"
            )
            role_text = row["role"].casefold()
            senior_role_terms = (
                "chief", "ceo", "cto", "cfo", "coo", "cio", "cpo",
                "founder", "co-founder", "president", "owner",
                "managing director", "executive director", "vice president",
                "vp ", "head of trading", "head of market", "head of business",
                "head of partnership", "head of institutional", "head of commercial",
                "head of payment", "head of finance", "head of revenue",
                "head of operations", "partner",
            )
            senior_role = any(term in role_text for term in senior_role_terms)
            fresh = 0 <= age_days <= max_age_days
            approve = (
                source_is_official and exact_record and fresh and senior_role
                and bool(row["full_name"].strip()) and bool(row["role"].strip())
            )
            reason = (
                "Official-domain schema.org Person record with a current executive or relevant senior commercial title."
                if approve else
                "Candidate did not satisfy the official-domain, exact-record, freshness, or senior-role policy."
            )
            decision_payload = {
                "decision_type": "public_contact_candidate_review",
                "company_id": company_id,
                "candidate_id": candidate_id,
                "decision": "APPROVE_AS_CONTACT" if approve else "REJECT",
                "full_name": row["full_name"],
                "role": row["role"],
                "source_url": row["source_url"],
                "retrieved_at": row["retrieved_at"],
                "policy": "official_schema_person_current_senior_role_v1",
                "max_age_days": max_age_days,
                "reason": reason,
                "qualification_effect": "NONE",
            }
            signed_decision = sign_automated_decision(decision_payload)
            if not verify_automated_decision_signature(signed_decision):
                raise RuntimeError("Automated contact decision signature verification failed")
            decision = decision_payload["decision"]
            notes = json.dumps({"policy": decision_payload["policy"], "reason": reason},
                               sort_keys=True)
            cursor = connection.execute(
                """INSERT INTO public_contact_candidate_reviews(
                   candidate_id,decision,reviewed_by,reviewed_at,notes
                   ) VALUES(?,?,?,?,?)""",
                (candidate_id, decision, identity["principal"], now.isoformat(), notes),
            )
            review_id = int(cursor.lastrowid)
            contact_inserted = False
            if approve:
                contact_cursor = connection.execute(
                    """INSERT OR IGNORE INTO contacts(
                       company_id,full_name,role,source_url,publicly_listed,email
                       ) VALUES(?,?,?,?,1,?)""",
                    (company_id, row["full_name"], row["role"], row["source_url"], row["email"]),
                )
                contact_inserted = bool(contact_cursor.rowcount)
            connection.execute(
                """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                   VALUES(?,?,?,?,?)""",
                (company_id, "public_contact_candidate_automatically_reviewed",
                 identity["principal"],
                 json.dumps({"review_id": review_id, "signed_decision": signed_decision,
                             "contact_inserted": contact_inserted}, sort_keys=True),
                 now.isoformat()),
            )
        return {
            "candidate_id": candidate_id,
            "review_id": review_id,
            "status": "CONTACT_PROMOTED" if approve else "CANDIDATE_REJECTED",
            "decision": decision,
            "contact_inserted": contact_inserted,
            "analyst_attribution": identity,
            "qualification_effect": "NONE",
        }

    def add_contact(self, company_id: str, contact: Contact, actor: str) -> bool:
        """Store only explicitly sourced, publicly listed professional contacts."""
        _reject_legacy_reviewer_mutation("add_contact")
        if not actor.strip():
            raise ValueError("An actor label is required")
        if not contact.publicly_listed:
            raise ValueError("Only publicly listed professional contacts may be stored")
        with self._connect() as connection:
            company = connection.execute(
                "SELECT company_id FROM companies WHERE company_id=?", (company_id,)
            ).fetchone()
            if company is None:
                raise KeyError(f"Unknown company: {company_id}")
            cursor = connection.execute(
                """INSERT OR IGNORE INTO contacts(
                   company_id,full_name,role,source_url,publicly_listed,email
                   ) VALUES(?,?,?,?,?,?)""",
                (company_id, contact.full_name, contact.role, contact.source_url,
                 int(contact.publicly_listed), contact.email),
            )
            if cursor.rowcount:
                connection.execute(
                    """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                       VALUES(?,?,?,?,?)""",
                    (company_id, "public_contact_added", actor,
                     json.dumps({"full_name": contact.full_name, "role": contact.role,
                                 "source_url": contact.source_url, "email_supplied": bool(contact.email)}),
                     datetime.now(timezone.utc).isoformat()),
                )
            return bool(cursor.rowcount)

    def list_contacts(self, company_id: str) -> list[dict]:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT full_name,role,source_url,publicly_listed,email
                   FROM contacts
                   WHERE company_id=? AND publicly_listed=1
                   ORDER BY full_name,role""",
                (company_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def qualify_opportunity(self, company_id: str, pipeline: str, actor: str) -> dict:
        """Recalculate hard-gate status and informational score from pipeline-scoped evidence."""
        _reject_legacy_reviewer_mutation("qualify_opportunity")
        if not actor.strip():
            raise ValueError("An actor label is required")
        pipeline_value = Pipeline(pipeline)
        with self._connect() as connection:
            company = connection.execute(
                "SELECT company_id,website FROM companies WHERE company_id=?", (company_id,)
            ).fetchone()
            if company is None:
                raise KeyError(f"Unknown company: {company_id}")
            rows = connection.execute(
                """SELECT e.source_name,e.source_url,e.claim,e.excerpt,e.observed_at,e.confidence,
                          r.reviewer AS independent_reviewed_by,
                          r.reviewed_at AS independent_reviewed_at,
                          r.company_attribution_confirmed,r.claim_attribution_confirmed,
                          r.source_independence_confirmed
                   FROM evidence e
                   LEFT JOIN hft_independent_evidence_reviews r ON r.evidence_id=e.evidence_id
                   WHERE e.company_id=? AND e.pipeline=? ORDER BY e.evidence_id""",
                (company_id, pipeline_value.value),
            ).fetchall()
            evidence = [
                Evidence(
                    source_name=row["source_name"],
                    source_url=row["source_url"],
                    claim=row["claim"],
                    excerpt=row["excerpt"],
                    observed_at=datetime.fromisoformat(row["observed_at"]),
                    confidence=row["confidence"],
                )
                for row in rows
                if not (
                    pipeline_value == Pipeline.MARKET_MAKING_HFT
                    and row["claim"] in {
                        "company_exchange_account_control",
                        "verified_company_trading_activity",
                    }
                    and not (
                        row["independent_reviewed_by"] and row["independent_reviewed_at"]
                        and row["company_attribution_confirmed"] == 1
                        and row["claim_attribution_confirmed"] == 1
                        and row["source_independence_confirmed"] == 1
                    )
                )
            ]
            opportunity = Opportunity(pipeline=pipeline_value, evidence=evidence)
            qualify(opportunity)
            if pipeline_value == Pipeline.MARKET_MAKING_HFT:
                official = urlparse(company["website"])
                official_host = (official.hostname or "").lower().removeprefix("www.")
                independent_groups = {
                    "company_exchange_account_control": set(),
                    "verified_company_trading_activity": set(),
                }
                now_utc = datetime.now(timezone.utc)
                for row in rows:
                    claim = row["claim"]
                    if claim not in independent_groups or not row["independent_reviewed_by"]:
                        continue
                    source = urlparse(row["source_url"])
                    try:
                        standard_ports = source.port in (None, 443) and official.port in (None, 443)
                        observed = datetime.fromisoformat(row["observed_at"].replace("Z", "+00:00"))
                    except (ValueError, TypeError):
                        continue
                    if (not standard_ports or source.scheme != "https" or official.scheme != "https"
                            or not source.hostname or not official_host
                            or observed.tzinfo is None or observed.utcoffset() is None
                            or observed > now_utc + timedelta(minutes=5)
                            or now_utc - observed > timedelta(days=90)):
                        continue
                    host = source.hostname.lower().removeprefix("www.")
                    if (host == official_host or host.endswith("." + official_host)
                            or official_host.endswith("." + host)):
                        continue
                    independent_groups[claim].add(_source_group(host))
                account_groups = independent_groups["company_exchange_account_control"]
                activity_groups = independent_groups["verified_company_trading_activity"]
                if (not account_groups or not activity_groups
                        or not account_groups.isdisjoint(activity_groups)):
                    if opportunity.status != DecisionStatus.REJECTED:
                        opportunity.status = DecisionStatus.REVIEW_REQUIRED
                    opportunity.reasons.append(
                        "HFT qualification requires separately reviewed, fresh external evidence "
                        "for exchange-account control and company trading activity from distinct publishers"
                    )
            score_opportunity(opportunity)
            connection.execute(
                """INSERT INTO opportunities(company_id,pipeline,status,score,reasons_json)
                   VALUES(?,?,?,?,?)
                   ON CONFLICT(company_id,pipeline) DO UPDATE SET
                     status=excluded.status,score=excluded.score,reasons_json=excluded.reasons_json""",
                (company_id, pipeline_value.value, opportunity.status.value,
                 opportunity.score, json.dumps(opportunity.reasons)),
            )
            now = datetime.now(timezone.utc).isoformat()
            connection.execute(
                """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                   VALUES(?,?,?,?,?)""",
                (company_id, "pipeline_qualification_run", actor,
                 json.dumps({"pipeline": pipeline_value.value, "status": opportunity.status.value,
                             "score": opportunity.score, "evidence_count": len(evidence),
                             "reasons": opportunity.reasons}), now),
            )
            return {
                "company_id": company_id,
                "pipeline": pipeline_value.value,
                "status": opportunity.status.value,
                "score": opportunity.score,
                "evidence_count": len(evidence),
                "reasons": opportunity.reasons,
            }

    def save_company(self, company: Company, actor: str = "system") -> None:
        """Idempotently upsert a company's current records and append an audit event."""
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO companies(company_id,name,website,country,created_at)
                   VALUES(?,?,?,?,?)
                   ON CONFLICT(company_id) DO UPDATE SET
                     name=excluded.name, website=excluded.website, country=excluded.country""",
                (company.company_id, company.name, company.website, company.country, company.created_at.isoformat()),
            )
            opportunity_evidence_keys = {
                (item.source_url, item.claim, item.excerpt)
                for opportunity in company.opportunities
                for item in opportunity.evidence
            }
            for item in company.evidence:
                if (item.source_url, item.claim, item.excerpt) in opportunity_evidence_keys:
                    continue
                connection.execute(
                    """INSERT OR IGNORE INTO evidence(company_id,pipeline,source_name,source_url,claim,excerpt,observed_at,confidence)
                       VALUES(?,?,?,?,?,?,?,?)""",
                    (company.company_id, None, item.source_name, item.source_url, item.claim, item.excerpt,
                     item.observed_at.isoformat(), item.confidence),
                )
            for contact in company.contacts:
                connection.execute(
                    """INSERT OR IGNORE INTO contacts(company_id,full_name,role,source_url,publicly_listed,email)
                       VALUES(?,?,?,?,?,?)""",
                    (company.company_id, contact.full_name, contact.role, contact.source_url,
                     int(contact.publicly_listed), contact.email),
                )
            for opportunity in company.opportunities:
                connection.execute(
                    """INSERT INTO opportunities(company_id,pipeline,status,score,reasons_json)
                       VALUES(?,?,?,?,?)
                       ON CONFLICT(company_id,pipeline) DO UPDATE SET
                         status=excluded.status, score=excluded.score, reasons_json=excluded.reasons_json""",
                    (company.company_id, opportunity.pipeline.value, opportunity.status.value,
                     opportunity.score, json.dumps(opportunity.reasons)),
                )
                for item in opportunity.evidence:
                    connection.execute(
                        """INSERT OR IGNORE INTO evidence(
                           company_id,pipeline,source_name,source_url,claim,excerpt,observed_at,confidence
                           ) VALUES(?,?,?,?,?,?,?,?)""",
                        (company.company_id, opportunity.pipeline.value, item.source_name, item.source_url,
                         item.claim, item.excerpt, item.observed_at.isoformat(), item.confidence),
                    )
            connection.execute(
                """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                   VALUES(?,?,?,?,datetime('now'))""",
                (company.company_id, "company_saved", actor,
                 json.dumps({"evidence_count": len(company.evidence),
                             "contact_count": len(company.contacts),
                             "opportunity_count": len(company.opportunities)})),
            )

    def record_event(self, event: AuditEvent) -> None:
        with self._connect() as connection:
            connection.execute(
                """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                   VALUES(?,?,?,?,?)""",
                (event.entity_id, event.action, event.actor,
                 json.dumps(event.details, sort_keys=True), event.occurred_at.isoformat()),
            )

    def save_reviewed_commercial_metric(
        self, company_id: str, pipeline: str, metric_name: str, value: float,
        source_url: str, observed_at: str, method: str, reviewer: str,
    ) -> int:
        """Persist one explicit metric review tied to claim-specific reviewed evidence."""
        _reject_legacy_reviewer_mutation("save_reviewed_commercial_metric")
        selected_pipeline = Pipeline(pipeline).value
        if metric_name not in PIPELINE_DIMENSIONS[selected_pipeline]:
            raise ValueError(f"Unsupported commercial metric for {selected_pipeline}: {metric_name}")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 100:
            raise ValueError("Commercial metric value must be a number from 0 to 100")
        if not isinstance(method, str) or not method.strip():
            raise ValueError("A metric calculation method is required")
        if not isinstance(reviewer, str) or not reviewer.strip():
            raise ValueError("A reviewer identity is required")
        parsed = urlparse(source_url) if isinstance(source_url, str) else None
        try:
            standard_port = parsed.port in (None, 443) if parsed else False
        except ValueError:
            standard_port = False
        if (not parsed or parsed.scheme != "https" or not parsed.hostname
                or parsed.username or parsed.password or not standard_port):
            raise ValueError("Metric source URL must be credential-free standard-port HTTPS")
        try:
            observed = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError("Metric observation time must be ISO-8601") from exc
        if observed.tzinfo is None or observed.utcoffset() is None:
            raise ValueError("Metric observation time must include a timezone")
        now_dt = datetime.now(timezone.utc)
        if observed > now_dt + timedelta(minutes=5):
            raise ValueError("Metric observation time is materially in the future")
        now = now_dt.isoformat()
        required_claims = METRIC_EVIDENCE_CLAIMS[selected_pipeline][metric_name]
        with self._connect() as connection:
            company = connection.execute(
                "SELECT company_id FROM companies WHERE company_id=?", (company_id,)
            ).fetchone()
            if company is None:
                raise KeyError(f"Unknown company: {company_id}")
            placeholders = ",".join("?" for _ in required_claims)
            evidence = connection.execute(
                f"""SELECT 1 FROM evidence
                    WHERE company_id=? AND pipeline=? AND source_url=?
                      AND claim IN ({placeholders}) LIMIT 1""",
                (company_id, selected_pipeline, source_url, *sorted(required_claims)),
            ).fetchone()
            if evidence is None:
                expected = ", ".join(sorted(required_claims))
                raise ValueError(
                    f"Metric source must have reviewed evidence for claim(s): {expected}"
                )
            cursor = connection.execute(
                """INSERT OR IGNORE INTO reviewed_commercial_metrics(
                   company_id,pipeline,metric_name,value,source_url,observed_at,
                   method,reviewed_by,reviewed_at,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (company_id, selected_pipeline, metric_name, float(value), source_url,
                 observed.astimezone(timezone.utc).isoformat(), method.strip(),
                 reviewer.strip(), now, now),
            )
            if cursor.rowcount:
                metric_id = int(cursor.lastrowid)
                connection.execute(
                    """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                       VALUES(?,?,?,?,?)""",
                    (company_id, "reviewed_commercial_metric_saved", reviewer.strip(),
                     json.dumps({"metric_id": metric_id, "pipeline": selected_pipeline,
                                 "metric_name": metric_name, "value": float(value),
                                 "source_url": source_url, "observed_at": observed.isoformat()}), now),
                )
            else:
                row = connection.execute(
                    """SELECT metric_id FROM reviewed_commercial_metrics
                       WHERE company_id=? AND pipeline=? AND metric_name=?
                         AND source_url=? AND observed_at=?""",
                    (company_id, selected_pipeline, metric_name, source_url,
                     observed.astimezone(timezone.utc).isoformat()),
                ).fetchone()
                metric_id = int(row["metric_id"])
        return metric_id

    def list_reviewed_commercial_metrics(self, company_id: str, pipeline: str) -> dict:
        """Return the latest reviewed observation for each metric in one pipeline."""
        selected_pipeline = Pipeline(pipeline).value
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT metric_id,metric_name,value,source_url,observed_at,method,
                          reviewed_by,reviewed_at
                   FROM reviewed_commercial_metrics
                   WHERE company_id=? AND pipeline=?
                   ORDER BY observed_at DESC,metric_id DESC""",
                (company_id, selected_pipeline),
            ).fetchall()
        result = {}
        for row in rows:
            item = dict(row)
            name = item.pop("metric_name")
            if name not in result:
                result[name] = {
                    "value": item["value"],
                    "source_url": item["source_url"],
                    "observed_at": item["observed_at"],
                    "method": item["method"],
                    "reviewed_by": item["reviewed_by"],
                    "reviewed_at": item["reviewed_at"],
                    "metric_id": item["metric_id"],
                }
        return result

    def save_automated_decision(self, company_id: str, decision: dict, actor: str = "automation") -> int:
        """Persist an immutable decision snapshot and expose eligible leads in submissions."""
        if not actor.strip():
            raise ValueError("An actor label is required")
        pipeline = Pipeline(decision["pipeline"])
        status = decision["status"]
        if status not in {"QUALIFIED_HIGH", "QUALIFIED_MEDIUM", "MONITOR", "REJECTED", "EXCLUDE", "RETRY"}:
            raise ValueError(f"Unsupported automated decision status: {status}")
        eligible = decision.get("submission_eligible")
        if not isinstance(eligible, bool):
            raise ValueError("submission_eligible must be a boolean")
        if eligible != (status in {"QUALIFIED_HIGH", "QUALIFIED_MEDIUM"}):
            raise ValueError("Only qualified high/medium decisions may be submission eligible")
        if actor != ANALYST_PRINCIPAL or not verify_automated_decision_signature(decision):
            raise ValueError(
                "Persisted qualification decisions require a valid signature from "
                "the authenticated automated analyst service principal"
            )
        now = decision["evaluated_at"]
        legacy_status = (
            DecisionStatus.QUALIFIED.value if eligible else
            DecisionStatus.REJECTED.value if status == "REJECTED" else
            DecisionStatus.MONITOR.value if status == "MONITOR" else
            DecisionStatus.REVIEW_REQUIRED.value
        )
        with self._connect() as connection:
            company = connection.execute(
                "SELECT company_id FROM companies WHERE company_id=?", (company_id,)
            ).fetchone()
            if company is None:
                raise KeyError(f"Unknown company: {company_id}")
            previous = connection.execute(
                """SELECT decision_id,decision_json FROM qualification_decisions
                   WHERE company_id=? AND pipeline=?
                   ORDER BY decision_id DESC LIMIT 1""",
                (company_id, pipeline.value),
            ).fetchone()
            if previous is not None:
                previous_snapshot = json.loads(previous["decision_json"])
                current_snapshot = json.loads(json.dumps(decision, sort_keys=True))
                previous_snapshot.pop("evaluated_at", None)
                current_snapshot.pop("evaluated_at", None)
                # Signatures necessarily differ when evaluated_at changes; compare
                # the unsigned decision content for idempotent persistence.
                previous_attribution = previous_snapshot.get("analyst_attribution", {})
                current_attribution = current_snapshot.get("analyst_attribution", {})
                if isinstance(previous_attribution, dict):
                    previous_attribution.pop("signature", None)
                if isinstance(current_attribution, dict):
                    current_attribution.pop("signature", None)
                if previous_snapshot == current_snapshot:
                    return int(previous["decision_id"])
            cursor = connection.execute(
                """INSERT INTO qualification_decisions(
                   company_id,pipeline,status,submission_eligible,opportunity_score,
                   evidence_confidence,decision_json,evaluated_at)
                   VALUES(?,?,?,?,?,?,?,?)""",
                (company_id, pipeline.value, status, int(eligible),
                 decision["opportunity_score"], decision["evidence_confidence"],
                 json.dumps(decision, sort_keys=True), now),
            )
            connection.execute(
                """INSERT INTO opportunities(company_id,pipeline,status,score,reasons_json)
                   VALUES(?,?,?,?,?)
                   ON CONFLICT(company_id,pipeline) DO UPDATE SET
                     status=excluded.status,score=excluded.score,reasons_json=excluded.reasons_json""",
                (company_id, pipeline.value, legacy_status, decision["opportunity_score"],
                 json.dumps(list(decision.get("reasons", [])))),
            )
            connection.execute(
                """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                   VALUES(?,?,?,?,?)""",
                (company_id, "automated_qualification_decision", actor,
                 json.dumps({"pipeline": pipeline.value, "status": status,
                             "submission_eligible": eligible,
                             "opportunity_score": decision["opportunity_score"],
                             "evidence_confidence": decision["evidence_confidence"],
                             "decision_id": cursor.lastrowid}), now),
            )
            return int(cursor.lastrowid)

    def list_submissions(self, pipeline: str | None = None) -> list[dict]:
        """Return only companies whose most recent decision is submission-eligible."""
        query = """SELECT d.decision_id,d.company_id,c.name,c.website,d.pipeline,d.status,
                          d.opportunity_score,d.evidence_confidence,d.evaluated_at,d.decision_json
                   FROM qualification_decisions d
                   JOIN companies c ON c.company_id=d.company_id
                   WHERE d.decision_id=(
                         SELECT MAX(latest.decision_id) FROM qualification_decisions latest
                         WHERE latest.company_id=d.company_id AND latest.pipeline=d.pipeline
                     )
                     AND d.submission_eligible=1"""
        params: tuple = ()
        if pipeline is not None:
            query += " AND d.pipeline=?"
            params = (Pipeline(pipeline).value,)
        query += " ORDER BY d.opportunity_score DESC,d.evidence_confidence DESC"
        with self._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["decision"] = json.loads(item.pop("decision_json"))
            item["business_opportunities"] = build_business_opportunities(item["decision"])
            item["service_recommendations"] = match_services_to_qualified_decision(
                item["decision"], load_service_catalogue(),
            )
            item["contacts"] = self.list_contacts(item["company_id"])
            item["decision_maker_count"] = len(item["contacts"])
            if item["contacts"]:
                contact_refs = [
                    {
                        "full_name": contact["full_name"],
                        "role": contact["role"],
                        "source_url": contact["source_url"],
                        "email": contact.get("email"),
                    }
                    for contact in item["contacts"]
                ]
                for recommendation in item["service_recommendations"]:
                    recommendation["pitch_brief"]["decision_maker"] = {
                        "status": "SOURCE_ATTRIBUTED_PUBLIC_CONTACTS_AVAILABLE",
                        "contacts": rank_service_contacts(recommendation["service_id"], contact_refs, recommendation.get("opportunity_type")),
                        "selection_guidance": (
                            "Select the contact whose explicitly published role best matches "
                            "the service conversation. The title is not proof of buying authority."
                        ),
                    }
            result.append(item)
        return result

    def list_service_prospect_candidates(
        self, pipeline: str | None = None, *, diagnostics: dict | None = None,
    ) -> list[dict]:
        """Return identity-verified prospects whose reviewed evidence matches a sellable service.

        This queue is deliberately separate from qualified submissions: it can
        surface a token/project liquidity need or a payment-integration buyer
        without asserting the company itself already operates HFT or crypto
        payment infrastructure.
        """
        selected = [Pipeline(pipeline)] if pipeline else list(Pipeline)
        catalogue = load_service_catalogue()
        prospects = []
        if diagnostics is not None:
            diagnostics.update({"pipeline_evaluations_attempted": 0, "identity_unverified": 0, "no_service_match": 0, "processing_errors": []})
        for company in self.list_companies():
            for selected_pipeline in selected:
                pipeline_value = selected_pipeline.value
                if diagnostics is not None:
                    diagnostics["pipeline_evaluations_attempted"] += 1
                try:
                    reviewed_metrics = self.list_reviewed_commercial_metrics(
                        company["company_id"], pipeline_value,
                    )
                    base_payload = build_reviewed_evidence_payload(
                        self, company["company_id"], pipeline_value, reviewed_metrics,
                    )
                    automated_metrics = build_automated_commercial_metrics(
                        pipeline_value, base_payload.get("evidence", []),
                    )
                    combined_metrics = {**automated_metrics, **reviewed_metrics}
                    payload = (
                        build_reviewed_evidence_payload(
                            self, company["company_id"], pipeline_value, combined_metrics,
                        )
                        if combined_metrics != reviewed_metrics else base_payload
                    )
                    if payload.get("identity_status") != "VERIFIED":
                        if diagnostics is not None:
                            diagnostics["identity_unverified"] += 1
                        continue
                    score_breakdown = {
                        name: float(record["value"])
                        for name, record in payload.get("commercial_metrics", {}).items()
                        if isinstance(record, dict)
                        and isinstance(record.get("value"), (int, float))
                        and not isinstance(record.get("value"), bool)
                    }
                    source_evidence = payload.get("evidence", [])
                    liquidity_buyer_claims = {
                        "buying_signals", "market_quality_need",
                        "market_making_or_hft_activity", "market_making_activity",
                        "hft_activity",
                    }
                    payment_buyer_claims = {"crypto_payment_integration_intent"}
                    excluded_liquidity_dispositions = {
                        "partner_channel", "internal_build", "provider_activity",
                    }
                    evidence_dispositions = [
                        {
                            "claim": item.get("claim"),
                            "source_url": item.get("source_url"),
                            "source_name": item.get("source_name"),
                            "excerpt": item.get("excerpt"),
                            "observed_at": item.get("observed_at"),
                            "source_reliability": item.get("source_reliability"),
                            "disposition": (
                                classify_liquidity_opportunity_signal(item.get("excerpt", ""))
                                if item.get("claim") in liquidity_buyer_claims
                                else classify_crypto_payment_opportunity_signal(item.get("excerpt", ""))
                                if item.get("claim") in payment_buyer_claims
                                else "unclassified"
                            ),
                        }
                        for item in source_evidence if isinstance(item, dict)
                    ]
                    buyer_evidence = [
                        item for item in source_evidence
                        if (
                            item.get("claim") not in liquidity_buyer_claims
                            or classify_liquidity_opportunity_signal(item.get("excerpt", ""))
                            not in excluded_liquidity_dispositions
                        )
                        and not (
                            item.get("claim") in payment_buyer_claims
                            and classify_crypto_payment_opportunity_signal(item.get("excerpt", ""))
                            == "provider_activity"
                        )
                    ]
                    # Keep rejected liquidity evidence fully inspectable. It is
                    # excluded from paid-buyer matching, never erased from audit.
                    excluded_evidence = [
                        item for item in source_evidence
                        if (
                            item.get("claim") in liquidity_buyer_claims
                            and classify_liquidity_opportunity_signal(item.get("excerpt", ""))
                            in excluded_liquidity_dispositions
                        )
                        or (
                            item.get("claim") in payment_buyer_claims
                            and classify_crypto_payment_opportunity_signal(item.get("excerpt", ""))
                            == "provider_activity"
                        )
                    ]
                    matches = match_services_to_prospect_evidence(
                        pipeline_value, buyer_evidence,
                        score_breakdown, catalogue,
                    )
                    if not matches:
                        if diagnostics is not None:
                            diagnostics["no_service_match"] += 1
                        continue
                    contacts = self.list_contacts(company["company_id"])
                    pending_contact_candidates = [
                        item for item in self.list_public_contact_candidates(company["company_id"])
                        if item.get("review_status") == "UNREVIEWED"
                        and item.get("qualification_effect") == "NONE"
                    ]
                    contact_refs = [
                        {
                            "full_name": contact["full_name"],
                            "role": contact["role"],
                            "source_url": contact["source_url"],
                            "email": contact.get("email"),
                        }
                        for contact in contacts
                    ]
                    for recommendation in matches:
                        if contact_refs:
                            recommendation["pitch_brief"]["decision_maker"] = {
                                "status": "SOURCE_ATTRIBUTED_PUBLIC_CONTACTS_AVAILABLE",
                                "contacts": rank_service_contacts(recommendation["service_id"], contact_refs, recommendation.get("opportunity_type")),
                                "selection_guidance": (
                                    "Select a contact whose published role matches this service. "
                                    "A title alone does not establish buying authority."
                                ),
                            }
                    evidence = buyer_evidence
                    # Emit one durable opportunity per service, not one blended
                    # company score. The company remains deduplicated by company_id.
                    for recommendation in matches:
                        relevant_claims = set(recommendation.get("matched_claims", []))
                        relevant_evidence = [
                            item for item in evidence
                            if item.get("claim") in relevant_claims
                            and isinstance(item.get("source_reliability"), (int, float))
                            and not isinstance(item.get("source_reliability"), bool)
                        ]
                        confidence = (
                            round(sum(item["source_reliability"] for item in relevant_evidence)
                                  / len(relevant_evidence) * 100, 2)
                            if relevant_evidence else 0.0
                        )
                        service_contacts = rank_service_contacts(
                            recommendation["service_id"], contact_refs,
                            recommendation.get("opportunity_type"),
                        )
                        pending_candidates = rank_service_contacts(
                            recommendation["service_id"], [
                                {
                                    "candidate_id": item["candidate_id"],
                                    "full_name": item["full_name"],
                                    "role": item["role"],
                                    "source_url": item["source_url"],
                                    "review_status": item["review_status"],
                                    "qualification_effect": item["qualification_effect"],
                                }
                                for item in pending_contact_candidates
                            ],
                            recommendation.get("opportunity_type"),
                        )
                        recommendation["pitch_brief"]["decision_maker"] = {
                            "status": "SOURCE_ATTRIBUTED_PUBLIC_CONTACTS_AVAILABLE" if service_contacts
                            else "PUBLIC_CONTACT_CANDIDATES_AWAITING_REVIEW" if pending_candidates
                            else "DECISION_MAKER_RESEARCH_REQUIRED",
                            "contacts": service_contacts,
                            "unreviewed_candidates": pending_candidates,
                            "selection_guidance": (
                                "Prioritise a published role aligned to this service. "
                                "Review unreviewed candidates through the authenticated reviewer API. "
                                "A title alone does not establish buying authority."
                            ),
                        }
                        opportunity_id = hashlib.sha256(
                            f"{company['company_id']}:{recommendation['service_id']}:{recommendation['opportunity_type']}".encode("utf-8")
                        ).hexdigest()
                        prospects.append({
                            "opportunity_id": opportunity_id,
                            "company_id": company["company_id"],
                            "name": company["name"],
                            "website": company["website"],
                            "country": company.get("country"),
                            "pipeline": pipeline_value,
                            "service_id": recommendation["service_id"],
                            "opportunity_type": recommendation["opportunity_type"],
                            "service_name": recommendation["service_name"],
                            "status": "SERVICE_PROSPECT_CANDIDATE_REQUIRES_ANALYST_REVIEW",
                            "submission_eligible": False,
                            "outreach_authorized": False,
                            "opportunity_score": recommendation.get("service_fit_score"),
                            "service_fit_score": recommendation.get("service_fit_score"),
                            "service_fit_score_method": recommendation.get("service_fit_score_method"),
                            "evidence_confidence": confidence,
                            "reviewed_evidence_count": len(relevant_evidence),
                            # Preserve the exact reviewed evidence supporting this
                            # service match so downstream reports remain auditable.
                            "evidence": relevant_evidence,
                            # Retain excluded/stale and unavailable research context so
                            # reviewers can see what was considered but not used.
                            "stale_evidence": payload.get("stale_evidence", []),
                            "stale_metrics": payload.get("stale_metrics", []),
                            "unavailable_sources": payload.get("unavailable_sources", []),
                            "score_breakdown": score_breakdown,
                            "matched_metrics": recommendation["matched_metrics"],
                            "service_recommendation": {
                                **recommendation,
                                "evidence_dispositions": evidence_dispositions,
                            },
                            "service_recommendations": [{
                                **recommendation,
                                "evidence_dispositions": evidence_dispositions,
                            }],
                            "evidence_dispositions": evidence_dispositions,
                            "excluded_evidence": excluded_evidence,
                            "contacts": service_contacts,
                            "decision_maker_count": len(service_contacts),
                            "decision_maker_candidate_count": len(pending_candidates),
                            "decision_maker_candidates": pending_candidates,
                            "contact_research_status": "VERIFIED_PUBLIC_CONTACTS_AVAILABLE" if service_contacts
                            else "PUBLIC_CONTACT_CANDIDATES_AWAITING_REVIEW" if pending_candidates
                            else "DECISION_MAKER_RESEARCH_REQUIRED",
                            "contact_research_next_step": (
                                "Review unreviewed public candidates through the authenticated reviewer API; do not use them for outreach before approval."
                                if pending_candidates else
                                f"python -m bd_master research {company['company_id']} discover-links "
                                "then inspect one official team/leadership URL with research people-fetch --persist."
                                if not service_contacts else
                                "Review the source-attributed public contact and confirm current role before outreach approval."
                            ),
                            "next_action": (
                                "Review this service opportunity, confirm timing and buyer role, "
                                "then approve it through the protected business-development workflow."
                            ),
                        })
                except (KeyError, ValueError, TypeError, sqlite3.Error) as exc:
                    # Keep the batch moving, but disclose every skipped evaluation.
                    if diagnostics is not None:
                        diagnostics["processing_errors"].append({"company_id": str(company.get("company_id", "UNKNOWN"))[:128], "pipeline": pipeline_value, "error_type": type(exc).__name__})
                    continue
        prospects.sort(
            key=lambda item: (
                item.get("service_fit_score") or 0,
                item["evidence_confidence"],
                item["service_recommendation"].get("matched_metrics", {}).get("buying_signals", {}).get("value", 0),
                item["name"].casefold(),
            ),
            reverse=True,
        )
        return prospects

    def save_service_prospect_opportunities(self, prospects: list[dict]) -> int:
        """Persist current service-specific prospect opportunities without enabling outreach."""
        if not isinstance(prospects, list):
            raise ValueError("Service prospect records must be a list")
        now = datetime.now(timezone.utc).isoformat()
        allowed = {
            "hft-market-making": (Pipeline.MARKET_MAKING_HFT.value, {"market_making", "hft"}),
            "cex-dex-liquidity-management": (Pipeline.MARKET_MAKING_HFT.value, {"cex_dex_liquidity"}),
            "crypto-payment-infrastructure": (Pipeline.CRYPTO_PAYMENTS.value, {"crypto_payments_integration"}),
        }
        prepared = []
        seen = set()
        for item in prospects:
            if not isinstance(item, dict):
                raise ValueError("Each service prospect must be an object")
            company_id = item.get("company_id")
            service_id = item.get("service_id")
            pipeline = item.get("pipeline")
            opportunity_type = item.get("opportunity_type")
            opportunity_id = item.get("opportunity_id")
            if (not isinstance(company_id, str) or not company_id.strip()
                    or service_id not in allowed
                    or pipeline != allowed[service_id][0]
                    or opportunity_type not in allowed[service_id][1]
                    or not isinstance(opportunity_id, str)
                    or opportunity_id != hashlib.sha256(
                        f"{company_id}:{service_id}:{opportunity_type}".encode("utf-8")
                    ).hexdigest()):
                raise ValueError("Service prospect identity, service, opportunity type, or pipeline is invalid")
            if opportunity_id in seen:
                raise ValueError("Duplicate service opportunity in prospect batch")
            seen.add(opportunity_id)
            if item.get("outreach_authorized") is not False or item.get("submission_eligible") is not False:
                raise ValueError("Prospect discovery cannot authorize outreach or submission")
            confidence = item.get("evidence_confidence")
            evidence_count = item.get("reviewed_evidence_count")
            if (isinstance(confidence, bool) or not isinstance(confidence, (int, float))
                    or not 0 <= confidence <= 100
                    or isinstance(evidence_count, bool) or not isinstance(evidence_count, int)
                    or evidence_count < 0):
                raise ValueError("Service prospect confidence or evidence count is invalid")
            research_context = {}
            for field in ("stale_evidence", "stale_metrics", "unavailable_sources"):
                records = item.get(field, [])
                if not isinstance(records, list) or len(records) > 500:
                    raise ValueError(f"Service prospect {field} must be a bounded list")
                if any(not isinstance(record, dict) for record in records):
                    raise ValueError(f"Service prospect {field} entries must be objects")
                research_context[field] = records
            recommendation_payload = item.get("service_recommendation", {})
            if not isinstance(recommendation_payload, dict):
                raise ValueError("Service prospect recommendation must be an object")
            excluded_evidence = item.get("excluded_evidence", [])
            if not isinstance(excluded_evidence, list) or len(excluded_evidence) > 500:
                raise ValueError("Service prospect excluded_evidence must be a bounded list")
            if any(not isinstance(record, dict) for record in excluded_evidence):
                raise ValueError("Service prospect excluded_evidence entries must be objects")
            recommendation_payload = {
                **recommendation_payload,
                "research_context": research_context,
                "excluded_evidence": excluded_evidence,
            }
            payloads = [
                json.dumps(item.get("score_breakdown", {}), sort_keys=True,
                           separators=(",", ":"), ensure_ascii=False, allow_nan=False),
                json.dumps(recommendation_payload, sort_keys=True,
                           separators=(",", ":"), ensure_ascii=False, allow_nan=False),
                json.dumps(item.get("contacts", []), sort_keys=True,
                           separators=(",", ":"), ensure_ascii=False, allow_nan=False),
            ]
            prepared.append((
                opportunity_id, company_id, pipeline, service_id, opportunity_type,
                "SERVICE_PROSPECT_CANDIDATE_REQUIRES_ANALYST_REVIEW",
                float(confidence), evidence_count, *payloads, now, now,
            ))
        saved = 0
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            for record in prepared:
                opportunity_id, company_id, pipeline, service_id, opportunity_type = record[:5]
                if connection.execute(
                    "SELECT 1 FROM companies WHERE company_id=?", (company_id,),
                ).fetchone() is None:
                    raise KeyError(f"Unknown service prospect company: {company_id}")
                existing = connection.execute(
                    """SELECT first_seen_at,status,evidence_confidence,reviewed_evidence_count,
                              score_breakdown_json,recommendation_json,contacts_json
                       FROM service_prospect_opportunities WHERE opportunity_id=?""",
                    (opportunity_id,),
                ).fetchone()
                connection.execute(
                    """INSERT INTO service_prospect_opportunities(
                           opportunity_id,company_id,pipeline,service_id,opportunity_type,status,
                           evidence_confidence,reviewed_evidence_count,score_breakdown_json,
                           recommendation_json,contacts_json,first_seen_at,last_seen_at
                       ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(opportunity_id) DO UPDATE SET
                           status=excluded.status,
                           evidence_confidence=excluded.evidence_confidence,
                           reviewed_evidence_count=excluded.reviewed_evidence_count,
                           score_breakdown_json=excluded.score_breakdown_json,
                           recommendation_json=excluded.recommendation_json,
                           contacts_json=excluded.contacts_json,
                           last_seen_at=excluded.last_seen_at""",
                    (*record[:11], existing["first_seen_at"] if existing else now, now),
                )
                new_snapshot = tuple(record[5:11])
                old_snapshot = (
                    tuple(existing[key] for key in (
                        "status", "evidence_confidence", "reviewed_evidence_count",
                        "score_breakdown_json", "recommendation_json", "contacts_json",
                    )) if existing else None
                )
                if existing is None or old_snapshot != new_snapshot:
                    old_digest = (
                        hashlib.sha256(json.dumps(old_snapshot, sort_keys=True, default=str).encode("utf-8")).hexdigest()
                        if old_snapshot is not None else None
                    )
                    new_digest = hashlib.sha256(
                        json.dumps(new_snapshot, sort_keys=True, default=str).encode("utf-8")
                    ).hexdigest()
                    connection.execute(
                        """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                           VALUES(?,?,?,?,?)""",
                        (
                            opportunity_id,
                            "service_prospect_opportunity_discovered" if existing is None
                            else "service_prospect_opportunity_refreshed",
                            "prospect_discovery",
                            json.dumps({
                                "company_id": company_id,
                                "pipeline": pipeline,
                                "service_id": service_id,
                                "opportunity_type": opportunity_type,
                                "previous_snapshot_sha256": old_digest,
                                "current_snapshot_sha256": new_digest,
                                "outreach_authorized": False,
                            }, sort_keys=True, separators=(",", ":")),
                            now,
                        ),
                    )
                saved += 1
        return saved

    def save_research_page_observations(
        self, company_id: str, pages: list[dict], actor: str = "research_automation"
    ) -> int:
        """Persist fetched first-party pages as unreviewed, non-qualifying observations."""
        if not actor.strip():
            raise ValueError("An actor label is required")
        allowed_purposes = {"issuer_asset_registry", "reserve_transparency", "redemption"}
        prepared = []
        for page in pages:
            if not isinstance(page, dict):
                raise ValueError("Each research page must be an object")
            if page.get("review_status") != "UNREVIEWED":
                raise ValueError("Research page observations must remain UNREVIEWED")
            if page.get("qualification_effect") != "NONE_REQUIRES_HUMAN_EVIDENCE_CAPTURE":
                raise ValueError("Research page observations cannot have a qualification effect")
            purpose = page.get("purpose")
            if purpose not in allowed_purposes:
                raise ValueError("Unsupported first-party research page purpose")
            source_url = page.get("source_url")
            parsed = urlparse(source_url) if isinstance(source_url, str) else None
            if (not parsed or parsed.scheme != "https" or not parsed.hostname
                    or parsed.username or parsed.password or parsed.port not in (None, 443)):
                raise ValueError("Research page source must be a credential-free standard-port HTTPS URL")
            title, text, retrieved = page.get("page_title"), page.get("text"), page.get("retrieved_at")
            if not isinstance(title, str) or not title.strip():
                raise ValueError("Research page title is required")
            if not isinstance(text, str) or not text.strip() or len(text) > 20000:
                raise ValueError("Research page text must contain 1–20,000 characters")
            if not isinstance(retrieved, str):
                raise ValueError("Research page retrieval timestamp is required")
            try:
                parsed_time = datetime.fromisoformat(retrieved.replace("Z", "+00:00"))
            except ValueError as exc:
                raise ValueError("Research page retrieval timestamp must be ISO-8601") from exc
            if parsed_time.tzinfo is None or parsed_time.utcoffset() is None:
                raise ValueError("Research page retrieval timestamp must include a timezone")
            prepared.append((purpose, source_url, title.strip(), text, parsed_time.isoformat(), page))

        inserted = 0
        with self._connect() as connection:
            if connection.execute(
                "SELECT 1 FROM companies WHERE company_id=?", (company_id,)
            ).fetchone() is None:
                raise KeyError(f"Unknown company: {company_id}")
            for purpose, source_url, title, text, retrieved, page in prepared:
                cursor = connection.execute(
                    """INSERT OR IGNORE INTO research_page_observations(
                       company_id,purpose,source_url,page_title,page_text,retrieved_at,
                       review_status,qualification_effect,observation_json
                       ) VALUES(?,?,?,?,?,?,'UNREVIEWED','NONE',?)""",
                    (company_id, purpose, source_url, title, text, retrieved,
                     json.dumps(page, sort_keys=True)),
                )
                if cursor.rowcount:
                    inserted += 1
                    connection.execute(
                        """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                           VALUES(?,?,?,?,?)""",
                        (company_id, "first_party_research_page_saved", actor,
                         json.dumps({"purpose": purpose, "source_url": source_url,
                                     "review_status": "UNREVIEWED",
                                     "qualification_effect": "NONE"}),
                         datetime.now(timezone.utc).isoformat()),
                    )
        return inserted

    def list_research_page_observations(
        self, company_id: str, purpose: str | None = None
    ) -> list[dict]:
        """List stored first-party observations; these are not qualification evidence."""
        query = """SELECT observation_id,company_id,purpose,source_url,page_title,page_text,
                          retrieved_at,review_status,qualification_effect,observation_json
                   FROM research_page_observations WHERE company_id=?"""
        params: list[str] = [company_id]
        if purpose is not None:
            if purpose not in {"issuer_asset_registry", "reserve_transparency", "redemption"}:
                raise ValueError("Unsupported first-party research page purpose")
            query += " AND purpose=?"
            params.append(purpose)
        query += " ORDER BY retrieved_at DESC,observation_id"
        with self._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["observation"] = json.loads(item.pop("observation_json"))
            result.append(item)
        return result

    def get_research_page_observation(self, company_id: str, observation_id: int) -> dict:
        """Retrieve one stored first-party page observation scoped to its company."""
        with self._connect() as connection:
            row = connection.execute(
                """SELECT observation_id,company_id,purpose,source_url,page_title,page_text,
                          retrieved_at,review_status,qualification_effect,observation_json
                   FROM research_page_observations
                   WHERE company_id=? AND observation_id=?""",
                (company_id, observation_id),
            ).fetchone()
        if row is None:
            raise KeyError(f"Unknown research page observation {observation_id} for company {company_id}")
        item = dict(row)
        item["observation"] = json.loads(item.pop("observation_json"))
        return item

    def get_company(self, company_id: str) -> dict:
        """Return the canonical company identity needed to scope first-party research."""
        with self._connect() as connection:
            row = connection.execute(
                "SELECT company_id,name,website,country,created_at FROM companies WHERE company_id=?",
                (company_id,),
            ).fetchone()
        if row is None:
            raise KeyError(f"Unknown company: {company_id}")
        return dict(row)

    def list_companies(self) -> list[dict]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT company_id,name,website,country,created_at FROM companies ORDER BY name"
            ).fetchall()
        return [dict(row) for row in rows]


    def save_market_observations(self, observations, *, freshness_window_seconds: int = 900) -> list[int]:
        """Persist provider-attributed chain/DEX/CEX observations without qualification side effects.

        Providers and networks must already exist in the registry. Rows are append-only
        evidence snapshots; callers can preserve multiple providers and repeated samples.
        """
        from math import isfinite
        from bd_master.research.market_data import MarketObservation

        if isinstance(freshness_window_seconds, bool) or not isinstance(freshness_window_seconds, int) or freshness_window_seconds < 1:
            raise ValueError("freshness_window_seconds must be a positive integer")
        if not isinstance(observations, (list, tuple)) or not observations:
            raise ValueError("at least one market observation is required")
        now = datetime.now(timezone.utc)
        prepared = []
        for item in observations:
            if not isinstance(item, MarketObservation):
                raise ValueError("all rows must be MarketObservation instances")
            source = urlparse(item.source_url)
            try:
                valid_url = (source.scheme == "https" and bool(source.hostname)
                             and not source.username and not source.password
                             and source.port in (None, 443))
            except ValueError:
                valid_url = False
            if not valid_url:
                raise ValueError("market observation source must be a credential-free HTTPS URL")
            try:
                retrieved = datetime.fromisoformat(item.retrieved_at.replace("Z", "+00:00"))
                if retrieved.tzinfo is None or retrieved.utcoffset() is None:
                    raise ValueError
                retrieved = retrieved.astimezone(timezone.utc)
            except (AttributeError, TypeError, ValueError) as exc:
                raise ValueError("market observation timestamp must include a timezone") from exc
            if retrieved > now + timedelta(minutes=5):
                raise ValueError("market observation timestamp is unexpectedly in the future")
            freshness = "FRESH" if now - retrieved <= timedelta(seconds=freshness_window_seconds) else "STALE"
            period_stamps = []
            for period_value in (item.period_start, item.period_end):
                if period_value is not None:
                    if not isinstance(period_value, str):
                        raise ValueError("market observation period must be an ISO-8601 string")
                    try:
                        period_stamp = datetime.fromisoformat(period_value.replace("Z", "+00:00"))
                    except ValueError as exc:
                        raise ValueError("market observation period must be ISO-8601") from exc
                    if period_stamp.tzinfo is None or period_stamp.utcoffset() is None:
                        raise ValueError("market observation period must include a timezone")
                    period_stamps.append(period_stamp)
            if len(period_stamps) == 2 and period_stamps[0] > period_stamps[1]:
                raise ValueError("market observation period_start must not be after period_end")
            if item.value is not None and not isfinite(float(item.value)):
                raise ValueError("market observation value must be finite")
            prepared.append((item, retrieved.isoformat(), freshness))
        ids = []
        with self._connect() as connection:
            for item, retrieved_at, freshness in prepared:
                cursor = connection.execute(
                    """INSERT INTO market_observations(
                       network_id,asset_identifier,venue_id,metric_name,metric_value,unit,
                       period_start,period_end,provider_id,source_url,retrieved_at,
                       freshness_status,verification_status,methodology,raw_payload_json
                       ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (item.network_id,item.asset_identifier,item.venue_id,item.metric_name,
                     None if item.value is None else str(item.value),item.unit,
                     item.period_start,item.period_end,item.provider_id,item.source_url,
                     retrieved_at,freshness,item.verification_status,item.methodology,"{}"),
                )
                ids.append(int(cursor.lastrowid))
        return ids

    def list_market_observations(self, *, network_id: str | None = None,
                                 asset_identifier: str | None = None,
                                 metric_name: str | None = None,
                                 limit: int = 500) -> list[dict]:
        """Read persisted market evidence with optional exact identity filters."""
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 5000:
            raise ValueError("limit must be between 1 and 5000")
        clauses, params = [], []
        for column, value in (("network_id",network_id),
                              ("asset_identifier",asset_identifier),
                              ("metric_name",metric_name)):
            if value is not None:
                if not isinstance(value, str) or not value.strip():
                    raise ValueError(f"{column} filter must be non-empty text")
                clauses.append(f"{column}=?")
                params.append(value)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT observation_id,network_id,asset_identifier,venue_id,metric_name,metric_value,unit,period_start,period_end,provider_id,source_url,retrieved_at,freshness_status,verification_status,methodology FROM market_observations"
                + where + " ORDER BY retrieved_at DESC,observation_id DESC LIMIT ?",
                (*params,limit),
            ).fetchall()
        return [dict(row) for row in rows]

    def save_hft_market_observation(self, company_id: str, observation: dict,
                                    actor: str = "market_data_research") -> int:
        """Persist raw market context only when its attribution matches reviewed evidence."""
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("An actor label is required")
        if (not isinstance(observation, dict)
                or observation.get("record_type") != "ATTRIBUTED_EXCHANGE_MARKET_OBSERVATION"
                or observation.get("company_id") != company_id
                or observation.get("pipeline") != Pipeline.MARKET_MAKING_HFT.value
                or observation.get("review_status") != "UNREVIEWED"
                or observation.get("qualification_usable") is not False
                or observation.get("qualification_effect") != "NONE"):
            raise ValueError("A non-qualifying attributed exchange observation is required")
        symbol = observation.get("symbol")
        attribution = observation.get("symbol_attribution")
        snapshot = observation.get("market_snapshot")
        if (not isinstance(symbol, str) or re.fullmatch(r"[A-Z0-9]{5,20}", symbol) is None
                or not isinstance(attribution, dict)
                or not isinstance(snapshot, dict)
                or snapshot.get("symbol") != symbol):
            raise ValueError("Exact exchange symbol and matching market snapshot are required")
        if (attribution.get("claim") != "company_exchange_symbol_attribution"
                or attribution.get("status") != "FRESH_REVIEWED_OFFICIAL_DOMAIN_ATTRIBUTION"
                or attribution.get("qualification_usable") is not False):
            raise ValueError("Reviewed official-domain symbol attribution is required")
        source_url = attribution.get("source_url")
        parsed = urlparse(source_url) if isinstance(source_url, str) else None
        try:
            valid_source = bool(
                parsed and parsed.scheme == "https" and parsed.hostname
                and not parsed.username and not parsed.password
                and parsed.port in (None, 443)
            )
        except ValueError:
            valid_source = False
        if not valid_source:
            raise ValueError("Attribution source must be a standard-port HTTPS URL")
        observed_at = snapshot.get("observed_at")
        try:
            observed = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError("Market observation timestamp must be ISO-8601") from exc
        if observed.tzinfo is None or observed.utcoffset() is None:
            raise ValueError("Market observation timestamp must include a timezone")

        attribution_time = attribution.get("observed_at")
        try:
            attribution_observed = datetime.fromisoformat(attribution_time.replace("Z", "+00:00"))
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError("Symbol attribution timestamp must be ISO-8601") from exc
        now_dt = datetime.now(timezone.utc)
        if (attribution_observed.tzinfo is None or attribution_observed.utcoffset() is None
                or attribution_observed > now_dt + timedelta(minutes=5)
                or now_dt - attribution_observed > timedelta(days=90)):
            raise ValueError("Symbol attribution evidence must be fresh and timezone-aware")

        with self._connect() as connection:
            company = connection.execute(
                "SELECT company_id,name,website FROM companies WHERE company_id=?", (company_id,)
            ).fetchone()
            if company is None:
                raise KeyError(f"Unknown company: {company_id}")
            official = urlparse(company["website"])
            source_host = parsed.hostname.lower().removeprefix("www.")
            official_host = (official.hostname or "").lower().removeprefix("www.")
            try:
                valid_official_domain = (
                    official.scheme == "https" and official.port in (None, 443)
                    and (source_host == official_host or source_host.endswith("." + official_host))
                )
            except ValueError:
                valid_official_domain = False
            if (not valid_official_domain
                    or observation.get("company_name") != company["name"]):
                raise ValueError("Attribution must match the recorded company identity and official domain")

            evidence = connection.execute(
                """SELECT source_url,claim,excerpt,observed_at FROM evidence
                   WHERE company_id=? AND pipeline=? AND claim=?
                   ORDER BY evidence_id DESC""",
                (company_id, Pipeline.MARKET_MAKING_HFT.value,
                 "company_exchange_symbol_attribution"),
            ).fetchall()
            matching = False
            for row in evidence:
                try:
                    evidence_time = datetime.fromisoformat(row["observed_at"].replace("Z", "+00:00"))
                except (AttributeError, TypeError, ValueError):
                    continue
                if (row["source_url"] != source_url
                        or row["excerpt"] != attribution.get("excerpt")
                        or row["observed_at"] != attribution_time
                        or evidence_time.tzinfo is None or evidence_time.utcoffset() is None
                        or evidence_time > now_dt + timedelta(minutes=5)
                        or now_dt - evidence_time > timedelta(days=90)):
                    continue
                declaration = re.search(
                    r"\bBinance\s+(?:spot\s+)?(?:trading\s+)?symbol\s*(?:is|:)\s*"
                    + re.escape(symbol) + r"\b",
                    row["excerpt"], re.IGNORECASE,
                )
                if declaration:
                    matching = True
                    break
            if not matching:
                raise ValueError("Attribution does not match fresh, reviewed company symbol evidence")

            now = now_dt.isoformat()
            cursor = connection.execute(
                """INSERT OR IGNORE INTO hft_market_observations(
                   company_id,symbol,attribution_source_url,observed_at,snapshot_json,
                   review_status,qualification_usable,created_at
                   ) VALUES(?,?,?,?,?,'UNREVIEWED',0,?)""",
                (company_id, symbol, source_url, observed.isoformat(),
                 json.dumps(observation, sort_keys=True), now),
            )
            if cursor.rowcount:
                observation_id = int(cursor.lastrowid)
                connection.execute(
                    """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                       VALUES(?,?,?,?,?)""",
                    (company_id, "hft_market_observation_saved", actor,
                     json.dumps({"observation_id": observation_id, "symbol": symbol,
                                 "source_url": source_url, "qualification_usable": False}), now),
                )
            else:
                row = connection.execute(
                    """SELECT observation_id FROM hft_market_observations
                       WHERE company_id=? AND symbol=? AND observed_at=?""",
                    (company_id, symbol, observed.isoformat()),
                ).fetchone()
                observation_id = int(row["observation_id"])
        return observation_id

    def list_hft_market_observations(self, company_id: str) -> list[dict]:
        """List raw, unreviewed market observations for a company."""
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT observation_id,symbol,attribution_source_url,observed_at,
                          snapshot_json,review_status,qualification_usable,created_at
                   FROM hft_market_observations WHERE company_id=?
                   ORDER BY observed_at DESC,observation_id DESC""",
                (company_id,),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["snapshot"] = json.loads(item.pop("snapshot_json"))
            result.append(item)
        return result

    def save_hft_activity_assessment(self, company_id: str, assessment: dict, actor: str = "research_automation") -> int:
        """Persist an immutable, unreviewed HFT language assessment outside qualification evidence."""
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("An actor label is required")
        if not isinstance(assessment, dict) or assessment.get("record_type") != "FIRST_PARTY_HFT_ACTIVITY_CANDIDATE":
            raise ValueError("A first-party HFT activity candidate assessment is required")
        if assessment.get("review_status") != "UNREVIEWED" or assessment.get("qualification_usable") is not False:
            raise ValueError("HFT activity assessments must remain UNREVIEWED and non-qualifying")
        source_url = assessment.get("source_url")
        parsed = urlparse(source_url) if isinstance(source_url, str) else None
        if (not parsed or parsed.scheme != "https" or not parsed.hostname or parsed.username
                or parsed.password or parsed.port not in (None, 443)):
            raise ValueError("Assessment source must be a credential-free standard-port HTTPS URL")
        retrieved_at = assessment.get("retrieved_at")
        try:
            observed = datetime.fromisoformat(retrieved_at.replace("Z", "+00:00"))
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError("Assessment retrieval timestamp must be ISO-8601") from exc
        if observed.tzinfo is None or observed.utcoffset() is None:
            raise ValueError("Assessment retrieval timestamp must include a timezone")
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            company = connection.execute(
                "SELECT website FROM companies WHERE company_id=?", (company_id,)
            ).fetchone()
            if company is None:
                raise KeyError(f"Unknown company: {company_id}")
            official = urlparse(company["website"])
            official_host = (official.hostname or "").lower().removeprefix("www.")
            source_host = parsed.hostname.lower().removeprefix("www.")
            if official.scheme != "https" or not official_host or not (
                source_host == official_host or source_host.endswith("." + official_host)
            ):
                raise ValueError("Assessment source must belong to the company's recorded official website")
            cursor = connection.execute(
                """INSERT OR IGNORE INTO hft_activity_assessments(
                   company_id,source_url,page_title,retrieved_at,assessment_json,
                   review_status,qualification_usable,created_at
                   ) VALUES(?,?,?,?,?,'UNREVIEWED',0,?)""",
                (company_id, source_url, assessment.get("page_title", ""),
                 observed.isoformat(), json.dumps(assessment, sort_keys=True), now),
            )
            if cursor.rowcount:
                assessment_id = int(cursor.lastrowid)
                connection.execute(
                    """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                       VALUES(?,?,?,?,?)""",
                    (company_id, "hft_activity_assessment_saved", actor,
                     json.dumps({"assessment_id": assessment_id, "source_url": source_url,
                                 "assessment": assessment.get("assessment"),
                                 "finding_count": assessment.get("finding_count", 0),
                                 "review_status": "UNREVIEWED", "qualification_usable": False}),
                     now),
                )
            else:
                row = connection.execute(
                    """SELECT assessment_id FROM hft_activity_assessments
                       WHERE company_id=? AND source_url=? AND retrieved_at=?""",
                    (company_id, source_url, observed.isoformat()),
                ).fetchone()
                assessment_id = int(row["assessment_id"])
            return assessment_id

    def list_hft_activity_assessments(self, company_id: str) -> list[dict]:
        """List stored candidate assessments; never expose them as qualification evidence."""
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT assessment_id,company_id,source_url,page_title,retrieved_at,
                          review_status,qualification_usable,assessment_json
                   FROM hft_activity_assessments WHERE company_id=?
                   ORDER BY retrieved_at DESC,assessment_id DESC""",
                (company_id,),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["assessment"] = json.loads(item.pop("assessment_json"))
            result.append(item)
        return result


    def save_hft_external_corroboration(
        self, company_id: str, candidate: dict, actor: str = "research_automation"
    ) -> int:
        """Persist immutable, unreviewed HFT article candidates outside qualification."""
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("An actor label is required")
        if (not isinstance(candidate, dict)
                or candidate.get("record_type") != "HFT_EXTERNAL_CORROBORATION_CANDIDATE"
                or candidate.get("company_id") != company_id
                or candidate.get("review_status") != "UNREVIEWED"
                or candidate.get("qualification_usable") is not False):
            raise ValueError("An unreviewed, non-qualifying HFT corroboration candidate is required")
        source_url = candidate.get("source_url")
        source = urlparse(source_url) if isinstance(source_url, str) else None
        try:
            valid_port = source.port in (None, 443) if source else False
        except ValueError:
            valid_port = False
        if (not source or source.scheme != "https" or not source.hostname
                or source.username or source.password or not valid_port):
            raise ValueError("External article source must be standard-port HTTPS")
        publisher = source.hostname.lower().removeprefix("www.").rstrip(".")
        if publisher != candidate.get("publisher_domain"):
            raise ValueError("Publisher domain does not match external source URL")
        allowed_statuses = {
            "EXTERNAL_HFT_ACTIVITY_CANDIDATE",
            "NO_EXPLICIT_HFT_ACTIVITY_MATCH",
            "NON_INDEPENDENT_SOURCE",
            "STALE_ARTICLE",
            "PUBLICATION_DATE_UNKNOWN",
        }
        if candidate.get("status") not in allowed_statuses:
            raise ValueError("Unsupported HFT external corroboration status")
        if candidate.get("freshness") not in {"FRESH", "STALE", "UNKNOWN"}:
            raise ValueError("HFT external corroboration freshness is required")
        provenance = candidate.get("source_provenance")
        if (not isinstance(provenance, dict)
                or provenance.get("independent_publisher_verified") is not False
                or provenance.get("qualification_usable") is not False):
            raise ValueError("Publisher independence must remain unverified and non-qualifying")
        claims = candidate.get("activity_claims")
        allowed_claims = {
            "MARKET_MAKING",
            "HIGH_FREQUENCY_OR_PROPRIETARY_TRADING",
            "INSTITUTIONAL_MARKET_ACTIVITY",
        }
        if not isinstance(claims, list) or any(
            not isinstance(item, dict)
            or item.get("claim_category") not in allowed_claims
            or not isinstance(item.get("excerpt"), str) or not item["excerpt"].strip()
            or item.get("qualification_usable") is not False
            or item.get("review_status") != "UNREVIEWED"
            for item in claims
        ):
            raise ValueError("Every HFT activity claim must be allowed, unreviewed and non-qualifying")
        if candidate["freshness"] != "FRESH" and claims:
            raise ValueError("Stale or publication-date-unknown articles cannot contain activity claims")
        fingerprint = candidate.get("content_fingerprint")
        if (not isinstance(fingerprint, str) or len(fingerprint) != 64
                or any(ch not in "0123456789abcdef" for ch in fingerprint)):
            raise ValueError("Article requires a SHA-256 content fingerprint")
        try:
            retrieved = datetime.fromisoformat(candidate.get("retrieved_at").replace("Z", "+00:00"))
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError("Article retrieval timestamp must be ISO-8601") from exc
        if retrieved.tzinfo is None or retrieved.utcoffset() is None:
            raise ValueError("Article retrieval timestamp must include a timezone")
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            company = connection.execute(
                "SELECT website FROM companies WHERE company_id=?", (company_id,)
            ).fetchone()
            if company is None:
                raise KeyError(f"Unknown company: {company_id}")
            official = urlparse(company["website"])
            official_host = (official.hostname or "").lower().removeprefix("www.")
            if official.scheme != "https" or not official_host:
                raise ValueError("Company must have a recorded official HTTPS website")
            if (publisher == official_host or publisher.endswith("." + official_host)
                    or official_host.endswith("." + publisher)):
                raise ValueError("External publisher must be on a different domain from the company")
            cursor = connection.execute(
                """INSERT OR IGNORE INTO hft_external_corroboration(
                   company_id,source_url,publisher_domain,retrieved_at,candidate_json,
                   review_status,qualification_usable,created_at
                   ) VALUES(?,?,?,?,?,'UNREVIEWED',0,?)""",
                (company_id, source_url, publisher, retrieved.astimezone(timezone.utc).isoformat(),
                 json.dumps(candidate, sort_keys=True), now),
            )
            if cursor.rowcount:
                candidate_id = int(cursor.lastrowid)
                connection.execute(
                    """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                       VALUES(?,?,?,?,?)""",
                    (company_id, "hft_external_corroboration_saved", actor.strip(),
                     json.dumps({"corroboration_id": candidate_id, "source_url": source_url,
                                 "claim_count": len(claims), "qualification_usable": False}), now),
                )
            else:
                row = connection.execute(
                    """SELECT corroboration_id FROM hft_external_corroboration
                       WHERE company_id=? AND source_url=? AND retrieved_at=?""",
                    (company_id, source_url, retrieved.astimezone(timezone.utc).isoformat()),
                ).fetchone()
                candidate_id = int(row["corroboration_id"])
        return candidate_id

    def list_hft_external_corroboration(self, company_id: str) -> list[dict]:
        """List immutable HFT article candidates without changing qualification state."""
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT c.corroboration_id,c.company_id,c.source_url,c.publisher_domain,
                          c.retrieved_at,c.candidate_json,c.review_status,c.qualification_usable,c.created_at,
                          r.review_id,r.decision AS review_decision,r.metric_id,r.evidence_id,
                          r.reviewer,r.reviewed_at,r.notes AS review_notes
                   FROM hft_external_corroboration c
                   LEFT JOIN hft_external_corroboration_reviews r
                     ON r.corroboration_id=c.corroboration_id
                   WHERE c.company_id=? ORDER BY c.corroboration_id""",
                (company_id,),
            ).fetchall()
        output = []
        for row in rows:
            item = dict(row)
            item["candidate"] = json.loads(item.pop("candidate_json"))
            output.append(item)
        return output

    def review_hft_external_corroboration(
        self, company_id: str, corroboration_id: int, decision: str, reviewer: str,
        *, claim_category: str | None = None, metric_name: str | None = None,
        metric_value: float | None = None, method: str | None = None,
        evidence_confidence: float | None = None,
        company_attribution_confirmed: bool = False,
        activity_claim_attribution_confirmed: bool = False,
        independent_publisher_confirmed: bool = False, notes: str = "",
    ) -> dict:
        _reject_legacy_reviewer_mutation("HFT external corroboration review")
        """Legacy actor-string wrapper; protected routes must use auth service."""
        with self._connect() as connection:
            result = _review_hft_external_corroboration_on_connection(
                connection, company_id, corroboration_id, decision, reviewer,
                claim_category=claim_category, metric_name=metric_name,
                metric_value=metric_value, method=method,
                evidence_confidence=evidence_confidence,
                company_attribution_confirmed=company_attribution_confirmed,
                activity_claim_attribution_confirmed=activity_claim_attribution_confirmed,
                independent_publisher_confirmed=independent_publisher_confirmed,
                notes=notes,
            )
            connection.execute(
                """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                   VALUES(?,?,?,?,?)""",
                (company_id, "hft_external_corroboration_reviewed", reviewer.strip(),
                 json.dumps({"review_id": result["review_id"],
                             "corroboration_id": corroboration_id,
                             "decision": decision}, sort_keys=True), result["reviewed_at"]),
            )
            return result

    def save_crypto_payment_external_corroboration(self, company_id: str,
                                                    candidate: dict,
                                                    actor: str = "research_automation") -> int:
        """Persist an external payment claim comparison as an unreviewed candidate."""
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("An actor label is required")
        if (not isinstance(candidate, dict)
                or candidate.get("record_type") != "CRYPTO_PAYMENT_EXTERNAL_CORROBORATION_CANDIDATE"
                or candidate.get("company_id") != company_id
                or candidate.get("review_status") != "UNREVIEWED"
                or candidate.get("qualification_usable") is not False
                or candidate.get("publisher_domain_differs_from_company") is not True):
            raise ValueError("An external, unreviewed, non-qualifying corroboration candidate is required")
        source_url = candidate.get("source_url")
        parsed = urlparse(source_url) if isinstance(source_url, str) else None
        try:
            valid_port = parsed.port in (None, 443) if parsed else False
        except ValueError:
            valid_port = False
        if (not parsed or parsed.scheme != "https" or not parsed.hostname
                or parsed.username or parsed.password or not valid_port):
            raise ValueError("External article source must be standard-port HTTPS")
        publisher = parsed.hostname.lower().removeprefix("www.").rstrip(".")
        if publisher != candidate.get("publisher_domain"):
            raise ValueError("Publisher domain does not match external source URL")
        claims = candidate.get("claims")
        if not isinstance(claims, list) or any(
            not isinstance(item, dict) or item.get("qualification_usable") is not False
            for item in claims
        ):
            raise ValueError("Every external claim must remain non-qualifying")
        fingerprint = candidate.get("content_fingerprint")
        if (not isinstance(fingerprint, str) or len(fingerprint) != 64
                or any(character not in "0123456789abcdef" for character in fingerprint)):
            raise ValueError("External article requires a SHA-256 content fingerprint")
        try:
            retrieved = datetime.fromisoformat(candidate.get("retrieved_at").replace("Z", "+00:00"))
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError("External corroboration timestamp must be ISO-8601") from exc
        if retrieved.tzinfo is None or retrieved.utcoffset() is None:
            raise ValueError("External corroboration timestamp must include a timezone")
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            company = connection.execute(
                "SELECT website FROM companies WHERE company_id=?", (company_id,)
            ).fetchone()
            if company is None:
                raise KeyError(f"Unknown company: {company_id}")
            official = urlparse(company["website"])
            official_host = (official.hostname or "").lower().removeprefix("www.")
            if official.scheme != "https" or not official_host:
                raise ValueError("Company must have a recorded official HTTPS website")
            if (publisher == official_host or publisher.endswith("." + official_host)
                    or official_host.endswith("." + publisher)):
                raise ValueError("External publisher must be on a different domain from the company")
            for claim in claims:
                matching_ids = claim.get("matching_first_party_claim_ids", [])
                if not isinstance(matching_ids, list):
                    raise ValueError("Matching first-party claim IDs must be an array")
                for matching_id in matching_ids:
                    if not isinstance(matching_id, int) or isinstance(matching_id, bool):
                        raise ValueError("Matching first-party claim ID must be an integer")
                    first_party = connection.execute(
                        """SELECT claim_type,normalized_numeric_value,unit,claim_json
                           FROM crypto_payment_metric_claims
                           WHERE claim_id=? AND company_id=?""",
                        (matching_id, company_id),
                    ).fetchone()
                    stored_claim = json.loads(first_party["claim_json"]) if first_party else {}
                    same_period = (
                        stored_claim.get("reporting_period_status", "NOT_STATED")
                        == claim.get("reporting_period_status", "NOT_STATED")
                        and stored_claim.get("reporting_period_text") == claim.get("reporting_period_text")
                    )
                    if (first_party is None
                            or first_party["claim_type"] != claim.get("claim_type")
                            or first_party["normalized_numeric_value"] != claim.get("normalized_numeric_value")
                            or first_party["unit"] != claim.get("unit")
                            or not same_period):
                        raise ValueError("External corroboration references a missing or mismatched first-party claim")
            existing_rows = connection.execute(
                """SELECT corroboration_id,source_url,publisher_domain,retrieved_at,candidate_json
                   FROM crypto_payment_external_corroboration WHERE company_id=?""",
                (company_id,),
            ).fetchall()
            duplicate_rows = []
            for existing in existing_rows:
                if (existing["source_url"] == source_url
                        and existing["retrieved_at"] == retrieved.isoformat()):
                    continue
                try:
                    stored_candidate = json.loads(existing["candidate_json"])
                except (TypeError, ValueError):
                    continue
                if stored_candidate.get("content_fingerprint") == fingerprint:
                    duplicate_rows.append(existing)
            candidate_to_store = dict(candidate)
            duplicate_ids = [int(row["corroboration_id"]) for row in duplicate_rows]
            candidate_to_store["duplicate_corroboration_ids"] = duplicate_ids
            cross_publisher_duplicate = any(
                row["publisher_domain"] != publisher
                and not row["publisher_domain"].endswith("." + publisher)
                and not publisher.endswith("." + row["publisher_domain"])
                for row in duplicate_rows
            )
            same_publisher_duplicate = bool(duplicate_rows) and not cross_publisher_duplicate
            candidate_to_store["content_duplicate_status"] = (
                "EXACT_CROSS_PUBLISHER_DUPLICATE" if cross_publisher_duplicate else
                "SAME_PUBLISHER_REPEAT_CONTENT" if same_publisher_duplicate else
                "NO_EXACT_DUPLICATE_FOUND"
            )
            if duplicate_rows:
                for claim in candidate_to_store.get("claims", []):
                    claim.setdefault(
                        "first_party_claim_match_status",
                        "EXACT_AMOUNT_AND_UNIT_MATCH_CANDIDATE"
                        if claim.get("matching_first_party_claim_ids")
                        else "NO_EXACT_AMOUNT_AND_UNIT_MATCH",
                    )
                    claim["corroboration_status"] = "DUPLICATE_CONTENT_NOT_INDEPENDENT"
            cursor = connection.execute(
                """INSERT OR IGNORE INTO crypto_payment_external_corroboration(
                   company_id,source_url,publisher_domain,retrieved_at,candidate_json,
                   review_status,qualification_usable,created_at
                   ) VALUES(?,?,?,?,?,'UNREVIEWED',0,?)""",
                (company_id, source_url, publisher, retrieved.isoformat(),
                 json.dumps(candidate_to_store, sort_keys=True), now),
            )
            if cursor.rowcount:
                candidate_id = int(cursor.lastrowid)
                connection.execute(
                    """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                       VALUES(?,?,?,?,?)""",
                    (company_id, "crypto_payment_external_corroboration_saved", actor,
                     json.dumps({"corroboration_id": candidate_id,
                                 "source_url": source_url,
                                 "claim_count": len(claims),
                                 "qualification_usable": False}), now),
                )
            else:
                row = connection.execute(
                    """SELECT corroboration_id FROM crypto_payment_external_corroboration
                       WHERE company_id=? AND source_url=? AND retrieved_at=?""",
                    (company_id, source_url, retrieved.isoformat()),
                ).fetchone()
                candidate_id = int(row["corroboration_id"])
        return candidate_id

    def list_crypto_payment_external_corroboration(self, company_id: str) -> list[dict]:
        """List external payment claim candidates without promoting them."""
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT corroboration_id,source_url,publisher_domain,retrieved_at,
                          candidate_json,review_status,qualification_usable,created_at
                   FROM crypto_payment_external_corroboration WHERE company_id=?
                   ORDER BY retrieved_at DESC,corroboration_id DESC""",
                (company_id,),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["candidate"] = json.loads(item.pop("candidate_json"))
            result.append(item)
        return result

    def save_crypto_payment_metric_claims(self, company_id: str, result: dict,
                                          actor: str = "research_automation") -> list[int]:
        """Persist explicit first-party numeric claims as unreviewed, non-qualifying records."""
        from decimal import Decimal, InvalidOperation

        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("An actor label is required")
        if (not isinstance(result, dict)
                or result.get("record_type") != "CRYPTO_PAYMENT_METRIC_CLAIM_CANDIDATES"
                or result.get("review_status") != "UNREVIEWED"
                or result.get("qualification_usable") is not False):
            raise ValueError("An unreviewed, non-qualifying payment metric claim result is required")
        claims = result.get("claims")
        if not isinstance(claims, list):
            raise ValueError("Payment metric claims must be an array")
        source_url = result.get("source_url")
        parsed = urlparse(source_url) if isinstance(source_url, str) else None
        try:
            valid_port = parsed.port in (None, 443) if parsed else False
        except ValueError:
            valid_port = False
        if (not parsed or parsed.scheme != "https" or not parsed.hostname
                or parsed.username or parsed.password or not valid_port):
            raise ValueError("Claim source must be a credential-free standard-port HTTPS URL")
        retrieved = result.get("retrieved_at")
        try:
            retrieved_at = datetime.fromisoformat(retrieved.replace("Z", "+00:00"))
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError("Claim retrieval timestamp must be ISO-8601") from exc
        if retrieved_at.tzinfo is None or retrieved_at.utcoffset() is None:
            raise ValueError("Claim retrieval timestamp must include a timezone")
        now = datetime.now(timezone.utc).isoformat()
        ids: list[int] = []
        with self._connect() as connection:
            company = connection.execute(
                "SELECT website FROM companies WHERE company_id=?", (company_id,)
            ).fetchone()
            if company is None:
                raise KeyError(f"Unknown company: {company_id}")
            official = urlparse(company["website"])
            official_host = (official.hostname or "").lower().removeprefix("www.")
            source_host = parsed.hostname.lower().removeprefix("www.")
            if (official.scheme != "https" or not official_host or
                    (source_host != official_host and not source_host.endswith("." + official_host))):
                raise ValueError("Claim source must belong to the company's recorded official website")

            for claim in claims:
                if not isinstance(claim, dict):
                    raise ValueError("Each payment metric claim must be an object")
                if (claim.get("claim_type") not in
                        {"PAYMENT_VALUE_CLAIM", "PAYMENT_ACTIVITY_COUNT_CLAIM"}
                        or claim.get("qualification_usable") is not False
                        or claim.get("claim_status") != "UNREVIEWED_FIRST_PARTY_CLAIM"
                        or claim.get("source_url") != source_url):
                    raise ValueError("Claim must be an unreviewed, source-matched non-qualifying metric candidate")
                raw = claim.get("raw_value_text")
                unit = claim.get("unit")
                excerpt = claim.get("excerpt")
                observed_value = claim.get("observed_at")
                numeric = claim.get("normalized_numeric_value")
                if not all(isinstance(value, str) and value.strip()
                           for value in (raw, unit, excerpt, observed_value, numeric)):
                    raise ValueError("Claim raw value, unit, excerpt, timestamp and normalized value are required")
                try:
                    number = Decimal(numeric)
                    observed = datetime.fromisoformat(observed_value.replace("Z", "+00:00"))
                except (InvalidOperation, ValueError) as exc:
                    raise ValueError("Claim numeric value or timestamp is invalid") from exc
                if not number.is_finite() or number < 0:
                    raise ValueError("Claim numeric value must be finite and non-negative")
                if observed.tzinfo is None or observed.utcoffset() is None:
                    raise ValueError("Claim observation timestamp must include a timezone")
                cursor = connection.execute(
                    """INSERT OR IGNORE INTO crypto_payment_metric_claims(
                       company_id,source_url,claim_type,raw_value_text,
                       normalized_numeric_value,unit,observed_at,claim_json,
                       review_status,qualification_usable,created_at
                       ) VALUES(?,?,?,?,?,?,?,?,'UNREVIEWED',0,?)""",
                    (company_id, source_url, claim["claim_type"], raw, numeric,
                     unit, observed.isoformat(), json.dumps(claim, sort_keys=True), now),
                )
                if cursor.rowcount:
                    claim_id = int(cursor.lastrowid)
                    connection.execute(
                        """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                           VALUES(?,?,?,?,?)""",
                        (company_id, "crypto_payment_metric_claim_saved", actor,
                         json.dumps({"claim_id": claim_id, "source_url": source_url,
                                     "claim_type": claim["claim_type"],
                                     "qualification_usable": False}), now),
                    )
                else:
                    row = connection.execute(
                        """SELECT claim_id FROM crypto_payment_metric_claims
                           WHERE company_id=? AND source_url=? AND claim_type=?
                             AND raw_value_text=? AND observed_at=?""",
                        (company_id, source_url, claim["claim_type"], raw, observed.isoformat()),
                    ).fetchone()
                    claim_id = int(row["claim_id"])
                ids.append(claim_id)
        return ids

    def review_crypto_payment_metric_claim(
        self,
        company_id: str,
        claim_id: int,
        decision: str,
        reviewer: str,
        *,
        metric_name: str | None = None,
        metric_value: float | None = None,
        evidence_claim: str | None = None,
        observed_at: str | None = None,
        method: str | None = None,
        evidence_confidence: float | None = None,
        notes: str = "",
    ) -> dict:
        _reject_legacy_reviewer_mutation("Crypto payment claim review")
        """Legacy actor-string wrapper; protected routes use the auth service."""
        with self._connect() as connection:
            result = _review_crypto_payment_metric_claim_on_connection(
                connection, company_id, claim_id, decision, reviewer,
                metric_name=metric_name, metric_value=metric_value,
                evidence_claim=evidence_claim, observed_at=observed_at,
                method=method, evidence_confidence=evidence_confidence, notes=notes,
            )
            connection.execute(
                """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                   VALUES(?,?,?,?,?)""",
                (company_id, "crypto_payment_metric_claim_reviewed", reviewer.strip(),
                 json.dumps(result["review_payload"], sort_keys=True), result["reviewed_at"]),
            )
            result.pop("review_payload", None)
            return result


    def list_crypto_payment_metric_claims(self, company_id: str) -> list[dict]:
        """List stored first-party payment metric claims without promoting them."""
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT c.claim_id,c.source_url,c.claim_type,c.raw_value_text,
                          c.normalized_numeric_value,c.unit,c.observed_at,c.claim_json,
                          c.review_status,c.qualification_usable,c.created_at,
                          r.review_id,r.decision AS review_decision,r.metric_id,
                          r.evidence_id,r.reviewer,r.reviewed_at,r.notes AS review_notes
                   FROM crypto_payment_metric_claims c
                   LEFT JOIN crypto_payment_metric_claim_reviews r ON r.claim_id=c.claim_id
                   WHERE c.company_id=?
                   ORDER BY c.observed_at DESC,c.claim_id DESC""",
                (company_id,),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["claim"] = json.loads(item.pop("claim_json"))
            result.append(item)
        return result

    def save_crypto_payment_assessment(self, company_id: str, assessment: dict, actor: str = "research_automation") -> int:
        """Persist an immutable, unreviewed business-payment language candidate."""
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("An actor label is required")
        if not isinstance(assessment, dict) or assessment.get("record_type") not in {"FIRST_PARTY_CRYPTO_PAYMENT_ACTIVITY_CANDIDATE", "FIRST_PARTY_PAYMENT_PLATFORM_ACTIVITY_CANDIDATE"}:
            raise ValueError("A first-party crypto-payment candidate assessment is required")
        if assessment.get("review_status") != "UNREVIEWED" or assessment.get("qualification_usable") is not False:
            raise ValueError("Payment assessments must remain UNREVIEWED and non-qualifying")
        source_url = assessment.get("source_url")
        parsed = urlparse(source_url) if isinstance(source_url, str) else None
        if (not parsed or parsed.scheme != "https" or not parsed.hostname or parsed.username
                or parsed.password or parsed.port not in (None, 443)):
            raise ValueError("Assessment source must be a credential-free standard-port HTTPS URL")
        try:
            observed = datetime.fromisoformat(assessment.get("retrieved_at").replace("Z", "+00:00"))
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError("Assessment retrieval timestamp must be ISO-8601") from exc
        if observed.tzinfo is None or observed.utcoffset() is None:
            raise ValueError("Assessment retrieval timestamp must include a timezone")
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            company = connection.execute(
                "SELECT website FROM companies WHERE company_id=?", (company_id,)
            ).fetchone()
            if company is None:
                raise KeyError(f"Unknown company: {company_id}")
            official = urlparse(company["website"])
            official_host = (official.hostname or "").lower().removeprefix("www.")
            source_host = parsed.hostname.lower().removeprefix("www.")
            if official.scheme != "https" or not official_host or not (
                source_host == official_host or source_host.endswith("." + official_host)
            ):
                raise ValueError("Assessment source must belong to the company's recorded official website")
            cursor = connection.execute(
                """INSERT OR IGNORE INTO crypto_payment_assessments(
                   company_id,source_url,page_title,retrieved_at,assessment_json,
                   review_status,qualification_usable,created_at
                   ) VALUES(?,?,?,?,?,'UNREVIEWED',0,?)""",
                (company_id, source_url, assessment.get("page_title", ""),
                 observed.isoformat(), json.dumps(assessment, sort_keys=True), now),
            )
            if cursor.rowcount:
                assessment_id = int(cursor.lastrowid)
                connection.execute(
                    """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                       VALUES(?,?,?,?,?)""",
                    (company_id, "crypto_payment_assessment_saved", actor,
                     json.dumps({"assessment_id": assessment_id, "source_url": source_url,
                                 "assessment": assessment.get("assessment"),
                                 "finding_count": assessment.get("finding_count", 0),
                                 "review_status": "UNREVIEWED", "qualification_usable": False}),
                     now),
                )
            else:
                row = connection.execute(
                    """SELECT assessment_id FROM crypto_payment_assessments
                       WHERE company_id=? AND source_url=? AND retrieved_at=?""",
                    (company_id, source_url, observed.isoformat()),
                ).fetchone()
                assessment_id = int(row["assessment_id"])
            return assessment_id

    def list_crypto_payment_assessments(self, company_id: str) -> list[dict]:
        """List stored business-payment candidates outside qualification evidence."""
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT assessment_id,company_id,source_url,page_title,retrieved_at,
                          review_status,qualification_usable,assessment_json
                   FROM crypto_payment_assessments WHERE company_id=?
                   ORDER BY retrieved_at DESC,assessment_id DESC""",
                (company_id,),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["assessment"] = json.loads(item.pop("assessment_json"))
            result.append(item)
        return result


    def list_company_discovery_signals(self, company_id: str) -> list[dict]:
        """Return discovery signals explicitly linked to this company."""
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT signal_id,pipeline,source_name,feed_url,article_url,title,summary,
                          publisher,published_at,matched_terms_json,observed_at,review_state,company_id
                   FROM discovery_signals WHERE company_id=?
                   ORDER BY observed_at DESC,signal_id""",
                (company_id,),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["matched_terms"] = json.loads(item.pop("matched_terms_json"))
            result.append(item)
        return result

    def save_corroboration_candidate(self, company_id: str, assessment: dict, actor: str = "research_automation") -> int:
        """Persist a non-qualifying RSS corroboration candidate linked to a promoted signal."""
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("An actor label is required")
        if not isinstance(assessment, dict) or assessment.get("record_type") != "INDEPENDENT_ACTIVITY_CORROBORATION_CANDIDATE":
            raise ValueError("An independent activity corroboration candidate is required")
        if assessment.get("review_status") != "UNREVIEWED" or assessment.get("qualification_usable") is not False:
            raise ValueError("Corroboration candidates must remain UNREVIEWED and non-qualifying")
        signal_id = assessment.get("signal_id")
        source_url = assessment.get("source_url")
        parsed = urlparse(source_url) if isinstance(source_url, str) else None
        if not parsed or parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Corroboration source must be a credential-free HTTPS URL")
        if assessment.get("domain_relationship") not in {"EXTERNAL_PUBLISHER_DOMAIN", "SAME_COMPANY_DOMAIN"}:
            raise ValueError("Corroboration domain relationship is invalid")
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            signal = connection.execute(
                "SELECT company_id,review_state,pipeline,article_url FROM discovery_signals WHERE signal_id=?",
                (signal_id,),
            ).fetchone()
            if signal is None or signal["company_id"] != company_id:
                raise ValueError("Discovery signal is not linked to this company")
            if signal["review_state"] != "PROMOTED_TO_COMPANY":
                raise ValueError("Only company-linked promoted discovery signals can be corroborated")
            if signal["pipeline"] != assessment.get("pipeline") or signal["article_url"] != source_url:
                raise ValueError("Assessment pipeline or source URL does not match the stored discovery signal")
            company = connection.execute(
                "SELECT company_id FROM companies WHERE company_id=?", (company_id,)
            ).fetchone()
            if company is None:
                raise KeyError(f"Unknown company: {company_id}")
            cursor = connection.execute(
                """INSERT OR IGNORE INTO corroboration_candidates(
                   company_id,signal_id,pipeline,source_url,source_domain,status,
                   assessment_json,review_status,qualification_usable,created_at
                   ) VALUES(?,?,?,?,?,?,?,'UNREVIEWED',0,?)""",
                (company_id, signal_id, assessment["pipeline"], source_url,
                 assessment["source_domain"], assessment["status"],
                 json.dumps(assessment, sort_keys=True), now),
            )
            if cursor.rowcount:
                candidate_id = int(cursor.lastrowid)
                connection.execute(
                    """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                       VALUES(?,?,?,?,?)""",
                    (company_id, "independent_corroboration_candidate_saved", actor,
                     json.dumps({"candidate_id": candidate_id, "signal_id": signal_id,
                                 "source_url": source_url, "status": assessment["status"],
                                 "qualification_usable": False}), now),
                )
            else:
                row = connection.execute(
                    """SELECT candidate_id FROM corroboration_candidates
                       WHERE company_id=? AND signal_id=?""",
                    (company_id, signal_id),
                ).fetchone()
                candidate_id = int(row["candidate_id"])
            return candidate_id

    def list_corroboration_candidates(self, company_id: str) -> list[dict]:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT candidate_id,company_id,signal_id,pipeline,source_url,source_domain,
                          status,review_status,qualification_usable,assessment_json
                   FROM corroboration_candidates WHERE company_id=?
                   ORDER BY candidate_id DESC""",
                (company_id,),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["assessment"] = json.loads(item.pop("assessment_json"))
            result.append(item)
        return result

    def list_unlinked_discovery_signals(self) -> list[dict]:
        """Return RSS signals that have not been manually promoted or linked."""
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT signal_id,pipeline,source_name,feed_url,article_url,title,summary,
                          publisher,published_at,matched_terms_json,observed_at
                   FROM discovery_signals WHERE company_id IS NULL
                   ORDER BY observed_at DESC,signal_id"""
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["matched_terms"] = json.loads(item.pop("matched_terms_json"))
            result.append(item)
        return result

    def list_identity_match_companies(self) -> list[dict]:
        """Return registered company identity fields for exact candidate matching."""
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT company_id,name,website FROM companies ORDER BY company_id"
            ).fetchall()
        return [dict(row) for row in rows]

    def list_companies_requiring_first_party_research(self, pipelines=None) -> list[dict]:
        """Return pipeline opportunities awaiting their first persisted homepage assessment."""
        selected = [Pipeline(item).value for item in pipelines] if pipelines else [
            item.value for item in Pipeline
        ]
        if not selected:
            return []
        placeholders = ",".join("?" for _ in selected)
        with self._connect() as connection:
            rows = connection.execute(
                f"""SELECT c.company_id,c.name,c.website,o.pipeline
                    FROM opportunities o
                    JOIN companies c ON c.company_id=o.company_id
                    WHERE o.status='REVIEW_REQUIRED'
                      AND o.pipeline IN ({placeholders})
                      AND (
                        (o.pipeline=? AND NOT EXISTS (
                            SELECT 1 FROM hft_activity_assessments a
                            WHERE a.company_id=c.company_id
                        ))
                        OR
                        (o.pipeline=? AND NOT EXISTS (
                            SELECT 1 FROM crypto_payment_assessments a
                            WHERE a.company_id=c.company_id
                        ))
                      )
                    ORDER BY c.created_at,c.company_id,o.pipeline""",
                (*selected, Pipeline.MARKET_MAKING_HFT.value, Pipeline.CRYPTO_PAYMENTS.value),
            ).fetchall()
        return [dict(row) for row in rows]

    def save_identity_match_candidate(self, match: dict, actor: str = "identity_matching_automation") -> int:
        """Persist an unreviewed identity match without linking or promoting the signal."""
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("An actor label is required")
        if not isinstance(match, dict) or match.get("status") not in {
            "IDENTITY_MATCH_CANDIDATE", "AMBIGUOUS_IDENTITY_CANDIDATE"
        }:
            raise ValueError("A supported identity match candidate is required")
        if match.get("review_status") != "UNREVIEWED" or match.get("qualification_usable") is not False:
            raise ValueError("Identity match candidates must remain unreviewed and non-qualifying")
        if match.get("match_method") not in {
            "EXACT_OFFICIAL_DOMAIN_MENTION", "EXACT_COMPANY_NAME_MENTION"
        }:
            raise ValueError("Only exact identity match methods are accepted")
        source_url = match.get("source_url")
        parsed = urlparse(source_url) if isinstance(source_url, str) else None
        if not parsed or parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Identity match source must be a credential-free HTTPS URL")
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            company = connection.execute(
                "SELECT company_id FROM companies WHERE company_id=?", (match.get("company_id"),)
            ).fetchone()
            signal = connection.execute(
                "SELECT company_id,pipeline,article_url FROM discovery_signals WHERE signal_id=?",
                (match.get("signal_id"),),
            ).fetchone()
            if company is None or signal is None:
                raise ValueError("Identity match must reference an existing company and discovery signal")
            if signal["company_id"] is not None:
                raise ValueError("Only unlinked discovery signals may receive identity match candidates")
            if signal["pipeline"] != match.get("pipeline") or signal["article_url"] != source_url:
                raise ValueError("Identity match pipeline or source URL does not match the stored signal")
            cursor = connection.execute(
                """INSERT OR IGNORE INTO signal_identity_match_candidates(
                   company_id,signal_id,pipeline,source_url,match_method,status,match_json,
                   review_status,qualification_usable,created_at
                   ) VALUES(?,?,?,?,?,?,?,'UNREVIEWED',0,?)""",
                (match["company_id"], match["signal_id"], match["pipeline"], source_url,
                 match["match_method"], match["status"], json.dumps(match, sort_keys=True), now),
            )
            if cursor.rowcount:
                candidate_id = int(cursor.lastrowid)
                connection.execute(
                    """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                       VALUES(?,?,?,?,?)""",
                    (match["company_id"], "article_identity_match_candidate_saved", actor,
                     json.dumps({"candidate_id": candidate_id, "signal_id": match["signal_id"],
                                 "source_url": source_url, "match_method": match["match_method"],
                                 "status": match["status"], "qualification_usable": False}), now),
                )
            else:
                row = connection.execute(
                    """SELECT candidate_id FROM signal_identity_match_candidates
                       WHERE company_id=? AND signal_id=?""",
                    (match["company_id"], match["signal_id"]),
                ).fetchone()
                candidate_id = int(row["candidate_id"])
            return candidate_id

    def list_identity_match_candidates(self) -> list[dict]:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT candidate_id,company_id,signal_id,pipeline,source_url,match_method,
                          status,review_status,qualification_usable,match_json
                   FROM signal_identity_match_candidates ORDER BY candidate_id DESC"""
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["match"] = json.loads(item.pop("match_json"))
            result.append(item)
        return result

    def save_identity_activity_candidate(self, identity_candidate_id: int, assessment: dict,
                                         actor: str = "identity_activity_automation") -> int:
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("An actor label is required")
        if assessment.get("record_type") != "IDENTITY_AND_ACTIVITY_CONVERGENCE_CANDIDATE":
            raise ValueError("A supported identity/activity candidate is required")
        if assessment.get("review_status") != "UNREVIEWED" or assessment.get("qualification_usable") is not False:
            raise ValueError("Identity/activity candidates must remain unreviewed and non-qualifying")
        source_url = assessment.get("source_url")
        parsed = urlparse(source_url) if isinstance(source_url, str) else None
        if not parsed or parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("Candidate source must be a credential-free HTTPS URL")
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            identity = connection.execute(
                """SELECT company_id,signal_id,pipeline,source_url,status
                   FROM signal_identity_match_candidates WHERE candidate_id=?""",
                (identity_candidate_id,),
            ).fetchone()
            if identity is None:
                raise KeyError(f"Unknown identity candidate: {identity_candidate_id}")
            if identity["status"] != "IDENTITY_MATCH_CANDIDATE":
                raise ValueError("Only unambiguous identity candidates can be converged")
            if (identity["company_id"] != assessment.get("company_id")
                or identity["signal_id"] != assessment.get("signal_id")
                or identity["pipeline"] != assessment.get("pipeline")
                or identity["source_url"] != source_url):
                raise ValueError("Assessment does not match the stored identity candidate")
            cursor = connection.execute(
                """INSERT OR IGNORE INTO identity_activity_candidates(
                   identity_candidate_id,company_id,signal_id,pipeline,source_url,status,
                   assessment_json,review_status,qualification_usable,created_at
                   ) VALUES(?,?,?,?,?,?,?,'UNREVIEWED',0,?)""",
                (identity_candidate_id, identity["company_id"], identity["signal_id"],
                 identity["pipeline"], source_url, assessment["status"],
                 json.dumps(assessment, sort_keys=True), now),
            )
            if cursor.rowcount:
                convergence_id = int(cursor.lastrowid)
                connection.execute(
                    """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                       VALUES(?,?,?,?,?)""",
                    (identity["company_id"], "identity_activity_candidate_saved", actor,
                     json.dumps({"convergence_id": convergence_id,
                                 "identity_candidate_id": identity_candidate_id,
                                 "signal_id": identity["signal_id"], "source_url": source_url,
                                 "status": assessment["status"], "qualification_usable": False}), now),
                )
            else:
                row = connection.execute(
                    "SELECT convergence_id FROM identity_activity_candidates WHERE identity_candidate_id=?",
                    (identity_candidate_id,),
                ).fetchone()
                convergence_id = int(row["convergence_id"])
            return convergence_id

    def list_identity_activity_candidates(self) -> list[dict]:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT convergence_id,identity_candidate_id,company_id,signal_id,pipeline,
                          source_url,status,review_status,qualification_usable,assessment_json
                   FROM identity_activity_candidates ORDER BY convergence_id DESC"""
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["assessment"] = json.loads(item.pop("assessment_json"))
            result.append(item)
        return result

    def save_person_relationship_candidates(
        self, company_id: str, service_id: str, candidates: list[dict],
        actor: str = "research_automation",
    ) -> int:
        """Persist source-backed person/service relationships as unreviewed candidates."""
        from bd_master.research.commercial_intelligence import (
            OPPORTUNITY_TO_SERVICE, PUBLIC_PROFILE_HOSTS, SERVICE_IDS,
            candidate_id, classify_service_role, validate_source_url,
        )
        if service_id not in SERVICE_IDS or not isinstance(candidates, list):
            raise ValueError("A supported service and candidate list are required")
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("An actor label is required")
        inserted = 0
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            company = connection.execute(
                "SELECT company_id,website FROM companies WHERE company_id=?", (company_id,)
            ).fetchone()
            if company is None:
                raise KeyError(f"Unknown company: {company_id}")
            official = urlparse(company["website"])
            if (official.scheme != "https" or not official.hostname
                    or official.username or official.password or official.port not in (None, 443)):
                raise ValueError("Recorded company website must be standard-port HTTPS")
            official_host = official.hostname.lower().removeprefix("www.").rstrip(".")
            for candidate in candidates:
                if not isinstance(candidate, dict):
                    raise ValueError("Each person relationship must be an object")
                name = candidate.get("full_name")
                title = candidate.get("observed_title") or candidate.get("role")
                if not isinstance(name, str) or not name.strip() or not isinstance(title, str) or not title.strip():
                    raise ValueError("Person name and observed title are required")
                source_url = validate_source_url(candidate.get("source_url"))
                source = urlparse(source_url)
                source_host = (source.hostname or "").lower().removeprefix("www.").rstrip(".")
                if source_host != official_host and not source_host.endswith("." + official_host):
                    raise ValueError("Person relationship source must use HTTPS on the recorded official website")
                excerpt = candidate.get("source_excerpt")
                if not isinstance(excerpt, str) or not excerpt.strip() or len(excerpt) > 4000:
                    raise ValueError("Exact source excerpt is required")
                # The sellable HFT & Market Making service contains two
                # distinct opportunity taxonomies. Keep an explicit candidate
                # opportunity when supplied; default the service-level API to
                # HFT rather than passing the non-taxonomy service ID.
                opportunity_type = candidate.get("opportunity_type")
                if opportunity_type is None:
                    opportunity_type = {
                        "hft-market-making": "hft",
                        "cex-dex-liquidity-management": "cex_dex_liquidity",
                        "crypto-payment-infrastructure": "crypto_payments_integration",
                    }[service_id]
                if OPPORTUNITY_TO_SERVICE.get(opportunity_type) != service_id:
                    raise ValueError("Person opportunity type must belong to the selected service")
                role = classify_service_role(title, opportunity_type)
                role_status = candidate.get("role_status", "UNKNOWN")
                if role_status not in {"CURRENT", "FORMER", "UNKNOWN"}:
                    raise ValueError("Unsupported role status")
                observed = _normalize_aware_utc_timestamp(candidate.get("first_observed_at", now), "first_observed_at")
                verified = _normalize_aware_utc_timestamp(candidate.get("last_verified_at", now), "last_verified_at")
                role_verified = candidate.get("role_verified_at")
                if role_verified is not None:
                    role_verified = _normalize_aware_utc_timestamp(role_verified, "role_verified_at")
                raw_profiles = candidate.get("profile_urls", [])
                if not isinstance(raw_profiles, list) or len(raw_profiles) > 10:
                    raise ValueError("At most ten officially linked public profile URLs may be stored")
                profile_urls = []
                for profile in raw_profiles:
                    if not isinstance(profile, str) or len(profile) > 2048:
                        raise ValueError("Public profile URLs must be bounded HTTPS URLs")
                    parsed_profile = urlparse(profile)
                    try:
                        profile_port = parsed_profile.port
                    except ValueError as exc:
                        raise ValueError("Public profile URL must use standard-port HTTPS") from exc
                    profile_host = (parsed_profile.hostname or "").lower().removeprefix("www.").rstrip(".")
                    if (parsed_profile.scheme != "https" or profile_host not in PUBLIC_PROFILE_HOSTS
                            or parsed_profile.username or parsed_profile.password
                            or profile_port not in (None, 443) or parsed_profile.query):
                        raise ValueError("Public profile URL host is not in the approved profile allowlist")
                    normalized_profile = profile.split("#", 1)[0]
                    if normalized_profile not in profile_urls:
                        profile_urls.append(normalized_profile)
                person_key = candidate_id(name, profile_urls[0] if profile_urls else source_url, opportunity_type)
                payload = {
                    **role, "full_name": name.strip(), "service_id": service_id,
                    "opportunity_type": opportunity_type,
                    "role_status": role_status, "role_source": candidate.get("role_source", "OFFICIAL_PAGE"),
                    "role_verified_at": role_verified, "source_url": source_url,
                    "source_excerpt": excerpt.strip(), "profile_url": profile_urls[0] if profile_urls else None,
                    "profile_urls": profile_urls,
                    "review_status": "UNREVIEWED", "qualification_effect": "NONE",
                }
                cursor = connection.execute(
                    """INSERT OR IGNORE INTO person_relationships(
                       person_key,company_id,service_id,full_name,observed_title,normalized_role,
                       role_category,seniority,role_status,role_source,role_verified_at,source_url,
                       source_excerpt,first_observed_at,last_verified_at,decision_authority_status,
                       review_status,qualification_effect,relationship_json
                       ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?, 'UNREVIEWED','NONE',?)""",
                    (person_key, company_id, service_id, name.strip(), title.strip(),
                     role["normalized_role"], role["role_category"], role["seniority"],
                     role_status, payload["role_source"], role_verified, source_url,
                     excerpt.strip(), observed, verified, "UNKNOWN",
                     json.dumps(payload, sort_keys=True)),
                )
                if cursor.rowcount:
                    inserted += 1
                    connection.execute(
                        """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                           VALUES(?,?,?,?,?)""",
                        (company_id, "person_relationship_candidate_saved", actor.strip(),
                         json.dumps({"relationship_id": cursor.lastrowid, "person_key": person_key,
                                     "service_id": service_id, "full_name": name.strip(),
                                     "source_url": source_url, "review_status": "UNREVIEWED",
                                     "qualification_effect": "NONE"}), now),
                    )
                    # Link across companies only through an exact, officially
                    # linked public profile URL. Names without that anchor stay
                    # separate observations and are never automatically merged.
                    canonical_profile = profile_urls[0] if profile_urls else None
                    identity_key = (
                        "profile:" + canonical_profile
                        if canonical_profile else "candidate:" + person_key
                    )
                    start_date = candidate.get("role_start_date")
                    end_date = candidate.get("role_end_date")
                    for label, value in (("role_start_date", start_date), ("role_end_date", end_date)):
                        if value is not None:
                            from datetime import date
                            if not isinstance(value, str):
                                raise ValueError(f"{label} must be an ISO calendar date or null")
                            try:
                                date.fromisoformat(value)
                            except ValueError as exc:
                                raise ValueError(f"{label} must be an ISO calendar date or null") from exc
                    if start_date and end_date and end_date < start_date:
                        raise ValueError("role_end_date cannot precede role_start_date")
                    connection.execute(
                        """INSERT OR IGNORE INTO person_identity_registry(
                           identity_key,canonical_profile_url,display_name,first_observed_at
                           ) VALUES(?,?,?,?)""",
                        (identity_key, canonical_profile, name.strip(), observed),
                    )
                    connection.execute(
                        """INSERT OR IGNORE INTO person_position_history(
                           identity_key,relationship_id,company_id,role_title,role_status,
                           role_start_date,role_end_date,role_verified_at,source_url,
                           source_excerpt,observed_at,created_at
                           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (identity_key, cursor.lastrowid, company_id, title.strip(), role_status,
                         start_date, end_date, role_verified, source_url, excerpt.strip(),
                         observed, now),
                    )
        return inserted

    def list_person_relationship_candidates(
        self, company_id: str, service_id: str | None = None,
    ) -> list[dict]:
        query = """SELECT relationship_id,person_key,company_id,service_id,full_name,
                          observed_title,normalized_role,role_category,seniority,role_status,
                          role_source,role_verified_at,source_url,source_excerpt,
                          first_observed_at,last_verified_at,decision_authority_status,
                          review_status,qualification_effect,relationship_json
                   FROM person_relationships WHERE company_id=?"""
        params: list[str] = [company_id]
        if service_id is not None:
            query += " AND service_id=?"
            params.append(service_id)
        query += " ORDER BY relationship_id"
        with self._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["relationship"] = json.loads(item.pop("relationship_json"))
            result.append(item)
        return result

    def list_person_position_history(self, identity_key: str) -> list[dict]:
        """List immutable role observations for one conservative person identity key."""
        if not isinstance(identity_key, str) or not identity_key.strip():
            raise ValueError("A person identity key is required")
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT h.position_id,h.identity_key,h.relationship_id,h.company_id,
                          c.name AS company_name,c.website AS company_website,
                          h.role_title,h.role_status,h.role_start_date,h.role_end_date,
                          h.role_verified_at,h.source_url,h.source_excerpt,h.observed_at,
                          h.review_status,h.qualification_effect
                   FROM person_position_history h
                   JOIN companies c ON c.company_id=h.company_id
                   WHERE h.identity_key=? ORDER BY h.observed_at,h.position_id""",
                (identity_key.strip(),),
            ).fetchall()
        return [dict(row) for row in rows]

    def save_github_ecosystem_observation(self, company_id: str, observation: dict) -> int:
        """Persist raw GitHub ecosystem facts without converting contributors into employees."""
        from bd_master.research.commercial_intelligence import validate_source_url
        if not isinstance(observation, dict) or observation.get("record_type") != "GITHUB_ECOSYSTEM_RESEARCH":
            raise ValueError("A GitHub ecosystem research observation is required")
        source_url = validate_source_url(observation.get("official_link_source_url"))
        observed = _normalize_aware_utc_timestamp(observation.get("observed_at"), "observed_at")
        official = observation.get("official_website")
        if not isinstance(official, str) or not isinstance(company_id, str) or not company_id:
            raise ValueError("Company identity and official website are required")
        official_host = (urlparse(official).hostname or "").lower().removeprefix("www.")
        source_host = (urlparse(source_url).hostname or "").lower().removeprefix("www.")
        if urlparse(official).scheme != "https" or source_host != official_host:
            raise ValueError("GitHub organisation link must be evidenced by the recorded official homepage")
        inserted = 0
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            company = connection.execute(
                "SELECT website FROM companies WHERE company_id=?", (company_id,)
            ).fetchone()
            if company is None:
                raise KeyError(f"Unknown company: {company_id}")
            if company["website"] != official:
                raise ValueError("GitHub research official website does not match the stored company")
            for item in observation.get("observations", []):
                org_url = item.get("github_org_url") if isinstance(item, dict) else None
                parsed = urlparse(org_url or "")
                if (parsed.scheme != "https" or parsed.hostname != "github.com"
                        or parsed.username or parsed.password or parsed.query or parsed.fragment):
                    raise ValueError("GitHub organisation URL must be a public github.com URL")
                cursor = connection.execute(
                    """INSERT OR IGNORE INTO github_ecosystem_observations(
                       company_id,github_org_url,official_link_source_url,observed_at,
                       observation_json,review_status,qualification_effect
                       ) VALUES(?,?,?,?,?,'UNREVIEWED','NONE')""",
                    (company_id, org_url, source_url, observed, json.dumps({
                        **observation, "observation": item,
                    }, sort_keys=True)),
                )
                if cursor.rowcount:
                    inserted += 1
                    connection.execute(
                        """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                           VALUES(?,?,?,?,?)""",
                        (company_id, "github_ecosystem_candidate_saved", "research_automation",
                         json.dumps({"observation_id": cursor.lastrowid, "github_org_url": org_url,
                                     "review_status": "UNREVIEWED", "qualification_effect": "NONE"}), now),
                    )
        return inserted

    def list_github_ecosystem_observations(self, company_id: str) -> list[dict]:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT observation_id,company_id,github_org_url,official_link_source_url,
                          observed_at,observation_json,review_status,qualification_effect
                   FROM github_ecosystem_observations WHERE company_id=? ORDER BY observation_id""",
                (company_id,),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["observation"] = json.loads(item.pop("observation_json"))
            result.append(item)
        return result

    def save_contact_channel_candidates(
        self, company_id: str, channels: list[dict], actor: str = "research_automation",
    ) -> int:
        """Persist only explicitly published public business channels; never invent a route."""
        from bd_master.research.commercial_intelligence import (
            CONTACT_CHANNEL_TYPES, CONTACT_VERIFICATION_STATES, validate_source_url,
        )
        if not isinstance(channels, list) or not isinstance(actor, str) or not actor.strip():
            raise ValueError("A channel list and actor label are required")
        inserted = 0
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            company = connection.execute(
                "SELECT company_id,website FROM companies WHERE company_id=?", (company_id,)
            ).fetchone()
            if company is None:
                raise KeyError(f"Unknown company: {company_id}")
            official = urlparse(company["website"])
            if (official.scheme != "https" or not official.hostname
                    or official.username or official.password or official.port not in (None, 443)):
                raise ValueError("Recorded company website must be standard-port HTTPS")
            official_host = official.hostname.lower().removeprefix("www.").rstrip(".")
            for channel in channels:
                if not isinstance(channel, dict):
                    raise ValueError("Each contact channel must be an object")
                kind, value = channel.get("channel_type"), channel.get("channel_value")
                if kind not in CONTACT_CHANNEL_TYPES or not isinstance(value, str) or not value.strip():
                    raise ValueError("A supported channel type and explicit channel value are required")
                source_url = validate_source_url(channel.get("source_url"))
                source_host = (urlparse(source_url).hostname or "").lower().removeprefix("www.").rstrip(".")
                if source_host != official_host and not source_host.endswith("." + official_host):
                    raise ValueError("Contact channel source must remain on the recorded official website")
                excerpt = channel.get("source_excerpt")
                if not isinstance(excerpt, str) or not excerpt.strip() or len(excerpt) > 4000:
                    raise ValueError("Exact source excerpt is required")
                verification = channel.get("verification_status", "UNVERIFIED")
                if verification not in CONTACT_VERIFICATION_STATES:
                    raise ValueError("Unsupported contact-channel verification state")
                observed = _normalize_aware_utc_timestamp(channel.get("first_observed_at", now), "first_observed_at")
                verified = _normalize_aware_utc_timestamp(channel.get("last_verified_at", now), "last_verified_at")
                relationship_id = channel.get("relationship_id")
                if relationship_id is not None and connection.execute(
                    "SELECT 1 FROM person_relationships WHERE relationship_id=? AND company_id=?",
                    (relationship_id, company_id),
                ).fetchone() is None:
                    raise ValueError("Contact channel relationship must belong to the same company")
                payload = {**channel, "review_status": "UNREVIEWED", "qualification_effect": "NONE"}
                cursor = connection.execute(
                    """INSERT OR IGNORE INTO contact_channels(
                       company_id,relationship_id,channel_type,channel_value,source_url,source_excerpt,
                       verification_status,first_observed_at,last_verified_at,review_status,
                       qualification_effect,channel_json
                       ) VALUES(?,?,?,?,?,?,?,?,?,'UNREVIEWED','NONE',?)""",
                    (company_id, relationship_id, kind, value.strip(), source_url, excerpt.strip(),
                     verification, observed, verified, json.dumps(payload, sort_keys=True)),
                )
                if cursor.rowcount:
                    inserted += 1
                    connection.execute(
                        """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                           VALUES(?,?,?,?,?)""",
                        (company_id, "contact_channel_candidate_saved", actor.strip(),
                         json.dumps({"channel_id": cursor.lastrowid, "channel_type": kind,
                                     "source_url": source_url, "verification_status": verification,
                                     "qualification_effect": "NONE"}), now),
                    )
        return inserted

    def list_contact_channel_candidates(self, company_id: str) -> list[dict]:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT channel_id,company_id,relationship_id,channel_type,channel_value,
                          source_url,source_excerpt,verification_status,first_observed_at,
                          last_verified_at,review_status,qualification_effect,channel_json
                   FROM contact_channels WHERE company_id=? ORDER BY channel_id""",
                (company_id,),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["channel"] = json.loads(item.pop("channel_json"))
            result.append(item)
        return result

    def save_procurement_candidate(self, candidate: dict, actor: str = "research_automation") -> int:
        """Persist a procurement observation without satisfying qualification gates."""
        from bd_master.research.commercial_intelligence import build_procurement_candidate
        if not isinstance(candidate, dict) or not isinstance(actor, str) or not actor.strip():
            raise ValueError("A procurement candidate and actor label are required")
        opportunity_type = candidate.get("opportunity_type")
        if opportunity_type is not None:
            from bd_master.research.commercial_intelligence import OPPORTUNITY_TO_SERVICE
            if OPPORTUNITY_TO_SERVICE.get(opportunity_type) != candidate.get("service_id"):
                raise ValueError("Procurement opportunity type must belong to the selected service")
        normalized = build_procurement_candidate(
            company_id=candidate.get("company_id"),
            service_id=candidate.get("service_id"),
            title=candidate.get("title") or candidate.get("procurement_title"),
            procurement_status=candidate.get("procurement_status"),
            source_url=candidate.get("source_url"),
            excerpt=candidate.get("excerpt") or candidate.get("supporting_excerpt"),
            observed_at=candidate.get("observed_at") or candidate.get("last_verified_at"),
            publication_date=candidate.get("publication_date"),
            buyer_entity=candidate.get("buyer_entity"),
            requested_deliverables=candidate.get("requested_deliverables"),
            budget_amount=candidate.get("budget_amount"),
            budget_currency=candidate.get("budget_currency"),
            budget_status=candidate.get("budget_status"),
            submission_deadline=candidate.get("submission_deadline"),
            external_provider_required=candidate.get("external_provider_required"),
            source_verified=candidate.get("source_verified", candidate.get("source_attribution_verified", False)),
            company_attribution_verified=candidate.get("company_attribution_verified", candidate.get("source_attribution_verified", False)),
            service_attribution_verified=candidate.get("service_attribution_verified", candidate.get("source_attribution_verified", False)),
        )
        opportunity_type = candidate.get("opportunity_type")
        if opportunity_type is not None:
            from bd_master.research.commercial_intelligence import OPPORTUNITY_TO_SERVICE
            if OPPORTUNITY_TO_SERVICE.get(opportunity_type) != normalized["service_id"]:
                raise ValueError("Procurement opportunity type must belong to the selected service")
            normalized["opportunity_type"] = opportunity_type
        for optional_key in ("source_domain", "source_domain_is_company_domain",
                             "source_domain_allowlisted", "search_result_title", "search_result_snippet"):
            if optional_key in candidate:
                normalized[optional_key] = candidate[optional_key]
        now = datetime.now(timezone.utc).isoformat()
        company_id = normalized["company_id"]
        with self._connect() as connection:
            if connection.execute("SELECT 1 FROM companies WHERE company_id=?", (company_id,)).fetchone() is None:
                raise KeyError(f"Unknown company: {company_id}")
            cursor = connection.execute(
                """INSERT OR IGNORE INTO procurement_events(
                   company_id,service_id,procurement_title,procurement_type,procurement_status,
                   buying_intent_class,buyer_entity,requested_deliverables,external_provider_required,
                   budget_amount,budget_currency,budget_status,submission_deadline,source_url,
                   supporting_excerpt,publication_date,last_verified_at,source_attribution_verified,
                   review_status,qualification_effect,procurement_json
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?, 'UNREVIEWED','NONE',?)""",
                (company_id, normalized["service_id"], normalized["title"],
                 candidate.get("procurement_type", "UNCLASSIFIED"), normalized["procurement_status"],
                 normalized["buying_intent_class"], normalized["buyer_entity"],
                 normalized["requested_deliverables"],
                 None if normalized["external_provider_required"] is None else int(normalized["external_provider_required"]),
                 normalized["budget_amount"], normalized["budget_currency"], normalized["budget_status"],
                 normalized["submission_deadline"], normalized["source_url"],
                 normalized["supporting_excerpt"], normalized["publication_date"],
                 normalized["last_verified_at"], int(normalized["source_attribution_verified"]),
                 json.dumps(normalized, sort_keys=True)),
            )
            if cursor.rowcount:
                procurement_id = int(cursor.lastrowid)
                connection.execute(
                    """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                       VALUES(?,?,?,?,?)""",
                    (company_id, "procurement_candidate_saved", actor.strip(),
                     json.dumps({"procurement_id": procurement_id,
                                 "service_id": normalized["service_id"],
                                 "procurement_status": normalized["procurement_status"],
                                 "buying_intent_class": normalized["buying_intent_class"],
                                 "source_url": normalized["source_url"],
                                 "qualification_effect": "NONE"}), now),
                )
                return procurement_id
            row = connection.execute(
                """SELECT procurement_id FROM procurement_events
                   WHERE company_id=? AND service_id=? AND source_url=? AND procurement_title=?""",
                (company_id, normalized["service_id"], normalized["source_url"], normalized["title"]),
            ).fetchone()
            return int(row["procurement_id"])

    def list_procurement_candidates(self, company_id: str, service_id: str | None = None) -> list[dict]:
        query = """SELECT procurement_id,company_id,service_id,procurement_title,procurement_type,
                          procurement_status,buying_intent_class,buyer_entity,requested_deliverables,
                          external_provider_required,budget_amount,budget_currency,budget_status,
                          submission_deadline,source_url,supporting_excerpt,publication_date,
                          last_verified_at,source_attribution_verified,review_status,
                          qualification_effect,procurement_json
                   FROM procurement_events WHERE company_id=?"""
        params: list[str] = [company_id]
        if service_id is not None:
            query += " AND service_id=?"
            params.append(service_id)
        query += " ORDER BY procurement_id"
        with self._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["procurement"] = json.loads(item.pop("procurement_json"))
            result.append(item)
        return result

    def save_commercial_signal_candidate(self, candidate: dict, actor: str = "research_automation") -> int:
        """Persist a raw event and its interpretation separately from qualification evidence."""
        from bd_master.research.commercial_intelligence import (
            SERVICE_IDS, SIGNAL_TYPES, validate_source_url,
        )
        if not isinstance(candidate, dict) or not isinstance(actor, str) or not actor.strip():
            raise ValueError("A commercial signal and actor label are required")
        company_id = candidate.get("company_id")
        service_id = candidate.get("service_id")
        signal_type = candidate.get("signal_type")
        if service_id not in SERVICE_IDS or signal_type not in SIGNAL_TYPES:
            raise ValueError("Unsupported service or signal type")
        source_url = validate_source_url(candidate.get("source_url"))
        excerpt = candidate.get("source_excerpt")
        interpretation = candidate.get("interpretation")
        if not all(isinstance(value, str) and value.strip() for value in (excerpt, interpretation)):
            raise ValueError("Exact source excerpt and interpretation are required")
        observed = _normalize_aware_utc_timestamp(candidate.get("observed_at"), "observed_at")
        event_time = candidate.get("event_time")
        if event_time is not None:
            event_time = _normalize_aware_utc_timestamp(event_time, "event_time")
        attribution = candidate.get("entity_attribution", "UNVERIFIED")
        if attribution not in {"UNVERIFIED", "COMPANY_VERIFIED", "PROJECT_VERIFIED"}:
            raise ValueError("Unsupported entity attribution")
        payload = {**candidate, "review_status": "UNREVIEWED", "qualification_effect": "NONE"}
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            if connection.execute("SELECT 1 FROM companies WHERE company_id=?", (company_id,)).fetchone() is None:
                raise KeyError(f"Unknown company: {company_id}")
            cursor = connection.execute(
                """INSERT OR IGNORE INTO commercial_signals(
                   company_id,service_id,signal_type,event_time,observed_at,source_url,
                   source_excerpt,entity_attribution,interpretation,review_status,
                   qualification_effect,signal_json
                   ) VALUES(?,?,?,?,?,?,?,?,?,'UNREVIEWED','NONE',?)""",
                (company_id, service_id, signal_type, event_time, observed, source_url,
                 excerpt.strip(), attribution, interpretation.strip(), json.dumps(payload, sort_keys=True)),
            )
            if cursor.rowcount:
                signal_id = int(cursor.lastrowid)
                connection.execute(
                    """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                       VALUES(?,?,?,?,?)""",
                    (company_id, "commercial_signal_candidate_saved", actor.strip(),
                     json.dumps({"signal_record_id": signal_id, "service_id": service_id,
                                 "signal_type": signal_type, "source_url": source_url,
                                 "entity_attribution": attribution, "qualification_effect": "NONE"}), now),
                )
                return signal_id
            row = connection.execute(
                """SELECT signal_record_id FROM commercial_signals
                   WHERE company_id=? AND service_id=? AND signal_type=? AND source_url=? AND source_excerpt=?""",
                (company_id, service_id, signal_type, source_url, excerpt.strip()),
            ).fetchone()
            return int(row["signal_record_id"])

    def list_commercial_signal_candidates(self, company_id: str) -> list[dict]:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT signal_record_id,company_id,service_id,signal_type,event_time,observed_at,
                          source_url,source_excerpt,entity_attribution,interpretation,review_status,
                          qualification_effect,signal_json
                   FROM commercial_signals WHERE company_id=? ORDER BY signal_record_id""",
                (company_id,),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["signal"] = json.loads(item.pop("signal_json"))
            result.append(item)
        return result

    def save_provider_relationship_candidate(self, candidate: dict, actor: str = "research_automation") -> int:
        """Persist provider evidence without treating the account as automatically lost."""
        from bd_master.research.commercial_intelligence import (
            PROVIDER_STATES, SERVICE_IDS, validate_source_url,
        )
        if not isinstance(candidate, dict) or not isinstance(actor, str) or not actor.strip():
            raise ValueError("A provider candidate and actor label are required")
        company_id = candidate.get("company_id")
        service_id = candidate.get("service_id")
        if service_id not in SERVICE_IDS or candidate.get("agreement_status") not in PROVIDER_STATES - {"NO_PROVIDER_FOUND"}:
            raise ValueError("A provider relationship requires an identified provider and supported service/status")
        provider_name = candidate.get("provider_name")
        provider_service = candidate.get("provider_service")
        excerpt = candidate.get("source_excerpt")
        if not all(isinstance(value, str) and value.strip() for value in (provider_name, provider_service, excerpt)):
            raise ValueError("Provider name, service and exact source excerpt are required")
        source_url = validate_source_url(candidate.get("source_url"))
        verified = _normalize_aware_utc_timestamp(candidate.get("last_verified_at"), "last_verified_at")
        start = candidate.get("agreement_start")
        end = candidate.get("agreement_end")
        if start is not None:
            start = _normalize_aware_utc_timestamp(start, "agreement_start")
        if end is not None:
            end = _normalize_aware_utc_timestamp(end, "agreement_end")
        payload = {**candidate, "review_status": "UNREVIEWED", "qualification_effect": "NONE"}
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            if connection.execute("SELECT 1 FROM companies WHERE company_id=?", (company_id,)).fetchone() is None:
                raise KeyError(f"Unknown company: {company_id}")
            cursor = connection.execute(
                """INSERT OR IGNORE INTO provider_relationships(
                   company_id,service_id,provider_name,provider_service,agreement_status,
                   agreement_start,agreement_end,source_url,source_excerpt,last_verified_at,
                   review_status,qualification_effect,provider_json
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,'UNREVIEWED','NONE',?)""",
                (company_id, service_id, provider_name.strip(), provider_service.strip(),
                 candidate["agreement_status"], start, end, source_url, excerpt.strip(),
                 verified, json.dumps(payload, sort_keys=True)),
            )
            if cursor.rowcount:
                provider_id = int(cursor.lastrowid)
                connection.execute(
                    """INSERT INTO audit_events(entity_id,action,actor,details_json,occurred_at)
                       VALUES(?,?,?,?,?)""",
                    (company_id, "provider_relationship_candidate_saved", actor.strip(),
                     json.dumps({"provider_id": provider_id, "service_id": service_id,
                                 "provider_name": provider_name.strip(),
                                 "agreement_status": candidate["agreement_status"],
                                 "source_url": source_url, "qualification_effect": "NONE"}), now),
                )
                return provider_id
            row = connection.execute(
                """SELECT provider_id FROM provider_relationships
                   WHERE company_id=? AND service_id=? AND provider_name=? AND source_url=?""",
                (company_id, service_id, provider_name.strip(), source_url),
            ).fetchone()
            return int(row["provider_id"])

    def list_provider_relationship_candidates(self, company_id: str) -> list[dict]:
        with self._connect() as connection:
            rows = connection.execute(
                """SELECT provider_id,company_id,service_id,provider_name,provider_service,
                          agreement_status,agreement_start,agreement_end,source_url,source_excerpt,
                          last_verified_at,review_status,qualification_effect,provider_json
                   FROM provider_relationships WHERE company_id=? ORDER BY provider_id""",
                (company_id,),
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["provider"] = json.loads(item.pop("provider_json"))
            result.append(item)
        return result

    def list_audit_events(self, entity_id: str | None = None) -> list[dict]:
        query = "SELECT entity_id,action,actor,details_json,occurred_at FROM audit_events"
        params: tuple = ()
        if entity_id is not None:
            query += " WHERE entity_id=?"
            params = (entity_id,)
        query += " ORDER BY event_id"
        with self._connect() as connection:
            rows = connection.execute(query, params).fetchall()
        return [dict(row) for row in rows]
