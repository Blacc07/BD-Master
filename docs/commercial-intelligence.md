# Commercial intelligence: company activity and public contacts

## Purpose

This module supports BD Master's lead-generation workflow by researching a verified company's public operating activity, leadership and contact routes. It is not a procurement or buyer-intent discovery system.

## In-scope research

- Official first-party company, product, market, payment and leadership pages.
- Publicly disclosed founders, executives and service-relevant team roles.
- Public contact channels explicitly published by the company.
- Public GitHub repositories linked from a verified official homepage.
- Evidence-backed market, liquidity and payment-platform activity relevant to the owner's services.

## Commands

Research public people and service-relevant roles:

```bash
python -m bd_master commercial-intelligence research-people COMPANY_ID \
  --service hft-market-making
```

Discover public business contact routes from official company pages:

```bash
python -m bd_master commercial-intelligence contact-discover COMPANY_ID
```

Inspect public GitHub repositories linked from the verified official homepage:

```bash
python -m bd_master commercial-intelligence github-research COMPANY_ID
```

List the corresponding unreviewed research records with the `people-list`, `contact-list` and `github-list` commands.

## Evidence and safety

- A public role is not proof of decision authority.
- A contact channel is not consent to send automated messages.
- Search snippets and third-party profiles are discovery clues, not first-party company evidence.
- Keep exact source URLs, excerpts, timestamps and identity attribution.
- Do not guess email addresses, phone numbers or personal contact details.
- Do not crawl behind logins or bypass access controls.
- Findings remain unreviewed and do not change qualification unless admitted through the authenticated evidence-review workflow.
- No outreach is sent or scheduled.

## Explicitly out of scope

Procurement discovery, RFP/tender monitoring, vendor-selection tracking, external buyer mandates, buyer-intent scoring and outreach automation are not part of BD Master. The system identifies service fit from observable company, market and product activity instead.
