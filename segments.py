#!/usr/bin/env python3
"""
Segments — one episode, several independently-sourced news blocks.

A profile may carry an optional `segments` list. Each segment has its own
sources and its own story quota, and is ranked on its own, so a busy news day
in one area can't crowd the others out of the episode. Without `segments`
the pipeline behaves exactly as before.

    "segments": [
      {"title": "Packaging & Craft Beverage",
       "focus": "one line telling the ranker what belongs here",
       "stories": 5,
       "sources": {"rss": [...], "keywords": [...]}}
    ]

Cost: one batched Haiku scoring call per segment instead of one per episode
(three small calls for a three-segment show). No other API change.
"""

from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import ranking
import search
import sources


def _published_at(article):
    """Best-effort parse of an article's published string; None if unknown."""
    raw = (article.get("published") or "").strip()
    if not raw:
        return None
    try:
        dt = parsedate_to_datetime(raw)  # RFC 2822, what RSS uses
    except (TypeError, ValueError):
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))  # Atom
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def filter_recent(articles, max_age_hours, now=None):
    """Drop articles older than max_age_hours. Undated articles are kept
    (search results often carry no date; ranking + history dedup still apply)."""
    if not max_age_hours:
        return articles
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=float(max_age_hours))
    kept = []
    for a in articles:
        dt = _published_at(a)
        if dt is None or dt >= cutoff:
            kept.append(a)
    return kept


def segment_profile(profile, seg):
    """A profile view scoped to one segment, for ingest + ranking."""
    return {
        **profile,
        "title": f"{profile['title']} — {seg['title']}",
        "tagline": seg.get("focus") or seg["title"],
        "sources": seg.get("sources", {}),
        # A segment may score stories with its own lens (e.g. straight news)
        "editorial_lens": seg.get("editorial_lens") or profile.get("editorial_lens", ""),
    }


def gather_and_rank_segments(profile, plan, client=None, podcasts_dir=None):
    """Ingest and rank each segment separately.

    Returns (selected, evolving_context). `selected` is ordered segment by
    segment, and every article carries `_segment` (the segment title) so the
    script prompt can group stories on air.
    """
    seen_urls = set()
    selected, evolving_parts = [], []
    max_age = profile.get("max_age_hours")

    for seg in profile["segments"]:
        sub = segment_profile(profile, seg)
        raw = sources.gather_feed_articles(sub) + search.gather_keyword_articles(sub)
        raw = filter_recent(raw, max_age)

        # A story can appear in two segments' feeds — keep it in the first.
        fresh = []
        for a in raw:
            url = a.get("url", "")
            if url and url not in seen_urls:
                seen_urls.add(url)
                fresh.append(a)
        print(f"📥 [{seg['title']}] {len(fresh)} candidate articles")
        if not fresh:
            continue

        seg_plan = {**plan, "article_count": int(seg.get("stories", 4))}
        picks, evolving = ranking.rank_and_select(
            fresh, sub, seg_plan, client=client, podcasts_dir=podcasts_dir)
        for a in picks:
            a["_segment"] = seg["title"]
        selected.extend(picks)
        if evolving:
            evolving_parts.append(evolving)

    return selected, "\n".join(evolving_parts)


def total_stories(profile):
    return sum(int(s.get("stories", 4)) for s in profile.get("segments", []))
