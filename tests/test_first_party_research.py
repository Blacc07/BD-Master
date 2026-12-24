from unittest.mock import patch

import pytest

from bd_master.research.first_party import inspect_first_party_page, _same_site


def test_same_site_accepts_subdomain_but_not_lookalike():
    assert _same_site("www.example.com", "example.com")
    assert _same_site("team.example.com", "example.com")
    assert not _same_site("example.com.attacker.test", "example.com")


def test_rejects_non_https_and_external_page():
    with pytest.raises(ValueError, match="HTTPS"):
        inspect_first_party_page("http://example.com", "https://example.com/about", "company")
    with pytest.raises(ValueError, match="official website"):
        inspect_first_party_page("https://example.com", "https://other.test/team", "team")


def test_rejects_unknown_purpose():
    with pytest.raises(ValueError, match="purpose"):
        inspect_first_party_page("https://example.com", "https://example.com/about", "crawl")


def test_rejects_private_host_before_fetch():
    with patch("bd_master.research.first_party.socket.getaddrinfo", return_value=[
        (2, 1, 6, "", ("127.0.0.1", 443))
    ]):
        with pytest.raises(ValueError, match="non-public"):
            inspect_first_party_page("https://example.com", "https://example.com/team", "team")


def test_rejects_nonstandard_port_for_page_and_redirect():
    with pytest.raises(ValueError, match="standard HTTPS port"):
        inspect_first_party_page(
            "https://example.com", "https://example.com:8443/team", "team"
        )



def test_text_extractor_preserves_bounded_jsonld_but_not_script_text():
    from bd_master.research.first_party import _TextExtractor

    parser = _TextExtractor()
    parser.feed("""
        <html><head><title>New Firm</title>
        <script type="application/ld+json">
        {"@type":"Organization","name":"New Firm","url":"https://newfirm.io"}
        </script></head>
        <body><p>Institutional market-making services</p>
        <script>window.secret = "not page text";</script></body></html>
    """)

    assert parser.title_parts == ["New Firm"]
    assert parser.text_parts == ["Institutional market-making services"]
    assert len(parser.structured_data) == 1
    assert '"New Firm"' in parser.structured_data[0]



def test_text_extractor_reads_article_publication_date_metadata():
    from bd_master.research.first_party import _TextExtractor

    parser = _TextExtractor()
    parser.feed("""
        <html><head>
        <meta property="article:published_time" content="2026-12-22T09:00:00Z">
        <script type="application/ld+json">
        {"@type":"NewsArticle","datePublished":"2026-12-21T08:00:00+00:00"}
        </script></head><body><p>Article body</p></body></html>
    """)
    assert parser.publication_dates == [
        "2026-12-22T09:00:00Z", "2026-12-21T08:00:00+00:00",
    ]
