from datetime import datetime, timezone
import pytest
from bd_master.research.buying_intent import classify_buying_intent, classify_discovery_signal

NOW = datetime(2027, 1, 2, 12, tzinfo=timezone.utc)

def observe(excerpt, *, published="2027-01-01T10:00:00+00:00", service=None):
    item = {"source_url": "https://project.example/news", "source_name": "Project announcement",
            "source_type": "PUBLIC_PROJECT_POST", "excerpt": excerpt,
            "published_at": published, "retrieved_at": "2027-01-02T10:00:00+00:00"}
    if service:
        item["service"] = service
    return classify_buying_intent(item, as_of=NOW)

def test_active_rfq_is_distinguished_from_market_weakness():
    result = observe("We are issuing an RFQ for a market-making partner.", service="market_making")
    assert result["classification"] == "ACTIVE_PROCUREMENT"
    assert result["qualification_effect"] == "NONE"

def test_provider_replacement_is_distinct():
    assert observe("We are replacing our underperforming liquidity provider.")["classification"] == "PROVIDER_REPLACEMENT"

def test_explicit_need_is_distinct():
    assert observe("We need a market maker ahead of our launch.")["classification"] == "EXPLICIT_NEED"

def test_upcoming_tge_is_only_a_trigger():
    assert observe("Our TGE and exchange listing are planned for next month; we are preparing market-making operations.")["classification"] == "STRONG_TRIGGER"

def test_undated_procurement_retains_unknown_publication_date():
    item = {"source_url": "https://project.example/news", "source_name": "Project",
            "source_type": "PUBLIC_PROJECT_POST", "excerpt": "We are seeking a market-making partner.",
            "published_at": None, "retrieved_at": "2027-01-02T10:00:00+00:00"}
    result = classify_buying_intent(item, as_of=NOW)
    assert result["classification"] == "ACTIVE_PROCUREMENT"
    assert result["publication_date_status"] == "UNKNOWN"
    assert result["published_at"] is None

def test_weak_liquidity_is_inferred_need_not_procurement():
    assert observe("The token has thin order-book liquidity across exchanges.")["classification"] == "INFERRED_NEED"

def test_old_timestamp_does_not_apply_an_undocumented_recency_cutoff():
    result = observe("We are seeking a market-making partner.", published="2026-09-01T10:00:00+00:00", service="market_making")
    assert result["classification"] == "ACTIVE_PROCUREMENT"
    assert result["publication_date_status"] == "KNOWN"

def test_trigger_without_service_context_is_not_current_opportunity():
    result = observe("Our TGE and exchange listing were announced.", published="2026-09-01T10:00:00+00:00")
    assert result["classification"] == "NO_DEMONSTRATED_NEED"

def test_closed_request_is_historical():
    assert observe("Our RFQ for a market maker is now closed.", service="market_making")["classification"] == "HISTORICAL_NEED"

def test_generic_activity_is_not_buying_intent():
    assert observe("We announced a new community campaign.")["classification"] == "NO_DEMONSTRATED_NEED"

def test_provenance_and_safety_fields_are_preserved():
    result = observe("We are looking for a stablecoin payment gateway.", service="crypto_payment_integration")
    assert result["published_at"] == "2027-01-01T10:00:00+00:00"
    assert result["retrieved_at"] == "2027-01-02T10:00:00+00:00"
    assert result["review_status"] == "UNREVIEWED"
    assert result["outreach_authorized"] is False

@pytest.mark.parametrize("field,value", [
    ("published_at", "2027-01-01T10:00:00"),
    ("retrieved_at", "2027-01-02T10:00:00"),
])
def test_timestamps_must_be_timezone_aware(field, value):
    item = {"source_url": "https://project.example/news", "source_name": "Project",
            "source_type": "PUBLIC_PROJECT_POST", "excerpt": "We need a market maker.",
            "published_at": "2027-01-01T10:00:00+00:00",
            "retrieved_at": "2027-01-02T10:00:00+00:00"}
    item[field] = value
    with pytest.raises(ValueError):
        classify_buying_intent(item, as_of=NOW)


def test_cex_dex_liquidity_request_is_not_mislabelled_market_making():
    result = observe("We are seeking a CEX/DEX liquidity management partner.")
    assert result["classification"] == "ACTIVE_PROCUREMENT"
    assert result["service"] == "cex_dex_liquidity"


def test_service_mention_without_request_or_market_weakness_is_not_a_need():
    assert observe("Our project has a market maker and a liquidity pool.")["classification"] == "NO_DEMONSTRATED_NEED"


def test_generic_tge_without_service_commercial_context_is_not_a_need():
    assert observe("Our TGE and exchange listing are planned for next month.")["classification"] == "NO_DEMONSTRATED_NEED"


def test_public_rss_signal_with_parseable_publication_date_is_classified():
    result = classify_discovery_signal({
        "article_url": "https://news.example.org/project-request",
        "source_name": "Industry News",
        "title": "Project seeks market-making partner",
        "summary": "The project is seeking a market-making partner before its listing.",
        "published_at": "Fri, 01 Jan 2027 10:00:00 GMT",
        "observed_at": "2027-01-02T10:00:00+00:00",
    }, as_of=NOW)
    assert result["classification"] == "ACTIVE_PROCUREMENT"
    assert result["publication_date_status"] == "KNOWN"
    assert result["service"] == "market_making"
    assert result["source_type"] == "PUBLIC_RSS_OR_WEB_DISCOVERY"


