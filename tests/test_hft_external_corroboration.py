import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from bd_master.database.repository import SQLiteRepository
from bd_master.models import Company
from bd_master.research.hft_external_corroboration import assess_hft_external_article


def company():
    return Company("Example Markets", "https://company.example.com")


def article(**overrides):
    item = {
        "source_url": "https://industry.example.net/story/example-markets",
        "page_title": "Example Markets expands institutional market-making",
        "extracted_text": (
            "Example Markets provides market making and liquidity provision "
            "for institutional digital asset venues."
        ),
        "retrieved_at": "2026-12-23T10:00:00+00:00",
        "published_at": "2026-12-22T09:00:00Z",
    }
    item.update(overrides)
    return item


def assess(observation=None, **kwargs):
    return assess_hft_external_article(
        {"company_id": "company-1", "name": "Example Markets"},
        "https://company.example.com",
        observation or article(),
        as_of=datetime(2026, 12, 24, tzinfo=timezone.utc),
        **kwargs,
    )


def test_exact_company_identity_and_explicit_hft_activity_are_candidates():
    result = assess()
    assert result["status"] == "EXTERNAL_HFT_ACTIVITY_CANDIDATE"
    assert result["identity_match"] == "EXACT_COMPANY_NAME"
    assert result["activity_claims"][0]["claim_category"] == "MARKET_MAKING"
    assert result["review_status"] == "UNREVIEWED"
    assert result["qualification_usable"] is False


def test_official_domain_mention_can_attribute_article_without_name():
    result = assess(article(
        page_title="Institutional liquidity services",
        extracted_text="The company at company.example.com provides market making.",
    ))
    assert result["identity_match"] == "EXACT_OFFICIAL_DOMAIN"
    assert result["status"] == "EXTERNAL_HFT_ACTIVITY_CANDIDATE"


def test_ambiguous_short_or_single_word_company_name_is_not_attributed():
    with pytest.raises(ValueError, match="explicitly identify"):
        assess_hft_external_article(
            {"company_id": "c", "name": "Atlas"},
            "https://atlas.example.com",
            article(page_title="Atlas market making", extracted_text="Atlas provides liquidity."),
        )


def test_unrelated_article_is_rejected():
    with pytest.raises(ValueError, match="explicitly identify"):
        assess(article(page_title="Market making trends", extracted_text="Several firms provide liquidity."))


def test_negated_hft_activity_does_not_create_claim():
    result = assess(article(
        page_title="Example Markets strategy update",
        extracted_text="Example Markets no longer provides market making services.",
    ))
    assert result["status"] == "NO_EXPLICIT_HFT_ACTIVITY_MATCH"
    assert result["activity_claims"] == []


def test_stale_article_is_retained_but_has_no_activity_claims():
    result = assess(article(published_at="2026-08-01T10:00:00Z"))
    assert result["status"] == "STALE_ARTICLE"
    assert result["freshness"] == "STALE"
    assert result["activity_claims"] == []


def test_missing_publication_date_is_unknown_not_current_activity():
    result = assess(article(published_at=None))
    assert result["status"] == "PUBLICATION_DATE_UNKNOWN"
    assert result["freshness"] == "UNKNOWN"
    assert result["activity_claims"] == []


def test_future_publication_date_is_rejected():
    with pytest.raises(ValueError, match="publication timestamp"):
        assess(article(published_at="2027-01-01T00:00:00Z"))


def test_future_timestamp_is_rejected():
    with pytest.raises(ValueError, match="future"):
        assess(article(retrieved_at="2027-01-01T00:00:00Z"))


def test_same_company_domain_is_rejected():
    with pytest.raises(ValueError, match="separate"):
        assess(article(source_url="https://news.company.example.com/story"))


def test_known_affiliated_domain_is_not_independent_support():
    result = assess(known_affiliated_domains=["example.net"])
    assert result["status"] == "NON_INDEPENDENT_SOURCE"
    assert result["independence_assessment"] == "KNOWN_AFFILIATED_DOMAIN"


def test_prior_publisher_domain_is_not_independent_support():
    result = assess(prior_source_urls=["https://industry.example.net/older-story"])
    assert result["status"] == "NON_INDEPENDENT_SOURCE"


