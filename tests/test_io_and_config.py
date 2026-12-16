from __future__ import annotations

import io
import json
import os
import socket
import tempfile
import unittest
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import requests


class IoAndConfigTests(unittest.TestCase):
    def test_atomic_json_write_cleans_temp_on_replace_failure(self) -> None:
        from builder_brief.io_utils import atomic_json_write

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "state.json"
            atomic_json_write(target, {"keep": True, "count": 1})
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"keep": True, "count": 1})

            with patch("builder_brief.io_utils.os.replace", side_effect=OSError("disk replace failed")):
                with self.assertRaises(OSError):
                    atomic_json_write(target, {"keep": False, "count": 99})

            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"keep": True, "count": 1})
            leftovers = [p.name for p in Path(tmp).iterdir() if ".tmp" in p.name]
            self.assertEqual(leftovers, [])

    def test_atomic_json_update_works_without_fcntl(self) -> None:
        from builder_brief import io_utils

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "nested" / "ledger.json"
            with patch.object(io_utils, "fcntl", None), patch.object(io_utils, "msvcrt", None):
                first = io_utils.atomic_json_update(
                    target,
                    lambda cur: {**cur, "runs": cur.get("runs", 0) + 1, "items": ["a"]},
                )
                second = io_utils.atomic_json_update(
                    target,
                    lambda cur: {**cur, "runs": cur.get("runs", 0) + 1, "items": cur.get("items", []) + ["b"]},
                )

            self.assertEqual(first, {"runs": 1, "items": ["a"]})
            self.assertEqual(second, {"runs": 2, "items": ["a", "b"]})
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"runs": 2, "items": ["a", "b"]})
            leftovers = [p.name for p in target.parent.iterdir() if ".tmp" in p.name]
            self.assertEqual(leftovers, [])

    def test_url_key_normalizes_x_twitter_and_tracking_params(self) -> None:
        from builder_brief.io_utils import url_key

        self.assertEqual(
            url_key("https://twitter.com/RealAstropulse/status/2126119408997466389?s=20&t=abc123"),
            url_key("http://www.x.com/realastropulse/status/2126119408997466389/"),
        )
        self.assertEqual(
            url_key("https://mobile.twitter.com/Karpathy/status/1234567890?s=46&t=xyz#section"),
            "https://x.com/karpathy/status/1234567890",
        )
        self.assertEqual(
            url_key("http://www.blog.example.com/posts/kv-cache/?utm_source=x&utm_medium=social&utm_campaign=launch&s=1&t=9#top"),
            "https://blog.example.com/posts/kv-cache",
        )
        self.assertEqual(
            url_key("https://blog.example.com/search?q=agents&utm_source=x&s=2&t=3"),
            "https://blog.example.com/search?q=agents",
        )
        self.assertEqual(
            url_key("https://news.ycombinator.com/item?id=50663089&utm_source=tldr&p=2"),
            "https://news.ycombinator.com/item?id=50663089",
        )
        self.assertEqual(
            url_key("https://old.reddit.com/r/LocalLLaMA/comments/abc123/long_slug/?rdt=1"),
            "https://reddit.com/r/localllama/comments/abc123",
        )
        self.assertEqual(url_key(""), "")

    def test_redact_secrets_masks_api_keys_bearer_and_proxy_credentials(self) -> None:
        from builder_brief.io_utils import redact_secrets

        proxy_url = "http" + "://proxyuser" + ":proxypass@proxy.example:8080"
        bearer_tok = "eyJhbGciOiJIUzI1NiJ9.payload123.sig456"
        sk_tok = "sk-" + "1234567890abcdefghij"
        aiza_tok = "AIza" + "SyAbCdEfGhIjKlMnOpQrStUvWxYz123456"
        raw = (
            f"X-API-Key: my_secret_x_key_999 | "
            f"Authorization: Bearer {bearer_tok} | "
            f"proxy={proxy_url} | "
            f"https://www.googleapis.com/youtube/v3/videos?part=snippet&key=yt_secret_key&api_key=alt_secret_key&token=tok99 | "
            f"fallback={sk_tok} google={aiza_tok}"
        )

        masked = redact_secrets(raw)
        for leak in (
            "my_secret_x_key_999",
            bearer_tok,
            "proxyuser",
            "proxypass",
            "yt_secret_key",
            "alt_secret_key",
            "tok99",
            sk_tok,
            aiza_tok,
        ):
            self.assertNotIn(leak, masked)
        self.assertIn("proxy.example:8080", masked)
        self.assertIn("Bearer ***", masked)
        self.assertIn("?part=snippet&key=***&api_key=***&token=***", masked)
        self.assertEqual(redact_secrets(""), "")

    def test_fetch_public_article_blocks_ssrf_redirect_to_private_and_metadata_ip(self) -> None:
        from builder_brief import io_utils

        def _dns_record(ip: str) -> tuple:
            family = socket.AF_INET6 if ":" in ip else socket.AF_INET
            sockaddr = (ip, 443, 0, 0) if family == socket.AF_INET6 else (ip, 443)
            return (family, socket.SOCK_STREAM, 0, "", sockaddr)

        for target_hop2 in (
            "http://169.254.169.254/latest/meta-data",
            "http://127.0.0.1/secret",
            "http://2130706433/secret",
            "http://[::1]/admin",
            "http://[::ffff:127.0.0.1]/secret",
            "file:///etc/passwd",
        ):
            with self.subTest(redirect_target=target_hop2):
                sess = MagicMock()
                hop1 = MagicMock(status_code=302, headers={"Location": target_hop2})
                hop1.iter_content.return_value = iter(())
                sess.get.return_value = hop1

                with patch.object(io_utils.socket, "getaddrinfo", return_value=[_dns_record("93.184.216.34")]), patch.object(
                    io_utils, "get_thread_session", return_value=sess
                ):
                    text = io_utils.fetch_public_article_text("https://public.example/post")

                self.assertEqual(text, "")
                self.assertEqual(sess.get.call_count, 1)
                self.assertEqual(sess.get.call_args.args[0], "https://public.example/post")
                self.assertIs(sess.get.call_args.kwargs.get("allow_redirects"), False)

        # Also block DNS rebinding on hop 2 (e.g. redirect to domain resolving to ::ffff:127.0.0.1 or mixed public+private)
        for bad_hop2_ips in ([_dns_record("::ffff:127.0.0.1")], [_dns_record("93.184.216.34"), _dns_record("127.0.0.1")]):
            with self.subTest(bad_hop2_ips=bad_hop2_ips):
                sess = MagicMock()
                hop1 = MagicMock(status_code=302, headers={"Location": "https://rebind.example/internal"})
                hop1.iter_content.return_value = iter(())
                sess.get.return_value = hop1

                with patch.object(
                    io_utils.socket,
                    "getaddrinfo",
                    side_effect=[[_dns_record("93.184.216.34")], bad_hop2_ips],
                ), patch.object(io_utils, "get_thread_session", return_value=sess):
                    text = io_utils.fetch_public_article_text("https://public.example/post")

                self.assertEqual(text, "")
                self.assertEqual(sess.get.call_count, 1)

        # Valid public redirect succeeds and enforces allow_redirects=False
        long_para = "Deterministic verification gates prevent stale timestamps from leaking into engineering briefs. " * 4
        html_bytes = f"<html><body><nav>Menu</nav><p>{long_para}</p></body></html>".encode("utf-8")
        sess = MagicMock()
        hop1 = MagicMock(status_code=301, headers={"Location": "https://blog.example.org/deep-dive"})
        hop1.iter_content.return_value = iter(())
        hop2 = MagicMock(
            status_code=200,
            headers={"Content-Type": "text/html; charset=utf-8"},
            encoding="utf-8",
            content=html_bytes,
        )
        hop2.iter_content.return_value = iter([html_bytes])
        sess.get.side_effect = [hop1, hop2]

        with patch.object(
            io_utils.socket,
            "getaddrinfo",
            side_effect=[[_dns_record("93.184.216.34")], [_dns_record("1.1.1.1")]],
        ), patch.object(io_utils, "get_thread_session", return_value=sess):
            extracted = io_utils.fetch_public_article_text("https://public.example/post", max_chars=220, min_chars=80)

        self.assertEqual(sess.get.call_count, 2)
        self.assertIn("Deterministic verification gates", extracted)
        self.assertLessEqual(len(extracted), 220)

        # Direct validate_public_url checks including non-http schemes, private ranges, and IPv6-mapped IPv4
        for bad_url in (
            "ftp://public.example/file",
            "javascript:alert(1)",
            "http://[::ffff:127.0.0.1]/",
            "http://[::ffff:169.254.169.254]/latest",
            "http://[2002:7f00:0001::1]/",
            "http://169.254.169.254/latest",
            "http://10.0.0.1/internal",
            "http://172.16.0.1/internal",
            "http://192.168.1.1/router",
            "http://0.0.0.0/",
            "http://224.0.0.1/",
            "http://localhost/admin",
        ):
            with self.subTest(bad_url=bad_url):
                self.assertFalse(io_utils.validate_public_url(bad_url)[0])
        self.assertTrue(io_utils.validate_public_url("https://public.example/post", resolver=lambda _h, _p: ["93.184.216.34"])[0])

        # Too many redirect hops (>5) aborts cleanly
        sess_loop = MagicMock()
        sess_loop.get.return_value = MagicMock(status_code=302, headers={"Location": "https://public.example/next"})
        with patch.object(io_utils.socket, "getaddrinfo", return_value=[_dns_record("93.184.216.34")]), patch.object(
            io_utils, "get_thread_session", return_value=sess_loop
        ):
            self.assertEqual(io_utils.fetch_public_article_text("https://public.example/start"), "")
        self.assertEqual(sess_loop.get.call_count, 6)

        # JSON-LD articleBody extraction works cleanly
        ld_body = "JSON-LD technical benchmark analysis across H100 clusters. " * 4
        ld_html = f'<html><head><script type="application/ld+json">{{"articleBody": "{ld_body}"}}</script></head><body></body></html>'
        sess_ld = MagicMock()
        ld_bytes = ld_html.encode("utf-8")
        ld_resp = MagicMock(status_code=200, headers={"Content-Type": "text/html"}, encoding="utf-8", content=ld_bytes)
        ld_resp.iter_content.return_value = iter([ld_bytes])
        sess_ld.get.return_value = ld_resp
        with patch.object(io_utils.socket, "getaddrinfo", return_value=[_dns_record("93.184.216.34")]), patch.object(
            io_utils, "get_thread_session", return_value=sess_ld
        ):
            self.assertIn("H100 clusters", io_utils.fetch_public_article_text("https://public.example/ld", min_chars=80))

    def test_load_config_merges_defaults_and_prompt_override_beats_repo(self) -> None:
        from builder_brief import config

        defaults = config.default_config()
        self.assertEqual(defaults["version"], 1)
        self.assertEqual(defaults["podcast"]["per_channel_cap"], 5)
        self.assertEqual(defaults["x"]["list_id"], "2122626655709729074")
        self.assertTrue(config.CENTRAL_FEED_BASE.startswith("https://raw.githubusercontent.com/"))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            user_dir = root / "user_home"
            repo_root = root / "repo"
            (user_dir / "prompts").mkdir(parents=True)
            (repo_root / "prompts").mkdir(parents=True)

            # Partial user config merges cleanly with defaults
            (user_dir / "config.json").write_text(
                json.dumps({"language": "bilingual", "x": {"frequency": "weekly", "window_hours": 168}}),
                encoding="utf-8",
            )
            merged = config.load_config(user_dir)
            self.assertEqual(merged["language"], "bilingual")
            self.assertEqual(merged["x"]["frequency"], "weekly")
            self.assertEqual(merged["x"]["window_hours"], 168)
            self.assertEqual(merged["x"]["list_id"], "2122626655709729074")
            self.assertEqual(merged["x"]["per_account_cap"], 2)
            self.assertEqual(merged["podcast"]["per_channel_cap"], 5)

            # User prompt overrides repo prompt, while non-overridden prompt loads from repo
            (repo_root / "prompts" / "x-digest.md").write_text("# Repo X Prompt\n", encoding="utf-8")
            (repo_root / "prompts" / "translate.md").write_text("# Repo Translate\n", encoding="utf-8")
            (user_dir / "prompts" / "x-digest.md").write_text("# Custom User X Prompt\n", encoding="utf-8")

            self.assertEqual(
                config.resolve_prompt("x-digest", user_dir=user_dir, repo_root=repo_root),
                "# Custom User X Prompt\n",
            )
            self.assertEqual(
                config.resolve_prompt("translate", user_dir=user_dir, repo_root=repo_root),
                "# Repo Translate\n",
            )
            prompts = config.load_prompts(["x-digest", "translate"], user_dir=user_dir, repo_root=repo_root)
            self.assertEqual(
                prompts,
                {"x-digest": "# Custom User X Prompt\n", "translate": "# Repo Translate\n"},
            )

            # .env loads missing vars cleanly and never clobbers explicit os.environ
            (user_dir / ".env").write_text(
                "# comment\n"
                "export TWITTERAPI_IO_KEY='from_dotenv'\n"
                'YOUTUBE_DATA_API_KEY="yt_from_dotenv"\n'
                "EMPTY_VAR=\n",
                encoding="utf-8",
            )
            parsed = config.load_env_file(user_dir / ".env")
            self.assertEqual(parsed["TWITTERAPI_IO_KEY"], "from_dotenv")
            self.assertEqual(parsed["YOUTUBE_DATA_API_KEY"], "yt_from_dotenv")

            with patch.dict(os.environ, {"TWITTERAPI_IO_KEY": "explicit_env_value"}, clear=True):
                config.apply_user_env(user_dir)
                self.assertEqual(os.environ["TWITTERAPI_IO_KEY"], "explicit_env_value")
                self.assertEqual(os.environ["YOUTUBE_DATA_API_KEY"], "yt_from_dotenv")
                self.assertNotIn("EMPTY_VAR", os.environ)

            # save_config roundtrip and invalid JSON guard
            merged["language"] = "zh"
            saved_path = config.save_config(merged, user_dir)
            self.assertEqual(saved_path, user_dir / "config.json")
            self.assertEqual(config.load_config(user_dir)["language"], "zh")

            (user_dir / "config.json").write_text("{broken json", encoding="utf-8")
            with self.assertRaises(ValueError):
                config.load_config(user_dir)

            # Repo starter-sources.json loads cleanly
            starter = config.load_starter_sources()
            self.assertEqual(starter["x"]["list_id"], "2122626655709729074")
            self.assertEqual(len(starter["youtube_channels"]), 16)

            # importlib.resources fallback when repo checkout root is absent (wheel / zip archive)
            # Enforce Python 3.9/3.10 single-argument Traversable.joinpath(child) semantics.
            class _StrictSingleArgTraversable:
                def __init__(self, target: Path) -> None:
                    self._target = target

                def joinpath(self, child: str) -> "_StrictSingleArgTraversable":
                    return _StrictSingleArgTraversable(self._target / child)

                def is_file(self) -> bool:
                    return self._target.is_file()

                def read_text(self, encoding: str = "utf-8") -> str:
                    return self._target.read_text(encoding=encoding)

            wheel_pkg = root / "site_packages" / "builder_brief"
            (wheel_pkg / "config").mkdir(parents=True)
            (wheel_pkg / "prompts").mkdir(parents=True)
            (wheel_pkg / "config" / "starter-sources.json").write_text(
                json.dumps({"version": 1, "x": {"list_id": "wheel_list"}, "youtube_channels": []}),
                encoding="utf-8",
            )
            (wheel_pkg / "prompts" / "podcast-weekly.md").write_text("# Wheel Prompt\n", encoding="utf-8")

            with patch.object(config, "_default_repo_root", return_value=root / "missing_repo"), patch.object(
                config.resources, "files", return_value=_StrictSingleArgTraversable(wheel_pkg)
            ):
                self.assertEqual(config.load_starter_sources()["x"]["list_id"], "wheel_list")
                self.assertEqual(config.resolve_prompt("podcast-weekly", user_dir=user_dir), "# Wheel Prompt\n")

            zip_buf = io.BytesIO()
            with zipfile.ZipFile(zip_buf, "w") as zf:
                zf.writestr(
                    "builder_brief/config/starter-sources.json",
                    json.dumps({"version": 1, "x": {"list_id": "zip_list"}, "youtube_channels": []}),
                )
                zf.writestr("builder_brief/prompts/podcast-weekly.md", "# Zip Prompt\n")
            zip_buf.seek(0)
            with zipfile.ZipFile(zip_buf, "r") as zf:
                zip_root = zipfile.Path(zf, "builder_brief/")
                with patch.object(config, "_default_repo_root", return_value=root / "missing_repo"), patch.object(
                    config.resources, "files", return_value=zip_root
                ):
                    self.assertEqual(config.load_starter_sources()["x"]["list_id"], "zip_list")
                    self.assertEqual(config.resolve_prompt("podcast-weekly", user_dir=user_dir), "# Zip Prompt\n")
                    with self.assertRaises(FileNotFoundError):
                        config.resolve_bundled_text("prompts", "missing.md")

    def test_get_thread_session_isolates_custom_headers_from_shared_session(self) -> None:
        from builder_brief import io_utils

        # Reset thread-local sessions cleanly for deterministic verification
        if hasattr(io_utils._THREAD_LOCAL, "sessions"):
            del io_utils._THREAD_LOCAL.sessions

        api_sess = io_utils.get_thread_session(
            headers={"X-API-Key": "secret_x_key", "Authorization": "Bearer secret_tok"}
        )
        self.assertEqual(api_sess.headers.get("X-API-Key"), "secret_x_key")
        self.assertEqual(api_sess.headers.get("Authorization"), "Bearer secret_tok")

        shared_a = io_utils.get_thread_session()
        shared_b = io_utils.get_thread_session()
        self.assertIs(shared_a, shared_b)
        self.assertIsNot(shared_a, api_sess)
        self.assertNotIn("X-API-Key", shared_a.headers)
        self.assertNotIn("Authorization", shared_a.headers)

        seen_headers: list[dict[str, str]] = []
        long_text = b"Public engineering blog body text for header isolation verification. " * 4
        fake_resp = requests.Response()
        fake_resp.status_code = 200
        fake_resp.headers["Content-Type"] = "text/plain; charset=utf-8"
        fake_resp._content = long_text
        fake_resp._content_consumed = True

        def _capture_send(_adapter, request, **_kwargs):
            seen_headers.append({k.lower(): v for k, v in request.headers.items()})
            return fake_resp

        with patch.object(
            io_utils.socket,
            "getaddrinfo",
            return_value=[(socket.AF_INET, socket.SOCK_STREAM, 0, "", ("93.184.216.34", 443))],
        ), patch.object(io_utils._DeadlineAdapter, "send", _capture_send):
            text = io_utils.fetch_public_article_text("https://public.example/article", min_chars=50)

        self.assertIn("header isolation verification", text)
        self.assertEqual(len(seen_headers), 1)
        self.assertNotIn("x-api-key", seen_headers[0])
        self.assertNotIn("authorization", seen_headers[0])

    def test_tz_helpers_and_parallel_map_preserve_order_and_budget(self) -> None:
        from builder_brief.io_utils import parallel_map, resolve_tz, tz_now, tz_today

        self.assertEqual(resolve_tz("UTC"), timezone.utc)
        self.assertEqual(resolve_tz("UTC+8"), timezone(timedelta(hours=8)))
        now_sh = tz_now("Asia/Shanghai")
        self.assertIsInstance(now_sh, datetime)
        self.assertIsNotNone(now_sh.tzinfo)
        self.assertRegex(tz_today("Asia/Shanghai"), r"^\d{4}-\d{2}-\d{2}$")

        errors: list[tuple[int, str]] = []
        out = parallel_map(
            lambda x: 10 // x,
            [2, 0, 5],
            max_workers=2,
            total_timeout=5.0,
            default=-1,
            on_error=lambda item, exc: errors.append((item, type(exc).__name__)),
        )
        self.assertEqual(out, [5, -1, 2])
        self.assertEqual(errors, [(0, "ZeroDivisionError")])


if __name__ == "__main__":
    unittest.main()
