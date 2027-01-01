import pytest

from bd_master.research.priority_chain_dex import (
    PRIORITY_CHAIN_SLUGS, PriorityChainDexResearch,
)


EXPECTED = {
    "eip155:1": "ethereum",
    "solana": "solana",
    "eip155:56": "bsc",
    "eip155:8453": "base",
    "eip155:42161": "arbitrum",
    "eip155:137": "polygon",
    "tron": "tron",
    "eip155:43114": "avalanche",
    "ton": "ton",
    "sui": "sui",
    "aptos": "aptos",
    "eip155:10": "optimism",
    "hyperliquid": "hyperliquid",
}


class FakeDex:
    def __init__(self):
        self.calls = []

    def fetch_pairs(self, slug, token):
        self.calls.append((slug, token))
        return {"pairs": [], "pair_count": 0, "source_url": "https://api.dexscreener.com/test"}


def test_priority_scope_is_exactly_the_13_requested_networks():
    assert PRIORITY_CHAIN_SLUGS == EXPECTED


@pytest.mark.parametrize("network_id,slug", EXPECTED.items())
def test_priority_network_routes_to_explicit_provider_slug(network_id, slug):
    fake = FakeDex()
    result = PriorityChainDexResearch(fake).fetch_token_pairs(network_id, "asset-address-123456789012")
    assert fake.calls == [(slug, "asset-address-123456789012")]
    assert result["network_id"] == network_id
    assert result["coverage_status"] == "PARTIALLY_SUPPORTED"
    assert "automatic token discovery" in result["not_covered"]


def test_unknown_or_non_priority_network_never_falls_back_to_another_slug():
    with pytest.raises(ValueError, match="outside"):
        PriorityChainDexResearch(FakeDex()).fetch_token_pairs("bitcoin", "some-token-address")


def test_hyperliquid_dex_scope_separates_native_perpetual_adapter():
    fake = FakeDex()
    result = PriorityChainDexResearch(fake).fetch_token_pairs(
        "hyperliquid", "0x" + "a" * 40
    )
    assert any("native perpetual" in item for item in result["not_covered"])
    assert PriorityChainDexResearch(FakeDex()).fetch_hyperliquid_perpetual_observations.__doc__


def test_priority_discovery_uses_only_requested_networks_and_marks_signal_scope():
    class FakeDiscovery:
        def __init__(self):
            self.calls = []

        def discover(self, slugs, *, include_boosts=True):
            self.calls.append((slugs, include_boosts))
            return {"candidates": [], "candidate_count": 0}

    fake = FakeDiscovery()
    result = PriorityChainDexResearch(FakeDex(), fake).discover_candidates(
        ["eip155:1", "solana"], include_boosts=False
    )
    assert fake.calls == [(["ethereum", "solana"], False)]
    assert result["network_ids"] == ["eip155:1", "solana"]
    assert result["coverage_status"] == "PARTIALLY_SUPPORTED"


def test_priority_discovery_validates_all_networks_before_calling_provider():
    class FakeDiscovery:
        called = False

        def discover(self, *args, **kwargs):
            self.called = True
            return {}

    fake = FakeDiscovery()
    with pytest.raises(ValueError):
        PriorityChainDexResearch(FakeDex(), fake).discover_candidates(
            ["eip155:1", "bitcoin"]
        )
    assert fake.called is False


def test_priority_dex_results_normalize_to_provenance_rich_observations():
    class ObservationDex:
        def fetch_pairs(self, slug, token):
            return {
                "observed_at": "2026-12-29T12:00:00+00:00",
                "source_url": "https://api.dexscreener.com/token-pairs/v1/ethereum/" + token,
                "pairs": [{
                    "dex_id": "uniswap",
                    "pair_address": "0x" + "b" * 40,
                    "pair_url": "https://dexscreener.com/ethereum/pair",
                    "liquidity_usd": 120000.0,
                    "volume_24h_usd": 45000.0,
                    "buys_24h": 100,
                    "sells_24h": 80,
                    "price_usd": "1.25",
                }],
            }

    research = PriorityChainDexResearch(ObservationDex())
    rows = research.fetch_market_observations("eip155:1", "0x" + "a" * 40)
    assert {row.metric_name for row in rows} == {
        "dex_pool_liquidity_usd", "dex_volume_24h_usd",
        "dex_buys_24h", "dex_sells_24h", "dex_price_usd",
    }
    assert all(row.network_id == "eip155:1" for row in rows)
    assert all(row.provider_id == "dexscreener" for row in rows)
    assert all(row.verification_status == "UNVERIFIED" for row in rows)
    assert all(row.source_url.startswith("https://dexscreener.com/") for row in rows)
    volume = next(row for row in rows if row.metric_name == "dex_volume_24h_usd")
    assert volume.period_start == "2026-12-28T12:00:00+00:00"
    assert volume.value == 45000.0


def test_priority_dex_normalization_preserves_missing_metrics_as_absent():
    class PartialDex:
        def fetch_pairs(self, slug, token):
            return {
                "observed_at": "2026-12-29T12:00:00+00:00",
                "source_url": "https://api.dexscreener.com/test",
                "pairs": [{"dex_id": "raydium", "pair_address": "pool-1",
                           "liquidity_usd": None, "volume_24h_usd": 0,
                           "buys_24h": None, "sells_24h": None, "price_usd": None}],
            }

    rows = PriorityChainDexResearch(PartialDex()).fetch_market_observations(
        "solana", "So11111111111111111111111111111111111111112"
    )
    assert len(rows) == 1
    assert rows[0].metric_name == "dex_volume_24h_usd"
    assert rows[0].value == 0


