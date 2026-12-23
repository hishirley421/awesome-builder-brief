---
name: awesome-builder-brief
description: Use when a user asks to set up, customize, schedule, or run Awesome Builder Brief digests (X Deep Debates, Builder Podcast shortlists, or YouTube Deep-Nav guides), or pastes a YouTube URL for a timestamped breakdown
---

# Awesome Builder Brief

## Overview

Run deterministic data collection via `.venv/bin/brief`, draft pure standard Markdown from resolved prompts, and enforce post-delivery deduplication (`brief record-x`) and deterministic timestamp verification (`brief verify-yt`).

**Violating the letter of the verification and state-commit gates is violating the spirit of the pipeline.**

## Quick Reference

| Task | Command / Action | Mandatory Gate |
| :--- | :--- | :--- |
| Bootstrap / Health | `python3 -m venv .venv && .venv/bin/pip install -e .` then `.venv/bin/brief doctor` | Never install into system Python (PEP 668) |
| Offline Preview | `.venv/bin/brief demo x` / `podcast-week` / `yt` | Zero network or API keys |
| Mode 1: X Digest | `.venv/bin/brief prepare-x --out /tmp/x_payload.json` | `prepare-x` is read-only; run `brief record-x` ONLY after delivery succeeds |
| Mode 2 Step 1: Podcast Shortlist | `.venv/bin/brief prepare-podcast-week --out /tmp/podcast_payload.json` | Strip/omit all creator analytics; never guess missing transcripts |
| Mode 2 Step 2: YouTube Deep-Nav | `.venv/bin/brief fetch-yt <url> --out /tmp/yt_fetch.json` | Run `brief verify-yt <draft.md> --meta /tmp/yt_fetch.json` BEFORE delivering |
| Resolve YT Handles | `.venv/bin/brief resolve-channel <@handle ...>` | Save returned `UC...` IDs in `podcast.custom_channels` |
| Safe Config Updates | `.venv/bin/brief config set <key> <val>` / `brief add-channel` / `brief mute-channel` | Schema-validated atomic edits to `config.json` |
| Daily RSS Velocity (BYOK opt-in) | `.venv/bin/brief poll-podcasts` | Only schedule if user opts in; never install surprise crons |
| Headless Cron Runner | `.venv/bin/brief auto <x\|podcast-week\|yt>` (`--url <url>` for `yt`) | Requires `AGENT_CMD` or `LLM_API_KEY`; see [`.env.example`](./.env.example) |

## 1. Platform Detection & `.venv` Bootstrap

1. **Detect agent platform** (supports **Claude Code, Cursor, Codex, Antigravity, OpenClaw**, and compatible MCP/CLI agents; set `platform` in `~/.awesome-builder-brief/config.json` to `"openclaw"`, `"claude-code"`, `"antigravity"`, `"cursor"`, `"codex"`, or `"other"` per [`config/config-schema.json`](./config/config-schema.json)):
   - **Persistent (`openclaw`):** supports built-in cron jobs and explicit channel delivery (`--channel` + `--to`).
   - **Non-persistent coding agents (`claude-code`, `cursor`, `codex`, `antigravity`, `other`):** run interactively on demand; offer optional `crontab` / `launchd` setup via `brief auto` only when the user explicitly requests scheduled background runs.
2. **Verify local `.venv` before running any pipeline step:**
   - macOS/Linux: check `.venv/bin/brief`; if absent, run:
     ```bash
     python3 -m venv .venv
     .venv/bin/pip install -e .
     ```
   - Windows PowerShell: use `python -m venv .venv`, `.venv\Scripts\pip install -e .`, and `.venv\Scripts\brief ...`.
   - Sanity-check the install with `.venv/bin/brief doctor` (or `.venv/bin/brief doctor --online` when testing central feed and YouTube reachability).

## 2. Five-Step Conversational Onboarding

