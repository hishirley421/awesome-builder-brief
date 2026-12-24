# Awesome Builder Brief — Technical Reference

> [← Back to README](../README.md) · [简体中文主页](../README.zh-CN.md)

This reference documents the full `brief` CLI surface, signal-scoring and coverage limits, 3-layer podcast verification gates, BYOK backends, and headless cron automation.

---

## 1. X Signal Funnel & Coverage Limits

`brief prepare-x` (and maintainer `brief feed-build`) runs a 4-stage HN-style discussion funnel before drafting:

- **Heat Formula**: `likes + 12*replies + 3*retweets + 8*quotes + 180*has_article` (`0.25x` penalty on `ICYMI` / repeat external URLs).
- **Anti-Noise & Diversity**: drops short cheerleading/reaction quote-tweets, collapses duplicate self-quotes, caps cross-author quotes of the same URL at `2`, caps per-builder slots at `2`, and selects breadth-first (`<= 40` context candidates) so every active builder gets a first slot before anyone takes a second.
- **Two-Stage Enrichment Isolation**:
  - **Stage 1 (Priority Core Content)**: X Articles, author self-threads, and SSRF-validated external engineering blogs finish first so upstream reply endpoint hiccups never starve core long-form content.
  - **Stage 2 (Best-Effort Community Replies)**: gently paced (`max_workers=2` + `0.35s` stagger on SocialData) with jittered exponential backoff, `Retry-After` support, and automatic `/twitter/search?query=conversation_id:{id}&type=Top` fallback on SocialData HTTP 5xx.
- **Default Coverage Caps**:
  - 24h list scan: `500` tweets (weekly `>=72h` automatically scales to `1,500`)
  - Note Tweets: unclipped full text (hydration batch cap `30`)
  - Quoted Tweets: up to `1,600` chars
  - X Articles: `50,000` chars (`BUILDER_ARTICLE_MAX_CHARS=0` for unlimited; up to `12` articles/run, explicit truncation warning if exceeded)
  - Author self-threads: up to `12` threads × `15` continuation tweets
  - External engineering blogs: up to `10` articles × `6,000` chars (`BUILDER_EXT_BLOG_MAX_CHARS`)
  - Community replies: top `16` discussion threads × `5` ad-filtered replies (`<= 800` chars each; author self-replies capped at `1`)

---

## 2. Two-Step Podcast Workflow & 3-Layer Verification

### Step 1 — Weekly Curated Shortlist (`brief prepare-podcast-week`)

1. **Silent RSS Polling (`brief poll-podcasts`)**: zero-key daily RSS sampling into local SQLite (`podcast_radar.db`) or maintainer cloud pool (`feed-podcasts-pool.json`).
2. **Pre-Transcript 3-Stage Funnel**:
   - Duration floors (`>= 15 min` for podcasts; `>= 3 min` Shorts floor for talk channels like `AI Engineer`, `Welch Labs`, `Andrej Karpathy`).
   - Topic / vendor gates for `mixed` and `vendor_filtered` channels.
   - Multi-factor scoring (relative channel breakout + engagement density + `guest_watchlist` boost) with `PODCAST_PER_CHANNEL_CAP = 5` and **no global episode cap**.
3. **Clean Reader Output**: fetches free transcripts locally only for Stage-2 survivors and strips every creator-analytics metric (`views`, `likes`, `comments`, `score`, `channel_baseline`, `true_velocity`) before drafting (`<= 5` grounded summary sentences; `3–5` bullets for `< 60 min`, `6–8+` bullets for `>= 60 min`).

### Step 2 — On-Demand Verified Deep-Nav (`brief fetch-yt` + `brief verify-yt`)

Pick any numbered episode from Step 1 (reusing the local transcript cache with zero extra network call) or paste **any** YouTube URL. Output (**Direct Linked Title → Guest & Context → Core Takeaways → Chapter-by-Chapter `[MM:SS](https://youtu.be/<VID>?t=<S>)` Breakdown**) is protected by three verification gates:

