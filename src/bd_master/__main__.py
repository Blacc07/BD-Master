"""Command-line tools for discovery and human review."""
import argparse
import json
import sys

from bd_master.database.repository import SQLiteRepository
from bd_master.discovery.config import load_feeds
from bd_master.discovery.rss import RSSDiscoveryAdapter
from bd_master.exports.signal_export import export_signals
from bd_master.models import Pipeline


def _repository(args) -> SQLiteRepository:
    return SQLiteRepository(args.db)


def _run_discovery(args) -> None:
    pipeline = Pipeline(args.pipeline) if args.pipeline else None
    adapter = RSSDiscoveryAdapter(load_feeds(args.config))
    signals = adapter.discover(pipeline)
    inserted = 0
    if not args.dry_run:
        inserted = _repository(args).save_signals(signals)
    print(json.dumps({
        "discovered": len(signals),
        "newly_persisted": inserted,
        "database": None if args.dry_run else args.db,
        "dry_run": args.dry_run,
        "signals": [
            {
                "signal_id": signal.signal_id,
                "pipeline": signal.pipeline.value,
                "source_name": signal.source_name,
                "publisher": signal.publisher,
                "title": signal.title,
                "summary": signal.summary,
                "article_url": signal.article_url,
                "feed_url": signal.feed_url,
                "published_at": signal.published_at,
                "matched_terms": list(signal.matched_terms),
                "observed_at": signal.observed_at.isoformat(),
                "review_state": "NEW",
                "qualification": "NOT_QUALIFIED_REQUIRES_COMPANY_RESEARCH",
            } for signal in signals
        ],
    }, indent=2, ensure_ascii=False))


def _run_review(args) -> None:
    repo = _repository(args)
    if args.review_command == "list":
        print(json.dumps(repo.list_signals(args.state, args.pipeline), indent=2, ensure_ascii=False))
    elif args.review_command == "set-state":
        repo.update_signal_review(args.signal_id, args.target_state, args.actor, args.notes)
        print(json.dumps({"updated": args.signal_id, "review_state": args.target_state}))
    elif args.review_command == "export":
        path = export_signals(repo.list_signals(args.state, args.pipeline), args.destination)
        print(json.dumps({"exported_to": str(path)}))
    elif args.review_command == "promote":
        company_id = repo.promote_signal(
            signal_id=args.signal_id,
            company_name=args.company_name,
            website=args.website,
            first_party_evidence_url=args.evidence_url,
            first_party_evidence_excerpt=args.evidence_excerpt,
            actor=args.actor,
            country=args.country,
        )
        print(json.dumps({"promoted": args.signal_id, "company_id": company_id,
                          "status": "REVIEW_REQUIRED"}))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="BD Master evidence-first prospect discovery")
    subparsers = parser.add_subparsers(dest="command")

    discover = subparsers.add_parser("discover", help="Fetch configured public RSS feeds")
    discover.add_argument("--pipeline", choices=[p.value for p in Pipeline])
    discover.add_argument("--config", default="config/sources.toml")
    discover.add_argument("--db", default="bd_master.sqlite3")
    discover.add_argument("--dry-run", action="store_true")

    review = subparsers.add_parser("review", help="Inspect and review stored discovery signals")
    review.add_argument("--db", default="bd_master.sqlite3")
    review_commands = review.add_subparsers(dest="review_command", required=True)

    listing = review_commands.add_parser("list", help="List queued signals")
    listing.add_argument("--state", choices=["NEW", "IN_REVIEW", "PROMOTED_TO_COMPANY", "DISMISSED"])
    listing.add_argument("--pipeline", choices=[p.value for p in Pipeline])

    export = review_commands.add_parser("export", help="Export queued signals to CSV")
    export.add_argument("destination")
    export.add_argument("--state", choices=["NEW", "IN_REVIEW", "PROMOTED_TO_COMPANY", "DISMISSED"])
    export.add_argument("--pipeline", choices=[p.value for p in Pipeline])

    state = review_commands.add_parser("set-state", help="Move a signal through the review workflow")
    state.add_argument("signal_id")
    state.add_argument("target_state", choices=["NEW", "IN_REVIEW", "DISMISSED"])
    state.add_argument("--actor", required=True)
    state.add_argument("--notes")

    promote = review_commands.add_parser("promote", help="Create a REVIEW_REQUIRED company from a reviewed signal")
    promote.add_argument("signal_id")
    promote.add_argument("--company-name", required=True)
    promote.add_argument("--website", required=True)
    promote.add_argument("--evidence-url", required=True)
    promote.add_argument("--evidence-excerpt", required=True)
    promote.add_argument("--actor", required=True)
    promote.add_argument("--country")

    return parser


def normalize_argv(argv: list[str]) -> list[str]:
    """Keep legacy discovery flags working without an explicit subcommand."""
    normalized = list(argv)
    if not normalized or normalized[0].startswith("-"):
        normalized.insert(0, "discover")
    return normalized


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(normalize_argv(sys.argv[1:] if argv is None else argv))
    if args.command == "discover":
        _run_discovery(args)
    elif args.command == "review":
        _run_review(args)


if __name__ == "__main__":
    main()
