# Autonomous pipeline cycle

The `run-cycle` command coordinates the implemented discovery and candidate-matching stages for both independent pipelines.

## Safe default

Run a non-persisting preview:

```bash
python -m bd_master run-cycle --db bd_master.sqlite3
```

Persist discovery signals and unreviewed candidate records explicitly:

```bash
python -m bd_master run-cycle --db bd_master.sqlite3 --persist --actor pipeline_automation
```

Run one pipeline only:

```bash
python -m bd_master run-cycle --pipeline crypto_payments --db bd_master.sqlite3 --persist
```

The command returns a structured JSON report with per-pipeline discovery counts, identity-match candidate counts, activity-language convergence counts, existing internal submissions, and source errors. A failure in one pipeline's RSS fetch is reported without suppressing the other pipeline's run.

## What it currently automates

1. Loads the explicit RSS/Atom feed allowlist.
2. Discovers and optionally persists source-attributed signals.
3. Compares unlinked signals against companies already registered in the database using exact official-domain or full multi-word company-name matching.
4. Creates unreviewed identity-match candidates, and activity-language convergence candidates where the text contains a supported activity phrase.
5. Reports the latest existing internally qualified submissions.

## Deliberate stopping points

This is an integration milestone, not yet full autonomous prospect qualification.

- It does not discover or create new company records from article links.
- It does not automatically fetch arbitrary first-party pages. The current safe fetcher requires an explicitly supplied URL on a company's recorded official domain.
- Identity and activity matches remain candidate-only and cannot satisfy qualification gates.
- It does not construct decision JSON from raw market/payment data. The qualification engine still requires complete, provenance-checked inputs from trusted adapters.
- It does not create new qualification decisions or promote a candidate into the internal submissions list.
- It never sends outreach, trades, or moves funds.

The JSON report makes these unimplemented stages explicit (`NOT_RUN...`) rather than silently treating candidate signals as verified leads.

## Production implications

`run-cycle` defaults to dry-run. Use `--persist` only when intentionally writing to the selected database. GitHub Actions schedules remain inactive until their workflows are merged into the repository's default branch. This command does not activate or deploy scheduled workflows.

The next integration milestones are new-company candidate discovery with first-party identity verification, automated selection of safe official research pages, evidence normalization into the decision-engine schema, and end-to-end acceptance tests proving that only fully verified prospects can become submissions.