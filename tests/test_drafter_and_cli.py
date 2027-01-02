from __future__ import annotations

import ast
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


def _make_sample_payload(kind: str) -> dict:
    if kind == "x":
        return {
            "kind": "x",
            "mode": "central_feed",
            "window": "daily",
            "window_hours": 24,
            "date": "2026-12-16",
            "language": "en",
            "items": [
                {
                    "id": "1001",
                    "url": "https://x.com/builder1/status/1001",
                    "author_handle": "builder1",
                    "author_name": "Builder One",
                    "text": "Benchmarking KV cache quantization in production.",
                    "heat_score": 420,
                }
            ],
            "stats": {"builders": 1, "backend": "central_feed"},
            "recent_headlines": [],
            "context_text": "--- 1. @builder1 (Builder One)\n[Tweet URL] https://x.com/builder1/status/1001\n[Text] KV cache quantization.",
            "prompts": {"x-digest": "# X Digest Rules\nCite tweet URLs.", "translate": "# Translate Rules\nUse English."},
            "config": {"language": "en", "timezone": "UTC"},
        }
    if kind == "podcast-week":
        return {
            "kind": "podcast-week",
            "mode": "central_feed",
            "days": 7,
            "date": "2026-12-16",
            "language": "bilingual",
            "episodes": [
                {
                    "video_id": "abc123def45",
                    "title": "Scaling Agent Memory",
                    "channel_name": "Latent Space",
                    "url": "https://youtu.be/abc123def45",
                    "published_at": "2026-12-15T10:00:00Z",
                    "duration_seconds": 3600,
                    "transcript_for_step1": "[00:00] Welcome to Latent Space.",
                }
            ],
            "stats": {"mode": "central_feed", "days": 7},
            "prompts": {"podcast-weekly": "# Podcast Weekly Rules", "translate": "# Translate Rules"},
            "config": {"language": "bilingual", "timezone": "UTC"},
        }
    return {
        "kind": "yt",
        "video_id": "dQw4w9WgXcQ",
        "url": "https://youtu.be/dQw4w9WgXcQ",
        "title": "Deep Dive on Inference Engines",
        "channel": "AI Engineer",
        "duration_seconds": 600,
        "description": "00:00 Intro\n03:00 Scheduler\n06:00 Benchmarks",
        "chapters": [
            {"title": "Intro", "start_seconds": 0, "timestamp": "00:00"},
            {"title": "Scheduler", "start_seconds": 180, "timestamp": "03:00"},
            {"title": "Benchmarks", "start_seconds": 360, "timestamp": "06:00"},
        ],
        "buckets": [
            {
                "title": "Intro",
                "start_seconds": 0,
                "timestamp": "00:00",
                "jump_url": "https://youtu.be/dQw4w9WgXcQ?t=0",
                "text": "[00:00] Welcome to the deep dive.",
            },
            {
                "title": "Scheduler",
                "start_seconds": 180,
                "timestamp": "03:00",
                "jump_url": "https://youtu.be/dQw4w9WgXcQ?t=180",
                "text": "[03:00] Continuous batching details.",
            },
            {
                "title": "Benchmarks",
                "start_seconds": 360,
                "timestamp": "06:00",
                "jump_url": "https://youtu.be/dQw4w9WgXcQ?t=360",
                "text": "[06:00] Throughput numbers.",
            },
        ],
        "transcript": "[00:00] Welcome.\n[03:00] Scheduler.\n[06:00] Benchmarks.",
        "language": "en",
        "prompts": {"podcast-deep-nav": "# Deep-Nav Spec", "translate": "# Translate Spec"},
        "config": {"language": "en", "timezone": "UTC"},
    }


