from pathlib import Path
import subprocess
import sys


def test_workflows_use_supported_github_action_runtime_majors():
    result = subprocess.run(
        [sys.executable, "scripts/check_github_action_runtimes.py"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "no known deprecated action majors" in result.stdout


def test_runtime_guard_covers_all_workflow_files():
    workflow_files = sorted(Path(".github/workflows").glob("*.yml"))
    assert workflow_files
    script = Path("scripts/check_github_action_runtimes.py").read_text(encoding="utf-8")
    assert 'workflow_root.glob("*.yml")' in script
    assert "LEGACY_MAJORS" in script
