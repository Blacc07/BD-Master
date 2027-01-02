"""Deliver owner-facing BD Master prospect summaries to a configured Telegram chat."""
from __future__ import annotations

import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


_MAX_MESSAGE_LENGTH = 3900


def format_prospect_message(prospect: dict) -> str:
    if not isinstance(prospect, dict):
        raise ValueError("prospect must be an object")
    lines = [
        "BD MASTER — PROJECT RESEARCH CANDIDATE",
        f"Project: {prospect.get('project_name') or 'Unknown'}",
        f"Token: {prospect.get('token_symbol') or 'Unknown'}",
        f"Chain: {prospect.get('chain_id') or 'Unknown'}",
        f"Contract: {prospect.get('token_address') or 'Not available'}",
        f"Website: {prospect.get('official_website') or 'Not available'}",
        "",
        "PUBLIC BUYING-INTENT EVIDENCE — SEPARATE FROM MARKET CONDITION",
    ]
    intent_signals = prospect.get("buying_intent_signals", [])
    if intent_signals:
        for signal in intent_signals[:4]:
            lines.append(f"- Classification: {signal.get('classification', 'UNREVIEWED')}")
            lines.append(f"  Service: {signal.get('service') or 'Not resolved'}")
            lines.append(f"  Published: {signal.get('published_at') or 'Unknown — recency cannot be confirmed'}")
            lines.append(f"  Retrieved: {signal.get('retrieved_at') or 'Not recorded'}")
            lines.append(f"  Evidence: {signal.get('evidence_excerpt', 'See encrypted run report')}")
            lines.append(f"  Source: {signal.get('source_url', 'Not available')}")
        lines.append("These signals are unreviewed; they do not qualify a lead or prove procurement remains open.")
    else:
        lines.append("No public buying-intent evidence was captured in inspected sources; this does not prove no need exists.")
    lines.extend(["", "SERVICE-FIT / MARKET-CONDITION FINDINGS — NOT BUYING INTENT"])
    for item in prospect.get("service_opportunities", [])[:6]:
        lines.append(f"- Service: {item.get('service', 'Review required')}")
        lines.append(f"  Finding class: {item.get('finding_class', 'REVIEW_REQUIRED')}")
        lines.append(f"  Signal: {item.get('signal_code', 'Not specified')}")
        lines.append(f"  Evidence: {item.get('evidence', 'See source report')}")
        if item.get("interpretation"):
            lines.append(f"  Interpretation: {item['interpretation']}")
        if item.get("source_url"):
            lines.append(f"  Evidence page: {item['source_url']}")
        if item.get("observed_value") is not None:
            lines.append(f"  Observed: {item['observed_value']}")
        if item.get("threshold"):
            lines.append(f"  Threshold: {item['threshold']}")
    market_observations = prospect.get("market_observations", {})
    snapshots = market_observations.get("cex_orderbook_snapshots", []) if isinstance(market_observations, dict) else []
    if snapshots:
        lines.extend(["", "PUBLIC CEX ORDER-BOOK SNAPSHOTS — SYMBOL MAPPING UNVERIFIED"])
        for snapshot in snapshots[:3]:
            if not isinstance(snapshot, dict):
                continue
            lines.append(f"- Venue/pair: {snapshot.get('exchange', 'Unknown')} / {snapshot.get('symbol', 'Unknown')}")
            lines.append(f"  Spread: {snapshot.get('spread_bps', 'Unknown')} bps")
            for band in (50, 100, 200):
                value = snapshot.get(f"total_quote_notional_within_{band}bps")
                lines.append(f"  Two-sided depth within {band} bps: {value if value is not None else 'Unknown'} quote units")
            estimate = snapshot.get("slippage_estimates", {})
            if isinstance(estimate, dict) and estimate.get("status") in {"ESTIMATED", "PARTIAL"}:
                buy = estimate.get("buy", {})
                sell = estimate.get("sell", {})
                lines.append(
                    f"  Slippage at {estimate.get('trade_notional_quote')} {estimate.get('quote_asset', 'quote units')}: "
                    f"buy {buy.get('slippage_bps_vs_mid', 'Unknown')} bps; "
                    f"sell {sell.get('slippage_bps_vs_mid', 'Unknown')} bps ({estimate.get('status')})"
                )
            else:
                lines.append("  Slippage estimate: UNKNOWN — no explicit trade notional supplied.")
            lines.append(f"  Observed: {snapshot.get('observed_at', 'Unknown')}")
            lines.append(f"  Source: {snapshot.get('source_url', 'Not available')}")
        lines.append("These symbol-based snapshots are unverified context, not issuer-owned trading activity or qualification evidence.")
    market_profile = prospect.get("market_quality_profile", {})
    if isinstance(market_profile, dict) and market_profile.get("metric_groups"):
        lines.extend(["", "30-DAY MARKET HISTORY — EXACT ASSET, VENUE-SEPARATED"])
        metric_groups = sorted(
            market_profile.get("metric_groups", []),
            key=lambda group: (
                0 if "volume" in str(group.get("metric_name", "")).casefold() else 1,
                str(group.get("venue_id", "")),
                str(group.get("metric_name", "")),
                str(group.get("provider_id", "")),
            ),
        )
        for group in metric_groups[:4]:
            metric_name = str(group.get("metric_name", "Unknown metric"))
            lines.append(f"- {group.get('venue_id', 'Unknown venue')} / {metric_name} ({group.get('provider_id', 'Unknown provider')})")
            lines.append(f"  Samples: {group.get('sample_count', 0)} across {group.get('coverage_days', 0)} days")
            lines.append(f"  Latest: {group.get('latest_value', 'Unknown')} {group.get('unit', '')}; range: {group.get('minimum_value', 'Unknown')}–{group.get('maximum_value', 'Unknown')}")
            if group.get("change_pct_first_to_last") is not None:
                lines.append(f"  First-to-last change: {group['change_pct_first_to_last']:.2f}%")
            if any(term in metric_name.casefold() for term in ("volume", "liquidity", "tvl", "depth", "spread")):
                cv = group.get("coefficient_of_variation_pct")
                label = "Volume variability" if "volume" in metric_name.casefold() else "Observed variability"
                if cv is None:
                    lines.append(f"  {label}: insufficient observations")
                else:
                    lines.append(f"  {label} (coefficient of variation): {cv:.2f}%")
            observations = group.get("observations", [])
            if observations:
                latest = observations[-1]
                period_start = latest.get("period_start")
                period_end = latest.get("period_end")
                if period_start or period_end:
                    lines.append(f"  Latest measurement window: {period_start or 'Unknown'} to {period_end or 'Unknown'}")
                lines.append(f"  Latest source: {latest.get('source_url', 'Not available')}")
            freshness = group.get("freshness_statuses", [])
            if freshness:
                lines.append(f"  Stored freshness: {', '.join(freshness)}")
    else:
        lines.extend(["", "30-DAY MARKET HISTORY", "No stored exact-asset history found; this is UNKNOWN, not zero."])
    venue_context = market_profile.get("venue_concentration", {}) if isinstance(market_profile, dict) else {}
    slippage_context = market_profile.get("slippage_estimates", {}) if isinstance(market_profile, dict) else {}
    snapshot_slippage_available = isinstance(snapshots, list) and any(
        isinstance(item, dict)
        and isinstance(item.get("slippage_estimates"), dict)
        and item["slippage_estimates"].get("status") in {"ESTIMATED", "PARTIAL"}
        for item in snapshots
    )
    lines.extend(["", "VENUE CONCENTRATION AND SLIPPAGE"])
    lines.append(
        "Venue concentration: "
        f"{venue_context.get('status', 'UNKNOWN')} — "
        f"{venue_context.get('reason', 'Comparable verified cross-venue data not available.')}"
    )
    if snapshot_slippage_available:
        lines.append("Slippage estimates: available for explicitly supplied quote notionals; CEX symbol attribution remains unverified.")
    else:
        lines.append(
            "Slippage estimates: "
            f"{slippage_context.get('status', 'UNKNOWN')} — "
            f"{slippage_context.get('reason', 'Trade notional and verified executable order book not supplied.')}"
        )

    readiness = prospect.get("buyer_readiness", {})
    dimensions = readiness.get("dimensions", {}) if isinstance(readiness, dict) else {}
    lines.extend(["", "PUBLIC BUYER-READINESS EVIDENCE — NOT A SCORE"])
    if dimensions:
        for dimension, detail in dimensions.items():
            if not isinstance(detail, dict):
                continue
            lines.append(f"- {dimension}: {detail.get('status', 'UNKNOWN')}")
            evidence_rows = detail.get("evidence", [])
            if evidence_rows and isinstance(evidence_rows[0], dict):
                evidence = evidence_rows[0]
                excerpt = " ".join(str(evidence.get("excerpt", "")).split())
                if excerpt:
                    lines.append(f"  Evidence: {excerpt[:180]}")
                lines.append(f"  Source: {evidence.get('source_url', 'Not available')}")
    else:
        lines.append("Readiness dimensions were not observed in the inspected public pages.")
    lines.append("Dimensions are independent evidence observations; no readiness score or buyer-intent inference is applied.")
    decision_makers = prospect.get("decision_maker_candidates", [])
    if decision_makers:
        lines.extend(["", "PUBLIC DECISION-MAKER CANDIDATES — UNVERIFIED"])
        for person in decision_makers[:3]:
            lines.append(f"- {person.get('full_name', 'Unknown person')} — {person.get('observed_title', 'Title unknown')}")
            lines.append(f"  Role status: {person.get('role_status', 'UNKNOWN')}; authority: {person.get('decision_authority_status', 'UNKNOWN')}")
            excerpt = " ".join(str(person.get("source_excerpt", "")).split())
            if excerpt:
                lines.append(f"  Proof excerpt: {excerpt[:180]}")
            lines.append(f"  Source: {person.get('source_url', 'Not available')}")
    else:
        lines.extend(["", "PUBLIC DECISION-MAKER CANDIDATES", "No candidate was identified in the inspected pages; this does not establish that none exists."])
    lines.extend(["", "PUBLIC CONTACT CHANNELS"])
    contacts = prospect.get("public_contacts", [])
    if contacts:
        for contact in contacts[:12]:
            lines.append(
                f"- {contact.get('channel_type', 'CONTACT')}: "
                f"{contact.get('channel_value', 'Not available')}"
            )
    else:
        lines.append("- No public contact channel was found on the reviewed official pages.")
    lines.extend([
        "",
        "Evidence is a research lead, not a confirmed diagnosis. Human review required.",
        f"First-party source: {(prospect.get('first_party_research') or {}).get('source_url', 'Not available')}",
        "No prospect outreach has been sent.",
    ])
    message = "\n".join(lines)
    if len(message) > _MAX_MESSAGE_LENGTH:
        message = message[:_MAX_MESSAGE_LENGTH - 40].rstrip() + "\n[Report truncated; see encrypted run report.]"
    return message