- **Layer 1 (Deterministic Input Integrity)**: `>= 90%` transcript duration coverage and `>= 60%` Latin-character ratio check for English tracks (`youtube-transcript-api` first, optional paid `youtube-transcript.io` fallback).
- **Layer 2 (Editorial Self-Audit)**: strict transcript grounding, ASR proper-noun check against title/description, host-vs-guest attribution, and AI-cliché blacklist in [`prompts/podcast-deep-nav.md`](../prompts/podcast-deep-nav.md).
- **Layer 3 (`brief verify-yt`)**: zero-token Python validator verifying exact `video_id`, exact `[MM:SS]` ↔ `?t=<S>` match, `0 <= S < duration_seconds`, strictly monotonic chapter timestamps, `>= 3` valid jump links, and zero placeholder URLs.

---

## 3. Two-Step Builder Blog RSS & Paywall Honesty (`blog_fetcher.py`)

### Step 1 — Weekly / Custom-Window Shortlist (`brief prepare-blogs` + `brief record-blogs`)

1. **Zero-Key Dual-Track Collection**: Daily GitHub Actions (`generate-feeds.yml`) polls the 14 curated starter blogs (`config/starter-sources.json`) using Python stdlib `xml.etree.ElementTree`, pre-enriches short RSS/Atom summaries via SSRF-safe HTML extraction into `feed-blogs.json`, and carries forward fresh (`<= 14d`) items for any transiently failing blog (`blogs_status = "partial"`). Users can also run `--live` or add custom RSS/Atom feeds via `brief add-blog` with zero API keys.
2. **Deterministic Feed Hygiene**:
   - **CMS Migration Burst Guard**: drops bulk backfill bursts (`>= 5` posts sharing the exact same UTC second within one feed) when genuine newer posts exist, and derives clean titles from URL slugs when `<title>` is blank.
   - **Substack Same-Title Dedup**: deduplicates by `(blog_id, normalized_title)` and `url_key(url)`, retaining the longest body text.
   - **Per-Blog Cap & Official-Path Priority**: caps at `per_blog_cap = 3` (configurable); on multi-org hubs (`prefer_official_path: true`, e.g., Hugging Face Blog), ranks official `/blog/<slug>` research posts ahead of `/blog/<org>/<slug>` partner posts, and orders independent builders ahead of labs.
   - **Paywall / Excerpt-Only Honesty Gate**: flags any article with `< 1,200` chars or subscriber paywall markers as `[Paywalled / Excerpt Only: ...]`, instructing the drafter to inform readers honestly and never fabricate paywalled arguments.
3. **Read-Only Prepare & Post-Delivery Commit**: `brief prepare-blogs` reads `blog_sent_urls.json` (30d) and `blog_recent_headlines.json` (14d) strictly read-only; run `brief record-blogs <draft.md>` only after delivery succeeds. Step 1 keeps 1-to-1 coverage on independent `builder` posts while applying dual-layer PR/product-update filtering on official `lab` feeds (`blog_fetcher.py` Layer-1 deterministic rules + `blog-weekly.md` Layer-2 editorial gate), outputting `Weekly Overview` + `Article Briefs` (`<= 3` summary sentences + `3–5` takeaways; generous soft ceiling ~2,500 EN words / ~3,500 ZH chars, zero forced truncation).

### Step 2 — On-Demand Technical Deep-Dive (`brief fetch-blog`) + Optional `/socratic-tutor`

Reply `#N` from Step 1 or paste **any** engineering blog URL to run `brief fetch-blog <url>`. Resolution checks the local 7-day cache (`cache/blogs/*.json`), then live SSRF-validated HTML fetch (`<= 24,000` chars), with automatic fallback to pre-enriched central `feed-blogs.json` text (useful behind local TUN fake-IP proxies). Output follows [`prompts/blog-deep-dive.md`](../prompts/blog-deep-dive.md) and pairs optionally with Jane Street's open-source [`socratic-tutor`](https://github.com/janestreet/agent_skills/tree/main/socratic-tutor) skill for diagnostic placement, level 0–5 skill maps, and interactive Socratic mastery.

---

## 4. Zero-Key vs. BYOK & Headless Cron

