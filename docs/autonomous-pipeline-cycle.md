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

Preview qualification using only evidence and commercial metrics that have already been explicitly reviewed and stored:

```bash
python -m bd_master run-cycle --db bd_master.sqlite3 --evaluate-reviewed
```

Persist those reviewed-evidence decisions and any resulting internal submissions only when both flags are supplied:

```bash
python -m bd_master run-cycle --db bd_master.sqlite3 --persist --evaluate-reviewed
```

For the authenticated no-human-review mode, provision `BD_MASTER_ANALYST_KEY` through the secret manager and run:

```bash
python -m bd_master run-cycle --db bd_master.sqlite3 --autonomous
```

`--autonomous` implies persistence and qualification, adds the free DuckDuckGo HTML/Lite prospect-search adapter for each selected pipeline (up to six bounded queries per pipeline), requires the authenticated analyst credential, and prints only the latest qualified leads. Web results enter the ordinary identity-matching and first-party research flow; they are not qualified directly. Each lead includes evidence-backed business opportunity themes and source references. Intermediate candidates, rejected assessments, and audit details remain internal; they are not included in the lead feed. The `submissions` command provides the same qualified-only list without running a new cycle. Use `--qualified-only` with other cycle modes when you want the same output filtering without enabling autonomous persistence.

The command returns a structured JSON report with per-pipeline discovery counts, identity-match candidate counts, activity-language convergence counts, bounded first-party homepage research counts, separate HFT and crypto-payment external-corroboration stage statuses/counts, optional reviewed-evidence qualification previews/decisions, existing internal submissions, and source errors. A failure in one pipeline's RSS fetch or external article inspection is reported without suppressing the other pipeline's run.

## What it currently automates

1. Loads the explicit RSS/Atom feed allowlist. In `--autonomous` mode it also runs the free DuckDuckGo HTML/Lite search adapter for up to six service-specific queries per selected pipeline; no paid search fallback is configured.
2. Discovers and persists source-attributed RSS and web-search signals in autonomous mode. Search snippets and result URLs are discovery leads only, not qualification evidence.
3. Compares newly discovered and previously stored unlinked signals against companies already registered in the database using exact official-domain or full multi-word company-name matching. In dry-run mode, newly discovered signals are matched in memory without being written to the database.
4. Creates unreviewed identity-match candidates, and activity-language convergence candidates where the text contains a supported activity phrase.
5. For unambiguous matches to already registered companies, fetches at most one official homepage per company using the existing HTTPS, public-IP, same-site redirect, 1 MB, and 12-second safeguards. It extracts HFT and/or business crypto-payment language into separate unreviewed candidate assessments.
6. For HFT and crypto-payment identity matches, inspects a bounded number of already-linked external articles. The HFT path checks exact company attribution, explicit market-making/HFT wording, article freshness, publisher relationships and exact duplicate content; both pipelines' article candidates remain unreviewed and non-qualifying. Per-article errors are isolated and reported.
7. Discovers explicit unregistered domains mentioned in stored article text and safely fetches a bounded number of candidate homepages. These are research observations, not registered companies.
8. Extracts same-domain Schema.org Organization JSON-LD as identity candidates. A fresh candidate can be registered automatically by the authenticated service analyst; the company shell is initialized as `REVIEW_REQUIRED`, and the original discovery signal is linked atomically. The signed identity decision is retained in the audit log. Registration creates a research target only, never qualification evidence. The bounded homepage observation is then passed through the first-party verifier in the same cycle; only exact-identity, explicit claims can be promoted into evidence.
9. Places analyst-approved company opportunities in `REVIEW_REQUIRED` into a pipeline-specific first-party research queue. The next cycle researches these companies even if no new RSS article mentions them; a completed pipeline assessment removes that opportunity from the initial-research queue. HFT and crypto-payment queues remain independent.
10. Skips successful homepage observations younger than seven days to avoid repeatedly fetching the same candidate domain; the standalone research command supports a bounded refresh interval and `--force-refresh` override.
11. Evaluates companies using only approved pipeline-scoped evidence and current commercial metrics. Verified first-party evidence is promoted by the signed automated analyst; deterministic commercial metrics are derived from explicit claims and missing dimensions remain missing. `--evaluate-reviewed` previews decisions without writing them; `--persist --evaluate-reviewed` stores signed immutable decisions and exposes eligible leads as internal submissions.
12. Reports the latest internally qualified submissions.

