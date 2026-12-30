"""Bounded public GitHub ecosystem research for officially linked project organisations.

Contributors and release authors are community relationship observations only.
They are never promoted to employees, founders, executives or buyers.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from urllib.parse import urlparse
from urllib.request import Request, urlopen


MAX_RESPONSE_BYTES = 1_000_000
TIMEOUT_SECONDS = 10
USER_AGENT = "BD-Master-Research/1.0"
_ORG_SLUG = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?$")


def _official_host(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Official website must be a credential-free HTTPS URL")
    if parsed.port not in (None, 443):
        raise ValueError("Official website must use standard HTTPS port")
    return parsed.hostname.lower().removeprefix("www.").rstrip(".")


def _github_org_link(value: str) -> tuple[str, str] | None:
    if not isinstance(value, str) or len(value) > 2048:
        return None
    parsed = urlparse(value)
    try:
        port = parsed.port
    except ValueError:
        return None
    parts = [part for part in parsed.path.split("/") if part]
    if (parsed.scheme != "https" or parsed.hostname != "github.com"
            or parsed.username or parsed.password or port not in (None, 443)
            or parsed.query or parsed.fragment or len(parts) != 1
            or not _ORG_SLUG.fullmatch(parts[0])):
        return None
    return parts[0], f"https://github.com/{parts[0]}"


def _fetch_github_json(url: str) -> object:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname != "api.github.com":
        raise ValueError("GitHub research is restricted to api.github.com")
    request = Request(url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": USER_AGENT,
        "X-GitHub-Api-Version": "2022-11-28",
    })
    with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        final = urlparse(response.geturl())
        if final.scheme != "https" or final.hostname != "api.github.com":
            raise ValueError("GitHub API redirected outside its fixed public host")
        raw = response.read(MAX_RESPONSE_BYTES + 1)
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ValueError("GitHub API response exceeded the 1 MB research limit")
    return json.loads(raw.decode("utf-8"))


def discover_github_ecosystem(
    *,
    official_website: str,
    homepage_page: dict,
    fetch_json=None,
    max_repos: int = 5,
    max_contributors: int = 10,
    max_releases: int = 5,
) -> dict:
    """Inspect public GitHub org/repo metadata only when linked from the official homepage."""
    official_host = _official_host(official_website)
    source_url = homepage_page.get("source_url") if isinstance(homepage_page, dict) else None
    if not isinstance(source_url, str) or _official_host(source_url) != official_host:
        raise ValueError("GitHub organisation discovery requires an inspected official homepage")
    if not 1 <= max_repos <= 10 or not 1 <= max_contributors <= 20 or not 1 <= max_releases <= 10:
        raise ValueError("GitHub research limits exceed the bounded public-source policy")
    links = homepage_page.get("links", [])
    if not isinstance(links, list):
        raise ValueError("Homepage links must be a list")
    orgs = {}
    for item in links[:200]:
        if not isinstance(item, dict):
            continue
        parsed_link = _github_org_link(item.get("href"))
        if parsed_link:
            slug, canonical = parsed_link
            orgs.setdefault(slug.casefold(), {"slug": slug, "url": canonical, "label": item.get("label", "")})
    fetch = fetch_json or _fetch_github_json
    observed_at = datetime.now(timezone.utc).isoformat()
    observations = []
    errors = []
    for entry in list(orgs.values())[:5]:
        slug, org_url = entry["slug"], entry["url"]
        api_org = f"https://api.github.com/orgs/{slug}"
        try:
            org = fetch(api_org)
            if not isinstance(org, dict) or org.get("login", "").casefold() != slug.casefold():
                raise ValueError("GitHub organisation identity did not match the official-site link")
            blog = org.get("blog")
            association = "OFFICIAL_SITE_LINK"
            if isinstance(blog, str) and blog.strip():
                blog_host = _official_host(blog if "://" in blog else "https://" + blog)
                if blog_host != official_host and not blog_host.endswith("." + official_host):
                    observations.append({
                        "github_org_url": org_url,
                        "identity_status": "CONFLICTED",
                        "association_source_url": source_url,
                        "conflict_reason": "GitHub organisation website does not match the recorded company domain",
                        "repositories": [],
                    })
                    continue
                association = "OFFICIAL_SITE_LINK_AND_ORG_WEBSITE_MATCH"
            repos_url = f"https://api.github.com/orgs/{slug}/repos?type=public&per_page={max_repos}&sort=updated"
            repos = fetch(repos_url)
            if not isinstance(repos, list):
                raise ValueError("GitHub organisation repository response was not a list")
            repo_rows = []
            for repo_row in repos[:max_repos]:
                if not isinstance(repo_row, dict) or repo_row.get("private") is True:
                    continue
                name = repo_row.get("name")
                owner = repo_row.get("owner", {}).get("login")
                if not isinstance(name, str) or owner != slug:
                    continue
                full_name = f"{slug}/{name}"
                contributors_url = f"https://api.github.com/repos/{full_name}/contributors?per_page={max_contributors}"
                releases_url = f"https://api.github.com/repos/{full_name}/releases?per_page={max_releases}"
                try:
                    contributors = fetch(contributors_url)
                    if not isinstance(contributors, list):
                        contributors = []
                except Exception as exc:
                    contributors = []
                    errors.append({"source_url": contributors_url, "error": type(exc).__name__})
                try:
                    releases = fetch(releases_url)
                    if not isinstance(releases, list):
                        releases = []
                except Exception as exc:
                    releases = []
                    errors.append({"source_url": releases_url, "error": type(exc).__name__})
                contributor_rows = []
                for person in contributors[:max_contributors]:
                    if not isinstance(person, dict) or not isinstance(person.get("login"), str):
                        continue
                    contributor_rows.append({
                        "name": person["login"],
                        "profile_url": person.get("html_url"),
                        "contributions": person.get("contributions"),
                        "relationship_type": "PUBLIC_REPOSITORY_CONTRIBUTOR",
                        "role_category": "COMMUNITY_CONTRIBUTOR",
                        "role_status": "UNKNOWN",
                        "decision_authority_status": "UNKNOWN",
                        "source_url": contributors_url,
                    })
                release_rows = []
                for release in releases[:max_releases]:
                    if not isinstance(release, dict):
                        continue
                    author = release.get("author") or {}
                    release_rows.append({
                        "tag_name": release.get("tag_name"),
                        "published_at": release.get("published_at"),
                        "author": author.get("login") if isinstance(author, dict) else None,
                        "author_profile_url": author.get("html_url") if isinstance(author, dict) else None,
                        "source_url": release.get("html_url"),
                        "relationship_type": "PUBLIC_RELEASE_AUTHOR",
                        "role_category": "UNKNOWN",
                        "decision_authority_status": "UNKNOWN",
                    })
                repo_rows.append({
                    "name": full_name,
                    "url": repo_row.get("html_url"),
                    "description": repo_row.get("description"),
                    "default_branch": repo_row.get("default_branch"),
                    "updated_at": repo_row.get("updated_at"),
                    "contributors": contributor_rows,
                    "release_authors": release_rows,
                    "source_urls": [repo_row.get("html_url"), contributors_url, releases_url],
                })
            observations.append({
                "github_org_url": org_url,
                "identity_status": "VERIFIED_BY_OFFICIAL_SITE_LINK",
                "association_method": association,
                "association_source_url": source_url,
                "organisation_name": org.get("name"),
                "organisation_description": org.get("description"),
                "repositories": repo_rows,
            })
        except Exception as exc:
            errors.append({"source_url": api_org, "error": type(exc).__name__})
    return {
        "record_type": "GITHUB_ECOSYSTEM_RESEARCH",
        "official_website": official_website,
        "official_link_source_url": source_url,
        "observed_at": observed_at,
        "organisation_count": len(observations),
        "observations": observations,
        "errors": errors,
        "review_status": "UNREVIEWED",
        "qualification_effect": "NONE",
        "safety": {
            "only_officially_linked_github_orgs": True,
            "public_repositories_only": True,
            "contributors_are_not_employees_or_decision_makers": True,
            "no_personal_contact_data": True,
            "no_external_profile_scraping": True,
            "outreach_sent": False,
        },
    }
