from bd_master.token_discovery_cli import build_parser


def test_token_discovery_cli_defaults_to_one_gecko_page():
    args = build_parser().parse_args([])
    assert args.gecko_pages == 0
    assert args.query == []
    assert args.output is None
    assert args.attribution_evidence is None
    assert args.company_contacts is False
    assert args.company_seeds is None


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


def test_cli_sorts_and_summarizes_human_review_market_gap_candidates(monkeypatch, tmp_path, capsys):
    import json
    from types import SimpleNamespace
    from bd_master import token_discovery_cli as cli

    candidates = [
        {
            "token_symbol": "LOW",
            "market_gap_assessment": {
                "automated_prospect_decision": {
                    "status": "MARKET_GAP_RESEARCH_CANDIDATE",
                    "priority_score": 62,
                    "priority_band": "MEDIUM",
                }
            },
        },
        {
            "token_symbol": "HIGH",
            "market_gap_assessment": {
                "automated_prospect_decision": {
                    "status": "MARKET_GAP_RESEARCH_CANDIDATE",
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
    assert report["market_gap_research_candidate_count"] == 2
    assert report["priority_band_counts"] == {"HIGH": 1, "MEDIUM": 1, "LOW": 0}
    assert report["safety"]["market_gap_prospect_qualification_automatic"] is False
    assert report["safety"]["human_review_required"] is True
    assert report["safety"]["qualification_usable"] is False
    assert report["company_prospects"]["company_count"] == 0



def test_cli_runs_contact_research_only_for_verified_company_attributions(monkeypatch, tmp_path):
    import json
    from types import SimpleNamespace
    from bd_master import token_discovery_cli as cli

    address = "0x" + "a" * 40
    candidate = {"chain_id": "ethereum", "token_address": address, "token_symbol": "EXM"}
    class FakeDiscovery:
        def discover(self, **kwargs):
            return SimpleNamespace(
                observed_at="2026-12-30T12:00:00+00:00",
                candidates=[candidate],
                source_status={"dexscreener_profiles": {"status": "OK"}},
            )

    calls = []
    def fake_contacts(**kwargs):
        calls.append(kwargs)
        return {"company_name": kwargs["company_name"], "candidate_count": 2, "candidates": []}

    monkeypatch.setattr(cli, "PublicTokenDiscovery", FakeDiscovery)
    monkeypatch.setattr(cli, "discover_company_contact_channels", fake_contacts)
    evidence_file = tmp_path / "attribution.json"
    evidence_file.write_text(json.dumps([{
        "company_name": "Example Foundation",
        "official_website": "https://example.org",
        "source_page_url": "https://docs.example.org/token",
        "source_page_title": "Official token documentation",
        "excerpt": f"Example Foundation developed the token identified by contract address {address} for its ecosystem.",
        "observed_at": "2026-12-30T12:00:00+00:00",
        "chain_id": "ethereum",
        "token_address": address,
    }]), encoding="utf-8")
    target = tmp_path / "report.json"
    assert cli.main([
        "--attribution-evidence", str(evidence_file),
        "--company-contacts", "--output", str(target),
    ]) == 0
    report = json.loads(target.read_text(encoding="utf-8"))
    assert report["token_company_attribution"]["attributions_attached"] == 1
    assert len(calls) == 1
    assert calls[0]["official_website"] == "https://example.org"
    assert report["company_contact_research"][0]["candidate_count"] == 2


def test_cli_rejects_non_array_attribution_file(monkeypatch, tmp_path):
    import pytest
    from bd_master import token_discovery_cli as cli
    target = tmp_path / "not-array.json"
    target.write_text('{"company": "not an array"}', encoding="utf-8")
    with pytest.raises(SystemExit) as error:
        cli.main(["--attribution-evidence", str(target)])
    assert error.value.code == 2



def test_company_seed_hypotheses_are_derived_from_token_metadata_without_claiming_identity():
    from bd_master.token_discovery_cli import derive_company_attribution_seeds

    address = "0x" + "b" * 40
    candidates = [
        {
            "token_name": "Example Protocol",
            "chain_id": "ethereum",
            "token_address": address,
            "links": [{"type": "website", "url": "https://example.org"}],
        },
        {
            "token_name": "Example Protocol",
            "chain_id": "ethereum",
            "token_address": address,
            "links": [{"type": "website", "url": "https://example.org"}],
        },
        {
            "token_name": "No website",
            "chain_id": "ethereum",
            "token_address": "0x" + "c" * 40,
        },
    ]
    seeds = derive_company_attribution_seeds(candidates)
    assert len(seeds) == 1
    assert seeds[0]["company_name"] == "Example Protocol"
    assert seeds[0]["seed_basis"] == "TOKEN_PROJECT_METADATA_HYPOTHESIS_NOT_COMPANY_IDENTITY"


def test_cli_automatically_researches_project_website_attribution_hypotheses(monkeypatch, tmp_path):
    import json
    from types import SimpleNamespace
    from bd_master import token_discovery_cli as cli

    address = "0x" + "d" * 40
    candidate = {
        "token_name": "Example Protocol",
        "token_symbol": "EXM",
        "chain_id": "ethereum",
        "token_address": address,
        "links": [{"type": "website", "url": "https://example.org"}],
    }

    class FakeDiscovery:
        def discover(self, **kwargs):
            return SimpleNamespace(
                observed_at="2026-12-30T12:00:00+00:00",
                candidates=[candidate],
                source_status={"dexscreener_profiles": {"status": "OK"}},
            )

    calls = []
    def fake_research(candidates, seeds, **kwargs):
        calls.extend(seeds)
        return {
            "attachment": {
                "evidence_records_received": 0,
                "attributions_attached": 0,
                "evidence_records_rejected": [],
                "company_attribution_verified_count": 0,
                "qualification_effect": "NONE",
            },
            "company_seeds_received": len(seeds),
        }

    monkeypatch.setattr(cli, "PublicTokenDiscovery", FakeDiscovery)
    monkeypatch.setattr(cli, "research_first_party_token_company_attributions", fake_research)
    target = tmp_path / "auto-seeds.json"
    assert cli.main(["--output", str(target)]) == 0
    report = json.loads(target.read_text(encoding="utf-8"))
    assert len(calls) == 1
    assert calls[0]["token_address"] == address
    assert report["company_attribution_seed_discovery"]["mode"] == "AUTOMATIC_TOKEN_METADATA_HYPOTHESES"
    assert report["company_attribution_seed_discovery"]["seed_basis_is_company_identity"] is False
    assert report["safety"]["automatic_company_seed_discovery"] is True


def test_seed_derivation_ignores_malformed_link_types():
    from bd_master.token_discovery_cli import derive_company_attribution_seeds

    candidates = [{
        "token_name": "Example Protocol",
        "chain_id": "ethereum",
        "token_address": "0x" + "e" * 40,
        "links": [{"type": None, "url": "https://ignored.example"}, {"type": "website", "url": "https://example.org"}],
    }]
    seeds = derive_company_attribution_seeds(candidates)
    assert len(seeds) == 1
    assert seeds[0]["official_website"] == "https://example.org"

def test_company_prospect_csv_export_preserves_nested_evidence_and_refuses_overwrite(tmp_path):
    import csv
    import json
    import pytest
    from bd_master.token_discovery_cli import write_company_prospects_csv

    report = {"companies": [{
        "company_name": "Example Protocol",
        "official_website": "https://example.org",
        "company_prospect_status": "MARKET_GAP_RESEARCH_CANDIDATE",
        "company_identity_status": "UNREVIEWED_FIRST_PARTY_JSONLD_IDENTITY_CANDIDATE",
        "identity_candidate_id": 12,
        "domain_candidate_id": 7,
        "candidate_domain": "example.org",
        "source_pipeline": "crypto_payments",
        "identity_evidence": {"source_type": "SCHEMA_ORG_ORGANIZATION_JSON_LD"},
        "priority_score": 73,
        "priority_score_basis": "TOKEN_MARKET_GAP_TRIAGE_SCORE_ONLY; human review is mandatory",
        "priority_band": "MEDIUM",
        "market_gap_research_candidate_count": 1,
        "human_review_required": True,
        "service_research_priority_score": 40,
        "service_research_priority_band": "MEDIUM",
        "activity_based_service_fit_candidate": True,
        "service_provider_or_competitor_candidate": False,
        "hft_activity_observed": False,
        "market_making_activity_observed": False,
        "market_quality_concern_observed": False,
        "payment_platform_activity_observed": True,
        "crypto_payment_support_not_observed_in_reviewed_pages": True,
        "service_opportunity_research": {"activity_based_service_fit_candidate": True},
        "business_weaknesses": [{"signal_code": "FIRST_PARTY_LIQUIDITY_QUALITY_CONCERN"}],
        "matched_service_opportunities": ["CRYPTO_PAYMENT_SUPPORT_NOT_OBSERVED_REQUIRES_REVIEW"],
        "contact_channels": [{"channel": "X", "url": "https://x.com/example"}],
        "attribution_evidence": [{"source_page_url": "https://example.org/token"}],
        "crypto_payment_research": [{"activity": "merchant_checkout"}],
        "decision_maker_found": False,
        "qualification_effect": "NONE",
        "qualification_usable": False,
        "outreach_sent": False,
    }]}
    target = tmp_path / "companies.csv"
    write_company_prospects_csv(target, report)
    with target.open(encoding="utf-8", newline="") as stream:
        row = next(csv.DictReader(stream))
    assert row["company_name"] == "Example Protocol"
    assert row["identity_candidate_id"] == "12"
    assert row["source_pipeline"] == "crypto_payments"
    assert json.loads(row["identity_evidence"])["source_type"] == "SCHEMA_ORG_ORGANIZATION_JSON_LD"
    assert row["service_research_priority_score"] == "40"
    assert row["human_review_required"] == "True"
    assert json.loads(row["service_opportunity_research"])["activity_based_service_fit_candidate"] is True
    assert json.loads(row["business_weaknesses"])[0]["signal_code"] == "FIRST_PARTY_LIQUIDITY_QUALITY_CONCERN"
    assert json.loads(row["contact_channels"])[0]["channel"] == "X"
    with pytest.raises(FileExistsError):
        write_company_prospects_csv(target, report)


def test_token_discovery_parser_exposes_company_prospect_csv_export():
    args = build_parser().parse_args(["--company-prospects-csv", "companies.csv"])
    assert args.company_prospects_csv == "companies.csv"

def test_commercial_cli_does_not_expose_procurement_discovery():
    import pytest
    from bd_master.__main__ import build_parser

    parser = build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args([
            "commercial-intelligence", "procurement-discover", "company-123",
            "--opportunity-type", "crypto_payments_integration",
        ])
