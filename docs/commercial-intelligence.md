# Commercial intelligence: founders, decision-makers and procurement

This capability extends the existing company, contact, evidence and service-prospect records. It does not create a second company database and does not alter the existing qualification thresholds or `external_buying_mandate` hard gate.

## Operating rules

- Free public research only; no paid enrichment provider or API is required.
- Search results and snippets are discovery hints, never qualifying evidence.
- Automated people research fetches only pages linked from the company's recorded official homepage and inspects at most five relevant same-site pages per run.
- External professional profiles are not scraped. A profile URL is retained only when the official page explicitly links it and the host is in the public-profile allowlist.
- Names, current employment, role status, authority, budget ownership and contact channels are separate facts.
- No email pattern generation, SMTP mailbox probing, personal contact harvesting, automated outreach, trading, custody or payment actions.
- All new observations remain immutable, unreviewed and `qualification_effect=NONE`.

## Opportunity types and role matching

The authoritative catalogue has three service IDs, with HFT and market making separately represented as opportunity types:

| Opportunity type | Service ID | Typical relevant roles |
|---|---|---|
| `hft` | `hft-market-making` | CEO/founder, CTO, COO, Head of Trading, Quant Research, Execution, Electronic Trading |
| `market_making` | `hft-market-making` | CEO/founder, Foundation Executive Director, Head of Markets, Head of Market Making, Token Operations, Treasury, Growth Committee |
| `cex_dex_liquidity` | `cex-dex-liquidity-management` | Foundation Executive Director, Head of Liquidity, Treasury, DeFi Strategy, Ecosystem, Liquidity Committee, DAO delegate |
| `crypto_payments_integration` | `crypto-payment-infrastructure` | CEO/founder, COO, CPO, Head of Payments, Cards, Issuing, Banking Partnerships, Treasury/Settlement |

Role matching is deterministic and explainable. The matched category is not proof of buying authority. `role_status` and `decision_authority_status` default to `UNKNOWN` until separately supported by evidence.

## Founder and people research

Run:

```bash
python -m bd_master commercial-intelligence research-people COMPANY_ID --max-pages 5
python -m bd_master commercial-intelligence research-people COMPANY_ID --service crypto-payment-infrastructure
python -m bd_master commercial-intelligence people-list COMPANY_ID
```

The workflow discovers relevant same-site links from the official homepage, fetches a bounded set of team/leadership/about pages, extracts explicit Person JSON-LD and narrowly formatted visible name/title pairs, and records exact source excerpts. Add `--search-fallback` to use free DuckDuckGo results only to locate additional same-site official pages when the homepage link index is insufficient; every result is revalidated and fetched through the shared SSRF-resistant first-party reader, and snippets or external profile pages are never treated as evidence. It does not infer employment from GitHub commits or generic page mentions. New candidates are stored as person/company/service relationships and are not automatically promoted to the existing contacts table.

The first-party founder workflow now has an optional bounded public-search fallback (`--search-fallback`): search results locate same-site official pages only, and snippets/external profiles are never evidence. Cross-company role history is stored separately and linked only by an exact professional profile URL explicitly linked from an official page; same-name people are not merged. Inspect a linked identity with `python -m bd_master commercial-intelligence person-history "profile:https://www.linkedin.com/in/example"`. Role dates and current/former status remain unknown unless explicitly supplied with source evidence. Independent current-employment verification, a GitHub ecosystem adapter, and protected reviewer actions for the new relationship/history records remain outstanding.

## Public contact-channel waterfall

Discover contact routes from the official homepage and up to four linked contact/partnership pages:

```bash
python -m bd_master commercial-intelligence contact-discover COMPANY_ID --max-pages 3 --fail-on-error
python -m bd_master commercial-intelligence contact-list COMPANY_ID
```

The bounded extractor records only generic role mailboxes on the company's domain, explicitly published business phone numbers, actual HTML form actions, and company/social profiles linked from the official site (LinkedIn company pages, X and Telegram). It does not retain named personal email addresses, guess aliases, submit forms, fetch external profiles or send messages. Every result is a source-linked unreviewed candidate.

Manual evidence intake is also available for channels found by a human reviewer. Use `contact-add` with a JSON file that includes the company ID and an array of source-backed channels:

```json
{
  "company_id": "COMPANY_ID",
  "channels": [
    {
      "channel_type": "OFFICIAL_CONTACT_FORM",
      "channel_value": "https://example.org/contact",
      "source_url": "https://example.org/contact",
      "source_excerpt": "Contact our partnerships team using this form.",
      "verification_status": "PUBLISHED_BY_COMPANY",
      "first_observed_at": "2026-12-30T12:00:00+00:00",
      "last_verified_at": "2026-12-30T12:00:00+00:00"
    }
  ]
}
```

A public contact form is not a verified personal email. An official social profile is not proof that direct messages are accepted for business enquiries. All contact-channel candidates remain unreviewed.

## Procurement and buying-intent discovery

Search and inspect official company pages or explicitly allowlisted governance/procurement domains:

```bash
python -m bd_master commercial-intelligence procurement-discover COMPANY_ID \
  --opportunity-type market_making \
  --trusted-source-domain forum.example.org \
  --max-queries 5 --max-pages 10 --persist
python -m bd_master commercial-intelligence procurement-list COMPANY_ID
```

