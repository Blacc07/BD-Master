"""Persisted maker-authored review requests and checker decisions."""
from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import datetime, timezone
from uuid import uuid4

from bd_master.auth.entra import ReviewerAuthorizationError, ReviewerPrincipal, authorize_reviewer
from bd_master.auth.policy import MAKER_CHECKER_OPERATIONS, REVIEW_OPERATION_CAPABILITIES
from bd_master.auth.transactions import execute_protected_review_transaction
from bd_master.database.repository import SQLiteRepository


_PAYLOAD_FIELDS = {
    "crypto_payment_corroboration.review": (
        {"company_id", "corroboration_id", "decision"},
        {"company_id", "corroboration_id", "decision", "claim_index", "published_at",
         "method", "evidence_confidence", "metric_value", "notes"},
    ),
    "hft_corroboration.review": (
        {"company_id", "corroboration_id", "decision"},
        {"company_id", "corroboration_id", "decision", "claim_category",
         "metric_name", "metric_value", "method", "evidence_confidence", "notes"},
    ),
    "payment_claim.review": (
        {"company_id", "claim_id", "decision"},
        {"company_id", "claim_id", "decision", "metric_name", "metric_value",
         "evidence_claim", "observed_at", "method", "evidence_confidence", "notes"},
    ),
    "reviewed_metric.create": (
        {"company_id", "pipeline", "metric_name", "value", "source_url",
         "observed_at", "method"},
        {"company_id", "pipeline", "metric_name", "value", "source_url",
         "observed_at", "method"},
    ),
    "evidence.create": (
        {"company_id", "pipeline", "source_name", "source_url", "claim",
         "excerpt", "observed_at", "confidence"},
        {"company_id", "pipeline", "source_name", "source_url", "claim",
         "excerpt", "observed_at", "confidence"},
    ),
    "signal.promote": (
        {"signal_id", "company_name", "website", "first_party_evidence_url",
         "first_party_evidence_excerpt"},
        {"signal_id", "company_name", "website", "first_party_evidence_url",
         "first_party_evidence_excerpt", "country"},
    ),
    "first_party_verification.review": (
        {"company_id", "assessment_id", "decision"},
        {"company_id", "assessment_id", "decision", "notes"},
    ),
    "hft_independent_evidence.review": (
        {"company_id", "pipeline", "claim", "source_url", "notes"},
        {"company_id", "pipeline", "claim", "source_url", "notes"},
    ),
    "public_contact.review": (
        {"company_id", "candidate_id", "decision", "notes"},
        {"company_id", "candidate_id", "decision", "notes"},
    ),
    "contact.create": (
        {"company_id", "full_name", "role", "source_url", "publicly_listed", "notes"},
        {"company_id", "full_name", "role", "source_url", "publicly_listed", "email", "notes"},
    ),
}
_SUPPORTED = frozenset(_PAYLOAD_FIELDS)
_CHECKER_CONFIRMATIONS = {
    "hft_independent_evidence.review": frozenset({
        "company_attribution_confirmed", "claim_attribution_confirmed",
        "source_independence_confirmed",
    }),
    "first_party_verification.review": frozenset({
        "source_identity_confirmed", "claim_attribution_confirmed",
    }),
    "hft_corroboration.review": frozenset({
        "company_attribution_confirmed", "activity_claim_attribution_confirmed",
        "independent_publisher_confirmed",
    }),
    "crypto_payment_corroboration.review": frozenset({
        "company_attribution_confirmed", "period_match_confirmed",
        "independent_publisher_confirmed", "publication_date_confirmed",
    }),
}


