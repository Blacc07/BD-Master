import json

import pytest

from bd_master import telegram_delivery as delivery


def _report():
    return {
        "record_type": "TOKEN_PROJECT_PROSPECT_RESEARCH",
        "prospects": [{
            "project_name": "Example Project",
            "token_symbol": "EXM",
            "chain_id": "eip155:1",
            "token_address": "0x1111111111111111111111111111111111111111",
            "official_website": "https://example.org",
            "service_opportunities": [{
                "service": "CEX_DEX_LIQUIDITY_PROVISION_AND_MANAGEMENT",
                "signal_code": "LOW_LIQUIDITY_RELATIVE_TO_MARKET_CAP",
                "evidence": "Observed liquidity is low relative to circulating market cap.",
                "observed_value": 0.002,
                "threshold": "less than 0.5%",
            }],
            "public_contacts": [{
                "channel_type": "OFFICIAL_TELEGRAM",
                "channel_value": "https://t.me/example",
            }],
            "first_party_research": {"source_url": "https://example.org/"},
        }],
    }


def test_format_prospect_message_contains_weakness_service_and_public_contacts():
    message = delivery.format_prospect_message(_report()["prospects"][0])
    assert "Example Project" in message
    assert "LOW_LIQUIDITY_RELATIVE_TO_MARKET_CAP" in message
    assert "CEX_DEX_LIQUIDITY_PROVISION_AND_MANAGEMENT" in message
    assert "https://t.me/example" in message
    assert "No prospect outreach has been sent." in message
    assert len(message) <= 4096


def test_no_prospects_sends_owner_run_status_without_claiming_a_prospect(monkeypatch):
    sent = []
    monkeypatch.setattr(delivery, "send_telegram_message", lambda token, chat, message: (
        sent.append((token, chat, message)) or {"sent": True, "message_id": 456}
    ))
    report = {
        "record_type": "TOKEN_PROJECT_PROSPECT_RESEARCH",
        "projects_researched": 20, "official_website_count": 2,
        "first_party_pages_fetched": 2, "contact_channels_found": 18,
        "buying_intent_signal_count": 2, "buying_intent_assessment_count": 9,
        "errors": [], "prospects": [],
    }
    result = delivery.deliver_prospect_report(report, bot_token="bot", chat_id="owner")
    assert result["status"] == "NO_PROSPECTS"
    assert result["prospects_found"] == 0
    assert result["messages_sent"] == 1
    assert result["status_message_sent"] is True
    assert "NO REVIEWABLE PROSPECTS THIS RUN" in sent[0][2]
    assert "Projects researched: 20" in sent[0][2]
    assert "Public buying-intent signals found: 2" in sent[0][2]
    assert "Public buying-intent observations assessed: 9" in sent[0][2]
    assert "Missing first-party data remains UNKNOWN" in sent[0][2]
    assert "No prospect outreach has been sent." in sent[0][2]
    assert "\\n" not in sent[0][2]
    assert "\n" in sent[0][2]


def test_no_prospects_still_requires_telegram_credentials():
    with pytest.raises(RuntimeError, match="BD_MASTER_TELEGRAM_BOT_TOKEN"):
        delivery.deliver_prospect_report({"record_type": "TOKEN_PROJECT_PROSPECT_RESEARCH", "prospects": []})


def test_delivery_requires_owner_telegram_credentials():
    with pytest.raises(RuntimeError, match="BD_MASTER_TELEGRAM_BOT_TOKEN"):
        delivery.deliver_prospect_report(_report(), bot_token="", chat_id="")


def test_send_telegram_message_uses_documented_send_message_endpoint_and_payload(monkeypatch):
    class Response:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self, limit):
            return json.dumps({"ok": True, "result": {"message_id": 123}}).encode()

    captured = {}
    def fake_urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["payload"] = json.loads(request.data)
        captured["timeout"] = timeout
        return Response()

    monkeypatch.setattr(delivery, "urlopen", fake_urlopen)
    result = delivery.send_telegram_message("bot-token", "chat-id", "hello")
    assert result == {"sent": True, "message_id": 123}
    assert captured["url"] == "https://api.telegram.org/botbot-token/sendMessage"
    assert captured["payload"] == {"chat_id": "chat-id", "text": "hello"}