def test_public_web_signal_without_publication_date_keeps_date_unknown():
    result = classify_discovery_signal({
        "article_url": "https://news.example.org/provider-search",
        "source_name": "Public web search",
        "title": "Project needs a liquidity provider",
        "snippet": "The team is looking for a liquidity provider.",
        "published_at": None,
        "observed_at": "2027-01-02T10:00:00+00:00",
    }, as_of=NOW)
    assert result["classification"] == "ACTIVE_PROCUREMENT"
    assert result["publication_date_status"] == "UNKNOWN"
    assert result["published_at"] is None


def test_public_discovery_signal_on_http_source_is_rejected_not_classified():
    result = classify_discovery_signal({
        "article_url": "http://news.example.org/provider-search",
        "source_name": "Public RSS",
        "title": "Project seeks market-making partner",
        "summary": "Seeking market-making support.",
        "published_at": None,
        "observed_at": "2027-01-02T10:00:00+00:00",
    }, as_of=NOW)
    assert result["classification"] is None
    assert result["source_status"] == "REJECTED"
    assert result["qualification_effect"] == "NONE"



def test_liquidity_provider_request_is_classified_as_market_making_procurement():
    result = observe("We are seeking a liquidity provider.")
    assert result["classification"] == "ACTIVE_PROCUREMENT"
    assert result["service"] == "market_making"


def test_public_x_result_retains_public_social_source_type():
    result = classify_discovery_signal({
        "article_url": "https://x.com/project/status/123",
        "source_name": "x.com",
        "title": "Project seeks market-making partner",
        "summary": "We are looking for a market maker.",
        "published_at": None,
        "observed_at": "2027-01-02T10:00:00+00:00",
    }, as_of=NOW)
    assert result["source_type"] == "PUBLIC_X_POST_OR_PROFILE"
    assert result["classification"] == "ACTIVE_PROCUREMENT"


def test_public_telegram_result_retains_public_channel_source_type():
    result = classify_discovery_signal({
        "article_url": "https://t.me/s/public_bd_channel/123",
        "source_name": "t.me",
        "title": "Project seeks liquidity provider",
        "summary": "Public channel post: we are looking for a liquidity provider.",
        "published_at": None,
        "observed_at": "2027-01-02T10:00:00+00:00",
    }, as_of=NOW)
    assert result["source_type"] == "PUBLIC_TELEGRAM_CHANNEL_OR_PROFILE"
    assert result["classification"] == "ACTIVE_PROCUREMENT"



def test_discovery_signal_dataclass_is_supported():
    from bd_master.discovery.signals import DiscoverySignal
    from bd_master.models import Pipeline

    signal = DiscoverySignal(
        pipeline=Pipeline.MARKET_MAKING_HFT,
        source_name="Public web search",
        feed_url="https://example.com/feed",
        article_url="https://project.example/news",
        title="Project announces an RFQ",
        summary="We are issuing an RFQ for a market-making partner.",
        publisher="Project",
        published_at="2027-01-01T10:00:00+00:00",
        matched_terms=("RFQ", "market making"),
        observed_at=NOW,
    )
    result = classify_discovery_signal(signal, as_of=NOW)
    assert result["classification"] == "ACTIVE_PROCUREMENT"
    assert result["source_url"] == signal.article_url
    assert result["retrieved_at"] == NOW.isoformat()


def test_unrelated_hiring_language_does_not_become_service_procurement():
    result = observe(
        "We are seeking senior engineers to build our market-making platform."
    )
    assert result["classification"] == "NO_DEMONSTRATED_NEED"


def test_unrelated_need_language_does_not_become_service_need():
    result = observe(
        "We need community managers. Our market maker remains in place."
    )
    assert result["classification"] == "NO_DEMONSTRATED_NEED"


def test_unrelated_funding_or_listing_trigger_is_not_attributed_to_service():
    result = observe(
        "Our TGE is next month. We have a market maker under contract."
    )
    assert result["classification"] == "NO_DEMONSTRATED_NEED"


def test_generic_fiat_payment_gateway_is_not_crypto_payment_service_intent():
    result = observe("We are seeking a payment gateway provider.")
    assert result["classification"] == "NO_DEMONSTRATED_NEED"


def test_old_closed_request_does_not_override_a_new_request_in_a_later_sentence():
    result = observe(
        "Our previous market-making RFQ is closed. We are seeking a new market maker."
    )
    assert result["classification"] == "ACTIVE_PROCUREMENT"


def test_closed_beta_is_not_misclassified_as_a_historical_buying_request():
    result = observe("Our closed beta uses a market maker and liquidity provider.")
    assert result["classification"] == "NO_DEMONSTRATED_NEED"


def test_market_weakness_in_an_unrelated_sentence_is_not_inferred_service_need():
    result = observe(
        "Our market maker is contracted. Order-book depth is thin."
    )
    assert result["classification"] == "NO_DEMONSTRATED_NEED"


def test_tight_spreads_and_low_slippage_are_not_market_weakness():
    result = observe("Our market maker provides low spreads and low slippage.")
    assert result["classification"] == "NO_DEMONSTRATED_NEED"


def test_wide_spreads_are_inferred_market_weakness_not_procurement():
    result = observe("Our market maker has wide spreads across venues.")
    assert result["classification"] == "INFERRED_NEED"


def test_supplied_service_label_cannot_create_service_evidence():
    with pytest.raises(ValueError, match="service must be supported by the source excerpt"):
        observe("We are seeking senior engineers.", service="market_making")
