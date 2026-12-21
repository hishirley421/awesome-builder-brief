# Awesome Builder Brief

[English (README.md)](./README.md)

**零 API Key 即可开箱即用、支持无缝切换 BYOK 的 AI Builder 情报引擎**——把高噪的 X 时间线与长篇技术播客，提炼为经过多层校验、去 AI 腔的**纯标准 Markdown** 简报。

零密钥 60 秒完成安装，直接体验托管滚动信源；随时通过一句话对话接入你自己的 X List、YouTube 频道、输出语言（`en` / `zh` / `bilingual`）、推送频率与投递目的地。

---

## 为什么再造一个 Builder 简报？（Before vs. After）

| 维度 | 常见时间线 / 播客摘要工具 | Awesome Builder Brief |
| :--- | :--- | :--- |
| **X 信号漏斗** | 按时间倒序堆砌短推，不展开 `t.co` 外链、截断 280 字长帖、漏掉 X Article 与评论交锋 | HN 式 4 级讨论漏斗（`likes + 12*replies + 3*retweets + 8*quotes + 180*article`）、批量补全 Note Tweet、完整抓取 X Article（`<=30k` 字）、拼接作者自评长线程、去广告高赞评论与 SSRF 安全校验外链博客 |
| **播客筛选机制** | 不分优劣盲抓字幕或只取固定几档最新一集，甚至把播放量/点赞数直接塞给读者 | **先评分、后抓字幕**：静默每日 RSS 采样 + 1 配额单位批量元数据打分（单频道上限 `PODCAST_PER_CHANNEL_CAP=5`，无全局集数上限）；对读者完全隐藏创作者统计数字 |
| **长内容防幻觉** | 看标题和简介猜内容，或编造不存在的跳转时间戳 | **两步走 + 三层校验闸门**：Step 1 严格基于字幕出概览表与卡片（`<=5` 句摘要 + `3–5` 条常规 / `6–8+` 条深度要点）→ Step 2 按需生成章节跳转 Deep-Nav 长文，经由 `>=90%` 时长覆盖率、`>=60%` 拉丁字母占比、专有名词核查与确定性 `brief verify-yt` 校验 |
| **格式与投递解耦** | 强绑定 Slack/Telegram/飞书 SDK，或无头定时任务只吐出原始 JSON | 全程输出**纯标准 Markdown** 至 `stdout` 或本地归档，核心零内置聊天适配器；可选无 LLM SDK 的 `brief auto`（`AGENT_CMD` 或纯 `requests` REST）+ `delivery.command` 钩子 |

---

## 60 秒零密钥快速上手

将仓库克隆到 Agent 技能目录（如 `~/.claude/skills/awesome-builder-brief` 或任意工作区），并在独立 `.venv` 虚拟环境中安装（规避现代 macOS/Linux 系统 Python 的 PEP 668 限制）：

```bash
git clone https://github.com/shirleyisdoingrightthings/awesome-builder-brief.git
cd awesome-builder-brief
python3 -m venv .venv
.venv/bin/pip install -e .
```

*（Windows PowerShell 请使用 `.venv\Scripts\pip install -e .` 与 `.venv\Scripts\brief ...`。）*

无需联网与任何密钥，立即预览三套离线样本输出：

```bash
.venv/bin/brief demo x
.venv/bin/brief demo podcast-week
.venv/bin/brief demo yt
.venv/bin/brief doctor --online
```

随后让你的编程 Agent（Claude Code、Codex、Cursor、OpenClaw 或 Antigravity）读取 `SKILL.md` 即可开始对话式配置与运行；也可以直接用命令行拉取中央滚动信源上下文：

```bash
.venv/bin/brief prepare-x --out /tmp/x_payload.json
.venv/bin/brief prepare-podcast-week --out /tmp/podcast_payload.json
```

**不绑架任何投递平台：** 本项目只生成标准 Markdown。你可以选择直接对话展示（`in_chat`）、本地归档（`local_file`）、OpenClaw（`openclaw`）、MCP 引导工作流（`mcp_guided`）或自定义命令管道（`custom_command` / `delivery.command`）。

---

## 起始信源（仅供灵感参考 — 信源完全归你所有）

开箱内置一套精选公开起始列表，方便第一天零配置直接体验高密度技术简报；你随时可以替换自己的 X List、增删 YouTube 频道、扩充 `guest_watchlist` 或切换到任意垂直技术领域。

### 起始 X List

