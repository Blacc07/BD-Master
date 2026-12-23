import pytest

from bd_master.research.source_independence import (
    assess_source_independence,
    canonical_source_url,
    content_fingerprint,
)


def test_same_company_domain_includes_subdomains():
    result = assess_source_independence(
        "https://news.example.com/article",
        "https://example.com",
    )
    assert result["relationship_status"] == "SAME_COMPANY_DOMAIN"
    assert result["independent_publisher_verified"] is False


def test_known_affiliated_domain_is_not_independent():
    result = assess_source_independence(
        "https://publication.example.net/story",
        "https://company.example.com",
        known_affiliated_domains=["example.net"],
    )
    assert result["relationship_status"] == "KNOWN_AFFILIATED_DOMAIN"


def test_prior_same_publisher_is_identified():
    result = assess_source_independence(
        "https://publisher.test/new-story",
        "https://company.test",
        prior_source_urls=["publisher.test/old-story"],
    )
    assert result["relationship_status"] == "SAME_PUBLISHER_DOMAIN"


def test_exact_duplicate_content_across_domains_is_flagged():
    article = "The company launched a new institutional liquidity service."
    result = assess_source_independence(
        "https://publisher-b.test/story",
        "https://company.test",
        source_text=article,
        prior_content_fingerprints=[content_fingerprint(article)],
    )
    assert result["relationship_status"] == "DUPLICATE_CONTENT_ACROSS_DOMAINS"


def test_different_domain_without_affiliation_stays_unverified():
    result = assess_source_independence(
        "https://publisher.test/story",
        "https://company.test",
    )
    assert result["relationship_status"] == "DIFFERENT_DOMAIN_INDEPENDENCE_UNVERIFIED"
    assert result["independent_publisher_verified"] is False
    assert result["qualification_usable"] is False


def test_tracking_parameters_are_removed_from_canonical_url():
    assert canonical_source_url(
        "https://www.publisher.test/story/?utm_source=rss&b=2&a=1&fbclid=abc#section"
    ) == "https://publisher.test/story?a=1&b=2"


def test_rejects_insecure_or_nonstandard_source_urls():
    with pytest.raises(ValueError, match="standard-port HTTPS"):
        assess_source_independence(
            "http://publisher.test/story",
            "https://company.test",
        )
    with pytest.raises(ValueError, match="standard-port HTTPS"):
        assess_source_independence(
            "https://publisher.test:8443/story",
            "https://company.test",
        )


def test_content_fingerprint_normalizes_whitespace():
    assert content_fingerprint("A company\n\tlaunched   a service.") == content_fingerprint(
        "a company launched a service."
    )


def test_publisher_subdomain_is_grouped_with_prior_root_domain():
    result = assess_source_independence(
        "https://news.publisher.test/story",
        "https://company.test",
        prior_source_urls=["publisher.test/older-story"],
    )
    assert result["relationship_status"] == "SAME_PUBLISHER_DOMAIN"