| Mode | Required Keys | Data Source | Best For |
| :--- | :--- | :--- | :--- |
| **Zero-Key Day-1 (`central_feed`)** | None (`$0`) | Maintainer-hosted rolling orphan `feeds` branch (`feed-x.json`, `feed-x-weekly.json`, `feed-podcasts-pool.json`, `feed-blogs.json`) + local free YouTube transcripts | Instant onboarding, starter X List, 16 YouTube channels, and 14 curated AI builder/lab blogs |
| **Private BYOK (`byok` / `--live`)** | `SOCIALDATA_API_KEY` (~`$3–4/mo`) or `X_BEARER_TOKEN` (Official X API v2) for custom X List / live X (optional `X_API_PROVIDER`; legacy `TWITTERAPI_IO_KEY` discontinued Dec 2026, kept only for custom compatible mirrors); **zero keys** for custom Blog RSS feeds; optional `YOUTUBE_DATA_API_KEY` (1-unit batch metadata; falls back to polite watch HTML); optional `YOUTUBE_TRANSCRIPT_API_KEY` | Direct SocialData / Official X API v2, local YouTube RSS + SQLite (`podcast_radar.db`), direct local RSS/Atom blog polling | Custom X Lists, custom YouTube channels, custom RSS/Atom blogs, full private control |

### Headless Automation (`brief draft` & `brief auto`)

When running on `crontab`, `launchd`, or CI without an interactive agent session, `brief auto` drafts pure standard Markdown with zero LLM SDK imports (`subprocess` or pure `requests` only):

- **Backend A (`AGENT_CMD`)**: pipe the prompt to any local CLI agent (e.g. `AGENT_CMD="claude -p"` or `AGENT_CMD="my-agent --prompt {prompt}"`).
- **Backend B (Pure-`requests` REST)**: set `LLM_API_KEY` plus optional `LLM_PROVIDER` (`openai` | `gemini` | `anthropic`), `LLM_BASE_URL`, and `LLM_MODEL` (Anthropic REST defaults `LLM_MAX_TOKENS` to `8192`).
- **Delivery Hook (`delivery.command`) & Retention (`delivery.retention_days`)**: in `~/.awesome-builder-brief/config.json`, set `delivery.mode = "local_file"` and/or `delivery.command` (receives drafted Markdown on `stdin`, plus `BRIEF_KIND`, `BRIEF_TARGET_ID`, and optional `BRIEF_FILE`). Managed local digest archives (`x/`, `podcast-weekly/`, `podcast-deep-nav/`, `blog-weekly/`, `blog-deep-dive/`) and cached copies (`cache/transcripts/*.json`, `cache/blogs/*.json`) older than `delivery.retention_days` (default `7`; set `0` to disable) are automatically pruned on every run without touching unrelated files. For `x` and `blog`, `brief auto` commits deduplication state (`record-x` / `record-blogs`) only after the delivery hook succeeds.

---

## 5. Complete `brief` CLI Reference (21 Subcommands)

