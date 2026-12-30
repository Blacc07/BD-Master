# New-company discovery CLI

The new-company research stages are available through the main BD Master command.

## Discover company domains directly from the market

Run bounded free DuckDuckGo discovery for the market-making/HFT or crypto-payment
company segments. Dry-run is the default:

    python -m bd_master new-company-domains web-search --pipeline market_making_hft --db bd_master.sqlite3
    python -m bd_master new-company-domains web-search --pipeline crypto_payments --db bd_master.sqlite3

Persist the resulting domain leads and source-linked discovery signals:

    python -m bd_master new-company-domains web-search --pipeline market_making_hft --persist --db bd_master.sqlite3

The search result's HTTPS host is queued as a **domain candidate**, not asserted to
be the company named in the snippet. Known social networks and major news publishers
are excluded. Each candidate stays unreviewed and non-qualifying until the bounded
first-party homepage research stage finds same-domain organization data. Search
results, reachable websites and JSON-LD claims do not establish buyer intent,
missing capabilities or purchase intent.

Use `--max-queries` (1–12) and `--limit` (1–20) to bound the web-search run.
DuckDuckGo HTML/Lite is the only search route; there is no paid fallback.

## Find explicit domain mentions

Dry-run (default; no candidate records are written):

    python -m bd_master new-company-domains scan --db bd_master.sqlite3

Limit to one pipeline:

    python -m bd_master new-company-domains scan --pipeline market_making_hft --db bd_master.sqlite3

Persist unreviewed, non-qualifying candidates:

    python -m bd_master new-company-domains scan --persist --db bd_master.sqlite3

List persisted candidates:

    python -m bd_master new-company-domains list --db bd_master.sqlite3

## Inspect one candidate homepage

Dry-run (default):

    python -m bd_master research-new-company-domain 12 --db bd_master.sqlite3

Persist the fetched page as an unreviewed, non-qualifying observation:

    python -m bd_master research-new-company-domain 12 --persist --db bd_master.sqlite3

Candidate IDs are returned by the scan/list command. Homepage fetching uses the
existing bounded first-party fetcher. Neither a domain mention nor a reachable
homepage proves company identity. These records cannot qualify or submit a lead.

## Assess registered companies for service opportunities

Once a company identity is registered, run bounded official-site research across
its market-activity and payment-infrastructure pages:

    python -m bd_master research-company-services --db bd_master.sqlite3 --limit 50 \\
      --output exports/company-prospects.json --csv exports/company-prospects.csv

The command now emits one unified company prospect report, combining first-party service findings with publicly published contact routes. The report separates:
- market-making/liquidity service providers (potential competitors or partners);
- explicit requests for a market maker or liquidity provider (potential buyers);
- crypto-payment infrastructure providers;
- explicit crypto-payment integration or vendor-selection intent (potential buyers);
- general marketplace/cross-border payment context (fit context only).

Only already-registered company records are loaded. The command fetches at most
three candidate pages per supported category per company and prints source-linked
observations. It does not create company records, qualify leads, infer missing
capabilities, confirm purchase intent, or send outreach. Contact routes are collected
only from official-domain pages, generic published business mailboxes and company-linked
public social profiles; external profiles are not scraped. Contacts are attached to the
same company prospect record and exported alongside service findings. A provider match is not
a buyer match, and absence of a phrase is not evidence of a business weakness.

Research ordering is deliberately not a buyer-probability score: HIGH is reserved
for explicit first-party liquidity-provider requests or payment integration/vendor
selection language; MEDIUM is liquidity-need context without an explicit provider
request; LOW is business-model context or provider/competitor activity. No score
changes pipeline qualification or confirms purchase intent.

The unified report keeps token-derived market-gap qualification separate from
company-level service research. Service buyer candidates are labelled
`EXPLICIT_SERVICE_BUYER_RESEARCH_CANDIDATE`, not auto-qualified token prospects.
Existing market-making/payment providers are labelled
`SERVICE_PROVIDER_OR_COMPETITOR_RESEARCH`. Public contacts are evidence-backed
contact routes only; they do not imply a decision-maker, buying authority, or
permission to send outreach.

Both exports are optional. The JSON output retains the complete source excerpts,
research findings, verification statuses and safety metadata. The CSV output is
spreadsheet-friendly and includes prospect status, service-research priority,
provider/buyer distinctions and published contact channels. Output files are
created without silently overwriting an existing file.

Score interpretation: the unified report keeps `priority_score` (token market-gap
score, only when exact token/company attribution exists) separate from
`service_research_priority_score` (company website research ordering). The latter
is not a buyer-probability or market-gap score. Company service-only records are
labelled `COMPANY_SERVICE_RESEARCH_ONLY` when no buyer/provider signal is found;
they are not falsely labelled token-attributed companies.

HFT-specific prospecting also detects explicit first-party requests for HFT or
algorithmic-trading providers, infrastructure, platforms or partners. These are
mapped to `HFT_MARKET_MAKING`, separately from CEX/DEX liquidity-provider requests.
Generic mentions of algorithmic trading or HFT activity are not treated as
procurement intent.

The unified report and CLI summary expose official-page coverage states:
`OK` means at least one candidate page was fetched and assessed;
`PARTIAL` means some pages were assessed while one or more failed;
`UNAVAILABLE` means no candidate page could be assessed;
`NO_MATCHING_PAGES` means the official-site index returned no candidate pages
for the requested categories. A no-match or unavailable result is not evidence
that the company lacks a service or capability.

### Research unregistered discovered-domain identities

After persisting a first-party identity observation with
`research-new-company-domain ID --persist`, the domain can be assessed for
HFT, market-making, CEX/DEX liquidity, crypto-payment opportunities and published
contact routes without approving or creating a company record:

```bash
python -m bd_master research-discovered-company-domains \
  --db bd_master.sqlite3 --limit 50 \
  --output exports/discovered-domain-prospects.json \
  --csv exports/discovered-domain-prospects.csv
```

This command uses only unreviewed same-domain Schema.org organization identity
candidates. The identity evidence and its source URL remain attached to each
record. It does not create company records, approve identity candidates, qualify
leads, infer purchase intent, or send outreach. Explicit service requests are
labelled research candidates, while identity-only records remain
`UNREVIEWED_COMPANY_IDENTITY_RESEARCH_ONLY`.

With `--research-domains --persist`, the command first fetches each eligible
unreviewed domain candidate's homepage, saves the bounded observation and any
same-domain JSON-LD identity candidates, then immediately assesses the resulting
identity candidates for service opportunities and contact routes. This bulk
write is opt-in; `--research-domains` without `--persist` is rejected. The
domain research summary reports attempted candidates, saved identity candidates
and homepage fetch failures.

The `--web-search` option runs the free DuckDuckGo domain discovery stage first.
It accepts an optional `--pipeline market_making_hft` or
`--pipeline crypto_payments` filter and a bounded `--max-queries` (1–12).
The selected pipeline filter is applied consistently to domain-candidate
homepage fetches, first-party identity retrieval, and the resulting report; a
HFT/market-making run cannot consume crypto-payment candidates and vice versa.
The JSON and CSV exports retain the originating `source_pipeline` for each
identity candidate. Thus one command can run search → pipeline-scoped domain
candidate persistence → first-party identity extraction → HFT/liquidity/payment
research → public contact discovery → JSON/CSV export. Search-result domains
remain unverified leads until the same-domain JSON-LD identity candidate exists;
company registration and qualification remain separate.
