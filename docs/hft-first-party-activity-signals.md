# First-party HFT and market-making activity signals

`bd_master.research.hft_activity.assess_hft_first_party_observation` evaluates
one already stored, unreviewed official-company page observation. It only
accepts bounded first-party purposes (`company`, `product`, `institutional`,
`team`, or `leadership`) and checks that the source host belongs to the
recorded official website.

The detector separates:
- **Direct activity language:** market making / market maker and liquidity
  provision / liquidity provider.
- **Related trading language:** proprietary trading, electronic trading,
  algorithmic trading, and high-frequency trading.

Related trading language alone is not classified as market-making evidence.
Every finding includes an exact bounded excerpt and source URL, and remains
`UNREVIEWED` with `qualification_usable=false`.

This is intentionally a candidate extractor, not a verifier. A keyword match
does not establish current activity, scale, clients, market-making mandate, or
ability to pay. Missing language does not prove inactivity. No third-party
exchange or token activity is attributed to the company, and no qualification
score or hard gate is changed.

Example:

```python
from bd_master.research.hft_activity import assess_hft_first_party_observation

assessment = assess_hft_first_party_observation(
    stored_observation,
    official_website="https://company.example",
)
```
