# Automatic article-to-company identity candidates

Run the bounded local matching pass:

```bash
bd-master link-discovery-signals --db bd_master.sqlite3
bd-master identity-matches --db bd_master.sqlite3
```

The matcher checks unlinked RSS discovery signals against the companies already
registered in the database. It accepts only an exact mention of the registered
official hostname or an exact full multi-word company name in the article title
or summary. It does not use fuzzy matching, guessed aliases, embeddings, or
search-engine inference. Single-token names are deliberately ignored because
they are collision-prone.

If an exact company-name match maps to more than one registered company, each
candidate is marked `AMBIGUOUS_IDENTITY_CANDIDATE`. Exact domain matches are
marked `IDENTITY_MATCH_CANDIDATE`.

Candidates are stored separately from discovery-signal ownership, corroboration,
qualification evidence, and submissions. The process does not set
`discovery_signals.company_id`, promote a signal, create a company, or change
any score or hard gate. All records remain `UNREVIEWED` and
`qualification_usable=false`. An exact textual match still does not prove the
article is actually about the company.
