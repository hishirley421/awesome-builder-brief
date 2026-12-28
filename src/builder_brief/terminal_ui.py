"""Pure-stdlib Terminal UI for Awesome Builder Brief.

Provides TrueColor/256-color gradient wordmark rendering, boxed settings and
diagnostics panels, and the Wall Breaker (破墙者) pixel mascot & live
speed-coupled progress bar.

Mascot credit: Wall Breaker (破墙者) pixel mascot and velocity-coupled
animation cadence are inspired by ``总钻风 (custsly)`` on RunCat
RunnerGallery (Apache-2.0).
"""

from __future__ import annotations

import math
import os
import re
import sys
import threading
import time
import unicodedata
from typing import Any, Mapping, Sequence

TAGLINE = "Awesome Builder Brief — Only for REAL Builders."

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")

# Horizontal TrueColor gradient stops for the BRIEF wordmark & cleared track:
# Warm amber gold (#F59E0B) -> Electric cyan (#38BDF8) -> Ink blue (#3B82F6).
_GRADIENT_STOPS: tuple[tuple[int, int, int], ...] = (
    (245, 158, 11),
    (56, 189, 248),
    (59, 130, 246),
)

_LOGO_LINES: tuple[str, ...] = (
    "██████╗ ██████╗ ██╗███████╗███████╗",
    "██╔══██╗██╔══██╗██║██╔════╝██╔════╝",
    "██████╔╝██████╔╝██║█████╗  █████╗  ",
    "██╔══██╗██╔══██╗██║██╔══╝  ██╔══╝  ",
    "██████╔╝██║  ██║██║███████╗██║     ",
    "╚═════╝ ╚═╝  ╚═╝╚═╝╚══════╝╚═╝     ",
)

# Pixel palette for Wall Breaker (破墙者) half-block sprites.
_PALETTE: dict[str, tuple[int, int, int]] = {
    "H": (249, 115, 22),   # #F97316 orange hard hat
    "B": (251, 146, 60),   # #FB923C hat brim / highlight
    "S": (253, 186, 116),  # #FDBA74 skin
    "E": (30, 41, 59),     # #1E293B eye / dark accent
    "V": (132, 204, 22),   # #84CC16 lime safety vest
    "G": (239, 68, 68),    # #EF4444 red gloves
    "T": (14, 116, 144),   # #0E7490 teal pants
    "K": (51, 65, 85),     # #334155 dark boots
    "M": (148, 163, 184),  # #94A3B8 steel sledgehammer head
    "W": (180, 83, 9),     # #B45309 wood handle
    "O": (251, 146, 60),   # #FB923C orange impact spark
    "Y": (253, 224, 71),   # #FDE047 gold spark core
    "R": (100, 116, 139),  # #64748B dark brick / mortar
    "L": (148, 163, 184),  # #94A3B8 light brick face
}

# 16x8 perched mascot (renders as 4 terminal rows of 16 columns).
_HOME_MASCOT_GRID: tuple[str, ...] = (
    "....HHHH........",
    "...HHHHHH.......",
    "..BBBBBBBB..MMM.",
    "...SSESSS...MWM.",
    "..VVVVVVVGGWW...",
    "..VVVVVVVGG.....",
    "...TTTTTT.......",
    "..KKK..KKK..RLL.",
)

_HOME_MASCOT_ASCII: tuple[str, ...] = (
    "    _====_      ",
    "   (______) [H] ",
    "   /|VVVV|\\_/   ",
    "   _|_  _|_ [▓] ",
)

# 12x6 animation frames (each renders as 3 terminal rows of 12 columns).
_PROGRESS_FRAMES_GRID: tuple[tuple[str, ...], ...] = (
    # Frame 0: Ready stance
    (
        "..HHHH......",
        "..BBBB......",
        "..SSES..M...",
        ".VVVVGGWWM..",
        "..TTTT..M...",
        ".KK..KK.....",
    ),
    # Frame 1: Overhead hammer wind-up
    (
        "MMM.HHHH....",
        "MWM.BBBB....",
        ".W..SSES....",
        "..GGVVVV....",
        "....TTTT....",
        "...KK..KK...",
    ),
    # Frame 2: Smash + orange/gold spark on brick face
    (
        "..HHHH...Y..",
        "..BBBB..OYO.",
        "..SSES.MMMO.",
        ".VVVVGGWW...",
        "..TTTT..O...",
        ".KK..KK.....",
    ),
    # Frame 3: Brick crumble + rubble advance
    (
        "..HHHH......",
        "..BBBB...R..",
        "..SSES..L.R.",
        ".VVVVGGWWM..",
        "..TTTT..R.L.",
        ".KK..KK.L...",
    ),
)

