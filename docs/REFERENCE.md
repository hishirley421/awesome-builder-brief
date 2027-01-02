# Awesome Builder Brief — Technical Reference

> [← Back to README](../README.md) · [简体中文主页](../README.zh-CN.md)

This reference documents the 6-command `brief` CLI, `builder_brief.maintainer` tooling, signal-scoring and coverage limits, 3-layer verification gates, Terminal UI, SSRF/locking invariants, BYOK backends, and headless automation.

---

## 1. X Signal Funnel & Coverage Limits

`brief morning x --prepare` (and maintainer `python -m builder_brief.maintainer feed-build`) runs a 4-stage HN-style discussion funnel before drafting:

- **Heat Formula**: `likes + 12*replies + 3*retweets + 8*quotes + 180*has_article` (`0.25x` penalty on `ICYMI` / repeat external URLs).
- **Anti-Noise & Diversity**: drops short cheerleading/reaction quote-tweets, collapses duplicate self-quotes, caps cross-author quotes of the same URL at `2`, caps per-builder slots at `2` daily (and `3` across the rolling 7-day `feed-x-weekly.json` Top-30 pool so prolific accounts never crowd out other builders), and selects breadth-first (`<= 40` context candidates) so every active builder gets a first slot before anyone takes a second.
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

## 2. Unified Morning Brief (`brief morning`) & Weekly Shortlists

`brief morning` unifies daily and weekly intelligence into one coherent digest ([`prompts/morning-brief.md`](../prompts/morning-brief.md)):

- **Weekday Mode (`included_weekly=false`, Mon–Fri)**: combines daily **X Deep Debates** + **GitHub Trending & Hacker News** with zero invented podcast/blog sections.
- **Weekend / Weekly Mode (`included_weekly=true`, Sat–Sun or `--include-weekly`)**: appends incremental sequential **`#1–#N` Weekly Podcast Shortlist** + metadata-only **Podcast Highlights**, followed by **Weekly Blog Shortlist** + **Blog Summaries** sharing the same `#1–#N` deep-dive index. Both Saturday and Sunday (and `--include-weekly`) dedup against 30-day `podcast_sent_ids.json` (scoped strictly to `brief morning`, keeping standalone `brief morning podcast` stateless) and 30-day `blog_sent_urls.json`, omitting any empty weekly side automatically and collapsing to `included_weekly=false` when zero unsent weekly items remain.
- **Localization (`language`)**: supports presets (`en`, `zh`, `bilingual`), any monolingual language code or name (`zh-TW`, `ja`, `fr`, `fa`, `ko`, `de`, etc.), or `bilingual:<lang>` (English-first paragraph-interleaved output such as `bilingual:fr` or `bilingual:zh-TW`).
- **Partial Source Degradation**: if one upstream source fails during `prepare_morning_payload`, `morning-brief.md` discloses the unavailable source transparently instead of fabricating items, and dedup state (`podcast_sent_ids.json`, `blog_sent_urls.json`, `morning_state.json`) commits only for sections actually delivered.

---

## 3. Two-Step Podcast Workflow & 3-Layer Verification

### Step 1 — Weekly Curated Shortlist (`brief morning podcast --prepare`)

1. **Silent RSS Polling**: zero-key RSS sampling into local SQLite (`podcast_radar.db` via `brief morning podcast --prepare --live`) or maintainer cloud pool (`feed-podcasts-pool.json`).
2. **Pre-Transcript 3-Stage Funnel**:
   - Duration floors (`>= 15 min` for podcasts; `>= 3 min` Shorts floor for talk channels like `AI Engineer`, `Welch Labs`, `Andrej Karpathy`).
   - Topic / vendor gates for `mixed` and `vendor_filtered` channels (including `@syntaxfm` among the 17 curated starter channels).
   - Multi-factor scoring (relative channel breakout + engagement density + `guest_watchlist` boost) with `PODCAST_PER_CHANNEL_CAP = 5` and **no global episode cap**.
