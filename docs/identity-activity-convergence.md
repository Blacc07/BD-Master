# Identity and activity convergence candidates

The `link-discovery-signals` command first matches unlinked RSS signals to already registered companies using exact official-domain mentions or exact full multi-word company names. It stores candidates without linking or promoting signals.

The `corroborate-identity-matches` command then combines only unambiguous identity candidates with pipeline-specific activity-language patterns and stores the result separately.

## Commands

```bash
python -m bd_master link-discovery-signals --db bd_master.sqlite3
python -m bd_master identity-matches --db bd_master.sqlite3
python -m bd_master corroborate-identity-matches --db bd_master.sqlite3
python -m bd_master identity-activity-candidates --db bd_master.sqlite3
```

## Interpretation

- Exact article identity matching is a candidate, not proof that the article concerns the company.
- HFT and market-making wording is classified as direct market-making or related professional trading language.
- Crypto-payment wording is limited to explicit business/merchant payment patterns.
- A phrase match does not prove current operations, scale, clients, payment intent, merchant adoption, or revenue.
- An external publisher domain does not prove independent ownership or editorial independence.
- No candidate is promoted into qualification evidence. All records remain `UNREVIEWED` and `qualification_usable=false`.
- No scores, hard gates, decisions, or internal submissions are changed.

The feature is a research triage layer only. It does not create companies, link discovery signals, contact prospects, or send outreach.
