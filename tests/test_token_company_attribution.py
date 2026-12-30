import pytest

from bd_master.research.token_company_attribution import (
    TokenCompanyAttributionError,
    verify_token_company_attribution,
    attach_token_company_attributions,
    research_first_party_token_company_attributions,
)

ADDRESS = "0x" + "a" * 40


def evidence(**overrides):
    values = {
        "company_name": "Example Foundation",
        "official_website": "https://example.org",
        "source_page_url": "https://docs.example.org/token",
        "source_page_title": "Official token documentation",
        "excerpt": f"Example Foundation developed the token identified by contract address {ADDRESS} for its ecosystem.",
        "observed_at": "2026-12-30T12:00:00+00:00",
        "chain_id": "ethereum",
        "token_address": ADDRESS,
    }
    values.update(overrides)
    return verify_token_company_attribution(**values)


def test_exact_first_party_address_and_explicit_relationship_verify_attribution():
    result = evidence()
    assert result["attribution_status"] == "VERIFIED_FIRST_PARTY_TOKEN_COMPANY_RELATIONSHIP"
    assert result["company_relationship_roles"] == ["DEVELOPER"]
    assert result["ticker_or_name_only_match_used"] is False
    assert result["qualification_usable"] is False
    assert result["purchase_intent_confirmed"] is False


def test_ticker_or_name_without_exact_address_is_rejected():
    with pytest.raises(TokenCompanyAttributionError, match="exact token address"):
        evidence(excerpt="Example Foundation developed the EXM token for its ecosystem.")


def test_exact_address_without_explicit_company_name_is_rejected():
    with pytest.raises(TokenCompanyAttributionError, match="explicitly name"):
        evidence(excerpt=f"The token was developed with contract address {ADDRESS} for the ecosystem.")


def test_exact_address_without_explicit_relationship_is_rejected():
    with pytest.raises(TokenCompanyAttributionError, match="role"):
        evidence(excerpt=f"Example Foundation documentation lists contract address {ADDRESS} for reference.")


@pytest.mark.parametrize("url", [
    "http://example.org/token",
    "https://example.org.attacker.test/token",
    "https://user:pass@example.org/token",
])
def test_external_or_unsafe_source_is_rejected(url):
    with pytest.raises(TokenCompanyAttributionError):
        evidence(source_page_url=url)


def test_unrelated_company_domain_is_rejected():
    with pytest.raises(TokenCompanyAttributionError, match="official company domain"):
        evidence(source_page_url="https://other.example/token")


def test_naive_timestamp_is_rejected():
    with pytest.raises(TokenCompanyAttributionError, match="timezone"):
        evidence(observed_at="2026-12-30T12:00:00")


def test_invalid_contract_address_is_rejected():
    with pytest.raises(TokenCompanyAttributionError, match="exact supported"):
        evidence(token_address="EXM")



def test_attachment_requires_exact_chain_and_contract_address():
    candidate = {"chain_id": "ethereum", "token_address": ADDRESS, "token_symbol": "EXM"}
    report = attach_token_company_attributions([candidate], [{
        "company_name": "Example Foundation",
        "official_website": "https://example.org",
        "source_page_url": "https://docs.example.org/token",
        "source_page_title": "Official token documentation",
        "excerpt": f"Example Foundation developed the token identified by contract address {ADDRESS} for its ecosystem.",
        "observed_at": "2026-12-30T12:00:00+00:00",
        "chain_id": "ethereum",
        "token_address": ADDRESS,
    }])
    assert report["attributions_attached"] == 1
    assert candidate["company_attribution"]["attribution_status"] == "VERIFIED_FIRST_PARTY_TOKEN_COMPANY_RELATIONSHIP"
    assert candidate["company_attribution"]["qualification_effect"] == "NONE"


def test_attachment_does_not_match_ticker_or_ambiguous_candidates():
    first = {"chain_id": "ethereum", "token_address": ADDRESS, "token_symbol": "EXM"}
    second = {"chain_id": "ethereum", "token_address": ADDRESS, "token_symbol": "EXM"}
    report = attach_token_company_attributions([first, second], [{
        "company_name": "Example Foundation",
        "official_website": "https://example.org",
        "source_page_url": "https://docs.example.org/token",
        "source_page_title": "Official token documentation",
        "excerpt": f"Example Foundation developed the token identified by contract address {ADDRESS} for its ecosystem.",
        "observed_at": "2026-12-30T12:00:00+00:00",
        "chain_id": "ethereum",
        "token_address": ADDRESS,
    }])
    assert report["attributions_attached"] == 0
    assert report["evidence_records_rejected"][0]["matching_candidate_count"] == 2
    assert first["company_attribution"]["attribution_status"] == "UNVERIFIED"



