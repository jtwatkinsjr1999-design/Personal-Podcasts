# Proper Pack Daily — setup

## Resume here (current state)

- **Live:** runs every weekday at 10:30 UTC (4:30 a.m. Central winter). Feed: https://jtwatkinsjr1999-design.github.io/Personal-Podcasts/shows/proper-pack-daily/feed.xml
- **Everything is in this repo.** To change the show, edit `config/profiles/proper-pack-daily.json` (sources, stories per segment, length, the `editorial_lens` paragraph that tells the hosts who the listener is) and push.
- **Debugging a bad episode:** read `shows/proper-pack-daily/last_run.log` (written every run) and that day's `podcasts/podcast_script_<date>.txt`.
- **Re-running a day:** Actions → Generate Podcasts → Run workflow → profile `proper-pack-daily`. If that day already has an episode, either tick "Force" or delete that day's files in `shows/proper-pack-daily/podcasts/` first (deleting is cleaner: the dedup step otherwise treats that day's stories as already covered).
- **Secrets** (repo Settings → Secrets → Actions): `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`. OpenAI is prepaid; keep auto-recharge on or audio stops.
- **Cover art:** `shows/proper-pack-daily/cover.jpg`, rebuilt with `tools/make_cover.py` from the official logo in OneDrive Marketing/Branding/Logo.

### Decisions so far
- One show, four segments in this order, each with its own quota: Packaging & Craft Beverage 4, Milwaukee & Wisconsin 2, National: Markets & Business 4, Global 2. ~15 min. (Cut from 17 stories on Dec 4: too information-dense to follow by ear.)
- Pacing and tone rules live in the profile's `editorial_lens`: one main point and at most two numbers per story, a one-line takeaway, segment recaps; warm and upbeat, serious stories handled without dwelling, end segments on a constructive note.
- No spoken credits or corrections plug (`"spoken_credits": false`). The AI disclosure and corrections email remain in the feed's TRACE block and the show notes; TRACE transparency self-score lowered 4 → 3 to match.
- Proper Pack is mentioned only in the Packaging segment. The other three are straight news with no tie-ins to Proper Pack (each segment has its own `editorial_lens`, used for ranking too).
- Hosts are independent journalists, not Proper Pack staff. They never say "we/our" about Proper Pack or state facts about its sales or customers.
- Politics reported neutrally.
- EU packaging regulation left out (covered by the separate reg-monitor digest).
- Fixes to the upstream repo: artifact commit step (commit before rebase), same-story clustering on a top-candidate shortlist (the full batch overflowed), Google News items credited to the real outlet.

A ~17-minute, two-host news briefing generated every weekday morning, in four segments:

| Segment | Stories | Sources |
|---|---|---|
| Packaging & Craft Beverage | 6 | Brewbound, Packaging Dive, and Google News searches for PakTech, Earthrings, Hi-Cone and KeelClip, can carriers, packaging EPR, craft beer, cider + NA + THC beverages, and aluminum can and paperboard prices or tariffs |
| Markets & Business | 5 | WSJ Markets, WSJ US Business, WSJ Economy |
| World | 3 | WSJ World News, NPR World |
| Milwaukee & Wisconsin | 3 | BizTimes, Urban Milwaukee, Wisconsin Examiner, WPR, and Google News searches for Milwaukee business and Wisconsin politics |

Each segment is ranked on its own (so a slow packaging day still gets its 5 slots), stories older than 48 hours are dropped, and nothing the show has already covered is repeated. The hosts are told who the listener is and to say in a sentence or two when a story affects a small can-carrier supplier.

Everything is in `config/profiles/proper-pack-daily.json`: feeds, story counts, length, and the "editorial_lens" paragraph that tells the hosts who you are.

## One-time setup (about 20 minutes)

1. **Create the repo.** On GitHub, create a new repository named `Personal-Podcasts` (an empty one, no README). Then from this folder:
   ```bash
   git remote set-url origin https://github.com/<you>/Personal-Podcasts.git
   git push -u origin main
   ```
2. **Set your URL.** In `config/profiles/proper-pack-daily.json`, already set to `jtwatkinsjr1999-design`.
3. **Add secrets** (repo → Settings → Secrets and variables → Actions):
   - `ANTHROPIC_API_KEY`: writes and fact-checks the script
   - `OPENAI_API_KEY`: the voices (TTS)
   - No Brave or Kagi key is needed. This show uses RSS feeds only.
4. **Turn on Pages**: Settings → Pages → Deploy from branch → `main`, `/ (root)`.
5. **Run it once**: Actions → Generate Podcasts → Run workflow → profile `proper-pack-daily`.
6. **Subscribe**: in your podcast app (Overcast, Pocket Casts, or Apple Podcasts via "Follow a Show by URL"), add
   `https://jtwatkinsjr1999-design.github.io/Personal-Podcasts/shows/proper-pack-daily/feed.xml`

After that it runs automatically Monday–Friday at 10:30 UTC (4:30 a.m. Central in winter, 5:30 in summer).

## Things to know

- **The feed is public.** GitHub Pages serves anything in the repo, and the RSS link is not secret. The content is just summarized public news, but if you want it private you need a paid GitHub plan, or a different host.
- **WSJ is headlines + teasers only.** The WSJ RSS feeds give a headline and one or two lines. The show reports at that depth, credits the WSJ, and does not paraphrase paywalled articles.
- **Your email is published** as the corrections contact (feed, show notes, and the spoken credits). The TRACE transparency standard this codebase enforces requires that. To keep your business address out of it, change `email` in the profile.
- **Branding left from the original project:** the intro, interval and outro music (`cariboo-signals-*.mp3`) and the host names Riley and Casey. Their bios now describe a business briefing. To use your own music, replace the three mp3 files and keep the same names. For cover art, add `"cover_image": "cover.png"` to the profile and put the image in `shows/proper-pack-daily/`.
- **Cost:** two Claude Sonnet calls (script + fact-check), three small Haiku ranking calls, and about 15 minutes of OpenAI `tts-1` audio per episode. Every run prints its API usage in the Actions log.

## Tuning

- More or fewer stories in a segment: change `stories`.
- Longer or shorter show: `length_minutes` (5–30).
- Add a source: append any RSS URL to a segment's `rss` list. For a topic with no feed, copy one of the `news.google.com/rss/search?q=...` URLs and change the query.
- Test without spending anything: `python podcast_generator.py --profile proper-pack-daily --dry-run` (fetches and ranks, no script or audio).

## What changed from zirnhelt/Personal-Podcasts

- `segments.py` (new): optional `segments` in a profile, each with its own sources and story quota. Also an optional `max_age_hours` recency filter.
- `podcast_generator.py`, `ranking.py`: use segments when a profile has them; optional per-show `editorial_lens`.
- `sources.py`: Google News items are credited to the real outlet, not to "Google News".
- `config/prompts.json`: `segments_instruction` template.
- `config/hosts.json`: business-briefing bios for the two hosts.
- `.github/workflows/generate.yml`: weekday 10:30 UTC schedule. A profile with `"enabled": false` is skipped, and the sample show is disabled this way.
- `tests/test_segments.py` (new). All 151 tests pass.

Profiles without `segments` behave exactly as before. The TRACE enforcement path is unchanged.
