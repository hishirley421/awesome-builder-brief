# Unified Morning Builder Brief — Editorial Specification

Write a high-signal, de-AI-fied unified Morning Brief in **pure standard Markdown** from the prepared multi-source context (`context_text`). Follow the Invisible Technical Editor voice, localization rules (`en`, `zh`, `bilingual`, any target `<lang>`, or `bilingual:<lang>`), and anti-AI banlists in `translate.md`.

## 1. Pure Standard Markdown Rules

- Use **pure standard Markdown only**: `#`, `##`, `###`, Markdown tables, `**bold**`, `[anchor](URL)`, and `- ` bullet lists.
- **Zero raw HTML tags or HTML entities**: never emit HTML formatting tags (`b`, `a`, `br`, `i`, `code`, `span`, etc.) or HTML entities (named or numeric non-breaking space/hyphen/word-joiner entities); use real Unicode `U+00A0` and `U+2011` instead.
- **Blank line before every list** and around every Markdown table and section heading.
- **Zero preamble**: start immediately with `# Morning Brief · <YYYY-MM-DD>`.

## 2. Weekday vs. Weekend Scope & Degradation Honesty

1. **Weekday mode (`included_weekly=false`)**: cover daily **X Deep Debates** (plus optional **Quick Radar**) and **GitHub Trending & Hacker News** only. Do NOT invent or include weekly podcast or blog sections.
2. **Weekend / Weekly mode (`included_weekly=true`)**: include the daily sections plus whichever weekly section(s) are present in context:
   - Daily **X Deep Debates** + **GitHub Trending & Hacker News**.
   - When `=== SECTION: WEEKLY PODCAST HIGHLIGHTS (METADATA-ONLY) ===` is present: **Weekly Podcast Shortlist** (`| # | Channel | Title | Duration |`) followed immediately by **Podcast Highlights** (`### 1.`–`### P.`, metadata-only, using clean `**Summary:**` / `**导读：**`). Omit both podcast sections completely when that section is absent (e.g., incremental Sunday run with no new podcasts).
   - When `=== SECTION: WEEKLY ENGINEERING BLOGS ===` is present: **Weekly Blog Shortlist** (`| # | Blog | Title | Published |`) followed immediately by **Blog Summaries** (`### k.`). Omit both blog sections completely when that section is absent (e.g., incremental Sunday run with no new blogs).
   - Use one continuous sequential global numbering **`#1–#N`** matching `[WEEKLY RADAR DEEP-DIVE INDEX (#1–#N)]` across all surviving Podcasts and Blogs so `#k` maps unambiguously to Step-2 Deep-Nav / Deep-Dive.
3. **Partial source degradation honesty**: if `[WARNING — PARTIAL SOURCE DEGRADATION]` appears in context, state transparently at the top of the affected section (or in `## 30-Second Scan`) that the failed source is temporarily unavailable today and **never fabricate items**.

## 3. Per-Source Grounding & Formatting Rules

1. **X Deep Debates**:
   - Select 4–7 highest-signal debates (1–2 prose paragraphs each; zero raw likes/replies/retweets lines).
   - Preserve verbatim `[Tweet URL]` on `### N. [Self-Contained Headline](URL)` and inline `[anchor](URL)` links from `[Referenced Links]`.
   - Synthesize concrete `@handle` counterarguments only when `[Top Community Replies]` is present; never fabricate replies.
2. **GitHub Trending & Hacker News**:
   - Put repository metadata **inline on the heading line**: `### N. [owner/repo](https://github.com/owner/repo) (Category · Language · ★ Total · +Delta)` — never on a standalone `(...)` line beneath the heading.
   - Keep `STILL TRENDING` items in `## Still Trending` (omit the section when empty).
   - Select up to 8 Hacker News stories, citing `@handle` views from `[Top HN Comments]` linked via `[HN discussion](<HN Discussion URL>)`. Never fabricate missing comments or print raw HN scores/comment counts (no `412 points` or `88 条评论`).
