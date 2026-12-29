# Real-prospect shadow-mode acceptance trial

This runbook describes the final evidence-based acceptance trial. It is not a
substitute for running the trial with actual public prospects after the
required pull requests are integrated into `main`.

## Preconditions

- Integrate and validate the required PR dependency chains on `main`.
- Keep production schedules disabled. Public-repository operation is supported: use the ciphertext-only report/state workflow, keep all three distinct high-entropy keys in the `production-state` environment restricted to `main`, and never expose plaintext prospect output in logs or artifacts.
- Configure and verify the encrypted-state secret and restore procedure.
- Run the manual live public-source smoke test successfully.
- Use an isolated trial database copied from a verified backup. Do not risk
  the only production-state copy during acceptance.
- Select four genuine, currently operating prospects, one for each opportunity type: HFT, Market Making, CEX/DEX Liquidity Management and Crypto Payment Infrastructure. HFT and Market Making share the `market_making_hft` pipeline but must be tested as distinct opportunity records. Record the exact
  public source URLs and retrieval/publication timestamps. Do not use synthetic
  companies, invented facts, guessed contacts, or unsupported aliases.

## Trial procedure

1. Run discovery in dry-run mode and preserve the output as the discovery
   baseline. Repeat with persistence only after checking the source feed and
   candidate deduplication behavior.
2. For each prospect, verify the legal/operating entity and exact official
   HTTPS domain. Do not treat an article mention, token symbol, wallet, or
   similarly named entity as sufficient identity proof.
3. Fetch only bounded, relevant official pages and the already-linked external
   sources. Preserve exact excerpts, source URLs, publication/retrieval times,
   source relationships, and any uncertainty.
4. Review each source claim explicitly. First-party statements must remain
   attributed as company disclosures; external publisher independence must be
   checked rather than inferred from a different hostname.
5. Confirm every pipeline hard gate independently. Unknown or missing evidence
   must remain unresolved/excluded; it is not proof of fraud. Definitive
   invalidity or a definitive hard-gate failure may be rejected.
6. Enter only supported commercial metric scores, with reviewer-authored
   methods, source provenance, confidence and observation timestamps. Never
   derive a 0–100 score directly from a raw financial or exchange number.
7. Run qualification for both pipelines. Confirm that each decision uses only
   its own pipeline's evidence and metrics, applies freshness and confidence
   thresholds, and records a complete explanation and audit trail.
8. Inspect internal submission records and CSV exports. Verify that only
   eligible decisions are submitted, duplicates are suppressed, and decision
   changes correctly remove or supersede ineligible submissions.
9. Confirm that no email, message, trading order, payment, or other external
   action was initiated. This trial ends at internal lead submission.

## Required evidence to retain

For each of the four opportunity types, record:

- Company identity and official-domain verification.
- Every hard-gate result, source excerpt, URL and timestamp.
- Commercial metric values, scoring method, source URL, confidence and reviewer.
- Evidence-confidence calculation and source-domain breadth.
- Dedupe result and any unresolved identity/source relationship.
- Qualification decision, reason codes, opportunity score and audit IDs.
- Internal submission result and exported-row reconciliation.
- CI run, application commit, database integrity result and backup identifier.

## Pass/fail rules

The trial passes only if all four real opportunity types are processed without cross-service or cross-pipeline
contamination, unsupported evidence, stale-source acceptance, duplicate
submission, silent processing errors, or external actions. All hard gates,
commercial metric requirements, evidence-confidence limits and qualification
thresholds must be met as configured.

A prospect that does not qualify is not a system failure if the evidence is
insufficient or a hard gate definitively fails. The system must explain the
reason and fail closed. Do not lower thresholds to force a pass or replace a
failed real prospect with a synthetic fixture.

After the trial, run the full regression suite, verify the database and backup,
review logs/retries/errors, and preserve the trial report for release review.
Production schedules remain disabled until the repository owner explicitly
approves the release and the operational controls are verified.


## Current owner-authorized research intake — 29 December 2026

The owner explicitly approved public-source research and internal shadow qualification. This is not authorization for external outreach or commercial commitments.

Current strongest candidates and controls are documented in [target dossiers, sections 14–15](target-dossiers-2026-12-28.md):

- **Market making:** Lido DAO has a first-party, treasury-authorized contingent CEX market-making mandate with stated inventory and retainer caps; the mandate is conditional and provider selection/activation are not confirmed.
- **Market making:** SSV Network DIP-60 proposes an additional external market maker, 250,000 SSV inventory allocation and 12–18 month commercial agreement; approval, funding and provider-selection status require current confirmation.
- **DEX liquidity:** Livepeer's Arrakis/Uniswap v4 IDOL proposal is a historical pre-proposal with explicit external DEX liquidity-management scope; accessible evidence does not establish that it was approved or remains open, so it is stale and excluded from current qualified counts.
- **HFT:** Blue Coast's HFT desk leadership vacancy is internal build, and Raven's BD role is a market-making provider's customer-acquisition activity. Neither is an outsourced HFT buyer.
- **Crypto payments:** Fuze's Nigeria payment-network build and pawaPay's Head of Crypto role show internal product/partner sourcing, not an RFP for an external crypto-payment integration supplier. Visa's stablecoin platform is provider/channel activity.

**Trial result so far: PARTIAL / NOT PASSED.** We have multiple real, source-attributed signals and strong negative controls, but no verified external HFT procurement buyer, no currently open CEX/DEX managed-liquidity RFP, and no funded crypto-payment integration procurement buyer. A funded contingent market-making authorization is a qualified review candidate, not a signed contract. Do not lower thresholds or claim a four-service buyer pass. The final end-to-end software trial still requires the manual live-source smoke, isolated database execution, review/qualification/export reconciliation and retained run evidence after PR integration.
