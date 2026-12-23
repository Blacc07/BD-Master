"""Conservative canonical-company matching helpers."""
import re
from urllib.parse import urlparse
from bd_master.models import Company


def normalize_domain(url: str) -> str:
    host = urlparse(url).hostname or ""
    host = host.lower().removeprefix("www.")
    return host


def normalize_name(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.casefold())


def same_company(left: Company, right: Company) -> bool:
    """Only exact normalized domain or exact normalized name is considered a match."""
    left_domain, right_domain = normalize_domain(left.website), normalize_domain(right.website)
    return bool(left_domain and left_domain == right_domain) or (
        normalize_name(left.name) == normalize_name(right.name)
    )
