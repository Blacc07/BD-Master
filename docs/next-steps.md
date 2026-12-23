# Delivery plan

## Completed in foundation PR
- Private repository bootstrap and CI.
- Separate pipeline identifiers and qualification policies.
- Evidence/contact/opportunity domain models.
- Explainable scoring and conservative duplicate matching.
- SQLite schema, CSV export, source adapter protocol.
- SQLite repository with audit event persistence.
- Acceptance tests for qualification, evidence validation, dedupe, and persistence.

## Next engineering increments
1. Add source-specific discovery adapters. Each adapter must have an explicit source policy, rate limit, provenance mapping, and failure tests.
2. Add a review queue that makes missing evidence and conflicting claims visible.
3. Add company/opportunity merge workflows so one company can retain separate market opportunities.
4. Add CLI commands and operational reports.
5. Add dashboard and scheduled runs only after adapter reliability and persistence are proven.

## Non-negotiable release gates
- Never qualify from a search snippet alone.
- Never fabricate people, roles, or contact channels.
- Never send outreach automatically.
- Never weaken mandatory gates to hit daily volume targets.
- Keep source and decision history available for audit.
