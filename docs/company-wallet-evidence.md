# Company wallet attribution and payment-use evidence

This module validates candidate evidence from first-party company-controlled web domains. It deliberately does not assert cryptographic wallet ownership, actual customer payments, or merchant adoption.

## Wallet disclosure

`record_wallet_disclosure` requires:
- a previously established official company website URL;
- an HTTPS evidence page on that exact host or a subdomain;
- a page title, meaningful excerpt, and timezone-aware observation timestamp;
- an exact numeric EVM chain ID and 20-byte wallet address;
- the excerpt to contain the exact wallet address.

The result is `FIRST_PARTY_DISCLOSURE_CANDIDATE`, not verified ownership. A company can disclose a custodial, processor, omnibus, treasury, or third-party wallet; the excerpt may also be stale. The module cannot prove control of the private key, exclusivity, beneficial ownership, or current operational status.

## Crypto payment-use disclosure

`record_payment_use_disclosure` separately requires official-domain evidence whose excerpt explicitly connects crypto/stablecoins with payment acceptance or settlement. This lexical check is a conservative evidence filter, not an NLP verdict or proof the described feature is live. It returns `FIRST_PARTY_PAYMENT_CLAIM_CANDIDATE`.

Wallet attribution and payment-use disclosures are intentionally separate records. The latter is not automatically linked to a wallet. Both outputs are marked `qualification_usable: false`; they must not directly populate payment volume, customer adoption, or payment activity metrics.

## Next verification layers

Before company-level payment metrics can be used, the workflow still needs:
1. source freshness and current product availability checks;
2. corroboration of the exact chain/address relationship where available;
3. evidence that the wallet is used in the disclosed payment flow, not only treasury or settlement operations;
4. deduplicated transaction analysis and temporal patterns;
5. an explicit evidence model for distinguishing merchant receipts from transfers, exchange activity, bridges, payroll, incentives, and treasury movements.

No transaction signing, wallet connection, outreach, or automated qualification is performed by this module.