def test_duplicate_article_content_is_not_independent_support():
    from bd_master.research.source_independence import content_fingerprint
    body = article()["extracted_text"]
    result = assess(prior_content_fingerprints=[content_fingerprint(body)])
    assert result["status"] == "NON_INDEPENDENT_SOURCE"


def test_insecure_article_url_is_rejected():
    with pytest.raises(ValueError, match="HTTPS"):
        assess(article(source_url="http://industry.example.net/story"))


def test_article_retrieval_timestamp_must_be_timezone_aware():
    with pytest.raises(ValueError, match="timezone"):
        assess(article(retrieved_at="2026-12-23T10:00:00"))


def test_persist_hft_external_candidate_is_idempotent_and_non_qualifying(tmp_path):
    repo = SQLiteRepository(tmp_path / "hft-external.sqlite3")
    item = company()
    repo.save_company(item)
    candidate = assess_hft_external_article(
        {"company_id": item.company_id, "name": item.name},
        item.website,
        article(),
        as_of=datetime(2026, 12, 24, tzinfo=timezone.utc),
    )
    first = repo.save_hft_external_corroboration(item.company_id, candidate)
    second = repo.save_hft_external_corroboration(item.company_id, candidate)
    assert first == second
    records = repo.list_hft_external_corroboration(item.company_id)
    assert len(records) == 1
    assert records[0]["review_status"] == "UNREVIEWED"
    assert records[0]["qualification_usable"] == 0
    from bd_master.qualification.reviewed_evidence import build_reviewed_evidence_payload
    from bd_master.qualification.decision import evaluate_candidate
    payload = build_reviewed_evidence_payload(
        repo, item.company_id, "market_making_hft",
        {}, as_of=datetime(2026, 12, 24, tzinfo=timezone.utc),
    )
    decision = evaluate_candidate(payload, as_of=datetime(2026, 12, 24, tzinfo=timezone.utc))
    assert decision.submission_eligible is False
    assert all(value != "PASS" for value in payload["hard_checks"].values())
    with sqlite3.connect(tmp_path / "hft-external.sqlite3") as db:
        assert db.execute("SELECT COUNT(*) FROM evidence").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM reviewed_commercial_metrics").fetchone()[0] == 0
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            db.execute("DELETE FROM hft_external_corroboration WHERE corroboration_id=?", (first,))
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            db.execute("UPDATE hft_external_corroboration SET review_status='REVIEWED' WHERE corroboration_id=?", (first,))


def test_repository_rejects_wrong_company_and_qualifying_candidate(tmp_path):
    repo = SQLiteRepository(tmp_path / "hft-external.sqlite3")
    item = company()
    repo.save_company(item)
    candidate = assess_hft_external_article(
        {"company_id": item.company_id, "name": item.name},
        item.website,
        article(),
        as_of=datetime(2026, 12, 24, tzinfo=timezone.utc),
    )
    invalid = dict(candidate, company_id="another-company")
    with pytest.raises(ValueError, match="non-qualifying"):
        repo.save_hft_external_corroboration(item.company_id, invalid)
    invalid = dict(candidate, qualification_usable=True)
    with pytest.raises(ValueError, match="non-qualifying"):
        repo.save_hft_external_corroboration(item.company_id, invalid)


def test_repository_rejects_claims_with_unverified_or_inconsistent_provenance(tmp_path):
    repo = SQLiteRepository(tmp_path / "hft-external.sqlite3")
    item = company()
    repo.save_company(item)
    candidate = assess_hft_external_article(
        {"company_id": item.company_id, "name": item.name},
        item.website,
        article(),
        as_of=datetime(2026, 12, 24, tzinfo=timezone.utc),
    )
    invalid = dict(candidate)
    invalid["source_provenance"] = dict(candidate["source_provenance"])
    invalid["source_provenance"]["independent_publisher_verified"] = True
    with pytest.raises(ValueError, match="independence must remain unverified"):
        repo.save_hft_external_corroboration(item.company_id, invalid)

    invalid = dict(candidate, freshness="STALE")
    with pytest.raises(ValueError, match="cannot contain activity claims"):
        repo.save_hft_external_corroboration(item.company_id, invalid)

    invalid = dict(candidate)
    invalid["activity_claims"] = [dict(candidate["activity_claims"][0], claim_category="BUYING_SIGNAL")]
    with pytest.raises(ValueError, match="allowed, unreviewed"):
        repo.save_hft_external_corroboration(item.company_id, invalid)


