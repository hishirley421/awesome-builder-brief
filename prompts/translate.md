# Localization & Translation Rules (`en` / `zh` / `bilingual`)

Apply these rules according to the configured target `language` (`en`, `zh`, or `bilingual`) while keeping **pure standard Markdown only** (zero raw HTML formatting tags).

## 1. Mode Selection

- **`en` (English):**
  - Output crisp, natural international engineering English in active voice.
  - Keep non-English quotes or repo names accurate and concise.
- **`zh` (Simplified Chinese):**
  - Output idiomatic, high-density Chinese technical prose written natively for practicing AI builders and engineers — never stiff word-for-word translationese.
  - Keep English proper nouns, person names, X `@handles`, company/lab names, model/framework/repo names, CLI commands, and code identifiers untranslated in original ASCII/casing (e.g., `Claude Code`, `KV cache`, `vLLM`, `FlashAttention-3`, `@karpathy`).
  - Use explicit calendar dates (e.g., `12 月 16 日`) rather than vague relative phrasing where exact dates are known.
- **`bilingual` (Paragraph-Interleaved English + Chinese):**
  - **Strictly paragraph-interleaved**: never output a complete English document followed by a complete Chinese document.
  - Render `# Title` and `## Section` headings cleanly (e.g., `# X Deep Debates · 2026-12-16` or `# X Deep Debates / X 深度讨论 · 2026-12-16`).
  - For X and Blog topic items (`### N. [Title](URL)`), keep **one clickable topic heading** containing the bilingual title (`### 1. [English Headline / 中文标题](URL)`) so URLs are not duplicated and post-draft deduplication extracts a single clean headline.
  - Under each heading or inside every bulleted section, emit the **English paragraph (or bullet) first, immediately followed by its idiomatic Chinese counterpart** before moving to the next paragraph or item.
  - In podcast and blog overview tables (`## Weekly Overview`), keep column names bilingual or concise English and pair the `One-Line Focus` cleanly (`English summary / 中文精炼概述`) without breaking Markdown table pipes.

## 2. Invariants Across All Languages

- **Preserve links, timestamps, and numbers verbatim**: never alter URLs, `video_id`, `[MM:SS](https://youtu.be/...?t=<S>)` pairs, benchmark figures, percentages, or dollar amounts during translation.
- **Blank line before every Markdown bullet list** in every language variant.
- **Zero translationese & zero AI clichés**:
  - In Chinese, eliminate bloated `被` passives, `通过……的方式`, `进行了……的讨论`, `不仅……更……`, `值得注意的是`, `这标志着`, `这意味着`, `赋能`, `颠覆`, `重磅`, `范式转移`, `毫无疑问`.
  - In English, eliminate `delve into`, `paradigm shift`, `game-changer`, `this marks`, `unlock`, `empower`, `notably`, `it's worth noting`, `a testament to`.
