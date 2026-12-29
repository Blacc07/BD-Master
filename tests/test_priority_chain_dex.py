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


def test_hyperliquid_scope_explicitly_excludes_perpetual_market_metrics():
    fake = FakeDex()
    result = PriorityChainDexResearch(fake).fetch_token_pairs(
        "hyperliquid", "0x" + "a" * 40
    )
    assert any("perpetual order book" in item for item in result["not_covered"])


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
