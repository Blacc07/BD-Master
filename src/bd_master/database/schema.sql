PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS companies (
    company_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    website TEXT NOT NULL,
    country TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS discovery_signals (
    signal_id TEXT PRIMARY KEY,
    pipeline TEXT NOT NULL,
    source_name TEXT NOT NULL,
    feed_url TEXT NOT NULL,
    article_url TEXT NOT NULL,
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    publisher TEXT,
    published_at TEXT,
    matched_terms_json TEXT NOT NULL DEFAULT '[]',
    observed_at TEXT NOT NULL,
    review_state TEXT NOT NULL DEFAULT 'NEW'
        CHECK(review_state IN ('NEW','IN_REVIEW','PROMOTED_TO_COMPANY','DISMISSED')),
    review_notes TEXT,
    company_id TEXT REFERENCES companies(company_id),
    reviewed_by TEXT,
    reviewed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_discovery_signals_pipeline_state
    ON discovery_signals(pipeline, review_state, observed_at);

CREATE TABLE IF NOT EXISTS evidence (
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

CREATE TRIGGER IF NOT EXISTS trg_evidence_no_update
BEFORE UPDATE ON evidence
BEGIN
    SELECT RAISE(ABORT, 'qualification evidence is immutable');
END;

CREATE TRIGGER IF NOT EXISTS trg_evidence_no_delete
BEFORE DELETE ON evidence
BEGIN
    SELECT RAISE(ABORT, 'qualification evidence is immutable');
END;

-- HFT account-control and trading-activity claims require a separate, explicit
-- analyst attestation. Evidence insertion alone never makes them qualifying.
CREATE TABLE IF NOT EXISTS hft_independent_evidence_reviews (
    review_id INTEGER PRIMARY KEY AUTOINCREMENT,
    evidence_id INTEGER NOT NULL UNIQUE REFERENCES evidence(evidence_id),
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    pipeline TEXT NOT NULL CHECK(pipeline='market_making_hft'),
    claim TEXT NOT NULL CHECK(claim IN (
        'company_exchange_account_control','verified_company_trading_activity'
    )),
    source_url TEXT NOT NULL,
    reviewer TEXT NOT NULL,
    reviewed_at TEXT NOT NULL,
    company_attribution_confirmed INTEGER NOT NULL CHECK(company_attribution_confirmed=1),
    claim_attribution_confirmed INTEGER NOT NULL CHECK(claim_attribution_confirmed=1),
    source_independence_confirmed INTEGER NOT NULL CHECK(source_independence_confirmed=1),
    notes TEXT NOT NULL CHECK(length(trim(notes)) >= 20)
);

CREATE TRIGGER IF NOT EXISTS trg_hft_independent_evidence_reviews_no_update
BEFORE UPDATE ON hft_independent_evidence_reviews
BEGIN
    SELECT RAISE(ABORT, 'HFT independent evidence reviews are immutable');
END;
CREATE TRIGGER IF NOT EXISTS trg_hft_independent_evidence_reviews_no_delete
BEFORE DELETE ON hft_independent_evidence_reviews
BEGIN
    SELECT RAISE(ABORT, 'HFT independent evidence reviews are immutable');
END;

CREATE TABLE IF NOT EXISTS opportunities (
    opportunity_id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    pipeline TEXT NOT NULL,
    status TEXT NOT NULL,
    score REAL NOT NULL DEFAULT 0,
    reasons_json TEXT NOT NULL DEFAULT '[]',
    UNIQUE(company_id, pipeline)
);

-- Service opportunities are distinct, durable commercial records under a deduplicated company.
-- Refreshes update last_seen and current evidence snapshots; source evidence remains immutable.
CREATE TABLE IF NOT EXISTS service_prospect_opportunities (
    opportunity_id TEXT PRIMARY KEY,
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    pipeline TEXT NOT NULL CHECK(pipeline IN ('market_making_hft','crypto_payments')),
    service_id TEXT NOT NULL CHECK(service_id IN (
        'hft-market-making','cex-dex-liquidity-management','crypto-payment-infrastructure'
    )),
    opportunity_type TEXT NOT NULL CHECK(opportunity_type IN (
        'market_making','hft','cex_dex_liquidity','crypto_payments_integration'
    )),
    status TEXT NOT NULL CHECK(status IN (
        'SERVICE_PROSPECT_CANDIDATE_REQUIRES_ANALYST_REVIEW','NO_LONGER_MATCHED'
    )),
    evidence_confidence REAL NOT NULL CHECK(evidence_confidence >= 0 AND evidence_confidence <= 100),
    reviewed_evidence_count INTEGER NOT NULL CHECK(reviewed_evidence_count >= 0),
    score_breakdown_json TEXT NOT NULL,
    recommendation_json TEXT NOT NULL,
    contacts_json TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    UNIQUE(company_id, service_id, opportunity_type),
    UNIQUE(opportunity_id, company_id, service_id)
);
CREATE INDEX IF NOT EXISTS idx_service_prospect_opportunities_service_status
    ON service_prospect_opportunities(service_id,status,last_seen_at);

CREATE TABLE IF NOT EXISTS contacts (
    contact_id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    full_name TEXT NOT NULL,
    role TEXT NOT NULL,
    source_url TEXT NOT NULL,
    publicly_listed INTEGER NOT NULL DEFAULT 1,
    email TEXT,
    UNIQUE(company_id, full_name, role, source_url)
);

CREATE TABLE IF NOT EXISTS audit_events (
    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_id TEXT NOT NULL,
    action TEXT NOT NULL,
    actor TEXT NOT NULL,
    details_json TEXT NOT NULL,
    occurred_at TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS trg_audit_events_no_update
BEFORE UPDATE ON audit_events
BEGIN
    SELECT RAISE(ABORT, 'audit events are immutable');
END;

CREATE TRIGGER IF NOT EXISTS trg_audit_events_no_delete
BEFORE DELETE ON audit_events
BEGIN
    SELECT RAISE(ABORT, 'audit events are immutable');
END;

CREATE TABLE IF NOT EXISTS qualification_decisions (
    decision_id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    pipeline TEXT NOT NULL,
    status TEXT NOT NULL,
    submission_eligible INTEGER NOT NULL CHECK(submission_eligible IN (0,1)),
    opportunity_score REAL NOT NULL,
    evidence_confidence REAL NOT NULL,
    decision_json TEXT NOT NULL,
    evaluated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_qualification_decisions_submission
    ON qualification_decisions(submission_eligible, pipeline, evaluated_at);


-- Explicit analyst-reviewed commercial metric observations. These are the
-- only reusable metric inputs for scheduled qualification evaluation.
CREATE TABLE IF NOT EXISTS reviewed_commercial_metrics (
    metric_id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    pipeline TEXT NOT NULL CHECK(pipeline IN ('market_making_hft','crypto_payments')),
    metric_name TEXT NOT NULL,
    value REAL NOT NULL CHECK(value >= 0 AND value <= 100),
    source_url TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    method TEXT NOT NULL,
    reviewed_by TEXT NOT NULL,
    reviewed_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(company_id,pipeline,metric_name,source_url,observed_at)
);
CREATE INDEX IF NOT EXISTS idx_reviewed_metrics_company_pipeline
    ON reviewed_commercial_metrics(company_id,pipeline,metric_name,observed_at);

CREATE TRIGGER IF NOT EXISTS trg_reviewed_commercial_metrics_no_update
BEFORE UPDATE ON reviewed_commercial_metrics
BEGIN
    SELECT RAISE(ABORT, 'reviewed commercial metrics are immutable');
END;

CREATE TRIGGER IF NOT EXISTS trg_reviewed_commercial_metrics_no_delete
BEFORE DELETE ON reviewed_commercial_metrics
BEGIN
    SELECT RAISE(ABORT, 'reviewed commercial metrics are immutable');
END;


-- Raw first-party research observations are retained separately from qualification evidence.
-- UNREVIEWED observations must never be consumed directly by qualification scoring.
CREATE TABLE IF NOT EXISTS research_page_observations (
    observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    purpose TEXT NOT NULL CHECK(purpose IN (
        'issuer_asset_registry','reserve_transparency','redemption'
    )),
    source_url TEXT NOT NULL,
    page_title TEXT NOT NULL,
    page_text TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'UNREVIEWED'
        CHECK(review_status = 'UNREVIEWED'),
    qualification_effect TEXT NOT NULL DEFAULT 'NONE'
        CHECK(qualification_effect = 'NONE'),
    observation_json TEXT NOT NULL,
    UNIQUE(company_id, purpose, source_url, retrieved_at)
);

CREATE INDEX IF NOT EXISTS idx_research_pages_company_purpose
    ON research_page_observations(company_id, purpose, retrieved_at);


-- HFT activity language assessments are isolated from qualification evidence.
-- They remain unreviewed and cannot be used by scoring or hard-gate logic.
CREATE TABLE IF NOT EXISTS hft_activity_assessments (
    assessment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    source_url TEXT NOT NULL,
    page_title TEXT NOT NULL DEFAULT '',
    retrieved_at TEXT NOT NULL,
    assessment_json TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'UNREVIEWED' CHECK(review_status = 'UNREVIEWED'),
    qualification_usable INTEGER NOT NULL DEFAULT 0 CHECK(qualification_usable = 0),
    created_at TEXT NOT NULL,
    UNIQUE(company_id, source_url, retrieved_at)
);

CREATE INDEX IF NOT EXISTS idx_hft_activity_assessments_company
    ON hft_activity_assessments(company_id, retrieved_at);


-- First-party business crypto-payment language assessments remain non-qualifying.
CREATE TABLE IF NOT EXISTS crypto_payment_assessments (
    assessment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    source_url TEXT NOT NULL,
    page_title TEXT NOT NULL DEFAULT '',
    retrieved_at TEXT NOT NULL,
    assessment_json TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'UNREVIEWED' CHECK(review_status = 'UNREVIEWED'),
    qualification_usable INTEGER NOT NULL DEFAULT 0 CHECK(qualification_usable = 0),
    created_at TEXT NOT NULL,
    UNIQUE(company_id, source_url, retrieved_at)
);

CREATE INDEX IF NOT EXISTS idx_crypto_payment_assessments_company
    ON crypto_payment_assessments(company_id, retrieved_at);

-- External RSS activity matches are candidate corroboration, never qualification evidence.
CREATE TABLE IF NOT EXISTS corroboration_candidates (
    candidate_id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    signal_id TEXT NOT NULL REFERENCES discovery_signals(signal_id),
    pipeline TEXT NOT NULL,
    source_url TEXT NOT NULL,
    source_domain TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN (
        'INDEPENDENT_SUPPORT_CANDIDATE','NO_EXPLICIT_ACTIVITY_MATCH','NON_INDEPENDENT_SOURCE'
    )),
    assessment_json TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'UNREVIEWED' CHECK(review_status = 'UNREVIEWED'),
    qualification_usable INTEGER NOT NULL DEFAULT 0 CHECK(qualification_usable = 0),
    created_at TEXT NOT NULL,
    UNIQUE(company_id, signal_id)
);
CREATE INDEX IF NOT EXISTS idx_corroboration_company
    ON corroboration_candidates(company_id, pipeline, candidate_id);


-- Exact article/company text matches remain candidates, never automatic ownership links.
CREATE TABLE IF NOT EXISTS signal_identity_match_candidates (
    candidate_id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    signal_id TEXT NOT NULL REFERENCES discovery_signals(signal_id),
    pipeline TEXT NOT NULL,
    source_url TEXT NOT NULL,
    match_method TEXT NOT NULL CHECK(match_method IN (
        'EXACT_OFFICIAL_DOMAIN_MENTION','EXACT_COMPANY_NAME_MENTION'
    )),
    status TEXT NOT NULL CHECK(status IN (
        'IDENTITY_MATCH_CANDIDATE','AMBIGUOUS_IDENTITY_CANDIDATE'
    )),
    match_json TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'UNREVIEWED' CHECK(review_status = 'UNREVIEWED'),
    qualification_usable INTEGER NOT NULL DEFAULT 0 CHECK(qualification_usable = 0),
    created_at TEXT NOT NULL,
    UNIQUE(company_id, signal_id)
);
CREATE INDEX IF NOT EXISTS idx_identity_match_candidates_company
    ON signal_identity_match_candidates(company_id, pipeline, candidate_id);


-- Identity plus activity language remains a separate, non-qualifying candidate layer.
CREATE TABLE IF NOT EXISTS identity_activity_candidates (
    convergence_id INTEGER PRIMARY KEY AUTOINCREMENT,
    identity_candidate_id INTEGER NOT NULL REFERENCES signal_identity_match_candidates(candidate_id),
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    signal_id TEXT NOT NULL REFERENCES discovery_signals(signal_id),
    pipeline TEXT NOT NULL,
    source_url TEXT NOT NULL,
    status TEXT NOT NULL,
    assessment_json TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'UNREVIEWED' CHECK(review_status = 'UNREVIEWED'),
    qualification_usable INTEGER NOT NULL DEFAULT 0 CHECK(qualification_usable = 0),
    created_at TEXT NOT NULL,
    UNIQUE(identity_candidate_id)
);
CREATE INDEX IF NOT EXISTS idx_identity_activity_company
    ON identity_activity_candidates(company_id, pipeline, convergence_id);


-- Exact-symbol exchange snapshots remain raw, unreviewed market context.
-- They cannot be consumed directly as qualification evidence or metrics.
CREATE TABLE IF NOT EXISTS hft_market_observations (
    observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    symbol TEXT NOT NULL,
    attribution_source_url TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    snapshot_json TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'UNREVIEWED' CHECK(review_status='UNREVIEWED'),
    qualification_usable INTEGER NOT NULL DEFAULT 0 CHECK(qualification_usable=0),
    created_at TEXT NOT NULL,
    UNIQUE(company_id, symbol, observed_at)
);
CREATE INDEX IF NOT EXISTS idx_hft_market_observations_company
    ON hft_market_observations(company_id, observed_at);


-- Explicit company-published payment metrics are isolated as unreviewed claims.
-- They are not qualification evidence until independently reviewed and corroborated.
CREATE TABLE IF NOT EXISTS crypto_payment_metric_claims (
    claim_id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    source_url TEXT NOT NULL,
    claim_type TEXT NOT NULL CHECK(claim_type IN (
        'PAYMENT_VALUE_CLAIM','PAYMENT_ACTIVITY_COUNT_CLAIM'
    )),
    raw_value_text TEXT NOT NULL,
    normalized_numeric_value TEXT NOT NULL,
    unit TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    claim_json TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'UNREVIEWED'
        CHECK(review_status = 'UNREVIEWED'),
    qualification_usable INTEGER NOT NULL DEFAULT 0
        CHECK(qualification_usable = 0),
    created_at TEXT NOT NULL,
    UNIQUE(company_id, source_url, claim_type, raw_value_text, observed_at)
);
CREATE INDEX IF NOT EXISTS idx_crypto_payment_metric_claims_company
    ON crypto_payment_metric_claims(company_id, observed_at);


-- Analyst decisions on extracted first-party payment claims are append-only.
-- Only an explicit approval creates reviewed evidence and a reviewed metric.
CREATE TABLE IF NOT EXISTS crypto_payment_metric_claim_reviews (
    review_id INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_id INTEGER NOT NULL UNIQUE REFERENCES crypto_payment_metric_claims(claim_id),
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    decision TEXT NOT NULL CHECK(decision IN ('APPROVE_AS_METRIC','REJECT')),
    metric_id INTEGER REFERENCES reviewed_commercial_metrics(metric_id),
    evidence_id INTEGER REFERENCES evidence(evidence_id),
    reviewer TEXT NOT NULL,
    reviewed_at TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    review_json TEXT NOT NULL,
    CHECK(
        (decision='APPROVE_AS_METRIC' AND metric_id IS NOT NULL AND evidence_id IS NOT NULL)
        OR (decision='REJECT' AND metric_id IS NULL AND evidence_id IS NULL)
    )
);
CREATE INDEX IF NOT EXISTS idx_payment_metric_claim_reviews_company
    ON crypto_payment_metric_claim_reviews(company_id, reviewed_at);

CREATE TRIGGER IF NOT EXISTS trg_payment_metric_claim_reviews_no_update
BEFORE UPDATE ON crypto_payment_metric_claim_reviews
BEGIN
    SELECT RAISE(ABORT, 'payment metric claim reviews are immutable');
END;

CREATE TRIGGER IF NOT EXISTS trg_payment_metric_claim_reviews_no_delete
BEFORE DELETE ON crypto_payment_metric_claim_reviews
BEGIN
    SELECT RAISE(ABORT, 'payment metric claim reviews are immutable');
END;


-- External article numeric claims are candidate corroboration, not verified evidence.
CREATE TABLE IF NOT EXISTS crypto_payment_external_corroboration (
    corroboration_id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    source_url TEXT NOT NULL,
    publisher_domain TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    candidate_json TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'UNREVIEWED'
        CHECK(review_status = 'UNREVIEWED'),
    qualification_usable INTEGER NOT NULL DEFAULT 0
        CHECK(qualification_usable = 0),
    created_at TEXT NOT NULL,
    UNIQUE(company_id, source_url, retrieved_at)
);
CREATE INDEX IF NOT EXISTS idx_crypto_payment_external_corroboration_company
    ON crypto_payment_external_corroboration(company_id, retrieved_at);

CREATE TABLE IF NOT EXISTS crypto_payment_external_corroboration_reviews (
    review_id INTEGER PRIMARY KEY AUTOINCREMENT,
    corroboration_id INTEGER NOT NULL UNIQUE
        REFERENCES crypto_payment_external_corroboration(corroboration_id),
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    decision TEXT NOT NULL CHECK(decision IN ('APPROVE_AS_METRIC','REJECT')),
    selected_claim_index INTEGER,
    evidence_id INTEGER REFERENCES evidence(evidence_id),
    metric_id INTEGER REFERENCES reviewed_commercial_metrics(metric_id),
    reviewer TEXT NOT NULL,
    reviewed_at TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    review_json TEXT NOT NULL CHECK(json_valid(review_json)),
    CHECK(
        (decision='REJECT' AND evidence_id IS NULL AND metric_id IS NULL)
        OR
        (decision='APPROVE_AS_METRIC' AND selected_claim_index IS NOT NULL
          AND evidence_id IS NOT NULL AND metric_id IS NOT NULL)
    )
);
CREATE TRIGGER IF NOT EXISTS trg_crypto_payment_external_corroboration_reviews_no_update
BEFORE UPDATE ON crypto_payment_external_corroboration_reviews
BEGIN
    SELECT RAISE(ABORT, 'crypto payment corroboration reviews are immutable');
END;
CREATE TRIGGER IF NOT EXISTS trg_crypto_payment_external_corroboration_reviews_no_delete
BEFORE DELETE ON crypto_payment_external_corroboration_reviews
BEGIN
    SELECT RAISE(ABORT, 'crypto payment corroboration reviews cannot be deleted');
END;


-- Publicly disclosed decision-makers remain unreviewed candidates until an
-- analyst explicitly confirms the record. They are not contacts or evidence.
CREATE TABLE IF NOT EXISTS public_contact_candidates (
    candidate_id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    full_name TEXT NOT NULL,
    role TEXT NOT NULL,
    email TEXT,
    source_url TEXT NOT NULL,
    source_type TEXT NOT NULL CHECK(source_type = 'SCHEMA_ORG_PERSON_JSON_LD'),
    retrieved_at TEXT NOT NULL,
    candidate_json TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'UNREVIEWED'
        CHECK(review_status = 'UNREVIEWED'),
    qualification_effect TEXT NOT NULL DEFAULT 'NONE'
        CHECK(qualification_effect = 'NONE'),
    created_at TEXT NOT NULL,
    UNIQUE(company_id, full_name, role, source_url)
);
CREATE INDEX IF NOT EXISTS idx_public_contact_candidates_company
    ON public_contact_candidates(company_id, review_status, candidate_id);


-- Analyst decisions are append-only and separate from immutable discovery candidates.
CREATE TABLE IF NOT EXISTS public_contact_candidate_reviews (
    review_id INTEGER PRIMARY KEY AUTOINCREMENT,
    candidate_id INTEGER NOT NULL UNIQUE REFERENCES public_contact_candidates(candidate_id),
    decision TEXT NOT NULL CHECK(decision IN ('APPROVE_AS_CONTACT','REJECT')),
    reviewed_by TEXT NOT NULL,
    reviewed_at TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT ''
);

CREATE TRIGGER IF NOT EXISTS trg_public_contact_candidate_reviews_no_update
BEFORE UPDATE ON public_contact_candidate_reviews
BEGIN
    SELECT RAISE(ABORT, 'public contact candidate reviews are immutable');
END;

CREATE TRIGGER IF NOT EXISTS trg_public_contact_candidate_reviews_no_delete
BEFORE DELETE ON public_contact_candidate_reviews
BEGIN
    SELECT RAISE(ABORT, 'public contact candidate reviews are immutable');
END;


-- Automated first-party source/identity/wording assessments are persisted for
-- auditability, but remain unreviewed and structurally non-qualifying.
CREATE TABLE IF NOT EXISTS first_party_verification_assessments (
    assessment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    pipeline TEXT NOT NULL CHECK(pipeline IN ('market_making_hft','crypto_payments')),
    source_url TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    assessment_status TEXT NOT NULL CHECK(assessment_status IN (
        'SOURCE_AND_IDENTITY_VERIFIED','IDENTITY_NOT_ESTABLISHED','STALE'
    )),
    verified_claim_count INTEGER NOT NULL CHECK(verified_claim_count >= 0),
    assessment_json TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'UNREVIEWED' CHECK(review_status='UNREVIEWED'),
    qualification_usable INTEGER NOT NULL DEFAULT 0 CHECK(qualification_usable=0),
    created_at TEXT NOT NULL,
    UNIQUE(company_id,pipeline,source_url,retrieved_at)
);
CREATE INDEX IF NOT EXISTS idx_first_party_verification_company
    ON first_party_verification_assessments(company_id,pipeline,retrieved_at);


-- Verification assessments are append-only: even direct SQL updates/deletes
-- must not rewrite the audit trail after persistence.
CREATE TRIGGER IF NOT EXISTS trg_first_party_verification_no_update
BEFORE UPDATE ON first_party_verification_assessments
BEGIN
    SELECT RAISE(ABORT, 'first-party verification assessments are immutable');
END;

CREATE TRIGGER IF NOT EXISTS trg_first_party_verification_no_delete
BEFORE DELETE ON first_party_verification_assessments
BEGIN
    SELECT RAISE(ABORT, 'first-party verification assessments are immutable');
END;


-- Explicit analyst decisions promote only the claims in a verified first-party
-- assessment into pipeline-scoped evidence; the source assessment stays immutable.
CREATE TABLE IF NOT EXISTS first_party_verification_reviews (
    review_id INTEGER PRIMARY KEY AUTOINCREMENT,
    assessment_id INTEGER NOT NULL UNIQUE
        REFERENCES first_party_verification_assessments(assessment_id),
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    decision TEXT NOT NULL CHECK(decision IN ('APPROVE_AS_EVIDENCE','REJECT')),
    evidence_count INTEGER NOT NULL DEFAULT 0 CHECK(evidence_count >= 0),
    reviewer TEXT NOT NULL,
    reviewed_at TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    review_json TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS trg_first_party_verification_review_no_update
BEFORE UPDATE ON first_party_verification_reviews
BEGIN
    SELECT RAISE(ABORT, 'first-party verification review decisions are immutable');
END;
CREATE TRIGGER IF NOT EXISTS trg_first_party_verification_review_no_delete
BEFORE DELETE ON first_party_verification_reviews
BEGIN
    SELECT RAISE(ABORT, 'first-party verification review decisions are immutable');
END;


-- HFT external article claims remain unreviewed corroboration candidates.
-- They are never inserted into qualification evidence or commercial metrics.
CREATE TABLE IF NOT EXISTS hft_external_corroboration (
    corroboration_id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    source_url TEXT NOT NULL,
    publisher_domain TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    candidate_json TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'UNREVIEWED'
        CHECK(review_status = 'UNREVIEWED'),
    qualification_usable INTEGER NOT NULL DEFAULT 0
        CHECK(qualification_usable = 0),
    created_at TEXT NOT NULL,
    UNIQUE(company_id, source_url, retrieved_at)
);
CREATE INDEX IF NOT EXISTS idx_hft_external_corroboration_company
    ON hft_external_corroboration(company_id, retrieved_at);

CREATE TRIGGER IF NOT EXISTS trg_hft_external_corroboration_no_update
BEFORE UPDATE ON hft_external_corroboration
BEGIN
    SELECT RAISE(ABORT, 'HFT external corroboration records are immutable');
END;

CREATE TRIGGER IF NOT EXISTS trg_hft_external_corroboration_no_delete
BEFORE DELETE ON hft_external_corroboration
BEGIN
    SELECT RAISE(ABORT, 'HFT external corroboration records are immutable');
END;


-- Explicit analyst decisions are separate from immutable HFT article candidates.
-- Approval can create reviewed evidence and a commercial metric only after the
-- analyst attests to exact company attribution and independent publication.
CREATE TABLE IF NOT EXISTS hft_external_corroboration_reviews (
    review_id INTEGER PRIMARY KEY AUTOINCREMENT,
    corroboration_id INTEGER NOT NULL UNIQUE
        REFERENCES hft_external_corroboration(corroboration_id),
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    decision TEXT NOT NULL CHECK(decision IN ('APPROVE_AS_EVIDENCE','REJECT')),
    metric_id INTEGER REFERENCES reviewed_commercial_metrics(metric_id),
    evidence_id INTEGER REFERENCES evidence(evidence_id),
    reviewer TEXT NOT NULL,
    reviewed_at TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    review_json TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS trg_hft_corroboration_review_no_update
BEFORE UPDATE ON hft_external_corroboration_reviews
BEGIN
    SELECT RAISE(ABORT, 'HFT corroboration review decisions are immutable');
END;
CREATE TRIGGER IF NOT EXISTS trg_hft_corroboration_review_no_delete
BEFORE DELETE ON hft_external_corroboration_reviews
BEGIN
    SELECT RAISE(ABORT, 'HFT corroboration review decisions are immutable');
END;

-- Server-side reviewer assignments are keyed only by the validated OIDC issuer
-- and subject. Token roles are not a substitute for these current assignments.
CREATE TABLE IF NOT EXISTS reviewer_principals (
    issuer TEXT NOT NULL CHECK(length(trim(issuer)) > 0),
    subject TEXT NOT NULL CHECK(length(trim(subject)) > 0),
    tenant_id TEXT NOT NULL CHECK(length(trim(tenant_id)) > 0),
    enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN (0,1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(issuer, subject)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS reviewer_capabilities (
    issuer TEXT NOT NULL,
    subject TEXT NOT NULL,
    capability TEXT NOT NULL CHECK(length(trim(capability)) > 0),
    granted_at TEXT NOT NULL,
    granted_by TEXT NOT NULL CHECK(length(trim(granted_by)) > 0),
    PRIMARY KEY(issuer, subject, capability),
    FOREIGN KEY(issuer, subject)
        REFERENCES reviewer_principals(issuer, subject) ON DELETE CASCADE
) WITHOUT ROWID;

CREATE INDEX IF NOT EXISTS idx_reviewer_capabilities_principal
    ON reviewer_capabilities(issuer, subject);

-- Reviewer administration requests are authored by the authenticated maker.
-- Approval changes only decision metadata; the requested action and target are immutable.
CREATE TABLE IF NOT EXISTS review_action_requests (
    request_id TEXT PRIMARY KEY,
    maker_issuer TEXT NOT NULL,
    maker_subject TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    operation TEXT NOT NULL CHECK(operation IN (
        'signal.promote','evidence.create','reviewed_metric.create','payment_claim.review','hft_corroboration.review','crypto_payment_corroboration.review','first_party_verification.review',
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
CREATE INDEX IF NOT EXISTS idx_review_action_requests_pending
    ON review_action_requests(status,created_at);
CREATE TRIGGER IF NOT EXISTS trg_review_action_requests_immutable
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
CREATE TRIGGER IF NOT EXISTS trg_review_action_requests_no_delete
BEFORE DELETE ON review_action_requests
BEGIN
    SELECT RAISE(ABORT, 'review action requests cannot be deleted');
END;

CREATE TABLE IF NOT EXISTS reviewer_admin_requests (
    request_id TEXT PRIMARY KEY,
    maker_issuer TEXT NOT NULL,
    maker_subject TEXT NOT NULL,
    tenant_id TEXT NOT NULL,
    action TEXT NOT NULL CHECK(action IN ('PROVISION','REVOKE')),
    target_subject TEXT NOT NULL,
    capabilities_json TEXT NOT NULL CHECK(json_valid(capabilities_json)),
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
CREATE INDEX IF NOT EXISTS idx_reviewer_admin_requests_pending
    ON reviewer_admin_requests(status,created_at);
CREATE TRIGGER IF NOT EXISTS trg_reviewer_admin_requests_immutable
BEFORE UPDATE ON reviewer_admin_requests
WHEN OLD.request_id IS NOT NEW.request_id
  OR OLD.maker_issuer IS NOT NEW.maker_issuer
  OR OLD.maker_subject IS NOT NEW.maker_subject
  OR OLD.tenant_id IS NOT NEW.tenant_id
  OR OLD.action IS NOT NEW.action
  OR OLD.target_subject IS NOT NEW.target_subject
  OR OLD.capabilities_json IS NOT NEW.capabilities_json
  OR OLD.notes IS NOT NEW.notes
  OR OLD.created_at IS NOT NEW.created_at
  OR OLD.status <> 'PENDING'
  OR NEW.status NOT IN ('APPROVED','REJECTED')
BEGIN
    SELECT RAISE(ABORT, 'reviewer administration request is immutable or already decided');
END;
CREATE TRIGGER IF NOT EXISTS trg_reviewer_admin_requests_no_delete
BEFORE DELETE ON reviewer_admin_requests
BEGIN
    SELECT RAISE(ABORT, 'reviewer administration requests cannot be deleted');
END;

-- Immutable audit payloads are written in the same DB transaction as the
-- protected state change. Delivery bookkeeping is isolated in a mutable table.
CREATE TABLE IF NOT EXISTS audit_outbox_events (
    outbox_event_id TEXT PRIMARY KEY,
    event_type TEXT NOT NULL CHECK(length(trim(event_type)) > 0),
    actor_issuer TEXT NOT NULL CHECK(length(trim(actor_issuer)) > 0),
    actor_subject TEXT NOT NULL CHECK(length(trim(actor_subject)) > 0),
    entity_type TEXT NOT NULL CHECK(length(trim(entity_type)) > 0),
    entity_id TEXT NOT NULL CHECK(length(trim(entity_id)) > 0),
    payload_json TEXT NOT NULL CHECK(json_valid(payload_json)),
    payload_sha256 TEXT NOT NULL CHECK(length(payload_sha256) = 64),
    occurred_at TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS trg_audit_outbox_events_no_update
BEFORE UPDATE ON audit_outbox_events
BEGIN
    SELECT RAISE(ABORT, 'audit outbox event payloads are immutable');
END;
CREATE TRIGGER IF NOT EXISTS trg_audit_outbox_events_no_delete
BEFORE DELETE ON audit_outbox_events
BEGIN
    SELECT RAISE(ABORT, 'audit outbox event payloads are immutable');
END;

CREATE TABLE IF NOT EXISTS audit_outbox_delivery (
    outbox_event_id TEXT PRIMARY KEY REFERENCES audit_outbox_events(outbox_event_id),
    state TEXT NOT NULL DEFAULT 'PENDING'
        CHECK(state IN ('PENDING','IN_FLIGHT','RETRY','ACKNOWLEDGED','DEAD_LETTER')),
    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK(attempt_count >= 0),
    available_at TEXT NOT NULL,
    lease_owner TEXT,
    lease_expires_at TEXT,
    acknowledged_at TEXT,
    sink_receipt TEXT,
    last_error_code TEXT,
    updated_at TEXT NOT NULL,
    CHECK(
        (state='IN_FLIGHT' AND lease_owner IS NOT NULL AND lease_expires_at IS NOT NULL)
        OR (state<>'IN_FLIGHT' AND lease_owner IS NULL AND lease_expires_at IS NULL)
    ),
    CHECK(
        (state='ACKNOWLEDGED' AND acknowledged_at IS NOT NULL AND sink_receipt IS NOT NULL)
        OR (state<>'ACKNOWLEDGED' AND acknowledged_at IS NULL AND sink_receipt IS NULL)
    )
);
CREATE INDEX IF NOT EXISTS idx_audit_outbox_delivery_ready
    ON audit_outbox_delivery(state, available_at, updated_at);

CREATE TRIGGER IF NOT EXISTS trg_audit_outbox_delivery_no_delete
BEFORE DELETE ON audit_outbox_delivery
BEGIN
    SELECT RAISE(ABORT, 'audit outbox delivery records cannot be deleted');
END;

CREATE TRIGGER IF NOT EXISTS trg_audit_outbox_delivery_state_machine
BEFORE UPDATE ON audit_outbox_delivery
WHEN
    OLD.state IN ('ACKNOWLEDGED','DEAD_LETTER')
    OR (OLD.state='PENDING' AND NEW.state NOT IN ('PENDING','IN_FLIGHT'))
    OR (OLD.state='RETRY' AND NEW.state NOT IN ('RETRY','IN_FLIGHT'))
    OR (OLD.state='IN_FLIGHT' AND NEW.state NOT IN (
        'IN_FLIGHT','RETRY','ACKNOWLEDGED','DEAD_LETTER'
    ))
    OR (NEW.attempt_count < OLD.attempt_count)
    OR (NEW.attempt_count > OLD.attempt_count + 1)
    OR (NEW.attempt_count = OLD.attempt_count + 1 AND NEW.state <> 'IN_FLIGHT')
BEGIN
    SELECT RAISE(ABORT, 'invalid audit outbox delivery state transition');
END;

-- Idempotency requests bind one key to one authenticated principal and
-- canonical request digest. Result publication is immutable and one-time.
CREATE TABLE IF NOT EXISTS review_idempotency_requests (
    issuer TEXT NOT NULL CHECK(length(trim(issuer)) > 0),
    subject TEXT NOT NULL CHECK(length(trim(subject)) > 0),
    idempotency_key TEXT NOT NULL CHECK(length(idempotency_key) BETWEEN 16 AND 128),
    request_sha256 TEXT NOT NULL CHECK(length(request_sha256) = 64),
    created_at TEXT NOT NULL,
    PRIMARY KEY(issuer,subject,idempotency_key)
) WITHOUT ROWID;

CREATE TRIGGER IF NOT EXISTS trg_review_idempotency_requests_no_update
BEFORE UPDATE ON review_idempotency_requests
BEGIN
    SELECT RAISE(ABORT, 'review idempotency requests are immutable');
END;
CREATE TRIGGER IF NOT EXISTS trg_review_idempotency_requests_no_delete
BEFORE DELETE ON review_idempotency_requests
BEGIN
    SELECT RAISE(ABORT, 'review idempotency requests are immutable');
END;

CREATE TABLE IF NOT EXISTS review_idempotency_results (
    issuer TEXT NOT NULL,
    subject TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    response_json TEXT NOT NULL CHECK(json_valid(response_json)),
    completed_at TEXT NOT NULL,
    PRIMARY KEY(issuer,subject,idempotency_key),
    FOREIGN KEY(issuer,subject,idempotency_key)
        REFERENCES review_idempotency_requests(issuer,subject,idempotency_key)
) WITHOUT ROWID;

CREATE TRIGGER IF NOT EXISTS trg_review_idempotency_results_no_update
BEFORE UPDATE ON review_idempotency_results
BEGIN
    SELECT RAISE(ABORT, 'review idempotency results are immutable');
END;
CREATE TRIGGER IF NOT EXISTS trg_review_idempotency_results_no_delete
BEFORE DELETE ON review_idempotency_results
BEGIN
    SELECT RAISE(ABORT, 'review idempotency results are immutable');
END;


-- Commercial-intelligence extension: person/company/service relationships,
-- public contact routes, procurement events, commercial signals and providers.
-- These are immutable research candidates, not qualification evidence.
CREATE TABLE IF NOT EXISTS person_relationships (
    relationship_id INTEGER PRIMARY KEY AUTOINCREMENT,
    person_key TEXT NOT NULL,
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    service_id TEXT NOT NULL CHECK(service_id IN (
        'hft-market-making','cex-dex-liquidity-management',
        'crypto-payment-infrastructure'
    )),
    full_name TEXT NOT NULL,
    observed_title TEXT NOT NULL,
    normalized_role TEXT NOT NULL,
    role_category TEXT NOT NULL,
    seniority TEXT NOT NULL,
    role_status TEXT NOT NULL DEFAULT 'UNKNOWN'
        CHECK(role_status IN ('CURRENT','FORMER','UNKNOWN')),
    role_source TEXT NOT NULL,
    role_verified_at TEXT,
    source_url TEXT NOT NULL,
    source_excerpt TEXT NOT NULL,
    first_observed_at TEXT NOT NULL,
    last_verified_at TEXT NOT NULL,
    decision_authority_status TEXT NOT NULL DEFAULT 'UNKNOWN',
    review_status TEXT NOT NULL DEFAULT 'UNREVIEWED'
        CHECK(review_status='UNREVIEWED'),
    qualification_effect TEXT NOT NULL DEFAULT 'NONE'
        CHECK(qualification_effect='NONE'),
    relationship_json TEXT NOT NULL,
    UNIQUE(company_id,person_key,service_id,source_url)
);
CREATE INDEX IF NOT EXISTS idx_person_relationship_company_service
    ON person_relationships(company_id,service_id,review_status);

CREATE TABLE IF NOT EXISTS contact_channels (
    channel_id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    relationship_id INTEGER REFERENCES person_relationships(relationship_id),
    channel_type TEXT NOT NULL CHECK(channel_type IN (
        'OFFICIAL_WORK_EMAIL','OFFICIAL_CONTACT_FORM','OFFICIAL_TELEGRAM',
        'OFFICIAL_X_PROFILE','PUBLIC_LINKEDIN_PROFILE','OFFICIAL_BUSINESS_PHONE',
        'OTHER_PUBLIC_BUSINESS_CHANNEL'
    )),
    channel_value TEXT NOT NULL,
    source_url TEXT NOT NULL,
    source_excerpt TEXT NOT NULL,
    verification_status TEXT NOT NULL CHECK(verification_status IN (
        'PUBLISHED_BY_COMPANY','LINKED_FROM_OFFICIAL_DOMAIN',
        'IDENTITY_MATCH_CONFIRMED','DOMAIN_CHECKED_ONLY','UNVERIFIED',
        'STALE','CONTRADICTED'
    )),
    first_observed_at TEXT NOT NULL,
    last_verified_at TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'UNREVIEWED'
        CHECK(review_status='UNREVIEWED'),
    qualification_effect TEXT NOT NULL DEFAULT 'NONE'
        CHECK(qualification_effect='NONE'),
    channel_json TEXT NOT NULL,
    UNIQUE(company_id,channel_type,channel_value,source_url)
);
CREATE INDEX IF NOT EXISTS idx_contact_channels_company
    ON contact_channels(company_id,review_status);

CREATE TABLE IF NOT EXISTS procurement_events (
    procurement_id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    service_id TEXT NOT NULL CHECK(service_id IN (
        'hft-market-making','cex-dex-liquidity-management',
        'crypto-payment-infrastructure'
    )),
    procurement_title TEXT NOT NULL,
    procurement_type TEXT NOT NULL,
    procurement_status TEXT NOT NULL CHECK(procurement_status IN (
        'OPEN_RFP','OPEN_TENDER','ACTIVE_VENDOR_SELECTION',
        'EXPLICIT_EXTERNAL_PARTNER_SEARCH','MANDATE_AUTHORIZED_CONTINGENT',
        'NEED_IDENTIFIED_NO_PROCUREMENT','INFERRED_NEED','EXISTING_PROVIDER',
        'PROCUREMENT_CLOSED','PROCUREMENT_CANCELLED','HISTORICAL','UNKNOWN'
    )),
    buying_intent_class TEXT NOT NULL CHECK(buying_intent_class IN (
        'ACTIVE_PROCUREMENT','EXPLICIT_NEED','MANDATE_AUTHORIZED_CONTINGENT',
        'STRONG_TRIGGER','INFERRED_NEED','EXISTING_PROVIDER','HISTORICAL_NEED',
        'NO_DEMONSTRATED_NEED','UNKNOWN'
    )),
    buyer_entity TEXT,
    requested_deliverables TEXT,
    external_provider_required INTEGER CHECK(external_provider_required IN (0,1)),
    budget_amount TEXT,
    budget_currency TEXT,
    budget_status TEXT,
    submission_deadline TEXT,
    source_url TEXT NOT NULL,
    supporting_excerpt TEXT NOT NULL,
    publication_date TEXT,
    last_verified_at TEXT NOT NULL,
    source_attribution_verified INTEGER NOT NULL DEFAULT 0
        CHECK(source_attribution_verified IN (0,1)),
    review_status TEXT NOT NULL DEFAULT 'UNREVIEWED'
        CHECK(review_status='UNREVIEWED'),
    qualification_effect TEXT NOT NULL DEFAULT 'NONE'
        CHECK(qualification_effect='NONE'),
    procurement_json TEXT NOT NULL,
    UNIQUE(company_id,service_id,source_url,procurement_title)
);
CREATE INDEX IF NOT EXISTS idx_procurement_company_service
    ON procurement_events(company_id,service_id,procurement_status,last_verified_at);

CREATE TABLE IF NOT EXISTS commercial_signals (
    signal_record_id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    service_id TEXT NOT NULL CHECK(service_id IN (
        'hft-market-making','cex-dex-liquidity-management',
        'crypto-payment-infrastructure'
    )),
    signal_type TEXT NOT NULL CHECK(signal_type IN (
        'PROCUREMENT','EXTERNAL_PARTNER_REQUEST','TREASURY_AUTHORIZATION',
        'GOVERNANCE_DISCUSSION','OPERATIONAL_PROBLEM','FUNDING','EXPANSION',
        'HIRING','LEADERSHIP_CHANGE','PRODUCT_LAUNCH','EXISTING_PROVIDER',
        'PROVIDER_TERMINATION','LISTING_ANNOUNCEMENT','INTERNAL_CAPABILITY_BUILD',
        'MARKET_QUALITY_OBSERVATION','MARKET_EXPANSION','HFT_ACTIVITY',
        'MARKET_MAKING_ACTIVITY','CEX_DEX_LIQUIDITY_ACTIVITY',
        'PAYMENT_PLATFORM_ACTIVITY','CRYPTO_PAYMENT_SUPPORT'
    )),
    event_time TEXT,
    observed_at TEXT NOT NULL,
    source_url TEXT NOT NULL,
    source_excerpt TEXT NOT NULL,
    entity_attribution TEXT NOT NULL DEFAULT 'UNVERIFIED',
    interpretation TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'UNREVIEWED'
        CHECK(review_status='UNREVIEWED'),
    qualification_effect TEXT NOT NULL DEFAULT 'NONE'
        CHECK(qualification_effect='NONE'),
    signal_json TEXT NOT NULL,
    UNIQUE(company_id,service_id,signal_type,source_url,source_excerpt)
);
CREATE INDEX IF NOT EXISTS idx_commercial_signals_company_service
    ON commercial_signals(company_id,service_id,signal_type,observed_at);

CREATE TABLE IF NOT EXISTS provider_relationships (
    provider_id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    service_id TEXT NOT NULL CHECK(service_id IN (
        'hft-market-making','cex-dex-liquidity-management',
        'crypto-payment-infrastructure'
    )),
    provider_name TEXT NOT NULL,
    provider_service TEXT NOT NULL,
    agreement_status TEXT NOT NULL CHECK(agreement_status IN (
        'NO_PROVIDER_FOUND','PROVIDER_CONFIRMED_ACTIVE','PROVIDER_CONFIRMED_FORMER',
        'PROVIDER_STATUS_UNKNOWN','MULTIPLE_PROVIDERS'
    )),
    agreement_start TEXT,
    agreement_end TEXT,
    source_url TEXT NOT NULL,
    source_excerpt TEXT NOT NULL,
    last_verified_at TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'UNREVIEWED'
        CHECK(review_status='UNREVIEWED'),
    qualification_effect TEXT NOT NULL DEFAULT 'NONE'
        CHECK(qualification_effect='NONE'),
    provider_json TEXT NOT NULL,
    UNIQUE(company_id,service_id,provider_name,source_url)
);

CREATE TRIGGER IF NOT EXISTS trg_person_relationships_no_update
BEFORE UPDATE ON person_relationships
BEGIN SELECT RAISE(ABORT, 'person relationship observations are immutable'); END;
CREATE TRIGGER IF NOT EXISTS trg_person_relationships_no_delete
BEFORE DELETE ON person_relationships
BEGIN SELECT RAISE(ABORT, 'person relationship observations cannot be deleted'); END;
CREATE TRIGGER IF NOT EXISTS trg_contact_channels_no_update
BEFORE UPDATE ON contact_channels
BEGIN SELECT RAISE(ABORT, 'contact channel observations are immutable'); END;
CREATE TRIGGER IF NOT EXISTS trg_contact_channels_no_delete
BEFORE DELETE ON contact_channels
BEGIN SELECT RAISE(ABORT, 'contact channel observations cannot be deleted'); END;
CREATE TRIGGER IF NOT EXISTS trg_procurement_events_no_update
BEFORE UPDATE ON procurement_events
BEGIN SELECT RAISE(ABORT, 'procurement observations are immutable'); END;
CREATE TRIGGER IF NOT EXISTS trg_procurement_events_no_delete
BEFORE DELETE ON procurement_events
BEGIN SELECT RAISE(ABORT, 'procurement observations cannot be deleted'); END;
CREATE TRIGGER IF NOT EXISTS trg_commercial_signals_no_update
BEFORE UPDATE ON commercial_signals
BEGIN SELECT RAISE(ABORT, 'commercial signal observations are immutable'); END;
CREATE TRIGGER IF NOT EXISTS trg_commercial_signals_no_delete
BEFORE DELETE ON commercial_signals
BEGIN SELECT RAISE(ABORT, 'commercial signal observations cannot be deleted'); END;
CREATE TRIGGER IF NOT EXISTS trg_provider_relationships_no_update
BEFORE UPDATE ON provider_relationships
BEGIN SELECT RAISE(ABORT, 'provider relationship observations are immutable'); END;
CREATE TRIGGER IF NOT EXISTS trg_provider_relationships_no_delete
BEFORE DELETE ON provider_relationships
BEGIN SELECT RAISE(ABORT, 'provider relationship observations cannot be deleted'); END;


-- A public professional profile is a conservative cross-company identity key.
-- Names alone never merge people. Each source-backed role remains a separate,
-- immutable position observation with unknown dates/status unless explicitly stated.
CREATE TABLE IF NOT EXISTS person_identity_registry (
    identity_key TEXT PRIMARY KEY,
    canonical_profile_url TEXT UNIQUE,
    display_name TEXT NOT NULL,
    first_observed_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS person_position_history (
    position_id INTEGER PRIMARY KEY AUTOINCREMENT,
    identity_key TEXT NOT NULL REFERENCES person_identity_registry(identity_key),
    relationship_id INTEGER NOT NULL UNIQUE REFERENCES person_relationships(relationship_id),
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    role_title TEXT NOT NULL,
    role_status TEXT NOT NULL DEFAULT 'UNKNOWN'
        CHECK(role_status IN ('CURRENT','FORMER','UNKNOWN')),
    role_start_date TEXT,
    role_end_date TEXT,
    role_verified_at TEXT,
    source_url TEXT NOT NULL,
    source_excerpt TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'UNREVIEWED'
        CHECK(review_status='UNREVIEWED'),
    qualification_effect TEXT NOT NULL DEFAULT 'NONE'
        CHECK(qualification_effect='NONE'),
    created_at TEXT NOT NULL,
    CHECK(role_start_date IS NULL OR length(role_start_date)=10),
    CHECK(role_end_date IS NULL OR length(role_end_date)=10)
);
CREATE INDEX IF NOT EXISTS idx_person_position_identity
    ON person_position_history(identity_key, observed_at);
CREATE INDEX IF NOT EXISTS idx_person_position_company
    ON person_position_history(company_id, observed_at);

CREATE TRIGGER IF NOT EXISTS trg_person_position_history_no_update
BEFORE UPDATE ON person_position_history
BEGIN
    SELECT RAISE(ABORT, 'person position observations are immutable');
END;
CREATE TRIGGER IF NOT EXISTS trg_person_position_history_no_delete
BEFORE DELETE ON person_position_history
BEGIN
    SELECT RAISE(ABORT, 'person position observations are immutable');
END;


-- Public GitHub ecosystem research is a raw, immutable, non-qualifying observation.
CREATE TABLE IF NOT EXISTS github_ecosystem_observations (
    observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    company_id TEXT NOT NULL REFERENCES companies(company_id),
    github_org_url TEXT NOT NULL,
    official_link_source_url TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    observation_json TEXT NOT NULL,
    review_status TEXT NOT NULL DEFAULT 'UNREVIEWED'
        CHECK(review_status='UNREVIEWED'),
    qualification_effect TEXT NOT NULL DEFAULT 'NONE'
        CHECK(qualification_effect='NONE'),
    UNIQUE(company_id,github_org_url,observed_at)
);
CREATE INDEX IF NOT EXISTS idx_github_ecosystem_company
    ON github_ecosystem_observations(company_id,observed_at);
CREATE TRIGGER IF NOT EXISTS trg_github_ecosystem_no_update
BEFORE UPDATE ON github_ecosystem_observations
BEGIN
    SELECT RAISE(ABORT, 'GitHub ecosystem observations are immutable');
END;
CREATE TRIGGER IF NOT EXISTS trg_github_ecosystem_no_delete
BEFORE DELETE ON github_ecosystem_observations
BEGIN
    SELECT RAISE(ABORT, 'GitHub ecosystem observations are immutable');
END;

-- Provider-independent multi-chain registry and raw observation ledger.
-- Raw observations are immutable provenance records; they are not qualification evidence.
CREATE TABLE IF NOT EXISTS chains (
    network_id TEXT PRIMARY KEY,
    canonical_name TEXT NOT NULL UNIQUE,
    network_group TEXT NOT NULL,
    architecture TEXT NOT NULL,
    native_asset TEXT NOT NULL,
    explorer_url TEXT,
    integration_status TEXT NOT NULL CHECK(integration_status IN (
        'SUPPORTED','PARTIALLY_SUPPORTED','RESEARCH_ONLY','NOT_INTEGRATED','SOURCE_UNAVAILABLE'
    )),
    supported_metrics_json TEXT NOT NULL DEFAULT '[]',
    limitations TEXT NOT NULL DEFAULT '',
    last_successful_retrieval TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS data_providers (
    provider_id TEXT PRIMARY KEY,
    provider_name TEXT NOT NULL UNIQUE,
    provider_category TEXT NOT NULL CHECK(provider_category IN (
        'ONCHAIN','DEX','CEX','IDENTITY','OFFICIAL_PROJECT'
    )),
    access_model TEXT NOT NULL CHECK(access_model IN ('PUBLIC_NO_KEY','FREE_KEY','PAID','UNKNOWN')),
    commercial_use_status TEXT NOT NULL CHECK(commercial_use_status IN (
        'PERMITTED','RESTRICTED','REVIEW_REQUIRED','PROHIBITED','UNKNOWN'
    )),
    terms_url TEXT,
    attribution_required INTEGER CHECK(attribution_required IN (0,1)),
    reviewed_at TEXT,
    notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS provider_endpoints (
    endpoint_id TEXT PRIMARY KEY,
    provider_id TEXT NOT NULL REFERENCES data_providers(provider_id),
    network_id TEXT REFERENCES chains(network_id),
    endpoint_name TEXT NOT NULL,
    endpoint_url TEXT NOT NULL,
    data_category TEXT NOT NULL CHECK(data_category IN ('ONCHAIN','DEX','CEX','IDENTITY','OFFICIAL_PROJECT')),
    access_requirement TEXT NOT NULL,
    documented_rate_limit TEXT,
    endpoint_status TEXT NOT NULL CHECK(endpoint_status IN (
        'AVAILABLE','DEGRADED','UNAVAILABLE','NOT_TESTED','REVIEW_REQUIRED'
    )),
    last_checked_at TEXT,
    notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS provider_quotas (
    quota_id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_id TEXT NOT NULL REFERENCES data_providers(provider_id),
    endpoint_id TEXT REFERENCES provider_endpoints(endpoint_id),
    window_started_at TEXT NOT NULL,
    window_seconds INTEGER NOT NULL CHECK(window_seconds > 0),
    request_count INTEGER NOT NULL DEFAULT 0 CHECK(request_count >= 0),
    quota_limit INTEGER CHECK(quota_limit IS NULL OR quota_limit >= 0),
    observed_at TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_provider_quotas_window
    ON provider_quotas(provider_id, endpoint_id, window_started_at, window_seconds);

CREATE TABLE IF NOT EXISTS market_observations (
    observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    network_id TEXT NOT NULL REFERENCES chains(network_id),
    asset_identifier TEXT NOT NULL,
    venue_id TEXT NOT NULL,
    pair_identifier TEXT,
    metric_name TEXT NOT NULL,
    metric_value TEXT,
    unit TEXT NOT NULL,
    period_start TEXT,
    period_end TEXT,
    provider_id TEXT NOT NULL REFERENCES data_providers(provider_id),
    source_url TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    freshness_status TEXT NOT NULL CHECK(freshness_status IN ('FRESH','STALE','UNKNOWN')),
    verification_status TEXT NOT NULL CHECK(verification_status IN (
        'VERIFIED','PARTIALLY_VERIFIED','UNVERIFIED','UNAVAILABLE','STALE','CONFLICTING'
    )),
    methodology TEXT NOT NULL DEFAULT '',
    raw_payload_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_market_observations_asset_metric
    ON market_observations(network_id, asset_identifier, metric_name, retrieved_at);

CREATE TABLE IF NOT EXISTS onchain_observations (
    observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
    network_id TEXT NOT NULL REFERENCES chains(network_id),
    entity_identifier TEXT NOT NULL,
    metric_name TEXT NOT NULL,
    metric_value TEXT,
    unit TEXT NOT NULL,
    period_start TEXT,
    period_end TEXT,
    provider_id TEXT NOT NULL REFERENCES data_providers(provider_id),
    source_url TEXT NOT NULL,
    retrieved_at TEXT NOT NULL,
    freshness_status TEXT NOT NULL CHECK(freshness_status IN ('FRESH','STALE','UNKNOWN')),
    verification_status TEXT NOT NULL CHECK(verification_status IN (
        'VERIFIED','PARTIALLY_VERIFIED','UNVERIFIED','UNAVAILABLE','STALE','CONFLICTING'
    )),
    methodology TEXT NOT NULL DEFAULT '',
    raw_payload_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_onchain_observations_entity_metric
    ON onchain_observations(network_id, entity_identifier, metric_name, retrieved_at);
