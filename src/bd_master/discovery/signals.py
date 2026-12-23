"""Discovery signals are leads for research, not qualified company records."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from bd_master.models import Pipeline


@dataclass(frozen=True, slots=True)
class DiscoverySignal:
    pipeline: Pipeline
    source_name: str
    feed_url: str
    article_url: str
    title: str
    summary: str
    publisher: str | None
    published_at: str | None
    matched_terms: tuple[str, ...]
    observed_at: datetime

    @property
    def signal_id(self) -> str:
        key = "|".join((self.pipeline.value, self.article_url))
        return sha256(key.encode("utf-8")).hexdigest()

    @property
    def excerpt(self) -> str:
        return self.summary or self.title
