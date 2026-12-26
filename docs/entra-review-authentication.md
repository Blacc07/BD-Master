# Entra reviewer authentication boundary

Status: fail-closed token verifier and read-only SQLite reviewer lookup implemented;
not wired to an HTTP service or review mutation path. Not production-ready.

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
`authorize_reviewer` with an authoritative server-side principal lookup.
That record must be currently enabled and contain the requested capability.
Lookup failures, unknown/disabled principals, malformed capability records,
and missing capabilities fail closed. A production implementation must make
revocation effective promptly and must not trust caller-supplied reviewer names
or role/capability fields.

## Deliberate non-goals and remaining blockers

This commit does not expose routes, mutate review state, create reviewer
assignments, implement separation-of-duties policy, persist idempotency keys,
write transactional audit outbox events, or provide an independent immutable
audit sink. It also does not prove that the tenant has configured Conditional
Access, MFA, the authentication context, app roles, or client assignments.

Before any review endpoint can be enabled, implement and test a separately authenticated administrative provisioning and
revocation process, capability-to-operation policy, separation of duties,
idempotency and concurrency controls, transactional audit outbox, and
independent audit acknowledgement. Add end-to-end HTTP tests and independent
security review. Keep all production review mutations disabled until those
gates and real tenant configuration are verified.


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

The operation allowlist and separation helper are an authorization foundation,
not a completed separation-of-duties deployment. Administrative provisioning,
operation-specific policy review, route integration, and end-to-end tests
remain mandatory.