_PROGRESS_COMPLETE_GRID: tuple[str, ...] = (
    ".Y.HHHH..M..",
    "..BBBB..WWM.",
    ".YSSES.GG...",
    "..VVVVVV....",
    "..TTTT..Y...",
    ".KK..KK.....",
)

_PROGRESS_FRAMES_ASCII: tuple[tuple[str, ...], ...] = (
    ("  _==_      ", " (oo) [|]   ", " /||\\_|     "),
    (" [H]_==_    ", "  \\(oo)     ", "   /||\\     "),
    ("  _==_  *   ", " (oo)==[H]* ", " /||\\  *    "),
    ("  _==_   .  ", " (oo)--[H]: ", " /||\\  .:   "),
)

_PROGRESS_COMPLETE_ASCII: tuple[str, ...] = (
    " * _==_ [H] ",
    "  \\(oo)/    ",
    "   /||\\  *  ",
)

_HOME_COMMANDS: tuple[tuple[str, str], ...] = (
    ("brief morning", "Daily X + GH/HN brief (weekends add Podcast + Blog)"),
    ("brief deep", "Deep-dive a YouTube video or engineering blog URL"),
    ("brief source", "Add, mute, resolve, or poll custom BYOK sources"),
    ("brief config", "View or update preferences, schedules & delivery"),
    ("brief doctor", "Check Python, config, keys & online connectivity"),
)

_QUICK_START: tuple[tuple[str, str], ...] = (
    ("brief morning --demo", "Preview a realistic Morning Brief sample"),
    ("brief deep <youtube-url>", "Generate a timestamped YouTube Deep-Nav"),
    ("brief doctor --online", "Verify local setup & central feed access"),
)


def strip_ansi(text: str) -> str:
    """Remove ANSI CSI escape sequences from ``text``."""
    return _ANSI_RE.sub("", text)


def _char_display_width(ch: str) -> int:
    if unicodedata.combining(ch):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def _display_width(text: str) -> int:
    """Return terminal display width of ``text`` ignoring ANSI escapes."""
    return sum(_char_display_width(ch) for ch in strip_ansi(text))


def _coerce_retention_days(raw: Any, default: int = 7) -> int:
    if raw is None or isinstance(raw, bool):
        return default
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return default
    return default if val < 0 else val


def supports_color(stream: Any, env: Mapping[str, str] | None = None) -> bool:
    """Return True when ``stream`` is an interactive TTY and color is not disabled."""
    isatty_fn = getattr(stream, "isatty", None)
    if not callable(isatty_fn):
        return False
    try:
        if not isatty_fn():
            return False
    except Exception:
        return False

    env_map = os.environ if env is None else env
    if (env_map.get("NO_COLOR") or "") != "":
        return False
    term = str(env_map.get("TERM") or "").strip().lower()
    if term == "dumb":
        return False
    return True


def _fg_rgb(rgb: tuple[int, int, int], text: str, *, bold: bool = False) -> str:
    r, g, b = rgb
    prefix = f"\033[1;38;2;{r};{g};{b}m" if bold else f"\033[38;2;{r};{g};{b}m"
    return f"{prefix}{text}\033[0m"


def _interpolate_gradient(t: float) -> tuple[int, int, int]:
    clamped = max(0.0, min(1.0, float(t)))
    scaled = clamped * (len(_GRADIENT_STOPS) - 1)
    idx = min(len(_GRADIENT_STOPS) - 2, int(scaled))
    frac = scaled - idx
    r0, g0, b0 = _GRADIENT_STOPS[idx]
    r1, g1, b1 = _GRADIENT_STOPS[idx + 1]
    return (
        int(round(r0 + (r1 - r0) * frac)),
        int(round(g0 + (g1 - g0) * frac)),
        int(round(b0 + (b1 - b0) * frac)),
    )