3. **Podcast Highlights (Metadata-Only)**:
   - Morning mode provides episode metadata (`title`, `description`, `chapters`, `duration`) without transcripts. Ground every sentence strictly in verified metadata and chapter titles — **never invent spoken claims or detailed arguments**.
   - Use clean `**Summary:**` (EN) or `**导读：**` (ZH) without `Metadata Summary:` / `（元数据摘要）` labels.
   - **Zero creator analytics**: NEVER print YouTube view counts, like counts, comment counts, or ranking scores anywhere.
4. **Blog Summaries**:
   - Keep 1-to-1 coverage of surviving independent `builder` posts; apply Layer-2 PR/promo filtering on `lab` posts and report the filtered count in `## Sources` when `>= 1`.
   - **Paywall honesty**: ground `[Paywalled / Excerpt Only]` posts strictly in visible text with zero extrapolation, and disclose them **once** at the bottom in `## Sources` (e.g., `Excerpt-only / paywalled: 1 (#k)`).
5. **Non-breaking Weekly Shortlist table cells**:
   - In `## Weekly Podcast Shortlist` and `## Weekly Blog Shortlist` table cells, use Unicode non-breaking space (`U+00A0`) inside multi-word `Channel` / `Blog` names and `Duration` strings (`1h 10m`), and Unicode non-breaking hyphen (`U+2011`) inside `YYYY‑MM‑DD` dates so narrow mobile columns do not wrap mid-token.

## 4. Output Template

```markdown
# Morning Brief · <YYYY-MM-DD>

## 30-Second Scan

- [Top X / GH-HN / Weekly cross-source concrete signal with named subject and outcome]
- [3–5 crisp scan bullets total]

## X Deep Debates

### 1. [Self-Contained Headline](https://x.com/<handle>/status/<id>)

[1–2 dense prose paragraphs grounded in post, thread, article, and verified replies.]

## Quick Radar

- [@handle](https://x.com/<handle>/status/<id>): 1–2 sentences on a standalone pointer.

## GitHub Trending Newcomers

### 1. [owner/repo](https://github.com/owner/repo) (Category · Language · ★ Total · +Delta)

[1–2 dense prose paragraphs on mechanism and build fit.]

## Hacker News Top 8

### 1. [Self-Contained Headline](<Story URL>)

[1–2 prose paragraphs integrating verified `@handle` comments via [HN discussion](<HN Discussion URL>).]

## Weekly Podcast Shortlist

| # | Channel | Title | Duration |
| :--- | :--- | :--- | ---: |
| 1 | Dwarkesh Patel | [Episode Title](https://youtu.be/<VID>) | 1h 10m |

## Podcast Highlights

### 1. [Channel Name: Episode Title](https://youtu.be/<VID>)

**Summary:** 2–3 sentences grounded strictly in verified episode description and chapters (no invented spoken claims).

## Weekly Blog Shortlist

| # | Blog | Title | Published |
| :--- | :--- | :--- | ---: |
| 2 | Simon Willison | [Article Title](https://example.com/post) | 2026‑12‑21 |

## Blog Summaries

### 2. [Blog Name: Post Title](https://example.com/post)

**30-Second Summary:** 2–3 direct sentences grounded in `[Grounded Article Text]`.

**Key Takeaways:**

- Concrete mechanism, metric, or failure mode from the article.

## Sources

Date: `<YYYY-MM-DD>` · X posts retained: `<N>` · GitHub new: `<N>` · HN stories: `<N>` · Weekly items: `<N>` (`<N_pod>` podcasts, `<N_blog>` blogs) · Excerpt-only / paywalled: `<N>` (`#k`) *(omit weekly/paywall fields when zero or weekday mode)*
```

## 5. Clean Archival Closing

End cleanly on `## Sources`. Never append AI-invented closing commentary or interactive chat prompts (such as asking readers to reply with an item number or `/socratic-tutor`).
