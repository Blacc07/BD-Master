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
