from datetime import datetime, timezone
import sqlite3

import pytest

from bd_master.database.repository import SQLiteRepository
from bd_master.models import Company


NOW = "2026-12-30T12:00:00+00:00"


def make_repo(tmp_path):
    repo = SQLiteRepository(tmp_path / "commercial-intelligence.sqlite3")
    company = Company("Example Protocol", "https://example.org")
    repo.save_company(company)
    return repo, company


def test_person_relationship_candidates_are_deduplicated_and_non_qualifying(tmp_path):
    repo, company = make_repo(tmp_path)
    candidate = {
        "full_name": "Alex Example",
        "observed_title": "Head of Payments",
        "source_url": "https://example.org/team",
        "source_excerpt": "Alex Example — Head of Payments",
        "first_observed_at": NOW,
        "last_verified_at": NOW,
        "role_status": "UNKNOWN",
    }
    assert repo.save_person_relationship_candidates(
        company.company_id, "crypto-payment-infrastructure", [candidate]
    ) == 1
    assert repo.save_person_relationship_candidates(
        company.company_id, "crypto-payment-infrastructure", [candidate]
    ) == 0
    rows = repo.list_person_relationship_candidates(company.company_id)
    assert len(rows) == 1
    assert rows[0]["role_category"] == "decision_maker"
    assert rows[0]["decision_authority_status"] == "UNKNOWN"
    assert rows[0]["review_status"] == "UNREVIEWED"
    assert rows[0]["qualification_effect"] == "NONE"
    assert repo.list_contacts(company.company_id) == []


def test_person_relationship_rejects_external_or_non_https_source(tmp_path):
    repo, company = make_repo(tmp_path)
    candidate = {
        "full_name": "Alex Example", "observed_title": "Head of Trading",
        "source_url": "https://attacker.example/team",
        "source_excerpt": "Alex Example — Head of Trading",
    }
    with pytest.raises(ValueError, match="HTTPS"):
        repo.save_person_relationship_candidates(
            company.company_id, "hft-market-making", [candidate]
        )


def test_contact_channel_candidate_requires_public_source_and_remains_unreviewed(tmp_path):
    repo, company = make_repo(tmp_path)
    channel = {
        "channel_type": "OFFICIAL_CONTACT_FORM",
        "channel_value": "https://example.org/contact",
        "source_url": "https://example.org/contact",
        "source_excerpt": "Contact our partnerships team using this form.",
        "verification_status": "PUBLISHED_BY_COMPANY",
        "first_observed_at": NOW,
        "last_verified_at": NOW,
    }
    assert repo.save_contact_channel_candidates(company.company_id, [channel]) == 1
    rows = repo.list_contact_channel_candidates(company.company_id)
    assert rows[0]["verification_status"] == "PUBLISHED_BY_COMPANY"
    assert rows[0]["review_status"] == "UNREVIEWED"
    assert rows[0]["qualification_effect"] == "NONE"


def test_contact_channel_does_not_allow_guessed_email_without_source_excerpt(tmp_path):
    repo, company = make_repo(tmp_path)
    channel = {
        "channel_type": "OFFICIAL_WORK_EMAIL", "channel_value": "first.last@example.org",
        "source_url": "https://example.org/team", "source_excerpt": "",
    }
    with pytest.raises(ValueError, match="excerpt"):
        repo.save_contact_channel_candidates(company.company_id, [channel])




