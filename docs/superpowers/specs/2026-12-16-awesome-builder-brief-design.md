# Awesome Builder Brief — Design Specification

- **Date:** 2026-12-16
- **Project Name:** Awesome Builder Brief
- **Repository Slug:** `awesome-builder-brief`
- **Repository URL & Owner:** `https://github.com/shirleyisdoingrightthings/awesome-builder-brief` (owner: `shirleyisdoingrightthings`)
- **Central Feed Base URL (orphan `feeds` branch):** `https://raw.githubusercontent.com/shirleyisdoingrightthings/awesome-builder-brief/feeds/`
- **Companion Deep-Transcription Repo (cross-link):** `https://github.com/shirleyisdoingrightthings/youtube-transcript-scraper-and-summary`
- **Source Port Reference (local):** `<daily-bots-ref>` (at `v1.1.3` / `7e08fbe`, including `2833fd9` X long-form fix & `3ea76a2` prompt spacing polish)
- **Python Package / CLI:** `builder_brief` / `brief` (thin deterministic pipeline CLI, not a TUI or delivery hub)
- **Target Local Path (upon approval):** `<repo-root>` (to be committed at `docs/superpowers/specs/2026-12-16-awesome-builder-brief-design.md`)
- **Target Audience:** Global AI builders, software engineers, researchers, and practitioners (English-first `README.md` + complete `README.zh-CN.md`; digest output in `en`, `zh`, or paragraph-interleaved `bilingual`)

---

## 1. Intent & Why

AI builders want high-signal, technical awareness of what frontier engineers, founders, and researchers are building and debating across X and long-form technical podcasts — without drowning in timeline influencers, vendor PR announcements, or shallow AI-slop summaries.

Existing approaches fail on opposite ends:
- **Zero-key central feed skills** (e.g., `follow-builders`) nail 60-second conversational onboarding and delivery freedom, but lock users into a tiny fixed roster, dump noisy unranked tweets with unexpanded `t.co` links / missing quoted tweet text / zero community replies / zero X Articles, blindly summarize the single newest episode from 6 podcasts, and pipe raw JSON on non-OpenClaw cron schedules.
- **Deep custom pipelines** (e.g., `daily-bots` `ai-builder-bot` and `youtube-transcript-scraper-and-summary`) achieve much higher signal density and verification rigor, but require upfront paid API keys, manual `.env` setup, Chinese-only templates, and heavy Feishu/Notion coupling.

**`Awesome Builder Brief`** fuses both halves:
1. **Zero-key Day-1 onboarding + full user sovereignty**: Users install the root `SKILL.md`, converse through setup in 60 seconds, and immediately experience real deep briefings from a maintainer-hosted rolling feed — while remaining 1 conversation turn away from plugging in their own X List, YouTube channels, frequency, language, and delivery surface.
2. **Deep technical signal & verification moat**: HN-style X debate funnel with complete untruncated X Articles, hydrated Note Tweets, stitched self-threads, ad-filtered community replies, and linked engineering blogs — paired with a weekly pre-transcript YouTube scoring funnel and verified chapter-timestamped deep-nav articles.

---

## 2. Goals, Non-Goals, and Anti-Goals

### Goals
1. **Two cohesive, independent signal modes**:
   - **Mode 1 · X Deep Debates** (starter preset: daily): High-signal discussion briefing from a public X List with complete long-form posts, articles, self-threads, quoted context, ad-filtered community pushback, and external engineering blogs.
   - **Mode 2 · Builder Podcast Two-Step Workflow** (starter preset: weekly + on-demand URL):
     - **Step 1 (Weekly Curated Shortlist)**: Silent daily RSS sampling + 1-unit batch metadata scoring (`PODCAST_PER_CHANNEL_CAP=5`, no global episode cap) narrows uploads to high-signal finalists *before* fetching transcripts, then grounds summaries (`≤5` sentences + adaptive high-density bullets) in cached free transcripts.
     - **Step 2 (On-Demand Verified Deep-Nav Article)**: Triggered by selecting any Step 1 item or pasting any YouTube URL — produces a de-AI-fied editorial guide (Guest & Context → Core Takeaways → Chapter-by-Chapter Technical Breakdown with clickable `[MM:SS](https://youtu.be/VID?t=SSS)` jump links) protected by a 3-layer verification gate so readers can jump straight back to the video to verify and dig deeper.
2. **User-configured everything**: Independent X and Podcast frequencies, customizable X List and YouTube channel roster (starter lists presented in README with rich clickable links purely as inspiration), output language (`en` / `zh` / `bilingual`), timezone, and user-chosen delivery surface.
- **Zero-Key Day-1 + Seamless BYOK**: Orphan `feeds` branch updated via GitHub Actions (`feed-x.json` daily 24h + `feed-x-weekly.json` rolling 7-day Top-30 pruned `>7d`, `$0` extra API cost; `feed-podcast-state.json` daily RSS + `feed-podcasts-pool.json` 14-day pre-Stage-2 metadata pool via free Google `YOUTUBE_DATA_API_KEY`). Local residential IP handles free YouTube transcript fetches (`$0` podcast hosting cost). Users switch to BYOK private mode anytime.
4. **Pure Standard Markdown IR & Zero Delivery Bloat**: All generated briefs are clean standard Markdown emitted to `stdout` / file; the Agent guides each user to connect whatever delivery surface they already use.
5. **Zero-LLM-SDK Headless Automation**: Optional lightweight runner supports local CLI subscriptions (`AGENT_CMD`) or direct OpenAI/Gemini/Anthropic-compatible REST (`requests` only) so non-OpenClaw `crontab` delivers real drafted Markdown instead of raw JSON.

### Non-Goals
- **No baked-in delivery adapters or TUI**: Do NOT implement Notion sync engines, Feishu Card 2.0 renderers, Slack/Discord/Telegram/Email client libraries, or fancy ANSI/OSC 8 terminal dashboards in core. Delivery setup is delegated to user choice & Agent guidance in `SKILL.md` (with an optional generic `delivery_cmd` shell hook for headless cron).
- **No creator-analytics / self-media workflows**: No YouTube Niche/Topic Search Radar, no YouTube comment scraping, no `yt-dlp` dependency, no view/like/virality analytics tables exposed to end readers.
- **No heavy editorial studio**: No full verbatim dialogue transcription, no 3-role blind Agent Council, no SVG diagram generation (explicitly cross-link `youtube-transcript-scraper-and-summary` for readers who want full verbatim or illustrated production).
- **No hardcoded LLM SDKs**: Never import `openai`, `anthropic`, `google-genai`, `google.generativeai`, or `litellm`.

