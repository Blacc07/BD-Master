import json
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from bd_master.database.repository import SQLiteRepository
from bd_master.models import Company
from bd_master.qualification.reviewed_evidence import build_reviewed_evidence_payload
from bd_master.qualification.decision import evaluate_candidate


def _metric_bundle(source_url):
    names = (
        "liquidity_and_trading_activity",
        "market_quality_need",
        "professional_maturity",
        "market_expansion_activity",
        "ability_to_pay",
    )
    return {
        name: {
            "value": 80,
            "source_url": source_url,
            "observed_at": "2026-12-23T10:00:00+00:00",
            "method": "Explicitly supplied analyst rubric; no inferred values",
        }
        for name in names
    }


def _add(repo, company_id, pipeline, claim, source_url="https://example.com/evidence"):
    """Seed immutable reviewed rows and their audit provenance for isolated decision tests.

    Authorization/maker-checker behavior is exercised separately by authenticated
    service tests; these fixtures only arrange already-reviewed database state.
    """
    now = datetime.now(timezone.utc).isoformat()
    excerpt = (
        "The company plans to integrate stablecoin payments into its merchant checkout."
        if claim == "payment_platform_or_checkout_activity"
        else f"Reviewed excerpt supporting {claim}"
    )
    with repo._connect() as connection:
        cursor = connection.execute(
            """INSERT INTO evidence(
                   company_id,pipeline,source_name,source_url,claim,excerpt,observed_at,confidence
               ) VALUES(?,?,?,?,?,?,?,?)""",
            (company_id, pipeline, "Reviewed source", source_url, claim, excerpt, now, 0.9),
        )
        evidence_id = int(cursor.lastrowid)
        details = {"evidence_id": evidence_id}
        event_type = "pipeline_evidence.created"
        if claim == "company_identity_and_first_party_presence":
            event_type = "first_party_verification.reviewed"
            details = {"decision": "APPROVE_AS_EVIDENCE", "evidence_ids": [evidence_id]}
        elif claim in {"company_exchange_account_control", "verified_company_trading_activity"}:
            connection.execute(
                """INSERT INTO hft_independent_evidence_reviews(
                       evidence_id,company_id,pipeline,claim,source_url,reviewer,reviewed_at,
                       company_attribution_confirmed,claim_attribution_confirmed,
                       source_independence_confirmed,notes
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (evidence_id, company_id, pipeline, claim, source_url, "reviewer", now,
                 1, 1, 1, "Fixture attests exact company and claim attribution independently."),
            )
            event_type = "hft_independent_evidence.reviewed"
        repo._insert_audit_outbox_event(
            connection, event_id=str(uuid4()), event_type=event_type,
            actor_issuer="https://test-issuer", actor_subject="reviewer",
            entity_type="company", entity_id=company_id,
            payload={"operation": "test.review", "details": details,
                     "maker_principal_id": ["https://test-issuer", "maker"]},
            occurred_at=now,
        )
    return evidence_id


def _add_at(repo, company_id, pipeline, claim, observed_at,
            source_url="https://example.com/evidence"):
    """Seed timestamp-controlled evidence and its immutable audit provenance."""
    timestamp = observed_at.isoformat()
    with repo._connect() as connection:
        cursor = connection.execute(
            """INSERT INTO evidence(
                   company_id,pipeline,source_name,source_url,claim,excerpt,observed_at,confidence
               ) VALUES(?,?,?,?,?,?,?,?)""",
            (company_id, pipeline, "Reviewed source", source_url,
             claim, f"Reviewed excerpt supporting {claim}", timestamp, 0.9),
        )
        evidence_id = int(cursor.lastrowid)
        event_type = "first_party_verification.reviewed" if claim == "company_identity_and_first_party_presence" else "pipeline_evidence.created"
        details = ({"decision": "APPROVE_AS_EVIDENCE", "evidence_ids": [evidence_id]}
                   if claim == "company_identity_and_first_party_presence"
                   else {"evidence_id": evidence_id})
        repo._insert_audit_outbox_event(
            connection, event_id=str(uuid4()), event_type=event_type,
            actor_issuer="https://test-issuer", actor_subject="reviewer",
            entity_type="company", entity_id=company_id,
            payload={"operation": "test.review", "details": details,
                     "maker_principal_id": ["https://test-issuer", "maker"]},
            occurred_at=timestamp,
        )
    return evidence_id


def test_hft_payload_uses_only_pipeline_scoped_reviewed_evidence(tmp_path):
    repo = SQLiteRepository(tmp_path / "reviewed-hft.sqlite3")
    company = Company("Example Market Maker", "https://example.com")
    repo.save_company(company, actor="reviewer")
    for claim in (
        "company_identity_and_first_party_presence",
        "market_making_or_hft_activity",
        "market_quality_need",
        "institutional_or_professional_presence",
        "commercial_capacity",
        "market_expansion_activity",
    ):
        _add(repo, company.company_id, "market_making_hft", claim)
    _add(repo, company.company_id, "market_making_hft", "company_exchange_account_control", "https://exchange-registry.example/account")
    _add(repo, company.company_id, "market_making_hft", "verified_company_trading_activity", "https://regulator.example/trading")
    # A strong payment signal in the other pipeline must not satisfy HFT gates.
    _add(repo, company.company_id, "crypto_payments", "operational_business")

    payload = build_reviewed_evidence_payload(
        repo, company.company_id, "market_making_hft",
        _metric_bundle("https://example.com/evidence"),
    )
    decision = evaluate_candidate(payload)
    assert payload["identity_status"] == "VERIFIED"
    assert payload["hard_checks"]["active_market_activity"] == "PASS"
    assert "genuine_payment_use_case" not in payload["hard_checks"]
    assert not any(item["claim"] == "operational_business" for item in payload["evidence"])
    assert decision.submission_eligible is True


def test_missing_identity_or_commercial_capacity_fails_closed(tmp_path):
    repo = SQLiteRepository(tmp_path / "incomplete.sqlite3")
    company = Company("Incomplete Firm", "https://example.com")
    repo.save_company(company, actor="reviewer")
    _add(repo, company.company_id, "market_making_hft", "market_making_or_hft_activity")
    _add(repo, company.company_id, "market_making_hft", "institutional_or_professional_presence")

    payload = build_reviewed_evidence_payload(
        repo, company.company_id, "market_making_hft",
        _metric_bundle("https://example.com/evidence"),
    )
    decision = evaluate_candidate(payload)
    assert payload["identity_status"] == "UNKNOWN"
    assert payload["hard_checks"]["commercial_capacity"] == "UNKNOWN"
    assert decision.status == "EXCLUDE"
    assert decision.submission_eligible is False


def test_crypto_payment_pipeline_requires_its_own_explicit_claims(tmp_path):
    repo = SQLiteRepository(tmp_path / "payments.sqlite3")
    company = Company("Example Payments", "https://example.com")
    repo.save_company(company, actor="reviewer")
    for claim in (
        "company_identity_and_first_party_presence",
        "operational_business",
        "payment_platform_or_checkout_activity",
        "business_customer_or_merchant_focus",
        "commercial_capacity",
    ):
        _add(repo, company.company_id, "crypto_payments", claim)
    _add(repo, company.company_id, "crypto_payments", "verified_payment_activity", "https://payments-registry.example/activity")
    metrics = {
        name: {
            "value": 75,
            "source_url": ("https://payments-registry.example/activity" if name == "payment_activity" else "https://example.com/evidence"),
            "observed_at": "2026-12-23T10:00:00+00:00",
            "method": "Explicit analyst rubric",
        }
        for name in (
            "operational_maturity", "payment_activity", "expansion_and_adoption",
        )
    }
    payload = build_reviewed_evidence_payload(
        repo, company.company_id, "crypto_payments", metrics,
    )
    decision = evaluate_candidate(payload)
    assert payload["hard_checks"]["genuine_payment_use_case"] == "PASS"
    assert "payment_activity" not in payload["commercial_metrics"]
    assert decision.status == "MONITOR"
    assert decision.submission_eligible is False


def test_first_party_product_claim_cannot_substitute_for_external_payment_activity(tmp_path):
    repo = SQLiteRepository(tmp_path / "payment-activity-source.sqlite3")
    company = Company("Example Payments", "https://example.com")
    repo.save_company(company, actor="reviewer")
    _add(repo, company.company_id, "crypto_payments",
         "crypto_payment_product_or_infrastructure", "https://example.com/payments")
    _add(repo, company.company_id, "crypto_payments",
         "verified_payment_activity", "https://example.com/activity")
    payload = build_reviewed_evidence_payload(
        repo, company.company_id, "crypto_payments", {},
    )
    assert not any(item["claim"] == "verified_payment_activity" for item in payload["evidence"])
    assert any(
        item["reason"] == "PAYMENT_ACTIVITY_REQUIRES_EXTERNAL_CORROBORATION"
        for item in payload["stale_evidence"]
    )


def test_official_identity_evidence_must_match_recorded_company_domain(tmp_path):
    repo = SQLiteRepository(tmp_path / "domain-check.sqlite3")
    company = Company("Example", "https://example.com")
    repo.save_company(company, actor="reviewer")
    _add(repo, company.company_id, "market_making_hft",
         "company_identity_and_first_party_presence", "https://lookalike.example/identity")
    payload = build_reviewed_evidence_payload(
        repo, company.company_id, "market_making_hft", {},
    )
    assert payload["identity_status"] == "UNKNOWN"
    assert payload["hard_checks"]["token_or_entity_identity_verified"] == "UNKNOWN"


def test_cli_builds_and_persists_decision_from_reviewed_evidence(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("BD_MASTER_ANALYST_KEY", "test-only-secret-material-that-is-at-least-32-bytes-long")
    from bd_master import __main__ as cli

    database = tmp_path / "cli-reviewed.sqlite3"
    repo = SQLiteRepository(database)
    company = Company("Example Market Maker", "https://example.com")
    repo.save_company(company, actor="reviewer")
    for claim in (
        "company_identity_and_first_party_presence",
        "market_making_or_hft_activity",
        "market_quality_need",
        "institutional_or_professional_presence",
        "commercial_capacity",
        "market_expansion_activity",
    ):
        _add(repo, company.company_id, "market_making_hft", claim)
    _add(repo, company.company_id, "market_making_hft", "company_exchange_account_control", "https://exchange-registry.example/account")
    _add(repo, company.company_id, "market_making_hft", "verified_company_trading_activity", "https://regulator.example/trading")

    metrics_path = tmp_path / "metrics.json"
    metrics_path.write_text(json.dumps(_metric_bundle("https://example.com/evidence")))
    cli.main([
        "decide-reviewed", company.company_id,
        "--pipeline", "market_making_hft",
        "--metrics", str(metrics_path),
        "--db", str(database),
        "--actor", "test_automation",
    ])
    result = json.loads(capsys.readouterr().out)
    assert result["status"] == "QUALIFIED_HIGH"
    assert result["submission_eligible"] is True
    assert result["evidence_records_used"] == 8
    assert len(repo.list_submissions("market_making_hft")) == 1


def test_stale_hft_activity_evidence_does_not_pass_mandatory_gate(tmp_path):
    repo = SQLiteRepository(tmp_path / "stale-hft.sqlite3")
    company = Company("Example Market Maker", "https://example.com")
    repo.save_company(company, actor="reviewer")
    as_of = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
    _add_at(repo, company.company_id, "market_making_hft",
            "company_identity_and_first_party_presence", as_of - timedelta(days=10))
    _add_at(repo, company.company_id, "market_making_hft",
            "market_making_or_hft_activity", as_of - timedelta(days=91))
    _add_at(repo, company.company_id, "market_making_hft",
            "institutional_or_professional_presence", as_of - timedelta(days=20))
    _add_at(repo, company.company_id, "market_making_hft",
            "commercial_capacity", as_of - timedelta(days=20))

    payload = build_reviewed_evidence_payload(
        repo, company.company_id, "market_making_hft", {}, as_of=as_of,
    )
    assert payload["hard_checks"]["active_market_activity"] == "UNKNOWN"
    assert len(payload["stale_evidence"]) == 1
    assert payload["stale_evidence"][0]["reason"] == "OBSERVATION_EXCEEDS_MAXIMUM_AGE"


def test_stale_commercial_metrics_are_excluded_and_do_not_qualify(tmp_path):
    repo = SQLiteRepository(tmp_path / "stale-metrics.sqlite3")
    company = Company("Example Market Maker", "https://example.com")
    repo.save_company(company, actor="reviewer")
    as_of = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
    for claim in (
        "company_identity_and_first_party_presence",
        "market_making_or_hft_activity",
        "institutional_or_professional_presence",
        "commercial_capacity",
    ):
        _add_at(repo, company.company_id, "market_making_hft", claim,
                as_of - timedelta(days=10))

    metrics = _metric_bundle("https://example.com/evidence")
    for metric in metrics.values():
        metric["observed_at"] = (as_of - timedelta(days=91)).isoformat()
    payload = build_reviewed_evidence_payload(
        repo, company.company_id, "market_making_hft", metrics, as_of=as_of,
    )
    decision = evaluate_candidate(payload)
    assert payload["commercial_metrics"] == {}
    assert len(payload["stale_metrics"]) == 3
    assert decision.status == "MONITOR"
    assert decision.submission_eligible is False


def test_stale_official_identity_evidence_is_not_verified(tmp_path):
    repo = SQLiteRepository(tmp_path / "stale-identity.sqlite3")
    company = Company("Example Market Maker", "https://example.com")
    repo.save_company(company, actor="reviewer")
    as_of = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
    _add_at(repo, company.company_id, "market_making_hft",
            "company_identity_and_first_party_presence", as_of - timedelta(days=366))

    payload = build_reviewed_evidence_payload(
        repo, company.company_id, "market_making_hft", {}, as_of=as_of,
    )
    assert payload["identity_status"] == "UNKNOWN"
    assert payload["hard_checks"]["token_or_entity_identity_verified"] == "UNKNOWN"


def test_timezone_naive_evidence_is_excluded_as_unverifiable(tmp_path):
    repo = SQLiteRepository(tmp_path / "naive-evidence.sqlite3")
    company = Company("Example Market Maker", "https://example.com")
    repo.save_company(company, actor="reviewer")
    _add_at(repo, company.company_id, "market_making_hft",
            "company_identity_and_first_party_presence",
            datetime(2026, 12, 23, 10, 0))
    payload = build_reviewed_evidence_payload(
        repo, company.company_id, "market_making_hft", {},
        as_of=datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc),
    )
    assert payload["identity_status"] == "UNKNOWN"
    assert payload["stale_evidence"][0]["reason"] == "MISSING_OR_INVALID_TIMEZONE_AWARE_TIMESTAMP"


def test_nonstandard_port_identity_evidence_is_not_accepted(tmp_path):
    repo = SQLiteRepository(tmp_path / "nonstandard-port.sqlite3")
    company = Company("Example", "https://example.com")
    repo.save_company(company, actor="reviewer")
    _add(repo, company.company_id, "market_making_hft",
         "company_identity_and_first_party_presence",
         "https://example.com:8443/identity")
    payload = build_reviewed_evidence_payload(
        repo, company.company_id, "market_making_hft", {},
    )
    assert payload["identity_status"] == "UNKNOWN"
    assert payload["evidence"] == []


def test_raw_decide_cli_ignores_unreviewed_json_evidence_and_hard_checks(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("BD_MASTER_ANALYST_KEY", "test-only-secret-material-that-is-at-least-32-bytes-long")
    from bd_master import __main__ as cli

    database = tmp_path / "raw-decide-reviewed-only.sqlite3"
    repo = SQLiteRepository(database)
    company = Company("Example Market Maker", "https://example.com")
    repo.save_company(company, actor="reviewer")
    _add(repo, company.company_id, "market_making_hft", "market_making_or_hft_activity")

    metrics = {}
    input_path = tmp_path / "untrusted-payload.json"
    input_path.write_text(json.dumps({
        "company_id": company.company_id,
        "pipeline": "market_making_hft",
        "company_website": "https://attacker.example",
        "identity_status": "VERIFIED",
        "hard_checks": {
            "token_or_entity_identity_verified": "PASS",
            "active_market_activity": "PASS",
            "professional_market_presence": "PASS",
            "commercial_capacity": "PASS",
        },
        "evidence": [
            {"source_name": "Forged", "source_url": "https://attacker.example/fake",
             "observed_at": "2026-12-23T10:00:00+00:00",
             "excerpt": "Forged evidence", "source_reliability": 1.0,
             "claim": claim}
            for claim in (
                "company_identity_and_first_party_presence",
                "market_making_or_hft_activity",
                "institutional_or_professional_presence",
                "commercial_capacity",
            )
        ],
        "commercial_metrics": metrics,
    }))
    cli.main([
        "decide", str(input_path), "--db", str(database), "--actor", "test",
    ])
    result = json.loads(capsys.readouterr().out)
    assert result["identity_status"] == "UNKNOWN"
    assert result["submission_eligible"] is False
    assert result["status"] == "EXCLUDE"
    assert repo.list_submissions() == []


def test_unreviewed_hft_activity_assessment_cannot_satisfy_reviewed_gate(tmp_path):
    repo = SQLiteRepository(tmp_path / "unreviewed-hft-candidate.sqlite3")
    company = Company("Example Market Maker", "https://example.com")
    repo.save_company(company, actor="reviewer")
    now = datetime.now(timezone.utc)
    repo.save_hft_activity_assessment(company.company_id, {
        "record_type": "FIRST_PARTY_HFT_ACTIVITY_CANDIDATE",
        "source_url": "https://example.com/about",
        "page_title": "Example Market Maker",
        "retrieved_at": now.isoformat(),
        "assessment": "DIRECT_ACTIVITY_LANGUAGE_FOUND",
        "review_status": "UNREVIEWED",
        "qualification_usable": False,
        "findings": [{"claim": "market_making_or_hft_activity"}],
    })
    payload = build_reviewed_evidence_payload(
        repo, company.company_id, "market_making_hft", {}, as_of=now,
    )
    assert payload["evidence"] == []
    assert payload["hard_checks"]["active_market_activity"] == "UNKNOWN"
    assert payload["identity_status"] == "UNKNOWN"


def test_unreviewed_crypto_payment_assessment_cannot_satisfy_reviewed_gate(tmp_path):
    repo = SQLiteRepository(tmp_path / "unreviewed-payment-candidate.sqlite3")
    company = Company("Example Pay", "https://example.com")
    repo.save_company(company, actor="reviewer")
    now = datetime.now(timezone.utc)
    repo.save_crypto_payment_assessment(company.company_id, {
        "record_type": "FIRST_PARTY_PAYMENT_PLATFORM_ACTIVITY_CANDIDATE",
        "source_url": "https://example.com/payments",
        "page_title": "Example Pay",
        "retrieved_at": now.isoformat(),
        "assessment": "PAYMENT_PLATFORM_CRYPTO_SUPPORT_NOT_OBSERVED_REQUIRES_REVIEW",
        "review_status": "UNREVIEWED",
        "qualification_usable": False,
        "findings": [{"activity_category": "PAYMENT_PLATFORM_OR_CHECKOUT_ACTIVITY"}],
    })
    payload = build_reviewed_evidence_payload(
        repo, company.company_id, "crypto_payments", {}, as_of=now,
    )
    assert payload["evidence"] == []
    assert payload["hard_checks"]["genuine_payment_use_case"] == "UNKNOWN"
    assert payload["hard_checks"]["operational_business"] == "UNKNOWN"


def test_metrics_without_matching_reviewed_evidence_are_excluded(tmp_path):
    repo = SQLiteRepository(tmp_path / "orphan-metric-source.sqlite3")
    company = Company("Example Market Maker", "https://example.com")
    repo.save_company(company, actor="reviewer")
    for claim in (
        "company_identity_and_first_party_presence",
        "market_making_or_hft_activity",
        "institutional_or_professional_presence",
        "commercial_capacity",
    ):
        _add(repo, company.company_id, "market_making_hft", claim)
    metrics = _metric_bundle("https://unreviewed-source.example/report")

    payload = build_reviewed_evidence_payload(
        repo, company.company_id, "market_making_hft", metrics,
    )

    assert payload["commercial_metrics"] == {}
    assert {item["reason"] for item in payload["stale_metrics"]} == {
        "METRIC_SOURCE_EVIDENCE_MISSING"
    }


def test_metrics_with_claim_mismatch_are_excluded(tmp_path):
    repo = SQLiteRepository(tmp_path / "mismatched-metric-claim.sqlite3")
    company = Company("Example Market Maker", "https://example.com")
    repo.save_company(company, actor="reviewer")
    for claim in (
        "company_identity_and_first_party_presence",
        "institutional_or_professional_presence",
        "commercial_capacity",
    ):
        _add(repo, company.company_id, "market_making_hft", claim)
    metrics = {
        "liquidity_and_trading_activity": {
            "value": 80,
            "source_url": "https://example.com/evidence",
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "method": "Explicit reviewed rubric",
        }
    }

    payload = build_reviewed_evidence_payload(
        repo, company.company_id, "market_making_hft", metrics,
    )

    assert payload["commercial_metrics"] == {}
    assert payload["stale_metrics"][0]["reason"] == "METRIC_SOURCE_CLAIM_MISMATCH"


def test_metric_with_invalid_source_url_is_excluded(tmp_path):
    repo = SQLiteRepository(tmp_path / "invalid-metric-source.sqlite3")
    company = Company("Example Market Maker", "https://example.com")
    repo.save_company(company, actor="reviewer")
    metrics = {
        "liquidity_and_trading_activity": {
            "value": 80,
            "source_url": "http://example.com/evidence",
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "method": "Explicit reviewed rubric",
        }
    }

    payload = build_reviewed_evidence_payload(
        repo, company.company_id, "market_making_hft", metrics,
    )

    assert payload["commercial_metrics"] == {}
    assert payload["stale_metrics"][0]["reason"] == "INVALID_METRIC_SOURCE_URL"

def test_cex_dex_liquidity_activity_satisfies_market_activity_check_without_hft_requirement(tmp_path):
    repo = SQLiteRepository(tmp_path / "cex-dex-activity.sqlite3")
    company = Company("Example Exchange", "https://example.com")
    repo.save_company(company, actor="reviewer")
    _add(repo, company.company_id, "market_making_hft",
         "company_identity_and_first_party_presence")
    _add(repo, company.company_id, "market_making_hft",
         "cex_dex_liquidity_management", "https://example.com/liquidity")
    _add(repo, company.company_id, "market_making_hft",
         "institutional_or_professional_presence", "https://regulator.example/registry")
    _add(repo, company.company_id, "market_making_hft",
         "commercial_capacity", "https://regulator.example/capacity")
    metrics = {
        "liquidity_and_trading_activity": {
            "value": 70, "source_url": "https://example.com/liquidity",
            "observed_at": "2026-12-23T10:00:00+00:00",
            "method": "Explicit CEX/DEX liquidity-management activity",
        },
        "professional_maturity": {
            "value": 65, "source_url": "https://regulator.example/registry",
            "observed_at": "2026-12-23T10:00:00+00:00",
            "method": "Explicit professional-market presence",
        },
        "ability_to_pay": {
            "value": 65, "source_url": "https://regulator.example/capacity",
            "observed_at": "2026-12-23T10:00:00+00:00",
            "method": "Explicit commercial-capacity evidence",
        },
    }
    payload = build_reviewed_evidence_payload(
        repo, company.company_id, "market_making_hft", metrics,
    )
    assert payload["hard_checks"]["active_market_activity"] == "PASS"
    assert any(item["claim"] == "cex_dex_liquidity_management" for item in payload["evidence"])
    decision = evaluate_candidate(payload)
    assert decision.status != "REJECTED"
