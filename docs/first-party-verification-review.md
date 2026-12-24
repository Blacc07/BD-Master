# First-party verification review

First-party source verification checks whether a fresh page is on the company's
recorded official HTTPS domain, contains the exact recorded company name, and
contains explicit non-negated wording for pipeline-specific claims. It verifies
attribution and wording, not the truth of company marketing claims.

Every persisted assessment remains `UNREVIEWED` and non-qualifying until an
analyst makes a one-time decision. To inspect assessments:

    python -m bd_master first-party-verifications COMPANY_ID

To approve a verified assessment's complete set of claims as pipeline-scoped
evidence:

    python -m bd_master review-first-party-verification COMPANY_ID ASSESSMENT_ID --decision APPROVE_AS_EVIDENCE --reviewer analyst-id --confirm-source-identity --confirm-claim-attribution --notes "Official page and each claim checked"

The analyst must confirm both the official source/company identity and that
each selected excerpt refers to the company. The command rejects stale,
identity-unverified, cross-domain, malformed, unsupported, or metric-bearing
assessments. The source observation must be no more than 90 days old, and
each claim must retain the exact official URL, retrieval timestamp, excerpt,
pipeline, and source-reliability value.

Approval atomically creates one pipeline-scoped evidence row per verified
claim, an immutable review decision, and an audit event. It does not create
commercial metrics, infer ability to pay, calculate opportunity scores, or
submit a lead. Commercial metrics still require explicit reviewed values and
methods. The original assessment remains immutable and marked
`UNREVIEWED`; its listing shows the separate review decision.

To reject a candidate:

    python -m bd_master review-first-party-verification COMPANY_ID ASSESSMENT_ID --decision REJECT --reviewer analyst-id --notes "Source or claim not accepted"

Rejection creates only the immutable review/audit record. Each assessment can
receive only one decision. Corrections require a new page observation rather
than changing the assessment or its review history.

This is a controlled evidence-capture path, not a claim that first-party
disclosures are independently corroborated or necessarily true. The normal
qualification engine still requires all pipeline hard gates, fresh evidence,
reviewed commercial metrics, sufficient confidence, and configured score
thresholds. No outreach, trading, or payments are performed.
