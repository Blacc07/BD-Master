# Conservative source-independence assessment

BD Master must not equate a different hostname with independent corroboration.
A publisher may be affiliated with the company, repeat its own article, or
syndicate another publisher's copy.

The source-independence utility classifies only observable relationships:

| Status | Meaning |
|---|---|
| `SAME_COMPANY_DOMAIN` | Source is the recorded company domain or a subdomain. |
| `KNOWN_AFFILIATED_DOMAIN` | Source matches a configured affiliated domain. |
| `SAME_PUBLISHER_DOMAIN` | The publisher host already appears in prior candidate records. |
| `DUPLICATE_CONTENT_ACROSS_DOMAINS` | Exact normalized content fingerprint exists on another domain. |
| `DIFFERENT_DOMAIN_INDEPENDENCE_UNVERIFIED` | No obvious relationship was detected; independence is still unknown. |

Tracking parameters are removed from canonical source URLs. Exact text
fingerprints can detect copied or syndicated bodies, but not paraphrases.
Domain affiliation lists are only as complete as their maintained inputs.

## Qualification boundary

Every result has `independent_publisher_verified=false` and
`qualification_usable=false`. The assessment does not claim that an external
publisher is independent, does not establish the truth of an article, and does
not change a qualification decision, hard gate, commercial metric, score, or
submission. A human/source registry review and additional evidence are required
before an ownership or editorial-independence claim can be made.

This is provenance hygiene, not a substitute for source verification.