def _gradient_line(text: str, *, color: bool = True, bold: bool = False) -> str:
    if not color or not text:
        return text
    denom = max(1, len(text) - 1)
    parts: list[str] = []
    for idx, ch in enumerate(text):
        if ch == " ":
            parts.append(" ")
            continue
        r, g, b = _interpolate_gradient(idx / denom)
        prefix = f"\033[1;38;2;{r};{g};{b}m" if bold else f"\033[38;2;{r};{g};{b}m"
        parts.append(f"{prefix}{ch}")
    parts.append("\033[0m")
    return "".join(parts)


def _render_halfblock_grid(grid: Sequence[str], *, color: bool = True) -> list[str]:
    if len(grid) % 2 != 0:
        raise ValueError("Half-block pixel grid must have an even number of rows.")
    rows: list[str] = []
    for row_idx in range(0, len(grid), 2):
        top_row = grid[row_idx]
        bot_row = grid[row_idx + 1]
        if len(top_row) != len(bot_row):
            raise ValueError("Half-block pixel rows must have uniform width.")
        cells: list[str] = []
        for top_ch, bot_ch in zip(top_row, bot_row):
            top_rgb = _PALETTE.get(top_ch)
            bot_rgb = _PALETTE.get(bot_ch)
            if top_rgb is None and bot_rgb is None:
                cells.append(" ")
            elif not color:
                if top_rgb is not None and bot_rgb is not None:
                    cells.append("█")
                elif top_rgb is not None:
                    cells.append("▀")
                else:
                    cells.append("▄")
            elif top_rgb is not None and bot_rgb is not None:
                if top_rgb == bot_rgb:
                    r, g, b = top_rgb
                    cells.append(f"\033[38;2;{r};{g};{b}m█\033[0m")
                else:
                    tr, tg, tb = top_rgb
                    br, bg, bb = bot_rgb
                    cells.append(f"\033[38;2;{tr};{tg};{tb};48;2;{br};{bg};{bb}m▀\033[0m")
            elif top_rgb is not None:
                r, g, b = top_rgb
                cells.append(f"\033[38;2;{r};{g};{b}m▀\033[0m")
            else:
                assert bot_rgb is not None
                r, g, b = bot_rgb
                cells.append(f"\033[38;2;{r};{g};{b}m▄\033[0m")
        rows.append("".join(cells))
    return rows


def _fit_visible(text: str, max_width: int) -> str:
    if max_width <= 0:
        return ""
    if _display_width(text) <= max_width:
        return text
    if max_width == 1:
        return "…"

    target = max_width - 1
    parts: list[str] = []
    kept = 0
    pos = 0
    has_open_sgr = False
    truncated = False

    for match in _ANSI_RE.finditer(text):
        seg = text[pos : match.start()]
        if seg:
            seg_fit: list[str] = []
            for ch in seg:
                w = _char_display_width(ch)
                if kept + w > target:
                    truncated = True
                    break
                seg_fit.append(ch)
                kept += w
            if seg_fit:
                parts.append("".join(seg_fit))
            if truncated:
                break
        seq = match.group(0)
        parts.append(seq)
        if seq in ("\033[0m", "\033[m"):
            has_open_sgr = False
        elif seq.endswith("m"):
            has_open_sgr = True
        pos = match.end()
    else:
        seg = text[pos:]
        if seg and kept < target:
            seg_fit = []
            for ch in seg:
                w = _char_display_width(ch)
                if kept + w > target:
                    break
                seg_fit.append(ch)
                kept += w
            if seg_fit:
                parts.append("".join(seg_fit))

    parts.append("…")
    if has_open_sgr:
        parts.append("\033[0m")
    return "".join(parts)


def _format_box_row(content: str, *, width: int, border_rgb: tuple[int, int, int], color: bool) -> str:
    inner = width - 4
    plain_w = _display_width(content)
    if plain_w > inner:
        content = _fit_visible(content, inner)
        plain_w = _display_width(content)
    pad = " " * max(0, inner - plain_w)
    left = _fg_rgb(border_rgb, "│", bold=False) if color else "│"
    right = _fg_rgb(border_rgb, "│", bold=False) if color else "│"
    return f"{left} {content}{pad} {right}"


