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
5. Exact same-domain Schema.org Organization records are persisted as identity candidates. In persist mode, a single fresh, unambiguous identity candidate may create a minimal company shell in `REVIEW_REQUIRED` and link the source signal. The identity candidate remains unreviewed and non-qualifying.

Example:

    python -m bd_master run-cycle --persist --max-research-companies 10

This stage does not qualify leads, promote candidates into evidence, or send
outreach. Domain mentions can refer to vendors, sources, or unrelated entities;
they remain research candidates until a same-domain Organization identity is
found. Automatic shell creation is deliberately limited to one fresh,
unambiguous structured identity candidate with no existing domain/name
collision. A shell starts `REVIEW_REQUIRED` with score zero; it has no evidence,
metrics, decision, contacts or submission. All qualification gates remain
unmet until the normal pipeline research and evidence workflow completes.

The cycle report includes candidate counts, persistence counts, auto-onboarded
shell counts, blocked-identity counts, homepage fetch success/failure counts,
and stage errors. Qualification remains explicitly NOT_RUN until reviewed,
source-backed decision inputs are available. Use
`--disable-auto-onboard-verified-identities` to keep all identity candidates
unreviewed without creating shells for an exceptional run.


## Structured company identity candidates

The bounded homepage fetcher also retains a small number of `application/ld+json`
blocks (up to 20 blocks, each bounded to 200 KB) and extracts explicit
Schema.org organization records. It accepts only organization-like types with
an explicit name and HTTPS `url` on the discovered domain. Person records,
external URLs, missing URLs, and malformed JSON are ignored.

These are first-party assertions, not independent proof. Persisted records live
in `new_company_identity_candidates` with immutable `UNREVIEWED` and
`qualification_usable=0` safeguards. In persist mode, the cycle can create a
separate immutable `new_company_identity_onboardings` record when exactly one
fresh identity candidate passes the same-domain, standard-HTTPS, source-age,
organization-type, signal-state, domain-deduplication and name-collision checks.
The company shell is created as `REVIEW_REQUIRED`; the identity candidate itself
remains unreviewed.

List candidates:

    python -m bd_master.new_company_research --db bd_master.sqlite3 --list-identities

Review candidates for one discovered domain:

    python -m bd_master.new_company_research --db bd_master.sqlite3 --list-identities --candidate-filter 12

An analyst can explicitly approve or reject one identity candidate:

    python -m bd_master.new_company_research --db bd_master.sqlite3 \
      --review-identity 7 --decision APPROVE_COMPANY_IDENTITY \
      --actor analyst --notes "Confirmed legal entity and official domain"

Manual approval remains available for exceptions and confirms an already
auto-onboarded shell without creating a duplicate. If the candidate was not
auto-onboarded, manual approval creates the shell and links the source signal in
one database transaction. Manual rejection of an auto-onboarded shell marks its
pipeline opportunity `REJECTED`; it does not delete the company or audit history.
Each candidate receives at most one append-only analyst decision. The company
must still pass normal pipeline-specific research, evidence, commercial metric
and qualification gates.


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
