"""Tests for source ingestion (OPML parsing + RSS normalisation)."""

import types
import sources


OPML = """<?xml version="1.0"?>
<opml version="2.0"><body>
  <outline text="Group">
    <outline type="rss" xmlUrl="https://a.example/feed.xml"/>
    <outline type="rss" xmlUrl="https://b.example/feed.xml"/>
  </outline>
  <outline text="FolderWithoutFeed"/>
</body></opml>
"""


def test_parse_opml_flattens_and_skips_folders(tmp_path):
    f = tmp_path / "feeds.opml"
    f.write_text(OPML)
    assert sources.parse_opml(f) == [
        "https://a.example/feed.xml",
        "https://b.example/feed.xml",
    ]


def test_parse_opml_missing_file_returns_empty(tmp_path):
    assert sources.parse_opml(tmp_path / "nope.opml") == []


def test_normalize_entry_maps_fields():
    entry = {
        "title": " Hello ",
        "link": " https://x.example/a ",
        "summary": "blurb",
        "content": [{"value": "full body"}],
        "published": "2026-07-01",
    }
    a = sources._normalize_entry(entry, "Src")
    assert a == {
        "title": "Hello",
        "url": "https://x.example/a",
        "summary": "blurb",
        "body": "full body",
        "published": "2026-07-01",
        "source": "Src",
    }


def test_gather_feed_articles_dedups_by_url(monkeypatch, tmp_path):
    f = tmp_path / "feeds.opml"
    f.write_text(OPML)

    def fake_parse(body):
        return types.SimpleNamespace(
            feed={"title": f"Feed {body[-10:]!r}"},
            entries=[{"title": "Same", "link": "https://dup.example/1", "summary": "s"}],
        )

    monkeypatch.setattr(sources, "feedparser", types.SimpleNamespace(parse=fake_parse))
    monkeypatch.setattr(sources, "get_public", lambda url, **kw: types.SimpleNamespace(
        content=url.encode(), raise_for_status=lambda: None))
    profile = {"sources": {"opml": str(f), "rss": ["https://c.example/feed.xml"]}}
    arts = sources.gather_feed_articles(profile)
    # three feeds all yield the same URL → one article after dedup
    assert len(arts) == 1
    assert arts[0]["url"] == "https://dup.example/1"


def test_fetch_feed_swallows_errors(monkeypatch):
    def boom(url):
        raise RuntimeError("network down")

    monkeypatch.setattr(sources, "feedparser", types.SimpleNamespace(parse=boom))
    assert sources.fetch_feed("https://x.example/feed.xml") == []


def test_fetch_feed_skips_non_public_url(monkeypatch):
    """A profile feed URL that fails the public-address guard is never parsed."""
    def must_not_parse(body):
        raise AssertionError("parsed a blocked feed")

    monkeypatch.setattr(sources, "feedparser", types.SimpleNamespace(parse=must_not_parse))
    monkeypatch.setattr(sources, "get_public", lambda url, **kw: None)
    assert sources.fetch_feed("http://169.254.169.254/latest/meta-data") == []


def test_public_http_url_blocks_private_and_odd_hosts():
    for url in ("http://127.0.0.1/", "http://127.1/", "http://localhost:8080/",
                "http://10.0.0.5/feed", "http://169.254.169.254/", "http://[::1]/",
                "http://printer.local/", "file:///etc/passwd", "http://user:pw@example.com/",
                "ftp://example.com/", ""):
        assert not sources.public_http_url(url), url
    assert sources.public_http_url("https://example.com/feed.xml")
    assert sources.public_http_url("http://8.8.8.8/")


def test_get_public_refuses_name_resolving_to_private(monkeypatch):
    monkeypatch.setattr(sources.socket, "getaddrinfo",
                        lambda *a, **k: [(None, None, None, None, ("10.1.2.3", 0))])
    monkeypatch.setattr(sources.requests, "get",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("fetched")))
    assert sources.get_public("https://intranet.example.com/") is None


def test_get_public_checks_every_redirect_hop(monkeypatch):
    """A public URL that redirects to a private address stops at the redirect."""
    monkeypatch.setattr(sources.socket, "getaddrinfo",
                        lambda *a, **k: [(None, None, None, None, ("93.184.216.34", 0))])
    calls = []

    def fake_get(url, **kw):
        calls.append(url)
        return types.SimpleNamespace(is_redirect=True, cookies={},
                                     headers={"location": "http://127.0.0.1/admin"},
                                     close=lambda: None)

    monkeypatch.setattr(sources.requests, "get", fake_get)
    assert sources.get_public("https://example.com/feed") is None
    assert calls == ["https://example.com/feed"]


def test_get_public_caps_body(monkeypatch):
    monkeypatch.setattr(sources.socket, "getaddrinfo",
                        lambda *a, **k: [(None, None, None, None, ("93.184.216.34", 0))])
    monkeypatch.setattr(sources, "MAX_BODY_BYTES", 10)
    resp = types.SimpleNamespace(is_redirect=False, close=lambda: None,
                                 iter_content=lambda n: iter([b"x" * 8, b"x" * 8]))
    monkeypatch.setattr(sources.requests, "get", lambda url, **kw: resp)
    assert sources.get_public("https://example.com/huge") is None