def _seed_user_dir(root: Path, *, cfg: dict | None = None) -> Path:
    u_dir = root / "user_home"
    (u_dir / "prompts").mkdir(parents=True, exist_ok=True)
    (u_dir / "state").mkdir(parents=True, exist_ok=True)
    (u_dir / "prompts" / "x-digest.md").write_text("# X Digest Prompt\n", encoding="utf-8")
    (u_dir / "prompts" / "podcast-weekly.md").write_text("# Podcast Weekly Prompt\n", encoding="utf-8")
    (u_dir / "prompts" / "podcast-deep-nav.md").write_text("# Podcast Deep Nav Prompt\n", encoding="utf-8")
    (u_dir / "prompts" / "translate.md").write_text("# Translate Prompt\n", encoding="utf-8")
    if cfg is not None:
        (u_dir / "config.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return u_dir


class DrafterAndCliTests(unittest.TestCase):
    def test_draft_with_agent_cmd_stdin_and_prompt_placeholder(self) -> None:
        from builder_brief import drafter

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            stdin_script = tmp_path / "echo_stdin.py"
            stdin_script.write_text(
                "import sys\n"
                "data = sys.stdin.read()\n"
                "assert 'KV cache quantization' in data\n"
                "sys.stdout.write('# Stdin Digest\\n\\nDraft ok.\\n')\n",
                encoding="utf-8",
            )
            arg_script = tmp_path / "echo_arg.py"
            arg_script.write_text(
                "import sys\n"
                "assert sys.argv[1] == '-p'\n"
                "assert 'KV cache quantization' in sys.argv[2]\n"
                "assert 'FIX_THIS' in sys.argv[2]\n"
                "sys.stdout.write('# Arg Digest\\n\\nPrompt arg ok.\\n')\n",
                encoding="utf-8",
            )

            payload = _make_sample_payload("x")

            # 1. Stdin mode (like `claude -p`)
            stdin_cmd = f'"{sys.executable}" "{stdin_script}" -p'
            with patch("builder_brief.drafter.subprocess.run", wraps=subprocess.run) as run_spy:
                out_stdin = drafter.draft_from_payload("x", payload, env={"AGENT_CMD": stdin_cmd})
            self.assertIn("# Stdin Digest", out_stdin)
            self.assertFalse(run_spy.call_args.kwargs.get("shell", False))
            self.assertIsNotNone(run_spy.call_args.kwargs.get("input"))

            # 2. {prompt} placeholder mode (like `agy -p {prompt}`)
            arg_cmd = f'"{sys.executable}" "{arg_script}" -p {{prompt}}'
            with patch("builder_brief.drafter.subprocess.run", wraps=subprocess.run) as run_spy:
                out_arg = drafter.draft_from_payload(
                    "x",
                    payload,
                    env={"AGENT_CMD": arg_cmd},
                    repair_feedback="FIX_THIS: invalid link",
                )
            self.assertIn("# Arg Digest", out_arg)
            self.assertFalse(run_spy.call_args.kwargs.get("shell", False))
            self.assertIsNone(run_spy.call_args.kwargs.get("input"))

            # 3. Windows-safe command splitting (`posix=False` preserves backslashes & strips outer quotes)
            win_tokens = drafter._split_command(
                'C:\\Tools\\agy.exe --mode="fast" -p "{prompt}"',
                posix=False,
            )
            self.assertEqual(win_tokens, ["C:\\Tools\\agy.exe", '--mode="fast"', "-p", "{prompt}"])
            win_simple = drafter._split_command('"C:\\Program Files\\Claude\\claude.exe" -p', posix=False)
            self.assertEqual(win_simple, ["C:\\Program Files\\Claude\\claude.exe", "-p"])

            # 4. Plain shell-split hook command strings and defensive JSON string arrays both work
            self.assertEqual(
                drafter._split_command("python3 /ABS/HOME/.awesome-builder-brief/hooks/send_telegram.py"),
                ["python3", "/ABS/HOME/.awesome-builder-brief/hooks/send_telegram.py"],
            )
            self.assertEqual(
                drafter._split_command('["python3", "/path with spaces/send_telegram.py"]'),
                ["python3", "/path with spaces/send_telegram.py"],
            )
            self.assertEqual(
                drafter._split_command('["python3", ""]', posix=True),
                ["[python3,", "]"],
            )
            self.assertEqual(
                drafter._split_command('["python3", ""]', posix=False),
                ['["python3",', "", "]"],
            )

    def test_draft_with_pure_requests_rest_openai_gemini_anthropic(self) -> None:
        from builder_brief import cli, drafter

        # Verify zero LLM SDK imports across drafter.py and cli.py (and not loaded in sys.modules)
        forbidden = ("openai", "anthropic", "google.genai", "google.generativeai", "litellm")
        for mod_path in (Path(drafter.__file__), Path(cli.__file__)):
            tree = ast.parse(mod_path.read_text(encoding="utf-8"), filename=str(mod_path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        for bad in forbidden:
                            self.assertFalse(
                                alias.name == bad or alias.name.startswith(bad + "."),
                                msg=f"Forbidden import {alias.name} in {mod_path}",
                            )
                elif isinstance(node, ast.ImportFrom):
                    mod = node.module or ""
                    for bad in forbidden:
                        self.assertFalse(
                            mod == bad or mod.startswith(bad + "."),
                            msg=f"Forbidden import from {mod} in {mod_path}",
                        )
                    if mod == "google":
                        for alias in node.names:
                            self.assertNotIn(alias.name, {"genai", "generativeai"})

        payload = _make_sample_payload("podcast-week")
        fake_openai_key = "sk-" + "openai_dummy_1234567890"
        fake_gemini_key = "AIza" + "DummyGeminiKey1234567890123456789012"
        fake_anthropic_key = "sk-ant-" + "dummy_anthropic_1234567890"

        captured: list[dict] = []

        def _fake_post(url: str, *, headers=None, json=None, timeout=None, **kwargs):
            captured.append({"url": url, "headers": dict(headers or {}), "json": json, "timeout": timeout})
            resp = MagicMock()
            resp.status_code = 200
            if "chat/completions" in url:
                resp.json.return_value = {"choices": [{"message": {"content": "# OpenAI Draft\nOk"}}]}
            elif ":generateContent" in url:
                resp.json.return_value = {
                    "candidates": [{"content": {"parts": [{"text": "# Gemini "}, {"text": "Draft\nOk"}]}}]
                }
            elif url.endswith("/messages"):
                resp.json.return_value = {"content": [{"type": "text", "text": "# Anthropic Draft\nOk"}]}
            else:
                resp.status_code = 404
                resp.text = "Not found"
            return resp

        with patch("requests.Session.post", side_effect=_fake_post):
            out_oai = drafter.draft_from_payload(
                "podcast-week",
                payload,
                env={
                    "LLM_PROVIDER": "openai",
                    "LLM_API_KEY": fake_openai_key,
                    "LLM_MODEL": "gpt-4o-mini",
                    "LLM_BASE_URL": "https://api.example.test/v1",
                },
            )
            out_gem = drafter.draft_from_payload(
                "podcast-week",
                payload,
                env={
                    "LLM_PROVIDER": "gemini",
                    "LLM_API_KEY": fake_gemini_key,
                    "LLM_MODEL": "gemini-2.5-flash",
                },
            )
            out_ant = drafter.draft_from_payload(
                "podcast-week",
                payload,
                env={
                    "LLM_PROVIDER": "anthropic",
                    "LLM_API_KEY": fake_anthropic_key,
                    "LLM_MODEL": "claude-sonnet-4-20250514",
                },
            )

        self.assertEqual(out_oai, "# OpenAI Draft\nOk")
        self.assertEqual(out_gem, "# Gemini Draft\nOk")
        self.assertEqual(out_ant, "# Anthropic Draft\nOk")

        self.assertEqual(len(captured), 3)
        # OpenAI assertions
        self.assertEqual(captured[0]["url"], "https://api.example.test/v1/chat/completions")
        self.assertEqual(captured[0]["headers"].get("Authorization"), f"Bearer {fake_openai_key}")
        self.assertIn("messages", captured[0]["json"])
        # Gemini assertions (header key, not URL query string)
        self.assertEqual(
            captured[1]["url"],
            "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent",
        )
        self.assertNotIn("key=", captured[1]["url"])
        self.assertEqual(captured[1]["headers"].get("x-goog-api-key"), fake_gemini_key)
        self.assertIn("contents", captured[1]["json"])
        # Anthropic assertions
        self.assertEqual(captured[2]["url"], "https://api.anthropic.com/v1/messages")
        self.assertEqual(captured[2]["headers"].get("x-api-key"), fake_anthropic_key)
        self.assertEqual(captured[2]["headers"].get("anthropic-version"), "2023-06-01")
        self.assertIn("max_tokens", captured[2]["json"])
        self.assertIn("messages", captured[2]["json"])

        # Secret redaction when REST endpoint fails and echoes secret back
        def _failing_post(url: str, *, headers=None, json=None, timeout=None, **kwargs):
            resp = MagicMock()
            resp.status_code = 401
            resp.text = f"Unauthorized: bad key {fake_openai_key} in Authorization: Bearer {fake_openai_key}"
            return resp

        with patch("requests.Session.post", side_effect=_failing_post):
            with self.assertRaises(RuntimeError) as ctx:
                drafter.draft_from_payload(
                    "podcast-week",
                    payload,
                    env={"LLM_PROVIDER": "openai", "LLM_API_KEY": fake_openai_key, "LLM_MODEL": "gpt-4o-mini"},
                )
        self.assertNotIn(fake_openai_key, str(ctx.exception))

        # Boundary-straddling secret across 400-char REST HTTP error cutoff must not leak partial prefix
        boundary_key = "sk-" + "boundary_secret_token_987654321"
        def _boundary_failing_post(url: str, *, headers=None, json=None, timeout=None, **kwargs):
            resp = MagicMock()
            resp.status_code = 500
            resp.text = ("E" * 392) + boundary_key + " tail_msg"
            return resp

        with patch("requests.Session.post", side_effect=_boundary_failing_post):
            with self.assertRaises(RuntimeError) as b_ctx:
                drafter.draft_from_payload(
                    "podcast-week",
                    payload,
                    env={"LLM_PROVIDER": "openai", "LLM_API_KEY": boundary_key, "LLM_MODEL": "gpt-4o-mini"},
                )
        self.assertNotIn(boundary_key, str(b_ctx.exception))
        self.assertNotIn("sk-bound", str(b_ctx.exception))
        self.assertIn("***", str(b_ctx.exception))

        # Boundary-straddling secret across AGENT_CMD 500-char exit-error & 300-char empty-output cutoffs
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fail_cli = tmp_path / "fail_cli.py"
            fail_cli.write_text(
                "import os, sys\n"
                "tok = os.environ['LLM_API_KEY']\n"
                "sys.stderr.write(('F' * 492) + tok + ' end')\n"
                "sys.exit(2)\n",
                encoding="utf-8",
            )
            with self.assertRaises(RuntimeError) as cli_err_ctx:
                drafter.draft_from_payload(
                    "x",
                    _make_sample_payload("x"),
                    env={
                        "AGENT_CMD": f'"{sys.executable}" "{fail_cli}"',
                        "LLM_API_KEY": boundary_key,
                    },
                )
            self.assertNotIn(boundary_key, str(cli_err_ctx.exception))
            self.assertNotIn("sk-bound", str(cli_err_ctx.exception))
            self.assertIn("***", str(cli_err_ctx.exception))

            empty_cli = tmp_path / "empty_cli.py"
            empty_cli.write_text(
                "import os, sys\n"
                "tok = os.environ['LLM_API_KEY']\n"
                "sys.stderr.write(('G' * 292) + tok + ' end')\n",
                encoding="utf-8",
            )
            with self.assertRaises(RuntimeError) as empty_err_ctx:
                drafter.draft_from_payload(
                    "x",
                    _make_sample_payload("x"),
                    env={
                        "AGENT_CMD": f'"{sys.executable}" "{empty_cli}"',
                        "LLM_API_KEY": boundary_key,
                    },
                )
            self.assertNotIn(boundary_key, str(empty_err_ctx.exception))
            self.assertNotIn("sk-bound", str(empty_err_ctx.exception))
            self.assertIn("***", str(empty_err_ctx.exception))

    def test_run_auto_x_records_state_only_after_draft_succeeds_and_invokes_delivery_hook(self) -> None:
        from builder_brief import drafter

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            archive_dir = tmp_path / "custom_digests"
            hook_out = tmp_path / "hook_receipt.json"
            hook_script = tmp_path / "deliver.py"
            hook_script.write_text(
                "import json, os, sys\n"
                "from pathlib import Path\n"
                "data = {\n"
                "  'stdin': sys.stdin.read(),\n"
                "  'BRIEF_KIND': os.environ.get('BRIEF_KIND'),\n"
                "  'BRIEF_TARGET_ID': os.environ.get('BRIEF_TARGET_ID'),\n"
                "  'BRIEF_FILE': os.environ.get('BRIEF_FILE'),\n"
                "}\n"
                f"Path({str(hook_out)!r}).write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')\n",
                encoding="utf-8",
            )
            cfg = {
                "version": 1,
                "platform": "other",
                "onboarding_complete": True,
                "language": "en",
                "timezone": "UTC",
                "x": {
                    "enabled": True,
                    "mode": "central_feed",
                    "frequency": "daily",
                    "schedule_time": "09:00",
                    "weekly_day": None,
                    "list_id": "2122626655709729074",
                    "window_hours": 24,
                    "per_account_cap": 2,
                },
                "podcast": {
                    "enabled": True,
                    "mode": "central_feed",
                    "frequency": "weekly",
                    "schedule_time": "09:00",
                    "weekly_day": "sunday",
                    "per_channel_cap": 5,
                    "custom_channels": [],
                    "disabled_starter_handles": [],
                    "extra_guests": [],
                },
                "delivery": {
                    "mode": "local_file",
                    "local_dir": str(archive_dir),
                    "command": f'"{sys.executable}" "{hook_script}"',
                    "notes": "",
                },
            }
            u_dir = _seed_user_dir(tmp_path, cfg=cfg)
            payload = _make_sample_payload("x")
            state_urls_file = u_dir / "state" / "x_sent_urls.json"
            state_heads_file = u_dir / "state" / "x_recent_headlines.json"

            # 1. Failed draft must leave x_sent_urls.json & x_recent_headlines.json untouched and NOT invoke hook or save archive
            with patch("builder_brief.drafter.prepare_x_payload", return_value=payload):
                with patch("builder_brief.drafter.draft_from_payload", side_effect=RuntimeError("drafter down")):
                    buf_err = io.StringIO()
                    with contextlib.redirect_stderr(buf_err):
                        rc_fail = drafter.run_auto("x", user_dir=u_dir)

            self.assertNotEqual(rc_fail, 0)
            self.assertFalse(state_urls_file.exists())
            self.assertFalse(state_heads_file.exists())
            self.assertFalse(hook_out.exists())
            self.assertFalse(archive_dir.exists())

            good_md = (
                "# X Deep Debates\n\n"
                "### [KV Cache Quantization](https://x.com/builder1/status/1001)\n\n"
                "- Builders debated 4-bit KV cache tradeoffs.\n"
            )

            # 2. Failed delivery.command (non-zero exit) must leave x_sent_urls.json & x_recent_headlines.json untouched
            fail_hook_script = tmp_path / "deliver_fail.py"
            fail_hook_script.write_text("import sys\nsys.exit(1)\n", encoding="utf-8")
            fail_cfg = json.loads(json.dumps(cfg))
            fail_cfg["delivery"]["command"] = f'"{sys.executable}" "{fail_hook_script}"'
            (u_dir / "config.json").write_text(json.dumps(fail_cfg, indent=2), encoding="utf-8")

            with patch("builder_brief.drafter.prepare_x_payload", return_value=payload):
                with patch("builder_brief.drafter.draft_from_payload", return_value=good_md):
                    buf_out_deliv = io.StringIO()
                    buf_err_deliv = io.StringIO()
                    with contextlib.redirect_stdout(buf_out_deliv), contextlib.redirect_stderr(buf_err_deliv):
                        rc_hook_fail = drafter.run_auto("x", user_dir=u_dir)

            self.assertNotEqual(rc_hook_fail, 0)
            self.assertIn("exited with code 1", buf_err_deliv.getvalue())
            self.assertEqual(buf_out_deliv.getvalue(), "")
            self.assertFalse(state_urls_file.exists())
            self.assertFalse(state_heads_file.exists())

            # Restore working delivery config
            (u_dir / "config.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")

            # 3. OSError inside record_x_digest is caught cleanly, emits redacted diagnostics to stderr, and returns non-zero
            secret_tok = "sk-" + "record_x_oserror_1234567890"
            with patch("builder_brief.drafter.prepare_x_payload", return_value=payload):
                with patch("builder_brief.drafter.draft_from_payload", return_value=good_md):
                    with patch(
                        "builder_brief.drafter.record_x_digest",
                        side_effect=OSError(f"disk full while saving Bearer {secret_tok}"),
                    ):
                        buf_out_os = io.StringIO()
                        buf_err_os = io.StringIO()
                        with contextlib.redirect_stdout(buf_out_os), contextlib.redirect_stderr(buf_err_os):
                            rc_os_err = drafter.run_auto(
                                "x",
                                user_dir=u_dir,
                                env={"LLM_API_KEY": secret_tok},
                            )

            self.assertNotEqual(rc_os_err, 0)
            self.assertIn("disk full", buf_err_os.getvalue())
            self.assertNotIn(secret_tok, buf_err_os.getvalue())
            self.assertEqual(buf_out_os.getvalue(), "")
            self.assertFalse(state_urls_file.exists())
            self.assertFalse(state_heads_file.exists())

            # 4. Successful draft AND delivery commits x_sent_urls.json & x_recent_headlines.json, archives, and pipes Markdown
            with patch("builder_brief.drafter.prepare_x_payload", return_value=payload):
                with patch("builder_brief.drafter.draft_from_payload", return_value=good_md):
                    buf_out = io.StringIO()
                    with contextlib.redirect_stdout(buf_out):
                        rc_ok = drafter.run_auto("x", user_dir=u_dir)

            self.assertEqual(rc_ok, 0)
            self.assertIn("KV Cache Quantization", buf_out.getvalue())
            self.assertTrue(state_urls_file.is_file())
            sent_data = json.loads(state_urls_file.read_text(encoding="utf-8"))
            self.assertIn("https://x.com/builder1/status/1001", sent_data)
            self.assertTrue(state_heads_file.is_file())
            heads_data = json.loads(state_heads_file.read_text(encoding="utf-8"))
            self.assertTrue(any("KV Cache Quantization" in v for v in heads_data.values()))

            archived_files = list((archive_dir / "x").glob("*.md"))
            self.assertEqual(len(archived_files), 1)
            self.assertEqual(archived_files[0].read_text(encoding="utf-8"), good_md)

            self.assertTrue(hook_out.is_file())
            hook_data = json.loads(hook_out.read_text(encoding="utf-8"))
            self.assertEqual(hook_data["stdin"], good_md)
            self.assertEqual(hook_data["BRIEF_KIND"], "x")
            self.assertEqual(hook_data["BRIEF_FILE"], str(archived_files[0]))

    def test_run_auto_yt_retries_once_on_verify_failure(self) -> None:
        from builder_brief import drafter

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            archive_dir = tmp_path / "digests"
            cfg = {
                "version": 1,
                "platform": "other",
                "onboarding_complete": True,
                "language": "en",
                "timezone": "UTC",
                "x": {
                    "enabled": True,
                    "mode": "central_feed",
                    "frequency": "daily",
                    "schedule_time": "09:00",
                    "weekly_day": None,
                    "list_id": "2122626655709729074",
                    "window_hours": 24,
                    "per_account_cap": 2,
                },
                "podcast": {
                    "enabled": True,
                    "mode": "central_feed",
                    "frequency": "weekly",
                    "schedule_time": "09:00",
                    "weekly_day": "sunday",
                    "per_channel_cap": 5,
                    "custom_channels": [],
                    "disabled_starter_handles": [],
                    "extra_guests": [],
                },
                "delivery": {
                    "mode": "local_file",
                    "local_dir": str(archive_dir),
                    "command": None,
                    "notes": "",
                },
            }
            u_dir = _seed_user_dir(tmp_path, cfg=cfg)
            tx_payload = {
                "video_id": "dQw4w9WgXcQ",
                "url": "https://youtu.be/dQw4w9WgXcQ",
                "title": "Deep Dive on Inference Engines",
                "channel": "AI Engineer",
                "duration_seconds": 600,
                "description": "00:00 Intro\n03:00 Scheduler\n06:00 Benchmarks",
                "chapters": [
                    {"title": "Intro", "start_seconds": 0, "timestamp": "00:00"},
                    {"title": "Scheduler", "start_seconds": 180, "timestamp": "03:00"},
                    {"title": "Benchmarks", "start_seconds": 360, "timestamp": "06:00"},
                ],
                "transcript": "[00:00] Welcome.\n[03:00] Scheduler.\n[06:00] Benchmarks.",
                "language": "en",
                "source": "free",
                "coverage": 1.0,
                "cached": False,
            }

            bad_draft = (
                "# [Deep Dive on Inference Engines](https://youtu.be/dQw4w9WgXcQ)\n\n"
                "## [00:00](https://youtu.be/dQw4w9WgXcQ?t=0) Intro\n\n- Intro\n\n"
                "## [99:00](https://youtu.be/dQw4w9WgXcQ?t=5940) Bad Chapter\n\n- Out of bounds\n\n"
                "## [06:00](https://youtu.be/dQw4w9WgXcQ?t=360) Benchmarks\n\n- End\n"
            )
            good_draft = (
                "# [Deep Dive on Inference Engines](https://youtu.be/dQw4w9WgXcQ)\n\n"
                "## [00:00](https://youtu.be/dQw4w9WgXcQ?t=0) Intro\n\n- Intro\n\n"
                "## [03:00](https://youtu.be/dQw4w9WgXcQ?t=180) Scheduler\n\n- Scheduler\n\n"
                "## [06:00](https://youtu.be/dQw4w9WgXcQ?t=360) Benchmarks\n\n- Benchmarks\n"
            )

            # Case A: first fails verify, second passes verify with repair_feedback
            with patch("builder_brief.drafter.fetch_transcript", return_value=tx_payload):
                with patch("builder_brief.drafter.draft_from_payload", side_effect=[bad_draft, good_draft]) as draft_mock:
                    buf_out = io.StringIO()
                    with contextlib.redirect_stdout(buf_out):
                        rc = drafter.run_auto("yt", user_dir=u_dir, url="https://youtu.be/dQw4w9WgXcQ")

            self.assertEqual(rc, 0)
            self.assertEqual(draft_mock.call_count, 2)
            self.assertIsNone(draft_mock.call_args_list[0].kwargs.get("repair_feedback"))
            feedback = draft_mock.call_args_list[1].kwargs.get("repair_feedback") or ""
            self.assertIn("out of bounds", feedback.lower())
            saved_yt = list((archive_dir / "podcast-deep-nav").glob("*-dQw4w9WgXcQ.md"))
            self.assertEqual(len(saved_yt), 1)

            # Case B: both attempts fail -> non-zero return, zero delivery
            archive_dir2 = tmp_path / "digests_fail"
            cfg["delivery"]["local_dir"] = str(archive_dir2)
            (u_dir / "config.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")
            with patch("builder_brief.drafter.fetch_transcript", return_value=tx_payload):
                with patch("builder_brief.drafter.draft_from_payload", side_effect=[bad_draft, bad_draft]):
                    buf_err = io.StringIO()
                    with contextlib.redirect_stderr(buf_err):
                        rc_fail = drafter.run_auto("yt", user_dir=u_dir, url="https://youtu.be/dQw4w9WgXcQ")

            self.assertNotEqual(rc_fail, 0)
            self.assertIn("out of bounds", buf_err.getvalue().lower())
            self.assertFalse(archive_dir2.exists())

    def test_cli_subcommands_demo_doctor_verify_and_secret_redaction(self) -> None:
        from builder_brief import cli, maintainer

        parser = cli.build_parser()
        sample_invocations = [
            ["morning"],
            ["morning", "x", "--live", "--window", "weekly", "--out", "x.json"],
            ["morning", "x", "--record", "--input", "draft.md", "--archive"],
            ["morning", "podcast", "--live", "--days", "14", "--out", "p.json"],
            ["morning", "x", "--input", "x.json", "--out", "draft.md"],
            ["morning", "podcast", "--demo"],
            ["deep", "https://youtu.be/dQw4w9WgXcQ", "--prefer-free", "--prepare", "--out", "yt.json"],
            ["deep", "--verify", "--input", "draft.md", "--meta", "yt.json"],
            ["deep", "https://youtu.be/dQw4w9WgXcQ"],
            ["source", "add", "https://www.youtube.com/@lexfridman", "--channel-id", "UCSHZKyawb77ixDdsGog4iWA", "--category", "mixed"],
            ["source", "delete", "https://www.youtube.com/@a16z"],
            ["doctor", "--json"],
            ["config"],
            ["config", "show", "--json"],
            ["config", "set", "language", "zh"],
        ]
        for argv in sample_invocations:
            ns = parser.parse_args(argv)
            self.assertEqual(ns.command, argv[0])

        m_parser = maintainer.build_parser()
        for m_argv in (
            ["sync-roster", "--list-id", "2122626655709729074"],
            ["feed-build", "--out-dir", "_feeds_out", "--prev-feeds-dir", "_prev", "--state-in", "state.json"],
        ):
            m_ns = m_parser.parse_args(m_argv)
            self.assertEqual(m_ns.command, m_argv[0])

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_repo = tmp_path / "repo"
            (fake_repo / "samples").mkdir(parents=True, exist_ok=True)
            (fake_repo / "samples" / "sample-x-digest.md").write_text("# Sample X\n测试中文输出\n", encoding="utf-8")
            (fake_repo / "samples" / "sample-podcast-weekly.md").write_text("# Sample Podcast Weekly\n", encoding="utf-8")
            (fake_repo / "samples" / "sample-podcast-deep-nav.md").write_text("# Sample Deep Nav\n", encoding="utf-8")

            # demo with temp repo_root
            out_demo = io.StringIO()
            with contextlib.redirect_stdout(out_demo):
                rc_demo = cli.main(["morning", "x", "--demo", "--repo-root", str(fake_repo)])
            self.assertEqual(rc_demo, 0)
            self.assertIn("# Sample X", out_demo.getvalue())
            self.assertIn("测试中文输出", out_demo.getvalue())

            # deep --verify CLI pass and fail
            meta_file = tmp_path / "meta.json"
            meta_file.write_text(json.dumps({"video_id": "dQw4w9WgXcQ", "duration_seconds": 600}), encoding="utf-8")
            good_file = tmp_path / "good_yt.md"
            good_file.write_text(
                "# [Title](https://youtu.be/dQw4w9WgXcQ)\n"
                "## [00:00](https://youtu.be/dQw4w9WgXcQ?t=0) A\n"
                "## [02:00](https://youtu.be/dQw4w9WgXcQ?t=120) B\n"
                "## [05:00](https://youtu.be/dQw4w9WgXcQ?t=300) C\n",
                encoding="utf-8",
            )
            bad_file = tmp_path / "bad_yt.md"
            bad_file.write_text("# [Title](https://youtu.be/dQw4w9WgXcQ)\nOnly one line.\n", encoding="utf-8")
            cliche_file = tmp_path / "cliche_yt.md"
            cliche_file.write_text(
                "# [Title](https://youtu.be/dQw4w9WgXcQ)\n"
                "## [00:00](https://youtu.be/dQw4w9WgXcQ?t=0) A\nThis is a paradigm shift.\n"
                "## [02:00](https://youtu.be/dQw4w9WgXcQ?t=120) B\nDetails.\n"
                "## [05:00](https://youtu.be/dQw4w9WgXcQ?t=300) C\nMore.\n",
                encoding="utf-8",
            )
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.main(["deep", "--verify", "--input", str(good_file), "--meta", str(meta_file)]), 0)
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertNotEqual(cli.main(["deep", "--verify", "--input", str(bad_file), "--meta", str(meta_file)]), 0)
            cliche_err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(cliche_err):
                rc_cliche = cli.main(["deep", "--verify", "--input", str(cliche_file), "--meta", str(meta_file)])
            self.assertEqual(rc_cliche, 1)
            self.assertIn("paradigm shift", cliche_err.getvalue().lower())

            # doctor never prints raw secrets
            u_dir = _seed_user_dir(tmp_path)
            secret_sd = "sd_doctor_secret_token_11111"
            secret_xb = "xv2_doctor_bearer_token_22222"
            secret_llm = "sk-" + "doctor_secret_key_abcdef12345"
            secret_yt = "AIza" + "DoctorYouTubeSecretKey123456789012"
            secret_proxy = "http" + "://puser:ppass_secret@proxy.example:8443"
            (u_dir / ".env").write_text(
                f"SOCIALDATA_API_KEY={secret_sd}\n"
                f"X_BEARER_TOKEN={secret_xb}\n"
                f"X_API_PROVIDER=socialdata\n"
                f"LLM_API_KEY={secret_llm}\n"
                f"YOUTUBE_DATA_API_KEY={secret_yt}\n"
                f"HTTPS_PROXY={secret_proxy}\n",
                encoding="utf-8",
            )

            from builder_brief.ai_discovery import PROVIDER_ENV_KEYS

            clean_env = {
                k: v
                for k, v in os.environ.items()
                if k
                not in {
                    "SOCIALDATA_API_KEY",
                    "X_BEARER_TOKEN",
                    "X_API_PROVIDER",
                    "YOUTUBE_DATA_API_KEY",
                    "YOUTUBE_TRANSCRIPT_API_KEY",
                    "LLM_API_KEY",
                    "LLM_REASONING_EFFORT",
                    "AGENT_CMD",
                    "HTTPS_PROXY",
                    "HTTP_PROXY",
                    *PROVIDER_ENV_KEYS,
                }
            }
            clean_env["PYTHONPATH"] = str(SRC_DIR)
            clean_env["PYTHONUTF8"] = "1"
            clean_env["PYTHONWARNINGS"] = "ignore:urllib3 v2 only supports OpenSSL"
            clean_env["BUILDER_BRIEF_OFFLINE"] = "1"

            proc_doc = subprocess.run(
                [sys.executable, "-m", "builder_brief", "doctor", "--json", "--user-dir", str(u_dir)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=clean_env,
                check=False,
            )
            self.assertEqual(proc_doc.returncode, 0, msg=proc_doc.stderr)
            combined_doc = proc_doc.stdout + "\n" + proc_doc.stderr
            for leak in (secret_sd, secret_xb, secret_llm, secret_yt, "puser", "ppass_secret"):
                self.assertNotIn(leak, combined_doc)
            doc_json = json.loads(proc_doc.stdout)
            self.assertTrue(doc_json["optional_keys"]["SOCIALDATA_API_KEY"])
            self.assertTrue(doc_json["optional_keys"]["X_BEARER_TOKEN"])
            self.assertTrue(doc_json["optional_keys"]["X_API_PROVIDER"])
            self.assertTrue(doc_json["optional_keys"]["LLM_API_KEY"])
            self.assertFalse(doc_json["optional_keys"]["YOUTUBE_TRANSCRIPT_API_KEY"])

            proc_doc_panel = subprocess.run(
                [sys.executable, "-m", "builder_brief", "doctor", "--user-dir", str(u_dir)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=clean_env,
                check=False,
            )
            self.assertEqual(proc_doc_panel.returncode, 0, msg=proc_doc_panel.stderr)
            self.assertIn("BRIEF Doctor", proc_doc_panel.stdout)
            for leak in (secret_sd, secret_xb, secret_llm, secret_yt, "puser", "ppass_secret"):
                self.assertNotIn(leak, proc_doc_panel.stdout)

            # Subprocess UTF-8 check for `python3 -m builder_brief morning x --demo`
            proc_demo = subprocess.run(
                [sys.executable, "-m", "builder_brief", "morning", "x", "--demo", "--repo-root", str(fake_repo)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=clean_env,
                check=False,
            )
            self.assertEqual(proc_demo.returncode, 0, msg=proc_demo.stderr)
            self.assertIn("测试中文输出", proc_demo.stdout)

            # Verify remaining CLI handlers dispatch cleanly end-to-end with mocks
            ns_paid = parser.parse_args(["deep", "dQw4w9WgXcQ", "--prefer-paid"])
            self.assertFalse(ns_paid.prefer_free)

            x_out = tmp_path / "x_payload.json"
            p_out = tmp_path / "p_payload.json"
            yt_out = tmp_path / "yt_payload.json"
            draft_out = tmp_path / "x_draft.md"
            members_json = tmp_path / "members.json"
            members_json.write_text(json.dumps([{"handle": "karpathy", "name": "Andrej"}]), encoding="utf-8")
            readme_dir = tmp_path / "readme_repo"
            readme_dir.mkdir(exist_ok=True)
            (readme_dir / "README.md").write_text(
                "<!-- ROSTER:X:START -->\nold\n<!-- ROSTER:X:END -->\n"
                "<!-- ROSTER:YT:START -->\nold\n<!-- ROSTER:YT:END -->\n",
                encoding="utf-8",
            )

            with contextlib.ExitStack() as stack:
                stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
                stack.enter_context(patch("builder_brief.cli.prepare_x_payload", return_value=_make_sample_payload("x")))
                stack.enter_context(
                    patch("builder_brief.cli.prepare_podcast_week_payload", return_value=_make_sample_payload("podcast-week"))
                )
                stack.enter_context(patch("builder_brief.cli.prepare_yt_payload", return_value=_make_sample_payload("yt")))
                stack.enter_context(patch("builder_brief.cli.draft_from_payload", return_value="# Draft\nhttps://x.com/builder1/status/1001\n"))
                stack.enter_context(patch("builder_brief.maintainer.build_central_feeds", return_value={"x_daily_count": 1}))
                stack.enter_context(patch("builder_brief.cli.run_auto", return_value=0))

                self.assertEqual(cli.main(["morning", "x", "--prepare", "--user-dir", str(u_dir), "--out", str(x_out)]), 0)
                self.assertEqual(cli.main(["morning", "x", "--input", str(x_out), "--out", str(draft_out), "--user-dir", str(u_dir)]), 0)
                self.assertEqual(cli.main(["morning", "x", "--record", "--input", str(draft_out), "--archive", "--user-dir", str(u_dir)]), 0)
                self.assertEqual(cli.main(["morning", "podcast", "--prepare", "--days", "14", "--user-dir", str(u_dir), "--out", str(p_out)]), 0)
                self.assertEqual(cli.main(["deep", "dQw4w9WgXcQ", "--prepare", "--prefer-paid", "--user-dir", str(u_dir), "--out", str(yt_out)]), 0)
                self.assertEqual(maintainer.main(["sync-roster", "--repo-root", str(readme_dir), "--members-json", str(members_json)]), 0)
                self.assertEqual(maintainer.main(["feed-build", "--out-dir", str(tmp_path / "feeds_out"), "--user-dir", str(u_dir)]), 0)
                self.assertEqual(cli.main(["morning", "podcast", "--user-dir", str(u_dir)]), 0)

            self.assertTrue(x_out.is_file())
            self.assertTrue(p_out.is_file())
            self.assertTrue(yt_out.is_file())
            self.assertTrue(draft_out.is_file())
            self.assertIn("https://x.com/karpathy", (readme_dir / "README.md").read_text(encoding="utf-8"))

            # doctor must NOT scrub AGENT_CMD values like "python" or "claude" from Python:/LLM_MODEL/User Dir,
            # while still masking real secrets in doctor and default-.env main() errors without --user-dir
            py_u_dir = tmp_path / "python_user_home"
            py_u_dir.mkdir(parents=True, exist_ok=True)
            default_secret = "custom_default_env_secret_778899"
            (py_u_dir / ".env").write_text(
                f"AGENT_CMD=python\n"
                f"LLM_MODEL=python-claude-custom\n"
                f"LLM_API_KEY={default_secret}\n"
                f"SOCIALDATA_API_KEY={secret_sd}\n",
                encoding="utf-8",
            )
            doc_env = dict(clean_env)
            doc_env["AGENT_CMD"] = "python"
            doc_env["LLM_MODEL"] = "python-claude-custom"
            proc_doc_agent = subprocess.run(
                [sys.executable, "-m", "builder_brief", "doctor", "--json", "--user-dir", str(py_u_dir)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=doc_env,
                check=False,
            )
            self.assertEqual(proc_doc_agent.returncode, 0, msg=proc_doc_agent.stderr)
            doc_agent_json = json.loads(proc_doc_agent.stdout)
            self.assertEqual(doc_agent_json["user_dir"], str(py_u_dir))
            self.assertEqual(doc_agent_json["retention_label"], "7d")
            self.assertTrue(doc_agent_json["optional_keys"]["AGENT_CMD"])
            self.assertEqual(doc_agent_json["llm"]["LLM_MODEL"], "python-claude-custom")
            self.assertEqual(doc_agent_json["python_version"], sys.version.split()[0])
            self.assertNotIn(default_secret, proc_doc_agent.stdout)
            self.assertNotIn(secret_sd, proc_doc_agent.stdout)

            # doctor reports Local Retention: off when retention_days is explicitly 0
            (py_u_dir / "config.json").write_text(
                json.dumps({"delivery": {"retention_days": 0}}),
                encoding="utf-8",
            )
            proc_doc_off = subprocess.run(
                [sys.executable, "-m", "builder_brief", "doctor", "--json", "--user-dir", str(py_u_dir)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=doc_env,
                check=False,
            )
            self.assertEqual(proc_doc_off.returncode, 0, msg=proc_doc_off.stderr)
            self.assertEqual(json.loads(proc_doc_off.stdout)["retention_label"], "off")

            # main() top-level error handler redacts DEFAULT_USER_DIR/.env secrets even when --user-dir is omitted
            (py_u_dir / ".env").write_text(
                f"AGENT_CMD=python\n"
                f"LLM_MODEL=python-claude-custom\n"
                f"LLM_API_KEY={default_secret}\n"
                f"SOCIALDATA_API_KEY={secret_sd}\n"
                f"X_BEARER_TOKEN={secret_xb}\n",
                encoding="utf-8",
            )
            buf_main_err = io.StringIO()
            with patch("builder_brief.cli.DEFAULT_USER_DIR", py_u_dir):
                with patch(
                    "builder_brief.cli.load_config",
                    side_effect=RuntimeError(f"boom {default_secret} {secret_sd} {secret_xb}"),
                ):
                    with contextlib.redirect_stderr(buf_main_err):
                        rc_main_err = cli.main(["morning", "x", "--prepare"])
            self.assertEqual(rc_main_err, 1)
            self.assertNotIn(default_secret, buf_main_err.getvalue())
            self.assertNotIn(secret_sd, buf_main_err.getvalue())
            self.assertNotIn(secret_xb, buf_main_err.getvalue())
            self.assertIn("***", buf_main_err.getvalue())

            # config show/set, source add/mute, and doctor YouTube Captions Note
            cfg_u_dir = tmp_path / "cfg_cli_home"
            buf_set = io.StringIO()
            with contextlib.redirect_stdout(buf_set):
                rc_set = cli.main(["config", "set", "language", "bilingual", "--user-dir", str(cfg_u_dir)])
            self.assertEqual(rc_set, 0)
            self.assertEqual(json.loads(buf_set.getvalue())["value"], "bilingual")

            buf_show = io.StringIO()
            with contextlib.redirect_stdout(buf_show):
                rc_show = cli.main(["config", "show", "--json", "--user-dir", str(cfg_u_dir)])
            self.assertEqual(rc_show, 0)
            self.assertEqual(json.loads(buf_show.getvalue())["language"], "bilingual")

            buf_show_panel = io.StringIO()
            with contextlib.redirect_stdout(buf_show_panel):
                rc_show_panel = cli.main(["config", "show", "--user-dir", str(cfg_u_dir)])
            self.assertEqual(rc_show_panel, 0)
            self.assertIn("BRIEF Config", buf_show_panel.getvalue())

            buf_bad_set = io.StringIO()
            with contextlib.redirect_stderr(buf_bad_set):
                rc_bad_set = cli.main(["config", "set", "podcast.schedule_time", "99:99", "--user-dir", str(cfg_u_dir)])
            self.assertEqual(rc_bad_set, 1)
            self.assertIn("HH:MM", buf_bad_set.getvalue())

            buf_add = io.StringIO()
            with patch("builder_brief.cli.resolve_channel_handle", return_value="UCResolvedCli000000001"):
                with contextlib.redirect_stdout(buf_add):
                    rc_add = cli.main(
                        [
                            "source",
                            "add",
                            "https://www.youtube.com/@NewBuilderPod",
                            "--name",
                            "New Builder Pod",
                            "--category",
                            "talk",
                            "--user-dir",
                            str(cfg_u_dir),
                        ]
                    )
            self.assertEqual(rc_add, 0)
            added_obj = json.loads(buf_add.getvalue())["added"]
            self.assertEqual(added_obj["channel_id"], "UCResolvedCli000000001")
            self.assertEqual(added_obj["category"], "talk")

            buf_del_custom = io.StringIO()
            with contextlib.redirect_stdout(buf_del_custom):
                rc_del_c = cli.main(
                    ["source", "delete", "https://www.youtube.com/@NewBuilderPod", "--user-dir", str(cfg_u_dir)]
                )
            self.assertEqual(rc_del_c, 0)
            self.assertTrue(json.loads(buf_del_custom.getvalue())["deleted"]["removed_custom"])

            buf_del_starter = io.StringIO()
            with contextlib.redirect_stdout(buf_del_starter):
                rc_del_s = cli.main(
                    ["source", "delete", "https://www.youtube.com/@a16z", "--user-dir", str(cfg_u_dir)]
                )
            self.assertEqual(rc_del_s, 0)
            self.assertTrue(json.loads(buf_del_starter.getvalue())["deleted"]["disabled_starter"])

            # doctor includes YouTube captions note when neither HTTPS_PROXY nor YOUTUBE_TRANSCRIPT_API_KEY is set,
            # and omits it once HTTPS_PROXY is configured
            hint_env = {**clean_env, "BUILDER_BRIEF_NO_AUTO_AGENT": "1"}
            proc_hint = subprocess.run(
                [sys.executable, "-m", "builder_brief", "doctor", "--json", "--user-dir", str(cfg_u_dir)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=hint_env,
                check=False,
            )
            self.assertEqual(proc_hint.returncode, 0, msg=proc_hint.stderr)
            hint_notes = "\n".join(json.loads(proc_hint.stdout)["notes"])
            self.assertIn("HTTPS_PROXY", hint_notes)
            self.assertIn("brief config", hint_notes)
            self.assertIn("AGENT_CMD", hint_notes)
            doc_notes_str = "\n".join(doc_json["notes"])
            self.assertNotIn("HTTPS_PROXY", doc_notes_str)
            self.assertNotIn("AGENT_CMD", doc_notes_str)
            self.assertIn("brief config", doc_notes_str)

    def test_blog_cli_commands_and_run_auto_blog_state_gate(self) -> None:
        from builder_brief import cli, drafter

        parser = cli.build_parser()
        for argv in (
            ["morning", "blog", "--prepare", "--live", "--days", "7", "--out", "b.json"],
            ["morning", "blog", "--record", "--input", "draft.md", "--archive"],
            ["deep", "https://borischerny.com/ai/2026/12/21/software-singularity.html", "--prepare", "--out", "bd.json"],
            ["source", "add", "https://borischerny.com/feed.xml", "--name", "Boris Cherny", "--category", "builder"],
            ["source", "delete", "https://huggingface.co/blog"],
            ["morning", "blog", "--demo"],
            ["deep", "https://borischerny.com/ai/2026/12/21/software-singularity.html", "--demo"],
            ["morning", "blog", "--input", "b.json"],
            ["deep", "--input", "bd.json"],
            ["morning", "blog", "--live"],
            ["deep", "https://borischerny.com/ai/2026/12/21/software-singularity.html"],
        ):
            ns = parser.parse_args(argv)
            self.assertEqual(ns.command, argv[0])

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            u_dir = tmp_path / "u"
            fake_repo = tmp_path / "repo"
            (fake_repo / "samples").mkdir(parents=True)
            (fake_repo / "samples" / "sample-blog-weekly.md").write_text("# Sample Blog Weekly\n", encoding="utf-8")
            (fake_repo / "samples" / "sample-blog-deep-dive.md").write_text("# Sample Blog Deep\n", encoding="utf-8")

            # demo blog and demo blog-deep
            out_b = io.StringIO()
            with contextlib.redirect_stdout(out_b):
                self.assertEqual(cli.main(["morning", "blog", "--demo", "--repo-root", str(fake_repo)]), 0)
            self.assertIn("# Sample Blog Weekly", out_b.getvalue())

            out_bd = io.StringIO()
            with contextlib.redirect_stdout(out_bd):
                self.assertEqual(
                    cli.main(["deep", "https://borischerny.com/ai/2026/12/21/software-singularity.html", "--demo", "--repo-root", str(fake_repo)]),
                    0,
                )
            self.assertIn("# Sample Blog Deep", out_bd.getvalue())

            # source add blog (offline default) + source delete blog by URL
            buf_add = io.StringIO()
            with contextlib.redirect_stdout(buf_add):
                rc_add = cli.main(["source", "add", "https://example.org/rss.xml", "--user-dir", str(u_dir)])
            self.assertEqual(rc_add, 0)
            self.assertEqual(json.loads(buf_add.getvalue())["added"]["feed_url"], "https://example.org/rss.xml")

            buf_del = io.StringIO()
            with contextlib.redirect_stdout(buf_del):
                rc_del = cli.main(["source", "delete", "https://example.org/rss.xml", "--user-dir", str(u_dir)])
            self.assertEqual(rc_del, 0)
            self.assertTrue(json.loads(buf_del.getvalue())["deleted"]["removed_custom"])

            # run_auto("blog") commits blog_sent_urls ONLY when delivery hook succeeds
            blog_payload = {
                "kind": "blog",
                "mode": "central_feed",
                "window_days": 7,
                "date": "2026-12-23",
                "language": "en",
                "items": [],
                "context_text": "ctx",
                "prompts": {"blog-weekly": "# Blog Weekly"},
                "config": {},
            }
            draft_md = (
                "# Builder Blog Shortlist · 2026-12-23 (7d)\n\n"
                "### 1. [Boris Cherny: Software Singularity](https://borischerny.com/ai/2026/12/21/software-singularity.html)\n"
            )
            with patch("builder_brief.drafter.prepare_blogs_payload", return_value=blog_payload), patch(
                "builder_brief.drafter.draft_from_payload", return_value=draft_md
            ), patch(
                "builder_brief.drafter.dispatch_delivery_hook",
                return_value={"saved_path": None, "archives_pruned": 0, "hook_ran": True, "hook_returncode": 1},
            ):
                with contextlib.redirect_stderr(io.StringIO()):
                    rc_fail = drafter.run_auto("blog", user_dir=u_dir)
            self.assertNotEqual(rc_fail, 0)
            self.assertFalse((u_dir / "state" / "blog_sent_urls.json").exists())

            with patch("builder_brief.drafter.prepare_blogs_payload", return_value=blog_payload), patch(
                "builder_brief.drafter.draft_from_payload", return_value=draft_md
            ), patch(
                "builder_brief.drafter.dispatch_delivery_hook",
                return_value={"saved_path": None, "archives_pruned": 0, "hook_ran": True, "hook_returncode": 0},
            ):
                with contextlib.redirect_stdout(io.StringIO()):
                    rc_ok = drafter.run_auto("blog", user_dir=u_dir)
            self.assertEqual(rc_ok, 0)
            self.assertTrue((u_dir / "state" / "blog_sent_urls.json").exists())

            # Anthropic REST default max_tokens is bumped to 8192
            captured_bodies: list[dict] = []

            def _fake_post(_url, headers=None, json=None, timeout=None):
                captured_bodies.append(json or {})
                resp = MagicMock(status_code=200)
                resp.json.return_value = {"content": [{"type": "text", "text": "# Draft"}]}
                return resp

            sess_mock = MagicMock()
            sess_mock.post.side_effect = _fake_post
            with patch("builder_brief.drafter.get_thread_session", return_value=sess_mock):
                drafter.draft_from_payload(
                    "blog",
                    blog_payload,
                    env={"LLM_API_KEY": "dummy-anthropic-test-key", "LLM_PROVIDER": "anthropic"},
                )
            self.assertEqual(captured_bodies[0]["max_tokens"], 8192)

    def test_run_auto_blog_deep_non_ascii_title_uses_url_hash_slug(self) -> None:
        from builder_brief import config, drafter

        with tempfile.TemporaryDirectory() as tmp:
            u_dir = Path(tmp)
            out_dir = u_dir / "digests"
            cfg = config.default_config()
            cfg["delivery"]["local_dir"] = str(out_dir)
            config.save_config(cfg, u_dir)

            url_a = "https://example.com/zh-post-a"
            url_b = "https://example.com/zh-post-b"
            payloads = {
                url_a: {"url": url_a, "title": "深入理解大语言模型推理优化", "content": "正文A" * 500, "prompts": {}},
                url_b: {"url": url_b, "title": "多智能体协作架构实践总结", "content": "正文B" * 500, "prompts": {}},
            }

            with patch(
                "builder_brief.drafter.prepare_blog_deep_payload",
                side_effect=lambda u, **kw: payloads[u],
            ), patch(
                "builder_brief.drafter.draft_from_payload",
                side_effect=lambda _t, p, **kw: f"# {p['title']}\n\nBody for {p['url']}",
            ):
                with contextlib.redirect_stdout(io.StringIO()):
                    rc_a = drafter.run_auto("blog-deep", url=url_a, user_dir=u_dir, repo_root=REPO_ROOT)
                    rc_b = drafter.run_auto("blog-deep", url=url_b, user_dir=u_dir, repo_root=REPO_ROOT)

            self.assertEqual(rc_a, 0)
            self.assertEqual(rc_b, 0)
            saved_files = sorted((out_dir / "blog-deep-dive").glob("*.md"))
            self.assertEqual(len(saved_files), 2)
            self.assertNotEqual(saved_files[0].name, saved_files[1].name)

    def test_prepare_blog_deep_payload_skips_central_feed_fetch_on_cache_hit(self) -> None:
        from builder_brief import blog_fetcher, config, drafter

        with tempfile.TemporaryDirectory() as tmp:
            u_dir = Path(tmp)
            cfg = config.default_config()
            config.save_config(cfg, u_dir)
            url = "https://example.com/cached-deep-dive"
            cache_dir = u_dir / "cache" / "blogs"
            cache_dir.mkdir(parents=True, exist_ok=True)
            cache_path = blog_fetcher._blog_cache_path(cache_dir, url)
            cache_path.write_text(
                json.dumps(
                    {
                        "url": url,
                        "title": "Cached Essay",
                        "blog_name": "Example Blog",
                        "published_at": "2026-12-21T00:00:00+00:00",
                        "content": "Full cached article text. " * 80,
                        "char_count": 2080,
                        "excerpt_only": False,
                        "excerpt_reason": "",
                        "source": "live_html",
                    }
                ),
                encoding="utf-8",
            )
            with patch("builder_brief.drafter._http_get_json") as mock_get:
                payload = drafter.prepare_blog_deep_payload(url, user_dir=u_dir, repo_root=REPO_ROOT)

            mock_get.assert_not_called()
            self.assertTrue(payload["cached"])
            self.assertEqual(payload["title"], "Cached Essay")

    def test_gh_hn_cli_commands_and_run_auto_state_gate(self) -> None:
        from builder_brief import cli, drafter

        parser = cli.build_parser()
        for argv in (
            ["morning", "gh-hn", "--prepare", "--live", "--since", "weekly", "--out", "g.json"],
            ["morning", "gh-hn", "--record", "--input", "draft.md", "--archive"],
            ["morning", "gh-hn", "--demo"],
            ["morning", "gh-hn", "--input", "g.json"],
            ["morning", "gh-hn", "--live"],
        ):
            ns = parser.parse_args(argv)
            self.assertEqual(ns.command, argv[0])

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            u_dir = tmp_path / "u"
            fake_repo = tmp_path / "repo"
            (fake_repo / "samples").mkdir(parents=True)
            (fake_repo / "samples" / "sample-gh-hn.md").write_text("# Sample GH-HN\n", encoding="utf-8")

            # demo gh-hn
            out_g = io.StringIO()
            with contextlib.redirect_stdout(out_g):
                self.assertEqual(cli.main(["morning", "gh-hn", "--demo", "--repo-root", str(fake_repo)]), 0)
            self.assertIn("# Sample GH-HN", out_g.getvalue())

            # doctor reports gh_hn mode (offline env var skips outbound network probes)
            out_doc = io.StringIO()
            with patch.dict(os.environ, {"BUILDER_BRIEF_OFFLINE": "1"}), contextlib.redirect_stdout(out_doc):
                self.assertEqual(cli.main(["doctor", "--json", "--user-dir", str(u_dir)]), 0)
            self.assertEqual(json.loads(out_doc.getvalue())["modes"]["gh_hn"], "central_feed")

            # run_auto("gh-hn") commits gh_hn_seen_history.json ONLY when delivery hook succeeds
            gh_payload = {
                "kind": "gh-hn",
                "mode": "central_feed",
                "since": "daily",
                "date": "2026-12-24",
                "language": "en",
                "github": {},
                "hacker_news": {},
                "context_text": "ctx",
                "prompts": {"gh-hn": "# GH HN"},
                "config": {},
            }
            draft_md = (
                "# GitHub Trending & Hacker News · 2026-12-24 (Daily)\n\n"
                "### 1. [vllm-project/vllm](https://github.com/vllm-project/vllm)\n"
            )
            with patch("builder_brief.drafter.prepare_gh_hn_payload", return_value=gh_payload), patch(
                "builder_brief.drafter.draft_from_payload", return_value=draft_md
            ), patch(
                "builder_brief.drafter.dispatch_delivery_hook",
                return_value={"saved_path": None, "archives_pruned": 0, "hook_ran": True, "hook_returncode": 1},
            ):
                with contextlib.redirect_stderr(io.StringIO()):
                    rc_fail = drafter.run_auto("gh-hn", user_dir=u_dir)
            self.assertNotEqual(rc_fail, 0)
            self.assertFalse((u_dir / "state" / "gh_hn_seen_history.json").exists())

            with patch("builder_brief.drafter.prepare_gh_hn_payload", return_value=gh_payload), patch(
                "builder_brief.drafter.draft_from_payload", return_value=draft_md
            ), patch(
                "builder_brief.drafter.dispatch_delivery_hook",
                return_value={"saved_path": None, "archives_pruned": 0, "hook_ran": True, "hook_returncode": 0},
            ):
                with contextlib.redirect_stdout(io.StringIO()):
                    rc_ok = drafter.run_auto("gh-hn", user_dir=u_dir)
            self.assertEqual(rc_ok, 0)
            self.assertTrue((u_dir / "state" / "gh_hn_seen_history.json").exists())

    def test_five_command_cli_clean_break_and_home_screen(self) -> None:
        from builder_brief import cli

        parser = cli.build_parser()
        sub_actions = [a for a in parser._actions if a.dest == "command"]
        self.assertEqual(len(sub_actions), 1)
        self.assertEqual(set(sub_actions[0].choices.keys()), {"morning", "deep", "source", "config", "doctor", "update"})

        for legacy in ("prepare-x", "fetch-yt", "verify-yt", "add-channel", "auto", "demo", "feed-build", "sync-roster"):
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as ctx:
                    parser.parse_args([legacy])
                self.assertEqual(ctx.exception.code, 2, msg=f"Legacy command {legacy!r} should exit 2")

        buf_home = io.StringIO()
        with contextlib.redirect_stdout(buf_home):
            rc = cli.main([])
        self.assertEqual(rc, 0)
        out_home = buf_home.getvalue()
        self.assertIn("Awesome Builder Brief — Only for REAL Builders.", out_home)
        for cmd in ("brief morning", "brief deep", "brief source", "brief config", "brief doctor", "brief update"):
            self.assertIn(cmd, out_home)

    def test_bare_brief_handles_keyboard_interrupt_during_intro_animation(self) -> None:
        from unittest import mock

        from builder_brief import cli

        with mock.patch.object(cli, "render_home_screen_interactive", side_effect=KeyboardInterrupt):
            rc = cli.main([])
        self.assertEqual(rc, 130)

    def test_cli_auto_detection_for_deep_and_source(self) -> None:
        from builder_brief import cli

        for yt_raw in (
            "https://youtu.be/ZEheHVY89Iw",
            "https://www.youtube.com/watch?v=ZEheHVY89Iw",
            "https://www.youtube.com/shorts/ZEheHVY89Iw",
            "ZEheHVY89Iw",
        ):
            self.assertEqual(cli._detect_deep_target(yt_raw), ("yt", yt_raw))

        for blog_raw in (
            "https://simonwillison.net/2026/Dec/21/claude-5-6/",
            "https://example.com/ab12CD34ef5",
        ):
            self.assertEqual(cli._detect_deep_target(blog_raw), ("blog-deep", blog_raw))

        self.assertEqual(cli._detect_source_target("@syntaxfm"), "yt")
        self.assertEqual(cli._detect_source_target("https://www.youtube.com/@syntaxfm"), "yt")
        self.assertEqual(cli._detect_source_target("https://example.com/feed.xml"), "blog")
        self.assertEqual(cli._detect_source_target("huggingface"), "blog")

    def test_piped_stdout_purity_even_when_stderr_is_tty(self) -> None:
        from builder_brief import cli

        class _FakeTTY(io.StringIO):
            def isatty(self) -> bool:
                return True

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            u_dir = _seed_user_dir(tmp_path)
            fake_repo = tmp_path / "repo"
            (fake_repo / "samples").mkdir(parents=True, exist_ok=True)
            (fake_repo / "samples" / "sample-morning-brief.md").write_text("# Morning Sample\n", encoding="utf-8")
            (fake_repo / "samples" / "sample-podcast-deep-nav.md").write_text("# Deep Sample\n", encoding="utf-8")

            cases = [
                (["morning", "--demo", "--repo-root", str(fake_repo)], None),
                (["morning", "--prepare", "--user-dir", str(u_dir), "--repo-root", str(fake_repo)], "json"),
                (["deep", "--demo", "--repo-root", str(fake_repo)], None),
                (["deep", "https://youtu.be/ZEheHVY89Iw", "--prepare", "--user-dir", str(u_dir)], "json"),
                (["config", "show", "--json", "--user-dir", str(u_dir)], "json"),
                (["doctor", "--json", "--user-dir", str(u_dir)], "json"),
            ]

            with contextlib.ExitStack() as stack:
                stack.enter_context(
                    patch("builder_brief.cli.prepare_morning_payload", return_value={"kind": "morning", "items": []})
                )
                stack.enter_context(
                    patch("builder_brief.cli.prepare_yt_payload", return_value=_make_sample_payload("yt"))
                )
                for argv, fmt in cases:
                    out_buf = io.StringIO()
                    err_tty = _FakeTTY()
                    with patch.dict(os.environ, {"BUILDER_BRIEF_OFFLINE": "1"}), contextlib.redirect_stdout(
                        out_buf
                    ), contextlib.redirect_stderr(err_tty):
                        rc = cli.main(argv)
                    self.assertEqual(rc, 0, msg=f"Command {argv} failed: {err_tty.getvalue()}")
                    out = out_buf.getvalue()
                    self.assertNotIn("\033[", out, msg=f"ANSI leaked to stdout for {argv}")
                    if fmt == "json":
                        parsed = json.loads(out)
                        self.assertIsInstance(parsed, dict)

            # Headless `brief morning` and `brief deep` run WallBreakerProgress strictly on stderr
            out_headless = io.StringIO()
            err_tty = _FakeTTY()
            with patch.dict(os.environ, {"TERM": "xterm-256color"}, clear=True), patch(
                "builder_brief.cli.run_auto", return_value=0
            ):
                with contextlib.redirect_stdout(out_headless), contextlib.redirect_stderr(err_tty):
                    rc_m = cli.main(["morning", "--user-dir", str(u_dir)])
                    rc_d = cli.main(["deep", "https://youtu.be/ZEheHVY89Iw", "--user-dir", str(u_dir)])
            self.assertEqual(rc_m, 0)
            self.assertEqual(rc_d, 0)
            self.assertEqual(out_headless.getvalue(), "")
            self.assertIn("\033[?25l", err_tty.getvalue())
            self.assertIn("\033[?25h", err_tty.getvalue())

    def test_run_auto_with_progress_flushes_cursor_before_replaying_stdout_and_stderr(self) -> None:
        from builder_brief import cli

        class _SharedStream(io.StringIO):
            def __init__(self, name: str, log: list[tuple[str, str]], *, tty: bool) -> None:
                super().__init__()
                self._name = name
                self._log = log
                self._tty = tty

            def isatty(self) -> bool:
                return self._tty

            def write(self, s: str) -> int:
                self._log.append((self._name, s))
                return super().write(s)

        with tempfile.TemporaryDirectory() as tmp:
            u_dir = _seed_user_dir(Path(tmp))

            # 1. Success path: progress exit (\033[?25h) precedes styled brief stdout on shared TTY
            events_ok: list[tuple[str, str]] = []
            shared_out = _SharedStream("stdout", events_ok, tty=True)
            shared_err = _SharedStream("stderr", events_ok, tty=True)

            def _fake_run_auto_ok(*args, **kwargs) -> int:
                print("# Morning Brief\n\nClean body without ANSI.\n")
                return 0

            with patch.dict(os.environ, {"TERM": "xterm-256color"}, clear=True), patch(
                "builder_brief.cli.run_auto", side_effect=_fake_run_auto_ok
            ):
                with contextlib.redirect_stdout(shared_out), contextlib.redirect_stderr(shared_err):
                    rc_ok = cli.main(["morning", "--user-dir", str(u_dir)])

            self.assertEqual(rc_ok, 0)
            self.assertIn("\033[", shared_out.getvalue())
            self.assertIn("Morning Brief", shared_out.getvalue())
            self.assertIn("Clean body without ANSI.", shared_out.getvalue())

            cursor_restore_idx = max(
                idx for idx, (stream, chunk) in enumerate(events_ok) if stream == "stderr" and "\033[?25h" in chunk
            )
            stdout_idx = min(
                idx for idx, (stream, chunk) in enumerate(events_ok) if stream == "stdout" and "Morning Brief" in chunk
            )
            self.assertLess(cursor_restore_idx, stdout_idx)

            # 1b. --raw or piped non-TTY stdout stays pure unstyled Markdown without ANSI
            raw_events: list[tuple[str, str]] = []
            raw_tty_out = _SharedStream("stdout", raw_events, tty=True)
            raw_tty_err = _SharedStream("stderr", raw_events, tty=True)
            with patch.dict(os.environ, {"TERM": "xterm-256color"}, clear=True), patch(
                "builder_brief.cli.run_auto", side_effect=_fake_run_auto_ok
            ):
                with contextlib.redirect_stdout(raw_tty_out), contextlib.redirect_stderr(raw_tty_err):
                    rc_raw = cli.main(["morning", "--raw", "--user-dir", str(u_dir)])
            self.assertEqual(rc_raw, 0)
            self.assertNotIn("\033[", raw_tty_out.getvalue())
            self.assertIn("# Morning Brief", raw_tty_out.getvalue())

            piped_events: list[tuple[str, str]] = []
            piped_out = _SharedStream("stdout", piped_events, tty=False)
            piped_err = _SharedStream("stderr", piped_events, tty=True)
            with patch.dict(os.environ, {"TERM": "xterm-256color"}, clear=True), patch(
                "builder_brief.cli.run_auto", side_effect=_fake_run_auto_ok
            ):
                with contextlib.redirect_stdout(piped_out), contextlib.redirect_stderr(piped_err):
                    rc_piped = cli.main(["morning", "--user-dir", str(u_dir)])
            self.assertEqual(rc_piped, 0)
            self.assertNotIn("\033[", piped_out.getvalue())
            self.assertIn("# Morning Brief", piped_out.getvalue())

            # 2. Failure path: progress exit (\033[?25h) precedes replayed stderr [ERROR] text
            events_err: list[tuple[str, str]] = []
            fail_out = _SharedStream("stdout", events_err, tty=True)
            fail_err = _SharedStream("stderr", events_err, tty=True)

            def _fake_run_auto_fail(*args, **kwargs) -> int:
                print("[ERROR] upstream failed", file=sys.stderr)
                return 1

            with patch.dict(os.environ, {"TERM": "xterm-256color"}, clear=True), patch(
                "builder_brief.cli.run_auto", side_effect=_fake_run_auto_fail
            ):
                with contextlib.redirect_stdout(fail_out), contextlib.redirect_stderr(fail_err):
                    rc_fail = cli.main(["deep", "https://youtu.be/ZEheHVY89Iw", "--user-dir", str(u_dir)])

            self.assertEqual(rc_fail, 1)
            self.assertEqual(fail_out.getvalue(), "")
            err_text = fail_err.getvalue()
            self.assertIn("\033[?25h", err_text)
            self.assertIn("[ERROR] upstream failed", err_text)
            self.assertLess(err_text.index("\033[?25h"), err_text.index("[ERROR] upstream failed"))

    def test_doctor_online_youtube_failure_classification_and_remediation(self) -> None:
        from builder_brief import cli

        cat_net, rem_net = cli._classify_youtube_probe_error(
            "ReadTimeoutError: HTTPSConnectionPool(host='www.youtube.com'): Read timed out",
            has_proxy=False,
        )
        self.assertEqual(cat_net, "proxy_or_network")
        self.assertIn("HTTPS_PROXY", rem_net)
        self.assertIn("TUN", rem_net)

        cat_rst, rem_rst = cli._classify_youtube_probe_error(
            "ConnectionResetError: [Errno 54] Connection reset by peer",
            has_proxy=False,
        )
        self.assertEqual(cat_rst, "proxy_or_network")
        self.assertIn("HTTPS_PROXY", rem_rst)

        for err_msg in (
            "IpBlocked: YouTube is blocking requests from your IP",
            "RequestBlocked: YouTube throttled requests",
            "free source HTTP 429 Too Many Requests",
            "upstream failed with status=429",
            "429",
        ):
            cat_blk, rem_blk = cli._classify_youtube_probe_error(err_msg, has_proxy=False)
            self.assertEqual(cat_blk, "vps_ip_blocked", msg=err_msg)
            self.assertIn("YOUTUBE_TRANSCRIPT_API_KEY", rem_blk, msg=err_msg)

        cat_port, _ = cli._classify_youtube_probe_error(
            "ConnectionError: failed connecting to 127.0.0.1:429",
            has_proxy=True,
        )
        self.assertEqual(cat_port, "proxy_or_network")

        # doctor runs live connectivity + free YouTube probe BY DEFAULT when CI/BUILDER_BRIEF_OFFLINE unset
        with tempfile.TemporaryDirectory() as tmp:
            u_dir = _seed_user_dir(Path(tmp))
            ok_resp = MagicMock(status_code=200)
            sess = MagicMock()
            sess.get.return_value = ok_resp

            out_json = io.StringIO()
            with patch.dict(os.environ, {}, clear=True), patch(
                "builder_brief.cli.get_thread_session", return_value=sess
            ), patch(
                "builder_brief.cli._probe_youtube_free",
                side_effect=RuntimeError(
                    "IpBlocked: YouTube is blocking requests from your IP. "
                    "please create an issue at https://github.com/jdepoix/youtube-transcript-api/issues"
                ),
            ) as mock_probe:
                with contextlib.redirect_stdout(out_json):
                    rc = cli.main(["doctor", "--json", "--user-dir", str(u_dir)])

            self.assertEqual(rc, 1)
            self.assertEqual(mock_probe.call_count, 1)
            report = json.loads(out_json.getvalue())
            yt_cap = [c for c in report["connectivity"] if c["label"] == "youtube_captions"][0]
            self.assertFalse(yt_cap["ok"])
            self.assertEqual(yt_cap["category"], "vps_ip_blocked")
            self.assertNotIn("jdepoix/youtube-transcript-api/issues", yt_cap["detail"])
            self.assertIn("YOUTUBE_TRANSCRIPT_API_KEY", yt_cap["remediation"])
            self.assertIn("youtube-transcript.io", yt_cap["remediation"])
            self.assertIn("brief config", yt_cap["remediation"])

            # When YOUTUBE_TRANSCRIPT_API_KEY IS configured, free IP throttle does NOT fail doctor overall_ok
            (u_dir / ".env").write_text("YOUTUBE_TRANSCRIPT_API_KEY=yt_fallback_configured_123\n", encoding="utf-8")
            out_fb = io.StringIO()
            with patch.dict(os.environ, {}, clear=True), patch(
                "builder_brief.cli.get_thread_session", return_value=sess
            ), patch(
                "builder_brief.cli._probe_youtube_free",
                side_effect=RuntimeError("IpBlocked: YouTube is blocking requests from your IP"),
            ):
                with contextlib.redirect_stdout(out_fb):
                    rc_fb = cli.main(["doctor", "--json", "--user-dir", str(u_dir)])
            self.assertEqual(rc_fb, 0, msg=out_fb.getvalue())
            report_fb = json.loads(out_fb.getvalue())
            yt_cap_fb = [c for c in report_fb["connectivity"] if c["label"] == "youtube_captions"][0]
            self.assertTrue(yt_cap_fb["ok"])
            self.assertEqual(yt_cap_fb["category"], "vps_ip_blocked_with_fallback")
            self.assertIn("YOUTUBE_TRANSCRIPT_API_KEY", yt_cap_fb["detail"])
            (u_dir / ".env").unlink()

            # Also verify proxy_or_network classification end-to-end through default-live doctor --json
            out_net = io.StringIO()
            with patch.dict(os.environ, {}, clear=True), patch(
                "builder_brief.cli.get_thread_session", return_value=sess
            ), patch(
                "builder_brief.cli._probe_youtube_free",
                side_effect=RuntimeError("ReadTimeoutError: Read timed out"),
            ):
                with contextlib.redirect_stdout(out_net):
                    rc_net = cli.main(["doctor", "--json", "--user-dir", str(u_dir)])

            self.assertEqual(rc_net, 1)
            report_net = json.loads(out_net.getvalue())
            yt_cap_net = [c for c in report_net["connectivity"] if c["label"] == "youtube_captions"][0]
            self.assertFalse(yt_cap_net["ok"])
            self.assertEqual(yt_cap_net["category"], "proxy_or_network")
            self.assertIn("HTTPS_PROXY", yt_cap_net["remediation"])
            self.assertIn("TUN", yt_cap_net["remediation"])

            # CI=true and BUILDER_BRIEF_OFFLINE=1 skip outbound probes cleanly
            for offline_env in ({"CI": "true"}, {"BUILDER_BRIEF_OFFLINE": "1"}):
                out_off = io.StringIO()
                with patch.dict(os.environ, offline_env, clear=True), patch(
                    "builder_brief.cli.get_thread_session"
                ) as mock_sess_off, patch("builder_brief.cli._probe_youtube_free") as mock_yt_off:
                    with contextlib.redirect_stdout(out_off):
                        rc_off = cli.main(["doctor", "--json", "--user-dir", str(u_dir)])
                self.assertEqual(rc_off, 0)
                mock_sess_off.assert_not_called()
                mock_yt_off.assert_not_called()
                self.assertEqual(json.loads(out_off.getvalue())["connectivity"], [])

    def test_maintainer_entrypoint_sync_roster_and_feed_build(self) -> None:
        from builder_brief import maintainer

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            u_dir = _seed_user_dir(tmp_path)
            members_json = tmp_path / "members.json"
            members_json.write_text(json.dumps([{"handle": "karpathy", "name": "Andrej"}]), encoding="utf-8")
            readme_dir = tmp_path / "readme_repo"
            readme_dir.mkdir(exist_ok=True)
            (readme_dir / "README.md").write_text(
                "<!-- ROSTER:X:START -->\nold\n<!-- ROSTER:X:END -->\n"
                "<!-- ROSTER:YT:START -->\nold\n<!-- ROSTER:YT:END -->\n",
                encoding="utf-8",
            )
            out_dir = tmp_path / "feeds_out"

            with contextlib.redirect_stdout(io.StringIO()):
                rc_sync = maintainer.main(
                    ["sync-roster", "--repo-root", str(readme_dir), "--members-json", str(members_json)]
                )
            self.assertEqual(rc_sync, 0)
            self.assertIn("https://x.com/karpathy", (readme_dir / "README.md").read_text(encoding="utf-8"))

            with patch("builder_brief.maintainer.build_central_feeds", return_value={"x_daily_count": 2}) as mock_build:
                with contextlib.redirect_stdout(io.StringIO()):
                    rc_feed = maintainer.main(
                        ["feed-build", "--out-dir", str(out_dir), "--allow-partial-x", "--user-dir", str(u_dir)]
                    )
            self.assertEqual(rc_feed, 0)
            self.assertEqual(mock_build.call_count, 1)
            self.assertTrue(mock_build.call_args.kwargs["allow_partial_x"])

    def test_deep_demo_target_resolution(self) -> None:
        from builder_brief import cli

        out_default = io.StringIO()
        with contextlib.redirect_stdout(out_default):
            rc_default = cli.main(["deep", "--demo", "--repo-root", str(REPO_ROOT)])
        self.assertEqual(rc_default, 0)
        self.assertIn("https://youtu.be/Ghu6Od2nCuA", out_default.getvalue())
        self.assertNotIn("langchain.com/blog", out_default.getvalue())

        out_yt = io.StringIO()
        with contextlib.redirect_stdout(out_yt):
            rc_yt = cli.main(["deep", "--demo", "yt", "--repo-root", str(REPO_ROOT)])
        self.assertEqual(rc_yt, 0)
        self.assertIn("https://youtu.be/Ghu6Od2nCuA", out_yt.getvalue())
        self.assertNotIn("langchain.com/blog", out_yt.getvalue())

        out_blog = io.StringIO()
        with contextlib.redirect_stdout(out_blog):
            rc_blog = cli.main(["deep", "--demo", "blog", "--repo-root", str(REPO_ROOT)])
        self.assertEqual(rc_blog, 0)
        self.assertIn("https://www.langchain.com/blog/machine-learning-eval-scores", out_blog.getvalue())

        err_bad = io.StringIO()
        with contextlib.redirect_stderr(err_bad):
            rc_bad = cli.main(["deep", "--demo", "invalid-target", "--repo-root", str(REPO_ROOT)])
        self.assertNotEqual(rc_bad, 0)
        self.assertIn("Unsupported demo target", err_bad.getvalue())

    def test_demo_follows_configured_language_and_headless_fails_fast_without_drafter(self) -> None:
        from builder_brief import cli

        class _TTYBuf(io.StringIO):
            def isatty(self) -> bool:
                return True

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            zh_dir = _seed_user_dir(tmp_path / "zh", cfg={"language": "zh", "timezone": "Asia/Shanghai"})
            ja_dir = _seed_user_dir(tmp_path / "ja", cfg={"language": "ja", "timezone": "Asia/Tokyo"})
            en_dir = _seed_user_dir(tmp_path / "en", cfg={"language": "en", "timezone": "UTC"})

            # 1. zh config selects Chinese bundled sample
            out_zh = io.StringIO()
            with contextlib.redirect_stdout(out_zh):
                rc_zh = cli.main(["morning", "--demo", "--user-dir", str(zh_dir), "--repo-root", str(REPO_ROOT)])
            self.assertEqual(rc_zh, 0)
            self.assertIn("30 秒速览", out_zh.getvalue())

            # 2. --lang en overrides zh config
            out_en_override = io.StringIO()
            with contextlib.redirect_stdout(out_en_override):
                rc_ov = cli.main(
                    ["morning", "--demo", "--lang", "en", "--user-dir", str(zh_dir), "--repo-root", str(REPO_ROOT)]
                )
            self.assertEqual(rc_ov, 0)
            self.assertIn("30-Second Scan", out_en_override.getvalue())

            # 3. ja config falls back to EN offline sample and emits TTY stderr notice
            out_ja = _TTYBuf()
            err_ja = _TTYBuf()
            with patch.dict(os.environ, {"TERM": "xterm-256color"}, clear=True):
                with contextlib.redirect_stdout(out_ja), contextlib.redirect_stderr(err_ja):
                    rc_ja = cli.main(["morning", "--demo", "--user-dir", str(ja_dir), "--repo-root", str(REPO_ROOT)])
            self.assertEqual(rc_ja, 0)
            self.assertIn("30-Second Scan", out_ja.getvalue())
            self.assertIn("configured language (ja)", err_ja.getvalue())

            # 4. Standalone `brief morning` with no AGENT_CMD/LLM_API_KEY/local agent auto-renders
            #    the read-only Live Cloud Signal Radar (with upfront notice + X Quick Radar + exit 0)
            #    without mutating dedup state.
            fake_payload = {
                "kind": "morning",
                "date": "2026-12-29",
                "included_weekly": True,
                "language": "zh",
                "source_errors": {},
                "x": {
                    "items": [
                        {
                            "author_handle": f"builder{i}",
                            "url": f"https://x.com/builder{i}/status/{3000 + i}",
                            "text": f"Builder signal #{i} on model evals and harnesses.",
                        }
                        for i in range(1, 11)
                    ],
                    "stats": {"fetched_at": "2026-12-29T04:53:00+00:00"},
                },
                "gh_hn": {
                    "github": {
                        "fresh_repos": [
                            {
                                "repo": "owner/demo-repo",
                                "url": "https://github.com/owner/demo-repo",
                                "language": "Python",
                                "total_stars": "1,234",
                                "period_stars": "120 stars today",
                                "description": "Fast evaluation harness.",
                            }
                        ],
                        "recurring_repos": [],
                    },
                    "hacker_news": {
                        "items": [
                            {
                                "title": "Rust Compiler Speedups",
                                "url": "https://example.org/rust",
                                "hn_url": "https://news.ycombinator.com/item?id=99999",
                                "points": 412,
                                "num_comments": 88,
                                "article_excerpt": "Compiler benchmark details.",
                            }
                        ]
                    },
                },
                "podcast": {"episodes": []},
                "blog": {"items": []},
            }
            out_radar = _TTYBuf()
            err_radar = io.StringIO()
            with patch.dict(os.environ, {"TERM": "xterm-256color"}, clear=True), patch(
                "builder_brief.cli.prepare_morning_payload",
                return_value=fake_payload,
            ) as mock_prep:
                with contextlib.redirect_stdout(out_radar), contextlib.redirect_stderr(err_radar):
                    rc_nd = cli.main(["morning", "--user-dir", str(zh_dir)])
            self.assertEqual(rc_nd, 0)
            mock_prep.assert_called_once()
            radar_plain = out_radar.getvalue()
            self.assertIn("云端实时信号雷达", radar_plain)
            self.assertIn("AGENT_CMD", radar_plain)
            self.assertIn("brief morning --demo", radar_plain)
            self.assertIn("短讯雷达", radar_plain)
            self.assertIn("@builder8", radar_plain)
            self.assertNotIn("412 points", radar_plain)
            self.assertFalse((zh_dir / "state" / "morning_state.json").exists())

            # 5. Standalone `brief deep` with no drafter still fails fast without touching network
            err_deep = io.StringIO()
            with patch.dict(os.environ, {"TERM": "xterm-256color"}, clear=True), patch(
                "builder_brief.drafter.prepare_yt_payload"
            ) as mock_yt_prep:
                with contextlib.redirect_stderr(err_deep):
                    rc_deep = cli.main(["deep", "https://youtu.be/dQw4w9WgXcQ", "--user-dir", str(en_dir)])
            self.assertEqual(rc_deep, 1)
            mock_yt_prep.assert_not_called()
            self.assertIn("AGENT_CMD", err_deep.getvalue())
            self.assertIn("LLM_API_KEY", err_deep.getvalue())
            self.assertIn("brief deep <url> --prepare", err_deep.getvalue())
            self.assertIn("brief deep --demo", err_deep.getvalue())

    def test_auto_detects_local_agent_cli_and_respects_precedence_and_opt_out(self) -> None:
        from builder_brief.drafter import detect_local_agent_cmd, resolve_effective_drafter

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bin_dir = tmp_path / "bin"
            bin_dir.mkdir()
            u_dir = _seed_user_dir(tmp_path / "u")
            fake_claude = bin_dir / ("claude.cmd" if os.name == "nt" else "claude")
            if os.name == "nt":
                fake_claude.write_text('@echo {"loggedIn": true}\r\n', encoding="utf-8")
            else:
                fake_claude.write_text('#!/bin/sh\necho \'{"loggedIn": true}\'\n', encoding="utf-8")
                fake_claude.chmod(0o755)

            # Empty PATH => no auto-detection
            self.assertIsNone(detect_local_agent_cmd({"PATH": ""}))

            # Installed local CLI on PATH => auto-detected
            env_with_bin = {"PATH": str(bin_dir), "HOME": str(tmp_path)}
            if os.name == "nt":
                env_with_bin["PATHEXT"] = ".CMD;.EXE;.BAT"
            self.assertEqual(detect_local_agent_cmd(env_with_bin), ("claude", "claude -p"))
            self.assertEqual(resolve_effective_drafter(u_dir, env=env_with_bin), ("auto_agent_cmd", "claude -p"))

            # Opt-out flag disables auto-detection
            self.assertIsNone(
                resolve_effective_drafter(u_dir, env={**env_with_bin, "BUILDER_BRIEF_NO_AUTO_AGENT": "1"})
            )

            # Explicit AGENT_CMD and LLM_API_KEY take precedence over auto-detected CLI
            self.assertEqual(
                resolve_effective_drafter(u_dir, env={**env_with_bin, "AGENT_CMD": "my-agent --run"}),
                ("agent_cmd", "my-agent --run"),
            )
            self.assertEqual(
                resolve_effective_drafter(u_dir, env={**env_with_bin, "LLM_API_KEY": "sk-test-123"}),
                ("llm_api_key", "auto"),
            )

    def test_draft_via_agent_cmd_supports_agy_stream_json_ndjson(self) -> None:
        from builder_brief import drafter

        cmd = (
            "agy --input-format stream-json --output-format stream-json "
            "--disable-slash-commands --model gemini-4-neon-high --effort high"
        )
        ok_stdout = (
            '{"event":"init","session":"abc"}\n'
            '{"event":"result","result":{"status":"SUCCESS","response":"# Draft\\n"}}\n'
        )
        fake_ok = subprocess.CompletedProcess(cmd.split(), 0, stdout=ok_stdout, stderr="")
        with patch("builder_brief.drafter.subprocess.run", return_value=fake_ok) as run_mock:
            out = drafter._draft_via_agent_cmd(cmd, "Summarize these builder signals.")

        self.assertEqual(out, "# Draft")
        sent_stdin = run_mock.call_args.kwargs.get("input") or ""
        parsed_in = json.loads(sent_stdin.strip())
        self.assertEqual(
            parsed_in,
            {"event": "user", "message": {"content": "Summarize these builder signals."}},
        )

        # Non-SUCCESS stream-json result raises redacted RuntimeError
        secret_tok = "sk-" + "agy_stream_err_secret_987654"
        err_stdout = json.dumps(
            {
                "event": "result",
                "result": {"status": "ERROR", "error": f"Auth failed with Bearer {secret_tok}"},
            }
        )
        fake_err = subprocess.CompletedProcess(cmd.split(), 0, stdout=err_stdout + "\n", stderr="")
        with patch("builder_brief.drafter.subprocess.run", return_value=fake_err):
            with self.assertRaises(RuntimeError) as ctx:
                drafter._draft_via_agent_cmd(cmd, "Prompt", env={"LLM_API_KEY": secret_tok})
        self.assertNotIn(secret_tok, str(ctx.exception))
        self.assertIn("ERROR", str(ctx.exception))

    def test_draft_via_rest_reasoning_effort_and_400_retry_fallback(self) -> None:
        from builder_brief import drafter

        oai_key = "sk-" + "effort_oai_secret_1234567890"
        gem_key = "AIza" + "EffortGeminiSecret123456789012345678"
        ant_key = "sk-ant-" + "effort_ant_secret_1234567890"

        # 1. OpenAI: sends reasoning_effort=high, strips & retries once on HTTP 400
        oai_bodies: list[dict] = []

        def _oai_post(url: str, *, headers=None, json=None, timeout=None, **kwargs):
            oai_bodies.append(dict(json or {}))
            resp = MagicMock()
            if len(oai_bodies) == 1:
                resp.status_code = 400
                resp.text = "Unknown parameter: reasoning_effort"
            else:
                resp.status_code = 200
                resp.json.return_value = {"choices": [{"message": {"content": "# OAI Ok"}}]}
            return resp

        with patch("requests.Session.post", side_effect=_oai_post):
            out_oai = drafter._draft_via_rest(
                {
                    "LLM_PROVIDER": "openai",
                    "LLM_API_KEY": oai_key,
                    "LLM_MODEL": "gpt-4.1",
                    "LLM_REASONING_EFFORT": "high",
                },
                "sys",
                "usr",
            )
        self.assertEqual(out_oai, "# OAI Ok")
        self.assertEqual(len(oai_bodies), 2)
        self.assertEqual(oai_bodies[0].get("reasoning_effort"), "high")
        self.assertNotIn("reasoning_effort", oai_bodies[1])

        # OpenAI second call failing never leaks LLM_API_KEY
        def _oai_always_fail(url: str, *, headers=None, json=None, timeout=None, **kwargs):
            resp = MagicMock()
            resp.status_code = 400
            resp.text = f"Unknown parameter: reasoning_effort for key {oai_key}"
            return resp

        with patch("requests.Session.post", side_effect=_oai_always_fail):
            with self.assertRaises(RuntimeError) as err_ctx:
                drafter._draft_via_rest(
                    {
                        "LLM_PROVIDER": "openai",
                        "LLM_API_KEY": oai_key,
                        "LLM_MODEL": "gpt-4.1",
                        "LLM_REASONING_EFFORT": "high",
                    },
                    "sys",
                    "usr",
                )
        self.assertNotIn(oai_key, str(err_ctx.exception))

        # 2. Gemini: xhigh -> generationConfig.thinkingConfig.thinkingLevel == "HIGH", retries on HTTP 400
        gem_bodies: list[dict] = []

        def _gem_post(url: str, *, headers=None, json=None, timeout=None, **kwargs):
            gem_bodies.append(json_mod.loads(json_mod.dumps(json or {})))
            resp = MagicMock()
            if len(gem_bodies) == 1:
                resp.status_code = 400
                resp.text = 'Invalid JSON payload received. Unknown name "thinkingConfig"'
            else:
                resp.status_code = 200
                resp.json.return_value = {"candidates": [{"content": {"parts": [{"text": "# Gem Ok"}]}}]}
            return resp

        json_mod = json
        with patch("requests.Session.post", side_effect=_gem_post):
            out_gem = drafter._draft_via_rest(
                {
                    "LLM_PROVIDER": "gemini",
                    "LLM_API_KEY": gem_key,
                    "LLM_MODEL": "gemini-2.5-pro",
                    "LLM_REASONING_EFFORT": "xhigh",
                },
                "sys",
                "usr",
            )
        self.assertEqual(out_gem, "# Gem Ok")
        self.assertEqual(len(gem_bodies), 2)
        self.assertEqual(gem_bodies[0]["generationConfig"]["thinkingConfig"]["thinkingLevel"], "HIGH")
        self.assertNotIn("thinkingConfig", gem_bodies[1].get("generationConfig", {}))

        # 3. Anthropic: xhigh -> output_config == {"effort": "max"}, retries on HTTP 400
        ant_bodies: list[dict] = []

        def _ant_post(url: str, *, headers=None, json=None, timeout=None, **kwargs):
            ant_bodies.append(json_mod.loads(json_mod.dumps(json or {})))
            resp = MagicMock()
            if len(ant_bodies) == 1:
                resp.status_code = 400
                resp.text = "Extra inputs are not permitted: output_config"
            else:
                resp.status_code = 200
                resp.json.return_value = {"content": [{"type": "text", "text": "# Ant Ok"}]}
            return resp

        with patch("requests.Session.post", side_effect=_ant_post):
            out_ant = drafter._draft_via_rest(
                {
                    "LLM_PROVIDER": "anthropic",
                    "LLM_API_KEY": ant_key,
                    "LLM_MODEL": "claude-sonnet-4-20250514",
                    "LLM_REASONING_EFFORT": "xhigh",
                },
                "sys",
                "usr",
            )
        self.assertEqual(out_ant, "# Ant Ok")
        self.assertEqual(len(ant_bodies), 2)
        self.assertEqual(ant_bodies[0].get("output_config"), {"effort": "max"})
        self.assertNotIn("output_config", ant_bodies[1])

    def test_auto_detect_skips_expired_cli_and_supports_auto_env_key_fallback(self) -> None:
        from builder_brief import ai_discovery, drafter

        agy_cmd = "agy --input-format stream-json --output-format stream-json --disable-slash-commands"
        fake_engines_cli = [
            ai_discovery.DetectedEngine(
                kind="cli",
                id="agy",
                vendor="Google",
                label="Google Antigravity (agy)",
                status="ready",
                detail="Signed in",
                command=agy_cmd,
                env_var="",
                rest_provider="",
                base_url="",
                supports_effort=True,
                effort_levels=("low", "medium", "high", "xhigh"),
            ),
            ai_discovery.DetectedEngine(
                kind="cli",
                id="claude",
                vendor="Anthropic",
                label="Claude Code (claude)",
                status="expired",
                detail="OAuth expired",
                command="claude -p",
                env_var="",
                rest_provider="",
                base_url="",
                supports_effort=True,
                effort_levels=("low", "medium", "high", "max"),
            ),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            u_dir = _seed_user_dir(Path(tmp))
            with patch("builder_brief.drafter.discover_local_engines", return_value=fake_engines_cli):
                self.assertEqual(
                    drafter.resolve_effective_drafter(u_dir, env={"PATH": "/usr/bin"}),
                    ("auto_agent_cmd", agy_cmd),
                )

            ds_key = "sk-" + "auto_deepseek_fallback_123456"
            fake_engines_env = [
                ai_discovery.DetectedEngine(
                    kind="cli",
                    id="claude",
                    vendor="Anthropic",
                    label="Claude Code (claude)",
                    status="expired",
                    detail="OAuth expired",
                    command="claude -p",
                    env_var="",
                    rest_provider="",
                    base_url="",
                    supports_effort=True,
                    effort_levels=("low", "medium", "high", "max"),
                ),
                ai_discovery.DetectedEngine(
                    kind="env_key",
                    id="deepseek",
                    vendor="DeepSeek",
                    label="DeepSeek (DEEPSEEK_API_KEY)",
                    status="ready",
                    detail="Detected from DEEPSEEK_API_KEY",
                    command="",
                    env_var="DEEPSEEK_API_KEY",
                    rest_provider="openai",
                    base_url="https://api.deepseek.com/v1",
                    supports_effort=True,
                    effort_levels=("low", "medium", "high"),
                ),
            ]
            captured: list[dict] = []

            def _ds_post(url: str, *, headers=None, json=None, timeout=None, **kwargs):
                captured.append({"url": url, "headers": dict(headers or {}), "json": dict(json or {})})
                resp = MagicMock()
                resp.status_code = 200
                resp.json.return_value = {"choices": [{"message": {"content": "# DeepSeek Auto Draft"}}]}
                return resp

            with patch("builder_brief.drafter.discover_local_engines", return_value=fake_engines_env):
                self.assertEqual(
                    drafter.resolve_effective_drafter(u_dir, env={"DEEPSEEK_API_KEY": ds_key}),
                    ("auto_env_key", "deepseek"),
                )
                with patch("requests.Session.post", side_effect=_ds_post):
                    draft_out = drafter.draft_from_payload(
                        "x",
                        _make_sample_payload("x"),
                        env={"DEEPSEEK_API_KEY": ds_key, "PATH": ""},
                    )
            self.assertEqual(draft_out, "# DeepSeek Auto Draft")
            self.assertEqual(len(captured), 1)
            self.assertEqual(captured[0]["url"], "https://api.deepseek.com/v1/chat/completions")
            self.assertEqual(captured[0]["headers"].get("Authorization"), f"Bearer {ds_key}")
            self.assertEqual(captured[0]["json"].get("model"), "deepseek-chat")

    def test_secret_redaction_covers_all_8_vendor_env_keys(self) -> None:
        from builder_brief import drafter, io_utils

        vendor_keys = (
            "GEMINI_API_KEY",
            "GOOGLE_API_KEY",
            "ANTHROPIC_API_KEY",
            "OPENAI_API_KEY",
            "XAI_API_KEY",
            "KIMI_API_KEY",
            "MOONSHOT_API_KEY",
            "ZAI_API_KEY",
            "ZHIPU_API_KEY",
            "DEEPSEEK_API_KEY",
            "MINIMAX_API_KEY",
        )
        fake_env = {k: f"val_{k.lower()}_998877" for k in vendor_keys}
        collected = drafter._collect_env_secrets(fake_env)
        for k, v in fake_env.items():
            self.assertIn(v, collected, msg=f"{k} missing from _collect_env_secrets")
            msg = f"Failed call with {k}={v}"
            self.assertNotIn(v, io_utils.redact_secrets(msg), msg=f"{k} not redacted by redact_secrets")
            self.assertNotIn(v, io_utils.redact_secret_values(msg, *collected))

    def test_slimmed_cli_rejects_removed_subcommands_dispatches_config_wizard_and_falls_back_on_auto_cli_error(
        self,
    ) -> None:
        from builder_brief import cli

        parser = cli.build_parser()
        for removed_argv in (
            ["doctor", "--online"],
            ["doctor", "--offline"],
            ["config", "setup"],
            ["source", "mute", "@a16z"],
            ["source", "resolve", "@a16z"],
            ["source", "poll"],
        ):
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as ctx:
                    parser.parse_args(removed_argv)
                self.assertEqual(ctx.exception.code, 2, msg=f"Removed argv {removed_argv!r} should exit 2")

        # Hidden Agent Skill & secondary flags remain parsed cleanly while omitted from human --help
        sub_choices = parser._subparsers._group_actions[0].choices
        help_morning = sub_choices["morning"].format_help()
        for hidden_mo in ("--prepare", "--record", "--user-dir", "--window", "--days", "--since", "--lang", "--raw"):
            self.assertNotIn(hidden_mo, help_morning)
        for visible_mo in ("--include-weekly", "--live", "--demo", "--out"):
            self.assertIn(visible_mo, help_morning)

        help_deep = sub_choices["deep"].format_help()
        for hidden_dp in ("--verify", "--prefer-free", "--lang", "--raw"):
            self.assertNotIn(hidden_dp, help_deep)
        for visible_dp in ("--demo", "--out"):
            self.assertIn(visible_dp, help_deep)

        help_update = sub_choices["update"].format_help()
        self.assertIn("--check", help_update)
        self.assertIn("--json", help_update)
        self.assertNotIn("--user-dir", help_update)
        self.assertNotIn("--repo-root", help_update)

        for hidden_argv in (
            ["morning", "x", "--window", "weekly", "--raw"],
            ["morning", "blog", "--days", "7"],
            ["morning", "gh-hn", "--since", "weekly"],
            ["morning", "--demo", "--lang", "en"],
            ["deep", "--demo", "--lang", "zh", "--raw"],
        ):
            self.assertIsNotNone(parser.parse_args(hidden_argv))

        with tempfile.TemporaryDirectory() as tmp:
            u_dir = _seed_user_dir(Path(tmp), cfg={"language": "en", "timezone": "UTC"})

            # `brief config` with no subcommand dispatches to run_config_wizard
            with patch("builder_brief.cli.run_config_wizard", return_value=0) as wizard_mock:
                rc_cfg = cli.main(["config", "--user-dir", str(u_dir)])
            self.assertEqual(rc_cfg, 0)
            wizard_mock.assert_called_once_with(u_dir)

            # Review Focus #1 end-to-end: auto-detected CLI runtime failure falls back cleanly to 0-key cloud radar
            radar_payload = {
                "kind": "morning",
                "date": "2026-12-29",
                "included_weekly": False,
                "language": "en",
                "source_errors": {},
                "x": {"items": [], "stats": {}},
                "gh_hn": {"github": {"fresh_repos": [], "recurring_repos": []}, "hacker_news": {"items": []}},
                "podcast": {"episodes": []},
                "blog": {"items": []},
            }
            out_fb = io.StringIO()
            err_fb = io.StringIO()
            with patch.dict(os.environ, {}, clear=True), patch(
                "builder_brief.cli.resolve_effective_drafter",
                return_value=("auto_agent_cmd", "claude -p"),
            ), patch(
                "builder_brief.drafter.prepare_morning_payload",
                return_value=radar_payload,
            ), patch(
                "builder_brief.drafter.draft_from_payload",
                side_effect=RuntimeError("AGENT_CMD exited with code 1: OAuth expired"),
            ), patch(
                "builder_brief.cli.prepare_morning_payload",
                return_value=radar_payload,
            ):
                with contextlib.redirect_stdout(out_fb), contextlib.redirect_stderr(err_fb):
                    rc_fb = cli.main(["morning", "--user-dir", str(u_dir)])
            self.assertEqual(rc_fb, 0)
            self.assertIn("falling back to 0-key live cloud radar", err_fb.getvalue())
            self.assertIn("brief config", err_fb.getvalue())
            self.assertIn("Live Cloud Signal Radar", out_fb.getvalue())

            # Explicit AGENT_CMD failure must NOT silently fall back (exits 1)
            out_exp = io.StringIO()
            err_exp = io.StringIO()
            with patch.dict(os.environ, {"AGENT_CMD": "claude -p"}, clear=True), patch(
                "builder_brief.cli.resolve_effective_drafter",
                return_value=("agent_cmd", "claude -p"),
            ), patch(
                "builder_brief.drafter.prepare_morning_payload",
                return_value=radar_payload,
            ), patch(
                "builder_brief.drafter.draft_from_payload",
                side_effect=RuntimeError("AGENT_CMD exited with code 1: explicit boom"),
            ):
                with contextlib.redirect_stdout(out_exp), contextlib.redirect_stderr(err_exp):
                    rc_exp = cli.main(["morning", "--user-dir", str(u_dir)])
            self.assertEqual(rc_exp, 1)
            self.assertIn("explicit boom", err_exp.getvalue())

    def test_gemini_snake_case_400_and_422_retry_stream_json_split_and_delivery_error_not_masked(self) -> None:
        from builder_brief import cli, drafter

        # 1. Gemini 2.5 snake_case thinking_level 400 and OpenAI proxy HTTP 422 both trigger retry
        gem_calls: list[dict] = []

        def _gem_snake_post(url: str, *, headers=None, json=None, timeout=None, **kwargs):
            gem_calls.append(dict(json or {}))
            resp = MagicMock()
            if len(gem_calls) == 1:
                resp.status_code = 400
                resp.text = "Invalid argument: thinking_level is not supported by this model"
            else:
                resp.status_code = 200
                resp.json.return_value = {"candidates": [{"content": {"parts": [{"text": "# Snake Ok"}]}}]}
            return resp

        with patch("requests.Session.post", side_effect=_gem_snake_post):
            out_gem = drafter._draft_via_rest(
                {
                    "LLM_PROVIDER": "gemini",
                    "LLM_API_KEY": "AIza" + "SnakeRetryTestKey1234567890123456789",
                    "LLM_MODEL": "gemini-2.5-flash",
                    "LLM_REASONING_EFFORT": "high",
                },
                "sys",
                "usr",
            )
        self.assertEqual(out_gem, "# Snake Ok")
        self.assertEqual(len(gem_calls), 2)

        oai_422_calls: list[dict] = []

        def _oai_422_post(url: str, *, headers=None, json=None, timeout=None, **kwargs):
            oai_422_calls.append(dict(json or {}))
            resp = MagicMock()
            if len(oai_422_calls) == 1:
                resp.status_code = 422
                resp.text = "Unprocessable Entity: extra field reasoning_effort"
            else:
                resp.status_code = 200
                resp.json.return_value = {"choices": [{"message": {"content": "# 422 Ok"}}]}
            return resp

        with patch("requests.Session.post", side_effect=_oai_422_post):
            out_422 = drafter._draft_via_rest(
                {
                    "LLM_PROVIDER": "openai",
                    "LLM_API_KEY": "sk-" + "retry422_test_1234567890",
                    "LLM_MODEL": "custom-model",
                    "LLM_REASONING_EFFORT": "medium",
                },
                "sys",
                "usr",
            )
        self.assertEqual(out_422, "# 422 Ok")
        self.assertEqual(len(oai_422_calls), 2)

        # 2. `--output-format stream-json` without `--input-format stream-json` keeps plain stdin & handles string result
        cmd_out_only = "claude -p --output-format stream-json"
        fake_claude_res = subprocess.CompletedProcess(
            cmd_out_only.split(),
            0,
            stdout='{"type":"result","is_error":false,"result":"# Plain In Stream Out"}\n',
            stderr="",
        )
        with patch("builder_brief.drafter.subprocess.run", return_value=fake_claude_res) as run_mock:
            out_stream = drafter._draft_via_agent_cmd(cmd_out_only, "Plain text prompt")
        self.assertEqual(out_stream, "# Plain In Stream Out")
        self.assertEqual(run_mock.call_args.kwargs.get("input"), "Plain text prompt")

        fake_is_err = subprocess.CompletedProcess(
            cmd_out_only.split(),
            0,
            stdout='{"type":"result","is_error":true,"result":"Token expired"}\n',
            stderr="",
        )
        with patch("builder_brief.drafter.subprocess.run", return_value=fake_is_err):
            with self.assertRaises(RuntimeError):
                drafter._draft_via_agent_cmd(cmd_out_only, "Plain text prompt")

        # 3. delivery.command failure under auto_agent_cmd MUST NOT fall back to 0-key radar (must exit non-zero)
        with tempfile.TemporaryDirectory() as tmp:
            u_dir = _seed_user_dir(Path(tmp), cfg={"language": "en", "timezone": "UTC"})
            radar_payload = {
                "kind": "morning",
                "date": "2026-12-29",
                "included_weekly": False,
                "language": "en",
                "source_errors": {},
                "x": {"items": [], "stats": {}},
                "gh_hn": {"github": {"fresh_repos": [], "recurring_repos": []}, "hacker_news": {"items": []}},
                "podcast": {"episodes": []},
                "blog": {"items": []},
            }
            out_deliv = io.StringIO()
            err_deliv = io.StringIO()
            with patch.dict(os.environ, {}, clear=True), patch(
                "builder_brief.cli.resolve_effective_drafter",
                return_value=("auto_agent_cmd", "agy --input-format stream-json --output-format stream-json --disable-slash-commands"),
            ), patch(
                "builder_brief.drafter.prepare_morning_payload",
                return_value=radar_payload,
            ), patch(
                "builder_brief.drafter.draft_from_payload",
                return_value="# Morning Brief\n\nAll good.\n",
            ), patch(
                "builder_brief.drafter.dispatch_delivery_hook",
                return_value={"saved_path": None, "archives_pruned": 0, "hook_ran": True, "hook_returncode": 1},
            ):
                with contextlib.redirect_stdout(out_deliv), contextlib.redirect_stderr(err_deliv):
                    rc_deliv = cli.main(["morning", "--user-dir", str(u_dir)])
            self.assertNotEqual(rc_deliv, 0)
            self.assertIn("delivery.command exited with code 1", err_deliv.getvalue())
            self.assertNotIn("falling back to 0-key live cloud radar", err_deliv.getvalue())

    def test_rest_error_names_target_host_retries_remote_disconnected_and_doctor_checks_llm_endpoint(self) -> None:
        import requests as req_mod

        from builder_brief import ai_discovery, cli, drafter

        ds_key = "sk-" + "deepseek_host_retry_123456789"
        calls: list[dict] = []

        def _flaky_post(url: str, *, headers=None, json=None, timeout=None, **kwargs):
            calls.append({"url": url, "headers": dict(headers or {})})
            if len(calls) == 1:
                raise req_mod.exceptions.ConnectionError(
                    "('Connection aborted.', RemoteDisconnected('Remote end closed connection without response'))"
                )
            resp = MagicMock(status_code=200)
            resp.json.return_value = {"choices": [{"message": {"content": "# Recovered Draft"}}]}
            return resp

        with patch("requests.Session.post", side_effect=_flaky_post):
            recovered = drafter._draft_via_rest(
                {
                    "LLM_PROVIDER": "openai",
                    "LLM_BASE_URL": "https://api.deepseek.com/v1",
                    "LLM_API_KEY": ds_key,
                    "LLM_MODEL": "deepseek-v4-pro",
                },
                "sys",
                "usr",
            )
        self.assertEqual(recovered, "# Recovered Draft")
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1]["headers"].get("Connection"), "close")

        # Persistent failure includes exact target host (api.deepseek.com) and never leaks key
        def _always_drop(url: str, *, headers=None, json=None, timeout=None, **kwargs):
            raise req_mod.exceptions.ConnectionError(f"RemoteDisconnected while using {ds_key}")

        with patch("requests.Session.post", side_effect=_always_drop):
            with self.assertRaises(RuntimeError) as drop_ctx:
                drafter._draft_via_rest(
                    {
                        "LLM_PROVIDER": "openai",
                        "LLM_BASE_URL": "https://api.deepseek.com/v1",
                        "LLM_API_KEY": ds_key,
                        "LLM_MODEL": "deepseek-v4-pro",
                    },
                    "sys",
                    "usr",
                )
        err_msg = str(drop_ctx.exception)
        self.assertIn("api.deepseek.com", err_msg)
        self.assertIn("brief doctor", err_msg)
        self.assertNotIn(ds_key, err_msg)

        # Live `brief doctor` probes configured LLM_API_KEY + LLM_BASE_URL and flags HTTP 401
        with tempfile.TemporaryDirectory() as tmp:
            u_dir = _seed_user_dir(Path(tmp))
            (u_dir / ".env").write_text(
                f"LLM_PROVIDER=openai\nLLM_BASE_URL=https://api.deepseek.com/v1\nLLM_API_KEY={ds_key}\nLLM_MODEL=deepseek-reasoner\n",
                encoding="utf-8",
            )
            ok_resp = MagicMock(status_code=200)
            sess = MagicMock()
            sess.get.return_value = ok_resp

            out_401 = io.StringIO()
            with patch.dict(os.environ, {}, clear=True), patch(
                "builder_brief.cli.get_thread_session", return_value=sess
            ), patch("builder_brief.cli._probe_youtube_free", return_value="en"), patch(
                "builder_brief.cli.probe_rest_models",
                return_value=ai_discovery.ModelProbeResult(
                    ok=False,
                    models=(),
                    resolved_base_url="https://api.deepseek.com/v1",
                    status_code=401,
                    auth_error=True,
                    error="HTTP 401: Authentication Fails",
                ),
            ):
                with contextlib.redirect_stdout(out_401):
                    rc_401 = cli.main(["doctor", "--json", "--user-dir", str(u_dir)])

            self.assertEqual(rc_401, 1)
            rep_401 = json.loads(out_401.getvalue())
            llm_checks = [c for c in rep_401["connectivity"] if c["label"] == "llm_endpoint"]
            self.assertEqual(len(llm_checks), 1)
            self.assertFalse(llm_checks[0]["ok"])
            self.assertIn("api.deepseek.com", llm_checks[0]["detail"])
            self.assertIn("brief config", llm_checks[0]["remediation"])
            self.assertNotIn(ds_key, out_401.getvalue())

            out_ok = io.StringIO()
            with patch.dict(os.environ, {}, clear=True), patch(
                "builder_brief.cli.get_thread_session", return_value=sess
            ), patch("builder_brief.cli._probe_youtube_free", return_value="en"), patch(
                "builder_brief.cli.probe_rest_models",
                return_value=ai_discovery.ModelProbeResult(
                    ok=True,
                    models=("deepseek-flash", "deepseek-v4-pro"),
                    resolved_base_url="https://api.deepseek.com/v1",
                    status_code=200,
                    auth_error=False,
                    error="",
                ),
            ):
                with contextlib.redirect_stdout(out_ok):
                    rc_ok = cli.main(["doctor", "--json", "--user-dir", str(u_dir)])
            self.assertEqual(rc_ok, 0)
            rep_ok = json.loads(out_ok.getvalue())
            llm_ok = [c for c in rep_ok["connectivity"] if c["label"] == "llm_endpoint"][0]
            self.assertTrue(llm_ok["ok"])
            self.assertIn("api.deepseek.com", llm_ok["detail"])

    def test_draft_via_rest_streams_sse_thinking_and_content_and_run_auto_emits_workflow_progress(self) -> None:
        from builder_brief import drafter

        # 1. OpenAI/DeepSeek SSE stream emits separate Thinking (reasoning_content) and Drafting (content) progress
        sse_lines = [
            ": keep-alive",
            'data: {"choices":[{"delta":{"reasoning_content":"Analyzing X debates..."}}]}',
            'data: {"choices":[{"delta":{"reasoning_content":" Checking GitHub newcomers..."}}]}',
            'data: {"choices":[{"delta":{"content":"# Morning Brief\\n\\n"}}]}',
            'data: {"choices":[{"delta":{"content":"Real streamed body."}}]}',
            "data: [DONE]",
        ]
        captured_oai: list[dict] = []

        def _sse_oai_post(url: str, *, headers=None, json=None, timeout=None, stream=False, **kwargs):
            captured_oai.append({"url": url, "json": dict(json or {}), "stream": stream})
            resp = MagicMock(status_code=200, headers={"Content-Type": "text/event-stream; charset=utf-8"})
            resp.iter_lines.return_value = iter(sse_lines)
            return resp

        events: list[tuple[int, str]] = []
        with patch("requests.Session.post", side_effect=_sse_oai_post):
            out_oai = drafter._draft_via_rest(
                {
                    "LLM_PROVIDER": "openai",
                    "LLM_BASE_URL": "https://api.deepseek.com/v1",
                    "LLM_API_KEY": "sk-" + "sse_stream_test_1234567890",
                    "LLM_MODEL": "deepseek-v4-pro",
                },
                "sys",
                "usr",
                on_progress=lambda pct, msg: events.append((pct, msg)),
            )

        self.assertEqual(out_oai, "# Morning Brief\n\nReal streamed body.")
        self.assertNotIn("Analyzing X debates", out_oai)
        self.assertTrue(captured_oai[0]["stream"])
        self.assertTrue(captured_oai[0]["json"].get("stream"))
        self.assertTrue(any("Thinking" in msg for _, msg in events), events)
        self.assertTrue(any("Drafting" in msg for _, msg in events), events)
        pcts = [p for p, _ in events]
        self.assertEqual(pcts, sorted(pcts))
        self.assertGreater(pcts[-1], pcts[0])

        # 2. Anthropic SSE + Gemini SSE + JSON non-stream fallback all work cleanly
        ant_lines = [
            'data: {"type":"content_block_delta","delta":{"type":"thinking_delta","thinking":"Thinking..."}}',
            'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"# Ant Stream"}}',
        ]
        gem_lines = [
            'data: {"candidates":[{"content":{"parts":[{"text":"Plan...","thought":true}]}}]}',
            'data: {"candidates":[{"content":{"parts":[{"text":"# Gem Stream"}]}}]}',
        ]

        def _multi_sse_post(url: str, *, headers=None, json=None, timeout=None, stream=False, **kwargs):
            resp = MagicMock(status_code=200)
            if url.endswith("/messages"):
                resp.headers = {"Content-Type": "text/event-stream"}
                resp.iter_lines.return_value = iter(ant_lines)
            elif ":streamGenerateContent" in url:
                self.assertNotIn("key=", url)
                self.assertIn("alt=sse", url)
                resp.headers = {"Content-Type": "text/event-stream"}
                resp.iter_lines.return_value = iter(gem_lines)
            else:
                # Non-SSE JSON response even when stream=True was requested
                resp.headers = {"Content-Type": "application/json"}
                resp.json.return_value = {"choices": [{"message": {"content": "# Plain JSON Fallback"}}]}
            return resp

        with patch("requests.Session.post", side_effect=_multi_sse_post):
            self.assertEqual(
                drafter._draft_via_rest(
                    {"LLM_PROVIDER": "anthropic", "LLM_API_KEY": "sk-ant-" + "sse_test_1234567890"},
                    "sys",
                    "usr",
                    on_progress=lambda _p, _m: None,
                ),
                "# Ant Stream",
            )
            self.assertEqual(
                drafter._draft_via_rest(
                    {"LLM_PROVIDER": "gemini", "LLM_API_KEY": "AIza" + "SseGeminiKey12345678901234567890"},
                    "sys",
                    "usr",
                    on_progress=lambda _p, _m: None,
                ),
                "# Gem Stream",
            )
            self.assertEqual(
                drafter._draft_via_rest(
                    {"LLM_PROVIDER": "openai", "LLM_API_KEY": "sk-" + "json_fallback_1234567890"},
                    "sys",
                    "usr",
                    on_progress=lambda _p, _m: None,
                ),
                "# Plain JSON Fallback",
            )

        # 3. run_auto emits monotonic workflow stages across prepare, draft, verify, and delivery
        with tempfile.TemporaryDirectory() as tmp:
            u_dir = _seed_user_dir(Path(tmp), cfg={"language": "zh", "timezone": "Asia/Shanghai"})
            stage_events: list[tuple[int, str]] = []
            sample_payload = {
                "kind": "morning",
                "date": "2026-12-30",
                "included_weekly": False,
                "language": "zh",
                "source_errors": {},
                "x": {"items": [], "stats": {}},
                "gh_hn": {"github": {"fresh_repos": [], "recurring_repos": []}, "hacker_news": {"items": []}},
                "podcast": None,
                "blog": None,
                "context_text": "ctx",
                "prompts": {"morning-brief": "# Prompt"},
            }

            def _fake_draft(kind, payload, **kw):
                cb = kw.get("on_progress")
                if callable(cb):
                    cb(42, "Thinking")
                    cb(75, "Drafting")
                return "# Morning Brief · 2026-12-30\n\n## Sources\n\nDate: 2026-12-30\n"

            with patch("builder_brief.drafter.prepare_morning_payload", return_value=sample_payload), patch(
                "builder_brief.drafter.draft_from_payload", side_effect=_fake_draft
            ), patch(
                "builder_brief.drafter.dispatch_delivery_hook",
                return_value={"saved_path": None, "archives_pruned": 0, "hook_ran": False, "hook_returncode": None},
            ), contextlib.redirect_stdout(io.StringIO()):
                rc = drafter.run_auto(
                    "morning",
                    user_dir=u_dir,
                    on_progress=lambda pct, msg: stage_events.append((pct, msg)),
                )
            self.assertEqual(rc, 0)
            stage_pcts = [p for p, _ in stage_events]
            self.assertTrue(any(p < 25 for p in stage_pcts), stage_events)
            self.assertTrue(any(25 <= p < 85 for p in stage_pcts), stage_events)
            self.assertTrue(any(85 <= p < 95 for p in stage_pcts), stage_events)
            self.assertTrue(any(p >= 95 for p in stage_pcts), stage_events)
            self.assertEqual(stage_pcts, sorted(stage_pcts))

    def test_doctor_runs_cli_and_connectivity_probes_concurrently_preserving_order(self) -> None:
        import time

        from builder_brief import ai_discovery, cli

        def _slow_get(url, **kwargs):
            time.sleep(0.15)
            return MagicMock(status_code=200)

        def _slow_yt():
            time.sleep(0.15)
            return "en"

        def _slow_llm(*args, **kwargs):
            time.sleep(0.15)
            return ai_discovery.ModelProbeResult(
                ok=True,
                models=("deepseek-v4-pro",),
                resolved_base_url="https://api.deepseek.com/v1",
                status_code=200,
                auth_error=False,
                error="",
            )

        def _slow_discover(*args, **kwargs):
            time.sleep(0.15)
            return []

        sess = MagicMock()
        sess.get.side_effect = _slow_get
        with tempfile.TemporaryDirectory() as tmp:
            u_dir = _seed_user_dir(Path(tmp))
            (u_dir / ".env").write_text(
                "LLM_PROVIDER=openai\nLLM_BASE_URL=https://api.deepseek.com/v1\nLLM_API_KEY="
                + ("sk-" + "parallel_doc_1234567890")
                + "\n",
                encoding="utf-8",
            )
            out_buf = io.StringIO()
            t0 = time.monotonic()
            with patch.dict(os.environ, {}, clear=True), patch(
                "builder_brief.cli.get_thread_session", return_value=sess
            ), patch("builder_brief.cli._probe_youtube_free", side_effect=_slow_yt), patch(
                "builder_brief.cli.probe_rest_models", side_effect=_slow_llm
            ), patch("builder_brief.cli.discover_local_engines", side_effect=_slow_discover):
                with contextlib.redirect_stdout(out_buf):
                    rc = cli.main(["doctor", "--json", "--user-dir", str(u_dir)])
            elapsed = time.monotonic() - t0

        self.assertEqual(rc, 0)
        # 7 probes x 0.15s = 1.05s serially; concurrent execution finishes well under 0.65s
        self.assertLess(elapsed, 0.65, f"Expected concurrent doctor execution, took {elapsed:.2f}s")
        rep = json.loads(out_buf.getvalue())
        self.assertEqual(
            [c["label"] for c in rep["connectivity"]],
            ["central_feed", "central_blogs", "central_gh_hn", "youtube", "youtube_captions", "llm_endpoint"],
        )

    def test_interactive_url_prompt_for_deep_and_source_strips_wrappers_and_guards_non_tty(self) -> None:
        from builder_brief import cli

        class _TTYIn(io.StringIO):
            def isatty(self) -> bool:
                return True

        with tempfile.TemporaryDirectory() as tmp:
            u_dir = _seed_user_dir(Path(tmp))

            # 1. Bare `brief deep` on TTY reads raw URL with ?si=..., accidental <...>, and bracketed paste escapes
            fake_in = _TTYIn("\x1b[200~<https://youtu.be/ZEheHVY89Iw?si=NkyP8yVxLgl1oBr1>\x1b[201~\n")
            out_buf = io.StringIO()
            err_buf = io.StringIO()
            with patch.object(sys, "stdin", fake_in), patch(
                "builder_brief.cli._run_auto_with_progress", return_value=0
            ) as mock_auto, contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                rc = cli.main(["deep", "--user-dir", str(u_dir)])
            self.assertEqual(rc, 0)
            self.assertEqual(out_buf.getvalue(), "")
            self.assertIn("Paste", err_buf.getvalue())
            mock_auto.assert_called_once()
            self.assertEqual(mock_auto.call_args.args[0], "yt")
            self.assertEqual(
                mock_auto.call_args.kwargs["url"],
                "https://youtu.be/ZEheHVY89Iw?si=NkyP8yVxLgl1oBr1",
            )

            # 2. Bare `brief deep` on TTY with empty Enter cancels cleanly (exit 0)
            out_cancel = io.StringIO()
            err_cancel = io.StringIO()
            with patch.object(sys, "stdin", _TTYIn("\n")), patch(
                "builder_brief.cli._run_auto_with_progress"
            ) as mock_cancel, contextlib.redirect_stdout(out_cancel), contextlib.redirect_stderr(err_cancel):
                rc_cancel = cli.main(["deep", "--user-dir", str(u_dir)])
            self.assertEqual(rc_cancel, 0)
            mock_cancel.assert_not_called()
            self.assertIn("Cancelled", err_cancel.getvalue())

            # 3. Bare `brief deep` on non-TTY stdin returns exit 2 with zsh quoting tip
            err_non_tty = io.StringIO()
            with patch.object(sys, "stdin", io.StringIO("")), contextlib.redirect_stderr(err_non_tty):
                rc_non_tty = cli.main(["deep", "--user-dir", str(u_dir)])
            self.assertEqual(rc_non_tty, 2)
            self.assertIn('brief deep "https://..."', err_non_tty.getvalue())

            # 4. Bare `brief source add` and `brief source delete` on TTY accept pasted blog URL without quotes
            blog_url = "https://example.org/rss.xml?lang=en&ref=home"
            out_add = io.StringIO()
            err_add = io.StringIO()
            with patch.object(sys, "stdin", _TTYIn(f'"{blog_url}"\n')), contextlib.redirect_stdout(
                out_add
            ), contextlib.redirect_stderr(err_add):
                rc_add = cli.main(["source", "add", "--user-dir", str(u_dir)])
            self.assertEqual(rc_add, 0)
            added = json.loads(out_add.getvalue())
            self.assertEqual(added["kind"], "blog")
            self.assertEqual(added["added"]["feed_url"], blog_url)
            self.assertIn("Paste", err_add.getvalue())

            out_del = io.StringIO()
            err_del = io.StringIO()
            with patch.object(sys, "stdin", _TTYIn(f"{blog_url}\n")), contextlib.redirect_stdout(
                out_del
            ), contextlib.redirect_stderr(err_del):
                rc_del = cli.main(["source", "delete", "--user-dir", str(u_dir)])
            self.assertEqual(rc_del, 0)
            deleted = json.loads(out_del.getvalue())
            self.assertEqual(deleted["deleted"]["kind"], "blog")

            # 5. Bare `brief source add` / `delete` on non-TTY stdin exit cleanly with code 2
            for action in ("add", "delete"):
                err_s = io.StringIO()
                with patch.object(sys, "stdin", io.StringIO("")), contextlib.redirect_stderr(err_s):
                    rc_s = cli.main(["source", action, "--user-dir", str(u_dir)])
                self.assertEqual(rc_s, 2)
                self.assertIn(f"brief source {action}", err_s.getvalue())

    def test_draft_via_rest_steps_down_unsupported_xhigh_to_high_before_stripping(self) -> None:
        from builder_brief import drafter

        # 1. OpenAI-compatible model rejecting xhigh value steps down to high and succeeds (preserving effort!)
        seen_oai: list[dict] = []

        def _oai_stepdown(url: str, *, headers=None, json=None, timeout=None, **kwargs):
            seen_oai.append(dict(json or {}))
            resp = MagicMock()
            if (json or {}).get("reasoning_effort") == "xhigh":
                resp.status_code = 400
                resp.text = "Invalid value: 'xhigh' is not supported for reasoning_effort on this model; use low, medium, or high."
            else:
                resp.status_code = 200
                resp.json.return_value = {"choices": [{"message": {"content": "# Stepped Down OK"}}]}
            return resp

        with patch("requests.Session.post", side_effect=_oai_stepdown):
            out = drafter._draft_via_rest(
                {
                    "LLM_PROVIDER": "openai",
                    "LLM_API_KEY": "sk-" + "stepdown_test_1234567890",
                    "LLM_MODEL": "o3",
                    "LLM_REASONING_EFFORT": "xhigh",
                },
                "sys",
                "usr",
            )
        self.assertEqual(out, "# Stepped Down OK")
        self.assertEqual([b.get("reasoning_effort") for b in seen_oai], ["xhigh", "high"])

        # 2. Gemini XHIGH rejected as unsupported value steps down to HIGH and succeeds
        seen_gem: list[dict] = []

        def _gem_stepdown(url: str, *, headers=None, json=None, timeout=None, **kwargs):
            seen_gem.append(json_mod.loads(json_mod.dumps(json or {})))
            resp = MagicMock()
            lvl = ((json or {}).get("generationConfig") or {}).get("thinkingConfig", {}).get("thinkingLevel")
            if lvl == "XHIGH":
                resp.status_code = 400
                resp.text = "Invalid value 'XHIGH' for thinkingLevel on this model"
            else:
                resp.status_code = 200
                resp.json.return_value = {"candidates": [{"content": {"parts": [{"text": "# Gem High OK"}]}}]}
            return resp

        json_mod = json
        with patch("requests.Session.post", side_effect=_gem_stepdown):
            out_g = drafter._draft_via_rest(
                {
                    "LLM_PROVIDER": "gemini",
                    "LLM_API_KEY": "AIza" + "StepDownGem12345678901234567890",
                    "LLM_MODEL": "gemini-3-pro",
                    "LLM_REASONING_EFFORT": "xhigh",
                },
                "sys",
                "usr",
            )
        self.assertEqual(out_g, "# Gem High OK")
        self.assertEqual(
            [b["generationConfig"]["thinkingConfig"]["thinkingLevel"] for b in seen_gem],
            ["XHIGH", "HIGH"],
        )

        # 3. Anthropic max -> xhigh -> high step-down on unsupported value; strips both output_config & thinking if all rejected
        seen_ant: list[dict] = []

        def _ant_stepdown(url: str, *, headers=None, json=None, timeout=None, **kwargs):
            seen_ant.append(json_mod.loads(json_mod.dumps(json or {})))
            resp = MagicMock()
            eff = ((json or {}).get("output_config") or {}).get("effort")
            if eff in ("max", "xhigh"):
                resp.status_code = 400
                resp.text = f"effort '{eff}' is not supported by this model"
            else:
                resp.status_code = 200
                resp.json.return_value = {"content": [{"type": "text", "text": "# Ant High OK"}]}
            return resp

        with patch("requests.Session.post", side_effect=_ant_stepdown):
            out_a = drafter._draft_via_rest(
                {
                    "LLM_PROVIDER": "anthropic",
                    "LLM_API_KEY": "sk-ant-" + "stepdown_test_1234567890",
                    "LLM_MODEL": "claude-sonnet-4-5",
                    "LLM_REASONING_EFFORT": "max",
                },
                "sys",
                "usr",
            )
        self.assertEqual(out_a, "# Ant High OK")
        self.assertEqual([b["output_config"]["effort"] for b in seen_ant], ["max", "xhigh", "high"])
        self.assertEqual(seen_ant[0].get("thinking"), {"type": "adaptive"})

    def test_podcast_week_metadata_only_context_and_deep_paid_fallback(self) -> None:
        from datetime import datetime, timezone
        from builder_brief import cli, drafter
        from builder_brief.config import default_config, load_starter_sources
        from builder_brief.youtube_transcript import TranscriptError

        # 1. Metadata-only podcast context does not emit misleading [Transcript Unavailable] error banner
        meta_payload = {
            "kind": "podcast-week",
            "mode": "central_feed",
            "days": 7,
            "date": "2027-01-02",
            "episodes": [
                {
                    "video_id": "abc123def45",
                    "title": "Scaling Agent Memory",
                    "channel_name": "Latent Space",
                    "url": "https://youtu.be/abc123def45",
                    "published_at": "2027-01-01T10:00:00Z",
                    "duration_seconds": 3600,
                    "description": "Deep discussion on memory hierarchies.",
                    "chapters": [{"timestamp": "00:00", "title": "Intro", "start_seconds": 0}],
                    "transcript_for_step1": "",
                    "transcript_unavailable": False,
                    "transcript_error": "",
                }
            ],
            "stats": {"mode": "central_feed", "days": 7, "metadata_only": True},
        }
        ctx_meta = drafter._format_podcast_episodes_context(meta_payload)
        self.assertIn("metadata_only=true", ctx_meta)
        self.assertIn("[Metadata Only", ctx_meta)
        self.assertNotIn("[Transcript Unavailable:", ctx_meta)

        # Non-metadata-only payload with missing transcript still preserves [Transcript Unavailable: ...]
        failed_payload = {
            **meta_payload,
            "stats": {"mode": "central_feed", "days": 7, "metadata_only": False},
            "episodes": [{**meta_payload["episodes"][0], "transcript_unavailable": True, "transcript_error": "IP blocked"}],
        }
        ctx_failed = drafter._format_podcast_episodes_context(failed_payload)
        self.assertIn("[Transcript Unavailable: IP blocked]", ctx_failed)

        # 2. CLI `brief morning podcast --prepare` never fetches transcripts or spends YOUTUBE_TRANSCRIPT_API_KEY
        #    while `brief deep <url> --prepare` tries free source first and falls back to YOUTUBE_TRANSCRIPT_API_KEY.
        starter = load_starter_sources()
        now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        pool_doc = {
            "generated_at": now_iso,
            "window_days": 14,
            "channels": starter["youtube_channels"],
            "videos": [
                {
                    "video_id": "abc123def45",
                    "channel_id": "UCxBcwypKK-W3GHd_RZ9FZrQ",
                    "channel_handle": "latentspacepod",
                    "channel_name": "Latent Space",
                    "title": "Scaling Agent Memory",
                    "url": "https://www.youtube.com/watch?v=abc123def45",
                    "published_at": now_iso,
                    "duration_seconds": 3600,
                    "description": "00:00 Intro\n20:00 Architecture",
                    "chapters": [
                        {"title": "Intro", "start_seconds": 0, "timestamp": "00:00"},
                        {"title": "Architecture", "start_seconds": 1200, "timestamp": "20:00"},
                    ],
                    "views": 80_000,
                    "likes": 4_000,
                    "comments": 200,
                    "samples": [],
                }
            ],
            "stats": {"channels_polled": 1},
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            u_dir = _seed_user_dir(root, cfg=default_config())
            (u_dir / ".env").write_text("YOUTUBE_TRANSCRIPT_API_KEY=paid_fallback_key_12345\n", encoding="utf-8")

            out_pod = io.StringIO()
            with patch.dict(os.environ, {}, clear=True), patch(
                "builder_brief.feed_client._http_get_json", return_value=pool_doc
            ), patch(
                "builder_brief.feed_client.attach_step1_transcripts",
                side_effect=AssertionError("morning podcast --prepare must not fetch transcripts"),
            ), patch(
                "builder_brief.youtube_transcript._fetch_from_paid_source",
                side_effect=AssertionError("morning podcast --prepare must not call paid transcript API"),
            ), contextlib.redirect_stdout(out_pod):
                rc_pod = cli.main(["morning", "podcast", "--prepare", "--user-dir", str(u_dir)])
            self.assertEqual(rc_pod, 0)
            pod_json = json.loads(out_pod.getvalue())
            self.assertTrue(pod_json["stats"]["metadata_only"])
            self.assertEqual(len(pod_json["episodes"]), 1)
            self.assertEqual(pod_json["episodes"][0]["transcript_for_step1"], "")

            # Step 2 `brief deep <url> --prepare`: free source tried first -> fails -> paid fallback succeeds
            call_order: list[str] = []

            def _fail_free(vid: str, *, duration_seconds: int):
                call_order.append("free")
                raise TranscriptError("YouTube IP throttled")

            def _ok_paid(vid: str, *, paid_api_key: str, duration_seconds: int, timeout: float = 20.0):
                call_order.append(f"paid:{paid_api_key}")
                return (
                    [
                        {"start": 0.0, "duration": 10.0, "text": "Welcome to the deep dive."},
                        {"start": 580.0, "duration": 20.0, "text": "Wrapping up the benchmark."},
                    ],
                    "en",
                    1.0,
                    {"title": "Scaling Agent Memory", "channel": "Latent Space", "duration_seconds": 600},
                )

            watch_meta = {
                "video_id": "abc123def45",
                "title": "Scaling Agent Memory",
                "channel": "Latent Space",
                "duration_seconds": 600,
                "description": "00:00 Intro\n05:00 Benchmarks",
                "view_count": 0,
                "like_count": None,
                "chapters": [
                    {"title": "Intro", "start_seconds": 0, "timestamp": "00:00"},
                    {"title": "Benchmarks", "start_seconds": 300, "timestamp": "05:00"},
                ],
                "throttled": False,
            }
            out_deep = io.StringIO()
            with patch.dict(os.environ, {}, clear=True), patch(
                "builder_brief.youtube_transcript.fetch_watch_metadata", return_value=watch_meta
            ), patch(
                "builder_brief.youtube_transcript._fetch_from_free_source", side_effect=_fail_free
            ), patch(
                "builder_brief.youtube_transcript._fetch_from_paid_source", side_effect=_ok_paid
            ), contextlib.redirect_stdout(out_deep):
                rc_deep = cli.main(["deep", "https://youtu.be/abc123def45", "--prepare", "--user-dir", str(u_dir)])
            self.assertEqual(rc_deep, 0)
            deep_json = json.loads(out_deep.getvalue())
            self.assertEqual(call_order, ["free", "paid:paid_fallback_key_12345"])
            self.assertEqual(deep_json["source"], "paid")
            self.assertIn("Welcome to the deep dive.", deep_json["transcript"])

    def test_deep_prefer_paid_headless_and_prepare_yt_reads_user_dotenv(self) -> None:
        from builder_brief import cli, drafter
        from builder_brief.config import default_config

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            u_dir = _seed_user_dir(root, cfg=default_config())
            (u_dir / ".env").write_text(
                "YOUTUBE_TRANSCRIPT_API_KEY=yt_dotenv_secret_456\nAGENT_CMD=echo ok\n",
                encoding="utf-8",
            )

            # 1. Programmatic prepare_yt_payload resolves YOUTUBE_TRANSCRIPT_API_KEY from user_dir/.env even when os.environ is empty
            seen_fetch_kwargs: list[dict] = []

            def _fake_fetch(url_or_id: str, **kwargs):
                seen_fetch_kwargs.append(dict(kwargs))
                return {
                    "video_id": "abc123def45",
                    "url": "https://youtu.be/abc123def45",
                    "title": "Test Video",
                    "channel": "Latent Space",
                    "duration_seconds": 600,
                    "description": "",
                    "chapters": [],
                    "transcript": "[00:00] Hello.",
                    "segments": [{"start": 0.0, "duration": 5.0, "text": "Hello."}],
                    "language": "en",
                    "source": "paid",
                    "coverage": 1.0,
                    "cached": False,
                }

            with patch.dict(os.environ, {}, clear=True), patch(
                "builder_brief.drafter.fetch_transcript", side_effect=_fake_fetch
            ):
                drafter.prepare_yt_payload("https://youtu.be/abc123def45", user_dir=u_dir)
            self.assertEqual(len(seen_fetch_kwargs), 1)
            self.assertEqual(seen_fetch_kwargs[0]["paid_api_key"], "yt_dotenv_secret_456")

            # 2. Headless `brief deep <url> --prefer-paid` forwards prefer_free=False all the way to prepare_yt_payload
            seen_prepare_kwargs: list[dict] = []

            def _fake_prepare_yt(url_or_id: str, **kwargs):
                seen_prepare_kwargs.append(dict(kwargs))
                return _make_sample_payload("yt")

            valid_deep_md = (
                "# [Deep Dive on Inference Engines](https://youtu.be/dQw4w9WgXcQ)\n\n"
                "## Guest & Context\n\nNotes.\n\n"
                "## Core Takeaways\n\n- Point.\n\n"
                "## Chapter Breakdown\n\n"
                "### [00:00](https://youtu.be/dQw4w9WgXcQ?t=0) Intro\n\nNotes.\n\n"
                "### [03:00](https://youtu.be/dQw4w9WgXcQ?t=180) Scheduler\n\nNotes.\n\n"
                "### [06:00](https://youtu.be/dQw4w9WgXcQ?t=360) Benchmarks\n\nNotes.\n"
            )
            out_buf = io.StringIO()
            err_buf = io.StringIO()
            with patch.dict(os.environ, {}, clear=True), patch(
                "builder_brief.drafter.prepare_yt_payload", side_effect=_fake_prepare_yt
            ), patch(
                "builder_brief.drafter.draft_from_payload", return_value=valid_deep_md
            ), contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                rc = cli.main(["deep", "https://youtu.be/dQw4w9WgXcQ", "--prefer-paid", "--user-dir", str(u_dir)])
            self.assertEqual(rc, 0, msg=err_buf.getvalue())
            self.assertEqual(len(seen_prepare_kwargs), 1)
            self.assertFalse(seen_prepare_kwargs[0]["prefer_free"])

    def test_morning_headless_forwards_window_days_and_since_overrides_to_run_auto(self) -> None:
        from builder_brief import cli
        from builder_brief.config import default_config

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            u_dir = _seed_user_dir(root, cfg=default_config())
            (u_dir / ".env").write_text("AGENT_CMD=echo ok\n", encoding="utf-8")

            calls: list[tuple[str, dict]] = []

            def _rec(name: str, payload_kind: str):
                def _fn(*args, **kwargs):
                    calls.append((name, dict(kwargs)))
                    return _make_sample_payload(payload_kind)
                return _fn

            out_buf = io.StringIO()
            err_buf = io.StringIO()
            with patch.dict(os.environ, {}, clear=True), patch(
                "builder_brief.drafter.prepare_x_payload", side_effect=_rec("x", "x")
            ), patch(
                "builder_brief.drafter.prepare_podcast_week_payload", side_effect=_rec("podcast", "podcast-week")
            ), patch(
                "builder_brief.drafter.prepare_blogs_payload", side_effect=_rec("blog", "blog")
            ), patch(
                "builder_brief.drafter.prepare_gh_hn_payload", side_effect=_rec("gh-hn", "gh-hn")
            ), patch(
                "builder_brief.drafter.draft_from_payload", return_value="# Valid Digest\n\nSummary.\n"
            ), patch(
                "builder_brief.drafter.verify_digest_markdown", return_value=(True, [])
            ), patch(
                "builder_brief.drafter.dispatch_delivery_hook", return_value={"delivered": True}
            ), patch(
                "builder_brief.drafter.record_x_digest", return_value={}
            ), patch(
                "builder_brief.drafter.record_blog_digest", return_value={}
            ), patch(
                "builder_brief.drafter.record_gh_hn_digest", return_value={}
            ), contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                self.assertEqual(cli.main(["morning", "x", "--window", "weekly", "--user-dir", str(u_dir)]), 0)
                self.assertEqual(cli.main(["morning", "podcast", "--days", "14", "--user-dir", str(u_dir)]), 0)
                self.assertEqual(cli.main(["morning", "blog", "--days", "3", "--user-dir", str(u_dir)]), 0)
                self.assertEqual(cli.main(["morning", "gh-hn", "--since", "weekly", "--user-dir", str(u_dir)]), 0)

            by_name = dict(calls)
            self.assertEqual(by_name["x"].get("window_override"), "weekly")
            self.assertEqual(by_name["podcast"].get("days_override"), 14)
            self.assertEqual(by_name["blog"].get("days_override"), 3)
            self.assertEqual(by_name["gh-hn"].get("since_override"), "weekly")

    def test_cli_config_set_bare_prints_guide_and_missing_value_returns_clean_error(self) -> None:
        from builder_brief import cli

        with tempfile.TemporaryDirectory() as tmp:
            u_dir = _seed_user_dir(Path(tmp), cfg={"language": "zh", "timezone": "Asia/Shanghai"})

            # 1. Bare `brief config set` prints a clean grouped key guide (exit 0), never an argparse wall
            out_bare, err_bare = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out_bare), contextlib.redirect_stderr(err_bare):
                rc_bare = cli.main(["config", "set", "--user-dir", str(u_dir)])
            self.assertEqual(rc_bare, 0)
            self.assertEqual(err_bare.getvalue(), "")
            self.assertIn("brief config set <key> <value>", out_bare.getvalue())
            self.assertIn("x.list_id", out_bare.getvalue())
            self.assertNotIn("{blog.enabled,", out_bare.getvalue())

            # 2. `brief config set <key>` without value returns clean usage error (exit 2)
            out_miss, err_miss = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out_miss), contextlib.redirect_stderr(err_miss):
                rc_miss = cli.main(["config", "set", "x.list_id", "--user-dir", str(u_dir)])
            self.assertEqual(rc_miss, 2)
            self.assertIn("Missing value", err_miss.getvalue())
            self.assertNotIn("{blog.enabled,", err_miss.getvalue())

            # 3. Unknown key returns clean error (exit 1) via schema validation
            out_bad, err_bad = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out_bad), contextlib.redirect_stderr(err_bad):
                rc_bad = cli.main(["config", "set", "not.a.real.key", "123", "--user-dir", str(u_dir)])
            self.assertEqual(rc_bad, 1)
            self.assertIn("[ERROR]", err_bad.getvalue())
            self.assertNotIn("{blog.enabled,", err_bad.getvalue())


if __name__ == "__main__":
    unittest.main()
