from datetime import datetime, timezone

import pytest

from bd_master.models import Pipeline
from bd_master.qualification.decision import PIPELINE_DIMENSIONS
from bd_master.sources.commercial import (
    CommercialAdapterError,
    CommercialObservation,
    validate_company_observations,
)


def observation(**overrides):
    values = {
        "company_id": "company-1",
        "pipeline": Pipeline.CRYPTO_PAYMENTS,
        "dimension": "payment_activity",
        "value": {"transfer_count": 12, "window_days": 30},
        "source_name": "Public company report",
        "source_url": "https://research.example/report",
        "excerpt": "Exact source excerpt describing the reported activity.",
        "observed_at": datetime(2026, 12, 25, tzinfo=timezone.utc),
        "source_group": "research.example",
    }
    values.update(overrides)
    return CommercialObservation(**values)


@pytest.mark.parametrize(
    ("pipeline", "dimension"),
    [
        (Pipeline.MARKET_MAKING_HFT, "payment_activity"),
        (Pipeline.CRYPTO_PAYMENTS, "liquidity_and_trading_activity"),
        (Pipeline.CRYPTO_PAYMENTS, "unreviewed_custom_score"),
    ],
)
def test_commercial_observation_rejects_dimensions_outside_pipeline_contract(pipeline, dimension):
    with pytest.raises(CommercialAdapterError, match="not supported for the selected pipeline"):
        observation(pipeline=pipeline, dimension=dimension)


def test_commercial_dimension_allowlist_matches_qualification_dimensions():
    from bd_master.sources.commercial import COMMERCIAL_DIMENSIONS

    commercial_dimensions = {
        pipeline.value: set(dimensions)
        for pipeline, dimensions in COMMERCIAL_DIMENSIONS.items()
    }
    qualification_dimensions = {
        pipeline: set(dimensions)
        for pipeline, dimensions in PIPELINE_DIMENSIONS.items()
    }
    assert all(
        required <= commercial_dimensions[pipeline]
        for pipeline, required in qualification_dimensions.items()
    )
    assert "reported_customer_count" in commercial_dimensions[Pipeline.CRYPTO_PAYMENTS.value]
    assert "reported_customer_count" not in commercial_dimensions[Pipeline.MARKET_MAKING_HFT.value]
    with pytest.raises(TypeError):
        COMMERCIAL_DIMENSIONS[Pipeline.MARKET_MAKING_HFT] = frozenset({"unsafe_custom_dimension"})


def test_commercial_observation_accepts_pipeline_specific_hft_dimension():
    item = observation(
        pipeline=Pipeline.MARKET_MAKING_HFT,
        dimension="liquidity_and_trading_activity",
    )
    assert item.to_record()["dimension"] == "liquidity_and_trading_activity"


@pytest.mark.parametrize("status", [None, [], {}, 7])
def test_commercial_observation_rejects_malformed_attribution_status(status):
    with pytest.raises(CommercialAdapterError, match="attribution"):
        observation(attribution_status=status)


def test_commercial_observation_is_explicitly_non_qualifying():
    item = observation()
    record = item.to_record()

    assert record["record_type"] == "COMMERCIAL_RESEARCH_OBSERVATION"
    assert record["qualification_usable"] is False
    assert record["qualification_effect"] == "NONE"
    assert record["attribution_status"] == "UNVERIFIED"


def test_commercial_and_first_party_credential_policies_stay_in_sync():
    from bd_master.research.first_party import (
        _SECRET_JSON_FIELD_NAMES,
        _SECRET_TEXT_PATTERN as first_party_pattern,
        _SECRET_URL_KEYS,
    )
    from bd_master.sources.commercial import (
        _SECRET_QUERY_KEYS,
        _SECRET_TEXT_PATTERN as commercial_pattern,
    )

    assert commercial_pattern.pattern == first_party_pattern.pattern
    assert _SECRET_JSON_FIELD_NAMES == _SECRET_QUERY_KEYS == _SECRET_URL_KEYS


