# Awesome Builder Brief

[![CI](https://github.com/hishirley421/awesome-builder-brief/actions/workflows/ci.yml/badge.svg)](https://github.com/hishirley421/awesome-builder-brief/actions/workflows/ci.yml)
[![Central Feeds](https://github.com/hishirley421/awesome-builder-brief/actions/workflows/generate-feeds.yml/badge.svg)](https://github.com/hishirley421/awesome-builder-brief/actions/workflows/generate-feeds.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB.svg)](https://www.python.org/)

[English](./README.md) | **简体中文**

只跟一线 AI Builder，不跟流量博主——把高噪 X 时间线、数小时技术播客与前沿技术博客变成经过验真、去 AI 味的 Markdown 简报。

- **X 深度讨论**：自动抓取完整 Note Tweet 长帖、完整 X Article 长文、作者自串 Thread、外链技术博客与高赞热评，按讨论热度过滤水帖。
- **两步式播客雷达**：先按周输出精简筛选表（零播放量/点赞等运营噪音），挑中某期或粘贴任意 YouTube 链接后再生成带精准可跳转时间戳的章节导读。
- **两步式博客 RSS 雷达**：零密钥抓取 14 个一线实验室与独立 AI Builder 技术博客（Step 1 总览表 + 30 秒速览 + 关键要点，遇付费墙如实告知绝不脑补；Step 2 按编号或任意链接做原文深度拆解，可选配合 Jane Street 开源技能 [`socratic-tutor`](https://github.com/janestreet/agent_skills/tree/main/socratic-tutor) `/socratic-tutor` 进行苏格拉底式难点精学）。
- **0-Key 冷启动**：开箱直连托管公共源（`$0`），自由选择语言（英/中/双语）、频率与去向（留在对话、存本地，或让 Agent 接 Slack / Telegram / 飞书 / Email / Discord / Notion 等）。

---

## 实际工作流

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/architecture-zh-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="./docs/assets/architecture-zh-light.svg">
  <img alt="Awesome Builder Brief 系统架构图" src="./docs/assets/architecture-zh-light.svg" width="100%">
</picture>

- 离线示例预览：[X 深度讨论](./samples/sample-x-digest.zh-CN.md) · [每周播客精选](./samples/sample-podcast-weekly.zh-CN.md) · [单集时间戳导读](./samples/sample-podcast-deep-nav.zh-CN.md) · [每周博客精选](./samples/sample-blog-weekly.zh-CN.md) · [博客原文精读](./samples/sample-blog-deep-dive.zh-CN.md)

<details>
<summary><strong>视觉预览 — Kami 纸张排版示例（完整 5 组模式与步骤，点击展开）</strong></summary>

| 模式一 · X 深度讨论 | 模式二 Step 1 · 播客精选 | 模式二 Step 2 · 单集时间戳导读 |
| :---: | :---: | :---: |
| ![X 深度讨论预览](./docs/assets/sample-x-digest-zh.webp) | ![每周播客精选预览](./docs/assets/sample-podcast-weekly-zh.webp) | ![单集时间戳导读预览](./docs/assets/sample-podcast-deep-nav-zh.webp) |

| 模式三 Step 1 · 博客周度精选 | 模式三 Step 2 · 博客原文精读 |
| :---: | :---: |
| ![每周博客精选预览](./docs/assets/sample-blog-weekly-zh.webp) | ![博客原文精读预览](./docs/assets/sample-blog-deep-dive-zh.webp) |

</details>

- 可选 Step 2 精学联动：安装 Jane Street 开源技能 [`socratic-tutor`](https://github.com/janestreet/agent_skills/tree/main/socratic-tutor) 后，可在任意博客原文精读后直接调用 `/socratic-tutor`，进入摸底诊断、0–5 级技能图谱与逐题苏格拉底追问。
- 如需完整逐字稿或图文精读出版级工作流，可查看配套仓库：[`youtube-transcript-scraper-and-summary`](https://github.com/hishirley421/youtube-transcript-scraper-and-summary)。

---

## 60 秒零密钥冷启动

### 方式 A — 直接发给你的 AI Agent（推荐）

复制下面这段话发给 Claude Code、Codex、Cursor、Antigravity 或 OpenClaw：

```text
帮我克隆 https://github.com/hishirley421/awesome-builder-brief.git（如支持请放到我的 skills 目录），阅读 SKILL.md，建好本地 .venv 并执行 `pip install -e .`，然后先问我想要的更新频率（每日/每周）、语言（英/中/双语）、信源（先用 0-Key 默认公共源还是换成我自己的 X List / YouTube 频道 / 博客 RSS）以及推送方式，帮我跑通第一份简报。
```

### 方式 B — 本地终端 3 行体验离线示例

```bash
git clone https://github.com/hishirley421/awesome-builder-brief.git
cd awesome-builder-brief && python3 -m venv .venv && .venv/bin/pip install -e .
.venv/bin/brief demo x && .venv/bin/brief demo blog && .venv/bin/brief doctor --online
```

> **零密钥 vs. 定制自己的赛道（BYOK）**：使用默认起始信源（X、YouTube 与博客 RSS）完全免费（`$0`，直读托管 `feeds` 公共源），且博客 RSS 在本地也可完全零密钥实时抓取。如果要换自己的 X List 或实时抓取 X，在 `~/.awesome-builder-brief/.env` 填入 `SOCIALDATA_API_KEY`（约 `$3–4/月`）或 `X_BEARER_TOKEN` 即可（自定义 YouTube 频道可选配 `YOUTUBE_DATA_API_KEY`）。

---

## 默认起始信源（仅供灵感参考，随时可换）

> 把你自己的 X List、YouTube 频道或技术博客 RSS 发给你的 Agent，即可一键改造成你的专属简报。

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

<details>
<summary><strong>起始技术博客 — 14 个精选 RSS/Atom 信源（点击展开博客列表）</strong></summary>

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

## 完整技术参考

- **完整 CLI、三层验真机制、BYOK 与无头定时任务**：[`docs/REFERENCE.md`](./docs/REFERENCE.md)
- **Agent 技能、写稿提示词与配置模板**：[`SKILL.md`](./SKILL.md) · [`prompts/`](./prompts/) · [`.env.example`](./.env.example) · [`LICENSE`](./LICENSE)
