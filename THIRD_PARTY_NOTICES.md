# Third-party research references

BD Master’s public token-discovery integration is independently implemented
against the public API contracts documented by:

- DEX Screener API reference: https://docs.dexscreener.com/api/reference
- GeckoTerminal API V2: https://api.geckoterminal.com/docs/index.html

The following repositories were inspected for architecture and implementation patterns:

- IsobaraSAM/DexHunter — MIT; the Pump.fun recent-token feed mapping in `src/bd_master/sources/token_discovery.py` is adapted from its `fetchPumpFunTokens` provider. We deliberately removed its estimated liquidity and volume values; only fields actually returned by Pump.fun are retained. The original MIT licence is included at `licenses/DexHunter-MIT.txt`. https://github.com/IsobaraSAM/DexHunter
- skyzer/gold-digger — MIT; persistent research snapshots and first-mention
  discovery: https://github.com/skyzer/gold-digger
- Duo-machina/ProspectFinder — Apache-2.0; its free DuckDuckGo HTML/Lite search-provider fallback pattern was adapted for `src/bd_master/discovery/web_search.py`. The BD Master implementation is a stdlib-only rewrite; Django, Celery, paid search fallbacks and automatic outreach were not imported. The original licence is included at `licenses/ProspectFinder-APACHE-2.0.txt`. https://github.com/Duo-machina/ProspectFinder

The DexScreener lead-bot repository identified during research did not expose
a repository license in its GitHub metadata, so its source code was not copied.
Gold Digger was inspected for CoinGecko resolution and persistent research patterns; its source code was not copied. The Pump.fun adapter is an MIT-attributed adaptation of DexHunter, and the DuckDuckGo adapter is an Apache-2.0-attributed adaptation of ProspectFinder. The DuckDuckGo search implementation is an Apache-2.0-attributed adaptation of ProspectFinder's documented HTML/Lite fallback approach, with the source licence retained above. No source code from the unlicensed DexScreener lead-bot was copied.
