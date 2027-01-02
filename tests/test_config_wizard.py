"""Tests for zero-dependency interactive keyboard `brief config` wizard."""

from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from builder_brief import ai_discovery, config, config_wizard


class TestConfigWizard(unittest.TestCase):
    def test_update_env_file_clears_conflicting_keys_preserves_unrelated_and_chmod_600(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            u_dir = Path(tmp) / "user"
            u_dir.mkdir(parents=True)
            env_path = u_dir / ".env"
            env_path.write_text(
                "# User proxy & custom keys\n"
                "HTTPS_PROXY=http://127.0.0.1:7890\n"
                "SOCIALDATA_API_KEY=sd_keep\n"
                'AGENT_CMD="agy --input-format stream-json --output-format stream-json --disable-slash-commands"\n',
                encoding="utf-8",
            )

            ds_key = "sk-" + "ds-123"
            saved = config_wizard.update_env_file(
                u_dir,
                {
                    "AGENT_CMD": None,
                    "LLM_PROVIDER": "openai",
                    "LLM_BASE_URL": "https://api.deepseek.com/v1",
                    "LLM_API_KEY": ds_key,
                    "LLM_MODEL": "deepseek-chat",
                    "LLM_REASONING_EFFORT": "high",
                },
            )
            self.assertEqual(saved, env_path)
            loaded = config.load_env_file(env_path)
            self.assertNotIn("AGENT_CMD", loaded)
            self.assertEqual(loaded["HTTPS_PROXY"], "http://127.0.0.1:7890")
            self.assertEqual(loaded["SOCIALDATA_API_KEY"], "sd_keep")
            self.assertEqual(loaded["LLM_PROVIDER"], "openai")
            self.assertEqual(loaded["LLM_BASE_URL"], "https://api.deepseek.com/v1")
            self.assertEqual(loaded["LLM_API_KEY"], ds_key)
            self.assertEqual(loaded["LLM_MODEL"], "deepseek-chat")
            self.assertEqual(loaded["LLM_REASONING_EFFORT"], "high")
            if os.name != "nt":
                self.assertEqual(env_path.stat().st_mode & 0o777, 0o600)

    def test_wizard_detected_agy_fast_path_enter_defaults_and_explicit_effort(self) -> None:
        agy_base = "agy --input-format stream-json --output-format stream-json --disable-slash-commands"
        fake_engines = [
            ai_discovery.DetectedEngine(
                kind="cli",
                id="agy",
                vendor="Google",
                label="Google Antigravity (agy)",
                status="ready",
                detail="Signed in as builder@example.com",
                command=agy_base,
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

        agy_live_models = [
            ("gemini-4-neon-high", "Gemini Neon (High)"),
            ("gemini-4-neon-xhigh", "Gemini Neon (XHigh)"),
            ("gemini-4-neon-medium", "Gemini Neon (Medium)"),
            ("gemini-4-neon-low", "Gemini Neon (Low)"),
            ("gemini-4-carbon-high", "Gemini Carbon (High)"),
            ("gemini-4-carbon-medium", "Gemini Carbon (Medium)"),
            ("gemini-4-carbon-low", "Gemini Carbon (Low)"),
            ("gemini-helium-high", "Gemini Helium (High)"),
            ("gemini-4-helium-xhigh", "Gemini Helium (XHigh)"),
            ("gemini-pro-orchestrator-neon", "Orchestrator (Neon)"),
        ]

        with tempfile.TemporaryDirectory() as tmp:
            u_dir = Path(tmp) / "user"
            # Run 1: select zh (1), accept detected TZ (""), pick agy (""), pick follow CLI default (""), skip YT fallback ("")
            in_default = io.StringIO("1\n\n\n\n\n")
            out_default = io.StringIO()
            with mock.patch("builder_brief.config_wizard.detect_local_timezone", return_value="Asia/Shanghai"), mock.patch(
                "builder_brief.config_wizard.discover_local_engines", return_value=fake_engines
            ), mock.patch(
                "builder_brief.config_wizard.fetch_cli_models",
                return_value=agy_live_models,
            ):
                rc1 = config_wizard.run_config_wizard(
                    u_dir,
                    input_stream=in_default,
                    output_stream=out_default,
                    env={"PATH": "/usr/local/bin"},
                )

            self.assertEqual(rc1, 0)
            cfg1 = config.load_config(u_dir)
            self.assertEqual(cfg1["language"], "zh")
            self.assertEqual(cfg1["timezone"], "Asia/Shanghai")
            self.assertTrue(cfg1["onboarding_complete"])
            env1 = config.load_env_file(u_dir / ".env")
            self.assertEqual(env1.get("AGENT_CMD"), agy_base)
            self.assertNotIn("LLM_API_KEY", env1)
            self.assertIn("brief doctor", out_default.getvalue())
            self.assertIn("efforts: low / medium / high / xhigh", out_default.getvalue())
            self.assertIn("efforts: low / medium / high", out_default.getvalue())

            # Run 2: pick Gemini Carbon (3) -> Step 4 ONLY offers low/medium/high (NO xhigh!), pick high (3), skip YT fallback ("")
            in_carbon = io.StringIO("\n\n1\n3\n3\n\n")
            out_carbon = io.StringIO()
            with mock.patch("builder_brief.config_wizard.discover_local_engines", return_value=fake_engines), mock.patch(
                "builder_brief.config_wizard.fetch_cli_models",
                return_value=agy_live_models,
            ):
                rc2 = config_wizard.run_config_wizard(
                    u_dir,
                    input_stream=in_carbon,
                    output_stream=out_carbon,
                    env={"PATH": "/usr/local/bin"},
                )

            self.assertEqual(rc2, 0, msg=out_carbon.getvalue())
            env2 = config.load_env_file(u_dir / ".env")
            self.assertEqual(env2.get("AGENT_CMD"), f"{agy_base} --model gemini-4-carbon-high")
            step4_part = out_carbon.getvalue().split("Step 4/4")[-1]
            self.assertNotIn("xhigh", step4_part)

            # Run 3: pick Gemini Helium (4) -> pick xhigh (2) -> maps to exact irregular ID, skip YT fallback ("")
            in_helium = io.StringIO("\n\n1\n4\n2\n\n")
            out_helium = io.StringIO()
            with mock.patch("builder_brief.config_wizard.discover_local_engines", return_value=fake_engines), mock.patch(
                "builder_brief.config_wizard.fetch_cli_models",
                return_value=agy_live_models,
            ):
                rc3 = config_wizard.run_config_wizard(
                    u_dir,
                    input_stream=in_helium,
                    output_stream=out_helium,
                    env={"PATH": "/usr/local/bin"},
                )
            self.assertEqual(rc3, 0, msg=out_helium.getvalue())
            self.assertEqual(
                config.load_env_file(u_dir / ".env").get("AGENT_CMD"),
                f"{agy_base} --model gemini-4-helium-xhigh",
            )

            # Run 4: pick Orchestrator (Neon) (5) -> fixed effort, skips Step 4 completely, skip YT fallback ("")
            in_orch = io.StringIO("\n\n1\n5\n\n")
            out_orch = io.StringIO()
            with mock.patch("builder_brief.config_wizard.discover_local_engines", return_value=fake_engines), mock.patch(
                "builder_brief.config_wizard.fetch_cli_models",
                return_value=agy_live_models,
            ):
                rc4 = config_wizard.run_config_wizard(
                    u_dir,
                    input_stream=in_orch,
                    output_stream=out_orch,
                    env={"PATH": "/usr/local/bin"},
                )
            self.assertEqual(rc4, 0, msg=out_orch.getvalue())
            self.assertNotIn("Step 4/4", out_orch.getvalue())
            self.assertEqual(
                config.load_env_file(u_dir / ".env").get("AGENT_CMD"),
                f"{agy_base} --model gemini-pro-orchestrator-neon",
            )

    def test_wizard_no_cli_uses_8_provider_preset_live_models_and_effort(self) -> None:
        ds_secret = "sk-" + "deepseek-test-12345"
        with tempfile.TemporaryDirectory() as tmp:
            u_dir = Path(tmp) / "user"
            # Language: 2 (en), TZ: "" (UTC), Provider: 7 (DeepSeek), Key, Model: 2 (deepseek-v4-pro), Effort: 4 (high), YT fallback: "" (skip)
            # DeepSeek V4 efforts: 1=Follow default, 2=none, 3=low, 4=high, 5=max
            inp = io.StringIO(f"2\n\n7\n{ds_secret}\n2\n4\n\n")
            out = io.StringIO()
            with mock.patch("builder_brief.config_wizard.detect_local_timezone", return_value="UTC"), mock.patch(
                "builder_brief.config_wizard.discover_local_engines", return_value=[]
            ), mock.patch(
                "builder_brief.config_wizard.fetch_rest_models",
                return_value=["deepseek-flash", "deepseek-v4-pro"],
            ):
                rc = config_wizard.run_config_wizard(
                    u_dir,
                    input_stream=inp,
                    output_stream=out,
                    env={"PATH": ""},
                )

            self.assertEqual(rc, 0, msg=out.getvalue())
            self.assertIn("efforts: none / low / high / max", out.getvalue())
            env_map = config.load_env_file(u_dir / ".env")
            self.assertEqual(env_map["LLM_PROVIDER"], "openai")
            self.assertEqual(env_map["LLM_BASE_URL"], "https://api.deepseek.com/v1")
            self.assertEqual(env_map["LLM_API_KEY"], ds_secret)
            self.assertEqual(env_map["LLM_MODEL"], "deepseek-v4-pro")
            self.assertEqual(env_map["LLM_REASONING_EFFORT"], "high")
            self.assertNotIn("AGENT_CMD", env_map)

            cfg_raw = (u_dir / "config.json").read_text(encoding="utf-8")
            self.assertNotIn(ds_secret, cfg_raw)
            self.assertNotIn(ds_secret, out.getvalue())

    def test_wizard_custom_provider_and_zero_key_radar_path(self) -> None:
        custom_key = "custom-" + "api-key-987654"
        with tempfile.TemporaryDirectory() as tmp:
            u_dir = Path(tmp) / "user"
            # Step 1: lang=2 (en), tz="America/Los_Angeles"
            # Step 2: 9 (Custom API Key / Base URL), protocol=1 (openai), base_url, api_key
            # Step 3: fetch_rest_models returns [] -> manual model "my-custom-model"
            # Step 4: effort=1 (Follow default), Optional YT fallback: "" (skip)
            inp_custom = io.StringIO(
                f"2\nAmerica/Los_Angeles\n9\n1\nhttps://llm.internal.example/v1\n{custom_key}\nmy-custom-model\n1\n\n"
            )
            out_custom = io.StringIO()
            with mock.patch("builder_brief.config_wizard.discover_local_engines", return_value=[]), mock.patch(
                "builder_brief.config_wizard.fetch_rest_models", return_value=[]
            ):
                rc1 = config_wizard.run_config_wizard(
                    u_dir,
                    input_stream=inp_custom,
                    output_stream=out_custom,
                    env={"PATH": ""},
                )
            self.assertEqual(rc1, 0)
            env1 = config.load_env_file(u_dir / ".env")
            self.assertEqual(env1["LLM_PROVIDER"], "openai")
            self.assertEqual(env1["LLM_BASE_URL"], "https://llm.internal.example/v1")
            self.assertEqual(env1["LLM_API_KEY"], custom_key)
            self.assertEqual(env1["LLM_MODEL"], "my-custom-model")
            self.assertNotIn("LLM_REASONING_EFFORT", env1)

            # Now switch to 0-key Live Cloud Signal Radar (option 10), skip YT fallback ("") -> clears AGENT_CMD & LLM_* keys
            inp_radar = io.StringIO("1\n\n10\n\n")
            out_radar = io.StringIO()
            with mock.patch("builder_brief.config_wizard.discover_local_engines", return_value=[]):
                rc2 = config_wizard.run_config_wizard(
                    u_dir,
                    input_stream=inp_radar,
                    output_stream=out_radar,
                    env={"PATH": ""},
                )
            self.assertEqual(rc2, 0)
            cfg2 = config.load_config(u_dir)
            self.assertEqual(cfg2["language"], "zh")
            self.assertEqual(cfg2["timezone"], "America/Los_Angeles")
            env2 = config.load_env_file(u_dir / ".env")
            self.assertNotIn("AGENT_CMD", env2)
            self.assertNotIn("LLM_API_KEY", env2)
            self.assertNotIn("LLM_MODEL", env2)
            self.assertEqual(env2.get("BUILDER_BRIEF_NO_AUTO_AGENT"), "1")

    def test_wizard_non_tty_and_abort_leaves_files_untouched(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            u_dir = Path(tmp) / "user"
            u_dir.mkdir(parents=True)
            cfg_path = u_dir / "config.json"
            env_path = u_dir / ".env"
            initial_cfg = json.dumps({"version": 1, "language": "en", "timezone": "UTC"}, indent=2)
            initial_env = 'AGENT_CMD="claude -p"\n'
            cfg_path.write_text(initial_cfg, encoding="utf-8")
            env_path.write_text(initial_env, encoding="utf-8")

            # User picks zh at step 1, accepts tz, then presses q at step 2 -> cancelled cleanly with exit 0
            inp = io.StringIO("1\n\nq\n")
            out = io.StringIO()
            with mock.patch("builder_brief.config_wizard.discover_local_engines", return_value=[]):
                rc = config_wizard.run_config_wizard(u_dir, input_stream=inp, output_stream=out, env={"PATH": ""})

            self.assertEqual(rc, 0)
            self.assertIn("Configuration cancelled", out.getvalue())
            self.assertEqual(cfg_path.read_text(encoding="utf-8"), initial_cfg)
            self.assertEqual(env_path.read_text(encoding="utf-8"), initial_env)

            # KeyboardInterrupt exits 130 and leaves files untouched
            out_ki = io.StringIO()
            with mock.patch("builder_brief.config_wizard.select_option", side_effect=KeyboardInterrupt):
                rc_ki = config_wizard.run_config_wizard(
                    u_dir,
                    input_stream=io.StringIO(""),
                    output_stream=out_ki,
                    env={"PATH": ""},
                )
            self.assertEqual(rc_ki, 130)
            self.assertIn("Configuration cancelled", out_ki.getvalue())
            self.assertEqual(cfg_path.read_text(encoding="utf-8"), initial_cfg)
            self.assertEqual(env_path.read_text(encoding="utf-8"), initial_env)

    def test_tty_menu_truncates_wide_lines_and_scrolls_large_model_lists(self) -> None:
        from builder_brief.terminal_ui import _display_width, strip_ansi

        options = [
            config_wizard.MenuOption(
                value=f"model-{i}",
                label=f"★ Follow CLI default / recently used model #{i}",
                hint="Omits --model so CLI tracks your active choice " + ("x" * 60),
            )
            for i in range(40)
        ]
        buf = io.StringIO()
        rows = config_wizard._render_tty_menu(
            buf,
            "Step 2/4 — Choose AI Provider (No Signed-In Local CLI Found)",
            options,
            cursor=25,
            color=True,
            redraw_rows=10,
            terminal_size=(80, 14),
        )
        raw = buf.getvalue()
        # Redraw clears trailing lines with CSI J
        self.assertIn("\x1b[10A\x1b[J", raw)
        # Viewport capped to terminal height (never prints all 40 items)
        self.assertLessEqual(rows, 13)
        rendered_lines = [line for line in raw.split("\n") if line]
        self.assertEqual(len(rendered_lines), rows)
        for line in rendered_lines:
            visible = strip_ansi(line).lstrip("\r")
            self.assertLessEqual(_display_width(visible), 79)
        self.assertIn("of 40", strip_ansi(raw))
        self.assertIn("model #25", strip_ansi(raw))

    @unittest.skipIf(os.name == "nt", "POSIX select() on os.pipe() is not supported on Windows")
    def test_read_key_posix_drains_extended_csi_sequences(self) -> None:
        r_fd, w_fd = os.pipe()
        try:
            # PageUp (\x1b[5~) followed immediately by 'k' (up); trailing '~' must be drained cleanly
            os.write(w_fd, b"\x1b[5~k")
            key1 = config_wizard._read_key_posix(r_fd)
            key2 = config_wizard._read_key_posix(r_fd)
            self.assertEqual(key1, "noop")
            self.assertEqual(key2, "up")
        finally:
            os.close(r_fd)
            os.close(w_fd)

    def test_wizard_validates_timezone_custom_lang_base_url_and_q_cancel_on_default_prompt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            u_dir = Path(tmp) / "user"
            # 1. Typing 'q' at Timezone prompt cancels cleanly (never writes timezone='q')
            inp_q = io.StringIO("1\nq\n")
            out_q = io.StringIO()
            with mock.patch("builder_brief.config_wizard.detect_local_timezone", return_value="Asia/Shanghai"):
                rc_q = config_wizard.run_config_wizard(u_dir, input_stream=inp_q, output_stream=out_q, env={"PATH": ""})
            self.assertEqual(rc_q, 0)
            self.assertIn("Configuration cancelled", out_q.getvalue())
            self.assertFalse((u_dir / "config.json").exists())

            # 2. Invalid custom language ("bilingual:"), invalid timezone ("Asia/Shangai"),
            #    invalid custom base_url ("api.example.com/v1"), and empty API key re-prompt cleanly
            key_ok = "custom-" + "valid-key-999"
            inp_retry = io.StringIO(
                "7\n"                        # Custom language
                "bilingual:\n"               # invalid -> re-prompt
                "ja\n"                       # valid language
                "Mars/Olympus\n"             # invalid timezone -> re-prompt
                "Asia/Shanghai\n"            # valid timezone
                "9\n"                        # Custom API Key / Base URL
                "1\n"                        # openai protocol
                "api.example.com/v1\n"       # missing scheme -> re-prompt
                "https://api.example.com/v1\n"  # valid base_url
                "\n"                         # empty API key -> re-prompt (NOT silent cancel)
                f"{key_ok}\n"                # valid API key
                "my-model\n"                 # manual model
                "1\n"                        # default effort
                "\n"                         # skip optional YT fallback
            )
            out_retry = io.StringIO()
            with mock.patch("builder_brief.config_wizard.discover_local_engines", return_value=[]), mock.patch(
                "builder_brief.config_wizard.fetch_rest_models", return_value=[]
            ):
                rc_retry = config_wizard.run_config_wizard(
                    u_dir,
                    input_stream=inp_retry,
                    output_stream=out_retry,
                    env={"PATH": ""},
                )
            self.assertEqual(rc_retry, 0, msg=out_retry.getvalue())
            cfg_saved = config.load_config(u_dir)
            self.assertEqual(cfg_saved["language"], "ja")
            self.assertEqual(cfg_saved["timezone"], "Asia/Shanghai")
            env_saved = config.load_env_file(u_dir / ".env")
            self.assertEqual(env_saved["LLM_BASE_URL"], "https://api.example.com/v1")
            self.assertEqual(env_saved["LLM_API_KEY"], key_ok)

    @unittest.skipIf(os.name == "nt", "POSIX select() on os.pipe() is not supported on Windows")
    def test_read_masked_secret_posix_echoes_stars_handles_backspace_and_strips_bracketed_paste(self) -> None:
        r_fd, w_fd = os.pipe()
        out = io.StringIO()
        try:
            # Bracketed paste around "ds_abcX" + Backspace (\x7f) + "123" + Enter
            os.write(w_fd, b"\x1b[200~ds_abcX\x7f123\x1b[201~\r")
            result = config_wizard._read_masked_secret_posix(r_fd, out)
        finally:
            os.close(r_fd)
            os.close(w_fd)
        self.assertEqual(result, "ds_abc123")
        rendered = out.getvalue()
        self.assertIn("*", rendered)
        self.assertNotIn("ds_abc", rendered)
        self.assertNotIn("123", rendered)

    def test_wizard_rejects_doubled_invalid_key_reprompts_and_uses_resolved_alt_base_url(self) -> None:
        good_half = "sk-" + ("a" * 32)
        doubled_bad = good_half + good_half
        with tempfile.TemporaryDirectory() as tmp:
            u_dir = Path(tmp) / "user"

            def _fake_probe(rest_provider, api_key, base_url, *, alt_base_urls=(), timeout=15.0):
                if api_key == doubled_bad:
                    return ai_discovery.ModelProbeResult(
                        ok=False,
                        models=(),
                        resolved_base_url=base_url,
                        status_code=401,
                        auth_error=True,
                        error="HTTP 401: Authentication Fails",
                    )
                if "moonshot" in base_url:
                    return ai_discovery.ModelProbeResult(
                        ok=True,
                        models=("kimi-k2.5",),
                        resolved_base_url="https://api.moonshot.cn/v1",
                        status_code=200,
                        auth_error=False,
                        error="",
                    )
                return ai_discovery.ModelProbeResult(
                    ok=True,
                    models=("deepseek-flash", "deepseek-v4-pro"),
                    resolved_base_url=base_url,
                    status_code=200,
                    auth_error=False,
                    error="",
                )

            # 1. DeepSeek with doubled 70-char key -> rejected with "pasted twice" hint -> valid key succeeds
            inp_ds = io.StringIO(f"1\nUTC\n7\n{doubled_bad}\n{good_half}\n2\n1\n\n")
            out_ds = io.StringIO()
            with mock.patch("builder_brief.config_wizard.discover_local_engines", return_value=[]), mock.patch(
                "builder_brief.config_wizard.probe_rest_models", side_effect=_fake_probe
            ):
                rc_ds = config_wizard.run_config_wizard(u_dir, input_stream=inp_ds, output_stream=out_ds, env={"PATH": ""})

            self.assertEqual(rc_ds, 0, msg=out_ds.getvalue())
            out_text = out_ds.getvalue()
            self.assertIn("pasted twice", out_text.lower())
            self.assertIn("rejected", out_text.lower())
            self.assertNotIn(doubled_bad, out_text)
            self.assertNotIn(good_half, out_text)
            env_ds = config.load_env_file(u_dir / ".env")
            self.assertEqual(env_ds["LLM_API_KEY"], good_half)
            self.assertEqual(env_ds["LLM_MODEL"], "deepseek-v4-pro")

            # 2. Kimi CN key auto-resolves LLM_BASE_URL to https://api.moonshot.cn/v1; kimi-k2.5 has fixed effort -> skips Step 4
            kimi_key = "sk-" + ("b" * 32)
            inp_km = io.StringIO(f"1\n\n5\n{kimi_key}\n1\n\n")
            out_km = io.StringIO()
            with mock.patch("builder_brief.config_wizard.discover_local_engines", return_value=[]), mock.patch(
                "builder_brief.config_wizard.probe_rest_models", side_effect=_fake_probe
            ):
                rc_km = config_wizard.run_config_wizard(u_dir, input_stream=inp_km, output_stream=out_km, env={"PATH": ""})
            self.assertEqual(rc_km, 0, msg=out_km.getvalue())
            self.assertIn("fixed effort", out_km.getvalue())
            self.assertNotIn("Step 4/4", out_km.getvalue())
            env_km = config.load_env_file(u_dir / ".env")
            self.assertEqual(env_km["LLM_BASE_URL"], "https://api.moonshot.cn/v1")
            self.assertEqual(env_km["LLM_MODEL"], "kimi-k2.5")
            self.assertNotIn("LLM_REASONING_EFFORT", env_km)

    def test_wizard_optional_youtube_transcript_fallback_set_keep_replace_remove_and_cancel(self) -> None:
        yt_key_1 = "ytio_" + "first_secret_123456"
        yt_key_2 = "ytio_" + "second_secret_654321"
        with tempfile.TemporaryDirectory() as tmp:
            u_dir = Path(tmp) / "user"

            # 1. Fresh setup: choose 0-key radar (10), pick option 2 (Set YOUTUBE_TRANSCRIPT_API_KEY) + paste key
            inp_set = io.StringIO(f"1\nUTC\n10\n2\n{yt_key_1}\n")
            out_set = io.StringIO()
            with mock.patch("builder_brief.config_wizard.discover_local_engines", return_value=[]):
                rc1 = config_wizard.run_config_wizard(u_dir, input_stream=inp_set, output_stream=out_set, env={"PATH": ""})
            self.assertEqual(rc1, 0, msg=out_set.getvalue())
            out_text_1 = out_set.getvalue()
            self.assertIn("25 free", out_text_1.lower())
            self.assertIn("youtube-transcript.io", out_text_1.lower())
            self.assertNotIn(yt_key_1, out_text_1)
            self.assertNotIn(yt_key_1, (u_dir / "config.json").read_text(encoding="utf-8"))
            self.assertEqual(config.load_env_file(u_dir / ".env").get("YOUTUBE_TRANSCRIPT_API_KEY"), yt_key_1)

            # 2. Re-run: option 1 defaults to Keep existing key
            inp_keep = io.StringIO("\n\n10\n\n")
            out_keep = io.StringIO()
            with mock.patch("builder_brief.config_wizard.discover_local_engines", return_value=[]):
                rc2 = config_wizard.run_config_wizard(u_dir, input_stream=inp_keep, output_stream=out_keep, env={"PATH": ""})
            self.assertEqual(rc2, 0, msg=out_keep.getvalue())
            self.assertIn("keep existing", out_keep.getvalue().lower())
            self.assertEqual(config.load_env_file(u_dir / ".env").get("YOUTUBE_TRANSCRIPT_API_KEY"), yt_key_1)

            # 3. Cancel ('q') at YouTube step leaves existing config.json & .env untouched
            prev_cfg = (u_dir / "config.json").read_text(encoding="utf-8")
            prev_env = (u_dir / ".env").read_text(encoding="utf-8")
            inp_cancel = io.StringIO("2\nAmerica/New_York\n10\nq\n")
            out_cancel = io.StringIO()
            with mock.patch("builder_brief.config_wizard.discover_local_engines", return_value=[]):
                rc_c = config_wizard.run_config_wizard(
                    u_dir, input_stream=inp_cancel, output_stream=out_cancel, env={"PATH": ""}
                )
            self.assertEqual(rc_c, 0)
            self.assertIn("Configuration cancelled", out_cancel.getvalue())
            self.assertEqual((u_dir / "config.json").read_text(encoding="utf-8"), prev_cfg)
            self.assertEqual((u_dir / ".env").read_text(encoding="utf-8"), prev_env)

            # 4. Replace key (option 2)
            inp_rep = io.StringIO(f"\n\n10\n2\n{yt_key_2}\n")
            out_rep = io.StringIO()
            with mock.patch("builder_brief.config_wizard.discover_local_engines", return_value=[]):
                rc3 = config_wizard.run_config_wizard(u_dir, input_stream=inp_rep, output_stream=out_rep, env={"PATH": ""})
            self.assertEqual(rc3, 0, msg=out_rep.getvalue())
            self.assertEqual(config.load_env_file(u_dir / ".env").get("YOUTUBE_TRANSCRIPT_API_KEY"), yt_key_2)
            self.assertNotIn(yt_key_2, out_rep.getvalue())

            # 5. Remove saved key (option 3)
            inp_rm = io.StringIO("\n\n10\n3\n")
            out_rm = io.StringIO()
            with mock.patch("builder_brief.config_wizard.discover_local_engines", return_value=[]):
                rc4 = config_wizard.run_config_wizard(u_dir, input_stream=inp_rm, output_stream=out_rm, env={"PATH": ""})
            self.assertEqual(rc4, 0, msg=out_rm.getvalue())
            self.assertNotIn("YOUTUBE_TRANSCRIPT_API_KEY", config.load_env_file(u_dir / ".env"))

            # 6. Verify YouTube fallback menu options render without '…' truncation even in a standard 80-col terminal
            from builder_brief.terminal_ui import strip_ansi

            for existing in ("", yt_key_1):
                title, opts = config_wizard._build_youtube_fallback_menu(existing)
                buf = io.StringIO()
                config_wizard._render_tty_menu(
                    buf,
                    title,
                    opts,
                    cursor=1,
                    color=True,
                    terminal_size=(80, 24),
                )
                rendered = strip_ansi(buf.getvalue())
                self.assertNotIn("…", rendered, msg=f"Truncated at 80 cols:\n{rendered}")


if __name__ == "__main__":
    unittest.main()
