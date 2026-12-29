"""One-time two-person bootstrap of the first reviewer administrators.

Both access tokens must be Entra v2 tokens satisfying the same tenant, client,
app-role, and authentication-context policy as the reviewer API. Tokens are
read with no-echo terminal prompts, never environment variables or command-line
arguments. Run only from the protected application host.
"""
from __future__ import annotations

import getpass
import json
import os
import sys

from bd_master.auth.bootstrap import bootstrap_initial_reviewers
from bd_master.auth.entra import EntraReviewerAuthenticator, EntraReviewerConfig
from bd_master.database.paths import validate_protected_database_path
from bd_master.database.repository import SQLiteRepository


def main():
    database_path = os.environ.get("BD_MASTER_DB_PATH", "").strip()
    if not database_path:
        raise SystemExit("BD_MASTER_DB_PATH is required")
    try:
        database_path = validate_protected_database_path(database_path)
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from None
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise SystemExit("Reviewer bootstrap requires an interactive terminal for no-echo token entry")
    first_token = getpass.getpass("First bootstrap administrator access token: ").strip()
    second_token = getpass.getpass("Second bootstrap administrator access token: ").strip()
    if not first_token or not second_token:
        raise SystemExit("Two separately authenticated bootstrap access tokens are required")
    bootstrap_role = os.environ.get("BD_REVIEW_ENTRA_BOOTSTRAP_REQUIRED_APP_ROLE", "").strip()
    if not bootstrap_role:
        raise SystemExit("BD_REVIEW_ENTRA_BOOTSTRAP_REQUIRED_APP_ROLE must name the dedicated bootstrap app role")
    bootstrap_env = dict(os.environ)
    bootstrap_env["BD_REVIEW_ENTRA_REQUIRED_APP_ROLE"] = bootstrap_role
    config = EntraReviewerConfig.from_env(bootstrap_env)
    authenticator = EntraReviewerAuthenticator(config)
    first = authenticator.authenticate(first_token)
    second = authenticator.authenticate(second_token)
    result = bootstrap_initial_reviewers(SQLiteRepository(database_path), first, second)
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
