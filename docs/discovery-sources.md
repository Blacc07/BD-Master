# Free-source discovery: first adapter release

## What the adapters do

The RSS/Atom adapter polls only feed URLs explicitly listed in `config/sources.toml`. It emits **discovery signals**, not qualified company records. A signal preserves the publisher/feed name, original item URL, title, summary excerpt, publication timestamp when present, matched terms, and retrieval timestamp.

A signal is not proof that the publisher-mentioned company is a target. An analyst must resolve the actual company, verify its product/activity on first-party sources, attach separate evidence, and run the pipeline's mandatory gates. No names, roles, email addresses, or company identities are inferred from article text.

## Initial sources and limitations

- Google News RSS search feeds are included as configurable discovery sources. The URL format is widely observed, but Google does not publish a formal RSS API contract; treat these feeds as experimental and monitor for format changes.
- Finextra publishes RSS channels, including Payments. Its channel feed is a broad payments-industry signal source, not a crypto-only directory.
- Crypto Briefing publishes topic feeds; the example stablecoin feed is disabled by default pending URL/coverage validation.
- HFT/electronic-trading news is sparse and noisy. News signals alone cannot establish that a company is a market maker or HFT firm.

## Run

```bash
python -m bd_master --pipeline market_making_hft
python -m bd_master --pipeline crypto_payments
python -m bd_master
```

The command prints JSON to stdout. It does not automatically qualify or persist companies and does not follow article links. Configure feed URLs, terms, and enabled flags in TOML.

## Operating safeguards

- Standard-library HTTP client; 15-second timeout; maximum 2 MB per feed response.
- Explicit feed allowlist only; no domain-wide crawling or recursive link following.
- Request spacing is applied between configured feeds.
- Each feed is limited to 200 parsed entries maximum.
- Malformed feeds and network errors are surfaced to the operator; they are not silently converted to empty results.
- Review source terms, robots/access rules, and publisher restrictions before enabling or increasing polling frequency.
- The Google News RSS endpoint is undocumented and may change. Disable or replace it if it becomes unavailable.

## Public source references

- Nasdaq Trader RSS alerts: https://www.nasdaqtrader.com/Trader.aspx?id=NewsRSS
- CME Group RSS feeds and their reuse terms: https://www.cmegroup.com/rss.html
- Finextra RSS channel catalogue: https://www.finextra.com/rss/rss.aspx
- Crypto Briefing feed catalogue: https://cryptobriefing.com/feeds/
- Google News RSS format is documented by third-party feed guides, not by Google: https://feedmarkdown.com/blog/google-news-rss-feed-guide/

These references describe feed availability, not guaranteed accuracy, completeness, or commercial reuse rights.
