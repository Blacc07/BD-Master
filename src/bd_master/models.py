"""Core domain models. Keep evidence and decisions explicit and serializable."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any
from uuid import uuid4


class Pipeline(StrEnum):
    MARKET_MAKING_HFT = "market_making_hft"
    CRYPTO_PAYMENTS = "crypto_payments"


class DecisionStatus(StrEnum):
    QUALIFIED = "QUALIFIED"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    REJECTED = "REJECTED"
    MONITOR = "MONITOR"
    DUPLICATE = "DUPLICATE"


@dataclass(frozen=True, slots=True)
class Evidence:
    source_name: str
    source_url: str
    claim: str
    excerpt: str
    observed_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    confidence: float = 0.5

    def __post_init__(self) -> None:
        if not self.source_name.strip() or not self.source_url.startswith(("https://", "http://")):
            raise ValueError("Evidence requires a source name and absolute HTTP(S) URL")
        if not self.claim.strip() or not self.excerpt.strip():
            raise ValueError("Evidence claim and excerpt cannot be empty")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("Evidence confidence must be between 0 and 1")


@dataclass(slots=True)
class Contact:
    full_name: str
    role: str
    source_url: str
    publicly_listed: bool = True
    email: str | None = None

    def __post_init__(self) -> None:
        if not self.full_name.strip() or not self.role.strip():
            raise ValueError("Contact name and role must be explicitly known")
        if not self.source_url.startswith(("https://", "http://")):
            raise ValueError("Contact must have a source URL")


@dataclass(slots=True)
class Opportunity:
    pipeline: Pipeline
    evidence: list[Evidence] = field(default_factory=list)
    status: DecisionStatus = DecisionStatus.REVIEW_REQUIRED
    score: float = 0.0
    reasons: list[str] = field(default_factory=list)


@dataclass(slots=True)
class Company:
    name: str
    website: str
    company_id: str = field(default_factory=lambda: str(uuid4()))
    country: str | None = None
    evidence: list[Evidence] = field(default_factory=list)
    contacts: list[Contact] = field(default_factory=list)
    opportunities: list[Opportunity] = field(default_factory=list)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("Company name is required")
        if not self.website.startswith(("https://", "http://")):
            raise ValueError("Company website must be an absolute HTTP(S) URL")


@dataclass(frozen=True, slots=True)
class AuditEvent:
    entity_id: str
    action: str
    actor: str
    details: dict[str, Any] = field(default_factory=dict)
    occurred_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
