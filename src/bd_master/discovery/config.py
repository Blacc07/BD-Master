"""Load and strictly validate explicitly configured RSS feeds from TOML."""
from __future__ import annotations

from pathlib import Path
import tomllib

from bd_master.discovery.rss import RSSFeedConfig
from bd_master.models import Pipeline

_ALLOWED_FEED_KEYS = {"name", "url", "pipeline", "terms", "enabled", "max_items"}
_REQUIRED_FEED_KEYS = {"name", "url", "pipeline", "terms"}


def load_feeds(path: str | Path) -> tuple[RSSFeedConfig, ...]:
    with Path(path).open("rb") as handle:
        data = tomllib.load(handle)

    raw_feeds = data.get("feeds", [])
    if not isinstance(raw_feeds, list):
        raise ValueError("Feed configuration must contain an array of feed tables")

    feeds: list[RSSFeedConfig] = []
    for index, item in enumerate(raw_feeds):
        if not isinstance(item, dict):
            raise ValueError(f"Feed entry {index + 1} must be a table")
        unknown = set(item) - _ALLOWED_FEED_KEYS
        missing = _REQUIRED_FEED_KEYS - set(item)
        if unknown:
            raise ValueError(
                f"Feed entry {index + 1} contains unknown keys: {', '.join(sorted(unknown))}"
            )
        if missing:
            raise ValueError(
                f"Feed entry {index + 1} is missing required keys: {', '.join(sorted(missing))}"
            )

        name = item["name"]
        url = item["url"]
        pipeline_value = item["pipeline"]
        terms = item["terms"]
        enabled = item.get("enabled", True)
        max_items = item.get("max_items", 50)

        if not isinstance(name, str) or not isinstance(url, str):
            raise ValueError(f"Feed entry {index + 1} name and URL must be strings")
        if not isinstance(pipeline_value, str):
            raise ValueError(f"Feed entry {index + 1} pipeline must be a string")
        if not isinstance(terms, list) or any(not isinstance(term, str) for term in terms):
            raise ValueError(f"Feed entry {index + 1} terms must be an array of strings")
        if not isinstance(enabled, bool):
            raise ValueError(f"Feed entry {index + 1} enabled must be a boolean")
        if isinstance(max_items, bool) or not isinstance(max_items, int):
            raise ValueError(f"Feed entry {index + 1} max_items must be an integer")

        try:
            pipeline = Pipeline(pipeline_value)
        except ValueError as exc:
            raise ValueError(f"Feed entry {index + 1} has an unsupported pipeline") from exc

        feeds.append(
            RSSFeedConfig(
                name=name,
                url=url,
                pipeline=pipeline,
                terms=tuple(terms),
                enabled=enabled,
                max_items=max_items,
            )
        )
    return tuple(feeds)
