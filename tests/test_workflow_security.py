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
    assert '- cron: "17 6 * * *"' in workflow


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
    assert "--persist" not in workflow
    assert "--autonomous" not in workflow
    setup_python = workflow.index("actions/setup-python@v5")
    feed_check = workflow.index("Validate live public RSS and Atom feeds")
    assert setup_python < feed_check
    assert '"$RUNNER_TEMP/bd-master-live-smoke.sqlite3"' in workflow
    assert "Upload live-smoke report" not in workflow
    assert '2>&1' in workflow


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
    assert "aws-actions/configure-aws-credentials@v4" in workflow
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
    assert 'trap cleanup EXIT' in restore
    assert 'rm -f "$keyfile" "$encrypted"' in restore


def test_daily_discovery_is_safe_for_public_repository_artifacts():
    workflow = Path(".github/workflows/daily-discovery.yml").read_text()
    assert "Require private repository before handling lead reports" not in workflow
    assert "BD_MASTER_REPORT_ENCRYPTION_KEY" in workflow
    assert "Validate all production secrets before any discovery or state mutation" in workflow
    assert "State, report and analyst secrets must be three distinct values." in workflow
    assert 'case "$value" in' in workflow
    assert "BD_MASTER_PRODUCTION_STATE_KEY: ${{ secrets.BD_MASTER_PRODUCTION_STATE_KEY }}" in workflow
    assert "BD_MASTER_REPORT_ENCRYPTION_KEY: ${{ secrets.BD_MASTER_REPORT_ENCRYPTION_KEY }}" in workflow
    assert "BD_MASTER_ANALYST_KEY: ${{ secrets.BD_MASTER_ANALYST_KEY }}" in workflow
    preflight = workflow.index("Validate all production secrets before any discovery or state mutation")
    setup_python = workflow.index("actions/setup-python@v5")
    restore = workflow.index("Restore encrypted SQLite state")
    assert preflight < setup_python < restore
    assert 'state_files="$(git ls-tree --name-only origin/bd-master-state)"' in workflow
    assert 'if [ "$state_files" != "bd_master.sqlite3.gpg" ]; then' in workflow
    assert "Encrypt lead and readiness reports for public-repository storage" in workflow
    assert "bd-master-encrypted-lead-reports" in workflow
    assert "bd-master-reports.tar.gz.gpg" in workflow
    assert "tee data/autonomous-run-report.json" not in workflow
    assert "tee data/service-prospects-run-report.json" not in workflow
    assert '2> "$RUNNER_TEMP/autonomous-run.stderr"' in workflow
    assert '2> "$RUNNER_TEMP/service-prospects-run.stderr"' in workflow
    assert '2> "$RUNNER_TEMP/portfolio-readiness.stderr"' in workflow
    assert "cat data/autonomous-run-report.json" not in workflow
    encryption = workflow.index("Encrypt lead and readiness reports for public-repository storage")
    artifact = workflow.index("Publish encrypted lead report artifact")
    assert encryption < artifact
    assert 'rm -f data/portfolio-readiness.json data/service-prospects.csv' in workflow
    assert "path: |" not in workflow[artifact:]


def test_audit_delivery_requires_private_repository_for_audit_reports():
    workflow = Path(".github/workflows/audit-outbox-delivery.yml").read_text()
    assert "Require private repository before handling audit reports" in workflow
    assert 'REPOSITORY_PRIVATE: ${{ github.event.repository.private }}' in workflow
    assert 'if [ "$REPOSITORY_PRIVATE" != "true" ]; then' in workflow
    assert "Make this repository private before running delivery." in workflow
    privacy_guard = workflow.index("Require private repository before handling audit reports")
    setup_python = workflow.index("actions/setup-python@v5")
    restore = workflow.index("Restore encrypted production state")
    assert privacy_guard < setup_python < restore

def test_restore_drill_uses_production_restore_command_and_is_main_only():
    workflow = Path(".github/workflows/restore-drill.yml").read_text()
    assert "workflow_dispatch:" in workflow
    assert "schedule:" not in workflow
    assert "if: github.ref == 'refs/heads/main'" in workflow
    assert "name: production-state" in workflow
    assert "secrets.BD_MASTER_PRODUCTION_STATE_KEY" in workflow
    assert '[ "${#BD_MASTER_PRODUCTION_STATE_KEY}" -lt 32 ]' in workflow
    assert 'state_files="$(git ls-tree --name-only origin/bd-master-state)"' in workflow
    assert "BD_MASTER_BACKUP_PASSPHRASE" in workflow
    assert "python -m bd_master db-restore" in workflow
    assert "python scripts/verify_sqlite_state.py \"$restored_db\"" in workflow
    assert 'cmp "$source_db" "$restored_db"' in workflow
    assert "deliberately incorrect restore-drill key" in workflow
    assert 'if [ -e "$wrong_target" ]; then' in workflow
    assert 'trap cleanup EXIT' in workflow
    assert 'cp "$source_db" "$restored_db"' not in workflow
