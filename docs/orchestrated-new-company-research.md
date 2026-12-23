# New-company discovery inside the autonomous cycle

The `run-cycle` command now includes a bounded new-company-domain discovery
stage. It scans stored unlinked RSS articles for explicit DNS-domain mentions,
excluding the article publisher and already registered company domains.

In dry-run mode, newly discovered in-memory RSS signals are also scanned. No
database writes are made and no homepage fetch is attempted for an unpersisted
candidate.

In persist mode:

1. RSS signals are stored using the existing idempotent discovery path.
2. Explicit unregistered domain mentions are stored as
   `DOMAIN_MENTION_CANDIDATE` records.
3. At most `--max-research-companies` candidate homepages are fetched during
   the cycle, using the existing HTTPS/public-IP/same-site/size/timeout guards.
4. Homepage text is stored only as an unreviewed observation.

Example:

    python -m bd_master run-cycle --persist --max-research-companies 10

This stage does not create company records, link or promote RSS signals, infer
company names from domains, treat homepage reachability as identity proof,
qualify leads, or send outreach. Domain mentions can refer to vendors, sources,
or unrelated entities; they are research candidates only. Human review and
verified company identity evidence remain necessary before a company record
can enter the qualification pipeline.

The cycle report includes candidate counts, persistence counts, homepage
fetch success/failure counts, and stage errors. Qualification remains explicitly
NOT_RUN until verified source-backed decision inputs are available.


## Structured company identity candidates

The bounded homepage fetcher also retains a small number of `application/ld+json`
blocks (up to 20 blocks, each bounded to 200 KB) and extracts explicit
Schema.org organization records. It accepts only organization-like types with
an explicit name and HTTPS `url` on the discovered domain. Person records,
external URLs, missing URLs, and malformed JSON are ignored.

These are first-party assertions, not independent proof. Persisted records live
in `new_company_identity_candidates` with immutable `UNREVIEWED` and
`qualification_usable=0` safeguards. The cycle reports candidate and persistence
counts but does not create company records automatically.

List candidates:

    python -m bd_master.new_company_research --db bd_master.sqlite3 --list-identities

Review candidates for one discovered domain:

    python -m bd_master.new_company_research --db bd_master.sqlite3 --list-identities --candidate-filter 12

An analyst can explicitly approve or reject one identity candidate:

    python -m bd_master.new_company_research --db bd_master.sqlite3 \
      --review-identity 7 --decision APPROVE_COMPANY_IDENTITY \
      --actor analyst --notes "Confirmed legal entity and official domain"

Approval creates a company shell, initializes its source pipeline opportunity as
`REVIEW_REQUIRED`, and links the source discovery signal to that company with
`PROMOTED_TO_COMPANY` state in one database transaction. The shell has no
qualification evidence, no qualification decision, and no submission. Rejection
creates no company and leaves the source signal unlinked. Each candidate receives
one append-only review decision; already-linked/dismissed signals and duplicate
domains are blocked. The company must still pass normal pipeline-specific
research, evidence, commercial metric and qualification gates.


## Homepage refresh policy

The autonomous cycle avoids fetching the same unreviewed candidate homepage every
day. After a successful persisted observation, subsequent research attempts are
skipped for seven days by default and the cycle reports
`new_company_homepage_refreshes_skipped`. This is a request-load safeguard, not
an identity or qualification signal.

An operator can override the cooldown for a one-off investigation:

    python -m bd_master.new_company_research 12 --db bd_master.sqlite3 \
      --persist --force-refresh

The standalone command accepts `--refresh-after-days` from 1 to 90. Failed
fetches are not treated as successful observations and therefore do not suppress
a later retry. The standard page-fetch limits and same-site/public-IP checks
remain in force.
