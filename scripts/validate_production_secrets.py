#!/usr/bin/env python3
"""Fail closed before discovery when production secrets are missing or unsafe."""
from __future__ import annotations

import os
import sys
from collections.abc import Mapping

SECRET_NAMES = (
    "BD_MASTER_PRODUCTION_STATE_KEY",
    "BD_MASTER_REPORT_ENCRYPTION_KEY",
)
MINIMUM_SECRET_BYTES = 32
REQUIRED_DELIVERY_SECRET_NAMES = (
    "BD_MASTER_TELEGRAM_BOT_TOKEN",
    "BD_MASTER_TELEGRAM_CHAT_ID",
)


def validate_production_secrets(environment: Mapping[str, str]) -> None:
    """Validate presence, strength, single-line format and key separation."""
    values: list[str] = []
    for name in SECRET_NAMES:
        value = environment.get(name, "")
        if not value:
            raise ValueError(f"Required production environment secret is missing: {name}")
        if "\n" in value or "\r" in value or "\x00" in value:
            raise ValueError(f"Production environment secret must be a single line: {name}")
        encoded = value.encode("utf-8")
        if len(encoded) < MINIMUM_SECRET_BYTES:
            raise ValueError(
                f"Production environment secret must contain at least "
                f"{MINIMUM_SECRET_BYTES} bytes: {name}"
            )
        # Length alone accepts values such as 32 repeated characters. This
        # inexpensive guard rejects obvious low-diversity and short-period
        # values without pretending to estimate cryptographic entropy.
        if len(set(encoded)) < 12 or any(
            len(encoded) % period == 0
            and encoded == encoded[:period] * (len(encoded) // period)
            for period in range(1, min(17, len(encoded)))
        ):
            raise ValueError(
                f"Production environment secret has an obviously weak "
                f"repeating pattern or insufficient character diversity: {name}"
            )
        values.append(value)

    if len(set(values)) != len(SECRET_NAMES):
        raise ValueError("State and report encryption secrets must be two distinct values.")

    for name in REQUIRED_DELIVERY_SECRET_NAMES:
        value = environment.get(name, "")
        if not value:
            raise ValueError(f"Required Telegram delivery secret is missing: {name}")
        if value != value.strip() or any(char.isspace() for char in value) or "\\x00" in value:
            raise ValueError(f"Telegram delivery secret must be a non-empty single token: {name}")
    bot_token = environment[REQUIRED_DELIVERY_SECRET_NAMES[0]]
    if len(bot_token) < 20:
        raise ValueError("Telegram bot token appears too short; check the configured secret.")


def main() -> int:
    try:
        validate_production_secrets(os.environ)
    except ValueError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1
    print("Production secret preflight passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
