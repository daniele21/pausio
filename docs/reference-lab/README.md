# Reference Lab — Phase 0 baseline

Status: research baseline, 2026-12-24. Supports Phase 0 of the
[social production plan](../SOCIAL_PRODUCTION_PLAN.md). Nothing here is a product
feature, and nothing here measures audience retention. The catalog links to public
videos. It does not copy them. No footage, frames, audio or long transcript excerpts
are stored in this repository.

| File | Content | State |
| --- | --- | --- |
| [catalog.csv](catalog.csv) | 29 public videos across six formats, with metadata verified by fetching | Sampled. Metadata only |
| [observation-log-template.md](observation-log-template.md) | Template for per-video timecodes, plus the metadata-level evidence collected so far | Template only. No playback evidence yet |
| [preset-hypotheses.md](preset-hypotheses.md) | Hypothesis template and five unvalidated seed hypotheses | Drafted. Nothing validated |
| [research-queue.md](research-queue.md) | Licence, offline, Apple Silicon and footprint check of the ten projects in the queue | Desk research from repos and docs |

## Method used for this baseline

1. **Candidate discovery.** Starting points were the YC video and the IBM Technology
   playlist named in the plan. Other candidates came from the public channel pages of
   the plan's reference creators, plus YouTube search results for small channels
   (the "ordinary performer" controls). Candidates were chosen for format coverage,
   different lengths and ages, and topic overlap with a control. Selection is not
   random, so the sample cannot support claims about a whole population.
2. **Existence check.** Every listed video resolved through YouTube oEmbed
   (`https://www.youtube.com/oembed?url=<watch-url>&format=json`), which returned its
   title and author. Unverified candidates were dropped.
3. **Metadata.** Length, public view count, publish date and caption-track list come
   from the public watch page (the player response's `videoDetails` and
   `playerMicroformatRenderer`), fetched once on 2026-12-24 without signing in.
   Chapter markers are timestamps that the creator wrote in the public description.
4. **Format label.** The format column is the curator's label, based on title,
   channel and the plan's candidate table. It has not been confirmed by playback.
5. **Language.** Inferred from the title and the caption tracks listed on the page.
   Nobody has listened to the audio. Many videos list auto-generated tracks in about
   20 languages. These look like YouTube auto-translations or dubs, so they say
   nothing about the original spoken language.

The scraping helper ran from a temporary directory and is not committed. Anyone can
reproduce the oEmbed check by hand from the URL above.

## Evidence levels

Each observation must name the strongest level of evidence actually used. A weaker
level can never be reported as a stronger one.

| Level | Code | What it supports | What it cannot support |
| --- | --- | --- | --- |
| Metadata | `M` | Title, creator, length, publish date, views at a stated date, listed caption tracks, chapter markers the creator wrote | Pacing, shot length, caption layout, audio quality, where the first answer comes |
| Sampled frames | `F` | Composition, caption size, safe area and contrast at the sampled times only | Cut rate, movement, timing between samples, anything about audio |
| Continuous playback | `P` | Cuts, shot lengths, graphics dwell, caption grouping and timing, visual continuity | Voice quality, sound cues and intelligibility, unless listened to |
| Actual listening | `L` | Voice continuity, room tone, breaths, music and SFX cues, intelligibility, the spoken first promise and answer | Retention or performance causality |

Viewer retention is never inferred from any of these levels. Report it only from the
platform analytics of a video Pausio users own (plan, Reproducible validation §4).

## What is verified and what is not

- **Verified (`M`, 2026-12-24):** existence, canonical URL, creator, observed title,
  publish date (in the offset YouTube gave), length in seconds, public views (28 of
  29; the view count was missing from the page for OP-03), caption tracks listed and
  description chapter markers.
- **Unknown:** everything at levels `F`, `P` and `L` for all 29 videos, and also
  aspect ratio, whether a video is a Short, and the original spoken language. No
  transcript was downloaded.
- **Comparisons:** view counts vary with channel size, age (3 to 909 days here) and
  promotion, none of which are controlled. Compare a video only with others from a
  similar channel, age and format. Never read a view gap as a sign that an edit choice
  works.
- **Titles change.** Observed example: TU-01's search listing showed a different title
  from its oEmbed title on the same day. Always re-fetch before quoting a title.

## How to extend

1. Add a row to `catalog.csv` only after an oEmbed or page fetch succeeds. Write
   `unknown` for any field you could not see yourself. Never estimate.
2. Record views together with the date you observed them. When you re-observe, add a
   dated note. Do not overwrite the earlier count.
3. For playback or listening review, copy the per-video block from
   [observation-log-template.md](observation-log-template.md). Fill only the cells you
   observed and give each one an evidence code. Keep notes short and in your own
   words. Do not save frames, clips or transcript passages in Git.
4. Promote a pattern to a preset hypothesis only after seeing it in at least two
   formats, and record a counterexample
   ([preset-hypotheses.md](preset-hypotheses.md)). Validate on Pausio's own or
   synthetic sources, never on catalog footage.
5. Before a library from [research-queue.md](research-queue.md) becomes a dependency,
   check its licence and any telemetry yourself. AGENTS.md forbids vendoring code or
   distributing binaries or weights without documented licensing approval.
