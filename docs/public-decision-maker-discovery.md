# Public decision-maker discovery

For a company whose official website is already recorded, discover likely team and leadership page URLs from the homepage, then fetch one exact candidate page. Link discovery reads only the homepage and does not crawl candidate URLs.

```bash
# Discover same-site leadership/team page candidates from one homepage
python -m bd_master research COMPANY_ID discover-links --db bd_master.sqlite3

# Extract public Person JSON-LD from one selected official page (preview only)
python -m bd_master research COMPANY_ID people-fetch \
  --url "https://example.com/team" --db bd_master.sqlite3

# Persist extracted records to the separate unreviewed candidate table
python -m bd_master research COMPANY_ID people-fetch \
  --url "https://example.com/team" --persist --db bd_master.sqlite3

# List stored candidates and any recorded analyst decisions
python -m bd_master research COMPANY_ID people-candidates --db bd_master.sqlite3

# Review is performed through the authenticated reviewer API after
# Entra tenant/app configuration and reviewer provisioning. The legacy CLI
# actor-label mutation command is intentionally disabled.
```

Only records containing both a public name and `jobTitle` are returned. An email is retained only if it appears explicitly in that same JSON-LD record. The module does not infer seniority, decision authority, employment status, or email formats, and it does not crawl linked profiles or social networks.

With `--persist`, records are stored in `public_contact_candidates` with immutable `UNREVIEWED` and `qualification_effect=NONE` safeguards and an audit event. They are not inserted into the operational contacts table, are not qualification evidence, and are not outreach targets. Candidate persistence is idempotent. The explicit `contact review-candidate` command records one append-only analyst decision; only `APPROVE_AS_CONTACT` creates an operational contact, while `REJECT` leaves it out. Review decisions do not change qualification. No automated messaging is performed.


The `service-prospects --research-contacts` workflow can perform bounded candidate discovery automatically: for up to ten identity-verified service prospects per run, it fetches the official homepage, selects one same-site decision-maker/team page, extracts only explicit Person JSON-LD, and stores candidates as `UNREVIEWED` with no qualification effect. It skips companies that already have contacts or candidates. Pending candidates are visible on each matching service opportunity and in the CRM export, separately from approved contacts. Only the authenticated reviewer API can approve/reject them; a published title is not proof of buying authority.

Approved public contacts are included in the qualified internal submission records with a `decision_maker_count`. Companies can still qualify without a contact; the contact count is informational and never bypasses or weakens qualification gates.


Export the latest qualified internal submissions, including only explicitly approved public contacts:

```bash
python -m bd_master submissions --pipeline market_making_hft --export-csv exports/hft-qualified.csv
python -m bd_master submissions --pipeline crypto_payments --export-csv exports/payments-qualified.csv
```

The export contains company identity, pipeline, decision status, opportunity/evidence-confidence scores, evaluation timestamp, and the approved decision-maker records. It is an internal export only; it does not send email or messages.