### Anti-Goals (Failure Conditions Even If Code Runs)
- Silently truncating an X Article or Note Tweet after the first 2 paragraphs.
- Guessing Step 1 podcast core insights from clickbait titles/descriptions instead of verified transcripts.
- Emitting fabricated or out-of-bounds YouTube `?t=` timestamps.
- Forcing users onto the maintainer's X List, YouTube roster, cadence, or chat app.
- Polluting `main` commit history with daily `github-actions[bot]` feed commits.
- Leaking API keys, proxy credentials, or local personal paths into tracked files, logs, or stderr.

---

## 3. Constraints

- **Runtime & Installation (Builder Call):** Python `>= 3.9` (using `from __future__ import annotations`), cross-platform macOS / Linux / Windows. Primary installation path is **cloning the skill repo** into the user's Agent skill directory (e.g. `~/.claude/skills/awesome-builder-brief` or `~/skills/awesome-builder-brief`) and bootstrapping a repo-local `.venv` (`python3 -m venv .venv && .venv/bin/pip install -e .`, avoiding PEP 668 system-Python failures on modern macOS/Linux). To also keep wheel/`pipx`/`uv tool install` viable, `config.py` resolves default `prompts/`, `config/`, and `samples/` via repo root first with `importlib.resources` fallback (and `pyproject.toml` bundles defaults cleanly). GitHub-only distribution for V1 (no PyPI publishing required).
- **Dependencies:** Minimal runtime dependencies — `requests` and `youtube-transcript-api` only (all scheduling state, SQLite storage, XML/RSS parsing, CLI parsing, HTTP utilities, and tests use Python standard library). Zero Node.js, zero `yt-dlp`, zero LLM SDKs.
- **Verification & CI**:
  - 100% offline `unittest` suite (Windows-safe UTF-8 subprocess handling, `PYTHONUTF8=1`, `ensure_ascii=True` JSON prints in subprocess tests).
  - `ruff check .` (`select = ["E9", "F", "W6"]`, `target-version = "py39"`, `line-length = 140`).
  - Deterministic repo hygiene check (relative Markdown links, zero secrets/personal home paths, zero LLM SDK imports in Python modules).
- **Security & State Safety**:
  - Atomic JSON writes (`tmp` + `os.replace`) with cross-platform file locking (`fcntl.flock` / `msvcrt.locking`).
  - Public-host / redirect validation on external engineering blog fetches (reject private/loopback/link-local SSRF targets).
  - Secret redaction on all logs and stderr messages.
  - Orphan `feeds` branch holds only rolling latest snapshots (24h `feed-x.json`, rolling 7-day Top-30 `feed-x-weekly.json` with immediate `>7d` pruning, and 14-day podcast metadata pool), force-pushed as a single orphan commit so expired entries leave zero Git history.

---

## 4. Approaches Considered

| Approach | Description | Trade-offs | Decision |
| :--- | :--- | :--- | :--- |
| **A. Pure Python Modular Single Package + Root `SKILL.md`** | `src/builder_brief/` (minimal `requests` + `youtube-transcript-api` + stdlib), root `SKILL.md`, `prompts/`, `config/`, `.github/workflows/` orphan `feeds` branch, thin `brief` CLI for deterministic pipeline steps. | Single runtime across macOS/Linux/Windows, zero Node.js/framework bloat, zero LLM SDK lock-in, clean module seams for TDD and open-source contributors. | **Selected (User Approved)** |
| **B. Python Fetchers + Node.js Skill Wrapper** | Split Python scrapers and Node.js `prepare`/`deliver` scripts (like `follow-builders`). | Forces users to install and debug two runtimes (`pip` + `npm`) with zero functional upside. | Rejected |
| **C. Heavy Framework Stack** | Typer + Pydantic + LiteLLM + SQLAlchemy. | Violates zero-LLM-SDK invariant, pulls 30+ transitive deps, slows install and increases maintenance surface. | Rejected |

---

## 5. System Architecture & Repository Layout

### 5.1 Repository Directory Structure

```text
awesome-builder-brief/
├── README.md                          # English-first homepage + clickable starter X & YouTube rosters + niche CTA
├── README.zh-CN.md                    # Complete Chinese homepage (kept in parity)
├── LICENSE                            # MIT
├── SKILL.md                           # Primary Agent Skill spec (onboarding, triggers, workflows, delivery guidance)
├── CLAUDE.md                          # Lightweight pointer to SKILL.md
├── AGENTS.md                          # Cross-agent engineering invariants & verification gate
├── pyproject.toml                     # Python >=3.9 package metadata, `brief` console script, Ruff config
├── requirements.txt                   # requests, youtube-transcript-api
├── .env.example                       # Optional BYOK & headless env template (zero secrets)
├── config/
│   ├── starter-sources.json           # Starter public X List ID (2122626655709729074) + 16 YouTube channels + guest watchlist
│   └── config-schema.json             # Schema reference for ~/.awesome-builder-brief/config.json
├── prompts/
│   ├── x-digest.md                    # Standard Markdown editorial spec for Mode 1 (X Deep Debates)
│   ├── podcast-weekly.md              # Standard Markdown editorial spec for Mode 2 Step 1 (Weekly Shortlist)
│   ├── podcast-deep-nav.md            # Standard Markdown editorial spec for Mode 2 Step 2 (Verified Deep-Nav Article)
│   └── translate.md                   # English / Chinese / Bilingual interleaved translation & de-AI rules
├── samples/
│   ├── sample-x-digest.md             # Offline zero-network demo output (Mode 1)
│   ├── sample-podcast-weekly.md       # Offline zero-network demo output (Mode 2 Step 1)
│   └── sample-podcast-deep-nav.md     # Offline zero-network demo output (Mode 2 Step 2)
├── src/
│   └── builder_brief/
│       ├── __init__.py
│       ├── __main__.py                # Enables `python3 -m builder_brief`
│       ├── cli.py                     # Thin deterministic CLI (`brief`)
│       ├── config.py                  # User config (~/.awesome-builder-brief/), .env loader, prompt override resolver
│       ├── io_utils.py                # Atomic JSON write, cross-platform lock, HTTP retries, SSRF-safe web fetch, secret redaction, TZ helpers
│       ├── x_content.py               # twitterapi.io normalizer (Note Tweets, full X Articles, t.co/ext URLs, quotes, thread cues)
│       ├── x_fetcher.py               # X List fetcher, 4-stage funnel, HN heat score, Note Tweet hydration, self-thread stitching, ad-filtered replies, blog enrichment, roster sync
│       ├── podcast_funnel.py          # YouTube RSS sampler, SQLite state, 1-unit Data API v3 batch metadata + watch-page fallback, 3-stage pre-transcript scoring funnel (PER_CHANNEL_CAP=5)
│       ├── youtube_transcript.py      # Dual-source transcript fetcher (--prefer-free), >=90% coverage & >=60% Latin-ratio gates, chapter extraction & chunking, disk cache
│       ├── verify_digest.py           # Zero-token deterministic validator for Step 2 Deep-Nav timestamps, links, and monotonic chapter order
│       ├── feed_client.py             # Dual-source abstraction: orphan `feeds` branch (0-key) vs BYOK local fetch
│       ├── drafter.py                 # Optional zero-LLM-SDK headless runner (AGENT_CMD or pure-requests REST) + optional delivery_cmd hook
│       └── roster_sync.py             # Updates README.md & README.zh-CN.md rich-link starter rosters between marker comments
├── .github/
│   └── workflows/
│       ├── ci.yml                     # Offline test matrix (Ubuntu/macOS/Windows, Python 3.9–3.13) + Ruff + hygiene check
│       └── generate-feeds.yml         # Daily cron pushing rolling snapshots to orphan `feeds` branch
├── scripts/
│   └── check_repo_hygiene.py          # Markdown links, secrets/paths, zero-LLM-SDK AST guard
├── docs/
│   └── superpowers/
│       └── specs/
│           └── 2026-12-16-awesome-builder-brief-design.md
└── tests/                             # 100% offline unittest suite covering every module & failure mode
```