def _format_box_border(
    left_ch: str,
    right_ch: str,
    *,
    title: str = "",
    width: int,
    border_rgb: tuple[int, int, int],
    title_rgb: tuple[int, int, int],
    color: bool,
) -> str:
    inner_width = width - 2
    if title:
        label = f" {title} "
        label_w = _display_width(label)
        if label_w > inner_width - 2:
            label = _fit_visible(label, max(1, inner_width - 2))
            label_w = _display_width(label)
        fill = max(0, inner_width - 1 - label_w)
        if color:
            return (
                _fg_rgb(border_rgb, f"{left_ch}─")
                + _fg_rgb(title_rgb, label, bold=True)
                + _fg_rgb(border_rgb, "─" * fill + right_ch)
            )
        return f"{left_ch}─{label}{'─' * fill}{right_ch}"
    bar = f"{left_ch}{'─' * inner_width}{right_ch}"
    return _fg_rgb(border_rgb, bar) if color else bar


def _build_sectioned_box(
    title: str,
    sections: Sequence[tuple[str, Sequence[tuple[str, str]]]],
    *,
    width: int = 72,
    color: bool = True,
    border_rgb: tuple[int, int, int] = (71, 85, 105),
    title_rgb: tuple[int, int, int] = (56, 189, 248),
) -> str:
    box_w = max(56, int(width))
    lines = [
        _format_box_border(
            "┌",
            "┐",
            title=title,
            width=box_w,
            border_rgb=border_rgb,
            title_rgb=title_rgb,
            color=color,
        )
    ]
    key_col = 18
    val_budget = max(12, (box_w - 4) - key_col - 1)
    for sec_idx, (sec_name, rows) in enumerate(sections):
        if sec_idx > 0:
            lines.append(
                _format_box_border(
                    "├",
                    "┤",
                    title=sec_name,
                    width=box_w,
                    border_rgb=border_rgb,
                    title_rgb=title_rgb,
                    color=color,
                )
            )
        elif sec_name:
            sec_header = _fg_rgb((245, 158, 11), sec_name, bold=True) if color else sec_name
            lines.append(_format_box_row(sec_header, width=box_w, border_rgb=border_rgb, color=color))

        for k, v in rows:
            k_fit = _fit_visible(k, key_col)
            v_fit = _fit_visible(v, val_budget)
            k_pad = " " * max(0, key_col - _display_width(k_fit))
            k_rendered = _fg_rgb((148, 163, 184), k_fit) if color else k_fit
            row_content = f"{k_rendered}{k_pad} {v_fit}"
            lines.append(_format_box_row(row_content, width=box_w, border_rgb=border_rgb, color=color))

    lines.append(
        _format_box_border(
            "└",
            "┘",
            width=box_w,
            border_rgb=border_rgb,
            title_rgb=title_rgb,
            color=color,
        )
    )
    return "\n".join(lines)


def render_logo(*, color: bool = True) -> str:
    """Render the gradient ``BRIEF`` ASCII wordmark and tagline."""
    rendered_logo = [_gradient_line(row, color=color, bold=True) for row in _LOGO_LINES]
    tagline = _fg_rgb((148, 163, 184), TAGLINE) if color else TAGLINE
    return "\n".join(rendered_logo + ["", tagline])


