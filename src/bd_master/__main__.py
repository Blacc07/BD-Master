"""Command-line entry point for configured, persistent public RSS discovery."""
import argparse
import json

from bd_master.database.repository import SQLiteRepository
from bd_master.discovery.config import load_feeds
from bd_master.discovery.rss import RSSDiscoveryAdapter
from bd_master.models import Pipeline


def main() -> None:
    parser = argparse.ArgumentParser(description="Run BD Master public RSS discovery")
    parser.add_argument("--pipeline", choices=[p.value for p in Pipeline])
    parser.add_argument("--config", default="config/sources.toml")
    parser.add_argument("--db", default="bd_master.sqlite3", help="SQLite database path")
    parser.add_argument("--dry-run", action="store_true", help="Discover and print without persisting")
    args = parser.parse_args()
    pipeline = Pipeline(args.pipeline) if args.pipeline else None
    adapter = RSSDiscoveryAdapter(load_feeds(args.config))
    signals = adapter.discover(pipeline)
    repository = SQLiteRepository(args.db)
    inserted = 0 if args.dry_run else repository.save_signals(signals)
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


if __name__ == "__main__":
    main()
