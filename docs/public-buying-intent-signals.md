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
| ACTIVE_PROCUREMENT | Recent explicit RFQ/RFP/tender/provider-selection language tied to a service |
| PROVIDER_REPLACEMENT | Recent explicit provider replacement or dissatisfaction tied to a service |
| EXPLICIT_NEED | Recent need/request language tied to a service |
| STRONG_TRIGGER | TGE, listing, unlock, funding or launch event; not a purchase request |
| INFERRED_NEED | Relevant service/market issue language without a demonstrated request |
| HISTORICAL_NEED | Closed, past-tense or stale request |
| NO_DEMONSTRATED_NEED | No relevant need/request/trigger signal in the supplied excerpt |

The initial recency window is 90 days and is a BD Master operating heuristic,
not a competitor-published cutoff. Keep published_at distinct from retrieved_at.
Old posts must not be promoted to current demand merely because they were
discovered recently.

The Python function bd_master.research.buying_intent.classify_buying_intent
accepts a source observation with credential-free HTTPS URL, source name/type,
exact excerpt, retrieval timestamp, and an optional publication timestamp and
service. When publication time is unknown, explicit requests are classified as
UNDATED_NEEDS_REVIEW rather than current procurement. Invalid supplied dates are
rejected, not silently repaired. Every output is UNREVIEWED,
qualification_effect=NONE, and outreach_authorized=false.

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
an upcoming TGE is STRONG_TRIGGER; neither is active procurement. A recent RFQ
may be ACTIVE_PROCUREMENT, but remains a candidate until verified.

Preserve the existing 75 evidence-confidence threshold and 55/75 commercial
opportunity bands; this module does not alter either. Use existing free/public
discovery routes only. No paid competitor APIs, login-gated scraping, private
Telegram messages, or outreach integration are introduced.
