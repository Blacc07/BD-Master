# Lead-generation-only operating scope

## Product boundary

BD Master discovers, researches, qualifies, ranks and exports prospective customers for the owner's approved services:

- HFT & Market Making
- CEX/DEX Liquidity Management
- Crypto Payment Infrastructure

BD Master is not an outreach platform. It must not send email, direct messages, social messages, connection requests, proposals or follow-ups. It must not create campaigns, sequences, mailboxes or automated sender integrations. The owner handles all prospect contact manually outside BD Master.

## What a lead record must contain

A qualified lead should retain, where available:

- Verified company identity and official website.
- The matching service/opportunity type.
- Evidence-backed reason the company may need that service.
- Source URLs, excerpts, observation dates and provenance.
- Independent-source corroboration and evidence freshness.
- Explainable qualification and service-fit scores (never presented as probabilities).
- Publicly disclosed decision-maker candidates and their source pages.
- Explicit unknowns, contradictory evidence and unavailable sources.

A public job vacancy, partner programme, provider announcement, token launch, roadmap or generic market trend is a discovery clue, not proof of an external buying mandate. Internal hiring and companies already selling the same service must not be mislabelled as buyers. An opportunity remains review-required or excluded when procurement need, identity, evidence, freshness or commercial thresholds are not established.

## Zero-cost research boundary

Use only the configured public RSS/Atom feeds, official company websites and public source material. The procurement-focused Google News RSS queries in config/sources.toml are free discovery inputs, not a guaranteed or contracted search API. Google News RSS is an experimental, undocumented endpoint; a feed outage must be reported as unavailable, not converted into zero demand or silently treated as a successful empty search.

Do not add paid enrichment vendors, paid search APIs, premium datasets, paid hosting, credit-card trials or paid database services. Respect source terms, robots policies, rate limits, data minimisation and applicable privacy rules. Never scrape behind logins or guess personal contact details.

## Manual lead-generation run

For an already provisioned local environment and database, the intended sequence is:

```bash
python -m bd_master run-cycle --db bd_master.sqlite3 --autonomous --fail-on-error
python -m bd_master submissions --db bd_master.sqlite3 --export-csv exports/qualified-leads.csv
```

The autonomous run requires the configured analyst credential and only emits leads that pass the existing signed evidence-promotion, freshness, identity, hard-gate, metric and qualification rules. A failed or unavailable stage must remain visible in the run report; do not relax qualification thresholds to increase lead counts.

To inspect the broader evidence-backed service-prospect research queue (which can include review-required candidates, not just fully qualified submissions):

```bash
python -m bd_master service-prospects --db bd_master.sqlite3 --export-csv exports/service-prospects.csv --fail-on-error
```

The service-prospect queue is not equivalent to a qualified-lead list. Keep its status and evidence dispositions visible in exports.

## Output and safety

CSV/JSON outputs are lead research deliverables only. They are not outreach authorisation. BD Master must not contact prospects or perform external commercial actions. Do not publish plaintext prospect data in public GitHub logs, commits or artifacts; follow the encrypted-state and report-handling procedures in the zero-budget operating model.

## Release status

This scope reduces the product to lead discovery and qualification, but does not waive production acceptance. The manual batch mode, protected state configuration, encrypted backup/restore, live-source smoke test and real-prospect shadow trial must be evidenced before claiming production readiness. Scheduled runs, hosted dashboards, reviewer API, outreach, trading and payment execution remain out of scope.