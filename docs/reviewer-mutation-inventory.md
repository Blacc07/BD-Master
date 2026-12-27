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

## Remaining legacy mutation surfaces

| Repository method | Mutation | Required protected operation |
| --- | --- | --- |
| `promote_signal` | Creates company, evidence and opportunity; links discovery signal | `promote_discovery_signal` now provides the protected path; legacy method still must be removed or blocked |
| `review_hft_independent_evidence` | Creates immutable HFT evidence attestation | Protected service and persisted maker-checker request exist; legacy repository method still must be removed or blocked |
| `review_hft_external_corroboration` | Legacy actor-string wrapper remains for compatibility | Protected `hft_corroboration.review` service and persisted maker-checker request now exist; legacy wrapper must be removed or blocked after callers migrate |
| `review_first_party_verification` | Legacy actor-string wrapper remains for compatibility; protected service is now available | `first_party_verification.review` with maker-checker |
| `review_public_contact_candidate` | Records decision and may create contact | `public_contact.review` with maker-checker |
| `add_contact` | Legacy actor-string method creates a public contact from a `Contact` value | Protected `contact.create` now supports direct contact submission through persisted maker-checker review; `public_contact.review` separately approves extracted candidates. The legacy method remains disabled and unexposed. |
| `add_evidence` | Legacy actor-string method creates pipeline evidence | `evidence.create` protected service and persisted maker-checker request; legacy method remains unexposed |
| `save_reviewed_commercial_metric` | Legacy actor-string method creates evidence-backed metric | `reviewed_metric.create` protected service and persisted maker-checker request; legacy method remains unexposed |
| `review_crypto_payment_metric_claim` | Legacy actor-string method may create first-party reviewed evidence and commercial metric | `payment_claim.review` protected service and persisted maker-checker request; legacy method remains unexposed |
| Crypto-payment external corroboration decision | External publisher candidates are persisted as unreviewed, non-qualifying records | Protected `crypto_payment_corroboration.review` service and persisted maker-checker request now require exact first-party amount/unit/explicit-period match, independent publisher confirmation, and publication-date confirmation before creating `payment_activity` evidence/metric |
| `qualify_opportunity` | Legacy actor-label recalculation of pipeline hard gates, score and reasons | Intentionally retired; it is not a supported manual-review workflow. The production replacement is the deterministic reviewed-evidence adapter plus `evaluate_candidate`, followed by HMAC-authenticated `save_automated_decision`. That persistence path writes the immutable qualification decision, projects its status/score/reasons into the shared `opportunities` table, and records the authenticated analyst principal in the audit log. Regression tests cover eligible and monitor projections, audit attribution, eligibility consistency and idempotency. This is a deliberate policy-engine replacement, not a claim of byte-for-byte parity with the older `qualify()` scoring algorithm. No separate manual recalculation endpoint is planned; operators rerun autonomous evaluation from reviewed evidence. |
| Other reviewer-labelled methods | May persist human decisions or evidence | Inventory and classify before route exposure |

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

This file and the authenticated signal-review, maker-checker promotion, evidence creation, metric creation, HFT independent-evidence, public-contact, first-party-verification, crypto-payment-claim, and HFT external-corroboration services are implementation steps, not
proof that legacy methods are inaccessible. The WSGI reviewer HTTP API is implemented but not deployed or enabled in a production environment. The listed legacy repository methods remain a Gate 2 security blocker until migrated or blocked. The new `evidence.create` and `reviewed_metric.create` protected services and persisted maker-checker request paths replace the CLI evidence/metric-add paths; the legacy repository methods remain for compatibility and must not be exposed. HFT external-corroboration review is available through the protected API; its legacy CLI path remains disabled. The user-facing CLI mutation handlers now fail closed rather than calling these methods; read-only CLI paths remain available. The HTTP API routes maker-checker operations through persisted review requests and does not expose direct checker endpoints that accept a maker identity from the request.


## Non-review research ingestion

