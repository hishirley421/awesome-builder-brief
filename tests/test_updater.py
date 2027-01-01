from __future__ import annotations

import contextlib
import io
import json
import os
import re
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


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "git",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            "-c",
            "init.defaultBranch=main",
            *args,
        ],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )


def _create_bare_and_clone(tmp_path: Path, *, version: str = "1.3.2") -> tuple[Path, Path, Path]:
    bare = tmp_path / "origin.git"
    bare.mkdir()
    _git(bare, "init", "--bare")

    author = tmp_path / "author"
    author.mkdir()
    _git(author, "init")
    (author / "pyproject.toml").write_text(f'[project]\nname = "awesome-builder-brief"\nversion = "{version}"\n', encoding="utf-8")
    pkg_dir = author / "src" / "builder_brief"
    pkg_dir.mkdir(parents=True)
    (pkg_dir / "__init__.py").write_text(f'__version__ = "{version}"\n', encoding="utf-8")
    (author / "prompt.md").write_text("v1\n", encoding="utf-8")
    _git(author, "add", ".")
    _git(author, "commit", "-m", "initial")
    _git(author, "remote", "add", "origin", str(bare))
    _git(author, "push", "-u", "origin", "main")

    clone = tmp_path / "clone"
    _git(tmp_path, "clone", str(bare), str(clone))
    return bare, author, clone


def _clean_env(**overrides: str) -> dict[str, str]:
    """Build a minimal isolated env keeping OS executable lookup and home/temp vars."""
    keep_upper = frozenset(
        {
            "PATH",
            "PATHEXT",
            "SYSTEMROOT",
            "COMSPEC",
            "WINDIR",
            "HOME",
            "USERPROFILE",
            "HOMEDRIVE",
            "HOMEPATH",
            "TEMP",
            "TMP",
            "TMPDIR",
        }
    )
    env_map = {k: v for k, v in os.environ.items() if k.upper() in keep_upper}
    env_map.update(overrides)
    return env_map


def _make_fake_session(*, status_code: int = 200, payload: object = None, exc: Exception | None = None) -> MagicMock:
    sess = MagicMock()
    if exc is not None:
        sess.get.side_effect = exc
    else:
        resp = MagicMock()
        resp.status_code = status_code
        resp.json.return_value = payload
        sess.get.return_value = resp
    return sess


