# Entra reviewer authentication boundary

Status: fail-closed Entra token verifier, bounded WSGI reviewer API, one-time two-person bootstrap, reviewer administration workflow, fixed operation policy, maker-checker enforcement, and protected mutation services implemented. Runtime tenant configuration, TLS proxy, real credentials, audit infrastructure, and operational acceptance remain deployment gates.

## Required runtime configuration

The service must refuse to start if any of these are absent:

- `BD_REVIEW_ENTRA_TENANT_ID`: one Entra tenant GUID (multi-tenant authorities
  such as `common`, `organizations`, and `consumers` are rejected).
- `BD_REVIEW_ENTRA_AUDIENCE`: exact audience registered for the reviewer API.
- `BD_REVIEW_ENTRA_ALLOWED_CLIENT_IDS`: comma-separated allowlist of client
  application IDs allowed to call the reviewer API.
- `BD_REVIEW_ENTRA_REQUIRED_AUTH_CONTEXT`: authentication-context class
  reference configured by the tenant administrator for the required strong
  authentication policy.
- `BD_REVIEW_ENTRA_REQUIRED_APP_ROLE`: exact Entra application role required
  on every reviewer API access token (for example, the tenant-configured
  `Reviewer` role).

The issuer and JWKS endpoint are derived only from the validated tenant GUID.
No secrets, tenant identifiers, or application identifiers are stored in source.

## Authentication contract

`EntraReviewerAuthenticator` uses PyJWT's maintained `PyJWKClient` and
cryptographic validation. It pins RS256, exact v2 issuer, exact API audience,
expiry, not-before, issued-at, tenant, bounded clock skew, and required claims.
It additionally requires a v2 access token, an allowlisted calling client,
non-empty stable subject, application roles, and the configured authentication
context. Authentication failures are returned as generic errors to avoid
leaking token or provider details.

The stable principal key is `(iss, sub)`; email, UPN, display name, and mutable
usernames are not identity keys. The SQLite registry stores that pair in
`reviewer_principals` and individual grants in `reviewer_capabilities`. The
repository exposes a read-only lookup returning current enablement and a frozen
capability set; it never provisions a principal from a token.

## Authorization contract

Authentication is not authorization. Every review action must call
`authorize_reviewer` with an authoritative server-side principal lookup, or use
the atomic `execute_protected_review_transaction` service boundary.
That record must be currently enabled and contain the requested capability.
Lookup failures, unknown/disabled principals, malformed capability records,
and missing capabilities fail closed. A production implementation must make
revocation effective promptly and must not trust caller-supplied reviewer names
or role/capability fields.

## Reviewer API and controlled bootstrap

The WSGI application is `bd_master.api:ReviewerAPI` and can be started with `python -m bd_master.api`. Startup fails unless `BD_MASTER_DB_PATH` and all Entra configuration values above are present. The development server binds to `127.0.0.1:8765` by default; it is not a TLS server and must remain behind an approved TLS-terminating reverse proxy with access controls, rate limits, request logging, and health monitoring. No permissive CORS policy is enabled.

Mutation requests require a verified bearer token, `Content-Type: application/json`, a bounded body (64 KiB maximum), duplicate-key-free JSON object, and an `Idempotency-Key` header (8–128 characters). Responses use `Cache-Control: no-store` and generic error bodies. The API exposes one direct signal-review route plus persisted maker/checker requests for evidence creation, reviewed commercial metrics, first-party payment claims, crypto-payment external corroboration, HFT independent/external corroboration, signal promotion, first-party verification, and public-contact review. Operation names are accepted only from a server-side allowlist; callers cannot supply capability names. Critical identity, HFT independence, and crypto-payment publication/period attestations are required from the authenticated checker at decision time, not from the maker.

The first reviewer administrators are bootstrapped offline from the protected application host using two separately authenticated Entra access tokens:

```bash
BD_MASTER_DB_PATH=/protected/path/bd_master.sqlite3 \\
BD_REVIEW_BOOTSTRAP_FIRST_TOKEN="$FIRST_ADMIN_ACCESS_TOKEN" \\
BD_REVIEW_BOOTSTRAP_SECOND_TOKEN="$SECOND_ADMIN_ACCESS_TOKEN" \\
python -m bd_master.bootstrap_reviewers
```

Both tokens must satisfy the same tenant, client allowlist, app-role, and authentication-context policy as normal API requests. The bootstrap requires two distinct subjects in the same tenant, runs only when the reviewer registry is empty, inserts both administrators with the minimal `reviewers:administer`, `signals:read`, and `audit:read` grants, and writes two outbox events atomically. The command removes both token variables from its process environment before authentication. It cannot be repeated after any reviewer exists. The two administrators can then use the maker/checker admin-request API to provision other reviewers. Restrict bootstrap to an approved console session and remove token material from the shell/session immediately after use.

Available endpoints:

