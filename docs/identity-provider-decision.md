# Identity provider decision: Microsoft Entra ID

**Decision status:** selected as the default production identity provider; tenant registration and security-owner approval are still required before activation.

## Decision

Use **Microsoft Entra ID** as the production OIDC identity provider for human reviewer authentication.

This is the best default for an organization-operated production review boundary because it is a managed workforce identity platform with mature OIDC discovery/JWKS, conditional access and MFA controls, account disablement/lifecycle integration, and centralized application/role administration. It avoids the operational burden of running and patching a self-hosted identity provider. The choice is not a claim that a tenant or application is already configured.

## Deployment contract

Use the Entra v2.0 tenant-specific issuer and discovery metadata. Do not use the `common`, `organizations`, or `consumers` multi-tenant authority for this service.

Required deployment settings (values must come from the actual Entra application registration and tenant; never guess or commit secrets):

- `BD_REVIEW_OIDC_ISSUER`: exact tenant-specific v2 issuer, validated against discovery metadata.
- `BD_REVIEW_OIDC_DISCOVERY_URL`: tenant-specific OpenID configuration URL.
- `BD_REVIEW_OIDC_AUDIENCE`: API application/client ID URI or configured audience.
- `BD_REVIEW_OIDC_CLIENT_ID`: confidential service client ID where required by the chosen flow.
- `BD_REVIEW_OIDC_REQUIRED_ACR` / authentication-context policy: approved MFA/authentication-strength claim contract.
- `BD_REVIEW_OIDC_ALLOWED_TENANT_ID`: exact tenant ID.
- `BD_REVIEW_AUTHZ_POLICY_FILE`: administrator-managed role-to-capability mapping, mounted read-only.

No client secret, private key, tenant identifier, issuer, audience, group ID, or role assignment is supplied by this repository. Secrets belong in a managed secret store. Prefer workload identity/federated credentials for service-to-service access where supported; do not store credentials in source control.

## Token validation requirements

Use a maintained OIDC/JWT library. Validate signature against issuer JWKS, exact issuer, API audience, allowed algorithm, `exp`, `nbf`, bounded clock skew, tenant ID, non-empty stable `sub`, authorized client, and required MFA/authentication context. Reject ID tokens where an API access token is required. Never trust unverified JWT claims, caller-supplied reviewer fields, email, display name, or mutable username as principal identity.

Key rotation must follow OIDC metadata/JWKS refresh semantics with bounded caching and fail-closed behavior when keys cannot be refreshed safely. Validate the configured issuer against the discovery document; do not accept arbitrary token-provided `jku` or key URLs.

Map the stable identity to `(iss, sub)`. Resolve current enabled status and role assignments server-side on every decision. Prefer app roles assigned to dedicated Entra security groups; do not infer authorization from arbitrary user profile attributes. Apply least privilege and separation of duties, including distinct capabilities for review and promotion.

## Application registration and administration checklist

1. Create a single-tenant Entra app registration for the BD Master review API and a separate confidential client for the review service if the selected deployment flow requires it.
2. Register the exact API audience and expose only the required delegated/application permissions.
3. Define app roles for the capabilities in `reviewer-authorization-architecture.md`; assign them only to approved reviewer groups through an administrator-controlled process.
4. Require phishing-resistant MFA/authentication strength for privileged review actions where the tenant supports it; document the exact claim emitted and test it.
5. Configure sign-in and audit log retention, emergency account disablement, break-glass access, and role-change review.
6. Provide tenant ID, issuer, discovery URL, audience, client ID, and approved auth-context contract through deployment configuration/secret management.
7. Have the security owner approve the tenant, registration, role mapping, and threat model before enabling any route.

## Implementation and release boundary

This ADR selects the provider; it does not assert that OIDC verification or authorization has been implemented. Until the review service validates real Entra-issued access tokens, enforces server-side capabilities, records stable principals, applies idempotency/concurrency controls, and writes to an independently administered audit sink, production review actions remain disabled. Existing GitHub CLI identity resolution remains workstation-only.

Required tests include wrong tenant/issuer/audience, invalid signature, expired/not-yet-valid token, ID token presented as access token, missing MFA context, disabled/revoked user, insufficient role, forged body reviewer, replay, altered-payload idempotency conflict, concurrent review, separation-of-duties violation, and audit sink outage.

## Why not the alternatives?

- **Okta/Auth0:** capable managed alternatives, but introduce another workforce identity platform and licensing/administration decision without evidence they are already the organization's standard.
- **Keycloak:** standards-capable and flexible, but self-hosting adds patching, high availability, key rotation, backup, and incident-response responsibilities. It is not the safer default for a small team unless there is an established platform team.
- **GitHub-only identity:** useful for repository/workstation operations, but not a substitute for production workforce authentication, conditional access, revocation, or decision-specific role administration.

The choice should be revisited only if the organization already has a mandated workforce IdP or a security requirement incompatible with Entra ID.
