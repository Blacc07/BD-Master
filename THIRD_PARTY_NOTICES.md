# Third-party research references

BD Master’s public token-discovery integration is independently implemented
against the public API contracts documented by:

- DEX Screener API reference: https://docs.dexscreener.com/api/reference
- GeckoTerminal API V2: https://api.geckoterminal.com/docs/index.html

The following repositories were inspected for architecture and implementation patterns:

- IsobaraSAM/DexHunter — MIT; multi-chain discovery and service matching:
  https://github.com/IsobaraSAM/DexHunter
- skyzer/gold-digger — MIT; persistent research snapshots and first-mention
  discovery: https://github.com/skyzer/gold-digger
- Duo-machina/ProspectFinder — Apache-2.0; its free DuckDuckGo HTML/Lite search-provider fallback pattern was adapted for `src/bd_master/discovery/web_search.py`. The BD Master implementation is a stdlib-only rewrite; Django, Celery, paid search fallbacks and automatic outreach were not imported. The original licence is included at `licenses/ProspectFinder-APACHE-2.0.txt`. https://github.com/Duo-machina/ProspectFinder

The DexScreener lead-bot repository identified during research did not expose
a repository license in its GitHub metadata, so its source code was not copied.
Only general engineering concepts from DexHunter and Gold Digger were considered in this increment; no source code from those projects is reproduced. The DuckDuckGo search implementation is an Apache-2.0-attributed adaptation of ProspectFinder's documented HTML/Lite fallback approach, with the source licence retained above. No source code from the unlicensed DexScreener lead-bot was copied.
