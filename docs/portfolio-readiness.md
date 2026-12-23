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

The private `daily-discovery` GitHub Actions workflow runs the bounded
autonomous `run-cycle --persist` research process for both pipelines, runs
`evaluate-ready` against stored reviewed evidence and metric observations,
then generates `data/portfolio-readiness.json` and commits the report alongside
the SQLite database. The research cycle stores only unreviewed candidates and
does not create qualification decisions or send outreach. This happens only
when that workflow is
present on the repository's default branch and the schedule is active. Until
the required PR chain is merged, no scheduled report is running.
