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

The earlier suggestions named ProspectFinder and Lead Search Agent as though they were verified repository matches. A reproducible exact-name GitHub repository inspection did not establish those as the specific projects previously described. They are therefore withdrawn as implementation references. OpenOutreach / OpenOutFind / OpenOutSend are the verified primary reference set for this review.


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