class TestUpdater(unittest.TestCase):
    def test_parse_semver_and_is_newer_version(self) -> None:
        from builder_brief.updater import is_newer_version, parse_semver

        self.assertEqual(parse_semver("1.3.2"), (1, 3, 2, 1))
        self.assertEqual(parse_semver("v1.10.0"), (1, 10, 0, 1))
        self.assertEqual(parse_semver("V1.4.0-rc.1"), (1, 4, 0, 0))
        self.assertIsNone(parse_semver("not-a-version"))
        self.assertIsNone(parse_semver("1.2"))

        self.assertTrue(is_newer_version("1.9.0", "1.10.0"))
        self.assertTrue(is_newer_version("1.3.2", "v1.4.0"))
        self.assertTrue(is_newer_version("1.4.0-rc.1", "1.4.0"))
        self.assertFalse(is_newer_version("1.4.0", "1.4.0"))
        self.assertFalse(is_newer_version("1.4.0", "1.4.0-rc.1"))
        self.assertFalse(is_newer_version("1.3.2", "invalid"))

    def test_check_latest_release_cache_offline_and_errors(self) -> None:
        from builder_brief.updater import UPDATE_CACHE_FILENAME, check_latest_release

        with tempfile.TemporaryDirectory() as tmp:
            u_dir = Path(tmp) / "user"
            cache_file = u_dir / "state" / UPDATE_CACHE_FILENAME

            # 1. Offline without cache never calls session_factory
            factory_off = MagicMock()
            res_off = check_latest_release(
                user_dir=u_dir,
                current_version="1.3.2",
                allow_network=False,
                session_factory=factory_off,
                now_ts=1000.0,
            )
            self.assertEqual(res_off["status"], "offline")
            self.assertFalse(res_off["update_available"])
            factory_off.assert_not_called()

            # 2. Live fetch writes cache
            live_sess = _make_fake_session(
                status_code=200,
                payload={"tag_name": "v1.5.0", "html_url": "https://github.com/hishirley421/awesome-builder-brief/releases/tag/v1.5.0"},
            )
            res_live = check_latest_release(
                user_dir=u_dir,
                current_version="1.3.2",
                allow_network=True,
                session_factory=lambda: live_sess,
                now_ts=1000.0,
            )
            self.assertEqual(res_live["status"], "update_available")
            self.assertTrue(res_live["update_available"])
            self.assertFalse(res_live["cached"])
            self.assertEqual(res_live["latest_version"], "1.5.0")
            self.assertTrue(cache_file.is_file())
            self.assertEqual(live_sess.get.call_count, 1)

            # 3. Fresh cache hit avoids network even when allow_network=False
            factory_hit = MagicMock()
            res_hit = check_latest_release(
                user_dir=u_dir,
                current_version="1.3.2",
                allow_network=False,
                session_factory=factory_hit,
                now_ts=1000.0 + 3600.0,
            )
            self.assertTrue(res_hit["cached"])
            self.assertTrue(res_hit["update_available"])
            self.assertEqual(res_hit["latest_version"], "1.5.0")
            factory_hit.assert_not_called()

            # 4. Expired cache (> 24h) refreshes; HTTP 500 / exception / non-dict degrade without clobbering cache
            for bad_sess in (
                _make_fake_session(status_code=500, payload={}),
                _make_fake_session(exc=RuntimeError("network down")),
                _make_fake_session(status_code=200, payload=["not", "a", "dict"]),
            ):
                res_err = check_latest_release(
                    user_dir=u_dir,
                    current_version="1.3.2",
                    allow_network=True,
                    session_factory=lambda s=bad_sess: s,
                    now_ts=1000.0 + 25 * 3600.0,
                )
                self.assertEqual(res_err["status"], "unavailable")
                self.assertFalse(res_err["update_available"])
                cached_raw = json.loads(cache_file.read_text(encoding="utf-8"))
                self.assertEqual(cached_raw["latest_version"], "1.5.0")

            # 5. Valid refresh updates cache
            fresh_sess = _make_fake_session(status_code=200, payload={"tag_name": "v1.6.0"})
            res_ref = check_latest_release(
                user_dir=u_dir,
                current_version="1.3.2",
                allow_network=True,
                session_factory=lambda: fresh_sess,
                now_ts=1000.0 + 25 * 3600.0,
            )
            self.assertFalse(res_ref["cached"])
            self.assertEqual(res_ref["latest_version"], "1.6.0")

    def test_run_update_up_to_date_fast_forward_deps_and_symlink(self) -> None:
        from builder_brief import cli, updater

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            u_dir = tmp_path / "user"
            _bare, author, clone = _create_bare_and_clone(tmp_path, version="1.3.2")

            # 1. Up-to-date clone
            res_same = updater.run_update(repo_root=clone, user_dir=u_dir, allow_network=True)
            self.assertTrue(res_same["ok"])
            self.assertEqual(res_same["status"], "up_to_date")
            self.assertFalse(res_same["changed"])
            self.assertFalse(res_same["deps_reinstalled"])

            # 2. Seed stale update cache showing 1.4.0 available; push new commit WITHOUT changing pyproject.toml
            cache_path = u_dir / "state" / updater.UPDATE_CACHE_FILENAME
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(json.dumps({"checked_at": 1e12, "latest_version": "1.4.0"}), encoding="utf-8")

            (author / "src" / "builder_brief" / "__init__.py").write_text('__version__ = "1.4.0"\n', encoding="utf-8")
            (author / "prompt.md").write_text("v2\n", encoding="utf-8")
            _git(author, "add", ".")
            _git(author, "commit", "-m", "bump to 1.4.0 without dep change")
            _git(author, "push", "origin", "main")

            # Read-only --check sees remote ahead without pulling
            up_sess = _make_fake_session(status_code=200, payload={"tag_name": "v1.4.0"})
            out_chk = io.StringIO()
            with patch("builder_brief.cli.get_thread_session", return_value=up_sess), patch.dict(
                os.environ, _clean_env(), clear=True
            ), contextlib.redirect_stdout(out_chk):
                rc_chk = cli.main(
                    ["update", "--check", "--json", "--repo-root", str(clone), "--user-dir", str(u_dir)]
                )
            self.assertEqual(rc_chk, 0)
            chk_data = json.loads(out_chk.getvalue())
            self.assertEqual(chk_data["status"], "update_available")
            self.assertTrue(chk_data["update_available"])
            self.assertEqual((clone / "prompt.md").read_text(encoding="utf-8"), "v1\n")

            # Apply update through a SYMLINK pointing to the clone (fallback to direct path if Windows disallows symlinks)
            link_dir = tmp_path / "skills" / "awesome-builder-brief"
            link_dir.parent.mkdir(parents=True)
            try:
                link_dir.symlink_to(clone, target_is_directory=True)
                update_target = link_dir
            except OSError:
                update_target = clone

            res_ff = updater.run_update(repo_root=update_target, user_dir=u_dir, allow_network=True)
            self.assertTrue(res_ff["ok"])
            self.assertEqual(res_ff["status"], "updated")
            self.assertTrue(res_ff["changed"])
            self.assertFalse(res_ff["deps_reinstalled"])
            self.assertEqual(res_ff["current_version"], "1.3.2")
            self.assertEqual(res_ff["updated_version"], "1.4.0")
            self.assertEqual((clone / "prompt.md").read_text(encoding="utf-8"), "v2\n")
            cached_after = json.loads(cache_path.read_text(encoding="utf-8"))
            self.assertEqual(cached_after["latest_version"], "1.4.0")

            # 3. Push commit changing pyproject.toml -> triggers pip reinstall
            (author / "pyproject.toml").write_text(
                '[project]\nname = "awesome-builder-brief"\nversion = "1.4.1"\ndependencies = ["requests>=2.32.5"]\n',
                encoding="utf-8",
            )
            (author / "src" / "builder_brief" / "__init__.py").write_text('__version__ = "1.4.1"\n', encoding="utf-8")
            _git(author, "add", ".")
            _git(author, "commit", "-m", "update pyproject.toml")
            _git(author, "push", "origin", "main")

            real_run_cmd = updater._run_cmd
            pip_calls: list[list[str]] = []

            def _intercept_run_cmd(args: list[str], *, timeout: float) -> subprocess.CompletedProcess[str]:
                if "pip" in args and "install" in args:
                    pip_calls.append(args)
                    return subprocess.CompletedProcess(args, 0, stdout="ok", stderr="")
                return real_run_cmd(args, timeout=timeout)

            with patch.object(updater, "_run_cmd", side_effect=_intercept_run_cmd):
                res_dep = updater.run_update(repo_root=clone, user_dir=u_dir, allow_network=True)

            self.assertTrue(res_dep["ok"])
            self.assertEqual(res_dep["status"], "updated")
            self.assertTrue(res_dep["changed"])
            self.assertTrue(res_dep["deps_reinstalled"])
            self.assertEqual(res_dep["updated_version"], "1.4.1")
            self.assertEqual(len(pip_calls), 1)
            self.assertEqual(pip_calls[0][1:5], ["-m", "pip", "install", "-e"])
            self.assertEqual(Path(pip_calls[0][5]).resolve(), clone.resolve())

    def test_run_update_guards_dirty_detached_and_static_copy(self) -> None:
        from builder_brief import cli, updater

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            u_dir = tmp_path / "user"
            _bare, _author, clone = _create_bare_and_clone(tmp_path)

            # 1. Dirty worktree refused with exit code 1
            (clone / "prompt.md").write_text("local edit\n", encoding="utf-8")
            out_dirty = io.StringIO()
            with patch.dict(os.environ, _clean_env(), clear=True), contextlib.redirect_stdout(out_dirty):
                rc_dirty = cli.main(["update", "--json", "--repo-root", str(clone), "--user-dir", str(u_dir)])
            self.assertEqual(rc_dirty, 1)
            self.assertEqual(json.loads(out_dirty.getvalue())["status"], "dirty_worktree")
            self.assertEqual((clone / "prompt.md").read_text(encoding="utf-8"), "local edit\n")

            # Clean up dirty change
            _git(clone, "checkout", "--", "prompt.md")

            # 2. Detached HEAD refused with exit code 1
            head_sha = _git(clone, "rev-parse", "HEAD").stdout.strip()
            _git(clone, "checkout", head_sha)
            res_det = updater.run_update(repo_root=clone, user_dir=u_dir, allow_network=True)
            self.assertFalse(res_det["ok"])
            self.assertEqual(res_det["status"], "detached_head")

            # 3. Static non-git directory (even nested INSIDE a parent git repo!) must be detected as not_git_repo
            nested_static = clone / "static_copy"
            nested_static.mkdir()
            res_static = updater.run_update(repo_root=nested_static, user_dir=u_dir, allow_network=True)
            self.assertFalse(res_static["ok"])
            self.assertEqual(res_static["status"], "not_git_repo")
            self.assertIn("git clone", res_static["message"])

            # --check on static copy stays read-only and ok=True while noting newer release
            sess_new = _make_fake_session(status_code=200, payload={"tag_name": "v2.0.0"})
            res_static_chk = updater.run_update(
                repo_root=nested_static,
                user_dir=u_dir,
                check_only=True,
                allow_network=True,
                session_factory=lambda: sess_new,
            )
            self.assertTrue(res_static_chk["ok"])
            self.assertEqual(res_static_chk["status"], "not_git_repo")
            self.assertTrue(res_static_chk["update_available"])
            self.assertEqual(res_static_chk["latest_version"], "2.0.0")

    def test_render_update_panel_aligns_and_escapes_cleanly(self) -> None:
        from builder_brief.terminal_ui import _display_width, render_update_panel, strip_ansi

        cases = [
            {
                "ok": True,
                "status": "updated",
                "check_only": False,
                "is_git_repo": True,
                "repo_root": str(Path.home() / "awesome-builder-brief"),
                "branch": "main",
                "current_version": "1.3.2",
                "updated_version": "1.4.0",
                "before_sha": "1111111",
                "after_sha": "2222222",
                "deps_reinstalled": True,
                "message": "Updated v1.3.2 -> v1.4.0. Dependencies reinstalled in .venv.",
            },
            {
                "ok": False,
                "status": "dirty_worktree",
                "check_only": False,
                "is_git_repo": True,
                "repo_root": "/tmp/abb",
                "branch": "main",
                "current_version": "1.3.2",
                "updated_version": "1.3.2",
                "before_sha": "1111111",
                "after_sha": "1111111",
                "message": "Working tree has uncommitted changes.",
            },
        ]
        csi_re = re.compile(r"\033\[[0-9;?]*[ -/]*[@-~]")
        for payload in cases:
            for color_flag in (True, False):
                rendered = render_update_panel(payload, version="1.3.2", color=color_flag, width=80)
                plain = strip_ansi(rendered)
                box_rows = [r for r in rendered.splitlines() if strip_ansi(r).startswith(("┌", "│", "├", "└"))]
                self.assertEqual({_display_width(r) for r in box_rows}, {80})
                if color_flag:
                    for row in box_rows:
                        sgr_open = False
                        for match in csi_re.finditer(row):
                            seq = match.group(0)
                            if seq in ("\033[0m", "\033[m"):
                                sgr_open = False
                            elif seq.endswith("m"):
                                sgr_open = True
                        self.assertFalse(sgr_open, f"Unterminated SGR in row: {row!r}")
                else:
                    self.assertNotIn("\033", rendered)
                if payload["status"] == "updated":
                    self.assertIn(f"~{os.sep}awesome-builder-brief", plain)
                    self.assertNotIn(str(Path.home()), plain)
                    self.assertIn("reinstalled (.venv)", plain)

    def test_doctor_surfaces_update_hint_without_failing_and_respects_offline(self) -> None:
        from builder_brief import cli
        from builder_brief.terminal_ui import _display_width, render_doctor_panel, strip_ansi

        with tempfile.TemporaryDirectory() as tmp:
            u_dir = Path(tmp) / "user"
            u_dir.mkdir(parents=True)

            def _mock_get(url: str, **kwargs):
                resp = MagicMock()
                resp.status_code = 200
                if "api.github.com" in url:
                    resp.json.return_value = {
                        "tag_name": "v9.9.9",
                        "html_url": "https://github.com/hishirley421/awesome-builder-brief/releases/tag/v9.9.9",
                    }
                else:
                    resp.json.return_value = {}
                return resp

            sess = MagicMock()
            sess.get.side_effect = _mock_get

            out_json = io.StringIO()
            with patch.dict(os.environ, _clean_env(), clear=True), patch(
                "builder_brief.cli.get_thread_session", return_value=sess
            ), patch("builder_brief.cli._probe_youtube_free", return_value="en"), patch(
                "builder_brief.cli.discover_local_engines", return_value=[]
            ):
                with contextlib.redirect_stdout(out_json):
                    rc = cli.main(["doctor", "--json", "--user-dir", str(u_dir)])

            self.assertEqual(rc, 0)
            report = json.loads(out_json.getvalue())
            self.assertTrue(report["overall_ok"])
            self.assertTrue(report["update"]["update_available"])
            self.assertEqual(report["update"]["latest_version"], "9.9.9")

            for color_flag in (True, False):
                panel = render_doctor_panel(report, version="1.3.2", color=color_flag, width=84)
                plain = strip_ansi(panel)
                self.assertIn("Update", plain)
                self.assertIn("v9.9.9 available — run `brief update`", plain)
                box_rows = [r for r in panel.splitlines() if strip_ansi(r).startswith(("┌", "│", "├", "└"))]
                self.assertEqual({_display_width(r) for r in box_rows}, {84})

            # Offline env skips outbound release check completely
            u_off = Path(tmp) / "user_offline"
            u_off.mkdir(parents=True)
            for offline_env in ({"CI": "true"}, {"BUILDER_BRIEF_OFFLINE": "1"}):
                out_off = io.StringIO()
                with patch.dict(os.environ, _clean_env(**offline_env), clear=True), patch(
                    "builder_brief.cli.get_thread_session"
                ) as mock_sess_off, patch("builder_brief.cli._probe_youtube_free") as mock_yt_off:
                    with contextlib.redirect_stdout(out_off):
                        rc_off = cli.main(["doctor", "--json", "--user-dir", str(u_off)])
                self.assertEqual(rc_off, 0)
                mock_sess_off.assert_not_called()
                mock_yt_off.assert_not_called()
                self.assertEqual(json.loads(out_off.getvalue())["update"]["status"], "offline")


if __name__ == "__main__":
    unittest.main()