def test_conflicting_company_attribution_is_not_silently_overwritten():
    candidate = {
        "chain_id": "ethereum",
        "token_address": ADDRESS,
        "company_attribution": {
            "attribution_status": "VERIFIED_FIRST_PARTY_TOKEN_COMPANY_RELATIONSHIP",
            "company_name": "Different Entity",
            "source_page_url": "https://different.example/token",
        },
    }
    report = attach_token_company_attributions([candidate], [{
        "company_name": "Example Foundation",
        "official_website": "https://example.org",
        "source_page_url": "https://docs.example.org/token",
        "source_page_title": "Official token documentation",
        "excerpt": f"Example Foundation developed the token identified by contract address {ADDRESS} for its ecosystem.",
        "observed_at": "2026-12-30T12:00:00+00:00",
        "chain_id": "ethereum",
        "token_address": ADDRESS,
    }])
    assert report["attributions_attached"] == 0
    assert "Conflicting" in report["evidence_records_rejected"][0]["reason"]
    assert candidate["company_attribution"]["company_name"] == "Different Entity"



def test_automated_first_party_research_attaches_exact_company_token_evidence(monkeypatch):
    import bd_master.research.token_company_attribution as attribution

    candidate = {"chain_id": "ethereum", "token_address": ADDRESS, "token_symbol": "EXM"}
    def fake_fetch(website, **kwargs):
        return {
            "candidate_pages_attempted": 1,
            "candidate_pages_fetched": 1,
            "pages": {
                "issuer_asset_registry": [{
                    "status": "FETCHED_UNREVIEWED",
                    "observation": {
                        "source_url": "https://example.org/token",
                        "page_title": "Official token registry",
                        "text": f"Example Foundation developed the token identified by contract address {ADDRESS} for its ecosystem.",
                        "retrieved_at": "2026-12-30T12:00:00+00:00",
                    },
                }]
            },
        }
    monkeypatch.setattr(attribution, "fetch_discovered_research_pages", fake_fetch)
    report = research_first_party_token_company_attributions([candidate], [{
        "company_name": "Example Foundation",
        "official_website": "https://example.org",
        "chain_id": "ethereum",
        "token_address": ADDRESS,
    }])
    assert report["evidence_records_discovered"] == 1
    assert report["attachment"]["attributions_attached"] == 1
    assert candidate["company_attribution"]["company_name"] == "Example Foundation"


def test_automated_first_party_research_does_not_attribute_name_or_ticker_only(monkeypatch):
    import bd_master.research.token_company_attribution as attribution

    candidate = {"chain_id": "ethereum", "token_address": ADDRESS, "token_symbol": "EXM"}
    def fake_fetch(website, **kwargs):
        return {
            "candidate_pages_attempted": 1,
            "candidate_pages_fetched": 1,
            "pages": {
                "issuer_asset_registry": [{
                    "status": "FETCHED_UNREVIEWED",
                    "observation": {
                        "source_url": "https://example.org/token",
                        "page_title": "EXM token",
                        "text": "Example Foundation operates an ecosystem token but publishes no contract address.",
                        "retrieved_at": "2026-12-30T12:00:00+00:00",
                    },
                }]
            },
        }
    monkeypatch.setattr(attribution, "fetch_discovered_research_pages", fake_fetch)
    report = research_first_party_token_company_attributions([candidate], [{
        "company_name": "Example Foundation",
        "official_website": "https://example.org",
        "chain_id": "ethereum",
        "token_address": ADDRESS,
    }])
    assert report["evidence_records_discovered"] == 0
    assert candidate["company_attribution"]["attribution_status"] == "UNVERIFIED"



def test_automated_research_rejects_malformed_seed_without_network(monkeypatch):
    import bd_master.research.token_company_attribution as attribution

    def fail_if_called(*args, **kwargs):
        raise AssertionError("invalid seed must be rejected before network access")
    monkeypatch.setattr(attribution, "fetch_discovered_research_pages", fail_if_called)
    candidate = {"chain_id": "ethereum", "token_address": ADDRESS}
    report = research_first_party_token_company_attributions([candidate], [{
        "company_name": "Example Foundation",
        "official_website": "https://example.org",
        "chain_id": None,
        "token_address": "EXM",
    }])
    assert report["company_seeds_rejected"]
    assert report["evidence_records_discovered"] == 0
    assert candidate["company_attribution"]["attribution_status"] == "UNVERIFIED"



def test_malformed_url_port_is_rejected_as_bad_attribution_evidence():
    with pytest.raises(TokenCompanyAttributionError, match="safe HTTPS URL"):
        evidence(source_page_url="https://example.org:invalid/token")