### 5.2 User Local State Layout (`~/.awesome-builder-brief/`)

All user-specific config, credentials, prompt customizations, caches, and archives live outside the git repository so `git pull` never clobbers personal preferences:

```text
~/.awesome-builder-brief/
├── config.json                        # User preferences (frequencies, timezone, language, sources, delivery note/hook)
├── .env                               # Optional keys only (TWITTERAPI_IO_KEY, YOUTUBE_DATA_API_KEY, YOUTUBE_TRANSCRIPT_API_KEY, AGENT_CMD/LLM_API_KEY, HTTPS_PROXY)
├── prompts/                           # Optional user-customized prompt overrides (takes precedence over repo prompts/)
├── state/
│   ├── x_sent_urls.json               # 7-day rolling X URL & repeat-external dedup ledger
│   ├── x_recent_headlines.json        # 5-day rolling self headlines (anti-stale / anti-ICYMI)
│   └── podcast_radar.db               # SQLite DB for local RSS sampling & baseline accumulation (BYOK mode)
├── cache/
│   └── transcripts/<video_id>.json    # Cached verified transcripts + metadata/chapters (reused from Step 1 -> Step 2)
└── digests/                           # Optional local Markdown archive when user enables local saving
    ├── x/YYYY-MM-DD.md
    ├── podcast-weekly/YYYY-Www.md
    └── podcast-deep-nav/YYYY-MM-DD-<video_id>.md
```

**Config schema (`~/.awesome-builder-brief/config.json`) — Builder Call for exact keys:**
```json
{
  "version": 1,
  "platform": "openclaw | claude-code | antigravity | cursor | codex | other",
  "onboarding_complete": true,
  "language": "en | zh | bilingual",
  "timezone": "Asia/Shanghai",
  "x": {
    "enabled": true,
    "mode": "central_feed | byok",
    "frequency": "daily | weekly | on_demand",
    "schedule_time": "09:00",
    "weekly_day": null,
    "list_id": "2122626655709729074",
    "window_hours": 24,
    "per_account_cap": 2
  },
  "podcast": {
    "enabled": true,
    "mode": "central_feed | byok",
    "frequency": "weekly | biweekly | on_demand",
    "schedule_time": "09:00",
    "weekly_day": "sunday",
    "per_channel_cap": 5,
    "custom_channels": [],
    "disabled_starter_handles": [],
    "extra_guests": []
  },
  "delivery": {
    "mode": "in_chat | openclaw | local_file | custom_command | mcp_guided",
    "local_dir": "~/.awesome-builder-brief/digests",
    "command": null,
    "notes": ""
  }
}
```
*Note on source resolution*:
- **X**: If the user keeps starter `list_id = "2122626655709729074"` and has no `TWITTERAPI_IO_KEY`, `x.mode` defaults to `"central_feed"`. The moment the user sets a custom `list_id` or explicitly requests live BYOK fetch with `TWITTERAPI_IO_KEY`, `x.mode` switches to `"byok"`. In BYOK weekly (`168h`) mode, `LIST_SCAN_LIMIT` scales up automatically (Builder Call: `1500` tweets max for `>= 72h` windows vs `300` for `24h`) so a 7-day X List is not silently truncated.
- **Podcast**: Because Actions publishes a **14-day pre-Stage-2 enriched candidate pool** (`feed-podcasts-pool.json`, including per-channel mature baselines & daily velocity samples for all 16 starter channels), `central_feed` mode runs **Stage 2 filtering & scoring locally in `<10ms`**! This means **0-Key users get full native support for `weekly` (7d) OR `biweekly` (14d), `disabled_starter_handles`, `extra_guests`, and custom `per_channel_cap`** without dropping into local watch-page scraping. Only when the user adds **new `custom_channels`** outside the 16 starter channels does `podcast.mode` switch to `"byok"` (local RSS + optional `YOUTUBE_DATA_API_KEY` or polite watch-page fallback). In BOTH modes, transcripts are fetched locally on the user's machine (`--prefer-free`).

---

## 6. Mode 1 — X Deep Debates Engine (`x_content.py`, `x_fetcher.py`)

Ported directly from the hardened `daily-bots` `ai-builder-bot` pipeline (`v1.1.3` / `7e08fbe`, including `2833fd9` long-form hardening) with all Feishu/Notion/multi-bot ledger coupling removed.

### 6.1 Starter Public X List
- **Starter List URL:** `https://x.com/i/lists/2122626655709729074` (`list_id = "2122626655709729074"`).
- **README Roster Sync (`brief sync-roster`)**: Queries `/twitter/list/members` (or reads `config/x-starter-roster.json` generated by it) and updates the rich-link roster (`[Display Name](https://x.com/handle)`) between `<!-- ROSTER:X:START -->` and `<!-- ROSTER:X:END -->` in both `README.md` and `README.zh-CN.md`. During initial V1 build (offline), README ships with the marker block + placeholder link to `https://x.com/i/lists/2122626655709729074` until the maintainer runs `brief sync-roster` once with `TWITTERAPI_IO_KEY` to commit `config/x-starter-roster.json` and populate the full clickable list.
- Immediately below the roster, README displays the niche customization CTA inviting users to tell their agent: *"Use my X List `https://x.com/i/lists/...` and turn this into my personal [Robotics / Quant / Design / Indie Hacking] digest."*

