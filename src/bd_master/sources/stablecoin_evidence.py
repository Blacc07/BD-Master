"""Conservative source-consistency checks for stablecoin evidence; never qualification-usable."""
from __future__ import annotations
import re
from datetime import date, datetime, timezone
from urllib.parse import urlparse

ADDRESS = re.compile(r"^0x[a-fA-F0-9]{40}$")
CHAIN = re.compile(r"^[1-9][0-9]{0,8}$")
BACKING = {"FIAT_BACKED", "CRYPTO_COLLATERALIZED", "ALGORITHMIC", "COMMODITY_BACKED", "OTHER", "UNKNOWN"}


class StablecoinEvidenceError(ValueError):
    """Malformed or inconsistent stablecoin evidence."""


def _host(url, field):
    if not isinstance(url, str):
        raise StablecoinEvidenceError(f"{field} must be HTTPS")
    parsed = urlparse(url)
    try:
        port = parsed.port
    except ValueError as exc:
        raise StablecoinEvidenceError(f"{field} has an invalid port") from exc
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or port not in (None, 443):
        raise StablecoinEvidenceError(f"{field} must be a credential-free HTTPS URL on port 443")
    return parsed.hostname.rstrip(".").lower()


def _site(host, official):
    return host == official or host.endswith("." + official)


def _time(value, field):
    if not isinstance(value, str) or not value:
        raise StablecoinEvidenceError(f"{field} must be a timezone-aware ISO-8601 timestamp")
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise StablecoinEvidenceError(f"{field} must be a timezone-aware ISO-8601 timestamp") from exc
    if result.tzinfo is None or result.utcoffset() is None:
        raise StablecoinEvidenceError(f"{field} must include a timezone")
    return result.astimezone(timezone.utc)


def _excerpt(record, terms, label):
    title = record.get("source_page_title") or record.get("report_title")
    excerpt = record.get("excerpt")
    if not isinstance(title, str) or not title.strip():
        raise StablecoinEvidenceError(f"{label} source title is required")
    if not isinstance(excerpt, str) or not 30 <= len(excerpt.strip()) <= 6000:
        raise StablecoinEvidenceError(f"{label} requires a meaningful excerpt of at most 6,000 characters")
    missing = [term for term in terms if term.casefold() not in excerpt.casefold()]
    if missing:
        raise StablecoinEvidenceError(f"{label} excerpt must contain exact reference(s): {', '.join(missing)}")


def _issuer(record):
    if not isinstance(record, dict):
        raise StablecoinEvidenceError("issuer_disclosure must be an object")
    name, asset = record.get("issuer_name"), record.get("asset_name")
    if not isinstance(name, str) or not name.strip() or not isinstance(asset, str) or not asset.strip():
        raise StablecoinEvidenceError("issuer_name and asset_name are required")
    official = _host(record.get("official_site_url"), "official_site_url")
    source = _host(record.get("source_page_url"), "issuer source_page_url")
    if not _site(source, official):
        raise StablecoinEvidenceError("Issuer asset disclosure must be on the issuer's supplied official domain")
    chain, token = record.get("chain_id"), record.get("token_contract")
    if not isinstance(chain, str) or not CHAIN.fullmatch(chain):
        raise StablecoinEvidenceError("chain_id must be an exact positive numeric EVM chain ID string")
    if not isinstance(token, str) or not ADDRESS.fullmatch(token):
        raise StablecoinEvidenceError("token_contract must be an exact 20-byte EVM address")
    _excerpt(record, (asset, chain, token), "issuer disclosure")
    observed = _time(record.get("observed_at"), "issuer observed_at")
    backing = record.get("backing_type")
    if backing not in BACKING:
        raise StablecoinEvidenceError("backing_type is not a supported issuer-claim category")
    return {"issuer_name": name.strip(), "asset_name": asset.strip(), "official_host": official,
            "source_url": record["source_page_url"], "chain_id": chain, "token_contract": token.lower(),
            "observed_at": observed, "backing_type": backing}


def _attestation(record, issuer):
    if not isinstance(record, dict):
        raise StablecoinEvidenceError("reserve_attestation must be an object")
    provider = record.get("provider_name")
    if not isinstance(provider, str) or not provider.strip():
        raise StablecoinEvidenceError("reserve attestation provider_name is required")
    host = _host(record.get("source_url"), "attestation source_url")
    if _site(host, issuer["official_host"]) or _site(issuer["official_host"], host):
        raise StablecoinEvidenceError("Reserve report source must be on a domain distinct from the issuer's official domain")
    if record.get("issuer_name") != issuer["issuer_name"] or record.get("asset_name") != issuer["asset_name"]:
        raise StablecoinEvidenceError("Reserve report issuer and asset must match issuer disclosure")
    if str(record.get("chain_id")) != issuer["chain_id"] or str(record.get("token_contract", "")).lower() != issuer["token_contract"]:
        raise StablecoinEvidenceError("Reserve report must match the exact chain ID and token contract")
    _excerpt(record, (issuer["issuer_name"], issuer["asset_name"], issuer["chain_id"], issuer["token_contract"]), "independent reserve report")
    published = _time(record.get("published_at"), "attestation published_at")
    try:
        period = date.fromisoformat(record.get("report_period_end", ""))
    except (TypeError, ValueError) as exc:
        raise StablecoinEvidenceError("report_period_end must be an ISO calendar date") from exc
    return {"provider": provider.strip(), "url": record["source_url"], "published": published, "period": period}


