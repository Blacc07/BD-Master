# Autonomous analyst identity and decision attribution

## Product requirement

BD-Master's target operating mode is autonomous from discovery through qualification. The analyst in this workflow is a software service principal, not a human reviewer and not a simulated human identity. It must never claim to be a named person.

The stable principal is `bd-master-automated-analyst`. Persisted qualification decisions are signed with HMAC-SHA256 using a deployment-provisioned service credential. The signature covers the complete decision snapshot, including evidence, scores, reasons, timestamp, and policy output. The database repository verifies the signature and requires the audit actor to match the principal before it will persist a decision.

## Credential provisioning

Provision `BD_MASTER_ANALYST_KEY` through the deployment platform's secret manager. Use at least 32 bytes of cryptographically random material. For local development, generate a key with:

```sh
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Do not commit the value, put it in a config file, print it in logs, or reuse a test credential in production. Rotate it through the secret manager. The public `key_id` in each decision is the first 16 hexadecimal characters of SHA-256 over the key; it is an identifier, not the key itself.

If the credential is missing, too short, or does not match the decision signature, persistence fails closed. Caller-supplied `--actor` labels do not authenticate the qualification analyst. The CLI and orchestration use the fixed service-principal identity for persisted qualification decisions.

## Audit fields

Each signed decision stores an `analyst_attribution` object with:

- `principal`: stable service identity.
- `principal_type`: `AUTOMATED_SERVICE`.
- `analyst_version` and `decision_policy_version`.
- `authentication`, `signature_algorithm`, and non-secret `key_id`.
- `signature`: HMAC-SHA256 over the complete decision snapshot, excluding only the signature field itself.

Changing any decision field invalidates the signature. The signature proves that a holder of the configured service credential signed that exact decision; it does not prove that a source's claims are true, that the credential is uncompromised, or that the scoring policy is correct. Those properties require evidence controls, source validation, secret management, tests, and operational monitoring.

## Autonomous qualification boundaries

Automation does not mean accepting every candidate. The decision engine must continue to exclude leads with unresolved identity, missing mandatory evidence, stale or conflicting sources, unavailable critical checks, insufficient evidence confidence, or unsupported commercial metrics. The system should emit only qualified leads in the final lead feed; intermediate candidates and failed assessments remain internal audit/research state.

No human review is a required qualification gate in the target product. Automated decisions must be explainable and reproducible from their evidence references, policy version, scoring breakdown, and signed audit record. Any future manual override must be a separately authenticated, explicitly recorded exception and must not be silently represented as an automated analyst decision.

## Current implementation scope

The signed service identity is enforced at the decision-persistence boundary and used by the CLI and orchestration for persisted qualification decisions. Fresh, verified first-party assessments can now be promoted into pipeline-scoped evidence automatically; the approval record and evidence IDs are retained in a signed immutable review snapshot and audit event. Fresh same-domain Schema.org Organization identity candidates can also be registered as company research targets by a signed automated decision, with the decision retained in the append-only audit log. These identity registrations create research targets only and never qualify a lead. Missing service credentials fail closed. This is still an incremental implementation, not completion of the autonomous discovery-to-qualification pipeline: independent external corroboration, calibration of the deterministic commercial-metric rubric against real prospect outcomes, a configurable service catalogue for opportunity matching, and the final production acceptance trial remain work in progress. The current lead feed already exposes only qualified records with evidence-linked opportunity themes. Production scheduling and outreach remain disabled until the relevant security and operational gates are met.
