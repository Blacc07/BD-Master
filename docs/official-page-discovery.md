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