- `GET /health` — local database health check (no bearer token)
- `POST /v1/reviews/signals/{signal_id}` — direct authenticated signal-state review
- `POST /v1/review-requests` — create a persisted maker request for a server-allowlisted operation
- `GET /v1/review-requests` — list capability-filtered pending requests
- `POST /v1/review-requests/{request_id}/decision` — checker approval/rejection with operation-specific attestations
- `POST /v1/reviewer-admin/requests` — create reviewer-administration request
- `GET /v1/reviewer-admin/requests` — list pending reviewer-administration requests
- `POST /v1/reviewer-admin/requests/{request_id}/decision` — maker/checker administration decision

## Deliberate non-goals and remaining blockers

The transaction primitive atomically authorizes a fixed operation, reserves a
principal-scoped idempotency key, invokes a connection-aware mutation callback,
writes an immutable local audit-outbox event, and stores the immutable response
in the same SQLite transaction. Failure rolls all of those writes back. The
outbox has bounded leases, retries, dead-lettering, and acknowledgement state.
A separate S3 Object Lock COMPLIANCE sink, bounded delivery worker, CLI command,
and manual-only GitHub Actions workflow are implemented. They require a
separate audit AWS account, cross-account workload role, versioned Object Lock
bucket, KMS key, protected GitHub environment, and real live delivery drill;
none of those resources has been configured or verified. The code does not prove that the tenant has configured Conditional Access, MFA,
the authentication context, app roles, or client assignments. The API has not
been deployed behind a production TLS proxy or tested against a real tenant.

Before enabling the protected reviewer API, configure the real Entra tenant and two bootstrap administrators; migrate or permanently block every direct repository mutation path; deploy behind a production TLS proxy; run end-to-end HTTP tests against the real tenant; and obtain proportionate independent security review. These are reviewer-API gates, not prerequisites for the separate read-only/autonomous discovery runtime. Keep reviewer mutations disabled until those gates and real tenant configuration are verified. The cross-account S3 Object Lock sink is optional future hardening for the initial release; the local transactional audit outbox remains required, and any deployment choosing remote immutable delivery must complete its own live delivery/restore drill.


## Operation authorization and maker-checker policy

The application policy layer maps a closed set of operation identifiers to
fixed capabilities. Callers must authorize operations such as
`signal.review` or `first_party_verification.review`; request-supplied
capability strings are not accepted as operation names. Unknown operations
fail closed.

For actions requiring independent review, the maker-checker helper compares
the authenticated reviewer's stable `(iss, sub)` identity with the recorded
maker identity and rejects self-approval before checking the reviewer's
capability. The protected route and persistence layer must still record the
maker identity and call this helper; no production route is enabled by this
policy module alone.

The operation allowlist and separation helper are integrated with the protected reviewer API and persisted maker/checker workflow. Runtime tenant policy, real-tenant end-to-end tests, independent security review, and production deployment acceptance remain mandatory.


## Atomic review transaction boundary

`execute_protected_review_transaction` is a connection-aware service primitive.
It authorizes a fixed operation against the current registry, optionally enforces
maker-checker separation, binds an idempotency key to the authenticated
`(iss, sub)` and canonical request, runs the mutation callback, and writes the
audit-outbox event plus immutable response in the same `BEGIN IMMEDIATE`
transaction. The callback must use only the supplied SQLite connection.
Failures roll back all state, audit, and idempotency writes together.

The legacy human-review decision methods are fail-closed at the repository boundary and the CLI mutation handlers fail closed before opening the database. Remaining actor-labelled writers are limited to unreviewed research ingestion and candidate storage; they cannot create reviewed evidence or metrics, approve candidates, or set qualification eligibility. This remains a privileged in-process database boundary, so production host access must be restricted to the service/operator identity. The WSGI API is the supported protected entry point, but it is not enabled in production until deployment and real-tenant acceptance gates pass. The qualification adapter now fails closed on evidence without a matching immutable audit-outbox event and on persisted metrics without a protected metric event; first-party identity, HFT independent evidence, and crypto-payment activity have additional review-record checks. Tests cover transaction commit, replay, conflict, rollback, authorization denial, and maker-checker behavior. Exact-head CI evidence is tracked in the verification snapshot below; production deployment, live-tenant and shadow-trial gates remain separate.


## Optional remote audit sink

The local transactional audit outbox is part of the core application. An
additional S3 Object Lock COMPLIANCE sink and manual delivery workflow are
implemented as optional future hardening, not as an initial-release prerequisite.
If enabled, the sink requires a separate audit AWS account, KMS key, cross-account
workload identity, versioned Object Lock bucket, and a live delivery/restore drill.
It verifies the exact object version, checksum, KMS encryption, and retention
before acknowledging an event. See `docs/audit-outbox-delivery.md` for its
separate environment contract. No AWS resources or live acknowledgements are
claimed to exist.


## Reviewer administration

`create_reviewer_admin_request` authenticates the maker against the live
reviewer registry and persists an immutable request containing the maker's
stable issuer/subject, tenant, action, target, requested capabilities and notes.
It does not mutate reviewer grants. `decide_reviewer_admin_request` loads that
persisted request, requires a distinct authenticated checker with the same
reviewer-administration capability, rechecks the request inside the protected
transaction, and atomically applies or rejects it with an audit-outbox event.
Approval updates the request decision metadata exactly once. The previous
direct provision/revoke functions are disabled because they accepted a
caller-supplied maker identity. These services are exposed through the reviewer API; deployment and live-tenant verification remain outstanding.

