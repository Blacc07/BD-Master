# Free-source discovery: first adapter release

## What the adapters do

The RSS/Atom adapter polls only feed URLs explicitly listed in `config/sources.toml`. It emits **discovery signals**, not qualified company records. A signal preserves the publisher/feed name, original item URL, title, summary excerpt, publication timestamp when present, matched terms, and retrieval timestamp.

A signal is not proof that the publisher-mentioned company is a target. An analyst must resolve the actual company, verify its product/activity on first-party sources, attach separate evidence, and run the pipeline's mandatory gates. No names, roles, email addresses, or company identities are inferred from article text.

## Configured sources

### Market Making & HFT
- Google News query feeds for market making, HFT, electronic trading, liquidity provision and algorithmic trading. These are experimental: the query endpoint is observed but not a formally documented Google RSS API.
- Finextra Trade Execution channel, filtered for execution and liquidity-related terms.

### Crypto Payment Infrastructure
- Google News query feed for crypto payments, stablecoin payments and merchant payments.
- Finextra Payments channel, filtered for crypto, stablecoin, digital asset, blockchain and tokenized-deposit terms.
- Finextra Crypto channel, filtered for payment, stablecoin, merchant and cross-border terms. It is a broad crypto-news source; the term filter is not proof of product fit.

Crypto Briefing's RSS URL is retained as a disabled configuration entry only. The publisher's current feed page announces that RSS is being retired and directs code-based consumers to its News API instead. It must remain disabled unless its terms and availability are rechecked; the project does not depend on a paid API.

## Feed health validation

A read-only validator is available:

```bash
python scripts/validate_feeds.py
```

It fetches only enabled configured feeds, applies request spacing, limits each response to 2 MB, checks the XML and verifies that entries exist. It does not persist content, follow article links, or qualify companies. GitHub Actions exposes this as a manual workflow and runs it weekly. A failed feed check should be investigated before changing source configuration.

## Run discovery

```bash
python -m bd_master --pipeline market_making_hft
python -m bd_master --pipeline crypto_payments
python -m bd_master
```

Discovery persists signals to SQLite by default. Use `--dry-run` to preview without creating or modifying the database. Configure feed URLs, terms and enabled flags in TOML.

## Operating safeguards

- Standard-library HTTP client; 15-second timeout in discovery; maximum 2 MB per feed response.
- Explicit feed allowlist only; no domain-wide crawling or recursive link following.
- Request spacing is applied between configured feeds.
- Each feed is limited to 200 parsed entries maximum.
- Malformed feeds and network errors are surfaced to the operator; they are not silently converted to empty results.
- Review source terms, robots/access rules, and publisher restrictions before enabling or increasing polling frequency.
- Google News RSS endpoint is undocumented and may change. Disable or replace it if it becomes unavailable.

## Public source references

- Finextra RSS channel catalogue: https://www.finextra.com/rss/rss.aspx
- Finextra Payments RSS channel: https://www.finextra.com/rss/channel.aspx?channel=payments
- Finextra Crypto RSS channel: https://www.finextra.com/rss/channel.aspx?channel=crypto
- Finextra Trade Execution RSS channel: https://www.finextra.com/rss/channel.aspx?channel=execution
- Crypto Briefing feed catalogue and RSS retirement notice: https://cryptobriefing.com/feeds/
- Google News RSS format is documented by third-party feed guides, not by Google: https://feedmarkdown.com/blog/google-news-rss-feed-guide/

These references describe feed availability, not guaranteed accuracy, completeness, or commercial reuse rights.


## Publisher-linked project-domain discovery

RSS/Atom parsing also preserves up to five explicit credential-free HTTPS links found in entry link metadata, source URL attributes, or HTML links embedded in feed descriptions. These are included in the stored summary as publisher-referenced URLs so the review-only new-company domain scanner can discover a project website even when the feed's visible title/description omits the domain.

This is a discovery improvement, not identity verification:
- Only absolute HTTPS URLs on the standard port are retained; embedded credentials and non-HTTPS links are ignored.
- The article URL and publisher domain are excluded by the downstream domain scanner, along with already registered company domains.
- Each discovered domain remains an unreviewed candidate with qualification_usable=false.
- BD Master does not fetch the linked site, create a company, promote a signal, qualify a prospect, or send outreach because a publisher linked it.
- Links can be unrelated references, sponsors, or third parties; every candidate still requires first-party identity and activity research.
