import json

from bd_master.research import batch


class FakeRepository:
    def __init__(self, path):
        assert path == "test.sqlite3"

    def get_company(self, company_id):
        assert company_id == "company-123"
        return {"company_id": company_id, "name": "Example Issuer",
                "website": "https://issuer.example"}

    def save_research_page_observations(self, company_id, observations, actor):
        assert company_id == "company-123"
        assert actor == "research_automation"
        return len(observations)


def test_batch_cli_uses_canonical_company_website(monkeypatch, capsys):
    monkeypatch.setattr(batch, "SQLiteRepository", FakeRepository)
    monkeypatch.setattr(
        batch,
        "fetch_discovered_research_pages",
        lambda website, **kwargs: {
            "official_website": website,
            "pages": {},
            "persisted": False,
            "qualification_effect": "NONE",
            "limits": kwargs,
        },
    )
    batch.main(["company-123", "--db", "test.sqlite3",
                "--max-per-category", "2", "--min-match-score", "3"])
    result = json.loads(capsys.readouterr().out)
    assert result["official_website"] == "https://issuer.example"
    assert result["company_id"] == "company-123"
    assert result["company_name"] == "Example Issuer"
    assert result["limits"] == {"max_per_category": 2, "min_match_score": 3}
    assert result["persisted"] is True
    assert result["observations_persisted"] == 0


def test_batch_cli_rejects_company_without_website(monkeypatch):
    class MissingWebsiteRepository:
        def __init__(self, path):
            pass

        def get_company(self, company_id):
            return {"company_id": company_id, "name": "No Website", "website": None}

    monkeypatch.setattr(batch, "SQLiteRepository", MissingWebsiteRepository)
    try:
        batch.main(["company-123"])
    except ValueError as exc:
        assert "no official website" in str(exc)
    else:
        raise AssertionError("Expected missing official website to be rejected")



def test_batch_cli_can_skip_persistence(monkeypatch, capsys):
    monkeypatch.setattr(batch, "SQLiteRepository", FakeRepository)
    monkeypatch.setattr(
        batch,
        "fetch_discovered_research_pages",
        lambda website, **kwargs: {"pages": {}, "qualification_effect": "NONE"},
    )
    batch.main(["company-123", "--db", "test.sqlite3", "--no-persist"])
    result = json.loads(capsys.readouterr().out)
    assert result["persisted"] is False
    assert result["observations_persisted"] == 0
