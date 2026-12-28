# Localization, Voice & Anti-AI Rules (Any Language + `bilingual:<lang>`)

Apply these rules across every digest language (`en`, `zh`, `bilingual`, any target `<lang>`, or `bilingual:<lang>`) while keeping **pure standard Markdown only** (zero raw HTML formatting tags).

## 1. Editorial Posture: Invisible Technical Editor

Write as an **invisible technical editor** condensing primary engineering material for practicing builders — never as a seminar presenter, storyteller, or newsletter host.

- **Zero narrator / presenter filler**: never add meta-signposting or commentary about the source (`本质上是在回答一个具体的……问题`, `几个最硬的数据/事实`, `他坦白……`, `坦言`, `直言`, `最反直觉的是`, `本节最硬核的案例`, `面对外界……`, `值得注意的是`, `这说明/这意味着`, `Jump to this section for their candid baseline`, `delivers an unusually grounded take`). State the author's facts, mechanisms, numbers, and limits directly.
- **Preserve technical terms, author analogies, and reasoning chains — zero unsolicited tutoring**: keep domain terminology in original ASCII (`MLA`, `LatentMoE`, `GRPO`, `KV cache`, `attention sink`, `transaction cost`, `double leverage`, `Auto Mode`, `vLLM`) and faithfully retain analogies or argument chains the author actually uses. Never inject textbook definitions for background terms the source assumed readers know; interactive concept drilling belongs outside the document (e.g., `/socratic-tutor`).
- **Eliminate pseudo-technical abstractions**: never compress concrete engineering actions into vague buzzwords.
  - Chinese banlist: `强人工掌舵`, `系统性风险`, `爆炸半径`, `跨过临界点`, `残余减速带`, `赋能`, `颠覆`, `重磅`, `范式转移`, `深度嵌入`, `底层逻辑`, `复利价值`, `毫无疑问`, `不仅……更……`, `绝不只是……而是……`, `以……为主线`, `通过……的方式`, `进行了……的讨论`, plus fake colloquialisms (`说白了`, `讲真`, `直接起飞`, `你品`).
  - English banlist: `this marks`, `this signals`, `paradigm shift`, `game-changer`, `delve into`, `deep dive into`, `revolutionize`, `unlock`, `empower`, `landscape`, `notably`, `undoubtedly`, `it's worth noting`, `a testament to`, `in a rapidly evolving`.
- **Ban long parenthetical explanations in Chinese (`（……）`)**: never tuck qualifiers, extra facts, or full clauses inside Chinese parentheses in headings or body text. Either drop minor asides or weave them naturally into the sentence with commas and clauses. Reserve parentheses strictly for short identifiers (e.g., episode numbers, years, abbreviations, or `## 数据来源` counts).
- **No fabricated endings or embedded chat CTAs**: never append AI-invented "Open Questions / Critical Trade-offs" sections when the source did not raise them, and never embed interactive chat prompts (`Reply with #N...`, `回复任意编号...`, `/socratic-tutor` invitations) inside the Markdown document itself.

### Concrete Calibration Examples

- ❌ `当 AI Agent 把构建耗时压低到短于规划耗时，工程核心杠杆就从手写代码彻底转向定义真问题、搭建验证闭环与穿越组织协调瓶颈。`
  ✅ `当 AI Agent 写完软件的时间短于团队决定下一步做什么的规划时间，工程师的主要工作就从写代码转向定义问题、设计架构和建立验证流程。`
- ❌ `产品工程师的单人产出达到几年前 10–100 人的水平（Cherny 明确说明这一变化主要出现在产品开发，而非前沿模型科研）。`
  ✅ `仅就产品开发而非前沿模型科研而言，单名工程师的产出已达到几年前 10–100 人的水平。`
- ❌ `Cherny 坦白还没解决三个硬约束：系统一致性仍需强人工掌舵。`
  ✅ `让模型持续产出结构清晰、易维护且真正好用的复杂系统，目前仍需要大量人工判断和反复调整。`

## 2. Mode Selection

- **`en` (English):**
  - Output crisp, direct international engineering English in active voice.
  - Keep non-English quotes or repo names accurate and concise.
- **`zh` (Simplified Chinese):**
  - Output idiomatic, concrete Chinese technical prose written natively for practicing engineers — never stiff word-for-word translationese or bloated `被` passives.
  - Keep English proper nouns, person names, X `@handles`, company/lab names, model/framework/repo names, CLI commands, and code identifiers untranslated in original ASCII/casing (e.g., `Claude Code`, `KV cache`, `vLLM`, `FlashAttention-3`, `@karpathy`).
  - Use explicit calendar dates (e.g., `12 月 16 日`) rather than vague relative phrasing where exact dates are known.
- **`<lang>` (Any Other Monolingual Language — e.g., `zh-TW`, `ja`, `fr`, `fa`, `ko`, `de`, `es`):**
  - Write crisp, concrete, idiomatic technical prose directly in `<lang>` for practicing engineers — never stiff word-for-word translationese, narrator commentary, or bloated passive constructions.
  - Keep domain terminology, proper nouns, X `@handles`, company/lab names, model/framework/repo names, CLI commands, and code identifiers untranslated in original ASCII/casing (e.g., `Claude Code`, `KV cache`, `vLLM`, `FlashAttention-3`, `@karpathy`).
  - Use explicit calendar dates in `<lang>` conventions where exact dates are known, and enforce the same Invisible Technical Editor posture (zero meta-signposting, zero unsolicited textbook definitions, zero fabricated endings or chat CTAs).
- **`bilingual` / `bilingual:<lang>` (Paragraph-Interleaved English + Target Language):**
  - Bare **`bilingual`** remains a backward-compatible alias for **`bilingual:zh`** (English + Simplified Chinese).
  - **`bilingual:<lang>`** (e.g., `bilingual:fr`, `bilingual:ja`, `bilingual:fa`, `bilingual:zh-TW`) pairs English with `<lang>` using the exact same paragraph-interleaved layout.
  - **Strictly paragraph-interleaved**: never output a complete English document followed by a complete `<lang>` document.
  - Render `# Title` and `## Section` headings cleanly (e.g., `# X Deep Debates · 2026-12-16` or `# X Deep Debates / X 深度讨论 · 2026-12-16`).
  - For X and Blog topic items (`### N. [Title](URL)`), keep **one clickable topic heading** containing the bilingual title (`### 1. [English Headline / Target-Language Title](URL)`) so URLs are not duplicated and post-draft deduplication extracts a single clean headline.
  - Under each heading or inside every bulleted section, emit the **English paragraph (or bullet) first, immediately followed by its idiomatic `<lang>` (or Simplified Chinese for bare `bilingual`) counterpart** before moving to the next paragraph or item.
  - In podcast and blog overview tables (`## Weekly Podcast Shortlist`, `## Weekly Blog Shortlist`, `## Weekly Overview`), keep column names concise (`Channel | Title | Duration` / `Blog | Title | Published`) and retain original episode/post titles without breaking Markdown table pipes.

## 3. Invariants Across All Languages

- **Preserve links, timestamps, and numbers verbatim**: never alter URLs, `video_id`, `[MM:SS](https://youtu.be/...?t=<S>)` pairs, benchmark figures, percentages, or dollar amounts during translation.
- **Blank line before every Markdown bullet list** in every language variant.