### 6.1.1 Post-Draft State Recording Contract (Builder Call)
- `brief prepare-x` is **strictly read-only** on `~/.awesome-builder-brief/state/x_sent_urls.json` and `x_recent_headlines.json` (in BOTH `central_feed` and `byok` modes). Never mark candidate tweets as sent before a draft succeeds, so retries and re-runs remain lossless.
- After drafting and delivering an X brief, **`brief record-x <draft.md>`** parses the final published Markdown to extract actually-included `x.com` + external URLs and topic headings, atomically updates `x_sent_urls.json` (7-day rolling window) and `x_recent_headlines.json` (5-day rolling window), and optionally archives the file into `delivery.local_dir` when local archiving is enabled.
- `SKILL.md` mandates calling `brief record-x` after delivering an X digest, and `brief auto x` calls it automatically after drafting succeeds.

### 6.2 Ingestion, 4-Stage Funnel & Full Long-Form Enrichment
1. **List Scan**: `GET /twitter/list/tweets` (`sinceTime` = `now - window_hours`, `LIST_SCAN_LIMIT=300`, `includeReplies=false`). Drops retweets, non-self replies, out-of-window posts, and 7-day `x_sent_urls.json` duplicates.
2. **Zero-Cost In-Memory Self-Thread Stitching**: Author self-replies (`isReply=true` and `inReplyToUsername == author` and `conversationId != id`) are grouped by `conversationId` and stitched chronologically into their root tweet's `thread_parts` *before* applying per-account caps — preventing multi-tweet threads (1/N→N/N) from being split or dropped. Orphan self-replies (root older than window) remain eligible standalone candidates.
3. **HN Discussion Heat Score**:
   $$\text{heat\_score} = \text{likes} + 12\cdot\text{replies} + 3\cdot\text{retweets} + 8\cdot\text{quotes} + 180\cdot\mathbb{I}[\text{has\_article}]$$
   Multiplied by `0.25` when `is_icymi` (regex: `icymi|in case you missed it|resurfacing|reposting|bumping this`) or `is_repeat_ext` (external URL or quoted tweet URL appeared in 7-day sent pool).
4. **4-Stage Low-Noise Diversity Funnel**:
   - Stage 1: Drop empty reaction quote-tweets and short cheerleading chatter; exempt posts with X Articles, external links, dense CJK (`>=12` CJK chars), or very high engagement.
   - Stage 2: Collapse same-author self-quotes / duplicate specific external URLs; cap cross-author quotes of the same target URL at `2` (X Articles exempt).
   - Stage 3: Per-builder cap (`per_account_cap = 2`, configurable).
   - Stage 4: Breadth-first context selection (`MAX_CONTEXT_TWEETS = 40`): guarantee 1 fresh non-stale post per active builder before allocating 2nd slots.
5. **Four-Way Deep Context Enrichment**:
   - **Batched Note Tweet Hydration**: Tweets flagged `isNoteTweet`/`truncated` or ending in `…`/`...` around 200–310 chars are hydrated in a single batched `GET /twitter/tweets?tweet_ids=...` call (up to 20 IDs) so long X Premium posts are never cut off at 280 chars.
   - **Complete X Articles**: Any tweet with `has_article` whose inline payload lacks a complete non-preview body (`<800` chars or preview-only) fetches `GET /twitter/article?tweet_id=...` (up to `BUILDER_ARTICLE_FETCH_LIMIT=12`). Parses `contents`, `contentState.blocks`, `body` (list or string), `sections`, `paragraphs`. Default cap `BUILDER_ARTICLE_MAX_CHARS = 30000` (`0` = unlimited); if ever exceeded, records `article_total_chars` and `article_truncated = true` and emits an explicit truncation banner (never silent).
   - **Author Self-Thread Context**: Up to `BUILDER_THREAD_FETCH_LIMIT = 6` high-signal posts with thread cues (`1/`, `🧵`, `thread:`, `👇`) or partial `thread_parts` call `GET /twitter/tweet/thread_context?tweetId=...` to stitch up to `10` chronological continuation tweets.
   - **Ad-Filtered Relevance Top Replies**: Breadth-first Top `12` high-discussion posts (`replies >= 5`) fetch `GET /twitter/tweet/replies/v2?queryType=Relevance`, enforcing `isReply/inReplyToId` + matching `conversationId` to strip injected ads, deduplicating tweets already stitched into `thread_parts`, and capping author self-replies at `1` so external community pushback always surfaces.
   - **External Engineering Blogs**: Concurrently fetches up to `8` non-repeat external blog/doc URLs (`4,000` chars excerpt each) through SSRF-validated public HTTP fetch.
6. **Output Spec (`prompts/x-digest.md`)**:
   - Standard Markdown only (no HTML whitelist).
   - Structure: Title → **30-Second Scan** (5–7 crisp fact bullets, zero meta-fluff) → **5–7 Deep Discussion Topics** (4–5 on quiet days; clickable title linked directly to primary `x.com` status URL; 1–2 dense, de-AI-fied paragraphs covering core technical mechanism/data + named `@handle` comment debates; zero fabricated debates when no replies exist; max 1 main slot per author unless 2 completely independent high-value launches) → optional **Quick Radar** (0–3 crisp bullets) → compact **Sources** footer.
   - **Telegram / Chat `@handle` note (Builder Call)**: Prompt respects `config.delivery` or uses clean formatting (`handle` or `@handle` in plain Markdown without breaking Markdown links).

---

## 7. Mode 2 — Builder Podcast Two-Step Engine (`podcast_funnel.py`, `youtube_transcript.py`, `verify_digest.py`)

### 7.1 Starter YouTube Channel Roster (16 Curated Channels — Inspiration Only)

Stored in `config/starter-sources.json` with clickable rich links mirrored in `README.md` / `README.zh-CN.md`. Every channel carries a `category` governing its pre-transcript filter rules:

