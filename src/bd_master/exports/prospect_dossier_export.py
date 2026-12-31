"""Export unqualified multi-chain prospect dossiers as JSON Lines."""
from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

def _json_default(value: Any) -> str:
    """Preserve Decimal precision in JSONL without accepting arbitrary objects."""
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"Object of type {value.__class__.__name__} is not JSON serializable")


def export_prospect_dossiers(research_result: dict[str, Any], destination: str | Path) -> Path:
    """Write only complete research dossiers; never label them qualified leads."""
    if not isinstance(research_result, dict) or research_result.get("record_type") != "MULTICHAIN_TOKEN_RESEARCH_REVIEW_QUEUE":
        raise ValueError("expected a multi-chain token research review queue")
    candidates = research_result.get("candidates")
    if not isinstance(candidates, list):
        raise ValueError("research queue candidates must be a list")
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for item in candidates:
            if not isinstance(item, dict):
                continue
            dossier = item.get("prospect_dossier")
            if not isinstance(dossier, dict) or dossier.get("record_type") != "BD_MASTER_PROSPECT_RESEARCH_DOSSIER":
                continue
            if dossier.get("qualification_usable") is not False or dossier.get("lead_status") != "RESEARCH_ONLY_REVIEW_REQUIRED":
                raise ValueError("dossier must remain explicitly unqualified and review-only")
            handle.write(json.dumps(dossier, ensure_ascii=False, sort_keys=True, default=_json_default) + "\n")
    return path
