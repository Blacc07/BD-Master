"""CSV export for evidence-linked commercial-intelligence candidate briefs."""
from __future__ import annotations

import csv
from pathlib import Path


FIELDS = (
    "company_id", "company_name", "official_website", "service_id", "opportunity_type",
    "buying_intent_class", "procurement_status", "procurement_title", "buyer_entity",
    "requested_deliverables", "budget_amount", "budget_currency", "budget_status",
    "submission_deadline", "decision_makers", "decision_maker_profiles", "decision_maker_role_history",
    "other_people_candidates", "other_people_profiles", "other_people_role_history", "public_contact_channels",
    "existing_providers", "commercial_signals",
    "source_url", "supporting_excerpt", "publication_date", "last_verified_at",
    "review_status", "qualification_effect", "outreach_sent",
)


def export_commercial_intelligence_brief(repository, company_id: str, destination: str | Path) -> dict:
    """Write one row per procurement/service candidate; never overwrite an existing export."""
    company = repository.get_company(company_id)
    people = repository.list_person_relationship_candidates(company_id)
    channels = repository.list_contact_channel_candidates(company_id)
    procurements = repository.list_procurement_candidates(company_id)
    signals = repository.list_commercial_signal_candidates(company_id)
    providers = repository.list_provider_relationship_candidates(company_id)

    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)

    def people_for(service_id, opportunity_type=None):
        selected = [
            item for item in people if item["service_id"] == service_id
            and (opportunity_type is None or item["relationship"].get("opportunity_type") == opportunity_type)
        ]
        decision = [item for item in selected if item["role_category"] == "decision_maker"]
        others = [item for item in selected if item["role_category"] != "decision_maker"]
        def profiles(items):
            values = []
            for item in items:
                relationship = item.get("relationship", {})
                for url in relationship.get("profile_urls", []):
                    if url not in values:
                        values.append(url)
            return "; ".join(values)

        def role_history(items):
            values = []
            for item in items:
                relationship = item.get("relationship", {})
                profile_urls = relationship.get("profile_urls", [])
                identity_key = (
                    "profile:" + profile_urls[0]
                    if profile_urls else "candidate:" + item["person_key"]
                )
                positions = repository.list_person_position_history(identity_key)
                for position in positions:
                    start = position.get("role_start_date") or "start unknown"
                    end = position.get("role_end_date") or "end unknown"
                    values.append(
                        f'{position["company_name"]}: {position["role_title"]} '
                        f'[{position["role_status"]}; {start} to {end}] '
                        f'({position["source_url"]})'
                    )
            return "; ".join(dict.fromkeys(values))

        return (
            "; ".join(f'{item["full_name"]} — {item["observed_title"]} ({item["role_status"]})'
                      for item in decision),
            profiles(decision),
            role_history(decision),
            "; ".join(f'{item["full_name"]} — {item["observed_title"]}'
                      for item in others),
            profiles(others),
            role_history(others),
        )

    rows = []
    for procurement in procurements:
        service_id = procurement["service_id"]
        opportunity_type = procurement["procurement"].get("opportunity_type")
        decision, decision_profiles, decision_history, others, other_profiles, other_history = people_for(service_id, opportunity_type)
        service_channels = [
            item for item in channels
            if item.get("relationship_id") is None
            or any(person["relationship_id"] == item.get("relationship_id")
                   for person in people if person["service_id"] == service_id)
        ]
        service_providers = [item for item in providers if item["service_id"] == service_id]
        service_signals = [item for item in signals if item["service_id"] == service_id]
        rows.append({
            "company_id": company_id,
            "company_name": company["name"],
            "official_website": company["website"],
            "service_id": service_id,
            "opportunity_type": opportunity_type or "",
            "buying_intent_class": procurement["buying_intent_class"],
            "procurement_status": procurement["procurement_status"],
            "procurement_title": procurement["procurement_title"],
            "buyer_entity": procurement.get("buyer_entity") or "",
            "requested_deliverables": procurement.get("requested_deliverables") or "",
            "budget_amount": procurement.get("budget_amount") or "",
            "budget_currency": procurement.get("budget_currency") or "",
            "budget_status": procurement.get("budget_status") or "",
            "submission_deadline": procurement.get("submission_deadline") or "",
            "decision_makers": decision,
            "decision_maker_profiles": decision_profiles,
            "decision_maker_role_history": decision_history,
            "other_people_candidates": others,
            "other_people_profiles": other_profiles,
            "other_people_role_history": other_history,
            "public_contact_channels": "; ".join(
                f'{item["channel_type"]}: {item["channel_value"]} [{item["verification_status"]}]'
                for item in service_channels
            ),
            "existing_providers": "; ".join(
                f'{item["provider_name"]} — {item["agreement_status"]}'
                for item in service_providers
            ),
            "commercial_signals": "; ".join(
                f'{item["signal_type"]}: {item["interpretation"]}'
                for item in service_signals
            ),
            "source_url": procurement["source_url"],
            "supporting_excerpt": procurement["supporting_excerpt"],
            "publication_date": procurement.get("publication_date") or "",
            "last_verified_at": procurement["last_verified_at"],
            "review_status": procurement["review_status"],
            "qualification_effect": procurement["qualification_effect"],
            "outreach_sent": "false",
        })

    if not rows:
        service_ids = sorted({item["service_id"] for item in people + signals + providers})
        if not service_ids:
            service_ids = ["hft-market-making", "cex-dex-liquidity-management",
                           "crypto-payment-infrastructure"]
        for service_id in service_ids:
            decision, decision_profiles, decision_history, others, other_profiles, other_history = people_for(service_id)
            rows.append({
                "company_id": company_id, "company_name": company["name"],
                "official_website": company["website"], "service_id": service_id,
                "decision_makers": decision, "decision_maker_profiles": decision_profiles,
                "decision_maker_role_history": decision_history,
                "other_people_candidates": others, "other_people_profiles": other_profiles,
                "other_people_role_history": other_history,
                "public_contact_channels": "; ".join(
                    f'{item["channel_type"]}: {item["channel_value"]} [{item["verification_status"]}]'
                    for item in channels
                ),
                "existing_providers": "; ".join(
                    f'{item["provider_name"]} — {item["agreement_status"]}'
                    for item in providers if item["service_id"] == service_id
                ),
                "commercial_signals": "; ".join(
                    f'{item["signal_type"]}: {item["interpretation"]}'
                    for item in signals if item["service_id"] == service_id
                ),
                "review_status": "UNREVIEWED",
                "qualification_effect": "NONE",
                "outreach_sent": "false",
            })

    with path.open("x", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return {
        "path": str(path),
        "rows_written": len(rows),
        "company_id": company_id,
        "outreach_sent": False,
        "qualification_effect": "NONE",
    }
