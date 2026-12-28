import pytest

from bd_master.database.repository import (
    LegacyReviewerMutationDisabled,
    SQLiteRepository,
)


@pytest.mark.parametrize(
    ("operation", "invoke"),
    [
        ("signal review", lambda repo: repo.update_signal_review("signal-1", "IN_REVIEW", "forged-actor")),
        ("signal promotion", lambda repo: repo.promote_signal(
            "signal-1", "Example", "https://example.com",
            "https://example.com/about", "identity excerpt", "forged-actor",
        )),
        ("HFT independent evidence review", lambda repo: repo.review_hft_independent_evidence(
            "company-1", "market_making_hft", "verified_company_trading_activity",
            "https://independent.example/report", "forged-actor",
            company_attribution_confirmed=True, claim_attribution_confirmed=True,
            source_independence_confirmed=True, notes="independent review notes",
        )),
        ("first-party verification review", lambda repo: repo.review_first_party_verification(
            "company-1", 1, "APPROVE", "forged-actor",
        )),
        ("public contact candidate review", lambda repo: repo.review_public_contact_candidate(
            "company-1", 1, "REJECT", "forged-actor",
        )),
        ("HFT external corroboration review", lambda repo: repo.review_hft_external_corroboration(
            "company-1", 1, "REJECT", "forged-actor",
        )),
        ("crypto payment claim review", lambda repo: repo.review_crypto_payment_metric_claim(
            "company-1", 1, "REJECT", "forged-actor",
        )),
        ("pipeline evidence creation", lambda repo: repo.add_evidence(
            "company-1", "market_making_hft", None, "forged-actor",
        )),
        ("public contact creation", lambda repo: repo.add_contact(
            "company-1", None, "forged-actor",
        )),
        ("reviewed commercial metric creation", lambda repo: repo.save_reviewed_commercial_metric(
            "company-1", "market_making_hft", "market_activity", 50,
            "https://example.com/market", "2026-12-25T10:00:00+00:00",
            "test method", "forged-reviewer",
        )),
        ("pipeline qualification", lambda repo: repo.qualify_opportunity(
            "company-1", "market_making_hft", "forged-actor",
        )),
    ],
)
def test_actor_label_repository_review_methods_are_disabled(tmp_path, operation, invoke):
    repository = SQLiteRepository(tmp_path / "legacy-review.sqlite3")
    with pytest.raises(LegacyReviewerMutationDisabled, match="authenticated reviewer mutation service"):
        invoke(repository)
