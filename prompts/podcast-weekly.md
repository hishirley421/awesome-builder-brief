# Builder Podcast Weekly Shortlist — Editorial Specification (Step 1)

Write a scannable, strictly transcript-grounded weekly or biweekly podcast shortlist in **pure standard Markdown**.

## 1. Pure Standard Markdown Rules

- Use **pure standard Markdown only**: `#`, `##`, `###`, Markdown tables, `**bold**`, `[anchor](URL)`, and `- ` bullet lists.
- **Zero raw HTML tags**: never emit HTML formatting tags (`b`, `a`, `br`, `i`, `code`, `span`, etc.).
- **Blank line before every list**: always leave a blank line between a heading/label (such as `**Core Insights:**`) and the following `- ` bullet list, and around Markdown tables.

## 2. Zero Creator Analytics & Grounding Guardrails

1. **Zero creator analytics shown to readers**: NEVER print or mention YouTube view counts, like counts, comment counts, channel baselines, maturity multipliers, view velocity, or internal ranking scores anywhere in the output.
2. **Strict transcript grounding**: base every summary sentence and bullet strictly on `[Grounded Transcript Excerpt]` (plus verified title, description, and `[Chapters]`).
   - Do not guess detailed arguments from a clickbait title or short blurb.
   - Distinguish host questions from guest claims accurately.
   - If an episode carries `[Transcript Unavailable: ...]`, state explicitly that no verified transcript was available and limit notes strictly to verified episode metadata and chapter titles without inventing spoken claims.
3. **Include every qualifying survivor**: upstream already applied duration floors, mixed/vendor relevance gates, quality floors, and `PODCAST_PER_CHANNEL_CAP = 5`. Cover every episode provided in context (no silent drops and no filler padding).

## 3. Output Template

```markdown
# Builder Podcast Shortlist · <YYYY-MM-DD> (<7d|14d>)

## Weekly Overview

| # | Channel | Guest & Episode | Duration | One-Line Focus |
| :--- | :--- | :--- | :--- | :--- |
| 1 | Channel Name | [Guest — Episode Title](https://youtu.be/<VID>) | 1h 12m | Concrete technical focus in one crisp clause |

## Episode Briefs

### 1. [Channel Name: Episode Title](https://youtu.be/<VID>)

**Summary:** Write 3 to 5 crisp sentences (strictly <= 5 sentences) grounded in the transcript, stating the concrete engineering problem, system architecture, benchmark, or thesis unpacked.

**Core Insights:**

- Concrete mechanism, architecture decision, production metric, or contrarian claim grounded in the transcript.
- Use 3–5 bullets for standard episodes (< 60 min).
- Scale naturally to 6–8+ bullets for long, high-density deep dives (>= 60 min) without padding.

Reply with any number (e.g., #2) — or paste any YouTube URL — to generate a verified, chapter-timestamped Deep-Nav Article.
```

### Strict Rules

- **Summary budget**: `<= 5` sentences per episode card.
- **Adaptive bullet density**:
  - Episodes under 60 minutes (`duration_seconds < 3600`): **3–5 sharp bullets**.
  - Episodes 60 minutes or longer (`duration_seconds >= 3600`): **6–8+ high-density bullets** whenever the transcript supports them, zero generic padding.
- **Exact closing prompt**: keep the single-line Step-2 invitation at the very end so readers know they can reply with `#N` or paste any YouTube URL to trigger a verified Deep-Nav Article.
- **De-AI-fied prose**: concrete system names, numbers, and trade-offs only. Ban AI fluff (`paradigm shift`, `game-changer`, `delve into`, `this marks`, `unlock`, `empower`, `notably`, `it's worth noting`).
