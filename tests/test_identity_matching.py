import pytest

from bd_master.research.identity_matching import match_signal_to_companies


def signal(**overrides):
    item = {
        "signal_id": "sig-1", "pipeline": "market_making_hft",
        "article_url": "https://news.example.net/story",
        "title": "Example Markets expands institutional market-making",
        "summary": "Example Markets provides liquidity to digital asset venues.",
        "published_at": "2026-12-22T10:00:00Z",
        "observed_at": "2026-12-23T10:00:00Z",
    }
    item.update(overrides)
    return item


def companies():
    return [
        {"company_id": "co-1", "name": "Example Markets", "website": "https://examplemarkets.com"},
    ]


def test_exact_full_company_name_creates_unreviewed_candidate_only():
    result = match_signal_to_companies(signal(), companies())
    assert len(result) == 1
    assert result[0]["match_method"] == "EXACT_COMPANY_NAME_MENTION"
    assert result[0]["status"] == "IDENTITY_MATCH_CANDIDATE"
    assert result[0]["review_status"] == "UNREVIEWED"
    assert result[0]["qualification_usable"] is False


def test_exact_official_domain_mention_is_stronger_than_name_match():
    result = match_signal_to_companies(
        signal(title="examplemarkets.com launches new liquidity service"), companies()
    )
    assert result[0]["match_method"] == "EXACT_OFFICIAL_DOMAIN_MENTION"


def test_partial_or_fuzzy_company_name_does_not_match():
    result = match_signal_to_companies(
        signal(title="Example Market expands", summary="Example market activity"),
        companies(),
    )
    assert result == []


def test_single_word_company_name_is_not_used_for_unattended_attribution():
    result = match_signal_to_companies(
        signal(title="Acme announces crypto payments"),
        [{"company_id": "co-2", "name": "Acme", "website": "https://acme.example"}],
    )
    assert result == []


def test_name_collision_is_marked_ambiguous():
    choices = companies() + [
        {"company_id": "co-2", "name": "Example Markets", "website": "https://examplemarkets.io"},
    ]
    result = match_signal_to_companies(signal(), choices)
    assert len(result) == 2
    assert {item["status"] for item in result} == {"AMBIGUOUS_IDENTITY_CANDIDATE"}


def test_non_https_article_is_rejected():
    with pytest.raises(ValueError, match="HTTPS"):
        match_signal_to_companies(signal(article_url="http://news.example.net/story"), companies())


def test_pipeline_and_source_are_preserved_without_qualification_effect():
    result = match_signal_to_companies(
        signal(pipeline="crypto_payments", title="Example Markets launches merchant stablecoin payments"),
        companies(),
    )
    assert result[0]["pipeline"] == "crypto_payments"
    assert result[0]["qualification_usable"] is False
