"""Authenticated service entry points for human review mutations.

These functions are the only supported route-facing mutation API. The older
SQLiteRepository actor-string methods remain for migration compatibility and
must not be exposed by an HTTP/API layer; they are tracked for conversion in
docs/reviewer-mutation-inventory.md.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import re
import unicodedata
from typing import Any
from urllib.parse import parse_qsl, unquote_plus, urlsplit

from bd_master.auth.entra import ReviewerAuthorizationError, ReviewerPrincipal
from bd_master.auth.transactions import execute_protected_review_transaction
from bd_master.database.repository import SQLiteRepository
from bd_master.discovery.review import validate_transition


_SECRET_URL_KEYS = frozenset({
    "api_key", "apikey", "api_token", "auth_token", "bearer_token",
    "access_token", "refresh_token", "client_secret", "private_key",
    "secret_key", "signing_key", "credential", "credentials", "secret",
    "password", "authorization", "token", "key", "signature", "sig",
    "auth_code", "oauth_code", "id_token", "jwt", "session", "session_id", "cookie",
    "x_amz_signature", "x_amz_credential", "x_amz_security_token",
    "x_goog_signature", "x_goog_credential",
    "se", "sp", "sv", "st", "spr", "sr", "skoid", "sktid", "skt", "ske", "sks", "skv",
})


def _safe_public_https_url(value: str, label: str):
    """Parse a public evidence URL without accepting credentials or signed URLs."""
    if (not isinstance(value, str) or not value or len(value) > 4096
            or any(character.isspace() or ord(character) <= 32
                   or ord(character) == 127 or character == "\\" for character in value)):
        raise ValueError(f"{label} must be a bounded public HTTPS URL without controls or backslashes")
    decoded = unquote_plus(value)
    if unquote_plus(decoded) != decoded or any(
        ord(character) < 32 or ord(character) == 127 or character == "\\"
        for character in decoded
    ):
        raise ValueError(f"{label} contains encoded controls, backslashes, or excessive encoding")
    try:
        parsed = urlsplit(value)
        port = parsed.port
        decoded_parts = urlsplit(decoded)
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be a credential-free standard-port HTTPS URL") from None
    if (parsed.scheme != "https" or not parsed.hostname
            or parsed.username is not None or parsed.password is not None
            or port not in (None, 443)):
        raise ValueError(f"{label} must be a credential-free standard-port HTTPS URL")
    for component in (
        parsed.query, parsed.fragment, decoded_parts.query, decoded_parts.fragment,
    ):
        for key, _ in parse_qsl(component, keep_blank_values=True):
            # Decode parameter names independently as well as the full URL:
            # nested percent-encoding and compatibility characters must not
            # bypass the signed-URL/credential denylist.
            decoded_key = unquote_plus(key)
            normalized = re.sub(r"[\s_-]+", "_", unicodedata.normalize("NFKC", decoded_key).strip().casefold())
            if (
                normalized in _SECRET_URL_KEYS
                or normalized.startswith(("x_amz_", "x_goog_"))
                or normalized in {"sig", "signature", "oauth_signature"}
            ):
                raise ValueError(
                    f"{label} must not contain credential or signed-URL parameters"
                )
    return parsed


def _complete_review_action_request(
    connection: Any,
    *,
    request_id: str,
    operation: str,
    maker_principal_id: tuple[str, str],
    checker: ReviewerPrincipal,
) -> None:
    """Complete the persisted maker request inside the protected mutation transaction."""
    row = connection.execute(
        "SELECT maker_issuer,maker_subject,tenant_id,operation,status "
        "FROM review_action_requests WHERE request_id=?",
        (request_id,),
    ).fetchone()
    if (row is None or row["status"] != "PENDING"
            or row["operation"] != operation
            or (row["maker_issuer"], row["maker_subject"]) != maker_principal_id
            or row["tenant_id"] != checker.tenant_id
            or maker_principal_id[0] != checker.issuer
            or maker_principal_id == checker.principal_id):
        raise ReviewerAuthorizationError("Persisted maker request is invalid, mismatched, or no longer pending")
    now = datetime.now(timezone.utc).isoformat()
    cursor = connection.execute(
        """UPDATE review_action_requests
           SET status='APPROVED',decided_at=?,decided_by_issuer=?,decided_by_subject=?
           WHERE request_id=? AND status='PENDING'""",
        (now, checker.issuer, checker.subject, request_id),
    )
    if cursor.rowcount != 1:
        raise ReviewerAuthorizationError("Persisted maker request is no longer pending")


def review_discovery_signal(
    repository: SQLiteRepository,
    principal: ReviewerPrincipal,
    *,
    signal_id: str,
    target_state: str,
    notes: str | None,
    idempotency_key: str,
) -> dict:
    """Apply a signal-state transition under live reviewer authorization.

    Actor identity is taken exclusively from the verified Entra principal.
    Authorization, idempotency reservation, state mutation and audit-outbox
    insertion share one SQLite transaction.
    """
    if not isinstance(signal_id, str) or not signal_id.strip():
        raise ValueError("A discovery signal ID is required")
    if notes is not None and not isinstance(notes, str):
        raise ValueError("Review notes must be text")
    request = {
        "signal_id": signal_id,
        "target_state": target_state,
        "notes": notes,
    }

    def mutation(connection: Any) -> dict:
        row = connection.execute(
            "SELECT review_state FROM discovery_signals WHERE signal_id=?",
            (signal_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"Unknown discovery signal: {signal_id}")
        current, target = validate_transition(row["review_state"], target_state)
        now = datetime.now(timezone.utc).isoformat()
        connection.execute(
            """UPDATE discovery_signals
               SET review_state=?,review_notes=?,reviewed_by=?,reviewed_at=?
               WHERE signal_id=?""",
            (target.value, notes, principal.subject, now, signal_id),
        )
        return {
            "signal_id": signal_id,
            "from": current.value,
            "to": target.value,
            "reviewed_at": now,
        }

    return execute_protected_review_transaction(
        repository,
        principal,
        "signal.review",
        idempotency_key=idempotency_key,
        request_payload=request,
        event_type="discovery_signal.reviewed",
        entity_type="discovery_signal",
        entity_id=signal_id,
        audit_payload=request,
        mutation=mutation,
    )


def promote_discovery_signal(
    repository: SQLiteRepository,
    principal: ReviewerPrincipal,
    *,
    maker_principal_id: tuple[str, str],
    signal_id: str,
    company_name: str,
    website: str,
    first_party_evidence_url: str,
    first_party_evidence_excerpt: str,
    country: str | None,
    checker_notes: str = "",
    review_request_id: str | None = None,
    idempotency_key: str,
) -> dict:
    """Promote a signal with independent maker/checker authorization.

    The maker is the persisted identity from the approved review request. The
    checker is the verified principal supplied by the authentication layer.
    """
    from urllib.parse import urlparse
    from uuid import uuid4

    from bd_master.models import DecisionStatus, Pipeline
    from bd_master.discovery.review import SignalReviewState

    for label, value in (
        ("signal ID", signal_id),
        ("company name", company_name),
        ("first-party evidence excerpt", first_party_evidence_excerpt),
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"A non-empty {label} is required")
    if country is not None and not isinstance(country, str):
        raise ValueError("Country must be text or None")
    if not isinstance(checker_notes, str) or len(checker_notes.strip()) < 10 or len(checker_notes) > 2000:
        raise ValueError("Checker decision notes must contain 10-2000 characters")
    website_parts = _safe_public_https_url(website, "Company website")
    evidence_parts = _safe_public_https_url(first_party_evidence_url, "First-party evidence URL")
    website_host = website_parts.hostname.lower().removeprefix("www.")
    evidence_host = evidence_parts.hostname.lower().removeprefix("www.")
    if evidence_host != website_host and not evidence_host.endswith("." + website_host):
        raise ValueError("First-party evidence must be hosted on the company's website domain")

    company_id = str(uuid4())
    request = {
        "signal_id": signal_id, "company_name": company_name.strip(),
        "website": website, "first_party_evidence_url": first_party_evidence_url,
        "first_party_evidence_excerpt": first_party_evidence_excerpt.strip(),
        "country": country,
        "checker_notes": checker_notes.strip(),
    }
    if review_request_id is not None:
        request["review_request_id"] = review_request_id

    def mutation(connection: Any) -> dict:
        # Complete the persisted request first inside the same transaction.
        # A completed request is rejected before any domain-state inspection;
        # an exact idempotent replay is returned by the transaction boundary
        # before this callback is invoked.
        if review_request_id is not None:
            _complete_review_action_request(
                connection, request_id=review_request_id, operation="signal.promote",
                maker_principal_id=maker_principal_id, checker=principal,
            )
        signal = connection.execute(
            "SELECT pipeline,review_state FROM discovery_signals WHERE signal_id=?",
            (signal_id,),
        ).fetchone()
        if signal is None:
            raise KeyError(f"Unknown discovery signal: {signal_id}")
        if signal["review_state"] != SignalReviewState.IN_REVIEW.value:
            raise ValueError("Signal must be IN_REVIEW before promotion")
        existing = connection.execute("SELECT company_id,website FROM companies").fetchall()
        for row in existing:
            existing_host = urlparse(row["website"]).hostname
            if existing_host and existing_host.lower().removeprefix("www.") == website_host:
                raise ValueError(f"Company website already exists as company_id {row['company_id']}")
        now = datetime.now(timezone.utc).isoformat()
        connection.execute(
            "INSERT INTO companies(company_id,name,website,country,created_at) VALUES(?,?,?,?,?)",
            (company_id, company_name.strip(), website, country, now),
        )
        connection.execute(
            """INSERT INTO evidence(
                   company_id,pipeline,source_name,source_url,claim,excerpt,observed_at,confidence
               ) VALUES(?,?,?,?,?,?,?,?)""",
            (company_id, signal["pipeline"], "Company first-party source",
             first_party_evidence_url, "company_identity_and_first_party_presence",
             first_party_evidence_excerpt.strip(), now, 0.5),
        )
        connection.execute(
            """INSERT INTO opportunities(company_id,pipeline,status,score,reasons_json)
               VALUES(?,?,?,?,?)""",
            (company_id, signal["pipeline"], DecisionStatus.REVIEW_REQUIRED.value, 0.0,
             json.dumps(["Promoted from a discovery signal; pipeline hard gates still require research"])),
        )
        connection.execute(
            """UPDATE discovery_signals SET review_state=?,company_id=?,reviewed_by=?,
                   reviewed_at=?,review_notes=? WHERE signal_id=?""",
            (SignalReviewState.PROMOTED_TO_COMPANY.value, company_id,
             principal.subject, now,
             checker_notes.strip() or "Promoted through authenticated maker-checker review",
             signal_id),
        )
        result = {"company_id": company_id, "signal_id": signal_id,
                  "status": DecisionStatus.REVIEW_REQUIRED.value}
        return result

    return execute_protected_review_transaction(
        repository, principal, "signal.promote",
        idempotency_key=idempotency_key, request_payload=request,
        event_type="company.promoted_from_signal", entity_type="discovery_signal",
        entity_id=signal_id, audit_payload=request, mutation=mutation,
        maker_principal_id=maker_principal_id,
    )


def review_hft_independent_evidence(
    repository: SQLiteRepository,
    principal: ReviewerPrincipal,
    *,
    maker_principal_id: tuple[str, str],
    company_id: str,
    pipeline: str,
    claim: str,
    source_url: str,
    notes: str,
    company_attribution_confirmed: bool = False,
    claim_attribution_confirmed: bool = False,
    source_independence_confirmed: bool = False,
    review_request_id: str | None = None,
    idempotency_key: str,
) -> dict:
    """Attest to an exact independent HFT evidence row with maker-checker control."""
    from urllib.parse import urlparse

    from bd_master.models import Pipeline

    allowed = {
        "company_exchange_account_control",
        "verified_company_trading_activity",
    }
    if pipeline != Pipeline.MARKET_MAKING_HFT.value or claim not in allowed:
        raise ValueError("Only the two independent HFT evidence claims can be reviewed here")
    if not isinstance(notes, str) or len(notes.strip()) < 20:
        raise ValueError("Review notes must contain at least 20 characters")
    if not all(value is True for value in (
        company_attribution_confirmed, claim_attribution_confirmed,
        source_independence_confirmed,
    )):
        raise ValueError("Checker must explicitly confirm company attribution, claim attribution, and source independence")
    source = _safe_public_https_url(source_url, "Independent evidence source URL")
    request = {
        "company_id": company_id, "pipeline": pipeline, "claim": claim,
        "source_url": source_url, "notes": notes.strip(),
        "company_attribution_confirmed": True,
        "claim_attribution_confirmed": True,
        "source_independence_confirmed": True,
    }
    if review_request_id is not None:
        request["review_request_id"] = review_request_id

    def mutation(connection: Any) -> dict:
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
        if connection.execute(
            "SELECT 1 FROM hft_independent_evidence_reviews WHERE evidence_id=?",
            (row["evidence_id"],),
        ).fetchone():
            raise ValueError("This HFT evidence row already has an immutable review")
        now = datetime.now(timezone.utc).isoformat()
        cursor = connection.execute(
            """INSERT INTO hft_independent_evidence_reviews(
                   evidence_id,company_id,pipeline,claim,source_url,reviewer,reviewed_at,
                   company_attribution_confirmed,claim_attribution_confirmed,
                   source_independence_confirmed,notes
               ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (row["evidence_id"], company_id, pipeline, claim, source_url,
             principal.subject, now, 1, 1, 1, notes.strip()),
        )
        result = {"review_id": int(cursor.lastrowid), "evidence_id": row["evidence_id"],
                  "company_id": company_id, "claim": claim, "reviewed_at": now}
        if review_request_id is not None:
            _complete_review_action_request(
                connection, request_id=review_request_id, operation="hft_independent_evidence.review",
                maker_principal_id=maker_principal_id, checker=principal,
            )
        return result

    return execute_protected_review_transaction(
        repository, principal, "hft_independent_evidence.review",
        idempotency_key=idempotency_key, request_payload=request,
        event_type="hft_independent_evidence.reviewed", entity_type="company",
        entity_id=company_id, audit_payload=request, mutation=mutation,
        maker_principal_id=maker_principal_id,
    )




