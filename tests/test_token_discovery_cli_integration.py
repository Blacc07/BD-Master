from bd_master.__main__ import build_parser


def test_main_cli_exposes_token_discovery_with_safe_defaults():
    args = build_parser().parse_args(["token-discovery"])
    assert args.command == "token-discovery"
    assert args.gecko_pages == 1
    assert args.query == []
    assert args.output is None
    assert args.overwrite is False


def test_main_cli_accepts_multiple_token_search_queries():
    args = build_parser().parse_args([
        "token-discovery", "--query", "market maker",
        "--query", "new listing", "--gecko-pages", "2",
    ])
    assert args.query == ["market maker", "new listing"]
    assert args.gecko_pages == 2

def test_main_cli_exposes_persisted_token_review_queue():
    args = build_parser().parse_args(["token-discovery", "--persist", "--db", "research.sqlite3"])
    assert args.persist is True
    assert args.db == "research.sqlite3"

    listing = build_parser().parse_args(["token-candidates", "--limit", "25"])
    assert listing.command == "token-candidates"
    assert listing.limit == 25
