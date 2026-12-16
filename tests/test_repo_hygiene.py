from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))


class RepoHygieneTests(unittest.TestCase):
    def test_starter_sources_pins_exact_x_list_and_16_youtube_channels(self) -> None:
        starter_path = REPO_ROOT / "config" / "starter-sources.json"
        data = json.loads(starter_path.read_text(encoding="utf-8"))

        self.assertEqual(data["x"]["list_id"], "2122626655709729074")

        channels = data["youtube_channels"]
        self.assertEqual(len(channels), 16)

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
        self.assertTrue(by_handle["ycombinator"].get("light_ai_filter"))

        for ch in channels:
            self.assertIn("channel_id", ch)
            self.assertIn("name", ch)
            self.assertIn("category", ch)
            self.assertIn("weight", ch)

        guest_watchlist = data.get("guest_watchlist")
        self.assertIsInstance(guest_watchlist, list)
        self.assertGreater(len(guest_watchlist), 0)

        schema_path = REPO_ROOT / "config" / "config-schema.json"
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        self.assertEqual(schema["properties"]["version"]["const"], 1)

        import builder_brief

        self.assertEqual(builder_brief.__version__, "0.1.0")

    def test_hygiene_flags_broken_link_secret_home_path_and_llm_sdk(self) -> None:
        from check_repo_hygiene import check_repo

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "docs").mkdir(parents=True, exist_ok=True)
            (root / "src" / "builder_brief").mkdir(parents=True, exist_ok=True)

            (root / "README.md").write_text(
                "# Demo\n\nSee [missing](docs/does-not-exist.md) and `" + "/Users/" + "alice/foo`.\n",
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
            self.assertGreaterEqual(len(errors), 4, msg=joined)
            self.assertTrue(any("does-not-exist.md" in e for e in errors), msg=joined)
            self.assertTrue(any("secret" in e.lower() or "sk-" in e.lower() for e in errors), msg=joined)
            self.assertTrue(any(("/Users/" + "alice") in e or "home path" in e.lower() for e in errors), msg=joined)
            self.assertTrue(any("openai" in e for e in errors), msg=joined)


if __name__ == "__main__":
    unittest.main()