\\n'*|*    assert 'if [ "${#value}" -lt 32 ]; then' in workflow
    assert "BD_MASTER_PRODUCTION_STATE_KEY: ${{ secrets.BD_MASTER_PRODUCTION_STATE_KEY }}" in workflow
    assert "BD_MASTER_REPORT_ENCRYPTION_KEY: ${{ secrets.BD_MASTER_REPORT_ENCRYPTION_KEY }}" in workflow
    assert "BD_MASTER_ANALYST_KEY: ${{ secrets.BD_MASTER_ANALYST_KEY }}" in workflow
    preflight = workflow.index("Validate all production secrets before any discovery or state mutation")
    setup_python = workflow.index("actions/setup-python@v5")
    restore = workflow.index("Restore encrypted SQLite state")
    assert preflight < setup_python < restore
    assert 'state_files="$(git ls-tree --name-only origin/bd-master-state)"' in workflow
    assert 'if [ "$state_files" != "bd_master.sqlite3.gpg" ]; then' in workflow
    assert "Encrypt lead and readiness reports for public-repository storage" in workflow
    assert "bd-master-encrypted-lead-reports" in workflow
    assert "bd-master-reports.tar.gz.gpg" in workflow
    assert "tee data/autonomous-run-report.json" not in workflow
    assert "tee data/service-prospects-run-report.json" not in workflow
    assert '2> "$RUNNER_TEMP/autonomous-run.stderr"' in workflow
    assert '2> "$RUNNER_TEMP/service-prospects-run.stderr"' in workflow
    assert '2> "$RUNNER_TEMP/portfolio-readiness.stderr"' in workflow
    assert "cat data/autonomous-run-report.json" not in workflow
    encryption = workflow.index("Encrypt lead and readiness reports for public-repository storage")
    artifact = workflow.index("Publish encrypted lead report artifact")
    assert encryption < artifact
    assert 'rm -f data/portfolio-readiness.json data/service-prospects.csv' in workflow
    assert "path: |" not in workflow[artifact:]


def test_audit_delivery_requires_private_repository_for_audit_reports():
    workflow = Path(".github/workflows/audit-outbox-delivery.yml").read_text()
    assert "Require private repository before handling audit reports" in workflow
    assert 'REPOSITORY_PRIVATE: ${{ github.event.repository.private }}' in workflow
    assert 'if [ "$REPOSITORY_PRIVATE" != "true" ]; then' in workflow
    assert "Make this repository private before running delivery." in workflow
    privacy_guard = workflow.index("Require private repository before handling audit reports")
    setup_python = workflow.index("actions/setup-python@v5")
    restore = workflow.index("Restore encrypted production state")
    assert privacy_guard < setup_python < restore

def test_restore_drill_uses_production_restore_command_and_is_main_only():
    workflow = Path(".github/workflows/restore-drill.yml").read_text()
    assert "workflow_dispatch:" in workflow
    assert "schedule:" not in workflow
    assert "if: github.ref == 'refs/heads/main'" in workflow
    assert "name: production-state" in workflow
    assert "secrets.BD_MASTER_PRODUCTION_STATE_KEY" in workflow
    assert '[ "${#BD_MASTER_PRODUCTION_STATE_KEY}" -lt 32 ]' in workflow
    assert 'state_files="$(git ls-tree --name-only origin/bd-master-state)"' in workflow
    assert "BD_MASTER_BACKUP_PASSPHRASE" in workflow
    assert "python -m bd_master db-restore" in workflow
    assert "python scripts/verify_sqlite_state.py \"$restored_db\"" in workflow
    assert 'cmp "$source_db" "$restored_db"' in workflow
    assert "deliberately incorrect restore-drill key" in workflow
    assert 'if [ -e "$wrong_target" ]; then' in workflow
    assert 'trap cleanup EXIT' in workflow
    assert 'cp "$source_db" "$restored_db"' not in workflow
