"""Deterministic article-text similarity signals.

Similarity identifies possible reuse only. It is not publisher attribution,
proof of syndication, proof of independence, or qualification evidence.
"""
from __future__ import annotations

import hashlib
import re
from collections import Counter


MIN_TOKENS = 80
SHINGLE_SIZE = 5
HIGH_SIMILARITY_THRESHOLD = 0.82


def _tokens(text: str) -> list[str]:
    if not isinstance(text, str):
        return []
    return re.findall(r"[a-z0-9]+", text.casefold())


def content_shingles(text: str) -> list[str]:
    """Return sorted SHA-256 hashes of five-token shingles for safe persistence."""
    tokens = _tokens(text)
    if len(tokens) < MIN_TOKENS:
        return []
    shingles = {
        hashlib.sha256(" ".join(tokens[index:index + SHINGLE_SIZE]).encode("utf-8")).hexdigest()
        for index in range(len(tokens) - SHINGLE_SIZE + 1)
    }
    return sorted(shingles)


def compare_article_text(text: str, prior_shingles: list[list[str]]) -> dict:
    """Compare sufficiently long text against prior shingle signatures."""
    current = set(content_shingles(text))
    if not current:
        return {
            "status": "INSUFFICIENT_CONTENT",
            "similarity": None,
            "matched_prior_indexes": [],
            "comparison_method": "five_token_shingle_jaccard_v1",
        }
    matches = []
    best = 0.0
    for index, signature in enumerate(prior_shingles):
        if not isinstance(signature, list) or not signature or any(
            not isinstance(item, str) or not re.fullmatch(r"[a-f0-9]{64}", item)
            for item in signature
        ):
            continue
        previous = set(signature)
        score = len(current & previous) / len(current | previous)
        best = max(best, score)
        if score >= HIGH_SIMILARITY_THRESHOLD:
            matches.append(index)
    status = "HIGH_TEXT_SIMILARITY" if matches else "NO_HIGH_SIMILARITY_FOUND"
    return {
        "status": status,
        "similarity": round(best, 4),
        "matched_prior_indexes": matches,
        "comparison_method": "five_token_shingle_jaccard_v1",
    }