def render_home_screen(*, color: bool = True, width: int = 72) -> str:
    """Render the bare ``brief`` home screen with perched Wall Breaker and 5 commands."""
    box_w = max(68, int(width))
    logo_block = render_logo(color=color)

    mascot_rows = (
        _render_halfblock_grid(_HOME_MASCOT_GRID, color=True)
        if color
        else list(_HOME_MASCOT_ASCII)
    )
    mascot_w = len(strip_ansi(mascot_rows[0]))
    right_margin = 2
    left_pad = " " * max(0, box_w - mascot_w - right_margin)
    perched_lines = [f"{left_pad}{row}" for row in mascot_rows]

    border_rgb = (71, 85, 105)
    title_rgb = (56, 189, 248)
    cmd_rgb = (245, 158, 11)
    desc_rgb = (226, 232, 240)

    box_lines = [
        _format_box_border(
            "┌",
            "┐",
            title="Commands",
            width=box_w,
            border_rgb=border_rgb,
            title_rgb=title_rgb,
            color=color,
        )
    ]
    cmd_col = 15
    desc_budget = max(16, (box_w - 4) - cmd_col - 2)
    for cmd, desc in _HOME_COMMANDS:
        cmd_fit = _fit_visible(cmd, cmd_col)
        desc_fit = _fit_visible(desc, desc_budget)
        pad = " " * max(0, cmd_col - _display_width(cmd_fit))
        if color:
            row_text = f"{_fg_rgb(cmd_rgb, cmd_fit, bold=True)}{pad}  {_fg_rgb(desc_rgb, desc_fit)}"
        else:
            row_text = f"{cmd_fit}{pad}  {desc_fit}"
        box_lines.append(_format_box_row(row_text, width=box_w, border_rgb=border_rgb, color=color))

    box_lines.append(
        _format_box_border(
            "└",
            "┘",
            width=box_w,
            border_rgb=border_rgb,
            title_rgb=title_rgb,
            color=color,
        )
    )

    qs_header = _fg_rgb((56, 189, 248), "Quick Start", bold=True) if color else "Quick Start"
    qs_lines = ["", qs_header]
    for ex_cmd, ex_desc in _QUICK_START:
        cmd_part = f"  {ex_cmd:<26}"
        if color:
            qs_lines.append(f"{_fg_rgb((59, 130, 246), cmd_part)}  {_fg_rgb((148, 163, 184), ex_desc)}")
        else:
            qs_lines.append(f"{cmd_part}  {ex_desc}")

    return "\n".join([logo_block, *perched_lines, *box_lines, *qs_lines])


def render_config_panel(cfg: Mapping[str, Any], *, version: str, color: bool = True, width: int = 72) -> str:
    """Render user configuration in a crisp boxed terminal panel."""
    x_cfg = cfg.get("x") or {}
    pod_cfg = cfg.get("podcast") or {}
    blog_cfg = cfg.get("blog") or {}
    gh_cfg = cfg.get("gh_hn") or {}
    morning_cfg = cfg.get("morning") or {}
    deliv_cfg = cfg.get("delivery") or {}

    def _pipe_summary(section: Mapping[str, Any], extra: str = "") -> str:
        enabled = "on" if section.get("enabled", True) else "off"
        mode = str(section.get("mode") or "central_feed")
        freq = str(section.get("frequency") or "daily")
        sched = str(section.get("schedule_time") or "09:00")
        tail = f", {extra}" if extra else ""
        return f"{enabled} | {mode} | {freq} @ {sched}{tail}"

    custom_yt = len(pod_cfg.get("custom_channels") or ())
    custom_blogs = len(blog_cfg.get("custom_blogs") or ())
    ret_days = _coerce_retention_days(deliv_cfg.get("retention_days", 7), default=7)
    cmd_set = "configured" if str(deliv_cfg.get("command") or "").strip() else "not set"

    sections: list[tuple[str, list[tuple[str, str]]]] = [
        (
            "Profile",
            [
                ("Version", f"v{version}"),
                ("Language / TZ", f"{cfg.get('language', 'en')} | {cfg.get('timezone', 'UTC')}"),
                ("Platform", str(cfg.get("platform") or "other")),
            ],
        ),
        (
            "Pipelines",
            [
                (
                    "Morning Brief",
                    f"{'on' if morning_cfg.get('enabled', True) else 'off'} @ "
                    f"{morning_cfg.get('schedule_time', '09:00')} "
                    f"(weekend_weekly={'on' if morning_cfg.get('include_weekly_on_weekend', True) else 'off'})",
                ),
                ("X Debates", _pipe_summary(x_cfg, f"{x_cfg.get('window_hours', 24)}h")),
                ("Podcasts", _pipe_summary(pod_cfg, f"custom={custom_yt}")),
                ("Blogs", _pipe_summary(blog_cfg, f"custom={custom_blogs}")),
                ("GitHub & HN", _pipe_summary(gh_cfg, f"since={gh_cfg.get('since', 'auto')}")),
            ],
        ),
        (
            "Delivery",
            [
                ("Mode", str(deliv_cfg.get("mode") or "in_chat")),
                ("Local Archive", str(deliv_cfg.get("local_dir") or "~/.awesome-builder-brief/digests")),
                ("Retention", f"{ret_days}d" if ret_days > 0 else "off"),
                ("Hook Command", cmd_set),
            ],
        ),
    ]
    return _build_sectioned_box(f"BRIEF Config (v{version})", sections, width=width, color=color)


