"""Non-qualifying cross-publisher article relationship graph."""
from __future__ import annotations

from urllib.parse import urlparse

from bd_master.research.publisher_registry import (
    compare_publishers,
    load_default_publisher_registry,
)


def _domain(candidate: dict) -> str:
    domain = candidate.get("publisher_domain")
    if isinstance(domain, str) and domain.strip():
        return domain.strip().lower().removeprefix("www.").rstrip(".")
    source_url = candidate.get("source_url")
    if isinstance(source_url, str):
        return (urlparse(source_url).hostname or "").lower().removeprefix("www.").rstrip(".")
    return ""


def _similarity(left: dict, right: dict) -> float | None:
    first = left.get("content_shingles")
    second = right.get("content_shingles")
    if not isinstance(first, list) or not isinstance(second, list) or not first or not second:
        return None
    a, b = set(first), set(second)
    if not a or not b:
        return None
    if any(not isinstance(item, str) for item in a | b):
        return None
    return len(a & b) / len(a | b)


def build_corroboration_graph(
    candidates: list[dict],
    *,
    publisher_registry: dict | None = None,
    similarity_threshold: float = 0.82,
) -> dict:
    """Build explicit relationship edges; never infer independence or qualification."""
    if not isinstance(candidates, list) or any(not isinstance(item, dict) for item in candidates):
        raise ValueError("candidates must be a list of objects")
    if not isinstance(similarity_threshold, (int, float)) or not 0 < similarity_threshold <= 1:
        raise ValueError("similarity_threshold must be between 0 and 1")
    registry = publisher_registry if publisher_registry is not None else load_default_publisher_registry()
    nodes = []
    for index, candidate in enumerate(candidates):
        nodes.append({
            "node_id": f"article-{index}",
            "company_id": candidate.get("company_id"),
            "source_url": candidate.get("source_url"),
            "publisher_domain": _domain(candidate),
            "record_type": candidate.get("record_type"),
            "review_status": candidate.get("review_status", "UNREVIEWED"),
        })
    edges = []
    for left_index, left in enumerate(candidates):
        for right_index in range(left_index + 1, len(candidates)):
            right = candidates[right_index]
            if (left.get("company_id") is not None and right.get("company_id") is not None
                    and left.get("company_id") != right.get("company_id")):
                continue
            left_domain, right_domain = _domain(left), _domain(right)
            if not left_domain or not right_domain:
                continue
            edge_base = {
                "from": f"article-{left_index}",
                "to": f"article-{right_index}",
                "left_domain": left_domain,
                "right_domain": right_domain,
                "qualification_usable": False,
                "may_approve_corroboration": False,
            }
            if left_domain == right_domain:
                edges.append({**edge_base, "relationship": "SAME_PUBLISHER_DOMAIN"})
            left_fingerprint = left.get("content_fingerprint")
            right_fingerprint = right.get("content_fingerprint")
            if isinstance(left_fingerprint, str) and left_fingerprint and left_fingerprint == right_fingerprint:
                edges.append({**edge_base, "relationship": "EXACT_CONTENT_MATCH"})
            score = _similarity(left, right)
            if score is not None and score >= similarity_threshold and left_fingerprint != right_fingerprint:
                edges.append({
                    **edge_base,
                    "relationship": "HIGH_TEXT_SIMILARITY",
                    "similarity": round(score, 4),
                    "comparison_method": "five_token_shingle_jaccard_v1",
                })
            publisher_relation = compare_publishers(registry, left_domain, right_domain)
            for relationship in publisher_relation.get("shared_relationships", []):
                edges.append({
                    **edge_base,
                    "relationship": relationship.get("type"),
                    "registry_evidence_urls": relationship.get("evidence_urls", []),
                    "publisher_relationship_only": True,
                })
    edges.sort(key=lambda item: (item["from"], item["to"], item["relationship"]))
    return {
        "record_type": "EXTERNAL_CORROBORATION_GRAPH",
        "nodes": nodes,
        "edges": edges,
        "node_count": len(nodes),
        "edge_count": len(edges),
        "publisher_independence_verified": False,
        "qualification_usable": False,
        "may_create_evidence": False,
        "may_create_metric": False,
        "policy": "relationship_graph_non_qualifying_v1",
        "limitations": [
            "Content matches and similarity identify possible reuse, not syndication or common ownership.",
            "Publisher registry relationships are attribution records, not proof of independent editorial work.",
            "No edge establishes publisher independence or factual accuracy.",
            "Graph nodes and edges cannot approve candidates or enter qualification.",
        ],
    }