def persisted_review_candidate(tmp_path, *, published_at="2026-12-22T09:00:00Z", database_name="hft-review"):
    tmp_path.mkdir(parents=True, exist_ok=True)
    repository = SQLiteRepository(tmp_path / f"{database_name}.sqlite3")
    registered = company()
    repository.save_company(registered)
    candidate = assess_hft_external_article(
        {"company_id": registered.company_id, "name": registered.name},
        registered.website,
        article(published_at=published_at),
        as_of=datetime(2026, 12, 24, tzinfo=timezone.utc),
    )
    candidate_id = repository.save_hft_external_corroboration(
        registered.company_id, candidate, actor="test-research",
    )
    return repository, registered, candidate_id


def test_analyst_approval_atomically_creates_reviewed_hft_evidence_and_metric(tmp_path):
    repository, registered, candidate_id = persisted_review_candidate(tmp_path)
    result = repository.review_hft_external_corroboration(
        registered.company_id, candidate_id, "APPROVE_AS_EVIDENCE", "analyst-1",
        claim_category="MARKET_MAKING",
        metric_name="liquidity_and_trading_activity",
        metric_value=84,
        method="Analyst reviewed the article, attribution and HFT activity against the internal rubric.",
        evidence_confidence=0.88,
        company_attribution_confirmed=True,
        activity_claim_attribution_confirmed=True,
        independent_publisher_confirmed=True,
        notes="Publisher ownership and company attribution checked.",
    )
    assert result["decision"] == "APPROVE_AS_EVIDENCE"
    assert result["metric_id"] is not None
    assert result["evidence_id"] is not None
    metrics = repository.list_reviewed_commercial_metrics(
        registered.company_id, "market_making_hft",
    )
    assert metrics["liquidity_and_trading_activity"]["value"] == 84
    evidence = repository.list_pipeline_evidence(
        registered.company_id, "market_making_hft",
    )
    assert len(evidence) == 1
    assert evidence[0]["claim"] == "market_making_or_hft_activity"
    candidates = repository.list_hft_external_corroboration(registered.company_id)
    assert candidates[0]["review_decision"] == "APPROVE_AS_EVIDENCE"
    assert candidates[0]["reviewer"] == "analyst-1"
    assert candidates[0]["review_status"] == "UNREVIEWED"
    assert candidates[0]["qualification_usable"] == 0
    assert candidates[0]["candidate"]["review_status"] == "UNREVIEWED"
    assert candidates[0]["candidate"]["qualification_usable"] is False
    with sqlite3.connect(repository.database_path) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM hft_external_corroboration_reviews"
        ).fetchone()[0] == 1
        assert connection.execute(
            "SELECT COUNT(*) FROM audit_events WHERE action='hft_external_corroboration_reviewed'"
        ).fetchone()[0] == 1


def test_hft_approval_requires_explicit_attribution_and_independence_attestations(tmp_path):
    repository, registered, candidate_id = persisted_review_candidate(tmp_path)
    with pytest.raises(ValueError, match="confirm exact company attribution"):
        repository.review_hft_external_corroboration(
            registered.company_id, candidate_id, "APPROVE_AS_EVIDENCE", "analyst-1",
            claim_category="MARKET_MAKING",
            metric_name="liquidity_and_trading_activity", metric_value=70,
            method="Reviewed", evidence_confidence=0.8,
            activity_claim_attribution_confirmed=True,
            independent_publisher_confirmed=True,
        )
    assert repository.list_pipeline_evidence(registered.company_id, "market_making_hft") == []
    assert repository.list_reviewed_commercial_metrics(registered.company_id, "market_making_hft") == {}
    with pytest.raises(ValueError, match="independent publisher ownership"):
        repository.review_hft_external_corroboration(
            registered.company_id, candidate_id, "APPROVE_AS_EVIDENCE", "analyst-1",
            claim_category="MARKET_MAKING",
            metric_name="liquidity_and_trading_activity", metric_value=70,
            method="Reviewed", evidence_confidence=0.8,
            company_attribution_confirmed=True,
            activity_claim_attribution_confirmed=True,
        )
    with pytest.raises(ValueError, match="selected activity excerpt"):
        repository.review_hft_external_corroboration(
            registered.company_id, candidate_id, "APPROVE_AS_EVIDENCE", "analyst-1",
            claim_category="MARKET_MAKING",
            metric_name="liquidity_and_trading_activity", metric_value=70,
            method="Reviewed", evidence_confidence=0.8,
            company_attribution_confirmed=True,
            independent_publisher_confirmed=True,
        )


