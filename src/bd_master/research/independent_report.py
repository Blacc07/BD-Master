"""Fetch one explicitly supplied external reserve-report page as an unreviewed candidate."""
from __future__ import annotations
import ipaddress, socket
from datetime import date, datetime, timezone
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener
from bd_master.research.first_party import MAX_PAGE_BYTES, TIMEOUT_SECONDS, USER_AGENT

class _ReportText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True); self.title=[]; self.text=[]; self.in_title=False; self.skip=0
    def handle_starttag(self, tag, attrs):
        tag=tag.lower()
        if tag=="title": self.in_title=True
        if tag in {"script","style","noscript","svg"}: self.skip+=1
    def handle_endtag(self, tag):
        tag=tag.lower()
        if tag=="title": self.in_title=False
        if tag in {"script","style","noscript","svg"} and self.skip: self.skip-=1
    def handle_data(self, data):
        value=" ".join(data.split())
        if not value: return
        if self.in_title: self.title.append(value)
        elif not self.skip: self.text.append(value)

def _url_host(value, label):
    if not isinstance(value,str): raise ValueError(f"{label} must be an absolute HTTPS URL")
    parsed=urlparse(value)
    try: port=parsed.port
    except ValueError as exc: raise ValueError(f"{label} has an invalid port") from exc
    if parsed.scheme!="https" or not parsed.hostname or parsed.username or parsed.password or port not in (None,443):
        raise ValueError(f"{label} must be credential-free HTTPS on standard port 443")
    return parsed.hostname.rstrip(".").lower()

def _host_only(value,label):
    if not isinstance(value,str) or not value or any(x in value for x in "/:@?#"):
        raise ValueError(f"{label} must be a bare DNS hostname")
    host=value.rstrip(".").lower()
    if not host or any(not part for part in host.split(".")): raise ValueError(f"{label} is invalid")
    return host

def _related(host, domain): return host==domain or host.endswith("."+domain)

def _assert_public_host(host):
    if host in {"localhost","localhost.localdomain"} or host.endswith(".local"):
        raise ValueError("Local and private network hosts are not permitted")
    try: addresses={item[4][0] for item in socket.getaddrinfo(host,443,type=socket.SOCK_STREAM)}
    except socket.gaierror as exc: raise ValueError(f"Could not resolve report host: {host}") from exc
    if not addresses: raise ValueError(f"Report host did not resolve: {host}")
    for address in addresses:
        if not ipaddress.ip_address(address).is_global: raise ValueError("Report host resolves to a non-public IP address")

class _ReportRedirect(HTTPRedirectHandler):
    def __init__(self,allowed_host): self.allowed_host=allowed_host
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        host=_url_host(newurl,"Redirect URL")
        if host!=self.allowed_host: raise ValueError("Cross-host redirects are blocked for independent report research")
        _assert_public_host(host)
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def _timestamp(value,label):
    if not isinstance(value,str) or not value: raise ValueError(f"{label} must be supplied as a timezone-aware ISO-8601 timestamp")
    try: parsed=datetime.fromisoformat(value.replace("Z","+00:00"))
    except ValueError as exc: raise ValueError(f"{label} must be ISO-8601") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None: raise ValueError(f"{label} must include a timezone")
    return parsed.astimezone(timezone.utc).isoformat()

def _evidence_excerpt(text,required):
    folded=text.casefold(); positions=[]
    for term in required:
        pos=folded.find(term.casefold())
        if pos<0: raise ValueError(f"Fetched report text does not contain exact reference: {term}")
        positions.append((pos,pos+len(term)))
    start,end=min(x[0] for x in positions),max(x[1] for x in positions)
    if end-start>6000: raise ValueError("Exact report references are too far apart for a bounded 6,000-character excerpt")
    excerpt=text[max(0,start-500):min(len(text),max(end+500,30))]
    if len(excerpt.strip())<30: raise ValueError("Fetched report does not provide a meaningful evidence excerpt")
    return excerpt[:6000]

