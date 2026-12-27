# Production reviewer authorization architecture

**Status:** Entra token verification, fail-closed WSGI API, one-time bootstrap, reviewer registry, maker-checker requests, fixed operation policy, protected review transactions and route-facing mutation services are implemented on PR #56. Production tenant registration, deployment hardening, independent audit sink activation, legacy direct-method retirement and operational/security acceptance remain outstanding. See [identity-provider-decision.md](identity-provider-decision.md).  
**Related:** issue #58; umbrella integration PR #56.

## Decision

Keep the GitHub CLI identity lookup as a workstation-only interim control. Production review decisions must pass through a dedicated review service. The service authenticates a human with an organization-managed OIDC identity provider, authorizes the verified principal for a specific decision type, and is the only process permitted to write review decisions to the production SQLite database.

Do not expose the SQLite file, repository Python API, or a caller-supplied `reviewer` / `actor` field to analysts or network clients. Do not treat a GitHub username, email address, request header, workflow input, or unsigned JWT payload as proof of identity.

## Trust boundaries

1. **Identity provider:** the organization-managed OIDC issuer authenticates the human and issues a short-lived signed access token.
2. **Review service:** validates token signature against issuer-published keys, issuer, audience, expiry, not-before, subject, authorized client, and required authentication context. It maps the stable issuer + subject pair to an internal principal and checks current account status.
3. **Authorization policy:** evaluates an explicit role and decision-type policy on every request. Roles are assigned out-of-band by an administrator; a client cannot self-assert roles.
4. **Database writer:** the service's least-privilege runtime identity is the only principal with write access to the production database. Analyst clients have no filesystem or database credentials.
5. **Independent audit sink:** every accepted and rejected review attempt is written to a separately administered append-only store. A review is not acknowledged as committed unless both the authoritative decision and its audit/outbox record are durable. Export delivery is retried from a transactional outbox.

## Authentication contract

The WSGI reviewer API accepts a bearer access token from the approved issuer. The current API exposes read-only health and pending-request reads, plus authenticated maker/checker request creation and decisions; domain mutations are dispatched only from persisted review requests. Token validation must use a maintained OIDC/JWT library and issuer JWKS; do not implement cryptographic JWT verification manually.

Required checks:
- Exact allow-listed issuer and API audience.
- Valid signature and permitted signing algorithm from trusted issuer metadata.
- `exp`, `nbf`, and bounded clock skew.
- Non-empty stable `sub`; do not use mutable display name or email as the primary key.
- Approved authentication context / MFA claim for privileged review actions.
- Current user active status and no revocation / disablement according to the configured identity lifecycle policy.
- Strict maximum token age and TLS-only transport.

The service derives identity from validated claims. Request-body reviewer strings are rejected or ignored; they can never establish identity. The supported maker/checker operations include signal promotion, evidence creation, first-party verification review, HFT independent-evidence review, HFT external-corroboration review, public-contact review and reviewed metric creation. Audit outbox events record issuer, subject, client identifier, validated authentication contexts, and a SHA-256 fingerprint of the exact bearer token for correlation; raw bearer tokens are never stored. The fingerprint is not an authentication credential and must not be accepted as one.

## First-party verification review API

The first-party assessment queue is available to authenticated reviewers with a live `evidence:review` registry grant:

```http
GET /v1/companies/{company_id}/first-party-verifications
Authorization: Bearer <Entra API access token>
```

The response is company-scoped and bounded to the first 50 assessments. It
returns stored assessment provenance, claim candidates, review state and any
immutable decision; it does not itself change qualification state. To submit a
decision, create a maker-authored `first_party_verification.review` request
through `POST /v1/review-requests`, then have a different authorized reviewer
approve or reject it through
`POST /v1/review-requests/{request_id}/decision`. The checker must supply the
source-identity and claim-attribution confirmations required by the operation.
Both identities are derived from Entra tokens and the persisted request, not
from request-body reviewer labels. The protected service publishes evidence,
records the immutable decision, completes idempotency and writes the audit
outbox event in one transaction.

## Deployment templates

Reference deployment files are provided under `deploy/`:
- `systemd/bd-master-reviewer-api.service.example` runs the API as a dedicated unprivileged service account with a private state directory and systemd filesystem/kernel hardening.
- `systemd/reviewer-api.env.example` is a placeholder-only environment template and leaves `BD_REVIEW_API_ENABLED=false`.
- `nginx/reviewer-api.conf.example` terminates TLS, limits request size/rate/concurrency, and proxies only to the loopback API listener.

