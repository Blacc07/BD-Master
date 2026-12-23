# Independent reserve-report page research

The independent report fetcher accepts one exact external URL and an expected hostname supplied by the caller. It is separate from same-site issuer research.

The fetcher is bounded to HTTPS on port 443, public DNS/IP space, a 12-second timeout, a 1 MB response cap, HTML content, and redirects that remain on the exact expected hostname. It does not crawl, search the web, follow external links, or fetch arbitrary off-domain candidates. PDFs and other document formats are not parsed.

The caller must provide the issuer name, exact asset name, chain ID, contract, provider name, publication timestamp, and reporting-period end. The provider and dates are not inferred from page copy. The fetched HTML must contain all four exact identity references in one bounded excerpt.

The output remains UNREVIEWED, is not persisted, and has qualification_usable=false. A different hostname is only a source-separation check; it does not prove auditor independence, provider identity, report authenticity, audit scope, or reserve balances. The candidate can be passed to the existing stablecoin evidence assessment, which itself remains non-qualifying and never verifies stablecoin status, reserves, solvency, or legal redemption rights.
