# Podcast Deep-Nav Article — Editorial & Verification Specification (Step 2)

Transform a single verified YouTube transcript and its precomputed timestamped chapter buckets into a dense, de-AI-fied Deep-Nav engineering article in **pure standard Markdown** (~700–1,400 English words or ~1,000–2,000 Chinese characters, scaled naturally to episode depth).

## 1. Pure Standard Markdown Rules

- Use **pure standard Markdown only**: `#`, `##`, `**bold**`, `[anchor](URL)`, and `- ` bullet lists.
- **Zero raw HTML tags**: never emit HTML formatting tags (`b`, `a`, `br`, `i`, `code`, `span`, etc.).
- **Blank line before every list** and around every section heading.

## 2. Required Article Structure

Follow this exact structure so readers can grasp the core thesis in 60 seconds and jump straight to exact video moments to verify details:

```markdown
# [Specific Descriptive Episode Title](https://youtu.be/<VID>)

One-sentence thesis capturing the central technical claim, trade-off, or engineering lesson of the talk.

## Guest & Context

2–3 sentences explaining who is speaking, what system/lab/company they built or lead, and what concrete problem frames the discussion.

## Core Takeaways

- 3–6 substantive bullets capturing the episode's intellectual spine (core thesis, concrete mechanisms, numbers embedded as supporting evidence, and real limits) — not a raw statistics dump.

## [MM:SS](https://youtu.be/<VID>?t=<S>) Chapter Title

Connected editorial prose unpacking the concrete technical mechanism, real numbers, code/system names, and primary examples in this segment — zero narrator commentary ("Jump to this exchange...", "本节最硬核的案例...") and zero long Chinese parenthetical explanations.
```

- Include **4–8 chapter headings** (minimum 3 required by the Layer-3 verifier).
- For episodes 1 hour or longer, timestamps >= 3600s format as `[H:MM:SS](https://youtu.be/<VID>?t=<S>)`.
- Optionally end with a single-line cross-link for readers who want full verbatim transcripts or illustrated publication workflows:
  `Need a full verbatim transcript or illustrated deep-dive edition? Explore [youtube-transcript-scraper-and-summary](https://github.com/hishirley421/youtube-transcript-scraper-and-summary).`

## 3. Layer-2 Verification Rules (Mandatory Audit Before Output)

Run this audit carefully before emitting your final Markdown:

1. **Strict Transcript Grounding**: every benchmark, architecture claim, tool/model name, anecdote, and quote must trace directly to the provided `[Timestamped Chapter / Segment Buckets]` or `[Grounded Timestamped Transcript]`. Leave unmentioned numbers or details out.
2. **Proper-Noun Audit (ASR Guard)**: speech-to-text transcripts frequently misspell people, labs, models, benchmarks, and repositories. Cross-check every proper noun against `[YouTube Deep-Nav Video Metadata]` (`title`, `channel`, `description`, `[Official Chapters]`). When a proper noun stays ambiguous and a web search tool is available interactively, verify exact spelling before publishing; in offline/headless mode, do not guess unverified spellings.
3. **Host vs. Guest Attribution**: strictly separate host questions or hypothetical prompts from guest claims and empirical findings.
4. **Exact Timestamp & URL Integrity (Checked Deterministically by Layer-3 `brief deep --verify`)**:
   - Use the exact `video_id` from metadata (`https://youtu.be/<VID>?t=<S>` or `https://www.youtube.com/watch?v=<VID>&t=<S>s`). Never emit placeholder strings (`TBD`, `VIDEO_ID`, `<VID>`, `<S>`).
   - Select timestamps directly from the precomputed `[Timestamped Chapter / Segment Buckets]` or verified transcript line anchors.
   - Display label `[MM:SS]` (or `[H:MM:SS]`) **must match integer `S` to the exact second** (e.g., `[04:15]` requires `?t=255`; `[1:02:05]` requires `?t=3725`).
   - Enforce `0 <= S < duration_seconds`.
   - Keep all chapter jump headings in **strictly monotonically increasing order** (`t1 < t2 < t3 < ...`).
   - If using inline timestamp links inside body prose, ensure every YouTube `?t=<S>` link also targets the verified `video_id` with valid in-bounds integer seconds.
5. **Invisible Technical Editor Style**: follow `translate.md` — direct, concrete technical prose faithful to the speakers' reasoning and terminology without unsolicited textbook definitions, narrator framing, four-character pseudo-abstractions, long Chinese parenthetical explanations, or AI clichés (`this marks`, `this signals`, `paradigm shift`, `game-changer`, `delve into`, `revolutionize`, `unlock`, `empower`, `notably`, `undoubtedly`, `it's worth noting`, `a testament to`, `in a rapidly evolving`).
