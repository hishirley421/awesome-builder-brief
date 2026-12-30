"""Tests for local AI engine discovery, live model listing, and effort builders."""

from __future__ import annotations

import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import requests

from builder_brief import ai_discovery


class TestAiDiscovery(unittest.TestCase):
    def _make_fake_bin(self, bin_dir: Path, name: str) -> Path:
        if os.name == "nt":
            path = bin_dir / f"{name}.cmd"
            path.write_text("@echo off\r\nexit /b 0\r\n", encoding="utf-8")
            return path
        path = bin_dir / name
        path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        return path

    def test_provider_catalog_order_and_env_keys(self) -> None:
        ids = tuple(p.id for p in ai_discovery.PROVIDER_CATALOG)
        self.assertEqual(
            ids,
            ("google", "anthropic", "openai", "xai", "kimi", "zai", "deepseek", "minimax"),
        )
        self.assertNotIn("openrouter", ids)
        self.assertNotIn("opencode", ids)

        cli_ids = tuple(c.id for c in ai_discovery.CLI_SPECS)
        self.assertEqual(cli_ids, ("agy", "claude", "codex", "gemini", "kimi"))
        self.assertNotIn("opencode", cli_ids)

        self.assertEqual(
            ai_discovery.PROVIDER_ENV_KEYS,
            (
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
            ),
        )

    def test_discover_skips_expired_claude_and_prioritizes_signed_in_agy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp) / "bin"
            bin_dir.mkdir()
            self._make_fake_bin(bin_dir, "agy")
            self._make_fake_bin(bin_dir, "claude")

            def _fake_run(cmd, **kwargs):
                exe = Path(cmd[0]).stem.lower()
                if exe == "agy":
                    return subprocess.CompletedProcess(
                        cmd,
                        0,
                        stdout="Signed in as user@example.com\n",
                        stderr="",
                    )
                if exe == "claude":
                    return subprocess.CompletedProcess(
                        cmd,
                        0,
                        stdout='{"loggedIn": false, "authMethod": "oauth"}\n',
                        stderr="",
                    )
                raise AssertionError(f"Unexpected command: {cmd}")

            env = {"PATH": str(bin_dir), "HOME": tmp}
            if os.name == "nt":
                env["PATHEXT"] = ".CMD;.EXE;.BAT"
            with mock.patch("builder_brief.ai_discovery.subprocess.run", side_effect=_fake_run):
                engines = ai_discovery.discover_local_engines(env=env, check_auth=True)

            self.assertEqual([e.id for e in engines], ["agy", "claude"])
            self.assertEqual(engines[0].kind, "cli")
            self.assertEqual(engines[0].status, "ready")
            self.assertIn("stream-json", engines[0].command)
            self.assertEqual(engines[1].kind, "cli")
            self.assertEqual(engines[1].status, "expired")

            # Also verify non-zero exit with expired message marks claude expired
            def _fake_run_exit1(cmd, **kwargs):
                exe = Path(cmd[0]).stem.lower()
                if exe == "agy":
                    return subprocess.CompletedProcess(cmd, 0, stdout="Signed in\n", stderr="")
                return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="OAuth session expired")

            with mock.patch("builder_brief.ai_discovery.subprocess.run", side_effect=_fake_run_exit1):
                engines2 = ai_discovery.discover_local_engines(env=env, check_auth=True)

            self.assertEqual(engines2[0].id, "agy")
            self.assertEqual(engines2[0].status, "ready")
            self.assertEqual(engines2[1].id, "claude")
            self.assertEqual(engines2[1].status, "expired")

    def test_discover_detects_mainstream_env_keys_without_leaking_secret_values(self) -> None:
        ds_secret = "sk-" + "secret-deepseek-1234567890"
        xai_secret = "xai-" + "secret-999999"
        env = {
            "PATH": "",
            "DEEPSEEK_API_KEY": ds_secret,
            "XAI_API_KEY": xai_secret,
        }
        engines = ai_discovery.discover_local_engines(env=env, check_auth=True)
        self.assertEqual([e.id for e in engines], ["xai", "deepseek"])
        for eng in engines:
            self.assertEqual(eng.kind, "env_key")
            self.assertEqual(eng.status, "ready")
            self.assertEqual(eng.rest_provider, "openai")
            self.assertNotIn(ds_secret, eng.detail)
            self.assertNotIn(xai_secret, eng.detail)
            self.assertNotIn(ds_secret, eng.label)
            self.assertNotIn(xai_secret, eng.label)
        self.assertEqual(engines[0].base_url, "https://api.x.ai/v1")
        self.assertEqual(engines[0].env_var, "XAI_API_KEY")
        self.assertEqual(engines[1].base_url, "https://api.deepseek.com/v1")
        self.assertEqual(engines[1].env_var, "DEEPSEEK_API_KEY")

    def test_build_cli_agent_cmd_default_vs_explicit_model_and_effort(self) -> None:
        self.assertEqual(
            ai_discovery.build_cli_agent_cmd("agy"),
            "agy --input-format stream-json --output-format stream-json --disable-slash-commands",
        )
        self.assertEqual(
            ai_discovery.build_cli_agent_cmd("agy", model="gemini-4-neon-high", effort="xhigh"),
            (
                "agy --input-format stream-json --output-format stream-json "
                "--disable-slash-commands --model gemini-4-neon-high --effort xhigh"
            ),
        )
        self.assertEqual(
            ai_discovery.build_cli_agent_cmd("claude", model="sonnet", effort="high"),
            "claude -p --model sonnet --effort high",
        )
        self.assertEqual(
            ai_discovery.build_cli_agent_cmd("codex", model="o3", effort="high"),
            "codex exec - -m o3 -c model_reasoning_effort=high",
        )
        self.assertEqual(
            ai_discovery.build_cli_agent_cmd("gemini", model="gemini-2.5-pro", effort="high"),
            "gemini -p -m gemini-2.5-pro",
        )
        self.assertNotIn("effort", ai_discovery.build_cli_agent_cmd("gemini", model="gemini-2.5-pro", effort="high"))
        with self.assertRaises(ValueError):
            ai_discovery.build_cli_agent_cmd("unknown-cli")

    def test_fetch_cli_models_parses_agy_models_output(self) -> None:
        sample_stdout = (
            "ID                      NAME\n"
            "----------------------  ------------------------\n"
            "gemini-4-neon-high      Gemini Neon (High)\n"
            "claude-opus-5-5-high    Claude Opus 5.5 (High)\n"
        )
        fake_res = subprocess.CompletedProcess(["agy", "models"], 0, stdout=sample_stdout, stderr="")
        with mock.patch("builder_brief.ai_discovery.shutil.which", return_value="/usr/local/bin/agy"):
            with mock.patch("builder_brief.ai_discovery.subprocess.run", return_value=fake_res) as run_mock:
                models = ai_discovery.fetch_cli_models("agy", env={"PATH": "/usr/local/bin"})
        self.assertEqual(
            models,
            [
                ("gemini-4-neon-high", "Gemini Neon (High)"),
                ("claude-opus-5-5-high", "Claude Opus 5.5 (High)"),
            ],
        )
        called_cmd = run_mock.call_args[0][0]
        self.assertEqual(called_cmd[-1], "models")

    def test_fetch_rest_models_filters_non_text_uses_headers_only_and_falls_back_on_error(self) -> None:
        seen_calls: list[tuple[str, dict[str, str]]] = []

        class _FakeResp:
            def __init__(self, status_code: int, payload: dict):
                self.status_code = status_code
                self._payload = payload

            def json(self) -> dict:
                return self._payload

        class _FakeSession:
            def get(self, url, *, headers=None, timeout=None):
                seen_calls.append((url, dict(headers or {})))
                if "openai" in url:
                    return _FakeResp(
                        200,
                        {
                            "data": [
                                {"id": "gpt-4.1"},
                                {"id": "text-embedding-3-large"},
                                {"id": "whisper-1"},
                                {"id": "tts-1"},
                                {"id": "dall-e-3"},
                                {"id": "o3"},
                                {"id": "gpt-4.1"},
                            ]
                        },
                    )
                if "anthropic" in url:
                    return _FakeResp(
                        200,
                        {
                            "data": [
                                {"id": "claude-sonnet-4-20250514"},
                                {"id": "claude-opus-4-20250514"},
                            ]
                        },
                    )
                if "googleapis" in url:
                    return _FakeResp(
                        200,
                        {
                            "models": [
                                {"name": "models/gemini-2.5-pro"},
                                {"name": "models/imagen-3.0-generate-002"},
                                {"name": "models/text-embedding-004"},
                                {"name": "models/gemini-2.5-flash"},
                            ]
                        },
                    )
                if "unauthorized" in url:
                    return _FakeResp(401, {"error": "invalid"})
                raise requests.ConnectionError("network down")

        with mock.patch("builder_brief.ai_discovery.get_thread_session", return_value=_FakeSession()):
            oa_models = ai_discovery.fetch_rest_models("openai", "oa-key-123", "https://api.openai.com/v1")
            an_models = ai_discovery.fetch_rest_models("anthropic", "an-key-123", "https://api.anthropic.com/v1")
            gm_models = ai_discovery.fetch_rest_models(
                "gemini",
                "gm-key-secret-xyz",
                "https://generativelanguage.googleapis.com/v1beta",
            )
            unauth = ai_discovery.fetch_rest_models("openai", "bad", "https://unauthorized.example/v1")
            net_err = ai_discovery.fetch_rest_models("openai", "bad", "https://offline.example/v1")

        self.assertEqual(oa_models, ["gpt-4.1", "o3"])
        self.assertEqual(an_models, ["claude-sonnet-4-20250514", "claude-opus-4-20250514"])
        self.assertEqual(gm_models, ["gemini-2.5-pro", "gemini-2.5-flash"])
        self.assertEqual(unauth, [])
        self.assertEqual(net_err, [])

        # Verify Gemini used header-only auth and never placed API key in URL query string
        gm_url, gm_headers = seen_calls[2]
        self.assertNotIn("gm-key-secret-xyz", gm_url)
        self.assertNotIn("key=", gm_url)
        self.assertEqual(gm_headers.get("x-goog-api-key"), "gm-key-secret-xyz")
        # Verify Anthropic sent x-api-key + anthropic-version headers
        _, an_headers = seen_calls[1]
        self.assertEqual(an_headers.get("x-api-key"), "an-key-123")
        self.assertEqual(an_headers.get("anthropic-version"), "2023-06-01")
        # Verify OpenAI sent Bearer header
        _, oa_headers = seen_calls[0]
        self.assertEqual(oa_headers.get("Authorization"), "Bearer oa-key-123")

    def test_normalize_effort_validation(self) -> None:
        self.assertEqual(ai_discovery.normalize_effort(""), "")
        self.assertEqual(ai_discovery.normalize_effort("  "), "")
        self.assertEqual(ai_discovery.normalize_effort("default"), "")
        self.assertEqual(ai_discovery.normalize_effort("DEFAULT"), "")
        self.assertEqual(ai_discovery.normalize_effort("Low"), "low")
        self.assertEqual(ai_discovery.normalize_effort("medium"), "medium")
        self.assertEqual(ai_discovery.normalize_effort("HIGH"), "high")
        self.assertEqual(ai_discovery.normalize_effort("xhigh"), "xhigh")
        self.assertEqual(ai_discovery.normalize_effort("MAX"), "max")
        with self.assertRaises(ValueError):
            ai_discovery.normalize_effort("ultra")

    def test_codex_and_kimi_auth_probes_do_not_falsely_report_ready(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            bin_dir = tmp_path / "bin"
            bin_dir.mkdir()
            self._make_fake_bin(bin_dir, "codex")
            self._make_fake_bin(bin_dir, "kimi")

            # Stale ~/.codex/auth.json exists, but `codex login status` fails with HTTP 401
            (tmp_path / ".codex").mkdir()
            (tmp_path / ".codex" / "auth.json").write_text('{"token": "stale"}', encoding="utf-8")

            # Default ~/.kimi/config.json exists with no credentials/tokens
            (tmp_path / ".kimi").mkdir()
            (tmp_path / ".kimi" / "config.json").write_text('{"theme": "dark"}', encoding="utf-8")

            fake_codex_err = subprocess.CompletedProcess(
                ["codex", "login", "status"],
                1,
                stdout="",
                stderr="Error: token refresh failed (HTTP 401)",
            )
            env = {"PATH": str(bin_dir), "HOME": str(tmp_path)}
            if os.name == "nt":
                env["PATHEXT"] = ".CMD;.EXE;.BAT"
            with mock.patch("builder_brief.ai_discovery.subprocess.run", return_value=fake_codex_err):
                engines = ai_discovery.discover_local_engines(env=env, check_auth=True)

            by_id = {e.id: e for e in engines}
            self.assertEqual(by_id["codex"].status, "expired")
            self.assertEqual(by_id["kimi"].status, "unauthenticated")

    def test_parse_cli_models_rejects_prose_and_strips_default_annotations(self) -> None:
        messy_stdout = (
            "ID                      NAME\n"
            "----------------------  ------------------------\n"
            "* gemini-4-neon-high (default)\n"
            "Use --model <id> to override the active model\n"
            "claude-opus-5-5-high    Claude Opus 5.5 (High)\n"
        )
        parsed = ai_discovery._parse_cli_models_output(messy_stdout)
        self.assertEqual(
            parsed,
            [
                ("gemini-4-neon-high", "gemini-4-neon-high (default)"),
                ("claude-opus-5-5-high", "Claude Opus 5.5 (High)"),
            ],
        )

    def test_probe_rest_models_auto_switches_to_china_alt_endpoint_and_reports_auth_errors(self) -> None:
        calls: list[str] = []

        class _Resp:
            def __init__(self, status_code: int, payload: dict, text: str = "") -> None:
                self.status_code = status_code
                self._payload = payload
                self.text = text

            def json(self) -> dict:
                return self._payload

        class _Sess:
            def get(self, url, *, headers=None, timeout=None):
                calls.append(url)
                if "api.moonshot.ai" in url:
                    return _Resp(401, {"error": {"message": "Invalid Authentication"}}, '{"error":{"message":"Invalid Authentication"}}')
                if "api.moonshot.cn" in url:
                    return _Resp(200, {"data": [{"id": "kimi-k2.5"}, {"id": "moonshot-v1-8k"}]})
                return _Resp(401, {"error": {"message": "Bad key"}}, '{"error":{"message":"Bad key"}}')

        kimi_preset = next(p for p in ai_discovery.PROVIDER_CATALOG if p.id == "kimi")
        self.assertIn("https://api.moonshot.cn/v1", kimi_preset.alt_base_urls)
        zai_preset = next(p for p in ai_discovery.PROVIDER_CATALOG if p.id == "zai")
        self.assertIn("https://open.bigmodel.cn/api/paas/v4", zai_preset.alt_base_urls)
        mm_preset = next(p for p in ai_discovery.PROVIDER_CATALOG if p.id == "minimax")
        self.assertIn("https://api.minimaxi.com/v1", mm_preset.alt_base_urls)

        with mock.patch("builder_brief.ai_discovery.get_thread_session", return_value=_Sess()):
            res_ok = ai_discovery.probe_rest_models(
                "openai",
                "kimi-cn-secret-key-123",
                kimi_preset.base_url,
                alt_base_urls=kimi_preset.alt_base_urls,
            )
            res_fail = ai_discovery.probe_rest_models(
                "openai",
                "bad-secret-value-999",
                "https://api.deepseek.com/v1",
            )

        self.assertTrue(res_ok.ok)
        self.assertFalse(res_ok.auth_error)
        self.assertEqual(res_ok.resolved_base_url, "https://api.moonshot.cn/v1")
        self.assertEqual(list(res_ok.models), ["kimi-k2.5", "moonshot-v1-8k"])
        self.assertEqual(calls[:2], ["https://api.moonshot.ai/v1/models", "https://api.moonshot.cn/v1/models"])

        self.assertFalse(res_fail.ok)
        self.assertTrue(res_fail.auth_error)
        self.assertEqual(res_fail.status_code, 401)
        self.assertNotIn("bad-secret-value-999", res_fail.error)

    def test_default_timeouts_cover_real_world_agy_and_rest_latencies(self) -> None:
        import inspect

        self.assertGreaterEqual(inspect.signature(ai_discovery.discover_local_engines).parameters["timeout"].default, 10.0)
        self.assertGreaterEqual(inspect.signature(ai_discovery.fetch_cli_models).parameters["timeout"].default, 20.0)
        self.assertGreaterEqual(inspect.signature(ai_discovery.fetch_rest_models).parameters["timeout"].default, 15.0)

    def test_group_model_families_aggregates_agy_variants_with_exact_ids_and_preserves_orchestrator(self) -> None:
        agy_raw = [
            ("gemini-4-neon-high", "Gemini Neon (High)"),
            ("gemini-4-neon-xhigh", "Gemini Neon (XHigh)"),
            ("gemini-4-neon-medium", "Gemini Neon (Medium)"),
            ("gemini-4-neon-low", "Gemini Neon (Low)"),
            ("gemini-4-carbon-medium", "Gemini Carbon (Medium)"),
            ("gemini-4-carbon-high", "Gemini Carbon (High)"),
            ("gemini-4-carbon-low", "Gemini Carbon (Low)"),
            ("gemini-helium-high", "Gemini Helium (High)"),
            ("gemini-4-helium-xhigh", "Gemini Helium (XHigh)"),
            ("gemini-4-helium-medium", "Gemini Helium (Medium)"),
            ("gemini-4-helium-low", "Gemini Helium (Low)"),
            ("gemini-pro-orchestrator-neon", "Orchestrator (Neon)"),
            ("gemini-pro-orchestrator", "Orchestrator (Carbon)"),
            ("claude-opus-5-5-low", "Claude Opus 5.5 (Low)"),
            ("claude-opus-5-5-medium", "Claude Opus 5.5 (Medium)"),
            ("claude-opus-5-5-high", "Claude Opus 5.5 (High)"),
        ]
        families = ai_discovery.group_model_families(agy_raw, provider_or_cli_id="agy")
        self.assertEqual(
            [f.label for f in families],
            [
                "Gemini Neon",
                "Gemini Carbon",
                "Gemini Helium",
                "Orchestrator (Neon)",
                "Orchestrator (Carbon)",
                "Claude Opus 5.5",
            ],
        )
        by_lbl = {f.label: f for f in families}
        self.assertEqual(by_lbl["Gemini Neon"].effort_levels, ("low", "medium", "high", "xhigh"))
        self.assertEqual(dict(by_lbl["Gemini Neon"].variant_ids)["xhigh"], "gemini-4-neon-xhigh")
        self.assertEqual(by_lbl["Gemini Carbon"].effort_levels, ("low", "medium", "high"))
        self.assertNotIn("xhigh", by_lbl["Gemini Carbon"].effort_levels)
        # Irregular Gemini Helium IDs preserved verbatim from live output
        self.assertEqual(dict(by_lbl["Gemini Helium"].variant_ids)["high"], "gemini-helium-high")
        self.assertEqual(dict(by_lbl["Gemini Helium"].variant_ids)["xhigh"], "gemini-4-helium-xhigh")
        # Orchestrator variants stay standalone with no effort levels
        self.assertEqual(by_lbl["Orchestrator (Neon)"].effort_levels, ())
        self.assertEqual(by_lbl["Orchestrator (Neon)"].default_model_id, "gemini-pro-orchestrator-neon")
        self.assertEqual(by_lbl["Claude Opus 5.5"].effort_levels, ("low", "medium", "high"))

    def test_resolve_model_effort_levels_covers_all_8_vendors_accurately(self) -> None:
        fn = ai_discovery.resolve_model_effort_levels
        # 1. Google Gemini
        self.assertEqual(fn("google", "gemini-3.1-pro-preview"), ("low", "medium", "high", "xhigh"))
        self.assertEqual(fn("google", "gemini-2.5-pro"), ("low", "medium", "high"))
        self.assertEqual(fn("google", "gemini-2.0-flash"), ())
        # 2. Anthropic Claude
        self.assertEqual(fn("anthropic", "claude-opus-5-6"), ("low", "medium", "high", "xhigh", "max"))
        self.assertEqual(fn("anthropic", "claude-sonnet-4-20250514"), ("low", "medium", "high", "max"))
        self.assertEqual(fn("anthropic", "claude-3-5-haiku-20241022"), ())
        # 3. OpenAI
        self.assertEqual(fn("openai", "gpt-5.2"), ("low", "medium", "high", "xhigh"))
        self.assertEqual(fn("openai", "o3"), ("low", "medium", "high"))
        self.assertEqual(fn("openai", "gpt-4o-mini"), ())
        self.assertEqual(fn("openai", "gpt-4.1"), ())
        # 4. xAI Grok
        self.assertEqual(fn("xai", "grok-4.7"), ("low", "medium", "high", "xhigh"))
        self.assertEqual(fn("xai", "grok-4.3"), ("low", "medium", "high"))
        self.assertEqual(fn("xai", "grok-3-mini"), ("low", "high"))
        # 5. Kimi
        self.assertEqual(fn("kimi", "kimi-k3.1-pro"), ("low", "medium", "high", "xhigh", "max"))
        self.assertEqual(fn("kimi", "kimi-k2.5"), ())
        # 6. Z.ai GLM
        self.assertEqual(fn("zai", "glm-5.3"), ("low", "high", "max"))
        self.assertEqual(fn("zai", "glm-4.7"), ())
        # 7. DeepSeek (live verified on api.deepseek.com/v1)
        self.assertEqual(fn("deepseek", "deepseek-v4-pro"), ("none", "low", "high", "max"))
        self.assertEqual(fn("deepseek", "deepseek-flash"), ("none", "low", "high", "max"))
        self.assertEqual(fn("deepseek", "deepseek-chat"), ())
        # 8. MiniMax
        self.assertEqual(fn("minimax", "MiniMax-M3.1-Flash"), ("low", "medium", "high", "xhigh", "max"))
        self.assertEqual(fn("minimax", "MiniMax-M2.5"), ())

    def test_discover_local_engines_survives_missing_home_directory(self) -> None:
        with mock.patch("builder_brief.ai_discovery.Path.home", side_effect=RuntimeError("Could not determine home directory.")):
            engines = ai_discovery.discover_local_engines(env={}, check_auth=False)
        self.assertEqual(engines, [])


if __name__ == "__main__":
    unittest.main()
