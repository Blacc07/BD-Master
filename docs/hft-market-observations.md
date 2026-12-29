# Attributed HFT market observations

The `research hft-market-snapshot` command retrieves a read-only Binance spot
ticker and order-book snapshot for one exact symbol. It refuses to query the
exchange unless the selected company's HFT pipeline already contains fresh
reviewed evidence with claim `company_exchange_symbol_attribution`, hosted on
the recorded official company domain, whose excerpt explicitly names the exact
symbol.

Example:

    python -m bd_master research COMPANY_ID hft-market-snapshot --symbol ABCUSDT
    python -m bd_master research COMPANY_ID hft-market-snapshot --symbol ABCUSDT --persist
    python -m bd_master research COMPANY_ID hft-market-observations

Symbol attribution expires after 90 days for this research path. The source
excerpt is checked with exact token boundaries; a substring match is not enough.
The exchange adapter performs no symbol search and no trading/account actions.

Snapshots are raw, unreviewed observations stored separately from the
qualification evidence table. Persistence is idempotent and audited. The
records are marked `UNREVIEWED` and `qualification_usable=false`; they cannot
satisfy hard gates or commercial metrics.

## Interpretation limits

- A company's published symbol attribution does not prove beneficial ownership
  or control of an exchange account.
- Exchange-wide spot volume, trade count, spread and depth do not prove the
  company's own market-making/HFT activity.
- A single 24-hour ticker and one order-book snapshot are not sustained time
  series, realized liquidity provision, trading revenue, or customer demand.
- No numeric 0–100 commercial score is manufactured from these raw observations.
- Human review and further independently attributable company-level evidence
  are required before any metric can enter the reviewed-evidence decision path.

This is useful market context for research, not an automated qualification
shortcut. Crypto Payments metrics remain a separate unresolved source gap:
aggregate stablecoin supply and raw wallet transfers are not payment volume,
merchant adoption, or revenue.


## Multi-day market-context trend

After collecting and persisting repeated snapshots, run:

    python -m bd_master research COMPANY_ID hft-market-trend

The report requires at least three distinct UTC observation days spanning at
least 48 hours, drawn from a maximum seven-day lookback, with the newest
snapshot no older than 48 hours. It summarizes
the median, minimum, maximum, first and last observations for exchange-reported
24-hour quote volume/trade count and instantaneous spread/depth. Stale,
future-dated, duplicate-timestamp, promoted, or mixed-symbol records cannot
inflate the sample.

This is an exchange-market-context trend candidate only. The 24-hour ticker
windows overlap and must not be summed as daily totals; order-book observations
are instantaneous. Even a multi-day trend does not establish company account
ownership, company trading activity, market-making/HFT operations, revenue,
customer demand, or buying intent. The output is unreviewed, non-qualifying,
and is not converted into a commercial score.
