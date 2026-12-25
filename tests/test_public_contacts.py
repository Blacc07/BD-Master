import pytest

from bd_master.database.repository import SQLiteRepository
from bd_master.models import Company, Contact


def test_public_contact_is_source_attributed_and_idempotent(tmp_path):
    repo = SQLiteRepository(tmp_path / "contacts.sqlite3")
    company = Company("Example HFT", "https://example.com")
    repo.save_company(company)
    contact = Contact(
        full_name="Alex Example",
        role="Head of Trading",
        source_url="https://example.com/team",
        email="alex@example.com",
    )
    assert repo.add_contact(company.company_id, contact, actor="analyst") is True
    assert repo.add_contact(company.company_id, contact, actor="analyst") is False
    rows = repo.list_contacts(company.company_id)
    assert len(rows) == 1
    assert rows[0]["full_name"] == "Alex Example"
    assert rows[0]["source_url"] == "https://example.com/team"
    assert rows[0]["email"] == "alex@example.com"
    events = repo.list_audit_events(company.company_id)
    assert sum(event["action"] == "public_contact_added" for event in events) == 1


def test_private_or_unlisted_contact_is_rejected(tmp_path):
    repo = SQLiteRepository(tmp_path / "contacts-private.sqlite3")
    company = Company("Example HFT", "https://example.com")
    repo.save_company(company)
    contact = Contact(
        full_name="Private Person",
        role="Trader",
        source_url="https://example.com/team",
        publicly_listed=False,
    )
    with pytest.raises(ValueError, match="publicly listed"):
        repo.add_contact(company.company_id, contact, actor="analyst")



def _people_result(source_url="https://example.com/team"):
    from datetime import datetime, timezone

    candidate = {
        "full_name": "Alex Example",
        "role": "Chief Technology Officer",
        "email": "alex@example.com",
        "source_url": source_url,
        "source_type": "SCHEMA_ORG_PERSON_JSON_LD",
        "review_status": "UNREVIEWED",
        "qualification_effect": "NONE",
        "contact_persisted": False,
    }
    return {
        "record_type": "PUBLIC_DECISION_MAKER_CANDIDATES",
        "official_website": "https://example.com",
        "source_url": source_url,
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "candidates": [candidate],
        "persisted": False,
        "qualification_effect": "NONE",
    }


def test_public_people_are_persisted_as_unreviewed_candidates_not_contacts(tmp_path):
    repo = SQLiteRepository(tmp_path / "people-candidates.sqlite3")
    company = Company("Example HFT", "https://example.com")
    repo.save_company(company)

    result = _people_result()
    assert repo.save_public_contact_candidates(company.company_id, result, actor="research") == 1
    assert repo.save_public_contact_candidates(company.company_id, result, actor="research") == 0

    candidates = repo.list_public_contact_candidates(company.company_id)
    assert len(candidates) == 1
    assert candidates[0]["full_name"] == "Alex Example"
    assert candidates[0]["email"] == "alex@example.com"
    assert candidates[0]["review_status"] == "UNREVIEWED"
    assert candidates[0]["qualification_effect"] == "NONE"
    assert repo.list_contacts(company.company_id) == []
    events = repo.list_audit_events(company.company_id)
    assert sum(event["action"] == "public_contact_candidate_saved" for event in events) == 1


def test_public_people_candidate_persistence_rejects_external_source(tmp_path):
    repo = SQLiteRepository(tmp_path / "people-external.sqlite3")
    company = Company("Example HFT", "https://example.com")
    repo.save_company(company)

    with pytest.raises(ValueError, match="recorded official website"):
        repo.save_public_contact_candidates(
            company.company_id, _people_result("https://external.example/team")
        )


def test_public_people_candidate_persistence_rejects_qualification_effect(tmp_path):
    repo = SQLiteRepository(tmp_path / "people-promotion.sqlite3")
    company = Company("Example HFT", "https://example.com")
    repo.save_company(company)
    result = _people_result()
    result["candidates"][0]["qualification_effect"] = "PASS"

    with pytest.raises(ValueError, match="unreviewed and non-qualifying"):
        repo.save_public_contact_candidates(company.company_id, result)



def test_explicit_candidate_approval_promotes_to_contact_with_audit(tmp_path):
    repo = SQLiteRepository(tmp_path / "people-approve.sqlite3")
    company = Company("Example HFT", "https://example.com")
    repo.save_company(company)
    repo.save_public_contact_candidates(company.company_id, _people_result(), actor="research")

    result = repo.review_public_contact_candidate(
        company.company_id, 1, "APPROVE_AS_CONTACT", "analyst", "Confirmed official leadership page",
    )

    assert result["contact_inserted"] is True
    assert result["qualification_effect"] == "NONE"
    contacts = repo.list_contacts(company.company_id)
    assert len(contacts) == 1
    assert contacts[0]["full_name"] == "Alex Example"
    assert contacts[0]["email"] == "alex@example.com"
    actions = [event["action"] for event in repo.list_audit_events(company.company_id)]
    assert "public_contact_added" in actions
    assert "public_contact_candidate_reviewed" in actions


