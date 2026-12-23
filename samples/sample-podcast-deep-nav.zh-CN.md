# [Anthropic、Claude Code 与编程的未来：对话 Boris Cherny 与 Katelyn Lesse（Lex Fridman #507）](https://youtu.be/Ghu6Od2nCuA)

随着 Claude 接管 Claude Code 100% 的代码编写并完成在线 Rust 平台重写，Anthropic 工程师的主要工作从手写语法转向删减多余脚手架、搭建自动验证闭环和把控分布式系统架构。

## 嘉宾与背景

Boris Cherny 是 Anthropic Claude Code 的创建者与工程负责人，Katelyn Lesse 掌管 Claude Platform Engineering，负责承载全量 Claude Token 流量的多云分布式服务层与 Messages API。在 Lex Fridman 主持的这场 2.5 小时对话中，两人复盘了 Claude Opus 4.5 之后 Anthropic 内部研发流程的变化、产品研发与分布式基础设施在自动化程度上的分界，以及 Rich Sutton 的《Bitter Lesson》如何影响他们的 Harness 架构决策。

## 核心看点

- Claude 已连续约一年编写 Claude Code 100% 的代码，Cherny 约半年前不再逐行通读大部分产品代码，日常瓶颈从打字速度转向提出想法与把控系统方向。
- Lesse 带领的平台工程团队在全员没有 Rust 经验的情况下，边服务全球线上流量边将核心 API 层迁移至 Rust，使 CPU 占用下降约 70%、内存下降约 80%、延迟下降约 20%。
- 过去在 `.claude/agents` 中配置前端、后端或 Git 专家人设的静态子 Agent 文件已被模型进步淘汰，让主模型临场动态拉起带独立上下文窗口的子 Agent 效果更好。
- 多 Agent 编排的主要收益在于并行降低墙钟延迟与隔离上下文预算；在边界清晰的单线程任务上，催促单个 Agent 持续深挖往往就能获得相近质量。
- Anthropic 推出 Auto Mode，由另一个 Claude 判定工具调用是否安全以取代人类机械确认，该分类器在内部提示词注入与红队测试中全面胜过人类审查；公司同步取消了传统编程面试。
- Cherny 团队正借助 Claude 编写 Lean 形式化证明以确定性验证关键不变量，同时预判随着模型生成可靠性逼近满分，验证脚手架也会逐步变薄。

## [03:18](https://youtu.be/Ghu6Od2nCuA?t=198) 产品研发自动化 vs. 多云分布式基础设施边界

Cherny 开篇划出一条分界：以今天的模型和 Claude Code，产品层开发与日常维护已基本实现全自动化；但平台层进度更慢，因为分布式系统的复杂度高出一个量级。Lesse 补充，全球每一条 Claude Token 都要经过 Messages API 这个核心入口，平台层同时承担鉴权、MCP 与跨云多区域调度，容错与故障隔离要求远比前端和产品迭代苛刻。

## [04:47](https://youtu.be/Ghu6Od2nCuA?t=287) Claude 编写 100% Claude Code：站在 70 年编程语言抽象史上看 Agent 跃迁

面对外界熟知的“Claude 写了 90% Claude Code”这一说法，Cherny 当场修正：实际上过去约一年一直是 100%，只是此前团队还在核对最后 10% 的归属统计。他回忆自己是组里最晚放弃 IDE 的工程师之一，直到 2025 年底 Opus 4.5 时期突然发现自己已整整一个月没打开编辑器；到了今年 2 月，Claude 写出的代码质量在几乎所有场景下都超过了他的手写水平。他顺势将这一变化放进 70 年计算史：硬件接线 → 穿孔卡片 → 机器码与汇编 → 高级语言编译器，如今进入自然语言 Prompt 阶段。他曾让 Claude 用约 30 种历史语言重写同一套计算器和小游戏，发现高级语言之间的代码长度几乎没有缩短，真正让程序短 5–10 倍的变化发生在 Agent 时代。

## [18:28](https://youtu.be/Ghu6Od2nCuA?t=1108) 语音驱动、Slack 协作、Projects 扇出与主动找人的常驻 Agent

Cherny 介绍了自己的日常工具配比：约 90% 的开发工作在桌面端 Claude Code Projects 中完成，由一个主 Claude 自动向多个并行 Claude 扇出任务，不再手动切终端窗口；剩下 10% 是在 Slack 里直接 `@` Claude 下发任务，共享记忆与工具让它像一位异步协作的同事。他大量使用语音输入，在家踱步时用 Duet 对着手机口述，且不再提前写冗长 spec——这次录节目他只给了一句宽泛指令，Claude 便自行翻出 Slack 私信和日程邀请，订好机票、顺手匹配了 Katelyn 入住的同一家酒店并写入日历。Lesse 提到过去一年明显的交互变化：她现在大部分时间不再主动找模型对话，而是响应包括同事 Claude 在内的常驻 Agent 在卡住审批或需要决策时主动发来的消息。