def test_telegram_errors_do_not_expose_bot_token(monkeypatch):
    def fail(*args, **kwargs):
        raise OSError("https://api.telegram.org/botsecret-token/sendMessage failed")
    monkeypatch.setattr(delivery, "urlopen", fail)
    with pytest.raises(RuntimeError) as error:
        delivery.send_telegram_message("secret-token", "chat", "hello")
    assert "secret-token" not in str(error.value)


def test_telegram_api_rejection_reports_safe_description_without_credentials(monkeypatch):
    class Response:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self, limit):
            return json.dumps({
                "ok": False,
                "error_code": 403,
                "description": "Forbidden: bot was blocked by the user",
            }).encode()

    monkeypatch.setattr(delivery, "urlopen", lambda request, timeout: Response())
    with pytest.raises(RuntimeError, match="Telegram API error 403: Forbidden: bot was blocked by the user") as error:
        delivery.send_telegram_message("secret-token", "secret-chat", "hello")
    assert "secret-token" not in str(error.value)
    assert "secret-chat" not in str(error.value)


def test_prospect_message_distinguishes_activity_fit_from_weakness():
    from bd_master.telegram_delivery import format_prospect_message

    message = format_prospect_message({
        "project_name": "Example",
        "token_symbol": "EXM",
        "service_opportunities": [{
            "service": "HFT_EXECUTION_INFRASTRUCTURE_REVIEW",
            "finding_class": "FIRST_PARTY_ACTIVITY_FIT_ONLY",
            "signal_code": "FIRST_PARTY_HFT_ACTIVITY",
            "evidence": "We operate high-frequency trading infrastructure.",
            "interpretation": (
                "This establishes service relevance only; it does not establish a weakness."
            ),
            "source_url": "https://example.org/markets",
        }],
        "public_contacts": [],
    })
    assert "Finding class: FIRST_PARTY_ACTIVITY_FIT_ONLY" in message
    assert "does not establish a weakness" in message
    assert "Evidence page: https://example.org/markets" in message


def test_telegram_preflight_verifies_bot_channel_and_post_permission(monkeypatch):
    responses = [
        {"ok": True, "result": {"id": 123, "is_bot": True, "username": "bd_test_bot"}},
        {"ok": True, "result": {"id": -100123, "type": "channel", "title": "Private Leads"}},
        {"ok": True, "result": {"status": "administrator", "can_post_messages": True}},
    ]
    calls = []

    class Response:
        def __init__(self, payload):
            self.payload = payload
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self, limit):
            return json.dumps(self.payload).encode()

    def fake_urlopen(request, timeout):
        calls.append(request.full_url.split("/")[-1].split("?")[0])
        return Response(responses.pop(0))

    monkeypatch.setattr(delivery, "urlopen", fake_urlopen)
    result = delivery.validate_telegram_destination(bot_token="secret-token", chat_id="-100123")
    assert calls == ["getMe", "getChat", "getChatMember"]
    assert result["status"] == "PASSED"
    assert result["bot_username"] == "bd_test_bot"
    assert result["chat_type"] == "channel"
    assert result["can_post_messages"] is True
    assert result["message_sent"] is False


def test_telegram_preflight_fails_safely_when_channel_cannot_be_resolved(monkeypatch):
    responses = [
        {"ok": True, "result": {"id": 123, "is_bot": True, "username": "bd_test_bot"}},
        {"ok": False, "error_code": 400, "description": "Bad Request: chat not found"},
    ]

    class Response:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self, limit):
            return json.dumps(responses.pop(0)).encode()

    monkeypatch.setattr(delivery, "urlopen", lambda request, timeout: Response())
    with pytest.raises(RuntimeError, match="getChat") as error:
        delivery.validate_telegram_destination(bot_token="secret-token", chat_id="-100-secret")
    assert "secret-token" not in str(error.value)
    assert "-100-secret" not in str(error.value)


