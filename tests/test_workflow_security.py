from pathlib import Path


def test_daily_discovery_is_bound_to_protected_main_environment():
    workflow = Path(".github/workflows/daily-discovery.yml").read_text()
    assert "permissions:\n  contents: read" in workflow
    assert "    permissions:\n      contents: write" in workflow
    assert "if: github.ref == 'refs/heads/main'" in workflow
    assert "name: production-state" in workflow
    assert "ref: main" in workflow
    assert workflow.count("secrets.BD_MASTER_PRODUCTION_STATE_KEY") == 3
    assert "secrets.BD_MASTER_STATE_KEY" not in workflow
    assert "github.ref_name" not in workflow
    assert "workflow_dispatch:" in workflow
    assert "schedule:" not in workflow
    assert "cron: '17 6 * * *'" not in workflow


def test_daily_discovery_removes_temporary_encryption_key_files():
    workflow = Path(".github/workflows/daily-discovery.yml").read_text()
    persistence = workflow.split("Encrypt and persist SQLite state on encrypted state branch", 1)[1]
    assert 'trap \'rm -f "$RUNNER_TEMP/bd-master-state.key"\' EXIT' not in persistence
    assert 'trap cleanup EXIT' in persistence
    assert 'rm -f "$plaintext" "$verified" "$encrypted" "$keyfile"' in persistence


def test_daily_discovery_defines_and_cleans_encrypted_state_temp_files():
    workflow = Path(".github/workflows/daily-discovery.yml").read_text()
    assert 'plaintext="$RUNNER_TEMP/bd_master.sqlite3"' in workflow
    assert 'verified="$RUNNER_TEMP/bd_master.sqlite3.verify"' in workflow
    assert 'encrypted="$RUNNER_TEMP/bd_master.sqlite3.gpg"' in workflow
    assert 'keyfile="$RUNNER_TEMP/bd-master-state.key"' in workflow
    assert 'trap cleanup EXIT' in workflow
    assert 'rm -f "$plaintext" "$verified" "$encrypted" "$keyfile"' in workflow
    assert workflow.index("git push origin HEAD:refs/heads/bd-master-state") < workflow.index("name: Encrypt lead and readiness reports for public-repository storage")


def test_live_smoke_remains_manual_and_read_only():
    workflow = Path(".github/workflows/live-smoke.yml").read_text()
    assert "workflow_dispatch:" in workflow
    assert "schedule:" not in workflow
    assert "--autonomous" not in workflow
    assert "include_geckoterminal:" in workflow
    # The bounded GeckoTerminal technical smoke is enabled by default; commercial approval remains a separate release gate.
    assert "default: true" in workflow
    gecko_smoke = workflow.split("Smoke-test bounded GeckoTerminal", 1)[1]
    assert "if: inputs.include_geckoterminal == true" in gecko_smoke
    # Persistence is permitted only in the explicitly isolated, disposable
    # temporary SQLite smoke database; production state is never mounted.
    domain_smoke = workflow.split(
        "Smoke-test free company-domain discovery and first-party research", 1
    )[1]
    assert 'db="$RUNNER_TEMP/bd-master-domain-smoke.sqlite3"' in domain_smoke
    assert '--db "$db"' in domain_smoke
    assert "--persist" in domain_smoke
    assert 'trap cleanup EXIT' in domain_smoke
    assert 'rm -f "$db" "$db-wal" "$db-shm"' in domain_smoke
    setup_python = workflow.index("actions/setup-python@")
    feed_check = workflow.index("Validate live public RSS and Atom feeds")
    assert setup_python < feed_check
    assert 'db="$RUNNER_TEMP/bd-master-live-smoke.sqlite3"' in workflow
    assert "set -euo pipefail" in workflow
    assert "trap cleanup EXIT" in workflow
    assert '2>&1' in workflow
    assert 'rm -f "$report" "$db" "$db-wal" "$db-shm"' in workflow


def test_feed_health_remains_manual_only():
    workflow = Path(".github/workflows/feed-health.yml").read_text()
    assert "workflow_dispatch:" in workflow
    assert "schedule:" not in workflow

def test_audit_outbox_delivery_is_manual_main_only_and_cross_account():
    workflow = Path(".github/workflows/audit-outbox-delivery.yml").read_text()
    assert "workflow_dispatch:" in workflow
    assert "schedule:" not in workflow
    assert "if: github.ref == 'refs/heads/main'" in workflow
    assert "name: production-state" in workflow
    assert "id-token: write" in workflow
    assert "aws-actions/configure-aws-credentials@789683517d297d8e6dae7a179e3ab5483a61a739" in workflow
    assert "BD_MASTER_AUDIT_BUCKET_OWNER_ACCOUNT_ID" in workflow
    assert "BD_MASTER_AUDIT_KMS_KEY_ARN" in workflow
    assert "BD_MASTER_PRODUCTION_STATE_KEY" in workflow
    assert "audit-outbox-deliver" in workflow
    assert "bd-master-daily-discovery" in workflow




