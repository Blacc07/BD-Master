# Public token and pool discovery

BD Master includes free, read-only adapters for public market-discovery data:

- **DEX Screener:** latest token profiles, latest/top boosted tokens and pair search.
  Reference: https://docs.dexscreener.com/api/reference
- **GeckoTerminal API V2:** newly indexed pools across supported networks.
  Reference: https://api.geckoterminal.com/docs/index.html

## Run

Print a research batch without database writes:

```bash
python -m bd_master token-discovery
python -m bd_master token-discovery --query "market maker" --query "new token listing"
python -m bd_master token-discovery --gecko-pages 2 --output exports/token-discovery.json
```

Persist discoveries in the separate review-only SQLite queue:

```bash
python -m bd_master token-discovery --persist --db bd_master.sqlite3
python -m bd_master token-candidates --db bd_master.sqlite3 --limit 100
python -m bd_master token-candidates set-state 12 IN_REVIEW --actor analyst --notes "Verify official project identity"
python -m bd_master token-candidates set-state 12 DISMISSED --actor analyst --notes "No attributable operating company found"
python -m bd_master token-candidates link-company 12 COMPANY_UUID --actor your-github-login --notes "Official project domain independently checked"
python -m bd_master token-candidates research 12 --persist
python -m bd_master token-candidates observations --limit 100
```

The persistent queue is deduplicated by chain and token address. Repeat runs
update last-observed time, merge signal types and source provenance, and retain
market observations. The queue does not create company rows or discovery
signals, does not create evidence, and does not qualify or submit prospects.
Candidate status starts as `UNREVIEWED`; operators may move it to `IN_REVIEW` or `DISMISSED`. Every actual state change is appended to a review-event history with actor, timestamp and optional notes. Review status never changes `qualification_usable=0`.

A token can be linked to an **already registered** company only while `IN_REVIEW`, after the project URL and company website pass an exact HTTPS hostname match. The link command requires an authenticated GitHub CLI session (`gh auth login`); a supplied actor label must match the authenticated account. Links are immutable and audited. The workflow never creates a company or opportunity and never adds qualification evidence. A domain match is attribution evidence for further human research, not proof that the company controls the token or operates the token project.

First-party project research is available only for `IN_REVIEW` token candidates with an HTTPS project URL. It uses the bounded SSRF-resistant first-party fetcher (public-IP pinning, same-site redirects, size/time limits), extracts same-domain Schema.org organization assertions, and records literal phrase matches for HFT/market-making, CEX/DEX liquidity and crypto-payment topics. These are **unreviewed observations**, not independently verified identity, buyer intent, qualification evidence or a score. Research can be refreshed and is stored separately from companies and qualification evidence. Commercial-language analysis separates `EXPLICIT_DEMAND_LANGUAGE` (e.g. seeking/looking for a market-making or liquidity partner), `PARTNERSHIP_OR_INTEGRATION_LANGUAGE`, and `CAPABILITY_OR_TOPIC_ONLY`. Negated statements and hiring language are explicitly marked as non-buying signals. A phrase match is only a prioritization hint: it may be stale, hypothetical, quoted, or unrelated to procurement. No numeric lead score is produced, and every extracted item remains `qualification_usable=false`. `set-state` and `link-company` both require an authenticated GitHub CLI reviewer; actor text alone is not accepted.

## Meaning and safeguards

A token, pool, boost or DEX pair is a **research lead**, not proof of a legal
company, company ownership, HFT/market-making activity, payment infrastructure,
buying intent or ability to pay. Boosts may reflect paid promotion. Venue
liquidity, volume and pool reserves are observations only. Token symbols must
not be used alone to attribute activity to a company.

Every candidate remains non-qualifying. It must pass BD Master's existing
company identity, evidence, analyst review, service-matching, commercial-metric
and submission gates before it can become a qualified prospect. Missing values
remain null; no metric is inferred. Source URLs and provenance are retained.

The adapters use bounded HTTPS requests, response limits, retries and
same-host redirect validation. Independent source failures are reported
without discarding successful results. No API keys or paid services are
required for these selected public endpoints; public rate limits still apply,
so page counts should remain conservative.

The system does not send outreach. All discovery and persistence are research
operations only.
