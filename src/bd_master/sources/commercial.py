"""Provider-neutral contract for company-specific commercial research adapters.

Adapter observations are research inputs only. They never become qualification
evidence or commercial metrics without the existing independent review path.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
import math
import re
import unicodedata
from types import MappingProxyType
from typing import Any, Mapping, Protocol, Sequence
from urllib.parse import parse_qsl, unquote_plus, urlsplit

from bd_master.models import Pipeline


class CommercialAdapterError(ValueError):
    """A commercial adapter returned an unsafe or misattributed observation."""


MAX_OBSERVATION_PAYLOAD_BYTES = 64 * 1024
MAX_OBSERVATION_NESTING = 16
MAX_OBSERVATION_NODES = 4096
MAX_PROVENANCE_TEXT_LENGTH = 4096
MAX_COMPANY_OBSERVATIONS = 100

_SECRET_TEXT_PATTERN = re.compile(
    r"(?i)\b(?:bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"
    r"|\b(?:api[\s_-]*(?:key|token)|auth[\s_-]*token|bearer[\s_-]*token|access[\s_-]*token|"
    r"refresh[\s_-]*token|client[\s_-]*secret|private[\s_-]*key|secret[\s_-]*key|"
    r"signing[\s_-]*key|credentials?|password|token|key)"
    r"\s*[:=]\s*['\"]?[^,\s'\";]{1,}"
)
def _contains_secret_material(value: str) -> bool:
    """Detect credential-like text after Unicode compatibility normalization."""
    return bool(_SECRET_TEXT_PATTERN.search(unicodedata.normalize("NFKC", value)))


def _normalize_secret_key(value: str) -> str:
    """Normalize compatibility Unicode and separators before credential matching."""
    normalized = unicodedata.normalize("NFKC", value).casefold().strip()
    return re.sub(r"[\s_-]+", "_", normalized)


_SECRET_QUERY_KEYS = frozenset({
    "api_key", "apikey", "api_token", "apitoken", "auth_token", "authtoken",
    "bearer_token", "bearertoken", "access_token", "accesstoken",
    "refresh_token", "refreshtoken", "client_secret", "clientsecret",
    "private_key", "privatekey", "secret_key", "secretkey",
    "signing_key", "signingkey", "credential", "credentials",
    "secret", "password", "authorization", "token", "key",
})
_SECRET_URL_KEYS = _SECRET_QUERY_KEYS | {
    "signature", "sig", "oauth_signature",
    "x_amz_signature", "x_amz_credential", "x_amz_security_token",
    "x_goog_signature", "x_goog_credential",
    "se", "sp", "sv", "st", "spr", "sr", "skoid", "sktid", "skt", "ske", "sks", "skv",
}

COMMERCIAL_DIMENSIONS = MappingProxyType({
    Pipeline.MARKET_MAKING_HFT: frozenset({
        "liquidity_and_trading_activity", "market_quality_need",
        "professional_maturity", "market_expansion_activity", "ability_to_pay",
    }),
    Pipeline.CRYPTO_PAYMENTS: frozenset({
        "operational_maturity", "payment_activity", "expansion_and_adoption",
        "crypto_payment_fit", "ability_to_pay", "reported_customer_count",
    }),
})


def thaw(item: Any) -> Any:
    """Convert the immutable payload snapshot back to JSON-compatible containers."""
    if isinstance(item, Mapping):
        return {key: thaw(value) for key, value in item.items()}
    if isinstance(item, tuple):
        return [thaw(value) for value in item]
    return item


@dataclass(frozen=True, slots=True)
class CommercialObservation:
    company_id: str
    pipeline: Pipeline
    dimension: str
    value: Mapping[str, Any]
    source_name: str
    source_url: str
    excerpt: str
    observed_at: datetime
    source_group: str
    attribution_status: str = "UNVERIFIED"
    qualification_usable: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.company_id, str) or not self.company_id.strip():
            raise CommercialAdapterError("company_id is required")
        if len(self.company_id) > MAX_PROVENANCE_TEXT_LENGTH:
            raise CommercialAdapterError("company_id exceeds the provenance text limit")
        if _contains_secret_material(self.company_id):
            raise CommercialAdapterError("company_id appears to contain credential material")
        if not isinstance(self.pipeline, Pipeline):
            raise CommercialAdapterError("pipeline must be a supported Pipeline")
        if not isinstance(self.dimension, str) or not self.dimension.strip():
            raise CommercialAdapterError("dimension is required")
        if self.dimension not in COMMERCIAL_DIMENSIONS[self.pipeline]:
            raise CommercialAdapterError("dimension is not supported for the selected pipeline")
        if not isinstance(self.value, Mapping):
            raise CommercialAdapterError("value must be a structured mapping")
        if not isinstance(self.source_name, str) or not self.source_name.strip():
            raise CommercialAdapterError("source_name is required")
        if len(self.source_name) > MAX_PROVENANCE_TEXT_LENGTH:
            raise CommercialAdapterError("source_name exceeds the provenance text limit")
        if not isinstance(self.source_group, str) or not self.source_group.strip():
            raise CommercialAdapterError("source_group is required")
        if len(self.source_group) > MAX_PROVENANCE_TEXT_LENGTH:
            raise CommercialAdapterError("source_group exceeds the provenance text limit")
        if not isinstance(self.excerpt, str) or not self.excerpt.strip():
            raise CommercialAdapterError("an exact source excerpt is required")
        if len(self.excerpt) > MAX_PROVENANCE_TEXT_LENGTH:
            raise CommercialAdapterError("source excerpt exceeds the provenance text limit")
        if not isinstance(self.observed_at, datetime) or self.observed_at.tzinfo is None or self.observed_at.utcoffset() is None:
            raise CommercialAdapterError("observed_at must be timezone-aware")
        if not isinstance(self.attribution_status, str) or self.attribution_status not in {"UNVERIFIED", "REVIEW_REQUIRED"}:
            raise CommercialAdapterError("adapter attribution must remain unverified or review-required")
        if self.qualification_usable is not False:
            raise CommercialAdapterError("adapter observations must never be qualification-usable")

        if not isinstance(self.source_url, str) or len(self.source_url) > MAX_PROVENANCE_TEXT_LENGTH:
            raise CommercialAdapterError("source_url exceeds the provenance text limit")
        if any(character.isspace() or ord(character) <= 32 or ord(character) == 127 or character == "\\" for character in self.source_url):
            raise CommercialAdapterError("source_url must not contain whitespace or backslashes")
        decoded_source_url = unquote_plus(self.source_url)
        twice_decoded_source_url = unquote_plus(decoded_source_url)
        if any(
            ord(character) < 32 or ord(character) == 127 or character == "\\"
            for candidate in (decoded_source_url, twice_decoded_source_url)
            for character in candidate
        ) or re.search(r"%(?:0[0-9a-f]|1[0-9a-f]|7f|5c)", twice_decoded_source_url, re.IGNORECASE):
            raise CommercialAdapterError("source_url must not contain encoded controls or backslashes")
        try:
            parsed = urlsplit(self.source_url)
            port = parsed.port
        except (TypeError, ValueError) as exc:
            raise CommercialAdapterError("source_url must be a credential-free standard-port HTTPS URL") from exc
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or port not in (None, 443)
        ):
            raise CommercialAdapterError("source_url must be a credential-free standard-port HTTPS URL")
        decoded_parts = urlsplit(twice_decoded_source_url)
        secret_query_keys = {
            _normalize_secret_key(key)
            for component in (decoded_parts.query, decoded_parts.fragment)
            for key, _ in parse_qsl(component, keep_blank_values=True)
            if _normalize_secret_key(key) in _SECRET_URL_KEYS
        }
        if secret_query_keys:
            if (
                twice_decoded_source_url != decoded_source_url
                and secret_query_keys == {"token"}
                and _contains_secret_material(twice_decoded_source_url)
            ):
                raise CommercialAdapterError("source_url appears to contain credential material in credential query parameters or URL text")
            raise CommercialAdapterError("source_url contains credential material in credential query parameters or fragments")
        if _contains_secret_material(twice_decoded_source_url):
            raise CommercialAdapterError("source_url appears to contain credential material")
        if twice_decoded_source_url != decoded_source_url:
            raise CommercialAdapterError("source_url uses excessive percent-encoding")
        if any(
            _contains_secret_material(text)
            for text in (self.source_name, self.source_group, self.excerpt)
        ):
            raise CommercialAdapterError("provenance text appears to contain credential material")

        if len(self.dimension) > MAX_PROVENANCE_TEXT_LENGTH:
            raise CommercialAdapterError("dimension exceeds the provenance text limit")
        # Snapshot and freeze a strict JSON-compatible payload. Enforce structural
        # and byte limits before accepting provider-controlled nested data.
        node_count = 0

        def freeze(item: Any, depth: int = 0) -> Any:
            nonlocal node_count
            node_count += 1
            if node_count > MAX_OBSERVATION_NODES:
                raise CommercialAdapterError("observation payload exceeds the node limit")
            if depth > MAX_OBSERVATION_NESTING:
                raise CommercialAdapterError("observation payload exceeds the nesting limit")
            if item is None or isinstance(item, (bool, int)):
                if isinstance(item, int) and item.bit_length() > MAX_OBSERVATION_PAYLOAD_BYTES * 4:
                    raise CommercialAdapterError("observation integer exceeds the payload limit")
                return item
            if isinstance(item, str):
                if len(item) > MAX_OBSERVATION_PAYLOAD_BYTES:
                    raise CommercialAdapterError("observation string exceeds the 64 KiB limit")
                if _contains_secret_material(item):
                    raise CommercialAdapterError("observation payload appears to contain credential material")
                return item
            if isinstance(item, float):
                if not math.isfinite(item):
                    raise CommercialAdapterError("observation values must be finite")
                return item
            if isinstance(item, Mapping):
                frozen: dict[str, Any] = {}
                for key, nested in item.items():
                    if not isinstance(key, str):
                        raise CommercialAdapterError("observation mapping keys must be strings")
                    if len(key) > MAX_OBSERVATION_PAYLOAD_BYTES:
                        raise CommercialAdapterError("observation mapping key exceeds the 64 KiB limit")
                    if _normalize_secret_key(key) in _SECRET_QUERY_KEYS:
                        raise CommercialAdapterError("observation payload must not contain credential fields")
                    if _contains_secret_material(key):
                        raise CommercialAdapterError("observation payload field name contains credential material")
                    frozen[key] = freeze(nested, depth + 1)
                return MappingProxyType(frozen)
            if isinstance(item, (list, tuple)):
                return tuple(freeze(nested, depth + 1) for nested in item)
            raise CommercialAdapterError("observation values must contain only JSON-compatible data")

        frozen_value = freeze(self.value)
        try:
            payload_size = len(json.dumps(
                thaw(frozen_value), ensure_ascii=False, allow_nan=False,
                separators=(",", ":"),
            ).encode("utf-8"))
        except (TypeError, ValueError, UnicodeEncodeError) as exc:
            raise CommercialAdapterError("observation payload is not valid UTF-8 JSON") from exc
        if payload_size > MAX_OBSERVATION_PAYLOAD_BYTES:
            raise CommercialAdapterError("observation payload exceeds the 64 KiB limit")
        object.__setattr__(self, "value", frozen_value)

    def to_record(self) -> dict[str, Any]:
        """Return a serializable research record with an explicit safety boundary."""
        return {
            "record_type": "COMMERCIAL_RESEARCH_OBSERVATION",
            "company_id": self.company_id,
            "pipeline": self.pipeline.value,
            "dimension": self.dimension,
            "value": thaw(self.value),
            "source_name": self.source_name,
            "source_url": self.source_url,
            "excerpt": self.excerpt,
            "observed_at": self.observed_at.isoformat(),
            "source_group": self.source_group,
            "attribution_status": self.attribution_status,
            "qualification_usable": False,
            "qualification_effect": "NONE",
        }


class CommercialResearchAdapter(Protocol):
    """Read-only adapter contract for company-specific commercial observations."""

    name: str

    def fetch_company_observations(
        self, company: Mapping[str, str], pipeline: Pipeline,
    ) -> Sequence[CommercialObservation]:
        """Return provenance-complete, non-qualifying observations for one company."""
        ...


def validate_company_observations(
    observations: Sequence[CommercialObservation],
    *,
    company_id: str,
    pipeline: Pipeline,
) -> list[CommercialObservation]:
    """Fail closed on cross-company/pipeline data and duplicate source dimensions."""
    if not isinstance(observations, (list, tuple)):
        raise CommercialAdapterError("adapter observations must be a list or tuple")
    if not isinstance(company_id, str) or not company_id.strip():
        raise CommercialAdapterError("company_id is required")
    if len(company_id) > MAX_PROVENANCE_TEXT_LENGTH:
        raise CommercialAdapterError("company_id exceeds the provenance text limit")
    if _contains_secret_material(company_id):
        raise CommercialAdapterError("company_id appears to contain credential material")
    if not isinstance(pipeline, Pipeline):
        raise CommercialAdapterError("pipeline must be a supported Pipeline")
    if len(observations) > MAX_COMPANY_OBSERVATIONS:
        raise CommercialAdapterError("adapter returned more than 100 observations for one company")
    validated: list[CommercialObservation] = []
    seen: set[tuple[str, str, str]] = set()
    for item in observations:
        if not isinstance(item, CommercialObservation):
            raise CommercialAdapterError("adapter returned an unsupported observation type")
        if item.company_id != company_id:
            raise CommercialAdapterError("adapter returned an observation for a different company")
        if item.pipeline is not pipeline:
            raise CommercialAdapterError("adapter returned an observation for a different pipeline")
        key = (item.dimension, item.source_url, item.source_group)
        if key in seen:
            raise CommercialAdapterError("adapter returned a duplicate dimension/source observation")
        seen.add(key)
        validated.append(item)
    return validated
