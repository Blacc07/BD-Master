"""Fail CI when workflows reintroduce known deprecated GitHub Action majors."""
from __future__ import annotations

import re
import sys
from pathlib import Path


LEGACY_MAJORS = {
    "actions/checkout": {"v4"},
    "actions/setup-python": {"v5"},
    "actions/upload-artifact": {"v4", "v5"},
    "hashicorp/setup-terraform": {"v3"},
    "aws-actions/configure-aws-credentials": {"v4", "v5"},
}

USES_PATTERN = re.compile(r"^\s*(?:-\s*)?uses:\s*([^\s#]+)", re.MULTILINE)


def find_workflow_violations(workflow_root: Path) -> list[str]:
    """Return policy violations without modifying workflow files."""
    violations: list[str] = []
    for workflow in sorted(workflow_root.glob("*.yml")):
        text = workflow.read_text(encoding="utf-8")
        for action in USES_PATTERN.findall(text):
            # Local composite actions are pinned by the checked-out commit.
            if action.startswith("./"):
                continue
            if "@" not in action:
                violations.append(f"{workflow}: action is not version-pinned: {action}")
                continue
            name, version = action.rsplit("@", 1)
            if version in LEGACY_MAJORS.get(name, set()):
                violations.append(
                    f"{workflow}: {name}@{version} uses a deprecated Node.js 20-era major"
                )
    return violations


def main() -> int:
    violations = find_workflow_violations(Path(".github/workflows"))
    if violations:
        print("\n".join(violations), file=sys.stderr)
        return 1
    print("GitHub Actions runtime policy passed: no known deprecated action majors.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