The separate two-person bootstrap command authenticates two distinct Entra principals and creates the initial administrators only when the registry is empty. Direct SQLite access remains a privileged trust boundary and must be restricted to the service/operator host.

## Security/deployment follow-up — 2026-12-27

- The Entra principal now bounds subject length and rejects control characters. Audit-outbox events retain the verified client ID, authentication contexts, and a SHA-256 fingerprint of the exact bearer token; raw access tokens are never persisted.
- Reviewer operation-to-capability policy is immutable at runtime. Maker-checker authorization is restricted to the explicit maker-checker operation set. Reviewer-admin decisions and signal promotions require meaningful checker-authored rationale.
- A shared production SQLite path validator is used by API startup and first-admin bootstrap. It requires an existing restored BD Master database, a normalized absolute path, a service-owned non-group/world-writable directory, private singly-linked database/sidecar files, SQLite quick-check success, no foreign-key violations, and core BD Master tables. It rejects symlink/hard-link redirection and refuses to create an empty production database.
- Protected evidence and signal-promotion request paths reject signed/credential-bearing URLs, encoded controls and ambiguous URL syntax before maker payloads or audit events are persisted.
- Disabled-by-default systemd/Nginx deployment templates and an operator runbook cover service isolation, TLS ingress, rate/size limits, two-person bootstrap, activation and rollback. They remain templates; no production host installation or configuration validation has been evidenced.
- The reviewer mutation inventory now classifies all direct actor-label review/qualification methods as fail-closed and distinguishes non-qualifying research ingestion writers. Exact-head PR run #4329 on `cec9651b0786baaf0cc4806d4121c8a4637965b0` passed 1,188 tests and the GPG AES-256 round-trip.
- Protected reviewer-API blockers remain: real Entra tenant/app/Conditional Access configuration, production TLS deployment, real-tenant HTTP tests, reviewer-specific security/operations sign-off. Core autonomous discovery has separate gates: authorized and operational data sources, exact-head CI, encrypted-state restore verification, real-prospect shadow trials, monitoring/alerting and accountable-owner approval. The optional remote S3 audit sink is not a core release blocker. The daily-discovery workflow is manual-only in this integration branch; add its schedule only after the core release gates pass; outreach remains disabled.


## Current verification snapshot — 2026-12-27

- Previous green CI snapshot `a4c7a43890141cdfe78d54010ce6d36c1aca20b3` is historical and does not cover the current integration head. Current PR #56 head is tracked in GitHub; daily discovery remains manual-only until acceptance, validates all three distinct high-entropy production secrets before state mutation, suppresses prospect-bearing output, and encrypts reports before artifact publication. State-branch validation requires exactly one regular encrypted database object. The restore drill invokes BD Master's actual `db-restore` CLI into a separate target, verifies integrity and byte parity, and rejects wrong-key publication.
- Exact-head CI for the current branch is running as of this snapshot. Do not mark the regression/crypto gate green until the latest pytest job and GPG AES-256 encryption/decryption round-trip both complete successfully.
- The test suite completed without the prior PyJWT short-HMAC-key warning after the invalid-algorithm test fixture was lengthened. No production credential or authentication policy was weakened.
- Public repository operation is an intentional constraint, not a release blocker. The daily-discovery workflow redirects prospect-bearing stdout/stderr away from Actions logs, encrypts the full lead/readiness report bundle with the environment-only `BD_MASTER_REPORT_ENCRYPTION_KEY`, verifies the ciphertext round-trip, removes plaintext report files, and uploads only the encrypted artifact. The `bd-master-state` branch stores only AES-256-encrypted SQLite state. The report artifact itself remains publicly downloadable ciphertext; protect it with a high-entropy key distinct from the database-state key. Configure both keys plus `BD_MASTER_ANALYST_KEY` only in the `production-state` environment restricted to `main`. Manual live-smoke output is suppressed and not uploaded. See `docs/public-repository-security.md`. The optional cross-account audit-outbox workflow remains separately gated until its report publication is encrypted and its external destination is configured.
- This green CI result does not establish production readiness. Core autonomous-discovery gates still open: confirm the `production-state` environment is restricted to `main` and contains three distinct environment-only secrets; verify the encrypted state branch and report artifact contain ciphertext only; run the manual application-level restore drill against a real encrypted state; complete owner review of public-source terms and live-source smoke tests; run genuine-prospect shadow trials for HFT/market making, CEX/DEX liquidity and crypto-payment integration; verify monitoring/alerts and complete accountable-owner sign-off. Public repository visibility is supported by the ciphertext-only workflow and is not itself a release blocker. The reviewer API's Entra tenant configuration and production TLS deployment are separate gates for that reviewer service; the cross-account S3 audit sink is optional future hardening. No production schedule is active.
- PR #56 remains open, draft and unmerged. Production activation remains NO-GO.