\\r'*)" in workflow
    assert 'if [ "${#value}" -lt 32 ]; then' in workflow
    assert "BD_MASTER_PRODUCTION_STATE_KEY: ${{ secrets.BD_MASTER_PRODUCTION_STATE_KEY }}" in workflow
    assert "BD_MASTER_REPORT_ENCRYPTION_KEY: ${{ secrets.BD_MASTER_REPORT_ENCRYPTION_KEY }}" in workflow
    assert "BD_MASTER_ANALYST_KEY: ${{ secrets.BD_MASTER_ANALYST_KEY }}" in workflow
    preflight = workflow.index("Validate all production secrets before any discovery or state mutation")
    setup_python = workflow.index("actions/setup-python@v5")
    restore = workflow.index("Restore encrypted SQLite state")
    assert preflight < setup_python < restore
    assert 'state_files="$(git ls-tree --name-only origin/bd-master-state)"' in workflow
    assert 'if [ "$state_files" != "bd_master.sqlite3.gpg" ]; then' in workflow
    assert "Encrypt lead and readiness reports for public-repository storage" in workflow
    assert "bd-master-encrypted-lead-reports" in workflow
    assert "bd-master-reports.tar.gz.gpg" in workflow
    assert "tee data/autonomous-run-report.json" not in workflow
    assert "tee data/service-prospects-run-report.json" not in workflow
    assert '2> "$RUNNER_TEMP/autonomous-run.stderr"' in workflow
    assert '2> "$RUNNER_TEMP/service-prospects-run.stderr"' in workflow
    assert '2> "$RUNNER_TEMP/portfolio-readiness.stderr"' in workflow
    assert "cat data/autonomous-run-report.json" not in workflow
    encryption = workflow.index("Encrypt lead and readiness reports for public-repository storage")
    artifact = workflow.index("Publish encrypted lead report artifact")
    assert encryption < artifact
    assert 'rm -f data/portfolio-readiness.json data/service-prospects.csv' in workflow
    assert "path: |" not in workflow[artifact:]


def test_audit_delivery_requires_private_repository_for_audit_reports():
    workflow = Path(".github/workflows/audit-outbox-delivery.yml").read_text()
    assert "Require private repository before handling audit reports" in workflow
    assert 'REPOSITORY_PRIVATE: ${{ github.event.repository.private }}' in workflow
    assert 'if [ "$REPOSITORY_PRIVATE" != "true" ]; then' in workflow
    assert "Make this repository private before running delivery." in workflow
    privacy_guard = workflow.index("Require private repository before handling audit reports")
    setup_python = workflow.index("actions/setup-python@v5")
    restore = workflow.index("Restore encrypted production state")
    assert privacy_guard < setup_python < restore

def test_restore_drill_uses_production_restore_command_and_is_main_only():
    workflow = Path(".github/workflows/restore-drill.yml").read_text()
    assert "workflow_dispatch:" in workflow
    assert "schedule:" not in workflow
    assert "if: github.ref == 'refs/heads/main'" in workflow
    assert "name: production-state" in workflow
    assert "secrets.BD_MASTER_PRODUCTION_STATE_KEY" in workflow
    assert '[ "${#BD_MASTER_PRODUCTION_STATE_KEY}" -lt 32 ]' in workflow
    assert 'state_files="$(git ls-tree --name-only origin/bd-master-state)"' in workflow
    assert "BD_MASTER_BACKUP_PASSPHRASE" in workflow
    assert "python -m bd_master db-restore" in workflow
    assert "python scripts/verify_sqlite_state.py \"$restored_db\"" in workflow
    assert 'cmp "$source_db" "$restored_db"' in workflow
    assert "deliberately incorrect restore-drill key" in workflow
    assert 'if [ -e "$wrong_target" ]; then' in workflow
    assert 'trap cleanup EXIT' in workflow
    assert 'cp "$source_db" "$restored_db"' not in workflow
