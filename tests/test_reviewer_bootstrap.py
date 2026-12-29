from datetime import datetime, timezone

import pytest

from bd_master.auth.bootstrap import bootstrap_initial_reviewers
from bd_master.auth.entra import ReviewerAuthorizationError, ReviewerPrincipal
from bd_master.database.repository import SQLiteRepository


TENANT = "11111111-2222-3333-4444-555555555555"
ISSUER = f"https://login.microsoftonline.com/{TENANT}/v2.0"


def principal(subject):
    return ReviewerPrincipal(
        issuer=ISSUER, subject=subject, tenant_id=TENANT,
        client_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        token_roles=frozenset({"Reviewer"}), auth_contexts=frozenset({"c1"}),
    )


def test_bootstrap_creates_two_distinct_minimal_admins_and_audit_events(tmp_path):
    repo = SQLiteRepository(tmp_path / "bootstrap.sqlite3")
    result = bootstrap_initial_reviewers(repo, principal("admin-a"), principal("admin-b"))
    assert result["status"] == "BOOTSTRAPPED"
    assert {item["subject"] for item in result["reviewers"]} == {"admin-a", "admin-b"}
    assert all(item["capabilities"] == ["reviewers:administer", "signals:read", "audit:read"] for item in result["reviewers"])
    assert len(result["reviewers"]) == 2
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM reviewer_principals WHERE enabled=1").fetchone()[0] == 2
        grants = connection.execute(
            "SELECT subject,capability FROM reviewer_capabilities ORDER BY subject,capability"
        ).fetchall()
        assert len(grants) == 6
        events = connection.execute(
            "SELECT count(*) FROM audit_outbox_events WHERE event_type='reviewer.bootstrap.completed'"
        ).fetchone()[0]
        assert events == 2


def test_bootstrap_is_one_time_and_does_not_regrant_existing_registry(tmp_path):
    repo = SQLiteRepository(tmp_path / "bootstrap-once.sqlite3")
    bootstrap_initial_reviewers(repo, principal("admin-a"), principal("admin-b"))
    with pytest.raises(ReviewerAuthorizationError, match="already closed"):
        bootstrap_initial_reviewers(repo, principal("admin-c"), principal("admin-d"))
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM reviewer_principals").fetchone()[0] == 2


def test_bootstrap_rejects_same_person_and_cross_tenant_pair(tmp_path):
    repo = SQLiteRepository(tmp_path / "bootstrap-invalid.sqlite3")
    with pytest.raises(ReviewerAuthorizationError, match="two distinct"):
        bootstrap_initial_reviewers(repo, principal("same"), principal("same"))
    other = ReviewerPrincipal(
        issuer="https://login.microsoftonline.com/22222222-3333-4444-5555-666666666666/v2.0",
        subject="admin-c", tenant_id="22222222-3333-4444-5555-666666666666",
        client_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
        token_roles=frozenset({"Reviewer"}), auth_contexts=frozenset({"c1"}),
    )
    with pytest.raises(ReviewerAuthorizationError, match="same configured"):
        bootstrap_initial_reviewers(repo, principal("admin-a"), other)
    with repo._connect() as connection:
        assert connection.execute("SELECT count(*) FROM reviewer_principals").fetchone()[0] == 0



def test_bootstrap_cli_reads_access_tokens_without_environment_variables(tmp_path, monkeypatch, capsys):
    import bd_master.bootstrap_reviewers as cli

    database = tmp_path / "cli-bootstrap.sqlite3"
    SQLiteRepository(database)
    database.chmod(0o600)
    monkeypatch.setenv("BD_MASTER_DB_PATH", str(database))
    monkeypatch.setenv("BD_REVIEW_ENTRA_BOOTSTRAP_REQUIRED_APP_ROLE", "BootstrapReviewer")
    class InteractiveTerminal:
        def isatty(self):
            return True
    monkeypatch.setattr(cli.sys, "stdin", InteractiveTerminal())
    monkeypatch.setattr(cli.sys, "stderr", InteractiveTerminal())
    prompts = iter(["first-token", "second-token"])
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt: next(prompts))
    monkeypatch.setattr(cli.EntraReviewerConfig, "from_env", lambda _env: object())

    class FakeAuthenticator:
        def __init__(self, _config):
            pass
        def authenticate(self, token):
            assert token in {"first-token", "second-token"}
            return principal(token)

    monkeypatch.setattr(cli, "EntraReviewerAuthenticator", FakeAuthenticator)
    monkeypatch.setattr(
        cli, "bootstrap_initial_reviewers",
        lambda _repository, first, second: {
            "status": "BOOTSTRAPPED", "reviewers": [first.subject, second.subject],
        },
    )
    monkeypatch.delenv("BD_REVIEW_BOOTSTRAP_FIRST_TOKEN", raising=False)
    monkeypatch.delenv("BD_REVIEW_BOOTSTRAP_SECOND_TOKEN", raising=False)

    cli.main()
    assert "BOOTSTRAPPED" in capsys.readouterr().out



def test_bootstrap_cli_refuses_noninteractive_token_entry(tmp_path, monkeypatch):
    import bd_master.bootstrap_reviewers as cli

    database = tmp_path / "cli-bootstrap-noninteractive.sqlite3"
    SQLiteRepository(database)
    database.chmod(0o600)
    monkeypatch.setenv("BD_MASTER_DB_PATH", str(database))
    monkeypatch.setenv("BD_REVIEW_ENTRA_BOOTSTRAP_REQUIRED_APP_ROLE", "BootstrapReviewer")
    class NonInteractive:
        def isatty(self):
            return False
    monkeypatch.setattr(cli.sys, "stdin", NonInteractive())
    monkeypatch.setattr(cli.sys, "stderr", NonInteractive())
    monkeypatch.setattr(
        cli.getpass, "getpass",
        lambda _prompt: (_ for _ in ()).throw(AssertionError("token prompt must not fall back")),
    )
    with pytest.raises(SystemExit, match="interactive terminal"):
        cli.main()



def test_bootstrap_cli_refuses_missing_database_before_prompting(tmp_path, monkeypatch):
    import bd_master.bootstrap_reviewers as cli

    missing_database = tmp_path / "missing.sqlite3"
    monkeypatch.setenv("BD_MASTER_DB_PATH", str(missing_database))
    monkeypatch.setattr(
        cli.getpass, "getpass",
        lambda _prompt: (_ for _ in ()).throw(AssertionError("bootstrap must not prompt")),
    )
    with pytest.raises(SystemExit, match="existing restored SQLite database"):
        cli.main()
    assert not missing_database.exists()
