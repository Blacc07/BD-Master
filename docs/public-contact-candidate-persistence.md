# Public contact candidate persistence

The public people research command now persists extracted candidates by default:

```bash
python -m bd_master.research.people_discovery COMPANY_ID \
  --url "https://company.example/team" --db bd_master.sqlite3
```

Use `--no-persist` to run a one-off extraction without saving candidates.

Candidates are stored separately in `public_contact_candidates`, with the exact
official-page URL, retrieval timestamp, structured-data source type, and an
immutable `UNREVIEWED` status. Repeated discoveries for the same company,
name, role, and source URL are idempotent. New rows create audit events.

This is not the legacy verified-contact table and does not promote candidates
to verified contacts. A role title does not establish decision authority,
employment status, buying intent, or contactability. Emails are retained only
when explicitly present in the same public JSON-LD Person record. No guessed
addresses, profile crawling, qualification effect, or outreach is performed.
