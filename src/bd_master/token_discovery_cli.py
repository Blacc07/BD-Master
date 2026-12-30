"""Command-line entry point for free public token discovery.

Run with: python -m bd_master.token_discovery_cli
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from bd_master.sources.token_discovery import PublicTokenDiscovery


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Discover public token profiles, boosts, DEX pairs and new pools"
    )
    parser.add_argument(
        "--query", action="append", default=[],
        help="DEX Screener pair-search query; repeat to run multiple searches",
    )
    parser.add_argument(
        "--gecko-pages", type=int, default=1,
        help="GeckoTerminal new-pool pages to fetch (1–10; public API is rate limited)",
    )
    parser.add_argument(
        "--output", help="Optional JSON output path; existing files are never replaced by default",
    )
    parser.add_argument(
        "--overwrite", action="store_true",
        help="Allow replacing the exact --output file",
    )
    parser.add_argument(
        "--fail-on-source-error", action="store_true",
        help="Exit non-zero when any configured discovery source is unavailable",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not 1 <= args.gecko_pages <= 10:
        parser.error("--gecko-pages must be between 1 and 10")
    if args.output and Path(args.output).exists() and not args.overwrite:
        parser.error("--output already exists; choose another path or pass --overwrite")
    batch = PublicTokenDiscovery().discover(
        search_queries=tuple(args.query),
        gecko_pages=args.gecko_pages,
    )
    report = {
        "observed_at": batch.observed_at,
        "candidate_count": len(batch.candidates),
        "source_status": batch.source_status,
        "candidates": batch.candidates,
        "safety": {
            "read_only": True,
            "paid_services_required": False,
            "qualification_usable": False,
            "company_identity_verified": False,
            "commercial_need_verified": False,
            "database_mutations": False,
            "outreach_sent": False,
        },
    }
    rendered = json.dumps(report, indent=2, ensure_ascii=False)
    if args.output:
        destination = Path(args.output)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(rendered + "\n", encoding="utf-8")
        print(json.dumps({"output": str(destination), "candidate_count": len(batch.candidates)}))
    else:
        print(rendered)
    failed = any(row.get("status") != "OK" for row in batch.source_status.values())
    return 2 if args.fail_on_source_error and failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