def test_signal_and_provider_candidates_are_independent_and_immutable(tmp_path):
    repo, company = make_repo(tmp_path)
    signal = {
        "company_id": company.company_id, "service_id": "hft-market-making",
        "signal_type": "INTERNAL_CAPABILITY_BUILD", "observed_at": NOW,
        "source_url": "https://example.org/careers",
        "source_excerpt": "We are hiring quantitative developers.",
        "interpretation": "Hiring suggests internal capability build, not a proven market-quality gap.",
        "entity_attribution": "COMPANY_VERIFIED",
    }
    assert repo.save_commercial_signal_candidate(signal) == 1
    assert repo.list_commercial_signal_candidates(company.company_id)[0]["qualification_effect"] == "NONE"
    provider = {
        "company_id": company.company_id, "service_id": "hft-market-making",
        "provider_name": "Example Liquidity Co", "provider_service": "Market making",
        "agreement_status": "PROVIDER_CONFIRMED_ACTIVE",
        "source_url": "https://example.org/partners",
        "source_excerpt": "Example Liquidity Co is our market-making provider.",
        "last_verified_at": NOW,
    }
    assert repo.save_provider_relationship_candidate(provider) == 1
    assert repo.list_provider_relationship_candidates(company.company_id)[0]["agreement_status"] == "PROVIDER_CONFIRMED_ACTIVE"


