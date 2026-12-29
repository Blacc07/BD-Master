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


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/?access_token=secret-value",
        "https://example.com/#private-key=secret-value",
        "https://example.com/?token=secret-value",
        "https://example.com/?%20access_token%20=secret-value",
        "https://example.com/?access%20token=secret-value",
        "https://example.com/?%2574oken%253Dsecret-value",
        "https://example.com/?clientsecret=",
        "https://example.com/?access%255Ftoken=",
        "https://example.com/?ａｃｃｅｓｓ＿ｔｏｋｅｎ=secret-value",
        "https://example.com/?%252574oken%25253Dsecret-value",
        "https://example.com/?q=Bearer%20abcdefghijklmnop",
        "https://example.com/?q=%0A",
        "https://example.com/?q=%5C",
        "https://@example.com/about",
        "https://example.com/path with spaces",
        r"https://example.com\path",
        "https://example.com/path\\x00evil",
    ],
)
def test_rejects_credential_and_ambiguous_first_party_urls_before_fetch(url):
    with patch("bd_master.research.first_party.socket.getaddrinfo") as resolve:
        with pytest.raises(ValueError, match="Research URLs"):
            inspect_first_party_page(url, "https://example.com/about", "company")
        resolve.assert_not_called()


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



@pytest.mark.parametrize(
    "href,label",
    [
        ("/about?token=supersecretvalue", "Company"),
        ("/about?token=x", "Company"),
        ("/about?api_key=anothersecretvalue", "Company"),
        ("/about?%74oken=supersecretvalue", "Company"),
        ("/about?token%3Dsupersecretvalue", "Company"),
        ("/about?%2574oken=supersecretvalue", "Company"),
        ("/about?token%253Dsupersecretvalue", "Company"),
        ("/about?token%25253Dsupersecretvalue", "Company"),
        ("/about", "token=supersecretvalue"),
        ("/about", "key: anothersecretvalue"),
        ("/about", "key: ab"),
    ],
)
def test_link_extractor_omits_credential_bearing_links(href, label):
    from html import escape
    from bd_master.research.first_party import _LinkExtractor

    parser = _LinkExtractor()
    parser.feed(
        '<a href="' + escape(href, quote=True) + '">'
        + escape(label)
        + '</a>'
    )

    assert parser.links == []


def test_link_extractor_keeps_safe_first_party_link():
    from bd_master.research.first_party import _LinkExtractor

    parser = _LinkExtractor()
    parser.feed('<a href="/leadership">Executive leadership</a>')

    assert parser.links == [("/leadership", "Executive leadership")]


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



@pytest.mark.parametrize(
    "fragments",
    [
        ["to", "ken=supersecretvalue"],
        ["ａｐｉ＿", "ｋｅｙ＝leakedsecretvalue"],
        ["safe company text", "access", "_token=leakedsecretvalue"],
    ],
)
def test_safe_text_fragments_rejects_credentials_split_by_html_markup(fragments):
    from bd_master.research.first_party import _safe_text_fragments

    assert _safe_text_fragments(fragments) == []


def test_text_extractor_rejects_credentials_split_across_html_elements():
    from bd_master.research.first_party import _TextExtractor, _safe_text_fragments

    parser = _TextExtractor()
    parser.feed("""
        <html><head><title>api_key<b>=leakedsecretvalue</b></title></head>
        <body><p>Institutional services</p>
        <p>ａｐｉ＿ｋｅｙ<em>＝leakedsecretvalue</em></p></body></html>
    """)

    assert parser.title_parts
    assert _safe_text_fragments(parser.title_parts) == []
    assert _safe_text_fragments(parser.text_parts) == []


def test_safe_text_fragments_preserves_unrelated_text():
    from bd_master.research.first_party import _safe_text_fragments

    fragments = ["Institutional ", "market-making ", "services"]
    assert _safe_text_fragments(fragments) == fragments


def test_text_extractor_omits_credential_like_plain_text_and_title():
    from bd_master.research.first_party import _TextExtractor

    parser = _TextExtractor()
    parser.feed("""
        <html><head><title>token=supersecretvalue</title></head>
        <body><p>Normal company description.</p>
        <p>key: anothersecretvalue</p>
        <p>ａｐｉ＿ｋｅｙ＝leakedsecretvalue</p>
        <p>Institutional services and market activity.</p></body></html>
    """)

    assert parser.title_parts == []
    assert parser.text_parts == [
        "Normal company description.",
        "Institutional services and market activity.",
    ]


@pytest.mark.parametrize(
    "metadata",
    [
        '<meta property="article:published_time" content="token=supersecretvalue">',
        '<meta property="article:published_time" content="key: anothersecretvalue">',
        '<meta property="article:published_time" content="ｔｏｋｅｎ＝supersecretvalue">',
        '<time itemprop="datePublished" datetime="token=supersecretvalue"></time>',
        '<time pubdate datetime="key=anothersecretvalue"></time>',
    ],
)
def test_text_extractor_omits_credential_like_date_metadata(metadata):
    from bd_master.research.first_party import _TextExtractor

    parser = _TextExtractor()
    parser.feed("<html><head>" + metadata + "</head><body>Safe text</body></html>")

    assert parser.publication_dates == []
    assert parser.text_parts == ["Safe text"]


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



