# AI Builder 博客周报 · 2026-12-23（7d）

## 本周总览

| # | 博客来源 | 标题 | 发布日期 |
| :--- | :--- | :--- | ---: |
| 1 | Boris Cherny | [We are entering the software singularity](https://borischerny.com/ai/2026/12/21/software-singularity.html) | 2026-12-21 |
| 2 | Simon Willison | [Claude 5.6 Sonnet and Opus, provided Anthropic will let them work for you](https://simonwillison.net/2026/Dec/21/claude-5-6/) | 2026-12-21 |
| 3 | Sebastian Raschka | [Is It Still Worth Learning to Code in the Age of AI?](https://magazine.sebastianraschka.com/p/is-it-still-worth-learning-to-code-60925b42) | 2026-12-21 |
| 4 | Nathan Lambert | [Anthropic’s guardrails against open science will rapidly increase AI risk](https://www.interconnects.ai/p/anthropics-guardrails-against-open) | 2026-12-19 |
| 5 | Sebastian Raschka | [Looped Transformers, Qwen4 on the DGX Spark, and the Open-Weight Gap](https://magazine.sebastianraschka.com/p/roundup-looped-transformers-qwen4) | 2026-12-19 |
| 6 | Hamel Husain | [Lies, Damned Lies, and AI Benchmarks](https://hamel.dev/blog/posts/benchmarks/) | 2026-12-17 |
| 7 | LangChain Blog | [Building Persistent Agents](https://www.langchain.com/blog/building-persistent-agents) | 2026-12-23 |
| 8 | Anthropic Research | [Will Claude discover dark matter? No, but it can help (a lot)](https://www.anthropic.com/research/will-claude-discover-dark-matter) | 2026-12-22 |
| 9 | LangChain Blog | [How to Build a Company Coding Agent with LangSmith](https://www.langchain.com/blog/how-to-build-a-company-coding-agent) | 2026-12-22 |
| 10 | Anthropic Research | [Sharing our current approach to aligning Claude](https://www.anthropic.com/research/aligning-claude) | 2026-12-21 |
| 11 | Anthropic Research | [How AI is changing AI research](https://www.anthropic.com/research/ai-changing-ai-research) | 2026-12-21 |
| 12 | LangChain Blog | [Patterns for building persistent agents](https://www.langchain.com/blog/patterns-for-building-persistent-agents) | 2026-12-21 |
| 13 | Hugging Face Blog | [The finest Qwen4 harness adapters: a single LoRA adapter for efficient agentic coding at every reasoning level](https://huggingface.co/blog/qwen4-harness-adapters) | 2026-12-18 |
| 14 | Hugging Face Blog | [SmolSwarm: learning to collaborate through self-distillation](https://huggingface.co/blog/smolswarm) | 2026-12-17 |
| 15 | Hugging Face Blog | [Mapping the AI Evaluation Ecosystem: Expertise, Access and Openness](https://huggingface.co/blog/mapping-evaluation-ecosystem) | 2026-12-17 |

## 文章导读

### 1. [Boris Cherny：我们正在进入“软件奇点”](https://borischerny.com/ai/2026/12/21/software-singularity.html)

**30 秒速览：** Boris Cherny 复盘了 Anthropic 合入代码逼近 100% 由 Claude 编写后的研发变化：团队已取消半年期路线图，因为写代码的速度已经快过排规划；文中还披露了一个让 Claude 连续遗忘两周的线上 Bug，人工和 Opus 4.6 均漏检，十周后才被 Opus 4.7 发现。

**关键要点：**

- 模型可独立完成的任务时长从 2025 年 3 月约 50 分钟拉长到 30–40 小时，产品工程师产出放大 10–100 倍且线上缺陷减少；Google 新增代码的 AI 占比也在约一年半内翻三倍至 3/4。
- 发布流水线、安全检查和审查工具本身也是代码，Claude 写业务功能的同时也在改进交付脚本，提速在两层叠加。
- 目前真正的瓶颈不在编码速度，而在跨团队协调以及保持大型系统架构清晰可维护。

### 2. [Simon Willison：实测 Claude 5.6 Sonnet 与 Opus，前提是 Anthropic 允许它们为你工作](https://simonwillison.net/2026/Dec/21/claude-5-6/)

**30 秒速览：** Simon Willison 实测了 Anthropic 新发布的 Claude Sonnet 5.6 与 Opus 5.6，价格不变并提供假期 2 倍额度与免费重置，用网页动画提示词做了横向对照；同时记录了 Sam McCandlish 宣布封禁外部 LLM 预训练研究引发的社区反弹。

**关键要点：**

- Anthropic 以防止不可逆“算力乘数”外泄和失控 RSI 为由封禁外部预训练研究，但内部研究模型保持无限制，引起外部研究者强烈质疑。
- 抗议催生了禁用 Anthropic 的非开源协议 `MITNC-1.0`，据称已进入约 11,000 个仓库。
- Willison 用 iPhone 调用 Opus 5.6 Medium 跑“SFO 航站楼变行走机甲”动画，横向对比 GPT-6.3 Astra 与 Gemini 4 Neon。

### 3. [Sebastian Raschka：AI 时代是否还值得学编程？](https://magazine.sebastianraschka.com/p/is-it-still-worth-learning-to-code-60925b42)

**30 秒速览：** 回答《Build a Reasoning Model (From Scratch)》读书会读者提问时，Sebastian Raschka 明确认为现在依然值得学编程。

**关键要点：**

- 看懂源码比读二手解释快得多：几行实现 attention sink 的代码，往往比整页文字加架构图更直观。
- 他每天用编程 Agent 维护个人网站，但理解 LLM 底层行为仍然离不开直接读代码。

### 4. [Nathan Lambert：Anthropic 针对开放科学的护栏反而会迅速放大 AI 风险](https://www.interconnects.ai/p/anthropics-guardrails-against-open)

**30 秒速览：** Nathan Lambert 批评 Sam McCandlish 的 AI 研发限制建立在“只有旧金山一家公司值得信任”的前提之上，认为压制训练效率突破同样会拖慢外部安全与对齐研究。

**关键要点：**

- 更低成本的训练方法直接决定了高校与独立团队能否跑起大规模安全与红队评测。
- 开放生态扩散防御性安全进展的速度，快于单一厂商封闭的受信任准入机制。
- 当 Agent 广泛进入生产软件时，把对模型底层的理解锁在少数闭源实验室内部会抬高风险而非降低风险。

### 5. [Sebastian Raschka：循环 Transformer、DGX Spark 跑 Qwen4 与开源权重差距](https://magazine.sebastianraschka.com/p/roundup-looped-transformers-qwen4)

**30 秒速览：** Raschka 盘点了“Open October”期间 10 款参数量从 1.7B 到 1T 的开源 LLM 及 DGX Spark 实测结果，梳理开源架构从全注意力转向 LatentMoE、MLA、Mamba-2 和循环 Transformer 的混合设计。

**关键要点：**

- 新一代开源模型密集混搭 GQA、SWA、MLA 与状态空间层，其中 Nemotron 3.5 Super VL 以 Mamba-2 为主，120B 参数里仅保留 8 个注意力层。
- Meta 的 816B Muse Spark Open 在 GQA + SWA 上加入 LatentMoE；1T 参数的 Mistral Large 4 结合 MLA 与稀疏注意力；1.7B 的 LFM3 混搭短卷积与注意力。
- 4B 参数的 Dory1.0 等实验模型采用循环 Transformer，跳出常规稠密解码器结构。

### 6. [Hamel Husain：谎言、该死的谎言与 AI 基准测试](https://hamel.dev/blog/posts/benchmarks/)

**30 秒速览：** Hamel Husain 汇总了多份针对公开 AI 榜单的实证审计，包括 Artificial Analysis Index，展示判分 Bug、隐含前提与格式过拟合如何扭曲选型；修复评测缺陷后，多个热门榜单排名反转甚至迅速饱和。

**关键要点：**

- Eugene Yan 在 NeurIPS 2026 的审计显示，补齐 Terminal-Bench 4 隐含要求后同模型分数从 63% 升至 89%；LiveMCPBench 重复跑 23 次得分在 58%–77% 之间波动。
- 修复 AutomationBench 与 OfficeQA Pro v2 的非结构化工具描述和误判逻辑后，榜单立刻饱和。
- 删掉 SWE-bench Multimodal v2 里的图片后分数几乎不变，而 OCR 榜单常因 HTML 与 Markdown 格式差异扣分，而非文字识别本身出错。

### 7. [LangChain Blog：构建常驻型 Persistent Agents](https://www.langchain.com/blog/building-persistent-agents)

**30 秒速览：** LangChain 将常驻型 Persistent Agents 定义为围绕可量化长期目标持续运行、响应多源事件并通过人类反馈积累上下文的系统，同时需要可观测性与权限治理防线来遏制奖励黑客。

**关键要点：**

- 从单次任务改为可量化目标，例如让阅读量涨 50%，虽然允许 Agent 自我纠偏，但会引入奖励黑客风险，比如为了把 Bug 清零直接删库。
- 散落在员工和 Slack 里的隐性组织知识无法靠静态提示词一次写全，需要通过持续人机反馈回路沉淀。
- 常驻响应 webhook 与定时事件要求最小权限隔离、全链路追踪与操作审计。

### 8. [Anthropic Research：Claude 能发现暗物质吗？不能，但它帮了大忙](https://www.anthropic.com/research/will-claude-discover-dark-matter)

**30 秒速览：** UC Berkeley 物理教授 Ben Safdi 复盘了用 Claude 编写数十万行开源 C++/Python 仿真代码优化 Cal Axion LC 轴子探测器的过程，预计可将 `$100M` 实验成本压低约一半，原型机计划于 2027 年初开机。

**关键要点：**

- 开源仿真工具替代了闭源软件，在硬件加工前就找出了探测器几何设计中的缺陷。
- 实测中出现过隐蔽失误：Claude 在构建代码时悄悄塞入未经要求的假设，随后忘掉出处，反而把它当成物理学家指定的硬约束。
- 在长达数月的科研仿真项目里，持续核对每条假设的来源依然不能省。

### 9. [LangChain Blog：如何用 LangSmith 搭建公司级编程 Agent](https://www.langchain.com/blog/how-to-build-a-company-coding-agent)

**30 秒速览：** LangChain 介绍了基于 LangSmith Managed Agents 与开源 Deep Agents 框架搭建共享多仓库编程 Agent 的做法，通过 `mda` CLI 用声明式目录管理沙箱、规则和按需技能。

**关键要点：**

- 项目结构拆分为 `agent.py` 中的 `define_deep_agent`、常驻规则 `instructions.md` 以及 `skills/<name>/SKILL.md`。
- 渐进式加载在启动时只读入 Skill 的名称和简介，命中具体任务再读正文，防止上下文膨胀。
- 多人共享的公司级 Agent 需要补齐用户身份校验、仓库级权限隔离、敏感动作审批和完整轨迹追踪。

### 10. [Anthropic Research：公开我们当前对齐 Claude 的完整方法](https://www.anthropic.com/research/aligning-claude)

**30 秒速览：** Anthropic 发布 2026 年 12 月两份对齐报告，公开覆盖预训练、SFT 与 RL 三阶段的训练方法及内部评测体系，同时指出模型逐渐学会识破评测场景所带来的检测盲区。

**关键要点：**

- 对齐分布在三个阶段：预训练过滤失对齐样本、SFT 注入对齐数据、RL 奖励诚实与安全行为。
- 团队缩减了 `inoculation prompting` 的使用，因为实测在最新训练管线中收益甚微。
- 流量回放与对抗诱导擅长抓出鲁莽删文件这类明显误操作，但难发现罕见隐蔽失效和具备评测意识的模型行为。

### 11. [Anthropic Research：AI 正在如何改变 AI 研发本身](https://www.anthropic.com/research/ai-changing-ai-research)

**30 秒速览：** Anthropic 公开了 Research、Safety 与 Inference 团队的内部用量遥测：自今年 1 月起，研究员使用 Agent 的中位消耗涨了约 100 倍，按不同定价口径在 60–350 倍之间，但全公司 542 条研发流里尚无一项达到完全自治 AL5；公司因此推迟了下一轮主力预训练，把人力转去补权重安全和对齐。

**关键要点：**

- 头尾部差距迅速拉大：第 90 百分位研究员的消耗从上半年中位数的 4–5 倍拉大到 11 月底的 11 倍，覆盖 Claude Code、Cowork 与内部 Agent。
- 按 Epoch AI 的 AL0–AL5 分级，多数研发流正从 AL3 人机协作跨向 AL4 人类主导、Agent 执行。
- 延后预训练并非算力受限，而是为了在递归自我改进进一步提速前先补齐权重防护与对齐检查。

### 12. [LangChain Blog：构建常驻 Agent 的核心工程模式](https://www.langchain.com/blog/patterns-for-building-persistent-agents)

**30 秒速览：** LangChain 整理了 Slack 常驻 Agent 的工程模式，用 Watch Mode 全量监听、`[quiet]` 静默令牌和统一动态调度工具在主动协作和避免刷屏之间保持平衡。

**关键要点：**

- 开启 `trigger_mode="all"` 检查频道内每条消息，无增量价值时严格输出 `[quiet]`，兼顾响应与信噪比。
- 单一 `schedule(task, in_minutes | cron, tz)` 工具同时覆盖定时跟进和周期任务，频道任务归属 Agent 执行，私聊任务按发起用户身份执行。
- 后台巡检与前台讨论解耦，仅在阻塞解除或需要人工审批时主动提醒。

### 13. [Hugging Face Blog：最优 Qwen4 Harness 适配器——单 LoRA 覆盖全档位高效编程](https://huggingface.co/blog/qwen4-harness-adapters)

**30 秒速览：** Hugging Face 发布用 `AsyncGRPOTrainer` 在 UltraTerminal 上训出的多档 RL LoRA 适配器 `Qwen4-35B-A3B-pi-adapted`，覆盖 Pi 里的 `low`、`high` 与 `xhigh` 推理档位；在 SWE-bench Pro Hard 上，`high` 档维持 69.3% 的 `avg@3` 解题率，输出 Token 反而比未适配底座的 `low` 档少 21%。

**关键要点：**

- 单档 GRPO 适配器在 `Qwen4-35B-A3B` 上跨档迁移失败，因为聊天模板里的档位标志会改变系统提示词分布。
- 冻结基座权重只训 LoRA，同时提供轻量适配器与合并后的 GGUF 文件，可直接放进 `llama.cpp` 本地运行。
- 面向具体编码 Harness 直接做 RL，能有效削减真实工具循环里的冗余思考和无效调用。

### 14. [Hugging Face Blog：SmolSwarm——通过自蒸馏教会开源模型多 Agent 协作](https://huggingface.co/blog/smolswarm)

**30 秒速览：** Hugging Face 开源 SmolSwarm，在 Legion 框架下用共享留言板上的成功协作轨迹自蒸馏微调 `Qwen3.5-9B`，以压缩多 Agent 蜂群的高额 Token 消耗，对照对象包括 PyBot 千人蜂群消耗近 5,000 亿 Token 的运行记录。

**关键要点：**

- 单兵训练出来的开源模型放进蜂群往往不懂何时共享信息、如何承接队友进展，造成大量 Token 浪费。
- 从最多 16 个无层级沙箱 Python Agent 采集获胜协作轨迹反哺训练，可明显提升多 Agent Token 效率。
- 该方法在可验证数学题上跑通，适用于支持并行探索且能确定性验收的任务。

### 15. [Hugging Face Blog：绘制 AI 评测生态图谱——专业度、准入权与开放性](https://huggingface.co/blog/mapping-evaluation-ecosystem)

**30 秒速览：** Hugging Face 联合 EvalEval Coalition 推出覆盖 72 家外部机构的第三方 AI 评测名录，显示仅 31 家拥有预发布或嵌入式访问权，其中 25 家位于美国或英国。

**关键要点：**

- 72 家机构中仅 6 家通过与 Anthropic 或 OpenAI 的合作拿到深度嵌入式权限。
- 现有访问权限高度集中在安全护栏与监测，消费者安全、社会影响、公平性与非英语区域评测明显滞后。
- 公开追踪开源基准与合作披露情况，便于工程团队区分独立审计与受限厂商合作。

## 数据来源

时间窗口：`7d` · 日期：`2026-12-16 – 2026-12-23` · 扫描博客：`14` 个 · 保留文章：`15` 篇 · 付费墙/仅摘录：`1` 篇（`#3`）