3. **Clean Reader Output (Metadata-Only)**: keeps Step 1 strictly metadata-only (`title`, `description`, `chapters`, `duration`) without fetching transcripts or spending `YOUTUBE_TRANSCRIPT_API_KEY` quota, cleans sponsor/social/timestamp-outline boilerplate via `clean_podcast_description()` up to a `4,000`-char boundary-aware cap (preserving raw descriptions in `feed-podcasts-pool.json` and Step 2), and strips every creator-analytics metric (`views`, `likes`, `comments`, `score`, `channel_baseline`, `true_velocity`) before drafting (`<= 5` metadata-grounded summary sentences; `3–5` bullets for `< 60 min`, `6–8+` bullets for `>= 60 min` when supported by verified metadata/chapters).

### Step 2 — On-Demand Verified Deep-Nav (`brief deep <youtube_url> --prepare` + `brief deep --verify`)

Pick any numbered episode from Step 1 / Morning Shortlist or paste **any** YouTube URL or 11-character video ID. Step 2 fetches a verified transcript on demand (free `youtube-transcript-api` first, falling back to `YOUTUBE_TRANSCRIPT_API_KEY` / `youtube-transcript.io` when configured, and reusing the 7-day local transcript cache on repeat runs). Output (**Direct Linked Title → Guest & Context → Core Takeaways → Chapter-by-Chapter `[MM:SS](https://youtu.be/<VID>?t=<S>)` Breakdown**) is protected by three verification gates:

- **Layer 1 (Deterministic Input Integrity)**: `>= 90%` transcript duration coverage and `>= 60%` Latin-character ratio check for English tracks (`youtube-transcript-api` first; optional `YOUTUBE_TRANSCRIPT_API_KEY` fallback via `youtube-transcript.io` — 25 free videos/mo, configurable via `brief config`).
- **Layer 2 (Editorial Self-Audit)**: strict transcript grounding, ASR proper-noun check against title/description, host-vs-guest attribution, and AI-cliché blacklist in [`prompts/podcast-deep-nav.md`](../prompts/podcast-deep-nav.md).
- **Layer 3 (`brief deep --verify` / `verify_digest.py`)**: zero-token Python validator verifying exact `video_id`, exact `[MM:SS]` ↔ `?t=<S>` match, `0 <= S < duration_seconds`, strictly monotonic chapter timestamps, `>= 3` valid jump links, and zero placeholder URLs. Across all digest modes, `verify_digest_markdown` also blocks raw HTML tags/entities, HN points/comment count leaks, creator vanity metric leaks, AI-cliché phrases, embedded chat CTAs, standalone metadata lines below `###` headings, and unverified URLs absent from the prepared payload. `sanitize_draft_markdown` strips outer code fences/preambles and normalizes non-breaking spaces (`U+00A0`) and hyphens (`U+2011`) inside overview tables.

---

## 4. Two-Step Builder Blog RSS & Paywall Honesty (`blog_fetcher.py`)

### Step 1 — Weekly / Custom-Window Shortlist (`brief morning blog --prepare` + `--record`)

1. **Zero-Key Dual-Track Collection**: Daily GitHub Actions (`generate-feeds.yml`) polls the 14 curated starter blogs (`config/starter-sources.json`) using Python stdlib `xml.etree.ElementTree` (plus direct official SSR/RSC HTML index parsing for `anthropic.com/engineering` with automatic fallback to its RSS mirror), pre-enriches short RSS/Atom summaries via SSRF-safe stdlib `html.parser` structured extraction (with bounded `429`/read retry and cross-day full-HTML cache reuse) into `feed-blogs.json`, and carries forward fresh (`<= 14d`) items for any transiently failing blog (`blogs_status = "partial"`). Users can also run `--live` or add custom RSS/Atom feeds via `brief source add` with zero API keys.
2. **Deterministic Feed Hygiene**:
   - **CMS Migration Burst Guard**: drops bulk backfill bursts (`>= 5` posts sharing the exact same UTC second within one feed) when genuine newer posts exist, and derives clean titles from URL slugs when `<title>` is blank.
   - **Substack Same-Title Dedup**: deduplicates by `(blog_id, normalized_title)` and `url_key(url)`, retaining the longest body text.
   - **Per-Blog Cap & Official-Path Priority**: caps at `per_blog_cap = 3` (configurable); on multi-org hubs (`prefer_official_path: true`, e.g., Hugging Face Blog), ranks official `/blog/<slug>` research posts ahead of `/blog/<org>/<slug>` partner posts, and orders independent builders ahead of labs.
   - **Paywall / Excerpt-Only Honesty Gate**: flags any article with `< 1,200` chars or subscriber paywall markers as `[Paywalled / Excerpt Only: ...]`, instructing the drafter to inform readers honestly and never fabricate paywalled arguments.
