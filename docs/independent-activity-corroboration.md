# Independent activity corroboration candidates

After a discovery signal has been explicitly linked to a company through the
existing promotion workflow, run:

```bash
bd-master research COMPANY_ID corroborate-signals
bd-master research COMPANY_ID corroboration
```

The command classifies the linked RSS article's title and summary against
pipeline-specific activity phrases. It records the article URL, publisher
label, source domain, matched phrases, and the relationship to the official
company domain.

A different domain is only an external-domain candidate: it does not prove
different ownership, editorial independence, or that the article is actually
about the company. Entity attribution must be separately established. Articles
without explicit activity matches are retained as non-supporting observations.

All results remain `UNREVIEWED` and `qualification_usable=false`, in a table
separate from qualification evidence. The process does not change scores,
hard gates, or submissions.