| # | Channel | Handle | Category | Filter Rule |
| :--- | :--- | :--- | :--- | :--- |
| 1 | Dwarkesh Patel | `@dwarkeshpatel` | `podcast` | Drop `<15 min` clips/Shorts |
| 2 | Latent Space | `@latentspacepod` | `podcast` | Drop `<15 min` clips/Shorts |
| 3 | Cognitive Revolution | `@CognitiveRevolutionPodcast` | `podcast` | Drop `<15 min` clips/Shorts |
| 4 | No Priors | `@NoPriorsPodcast` | `podcast` | Drop `<15 min` clips/Shorts |
| 5 | Y Combinator | `@ycombinator` | `podcast` | Drop `<15 min` clips/Shorts; light AI/builder relevance filter *(Builder Call: YC mixes non-AI founder clips)* |
| 6 | AI Engineer | `@aiDotEngineer` | `talk` | **Exempt from 15-min floor** (drop only `<3 min` Shorts/teasers); rank by views + likes + comments + guest/speaker weight |
| 7 | Welch Labs | `@WelchLabs` | `talk` | **Exempt from 15-min floor** (drop only `<3 min` Shorts) |
| 8 | Andrej Karpathy | `@AndrejKarpathy` | `talk` | **Exempt from 15-min floor** (drop only `<3 min` Shorts); rare high-priority uploads |
| 9 | The Pragmatic Engineer | `@pragmaticengineer` | `podcast` | Drop `<15 min` clips/Shorts |
| 10 | SemiAnalysis | `@SemiAnalysis` | `podcast` | Drop `<15 min` clips/Shorts |
| 11 | Lenny's Podcast | `@LennysPodcast` | `mixed` | Drop `<15 min`; **AI / Builder topic or guest filter required** |
| 12 | Sequoia Capital | `@SequoiaCapital` | `mixed` | Drop `<15 min`; **AI / Training Data / Builder filter required** |
| 13 | a16z | `@a16z` | `mixed` | Drop `<15 min`; **strict AI-only filter** (drop crypto/macro/general VC) |
| 14 | Lex Fridman | `@lexfridman` | `mixed` | Drop `<15 min`; **strict AI / Builder guest & topic filter** (drop politics/MMA/history) |
| 15 | Ryan Peterman | `@RyanLPeterman` | `mixed` | Drop `<15 min`; **AI / engineering architecture filter** (drop pure career/comp/interview-prep) |
| 16 | LangChain | `@LangChain` | `vendor_filtered` | Drop `<10 min` & product release/SDK tutorial promos; **keep only Interrupt conference talks & external team Agent architecture interviews** |

*Channel ID resolution*: Known `UC...` channel IDs are stored in `config/starter-sources.json`; any newly added handle (both the 6 new starter channels during build and user-added channels via `brief resolve-channel @handle`) is resolved deterministically from `https://www.youtube.com/@<handle>` (`"externalId":"UC..."` or `"channelId":"UC..."`).

*Guest watchlist*: Curated list of frontier builders, researchers, and engineering leaders stored in `config/starter-sources.json` (`guest_watchlist`), editable by the user via conversation.

### 7.2 Pre-Transcript 3-Stage Podcast Funnel (Zero Transcripts Fetched Until Stage 3)

Runs on a rolling 7-day window (14-day if user chooses biweekly) using accumulated daily RSS samples + batch metadata:

1. **Daily Silent RSS Sampling (`poll` / `brief poll-podcasts`) (Builder Call)**:
   - Fetches native YouTube Atom RSS (`https://www.youtube.com/feeds/videos.xml?channel_id=UC...`, 0 API key, includes current `views`) for each channel, recording `(video_id, ts, views)` snapshots in SQLite (local) or `feed-podcast-state.json` (GitHub Actions).
   - Builds per-channel mature baseline (`median(views)` of videos aged `>= 21 days`, falling back to maturity-curve-extrapolated estimates `views / maturity(age)` for high-output channels where RSS 15-item window has `< 3` mature samples, always excluding the scored video itself) and real multi-point view velocity `Δviews / Δt` once `>= 2` samples exist.
   - **Zero-surprise scheduling for local BYOK users**: Users on `central_feed` (all 16 starter channels, including partial customizations) inherit GitHub Actions' daily RSS velocity automatically and need **no** local daily cron. Users who add custom YouTube channels (`byok`) work cleanly out-of-the-box in **single-sample cold-start weekly mode** (using the maturity curve whenever `< 2` samples exist), and `SKILL.md` optionally offers scheduling `brief poll-podcasts` daily (zero tokens, ~3s) only if they want true multi-day velocity on their custom channels.
2. **Stage 1 · Batch Metadata Enrichment (Zero Transcripts)**:
   - **Primary (1-unit batch, 0.3s)**: When `YOUTUBE_DATA_API_KEY` is configured (GitHub Actions + optional local), calls `GET https://www.googleapis.com/youtube/v3/videos?part=snippet,contentDetails,statistics&id=<up to 50 ids>` — returns exact `duration`, `viewCount`, `likeCount`, `commentCount`, full `description`, and `tags` in 1 quota unit (free quota: 10,000 units/day).
   - **Zero-Key Local Fallback**: When `YOUTUBE_DATA_API_KEY` is absent, fetches watch page HTML politely (serial, 3–5s jitter, empty-shell `<50 KB` throttle detection) for the small weekly window of uncached videos (`<= 40` max) to extract `lengthSeconds`, `shortDescription`, and `likeCount` (best-effort; degrades gracefully to views-only scoring if `likeCount` is unavailable).
3. **Stage 2 · Per-Channel Hard Gates + HN-Style Podcast Score**:
   - Apply duration floor (`>= 3 min` global; `>= 15 min` for `podcast`/`mixed`; `>= 5 min` for `talk`; `>= 10 min` for `vendor_filtered`).
   - Apply topic/guest relevance filter on `title + description + tags`:
     - `mixed`: must match AI/Builder keyword allowlist or `guest_watchlist` (and for `a16z`/`lexfridman`/`RyanLPeterman`, reject clear off-topic exclusion signals unless overridden by explicit AI match).
     - `vendor_filtered` (`@LangChain`): must match conference/interview signals (`Interrupt`, `interview`, `how <company> built`, `architecture`, `in production`, `case study`, `fireside`, or `guest_watchlist`) AND not match product-promo/tutorial exclusion patterns (`introducing langchain`, `changelog`, `quickstart`, `tutorial`, `release notes`, `v0.`, `v1.`).
   - Compute cross-channel **Podcast Heat Score** (Builder Call for exact formula, tuned so all 4 factors stay bounded and interpretable):
     - **Relative Breakout (`rel_adj`)**: `(views / channel_baseline) / maturity(age_days)` (blended with normalized 7-day `true_velocity` when `>= 2` samples exist; fallback to `1.0` if channel has no baseline yet).
     - **Engagement Density (`eng_bonus`)**: When `likes` & `comments` exist, `1.0 + min(0.8, (likes / max(views, 1)) * 12.0 + (comments / max(views, 1)) * 150.0)` — directly rewards high-discussion, high-like technical presentations like `AI Engineer` talks!
     - **Guest / Channel Multiplier**: `channel_weight * (1.25 if guest_match else 1.0)`.
     - **Final Score**: `score = rel_adj * eng_bonus * channel_weight * guest_mult`.
   - **Quality Floor (Zero-Padding Rule)**: Drop episodes below quality threshold (Builder Call: `score < 0.75` AND no `guest_watchlist` match AND not a rare-channel upload like `@AndrejKarpathy` / `@WelchLabs` / `@DwarkeshPatel` / `@SemiAnalysis` whose infrequent long episodes are always high-signal).
   - **Per-Channel Cap**: Enforce **`PODCAST_PER_CHANNEL_CAP = 5`** (user-decided, configurable), keeping only the top 5 highest-scoring videos per channel (prevents an AI Engineer conference dump of 15–30 talks from flooding the entire week while still allowing up to 5 standout conference talks through).
   - **No Global Episode Cap**: Every episode surviving Stage 2 enters Step 1 (typically ~5–8 episodes in a normal week; may be 2 in a quiet week or 10–12 during a major conference week).