def test_commercial_observation_bounds_mapping_key_before_scanning():
    oversized_key = "x" * (64 * 1024 + 1)
    with pytest.raises(CommercialAdapterError, match="mapping key exceeds the 64 KiB limit"):
        observation(value={oversized_key: "ordinary value"})


@pytest.mark.parametrize("url", [
    "http://research.example/report",
    "https://user:pass@research.example/report",
    "https://research.example:8443/report",
    "https://",
    "https://research.example/path with spaces",
    "https://research.example/path\u00a0space",
    "https://research.example/path\x00evil",
    r"https://research.example\evil",
])
def test_commercial_observation_rejects_unsafe_source_urls(url):
    with pytest.raises(CommercialAdapterError):
        observation(source_url=url)


def test_commercial_observation_rejects_credential_material_in_company_id():
    with pytest.raises(CommercialAdapterError, match="company_id appears to contain credential material"):
        observation(company_id="api_key=leakedsecretvalue")

    with pytest.raises(CommercialAdapterError, match="company_id appears to contain credential material"):
        observation(company_id="ａｃｃｅｓｓ＿ｔｏｋｅｎ＝leakedsecretvalue")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("excerpt", "Provider report says Bearer abcdefghijklmnop was used."),
        ("source_name", "api_key=abcdefghijk"),
        ("source_group", "password: hunter2-secret"),
        ("excerpt", "private_key=supersecretvalue"),
        ("excerpt", "api_token: abcdefghijkl"),
        ("excerpt", "api key: x"),
        ("excerpt", "access token=abc"),
        ("excerpt", "token=supersecretvalue"),
        ("excerpt", "token=x"),
        ("source_name", "key: anothersecretvalue"),
        ("source_name", "key: ab"),
    ],
)
def test_commercial_observation_rejects_credential_material_in_provenance(field, value):
    with pytest.raises(CommercialAdapterError, match="credential material|excessive percent-encoding"):
        observation(**{field: value})


def test_commercial_observation_rejects_unicode_compatibility_credential_values():
    with pytest.raises(CommercialAdapterError, match="credential material|excessive percent-encoding"):
        observation(excerpt="ａｐｉ＿ｋｅｙ＝leakedsecretvalue")

    with pytest.raises(CommercialAdapterError, match="credential material|excessive percent-encoding"):
        observation(value={"description": "ｔｏｋｅｎ＝leakedsecretvalue"})


def test_commercial_observation_rejects_unicode_compatibility_credential_keys():
    with pytest.raises(CommercialAdapterError, match="credential fields"):
        observation(value={"ａｃｃｅｓｓ＿ｔｏｋｅｎ": "secret-value"})

    with pytest.raises(CommercialAdapterError, match="credential query parameters|excessive percent-encoding|credential material"):
        observation(source_url="https://research.example/report?ａｃｃｅｓｓ＿ｔｏｋｅｎ=secret-value")


def test_commercial_observation_rejects_credentials_embedded_in_payload_keys():
    with pytest.raises(CommercialAdapterError, match="field name contains credential material"):
        observation(value={"metadata api_key=leaked-secret": "ordinary value"})

    with pytest.raises(CommercialAdapterError, match="field name contains credential material"):
        observation(value={"authorization: Bearer abcdefghijklmnop": "metadata"})

    with pytest.raises(CommercialAdapterError, match="field name contains credential material"):
        observation(value={"details": {"nested token=leaked-secret": "metadata"}})