\n'*|*
    assert "BD_MASTER_PRODUCTION_STATE_KEY: ${{ secrets.BD_MASTER_PRODUCTION_STATE_KEY }}" in workflow
    assert "BD_MASTER_REPORT_ENCRYPTION_KEY: ${{ secrets.BD_MASTER_REPORT_ENCRYPTION_KEY }}" in workflow
    assert "BD_MASTER_ANALYST_KEY: ${{ secrets.BD_MASTER_ANALYST_KEY }}" in workflow
    preflight = workflow.index("Validate all production secrets before any discovery or state mutation")
    setup_python = workflow.index("actions/setup-python@v5")
    restore = workflow.index("Restore encrypted SQLite state")
    assert preflight < setup_python < restore
    assert 'state_files="$(git ls-tree --name-only origin/bd-master-state)"' in workflow
    assert 'if [ "$state_files" != "bd_master.sqlite3.gpg" ]; then' in workflow
    assert "Encrypt lead and readiness reports for public-repository storage" in workflow
    assert "bd-master-encrypted-lead-reports" in workflow
    assert "bd-master-reports.tar.gz.gpg" in workflow
    assert "tee data/autonomous-run-report.json" not in workflow
    assert "tee data/service-prospects-run-report.json" not in workflow
    assert '2> "$RUNNER_TEMP/autonomous-run.stderr"' in workflow
    assert '2> "$RUNNER_TEMP/service-prospects-run.stderr"' in workflow
    assert '2> "$RUNNER_TEMP/portfolio-readiness.stderr"' in workflow
    assert "cat data/autonomous-run-report.json" not in workflow
    encryption = workflow.index("Encrypt lead and readiness reports for public-repository storage")
    artifact = workflow.index("Publish encrypted lead report artifact")
    assert encryption < artifact
    assert 'rm -f data/portfolio-readiness.json data/service-prospects.csv' in workflow
    assert "path: |" not in workflow[artifact:]


def test_audit_delivery_requires_private_repository_for_audit_reports():
    workflow = Path(".github/workflows/audit-outbox-delivery.yml").read_text()
    assert "Require private repository before handling audit reports" in workflow
    assert 'REPOSITORY_PRIVATE: ${{ github.event.repository.private }}' in workflow
    assert 'if [ "$REPOSITORY_PRIVATE" != "true" ]; then' in workflow
    assert "Make this repository private before running delivery." in workflow
    privacy_guard = workflow.index("Require private repository before handling audit reports")
    setup_python = workflow.index("actions/setup-python@v5")
    restore = workflow.index("Restore encrypted production state")
    assert privacy_guard < setup_python < restore

def test_restore_drill_uses_production_restore_command_and_is_main_only():
    workflow = Path(".github/workflows/restore-drill.yml").read_text()
    assert "workflow_dispatch:" in workflow
    assert "schedule:" not in workflow
    assert "if: github.ref == 'refs/heads/main'" in workflow
    assert "name: production-state" in workflow
    assert "secrets.BD_MASTER_PRODUCTION_STATE_KEY" in workflow
    assert '[ "${#BD_MASTER_PRODUCTION_STATE_KEY}" -lt 32 ]' in workflow
    assert 'state_files="$(git ls-tree --name-only origin/bd-master-state)"' in workflow
    assert "BD_MASTER_BACKUP_PASSPHRASE" in workflow
    assert "python -m bd_master db-restore" in workflow
    assert "python scripts/verify_sqlite_state.py \"$restored_db\"" in workflow
    assert 'cmp "$source_db" "$restored_db"' in workflow
    assert "deliberately incorrect restore-drill key" in workflow
    assert 'if [ -e "$wrong_target" ]; then' in workflow
    assert 'trap cleanup EXIT' in workflow
    assert 'cp "$source_db" "$restored_db"' not in workflow
\\n'*|*    assert 'if [ "${#value}" -lt 32 ]; then' in workflow
    assert "BD_MASTER_PRODUCTION_STATE_KEY: ${{ secrets.BD_MASTER_PRODUCTION_STATE_KEY }}" in workflow
    assert "BD_MASTER_REPORT_ENCRYPTION_KEY: ${{ secrets.BD_MASTER_REPORT_ENCRYPTION_KEY }}" in workflow
    assert "BD_MASTER_ANALYST_KEY: ${{ secrets.BD_MASTER_ANALYST_KEY }}" in workflow
    preflight = workflow.index("Validate all production secrets before any discovery or state mutation")
    setup_python = workflow.index("actions/setup-python@v5")
    restore = workflow.index("Restore encrypted SQLite state")
    assert preflight < setup_python < restore
    assert 'state_files="$(git ls-tree --name-only origin/bd-master-state)"' in workflow
    assert 'if [ "$state_files" != "bd_master.sqlite3.gpg" ]; then' in workflow
    assert "Encrypt lead and readiness reports for public-repository storage" in workflow
    assert "bd-master-encrypted-lead-reports" in workflow
    assert "bd-master-reports.tar.gz.gpg" in workflow
    assert "tee data/autonomous-run-report.json" not in workflow
    assert "tee data/service-prospects-run-report.json" not in workflow
    assert '2> "$RUNNER_TEMP/autonomous-run.stderr"' in workflow
    assert '2> "$RUNNER_TEMP/service-prospects-run.stderr"' in workflow
    assert '2> "$RUNNER_TEMP/portfolio-readiness.stderr"' in workflow
    assert "cat data/autonomous-run-report.json" not in workflow
    encryption = workflow.index("Encrypt lead and readiness reports for public-repository storage")
    artifact = workflow.index("Publish encrypted lead report artifact")
    assert encryption < artifact
    assert 'rm -f data/portfolio-readiness.json data/service-prospects.csv' in workflow
    assert "path: |" not in workflow[artifact:]


