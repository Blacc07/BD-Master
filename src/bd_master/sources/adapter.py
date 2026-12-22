"""Interfaces for future compliant discovery adapters."""
from typing import Protocol, Iterable
from bd_master.models import Company, Pipeline


class DiscoveryAdapter(Protocol):
    name: str
    pipeline: Pipeline

    def discover(self) -> Iterable[Company]:
        """Return source-attributed candidates; obey source terms and rate limits."""
        ...


class StaticAdapter:
    """Deterministic adapter for tests and manually curated source-backed candidates."""
    def __init__(self, name: str, pipeline: Pipeline, candidates: Iterable[Company]):
        self.name = name
        self.pipeline = pipeline
        self._candidates = tuple(candidates)

    def discover(self) -> Iterable[Company]:
        return iter(self._candidates)