3. **Read-Only Prepare & Post-Delivery Commit**: `brief morning blog --prepare` reads `blog_sent_urls.json` (30d) and `blog_recent_headlines.json` (14d) strictly read-only; run `brief morning blog --record --input <draft.md>` only after delivery succeeds. Step 1 keeps 1-to-1 coverage on independent `builder` posts while applying dual-layer PR/product-update filtering on official `lab` feeds (`blog_fetcher.py` Layer-1 deterministic rules + `blog-weekly.md` Layer-2 editorial gate).

### Step 2 — On-Demand Technical Deep-Dive (`brief deep <blog_url> --prepare`) + Optional `/socratic-tutor`

Reply `#N` from Step 1 / Morning Shortlist or paste **any** engineering blog URL to run `brief deep <url> --prepare`. Resolution checks the local 7-day cache (`cache/blogs/*.json`), then live SSRF-validated HTML fetch (`<= 24,000` chars), with automatic fallback to pre-enriched central `feed-blogs.json` text (useful behind local TUN fake-IP proxies). Output follows [`prompts/blog-deep-dive.md`](../prompts/blog-deep-dive.md) and pairs optionally with Jane Street's open-source [`socratic-tutor`](https://github.com/janestreet/agent_skills/tree/main/socratic-tutor) skill for diagnostic placement, level 0–5 skill maps, and interactive Socratic mastery.

---

## 5. Mode 4 — GitHub Trending & Hacker News (`gh_hn_fetcher.py`)

`brief morning gh-hn --prepare` (and maintainer `python -m builder_brief.maintainer feed-build` → `feed-gh-hn.json`) collects GitHub Trending (`daily` Mon–Sat / `weekly` Sunday under `since=auto`) and Hacker News Top 8 stories with zero API keys (`$0`):

- **GitHub Trending Newcomer Split & README Enrichment**: parses GitHub Trending HTML via stdlib regex/unescape; cloud `feed-gh-hn.json` retains a wide up-to-25-repo pool (full main board plus pre-fetched Python & TypeScript backfill candidates with cleaned README excerpts) so `central_feed` users cross-checking against their local 30-day `gh_hn_seen_history.json` (`apply_seen_history_to_snapshot`) reliably promote 5–8 unseen newcomers (`fresh_repos`) and compact seen main repos (`recurring_repos`) into `Still Trending`, matching `--live` behavior.
- **Hacker News Best+Top Heat & Commenter Grounding**: queries Algolia HN search across a 36-hour window, ranks by `points + int(num_comments * 1.2)` plus Top/Best list bonuses, fetches top comment trees via Firebase HN API + SSRF-safe article excerpts via `fetch_public_article_text`, and isolates GitHub vs. HN failures so one outage never blocks the other.
- **Read-Only Prepare & Post-Delivery Commit**: `brief morning gh-hn --prepare` never mutates `gh_hn_seen_history.json`; commit published URLs via `brief morning gh-hn --record --input <draft.md>` only after delivery succeeds.

---

## 6. Architecture, Security & Terminal UI (`terminal_ui.py` & `io_utils.py`)

