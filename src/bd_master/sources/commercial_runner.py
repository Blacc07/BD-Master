"""Bounded dispatcher for optional company-specific commercial research adapters.

This stage collects provenance-complete observations for operator visibility only.
It intentionally does not persist evidence, create commercial metrics, or feed
qualification. Those actions require a separately reviewed repository workflow.
"""
from __future__ import annotations

import re
from types import MappingProxyType
from typing import Mapping, Sequence
from urllib.parse import parse_qsl, unquote_plus, urlsplit

from bd_master.models import Pipeline
from bd_master.sources.commercial import (
    CommercialAdapterError,
    CommercialResearchAdapter,
    validate_company_observations,
)


MAX_COMMERCIAL_ADAPTERS = 10
MAX_COMMERCIAL_COMPANIES = 50
MAX_COMMERCIAL_PROVIDER_CALLS = 1000
MAX_COMMERCIAL_OBSERVATIONS_PER_CALL = 100
MAX_COMMERCIAL_OBSERVATIONS = 1000
_COMPANY_WEBSITE_SECRET_KEYS = frozenset({"api_key", "apikey", "api_token", "auth_token", "bearer_token", "access_token", "refresh_token", "client_secret", "private_key", "secret_key", "signing_key", "credential", "credentials", "secret", "password", "authorization", "token", "key"})
_COMPANY_WEBSITE_SECRET_PATTERN = re.compile(
    r"(?i)\b(?:bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"
    r"|\b(?:api[_-]?(?:key|token)|auth[_-]?token|bearer[_-]?token|access[_-]?token|"
    r"refresh[_-]?token|client[_-]?secret|private[_-]?key|secret[_-]?key|"
    r"signing[_-]?key|credentials?|password)"
    r"\s*[:=]\s*['\"]?[^,\s'\";]{6,}"
)