These are deployment templates, not evidence of a live production deployment. The step-by-step host setup, two-person bootstrap, activation gate and operational checks are in [the deployment runbook](../deploy/README.md). Replace all placeholders, create the service account and protected state directory, configure trusted proxy ingress and certificate renewal, restrict the environment file to root and the service group, and validate the Nginx/systemd configuration on the target OS. Do not change the API activation flag to true until Entra app registration, tenant policy, reviewer bootstrap and the operational release gates are verified. The built-in WSGI server must remain loopback-only.

## Authorization policy

Use deny-by-default role-based authorization. Define separate capabilities, at minimum:
- `signal.review`
- `signal.promote`
- `first_party_verification.review`
- `hft_corroboration.review`
- `crypto_payment_claim.review`
- `commercial_metric.create`
- `public_contact.review`

A role grants an explicit set of capabilities. Promotion and qualification-affecting approvals should require a distinct elevated capability and, where operationally appropriate, a second reviewer. Enforce separation of duties: the principal who submitted or generated an item must not approve it when that conflict rule applies. Check authorization against current server-side assignments on every request; do not rely on roles cached in a long-lived client token.

## Review request and replay controls

Every state-changing request must carry a client-generated idempotency key. Persist a unique constraint over the idempotency key and authenticated principal, together with a canonical request digest and the resulting review ID. Repeating the same key and same payload returns the original result; reusing it with a different payload is rejected and audited.

Use optimistic concurrency (expected candidate/review version) so two reviewers cannot silently overwrite each other. Review decisions remain append-only. Rejections, authorization failures, replay conflicts, and revoked-principal attempts are recorded in the independent audit stream without storing secrets or unnecessary personal data.

## Data and audit model

Add a new principal reference to new review records:
- `principal_issuer`
- `principal_subject`
- `principal_display` (optional, non-authoritative)
- `authn_context`
- `authorization_policy_version`
- `request_id` and `idempotency_key`
- `reviewed_at`

The stable identity key is `(principal_issuer, principal_subject)`. Existing `reviewer` / `actor` text values are historical labels, not verified principals. Preserve them as historical metadata; do not backfill guessed subjects or rewrite past audit records.

Use a transactional outbox written in the same DB transaction as the review decision. A separate worker delivers signed audit events to an independently administered append-only destination (for example, a cloud audit/logging account with retention lock / WORM policy). The sink must have separate credentials, administration, retention, and restore procedures from the application host. Alert on delivery lag and failures. Define whether a decision remains pending until sink acknowledgement; the recommended policy is to persist as pending and withhold qualification effect until audit delivery is confirmed.

## Implemented API surface

- `GET /health` (read-only liveness check)
- `GET /v1/review-requests` (capability-filtered pending maker requests)
- `POST /v1/review-requests` (persist an immutable maker proposal)
- `POST /v1/review-requests/{request_id}/decision` (independent checker approval/rejection)
- `GET /v1/reviewer-admin/requests` and `POST /v1/reviewer-admin/requests` (reviewer administration queue/proposals)
- `POST /v1/reviewer-admin/requests/{request_id}/decision` (independent administrator decision)

All state-changing POST requests require a validated Entra bearer token, JSON content type and a principal-scoped `Idempotency-Key`. Domain-specific maker payloads are constrained by a closed operation schema; the checker identity is taken from the bearer token and the maker identity is loaded from the persisted request.

## Production WSGI deployment boundary

The built-in `python -m bd_master.api` server is loopback-only and intended for local diagnostics. For a production deployment, install the optional server extra and run the WSGI factory behind an organization-managed TLS reverse proxy:

```bash
python -m pip install -e ".[server]"
gunicorn --workers 2 --threads 4 --timeout 30 --bind 127.0.0.1:8765 'bd_master.api:create_app()'
```

Set `BD_REVIEW_API_ENABLED=true`, `BD_MASTER_DB_PATH`, and all required `BD_REVIEW_ENTRA_*` values through the deployment's secret/configuration manager. The service must run under a dedicated non-interactive identity with exclusive database write access. Do not expose the Gunicorn loopback listener directly to the network. Configure proxy TLS, strict ingress allowlists, request rate limits, health monitoring, process supervision, log redaction and graceful restart behavior before enabling any review route. This is deployment guidance, not evidence that such an environment currently exists.

## Operational controls

- Run the service under a dedicated non-interactive service identity.
- Restrict database file, backups, and encryption keys to the service and backup identities.
- Analysts have no shell, filesystem, DB, or Python process access on the production host.
- Keep secrets in a managed secret store; rotate OIDC client credentials and audit sink credentials.
- Restrict network ingress to approved clients; enforce TLS and rate limits.
- Keep service, identity provider, database, and audit sink clocks synchronized.
- Alert on authorization denials, repeated failures, disabled-user activity, outbox backlog, audit sink errors, and schema / file integrity changes.
- Back up the DB and audit sink independently; regularly restore both into isolated targets and verify event continuity.
- Do not enable scheduled discovery, qualification promotion, outreach, or submission as part of this authorization rollout.

