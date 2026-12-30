from bd_master.__main__ import build_parser


def test_main_cli_exposes_token_discovery_with_safe_defaults():
    args = build_parser().parse_args(["token-discovery"])
    assert args.command == "token-discovery"
    assert args.gecko_pages == 1
    assert args.query == []
    assert args.output is None
    assert args.overwrite is False
    assert args.cex_orderbooks is False
    assert args.attribution_evidence is None
    assert args.company_contacts is False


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

    review = build_parser().parse_args(["token-candidates", "set-state", "7", "IN_REVIEW", "--actor", "analyst"])
    assert review.token_candidate_command == "set-state"
    assert review.candidate_id == 7
    assert review.target_state == "IN_REVIEW"


def test_main_cli_exposes_exact_domain_token_company_link():
    args = build_parser().parse_args([
        "token-candidates", "link-company", "7", "company-123",
        "--actor", "reviewer", "--notes", "Official domain confirmed",
    ])
    assert args.command == "token-candidates"
    assert args.token_candidate_command == "link-company"
    assert args.candidate_id == 7
    assert args.company_id == "company-123"
    assert args.actor == "reviewer"


def test_main_cli_exposes_first_party_token_research_and_observations():
    research = build_parser().parse_args([
        "token-candidates", "--db", "research.sqlite3", "research", "12", "--persist",
    ])
    assert research.token_candidate_command == "research"
    assert research.candidate_id == 12
    assert research.persist is True
    assert research.db == "research.sqlite3"

    observations = build_parser().parse_args([
        "token-candidates", "--db", "research.sqlite3", "observations", "--limit", "30",
    ])
    assert observations.token_candidate_command == "observations"
    assert observations.limit == 30



def test_main_cli_exposes_attribution_and_public_company_contact_research():
    args = build_parser().parse_args([
        "token-discovery",
        "--attribution-evidence", "attribution.json",
        "--company-contacts", "--company-seeds", "companies.json",
        "--cex-orderbooks",
    ])
    assert args.attribution_evidence == "attribution.json"
    assert args.company_contacts is True
    assert args.company_seeds == "companies.json"
    assert args.cex_orderbooks is True

def test_main_cli_exposes_company_prospect_csv_export():
    args = build_parser().parse_args([
        "token-discovery", "--company-prospects-csv", "exports/company-prospects.csv",
    ])
    assert args.company_prospects_csv == "exports/company-prospects.csv"

def test_main_cli_exposes_company_payment_research():
    args = build_parser().parse_args([
        "token-discovery", "--company-payment-research",
    ])
    assert args.company_payment_research is True
