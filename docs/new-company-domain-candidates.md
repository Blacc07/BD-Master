# New-company domain discovery candidates

BD Master can scan stored, unlinked RSS discovery signals for explicit DNS-domain
mentions in article titles and summaries. It excludes the article publisher's
domain and domains already recorded for registered companies.

A match is only a **domain mention candidate**. It is not proof that the domain
belongs to a company discussed in the article. The system does not infer a legal
company name, fetch the domain, create a company record, link/promote the signal,
or add qualification evidence.

## Usage

Dry-run first:

    python -m bd_master.new_company_discovery scan --db bd_master.sqlite3

Persist review-only candidates:

    python -m bd_master.new_company_discovery scan --db bd_master.sqlite3 --persist

Filter to one pipeline:

    python -m bd_master.new_company_discovery scan --pipeline crypto_payments --db bd_master.sqlite3

List persisted candidates:

    python -m bd_master.new_company_discovery list --db bd_master.sqlite3

The scanner only reads already stored HTTPS article records. Candidate persistence
is idempotent and audited. Every record is constrained to UNREVIEWED and
qualification_usable=0 in the SQLite schema. A reviewer must independently verify
company identity and official website before any company record can be created
through the existing promotion process.

This stage does not perform outreach, qualification, trading, or payments.
