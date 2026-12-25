"""Bounded dispatcher for optional company-specific commercial research adapters.

This stage collects provenance-complete observations for operator visibility only.
It intentionally does not persist evidence, create commercial metrics, or feed
qualification. Those actions require a separately reviewed repository workflow.
"""
from __future__ import annotations

from typing import Mapping, Sequence

from bd_master.models import Pipeline
from bd_master.sources.commercial import (
    CommercialAdapterError,
    CommercialResearchAdapter,
    validate_company_observations,
)


def collect_commercial_research(
    adapters: Sequence[CommercialResearchAdapter],
    companies: Sequence[Mapping[str, str]],
    pipelines: Sequence[Pipeline],
) -> dict:
    """Collect bounded observations, isolating provider failures per company.

    Callers are responsible for bounding the supplied company list. An adapter
    may only return observations for the exact company/pipeline requested.
    Provider errors are reported as unavailable, never as empty/zero metrics.
    """
    if not isinstance(adapters, (list, tuple)):
        raise ValueError("adapters must be a list or tuple")
    if not isinstance(companies, (list, tuple)):
        raise ValueError("companies must be a list or tuple")
    if not isinstance(pipelines, (list, tuple)):
        raise ValueError("pipelines must be a list or tuple")

    names: set[str] = set()
    for adapter in adapters:
        name = getattr(adapter, "name", None)
        if not isinstance(name, str) or not name.strip():
            raise ValueError("every commercial adapter must have a non-empty name")
        if name in names:
            raise ValueError("commercial adapter names must be unique")
        if not callable(getattr(adapter, "fetch_company_observations", None)):
            raise ValueError(f"commercial adapter {name!r} has no fetch method")
        names.add(name)

    records: list[dict] = []
    errors: list[dict] = []
    attempted = 0
    for company in companies:
        if not isinstance(company, Mapping):
            raise ValueError("each company must be a mapping")
        company_id = company.get("company_id")
        if not isinstance(company_id, str) or not company_id.strip():
            raise ValueError("each company requires a company_id")
        for pipeline in pipelines:
            if not isinstance(pipeline, Pipeline):
                raise ValueError("pipelines must contain Pipeline values")
            for adapter in adapters:
                attempted += 1
                try:
                    raw = adapter.fetch_company_observations(company, pipeline)
                    if not isinstance(raw, (list, tuple)):
                        raise CommercialAdapterError("adapter result must be a list or tuple")
                    observations = validate_company_observations(
                        raw, company_id=company_id, pipeline=pipeline,
                    )
                    records.extend({
                        **item.to_record(),
                        "adapter_name": adapter.name,
                    } for item in observations)
                except Exception as exc:
                    errors.append({
                        "company_id": company_id,
                        "pipeline": pipeline.value,
                        "adapter_name": adapter.name,
                        "status": "UNAVAILABLE",
                        "error": (
                            str(exc) if isinstance(exc, CommercialAdapterError)
                            else f"{type(exc).__name__}: provider details withheld"
                        ),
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
