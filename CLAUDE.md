# CLAUDE.md

Use the two primary specifications in this repository based on your task:

- **User workflows, onboarding, triggers & delivery setup:** Read [SKILL.md](./SKILL.md) at the repository root (when running unified Morning Briefs, single-source digests, Deep-Dives, customizing X Lists / YouTube channels / blogs, switching `en` / `zh` / `bilingual`, or configuring delivery).
- **Repository architecture, code invariants & verification gates:** Read [AGENTS.md](./AGENTS.md) before modifying Python modules, editorial prompts, configs, hooks, or tests.

## Quick Runtime Notes

- Use the repo-local virtual environment (`.venv/bin/brief` on macOS/Linux, `.venv\Scripts\brief` on Windows) rather than system Python. The CLI exposes 6 user commands (`morning`, `deep`, `source`, `config`, `doctor`, `update`), and maintainer tasks run via `python -m builder_brief.maintainer` (`feed-build`, `sync-roster`).
- Keep editorial formatting in `prompts/*.md` (overridable under `~/.awesome-builder-brief/prompts/`), never hardcoded inside Python modules.
- For `morning`, `morning x`, `morning blog`, and `morning gh-hn`, call `brief morning [scope] --prepare` (strictly read-only) before drafting, and `brief morning [scope] --record --input <draft.md>` only after drafting and delivery succeed.
- For Step-2 YouTube Deep-Nav articles, always prepare metadata with `brief deep <url> --prepare --out /tmp/yt_fetch.json` and run `brief deep --verify --input <draft.md> --meta /tmp/yt_fetch.json` before delivering.