def test_daily_discovery_restores_state_with_defined_encryption_keyfile():
    workflow = Path(".github/workflows/daily-discovery.yml").read_text()
    restore = workflow.split("Restore encrypted SQLite state", 1)[1].split(
        "Verify restored SQLite state before use", 1
    )[0]
    assert "set -euo pipefail" in restore
    assert 'keyfile="$RUNNER_TEMP/bd-master-state.key"' in restore
    assert 'encrypted="$RUNNER_TEMP/bd-master-state.gpg"' in restore
    assert 'printf \'%s\' "$BD_MASTER_PRODUCTION_STATE_KEY" > "$keyfile"' in restore
    assert '--passphrase-file "$keyfile"' in restore
    assert 'git show origin/bd-master-state:bd_master.sqlite3.gpg > "$encrypted"' in restore
    assert 'state_paths="$(git ls-tree -r --name-only origin/bd-master-state)"' in restore
    assert 'state_paths" != "bd_master.sqlite3.gpg"' in restore
    assert 'state_metadata=' in restore
    assert '100644 blob' in restore
    assert 'trap cleanup EXIT' in restore
    assert 'rm -f "$keyfile" "$encrypted"' in restore


def test_daily_discovery_is_safe_for_public_repository_artifacts():
    workflow = Path(".github/workflows/daily-discovery.yml").read_text()
    assert "Require private repository before handling lead reports" not in workflow
    assert "BD_MASTER_REPORT_ENCRYPTION_KEY" in workflow
    assert "Validate all production secrets before any discovery or state mutation" in workflow
    assert "python scripts/validate_production_secrets.py" in workflow
    assert "BD_MASTER_PRODUCTION_STATE_KEY: ${{ secrets.BD_MASTER_PRODUCTION_STATE_KEY }}" in workflow
    assert "BD_MASTER_REPORT_ENCRYPTION_KEY: ${{ secrets.BD_MASTER_REPORT_ENCRYPTION_KEY }}" in workflow
    assert "BD_MASTER_ANALYST_KEY: ${{ secrets.BD_MASTER_ANALYST_KEY }}" in workflow
    preflight = workflow.index("Validate all production secrets before any discovery or state mutation")
    setup_python = workflow.index("actions/setup-python@")
    restore = workflow.index("Restore encrypted SQLite state")
    assert setup_python < preflight < restore
    assert "Encrypt lead and readiness reports for public-repository storage" in workflow
    assert "bd-master-encrypted-lead-reports" in workflow
    assert "bd-master-reports.tar.gz.gpg" in workflow
    assert '[ -L "data/$report" ]' in workflow
    assert '[ ! -s "data/$report" ]' in workflow
    assert "Required lead report is missing, empty, or not a regular file" in workflow
    assert "tee data/autonomous-run-report.json" not in workflow
    assert "tee data/service-prospects-run-report.json" not in workflow
    assert "cat data/autonomous-run-report.json" not in workflow
    assert '2> "$RUNNER_TEMP/autonomous-run.stderr"' in workflow
    assert "summarize_autonomous_errors.py data/autonomous-run-report.json" in workflow
    assert "raw diagnostics remain private" in workflow
    assert "cat data/autonomous-run-report.json" not in workflow
    assert '2> "$RUNNER_TEMP/service-prospects-run.stderr"' in workflow
    assert "portfolio-readiness.stderr" in workflow
    encryption = workflow.index("Encrypt lead and readiness reports for public-repository storage")
    artifact = workflow.index("Publish encrypted lead report artifact")
    assert encryption < artifact
    assert 'rm -f data/portfolio-readiness.json data/service-prospects.csv' in workflow
    assert "path: |" not in workflow[artifact:]


def test_audit_delivery_supports_public_repository_without_exposing_event_reports():
    workflow = Path(".github/workflows/audit-outbox-delivery.yml").read_text()
    assert "workflow_dispatch:" in workflow
    assert "schedule:" not in workflow
    assert "Require private repository before handling audit reports" not in workflow
    assert "github.event.repository.private" not in workflow
    assert "Make this repository private before running delivery." not in workflow
    assert "audit-outbox-deliver" in workflow
    assert ' > "$RUNNER_TEMP/audit-delivery-report.json"' in workflow
    assert "tee data/audit-delivery-report.json" not in workflow
    assert "Publish audit delivery report artifact" not in workflow
    assert "actions/upload-artifact@b7c566a772e6b6bfb58ed0dc250532a479d7789f" not in workflow
    assert "event details remain in encrypted state and the independent audit sink" in workflow
    setup_python = workflow.index("actions/setup-python@")
    restore = workflow.index("Restore encrypted production state")
    deliver = workflow.index("Deliver audit outbox and require verified acknowledgements")
    persist = workflow.index("Encrypt, verify, and persist updated state")
    assert setup_python < restore < deliver < persist

