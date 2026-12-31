# Open-source reference review: lead discovery and delivery

Reviewed 2026-12-30 for BD Master.

## Primary reference: OpenOutreach

- Repository: https://github.com/eracle/OpenOutreach
- Finder: https://github.com/eracle/OpenOutFind
- Sender: https://github.com/eracle/OpenOutSend
- Advertised licence: Apache License 2.0 (each repository includes the licence text).

OpenOutreach is a genuine, close functional analogue: the owner describes a product and target market; OpenOutFind discovers and qualifies matching prospects, writes a human-readable reason for each verdict, stores them in a local CRM, and exports CSV or JSON Lines; OpenOutSend receives the lead stream separately and manages mailbox delivery.

### Relevant engineering patterns

1. **Separate discovery from delivery.** Finding and qualifying leads is an independent process from sending email. BD Master retains this separation and does not send outreach automatically.
2. **Use a bounded job with a clear goal.** A prospecting run should return a result and stop, not require a forever-running daemon to communicate progress.
3. **Make the hand-off a stable data contract.** OpenOutFind emits one JSON object per line. BD Master now supports the same useful interoperability pattern for qualified submissions and service-prospect candidates, preserving nested evidence and contact records.
4. **Explain each selection.** A prospect record should carry the evidence and reason for its service fit, not just a name and score.
5. **Make spend opt-in.** OpenOutFind defaults paid email lookup off. BD Master keeps its $0 enrichment policy and introduces no paid provider.
6. **Keep sender safeguards independent.** OpenOutSend has mailbox, suppression, opt-out and pacing logic. Those are useful future design references, but importing a sender would be the wrong first step for BD Master: the requested owner workflow is lead delivery for the owner to review and contact.

## Important incompatibilities

OpenOutFind depends on a licensed discovery data provider (BetterContact Lead Finder) and uses an LLM API key. Verified work-email enrichment consumes provider credits; the README also describes an optional paid Apollo lookup. OpenOutreach's integrated run additionally requires a mailbox and app password. These dependencies are not compatible with BD Master's strict $0 enrichment policy and would make the product dependent on third-party commercial terms.

Accordingly, BD Master does **not** install or call OpenOutreach, BetterContact, Apollo, or OpenOutSend as runtime dependencies. It reuses the portable architecture ideas and preserves its own free/public-source adapters, chain research, evidence provenance, and stricter qualification rules.

## Implementation in BD Master

- Added the JSON Lines submission exporter, which writes one complete finite-JSON record per line, preserves nested evidence and contact fields, and atomically replaces the destination only after the full export has serialized successfully.
- Added the submissions command's JSONL export option for qualified owner-ready leads.
- Added the service-prospects command's JSONL export option for service-fit candidates that still require analyst review.
- Both exports report that outreach was not sent. JSONL export does not grant outreach authorization.
- CSV export remains available for spreadsheet workflows.
- The $0 budget and manual owner-controlled outreach boundary are unchanged.

Examples:

```bash
python -m bd_master submissions --export-jsonl out/qualified-leads.jsonl
python -m bd_master service-prospects --pipeline market_making_hft --export-jsonl out/hft-prospects.jsonl
python -m bd_master service-prospects --pipeline crypto_payments --export-jsonl out/payment-prospects.jsonl
```

## Licensing and attribution

The reference repositories advertise Apache 2.0. This implementation adapts general architectural patterns and the JSON Lines interoperability concept; it does not copy OpenOutreach source files or bundle its packages. If a future change ports or modifies source code from those repositories, preserve the applicable Apache 2.0 licence, copyright notices, NOTICE file if present, and prominent notices for modified files.

## Search accuracy correction

The earlier suggestions named ProspectFinder and Lead Search Agent without giving reproducible repository paths. The exact ProspectFinder candidate remains unverified and is withdrawn. Lead Search Agent is now grounded to the actual repository listed above (kandarpa02/lead_agent); it is a valid secondary reference, but it is not the exact generic project description from the earlier answer. OpenOutreach / OpenOutFind / OpenOutSend remain the closest integrated finder-and-sender reference set.