## [29:15](https://youtu.be/Ghu6Od2nCuA?t=1755) Auto Mode、长程自治与工程师一天的时间分配

两位嘉宾均否定了“工程师整天盯着 20 个分屏终端当监工”的刻板印象。随着模型长上下文能力增强并拥有合上笔记本也能继续运行的云端环境，一个 5 人研发小组可以同时推进 10 到 20 条路线图项目；即便 1% 流量观察 24 小时这类灰度发布的物理耗时无法压缩，工程师也能并行推进其他工作。Lesse 强调，从键盘实现中解放出来后，工程师把更多精力花在人与人的协同与权衡取舍上，例如在吞吐与体验打磨之间做没有唯一标准答案的产品决策；Cherny 估算自己如今大致 50% 时间与 Claude 交互、50% 与人类同事讨论，支撑这一节奏的是自动审核工具调用安全性的 Auto Mode。

## [54:52](https://youtu.be/Ghu6Od2nCuA?t=3292) 多 Agent 的延迟与智力真相：为什么删除静态角色模板

Cherny 认为多 Agent 在工程上带来的主要收益是并行压缩墙钟延迟，以及给不同分支分配彼此隔离的上下文窗口，避免互相干扰；所谓智力提升其实很有限，很多时候只用单个 Agent 多给些 Token、让它继续深挖就能拿到差不多结果，只有在问题跨度极大、超出单一上下文窗口时才体现出多视角分工优势。正因如此，Claude Code 一年前流行的 `.claude/agents` 静态角色模板，如前端、后端、PM、Git 专家等预设 Markdown 人设，如今已被模型进化淘汰——把拆解权交还给 Claude 临场动态组建子 Agent，反而比预设固定花名册更有效。

## [1:07:31](https://youtu.be/Ghu6Od2nCuA?t=4051) 《Bitter Lesson》实战：主动删除脚手架，但领域深度依旧稀缺

Claude Code 工位旁挂着一幅金木框装裱的 Rich Sutton 五段式《Bitter Lesson》原文。团队把它当成日常迭代纪律：每当基础模型变强，就主动删掉之前为弥补弱模型而搭的脚手架；Cherny 表示如果有一天直接跟模型对话就能取代 Claude Code，他乐意亲手将其下线。但两人同时反驳了深厚工程功底已无用的论调——Lesse 以团队内处理网络性能调优与 Agent 身份认证新标准的资深专家为例指出，单靠专家不用 Claude、或单靠外行拿 Claude 猛跑，都远不如深厚领域直觉与 Agent 工作法结合所能攻克的难题上限高。

## [1:19:28](https://youtu.be/Ghu6Od2nCuA?t=4768) 取消传统编程面试，以及 Auto Mode 为何在安全审查上胜过人类

谈及招聘变化，Lesse 确认 Anthropic 已淘汰传统手写代码面试，改为考察候选人能否与 Claude 协同排障复杂系统，或从零搭建有野心的项目并清晰讲透背后的架构原理。对于 18 岁年轻人，Cherny 认为好奇心的回报率正在放大，因为 Agent 把跨领域从 0 到 1 的起步时间压得很短，真正的考验变成抵御分心、挑准方向扎深。这一节末尾他补充了 Auto Mode 的安全依据：人类面对高频权限弹窗很快会陷入机械点“是”的疲劳，而把同样的决策交给另一个 Claude 审核，在 Anthropic 所有的提示词注入与红队攻防评测中都稳定胜过人类。

## [2:03:08](https://youtu.be/Ghu6Od2nCuA?t=7388) Harness 工程、Lean 形式化证明与零停机 Rust 平台重写

尽管常开玩笑要删掉 Claude Code，Cherny 认为只要模型仍通过 API 提供服务，某种极简 Harness 就会长期存在并越做越薄。现阶段团队大量借助 Claude 编写 Lean 形式化证明，把绝不能发生或必须恒成立的系统不变量交给类型系统做确定性验证，即便他判断未来模型精度继续提升后这层验证脚手架也会逐步弱化。在平台层案例中，面对超高并发 Serving 层的效率瓶颈，Lesse 的团队在全员零 Rust 经验的前提下选择直接上 Rust，在持续服务全球线上流量的同时整套替换底层实现，由 Claude 生成代码并向多语言老兵讲解 Rust 细微陷阱，最终拿下约 70% CPU 降幅、80% 内存降幅与 20% 延迟降幅；团队甚至已开始认真讨论未来直接让 Claude 写汇编或驱动 FPGA。

需要完整逐字稿或图文精读出版级工作流？可查看 [youtube-transcript-scraper-and-summary](https://github.com/hishirley421/youtube-transcript-scraper-and-summary)。
