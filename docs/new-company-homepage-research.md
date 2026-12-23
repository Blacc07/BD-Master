# New-company homepage observations

After the domain-mention scanner creates an unreviewed candidate, this stage can
inspect that one candidate's HTTPS homepage using BD Master's existing first-party
fetch safeguards: public-IP checks, same-site redirect restrictions, a 12-second
timeout, and a 1 MB response limit.

Dry-run research:

    python -m bd_master.new_company_research 12 --db bd_master.sqlite3

Persist the fetched page as an unreviewed observation:

    python -m bd_master.new_company_research 12 --db bd_master.sqlite3 --persist

The candidate ID is the integer returned by the new-company candidate list.

A successful fetch proves only that the domain served a public page at retrieval
time. The page title and text are not proof that the article's mention belongs to
a particular legal entity. The observation is permanently marked UNREVIEWED and
qualification_usable=0. Fetch failures are reported and do not mean the candidate
is fraudulent or invalid.

This stage does not create company records, link signals, qualify prospects, send
outreach, trade, or move funds.