def test_new_observation_tables_reject_mutation(tmp_path):
    repo, company = make_repo(tmp_path)
    with repo._connect() as connection:
        with pytest.raises(Exception, match="immutable"):
            connection.execute(
                """INSERT INTO commercial_signals(
                   company_id,service_id,signal_type,observed_at,source_url,source_excerpt,
                   entity_attribution,interpretation,review_status,qualification_effect,signal_json
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (company.company_id, "hft-market-making", "FUNDING", NOW,
                 "https://example.org/news", "Funding round announced.",
                 "UNVERIFIED", "Funding is not proof of service fit.",
                 "UNREVIEWED", "NONE", "{}"),
            )
            connection.execute(
                "UPDATE commercial_signals SET interpretation='changed' WHERE signal_record_id=1"
            )



def test_hft_service_level_person_candidate_defaults_to_hft_opportunity(tmp_path):
    repo, company = make_repo(tmp_path)
    candidate = {
        "full_name": "Taylor Trader",
        "observed_title": "Head of Trading",
        "source_url": "https://example.org/team",
        "source_excerpt": "Taylor Trader — Head of Trading",
        "first_observed_at": NOW,
        "last_verified_at": NOW,
    }
    assert repo.save_person_relationship_candidates(
        company.company_id, "hft-market-making", [candidate]
    ) == 1
    rows = repo.list_person_relationship_candidates(company.company_id)
    assert rows[0]["role_category"] == "decision_maker"
    assert rows[0]["relationship"]["opportunity_type"] == "hft"
    assert rows[0]["qualification_effect"] == "NONE"


def test_hft_person_candidate_rejects_opportunity_service_mismatch(tmp_path):
    repo, company = make_repo(tmp_path)
    candidate = {
        "full_name": "Taylor Trader",
        "observed_title": "Head of Payments",
        "opportunity_type": "crypto_payments_integration",
        "source_url": "https://example.org/team",
        "source_excerpt": "Taylor Trader — Head of Payments",
        "first_observed_at": NOW,
        "last_verified_at": NOW,
    }
    with pytest.raises(ValueError, match="belong to the selected service"):
        repo.save_person_relationship_candidates(
            company.company_id, "hft-market-making", [candidate]
        )


def test_contact_channel_source_must_be_on_recorded_official_domain(tmp_path):
    repo, company = make_repo(tmp_path)
    channel = {
        "channel_type": "OFFICIAL_CONTACT_FORM",
        "channel_value": "https://example.org/contact",
        "source_url": "https://attacker.example/contact",
        "source_excerpt": "Contact our partnerships team using this form.",
        "verification_status": "PUBLISHED_BY_COMPANY",
        "first_observed_at": NOW,
        "last_verified_at": NOW,
    }
    with pytest.raises(ValueError, match="official website"):
        repo.save_contact_channel_candidates(company.company_id, [channel])


def test_contact_channel_source_allows_official_subdomain(tmp_path):
    repo, company = make_repo(tmp_path)
    channel = {
        "channel_type": "OFFICIAL_CONTACT_FORM",
        "channel_value": "https://example.org/contact",
        "source_url": "https://www.example.org/contact",
        "source_excerpt": "Contact our partnerships team using this form.",
        "verification_status": "PUBLISHED_BY_COMPANY",
        "first_observed_at": NOW,
        "last_verified_at": NOW,
    }
    assert repo.save_contact_channel_candidates(company.company_id, [channel]) == 1


def test_officially_linked_public_profiles_survive_persistence(tmp_path):
    repo, company = make_repo(tmp_path)
    candidate = {
        "full_name": "Alex Example",
        "observed_title": "Head of Payments",
        "source_url": "https://example.org/team",
        "source_excerpt": "Alex Example — Head of Payments",
        "profile_urls": ["https://www.linkedin.com/in/alex-example"],
        "first_observed_at": NOW,
        "last_verified_at": NOW,
    }
    assert repo.save_person_relationship_candidates(
        company.company_id, "crypto-payment-infrastructure", [candidate]
    ) == 1
    rows = repo.list_person_relationship_candidates(company.company_id)
    assert rows[0]["relationship"]["profile_urls"] == ["https://www.linkedin.com/in/alex-example"]
    assert rows[0]["relationship"]["profile_url"] == "https://www.linkedin.com/in/alex-example"
    assert rows[0]["qualification_effect"] == "NONE"


def test_person_candidate_rejects_unapproved_external_profile_url(tmp_path):
    repo, company = make_repo(tmp_path)
    candidate = {
        "full_name": "Alex Example",
        "observed_title": "Head of Payments",
        "source_url": "https://example.org/team",
        "source_excerpt": "Alex Example — Head of Payments",
        "profile_urls": ["https://attacker.example/alex"],
        "first_observed_at": NOW,
        "last_verified_at": NOW,
    }
    with pytest.raises(ValueError, match="approved profile allowlist"):
        repo.save_person_relationship_candidates(
            company.company_id, "crypto-payment-infrastructure", [candidate]
        )



def test_person_history_links_cross_company_roles_only_by_exact_official_profile(tmp_path):
    repo, first = make_repo(tmp_path)
    second = Company("Second Protocol", "https://second.example")
    repo.save_company(second)
    profile = "https://www.linkedin.com/in/alex-example"
    first_candidate = {
        "full_name": "Alex Example", "observed_title": "Founder and CEO",
        "source_url": "https://example.org/team",
        "source_excerpt": "Alex Example — Founder and CEO",
        "profile_urls": [profile], "first_observed_at": NOW, "last_verified_at": NOW,
    }
    second_candidate = {
        "full_name": "Alex Example", "observed_title": "Head of Payments",
        "source_url": "https://second.example/team",
        "source_excerpt": "Alex Example — Head of Payments",
        "profile_urls": [profile], "first_observed_at": NOW, "last_verified_at": NOW,
    }
    assert repo.save_person_relationship_candidates(
        first.company_id, "hft-market-making", [first_candidate]
    ) == 1
    assert repo.save_person_relationship_candidates(
        second.company_id, "crypto-payment-infrastructure", [second_candidate]
    ) == 1

    identity_key = "profile:" + profile
    history = repo.list_person_position_history(identity_key)
    assert len(history) == 2
    assert {item["company_name"] for item in history} == {"Example Protocol", "Second Protocol"}
    assert {item["role_status"] for item in history} == {"UNKNOWN"}
    assert all(item["role_start_date"] is None and item["role_end_date"] is None for item in history)
    assert all(item["review_status"] == "UNREVIEWED" for item in history)
    assert all(item["qualification_effect"] == "NONE" for item in history)


def test_same_name_without_shared_profile_is_not_merged_in_person_history(tmp_path):
    repo, first = make_repo(tmp_path)
    second = Company("Second Protocol", "https://second.example")
    repo.save_company(second)
    candidate_a = {
        "full_name": "Alex Example", "observed_title": "Founder and CEO",
        "source_url": "https://example.org/team", "source_excerpt": "Alex Example — Founder and CEO",
        "first_observed_at": NOW, "last_verified_at": NOW,
    }
    candidate_b = {
        "full_name": "Alex Example", "observed_title": "Head of Payments",
        "source_url": "https://second.example/team", "source_excerpt": "Alex Example — Head of Payments",
        "first_observed_at": NOW, "last_verified_at": NOW,
    }
    repo.save_person_relationship_candidates(first.company_id, "hft-market-making", [candidate_a])
    repo.save_person_relationship_candidates(second.company_id, "crypto-payment-infrastructure", [candidate_b])
    a = repo.list_person_relationship_candidates(first.company_id)[0]
    b = repo.list_person_relationship_candidates(second.company_id)[0]
    assert a["person_key"] != b["person_key"]
    assert repo.list_person_position_history("candidate:" + a["person_key"])
    assert repo.list_person_position_history("candidate:" + b["person_key"])


def test_person_position_history_observations_are_immutable(tmp_path):
    repo, company = make_repo(tmp_path)
    candidate = {
        "full_name": "Alex Example", "observed_title": "Founder and CEO",
        "source_url": "https://example.org/team", "source_excerpt": "Alex Example — Founder and CEO",
        "profile_urls": ["https://www.linkedin.com/in/alex-example"],
        "first_observed_at": NOW, "last_verified_at": NOW,
    }
    repo.save_person_relationship_candidates(company.company_id, "hft-market-making", [candidate])
    with repo._connect() as connection:
        with pytest.raises(Exception, match="immutable"):
            connection.execute(
                "UPDATE person_position_history SET role_status='CURRENT' WHERE position_id=1"
            )
        with pytest.raises(Exception, match="immutable"):
            connection.execute("DELETE FROM person_position_history WHERE position_id=1")


def test_person_position_history_rejects_invalid_role_dates(tmp_path):
    repo, company = make_repo(tmp_path)
    candidate = {
        "full_name": "Alex Example", "observed_title": "Founder and CEO",
        "source_url": "https://example.org/team", "source_excerpt": "Alex Example — Founder and CEO",
        "role_start_date": "2027-02-01", "role_end_date": "2026-01-01",
        "first_observed_at": NOW, "last_verified_at": NOW,
    }
    with pytest.raises(ValueError, match="cannot precede"):
        repo.save_person_relationship_candidates(company.company_id, "hft-market-making", [candidate])



def test_github_ecosystem_observation_is_persisted_unreviewed_and_immutable(tmp_path):
    repo, company = make_repo(tmp_path)
    observation = {
        "record_type": "GITHUB_ECOSYSTEM_RESEARCH",
        "official_website": company.website,
        "official_link_source_url": "https://example.org/",
        "observed_at": NOW,
        "observations": [{
            "github_org_url": "https://github.com/example-org",
            "identity_status": "VERIFIED_BY_OFFICIAL_SITE_LINK",
            "repositories": [{
                "name": "example-org/protocol",
                "contributors": [{
                    "name": "dev-one",
                    "relationship_type": "PUBLIC_REPOSITORY_CONTRIBUTOR",
                    "role_category": "COMMUNITY_CONTRIBUTOR",
                    "role_status": "UNKNOWN",
                    "decision_authority_status": "UNKNOWN",
                }],
            }],
        }],
        "qualification_effect": "NONE",
    }
    assert repo.save_github_ecosystem_observation(company.company_id, observation) == 1
    rows = repo.list_github_ecosystem_observations(company.company_id)
    assert len(rows) == 1
    assert rows[0]["review_status"] == "UNREVIEWED"
    assert rows[0]["qualification_effect"] == "NONE"
    contributor = rows[0]["observation"]["observation"]["repositories"][0]["contributors"][0]
    assert contributor["role_category"] == "COMMUNITY_CONTRIBUTOR"
    with repo._connect() as connection:
        with pytest.raises(Exception, match="immutable"):
            connection.execute(
                "UPDATE github_ecosystem_observations SET review_status='APPROVED' WHERE observation_id=1"
            )


def test_legacy_commercial_signal_schema_migrates_without_losing_rows_or_immutability(tmp_path):
    database = tmp_path / "legacy-commercial-signals.sqlite3"
    repo = SQLiteRepository(database)
    company = Company("Legacy Example", "https://legacy.example")
    repo.save_company(company)
    legacy_signal = {
        "company_id": company.company_id,
        "service_id": "crypto-payment-infrastructure",
        "signal_type": "PRODUCT_LAUNCH",
        "observed_at": NOW,
        "source_url": "https://legacy.example/payments",
        "source_excerpt": "Legacy platform launched merchant checkout.",
        "entity_attribution": "COMPANY_VERIFIED",
        "interpretation": "Legacy activity record remains research-only.",
    }
    assert repo.save_commercial_signal_candidate(legacy_signal) == 1

    # Rebuild the table with the pre-activity CHECK constraint to model an
    # already-deployed database. Preserve the row while removing new signal types.
    with sqlite3.connect(database) as connection:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("DROP INDEX IF EXISTS idx_commercial_signals_company_service")
        connection.execute("ALTER TABLE commercial_signals RENAME TO commercial_signals_current")
        connection.execute(
            """CREATE TABLE commercial_signals (
                signal_record_id INTEGER PRIMARY KEY AUTOINCREMENT,
                company_id TEXT NOT NULL REFERENCES companies(company_id),
                service_id TEXT NOT NULL CHECK(service_id IN (
                    'hft-market-making','cex-dex-liquidity-management',
                    'crypto-payment-infrastructure'
                )),
                signal_type TEXT NOT NULL CHECK(signal_type IN (
                    'PROCUREMENT','EXTERNAL_PARTNER_REQUEST','TREASURY_AUTHORIZATION',
                    'GOVERNANCE_DISCUSSION','OPERATIONAL_PROBLEM','FUNDING','EXPANSION',
                    'HIRING','LEADERSHIP_CHANGE','PRODUCT_LAUNCH','EXISTING_PROVIDER',
                    'PROVIDER_TERMINATION','LISTING_ANNOUNCEMENT','INTERNAL_CAPABILITY_BUILD'
                )),
                event_time TEXT,
                observed_at TEXT NOT NULL,
                source_url TEXT NOT NULL,
                source_excerpt TEXT NOT NULL,
                entity_attribution TEXT NOT NULL DEFAULT 'UNVERIFIED',
                interpretation TEXT NOT NULL,
                review_status TEXT NOT NULL DEFAULT 'UNREVIEWED' CHECK(review_status='UNREVIEWED'),
                qualification_effect TEXT NOT NULL DEFAULT 'NONE' CHECK(qualification_effect='NONE'),
                signal_json TEXT NOT NULL,
                UNIQUE(company_id,service_id,signal_type,source_url,source_excerpt)
            )"""
        )
        connection.execute(
            """INSERT INTO commercial_signals
               SELECT * FROM commercial_signals_current"""
        )
        connection.execute("DROP TABLE commercial_signals_current")
        connection.commit()

    migrated = SQLiteRepository(database)
    rows = migrated.list_commercial_signal_candidates(company.company_id)
    assert len(rows) == 1
    assert rows[0]["signal_type"] == "PRODUCT_LAUNCH"
    assert rows[0]["source_url"] == "https://legacy.example/payments"

    activity_signal = {
        **legacy_signal,
        "signal_type": "PAYMENT_PLATFORM_ACTIVITY",
        "source_url": "https://legacy.example/checkout",
        "source_excerpt": "The platform operates merchant checkout.",
    }
    assert migrated.save_commercial_signal_candidate(activity_signal) == 1
    with migrated._connect() as connection:
        with pytest.raises(Exception, match="immutable"):
            connection.execute(
                "UPDATE commercial_signals SET interpretation='changed' WHERE signal_type='PAYMENT_PLATFORM_ACTIVITY'"
            )
        with pytest.raises(Exception, match="cannot be deleted"):
            connection.execute(
                "DELETE FROM commercial_signals WHERE signal_type='PAYMENT_PLATFORM_ACTIVITY'"
            )
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