## Configurable service catalogue and opportunity matching

The qualified-lead feed now includes `service_recommendations`, generated from `config/services.toml`. Each catalogue entry defines:

- the target qualification pipeline;
- required evidence claims and optional supporting claims;
- minimum values for relevant, evidence-backed metric dimensions;
- a service name and plain-language description;
- a value proposition, a business need to validate, and a recommended discovery-call CTA.

A recommendation is emitted only when the underlying decision is already submission-eligible, every required claim is present in that decision's evidence snapshot, every configured metric floor is met, and the required claims are represented across at least two distinct publisher groups. Publisher grouping uses the qualification engine's conservative domain grouping, so subdomains and common shared-hosting suffixes do not inflate independence. This is a separate service-level gate; it does not convert unreviewed articles into evidence or claim that a publisher is independent merely because its hostname differs. The result includes the matched claims, metric values and thresholds, source URLs, excerpts, independent publisher groups, and an explanation. It also includes a pitch brief with the configured value proposition, a clearly labelled hypothesis to validate (not a claimed customer pain point), an evidence-linked opening reference, and a suggested CTA. In ordinary preview/persist modes, discovered people remain isolated candidates. In `--autonomous` mode, the authenticated software analyst applies a deterministic contact policy: the record must be an exact schema.org Person with name and job title from the recorded official HTTPS domain, fetched within the last 30 days, and the published title must match the configured senior executive/commercial role allowlist. The decision is HMAC-signed, recorded under the `bd-master-automated-analyst` service principal, and audited. Non-matching candidates are automatically rejected. Approved public contacts are attached to qualified lead pitch briefs with their source URL; the title is not treated as proof of purchasing authority. Contact discovery never changes a company's qualification score or evidence status. The brief remains explicit when no suitable public contact is found. No outreach is sent. Unqualified prospects receive no service recommendations.

The authoritative commercial catalogue contains exactly four confirmed offerings: HFT Liquidity Partnerships, Stablecoin Integration, Merchant Growth, and Settlement Expansion. HFT prospects can match only the liquidity-partnership service. Crypto-payment prospects can match one or more of the three payment services, but only when each service's own required first-party claims and metric floors are met. HFT Venue Expansion and HFT Institutional Growth are not active offerings and cannot be recommended. Invalid pipeline names, unsupported evidence claims, unknown metrics, invalid thresholds, and duplicate service IDs fail catalogue loading rather than silently producing recommendations.

## Automated analyst evidence promotion

When a recorded company's official HTTPS page passes the deterministic first-party identity and claim checks, a persisted cycle can now promote those exact claims into pipeline-scoped evidence automatically. The promotion is attributed to the authenticated `bd-master-automated-analyst` service principal, and its HMAC-signed decision, evidence IDs, and audit event are stored together. The service credential is required; without it, promotion fails closed.

This stage verifies source attribution and explicit wording. It does not establish the truth of a company's marketing claims, invent commercial metrics, or qualify the company by itself. The qualification engine still applies freshness, source-independence, hard-gate, confidence, and opportunity-score requirements.

## Deliberate stopping points

This is an autonomous lead-discovery and evidence-based qualification workflow, with explicit high-risk evidence gates that remain reviewable.

