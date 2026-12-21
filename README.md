# Awesome Builder Brief

[中文文档 (README.zh-CN.md)](./README.zh-CN.md)

**Zero-key Day-1 / BYOK-ready AI builder intelligence engine** — turning noisy X timelines and long technical podcasts into verified, de-AI-fied **pure standard Markdown** digests.

Install in 60 seconds with zero API keys via rolling central feeds, then swap in your own X List, YouTube channels, language (`en` / `zh` / `bilingual`), schedule, and delivery destination whenever you want.

---

## Before vs. After: Why Another Builder Digest?

| Dimension | Typical Social / Podcast Digest | Awesome Builder Brief |
| :--- | :--- | :--- |
| **X Signal Funnel** | Chronological dump with unexpanded `t.co` links, truncated 280-char posts, zero replies, and missing X Articles | 4-stage HN-style funnel (`likes + 12*replies + 3*retweets + 8*quotes + 180*article`), hydrated Note Tweets, complete X Articles (`<=30k` chars), stitched self-threads, ad-filtered top replies, and SSRF-safe blog excerpts |
| **Podcast Discovery** | Blindly fetches transcripts or summarizes the single newest upload from a tiny fixed show list; often prints raw view counts | Silent daily RSS velocity + 1-unit metadata scoring (`PODCAST_PER_CHANNEL_CAP=5`, zero global cap) *before* fetching transcripts; zero creator analytics shown to readers |
| **Long-Form Verification** | Summarizes clickbait descriptions or hallucinates ungrounded timestamps | **Two-Step Workflow + 3-Layer Verification Gate**: Step 1 grounded shortlist (`<=5` sentences, `3–5` standard / `6–8+` deep-dive bullets) → Step 2 on-demand chapter-timestamped Deep-Nav guarded by `>=90%` coverage, `>=60%` Latin-ratio, proper-noun audit, and deterministic `brief verify-yt` |
| **Output & Delivery** | Forces Slack/Telegram/Feishu SDK bloat or raw JSON on headless cron | Emits **pure standard Markdown** to `stdout` / local archive; zero baked-in chat adapters; optional zero-SDK headless `brief auto` via `AGENT_CMD` or pure-`requests` REST + `delivery.command` hook |

---

## 60-Second Zero-Key Quick Start