def test_audit_delivery_requires_private_repository_for_audit_reports():
    workflow = Path(".github/workflows/audit-outbox-delivery.yml").read_text()
    assert "Require private repository before handling audit reports" in workflow
    assert 'REPOSITORY_PRIVATE: ${{ github.event.repository.private }}' in workflow
    assert 'if [ "$REPOSITORY_PRIVATE" != "true" ]; then' in workflow
    assert "Make this repository private before running delivery." in workflow
    privacy_guard = workflow.index("Require private repository before handling audit reports")
    setup_python = workflow.index("actions/setup-python@v5")
    restore = workflow.index("Restore encrypted production state")
    assert privacy_guard < setup_python < restore

def test_restore_drill_uses_production_restore_command_and_is_main_only():
    workflow = Path(".github/workflows/restore-drill.yml").read_text()
    assert "workflow_dispatch:" in workflow
    assert "schedule:" not in workflow
    assert "if: github.ref == 'refs/heads/main'" in workflow
    assert "name: production-state" in workflow
    assert "secrets.BD_MASTER_PRODUCTION_STATE_KEY" in workflow
    assert '[ "${#BD_MASTER_PRODUCTION_STATE_KEY}" -lt 32 ]' in workflow
    assert 'state_files="$(git ls-tree --name-only origin/bd-master-state)"' in workflow
    assert "BD_MASTER_BACKUP_PASSPHRASE" in workflow
    assert "python -m bd_master db-restore" in workflow
    assert "python scripts/verify_sqlite_state.py \"$restored_db\"" in workflow
    assert 'cmp "$source_db" "$restored_db"' in workflow
    assert "deliberately incorrect restore-drill key" in workflow
    assert 'if [ -e "$wrong_target" ]; then' in workflow
    assert 'trap cleanup EXIT' in workflow
    assert 'cp "$source_db" "$restored_db"' not in workflow
\\r'*)" in workflow
    assert 'if [ "${#value}" -lt 32 ]; then' in workflow
    assert "BD_MASTER_PRODUCTION_STATE_KEY: ${{ secrets.BD_MASTER_PRODUCTION_STATE_KEY }}" in workflow
    assert "BD_MASTER_REPORT_ENCRYPTION_KEY: ${{ secrets.BD_MASTER_REPORT_ENCRYPTION_KEY }}" in workflow
    assert "BD_MASTER_ANALYST_KEY: ${{ secrets.BD_MASTER_ANALYST_KEY }}" in workflow
    preflight = workflow.index("Validate all production secrets before any discovery or state mutation")
    setup_python = workflow.index("actions/setup-python@v5")
    restore = workflow.index("Restore encrypted SQLite state")
    assert preflight < setup_python < restore
    assert 'state_files="$(git ls-tree --name-only origin/bd-master-state)"' in workflow
    assert 'if [ "$state_files" != "bd_master.sqlite3.gpg" ]; then' in workflow
    assert "Encrypt lead and readiness reports for public-repository storage" in workflow
    assert "bd-master-encrypted-lead-reports" in workflow
    assert "bd-master-reports.tar.gz.gpg" in workflow
    assert "tee data/autonomous-run-report.json" not in workflow
    assert "tee data/service-prospects-run-report.json" not in workflow
    assert '2> "$RUNNER_TEMP/autonomous-run.stderr"' in workflow
    assert '2> "$RUNNER_TEMP/service-prospects-run.stderr"' in workflow
    assert '2> "$RUNNER_TEMP/portfolio-readiness.stderr"' in workflow
    assert "cat data/autonomous-run-report.json" not in workflow
    encryption = workflow.index("Encrypt lead and readiness reports for public-repository storage")
    artifact = workflow.index("Publish encrypted lead report artifact")
    assert encryption < artifact
    assert 'rm -f data/portfolio-readiness.json data/service-prospects.csv' in workflow
    assert "path: |" not in workflow[artifact:]