def send_telegram_message(bot_token: str, chat_id: str, message: str, *, timeout: int = 15) -> dict:
    if not isinstance(bot_token, str) or not bot_token.strip():
        raise ValueError("Telegram bot token is required")
    if not isinstance(chat_id, str) or not chat_id.strip():
        raise ValueError("Telegram chat ID is required")
    if not isinstance(message, str) or not message.strip() or len(message) > 4096:
        raise ValueError("Telegram message must contain 1–4096 characters")
    if isinstance(timeout, bool) or not isinstance(timeout, int) or not 1 <= timeout <= 60:
        raise ValueError("timeout must be between 1 and 60 seconds")

    payload = json.dumps({"chat_id": chat_id.strip(), "text": message}).encode("utf-8")
    request = Request(
        f"https://api.telegram.org/bot{bot_token.strip()}/sendMessage",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            result = json.loads(response.read(256_000).decode("utf-8"))
    except HTTPError as exc:
        try:
            error_result = json.loads(exc.read(256_000).decode("utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            error_result = None
        code = error_result.get("error_code") if isinstance(error_result, dict) else exc.code
        description = error_result.get("description") if isinstance(error_result, dict) else None
        if not isinstance(description, str):
            description = "Telegram returned an unreadable error response"
        description = " ".join(description.replace(bot_token.strip(), "[redacted]").replace(chat_id.strip(), "[redacted]").split())[:240]
        raise RuntimeError(f"Telegram API error {code}: {description}") from None
    except (URLError, TimeoutError, OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Telegram transport failed ({type(exc).__name__})") from None
    if not isinstance(result, dict) or result.get("ok") is not True:
        code = result.get("error_code") if isinstance(result, dict) else "unknown"
        description = result.get("description") if isinstance(result, dict) else None
        if not isinstance(description, str):
            description = "Telegram API rejected the delivery"
        description = " ".join(description.replace(bot_token.strip(), "[redacted]").replace(chat_id.strip(), "[redacted]").split())[:240]
        raise RuntimeError(f"Telegram API error {code}: {description}")
    return {"sent": True, "message_id": (result.get("result") or {}).get("message_id")}


def deliver_prospect_report(report: dict, *, bot_token: str | None = None,
                             chat_id: str | None = None, pause_seconds: float = 1.0) -> dict:
    if not isinstance(report, dict) or report.get("record_type") != "TOKEN_PROJECT_PROSPECT_RESEARCH":
        raise ValueError("Expected a token project prospect research report")
    token = bot_token if bot_token is not None else os.environ.get("BD_MASTER_TELEGRAM_BOT_TOKEN")
    destination = chat_id if chat_id is not None else os.environ.get("BD_MASTER_TELEGRAM_CHAT_ID")
    prospects = report.get("prospects", [])
    if not isinstance(prospects, list):
        raise ValueError("Prospects field must be a list")
    if not token or not destination:
        raise RuntimeError("Telegram delivery requires BD_MASTER_TELEGRAM_BOT_TOKEN and BD_MASTER_TELEGRAM_CHAT_ID")
    if isinstance(pause_seconds, bool) or not isinstance(pause_seconds, (int, float)) or not 0 <= pause_seconds <= 5:
        raise ValueError("pause_seconds must be between 0 and 5 seconds")

    if not prospects:
        message = "\n".join([
            "BD MASTER — DAILY DISCOVERY UPDATE",
            "Status: NO REVIEWABLE PROSPECTS THIS RUN",
            f"Projects researched: {report.get('projects_researched', 0)}",
            f"Official websites found: {report.get('official_website_count', 0)}",
            f"First-party pages fetched: {report.get('first_party_pages_fetched', 0)}",
            f"Contact channels found: {report.get('contact_channels_found', 0)}",
            f"Public buying-intent signals found: {report.get('buying_intent_signal_count', 0)}",
            f"Public buying-intent observations assessed: {report.get('buying_intent_assessment_count', 0)}",
            f"Decision-maker candidates found: {report.get('decision_maker_candidate_count', 0)}",
            f"Projects with stored 30-day market history: {report.get('projects_with_market_history', 0)}",
            f"Research errors: {len(report.get('errors', [])) if isinstance(report.get('errors'), list) else 0}",
            "",
            "No reviewable service-fit candidate was identified from the evidence available in this run.",
            "Missing first-party data remains UNKNOWN; this run does not establish that projects lack service needs.",
            "Buying-intent signals, if any, remain separate research evidence and do not qualify a lead.",
            "No prospect outreach has been sent.",
        ])
        result = send_telegram_message(token, destination, message)
        return {
            "status": "NO_PROSPECTS", "prospects_found": 0, "messages_sent": 1,
            "status_message_sent": True,
            "deliveries": [{"message_type": "RUN_STATUS", "message_id": result.get("message_id")}],
            "prospect_outreach_sent": False,
        }

    sent = []
    for index, prospect in enumerate(prospects[:50]):
        result = send_telegram_message(token, destination, format_prospect_message(prospect))
        sent.append({"project_name": prospect.get("project_name"), "message_id": result.get("message_id")})
        if pause_seconds and index + 1 < min(len(prospects), 50):
            time.sleep(pause_seconds)
    return {
        "status": "SENT",
        "prospects_found": len(prospects),
        "messages_sent": len(sent),
        "deliveries": sent,
        "prospect_outreach_sent": False,
    }




def format_company_prospect_message(company: dict) -> str:
    """Format one unreviewed company research candidate without implying buyer status."""
    if not isinstance(company, dict):
        raise ValueError("company must be an object")
    identity = company.get("identity_evidence") or {}
    research = company.get("service_opportunity_research") or {}
    lines = [
        "BD MASTER — COMPANY SERVICE-RESEARCH CANDIDATE",
        f"Company: {company.get('company_name') or 'Unknown'}",
        f"Website: {company.get('official_website') or 'Not available'}",
        f"Identity status: {company.get('company_identity_status') or 'NOT ESTABLISHED'}",
        f"Identity source: {identity.get('source_url') or 'Not available'}",
        f"Research status: {company.get('company_prospect_status') or 'UNREVIEWED'}",
        "",
        "SERVICE ACTIVITY EVIDENCE — NOT BUYING INTENT",
    ]
    contexts = company.get("service_research_context") or []
    if contexts:
        lines.extend(f"- {item}" for item in contexts[:8])
    else:
        lines.append("- No service-relevant first-party activity was observed.")
    findings = []
    for key in (
        "market_quality_findings",
        "hft_activity_findings",
        "market_making_activity_findings",
        "payment_platform_activity_findings",
        "integration_fit_review_candidates",
        "crypto_payment_support_findings",
    ):
        values = research.get(key, [])
        if isinstance(values, list):
            findings.extend((key, item) for item in values if isinstance(item, dict))
    for key, item in findings[:6]:
        lines.append(f"- Evidence category: {key}")
        excerpt = item.get("excerpt") or item.get("signal_phrase")
        if not excerpt and isinstance(item.get("findings"), list) and item["findings"]:
            excerpt = item["findings"][0].get("excerpt") or item["findings"][0].get("signal_phrase")
        if excerpt:
            lines.append(f"  Evidence: {' '.join(str(excerpt).split())[:220]}")
        lines.append(f"  Retrieved: {item.get('retrieved_at') or 'Unknown'}")
        lines.append(f"  Source: {item.get('source_url') or 'Not available'}")
    people = company.get("decision_maker_candidates", [])
    lines.extend(["", "PUBLIC DECISION-MAKER CANDIDATES — UNVERIFIED"])
    if people:
        for person in people[:4]:
            lines.append(f"- {person.get('full_name') or 'Unknown'} — {person.get('observed_title') or 'Title unknown'}")
            lines.append(f"  Role status: {person.get('role_status') or 'UNKNOWN'}")
            if person.get("source_excerpt"):
                lines.append(f"  Proof: {' '.join(str(person['source_excerpt']).split())[:180]}")
            lines.append(f"  Source: {person.get('source_url') or 'Not available'}")
    else:
        lines.append("- No decision-maker candidate was identified in inspected pages.")
    contacts = company.get("contact_channels", [])
    lines.extend(["", "PUBLIC CONTACT CHANNELS"])
    if contacts:
        for contact in contacts[:8]:
            lines.append(f"- {contact.get('channel_type') or 'CONTACT'}: {contact.get('channel_value') or 'Not available'}")
            if contact.get("source_url"):
                lines.append(f"  Source: {contact['source_url']}")
    else:
        lines.append("- No public contact channel was found.")
    lines.extend([
        "",
        "Identity and service evidence remain unreviewed. Buying intent and commercial capacity are not established.",
        "Mandatory eligibility checks and human review remain outstanding. No qualification or outreach was performed.",
    ])
    message = "\n".join(lines)
    if len(message) > _MAX_MESSAGE_LENGTH:
        message = message[:_MAX_MESSAGE_LENGTH - 40].rstrip() + "\n[Report truncated; see encrypted run report.]"
    return message


def format_unattributed_buying_intent_message(signal: dict) -> str:
    """Format a public intent observation without attaching it to an unverified company."""
    if not isinstance(signal, dict):
        raise ValueError("signal must be an object")
    lines = [
        "BD MASTER — UNATTRIBUTED PUBLIC BUYING-INTENT SIGNAL",
        f"Classification: {signal.get('classification') or 'UNREVIEWED'}",
        f"Service: {signal.get('service') or 'Not resolved'}",
        f"Pipeline: {signal.get('pipeline') or 'Not resolved'}",
        f"Source type: {signal.get('source_type') or 'PUBLIC_WEB_DISCOVERY'}",
        f"Source: {signal.get('source_name') or signal.get('discovery_source_name') or 'Not available'}",
        f"Published: {signal.get('published_at') or 'Unknown'}",
        f"Retrieved: {signal.get('retrieved_at') or 'Not recorded'}",
        f"Evidence: {' '.join(str(signal.get('evidence_excerpt') or '').split())[:900]}",
        f"Source URL: {signal.get('source_url') or 'Not available'}",
        "",
        "Company/project attribution is UNVERIFIED. This is not a qualified lead; verify the source owner, project identity and whether any procurement remains open.",
        "No outreach has been sent.",
    ]
    message = "\n".join(lines)
    if len(message) > _MAX_MESSAGE_LENGTH:
        message = message[:_MAX_MESSAGE_LENGTH - 40].rstrip() + "\n[Signal truncated; see encrypted run report.]"
    return message


def deliver_company_prospect_report(report: dict, *, bot_token: str | None = None,
                                    chat_id: str | None = None,
                                    pause_seconds: float = 1.0) -> dict:
    """Deliver first-party company research and separately attributed public intent signals."""
    if not isinstance(report, dict) or report.get("record_type") != "UNREVIEWED_DOMAIN_IDENTITY_PROSPECT_RESEARCH":
        raise ValueError("Expected an unreviewed domain identity prospect research report")
    token = bot_token if bot_token is not None else os.environ.get("BD_MASTER_TELEGRAM_BOT_TOKEN")
    destination = chat_id if chat_id is not None else os.environ.get("BD_MASTER_TELEGRAM_CHAT_ID")
    companies = report.get("companies", [])
    if not isinstance(companies, list):
        raise ValueError("Companies field must be a list")
    if not token or not destination:
        raise RuntimeError("Telegram delivery requires BD_MASTER_TELEGRAM_BOT_TOKEN and BD_MASTER_TELEGRAM_CHAT_ID")
    if isinstance(pause_seconds, bool) or not isinstance(pause_seconds, (int, float)) or not 0 <= pause_seconds <= 5:
        raise ValueError("pause_seconds must be between 0 and 5 seconds")

    domain_research = report.get("domain_research")
    if isinstance(domain_research, dict) and isinstance(domain_research.get("results"), list):
        newly_identified_domain_ids = {
            item.get("candidate_id")
            for item in domain_research["results"]
            if isinstance(item, dict)
            and isinstance(item.get("candidate_id"), int)
            and not isinstance(item.get("candidate_id"), bool)
            and item.get("identity_candidates_persisted", 0)
        }
        candidate_companies = [
            item for item in companies
            if isinstance(item, dict)
            and item.get("domain_candidate_id") in newly_identified_domain_ids
        ]
    else:
        # Compatibility for reports created before the persisted delivery-dedupe fields.
        candidate_companies = companies
    prospects = [
        item for item in candidate_companies
        if isinstance(item, dict)
        and item.get("company_prospect_status") in {
            "ACTIVITY_BASED_SERVICE_FIT_RESEARCH_CANDIDATE",
            "MARKET_GAP_RESEARCH_CANDIDATE",
        }
        and not item.get("service_provider_or_competitor_candidate")
        and item.get("company_identity_status")
        and item.get("official_website")
    ]
    web_search = report.get("web_search") if isinstance(report.get("web_search"), dict) else {}
    raw_signals = (
        web_search.get("new_buying_intent_signals", [])
        if "new_buying_intent_signals" in web_search
        else web_search.get("buying_intent_signals", [])
    )
    if not isinstance(raw_signals, list):
        raw_signals = []
    signals = [
        item for item in raw_signals
        if isinstance(item, dict)
        and item.get("classification") in {
            "ACTIVE_PROCUREMENT", "PROVIDER_REPLACEMENT", "EXPLICIT_NEED",
            "STRONG_TRIGGER", "INFERRED_NEED", "HISTORICAL_NEED",
        }
        and isinstance(item.get("source_url"), str)
        and item.get("source_url", "").startswith("https://")
    ][:10]

    sent = []
    if not prospects:
        if signals:
            status_line = "Status: NO NEW FIRST-PARTY SERVICE-FIT CANDIDATES; PUBLIC INTENT SIGNALS FOLLOW SEPARATELY"
            outcome_line = f"{len(signals)} newly persisted public intent signal(s) will be sent as separate, unattributed messages."
        else:
            status_line = "Status: NO NEW FIRST-PARTY SERVICE-FIT CANDIDATES OR PUBLIC INTENT SIGNALS THIS RUN"
            outcome_line = "No newly persisted reviewable service-fit candidate or public intent signal was found in this run."
        web_search = report.get("web_search") if isinstance(report.get("web_search"), dict) else {}
        domain_research = report.get("domain_research") if isinstance(report.get("domain_research"), dict) else {}
        identity_research = report.get("identity_research") if isinstance(report.get("identity_research"), dict) else {}
        service_research = report.get("service_research") if isinstance(report.get("service_research"), dict) else {}
        contact_research = report.get("contact_research") if isinstance(report.get("contact_research"), dict) else {}

        def observed_count(container: dict, key: str) -> str:
            value = container.get(key)
            return str(value) if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else "Unknown"

        message = "\n".join([
            "BD MASTER — COMPANY DISCOVERY UPDATE",
            status_line,
            f"Public search queries completed: {observed_count(web_search, 'query_count')}",
            f"Domain candidates discovered: {observed_count(web_search, 'candidate_count')}",
            f"New domain candidates persisted: {observed_count(web_search, 'new_candidates_persisted')}",
            f"First-party domains researched: {observed_count(domain_research, 'researched_count')}",
            f"First-party homepage fetch failures: {observed_count(domain_research, 'fetch_failed_count')}",
            f"Company identity candidates: {observed_count(identity_research, 'identity_candidates_loaded')}",
            f"Companies researched: {observed_count(report, 'company_count')}",
            f"First-party service pages fetched: {observed_count(service_research, 'pages_fetched')}",
            f"Public contact channels found: {observed_count(contact_research, 'channels_found')}",
            f"Unattributed public intent signals: {len(signals)}",
            "",
            outcome_line,
            "Missing or unavailable evidence remains UNKNOWN; no buying intent is inferred from missing data. Any listed public signals remain unverified and unattributed.",
            "No outreach has been sent.",
        ])
        result = send_telegram_message(token, destination, message)
        sent.append({"message_type": "RUN_STATUS", "message_id": result.get("message_id")})

    for index, company in enumerate(prospects[:30]):
        result = send_telegram_message(token, destination, format_company_prospect_message(company))
        sent.append({
            "message_type": "COMPANY_RESEARCH_CANDIDATE",
            "company_name": company.get("company_name"),
            "message_id": result.get("message_id"),
        })
        if pause_seconds and index + 1 < min(len(prospects), 30):
            time.sleep(pause_seconds)

    for index, signal in enumerate(signals):
        result = send_telegram_message(token, destination, format_unattributed_buying_intent_message(signal))
        sent.append({
            "message_type": "UNATTRIBUTED_BUYING_INTENT_SIGNAL",
            "classification": signal.get("classification"),
            "source_url": signal.get("source_url"),
            "message_id": result.get("message_id"),
        })
        if pause_seconds and index + 1 < len(signals):
            time.sleep(pause_seconds)

    return {
        "status": "SENT" if prospects or signals else "NO_COMPANY_PROSPECTS",
        "prospects_found": len(prospects),
        "signals_found": len(signals),
        "messages_sent": len(sent),
        "deliveries": sent,
        "outreach_sent": False,
    }


def _call_telegram_api(method: str, bot_token: str, payload: dict | None = None,
                       *, timeout: int = 15) -> dict:
    """Call a Telegram Bot API method without leaking credentials in errors."""
    from urllib.parse import urlencode

    if not isinstance(bot_token, str) or not bot_token.strip():
        raise ValueError("Telegram bot token is required")
    base = f"https://api.telegram.org/bot{bot_token.strip()}/{method}"
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        request = Request(base, data=data, headers={"Content-Type": "application/json"}, method="POST")
    else:
        query = urlencode(payload or {})
        request = Request(f"{base}?{query}" if query else base, method="GET")
    try:
        with urlopen(request, timeout=timeout) as response:
            result = json.loads(response.read(256_000).decode("utf-8"))
    except HTTPError as exc:
        try:
            error_result = json.loads(exc.read(256_000).decode("utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            error_result = None
        code = error_result.get("error_code") if isinstance(error_result, dict) else exc.code
        description = error_result.get("description") if isinstance(error_result, dict) else None
        if not isinstance(description, str):
            description = "Telegram returned an unreadable error response"
        redactions = [bot_token.strip()]
        if isinstance(payload, dict):
            redactions.extend(str(value) for value in payload.values() if isinstance(value, (str, int)))
        for secret_value in redactions:
            if secret_value:
                description = description.replace(secret_value, "[redacted]")
        description = " ".join(description.split())[:200]
        raise RuntimeError(f"Telegram {method} failed ({code}): {description}") from None
    except (URLError, TimeoutError, OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Telegram {method} transport failed ({type(exc).__name__})") from None
    if not isinstance(result, dict) or result.get("ok") is not True:
        code = result.get("error_code") if isinstance(result, dict) else "unknown"
        description = result.get("description") if isinstance(result, dict) else None
        if not isinstance(description, str):
            description = "Telegram returned an invalid response"
        redactions = [bot_token.strip()]
        if isinstance(payload, dict):
            redactions.extend(str(value) for value in payload.values() if isinstance(value, (str, int)))
        for secret_value in redactions:
            if secret_value:
                description = description.replace(secret_value, "[redacted]")
        description = " ".join(description.split())[:200]
        raise RuntimeError(f"Telegram {method} failed ({code}): {description}")
    return result.get("result") if isinstance(result.get("result"), dict) else {}


def validate_telegram_destination(*, bot_token: str | None = None,
                                   chat_id: str | None = None,
                                   timeout: int = 15) -> dict:
    """Verify bot identity, destination resolution and channel posting rights.

    This performs read-only getMe/getChat/getChatMember checks; it does not send
    a message or modify Telegram state.
    """
    token = bot_token if bot_token is not None else os.environ.get("BD_MASTER_TELEGRAM_BOT_TOKEN")
    destination = chat_id if chat_id is not None else os.environ.get("BD_MASTER_TELEGRAM_CHAT_ID")
    if not token or not destination:
        raise RuntimeError("Telegram preflight requires BD_MASTER_TELEGRAM_BOT_TOKEN and BD_MASTER_TELEGRAM_CHAT_ID")
    if destination != destination.strip() or any(ch.isspace() for ch in destination):
        raise ValueError("Telegram chat ID must be a single non-empty value")

    bot = _call_telegram_api("getMe", token, timeout=timeout)
    bot_id = bot.get("id")
    if isinstance(bot_id, bool) or not isinstance(bot_id, int):
        raise RuntimeError("Telegram getMe returned no valid bot ID")
    chat = _call_telegram_api("getChat", token, {"chat_id": destination}, timeout=timeout)
    chat_type = chat.get("type")
    if chat_type != "channel":
        raise RuntimeError(f"Telegram destination resolved, but is type {chat_type or 'unknown'}, not a channel")
    member = _call_telegram_api(
        "getChatMember", token, {"chat_id": destination, "user_id": bot_id}, timeout=timeout,
    )
    status = member.get("status")
    if status not in {"administrator", "creator"}:
        raise RuntimeError(
            f"Telegram bot @{bot.get('username', 'unknown')} is not an administrator of the configured channel (status: {status or 'unknown'})"
        )
    if status == "administrator" and member.get("can_post_messages") is not True:
        raise RuntimeError("Telegram bot is an administrator but does not have can_post_messages permission")
    return {
        "status": "PASSED",
        "bot_username": bot.get("username"),
        "bot_id": bot_id,
        "chat_type": chat_type,
        "bot_chat_status": status,
        "can_post_messages": True,
        "message_sent": False,
    }
