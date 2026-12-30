from bd_master.research.github_ecosystem import discover_github_ecosystem


def test_github_research_uses_only_officially_linked_org_and_keeps_contributors_non_decision_makers():
    calls = []
    def fetch(url):
        calls.append(url)
        if url.endswith("/orgs/acme"):
            return {"login": "acme", "name": "Acme", "blog": "https://example.org"}
        if "/repos?" in url:
            return [{
                "name": "protocol", "owner": {"login": "acme"}, "private": False,
                "html_url": "https://github.com/acme/protocol",
                "description": "Public protocol source", "default_branch": "main",
                "updated_at": "2026-12-30T10:00:00Z",
            }]
        if "/contributors?" in url:
            return [{"login": "dev-one", "html_url": "https://github.com/dev-one", "contributions": 42}]
        if "/releases?" in url:
            return [{"tag_name": "v1.0", "published_at": "2026-12-01T00:00:00Z",
                     "html_url": "https://github.com/acme/protocol/releases/tag/v1.0",
                     "author": {"login": "release-one", "html_url": "https://github.com/release-one"}}]
        raise AssertionError(url)

    report = discover_github_ecosystem(
        official_website="https://example.org",
        homepage_page={
            "source_url": "https://example.org/",
            "links": [
                {"href": "https://github.com/acme", "label": "GitHub"},
                {"href": "https://github.com/unrelated", "label": "Unrelated"},
                {"href": "https://github.com/dev-one", "label": "Developer profile"},
            ],
        },
        fetch_json=fetch,
    )
    assert report["organisation_count"] == 2
    verified = next(x for x in report["observations"] if x["github_org_url"] == "https://github.com/acme")
    contributor = verified["repositories"][0]["contributors"][0]
    assert contributor["relationship_type"] == "PUBLIC_REPOSITORY_CONTRIBUTOR"
    assert contributor["role_category"] == "COMMUNITY_CONTRIBUTOR"
    assert contributor["role_status"] == "UNKNOWN"
    assert contributor["decision_authority_status"] == "UNKNOWN"
    assert "email" not in contributor
    assert report["qualification_effect"] == "NONE"
    assert report["safety"]["contributors_are_not_employees_or_decision_makers"] is True
    assert all("api.github.com" in url for url in calls)


def test_github_research_rejects_unverified_external_link_and_conflicting_org_website():
    def fetch(url):
        if url.endswith("/orgs/acme"):
            return {"login": "acme", "blog": "https://attacker.example"}
        raise AssertionError(url)
    report = discover_github_ecosystem(
        official_website="https://example.org",
        homepage_page={
            "source_url": "https://example.org/",
            "links": [{"href": "https://github.com/acme", "label": "GitHub"}],
        },
        fetch_json=fetch,
    )
    assert report["observations"][0]["identity_status"] == "CONFLICTED"
    assert report["observations"][0]["repositories"] == []


def test_github_research_requires_official_site_link_and_bounds_limits():
    report = discover_github_ecosystem(
        official_website="https://example.org",
        homepage_page={
            "source_url": "https://example.org/",
            "links": [{"href": "https://github.com/dev-one", "label": "Personal profile"}],
        },
        fetch_json=lambda _: (_ for _ in ()).throw(AssertionError("must not fetch")),
    )
    assert report["organisation_count"] == 0
    import pytest
    with pytest.raises(ValueError, match="bounded"):
        discover_github_ecosystem(
            official_website="https://example.org",
            homepage_page={"source_url": "https://example.org/", "links": []},
            max_repos=99,
        )