def test_audit_delivery_requires_private_repository_for_audit_reports():
    workflow = Path(".github/workflows/audit-outbox-delivery.yml").read_text()
    assert "Require private repository before handling audit reports" in workflow
    assert 'REPOSITORY_PRIVATE: ${{ github.event.repository.private }}' in workflow
    assert 'if [ "$REPOSITORY_PRIVATE" != "true" ]; then' in workflow
    assert "Make this repository private before running delivery." in workflow
    privacy_guard = workflow.index("Require private repository before handling audit reports")
    setup_python = workflow.index("actions/setup-python@v5")
    restore = workflow.index("Restore encrypted production state")
    assert privacy_guard < setup_python < restore

def test_restore_drill_uses_production_restore_command_and_is_main_only():
    workflow = Path(".github/workflows/restore-drill.yml").read_text()
    assert "workflow_dispatch:" in workflow
    assert "schedule:" not in workflow
    assert "if: github.ref == 'refs/heads/main'" in workflow
    assert "name: production-state" in workflow
    assert "secrets.BD_MASTER_PRODUCTION_STATE_KEY" in workflow
    assert '[ "${#BD_MASTER_PRODUCTION_STATE_KEY}" -lt 32 ]' in workflow
    assert 'state_files="$(git ls-tree --name-only origin/bd-master-state)"' in workflow
    assert "BD_MASTER_BACKUP_PASSPHRASE" in workflow
    assert "python -m bd_master db-restore" in workflow
    assert "python scripts/verify_sqlite_state.py \"$restored_db\"" in workflow
    assert 'cmp "$source_db" "$restored_db"' in workflow
    assert "deliberately incorrect restore-drill key" in workflow
    assert 'if [ -e "$wrong_target" ]; then' in workflow
    assert 'trap cleanup EXIT' in workflow
    assert 'cp "$source_db" "$restored_db"' not in workflow
\r'*)" in workflow
    assert "BD_MASTER_PRODUCTION_STATE_KEY: ${{ secrets.BD_MASTER_PRODUCTION_STATE_KEY }}" in workflow
    assert "BD_MASTER_REPORT_ENCRYPTION_KEY: ${{ secrets.BD_MASTER_REPORT_ENCRYPTION_KEY }}" in workflow
    assert "BD_MASTER_ANALYST_KEY: ${{ secrets.BD_MASTER_ANALYST_KEY }}" in workflow
    preflight = workflow.index("Validate all production secrets before any discovery or state mutation")
    setup_python = workflow.index("actions/setup-python@v5")
    restore = workflow.index("Restore encrypted SQLite state")
    assert preflight < setup_python < restore
    assert 'state_files="$(git ls-tree --name-only origin/bd-master-state)"' in workflow
    assert 'if [ "$state_files" != "bd_master.sqlite3.gpg" ]; then' in workflow
    assert "Encrypt lead and readiness reports for public-repository storage" in workflow
    assert "bd-master-encrypted-lead-reports" in workflow
    assert "bd-master-reports.tar.gz.gpg" in workflow
    assert "tee data/autonomous-run-report.json" not in workflow
    assert "tee data/service-prospects-run-report.json" not in workflow
    assert '2> "$RUNNER_TEMP/autonomous-run.stderr"' in workflow
    assert '2> "$RUNNER_TEMP/service-prospects-run.stderr"' in workflow
    assert '2> "$RUNNER_TEMP/portfolio-readiness.stderr"' in workflow
    assert "cat data/autonomous-run-report.json" not in workflow
    encryption = workflow.index("Encrypt lead and readiness reports for public-repository storage")
    artifact = workflow.index("Publish encrypted lead report artifact")
    assert encryption < artifact
    assert 'rm -f data/portfolio-readiness.json data/service-prospects.csv' in workflow
    assert "path: |" not in workflow[artifact:]


def test_audit_delivery_requires_private_repository_for_audit_reports():
    workflow = Path(".github/workflows/audit-outbox-delivery.yml").read_text()
    assert "Require private repository before handling audit reports" in workflow
    assert 'REPOSITORY_PRIVATE: ${{ github.event.repository.private }}' in workflow
    assert 'if [ "$REPOSITORY_PRIVATE" != "true" ]; then' in workflow
    assert "Make this repository private before running delivery." in workflow
    privacy_guard = workflow.index("Require private repository before handling audit reports")
    setup_python = workflow.index("actions/setup-python@v5")
    restore = workflow.index("Restore encrypted production state")
    assert privacy_guard < setup_python < restore