- **Wall Breaker Terminal UI (`terminal_ui.py` & `config_wizard.py`)**: running bare `brief` prints a TrueColor/256-color gradient `BRIEF` wordmark alongside the **Wall Breaker (破墙者)** pixel mascot and 6-command menu (`NO_COLOR` / `TERM=dumb` / ASCII fallbacks + CJK kinsoku punctuation wrapping). `brief config` launches a zero-dependency `↑/↓` keyboard setup wizard (with `*`-masked secret paste, live 401 re-prompt & doubled-key hint, non-TTY numbered fallback, and atomic `chmod 600` `.env` writes), `brief config show` and `brief doctor` render structured boxed panels (including concurrent local `AI Engines` auth status, `llm_endpoint` verification, and live TTY progress on `stderr`, or `--json`), and headless `brief morning` / `brief deep` sync `WallBreakerProgress` `0% → 100%` with real-time REST SSE thinking/drafting streams and `AGENT_CMD` output strictly on `stderr` so piped `stdout` remains pure Markdown/JSON without ANSI leaks.
- **SSRF-Safe External Fetching (`io_utils.py`)**: `fetch_public_article_text` and `fetch_public_xml` validate both initial hosts and every HTTP redirect hop against loopback, private, link-local, multicast, and reserved IP ranges with bounded response sizes (`<= 4 MB` XML) and `DOCTYPE`/`ENTITY` rejection.
- **Atomic Locked State Writes (`io_utils.py`)**: all shared JSON state mutations use `atomic_json_write` / `atomic_json_update` (`fcntl.flock` on POSIX / `msvcrt.locking` on Windows + `os.replace`).
- **Single-Commit Orphan `feeds` Branch (`generate-feeds.yml`)**: daily GitHub Actions builds rolling central snapshots (`feed-x.json`, `feed-x-weekly.json`, `feed-podcast-state.json`, `feed-podcasts-pool.json`, `feed-blogs.json`, `feed-gh-hn.json`) onto an orphan `feeds` branch (`git init -b feeds` + force-push), keeping `main` clean of daily feed commits while isolating X failures via `--allow-partial-x`.
- **Zero LLM SDK Lock-In & Secret Redaction**: `scripts/check_repo_hygiene.py` enforces an AST guard barring `openai`, `anthropic`, `google.genai`, `google.generativeai`, and `litellm` across `src/`, `scripts/`, and `examples/`. All error paths scrub keys (`SOCIALDATA_API_KEY`, `X_BEARER_TOKEN`, `YOUTUBE_DATA_API_KEY`, `YOUTUBE_TRANSCRIPT_API_KEY`, `LLM_API_KEY`, and all 8 vendor env keys) via `redact_secret_values`.

---

## 7. Zero-Key vs. BYOK & Headless Automation

| Mode | Required Keys | Data Source | Best For |
| :--- | :--- | :--- | :--- |
| **Zero-Key Day-1 (`central_feed`)** | None (`$0`) | Maintainer-hosted rolling orphan `feeds` branch (`feed-x.json`, `feed-x-weekly.json`, `feed-podcasts-pool.json`, `feed-blogs.json`, `feed-gh-hn.json`) + local free YouTube transcripts | Instant onboarding across all 4 modes: starter X List, 17 YouTube channels, 14 curated blogs, and GitHub & HN |
| **Private BYOK (`byok` / `--live`)** | `SOCIALDATA_API_KEY` (~`$3–4/mo`) or `X_BEARER_TOKEN` (Official X API v2) for custom X List / live X (optional `X_API_PROVIDER`); **zero keys** for custom Blog RSS feeds and live GitHub & HN; optional `YOUTUBE_DATA_API_KEY` (1-unit batch metadata; falls back to polite watch HTML); optional `YOUTUBE_TRANSCRIPT_API_KEY` | Direct SocialData / Official X API v2, local YouTube RSS + SQLite (`podcast_radar.db`), direct local RSS/Atom blog polling, direct GitHub Trending + HN APIs | Custom X Lists, custom YouTube channels, custom RSS/Atom blogs, live GitHub & HN, full private control |

### Headless Automation (`brief morning` / `brief deep` / `--input`)

When running on `crontab`, `launchd`, or CI without an interactive agent session, `brief morning` and `brief deep` draft pure standard Markdown with zero LLM SDK imports (`subprocess` or pure `requests` only):

