# Awesome Builder Brief

[![CI](https://github.com/hishirley421/awesome-builder-brief/actions/workflows/ci.yml/badge.svg)](https://github.com/hishirley421/awesome-builder-brief/actions/workflows/ci.yml)
[![Central Feeds](https://github.com/hishirley421/awesome-builder-brief/actions/workflows/generate-feeds.yml/badge.svg)](https://github.com/hishirley421/awesome-builder-brief/actions/workflows/generate-feeds.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB.svg)](https://www.python.org/)

**English** | [简体中文](./README.zh-CN.md)

Follow frontier AI builders, not influencers — turning noisy X timelines, multi-hour technical podcasts, and builder engineering blogs into verified, de-AI-fied pure standard Markdown digests.

- **X Deep Debates**: Captures full Note Tweets, complete X Articles, author self-threads, linked engineering blogs, and ad-filtered top replies — filtering out hype and chatter.
- **Two-Step Podcast Radar**: Surfaces a clean weekly shortlist first (zero creator vanity metrics), then generates timestamp-verified chapter guides on demand so you can jump straight to key moments.
- **Two-Step Builder Blog RSS**: Polls 14 curated frontier lab & builder RSS/Atom feeds with zero API keys, surfaces a weekly overview + briefs (flagging paywalls honestly with zero guesswork), and opens full-text technical deep dives on demand — optionally paired with Jane Street's [`socratic-tutor`](https://github.com/janestreet/agent_skills/tree/main/socratic-tutor) (`/socratic-tutor`) skill for interactive Socratic Q&A and concept mastery.
- **Zero-Key Day 1, Zero Delivery Lock-In**: Start free via rolling central feeds (`$0`), choose your own language (`en` / `zh` / `bilingual`), schedule, and destination (in-chat, local file, Slack, Telegram, Feishu, Email, Discord, Notion or custom hook).

---

## How It Works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/architecture-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="./docs/assets/architecture-light.svg">
  <img alt="Awesome Builder Brief System Architecture" src="./docs/assets/architecture-light.svg" width="100%">
</picture>

- Preview bundled samples: [X Deep Debates](./samples/sample-x-digest.md) · [Weekly Podcast Shortlist](./samples/sample-podcast-weekly.md) · [Verified Episode Deep-Nav](./samples/sample-podcast-deep-nav.md) · [Weekly Blog Shortlist](./samples/sample-blog-weekly.md) · [Blog Technical Deep-Dive](./samples/sample-blog-deep-dive.md)

<details>
<summary><strong>Visual Preview — Kami Paper Edition (5 Modes &amp; Steps, click to expand)</strong></summary>

| Mode 1 · X Deep Debates | Mode 2 Step 1 · Podcast Shortlist | Mode 2 Step 2 · Verified Deep-Nav |
| :---: | :---: | :---: |
| ![X Deep Debates preview](./docs/assets/sample-x-digest.webp) | ![Weekly Podcast Shortlist preview](./docs/assets/sample-podcast-weekly.webp) | ![Verified Episode Deep-Nav preview](./docs/assets/sample-podcast-deep-nav.webp) |

| Mode 3 Step 1 · Blog Weekly Shortlist | Mode 3 Step 2 · Blog Technical Deep-Dive |
| :---: | :---: |
| ![Weekly Blog Shortlist preview](./docs/assets/sample-blog-weekly.webp) | ![Blog Technical Deep-Dive preview](./docs/assets/sample-blog-deep-dive.webp) |

</details>

- Optional Step-2 mastery add-on: install Jane Street's open-source [`socratic-tutor`](https://github.com/janestreet/agent_skills/tree/main/socratic-tutor) skill so you can invoke `/socratic-tutor` right after a Blog Deep-Dive for diagnostic placement, a level 0–5 skill map, and Socratic Q&A.
- Want full verbatim transcripts or illustrated long-form publications? See [`youtube-transcript-scraper-and-summary`](https://github.com/hishirley421/youtube-transcript-scraper-and-summary).

---

## Cold Start (60 Seconds, Zero API Keys)

### Option A — Tell Your AI Agent (Recommended)

Paste this into Claude Code, Codex, Cursor, Antigravity, or OpenClaw:

```text
Clone https://github.com/hishirley421/awesome-builder-brief.git (into my skills folder if applicable), read SKILL.md, set up a local .venv with `pip install -e .`, ask me for my preferred frequency (daily/weekly), language (en/zh/bilingual), sources (0-key starter feed or my own X List / YouTube channels / blog RSS feeds), and delivery destination, then run my first digest.
```

### Option B — Quick Local CLI Preview

```bash
git clone https://github.com/hishirley421/awesome-builder-brief.git
cd awesome-builder-brief && python3 -m venv .venv && .venv/bin/pip install -e .
.venv/bin/brief demo x && .venv/bin/brief demo blog && .venv/bin/brief doctor --online
```

> **Zero-Key vs. Your Own Niche (BYOK)**: Starter sources (X, YouTube, and Blog RSS) run free (`$0`) via our rolling central `feeds` branch — and Blog RSS also fetches live locally with zero API keys. When you swap in your own X List or live X fetch, add `SOCIALDATA_API_KEY` (~`$3–4/mo`) or `X_BEARER_TOKEN` in `~/.awesome-builder-brief/.env` (optional `YOUTUBE_DATA_API_KEY` for custom channels).

---

## Starter Sources (Inspiration Only — Make Them Yours)

> Send your agent your own X List, YouTube channels, or RSS/Atom blogs to turn this into your personal brief.

<details>
<summary><strong>Starter X List — 80 Builders (click to expand)</strong></summary>

<!-- ROSTER:X:START -->
Starter X List: [https://x.com/i/lists/2122626655709729074](https://x.com/i/lists/2122626655709729074) (80 builders)

[Tibo](https://x.com/thsottiaux) · [SemiAnalysis](https://x.com/SemiAnalysis_) · [Artificial Analysis](https://x.com/ArtificialAnlys) · [Unsloth AI](https://x.com/UnslothAI) · [METR](https://x.com/METR_Evals) · [Woosuk Kwon](https://x.com/woosuk_k) · [Noam Shazeer](https://x.com/NoamShazeer) · [Zach Lloyd](https://x.com/zachlloydtweets) · [Alex Albert](https://x.com/alexalbert__) · [Aman Sanger](https://x.com/amanrsanger) · [Hyung Won Chung](https://x.com/hwchung27) · [Jason Wei](https://x.com/_jasonwei) · [Emil Kowalski](https://x.com/emilkowalski) · [Philipp Schmid](https://x.com/_philschmid) · [Geoffrey Hinton](https://x.com/geoffreyhinton) · [Sergey Levine](https://x.com/svlevine) · [cat](https://x.com/_catwu) · [Sholto Douglas](https://x.com/_sholtodouglas) · [Lianmin Zheng](https://x.com/lm_zheng) · [Jeff Dean](https://x.com/JeffDean) · [DAIR.AI](https://x.com/dair_ai) · [Dario Amodei](https://x.com/DarioAmodei) · [Noam Brown](https://x.com/polynoamial) · [Mihail Eric](https://x.com/mihail_eric) · [Aravind Srinivas](https://x.com/AravSrinivas) · [Amanda Askell](https://x.com/AmandaAskell) · [Junyang Lin](https://x.com/JustinLin610) · [Oriol Vinyals](https://x.com/OriolVinyalsML) · [Craig Weiss](https://x.com/craigweiss) · [Georgi Gerganov](https://x.com/ggerganov) · [Brett Adcock](https://x.com/adcock_brett) · [Nathan Lambert](https://x.com/natolambert) · [hardmaru](https://x.com/hardmaru) · [lauren](https://x.com/poteto) · [Michael Truell](https://x.com/mntruell) · [Harrison Chase](https://x.com/hwchase17) · [Chelsea Finn](https://x.com/chelseabfinn) · [Trenton Bricken](https://x.com/TrentonBricken) · [Ilya Sutskever](https://x.com/ilyasut) · [Demis Hassabis](https://x.com/demishassabis) · [Rowan Cheung](https://x.com/rowancheung) · [Stratechery](https://x.com/stratechery) · [Jim Fan](https://x.com/DrJimFan) · [Sebastian Raschka](https://x.com/rasbt) · [Hamel Husain](https://x.com/HamelHusain) · [Alexandr Wang](https://x.com/alexandr_wang) · [Tri Dao](https://x.com/tri_dao) · [Jerry Liu](https://x.com/jerryjliu0) · [Thariq](https://x.com/trq212) · [Matt Pocock (will be back 1st Jan)](https://x.com/mattpocockuk) · [Logan Kilpatrick](https://x.com/OfficialLoganK) · [Josh Woodward](https://x.com/joshwoodward) · [clem 🤗](https://x.com/ClementDelangue) · [Mira Murati](https://x.com/miramurati) · [Amjad Masad](https://x.com/amasad) · [Boris Cherny](https://x.com/bcherny) · [Fei-Fei Li](https://x.com/drfeifei) · [Lilian Weng](https://x.com/lilianweng) · [Anton Osika](https://x.com/antonosika) · [Julian Lehr](https://x.com/julianlehr) · [Soumith Chintala](https://x.com/soumithchintala) · [François Chollet](https://x.com/fchollet) · [Yann LeCun](https://x.com/ylecun) · [Ethan Mollick](https://x.com/emollick) · [Addy Osmani](https://x.com/addyosmani) · [Eugene Yan](https://x.com/eugeneyan) · [Andrej Karpathy](https://x.com/karpathy) · [swyx](https://x.com/swyx) · [Gergely Orosz](https://x.com/GergelyOrosz) · [Felix Rieseberg](https://x.com/felixrieseberg) · [Peter Steinberger](https://x.com/steipete) · [Ryo Lu](https://x.com/ryolu_) · [jason](https://x.com/jxnlco) · [Nan Yu](https://x.com/thenanyu) · [Guillermo Rauch](https://x.com/rauchg) · [Armin Ronacher ⇌](https://x.com/mitsuhiko) · [Mitchell Hashimoto](https://x.com/mitchellh) · [Aaron Levie](https://x.com/levie) · [Simon Willison](https://x.com/simonw) · [Sam Altman](https://x.com/sama)
<!-- ROSTER:X:END -->

</details>

<details>
<summary><strong>Starter YouTube Channels — 16 Curated Channels (click to expand)</strong></summary>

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

</details>

<details>
<summary><strong>Starter Builder Blogs — 14 Curated RSS/Atom Feeds (click to expand)</strong></summary>

<!-- ROSTER:BLOG:START -->
| # | Blog | Category | Feed | Filter Rule |
| :--- | :--- | :--- | :--- | :--- |
| 1 | [Anthropic Research](https://www.anthropic.com/research) | `lab` | [RSS/Atom](https://raw.githubusercontent.com/Olshansk/rss-feeds/main/feeds/feed_anthropic_research.xml) | Community XML mirror; SSRF-safe HTML fetch for full article body |
| 2 | [Hugging Face Blog](https://huggingface.co/blog) | `lab` | [RSS/Atom](https://huggingface.co/blog/feed.xml) | Prefer official `/blog/<slug>` research essays ahead of partner posts; HTML fetch for full body |
| 3 | [LangChain Blog](https://www.langchain.com/blog) | `lab` | [RSS/Atom](https://www.langchain.com/blog/rss.xml) | CMS burst-timestamp & blank-title guard; HTML fetch for full body |
| 4 | [Andrej Karpathy](https://karpathy.bearblog.dev/) | `builder` | [RSS/Atom](https://karpathy.bearblog.dev/feed/) | Full RSS/Atom text or SSRF-safe HTML fetch; cap `3`/blog |
| 5 | [Boris Cherny](https://borischerny.com/) | `builder` | [RSS/Atom](https://borischerny.com/feed.xml) | Full RSS/Atom text or SSRF-safe HTML fetch; cap `3`/blog |
| 6 | [Lilian Weng (Lil'Log)](https://lilianweng.github.io/) | `builder` | [RSS/Atom](https://lilianweng.github.io/index.xml) | Full RSS/Atom text or SSRF-safe HTML fetch; cap `3`/blog |
| 7 | [Simon Willison](https://simonwillison.net/) | `builder` | [RSS/Atom](https://simonwillison.net/atom/entries/) | Long-form essays feed (/atom/entries/) excluding high-volume linkblog |
| 8 | [Sebastian Raschka (Ahead of AI)](https://magazine.sebastianraschka.com/) | `builder` | [RSS/Atom](https://magazine.sebastianraschka.com/feed) | Substack same-title dedup & explicit paywall excerpt tagging |
| 9 | [Nathan Lambert (Interconnects)](https://www.interconnects.ai/) | `builder` | [RSS/Atom](https://www.interconnects.ai/feed) | Full RSS feed with explicit paywall excerpt tagging |
| 10 | [Chip Huyen](https://huyenchip.com/blog/) | `builder` | [RSS/Atom](https://huyenchip.com/feed.xml) | Full RSS/Atom text or SSRF-safe HTML fetch; cap `3`/blog |
| 11 | [Eugene Yan](https://eugeneyan.com/) | `builder` | [RSS/Atom](https://eugeneyan.com/rss/) | Full RSS/Atom text or SSRF-safe HTML fetch; cap `3`/blog |
| 12 | [Hamel Husain](https://hamel.dev/) | `builder` | [RSS/Atom](https://hamel.dev/index.xml) | Full RSS/Atom text or SSRF-safe HTML fetch; cap `3`/blog |
| 13 | [Armin Ronacher (Lucumr)](https://lucumr.pocoo.org/) | `builder` | [RSS/Atom](https://lucumr.pocoo.org/feed.atom) | Full RSS/Atom text or SSRF-safe HTML fetch; cap `3`/blog |
| 14 | [Mitchell Hashimoto](https://mitchellh.com/writing) | `builder` | [RSS/Atom](https://mitchellh.com/feed.xml) | Full RSS/Atom text or SSRF-safe HTML fetch; cap `3`/blog |
<!-- ROSTER:BLOG:END -->

</details>

---

## Docs & Advanced Reference

- **Full CLI, 3-Layer Verification, BYOK & Headless Cron**: [`docs/REFERENCE.md`](./docs/REFERENCE.md)
- **Agent Skill, Prompts & Config**: [`SKILL.md`](./SKILL.md) · [`prompts/`](./prompts/) · [`.env.example`](./.env.example) · [`LICENSE`](./LICENSE)