def test_priority_research_routes_hyperliquid_perpetuals_to_native_adapter():
    class FakeHyperliquid:
        def __init__(self):
            self.coins = []

        def fetch_observations(self, coin):
            self.coins.append(coin)
            return ["native-perp-observation"]

    native = FakeHyperliquid()
    research = PriorityChainDexResearch(FakeDex(), hyperliquid_adapter=native)
    assert research.fetch_hyperliquid_perpetual_observations("BTC") == [
        "native-perp-observation"
    ]
    assert native.coins == ["BTC"]


def test_priority_research_routes_evm_contract_observations():
    class FakeEVM:
        def __init__(self):
            self.calls = []

        def fetch_token_observations(self, network_id, address):
            self.calls.append((network_id, address))
            return ["evm-contract-observation"]

    evm = FakeEVM()
    research = PriorityChainDexResearch(FakeDex(), evm_adapter=evm)
    address = "0x" + "a" * 40
    assert research.fetch_evm_token_observations("eip155:8453", address) == [
        "evm-contract-observation"
    ]
    assert evm.calls == [("eip155:8453", address)]


def test_priority_research_rejects_non_evm_chain_for_evm_contract_adapter():
    research = PriorityChainDexResearch(FakeDex())
    with pytest.raises(ValueError, match="EVM network"):
        research.fetch_evm_token_observations("solana", "0x" + "a" * 40)


def test_priority_research_routes_solana_to_native_rpc_adapter():
    class FakeSolana:
        def __init__(self):
            self.mints = []
        def fetch_token_observations(self, mint):
            self.mints.append(mint)
            return ["solana-native-observation"]

    native = FakeSolana()
    research = PriorityChainDexResearch(FakeDex(), solana_adapter=native)
    assert research.fetch_solana_token_observations("So11111111111111111111111111111111111111112") == [
        "solana-native-observation"
    ]
    assert native.mints == ["So11111111111111111111111111111111111111112"]


def test_priority_research_routes_sui_to_native_rpc_adapter():
    class FakeSui:
        def __init__(self):
            self.coin_types = []
        def fetch_coin_observations(self, coin_type):
            self.coin_types.append(coin_type)
            return ["sui-native-observation"]

    native = FakeSui()
    research = PriorityChainDexResearch(FakeDex(), sui_adapter=native)
    assert research.fetch_sui_coin_observations("0x2::sui::SUI") == [
        "sui-native-observation"
    ]
    assert native.coin_types == ["0x2::sui::SUI"]


def test_priority_research_routes_aptos_to_native_rest_adapter():
    class FakeAptos:
        def __init__(self):
            self.coin_types = []
        def fetch_coin_observations(self, coin_type):
            self.coin_types.append(coin_type)
            return ["aptos-native-observation"]

    native = FakeAptos()
    research = PriorityChainDexResearch(FakeDex(), aptos_adapter=native)
    assert research.fetch_aptos_coin_observations("0x1::aptos_coin::AptosCoin") == [
        "aptos-native-observation"
    ]
    assert native.coin_types == ["0x1::aptos_coin::AptosCoin"]


def test_priority_research_routes_ton_account_observations():
    class FakeTON:
        def __init__(self):
            self.addresses = []
        def fetch_account_observations(self, address):
            self.addresses.append(address)
            return ["ton-account-observation"]
    native = FakeTON()
    research = PriorityChainDexResearch(FakeDex(), ton_adapter=native)
    address = "0:" + "a" * 64
    assert research.fetch_ton_account_observations(address) == ["ton-account-observation"]
    assert native.addresses == [address]


def test_priority_research_routes_tron_account_observations():
    class FakeTRON:
        def __init__(self):
            self.addresses = []
        def fetch_account_observations(self, address):
            self.addresses.append(address)
            return ["tron-account-observation"]
    native = FakeTRON()
    research = PriorityChainDexResearch(FakeDex(), tron_adapter=native)
    address = "41" + "a" * 40
    assert research.fetch_tron_account_observations(address) == ["tron-account-observation"]
    assert native.addresses == [address]


def test_priority_research_exposes_kraken_as_independent_cex_source():
    class FakeKraken:
        def __init__(self):
            self.calls = []
        def fetch_snapshot(self, pair, depth=100):
            self.calls.append((pair, depth))
            return {"provider_id": "kraken-public-spot", "pair": pair}
    native = FakeKraken()
    research = PriorityChainDexResearch(FakeDex(), kraken_adapter=native)
    assert research.fetch_kraken_spot_snapshot("XBTUSD", depth=25) == {
        "provider_id": "kraken-public-spot", "pair": "XBTUSD",
    }
    assert native.calls == [("XBTUSD", 25)]


def test_priority_research_exposes_coinbase_as_second_cex_source():
    class FakeCoinbase:
        def __init__(self):
            self.products = []
        def fetch_snapshot(self, product_id):
            self.products.append(product_id)
            return {"provider_id": "coinbase-exchange-public", "product_id": product_id}
    native = FakeCoinbase()
    research = PriorityChainDexResearch(FakeDex(), coinbase_adapter=native)
    assert research.fetch_coinbase_spot_snapshot("ETH-USD") == {
        "provider_id": "coinbase-exchange-public", "product_id": "ETH-USD",
    }
    assert native.products == ["ETH-USD"]


