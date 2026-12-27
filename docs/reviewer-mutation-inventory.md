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

- `review_discovery_signal` implements the `signal.review` operation.
- `promote_discovery_signal` implements `signal.promote` with an independently authorized maker/checker pair. It creates the company, first-party presence evidence, REVIEW_REQUIRED opportunity, signal linkage and audit-outbox event atomically. Replays return the original company result.
- `review_hft_independent_evidence` implements `hft_independent_evidence.review` with maker-checker authorization. It requires the exact existing company/pipeline/claim/source evidence row, confirms the source is outside the company's official domain, and atomically inserts the immutable attestation plus outbox event.
- The server supplies a verified Entra principal and an idempotency key.
- The transaction performs live registry authorization and executes the
  transition, state update, and audit-outbox write atomically.
- The actor stored in `discovery_signals.reviewed_by` is the authenticated
  principal subject, never a request-supplied display name.
- Replays with the same principal/key/payload return the persisted response;
  key reuse with a different payload is rejected by the shared idempotency
  repository primitive.

## Remaining legacy mutation surfaces

| Repository method | Mutation | Required protected operation |
| --- | --- | --- |
| `promote_signal` | Creates company, evidence and opportunity; links discovery signal | `promote_discovery_signal` now provides the protected path; legacy method still must be removed or blocked |
| `review_hft_independent_evidence` | Creates immutable HFT evidence attestation | Protected service now exists; legacy repository method still must be removed or blocked |
| `review_first_party_verification` | Records decision and may publish evidence | `first_party_verification.review` with maker-checker |
| `review_public_contact_candidate` | Records decision and may create contact | `public_contact.review` with maker-checker |
| `add_contact` | Creates public contact | Restrict to reviewed-candidate approval path; remove direct route access |
| `qualify_opportunity` | Recalculates and persists opportunity decision | Separate deterministic system-principal operation; never trust actor string |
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

This file and the authenticated signal-review, maker-checker promotion, and HFT independent-evidence services are implementation steps, not
proof that legacy methods are inaccessible. There is no production HTTP
service yet, so the new service is not externally reachable. The listed
legacy methods remain a Gate 2 security blocker until migrated or blocked.