def test_restore_drill_uses_production_restore_command_and_is_main_only():
    workflow = Path(".github/workflows/restore-drill.yml").read_text()
    assert "workflow_dispatch:" in workflow
    assert "schedule:" not in workflow
    assert "if: github.ref == 'refs/heads/main'" in workflow
    assert "name: production-state" in workflow
    assert "secrets.BD_MASTER_PRODUCTION_STATE_KEY" in workflow
    assert '[ "${#BD_MASTER_PRODUCTION_STATE_KEY}" -lt 32 ]' in workflow
    assert 'state_files="$(git ls-tree --name-only origin/bd-master-state)"' in workflow
    assert "BD_MASTER_BACKUP_PASSPHRASE" in workflow
    assert "python -m bd_master db-restore" in workflow
    assert "python scripts/verify_sqlite_state.py \"$restored_db\"" in workflow
    assert 'cmp "$source_db" "$restored_db"' in workflow
    assert "deliberately incorrect restore-drill key" in workflow
    assert 'if [ -e "$wrong_target" ]; then' in workflow
    assert 'trap cleanup EXIT' in workflow
    assert 'cp "$source_db" "$restored_db"' not in workflow
\\n'*|*    assert 'if [ "${#value}" -lt 32 ]; then' in workflow
    assert "BD_MASTER_PRODUCTION_STATE_KEY: ${{ secrets.BD_MASTER_PRODUCTION_STATE_KEY }}" in workflow
    assert "BD_MASTER_REPORT_ENCRYPTION_KEY: ${{ secrets.BD_MASTER_REPORT_ENCRYPTION_KEY }}" in workflow
    assert "BD_MASTER_ANALYST_KEY: ${{ secrets.BD_MASTER_ANALYST_KEY }}" in workflow
    preflight = workflow.index("Validate all production secrets before any discovery or state mutation")
    setup_python = workflow.index("actions/setup-python@v5")
    restore = workflow.index("Restore encrypted SQLite state")
    assert preflight < setup_python < restore
    assert 'state_files="$(git ls-tree --name-only origin/bd-master-state)"' in workflow
    assert 'if [ "$state_files" != "bd_master.sqlite3.gpg" ]; then' in workflow
    assert "Encrypt lead and readiness reports for public-repository storage" in workflow
    assert "bd-master-encrypted-lead-reports" in workflow
    assert "bd-master-reports.tar.gz.gpg" in workflow
    assert "tee data/autonomous-run-report.json" not in workflow
    assert "tee data/service-prospects-run-report.json" not in workflow
    assert '2> "$RUNNER_TEMP/autonomous-run.stderr"' in workflow
    assert '2> "$RUNNER_TEMP/service-prospects-run.stderr"' in workflow
    assert '2> "$RUNNER_TEMP/portfolio-readiness.stderr"' in workflow
    assert "cat data/autonomous-run-report.json" not in workflow
    encryption = workflow.index("Encrypt lead and readiness reports for public-repository storage")
    artifact = workflow.index("Publish encrypted lead report artifact")
    assert encryption < artifact
    assert 'rm -f data/portfolio-readiness.json data/service-prospects.csv' in workflow
    assert "path: |" not in workflow[artifact:]


def test_audit_delivery_requires_private_repository_for_audit_reports():
    workflow = Path(".github/workflows/audit-outbox-delivery.yml").read_text()
    assert "Require private repository before handling audit reports" in workflow
    assert 'REPOSITORY_PRIVATE: ${{ github.event.repository.private }}' in workflow
    assert 'if [ "$REPOSITORY_PRIVATE" != "true" ]; then' in workflow
    assert "Make this repository private before running delivery." in workflow
    privacy_guard = workflow.index("Require private repository before handling audit reports")
    setup_python = workflow.index("actions/setup-python@v5")
    restore = workflow.index("Restore encrypted production state")
    assert privacy_guard < setup_python < restore