def test_explicit_candidate_rejection_does_not_create_contact(tmp_path):
    repo = SQLiteRepository(tmp_path / "people-reject.sqlite3")
    company = Company("Example HFT", "https://example.com")
    repo.save_company(company)
    repo.save_public_contact_candidates(company.company_id, _people_result(), actor="research")

    result = repo.review_public_contact_candidate(
        company.company_id, 1, "REJECT", "analyst", "Role could not be confirmed",
    )

    assert result["contact_inserted"] is False
    assert repo.list_contacts(company.company_id) == []


def test_candidate_cannot_be_reviewed_twice(tmp_path):
    repo = SQLiteRepository(tmp_path / "people-double-review.sqlite3")
    company = Company("Example HFT", "https://example.com")
    repo.save_company(company)
    repo.save_public_contact_candidates(company.company_id, _people_result(), actor="research")
    repo.review_public_contact_candidate(
        company.company_id, 1, "REJECT", "analyst",
    )

    with pytest.raises(ValueError, match="already received"):
        repo.review_public_contact_candidate(
            company.company_id, 1, "APPROVE_AS_CONTACT", "analyst",
        )



def test_public_contact_candidate_review_is_immutable_at_database_level(tmp_path):
    import sqlite3

    database = tmp_path / "people-review-immutable.sqlite3"
    repo = SQLiteRepository(database)
    company = Company("Example HFT", "https://example.com")
    repo.save_company(company)
    repo.save_public_contact_candidates(company.company_id, _people_result(), actor="research")
    repo.review_public_contact_candidate(
        company.company_id, 1, "REJECT", "analyst", "Not sufficiently attributable",
    )

    with sqlite3.connect(database) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            connection.execute(
                "UPDATE public_contact_candidate_reviews SET decision='APPROVE_AS_CONTACT' WHERE candidate_id=1"
            )
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            connection.execute(
                "DELETE FROM public_contact_candidate_reviews WHERE candidate_id=1"
            )

    with pytest.raises(ValueError, match="already received"):
        repo.review_public_contact_candidate(
            company.company_id, 1, "APPROVE_AS_CONTACT", "analyst-2",
        )
    assert repo.list_contacts(company.company_id) == []


def test_authenticated_automated_contact_policy_promotes_current_senior_official_person(tmp_path, monkeypatch):
    monkeypatch.setenv("BD_MASTER_ANALYST_KEY", "x" * 48)
    repo = SQLiteRepository(tmp_path / "people-auto-approve.sqlite3")
    company = Company("Example HFT", "https://example.com")
    repo.save_company(company)
    repo.save_public_contact_candidates(company.company_id, _people_result(), actor="research")

    result = repo.automatically_approve_public_contact_candidate(company.company_id, 1)

    assert result["status"] == "CONTACT_PROMOTED"
    assert result["decision"] == "APPROVE_AS_CONTACT"
    assert result["analyst_attribution"]["principal"] == "bd-master-automated-analyst"
    assert result["qualification_effect"] == "NONE"
    contacts = repo.list_contacts(company.company_id)
    assert len(contacts) == 1
    assert contacts[0]["full_name"] == "Alex Example"
    events = repo.list_audit_events(company.company_id)
    automated = [event for event in events if event["action"] == "public_contact_candidate_automatically_reviewed"]
    assert len(automated) == 1
    assert automated[0]["actor"] == "bd-master-automated-analyst"


def test_authenticated_automated_contact_policy_rejects_non_senior_role(tmp_path, monkeypatch):
    monkeypatch.setenv("BD_MASTER_ANALYST_KEY", "y" * 48)
    repo = SQLiteRepository(tmp_path / "people-auto-reject.sqlite3")
    company = Company("Example HFT", "https://example.com")
    repo.save_company(company)
    result_data = _people_result()
    result_data["candidates"][0]["role"] = "Software Engineer"
    result_data["candidates"][0]["full_name"] = "Taylor Example"
    repo.save_public_contact_candidates(company.company_id, result_data, actor="research")

    result = repo.automatically_approve_public_contact_candidate(company.company_id, 1)

    assert result["status"] == "CANDIDATE_REJECTED"
    assert result["decision"] == "REJECT"
    assert repo.list_contacts(company.company_id) == []


def test_automated_contact_policy_fails_closed_without_analyst_credential(tmp_path, monkeypatch):
    monkeypatch.delenv("BD_MASTER_ANALYST_KEY", raising=False)
    repo = SQLiteRepository(tmp_path / "people-auto-no-key.sqlite3")
    company = Company("Example HFT", "https://example.com")
    repo.save_company(company)
    repo.save_public_contact_candidates(company.company_id, _people_result(), actor="research")

    with pytest.raises(Exception, match="BD_MASTER_ANALYST_KEY"):
        repo.automatically_approve_public_contact_candidate(company.company_id, 1)

    assert repo.list_contacts(company.company_id) == []
