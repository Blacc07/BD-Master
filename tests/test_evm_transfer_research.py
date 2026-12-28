import pytest

from bd_master.sources.evm_transfer_research import (
    ChainResearchUnavailable,
    EvmErc20TransferResearch,
    TRANSFER_TOPIC,
)

TOKEN = "0x" + "a" * 40
TX = "0x" + "b" * 64
BLOCK = "0x" + "c" * 64
FROM = "0x" + "1" * 40
TO = "0x" + "2" * 40


def topic_address(address):
    return "0x" + "0" * 24 + address[2:]


def rpc_transport(logs=None, chain="0x1"):
    def transport(url, *, payload, timeout, max_bytes):
        if payload["method"] == "eth_chainId":
            result = chain
        elif payload["method"] == "eth_getLogs":
            result = logs or []
        elif payload["method"] == "eth_getBlockByNumber":
            result = {"hash": BLOCK, "timestamp": "0x694a0000"}
        elif payload["method"] == "eth_call":
            selector = payload["params"][0]["data"]
            if selector == "0x313ce567":
                result = "0x" + (6).to_bytes(32, "big").hex()
            elif selector == "0x95d89b41":
                result = "0x" + (32).to_bytes(32, "big").hex() + (3).to_bytes(32, "big").hex() + b"USD".ljust(32, b"\x00").hex()
            elif selector == "0x06fdde03":
                raw = b"Example USD"
                result = "0x" + (32).to_bytes(32, "big").hex() + len(raw).to_bytes(32, "big").hex() + raw.ljust(32, b"\x00").hex()
            else:
                raise AssertionError(selector)
        else:
            raise AssertionError(payload["method"])
        return {"jsonrpc": "2.0", "id": payload["id"], "result": result}
    return transport


def valid_log():
    return {
        "address": TOKEN,
        "topics": [TRANSFER_TOPIC, topic_address(FROM), topic_address(TO)],
        "data": "0x" + (1250000).to_bytes(32, "big").hex(),
        "blockNumber": "0x10",
        "blockHash": BLOCK,
        "transactionHash": TX,
        "logIndex": "0x2",
        "removed": False,
    }


def adapter(transport=None, url="https://ethereum-rpc.publicnode.com", chain_id=1):
    return EvmErc20TransferResearch(url, chain_id=chain_id, transport=transport or rpc_transport())


def test_decodes_transfer_log_and_never_labels_it_payment():
    result = adapter(rpc_transport([valid_log()])).fetch_transfers(
        TOKEN, from_block=16, to_block=20, token_decimals=6, token_label="Example USD"
    )
    transfer = result["transfers"][0]
    assert transfer["from_address"] == FROM
    assert transfer["to_address"] == TO
    assert transfer["raw_amount"] == "1250000"
    assert transfer["amount_decimal"] == "1.250000"
    assert result["activity_type"] == "ERC20_TOKEN_TRANSFER"
    assert result["qualification_usable"] is False
    assert "payment intent" in result["interpretation"]


def test_empty_result_is_zero_observed_transfers_not_no_payment_adoption():
    result = adapter().fetch_transfers(TOKEN, from_block=1, to_block=1, token_decimals=6)
    assert result["transfer_count"] == 0
    assert result["transfers"] == []
    assert result["qualification_usable"] is False


@pytest.mark.parametrize("kwargs", [
    {"from_block": -1, "to_block": 1, "token_decimals": 6},
    {"from_block": 5, "to_block": 4, "token_decimals": 6},
    {"from_block": 0, "to_block": 2000, "token_decimals": 6},
    {"from_block": 0, "to_block": 1, "token_decimals": 37},
])
def test_rejects_unsafe_ranges_and_decimals(kwargs):
    with pytest.raises(ValueError):
        adapter().fetch_transfers(TOKEN, **kwargs)


@pytest.mark.parametrize("url", [
    "http://example.com/rpc",
    "https://user:pass@example.com/rpc",
    "file:///tmp/rpc",
])
def test_requires_https_rpc_without_embedded_credentials(url):
    with pytest.raises(ValueError):
        adapter(url=url)


