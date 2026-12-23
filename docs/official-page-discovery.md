# Official first-party research-page discovery

BD Master can inspect one explicitly recorded official company homepage and identify likely links to asset registries, transparency/reserve reports, and redemption terms.

## Discover candidate links

```bash
python -m bd_master research COMPANY_ID discover-links --max-candidates 30
```

The command uses the official HTTPS website stored on the company record. It fetches exactly one homepage, applies the existing public-IP, same-site redirect, 1 MB response, and 12-second timeout safeguards, and extracts anchor links. It returns same-site HTTPS HTML URL candidates grouped by likely research purpose. External links, non-HTML document extensions, credentials, nonstandard ports, and unsafe URL schemes are excluded.

This is keyword-based discovery, not semantic verification. A page may be irrelevant even when its link text matches. Candidates are not persisted, fetched, or attached as evidence automatically. `pages_crawled` is always one.

## Fetch a selected candidate

Choose a candidate and explicitly fetch it through the bounded first-party fetcher:

```bash
python -m bd_master research COMPANY_ID fetch \
  --url "https://issuer.example/assets" \
  --purpose issuer_asset_registry

python -m bd_master research COMPANY_ID fetch \
  --url "https://issuer.example/transparency" \
  --purpose reserve_transparency

python -m bd_master research COMPANY_ID fetch \
  --url "https://issuer.example/legal/redemption" \
  --purpose redemption
```

The page fetcher checks the URL against the canonical official website stored for the company. Results remain `UNREVIEWED` and have no qualification effect. The CLI prints the bounded page observation; it does not persist it or infer a backing category, report period, auditor identity, or legal right.

## Limits

- One homepage only; no recursive crawling, sitemap traversal, search-engine scraping, or external domains.
- Up to 50 returned candidates per category.
- No PDF/document downloads; only candidate HTML pages are supported by the current page fetcher.
- No automated claims that a link is official beyond same-site URL checks against the company website already recorded.
- Discovery output is not evidence and cannot qualify a prospect.


## Bounded automatic candidate fetching

For a small automatic research pass, run:

```bash
python -m bd_master.research.batch COMPANY_ID --db bd_master.sqlite3 \
  --max-per-category 1 --min-match-score 1
```

The command reads the canonical company website from the database, indexes one homepage, then fetches at most one highest-scoring candidate in each of the three categories (three candidate pages maximum). Set `--max-per-category` from 1 to 3 and `--min-match-score` from 1 to 20 to tighten or widen selection. Selection is deterministic: higher keyword match scores first, then URL order.

Each candidate fetch uses the existing 1 MB page cap, 12-second timeout, public-IP check, same-site HTTPS restriction, and same-site redirect handling. Nonstandard HTTPS ports are rejected. A failure on one candidate is recorded without stopping the remaining candidates. The command reports fetched observations in its JSON output; it does not persist them, follow their links, or create stablecoin assessments.

Every fetched page remains `UNREVIEWED` with `qualification_effect: NONE_REQUIRES_HUMAN_EVIDENCE_CAPTURE`. Candidate ranking is based only on link text/path keywords and must not be interpreted as evidence quality, authenticity, reserve assurance, or commercial qualification.


## Persisted research observations

The batch CLI persists successful page fetches by default in the `research_page_observations` table. Each record retains the company ID, category/purpose, final source URL, page title, extracted text, retrieval timestamp, and the original observation JSON. Inserts are idempotent for the same company, purpose, URL, and retrieval timestamp. Each new observation creates an audit event.

```bash
# Fetch and persist (default)
python -m bd_master.research.batch COMPANY_ID --db bd_master.sqlite3

# Fetch without persisting
python -m bd_master.research.batch COMPANY_ID --db bd_master.sqlite3 --no-persist

# List stored observations
python -m bd_master research COMPANY_ID pages --db bd_master.sqlite3
python -m bd_master research COMPANY_ID pages --purpose reserve_transparency --db bd_master.sqlite3
```

Stored pages are constrained to `review_status=UNREVIEWED` and `qualification_effect=NONE`. They live in a separate table from the `evidence` table and are never automatically converted into qualification evidence. The repository validates HTTPS provenance, timestamps, purpose, and content bounds before storage. Human-reviewed evidence capture remains a separate explicit operation.


## Assess stored issuer and redemption observations

After storing an issuer asset-registry page and (optionally) an issuer redemption-terms page, an assessment candidate can be built using exact stored observation IDs. Example input:

```json
{
  "company_id": "COMPANY_ID",
  "asset_name": "Exact issuer-published asset name",
  "chain_id": "1",
  "token_contract": "0x0000000000000000000000000000000000000000",
  "issuer_page_id": 12,
  "redemption_page_id": 14,
  "assessed_at": "2026-12-23T10:00:00+00:00"
}
```

Run:

```bash
python -m bd_master.research.stablecoin_assessment candidate.json --db bd_master.sqlite3
```

The command retrieves each page by both company ID and observation ID, verifies the expected page category, and requires exact asset name, numeric EVM chain ID, and token contract references to co-occur in the source excerpt. The issuer identity and official website are taken from the stored company record, not from the input JSON.

This same-site workflow intentionally does **not** accept reserve-page IDs: an issuer-hosted page cannot be represented as an independent reserve assurance source. Independent report research needs a separate source workflow and domain-separation checks. Without independent reserve evidence, the result should remain incomplete. The assessment is printed only; it is not persisted, is never qualification-usable, and cannot alter scores or submissions.
