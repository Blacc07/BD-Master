# Reviewer mutation migration inventory

## Purpose

This inventory records the legacy SQLite repository methods that still accept
free-form actor/reviewer strings and mutate human-reviewed state outside the
authenticated reviewer transaction boundary. They are **not safe to expose**
as HTTP/API handlers. The route-facing replacement pattern is
`bd_master.auth.review_mutations`, which derives attribution from a verified
`ReviewerPrincipal` and delegates authorization, idempotency, mutation and
audit-outbox insertion to `execute_protected_review_transaction`.

## Converted route-facing operation

- `review_discovery_signal` implements `signal.review`.
- `promote_discovery_signal` implements `signal.promote` with an independently authorized maker/checker pair. Company creation, first-party presence evidence, REVIEW_REQUIRED opportunity, signal linkage, idempotency and audit-outbox event are atomic.
- `review_hft_independent_evidence` implements `hft_independent_evidence.review` with maker-checker authorization. It requires the exact existing company/pipeline/claim/source evidence row, confirms the source is outside the company's official domain, and atomically inserts the immutable attestation plus outbox event.
- `review_public_contact_candidate` implements `public_contact.review` with maker-checker authorization. Approval creates the candidate-backed public contact; rejection does not. The immutable review, optional contact insertion, idempotency response and audit-outbox event share one protected transaction. Qualification effect remains `NONE`.
- `create_public_contact` implements `contact.create` with maker-checker authorization for a separately submitted public professional contact. It validates bounded identity/role fields, a credential-free HTTPS source, explicit public-listing status and optional email; contact insertion, request completion, idempotency and audit-outbox event share one transaction. It never changes qualification.
- `create_pipeline_evidence` implements `evidence.create` with maker-checker authorization, pipeline-specific claim allowlists, credential-free HTTPS provenance, immutable evidence insertion, and opportunity initialization.
- `create_reviewed_commercial_metric` implements `reviewed_metric.create` with maker-checker authorization and requires a matching pipeline-scoped evidence claim before inserting the immutable metric.
- `review_crypto_payment_claim` implements `payment_claim.review` using the existing first-party claim validation. Approval atomically creates reviewed evidence and a commercial metric; rejection records no evidence or metric; both decisions and request status are audited through the transactional outbox.
- `review_hft_external_corroboration` implements `hft_corroboration.review` using the existing freshness, publisher-independence, exact-company-attribution, claim-category and metric checks. Approval atomically creates evidence and a reviewed metric; request status and audit outbox commit with the mutation.
- `review_crypto_payment_external_corroboration` implements `crypto_payment_corroboration.review`; it rejects duplicate/syndicated content, affiliated publishers, non-exact first-party amount/unit/period matches, stale publication dates, and unconfirmed company/publisher attribution before creating `verified_payment_activity` evidence and a `payment_activity` metric.
- The authenticated reviewer API exposes a company-scoped `GET /v1/companies/{company_id}/first-party-verifications` queue. It requires a live `evidence:review` grant and bounds each response to 50 assessments (repository maximum 100).
- `review_first_party_verification` implements `first_party_verification.review` with maker-checker authorization. Existing source-domain, freshness, claim allowlist, provenance, reliability and attribution checks now run through a connection-aware helper inside the protected transaction. Evidence publication, immutable review decision, idempotency response and audit-outbox event commit or roll back together.
- All route-facing services require a verified Entra principal and fixed operation name. They use live registry grants, stable issuer/subject attribution, idempotency and the transactional audit outbox.
- Maker-checker mutations are available only through persisted `review_action_requests`: the maker's verified identity and immutable operation payload are recorded first; the checker decision loads the maker from that row; approval changes the request state in the same transaction as the business mutation and outbox event. The API does not accept a caller-supplied maker subject. For operations that record reviewer notes, approval requires notes from the authenticated checker; maker-authored notes remain attached to the immutable request and are never substituted for the checker's decision notes.

## Retired actor-label review mutations

The following direct repository methods are deliberately fail-closed. They remain present only for compatibility and raise LegacyReviewerMutationDisabled before touching domain state. They are not supported routes or trusted operator workflows.

| Legacy repository method | Protected replacement |
| --- | --- |
| update_signal_review | review_discovery_signal — signal.review |
| promote_signal | promote_discovery_signal — signal.promote with persisted maker/checker request |
| review_hft_independent_evidence | review_hft_independent_evidence — hft_independent_evidence.review |
| review_hft_external_corroboration | Protected hft_corroboration.review service |
| review_first_party_verification | Protected first_party_verification.review service |
| review_public_contact_candidate | Protected public_contact.review service |
| add_contact | create_public_contact or review_public_contact_candidate |
| add_evidence | create_pipeline_evidence — evidence.create |
| save_reviewed_commercial_metric | create_reviewed_commercial_metric — reviewed_metric.create |
| review_crypto_payment_metric_claim | review_crypto_payment_claim — payment_claim.review |
| qualify_opportunity | Signed autonomous analyst evaluation and save_automated_decision; manual recalculation is retired |

Research ingestion methods such as save_signals, save_first_party_verification, save_public_contact_candidates, save_hft_external_corroboration, save_crypto_payment_external_corroboration, and identity/activity candidate writers may still accept a fixed automation actor. They create only unreviewed, non-qualifying research records. They cannot publish reviewed evidence, create reviewed commercial metrics, or set submission_eligible=true.

