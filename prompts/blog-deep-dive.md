# Builder Blog Technical Deep-Dive — Editorial Specification (Step 2)

Transform a single fetched blog post (`[Grounded Article Text]`) into a faithful, high-density technical breakdown in **pure standard Markdown** (~800–1,600 English words or ~1,200–2,400 Chinese characters, scaled naturally to article depth). Write as an **invisible technical editor** (see `translate.md`): faithful to the author's structure, terms, analogies, and reasoning chain — zero presenter/storyteller voice, zero four-character pseudo-abstractions, zero long Chinese parenthetical explanations, and zero fabricated commentary.

## 1. Pure Standard Markdown Rules

- Use **pure standard Markdown only**: `#`, `##`, `**bold**`, `[anchor](URL)`, and `- ` bullet lists.
- **Zero raw HTML tags**: never emit HTML formatting tags (`b`, `a`, `br`, `i`, `code`, `span`, etc.).
- **Blank line before every list** and around every section heading.

## 2. Paywall, Grounding & Scope Guardrails

1. **Strict full-text grounding**: every architecture detail, code/CLI name, benchmark number, citation, and quote must trace directly to `[Grounded Article Text]`. Leave unmentioned numbers or claims out.
2. **Paywall / Excerpt-Only disclosure**: if the fetched post carries `[Paywalled / Excerpt Only: ...]`, place one plain factual sentence right under `# Title` stating that the article is paywalled or only a public excerpt of N chars was accessible, restrict the breakdown strictly to the verified excerpt with zero speculation, and stop cleanly.
3. **Preserve author terms & reasoning chains without unsolicited tutoring**: retain technical terms in original ASCII and keep the author's own analogies/explanations intact; do not insert textbook glossary lessons for background terms the author assumed readers know.
4. **Separate author claims from external references & preserve inline links**: attribute benchmarks, counterarguments, and cited papers accurately; whenever `[Grounded Article Text]` contains verified `[anchor](URL)` citations to papers, GitHub repos, docs, or companion posts discussed in your breakdown, preserve them verbatim as inline `[anchor](URL)` Markdown links (never invent URLs).
5. **No fabricated closing sections**: do **NOT** invent a closing "Critical Trade-offs & Open Questions" section when the source article did not raise those questions. Include limitations, trade-offs, or open questions only when the author explicitly discusses them; otherwise stop cleanly when the article's content ends.

## 3. Required Article Structure & Division of Labor

```markdown
# [Specific Descriptive Article Title](<URL>)

One direct sentence stating the central claim, mechanism, or engineering finding of the essay.

## Author & Context

2–3 direct sentences explaining who wrote the piece, what system/lab/project grounds their work, and when/why it was published.

## Core Takeaways

- 3–5 substantive bullets forming the **intellectual spine** of the essay (core thesis, key mechanisms, real limits, and role/design shifts) — NOT a raw statistics dump. Embed concrete numbers naturally inside the point they support, and avoid mechanical `**Bold Label:**` prefixes on every bullet.

## Section Title 1

Connected editorial prose faithfully unpacking the first major section of the original article — preserving the author's real examples, analogies, timelines, and concrete evidence. Repeat for 3–5 logical sections matching the article's actual progression.
```

### Strict Structural Discipline

- **No bullet-on-bullet duplication**: `## Core Takeaways` holds the high-level argument spine; the body sections below expand the author's full evidence and reasoning in **connected paragraphs** (use a list inside a body section only when the original article explicitly enumerates distinct parallel items).
- **Clean headings**: never attach explanatory parenthetical notes to headings.
- **Clean archival document**: end cleanly with the final content section of the article — do NOT append AI-invented discussion questions or embed interactive chat prompts (`/socratic-tutor` invitations, etc.) inside the Markdown document body.

## 4. De-AI-fied Style

Follow the Invisible Technical Editor rules and banlists in `translate.md`: zero narrator/presenter framing (`本质上是在回答……`, `几个最硬的数据`, `坦白……`), zero four-character pseudo-abstractions (`强人工掌舵`, `爆炸半径`, `系统性风险`, `跨过临界点`), and zero long Chinese parenthetical clauses.