def _validate_payload(operation: str, payload: Mapping[str, object]) -> None:
    if operation == "crypto_payment_corroboration.review":
        if not isinstance(payload.get("company_id"), str) or not payload["company_id"].strip():
            raise ValueError("company_id must be non-empty text")
        candidate_id = payload.get("corroboration_id")
        if isinstance(candidate_id, bool) or not isinstance(candidate_id, int) or candidate_id < 1:
            raise ValueError("corroboration_id must be a positive integer")
        decision = payload.get("decision")
        if decision not in {"APPROVE_AS_METRIC", "REJECT"}:
            raise ValueError("Crypto payment corroboration decision is invalid")
        if "notes" in payload and not isinstance(payload["notes"], str):
            raise ValueError("Crypto payment corroboration notes must be text")
        if decision == "APPROVE_AS_METRIC":
            claim_index = payload.get("claim_index")
            if isinstance(claim_index, bool) or not isinstance(claim_index, int) or claim_index < 0:
                raise ValueError("claim_index must be a non-negative integer")
            confidence = payload.get("evidence_confidence")
            if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
                raise ValueError("evidence_confidence must be between zero and one")
            metric_value = payload.get("metric_value")
            if isinstance(metric_value, bool) or not isinstance(metric_value, (int, float)) or not 0 <= metric_value <= 100:
                raise ValueError("metric_value must be a separately assessed score from zero to one hundred")
            if not isinstance(payload.get("method"), str) or not payload["method"].strip():
                raise ValueError("method must be non-empty text")
            if not isinstance(payload.get("published_at"), str) or not payload["published_at"].strip():
                raise ValueError("published_at must be non-empty ISO-8601 text")
    elif operation == "hft_corroboration.review":
        if not isinstance(payload.get("company_id"), str) or not payload["company_id"].strip():
            raise ValueError("company_id must be non-empty text")
        candidate_id = payload.get("corroboration_id")
        if isinstance(candidate_id, bool) or not isinstance(candidate_id, int) or candidate_id < 1:
            raise ValueError("corroboration_id must be a positive integer")
        decision = payload.get("decision")
        if decision not in {"APPROVE_AS_EVIDENCE", "REJECT"}:
            raise ValueError("HFT corroboration decision is invalid")
        if "notes" in payload and not isinstance(payload["notes"], str):
            raise ValueError("HFT corroboration notes must be text")
        if decision == "APPROVE_AS_EVIDENCE":
            if payload.get("claim_category") not in {
                "MARKET_MAKING", "HIGH_FREQUENCY_OR_PROPRIETARY_TRADING",
                "INSTITUTIONAL_MARKET_ACTIVITY",
            }:
                raise ValueError("HFT corroboration category is invalid")
            category_metrics = {
                "MARKET_MAKING": {"liquidity_and_trading_activity", "market_quality_need"},
                "HIGH_FREQUENCY_OR_PROPRIETARY_TRADING": {"liquidity_and_trading_activity", "market_quality_need"},
                "INSTITUTIONAL_MARKET_ACTIVITY": {"professional_maturity"},
            }
            if payload.get("metric_name") not in category_metrics[payload["claim_category"]]:
                raise ValueError("HFT corroboration metric does not match the selected activity claim")
            metric_value = payload.get("metric_value")
            if isinstance(metric_value, bool) or not isinstance(metric_value, (int, float)) or not 0 <= metric_value <= 100:
                raise ValueError("metric_value must be between zero and one hundred")
            confidence = payload.get("evidence_confidence")
            if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
                raise ValueError("evidence_confidence must be between zero and one")
            if not isinstance(payload.get("method"), str) or not payload["method"].strip():
                raise ValueError("method must be non-empty text")
    elif operation == "payment_claim.review":
        if not isinstance(payload.get("company_id"), str) or not payload["company_id"].strip():
            raise ValueError("company_id must be non-empty text")
        claim_id = payload.get("claim_id")
        if isinstance(claim_id, bool) or not isinstance(claim_id, int) or claim_id < 1:
            raise ValueError("claim_id must be a positive integer")
        decision = payload.get("decision")
        if decision not in {"APPROVE_AS_METRIC", "REJECT"}:
            raise ValueError("Payment claim review decision is invalid")
        if "notes" in payload and not isinstance(payload["notes"], str):
            raise ValueError("Payment claim review notes must be text")
        if decision == "APPROVE_AS_METRIC":
            if payload.get("metric_name") not in {"crypto_payment_fit", "expansion_and_adoption"}:
                raise ValueError("First-party payment claims cannot directly establish payment_activity")
            if payload.get("evidence_claim") not in {
                "crypto_payment_product_or_infrastructure", "payment_platform_or_checkout_activity",
                "crypto_payment_integration_intent", "business_customer_or_merchant_focus",
            }:
                raise ValueError("Payment claim evidence type is invalid")
            metric_value = payload.get("metric_value")
            if isinstance(metric_value, bool) or not isinstance(metric_value, (int, float)) or not 0 <= metric_value <= 100:
                raise ValueError("metric_value must be between zero and one hundred")
            confidence = payload.get("evidence_confidence")
            if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
                raise ValueError("evidence_confidence must be between zero and one")
            for field in ("observed_at", "method"):
                if not isinstance(payload.get(field), str) or not payload[field].strip():
                    raise ValueError(f"{field} must be non-empty text")
    elif operation == "reviewed_metric.create":
        from bd_master.database.repository import PIPELINE_DIMENSIONS
        if not isinstance(payload.get("company_id"), str) or not payload["company_id"].strip():
            raise ValueError("company_id must be non-empty text")
        pipeline = payload.get("pipeline")
        if pipeline not in PIPELINE_DIMENSIONS:
            raise ValueError("Commercial metric pipeline is invalid")
        if payload.get("metric_name") not in PIPELINE_DIMENSIONS[pipeline]:
            raise ValueError("Commercial metric is not supported for the selected pipeline")
        if pipeline == "crypto_payments" and payload.get("metric_name") == "payment_activity":
            raise ValueError("Payment activity requires independent external corroboration")
        value = payload.get("value")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 100:
            raise ValueError("Commercial metric value must be between zero and one hundred")
        for field in ("source_url", "observed_at", "method"):
            if not isinstance(payload.get(field), str) or not payload[field].strip():
                raise ValueError(f"{field} must be non-empty text")
        from bd_master.auth.review_mutations import _safe_public_https_url
        _safe_public_https_url(payload["source_url"], "Metric source URL")
    elif operation == "evidence.create":
        for field in ("company_id", "source_name", "source_url", "claim", "excerpt", "observed_at"):
            value = payload.get(field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be non-empty text")
        from bd_master.auth.review_mutations import _safe_public_https_url
        _safe_public_https_url(payload["source_url"], "Evidence source URL")
        if payload.get("pipeline") not in {"market_making_hft", "crypto_payments"}:
            raise ValueError("Evidence pipeline is invalid")
        shared_claims = {
            "market_expansion_activity", "operational_business", "commercial_capacity",
            "retail_only_signal", "consumer_only_signal", "unsupported_entity",
        }
        pipeline_claims = (
            shared_claims | {
                "market_making_or_hft_activity", "market_making_activity", "hft_activity",
                "cex_dex_liquidity_management", "institutional_or_professional_presence",
                "market_quality_need", "company_exchange_symbol_attribution",
            }
            if payload["pipeline"] == "market_making_hft"
            else shared_claims | {
                "crypto_payment_product_or_infrastructure",
                "business_customer_or_merchant_focus",
            }
        )
        if payload.get("claim") not in pipeline_claims:
            raise ValueError("Evidence claim is not recognized for the selected pipeline")
        confidence = payload.get("confidence")
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
            raise ValueError("Evidence confidence must be between zero and one")
    elif operation == "signal.promote":
        for field in ("signal_id", "company_name", "website",
                      "first_party_evidence_url", "first_party_evidence_excerpt"):
            value = payload.get(field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be non-empty text")
        if payload.get("country") is not None and not isinstance(payload.get("country"), str):
            raise ValueError("country must be text or null")
        from bd_master.auth.review_mutations import _safe_public_https_url
        website_parts = _safe_public_https_url(payload["website"], "Company website")
        evidence_parts = _safe_public_https_url(
            payload["first_party_evidence_url"], "First-party evidence URL",
        )
        website_host = website_parts.hostname.lower().removeprefix("www.")
        evidence_host = evidence_parts.hostname.lower().removeprefix("www.")
        if evidence_host != website_host and not evidence_host.endswith("." + website_host):
            raise ValueError("First-party evidence must be hosted on the company's website domain")
    elif operation == "first_party_verification.review":
        if not isinstance(payload.get("company_id"), str) or not payload["company_id"].strip():
            raise ValueError("company_id must be non-empty text")
        assessment_id = payload.get("assessment_id")
        if isinstance(assessment_id, bool) or not isinstance(assessment_id, int) or assessment_id < 1:
            raise ValueError("assessment_id must be a positive integer")
        if payload.get("decision") not in {"APPROVE_AS_EVIDENCE", "REJECT"}:
            raise ValueError("first-party review decision is invalid")
        if "notes" in payload and not isinstance(payload["notes"], str):
            raise ValueError("notes must be text")
    elif operation == "hft_independent_evidence.review":
        if not isinstance(payload.get("company_id"), str) or not payload["company_id"].strip():
            raise ValueError("company_id must be non-empty text")
        if payload.get("pipeline") != "market_making_hft":
            raise ValueError("HFT independent review requires the market_making_hft pipeline")
        if payload.get("claim") not in {
            "company_exchange_account_control", "verified_company_trading_activity",
        }:
            raise ValueError("HFT independent review claim is invalid")
        if not isinstance(payload.get("source_url"), str) or not isinstance(payload.get("notes"), str):
            raise ValueError("source_url and notes must be text")
        if len(payload["notes"].strip()) < 20:
            raise ValueError("HFT independent review notes must contain at least 20 characters")
        from bd_master.auth.review_mutations import _safe_public_https_url
        _safe_public_https_url(payload["source_url"], "Independent evidence source URL")
    elif operation == "public_contact.review":
        if not isinstance(payload.get("company_id"), str) or not payload["company_id"].strip():
            raise ValueError("company_id must be non-empty text")
        candidate_id = payload.get("candidate_id")
        if isinstance(candidate_id, bool) or not isinstance(candidate_id, int) or candidate_id < 1:
            raise ValueError("candidate_id must be a positive integer")
        if payload.get("decision") not in {"APPROVE_AS_CONTACT", "REJECT"}:
            raise ValueError("public contact review decision is invalid")
        if not isinstance(payload.get("notes"), str):
            raise ValueError("public contact review notes must be text")
    elif operation == "contact.create":
        for field, limit in (("company_id", 128), ("full_name", 256), ("role", 256), ("notes", 2000)):
            value = payload.get(field)
            if not isinstance(value, str) or not value.strip() or len(value) > limit:
                raise ValueError(f"{field} must be bounded non-empty text")
        if payload.get("publicly_listed") is not True:
            raise ValueError("Only explicitly publicly listed professional contacts may be created")
        if "email" in payload and payload["email"] is not None:
            email = payload["email"]
            if (not isinstance(email, str) or len(email) > 254 or "@" not in email
                    or any(char.isspace() for char in email)):
                raise ValueError("email must be an explicitly sourced address or null")
        from bd_master.auth.review_mutations import _safe_public_https_url
        _safe_public_https_url(payload.get("source_url"), "Public contact source URL")
    elif operation == "hft_corroboration.review":
        if not isinstance(payload.get("company_id"), str) or not payload["company_id"].strip():
            raise ValueError("company_id must be non-empty text")
        candidate_id = payload.get("corroboration_id")
        if isinstance(candidate_id, bool) or not isinstance(candidate_id, int) or candidate_id < 1:
            raise ValueError("corroboration_id must be a positive integer")
        if payload.get("decision") not in {"APPROVE_AS_EVIDENCE", "REJECT"}:
            raise ValueError("HFT corroboration review decision is invalid")
        for field in ("company_attribution_confirmed", "activity_claim_attribution_confirmed", "independent_publisher_confirmed"):
            if field in payload and not isinstance(payload[field], bool):
                raise ValueError(f"{field} must be boolean")
        if payload["decision"] == "APPROVE_AS_EVIDENCE" and any(
            payload.get(field) is not True for field in (
                "company_attribution_confirmed", "activity_claim_attribution_confirmed",
                "independent_publisher_confirmed",
            )
        ):
            raise ValueError("HFT approval requires company, claim and independent-publisher confirmations")
        if "notes" in payload and not isinstance(payload["notes"], str):
            raise ValueError("notes must be text")
        if payload["decision"] == "APPROVE_AS_EVIDENCE":
            if payload.get("claim_category") not in {
                "MARKET_MAKING", "HIGH_FREQUENCY_OR_PROPRIETARY_TRADING",
                "INSTITUTIONAL_MARKET_ACTIVITY",
            }:
                raise ValueError("HFT claim category is invalid")
            for field in ("metric_name", "method"):
                if not isinstance(payload.get(field), str) or not payload[field].strip():
                    raise ValueError(f"{field} must be non-empty text")
            for field, low, high in (("metric_value", 0, 100), ("evidence_confidence", 0, 1)):
                value = payload.get(field)
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
                    raise ValueError(f"{field} is outside its permitted range")


def _lookup(connection, principal_id):
    row = connection.execute(
        """SELECT issuer,subject,tenant_id,enabled,updated_at
           FROM reviewer_principals WHERE issuer=? AND subject=?""",
        principal_id,
    ).fetchone()
    if row is None:
        return None
    grants = connection.execute(
        """SELECT capability FROM reviewer_capabilities
           WHERE issuer=? AND subject=? ORDER BY capability""",
        principal_id,
    ).fetchall()
    return {
        "issuer": row["issuer"], "subject": row["subject"],
        "tenant_id": row["tenant_id"], "enabled": row["enabled"] == 1,
        "updated_at": row["updated_at"],
        "capabilities": frozenset(item["capability"] for item in grants),
    }


def create_review_action_request(
    repository: SQLiteRepository,
    maker: ReviewerPrincipal,
    *,
    operation: str,
    payload: Mapping[str, object],
    notes: str = "",
    idempotency_key: str,
) -> dict:
    """Persist an immutable maker proposal; never perform the review mutation."""
    if not isinstance(maker, ReviewerPrincipal):
        raise ReviewerAuthorizationError("An authenticated maker principal is required")
    if operation not in _SUPPORTED or operation not in MAKER_CHECKER_OPERATIONS:
        raise ReviewerAuthorizationError("Review request operation is not supported")
    if not isinstance(payload, Mapping) or not isinstance(notes, str) or len(notes) > 2000:
        raise ValueError("Review request payload or notes are invalid")
    required_fields, allowed_fields = _PAYLOAD_FIELDS[operation]
    if not required_fields.issubset(payload) or not set(payload).issubset(allowed_fields):
        raise ValueError("Review request payload has missing or unsupported fields")
    if any(key in payload for key in (
        "maker_subject", "maker_issuer", "maker_principal_id",
        "review_request_id", "idempotency_key",
    )):
        raise ValueError("Review request payload contains reserved fields")
    _validate_payload(operation, payload)
    try:
        serialized = json.dumps(dict(payload), sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError):
        raise ValueError("Review request payload must contain finite JSON values") from None
    if len(serialized.encode("utf-8")) > 16_384:
        raise ValueError("Review request payload exceeds the 16 KiB limit")

    request_id = str(uuid4())
    now = datetime.now(timezone.utc).isoformat()
    request_payload = {"operation": operation, "payload": json.loads(serialized), "notes": notes.strip()}
    with repository._connect() as connection:
        connection.execute("BEGIN IMMEDIATE")
        authorize_reviewer(
            maker, REVIEW_OPERATION_CAPABILITIES[operation],
            lambda principal_id: _lookup(connection, principal_id),
        )
        reservation = repository.reserve_review_idempotency(
            connection, issuer=maker.issuer, subject=maker.subject,
            idempotency_key=idempotency_key,
            request_payload={"operation": "review_action.request", "payload": request_payload},
            now=now,
        )
        if reservation["replayed"]:
            prior = reservation["response"]
            row = connection.execute(
                "SELECT status FROM review_action_requests WHERE request_id=?",
                (prior.get("request_id"),),
            ).fetchone()
            if row is None:
                raise RuntimeError("Idempotent review request record is missing")
            return {"replayed": True, "response": {
                **prior, "status": row["status"],
            }}
        connection.execute(
            """INSERT INTO review_action_requests(
                   request_id,maker_issuer,maker_subject,tenant_id,operation,
                   payload_json,notes,status,created_at
               ) VALUES(?,?,?,?,?,?,?,'PENDING',?)""",
            (request_id, maker.issuer, maker.subject, maker.tenant_id,
             operation, serialized, notes.strip(), now),
        )
        repository._insert_audit_outbox_event(
            connection, event_id=str(uuid4()), event_type="review_action.requested",
            actor_issuer=maker.issuer, actor_subject=maker.subject,
            entity_type="review_action_request", entity_id=request_id,
            payload={
                **request_payload,
                "authentication": {
                    "client_id": maker.client_id,
                    "auth_contexts": sorted(maker.auth_contexts),
                    "token_fingerprint": maker.token_fingerprint,
                },
            }, occurred_at=now,
        )
        response = {"request_id": request_id, "status": "PENDING", "operation": operation}
        repository.complete_review_idempotency(
            connection, issuer=maker.issuer, subject=maker.subject,
            idempotency_key=idempotency_key, response=response, completed_at=now,
        )
        return {"replayed": False, "response": response}


def decide_review_action_request(
    repository: SQLiteRepository,
    checker: ReviewerPrincipal,
    *,
    request_id: str,
    decision: str,
    idempotency_key: str,
    notes: str = "",
    confirmations: Mapping[str, object] | None = None,
) -> dict:
    """Dispatch a checker decision using persisted maker identity and checker attestations."""
    if not isinstance(checker, ReviewerPrincipal):
        raise ReviewerAuthorizationError("An authenticated checker principal is required")
    if decision not in {"APPROVE", "REJECT"}:
        raise ValueError("Review request decision must be APPROVE or REJECT")
    if not isinstance(notes, str) or len(notes) > 2000:
        raise ValueError("Review request decision notes are invalid")
    with repository._connect() as connection:
        row = connection.execute(
            "SELECT * FROM review_action_requests WHERE request_id=?", (request_id,),
        ).fetchone()
    if row is None:
        raise KeyError("Review action request was not found")
    maker_id = (row["maker_issuer"], row["maker_subject"])
    operation = row["operation"]
    if operation not in _SUPPORTED:
        raise ReviewerAuthorizationError("Persisted review operation is not supported")
    if maker_id == checker.principal_id:
        raise ReviewerAuthorizationError("The requesting maker cannot approve their own action")
    if row["tenant_id"] != checker.tenant_id or row["maker_issuer"] != checker.issuer:
        raise ReviewerAuthorizationError("Review action request belongs to another tenant")
    if operation == "signal.promote" and decision == "APPROVE" and len(notes.strip()) < 10:
        raise ValueError("Checker decision notes must contain at least 10 characters for signal promotion")
    payload = json.loads(row["payload_json"])
    if not isinstance(payload, dict):
        raise ReviewerAuthorizationError("Persisted review request payload is invalid")
    if confirmations is None:
        confirmations = {}
    if not isinstance(confirmations, Mapping):
        raise ValueError("Checker confirmations must be a JSON object")
    required_confirmations = _CHECKER_CONFIRMATIONS.get(operation, frozenset())
    maker_decision_requires_attestation = (
        operation == "hft_independent_evidence.review"
        or payload.get("decision") in {"APPROVE_AS_EVIDENCE", "APPROVE_AS_METRIC"}
    )
    if decision == "APPROVE" and required_confirmations and maker_decision_requires_attestation:
        if set(confirmations) != set(required_confirmations) or any(
            confirmations.get(field) is not True for field in required_confirmations
        ):
            raise ValueError("Checker must explicitly confirm every required evidence and independence attestation")
        payload.update(confirmations)
    elif confirmations:
        raise ValueError("Checker confirmations are not accepted for this operation or decision")
    if operation == "signal.promote":
        payload.setdefault("country", None)
    if decision == "APPROVE" and "notes" in _PAYLOAD_FIELDS[operation][1]:
        if not notes.strip():
            raise ValueError("Checker decision notes are required for this review operation")
        # Maker notes remain immutable in the request record. Domain review notes
        # and the operation's idempotency/audit payload must come from the checker.
        payload["notes"] = notes.strip()

    if decision == "REJECT":
        request_payload = {
            "request_id": request_id, "decision": decision, "operation": operation,
            "maker_issuer": maker_id[0], "maker_subject": maker_id[1],
            "notes": notes.strip(),
        }

        def reject(connection):
            cursor = connection.execute(
                """UPDATE review_action_requests
                   SET status='REJECTED',decided_at=?,decided_by_issuer=?,decided_by_subject=?
                   WHERE request_id=? AND status='PENDING'""",
                (datetime.now(timezone.utc).isoformat(), checker.issuer,
                 checker.subject, request_id),
            )
            if cursor.rowcount != 1:
                raise ReviewerAuthorizationError("Review action request is no longer pending")
            return {"request_id": request_id, "status": "REJECTED", "operation": operation}

        return execute_protected_review_transaction(
            repository, checker, operation,
            idempotency_key=idempotency_key, request_payload=request_payload,
            event_type="review_action.rejected", entity_type="review_action_request",
            entity_id=request_id, audit_payload=request_payload, mutation=reject,
            maker_principal_id=maker_id,
        )

    from bd_master.auth.review_mutations import (
        review_crypto_payment_external_corroboration,
        review_hft_external_corroboration,
        review_crypto_payment_claim,
        create_pipeline_evidence,
        create_reviewed_commercial_metric,
        promote_discovery_signal,
        review_first_party_verification,
        review_hft_independent_evidence,
        review_public_contact_candidate,
        create_public_contact,
    )
    common = {
        "maker_principal_id": maker_id,
        "review_request_id": request_id,
        "idempotency_key": idempotency_key,
    }
    if operation == "crypto_payment_corroboration.review":
        return review_crypto_payment_external_corroboration(repository, checker, **common, **payload)
    if operation == "hft_corroboration.review":
        return review_hft_external_corroboration(repository, checker, **common, **payload)
    if operation == "payment_claim.review":
        return review_crypto_payment_claim(repository, checker, **common, **payload)
    if operation == "reviewed_metric.create":
        return create_reviewed_commercial_metric(repository, checker, **common, **payload)
    if operation == "evidence.create":
        return create_pipeline_evidence(repository, checker, **common, **payload)
    if operation == "signal.promote":
        return promote_discovery_signal(
            repository, checker, checker_notes=notes.strip(), **common, **payload,
        )
    if operation == "first_party_verification.review":
        return review_first_party_verification(repository, checker, **common, **payload)
    if operation == "hft_independent_evidence.review":
        return review_hft_independent_evidence(repository, checker, **common, **payload)
    if operation == "public_contact.review":
        return review_public_contact_candidate(repository, checker, **common, **payload)
    if operation == "contact.create":
        return create_public_contact(repository, checker, **common, **payload)
    raise ReviewerAuthorizationError("Review action operation is not supported")


def list_pending_review_action_requests(
    repository: SQLiteRepository,
    reviewer: ReviewerPrincipal,
    *,
    limit: int = 50,
) -> dict:
    """List only pending requests for operations the authenticated reviewer may check."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("Review request page size must be between 1 and 100")
    with repository._connect() as connection:
        # Keep the live grant check and queue read in one SQLite snapshot so a
        # concurrent revocation cannot race the authorization decision.
        connection.execute("BEGIN")
        record = _lookup(connection, reviewer.principal_id)
        if not isinstance(record, Mapping):
            raise ReviewerAuthorizationError("Reviewer principal is disabled or unknown")
        capabilities = record.get("capabilities")
        if not isinstance(capabilities, (set, frozenset, list, tuple)):
            raise ReviewerAuthorizationError("Reviewer capability record is invalid")
        allowed_operations = {
            operation for operation in _SUPPORTED
            if REVIEW_OPERATION_CAPABILITIES[operation] in capabilities
        }
        if not allowed_operations:
            raise ReviewerAuthorizationError("Reviewer has no capability to inspect pending review requests")
        required_capability = REVIEW_OPERATION_CAPABILITIES[sorted(allowed_operations)[0]]
        authorize_reviewer(
            reviewer, required_capability,
            lambda principal_id: _lookup(connection, principal_id),
        )
        placeholders = ",".join("?" for _ in allowed_operations)
        rows = connection.execute(
            f"""SELECT request_id,maker_subject,tenant_id,operation,payload_json,
                       notes,status,created_at
                FROM review_action_requests
                WHERE tenant_id=? AND status='PENDING'
                  AND operation IN ({placeholders})
                ORDER BY created_at,request_id LIMIT ?""",
            (reviewer.tenant_id, *sorted(allowed_operations), limit),
        ).fetchall()
    return {
        "requests": [
            {
                "request_id": row["request_id"],
                "maker_subject": row["maker_subject"],
                "operation": row["operation"],
                "payload": json.loads(row["payload_json"]),
                "notes": row["notes"],
                "status": row["status"],
                "created_at": row["created_at"],
            }
            for row in rows
        ],
        "count": len(rows),
        "limit": limit,
    }
