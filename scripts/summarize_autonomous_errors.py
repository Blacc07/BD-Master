"""Emit privacy-safe stage diagnostics from an autonomous run report.

The workflow runs in a public repository. Never print raw exception messages,
URLs, company identifiers, evidence excerpts, or prospect data to Actions logs.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path


_STAGE_NAMES = {
    "discovery",
    "web_discovery",
    "token_project",
    "matching",
    "research",
    "external_corroboration",
    "hft_external_corroboration",
    "new_company",
    "qualification",
    "persistence",
}


def _error_text(item: object) -> tuple[str, str]:
    has_stage_prefix = False
    if isinstance(item, dict):
        raw = str(item.get("error", ""))
        stage = "qualification" if "error" in item else "orchestration"
    else:
        raw = str(item)
        stage = "orchestration"
        prefix = raw.split(":", 1)[0].strip().lower()
        if prefix in _STAGE_NAMES:
            stage = prefix
            has_stage_prefix = True
    detail = raw.split(":", 1)[1].lstrip() if has_stage_prefix and ":" in raw else raw
    match = re.match(r"^([A-Za-z][A-Za-z0-9_.]*)\s*:", detail)
    error_type = match.group(1) if match else "UnclassifiedError"
    if error_type not in {
        "TimeoutError", "ConnectTimeout", "ReadTimeout", "ConnectionError",
        "SSLError", "HTTPError", "URLError", "JSONDecodeError",
        "OperationalError", "IntegrityError", "ValueError", "KeyError",
        "RuntimeError", "OSError", "PermissionError", "AuthenticationError",
    }:
        error_type = "OtherError"
    return stage, error_type


def _category(raw: str) -> str:
    value = raw.casefold()
    if "429" in value or "rate limit" in value or "too many requests" in value:
        return "RATE_LIMIT"
    if re.search(r"\b(401|403)\b", value) or "unauthorized" in value or "forbidden" in value:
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


def summarize(report_path: str | Path) -> list[dict[str, str]]:
    report = json.loads(Path(report_path).read_text(encoding="utf-8"))
    errors = report.get("errors", [])
    if not isinstance(errors, list):
        raise ValueError("run report errors field is not a list")
    summaries = []
    for item in errors:
        stage, error_type = _error_text(item)
        raw = item.get("error", "") if isinstance(item, dict) else str(item)
        summaries.append({
            "stage": stage,
            "error_type": error_type,
            "category": _category(str(raw)),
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
