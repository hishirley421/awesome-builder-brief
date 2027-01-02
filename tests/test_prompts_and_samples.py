from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
SCRIPTS_DIR = REPO_ROOT / "scripts"
for _p in (str(SRC_DIR), str(SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from builder_brief.config import load_prompts, load_starter_sources, resolve_bundled_text
from builder_brief.roster_sync import (
    BLOG_ROSTER_END,
    BLOG_ROSTER_START,
    X_ROSTER_END,
    X_ROSTER_START,
    YT_ROSTER_END,
    YT_ROSTER_START,
    render_blog_roster_markdown,
    render_x_roster_markdown,
    render_youtube_roster_markdown,
)
from builder_brief.verify_digest import verify_deep_nav_markdown
from check_repo_hygiene import check_repo

_FORBIDDEN_HTML_TAGS = ("<b>", "</b>", "<a href=", "<br>", "<br/>", "<i>", "<code>")
_FORBIDDEN_HTML_ENTITIES = ("&nbsp;", "&#8209;", "&#8288;")
_COMPANION_REPO_URL = "https://github.com/hishirley421/youtube-transcript-scraper-and-summary"
_SOCRATIC_TUTOR_URL = "https://github.com/janestreet/agent_skills/tree/main/socratic-tutor"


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
                [
                    "x-digest",
                    "podcast-weekly",
                    "podcast-deep-nav",
                    "blog-weekly",
                    "blog-deep-dive",
                    "gh-hn",
                    "morning-brief",
                    "translate",
                ],
                user_dir=Path(tmp),
                repo_root=REPO_ROOT,
            )

        self.assertEqual(
            set(prompts.keys()),
            {
                "x-digest",
                "podcast-weekly",
                "podcast-deep-nav",
                "blog-weekly",
                "blog-deep-dive",
                "gh-hn",
                "morning-brief",
                "translate",
            },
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
            for entity in _FORBIDDEN_HTML_ENTITIES:
                self.assertNotIn(
                    entity,
                    lowered,
                    f"Prompt {name!r} must not contain HTML entity {entity!r}",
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
        self.assertIn("U+00A0", weekly_prompt)
        self.assertNotIn("Reply with any number", weekly_prompt)

        deep_prompt = prompts["podcast-deep-nav"]
        self.assertIn("Layer-2", deep_prompt)
        self.assertIn("proper noun", deep_prompt.lower())
        self.assertIn(_COMPANION_REPO_URL, deep_prompt)
        self.assertIn("https://youtu.be/", deep_prompt)

        blog_weekly_prompt = prompts["blog-weekly"]
        self.assertIn("Weekly Overview", blog_weekly_prompt)
        self.assertIn("Article Briefs", blog_weekly_prompt)
        self.assertIn("paywall", blog_weekly_prompt.lower())
        self.assertIn("2,500", blog_weekly_prompt)
        self.assertIn("3,500", blog_weekly_prompt)
        self.assertIn("Filtered lab PR/updates", blog_weekly_prompt)
        self.assertIn("U+00A0", blog_weekly_prompt)
        self.assertIn("U+2011", blog_weekly_prompt)
        self.assertNotIn("Reply with any number", blog_weekly_prompt)

        blog_deep_prompt = prompts["blog-deep-dive"]
        self.assertIn("paywall", blog_deep_prompt.lower())
        self.assertIn("intellectual spine", blog_deep_prompt.lower())
        self.assertNotIn("Want to drill into", blog_deep_prompt)

        gh_hn_prompt = prompts["gh-hn"]
        self.assertIn("30-Second Scan", gh_hn_prompt)
        self.assertIn("GitHub Trending Newcomers", gh_hn_prompt)
        self.assertIn("Hacker News Top 8", gh_hn_prompt)
        self.assertIn("Sources", gh_hn_prompt)
        self.assertIn("fabricat", gh_hn_prompt.lower())
        self.assertIn(
            "### 1. [owner/repo](https://github.com/owner/repo) (Category · Language · ★ Total · +Delta)",
            gh_hn_prompt,
        )
        self.assertIn(
            "### 2. [owner/repo](https://github.com/owner/repo) (Category · Language · ★ Total · +Delta)",
            gh_hn_prompt,
        )
        self.assertNotRegex(
            gh_hn_prompt,
            r"(?m)^\(Category · Language · ★ Total · \+Delta\)$",
        )

        morning_prompt = prompts["morning-brief"]
        self.assertIn("Weekly Podcast Shortlist", morning_prompt)
        self.assertIn("Podcast Highlights", morning_prompt)
        self.assertIn("Weekly Blog Shortlist", morning_prompt)
        self.assertIn("Blog Summaries", morning_prompt)
        self.assertNotIn("## Weekly Radar", morning_prompt)
        self.assertIn("U+00A0", morning_prompt)
        self.assertIn("U+2011", morning_prompt)
        self.assertIn("PARTIAL SOURCE DEGRADATION", morning_prompt)
        self.assertNotIn("Reply with any number", morning_prompt)

        translate_prompt = prompts["translate"]
        for mode_tok in ("en", "zh", "bilingual"):
            self.assertIn(mode_tok, translate_prompt)
        self.assertIn("Invisible Technical Editor", translate_prompt)

    def test_sample_deep_nav_passes_deterministic_timestamp_verifier(self) -> None:
        x_sample = resolve_bundled_text("samples", "sample-x-digest.md", repo_root=REPO_ROOT)
        weekly_sample = resolve_bundled_text("samples", "sample-podcast-weekly.md", repo_root=REPO_ROOT)
        deep_sample = resolve_bundled_text("samples", "sample-podcast-deep-nav.md", repo_root=REPO_ROOT)
        blog_weekly_sample = resolve_bundled_text("samples", "sample-blog-weekly.md", repo_root=REPO_ROOT)
        blog_deep_sample = resolve_bundled_text("samples", "sample-blog-deep-dive.md", repo_root=REPO_ROOT)
        gh_hn_sample = resolve_bundled_text("samples", "sample-gh-hn.md", repo_root=REPO_ROOT)
        x_sample_zh = resolve_bundled_text("samples", "sample-x-digest.zh-CN.md", repo_root=REPO_ROOT)
        weekly_sample_zh = resolve_bundled_text("samples", "sample-podcast-weekly.zh-CN.md", repo_root=REPO_ROOT)
        deep_sample_zh = resolve_bundled_text("samples", "sample-podcast-deep-nav.zh-CN.md", repo_root=REPO_ROOT)
        blog_weekly_sample_zh = resolve_bundled_text("samples", "sample-blog-weekly.zh-CN.md", repo_root=REPO_ROOT)
        blog_deep_sample_zh = resolve_bundled_text("samples", "sample-blog-deep-dive.zh-CN.md", repo_root=REPO_ROOT)
        gh_hn_sample_zh = resolve_bundled_text("samples", "sample-gh-hn.zh-CN.md", repo_root=REPO_ROOT)
        morning_sample = resolve_bundled_text("samples", "sample-morning-brief.md", repo_root=REPO_ROOT)
        morning_sample_zh = resolve_bundled_text("samples", "sample-morning-brief.zh-CN.md", repo_root=REPO_ROOT)

        for label, sample_text in (
            ("sample-x-digest.md", x_sample),
            ("sample-podcast-weekly.md", weekly_sample),
            ("sample-podcast-deep-nav.md", deep_sample),
            ("sample-blog-weekly.md", blog_weekly_sample),
            ("sample-blog-deep-dive.md", blog_deep_sample),
            ("sample-gh-hn.md", gh_hn_sample),
            ("sample-morning-brief.md", morning_sample),
            ("sample-x-digest.zh-CN.md", x_sample_zh),
            ("sample-podcast-weekly.zh-CN.md", weekly_sample_zh),
            ("sample-podcast-deep-nav.zh-CN.md", deep_sample_zh),
            ("sample-blog-weekly.zh-CN.md", blog_weekly_sample_zh),
            ("sample-blog-deep-dive.zh-CN.md", blog_deep_sample_zh),
            ("sample-gh-hn.zh-CN.md", gh_hn_sample_zh),
            ("sample-morning-brief.zh-CN.md", morning_sample_zh),
        ):
            self.assertTrue(sample_text.strip(), f"{label} must not be empty")
            lowered = sample_text.lower()
            for tag in _FORBIDDEN_HTML_TAGS:
                self.assertNotIn(tag, lowered, f"{label} must not contain raw HTML {tag!r}")
            for entity in _FORBIDDEN_HTML_ENTITIES:
                self.assertNotIn(entity, lowered, f"{label} must not contain HTML entity {entity!r}")

        # Verify GH-HN samples stay clean without raw HN points/comment counts or chat CTAs
        for label, gh_text in (("sample-gh-hn.md", gh_hn_sample), ("sample-gh-hn.zh-CN.md", gh_hn_sample_zh)):
            self.assertIn("https://github.com/vllm-project/vllm", gh_text, label)
            self.assertIn("https://news.ycombinator.com/item?id=", gh_text, label)
            self.assertNotRegex(gh_text, r"\b\d+\s+(?:points|comments)\b", label)
            self.assertNotRegex(gh_text, r"\d+\s*条评论", label)

        # Verify podcast weekly samples also stay clean archival docs without embedded chat CTA
        self.assertNotIn("Reply with any number", weekly_sample)
        self.assertNotIn("回复任意编号", weekly_sample_zh)

        # Verify blog Step 1 & Step 2 contracts (2B paywall disclosure once in Sources only, clean archival doc, generous ceiling)
        en_body, en_sources = blog_weekly_sample.split("## Sources", 1)
        self.assertNotIn("Paywalled", en_body)
        self.assertIn("paywalled: `1` (`#2`)", en_sources)
        self.assertNotIn("Reply with any number", blog_weekly_sample)
        self.assertNotIn("/socratic-tutor", blog_weekly_sample)
        self.assertLessEqual(len(re.findall(r"[A-Za-z0-9_'-]+", blog_weekly_sample)), 2500)

        zh_body, zh_sources = blog_weekly_sample_zh.split("## 数据来源", 1)
        self.assertNotIn("付费墙", zh_body)
        self.assertIn("付费墙/仅摘录：`1` 篇（`#2`）", zh_sources)
        self.assertNotIn("回复任意编号", blog_weekly_sample_zh)
        self.assertNotIn("/socratic-tutor", blog_weekly_sample_zh)
        self.assertLessEqual(len(re.findall(r"[\u4e00-\u9fff]", blog_weekly_sample_zh)), 3500)

        for label, deep_blog in (
            ("sample-blog-deep-dive.md", blog_deep_sample),
            ("sample-blog-deep-dive.zh-CN.md", blog_deep_sample_zh),
        ):
            self.assertIn("https://www.langchain.com/blog/machine-learning-eval-scores", deep_blog, label)
            self.assertNotIn("/socratic-tutor", deep_blog, label)
            self.assertNotIn("Want to drill into", deep_blog, label)
            self.assertNotIn("想针对某个硬核概念", deep_blog, label)
            self.assertNotIn("Critical Trade-offs & Open Questions", deep_blog, label)
            self.assertNotIn("关键权衡与值得追问的开放问题", deep_blog, label)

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
        self.assertEqual(len(channels), 17)
        blogs = list(starter["blogs"])
        self.assertEqual(len(blogs), 14)

        roster_file = REPO_ROOT / "config" / "x-starter-roster.json"
        x_members = []
        if roster_file.is_file():
            loaded_roster = json.loads(roster_file.read_text(encoding="utf-8"))
            if isinstance(loaded_roster, dict) and isinstance(loaded_roster.get("members"), list):
                x_members = loaded_roster["members"]
        expected_x_block = render_x_roster_markdown(x_members, list_id).strip()
        expected_yt_block = render_youtube_roster_markdown(channels).strip()
        expected_blog_block = render_blog_roster_markdown(blogs).strip()

        readme_files = (
            "README.md",
            "README.zh-CN.md",
            "README.zh-TW.md",
            "README.ja.md",
            "README.fr.md",
        )
        readmes = {fname: (REPO_ROOT / fname).read_text(encoding="utf-8") for fname in readme_files}
        en_readme = readmes["README.md"]
        zh_readme = readmes["README.zh-CN.md"]

        ecosystem_badges = (
            "Claude%20Code",
            "Codex",
            "Cursor",
            "Antigravity",
            "DeepSeek",
            "Kimi",
            "MiniMax",
            "Z.ai",
            "OpenClaw",
            "Hermes%20Agent",
        )
        assets_v1_base = "https://github.com/hishirley421/awesome-builder-brief/releases/download/assets-v1"
        blob_assets_base = "https://github.com/hishirley421/awesome-builder-brief-assets/blob/main"
        cli_previews_en = (
            "cli-terminal-preview.webp",
            "cli-doctor-config-preview.webp",
            "cli-morning-preview.webp",
            "cli-deep-preview.webp",
        )
        cli_previews_zh = (
            "cli-terminal-preview.webp",
            "cli-doctor-config-preview-zh.webp",
            "cli-morning-preview-zh.webp",
            "cli-deep-preview-zh.webp",
        )
        en_full_sheets = (
            "sample-x-digest.webp",
            "sample-podcast-weekly.webp",
            "sample-podcast-deep-nav.webp",
            "sample-blog-weekly.webp",
            "sample-blog-deep-dive.webp",
            "sample-gh-hn.webp",
        )
        en_thumbs = (
            "sample-x-digest-thumb.webp",
            "sample-podcast-weekly-thumb.webp",
            "sample-podcast-deep-nav-thumb.webp",
            "sample-blog-weekly-thumb.webp",
            "sample-blog-deep-dive-thumb.webp",
            "sample-gh-hn-thumb.webp",
        )
        zh_full_sheets = (
            "sample-x-digest-zh.webp",
            "sample-podcast-weekly-zh.webp",
            "sample-podcast-deep-nav-zh.webp",
            "sample-blog-weekly-zh.webp",
            "sample-blog-deep-dive-zh.webp",
            "sample-gh-hn-zh.webp",
        )
        zh_thumbs = (
            "sample-x-digest-zh-thumb.webp",
            "sample-podcast-weekly-zh-thumb.webp",
            "sample-podcast-deep-nav-zh-thumb.webp",
            "sample-blog-weekly-zh-thumb.webp",
            "sample-blog-deep-dive-zh-thumb.webp",
            "sample-gh-hn-zh-thumb.webp",
        )
        en_samples = (
            "samples/sample-morning-brief.md",
            "samples/sample-x-digest.md",
            "samples/sample-podcast-weekly.md",
            "samples/sample-podcast-deep-nav.md",
            "samples/sample-blog-weekly.md",
            "samples/sample-blog-deep-dive.md",
            "samples/sample-gh-hn.md",
        )
        zh_samples = (
            "samples/sample-morning-brief.zh-CN.md",
            "samples/sample-x-digest.zh-CN.md",
            "samples/sample-podcast-weekly.zh-CN.md",
            "samples/sample-podcast-deep-nav.zh-CN.md",
            "samples/sample-blog-weekly.zh-CN.md",
            "samples/sample-blog-deep-dive.zh-CN.md",
            "samples/sample-gh-hn.zh-CN.md",
        )

        for fname, text in readmes.items():
            self.assertIn(X_ROSTER_START, text, fname)
            self.assertIn(X_ROSTER_END, text, fname)
            self.assertIn(YT_ROSTER_START, text, fname)
            self.assertIn(YT_ROSTER_END, text, fname)
            self.assertIn(BLOG_ROSTER_START, text, fname)
            self.assertIn(BLOG_ROSTER_END, text, fname)
            self.assertNotIn(f"https://x.com/i/lists/{list_id}", text, fname)
            self.assertNotIn("x.com/i/lists/", text, fname)
            self.assertNotIn("Starter X List:", text, fname)
            self.assertEqual(_extract_marker_body(text, X_ROSTER_START, X_ROSTER_END), expected_x_block, fname)
            yt_body = _extract_marker_body(text, YT_ROSTER_START, YT_ROSTER_END)
            blog_body = _extract_marker_body(text, BLOG_ROSTER_START, BLOG_ROSTER_END)
            self.assertEqual(yt_body, expected_yt_block, fname)
            self.assertEqual(blog_body, expected_blog_block, fname)
            # YouTube & Blog rosters render flat dot-separated links like X List (no Markdown tables)
            self.assertNotIn("| # |", yt_body, fname)
            self.assertNotIn("| # |", blog_body, fname)
            self.assertIn(" · ", yt_body, fname)
            self.assertIn(" · ", blog_body, fname)
            for ch in channels:
                handle = str(ch["handle"]).lstrip("@")
                self.assertIn(f"https://www.youtube.com/@{handle}", text, f"{fname} missing {handle}")
            for blog in blogs:
                self.assertIn(str(blog["site_url"]), text, f"{fname} missing blog site {blog['id']}")
            self.assertIn(_COMPANION_REPO_URL, text, fname)
            self.assertIn(_SOCRATIC_TUTOR_URL, text, fname)
            self.assertNotIn("```mermaid", text, f"{fname} must not contain broken mermaid block")
            self.assertIn("<picture>", text, fname)
            self.assertIn("prefers-color-scheme: dark", text, fname)
            self.assertIn("prefers-color-scheme: light", text, fname)
            h1_match = re.search(r"<h1>(.*?)</h1>", text, re.DOTALL)
            self.assertIsNotNone(h1_match, f"{fname} missing <h1> block")
            h1_inner = h1_match.group(1) if h1_match else ""
            self.assertIn("docs/assets/hero-mark.svg", h1_inner, fname)
            self.assertIn('alt="Awesome Builder Brief"', h1_inner, fname)
            self.assertNotIn("Awesome Builder Brief<br>", h1_inner, fname)
            self.assertNotIn("<h1>Awesome Builder Brief</h1>", text, fname)
            self.assertIn("docs/assets/hero-slogan-dark.svg", h1_inner, fname)
            self.assertIn("docs/assets/hero-slogan-light.svg", h1_inner, fname)
            self.assertIn('alt="Only for REAL builders."', h1_inner, fname)
            self.assertNotIn("<p><b>Only for REAL builders.</b></p>", text, fname)
            self.assertNotIn("hero-banner-light.svg", text, fname)
            self.assertNotIn("hero-banner-dark.svg", text, fname)

            # Hero badges & 5-language switcher
            self.assertIn("img.shields.io/github/v/release/hishirley421/awesome-builder-brief", text, fname)
            self.assertIn("actions/workflows/ci.yml", text, fname)
            self.assertIn("actions/workflows/generate-feeds.yml", text, fname)
            self.assertIn("License-MIT", text, fname)
            self.assertNotIn("logo=opensourceinitiative", text, fname)
            self.assertIn("Python-3.9", text, fname)
            for badge_tok in ecosystem_badges:
                self.assertIn(badge_tok, text, f"{fname} missing ecosystem badge {badge_tok}")
            # Verify exact ecosystem badge ordering (MiniMax & Z.ai after Kimi, followed by OpenClaw & Hermes Agent)
            badge_positions = [text.index(tok) for tok in ecosystem_badges]
            self.assertEqual(badge_positions, sorted(badge_positions), f"{fname} ecosystem badge order mismatch")
            self.assertIn("badge/Antigravity-F5F6F8?style=flat-square&logo=data%3Aimage%2Fsvg%2Bxml", text, fname)
            self.assertIn("badge/Z.ai-2D2D2D?style=flat-square&logo=data%3Aimage%2Fsvg%2Bxml", text, fname)
            for other_readme in readme_files:
                if other_readme != fname:
                    self.assertIn(f"./{other_readme}", text, f"{fname} missing switcher link to {other_readme}")
            self.assertIn("bilingual:<lang>", text.replace("&lt;lang&gt;", "<lang>"), fname)

            # Common links (no footer credits block)
            self.assertIn("docs/DELIVERY_RECIPES.md", text, fname)
            self.assertIn("docs/REFERENCE.md", text, fname)
            self.assertIn("CONTRIBUTING.md", text, fname)
            self.assertNotIn("https://github.com/tw93/kami", text, fname)
            self.assertNotIn("https://runcat-dev.github.io/RunnerGallery/", text, fname)
            self.assertNotIn("custsly", text, fname)
            self.assertNotIn("npx skills add", text, fname)
            self.assertNotIn("awesome-builder-brief/blob/assets", text, fname)
            self.assertIn("git clone --depth 1 --single-branch https://github.com/hishirley421/awesome-builder-brief.git", text, fname)

            # No legacy commands, competitor table, composable block, or noisy parentheticals
            for forbidden_tok in (
                "brief demo",
                "brief auto",
                "add-channel",
                "add-blog",
                "verify-yt",
                "23 Subcommands",
                "23 个子命令",
                "twitterapi_io",
                "| Dimension |",
                "| 维",
                "Typical Single-Feed Digest Skills",
                "常见轻量单源 Digest Skill",
                "Composable skill add-ons",
                "推荐组合搭配的开源 Skill",
                "（含 Syntax）",
                "(including Syntax)",
                "（双层过滤 PR 公告）",
                "(PR-filtered)",
                "<details>",
                "click to expand",
                "点击展开",
            ):
                self.assertNotIn(forbidden_tok, text, f"{fname} must not contain {forbidden_tok!r}")

            # 6-command CLI table + 4 CLI preview images (localized zh-CN cards on README.zh-CN.md)
            for cmd_tok in ("brief morning", "brief deep", "brief source", "brief config", "brief doctor", "brief update"):
                self.assertIn(cmd_tok, text, f"{fname} missing CLI command {cmd_tok}")
            expected_cli_previews = cli_previews_zh if fname == "README.zh-CN.md" else cli_previews_en
            for cli_webp in expected_cli_previews:
                self.assertIn(f"{assets_v1_base}/{cli_webp}", text, f"{fname} missing {cli_webp}")
                self.assertNotIn(f"./docs/assets/{cli_webp}", text, f"{fname} still links local {cli_webp}")

            # Language-specific architecture SVGs, thumbnails, blob/assets/ inline full-res links & samples
            lang_asset_map = {
                "README.md": (
                    ("docs/assets/architecture-light.svg", "docs/assets/architecture-dark.svg"),
                    en_thumbs,
                    en_full_sheets,
                    en_samples,
                ),
                "README.zh-CN.md": (
                    ("docs/assets/architecture-zh-light.svg", "docs/assets/architecture-zh-dark.svg"),
                    zh_thumbs,
                    zh_full_sheets,
                    zh_samples,
                ),
                "README.zh-TW.md": (
                    ("docs/assets/architecture-zh-tw-light.svg", "docs/assets/architecture-zh-tw-dark.svg"),
                    tuple(s.replace(".webp", "-zh-tw-thumb.webp") for s in en_full_sheets),
                    tuple(s.replace(".webp", "-zh-tw.webp") for s in en_full_sheets),
                    en_samples,
                ),
                "README.ja.md": (
                    ("docs/assets/architecture-ja-light.svg", "docs/assets/architecture-ja-dark.svg"),
                    tuple(s.replace(".webp", "-ja-thumb.webp") for s in en_full_sheets),
                    tuple(s.replace(".webp", "-ja.webp") for s in en_full_sheets),
                    en_samples,
                ),
                "README.fr.md": (
                    ("docs/assets/architecture-fr-light.svg", "docs/assets/architecture-fr-dark.svg"),
                    tuple(s.replace(".webp", "-fr-thumb.webp") for s in en_full_sheets),
                    tuple(s.replace(".webp", "-fr.webp") for s in en_full_sheets),
                    en_samples,
                ),
            }
            expected_svgs, expected_thumbs, expected_sheets, expected_samples = lang_asset_map[fname]

            for svg_path in expected_svgs:
                self.assertIn(svg_path, text, f"{fname} missing {svg_path}")
            for thumb in expected_thumbs:
                self.assertIn(f"{assets_v1_base}/{thumb}", text, f"{fname} missing {thumb}")
                self.assertNotIn(f"./docs/assets/{thumb}", text, f"{fname} still links local {thumb}")
            for sheet in expected_sheets:
                self.assertIn(f"{blob_assets_base}/{sheet}", text, f"{fname} missing inline blob/assets link for {sheet}")
                self.assertNotIn(
                    f"{assets_v1_base}/{sheet}",
                    text,
                    f"{fname} should link {sheet} via blob/assets/ instead of releases/download",
                )
            for sample_name in expected_samples:
                self.assertIn(sample_name, text, f"{fname} missing {sample_name}")
                self.assertTrue((REPO_ROOT / sample_name).is_file(), f"Missing sample file {sample_name}")

        # Ensure docs/assets/ contains ONLY the 13 valid XML SVGs (< 260 KB total) and zero .webp/.png files
        assets_dir = REPO_ROOT / "docs" / "assets"
        asset_files = sorted(p.name for p in assets_dir.iterdir() if p.is_file())
        self.assertEqual(
            asset_files,
            [
                "architecture-dark.svg",
                "architecture-fr-dark.svg",
                "architecture-fr-light.svg",
                "architecture-ja-dark.svg",
                "architecture-ja-light.svg",
                "architecture-light.svg",
                "architecture-zh-dark.svg",
                "architecture-zh-light.svg",
                "architecture-zh-tw-dark.svg",
                "architecture-zh-tw-light.svg",
                "hero-mark.svg",
                "hero-slogan-dark.svg",
                "hero-slogan-light.svg",
            ],
        )
        for svg_file in assets_dir.glob("*.svg"):
            ET.fromstring(svg_file.read_text(encoding="utf-8"))
        self.assertLess(sum(p.stat().st_size for p in assets_dir.iterdir() if p.is_file()), 260 * 1024)

        arch_svgs = (
            "docs/assets/architecture-light.svg",
            "docs/assets/architecture-dark.svg",
            "docs/assets/architecture-zh-light.svg",
            "docs/assets/architecture-zh-dark.svg",
            "docs/assets/architecture-zh-tw-light.svg",
            "docs/assets/architecture-zh-tw-dark.svg",
            "docs/assets/architecture-ja-light.svg",
            "docs/assets/architecture-ja-dark.svg",
            "docs/assets/architecture-fr-light.svg",
            "docs/assets/architecture-fr-dark.svg",
        )
        for arch_svg_name in arch_svgs:
            arch_txt = (REPO_ROOT / arch_svg_name).read_text(encoding="utf-8")
            self.assertNotIn("16 YT", arch_txt, arch_svg_name)
            self.assertNotIn("16 个", arch_txt, arch_svg_name)
            self.assertNotIn("16 频道", arch_txt, arch_svg_name)
            self.assertIn("17", arch_txt, arch_svg_name)
            self.assertIn("Notion / Obsidian", arch_txt, arch_svg_name)
            self.assertNotIn("Slack / Discord", arch_txt, arch_svg_name)
            self.assertIn(">Slack<", arch_txt, arch_svg_name)
            self.assertIn(">Discord<", arch_txt, arch_svg_name)

        for zh_svg_name in ("docs/assets/architecture-zh-light.svg", "docs/assets/architecture-zh-dark.svg"):
            svg_txt = (REPO_ROOT / zh_svg_name).read_text(encoding="utf-8")
            self.assertNotIn("投递后异步提交", svg_txt, zh_svg_name)
            self.assertIn("投递后状态提交", svg_txt, zh_svg_name)
        for light_svg_name in (s for s in arch_svgs if s.endswith("-light.svg")):
            svg_txt = (REPO_ROOT / light_svg_name).read_text(encoding="utf-8")
            self.assertNotRegex(
                svg_txt,
                r'<text\b[^>]*fill="#64748b"',
                f"{light_svg_name} text labels should meet WCAG AA >= 4.5:1 (#475569)",
            )

        # Approved 4 reader-facing value bullets
        self.assertIn("Zero-key Day 1 (`$0`), full BYOK anytime", en_readme)
        self.assertIn("Real context, not shallow link lists", en_readme)
        self.assertIn("Deterministic guardrails, not prompt-only hopes", en_readme)
        self.assertIn("Works in chat OR headless automation", en_readme)
        self.assertIn("offline unit tests", en_readme)
        self.assertIn("首日 0-Key 开箱（`$0`），随时切换私有信源（BYOK）", zh_readme)
        self.assertIn("真实上下文，而不是浅层标题链接清单", zh_readme)
        self.assertIn("确定性工程护栏，而非只靠 Prompt 软约束", zh_readme)
        self.assertIn("对话式 Agent 与无人值守自动化双栖", zh_readme)
        self.assertIn("离线单测持续兜底", zh_readme)

        # Keep all 5 READMEs symmetric without a region-specific proxy callout
        for fname_all, text_all in readmes.items():
            self.assertNotIn("中国大陆网络与代理说明", text_all, fname_all)
            self.assertNotIn("HTTPS_PROXY", text_all, fname_all)
            self.assertIn("https://www.youtube-transcript.io", text_all, fname_all)
            self.assertIn("https://github.com/jdepoix/youtube-transcript-api", text_all, fname_all)
            self.assertIn("https://socialdata.tools", text_all, fname_all)
            self.assertIn("https://developer.x.com", text_all, fname_all)
        self.assertNotIn("China mainland", en_readme)

        self.assertIn("personal", en_readme.lower())

        claude_md = (REPO_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
        agents_md = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("SKILL.md", claude_md)
        self.assertIn("AGENTS.md", claude_md)
        self.assertIn("SKILL.md", agents_md)
        self.assertLess(len(agents_md.splitlines()), 120)

        hygiene_errors = check_repo(REPO_ROOT)
        self.assertEqual(hygiene_errors, [], msg="\n".join(hygiene_errors))

    def test_delivery_recipes_telegram_and_feishu_hooks_render_cleanly_offline(self) -> None:
        def _load_hook(name: str):
            hook_path = REPO_ROOT / "examples" / "hooks" / name
            self.assertTrue(hook_path.is_file(), f"Missing external hook script: {hook_path}")
            self.assertTrue(os.access(hook_path, os.X_OK), f"Hook script must be executable (0755): {hook_path}")
            spec = importlib.util.spec_from_file_location(f"abb_hook_{hook_path.stem}", hook_path)
            self.assertIsNotNone(spec)
            self.assertIsNotNone(spec.loader)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod

        tg_mod = _load_hook("send_telegram.py")
        _load_hook("send_email.py")
        fs_mod = _load_hook("send_feishu.py")
        _load_hook("send_webhook.py")

        recipes_text = (REPO_ROOT / "docs" / "DELIVERY_RECIPES.md").read_text(encoding="utf-8")
        for hook_name in ("send_telegram.py", "send_email.py", "send_feishu.py", "send_webhook.py"):
            self.assertIn(f"examples/hooks/{hook_name}", recipes_text)
        self.assertIn("brief morning --demo", recipes_text)
        self.assertIn("config set delivery.mode", recipes_text)
        self.assertIn("config set delivery.command", recipes_text)
        self.assertNotIn("brief demo", recipes_text)
        self.assertNotIn("brief auto", recipes_text)

        x_en = (REPO_ROOT / "samples" / "sample-x-digest.md").read_text(encoding="utf-8")
        tg_units = tg_mod.md_to_telegram_units(x_en)
        tg_chunks = tg_mod.chunk_html_units(tg_units)
        tg_full = "\n\n".join(tg_chunks)

        # Regression: nested `code` inside clickable links must NEVER leak T0 / ABBTOK / NUL bytes
        self.assertNotIn("T0", tg_full)
        self.assertNotIn("ABBTOK", tg_full)
        self.assertNotIn("\x00", tg_full)
        for token in ("research-visuals", "DestructiveActions", "cgroups", "GLM-5.4-BF16"):
            self.assertIn(token, tg_full)
        # All 5 Boris links + Philipp Schmid's demolab repo link survive as clickable <a> tags
        for url in (
            "https://claude.com/resources/articles/auto-mode-default-in-claude-code",
            "https://claude.ai/code#settings/plugins/yours",
            "https://claude.dev/blog/solving-code-review-at-anthropic/",
            "https://claude.com/product/code-review",
            "https://claude.ai/code/cshk_01VZTty5FLrbx8apND1fHQ1ZV71VoPrsZAZu2qhLPSMsGz",
            "https://github.com/google-gemini/demolab",
        ):
            self.assertIn(f'href="{url}"', tg_full)
        # @handles neutralized with non-breaking Word Joiner rather than blue <code> noise or soft-break ZWSP
        self.assertNotIn("<code>@bcherny</code>", tg_full)
        self.assertNotIn("@\u200b", tg_full)
        self.assertIn("@\u2060bcherny", tg_full)
        for mobile_asset in (
            "mobile-telegram-en-card.webp",
            "mobile-telegram-en-full.webp",
            "mobile-feishu-zh-card.webp",
            "mobile-feishu-zh-full.webp",
        ):
            self.assertFalse((REPO_ROOT / "docs" / "assets" / mobile_asset).exists(), mobile_asset)
        en_readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        zh_readme = (REPO_ROOT / "README.zh-CN.md").read_text(encoding="utf-8")
        for doc_name, doc_text in (
            ("README.md", en_readme),
            ("README.zh-CN.md", zh_readme),
            ("docs/DELIVERY_RECIPES.md", recipes_text),
        ):
            for forbidden_tok in (
                "Mobile Push Previews",
                "手机端推送效果预览",
                "mobile-telegram-",
                "mobile-feishu-",
            ):
                self.assertNotIn(forbidden_tok, doc_text, f"{doc_name} must not contain {forbidden_tok!r}")
        self.assertIn("━━━━━━━━━━", tg_full)
        self.assertIn("<b>▌ Deep Discussions</b>", tg_full)
        # Atomic chunking: no Telegram message ends with an orphan numbered heading
        for chunk in tg_chunks:
            last_line = chunk.strip().splitlines()[-1].strip()
            self.assertFalse(
                bool(re.fullmatch(r"<b>\d+\.\s+<a href=.*</a></b>", last_line)),
                f"Orphan heading at end of Telegram chunk: {last_line!r}",
            )
        # Mode 2 Weekly Overview table renders cleanly as numbered lines
        pod_en = (REPO_ROOT / "samples" / "sample-podcast-weekly.md").read_text(encoding="utf-8")
        pod_tg = tg_mod.md_to_telegram_html(pod_en)
        self.assertIn("<b>1.</b> Dwarkesh Patel —", pod_tg)
        self.assertNotIn("| :--- |", pod_tg)

        # Feishu hook: GFM table conversion + native hr section dividers
        x_zh = (REPO_ROOT / "samples" / "sample-x-digest.zh-CN.md").read_text(encoding="utf-8")
        fs_elements = fs_mod.build_feishu_elements(x_zh.split("\n", 1)[1].strip())
        self.assertTrue(any(el.get("tag") == "hr" for el in fs_elements))
        pod_zh = (REPO_ROOT / "samples" / "sample-podcast-weekly.zh-CN.md").read_text(encoding="utf-8")
        pod_fs = fs_mod.normalize_feishu_markdown(pod_zh)
        self.assertNotIn("| :--- |", pod_fs)
        self.assertIn("1. **Dwarkesh Patel** ·", pod_fs)

        # Regression: non-breaking chars in Blog/Podcast tables normalize to clean ASCII spaces/hyphens,
        # and GH-HN inline metadata headings render cleanly with zero HTML entity leaks.
        for sample_name in (
            "sample-blog-weekly.md",
            "sample-blog-weekly.zh-CN.md",
            "sample-podcast-weekly.md",
            "sample-podcast-weekly.zh-CN.md",
            "sample-gh-hn.md",
            "sample-gh-hn.zh-CN.md",
        ):
            sample_md = (REPO_ROOT / "samples" / sample_name).read_text(encoding="utf-8")
            tg_rendered = "\n\n".join(tg_mod.chunk_html_units(tg_mod.md_to_telegram_units(sample_md)))
            fs_rendered = fs_mod.normalize_feishu_markdown(sample_md)
            for conv_name, rendered in (("telegram", tg_rendered), ("feishu", fs_rendered)):
                self.assertNotIn("\u00a0", rendered, f"{conv_name} leaked NBSP for {sample_name}")
                self.assertNotIn("\u2011", rendered, f"{conv_name} leaked NBHY for {sample_name}")
                for entity in _FORBIDDEN_HTML_ENTITIES:
                    self.assertNotIn(entity, rendered.lower(), f"{conv_name} leaked {entity} for {sample_name}")
                self.assertNotIn("| :--- |", rendered, f"{conv_name} left raw table for {sample_name}")

            if "blog-weekly" in sample_name:
                self.assertIn("<b>1.</b> Simon Willison —", tg_rendered, sample_name)
                self.assertIn("(2026-12-21)", tg_rendered, sample_name)
                self.assertIn("1. **Simon Willison** ·", fs_rendered, sample_name)
                self.assertIn("(`2026-12-21`)", fs_rendered, sample_name)
            elif "podcast-weekly" in sample_name:
                self.assertIn("<b>1.</b> Dwarkesh Patel —", tg_rendered, sample_name)
                self.assertIn("(1h 10m)", tg_rendered, sample_name)
                self.assertIn("1. **Dwarkesh Patel** ·", fs_rendered, sample_name)
                self.assertIn("(`1h 10m`)", fs_rendered, sample_name)
                self.assertIn(
                    '<b>4.</b> Ryan Peterman — <a href="https://youtu.be/F3NZJxrE3Fo">'
                    "Internet Co-Creator: What He'd Change, Agent Swarms, Interplanetary Networks | Vint Cerf</a> (48m)",
                    tg_rendered,
                    sample_name,
                )
                self.assertNotIn("\\ · ", tg_rendered, sample_name)
                self.assertIn(
                    "4. **Ryan Peterman** · "
                    "[Internet Co-Creator: What He'd Change, Agent Swarms, Interplanetary Networks | Vint Cerf]"
                    "(https://youtu.be/F3NZJxrE3Fo) (`48m`)",
                    fs_rendered,
                    sample_name,
                )
                self.assertNotIn("\\ · ", fs_rendered, sample_name)
            elif sample_name == "sample-gh-hn.md":
                self.assertIn(
                    '<b>1. <a href="https://github.com/mlflow/mlflow">mlflow/mlflow</a>'
                    " (AI Engineering Platform · Python · ★ 29,454 · +14 today)</b>",
                    tg_rendered,
                )
                self.assertIn(
                    "### 1. [mlflow/mlflow](https://github.com/mlflow/mlflow)"
                    " (AI Engineering Platform · Python · ★ 29,454 · +14 today)",
                    fs_rendered,
                )
            elif sample_name == "sample-gh-hn.zh-CN.md":
                self.assertIn(
                    '<b>1. <a href="https://github.com/mlflow/mlflow">mlflow/mlflow</a>'
                    " (AI 工程平台 · Python · ★ 29,454 · 今日 +14)</b>",
                    tg_rendered,
                )
                self.assertIn(
                    "### 1. [mlflow/mlflow](https://github.com/mlflow/mlflow)"
                    " (AI 工程平台 · Python · ★ 29,454 · 今日 +14)",
                    fs_rendered,
                )

    def test_sample_tables_use_non_breaking_chars_and_gh_hn_metadata_is_inline(self) -> None:
        for fname in ("sample-blog-weekly.md", "sample-blog-weekly.zh-CN.md"):
            text = (REPO_ROOT / "samples" / fname).read_text(encoding="utf-8")
            for entity in _FORBIDDEN_HTML_ENTITIES:
                self.assertNotIn(entity, text.lower(), f"{fname} must not contain {entity!r}")
            rows = [ln for ln in text.splitlines() if re.match(r"^\|\s*\d+\s*\|", ln)]
            self.assertEqual(len(rows), 10, fname)
            for row in rows:
                cells = [c.strip() for c in re.split(r"(?<!\\)\|", row)[1:-1]]
                self.assertEqual(len(cells), 4, f"{fname} row: {row!r}")
                blog_cell, date_cell = cells[1], cells[3]
                self.assertNotIn(" ", blog_cell, f"{fname} Blog cell has ASCII space: {blog_cell!r}")
                self.assertIn("\u00a0", blog_cell, f"{fname} multi-word Blog cell missing U+00A0: {blog_cell!r}")
                self.assertNotIn("-", date_cell, f"{fname} Published cell has ASCII hyphen: {date_cell!r}")
                self.assertRegex(date_cell, r"^\d{4}\u2011\d{2}\u2011\d{2}$", f"{fname} date: {date_cell!r}")

        for fname in ("sample-podcast-weekly.md", "sample-podcast-weekly.zh-CN.md"):
            text = (REPO_ROOT / "samples" / fname).read_text(encoding="utf-8")
            for entity in _FORBIDDEN_HTML_ENTITIES:
                self.assertNotIn(entity, text.lower(), f"{fname} must not contain {entity!r}")
            rows = [ln for ln in text.splitlines() if re.match(r"^\|\s*\d+\s*\|", ln)]
            self.assertEqual(len(rows), 7, fname)
            for row in rows:
                cells = [c.strip() for c in re.split(r"(?<!\\)\|", row)[1:-1]]
                self.assertEqual(len(cells), 4, f"{fname} row: {row!r}")
                channel_cell, duration_cell = cells[1], cells[3]
                self.assertNotIn(" ", channel_cell, f"{fname} Channel cell has ASCII space: {channel_cell!r}")
                if channel_cell != "a16z":
                    self.assertIn(
                        "\u00a0",
                        channel_cell,
                        f"{fname} multi-word Channel cell missing U+00A0: {channel_cell!r}",
                    )
                self.assertNotIn(" ", duration_cell, f"{fname} Duration cell has ASCII space: {duration_cell!r}")
                self.assertRegex(duration_cell, r"^(?:\d+h\u00a0\d{2}m|\d+m)$", f"{fname} duration: {duration_cell!r}")

        for fname, sec_header, next_header in (
            ("sample-gh-hn.md", "## GitHub Trending Newcomers", "## Hacker News Top 8"),
            ("sample-gh-hn.zh-CN.md", "## GitHub 今日飙升新星", "## Hacker News 热榜 Top 8"),
        ):
            text = (REPO_ROOT / "samples" / fname).read_text(encoding="utf-8")
            section = text.split(sec_header, 1)[1].split(next_header, 1)[0]
            lines = section.splitlines()
            headings = [ln for ln in lines if ln.startswith("### ")]
            self.assertEqual(len(headings), 8, fname)
            for heading in headings:
                self.assertRegex(
                    heading,
                    r"^### \d+\. \[[^\]]+\]\(https://github\.com/[^)]+\) \([^()]+\s·\s★\s[\d,]+\s·\s[^()]+\)$",
                    f"{fname} heading missing inline metadata: {heading!r}",
                )
            for idx, ln in enumerate(lines):
                if ln.startswith("### "):
                    next_nonempty = next((cand for cand in lines[idx + 1 :] if cand.strip()), "")
                    self.assertFalse(
                        next_nonempty.startswith("("),
                        f"{fname} still has standalone metadata line below heading: {next_nonempty!r}",
                    )
                    self.assertEqual(
                        lines[idx + 1],
                        "",
                        f"{fname} must keep one blank line after heading {ln!r}",
                    )

        for fname in ("sample-morning-brief.md", "sample-morning-brief.zh-CN.md"):
            text = (REPO_ROOT / "samples" / fname).read_text(encoding="utf-8")
            rows = [ln for ln in text.splitlines() if re.match(r"^\|\s*\d+\s*\|", ln)]
            self.assertEqual(len(rows), 15, fname)
            for row in rows:
                cells = [c.strip() for c in re.split(r"(?<!\\)\|", row)[1:-1]]
                self.assertEqual(len(cells), 4, f"{fname} row: {row!r}")
                src_cell, meta_cell = cells[1], cells[3]
                self.assertNotIn(" ", src_cell, f"{fname} Source cell has ASCII space: {src_cell!r}")
                self.assertNotIn(" ", meta_cell, f"{fname} Meta cell has ASCII space: {meta_cell!r}")
                self.assertNotIn("-", meta_cell, f"{fname} Meta cell has ASCII hyphen: {meta_cell!r}")


if __name__ == "__main__":
    unittest.main()
