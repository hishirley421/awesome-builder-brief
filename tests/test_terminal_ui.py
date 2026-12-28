from __future__ import annotations

import contextlib
import io
import sys
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


class _FakeTTYStream(io.StringIO):
    def isatty(self) -> bool:
        return True


class TestTerminalUI(unittest.TestCase):
    def test_supports_color_respects_isatty_and_no_color(self) -> None:
        from builder_brief.terminal_ui import supports_color

        non_tty = io.StringIO()
        tty = _FakeTTYStream()

        self.assertFalse(supports_color(non_tty, {"TERM": "xterm-256color"}))
        self.assertFalse(supports_color(tty, {"TERM": "xterm-256color", "NO_COLOR": "1"}))
        self.assertFalse(supports_color(tty, {"TERM": "dumb"}))
        self.assertTrue(supports_color(tty, {"TERM": "xterm-256color"}))

    def test_render_logo_gradient_and_plain_fallback(self) -> None:
        from builder_brief.terminal_ui import render_logo, strip_ansi

        colored = render_logo(color=True)
        plain = render_logo(color=False)

        self.assertIn("\033[38;2;", colored)
        self.assertNotIn("\033", plain)
        self.assertIn("Awesome Builder Brief — Only for REAL Builders.", strip_ansi(colored))
        self.assertIn("Awesome Builder Brief — Only for REAL Builders.", plain)

    def test_render_home_screen_contains_tagline_5_commands_and_wall_breaker(self) -> None:
        from builder_brief.terminal_ui import render_home_screen, strip_ansi

        for color_flag in (True, False):
            rendered = render_home_screen(color=color_flag, width=72)
            plain = strip_ansi(rendered)

            self.assertIn("Awesome Builder Brief — Only for REAL Builders.", plain)
            for cmd in ("brief morning", "brief deep", "brief source", "brief config", "brief doctor"):
                self.assertIn(cmd, plain)

            if color_flag:
                self.assertIn("\033[38;2;", rendered)
                # Half-block Wall Breaker mascot glyphs appear in colored mode.
                self.assertTrue(any(ch in plain for ch in ("▀", "▄", "█")))
            else:
                self.assertNotIn("\033", rendered)

            box_rows = [
                row
                for row in rendered.splitlines()
                if strip_ansi(row).startswith(("┌", "│", "├", "└"))
            ]
            self.assertGreaterEqual(len(box_rows), 7)
            widths = {len(strip_ansi(row)) for row in box_rows}
            self.assertEqual(len(widths), 1, f"Mismatched box widths: {widths}")
            self.assertEqual(next(iter(widths)), 72)

    def test_wall_breaker_speed_coupled_cadence_accelerates_with_velocity(self) -> None:
        from builder_brief.terminal_ui import compute_frame_interval

        idle = compute_frame_interval(0.0)
        slow = compute_frame_interval(0.5)
        fast = compute_frame_interval(5.0)
        ultra = compute_frame_interval(100.0)

        self.assertEqual(idle, 0.25)
        self.assertLess(fast, slow)
        self.assertLess(slow, idle)
        self.assertGreaterEqual(ultra, 0.06)
        self.assertLessEqual(ultra, 0.07)

    def test_wall_breaker_progress_writes_only_to_stderr_and_stays_silent_when_non_tty(self) -> None:
        from builder_brief.terminal_ui import WallBreakerProgress

        fake_stdout = io.StringIO()
        fake_stderr = io.StringIO()

        with contextlib.redirect_stdout(fake_stdout):
            with WallBreakerProgress(4, title="Morning Brief", stream=fake_stderr) as progress:
                progress.advance("Fetching X", completed=1)
                progress.note("ok", "X pool ready")
                progress.advance("Fetching GH/HN", completed=2)
                progress.finish("Done")

        self.assertEqual(fake_stdout.getvalue(), "")
        stderr_out = fake_stderr.getvalue()
        self.assertNotIn("\033", stderr_out)

    def test_wall_breaker_progress_tty_spawns_and_restores_cursor(self) -> None:
        from builder_brief.terminal_ui import WallBreakerProgress

        fake_stdout = io.StringIO()
        fake_tty_stderr = _FakeTTYStream()

        with contextlib.redirect_stdout(fake_stdout):
            with WallBreakerProgress(4, title="Deep Dive", stream=fake_tty_stderr, color=True) as progress:
                progress.advance("Fetching transcript", completed=2)
                time.sleep(0.08)
                progress.finish("Verified")

        self.assertEqual(fake_stdout.getvalue(), "")
        out = fake_tty_stderr.getvalue()
        self.assertIn("\033[?25l", out)
        self.assertIn("\033[?25h", out)
        self.assertIn("\033[38;2;", out)

    def test_wall_breaker_animation_frames_render_brick_wall_demolition(self) -> None:
        from builder_brief.terminal_ui import render_wall_breaker_frame, strip_ansi

        for color_flag in (True, False):
            rendered_frames_at_mid: list[str] = []
            for frame_idx in range(4):
                lines_mid = render_wall_breaker_frame(
                    frame_idx,
                    0.5,
                    label="Fetching",
                    width=72,
                    color=color_flag,
                    completed=False,
                )
                rendered_frames_at_mid.append("\n".join(lines_mid))

                for ratio, done in ((0.0, False), (0.5, False), (1.0, True)):
                    lines = render_wall_breaker_frame(
                        frame_idx,
                        ratio,
                        label="Fetching",
                        width=72,
                        color=color_flag,
                        completed=done,
                    )
                    self.assertEqual(len(lines), 4)
                    widths = {len(strip_ansi(line)) for line in lines}
                    self.assertEqual(len(widths), 1, f"Drift in frame {frame_idx} ratio={ratio}: {widths}")
                    self.assertEqual(next(iter(widths)), 72)
                    if not color_flag:
                        self.assertNotIn("\033", "\n".join(lines))

            # All 4 animation frames must be visually distinct.
            self.assertEqual(len(set(rendered_frames_at_mid)), 4)

    def test_render_config_and_doctor_panels_align_and_respect_color_flag(self) -> None:
        from builder_brief.config import default_config
        from builder_brief.terminal_ui import render_config_panel, render_doctor_panel, strip_ansi

        cfg = default_config()
        doctor_report = {
            "python_version": "3.12.1",
            "python_ok": True,
            "user_dir": "~/.awesome-builder-brief",
            "config_status": "loaded",
            "config_ok": True,
            "timezone": "UTC",
            "resolved_tz": "UTC",
            "language": "en",
            "modes": {"x": "central_feed", "podcast": "central_feed", "blog": "central_feed", "gh_hn": "central_feed", "delivery": "in_chat"},
            "retention_label": "7d",
            "optional_keys": {"SOCIALDATA_API_KEY": False, "LLM_API_KEY": True},
            "llm": {"LLM_PROVIDER": "auto", "LLM_MODEL": "default", "LLM_BASE_URL": "default"},
            "connectivity": [
                {"label": "central_feed", "ok": True, "detail": "HTTP 200"},
                {"label": "youtube", "ok": False, "detail": "IpBlocked"},
            ],
            "overall_ok": False,
        }

        for fn, arg in ((render_config_panel, cfg), (render_doctor_panel, doctor_report)):
            colored = fn(arg, version="1.2.0", color=True)
            plain = fn(arg, version="1.2.0", color=False)

            self.assertIn("\033", colored)
            self.assertNotIn("\033", plain)
            self.assertIn("1.2.0", plain)

            box_rows = [r for r in colored.splitlines() if strip_ansi(r).startswith(("┌", "│", "├", "└"))]
            self.assertGreaterEqual(len(box_rows), 5)
            widths = {len(strip_ansi(r)) for r in box_rows}
            self.assertEqual(len(widths), 1, f"Panel row width mismatch: {widths}")

    def test_render_doctor_panel_ansi_truncation_preserves_long_detail_and_valid_escapes(self) -> None:
        import re

        from builder_brief.terminal_ui import render_doctor_panel, strip_ansi

        long_detail = "HTTP 200 (central_feed reachable in 42ms)"
        self.assertGreaterEqual(len(long_detail), 35)
        doctor_report = {
            "python_version": "3.12.1",
            "python_ok": True,
            "user_dir": "~/.awesome-builder-brief",
            "config_status": "loaded",
            "config_ok": True,
            "timezone": "UTC",
            "resolved_tz": "UTC",
            "language": "en",
            "connectivity": [
                {"label": "central_feed", "ok": True, "detail": long_detail},
                {"label": "youtube", "ok": False, "detail": "IpBlocked from cloud datacenter IP range (use proxy)"},
            ],
            "overall_ok": False,
        }

        wide = render_doctor_panel(doctor_report, version="1.2.0", color=True, width=72)
        self.assertIn(long_detail, strip_ansi(wide))

        narrow = render_doctor_panel(doctor_report, version="1.2.0", color=True, width=56)
        narrow_rows = narrow.splitlines()
        widths = {len(strip_ansi(row)) for row in narrow_rows}
        self.assertEqual(widths, {56})

        csi_re = re.compile(r"\033\[[0-9;?]*[ -/]*[@-~]")
        for row in narrow_rows:
            self.assertNotIn("\033", strip_ansi(row))
            sgr_open = False
            for match in csi_re.finditer(row):
                seq = match.group(0)
                if seq in ("\033[0m", "\033[m"):
                    sgr_open = False
                elif seq.endswith("m"):
                    sgr_open = True
            self.assertFalse(sgr_open, f"Unterminated ANSI SGR in row: {row!r}")

    def test_render_config_panel_handles_non_numeric_retention_days(self) -> None:
        from builder_brief.config import default_config
        from builder_brief.terminal_ui import render_config_panel

        for raw_val, expected in (("bad", "7d"), (None, "7d"), (False, "7d"), (-3, "7d"), (0, "off"), ("14", "14d")):
            cfg = default_config()
            cfg["delivery"]["retention_days"] = raw_val
            panel = render_config_panel(cfg, version="1.2.0", color=False)
            self.assertIn(expected, panel, msg=f"retention_days={raw_val!r}")

    def test_render_config_and_doctor_panels_align_with_cjk_text(self) -> None:
        from builder_brief.config import default_config
        from builder_brief.terminal_ui import _display_width, render_config_panel, render_doctor_panel, strip_ansi

        cfg = default_config()
        cfg["delivery"]["local_dir"] = "/Users/测试用户/我的简报归档目录/digests_超长中文路径测试"

        doctor_report = {
            "python_version": "3.12.1",
            "python_ok": True,
            "user_dir": "/Users/测试用户/.awesome-builder-brief/中文配置目录",
            "config_status": "已加载 (中文配置)",
            "config_ok": True,
            "timezone": "Asia/Shanghai",
            "resolved_tz": "Asia/Shanghai",
            "language": "zh",
            "modes": {"x": "central_feed"},
            "retention_label": "7d",
            "connectivity": [
                {"label": "中文节点", "ok": False, "detail": "网络超时：请检查本地代理或隧道设置是否正常连接"},
            ],
            "notes": ["提示：云服务器遇到 429 时请配置住宅代理或 API Key。"],
            "overall_ok": False,
        }

        for color_flag in (True, False):
            for width in (72, 56):
                for panel in (
                    render_config_panel(cfg, version="1.2.0", color=color_flag, width=width),
                    render_doctor_panel(doctor_report, version="1.2.0", color=color_flag, width=width),
                ):
                    box_rows = [
                        r for r in panel.splitlines() if strip_ansi(r).startswith(("┌", "│", "├", "└"))
                    ]
                    self.assertGreaterEqual(len(box_rows), 5)
                    widths = {_display_width(r) for r in box_rows}
                    self.assertEqual(widths, {width}, f"CJK panel width mismatch for width={width}, color={color_flag}")

    def test_wall_breaker_progress_handles_isatty_exception(self) -> None:
        from builder_brief.terminal_ui import WallBreakerProgress

        class _BrokenTTYStream(io.StringIO):
            def isatty(self) -> bool:
                raise ValueError("I/O operation on closed file")

        broken_stream = _BrokenTTYStream()
        with WallBreakerProgress(2, title="Safe Progress", stream=broken_stream, color=True) as progress:
            self.assertFalse(progress._interactive)
            progress.advance("Step 1", completed=1)
            progress.finish("Done")


if __name__ == "__main__":
    unittest.main()