- It automatically registers a company research target when a fresh, same-domain Schema.org Organization candidate passes strict checks and the signed automated analyst authorizes the identity decision. This does not create qualification evidence or a qualified lead. The legacy manual identity-review command remains available for exceptional investigation, but it is not a required stage in the automated cycle.
- It does not recursively crawl arbitrary websites. For registered companies, it fetches the recorded official homepage after an unambiguous match. For newly queued companies, the one-page homepage link index can select up to three same-site HTTPS leadership/team/founder pages for decision-maker extraction, while market-activity or payment-infrastructure research remains capped at one page per category. These pages are selected only from homepage links, fetched under the same public-IP, same-site redirect, 1 MB and 12-second safeguards, and never become qualification evidence merely because they were fetched. Per-cycle company caps apply (10 by default, configurable from 1 to 50).
- Identity matches and raw activity assessments remain candidate-only. A separate verified first-party assessment can now be automatically promoted into evidence by the signed service analyst when `--persist` is supplied; raw observations themselves never satisfy qualification gates.
- It does not construct decision JSON from raw market/payment data. The qualification engine still requires complete, provenance-checked inputs from trusted adapters.
- It never promotes discovery signals, identity matches, or unreviewed raw candidates into qualification evidence. The autonomous qualification stage reads only admitted pipeline-scoped evidence (including signed automated first-party promotions) and commercial metrics accepted by the scoring adapter. In `--autonomous` mode, evaluation and signed decision persistence are enabled automatically. High-risk external claims—especially HFT exchange-account control and verified company trading activity—still require explicit independent attribution review; this is a targeted evidence-integrity gate, not a blanket manual qualification step.
- It never sends outreach, trades, or moves funds.

### Autonomous token-project bridge

In the same mode, the cycle first runs the configured free public token adapters (DEX Screener, GeckoTerminal, Pump.fun, and optional authenticated free-tier CoinMarketCap/DEXTools when keys are present), persists deduplicated candidates, then performs the bounded research/linking described below. CoinGecko Demo remains excluded because its free tier lacks commercial rights. Source failures are reported independently; no paid fallback is used.

When `--autonomous` is enabled, the cycle also processes up to 10 persisted token-discovery candidates per cycle that have an official project URL. It performs bounded first-party homepage research using the existing SSRF-resistant fetcher, extracts same-domain Schema.org organization identity candidates and literal service-interest phrases, and refreshes observations no more than once per seven days. The authenticated analyst may research an otherwise UNREVIEWED token candidate; this does not change its review state.

A token candidate is linked automatically to a registered company only when the normalized HTTPS hostname exactly matches one and only one registered company website. The link is immutable and attributed to the automated analyst. Ambiguous and unmatched candidates remain research-only. This is not proof that a token, project, or legal entity is the same operating business. Token market observations, JSON-LD identity assertions, and service phrases remain `qualification_usable=0`; they do not create evidence, metrics, or decisions. The ordinary company pipeline must independently satisfy all evidence and qualification gates. This bridge does not create new companies and does not send outreach.

The JSON report includes web-search query/signal counts and per-query source status, and records whether qualification used admitted evidence only, whether decisions were persisted, and any per-company evaluation errors. Web-search failures are isolated and reported without suppressing RSS discovery or the other pipeline.

## End-to-end acceptance coverage

The test suite runs the reviewed-evidence qualification stage against a real temporary SQLite database for both pipelines in the same cycle. It verifies that HFT evidence cannot satisfy crypto-payment checks (and vice versa), incomplete reviewed evidence produces non-submission decisions, both decision snapshots are persisted only in explicit persist mode, and the internal submission list remains empty. This is a deterministic safety regression test; it is not a substitute for a live-prospect shadow-mode trial.

## Production implications

`run-cycle` defaults to dry-run. Use `--persist` only when intentionally writing to the selected database. GitHub Actions schedules remain inactive until their workflows are merged into the repository's default branch. This command does not activate or deploy scheduled workflows.

The multi-page first-party decision-maker discovery pass now selects up to three official leadership/team/founder pages per queued company. Remaining integration milestones are automated promotion of rigorously attributed independent corroboration, durable state restore testing, live source smoke tests, and real-prospect end-to-end acceptance tests proving that only fully verified prospects can become submissions. Service matching is constrained to the four confirmed commercial offerings above; a qualified lead without a service-specific evidence and metric match receives no pitch recommendation.

## Database integrity and backups