def test_commercial_observation_rejects_credential_query_parameters():
    with pytest.raises(CommercialAdapterError, match="credential query parameters|excessive percent-encoding|credential material"):
        observation(source_url="https://research.example/report?access_token=secret-token")

    with pytest.raises(CommercialAdapterError, match="credential query parameters|excessive percent-encoding|credential material"):
        observation(source_url="https://research.example/report#access_token=secret-token")
    with pytest.raises(CommercialAdapterError, match="credential query parameters|excessive percent-encoding|credential material"):
        observation(source_url="https://research.example/report?private-key=secret-value")
    with pytest.raises(CommercialAdapterError, match="credential query parameters|excessive percent-encoding|credential material"):
        observation(source_url="https://research.example/report?token=secret-value")
    with pytest.raises(CommercialAdapterError, match="credential query parameters|excessive percent-encoding|credential material"):
        observation(source_url="https://research.example/report?access__token=secret-value")
    with pytest.raises(CommercialAdapterError, match="credential query parameters|excessive percent-encoding|credential material"):
        observation(source_url="https://research.example/report?clientsecret=")
    with pytest.raises(CommercialAdapterError, match="credential query parameters|excessive percent-encoding|credential material"):
        observation(source_url="https://research.example/report?access%255Ftoken=")
    with pytest.raises(CommercialAdapterError, match="credential query parameters|excessive percent-encoding|credential material"):
        observation(source_url="https://research.example/report?%20access_token%20=secret-value")
    with pytest.raises(CommercialAdapterError, match="credential query parameters|excessive percent-encoding|credential material"):
        observation(source_url="https://research.example/report?access%20token=secret-value")
    with pytest.raises(CommercialAdapterError, match="credential material|excessive percent-encoding"):
        observation(source_url="https://research.example/report?%2574oken%253Dsecret-value")
    with pytest.raises(CommercialAdapterError, match="excessive percent-encoding"):
        observation(source_url="https://research.example/report?%252574oken%25253Dsecret-value")
    with pytest.raises(CommercialAdapterError, match="encoded controls|excessive percent-encoding"):
        observation(source_url="https://research.example/report?q=%25250A")
    with pytest.raises(CommercialAdapterError, match="credential material|excessive percent-encoding"):
        observation(source_url="https://research.example/report?q=Bearer%20abcdefghijklmnop")
    with pytest.raises(CommercialAdapterError, match="encoded controls"):
        observation(source_url="https://research.example/report?q=%0A")
    with pytest.raises(CommercialAdapterError, match="encoded controls"):
        observation(source_url="https://research.example/report?q=%5C")


def test_commercial_observation_requires_timezone_aware_timestamp():
    with pytest.raises(CommercialAdapterError, match="timezone-aware"):
        observation(observed_at=datetime(2026, 12, 25))


def test_commercial_observation_rejects_attempt_to_enable_qualification():
    with pytest.raises(CommercialAdapterError, match="never be qualification-usable"):
        observation(qualification_usable=True)


def test_commercial_observation_rejects_non_finite_payload_numbers():
    with pytest.raises(CommercialAdapterError, match="finite"):
        observation(value={"reported_ratio": float("nan")})


def test_company_observation_validation_rejects_cross_company_and_pipeline_data():
    with pytest.raises(CommercialAdapterError, match="different company"):
        validate_company_observations(
            [observation(company_id="other-company")],
            company_id="company-1",
            pipeline=Pipeline.CRYPTO_PAYMENTS,
        )
    with pytest.raises(CommercialAdapterError, match="different pipeline"):
        validate_company_observations(
            [observation(
                pipeline=Pipeline.MARKET_MAKING_HFT,
                dimension="liquidity_and_trading_activity",
            )],
            company_id="company-1",
            pipeline=Pipeline.CRYPTO_PAYMENTS,
        )


def test_company_observation_validation_rejects_duplicate_dimension_source():
    item = observation()
    with pytest.raises(CommercialAdapterError, match="duplicate"):
        validate_company_observations(
            [item, item],
            company_id="company-1",
            pipeline=Pipeline.CRYPTO_PAYMENTS,
        )


def test_company_observation_validation_rejects_oversized_result():
    item = observation()
    with pytest.raises(CommercialAdapterError, match="more than 100 observations"):
        validate_company_observations(
            [item] * 101,
            company_id="company-1",
            pipeline=Pipeline.CRYPTO_PAYMENTS,
        )