def create_public_contact(
    repository: SQLiteRepository,
    principal: ReviewerPrincipal,
    *,
    maker_principal_id: tuple[str, str],
    company_id: str,
    full_name: str,
    role: str,
    source_url: str,
    publicly_listed: bool,
    email: str | None = None,
    notes: str,
    review_request_id: str | None = None,
    idempotency_key: str,
) -> dict:
    """Create a directly submitted public professional contact after maker-checker review."""
    if not isinstance(company_id, str) or not company_id.strip():
        raise ValueError("A company ID is required")
    for value, label, limit in (
        (full_name, "Contact full name", 256),
        (role, "Contact role", 256),
    ):
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise ValueError(f"{label} must be bounded non-empty text")
    if publicly_listed is not True:
        raise ValueError("Only explicitly publicly listed professional contacts may be created")
    _safe_public_https_url(source_url, "Public contact source URL")
    if email is not None and (
        not isinstance(email, str) or len(email) > 254 or "@" not in email
        or any(char.isspace() for char in email)
    ):
        raise ValueError("Contact email must be an explicitly sourced address or null")
    if not isinstance(notes, str) or not notes.strip() or len(notes) > 2000:
        raise ValueError("Checker contact-review notes are required and must be bounded")
    request = {
        "company_id": company_id, "full_name": full_name.strip(),
        "role": role.strip(), "source_url": source_url,
        "publicly_listed": True, "email": email, "notes": notes.strip(),
    }
    if review_request_id is not None:
        request["review_request_id"] = review_request_id

    def mutation(connection: Any) -> dict:
        if connection.execute(
            "SELECT 1 FROM companies WHERE company_id=?", (company_id,),
        ).fetchone() is None:
            raise KeyError(f"Unknown company: {company_id}")
        cursor = connection.execute(
            """INSERT OR IGNORE INTO contacts(
                   company_id,full_name,role,source_url,publicly_listed,email
               ) VALUES(?,?,?,?,1,?)""",
            (company_id, full_name.strip(), role.strip(), source_url, email),
        )
        inserted = bool(cursor.rowcount)
        if not inserted:
            existing = connection.execute(
                """SELECT 1 FROM contacts
                   WHERE company_id=? AND full_name=? AND role=? AND source_url=?
                     AND publicly_listed=1 AND email IS ?""",
                (company_id, full_name.strip(), role.strip(), source_url, email),
            ).fetchone()
            if existing is None:
                raise ValueError("A conflicting public contact already exists")
        if review_request_id is not None:
            _complete_review_action_request(
                connection, request_id=review_request_id, operation="contact.create",
                maker_principal_id=maker_principal_id, checker=principal,
            )
        return {
            "company_id": company_id, "full_name": full_name.strip(),
            "role": role.strip(), "source_url": source_url,
            "inserted": inserted, "created_by": principal.subject,
            "qualification_effect": "NONE",
        }

    return execute_protected_review_transaction(
        repository, principal, "contact.create",
        idempotency_key=idempotency_key, request_payload=request,
        event_type="public_contact.created", entity_type="company",
        entity_id=company_id, audit_payload=request, mutation=mutation,
        maker_principal_id=maker_principal_id,
    )


