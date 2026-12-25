from datetime import datetime, timezone

from bd_master.models import Pipeline
from bd_master.sources.commercial import CommercialObservation
from bd_master.sources.commercial_runner import collect_commercial_research


class GoodAdapter:
    name = "fixture-provider"

    def fetch_company_observations(self, company, pipeline):
        return [CommercialObservation(
            company_id=company["company_id"],
            pipeline=pipeline,
            dimension="reported_customer_count",
            value={"count": 42},
            source_name="Independent report",
            source_url="https://research.example/company",
            excerpt="The report states the customer count.",
            observed_at=datetime(2026, 12, 25, tzinfo=timezone.utc),
            source_group="research.example",
        )]


class BrokenAdapter:
    name = "unavailable-provider"

    def fetch_company_observations(self, company, pipeline):
        raise TimeoutError("provider timed out")


class MisattributedAdapter:
    name = "misattributed-provider"

    def fetch_company_observations(self, company, pipeline):
        return [CommercialObservation(
            company_id="different-company",
            pipeline=pipeline,
            dimension="reported_customer_count",
            value={"count": 42},
            source_name="Independent report",
            source_url="https://research.example/company",
            excerpt="The report states the customer count.",
            observed_at=datetime(2026, 12, 25, tzinfo=timezone.utc),
            source_group="research.example",
        )]


def test_dispatcher_returns_observations_without_persisting_or_qualifying():
    result = collect_commercial_research(
        [GoodAdapter()],
        [{"company_id": "company-1", "name": "Example"}],
        [Pipeline.CRYPTO_PAYMENTS],
    )

    assert result["status"] == "COMPLETED"
    assert result["attempted_provider_calls"] == 1
    assert result["observation_count"] == 1
    assert result["observations"][0]["company_id"] == "company-1"
    assert result["observations"][0]["qualification_usable"] is False
    assert result["persisted"] is False
    assert result["qualification_effect"] == "NONE"


def test_dispatcher_reports_provider_failure_as_unavailable_not_zero():
    result = collect_commercial_research(
        [BrokenAdapter()],
        [{"company_id": "company-1"}],
        [Pipeline.CRYPTO_PAYMENTS],
    )

    assert result["status"] == "COMPLETED_WITH_ERRORS"
    assert result["observation_count"] == 0
    assert result["errors"][0]["status"] == "UNAVAILABLE"
    assert "TimeoutError" in result["errors"][0]["error"]


def test_dispatcher_rejects_cross_company_observation_and_isolates_other_adapter():
    result = collect_commercial_research(
        [MisattributedAdapter(), GoodAdapter()],
        [{"company_id": "company-1"}],
        [Pipeline.CRYPTO_PAYMENTS],
    )

    assert result["status"] == "COMPLETED_WITH_ERRORS"
    assert result["observation_count"] == 1
    assert result["errors"][0]["adapter_name"] == "misattributed-provider"
    assert "different company" in result["errors"][0]["error"]


def test_dispatcher_reports_no_configured_provider_explicitly():
    result = collect_commercial_research(
        [],
        [{"company_id": "company-1"}],
        [Pipeline.CRYPTO_PAYMENTS],
    )

    assert result["status"] == "NOT_CONFIGURED"
    assert result["attempted_provider_calls"] == 0
    assert result["observation_count"] == 0
