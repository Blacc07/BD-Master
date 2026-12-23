"""CLI for bounded automatic fetching of discovered first-party research pages."""
from __future__ import annotations

import argparse
import json

from bd_master.database.repository import SQLiteRepository
from bd_master.research.first_party import fetch_discovered_research_pages


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Discover and fetch a bounded set of official company research pages"
    )
    parser.add_argument("company_id")
    parser.add_argument("--db", default="bd_master.sqlite3")
    parser.add_argument("--max-per-category", type=int, default=1,
                        help="Maximum fetched candidates per category (1–3)")
    parser.add_argument("--min-match-score", type=int, default=1,
                        help="Minimum keyword match score (1–20)")
    parser.add_argument("--no-persist", action="store_true",
                        help="Print fetched pages without saving observations to the database")
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    company = SQLiteRepository(args.db).get_company(args.company_id)
    website = company.get("website")
    if not website:
        raise ValueError("Company has no official website recorded")
    result = fetch_discovered_research_pages(
        website,
        max_per_category=args.max_per_category,
        min_match_score=args.min_match_score,
    )
    observations = [
        item["observation"]
        for category_pages in result["pages"].values()
        for item in category_pages
        if item.get("status") == "FETCHED_UNREVIEWED" and item.get("observation")
    ]
    persisted = 0
    if not args.no_persist:
        persisted = SQLiteRepository(args.db).save_research_page_observations(
            args.company_id, observations, actor="research_automation"
        )
    result["company_id"] = args.company_id
    result["company_name"] = company["name"]
    result["observations_persisted"] = persisted
    result["persisted"] = not args.no_persist
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
