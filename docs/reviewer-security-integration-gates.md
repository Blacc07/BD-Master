# Reviewer security integration gates

This integration layer is intentionally inert until its external trust boundaries are configured and independently validated.

## Identity and authorization

- Configure a dedicated Microsoft Entra application registration for the reviewer API.
- Pin the expected tenant, issuer, audience, signing algorithm and token lifetime.
- Map immutable Entra subject/object identity to a locally provisioned reviewer; do not authorize by display name or email alone.
- Require separate authenticated maker and checker identities for protected operations.
- Keep the operation-to-capability map explicit and deny unknown operations by default.
- Test expired, malformed, wrong-tenant, wrong-audience, wrong-issuer, wrong-signature and disabled-reviewer tokens.

## Audit integrity

- Keep the audit outbox transactionally coupled to the protected mutation.
- Configure a separate audit account and S3 Object Lock bucket in COMPLIANCE mode.
- Use a dedicated KMS key and least-privilege delivery identity.
- Verify retention, object lock headers, checksums, idempotent retries and immutable object retrieval.
- Do not treat local SQLite audit rows as an independent immutable audit sink.

## Deployment

- Terminate TLS at the documented reverse proxy and restrict the reviewer API to the intended operator network.
- Keep the reviewer service disabled until Entra, reverse proxy, service account, secrets and audit sink are independently configured.
- Complete bootstrap with two distinct administrators; remove bootstrap capability after first use.
- Exercise recovery using a separate target and verify wrong-key rejection.

## Acceptance evidence

Attach redacted configuration evidence, token-negative-test results, maker/checker separation results, audit delivery and retrieval proof, service hardening checks, and an independent reviewer sign-off. Never commit token values, client secrets, private keys, KMS credentials or real user data.

## Build synchronization

The cumulative integration branch is assembled from the verified first-party implementation and its regression suite. CI must be run against the exact pull-request head after synchronization; a green run from an earlier commit is not transferable.