def _format_status_badge(ok: bool, text: str, *, color: bool) -> str:
    if not color:
        return f"[{'OK' if ok else 'WARN'}] {text}"
    rgb = (132, 204, 22) if ok else (239, 68, 68)
    tag = "OK" if ok else "FAIL"
    return f"{_fg_rgb(rgb, f'[{tag}]', bold=True)} {text}"


def render_doctor_panel(report: Mapping[str, Any], *, version: str, color: bool = True, width: int = 72) -> str:
    """Render environment, key readiness, and online probe diagnostics in a box."""
    py_ver = str(report.get("python_version") or "")
    py_ok = bool(report.get("python_ok", True))
    cfg_status = str(report.get("config_status") or "unknown")
    cfg_ok = bool(report.get("config_ok", True))
    tz_label = f"{report.get('timezone', 'UTC')} ({report.get('resolved_tz', 'UTC')})"

    modes = report.get("modes") or {}
    if isinstance(modes, Mapping) and modes:
        mode_summary = " ".join(f"{k}={v}" for k, v in modes.items())
    else:
        mode_summary = "default"

    env_rows: list[tuple[str, str]] = [
        ("Version", f"v{version}"),
        ("Python", _format_status_badge(py_ok, py_ver or "unknown", color=color)),
        ("User Dir", str(report.get("user_dir") or "~/.awesome-builder-brief")),
        ("Config", _format_status_badge(cfg_ok, cfg_status, color=color)),
        ("Timezone / Lang", f"{tz_label} | {report.get('language', 'en')}"),
        ("Modes", mode_summary),
        ("Retention", str(report.get("retention_label") or "7d")),
    ]

    key_rows: list[tuple[str, str]] = []
    opt_keys = report.get("optional_keys") or {}
    if isinstance(opt_keys, Mapping):
        for k, val in opt_keys.items():
            is_set = val if isinstance(val, bool) else str(val).strip().lower() == "set"
            key_rows.append((str(k), "set" if is_set else "not set"))
    llm_cfg = report.get("llm") or {}
    if isinstance(llm_cfg, Mapping):
        for k, val in llm_cfg.items():
            key_rows.append((str(k), str(val)))

    sections: list[tuple[str, list[tuple[str, str]]]] = [("Environment", env_rows)]
    if key_rows:
        sections.append(("Keys & LLM", key_rows))

    connectivity = report.get("connectivity") or []
    if connectivity:
        conn_rows: list[tuple[str, str]] = []
        for entry in connectivity:
            if isinstance(entry, Mapping):
                lbl = str(entry.get("label") or entry.get("name") or "check")
                ok = bool(entry.get("ok", False))
                detail = str(entry.get("detail") or entry.get("status") or "")
                conn_rows.append((lbl, _format_status_badge(ok, detail, color=color)))
                remediation = str(entry.get("remediation") or "").strip()
                if remediation:
                    conn_rows.append(("  Hint", remediation))
        if conn_rows:
            sections.append(("Connectivity", conn_rows))

    notes = report.get("notes") or []
    if notes:
        sections.append(("Notes", [("Note", str(n)) for n in notes]))

    overall_ok = bool(report.get("overall_ok", py_ok and cfg_ok))
    status_word = "READY" if overall_ok else "ACTION NEEDED"
    title_rgb = (132, 204, 22) if overall_ok else (245, 158, 11)
    return _build_sectioned_box(
        f"BRIEF Doctor (v{version}) — {status_word}",
        sections,
        width=width,
        color=color,
        title_rgb=title_rgb,
    )


def compute_frame_interval(velocity: float) -> float:
    """Compute RunCat-style animation frame interval (seconds) from progress velocity.

    Scales monotonically from ``0.25s`` at idle (``velocity <= 0``) down to a
    ``0.065s`` floor at high throughput.
    """
    v = float(velocity)
    if v <= 0.0:
        return 0.25
    interval = 0.065 + 0.185 * math.exp(-0.55 * v)
    return max(0.065, min(0.25, interval))


