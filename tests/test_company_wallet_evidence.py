import pytest

from bd_master.sources.company_wallet_evidence import (
    FirstPartyEvidenceError,
    record_payment_use_disclosure,
    record_wallet_disclosure,
)

SITE = "https://example.com"
PAGE = "https://www.example.com/docs/payments"
ADDRESS = "0x" + "a" * 40
TIME = "2026-12-23T08:30:00+00:00"


def wallet_evidence(**overrides):
    values = {
        "company_name": "Example Ltd",
        "official_site_url": SITE,
        "source_page_url": PAGE,
        "source_page_title": "Supported settlement wallets",
        "excerpt": f"Our official treasury documentation lists the receiving wallet {ADDRESS} for operational settlement.",
        "observed_at": TIME,
        "chain_id": "1",
        "wallet_address": ADDRESS,
    }
    values.update(overrides)
    return record_wallet_disclosure(**values)


def payment_evidence(**overrides):
    values = {
        "company_name": "Example Ltd",
        "official_site_url": SITE,
        "source_page_url": PAGE,
        "source_page_title": "Crypto checkout",
        "excerpt": "Merchants can accept stablecoin payments at checkout and receive settlement in USDC.",
        "observed_at": TIME,
    }
    values.update(overrides)
    return record_payment_use_disclosure(**values)


def test_wallet_disclosure_records_exact_address_and_preserves_uncertainty():
    result = wallet_evidence()
    assert result["wallet_address"] == ADDRESS
    assert result["attribution_status"] == "FIRST_PARTY_DISCLOSURE_CANDIDATE"
    assert result["ownership_cryptographically_verified"] is False
    assert result["payment_activity_proven"] is False
    assert result["qualification_usable"] is False


def test_wallet_disclosure_requires_exact_address_in_excerpt():
    with pytest.raises(FirstPartyEvidenceError, match="exact wallet"):
        wallet_evidence(excerpt="Our company uses an Ethereum wallet for treasury settlement purposes.")


@pytest.mark.parametrize("url", [
    "http://example.com/page",
    "https://example.com.evil.test/page",
    "https://evil-example.com/page",
    "https://user:pass@example.com/page",
])
def test_wallet_disclosure_rejects_non_official_or_unsafe_source(url):
    with pytest.raises(FirstPartyEvidenceError):
        wallet_evidence(source_page_url=url)


def test_wallet_disclosure_accepts_official_subdomain_but_not_lookalike():
    assert wallet_evidence(source_page_url="https://support.example.com/wallet").get("qualification_usable") is False
    with pytest.raises(FirstPartyEvidenceError):
        wallet_evidence(source_page_url="https://example.com.attacker.test/wallet")


@pytest.mark.parametrize("chain,address", [
    ("1.0", ADDRESS),
    ("0", ADDRESS),
    ("1", "0x1234"),
])
def test_wallet_disclosure_rejects_invalid_chain_or_address(chain, address):
    with pytest.raises(FirstPartyEvidenceError):
        wallet_evidence(chain_id=chain, wallet_address=address)


def test_wallet_disclosure_requires_timezone_and_meaningful_excerpt():
    with pytest.raises(FirstPartyEvidenceError, match="timezone"):
        wallet_evidence(observed_at="2026-12-23T08:30:00")
    with pytest.raises(FirstPartyEvidenceError, match="excerpt"):
        wallet_evidence(excerpt="short")


def test_payment_disclosure_is_candidate_only_and_not_adoption_proof():
    result = payment_evidence()
    assert result["disclosure_status"] == "FIRST_PARTY_PAYMENT_CLAIM_CANDIDATE"
    assert result["wallet_linked"] is False
    assert result["actual_transactions_verified"] is False
    assert result["merchant_adoption_proven"] is False
    assert result["qualification_usable"] is False


def test_payment_disclosure_requires_crypto_and_payment_acceptance_context():
    with pytest.raises(FirstPartyEvidenceError, match="explicitly connect"):
        payment_evidence(excerpt="We provide payment services to business customers.")
    with pytest.raises(FirstPartyEvidenceError, match="explicitly connect"):
        payment_evidence(excerpt="We support stablecoins for treasury management and investments.")


def test_payment_disclosure_rejects_external_source_domain():
    with pytest.raises(FirstPartyEvidenceError, match="official company domain"):
        payment_evidence(source_page_url="https://random-review-site.test/example")
