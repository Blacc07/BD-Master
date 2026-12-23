import pytest
from bd_master.sources.stablecoin_evidence import StablecoinEvidenceError, assess_stablecoin_evidence

ADDR = "0x" + "a" * 40
OTHER = "0x" + "b" * 40
NOW = "2026-12-23T12:00:00+00:00"


def issuer(**kw):
    d = {"issuer_name": "Example Issuer", "asset_name": "Example Dollar",
         "official_site_url": "https://issuer.example", "source_page_url": "https://issuer.example/assets",
         "source_page_title": "Asset list",
         "excerpt": f"Example Issuer lists Example Dollar on chain 1 at contract {ADDR}; fiat backed.",
         "observed_at": "2026-12-20T10:00:00+00:00", "chain_id": "1",
         "token_contract": ADDR, "backing_type": "FIAT_BACKED"}
    d.update(kw)
    return d


def report(**kw):
    d = {"provider_name": "Independent Assurance LLP", "source_url": "https://assurance.example/report",
         "report_title": "Reserve report",
         "excerpt": f"Example Issuer Example Dollar chain 1 contract {ADDR}; reserve assets and liabilities are reported.",
         "published_at": "2026-11-15T00:00:00+00:00", "report_period_end": "2026-10-31",
         "issuer_name": "Example Issuer", "asset_name": "Example Dollar", "chain_id": "1", "token_contract": ADDR}
    d.update(kw)
    return d


def redemption(**kw):
    d = {"issuer_name": "Example Issuer", "asset_name": "Example Dollar",
         "source_page_url": "https://issuer.example/legal/redemption", "source_page_title": "Redemption policy",
         "excerpt": "Example Issuer describes redemption of Example Dollar subject to eligibility and applicable terms.",
         "observed_at": "2026-12-21T00:00:00+00:00"}
    d.update(kw)
    return d


def assess(i=None, a=None, r=None):
    return assess_stablecoin_evidence(issuer_disclosure=issuer() if i is None else i,
        reserve_attestation=report() if a is None else a,
        redemption_disclosure=redemption() if r is None else r, assessed_at=NOW)


def test_complete_evidence_is_supported_only_as_candidate():
    x = assess()
    assert x["assessment_status"] == "ASSESSMENT_SUPPORTED"
    assert x["classification"] == "FIAT_BACKED"
    assert x["stablecoin_status_verified"] is False
    assert x["reserves_verified"] is False
    assert x["qualification_usable"] is False


@pytest.mark.parametrize("kw", [{"token_contract": OTHER}, {"chain_id": "137"}])
def test_issuer_excerpt_must_match_exact_address_and_chain(kw):
    with pytest.raises(StablecoinEvidenceError, match="exact reference"):
        assess(i=issuer(**kw))


@pytest.mark.parametrize("kw", [{"token_contract": OTHER}, {"chain_id": "137"},
    {"asset_name": "Other Dollar"}, {"issuer_name": "Other Issuer"}])
def test_attestation_must_match_exact_asset(kw):
    with pytest.raises(StablecoinEvidenceError, match="match"):
        assess(a=report(**kw))


def test_attestation_must_be_on_distinct_domain():
    with pytest.raises(StablecoinEvidenceError, match="distinct"):
        assess(a=report(source_url="https://issuer.example/reserves"))


@pytest.mark.parametrize("url", ["http://assurance.example/x", "https://issuer.example.attacker.test/x",
                                 "https://user:pass@assurance.example/x"])
def test_attestation_rejects_unsafe_or_lookalike_urls(url):
    with pytest.raises(StablecoinEvidenceError):
        assess(a=report(source_url=url))


def test_stale_reserve_period_is_not_supported():
    x = assess(a=report(report_period_end="2026-01-01"))
    assert x["assessment_status"] == "INCOMPLETE_OR_STALE"
    assert x["reserve_evidence_status"] == "STALE_REPORT"


def test_missing_reserve_or_redemption_is_incomplete():
    x = assess_stablecoin_evidence(issuer_disclosure=issuer(), reserve_attestation=None,
        redemption_disclosure=redemption(), assessed_at=NOW)
    assert x["assessment_status"] == "INCOMPLETE_OR_STALE"
    x = assess_stablecoin_evidence(issuer_disclosure=issuer(), reserve_attestation=report(),
        redemption_disclosure=None, assessed_at=NOW)
    assert x["assessment_status"] == "INCOMPLETE_OR_STALE"


def test_missing_or_stale_issuer_evidence_is_unknown_not_rejected():
    x = assess_stablecoin_evidence(issuer_disclosure=None, reserve_attestation=None,
        redemption_disclosure=None, assessed_at=NOW)
    assert x["assessment_status"] == "UNKNOWN"
    assert x["reason"] == "ISSUER_IDENTITY_NOT_ESTABLISHED"
    x = assess(i=issuer(observed_at="2024-01-01T00:00:00+00:00"))
    assert x["assessment_status"] == "UNKNOWN"
    assert x["reason"] == "ISSUER_DISCLOSURE_STALE"


def test_redemption_requires_issuer_domain_and_explicit_redemption():
    with pytest.raises(StablecoinEvidenceError, match="official domain"):
        assess(r=redemption(source_page_url="https://third-party.example/redeem"))
    with pytest.raises(StablecoinEvidenceError, match="explicitly describe redemption"):
        assess(r=redemption(excerpt="Example Issuer Example Dollar can be converted to cash."))


def test_future_report_period_is_rejected():
    with pytest.raises(StablecoinEvidenceError, match="future"):
        assess(a=report(report_period_end="2027-01-01"))


def test_unknown_backing_claim_stays_unknown():
    assert assess(i=issuer(backing_type="UNKNOWN"))["classification"] == "UNKNOWN"


def test_symbol_is_not_used_for_identity():
    assert assess()["token_contract"] == ADDR
    assert "symbol" not in assess()