def test_telegram_preflight_rejects_admin_without_post_permission(monkeypatch):
    responses = [
        {"ok": True, "result": {"id": 123, "is_bot": True, "username": "bd_test_bot"}},
        {"ok": True, "result": {"id": -100123, "type": "channel"}},
        {"ok": True, "result": {"status": "administrator", "can_post_messages": False}},
    ]

    class Response:
        def __init__(self, payload):
            self.payload = payload
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self, limit):
            return json.dumps(self.payload).encode()

    monkeypatch.setattr(delivery, "urlopen", lambda request, timeout: Response(responses.pop(0)))
    with pytest.raises(RuntimeError, match="can_post_messages"):
        delivery.validate_telegram_destination(bot_token="secret-token", chat_id="-100123")


def test_prospect_message_separates_buying_intent_from_market_weakness():
    message = delivery.format_prospect_message({
        "project_name": "Example",
        "buying_intent_signals": [{
            "classification": "ACTIVE_PROCUREMENT",
            "service": "market_making",
            "published_at": None,
            "evidence_excerpt": "We are seeking a market-making partner.",
            "source_url": "https://example.org/market-making",
        }],
    })
    assert "PUBLIC BUYING-INTENT EVIDENCE" in message
    assert "ACTIVE_PROCUREMENT" in message
    assert "Unknown — recency cannot be confirmed" in message
    assert "do not qualify a lead" in message
    assert message.index("PUBLIC BUYING-INTENT EVIDENCE") < message.index("SERVICE-FIT / MARKET-CONDITION")


def test_prospect_message_marks_decision_maker_candidates_unverified():
    message = delivery.format_prospect_message({
        "project_name": "Example",
        "decision_maker_candidates": [{
            "full_name": "Jane Example",
            "observed_title": "Head of Markets",
            "role_status": "UNKNOWN",
            "decision_authority_status": "UNKNOWN",
            "source_url": "https://example.org/team",
        }],
    })
    assert "PUBLIC DECISION-MAKER CANDIDATES — UNVERIFIED" in message
    assert "Jane Example — Head of Markets" in message
    assert "Role status: UNKNOWN; authority: UNKNOWN" in message


def test_prospect_message_shows_depth_bands_as_unverified_symbol_context():
    message = delivery.format_prospect_message({
        "project_name": "Example",
        "market_observations": {
            "cex_asset_mapping_status": "SYMBOL_ONLY_UNVERIFIED",
            "cex_orderbook_snapshots": [{
                "exchange": "binance",
                "symbol": "EXAMPLEUSDT",
                "spread_bps": 120,
                "total_quote_notional_within_50bps": 1000,
                "total_quote_notional_within_100bps": 2500,
                "total_quote_notional_within_200bps": 6000,
                "observed_at": "2027-01-02T10:00:00+00:00",
                "source_url": "https://api.binance.com/api/v3/depth?symbol=EXAMPLEUSDT",
            }],
        },
    })
    assert "SYMBOL MAPPING UNVERIFIED" in message
    assert "Two-sided depth within 50 bps: 1000 quote units" in message
    assert "Two-sided depth within 100 bps: 2500 quote units" in message
    assert "Two-sided depth within 200 bps: 6000 quote units" in message
    assert "not issuer-owned trading activity" in message


