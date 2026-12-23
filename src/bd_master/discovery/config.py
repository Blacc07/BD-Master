"""Load explicitly configured RSS feeds from TOML."""
from pathlib import Path
import tomllib
from bd_master.discovery.rss import RSSFeedConfig
from bd_master.models import Pipeline


def load_feeds(path: str | Path) -> tuple[RSSFeedConfig, ...]:
    with Path(path).open("rb") as handle:
        data = tomllib.load(handle)
    feeds = []
    for item in data.get("feeds", []):
        feeds.append(RSSFeedConfig(
            name=item["name"],
            url=item["url"],
            pipeline=Pipeline(item["pipeline"]),
            terms=tuple(item["terms"]),
            enabled=bool(item.get("enabled", True)),
            max_items=int(item.get("max_items", 50)),
        ))
    return tuple(feeds)