def test_rejects_wrong_chain_id():
    with pytest.raises(ChainResearchUnavailable, match="chain id mismatch"):
        adapter(rpc_transport(chain="0x89")).fetch_transfers(
            TOKEN, from_block=1, to_block=1, token_decimals=6
        )


def test_rejects_malformed_log_and_does_not_return_partial_result():
    bad = valid_log()
    bad["topics"] = [TRANSFER_TOPIC, "0x1234", topic_address(TO)]
    with pytest.raises(ChainResearchUnavailable, match="malformed topics"):
        adapter(rpc_transport([bad])).fetch_transfers(
            TOKEN, from_block=16, to_block=20, token_decimals=6
        )


def test_rejects_logs_outside_requested_range():
    bad = valid_log()
    bad["blockNumber"] = "0x30"
    with pytest.raises(ChainResearchUnavailable, match="outside"):
        adapter(rpc_transport([bad])).fetch_transfers(
            TOKEN, from_block=16, to_block=20, token_decimals=6
        )


def test_rejects_rpc_error_and_response_id_mismatch():
    def error_transport(url, *, payload, timeout, max_bytes):
        return {"jsonrpc": "2.0", "id": payload["id"], "error": {"code": -32000}}
    with pytest.raises(ChainResearchUnavailable, match="RPC error"):
        adapter(error_transport).fetch_transfers(TOKEN, from_block=1, to_block=1, token_decimals=6)

    def wrong_id(url, *, payload, timeout, max_bytes):
        return {"jsonrpc": "2.0", "id": 99, "result": "0x1"}
    with pytest.raises(ChainResearchUnavailable, match="id"):
        adapter(wrong_id).fetch_transfers(TOKEN, from_block=1, to_block=1, token_decimals=6)



def test_transfer_rows_include_verified_block_timestamp_and_hash():
    result = adapter(rpc_transport([valid_log()])).fetch_transfers(
        TOKEN, from_block=16, to_block=20, token_decimals=6
    )
    row = result["transfers"][0]
    assert row["block_timestamp_utc"].endswith("+00:00")
    assert row["block_timestamp_unix"] == int("694a0000", 16)
    assert result["timestamp_enrichment"] == "complete"
    assert result["block_timestamps"][0]["block_hash"] == BLOCK


def test_rejects_block_hash_mismatch_during_timestamp_enrichment():
    def changed_hash(url, *, payload, timeout, max_bytes):
        response = rpc_transport([valid_log()])(url, payload=payload, timeout=timeout, max_bytes=max_bytes)
        if payload["method"] == "eth_getBlockByNumber":
            response["result"]["hash"] = "0x" + "d" * 64
        return response
    with pytest.raises(ChainResearchUnavailable, match="Block hash mismatch"):
        adapter(changed_hash).fetch_transfers(
            TOKEN, from_block=16, to_block=20, token_decimals=6
        )


def test_token_metadata_is_read_from_exact_contract_and_marked_unverified():
    result = adapter().fetch_token_metadata(TOKEN)
    assert result["token_contract"] == TOKEN
    assert result["metadata_fields"] == {
        "name": "Example USD", "symbol": "USD", "decimals": 6
    }
    assert result["metadata_complete"] is True
    assert result["stablecoin_status_verified"] is False
    assert result["qualification_usable"] is False


def test_can_disable_timestamp_enrichment_explicitly():
    result = adapter(rpc_transport([valid_log()])).fetch_transfers(
        TOKEN, from_block=16, to_block=20, token_decimals=6,
        include_block_timestamps=False,
    )
    assert "block_timestamp_utc" not in result["transfers"][0]
    assert result["timestamp_enrichment"] == "disabled"



