# HFT external article corroboration

This research layer inspects already-linked public discovery articles for the
market-making/HFT pipeline. It is deliberately separate from qualification.

## CLI

Preview up to five linked articles without saving:

```bash
bd-master research COMPANY_ID hft-corroborate --max-articles 5
```

Persist immutable, unreviewed candidates:

```bash
bd-master research COMPANY_ID hft-corroborate --max-articles 5 --persist
```

List saved candidates:

```bash
bd-master research COMPANY_ID hft-corroboration
```

## Assessment rules

- The article must be a credential-free standard-port HTTPS URL on a domain
  separate from the company's recorded official domain.
- The article must explicitly mention the exact multi-word company name or
  exact official domain. Short/single-word names are not sufficient.
- Activity phrases are extracted only from fetched article title/body text.
  Negated activity phrases are not accepted as positive activity candidates.
- Retrieval and publication timestamps must be timezone-aware. Freshness is
  determined from the article publication date, never the time it was fetched.
  Articles older than 90 days are retained as stale candidates with no extracted
  activity claims. Missing publication dates remain UNKNOWN with no positive
  activity claims; future timestamps beyond the allowed clock skew are rejected.
- Known affiliated domains, known prior publisher domains and exact duplicate
  article bodies are classified as non-independent. A different domain without
  these warnings remains independence-unverified, not certified independent.
- Every record is stored as `UNREVIEWED` and `qualification_usable=false`.
  Database constraints and immutable update/delete triggers protect the audit.
- No candidate is inserted into the qualification evidence table or reviewed
  commercial metrics. No hard gate, score, decision or submission is changed.

## Limitations

Exact name/domain mention is only a candidate entity attribution. The article
may refer to another entity with a similar name or quote a third party.
Activity language is not proof of current trading operations, actual liquidity,
volume, counterparties, commercial capacity, or buying intent. Editorial
independence and corporate ownership cannot be established from hostname
differences alone. Human review and independent evidence remain necessary
before any fact can enter qualification.

The command only fetches already-linked discovery articles; it does not crawl
the web, create companies, contact prospects, trade, or move funds.


## Autonomous cycle integration

The bounded `run-cycle` orchestrator now inspects up to its configured
`max_corroboration_articles` already-linked HFT discovery articles for
registered companies with an unambiguous identity match. It reports candidate
and persistence counts separately. Dry-run remains the default; persistence
requires the existing explicit `--persist` opt-in. Article fetch and
assessment errors are isolated per company/article and included in the cycle
error report. This stage does not promote article candidates or create
qualification decisions.



## Explicit analyst review

A stored article candidate remains unreviewed until a named analyst makes a
one-time decision. Rejection records an immutable decision without creating
qualification evidence or metrics. Approval is intentionally stricter than a
hostname comparison: the analyst must explicitly attest that the exact company attribution is correct,
that the selected activity excerpt specifically refers to that company (not a
competitor or third party mentioned in the same article), and that the
publisher's ownership/editorial control is independent. Candidates already classified as same-company,
affiliated, same-publisher, or duplicate-content are not approvable through
this path.

Example approval:

    python -m bd_master research COMPANY_ID hft-review-corroboration CORROBORATION_ID --decision APPROVE_AS_EVIDENCE --reviewer analyst-id --claim-category MARKET_MAKING --metric-name liquidity_and_trading_activity --metric-value 82 --method "Reviewer-authored HFT activity scoring rubric" --evidence-confidence 0.9 --confirm-company-attribution --confirm-activity-claim-attribution --confirm-independent-publisher --notes "Attribution and publisher ownership checked"

The analyst supplies the commercial score (0–100), confidence (0–1), and
calculation method. The source publication date is used as the evidence
observation time; it must be timezone-aware and within the 90-day freshness
window. Market-making/HFT claims may support liquidity_and_trading_activity
or market_quality_need. Institutional-market claims may support
professional_maturity only. Unsupported claim/metric pairings are rejected.

Approval atomically creates pipeline-scoped reviewed evidence, a reviewed
commercial metric, an immutable review decision and an audit event. The
original article candidate remains unchanged and unreviewed; its listing shows
the separate review decision. Each candidate can receive only one decision.
This is an analyst attestation workflow, not automated certification: the
reviewer must perform the source and publisher checks outside the software.



### Publication-date provenance

The HFT article freshness gate uses publication metadata extracted from the
article page itself (supported article/Open Graph metadata, HTML
`datePublished` metadata, or JSON-LD `datePublished`). An RSS feed item's
`published_at` value is discovery metadata only and is never substituted for
the article's publication date. If the article page does not expose a
timezone-aware publication date, the candidate is retained as
`PUBLICATION_DATE_UNKNOWN`, carries no activity claims, and cannot be
approved into qualification evidence.