- **Interactive Setup (`brief config`) & Multi-Engine Discovery (`ai_discovery.py`)**: scans signed-in local CLIs (`agy`, `claude`, `codex`, `gemini`, `kimi` — verifying live auth status concurrently so expired CLIs are skipped) and 8 mainstream vendor API keys (`Google`, `Anthropic`, `OpenAI`, `xAI`, `Kimi`, `Z.ai`, `DeepSeek`, `MiniMax`, plus Custom API Key / Base URL with automatic China regional alt-endpoint probing for Kimi/Z.ai/MiniMax), groups effort-encoded variants into unified `ModelFamily` entries (`agy models` / header-only `GET <base_url>/models`), and constrains Step 4 Thinking Effort strictly to each model family's exact supported tiers.
- **Backend A (`AGENT_CMD`)**: pipe the prompt to any local CLI agent (e.g. `AGENT_CMD="agy --input-format stream-json --output-format stream-json --disable-slash-commands"`, `AGENT_CMD="claude -p"`, or `AGENT_CMD="codex exec -"`), streaming progress via `Popen`.
- **Backend B (Pure-`requests` REST)**: set `LLM_API_KEY` plus optional `LLM_PROVIDER` (`openai` | `gemini` | `anthropic`), `LLM_BASE_URL`, `LLM_MODEL`, and `LLM_REASONING_EFFORT` (`none` | `low` | `medium` | `high` | `xhigh` | `max`), with live SSE thinking/drafting progress, `Connection: close` retry on transient socket resets, and automatic HTTP 400 effort step-down (`max → xhigh → high`) before stripping effort completely; Anthropic REST defaults `LLM_MAX_TOKENS` to `8192`.
- **Delivery Hooks (`delivery.command`) & Retention (`delivery.retention_days`)**: attach any external hook from [`examples/hooks/`](../examples/hooks/send_telegram.py) (see [`docs/DELIVERY_RECIPES.md`](./DELIVERY_RECIPES.md)) and/or `delivery.local_dir`. Managed archives (`morning/`, `x/`, `podcast-weekly/`, `podcast-deep-nav/`, `blog-weekly/`, `blog-deep-dive/`, `gh-hn/`) and caches (`cache/transcripts/*.json`, `cache/blogs/*.json`) older than `delivery.retention_days` (default `7`; `0` disables) are auto-pruned. Dedup state commits only after verification and `delivery.command` succeed (`exit 0`).

---

## 8. Complete CLI Reference (6 User Commands + Maintainer CLI)

### User CLI (`brief` / `python -m builder_brief`)

| Command | Purpose | Key Flags |
| :--- | :--- | :--- |
| `brief` | Render Wall Breaker landing screen and 6-command menu (`exit 0`) | — |
| `brief morning [x\|gh-hn\|blog\|podcast]` | Run end-to-end headless Morning Brief (or single scope), prepare read-only JSON, draft from `--input`, record state, or preview demo | `--include-weekly`, `--live`, `--demo`, `--out FILE` (suppressed agent/advanced flags: `--window`, `--days`, `--since`, `--lang`, `--raw`, `--prepare`, `--record`, `--archive`, `--input`, `--user-dir`, `--repo-root`) |
| `brief deep [<url_or_id>]` | Auto-detect YouTube vs. engineering blog URL for end-to-end deep-dive (omit URL on TTY to paste interactively without `zsh` quoting), `--prepare` JSON, draft from `--input`, `--demo`, or deterministic `--verify` | `--demo`, `--out FILE` (suppressed agent/advanced flags: `--lang`, `--raw`, `--prefer-free`, `--prefer-paid`, `--prepare`, `--verify`, `--meta`, `--input`, `--user-dir`, `--repo-root`) |
| `brief source <add\|delete> [<url>]` | Add custom YouTube channel or RSS/Atom blog URLs, or delete custom / disable starter sources by URL (omit URL on TTY to paste interactively; re-adding restores a disabled starter) | `add`: `--name`, `--category`, `--probe`; `delete`: `[<url>]` |
| `brief config [show\|set KEY VALUE]` | Launch interactive keyboard setup wizard (default), print boxed configuration panel (`show [--json]`), or atomically update a schema-validated dot-path key (`set`; omit args to view grouped key guide) | `show`: `--json`; `set`: `[KEY VALUE]` |
| `brief doctor` | Concurrent live health scan: Python version, config validity, 24h-cached GitHub Release update check, local AI engines & auth status, keys, `llm_endpoint` verification, retention window, and live central feed / YouTube caption connectivity (offline only when `CI` or `BUILDER_BRIEF_OFFLINE` is truthy) | `--json` |
| `brief update` | Safely fast-forward the local git clone (`--ff-only`, skips dirty worktrees, reinstalls `.venv` only when `pyproject.toml` changes; pass `--check` for read-only release/commit check) | `--check`, `--json` |

