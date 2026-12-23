# Stablecoin page-evidence integration

This layer converts existing first-party page observations into structured candidate evidence for the stablecoin assessment. It accepts only the observation shape emitted by the bounded first-party research workflow: an HTTPS source URL, page title, extracted text, retrieval timestamp, UNREVIEWED status, and no qualification effect.

## Explicit URLs only

The integration does not discover URLs or crawl websites. Callers must explicitly provide the issuer asset-list page, independent reserve-report page, and issuer redemption page. The first-party fetcher remains responsible for same-site redirect checks, public-IP checks, response-size limits, and bounded HTML extraction.

The issuer page excerpt must contain the exact asset name, numeric chain ID, and exact token contract together in a bounded context. The reserve page must contain the same references and issuer/asset identity. Redemption text must mention the issuer, asset, and redemption. Report publication date, report-period end date, and provider name remain explicit caller-supplied metadata; this adapter does not guess dates or auditor identity.

Backing type defaults to UNKNOWN. This integration does not infer a backing category from marketing text, token symbol, or name.

All results remain unreviewed and qualification_usable=false. ASSESSMENT_SUPPORTED still means only that supplied excerpts passed consistency and freshness checks; it does not authenticate documents, auditors, reserves, solvency, or legal redemption rights. Missing pages remain incomplete/unknown, not rejected.