def test_priority_research_routes_aptos_fungible_asset_observations():
    class FakeAptos:
        def __init__(self):
            self.addresses = []
        def fetch_fungible_asset_observations(self, address):
            self.addresses.append(address)
            return ["aptos-fa-observation"]
    native = FakeAptos()
    research = PriorityChainDexResearch(FakeDex(), aptos_adapter=native)
    address = "0xabc"
    assert research.fetch_aptos_fungible_asset_observations(address) == ["aptos-fa-observation"]
    assert native.addresses == [address]


def test_priority_research_persists_dex_observations_without_qualification_side_effects():
    class ObservationDex:
        def fetch_pairs(self, slug, token):
            return {
                "observed_at": "2026-12-30T03:00:00+00:00",
                "source_url": "https://api.dexscreener.com/token-pairs/v1/ethereum/" + token,
                "pairs": [{
                    "dex_id": "uniswap",
                    "pair_address": "0x" + "b" * 40,
                    "pair_url": "https://dexscreener.com/ethereum/pair",
                    "liquidity_usd": 120000.0,
                    "volume_24h_usd": 45000.0,
                    "buys_24h": 100,
                    "sells_24h": 80,
                    "price_usd": 1.25,
                }],
            }

    class EvidenceStore:
        def __init__(self):
            self.saved = None
        def save_market_observations(self, observations):
            self.saved = observations
            return list(range(101, 101 + len(observations)))

    store = EvidenceStore()
    research = PriorityChainDexResearch(ObservationDex())
    ids = research.persist_dex_market_observations(
        store, "eip155:1", "0x" + "a" * 40
    )
    assert len(ids) == 5
    assert ids == [101, 102, 103, 104, 105]
    assert len(store.saved) == 5
    assert all(row.verification_status == "UNVERIFIED" for row in store.saved)


def test_priority_research_does_not_persist_empty_dex_response_as_zero():
    class EmptyDex:
        def fetch_pairs(self, slug, token):
            return {
                "observed_at": "2026-12-30T03:00:00+00:00",
                "source_url": "https://api.dexscreener.com/token-pairs/v1/ethereum/" + token,
                "pairs": [],
            }

    class EvidenceStore:
        def save_market_observations(self, observations):
            raise AssertionError("empty results must not be persisted")

    research = PriorityChainDexResearch(EmptyDex())
    assert research.persist_dex_market_observations(
        EvidenceStore(), "eip155:1", "0x" + "a" * 40
    ) == []


def test_priority_research_requires_repository_persistence_contract():
    research = PriorityChainDexResearch(FakeDex())
    with pytest.raises(ValueError, match="repository"):
        research.persist_dex_market_observations(
            object(), "eip155:1", "0x" + "a" * 40
        )


def test_discovered_token_research_joins_exact_address_market_data_without_qualifying():
    class Discovery:
        def discover(self, slugs, *, include_boosts=True):
            assert slugs == ["ethereum"]
            return {
                "candidate_count": 1,
                "candidates": [{
                    "chain_id": "ethereum",
                    "token_address": "0x" + "a" * 40,
                    "links": [{"type": "website", "url": "https://project.example"}],
                    "qualification_status": "REVIEW_REQUIRED",
                }],
            }

    class Market:
        def __init__(self):
            self.calls = []
        def fetch_pairs(self, slug, address):
            self.calls.append((slug, address))
            return {
                "pair_count": 2,
                "pairs": [
                    {"dex_id": "uniswap", "liquidity_usd": 50000.0,
                     "volume_24h_usd": 12000.0},
                    {"dex_id": "sushiswap", "liquidity_usd": 20000.0,
                     "volume_24h_usd": 7000.0},
                ],
                "source_url": "https://api.dexscreener.com/token-pairs/v1/ethereum/token",
            }

    market = Market()
    research = PriorityChainDexResearch(adapter=market, discovery_adapter=Discovery())
    result = research.research_discovered_candidates(["eip155:1"], max_candidates=10)
    assert market.calls == [("ethereum", "0x" + "a" * 40)]
    item = result["candidates"][0]
    assert item["market_summary"]["observed_pair_count"] == 2
    assert item["market_summary"]["venue_count"] == 2
    assert item["market_summary"]["highest_reported_pool_liquidity_usd"] == 50000.0
    assert item["market_summary"]["highest_reported_pool_volume_24h_usd"] == 12000.0
    assert item["identity_research"]["status"] == "UNVERIFIED"
    assert item["commercial_qualification"]["status"] == "NOT_QUALIFIED"
    assert item["commercial_qualification"]["qualification_usable"] is False


def test_discovered_token_market_source_failure_is_unknown_not_zero():
    class Discovery:
        def discover(self, slugs, *, include_boosts=True):
            return {"candidate_count": 1, "candidates": [{
                "chain_id": "ethereum", "token_address": "0x" + "a" * 40,
            }]}
    class Market:
        def fetch_pairs(self, slug, address):
            raise RuntimeError("provider timeout")
    result = PriorityChainDexResearch(
        adapter=Market(), discovery_adapter=Discovery(),
    ).research_discovered_candidates(["eip155:1"])
    item = result["candidates"][0]
    assert item["market_summary"]["market_metrics_status"] == "UNAVAILABLE"
    assert item["market_summary"]["highest_reported_pool_liquidity_usd"] is None
    assert result["source_failures"][0]["error_type"] == "RuntimeError"


