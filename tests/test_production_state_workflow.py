from __future__ import annotations

import runpy
from pathlib import Path

import pytest

_module = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "scripts" / "validate_production_secrets.py")
)
SECRET_NAMES = _module["SECRET_NAMES"]
validate_production_secrets = _module["validate_production_secrets"]
REQUIRED_DELIVERY_SECRET_NAMES = _module["REQUIRED_DELIVERY_SECRET_NAMES"]


def valid_environment() -> dict[str, str]:
    return {
        SECRET_NAMES[0]: "state-key-0123456789abcdef-4f9c2a7e6b1d",
        SECRET_NAMES[1]: "report-key-fedcba9876543210-8a3e5c1d9b2f",
        REQUIRED_DELIVERY_SECRET_NAMES[0]: "123456789:abcdefghijklmnopqrstuvwxyzABCDE",
        REQUIRED_DELIVERY_SECRET_NAMES[1]: "-1001234567890",
    }


def test_production_secret_preflight_accepts_distinct_strong_single_line_keys():
    validate_production_secrets(valid_environment())


@pytest.mark.parametrize("name", SECRET_NAMES)
def test_production_secret_preflight_rejects_missing_key(name):
    environment = valid_environment()
    environment[name] = ""
    with pytest.raises(ValueError, match="is missing"):
        validate_production_secrets(environment)


@pytest.mark.parametrize("name", SECRET_NAMES)
def test_production_secret_preflight_rejects_short_key(name):
    environment = valid_environment()
    environment[name] = "x" * 31
    with pytest.raises(ValueError, match="at least 32 bytes"):
        validate_production_secrets(environment)


@pytest.mark.parametrize("bad_value", ["x" * 32 + "\n", "x" * 32 + "\r", "x" * 32 + "\x00"])
def test_production_secret_preflight_rejects_line_breaks_and_nul(bad_value):
    environment = valid_environment()
    environment[SECRET_NAMES[0]] = bad_value
    with pytest.raises(ValueError, match="single line"):
        validate_production_secrets(environment)


def test_production_secret_preflight_rejects_reused_keys():
    environment = valid_environment()
    environment[SECRET_NAMES[1]] = environment[SECRET_NAMES[0]]
    with pytest.raises(ValueError, match="two distinct values"):
        validate_production_secrets(environment)


def test_production_state_preflight_workflow_is_manual_read_only_and_main_restricted():
    workflow = (
        Path(__file__).resolve().parents[1]
        / ".github"
        / "workflows"
        / "production-state-preflight.yml"
    ).read_text(encoding="utf-8")

    assert "workflow_dispatch:" in workflow
    assert "push:" not in workflow
    assert "schedule:" not in workflow
    assert "if: github.ref == 'refs/heads/main'" in workflow
    assert "environment:" in workflow and "name: production-state" in workflow
    assert "permissions:" in workflow and "contents: read" in workflow
    assert "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1" in workflow
    assert "actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0" in workflow
    assert "git fetch origin +refs/heads/bd-master-state" in workflow
    assert "python scripts/verify_sqlite_state.py" in workflow
    assert "BD_MASTER_PRODUCTION_STATE_KEY: ${{ secrets.BD_MASTER_PRODUCTION_STATE_KEY }}" in workflow
    assert "BD_MASTER_REPORT_ENCRYPTION_KEY: ${{ secrets.BD_MASTER_REPORT_ENCRYPTION_KEY }}" in workflow
    assert "BD_MASTER_ANALYST_KEY" not in workflow
    assert "python scripts/validate_production_secrets.py" in workflow
    assert "git ls-remote --exit-code --heads origin bd-master-state" in workflow
    assert "lookup_status" in workflow
    assert "refusing to treat this as a fresh installation" in workflow
    assert 'state_paths" != "bd_master.sqlite3.gpg"' in workflow
    assert '"100644"' in workflow
    assert "gpg --batch --yes --pinentry-mode loopback" in workflow
    assert "contents: write" not in workflow
    assert "upload-artifact" not in workflow
    assert "create-branch" not in workflow

    # Secret validation must precede any encrypted-state branch lookup.
    assert workflow.index("python scripts/validate_production_secrets.py") < workflow.index(
        "git ls-remote --exit-code --heads origin bd-master-state"
    )
