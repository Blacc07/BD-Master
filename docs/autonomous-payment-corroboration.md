# Autonomous Crypto Payments corroboration stage

The autonomous `run-cycle` now inspects a bounded number of public article URLs
from exact Crypto Payments identity-match candidates. It uses the existing
safe page fetcher and requires the fetched article itself to contain the exact
registered company name or official domain. The article publisher must be on
a different hostname/domain from the company's official website.

Explicit numeric payment claims are extracted and compared with stored
first-party numeric claims by claim type, normalized value, and unit. Matching
figures are labelled corroboration candidates only. The cycle reports candidate
and persistence counts separately.

Example:

    python -m bd_master run-cycle --pipeline crypto_payments --max-corroboration-articles 5
    python -m bd_master run-cycle --pipeline crypto_payments --max-corroboration-articles 5 --persist

The limit is 1–20 articles per company. Dry-run is the default. Persistence
requires `--persist` and stores candidates in the dedicated external
corroboration table with an audit event.

A different publisher domain does not prove independent ownership or editorial
independence. The article may be syndicated, affiliated, or repeating a company
press release. Even exact numeric matches remain UNREVIEWED and
`qualification_usable=false`. The cycle does not create qualification
evidence, commercial metrics, decisions, or internal submissions from these
claims.
