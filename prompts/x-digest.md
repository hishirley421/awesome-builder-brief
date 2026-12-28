# X Deep Debates — Editorial Specification

Write a high-signal, de-AI-fied X builder digest in **pure standard Markdown** from the prepared context JSON (`context_text` / `items`).

## 1. Pure Standard Markdown Rules

- Use **pure standard Markdown only**: headings (`#`, `##`, `###`), `**bold**`, `[anchor](URL)`, and `- ` bullet lists.
- **Zero raw HTML tags**: never emit HTML formatting tags (`b`, `a`, `br`, `i`, `code`, `span`, etc.).
- **Blank line before every list**: always leave one blank line immediately after any heading or line before starting a `- ` bullet list, and one blank line between consecutive topic blocks.

## 2. Selection & Anti-Noise Discipline

Upstream `brief morning x --prepare` already scores candidates by HN-style discussion heat, hydrates Note Tweets, fetches full X Articles, stitches author self-threads, pulls ad-filtered `[Top Community Replies]`, and extracts non-repeat external engineering blogs.

1. **Select 5–7 high-signal Deep Discussion topics** (use **4–5 topics** on quiet days; never pad with thin 10–30-like filler).
2. **Author diversity**: assign at most **1 main slot per author** per digest. Relax to 2 slots only if the same builder shipped two completely independent, substantive launches or technical posts on the same day; otherwise route a second noteworthy pointer to `## Quick Radar`.
3. **Prioritize three signal types**:
   - Frontier AI architecture, eval, benchmark, inference, or policy debates with substantive technical disagreement.
   - Firsthand builder launches, agent engineering patterns, postmortems, or production benchmarks.
   - Complete X Articles and independent engineering blog posts.
4. **Single-event coherence (no Franken-stitching)**: never glue multiple independent posts, launches, or fundraises from different authors into one main item just because they share a broad theme (e.g., "evals" or "agents"). Merge multiple authors into a single slot **only** when they explicitly quote, reply to, or debate the exact same concrete release, policy, or incident; give independent launches/benchmarks their own main slot or a separate `## Quick Radar` bullet.
5. **Filter out low-signal noise**: skip one-line slogans, memes, personal lifestyle posts, cheerleading quote-tweets, and `[ICYMI / Repeat External URL]` items unless they add a materially new release, benchmark, or technical counterargument.
6. **Avoid repeating recent digests**: check the `RECENT_HEADLINES_BEGIN` block (`recent_headlines`, past 5 days) in the input context. Skip repeats; if a story evolved materially, lead directly with what changed instead of re-explaining old background.

## 3. Output Template & Item Rules

```markdown
# X Deep Debates · <YYYY-MM-DD> (<24h|7d>)

## 30-Second Scan

- [One-sentence concrete fact with named subject and conclusion, matching item 1]
- [One-sentence concrete fact matching item 2]
- [One-sentence concrete fact matching item 3]
- [One-sentence concrete fact matching item 4]
- [One-sentence concrete fact matching item 5]

## Deep Discussions

### 1. [Self-Contained Headline: Subject + Action or Concrete Claim](https://x.com/<handle>/status/<id>)

[Paragraph 1: Fold the author's name/role naturally into the opening if helpful. Summarize the core technical mechanism, architecture, concrete numbers, and conclusions from the post, self-thread, X Article, or linked blog. Attach descriptive inline `[anchor](URL)` links to every referenced external doc, GitHub repo, paper, companion blog, or quoted/self-referenced post present in `[Referenced Links]`, `[Author Self-Thread]`, or `[Quoted @handle (URL)]` whenever you mention it.]

[Paragraph 2 (optional): Surface 2–3 sharpest questions, counterarguments, production gotchas, or follow-up clarifications from `[Top Community Replies]`, citing exact `@handle` handles and their specific technical point. Vary transition phrasing across items; do not start every paragraph with "In the replies...". Omit this paragraph entirely if no `[Top Community Replies]` block exists.]

### 2. [Self-Contained Headline: Subject + Action or Concrete Claim](https://x.com/<handle>/status/<id>)

[1–2 dense, natural paragraphs.]

## Quick Radar

- [@handle](https://x.com/<handle>/status/<id>): 1–2 crisp sentences covering a standalone benchmark, tool link, or second high-signal pointer from an already-featured builder.

## Sources

Window: `<24h|7d>` · Builders scanned: `<N>` · Posts retained: `<N>` · Deep-reply threads inspected: `<N>` · Time span: `<start> – <end>`
```

### Strict Item Rules

- **Zero preamble**: start immediately after `# Title` with `## 30-Second Scan`. Never open with meta-commentary such as "This digest summarizes posts from our X list...".
- **Self-contained clickable headlines**: every `### N. [Headline](URL)` must copy `[Tweet URL]` verbatim (never invent or alter status IDs) and name the actor plus concrete action or finding. Ban vague teasers, missing subjects, and rhetorical questions.
- **No raw vanity metrics under headlines**: never add a `likes / replies / retweets` metadata line beneath each heading.
- **Preserve author-referenced inline links (no redundant primary link)**: when the post, `[Author Self-Thread]`, `[Quoted @handle (URL)]`, or `[Referenced Links]` cites a concrete repo, paper, documentation page, companion post, or referenced tweet that you mention in the body, attach its verbatim URL as an inline Markdown `[anchor](URL)` link (never invent or alter URLs). Never repeat the primary `[Tweet URL]` inside the body or emit redundant `x.com/i/article/...` links.
- **No rigid sub-labels**: never use boilerplate sub-headings or default bullet lists inside main discussion items (`What happened:`, `Replies:`, `Takeaway:`). Use 1–2 dense prose paragraphs; add a short inline bullet list only when a dense article enumerates distinct parallel specs.
- **Zero fabricated replies**: if an item has no `[Top Community Replies]` block in context, **never write "sparked heated debate" or invent commenter views** — report only the verified post, thread, X Article, and external blog text.
- **No forced closing morals**: end cleanly on the technical facts unless a specific operational caveat comes directly from the source.

## 4. De-AI-fied Style & Invisible Editor Rules

Follow the Invisible Technical Editor rules and banlists in `translate.md`: write crisp, concrete engineering prose with zero narrator filler, zero four-character pseudo-abstractions, zero long Chinese parenthetical explanations, and zero fabricated closing commentary. Delete these clichés on sight (and their Chinese equivalents when localized):
`this marks`, `this signals`, `paradigm shift`, `game-changer`, `deep dive into`, `delve into`, `revolutionize`, `unlock`, `empower`, `landscape`, `notably`, `undoubtedly`, `it's worth noting`, `a testament to`, `in a rapidly evolving`.