def test_discovered_token_research_caps_candidate_lookups():
    with pytest.raises(ValueError, match="between 1 and 50"):
        PriorityChainDexResearch().research_discovered_candidates(
            ["eip155:1"], max_candidates=51,
        )


def test_discovered_token_first_party_research_extracts_review_only_identity_and_people(monkeypatch):
    from bd_master.research import first_party, people_discovery
    from bd_master import new_company_research

    fetched = []
    def fake_inspect(official, page_url, purpose):
        fetched.append((official, page_url, purpose))
        return {
            "source_url": page_url,
            "page_title": "Example Protocol",
            "text": "Example Protocol builds a decentralised exchange.",
            "retrieved_at": "2026-12-30T07:00:00+00:00",
            "structured_data": [],
        }
    monkeypatch.setattr(first_party, "inspect_first_party_page", fake_inspect)
    monkeypatch.setattr(first_party, "fetch_discovered_research_pages", lambda *args, **kwargs: {
        "record_type": "FIRST_PARTY_RESEARCH_PAGE_BATCH",
        "candidate_pages_attempted": 0, "candidate_pages_fetched": 0,
        "pages": {}, "persisted": False, "qualification_effect": "NONE",
    })
    monkeypatch.setattr(
        new_company_research, "extract_organization_identity_candidates",
        lambda page, domain: [{
            "company_name": "Example Protocol Ltd",
            "official_website": "https://example.org",
            "source_url": page["source_url"],
            "review_status": "UNREVIEWED",
            "qualification_usable": False,
        }],
    )
    monkeypatch.setattr(
        people_discovery, "extract_public_people_candidates",
        lambda **kwargs: {"candidates": [{
            "full_name": "Jane Doe", "role": "Founder",
            "review_status": "UNREVIEWED", "qualification_effect": "NONE",
        }]},
    )
    result = PriorityChainDexResearch._research_candidate_first_party({
        "name": "Example", "links": [
            {"type": "website", "url": "https://example.org"},
            {"type": "twitter", "url": "https://social.example/example"},
        ],
    })
    assert fetched == [("https://example.org/", "https://example.org/", "company")]
    assert result["identity_research"]["project_name"] == "Example Protocol Ltd"
    assert result["identity_research"]["status"] == "IDENTITY_CANDIDATE_FOUND"
    assert result["identity_research"]["token_issuer_ownership"] == "UNVERIFIED"
    assert result["identity_research"]["qualification_usable"] is False
    assert result["first_party_research"]["decision_maker_candidates"][0]["role"] == "Founder"
    assert result["first_party_research"]["qualification_effect"] == "NONE"


def test_discovered_token_first_party_research_skips_unsafe_or_malformed_websites():
    result = PriorityChainDexResearch._research_candidate_first_party({
        "links": [
            {"type": "website", "url": "http://example.org"},
            {"type": "website", "url": "https://user:pass@example.org"},
            {"type": "website", "url": "https://example.org:bad"},
            {"type": "website", "url": "javascript:alert(1)"},
        ],
    })
    assert result["identity_research"]["status"] == "UNVERIFIED"
    assert result["first_party_research"]["status"] == "UNAVAILABLE"
    assert result["first_party_research"]["pages_attempted"] == 0


def test_discovered_token_first_party_fetch_failure_remains_unverified(monkeypatch):
    from bd_master.research import first_party
    def fail(*args, **kwargs):
        raise ValueError("blocked or unavailable")
    monkeypatch.setattr(first_party, "inspect_first_party_page", fail)
    result = PriorityChainDexResearch._research_candidate_first_party({
        "links": [{"type": "website", "url": "https://example.org"}],
    })
    assert result["identity_research"]["status"] == "UNVERIFIED"
    assert result["first_party_research"]["status"] == "FETCH_FAILED"
    assert result["first_party_research"]["failures"][0]["error_type"] == "ValueError"


