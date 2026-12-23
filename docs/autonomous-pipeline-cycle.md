# Autonomous pipeline cycle

The `run-cycle` command coordinates the implemented discovery and candidate-matching stages for both independent pipelines.

## Safe default

Run a non-persisting preview:

```bash
python -m bd_master run-cycle --db bd_master.sqlite3
```

Persist discovery signals and unreviewed candidate records explicitly:

```bash
python -m bd_master run-cycle --db bd_master.sqlite3 --persist --actor pipeline_automation --max-research-companies 10
```

Run one pipeline only:

```bash
python -m bd_master run-cycle --pipeline crypto_payments --db bd_master.sqlite3 --persist
```

The command returns a structured JSON report with per-pipeline discovery counts, identity-match candidate counts, activity-language convergence counts, bounded first-party homepage research counts, existing internal submissions, and source errors. A failure in one pipeline's RSS fetch is reported without suppressing the other pipeline's run.

## What it currently automates

1. Loads the explicit RSS/Atom feed allowlist.
2. Discovers and optionally persists source-attributed signals.
3. Compares newly discovered and previously stored unlinked signals against companies already registered in the database using exact official-domain or full multi-word company-name matching. In dry-run mode, newly discovered signals are matched in memory without being written to the database.
4. Creates unreviewed identity-match candidates, and activity-language convergence candidates where the text contains a supported activity phrase.
5. For unambiguous matches to already registered companies, fetches at most one official homepage per company using the existing HTTPS, public-IP, same-site redirect, 1 MB, and 12-second safeguards. It extracts HFT and/or business crypto-payment language into separate unreviewed candidate assessments.
6. Reports the latest existing internally qualified submissions.

## Deliberate stopping points

This is an integration milestone, not yet full autonomous prospect qualification.

- It does not discover or create new company records from article links.
- It fetches only the recorded official homepage for companies already in the database and matched unambiguously. It does not discover new official domains or crawl arbitrary pages. A per-cycle cap of 10 companies applies by default (configurable from 1 to 50).
- Identity matches and first-party activity assessments remain candidate-only and cannot satisfy qualification gates. Research assessments are stored only when `--persist` is supplied.
- It does not construct decision JSON from raw market/payment data. The qualification engine still requires complete, provenance-checked inputs from trusted adapters.
- It does not create new qualification decisions or promote a candidate into the internal submissions list.
- It never sends outreach, trades, or moves funds.

The JSON report makes these unimplemented stages explicit (`NOT_RUN...`) rather than silently treating candidate signals as verified leads.

## Production implications

`run-cycle` defaults to dry-run. Use `--persist` only when intentionally writing to the selected database. GitHub Actions schedules remain inactive until their workflows are merged into the repository's default branch. This command does not activate or deploy scheduled workflows.

The next integration milestones are new-company candidate discovery with first-party identity verification, automated selection of safe official research pages, evidence normalization into the decision-engine schema, and end-to-end acceptance tests proving that only fully verified prospects can become submissions.