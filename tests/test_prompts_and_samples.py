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
                ["x-digest", "podcast-weekly", "podcast-deep-nav", "blog-weekly", "blog-deep-dive", "gh-hn", "translate"],
                user_dir=Path(tmp),
                repo_root=REPO_ROOT,
            )

        self.assertEqual(
            set(prompts.keys()),
            {"x-digest", "podcast-weekly", "podcast-deep-nav", "blog-weekly", "blog-deep-dive", "gh-hn", "translate"},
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

        for label, sample_text in (
            ("sample-x-digest.md", x_sample),
            ("sample-podcast-weekly.md", weekly_sample),
            ("sample-podcast-deep-nav.md", deep_sample),
            ("sample-blog-weekly.md", blog_weekly_sample),
            ("sample-blog-deep-dive.md", blog_deep_sample),
            ("sample-gh-hn.md", gh_hn_sample),
            ("sample-x-digest.zh-CN.md", x_sample_zh),
            ("sample-podcast-weekly.zh-CN.md", weekly_sample_zh),
            ("sample-podcast-deep-nav.zh-CN.md", deep_sample_zh),
            ("sample-blog-weekly.zh-CN.md", blog_weekly_sample_zh),
            ("sample-blog-deep-dive.zh-CN.md", blog_deep_sample_zh),
            ("sample-gh-hn.zh-CN.md", gh_hn_sample_zh),
        ):
            self.assertTrue(sample_text.strip(), f"{label} must not be empty")
            lowered = sample_text.lower()
            for tag in _FORBIDDEN_HTML_TAGS:
                self.assertNotIn(tag, lowered, f"{label} must not contain raw HTML {tag!r}")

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

        expected_vid = "ZEheHVY89Iw"
        for deep_label, deep_text in (
            ("sample-podcast-deep-nav.md", deep_sample),
            ("sample-podcast-deep-nav.zh-CN.md", deep_sample_zh),
        ):
            self.assertIn(f"https://youtu.be/{expected_vid}", deep_text, deep_label)
            ok, errors = verify_deep_nav_markdown(
                deep_text,
                video_id=expected_vid,
                duration_seconds=4246,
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

        en_readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
        zh_readme = (REPO_ROOT / "README.zh-CN.md").read_text(encoding="utf-8")

        for fname, text in (("README.md", en_readme), ("README.zh-CN.md", zh_readme)):
            self.assertIn(X_ROSTER_START, text, fname)
            self.assertIn(X_ROSTER_END, text, fname)
            self.assertIn(YT_ROSTER_START, text, fname)
            self.assertIn(YT_ROSTER_END, text, fname)
            self.assertIn(BLOG_ROSTER_START, text, fname)
            self.assertIn(BLOG_ROSTER_END, text, fname)
            self.assertIn(f"https://x.com/i/lists/{list_id}", text, fname)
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

        for zh_svg_name in ("docs/assets/architecture-zh-light.svg", "docs/assets/architecture-zh-dark.svg"):
            svg_txt = (REPO_ROOT / zh_svg_name).read_text(encoding="utf-8")
            self.assertNotIn("投递后异步提交", svg_txt, zh_svg_name)
            self.assertIn("投递后状态提交", svg_txt, zh_svg_name)
            # Both core CLI sub-lines ('prepare · draft' and 'verify · record') stay uniform monospace
            self.assertNotIn('PingFang SC\', \'Noto Sans SC\', \'Microsoft YaHei\', sans-serif" text-anchor="middle">prepare · draft', svg_txt, zh_svg_name)
        for light_svg_name in ("docs/assets/architecture-light.svg", "docs/assets/architecture-zh-light.svg"):
            svg_txt = (REPO_ROOT / light_svg_name).read_text(encoding="utf-8")
            self.assertNotRegex(
                svg_txt,
                r'<text\b[^>]*fill="#64748b"',
                f"{light_svg_name} text labels should meet WCAG AA >= 4.5:1 (#475569)",
            )

        self.assertIn("README.zh-CN.md", en_readme)
        self.assertIn("README.md", zh_readme)
        self.assertIn("docs/DELIVERY_RECIPES.md", en_readme)
        self.assertIn("docs/DELIVERY_RECIPES.md", zh_readme)
        self.assertIn("https://github.com/tw93/kami", en_readme)
        self.assertIn("https://github.com/tw93/kami", zh_readme)
        self.assertIn("npx skills add hishirley421/awesome-builder-brief", en_readme)
        self.assertIn("npx skills add hishirley421/awesome-builder-brief", zh_readme)
        for fname, text, expected_assets, expected_samples in (
            (
                "README.md",
                en_readme,
                (
                    "docs/assets/architecture-light.svg",
                    "docs/assets/architecture-dark.svg",
                    "docs/assets/sample-x-digest.webp",
                    "docs/assets/sample-x-digest-thumb.webp",
                    "docs/assets/sample-podcast-weekly.webp",
                    "docs/assets/sample-podcast-weekly-thumb.webp",
                    "docs/assets/sample-podcast-deep-nav.webp",
                    "docs/assets/sample-podcast-deep-nav-thumb.webp",
                    "docs/assets/sample-blog-weekly.webp",
                    "docs/assets/sample-blog-weekly-thumb.webp",
                    "docs/assets/sample-blog-deep-dive.webp",
                    "docs/assets/sample-blog-deep-dive-thumb.webp",
                    "docs/assets/sample-gh-hn.webp",
                    "docs/assets/sample-gh-hn-thumb.webp",
                ),
                (
                    "samples/sample-x-digest.md",
                    "samples/sample-podcast-weekly.md",
                    "samples/sample-podcast-deep-nav.md",
                    "samples/sample-blog-weekly.md",
                    "samples/sample-blog-deep-dive.md",
                    "samples/sample-gh-hn.md",
                ),
            ),
            (
                "README.zh-CN.md",
                zh_readme,
                (
                    "docs/assets/architecture-zh-light.svg",
                    "docs/assets/architecture-zh-dark.svg",
                    "docs/assets/sample-x-digest-zh.webp",
                    "docs/assets/sample-x-digest-zh-thumb.webp",
                    "docs/assets/sample-podcast-weekly-zh.webp",
                    "docs/assets/sample-podcast-weekly-zh-thumb.webp",
                    "docs/assets/sample-podcast-deep-nav-zh.webp",
                    "docs/assets/sample-podcast-deep-nav-zh-thumb.webp",
                    "docs/assets/sample-blog-weekly-zh.webp",
                    "docs/assets/sample-blog-weekly-zh-thumb.webp",
                    "docs/assets/sample-blog-deep-dive-zh.webp",
                    "docs/assets/sample-blog-deep-dive-zh-thumb.webp",
                    "docs/assets/sample-gh-hn-zh.webp",
                    "docs/assets/sample-gh-hn-zh-thumb.webp",
                ),
                (
                    "samples/sample-x-digest.zh-CN.md",
                    "samples/sample-podcast-weekly.zh-CN.md",
                    "samples/sample-podcast-deep-nav.zh-CN.md",
                    "samples/sample-blog-weekly.zh-CN.md",
                    "samples/sample-blog-deep-dive.zh-CN.md",
                    "samples/sample-gh-hn.zh-CN.md",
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

        en_starter_section = en_readme.split("## Starter Sources", 1)[1].split("## Docs & Advanced Reference", 1)[0]
        zh_starter_section = zh_readme.split("## 默认起始信源", 1)[1].split("## 完整技术参考", 1)[0]
        for fname, starter_section in (
            ("README.md", en_starter_section),
            ("README.zh-CN.md", zh_starter_section),
        ):
            self.assertNotIn("<details>", starter_section, fname)
            self.assertNotIn("click to expand", starter_section, fname)
            self.assertNotIn("点击展开", starter_section, fname)

        claude_md = (REPO_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
        agents_md = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("SKILL.md", claude_md)
        self.assertIn("AGENTS.md", claude_md)
        self.assertIn("SKILL.md", agents_md)
        self.assertLess(len(agents_md.splitlines()), 120)

        hygiene_errors = check_repo(REPO_ROOT)
        self.assertEqual(hygiene_errors, [], msg="\n".join(hygiene_errors))

    def test_delivery_recipes_telegram_and_feishu_hooks_render_cleanly_offline(self) -> None:
        recipes_text = (REPO_ROOT / "docs" / "DELIVERY_RECIPES.md").read_text(encoding="utf-8")
        py_blocks = re.findall(r"```python\n(.*?)```", recipes_text, flags=re.DOTALL)
        self.assertEqual(len(py_blocks), 4)

        tg_ns: dict = {}
        exec(compile(py_blocks[0], "send_telegram.py", "exec"), tg_ns)
        x_en = (REPO_ROOT / "samples" / "sample-x-digest.md").read_text(encoding="utf-8")
        tg_units = tg_ns["md_to_telegram_units"](x_en)
        tg_chunks = tg_ns["chunk_html_units"](tg_units)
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
        pod_tg = tg_ns["md_to_telegram_html"](pod_en)
        self.assertIn("<b>1.</b> Dwarkesh Patel —", pod_tg)
        self.assertNotIn("| :--- |", pod_tg)

        # Feishu hook: GFM table conversion + native hr section dividers
        fs_ns: dict = {}
        exec(compile(py_blocks[2], "send_feishu.py", "exec"), fs_ns)
        x_zh = (REPO_ROOT / "samples" / "sample-x-digest.zh-CN.md").read_text(encoding="utf-8")
        fs_elements = fs_ns["build_feishu_elements"](x_zh.split("\n", 1)[1].strip())
        self.assertTrue(any(el.get("tag") == "hr" for el in fs_elements))
        pod_zh = (REPO_ROOT / "samples" / "sample-podcast-weekly.zh-CN.md").read_text(encoding="utf-8")
        pod_fs = fs_ns["normalize_feishu_markdown"](pod_zh)
        self.assertNotIn("| :--- |", pod_fs)
        self.assertIn("1. **Dwarkesh Patel** ·", pod_fs)


if __name__ == "__main__":
    unittest.main()
