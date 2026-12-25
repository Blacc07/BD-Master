from datetime import datetime, timezone

from bd_master.models import Pipeline
from bd_master.sources.commercial import CommercialObservation
from bd_master.sources.commercial_runner import collect_commercial_research


class ExplodingAdapter:
    name = "private-provider"

    def fetch_company_observations(self, company, pipeline):
        raise RuntimeError("Authorization: Bearer secret-token")


class ValidAdapter:
    name = "valid-provider"

    def fetch_company_observations(self, company, pipeline):
        return [CommercialObservation(
            company_id=company["company_id"],
            pipeline=pipeline,
            dimension="payment_activity",
            value={"window_days": 30},
            source_name="Authorized provider",
            source_url="https://provider.example/report",
            excerpt="An exact, bounded source excerpt.",
            observed_at=datetime(2026, 12, 25, tzinfo=timezone.utc),
            source_group="provider.example",
        )]


def test_runner_sanitizes_provider_exception_details():
    result = collect_commercial_research(
        [ExplodingAdapter()],
        [{"company_id": "company-1"}],
        [Pipeline.CRYPTO_PAYMENTS],
    )

    assert result["status"] == "COMPLETED_WITH_ERRORS"
    assert result["errors"][0]["status"] == "UNAVAILABLE"
    assert "secret-token" not in str(result)
    assert "Authorization" not in str(result)
    assert result["qualification_usable"] is False
    assert result["persisted"] is False


def test_runner_keeps_valid_observations_report_only():
    result = collect_commercial_research(
        [ValidAdapter()],
        [{"company_id": "company-1"}],
        [Pipeline.CRYPTO_PAYMENTS],
    )

    assert result["status"] == "COMPLETED"
    assert result["observation_count"] == 1
    assert result["observations"][0]["qualification_usable"] is False
    assert result["observations"][0]["qualification_effect"] == "NONE"
    assert result["persisted"] is False
