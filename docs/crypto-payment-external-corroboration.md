# External Crypto Payments claim corroboration

The `research payment-corroborate` command inspects up to a bounded number of
already-linked public discovery articles for one company. It fetches each
article URL using the existing public-host, HTTPS, redirect, timeout and
response-size safeguards.

An article is assessed only if its fetched text explicitly contains the exact
multi-word company name or exact official domain, and the publisher host is
different from the company's recorded official domain. Numeric payment claims
are extracted with the same strict amount/unit parser used for first-party
claims. Exact amount and unit matches against stored first-party claims are
labelled as corroboration candidates.

Examples:

    python -m bd_master research COMPANY_ID payment-corroborate --max-articles 5
    python -m bd_master research COMPANY_ID payment-corroborate --max-articles 5 --persist
    python -m bd_master research COMPANY_ID payment-corroboration

The command is bounded to 1–20 linked articles. Persistence is opt-in and
idempotent, creates an audit event, and stores the full candidate separately.
All records remain `UNREVIEWED` and `qualification_usable=false`.

## Interpretation limits

- A different hostname does not establish editorial independence or rule out
  common ownership, syndication, affiliate relationships, or copied press releases.
- An exact company-name/domain mention is not proof the story is accurately
  attributed.
- An exact number and unit match is not sufficient to verify period, scope,
  methodology, currency, customer cohort, or whether the number is current.
- Non-matching external figures are retained as candidates, not silently
  reconciled or averaged.
- No external claim enters qualification evidence or commercial scoring.
