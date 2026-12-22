"""Command-line entry point for configured discovery runs."""
import argparse
import json
from pathlib import Path
from bd_master.discovery.config import load_feeds
from bd_master.discovery.rss import RSSDiscoveryAdapter
from bd_master.models import Pipeline


def main() -> None:
    parser = argparse.ArgumentParser(description="Run BD Master public RSS discovery")
    parser.add_argument("--pipeline", choices=[p.value for p in Pipeline])
    parser.add_argument("--config", default="config/sources.toml")
    args = parser.parse_args()
    pipeline = Pipeline(args.pipeline) if args.pipeline else None
    adapter = RSSDiscoveryAdapter(load_feeds(args.config))
    signals = adapter.discover(pipeline)
    print(json.dumps([
        {
            "signal_id": s.signal_id,
            "pipeline": s.pipeline.value,
            "source_name": s.source_name,
            "publisher": s.publisher,
            "title": s.title,
            "summary": s.summary,
            "article_url": s.article_url,
            "feed_url": s.feed_url,
            "published_at": s.published_at,
            "matched_terms": list(s.matched_terms),
            "observed_at": s.observed_at.isoformat(),
            "qualification": "NOT_QUALIFIED_REQUIRES_COMPANY_RESEARCH",
        } for s in signals
    ], indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
