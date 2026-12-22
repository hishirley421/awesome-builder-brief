from __future__ import annotations

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
SCRIPTS_DIR = REPO_ROOT / "scripts"
for _p in (str(SRC_DIR), str(SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from builder_brief.config import load_prompts, load_starter_sources, resolve_bundled_text  # noqa: E402
from builder_brief.roster_sync import (  # noqa: E402
    X_ROSTER_END,
    X_ROSTER_START,
    YT_ROSTER_END,
    YT_ROSTER_START,
    render_x_roster_markdown,
    render_youtube_roster_markdown,
)
from builder_brief.verify_digest import verify_deep_nav_markdown  # noqa: E402
from check_repo_hygiene import check_repo  # noqa: E402

_FORBIDDEN_HTML_TAGS = ("<b>", "</b>", "<a href=", "<br>", "<br/>", "<i>", "<code>")
_COMPANION_REPO_URL = "https://github.com/shirleyisdoingrightthings/youtube-transcript-scraper-and-summary"


def _extract_marker_body(text: str, start_marker: str, end_marker: str) -> str:
    pattern = re.compile(rf"{re.escape(start_marker)}(.*?){re.escape(end_marker)}", re.DOTALL)
    match = pattern.search(text)
    if not match:
        raise AssertionError(f"Missing marker pair {start_marker} ... {end_marker}")
    return match.group(1).strip()


class PromptsSamplesAndDocsTests(unittest.TestCase):
    def test_all_prompts_load_and_use_pure_markdown_without_feishu_html_whitelist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            prompts = load_prompts(
                ["x-digest", "podcast-weekly", "podcast-deep-nav", "translate"],
                user_dir=Path(tmp),
                repo_root=REPO_ROOT,
            )

        self.assertEqual(
            set(prompts.keys()),
            {"x-digest", "podcast-weekly", "podcast-deep-nav", "translate"},
        )
        for name, content in prompts.items():
            self.assertTrue(content.strip(), f"Prompt {name!r} must not be empty")
            lowered = content.lower()
            for tag in _FORBIDDEN_HTML_TAGS:
                self.assertNotIn(
                    tag,
                    lowered,
                    f"Prompt {name!r} must use pure standard Markdown without HTML tag {tag!r}",
                )

        x_prompt = prompts["x-digest"]
        self.assertIn("30-Second Scan", x_prompt)
        self.assertIn("Quick Radar", x_prompt)
        self.assertIn("Sources", x_prompt)
        self.assertIn("blank line", x_prompt.lower())
        self.assertIn("fabricat", x_prompt.lower())

        weekly_prompt = prompts["podcast-weekly"]
        self.assertIn("Weekly Overview", weekly_prompt)
        self.assertIn("6–8+", weekly_prompt)
        self.assertIn("view", weekly_prompt.lower())
        self.assertIn("like", weekly_prompt.lower())
        self.assertIn("Deep-Nav", weekly_prompt)

        deep_prompt = prompts["podcast-deep-nav"]
        self.assertIn("Layer-2", deep_prompt)
        self.assertIn("proper noun", deep_prompt.lower())
        self.assertIn(_COMPANION_REPO_URL, deep_prompt)
        self.assertIn("https://youtu.be/", deep_prompt)

        translate_prompt = prompts["translate"]
        for mode_tok in ("en", "zh", "bilingual"):
            self.assertIn(mode_tok, translate_prompt)

    def test_sample_deep_nav_passes_deterministic_timestamp_verifier(self) -> None:
        x_sample = resolve_bundled_text("samples", "sample-x-digest.md", repo_root=REPO_ROOT)
        weekly_sample = resolve_bundled_text("samples", "sample-podcast-weekly.md", repo_root=REPO_ROOT)
        deep_sample = resolve_bundled_text("samples", "sample-podcast-deep-nav.md", repo_root=REPO_ROOT)
        x_sample_zh = resolve_bundled_text("samples", "sample-x-digest.zh-CN.md", repo_root=REPO_ROOT)
        weekly_sample_zh = resolve_bundled_text("samples", "sample-podcast-weekly.zh-CN.md", repo_root=REPO_ROOT)
        deep_sample_zh = resolve_bundled_text("samples", "sample-podcast-deep-nav.zh-CN.md", repo_root=REPO_ROOT)

        for label, sample_text in (
            ("sample-x-digest.md", x_sample),
            ("sample-podcast-weekly.md", weekly_sample),
            ("sample-podcast-deep-nav.md", deep_sample),
            ("sample-x-digest.zh-CN.md", x_sample_zh),
            ("sample-podcast-weekly.zh-CN.md", weekly_sample_zh),
            ("sample-podcast-deep-nav.zh-CN.md", deep_sample_zh),
        ):
            self.assertTrue(sample_text.strip(), f"{label} must not be empty")
            lowered = sample_text.lower()
            for tag in _FORBIDDEN_HTML_TAGS:
                self.assertNotIn(tag, lowered, f"{label} must not contain raw HTML {tag!r}")

        expected_vid = "Ghu6Od2nCuA"
        for deep_label, deep_text in (
            ("sample-podcast-deep-nav.md", deep_sample),
            ("sample-podcast-deep-nav.zh-CN.md", deep_sample_zh),
        ):
            self.assertIn(f"https://youtu.be/{expected_vid}", deep_text, deep_label)
            ok, errors = verify_deep_nav_markdown(
                deep_text,
                video_id=expected_vid,
                duration_seconds=9229,
            )
            self.assertTrue(ok, msg=f"verify_deep_nav_markdown failed for {deep_label}: {errors}")
            self.assertEqual(errors, [], deep_label)

            chapter_headings = re.findall(
                rf"^##\s+\[(?:\d+:)?\d{{2}}:\d{{2}}\]\(https://youtu\.be/{expected_vid}\?t=\d+\)\s+.+$",
                deep_text,
                flags=re.MULTILINE,
            )
            self.assertGreaterEqual(len(chapter_headings), 4, deep_label)
            self.assertIn(_COMPANION_REPO_URL, deep_text, deep_label)

    def test_bilingual_readmes_contain_roster_markers_niche_cta_and_pass_hygiene(self) -> None:
        starter = load_starter_sources(repo_root=REPO_ROOT)
        list_id = str(starter["x"]["list_id"])
        self.assertEqual(list_id, "2122626655709729074")
        channels = list(starter["youtube_channels"])
        self.assertEqual(len(channels), 16)

        roster_file = REPO_ROOT / "config" / "x-starter-roster.json"
        x_members = []
        if roster_file.is_file():
            loaded_roster = json.loads(roster_file.read_text(encoding="utf-8"))
            if isinstance(loaded_roster, dict) and isinstance(loaded_roster.get("members"), list):
                x_members = loaded_roster["members"]
        expected_x_block = render_x_roster_markdown(x_members, list_id).strip()
        expected_yt_block = render_youtube_roster_markdown(channels).strip()

        en_readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        zh_readme = (REPO_ROOT / "README.zh-CN.md").read_text(encoding="utf-8")

        for fname, text in (("README.md", en_readme), ("README.zh-CN.md", zh_readme)):
            self.assertIn(X_ROSTER_START, text, fname)
            self.assertIn(X_ROSTER_END, text, fname)
            self.assertIn(YT_ROSTER_START, text, fname)
            self.assertIn(YT_ROSTER_END, text, fname)
            self.assertIn(f"https://x.com/i/lists/{list_id}", text, fname)
            self.assertEqual(_extract_marker_body(text, X_ROSTER_START, X_ROSTER_END), expected_x_block, fname)
            self.assertEqual(_extract_marker_body(text, YT_ROSTER_START, YT_ROSTER_END), expected_yt_block, fname)
            for ch in channels:
                handle = str(ch["handle"]).lstrip("@")
                self.assertIn(f"https://www.youtube.com/@{handle}", text, f"{fname} missing {handle}")
            self.assertIn(_COMPANION_REPO_URL, text, fname)

        self.assertIn("README.zh-CN.md", en_readme)
        self.assertIn("README.md", zh_readme)
        for fname, text, expected_assets, expected_samples in (
            (
                "README.md",
                en_readme,
                (
                    "docs/assets/sample-x-digest.webp",
                    "docs/assets/sample-podcast-weekly.webp",
                    "docs/assets/sample-podcast-deep-nav.webp",
                ),
                (
                    "samples/sample-x-digest.md",
                    "samples/sample-podcast-weekly.md",
                    "samples/sample-podcast-deep-nav.md",
                ),
            ),
            (
                "README.zh-CN.md",
                zh_readme,
                (
                    "docs/assets/sample-x-digest-zh.webp",
                    "docs/assets/sample-podcast-weekly-zh.webp",
                    "docs/assets/sample-podcast-deep-nav-zh.webp",
                ),
                (
                    "samples/sample-x-digest.zh-CN.md",
                    "samples/sample-podcast-weekly.zh-CN.md",
                    "samples/sample-podcast-deep-nav.zh-CN.md",
                ),
            ),
        ):
            self.assertIn("actions/workflows/ci.yml/badge.svg", text, fname)
            self.assertIn("actions/workflows/generate-feeds.yml/badge.svg", text, fname)
            self.assertIn("License-MIT", text, fname)
            self.assertIn("Python-3.9", text, fname)
            for asset_name in expected_assets:
                self.assertIn(asset_name, text, f"{fname} missing {asset_name}")
                self.assertTrue((REPO_ROOT / asset_name).is_file(), f"Missing preview asset {asset_name}")
            for sample_name in expected_samples:
                self.assertIn(sample_name, text, f"{fname} missing {sample_name}")
                self.assertTrue((REPO_ROOT / sample_name).is_file(), f"Missing sample file {sample_name}")
            self.assertIn("X List", text, fname)
            self.assertIn("YouTube", text, fname)
        self.assertIn("personal", en_readme.lower())

        claude_md = (REPO_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
        agents_md = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("SKILL.md", claude_md)
        self.assertIn("AGENTS.md", claude_md)
        self.assertIn("SKILL.md", agents_md)
        self.assertLess(len(agents_md.splitlines()), 120)

        hygiene_errors = check_repo(REPO_ROOT)
        self.assertEqual(hygiene_errors, [], msg="\n".join(hygiene_errors))


if __name__ == "__main__":
    unittest.main()