def test_hft_approval_rejects_stale_article_and_metric_claim_mismatch(tmp_path):
    repository, registered, candidate_id = persisted_review_candidate(
        tmp_path, published_at="2026-08-01T09:00:00Z",
    )
    with pytest.raises(ValueError, match="Only fresh"):
        repository.review_hft_external_corroboration(
            registered.company_id, candidate_id, "APPROVE_AS_EVIDENCE", "analyst-1",
            claim_category="MARKET_MAKING",
            metric_name="liquidity_and_trading_activity", metric_value=70,
            method="Reviewed", evidence_confidence=0.8,
            company_attribution_confirmed=True, activity_claim_attribution_confirmed=True, independent_publisher_confirmed=True,
        )
    repository2, registered2, candidate_id2 = persisted_review_candidate(
        tmp_path, database_name="hft-review-mismatch",
    )
    with pytest.raises(ValueError, match="not supported"):
        repository2.review_hft_external_corroboration(
            registered2.company_id, candidate_id2, "APPROVE_AS_EVIDENCE", "analyst-1",
            claim_category="INSTITUTIONAL_MARKET_ACTIVITY",
            metric_name="liquidity_and_trading_activity", metric_value=70,
            method="Reviewed", evidence_confidence=0.8,
            company_attribution_confirmed=True, activity_claim_attribution_confirmed=True, independent_publisher_confirmed=True,
        )


def test_rejected_hft_candidate_is_immutable_and_creates_no_evidence_or_metric(tmp_path):
    repository, registered, candidate_id = persisted_review_candidate(tmp_path)
    result = repository.review_hft_external_corroboration(
        registered.company_id, candidate_id, "REJECT", "analyst-2",
        notes="Publisher independence could not be established.",
    )
    assert result["decision"] == "REJECT"
    assert result["metric_id"] is None
    assert result["evidence_id"] is None
    assert repository.list_pipeline_evidence(registered.company_id, "market_making_hft") == []
    assert repository.list_reviewed_commercial_metrics(registered.company_id, "market_making_hft") == {}
    with pytest.raises(ValueError, match="already has an immutable review"):
        repository.review_hft_external_corroboration(
            registered.company_id, candidate_id, "REJECT", "analyst-3",
        )
    with sqlite3.connect(repository.database_path) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            connection.execute(
                "UPDATE hft_external_corroboration_reviews SET notes='tampered' WHERE corroboration_id=?",
                (candidate_id,),
            )
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            connection.execute(
                "DELETE FROM hft_external_corroboration_reviews WHERE corroboration_id=?",
                (candidate_id,),
            )



def test_external_triage_quarantines_unverified_publisher_independence():
    from bd_master.research.hft_external_corroboration import classify_external_corroboration_candidate

    candidate = assess()
    result = classify_external_corroboration_candidate(candidate)
    assert result["decision"] == "QUARANTINE"
    assert result["reason_codes"] == ["PUBLISHER_INDEPENDENCE_UNVERIFIED"]
    assert result["publisher_independence_verified"] is False
    assert result["may_create_evidence"] is False
    assert result["may_create_metric"] is False


def test_external_triage_auto_rejects_stale_hft_candidate():
    from bd_master.research.hft_external_corroboration import classify_external_corroboration_candidate

    candidate = assess(article(published_at="2025-01-01T00:00:00Z"))
    result = classify_external_corroboration_candidate(candidate)
    assert result["decision"] == "AUTO_REJECT"
    assert "PUBLICATION_NOT_CURRENTLY_VERIFIABLE" in result["reason_codes"]
    assert result["qualification_usable"] is False


