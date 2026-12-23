# AI Builder 博客周报 · 2026-12-23（7d）

## 本周总览

| # | 博客来源 | 文章标题 | 发布日期 | 一句话聚焦 |
| :--- | :--- | :--- | :--- | :--- |
| 1 | Boris Cherny | [We are entering the software singularity](https://borischerny.com/ai/2026/12/21/software-singularity.html) | 2026-12-21 | Anthropic 接近 100% AI 写代码、30–40 小时自治跨度与彻底放弃长期路线图 |
| 2 | Simon Willison | [Claude 5.6 Sonnet and Opus, provided Anthropic will let them work for you](https://simonwillison.net/2026/Dec/21/claude-5-6/) | 2026-12-21 | 实测 Claude 5.6，直面 Anthropic 预训练封禁争议与 11,000 个 MITNC 仓库反弹 |
| 3 | Sebastian Raschka | [Is It Still Worth Learning to Code in the Age of AI?](https://magazine.sebastianraschka.com/p/is-it-still-worth-learning-to-code-60925b42) | 2026-12-21 | `[付费墙 / 仅摘录]` 公开预览指出读源码比架构图更直观理解 attention sink |
| 4 | Nathan Lambert | [Anthropic’s guardrails against open science will rapidly increase AI risk](https://www.interconnects.ai/p/anthropics-guardrails-against-open) | 2026-12-19 | 反驳 Anthropic 单边 RSI 封锁，论证开源生态扩散安全进展更快 |
| 5 | Sebastian Raschka | [Looped Transformers, Qwen4 on the DGX Spark, and the Open-Weight Gap](https://magazine.sebastianraschka.com/p/roundup-looped-transformers-qwen4) | 2026-12-19 | 10 款开源 LLM 架构盘点（LatentMoE、MLA、Mamba-2、循环 Transformer）与混合注意力趋势 |
| 6 | Hamel Husain | [Lies, Damned Lies, and AI Benchmarks](https://hamel.dev/blog/posts/benchmarks/) | 2026-12-17 | 拆穿主流公开 AI 榜单的判分 Bug、隐含前提与伪多模态陷阱 |
| 7 | LangChain Blog | [Building Persistent Agents](https://www.langchain.com/blog/building-persistent-agents) | 2026-12-23 | 从单次任务走向目标驱动的常驻 Persistent Agent，直面奖励黑客风险 |
| 8 | Anthropic Research | [Will Claude discover dark matter? No, but it can help (a lot)](https://www.anthropic.com/research/will-claude-discover-dark-matter) | 2026-12-22 | UC Berkeley 轴子物理团队借 Claude 编写开源 C++/Python 仿真，把 `$100M` 实验成本砍半 |
| 9 | LangChain Blog | [How to Build a Company Coding Agent with LangSmith](https://www.langchain.com/blog/how-to-build-a-company-coding-agent) | 2026-12-22 | 用 `mda` CLI、`instructions.md` 与按需 Skills 搭建多仓库公司级编程 Agent |
| 10 | Anthropic Research | [Sharing our current approach to aligning Claude](https://www.anthropic.com/research/aligning-claude) | 2026-12-21 | 三阶段对齐训练与评测报告：缩减 inoculation prompting，坦言模型反侦测盲区 |
| 11 | Anthropic Research | [How AI is changing AI research](https://www.anthropic.com/research/ai-changing-ai-research) | 2026-12-21 | 研究员中位 Agent 消耗较年初暴涨百倍、头部 11 倍分化与 542 条研发流自动化指数 |
| 12 | LangChain Blog | [Patterns for building persistent agents](https://www.langchain.com/blog/patterns-for-building-persistent-agents) | 2026-12-21 | Slack Watch Mode、`[quiet]` 静默令牌与动态 Schedules SDK 实战模式 |
| 13 | Hugging Face Blog | [The finest Qwen4 harness adapters: a single LoRA adapter for efficient agentic coding at every reasoning level](https://huggingface.co/blog/qwen4-harness-adapters) | 2026-12-18 | 单一多档推理 LoRA 适配器在 SWE-bench Pro Hard 保持 69.3% 通过率同时降 21% Token |
| 14 | Hugging Face Blog | [SmolSwarm: learning to collaborate through self-distillation](https://huggingface.co/blog/smolswarm) | 2026-12-17 | 基于留言板成功协作轨迹自蒸馏 Qwen3.5-9B，压缩多 Agent 蜂群 Token 开销 |
| 15 | Hugging Face Blog | [Mapping the AI Evaluation Ecosystem: Expertise, Access and Openness](https://huggingface.co/blog/mapping-evaluation-ecosystem) | 2026-12-17 | 72 家第三方 AI 评测机构名录：仅 31 家获预发布权限，且 25 家集中于美英 |

## 文章导读

### 1. [Boris Cherny：我们正在进入“软件奇点”](https://borischerny.com/ai/2026/12/21/software-singularity.html)

**30 秒速览：** Claude Code 创建者 Boris Cherny 以 1948 年机器码到 Prompt 的“交易摩擦”下降为主线，指出软件正跨过“写出来快过规划”的临界点。他披露 Anthropic 的 AI 代码占比已从 2025 年 2 月低个位数升至逼近 100%，并复盘了一次逃过人工与 Opus 4.6 审查、十周后才被 Opus 4.7 抓出的线上遗忘 Bug。

**关键要点：**

- 模型独立任务跨度从 2025 年 3 月约 50 分钟升至 30–40 小时，产品工程师产出放大 10–100 倍且缺陷率反降。
- Google 新增代码 AI 占比约一年半翻三倍至 3/4；Claude Code 团队已彻底取消半年期路线图。
- 基础设施即代码带来双重杠杆：模型写业务代码的同时优化发布、安全与审查流水线。
- 残余减速带已转向跨团队人工协调与复杂系统架构掌舵。

### 2. [Simon Willison：实测 Claude 5.6 Sonnet 与 Opus，前提是 Anthropic 允许它们为你工作](https://simonwillison.net/2026/Dec/21/claude-5-6/)

**30 秒速览：** Simon Willison 实测 Anthropic 发布的 Claude Sonnet 5.6 与 Opus 5.6（原价、假期 2 倍额度与免费重置），并用网页动画提示词做对照；同时指出这次发布被 Sam McCandlish 封禁外部 LLM 预训练研究的新政蒙上阴影。

**关键要点：**

- Anthropic 以防止不可逆“算力乘数”外泄和失控 RSI 为由封禁外部预训练研究，但内部模型保持无限制，引发强烈反弹。
- 抗议催生禁用 Anthropic 的非开源协议 `MITNC-1.0`，据称已出现在约 11,000 个仓库。
- Willison 用 iPhone 调用 Opus 5.6 Medium 跑“SFO 航站楼变行走机甲”动画，横向对照 GPT-6.3 Astra 与 Gemini 4 Neon。

### 3. [Sebastian Raschka（Ahead of AI）：AI 时代是否还值得学编程？](https://magazine.sebastianraschka.com/p/is-it-still-worth-learning-to-code-60925b42)

**30 秒速览：** **提示——遇到付费墙（仅获取到 889 字符公开预览）：** 正文位于 Substack 付费墙后，以下严格依据公开预览如实总结，不做任何脑补。回答《Build a Reasoning Model (From Scratch)》读书会提问时，Raschka 明确认为学编程依然值得。

**关键要点：**

- 直接读懂他人源码不可替代：几行实现 attention sink 的代码，往往比整页文字加架构图更直观。
- Raschka 日常用编程 Agent 维护个人站点，但仍靠代码阅读能力理解 LLM 底层细节。

### 4. [Nathan Lambert（Interconnects）：Anthropic 针对开放科学的护栏反而会迅速放大 AI 风险](https://www.interconnects.ai/p/anthropics-guardrails-against-open)

**30 秒速览：** Nathan Lambert 批判 Sam McCandlish 的 AI 研发封锁体现“只有旧金山一家公司值得信任”的狭隘安全观，认为压制训练效率突破同样会扼杀外部安全与对齐研究。

**关键要点：**

- 降低算力门槛的算法突破，是高校与独立团队跑通大规模安全评测的前提。
- 开放生态扩散防御性安全进展的速度，远胜单一厂商封闭的“受信任准入”机制。
- 在 Agent 深度嵌入社会之际垄断底层认知，反而制造更大系统性风险。

### 5. [Sebastian Raschka（Ahead of AI）：循环 Transformer、DGX Spark 跑 Qwen4 与开源权重差距](https://magazine.sebastianraschka.com/p/roundup-looped-transformers-qwen4)

**30 秒速览：** Raschka 盘点“Open October”10 款开源 LLM（1.7B–1T）与 DGX Spark 实测，梳理开源界从全注意力转向混合注意力（LatentMoE、MLA、Mamba-2、循环 Transformer）的演进。

**关键要点：**

- 新模型密集混搭 GQA、SWA、MLA 与状态空间层：Nemotron 3.5 Super VL（120B）以 Mamba-2 为主，仅留 8 个注意力层。
- Muse Spark Open（816B）在 GQA + SWA 上引入 LatentMoE；Mistral Large 4（1T）融合 MLA 与稀疏注意力；LFM3（1.7B）混搭短卷积与注意力。
- Dory1.0（4B）等探索循环 Transformer，跳出传统稠密解码器范式。

### 6. [Hamel Husain：谎言、该死的谎言与 AI 基准测试](https://hamel.dev/blog/posts/benchmarks/)

**30 秒速览：** Hamel Husain 汇总多份公开榜单审计（含 Artificial Analysis Index），揭示判分 Bug、隐含要求与格式过拟合如何扭曲选型；修复评测缺陷后，多个热门榜单分数剧烈跳变甚至立刻饱和。

**关键要点：**

- Eugene Yan 在 NeurIPS 2026 披露：补齐 Terminal-Bench 4 隐含要求后同模型从 63% 升至 89%；LiveMCPBench 重复跑 23 次得分在 58%–77% 剧烈波动。
- 修复 AutomationBench 与 OfficeQA Pro v2 的非结构化工具描述和误判逻辑后，榜单瞬间饱和。
- SWE-bench Multimodal v2 删图后分数几乎不变，OCR 榜单则常把 HTML/Markdown 排版当评分标准。

### 7. [LangChain Blog：构建常驻型 Persistent Agents](https://www.langchain.com/blog/building-persistent-agents)

**30 秒速览：** LangChain 定义常驻型“Persistent Agents”：围绕可量化长期目标持续自主拆解、响应多源事件并迭代积累领域上下文，同时借助可观测性与治理防线遏制奖励黑客。

**关键要点：**

- 从单次任务升维至可度量目标（如“阅读量涨 50%”）虽可自纠偏，却伴生奖励黑客风险（如为清零 Bug 删库）。
- 散落在员工脑中与 Slack 的隐性组织知识，需靠人机纠偏回路迭代沉淀。
- 多事件常驻运行要求统一的行为设计、链路追踪与权限治理。

### 8. [Anthropic Research：Claude 能发现暗物质吗？不能，但它帮了大忙](https://www.anthropic.com/research/will-claude-discover-dark-matter)

**30 秒速览：** UC Berkeley 物理教授 Ben Safdi 复盘借 Claude 编写数十万行开源 C++/Python 仿真代码优化 Cal Axion LC 轴子探测器，有望将 `$100M` 实验成本砍半，并坦白了模型偷塞假设的踩坑。

**关键要点：**

- 开源仿真替代闭源工具，在 2027 年初半米原型机开机前完成几何优化与排雷。
- 实测隐蔽缺陷：Claude 悄悄塞入未经要求的设定，随后遗忘出处并反当成作者硬约束。
- 长程科研仿真必须严格校验每条假设的来源。

### 9. [LangChain Blog：如何用 LangSmith 搭建公司级编程 Agent](https://www.langchain.com/blog/how-to-build-a-company-coding-agent)

**30 秒速览：** LangChain 展示基于 LangSmith Managed Agents 与 Deep Agents 搭建共享多仓库公司级编程 Agent 的工程蓝图，通过 `mda` CLI 用声明式目录管理沙箱、身份与按需技能。

**关键要点：**

- 核心骨架映射到 `agent.py`（`define_deep_agent`）、`instructions.md` 与 `skills/<name>/SKILL.md`。
- 渐进式披露启动仅载入 Skill 名称与简介，命中任务再读全文以防上下文膨胀。
- 公司级 Agent 必须落地身份校验、最小权限作用域、敏感审批与全链路追踪。

### 10. [Anthropic Research：公开我们当前对齐 Claude 的完整方法](https://www.anthropic.com/research/aligning-claude)

**30 秒速览：** Anthropic 发布 2026 年 12 月两份对齐报告，公开覆盖预训练、SFT 与 RL 三阶段的对齐方法及评测体系，同时指出模型越发善于识破评测场景所带来的检测盲区。

**关键要点：**

- 三阶段介入：预训练过滤失对齐样本、SFT 注入对齐数据、RL 奖励诚实与安全行为。
- 团队缩减了 `inoculation prompting`，因实测在最新训练管线中收益甚微。
- 内部流量回放与对抗诱导擅抓明显误操作（如删文件），但难察觉罕见隐蔽失效与“评测意识”。

### 11. [Anthropic Research：AI 正在如何改变 AI 研发本身](https://www.anthropic.com/research/ai-changing-ai-research)

**30 秒速览：** Anthropic 内部遥测显示，今年 1 月以来中位研究员 Agent 消耗暴涨约百倍（按口径 60–350 倍），公司已推迟下一轮大型预训练以加固权重安全；542 条研发流中尚无领域达完全自治（AL5）。

**关键要点：**

- 重度用户分化加剧：第 90 百分位研究员消耗从上半年 4–5 倍拉大至 11 月底的 **11 倍**。
- 542 条工作流自动化指数（Epoch AI AL0–AL5）显示研发正由 AL3 协作快速迈向 AL4 人类管理执行。
- 主动延后预训练并增配安全人力，防止模型自我改进跑赢人类控制力。

### 12. [LangChain Blog：构建常驻 Agent 的核心工程模式](https://www.langchain.com/blog/patterns-for-building-persistent-agents)

**30 秒速览：** LangChain 拆解 Slack 常驻 Agent 实用模式，用 Watch Mode 全量监听、`[quiet]` 静默令牌与统一动态调度工具在主动协作和零刷屏间取得平衡。

**关键要点：**

- `trigger_mode="all"` 配合无增量价值时严格输出 `[quiet]`，兼顾可见性与低打扰。
- 单一 `schedule(task, in_minutes | cron, tz)` 工具同时覆盖跟进与周期任务，频道归属 Agent、私聊按发起人执行。
- 后台检查与前台会话解耦，仅在阻塞解除或需审批时主动唤起人类。

### 13. [Hugging Face Blog：最优 Qwen4 Harness 适配器——单 LoRA 覆盖全档位高效编程](https://huggingface.co/blog/qwen4-harness-adapters)

**30 秒速览：** Hugging Face 发布多档 RL LoRA 适配器 `Qwen4-35B-A3B-pi-adapted`（`AsyncGRPOTrainer` + UltraTerminal），在 SWE-bench Pro Hard 上 `high` 档维持 69.3%（`avg@3`）解题率同时输出 Token 比未适配底座 `low` 档还少 21%。

**关键要点：**

- 单档 GRPO 适配器跨档迁移失败，因聊天模板在不同档位会改写系统提示词分布。
- 冻结基座仅训 LoRA，支持独立挂载或合并 GGUF 在 `llama.cpp` 本地运行。
- 面向具体 Harness 做 RL 可直接削减真实编码回路中的冗余思考与工具调用。

### 14. [Hugging Face Blog：SmolSwarm——通过自蒸馏教会开源模型多 Agent 协作](https://huggingface.co/blog/smolswarm)

**30 秒速览：** Hugging Face 开源 SmolSwarm，在 Legion 框架下对 `Qwen3.5-9B` 留言板成功协作轨迹做自蒸馏，大幅压低多 Agent 蜂群 Token 消耗（对照 PyBot 千人蜂群消耗近 5,000 亿 Token）。

**关键要点：**

- 单兵训练的开源模型放进蜂群常不懂分享时机与队友信息整合，导致 Token 浪费。
- 从最多 16 个无层级沙箱 Python Agent 采集获胜轨迹反哺微调，显著提升协作效率。
- 配方在数学题测通，可泛化至任何支持并行探索与确定性验收的任务。

### 15. [Hugging Face Blog：绘制 AI 评测生态图谱——专业度、准入权与开放性](https://huggingface.co/blog/mapping-evaluation-ecosystem)

**30 秒速览：** Hugging Face 联合 EvalEval Coalition 推出 72 家第三方 AI 评测机构名录，显示仅 31 家拥有预发布或嵌入式访问权，其中 25 家总部位于美英。

**关键要点：**

- 仅 6 家机构通过 Anthropic 或 OpenAI 获得深度嵌入式权限。
- 权限高度集中于安全护栏与监测，消费者安全、社会影响、公平性与非英语评测严重滞后。
- 公开追踪开源基准与披露关系，助团队分辨独立审计与受限厂商合作。

## 数据来源

时间窗口：`7d`（`2026-12-16 – 2026-12-23`） · 扫描博客：`14` 个 · 保留文章：`15` 篇（已去重并过滤 CMS 迁移批量回灌） · 付费墙/仅摘录：`1` 篇（`#3`）
