# Awesome Builder Brief Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:subagent-driven-development` (recommended) or `superpowers:executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the standalone `Awesome Builder Brief` (`awesome-builder-brief`) repository at `<repo-root>` — a zero-key Day-1 / BYOK-ready AI builder intelligence engine covering X Deep Debates and Two-Step Weekly Builder Podcasts with verified chapter-timestamped Deep-Nav articles.

**Architecture:** Pure Python `>= 3.9` modular single package (`src/builder_brief/`) + root Agent Skill (`SKILL.md`), standard-Markdown prompts (`prompts/`), starter source presets (`config/`), and a GitHub Actions workflow pushing rolling snapshots to an orphan `feeds` branch. Zero hardcoded delivery adapters, zero TUI, zero `yt-dlp`, zero Node.js, and zero LLM SDKs.

**Tech Stack:** Python `>= 3.9` (`from __future__ import annotations`), `requests`, `youtube-transcript-api`, Python stdlib (`sqlite3`, `xml.etree.ElementTree`, `argparse`, `unittest`, `concurrent.futures`, `importlib.resources`, `zoneinfo`), Ruff (`select = ["E9", "F", "W6"]`).

**Spec:** `<artifact-dir>/2026-12-16-awesome-builder-brief-design.md` (committed to `docs/superpowers/specs/2026-12-16-awesome-builder-brief-design.md` in Task 1).

## Global Constraints

- **Target repository path:** `<repo-root>` (`origin` target: `https://github.com/shirleyisdoingrightthings/awesome-builder-brief`).
- **Companion deep-transcription link:** `https://github.com/shirleyisdoingrightthings/youtube-transcript-scraper-and-summary`.
- **Source port reference:** `<daily-bots-ref>` at `v1.1.3` (`7e08fbe`, including `2833fd9` X long-form fix and `3ea76a2` spacing polish).
- **Runtime & dependency floor:** Python `>= 3.9` cross-platform (macOS/Linux/Windows); runtime dependencies strictly limited to `requests` and `youtube-transcript-api`. Zero Node.js, zero `yt-dlp`, zero LLM SDK imports (`openai`, `anthropic`, `google.genai`, `google.generativeai`, `litellm`).
- **Delivery boundary:** Standard Markdown output only (`stdout` / file + optional user `delivery.command` hook); zero baked-in Notion/Feishu/Slack/Discord/Telegram/Email adapters and zero ANSI/OSC 8 TUI reader.
- **Pinned starter values:** `X_LIST_ID = "2122626655709729074"`; 16 starter YouTube channels (`5 podcast`, `3 talk`, `5 mixed`, `1 vendor_filtered @LangChain`, plus `YC` light filter); `PODCAST_PER_CHANNEL_CAP = 5`; no global weekly episode cap; `BUILDER_ARTICLE_MAX_CHARS = 30000` (`0` = unlimited, explicit warning if exceeded); `BUILDER_EXT_BLOG_MAX_CHARS = 4000`; transcript coverage `>= 0.90`; English Latin-ratio guard `>= 0.60`; rolling `feed-x-weekly.json` Top 30 pruned `> 7d`; `feed-podcasts-pool.json` 14-day pre-Stage-2 metadata pool.
- **State & security invariants:** `brief prepare-x` is strictly read-only on sent-URL/headline state (committed only post-draft via `brief record-x`); atomic JSON writes with cross-platform file locking (`fcntl`/`msvcrt`); SSRF validation on every redirect hop for external blog fetches; secret redaction on logs/stderr; Windows-safe UTF-8 subprocess tests (`PYTHONUTF8=1`, `ensure_ascii=True`).
- **Quality gate before every completion claim:** `compileall`, `ruff check .`, `scripts/check_repo_hygiene.py`, full offline `unittest discover -s tests -v`.

## Review Focus

1. **SSRF via HTTP redirect chain on external blog fetches:** An external link in a tweet redirects to `http://127.0.0.1/admin` or `http://169.254.169.254/latest/meta-data` — `fetch_public_article_text` must revalidate every hop and abort before connecting (pinned in Task 2).
2. **Partial 2-paragraph inline X Article teaser & truncated Note Tweet:** `/twitter/list/tweets` returns an inline `article.contents` stub (`< 800` chars) or a 265-char `isNoteTweet` ending in `…` — `x_fetcher` must still call `/twitter/article` and `/twitter/tweets`, preserve `12,000+` chars intact, emit an explicit warning if `> 30,000`, and keep `prepare-x` read-only until `record-x` runs (pinned in Task 3).
3. **Mislabeled non-English transcript track & drifted/out-of-bounds Step-2 timestamps:** Paid/free source returns a non-Latin track tagged `en` or `< 90%` coverage, or a Step-2 draft emits `[10:00](https://youtu.be/VID?t=500)` or `t >= duration` — `fetch_transcript` and `verify_deep_nav_markdown` must catch and fail loudly (pinned in Task 4).
4. **AI Engineer conference dump + `@LangChain` vendor promo leakage + cold-start weekly podcast:** `AI Engineer` publishes 15 talks (8–25 min) in one week while `@LangChain` publishes a quickstart promo and an Interrupt talk — `run_stage2_funnel` must keep top 5 `AI Engineer` talks (without dropping 8-min talks), drop the LangChain promo, keep the Interrupt talk, and score cleanly with single-sample cold start (pinned in Task 5).
5. **Orphan `feeds` branch 7-day X pruning & 0-key custom podcast parameters:** `build_central_feeds` must prune tweets `> 7d` and cap `feed-x-weekly.json` at Top 30; `central_feed` podcast preparation must honor `14d` biweekly, `disabled_starter_handles`, `extra_guests`, and custom `per_channel_cap` locally in `< 10ms` without hitting YouTube watch pages (pinned in Task 6).

---

## File Structure