def test_company_observation_validation_rejects_unsafe_expected_company_id():
    item = observation()
    with pytest.raises(CommercialAdapterError, match="credential material|excessive percent-encoding"):
        validate_company_observations(
            [item],
            company_id="ａｐｉ＿ｋｅｙ＝leakedsecretvalue",
            pipeline=Pipeline.CRYPTO_PAYMENTS,
        )


def test_company_observation_validation_accepts_empty_result_and_valid_records():
    item = observation()
    assert validate_company_observations(
        [item],
        company_id="company-1",
        pipeline=Pipeline.CRYPTO_PAYMENTS,
    ) == [item]
    assert validate_company_observations(
        [],
        company_id="company-1",
        pipeline=Pipeline.CRYPTO_PAYMENTS,
    ) == []


def test_commercial_observation_snapshots_and_freezes_nested_payloads():
    original = {"summary": {"count": 3}, "labels": ["settled"]}
    item = observation(value=original)

    original["summary"]["count"] = 999
    original["labels"].append("mutated")

    assert item.to_record()["value"] == {
        "summary": {"count": 3},
        "labels": ["settled"],
    }
    with pytest.raises(TypeError):
        item.value["summary"]["count"] = 7


@pytest.mark.parametrize("payload", [
    {"bad": object()},
    {1: "non-string key"},
    {"nested": {"ratio": float("inf")}},
])
def test_commercial_observation_rejects_non_json_or_non_finite_payloads(payload):
    with pytest.raises(CommercialAdapterError):
        observation(value=payload)


@pytest.mark.parametrize(
    "payload",
    [
        {"access_token": "secret-token-value"},
        {"access__token": "secret-token-value"},
        {"clientsecret": "secret-token-value"},
        {"nested": {"api___key": "secret-key-value"}},
        {"token": "secret-token-value"},
        {"key": "secret-key-material"},
        {"nested": {"TOKEN": "secret-token-value"}},
        {"nested": {"api key": "secret-key-value"}},
        {"nested": {"private-key": "secret-key-material"}},
        {" access_token ": "secret-token-value"},
        {"access token": "secret-token-value"},
        {"nested": {"api-key": "secret-key-value"}},
        {"description": "Provider returned Bearer abcdefghijklmnop"},
        {"description": "Provider response token=supersecretvalue"},
        {"nested": {"message": "key: anothersecretvalue"}},
        {"nested": {"message": "api key: x"}},
        {"nested": {"message": "access token=abc"}},
    ],
)
def test_commercial_observation_rejects_credentials_in_structured_payload(payload):
    with pytest.raises(CommercialAdapterError, match="credential"):
        observation(value=payload)



def test_commercial_observation_rejects_oversized_payload():
    with pytest.raises(CommercialAdapterError, match="64 KiB"):
        observation(value={"large": "x" * (65 * 1024)})


def test_commercial_observation_rejects_excessive_nesting():
    payload = {"leaf": 1}
    for _ in range(17):
        payload = {"nested": payload}
    with pytest.raises(CommercialAdapterError, match="nesting limit"):
        observation(value=payload)


def test_commercial_observation_rejects_excessive_payload_node_count():
    with pytest.raises(CommercialAdapterError, match="node limit"):
        observation(value={"items": list(range(4096))})


def test_commercial_observation_rejects_oversized_provenance_excerpt():
    with pytest.raises(CommercialAdapterError, match="provenance text limit"):
        observation(excerpt="x" * 4097)


def test_commercial_observation_rejects_oversized_source_url_before_parsing():
    with pytest.raises(CommercialAdapterError, match="source_url exceeds the provenance text limit"):
        observation(source_url="https://research.example/" + "x" * 5000)



def test_commercial_observation_rejects_oversized_scalar_before_serialization():
    with pytest.raises(CommercialAdapterError, match="string exceeds"):
        observation(value={"large": "x" * (65 * 1024)})


def test_commercial_observation_rejects_oversized_integer():
    with pytest.raises(CommercialAdapterError, match="integer exceeds"):
        observation(value={"large": 1 << (65 * 1024 * 8)})
