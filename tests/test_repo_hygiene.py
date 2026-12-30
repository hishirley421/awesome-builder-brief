from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


class RepoHygieneTests(unittest.TestCase):
    def test_starter_sources_pins_exact_x_list_and_17_youtube_channels(self) -> None:
        starter_path = REPO_ROOT / "config" / "starter-sources.json"
        data = json.loads(starter_path.read_text(encoding="utf-8"))

        self.assertEqual(data["x"]["list_id"], "2122626655709729074")

        channels = data["youtube_channels"]
        self.assertEqual(len(channels), 17)

        expected_handles = {
            "dwarkeshpatel",
            "latentspacepod",
            "CognitiveRevolutionPodcast",
            "NoPriorsPodcast",
            "ycombinator",
            "aiDotEngineer",
            "WelchLabs",
            "AndrejKarpathy",
            "pragmaticengineer",
            "SemiAnalysis",
            "LennysPodcast",
            "SequoiaCapital",
            "a16z",
            "lexfridman",
            "RyanLPeterman",
            "LangChain",
            "syntaxfm",
        }
        handles = {ch["handle"] for ch in channels}
        self.assertEqual(handles, expected_handles)

        excluded = {
            "anthropic-ai",
            "Anthropic",
            "OpenAI",
            "GoogleDeepMind",
            "MachineLearningStreetTalk",
            "DavidSenra",
            "mattpalmer",
        }
        self.assertTrue(handles.isdisjoint(excluded))

        by_handle = {ch["handle"]: ch for ch in channels}
        self.assertEqual(by_handle["aiDotEngineer"]["category"], "talk")
        self.assertEqual(by_handle["LangChain"]["category"], "vendor_filtered")
        self.assertEqual(by_handle["syntaxfm"]["channel_id"], "UCyU5wkjgQYGRB0hIHMwm2Sg")
        self.assertEqual(by_handle["syntaxfm"]["category"], "mixed")
        self.assertTrue(by_handle["ycombinator"].get("light_ai_filter"))

        for ch in channels:
            self.assertIn("channel_id", ch)
            self.assertIn("name", ch)
            self.assertIn("category", ch)
            self.assertIn("weight", ch)

        guest_watchlist = data.get("guest_watchlist")
        self.assertIsInstance(guest_watchlist, list)
        self.assertGreater(len(guest_watchlist), 0)

        blogs = data.get("blogs")
        self.assertIsInstance(blogs, list)
        self.assertEqual(len(blogs), 14)
        expected_blog_ids = {
            "anthropic_engineering",
            "huggingface",
            "langchain",
            "karpathy",
            "borischerny",
            "lilianweng",
            "simonwillison",
            "sebastianraschka",
            "nathanlambert",
            "chiphuyen",
            "eugeneyan",
            "hamelhusain",
            "arminronacher",
            "mitchellhashimoto",
        }
        self.assertEqual({b["id"] for b in blogs}, expected_blog_ids)
        blogs_by_id = {b["id"]: b for b in blogs}
        self.assertEqual(
            blogs_by_id["anthropic_engineering"]["feed_url"],
            "https://raw.githubusercontent.com/Olshansk/rss-feeds/main/feeds/feed_anthropic_engineering.xml",
        )
        self.assertEqual(blogs_by_id["anthropic_engineering"]["site_url"], "https://www.anthropic.com/engineering")
        self.assertTrue(blogs_by_id["huggingface"].get("prefer_official_path"))
        self.assertEqual(blogs_by_id["langchain"]["feed_url"], "https://www.langchain.com/blog/rss.xml")
        self.assertEqual(blogs_by_id["borischerny"]["feed_url"], "https://borischerny.com/feed.xml")
        for blog in blogs:
            self.assertIn("name", blog)
            self.assertIn("feed_url", blog)
            self.assertIn("site_url", blog)
            self.assertIn(blog["category"], ("lab", "builder"))

        schema_path = REPO_ROOT / "config" / "config-schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        self.assertEqual(schema["properties"]["version"]["const"], 1)
        self.assertIn("blog", schema["properties"])
        self.assertNotIn("blog", schema["required"])
        self.assertIn("gh_hn", schema["properties"])
        self.assertNotIn("gh_hn", schema["required"])
        self.assertIn("morning", schema["properties"])
        self.assertNotIn("morning", schema["required"])

        import builder_brief
        import re

        pyproject_text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        ver_match = re.search(r'^version\s*=\s*"([^"]+)"', pyproject_text, flags=re.MULTILINE)
        self.assertIsNotNone(ver_match)
        self.assertEqual(builder_brief.__version__, ver_match.group(1))
        self.assertEqual(builder_brief.__version__, "1.3.2")

    def test_hygiene_flags_broken_link_secret_home_path_and_llm_sdk(self) -> None:
        from check_repo_hygiene import check_repo

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "docs").mkdir(parents=True, exist_ok=True)
            (root / "src" / "builder_brief").mkdir(parents=True, exist_ok=True)

            (root / "README.md").write_text(
                "# Demo\n\nSee [missing](docs/does-not-exist.md), ![missing-img](docs/assets/missing.webp), and `"
                + "/Users/"
                + "alice/foo`.\n\n"
                '<picture><source media="(prefers-color-scheme: dark)" srcset="./docs/assets/missing-dark.svg">'
                '<img alt="arch" src="https://example.com/ok.png" srcset="./docs/assets/missing-srcset.webp 2x"></picture>\n'
                '<img alt="arch2" src="./docs/assets/missing-light.svg">\n',
                encoding="utf-8",
            )
            (root / "docs" / "keys.txt").write_text(
                "API_KEY=" + "sk-" + "1234567890abcdefghij\n",
                encoding="utf-8",
            )
            (root / "src" / "builder_brief" / "bad.py").write_text(
                "import openai\n\nVALUE = 1\n",
                encoding="utf-8",
            )

            errors = check_repo(root)
            joined = "\n".join(errors)
            self.assertGreaterEqual(len(errors), 8, msg=joined)
            self.assertTrue(any("does-not-exist.md" in e for e in errors), msg=joined)
            self.assertTrue(any("missing.webp" in e for e in errors), msg=joined)
            self.assertTrue(any("missing-dark.svg" in e for e in errors), msg=joined)
            self.assertTrue(any("missing-srcset.webp" in e for e in errors), msg=joined)
            self.assertTrue(any("missing-light.svg" in e for e in errors), msg=joined)
            self.assertTrue(any("secret" in e.lower() or "sk-" in e.lower() for e in errors), msg=joined)
            self.assertTrue(any(("/Users/" + "alice") in e or "home path" in e.lower() for e in errors), msg=joined)
            self.assertTrue(any("openai" in e for e in errors), msg=joined)

    def test_packaging_bundles_root_assets_into_wheel_package_tree(self) -> None:
        from setuptools import Distribution, build_meta
        from setup import BuildPyWithAssets

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            build_lib = tmp_path / "build_lib"
            dist = Distribution(
                {
                    "name": "awesome-builder-brief",
                    "script_name": str(REPO_ROOT / "setup.py"),
                    "packages": ["builder_brief"],
                    "package_dir": {"": "src"},
                }
            )
            cmd = BuildPyWithAssets(dist)
            cmd.build_lib = str(build_lib)
            old_cwd = os.getcwd()
            try:
                os.chdir(REPO_ROOT)
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    cmd.ensure_finalized()
                    cmd.run()
                outputs = cmd.get_outputs()
            finally:
                os.chdir(old_cwd)

            bundled_starter = build_lib / "builder_brief" / "config" / "starter-sources.json"
            bundled_schema = build_lib / "builder_brief" / "config" / "config-schema.json"
            self.assertTrue(bundled_starter.is_file())
            self.assertTrue(bundled_schema.is_file())
            self.assertIn(str(bundled_starter), outputs)
            self.assertFalse((REPO_ROOT / "src" / "builder_brief" / "config").exists())

            # Verify full wheel build bundles real config/, prompts/, and bilingual samples/
            pkg_copy = tmp_path / "repo_copy"
            shutil.copytree(
                REPO_ROOT,
                pkg_copy,
                ignore=shutil.ignore_patterns(
                    ".git",
                    ".superpowers",
                    ".ruff_cache",
                    ".pytest_cache",
                    "_feeds_out",
                    "_prev_feeds",
                    "__pycache__",
                    ".venv",
                    "*.egg-info",
                    "build",
                    "dist",
                ),
            )

            wheel_dir = tmp_path / "dist"
            wheel_dir.mkdir()
            old_cwd = os.getcwd()
            try:
                os.chdir(pkg_copy)
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    wheel_name = build_meta.build_wheel(str(wheel_dir))
            finally:
                os.chdir(old_cwd)

            with zipfile.ZipFile(wheel_dir / wheel_name) as zf:
                names = set(zf.namelist())
            self.assertIn("builder_brief/config/starter-sources.json", names)
            self.assertIn("builder_brief/config/config-schema.json", names)
            self.assertIn("builder_brief/prompts/x-digest.md", names)
            self.assertIn("builder_brief/prompts/blog-weekly.md", names)
            self.assertIn("builder_brief/prompts/blog-deep-dive.md", names)
            self.assertIn("builder_brief/prompts/gh-hn.md", names)
            self.assertIn("builder_brief/prompts/morning-brief.md", names)
            self.assertIn("builder_brief/samples/sample-x-digest.md", names)
            self.assertIn("builder_brief/samples/sample-x-digest.zh-CN.md", names)
            self.assertIn("builder_brief/samples/sample-podcast-weekly.zh-CN.md", names)
            self.assertIn("builder_brief/samples/sample-podcast-deep-nav.zh-CN.md", names)
            self.assertIn("builder_brief/samples/sample-blog-weekly.md", names)
            self.assertIn("builder_brief/samples/sample-blog-weekly.zh-CN.md", names)
            self.assertIn("builder_brief/samples/sample-blog-deep-dive.md", names)
            self.assertIn("builder_brief/samples/sample-blog-deep-dive.zh-CN.md", names)
            self.assertIn("builder_brief/samples/sample-gh-hn.md", names)
            self.assertIn("builder_brief/samples/sample-gh-hn.zh-CN.md", names)
            self.assertIn("builder_brief/samples/sample-morning-brief.md", names)
            self.assertIn("builder_brief/samples/sample-morning-brief.zh-CN.md", names)


if __name__ == "__main__":
    unittest.main()
