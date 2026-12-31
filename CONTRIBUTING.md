# Contributing to Awesome Builder Brief

Thank you for helping improve Awesome Builder Brief! Before opening a pull request, please review our engineering invariants in [`AGENTS.md`](./AGENTS.md) and follow the workflow below.

## Development Setup

```bash
git clone https://github.com/hishirley421/awesome-builder-brief.git
cd awesome-builder-brief
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt ruff setuptools
.venv/bin/pip install --no-deps -e .
```

Always keep `PYTHONUTF8=1` on Windows and avoid installing dependencies into system Python.

## Module Map

- **CLI & Maintainer Entrypoints**
  - [`src/builder_brief/cli.py`](src/builder_brief/cli.py) — 6-command user CLI (`morning`, `deep`, `source`, `config`, `doctor`, `update`) and bare `brief` landing screen
  - [`src/builder_brief/updater.py`](src/builder_brief/updater.py) — safe `git pull --ff-only` self-update, conditional `.venv` reinstall, and 24h-cached GitHub Release check
  - [`src/builder_brief/maintainer.py`](src/builder_brief/maintainer.py) — maintainer-only CLI (`python -m builder_brief.maintainer feed-build` and `sync-roster`)
  - [`src/builder_brief/terminal_ui.py`](src/builder_brief/terminal_ui.py) — pure-stdlib TrueColor/256-color gradient wordmark, Wall Breaker mascot, boxed panels, and `stderr` progress bar
- **Config, State & Security Utilities**
  - [`src/builder_brief/config.py`](src/builder_brief/config.py) — schema-validated `config.json`, `.env` loader, starter sources, prompt/sample resolution, retention pruning
  - [`src/builder_brief/io_utils.py`](src/builder_brief/io_utils.py) — `atomic_json_write` / `atomic_json_update`, SSRF-safe `fetch_public_article_text` / `fetch_public_xml`, secret redaction
- **Ingestion, Scoring & Central Feeds**
  - [`src/builder_brief/x_providers.py`](src/builder_brief/x_providers.py), [`x_fetcher.py`](src/builder_brief/x_fetcher.py), [`x_content.py`](src/builder_brief/x_content.py), [`x_scoring.py`](src/builder_brief/x_scoring.py), [`x_state.py`](src/builder_brief/x_state.py) — X List providers (`socialdata` / `x_api_v2`), 4-stage discussion funnel, hydration, dedup state
  - [`src/builder_brief/podcast_funnel.py`](src/builder_brief/podcast_funnel.py), [`podcast_rss.py`](src/builder_brief/podcast_rss.py), [`podcast_store.py`](src/builder_brief/podcast_store.py), [`youtube_transcript.py`](src/builder_brief/youtube_transcript.py) — YouTube RSS radar, 3-stage funnel, transcript quality/language gates
  - [`src/builder_brief/blog_fetcher.py`](src/builder_brief/blog_fetcher.py) — RSS/Atom parser, CMS burst guard, Substack dedup, lab PR filter, paywall detection
  - [`src/builder_brief/gh_hn_fetcher.py`](src/builder_brief/gh_hn_fetcher.py) — GitHub Trending newcomer split + HN Algolia/Firebase fetcher
  - [`src/builder_brief/feed_client.py`](src/builder_brief/feed_client.py), [`feed_builder.py`](src/builder_brief/feed_builder.py), [`roster_sync.py`](src/builder_brief/roster_sync.py) — `prepare-*` payload builders, rolling central feed builder, README marker sync
- **Verification, Headless Drafting & External Hooks**
  - [`src/builder_brief/verify_digest.py`](src/builder_brief/verify_digest.py) — Layer-3 deterministic verifier (`verify_deep_nav_markdown`, `verify_digest_markdown`, `sanitize_draft_markdown`)
  - [`src/builder_brief/drafter.py`](src/builder_brief/drafter.py) — headless `AGENT_CMD` subprocess and pure-`requests` REST drafter + `delivery.command` runner
  - [`examples/hooks/`](examples/hooks/send_telegram.py) — zero-dependency delivery hooks (`send_telegram.py`, `send_email.py`, `send_feishu.py`, `send_webhook.py`)
  - [`prompts/`](prompts/morning-brief.md), [`samples/`](samples/sample-morning-brief.md), [`config/`](config/starter-sources.json)

## Core Engineering Rules

- **Python >= 3.9 compatibility**: Start every Python file with `from __future__ import annotations`; never use Python 3.10+ runtime syntax (no parenthesized `with (...)`, no `X | Y` inside `isinstance`).
- **Zero LLM SDK imports**: Never import `openai`, `anthropic`, `google.genai`, `google.generativeai`, or `litellm` in `src/`, `scripts/`, or `examples/`.
- **Pure standard Markdown IR**: Prompts, samples, and core digests emit pure standard Markdown (no HTML tags/entities); channel formatting belongs only in `examples/hooks/`.
- **Read-only `--prepare`, post-delivery `--record`**: Never mutate dedup state before delivery succeeds.

## Offline Verification Gates (Required Before Every Push)

Run all four offline checks and verify zero failures or warnings:

```bash
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -v
.venv/bin/python scripts/check_repo_hygiene.py
.venv/bin/python -m compileall -q src scripts tests examples
ruff check .
```

## Maintainer Commands

- **Rebuild central orphan-branch feeds locally:**
  ```bash
  .venv/bin/python -m builder_brief.maintainer feed-build --out-dir _feeds_out --prev-feeds-dir _prev_feeds --allow-partial-x --summary-out _feed_build_summary.json
  ```
- **Sync README starter rosters from `config/starter-sources.json` (and optional X List API / `--members-json`):**
  ```bash
  .venv/bin/python -m builder_brief.maintainer sync-roster
  ```
