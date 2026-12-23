# Stablecoin issuer, reserve and redemption evidence

This module validates caller-supplied public-source excerpts for one exact EVM asset. It is not a crawler, document authenticator, legal opinion, audit review, reserve verification, solvency assessment, or qualification engine.

## Required evidence

1. Issuer asset disclosure on a supplied issuer-controlled HTTPS domain, with issuer and asset names, exact numeric chain ID, exact 20-byte token contract, backing category claimed by the issuer, excerpt containing the exact asset name/chain/address, and timezone-aware observation time.
2. Independent reserve-report reference on a domain distinct from the issuer, matching issuer/asset/chain/contract references in the supplied excerpt, provider name, publication timestamp, and report-period end date. The period must be no more than 120 days old by default.
3. Redemption disclosure on the issuer domain matching the same issuer and asset, with an excerpt explicitly discussing redemption and an observation timestamp.

Issuer evidence expires after 365 days by default. Freshness limits can be configured within bounded ranges.

## States

- UNKNOWN: issuer identity is not established by supplied evidence or issuer disclosure is stale.
- INCOMPLETE_OR_STALE: issuer disclosure is current, but reserve evidence is missing/stale or redemption terms are missing.
- ASSESSMENT_SUPPORTED: supplied evidence passes exact-reference, source-domain, timestamp and freshness consistency checks.

ASSESSMENT_SUPPORTED is not VERIFIED. The checker does not download URLs, authenticate signatures, verify provider credentials, inspect audit scope, reconcile liabilities, or validate reserve custody. It always returns stablecoin_status_verified=false, reserves_verified=false, solvency_verified=false, and qualification_usable=false.

The classification field is only the backing category claimed in the issuer disclosure. It is not independently established. Missing or stale evidence is not proof of fraud. Contract-reported name and symbol are not used as asset identity. Outputs must not populate payment activity, payment volume, stablecoin status, or qualification metrics.

## Input limitations

The caller must establish the official issuer domain and obtain authentic excerpts. Exact strings in excerpts are consistency checks, not cryptographic or semantic verification. A separate-domain report reference is not proof that the report is independent in substance.