def test_default_rpc_transport_requires_json_content_type(monkeypatch):
    from types import SimpleNamespace
    import bd_master.sources.evm_transfer_research as module

    class Response:
        def __init__(self, content_type):
            self.headers = SimpleNamespace(get_content_type=lambda: content_type)
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self, limit):
            return b'{"jsonrpc":"2.0","id":1,"result":"0x1"}'

    class Opener:
        def __init__(self, content_type):
            self.content_type = content_type
        def open(self, request, timeout):
            return Response(self.content_type)

    monkeypatch.setattr(module, "build_opener", lambda *handlers: Opener("application/json"))
    result = module._default_transport(
        "https://rpc.example", payload={"jsonrpc": "2.0", "id": 1},
        timeout=5, max_bytes=1024,
    )
    assert result["result"] == "0x1"

    monkeypatch.setattr(module, "build_opener", lambda *handlers: Opener("text/html"))
    with pytest.raises(ChainResearchUnavailable, match="content type"):
        module._default_transport(
            "https://rpc.example", payload={"jsonrpc": "2.0", "id": 1},
            timeout=5, max_bytes=1024,
        )


def test_default_rpc_transport_retries_transient_failures(monkeypatch):
    import urllib.error
    from types import SimpleNamespace
    import bd_master.sources.evm_transfer_research as module

    attempts = []
    delays = []

    class Response:
        headers = SimpleNamespace(get_content_type=lambda: "application/json")
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self, limit):
            return b'{"jsonrpc":"2.0","id":1,"result":"0x1"}'

    class Opener:
        def open(self, request, timeout):
            attempts.append(timeout)
            if len(attempts) == 1:
                raise urllib.error.HTTPError(request.full_url, 429, "rate limited", {}, None)
            if len(attempts) == 2:
                raise urllib.error.URLError("temporary network failure")
            return Response()

    monkeypatch.setattr(module, "build_opener", lambda *handlers: Opener())
    monkeypatch.setattr(module.time, "sleep", delays.append)
    result = module._default_transport(
        "https://rpc.example", payload={"jsonrpc": "2.0", "id": 1},
        timeout=5, max_bytes=1024,
    )
    assert result["result"] == "0x1"
    assert attempts == [5, 5, 5]
    assert delays == [0.5, 1.0]


def test_default_rpc_transport_does_not_retry_permanent_http_errors(monkeypatch):
    import urllib.error
    import bd_master.sources.evm_transfer_research as module

    attempts = []
    delays = []

    class Opener:
        def open(self, request, timeout):
            attempts.append(request.full_url)
            raise urllib.error.HTTPError(request.full_url, 404, "not found", {}, None)

    monkeypatch.setattr(module, "build_opener", lambda *handlers: Opener())
    monkeypatch.setattr(module.time, "sleep", delays.append)
    with pytest.raises(ChainResearchUnavailable, match="HTTP 404"):
        module._default_transport(
            "https://rpc.example", payload={"jsonrpc": "2.0", "id": 1},
            timeout=5, max_bytes=1024,
        )
    assert len(attempts) == 1
    assert delays == []


def test_rpc_url_rejects_nonstandard_ports():
    with pytest.raises(ValueError, match="standard port"):
        adapter(url="https://rpc.example:8443")


def test_rpc_redirect_handler_allows_only_same_host_https_standard_port():
    from urllib.request import Request
    from bd_master.sources.evm_transfer_research import _SameHostHTTPSRedirectHandler

    handler = _SameHostHTTPSRedirectHandler()
    request = Request("https://rpc.example/eth")
    redirected = handler.redirect_request(
        request, None, 301, "Moved", {}, "https://rpc.example/v2/eth",
    )
    assert redirected.full_url == "https://rpc.example/v2/eth"


@pytest.mark.parametrize("target", [
    "https://attacker.example/collect",
    "http://rpc.example/eth",
    "https://rpc.example:8443/eth",
    "https://user:pass@rpc.example/eth",
])
def test_rpc_redirect_handler_rejects_unsafe_redirect_targets(target):
    from urllib.request import Request
    from bd_master.sources.evm_transfer_research import (
        ChainResearchUnavailable, _SameHostHTTPSRedirectHandler,
    )

    handler = _SameHostHTTPSRedirectHandler()
    request = Request("https://rpc.example/eth")
    with pytest.raises(ChainResearchUnavailable, match="unsafe"):
        handler.redirect_request(request, None, 302, "Found", {}, target)
