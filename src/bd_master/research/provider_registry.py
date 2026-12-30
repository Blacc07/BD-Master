"""Conservative seed metadata for public research providers.

Seeded availability is not a legal/commercial-use approval. Review-required
providers remain explicitly marked until an operator records a terms review.
"""
from __future__ import annotations

from datetime import datetime, timezone


def seed_public_provider_registry(connection, *, updated_at: str | None = None) -> int:
    """Idempotently register the DEX Screener endpoint without approving use."""
    timestamp = updated_at or datetime.now(timezone.utc).isoformat()
    if not isinstance(timestamp, str) or not timestamp.strip():
        raise ValueError("updated_at is required")
    connection.execute(
        """INSERT OR IGNORE INTO data_providers(
           provider_id,provider_name,provider_category,access_model,
           commercial_use_status,terms_url,attribution_required,reviewed_at,notes
           ) VALUES(?,?,?,?,?,?,?,?,?)""",
        (
            "dexscreener", "DEX Screener", "DEX", "PUBLIC_NO_KEY",
            "REVIEW_REQUIRED", None, None, None,
            "Public endpoint used for exact-token DEX pair research. Commercial-use "
            "terms, attribution, retention and rate limits have not been approved; "
            "do not treat this seed as permission for commercial reliance.",
        ),
    )
    connection.execute(
        """INSERT OR IGNORE INTO provider_endpoints(
           endpoint_id,provider_id,network_id,endpoint_name,endpoint_url,
           data_category,access_requirement,documented_rate_limit,
           endpoint_status,last_checked_at,notes
           ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
        (
            "dexscreener.token-pairs.v1", "dexscreener", None,
            "Exact token pair lookup",
            "https://api.dexscreener.com/token-pairs/v1/{chainId}/{tokenAddress}",
            "DEX", "Public HTTPS endpoint; no API key used by adapter",
            None, "REVIEW_REQUIRED", None,
            "Endpoint shape is implemented and tested with fixtures; live availability, "
            "published rate limit and commercial-use terms require separate review.",
        ),
    )
    connection.execute(
        """INSERT OR IGNORE INTO data_providers(
           provider_id,provider_name,provider_category,access_model,
           commercial_use_status,terms_url,attribution_required,reviewed_at,notes
           ) VALUES(?,?,?,?,?,?,?,?,?)""",
        (
            "geckoterminal", "GeckoTerminal Public API", "DEX", "PUBLIC_NO_KEY",
            "REVIEW_REQUIRED", "https://api.geckoterminal.com/docs/index.html",
            None, None,
            "Public beta new/trending pool discovery and market data. Approximate public "
            "rate limit is 10 calls/minute. Commercial-use, attribution, retention and "
            "production reliance require a separate terms review.",
        ),
    )
    connection.execute(
        """INSERT OR IGNORE INTO provider_endpoints(
           endpoint_id,provider_id,network_id,endpoint_name,endpoint_url,
           data_category,access_requirement,documented_rate_limit,
           endpoint_status,last_checked_at,notes
           ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
        (
            "geckoterminal.new-pools.v2", "geckoterminal", None,
            "New and trending pools",
            "https://api.geckoterminal.com/api/v2/networks/{network}/new_pools",
            "DEX", "Public HTTPS API; no API key used by adapter",
            "Approximately 10 calls/minute", "REVIEW_REQUIRED", None,
            "Beta endpoint. New-pool and trending-pool discovery is non-exhaustive; "
            "commercial-use approval remains outstanding.",
        ),
    )
    cex_sources = [
        ("coinbase-exchange-public", "Coinbase Exchange Public API", "https://docs.cdp.coinbase.com/exchange/docs/welcome", "Coinbase product ticker and level-1 book", "https://api.exchange.coinbase.com/products/{product_id}/stats"),
        ("kraken-public-spot", "Kraken Public Spot API", "https://docs.kraken.com/api/docs/rest-api/get-ticker-information", "Kraken ticker and order book", "https://api.kraken.com/0/public/Ticker?pair={pair}"),
        ("binance-public-spot", "Binance Public Spot API", "https://developers.binance.com/docs/binance-spot-api-docs/rest-api", "Binance ticker and order book", "https://data-api.binance.vision/api/v3/ticker/24hr?symbol={symbol}"),
    ]
    for provider_id, name, docs_url, endpoint_name, endpoint_url in cex_sources:
        connection.execute(
            """INSERT OR IGNORE INTO data_providers(
               provider_id,provider_name,provider_category,access_model,
               commercial_use_status,terms_url,attribution_required,reviewed_at,notes
               ) VALUES(?,?,?,?,?,?,?,?,?)""",
            (provider_id, name, "CEX", "PUBLIC_NO_KEY", "REVIEW_REQUIRED",
             None, None, None,
             "API documentation: " + docs_url + ". Public read-only market-data adapter; "
             "commercial-use, attribution, retention and applicable rate-limit review "
             "remains outstanding; documentation is not a terms approval."),
        )
        connection.execute(
            """INSERT OR IGNORE INTO provider_endpoints(
               endpoint_id,provider_id,network_id,endpoint_name,endpoint_url,
               data_category,access_requirement,documented_rate_limit,
               endpoint_status,last_checked_at,notes
               ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (provider_id + ".market-snapshot.v1", provider_id, None,
             endpoint_name, endpoint_url, "CEX",
             "Public HTTPS endpoint; no API key used by adapter", None,
             "REVIEW_REQUIRED", None,
             "Endpoint implementation exists; live availability and commercial terms "
             "must be reviewed before production dependency."),
        )
    return 5
