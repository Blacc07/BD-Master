# Portfolio qualification readiness report

The read-only `portfolio-readiness` command reports the current evidence and
commercial-metric gaps for every registered company in both pipelines.

Examples:

    python -m bd_master portfolio-readiness --db bd_master.sqlite3
    python -m bd_master portfolio-readiness --pipeline crypto_payments --db bd_master.sqlite3

The report includes per-pipeline counts of registered companies, companies with
all mandatory hard-gate claims present, companies missing hard-gate evidence,
companies missing commercial metrics, fresh evidence counts, stale evidence
excluded, stale metric exclusions, and the latest currently eligible
submission snapshot per company/pipeline.

This is an operational readiness view, not a new qualification run. It does
not persist decisions, create submissions, infer commercial metrics, or
promote unreviewed research candidates. A company with every hard gate
supported can still be unqualified because the required commercial metrics
are absent, stale, or below the opportunity threshold.

The report is intentionally read-only and can be used for operator reviews,
daily production reports, and pre-deployment acceptance checks.

## Scheduled private report

The `daily-discovery` GitHub Actions workflow runs the bounded autonomous
`run-cycle --persist` research process for both pipelines, runs
`evaluate-ready --fail-on-error` against stored reviewed evidence and metric
observations, then generates `data/portfolio-readiness.json`. The workflow now
fails closed before state restore or research unless the repository is private,
because lead reports, decision-maker research and workflow logs are sensitive.
After repository privacy is verified, reports are uploaded as GitHub Actions
artifacts with 30-day retention; neither is committed to Git history. Before each run, the
workflow restores the latest unexpired state artifact. If state is missing
after a previous run, the workflow fails rather than silently resetting the
database. The research cycle stores only unreviewed candidates and does not
create qualification decisions or send outreach.

Actions artifacts are transitional storage, not a durable production database.
Before sustained production use, configure durable encrypted storage, backup,
retention, and least-privilege access. The workflow is not active until it is
present on the repository's default branch and the required PR chain is
integrated.
