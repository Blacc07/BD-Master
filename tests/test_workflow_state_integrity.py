from pathlib import Path


def test_encrypted_state_workflow_checks_restore_and_snapshot_before_publish():
    workflow = Path(".github/workflows/daily-discovery.yml").read_text(encoding="utf-8")

    assert "workflow_dispatch:" in workflow
    assert "schedule:" not in workflow
    assert "cron: '17 6 * * *'" not in workflow
    assert "ref: main" in workflow
    assert "name: production-state" in workflow
    assert "BD_MASTER_PRODUCTION_STATE_KEY" in workflow
    assert "secrets.BD_MASTER_STATE_KEY" not in workflow
    assert workflow.count("git fetch origin +refs/heads/bd-master-state:refs/remotes/origin/bd-master-state") == 2
    assert workflow.count("set -euo pipefail") >= 2
    assert "data/service-prospects-run-report.json" in workflow
    assert "data/autonomous-run-report.json" in workflow

    checkout = workflow.index("actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803")
    branch_guard = workflow.index("Require default branch before accessing production state")
    setup_python = workflow.index("actions/setup-python@ece7cb06caefa5fff74198d8649806c4678c61a1")
    assert checkout < branch_guard < setup_python
    assert 'if [ "$GITHUB_REF" != "refs/heads/main" ]; then' in workflow

    restore_check = workflow.index("Verify restored SQLite state before use")
    discovery = workflow.index("Run autonomous research, evidence verification, and signed qualification")
    post_run_check = workflow.index("Verify SQLite state after discovery and qualification")
    readiness = workflow.index("Generate read-only portfolio readiness report")
    encrypt = workflow.index("Encrypt and persist SQLite state")
    decrypt_verify = workflow.index('--decrypt --output "$verified"', encrypt)
    byte_compare = workflow.index('cmp "$RUNNER_TEMP/bd_master.sqlite3" "$verified"', encrypt)
    snapshot_check = workflow.index('python scripts/verify_sqlite_state.py "$verified"', encrypt)
    publish = workflow.index("git push origin HEAD:refs/heads/bd-master-state", encrypt)
    report_encrypt = workflow.index("Encrypt lead and readiness reports for public-repository storage")
    report_artifact = workflow.index("name: Publish encrypted lead report artifact")
    report_cleanup = workflow.index("rm -f data/portfolio-readiness.json data/service-prospects.csv")
    assert workflow.index("BD_MASTER_REPORT_ENCRYPTION_KEY") < report_encrypt
    assert "bd-master-reports.tar.gz.gpg" in workflow
    assert "tee data/autonomous-run-report.json" not in workflow
    assert "tee data/service-prospects-run-report.json" not in workflow
    assert "cat data/autonomous-run-report.json" not in workflow

    cleanup = workflow.index('rm -f "$plaintext" "$verified" "$encrypted" "$keyfile"', encrypt)
    assert restore_check < discovery < post_run_check < readiness < encrypt
    assert encrypt < decrypt_verify < byte_compare < snapshot_check < publish < report_encrypt < report_artifact
    assert report_encrypt < report_cleanup < report_artifact
    assert cleanup > encrypt
    assert 'trap cleanup EXIT' in workflow
    assert 'if [ -z "${BD_MASTER_PRODUCTION_STATE_KEY:-}" ]; then' in workflow
    assert "Require private repository before handling lead reports" not in workflow


def test_state_branch_lookup_errors_do_not_fall_back_to_empty_database():
    workflow = Path(".github/workflows/daily-discovery.yml").read_text(encoding="utf-8")
    assert workflow.count("lookup_status=$?") == 2
    assert workflow.count('[ "$lookup_status" -ne 2 ]') == 2
    assert workflow.count("refusing fresh-state initialization") == 1
    assert workflow.count("refusing to initialize a new state branch") == 1



def test_restore_drill_is_manual_public_ciphertext_read_only_and_checks_wrong_key():
    workflow = Path(".github/workflows/restore-drill.yml").read_text(encoding="utf-8")
    assert "workflow_dispatch:" in workflow
    assert "schedule:" not in workflow
    assert "if: github.ref == 'refs/heads/main'" in workflow
    assert "name: production-state" in workflow
    assert "BD_MASTER_PRODUCTION_STATE_KEY" in workflow
    assert "git ls-tree -r --name-only origin/bd-master-state" in workflow
    assert "state_files" in workflow
    assert "state_metadata=" in workflow
    assert '"${state_metadata%% *}" != \'100644\'' in workflow
    assert 'cut -d\' \' -f2' in workflow
    assert "!= 'blob'" in workflow
    assert "scripts/verify_sqlite_state.py" in workflow
    assert 'cmp "$source_db" "$restored_db"' in workflow
    assert "Wrong-key restore unexpectedly succeeded." in workflow
    assert "Wrong-key restore left a destination file behind." in workflow
    assert "actions/upload-artifact" not in workflow
    assert "git push" not in workflow
    assert "contents: write" not in workflow

    setup_python = workflow.index("actions/setup-python@ece7cb06caefa5fff74198d8649806c4678c61a1")
    restore = workflow.index("gpg --batch --yes --pinentry-mode loopback")
    assert setup_python < restore
    assert "Require private repository before restoring production state" not in workflow