def _render_brick_wall(cols: int, row_pair_idx: int, *, color: bool) -> str:
    if cols <= 0:
        return ""
    if not color:
        return "#" * cols
    dark = _PALETTE["R"]
    light = _PALETTE["L"]
    cells: list[str] = []
    for c in range(cols):
        is_light = ((c + row_pair_idx) % 2) == 0
        tr, tg, tb = light if is_light else dark
        br, bg, bb = dark if is_light else light
        cells.append(f"\033[38;2;{tr};{tg};{tb};48;2;{br};{bg};{bb}m▀\033[0m")
    return "".join(cells)


def _render_cleared_track(cols: int, row_pair_idx: int, *, total_track_cols: int, color: bool) -> str:
    if cols <= 0:
        return ""
    if row_pair_idx != 1:
        return " " * cols
    if not color:
        return "=" * cols
    denom = max(1, total_track_cols - 1)
    parts: list[str] = []
    for idx in range(cols):
        r, g, b = _interpolate_gradient(idx / denom)
        parts.append(f"\033[38;2;{r};{g};{b}m━")
    parts.append("\033[0m")
    return "".join(parts)


def render_wall_breaker_frame(
    frame_index: int,
    progress_ratio: float,
    *,
    label: str = "",
    width: int = 72,
    color: bool = True,
    completed: bool = False,
) -> list[str]:
    """Render a 4-line Wall Breaker progress frame with exact ``width`` columns."""
    total_w = max(48, int(width))
    ratio = max(0.0, min(1.0, float(progress_ratio)))
    pct_str = f"{int(round(ratio * 100)):3d}%"
    header_left = _fit_visible(label or "Wall Breaker", total_w - len(pct_str) - 2)
    header_pad = " " * max(1, total_w - _display_width(header_left) - len(pct_str))
    header = (
        f"{_fg_rgb((56, 189, 248), header_left, bold=True)}{header_pad}{_fg_rgb((245, 158, 11), pct_str, bold=True)}"
        if color
        else f"{header_left}{header_pad}{pct_str}"
    )

    if completed:
        sprite_rows = (
            _render_halfblock_grid(_PROGRESS_COMPLETE_GRID, color=True)
            if color
            else list(_PROGRESS_COMPLETE_ASCII)
        )
    else:
        idx = frame_index % len(_PROGRESS_FRAMES_GRID)
        sprite_rows = (
            _render_halfblock_grid(_PROGRESS_FRAMES_GRID[idx], color=True)
            if color
            else list(_PROGRESS_FRAMES_ASCII[idx])
        )

    sprite_w = len(strip_ansi(sprite_rows[0]))
    available = max(0, total_w - sprite_w)
    cleared_cols = int(round(available * ratio))
    wall_cols = available - cleared_cols

    track_lines: list[str] = []
    for row_idx, sprite_row in enumerate(sprite_rows):
        left = _render_cleared_track(cleared_cols, row_idx, total_track_cols=max(1, available), color=color)
        right = _render_brick_wall(wall_cols, row_idx, color=color)
        track_lines.append(f"{left}{sprite_row}{right}")

    return [header, *track_lines]


