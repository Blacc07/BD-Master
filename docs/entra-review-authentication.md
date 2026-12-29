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
expiry, not-before, issued-at, tenant, bounded clock skew, and required claims. Tokens older than 90 minutes from their issued-at claim are rejected even if their expiry remains valid.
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

The WSGI application is `bd_master.api:ReviewerAPI`. Startup fails unless `BD_MASTER_DB_PATH`, `BD_REVIEW_API_ENABLED=true`, and all Entra configuration values above are present. Reviewer routes are disabled by default. The built-in development server additionally refuses non-loopback bind addresses. For local smoke checks, `python -m bd_master.api` binds to `127.0.0.1:8765`; it is not a production server. For production process serving, install `.[server]`, explicitly set `BD_REVIEW_API_ENABLED=true` only after release approval, and run `gunicorn --workers 2 --bind 127.0.0.1:8765 'bd_master.api:create_app()'` behind an approved TLS-terminating reverse proxy with access controls, rate limits, request logging, and health monitoring. The application health endpoint verifies database connectivity. No permissive CORS policy is enabled.

Mutation requests require a verified bearer token, `Content-Type: application/json`, a bounded body (64 KiB maximum), duplicate-key-free JSON object, and an `Idempotency-Key` header (8–128 characters). Responses use `Cache-Control: no-store` and generic error bodies. The API emits secret-safe security log event codes for authentication denial, authorization denial, idempotency conflict and internal failure; it deliberately omits bearer tokens, request bodies, database paths and exception text. Routes are limited to direct signal-state review, persisted maker-authored review requests, checker decisions on those persisted requests, and reviewer-admin request/decision. The closed maker-request operation allowlist includes signal promotion, pipeline evidence creation, first-party verification review, HFT independent-evidence review, HFT external-corroboration review, public-contact review, and reviewed commercial metric creation. Maker-checker operations cannot accept a caller-supplied maker identity: the request stores the authenticated maker's stable identity and immutable operation payload, and the checker decision loads that identity from the database. The domain mutation, request decision, idempotency response, and audit-outbox event commit in one protected transaction.

The first reviewer administrators are bootstrapped offline from the protected application host using two separately authenticated Entra access tokens:

```bash
BD_MASTER_DB_PATH=/protected/path/bd_master.sqlite3 \\
BD_REVIEW_BOOTSTRAP_FIRST_TOKEN="$FIRST_ADMIN_ACCESS_TOKEN" \\
BD_REVIEW_BOOTSTRAP_SECOND_TOKEN="$SECOND_ADMIN_ACCESS_TOKEN" \\
BD_REVIEW_ENTRA_BOOTSTRAP_REQUIRED_APP_ROLE="ReviewerBootstrapAdmin" \\
python -m bd_master.bootstrap_reviewers
```

Both tokens must satisfy the same tenant, client allowlist, and authentication-context policy as normal API requests, and must carry the dedicated Entra app role named by `BD_REVIEW_ENTRA_BOOTSTRAP_REQUIRED_APP_ROLE` (separate from the normal reviewer role). Assign that bootstrap role only to the two designated administrators and remove the assignments after the initial bootstrap if the tenant policy requires. The bootstrap requires two distinct subjects in the same tenant, runs only when the reviewer registry is empty, inserts both administrators with the minimal `reviewers:administer`, `signals:read`, and `audit:read` grants, and writes two outbox events atomically. The command removes both token variables from its process environment before authentication. It cannot be repeated after any reviewer exists. The two administrators can then use the maker/checker admin-request API to provision other reviewers. Restrict bootstrap to an approved console session and remove token material from the shell/session immediately after use.

Available endpoints (`GET` is read-only; mutations use `POST`):

- `POST /v1/reviews/signals/{signal_id}`
- `GET /v1/review-requests` (list pending requests only for operations covered by the caller's current capabilities)
- `POST /v1/review-requests` (maker submits a fixed operation and operation-specific payload)
- `POST /v1/review-requests/{request_id}/decision` (checker approves or rejects the persisted maker request)
- `GET /v1/reviewer-admin/requests` (list pending administration requests for authorized reviewer administrators)
- `POST /v1/reviewer-admin/requests`
- `POST /v1/reviewer-admin/requests/{request_id}/decision`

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

Before production enablement, configure the real Entra tenant and two bootstrap administrators; migrate or permanently block every direct repository mutation path; deploy behind a production TLS proxy; configure the cross-account S3 audit environment and complete a live delivery/restore drill; run end-to-end HTTP tests against the real tenant; and obtain independent security review. Keep production review mutations disabled until those gates and real tenant configuration are verified.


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

The operation allowlist is enforced by the API and persisted request workflow. The real tenant configuration, deployment controls, operation-specific security review, and end-to-end tests remain mandatory.


## Atomic review transaction boundary

`execute_protected_review_transaction` is a connection-aware service primitive.
It authorizes a fixed operation against the current registry, optionally enforces
maker-checker separation, binds an idempotency key to the authenticated
`(iss, sub)` and canonical request, runs the mutation callback, and writes the
audit-outbox event plus immutable response in the same `BEGIN IMMEDIATE`
transaction. The callback must use only the supplied SQLite connection.
Failures roll back all state, audit, and idempotency writes together.

The primitive is not called by every legacy repository method. The CLI mutation handlers now fail closed; direct Python repository calls remain a privileged bypass until the remaining legacy methods are removed or made fail-closed. The WSGI API routes maker-checker actions through immutable persisted requests and updates request status in the same transaction as the protected mutation. It is not enabled in production until deployment and real-tenant acceptance gates pass. Tests exercise transaction commit, replay, conflict, rollback,
authorization denial, and maker-checker behavior.


## Independent audit sink

The local outbox is paired with an S3 Object Lock COMPLIANCE sink and a manual
delivery workflow. The sink requires a KMS key ARN in the audit account, checks
the AWS caller identity against the application account, checks that the bucket
owner is a different account, and verifies the exact object version, checksum,
KMS encryption, and retention before acknowledging an event. See
`docs/audit-outbox-delivery.md` for the environment contract and live acceptance
checklist. The existence of this integration does not mean AWS resources or
live acknowledgements have been configured.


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


## Persisted maker-checker requests

Maker-checker operations are not exposed as direct checker calls with a supplied maker subject. A maker creates a pending request using `POST /v1/review-requests`, with one of the fixed operations `evidence.create`, `reviewed_metric.create`, `payment_claim.review`, `crypto_payment_corroboration.review`, `hft_corroboration.review`, `signal.promote`, `first_party_verification.review`, `hft_independent_evidence.review`, or `public_contact.review`. The server derives the maker identity from the verified Entra token, checks the corresponding capability, validates the operation-specific payload shape, and stores the immutable request plus an audit-outbox event. The maker request does not perform the business mutation.

A different reviewer can inspect capability-filtered pending requests using `GET /v1/review-requests`, then submits `/v1/review-requests/{request_id}/decision`. Critical first-party identity, HFT independent-evidence/publisher-independence, and crypto-payment period/publication attestations are supplied in the checker's decision body, never by the maker. The API loads the maker identity and operation from the persisted row. Approval dispatches only to the matching protected service; the service changes the request to APPROVED inside the same transaction as the business mutation, idempotency response, and audit-outbox event. Rejection changes only the request state and audit outbox. A caller cannot replace the stored maker identity, change the operation, or alter the request payload at decision time. Checker confirmations are accepted only from the authenticated checker and must match the exact operation-specific confirmation set.
