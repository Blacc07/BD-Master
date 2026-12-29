import argparse

import pytest

from bd_master import __main__ as cli


def test_legacy_reviewer_mutations_fail_closed_without_trusting_actor_labels():
    with pytest.raises(ValueError, match="no actor label"):
        cli._require_protected_reviewer_api("test operation")


def test_signal_state_and_promotion_cli_paths_fail_closed_before_database_open(monkeypatch):
    def unexpected_repository_open(_args):
        pytest.fail("disabled legacy reviewer CLI must fail before opening or initializing SQLite")

    monkeypatch.setattr(cli, "_repository", unexpected_repository_open)
    for command in ("set-state", "promote"):
        args = argparse.Namespace(
            review_command=command, db="unused.sqlite3",
            signal_id="signal-1", target_state="IN_REVIEW", actor="forged",
            notes="review", company_name="Example", website="https://example.com",
            evidence_url="https://example.com/about", evidence_excerpt="Exact text",
            country="NG",
        )
        with pytest.raises(ValueError, match="legacy CLI"):
            cli._run_review(args)


def test_evidence_and_manual_qualification_cli_paths_fail_closed():
    evidence_args = argparse.Namespace(evidence_command="add", db="unused.sqlite3")
    with pytest.raises(ValueError, match="legacy CLI"):
        cli._run_evidence(evidence_args)

    qualification_args = argparse.Namespace(actor="forged", company_id="company-1")
    with pytest.raises(ValueError, match="legacy CLI"):
        cli._run_qualification(qualification_args)


@pytest.mark.parametrize("command", ["add", "review-candidate"])
def test_contact_mutation_cli_paths_fail_closed(command):
    args = argparse.Namespace(contact_command=command, db="unused.sqlite3")
    with pytest.raises(ValueError, match="legacy CLI"):
        cli._run_contacts(args)


@pytest.mark.parametrize("command", ["add", "review-payment-claim"])
def test_metric_mutation_cli_paths_fail_closed(command):
    args = argparse.Namespace(metric_command=command, db="unused.sqlite3")
    with pytest.raises(ValueError, match="legacy CLI"):
        cli._run_metric_command(args)

def test_first_party_review_cli_path_fails_closed(monkeypatch):
    monkeypatch.setattr(cli, "_repository", lambda args: object())
    args = argparse.Namespace(
        command="review-first-party-verification", company_id="company-1",
        assessment_id=1, decision="APPROVE_AS_EVIDENCE", reviewer="forged",
        confirm_source_identity=True, confirm_claim_attribution=True, notes="review",
    )
    with pytest.raises(ValueError, match="legacy CLI"):
        cli._run_first_party_verification_review(args)



def test_hft_external_corroboration_cli_path_fails_before_database_open(monkeypatch):
    def unexpected_repository_open(_args):
        pytest.fail("disabled HFT reviewer CLI must fail before opening or initializing SQLite")

    monkeypatch.setattr(cli, "_repository", unexpected_repository_open)
    args = argparse.Namespace(
        research_command="hft-review-corroboration",
        db="unused.sqlite3", company_id="company-1",
    )
    with pytest.raises(ValueError, match="legacy CLI"):
        cli._run_research(args)