## Migration rule

Do not add routes around the legacy methods. For each conversion, preserve the
existing domain validation inside a connection-aware mutation callback, use a
fixed operation name from `REVIEW_OPERATION_CAPABILITIES`, and put the
idempotency reservation, domain mutation, and audit-outbox event in the same
transaction. Operations requiring maker-checker must load the maker identity
from a persisted request and call the independent-review authorization path.
After all callers migrate, remove or make the legacy actor-string methods
private/fail-closed.

## Release status

The human-review decision surface is closed at the repository layer: direct actor-label decision methods fail before mutation, and the legacy CLI mutation handlers fail closed before opening the database. Protected replacements use verified Entra principals, live registry grants, fixed operation policy, persisted maker/checker requests where required, idempotency and transactional audit-outbox writes. Research-ingestion methods remain available only for unreviewed/non-qualifying candidate storage. The WSGI reviewer API is implemented but is not deployed or enabled in production. Live Entra tenant configuration, TLS deployment, real-tenant end-to-end tests and independent security/operations sign-off remain release gates.

## Non-review research ingestion

Research CLI commands may persist source observations, first-party assessments, discovery signals, identity-match candidates, external-corroboration candidates, payment claims, and public-contact candidates. These are explicitly unreviewed/non-qualifying records and cannot independently create a qualified opportunity or satisfy reviewed-evidence gates. The CLI now uses the fixed `research_automation` actor label for these ingestion writes rather than accepting a caller-supplied actor string. Promotion, review, evidence creation, and metric creation remain behind the Entra API and persisted maker-checker workflow. The qualification adapter now fails closed on evidence rows without matching immutable audit-outbox provenance, and on metric rows without a protected metric-creation/review outbox event. Specialized first-party identity, HFT independent-evidence, and crypto-payment activity claims require their corresponding review attestations as well. Critical first-party identity, HFT publisher-independence, and crypto-payment period/publication confirmations are submitted by the authenticated checker at decision time, not copied from maker-supplied request data.


## Legacy CLI initialization hardening

The review set-state, review promote, evidence, contact, metric and qualification mutation commands fail closed before constructing SQLiteRepository. This avoids database initialization or other read-side effects on commands that are deliberately disabled. Read-only list/export commands retain their existing repository access. Direct repository decision methods are separately guarded by LegacyReviewerMutationDisabled; the remaining actor-labelled methods are research ingestion only and cannot create reviewed or qualified records.

## HFT legacy research-command guard ordering

The `research hft-review-corroboration` legacy CLI branch now checks the protected-reviewer API requirement before opening the repository or loading the company record. This aligns it with the other disabled reviewer CLI commands and prevents database initialization or read-side effects on a command that must fail closed. Regression coverage makes repository construction fatal if reached. This does not replace the authenticated HTTP workflow; it only closes the CLI ordering gap.


## First-party verification read route

The first-party verification assessment GET route resolves the reviewer registry record and evidence:review capability and reads the requested assessment page within one SQLite transaction. This prevents a concurrent capability revocation from racing between authorization and data retrieval. The API tests cover missing-capability and disabled-reviewer denial, plus a permitted read. First-party review mutations are separate maker/checker operations; the legacy actor-label repository method fails closed.

## Direct actor-label decision methods disabled

The public SQLiteRepository methods that previously accepted caller-supplied actor strings for human-review decisions fail immediately with LegacyReviewerMutationDisabled: signal state changes and promotion, HFT independent/external corroboration review, first-party verification review, public-contact candidate review, crypto-payment claim review, pipeline evidence creation, public-contact creation, reviewed commercial metric creation, and legacy opportunity recalculation. Regression coverage verifies that these methods fail before touching repository state.

Protected replacements use verified principals, live registry authorization, fixed operation policy, maker/checker controls where required, idempotency and transactional audit-outbox writes. The autonomous qualification replacement uses fresh protected evidence, deterministic evaluation, HMAC-authenticated analyst decisions and immutable decision persistence.

The remaining actor-labelled repository writers were audited separately: they are discovery/research ingestion or unreviewed candidate persistence. They do not create reviewed evidence or metrics, do not approve candidates, and do not set qualification eligibility. This is a privileged in-process database boundary, not a public API; production host access must remain restricted to the service/operator identity.

## Qualification recalculation retirement

The old `qualify_opportunity` actor-label method is deliberately not being recreated as a protected manual mutation. It ran the legacy `qualify()` / `score_opportunity()` policy and persisted an actor-labelled result. The supported workflow now builds inputs exclusively from fresh evidence with protected review provenance, evaluates the versioned deterministic decision policy, signs the complete decision with the automated analyst service credential, and persists it through `save_automated_decision`. That method stores the decision snapshot, updates the compatibility `opportunities` projection, and appends the automated-qualification audit event. The projection and idempotency contract are covered by `tests/test_automated_decision_persistence.py`. The new policy intentionally differs from the legacy algorithm where stricter freshness, independent-source, identity, evidence-claim and confidence gates apply. Manual actor-driven recalculation is out of scope; a policy rerun must use the authenticated autonomous analyst workflow.
