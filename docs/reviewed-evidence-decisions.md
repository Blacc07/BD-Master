# Decisions from reviewed evidence

The `decide-reviewed` command bridges the existing reviewed-evidence store to
the deterministic qualification engine. It reads only records in the selected
company and pipeline's `evidence` table. RSS signals, identity/activity
candidates, first-party language assessments, and homepage observations are
not queried and cannot satisfy gates.

Identity is considered verified only when a stored
`company_identity_and_first_party_presence` evidence record points to the
recorded official HTTPS company domain. Pipeline hard checks require their
specific reviewed claim:

| Market Making & HFT | Required reviewed claim |
|---|---|
| Identity | `company_identity_and_first_party_presence` on official domain |
| Active market activity | `market_making_or_hft_activity` |
| Professional market presence | `institutional_or_professional_presence` |
| Commercial capacity | `commercial_capacity` |

| Crypto Payments | Required reviewed claim |
|---|---|
| Operational business | `operational_business` |
| Genuine payment use case | `crypto_payment_product_or_infrastructure` |
| Business / merchant focus | `business_customer_or_merchant_focus` |
| Commercial capacity | `commercial_capacity` |

Missing claims remain UNKNOWN; this adapter does not infer FAIL or fraud.
Commercial metric values and calculation methods must be supplied explicitly
in a JSON file. Every metric's source URL must already exist in the selected
pipeline's reviewed evidence records; the decision engine validates this
provenance. No score or metric is invented by this command.

Example:

    python -m bd_master decide-reviewed COMPANY_ID --pipeline market_making_hft --metrics metrics.json --db bd_master.sqlite3

The resulting immutable decision is saved. Only a decision that independently
passes identity, every hard gate, evidence-confidence and commercial thresholds
appears in internal submissions. This does not send messages or contact leads.
