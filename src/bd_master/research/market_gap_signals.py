"""Candidate-only market structure gap detection for token prospecting.

Metrics indicate observable market conditions that may warrant human review.
They are not proof of a persistent weakness, issuer ownership, or service need.
"""
from __future__ import annotations

from datetime import datetime, timezone
import math

from bd_master.research.prospect_ranking import score_market_gap_prospect


def _metric(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number >= 0 else None


def detect_market_gap_signals(candidate: dict, *, observed_at: str | None = None) -> dict:
    if not isinstance(candidate, dict):
        raise ValueError("candidate must be an object")
    metrics = candidate.get("market_observations")
    if not isinstance(metrics, dict):
        metrics = {}
    market_cap = _metric(metrics.get("market_cap_usd"))
    fdv = _metric(metrics.get("fdv_usd"))
    volume = _metric(metrics.get("volume_24h_usd"))
    liquidity = _metric(metrics.get("liquidity_usd"))
    dex_pool_volume = _metric(metrics.get("dex_pool_volume_24h_usd"))
    dex_pool_liquidity = _metric(metrics.get("dex_pool_liquidity_usd"))
    dex_market_volume = _metric(metrics.get("dex_market_volume_24h_usd"))
    dex_market_liquidity = _metric(metrics.get("dex_market_liquidity_usd"))
    if dex_pool_volume is not None and dex_pool_liquidity is not None:
        liquidity_scope = "INDIVIDUAL_DEX_POOL"
        pool_volume = dex_pool_volume
        pool_liquidity = dex_pool_liquidity
    elif dex_market_volume is not None and dex_market_liquidity is not None:
        liquidity_scope = "TOKEN_DEX_SEARCH_AGGREGATE"
        pool_volume = dex_market_volume
        pool_liquidity = dex_market_liquidity
    else:
        liquidity_scope = "LEGACY_PROVIDER_SCOPE_UNKNOWN"
        pool_volume = volume
        pool_liquidity = liquidity
    if dex_pool_liquidity is not None:
        liquidity_for_cap = dex_pool_liquidity
        liquidity_cap_scope = "INDIVIDUAL_DEX_POOL"
    elif dex_market_liquidity is not None:
        liquidity_for_cap = dex_market_liquidity
        liquidity_cap_scope = "TOKEN_DEX_SEARCH_AGGREGATE"
    else:
        liquidity_for_cap = liquidity
        liquidity_cap_scope = "LEGACY_PROVIDER_SCOPE_UNKNOWN"
    cex_spread_bps = _metric(metrics.get("cex_spread_bps_max"))
    cex_depth = _metric(metrics.get("cex_depth_1pct_usd_min"))
    cex_mapping_verified = metrics.get("cex_asset_mapping_verified") is True
    # FDV is deliberately not substituted for circulating market cap.
    cap_source = "market_cap_usd" if market_cap is not None else None
    turnover = volume / market_cap if volume is not None and market_cap and market_cap > 0 else None
    liquidity_ratio = liquidity_for_cap / market_cap if liquidity_for_cap is not None and market_cap and market_cap > 0 else None
    signals = []

    if market_cap is not None and market_cap >= 10_000_000 and volume is not None:
        if turnover < 0.01:
            signals.append({
                "code": "LARGE_CAP_LOW_TRADING_TURNOVER",
                "severity": "HIGH",
                "observed_value": turnover,
                "threshold": "24h reported volume / circulating market cap < 1%",
                "service_opportunity": "MARKET_ACTIVITY_CONTEXT_ONLY",
                "interpretation": "Large reported market capitalisation with low reported 24-hour turnover; investigate market depth, venue coverage and sustained activity.",
            })
        elif turnover < 0.03:
            signals.append({
                "code": "LOW_TRADING_TURNOVER",
                "severity": "MEDIUM",
                "observed_value": turnover,
                "threshold": "24h reported volume / circulating market cap < 3%",
                "service_opportunity": "MARKET_ACTIVITY_CONTEXT_ONLY",
                "interpretation": "Reported turnover is modest relative to circulating market capitalisation.",
            })

    if market_cap is not None and market_cap >= 10_000_000 and liquidity_for_cap is not None:
        if liquidity_ratio < 0.005:
            signals.append({
                "code": "LOW_LIQUIDITY_RELATIVE_TO_MARKET_CAP",
                "severity": "HIGH",
                "observed_value": liquidity_ratio,
                "threshold": "reported liquidity / circulating market cap < 0.5%",
                "evidence_scope": liquidity_cap_scope,
                "service_opportunity": "DEX_LIQUIDITY_COVERAGE_REQUIRES_REVIEW",
                "interpretation": "Reported liquidity is small relative to circulating market capitalisation; verify source scope, pool coverage and executable depth.",
            })
        elif liquidity_ratio < 0.01:
            signals.append({
                "code": "LIMITED_LIQUIDITY_RELATIVE_TO_MARKET_CAP",
                "severity": "MEDIUM",
                "observed_value": liquidity_ratio,
                "threshold": "reported liquidity / circulating market cap < 1%",
                "evidence_scope": liquidity_cap_scope,
                "service_opportunity": "DEX_LIQUIDITY_COVERAGE_REQUIRES_REVIEW",
                "interpretation": "Reported pool liquidity is limited relative to circulating market capitalisation.",
            })


    if cex_mapping_verified and cex_spread_bps is not None and cex_depth is not None and (
        cex_spread_bps >= 100 or cex_depth < 25_000
    ):
        signals.append({
            "code": "CEX_WIDE_SPREAD_OR_THIN_DEPTH",
            "severity": "HIGH" if cex_spread_bps >= 300 or cex_depth < 5_000 else "MEDIUM",
            "observed_value": {"max_spread_bps": cex_spread_bps, "min_depth_within_1pct_usd": cex_depth},
            "threshold": "observed spot spread >= 100 bps or combined bid/ask notional within 1% < $25,000",
            "service_opportunity": "CEX_MARKET_MAKING_AND_LIQUIDITY",
            "interpretation": "One or more observed CEX spot books show a wide spread or thin displayed depth; verify persistence, venue importance and executable size before commercial conclusions.",
        })

    if pool_volume is not None and pool_liquidity is not None and pool_liquidity > 0 and pool_volume >= 5 * pool_liquidity:
        if liquidity_scope == "TOKEN_DEX_SEARCH_AGGREGATE":
            volume_liquidity_code = "HIGH_DEX_VOLUME_TO_LIQUIDITY"
            volume_liquidity_threshold = "reported token-level DEX volume / DEX liquidity >= 5x"
            volume_liquidity_interpretation = "Reported token-level DEX turnover is high relative to reported DEX liquidity. This is an activity ratio, not proof of weak executable depth; compare venue coverage, price impact and slippage before drawing a service-fit conclusion."
        elif liquidity_scope == "INDIVIDUAL_DEX_POOL":
            volume_liquidity_code = "HIGH_VOLUME_TO_POOL_LIQUIDITY"
            volume_liquidity_threshold = "reported 24h volume / reported individual-pool liquidity >= 5x"
            volume_liquidity_interpretation = "Reported daily turnover is high relative to the observed individual pool. This can occur in healthy markets; assess executable depth, price impact, slippage and concentration before drawing a service-fit conclusion."
        else:
            volume_liquidity_code = "HIGH_VOLUME_TO_POOL_LIQUIDITY"
            volume_liquidity_threshold = "reported provider volume / reported provider liquidity >= 5x; underlying scope unknown"
            volume_liquidity_interpretation = "Reported volume is high relative to reported liquidity, but provider scope is unknown. Treat as activity context only; assess slippage and executable depth using underlying venue data before drawing conclusions."
        signals.append({
            "code": volume_liquidity_code,
            "severity": "MEDIUM",
            "observed_value": pool_volume / pool_liquidity,
            "threshold": volume_liquidity_threshold,
            "evidence_scope": liquidity_scope,
            "service_opportunity": "LIQUIDITY_TURNOVER_CONTEXT_REQUIRES_REVIEW",
            "interpretation": volume_liquidity_interpretation,
        })

    # A single DEX pool with both material daily activity and a small
    # reported liquidity reserve is a conservative review prompt. The values
    # below are screening thresholds, not industry standards or proof of
    # executable depth; the exact pool and provider scope remain attached.
    if (
        liquidity_scope == "INDIVIDUAL_DEX_POOL"
        and pool_liquidity is not None
        and pool_volume is not None
        and 0 < pool_liquidity <= 100_000
        and pool_volume >= 100_000
        and pool_volume / pool_liquidity >= 5
    ):
        signals.append({
            "code": "ACTIVE_LOW_LIQUIDITY_DEX_POOL",
            "severity": "MEDIUM",
            "observed_value": {
                "pool_liquidity_usd": pool_liquidity,
                "volume_24h_usd": pool_volume,
                "volume_to_liquidity_ratio": pool_volume / pool_liquidity,
            },
            "threshold": (
                "individual DEX pool reported liquidity <= $100,000, "
                "24h volume >= $100,000, and volume/liquidity >= 5x"
            ),
            "evidence_scope": "INDIVIDUAL_DEX_POOL",
            "source_url": (
                metrics.get("dex_pool_source_url")
                if isinstance(metrics.get("dex_pool_source_url"), str)
                else (candidate.get("source_urls", [None])[0]
                      if isinstance(candidate.get("source_urls"), list)
                      and candidate.get("source_urls") else None)
            ),
            "pair_address": metrics.get("dex_pool_pair_address") or metrics.get("pair_address"),
            "dex_id": metrics.get("dex_pool_dex_id") or metrics.get("dex"),
            "service_opportunity": "DEX_LIQUIDITY_COVERAGE_REQUIRES_REVIEW",
            "interpretation": (
                "The exact observed DEX pool combines at most $100,000 in reported "
                "liquidity with at least $100,000 in 24-hour volume and turnover "
                "of at least 5x reported liquidity. This is a screening hypothesis "
                "for possible liquidity coverage or depth pressure, not proof of "
                "poor executable depth, persistent weakness, or issuer need. "
                "Verify pool importance, slippage, price impact, concentration, "
                "and persistence before making a commercial conclusion."
            ),
        })

    if market_cap is None and fdv is not None:
        cap_limitation = "Only FDV is available; no market-cap-relative gap is inferred."
    elif market_cap is None:
        cap_limitation = "Circulating market capitalisation is unavailable."
    else:
        cap_limitation = None

    timestamp = observed_at or datetime.now(timezone.utc).isoformat()
    ranking = score_market_gap_prospect(
        signals,
        {"market_cap_usd": market_cap, "fdv_usd": fdv, "volume_24h_usd": volume, "liquidity_usd": liquidity_for_cap},
        observed_at=timestamp,
        source_reliability=candidate.get("source_reliability"),
        public_contact_count=candidate.get("public_contact_count", 0),
    )
    return {
        "status": "MARKET_GAP_RESEARCH_CANDIDATE" if signals else "NO_REVIEWABLE_MARKET_GAP",
        "signals": signals,
        "metrics_used": {
            "market_cap_usd": market_cap,
            "fdv_usd": fdv,
            "volume_24h_usd": volume,
            "liquidity_usd": liquidity,
            "dex_pool_volume_24h_usd": dex_pool_volume,
            "dex_pool_liquidity_usd": dex_pool_liquidity,
            "dex_market_volume_24h_usd": dex_market_volume,
            "dex_market_liquidity_usd": dex_market_liquidity,
            "pool_volume_to_liquidity_ratio": (
                dex_pool_volume / dex_pool_liquidity
                if dex_pool_volume is not None and dex_pool_liquidity is not None and dex_pool_liquidity > 0
                else None
            ),
            "dex_market_volume_to_liquidity_ratio": (
                dex_market_volume / dex_market_liquidity
                if dex_market_volume is not None and dex_market_liquidity is not None and dex_market_liquidity > 0
                else None
            ),
            "liquidity_observation_scope": liquidity_scope,
            "liquidity_to_market_cap_scope": liquidity_cap_scope,
            "volume_to_market_cap_ratio": turnover,
            "liquidity_to_market_cap_ratio": liquidity_ratio,
            "cex_spread_bps_max": cex_spread_bps,
            "cex_depth_1pct_usd_min": cex_depth,
            "cex_asset_mapping_verified": cex_mapping_verified,
            "market_cap_source_field": cap_source,
        },
        "observed_at": timestamp,
        "automated_prospect_decision": {
            "status": "MARKET_GAP_RESEARCH_CANDIDATE" if signals else "NO_REVIEWABLE_MARKET_GAP",
            "human_review_required": bool(signals),
            "qualification_usable": False,
            "qualification_effect": "NONE",
            "outreach_sent": False,
            "matched_service_opportunities": sorted({item["service_opportunity"] for item in signals}),
            "qualification_basis": (
                "Triage thresholds were met. A human must verify persistence, venue importance, "
                "exact asset/pair mapping, executable depth, spreads, slippage, pool scope and "
                "company attribution before treating this as a service-fit opportunity."
                if signals else "No configured market-observation triage threshold was met."
            ),
            "priority_score": ranking["score"],
            "priority_band": ranking["priority_band"],
            "score_breakdown": ranking["score_breakdown"],
            "scoring_version": ranking["scoring_version"],
        },
        "review_status": "UNREVIEWED",
        "qualification_usable": False,
        "qualification_effect": "NONE",
        "limitations": [
            "DEX pair volume and liquidity are venue/pool observations, not necessarily project-wide market metrics.",
            "CoinMarketCap DEX token-search volume/liquidity is retained as DEX aggregate scope, not project-wide spot turnover.",
            "When several pools are available, the highest-liquidity individual pool is used; pool values are never summed across venues.",
            "Market cap, volume and liquidity definitions differ by provider and may be stale, manipulated or incomplete.",
            "Low turnover, low reported liquidity and high volume-to-liquidity ratios are triage flags, not proof of poor executable liquidity or service need.",
            "No market-cap ratio is calculated using FDV as a substitute for circulating market capitalisation.",
            "Verify token-to-project/company attribution from an official source before presenting a company-specific finding.",
            *([cap_limitation] if cap_limitation else []),
        ],
    }
