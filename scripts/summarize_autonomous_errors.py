"""Emit privacy-safe stage diagnostics from an autonomous run report.

Never print raw exception messages, URLs, company identifiers, evidence excerpts,
or prospect data to public GitHub Actions logs.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path


_STAGE_PREFIXES = {
    "discovery": "discovery",
    "web_search": "web_discovery",
    "identity_matching": "matching",
    "candidate_processing": "matching",
    "first_party_research_queue": "research",
    "specialized_research": "research",
    "first_party_research": "research",
    "payment_corroboration": "external_corroboration",
    "hft_corroboration": "hft_external_corroboration",
    "new_company_homepage": "new_company_homepage_research",
    "new_company_identity": "new_company_identity_registration",
    "new_company_domain_discovery": "new_company_domain_discovery",
    "token_candidate": "token_project",
    "token_project_bridge": "token_project",
    "persistence": "persistence",
}
_ERROR_TYPES = {
    "TimeoutError", "ConnectTimeout", "ReadTimeout", "ConnectionError",
    "SSLError", "HTTPError", "URLError", "JSONDecodeError",
    "OperationalError", "IntegrityError", "ValueError", "KeyError",
    "RuntimeError", "OSError", "PermissionError", "AuthenticationError",
    "UnavailableError", "HTTPStatusError", "RequestException",
}
_VALUE_ERROR_REASONS = (
    ("IDENTITY_DOMAIN_MISMATCH", "identity source and official website must match"),
    ("IDENTITY_TIMESTAMP_INVALID", "identity observation timestamp must be timezone-aware"),
    ("IDENTITY_TIMEZONE_MISSING", "identity observation timestamp must include a timezone"),
    ("IDENTITY_OBSERVATION_STALE", "requires a fresh observation no older than"),
    ("IDENTITY_ORG_TYPE_MISSING", "explicit schema.org organization types are required"),
    ("IDENTITY_COMPANY_NAME_TOO_SHORT", "company name is too short"),
    ("IDENTITY_DOMAIN_ALREADY_REGISTERED", "company domain is already registered"),
    ("IDENTITY_SOURCE_SIGNAL_UNAVAILABLE", "source discovery signal no longer exists"),
    ("IDENTITY_SOURCE_SIGNAL_NOT_ELIGIBLE", "source discovery signal is already linked"),
    ("IDENTITY_SOURCE_TYPE_UNSUPPORTED", "unsupported company identity source type"),
    ("IDENTITY_CANDIDATE_NOT_ELIGIBLE", "only unreviewed, non-qualifying company identity candidates"),
    ("IDENTITY_SIGNATURE_INVALID", "automated analyst identity signature verification failed"),
    ("IDENTITY_LINK_ATOMICITY_FAILURE", "source discovery signal could not be linked atomically"),
)


def _parts(item: object) -> tuple[str, str, str]:
    raw = str(item.get("error", "")) if isinstance(item, dict) else str(item)
    if isinstance(item, dict):
        stage = "qualification"
    else:
        lowered = raw.strip().lower()
        stage = next(
            (mapped for known, mapped in _STAGE_PREFIXES.items()
             if lowered.startswith(known + ":") or lowered.startswith(known + " ")),
            "orchestration",
        )
    match = re.search(r"\\b(" + "|".join(sorted(_ERROR_TYPES)) + r")\\s*:", raw)
    error_type = match.group(1) if match else "OtherError"
    detail = raw[match.end():].strip() if match else ""
    return stage, error_type, detail


def _category(detail: str) -> str:
    # Classify only the exception detail, never the URL/domain prefix. A domain
    # or path containing digits such as 403 must not become an auth failure.
    value = detail.casefold()
    if "429" in value or "rate limit" in value or "too many requests" in value:
        return "RATE_LIMIT"
    if re.search(r"\\b(401|403)\\b", value) or "unauthorized" in value or "forbidden" in value:
        return "AUTH_OR_ACCESS"
    if "timeout" in value or "timed out" in value:
        return "TIMEOUT"
    if "ssl" in value or "certificate" in value or "tls" in value:
        return "TLS"
    if "name or service not known" in value or "temporary failure in name resolution" in value:
        return "DNS"
    if "sqlite" in value or "database is locked" in value:
        return "DATABASE"
    if "json" in value or "decode" in value or "parse" in value:
        return "RESPONSE_PARSE"
    if "404" in value or "not found" in value:
        return "NOT_FOUND"
    if "connection" in value or "network" in value:
        return "CONNECTION"
    return "UNCLASSIFIED"


def _reason_code(error_type: str, detail: str) -> str:
    if error_type != "ValueError":
        return "NOT_APPLICABLE"
    value = detail.casefold()
    for code, phrase in _VALUE_ERROR_REASONS:
        if phrase in value:
            return code
    return "VALUE_ERROR_OTHER"


def summarize(report_path: str | Path) -> list[dict[str, str]]:
    report = json.loads(Path(report_path).read_text(encoding="utf-8"))
    errors = report.get("errors", [])
    if not isinstance(errors, list):
        raise ValueError("run report errors field is not a list")
    summaries = []
    for item in errors:
        stage, error_type, detail = _parts(item)
        summaries.append({
            "stage": stage,
            "error_type": error_type,
            "category": _category(detail),
            "reason_code": _reason_code(error_type, detail),
        })
    return summaries


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: summarize_autonomous_errors.py REPORT.json", file=sys.stderr)
        return 2
    try:
        summaries = summarize(sys.argv[1])
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"diagnostic_report": "UNREADABLE", "error_type": type(exc).__name__}))
        return 2
    print(json.dumps({"error_count": len(summaries), "errors": summaries}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