| File | Responsibility |
| :--- | :--- |
| `pyproject.toml`, `requirements.txt`, `.env.example`, `.gitignore`, `LICENSE` | Python `>= 3.9` packaging (`brief` entrypoint), minimal deps, Ruff config, clean repo hygiene |
| `config/starter-sources.json`, `config/config-schema.json` | Starter public X List (`2122626655709729074`), 16 starter YouTube channels with filter categories, `guest_watchlist`, user config schema |
| `scripts/check_repo_hygiene.py` | Offline check for broken relative Markdown links, leaked secrets/personal paths, and forbidden LLM SDK imports |
| `src/builder_brief/io_utils.py` | Atomic locked JSON I/O, canonical `url_key`, secret redaction, IANA/offset TZ helpers, bounded `parallel_map`, SSRF-safe public article fetcher |
| `src/builder_brief/config.py` | `~/.awesome-builder-brief/` layout, `config.json` & `.env` loader, repo/package resource resolver, prompt override loader (`user > repo`) |
| `src/builder_brief/x_content.py` | `twitterapi.io` payload normalization (Note Tweets, full X Articles, `t.co`/external URLs, quotes, thread cues) |
| `src/builder_brief/x_fetcher.py` | X List scan, in-memory self-thread stitching, 4-stage funnel, HN heat score, Note Tweet hydration, `/twitter/article`, `/twitter/tweet/thread_context`, ad-filtered replies, blog enrichment, post-draft `record_x_digest` |
| `src/builder_brief/youtube_transcript.py` | Dual-source transcript fetch (`--prefer-free`), `>= 90%` coverage & `>= 60%` Latin-ratio gates, watch-page metadata/chapter parser, disk cache, chapter/minute-bucket chunker |
| `src/builder_brief/verify_digest.py` | Zero-token Layer-3 validator for Step-2 Markdown timestamps, bounds, monotonicity, and YouTube links |
| `src/builder_brief/podcast_funnel.py` | Handle-to-`UC...` resolver, Atom RSS poller (SQLite & JSON state), 1-unit Data API v3 batch enricher + watch-page fallback, 3-stage pre-transcript scoring (`PER_CHANNEL_CAP=5`), Step-1 transcript budgeting |
| `src/builder_brief/feed_client.py` | Dual-source client (`central_feed` from orphan `feeds` branch vs `byok` local fetch) + maintainer `build_central_feeds` |
| `src/builder_brief/roster_sync.py` | `/twitter/list/members` fetcher + marker-bounded README rich-link roster updater |
| `src/builder_brief/drafter.py` | Zero-LLM-SDK headless drafter (`AGENT_CMD` or pure-`requests` OpenAI/Gemini/Anthropic REST) + `run_auto` + optional `delivery.command` hook |
| `src/builder_brief/cli.py`, `__main__.py` | Thin deterministic `brief` CLI exposing all 13 pipeline subcommands |
| `prompts/*.md`, `samples/*.md` | Clean standard-Markdown editorial specs (`x-digest`, `podcast-weekly`, `podcast-deep-nav`, `translate`) & offline demos |
| `SKILL.md`, `CLAUDE.md`, `AGENTS.md`, `README.md`, `README.zh-CN.md` | Agent Skill onboarding/workflow spec, cross-agent invariants, English-first & Chinese homepages |
| `.github/workflows/ci.yml`, `.github/workflows/generate-feeds.yml` | Cross-OS Python 3.9–3.13 CI matrix & daily single-commit orphan `feeds` branch publisher |

---

### Task 1: Repo Scaffold, Packaging, Starter Config & Hygiene Guard

**Files:**
- Create: `pyproject.toml`
- Create: `requirements.txt`
- Create: `.env.example`
- Create: `.gitignore`
- Create: `LICENSE`
- Create: `config/starter-sources.json`
- Create: `config/config-schema.json`
- Create: `scripts/check_repo_hygiene.py`
- Create: `src/builder_brief/__init__.py`
- Create: `src/builder_brief/__main__.py`
- Create: `docs/superpowers/specs/2026-12-16-awesome-builder-brief-design.md`
- Create: `docs/superpowers/plans/2026-12-16-awesome-builder-brief.md`
- Test: `tests/test_repo_hygiene.py`

**Interfaces:**
- Consumes: Approved spec & plan artifacts.
- Produces:
  - Package `builder_brief` (`__version__ = "0.1.0"`, console script `brief = "builder_brief.cli:main"`).
  - `config/starter-sources.json` containing `x.list_id = "2122626655709729074"`, `youtube_channels` (exact 16 channels with `handle`, `channel_id`, `name`, `category`, `weight`), and `guest_watchlist`.
  - `scripts/check_repo_hygiene.py` exposing `check_repo(root: Path, files: list[str] | None = None) -> list[str]` and `main() -> int`.

- [ ] **Step 1: Initialize `<repo-root>` repo and write failing hygiene & starter-config tests**

Initialize Git (`git init -b main`), copy the approved Spec and Plan into `docs/superpowers/`, and write `tests/test_repo_hygiene.py` with:
- `test_starter_sources_pins_exact_x_list_and_16_youtube_channels`: asserts `x.list_id == "2122626655709729074"`, exactly 16 channels matching the spec handles (no Anthropic/OpenAI/DeepMind/MLST/DavidSenra/mattpalmer), `aiDotEngineer` has `category == "talk"`, `LangChain` has `category == "vendor_filtered"`, and `guest_watchlist` is non-empty.
- `test_hygiene_flags_broken_link_secret_home_path_and_llm_sdk`: runs `check_repo(tmp_dir)` against temp fixtures containing a broken relative Markdown link, `sk-<redacted-example-token>`, `<example-home-dir>/foo`, and `import openai` inside `src/builder_brief/bad.py`; asserts all 4 errors are reported.

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m unittest tests/test_repo_hygiene.py -v`
Expected: FAIL (`ModuleNotFoundError` / `FileNotFoundError`).

- [ ] **Step 3: Create scaffold files, `config/starter-sources.json`, `config/config-schema.json`, and `scripts/check_repo_hygiene.py`**

Implement:
- `pyproject.toml`: `requires-python = ">=3.9"`, deps `["requests>=2.32.5", "youtube-transcript-api>=0.6.3"]`, `[project.scripts] brief = "builder_brief.cli:main"`, `[tool.ruff]` (`target-version = "py39"`, `line-length = 140`, `select = ["E9", "F", "W6"]`), plus package-data config so `prompts/`, `config/`, and `samples/` are discoverable in both editable clones and wheel installs.
- `config/starter-sources.json`: exact 16 channels (populate known `UC...` IDs for the 10 carried from `radar_channels.json`, and empty/resolved IDs for the 6 new handles `@AndrejKarpathy`, `@lexfridman`, `@pragmaticengineer`, `@SemiAnalysis`, `@RyanLPeterman`, `@LangChain` — resolve and fill their real `UC...` IDs once Task 5's resolver runs or during setup!).
- `scripts/check_repo_hygiene.py`: AST check rejecting `openai`, `anthropic`, `google.genai`, `google.generativeai`, `litellm` in `src/` and `scripts/`; regex scan for secrets and personal home paths; relative Markdown link check across tracked `.md` files (with fallback file walk when outside git).

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m unittest tests/test_repo_hygiene.py -v && python3 scripts/check_repo_hygiene.py`
Expected: PASS (`2/2 OK` and `[OK]`).

