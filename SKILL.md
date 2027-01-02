---
name: awesome-builder-brief
description: Use when a user asks to set up, customize, schedule, or run Awesome Builder Brief digests (Morning Briefs, X Deep Debates, Builder Podcasts, YouTube Deep-Nav guides, Builder Blog RSS digests, or GitHub Trending & Hacker News briefs), or pastes a YouTube or engineering blog URL for a technical breakdown
---

# Awesome Builder Brief

## Overview

Resolve the skill installation directory (`SKILL_DIR`, the folder containing this `SKILL.md`), run deterministic data collection via `"$SKILL_DIR/.venv/bin/brief"` (abbreviated `.venv/bin/brief` below), draft pure standard Markdown from resolved prompts, and enforce post-delivery deduplication (`brief morning [scope] --record --input ...`), paywall honesty, and deterministic Layer-3 verification (`brief deep --verify --input ... --meta ...`).

**Violating the letter of the verification and state-commit gates is violating the spirit of the pipeline.**

## Quick Reference (6 User Commands + Maintainer Entrypoint)

| Task | Command / Action | Mandatory Gate |
| :--- | :--- | :--- |
| Landing Screen / Health | `.venv/bin/brief` or `python3 -m venv .venv && .venv/bin/pip install -e .` then `.venv/bin/brief doctor` | Never install into system Python (PEP 668); runs full live health, AI engine & connectivity check by default |
| Offline Demo Previews | `.venv/bin/brief morning --demo` (or `x`/`podcast`/`blog`/`gh-hn` before `--demo`) · `.venv/bin/brief deep --demo` (`yt`) / `.venv/bin/brief deep --demo blog` | Zero network or API keys; pure Markdown on `stdout` |
| Unified Morning Brief | `.venv/bin/brief morning --prepare --out /tmp/morning_payload.json` (`--include-weekly` on any day) | `morning --prepare` is read-only; run `brief morning --record --input /tmp/morning_digest.md` ONLY after delivery succeeds |
| Mode 1: X Digest | `.venv/bin/brief morning x --prepare --out /tmp/x_payload.json` (`--live`, `--window daily\|weekly`) | Read-only; run `brief morning x --record --input /tmp/x_digest.md` ONLY after delivery succeeds |
| Mode 2 Step 1: Podcast Shortlist | `.venv/bin/brief morning podcast --prepare --out /tmp/podcast_payload.json` (`--live`, `--days 7\|14`) | Metadata-only (zero transcript fetch / zero API quota spend); strip/omit all creator analytics; never invent spoken claims |
| Mode 2 Step 2: YouTube Deep-Nav | `.venv/bin/brief deep "<url>" --prepare --out /tmp/yt_fetch.json` | Run `brief deep --verify --input /tmp/yt_draft.md --meta /tmp/yt_fetch.json` BEFORE delivering |
| Mode 3 Step 1: Blog RSS Shortlist | `.venv/bin/brief morning blog --prepare --out /tmp/blog_payload.json` (`--live`, `--days 1\|3\|7\|14`) | Read-only; run `brief morning blog --record --input /tmp/blog_digest.md` ONLY after delivery succeeds; never guess paywalled content |
| Mode 3 Step 2: Blog Deep-Dive | `.venv/bin/brief deep "<url>" --prepare --out /tmp/blog_deep.json` | Disclose `[Paywalled / Excerpt Only]` honestly; optionally pair with `/socratic-tutor` |
| Mode 4: GitHub Trending & HN | `.venv/bin/brief morning gh-hn --prepare --out /tmp/gh_hn_payload.json` (`--live`, `--since auto\|daily\|weekly`) | Read-only; run `brief morning gh-hn --record --input /tmp/gh_hn_digest.md` ONLY after delivery succeeds; never fabricate comments or print raw points/comment counts |
| Source Management | `.venv/bin/brief source add <url>` · `.venv/bin/brief source delete <url>` | Auto-detects YouTube channel vs. Blog URL; deleting a starter disables it and re-adding restores it |
| Safe Config Updates | `.venv/bin/brief config` · `.venv/bin/brief config show [--json]` · `.venv/bin/brief config set <key> <val>` | Interactive setup wizard (language, TZ, AI engine, model/effort & optional YouTube transcript fallback) or schema-validated atomic edits to `config.json` |
| Headless Cron Runner | `.venv/bin/brief morning [x\|podcast\|blog\|gh-hn]` or `.venv/bin/brief deep "<url>"` | Auto-reuses healthy local AI CLI/key, `AGENT_CMD`, or `LLM_API_KEY`; see [`.env.example`](./.env.example); Wall Breaker progress runs on `stderr` |
| Self-Update | `.venv/bin/brief update` (or `--check` / `--json`) | Fast-forwards local git clone (--ff-only), skips dirty worktrees, reinstalls `.venv` only when `pyproject.toml` changes |
| Maintainer Ops | `.venv/bin/python -m builder_brief.maintainer feed-build --out-dir DIR` / `sync-roster` | Maintainer-only central feed & README roster tooling |

