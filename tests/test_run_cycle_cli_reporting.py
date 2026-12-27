import json

import pytest

from bd_master import __main__ as cli


class _Repository:
    def list_submissions(self, pipeline=None):
        return [{"company_id": "qualified-1", "pipeline": pipeline}]


def _run_cli(monkeypatch, capsys, result, *extra_args):
    monkeypatch.setattr(cli, "_repository", lambda args: _Repository())
    monkeypatch.setattr(cli, "authenticate_automated_analyst", lambda: None)
    monkeypatch.setattr(cli, "run_cycle", lambda *args, **kwargs: dict(result))
    cli.main(["run-cycle", "--db", "unused.sqlite3", "--autonomous", *extra_args])
    return json.loads(capsys.readouterr().out)


def test_autonomous_cli_report_preserves_stage_diagnostics_and_qualified_submissions(
    monkeypatch, capsys,
):
    report = _run_cli(
        monkeypatch, capsys,
        {
            "run_mode": "PERSIST",
            "stages": {"rss_discovery": "COMPLETED_WITH_ERRORS"},
            "errors": ["discovery: TimeoutError"],
            "totals": {"discovered": 0},
        },
        "--fail-on-error",
    ) if False else None
    # Without fail-on-error, the full report remains available for diagnosis.
    report = _run_cli(
        monkeypatch, capsys,
        {
            "run_mode": "PERSIST",
            "stages": {"rss_discovery": "COMPLETED_WITH_ERRORS"},
            "errors": ["discovery: TimeoutError"],
            "totals": {"discovered": 0},
        },
    )
    assert report["stages"]["rss_discovery"] == "COMPLETED_WITH_ERRORS"
    assert report["errors"] == ["discovery: TimeoutError"]
    assert report["qualified_submissions"] == [
        {"company_id": "qualified-1", "pipeline": None}
    ]
    assert report["qualified_submission_count"] == 1


def test_autonomous_cli_fail_on_error_exits_after_emitting_full_report(
    monkeypatch, capsys,
):
    monkeypatch.setattr(cli, "_repository", lambda args: _Repository())
    monkeypatch.setattr(cli, "authenticate_automated_analyst", lambda: None)
    monkeypatch.setattr(
        cli, "run_cycle",
        lambda *args, **kwargs: {
            "run_mode": "PERSIST",
            "stages": {"first_party_research": "COMPLETED_WITH_ERRORS"},
            "errors": ["first_party_research: TimeoutError"],
        },
    )
    with pytest.raises(SystemExit) as exc:
        cli.main([
            "run-cycle", "--db", "unused.sqlite3", "--autonomous",
            "--fail-on-error",
        ])
    assert exc.value.code == 2
    report = json.loads(capsys.readouterr().out)
    assert report["errors"] == ["first_party_research: TimeoutError"]
    assert report["qualified_submission_count"] == 1


def test_qualified_only_remains_a_compact_submission_export(monkeypatch, capsys):
    monkeypatch.setattr(cli, "_repository", lambda args: _Repository())
    monkeypatch.setattr(cli, "run_cycle", lambda *args, **kwargs: {
        "run_mode": "PERSIST", "errors": [],
    })
    cli.main(["run-cycle", "--db", "unused.sqlite3", "--qualified-only"])
    report = json.loads(capsys.readouterr().out)
    assert report == [{"company_id": "qualified-1", "pipeline": None}]
