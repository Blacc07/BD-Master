# BD Master zero-budget operating model

**Policy:** BD Master must remain buildable, testable and useful without paid hosting, paid SaaS subscriptions, premium data APIs or a paid database. Zero budget is a product constraint, not a temporary assumption.

## 1. Free/open-source baseline

| Capability | Default | Cost and operating boundary |
|---|---|---|
| Source control and review | GitHub public repository, pull requests, branch rules | Use the public repository to avoid private-repository quota pressure. Never commit credentials or prospect-sensitive plaintext. |
| CI and batch execution | GitHub Actions hosted runners | Daily Discovery is scheduled every two hours and can be manually dispatched; each run enriches at most 20 queued projects. Public-repository runner availability is subject to GitHub's current terms and fair-use controls. |
| Runtime | Python 3.11 and the standard library | Pin dependencies and keep the dependency set small. |
| Operational database | SQLite | Embedded, no database server subscription or separate hosting. |
| State encryption | GnuPG AES-256 | Encrypt before persistence. Keep keys outside source control and separate state/report/analyst keys. |
| Data integrity | SHA-256 report manifests and SQLite integrity checks | Integrity is not a substitute for authenticity or independent backups. |
| Dependency audit | pip-audit | Free/open-source vulnerability checks; results depend on published advisories and the dependency ecosystem. |
| Infrastructure validation | Terraform CLI | Local/CI validation is free; any actual cloud resources provisioned by Terraform may cost money and are not approved by this policy. |
| Source research | Official company websites, public filings, public RSS/Atom feeds, public announcements and public job pages | Respect robots, website terms, rate limits and privacy rules. Publicly visible does not automatically mean unrestricted bulk collection. |
| Exports | CSV, JSON and Markdown | Generate locally in the runner; encrypt prospect-bearing output before public artifact storage. |

## 2. Architecture without paid hosting

The first release is a **scheduled, hostless batch application**, not an always-on SaaS service.

1. Daily Discovery runs every two hours from the protected default branch; an authorized operator can also dispatch it manually.
2. A GitHub-hosted runner creates a temporary working environment.
3. The workflow validates distinct environment-scoped secrets before touching production state.
4. SQLite state is restored only from the encrypted state branch and validated before use.
5. If the persistent candidate basket is empty, discovery refills it. Each run claims and enriches up to 20 pending projects, leaving the rest for later two-hour runs.
6. Reports and database state are verified, encrypted and handled according to the public-repository security policy.
7. A human downloads and decrypts the report on a trusted local machine for review.

No web server, always-on VPS, DNS, paid database, Entra tenant or external hosting account is required for this limited first-release mode. The reviewer API remains disabled. Two-hour batch scheduling is not equivalent to a continuously running service or real-time monitoring.

## 3. Free backup and recovery

The encrypted GitHub state branch is operational persistence, not an independent disaster-recovery boundary. GitHub-hosted artifacts also have finite retention and are not an independent durable backup.

For a zero-budget independent backup, use an owner-controlled offline USB drive or other offline storage already available to the owner:

- Encrypt the backup locally before copying it.
- Keep the encryption key separately from the drive.
- Keep at least one additional copy if possible, stored separately.
- Verify a restore into a fresh temporary location.
- Record backup date, source commit/run, ciphertext hash, restore result and operator.
- Do not place the sole recovery key beside the only backup copy.

A free cloud storage account may be considered only if its current terms, storage cap, privacy and account recovery are acceptable. It must not be assumed to be independent merely because it is a different product. No SQL service is required. A self-hosted SQL server would itself require a machine, administration and recovery ownership; SQLite plus encrypted offline copies is simpler and cheaper.

## 4. Identity and reviewer limitations

Without a managed identity tenant or hosted application, do not expose the reviewer API or claim that remote maker-checker identity is operational. Keep production reviewer mutations disabled. Use protected GitHub branch review for code changes and an internal offline review of trial reports. If multi-user authenticated reviewer actions become necessary, evaluate a free/open-source identity option only after checking maintenance, security, account recovery and hosting requirements; do not deploy an internet-facing authentication service without a supported host.

## 5. Prospect data and free research

- Prioritize first-party evidence: official company websites, product documentation, public filings, market disclosures and employer-hosted technical or operating updates.
- Use free public market and discovery sources as research inputs, not as proof of company identity, beneficial ownership, market weakness or service need.
- Preserve source URL, exact excerpt, observed/retrieved time, source type, chain, contract, pool and venue identifiers where relevant.
- Distinguish operating-company activity from provider/competitor activity, internal capability building, partner programmes, token promotion and generic market commentary.
- For market making and CEX/DEX liquidity management, use measured spread, depth, slippage, pool liquidity and venue coverage where available. Volume alone is not proof of a liquidity weakness.
- For HFT, require explicit company activity and independent company-account/trading evidence; token or exchange activity alone is insufficient.
- For crypto-payment integration, require an operating payment/checkout platform and merchant or B2B context. A bounded page review that does not observe crypto support is not proof that the capability is absent.
- Do not require a company to publish procurement intent, an RFP, a tender, vendor selection or a request for an external provider. Do not manufacture such evidence.
- Do not scrape behind logins, bypass access controls, harvest private personal details or send unsolicited outreach automatically.

A service-fit hypothesis must remain distinct from observed facts. Keep unreviewed findings non-qualifying until the required company identity, source provenance, market measurements and human review are established.
 
## 6. Cost guardrails

Before adding a service, library, action or API, answer:

1. Is there a maintained free/open-source option already available?
2. Does the option require a credit card, paid plan, trial conversion or paid quota?
3. What data leaves the repository/runner, and under whose terms?
4. What happens when the free quota is exhausted?
5. Can BD Master continue safely without it?
6. Is the service actually necessary for the current release scope?

Do not introduce a dependency on a credit-card trial, paid search API, paid enrichment service, paid email provider, paid cloud resource or paid monitoring platform without explicit owner approval. If a free tier is used, document the cap and graceful-degradation behaviour. Do not describe a limited free tier as free forever.

## 7. Explicitly deferred, not silently waived

The following are outside the zero-budget first-release scope: always-on web hosting, remote reviewer dashboard, Entra integration, paid data enrichment, automated outreach, live trading, custody, payment execution and cloud infrastructure that incurs charges. These features must remain disabled until an approved, funded and properly secured deployment path exists.

## 8. Current verified build evidence

The exact PR #67 head before this policy document, 406d942c9b35665940357564612e8edcd1379e3d, passed pull-request CI run #52447758046: 1,333 tests passed, zero failed; pip-audit reported no known vulnerabilities; Terraform validation and the GPG AES-256 round-trip passed. The new policy document itself still requires exact-head CI before it can be treated as part of a verified build.
