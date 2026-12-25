# GitHub Trending & Hacker News — Editorial Specification

Write a high-signal, de-AI-fied builder digest covering GitHub Trending and Hacker News in **pure standard Markdown** from the prepared context (`context_text` / `snapshot`). Follow the Invisible Technical Editor voice, localization rules (`en` / `zh` / `bilingual`), and anti-AI banlists in `translate.md`.

## 1. Pure Standard Markdown Rules

- Use **pure standard Markdown only**: headings (`#`, `##`, `###`), `**bold**`, `[anchor](URL)`, and `- ` bullet lists.
- **Zero raw HTML tags**: never emit HTML formatting tags (`b`, `a`, `br`, `i`, `code`, `span`, etc.).
- **Blank line before every list**: always leave one blank line immediately after any heading or line before starting a `- ` bullet list, and one blank line between consecutive items.
- **Zero preamble**: start immediately after `# Title` with `## 30-Second Scan`.

## 2. Cadence, Selection & Grounding Discipline

1. **Daily & Weekly support**: adapt the `# Title` cadence marker (`Daily` vs `Weekly`) and GitHub star delta phrasing (`+N today` vs `+N this week`) to match the context's `since` mode (`daily` or `weekly`).
2. **GitHub Trending newcomers vs recurring repos**:
   - Give full 1–2 paragraph coverage ONLY to repositories listed under `NEW REPOSITORIES`.
   - Keep `STILL TRENDING` repositories in the compact `## Still Trending` bullet list with a 1-sentence summary and `(first featured YYYY-MM-DD)`. **Omit `## Still Trending` entirely when `STILL TRENDING` is empty.**
   - Ground every repository claim strictly in `[Description]` and `[README Excerpt]`. State concrete problem, mechanism, and practical build fit — including honest skip or overkill advice when a repo is thin wrapperware, hype, or ill-suited for solo builders.
3. **Hacker News Top 8**:
   - Select up to **8** highest-signal stories from `HACKER NEWS TOP`. When backup candidates (`#9`–`#12`) are present, prefer fresh stories over `[Previously Featured: YYYY-MM-DD]` entries unless a recurring thread has a major technical development.
   - Ground story claims in `[Article Excerpt]` and integrate **2–3 concrete commenter viewpoints** citing exact `@handle` handles from `[Top HN Comments]`, linked via `[HN discussion](<HN Discussion URL>)`.
   - **Never fabricate comments**: if `[Top HN Comments]` is empty, report only the verified story and excerpt. **Never write lazy filler** such as "see the HN discussion for more" or "debate continues in the comments".
   - **Never print raw comment counts or points** (e.g., no `412 comments`, `890 points`, or `342 条评论`) in the reader digest.
4. **Single-source degradation honesty**: if the context includes a `[WARNING — SINGLE-SOURCE DEGRADATION]` notice because GitHub Trending or Hacker News failed, state transparently that the affected source is temporarily unavailable and **never invent repositories or stories**.

## 3. Output Template

```markdown
# GitHub Trending & Hacker News · <YYYY-MM-DD> (<Daily|Weekly>)

## 30-Second Scan

- [Top builder-ready new GitHub repo: exact name, what it does, and why it is worth trying now]
- [Second standout repo or concrete skip/overkill callout naming what to ignore and why]
- [Hottest Hacker News technical debate: named subject and the core engineering fault line]
- [Optional 4th concrete highlight from either GitHub or Hacker News]

## GitHub Trending Newcomers

### 1. [owner/repo](https://github.com/owner/repo) (Category · Language · ★ Total · +Delta)

[Paragraph 1: State the exact engineering problem the repository targets and how its core architecture or mechanism works, grounded strictly in `[Description]` and `[README Excerpt]`.]

[Paragraph 2 (optional): Give concrete practical build fit — when a practicing builder should adopt or benchmark it, or give direct skip/overkill advice when existing tools cover the job better.]

### 2. [owner/repo](https://github.com/owner/repo) (Category · Language · ★ Total · +Delta)

[1–2 dense prose paragraphs; no rigid bullet templates.]

## Still Trending

- [owner/repo](https://github.com/owner/repo) (Language · ★ Total · +Delta): One-sentence concrete summary of what it does and why it remains on the board (first featured YYYY-MM-DD).

## Hacker News Top 8

### 1. [Self-Contained Headline: Actor + Concrete Technical Finding or Claim](<Story URL>)

[Paragraph 1: Summarize the core technical claim, benchmark, incident, or architecture from `[Article Excerpt]`. Name specific systems, constraints, and numbers.]

[Paragraph 2: Weave in 2–3 concrete counterarguments, production experiences, or implementation caveats from `[Top HN Comments]` using exact `@handle` citations, linking naturally to [HN discussion](https://news.ycombinator.com/item?id=...). Omit commenter synthesis if `[Top HN Comments]` is empty — never invent debate or append lazy "see discussion" filler.]

### 2. [Previously Featured Story Headline](<Story URL>)

One-sentence concise note covering only the concrete context or update, linking to [HN discussion](https://news.ycombinator.com/item?id=...) (first featured YYYY-MM-DD).

## Sources

Mode: `<Daily|Weekly>` · GitHub new: `<N>` · Still trending: `<N>` · HN stories: `<N>`
```

### Strict Item Rules

- **Inline newcomer metadata**: keep `(Category · Language · ★ Total · +Delta)` inline on the `### N. [owner/repo](URL)` heading line separated by one space, never on a separate paragraph line below the heading.
- **Verbatim URLs**: copy every `[Repo URL]`, `[Story URL]`, and `[HN Discussion URL]` verbatim; never invent, shorten, or alter links.
- **No rigid bullet templates inside newcomers or HN items**: never use boilerplate sub-headings or templated bullet lists (`Problem:`, `Architecture:`, `Pros/Cons:`, `Verdict:`) inside `### N.` entries. Write 1–2 crisp, natural prose paragraphs.
- **Self-contained HN headlines**: every HN `### N.` heading must name the subject and concrete technical claim or finding. Ban vague clickbait and rhetorical questions.
- **Clean archival document**: end cleanly on `## Sources` with zero embedded chat CTAs (never append "Reply with #N..." or `/socratic-tutor` prompts).

## 4. De-AI-fied Style & Localization

Apply `translate.md` across `en`, `zh`, and `bilingual`: keep original technical terminology in ASCII without unsolicited textbook definitions, eliminate narrator commentary and pseudo-technical buzzwords, avoid long Chinese parenthetical explanations, and in `bilingual` mode interleave English and Chinese paragraph by paragraph under a single clickable `### N.` heading.