def test_external_triage_auto_rejects_payment_syndication_duplicate():
    from bd_master.research.hft_external_corroboration import classify_external_corroboration_candidate

    result = classify_external_corroboration_candidate({
        "record_type": "CRYPTO_PAYMENT_EXTERNAL_CORROBORATION_CANDIDATE",
        "content_duplicate_status": "EXACT_CROSS_PUBLISHER_DUPLICATE",
        "claims": [{"claim_type": "PAYMENT_VALUE_CLAIM"}],
    })
    assert result["decision"] == "AUTO_REJECT"
    assert "DUPLICATED_OR_REPEATED_ARTICLE_CONTENT" in result["reason_codes"]


def test_external_triage_rejects_unknown_record_types():
    from bd_master.research.hft_external_corroboration import classify_external_corroboration_candidate

    with pytest.raises(ValueError, match="Unsupported"):
        classify_external_corroboration_candidate({"record_type": "OTHER"})



def test_publisher_registry_annotation_never_approves_or_promotes_candidate():
    from bd_master.research.hft_external_corroboration import classify_external_corroboration_candidate

    registry = {
        "version": 1,
        "publishers": {
            "industry.example.net": {
                "domain": "industry.example.net",
                "status": "VERIFIED",
                "publisher_group_id": "publisher-group-1",
                "legal_owner_id": "owner-1",
                "editorial_control_id": "editorial-control-1",
                "verified_at": "2026-12-20T12:00:00Z",
                "evidence_urls": ["https://industry.example.net/about"],
            }
        },
    }
    candidate = assess()
    triage = classify_external_corroboration_candidate(
        candidate, publisher_registry=registry,
    )
    assert triage["decision"] == "QUARANTINE"
    assert triage["publisher_registry_status"] == "VERIFIED_ENTRY"
    assert triage["editorial_control_id"] == "editorial-control-1"
    assert triage["publisher_independence_verified"] is False
    assert triage["qualification_usable"] is False
    assert triage["may_create_evidence"] is False
    assert triage["registry_is_attribution_only"] is True


def test_unknown_publisher_remains_quarantined_without_registry_match():
    from bd_master.research.hft_external_corroboration import classify_external_corroboration_candidate

    triage = classify_external_corroboration_candidate(
        assess(), publisher_registry={"version": 1, "publishers": {}},
    )
    assert triage["decision"] == "QUARANTINE"
    assert triage["publisher_registry_status"] == "UNKNOWN"



def test_triage_surfaces_shared_publisher_relationship_without_approval():
    from bd_master.research.hft_external_corroboration import classify_external_corroboration_candidate

    registry = {
        "version": 1,
        "publishers": {
            "industry.example.net": {
                "domain": "industry.example.net", "status": "VERIFIED",
                "publisher_group_id": "group-shared", "legal_owner_id": "owner-a",
                "editorial_control_id": "control-a",
                "evidence_urls": ["https://industry.example.net/about"],
                "verified_at": "2026-12-20T12:00:00Z",
            },
            "wire.example.org": {
                "domain": "wire.example.org", "status": "VERIFIED",
                "publisher_group_id": "group-shared", "legal_owner_id": "owner-b",
                "editorial_control_id": "control-b",
                "evidence_urls": ["https://wire.example.org/about"],
                "verified_at": "2026-12-21T12:00:00Z",
            },
        },
    }
    candidate = assess()
    candidate["related_publisher_domains"] = ["wire.example.org"]
    triage = classify_external_corroboration_candidate(
        candidate, publisher_registry=registry,
    )
    relation = triage["publisher_relationships"][0]
    assert relation["relationship_status"] == "SHARED_PUBLISHER_RELATIONSHIP"
    assert relation["shared_relationships"] == [{
        "type": "SAME_PUBLISHER_GROUP", "identifier": "group-shared",
    }]
    assert relation["independence_verified"] is False
    assert relation["may_approve_corroboration"] is False
    assert triage["decision"] == "QUARANTINE"
    assert triage["qualification_usable"] is False
    assert triage["publisher_relationships_are_non_qualifying"] is True