def test_pinned_https_handler_connects_to_validated_ip_and_keeps_tls_hostname():
    from bd_master.research.first_party import _PinnedHTTPSHandler

    observed = {}

    class FakeTLSContext:
        verify_mode = 2  # ssl.CERT_REQUIRED
        check_hostname = True
        post_handshake_auth = False

        def set_alpn_protocols(self, protocols):
            observed["alpn_protocols"] = protocols

        def wrap_socket(self, raw_socket, server_hostname):
            observed["raw_socket"] = raw_socket
            observed["server_hostname"] = server_hostname
            return "wrapped-socket"

    handler = _PinnedHTTPSHandler()
    handler._context = FakeTLSContext()
    request = __import__("urllib.request", fromlist=["Request"]).Request(
        "https://issuer.example/research"
    )

    def fake_do_open(connection_factory, req):
        connection = connection_factory(
            "issuer.example", timeout=5, context=handler._context
        )
        observed["pinned_ip"] = connection._pinned_ip
        connection.connect()
        return "response"

    with patch("bd_master.research.first_party.socket.getaddrinfo", return_value=[
        (2, 1, 6, "", ("93.184.216.34", 443)),
    ]), patch("bd_master.research.first_party.socket.create_connection", return_value="raw-socket") as connect, patch.object(
        handler, "do_open", side_effect=fake_do_open
    ):
        assert handler.https_open(request) == "response"

    assert observed["pinned_ip"] == "93.184.216.34"
    assert connect.call_args.args[0] == ("93.184.216.34", 443)
    assert observed["server_hostname"] == "issuer.example"
    assert observed["raw_socket"] == "raw-socket"


def test_pinned_https_handler_rejects_mixed_public_and_private_dns_answers():
    from bd_master.research.first_party import _PinnedHTTPSHandler

    request = __import__("urllib.request", fromlist=["Request"]).Request(
        "https://issuer.example/research"
    )
    handler = _PinnedHTTPSHandler()
    with patch("bd_master.research.first_party.socket.getaddrinfo", return_value=[
        (2, 1, 6, "", ("93.184.216.34", 443)),
        (2, 1, 6, "", ("10.0.0.8", 443)),
    ]):
        with pytest.raises(ValueError, match="non-public"):
            handler.https_open(request)



def test_text_extractor_handles_deep_untrusted_jsonld_without_recursion_error():
    from bd_master.research.first_party import _TextExtractor

    raw = '{"datePublished":"2026-12-22T09:00:00Z"}'
    raw = '{"nested":' * 12000 + raw + '}' * 12000
    parser = _TextExtractor()
    parser.feed(
        '<script type="application/ld+json">' + raw + '</script>'
    )

    assert parser.structured_data == []
    assert parser.publication_dates == []


@pytest.mark.parametrize(
    "raw",
    [
        r'{"\u0074oken":"sensitive-value","datePublished":"2026-12-22T09:00:00Z"}',
        r'{"nested":{"\u0061pi\u0020key":"sensitive-value"},"datePublished":"2026-12-22T09:00:00Z"}',
        r'{"access\u005f\u005ftoken":"sensitive-value","datePublished":"2026-12-22T09:00:00Z"}',
        r'{"client\u0073ecret":"sensitive-value","datePublished":"2026-12-22T09:00:00Z"}',
        r'{"description":"token\u003dsecret-value","datePublished":"2026-12-22T09:00:00Z"}',
        r'{"description":"token\u003dsecret-value","description":"safe","datePublished":"2026-12-22T09:00:00Z"}',
    ],
)
def test_text_extractor_omits_jsonld_with_unicode_escaped_credentials(raw):
    from bd_master.research.first_party import _TextExtractor

    parser = _TextExtractor()
    parser.feed(
        '<script type="application/ld+json">' + raw + '</script>'
    )

    assert parser.structured_data == []
    assert parser.publication_dates == []

def test_text_extractor_omits_jsonld_with_unicode_compatibility_credential_keys():
    from bd_master.research.first_party import _TextExtractor

    parser = _TextExtractor()
    parser.feed(
        '<script type="application/ld+json">'
        '{"ａｃｃｅｓｓ＿ｔｏｋｅｎ":"secret-value"}'
        '</script>'
    )

    assert parser.structured_data == []
    assert parser.publication_dates == []


def test_text_extractor_omits_jsonld_with_credentials_embedded_in_keys():
    from bd_master.research.first_party import _TextExtractor

    parser = _TextExtractor()
    parser.feed(
        '<script type="application/ld+json">'
        '{"details":{"nested token=leaked-secret":"metadata"}}'
        '</script>'
    )

    assert parser.structured_data == []
    assert parser.publication_dates == []


