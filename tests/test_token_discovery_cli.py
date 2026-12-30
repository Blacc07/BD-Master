from bd_master.token_discovery_cli import build_parser


def test_token_discovery_cli_defaults_to_one_gecko_page():
    args = build_parser().parse_args([])
    assert args.gecko_pages == 1
    assert args.query == []
    assert args.output is None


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
