from bd_master.research.article_similarity import (
    compare_article_text,
    content_shingles,
)


def long_article():
    return " ".join(
        f"Example Markets provides institutional liquidity through systematic market making for digital asset venues and professional counterparties number{index}."
        for index in range(18)
    )


def test_near_duplicate_article_is_flagged_as_similarity_only():
    original = long_article()
    paraphrased = original.replace("professional counterparties", "professional trading counterparties", 1)
    result = compare_article_text(paraphrased, [content_shingles(original)])
    assert result["status"] == "HIGH_TEXT_SIMILARITY"
    assert result["similarity"] >= 0.82
    assert result["matched_prior_indexes"] == [0]
    assert result["comparison_method"] == "five_token_shingle_jaccard_v1"


def test_short_content_is_not_compared():
    result = compare_article_text("Example Markets provides liquidity.", [content_shingles(long_article())])
    assert result["status"] == "INSUFFICIENT_CONTENT"
    assert result["similarity"] is None


def test_unrelated_long_content_does_not_match():
    unrelated = " ".join(
        f"Oceanographic research measures marine biodiversity and coastal temperature variation specimen{index}."
        for index in range(30)
    )
    result = compare_article_text(unrelated, [content_shingles(long_article())])
    assert result["status"] == "NO_HIGH_SIMILARITY_FOUND"
    assert result["matched_prior_indexes"] == []
