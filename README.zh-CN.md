# Awesome Builder Brief

[![CI](https://github.com/hishirley421/awesome-builder-brief/actions/workflows/ci.yml/badge.svg)](https://github.com/hishirley421/awesome-builder-brief/actions/workflows/ci.yml)
[![Central Feeds](https://github.com/hishirley421/awesome-builder-brief/actions/workflows/generate-feeds.yml/badge.svg)](https://github.com/hishirley421/awesome-builder-brief/actions/workflows/generate-feeds.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-3776AB.svg)](https://www.python.org/)

[English](./README.md) | **简体中文**

**可运行的 AI Agent Skill 与零密钥命令行工具**—— 关注 80 位前沿 AI Builder X 账号，17 个精选 YouTube 频道和 14 个 RSS 源。将嘈杂的 X 动态时间线、多小时技术播客、工程博客、GitHub 热门趋势和 Hacker News 转换为经过验证且去 AI 味的 Markdown 简报。

| 模式 | 你将收到什么 | 深度与验真保障 |
| :--- | :--- | :--- |
| **1&nbsp;·&nbsp;X&nbsp;深度讨论** | 80 位一线 Builder 的高信噪比讨论（每日/每周） | 完整长帖、X Article 长文、自串 Thread、外链博客与高赞热评 |
| **2&nbsp;·&nbsp;播客雷达** | 每周精选清单 + 按需点播单集章节导读 | 零运营噪音；3 层确定性校验 `[MM:SS]` 精准跳转链接 |
| **3&nbsp;·&nbsp;开发者博客** | 14 个一线实验室与独立 Builder RSS 周报 | 实验室 PR 双层过滤、遇付费墙如实告知、可选 [`/socratic-tutor`](https://github.com/janestreet/agent_skills/tree/main/socratic-tutor) |
| **4&nbsp;·&nbsp;GitHub&nbsp;&amp;&nbsp;HN** | 每日/每周 GitHub 飙升新星 + HN 热榜 Top 8 | 30 天已播去重、README 摘录与带署名的 HN 实战评论 |

> **首日 0 API Key 开箱（`$0`）· 随时切换私有信源（BYOK）** — 直连托管公共源，自由选英/中/双语；随时换成你自己的 X List、YouTube 频道、博客 RSS、写稿风格或推送渠道（对话内、Obsidian、Telegram、邮件、飞书、Slack、Discord）。

---

## 真实成品预览

基于真实信源生成的完整成稿（点击任意封面即可打开高清原图）：

<table>
<tr>
  <td align="center" width="33%" valign="top">
    <a href="https://github.com/hishirley421/awesome-builder-brief/releases/download/assets-v1/sample-x-digest-zh.webp"><img src="https://github.com/hishirley421/awesome-builder-brief/releases/download/assets-v1/sample-x-digest-zh-thumb.webp" alt="X 深度讨论" width="260"></a>
    <br><sub><b>X 深度讨论</b> · 模式一</sub>
    <br><sub>完整长帖、长文与高赞热评</sub>
  </td>
  <td align="center" width="33%" valign="top">
    <a href="https://github.com/hishirley421/awesome-builder-brief/releases/download/assets-v1/sample-podcast-weekly-zh.webp"><img src="https://github.com/hishirley421/awesome-builder-brief/releases/download/assets-v1/sample-podcast-weekly-zh-thumb.webp" alt="每周播客精选" width="260"></a>
    <br><sub><b>每周播客精选</b> · 模式二 Step 1</sub>
    <br><sub>每周精选播客清单</sub>
  </td>
  <td align="center" width="33%" valign="top">
    <a href="https://github.com/hishirley421/awesome-builder-brief/releases/download/assets-v1/sample-podcast-deep-nav-zh.webp"><img src="https://github.com/hishirley421/awesome-builder-brief/releases/download/assets-v1/sample-podcast-deep-nav-zh-thumb.webp" alt="单集时间戳导读" width="260"></a>
    <br><sub><b>单集时间戳导读</b> · 模式二 Step 2</sub>
    <br><sub>精准可跳转章节时间戳</sub>
  </td>
</tr>
<tr>
  <td align="center" width="33%" valign="top">
    <a href="https://github.com/hishirley421/awesome-builder-brief/releases/download/assets-v1/sample-blog-weekly-zh.webp"><img src="https://github.com/hishirley421/awesome-builder-brief/releases/download/assets-v1/sample-blog-weekly-zh-thumb.webp" alt="每周博客精选" width="260"></a>
    <br><sub><b>每周博客精选</b> · 模式三 Step 1</sub>
    <br><sub>14 个一线实验室与独立博客</sub>
  </td>
  <td align="center" width="33%" valign="top">
    <a href="https://github.com/hishirley421/awesome-builder-brief/releases/download/assets-v1/sample-blog-deep-dive-zh.webp"><img src="https://github.com/hishirley421/awesome-builder-brief/releases/download/assets-v1/sample-blog-deep-dive-zh-thumb.webp" alt="博客原文精读" width="260"></a>
    <br><sub><b>博客原文精读</b> · 模式三 Step 2</sub>
    <br><sub>全文技术拆解，可选 /socratic-tutor</sub>
  </td>
  <td align="center" width="33%" valign="top">
    <a href="https://github.com/hishirley421/awesome-builder-brief/releases/download/assets-v1/sample-gh-hn-zh.webp"><img src="https://github.com/hishirley421/awesome-builder-brief/releases/download/assets-v1/sample-gh-hn-zh-thumb.webp" alt="GitHub Trending 与 Hacker News" width="260"></a>
    <br><sub><b>GitHub &amp; HN</b> · 模式四</sub>
    <br><sub>飙升新星与热榜实战评论</sub>
  </td>
</tr>
</table>

- **原始 Markdown 示例**：[早报汇总](./samples/sample-morning-brief.zh-CN.md) · [X 深度讨论](./samples/sample-x-digest.zh-CN.md) · [每周播客精选](./samples/sample-podcast-weekly.zh-CN.md) · [单集时间戳导读](./samples/sample-podcast-deep-nav.zh-CN.md) · [每周博客精选](./samples/sample-blog-weekly.zh-CN.md) · [博客原文精读](./samples/sample-blog-deep-dive.zh-CN.md) · [GitHub & Hacker News](./samples/sample-gh-hn.zh-CN.md)
- **推荐组合搭配的开源 Skill 与致谢**：
  - **高清纸张长图导出**：上方成品长图视觉灵感源自 Tw93 开源的 [`kami`](https://github.com/tw93/kami) 技能——按需安装 [`kami`](https://github.com/tw93/kami) 即可将任意 Markdown 简报渲染为可分享的高清纸张长图。
  - **Step 2 苏格拉底精学**：安装 Jane Street 开源技能 [`socratic-tutor`](https://github.com/janestreet/agent_skills/tree/main/socratic-tutor) 后，可在任意博客原文精读后直接调用 `/socratic-tutor`，进入摸底诊断、0–5 级技能图谱与逐题追问。
  - **CLI 像素吉祥物**：命令行内的 **Wall Breaker（破墙者）** 像素吉祥物与进度速率联动动画灵感致敬 [RunCat RunnerGallery](https://runcat-dev.github.io/RunnerGallery/) 上的 `总钻风 / custsly`（Apache-2.0）。
- **需要完整逐字稿或图文出版级长文？** 查看配套仓库：[`youtube-transcript-scraper-and-summary`](https://github.com/hishirley421/youtube-transcript-scraper-and-summary)。

---

## 60 秒零密钥冷启动

### 方式 A — 一键安装为 AI Agent Skill（推荐）

支持 **Claude Code、Codex、Cursor、Antigravity 与 OpenClaw**：

```bash
npx skills add hishirley421/awesome-builder-brief
```

安装后只需对你的 Agent 说一句话：

```text
帮我配置 Awesome Builder Brief，先跑一份今天的中文简报。
```

*（不用 `npx` 也可以：直接把这句话发给 Agent——`帮我安装 https://github.com/hishirley421/awesome-builder-brief 技能，阅读 SKILL.md 并帮我跑通第一份中文简报`，`SKILL.md` 会自动创建独立 `.venv`，无需手动敲环境命令。）*

### 像聊天一样随时调整

装好后无需手改任何配置文件，直接对 Agent 说话即可：

- *「切换成双语模式」* / *「改为每周六早上 10 点更新」*
- *「把 `https://example.com/feed.xml` 加到我的博客清单」* 或 *「换成我自己的 X List」*
- *「深度拆解 `#2`」*（或直接粘贴**任意** YouTube 链接 / 英文技术博客链接）
- *「配置每天 09:00 自动推到 Telegram / 飞书 / 邮件 / Slack / Obsidian」* —— 零依赖即插即用脚本见 [`docs/DELIVERY_RECIPES.md`](./docs/DELIVERY_RECIPES.md)

### 方式 B — 本地 CLI 体验（3 行命令，0 密钥）

<p align="center">
  <img src="https://github.com/hishirley421/awesome-builder-brief/releases/download/assets-v1/cli-terminal-preview.webp" alt="Awesome Builder Brief CLI 终端界面与 Wall Breaker 破墙者进度条" width="760">
</p>

```bash
git clone https://github.com/hishirley421/awesome-builder-brief.git
cd awesome-builder-brief && python3 -m venv .venv && .venv/bin/pip install -e .
.venv/bin/brief && .venv/bin/brief morning --demo && .venv/bin/brief doctor --online
```

| 命令 | 用途 |
| :--- | :--- |
| `brief morning [scope]` | 运行、`--prepare`、`--record` 或 `--demo` 预览统一早报（或指定 `x` / `gh-hn` / `blog` / `podcast`） |
| `brief deep [<url_or_id>]` | 自动识别 YouTube 视频或技术博客 URL 生成深度导读（`--prepare`、`--verify`、`--demo`） |
| `brief source <action>` | `add`、`mute`（`--unmute`）、`resolve` `@handle` 或 `poll` 自定义 YouTube 频道与 RSS/Atom 博客 |
| `brief config <show\|set>` | 查看终端面板配置（或 `--json`），或按 Schema 安全更新配置项 |
| `brief doctor [--online]` | 检查 Python 环境、配置文件、时区、可选密钥与在线公共源 / YouTube 字幕连通性 |

> **零密钥 vs. 定制自己的赛道（BYOK）**：使用默认起始信源（X、YouTube、博客 RSS 与 GitHub & HN）完全免费（`$0`，直读托管 `feeds` 公共源），且博客 RSS 与 GitHub & HN 在本地也可零密钥实时抓取。如需换自己的 X List 实时抓 X，在 `~/.awesome-builder-brief/.env` 填入 `SOCIALDATA_API_KEY`（约 `$3–4/月`）或 `X_BEARER_TOKEN`（自定义 YouTube 频道可选配 `YOUTUBE_DATA_API_KEY`）。

> **中国大陆网络与代理说明**：`brief morning` 直连 GitHub 托管公共源，无需代理即可开箱；仅在使用 `brief deep` 拉取 YouTube 字幕时，国内网络需配置本地代理（`HTTPS_PROXY` / `HTTP_PROXY` 或开启系统 TUN 模式）。如遇拉取异常，运行 `brief doctor --online` 即可一键区分本地代理超时与云主机 IP 限流。

---

## 为什么选择 Awesome Builder Brief？

- **首日 0-Key 开箱（`$0`），随时切换私有信源（BYOK）** — 直读每日更新的托管公共源（支持英 / 中 / 双语），也可随时换成你自己的 X List、YouTube 频道与技术博客 RSS/Atom。
- **真实上下文，而不是浅层标题链接清单** — 完整抓取 X 长文、作者自串、外链博客与高赞热评；把数小时技术播客变成「每周精选清单 + 3 层确定性校验 `[MM:SS]` 章节跳转导读」；双层过滤实验室 PR 噪音，遇付费墙如实标注绝不脑补。
- **确定性工程护栏，而非只靠 Prompt 软约束** — 成稿在推送与写入去重状态前自动经过 URL 白名单核验、反 AI 腔与零运营噪音拦截、以及表格防折行归一化，并由百余项离线单测持续兜底。
- **对话式 Agent 与无人值守自动化双栖** — 在 Claude Code、Codex、Cursor、Antigravity 或 OpenClaw 里一句话运行，也可用 `brief morning` 配合任意 LLM（`AGENT_CMD` 或零 SDK REST）与开箱即用的 Telegram、飞书、邮件、Slack、Discord、Obsidian 钩子定时推送。

---

## 实际工作流

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/architecture-zh-dark.svg">
  <source media="(prefers-color-scheme: light)" srcset="./docs/assets/architecture-zh-light.svg">
  <img alt="Awesome Builder Brief 系统架构图" src="./docs/assets/architecture-zh-light.svg" width="100%">
</picture>

---

## 默认起始信源（仅供灵感参考，随时可换）

> 把你自己的 X List、YouTube 频道或技术博客 RSS 发给你的 Agent，即可一键改造成你的专属简报。

### 初始 X List — 80 位 AI Builder

精选 80 位一线模型研究者、开源维护者与 AI 产品工程师，每日与每周追踪高信噪比技术交锋。

<!-- ROSTER:X:START -->
Starter X List: [https://x.com/i/lists/2122626655709729074](https://x.com/i/lists/2122626655709729074) (80 builders)

[Tibo](https://x.com/thsottiaux) · [SemiAnalysis](https://x.com/SemiAnalysis_) · [Artificial Analysis](https://x.com/ArtificialAnlys) · [Unsloth AI](https://x.com/UnslothAI) · [METR](https://x.com/METR_Evals) · [Woosuk Kwon](https://x.com/woosuk_k) · [Noam Shazeer](https://x.com/NoamShazeer) · [Zach Lloyd](https://x.com/zachlloydtweets) · [Alex Albert](https://x.com/alexalbert__) · [Aman Sanger](https://x.com/amanrsanger) · [Hyung Won Chung](https://x.com/hwchung27) · [Jason Wei](https://x.com/_jasonwei) · [Emil Kowalski](https://x.com/emilkowalski) · [Philipp Schmid](https://x.com/_philschmid) · [Geoffrey Hinton](https://x.com/geoffreyhinton) · [Sergey Levine](https://x.com/svlevine) · [cat](https://x.com/_catwu) · [Sholto Douglas](https://x.com/_sholtodouglas) · [Lianmin Zheng](https://x.com/lm_zheng) · [Jeff Dean](https://x.com/JeffDean) · [DAIR.AI](https://x.com/dair_ai) · [Dario Amodei](https://x.com/DarioAmodei) · [Noam Brown](https://x.com/polynoamial) · [Mihail Eric](https://x.com/mihail_eric) · [Aravind Srinivas](https://x.com/AravSrinivas) · [Amanda Askell](https://x.com/AmandaAskell) · [Junyang Lin](https://x.com/JustinLin610) · [Oriol Vinyals](https://x.com/OriolVinyalsML) · [Craig Weiss](https://x.com/craigweiss) · [Georgi Gerganov](https://x.com/ggerganov) · [Brett Adcock](https://x.com/adcock_brett) · [Nathan Lambert](https://x.com/natolambert) · [hardmaru](https://x.com/hardmaru) · [lauren](https://x.com/poteto) · [Michael Truell](https://x.com/mntruell) · [Harrison Chase](https://x.com/hwchase17) · [Chelsea Finn](https://x.com/chelseabfinn) · [Trenton Bricken](https://x.com/TrentonBricken) · [Ilya Sutskever](https://x.com/ilyasut) · [Demis Hassabis](https://x.com/demishassabis) · [Rowan Cheung](https://x.com/rowancheung) · [Stratechery](https://x.com/stratechery) · [Jim Fan](https://x.com/DrJimFan) · [Sebastian Raschka](https://x.com/rasbt) · [Hamel Husain](https://x.com/HamelHusain) · [Alexandr Wang](https://x.com/alexandr_wang) · [Tri Dao](https://x.com/tri_dao) · [Jerry Liu](https://x.com/jerryjliu0) · [Thariq](https://x.com/trq212) · [Matt Pocock](https://x.com/mattpocockuk) · [Logan Kilpatrick](https://x.com/OfficialLoganK) · [Josh Woodward](https://x.com/joshwoodward) · [clem 🤗](https://x.com/ClementDelangue) · [Mira Murati](https://x.com/miramurati) · [Amjad Masad](https://x.com/amasad) · [Boris Cherny](https://x.com/bcherny) · [Fei-Fei Li](https://x.com/drfeifei) · [Lilian Weng](https://x.com/lilianweng) · [Anton Osika](https://x.com/antonosika) · [Julian Lehr](https://x.com/julianlehr) · [Soumith Chintala](https://x.com/soumithchintala) · [François Chollet](https://x.com/fchollet) · [Yann LeCun](https://x.com/ylecun) · [Ethan Mollick](https://x.com/emollick) · [Addy Osmani](https://x.com/addyosmani) · [Eugene Yan](https://x.com/eugeneyan) · [Andrej Karpathy](https://x.com/karpathy) · [swyx](https://x.com/swyx) · [Gergely Orosz](https://x.com/GergelyOrosz) · [Felix Rieseberg](https://x.com/felixrieseberg) · [Peter Steinberger](https://x.com/steipete) · [Ryo Lu](https://x.com/ryolu_) · [jason](https://x.com/jxnlco) · [Nan Yu](https://x.com/thenanyu) · [Guillermo Rauch](https://x.com/rauchg) · [Armin Ronacher ⇌](https://x.com/mitsuhiko) · [Mitchell Hashimoto](https://x.com/mitchellh) · [Aaron Levie](https://x.com/levie) · [Simon Willison](https://x.com/simonw) · [Sam Altman](https://x.com/sama)
<!-- ROSTER:X:END -->

### 初始 YouTube 频道 — 17 个精选频道

覆盖长篇深度播客、技术大会演讲与一线工程访谈（含 `Syntax`），按频道相对破圈倍率加权筛选。

<!-- ROSTER:YT:START -->
[Dwarkesh Patel](https://www.youtube.com/@dwarkeshpatel) · [Latent Space](https://www.youtube.com/@latentspacepod) · [Cognitive Revolution](https://www.youtube.com/@CognitiveRevolutionPodcast) · [No Priors](https://www.youtube.com/@NoPriorsPodcast) · [Y Combinator](https://www.youtube.com/@ycombinator) · [AI Engineer](https://www.youtube.com/@aiDotEngineer) · [Welch Labs](https://www.youtube.com/@WelchLabs) · [Andrej Karpathy](https://www.youtube.com/@AndrejKarpathy) · [The Pragmatic Engineer](https://www.youtube.com/@pragmaticengineer) · [SemiAnalysis](https://www.youtube.com/@SemiAnalysis) · [Lenny's Podcast](https://www.youtube.com/@LennysPodcast) · [Sequoia Capital](https://www.youtube.com/@SequoiaCapital) · [a16z](https://www.youtube.com/@a16z) · [Lex Fridman](https://www.youtube.com/@lexfridman) · [Ryan Peterman](https://www.youtube.com/@RyanLPeterman) · [LangChain](https://www.youtube.com/@LangChain) · [Syntax](https://www.youtube.com/@syntaxfm)
<!-- ROSTER:YT:END -->

### 初始技术博客 — 14 个精选 RSS/Atom 信源

结合一线工程实验室（双层过滤 PR 公告）与独立实践者长文，聚焦系统架构、评测与 AI 工具链。

<!-- ROSTER:BLOG:START -->
[Anthropic Engineering](https://www.anthropic.com/engineering) · [Hugging Face Blog](https://huggingface.co/blog) · [LangChain Blog](https://www.langchain.com/blog) · [Andrej Karpathy](https://karpathy.bearblog.dev/) · [Boris Cherny](https://borischerny.com/) · [Lilian Weng (Lil'Log)](https://lilianweng.github.io/) · [Simon Willison](https://simonwillison.net/) · [Sebastian Raschka (Ahead of AI)](https://magazine.sebastianraschka.com/) · [Nathan Lambert (Interconnects)](https://www.interconnects.ai/) · [Chip Huyen](https://huyenchip.com/blog/) · [Eugene Yan](https://eugeneyan.com/) · [Hamel Husain](https://hamel.dev/) · [Armin Ronacher (Lucumr)](https://lucumr.pocoo.org/) · [Mitchell Hashimoto](https://mitchellh.com/writing)
<!-- ROSTER:BLOG:END -->

---

## 完整技术参考

- **即插即用推送配方（Telegram、邮件、飞书、Slack、Discord、Obsidian）**：[`docs/DELIVERY_RECIPES.md`](./docs/DELIVERY_RECIPES.md)
- **5 命令 CLI、三层验真机制、BYOK 与无头定时任务**：[`docs/REFERENCE.md`](./docs/REFERENCE.md)
- **参与贡献、模块结构与离线校验门禁**：[`CONTRIBUTING.md`](./CONTRIBUTING.md)
- **Agent 技能、写稿提示词与配置模板**：[`SKILL.md`](./SKILL.md) · [`prompts/`](./prompts/) · [`.env.example`](./.env.example) · [`LICENSE`](./LICENSE)
