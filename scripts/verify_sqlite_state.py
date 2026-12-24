#!/usr/bin/env python3
"""Verify a BD Master SQLite database without modifying it."""
from __future__ import annotations

import argparse
import json
import sys

from bd_master.database.integrity import verify_sqlite_state


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", help="Path to the SQLite database")
    args = parser.parse_args()
    try:
        result = verify_sqlite_state(args.database)
    except (OSError, ValueError) as exc:
        print(json.dumps({"status": "FAIL", "error": str(exc)}, indent=2))
        return 1
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
