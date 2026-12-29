"""Fail CI when workflows use mutable external GitHub Action references."""
from __future__ import annotations

import re
import sys
from pathlib import Path


USES_PATTERN = re.compile(r"^\s*(?:-\s*)?uses:\s*([^\s#]+)", re.MULTILINE)
IMMUTABLE_COMMIT = re.compile(r"^[0-9a-f]{40}$")


def find_workflow_violations(workflow_root: Path) -> list[str]:
    """Return violations for external actions not pinned to full commit SHAs."""
    violations: list[str] = []
    for workflow in sorted(workflow_root.glob("*.yml")):
        text = workflow.read_text(encoding="utf-8")
        for action in USES_PATTERN.findall(text):
            # Local composite actions are pinned by the checked-out commit.
            if action.startswith("./"):
                continue
            if "@" not in action:
                violations.append(f"{workflow}: external action is not pinned: {action}")
                continue
            name, version = action.rsplit("@", 1)
            if not IMMUTABLE_COMMIT.fullmatch(version):
                violations.append(
                    f"{workflow}: {name} must be pinned to a full 40-character commit SHA, not {version}"
                )
    return violations


def main() -> int:
    violations = find_workflow_violations(Path(".github/workflows"))
    if violations:
        print("\n".join(violations), file=sys.stderr)
        return 1
    print("GitHub Actions supply-chain policy passed: all external actions use immutable commit SHAs.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
