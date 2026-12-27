from datetime import datetime, timezone

import pytest

from bd_master.database.repository import SQLiteRepository
from bd_master.models import Company
from bd_master.research.hft_market_snapshot import collect_attributed_hft_snapshot


class FakeMarketAdapter:
    def __init__(self):
        self.calls = []

    def fetch_snapshot(self, symbol):
        self.calls.append(symbol)
        return {
            "symbol": symbol,
            "observed_at": "2026-12-23T12:00:00+00:00",
            "ticker_24h": {"quote_volume": 1000000, "trade_count": 1234},
            "order_book": {"spread_bps": 12.5, "bid_depth_quote_notional": 50000},
            "qualification_warning": "Exchange-level data is not proof of company activity.",
        }


def _company_with_evidence(tmp_path, *, claim="company_exchange_symbol_attribution",
                           source_url="https://example.com/markets",
                           excerpt="Our Binance spot trading symbol is ABCUSDT.",
                           observed_at="2026-12-20T10:00:00+00:00"):
    repo = SQLiteRepository(tmp_path / "market-observation.sqlite3")
    company = Company("Example Market Maker", "https://example.com")
    repo.save_company(company, actor="reviewer")
    # Seed persisted source evidence directly: this test exercises the
    # read-only market snapshot attribution path, not reviewer authorization.
    with repo._connect() as connection:
        connection.execute(
            """INSERT INTO evidence(
                   company_id,pipeline,source_name,source_url,claim,excerpt,
                   observed_at,confidence
               ) VALUES(?,?,?,?,?,?,?,?)""",
            (company.company_id, "market_making_hft", "Official markets page",
             source_url, claim, excerpt, observed_at, 0.95),
        )
    return repo, company


def test_exact_symbol_requires_fresh_official_domain_attribution(tmp_path):
    repo, company = _company_with_evidence(tmp_path)
    adapter = FakeMarketAdapter()
    result = collect_attributed_hft_snapshot(
        repo, company.company_id, "ABCUSDT", adapter=adapter,
        as_of=datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc),
    )
    assert adapter.calls == ["ABCUSDT"]
    assert result["symbol_attribution"]["status"] == "FRESH_REVIEWED_OFFICIAL_DOMAIN_ATTRIBUTION"
    assert result["review_status"] == "UNREVIEWED"
    assert result["qualification_usable"] is False
    assert result["market_snapshot"]["ticker_24h"]["quote_volume"] == 1000000


@pytest.mark.parametrize("kwargs", [
    {"source_url": "https://lookalike.example/markets"},
    {"excerpt": "We discuss market making but disclose no exchange instrument."},
    {"observed_at": "2026-01-01T10:00:00+00:00"},
    {"claim": "market_making_or_hft_activity"},
])
def test_snapshot_refuses_unattributed_or_stale_symbols(tmp_path, kwargs):
    repo, company = _company_with_evidence(tmp_path, **kwargs)
    adapter = FakeMarketAdapter()
    with pytest.raises(ValueError, match="No fresh official-domain"):
        collect_attributed_hft_snapshot(
            repo, company.company_id, "ABCUSDT", adapter=adapter,
            as_of=datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc),
        )
    assert adapter.calls == []


def test_symbol_match_is_exact_not_substring(tmp_path):
    repo, company = _company_with_evidence(
        tmp_path, excerpt="Our public page mentions XABCUSDTY only."
    )
    adapter = FakeMarketAdapter()
    with pytest.raises(ValueError):
        collect_attributed_hft_snapshot(repo, company.company_id, "ABCUSDT", adapter=adapter)
    assert adapter.calls == []



def test_market_snapshot_repository_storage_is_audited_and_non_qualifying(tmp_path):
    repo, company = _company_with_evidence(tmp_path)
    observation = collect_attributed_hft_snapshot(
        repo, company.company_id, "ABCUSDT", adapter=FakeMarketAdapter(),
        as_of=datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc),
    )
    first = repo.save_hft_market_observation(company.company_id, observation, actor="test")
    second = repo.save_hft_market_observation(company.company_id, observation, actor="test")
    rows = repo.list_hft_market_observations(company.company_id)
    assert first == second
    assert len(rows) == 1
    assert rows[0]["review_status"] == "UNREVIEWED"
    assert rows[0]["qualification_usable"] == 0
    assert rows[0]["snapshot"]["qualification_usable"] is False


def test_market_snapshot_storage_rejects_qualification_promotion(tmp_path):
    repo, company = _company_with_evidence(tmp_path)
    observation = collect_attributed_hft_snapshot(
        repo, company.company_id, "ABCUSDT", adapter=FakeMarketAdapter(),
    )
    observation["qualification_usable"] = True
    with pytest.raises(ValueError, match="non-qualifying"):
        repo.save_hft_market_observation(company.company_id, observation)



@pytest.mark.parametrize("mutation", [
    lambda item: item["symbol_attribution"].update(status="INDEPENDENTLY_VERIFIED"),
    lambda item: item["symbol_attribution"].update(source_url="https://lookalike.example/markets"),
    lambda item: item["symbol_attribution"].update(excerpt="We trade ABCUSDT."),
    lambda item: item.update(company_name="Different Company"),
    lambda item: item["market_snapshot"].update(symbol="OTHERUSDT"),
])
def test_repository_rejects_forged_or_mismatched_symbol_attribution(tmp_path, mutation):
    repo, company = _company_with_evidence(tmp_path)
    observation = collect_attributed_hft_snapshot(
        repo, company.company_id, "ABCUSDT", adapter=FakeMarketAdapter(),
        as_of=datetime.now(timezone.utc),
    )
    mutation(observation)
    with pytest.raises(ValueError):
        repo.save_hft_market_observation(company.company_id, observation, actor="test")
    assert repo.list_hft_market_observations(company.company_id) == []
