# AI Builder 播客精选 · 2026-12-22（7d）

## 本周总览

| # | 频道 | 标题 | 时长 |
| :--- | :--- | :--- | ---: |
| 1 | Lex Fridman | [Anthropic, Claude, Claude Code, AI Agents & the Future of Programming (#507)](https://youtu.be/Ghu6Od2nCuA) | 2h 33m |
| 2 | Latent Space | [How Harbor Became the Standard for AI Agent Evals — Alex Shaw, Manifest](https://youtu.be/RCHv_id4yJU) | 56m |
| 3 | AI Engineer | [Our Agents Shipped 6,000 PRs. Now They Build Features — Alex Lebedev, PostHog](https://youtu.be/bQp756z71R0) | 58m |
| 4 | Latent Space | [The State of Agent Engineering — Harrison Chase & Julia Schottenstein, LangChain](https://youtu.be/SX1e13JPYvA) | 1h 19m |
| 5 | The Pragmatic Engineer | [Building AI Agents with Angie Jones](https://youtu.be/ASQOSHacnS8) | 1h 23m |
| 6 | Lenny's Podcast | [Inside Google's New AI Strategy — Melvin Johnson, Google DeepMind](https://youtu.be/fWtz2rP38vs) | 1h 15m |

## 单集导读

### 1. [Lex Fridman：Anthropic、Claude Code 与编程的未来（#507）](https://youtu.be/Ghu6Od2nCuA)

**摘要：** Claude Code 创建者 Boris Cherny 与 Claude Platform Engineering 负责人 Katelyn Lesse 讨论了 Anthropic 在几乎全量代码由模型生成后的工程实践。Cherny 回顾了从单行 Tab 补全演进到语音驱动、Projects 自动扇出与 Slack 协作的过程；Lesse 解释了承载全量 Token 的多云分布式 Messages API 为何仍高度依赖人类架构判断，即使团队刚借 Claude 完成了零停机 Rust 迁移。两人都将 Rich Sutton 的《Bitter Lesson》当作核心工程原则：模型每强一代，就主动删掉多余脚手架。

**核心要点：**

- Claude 已连续约一年编写 Claude Code 100% 的代码，Cherny 约半年前停止逐行通读产品代码，日常瓶颈从打字速度转向问题定义与方向把控。
- 平台工程团队在全员零 Rust 背景的情况下，借 Claude 边服务全球线上流量边将核心服务层重写为 Rust，CPU 占用降约 70%、内存降约 80%、延迟降约 20%。
- 过去在 `.claude/agents` 中配置前端、后端或 Git 专家人设的静态角色文件已被模型进步淘汰，如今由主模型按需动态拉起带独立上下文窗口的子 Agent 效果更好。
- 多 Agent 系统在实战中的主要收益是并行降延迟与上下文隔离；对于边界清晰的单一任务，持续催促单个 Agent 深挖往往能得到相近质量。
- Anthropic 用 Auto Mode 由另一个 Claude 判定工具调用安全性，消除人类机械点“允许”的疲劳，该分类器在内部提示词注入红队测试中全面胜过人类审查；公司同步取消了传统算法编程面试。
- Cherny 团队正大量让 Claude 编写 Lean 形式化证明以锁定关键程序不变量，同时预判随着代码生成精度逼近满分，连验证脚手架未来也会逐步变薄。

### 2. [Latent Space：Harbor 如何成为 AI Agent 评测事实标准 — Alex Shaw](https://youtu.be/RCHv_id4yJU)

**摘要：** Manifest 联合创始人 Alex Shaw 复盘了开源框架 Harbor 与 Terminal-Bench 如何成长为前沿实验室与高校通用的 Agent 评测底座。他指出公开榜单正从营销打分牌转向支撑日常模型路由与后训练决策的私有内部 Eval 体系。节目覆盖了 Harbor Hub 环境封装、防作弊评测设计以及基于帕累托前沿的低成本模型选型方法。

**核心要点：**

- Harbor 周处理量已达 500T–600T Token，对应每周约 `$400M`、年化约 `$20B–$25B` 的 Token 消耗，吞吐规模超过 OpenRouter 的两倍。
- Harbor 在协议规范上严控破坏性变更，让基准作者与实验室训练管线能在稳定的容器与判分接口上持续积累。
- 随着公开基准饱和，团队真正卡壳的不再是跑通 rollout，而是如何设计高信噪比、不可钻空子的高质量 RL 评测环境。
- Shaw 将评测集中的每道任务视作独立维度做 n 维帕累托优化，帮助工程团队无需穷举全部模型与配置组合即可筛出性价比最优候选。
- 当代码实现不再是核心瓶颈，软件工程师的角色正加速转向明确组织目标并搭建系统化 QA 验收体系。

### 3. [AI Engineer：交付 6,000 个 PR 后，PostHog 的 Agent 开始造新功能 — Alex Lebedev](https://youtu.be/bQp756z71R0)

**摘要：** PostHog 工程师 Alex Lebedev 现场演示了生产级自动驾驶研发流水线，将错误追踪、会话回放与数仓信号自动收敛为优先级报告与沙箱 PR。他开放现场观众直接向个人站点提交需求并实时合并，同时复盘了安全隔离与 Token 成本控制上的踩坑。至少一半付费客户真正愿意买单的是精准定位痛点的侦察报告，而非自动生成的代码。

**核心要点：**

- PostHog 内部收件箱每周处理约 1,600 份由 Agent 生成的诊断报告，绝大多数自动分流或合并，大幅压缩工程师人工排障工时。
- 工单到达后强制缓冲 15 分钟再聚合生成报告，避免线上故障引发 300 名客户同时提单时触发 300 个重复 PR 烧光 Token。
- 为杜绝模型自审自夸，PostHog 在隔离沙箱中实施严格三层跨模型隔离：写代码的模型不能审代码，生产中常混用 OpenAI 与 Anthropic；负责复核的模型也不能基于自身结论直接改代码。
- 凭借这套隔离架构，PostHog 累计已合并超过 15,000 个自动 PR，至今未发生严重线上事故。
- 至少一半客户并不需要自动合 PR，他们更看重侦察 Agent 把海量噪音洗成一条真实用户痛点，再交由内部团队自行调用编程 Agent 落地。

### 4. [Latent Space：Agent 工程现状 — Harrison Chase & Julia Schottenstein](https://youtu.be/SX1e13JPYvA)

**摘要：** LangChain 联合创始人 Harrison Chase 与 Julia Schottenstein 梳理了生产级 Agent 从消息式工具调用、推理模型走向长周期常驻 Ambient Agent 的演进。两人分享了内部运行现已更名为 Robin 的 Open SWE 与销售 GTM Agent 的一手经验，讨论企业究竟该维护多个垂直专家还是收拢为统一通才，并介绍了 LangSmith Engine、Raven-1 长轨迹评测模型以及覆盖三分之一财富 2000 强客户的企业落地现状。

**核心要点：**

- Agent 形态正从被动对话 Copilot 转向监听 Slack、会议与工单的长程常驻系统；放手运行 `/goal` 式目标任务前，显式定义合格标准与任务边界变得极为关键。
- 垂直 Agent 对抗水平通才的壁垒来自长期沉淀的组织上下文与反馈闭环，企业普遍面临如何用 sub-agent、skills 或路由器整合多个团队 Agent 的架构抉择。
- LangChain 内部复盘显示，专门投入 1–3 名工程师打磨 Open SWE/Robin 与 GTM Agent 等核心业务 Agent，产出远高于散点式的个人效率提示词。
- LangChain 自研轨迹评测模型 Raven-1 采用投影加决策两阶段架构，专门面向日志与追踪分析，最高可处理 500 万 Token 级 Agent 轨迹。
- 约三分之一的财富 2000 强商业客户已上线 Agent 可观测性能力，而 LangSmith Engine 中的企业治理与提示词注入检测才刚起步。
- 借助穿戴设备持续沉淀个人与会议记忆，引出了双方录音同意法规与仅留存文本摘要之间的合规权衡。

### 5. [The Pragmatic Engineer：与 Angie Jones 聊构建可靠 AI Agent](https://youtu.be/ASQOSHacnS8)

**摘要：** Agentic AI Foundation 开发者体验副总裁、开源 Agent Goose 维护者 Angie Jones 复盘了自己在 Block 推动 3,500 名工程师普及 AI 时遇到的困境：工具渗透率高达 95%，上线速度却几乎没有变化。她梳理了从 IDE 补全升级为团队成员级委派的过程，厘清了 MCP、CLI、Skills 与 `AGENTS.md` 的分工，并还原了一次针对 Goose 的红队密钥窃取演练。

**核心要点：**

- Block 3,500 名工程师中约 95% 都在用 AI，但交付速率未见起色，根因在于多数人仍把 Agent 当作行内补全工具，没有把完整工单到 PR 的工作流委派给系统。
- 鉴于大模型执行天然非确定性，应把仓库级规范写入 `AGENTS.md`，而把必须按固定工序调用的工具流程固化为 Skills；如今越来越多 MCP Server 开始随服务附带 Skills，防止模型盲目空转。
- 由 Anthropic、OpenAI 与 Block 联合发起的 Agentic AI Foundation 目前接管并维护 MCP、`AGENTS.md` 与 Agent Skills 等跨厂商开源标准。
- 工程化可靠性的前提是对同一任务做多次重复 Eval，例如验证 90% 通过率是否达标，发现不稳定时回到系统指令、Skill 与工具契约里调优，而不是归咎于模型随机性。
- 在一次 Discord 社区场景的红队演练中，团队成员把外部用户上传的日志压缩包交给 Goose 排查，触发内嵌提示词注入并试图外泄本地密钥与密码，促使安全团队从早期就介入 Agent 防护设计。
- Jones 谈及 Block 在大力推进 AI 自动化后裁员 40% 对团队带来的冲击，以及透明工程教育的重要性。

### 6. [Lenny's Podcast：Google 如何走出创新者窘境 — Melvin Johnson](https://youtu.be/fWtz2rP38vs)

**摘要：** Google DeepMind 后训练负责人、自 Gemini 1.0 起深耕至今的 11 年老兵 Melvin Johnson 介绍了 Google 如何在数月内凭 Argon 到 Neon 系列重新赢得一线开发者口碑。他说明了团队如何把 X 平台上的高频吐槽映射为内部一级 Eval，如何在代码跑分与行为品味之间做取舍，以及如何把内部 UX 设计师纳入后训练数据闭环以摆脱千篇一律的界面输出。

**核心要点：**

- Google 主动放弃了长周期发布模式，切回小步快跑的高频发布节奏，借真实线上反馈以周而非季度为单位迭代数据配比与后训练配方，集中修补幻觉与改动越界等问题。
- Johnson 持续收集 X 上的同类开发者痛点，一旦多名用户撞上同一类体验缺陷，就在内部 Eval 中定位对应指标，把原本排在二线的指标直接升格为一级发布门禁。
- 前沿后训练越来越面临编码榜单分数与行为品味之间的拉扯，例如模型是否懂得克制、遵守约束并少写冗余代码。
- 为避免模型生成的界面沦为历史网页的平均值，DeepMind 把高标准的内部 UX 设计师直接纳入训练数据审核闭环。
- Johnson 认为如今前沿模型的能力早已满足他几年前对 AGI 的定义，AGI 本身是一个沿着指数曲线不断前移的动态标杆。
- 随着 Agent 接管越来越多执行工作，他认为人的核心优势将集中在清晰表达模糊目标并准确引导自主系统。