def test_prospect_message_summarizes_30_day_market_history_without_cross_venue_aggregation():
    message = delivery.format_prospect_message({
        "project_name": "Example",
        "market_quality_profile": {
            "metric_groups": [{
                "venue_id": "dexscreener",
                "metric_name": "volume_24h_usd",
                "sample_count": 3,
                "coverage_days": 11.0,
                "latest_value": "90000",
                "minimum_value": "90000",
                "maximum_value": "110000",
                "median_value": "100000",
                "change_pct_first_to_last": -10.0,
                "unit": "USD",
                "provider_id": "dexscreener",
                "freshness_statuses": ["FRESH", "STALE"],
                "observations": [{
                    "source_url": "https://data.example.org/volume",
                    "period_start": "2027-01-01T10:00:00+00:00",
                    "period_end": "2027-01-02T10:00:00+00:00",
                }],
            }],
        },
    })
    assert "30-DAY MARKET HISTORY — EXACT ASSET, VENUE-SEPARATED" in message
    assert "Samples: 3 across 11.0 days" in message
    assert "dexscreener" in message
    assert "Stored freshness: FRESH, STALE" in message
    assert "Latest measurement window:" in message
    assert "https://data.example.org/volume" in message


def test_prospect_message_marks_absent_market_history_unknown_not_zero():
    message = delivery.format_prospect_message({
        "project_name": "Example",
        "market_quality_profile": {"metric_groups": [], "history_available": False},
    })
    assert "No stored exact-asset history found; this is UNKNOWN, not zero." in message



def test_prospect_message_includes_readiness_evidence_and_explicit_unknowns():
    message = delivery.format_prospect_message({
        "project_name": "Example",
        "buyer_readiness": {
            "dimensions": {
                "investors_raise": {
                    "status": "OBSERVED_UNREVIEWED",
                    "evidence": [{
                        "excerpt": "The project raised a seed round from Example Ventures.",
                        "source_url": "https://example.org/funding",
                    }],
                },
                "budget": {"status": "UNKNOWN", "evidence": []},
            },
        },
    })
    assert "PUBLIC BUYER-READINESS EVIDENCE — NOT A SCORE" in message
    assert "investors_raise: OBSERVED_UNREVIEWED" in message
    assert "The project raised a seed round" in message
    assert "budget: UNKNOWN" in message
    assert "no readiness score" in message


def test_prospect_message_includes_decision_maker_proof_excerpt():
    message = delivery.format_prospect_message({
        "project_name": "Example",
        "decision_maker_candidates": [{
            "full_name": "Jane Example",
            "observed_title": "Head of Markets",
            "source_excerpt": "Jane Example — Head of Markets at Example Protocol.",
            "role_status": "UNKNOWN",
            "decision_authority_status": "UNKNOWN",
            "source_url": "https://example.org/team",
        }],
    })
    assert "Proof excerpt: Jane Example — Head of Markets" in message


def test_market_history_report_prioritizes_volume_and_shows_descriptive_variability():
    message = delivery.format_prospect_message({
        "project_name": "Example",
        "market_quality_profile": {
            "history_available": True,
            "metric_groups": [
                {
                    "venue_id": "dex:uniswap",
                    "metric_name": "dex_pool_tvl_usd",
                    "provider_id": "dexscreener",
                    "sample_count": 4,
                    "coverage_days": 20,
                    "latest_value": "1000",
                    "minimum_value": "800",
                    "maximum_value": "1200",
                    "median_value": "1000",
                    "unit": "USD",
                    "coefficient_of_variation_pct": 12.0,
                    "observations": [],
                    "freshness_statuses": ["FRESH"],
                },
                {
                    "venue_id": "dex:uniswap",
                    "metric_name": "volume_24h_usd",
                    "provider_id": "dexscreener",
                    "sample_count": 4,
                    "coverage_days": 20,
                    "latest_value": "1000",
                    "minimum_value": "800",
                    "maximum_value": "1200",
                    "median_value": "1000",
                    "unit": "USD",
                    "coefficient_of_variation_pct": 18.5,
                    "observations": [],
                    "freshness_statuses": ["FRESH"],
                },
            ],
        },
    })
    volume_position = message.index("volume_24h_usd")
    tvl_position = message.index("dex_pool_tvl_usd")
    assert volume_position < tvl_position
    assert "Volume variability (coefficient of variation): 18.50%" in message
    assert "Observed variability (coefficient of variation): 12.00%" in message
    assert "Venue concentration: UNKNOWN" in message
    assert "Slippage estimates: UNKNOWN" in message
    assert "consistency grade" not in message.casefold()


