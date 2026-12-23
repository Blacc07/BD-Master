from unittest.mock import patch

import pytest

from bd_master.research.first_party import fetch_discovered_research_pages


def discovery():
    return {
        "candidate_urls": {
            "issuer_asset_registry": [
                {"url": "https://issuer.example/assets-weak", "link_text": "Token assets", "match_score": 1},
                {"url": "https://issuer.example/assets-strong", "link_text": "Supported token asset registry", "match_score": 3},
            ],
            "reserve_transparency": [
                {"url": "https://issuer.example/reserves", "link_text": "Reserve report", "match_score": 2},
            ],
            "redemption": [],
        }
    }


def test_batch_fetch_selects_top_candidate_per_category_and_keeps_unreviewed():
    def fetch(official, url, purpose):
        return {
            "source_url": url,
            "purpose": purpose,
            "review_status": "UNREVIEWED",
            "qualification_effect": "NONE_REQUIRES_HUMAN_EVIDENCE_CAPTURE",
        }

    with patch("bd_master.research.first_party.discover_first_party_research_links", return_value=discovery()) as discover, \
         patch("bd_master.research.first_party.inspect_first_party_page", side_effect=fetch) as inspect:
        result = fetch_discovered_research_pages("https://issuer.example", max_per_category=1)

    discover.assert_called_once_with("https://issuer.example", max_candidates=50)
    assert inspect.call_count == 2
    assert result["candidate_pages_attempted"] == 2
    assert result["candidate_pages_fetched"] == 2
    assert result["pages"]["issuer_asset_registry"][0]["url"].endswith("assets-strong")
    assert result["pages"]["issuer_asset_registry"][0]["status"] == "FETCHED_UNREVIEWED"
    assert result["pages"]["redemption"] == []
    assert result["persisted"] is False
    assert result["qualification_effect"] == "NONE"


def test_batch_fetch_records_individual_failure_and_continues():
    def fetch(official, url, purpose):
        if purpose == "issuer_asset_registry":
            raise ValueError("candidate fetch failed")
        return {"source_url": url, "review_status": "UNREVIEWED"}

    with patch("bd_master.research.first_party.discover_first_party_research_links", return_value=discovery()), \
         patch("bd_master.research.first_party.inspect_first_party_page", side_effect=fetch):
        result = fetch_discovered_research_pages("https://issuer.example")

    assert result["candidate_pages_attempted"] == 2
    assert result["candidate_pages_fetched"] == 1
    failed = result["pages"]["issuer_asset_registry"][0]
    assert failed["status"] == "FETCH_FAILED"
    assert failed["error"] == "candidate fetch failed"
    assert result["pages"]["reserve_transparency"][0]["status"] == "FETCHED_UNREVIEWED"


def test_batch_fetch_can_skip_weak_candidates():
    with patch("bd_master.research.first_party.discover_first_party_research_links", return_value=discovery()), \
         patch("bd_master.research.first_party.inspect_first_party_page") as inspect:
        result = fetch_discovered_research_pages(
            "https://issuer.example", max_per_category=2, min_match_score=3
        )
    assert inspect.call_count == 1
    assert inspect.call_args.args[1].endswith("assets-strong")
    assert result["candidate_pages_attempted"] == 1


@pytest.mark.parametrize("kwargs", [
    {"max_per_category": 0},
    {"max_per_category": 4},
    {"max_per_category": True},
    {"min_match_score": 0},
    {"min_match_score": 21},
])
def test_batch_fetch_rejects_unsafe_or_invalid_limits(kwargs):
    with pytest.raises(ValueError):
        fetch_discovered_research_pages("https://issuer.example", **kwargs)