def test_restore_drill_uses_production_restore_command_and_is_main_only():
    workflow = Path(".github/workflows/restore-drill.yml").read_text()
    assert "workflow_dispatch:" in workflow
    assert "schedule:" not in workflow
    assert "if: github.ref == 'refs/heads/main'" in workflow
    assert "name: production-state" in workflow
    assert "secrets.BD_MASTER_PRODUCTION_STATE_KEY" in workflow
    assert 'git ls-tree -r --name-only origin/bd-master-state' in workflow
    assert "state_files" in workflow
    assert "state_entry=" in workflow
    assert "state_metadata=" in workflow
    assert "100644" in workflow
    assert "blob" in workflow
    assert "BD_MASTER_BACKUP_PASSPHRASE" in workflow
    assert "python -m bd_master db-restore" in workflow
    assert "python scripts/verify_sqlite_state.py \"$restored_db\"" in workflow
    assert 'cmp "$source_db" "$restored_db"' in workflow
    assert "deliberately incorrect restore-drill key" in workflow
    assert 'if [ -e "$wrong_target" ]; then' in workflow
    assert 'trap cleanup EXIT' in workflow
    assert 'cp "$source_db" "$restored_db"' not in workflow


def test_production_state_writers_are_serialized_and_time_bounded():
    daily = Path(".github/workflows/daily-discovery.yml").read_text()
    audit = Path(".github/workflows/audit-outbox-delivery.yml").read_text()
    assert "timeout-minutes: 45" in daily
    assert "timeout-minutes: 15" in audit
    assert "group: bd-master-daily-discovery" in daily
    assert "group: bd-master-daily-discovery" in audit
    assert "cancel-in-progress: false" in daily
    assert "cancel-in-progress: false" in audit


def test_zero_budget_batch_release_defers_hosted_reviewer_api_and_paid_services():
    readme = Path("README.md").read_text()
    operating_model = Path("docs/zero-budget-operating-model.md").read_text()
    owner_handoff = Path("docs/production-owner-handoff.md").read_text()
    assert "manually dispatched batch application" in readme
    assert "not an always-on SaaS service" in operating_model
    assert "VPS" in operating_model
    assert "BD_REVIEW_API_ENABLED must remain false" in owner_handoff
    assert "Entra and TLS-host requirements" in owner_handoff
    assert "SQLite remains the operational database" in owner_handoff
    assert "encrypted offline copies" in owner_handoff
    assert "no outreach" in owner_handoff


def test_first_release_workflows_remain_manual_and_schedules_disabled():
    for name in (
        "daily-discovery.yml",
        "restore-drill.yml",
        "live-smoke.yml",
        "feed-health.yml",
    ):
        workflow = Path(".github/workflows", name).read_text()
        assert "workflow_dispatch:" in workflow
        assert "schedule:" not in workflow



def test_daily_discovery_runs_free_domain_prospecting_and_encrypts_its_reports():
    workflow = Path(".github/workflows/daily-discovery.yml").read_text()
    discovery = workflow.index("Discover new company domains and build HFT/liquidity/payment prospects")
    services = workflow.index("Build and persist service-specific prospect opportunities")
    assert discovery < services
    stage = workflow[discovery:services]
    assert "research-discovered-company-domains" in stage
    assert "--web-search" in stage
    assert "--persist" in stage
    assert "--max-queries 6" in stage
    assert "--search-results-per-query 10" in stage
    assert "--limit 50" in stage
    assert "discovered-domain-prospects.json" in stage
    assert "discovered-domain-prospects.csv" in stage

    encryption = workflow.split("Encrypt lead and readiness reports for public-repository storage", 1)[1]
    for report in (
        "discovered-domain-prospects.json",
        "discovered-domain-prospects.csv",
        "discovered-domain-run-report.json",
    ):
        assert report in encryption
    assert "discovered-domain-prospects.json" in workflow.split("tar -czf", 1)[1]
    assert "discovered-domain-prospects.csv" in workflow.split("tar -czf", 1)[1]
    assert "discovered-domain-prospects.json" in workflow.split("Remove encrypted report bundle", 1)[0]