Use the database maintenance commands before production rollout and after restoring a copy:

- `bd-master db-check --db bd_master.sqlite3` runs SQLite `integrity_check` and `foreign_key_check` in read-only mode. A healthy result reports `HEALTHY`; an integrity or foreign-key violation exits with an error.
- `bd-master db-backup --db bd_master.sqlite3 --destination backups/bd_master-YYYYMMDD.sqlite3` uses SQLite's online backup API to capture a transactionally consistent snapshot while the source database is in use. The temporary backup is integrity-checked before it atomically replaces the destination.
- To validate a backup, run `bd-master db-check --db backups/bd_master-YYYYMMDD.sqlite3`. A restore drill should copy the backup to a separate path, open it with BD-Master, and verify expected company, evidence, decision, submission, and audit counts before any production cutover.

These commands do not schedule backups, encrypt backup files, upload them off-host, or prove that a production restore procedure is operational. Production deployment still needs protected backup storage, retention, encryption/access controls, scheduled backup execution, monitoring, and periodic restore drills.


### Encrypted backup

For a protected backup artifact, install GnuPG and provide the encryption passphrase through the process environment (never a command-line argument or committed file):

```bash
export BD_MASTER_BACKUP_PASSPHRASE='retrieve-this-from-your-secret-manager'
bd-master db-backup --db bd_master.sqlite3 --destination backups/bd-master.sqlite3.gpg --encrypt
unset BD_MASTER_BACKUP_PASSPHRASE
```

The encrypted path uses GPG symmetric AES-256. Before publishing the artifact, BD-Master decrypts it into a private temporary directory and runs SQLite integrity and foreign-key checks. The plaintext working copy is removed when the operation exits; the final encrypted file is created with restrictive permissions and atomically replaces the destination. Do not place the passphrase in shell history, workflow YAML, logs, source control, or a process argument. For unattended deployments, inject it from a dedicated secret manager and restrict backup-directory access.

A successful local encryption/verification round-trip does not replace an independent restore drill or off-host retention policy. The CI GPG passphrase is synthetic and used only for a smoke test.


### Verified encrypted restore

To restore an encrypted backup into a new database file, inject the same secret through the environment and run:

```bash
export BD_MASTER_BACKUP_PASSPHRASE='retrieve-this-from-your-secret-manager'
bd-master db-restore --backup backups/bd-master.sqlite3.gpg --destination restore/bd-master.sqlite3
unset BD_MASTER_BACKUP_PASSPHRASE
```

The command decrypts into a private temporary directory, verifies SQLite integrity and foreign-key relationships, then atomically publishes the restored file. It refuses to overwrite an existing destination by default. Use `--overwrite` only after confirming the destination is not the live database and that replacement is intended. After restore, run `bd-master db-check --db restore/bd-master.sqlite3` and perform application-level count/reconciliation checks before cutover. A restore should be rehearsed against a separate destination; never test recovery by overwriting the active database.


### Encrypted backup retention

Preview retention before deleting anything:

```bash
bd-master db-backup-prune --directory backups --prefix bd-master- --suffix .sqlite3.gpg --retain-days 30 --keep-latest 7
```

The default is preview-only. It considers only regular, non-symlink files whose names match the exact prefix and suffix; it preserves at least the newest configured number of matching backups even when those files are older than the age threshold. Apply the deletion plan only after reviewing its JSON output:

```bash
bd-master db-backup-prune --directory backups --prefix bd-master- --suffix .sqlite3.gpg --retain-days 30 --keep-latest 7 --apply
```

Retention is a local filesystem operation, not an off-site backup policy. Production must keep an independently protected copy and should not run retention against the only backup location. The command is intentionally not wired into a scheduled workflow until deployment storage, secret injection, monitoring and recovery drills have been accepted.


### Verified off-site S3 backup copy

The off-site upload command accepts only an existing GPG-encrypted `.gpg` backup. Configure AWS access through the standard AWS CLI credential chain (prefer a short-lived workload role or instance/task role with least-privilege access to one dedicated backup prefix). Do not put access keys in command arguments, source control, or workflow files.