def test_discovered_token_research_fetches_bounded_same_site_commercial_and_team_pages(monkeypatch):
    from bd_master.research import first_party, people_discovery
    from bd_master import new_company_research

    calls = []
    def fake_inspect(official, page_url, purpose):
        calls.append((official, page_url, purpose))
        return {
            "source_url": page_url,
            "page_title": purpose.title(),
            "text": f"Public {purpose} information.",
            "retrieved_at": "2026-12-30T07:00:00+00:00",
            "structured_data": [],
        }
    def fake_batch(website, **kwargs):
        assert website == "https://example.org/"
        assert kwargs["include_categories"] == [
            "issuer_asset_registry", "decision_makers",
            "market_activity", "payment_infrastructure",
        ]
        assert kwargs["category_limits"] == {"decision_makers": 2}
        return {
            "candidate_pages_attempted": 4,
            "candidate_pages_fetched": 4,
            "pages": {
                "issuer_asset_registry": [{
                    "status": "FETCHED_UNREVIEWED",
                    "observation": fake_inspect(website, "https://example.org/token", "issuer_asset_registry"),
                }],
                "decision_makers": [{
                    "status": "FETCHED_UNREVIEWED",
                    "observation": fake_inspect(website, "https://example.org/team", "decision_makers"),
                }],
                "market_activity": [{
                    "status": "FETCHED_UNREVIEWED",
                    "observation": fake_inspect(website, "https://example.org/markets", "market_activity"),
                }],
                "payment_infrastructure": [{
                    "status": "FETCHED_UNREVIEWED",
                    "observation": fake_inspect(website, "https://example.org/payments", "payment_infrastructure"),
                }],
            },
            "persisted": False, "qualification_effect": "NONE",
        }
    monkeypatch.setattr(first_party, "inspect_first_party_page", fake_inspect)
    monkeypatch.setattr(first_party, "fetch_discovered_research_pages", fake_batch)
    monkeypatch.setattr(
        new_company_research, "extract_organization_identity_candidates",
        lambda page, domain: [{
            "company_name": "Example Ltd", "official_website": "https://example.org",
        }],
    )
    monkeypatch.setattr(
        people_discovery, "extract_public_people_candidates",
        lambda **kwargs: {"candidates": [{
            "full_name": "Jane Doe", "role": "Founder",
            "source_url": kwargs["page"]["source_url"],
            "review_status": "UNREVIEWED",
        }]},
    )
    result = PriorityChainDexResearch._research_candidate_first_party({
        "name": "Example",
        "links": [{"type": "website", "url": "https://example.org"}],
    })
    research = result["first_party_research"]
    assert research["same_site_page_research"]["candidate_pages_fetched"] == 4
    assert research["research_page_count"] == 5  # homepage plus four linked pages
    assert {item["page_category"] for item in research["observations"] if item.get("page_category")} == {
        "issuer_asset_registry", "decision_makers", "market_activity", "payment_infrastructure",
    }
    assert research["decision_maker_candidate_count"] == 2
    assert {person["source_url"] for person in research["decision_maker_candidates"]} == {
        "https://example.org/", "https://example.org/team",
    }
    assert research["service_aligned_public_contacts"]["hft"]
    assert research["service_aligned_public_contacts"]["market_making"]
    assert research["service_aligned_public_contacts"]["cex_dex_liquidity_management"]
    assert research["service_aligned_public_contacts"]["crypto_payment_infrastructure"]
    assert all(
        item["decision_authority_established"] is False
        for group in research["service_aligned_public_contacts"].values()
        for item in group
    )
    assert research["qualification_effect"] == "NONE"
    assert research["persisted"] is False


def test_discovered_token_research_extracts_market_expansion_activity_for_review_only(monkeypatch):
    from bd_master.research import first_party, people_discovery
    from bd_master import new_company_research

    def page(url, title, body):
        return {
            "source_url": url, "page_title": title, "text": body,
            "retrieved_at": "2026-12-30T07:00:00+00:00",
            "structured_data": [],
        }
    monkeypatch.setattr(
        first_party, "inspect_first_party_page",
        lambda *args: page(
            "https://example.org/", "Example Protocol",
            "Example Protocol launched its token and is expanding to additional CEX and DEX trading venues.",
        ),
    )
    monkeypatch.setattr(
        first_party, "fetch_discovered_research_pages",
        lambda *args, **kwargs: {
            "candidate_pages_attempted": 1, "candidate_pages_fetched": 1,
            "pages": {"market_activity": [{
                "observation": page(
                    "https://example.org/markets", "Markets",
                    "Example Protocol is expanding trading pairs while operating its token markets.",
                )
            }]},
            "qualification_effect": "NONE",
        },
    )
    monkeypatch.setattr(
        new_company_research, "extract_organization_identity_candidates",
        lambda page, domain: [{
            "company_name": "Example Protocol",
            "official_website": "https://example.org",
        }],
    )
    monkeypatch.setattr(
        people_discovery, "extract_public_people_candidates",
        lambda **kwargs: {"candidates": []},
    )
    result = PriorityChainDexResearch._research_candidate_first_party({
        "name": "Example Protocol",
        "links": [{"type": "website", "url": "https://example.org"}],
    })
    reviews = result["first_party_research"]["commercial_claim_reviews"]
    assert reviews
    assert all(item["review_status"] == "UNREVIEWED_FIRST_PARTY_DISCLOSURE" for item in reviews)
    assert all(item["independent_corroboration"] is False for item in reviews)
    assert all(item["qualification_effect"] == "NONE" for item in reviews)
    assert any(
        claim["claim"] == "market_expansion_activity"
        for item in reviews if item["pipeline"] == "market_making_hft"
        for claim in item["claims"]
    )


def test_service_contact_routing_distinguishes_hft_and_market_making_roles():
    from bd_master.qualification.service_matching import rank_service_contacts

    contacts = [
        {"full_name": "Quant Lead", "role": "Head of Quantitative Research", "source_url": "https://issuer.example/team"},
        {"full_name": "Liquidity Lead", "role": "Head of Liquidity", "source_url": "https://issuer.example/team"},
        {"full_name": "Founder", "role": "Co-Founder", "source_url": "https://issuer.example/team"},
    ]
    hft = rank_service_contacts("hft-market-making", contacts, opportunity_type="hft")
    market_making = rank_service_contacts(
        "hft-market-making", contacts, opportunity_type="market_making",
    )
    hft_high = {item["full_name"] for item in hft if item["service_role_alignment"] == "HIGH"}
    mm_high = {item["full_name"] for item in market_making if item["service_role_alignment"] == "HIGH"}
    assert hft_high == {"Quant Lead", "Founder"}
    assert mm_high == {"Liquidity Lead", "Founder"}
    cex_dex = rank_service_contacts(
        "hft-market-making", contacts,
        opportunity_type="cex_dex_liquidity_management",
    )
    cex_dex_high = {
        item["full_name"] for item in cex_dex
        if item["service_role_alignment"] == "HIGH"
    }
    assert cex_dex_high == {"Liquidity Lead", "Founder"}
    assert all(
        item["decision_authority_established"] is False
        for item in hft + market_making + cex_dex
    )


