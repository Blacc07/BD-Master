from bd_master.research.corroboration_graph import build_corroboration_graph


def _signature(*values):
    return [value * 64 for value in values]


def test_graph_reports_cross_publisher_exact_and_near_duplicate_edges():
    graph = build_corroboration_graph([
        {
            "source_url": "https://publisher-one.example/story",
            "publisher_domain": "publisher-one.example",
            "content_fingerprint": "same-fingerprint",
            "content_shingles": _signature("a", "b"),
        },
        {
            "source_url": "https://publisher-two.example/story",
            "publisher_domain": "publisher-two.example",
            "content_fingerprint": "same-fingerprint",
            "content_shingles": _signature("a", "b"),
        },
        {
            "source_url": "https://publisher-three.example/story",
            "publisher_domain": "publisher-three.example",
            "content_fingerprint": "different-fingerprint",
            "content_shingles": _signature("a", "b", "c"),
        },
    ], similarity_threshold=0.5)
    relationships = [edge["relationship"] for edge in graph["edges"]]
    assert "EXACT_CONTENT_MATCH" in relationships
    assert "HIGH_TEXT_SIMILARITY" in relationships
    assert graph["publisher_independence_verified"] is False
    assert graph["qualification_usable"] is False
    assert all(edge["qualification_usable"] is False for edge in graph["edges"])


def test_graph_reports_registry_relationship_without_claiming_independence():
    registry = {
        "version": 1,
        "publishers": {
            "one.example": {
                "domain": "one.example", "status": "VERIFIED",
                "publisher_group_id": "group-a", "legal_owner_id": "owner-a",
                "editorial_control_id": "control-a",
                "evidence_urls": ["https://one.example/about"],
                "verified_at": "2026-12-25T10:00:00+00:00",
            },
            "two.example": {
                "domain": "two.example", "status": "VERIFIED",
                "publisher_group_id": "group-a", "legal_owner_id": "owner-a",
                "editorial_control_id": "control-a",
                "evidence_urls": ["https://two.example/about"],
                "verified_at": "2026-12-25T10:00:00+00:00",
            },
        },
    }
    graph = build_corroboration_graph([
        {"source_url": "https://one.example/a"},
        {"source_url": "https://two.example/b"},
    ], publisher_registry=registry)
    relationships = {edge["relationship"] for edge in graph["edges"]}
    assert relationships == {
        "SAME_PUBLISHER_GROUP", "SHARED_LEGAL_OWNER", "SHARED_EDITORIAL_CONTROL",
    }
    assert graph["publisher_independence_verified"] is False


def test_graph_rejects_invalid_candidates_and_threshold():
    import pytest

    with pytest.raises(ValueError, match="list of objects"):
        build_corroboration_graph([None])
    with pytest.raises(ValueError, match="similarity_threshold"):
        build_corroboration_graph([], similarity_threshold=0)



def test_graph_does_not_compare_articles_for_different_companies():
    graph = build_corroboration_graph([
        {
            "company_id": "company-a",
            "source_url": "https://publisher-one.example/story",
            "content_fingerprint": "same-fingerprint",
            "content_shingles": _signature("a", "b"),
        },
        {
            "company_id": "company-b",
            "source_url": "https://publisher-two.example/story",
            "content_fingerprint": "same-fingerprint",
            "content_shingles": _signature("a", "b"),
        },
    ])
    assert graph["edges"] == []