| Command | Purpose |
| :--- | :--- |
| `brief prepare-x [--live] [--window daily\|weekly] [--out FILE]` | Fetch X context (central feed or BYOK, strictly read-only on sent state) + resolve prompts |
| `brief record-x <draft.md> [--archive]` | Post-draft commit: record published X URLs (7d) & topic headings (5d), optionally archive Markdown |
| `brief poll-podcasts` | Lightweight local RSS sampler (`0` API key, `0` LLM tokens) updating `podcast_radar.db` |
| `brief prepare-podcast-week [--live] [--days 7\|14] [--out FILE]` | Score Stage-2 candidates, cache Stage-3 transcripts, strip creator analytics, and emit JSON payload |
| `brief fetch-yt <youtube_url> [--prefer-free\|--prefer-paid] [--out FILE]` | Fetch verified single-video transcript, official chapters, and timestamped buckets |
| `brief verify-yt <draft.md> --meta <fetch.json>` | Deterministic Layer-3 validator for Deep-Nav jump links, bounds, and monotonic order |
| `brief prepare-blogs [--live] [--days 1\|3\|7\|14] [--out FILE]` | Fetch Blog RSS shortlist payload (central `feed-blogs.json` or live RSS, strictly read-only on sent state) |
| `brief record-blogs <draft.md> [--archive]` | Post-draft commit: record published blog URLs (30d) & headlines (14d), optionally archive Markdown |
| `brief fetch-blog <url> [--out FILE]` | Fetch single blog article full text (cache → live SSRF HTML → central feed fallback) for Step-2 Deep-Dive |
| `brief add-blog <feed_url> [--name ...] [--site-url ...] [--category ...] [--id ...] [--probe]` | Add a custom RSS/Atom blog feed to `config.json` (offline-first; `--probe` fetches feed title/site) |
| `brief mute-blog <blog_id> [--unmute]` | Mute or unmute a blog ID cleanly in `~/.awesome-builder-brief/config.json` |
| `brief draft --kind <x\|podcast-week\|yt\|blog\|blog-deep> --input <json> [--out FILE]` | Headless zero-SDK drafter via `AGENT_CMD` or pure-`requests` REST |
| `brief auto <x\|podcast-week\|yt\|blog\|blog-deep> [--url URL] [--live]` | End-to-end headless cron runner (`prepare` → `draft` → `verify-yt`/`record-*` → `delivery.command`) |
| `brief resolve-channel <@handle ...>` | Resolve YouTube `@handle`s or channel URLs to `UC...` channel IDs |
| `brief sync-roster [--list-id ID] [--members-json FILE]` | Sync clickable X List, YouTube, and Blog RSS starter rosters inside README marker blocks |
| `brief feed-build --out-dir DIR [--prev-feeds-dir DIR] [--state-in FILE] [--allow-partial-x] [--summary-out FILE]` | Maintainer GitHub Actions builder for rolling central feed snapshots (`feed-x`, `feed-podcasts-pool`, `feed-blogs`) |
| `brief demo [x\|podcast-week\|yt\|blog\|blog-deep]` | Print bundled offline sample Markdown briefs (`0` network, `0` keys) |
| `brief doctor [--online]` | Inspect Python version, config validity, timezone, optional keys, retention window, and feed reachability |
| `brief config <show\|set KEY VALUE>` | Print or atomically update a schema-validated dot-path setting in `~/.awesome-builder-brief/config.json` |
| `brief add-channel <@handle> [--category ...] [--name ...]` | Resolve a YouTube `@handle`/URL to `UC...` and upsert it into `podcast.custom_channels` |
| `brief mute-channel <@handle> [--unmute]` | Mute or unmute a YouTube handle cleanly in `~/.awesome-builder-brief/config.json` |

---

## 6. Prompts, Samples & Configuration Files

- **Editorial Prompts (user-overridable in `~/.awesome-builder-brief/prompts/`)**:
  [`x-digest.md`](../prompts/x-digest.md) · [`podcast-weekly.md`](../prompts/podcast-weekly.md) · [`podcast-deep-nav.md`](../prompts/podcast-deep-nav.md) · [`blog-weekly.md`](../prompts/blog-weekly.md) · [`blog-deep-dive.md`](../prompts/blog-deep-dive.md) · [`translate.md`](../prompts/translate.md)
- **Offline Samples**:
  - English: [`sample-x-digest.md`](../samples/sample-x-digest.md) · [`sample-podcast-weekly.md`](../samples/sample-podcast-weekly.md) · [`sample-podcast-deep-nav.md`](../samples/sample-podcast-deep-nav.md) · [`sample-blog-weekly.md`](../samples/sample-blog-weekly.md) · [`sample-blog-deep-dive.md`](../samples/sample-blog-deep-dive.md)
  - 简体中文: [`sample-x-digest.zh-CN.md`](../samples/sample-x-digest.zh-CN.md) · [`sample-podcast-weekly.zh-CN.md`](../samples/sample-podcast-weekly.zh-CN.md) · [`sample-podcast-deep-nav.zh-CN.md`](../samples/sample-podcast-deep-nav.zh-CN.md) · [`sample-blog-weekly.zh-CN.md`](../samples/sample-blog-weekly.zh-CN.md) · [`sample-blog-deep-dive.zh-CN.md`](../samples/sample-blog-deep-dive.zh-CN.md)
- **Config & Agent Specs**:
  [`SKILL.md`](../SKILL.md) · [`starter-sources.json`](../config/starter-sources.json) · [`config-schema.json`](../config/config-schema.json) · [`.env.example`](../.env.example) · [`CLAUDE.md`](../CLAUDE.md) · [`AGENTS.md`](../AGENTS.md)
