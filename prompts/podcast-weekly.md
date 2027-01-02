# Builder Podcast Weekly Shortlist — Editorial Specification (Step 1)

Write a scannable, strictly grounded weekly or biweekly podcast shortlist in **pure standard Markdown**.

## 1. Pure Standard Markdown Rules

- Use **pure standard Markdown only**: `#`, `##`, `###`, Markdown tables, `**bold**`, `[anchor](URL)`, and `- ` bullet lists.
- **Zero raw HTML tags**: never emit HTML formatting tags (`b`, `a`, `br`, `i`, `code`, `span`, etc.).
- **Blank line before every list**: always leave a blank line between a heading/label (such as `**Core Insights:**`) and the following `- ` bullet list, and around Markdown tables.

## 2. Zero Creator Analytics & Grounding Guardrails

1. **Zero creator analytics shown to readers**: NEVER print or mention YouTube view counts, like counts, comment counts, channel baselines, maturity multipliers, view velocity, or internal ranking scores anywhere in the output.
2. **Strict metadata & transcript grounding**: Step 1 defaults to **metadata-only** (`title`, `description`, `[Chapters]`, `duration`) so transcript fetching and `YOUTUBE_TRANSCRIPT_API_KEY` fallback stay reserved for Step 2 (`brief deep`). Base every summary sentence and bullet strictly on verified episode metadata, official chapter titles, and `[Grounded Transcript Excerpt]` when present.
   - Do not guess or fabricate spoken arguments beyond verified metadata, description, and chapter titles.
   - When `[Grounded Transcript Excerpt]` is present, distinguish host questions from guest claims accurately.
   - When an episode carries `[Metadata Only ...]`, write crisp metadata-grounded notes without emitting a transcript-failure disclaimer. If an episode carries `[Transcript Unavailable: ...]`, state explicitly that no verified transcript was available and limit notes strictly to verified episode metadata and chapter titles without inventing spoken claims.
3. **Include every qualifying survivor**: upstream already applied duration floors, mixed/vendor relevance gates, quality floors, and `PODCAST_PER_CHANNEL_CAP = 5`. Cover every episode provided in context (no silent drops and no filler padding).

## 3. Output Template

```markdown
# Builder Podcast Shortlist · <YYYY-MM-DD> (<7d|14d>)

## Weekly Overview

| # | Channel | Title | Duration |
| :--- | :--- | :--- | ---: |
| 1 | Channel Name | [Original Episode Title](https://youtu.be/<VID>) | 1h 12m |

## Episode Briefs

### 1. [Channel Name: Episode Title](https://youtu.be/<VID>)

**Summary:** Write 3 to 5 crisp sentences (strictly <= 5 sentences) grounded strictly in verified episode metadata, description, chapters (and transcript if provided), stating the concrete engineering problem, system architecture, benchmark, or topics covered.

**Core Insights:**

- Concrete topic, mechanism, architecture decision, production metric, or claim grounded strictly in verified metadata/chapters (or transcript if provided).
- Use 3–5 bullets for standard episodes (< 60 min).
- Scale naturally to 6–8+ bullets for long, high-density deep dives (>= 60 min) without padding.
```

### Strict Rules

- **Non-breaking overview metadata cells**: in `## Weekly Overview` table cells, use Unicode non-breaking space (`U+00A0`) inside multi-word `Channel` names and `1h 10m` `Duration` values (with zero raw HTML tags or HTML entities) so narrow columns do not wrap mid-name or mid-duration.
- **Summary budget**: `<= 5` sentences per episode card.
- **Adaptive bullet density**:
  - Episodes under 60 minutes (`duration_seconds < 3600`): **3–5 sharp bullets** whenever verified metadata/chapters/transcript support them.
  - Episodes 60 minutes or longer (`duration_seconds >= 3600`): **6–8+ high-density bullets** whenever verified metadata/chapters/transcript support them, zero generic padding.
- **Clean archival document**: end cleanly after the last episode card — do NOT embed interactive chat prompts (e.g., "Reply with #N..." or "回复任意编号...") inside the Markdown document body.
- **Invisible Technical Editor style**: follow `translate.md` — concrete system names, mechanisms, numbers, and trade-offs only; zero narrator filler (`坦诚复盘`, `最有反差的一点`, `坦言`), zero four-character pseudo-abstractions, and zero long Chinese parenthetical explanations. Ban AI fluff (`paradigm shift`, `game-changer`, `delve into`, `this marks`, `unlock`, `empower`, `notably`, `it's worth noting`).