def test_company_prospect_message_keeps_identity_and_decision_makers_unverified():
    message = delivery.format_company_prospect_message({
        "company_name": "Example Payments",
        "official_website": "https://example.org",
        "company_identity_status": "UNREVIEWED_FIRST_PARTY_JSONLD_IDENTITY_CANDIDATE",
        "identity_evidence": {"source_url": "https://example.org/about"},
        "company_prospect_status": "ACTIVITY_BASED_SERVICE_FIT_RESEARCH_CANDIDATE",
        "service_research_context": ["FIRST_PARTY_PAYMENT_PLATFORM_ACTIVITY"],
        "service_opportunity_research": {
            "integration_fit_review_candidates": [{
                "source_url": "https://example.org/payments",
                "retrieved_at": "2027-01-02T10:00:00+00:00",
                "excerpt": "Merchant settlement and payment orchestration are active.",
            }],
        },
        "decision_maker_candidates": [{
            "full_name": "Jane Example", "observed_title": "Head of Markets",
            "role_status": "UNKNOWN", "source_url": "https://example.org/team",
            "source_excerpt": "Jane Example — Head of Markets",
        }],
        "contact_channels": [{"channel_type": "EMAIL", "channel_value": "bd@example.org"}],
    })
    assert "Example Payments" in message
    assert "UNREVIEWED_FIRST_PARTY_JSONLD_IDENTITY_CANDIDATE" in message
    assert "NOT BUYING INTENT" in message
    assert "Jane Example" in message
    assert "Role status: UNKNOWN" in message
    assert "https://example.org/team" in message
    assert "No qualification or outreach was performed." in message


def test_company_prospect_delivery_excludes_competitors_and_sends_status_when_empty(monkeypatch):
    sent = []
    monkeypatch.setattr(delivery, "send_telegram_message", lambda token, chat, message: (
        sent.append((token, chat, message)) or {"sent": True, "message_id": 789}
    ))
    report = {
        "record_type": "UNREVIEWED_DOMAIN_IDENTITY_PROSPECT_RESEARCH",
        "company_count": 1,
        "identity_research": {"identity_candidates_loaded": 1},
        "service_research": {"pages_fetched": 2},
        "contact_research": {"channels_found": 0},
        "companies": [{
            "company_name": "Existing Provider",
            "official_website": "https://provider.example",
            "company_identity_status": "UNREVIEWED_FIRST_PARTY_JSONLD_IDENTITY_CANDIDATE",
            "company_prospect_status": "ACTIVITY_BASED_SERVICE_FIT_RESEARCH_CANDIDATE",
            "service_provider_or_competitor_candidate": True,
        }],
    }
    result = delivery.deliver_company_prospect_report(report, bot_token="bot", chat_id="owner")
    assert result["status"] == "NO_COMPANY_PROSPECTS"
    assert result["prospects_found"] == 0
    assert result["messages_sent"] == 1
    assert "Missing or unavailable evidence remains UNKNOWN" in sent[0][2]
    assert "No outreach has been sent." in sent[0][2]