def test_discovered_token_research_attaches_external_rss_matches_as_non_qualifying(monkeypatch):
    from types import SimpleNamespace
    from bd_master.models import Pipeline
    from bd_master.discovery import config, rss

    class Discovery:
        def discover(self, slugs, *, include_boosts=True):
            return {"candidate_count": 1, "candidates": [{
                "name": "Example Protocol",
                "chain_id": "ethereum",
                "token_address": "0x" + "a" * 40,
                "links": [{"type": "website", "url": "https://example.org"}],
            }]}

    class Market:
        def fetch_pairs(self, slug, address):
            return {"pairs": [], "pair_count": 0}

    signal = SimpleNamespace(
        pipeline=Pipeline.MARKET_MAKING_HFT,
        signal_id="rss-signal-1",
        source_name="Independent News",
        publisher="Independent News",
        article_url="https://news.example.net/example-protocol-liquidity",
        title="Example Protocol expands liquidity programme",
        summary="Example Protocol is working with a liquidity provider for its token market.",
        published_at="2026-12-29T12:00:00+00:00",
        observed_at=__import__("datetime").datetime.fromisoformat("2026-12-30T07:00:00+00:00"),
    )
    monkeypatch.setattr(config, "load_feeds", lambda path: (type("EnabledFeed", (), {"enabled": True})(),))
    class FakeRSS:
        def __init__(self, feeds, **kwargs):
            assert len(feeds) == 1
        def discover(self):
            return [signal]
    monkeypatch.setattr(rss, "RSSDiscoveryAdapter", FakeRSS)
    monkeypatch.setattr(
        PriorityChainDexResearch, "_research_candidate_first_party",
        staticmethod(lambda candidate: {
            "identity_research": {
                "official_website": "https://example.org",
                "project_name": "Example Protocol",
            },
            "first_party_research": {"status": "FETCHED_UNREVIEWED"},
        }),
    )

    result = PriorityChainDexResearch(
        adapter=Market(), discovery_adapter=Discovery(),
    ).research_discovered_candidates(["eip155:1"])
    item = result["candidates"][0]
    external = item["external_corroboration"]
    assert external["candidate_count"] == 1
    assert external["candidates"][0]["status"] == "INDEPENDENT_SUPPORT_CANDIDATE"
    assert external["candidates"][0]["review_status"] == "UNREVIEWED"
    assert external["candidates"][0]["qualification_usable"] is False
    assert external["candidates"][0]["qualification_effect"] == "NONE"
    assert item["commercial_qualification"]["status"] == "NOT_QUALIFIED"


def test_gecko_pool_candidates_merge_with_dex_profiles_by_exact_chain_asset_and_keep_pool_provenance(monkeypatch):
    from bd_master.discovery import config

    dex_address = "0x" + "a" * 40
    gecko_only_address = "0x" + "b" * 40

    class Discovery:
        def discover(self, slugs, *, include_boosts=True):
            assert slugs == ["ethereum"]
            return {"candidate_count": 1, "candidates": [{
                "chain_id": "ethereum",
                "token_address": dex_address,
                "links": [],
                "qualification_status": "REVIEW_REQUIRED",
            }]}

    class Market:
        def __init__(self):
            self.calls = []
        def fetch_pairs(self, slug, address):
            self.calls.append((slug, address))
            return {"pair_count": 0, "pairs": [], "source_url": "https://api.dexscreener.com/test"}

    market = Market()
    research = PriorityChainDexResearch(adapter=market, discovery_adapter=Discovery())
    monkeypatch.setattr(config, "load_feeds", lambda path: ())
    monkeypatch.setattr(
        PriorityChainDexResearch, "_research_candidate_first_party",
        staticmethod(lambda candidate: {
            "identity_research": {"official_website": None, "project_name": None, "status": "UNVERIFIED"},
            "first_party_research": {"status": "UNAVAILABLE"},
        }),
    )
    def fake_gecko(network_ids, **kwargs):
        assert network_ids == ["eip155:1"]
        return {
            "candidate_count": 2, "source_requests": 2,
            "sources": [{"network_id": "eip155:1", "kind": "new_pools", "url": "https://api.geckoterminal.com/api/v2/networks/eth/new_pools?page=1", "retrieved_at": "2026-12-30T10:00:00+00:00"}],
            "warning": "test warning",
            "candidates": [
                {"network_id": "eip155:1", "base_token_address": dex_address,
                 "pool_address": "0xpool1", "pool_name": "TOKEN/USDC",
                 "pool_created_at": "2026-12-30T09:00:00Z", "reserve_in_usd": "25000",
                 "volume_usd_24h": "10000", "discovery_signals": ["new_pools"],
                 "signal_sources": [{"url": "https://api.geckoterminal.com/api/v2/networks/eth/new_pools?page=1"}]},
                {"network_id": "eip155:1", "base_token_address": gecko_only_address,
                 "pool_address": "0xpool2", "pool_name": "NEW/USDC",
                 "pool_created_at": "2026-12-30T09:30:00Z", "reserve_in_usd": "12000",
                 "volume_usd_24h": "3000", "discovery_signals": ["new_pools"],
                 "signal_sources": [{"url": "https://api.geckoterminal.com/api/v2/networks/eth/new_pools?page=1"}]},
            ],
        }
    research.discover_geckoterminal_pools = fake_gecko

    result = research.research_discovered_candidates(
        ["eip155:1"], include_geckoterminal=True, max_candidates=10,
    )

    assert result["discovery_candidate_count"] == 2
    assert result["geckoterminal_research"]["new_token_candidates_added"] == 1
    assert result["geckoterminal_research"]["qualification_effect"] == "NONE"
    assert market.calls == [("ethereum", dex_address), ("ethereum", gecko_only_address)]
    by_address = {item["candidate"]["token_address"]: item for item in result["candidates"]}
    assert by_address[dex_address]["discovery_provenance"]["providers"] == ["dexscreener", "geckoterminal"]
    assert by_address[dex_address]["discovery_provenance"]["geckoterminal_pool_observations"][0]["pool_address"] == "0xpool1"
    assert by_address[gecko_only_address]["discovery_provenance"]["providers"] == ["geckoterminal"]
    assert all(item["commercial_qualification"]["status"] == "NOT_QUALIFIED" for item in result["candidates"])