def review_public_contact_candidate(
    repository: SQLiteRepository,
    principal: ReviewerPrincipal,
    *,
    maker_principal_id: tuple[str, str],
    company_id: str,
    candidate_id: int,
    decision: str,
    notes: str,
    review_request_id: str | None = None,
    idempotency_key: str,
) -> dict:
    """Review a public-contact candidate with maker-checker and atomic audit.

    Approval may create a contact, but neither decision changes qualification.
    The actor is always the authenticated checker, never a caller-supplied name.
    """
    if isinstance(candidate_id, bool) or not isinstance(candidate_id, int) or candidate_id < 1:
        raise ValueError("A positive public contact candidate ID is required")
    if decision not in {"APPROVE_AS_CONTACT", "REJECT"}:
        raise ValueError("Decision must be APPROVE_AS_CONTACT or REJECT")
    if not isinstance(notes, str):
        raise ValueError("Review notes must be text")
    request = {
        "company_id": company_id,
        "candidate_id": candidate_id,
        "decision": decision,
        "notes": notes.strip(),
        "qualification_effect": "NONE",
    }
    if review_request_id is not None:
        request["review_request_id"] = review_request_id

    def mutation(connection: Any) -> dict:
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
        if connection.execute(
            "SELECT 1 FROM public_contact_candidate_reviews WHERE candidate_id=?",
            (candidate_id,),
        ).fetchone() is not None:
            raise ValueError("Candidate has already received an analyst decision")
        reviewed_at = datetime.now(timezone.utc).isoformat()
        cursor = connection.execute(
            """INSERT INTO public_contact_candidate_reviews(
                   candidate_id,decision,reviewed_by,reviewed_at,notes
               ) VALUES(?,?,?,?,?)""",
            (candidate_id, decision, principal.subject, reviewed_at, notes.strip()),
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
        result = {
            "candidate_id": candidate_id,
            "review_id": review_id,
            "decision": decision,
            "contact_inserted": contact_inserted,
            "reviewed_at": reviewed_at,
            "qualification_effect": "NONE",
        }
        if review_request_id is not None:
            _complete_review_action_request(
                connection, request_id=review_request_id, operation="public_contact.review",
                maker_principal_id=maker_principal_id, checker=principal,
            )
        return result

    return execute_protected_review_transaction(
        repository, principal, "public_contact.review",
        idempotency_key=idempotency_key, request_payload=request,
        event_type="public_contact_candidate.reviewed", entity_type="company",
        entity_id=company_id, audit_payload=request, mutation=mutation,
        maker_principal_id=maker_principal_id,
    )


def review_first_party_verification(
    repository: SQLiteRepository,
    principal: ReviewerPrincipal,
    *,
    maker_principal_id: tuple[str, str],
    company_id: str,
    assessment_id: int,
    decision: str,
    source_identity_confirmed: bool = False,
    claim_attribution_confirmed: bool = False,
    notes: str = "",
    review_request_id: str | None = None,
    idempotency_key: str,
) -> dict:
    """Review first-party evidence with maker-checker and one atomic transaction.

    Existing domain validation is retained in the connection-aware repository
    helper. Attribution is derived from the verified checker principal.
    """
    if not isinstance(company_id, str) or not company_id.strip():
        raise ValueError("A company ID is required")
    if isinstance(assessment_id, bool) or not isinstance(assessment_id, int) or assessment_id < 1:
        raise ValueError("A positive first-party assessment ID is required")
    if decision not in {"APPROVE_AS_EVIDENCE", "REJECT"}:
        raise ValueError("Decision must be APPROVE_AS_EVIDENCE or REJECT")
    if not isinstance(notes, str) or not 20 <= len(notes.strip()) <= 2000:
        raise ValueError("Checker review notes must contain between 20 and 2000 characters")
    request = {
        "company_id": company_id,
        "assessment_id": assessment_id,
        "decision": decision,
        "source_identity_confirmed": source_identity_confirmed,
        "claim_attribution_confirmed": claim_attribution_confirmed,
        "notes": notes.strip(),
    }
    if review_request_id is not None:
        request["review_request_id"] = review_request_id

    def mutation(connection: Any) -> dict:
        from bd_master.database.repository import _review_first_party_verification_on_connection

        result = _review_first_party_verification_on_connection(
            connection, company_id, assessment_id, decision, principal.subject,
            source_identity_confirmed=source_identity_confirmed,
            claim_attribution_confirmed=claim_attribution_confirmed,
            notes=notes,
        )
        request["review_id"] = result["review_id"]
        request["evidence_ids"] = result["evidence_ids"]
        if review_request_id is not None:
            _complete_review_action_request(
                connection, request_id=review_request_id,
                operation="first_party_verification.review",
                maker_principal_id=maker_principal_id, checker=principal,
            )
        return result

    return execute_protected_review_transaction(
        repository, principal, "first_party_verification.review",
        idempotency_key=idempotency_key, request_payload=request,
        event_type="first_party_verification.reviewed", entity_type="company",
        entity_id=company_id, audit_payload=request, mutation=mutation,
        maker_principal_id=maker_principal_id,
    )


def create_pipeline_evidence(
    repository: SQLiteRepository,
    principal: ReviewerPrincipal,
    *,
    maker_principal_id: tuple[str, str],
    company_id: str,
    pipeline: str,
    source_name: str,
    source_url: str,
    claim: str,
    excerpt: str,
    observed_at: str,
    confidence: float,
    review_request_id: str | None = None,
    idempotency_key: str,
) -> dict:
    """Create one pipeline-scoped evidence record after independent review."""
    from bd_master.models import Pipeline, DecisionStatus

    selected_pipeline = Pipeline(pipeline).value
    shared_claims = {
        "market_expansion_activity", "commercial_capacity", "retail_only_signal",
        "consumer_only_signal", "unsupported_entity", "operational_business",
    }
    pipeline_claims = (
        shared_claims | {
            "market_making_or_hft_activity", "market_making_activity", "hft_activity",
            "cex_dex_liquidity_management", "institutional_or_professional_presence",
            "market_quality_need", "company_exchange_symbol_attribution",
        }
        if selected_pipeline == Pipeline.MARKET_MAKING_HFT.value
        else shared_claims | {
            "crypto_payment_product_or_infrastructure", "payment_platform_or_checkout_activity",
            "crypto_payment_integration_intent",
            "business_customer_or_merchant_focus",
        }
    )
    if not isinstance(company_id, str) or not company_id.strip():
        raise ValueError("A company ID is required")
    if not isinstance(source_name, str) or not source_name.strip() or len(source_name) > 512:
        raise ValueError("Evidence source name must be bounded non-empty text")
    if not isinstance(excerpt, str) or not excerpt.strip() or len(excerpt) > 4096:
        raise ValueError("Evidence excerpt must be bounded non-empty text")
    if claim not in pipeline_claims:
        raise ValueError("Evidence claim is not allowed for the selected pipeline")
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
        raise ValueError("Evidence confidence must be between zero and one")
    _safe_public_https_url(source_url, "Evidence source URL")
    try:
        observed = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError("Evidence observation time must be ISO-8601") from exc
    if observed.tzinfo is None or observed.utcoffset() is None:
        raise ValueError("Evidence observation time must include a timezone")
    observed = observed.astimezone(timezone.utc)
    now_dt = datetime.now(timezone.utc)
    if observed > now_dt + timedelta(minutes=5):
        raise ValueError("Evidence observation time is materially in the future")
    normalized_observed = observed.isoformat()
    request = {
        "company_id": company_id, "pipeline": selected_pipeline,
        "source_name": source_name.strip(), "source_url": source_url,
        "claim": claim, "excerpt": excerpt.strip(),
        "observed_at": normalized_observed, "confidence": float(confidence),
    }
    if review_request_id is not None:
        request["review_request_id"] = review_request_id

    def mutation(connection: Any) -> dict:
        if connection.execute(
            "SELECT 1 FROM companies WHERE company_id=?", (company_id,),
        ).fetchone() is None:
            raise KeyError(f"Unknown company: {company_id}")
        cursor = connection.execute(
            """INSERT OR IGNORE INTO evidence(
                   company_id,pipeline,source_name,source_url,claim,excerpt,observed_at,confidence
               ) VALUES(?,?,?,?,?,?,?,?)""",
            (company_id, selected_pipeline, source_name.strip(), source_url,
             claim, excerpt.strip(), normalized_observed, float(confidence)),
        )
        inserted = bool(cursor.rowcount)
        if inserted:
            evidence_id = int(cursor.lastrowid)
        else:
            existing = connection.execute(
                """SELECT evidence_id,source_name,observed_at,confidence FROM evidence
                   WHERE company_id=? AND pipeline=? AND source_url=? AND claim=? AND excerpt=?""",
                (company_id, selected_pipeline, source_url, claim, excerpt.strip()),
            ).fetchone()
            if existing is None:
                raise RuntimeError("Evidence uniqueness conflict could not be resolved")
            if (existing["source_name"] != source_name.strip()
                    or existing["observed_at"] != normalized_observed
                    or abs(float(existing["confidence"]) - float(confidence)) > 1e-9):
                raise ValueError("Existing evidence conflicts with this reviewed request")
            evidence_id = int(existing["evidence_id"])
        connection.execute(
            """INSERT INTO opportunities(company_id,pipeline,status,score,reasons_json)
               VALUES(?,?,?,?,?) ON CONFLICT(company_id,pipeline) DO NOTHING""",
            (company_id, selected_pipeline, DecisionStatus.REVIEW_REQUIRED.value, 0.0,
             json.dumps(["Evidence added; qualification has not yet been run"])),
        )
        if review_request_id is not None:
            _complete_review_action_request(
                connection, request_id=review_request_id, operation="evidence.create",
                maker_principal_id=maker_principal_id, checker=principal,
            )
        request["evidence_id"] = evidence_id
        return {
            "evidence_id": evidence_id, "company_id": company_id,
            "pipeline": selected_pipeline, "claim": claim,
            "inserted": inserted, "observed_at": normalized_observed,
        }

    return execute_protected_review_transaction(
        repository, principal, "evidence.create",
        idempotency_key=idempotency_key, request_payload=request,
        event_type="pipeline_evidence.created", entity_type="company",
        entity_id=company_id, audit_payload=request, mutation=mutation,
        maker_principal_id=maker_principal_id,
    )


def create_reviewed_commercial_metric(
    repository: SQLiteRepository,
    principal: ReviewerPrincipal,
    *,
    maker_principal_id: tuple[str, str],
    company_id: str,
    pipeline: str,
    metric_name: str,
    value: float,
    source_url: str,
    observed_at: str,
    method: str,
    review_request_id: str | None = None,
    idempotency_key: str,
) -> dict:
    """Persist one evidence-backed metric after independent reviewer approval."""
    from bd_master.database.repository import METRIC_EVIDENCE_CLAIMS, PIPELINE_DIMENSIONS
    from bd_master.models import Pipeline

    selected_pipeline = Pipeline(pipeline).value
    if not isinstance(company_id, str) or not company_id.strip():
        raise ValueError("A company ID is required")
    if metric_name not in PIPELINE_DIMENSIONS[selected_pipeline]:
        raise ValueError("Commercial metric is not supported for the selected pipeline")
    if selected_pipeline == "crypto_payments" and metric_name == "payment_activity":
        raise ValueError("Payment activity requires independent external corroboration and cannot be manually created")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 100:
        raise ValueError("Commercial metric value must be between zero and one hundred")
    if not isinstance(method, str) or not method.strip() or len(method) > 1024:
        raise ValueError("A bounded reviewer-authored metric method is required")
    _safe_public_https_url(source_url, "Metric source URL")
    try:
        observed = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError("Metric observation time must be ISO-8601") from exc
    if observed.tzinfo is None or observed.utcoffset() is None:
        raise ValueError("Metric observation time must include a timezone")
    now_dt = datetime.now(timezone.utc)
    if observed > now_dt + timedelta(minutes=5):
        raise ValueError("Metric observation time is materially in the future")
    normalized_observed = observed.astimezone(timezone.utc).isoformat()
    required_claims = METRIC_EVIDENCE_CLAIMS[selected_pipeline][metric_name]
    request = {
        "company_id": company_id, "pipeline": selected_pipeline,
        "metric_name": metric_name, "value": float(value),
        "source_url": source_url, "observed_at": normalized_observed,
        "method": method.strip(),
    }
    if review_request_id is not None:
        request["review_request_id"] = review_request_id

    def mutation(connection: Any) -> dict:
        if connection.execute(
            "SELECT 1 FROM companies WHERE company_id=?", (company_id,),
        ).fetchone() is None:
            raise KeyError(f"Unknown company: {company_id}")
        placeholders = ",".join("?" for _ in required_claims)
        evidence = connection.execute(
            f"""SELECT 1 FROM evidence
                WHERE company_id=? AND pipeline=? AND source_url=?
                  AND claim IN ({placeholders}) LIMIT 1""",
            (company_id, selected_pipeline, source_url, *sorted(required_claims)),
        ).fetchone()
        if evidence is None:
            raise ValueError("Metric source lacks the required pipeline-scoped reviewed evidence")
        now = now_dt.isoformat()
        cursor = connection.execute(
            """INSERT OR IGNORE INTO reviewed_commercial_metrics(
                   company_id,pipeline,metric_name,value,source_url,observed_at,
                   method,reviewed_by,reviewed_at,created_at
               ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (company_id, selected_pipeline, metric_name, float(value), source_url,
             normalized_observed, method.strip(), principal.subject, now, now),
        )
        if not cursor.rowcount:
            raise ValueError("A reviewed metric already exists for this observation")
        metric_id = int(cursor.lastrowid)
        request["metric_id"] = metric_id
        if review_request_id is not None:
            _complete_review_action_request(
                connection, request_id=review_request_id, operation="reviewed_metric.create",
                maker_principal_id=maker_principal_id, checker=principal,
            )
        return {
            "metric_id": metric_id, "company_id": company_id,
            "pipeline": selected_pipeline, "metric_name": metric_name,
            "value": float(value), "reviewed_by": principal.subject,
            "observed_at": normalized_observed,
        }

    return execute_protected_review_transaction(
        repository, principal, "reviewed_metric.create",
        idempotency_key=idempotency_key, request_payload=request,
        event_type="commercial_metric.reviewed", entity_type="company",
        entity_id=company_id, audit_payload=request, mutation=mutation,
        maker_principal_id=maker_principal_id,
    )


def review_hft_external_corroboration(
    repository: SQLiteRepository,
    principal: ReviewerPrincipal,
    *,
    maker_principal_id: tuple[str, str],
    company_id: str,
    corroboration_id: int,
    decision: str,
    claim_category: str | None = None,
    metric_name: str | None = None,
    metric_value: float | None = None,
    method: str | None = None,
    evidence_confidence: float | None = None,
    company_attribution_confirmed: bool = False,
    activity_claim_attribution_confirmed: bool = False,
    independent_publisher_confirmed: bool = False,
    notes: str = "",
    review_request_id: str | None = None,
    idempotency_key: str,
) -> dict:
    """Review external HFT corroboration through the maker-checker boundary."""
    if not isinstance(company_id, str) or not company_id.strip():
        raise ValueError("A company ID is required")
    if isinstance(corroboration_id, bool) or not isinstance(corroboration_id, int) or corroboration_id < 1:
        raise ValueError("A positive corroboration ID is required")
    if decision not in {"APPROVE_AS_EVIDENCE", "REJECT"}:
        raise ValueError("Decision must be APPROVE_AS_EVIDENCE or REJECT")
    if not isinstance(notes, str):
        raise ValueError("Review notes must be text")
    request = {
        "company_id": company_id, "corroboration_id": corroboration_id,
        "decision": decision, "claim_category": claim_category,
        "metric_name": metric_name, "metric_value": metric_value,
        "method": method, "evidence_confidence": evidence_confidence,
        "company_attribution_confirmed": company_attribution_confirmed,
        "activity_claim_attribution_confirmed": activity_claim_attribution_confirmed,
        "independent_publisher_confirmed": independent_publisher_confirmed,
        "notes": notes.strip(),
    }
    if review_request_id is not None:
        request["review_request_id"] = review_request_id

    def mutation(connection: Any) -> dict:
        from bd_master.database.repository import _review_hft_external_corroboration_on_connection
        result = _review_hft_external_corroboration_on_connection(
            connection, company_id, corroboration_id, decision, principal.subject,
            claim_category=claim_category, metric_name=metric_name,
            metric_value=metric_value, method=method,
            evidence_confidence=evidence_confidence,
            company_attribution_confirmed=company_attribution_confirmed,
            activity_claim_attribution_confirmed=activity_claim_attribution_confirmed,
            independent_publisher_confirmed=independent_publisher_confirmed,
            notes=notes,
        )
        request["review_id"] = result.get("review_id")
        request["evidence_id"] = result.get("evidence_id")
        request["metric_id"] = result.get("metric_id")
        if review_request_id is not None:
            _complete_review_action_request(
                connection, request_id=review_request_id,
                operation="hft_corroboration.review",
                maker_principal_id=maker_principal_id, checker=principal,
            )
        return result

    return execute_protected_review_transaction(
        repository, principal, "hft_corroboration.review",
        idempotency_key=idempotency_key, request_payload=request,
        event_type="hft_external_corroboration.reviewed", entity_type="company",
        entity_id=company_id, audit_payload=request, mutation=mutation,
        maker_principal_id=maker_principal_id,
    )


def review_crypto_payment_claim(
    repository: SQLiteRepository,
    principal: ReviewerPrincipal,
    *,
    maker_principal_id: tuple[str, str],
    company_id: str,
    claim_id: int,
    decision: str,
    metric_name: str | None = None,
    metric_value: float | None = None,
    evidence_claim: str | None = None,
    observed_at: str | None = None,
    method: str | None = None,
    evidence_confidence: float | None = None,
    notes: str = "",
    review_request_id: str | None = None,
    idempotency_key: str,
) -> dict:
    """Review a first-party payment claim with persisted maker-checker approval."""
    if not isinstance(company_id, str) or not company_id.strip():
        raise ValueError("A company ID is required")
    if isinstance(claim_id, bool) or not isinstance(claim_id, int) or claim_id < 1:
        raise ValueError("A positive payment claim ID is required")
    if decision not in {"APPROVE_AS_METRIC", "REJECT"}:
        raise ValueError("Payment claim review decision is invalid")
    if not isinstance(notes, str):
        raise ValueError("Review notes must be text")
    request = {
        "company_id": company_id, "claim_id": claim_id, "decision": decision,
        "metric_name": metric_name, "metric_value": metric_value,
        "evidence_claim": evidence_claim, "observed_at": observed_at,
        "method": method, "evidence_confidence": evidence_confidence,
        "notes": notes,
    }
    if review_request_id is not None:
        request["review_request_id"] = review_request_id

    def mutation(connection: Any) -> dict:
        from bd_master.database.repository import _review_crypto_payment_metric_claim_on_connection
        result = _review_crypto_payment_metric_claim_on_connection(
            connection, company_id, claim_id, decision, principal.subject,
            metric_name=metric_name, metric_value=metric_value,
            evidence_claim=evidence_claim, observed_at=observed_at,
            method=method, evidence_confidence=evidence_confidence, notes=notes,
        )
        result.pop("review_payload", None)
        request["review_id"] = result.get("review_id")
        request["evidence_id"] = result.get("evidence_id")
        request["metric_id"] = result.get("metric_id")
        if review_request_id is not None:
            _complete_review_action_request(
                connection, request_id=review_request_id, operation="payment_claim.review",
                maker_principal_id=maker_principal_id, checker=principal,
            )
        return result

    return execute_protected_review_transaction(
        repository, principal, "payment_claim.review",
        idempotency_key=idempotency_key, request_payload=request,
        event_type="crypto_payment_metric_claim.reviewed", entity_type="company",
        entity_id=company_id, audit_payload=request, mutation=mutation,
        maker_principal_id=maker_principal_id,
    )


def review_crypto_payment_external_corroboration(
    repository: SQLiteRepository,
    principal: ReviewerPrincipal,
    *,
    maker_principal_id: tuple[str, str],
    company_id: str,
    corroboration_id: int,
    decision: str,
    claim_index: int | None = None,
    published_at: str | None = None,
    metric_value: float | None = None,
    method: str | None = None,
    evidence_confidence: float | None = None,
    company_attribution_confirmed: bool = False,
    period_match_confirmed: bool = False,
    independent_publisher_confirmed: bool = False,
    publication_date_confirmed: bool = False,
    notes: str = "",
    review_request_id: str | None = None,
    idempotency_key: str,
) -> dict:
    """Approve only independently corroborated, period-matched payment activity."""
    import math
    from decimal import Decimal, InvalidOperation
    from urllib.parse import urlparse

    if not isinstance(company_id, str) or not company_id.strip():
        raise ValueError("A company ID is required")
    if isinstance(corroboration_id, bool) or not isinstance(corroboration_id, int) or corroboration_id < 1:
        raise ValueError("A positive external corroboration ID is required")
    if decision not in {"APPROVE_AS_METRIC", "REJECT"}:
        raise ValueError("Crypto payment corroboration decision is invalid")
    if not isinstance(notes, str) or len(notes) > 2000:
        raise ValueError("Review notes must be bounded text")
    now_dt = datetime.now(timezone.utc)
    if decision == "APPROVE_AS_METRIC":
        if isinstance(claim_index, bool) or not isinstance(claim_index, int) or claim_index < 0:
            raise ValueError("A non-negative claim index is required")
        if not all(value is True for value in (
            company_attribution_confirmed, period_match_confirmed,
            independent_publisher_confirmed, publication_date_confirmed,
        )):
            raise ValueError("Company, period, publisher-independence, and publication-date confirmations are required")
        if not isinstance(method, str) or not method.strip() or len(method) > 1024:
            raise ValueError("A bounded reviewer method is required")
        if (isinstance(evidence_confidence, bool)
                or not isinstance(evidence_confidence, (int, float))
                or not math.isfinite(float(evidence_confidence))
                or not 0 <= evidence_confidence <= 1):
            raise ValueError("Evidence confidence must be finite and between zero and one")
        if (isinstance(metric_value, bool)
                or not isinstance(metric_value, (int, float))
                or not math.isfinite(float(metric_value))
                or not 0 <= metric_value <= 100):
            raise ValueError(
                "A separately assessed payment_activity metric_value from zero to one hundred is required"
            )
        try:
            published = datetime.fromisoformat(published_at.replace("Z", "+00:00"))
        except (AttributeError, TypeError, ValueError) as exc:
            raise ValueError("Published-at date must be ISO-8601") from exc
        if published.tzinfo is None or published.utcoffset() is None:
            raise ValueError("Published-at date must include a timezone")
        published = published.astimezone(timezone.utc)
        if published > now_dt + timedelta(minutes=5):
            raise ValueError("Publication date is materially in the future")
        if now_dt - published > timedelta(days=90):
            raise ValueError("External payment activity source is older than the 90-day freshness window")
        published_iso = published.isoformat()
    else:
        published_iso = None

    request = {
        "company_id": company_id, "corroboration_id": corroboration_id,
        "decision": decision, "claim_index": claim_index,
        "published_at": published_iso, "metric_value": metric_value,
        "method": method, "evidence_confidence": evidence_confidence,
        "company_attribution_confirmed": company_attribution_confirmed,
        "period_match_confirmed": period_match_confirmed,
        "independent_publisher_confirmed": independent_publisher_confirmed,
        "publication_date_confirmed": publication_date_confirmed,
        "notes": notes.strip(),
    }
    if review_request_id is not None:
        request["review_request_id"] = review_request_id

    def mutation(connection: Any) -> dict:
        candidate_row = connection.execute(
            """SELECT source_url,publisher_domain,retrieved_at,candidate_json,
                      review_status,qualification_usable
               FROM crypto_payment_external_corroboration
               WHERE corroboration_id=? AND company_id=?""",
            (corroboration_id, company_id),
        ).fetchone()
        if candidate_row is None:
            raise KeyError("External payment corroboration candidate was not found")
        if candidate_row["review_status"] != "UNREVIEWED" or candidate_row["qualification_usable"] != 0:
            raise ValueError("External payment corroboration candidate is not reviewable")
        existing_review = connection.execute(
            "SELECT 1 FROM crypto_payment_external_corroboration_reviews WHERE corroboration_id=?",
            (corroboration_id,),
        ).fetchone()
        if existing_review is not None:
            raise ValueError("External payment corroboration candidate has already been reviewed")
        candidate = json.loads(candidate_row["candidate_json"])
        if (candidate.get("record_type") != "CRYPTO_PAYMENT_EXTERNAL_CORROBORATION_CANDIDATE"
                or candidate.get("company_id") != company_id
                or candidate.get("review_status") != "UNREVIEWED"
                or candidate.get("qualification_usable") is not False):
            raise ValueError("External payment corroboration candidate payload is invalid")

        evidence_id = None
        metric_id = None
        selected_claim = None
        if decision == "APPROVE_AS_METRIC":
            company = connection.execute(
                "SELECT name,website FROM companies WHERE company_id=?", (company_id,),
            ).fetchone()
            if company is None:
                raise KeyError("Company was not found")
            if (candidate.get("company_official_website") != company["website"]
                    or candidate.get("company_name") != company["name"]
                    or candidate.get("source_url") != candidate_row["source_url"]
                    or candidate.get("publisher_domain") != candidate_row["publisher_domain"]
                    or candidate.get("retrieved_at") != candidate_row["retrieved_at"]):
                raise ValueError("External candidate identity or source metadata does not match the registered record")
            if (candidate.get("identity_match") not in {
                    "EXACT_COMPANY_NAME", "EXACT_COMPANY_NAME_AND_DOMAIN",
                    "EXACT_OFFICIAL_DOMAIN",
                }
                    or candidate.get("publisher_domain_differs_from_company") is not True):
                raise ValueError("Exact company attribution and a different publisher domain are required")
            if candidate.get("content_duplicate_status") != "NO_EXACT_DUPLICATE_FOUND":
                raise ValueError("Duplicate or syndicated article content cannot establish independent corroboration")
            if candidate.get("independence_assessment") != "DIFFERENT_DOMAIN_INDEPENDENCE_UNVERIFIED":
                raise ValueError("Publisher affiliation or independence status is not acceptable for review")
            official = urlparse(company["website"])
            official_host = (official.hostname or "").lower().removeprefix("www.").rstrip(".")
            provenance = candidate.get("source_provenance")
            if (not isinstance(provenance, dict)
                    or provenance.get("relationship_status") != "DIFFERENT_DOMAIN_INDEPENDENCE_UNVERIFIED"
                    or provenance.get("source_domain") != candidate_row["publisher_domain"]
                    or provenance.get("official_company_domain") != official_host):
                raise ValueError("Publisher source provenance is not eligible for independent review")
            parsed = urlparse(candidate_row["source_url"])
            try:
                valid_ports = parsed.port in (None, 443) and official.port in (None, 443)
            except ValueError:
                valid_ports = False
            publisher = (parsed.hostname or "").lower().removeprefix("www.").rstrip(".")
            official_host = (official.hostname or "").lower().removeprefix("www.").rstrip(".")
            same_site = (
                publisher == official_host or publisher.endswith("." + official_host)
                or official_host.endswith("." + publisher)
            ) if publisher and official_host else True
            if (parsed.scheme != "https" or official.scheme != "https" or not valid_ports
                    or parsed.username or parsed.password or same_site
                    or publisher != candidate_row["publisher_domain"]):
                raise ValueError("External publisher must be standard-port HTTPS and outside the company domain")
            claims = candidate.get("claims")
            if not isinstance(claims, list) or claim_index >= len(claims):
                raise ValueError("Selected external payment claim does not exist")
            selected_claim = claims[claim_index]
            if not isinstance(selected_claim, dict):
                raise ValueError("Selected external payment claim is invalid")
            if (selected_claim.get("claim_type") != "PAYMENT_VALUE_CLAIM"
                    or selected_claim.get("unit") != "USD"
                    or selected_claim.get("corroboration_status") != "EXTERNAL_CLAIM_MATCHES_FIRST_PARTY_CLAIM"
                    or selected_claim.get("first_party_claim_match_status")
                       != "EXACT_AMOUNT_UNIT_AND_EXPLICIT_PERIOD_MATCH_CANDIDATE"
                    or selected_claim.get("reporting_period_status") != "EXPLICIT"
                    or not isinstance(selected_claim.get("reporting_period_text"), str)
                    or not selected_claim.get("reporting_period_text").strip()):
                raise ValueError("Payment claim must exactly match a first-party USD amount and explicit reporting period")
            matching_ids = selected_claim.get("matching_first_party_claim_ids")
            if not isinstance(matching_ids, list) or not matching_ids:
                raise ValueError("A matching first-party claim reference is required")
            normalized = selected_claim.get("normalized_numeric_value")
            try:
                claim_amount = Decimal(str(normalized))
            except (InvalidOperation, ValueError):
                raise ValueError("External payment claim amount is invalid") from None
            if not claim_amount.is_finite() or claim_amount <= 0:
                raise ValueError("External payment claim amount must be finite and positive")
            if (
                isinstance(metric_value, bool)
                or not isinstance(metric_value, (int, float))
                or not math.isfinite(float(metric_value))
                or not 0 <= metric_value <= 100
            ):
                raise ValueError("Reviewed payment activity score must be between zero and one hundred")
            for first_party_id in matching_ids:
                if isinstance(first_party_id, bool) or not isinstance(first_party_id, int):
                    raise ValueError("First-party claim reference must be an integer")
                first_party = connection.execute(
                    """SELECT claim_type,normalized_numeric_value,unit,claim_json
                       FROM crypto_payment_metric_claims
                       WHERE claim_id=? AND company_id=?""",
                    (first_party_id, company_id),
                ).fetchone()
                stored = json.loads(first_party["claim_json"]) if first_party else {}
                if (first_party is None
                        or first_party["claim_type"] != selected_claim["claim_type"]
                        or Decimal(str(first_party["normalized_numeric_value"])) != claim_amount
                        or first_party["unit"] != selected_claim["unit"]
                        or stored.get("reporting_period_status") != "EXPLICIT"
                        or stored.get("reporting_period_text") != selected_claim["reporting_period_text"]):
                    raise ValueError("Referenced first-party claim does not match amount, unit, and explicit period")
            excerpt = selected_claim.get("excerpt")
            if not isinstance(excerpt, str) or not excerpt.strip():
                raise ValueError("External payment claim excerpt is required")
            evidence_cursor = connection.execute(
                """INSERT INTO evidence(
                       company_id,pipeline,source_name,source_url,claim,excerpt,
                       observed_at,confidence
                   ) VALUES(?,?,?,?,?,?,?,?)""",
                (company_id, "crypto_payments", publisher, candidate_row["source_url"],
                 "verified_payment_activity", excerpt.strip(), published_iso,
                 float(evidence_confidence)),
            )
            evidence_id = int(evidence_cursor.lastrowid)
            metric_cursor = connection.execute(
                """INSERT INTO reviewed_commercial_metrics(
                       company_id,pipeline,metric_name,value,source_url,observed_at,
                       method,reviewed_by,reviewed_at,created_at
                   ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (company_id, "crypto_payments", "payment_activity", float(request["metric_value"]),
                 candidate_row["source_url"], published_iso, method.strip(),
                 principal.subject, now_dt.isoformat(), now_dt.isoformat()),
            )
            metric_id = int(metric_cursor.lastrowid)

        review_json = {
            **request,
            "reviewer": principal.subject,
            "selected_claim": selected_claim,
            "evidence_id": evidence_id,
            "metric_id": metric_id,
        }
        review_cursor = connection.execute(
            """INSERT INTO crypto_payment_external_corroboration_reviews(
                   corroboration_id,company_id,decision,selected_claim_index,
                   evidence_id,metric_id,reviewer,reviewed_at,notes,review_json
               ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (corroboration_id, company_id, decision, claim_index,
             evidence_id, metric_id, principal.subject, now_dt.isoformat(),
             notes.strip(), json.dumps(review_json, sort_keys=True)),
        )
        request["review_id"] = int(review_cursor.lastrowid)
        request["evidence_id"] = evidence_id
        request["metric_id"] = metric_id
        if review_request_id is not None:
            _complete_review_action_request(
                connection, request_id=review_request_id,
                operation="crypto_payment_corroboration.review",
                maker_principal_id=maker_principal_id, checker=principal,
            )
        return {
            "review_id": int(review_cursor.lastrowid),
            "corroboration_id": corroboration_id,
            "decision": decision, "evidence_id": evidence_id,
            "metric_id": metric_id, "reviewed_by": principal.subject,
            "reviewed_at": now_dt.isoformat(),
        }

    return execute_protected_review_transaction(
        repository, principal, "crypto_payment_corroboration.review",
        idempotency_key=idempotency_key, request_payload=request,
        event_type="crypto_payment_external_corroboration.reviewed",
        entity_type="company", entity_id=company_id,
        audit_payload=request, mutation=mutation,
        maker_principal_id=maker_principal_id,
    )