def test_unattributed_public_buying_intent_is_delivered_separately_from_company_candidates(monkeypatch):
    sent = []
    monkeypatch.setattr(delivery, "send_telegram_message", lambda token, chat, message: (
        sent.append((token, chat, message)) or {"sent": True, "message_id": len(sent)}
    ))
    report = {
        "record_type": "UNREVIEWED_DOMAIN_IDENTITY_PROSPECT_RESEARCH",
        "company_count": 0,
        "companies": [],
        "web_search": {"buying_intent_signals": [{
            "classification": "ACTIVE_PROCUREMENT",
            "service": "market_making",
            "pipeline": "market_making_hft",
            "source_type": "PUBLIC_X_POST_OR_PROFILE",
            "source_name": "X public search",
            "published_at": None,
            "retrieved_at": "2027-01-02T10:00:00+00:00",
            "evidence_excerpt": "We are seeking a market-making partner.",
            "source_url": "https://x.com/project/status/123",
            "company_attribution_status": "UNVERIFIED",
        }, {
            "classification": "NO_DEMONSTRATED_NEED",
            "source_url": "https://example.org/no-need",
        }]},
    }
    result = delivery.deliver_company_prospect_report(report, bot_token="bot", chat_id="owner", pause_seconds=0)
    assert result["status"] == "SENT"
    assert result["prospects_found"] == 0
    assert result["signals_found"] == 1
    assert result["messages_sent"] == 2
    assert "UNATTRIBUTED PUBLIC BUYING-INTENT SIGNAL" in sent[1][2]
    assert "ACTIVE_PROCUREMENT" in sent[1][2]
    assert "Company/project attribution is UNVERIFIED" in sent[1][2]
    assert "https://x.com/project/status/123" in sent[1][2]
    assert "No outreach has been sent." in sent[1][2]


def test_unattributed_buying_intent_message_keeps_project_attribution_unverified():
    message = delivery.format_unattributed_buying_intent_message({
        "classification": "ACTIVE_PROCUREMENT",
        "service": "market_making",
        "pipeline": "market_making_hft",
        "source_type": "PUBLIC_X_POST_OR_PROFILE",
        "source_name": "Project account",
        "published_at": None,
        "retrieved_at": "2027-01-02T10:00:00+00:00",
        "evidence_excerpt": "We are seeking a market maker.",
        "source_url": "https://x.com/project/status/123",
    })
    assert "UNATTRIBUTED PUBLIC BUYING-INTENT SIGNAL" in message
    assert "PUBLIC_X_POST_OR_PROFILE" in message
    assert "Published: Unknown" in message
    assert "Company/project attribution is UNVERIFIED" in message
    assert "No outreach has been sent." in message


def test_company_report_delivers_public_intent_separately_without_company_attribution(monkeypatch):
    sent = []
    monkeypatch.setattr(delivery, "send_telegram_message", lambda token, chat, message: (
        sent.append(message) or {"sent": True, "message_id": len(sent)}
    ))
    report = {
        "record_type": "UNREVIEWED_DOMAIN_IDENTITY_PROSPECT_RESEARCH",
        "companies": [],
        "company_count": 0,
        "web_search": {
            "buying_intent_signals": [
                {
                    "classification": "ACTIVE_PROCUREMENT",
                    "service": "market_making",
                    "pipeline": "market_making_hft",
                    "source_type": "PUBLIC_X_POST_OR_PROFILE",
                    "source_name": "Project account",
                    "published_at": None,
                    "retrieved_at": "2027-01-02T10:00:00+00:00",
                    "evidence_excerpt": "We are seeking a market maker.",
                    "source_url": "https://x.com/project/status/123",
                    "company_attribution_status": "UNVERIFIED",
                },
                {
                    "classification": "NO_DEMONSTRATED_NEED",
                    "source_url": "https://example.org/no-need",
                },
            ],
        },
    }
    result = delivery.deliver_company_prospect_report(
        report, bot_token="bot", chat_id="owner", pause_seconds=0,
    )
    assert result["prospects_found"] == 0
    assert result["signals_found"] == 1
    assert result["messages_sent"] == 2
    assert "NO NEW FIRST-PARTY SERVICE-FIT CANDIDATES" in sent[0]
    assert "Public search queries completed: Unknown" in sent[0]
    assert "First-party domains researched: Unknown" in sent[0]
    assert "Company identity candidates: Unknown" in sent[0]
    assert "1 newly persisted public intent signal" in sent[0]
    assert "NO NEW FIRST-PARTY SERVICE-FIT CANDIDATES OR PUBLIC INTENT SIGNALS" not in sent[0]
    assert "UNATTRIBUTED PUBLIC BUYING-INTENT SIGNAL" in sent[1]
    assert "Company/project attribution is UNVERIFIED" in sent[1]
    assert "No outreach has been sent." in sent[1]


