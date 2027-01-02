# Public buying-intent signal research

BD Master separates public demand evidence from project readiness, market
conditions, service fit, ability to pay, and evidence confidence. The classifier
is bounded research triage only. It does not confirm author identity, project
attribution, open procurement status, or purchasing authority. It never changes
qualification or sends outreach.

The design is informed by publicly described signal categories and evidence
practices from Forgd, Firsay and ChainReachAI. It does not reproduce private
algorithms or claim that competitors disclose numerical buyer-intent weights.

| Classification | Meaning |
| --- | --- |
| ACTIVE_PROCUREMENT | Explicit RFQ/RFP/tender/provider-selection language tied to a service |
| PROVIDER_REPLACEMENT | Explicit provider replacement or dissatisfaction tied to a service |
| EXPLICIT_NEED | Public need/request language tied to a service |
| STRONG_TRIGGER | TGE, listing, unlock or funding trigger with relevant commercial context; not a purchase request |
| INFERRED_NEED | Measured or explicitly described market weakness relevant to a service, without a demonstrated request |
| HISTORICAL_NEED | Explicitly closed or past-tense request |
| NO_DEMONSTRATED_NEED | No relevant need/request/trigger signal in the supplied excerpt |

Keep published_at distinct from retrieved_at. No recency window or age cutoff
is applied because the handoff does not specify one. A source date is retained
for human review and is not replaced by the retrieval date.

Generic seeking, need and replacement language must directly refer to the service; unrelated hiring or other page content is not enough. Procurement and trigger language must occur in the same sentence as the service context. Payment-service intent requires explicit crypto, stablecoin or digital-asset context; a generic fiat payment-gateway request is not classified as crypto-payment demand.

The Python function bd_master.research.buying_intent.classify_buying_intent
accepts a source observation with credential-free HTTPS URL, source name/type,
exact excerpt, retrieval timestamp, and an optional publication timestamp and
service. When publication time is unknown, the date remains UNKNOWN; no synthetic
classification is added. Invalid supplied dates are rejected, not silently
repaired. Every output is UNREVIEWED, qualification_effect=NONE, and
outreach_authorized=false.

The classifier is integrated into token-project first-party homepage and bounded
same-site research-page inspection. It extracts short public excerpts for
request/trigger review and attaches them to each project dossier and the owner
Telegram prospect message. Buying-intent evidence does not create a prospect or
change market-gap qualification status.

A separate seven-dimension public readiness profile is attached to researched
projects: investors/raise, tokenomics, FDV, compliance/team, market-maker
readiness, budget, and community/usage. It records exact excerpts and provenance
as OBSERVED_UNREVIEWED or UNKNOWN. It deliberately publishes no overall score,
weights, or cutoff because the referenced competitor does not disclose them.
Unknown means not observed in reviewed public pages, not that the project lacks
funding, budget, capability, or activity.

Before a signal is treated as verified buyer intent, a reviewer must establish:
1. The source author is the project/company or an attributable representative.
2. The excerpt explicitly refers to the relevant service and request.
3. The request is still open and has not been fulfilled, cancelled or superseded.

Buying intent is independent from identity, service fit, evidence confidence and
commercial capacity. Weak liquidity without a request remains INFERRED_NEED;
an upcoming TGE with relevant service context is STRONG_TRIGGER; neither is
active procurement. An RFQ may be ACTIVE_PROCUREMENT, but remains a candidate
until the source, project attribution and open status are verified.

Preserve the existing 75 evidence-confidence threshold and 55/75 commercial
opportunity bands; this module does not alter either. Use existing free/public
discovery routes only. No paid competitor APIs, login-gated scraping, private
Telegram messages, or outreach integration are introduced.


## Integrated prospect dossier outputs

The token-led prospect researcher now adds three separate research sections to
each project dossier:

- **Buying intent:** short excerpts from the official homepage and bounded
  same-site research pages. Unknown publication dates remain UNKNOWN and are shown separately from the
  signal classification.
