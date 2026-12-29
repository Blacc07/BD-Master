import subprocess
from types import SimpleNamespace

import pytest

from bd_master import __main__ as cli


def test_authenticated_reviewer_uses_verified_github_login(monkeypatch):
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=0, stdout="verified-user\n", stderr="")

    monkeypatch.setattr(cli.subprocess, "run", fake_run)
    assert cli._authenticated_reviewer() == "verified-user"
    assert calls[0][0] == ["gh", "api", "user", "--jq", ".login"]
    assert calls[0][1]["timeout"] == 10


def test_authenticated_reviewer_rejects_forged_label(monkeypatch):
    monkeypatch.setattr(
        cli.subprocess, "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout="verified-user\n", stderr=""),
    )
    with pytest.raises(ValueError, match="does not match authenticated"):
        cli._authenticated_reviewer("someone-else")


def test_authenticated_reviewer_fails_closed_without_gh(monkeypatch):
    def missing(*args, **kwargs):
        raise FileNotFoundError("gh")
    monkeypatch.setattr(cli.subprocess, "run", missing)
    with pytest.raises(ValueError, match="requires GitHub CLI"):
        cli._authenticated_reviewer()


def test_authenticated_reviewer_fails_closed_when_gh_is_unauthenticated(monkeypatch):
    monkeypatch.setattr(
        cli.subprocess, "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=1, stdout="", stderr="not logged in"),
    )
    with pytest.raises(ValueError, match="Unable to verify analyst identity"):
        cli._authenticated_reviewer()