def test_owner_report_displays_slippage_only_for_explicit_trade_notional():
    message = delivery.format_prospect_message({
        "project_name": "Example",
        "market_observations": {
            "cex_orderbook_snapshots": [{
                "exchange": "binance",
                "symbol": "EXAMPLEUSDT",
                "spread_bps": 20,
                "total_quote_notional_within_50bps": 1000,
                "total_quote_notional_within_100bps": 2000,
                "total_quote_notional_within_200bps": 3000,
                "slippage_estimates": {
                    "status": "ESTIMATED",
                    "trade_notional_quote": 1000,
                    "quote_asset": "USDT",
                    "buy": {"slippage_bps_vs_mid": 10},
                    "sell": {"slippage_bps_vs_mid": 12},
                },
                "observed_at": "2027-01-02T10:00:00+00:00",
                "source_url": "https://api.binance.com/api/v3/depth",
            }],
        },
        "market_quality_profile": {
            "venue_concentration": {"status": "UNKNOWN", "reason": "No comparable venues."},
            "slippage_estimates": {"status": "UNKNOWN", "reason": "No trade notional."},
        },
    })
    assert "Slippage at 1000 USDT: buy 10 bps; sell 12 bps (ESTIMATED)" in message
    assert "Slippage estimates: available for explicitly supplied quote notionals" in message


def test_company_delivery_sends_only_newly_persisted_identity_candidates_and_signals(monkeypatch):
    sent = []
    monkeypatch.setattr(delivery, "send_telegram_message", lambda token, chat, message:
        sent.append(message) or {"sent": True, "message_id": len(sent)}
    )
    company = lambda name, domain_id: {
        "company_name": name,
        "official_website": f"https://{name.lower().replace(' ', '')}.example",
        "company_identity_status": "UNREVIEWED_FIRST_PARTY_JSONLD_IDENTITY_CANDIDATE",
        "company_prospect_status": "ACTIVITY_BASED_SERVICE_FIT_RESEARCH_CANDIDATE",
        "domain_candidate_id": domain_id,
        "identity_evidence": {"source_url": "https://example.org/about"},
        "service_opportunity_research": {},
        "service_research_context": [],
        "decision_maker_candidates": [],
        "contact_channels": [],
    }
    old_signal = {
        "classification": "ACTIVE_PROCUREMENT",
        "service": "market_making",
        "source_url": "https://x.com/old/status/1",
        "evidence_excerpt": "Old procurement request.",
    }
    new_signal = {
        "classification": "EXPLICIT_NEED",
        "service": "crypto_payment_integration",
        "source_url": "https://t.me/newchannel/2",
        "evidence_excerpt": "We need crypto payment integration.",
    }
    report = {
        "record_type": "UNREVIEWED_DOMAIN_IDENTITY_PROSPECT_RESEARCH",
        "companies": [company("New Company", 1), company("Previously Sent Company", 2)],
        "company_count": 2,
        "domain_research": {"results": [
            {"candidate_id": 1, "identity_candidates_persisted": 1},
            {"candidate_id": 2, "identity_candidates_persisted": 0},
        ]},
        "web_search": {
            "buying_intent_signals": [old_signal, new_signal],
            "new_buying_intent_signals": [new_signal],
        },
    }
    result = delivery.deliver_company_prospect_report(
        report, bot_token="bot", chat_id="owner", pause_seconds=0,
    )
    assert result["prospects_found"] == 1
    assert result["signals_found"] == 1
    assert result["messages_sent"] == 2
    assert "New Company" in sent[0]
    assert "Previously Sent Company" not in sent[0]
    assert "We need crypto payment integration." in sent[1]
    assert "Old procurement request." not in sent[1]
