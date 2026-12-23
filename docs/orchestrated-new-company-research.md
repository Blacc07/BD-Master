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