## One-command BD Master workflow

The same review also identified that BD Master previously exposed discovery and service-prospect construction as separate CLI operations. The new bounded `lead-run` command composes the existing stages without introducing a second research engine:

```bash
python -m bd_master lead-run --pipeline market_making_hft \
  --research-contacts \
  --export-prospects-jsonl out/hft-prospects.jsonl \
  --export-qualified-jsonl out/hft-qualified.jsonl

python -m bd_master lead-run --pipeline crypto_payments \
  --research-contacts \
  --export-prospects-jsonl out/payment-prospects.jsonl \
  --export-qualified-jsonl out/payment-qualified.jsonl
```

The command runs the existing bounded discovery/research cycle with persistence enabled, builds service-specific prospect candidates, optionally researches public decision-maker candidates, and writes separate JSONL files for review-required prospects and already-qualified submissions. It reports stage errors and can return a non-zero exit with `--fail-on-error`. It does not run in autonomous analyst-signing mode and never sends outreach.


## Additional repositories inspected

### KeeLead

- Repository: https://github.com/Atum246/keelead
- Licence: MIT.
- Product shape: self-hosted lead-generation dashboard, source registry, lead scoring, enrichment, email verification, MCP tools and exports.
- Useful ideas: a source registry with capability/rate-limit metadata, one normalized lead model, and configurable per-source enablement.
- **Not safe to copy wholesale.** The README advertises 35 no-key sources and 27 optional premium sources, but source inspection found synthetic data paths: the Product Hunt adapter generates random names, email addresses, phone numbers and companies rather than retrieving verified Product Hunt records; parts of the lead engine also generate demo businesses/contacts. The compliance module includes stub behavior such as consent always returning true and hard-coded deletion/retention results. The generic HTTP source helper also swallows errors and does not itself provide BD Master's pinned-DNS/SSRF protections. These are unsuitable as production qualification or compliance components.
- Decision: no code imported. Only the general idea of explicit provider capability metadata is retained for future adapter work. Each source would need independent implementation, terms review, evidence provenance, and adversarial tests before use.

### Lead Search Agent

- Repository: https://github.com/kandarpa02/lead_agent
- Licence: MIT.
- Product shape: local-first FastAPI/PostgreSQL campaign prospecting, public-web evidence collection, deterministic qualification, lead audits and human-approved outreach.
- Useful ideas: structured campaign briefs, an eight-factor transparent score, evidence and opportunity-gap audit, and explicit approval before sending.
- Limitations: requires a configured OpenAI-compatible model API and Docker/PostgreSQL deployment; optional Gmail OAuth is required for sending. Its general-purpose marketing qualification model is not a substitute for BD Master's HFT/liquidity/payment-specific hard eligibility rules.
- Decision: reuse the human-review and lead-audit pattern conceptually; do not import its AI API dependency or generic scoring weights.

### AI Lead Generation Agent

- Repository: https://github.com/ruchspatil/AI-Lead-Generation-Agent
- Product shape: n8n workflow using OpenAI, Apify and CRM/Sheets storage.
- Limitations: paid/provider-dependent workflow components; the inspected repository did not expose a clear licence file. It is not a zero-budget code-reuse candidate.
- Decision: reference only; no code imported.

### Rejected or unverified earlier names

- The exact repository previously described as ProspectFinder could not be verified.
- The candidate path for Lead-Generation-Agents--7.AI-SDR-Prospecting-Agent returned 404 during inspection.
- These names are not used as implementation references.

## Reuse decision

The only changes made in this implementation are original BD Master code: a JSON Lines hand-off and a single bounded command that composes BD Master's existing discovery, research, service-prospect, contact-candidate and export stages. No third-party source files or runtime dependencies were copied. This avoids inheriting synthetic-data paths, paid enrichment requirements, generic scoring assumptions or weaker network-security controls.
