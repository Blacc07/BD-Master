#!/usr/bin/env python3
"""Read-only Telegram bot/channel preflight for the production workflow."""
from __future__ import annotations

import json
import sys

from bd_master.telegram_delivery import validate_telegram_destination


def main() -> int:
    try:
        result = validate_telegram_destination()
    except Exception as exc:
        # The library intentionally redacts the bot token and does not include
        # the configured chat ID in diagnostics.
        print(json.dumps({
            "status": "FAILED",
            "stage": "TELEGRAM_PREFLIGHT",
            "error_type": type(exc).__name__,
            "error": str(exc),
            "message_sent": False,
        }, sort_keys=True))
        return 1
    print(json.dumps({
        "status": result["status"],
        "stage": "TELEGRAM_PREFLIGHT",
        "bot_username": result.get("bot_username"),
        "chat_type": result.get("chat_type"),
        "bot_chat_status": result.get("bot_chat_status"),
        "can_post_messages": result.get("can_post_messages"),
        "message_sent": False,
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