4. **Stage 3 · Selective Local Free Transcript Grounding (Only Stage 2 Survivors)**:
   - Runs `youtube_transcript.py --prefer-free` locally on the user's residential IP for each Stage 2 survivor, saving verified full transcripts + parsed official chapters to `~/.awesome-builder-brief/cache/transcripts/<video_id>.json`.
   - **Dual-Source + Dual Quality Gates**:
     - Primary: `youtube-transcript-api` (free, prefers manual over auto-generated, English preferred but does not fail on non-English-only videos).
     - Optional fallback: `youtube-transcript.io` (`YOUTUBE_TRANSCRIPT_API_KEY`) only if free source fails or fails coverage/language gate.
     - **Coverage Gate**: `last_timestamp_seconds / duration_seconds >= 0.90` (if `< 0.90`, try other source; if both fail, mark `transcript_unavailable` explicitly and never pretend to summarize from full text).
     - **Language Spoof Gate**: Latin letter ratio `>= 0.60` on first 2,000 chars when track claims `en` (blocks mislabeled non-English auto-translated tracks).
   - **High-Volume Week Context Budgeting (Builder Call)**:
     - Full verified transcripts are ALWAYS stored intact on disk (ready for instant Step 2).
     - When preparing Step 1 LLM input: if total transcript characters across surviving episodes fit within `STEP1_TOTAL_CHAR_BUDGET` (default `120,000` chars), pass full transcripts; if a stacked week exceeds the budget, pass each episode's description + official chapters + evenly distributed chapter/window transcript excerpts (`~8,000` chars/episode) so every surviving episode gets faithful, grounded coverage without overflowing context (and in headless `auto` mode, draft 1 episode per call when `> 6` episodes qualify).

### 7.3 Step 1 Output Contract (`prompts/podcast-weekly.md`)
- **Zero creator analytics shown to readers** (do NOT print view counts, like counts, or baseline multipliers in the reader-facing digest).
- **Layout**:
  1. Compact **Weekly Overview Table**: `# | Channel | Guest & Episode (Direct Link) | Duration | One-Line Focus`
  2. Numbered **Scannable Episode Cards (`1.` … `N.`)**:
     - **Summary**: `≤ 5` crisp sentences grounded strictly in the transcript (what concrete problem, architecture, or thesis is unpacked).
     - **Core Insights (Bullets)**: `3–5` bullets by default for standard episodes (`< 60 min`); scales naturally to **`6–8+` bullets** for long, high-density deep dives (`>= 60 min`) — every bullet must carry a concrete mechanism, benchmark, case study, or contrarian claim (zero padding).
  3. One-line closing prompt: *"Reply with any number (e.g., `#2`) — or paste any YouTube URL — to generate a verified, chapter-timestamped Deep-Nav Article."*

### 7.4 Step 2 Output Contract & 3-Layer Verification Gate (`prompts/podcast-deep-nav.md`, `verify_digest.py`)
Triggered either by selecting a Step 1 episode number (reusing cached transcript with 0 network fetch) or pasting **any** YouTube URL (`brief fetch-yt <url>`).
- **Chapter Anchoring**:
  - If the video description / metadata contains official creator chapters (`00:00 Intro`, `14:22 ...`), partition the transcript deterministically into those exact official chapter buckets.
  - Otherwise, deterministically slice the transcript into minute-anchored blocks (~3–5 min intervals with precomputed exact `[MM:SS]` and `t=<seconds>` anchors) so the LLM selects real anchor timestamps rather than guessing.