def test_gecko_pool_merge_does_not_treat_quote_token_as_a_discovered_project():
    candidates, added = PriorityChainDexResearch._merge_gecko_pool_candidates([], {
        "candidates": [{
            "network_id": "eip155:1", "base_token_address": None,
            "quote_token_address": "0x" + "c" * 40,
            "pool_address": "0xpool",
        }],
    })
    assert candidates == []
    assert added == 0


def test_gecko_discovery_network_limit_is_validated_before_fetch(monkeypatch):
    research = PriorityChainDexResearch(
        adapter=FakeDex(),
        discovery_adapter=type("Discovery", (), {
            "discover": lambda self, slugs, include_boosts=True: {"candidates": []}
        })(),
    )
    called = []
    research.discover_geckoterminal_pools = lambda *args, **kwargs: called.append(args) or {}
    with pytest.raises(ValueError, match="between 1 and 3"):
        research.research_discovered_candidates(
            ["eip155:1"], include_geckoterminal=True, gecko_max_networks=4,
        )
    assert called == []


def test_market_batch_uses_bounded_parallel_workers_and_preserves_candidate_order():
    import threading
    import time

    class ConcurrentFakeDex:
        def __init__(self):
            self.lock = threading.Lock()
            self.active = 0
            self.peak = 0
            self.calls = []

        def fetch_pairs(self, slug, token):
            with self.lock:
                self.active += 1
                self.peak = max(self.peak, self.active)
                self.calls.append(token)
            time.sleep(0.02)
            with self.lock:
                self.active -= 1
            return {"pairs": [{"token": token}], "pair_count": 1}

    fake = ConcurrentFakeDex()
    candidates = [
        {"chain_id": "ethereum", "token_address": f"token-{i}"}
        for i in range(8)
    ]
    results = PriorityChainDexResearch._fetch_candidate_market_batch(fake, candidates)
    assert list(results) == list(range(8))
    assert 2 <= fake.peak <= 3
    assert [results[i][0]["pairs"][0]["token"] for i in range(8)] == [
        f"token-{i}" for i in range(8)
    ]
    assert all(results[i][1] is None for i in range(8))


def test_market_batch_keeps_provider_failures_as_unavailable_per_candidate():
    class PartiallyFailingDex:
        def fetch_pairs(self, slug, token):
            if token == "bad-token":
                raise TimeoutError("provider timeout")
            return {"pairs": [], "pair_count": 0}

    candidates = [
        {"chain_id": "ethereum", "token_address": "good-token"},
        {"chain_id": "ethereum", "token_address": "bad-token"},
        {"chain_id": "ethereum", "token_address": "good-token-2"},
    ]
    results = PriorityChainDexResearch._fetch_candidate_market_batch(
        PartiallyFailingDex(), candidates,
    )
    assert results[0][1] is None
    assert results[1][0]["source_failure"] == "TimeoutError"
    assert results[1][0]["pair_count"] is None
    assert results[1][1] == {
        "chain_id": "ethereum", "token_address": "bad-token",
        "error_type": "TimeoutError",
    }
    assert results[2][1] is None


@pytest.mark.parametrize("workers", [0, 5, True, "3"])
def test_market_batch_rejects_unsafe_worker_limits(workers):
    with pytest.raises(ValueError, match="max_workers"):
        PriorityChainDexResearch._fetch_candidate_market_batch(
            FakeDex(), [], max_workers=workers,
        )


def test_candidate_market_research_uses_exact_address_and_highest_liquidity_pool_only():
    class MultiPoolDex:
        def __init__(self):
            self.calls = []

        def fetch_pairs(self, slug, token):
            self.calls.append((slug, token))
            return {
                "observed_at": "2026-12-31T01:00:00+00:00",
                "source_url": "https://api.dexscreener.com/token-pairs/v1/" + slug + "/" + token,
                "pairs": [
                    {
                        "dex_id": "uniswap",
                        "pair_address": "0x" + "b" * 40,
                        "pair_url": "https://dexscreener.com/ethereum/pool-a",
                        "liquidity_usd": 100_000.0,
                        "volume_24h_usd": 900_000.0,
                    },
                    {
                        "dex_id": "sushiswap",
                        "pair_address": "0x" + "c" * 40,
                        "pair_url": "https://dexscreener.com/ethereum/pool-b",
                        "liquidity_usd": 40_000.0,
                        "volume_24h_usd": 400_000.0,
                    },
                ],
            }

    adapter = MultiPoolDex()
    token = {"chain_id": "ethereum", "token_address": "0x" + "a" * 40}
    unsupported = {"chain_id": "bitcoin", "token_address": "btc"}
    result = PriorityChainDexResearch(adapter).research_candidate_market_data(
        [token, unsupported], max_candidates=5,
    )

    assert adapter.calls == [("ethereum", token["token_address"])]
    assert result["supported_candidate_count"] == 1
    assert result["skipped_outside_priority_scope"] == 1
    assert result["researched_candidate_count"] == 1
    row = result["candidates"][0]
    assert row["status"] == "OBSERVED"
    assert row["pair_count"] == 2
    assert row["primary_pair"]["dex_id"] == "uniswap"
    assert row["primary_pair"]["liquidity_usd"] == 100_000.0
    assert row["aggregation_policy"].startswith("Highest-liquidity individual pool")
    assert result["qualification_effect"] == "NONE"


