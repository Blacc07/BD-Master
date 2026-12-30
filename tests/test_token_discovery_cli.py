from bd_master.token_discovery_cli import build_parser


def test_token_discovery_cli_defaults_to_one_gecko_page():
    args = build_parser().parse_args([])
    assert args.gecko_pages == 1
    assert args.query == []
    assert args.output is None
