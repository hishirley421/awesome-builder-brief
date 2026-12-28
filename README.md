# Awesome Builder Brief

[![CI](https://github.com/hishirley421/awesome-builder-brief/actions/workflows/ci.yml/badge.svg)](https://github.com/hishirley421/awesome-builder-brief/actions/workflows/ci.yml)
[![Central Feeds](https://github.com/hishirley421/awesome-builder-brief/actions/workflows/generate-feeds.yml/badge.svg)](https://github.com/hishirley421/awesome-builder-brief/actions/workflows/generate-feeds.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB.svg)](https://www.python.org/)

**English** | [简体中文](./README.zh-CN.md)

**An executable AI Agent Skill & zero-key CLI** *(not a static link list)* — follow frontier AI builders, not influencers. Turn noisy X timelines, multi-hour technical podcasts, 14 engineering blogs, and GitHub Trending + Hacker News into verified, de-AI-fied Markdown briefs.

| Mode | What You Get | Depth & Verification |
| :--- | :--- | :--- |
| **1&nbsp;·&nbsp;X&nbsp;Deep&nbsp;Debates** | High-signal discussions from 80 builders (daily/weekly) | Full long posts, X Articles, author threads, linked blogs & top replies |
| **2&nbsp;·&nbsp;Podcast&nbsp;Radar** | Weekly curated shortlist + on-demand episode deep-nav | Zero creator vanity metrics; 3-layer verified `[MM:SS]` jump links |
| **3&nbsp;·&nbsp;Builder&nbsp;Blogs** | Weekly shortlist across 14 lab & independent RSS feeds | Dual-layer lab PR filter, paywall-honest, optional [`/socratic-tutor`](https://github.com/janestreet/agent_skills/tree/main/socratic-tutor) |
| **4&nbsp;·&nbsp;GitHub&nbsp;&amp;&nbsp;HN** | Daily/weekly rising GitHub repos + Hacker News Top 8 | 30-day newcomer dedup, README excerpts & attributed HN viewpoints |

> **Zero-key Day 1 (`$0`) · Fully customizable (`BYOK`)** — Starts free on rolling central feeds (`en` / `zh` / `bilingual`). Swap in your own X List, YouTube channels, RSS blogs, prompts, or push target (in-chat, Obsidian, Telegram, Email, Feishu, Slack, Discord) anytime.

---

## Full Output Previews

Real generated outputs (click any cover to open the full-resolution sheet):

<table>
<tr>
  <td align="center" width="33%" valign="top">
    <a href="https://github.com/hishirley421/awesome-builder-brief/releases/download/assets-v1/sample-x-digest.webp"><img src="https://github.com/hishirley421/awesome-builder-brief/releases/download/assets-v1/sample-x-digest-thumb.webp" alt="X Deep Debates" width="260"></a>
    <br><sub><b>X Deep Debates</b> · Mode 1</sub>
    <br><sub>Threads, articles &amp; top replies</sub>
  </td>
  <td align="center" width="33%" valign="top">
    <a href="https://github.com/hishirley421/awesome-builder-brief/releases/download/assets-v1/sample-podcast-weekly.webp"><img src="https://github.com/hishirley421/awesome-builder-brief/releases/download/assets-v1/sample-podcast-weekly-thumb.webp" alt="Weekly Podcast Shortlist" width="260"></a>
    <br><sub><b>Podcast Shortlist</b> · Mode 2 Step 1</sub>
    <br><sub>Weekly curated episode shortlist</sub>
  </td>
  <td align="center" width="33%" valign="top">
    <a href="https://github.com/hishirley421/awesome-builder-brief/releases/download/assets-v1/sample-podcast-deep-nav.webp"><img src="https://github.com/hishirley421/awesome-builder-brief/releases/download/assets-v1/sample-podcast-deep-nav-thumb.webp" alt="Verified Episode Deep-Nav" width="260"></a>
    <br><sub><b>Episode Deep-Nav</b> · Mode 2 Step 2</sub>
    <br><sub>Timestamp-verified chapter links</sub>
  </td>
</tr>
<tr>
  <td align="center" width="33%" valign="top">
    <a href="https://github.com/hishirley421/awesome-builder-brief/releases/download/assets-v1/sample-blog-weekly.webp"><img src="https://github.com/hishirley421/awesome-builder-brief/releases/download/assets-v1/sample-blog-weekly-thumb.webp" alt="Weekly Blog Shortlist" width="260"></a>
    <br><sub><b>Blog Shortlist</b> · Mode 3 Step 1</sub>
    <br><sub>14 lab &amp; builder RSS feeds</sub>
  </td>
  <td align="center" width="33%" valign="top">
    <a href="https://github.com/hishirley421/awesome-builder-brief/releases/download/assets-v1/sample-blog-deep-dive.webp"><img src="https://github.com/hishirley421/awesome-builder-brief/releases/download/assets-v1/sample-blog-deep-dive-thumb.webp" alt="Blog Technical Deep-Dive" width="260"></a>
    <br><sub><b>Blog Deep-Dive</b> · Mode 3 Step 2</sub>
    <br><sub>Full-text essay breakdown</sub>
  </td>
  <td align="center" width="33%" valign="top">
    <a href="https://github.com/hishirley421/awesome-builder-brief/releases/download/assets-v1/sample-gh-hn.webp"><img src="https://github.com/hishirley421/awesome-builder-brief/releases/download/assets-v1/sample-gh-hn-thumb.webp" alt="GitHub Trending and Hacker News" width="260"></a>
    <br><sub><b>GitHub &amp; HN</b> · Mode 4</sub>
    <br><sub>Trending repos &amp; HN Top 8</sub>
  </td>
</tr>
</table>

- **Raw Markdown samples**: [Morning Brief](./samples/sample-morning-brief.md) · [X Deep Debates](./samples/sample-x-digest.md) · [Weekly Podcast Shortlist](./samples/sample-podcast-weekly.md) · [Verified Episode Deep-Nav](./samples/sample-podcast-deep-nav.md) · [Weekly Blog Shortlist](./samples/sample-blog-weekly.md) · [Blog Technical Deep-Dive](./samples/sample-blog-deep-dive.md) · [GitHub & Hacker News](./samples/sample-gh-hn.md)
- **Composable skill add-ons & credits**:
  - **Shareable paper cards**: Visual preview sheets above are inspired by Tw93's [`kami`](https://github.com/tw93/kami) skill — install [`kami`](https://github.com/tw93/kami) alongside this skill to turn any Markdown brief into shareable paper cards.
  - **Interactive mastery**: Install Jane Street's [`socratic-tutor`](https://github.com/janestreet/agent_skills/tree/main/socratic-tutor) skill to run `/socratic-tutor` right after a Blog Deep-Dive for diagnostic placement, a level 0–5 skill map, and Socratic Q&A.
  - **CLI pixel mascot**: The CLI **Wall Breaker（破墙者）** pixel mascot and velocity-coupled progress cadence are inspired by `总钻风 / custsly` on [RunCat RunnerGallery](https://runcat-dev.github.io/RunnerGallery/) (Apache-2.0).
- **Need verbatim transcripts or illustrated long-form articles?** See [`youtube-transcript-scraper-and-summary`](https://github.com/hishirley421/youtube-transcript-scraper-and-summary).

---

## Quick Start (60 Seconds, Zero API Keys)

### Option A — Install as an AI Agent Skill (Recommended)

Works with **Claude Code, Codex, Cursor, Antigravity, and OpenClaw**:

```bash
npx skills add hishirley421/awesome-builder-brief
```

Then just tell your agent:

```text
Set up Awesome Builder Brief and run my first digest.
```

*(Prefer not to use `npx`? Paste this directly into your agent: `Install https://github.com/hishirley421/awesome-builder-brief as a skill, follow SKILL.md, and run my first digest.` — `SKILL.md` bootstraps its isolated `.venv` automatically.)*

### Talk to Your Agent

Change anything in plain language after setup — no config files to hand-edit:

- *"Switch to Chinese"* / *"Use bilingual mode"*
- *"Add `https://example.com/feed.xml` to my blogs"* or *"Swap in my own X List"*
- *"Deep-dive `#2`"* (or paste **any** YouTube or engineering blog URL)
- *"Push daily at 09:00 to Telegram / Email / Feishu / Slack / Obsidian"* — turnkey zero-dependency hooks in [`docs/DELIVERY_RECIPES.md`](./docs/DELIVERY_RECIPES.md)

### Option B — Local CLI (3 commands, 0 API keys)

<p align="center">
  <img src="https://github.com/hishirley421/awesome-builder-brief/releases/download/assets-v1/cli-terminal-preview.webp" alt="Awesome Builder Brief CLI Terminal UI with Wall Breaker mascot" width="760">
</p>

```bash
git clone https://github.com/hishirley421/awesome-builder-brief.git
cd awesome-builder-brief && python3 -m venv .venv && .venv/bin/pip install -e .
.venv/bin/brief && .venv/bin/brief morning --demo && .venv/bin/brief doctor --online
```

| Command | Purpose |
| :--- | :--- |
| `brief morning [scope]` | Run, `--prepare`, `--record`, or `--demo` the unified Morning Brief (or `x` / `gh-hn` / `blog` / `podcast`) |
| `brief deep [<url_or_id>]` | Auto-detect YouTube vs. engineering blog URL for deep-dive (`--prepare`, `--verify`, `--demo`) |
| `brief source <action>` | `add`, `mute` (`--unmute`), `resolve` `@handle`, or `poll` custom YouTube channels & RSS/Atom blogs |
| `brief config <show\|set>` | Print boxed config panel (or `--json`), or atomically update a schema-validated setting |
| `brief doctor [--online]` | Check Python version, config, timezone, optional keys, and live feed/YouTube caption connectivity |

> **Zero-Key vs. Your Own Niche (BYOK)**: Starter sources (X, YouTube, Blog RSS, and GitHub & HN) run free (`$0`) via the rolling central `feeds` branch, and both Blog RSS and GitHub & HN also fetch live locally with zero API keys. To track your own X List live, add `SOCIALDATA_API_KEY` (~`$3–4/mo`) or `X_BEARER_TOKEN` in `~/.awesome-builder-brief/.env` (optional `YOUTUBE_DATA_API_KEY` for custom YouTube channels).

---

## Why Awesome Builder Brief?

- **Zero-key Day 1 (`$0`), full BYOK anytime** — Start immediately on rolling central feeds (`en` / `zh` / `bilingual`), and swap in your own X List, YouTube channels, or RSS/Atom blogs whenever your focus shifts.
- **Real context, not shallow link lists** — Captures full X Articles, author threads, linked blogs, and top replies; turns multi-hour podcasts into a weekly shortlist plus 3-layer timestamp-verified `[MM:SS]` chapter jump guides; filters lab PR noise and never fabricates behind paywalls.
- **Deterministic guardrails, not prompt-only hopes** — Every digest passes deterministic URL whitelisting, anti-cliché/anti-vanity checks, and automatic non-breaking Markdown table formatting before delivery or dedup commit, backed by 100+ offline unit tests.
- **Works in chat OR headless automation** — Run conversationally inside Claude Code, Codex, Cursor, Antigravity, or OpenClaw, or schedule headless `brief morning` with your own LLM (`AGENT_CMD` or zero-SDK REST) and turnkey hooks for Telegram, Email, Feishu, Slack, Discord, and Obsidian.

---

## How It Works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/architecture-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="./docs/assets/architecture-light.svg">
  <img alt="Awesome Builder Brief System Architecture" src="./docs/assets/architecture-light.svg" width="100%">
</picture>

---

## Starter Sources (Inspiration Only — Make Them Yours)

> Send your agent your own X List, YouTube channels, or RSS/Atom blogs to turn this into your personal brief.

### Starter X List — 80 Builders

Curated frontier researchers, open-source maintainers, and AI product engineers tracked daily and weekly for technical debates.

<!-- ROSTER:X:START -->
Starter X List: [https://x.com/i/lists/2122626655709729074](https://x.com/i/lists/2122626655709729074) (80 builders)

[Tibo](https://x.com/thsottiaux) · [SemiAnalysis](https://x.com/SemiAnalysis_) · [Artificial Analysis](https://x.com/ArtificialAnlys) · [Unsloth AI](https://x.com/UnslothAI) · [METR](https://x.com/METR_Evals) · [Woosuk Kwon](https://x.com/woosuk_k) · [Noam Shazeer](https://x.com/NoamShazeer) · [Zach Lloyd](https://x.com/zachlloydtweets) · [Alex Albert](https://x.com/alexalbert__) · [Aman Sanger](https://x.com/amanrsanger) · [Hyung Won Chung](https://x.com/hwchung27) · [Jason Wei](https://x.com/_jasonwei) · [Emil Kowalski](https://x.com/emilkowalski) · [Philipp Schmid](https://x.com/_philschmid) · [Geoffrey Hinton](https://x.com/geoffreyhinton) · [Sergey Levine](https://x.com/svlevine) · [cat](https://x.com/_catwu) · [Sholto Douglas](https://x.com/_sholtodouglas) · [Lianmin Zheng](https://x.com/lm_zheng) · [Jeff Dean](https://x.com/JeffDean) · [DAIR.AI](https://x.com/dair_ai) · [Dario Amodei](https://x.com/DarioAmodei) · [Noam Brown](https://x.com/polynoamial) · [Mihail Eric](https://x.com/mihail_eric) · [Aravind Srinivas](https://x.com/AravSrinivas) · [Amanda Askell](https://x.com/AmandaAskell) · [Junyang Lin](https://x.com/JustinLin610) · [Oriol Vinyals](https://x.com/OriolVinyalsML) · [Craig Weiss](https://x.com/craigweiss) · [Georgi Gerganov](https://x.com/ggerganov) · [Brett Adcock](https://x.com/adcock_brett) · [Nathan Lambert](https://x.com/natolambert) · [hardmaru](https://x.com/hardmaru) · [lauren](https://x.com/poteto) · [Michael Truell](https://x.com/mntruell) · [Harrison Chase](https://x.com/hwchase17) · [Chelsea Finn](https://x.com/chelseabfinn) · [Trenton Bricken](https://x.com/TrentonBricken) · [Ilya Sutskever](https://x.com/ilyasut) · [Demis Hassabis](https://x.com/demishassabis) · [Rowan Cheung](https://x.com/rowancheung) · [Stratechery](https://x.com/stratechery) · [Jim Fan](https://x.com/DrJimFan) · [Sebastian Raschka](https://x.com/rasbt) · [Hamel Husain](https://x.com/HamelHusain) · [Alexandr Wang](https://x.com/alexandr_wang) · [Tri Dao](https://x.com/tri_dao) · [Jerry Liu](https://x.com/jerryjliu0) · [Thariq](https://x.com/trq212) · [Matt Pocock](https://x.com/mattpocockuk) · [Logan Kilpatrick](https://x.com/OfficialLoganK) · [Josh Woodward](https://x.com/joshwoodward) · [clem 🤗](https://x.com/ClementDelangue) · [Mira Murati](https://x.com/miramurati) · [Amjad Masad](https://x.com/amasad) · [Boris Cherny](https://x.com/bcherny) · [Fei-Fei Li](https://x.com/drfeifei) · [Lilian Weng](https://x.com/lilianweng) · [Anton Osika](https://x.com/antonosika) · [Julian Lehr](https://x.com/julianlehr) · [Soumith Chintala](https://x.com/soumithchintala) · [François Chollet](https://x.com/fchollet) · [Yann LeCun](https://x.com/ylecun) · [Ethan Mollick](https://x.com/emollick) · [Addy Osmani](https://x.com/addyosmani) · [Eugene Yan](https://x.com/eugeneyan) · [Andrej Karpathy](https://x.com/karpathy) · [swyx](https://x.com/swyx) · [Gergely Orosz](https://x.com/GergelyOrosz) · [Felix Rieseberg](https://x.com/felixrieseberg) · [Peter Steinberger](https://x.com/steipete) · [Ryo Lu](https://x.com/ryolu_) · [jason](https://x.com/jxnlco) · [Nan Yu](https://x.com/thenanyu) · [Guillermo Rauch](https://x.com/rauchg) · [Armin Ronacher ⇌](https://x.com/mitsuhiko) · [Mitchell Hashimoto](https://x.com/mitchellh) · [Aaron Levie](https://x.com/levie) · [Simon Willison](https://x.com/simonw) · [Sam Altman](https://x.com/sama)
<!-- ROSTER:X:END -->

### Starter YouTube Channels — 17 Curated Channels

Long-form engineering podcasts, technical conference talks, and deep builder interviews (including `Syntax`) scored by relative channel breakout.

<!-- ROSTER:YT:START -->
[Dwarkesh Patel](https://www.youtube.com/@dwarkeshpatel) · [Latent Space](https://www.youtube.com/@latentspacepod) · [Cognitive Revolution](https://www.youtube.com/@CognitiveRevolutionPodcast) · [No Priors](https://www.youtube.com/@NoPriorsPodcast) · [Y Combinator](https://www.youtube.com/@ycombinator) · [AI Engineer](https://www.youtube.com/@aiDotEngineer) · [Welch Labs](https://www.youtube.com/@WelchLabs) · [Andrej Karpathy](https://www.youtube.com/@AndrejKarpathy) · [The Pragmatic Engineer](https://www.youtube.com/@pragmaticengineer) · [SemiAnalysis](https://www.youtube.com/@SemiAnalysis) · [Lenny's Podcast](https://www.youtube.com/@LennysPodcast) · [Sequoia Capital](https://www.youtube.com/@SequoiaCapital) · [a16z](https://www.youtube.com/@a16z) · [Lex Fridman](https://www.youtube.com/@lexfridman) · [Ryan Peterman](https://www.youtube.com/@RyanLPeterman) · [LangChain](https://www.youtube.com/@LangChain) · [Syntax](https://www.youtube.com/@syntaxfm)
<!-- ROSTER:YT:END -->

### Starter Builder Blogs — 14 Curated RSS/Atom Feeds

Official engineering labs (PR-filtered) paired with independent practitioner essays across systems, evals, and AI tooling.

<!-- ROSTER:BLOG:START -->
[Anthropic Engineering](https://www.anthropic.com/engineering) · [Hugging Face Blog](https://huggingface.co/blog) · [LangChain Blog](https://www.langchain.com/blog) · [Andrej Karpathy](https://karpathy.bearblog.dev/) · [Boris Cherny](https://borischerny.com/) · [Lilian Weng (Lil'Log)](https://lilianweng.github.io/) · [Simon Willison](https://simonwillison.net/) · [Sebastian Raschka (Ahead of AI)](https://magazine.sebastianraschka.com/) · [Nathan Lambert (Interconnects)](https://www.interconnects.ai/) · [Chip Huyen](https://huyenchip.com/blog/) · [Eugene Yan](https://eugeneyan.com/) · [Hamel Husain](https://hamel.dev/) · [Armin Ronacher (Lucumr)](https://lucumr.pocoo.org/) · [Mitchell Hashimoto](https://mitchellh.com/writing)
<!-- ROSTER:BLOG:END -->

---

## Docs & Advanced Reference

- **Turnkey Delivery Recipes (Telegram, Email, Feishu, Slack, Discord, Obsidian)**: [`docs/DELIVERY_RECIPES.md`](./docs/DELIVERY_RECIPES.md)
- **Full 5-Command CLI, 3-Layer Verification, BYOK & Headless Automation**: [`docs/REFERENCE.md`](./docs/REFERENCE.md)
- **Contributing, Module Map & Verification Gates**: [`CONTRIBUTING.md`](./CONTRIBUTING.md)
- **Agent Skill, Prompts & Config**: [`SKILL.md`](./SKILL.md) · [`prompts/`](./prompts/) · [`.env.example`](./.env.example) · [`LICENSE`](./LICENSE)
