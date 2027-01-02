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
            for cmd in ("brief morning", "brief deep", "brief source", "brief config", "brief doctor", "brief update"):
                self.assertIn(cmd, plain)
            self.assertIn("Weekdays: X + GH/HN; Weekends: +Podcast & Blog lists & briefs", plain)
            self.assertNotIn("brief morning --demo", plain)
            self.assertIn('brief deep "https://..."', plain)
            self.assertNotIn("<youtube-url>", plain)
            self.assertNotIn("brief doctor --online", plain)
            for removed in ("mute", "resolve", "poll"):
                self.assertNotIn(removed, plain.lower())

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
            self.assertGreaterEqual(len(box_rows), 8)
            widths = {len(strip_ansi(row)) for row in box_rows}
            self.assertEqual(len(widths), 1, f"Mismatched box widths: {widths}")
            self.assertEqual(next(iter(widths)), 72)

            # Hero BRIEF and Wall Breaker mascot share the same horizontal rows,
            # followed by the pixel-framed tagline and a breathing blank row before Commands.
            plain_lines = plain.splitlines()
            cmd_idx = next(i for i, line in enumerate(plain_lines) if line.startswith("┌─ Commands"))
            tag_idx = next(i for i, line in enumerate(plain_lines) if "Only for REAL Builders." in line)
            self.assertEqual(cmd_idx, tag_idx + 2, "Expected 1 blank breathing row above Commands box")
            self.assertEqual(plain_lines[cmd_idx - 1], "")
            self.assertLess(tag_idx, cmd_idx)
            if color_flag:
                # Bottom rows of BRIEF carry the half-block mascot on the right.
                self.assertIn("▀", plain_lines[5])
                self.assertIn("▪━━", plain_lines[tag_idx])
                self.assertIn("━━▪", plain_lines[tag_idx])
            else:
                self.assertIn("[▓]", plain_lines[5])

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

    def test_wall_breaker_progress_update_advances_monotonically_and_boosts_velocity(self) -> None:
        from builder_brief.terminal_ui import WallBreakerProgress, strip_ansi

        tty_err = _FakeTTYStream()
        with WallBreakerProgress(100, title="Morning Brief", stream=tty_err, color=True) as progress:
            progress.update(28, "Thinking with deepseek-v4-pro (1,200 chars)", boost_velocity=2.0)
            self.assertEqual(progress._completed, 28)
            self.assertGreater(progress._velocity, 0.0)
            # Never regresses backward
            progress.update(15, "Stale label")
            self.assertEqual(progress._completed, 28)
            progress.update(64, "Drafting with deepseek-v4-pro (4,800 chars)", boost_velocity=2.5)
            self.assertEqual(progress._completed, 64)
            progress.finish("Morning Brief ready")

        plain = strip_ansi(tty_err.getvalue())
        self.assertIn("28%", plain)
        self.assertIn("64%", plain)
        self.assertIn("100%", plain)
        self.assertIn("Thinking with deepseek-v4-pro", plain)
        self.assertIn("Drafting with deepseek-v4-pro", plain)

    def test_render_markdown_for_terminal_sections_tables_subblocks_and_cjk_alignment(self) -> None:
        import re

        from builder_brief.terminal_ui import _display_width, render_markdown_for_terminal, strip_ansi

        en_sample = (REPO_ROOT / "samples" / "sample-morning-brief.md").read_text(encoding="utf-8")
        zh_sample = (REPO_ROOT / "samples" / "sample-morning-brief.zh-CN.md").read_text(encoding="utf-8")
        deep_sample = (REPO_ROOT / "samples" / "sample-podcast-deep-nav.md").read_text(encoding="utf-8")
        multilingual_md = (
            "# 日次ブリーフ · 2026-12-29\n\n"
            "## 注目トピック\n\n"
            "### 1. [推論エンジンの最適化](https://example.com/jp-post)\n\n"
            "**要点**：\n\n"
            "- KV キャッシュ量子化でメモリ使用量を 45% 削減。\n\n"
            "**Résumé** : Synthèse technique en français pour vérifier la séparation visuelle.\n"
        )

        csi_re = re.compile(r"\033\[[0-9;?]*[ -/]*[@-~]")
        for label, md_text in (
            ("en_morning", en_sample),
            ("zh_morning", zh_sample),
            ("en_deep", deep_sample),
            ("multilingual", multilingual_md),
        ):
            styled = render_markdown_for_terminal(md_text, width=92, color=True)
            plain = render_markdown_for_terminal(md_text, width=92, color=False)

            self.assertIn("\033[", styled, label)
            self.assertNotIn("\033[", plain, label)
            self.assertIn("▌ ", strip_ansi(styled), label)

            # Verify every Unicode table row has uniform display width and valid ANSI SGR termination
            table_rows: list[str] = []
            for row in styled.splitlines():
                clean_row = strip_ansi(row)
                if clean_row.strip().startswith(("┌", "│", "├", "└")):
                    table_rows.append(clean_row)
                sgr_open = False
                for m in csi_re.finditer(row):
                    seq = m.group(0)
                    if seq in ("\033[0m", "\033[m"):
                        sgr_open = False
                    elif seq.endswith("m"):
                        sgr_open = True
                self.assertFalse(sgr_open, f"Unterminated SGR in {label}: {row!r}")
            if label in ("en_morning", "zh_morning"):
                self.assertGreaterEqual(len(table_rows), 10, label)
                self.assertIn("▸ ", strip_ansi(styled), label)
                # Each contiguous table block has identical visual width per row
                cur_block: list[str] = []
                for tr in table_rows:
                    cur_block.append(tr)
                    if tr.strip().startswith("└"):
                        widths = {_display_width(x) for x in cur_block}
                        self.assertEqual(len(widths), 1, f"{label} table width drift: {widths}")
                        cur_block = []

        # Verify localized sub-labels in EN, ZH, JA, FR all get ▸ badge
        self.assertIn("▸ 30-Second Summary", strip_ansi(render_markdown_for_terminal(en_sample, width=92, color=True)))
        self.assertIn("▸ Key Takeaways", strip_ansi(render_markdown_for_terminal(en_sample, width=92, color=True)))
        self.assertIn("▸ 要点", strip_ansi(render_markdown_for_terminal(multilingual_md, width=92, color=True)))
        self.assertIn("▸ Résumé", strip_ansi(render_markdown_for_terminal(multilingual_md, width=92, color=True)))

        # Verify every row inside tables has a solid row divider (├...┼...┤)
        zh_styled = render_markdown_for_terminal(zh_sample, width=92, color=True, osc8=False)
        zh_dividers = [r for r in strip_ansi(zh_styled).splitlines() if r.strip().startswith("├") and "┼" in r]
        # 10 podcast rows + 5 blog rows => 10 dividers in podcast table + 5 dividers in blog table = 15
        self.assertEqual(len(zh_dividers), 15)

        # Verify OSC-8 smart detection and zero-width alignment
        from builder_brief.terminal_ui import supports_osc8

        self.assertFalse(supports_osc8({"TERM": "xterm-256color", "TERM_PROGRAM": "Apple_Terminal"}))
        self.assertTrue(supports_osc8({"TERM": "xterm-256color", "TERM_PROGRAM": "iTerm.app"}))
        self.assertTrue(supports_osc8({"TERM": "xterm-256color", "TERM_PROGRAM": "ghostty"}))
        self.assertTrue(supports_osc8({"TERM": "xterm-256color", "WT_SESSION": "win-123"}))
        self.assertFalse(supports_osc8({"TERM": "xterm-256color", "TERM_PROGRAM": "iTerm.app", "NO_COLOR": "1"}))

        osc8_out = render_markdown_for_terminal(en_sample, width=92, color=True, osc8=True)
        self.assertIn(
            "\033]8;;https://support.claude.com/en/articles/19289096-removing-a-fraud-prevention-test-from-claude\033\\",
            osc8_out,
        )
        self.assertNotIn("\033]8;;", strip_ansi(osc8_out))
        osc8_table_rows = [
            strip_ansi(r) for r in osc8_out.splitlines() if strip_ansi(r).strip().startswith(("┌", "│", "├", "└"))
        ]
        cur_b: list[str] = []
        for tr in osc8_table_rows:
            cur_b.append(tr)
            if tr.strip().startswith("└"):
                self.assertEqual(len({_display_width(x) for x in cur_b}), 1)
                cur_b = []

    def test_render_doctor_panel_wide_avoids_key_truncation_and_collapses_home(self) -> None:
        from builder_brief.terminal_ui import render_doctor_panel, strip_ansi

        home_str = str(Path.home())
        report = {
            "python_version": "3.15.3",
            "python_ok": True,
            "user_dir": f"{home_str}/.awesome-builder-brief",
            "config_status": f"valid ({home_str}/.awesome-builder-brief/config.json)",
            "config_ok": True,
            "timezone": "Asia/Shanghai",
            "resolved_tz": "Asia/Shanghai",
            "language": "zh",
            "modes": {"x": "central_feed", "podcast": "central_feed", "blog": "central_feed", "gh_hn": "central_feed", "delivery": "in_chat"},
            "retention_label": "7d",
            "optional_keys": {"YOUTUBE_DATA_API_KEY": False, "YOUTUBE_TRANSCRIPT_API_KEY": False},
            "notes": ["Free YouTube captions work directly on residential IPs; on cloud/VPS IPs set HTTPS_PROXY or YOUTUBE_TRANSCRIPT_API_KEY if fetches throttle."],
            "overall_ok": True,
        }
        rendered = strip_ansi(render_doctor_panel(report, version="1.3.1", color=True, width=96))
        self.assertIn("~/.awesome-builder-brief", rendered)
        self.assertNotIn(home_str, rendered)
        self.assertIn("YOUTUBE_DATA_API_KEY", rendered)
        self.assertIn("YOUTUBE_TRANSCRIPT_API_KEY", rendered)
        self.assertIn("delivery=in_chat", rendered)
        self.assertIn("fetches throttle.", rendered)

    def test_render_doctor_panel_shows_ai_engines_section_aligned(self) -> None:
        from builder_brief.terminal_ui import _display_width, render_doctor_panel, strip_ansi

        report = {
            "python_version": "3.12.1",
            "python_ok": True,
            "user_dir": "~/.awesome-builder-brief",
            "config_status": "valid (~/.awesome-builder-brief/config.json)",
            "config_ok": True,
            "timezone": "Asia/Shanghai",
            "resolved_tz": "Asia/Shanghai",
            "language": "zh",
            "modes": {"x": "central_feed"},
            "retention_label": "7d",
            "ai_engines": [
                {"label": "Google Antigravity (agy)", "status": "ready", "detail": "Signed in"},
                {"label": "Claude Code (claude)", "status": "expired", "detail": "OAuth expired"},
            ],
            "optional_keys": {"LLM_API_KEY": False},
            "llm": {
                "LLM_PROVIDER": "auto",
                "LLM_MODEL": "default",
                "LLM_REASONING_EFFORT": "high",
                "LLM_BASE_URL": "default",
            },
            "overall_ok": True,
        }

        for color_flag in (True, False):
            rendered = render_doctor_panel(report, version="1.3.1", color=color_flag, width=84)
            plain = strip_ansi(rendered)
            self.assertIn("AI Engines", plain)
            self.assertLess(plain.index("Environment"), plain.index("AI Engines"))
            self.assertLess(plain.index("AI Engines"), plain.index("Keys & LLM"))
            self.assertIn("Google Antigravity (agy)", plain)
            self.assertIn("[OK] Signed in", plain)
            self.assertIn("Claude Code (claude)", plain)
            self.assertIn("[WARN] OAuth expired", plain)
            self.assertIn("LLM_REASONING_EFFORT", plain)

            box_rows = [r for r in rendered.splitlines() if strip_ansi(r).startswith(("┌", "│", "├", "└"))]
            self.assertEqual({_display_width(r) for r in box_rows}, {84})

    def test_live_signal_radar_notice_and_markdown_multilingual_and_verified(self) -> None:
        from builder_brief.terminal_ui import (
            _display_width,
            build_live_signal_radar_markdown,
            render_live_radar_notice,
            strip_ansi,
        )
        from builder_brief.verify_digest import verify_digest_markdown

        payload = {
            "kind": "morning",
            "date": "2026-12-29",
            "included_weekly": True,
            "source_errors": {},
            "x": {
                "items": [
                    {
                        "author_handle": f"dev{i}",
                        "url": f"https://x.com/dev{i}/status/{5000 + i}",
                        "text": f"<b>Signal {i}</b> improved by {i} points across benchmarks https://example.org/very-long-url-{i}",
                    }
                    for i in range(1, 13)
                ],
                "stats": {"fetched_at": "2026-12-29T04:53:03+00:00"},
            },
            "gh_hn": {
                "github": {
                    "fresh_repos": [
                        {
                            "repo": "acme/evals",
                            "url": "https://github.com/acme/evals",
                            "language": "Python",
                            "total_stars": "4,200",
                            "period_stars": "310 stars today",
                            "description": "Deterministic eval runner.",
                        }
                    ],
                    "recurring_repos": [
                        {
                            "repo": "acme/old-hot",
                            "url": "https://github.com/acme/old-hot",
                            "language": "Rust",
                            "total_stars": "9,100",
                            "period_stars": "90 stars today",
                            "prev_date": "2026-12-26",
                            "description": "Still trending engine.",
                        }
                    ],
                },
                "hacker_news": {
                    "items": [
                        {
                            "title": "Zero-Copy IPC in Linux",
                            "url": "https://example.org/ipc",
                            "hn_url": "https://news.ycombinator.com/item?id=88001",
                            "points": 512,
                            "num_comments": 203,
                            "article_excerpt": "Measured 12 points speedup with shared ring buffers.",
                        }
                    ]
                },
            },
            "podcast": {
                "episodes": [
                    {
                        "radar_index": 1,
                        "channel_name": "No Priors: AI & Startups",
                        "title": "Building Agents",
                        "url": "https://www.youtube.com/watch?v=RW2ExRs1U3o",
                        "duration_seconds": 3900,
                    }
                ]
            },
            "blog": {
                "items": [
                    {
                        "radar_index": 2,
                        "blog_name": "Armin Ronacher (Lucumr)",
                        "title": "Endings and Beginnings",
                        "url": "https://lucumr.pocoo.org/2026/12/27/endings-and-beginnings/",
                        "published_at": "2026-12-27T00:00:00Z",
                        "excerpt_only": True,
                    }
                ]
            },
        }

        for lang, expected_radar_hdr in (
            ("en", "## Quick Radar"),
            ("zh", "## 短讯雷达"),
            ("zh-TW", "## 短訊雷達"),
            ("ja", "## クイックレーダー"),
            ("fr", "## Radar rapide"),
        ):
            notice = render_live_radar_notice(language=lang, target="morning", width=92, color=True)
            box_rows = [strip_ansi(r) for r in notice.splitlines() if strip_ansi(r).startswith(("┌", "│", "├", "└"))]
            self.assertEqual({_display_width(r) for r in box_rows}, {92}, lang)
            self.assertIn("brief morning --demo", strip_ansi(notice))

            md = build_live_signal_radar_markdown("morning", payload, language=lang, include_notice_quote=True)
            self.assertIn(expected_radar_hdr, md)
            self.assertIn("@dev8", md)  # Quick Radar item #8
            self.assertIn("No\u00a0Priors", md)
            self.assertIn("2026\u201112\u201127", md)
            self.assertIn("#2", md)  # paywall disclosure in Sources
            self.assertNotIn("512 points", md)
            self.assertNotIn("203 comments", md)
            ok, errs = verify_digest_markdown("morning", md, payload, check_urls=True)
            self.assertTrue(ok, f"Live radar markdown failed verifier for {lang}: {errs}")

    def test_wrap_styled_text_prevents_cjk_leading_punctuation_orphans(self) -> None:
        from builder_brief.terminal_ui import _display_width, _wrap_styled_text, strip_ansi

        # Craft lines where '。' and '，' fall right after column budget (20 display cols = 10 CJK chars)
        text = "一二三四五六七八九十。甲乙丙丁戊己庚辛壬癸，测试结尾！"
        wrapped = _wrap_styled_text(text, 20)
        self.assertGreaterEqual(len(wrapped), 2)
        forbidden_starts = tuple("，。、；：！？）》】」』”’.,;:!?")
        for line in wrapped:
            plain = strip_ansi(line)
            self.assertLessEqual(_display_width(plain), 20, f"Overflowed line: {plain!r}")
            self.assertFalse(plain.startswith(forbidden_starts), f"Leading punctuation orphan: {plain!r}")

    def test_should_animate_home_screen_guards_env_tty_and_height(self) -> None:
        import os
        from unittest import mock

        from builder_brief.terminal_ui import should_animate_home_screen

        tty = _FakeTTYStream()
        non_tty = io.StringIO()

        with mock.patch("builder_brief.terminal_ui.shutil.get_terminal_size", return_value=os.terminal_size((100, 30))):
            self.assertTrue(should_animate_home_screen(tty, {"TERM": "xterm-256color"}))
            self.assertFalse(should_animate_home_screen(non_tty, {"TERM": "xterm-256color"}))
            self.assertFalse(should_animate_home_screen(tty, {"TERM": "xterm-256color", "NO_COLOR": "1"}))
            self.assertFalse(should_animate_home_screen(tty, {"TERM": "dumb"}))
            self.assertFalse(should_animate_home_screen(tty, {"TERM": "xterm-256color", "CI": "true"}))
            self.assertFalse(should_animate_home_screen(tty, {"TERM": "xterm-256color", "BUILDER_BRIEF_NO_ANIM": "1"}))

        with mock.patch("builder_brief.terminal_ui.shutil.get_terminal_size", return_value=os.terminal_size((100, 8))):
            self.assertFalse(should_animate_home_screen(tty, {"TERM": "xterm-256color"}))

    def test_build_home_intro_frames_geometry_timing_and_final_parity(self) -> None:
        from builder_brief.terminal_ui import (
            _display_width,
            build_home_intro_frames,
            render_home_screen,
            strip_ansi,
        )

        for width in (68, 72, 96):
            frames = build_home_intro_frames(width=width, color=True)
            self.assertGreaterEqual(len(frames), 55)
            self.assertLessEqual(len(frames), 95)

            total_duration = sum(delay for _, delay in frames)
            self.assertGreaterEqual(total_duration, 2.65)
            self.assertLessEqual(total_duration, 3.35)
            self.assertEqual(frames[-1][1], 0.0)

            required_cols = max(68, ((max(68, width) - 57) // 2) + 57)
            # Every frame is exactly 6 terminal rows and never exceeds required_cols or box width.
            for idx, (lines, delay) in enumerate(frames):
                self.assertEqual(len(lines), 6, msg=f"width={width} frame={idx}")
                self.assertGreaterEqual(delay, 0.0)
                for row in lines:
                    self.assertLessEqual(_display_width(row), min(width, required_cols), msg=f"width={width} frame={idx} overflow")
                    self.assertNotIn("\033", strip_ansi(row))

            # First frame shows intact brick wall before mascot reaches it;
            # on wide terminals (96 cols), early run-in frames draw the mascot in the left runway (< logo_x0=19).
            expected_final_hero = render_home_screen(color=True, width=width).splitlines()[:6]
            self.assertEqual(frames[-1][0], expected_final_hero)
            self.assertNotEqual(frames[0][0], expected_final_hero)
            if width == 96:
                early_run_plain = [strip_ansi(r) for r in frames[4][0]]
                self.assertTrue(
                    any(r[:19].strip() for r in early_run_plain),
                    "Expected Wall Breaker running in across left runway before hitting brick wall",
                )

            distinct_frames = {tuple(lines) for lines, _ in frames}
            self.assertGreaterEqual(len(distinct_frames), 50)

        # In plain mode, verify continuous brick-by-brick erosion (no 4-col wipe teleports)
        # and zero ANSI escape sequences.
        plain_frames = build_home_intro_frames(width=84, color=False)
        brick_counts: list[int] = []
        for lines, _ in plain_frames:
            joined = "\n".join(lines)
            self.assertNotIn("\033", joined)
            brick_counts.append(joined.count("#"))
        self.assertEqual(brick_counts[0], 35 * 6)
        self.assertEqual(brick_counts[-1], 0)
        # Brick wall erodes across many small hammer hits rather than a few giant vertical slices.
        distinct_mid_brick_counts = {c for c in brick_counts if 0 < c < 35 * 6}
        self.assertGreaterEqual(len(distinct_mid_brick_counts), 20)
        self.assertEqual(plain_frames[-1][0], render_home_screen(color=False, width=84).splitlines()[:6])

    def test_render_home_screen_interactive_static_fallback_has_no_cursor_escapes(self) -> None:
        from builder_brief.terminal_ui import render_home_screen, render_home_screen_interactive

        buf = io.StringIO()
        waits: list[float] = []
        render_home_screen_interactive(
            stream=buf,
            width=72,
            env={"TERM": "xterm-256color"},
            sleep_or_wait=lambda d: (waits.append(d), False)[1],
        )
        self.assertEqual(waits, [])
        self.assertEqual(buf.getvalue(), render_home_screen(color=False, width=72) + "\n")
        self.assertNotIn("\033[?25l", buf.getvalue())
        self.assertNotIn("\033[6A", buf.getvalue())

    def test_render_home_screen_interactive_plays_frames_and_restores_cursor(self) -> None:
        from builder_brief.terminal_ui import (
            build_home_intro_frames,
            render_home_screen,
            render_home_screen_interactive,
            strip_ansi,
        )

        tty = _FakeTTYStream()
        waits: list[float] = []
        render_home_screen_interactive(
            stream=tty,
            width=72,
            color=True,
            animate=True,
            sleep_or_wait=lambda d: (waits.append(d), False)[1],
        )
        out = tty.getvalue()
        expected_frames = build_home_intro_frames(width=72, color=True)
        self.assertEqual(len(waits), sum(1 for _, d in expected_frames if d > 0))
        self.assertIn("\033[?25l", out)
        self.assertIn("\033[6A\r", out)
        self.assertTrue(out.endswith("\033[?25h"))
        # Tail lines (tagline + Commands + Quick Start) appear once after hero settles.
        tail = "\n".join(render_home_screen(color=True, width=72).splitlines()[6:]) + "\n"
        self.assertEqual(strip_ansi(out).count("Awesome Builder Brief"), 1)
        self.assertIn(tail, out)

    def test_render_home_screen_interactive_keypress_skips_to_final_frame(self) -> None:
        from builder_brief.terminal_ui import render_home_screen, render_home_screen_interactive

        tty = _FakeTTYStream()
        waits: list[float] = []

        def _skip_on_second(delay: float) -> bool:
            waits.append(delay)
            return len(waits) >= 2

        render_home_screen_interactive(
            stream=tty,
            width=72,
            color=True,
            animate=True,
            sleep_or_wait=_skip_on_second,
        )
        out = tty.getvalue()
        self.assertEqual(len(waits), 2)
        self.assertTrue(out.endswith("\033[?25h"))
        final_lines = render_home_screen(color=True, width=72).splitlines()
        self.assertIn(final_lines[5], out)
        self.assertIn("brief morning", out)
        self.assertIn("Quick Start", out)

    def test_render_home_screen_interactive_ctrl_c_restores_cursor_and_finishes_screen(self) -> None:
        from builder_brief.terminal_ui import render_home_screen, render_home_screen_interactive

        tty = _FakeTTYStream()
        calls = 0

        def _interrupt_midway(delay: float) -> bool:
            nonlocal calls
            calls += 1
            if calls == 2:
                raise KeyboardInterrupt
            return False

        with self.assertRaises(KeyboardInterrupt):
            render_home_screen_interactive(
                stream=tty,
                width=72,
                color=True,
                animate=True,
                sleep_or_wait=_interrupt_midway,
            )
        out = tty.getvalue()
        self.assertIn("\033[?25l", out)
        self.assertTrue(out.endswith("\033[?25h"))
        final_lines = render_home_screen(color=True, width=72).splitlines()
        self.assertIn(final_lines[5], out)
        self.assertIn("Quick Start", out)

    def test_render_home_screen_interactive_handles_non_tty_stdin_without_termios_error(self) -> None:
        from unittest import mock

        from builder_brief.terminal_ui import render_home_screen_interactive

        tty = _FakeTTYStream()
        with mock.patch("sys.stdin", io.StringIO("")), mock.patch("builder_brief.terminal_ui.time.sleep") as mock_sleep:
            render_home_screen_interactive(stream=tty, width=72, color=True, animate=True)
        self.assertGreater(mock_sleep.call_count, 0)
        self.assertTrue(tty.getvalue().endswith("\033[?25h"))

    def test_should_animate_home_screen_and_interactive_guard_narrow_columns(self) -> None:
        import os
        from unittest import mock

        from builder_brief.terminal_ui import (
            render_home_screen,
            render_home_screen_interactive,
            should_animate_home_screen,
        )

        tty = _FakeTTYStream()
        for narrow_cols in (50, 60):
            with mock.patch(
                "builder_brief.terminal_ui.shutil.get_terminal_size",
                return_value=os.terminal_size((narrow_cols, 24)),
            ):
                self.assertFalse(should_animate_home_screen(tty, {"TERM": "xterm-256color"}))

        # At width=96, centered 57-col hero extends to col 76 (hero_pad=19 + 57); a 74-col pane must not animate.
        tty_74 = _FakeTTYStream()
        waits: list[float] = []
        with mock.patch(
            "builder_brief.terminal_ui.shutil.get_terminal_size",
            return_value=os.terminal_size((74, 24)),
        ):
            render_home_screen_interactive(
                stream=tty_74,
                width=96,
                env={"TERM": "xterm-256color"},
                sleep_or_wait=lambda d: (waits.append(d), False)[1],
            )
        self.assertEqual(waits, [])
        self.assertNotIn("\033[6A", tty_74.getvalue())
        self.assertEqual(tty_74.getvalue(), render_home_screen(color=True, width=96) + "\n")

    def test_home_intro_key_waiter_windows_handles_skip_and_ctrl_c(self) -> None:
        from unittest import mock

        from builder_brief.terminal_ui import _home_intro_key_waiter

        class _FakeMsvcrt:
            def __init__(self, keys: list[str]) -> None:
                self._keys = list(keys)

            def kbhit(self) -> bool:
                return bool(self._keys)

            def getwch(self) -> str:
                return self._keys.pop(0)

        fake_stdin = _FakeTTYStream()
        with mock.patch("sys.stdin", fake_stdin), mock.patch("builder_brief.terminal_ui.termios", None):
            with mock.patch("builder_brief.terminal_ui.msvcrt", _FakeMsvcrt([" "])):
                with _home_intro_key_waiter() as wait_fn:
                    self.assertTrue(wait_fn(0.05))

            with mock.patch("builder_brief.terminal_ui.msvcrt", _FakeMsvcrt(["\x03"])):
                with _home_intro_key_waiter() as wait_fn:
                    with self.assertRaises(KeyboardInterrupt):
                        wait_fn(0.05)

    def test_render_home_screen_interactive_buffers_frame_writes_and_protects_cursor_hide(self) -> None:
        from builder_brief.terminal_ui import render_home_screen_interactive

        class _RecordingTTY(_FakeTTYStream):
            def __init__(self, *, interrupt_on_first_flush: bool = False) -> None:
                super().__init__()
                self.writes: list[str] = []
                self._interrupt_on_first_flush = interrupt_on_first_flush
                self._flush_count = 0

            def write(self, s: str) -> int:
                self.writes.append(s)
                return super().write(s)

            def flush(self) -> None:
                self._flush_count += 1
                if self._interrupt_on_first_flush and self._flush_count == 1:
                    raise KeyboardInterrupt
                super().flush()

        # 1. Every frame rewind is emitted in a single atomic write containing all 6 rows.
        tty_ok = _RecordingTTY()
        render_home_screen_interactive(
            stream=tty_ok,
            width=72,
            color=True,
            animate=True,
            sleep_or_wait=lambda _d: False,
        )
        rewind_writes = [chunk for chunk in tty_ok.writes if "\033[6A\r" in chunk]
        self.assertGreaterEqual(len(rewind_writes), 10)
        for chunk in rewind_writes:
            self.assertEqual(chunk.count("\n"), 6)

        # 2. KeyboardInterrupt immediately after cursor-hide flush still restores cursor in finally.
        tty_early = _RecordingTTY(interrupt_on_first_flush=True)
        with self.assertRaises(KeyboardInterrupt):
            render_home_screen_interactive(
                stream=tty_early,
                width=72,
                color=True,
                animate=True,
                sleep_or_wait=lambda _d: False,
            )
        self.assertIn("\033[?25l", tty_early.getvalue())
        self.assertTrue(tty_early.getvalue().endswith("\033[?25h"))

    def test_render_config_set_guide_boxes_grouped_keys_without_overflow(self) -> None:
        from builder_brief.terminal_ui import _display_width, render_config_set_guide, strip_ansi

        for color_flag in (True, False):
            for width in (72, 88, 100):
                rendered = render_config_set_guide(version="1.4.0", color=color_flag, width=width)
                plain = strip_ansi(rendered)
                self.assertIn("brief config set <key> <value>", plain)
                self.assertIn("x.list_id", plain)
                self.assertIn("delivery.command", plain)
                self.assertIn("brief config", plain)
                self.assertNotIn("{blog.enabled,", plain)
                box_rows = [ln for ln in plain.splitlines() if ln.startswith(("┌", "│", "├", "└"))]
                self.assertGreaterEqual(len(box_rows), 10)
                widths = {_display_width(ln) for ln in box_rows}
                self.assertEqual(widths, {width})


if __name__ == "__main__":
    unittest.main()
