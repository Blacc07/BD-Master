# Production owner handoff and evidence pack

## Current release-candidate integration — 31 December 2026

## Owner-approved enrichment cadence — 31 December 2026

The owner has explicitly approved a bounded two-hour Daily Discovery schedule. PR #131 implements this operating model:

- The encrypted SQLite database contains a persistent token/project enrichment basket.
- A scheduled run executes every two hours (UTC) and enriches no more than 20 pending projects.
- Projects remain pending until their enrichment report is successfully generated; enriched projects are not requeued when rediscovered.
- When the basket is empty, the next run refills it from configured discovery routes before claiming up to 20 projects.
- Other workflows remain manual. This schedule does not enable prospect outreach, trading, custody, payment execution or the reviewer API.
- Telegram bot token and destination ID are mandatory protected environment secrets; missing values fail preflight.

This owner-approved cadence supersedes older statements in this handoff that discovery must remain manual-only or that all schedules must remain disabled. The remaining production acceptance, backup, source-terms and owner-approval gates still apply.


PR [#118](https://github.com/Blacc07/BD-Master/pull/118) is merged into `main` as commit `c1596fe999a41a5c994524ea48071c7e4420e97a`.

- Exact PR head: `a12c8127e05ed2420aa0da7ccb03126b1c0abdb8`.
- Exact PR-head CI run [#52967032517](https://github.com/Blacc07/BD-Master/actions/runs/52967032517) passed **1,863 tests**, dependency audit, immutable GitHub Actions SHA pins, Terraform formatting/validation and GPG AES-256 encryption round-trip.
- Post-merge `main` CI run [#52967459144](https://github.com/Blacc07/BD-Master/actions/runs/52967459144) passed **1,863 tests** and the same security/infrastructure checks.
- Post-merge isolated restore drill [#52967459073](https://github.com/Blacc07/BD-Master/actions/runs/52967459073) passed, including wrong-key rejection and no publication of a failed restore target.
- PR #118 removed the active procurement/buyer-mandate discovery path and restored the intended workflow: discover projects, resolve company/asset identity, inspect observable market/product activity, assess measurable service-fit hypotheses, retain evidence and produce reviewable prospects.
- HFT, market making, CEX/DEX liquidity management and crypto-payment integration remain distinct opportunity types. Token and pool observations remain review-only until company attribution, relevant measurements and human review are established.
- The default discovery path remains zero-cost. Pump.fun's undocumented frontend feed is disabled; CoinGecko Demo is excluded; CoinMarketCap Basic and DEXTools Free are optional key-based adapters; GeckoTerminal remains excluded from the commercial default pending confirmation of applicable API-use terms.
- The live-smoke workflow remains manual-only. It must not create unrequested provider traffic on every main push.

**Release status remains NO-GO / NOT PRODUCTION READY.** Automated CI and the isolated synthetic restore drill are green, but they do not prove live-source behaviour, production-state bootstrap/persistence, independent offline backup, or real-prospect shadow-trial acceptance. The available GitHub connection cannot dispatch Actions workflows or inspect protected environment secret metadata. The owner must complete the manual gates below. Keep schedules, reviewer API, outreach, trading, custody and payment execution disabled.

## Release scope decision — zero-budget batch release

**Owner constraints:** $0/month operating budget; no dedicated hosting account/VPS; no Microsoft Entra tenant administrator. Do not block the initial batch release on acquiring these resources.

The first release is limited to a **manual, hostless batch application**:
- GitHub-hosted Actions runner for bounded discovery and qualification.
- SQLite working database.
- Existing GPG/AES-256 encrypted state persistence, using the already configured protected GitHub environment and three separate environment-only keys where owner-confirmed.
- Encrypted offline recovery copy on owner-controlled removable/offline storage; keep its recovery key separately.
- Manual review of internal reports; no public reviewer dashboard or remote reviewer API.
- No Entra dependency, no VPS, no always-on server, no scheduled automation, no paid data APIs, no AWS/S3 Object Lock, no outreach, no trading, no custody and no payment execution.

BD_REVIEW_API_ENABLED must remain false. Do not deploy the WSGI reviewer API or expose reviewer mutation endpoints. Entra and TLS-host requirements below apply only if a future hosted reviewer API is deliberately brought into scope; they are not first-release blockers for this hostless profile.

The owner's approval covers real-prospect public-source research, evidence verification, classification and internal shadow qualification. It does not authorize contacting prospects, sending messages, making commercial commitments, accessing private company systems, trading, custody or payment execution.

### Free backup and SQL decision

Do not introduce SQL solely as a backup. SQLite remains the operational database. A separate SQL service would require a separately administered instance, credentials, backup/restore ownership and often hosting; it is not the zero-budget default. Use encrypted offline copies for the independent recovery boundary. GitHub's encrypted state branch is operational persistence, not the sole disaster-recovery copy.

### Independent offline backup and fresh-target restore

After the first controlled production run has created `bd-master-state`, perform this on an owner-controlled computer with the repository checked out at the release `main` commit. Use an encrypted removable drive mounted at the destination path below. Keep the production-state key and the new offline-backup passphrase separate; never paste either into chat, commit them, or save them beside the backup.

```bash
set -euo pipefail
umask 077
work="$(mktemp -d)"
offline_dir="/media/OWNER/OFFLINE"
mountpoint -q "$offline_dir" || { echo "Offline drive is not mounted at $offline_dir" >&2; exit 1; }
backup="$offline_dir/BD-Master-$(date -u +%Y%m%dT%H%M%SZ).sqlite3.gpg"
trap 'rm -rf "$work"; unset BD_MASTER_PRODUCTION_STATE_KEY BD_MASTER_BACKUP_PASSPHRASE' EXIT

python -m pip install -e .
git fetch origin refs/heads/bd-master-state
git show FETCH_HEAD:bd_master.sqlite3.gpg > "$work/production-state.gpg"

read -rsp "Production state key: " BD_MASTER_PRODUCTION_STATE_KEY
printf '\n'
printf '%s' "$BD_MASTER_PRODUCTION_STATE_KEY" > "$work/state.key"
chmod 600 "$work/state.key"
gpg --batch --yes --pinentry-mode loopback \
  --passphrase-file "$work/state.key" \
  --decrypt --output "$work/source.sqlite3" "$work/production-state.gpg"
python scripts/verify_sqlite_state.py "$work/source.sqlite3"

read -rsp "New independent offline-backup passphrase (use a separate strong key): " BD_MASTER_BACKUP_PASSPHRASE
printf '\n'
export BD_MASTER_BACKUP_PASSPHRASE
python -m bd_master db-backup \
  --db "$work/source.sqlite3" \
  --destination "$backup" \
  --encrypt
python -m bd_master db-restore \
  --backup "$backup" \
  --destination "$work/restored.sqlite3"
python scripts/verify_sqlite_state.py "$work/restored.sqlite3"
sha256sum "$backup" > "$backup.sha256"
```

Replace `/media/OWNER/OFFLINE` with the actual mounted removable-drive directory. The script creates a fresh temporary plaintext workspace, verifies the downloaded state, creates a separately encrypted backup using a new passphrase, restores it to a fresh temporary target, verifies SQLite integrity, and records the encrypted backup hash. The temporary plaintext database and key file are removed on exit. Keep the offline passphrase in a separate offline password manager or sealed recovery record. A successful command run is evidence only when the backup file and checksum are present on the disconnected medium and the operator records the restore result.

### First-release acceptance sequence

1. PRs #88, #89 and #90 have been integrated into `main` as the current release-candidate head `496aae72eabb8d854bfeafedfea11fd61a88f468`; exact-main CI [#52843219470](https://github.com/Blacc07/BD-Master/actions/runs/52843219470) and isolated restore drill [#52843219475](https://github.com/Blacc07/BD-Master/actions/runs/52843219475) passed.
2. After this preflight workflow is merged, run `production-state-preflight` manually from `main`. It validates the three distinct protected environment secrets and, if the encrypted state branch exists, decrypts a temporary copy and verifies SQLite integrity without mutating production state. If the branch is absent, it reports first-run readiness but does not create the branch.
3. Run the manual public-source `live-smoke` workflow and inspect aggregate success/failure output; keep prospect details out of public logs.
4. Only after the preflight passes and the owner confirms the production environment is main-restricted, run manual `daily-discovery` once to initialize (if needed) and persist the encrypted database. Verify the resulting `bd-master-state` branch contains exactly one regular encrypted database file.
5. Complete two consecutive controlled state runs and the production-state restore/wrong-key drill.
5. Download an encrypted database backup, copy it to owner-controlled offline storage, keep the key separately, and restore into a fresh target. Record hashes and integrity checks; never overwrite the only copy.
6. Run the owner-approved four-type real-prospect shadow trial on an isolated database. Preserve evidence and explicitly classify negative controls; do not force positive cases or count raw token/news discoveries as company leads when public evidence does not support them.
7. Keep schedules, reviewer API, outreach, trading, custody and payments disabled. Owner reviews the release evidence and explicitly approves any later scope expansion.

The first release may be described as a controlled batch prospect-discovery and qualification tool only after these gates pass. It must not be described as hosted SaaS or as providing operational remote maker-checker reviewer authentication.

**Status: NO-GO / NOT PRODUCTION READY.** This document makes every external gate assignable. It does not claim that a tenant, cloud account, provider contract, production host, customer trial or independent approval exists.

Activity-based correction PR #118 is merged into `main` as `c1596fe999a41a5c994524ea48071c7e4420e97a`. Keep the reviewer API plus all outreach/trading/payment actions disabled until every applicable first-release gate below has evidence tied to the exact release SHA. The intended operating mode is a manual hostless batch workflow; do not add a daily cron or enable scheduled discovery until the owner explicitly approves a separately reviewed change after production acceptance.

## 1. Deferred: Entra tenant for a future hosted reviewer API

This is a future-scope checklist only. The zero-budget first release is a manual, hostless batch workflow; it does not require an Entra tenant or a remote reviewer API. Keep `BD_REVIEW_API_ENABLED=false`. If a hosted reviewer API is separately approved later, configure a dedicated single-tenant Entra API registration, exact API audience, allowlisted calling-client IDs, required app role, authentication-context ID backed by Conditional Access/MFA, and a separate temporary bootstrap app role assigned to two distinct administrators.

Canonical runtime variables used by the current code:
- `BD_REVIEW_ENTRA_TENANT_ID`
- `BD_REVIEW_ENTRA_AUDIENCE`
- `BD_REVIEW_ENTRA_ALLOWED_CLIENT_IDS`
- `BD_REVIEW_ENTRA_REQUIRED_AUTH_CONTEXT`
- `BD_REVIEW_ENTRA_REQUIRED_APP_ROLE`
- `BD_REVIEW_ENTRA_BOOTSTRAP_REQUIRED_APP_ROLE` (one-time bootstrap)
- `BD_MASTER_DB_PATH`
- `BD_REVIEW_API_ENABLED` (keep false until explicit release approval)

Evidence: redacted app registration/policy configuration; successful token tests for two distinct admins; negative tests for wrong tenant/audience/client, missing role/auth context, expired token, disabled user and self-approval. Never guess GUIDs or role values. The current bootstrap CLI uses no-echo interactive token prompts; do not export tokens into shell variables or pass them in command arguments. Do not send tokens/secrets to ChatGPT, issues or commits.

## 2. Deferred: hosted API host and deployment

This is not a first-release requirement. The initial product runs as a manual batch job on a GitHub-hosted runner and local SQLite workflow. Do not provision a VPS, DNS, TLS ingress or hosted reviewer service under the $0 policy. If a hosted reviewer API is separately approved later, supply an approved Linux/container host, DNS, TLS certificate, dedicated service identity, private persistent database path, secret manager, patch owner and on-call owner. Deploy the WSGI API behind TLS termination, loopback/private bind, request-size/rate limits and health monitoring. Restrict SQLite and host access to the service/operator identity. Run the existing production DB validator against a verified restored database; never initialize an empty live database.

Future hosted-API evidence: hardened host record, TLS scan, service permissions, restart/rollback test, health and alert test, log-redaction check, backup/restore test. These do not block the manual hostless first release. Keep `BD_REVIEW_API_ENABLED=false`.

## 3. Public data sources and optional provider owner

The initial operating mode is intended to remain zero-cost: no paid data provider is mandatory. The configured public RSS/Atom feeds and official company websites are the baseline. Before live discovery, the business owner must review the terms and permitted commercial use of each source, confirm feed availability and rate limits, and approve attribution, retention/deletion and privacy handling. A manual live-smoke run must validate the actual endpoints after the encrypted public-repository handling, protected environment and secret controls have been reviewed. If a commercial provider is added later, require an owner-supplied account and written entitlement for prospecting, storage and derived-data use; approve exact endpoints/fields, geography, attribution, retention/deletion, rate limits, SLA, DPA/privacy terms and credential rotation. No provider account or licence is assumed or fabricated.

Implementation acceptance: typed adapter isolated from qualification logic; read-only least-privilege credentials in a secret manager; bounded response size/pagination/timeouts/retries; schema and timestamp validation; source URL/provider/version/retrieval provenance; fixture and malformed/oversize/rate-limit tests; live read-only smoke test; proof that data cannot bypass pipeline separation, freshness, review or maker-checker controls.

## 4. GitHub protected state environment

**Public repository operation is supported; repository visibility is not a release blocker.** BD Master keeps its source public to preserve the available GitHub usage allowance. The daily-discovery workflow must never print prospect records or publish plaintext lead reports: it redirects run output away from Actions logs, encrypts the report bundle with AES-256 using the separate environment secret `BD_MASTER_REPORT_ENCRYPTION_KEY`, verifies the encrypted round-trip, removes plaintext report files, and uploads only the encrypted artifact. The `bd-master-state` branch contains only the encrypted SQLite database. Configure `production-state` under Settings → Environments, restrict it to `main`, and add `BD_MASTER_PRODUCTION_STATE_KEY`, `BD_MASTER_ANALYST_KEY` and `BD_MASTER_REPORT_ENCRYPTION_KEY` as environment-only secrets. In Settings → Actions → General, allow the repository `GITHUB_TOKEN` to have read/write workflow permissions; the workflow grants `contents: write` only to the daily-discovery job that persists encrypted state, while other workflows retain read-only permissions. Use three independently generated high-entropy values of at least 32 UTF-8 bytes for the state, report and analyst keys. The workflow preflight rejects missing, short, multiline or reused values. Never put any key in source, logs, artifacts or repository-level secrets. Public CI artifacts are downloadable by repository visitors, so ciphertext is still public and must remain strongly encrypted. See `docs/public-repository-security.md` for the report decryption procedure and verification controls. A historical check on 2026-12-27 found no `bd-master-state` branch. That observation is not current-state evidence. Verify the branch's current existence and ciphertext-only contents immediately before any restore or second-run test; do not infer bootstrap completion from this historical observation. After that successful bootstrap, run the manual `restore-drill` workflow; it verifies a separate temporary restore target, SQLite integrity and wrong-key rejection without changing production state. Do not activate the production schedule until all release gates pass; before activation, execute two consecutive successful state runs, complete separate-target restore, wrong-key rejection and application-level reconciliation, confirm the state branch contains ciphertext only, and obtain accountable-owner approval.

### Default-branch integration status — 31 Dec 2026

Activity-based correction PR #118 is merged to `main` as `c1596fe999a41a5c994524ea48071c7e4420e97a`. Exact-head PR CI and post-merge `main` CI both passed 1,863 tests plus dependency, workflow-pin, Terraform and GPG checks; the post-merge isolated restore drill also passed wrong-key rejection. Main protection requires the `pytest` check and remains active. The connected GitHub integration cannot inspect protected environment secret metadata or values; those remain owner-attested. The manual restore drill requires the encrypted state branch to exist first.

## 5. Optional future AWS audit sink

The local transactional audit outbox is required for the initial release. The separate cross-account S3 Object Lock COMPLIANCE delivery integration is optional future hardening, not a production prerequisite for the core prospecting engine. Do not provision AWS solely to satisfy this optional path.

If the business later elects to enable remote immutable delivery, follow `docs/audit-outbox-delivery.md`. That separate deployment requires an independently controlled AWS account, OIDC workload identity, versioned Object Lock bucket, customer-managed KMS key, retention policy approved by legal/compliance, cross-account bucket/KMS policies and a live delivery/restore drill. Until that optional configuration is completed, do not claim remote audit delivery is active.

## 6. Deferred reviewer-API mutation boundary

The hosted reviewer API is disabled for the first release. Legacy CLI mutation commands must remain fail-closed, and no untrusted route may expose direct repository mutations. If remote reviewer mutations are brought into scope later, use `docs/reviewer-mutation-inventory.md` to inspect every route, CLI command and repository mutation call site. Prove every untrusted path goes through the authenticated transaction boundary or fails closed. Static inventory alone is not closure.

Future hosted reviewer-API evidence: complete call-site inventory, negative tests for each legacy path, API route-to-service mapping, reviewer authorization tests, maker/checker and revocation tests, independent code review.

## 7. Exact-head CI recovery

The activity-based PR #118 exact head and post-merge `main` commit `c1596fe999a41a5c994524ea48071c7e4420e97a` both passed exact-head CI with 1,863 tests, dependency audit, immutable action pins, Terraform validation and GPG/AES-256 round-trip. The post-merge isolated restore drill also passed. Keep requiring successful exact-head push/PR checks for subsequent changes; do not treat queued or runner-allocation incidents as completed results.

## 8. Real-prospect shadow trial

Research status as of **31 December 2026**:

- The corrected activity-based build has passed its PR and post-merge automated CI, but the real-prospect shadow trial has **not yet been run** against the corrected build.
- Procurement-led prospect lists and buyer classifications from earlier work are legacy research only. They are not qualification inputs, release requirements or evidence of service fit.
- Use the activity-based trial in `docs/real-prospect-shadow-trial.md` on an isolated database.
- Validate four distinct opportunity types: HFT, market making, CEX/DEX liquidity management and crypto-payment integration.
- For HFT, require first-party company activity plus independent company-account and trading-activity corroboration.
- For market making and CEX/DEX liquidity management, preserve exact token/contract/pool/venue identity and corroborate any weakness with measured market-quality data; volume alone is insufficient.
- For crypto-payment integration, verify an operating payment/checkout platform and merchant/B2B context. Not observing crypto support in bounded pages is not proof of absence.
- Include realistic negative controls, source URLs, excerpts, observation times, metrics/methodology, company attribution, freshness and reviewer outcomes. Do not count raw token discoveries or news snippets as company leads.

The trial passes only when positive activity cases are classified correctly and negative controls are rejected without weakening evidence thresholds. No outreach, trading, custody or payment execution is permitted.

## 9. Independent security and operations sign-off

Security reviewer must assess the hostless batch threat model, code, public-repository artifact handling, protected environment boundaries, legacy mutation closure, backup/restore and adversarial HTTP tests; record findings, severity disposition and retest evidence. Entra policy, hosted API ingress and remote audit-sink review are deferred with the reviewer API and are not first-release gates. Operations owner must record the manual run operator, backup/recovery owner, retention decision and restore outcome; test rollback and recovery.

## 10. Final release record

Attach (never secrets): exact release SHA and successful push/PR run URLs; owner-attested protected-environment configuration; manual live read-only smoke result; provider commercial-use review for every enabled source; first and second controlled state-run evidence; separate-target and independent offline backup/restore results; activity-based four-type shadow-trial records; hostless operating and recovery ownership; independent security review and explicit accountable-owner approval. Entra, hosted ingress and remote reviewer API evidence is deferred unless that future scope is separately approved.

**Release rule:** every gate must be PASS with evidence tied to the exact release SHA and deployed configuration. UNKNOWN, NOT RUN, PARTIAL or missing owner approval means NO-GO. Do not activate the API, schedule discovery or initiate outreach to bypass missing evidence.

## GitHub default-branch protection — verified 28 Dec 2026

The active `Protect main` repository ruleset (ID `30732742`) targets the default branch and requires pull requests, zero approvals (documented single-maintainer exception), stale-review dismissal, the `pytest` status check, review-thread resolution, and blocks branch deletion and non-fast-forward updates. The `pytest` context was verified against the actual `tests` workflow job. GitHub reports `main.protected=true`; issue #68 was closed after verification. The ruleset's strict up-to-date status-check policy is currently disabled; enabling it is recommended additional hardening. The production-state environment remains a separate acceptance gate.


## 7. Hostless first-release operating profile (owner decision — 29 Dec 2026)

A dedicated VPS, container host, DNS name or Microsoft Entra tenant administrator is **not required** for the first batch-processing release. BD Master can be operated as an on-demand GitHub Actions workload without an always-on reviewer web API.

### Included in the hostless profile

- GitHub-hosted runners execute manually dispatched discovery and qualification jobs.
- SQLite is the run's working database; only authenticated, verified encrypted state is persisted between runs.
- Reports remain encrypted before any public-repository artifact publication; never print prospect-level report data to Actions logs.
- Production schedules remain disabled until two consecutive controlled runs, restore evidence, source terms review and owner acceptance are complete.
- `BD_REVIEW_API_ENABLED` remains false. Do not deploy or expose the WSGI reviewer API.
- Entra tenant/app registration and two-administrator bootstrap are deferred; they are required only if/when the hosted reviewer API is brought into service.
- The initial shadow trial is internal and read-only with respect to external parties: discovery, source verification, classification, qualification, evidence review and internal export only. No email, messaging, trading, payment or other external action is authorized by the trial.

### Review limitation

This hostless profile does not provide a multi-user browser dashboard or production remote reviewer API. A human must inspect the generated trial report and approve any future operational use. Do not claim maker-checker reviewer identity is operationally enforced for a hosted service while the API is disabled. Before enabling persisted human review mutations, implement and verify an alternative identity/authorization path or configure a managed identity provider and independently authorized reviewer.

### SQL and independent backup decision

Do not migrate the live operational database to SQL merely to obtain a backup. SQL Server/PostgreSQL can be a secondary recovery destination only when it is a separate, independently administered instance with separate credentials, encryption at rest, client-side encrypted backup payloads, retention and a tested restore. A SQL database on the same host/account/credential boundary is not an independent backup. The current product is SQLite-oriented; an operational PostgreSQL migration requires a separately scoped adapter/migration project and full regression/restore testing.

For the initial hostless release, retain SQLite and create an encrypted recovery copy outside the public repository/state branch (for example, an owner-controlled encrypted offline drive or an independently controlled private backup service). Verify restore to a fresh target. The GitHub encrypted state branch is persistence, not the sole disaster-recovery copy.

### Release scope and explicit exclusions

The hostless first release is a controlled prospect-discovery and qualification batch system, not an always-on SaaS/API service. It may be accepted only after its manual Actions workflows, environment secrets, ciphertext-only state, independent backup/restore, live-source smoke test, exact-head CI and real-prospect shadow trial pass. Entra and a hosted reviewer API are deferred scope, not silently waived controls. Any feature requiring live multi-user mutation, automated outreach, trading, custody or payments remains disabled.


## Historical integration notes — superseded by the current release status at the top of this document

The following dated notes are retained only for audit history. They are not current release status or current CI evidence.

### Integration update — 29 December 2026

PR #67 has been squash-merged to `main` as `9c2124cb8baa1ca0b3d9b97284de091a27f101d6`. This integration is not a production release. Main-branch CI run [#52459830014](https://github.com/Blacc07/BD-Master/actions/runs/52459830014) was still running when this handoff was updated. The connected GitHub integration cannot read Actions environment secret metadata; do not assume the three production-state secrets are configured merely because the owner previously reported completing configuration checks. Verify the environment and secret names in GitHub Settings, never share their values. Continue with live-source smoke, encrypted-state bootstrap and second run, isolated restore/wrong-key rejection, offline backup/fresh-target restore, and the real-prospect shadow trial. Status remains NO-GO until these gates pass. The commercial trial is PARTIAL / NOT PASSED.


### Post-integration correction — 29 December 2026

PR #67 is merged to `main`; the hardened workflows are no longer merely proposed. PR #73 updated the acceptance record and was merged as `2f2ed36ea9f04a19b02c742081ee10dd681d80d5`. The main CI run for that documentation commit is [#52460315211](https://github.com/Blacc07/BD-Master/actions/runs/52460315211), which passed: 1,335 tests, zero failures, immutable action pins, dependency audit with no known vulnerabilities, Terraform validation and GPG/AES-256 round-trip. The production-state branch bootstrap, second controlled state run, restore/wrong-key drill, owner-held offline backup/restore, live-source smoke and real-prospect shadow acceptance remain unproven. Status remains NO-GO until each applicable gate has retained evidence.
