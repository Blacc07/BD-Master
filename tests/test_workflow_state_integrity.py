from pathlib import Path


def test_encrypted_state_workflow_checks_restore_and_snapshot_before_publish():
    workflow = Path(".github/workflows/daily-discovery.yml").read_text(encoding="utf-8")

    assert "on:\n  workflow_dispatch:" in workflow
    assert "schedule:" not in workflow
    assert "ref: main" in workflow
    assert "environment: production-state" in workflow
    assert "BD_MASTER_PRODUCTION_STATE_KEY" in workflow
    assert "secrets.BD_MASTER_STATE_KEY" not in workflow

    checkout = workflow.index("actions/checkout@v4")
    branch_guard = workflow.index("Require default branch before accessing production state")
    setup_python = workflow.index("actions/setup-python@v5")
    assert checkout < branch_guard < setup_python
    assert 'if [ "$GITHUB_REF" != "refs/heads/main" ]; then' in workflow

    restore_check = workflow.index("Verify restored SQLite state before use")
    discovery = workflow.index("Run autonomous research cycle")
    post_run_check = workflow.index("Verify SQLite state after discovery and qualification")
    readiness = workflow.index("Generate read-only portfolio readiness report")
    encrypt = workflow.index("Encrypt and persist SQLite state")
    decrypt_verify = workflow.index("--decrypt --output \"$RUNNER_TEMP/bd_master.sqlite3.verify\"", encrypt)
    byte_compare = workflow.index("cmp \"$RUNNER_TEMP/bd_master.sqlite3\" \"$RUNNER_TEMP/bd_master.sqlite3.verify\"", encrypt)
    snapshot_check = workflow.index(
        "python scripts/verify_sqlite_state.py \"$RUNNER_TEMP/bd_master.sqlite3.verify\"", encrypt,
    )
    publish = workflow.index("git push origin HEAD:refs/heads/bd-master-state", encrypt)

    assert restore_check < discovery < post_run_check < readiness < encrypt
    assert encrypt < decrypt_verify < byte_compare < snapshot_check < publish
