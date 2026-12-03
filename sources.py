#!/usr/bin/env python3
"""
Source ingestion — turns a profile's `sources` block into a flat article list.

Replaces the old dependency on the sibling `super-rss-feed` repo: instead of
pulling pre-scored JSON, the personal podcast creator ingests the user's own
feeds directly. Three input kinds, mixable in one profile:

  - opml     : an OPML file listing RSS/Atom feed URLs (parsed with stdlib)
  - rss      : explicit RSS/Atom feed URLs
  - keywords : search terms — NOT fetched here; handed to search.py

Every article is normalised to the shape the scoring/generation pipeline
expects (the same shape super-rss-feed used to emit):

    {"title", "url", "summary", "body", "published", "source"}
"""

import ipaddress
import re
import socket
import threading
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests

try:
    import feedparser
except ImportError:  # ponytail: keep import soft so tests can stub it
    feedparser = None


def parse_opml(opml_path):
    """Return the list of feed URLs (outline/@xmlUrl) in an OPML file.

    Uses stdlib ElementTree (ponytail rung 2 — no dependency needed). Nested
    <outline> groups are flattened; entries without xmlUrl (folder nodes) are
    skipped.
    """
    path = Path(opml_path)
    if not path.exists():
        return []
    root = ET.parse(path).getroot()
    return [
        el.attrib["xmlUrl"]
        for el in root.iter("outline")
        if el.attrib.get("xmlUrl")
    ]


# ── Public-only fetch (ported from Cariboo Signals' _get_public) ───────────
# Feed URLs come from profiles (which the web app lets users edit) and article
# URLs from third-party feeds. Neither may reach loopback, private, link-local
# or cloud-metadata addresses, directly or through a redirect.

MAX_REDIRECTS = 5
MAX_BODY_BYTES = 10_000_000  # no feed or article page is larger; a bigger body is a trap
MAX_FETCH_SECONDS = 30       # the whole call: DNS, every redirect hop, headers and body


def public_http_url(url) -> bool:
    """True for an http(s) URL whose literal host is not loopback/private/link-local."""
    try:
        parts = urlparse((url or "").strip())
        host = (parts.hostname or "").rstrip(".")
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not host or parts.username or parts.password:
        return False
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
        if re.fullmatch(r"[0-9a-fx.]+", host):  # inet_aton forms like 127.1
            try:
                address = ipaddress.ip_address(socket.inet_aton(host))
            except OSError:
                pass
    return address is None or address.is_global


def _resolves_public(host: str) -> bool:
    """True if every address `host` resolves to is global. Fails closed."""
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
        addresses = {ipaddress.ip_address(info[4][0].split("%")[0]) for info in infos}
    except (OSError, UnicodeError, ValueError):
        return False
    return bool(addresses) and all(a.is_global for a in addresses)


def _read_capped(resp) -> bool:
    """Read resp's body into it; False (and closed) once it passes MAX_BODY_BYTES."""
    buf = bytearray()
    for chunk in resp.iter_content(65536):
        buf += chunk
        if len(buf) > MAX_BODY_BYTES:
            resp.close()
            return False
    resp._content, resp._content_consumed = bytes(buf), True
    return True


def _follow_public(url: str, **kwargs):
    """Check each hop, follow redirects by hand, read a capped body."""
    # ponytail: resolve-and-check, not resolve-and-pin. requests resolves again, so
    # a DNS answer that flips between the two lookups still gets through.
    cookies = requests.cookies.RequestsCookieJar()
    for _ in range(MAX_REDIRECTS + 1):
        if not public_http_url(url) or not _resolves_public(urlparse(url).hostname):
            return None
        resp = requests.get(url, allow_redirects=False, cookies=cookies, stream=True, **kwargs)
        if not getattr(resp, "is_redirect", False):
            return resp if _read_capped(resp) else None
        cookies.update(resp.cookies)
        url = urljoin(url, resp.headers["location"])
        resp.close()
    return None


def get_public(url: str, **kwargs):
    """requests.get for a feed- or profile-supplied URL; None if any hop isn't public.

    Also None for a body over MAX_BODY_BYTES or a call over MAX_FETCH_SECONDS.
    """
    # ponytail: a daemon thread + join(), not a deadline between chunks — a server
    # dripping one byte at a time never reaches a between-chunks check.
    box: dict = {}

    def run() -> None:
        try:
            box["resp"] = _follow_public(url, **kwargs)
        except Exception as exc:  # re-raised in the caller's thread
            box["exc"] = exc

    worker = threading.Thread(target=run, daemon=True, name="get-public")
    worker.start()
    worker.join(MAX_FETCH_SECONDS)
    if worker.is_alive():
        return None
    if "exc" in box:
        raise box["exc"]
    return box["resp"]


def _normalize_entry(entry, source):
    """Map one feedparser entry to the pipeline's article dict."""
    return {
        "title": entry.get("title", "").strip(),
        "url": entry.get("link", "").strip(),
        # feedparser exposes the short blurb as `summary`; full text (when the
        # feed carries it) lives in content[].value.
        "summary": entry.get("summary", "").strip(),
        "body": (entry.get("content", [{}])[0].get("value", "")
                 if entry.get("content") else "").strip(),
        "published": entry.get("published", entry.get("updated", "")),
        # Aggregator feeds (Google News) name the real outlet per item;
        # attribute to it, not the aggregator (TRACE source integrity).
        "source": (entry.get("source") or {}).get("title") or source,
    }


def fetch_feed(feed_url):
    """Fetch and normalise a single RSS/Atom feed. Returns [] on any failure."""
    if feedparser is None:
        raise RuntimeError("feedparser not installed — add it to requirements.txt")
    try:
        # Fetch through the guard, then parse bytes: feedparser.parse(url) would
        # fetch any URL a profile names, private addresses included.
        resp = get_public(feed_url, timeout=20, headers={
            "User-Agent": "PersonalPodcastCreator/1.0 (personal use)"})
        if resp is None:
            print(f"  ⚠️  feed skipped (not a public URL, too large or too slow): {feed_url}")
            return []
        resp.raise_for_status()
        parsed = feedparser.parse(resp.content)
    except Exception as e:  # feedparser is lenient, but network layer can throw
        print(f"  ⚠️  feed fetch failed for {feed_url}: {e}")
        return []
    source = parsed.feed.get("title", feed_url) if getattr(parsed, "feed", None) else feed_url
    return [_normalize_entry(e, source) for e in parsed.entries if e.get("link")]


def _dedup_by_url(articles):
    """Drop duplicate URLs, preserving first-seen order."""
    seen, out = set(), []
    for a in articles:
        url = a.get("url", "")
        if url and url not in seen:
            seen.add(url)
            out.append(a)
    return out


def gather_feed_articles(profile):
    """Collect articles from a profile's OPML + explicit RSS feeds.

    Keyword sources are intentionally excluded here — they are search inputs,
    resolved by search.py. Returns a URL-deduplicated list.
    """
    sources = profile.get("sources", {})
    feed_urls = list(sources.get("rss", []))
    if sources.get("opml"):
        feed_urls.extend(parse_opml(sources["opml"]))

    articles = []
    for url in feed_urls:
        articles.extend(fetch_feed(url))
    return _dedup_by_url(articles)


if __name__ == "__main__":
    import sys
    from config_loader import load_podcast_profile

    name = sys.argv[1] if len(sys.argv) > 1 else "cariboo-signals"
    profile = load_podcast_profile(name)
    arts = gather_feed_articles(profile)
    print(f"Profile '{name}': {len(arts)} feed articles")
    for a in arts[:10]:
        print(f"  - [{a['source']}] {a['title']}")