<!-- ROSTER:X:START -->
Starter X List: [https://x.com/i/lists/2122626655709729074](https://x.com/i/lists/2122626655709729074) (80 builders)

[Tibo](https://x.com/thsottiaux) · [SemiAnalysis](https://x.com/SemiAnalysis_) · [Artificial Analysis](https://x.com/ArtificialAnlys) · [Unsloth AI](https://x.com/UnslothAI) · [METR](https://x.com/METR_Evals) · [Woosuk Kwon](https://x.com/woosuk_k) · [Noam Shazeer](https://x.com/NoamShazeer) · [Zach Lloyd](https://x.com/zachlloydtweets) · [Alex Albert](https://x.com/alexalbert__) · [Aman Sanger](https://x.com/amanrsanger) · [Hyung Won Chung](https://x.com/hwchung27) · [Jason Wei](https://x.com/_jasonwei) · [Emil Kowalski](https://x.com/emilkowalski) · [Philipp Schmid](https://x.com/_philschmid) · [Geoffrey Hinton](https://x.com/geoffreyhinton) · [Sergey Levine](https://x.com/svlevine) · [cat](https://x.com/_catwu) · [Sholto Douglas](https://x.com/_sholtodouglas) · [Lianmin Zheng](https://x.com/lm_zheng) · [Jeff Dean](https://x.com/JeffDean) · [DAIR.AI](https://x.com/dair_ai) · [Dario Amodei](https://x.com/DarioAmodei) · [Noam Brown](https://x.com/polynoamial) · [Mihail Eric](https://x.com/mihail_eric) · [Aravind Srinivas](https://x.com/AravSrinivas) · [Amanda Askell](https://x.com/AmandaAskell) · [Junyang Lin](https://x.com/JustinLin610) · [Oriol Vinyals](https://x.com/OriolVinyalsML) · [Craig Weiss](https://x.com/craigweiss) · [Georgi Gerganov](https://x.com/ggerganov) · [Brett Adcock](https://x.com/adcock_brett) · [Nathan Lambert](https://x.com/natolambert) · [hardmaru](https://x.com/hardmaru) · [lauren](https://x.com/poteto) · [Michael Truell](https://x.com/mntruell) · [Harrison Chase](https://x.com/hwchase17) · [Chelsea Finn](https://x.com/chelseabfinn) · [Trenton Bricken](https://x.com/TrentonBricken) · [Ilya Sutskever](https://x.com/ilyasut) · [Demis Hassabis](https://x.com/demishassabis) · [Rowan Cheung](https://x.com/rowancheung) · [Stratechery](https://x.com/stratechery) · [Jim Fan](https://x.com/DrJimFan) · [Sebastian Raschka](https://x.com/rasbt) · [Hamel Husain](https://x.com/HamelHusain) · [Alexandr Wang](https://x.com/alexandr_wang) · [Tri Dao](https://x.com/tri_dao) · [Jerry Liu](https://x.com/jerryjliu0) · [Thariq](https://x.com/trq212) · [Matt Pocock (will be back 1st Jan)](https://x.com/mattpocockuk) · [Logan Kilpatrick](https://x.com/OfficialLoganK) · [Josh Woodward](https://x.com/joshwoodward) · [clem 🤗](https://x.com/ClementDelangue) · [Mira Murati](https://x.com/miramurati) · [Amjad Masad](https://x.com/amasad) · [Boris Cherny](https://x.com/bcherny) · [Fei-Fei Li](https://x.com/drfeifei) · [Lilian Weng](https://x.com/lilianweng) · [Anton Osika](https://x.com/antonosika) · [Julian Lehr](https://x.com/julianlehr) · [Soumith Chintala](https://x.com/soumithchintala) · [François Chollet](https://x.com/fchollet) · [Yann LeCun](https://x.com/ylecun) · [Ethan Mollick](https://x.com/emollick) · [Addy Osmani](https://x.com/addyosmani) · [Eugene Yan](https://x.com/eugeneyan) · [Andrej Karpathy](https://x.com/karpathy) · [swyx](https://x.com/swyx) · [Gergely Orosz](https://x.com/GergelyOrosz) · [Felix Rieseberg](https://x.com/felixrieseberg) · [Peter Steinberger](https://x.com/steipete) · [Ryo Lu](https://x.com/ryolu_) · [jason](https://x.com/jxnlco) · [Nan Yu](https://x.com/thenanyu) · [Guillermo Rauch](https://x.com/rauchg) · [Armin Ronacher ⇌](https://x.com/mitsuhiko) · [Mitchell Hashimoto](https://x.com/mitchellh) · [Aaron Levie](https://x.com/levie) · [Simon Willison](https://x.com/simonw) · [Sam Altman](https://x.com/sama)
<!-- ROSTER:X:END -->

### 起始 YouTube 频道（16 个精选频道）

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

> 把你自己的 X List 或 YouTube 频道发给你的 Agent，即可把它改造成你的专属 Robotics / Quant / Systems / Indie Hacking 简报。

---

## 两步走播客工作流与三层校验闸门

1. **Step 1 — 每周/双周精选短名单（`brief prepare-podcast-week`）**：
   - 先运行三阶段「抓字幕前漏斗」（时长下限、`mixed` / `vendor_filtered` 主题过滤、相对爆发度 + 互动密度 + 嘉宾关注表打分、`PODCAST_PER_CHANNEL_CAP = 5`、不设全局总集数上限）。
   - 仅对入围期数在本地住宅 IP 拉取免费字幕，并在构造上下文前剔除所有创作者运营数据（`views`、`likes`、`comments`、`score`、`channel_baseline`、`true_velocity`）。
   - 输出紧凑总览表与分段卡片（`<= 5` 句字幕实锤摘要；`< 60 分钟` 输出 `3–5` 条要点，`>= 60 分钟` 深度长谈自适应扩展到 `6–8+` 条要点）。
2. **Step 2 — 按需生成可校验 Deep-Nav 导读长文（`brief fetch-yt` + `brief verify-yt`）**：
   - 直接回复 Step 1 编号（复用本地字幕缓存，零额外网络请求），或粘贴**任意** YouTube 链接。
   - 生成结构化技术导读（**直链标题 → 嘉宾与背景 → 核心结论 → `[MM:SS](https://youtu.be/<VID>?t=<S>)` 章节导航精讲**），并受三层校验闸门保护：
     - **Layer 1（确定性输入完整性）：** 字幕覆盖视频总时长 `>= 90%`，英文轨道前 2,000 字符拉丁字母占比 `>= 60%`（优先免费 `youtube-transcript-api`，失败时可选 `youtube-transcript.io` 兜底）。
     - **Layer 2（提示词核查自检）：** 所有事实严格回溯字幕切片、对照标题/简介修正 ASR 专有名词拼写、严格区分主持人提问与嘉宾观点、执行 AI 套话黑名单（见 [prompts/podcast-deep-nav.md](./prompts/podcast-deep-nav.md)）。
     - **Layer 3（`brief verify-yt` 确定性校验）：** 零 Token Python 校验器逐行核对 `video_id`、`[MM:SS]` 与 `?t=<S>` 秒数完全一致、`0 <= S < duration_seconds`、章节时间戳严格单调递增、至少 3 个有效章节链接且无占位符。

需要完整逐字稿或带图解的长篇出版级输出，可移步配套项目：[`youtube-transcript-scraper-and-summary`](https://github.com/shirleyisdoingrightthings/youtube-transcript-scraper-and-summary)。

---

## 零密钥中央信源 vs. 私有 BYOK 与无头定时任务

| 模式 | 所需密钥 | 数据来源 | 适用场景 |
| :--- | :--- | :--- | :--- |
| **零密钥首日模式（`central_feed`）** | 无需密钥（`$0`） | 托管维护的独立孤儿分支 `feeds`（`feed-x.json`、`feed-x-weekly.json`、`feed-podcasts-pool.json`）+ 本地免费 YouTube 字幕 | 60 秒即装即用，使用起始 X List 与 16 个起始播客频道（支持禁用/加权过滤） |
| **私有 BYOK 模式（`byok` / `--live`）** | `SOCIALDATA_API_KEY`（低成本首选，约 `$3–4/月`）或 `X_BEARER_TOKEN`（官方 X API v2）用于自定义 X List / 实时抓取（可选 `X_API_PROVIDER`；旧版 `TWITTERAPI_IO_KEY` 已于 2026 年 12 月停服，仅保留给自定义兼容镜像），可选 `YOUTUBE_DATA_API_KEY`（1 配额批量元数据；缺省自动礼貌回退网页抓取），可选 `YOUTUBE_TRANSCRIPT_API_KEY` | 直连 SocialData / 官方 X API v2（或兼容镜像）、本地 YouTube RSS + SQLite（`podcast_radar.db`） | 自定义 X List、添加个人 YouTube 频道、完全私有化抓取 |

### 无头定时自动出稿（`brief draft` 与 `brief auto`）

在 `crontab`、`launchd` 或 CI 等无交互会话环境下，`brief auto` 无需任何 LLM SDK，即可产出完整 Markdown 并完成投递：

- **后端 A（`AGENT_CMD`）：** 将完整提示词通过标准输入或 `{prompt}` 占位符交给本地 CLI 订阅工具（如 `AGENT_CMD="claude -p"`）。
- **后端 B（纯 `requests` REST）：** 配置 `LLM_API_KEY` 与可选 `LLM_PROVIDER`（`openai` | `gemini` | `anthropic`）、`LLM_BASE_URL`、`LLM_MODEL`。
- **投递钩子（`delivery.command`）：** 在 `~/.awesome-builder-brief/config.json` 中配置 `delivery.mode = "local_file"` 和/或 `delivery.command`（通过 `stdin` 接收 Markdown，并附带 `BRIEF_KIND`、`BRIEF_TARGET_ID` 与 `BRIEF_FILE` 环境变量）。对于 `x` 简报，`brief auto` 仅在投递钩子返回 `0` 后才写入 `record-x` 去重状态。

全部环境变量与配置字段见 [./.env.example](./.env.example) 与 [./config/config-schema.json](./config/config-schema.json)。

---

## `brief` 精简 CLI 命令速查

| 命令 | 用途 |
| :--- | :--- |
| `brief prepare-x [--live] [--window daily\|weekly] [--out FILE]` | 拉取 X 上下文（中央信源或 BYOK，对已播去重状态严格只读）并解析提示词 |
| `brief record-x <draft.md> [--archive]` | 成稿后提交状态：记录已发布 URL（7 天）与话题标题（5 天），可选本地归档 |
| `brief poll-podcasts` | 轻量本地 RSS 轮询（`0` API Key、`0` LLM Token），更新 `podcast_radar.db` |
| `brief prepare-podcast-week [--live] [--days 7\|14] [--out FILE]` | 运行 Stage-2 打分漏斗、缓存 Stage-3 字幕、剥离运营统计并输出 JSON |
| `brief fetch-yt <youtube_url> [--prefer-free\|--prefer-paid] [--out FILE]` | 拉取单期视频校验字幕、官方章节与时间戳分段切片 |
| `brief verify-yt <draft.md> --meta <fetch.json>` | Deep-Nav 导读第 3 层确定性时间戳、边界与链接校验 |
| `brief draft --kind <x\|podcast-week\|yt> --input <json> [--out FILE]` | 通过 `AGENT_CMD` 或纯 `requests` REST 无头生成 Markdown |
| `brief auto <x\|podcast-week\|yt> [--url URL] [--live]` | 端到端无头定时入口（`prepare` → `draft` → `verify-yt`/`record-x` → `delivery.command`） |
| `brief resolve-channel <@handle ...>` | 将 YouTube `@handle` 或频道链接解析为 `UC...` Channel ID |
| `brief sync-roster [--list-id ID] [--members-json FILE]` | 同步更新中英文 README 标记块内的 X List 与 YouTube 起始名单 |
| `brief feed-build --out-dir DIR [--prev-feeds-dir DIR] [--state-in FILE] [--allow-partial-x] [--summary-out FILE]` | 仓库维护者 GitHub Actions 中央滚动信源构建命令（`--allow-partial-x` 可将 X 故障与 YouTube 播客池解耦） |
| `brief demo [x\|podcast-week\|yt]` | 打印内置离线示例简报（零网络、零密钥） |
| `brief doctor [--online]` | 检查 Python 版本、配置文件合法性、时区、可选密钥与连通性 |

---

## 提示词、样本与配置文件索引

- **写稿提示词（支持在 `~/.awesome-builder-brief/prompts/` 下按同名覆盖）：**
  [x-digest.md](./prompts/x-digest.md) · [podcast-weekly.md](./prompts/podcast-weekly.md) · [podcast-deep-nav.md](./prompts/podcast-deep-nav.md) · [translate.md](./prompts/translate.md)
- **离线演示样本：**
  [sample-x-digest.md](./samples/sample-x-digest.md) · [sample-podcast-weekly.md](./samples/sample-podcast-weekly.md) · [sample-podcast-deep-nav.md](./samples/sample-podcast-deep-nav.md)
- **配置与工程规范：**
  [starter-sources.json](./config/starter-sources.json) · [config-schema.json](./config/config-schema.json) · [.env.example](./.env.example) · [CLAUDE.md](./CLAUDE.md) · [AGENTS.md](./AGENTS.md) · [LICENSE](./LICENSE)