- **Article Structure (De-AI-fied Technical Editorial Prose, ~700–1,400 words / ~1,000–2,000 Chinese chars)**:
  1. **Direct Title** linked directly to the YouTube video (`# [Specific Title](https://youtu.be/<VID>)`) + one-sentence thesis.
  2. **Guest & Context** (2–3 sentences explaining who is speaking, why their first-hand perspective matters, and what problem frames the conversation).
  3. **Core Takeaways** (3–6 sharp bullet points — highest-density contrarian claims, numbers, or engineering lessons).
  4. **Chapter-by-Chapter Deep-Nav Breakdown** (4–8 logical chapters, each headed with a clickable exact jump link: `## [14:22](https://youtu.be/<VID>?t=862) Chapter Title`): dense, natural editorial prose unpacking technical mechanisms, concrete examples, numbers, and memorable quotes — explicitly guiding the reader back to the exact timestamp in the original video to verify and dig deeper.
  5. Optional one-line footer pointer to [`youtube-transcript-scraper-and-summary`](https://github.com/shirleyisdoingrightthings/youtube-transcript-scraper-and-summary) for readers wanting a full verbatim transcript or illustrated publication draft.
- **Lightweight 3-Layer Verification Gate**:
  1. **Layer 1 · Input Integrity (Deterministic, 0 Token)**: `>= 90%` duration coverage + `>= 60%` Latin-ratio guard before drafting starts.
  2. **Layer 2 · Grounded Drafting & Proper-Noun Audit (Prompt Mandatory Pass)**: Every claim, benchmark, tool name, and quote must trace directly to transcript segments; verify ASR-prone proper nouns (guest/company/repo/model names) against title/description (and agent web search if available and ambiguous); strictly distinguish host questions from guest claims; enforce AI-cliché blacklist.
  3. **Layer 3 · Deterministic Timestamp & Link Validator (`brief verify-yt`)**: Zero-token Python script checks generated Markdown against `<video_id>` and `duration_seconds`:
     - Every chapter link matches `https://youtu.be/<VID>?t=<S>` or `https://www.youtube.com/watch?v=<VID>&t=<S>s`.
     - Display label `[MM:SS]` (or `[H:MM:SS]`) equals exact integer `S` seconds.
     - `0 <= S < duration_seconds`.
     - Chapter timestamps are strictly monotonically increasing.
     - At least 3 chapter jump links exist and zero malformed/placeholder URLs remain.
     - Fails with exact actionable line diagnostics so the Agent (or headless retry loop) fixes any drift before delivering!

---

## 8. Dual-Source Feed Architecture (`feed_client.py` & Orphan `feeds` Branch)

### 8.1 GitHub Actions Workflow (`.github/workflows/generate-feeds.yml`)
- **Maintainer Setup (5 minutes, one-time)**:
  - Repo Secret: `TWITTERAPI_IO_KEY` (~`$2.5/month` at `$0.15 / 1,000` records for 1 daily run)
  - Repo Secret: `YOUTUBE_DATA_API_KEY` (`$0/month`, free 10,000 units/day; uses ~1–2 units/day)
  - Repo Variable (or default in `config/starter-sources.json`): `X_LIST_ID=2122626655709729074`
  - Repo Actions Workflow Permissions: `Read and write permissions`.
- **Daily Schedule** (`cron: '15 6 * * *'` + `workflow_dispatch`):
  1. Runs `brief feed-build --out-dir _feeds_out`:
     - Fetches past 24h X List with full enrichment (complete X Articles, Note Tweets, stitched self-threads, ad-filtered replies, external blogs) → writes `_feeds_out/feed-x.json` (rolling 24h snapshot for daily 0-key users).
     - Fetches previous `feed-x-weekly.json` from the `feeds` branch (if present), merges today's enriched X items, **prunes every tweet older than 7 days (`createdAt < now - 7d`)**, deduplicates by tweet ID (keeping the fresher enriched version), and keeps only the **Top 30 highest-heat discussions** → writes `_feeds_out/feed-x-weekly.json` (`$0` extra API cost; enables true 0-key weekly X digests).
     - Fetches previous `feed-podcast-state.json` from the `feeds` branch (if it exists), runs free YouTube RSS poll for all 16 starter channels to append today's view samples (pruning samples older than 45 days), enriches past **14-day** uploads via 1-unit `YOUTUBE_DATA_API_KEY` batch call (metadata + duration + likes + comments + description + tags + per-channel mature baselines + `true_velocity`), and writes `_feeds_out/feed-podcast-state.json` and **`_feeds_out/feed-podcasts-pool.json`** (**pre-Stage-2 enriched 14-day candidate pool, NO transcripts**).
  2. Pushes `_feeds_out/*` as a **single force-pushed commit to an orphan `feeds` branch** — `main` git history stays 100% clean, and pruned `>7d` X items leave zero residual Git history.
- **Why publishing a 14-day pre-Stage-2 `feed-podcasts-pool.json` daily is a major win**: Users choosing `weekly` (7d) OR `biweekly` (14d), running on any day of the week, and even customizing `disabled_starter_handles`, `extra_guests`, or `per_channel_cap` all execute Stage 2 locally in `<10ms` with 0 API keys and `$0` hosting cost.

### 8.2 Client Resolution Rules (`feed_client.py`)
- **X (`brief prepare-x`)**:
  - `mode == "central_feed"` (default for 0-key users on starter list): fetches `feed-x-weekly.json` when `x.frequency == "weekly"` (or `--window weekly`) and `feed-x.json` otherwise from `https://raw.githubusercontent.com/shirleyisdoingrightthings/awesome-builder-brief/feeds/`, filters locally (read-only) against user's `~/.awesome-builder-brief/state/x_sent_urls.json` and attaches `x_recent_headlines.json` context, bundles with resolved prompts (`~/.awesome-builder-brief/prompts/` > repo `prompts/`) + user config → outputs single deterministic JSON blob (or `--out` file).
  - `mode == "byok"` (user configured `TWITTERAPI_IO_KEY` + own `X_LIST_ID` or `--live`): calls `x_fetcher.py` directly (read-only on sent-URL/headline state; scales `LIST_SCAN_LIMIT` to `1500` when window `>= 72h`), outputs identical JSON schema. Post-draft state is committed exclusively by `brief record-x`.
- **Podcast Weekly (`brief prepare-podcast-week`)**:
  - `mode == "central_feed"` (user uses starter channels with optional `disabled_starter_handles`, `extra_guests`, `per_channel_cap`, `7d` or `14d` window): fetches `https://raw.githubusercontent.com/shirleyisdoingrightthings/awesome-builder-brief/feeds/feed-podcasts-pool.json` → runs **Stage 2 filtering & scoring locally** → runs `youtube_transcript.py --prefer-free` **locally on user's machine** for each surviving episode (skipping already-cached transcripts) → bundles survivors + grounded transcript text + resolved prompts.
  - `mode == "byok"` (user added `custom_channels` or passed `--live`): runs local SQLite `poll` + `YOUTUBE_DATA_API_KEY` (or watch-page fallback) + Stage 2 funnel + local `youtube_transcript.py --prefer-free` → identical JSON schema.

---

## 9. Agent Skill (`SKILL.md`), Onboarding & Optional Headless Automation

### 9.1 Conversational Onboarding (`SKILL.md`)
Designed to be stress-tested via `superpowers:writing-skills` and work across Claude Code, Cursor, Codex, Antigravity, and OpenClaw:
1. **Detect Platform**: Check environment (`openclaw` persistent vs non-persistent coding agents).
2. **Explain & Show Starter Inspiration**: Display starter X List link (`2122626655709729074`) & 16 YouTube channels as optional defaults — explicitly stating the user owns all choices.
3. **Ask 5 Short Preferences** (skipping irrelevant ones):
   - **Sources**: Start with the 0-key AI Builders starter feed, plug in your own X List URL (requires `TWITTERAPI_IO_KEY`), and/or customize YouTube channels?
   - **Independent Frequencies & Timezone**: X cadence (e.g., daily / weekly / on-demand / off) & Podcast cadence (e.g., weekly / biweekly / on-demand / off) + time + IANA timezone.
   - **Language**: `en` (English) / `zh` (Chinese) / `bilingual` (paragraph-interleaved).
   - **Delivery Surface (User's Choice — Zero Lock-In)**: Ask where they want briefs delivered:
     - **In-chat** (default, 0 setup)
     - **Local Markdown folder** (e.g., Obsidian vault / `~/.awesome-builder-brief/digests/`)
     - **OpenClaw native channel** (explicit `--channel` + `--to`, never `--channel last`)
     - **User's existing MCP or messaging app** (Notion MCP, Slack, Telegram, Discord, Feishu, Email — Agent guides setup or wires a lightweight user-side webhook/command hook in `delivery.command` rather than hardcoding bloated adapters into the repo).
4. **Save Config** to `~/.awesome-builder-brief/config.json` (and optional `.env` only if keys were provided).
5. **Immediate Welcome Digest**: Run `brief prepare-x` (or `prepare-podcast-week`) right away, draft the first real brief, and invite style feedback (saved to `~/.awesome-builder-brief/prompts/` so updates never overwrite user customizations).

### 9.2 Conversational Settings & Ongoing Triggers
- *"Run today's X brief"* / *"Run this week's podcast shortlist"*
- *"Deep-dive #2"* or pasting any YouTube URL → `brief fetch-yt <url>` → draft Deep-Nav article → `brief verify-yt` → deliver!
- *"Use my X List `https://x.com/i/lists/...` for Robotics"* → switches `x.mode = "byok"`, guides `TWITTERAPI_IO_KEY` setup, verifies connectivity.
- *"Add `@SomeChannel` to my podcasts"* / *"Remove a16z"* → runs `brief resolve-channel` and updates `config.json`.
- *"Switch X to weekly / change language to bilingual / make summaries punchier"* → updates `config.json` or `~/.awesome-builder-brief/prompts/`.

### 9.3 Optional Zero-SDK Headless Runner (`drafter.py` & `brief auto`)
Solves `follow-builders`'s non-OpenClaw cron gap cleanly:
- **Backend A (`AGENT_CMD`)**: Invokes user's local CLI subscription via stdin (e.g., `claude -p`, `codex exec`) or `{prompt}` placeholder (`agy ... -p {prompt}`).
- **Backend B (Pure-`requests` REST)**: Direct HTTP call using `LLM_API_KEY`, `LLM_BASE_URL`, `LLM_MODEL`, `LLM_PROVIDER` (`openai` | `gemini` | `anthropic`) with zero LLM SDK imports.
- **`brief auto <x|podcast-week>`**: Runs `prepare` → `draft` → (if `yt`, runs `verify-yt` with 1 automatic repair retry on timestamp error) → writes standard Markdown to `stdout` / configured `local_dir` → if `delivery.command` is configured, pipes Markdown to that user command (passing path or stdin cleanly, with secret redaction on errors).

---

## 10. Thin Deterministic CLI Surface (`brief` / `python3 -m builder_brief`)

Strictly pipeline commands for Agent Skill invocation, headless cron, and maintainer ops — NOT a terminal reader UI:

| Command | Purpose |
| :--- | :--- |
| `brief prepare-x [--live] [--out FILE]` | Fetch X context (central feed or BYOK, strictly read-only on sent state) + resolve prompts → structured JSON |
| `brief record-x <draft.md> [--archive]` | Post-draft commit: record published URLs & headlines into 7d/5d dedup state (and optionally save Markdown archive) |
| `brief poll-podcasts` | Optional lightweight local RSS poll (0 API key, 0 LLM tokens) updating `podcast_radar.db` for BYOK custom YouTube channels |
| `brief prepare-podcast-week [--live] [--days 7\|14] [--out FILE]` | Load 14d central pool (or run local RSS/API funnel) → run local Stage-2 scoring → cache local free transcripts → structured JSON |
| `brief fetch-yt <youtube_url> [--prefer-free] [--out FILE]` | Fetch single video metadata, chapters, verified transcript (disk-cached) → structured JSON |
| `brief verify-yt <draft.md> --meta <fetch.json>` | Deterministic Layer-3 check on timestamps, bounds, monotonicity, and links |
| `brief draft --kind <x\|podcast-week\|yt> --input <json> [--out FILE]` | Headless zero-SDK LLM drafting via `AGENT_CMD` or pure-`requests` REST |
| `brief auto <x\|podcast-week>` | Headless end-to-end cron entrypoint (prepare → draft → record-x/verify → save/hook) |
| `brief resolve-channel <@handle ...>` | Resolve YouTube `@handle`s to `UC...` channel IDs |
| `brief sync-roster [--list-id ID]` | Update README clickable X List & YouTube starter rosters |
| `brief feed-build --out-dir DIR [--state-in FILE]` | Maintainer GitHub Actions entrypoint building `feed-x.json`, `feed-x-weekly.json`, `feed-podcast-state.json`, `feed-podcasts-pool.json` |
| `brief demo [x\|podcast-week\|yt]` | Print bundled offline sample Markdown briefs (zero network, zero keys) |
| `brief doctor [--online]` | Check Python version, config validity, timezone, optional keys & connectivity (redacts all secrets) |

---

## 11. Decisions Owned by User vs. Left to the Builder

### Explicitly Decided by User
- Name & slug: `Awesome Builder Brief` / `awesome-builder-brief`, thin CLI name `brief`, target local path `<repo-root>`.
- Architecture: Approach A (pure Python modular single package + root `SKILL.md`, zero Node.js, zero `yt-dlp`, zero LLM SDKs).
- Zero hardcoded delivery adapters & no TUI reader (no Notion adapter, no Slack/Telegram/Feishu/Discord/Email libraries baked into core; Agent guides user-chosen delivery).
- Starter public X List: `https://x.com/i/lists/2122626655709729074` (with rich-link README roster + niche customization CTA).
- Starter YouTube channels: exact 16 curated channels (3 lab official channels, MLST, 6 macro/VC/media channels, `@mattpalmer`, `@DavidSenra` excluded; `AI Engineer` exempt from short-duration floor; `@LangChain` strictly filtered to Interrupt talks & external team Agent architecture interviews).
- Podcast Weekly Two-Step workflow: daily silent RSS sampling + pre-transcript scoring funnel using free `YOUTUBE_DATA_API_KEY` + **`PODCAST_PER_CHANNEL_CAP = 5`** + **no global episode cap** + grounded Step 1 overview table & cards (`≤5` sentences, `3–5` standard / `6–8+` high-density bullets) + on-demand Step 2 verified chapter-timestamped Deep-Nav article.
- Hybrid feed: orphan `feeds` branch (`feed-x.json` full rolling 24h context + `feed-x-weekly.json` rolling 7-day Top-30 pruned `>7d` + `feed-podcast-state.json` + `feed-podcasts-pool.json` 14-day pre-Stage-2 metadata pool) + local free transcripts + seamless BYOK override + built-in zero-SDK headless runner.
- English-first global developer positioning + complete `README.zh-CN.md` + `en` / `zh` / `bilingual` digest output.

### Left to the Builder (with Proposed Defaults Marked Above)
- Exact JSON schema field names inside `config.json`, `feed-x.json`, `feed-podcasts-weekly.json`, and `prepare-*` output payloads.
- Exact keyword allowlists/denylists for `mixed` and `vendor_filtered` (`@LangChain`) channels, plus exact numeric coefficients in `podcast_heat_score` and the low-signal quality floor (`0.75` proposed) — all isolated as clean config/constants covered by offline unit tests.
- Exact `STEP1_TOTAL_CHAR_BUDGET` (`120,000` chars proposed) and chapter/window slicing algorithm for unusually large conference weeks.
- Exact YouTube `UC...` channel ID lookup for the 6 newly added starter channels during implementation.
- Exact HTTP retry/timeout tuning, SQLite schema indexes, orphan-branch push script details, and CI matrix configuration.
