from pathlib import Path


def test_daily_discovery_is_bound_to_protected_main_environment():
    workflow = Path(".github/workflows/daily-discovery.yml").read_text()
    assert "permissions:\n  contents: read" in workflow
    assert "    permissions:\n      contents: write" in workflow
    assert "if: github.ref == 'refs/heads/main'" in workflow
    assert "name: production-state" in workflow
    assert "ref: main" in workflow
    assert workflow.count("secrets.BD_MASTER_PRODUCTION_STATE_KEY") == 2
    assert "secrets.BD_MASTER_STATE_KEY" not in workflow
    assert "github.ref_name" not in workflow
    assert "workflow_dispatch:" in workflow
    assert "schedule:" not in workflow


def test_daily_discovery_removes_temporary_encryption_key_files():
    workflow = Path(".github/workflows/daily-discovery.yml").read_text()
    assert workflow.count('trap \'rm -f "$RUNNER_TEMP/bd-master-state.key"\' EXIT') == 2


def test_live_smoke_remains_manual_and_read_only():
    workflow = Path(".github/workflows/live-smoke.yml").read_text()
    assert "workflow_dispatch:" in workflow
    assert "schedule:" not in workflow
    assert "--persist" not in workflow
    assert "--autonomous" not in workflow
    assert '"$RUNNER_TEMP/bd-master-live-smoke.sqlite3"' in workflow


def test_feed_health_remains_manual_only():
    workflow = Path(".github/workflows/feed-health.yml").read_text()
    assert "workflow_dispatch:" in workflow
    assert "schedule:" not in workflow