def fetch_independent_reserve_report(*,report_url,expected_source_host,issuer_official_url,issuer_name,asset_name,chain_id,token_contract,provider_name,published_at,report_period_end):
    """Fetch one exact external URL; provider and report dates remain caller-supplied."""
    report_host=_url_host(report_url,"report_url")
    expected_host=_host_only(expected_source_host,"expected_source_host")
    issuer_host=_url_host(issuer_official_url,"issuer_official_url")
    if report_host!=expected_host: raise ValueError("Report URL host must exactly match expected_source_host")
    if _related(report_host,issuer_host) or _related(issuer_host,report_host):
        raise ValueError("Independent report host must be distinct from and unrelated by subdomain to issuer host")
    if not all(isinstance(x,str) and x.strip() for x in (issuer_name,asset_name,chain_id,token_contract,provider_name)):
        raise ValueError("Issuer, asset, chain, contract, and provider must be supplied explicitly")
    if not chain_id.isdigit() or chain_id.startswith("0") or not 1<=len(chain_id)<=9:
        raise ValueError("chain_id must be an exact positive numeric EVM chain ID")
    if len(token_contract)!=42 or not token_contract.startswith("0x") or any(c not in "0123456789abcdefABCDEF" for c in token_contract[2:]):
        raise ValueError("token_contract must be an exact 20-byte EVM address")
    published=_timestamp(published_at,"published_at")
    try: period=date.fromisoformat(report_period_end)
    except (TypeError,ValueError) as exc: raise ValueError("report_period_end must be supplied as an ISO calendar date") from exc
    if period>datetime.now(timezone.utc).date(): raise ValueError("report_period_end cannot be in the future")
    _assert_public_host(report_host)
    request=Request(report_url,headers={"User-Agent":USER_AGENT,"Accept":"text/html,application/xhtml+xml;q=0.9"})
    opener=build_opener(_ReportRedirect(report_host))
    try:
        with opener.open(request,timeout=TIMEOUT_SECONDS) as response:
            final_url=response.geturl()
            if _url_host(final_url,"final report URL")!=report_host: raise ValueError("Final report URL changed host")
            content_type=response.headers.get("Content-Type","").lower()
            if "text/html" not in content_type and "application/xhtml+xml" not in content_type:
                raise ValueError("Only HTML report pages are supported; documents are not authenticated or parsed")
            raw=response.read(MAX_PAGE_BYTES+1)
            if len(raw)>MAX_PAGE_BYTES: raise ValueError("Report page exceeds the 1 MB research limit")
            charset=response.headers.get_content_charset() or "utf-8"
    except (HTTPError,URLError,TimeoutError) as exc: raise ValueError(f"Could not retrieve independent report page: {exc}") from exc
    parser=_ReportText(); parser.feed(raw.decode(charset,errors="replace"))
    page_text=" ".join(parser.text); title=" ".join(parser.title).strip()
    excerpt=_evidence_excerpt(page_text,(issuer_name,asset_name,chain_id,token_contract))
    if not title: raise ValueError("Fetched report page must contain a document title")
    return {
        "record_type":"INDEPENDENT_RESERVE_REPORT_PAGE_CANDIDATE","provider_name":provider_name.strip(),
        "source_url":final_url,"source_host":report_host,"report_title":title,"excerpt":excerpt,
        "published_at":published,"report_period_end":period.isoformat(),"issuer_name":issuer_name.strip(),
        "asset_name":asset_name.strip(),"chain_id":chain_id,"token_contract":token_contract.lower(),
        "retrieved_at":datetime.now(timezone.utc).isoformat(),"review_status":"UNREVIEWED",
        "qualification_usable":False,"persisted":False,
        "warnings":[
            "The exact URL was supplied by the caller; no external link discovery occurs.",
            "Provider identity and publication/report-period dates are caller-supplied, not independently verified.",
            "A distinct domain does not prove organizational independence, auditor credentials, report authenticity, scope, or reserve balances.",
            "Fetched HTML is a candidate excerpt only; no PDF or other document is authenticated or parsed.",
            "This record cannot populate qualification or payment metrics."
        ]
    }