- [ ] **Step 5: Commit**

```bash
git add .
git commit -m "chore: scaffold awesome-builder-brief package, starter config & hygiene guard"
```

---

### Task 2: Core I/O Utilities, SSRF Guard, Locking & User Config (`io_utils.py`, `config.py`)

**Files:**
- Create: `src/builder_brief/io_utils.py`
- Create: `src/builder_brief/config.py`
- Test: `tests/test_io_and_config.py`

**Interfaces:**
- Consumes: `config/starter-sources.json` (Task 1).
- Produces:
  - `io_utils.py`:
    - `atomic_json_write(path: Path, data: Any, *, indent: int | None = 2) -> None`
    - `atomic_json_update(path: Path, updater: Callable[[dict], dict], *, indent: int | None = 2) -> dict`
    - `url_key(url: str) -> str`
    - `redact_secrets(text: str) -> str`
    - `resolve_tz(tz_name: str | None = None) -> tzinfo`
    - `tz_now(tz_name: str | None = None) -> datetime`
    - `tz_today(tz_name: str | None = None) -> str`
    - `get_thread_session(*, proxy_url: str | None = None) -> requests.Session`
    - `parallel_map(fn: Callable, items: Iterable, *, max_workers: int = 8, total_timeout: float | None = None, default: Any = None, on_error: Callable | None = None) -> list`
    - `validate_public_url(url: str, *, resolver: Callable | None = None) -> tuple[bool, str]`
    - `fetch_public_article_text(url: str, *, timeout: float = 10.0, max_chars: int = 4000, min_chars: int = 180) -> str`
  - `config.py`:
    - `DEFAULT_USER_DIR = Path.home() / ".awesome-builder-brief"`
    - `CENTRAL_FEED_BASE = "https://raw.githubusercontent.com/shirleyisdoingrightthings/awesome-builder-brief/feeds"`
    - `default_config() -> dict`
    - `load_config(user_dir: Path | None = None) -> dict`
    - `save_config(cfg: dict, user_dir: Path | None = None) -> Path`
    - `load_env_file(path: Path) -> dict[str, str]`
    - `apply_user_env(user_dir: Path | None = None) -> dict[str, str]`
    - `load_starter_sources(repo_root: Path | None = None) -> dict`
    - `resolve_prompt(name: str, *, user_dir: Path | None = None, repo_root: Path | None = None) -> str`
    - `load_prompts(names: Sequence[str], *, user_dir: Path | None = None, repo_root: Path | None = None) -> dict[str, str]`

- [ ] **Step 1: Write failing tests in `tests/test_io_and_config.py`**

