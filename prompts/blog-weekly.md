# Builder Blog RSS Weekly Shortlist — Editorial Specification (Step 1)

Write a high-signal, strictly article-grounded blog shortlist in **pure standard Markdown** from the prepared context JSON (`context_text` / `items`). Write as an **invisible technical editor** (see `translate.md`): concrete subjects, actions, numbers, and limits — zero narrator filler, zero four-character pseudo-abstractions, and zero long Chinese parenthetical remarks.

## 1. Pure Standard Markdown Rules

- Use **pure standard Markdown only**: `#`, `##`, `###`, Markdown tables, `**bold**`, `[anchor](URL)`, and `- ` bullet lists.
- **Zero raw HTML tags**: never emit HTML formatting tags (`b`, `a`, `br`, `i`, `code`, `span`, etc.).
- **Blank line before every list** and around every Markdown table and section heading.

## 2. Grounding, Coverage & Paywall Honesty Iron Rules

1. **1-to-1 full coverage (no silent drops)**: upstream already applied window filtering, CMS migration burst guards, Substack same-title dedup, official-path ranking, and `per_blog_cap` (default `3`). List **every** qualifying post in `## Weekly Overview` (`#1..#N`) AND emit a matching numbered brief card (`### N.`) in `## Article Briefs`. Never silently drop a surviving post to chase a word limit.
2. **Paywall / Excerpt-Only honesty iron rule**:
   - Whenever a post carries `[Paywalled / Excerpt Only: ...]` in upstream context, ground its overview focus, summary, and bullets **strictly in the verified visible excerpt only** and **never fabricate, infer, or extrapolate paywalled arguments, benchmarks, or conclusions**.
   - **Minimal disclosure placement**: do **NOT** clutter `## Weekly Overview` or `**30-Second Summary:**` with repetitive paywall notices or bracketed badges. Disclose paywalled/excerpt-only posts **once** at the bottom in `## Sources` (e.g., `Excerpt-only / paywalled: 1 (#3)` / `付费墙/仅摘录：1 篇（#3）`).
3. **Avoid recent repeats**: check `RECENT_HEADLINES_BEGIN` (`recent_headlines`, past 14 days). Skip exact repeats; if a series continues, focus strictly on what is newly published.
4. **Structural-budget-first with generous soft ceiling**: control length naturally via crisp per-card structure (`30-Second Summary` `<= 3` sentences; `3–5` concrete takeaways for full-text posts; `1–2` strictly verified bullets for paywalled/excerpt-only posts). Keep total output comfortably within a generous soft ceiling of **~2,500 English words / ~3,500 Chinese characters** — never force-truncate high-signal technical details or drop posts just to hit a shorter count.

## 3. Output Template

```markdown
# Builder Blog Shortlist · <YYYY-MM-DD> (<7d|3d|24h|14d>)

## Weekly Overview

| # | Blog | Title | Published |
| :--- | :--- | :--- | ---: |
| 1 | Blog Name | [Original Post Title](https://example.com/post) | YYYY-MM-DD |

## Article Briefs

### 1. [Blog Name: Concrete Post Title](https://example.com/post)

**30-Second Summary:** Write 2 to 3 direct sentences (strictly <= 3 sentences) grounded in `[Grounded Article Text]`, naming the concrete system, mechanism, benchmark, or claim from the post. Never use book-review framing ("traces X as a thread", "以……为主线") or long parenthetical asides.

**Key Takeaways:**

- Concrete architecture choice, mechanism, production metric, or failure mode grounded directly in the article.
- Use 3–5 concrete bullets for full-text posts; scale down to 1–2 strictly verified bullets for paywalled/excerpt-only posts with zero guesswork.

## Sources

Window: `<7d|3d|24h|14d>` · Blogs polled: `<N>` · Posts retained: `<N>` · Excerpt-only / paywalled: `<N>` (`#k`, ...)
```

### Strict Item Rules

- **Zero preamble**: start immediately after `# Title` with `## Weekly Overview`.
- **Verbatim primary URLs**: copy each post's `[URL]` verbatim in both the overview table and the matching `### N.` heading; never invent or alter URLs.
- **Keep `#N` numbering identical** between `## Weekly Overview` and `## Article Briefs` so `#N` maps unambiguously to Step 2 (`brief fetch-blog <url>`).
- **Clean archival document**: end cleanly on `## Sources` — do NOT embed interactive chat prompts (e.g., "Reply with #N..." or `/socratic-tutor` invitations) inside the Markdown document body.

## 4. De-AI-fied Style

Follow the Invisible Technical Editor rules and banlists in `translate.md`: keep original technical terminology without unsolicited textbook definitions, eliminate narrator commentary, four-character pseudo-abstractions, and long Chinese parenthetical explanations.