def test_restore_drill_uses_production_restore_command_and_is_main_only():
    workflow = Path(".github/workflows/restore-drill.yml").read_text()
    assert "workflow_dispatch:" in workflow
    assert "schedule:" not in workflow
    assert "if: github.ref == 'refs/heads/main'" in workflow
    assert "name: production-state" in workflow
    assert "secrets.BD_MASTER_PRODUCTION_STATE_KEY" in workflow
    assert '[ "${#BD_MASTER_PRODUCTION_STATE_KEY}" -lt 32 ]' in workflow
    assert 'state_files="$(git ls-tree --name-only origin/bd-master-state)"' in workflow
    assert "BD_MASTER_BACKUP_PASSPHRASE" in workflow
    assert "python -m bd_master db-restore" in workflow
    assert "python scripts/verify_sqlite_state.py \"$restored_db\"" in workflow
    assert 'cmp "$source_db" "$restored_db"' in workflow
    assert "deliberately incorrect restore-drill key" in workflow
    assert 'if [ -e "$wrong_target" ]; then' in workflow
    assert 'trap cleanup EXIT' in workflow
    assert 'cp "$source_db" "$restored_db"' not in workflow
\\r'*)" in workflow
    assert 'if [ "${#value}" -lt 32 ]; then' in workflow
    assert "BD_MASTER_PRODUCTION_STATE_KEY: ${{ secrets.BD_MASTER_PRODUCTION_STATE_KEY }}" in workflow
    assert "BD_MASTER_REPORT_ENCRYPTION_KEY: ${{ secrets.BD_MASTER_REPORT_ENCRYPTION_KEY }}" in workflow
    assert "BD_MASTER_ANALYST_KEY: ${{ secrets.BD_MASTER_ANALYST_KEY }}" in workflow
    preflight = workflow.index("Validate all production secrets before any discovery or state mutation")
    setup_python = workflow.index("actions/setup-python@v5")
    restore = workflow.index("Restore encrypted SQLite state")
    assert preflight < setup_python < restore
    assert 'state_files="$(git ls-tree --name-only origin/bd-master-state)"' in workflow
    assert 'if [ "$state_files" != "bd_master.sqlite3.gpg" ]; then' in workflow
    assert "Encrypt lead and readiness reports for public-repository storage" in workflow
    assert "bd-master-encrypted-lead-reports" in workflow
    assert "bd-master-reports.tar.gz.gpg" in workflow
    assert "tee data/autonomous-run-report.json" not in workflow
    assert "tee data/service-prospects-run-report.json" not in workflow
    assert '2> "$RUNNER_TEMP/autonomous-run.stderr"' in workflow
    assert '2> "$RUNNER_TEMP/service-prospects-run.stderr"' in workflow
    assert '2> "$RUNNER_TEMP/portfolio-readiness.stderr"' in workflow
    assert "cat data/autonomous-run-report.json" not in workflow
    encryption = workflow.index("Encrypt lead and readiness reports for public-repository storage")
    artifact = workflow.index("Publish encrypted lead report artifact")
    assert encryption < artifact
    assert 'rm -f data/portfolio-readiness.json data/service-prospects.csv' in workflow
    assert "path: |" not in workflow[artifact:]


def test_audit_delivery_requires_private_repository_for_audit_reports():
    workflow = Path(".github/workflows/audit-outbox-delivery.yml").read_text()
    assert "Require private repository before handling audit reports" in workflow
    assert 'REPOSITORY_PRIVATE: ${{ github.event.repository.private }}' in workflow
    assert 'if [ "$REPOSITORY_PRIVATE" != "true" ]; then' in workflow
    assert "Make this repository private before running delivery." in workflow
    privacy_guard = workflow.index("Require private repository before handling audit reports")
    setup_python = workflow.index("actions/setup-python@v5")
    restore = workflow.index("Restore encrypted production state")
    assert privacy_guard < setup_python < restore

def test_restore_drill_uses_production_restore_command_and_is_main_only():
    workflow = Path(".github/workflows/restore-drill.yml").read_text()
    assert "workflow_dispatch:" in workflow
    assert "schedule:" not in workflow
    assert "if: github.ref == 'refs/heads/main'" in workflow
    assert "name: production-state" in workflow
    assert "secrets.BD_MASTER_PRODUCTION_STATE_KEY" in workflow
    assert '[ "${#BD_MASTER_PRODUCTION_STATE_KEY}" -lt 32 ]' in workflow
    assert 'state_files="$(git ls-tree --name-only origin/bd-master-state)"' in workflow
    assert "BD_MASTER_BACKUP_PASSPHRASE" in workflow
    assert "python -m bd_master db-restore" in workflow
    assert "python scripts/verify_sqlite_state.py \"$restored_db\"" in workflow
    assert 'cmp "$source_db" "$restored_db"' in workflow
    assert "deliberately incorrect restore-drill key" in workflow
    assert 'if [ -e "$wrong_target" ]; then' in workflow
    assert 'trap cleanup EXIT' in workflow
    assert 'cp "$source_db" "$restored_db"' not in workflow