Tests to write:
- `test_atomic_json_write_cleans_temp_on_replace_failure` (asserts original file preserved and zero `.tmp` files remain).
- `test_atomic_json_update_works_without_fcntl` (patches `fcntl = None`, verifies lock fallback).
- `test_url_key_normalizes_x_twitter_and_tracking_params` (`twitter.com` == `x.com`, strips `utm_*`, `s`, `t`).
- `test_redact_secrets_masks_api_keys_bearer_and_proxy_credentials` (redacts `X-API-Key`, `Bearer`, `http://<user>:<pass>@proxy`, `?key=...`, `?api_key=...`).
- `test_fetch_public_article_blocks_ssrf_redirect_to_private_and_metadata_ip` (**Review Focus #1**: first hop `https://public.example/post` returns 302 to `http://169.254.169.254/latest/meta-data` or `http://127.0.0.1/secret`; asserts request is rejected before connecting to hop 2 and returns `""`).
- `test_load_config_merges_defaults_and_prompt_override_beats_repo` (verifies `user_dir/prompts/x-digest.md` overrides repo `prompts/x-digest.md`, `default_config()["podcast"]["per_channel_cap"] == 5`, `default_config()["x"]["list_id"] == "2122626655709729074"`, and `.env` never clobbers explicit `os.environ`).

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m unittest tests/test_io_and_config.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement `src/builder_brief/io_utils.py` and `src/builder_brief/config.py`**

Port battle-tested atomic locking, secret redaction, TZ resolution, bounded `parallel_map`, and hop-by-hop SSRF public-IP validation from `<daily-bots-ref>/shared/_bot_core/` (cleanly stripped of Feishu/Notion/bu_attr indirection). Resolve package defaults via `repo_root` first and `importlib.resources` fallback.

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m unittest tests/test_io_and_config.py -v`
Expected: PASS (`6/6 OK`).

- [ ] **Step 5: Commit**

```bash
git add src/builder_brief/io_utils.py src/builder_brief/config.py tests/test_io_and_config.py
git commit -m "feat(core): add atomic I/O, SSRF-safe web fetch, redaction & user config"
```

---

### Task 3: X Deep Debates Content Normalizer, Fetcher & Post-Draft State Recorder (`x_content.py`, `x_fetcher.py`)

**Files:**
- Create: `src/builder_brief/x_content.py`
- Create: `src/builder_brief/x_fetcher.py`
- Test: `tests/test_x_pipeline.py`

**Interfaces:**
- Consumes: `io_utils.py` (`url_key`, `parallel_map`, `fetch_public_article_text`, `get_thread_session`, `atomic_json_write`, `atomic_json_update`, `redact_secrets`, `tz_today`).
- Produces:
  - `x_content.py`:
    - `extract_url_pairs(tweet_obj: dict) -> list[tuple[str, str]]`
    - `extract_tweet_raw_text(tweet_obj: dict) -> str`
    - `looks_truncated_tweet(tweet_obj: dict) -> bool`
    - `looks_like_thread_start(text: str) -> bool`
    - `has_x_article(tweet_obj: dict) -> bool`
    - `has_complete_article_body(article_obj: dict | None, *, min_chars: int = 800) -> bool`
    - `extract_article_text(article_obj: dict | None) -> tuple[str, str]`
    - `format_tweet_text(tweet_obj: dict) -> str`
    - `extract_ext_urls(tweet_obj: dict) -> list[str]`
  - `x_fetcher.py`:
    - `calc_discussion_heat(row: dict) -> int`
    - `apply_quality_funnel(raw_rows: list[dict], *, per_account_cap: int = 2, cross_author_target_cap: int = 2) -> tuple[list[dict], dict[str, int]]`
    - `select_diverse_context_rows(rows: list[dict], *, limit: int = 40) -> list[dict]`
    - `fetch_x_list(list_id: str, api_key: str, *, sent_before: set[str] | None = None, window_hours: int = 24, per_account_cap: int = 2, article_max_chars: int = 30000, ext_blog_max_chars: int = 4000, enrich_details: bool = True) -> tuple[list[dict], dict]`
    - `format_x_context(rows: list[dict], stats: dict, *, recent_headlines: list[dict] | None = None, article_max_chars: int = 30000, ext_blog_max_chars: int = 4000) -> str`
    - `load_x_state(state_dir: Path, *, tz_name: str = "UTC") -> tuple[set[str], list[dict]]`
    - `record_x_digest(draft_markdown: str, state_dir: Path, *, tz_name: str = "UTC", archive_dir: Path | None = None) -> dict`

- [ ] **Step 1: Write failing tests in `tests/test_x_pipeline.py`**

Tests to write:
- `test_discussion_heat_and_four_stage_funnel_diversity`: pins `likes + replies*12 + retweets*3 + quotes*8 + 180*has_article`, `0.25x` ICYMI/repeat penalty, empty reaction QT drops, cross-author target cap `2`, per-builder cap `2`, and breadth-first selection.
- `test_partial_inline_x_article_triggers_full_fetch_and_explicit_cap_warning` (**Review Focus #2**): list payload returns 2-paragraph `< 800`-char `article.contents` teaser → asserts `/twitter/article` is called, `12,000`-char body is kept intact, `35,000`-char body caps at `30,000` with explicit truncation warning, and `article_max_chars=0` keeps all `35,000` chars.
- `test_note_tweet_hydration_self_thread_stitching_and_reply_dedup` (**Review Focus #2**): truncated 265-char `isNoteTweet` ending in `…` hydrates via batched `/twitter/tweets`; 3-part author self-thread stitches chronologically without counting against `per_account_cap`; thread tweet IDs are stripped from `top_replies`; promoted non-reply ads (`isReply=False`) are stripped; author self-replies capped at `1` in `top_replies`.
- `test_weekly_window_scales_list_scan_limit_to_1500`: passing `window_hours=168` sets effective scan cap to `1500` (vs `300` for `24h`).
- `test_record_x_digest_extracts_published_urls_and_headlines_only_post_draft` (**Review Focus #2**): verifies `fetch_x_list` never mutates `state_dir`, while `record_x_digest` parses final Markdown, writes only published URLs to 7-day `x_sent_urls.json` and headings to 5-day `x_recent_headlines.json`, and prunes entries older than 7d / 5d.

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m unittest tests/test_x_pipeline.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement `src/builder_brief/x_content.py` and `src/builder_brief/x_fetcher.py`**

Port clean logic from `<daily-bots-ref>/ai-builder-bot/twitterapi_content.py` and `builder_report.py` (commit `2833fd9`), removing all Feishu/Notion/daily-ledger coupling, making every limit parameterizable, scaling `LIST_SCAN_LIMIT = 1500` when `window_hours >= 72`, and implementing `load_x_state` + `record_x_digest` for standard Markdown drafts.

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m unittest tests/test_x_pipeline.py -v`
Expected: PASS (`5/5 OK`).

- [ ] **Step 5: Commit**

```bash
git add src/builder_brief/x_content.py src/builder_brief/x_fetcher.py tests/test_x_pipeline.py
git commit -m "feat(x): port hardened X List funnel, full articles, thread stitching & post-draft recorder"
```

---

### Task 4: YouTube Dual-Source Transcript Fetcher, Chapter Chunker & Layer-3 Verifier (`youtube_transcript.py`, `verify_digest.py`)

**Files:**
- Create: `src/builder_brief/youtube_transcript.py`
- Create: `src/builder_brief/verify_digest.py`
- Test: `tests/test_youtube_and_verify.py`

**Interfaces:**
- Consumes: `io_utils.py` (`atomic_json_write`, `get_thread_session`, `redact_secrets`).
- Produces:
  - `youtube_transcript.py`:
    - `COVERAGE_THRESHOLD = 0.90`
    - `LATIN_RATIO_THRESHOLD = 0.60`
    - `extract_video_id(url: str) -> str | None`
    - `parse_chapters_from_description(description: str, duration_seconds: int | None = None) -> list[dict]` (`[{"title": str, "start_seconds": int, "timestamp": str}]`)
    - `fetch_watch_metadata(video_id: str) -> dict` (`title`, `duration_seconds`, `description`, `chapters`, `throttled`)
    - `fetch_transcript(url_or_id: str, *, prefer_free: bool = True, cache_dir: Path | None = None, paid_api_key: str = "") -> dict`
    - `build_chapter_buckets(transcript: str, *, chapters: list[dict] | None = None, duration_seconds: int | None = None, bucket_minutes: int = 4) -> list[dict]`
  - `verify_digest.py`:
    - `verify_deep_nav_markdown(markdown_text: str, *, video_id: str, duration_seconds: int) -> tuple[bool, list[str]]`

- [ ] **Step 1: Write failing tests in `tests/test_youtube_and_verify.py`**

Tests to write:
- `test_extract_video_id_and_parse_official_chapters`: covers `youtu.be/`, `watch?v=`, `/shorts/`, `/embed/`, and descriptions with `00:00 Intro`, `14:22 Architecture`, `1:05:10 Q&A` (converting to exact seconds `0`, `862`, `3910`).
- `test_transcript_coverage_gate_switches_source_and_fails_when_both_partial` (**Review Focus #3**): free source covers only `55%` (`< 0.90`) → tries paid source if configured; when both are `< 0.90`, raises/returns explicit error instead of silently passing half a transcript.
- `test_language_spoof_gate_rejects_mislabeled_non_latin_en_track` (**Review Focus #3**): track tagged `en` containing Arabic/Cyrillic text (`latin_ratio < 0.60`) is rejected and triggers fallback.
- `test_transcript_disk_cache_reused_without_refetch`: second call to `fetch_transcript` with `cache_dir` returns cached JSON with 0 network calls.
- `test_build_chapter_buckets_uses_official_chapters_or_minute_anchors`: tests both official-chapter bucketing and fallback 4-minute anchored bucketing with exact `[MM:SS]` + `t=<seconds>`.
- `test_verify_deep_nav_markdown_catches_timestamp_drift_bounds_order_and_wrong_video` (**Review Focus #3**): passes valid 4-chapter Markdown; rejects `[10:00](https://youtu.be/VID?t=500)` (label != seconds), `t >= duration_seconds`, non-monotonic order (`[20:00]` before `[12:00]`), `< 3` jump links, and wrong `video_id`.

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m unittest tests/test_youtube_and_verify.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement `src/builder_brief/youtube_transcript.py` and `src/builder_brief/verify_digest.py`**

Implement clean dual-source transcript fetcher (porting the proven `>= 0.90` coverage & `>= 0.60` Latin-ratio logic from `youtube-transcript-scraper-and-summary`), watch-page metadata + official chapter extraction (with `< 50KB` soft-throttle detection), disk cache under `cache/transcripts/<vid>.json`, chapter bucketing, and `verify_deep_nav_markdown` zero-token validator.

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m unittest tests/test_youtube_and_verify.py -v`
Expected: PASS (`6/6 OK`).

- [ ] **Step 5: Commit**

```bash
git add src/builder_brief/youtube_transcript.py src/builder_brief/verify_digest.py tests/test_youtube_and_verify.py
git commit -m "feat(youtube): add dual-source transcript gates, chapter bucketing & timestamp verifier"
```

---

### Task 5: Podcast RSS Sampler, 1-Unit Metadata Enricher & 3-Stage Pre-Transcript Funnel (`podcast_funnel.py`)

**Files:**
- Create: `src/builder_brief/podcast_funnel.py`
- Test: `tests/test_podcast_funnel.py`

**Interfaces:**
- Consumes: `io_utils.py`, `youtube_transcript.py` (`fetch_watch_metadata`, `fetch_transcript`, `parse_chapters_from_description`, `build_chapter_buckets`).
- Produces:
  - `PODCAST_PER_CHANNEL_CAP = 5`
  - `STEP1_TOTAL_CHAR_BUDGET = 120000`
  - `resolve_channel_handle(handle: str) -> str | None`
  - `poll_channels_rss(channels: list[dict], *, state: dict | None = None, db_path: Path | None = None, now: datetime | None = None) -> tuple[dict, dict]`
  - `enrich_videos_metadata(videos: list[dict], *, api_key: str = "", allow_watch_fallback: bool = True, max_watch_fetches: int = 40) -> list[dict]`
  - `compute_channel_baseline(channel_videos: list[dict], *, now: datetime, exclude_video_id: str | None = None) -> tuple[float | None, int]`
  - `run_stage2_funnel(pool_videos: list[dict], *, channels: list[dict], guest_watchlist: list[str], days: int = 7, per_channel_cap: int = 5, disabled_handles: set[str] | None = None, now: datetime | None = None) -> tuple[list[dict], dict]`
  - `attach_step1_transcripts(survivors: list[dict], *, cache_dir: Path, paid_api_key: str = "", total_char_budget: int = 120000) -> list[dict]`

- [ ] **Step 1: Write failing tests in `tests/test_podcast_funnel.py`**

Tests to write:
- `test_resolve_channel_handle_and_iso8601_duration_parser`: extracts `UC...` from channel HTML and parses `PT1H23M15S`, `PT18M4S`, `PT55S`.
- `test_enrich_videos_metadata_batches_50_ids_in_single_api_call`: feeds 65 videos → asserts exactly 2 calls to `youtube/v3/videos` (`50 + 15`), populating `duration_seconds`, `views`, `likes`, `comments`, `description`, `tags`, and official `chapters`.
- `test_stage2_funnel_ai_engineer_conference_cap_and_short_talk_exemption` (**Review Focus #4**): `AI Engineer` drops 15 talks (including an 8-min high-engagement talk and a 2-min Short) alongside Dwarkesh & Karpathy uploads → asserts `< 3 min` Short dropped, 8-min talk KEPT (exempt from 15-min podcast floor), `AI Engineer` capped at top **5** (`PODCAST_PER_CHANNEL_CAP=5`) ranked by views + likes + comments + guest weight, while Dwarkesh & Karpathy also survive (no global episode ceiling).
- `test_stage2_funnel_mixed_and_langchain_vendor_filters` (**Review Focus #4**): drops non-AI `a16z` crypto episode, non-AI `Lex Fridman` MMA episode, and `@LangChain` `"Introducing LangChain v0.3 Quickstart Tutorial"`; keeps `@LangChain` `"Interrupt: How Stripe Built Production Agents"` and AI `a16z` / `Lenny` / `Ryan Peterman` episodes.
- `test_single_sample_cold_start_and_multiday_velocity_scoring` (**Review Focus #4**): verifies cold-start scoring works cleanly with only 1 RSS sample using maturity-curve baseline, and upgrades smoothly when `>= 2` samples exist; also verifies `quality_floor=0.75` drops mediocre filler while preserving rare-channel uploads (`AndrejKarpathy`, `WelchLabs`, `dwarkeshpatel`, `SemiAnalysis`) and watchlist guests.
- `test_attach_step1_transcripts_budgets_mega_week_while_caching_full_transcripts` (**Review Focus #4**): 10 surviving episodes totaling `200,000` chars (> `120,000` budget) → asserts full raw transcripts are cached intact on disk for Step 2, while Step 1 payload receives budgeted chapter/window excerpts within budget.

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m unittest tests/test_podcast_funnel.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement `src/builder_brief/podcast_funnel.py`**

Implement RSS poller (dual backend: local SQLite `podcast_radar.db` + JSON state dict for GitHub Actions, 45-day rolling sample retention), 1-unit `YOUTUBE_DATA_API_KEY` batch enricher with 0-key watch-page fallback, exact 3-stage pre-transcript scoring funnel (`rel_adj * eng_bonus * channel_weight * guest_mult`, `per_channel_cap=5`, per-channel `podcast`/`talk`/`mixed`/`vendor_filtered` gates), and budgeted local free transcript attachment.

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m unittest tests/test_podcast_funnel.py -v`
Expected: PASS (`6/6 OK`).

- [ ] **Step 5: Commit**

```bash
git add src/builder_brief/podcast_funnel.py tests/test_podcast_funnel.py
git commit -m "feat(podcast): add RSS sampler, 1-unit API enricher & 3-stage pre-transcript funnel"
```

---

### Task 6: Dual-Source Feed Client, Rolling Feed Builder & README Roster Sync (`feed_client.py`, `roster_sync.py`)

**Files:**
- Create: `src/builder_brief/feed_client.py`
- Create: `src/builder_brief/roster_sync.py`
- Test: `tests/test_feed_client_and_roster.py`

**Interfaces:**
- Consumes: `config.py`, `io_utils.py`, `x_fetcher.py`, `podcast_funnel.py`.
- Produces:
  - `feed_client.py`:
    - `merge_weekly_x_feed(previous_weekly: dict | None, daily_rows: list[dict], *, now: datetime | None = None, max_items: int = 30) -> dict`
    - `build_central_feeds(out_dir: Path, *, x_api_key: str, x_list_id: str, youtube_api_key: str = "", prev_feeds_dir: Path | None = None, prev_feeds_base_url: str | None = None) -> dict`
    - `prepare_x_payload(cfg: dict, *, user_dir: Path | None = None, live: bool = False, window_override: str | None = None) -> dict`
    - `prepare_podcast_week_payload(cfg: dict, *, user_dir: Path | None = None, live: bool = False, days_override: int | None = None) -> dict`
  - `roster_sync.py`:
    - `fetch_x_list_members(list_id: str, api_key: str) -> list[dict]`
    - `render_x_roster_markdown(members: list[dict], list_id: str) -> str`
    - `render_youtube_roster_markdown(channels: list[dict]) -> str`
    - `sync_readme_rosters(repo_root: Path, *, x_members: list[dict] | None = None) -> list[Path]`

- [ ] **Step 1: Write failing tests in `tests/test_feed_client_and_roster.py`**

Tests to write:
- `test_merge_weekly_x_feed_prunes_older_than_7d_dedups_and_caps_top_30` (**Review Focus #5**): merges 25 previous items (5 aged 8 days, 20 fresh) + 20 new daily items (3 overlapping IDs with fresher metrics) → asserts all 5 `> 7d` entries are completely gone, duplicates keep fresher version, and output has exactly 30 items sorted by `heat_score` descending.
- `test_prepare_x_payload_routes_central_daily_weekly_and_byok`: verifies `central_feed` fetches `feed-x.json` for daily and `feed-x-weekly.json` for weekly, filters read-only against `x_sent_urls.json`, injects `x_recent_headlines`, and switches to `fetch_x_list` when `mode == "byok"` or `live=True`.
- `test_prepare_podcast_week_central_pool_runs_stage2_locally_with_user_overrides` (**Review Focus #5**): loads mocked 14-day `feed-podcasts-pool.json`, applies `days=14`, `disabled_starter_handles={"a16z"}`, `extra_guests=["Lauren Tan"]`, and `per_channel_cap=3` locally without touching YouTube watch pages or RSS, then calls local `attach_step1_transcripts`.
- `test_sync_readme_rosters_replaces_only_marker_blocks`: updates `<!-- ROSTER:X:START/END -->` and `<!-- ROSTER:YT:START/END -->` in temp `README.md` & `README.zh-CN.md` without disturbing surrounding content.

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m unittest tests/test_feed_client_and_roster.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement `src/builder_brief/feed_client.py` and `src/builder_brief/roster_sync.py`**

Implement `merge_weekly_x_feed`, `build_central_feeds` (writing `feed-x.json`, `feed-x-weekly.json`, `feed-podcast-state.json`, and 14-day pre-Stage-2 `feed-podcasts-pool.json`), dual-source `prepare_x_payload` / `prepare_podcast_week_payload`, and `roster_sync.py`.

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m unittest tests/test_feed_client_and_roster.py -v`
Expected: PASS (`4/4 OK`).

- [ ] **Step 5: Commit**

```bash
git add src/builder_brief/feed_client.py src/builder_brief/roster_sync.py tests/test_feed_client_and_roster.py
git commit -m "feat(feeds): add central/BYOK feed client, 7d rolling X builder & README roster sync"
```

---

### Task 7: Zero-SDK Headless Drafter & Thin `brief` CLI (`drafter.py`, `cli.py`)

**Files:**
- Create: `src/builder_brief/drafter.py`
- Create: `src/builder_brief/cli.py`
- Modify: `src/builder_brief/__main__.py`
- Test: `tests/test_drafter_and_cli.py`

**Interfaces:**
- Consumes: `config.py`, `io_utils.py`, `x_fetcher.py`, `podcast_funnel.py`, `youtube_transcript.py`, `verify_digest.py`, `feed_client.py`, `roster_sync.py`.
- Produces:
  - `drafter.py`:
    - `draft_from_payload(kind: str, payload: dict, *, env: dict[str, str] | None = None, timeout: int = 300) -> str`
    - `dispatch_delivery_hook(markdown_text: str, *, cfg: dict, kind: str, target_id: str = "") -> dict`
    - `run_auto(target: str, *, user_dir: Path | None = None, live: bool = False) -> int`
  - `cli.py`:
    - `build_parser() -> argparse.ArgumentParser`
    - `main(argv: list[str] | None = None) -> int` (exposing all 13 commands: `prepare-x`, `record-x`, `poll-podcasts`, `prepare-podcast-week`, `fetch-yt`, `verify-yt`, `draft`, `auto`, `resolve-channel`, `sync-roster`, `feed-build`, `demo`, `doctor`).

- [ ] **Step 1: Write failing tests in `tests/test_drafter_and_cli.py`**

Tests to write:
- `test_draft_with_agent_cmd_stdin_and_prompt_placeholder`: verifies both stdin CLI (`claude -p`) and `{prompt}` arg CLI (`agy -p {prompt}`), with Windows-safe splitting.
- `test_draft_with_pure_requests_rest_openai_gemini_anthropic`: mocks `requests.Session.post` for all 3 provider payload formats; asserts zero LLM SDK imports.
- `test_run_auto_x_records_state_only_after_draft_succeeds_and_invokes_delivery_hook`: verifies failed draft leaves `x_sent_urls.json` untouched; successful draft calls `record_x_digest`, writes Markdown archive if configured, and pipes Markdown to `delivery.command` when configured.
- `test_run_auto_yt_retries_once_on_verify_failure`: first draft has bad timestamp → `verify_deep_nav_markdown` fails → retries once with verifier diagnostics → passes on second draft.
- `test_cli_subcommands_demo_doctor_verify_and_secret_redaction`: verifies all 13 subcommands parse cleanly, `brief doctor` never prints raw secret tokens, and subprocess execution under `PYTHONUTF8=1` returns clean UTF-8 output.

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m unittest tests/test_drafter_and_cli.py -v`
Expected: FAIL (`ModuleNotFoundError`).

- [ ] **Step 3: Implement `src/builder_brief/drafter.py`, `src/builder_brief/cli.py`, and `__main__.py`**

Implement zero-LLM-SDK drafter (`AGENT_CMD` + pure-`requests` OpenAI/Gemini/Anthropic REST), `dispatch_delivery_hook` (optional local file save + optional user `delivery.command` stdin pipe — zero built-in chat adapters), and the 13-subcommand `brief` CLI.

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m unittest tests/test_drafter_and_cli.py -v`
Expected: PASS (`5/5 OK`).

- [ ] **Step 5: Commit**

```bash
git add src/builder_brief/drafter.py src/builder_brief/cli.py src/builder_brief/__main__.py tests/test_drafter_and_cli.py
git commit -m "feat(cli): add zero-SDK headless drafter and thin deterministic brief CLI"
```

---

### Task 8: Editorial Prompts, Offline Samples & Bilingual Docs (`prompts/`, `samples/`, `README*`, `AGENTS.md`, `CLAUDE.md`)

**Files:**
- Create: `prompts/x-digest.md`
- Create: `prompts/podcast-weekly.md`
- Create: `prompts/podcast-deep-nav.md`
- Create: `prompts/translate.md`
- Create: `samples/sample-x-digest.md`
- Create: `samples/sample-podcast-weekly.md`
- Create: `samples/sample-podcast-deep-nav.md`
- Create: `README.md`
- Create: `README.zh-CN.md`
- Create: `CLAUDE.md`
- Create: `AGENTS.md`
- Test: `tests/test_prompts_and_samples.py`

**Interfaces:**
- Consumes: `config.py` (`load_prompts`), `verify_digest.py` (`verify_deep_nav_markdown`), `roster_sync.py` (`render_youtube_roster_markdown`), `scripts/check_repo_hygiene.py`.
- Produces: Standard-Markdown editorial prompts, offline demo files, bilingual READMEs with `<!-- ROSTER:X:START/END -->` and `<!-- ROSTER:YT:START/END -->` blocks + niche customization CTA.

- [ ] **Step 1: Write failing tests in `tests/test_prompts_and_samples.py`**

Tests to write:
- `test_all_prompts_load_and_use_pure_markdown_without_feishu_html_whitelist`: loads all 4 prompts via `load_prompts`, asserts zero `<b>` / `<a href=` output-format mandates, and verifies `podcast-deep-nav.md` includes Layer-2 verification instructions and the `youtube-transcript-scraper-and-summary` cross-link.
- `test_sample_deep_nav_passes_deterministic_timestamp_verifier`: runs `verify_deep_nav_markdown` on `samples/sample-podcast-deep-nav.md` and asserts `(True, [])`.
- `test_bilingual_readmes_contain_roster_markers_niche_cta_and_pass_hygiene`: asserts both `README.md` and `README.zh-CN.md` contain `<!-- ROSTER:X:START -->`, `<!-- ROSTER:YT:START -->`, clickable links to `https://x.com/i/lists/2122626655709729074` and all 16 starter YouTube channels, and pass `check_repo`.

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m unittest tests/test_prompts_and_samples.py -v`
Expected: FAIL (`FileNotFoundError`).

- [ ] **Step 3: Author prompts, offline samples, `README.md`, `README.zh-CN.md`, `CLAUDE.md`, and `AGENTS.md`**

Key copy requirements:
- `prompts/x-digest.md`: standard Markdown, blank line before bullet lists (from `daily-bots` `3ea76a2`), 30-Second Scan, 5–7 deep debate items (4–5 on quiet days), zero fabricated replies, AI-cliché blacklist, optional Quick Radar.
- `prompts/podcast-weekly.md`: zero view/like/baseline stats shown to readers; compact overview table + numbered cards (`<= 5` sentences + `3–5` standard / `6–8+` high-density bullets) + one-line Step-2 invitation.
- `prompts/podcast-deep-nav.md`: Direct Title linked to video → Guest & Context → Core Takeaways → Chapter-by-Chapter Deep-Nav (`## [MM:SS](https://youtu.be/<VID>?t=<S>) ...`) + Layer-2 transcript/proper-noun verification rules + cross-link to `https://github.com/shirleyisdoingrightthings/youtube-transcript-scraper-and-summary`.
- `prompts/translate.md`: crisp `en` / `zh` / paragraph-interleaved `bilingual` rules.
- `README.md` & `README.zh-CN.md`: English-first positioning, 60s Zero-Key Quick Start (`.venv` PEP 668 safe), clickable starter X List & 16-channel YouTube rosters inside markers, 1-sentence niche customization CTA, Before-vs-After signal comparison, Zero-Key vs BYOK & Headless Cron guide.

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m unittest tests/test_prompts_and_samples.py -v && python3 scripts/check_repo_hygiene.py`
Expected: PASS (`3/3 OK` and `[OK]`).

- [ ] **Step 5: Commit**

```bash
git add prompts samples README.md README.zh-CN.md CLAUDE.md AGENTS.md tests/test_prompts_and_samples.py
git commit -m "docs(prompts): add standard-Markdown prompts, offline samples & bilingual READMEs"
```

---

### Task 9: Root Agent Skill (`SKILL.md`, Audited via `superpowers:writing-skills`) & GitHub Actions (`ci.yml`, `generate-feeds.yml`)

**Files:**
- Create: `SKILL.md`
- Create: `.github/workflows/ci.yml`
- Create: `.github/workflows/generate-feeds.yml`
- Test: `tests/test_workflows_and_skill.py`

**Interfaces:**
- Consumes: `cli.py` (`build_parser`), `config.py`, `prompts/`.
- Produces: Cross-agent root `SKILL.md`, CI workflow, and orphan `feeds`-branch daily generator workflow.

- [ ] **Step 1: Write failing tests in `tests/test_workflows_and_skill.py`**

Tests to write:
- `test_skill_md_frontmatter_and_cli_command_alignment`: validates YAML frontmatter (`name: awesome-builder-brief`, trigger-focused `description`), verifies every `brief <subcmd>` cited in `SKILL.md` exists in `cli.build_parser()`, and verifies mandatory mentions of `brief record-x`, `brief verify-yt`, user-chosen delivery guidance (zero forced adapters), and `~/.awesome-builder-brief/prompts/` override path.
- `test_github_workflows_cover_ci_matrix_and_orphan_feeds_branch`: parses `ci.yml` and `generate-feeds.yml`, asserting `ci.yml` runs Python 3.9–3.13 across Ubuntu/macOS/Windows + Ruff + hygiene + unittest, and `generate-feeds.yml` passes `TWITTERAPI_IO_KEY` + `YOUTUBE_DATA_API_KEY`, runs `brief feed-build`, and force-pushes to an orphan `feeds` branch without committing to `main`.

- [ ] **Step 2: Run test to verify it fails**

Run: `python3 -m unittest tests/test_workflows_and_skill.py -v`
Expected: FAIL (`FileNotFoundError`).

- [ ] **Step 3: Author `SKILL.md` (applying `superpowers:writing-skills` discipline), `ci.yml`, and `generate-feeds.yml`**

Key requirements for `SKILL.md`:
- Concise, unambiguous, iron-clad agent instructions (platform detection → 5-question conversational onboarding covering independent X/Podcast frequencies, starter presets vs custom X List/YouTube channels, language `en`/`zh`/`bilingual`, timezone, user-chosen delivery wiring → immediate Welcome Digest).
- Explicit execution flows for Mode 1 (`prepare-x` → draft → deliver → mandatory `record-x`), Mode 2 Step 1 (`prepare-podcast-week` → draft shortlist), Mode 2 Step 2 (`fetch-yt` → draft Deep-Nav → mandatory `verify-yt` before delivering), and conversational settings/prompt customization.
- `generate-feeds.yml`: checks out `main`, optionally fetches existing `feeds` branch JSONs into a temp dir (`--state-in` / `--prev-feeds-dir`) so rolling 7-day `feed-x-weekly.json` and 45-day `feed-podcast-state.json` persist across runs, runs `brief feed-build`, initializes a fresh orphan commit in `_feeds_out`, and force-pushes `HEAD:refs/heads/feeds`.

- [ ] **Step 4: Run test to verify it passes**

Run: `python3 -m unittest tests/test_workflows_and_skill.py -v`
Expected: PASS (`2/2 OK`).

- [ ] **Step 5: Commit**

```bash
git add SKILL.md .github/workflows/ci.yml .github/workflows/generate-feeds.yml tests/test_workflows_and_skill.py
git commit -m "feat(skill,ci): add root SKILL.md, cross-OS CI matrix & orphan feeds workflow"
```

---

### Task 10: Resolve Starter Channel IDs, `.venv` Editable Install Smoke & Final Verification Gate

**Files:**
- Modify (if any of the 6 newly added starter YouTube channel IDs remain blank): `config/starter-sources.json`

**Interfaces:**
- Consumes: Complete `awesome-builder-brief` repository (Tasks 1–9).
- Produces: Verified editable `.venv` installation, populated `UC...` channel IDs for all 16 starter channels (when network is permitted; otherwise verified cleanly offline with clear maintainer note), and passing full verification gate.

- [ ] **Step 1: Create repo-local `.venv` and install editable package**

Run inside `<repo-root>`:
`python3 -m venv .venv && .venv/bin/pip install --no-build-isolation -e .` (or standard `.venv/bin/pip install -e .` when online).
Expected: `brief` console script installed in `.venv/bin/brief`.

- [ ] **Step 2: Smoke-test `brief` CLI offline commands**

Run:
```bash
.venv/bin/brief --help
.venv/bin/brief demo x
.venv/bin/brief demo podcast-week
.venv/bin/brief demo yt
.venv/bin/brief doctor
```
Expected: All commands exit `0` with clean Markdown/status output and zero leaked secrets.

- [ ] **Step 3: Resolve any remaining starter YouTube `UC...` IDs (online check, optional)**

Run: `.venv/bin/brief resolve-channel @AndrejKarpathy @lexfridman @pragmaticengineer @SemiAnalysis @RyanLPeterman @LangChain`
Update `config/starter-sources.json` with resolved `UC...` IDs if network is available, and commit.

- [ ] **Step 4: Run complete final verification gate**

Run:
```bash
python3 -m compileall -q -x '([/\\]\.git[/\\]|[/\\]\.venv[/\\]|[/\\]__pycache__[/\\])' .
ruff check .
python3 scripts/check_repo_hygiene.py
.venv/bin/python -m unittest discover -s tests -v
```
Expected: All 4 commands exit `0` (`All checks passed!`, `[OK]`, 100% offline tests green).
