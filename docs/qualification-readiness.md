# Qualification readiness report

Use the read-only readiness command to see which mandatory evidence and
commercial metrics are missing before creating a decision:

    python -m bd_master qualification-readiness COMPANY_ID --pipeline market_making_hft --db bd_master.sqlite3

Optionally include the explicit commercial-metrics JSON used by
`decide-reviewed`:

    python -m bd_master qualification-readiness COMPANY_ID --pipeline market_making_hft --metrics metrics.json --db bd_master.sqlite3

The report shows identity status, every hard check, missing claim names,
required/supplied metrics, metric coverage, stale evidence, and a non-persisted
decision preview. A preview that is submission-eligible is not itself an
internal submission; run `decide-reviewed` separately to save the immutable
decision. The readiness command never persists decisions or creates submissions.


Commercial metric records are accepted only when their source URL matches fresh reviewed evidence for the metric's required claim type. Metrics with missing, stale, invalid, or mismatched source evidence are excluded from the preview and listed with a reason; they are not silently scored.
