from datetime import datetime, timezone

import pytest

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


class SecondValidAdapter(ValidAdapter):
    name = "second-valid-provider"


def test_runner_dispatches_multiple_validated_adapters_and_labels_each_result():
    result = collect_commercial_research(
        [ValidAdapter(), SecondValidAdapter()],
        [{"company_id": "company-1"}],
        [Pipeline.CRYPTO_PAYMENTS],
    )

    assert result["status"] == "COMPLETED"
    assert result["attempted_provider_calls"] == 2
    assert result["observation_count"] == 2
    assert {item["adapter_name"] for item in result["observations"]} == {
        "valid-provider", "second-valid-provider",
    }
    assert all(item["qualification_usable"] is False for item in result["observations"])



class InspectCompanyAdapter:
    name = "inspect-company"

    def __init__(self):
        self.company = None

    def fetch_company_observations(self, company, pipeline):
        self.company = company
        return []


def test_runner_exposes_only_minimal_company_identity_to_provider():
    adapter = InspectCompanyAdapter()
    result = collect_commercial_research(
        [adapter],
        [{
            "company_id": "company-1",
            "name": "Example Ltd",
            "website": "https://example.com",
            "api_key": "must-not-leak",
            "internal_notes": "private operator notes",
        }],
        [Pipeline.CRYPTO_PAYMENTS],
    )

    assert result["status"] == "COMPLETED"
    assert dict(adapter.company) == {
        "company_id": "company-1",
        "name": "Example Ltd",
        "website": "https://example.com",
    }
    assert "api_key" not in adapter.company
    assert "internal_notes" not in adapter.company
    import pytest
    with pytest.raises(TypeError):
        adapter.company["name"] = "Provider mutation"


def test_runner_rejects_company_fanout_above_hard_limit_before_calling_provider():
    import pytest

    adapter = InspectCompanyAdapter()
    companies = [{"company_id": f"company-{index}"} for index in range(51)]
    with pytest.raises(ValueError, match="at most 50 companies"):
        collect_commercial_research(
            [adapter], companies, [Pipeline.CRYPTO_PAYMENTS],
        )
    assert adapter.company is None


def test_runner_rejects_duplicate_company_ids_before_provider_call():
    import pytest

    adapter = InspectCompanyAdapter()
    with pytest.raises(ValueError, match="company IDs must be unique"):
        collect_commercial_research(
            [adapter],
            [{"company_id": "duplicate"}, {"company_id": "duplicate"}],
            [Pipeline.CRYPTO_PAYMENTS],
        )
    assert adapter.company is None


def test_runner_rejects_duplicate_pipeline_values_before_provider_call():
    import pytest

    adapter = InspectCompanyAdapter()
    with pytest.raises(ValueError, match="pipelines must not contain duplicates"):
        collect_commercial_research(
            [adapter],
            [{"company_id": "company-1"}],
            [Pipeline.CRYPTO_PAYMENTS, Pipeline.CRYPTO_PAYMENTS],
        )
    assert adapter.company is None



class OversizedResultAdapter:
    name = "oversized-provider"

    def fetch_company_observations(self, company, pipeline):
        return [object() for _ in range(101)]


def test_runner_rejects_oversized_provider_observation_batch():
    result = collect_commercial_research(
        [OversizedResultAdapter()],
        [{"company_id": "company-1"}],
        [Pipeline.CRYPTO_PAYMENTS],
    )

    assert result["status"] == "COMPLETED_WITH_ERRORS"
    assert result["observation_count"] == 0
    assert result["errors"][0]["status"] == "UNAVAILABLE"
    assert "more than 100 observations" in result["errors"][0]["error"]
    assert result["qualification_effect"] == "NONE"



class ContractErrorAdapter:
    name = "contract-error-provider"

    def fetch_company_observations(self, company, pipeline):
        from bd_master.sources.commercial import CommercialAdapterError
        raise CommercialAdapterError("Authorization: Bearer secret-contract-token")


def test_runner_redacts_provider_raised_commercial_adapter_error():
    result = collect_commercial_research(
        [ContractErrorAdapter()],
        [{"company_id": "company-1"}],
        [Pipeline.CRYPTO_PAYMENTS],
    )

    assert result["status"] == "COMPLETED_WITH_ERRORS"
    assert result["errors"][0]["error"] == (
        "CommercialAdapterError: provider details withheld"
    )
    assert "secret-contract-token" not in str(result)
    assert "Authorization" not in str(result)



def test_runner_rejects_unsafe_adapter_name_before_provider_call():
    import pytest

    adapter = InspectCompanyAdapter()
    adapter.name = "provider Authorization: Bearer secret"
    with pytest.raises(ValueError, match="safe 1-64 character identifiers"):
        collect_commercial_research(
            [adapter],
            [{"company_id": "company-1"}],
            [Pipeline.CRYPTO_PAYMENTS],
        )
    assert adapter.company is None



class MutableAdapterName:
    def __init__(self):
        self.name_reads = 0

    @property
    def name(self):
        self.name_reads += 1
        return "safe-provider" if self.name_reads == 1 else "Authorization-Bearer-secret"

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


def test_runner_uses_the_validated_adapter_label_snapshot():
    adapter = MutableAdapterName()
    result = collect_commercial_research(
        [adapter],
        [{"company_id": "company-1"}],
        [Pipeline.CRYPTO_PAYMENTS],
    )

    assert result["status"] == "COMPLETED"
    assert adapter.name_reads == 1
    assert result["observations"][0]["adapter_name"] == "safe-provider"
    assert "Authorization-Bearer-secret" not in str(result)



@pytest.mark.parametrize(
    "website",
    [
        "http://example.com",
        "https://user:password@example.com",
        "https://example.com:8443",
        "https://example.com/path with spaces",
        "https://example.com/path\u00a0space",
        "https://example.com/path\x00evil",
        r"https://example.com\evil",
        "https://example.com/?api_key=secret-token",
        "https://example.com/#access_token=secret-token",
        "https://example.com/?private-key=secret-value",
        "https://example.com/?token=secret-value",
        "https://example.com/?%20access_token%20=secret-value",
        "https://example.com/?access%20token=secret-value",
        "https://example.com/?q=Bearer%20abcdefghijklmnop",
        "https://example.com/?q=%0A",
        "https://example.com/?q=%5C",
    ],
)
def test_runner_rejects_unsafe_company_website_before_provider_call(website):
    import pytest

    adapter = InspectCompanyAdapter()
    with pytest.raises(ValueError, match="company website"):
        collect_commercial_research(
            [adapter],
            [{"company_id": "company-1", "website": website}],
            [Pipeline.CRYPTO_PAYMENTS],
        )
    assert adapter.company is None



class MutableFetcherAdapter:
    name = "stable-fetcher"

    def __init__(self):
        self.fetcher_reads = 0

    @property
    def fetch_company_observations(self):
        self.fetcher_reads += 1
        if self.fetcher_reads == 1:
            return self._fetch
        return None

    def _fetch(self, company, pipeline):
        return []


def test_runner_uses_the_validated_provider_callable_snapshot():
    adapter = MutableFetcherAdapter()
    result = collect_commercial_research(
        [adapter],
        [{"company_id": "company-1"}],
        [Pipeline.CRYPTO_PAYMENTS],
    )

    assert result["status"] == "COMPLETED"
    assert result["attempted_provider_calls"] == 1
    assert adapter.fetcher_reads == 1
