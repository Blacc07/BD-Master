from pathlib import Path

from scripts.check_github_action_runtimes import find_workflow_violations


def test_repository_workflows_use_supported_github_action_runtime_majors():
    root = Path(".github/workflows")
    assert root.is_dir()
    assert find_workflow_violations(root) == []


def test_runtime_guard_rejects_deprecated_action_major(tmp_path):
    (tmp_path / "ci.yml").write_text(
        "steps:\\n  - uses: actions/checkout@v4\\n",
        encoding="utf-8",
    )
    violations = find_workflow_violations(tmp_path)
    assert len(violations) == 1
    assert "actions/checkout@v4" in violations[0]


def test_runtime_guard_rejects_unpinned_external_action(tmp_path):
    (tmp_path / "ci.yml").write_text(
        "steps:\\n  - uses: example/action\\n",
        encoding="utf-8",
    )
    violations = find_workflow_violations(tmp_path)
    assert len(violations) == 1
    assert "not version-pinned" in violations[0]


def test_runtime_guard_allows_supported_and_local_actions(tmp_path):
    (tmp_path / "ci.yml").write_text(
        "steps:\\n  - uses: actions/checkout@v6\\n"
        "  - uses: ./.github/actions/local-check\\n",
        encoding="utf-8",
    )
    assert find_workflow_violations(tmp_path) == []
