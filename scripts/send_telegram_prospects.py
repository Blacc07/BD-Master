"""Send token-project prospect reports to the configured owner Telegram chat."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from bd_master.telegram_delivery import deliver_prospect_report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    try:
        report = json.loads(Path(args.report).read_text(encoding="utf-8"))
        if isinstance(report, dict) and report.get("record_type") != "TOKEN_PROJECT_PROSPECT_RESEARCH":
            report = report.get("token_project_prospect_research")
        result = deliver_prospect_report(report)
        Path(args.output).write_text(json.dumps(result, sort_keys=True) + "\\n", encoding="utf-8")
    except Exception as exc:
        # Never print exception text; Telegram request URLs contain the bot token.
        failure = {"status": "FAILED", "error_type": type(exc).__name__}
        if isinstance(exc, RuntimeError):
            failure["error"] = str(exc)
        print(json.dumps(failure, sort_keys=True))
        return 1
    print(json.dumps({
        "status": result["status"],
        "prospects_found": result["prospects_found"],
        "messages_sent": result["messages_sent"],
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
