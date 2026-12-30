from bd_master.token_discovery_cli import build_parser


def test_token_discovery_cli_defaults_to_one_gecko_page():
    args = build_parser().parse_args([])
    assert args.gecko_pages == 1
    assert args.query == []
    assert args.output is None
    assert args.attribution_evidence is None


def test_json_export_refuses_existing_file_without_overwrite(tmp_path):
    import pytest
    from bd_master.token_discovery_cli import write_json_output

    target = tmp_path / "report.json"
    target.write_text("keep", encoding="utf-8")
    with pytest.raises(FileExistsError):
        write_json_output(target, '{"safe": true}')
    assert target.read_text(encoding="utf-8") == "keep"


def test_json_export_requires_explicit_overwrite_for_regular_file(tmp_path):
    from bd_master.token_discovery_cli import write_json_output

    target = tmp_path / "report.json"
    target.write_text("old", encoding="utf-8")
    write_json_output(target, '{"safe": true}', overwrite=True)
    assert target.read_text(encoding="utf-8") == '{"safe": true}\n'


def test_json_export_refuses_symlink_even_with_overwrite(tmp_path):
    import pytest
    from bd_master.token_discovery_cli import write_json_output

    target = tmp_path / "target.json"
    target.write_text("keep", encoding="utf-8")
    link = tmp_path / "report.json"
    link.symlink_to(target)
    with pytest.raises((OSError, ValueError)):
        write_json_output(link, '{"unsafe": true}', overwrite=True)
    assert target.read_text(encoding="utf-8") == "keep"


def test_cli_sorts_and_summarizes_automatically_qualified_prospects(monkeypatch, tmp_path, capsys):
    import json
    from types import SimpleNamespace
    from bd_master import token_discovery_cli as cli

    candidates = [
        {
            "token_symbol": "LOW",
            "market_gap_assessment": {
                "automated_prospect_decision": {
                    "status": "AUTO_QUALIFIED_PROSPECT",
                    "priority_score": 62,
                    "priority_band": "MEDIUM",
                }
            },
        },
        {
            "token_symbol": "HIGH",
            "market_gap_assessment": {
                "automated_prospect_decision": {
                    "status": "AUTO_QUALIFIED_PROSPECT",
                    "priority_score": 88,
                    "priority_band": "HIGH",
                }
            },
        },
        {"token_symbol": "UNASSESSED"},
    ]

    class FakeDiscovery:
        def discover(self, **kwargs):
            return SimpleNamespace(
                observed_at="2026-12-30T12:00:00+00:00",
                candidates=candidates,
                source_status={"dexscreener_profiles": {"status": "OK"}},
            )

    monkeypatch.setattr(cli, "PublicTokenDiscovery", FakeDiscovery)
    target = tmp_path / "ranked.json"
    assert cli.main(["--output", str(target)]) == 0
    report = json.loads(target.read_text(encoding="utf-8"))
    assert [item.get("token_symbol") for item in report["candidates"]] == [
        "HIGH", "LOW", "UNASSESSED",
    ]
    assert report["auto_qualified_prospect_count"] == 2
    assert report["priority_band_counts"] == {"HIGH": 1, "MEDIUM": 1, "LOW": 0}
    assert report["safety"]["market_gap_prospect_qualification_automatic"] is True
    assert report["safety"]["qualification_usable"] is False
