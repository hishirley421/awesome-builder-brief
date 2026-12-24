# Awesome Builder Brief

[![CI](https://github.com/hishirley421/awesome-builder-brief/actions/workflows/ci.yml/badge.svg)](https://github.com/hishirley421/awesome-builder-brief/actions/workflows/ci.yml)
[![Central Feeds](https://github.com/hishirley421/awesome-builder-brief/actions/workflows/generate-feeds.yml/badge.svg)](https://github.com/hishirley421/awesome-builder-brief/actions/workflows/generate-feeds.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB.svg)](https://www.python.org/)

[English](./README.md) | **简体中文**

只跟一线 AI Builder，不跟流量博主——把高噪 X 时间线、数小时技术播客、前沿技术博客与 GitHub Trending + Hacker News 变成经过验真、去 AI 味的 Markdown 简报。

- **X 深度讨论**：自动抓取完整 Note Tweet 长帖、完整 X Article 长文、作者自串 Thread、外链技术博客与高赞热评，按讨论热度过滤水帖。
- **两步式播客雷达**：先按周输出精简筛选表（零播放量/点赞等运营噪音），挑中某期或粘贴任意 YouTube 链接后再生成带精准可跳转时间戳的章节导读。
- **两步式博客 RSS 雷达**：零密钥抓取 14 个一线实验室与独立 AI Builder 技术博客（Step 1 总览表 + 30 秒速览 + 关键要点，遇付费墙如实告知绝不脑补；Step 2 按编号或任意链接做原文深度拆解，可选配合 Jane Street 开源技能 [`socratic-tutor`](https://github.com/janestreet/agent_skills/tree/main/socratic-tutor) `/socratic-tutor` 进行苏格拉底式难点精学）。
- **GitHub Trending & Hacker News**：零密钥追踪每日/每周 GitHub 飙升新星（30 天已播去重 + README 摘录）与 Hacker News 热榜 Top 8 高赞实战评论（`$0`）。
- **0-Key 冷启动**：开箱直连托管公共源（`$0`），自由选择语言（英/中/双语）、频率与去向（留在对话、存本地，或让 Agent 接 Slack / Telegram / 飞书 / Email / Discord / Notion 等）。

---

## 实际工作流

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/architecture-zh-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="./docs/assets/architecture-zh-light.svg">
  <img alt="Awesome Builder Brief 系统架构图" src="./docs/assets/architecture-zh-light.svg" width="100%">
</picture>

- 离线示例预览：[X 深度讨论](./samples/sample-x-digest.zh-CN.md) · [每周播客精选](./samples/sample-podcast-weekly.zh-CN.md) · [单集时间戳导读](./samples/sample-podcast-deep-nav.zh-CN.md) · [每周博客精选](./samples/sample-blog-weekly.zh-CN.md) · [博客原文精读](./samples/sample-blog-deep-dive.zh-CN.md) · [GitHub & Hacker News](./samples/sample-gh-hn.zh-CN.md)

<details>
<summary><strong>完整成稿长图预览（点击展开）</strong></summary>

点击任意封面即可打开完整高清原图。

<table>
<tr>
  <td align="center" width="33%" valign="top">
    <a href="./docs/assets/sample-x-digest-zh.webp"><img src="./docs/assets/sample-x-digest-zh-thumb.webp" alt="X 深度讨论" width="260"></a>
    <br><sub><b>X 深度讨论</b> · 模式一</sub>
    <br><sub>完整长帖、长文与高赞热评</sub>
  </td>
  <td align="center" width="33%" valign="top">
    <a href="./docs/assets/sample-podcast-weekly-zh.webp"><img src="./docs/assets/sample-podcast-weekly-zh-thumb.webp" alt="每周播客精选" width="260"></a>
    <br><sub><b>每周播客精选</b> · 模式二 Step 1</sub>
    <br><sub>每周精选播客清单</sub>
  </td>
  <td align="center" width="33%" valign="top">
    <a href="./docs/assets/sample-podcast-deep-nav-zh.webp"><img src="./docs/assets/sample-podcast-deep-nav-zh-thumb.webp" alt="单集时间戳导读" width="260"></a>
    <br><sub><b>单集时间戳导读</b> · 模式二 Step 2</sub>
    <br><sub>精准可跳转章节时间戳</sub>
  </td>
</tr>
<tr>
  <td align="center" width="33%" valign="top">
    <a href="./docs/assets/sample-blog-weekly-zh.webp"><img src="./docs/assets/sample-blog-weekly-zh-thumb.webp" alt="每周博客精选" width="260"></a>
    <br><sub><b>每周博客精选</b> · 模式三 Step 1</sub>
    <br><sub>14 个一线实验室与独立博客</sub>
  </td>
  <td align="center" width="33%" valign="top">
    <a href="./docs/assets/sample-blog-deep-dive-zh.webp"><img src="./docs/assets/sample-blog-deep-dive-zh-thumb.webp" alt="博客原文精读" width="260"></a>
    <br><sub><b>博客原文精读</b> · 模式三 Step 2</sub>
    <br><sub>全文技术拆解，可选 /socratic-tutor</sub>
  </td>
  <td align="center" width="33%" valign="top">
    <a href="./docs/assets/sample-gh-hn-zh.webp"><img src="./docs/assets/sample-gh-hn-zh-thumb.webp" alt="GitHub Trending 与 Hacker News" width="260"></a>
    <br><sub><b>GitHub &amp; HN</b> · 模式四</sub>
    <br><sub>飙升新星与热榜实战评论</sub>
  </td>
</tr>
</table>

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
.venv/bin/brief demo x && .venv/bin/brief demo blog && .venv/bin/brief demo gh-hn && .venv/bin/brief doctor --online
```

> **零密钥 vs. 定制自己的赛道（BYOK）**：使用默认起始信源（X、YouTube、博客 RSS 与 GitHub & HN）完全免费（`$0`，直读托管 `feeds` 公共源），且博客 RSS 与 GitHub & HN 在本地也可完全零密钥实时抓取。如果要换自己的 X List 或实时抓取 X，在 `~/.awesome-builder-brief/.env` 填入 `SOCIALDATA_API_KEY`（约 `$3–4/月`）或 `X_BEARER_TOKEN` 即可（自定义 YouTube 频道可选配 `YOUTUBE_DATA_API_KEY`）。

---

## 默认起始信源（仅供灵感参考，随时可换）

> 把你自己的 X List、YouTube 频道或技术博客 RSS 发给你的 Agent，即可一键改造成你的专属简报。

<details>
<summary><strong>起始 X List — 80 位 AI Builder（点击展开）</strong></summary>

<!-- ROSTER:X:START -->
Starter X List: [https://x.com/i/lists/2122626655709729074](https://x.com/i/lists/2122626655709729074) (80 builders)

[Tibo](https://x.com/thsottiaux) · [SemiAnalysis](https://x.com/SemiAnalysis_) · [Artificial Analysis](https://x.com/ArtificialAnlys) · [Unsloth AI](https://x.com/UnslothAI) · [METR](https://x.com/METR_Evals) · [Woosuk Kwon](https://x.com/woosuk_k) · [Noam Shazeer](https://x.com/NoamShazeer) · [Zach Lloyd](https://x.com/zachlloydtweets) · [Alex Albert](https://x.com/alexalbert__) · [Aman Sanger](https://x.com/amanrsanger) · [Hyung Won Chung](https://x.com/hwchung27) · [Jason Wei](https://x.com/_jasonwei) · [Emil Kowalski](https://x.com/emilkowalski) · [Philipp Schmid](https://x.com/_philschmid) · [Geoffrey Hinton](https://x.com/geoffreyhinton) · [Sergey Levine](https://x.com/svlevine) · [cat](https://x.com/_catwu) · [Sholto Douglas](https://x.com/_sholtodouglas) · [Lianmin Zheng](https://x.com/lm_zheng) · [Jeff Dean](https://x.com/JeffDean) · [DAIR.AI](https://x.com/dair_ai) · [Dario Amodei](https://x.com/DarioAmodei) · [Noam Brown](https://x.com/polynoamial) · [Mihail Eric](https://x.com/mihail_eric) · [Aravind Srinivas](https://x.com/AravSrinivas) · [Amanda Askell](https://x.com/AmandaAskell) · [Junyang Lin](https://x.com/JustinLin610) · [Oriol Vinyals](https://x.com/OriolVinyalsML) · [Craig Weiss](https://x.com/craigweiss) · [Georgi Gerganov](https://x.com/ggerganov) · [Brett Adcock](https://x.com/adcock_brett) · [Nathan Lambert](https://x.com/natolambert) · [hardmaru](https://x.com/hardmaru) · [lauren](https://x.com/poteto) · [Michael Truell](https://x.com/mntruell) · [Harrison Chase](https://x.com/hwchase17) · [Chelsea Finn](https://x.com/chelseabfinn) · [Trenton Bricken](https://x.com/TrentonBricken) · [Ilya Sutskever](https://x.com/ilyasut) · [Demis Hassabis](https://x.com/demishassabis) · [Rowan Cheung](https://x.com/rowancheung) · [Stratechery](https://x.com/stratechery) · [Jim Fan](https://x.com/DrJimFan) · [Sebastian Raschka](https://x.com/rasbt) · [Hamel Husain](https://x.com/HamelHusain) · [Alexandr Wang](https://x.com/alexandr_wang) · [Tri Dao](https://x.com/tri_dao) · [Jerry Liu](https://x.com/jerryjliu0) · [Thariq](https://x.com/trq212) · [Matt Pocock (will be back 1st Jan)](https://x.com/mattpocockuk) · [Logan Kilpatrick](https://x.com/OfficialLoganK) · [Josh Woodward](https://x.com/joshwoodward) · [clem 🤗](https://x.com/ClementDelangue) · [Mira Murati](https://x.com/miramurati) · [Amjad Masad](https://x.com/amasad) · [Boris Cherny](https://x.com/bcherny) · [Fei-Fei Li](https://x.com/drfeifei) · [Lilian Weng](https://x.com/lilianweng) · [Anton Osika](https://x.com/antonosika) · [Julian Lehr](https://x.com/julianlehr) · [Soumith Chintala](https://x.com/soumithchintala) · [François Chollet](https://x.com/fchollet) · [Yann LeCun](https://x.com/ylecun) · [Ethan Mollick](https://x.com/emollick) · [Addy Osmani](https://x.com/addyosmani) · [Eugene Yan](https://x.com/eugeneyan) · [Andrej Karpathy](https://x.com/karpathy) · [swyx](https://x.com/swyx) · [Gergely Orosz](https://x.com/GergelyOrosz) · [Felix Rieseberg](https://x.com/felixrieseberg) · [Peter Steinberger](https://x.com/steipete) · [Ryo Lu](https://x.com/ryolu_) · [jason](https://x.com/jxnlco) · [Nan Yu](https://x.com/thenanyu) · [Guillermo Rauch](https://x.com/rauchg) · [Armin Ronacher ⇌](https://x.com/mitsuhiko) · [Mitchell Hashimoto](https://x.com/mitchellh) · [Aaron Levie](https://x.com/levie) · [Simon Willison](https://x.com/simonw) · [Sam Altman](https://x.com/sama)
<!-- ROSTER:X:END -->

</details>

<details>
<summary><strong>起始 YouTube 频道 — 16 个精选频道（点击展开）</strong></summary>

<!-- ROSTER:YT:START -->
[Dwarkesh Patel](https://www.youtube.com/@dwarkeshpatel) · [Latent Space](https://www.youtube.com/@latentspacepod) · [Cognitive Revolution](https://www.youtube.com/@CognitiveRevolutionPodcast) · [No Priors](https://www.youtube.com/@NoPriorsPodcast) · [Y Combinator](https://www.youtube.com/@ycombinator) · [AI Engineer](https://www.youtube.com/@aiDotEngineer) · [Welch Labs](https://www.youtube.com/@WelchLabs) · [Andrej Karpathy](https://www.youtube.com/@AndrejKarpathy) · [The Pragmatic Engineer](https://www.youtube.com/@pragmaticengineer) · [SemiAnalysis](https://www.youtube.com/@SemiAnalysis) · [Lenny's Podcast](https://www.youtube.com/@LennysPodcast) · [Sequoia Capital](https://www.youtube.com/@SequoiaCapital) · [a16z](https://www.youtube.com/@a16z) · [Lex Fridman](https://www.youtube.com/@lexfridman) · [Ryan Peterman](https://www.youtube.com/@RyanLPeterman) · [LangChain](https://www.youtube.com/@LangChain)
<!-- ROSTER:YT:END -->

</details>

<details>
<summary><strong>起始技术博客 — 14 个精选 RSS/Atom 信源（点击展开）</strong></summary>

<!-- ROSTER:BLOG:START -->
[Anthropic Engineering](https://www.anthropic.com/engineering) · [Hugging Face Blog](https://huggingface.co/blog) · [LangChain Blog](https://www.langchain.com/blog) · [Andrej Karpathy](https://karpathy.bearblog.dev/) · [Boris Cherny](https://borischerny.com/) · [Lilian Weng (Lil'Log)](https://lilianweng.github.io/) · [Simon Willison](https://simonwillison.net/) · [Sebastian Raschka (Ahead of AI)](https://magazine.sebastianraschka.com/) · [Nathan Lambert (Interconnects)](https://www.interconnects.ai/) · [Chip Huyen](https://huyenchip.com/blog/) · [Eugene Yan](https://eugeneyan.com/) · [Hamel Husain](https://hamel.dev/) · [Armin Ronacher (Lucumr)](https://lucumr.pocoo.org/) · [Mitchell Hashimoto](https://mitchellh.com/writing)
<!-- ROSTER:BLOG:END -->

</details>

---

## 完整技术参考

- **完整 CLI、三层验真机制、BYOK 与无头定时任务**：[`docs/REFERENCE.md`](./docs/REFERENCE.md)
- **Agent 技能、写稿提示词与配置模板**：[`SKILL.md`](./SKILL.md) · [`prompts/`](./prompts/) · [`.env.example`](./.env.example) · [`LICENSE`](./LICENSE)
