"""Read-only TON Center v2 account and masterchain research."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from bd_master.research.market_data import MarketObservation


TON_API_URL = "https://toncenter.com/api/v2"
TIMEOUT_SECONDS = 10
MAX_RESPONSE_BYTES = 256_000
USER_AGENT = "BD-Master-PublicResearch/0.2 (+https://github.com/Blacc07/BD-Master)"
_RAW_ADDRESS = re.compile(r"^-?\d+:[0-9a-fA-F]{64}$")


class TONSourceUnavailable(RuntimeError):
    pass


def _get_json(url: str):
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as exc:
        raise TONSourceUnavailable(f"TON API HTTP error: {exc.code}") from exc
    except (URLError, TimeoutError, OSError) as exc:
        raise TONSourceUnavailable(f"TON API unavailable: {exc}") from exc
    if len(raw) > MAX_RESPONSE_BYTES:
        raise TONSourceUnavailable("TON API response exceeded size limit")
    try:
        result = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise TONSourceUnavailable("TON API returned invalid JSON") from exc
    if not isinstance(result, dict) or result.get("ok") is not True:
        raise TONSourceUnavailable("TON API returned an unsuccessful or malformed response")
    return result.get("result")


class TONAccountResearch:
    """Read masterchain sequence and exact raw-format account balance; no writes."""

    provider_id = "toncenter-public-v2"

    def __init__(self, get_json=_get_json, endpoint: str = TON_API_URL):
        if not isinstance(endpoint, str) or not endpoint.startswith("https://"):
            raise ValueError("TON endpoint must use HTTPS")
        self._get_json, self.endpoint = get_json, endpoint.rstrip("/")

    def fetch_jetton_master_observations(self, master_address: str) -> list[MarketObservation]:
        """Read Jetton master get_jetton_data total supply and mintable flag."""
        if not isinstance(master_address, str) or not _RAW_ADDRESS.fullmatch(master_address):
            raise ValueError("master_address must be a raw TON workchain:64-hex address")
        url = (f"{self.endpoint}/runGetMethod?"
               f"{urlencode({'address': master_address, 'method': 'get_jetton_data'})}")
        result = self._get_json(url)
        stack = result.get("stack") if isinstance(result, dict) else None
        if not isinstance(stack, list) or len(stack) < 2:
            raise TONSourceUnavailable("Jetton get_jetton_data returned an incomplete stack")
        try:
            def stack_integer(item):
                if isinstance(item, (list, tuple)) and len(item) == 2:
                    kind, raw = item
                    if kind not in {"num", "int"}:
                        raise ValueError("unexpected TVM stack integer type")
                elif isinstance(item, dict) and item.get("type") in {"num", "int"}:
                    raw = item.get("value", item.get("num"))
                else:
                    raise ValueError("unexpected TVM stack integer type")
                if not isinstance(raw, str) or not re.fullmatch(r"-?(?:0x[0-9a-fA-F]+|[0-9]+)", raw):
                    raise ValueError("invalid TVM stack integer")
                return int(raw, 16) if raw.lstrip("-").startswith("0x") else int(raw)
            supply = stack_integer(stack[0])
            mintable = stack_integer(stack[1])
        except (TypeError, ValueError) as exc:
            raise TONSourceUnavailable("Jetton master returned malformed supply/mintable values") from exc
        if supply < 0 or mintable not in (0, 1, -1):
            raise TONSourceUnavailable("Jetton master supply or mintable flag is outside accepted bounds")
        retrieved = datetime.now(timezone.utc).isoformat()
        common = dict(network_id="ton", asset_identifier=master_address,
            venue_id="onchain:jetton-master", provider_id=self.provider_id,
            source_url=url.split("?", 1)[0], retrieved_at=retrieved,
            verification_status="UNVERIFIED")
        return [
            MarketObservation(**common, metric_name="jetton_total_supply_raw",
                value=float(supply), unit="raw_jetton_units", period_start=None,
                period_end=retrieved,
                methodology="TON runGetMethod get_jetton_data stack[0]; raw units, not decimal-adjusted."),
            MarketObservation(**common, metric_name="jetton_mintable_flag",
                value=float(mintable), unit="tvm_boolean", period_start=None,
                period_end=retrieved,
                methodology="TON runGetMethod get_jetton_data stack[1]; -1=true, 0=false."),
        ]

    def fetch_account_observations(self, address: str) -> list[MarketObservation]:
        if not isinstance(address, str) or not _RAW_ADDRESS.fullmatch(address):
            raise ValueError("address must be a raw TON workchain:64-hex account address")
        master = self._get_json(f"{self.endpoint}/getMasterchainInfo")
        account = self._get_json(
            f"{self.endpoint}/getAddressInformation?{urlencode({'address': address})}"
        )
        try:
            seqno = int(master["last"]["seqno"])
            balance = int(account["balance"])
        except (KeyError, TypeError, ValueError) as exc:
            raise TONSourceUnavailable("TON masterchain/account response fields are invalid") from exc
        if seqno < 0 or balance < 0:
            raise TONSourceUnavailable("TON masterchain/account values cannot be negative")
        retrieved = datetime.now(timezone.utc).isoformat()
        common = dict(
            network_id="ton", asset_identifier=address, venue_id="onchain:account",
            provider_id=self.provider_id, source_url=f"{self.endpoint}/getAddressInformation",
            retrieved_at=retrieved, verification_status="UNVERIFIED",
        )
        return [
            MarketObservation(
                **common, metric_name="ton_masterchain_seqno", value=float(seqno),
                unit="seqno", period_start=None, period_end=retrieved,
                methodology="TON Center getMasterchainInfo last.seqno; mainnet endpoint configured by default.",
            ),
            MarketObservation(
                **common, metric_name="ton_account_balance_nanotons", value=float(balance),
                unit="nanoton", period_start=None, period_end=retrieved,
                methodology="TON Center getAddressInformation balance in nanotons; account balance is not jetton supply or user activity.",
            ),
        ]
