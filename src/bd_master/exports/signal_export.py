"""CSV export for discovery signal review queues."""
import csv
from pathlib import Path


def export_signals(signals: list[dict], destination: str | Path) -> Path:
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "signal_id", "pipeline", "review_state", "source_name", "publisher",
        "title", "summary", "article_url", "feed_url", "published_at",
        "matched_terms", "observed_at", "review_notes", "company_id",
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for signal in signals:
            row = dict(signal)
            row["matched_terms"] = "; ".join(row.get("matched_terms", []))
            writer.writerow(row)
    return path
