"""Bounded discovery of publicly published company contact routes.

Only generic business mailboxes, business phone numbers, official contact forms,
and social/company profiles linked from the official website are retained.
External profiles are never fetched or scraped.
"""
from __future__ import annotations

import re
from datetime import datetime
from urllib.parse import unquote, urljoin, urlparse, urldefrag

from bd_master.research.first_party import (
    _host, _same_site, discover_first_party_research_links, inspect_first_party_page,
)


_GENERIC_MAILBOXES = frozenset({
    "contact", "info", "hello", "sales", "business", "partnership",
    "partnerships", "bd", "businessdevelopment", "business-development",
    "support", "merchant", "merchants", "payment", "payments",
    "liquidity", "marketmaking", "market-maker", "trading",
    "procurement", "vendors", "investors", "press", "media", "team",
})
# Free-provider addresses are accepted only when the company explicitly
# publishes the exact generic mailbox on its official website.
_PUBLIC_EMAIL_HOSTS = frozenset({
    "gmail.com", "googlemail.com", "outlook.com", "hotmail.com",
    "live.com", "yahoo.com", "proton.me", "protonmail.com",
})
_EMAIL_RE = re.compile(r"(?P<local>[A-Za-z0-9._%+-]{1,64})@(?P<domain>[A-Za-z0-9.-]{1,253})")
_PHONE_RE = re.compile(r"^[+0-9(). xX-]{7,40}$")
_HANDLE_RE = re.compile(r"^[A-Za-z0-9_]{3,32}$")
_COMPANY_SLUG_RE = re.compile(r"^[A-Za-z0-9_-]{2,80}$")


def _aware_timestamp(value: str) -> str:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise ValueError("Contact discovery requires an aware retrieval timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Contact discovery requires an aware retrieval timestamp")
    return parsed.isoformat()


def _official_https_url(value: str, official_host: str) -> str | None:
    if not isinstance(value, str) or not value or len(value) > 2048:
        return None
    parsed = urlparse(value)
    try:
        port = parsed.port
    except ValueError:
        return None
    host = (parsed.hostname or "").lower().removeprefix("www.").rstrip(".")
    if (parsed.scheme != "https" or not host or parsed.username or parsed.password
            or port not in (None, 443) or parsed.query or parsed.fragment
            or (host != official_host and not host.endswith("." + official_host))):
        return None
    return value