## 1. Platform Detection, Skill Directory & `.venv` Bootstrap

1. **Locate `SKILL_DIR` first (never assume `cwd` is the repository root):**
   - This skill may be installed under a shared skills folder (e.g., `~/.agents/skills/awesome-builder-brief`, `~/.claude/skills/awesome-builder-brief`, `~/skills/awesome-builder-brief`) or cloned directly as a standalone repo.
   - Set `SKILL_DIR` to the directory containing this `SKILL.md` and run all commands via `"$SKILL_DIR/.venv/bin/brief"` (Windows: `"$SKILL_DIR\.venv\Scripts\brief"`).
2. **Detect agent platform** (supports **Claude Code, Cursor, Codex, Antigravity, OpenClaw**, and compatible MCP/CLI agents; set `platform` in `~/.awesome-builder-brief/config.json` to `"openclaw"`, `"claude-code"`, `"antigravity"`, `"cursor"`, `"codex"`, or `"other"` per [`config/config-schema.json`](./config/config-schema.json)):
   - **Persistent (`openclaw`):** supports built-in cron jobs and explicit channel delivery (`--channel` + `--to`).
   - **Non-persistent coding agents (`claude-code`, `cursor`, `codex`, `antigravity`, `other`):** run interactively on demand; offer optional scheduled automation (`crontab` / `launchd` via headless `brief morning`, or Antigravity `/automation`) only when the user explicitly requests scheduled background runs.
3. **Verify local `.venv` silently before running any pipeline step:**
   - macOS/Linux: check `"$SKILL_DIR/.venv/bin/brief"`; if absent, create it automatically without making the user run setup commands manually:
     ```bash
     python3 -m venv "$SKILL_DIR/.venv"
     "$SKILL_DIR/.venv/bin/pip" install -e "$SKILL_DIR"
     ```
   - Windows PowerShell: use `python -m venv "$SKILL_DIR\.venv"`, `"$SKILL_DIR\.venv\Scripts\pip" install -e "$SKILL_DIR"`, and `"$SKILL_DIR\.venv\Scripts\brief" ...`.
   - Sanity-check the install, local AI engines, and central feed / YouTube reachability with `"$SKILL_DIR/.venv/bin/brief" doctor` (set `BUILDER_BRIEF_OFFLINE=1` to skip live network probes).

## 2. Five-Step Conversational Onboarding

Run this onboarding whenever `~/.awesome-builder-brief/config.json` is missing or `"onboarding_complete"` is `false` (unless the user only asked for an offline `--demo` preview or a one-off `brief deep "<url>" --prepare` breakdown).

> **Fast-path option:** Offer a 1-reply **Recommended Starter Preset** up front — *Zero-key starter sources, Unified Morning Brief (`09:00` daily X + GH/HN, weekend Radar adds 7d Podcasts + Blogs), on-demand Step-2 Deep-Nav / Deep-Dive anytime, `in_chat` delivery* — so beginners can reply `"use defaults, Chinese"` instead of answering every knob one by one, while power users can customize any step below.

