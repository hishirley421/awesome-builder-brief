# Awesome Builder Brief

[![CI](https://github.com/shirleyisdoingrightthings/awesome-builder-brief/actions/workflows/ci.yml/badge.svg)](https://github.com/shirleyisdoingrightthings/awesome-builder-brief/actions/workflows/ci.yml)
[![Central Feeds](https://github.com/shirleyisdoingrightthings/awesome-builder-brief/actions/workflows/generate-feeds.yml/badge.svg)](https://github.com/shirleyisdoingrightthings/awesome-builder-brief/actions/workflows/generate-feeds.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB.svg)](https://www.python.org/)

[English](./README.md) | **简体中文**

只跟一线 AI Builder，不跟流量博主——把高噪 X 时间线和数小时技术播客变成经过验真、去 AI 味的 Markdown 简报。

- **X 深度讨论**：自动抓取完整 Note Tweet 长帖、完整 X Article 长文、作者自串 Thread、外链技术博客与高赞热评，按讨论热度过滤水帖。
- **播客雷达**：先按周输出精简筛选表（零播放量/点赞等运营噪音），挑中某期或粘贴任意 YouTube 链接后再生成带精准可跳转时间戳的章节导读。
- **0-Key 冷启动**：开箱直连托管公共源（`$0`），自由选择语言（英/中/双语）、频率与去向（留在对话、存本地，或让 Agent 接 Slack / Telegram / 飞书 / Email/ Discord / Notion 等）。

---

## 实际工作流

```mermaid
flowchart LR
    X["每日 · X List<br/>公共源 ($0) / BYOK"] --> XD["X 深度讨论简报<br/>长文 · 线程 · 热评"]
    P["每周 · 16 精选频道<br/>字幕前初筛漏斗"] --> S1["Step 1 · 播客精选清单<br/>总览表 + 核心要点"]
    S1 -- "回复编号或贴任意 YT 链接" --> S2["Step 2 · 验真章节导读<br/>[MM:SS] 精准跳转原片"]
    XD & S1 & S2 --> OUT["纯标准 Markdown<br/>对话 · 本地 · 任意 Hook"]
```

- 离线示例预览：[X 深度讨论](./samples/sample-x-digest.zh-CN.md) · [每周播客精选](./samples/sample-podcast-weekly.zh-CN.md) · [单集时间戳导读](./samples/sample-podcast-deep-nav.zh-CN.md)

<details>
<summary><strong>视觉预览 — Kami 纸张排版示例（点击展开）</strong></summary>

| 模式一 · X 深度讨论 | 模式二 Step 1 · 播客精选 | 模式二 Step 2 · 单集时间戳导读 |
| :---: | :---: | :---: |
| ![X 深度讨论预览](./docs/assets/sample-x-digest-zh.webp) | ![每周播客精选预览](./docs/assets/sample-podcast-weekly-zh.webp) | ![单集时间戳导读预览](./docs/assets/sample-podcast-deep-nav-zh.webp) |

</details>

- 如需完整逐字稿或图文精读出版级工作流，可查看配套仓库：[`youtube-transcript-scraper-and-summary`](https://github.com/shirleyisdoingrightthings/youtube-transcript-scraper-and-summary)。

---

## 60 秒零密钥冷启动

### 方式 A — 直接发给你的 AI Agent（推荐）

复制下面这段话发给 Claude Code、Codex、Cursor、Antigravity 或 OpenClaw：

```text
帮我克隆 https://github.com/shirleyisdoingrightthings/awesome-builder-brief.git（如支持请放到我的 skills 目录），阅读 SKILL.md，建好本地 .venv 并执行 `pip install -e .`，然后先问我想要的更新频率（每日/每周）、语言（英/中/双语）、信源（先用 0-Key 默认公共源还是换成我自己的 X List / YouTube 频道）以及推送方式，帮我跑通第一份简报。
```

### 方式 B — 本地终端 3 行体验离线示例

```bash
git clone https://github.com/shirleyisdoingrightthings/awesome-builder-brief.git
cd awesome-builder-brief && python3 -m venv .venv && .venv/bin/pip install -e .
.venv/bin/brief demo x && .venv/bin/brief doctor --online
```

> **零密钥 vs. 定制自己的赛道（BYOK）**：使用默认起始信源完全免费（`$0`，直读托管 `feeds` 公共源）。如果要换自己的 X List 或实时抓取，在 `~/.awesome-builder-brief/.env` 填入 `SOCIALDATA_API_KEY`（约 `$3–4/月`）或 `X_BEARER_TOKEN` 即可（自定义 YouTube 频道可选配 `YOUTUBE_DATA_API_KEY`）。

---

## 默认起始信源（仅供灵感参考，随时可换）

> 把你自己的 X List 或 YouTube 频道发给你的 Agent，即可一键改造成你的专属简报。

<details>
<summary><strong>起始 X List — 80 位 AI Builder（点击展开全部主页链接）</strong></summary>

<!-- ROSTER:X:START -->
Starter X List: [https://x.com/i/lists/2122626655709729074](https://x.com/i/lists/2122626655709729074) (80 builders)

[Tibo](https://x.com/thsottiaux) · [SemiAnalysis](https://x.com/SemiAnalysis_) · [Artificial Analysis](https://x.com/ArtificialAnlys) · [Unsloth AI](https://x.com/UnslothAI) · [METR](https://x.com/METR_Evals) · [Woosuk Kwon](https://x.com/woosuk_k) · [Noam Shazeer](https://x.com/NoamShazeer) · [Zach Lloyd](https://x.com/zachlloydtweets) · [Alex Albert](https://x.com/alexalbert__) · [Aman Sanger](https://x.com/amanrsanger) · [Hyung Won Chung](https://x.com/hwchung27) · [Jason Wei](https://x.com/_jasonwei) · [Emil Kowalski](https://x.com/emilkowalski) · [Philipp Schmid](https://x.com/_philschmid) · [Geoffrey Hinton](https://x.com/geoffreyhinton) · [Sergey Levine](https://x.com/svlevine) · [cat](https://x.com/_catwu) · [Sholto Douglas](https://x.com/_sholtodouglas) · [Lianmin Zheng](https://x.com/lm_zheng) · [Jeff Dean](https://x.com/JeffDean) · [DAIR.AI](https://x.com/dair_ai) · [Dario Amodei](https://x.com/DarioAmodei) · [Noam Brown](https://x.com/polynoamial) · [Mihail Eric](https://x.com/mihail_eric) · [Aravind Srinivas](https://x.com/AravSrinivas) · [Amanda Askell](https://x.com/AmandaAskell) · [Junyang Lin](https://x.com/JustinLin610) · [Oriol Vinyals](https://x.com/OriolVinyalsML) · [Craig Weiss](https://x.com/craigweiss) · [Georgi Gerganov](https://x.com/ggerganov) · [Brett Adcock](https://x.com/adcock_brett) · [Nathan Lambert](https://x.com/natolambert) · [hardmaru](https://x.com/hardmaru) · [lauren](https://x.com/poteto) · [Michael Truell](https://x.com/mntruell) · [Harrison Chase](https://x.com/hwchase17) · [Chelsea Finn](https://x.com/chelseabfinn) · [Trenton Bricken](https://x.com/TrentonBricken) · [Ilya Sutskever](https://x.com/ilyasut) · [Demis Hassabis](https://x.com/demishassabis) · [Rowan Cheung](https://x.com/rowancheung) · [Stratechery](https://x.com/stratechery) · [Jim Fan](https://x.com/DrJimFan) · [Sebastian Raschka](https://x.com/rasbt) · [Hamel Husain](https://x.com/HamelHusain) · [Alexandr Wang](https://x.com/alexandr_wang) · [Tri Dao](https://x.com/tri_dao) · [Jerry Liu](https://x.com/jerryjliu0) · [Thariq](https://x.com/trq212) · [Matt Pocock (will be back 1st Jan)](https://x.com/mattpocockuk) · [Logan Kilpatrick](https://x.com/OfficialLoganK) · [Josh Woodward](https://x.com/joshwoodward) · [clem 🤗](https://x.com/ClementDelangue) · [Mira Murati](https://x.com/miramurati) · [Amjad Masad](https://x.com/amasad) · [Boris Cherny](https://x.com/bcherny) · [Fei-Fei Li](https://x.com/drfeifei) · [Lilian Weng](https://x.com/lilianweng) · [Anton Osika](https://x.com/antonosika) · [Julian Lehr](https://x.com/julianlehr) · [Soumith Chintala](https://x.com/soumithchintala) · [François Chollet](https://x.com/fchollet) · [Yann LeCun](https://x.com/ylecun) · [Ethan Mollick](https://x.com/emollick) · [Addy Osmani](https://x.com/addyosmani) · [Eugene Yan](https://x.com/eugeneyan) · [Andrej Karpathy](https://x.com/karpathy) · [swyx](https://x.com/swyx) · [Gergely Orosz](https://x.com/GergelyOrosz) · [Felix Rieseberg](https://x.com/felixrieseberg) · [Peter Steinberger](https://x.com/steipete) · [Ryo Lu](https://x.com/ryolu_) · [jason](https://x.com/jxnlco) · [Nan Yu](https://x.com/thenanyu) · [Guillermo Rauch](https://x.com/rauchg) · [Armin Ronacher ⇌](https://x.com/mitsuhiko) · [Mitchell Hashimoto](https://x.com/mitchellh) · [Aaron Levie](https://x.com/levie) · [Simon Willison](https://x.com/simonw) · [Sam Altman](https://x.com/sama)
<!-- ROSTER:X:END -->

</details>

<details>
<summary><strong>起始 YouTube 频道 — 16 个精选频道（点击展开频道与过滤规则）</strong></summary>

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

## 完整技术参考

- **完整 CLI、三层验真机制、BYOK 与无头定时任务**：[`docs/REFERENCE.md`](./docs/REFERENCE.md)
- **Agent 技能、写稿提示词与配置模板**：[`SKILL.md`](./SKILL.md) · [`prompts/`](./prompts/) · [`.env.example`](./.env.example) · [`LICENSE`](./LICENSE)