### Maintainer CLI (`python -m builder_brief.maintainer`)

| Command | Purpose |
| :--- | :--- |
| `python -m builder_brief.maintainer feed-build --out-dir DIR [--prev-feeds-dir DIR] [--prev-feeds-base-url URL] [--state-in FILE] [--list-id ID] [--allow-partial-x] [--summary-out FILE]` | Build rolling central orphan-branch JSON snapshots (`feed-x`, `feed-x-weekly`, `feed-podcast-state`, `feed-podcasts-pool`, `feed-blogs`, `feed-gh-hn`) |
| `python -m builder_brief.maintainer sync-roster [--list-id ID] [--repo-root DIR] [--members-json FILE]` | Sync clickable X List, YouTube, and Blog RSS starter rosters inside `README.md`, `README.zh-CN.md`, `README.zh-TW.md`, `README.ja.md`, and `README.fr.md` marker blocks |

---

## 9. Prompts, Samples, Hooks & Configuration Files

- **Editorial Prompts (user-overridable in `~/.awesome-builder-brief/prompts/`)**:
  [`morning-brief.md`](../prompts/morning-brief.md) · [`x-digest.md`](../prompts/x-digest.md) · [`podcast-weekly.md`](../prompts/podcast-weekly.md) · [`podcast-deep-nav.md`](../prompts/podcast-deep-nav.md) · [`blog-weekly.md`](../prompts/blog-weekly.md) · [`blog-deep-dive.md`](../prompts/blog-deep-dive.md) · [`gh-hn.md`](../prompts/gh-hn.md) · [`translate.md`](../prompts/translate.md)
- **Offline Samples**:
  - English: [`sample-morning-brief.md`](../samples/sample-morning-brief.md) · [`sample-x-digest.md`](../samples/sample-x-digest.md) · [`sample-podcast-weekly.md`](../samples/sample-podcast-weekly.md) · [`sample-podcast-deep-nav.md`](../samples/sample-podcast-deep-nav.md) · [`sample-blog-weekly.md`](../samples/sample-blog-weekly.md) · [`sample-blog-deep-dive.md`](../samples/sample-blog-deep-dive.md) · [`sample-gh-hn.md`](../samples/sample-gh-hn.md)
  - 简体中文: [`sample-morning-brief.zh-CN.md`](../samples/sample-morning-brief.zh-CN.md) · [`sample-x-digest.zh-CN.md`](../samples/sample-x-digest.zh-CN.md) · [`sample-podcast-weekly.zh-CN.md`](../samples/sample-podcast-weekly.zh-CN.md) · [`sample-podcast-deep-nav.zh-CN.md`](../samples/sample-podcast-deep-nav.zh-CN.md) · [`sample-blog-weekly.zh-CN.md`](../samples/sample-blog-weekly.zh-CN.md) · [`sample-blog-deep-dive.zh-CN.md`](../samples/sample-blog-deep-dive.zh-CN.md) · [`sample-gh-hn.zh-CN.md`](../samples/sample-gh-hn.zh-CN.md)
- **External Delivery Hooks (`examples/hooks/`)**:
  [`send_telegram.py`](../examples/hooks/send_telegram.py) · [`send_email.py`](../examples/hooks/send_email.py) · [`send_feishu.py`](../examples/hooks/send_feishu.py) · [`send_webhook.py`](../examples/hooks/send_webhook.py)
- **Config, Specs & Community Docs**:
  [`SKILL.md`](../SKILL.md) · [`starter-sources.json`](../config/starter-sources.json) · [`config-schema.json`](../config/config-schema.json) · [`.env.example`](../.env.example) · [`CLAUDE.md`](../CLAUDE.md) · [`AGENTS.md`](../AGENTS.md) · [`CONTRIBUTING.md`](../CONTRIBUTING.md)