Upload with server-side encryption (SSE-S3 by default):

```bash
bd-master db-backup-upload \
  --backup backups/bd-master-20261224.sqlite3.gpg \
  --destination s3://YOUR_PRIVATE_BACKUP_BUCKET/bd-master/prod/bd-master-20261224.sqlite3.gpg
```

Where the deployment has an approved KMS key, request SSE-KMS:

```bash
bd-master db-backup-upload \
  --backup backups/bd-master-20261224.sqlite3.gpg \
  --destination s3://YOUR_PRIVATE_BACKUP_BUCKET/bd-master/prod/bd-master-20261224.sqlite3.gpg \
  --kms-key-id YOUR_KMS_KEY_ARN
```

After upload, BD-Master calls `head-object` and checks remote content length, a SHA-256 digest stored as object metadata, and the expected server-side encryption mode. The command does not delete the local copy or any remote object. A failed or mismatched verification is an error, not a successful backup.

This implementation uses the AWS CLI and S3 API; it has not been connected to a real bucket in this project. Before production use, provision a private bucket with public access blocked, versioning, lifecycle/retention policy, encryption policy, audit logging, least-privilege write/read roles, and a separate recovery role. Test a real upload and download/restore using deployment credentials. Keep GPG passphrase recovery separate from AWS access and document key rotation and break-glass recovery. No bucket name, account, credentials, or storage policy is assumed here.


To recover a verified off-site object into a new local encrypted file:

```bash
bd-master db-backup-download \
  --source s3://YOUR_PRIVATE_BACKUP_BUCKET/bd-master/prod/bd-master-20261224.sqlite3.gpg \
  --destination recovery/bd-master-20261224.sqlite3.gpg
```

The downloader reads the remote object metadata, downloads to a same-directory temporary file, verifies the exact byte count and SHA-256 digest, then atomically publishes the local `.gpg` file with restrictive permissions. It refuses to overwrite an existing local file unless `--overwrite` is explicitly supplied. After download, use `db-restore` to decrypt and validate into a separate SQLite destination, then perform application-level reconciliation before any cutover.

A remote SHA-256 value stored in object metadata is an integrity cross-check, not a cryptographic signature against a malicious storage administrator. The GPG authenticated encryption check performed by `db-restore` remains required. The S3 download and restore path has unit coverage only; it still needs a real-bucket disaster-recovery drill.


Recovery download publication also protects against filesystem races: without `--overwrite`, the verified temporary file is published using an atomic no-replace operation, so a file created concurrently is never silently overwritten. Symbolic-link destinations are rejected rather than followed. With explicit `--overwrite`, the verified file is atomically replaced only after integrity checks complete.


### Persisted first-party verification audit

When `run-cycle --persist` researches a registered company, the deterministic
first-party verifier records the assessment in
`first_party_verification_assessments`. It records the pipeline, exact HTTPS
source URL, retrieval timestamp, source/identity result, attributed claim
excerpts, and an audit event. Writes are idempotent for the same company,
pipeline, source URL, and retrieval timestamp.

These are explicitly **UNREVIEWED, qualification_usable=0** records. The
verifier checks recorded-domain attribution, exact company-name presence,
freshness, and bounded explicit pipeline wording; it does not establish that a
company's claims are true, does not calculate commercial metrics, and does not
satisfy qualification hard gates. The qualification adapter continues to read
only the separate reviewed-evidence and reviewed-metric tables.

Inspect the audit trail for one company:

```bash
python -m bd_master first-party-verifications COMPANY_ID \
  --pipeline market_making_hft --db bd_master.sqlite3
```

Omit `--pipeline` to inspect both pipeline assessments. A dry-run cycle does
not write these records.


### Automated external-corroboration triage

External HFT and crypto-payment article candidates now receive deterministic, fail-closed triage during a pipeline cycle. Explicit stale HFT material, missing explicit activity claims, known non-independent HFT sources, and exact/repeated payment article content are marked `AUTO_REJECT`. Candidates without a demonstrated failure are marked `QUARANTINE` because a different hostname or absence of an exact duplicate does not establish publisher ownership or editorial independence.

