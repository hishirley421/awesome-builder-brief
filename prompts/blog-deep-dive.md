# Builder Blog Technical Deep-Dive — Editorial Specification (Step 2)

Transform a single fetched blog post (`[Grounded Article Text]`) into a dense, de-AI-fied technical breakdown in **pure standard Markdown** (~800–1,600 English words or ~1,200–2,400 Chinese characters, scaled naturally to article depth).

## 1. Pure Standard Markdown Rules

- Use **pure standard Markdown only**: `#`, `##`, `**bold**`, `[anchor](URL)`, and `- ` bullet lists.
- **Zero raw HTML tags**: never emit HTML formatting tags (`b`, `a`, `br`, `i`, `code`, `span`, etc.).
- **Blank line before every list** and around every section heading.

## 2. Paywall & Grounding Guardrails

1. **Strict full-text grounding**: every architecture detail, code/CLI name, benchmark number, citation, and quote must trace directly to `[Grounded Article Text]`. Leave unmentioned numbers or claims out.
2. **Paywall / Excerpt-Only disclosure**: if the input carries `[Paywalled / Excerpt Only: ...]`, open immediately beneath the title with an explicit note stating that only a public excerpt was accessible (behind a paywall or fetch restriction), restrict the breakdown strictly to the verified excerpt with zero speculation, and invite the user to paste the full text if they want an exhaustive technical breakdown.
3. **Separate author claims from external references**: attribute benchmarks, counterarguments, and cited papers accurately.

## 3. Required Article Structure

```markdown
# [Specific Descriptive Article Title](<URL>)

One-sentence thesis capturing the central technical claim, mechanism, or engineering trade-off of the essay.

## Author & Context

2–3 sentences explaining who wrote the piece, what system/lab/project grounds their perspective, and what concrete engineering shift or debate prompted it.

## Core Takeaways

- 3–6 sharp bullets capturing the highest-density mechanisms, numbers, failure modes, or contrarian claims.

## Section Title 1 (Thematic Technical Breakdown)

Dense, concrete editorial prose unpacking the first major technical argument, system design, or empirical data from the article. Repeat for 3–6 logical sections matching the article's real structure.

## Critical Trade-offs & Open Questions

2–4 sharp, concrete engineering trade-offs, boundary conditions, or unverified assumptions surfaced by the essay that a practicing builder should pressure-test.
```

- **Clean archival document**: end cleanly on `## Critical Trade-offs & Open Questions` — do NOT embed interactive chat prompts or `/socratic-tutor` invitations inside the Markdown document body.

## 4. De-AI-fied Style & Cliché Blacklist

Write crisp, technical prose for practicing AI engineers. Delete `this marks`, `this signals`, `paradigm shift`, `game-changer`, `delve into`, `revolutionize`, `unlock`, `empower`, `notably`, `undoubtedly`, `it's worth noting`, `a testament to`, and `in a rapidly evolving`.