def test_text_extractor_preserves_jsonld_with_finite_numeric_values():
    from bd_master.research.first_party import _TextExtractor

    parser = _TextExtractor()
    raw = (
        '<script type="application/ld+json">'
        '{"@type":"Organization","rating":4.5,"growth":1e-12}'
        '</script>'
    )
    parser.feed(raw)

    assert len(parser.structured_data) == 1
    assert parser.publication_dates == []


@pytest.mark.parametrize(
    "raw",
    [
        '{"@type":"Organization","description":NaN}',
        '{"@type":"Organization","description":Infinity}',
        '{"@type":"Organization","description":-Infinity}',
        '{"@type":"Organization","description":1e999}',
    ],
)
def test_text_extractor_omits_jsonld_with_non_finite_or_nonstandard_numbers(raw):
    from bd_master.research.first_party import _TextExtractor

    parser = _TextExtractor()
    parser.feed('<script type="application/ld+json">' + raw + '</script>')

    assert parser.structured_data == []
    assert parser.publication_dates == []


def test_text_extractor_omits_jsonld_with_duplicate_object_keys():
    from bd_master.research.first_party import _TextExtractor

    parser = _TextExtractor()
    parser.feed(
        '<script type="application/ld+json">'
        '{"datePublished":"2026-12-22T09:00:00Z",'
        '"datePublished":"2025-01-01T00:00:00Z",'
        '"description":"ordinary public text"}'
        '</script>'
    )

    assert parser.structured_data == []
    assert parser.publication_dates == []


def test_text_extractor_omits_case_colliding_publication_date_keys():
    from bd_master.research.first_party import _TextExtractor

    parser = _TextExtractor()
    parser.feed(
        '<script type="application/ld+json">'
        '{"datePublished":"2026-12-22T09:00:00Z",'
        '"DATEPUBLISHED":"2025-01-01T00:00:00Z"}'
        '</script>'
    )

    assert parser.structured_data == []
    assert parser.publication_dates == []


def test_text_extractor_caps_jsonld_publication_date_extraction():
    import json
    from bd_master.research.first_party import _TextExtractor

    raw = json.dumps([
        {"datePublished": f"2026-12-{(index % 28) + 1:02d}T09:00:00Z"}
        for index in range(150)
    ])
    meta = "".join(
        f'<meta property="article:published_time" content="2026-12-{(index % 28) + 1:02d}T09:00:00Z">'
        for index in range(150)
    )
    parser = _TextExtractor()
    parser.feed(
        '<head>' + meta + '</head>'
        + '<script type="application/ld+json">' + raw + '</script>'
    )

    assert len(parser.publication_dates) == 100



def test_text_extractor_omits_credential_bearing_jsonld():
    from bd_master.research.first_party import _TextExtractor

    parser = _TextExtractor()
    parser.feed("""
        <script type="application/ld+json">
        {"@type":"Organization"," access  token ":"secret-token-value",
         "datePublished":"2026-12-22T09:00:00Z"}
        </script>
    """)

    assert parser.structured_data == []
    assert parser.publication_dates == []



@pytest.mark.parametrize("credential_key", ["token", "key", "TOKEN", "api key"])
def test_text_extractor_omits_jsonld_with_bare_credential_fields(credential_key):
    import json
    from bd_master.research.first_party import _TextExtractor

    payload = {
        "@type": "Organization",
        credential_key: "sensitive-provider-value",
        "datePublished": "2026-12-22T09:00:00Z",
    }
    parser = _TextExtractor()
    parser.feed(
        '<script type="application/ld+json">'
        + json.dumps(payload)
        + '</script>'
    )

    assert parser.structured_data == []
    assert parser.publication_dates == []


@pytest.mark.parametrize(
    "payload",
    [
        {"@type": "Organization", "description": "ａｐｉ＿ｋｅｙ＝leakedsecretvalue"},
        {"@type": "Organization", "profile": {"notes": "ｔｏｋｅｎ＝leakedsecretvalue"}},
        {"@type": "Organization", "profile": {"notes": "Bearer abcdefghijklmnop"}},
    ],
)
def test_text_extractor_omits_jsonld_with_unicode_or_escaped_credential_values(payload):
    import json
    from bd_master.research.first_party import _TextExtractor

    parser = _TextExtractor()
    parser.feed(
        '<script type="application/ld+json">'
        + json.dumps(payload, ensure_ascii=True)
        + '</script>'
    )

    assert parser.structured_data == []
    assert parser.publication_dates == []


def test_text_extractor_omits_oversized_malformed_jsonld_chunk():
    from bd_master.research.first_party import _TextExtractor

    parser = _TextExtractor()
    parser.feed(
        '<script type="application/ld+json">'
        + ("x" * 250_000)
        + '</script>'
    )

    assert parser.structured_data == []
    assert parser.publication_dates == []