def collect_commercial_research(
    adapters: Sequence[CommercialResearchAdapter],
    companies: Sequence[Mapping[str, str]],
    pipelines: Sequence[Pipeline],
) -> dict:
    """Collect bounded observations, isolating provider failures per company.

    The dispatcher enforces hard fan-out limits and exposes only minimal company
    identity fields. An adapter may only return observations for the exact
    company/pipeline requested.
    Provider errors are reported as unavailable, never as empty/zero metrics.
    """
    if not isinstance(adapters, (list, tuple)):
        raise ValueError("adapters must be a list or tuple")
    if not isinstance(companies, (list, tuple)):
        raise ValueError("companies must be a list or tuple")
    if not isinstance(pipelines, (list, tuple)):
        raise ValueError("pipelines must be a list or tuple")
    if len(adapters) > MAX_COMMERCIAL_ADAPTERS:
        raise ValueError(f"at most {MAX_COMMERCIAL_ADAPTERS} commercial adapters are allowed")
    if len(companies) > MAX_COMMERCIAL_COMPANIES:
        raise ValueError(f"at most {MAX_COMMERCIAL_COMPANIES} companies are allowed")
    if not pipelines or len(pipelines) > len(Pipeline):
        raise ValueError("pipelines must contain one or more supported Pipeline values")
    if any(not isinstance(item, Pipeline) for item in pipelines):
        raise ValueError("pipelines must contain Pipeline values")
    if len(set(pipelines)) != len(pipelines):
        raise ValueError("pipelines must not contain duplicates")
    if len(companies) * len(pipelines) * len(adapters) > MAX_COMMERCIAL_PROVIDER_CALLS:
        raise ValueError("commercial provider call budget exceeded")

    names: set[str] = set()
    validated_adapters: list[tuple[str, object]] = []
    for adapter in adapters:
        name = getattr(adapter, "name", None)
        if not isinstance(name, str) or not name.strip():
            raise ValueError("every commercial adapter must have a non-empty name")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", name):
            raise ValueError("commercial adapter names must be safe 1-64 character identifiers")
        if name in names:
            raise ValueError("commercial adapter names must be unique")
        fetch_observations = getattr(adapter, "fetch_company_observations", None)
        if not callable(fetch_observations):
            raise ValueError(f"commercial adapter {name!r} has no fetch method")
        names.add(name)
        validated_adapters.append((adapter, name, fetch_observations))

    safe_companies: list[Mapping[str, str]] = []
    seen_company_ids: set[str] = set()
    for company in companies:
        if not isinstance(company, Mapping):
            raise ValueError("each company must be a mapping")
        company_id = company.get("company_id")
        if not isinstance(company_id, str) or not company_id.strip() or len(company_id) > 4096:
            raise ValueError("each company requires a valid company_id")
        if company_id in seen_company_ids:
            raise ValueError("company IDs must be unique")
        seen_company_ids.add(company_id)
        safe_company: dict[str, str] = {"company_id": company_id}
        for field in ("name", "website"):
            value = company.get(field)
            if value is not None:
                if not isinstance(value, str) or not value.strip() or len(value) > 4096:
                    raise ValueError(f"company {field} must be a non-empty string of at most 4096 characters")
                if field == "website":
                    decoded_website = unquote_plus(value)
                    if any(
                        ord(character) < 32 or ord(character) == 127 or character == "\\\\"
                        for character in decoded_website
                    ):
                        raise ValueError("company website must not contain encoded controls or backslashes")
                    if _COMPANY_WEBSITE_SECRET_PATTERN.search(decoded_website):
                        raise ValueError("company website appears to contain credential material")
                    if any(character.isspace() or ord(character) <= 32 or ord(character) == 127 or character == "\\" for character in value):
                        raise ValueError("company website must not contain whitespace or backslashes")
                    try:
                        parsed_website = urlsplit(value)
                        website_port = parsed_website.port
                    except ValueError as exc:
                        raise ValueError("company website must be a credential-free standard-port HTTPS URL") from exc
                    if (
                        parsed_website.scheme != "https"
                        or not parsed_website.hostname
                        or parsed_website.username is not None
                        or parsed_website.password is not None
                        or website_port not in (None, 443)
                    ):
                        raise ValueError("company website must be a credential-free standard-port HTTPS URL")
                    if any(
                        re.sub(r"[\s-]+", "_", key.strip().lower()) in _COMPANY_WEBSITE_SECRET_KEYS
                        for component in (parsed_website.query, parsed_website.fragment)
                        for key, _ in parse_qsl(component, keep_blank_values=True)
                    ):
                        raise ValueError("company website must not contain credential parameters")
                safe_company[field] = value
        # Do not pass repository records, credentials, or arbitrary metadata to
        # third-party adapters. Expose only the minimal company identity surface.
        safe_companies.append(MappingProxyType(safe_company))

    records: list[dict] = []
    errors: list[dict] = []
    attempted = 0
    for company in safe_companies:
        company_id = company["company_id"]
        for pipeline in pipelines:
            for adapter_name, fetch_observations in validated_adapters:
                attempted += 1
                try:
                    raw = fetch_observations(company, pipeline)
                except Exception as exc:
                    # Exception messages are provider-controlled, even when a
                    # provider raises our public exception class deliberately.
                    errors.append({
                        "company_id": company_id,
                        "pipeline": pipeline.value,
                        "adapter_name": adapter_name,
                        "status": "UNAVAILABLE",
                        "error": f"{type(exc).__name__}: provider details withheld",
                    })
                    continue

                try:
                    if not isinstance(raw, (list, tuple)):
                        raise CommercialAdapterError("adapter result must be a list or tuple")
                    if len(raw) > MAX_COMMERCIAL_OBSERVATIONS_PER_CALL:
                        raise CommercialAdapterError(
                            f"adapter returned more than {MAX_COMMERCIAL_OBSERVATIONS_PER_CALL} observations"
                        )
                    observations = validate_company_observations(
                        raw, company_id=company_id, pipeline=pipeline,
                    )
                    new_records = [{
                        **item.to_record(),
                        "adapter_name": adapter_name,
                    } for item in observations]
                    if len(records) + len(new_records) > MAX_COMMERCIAL_OBSERVATIONS:
                        raise CommercialAdapterError("commercial observation budget exceeded")
                    records.extend(new_records)
                except CommercialAdapterError as exc:
                    errors.append({
                        "company_id": company_id,
                        "pipeline": pipeline.value,
                        "adapter_name": adapter_name,
                        "status": "UNAVAILABLE",
                        "error": str(exc),
                    })
                except Exception as exc:
                    errors.append({
                        "company_id": company_id,
                        "pipeline": pipeline.value,
                        "adapter_name": adapter_name,
                        "status": "UNAVAILABLE",
                        "error": f"{type(exc).__name__}: provider details withheld",
                    })

    return {
        "status": (
            "NOT_CONFIGURED" if not adapters else
            "COMPLETED_WITH_ERRORS" if errors else "COMPLETED"
        ),
        "attempted_provider_calls": attempted,
        "observation_count": len(records),
        "observations": records,
        "errors": errors,
        "qualification_usable": False,
        "persisted": False,
        "qualification_effect": "NONE",
    }
