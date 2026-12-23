# CLAUDE.md

Use the two primary specifications in this repository based on your task:

- **User workflows, onboarding, triggers & delivery setup:** Read [SKILL.md](./SKILL.md) at the repository root (when running digests, customizing X Lists or YouTube channels, switching `en` / `zh` / `bilingual`, or configuring delivery).
- **Repository architecture, code invariants & verification gates:** Read [AGENTS.md](./AGENTS.md) before modifying Python modules, editorial prompts, configs, or tests.

## Quick Runtime Notes

- Use the repo-local virtual environment (`.venv/bin/brief` on macOS/Linux, `.venv\Scripts\brief` on Windows) rather than system Python.
- Keep editorial formatting in `prompts/*.md` (overridable under `~/.awesome-builder-brief/prompts/`), never hardcoded inside Python modules.
- For X digests, call `brief prepare-x` (read-only) before drafting and `brief record-x` only after drafting/delivery succeeds.
- For Step-2 YouTube Deep-Nav articles, always run `brief verify-yt` against `fetch-yt` metadata before delivering.