1. **Sources (Starter Inspiration vs. Own Sources):**
   - Present the starter sources strictly as **optional Day-1 inspiration**:
     - Starter X List [`2122626655709729074`](https://x.com/i/lists/2122626655709729074)
     - 17 curated starter YouTube channels in [`config/starter-sources.json`](./config/starter-sources.json)
     - 14 curated starter AI builder & lab RSS/Atom blogs in [`config/starter-sources.json`](./config/starter-sources.json)
   - Ask whether to start with these defaults (`$0` `central_feed`, zero keys) or customize:
     - **Custom X List:** set `x.list_id` and `x.mode = "byok"` (requires `SOCIALDATA_API_KEY` or `X_BEARER_TOKEN` in `~/.awesome-builder-brief/.env`).
     - **Custom YouTube Channels / Guests:** add channels via `.venv/bin/brief source add <youtube_channel_url>` (auto-resolves `@handle` to `UC...`), remove/disable channels via `.venv/bin/brief source delete <youtube_channel_url>`, or boost speakers in `podcast.extra_guests` (`0` YouTube key needed; optional `YOUTUBE_DATA_API_KEY` enables 1-unit batch stats).
     - **Custom RSS/Atom Blogs:** add feeds offline via `.venv/bin/brief source add <feed_url>` (or `--probe` to auto-fill title/site) or delete/disable blogs via `.venv/bin/brief source delete <blog_url>` (`0` API key required).
2. **Unified Morning Brief & Independent Frequencies + Timezone:**
   - Ask whether they prefer the unified **Morning Brief** (`morning.enabled`, `morning.schedule_time`, `morning.include_weekly_on_weekend`) and/or standalone per-source cadences: **X frequency** (`daily` | `weekly` | `on_demand` | `off`), **Podcast frequency** (`weekly` | `biweekly` | `on_demand` | `off`), **Blog RSS frequency** (`daily` | `every_3_days` | `weekly` | `on_demand` | `off`), **GitHub & HN frequency** (`daily` | `weekly` | `on_demand` | `off`), preferred `schedule_time` (`HH:MM`) / `weekly_day`, and IANA `timezone` (e.g., `America/Los_Angeles`, `Asia/Shanghai`, `UTC`).
3. **Language:**
   - Ask for output language: `en` (English), `zh` (Simplified Chinese), `bilingual` (English + Simplified Chinese), any language code or name (e.g., `zh-TW`, `ja`, `fr`, `fa`, `ko`, `de`), or `bilingual:<lang>` (English-first paragraph-interleaved output such as `bilingual:fr`, `bilingual:ja`, `bilingual:zh-TW`).
4. **User-Chosen Delivery Surface (Zero Forced Adapters):**
   - Never force Slack, Discord, Telegram, Feishu, or Notion SDKs. Let the user choose one of the schema delivery modes:
     - `in_chat` (default): print pure standard Markdown directly in chat.
     - `local_file`: write Markdown to `delivery.local_dir` (default `~/.awesome-builder-brief/digests`, or a user-specified directory/Obsidian vault).
     - `openclaw`: deliver via OpenClaw using explicit `--channel` and explicit `--to` target saved in `delivery.notes` / schedule config. **NEVER use `--channel last`.**
     - `mcp_guided`: deliver through the user's already-connected MCP tool described in `delivery.notes`.
     - `custom_command`: pipe drafted Markdown on `stdin` to a standalone hook script (bundled examples in [`examples/hooks/`](./examples/hooks/send_telegram.py)) configured in `delivery.command` (receives `BRIEF_KIND`, `BRIEF_TARGET_ID`, and optional `BRIEF_FILE`). For turnkey zero-dependency Telegram (`@BotFather`), Resend Email, Feishu Card 2.0, Slack, Discord, and Obsidian Vault setups, follow [`docs/DELIVERY_RECIPES.md`](./docs/DELIVERY_RECIPES.md) and walk the user through credentials step by step.
   - **Never install surprise crons.** Configure scheduled jobs only if the user explicitly opts in.
5. **Save Config, Deliver Welcome Digest & Capture Style Edits:**
   - Save `~/.awesome-builder-brief/config.json` conforming to [`config/config-schema.json`](./config/config-schema.json) with `"onboarding_complete": true`. Store optional API keys only in `~/.awesome-builder-brief/.env` (`chmod 600` on POSIX), never in `config.json`.
   - Immediately run the unified Morning Brief (`brief morning --prepare`) or the user's enabled Mode to deliver an instant **Welcome Digest**.
   - Invite feedback on tone, depth, or structure, and persist durable style changes by copying the relevant template into `~/.awesome-builder-brief/prompts/`.

## 3. Unified Morning Brief (`brief morning`)

Default daily entrypoint combining X Deep Debates + GitHub Trending & Hacker News on Mon–Fri, and automatically appending incremental metadata-only **Weekly Podcast Shortlist** + **Podcast Highlights** and **Weekly Blog Shortlist** + **Blog Summaries** (deduped against 30-day `podcast_sent_ids.json` and `blog_sent_urls.json`, omitting any empty weekly side automatically) with sequential `#1–#N` numbering on Sat–Sun (or whenever `--include-weekly` is passed).

1. Prepare context and resolved prompts (**strictly read-only** across X, Podcast, Blog, and GH/HN dedup state):
   ```bash
   .venv/bin/brief morning --prepare --out /tmp/morning_payload.json
   ```
   *(Add `--include-weekly` to force weekend weekly lists on weekdays, or `--live` for BYOK/live local fetch.)*
2. Follow resolved `prompts["morning-brief"]` and `prompts["translate"]` inside `/tmp/morning_payload.json` (defaults in [`prompts/morning-brief.md`](./prompts/morning-brief.md)):
   - Keep sequential `#1–#N` numbering consistent across `## Weekly Podcast Shortlist`, `## Podcast Highlights`, `## Weekly Blog Shortlist`, and `## Blog Summaries` so `#k` maps unambiguously to Step-2 Deep-Dive.
   - Ground Podcast Highlights strictly in metadata (`title`, `description`, `chapters`, `duration`) without inventing spoken claims or exposing creator analytics; obey paywall honesty (`[Paywalled / Excerpt Only]` disclosed once in `## Sources`) and zero raw HN score/comment counts.
3. Save draft to `/tmp/morning_digest.md` and deliver to the user's chosen delivery surface.
4. **MANDATORY POST-DELIVERY COMMIT — run ONLY after delivery succeeds:**
   ```bash
   .venv/bin/brief morning --record --input /tmp/morning_digest.md
   ```
   *(Pass `--archive` to save locally under `digests/`, and `--include-weekly` if weekly items were included on a weekday.)*

## 4. Mode 1: X Deep Debates Flow (`brief morning x`)

1. Fetch context and resolved prompts (**strictly read-only** on `x_sent_urls.json` and `x_recent_headlines.json`):
   ```bash
   .venv/bin/brief morning x --prepare --out /tmp/x_payload.json
   ```
   *(Add `--live` for live BYOK fetch or `--window daily|weekly` to override config.)*
2. Read the resolved `prompts["x-digest"]` and `prompts["translate"]` inside `/tmp/x_payload.json` (which prioritize `~/.awesome-builder-brief/prompts/` over [`prompts/x-digest.md`](./prompts/x-digest.md) and [`prompts/translate.md`](./prompts/translate.md)).
3. Draft **pure standard Markdown** (zero HTML tags; skip repeats from `RECENT_HEADLINES_BEGIN`; never invent replies when `[Top Community Replies]` is absent) and save to `/tmp/x_digest.md`.
4. Deliver `/tmp/x_digest.md` to the user's chosen delivery surface.
5. **MANDATORY POST-DELIVERY COMMIT — run ONLY after delivery succeeds:**
   ```bash
   .venv/bin/brief morning x --record --input /tmp/x_digest.md
   ```
   *(Pass `--archive` when saving locally under `digests/x/`.)*
   - If delivery fails, errors out, or is aborted by the user, **do NOT run `--record`** so unpublished items are not prematurely suppressed.
   - If delivery succeeded, **never skip `--record`**, or future runs will repeat the same posts.

## 5. Mode 2: Builder Podcasts (`brief morning podcast` + `brief deep`)

### Step 1: Weekly / Biweekly Shortlist

1. Run `.venv/bin/brief morning podcast --prepare --out /tmp/podcast_payload.json` (strictly metadata-only by default — zero transcript fetch and zero `YOUTUBE_TRANSCRIPT_API_KEY` consumption; pass `--live` for local BYOK RSS/API polling into `podcast_radar.db` or `--days 7|14`).
2. Follow the resolved `prompts["podcast-weekly"]` and `prompts["translate"]` from `/tmp/podcast_payload.json` (defaults in [`prompts/podcast-weekly.md`](./prompts/podcast-weekly.md)):
   - **Never print or fetch creator analytics** (`views`, `likes`, `comments`, `score`, `channel_baseline`, `true_velocity`).
   - Include every qualifying survivor, ground every note strictly in verified episode metadata (`title`, `description`, `chapters`, `duration`) without inventing spoken claims, stay within `<= 5` summary sentences and adaptive bullet density (`3–5` for `< 60 min`, `6–8+` for `>= 60 min` when verified metadata/chapters support them), and keep the Markdown document clean and archival without embedded chat reply prompts.
3. Deliver to the user's configured surface.

### Step 2: On-Demand Verified Deep-Nav Article

Triggered when the user replies `#N` from Step 1 / Morning Radar (map `#N` to its YouTube URL) or pastes **any** YouTube URL or 11-character video ID.

1. Fetch verified transcript, official chapters, and timestamped buckets:
   ```bash
   .venv/bin/brief deep "<youtube_url>" --prepare --out /tmp/yt_fetch.json
   ```
   *(Defaults to `--prefer-free`; retry with `--prefer-paid` only if free captions fail/are insufficient and `YOUTUBE_TRANSCRIPT_API_KEY` is configured.)*
2. Draft the Deep-Nav article in pure standard Markdown following resolved `prompts["podcast-deep-nav"]` and `prompts["translate"]` (defaults in [`prompts/podcast-deep-nav.md`](./prompts/podcast-deep-nav.md)) and perform **Layer-2 Verification** (strict transcript grounding, ASR proper-noun check, host vs. guest attribution, exact `[MM:SS]` ↔ `?t=<S>` parity, strictly monotonic chapters, zero placeholders).
3. Write the draft to `/tmp/yt_draft.md` and run **MANDATORY Layer-3 verification BEFORE delivering**:
   ```bash
   .venv/bin/brief deep --verify --input /tmp/yt_draft.md --meta /tmp/yt_fetch.json
   ```
   - **IRON GATE:** If `brief deep --verify` exits non-zero, **STOP and DO NOT DELIVER**. Fix every reported error in `/tmp/yt_draft.md` against `/tmp/yt_fetch.json` and re-run `brief deep --verify` until it returns exit code `0`.
4. Deliver only after `brief deep --verify` passes (`{"ok": true, ...}`).

## 6. Mode 3: Builder Blog RSS (`brief morning blog` + `brief deep`)

### Step 1: Weekly / Custom-Window Shortlist

1. Fetch context and resolved prompts (**strictly read-only** on `blog_sent_urls.json` [30d] and `blog_recent_headlines.json` [14d]):
   ```bash
   .venv/bin/brief morning blog --prepare --out /tmp/blog_payload.json
   ```
   *(Add `--live` for zero-key direct local RSS/Atom polling or `--days 1|3|7|14` to override config.)*
2. Follow resolved `prompts["blog-weekly"]` and `prompts["translate"]` inside `/tmp/blog_payload.json` (defaults in [`prompts/blog-weekly.md`](./prompts/blog-weekly.md)):
   - Cover every surviving independent `builder` post 1-to-1 across `## Weekly Overview` and `## Article Briefs`; on official `lab` sources, apply Layer-2 editorial filtering to drop pure PR/product-update/customer-case pitches lacking architecture or benchmark substance (log skipped count in `## Sources`). Generous soft ceiling: ~2,500 EN words / ~3,500 ZH chars.
   - **Paywall honesty iron rule:** whenever a post carries `[Paywalled / Excerpt Only: ...]`, ground its summary and bullets strictly in the verified visible excerpt without guessing or extrapolating paywalled content, and disclose paywalled items once in `## Sources` (not inside the overview table or `30-Second Summary`).
   - Keep the Markdown document itself clean and archival (end cleanly on `## Sources`; do NOT embed chat reply prompts or `/socratic-tutor` CTAs inside the Markdown body — mention interactive follow-up options outside the document only if chatting directly).
3. Save draft to `/tmp/blog_digest.md` and deliver to the user's configured surface.
4. **MANDATORY POST-DELIVERY COMMIT — run ONLY after delivery succeeds:**
   ```bash
   .venv/bin/brief morning blog --record --input /tmp/blog_digest.md
   ```
   *(Pass `--archive` when saving locally under `digests/blog-weekly/`.)*

### Step 2: On-Demand Blog Technical Deep-Dive (+ Optional `/socratic-tutor`)

Triggered when the user replies `#N` from Step 1 / Morning Radar (map `#N` to its blog URL) or pastes **any** public engineering blog URL.

1. Fetch SSRF-validated article text (reuses local 7d cache or central `feed-blogs.json` fallback when live HTML fetch is unavailable):
   ```bash
   .venv/bin/brief deep "<blog_url>" --prepare --out /tmp/blog_deep.json
   ```
2. Draft pure standard Markdown following resolved `prompts["blog-deep-dive"]` and `prompts["translate"]` (defaults in [`prompts/blog-deep-dive.md`](./prompts/blog-deep-dive.md)), and optionally verify hygiene with `.venv/bin/brief deep --verify --input /tmp/blog_draft.md --meta /tmp/blog_deep.json`. Keep the document itself free of embedded chat CTAs. If `excerpt_only` is `true`, explicitly disclose the paywall/excerpt limitation up front and invite the user to paste the full text if they want deeper analysis.
3. Deliver the clean Markdown document; in interactive chat you may optionally note *outside* the document that the user can ask follow-up questions or invoke Jane Street's [`socratic-tutor`](https://github.com/janestreet/agent_skills/tree/main/socratic-tutor) (`/socratic-tutor`) to drill tricky concepts interactively.

## 7. Mode 4: GitHub Trending & Hacker News (`brief morning gh-hn`)

1. Fetch context and resolved prompts (**strictly read-only** on `gh_hn_seen_history.json` [30d]):
   ```bash
   .venv/bin/brief morning gh-hn --prepare --out /tmp/gh_hn_payload.json
   ```
   *(Add `--live` for zero-key direct local scraping of GitHub Trending + HN Algolia/Firebase, or `--since auto|daily|weekly` to override cadence; `auto` selects `weekly` on Sunday and `daily` Mon–Sat.)*
2. Follow resolved `prompts["gh-hn"]` and `prompts["translate"]` inside `/tmp/gh_hn_payload.json` (defaults in [`prompts/gh-hn.md`](./prompts/gh-hn.md)):
   - Give full 1–2 paragraph coverage only to `NEW REPOSITORIES`, keep `STILL TRENDING` items as 1-sentence bullets (omitting `## Still Trending` when empty), and cite exact `@handle` commenter viewpoints on HN Top 8 without printing raw HN points/comment counts or inventing missing comments.
   - If `[WARNING — SINGLE-SOURCE DEGRADATION]` appears, disclose the unavailable source honestly without fabricating repos or stories.
3. Save draft to `/tmp/gh_hn_digest.md` and deliver to the user's configured surface.
4. **MANDATORY POST-DELIVERY COMMIT — run ONLY after delivery succeeds:**
   ```bash
   .venv/bin/brief morning gh-hn --record --input /tmp/gh_hn_digest.md
   ```
   *(Pass `--archive` when saving locally under `digests/gh-hn/`.)*

## 8. Conversational Customization & Headless Automation

- **Natural-language controls:** users should be able to adjust everything conversationally — e.g., *"Switch to Chinese / bilingual"*, *"Add `https://example.com/feed.xml` blog"*, *"Remove `https://www.youtube.com/@channel`"*, *"Deep-dive `#2`"*, *"Set up Telegram / Feishu / Email push"* (via [`docs/DELIVERY_RECIPES.md`](./docs/DELIVERY_RECIPES.md)), or *"Run my Morning Brief"* (`brief morning --prepare`). If the user asks to render a digest as a shareable paper card image, recommend pairing with Tw93's [`kami`](https://github.com/tw93/kami) skill rather than adding rendering bloat here.
- **Update sources, language, schedule, or delivery:** prefer the schema-validated CLI helpers (`"$SKILL_DIR/.venv/bin/brief" config` for interactive setup, `brief config show`, `brief config set <key> <value>`, `brief source add <url>`, `brief source delete <url>`). Local archived digests (`x/`, `podcast-weekly/`, `podcast-deep-nav/`, `blog-weekly/`, `blog-deep-dive/`, `gh-hn/`, `morning/`) and cached copies (`cache/transcripts/*.json`, `cache/blogs/*.json`) are automatically pruned after `delivery.retention_days` (default `7` days; `0` disables auto-pruning). Remove temporary `/tmp/*_payload.json` / `/tmp/*_draft.md` scratch files once delivery completes.
- **Customize editorial style persistently:** copy the target file (`morning-brief.md`, `x-digest.md`, `podcast-weekly.md`, `podcast-deep-nav.md`, `blog-weekly.md`, `blog-deep-dive.md`, `gh-hn.md`, or `translate.md`) into `~/.awesome-builder-brief/prompts/` and edit it there so `git pull` upgrades never overwrite user preferences.
- **Optional headless automation:** run `.venv/bin/brief morning [x|podcast|blog|gh-hn]` or `.venv/bin/brief deep "<url>"` (with `AGENT_CMD` or `LLM_API_KEY` in `~/.awesome-builder-brief/.env` and optional `delivery.local_dir` / `delivery.command`; see [`AGENTS.md`](./AGENTS.md)). You can also draft from an existing prepared payload via `--input <payload.json> --out <draft.md>`.

## Red Flags — STOP and Fix Immediately

| Rationalization | Reality |
| :--- | :--- |
| "`brief morning --prepare` already filtered duplicates, so I can skip `--record`" | All `--prepare` commands are strictly read-only; skipping `--record` repeats the same items next run. |
| "I'll call `brief morning --record` right after drafting before sending" | If delivery fails, you burned dedup state on an undelivered digest. Run `--record` ONLY after delivery succeeds. |
| "This Substack essay is paywalled, so I'll infer the rest from the title and intro" | Paywall fabrication breaks reader trust. Disclose `[Paywalled / Excerpt Only]` plainly and summarize only verified text. |
| "The timestamps look right; skipping `brief deep --verify` saves a step" | Unverified drafts ship drifted `t=` offsets, out-of-bounds seconds, or broken links. Exit code `0` from `brief deep --verify` is mandatory before delivering. |
| "For OpenClaw cron/send, `--channel last` reaches wherever the user is" | `--channel last` leaks digests into unrelated chats. Always require explicit `--channel` and `--to`. |
| "Adding view counts helps the reader judge podcast popularity" | Creator analytics are stripped intentionally; never surface views, likes, comments, scores, or velocity to readers. |
| "I'll install a daily cron now so the user doesn't have to ask" | Surprise background crons violate user trust; never schedule recurring jobs without explicit opt-in. |
| "I'll use `pip install -e .` globally or emit `<b>` HTML tags" | Global `pip` fails PEP 668 on modern Python, and HTML breaks the pure standard Markdown contract. |
