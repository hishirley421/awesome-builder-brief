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
        sd_bearer = "15744|sd_pipe_secret_payload_98765"
        xv2_bearer = "AAAAAAAAAAAAAAAAAAAAAMLheAAAAAAA0%2BuSeid%2BULvsea4JtiGRiSDSJSI%3D1Zv7ttfk8LF81IUq16cHjhLTvJu4FA33AGWWjCpTnA"
        raw = (
            f"X-API-Key: my_secret_x_key_999 | "
            f"Authorization: Bearer {bearer_tok} | "
            f"Authorization: Bearer {sd_bearer} | "
            f"Bearer {xv2_bearer} | "
            f"proxy={proxy_url} | "
            f"https://www.googleapis.com/youtube/v3/videos?part=snippet&key=yt_secret_key&api_key=alt_secret_key&token=tok99 | "
            f"fallback={sk_tok} google={aiza_tok}"
        )

        masked = redact_secrets(raw)
        for leak in (
            "my_secret_x_key_999",
            bearer_tok,
            sd_bearer,
            "sd_pipe_secret_payload_98765",
            xv2_bearer,
            "1Zv7ttfk8LF81IUq16cHjhLTvJu4FA33AGWWjCpTnA",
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

    def test_redact_secret_values_strips_bearer_basic_and_raw_tokens(self) -> None:
        from builder_brief import io_utils

        self.assertIn("morning", io_utils._MANAGED_DIGEST_SUBDIRS)

        sk_tok = "sk-" + "unified_secret_1234567890"
        bearer_bare = "sd_bare_token_987654"
        basic_bare = "yt_basic_token_456789"
        raw_secret = "custom_raw_secret_112233"
        raw_text = (
            f"raw={raw_secret} | "
            f"auth1=Bearer {bearer_bare} bare1={bearer_bare} | "
            f"auth2=Basic {basic_bare} bare2={basic_bare} | "
            f"partial1=Bearerless_keep_suffix partial2=BasicAuth_keep_suffix | "
            f"short=abc xyz | "
            f"delegated={sk_tok}"
        )
        masked = io_utils.redact_secret_values(
            raw_text,
            raw_secret,
            f"Bearer {bearer_bare}",
            f"Basic {basic_bare}",
            "Bearerless_tok_999",
            "BasicAuth_tok_888",
            "abc",
            "Bearer xyz",
        )
        for leak in (raw_secret, bearer_bare, basic_bare, sk_tok):
            self.assertNotIn(leak, masked)
        self.assertIn("partial1=Bearerless_keep_suffix", masked)
        self.assertIn("partial2=BasicAuth_keep_suffix", masked)
        self.assertIn("short=abc xyz", masked)
        self.assertEqual(io_utils.redact_secret_values("", raw_secret), "")
        self.assertEqual(io_utils.redact_secret_values(None, raw_secret), "")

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
        html_bytes = f"<html><body><nav>Menu</nav><p>{long_para}</p></body></html>".encode()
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
                "export SOCIALDATA_API_KEY='from_dotenv'\n"
                'YOUTUBE_DATA_API_KEY="yt_from_dotenv"\n'
                "EMPTY_VAR=\n",
                encoding="utf-8",
            )
            parsed = config.load_env_file(user_dir / ".env")
            self.assertEqual(parsed["SOCIALDATA_API_KEY"], "from_dotenv")
            self.assertEqual(parsed["YOUTUBE_DATA_API_KEY"], "yt_from_dotenv")

            with patch.dict(os.environ, {"SOCIALDATA_API_KEY": "explicit_env_value"}, clear=True):
                config.apply_user_env(user_dir)
                self.assertEqual(os.environ["SOCIALDATA_API_KEY"], "explicit_env_value")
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
            self.assertEqual(len(starter["youtube_channels"]), 17)

            # importlib.resources fallback when repo checkout root is absent (wheel / zip archive)
            # Enforce Python 3.9/3.10 single-argument Traversable.joinpath(child) semantics.
            class _StrictSingleArgTraversable:
                def __init__(self, target: Path) -> None:
                    self._target = target

                def joinpath(self, child: str) -> _StrictSingleArgTraversable:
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

    def test_local_retention_prunes_expired_digests_and_transcript_cache_safely(self) -> None:
        from builder_brief import config, drafter, io_utils, x_fetcher, youtube_transcript

        self.assertEqual(config.resolve_retention_days(config.default_config()), 7)
        self.assertEqual(config.resolve_retention_days({"delivery": {"retention_days": 0}}), 0)
        self.assertEqual(config.resolve_retention_days({"delivery": {"retention_days": -3}}), 7)
        self.assertEqual(config.resolve_retention_days({"delivery": {"retention_days": True}}), 7)

        fixed_now = datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc)
        old_ts = (fixed_now - timedelta(days=9)).timestamp()
        fresh_ts = (fixed_now - timedelta(days=2)).timestamp()

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            u_dir = root / "user"
            x_dir = u_dir / "digests" / "x"
            pw_dir = u_dir / "digests" / "podcast-weekly"
            dn_dir = u_dir / "digests" / "podcast-deep-nav"
            custom_dir = u_dir / "digests" / "notes"
            cache_dir = u_dir / "cache" / "transcripts"
            for d in (x_dir, pw_dir, dn_dir, custom_dir, cache_dir):
                d.mkdir(parents=True, exist_ok=True)

            # Managed digest files: >7d should be pruned, <=7d kept, unrelated files untouched
            old_x = x_dir / "2026-12-14.md"
            edge_x = x_dir / "2026-12-15.md"
            fresh_x = x_dir / "2026-12-22.md"
            unrelated_in_x = x_dir / "my-scratch-notes.md"
            old_pw = pw_dir / "2026-W49.md"
            fresh_pw = pw_dir / "2026-W52.md"
            old_dn = dn_dir / "2026-12-10-dQw4w9WgXcQ.md"
            fresh_dn = dn_dir / "2026-12-20-dQw4w9WgXcQ.md"
            unrelated_subdir = custom_dir / "2026-01-01.md"
            for p in (old_x, edge_x, fresh_x, unrelated_in_x, old_pw, fresh_pw, old_dn, fresh_dn, unrelated_subdir):
                p.write_text("# test\n", encoding="utf-8")

            # Symlink inside managed dir must NEVER be followed or unlinked
            external_target = root / "keep_me.md"
            external_target.write_text("precious", encoding="utf-8")
            sym = x_dir / "2026-01-01.md"
            try:
                sym.symlink_to(external_target)
                has_symlink = True
            except OSError:
                has_symlink = False

            # Transcript cache files: >7d pruned by mtime, fresh kept, non-video-id json untouched
            old_tx = cache_dir / "AAAAAAAAAAA.json"
            fresh_tx = cache_dir / "BBBBBBBBBBB.json"
            other_json = cache_dir / "index.json"
            old_tx.write_text(
                json.dumps({"video_id": "AAAAAAAAAAA", "transcript": "old", "duration_seconds": 100}),
                encoding="utf-8",
            )
            fresh_tx.write_text(
                json.dumps({"video_id": "BBBBBBBBBBB", "transcript": "fresh", "duration_seconds": 100}),
                encoding="utf-8",
            )
            other_json.write_text("{}", encoding="utf-8")
            os.utime(old_tx, (old_ts, old_ts))
            os.utime(fresh_tx, (fresh_ts, fresh_ts))
            os.utime(other_json, (old_ts, old_ts))

            # retention_days=0 disables all pruning
            zero_res = io_utils.prune_user_local_artifacts(u_dir, retention_days=0, tz_name="UTC", now=fixed_now)
            self.assertEqual(zero_res, {"digests_pruned": 0, "transcripts_pruned": 0, "blogs_pruned": 0})
            self.assertTrue(old_x.exists())
            self.assertTrue(old_tx.exists())

            # retention_days=7 prunes expired managed digests and expired transcript copies only
            res = io_utils.prune_user_local_artifacts(u_dir, retention_days=7, tz_name="UTC", now=fixed_now)
            self.assertEqual(res, {"digests_pruned": 3, "transcripts_pruned": 1, "blogs_pruned": 0})

            self.assertFalse(old_x.exists())
            self.assertFalse(old_pw.exists())
            self.assertFalse(old_dn.exists())
            self.assertTrue(edge_x.exists())
            self.assertTrue(fresh_x.exists())
            self.assertTrue(unrelated_in_x.exists())
            self.assertTrue(fresh_pw.exists())
            self.assertTrue(fresh_dn.exists())
            self.assertTrue(unrelated_subdir.exists())
            if has_symlink:
                self.assertTrue(sym.is_symlink())
                self.assertTrue(external_target.exists())

            self.assertFalse(old_tx.exists())
            self.assertTrue(fresh_tx.exists())
            self.assertTrue(other_json.exists())

            # record_x_digest & dispatch_delivery_hook also enforce retention on write
            stale_archive = x_dir / "2020-01-01.md"
            stale_archive.write_text("stale", encoding="utf-8")
            rec = x_fetcher.record_x_digest(
                "### [Test](https://x.com/karpathy/status/1234567890)\nbody\n",
                u_dir / "state",
                tz_name="UTC",
                archive_dir=x_dir,
                retention_days=7,
            )
            self.assertFalse(stale_archive.exists())
            self.assertGreaterEqual(rec["archives_pruned"], 1)

            stale_hook_file = dn_dir / "2020-01-01-dQw4w9WgXcQ.md"
            stale_hook_file.write_text("stale", encoding="utf-8")
            cfg_local = config.default_config()
            cfg_local["delivery"]["mode"] = "local_file"
            cfg_local["delivery"]["retention_days"] = 7
            receipt = drafter.dispatch_delivery_hook(
                "# Deep Nav\n",
                cfg=cfg_local,
                kind="yt",
                target_id="dQw4w9WgXcQ",
                user_dir=u_dir,
            )
            self.assertFalse(stale_hook_file.exists())
            self.assertGreaterEqual(receipt["archives_pruned"], 1)

            # fetch_transcript purges stale >7d cached transcript before cache lookup
            stale_vid = "CCCCCCCCCCC"
            stale_cache = cache_dir / f"{stale_vid}.json"
            stale_cache.write_text(
                json.dumps({"video_id": stale_vid, "transcript": "stale body", "duration_seconds": 60}),
                encoding="utf-8",
            )
            ancient = (datetime.now(timezone.utc) - timedelta(days=10)).timestamp()
            os.utime(stale_cache, (ancient, ancient))
            with patch.object(
                youtube_transcript,
                "_fetch_from_free_source",
                return_value=([{"start": 0.0, "duration": 60.0, "text": "freshly fetched"}], "en", 1.0),
            ), patch.object(
                youtube_transcript,
                "fetch_watch_metadata",
                return_value={"title": "Fresh", "channel": "Ch", "duration_seconds": 60, "description": "", "chapters": []},
            ):
                fetched = youtube_transcript.fetch_transcript(
                    stale_vid,
                    cache_dir=cache_dir,
                    cache_retention_days=7,
                )
            self.assertFalse(fetched["cached"])
            self.assertIn("freshly fetched", fetched["transcript"])

    def test_local_retention_guards_symlinked_leaf_basename_collision_invalid_dates_and_iso_year_boundary(self) -> None:
        from builder_brief import config, io_utils

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            # 1. Symlinked leaf archive dir passed to prune_local_digests(leaf_subdir=True) is NEVER traversed
            real_ext_dir = root / "external_notes"
            real_ext_dir.mkdir()
            ext_file = real_ext_dir / "2020-01-01.md"
            ext_file.write_text("do not delete", encoding="utf-8")
            sym_leaf = root / "x"
            try:
                sym_leaf.symlink_to(real_ext_dir, target_is_directory=True)
                has_dir_symlink = True
            except OSError:
                has_dir_symlink = False
            if has_dir_symlink:
                self.assertEqual(io_utils.prune_local_digests(sym_leaf, retention_days=7, leaf_subdir=True), 0)
                self.assertTrue(ext_file.exists())

            # 2. Custom local_dir whose basename happens to be "x" only prunes managed x/ subdir, not root files
            custom_root = root / "notes" / "x"
            managed_child = custom_root / "x"
            managed_child.mkdir(parents=True)
            user_top_dated = custom_root / "2020-01-01.md"
            user_top_dated.write_text("user personal note", encoding="utf-8")
            managed_old = managed_child / "2020-01-01.md"
            managed_old.write_text("old brief", encoding="utf-8")
            invalid_date_file = managed_child / "2026-99-99.md"
            invalid_date_file.write_text("invalid date name", encoding="utf-8")
            old_ts = (datetime(2026, 12, 22, tzinfo=timezone.utc) - timedelta(days=30)).timestamp()
            os.utime(invalid_date_file, (old_ts, old_ts))

            cfg = config.default_config()
            cfg["delivery"]["local_dir"] = str(custom_root)
            cfg["delivery"]["retention_days"] = 7
            u_dir = root / "u"
            res = config.prune_configured_local_artifacts(
                cfg,
                user_dir=u_dir,
                now=datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc),
            )
            self.assertEqual(res["digests_pruned"], 1)
            self.assertFalse(managed_old.exists())
            self.assertTrue(user_top_dated.exists())
            self.assertTrue(invalid_date_file.exists())

            # 3. ISO-week rollover across year boundary (2025-W52 vs 2026-W01 on 2026-01-05)
            pw_dir = root / "rollover" / "podcast-weekly"
            pw_dir.mkdir(parents=True)
            w51 = pw_dir / "2025-W51.md"
            w52 = pw_dir / "2025-W52.md"
            w01 = pw_dir / "2026-W01.md"
            for p in (w51, w52, w01):
                p.write_text("# weekly\n", encoding="utf-8")
            pruned_roll = io_utils.prune_local_digests(
                root / "rollover",
                retention_days=7,
                tz_name="UTC",
                now=datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc),
            )
            # 2026-01-05 - 7d = 2025-12-29; 2025-W51 Sunday is 2025-12-21 (<), 2025-W52 Sunday is 2025-12-28 (<), 2026-W01 Sunday is 2026-01-04 (>=)
            self.assertEqual(pruned_roll, 2)
            self.assertFalse(w51.exists())
            self.assertFalse(w52.exists())
            self.assertTrue(w01.exists())

            # 4. Transcript cache pruning respects explicit caller `now` consistently
            hist_now = datetime(2025, 6, 15, 12, 0, tzinfo=timezone.utc)
            hist_cache = root / "hist_cache"
            hist_cache.mkdir()
            fresh_rel_hist = hist_cache / "DDDDDDDDDDD.json"
            old_rel_hist = hist_cache / "EEEEEEEEEEE.json"
            fresh_rel_hist.write_text("{}", encoding="utf-8")
            old_rel_hist.write_text("{}", encoding="utf-8")
            os.utime(fresh_rel_hist, ((hist_now - timedelta(days=3)).timestamp(), (hist_now - timedelta(days=3)).timestamp()))
            os.utime(old_rel_hist, ((hist_now - timedelta(days=10)).timestamp(), (hist_now - timedelta(days=10)).timestamp()))
            self.assertEqual(io_utils.prune_transcript_cache(hist_cache, retention_days=7, now=hist_now), 1)
            self.assertTrue(fresh_rel_hist.exists())
            self.assertFalse(old_rel_hist.exists())

    def test_prune_local_digests_includes_gh_hn_and_preserves_fresh_and_unrelated(self) -> None:
        from builder_brief import io_utils

        fixed_now = datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            digests_dir = Path(tmp) / "digests"
            x_dir = digests_dir / "x"
            bw_dir = digests_dir / "blog-weekly"
            gh_dir = digests_dir / "gh-hn"
            unrelated_dir = digests_dir / "custom-notes"
            for d in (x_dir, bw_dir, gh_dir, unrelated_dir):
                d.mkdir(parents=True, exist_ok=True)

            old_x = x_dir / "2026-12-10.md"
            old_bw = bw_dir / "2026-W49.md"
            old_gh = gh_dir / "2026-12-10.md"
            fresh_gh = gh_dir / "2026-12-21.md"
            unrelated_old = unrelated_dir / "2026-01-01.md"
            for p in (old_x, old_bw, old_gh, fresh_gh, unrelated_old):
                p.write_text("# digest\n", encoding="utf-8")

            pruned = io_utils.prune_local_digests(
                digests_dir,
                retention_days=7,
                leaf_subdir=False,
                now=fixed_now,
            )

            self.assertEqual(pruned, 3)
            self.assertFalse(old_x.exists())
            self.assertFalse(old_bw.exists())
            self.assertFalse(old_gh.exists())
            self.assertTrue(fresh_gh.exists())
            self.assertTrue(unrelated_old.exists())

    def test_set_config_value_add_channel_and_mute_channel_validation(self) -> None:
        from builder_brief import config

        with tempfile.TemporaryDirectory() as tmp:
            u_dir = Path(tmp) / "user"

            # Valid schema-checked updates across enums, bools, ints, HH:MM, nullable weekday, and X List URL
            cfg, val, saved = config.set_config_value("language", "ZH", user_dir=u_dir)
            self.assertEqual(val, "zh")
            self.assertEqual(saved, u_dir / "config.json")
            self.assertEqual(cfg["language"], "zh")

            cfg, val, _ = config.set_config_value("x.enabled", "false", user_dir=u_dir)
            self.assertIs(val, False)
            self.assertIs(cfg["x"]["enabled"], False)

            cfg, val, _ = config.set_config_value("x.list_id", "https://x.com/i/lists/9988776655?s=20", user_dir=u_dir)
            self.assertEqual(val, "9988776655")
            self.assertEqual(cfg["x"]["list_id"], "9988776655")

            cfg, val, _ = config.set_config_value("podcast.schedule_time", "10:00", user_dir=u_dir)
            self.assertEqual(val, "10:00")

            cfg, val, _ = config.set_config_value("podcast.weekly_day", "Saturday", user_dir=u_dir)
            self.assertEqual(val, "saturday")

            cfg, val, _ = config.set_config_value("podcast.weekly_day", "null", user_dir=u_dir)
            self.assertIsNone(val)

            cfg, val, _ = config.set_config_value("delivery.retention_days", "0", user_dir=u_dir)
            self.assertEqual(val, 0)

            snapshot_before = (u_dir / "config.json").read_text(encoding="utf-8")

            # Invalid keys/values must fail loudly without modifying config.json
            for bad_k, bad_v in (
                ("language", ""),
                ("language", "   "),
                ("language", "en\nzh"),
                ("x.enabled", "maybe"),
                ("x.schedule_time", "25:99"),
                ("podcast.weekly_day", "funday"),
                ("delivery.retention_days", "-1"),
                ("podcast.per_channel_cap", "0"),
                ("x.nonexistent_field", "1"),
            ):
                with self.subTest(bad_key=bad_k, bad_val=bad_v):
                    with self.assertRaises(ValueError):
                        config.set_config_value(bad_k, bad_v, user_dir=u_dir)

            self.assertEqual((u_dir / "config.json").read_text(encoding="utf-8"), snapshot_before)

            # add_custom_youtube_channel normalizes URL/handle, upserts cleanly, and unmutes
            cfg, muted_h, _ = config.set_channel_muted("@TestPod", muted=True, user_dir=u_dir)
            self.assertEqual(muted_h, "@TestPod")
            self.assertIn("@TestPod", cfg["podcast"]["disabled_starter_handles"])

            cfg, entry, _ = config.add_custom_youtube_channel(
                "https://www.youtube.com/@TestPod/videos",
                channel_id="UCTestPod00000000000001",
                name="Test Builder Pod",
                category="talk",
                weight=1.4,
                light_ai_filter=True,
                user_dir=u_dir,
            )
            self.assertEqual(entry["handle"], "@TestPod")
            self.assertEqual(entry["channel_id"], "UCTestPod00000000000001")
            self.assertTrue(entry["light_ai_filter"])
            self.assertEqual(len(cfg["podcast"]["custom_channels"]), 1)
            self.assertNotIn("@TestPod", cfg["podcast"]["disabled_starter_handles"])

            # Upsert replaces existing entry rather than duplicating
            cfg, entry2, _ = config.add_custom_youtube_channel(
                "@testpod",
                channel_id="UCTestPod00000000000001",
                name="Updated Pod",
                category="podcast",
                weight=1.2,
                user_dir=u_dir,
            )
            self.assertEqual(len(cfg["podcast"]["custom_channels"]), 1)
            self.assertEqual(entry2["name"], "Updated Pod")

            # Muting removes custom channel and records disabled handle; unmuting removes disabled handle
            cfg, _, _ = config.set_channel_muted("testpod", muted=True, user_dir=u_dir)
            self.assertEqual(cfg["podcast"]["custom_channels"], [])
            self.assertIn("@testpod", cfg["podcast"]["disabled_starter_handles"])

            cfg, _, _ = config.set_channel_muted("@TestPod", muted=False, user_dir=u_dir)
            self.assertEqual(cfg["podcast"]["disabled_starter_handles"], [])

            with self.assertRaises(ValueError):
                config.add_custom_youtube_channel("@bad", channel_id="UC1", category="invalid", user_dir=u_dir)
            with self.assertRaises(ValueError):
                config.add_custom_youtube_channel("@bad", channel_id="UC1", weight=0.0, user_dir=u_dir)

    def test_blog_config_defaults_legacy_v1_compat_set_add_and_mute(self) -> None:
        from builder_brief import config

        defaults = config.default_config()
        self.assertIn("blog", defaults)
        self.assertEqual(defaults["blog"]["enabled"], True)
        self.assertEqual(defaults["blog"]["mode"], "central_feed")
        self.assertEqual(defaults["blog"]["frequency"], "weekly")
        self.assertEqual(defaults["blog"]["schedule_time"], "10:00")
        self.assertEqual(defaults["blog"]["weekly_day"], "saturday")
        self.assertEqual(defaults["blog"]["window_days"], 7)
        self.assertEqual(defaults["blog"]["per_blog_cap"], 3)

        with tempfile.TemporaryDirectory() as tmp:
            u_dir = Path(tmp) / "user"
            u_dir.mkdir(parents=True)

            # Legacy v1.0.0 config.json lacking "blog" must merge defaults cleanly
            legacy_cfg = {k: v for k, v in defaults.items() if k != "blog"}
            legacy_cfg["language"] = "zh"
            (u_dir / "config.json").write_text(json.dumps(legacy_cfg), encoding="utf-8")
            loaded = config.load_config(u_dir)
            self.assertEqual(loaded["language"], "zh")
            self.assertEqual(loaded["blog"]["frequency"], "weekly")
            self.assertEqual(loaded["blog"]["per_blog_cap"], 3)

            # Schema-validated dot-path updates for blog.*
            cfg, val, _ = config.set_config_value("blog.frequency", "every_3_days", user_dir=u_dir)
            self.assertEqual(val, "every_3_days")
            self.assertEqual(cfg["blog"]["frequency"], "every_3_days")

            cfg, val, _ = config.set_config_value("blog.per_blog_cap", "5", user_dir=u_dir)
            self.assertEqual(val, 5)

            cfg, val, _ = config.set_config_value("blog.mode", "byok", user_dir=u_dir)
            self.assertEqual(val, "byok")

            cfg, val, _ = config.set_config_value("blog.window_days", "14", user_dir=u_dir)
            self.assertEqual(val, 14)

            for bad_k, bad_v in (
                ("blog.frequency", "hourly"),
                ("blog.mode", "invalid"),
                ("blog.per_blog_cap", "0"),
                ("blog.window_days", "0"),
                ("blog.schedule_time", "99:00"),
                ("blog.weekly_day", "funday"),
            ):
                with self.subTest(bad_k=bad_k, bad_v=bad_v):
                    with self.assertRaises(ValueError):
                        config.set_config_value(bad_k, bad_v, user_dir=u_dir)

            # Offline-first add_custom_blog derives clean id/name/site_url and unmutes prior mute
            cfg, muted_id, _ = config.set_blog_muted("borischerny", muted=True, user_dir=u_dir)
            self.assertEqual(muted_id, "borischerny")
            self.assertIn("borischerny", cfg["blog"]["disabled_starter_ids"])

            cfg, entry, _ = config.add_custom_blog(
                "https://borischerny.com/feed.xml",
                user_dir=u_dir,
            )
            self.assertEqual(entry["id"], "borischerny")
            self.assertEqual(entry["feed_url"], "https://borischerny.com/feed.xml")
            self.assertEqual(entry["site_url"], "https://borischerny.com/")
            self.assertEqual(entry["category"], "builder")
            self.assertNotIn("borischerny", cfg["blog"]["disabled_starter_ids"])

            # Upsert updates existing custom blog instead of duplicating
            cfg, entry2, _ = config.add_custom_blog(
                "https://borischerny.com/feed.xml",
                name="Boris Cherny Blog",
                category="lab",
                blog_id="borischerny",
                user_dir=u_dir,
            )
            self.assertEqual(len(cfg["blog"]["custom_blogs"]), 1)
            self.assertEqual(entry2["name"], "Boris Cherny Blog")
            self.assertEqual(entry2["category"], "lab")

            # Muting removes custom blog and adds to disabled_starter_ids; unmuting reverses
            cfg, _, _ = config.set_blog_muted("borischerny", muted=True, user_dir=u_dir)
            self.assertEqual(cfg["blog"]["custom_blogs"], [])
            self.assertIn("borischerny", cfg["blog"]["disabled_starter_ids"])

            cfg, _, _ = config.set_blog_muted("borischerny", muted=False, user_dir=u_dir)
            self.assertEqual(cfg["blog"]["disabled_starter_ids"], [])

            with self.assertRaises(ValueError):
                config.add_custom_blog("ftp://bad.example/feed.xml", user_dir=u_dir)
            with self.assertRaises(ValueError):
                config.add_custom_blog("https://good.example/feed.xml", category="invalid", user_dir=u_dir)

            # Updating blog.frequency syncs blog.window_days cleanly while allowing explicit override after
            cfg_daily, _, _ = config.set_config_value("blog.frequency", "daily", user_dir=u_dir)
            self.assertEqual(cfg_daily["blog"]["window_days"], 1)
            cfg_3d, _, _ = config.set_config_value("blog.frequency", "every_3_days", user_dir=u_dir)
            self.assertEqual(cfg_3d["blog"]["window_days"], 3)
            cfg_custom_win, _, _ = config.set_config_value("blog.window_days", "14", user_dir=u_dir)
            self.assertEqual(cfg_custom_win["blog"]["window_days"], 14)

    def test_fetch_public_article_text_prefers_longer_paragraphs_over_short_jsonld_teaser(self) -> None:
        from builder_brief import io_utils

        short_teaser = "Short teaser text inside JSON-LD articleBody exceeding 180 characters. " * 4
        long_paragraphs = "".join(
            f"<p>Full engineering paragraph #{i} with concrete architecture benchmarks and profiling data.</p>"
            for i in range(40)
        )
        html_doc = (
            '<html><head><script type="application/ld+json">'
            + json.dumps({"@type": "Article", "articleBody": short_teaser})
            + "</script></head><body><article>"
            + long_paragraphs
            + "</article></body></html>"
        ).encode("utf-8")

        resp = MagicMock()
        resp.status_code = 200
        resp.headers = {"Content-Type": "text/html; charset=utf-8"}
        resp.encoding = "utf-8"
        resp.iter_content.return_value = [html_doc]
        resp.close = MagicMock()

        sess = MagicMock()
        sess.get.return_value = resp

        with patch("builder_brief.io_utils.validate_public_url", return_value=(True, "")), patch(
            "builder_brief.io_utils.get_thread_session", return_value=sess
        ):
            text = io_utils.fetch_public_article_text("https://example.com/post")

        self.assertGreater(len(text), 2000)
        self.assertIn("Full engineering paragraph #39", text)

    def test_config_language_allows_any_nonempty_and_bilingual_pair(self) -> None:
        from builder_brief import config

        with tempfile.TemporaryDirectory() as tmp:
            u_dir = Path(tmp) / "user"
            for valid_lang in (
                "en",
                "zh",
                "bilingual",
                "zh-TW",
                "ja",
                "fr",
                "fa",
                "bilingual:fr",
                "bilingual:ja",
                "bilingual:fa",
                "bilingual:zh-TW",
            ):
                with self.subTest(valid_lang=valid_lang):
                    cfg, val, _ = config.set_config_value("language", f"  {valid_lang}  ", user_dir=u_dir)
                    self.assertEqual(val, valid_lang)
                    self.assertEqual(cfg["language"], valid_lang)

            for bad_lang in ("", "   ", "bilingual:", "bilingual:   ", "en\nzh", "en\tzh", "en\rzh", "en\x7fzh", "a" * 65):
                with self.subTest(bad_lang=bad_lang):
                    with self.assertRaises(ValueError):
                        config.set_config_value("language", bad_lang, user_dir=u_dir)

    def test_delete_source_by_url_removes_custom_and_disables_starter_youtube(self) -> None:
        from builder_brief import config

        with tempfile.TemporaryDirectory() as tmp:
            u_dir = Path(tmp) / "user"

            # Custom YouTube channel add -> delete removes from custom_channels
            config.add_custom_youtube_channel(
                "https://www.youtube.com/@CustomPod",
                channel_id="UCCustomPod000000000001",
                name="Custom Pod",
                user_dir=u_dir,
            )
            cfg, res, _ = config.delete_source_by_url("https://www.youtube.com/@CustomPod", user_dir=u_dir)
            self.assertEqual(res["kind"], "youtube")
            self.assertTrue(res["removed_custom"])
            self.assertFalse(res["disabled_starter"])
            self.assertEqual(cfg["podcast"]["custom_channels"], [])
            self.assertEqual(cfg["podcast"]["disabled_starter_handles"], [])

            # Starter YouTube channel deleted by @handle URL disables starter handle
            cfg, res_starter, _ = config.delete_source_by_url("https://www.youtube.com/@DwarkeshPatel", user_dir=u_dir)
            self.assertEqual(res_starter["kind"], "youtube")
            self.assertTrue(res_starter["disabled_starter"])
            disabled_lower = [h.lstrip("@").lower() for h in cfg["podcast"]["disabled_starter_handles"]]
            self.assertIn("dwarkeshpatel", disabled_lower)

            # Re-adding via add_custom_youtube_channel restores (removes from disabled_starter_handles)
            cfg, _, _ = config.add_custom_youtube_channel(
                "https://www.youtube.com/@DwarkeshPatel",
                channel_id="UCXl4i9dYBrFOabk0xGmbkRA",
                name="Dwarkesh Patel",
                user_dir=u_dir,
            )
            disabled_after = [h.lstrip("@").lower() for h in cfg["podcast"]["disabled_starter_handles"]]
            self.assertNotIn("dwarkeshpatel", disabled_after)

            # Starter YouTube channel deleted by /channel/UC... URL also disables starter handle
            cfg, res_uc, _ = config.delete_source_by_url(
                "https://www.youtube.com/channel/UCXl4i9dYBrFOabk0xGmbkRA",
                user_dir=u_dir,
            )
            self.assertEqual(res_uc["kind"], "youtube")
            self.assertTrue(res_uc["disabled_starter"])
            self.assertIn(
                "dwarkeshpatel",
                [h.lstrip("@").lower() for h in cfg["podcast"]["disabled_starter_handles"]],
            )

    def test_delete_source_by_url_matches_blog_feed_url_and_site_url_and_readd_restores(self) -> None:
        from builder_brief import config

        with tempfile.TemporaryDirectory() as tmp:
            u_dir = Path(tmp) / "user"

            # Starter blog deleted via homepage URL without knowing internal slug
            cfg, res_home, _ = config.delete_source_by_url("https://simonwillison.net", user_dir=u_dir)
            self.assertEqual(res_home["kind"], "blog")
            self.assertTrue(res_home["disabled_starter"])
            self.assertIn("simonwillison", cfg["blog"]["disabled_starter_ids"])

            # www. + trailing slash variant is idempotent (no duplicate entries)
            cfg, res_www, _ = config.delete_source_by_url("https://www.simonwillison.net/", user_dir=u_dir)
            self.assertTrue(res_www["disabled_starter"])
            self.assertEqual(cfg["blog"]["disabled_starter_ids"].count("simonwillison"), 1)

            # Re-adding via feed URL restores starter blog cleanly
            cfg, _, _ = config.add_custom_blog("https://simonwillison.net/atom/everything/", user_dir=u_dir)
            self.assertNotIn("simonwillison", cfg["blog"]["disabled_starter_ids"])

            # Custom blog add -> delete by feed URL or site URL leaves disabled_starter_ids clean
            u_dir_custom = Path(tmp) / "user_custom"
            config.add_custom_blog("https://example.org/feed.xml", user_dir=u_dir_custom)
            cfg, res_custom, _ = config.delete_source_by_url("https://example.org/", user_dir=u_dir_custom)
            self.assertEqual(res_custom["kind"], "blog")
            self.assertTrue(res_custom["removed_custom"])
            self.assertFalse(res_custom["disabled_starter"])
            self.assertEqual(cfg["blog"]["custom_blogs"], [])
            self.assertEqual(cfg["blog"]["disabled_starter_ids"], [])

            # Unknown URL raises ValueError mentioning "No configured or starter source matched"
            with self.assertRaisesRegex(ValueError, "No configured or starter source matched"):
                config.delete_source_by_url("https://does-not-exist.invalid/rss.xml", user_dir=u_dir)

            # Bare non-URL blog ID raises ValueError expecting http(s):// URL or YouTube URL/@handle
            with self.assertRaisesRegex(ValueError, "URL"):
                config.delete_source_by_url("huggingface", user_dir=u_dir)

    def test_starter_delete_then_readd_restores_without_duplicating_or_breaking_rss_or_byok(self) -> None:
        import contextlib

        from builder_brief import cli, config

        with tempfile.TemporaryDirectory() as tmp:
            u_dir = Path(tmp) / "user"

            # 1. Starter blog deleted by homepage URL -> re-added by homepage URL restores starter without breaking RSS
            config.delete_source_by_url("https://simonwillison.net", user_dir=u_dir)
            cfg, restored_sw, _ = config.add_custom_blog("https://simonwillison.net", user_dir=u_dir)
            self.assertNotIn("simonwillison", cfg["blog"]["disabled_starter_ids"])
            self.assertEqual(cfg["blog"]["custom_blogs"], [])
            self.assertEqual(restored_sw["feed_url"], "https://simonwillison.net/atom/entries/")

            # 2. Starter blog with differing derived slug (mitchellhashimoto vs mitchellh) does NOT duplicate on re-add
            config.delete_source_by_url("https://mitchellh.com/feed.xml", user_dir=u_dir)
            self.assertIn("mitchellhashimoto", config.load_config(u_dir)["blog"]["disabled_starter_ids"])
            cfg, restored_mh, _ = config.add_custom_blog("https://mitchellh.com/feed.xml", user_dir=u_dir)
            self.assertNotIn("mitchellhashimoto", cfg["blog"]["disabled_starter_ids"])
            self.assertEqual(cfg["blog"]["custom_blogs"], [])
            self.assertEqual(restored_mh["id"], "mitchellhashimoto")

            # 3. Overriding a starter blog with an alternate feed URL reuses starter id (no duplicate polling)
            cfg, alt_sw, _ = config.add_custom_blog("https://simonwillison.net/atom/everything/", user_dir=u_dir)
            self.assertEqual(alt_sw["id"], "simonwillison")
            self.assertEqual(len(cfg["blog"]["custom_blogs"]), 1)

            # 4. Starter YouTube channel deleted -> re-added via CLI restores starter without flipping to BYOK
            config.delete_source_by_url("https://www.youtube.com/@AndrejKarpathy", user_dir=u_dir)
            self.assertIn(
                "andrejkarpathy",
                [h.lstrip("@").lower() for h in config.load_config(u_dir)["podcast"]["disabled_starter_handles"]],
            )
            out_yt = io.StringIO()
            with contextlib.redirect_stdout(out_yt):
                rc_yt = cli.main(["source", "add", "https://www.youtube.com/@AndrejKarpathy", "--user-dir", str(u_dir)])
            self.assertEqual(rc_yt, 0)
            cfg_yt = config.load_config(u_dir)
            self.assertEqual(cfg_yt["podcast"]["disabled_starter_handles"], [])
            self.assertEqual(cfg_yt["podcast"]["custom_channels"], [])

            # 5. Starter YouTube /channel/UC... URL round-trips cleanly on delete -> add
            uc_url = "https://www.youtube.com/channel/UCXl4i9dYBrFOabk0xGmbkRA"
            config.delete_source_by_url(uc_url, user_dir=u_dir)
            out_uc = io.StringIO()
            with contextlib.redirect_stdout(out_uc):
                rc_uc = cli.main(["source", "add", uc_url, "--user-dir", str(u_dir)])
            self.assertEqual(rc_uc, 0)
            cfg_uc = config.load_config(u_dir)
            self.assertEqual(cfg_uc["podcast"]["disabled_starter_handles"], [])
            self.assertEqual(cfg_uc["podcast"]["custom_channels"], [])

    def test_bounded_retry_scoped_to_opt_in_sessions_and_fails_fast_on_large_retry_after(self) -> None:
        import time

        from builder_brief import io_utils

        # Default shared session must NOT retry 429 or read timeouts (prevents stacking on x_providers/gh_hn)
        default_sess = io_utils.get_thread_session()
        default_retry = default_sess.get_adapter("https://example.com").max_retries
        self.assertNotIn(429, default_retry.status_forcelist)
        self.assertEqual(default_retry.read, 0)

        # Opt-in blog/article session gets _BoundedRetry with 429 + read=1 + max_retry_after=5.0
        blog_sess = io_utils.get_thread_session(retry_429=True, read_retries=1)
        self.assertIsNot(blog_sess, default_sess)
        blog_retry = blog_sess.get_adapter("https://example.com").max_retries
        self.assertIsInstance(blog_retry, io_utils._BoundedRetry)
        self.assertIn(429, blog_retry.status_forcelist)
        self.assertEqual(blog_retry.read, 1)
        self.assertTrue(blog_retry.respect_retry_after_header)
        self.assertEqual(blog_retry.max_retry_after, 5.0)
        # Ensure new() preserves max_retry_after across urllib3 increment() clones
        cloned = blog_retry.new(total=1)
        self.assertIsInstance(cloned, io_utils._BoundedRetry)
        self.assertEqual(cloned.max_retry_after, 5.0)

        # Large Retry-After (900s) fails fast via increment() raising MaxRetryError (urllib3 returns 429 without sleeping)
        from urllib3.exceptions import MaxRetryError

        resp_900 = MagicMock()
        resp_900.status = 429
        resp_900.headers = {"Retry-After": "900"}
        with patch("time.sleep") as sleep_mock:
            with self.assertRaises(MaxRetryError):
                blog_retry.increment(method="GET", url="https://example.com/feed.xml", response=resp_900)
            self.assertFalse(blog_retry.sleep_for_retry(resp_900))
            sleep_mock.assert_not_called()

        # Reasonable Retry-After (1s) increments cleanly and sleeps <= 1s when within worker deadline
        resp_1 = MagicMock()
        resp_1.status = 429
        resp_1.headers = {"Retry-After": "1"}
        next_retry = blog_retry.increment(method="GET", url="https://example.com/feed.xml", response=resp_1)
        self.assertIsInstance(next_retry, io_utils._BoundedRetry)
        with patch("time.sleep") as sleep_mock:
            self.assertTrue(next_retry.sleep_for_retry(resp_1))
            sleep_mock.assert_called_once()
            self.assertLessEqual(sleep_mock.call_args[0][0], 1.0)

        # Retry-After exceeding remaining worker deadline must fail fast via MaxRetryError without sleeping
        io_utils._THREAD_LOCAL.deadline = time.monotonic() + 0.2
        try:
            resp_3 = MagicMock()
            resp_3.status = 429
            resp_3.headers = {"Retry-After": "3"}
            with patch("time.sleep") as sleep_mock:
                with self.assertRaises(MaxRetryError):
                    blog_retry.increment(method="GET", url="https://example.com/feed.xml", response=resp_3)
                self.assertFalse(blog_retry.sleep_for_retry(resp_3))
                sleep_mock.assert_not_called()
        finally:
            if hasattr(io_utils._THREAD_LOCAL, "deadline"):
                del io_utils._THREAD_LOCAL.deadline

    def test_fetch_public_article_text_extracts_headings_lists_tables_and_capped_code_ignoring_chrome(self) -> None:
        from builder_brief import io_utils

        giant_code = "\n".join(f"line_{i} = compute_kernel_tile(block_idx={i}, tile_size=128)" for i in range(40))
        self.assertGreater(len(giant_code), 1500)
        rich_html = (
            "<html><head><title>Test</title><style>.x{color:red}</style>"
            "<script>var secretNav = 'skip script text';</script></head><body>"
            "<nav><a href='/home'>Top Navigation Chrome</a></nav>"
            "<article>"
            "<h2>KV Cache Quantization</h2>"
            "<p>Production benchmarks from <a href='https://vllm.ai/blog/fp8'>vLLM FP8 notes</a> cut memory bandwidth in half.</p>"
            "<ul>"
            "<li>FP8 KV cache reduces HBM footprint by 48 percent at 64k context.</li>"
            "<li>Latency p99 drops from 140ms to 82ms on H100 nodes.</li>"
            "</ul>"
            "<blockquote>Quantization drift appears first on needle-in-a-haystack retrieval tasks.</blockquote>"
            "<table><tr><th>Precision</th><th>Throughput</th></tr><tr><td>BF16</td><td>1120 tok/s</td></tr><tr><td>FP8</td><td>1890 tok/s</td></tr></table>"
            f"<pre><code>{giant_code}</code></pre>"
            "</article>"
            "<footer>Copyright 2026 Footer Chrome Text</footer>"
            "</body></html>"
        ).encode("utf-8")

        sess = MagicMock()
        resp = MagicMock(
            status_code=200,
            headers={"Content-Type": "text/html; charset=utf-8"},
            encoding="utf-8",
            content=rich_html,
        )
        resp.iter_content.return_value = iter([rich_html])
        sess.get.return_value = resp

        with patch.object(
            io_utils.socket,
            "getaddrinfo",
            return_value=[(socket.AF_INET, socket.SOCK_STREAM, 0, "", ("93.184.216.34", 443))],
        ), patch.object(io_utils, "get_thread_session", return_value=sess) as sess_spy:
            extracted = io_utils.fetch_public_article_text("https://public.example/kv-fp8", min_chars=100, max_chars=12000)

        # fetch_public_article_text must opt into retry_429=True, read_retries=1
        sess_spy.assert_called_with(retry_429=True, read_retries=1)
        self.assertNotIn("Top Navigation Chrome", extracted)
        self.assertNotIn("Footer Chrome Text", extracted)
        self.assertNotIn("skip script text", extracted)
        self.assertIn("KV Cache Quantization", extracted)
        self.assertIn("[vLLM FP8 notes](https://vllm.ai/blog/fp8)", extracted)
        self.assertIn("FP8 KV cache reduces HBM footprint", extracted)
        self.assertIn("Quantization drift appears first", extracted)
        self.assertIn("1890 tok/s", extracted)
        self.assertIn("line_0 = compute_kernel_tile", extracted)
        self.assertNotIn("line_39 = compute_kernel_tile", extracted)

        # Sparse CSR page with full JSON-LD articleBody still falls back to JSON-LD
        jsonld_body = "Full JSON-LD articleBody prose explaining speculative decoding speedups in detail. " * 10
        csr_html = (
            '<html><head><script type="application/ld+json">'
            + json.dumps({"@type": "Article", "articleBody": jsonld_body})
            + '</script></head><body><div id="root">Loading...</div></body></html>'
        ).encode("utf-8")
        resp2 = MagicMock(
            status_code=200,
            headers={"Content-Type": "text/html; charset=utf-8"},
            encoding="utf-8",
            content=csr_html,
        )
        resp2.iter_content.return_value = iter([csr_html])
        sess.get.return_value = resp2
        with patch.object(
            io_utils.socket,
            "getaddrinfo",
            return_value=[(socket.AF_INET, socket.SOCK_STREAM, 0, "", ("93.184.216.34", 443))],
        ), patch.object(io_utils, "get_thread_session", return_value=sess):
            csr_extracted = io_utils.fetch_public_article_text("https://public.example/csr-post", min_chars=100)
        self.assertIn("speculative decoding speedups", csr_extracted)

    def test_structured_html_handles_html5_omitted_closing_tags_and_nested_li_blockquote_p(self) -> None:
        from builder_brief import io_utils

        # 1. Valid HTML5 with omitted </p>, </li>, </td>, </tr>
        html5_omitted = (
            "<html><body><article>"
            "<h2>Architecture Notes</h2>"
            "<p>First paragraph explaining lock-free ring buffers in production serving."
            "<p>Second paragraph detailing tail latency reductions across multi-node clusters."
            "<ul>"
            "<li>Zero-copy IPC cuts serialization overhead."
            "<li>Batch coalescing keeps GPU occupancy above ninety percent."
            "</ul>"
            "<table>"
            "<tr><th>Mode<th>Latency"
            "<tr><td>Sync<td>42ms"
            "<tr><td>Async<td>14ms"
            "</table>"
            "</article></body></html>"
        )
        out_html5 = io_utils._extract_article_structured_html(html5_omitted, base_url="https://blog.example/ring")
        self.assertIn("First paragraph explaining lock-free ring buffers", out_html5)
        self.assertIn("Second paragraph detailing tail latency reductions", out_html5)
        self.assertIn("- Zero-copy IPC cuts serialization overhead.", out_html5)
        self.assertIn("- Batch coalescing keeps GPU occupancy", out_html5)
        self.assertIn("Async | 14ms", out_html5)

        # 2. Markdown-generated loose lists <li><p>...</p></li> and <blockquote><p>...</p></blockquote>
        md_nested = (
            "<html><body><article>"
            "<p>Intro paragraph about compiler optimization passes for neural kernels in depth.</p>"
            "<ul>"
            "<li><p>Short bullet 18ch</p></li>"
            "<li><p>Second bullet with <a href='https://llvm.org/docs'>LLVM docs</a> link.</p></li>"
            "</ul>"
            "<blockquote><p>Measure memory bandwidth before tuning matmul tile dimensions.</p></blockquote>"
            "</article></body></html>"
        )
        out_md = io_utils._extract_article_structured_html(md_nested, base_url="https://blog.example/compiler")
        self.assertIn("- Short bullet 18ch", out_md)
        self.assertIn("- Second bullet with [LLVM docs](https://llvm.org/docs) link.", out_md)
        self.assertIn("Measure memory bandwidth before tuning matmul tile dimensions.", out_md)

    def test_bounded_retry_handles_non_integer_and_malformed_retry_after(self) -> None:
        from urllib3.exceptions import MaxRetryError

        from builder_brief import io_utils

        retry = io_utils._BoundedRetry(
            total=2,
            connect=2,
            read=1,
            backoff_factor=0.5,
            status_forcelist=(429, 502, 503, 504),
            respect_retry_after_header=True,
            allowed_methods=frozenset(["GET", "HEAD"]),
            raise_on_status=False,
            max_retry_after=5.0,
        )

        # Float Retry-After within bound (1.5s) must not crash with InvalidHeader
        resp_float_ok = MagicMock(status=429, headers={"Retry-After": "1.5"})
        next_r = retry.increment(method="GET", url="https://example.com/feed.xml", response=resp_float_ok)
        self.assertIsInstance(next_r, io_utils._BoundedRetry)
        with patch("time.sleep") as sleep_mock:
            self.assertTrue(next_r.sleep_for_retry(resp_float_ok))
            sleep_mock.assert_called_once_with(1.5)

        # Float Retry-After exceeding bound (12.5s) must fail fast via MaxRetryError
        resp_float_big = MagicMock(status=429, headers={"Retry-After": "12.5"})
        with self.assertRaises(MaxRetryError):
            retry.increment(method="GET", url="https://example.com/feed.xml", response=resp_float_big)

        # Garbage Retry-After must not raise InvalidHeader; falls back cleanly to backoff
        resp_garbage = MagicMock(status=429, headers={"Retry-After": "soon-ish"})
        next_g = retry.increment(method="GET", url="https://example.com/feed.xml", response=resp_garbage)
        self.assertIsInstance(next_g, io_utils._BoundedRetry)
        with patch("time.sleep") as sleep_mock:
            self.assertFalse(next_g.sleep_for_retry(resp_garbage))
            sleep_mock.assert_not_called()

    def test_structured_article_parser_scoped_links_and_pre_inside_li_order(self) -> None:
        from builder_brief import io_utils

        # 1. Sidebar links outside <main>/<article> must not exhaust <article> budget,
        #    and links inside nested <article> must dedup against outer <main>.
        sidebar_links = "".join(
            f'<p>Sidebar item {i} linking to <a href="https://side.example/{i}">SideLink{i}</a> in navigation panel.</p>'
            for i in range(45)
        )
        nested_html = (
            "<html><body>"
            f'<div class="sidebar">{sidebar_links}</div>'
            "<main>"
            '<article><p>Brief intro citing <a href="https://docs.example/ref">SharedDocs</a> guide.</p></article>'
            '<p>Main body prose discussing kernel scheduling and citing <a href="https://docs.example/ref">SharedDocs</a> '
            "again alongside production tail latency measurements across heterogeneous GPU worker pools.</p>"
            "</main></body></html>"
        )
        out_nested = io_utils._extract_article_structured_html(nested_html, base_url="https://blog.example/post")
        self.assertEqual(out_nested.count("[SharedDocs](https://docs.example/ref)"), 1)
        self.assertIn("SharedDocs", out_nested)

        # 2. <pre> inside <li> must appear AFTER the leading <li> text, not before it
        pre_in_li_html = (
            "<html><body><article>"
            "<p>Intro paragraph explaining how to reproduce the latency benchmark suite reliably on Linux.</p>"
            "<ul>"
            "<li>Run the benchmark command first:<pre>pytest -q tests/bench.py</pre></li>"
            "</ul>"
            "</article></body></html>"
        )
        out_pre = io_utils._extract_article_structured_html(pre_in_li_html, base_url="https://blog.example/bench")
        self.assertIn("Run the benchmark command first:", out_pre)
        self.assertIn("pytest -q tests/bench.py", out_pre)
        self.assertLess(
            out_pre.index("Run the benchmark command first:"),
            out_pre.index("pytest -q tests/bench.py"),
        )


if __name__ == "__main__":
    unittest.main()
