# AGENTS.md — Cross-Agent Engineering Invariants (`awesome-builder-brief`)

> Applies to Claude Code, Codex, Antigravity, Cursor, OpenClaw, and Gemini CLI. Keep under 120 lines. Store user credentials, overrides, and runtime state under `~/.awesome-builder-brief/`, never in tracked files.

## 1. Architecture & Dependency Invariants

- **Python >= 3.9 cross-platform**: Every Python module uses `from __future__ import annotations`; avoid Python 3.10+ syntax (no parenthesized `with (...)` blocks or `X | Y` runtime `isinstance` unions). Support macOS, Linux, and Windows (`PYTHONUTF8=1`, UTF-8 subprocess decoding).
- **Minimal runtime dependencies**: Runtime depends strictly on `requests`, `youtube-transcript-api`, and the Python standard library. Do not add Node.js, `yt-dlp`, or heavy CLI/ORM frameworks.
- **Zero LLM SDK lock-in**: Never import `openai`, `anthropic`, `google.genai`, `google.generativeai`, or `litellm` in `src/`, `scripts/`, or `examples/` (enforced via AST in `scripts/check_repo_hygiene.py`). Editorial rules live solely in `prompts/*.md` and `SKILL.md`. Headless drafting (`src/builder_brief/drafter.py` + `ai_discovery.py`) runs only via `AGENT_CMD` subprocess (including `agy` `stream-json` NDJSON) or pure-`requests` REST (with `LLM_REASONING_EFFORT` + single 400 retry fallback).
- **6-command user CLI + maintainer entrypoint**: `brief` (`cli.py`) exposes strictly `morning`, `deep`, `source` (`add`/`delete <url>`), `config` (default zero-dependency keyboard wizard in `config_wizard.py`, plus `show`/`set`), `doctor` (default live health, 24h-cached release check, AI engine & connectivity scan; skips outbound probes only when `CI` or `BUILDER_BRIEF_OFFLINE` is truthy), and `update` (safe `git pull --ff-only` + conditional `.venv` reinstall in `updater.py`, with `--check`/`--json`). Bare `brief` renders the Wall Breaker landing screen and exits `0`; maintainer ops (`feed-build`, `sync-roster`) live in `python -m builder_brief.maintainer`. Live progress bars run strictly on `stderr` so piped `stdout` remains pure Markdown/JSON.
- **Pure standard Markdown IR & zero delivery bloat**: Prompts, samples, and outputs use pure standard Markdown only (never Feishu `<b>` / `<a href=>` / `<br>` HTML tags). Never hardcode Slack, Discord, Telegram, Feishu, Notion, Email, or TUI adapters into core; external push hooks live under `examples/hooks/send_*.py`, invoked via `delivery.local_dir` and/or `delivery.command` (`shell=False`).

## 2. Pipeline State, Concurrency & Security Gates

