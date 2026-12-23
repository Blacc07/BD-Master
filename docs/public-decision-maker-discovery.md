# Public decision-maker discovery

For a company whose official website is already recorded, the module can inspect one exact team or leadership page and extract explicit schema.org \`Person\` JSON-LD records.

\`\`\`bash
python -m bd_master.research.people_discovery COMPANY_ID \\
  --url "https://example.com/team" --db bd_master.sqlite3
\`\`\`

Only records containing both a public name and \`jobTitle\` are returned. An email is retained only if it appears explicitly in that same JSON-LD record. The module does not infer seniority, decision authority, employment status, or email formats, and it does not crawl linked profiles or social networks.

Results are unreviewed candidates, not persisted contacts, not qualification evidence, and not outreach targets. The link-discovery stage does not fetch the candidate pages or crawl beyond the single homepage. A later controlled workflow can let the existing contact repository save an explicitly confirmed name, role, source URL, and optional explicitly published email. No automated messaging is performed.