- **Buyer readiness:** seven independent public dimensions (investors/raise,
  tokenomics, FDV, compliance/team, market-maker readiness, budget, and
  community/usage). Each dimension is OBSERVED_UNREVIEWED or UNKNOWN. No
  composite score, competitor weights, or cutoff is invented.
- **Decision-maker candidates:** explicit names and titles extracted from
  official-page structured data or visible text. Current role and authority
  remain UNKNOWN until separately verified. Public X and Telegram sources are
  discovered through free search results; profile pages are not scraped, no
  private messages or groups are accessed, and contact details are not generated.

The public CEX order-book research also retains two-sided quote-notional depth
within 50, 100, and 200 basis points of midpoint, alongside spread and the
existing 1% depth observation. Raw venue, pair, observation time and source URL
are retained. Symbol-only matching is explicitly UNVERIFIED and must not be
used as proof of issuer trading activity.

The owner Telegram message now presents service-relevant market findings,
CEX spread/depth context, buying-intent evidence, decision-maker candidates,
and public contact channels as separate sections. It explicitly labels
unverified evidence and continues to state that no outreach is sent.


Public RSS and free public-web discovery signals are also classified when
returned by the discovery CLI and when a company-linked RSS signal is assessed
for corroboration. RSS publication dates are parsed only when an explicit
timezone-bearing date is available; web-search results without publication
metadata retain an UNKNOWN publication date; the signal class is not changed.
title/summary excerpt remains a discovery lead and is not a substitute for
opening and verifying the underlying publisher article.


## Historical market quality profile

When the local BD Master database contains exact network + asset observations,
the token discovery dossier now includes a rolling 30-day market-quality
profile. It summarizes each venue/metric/unit independently, preserving sample
timestamps, source URLs, verification states, min/max/median/latest values,
first-to-last change, and (for volume series) coefficient of variation.
The profile reports sample count, observed coverage, first-to-last change and
coefficient of variation where at least two samples exist. It does not assign a
consistency grade or imply that a short history proves stable volume.

No venue metrics are combined. DEX AMM TVL is not added to CEX order-book
depth, quote currencies remain explicit, unavailable observations are excluded, and
missing values remain unknown rather than zero. Historical samples with a STALE
freshness flag remain in-window observations and retain that flag. This profile is descriptive and has
no qualification effect. If the local database is absent or has no exact-asset
history, the dossier states that the history is unavailable rather than
pretending a zero-volume result.

Market-history samples are also kept separate by source URL and provider ID, so multiple pools or provider feeds on one venue are not silently combined.


## Market history and owner report

Persisted token discovery records a free, public DEX Screener snapshot for each
exact network-and-token-address candidate before loading its history. The
provider's observations retain venue, provider, source URL, retrieval time,
unit, verification state and measurement period. Twenty-four-hour volume and
transaction metrics carry their 24-hour measurement window; point-in-time
metrics carry a point-in-time window.

The market-history profile reports the last 30 days separately by provider,
venue, metric and unit. It displays the actual sample count, coverage, latest,
minimum, maximum, median and first-to-last change. It does not assign a
consistency grade or impose a minimum-sample threshold. A stored STALE flag
does not erase a valid historical sample; freshness remains visible alongside
the historical observation. DEX pool liquidity/TVL is never combined with CEX
order-book depth.

The owner Telegram summary shows the seven readiness dimensions as independent
OBSERVED_UNREVIEWED or UNKNOWN evidence, with excerpts and source links. It
shows decision-maker proof excerpts and leaves current role and authority
unverified until reviewed. No buyer-readiness score or buying-intent score is
created.


## Public social discovery

The free public-web search includes public X posts/profiles and public Telegram
channel/profile pages for the service-specific procurement, provider-replacement
and payment-integration terms above. Social platform URLs are retained as
evidence sources and are not treated as company domains. No private Telegram
messages or groups are accessed, and no paid social API is used.