## Required test matrix

| Scenario | Expected result |
|---|---|
| Missing, malformed, unsigned, or invalid-signature token | Deny; security event recorded |
| Wrong issuer or audience | Deny |
| Expired / not-yet-valid token | Deny |
| Unknown or disabled subject | Deny |
| Revoked user or stale role assignment | Deny on next request |
| Valid identity, insufficient capability | Deny; no state mutation |
| Forged body `reviewer` / `actor` | Reject or ignore; identity remains token-derived |
| Replay same idempotency key and payload | Return original result; no duplicate review |
| Replay same key with altered payload | Conflict; audit event |
| Concurrent conflicting reviews | One succeeds; other gets conflict |
| Audit sink temporarily unavailable | Durable outbox; qualification effect remains pending per policy |
| Database host replaced | Restore DB and independently retained audit trail; verify continuity |
| Direct analyst DB/API attempt | No credentials / network route; denied |
| Separation-of-duties violation | Deny and audit |

## Delivery plan and gates

1. **Provider and threat-model selection:** Microsoft Entra ID is selected as the single-tenant provider. The production tenant, app registration, Conditional Access, MFA/authentication context, app roles, client assignments and lifecycle controls still require administrator configuration and verification.
2. **Service and token boundary:** implemented on PR #56 using PyJWT/JWKS validation and a bounded WSGI API. Production TLS proxy, deployment identity, ingress policy, rate limits and real-tenant end-to-end validation remain pending.
3. **Authorization and persistence:** reviewer registry, fixed operation policy, persisted maker-checker requests, idempotency and transactional outbox are implemented. Remaining direct repository methods must be retired or made inaccessible; all domain mutations must be invoked only through protected services.
4. **Independent audit:** transactional outbox and delivery worker are implemented. The separate audit AWS account, workload role, Object Lock bucket, KMS key, protected environment, alerting and live delivery/restore drill remain unconfigured.
5. **Adversarial testing:** automated tests exist for token verification, registry authorization, maker-checker, idempotency, API request handling and protected mutations. The latest integration head still needs a successful full CI run and the real-tenant adversarial test matrix, penetration review, secret-rotation test, revocation test and host-replacement recovery drill.
6. **Shadow mode:** run with real authenticated reviewers and genuine prospects in an isolated environment, with no qualification effect; reconcile decisions and audit records against controlled manual review.
7. **Release approval:** require independent security approval, operational owner sign-off, successful backup/restore and audit-sink drills, real-prospect shadow-trial acceptance, and explicit release approval before enabling production mutations.

## Current implementation boundary

PR #56 contains the Entra verifier, WSGI reviewer API, reviewer registry and bootstrap workflow, fixed operation policy, persisted maker-checker requests, protected mutation services and transactional audit outbox. This is a substantial implementation foundation, not a production deployment. The service remains disabled unless explicit runtime configuration is present. `BD_MASTER_DB_PATH` must point to an existing restored, intact BD Master SQLite database using a normalized absolute path under a service-owned directory that is not group/world writable; the database and any SQLite sidecars must be private, singly-linked regular files. Startup performs SQLite quick-check and foreign-key validation and refuses to create a new empty production database. Bootstrap access tokens are entered interactively through no-echo terminal prompts, never command-line arguments or environment variables. Do not enable production review actions or merge the integration PR until the outstanding tenant, infrastructure, legacy-path, CI, audit, recovery, shadow-trial and independent-approval gates are evidenced.


## Request parser hardening

The WSGI boundary rejects duplicate JSON object keys, non-finite numeric values (including exponent overflow), malformed UTF-8, truncated/oversized bodies, and unpaired UTF-16 surrogate code points in both JSON keys and values. The latter is important because Python can decode an escaped lone surrogate into a string that later fails UTF-8 response serialization; reject it as a client error before dispatch or persistence. Regression tests cover both key and value positions. These parser tests still require execution on an allocated CI runner before release acceptance.


## First-party assessment read authorization snapshot

The reviewer GET route for first-party verification assessments now starts a SQLite read transaction, resolves the reviewer's enabled principal and `evidence:review` capability from that same connection, and reads the assessment rows before leaving the transaction. This closes a revocation race in which a grant could previously be checked on one connection and revoked before the protected data was fetched on another. The route remains read-only and returns only the bounded first 50 assessments.