def test_candidate_market_research_preserves_empty_and_failed_pool_results():
    class EmptyDex:
        def fetch_pairs(self, slug, token):
            return {
                "observed_at": "2026-12-31T01:00:00+00:00",
                "source_url": "https://api.dexscreener.com/empty",
                "pairs": [],
            }

    token = {"chain_id": "solana", "token_address": "So11111111111111111111111111111111111111112"}
    result = PriorityChainDexResearch(EmptyDex()).research_candidate_market_data([token])
    assert result["candidates"][0]["status"] == "NO_MATCHING_PAIRS_RETURNED"
    assert result["candidates"][0]["primary_pair"] is None
    assert result["source_failures"] == []


def test_candidate_market_research_normalizes_canonical_network_id_to_provider_slug():
    class CanonicalDex:
        def __init__(self):
            self.calls = []

        def fetch_pairs(self, slug, token):
            self.calls.append((slug, token))
            return {
                "observed_at": "2026-12-31T02:00:00+00:00",
                "source_url": "https://api.dexscreener.com/canonical",
                "pairs": [{
                    "dex_id": "uniswap",
                    "pair_address": "0x" + "b" * 40,
                    "pair_url": "https://dexscreener.com/ethereum/pool",
                    "liquidity_usd": 50_000.0,
                    "volume_24h_usd": 300_000.0,
                }],
            }

    adapter = CanonicalDex()
    token = {"chain_id": "eip155:1", "token_address": "0x" + "a" * 40}
    result = PriorityChainDexResearch(adapter).research_candidate_market_data([token])
    assert adapter.calls == [("ethereum", token["token_address"])]
    assert result["candidates"][0]["chain_id"] == "eip155:1"
    assert result["candidates"][0]["provider_chain_slug"] == "ethereum"


def test_candidate_market_research_keeps_provider_failure_explicit_without_zero_metrics():
    class FailingDex:
        def fetch_pairs(self, slug, token):
            raise TimeoutError("provider timed out")

    token = {"chain_id": "ethereum", "token_address": "0x" + "a" * 40}
    result = PriorityChainDexResearch(FailingDex()).research_candidate_market_data([token])
    row = result["candidates"][0]
    assert row["status"] == "UNAVAILABLE"
    assert row["primary_pair"] is None
    assert row["source_failure"]["error_type"] == "TimeoutError"
    assert result["source_failures"][0]["chain_id"] == "ethereum"


def test_candidate_market_research_round_robins_networks_under_lookup_cap():
    class EmptyDex:
        def fetch_pairs(self, slug, token):
            return {
                "observed_at": "2026-12-31T03:00:00+00:00",
                "source_url": "https://api.dexscreener.com/" + slug,
                "pairs": [],
            }

    candidates = [
        {"chain_id": "solana", "token_address": "So11111111111111111111111111111111111111112"},
        {"chain_id": "solana", "token_address": "So11111111111111111111111111111111111111113"},
        {"chain_id": "solana", "token_address": "So11111111111111111111111111111111111111114"},
        {"chain_id": "ethereum", "token_address": "0x" + "a" * 40},
        {"chain_id": "bsc", "token_address": "0x" + "b" * 40},
    ]
    result = PriorityChainDexResearch(EmptyDex()).research_candidate_market_data(
        candidates, max_candidates=3,
    )
    assert result["researched_candidate_count"] == 3
    assert result["truncated"] is True
    assert {row["chain_id"] for row in result["candidates"]} == {
        "solana", "ethereum", "bsc",
    }
    assert result["selection_policy"].startswith("Round-robin")


def test_candidate_market_research_preserves_project_links_from_all_exact_token_pools():
    class MetadataDex:
        def fetch_pairs(self, slug, token):
            return {
                "observed_at": "2027-01-01T00:00:00+00:00",
                "source_url": "https://api.dexscreener.com/token-pairs/v1/" + slug + "/" + token,
                "pairs": [
                    {"liquidity_usd": 10_000, "project_links": [
                        {"type": "web", "url": "https://project.example"},
                        {"type": "telegram", "handle": "projectchat"},
                    ]},
                    {"liquidity_usd": 5_000, "project_links": [
                        {"type": "x", "handle": "projectx"},
                        {"type": "web", "url": "https://project.example"},
                    ]},
                ],
            }

    token = {"chain_id": "ethereum", "token_address": "0x" + "a" * 40}
    result = PriorityChainDexResearch(MetadataDex()).research_candidate_market_data([token])
    assert result["candidates"][0]["project_links"] == [
        {"type": "web", "url": "https://project.example"},
        {"type": "telegram", "handle": "projectchat"},
        {"type": "x", "handle": "projectx"},
    ]