def test_live_smoke_exercises_bounded_free_company_domain_discovery_without_qualification():
    workflow = Path(".github/workflows/live-smoke.yml").read_text()
    assert "Smoke-test free company-domain discovery and first-party research" in workflow
    stage = workflow.split(
        "Smoke-test free company-domain discovery and first-party research", 1
    )[1]
    for required in (
        "research-discovered-company-domains",
        "--max-queries 6",
        "--search-results-per-query 3",
        "--limit 3",
        "--pipeline market_making_hft",
        "--pipeline crypto_payments",
        "bd-master-payment-domain-smoke.json",
        'item.get("pipeline") == "crypto_payments"',
        'item.get("source_pipeline") == "crypto_payments"',
        'item.get("source_pipeline") == "market_making_hft"',
        "--web-search",
        "--persist",
        "outreach_sent",
        'report.get("qualification_effect") == "NONE"',
        'report.get("outreach_sent") is False',
    ):
        assert required in stage


def test_live_smoke_checks_dex_profile_discovery_for_all_priority_networks():
    workflow = Path(".github/workflows/live-smoke.yml").read_text()
    assert "workflow_dispatch:" in workflow
    assert "schedule:" not in workflow
    assert "Validate live DEX profile discovery across the 13 priority networks" in workflow
    assert "python -m bd_master multichain discover" in workflow
    for network_id in (
        "eip155:1", "solana", "eip155:56", "eip155:8453", "eip155:42161",
        "eip155:137", "tron", "eip155:43114", "ton", "sui", "aptos",
        "eip155:10", "hyperliquid",
    ):
        assert network_id in workflow
    assert "--profiles-only" in workflow
    assert "GITHUB_STEP_SUMMARY" in workflow
    assert "Promotional/profile visibility is not proof of company identity or service fit" in workflow
    assert "A zero count means no candidate appeared" in workflow


def test_live_smoke_checks_bounded_geckoterminal_pool_discovery_without_buyer_inference():
    workflow = Path(".github/workflows/live-smoke.yml").read_text()
    assert "workflow_dispatch:" in workflow
    assert "schedule:" not in workflow
    assert "Smoke-test bounded GeckoTerminal new/trending pool discovery" in workflow
    assert "python -m bd_master multichain pool-discover" in workflow
    assert "--max-networks 3" in workflow
    assert 'item.get("qualification_status") == "REVIEW_REQUIRED"' in workflow



def test_daily_discovery_integrates_bounded_token_and_multichain_research_without_paid_sources():
    workflow = Path(".github/workflows/daily-discovery.yml").read_text()
    token_stage = workflow.split(
        "Discover multi-source tokens and verify token-to-company relationships", 1
    )[1].split(
        "Research exact-address multichain markets and export review-only dossiers", 1
    )[0]
    assert "python -m bd_master token-discovery" in token_stage
    assert "--gecko-pages 0" in token_stage
    assert "--max-attribution-seeds 20" in token_stage
    assert "--max-dex-market-candidates 20" in token_stage
    assert "--skip-dex-market-research" not in token_stage
    assert "--cex-orderbooks" in token_stage
    assert "--company-contacts" in token_stage
    assert "--persist" in token_stage
    assert "--fail-on-source-error" not in token_stage
    assert "> data/token-discovery-run-report.json" in token_stage
    assert "data/token-company-research.json" in token_stage
    assert "data/token-company-prospects.csv" in token_stage

    multichain_stage = workflow.split(
        "Research exact-address multichain markets and export review-only dossiers", 1
    )[1].split("Discover new company domains", 1)[0]
    assert "python -m bd_master multichain research" in multichain_stage
    assert "--max-candidates 10" in multichain_stage
    assert "--export-dossiers-jsonl data/multichain-prospect-dossiers.jsonl" in multichain_stage
    assert "if ! python -m bd_master multichain research" in multichain_stage
    assert "MULTICHAIN_RESEARCH_UNAVAILABLE" in multichain_stage
    assert "MULTICHAIN_RESEARCH_EMPTY" in multichain_stage
    for network in (
        "eip155:1", "solana", "eip155:56", "eip155:8453", "eip155:42161",
        "eip155:137", "tron", "eip155:43114", "ton", "sui", "aptos",
        "eip155:10", "hyperliquid",
    ):
        assert network in multichain_stage

    assert "--enable-cmc-api" not in workflow
    assert "--enable-dextools-api" not in workflow
    assert "CMC_API_KEY" not in workflow
    assert "DEXTOOLS_API_KEY" not in workflow

    encryption = workflow.split(
        "Encrypt lead and readiness reports for public-repository storage", 1
    )[1]
    for report in (
        "token-company-research.json",
        "token-company-prospects.csv",
        "token-discovery-run-report.json",
        "multichain-prospect-dossiers.jsonl",
        "multichain-run-report.json",
    ):
        assert report in encryption


def test_pull_request_test_runs_cancel_superseded_runs_for_same_pr():
    workflow = Path(".github/workflows/tests.yml").read_text()
    assert "group: bd-master-tests-${{ github.event.pull_request.number || github.ref }}" in workflow
    assert "cancel-in-progress: true" in workflow