def _redemption(record, issuer):
    if not isinstance(record, dict):
        raise StablecoinEvidenceError("redemption_disclosure must be an object")
    host = _host(record.get("source_page_url"), "redemption source_page_url")
    if not _site(host, issuer["official_host"]):
        raise StablecoinEvidenceError("Redemption terms must be on the issuer's supplied official domain")
    if record.get("issuer_name") != issuer["issuer_name"] or record.get("asset_name") != issuer["asset_name"]:
        raise StablecoinEvidenceError("Redemption issuer and asset must match issuer disclosure")
    _excerpt(record, (issuer["issuer_name"], issuer["asset_name"]), "redemption disclosure")
    if not any(x in record["excerpt"].casefold() for x in ("redeem", "redemption")):
        raise StablecoinEvidenceError("Redemption disclosure must explicitly describe redemption")
    return {"url": record["source_page_url"], "observed": _time(record.get("observed_at"), "redemption observed_at")}


def assess_stablecoin_evidence(*, issuer_disclosure, reserve_attestation, redemption_disclosure,
                               assessed_at, max_reserve_age_days=120, max_issuer_evidence_age_days=365):
    """Assess exact asset references and freshness; this does not authenticate any source."""
    now = _time(assessed_at, "assessed_at")
    for value, label in ((max_reserve_age_days, "max_reserve_age_days"),
                         (max_issuer_evidence_age_days, "max_issuer_evidence_age_days")):
        if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 3650:
            raise StablecoinEvidenceError(f"{label} must be an integer from 1 to 3650")
    if issuer_disclosure is None:
        return _unknown("ISSUER_IDENTITY_NOT_ESTABLISHED", now)
    issuer = _issuer(issuer_disclosure)
    issuer_age = (now - issuer["observed_at"]).total_seconds() / 86400
    if issuer_age < 0:
        raise StablecoinEvidenceError("Issuer evidence timestamp cannot be in the future")
    if issuer_age > max_issuer_evidence_age_days:
        return _unknown("ISSUER_DISCLOSURE_STALE", now, issuer)
    att = _attestation(reserve_attestation, issuer) if reserve_attestation is not None else None
    if att:
        if att["published"] > now:
            raise StablecoinEvidenceError("Attestation publication timestamp cannot be in the future")
        age = (now.date() - att["period"]).days
        if age < 0:
            raise StablecoinEvidenceError("Reserve report period cannot end in the future")
        att["age"] = age
        att["fresh"] = age <= max_reserve_age_days
    red = _redemption(redemption_disclosure, issuer) if redemption_disclosure is not None else None
    if red and red["observed"] > now:
        raise StablecoinEvidenceError("Redemption evidence timestamp cannot be in the future")
    complete = bool(att and att["fresh"] and red)
    return {
        "record_type": "STABLECOIN_EVIDENCE_ASSESSMENT",
        "assessment_status": "ASSESSMENT_SUPPORTED" if complete else "INCOMPLETE_OR_STALE",
        "classification": issuer["backing_type"], "classification_basis": "issuer_claim_only",
        "issuer_disclosure_status": "EXACT_ASSET_DISCLOSED_BY_ISSUER",
        "reserve_evidence_status": "INDEPENDENT_REPORT_REFERENCE_CANDIDATE" if att and att["fresh"] else "STALE_REPORT" if att else "NOT_PROVIDED",
        "redemption_evidence_status": "ISSUER_REDEMPTION_TERMS_DISCLOSED" if red else "NOT_PROVIDED",
        "issuer": issuer["issuer_name"], "asset_name": issuer["asset_name"],
        "chain_id": issuer["chain_id"], "token_contract": issuer["token_contract"],
        "sources": {
            "issuer": {"url": issuer["source_url"], "observed_at": issuer["observed_at"].isoformat()},
            "reserve_report": ({"url": att["url"], "provider": att["provider"], "published_at": att["published"].isoformat(),
                               "report_period_end": att["period"].isoformat(), "report_age_days": att["age"]} if att else None),
            "redemption": ({"url": red["url"], "observed_at": red["observed"].isoformat()} if red else None),
        },
        "stablecoin_status_verified": False, "reserves_verified": False, "solvency_verified": False,
        "redemption_rights_legally_verified": False, "qualification_usable": False,
        "assessed_at": now.isoformat(),
        "warnings": [
            "The backing category is an issuer claim, not an independently proven classification.",
            "A distinct-domain report reference does not authenticate the report, provider, audit scope, or reserve balances.",
            "This assessment does not prove solvency, liquidity, legal redemption rights, collateral quality, or continuous backing.",
            "Contract-reported name and symbol are not used as asset identity evidence.",
            "Outputs cannot populate qualification or payment metrics.",
        ],
    }


def _unknown(reason, now, issuer=None):
    return {
        "record_type": "STABLECOIN_EVIDENCE_ASSESSMENT", "assessment_status": "UNKNOWN", "reason": reason,
        "classification": "UNKNOWN", "classification_basis": "insufficient_current_evidence",
        "issuer": issuer["issuer_name"] if issuer else None, "asset_name": issuer["asset_name"] if issuer else None,
        "chain_id": issuer["chain_id"] if issuer else None, "token_contract": issuer["token_contract"] if issuer else None,
        "stablecoin_status_verified": False, "reserves_verified": False, "solvency_verified": False,
        "qualification_usable": False, "assessed_at": now.isoformat(),
        "warnings": ["Missing or stale evidence is not proof of fraud or invalidity."],
    }
