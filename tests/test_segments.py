"""Segmented episodes: per-segment quotas, cross-segment dedup, recency, prompts."""

from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import podcast_generator as pg
import segments
from config_loader import load_podcast_profile
from episode_plan import build_episode_plan


def _art(url, title, hours_old=1, source="Feed"):
    when = datetime.now(timezone.utc) - timedelta(hours=hours_old)
    return {"url": url, "title": title, "summary": "", "source": source,
            "published": format_datetime(when)}


def test_filter_recent_drops_old_keeps_undated():
    arts = [_art("a", "new", 2), _art("b", "old", 100),
            {"url": "c", "title": "undated", "published": ""}]
    kept = segments.filter_recent(arts, 48)
    assert [a["url"] for a in kept] == ["a", "c"]
    assert segments.filter_recent(arts, None) == arts


def test_segments_rank_separately_with_quotas(monkeypatch, tmp_path):
    profile = load_podcast_profile("proper-pack-daily")
    feeds = {
        "Packaging & Craft Beverage": [_art(f"p{i}", f"PakTech carrier story {i}") for i in range(9)]
                                      + [_art("shared", "Tariff on aluminum cans")],
        "National: Markets & Business": [_art(f"m{i}", f"Fed rates story {i}") for i in range(9)]
                              + [_art("shared", "Tariff on aluminum cans")],
        "Global": [_art(f"w{i}", f"World story {i}") for i in range(9)]
                 + [_art("stale", "Old world story", hours_old=200)],
        "Milwaukee & Wisconsin": [_art(f"k{i}", f"Milwaukee story {i}") for i in range(9)],
    }
    monkeypatch.setattr(segments.sources, "gather_feed_articles",
                        lambda sub: list(feeds[sub["title"].split(" — ", 1)[1]]))
    monkeypatch.setattr(segments.search, "gather_keyword_articles", lambda sub: [])

    plan = build_episode_plan(profile)
    selected, _ = segments.gather_and_rank_segments(profile, plan, client=None,
                                                    podcasts_dir=tmp_path)

    by_seg = {}
    for a in selected:
        by_seg.setdefault(a["_segment"], []).append(a["url"])
    assert [len(by_seg[s["title"]]) for s in profile["segments"]] == \
        [s["stories"] for s in profile["segments"]]
    assert sum(u == "shared" for u in (a["url"] for a in selected)) <= 1
    assert "shared" not in by_seg["National: Markets & Business"]
    assert "stale" not in by_seg["Global"]
    # Output stays grouped in segment order
    order = [a["_segment"] for a in selected]
    assert order == sorted(order, key=[s["title"] for s in profile["segments"]].index)


def test_prompts_group_by_segment_and_keep_trace_rules():
    profile = load_podcast_profile("proper-pack-daily")
    plan = build_episode_plan(profile)
    system = pg.build_system_prompt(profile, plan)
    assert "SEGMENTS:" in system and "1. Packaging & Craft Beverage" in system
    assert "Proper Pack" in system                 # editorial_lens override
    assert "SOURCE INTEGRITY" in system            # TRACE rules untouched
    assert "Do not mention corrections" in system  # spoken credits off for this show

    block = pg._sources_block([
        {"title": "A", "_segment": "Packaging & Craft Beverage"},
        {"title": "B", "_segment": "Packaging & Craft Beverage"},
        {"title": "C", "_segment": "Global"},
    ])
    assert block.count("=== SEGMENT:") == 2


def test_google_news_items_attributed_to_outlet():
    import sources
    entry = {"title": "Story - WSJ", "link": "https://x", "source": {"title": "The Wall Street Journal"}}
    assert sources._normalize_entry(entry, "Google News")["source"] == "The Wall Street Journal"
    assert sources._normalize_entry({"title": "t", "link": "u"}, "Brewbound")["source"] == "Brewbound"


def test_clustering_sees_only_shortlist(monkeypatch, tmp_path):
    import ranking
    seen = {}

    def fake_cluster(arts, topic, client=None, model=None):
        seen["n"] = len(arts)
        return arts

    monkeypatch.setattr(ranking, "cluster_and_rescore_corpus", fake_cluster)
    arts = [_art(f"u{i}", f"story {i}") for i in range(120)]
    profile = load_podcast_profile("proper-pack-daily")
    picks, _ = ranking.rank_and_select(arts, profile, {"article_count": 5, "fetch_bodies": False},
                                       client=None, podcasts_dir=tmp_path)
    assert seen["n"] == 30 and len(picks) == 5


def test_segment_lens_overrides_show_lens():
    profile = load_podcast_profile("proper-pack-daily")
    by = {s["title"]: s for s in profile["segments"]}
    assert "can carriers" in segments.segment_profile(profile, by["Packaging & Craft Beverage"])["editorial_lens"]
    glob = segments.segment_profile(profile, by["Global"])["editorial_lens"]
    assert "Proper Pack" not in glob and "carrier" not in glob
    assert [s["title"] for s in profile["segments"]][0] == "Packaging & Craft Beverage"


def test_spoken_credits_opt_out():
    profile = load_podcast_profile("proper-pack-daily")
    assert profile["spoken_credits"] is False
    script = "**RILEY:** Bye."
    assert pg.append_spoken_disclosure(script, profile) == script
    system = pg.build_system_prompt(profile, build_episode_plan(profile))
    assert "Do not mention corrections" in system
    assert "Mention listeners can send corrections" not in system
    # Feed-level TRACE disclosure is untouched
    import trace as trace_mod
    assert "AI-generated" in trace_mod.spoken_disclosure(profile["trace"])
    sample = load_podcast_profile("sample")
    assert "TRACE" in pg.append_spoken_disclosure(script, sample)
