# Awesome Builder Brief

[![CI](https://github.com/shirleyisdoingrightthings/awesome-builder-brief/actions/workflows/ci.yml/badge.svg)](https://github.com/shirleyisdoingrightthings/awesome-builder-brief/actions/workflows/ci.yml)
[![Central Feeds](https://github.com/shirleyisdoingrightthings/awesome-builder-brief/actions/workflows/generate-feeds.yml/badge.svg)](https://github.com/shirleyisdoingrightthings/awesome-builder-brief/actions/workflows/generate-feeds.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB.svg)](https://www.python.org/)

**English** | [简体中文](./README.zh-CN.md)

Follow frontier AI builders, not influencers — turning noisy X timelines and multi-hour technical podcasts into verified, de-AI-fied pure standard Markdown digests.

- **X Deep Debates**: Captures full Note Tweets, complete X Articles, author self-threads, linked engineering blogs, and ad-filtered top replies — filtering out hype and chatter.
- **Two-Step Podcast Radar**: Surfaces a clean weekly shortlist first, then generates timestamp-verified chapter guides on demand so you can jump straight to the key moments.
- **Zero-Key Day 1, Zero Delivery Lock-In**: Start free via rolling central feeds (`$0`), choose your own language (`en` / `zh` / `bilingual`), schedule, and destination (in-chat, local file, Slack, Telegram, Feishu, Email, Discord, Notion or custom hook).

---

## How It Works

```mermaid
flowchart LR
    X["Daily · X List<br/>Central Feed / BYOK"] --> XD["X Deep Debates<br/>Articles · Threads · Replies"]
    P["Weekly · 16 YT Channels<br/>Pre-Transcript Funnel"] --> S1["Step 1 · Podcast Shortlist<br/>Overview Table + Key Points"]
    S1 -- "Pick #N or paste any YT URL" --> S2["Step 2 · Verified Deep-Nav<br/>Chapter [MM:SS] Jump Guide"]
    XD & S1 & S2 --> OUT["Pure Standard Markdown<br/>In-Chat · Local · Any Hook"]
```

- Preview bundled samples: [X Deep Debates](./samples/sample-x-digest.md) · [Weekly Podcast Shortlist](./samples/sample-podcast-weekly.md) · [Verified Episode Deep-Nav](./samples/sample-podcast-deep-nav.md)

<details>
<summary><strong>Visual Preview — Kami Paper Edition (click to expand; click any sheet for full size)</strong></summary>

| Mode 1 · X Deep Debates | Mode 2 Step 1 · Podcast Shortlist | Mode 2 Step 2 · Verified Deep-Nav |
| :---: | :---: | :---: |
| ![X Deep Debates preview](./docs/assets/sample-x-digest.webp) | ![Weekly Podcast Shortlist preview](./docs/assets/sample-podcast-weekly.webp) | ![Verified Episode Deep-Nav preview](./docs/assets/sample-podcast-deep-nav.webp) |

</details>

- Want full verbatim transcripts or illustrated long-form publications? See [`youtube-transcript-scraper-and-summary`](https://github.com/shirleyisdoingrightthings/youtube-transcript-scraper-and-summary).

---

## Cold Start (60 Seconds, Zero API Keys)

### Option A — Tell Your AI Agent (Recommended)

Paste this into Claude Code, Codex, Cursor, Antigravity, or OpenClaw:

```text
Clone https://github.com/shirleyisdoingrightthings/awesome-builder-brief.git (into my skills folder if applicable), read SKILL.md, set up a local .venv with `pip install -e .`, ask me for my preferred frequency (daily/weekly), language (en/zh/bilingual), sources (0-key starter feed or my own X List / YouTube channels), and delivery destination, then run my first digest.
```

### Option B — Quick Local CLI Preview

```bash
git clone https://github.com/shirleyisdoingrightthings/awesome-builder-brief.git
cd awesome-builder-brief && python3 -m venv .venv && .venv/bin/pip install -e .
.venv/bin/brief demo x && .venv/bin/brief doctor --online
```

> **Zero-Key vs. Your Own Niche (BYOK)**: Starter sources run free (`$0`) via our rolling central `feeds` branch. When you swap in your own X List or live fetch, add `SOCIALDATA_API_KEY` (~`$3–4/mo`) or `X_BEARER_TOKEN` in `~/.awesome-builder-brief/.env` (optional `YOUTUBE_DATA_API_KEY` for custom channels).

---

## Starter Sources (Inspiration Only — Make Them Yours)

> Send your agent your own X List or YouTube channels to turn this into your personal brief.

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

---

## Docs & Advanced Reference

- **Full CLI, 3-Layer Verification, BYOK & Headless Cron**: [`docs/REFERENCE.md`](./docs/REFERENCE.md)
- **Agent Skill, Prompts & Config**: [`SKILL.md`](./SKILL.md) · [`prompts/`](./prompts/) · [`.env.example`](./.env.example) · [`LICENSE`](./LICENSE)
