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
        "errors": [], "prospects": [],
    }
    result = delivery.deliver_prospect_report(report, bot_token="bot", chat_id="owner")
    assert result["status"] == "NO_PROSPECTS"
    assert result["prospects_found"] == 0
    assert result["messages_sent"] == 1
    assert result["status_message_sent"] is True
    assert "NO REVIEWABLE PROSPECTS THIS RUN" in sent[0][2]
    assert "Projects researched: 20" in sent[0][2]
    assert "No prospect outreach has been sent." in sent[0][2]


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
