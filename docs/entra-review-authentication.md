# Entra reviewer authentication boundary

Status: fail-closed token verifier, read-only SQLite reviewer lookup, fixed operation policy,
maker-checker helper, and atomic review transaction primitive implemented. No HTTP service,
production mutation route, or administrator provisioning path is enabled. Not production-ready.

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
none of those resources has been configured or verified. No HTTP routes,
protected mutation call sites, or authenticated administrator provisioning
path is enabled. It
also does not prove that the tenant has configured Conditional Access, MFA,
the authentication context, app roles, or client assignments.

Before any review endpoint can be enabled, implement and test a separately
authenticated administrative provisioning and revocation process; wire every
legacy review mutation through the transaction boundary; configure the real
Entra tenant; configure the cross-account S3 audit environment and complete a
live delivery/restore drill; add end-to-end HTTP tests; and obtain independent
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


## Atomic review transaction boundary

`execute_protected_review_transaction` is a connection-aware service primitive.
It authorizes a fixed operation against the current registry, optionally enforces
maker-checker separation, binds an idempotency key to the authenticated
`(iss, sub)` and canonical request, runs the mutation callback, and writes the
audit-outbox event plus immutable response in the same `BEGIN IMMEDIATE`
transaction. The callback must use only the supplied SQLite connection.
Failures roll back all state, audit, and idempotency writes together.

The primitive is not yet called by legacy CLI repository methods and does not
make those methods a production service boundary. HTTP handlers must be added
and all protected mutation call sites must be migrated before the service can
be enabled. Tests exercise transaction commit, replay, conflict, rollback,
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
caller-supplied maker identity. These services are not exposed through HTTP or
CLI.

A first administrator cannot be created by these functions because that would
be circular and unsafe. A controlled bootstrap must be designed and approved
by the tenant/security administrators before any reviewer can be provisioned.
Direct SQLite access remains a privileged trust boundary and must be restricted
to the service/operator host.

### Maker identity provenance limitation

The current service-layer maker-checker helpers validate a supplied stable maker
identity against the live reviewer registry, including enablement, tenant, and
capability. However, the provisioning/revocation service currently accepts the
maker identity as an argument; it does not yet load that identity from a
separately persisted, authenticated maker request. Therefore this is not yet a
complete two-person approval workflow: a checker could nominate another
enabled administrator as the maker. Do not treat reviewer administration as
production-safe until a pending-request record is created by the authenticated
maker, becomes immutable, and is independently approved by a different
authenticated checker with both identities bound inside one transaction.

