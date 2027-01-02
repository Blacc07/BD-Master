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
exact excerpt, publication timestamp, retrieval timestamp, and optional service.
It returns classification, service matches, dates, excerpt and verification
tasks. Every output is UNREVIEWED, qualification_effect=NONE, and
outreach_authorized=false.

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
