from pathlib import Path


def test_daily_discovery_is_bound_to_protected_main_environment():
    workflow = Path(".github/workflows/daily-discovery.yml").read_text()
    assert "if: github.ref == 'refs/heads/main'" in workflow
    assert "name: production-state" in workflow
    assert "ref: main" in workflow
    assert "secrets.BD_MASTER_PRODUCTION_STATE_KEY" in workflow
    assert "secrets.BD_MASTER_STATE_KEY" not in workflow
    assert "github.ref_name" not in workflow
    assert "workflow_dispatch:" in workflow
    assert "schedule:" not in workflow