Clone the repository (into your agent's skill directory such as `~/.claude/skills/awesome-builder-brief` or any workspace) and bootstrap an isolated `.venv` (avoiding system Python PEP 668 errors):

```bash
git clone https://github.com/shirleyisdoingrightthings/awesome-builder-brief.git
cd awesome-builder-brief
python3 -m venv .venv
.venv/bin/pip install -e .
```

*(On Windows PowerShell, run `.venv\Scripts\pip install -e .` and `.venv\Scripts\brief ...`.)*

Preview the offline sample outputs immediately with zero network or API keys:

```bash
.venv/bin/brief demo x
.venv/bin/brief demo podcast-week
.venv/bin/brief demo yt
.venv/bin/brief doctor --online
```

Then ask your coding agent (Claude Code, Codex, Cursor, OpenClaw, or Antigravity) to follow `SKILL.md`, or prepare live central-feed payloads directly:

```bash
.venv/bin/brief prepare-x --out /tmp/x_payload.json
.venv/bin/brief prepare-podcast-week --out /tmp/podcast_payload.json
```

**Zero forced delivery adapters:** `Awesome Builder Brief` emits clean standard Markdown only. Keep digests in-chat (`in_chat`), save them locally (`local_file`), route via OpenClaw (`openclaw`), configure an MCP workflow (`mcp_guided`), or pipe into any webhook/script you own (`custom_command` / `delivery.command`).

---

## Starter Sources (Inspiration Only — You Own Your Sources)

These curated starter sources let you test real technical briefings on Day 1 without hunting for handles. You own your feed: override the X List ID, disable or add YouTube channels, extend `guest_watchlist`, or swap the domain completely.

### Starter X List

<!-- ROSTER:X:START -->
Starter X List: [https://x.com/i/lists/2122626655709729074](https://x.com/i/lists/2122626655709729074) (80 builders)

[Tibo](https://x.com/thsottiaux) · [SemiAnalysis](https://x.com/SemiAnalysis_) · [Artificial Analysis](https://x.com/ArtificialAnlys) · [Unsloth AI](https://x.com/UnslothAI) · [METR](https://x.com/METR_Evals) · [Woosuk Kwon](https://x.com/woosuk_k) · [Noam Shazeer](https://x.com/NoamShazeer) · [Zach Lloyd](https://x.com/zachlloydtweets) · [Alex Albert](https://x.com/alexalbert__) · [Aman Sanger](https://x.com/amanrsanger) · [Hyung Won Chung](https://x.com/hwchung27) · [Jason Wei](https://x.com/_jasonwei) · [Emil Kowalski](https://x.com/emilkowalski) · [Philipp Schmid](https://x.com/_philschmid) · [Geoffrey Hinton](https://x.com/geoffreyhinton) · [Sergey Levine](https://x.com/svlevine) · [cat](https://x.com/_catwu) · [Sholto Douglas](https://x.com/_sholtodouglas) · [Lianmin Zheng](https://x.com/lm_zheng) · [Jeff Dean](https://x.com/JeffDean) · [DAIR.AI](https://x.com/dair_ai) · [Dario Amodei](https://x.com/DarioAmodei) · [Noam Brown](https://x.com/polynoamial) · [Mihail Eric](https://x.com/mihail_eric) · [Aravind Srinivas](https://x.com/AravSrinivas) · [Amanda Askell](https://x.com/AmandaAskell) · [Junyang Lin](https://x.com/JustinLin610) · [Oriol Vinyals](https://x.com/OriolVinyalsML) · [Craig Weiss](https://x.com/craigweiss) · [Georgi Gerganov](https://x.com/ggerganov) · [Brett Adcock](https://x.com/adcock_brett) · [Nathan Lambert](https://x.com/natolambert) · [hardmaru](https://x.com/hardmaru) · [lauren](https://x.com/poteto) · [Michael Truell](https://x.com/mntruell) · [Harrison Chase](https://x.com/hwchase17) · [Chelsea Finn](https://x.com/chelseabfinn) · [Trenton Bricken](https://x.com/TrentonBricken) · [Ilya Sutskever](https://x.com/ilyasut) · [Demis Hassabis](https://x.com/demishassabis) · [Rowan Cheung](https://x.com/rowancheung) · [Stratechery](https://x.com/stratechery) · [Jim Fan](https://x.com/DrJimFan) · [Sebastian Raschka](https://x.com/rasbt) · [Hamel Husain](https://x.com/HamelHusain) · [Alexandr Wang](https://x.com/alexandr_wang) · [Tri Dao](https://x.com/tri_dao) · [Jerry Liu](https://x.com/jerryjliu0) · [Thariq](https://x.com/trq212) · [Matt Pocock (will be back 1st Jan)](https://x.com/mattpocockuk) · [Logan Kilpatrick](https://x.com/OfficialLoganK) · [Josh Woodward](https://x.com/joshwoodward) · [clem 🤗](https://x.com/ClementDelangue) · [Mira Murati](https://x.com/miramurati) · [Amjad Masad](https://x.com/amasad) · [Boris Cherny](https://x.com/bcherny) · [Fei-Fei Li](https://x.com/drfeifei) · [Lilian Weng](https://x.com/lilianweng) · [Anton Osika](https://x.com/antonosika) · [Julian Lehr](https://x.com/julianlehr) · [Soumith Chintala](https://x.com/soumithchintala) · [François Chollet](https://x.com/fchollet) · [Yann LeCun](https://x.com/ylecun) · [Ethan Mollick](https://x.com/emollick) · [Addy Osmani](https://x.com/addyosmani) · [Eugene Yan](https://x.com/eugeneyan) · [Andrej Karpathy](https://x.com/karpathy) · [swyx](https://x.com/swyx) · [Gergely Orosz](https://x.com/GergelyOrosz) · [Felix Rieseberg](https://x.com/felixrieseberg) · [Peter Steinberger](https://x.com/steipete) · [Ryo Lu](https://x.com/ryolu_) · [jason](https://x.com/jxnlco) · [Nan Yu](https://x.com/thenanyu) · [Guillermo Rauch](https://x.com/rauchg) · [Armin Ronacher ⇌](https://x.com/mitsuhiko) · [Mitchell Hashimoto](https://x.com/mitchellh) · [Aaron Levie](https://x.com/levie) · [Simon Willison](https://x.com/simonw) · [Sam Altman](https://x.com/sama)
<!-- ROSTER:X:END -->

### Starter YouTube Channels (16 Curated Channels)

<!-- ROSTER:YT:START -->
| # | Channel | Handle | Category | Filter Rule |
| :--- | :--- | :--- | :--- | :--- |
| 1 | [Dwarkesh Patel](https://www.youtube.com/@dwarkeshpatel) | `@dwarkeshpatel` | `podcast` | Drop `<15 min` clips/Shorts |
| 2 | [Latent Space](https://www.youtube.com/@latentspacepod) | `@latentspacepod` | `podcast` | Drop `<15 min` clips/Shorts |
| 3 | [Cognitive Revolution](https://www.youtube.com/@CognitiveRevolutionPodcast) | `@CognitiveRevolutionPodcast` | `podcast` | Drop `<15 min` clips/Shorts |
| 4 | [No Priors](https://www.youtube.com/@NoPriorsPodcast) | `@NoPriorsPodcast` | `podcast` | Drop `<15 min` clips/Shorts |
| 5 | [Y Combinator](https://www.youtube.com/@ycombinator) | `@ycombinator` | `podcast` | Drop `<15 min` clips/Shorts; light AI/builder relevance filter |
| 6 | [AI Engineer](https://www.youtube.com/@aiDotEngineer) | `@aiDotEngineer` | `talk` | Exempt from 15-min floor (drop `<3 min` Shorts) |
| 7 | [Welch Labs](https://www.youtube.com/@WelchLabs) | `@WelchLabs` | `talk` | Exempt from 15-min floor (drop `<3 min` Shorts) |
| 8 | [Andrej Karpathy](https://www.youtube.com/@AndrejKarpathy) | `@AndrejKarpathy` | `talk` | Exempt from 15-min floor (drop `<3 min` Shorts) |
| 9 | [The Pragmatic Engineer](https://www.youtube.com/@pragmaticengineer) | `@pragmaticengineer` | `podcast` | Drop `<15 min` clips/Shorts |
| 10 | [SemiAnalysis](https://www.youtube.com/@SemiAnalysis) | `@SemiAnalysis` | `podcast` | Drop `<15 min` clips/Shorts |
| 11 | [Lenny's Podcast](https://www.youtube.com/@LennysPodcast) | `@LennysPodcast` | `mixed` | Drop `<15 min`; AI/builder topic or guest filter required |
| 12 | [Sequoia Capital](https://www.youtube.com/@SequoiaCapital) | `@SequoiaCapital` | `mixed` | Drop `<15 min`; AI/training-data/builder filter required |
| 13 | [a16z](https://www.youtube.com/@a16z) | `@a16z` | `mixed` | Drop `<15 min`; strict AI-only filter (drop crypto/macro/general VC) |
| 14 | [Lex Fridman](https://www.youtube.com/@lexfridman) | `@lexfridman` | `mixed` | Drop `<15 min`; strict AI/builder filter (drop politics/MMA/history) |
| 15 | [Ryan Peterman](https://www.youtube.com/@RyanLPeterman) | `@RyanLPeterman` | `mixed` | Drop `<15 min`; AI/engineering architecture filter (drop pure career/comp/interview-prep) |
| 16 | [LangChain](https://www.youtube.com/@LangChain) | `@LangChain` | `vendor_filtered` | Drop `<10 min` & promos/tutorials; keep Interrupt & architecture interviews |
<!-- ROSTER:YT:END -->

> Send your agent your own X List or YouTube channels to turn this into your personal Robotics / Quant / Systems / Indie Hacking brief.

---

## Two-Step Podcast Workflow & 3-Layer Verification

1. **Step 1 — Weekly Curated Shortlist (`brief prepare-podcast-week`)**:
   - Filters candidates through a 3-stage pre-transcript funnel (duration floors, `mixed` / `vendor_filtered` topic gates, relative breakout + engagement density + guest watchlist scoring, and `PODCAST_PER_CHANNEL_CAP = 5` with **no global episode cap**).
   - Fetches free transcripts locally only for Stage-2 survivors and strips every creator analytics field (`views`, `likes`, `comments`, `score`, `channel_baseline`, `true_velocity`) before drafting.
   - Emits a clean overview table and scannable episode cards (`<= 5` grounded summary sentences + `3–5` bullets for `< 60 min` or `6–8+` bullets for `>= 60 min` deep dives).
2. **Step 2 — On-Demand Verified Deep-Nav (`brief fetch-yt` + `brief verify-yt`)**:
   - Pick any numbered item from Step 1 (reusing the local transcript cache with zero extra network call) or paste **any** YouTube URL.
   - Generates a structured editorial guide (**Direct Linked Title → Guest & Context → Core Takeaways → Chapter-by-Chapter `[MM:SS](https://youtu.be/<VID>?t=<S>)` Breakdown**) guarded by three verification layers:
     - **Layer 1 (Deterministic Input Integrity):** `>= 90%` transcript duration coverage and `>= 60%` Latin-character ratio check for English tracks (`youtube-transcript-api` first, optional `youtube-transcript.io` fallback).
     - **Layer 2 (Editorial Self-Audit):** Strict transcript grounding, ASR proper-noun verification against title/description, host-vs-guest attribution, and an AI-cliché blacklist in [prompts/podcast-deep-nav.md](./prompts/podcast-deep-nav.md).
     - **Layer 3 (`brief verify-yt`):** Zero-token Python check verifying exact `video_id`, exact `[MM:SS]` ↔ `?t=<S>` match, `0 <= S < duration_seconds`, strictly monotonic chapter order, `>= 3` valid jump links, and zero placeholder URLs.

Want full verbatim transcripts or illustrated publication workflows? Check out the companion repository: [`youtube-transcript-scraper-and-summary`](https://github.com/shirleyisdoingrightthings/youtube-transcript-scraper-and-summary).

---

## Zero-Key vs. BYOK & Headless Cron

| Mode | Required Keys | Data Source | Best For |
| :--- | :--- | :--- | :--- |
| **Zero-Key Day-1 (`central_feed`)** | None (`$0`) | Maintainer-hosted rolling orphan `feeds` branch (`feed-x.json`, `feed-x-weekly.json`, `feed-podcasts-pool.json`) + local free YouTube transcripts | Instant onboarding, starter X List + customizable subset of the 16 starter YouTube channels |
| **Private BYOK (`byok` / `--live`)** | `SOCIALDATA_API_KEY` (~`$3–4/mo`) or `X_BEARER_TOKEN` (Official X API v2) for custom X List / live X (optional `X_API_PROVIDER`; legacy `TWITTERAPI_IO_KEY` discontinued Dec 2026, kept only for custom compatible mirrors), optional `YOUTUBE_DATA_API_KEY` (1-unit batch enrichment; falls back to polite watch HTML), optional `YOUTUBE_TRANSCRIPT_API_KEY` | Direct SocialData / Official X API v2 (or legacy mirror), local YouTube RSS + SQLite (`podcast_radar.db`) | Custom X Lists, custom YouTube channels, full private control |

### Optional Headless Automation (`brief draft` & `brief auto`)

When running on `crontab`, `launchd`, or CI without an interactive agent session, `brief auto` drafts real Markdown (zero LLM SDK imports; uses only `subprocess` or `requests`) and dispatches via local archiving or your shell hook:

- **Backend A (`AGENT_CMD`):** Pipe the prompt to any local CLI agent (e.g. `AGENT_CMD="claude -p"` or `AGENT_CMD="my-agent --prompt {prompt}"`).
- **Backend B (Pure-`requests` REST):** Set `LLM_API_KEY` plus optional `LLM_PROVIDER` (`openai` | `gemini` | `anthropic`), `LLM_BASE_URL`, and `LLM_MODEL`.
- **Delivery Hook (`delivery.command`):** In `~/.awesome-builder-brief/config.json`, set `delivery.mode = "local_file"` and/or `delivery.command` (receives drafted Markdown on `stdin`, plus `BRIEF_KIND`, `BRIEF_TARGET_ID`, and optional `BRIEF_FILE`). For `x`, `brief auto` commits deduplication state (`record-x`) only after the delivery hook succeeds.

See [./.env.example](./.env.example) and [./config/config-schema.json](./config/config-schema.json) for all keys and schema fields.

---

## Thin `brief` CLI Reference

| Command | Purpose |
| :--- | :--- |
| `brief prepare-x [--live] [--window daily\|weekly] [--out FILE]` | Fetch X context (central feed or BYOK, strictly read-only on sent state) + resolve prompts |
| `brief record-x <draft.md> [--archive]` | Post-draft commit: record published URLs (7d) & topic headings (5d), optionally archive Markdown |
| `brief poll-podcasts` | Lightweight local RSS sampler (`0` API key, `0` LLM tokens) updating `podcast_radar.db` |
| `brief prepare-podcast-week [--live] [--days 7\|14] [--out FILE]` | Score Stage-2 candidates, cache Stage-3 transcripts, strip creator analytics, and emit JSON payload |
| `brief fetch-yt <youtube_url> [--prefer-free\|--prefer-paid] [--out FILE]` | Fetch verified single-video transcript, official chapters, and timestamped buckets |
| `brief verify-yt <draft.md> --meta <fetch.json>` | Deterministic Layer-3 validator for Deep-Nav jump links, bounds, and monotonic order |
| `brief draft --kind <x\|podcast-week\|yt> --input <json> [--out FILE]` | Headless zero-SDK drafter via `AGENT_CMD` or pure-`requests` REST |
| `brief auto <x\|podcast-week\|yt> [--url URL] [--live]` | End-to-end headless cron runner (`prepare` → `draft` → `verify-yt`/`record-x` → `delivery.command`) |
| `brief resolve-channel <@handle ...>` | Resolve YouTube `@handle`s or channel URLs to `UC...` channel IDs |
| `brief sync-roster [--list-id ID] [--members-json FILE]` | Sync clickable X List and YouTube starter rosters inside README marker blocks |
| `brief feed-build --out-dir DIR [--prev-feeds-dir DIR] [--state-in FILE] [--allow-partial-x] [--summary-out FILE]` | Maintainer GitHub Actions builder for rolling central feed JSON snapshots (decouples X failures from YouTube when `--allow-partial-x` is set) |
| `brief demo [x\|podcast-week\|yt]` | Print bundled offline sample Markdown briefs (`0` network, `0` keys) |
| `brief doctor [--online]` | Inspect Python version, config validity, timezone, optional keys, and feed reachability |

---

## Prompts, Samples & Project Files

- **Editorial Prompts (user-overridable in `~/.awesome-builder-brief/prompts/`):**
  [x-digest.md](./prompts/x-digest.md) · [podcast-weekly.md](./prompts/podcast-weekly.md) · [podcast-deep-nav.md](./prompts/podcast-deep-nav.md) · [translate.md](./prompts/translate.md)
- **Offline Samples:**
  [sample-x-digest.md](./samples/sample-x-digest.md) · [sample-podcast-weekly.md](./samples/sample-podcast-weekly.md) · [sample-podcast-deep-nav.md](./samples/sample-podcast-deep-nav.md)
- **Config & Agent Specs:**
  [starter-sources.json](./config/starter-sources.json) · [config-schema.json](./config/config-schema.json) · [.env.example](./.env.example) · [CLAUDE.md](./CLAUDE.md) · [AGENTS.md](./AGENTS.md) · [LICENSE](./LICENSE)