Research CLI commands may persist source observations, first-party assessments, discovery signals, identity-match candidates, external-corroboration candidates, payment claims, and public-contact candidates. These are explicitly unreviewed/non-qualifying records and cannot independently create a qualified opportunity or satisfy reviewed-evidence gates. The CLI now uses the fixed `research_automation` actor label for these ingestion writes rather than accepting a caller-supplied actor string. Promotion, review, evidence creation, and metric creation remain behind the Entra API and persisted maker-checker workflow. The qualification adapter now fails closed on evidence rows without matching immutable audit-outbox provenance, and on metric rows without a protected metric-creation/review outbox event. Specialized first-party identity, HFT independent-evidence, and crypto-payment activity claims require their corresponding review attestations as well. Critical first-party identity, HFT publisher-independence, and crypto-payment period/publication confirmations are submitted by the authenticated checker at decision time, not copied from maker-supplied request data.


## Legacy CLI initialization hardening

The `review set-state` and `review promote` legacy CLI commands now reject the actor-label mutation path before constructing `SQLiteRepository`. This avoids even creating/initializing a database as a side effect of a command that is deliberately disabled. Regression coverage replaces the repository factory with a test failure, proving the guard fires first. Read-only list/export commands retain their existing repository access. This does not make the legacy repository methods safe for untrusted direct callers; they remain internal-only and are still a release blocker until call sites are migrated or the methods are removed/fail-closed.


## HFT legacy research-command guard ordering

The `research hft-review-corroboration` legacy CLI branch now checks the protected-reviewer API requirement before opening the repository or loading the company record. This aligns it with the other disabled reviewer CLI commands and prevents database initialization or read-side effects on a command that must fail closed. Regression coverage makes repository construction fatal if reached. This does not replace the authenticated HTTP workflow; it only closes the CLI ordering gap.


## First-party verification read route

The first-party verification assessment GET route now resolves the reviewer registry record and `evidence:review` capability and reads the requested assessment page within one SQLite transaction. This prevents a concurrent capability revocation from racing between authorization and data retrieval. The API tests cover both missing-capability and disabled-reviewer denial, plus a permitted read. The separate legacy repository mutation methods remain blocked from the CLI but are not yet universally inaccessible to trusted in-process callers; this distinction remains an explicit release gate.


## Direct actor-label decision methods disabled

The public `SQLiteRepository` methods that previously accepted caller-supplied actor strings for reviewer decisions now fail immediately with `LegacyReviewerMutationDisabled`: signal state changes, signal promotion, HFT independent-evidence review, first-party verification review, public-contact candidate review, HFT external-corroboration review, and crypto-payment claim review. The same fail-closed guard now covers legacy direct pipeline evidence creation (`add_evidence`), public-contact creation (`add_contact`), reviewed commercial metric creation (`save_reviewed_commercial_metric`), and legacy opportunity recalculation (`qualify_opportunity`). Evidence and metric creation remain available only through the authenticated maker-checker services; both candidate approval and direct public-contact submission remain available through separate protected maker-checker operations. Autonomous qualification persists signed analyst decisions, but replacement of the legacy recalculation workflow is not yet demonstrated. The authenticated service layer already implements these decisions using verified principals, live registry authorization, operation policy, maker-checker controls where required, idempotency, and transactional audit outbox writes; it uses connection-scoped SQL rather than these legacy actor-string wrappers.

Regression coverage asserts every disabled method fails closed before touching repository state. Legacy tests that exercised those actor-string decision wrappers and disabled CLI routes were removed in favour of the authenticated service tests and the new fail-closed regression. This is a material closure of the decision-method exposure, but the wider repository mutation inventory must still be audited for actor-labelled creation/qualification methods (including `add_evidence`, `add_contact`, `qualify_opportunity`, and `save_reviewed_commercial_metric`) before gate 1 can be declared complete.


## Qualification recalculation retirement

The old `qualify_opportunity` actor-label method is deliberately not being recreated as a protected manual mutation. It ran the legacy `qualify()` / `score_opportunity()` policy and persisted an actor-labelled result. The supported workflow now builds inputs exclusively from fresh evidence with protected review provenance, evaluates the versioned deterministic decision policy, signs the complete decision with the automated analyst service credential, and persists it through `save_automated_decision`. That method stores the decision snapshot, updates the compatibility `opportunities` projection, and appends the automated-qualification audit event. The projection and idempotency contract are covered by `tests/test_automated_decision_persistence.py`. The new policy intentionally differs from the legacy algorithm where stricter freshness, independent-source, identity, evidence-claim and confidence gates apply. Manual actor-driven recalculation is out of scope; a policy rerun must use the authenticated autonomous analyst workflow.