The operator must maintain the trusted-domain list for each company. A DAO/governance domain must not be assumed official merely because its name resembles the project. Without an explicit allowlist, non-company domains are skipped. Search snippets are never persisted as procurement evidence; a page must be fetched and an exact excerpt must contain both the service-specific term and external-provider language. Even on an allowlisted forum, the fetched page must explicitly name the target company before the event is attributed to that buyer; a trusted host alone is not sufficient.

The classifier distinguishes:

- `OPEN_RFP`, `OPEN_TENDER`, `ACTIVE_VENDOR_SELECTION`
- `EXPLICIT_EXTERNAL_PARTNER_SEARCH`
- `MANDATE_AUTHORIZED_CONTINGENT`
- `NEED_IDENTIFIED_NO_PROCUREMENT`, `INFERRED_NEED`
- `EXISTING_PROVIDER`
- `PROCUREMENT_CLOSED`, `PROCUREMENT_CANCELLED`, `HISTORICAL`, `UNKNOWN`

Buying-intent classes are separately stored: `ACTIVE_PROCUREMENT`, `EXPLICIT_NEED`, `MANDATE_AUTHORIZED_CONTINGENT`, `STRONG_TRIGGER`, `INFERRED_NEED`, `EXISTING_PROVIDER`, `HISTORICAL_NEED`, `NO_DEMONSTRATED_NEED`, `UNKNOWN`.

Budget extraction preserves explicit raw amount/currency pairs, distinguishes `NO_FIXED_BUDGET` from an amount that is merely unspecified, and records `BUDGET_MENTIONED_AMOUNT_UNCLEAR` when the source mentions budget/expenses without a parseable amount. Submission deadlines are extracted only from an explicit deadline clause containing a calendar date; relative phrases such as “within two weeks” remain null rather than being guessed. These are source-derived candidate fields, not normalized spend commitments.

Missing budgets, currencies, deadlines, publication dates, buyer identities and named contacts remain null. A procurement candidate never sets `hard_gate_satisfied=true`; it is a research record requiring authenticated human review before any existing qualification workflow can consider it.

## Evidence-linked analyst brief export

Export the research context and still-unreviewed candidate records into one non-overwriting CSV:

```bash
python -m bd_master commercial-intelligence export-brief COMPANY_ID \
  --output exports/company-commercial-brief.csv
```

The brief includes service/opportunity, procurement lifecycle and buying-intent status, exact source evidence, people candidates, decision-maker profile URLs explicitly linked from official pages, cross-company role-history observations, public contact channels, existing providers and commercial signals. Profile URLs are separate columns so a human can inspect the source profile without the system scraping it. Every candidate remains unreviewed and non-qualifying; the export is an internal research handoff, not an outreach authorization.

## GitHub ecosystem research

Inspect public GitHub organisation and repository information only when the organisation URL is explicitly linked from the verified official homepage:

```bash
python -m bd_master commercial-intelligence github-research COMPANY_ID --max-repos 5
python -m bd_master commercial-intelligence github-list COMPANY_ID
```

The adapter verifies the organisation through GitHub's public organisation endpoint, checks an organisation website link against the recorded company domain when available, and records public repositories, contributor counts and release authors. Contributor/release activity is a project relationship observation only: it does not establish employment, founder status, executive authority or buying authority. It never harvests email addresses or scrapes personal profile pages. Records remain immutable, unreviewed and non-qualifying.

## Existing providers and raw commercial signals

Use the JSON ingestion commands for independently inspected, source-backed observations:

- `signal-add`: raw event, event date, observation time, source excerpt, attribution and interpretation.
- `provider-add`: named provider, service, agreement status and source evidence.
- `contact-add`: explicit public business channels.
- `procurement-add`: procurement lifecycle candidate.

Examples:

```bash
python -m bd_master commercial-intelligence signal-list COMPANY_ID
python -m bd_master commercial-intelligence provider-list COMPANY_ID
```

Provider observations do not automatically exclude a company. Active providers require checking for incremental venue, chain, geography, product or replacement needs. A provider record requires a real named provider; `NO_PROVIDER_FOUND` is a search outcome, not a fabricated provider row.

## Current limitations and remaining acceptance work

The current implementation is a bounded research and candidate-persistence foundation, not a fully autonomous buyer-intelligence system. Remaining work includes:

- Broader independent-source verification of current employment and founder identity after same-site search fallback.
- GitHub organisation/repository research with strict role separation.
- Cross-company person identity and role history with current/former verification.
- Stale contact-channel refresh and authenticated reviewer decision workflows for the new tables.
- Service-specific provider lifecycle refresh and RFP deadline/closure detection.
- Source-aware daily refresh, cache/retry policy and source licensing registry.
- Full 40-project commercial acceptance exercise (10 per service opportunity type), including human-reviewed positives, negatives, historical examples and false-positive metrics.
- End-to-end demonstration that reviewed procurement evidence can be considered by the existing qualification process without bypassing its hard gates.

Do not claim production readiness until these checks and the existing operational release gates are complete.