Triage is a non-qualifying assessment only: it does not change candidate review state, create evidence, create commercial metrics, or promote a candidate into qualification. Both outcomes remain `UNREVIEWED` and `qualification_usable=false`. The cycle response exposes per-candidate reason codes and aggregate auto-rejected/quarantined counts. Automated approval is intentionally not implemented until a verifiable publisher ownership/editorial-control registry and defensible claim-attribution policy exist.



### Curated publisher ownership/editorial-control registry

The external-corroboration stage now loads a versioned TOML publisher registry
from `config/publisher_registry.toml`. It is intentionally empty until
publisher ownership and editorial-control relationships have been researched
and recorded with HTTPS evidence URLs and a timezone-aware verification
timestamp. Verified entries require distinct identifiers for publisher group,
legal owner, and editorial control. Duplicate domains, malformed domains,
unsupported versions, incomplete verified entries, and non-HTTPS evidence
fail registry loading.

A registry match annotates triage output with the recorded publisher group,
legal owner, editorial-control identifier, evidence URLs, and verification
timestamp. An unknown domain remains unknown; subdomains are not inferred as
owned by a parent domain. The registry is attribution metadata only: even a
verified entry does not prove that a particular article's claims are accurate,
does not establish independence from another publisher without comparing
verified editorial-control records, and never changes QUARANTINE to approval.
No registry entries are pre-populated from assumptions. Missing registry
configuration falls back to an empty registry, preserving fail-closed behavior.



### Publisher relationship comparison

The publisher registry can now compare two explicitly verified publisher
records. It reports shared publisher-group identifiers, legal-owner
identifiers, editorial-control identifiers, and documented syndication-network
identifiers. Declared syndication groups require their own HTTPS evidence URLs.
The comparison includes the relevant registry evidence and verification
timestamps.

Unknown or unverified publishers return `UNVERIFIED_PUBLISHER`. If two
verified entries have no shared relationship recorded, the result is
`NO_SHARED_RELATIONSHIP_RECORDED_INDEPENDENCE_UNPROVEN`: different identifiers
are not proof of independent ownership, editorial decision-making, or
reporting. These comparisons are attached to triage only when a candidate
explicitly supplies related publisher domains. They never approve an article,
change a QUARANTINE decision, create qualification evidence or metrics, or
mark publisher independence as verified.


### Article-level reuse and near-duplicate comparison

HFT and crypto-payment article candidates now retain SHA-256 hashes of five-token
text shingles when the extracted body is long enough for comparison. The
deterministic Jaccard comparison flags a candidate as `HIGH_TEXT_SIMILARITY`
when overlap reaches the configured 0.82 threshold. Bodies shorter than the
minimum token count are reported as `INSUFFICIENT_CONTENT`; a missing match is
reported as `NO_HIGH_SIMILARITY_FOUND`, not as proof of originality.

Only shingle hashes are stored for this comparison; the similarity result also
records the method and best score. Similarity is descriptive, non-qualifying
metadata. It does not establish syndication, common ownership, editorial
control, publisher independence, or factual accuracy. It cannot approve or
reject a corroboration candidate, create evidence or metrics, or affect
qualification. Exact duplicate detection remains a separate signal.


### Cross-publisher corroboration graph

The research cycle now emits an `external_corroboration_graph` containing one
node per inspected external article and explicit pairwise edges for same
publisher domains, exact content fingerprints, high text similarity, and
registry-recorded shared publisher relationships. Nodes and edges retain
source URLs/domains and relationship labels; publisher registry evidence URLs
are attached to registry-derived edges.

The graph is descriptive and non-qualifying. It never infers independence from
different domains, and it never treats content similarity as proof of
syndication or common ownership. Every edge explicitly remains ineligible for
qualification and cannot approve corroboration. Articles associated with different known company IDs are never compared. Graph node/edge totals are
reported with the cycle totals.
