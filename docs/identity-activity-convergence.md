# Identity and activity convergence candidates

Run after exact article identity candidate matching:

```bash
bd-master link-discovery-signals --db bd_master.sqlite3
bd-master corroborate-identity-matches --db bd_master.sqlite3
bd-master identity-activity-candidates --db bd_master.sqlite3
```

This layer considers only unambiguous exact identity candidates and applies the
existing pipeline-specific RSS activity phrase checks. It requires both an
identity text match and explicit activity language before emitting the positive
`IDENTITY_AND_ACTIVITY_CANDIDATE` status. No-activity and same-company-domain
results remain non-positive.

The result is not proof that the publisher is independent, that the article
refers to the named entity, or that the company currently operates the described
business. It is not qualification evidence and cannot alter hard gates, scores,
or submissions. Ambiguous identity candidates are excluded from convergence.