class WallBreakerProgress:
    """Context manager displaying the speed-coupled Wall Breaker on TTY ``stderr``.

    Never writes to ``stdout``. Spawns a daemon refresh thread only when
    ``stream.isatty()`` and ``color`` are both enabled, joining cleanly and
    restoring cursor visibility on exit.
    """

    def __init__(
        self,
        total_steps: int,
        *,
        title: str = "",
        stream: Any = None,
        color: bool | None = None,
        width: int = 72,
    ) -> None:
        self.total_steps = max(1, int(total_steps))
        self.title = title or "Running"
        self.stream = sys.stderr if stream is None else stream
        self.color = supports_color(self.stream) if color is None else bool(color)
        self.width = max(48, int(width))

        isatty_fn = getattr(self.stream, "isatty", None)
        if callable(isatty_fn):
            try:
                is_tty = bool(isatty_fn())
            except Exception:
                is_tty = False
        else:
            is_tty = False
        self._interactive = bool(is_tty and self.color)

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

        self._completed = 0
        self._label = self.title
        self._finished = False
        self._summary = ""
        self._frame_index = 0
        self._rendered_lines = 0
        self._velocity = 0.0
        self._last_progress_ts = time.monotonic()

    def __enter__(self) -> WallBreakerProgress:
        self._last_progress_ts = time.monotonic()
        if self._interactive:
            with self._lock:
                self._write_raw("\033[?25l")
                self._draw_frame_locked()
            self._thread = threading.Thread(
                target=self._animation_loop,
                name="wall-breaker-progress",
                daemon=True,
            )
            self._thread.start()
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)
            self._thread = None

        with self._lock:
            if self._interactive:
                if exc_type is None and self._finished:
                    self._draw_frame_locked()
                self._write_raw("\033[?25h")
                self._flush()
            elif exc_type is None and self._finished and self._summary:
                self._write_raw(f"[DONE] {self._summary}\n")
                self._flush()

    def advance(self, label: str, *, completed: int | None = None) -> None:
        """Advance progress by 1 step (or to ``completed``) and update label."""
        now = time.monotonic()
        with self._lock:
            prev = self._completed
            if completed is None:
                self._completed = min(self.total_steps, prev + 1)
            else:
                self._completed = max(0, min(self.total_steps, int(completed)))
            delta = max(0, self._completed - prev)
            dt = max(0.01, now - self._last_progress_ts)
            if delta > 0:
                inst_velocity = delta / dt
                self._velocity = inst_velocity if self._velocity <= 0.0 else (0.5 * self._velocity + 0.5 * inst_velocity)
                self._last_progress_ts = now
            self._label = f"{self.title}: {label}" if (self.title and label) else (label or self.title)
            if self._interactive:
                self._draw_frame_locked()

    def note(self, status: str, text: str) -> None:
        """Emit a status note to ``self.stream`` without corrupting the progress bar."""
        badge = status.strip().upper() or "INFO"
        with self._lock:
            if self._interactive:
                self._clear_frame_locked()
                rgb = (132, 204, 22) if badge in {"OK", "DONE"} else ((239, 68, 68) if badge in {"ERR", "FAIL", "ERROR"} else (56, 189, 248))
                self._write_raw(f"{_fg_rgb(rgb, f'[{badge}]', bold=True)} {text}\n")
                self._draw_frame_locked()
            else:
                self._write_raw(f"[{badge}] {text}\n")
                self._flush()

    def finish(self, summary: str) -> None:
        """Mark progress complete and record the final summary line."""
        with self._lock:
            self._completed = self.total_steps
            self._finished = True
            self._summary = summary
            self._label = summary or self.title
            self._stop_event.set()
            if self._interactive:
                self._draw_frame_locked()

    def _current_velocity_locked(self) -> float:
        idle_elapsed = time.monotonic() - self._last_progress_ts
        if idle_elapsed > 0.75:
            return 0.0
        return self._velocity

    def _animation_loop(self) -> None:
        while not self._stop_event.is_set():
            with self._lock:
                if self._finished:
                    break
                interval = compute_frame_interval(self._current_velocity_locked())
                self._frame_index = (self._frame_index + 1) % len(_PROGRESS_FRAMES_GRID)
                self._draw_frame_locked()
            if self._stop_event.wait(interval):
                break

    def _clear_frame_locked(self) -> None:
        if self._rendered_lines <= 0:
            return
        self._write_raw(f"\033[{self._rendered_lines}A\r")
        for _ in range(self._rendered_lines):
            self._write_raw("\033[2K\n")
        self._write_raw(f"\033[{self._rendered_lines}A\r")
        self._rendered_lines = 0

    def _draw_frame_locked(self) -> None:
        ratio = self._completed / max(1, self.total_steps)
        lines = render_wall_breaker_frame(
            self._frame_index,
            ratio,
            label=self._label,
            width=self.width,
            color=True,
            completed=self._finished,
        )
        if self._rendered_lines > 0:
            self._write_raw(f"\033[{self._rendered_lines}A\r")
        for line in lines:
            self._write_raw(f"{line}\033[K\n")
        self._rendered_lines = len(lines)
        self._flush()

    def _write_raw(self, text: str) -> None:
        self.stream.write(text)

    def _flush(self) -> None:
        flush_fn = getattr(self.stream, "flush", None)
        if callable(flush_fn):
            try:
                flush_fn()
            except Exception:
                pass


__all__ = [
    "TAGLINE",
    "WallBreakerProgress",
    "compute_frame_interval",
    "render_config_panel",
    "render_doctor_panel",
    "render_home_screen",
    "render_logo",
    "render_wall_breaker_frame",
    "strip_ansi",
    "supports_color",
]
