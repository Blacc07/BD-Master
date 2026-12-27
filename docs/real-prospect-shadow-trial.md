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