Run this onboarding whenever `~/.awesome-builder-brief/config.json` is missing or `"onboarding_complete"` is `false` (unless the user only asked for an offline `brief demo` preview or a one-off `brief fetch-yt` URL breakdown).

1. **Sources (Starter Inspiration vs. Own Sources):**
   - Present the starter sources strictly as **optional Day-1 inspiration**:
     - Starter X List [`2122626655709729074`](https://x.com/i/lists/2122626655709729074)
     - 16 curated starter YouTube channels in [`config/starter-sources.json`](./config/starter-sources.json)
   - Ask whether to start with these defaults (`$0` `central_feed`, zero keys) or customize:
     - **Custom X List:** set `x.list_id` and `x.mode = "byok"` (requires `SOCIALDATA_API_KEY` or `X_BEARER_TOKEN` in `~/.awesome-builder-brief/.env`; legacy `TWITTERAPI_IO_KEY` kept for compatible mirrors only).
     - **Custom YouTube Channels / Guests:** resolve handles via `.venv/bin/brief resolve-channel <@handle ...>`, add entries to `podcast.custom_channels`, mute unwanted starters in `podcast.disabled_starter_handles`, or boost speakers in `podcast.extra_guests` (`0` YouTube key needed; optional `YOUTUBE_DATA_API_KEY` enables 1-unit batch stats).
2. **Independent Frequencies & Timezone:**
   - Ask separately for **X frequency** (`daily` | `weekly` | `on_demand` | `off`), **Podcast frequency** (`weekly` | `biweekly` | `on_demand` | `off`), preferred `schedule_time` (`HH:MM`) / `weekly_day`, and IANA `timezone` (e.g., `America/Los_Angeles`, `Asia/Shanghai`, `UTC`).
3. **Language:**
   - Ask for output language: `en` (English), `zh` (Simplified Chinese), or `bilingual` (paragraph-interleaved English + Chinese).
4. **User-Chosen Delivery Surface (Zero Forced Adapters):**
   - Never force Slack, Discord, Telegram, Feishu, or Notion SDKs. Let the user choose one of the schema delivery modes:
     - `in_chat` (default): print pure standard Markdown directly in chat.
     - `local_file`: write Markdown to `delivery.local_dir` (default `~/.awesome-builder-brief/digests`, or a user-specified directory/Obsidian vault).
     - `openclaw`: deliver via OpenClaw using explicit `--channel` and explicit `--to` target saved in `delivery.notes` / schedule config. **NEVER use `--channel last`.**
     - `mcp_guided`: deliver through the user's already-connected MCP tool described in `delivery.notes`.
     - `custom_command`: pipe drafted Markdown on `stdin` to the user's own script/webhook in `delivery.command` (receives `BRIEF_KIND`, `BRIEF_TARGET_ID`, and optional `BRIEF_FILE`).
   - **Never install surprise crons.** Configure scheduled jobs (`openclaw` cron or local `crontab`/`launchd` calling `brief auto` / optional daily 0-token `brief poll-podcasts` for BYOK custom YouTube channels) only if the user explicitly opts in.
5. **Save Config, Deliver Welcome Digest & Capture Style Edits:**
   - Save `~/.awesome-builder-brief/config.json` conforming to [`config/config-schema.json`](./config/config-schema.json) (keep all required keys from the schema, filling defaults for uncustomized fields) with `"onboarding_complete": true`. Store optional API keys only in `~/.awesome-builder-brief/.env` (`chmod 600` on POSIX), never in `config.json`.
   - Immediately run Mode 1 (Section 3) — or Mode 2 Step 1 (Section 4) if `x.enabled` is `false` or `x.frequency` is `"off"` — to deliver an instant **Welcome Digest**.
   - Invite feedback on tone, depth, or structure, and persist durable style changes by copying the relevant template into `~/.awesome-builder-brief/prompts/`.

## 3. Mode 1: X Deep Debates Flow

1. Fetch context and resolved prompts (**strictly read-only** on `x_sent_urls.json` and `x_recent_headlines.json`):
   ```bash
   .venv/bin/brief prepare-x --out /tmp/x_payload.json
   ```
   *(Add `--live` for live BYOK fetch or `--window daily|weekly` to override config.)*
2. Read the resolved `prompts["x-digest"]` and `prompts["translate"]` inside `/tmp/x_payload.json` (which already prioritize `~/.awesome-builder-brief/prompts/` over [`prompts/x-digest.md`](./prompts/x-digest.md) and [`prompts/translate.md`](./prompts/translate.md)).
3. Draft **pure standard Markdown** (zero HTML tags such as `<b>`, `<a href>`, or `<br>`; skip repeats from `RECENT_HEADLINES_BEGIN` / `recent_headlines`; never invent replies when `[Top Community Replies]` is absent) and save to `/tmp/x_digest.md`.
4. Deliver `/tmp/x_digest.md` to the user's chosen delivery surface.
5. **MANDATORY POST-DELIVERY COMMIT — run ONLY after delivery succeeds:**
   ```bash
   .venv/bin/brief record-x /tmp/x_digest.md
   ```
   *(Pass `--archive` when saving locally under `digests/x/`.)*
   - If delivery fails, errors out, or is aborted by the user, **do NOT run `brief record-x`** so unpublished items are not prematurely suppressed.
   - If delivery succeeded, **never skip `brief record-x`**, or future runs will repeat the same posts.

## 4. Mode 2: Builder Podcasts (Two-Step + 3-Layer Verification)

### Step 1: Weekly / Biweekly Shortlist

1. Run `.venv/bin/brief prepare-podcast-week --out /tmp/podcast_payload.json` (pass `--live` for local BYOK RSS/API polling or `--days 7|14`).
   - If the user tracks custom BYOK YouTube channels and wants daily view-velocity curves, offer an optional daily `0`-token `brief poll-podcasts` cron; do not install it without explicit approval.
2. Follow the resolved `prompts["podcast-weekly"]` and `prompts["translate"]` from `/tmp/podcast_payload.json` (defaults in [`prompts/podcast-weekly.md`](./prompts/podcast-weekly.md)):
   - **Never print or fetch creator analytics** (`views`, `likes`, `comments`, `score`, `channel_baseline`, `true_velocity`).
   - Include every qualifying survivor, stay strictly within `<= 5` summary sentences and adaptive bullet density (`3–5` for `< 60 min`, `6–8+` for `>= 60 min`), handle `[Transcript Unavailable: ...]` honestly without guessing spoken content, and close with the invitation to reply `#N` or paste any YouTube URL.
3. Deliver to the user's configured surface.

### Step 2: On-Demand Verified Deep-Nav Article

Triggered when the user replies `#N` from Step 1 (map `#N` to its YouTube URL) or pastes **any** YouTube URL or 11-character video ID.

1. Fetch verified transcript, official chapters, and timestamped buckets:
   ```bash
   .venv/bin/brief fetch-yt "<youtube_url>" --out /tmp/yt_fetch.json
   ```
   *(Defaults to `--prefer-free`; retry with `--prefer-paid` only if free captions fail/are insufficient and `YOUTUBE_TRANSCRIPT_API_KEY` is configured.)*
2. Draft the Deep-Nav article in pure standard Markdown following resolved `prompts["podcast-deep-nav"]` and `prompts["translate"]` (defaults in [`prompts/podcast-deep-nav.md`](./prompts/podcast-deep-nav.md)) and perform **Layer-2 Verification**:
   - Trace every claim, quote, and metric to `[Timestamped Chapter / Segment Buckets]` or `[Grounded Timestamped Transcript]`.
   - Cross-check ASR-prone proper nouns against metadata (`title`, `channel`, `description`, `[Official Chapters]`, and interactive web search when still ambiguous).
   - Separate host questions from guest claims.
   - Use exact `video_id`, exact `[MM:SS]`/`[H:MM:SS]` ↔ `?t=<S>` parity, strictly monotonic chapters (`>= 4` recommended, `>= 3` required), and zero placeholders (`<VID>`, `<S>`, `TBD`, `VIDEO_ID`).
3. Write the draft to `/tmp/yt_draft.md` and run **MANDATORY Layer-3 verification BEFORE delivering**:
   ```bash
   .venv/bin/brief verify-yt /tmp/yt_draft.md --meta /tmp/yt_fetch.json
   ```
   - **IRON GATE:** If `brief verify-yt` exits non-zero, **STOP and DO NOT DELIVER**. Fix every reported error in `/tmp/yt_draft.md` against `/tmp/yt_fetch.json` and re-run `brief verify-yt` until it returns exit code `0`.
4. Deliver only after `brief verify-yt` passes (`{"ok": true, ...}`).

## 5. Conversational Customization & Headless Automation

- **Update sources, language, schedule, or delivery:** prefer the schema-validated CLI helpers (`.venv/bin/brief config show`, `.venv/bin/brief config set <key> <value>`, `.venv/bin/brief add-channel <@handle>`, `.venv/bin/brief mute-channel <@handle>`) or edit `~/.awesome-builder-brief/config.json` directly (always resolving new YouTube `@handles` through `brief resolve-channel` first). When `delivery.mode` is `"local_file"`, archive Mode 1 via `brief record-x <draft.md> --archive` and save Mode 2 digests under `delivery.local_dir` (`podcast-weekly/YYYY-Www.md` or `podcast-deep-nav/YYYY-MM-DD-<VID>.md`). Local archived digests and cached transcript copies (`cache/transcripts/*.json`) are automatically pruned after `delivery.retention_days` (default `7` days; `0` disables auto-pruning). Remove temporary `/tmp/*_payload.json` / `/tmp/*_draft.md` scratch files once delivery completes so stale copies do not linger.
- **Customize editorial style persistently:** copy the target file (`x-digest.md`, `podcast-weekly.md`, `podcast-deep-nav.md`, or `translate.md`) into `~/.awesome-builder-brief/prompts/` and edit it there so `git pull` upgrades never overwrite user preferences.
- **Optional headless automation:** use `.venv/bin/brief draft --kind <x|podcast-week|yt> --input <json> --out <md>` or `.venv/bin/brief auto <x|podcast-week|yt>` (with `AGENT_CMD` or `LLM_API_KEY` in `~/.awesome-builder-brief/.env` and optional `delivery.local_dir` / `delivery.command`; see [`AGENTS.md`](./AGENTS.md)).

## Red Flags — STOP and Fix Immediately

| Rationalization | Reality |
| :--- | :--- |
| "`brief prepare-x` already filtered duplicates, so I can skip `brief record-x`" | `prepare-x` is strictly read-only; skipping `record-x` causes tomorrow's digest to repeat today's posts. |
| "I'll call `brief record-x` right after drafting before sending" | If delivery fails, you burned dedup state on an undelivered digest. Run `record-x` ONLY after delivery succeeds. |
| "The timestamps look right; skipping `brief verify-yt` saves a step" | Unverified drafts ship drifted `t=` offsets, out-of-bounds seconds, or broken links. Exit code `0` from `verify-yt` is mandatory before delivering. |
| "For OpenClaw cron/send, `--channel last` reaches wherever the user is" | `--channel last` leaks digests into unrelated chats. Always require explicit `--channel` and `--to`. |
| "Adding view counts helps the reader judge podcast popularity" | Creator analytics are stripped intentionally; never surface views, likes, comments, scores, or velocity to readers. |
| "I'll install a daily cron now so the user doesn't have to ask" | Surprise background crons violate user trust; never schedule recurring jobs without explicit opt-in. |
| "I'll use `pip install -e .` globally or emit `<b>` HTML tags" | Global `pip` fails PEP 668 on modern Python, and HTML breaks the pure standard Markdown contract. |