- **Read-only `--prepare` / post-draft `--record`**: `brief morning [x|blog|gh-hn] --prepare` (`x_sent_urls.json` 7d / `x_recent_headlines.json` 5d; `blog_sent_urls.json` 30d / `blog_recent_headlines.json` 14d; `gh_hn_seen_history.json` 30d) MUST remain strictly read-only in both `central_feed` and `byok` modes. Commit dedup state via `brief morning [x|blog|gh-hn] --record --input <draft.md>` (or at the end of `brief morning`) only after drafting and any `delivery.command` hook succeed.
- **Zero-key GitHub Trending & HN hygiene (`gh_hn_fetcher.py`)**: Parse GitHub Trending HTML and HN Algolia + Firebase APIs with stdlib + `requests` only (SSRF-validated article excerpts, per-source error isolation, 30-day seen-repo split into `fresh_repos` / `recurring_repos`, never fabricate missing HN comments or expose raw HN points/comment counts in digests).
- **Paywall honesty & Blog RSS hygiene (`blog_fetcher.py`)**: Parse RSS 2.0 / Atom 1.0 using stdlib `xml.etree.ElementTree` only (SSRF-validated redirects, `<= 4 MB`), guard CMS bulk-migration timestamp bursts (`>= 5` identical timestamps), apply conservative Layer-1 PR/promo/category filtering on `lab` sources only (never independent `builder` blogs), dedup same-title Substack cross-posts keeping longest body, cap per blog (`per_blog_cap = 3`, preferring official `/blog/<slug>` and `/blog/huggingface/<slug>` on hubs like Hugging Face), and tag `< 1,200`-char or paywalled excerpts as `[Paywalled / Excerpt Only]` so drafters never extrapolate paywalled content.
- **Atomic locked state writes**: Guard shared JSON state mutations through `atomic_json_write` / `atomic_json_update` (`fcntl.flock` / `msvcrt.locking` + `os.replace`) in `src/builder_brief/io_utils.py`.
- **Zero creator analytics leak**: `feed_client.py` (`_strip_creator_analytics`) strips `views`, `likes`, `comments`, `score`, `rel_adj`, `eng_bonus`, `channel_weight`, `guest_mult`, `channel_baseline`, `mature_count`, `true_velocity`, and `samples` before Step-1 podcast drafting. Never expose creator vanity metrics in reader digests.
- **SSRF-safe external blog fetching**: Route public article scraping through `fetch_public_article_text` (`io_utils.py`), validating both the initial host and every redirect hop against loopback, private, link-local, multicast, and reserved IPs with bounded response sizes.
- **Zero secret or path leaks**: Never pass credentials in CLI flags, store secrets in `config.json`, or log secrets/personal paths to `stdout` or `stderr`; write API keys only to `~/.awesome-builder-brief/.env` (`chmod 600` on POSIX) and mask errors through `redact_with_secrets` / `redact_secret_values` / `redact_secrets` (including `SOCIALDATA_API_KEY`, `X_BEARER_TOKEN`, `YOUTUBE_DATA_API_KEY`, `YOUTUBE_TRANSCRIPT_API_KEY`, `LLM_API_KEY`, and all 8 vendor env keys: `GEMINI_API_KEY`/`GOOGLE_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `XAI_API_KEY`, `KIMI_API_KEY`/`MOONSHOT_API_KEY`, `ZAI_API_KEY`/`ZHIPU_API_KEY`, `DEEPSEEK_API_KEY`, `MINIMAX_API_KEY`).
- **Pluggable X backends & decoupled central feeds**: Route X API selection/normalization through `src/builder_brief/x_providers.py` (`socialdata` > `x_api_v2`, keeping the 24-key row schema identical and per-request auth headers only). Keep `python -m builder_brief.maintainer feed-build --allow-partial-x` able to publish fresh YouTube podcast pools, blogs, and GH/HN even when X fails.

## 3. Verification & Transcript Integrity Gates

- **3-layer verification**:
  - **Layer 1 (`youtube_transcript.py`)**: Prefer free `youtube-transcript-api` (`--prefer-free`); enforce `>= 90%` duration coverage (`COVERAGE_THRESHOLD = 0.90`) and `>= 60%` Latin-character ratio (`LATIN_RATIO_THRESHOLD = 0.60`) for claimed English tracks before caching.
  - **Layer 2 (`prompts/podcast-deep-nav.md`)**: Ground claims in transcript segments, audit ASR-prone proper nouns against metadata, separate host questions from guest claims, and apply the AI-cliché blacklist.
  - **Layer 3 (`verify_digest.py` / `brief deep --verify`)**: Deterministically require exact `video_id`, exact `[MM:SS]`/`[H:MM:SS]` ↔ `?t=<S>` parity, `0 <= S < duration_seconds`, strictly monotonic chapters, `>= 3` jump links, and zero placeholders (`TBD`, `<VID>`, `<S>`, `VIDEO_ID`); across all modes, reject raw HTML/entities, HN score/comment leaks, creator metric leaks, AI clichés, chat CTAs, and ungrounded URLs.
- **Pre-transcript funnel discipline**: Keep `PODCAST_PER_CHANNEL_CAP = 5` with zero global episode cap; never fetch transcripts before Stage-2 filtering completes.

## 4. Public Repo Hygiene & Pre-Push Verification Gate

- **Starter roster marker sync**: Keep `config/starter-sources.json` and all 5 READMEs (`README.md`, `README.zh-CN.md`, `README.zh-TW.md`, `README.ja.md`, `README.fr.md`) synchronized via `<!-- ROSTER:X:START/END -->`, `<!-- ROSTER:YT:START/END -->`, and `<!-- ROSTER:BLOG:START/END -->` (`python -m builder_brief.maintainer sync-roster`). Ensure bundled assets under `config/`, `prompts/`, and `samples/` stay included in `setup.py` / `MANIFEST.in`.
- **Never commit** `.env`, local caches/logs, real tokens, broken relative Markdown links, or absolute personal home directory paths.
- **Run all offline checks before every push**:
  1. `PYTHONPATH=src python3 -m unittest discover -s tests -v` (100% offline, all tests passing)
  2. `python3 scripts/check_repo_hygiene.py`
  3. `python3 -m compileall -q src scripts tests examples`
  4. `ruff check .`