def extract_public_contact_channel_candidates(
    *, official_website: str, company_name: str, page: dict,
) -> dict:
    """Extract explicitly linked public business channels from one official page."""
    official_host = _host(official_website).lower().removeprefix("www.").rstrip(".")
    source_url = page.get("source_url") if isinstance(page, dict) else None
    source_host = _host(source_url).lower().removeprefix("www.").rstrip(".") if isinstance(source_url, str) else ""
    if source_host != official_host and not source_host.endswith("." + official_host):
        raise ValueError("Contact observation must come from the recorded official website")
    if urlparse(source_url).port not in (None, 443):
        raise ValueError("Contact research requires standard-port HTTPS")
    observed = _aware_timestamp(page.get("retrieved_at"))
    candidates = []
    seen = set()

    def add(kind: str, value: str, excerpt: str, verification: str) -> None:
        key = (kind, value.casefold())
        if key in seen:
            return
        seen.add(key)
        candidates.append({
            "channel_type": kind,
            "channel_value": value,
            "source_url": source_url,
            "source_excerpt": excerpt[:1000],
            "verification_status": verification,
            "first_observed_at": observed,
            "last_verified_at": observed,
            "review_status": "UNREVIEWED",
            "qualification_effect": "NONE",
        })

    for item in page.get("links", [])[:200]:
        if not isinstance(item, dict):
            continue
        href = item.get("href")
        label = item.get("label") if isinstance(item.get("label"), str) else ""
        if not isinstance(href, str) or len(href) > 2048:
            continue
        excerpt = label.strip() or href[:1000]
        lowered = href.strip().lower()

        if lowered.startswith("mailto:"):
            raw_email = unquote(href.strip()[7:].split("?", 1)[0])
            match = _EMAIL_RE.fullmatch(raw_email)
            if not match:
                continue
            local = match.group("local").lower()
            domain = match.group("domain").lower().removeprefix("www.").rstrip(".")
            first_party_domain = domain == official_host or domain.endswith("." + official_host)
            public_provider = domain in _PUBLIC_EMAIL_HOSTS
            if (local not in _GENERIC_MAILBOXES or "+" in local
                    or not (first_party_domain or public_provider)):
                continue
            verification = "PUBLISHED_BY_COMPANY" if first_party_domain else "COMPANY_PUBLISHED_PUBLIC_MAILBOX"
            add("OFFICIAL_WORK_EMAIL", raw_email, excerpt, verification)
            continue

        if lowered.startswith("tel:"):
            phone = unquote(href.strip()[4:].split("?", 1)[0]).strip()
            digits = re.sub(r"\D", "", phone)
            if not _PHONE_RE.fullmatch(phone) or not 7 <= len(digits) <= 15:
                continue
            add("OFFICIAL_BUSINESS_PHONE", phone, excerpt, "PUBLISHED_BY_COMPANY")
            continue

        absolute = urldefrag(urljoin(source_url, href.strip())).url
        parsed = urlparse(absolute)
        try:
            port = parsed.port
        except ValueError:
            continue
        host = (parsed.hostname or "").lower().removeprefix("www.").rstrip(".")
        if (parsed.scheme != "https" or not host or parsed.username or parsed.password
                or port not in (None, 443) or parsed.query or parsed.fragment):
            continue
        parts = [part for part in parsed.path.split("/") if part]
        if host in {"t.me", "telegram.me"} and len(parts) == 1 and _HANDLE_RE.fullmatch(parts[0]):
            add("OFFICIAL_TELEGRAM", absolute, excerpt, "LINKED_FROM_OFFICIAL_DOMAIN")
        elif host in {"x.com", "twitter.com"} and len(parts) == 1 and _HANDLE_RE.fullmatch(parts[0]):
            add("OFFICIAL_X_PROFILE", absolute, excerpt, "LINKED_FROM_OFFICIAL_DOMAIN")
        elif host == "discord.gg" and len(parts) == 1 and _HANDLE_RE.fullmatch(parts[0]):
            add("OFFICIAL_DISCORD", absolute, excerpt, "LINKED_FROM_OFFICIAL_DOMAIN")
        elif host == "discord.com" and len(parts) == 2 and parts[0].casefold() in {"invite", "servers"} and _HANDLE_RE.fullmatch(parts[1]):
            add("OFFICIAL_DISCORD", absolute, excerpt, "LINKED_FROM_OFFICIAL_DOMAIN")
        elif host == "linkedin.com" and len(parts) == 2 and parts[0].casefold() == "company" and _COMPANY_SLUG_RE.fullmatch(parts[1]):
            add("PUBLIC_LINKEDIN_PROFILE", absolute, excerpt, "LINKED_FROM_OFFICIAL_DOMAIN")

    # A contact page is not assumed to be a form. Only an actual HTML form
    # action (including a same-page action) is emitted as OFFICIAL_CONTACT_FORM.
    for action in page.get("form_actions", [])[:50]:
        if not isinstance(action, str):
            continue
        target = source_url if not action.strip() else urljoin(source_url, action.strip())
        target = urldefrag(target).url
        safe_target = _official_https_url(target, official_host)
        if safe_target:
            add("OFFICIAL_CONTACT_FORM", safe_target, f'form action="{action.strip()}"' if action.strip() else "form action on official contact page", "PUBLISHED_BY_COMPANY")

    return {
        "record_type": "PUBLIC_COMPANY_CONTACT_CHANNEL_CANDIDATES",
        "company_name": company_name,
        "official_website": official_website,
        "source_url": source_url,
        "retrieved_at": observed,
        "candidate_count": len(candidates),
        "candidates": candidates[:100],
        "persisted": False,
        "qualification_effect": "NONE",
        "warnings": [
            "Only contact routes explicitly published or linked from the official website are retained.",
            "Only generic role mailboxes are retained; personal email addresses are deliberately excluded.",
            "Free-provider mailboxes are retained only when the exact generic address is explicitly published on the official company website.",
            "Discord, X, Telegram and LinkedIn profiles are accepted only when linked from the official company domain; external profiles are not scraped.",
            "All candidates remain unreviewed and non-qualifying; no outreach is sent.",
        ],
    }


def discover_company_contact_channels(
    *, official_website: str, company_name: str, max_pages: int = 3,
) -> dict:
    """Inspect the official homepage and a bounded number of linked contact pages."""
    if isinstance(max_pages, bool) or not isinstance(max_pages, int) or not 1 <= max_pages <= 5:
        raise ValueError("max_pages must be an integer from 1 to 5")
    index = discover_first_party_research_links(official_website, max_candidates=30)
    linked_pages = index.get("candidate_urls", {}).get("public_contact_channels", [])
    page_urls = [official_website]
    for item in linked_pages:
        url = item.get("url") if isinstance(item, dict) else None
        if isinstance(url, str) and url not in page_urls:
            page_urls.append(url)
        if len(page_urls) >= max_pages:
            break

    candidates = []
    seen = set()
    page_results = []
    errors = []
    for url in page_urls[:max_pages]:
        try:
            page = inspect_first_party_page(official_website, url, "contact")
            report = extract_public_contact_channel_candidates(
                official_website=official_website,
                company_name=company_name,
                page=page,
            )
            page_results.append(report)
            for candidate in report["candidates"]:
                key = (candidate["channel_type"], candidate["channel_value"].casefold())
                if key not in seen:
                    seen.add(key)
                    candidates.append(candidate)
        except Exception as exc:
            errors.append({"url": url, "error": type(exc).__name__})

    return {
        "record_type": "PUBLIC_COMPANY_CONTACT_RESEARCH",
        "company_name": company_name,
        "official_website": official_website,
        "pages_discovered": len(linked_pages),
        "pages_inspected": len(page_results) + len(errors),
        "candidate_count": len(candidates),
        "candidates": candidates[:100],
        "page_results": page_results,
        "errors": errors,
        "persisted": False,
        "qualification_effect": "NONE",
        "safety": {
            "same_official_domain_pages_only": True,
            "generic_business_mailboxes_only": True,
            "external_profiles_scraped": False,
            "candidates_approved": 0,
            "outreach_sent": False,
        },
    }
