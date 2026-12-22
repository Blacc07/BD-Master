import pytest
from bd_master.models import Company, Evidence
from bd_master.deduplication.match import same_company, normalize_domain


def test_evidence_rejects_invalid_url():
    with pytest.raises(ValueError):
        Evidence("Unknown", "not-a-url", "claim", "excerpt")


def test_domain_normalization():
    assert normalize_domain("https://www.Example.com/path") == "example.com"


def test_same_domain_is_duplicate_candidate():
    a = Company("Example Inc", "https://example.com")
    b = Company("Example Holdings", "https://www.example.com/about")
    assert same_company(a, b)


def test_different_companies_do_not_match():
    a = Company("Alpha", "https://alpha.example")
    b = Company("Beta", "https://beta.example")
    assert not same_company(a, b)
