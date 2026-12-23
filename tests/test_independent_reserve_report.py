from email.message import Message
from unittest.mock import patch
import pytest
from bd_master.research.independent_report import fetch_independent_reserve_report
ADDR="0x"+"a"*40
HTML=(f"<html><head><title>Monthly Reserve Report</title></head><body>Example Issuer Example Dollar chain 1 contract {ADDR}; assets and liabilities reported.</body></html>").encode()
class Response:
    def __init__(self,body=HTML,url="https://assurance.example/report"):
        self.body,self.url=body,url; self.headers=Message(); self.headers["Content-Type"]="text/html; charset=utf-8"
    def __enter__(self): return self
    def __exit__(self,*args): return False
    def geturl(self): return self.url
    def read(self,size=-1): return self.body[:size]
def args(**kw):
    d=dict(report_url="https://assurance.example/report",expected_source_host="assurance.example",
      issuer_official_url="https://issuer.example",issuer_name="Example Issuer",asset_name="Example Dollar",
      chain_id="1",token_contract=ADDR,provider_name="Example Assurance LLP",
      published_at="2026-12-01T00:00:00+00:00",report_period_end="2026-11-30")
    d.update(kw); return d
def test_candidate_is_unreviewed_and_nonqualifying():
    with patch("bd_master.research.independent_report._assert_public_host"), patch("bd_master.research.independent_report.build_opener") as op:
        op.return_value.open.return_value=Response()
        result=fetch_independent_reserve_report(**args())
    assert result["review_status"]=="UNREVIEWED" and result["qualification_usable"] is False
    assert result["persisted"] is False and ADDR in result["excerpt"]
@pytest.mark.parametrize("host",["issuer.example","reports.issuer.example","example"])
def test_issuer_domain_parent_and_child_rejected(host):
    with pytest.raises(ValueError,match="distinct"): fetch_independent_reserve_report(**args(report_url=f"https://{host}/report",expected_source_host=host))
def test_exact_expected_host_required():
    with pytest.raises(ValueError,match="exactly match"): fetch_independent_reserve_report(**args(expected_source_host="other.example"))
@pytest.mark.parametrize("url",["http://assurance.example/report","https://user:pass@assurance.example/report","https://assurance.example:8443/report"])
def test_unsafe_url_rejected(url):
    with pytest.raises(ValueError): fetch_independent_reserve_report(**args(report_url=url))
def test_cross_host_redirect_rejected():
    from bd_master.research.independent_report import _ReportRedirect
    with pytest.raises(ValueError,match="Cross-host"):
        _ReportRedirect("assurance.example").redirect_request(None,None,302,"Found",{},"https://evil.example/report")
def test_exact_asset_references_required():
    with patch("bd_master.research.independent_report._assert_public_host"), patch("bd_master.research.independent_report.build_opener") as op:
        op.return_value.open.return_value=Response(b"<title>Report</title><p>Generic reserves were reviewed in the period.</p>")
        with pytest.raises(ValueError,match="exact reference"): fetch_independent_reserve_report(**args())
def test_future_period_rejected():
    with pytest.raises(ValueError,match="future"): fetch_independent_reserve_report(**args(report_period_end="2999-01-01"))
def test_provider_and_timezone_required():
    with pytest.raises(ValueError,match="provider"): fetch_independent_reserve_report(**args(provider_name=""))
    with pytest.raises(ValueError,match="timezone"): fetch_independent_reserve_report(**args(published_at="2026-12-01T00:00:00"))
