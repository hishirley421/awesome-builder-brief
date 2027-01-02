"""Pure-stdlib Terminal UI for Awesome Builder Brief.

Provides TrueColor/256-color gradient wordmark rendering, boxed settings and
diagnostics panels, and the Wall Breaker (破墙者) pixel mascot & live
speed-coupled progress bar.

Mascot credit: Wall Breaker (破墙者) pixel mascot and velocity-coupled
animation cadence are inspired by ``总钻风 (custsly)`` on RunCat
RunnerGallery (Apache-2.0).
"""

from __future__ import annotations

import contextlib
import math
import os
import re
import select
import shutil
import sys
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, Sequence

try:
    import termios  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - Windows
    termios = None  # type: ignore[assignment]

try:
    import msvcrt  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - POSIX
    msvcrt = None  # type: ignore[assignment]

TAGLINE = "Awesome Builder Brief — Only for REAL Builders."

_ANSI_RE = re.compile(r"\x1b(?:\[[0-9;?]*[ -/]*[@-~]|\]8;[^;\x07\x1b]*;[^\x07\x1b]*(?:\x07|\x1b\\))")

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
    ("brief source", "Add or delete custom YouTube / blog URLs"),
    ("brief config", "Interactive setup wizard (or `brief config show`)"),
    ("brief doctor", "Live health scan: config, AI engines & connectivity"),
    ("brief update", "Fast-forward local git clone (--check to inspect only)"),
)

_QUICK_START: tuple[tuple[str, str], ...] = (
    ("brief config", "Set language, timezone, AI CLI / API key & model"),
    ("brief doctor", "Verify config, updates, AI engines & live connectivity"),
    ("brief morning", "Weekdays: X + GH/HN; Weekends: +Podcast & Blog lists & briefs"),
    ("brief deep", 'Paste any YouTube/blog URL (or brief deep "https://...")'),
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


def resolve_terminal_width(
    stream: Any = None,
    *,
    default: int = 88,
    min_width: int = 68,
    max_width: int = 104,
) -> int:
    """Resolve an ergonomic display width from ``COLUMNS`` or live terminal size."""
    raw_cols = (os.environ.get("COLUMNS") or "").strip()
    cols = 0
    if raw_cols:
        try:
            cols = int(raw_cols)
        except ValueError:
            cols = 0
    if cols <= 0:
        target = sys.stdout if stream is None else stream
        isatty_fn = getattr(target, "isatty", None)
        is_tty = False
        if callable(isatty_fn):
            try:
                is_tty = bool(isatty_fn())
            except Exception:
                is_tty = False
        if is_tty:
            try:
                cols = shutil.get_terminal_size((default, 24)).columns
            except Exception:
                cols = default
        else:
            return max(min_width, min(max_width, int(default)))
    usable = cols - 2 if cols > min_width + 2 else cols
    return max(min_width, min(max_width, usable))


def _collapse_home_display(text: str) -> str:
    """Collapse the current user's home prefix to ``~`` in human-facing panels."""
    val = str(text or "")
    try:
        home = str(Path.home())
    except Exception:
        return val
    if home and home not in ("/", "\\") and home in val:
        return val.replace(home, "~")
    return val


def _wrap_plain_text(text: str, max_width: int) -> list[str]:
    """Wrap plain text to ``max_width`` terminal columns with CJK awareness."""
    budget = max(8, int(max_width))
    clean = str(text or "").strip()
    if not clean:
        return [""]

    lines: list[str] = []
    cur: list[str] = []
    cur_w = 0

    # Tokenize into CJK chars, whitespace runs, and non-space runs so English words
    # wrap cleanly on spaces while CJK wraps cleanly between characters.
    tokens = re.findall(r"\s+|[\u2e80-\u9fff\uac00-\ud7af\uf900-\ufaff\uff00-\uffef]|[^\s\u2e80-\u9fff\uac00-\ud7af\uf900-\ufaff\uff00-\uffef]+", clean)
    for tok in tokens:
        if tok.isspace():
            if not cur:
                continue
            if cur_w + 1 <= budget:
                cur.append(" ")
                cur_w += 1
            else:
                lines.append("".join(cur).rstrip())
                cur = []
                cur_w = 0
            continue

        tok_w = _display_width(tok)
        if cur_w + tok_w <= budget:
            cur.append(tok)
            cur_w += tok_w
            continue

        if cur:
            lines.append("".join(cur).rstrip())
            cur = []
            cur_w = 0

        if tok_w <= budget:
            cur.append(tok)
            cur_w = tok_w
        else:
            # Break overlong token (e.g., long URL) cleanly by display width
            piece: list[str] = []
            piece_w = 0
            for ch in tok:
                cw = _char_display_width(ch)
                if piece and piece_w + cw > budget:
                    lines.append("".join(piece))
                    piece = [ch]
                    piece_w = cw
                else:
                    piece.append(ch)
                    piece_w += cw
            if piece:
                cur = piece
                cur_w = piece_w

    if cur:
        lines.append("".join(cur).rstrip())
    return lines or [""]


def _wrap_styled_text(text: str, max_width: int) -> list[str]:
    """Wrap ANSI-styled text to ``max_width`` display columns preserving SGR state."""
    budget = max(8, int(max_width))
    if _display_width(text) <= budget:
        return [text]

    # Split into styled atomic tokens (preserving SGR and OSC-8 sequences attached to characters)
    items: list[tuple[str, str]] = []  # (kind: 'space'|'cjk'|'word', styled_chunk)
    active_sgr: list[str] = []
    active_osc8_url: str = ""
    pos = 0
    raw = str(text or "")

    def _wrap_tok(tok_text: str) -> str:
        inner = f"{''.join(active_sgr)}{tok_text}\033[0m" if active_sgr else tok_text
        return _osc8_wrap(inner, active_osc8_url) if active_osc8_url else inner

    def _emit_plain(seg: str) -> None:
        if not seg:
            return
        toks = re.findall(
            r"\s+|[\u2e80-\u9fff\uac00-\ud7af\uf900-\ufaff\uff00-\uffef]|[^\s\u2e80-\u9fff\uac00-\ud7af\uf900-\ufaff\uff00-\uffef]+",
            seg,
        )
        for tok in toks:
            if tok.isspace():
                items.append(("space", " "))
            elif len(tok) == 1 and _char_display_width(tok) == 2:
                items.append(("cjk", _wrap_tok(tok)))
            else:
                items.append(("word", _wrap_tok(tok)))

    for match in _ANSI_RE.finditer(raw):
        _emit_plain(raw[pos : match.start()])
        seq = match.group(0)
        if seq.startswith("\033]8;"):
            # Extract URL between second `;` and terminator (`\033\\` or `\x07`)
            body = seq[4:]
            semi_idx = body.find(";")
            url_part = body[semi_idx + 1 :] if semi_idx >= 0 else ""
            if url_part.endswith("\033\\"):
                url_part = url_part[:-2]
            elif url_part.endswith("\x07"):
                url_part = url_part[:-1]
            active_osc8_url = url_part
        elif seq in ("\033[0m", "\033[m"):
            active_sgr.clear()
        elif seq.endswith("m"):
            active_sgr.append(seq)
        pos = match.end()
    _emit_plain(raw[pos:])

    no_line_start = frozenset("，。、；：！？）》】」』”’·…—.,;:!?)%]}")
    lines: list[str] = []
    cur: list[str] = []
    cur_w = 0
    for kind, chunk in items:
        if kind == "space":
            if not cur:
                continue
            if cur_w + 1 <= budget:
                cur.append(" ")
                cur_w += 1
            else:
                lines.append("".join(cur).rstrip())
                cur = []
                cur_w = 0
            continue

        cw = _display_width(chunk)
        if cur_w + cw <= budget:
            cur.append(chunk)
            cur_w += cw
            continue

        plain_chunk = strip_ansi(chunk)
        is_no_start = len(plain_chunk) == 1 and plain_chunk in no_line_start
        carried: list[str] = []
        if is_no_start and cur:
            while cur and cur[-1] == " ":
                cur.pop()
            if len(cur) > 1:
                tail_tok = cur[-1]
                tail_w = _display_width(tail_tok)
                if tail_w + cw <= budget:
                    cur.pop()
                    carried = [tail_tok]

        if cur:
            lines.append("".join(cur).rstrip())
            cur = []
            cur_w = 0

        if carried:
            cur = [*carried, chunk]
            cur_w = sum(_display_width(x) for x in cur)
            continue

        if cw <= budget:
            cur.append(chunk)
            cur_w = cw
        else:
            # Break overlong styled word (strip to plain and re-apply leading SGR if any)
            plain_word = strip_ansi(chunk)
            lead_m = re.match(r"^(?:\x1b\[[0-9;]*m)+", chunk)
            lead = lead_m.group(0) if lead_m else ""
            tail = "\033[0m" if lead else ""
            piece: list[str] = []
            pw = 0
            for ch in plain_word:
                w = _char_display_width(ch)
                if piece and pw + w > budget:
                    lines.append(f"{lead}{''.join(piece)}{tail}")
                    piece = [ch]
                    pw = w
                else:
                    piece.append(ch)
                    pw += w
            if piece:
                cur = [f"{lead}{''.join(piece)}{tail}"]
                cur_w = pw

    if cur:
        lines.append("".join(cur).rstrip())
    return lines or [""]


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


def supports_osc8(env: Mapping[str, str] | None = None) -> bool:
    """Return True when the active terminal emulator reliably supports OSC-8 hyperlinks.

    Explicitly disables OSC-8 on macOS built-in ``Apple_Terminal`` (which lacks
    OSC-8 click support and can render raw escape artifacts) while enabling it
    on modern macOS/Windows/Linux terminals (iTerm2, Ghostty, Warp, WezTerm,
    Kitty, VS Code/Cursor, Windows Terminal, GNOME/VTE, Konsole).
    """
    env_map = os.environ if env is None else env
    if (env_map.get("NO_COLOR") or "") != "":
        return False
    term = str(env_map.get("TERM") or "").strip().lower()
    if term == "dumb":
        return False
    term_prog = str(env_map.get("TERM_PROGRAM") or "").strip().lower()
    if term_prog == "apple_terminal":
        return False
    if term_prog in {"iterm.app", "ghostty", "wezterm", "warpterminal", "vscode", "hyper", "rio", "tabby"}:
        return True
    if any(
        (env_map.get(k) or "").strip()
        for k in ("WT_SESSION", "KITTY_WINDOW_ID", "WEZTERM_EXECUTABLE", "GHOSTTY_RESOURCES_DIR", "VTE_VERSION", "KONSOLE_VERSION")
    ):
        return True
    return False


def _osc8_wrap(text: str, url: str) -> str:
    if not url or not text:
        return text
    return f"\033]8;;{url}\033\\{text}\033]8;;\033\\"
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


def _render_halfblock_cell(top_ch: str, bot_ch: str, *, color: bool = True) -> str | None:
    top_rgb = _PALETTE.get(top_ch)
    bot_rgb = _PALETTE.get(bot_ch)
    if top_rgb is None and bot_rgb is None:
        return None
    if not color:
        if top_rgb is not None and bot_rgb is not None:
            return "█"
        return "▀" if top_rgb is not None else "▄"
    if top_rgb is not None and bot_rgb is not None:
        if top_rgb == bot_rgb:
            r, g, b = top_rgb
            return f"\033[38;2;{r};{g};{b}m█\033[0m"
        tr, tg, tb = top_rgb
        br, bg, bb = bot_rgb
        return f"\033[38;2;{tr};{tg};{tb};48;2;{br};{bg};{bb}m▀\033[0m"
    if top_rgb is not None:
        r, g, b = top_rgb
        return f"\033[38;2;{r};{g};{b}m▀\033[0m"
    assert bot_rgb is not None
    r, g, b = bot_rgb
    return f"\033[38;2;{r};{g};{b}m▄\033[0m"


def _render_halfblock_grid(grid: Sequence[str], *, color: bool = True) -> list[str]:
    if len(grid) % 2 != 0:
        raise ValueError("Half-block pixel grid must have an even number of rows.")
    rows: list[str] = []
    for row_idx in range(0, len(grid), 2):
        top_row = grid[row_idx]
        bot_row = grid[row_idx + 1]
        if len(top_row) != len(bot_row):
            raise ValueError("Half-block pixel rows must have uniform width.")
        cells = [
            _render_halfblock_cell(top_ch, bot_ch, color=color) or " "
            for top_ch, bot_ch in zip(top_row, bot_row)
        ]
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
    wrap_keys: frozenset[str] = frozenset(
        {
            "Note",
            "Hint",
            "  Hint",
            "Tip",
            "Modes",
            "Config",
            "Interactive Setup",
            "Advanced / BYOK",
            "Set Language",
            "Set Timezone",
            "Syntax",
            "Wizard",
            "Custom X List",
            "Local / Obsidian",
            "Push Hook",
            "Retention",
            "Frequencies",
            "Schedules",
            "Source Caps",
            "GH/HN Cadence",
            "Quick Overrides",
            "BYOK X List",
            "Obsidian Vault",
            "Inspect All",
        }
    ),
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
    all_keys = [k for _, sec_rows in sections for k, _ in sec_rows]
    max_key_w = max((_display_width(k) for k in all_keys), default=18)
    if box_w >= 80:
        key_col = min(max(18, max_key_w), 27)
    else:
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
            k_pad = " " * max(0, key_col - _display_width(k_fit))
            k_rendered = _fg_rgb((148, 163, 184), k_fit) if color else k_fit
            if k in wrap_keys and _display_width(v) > val_budget:
                wrapped_vals = _wrap_styled_text(v, val_budget)
                for w_idx, w_line in enumerate(wrapped_vals):
                    if w_idx == 0:
                        row_content = f"{k_rendered}{k_pad} {w_line}"
                    else:
                        row_content = f"{' ' * key_col} {w_line}"
                    lines.append(_format_box_row(row_content, width=box_w, border_rgb=border_rgb, color=color))
            else:
                v_fit = _fit_visible(v, val_budget)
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


def _render_tagline(*, color: bool = True, framed: bool = False) -> str:
    """Render the tagline in Hero-matched pixel-accent colors (mirroring README)."""
    if not color:
        return f"---  {TAGLINE}  ---" if framed else TAGLINE

    title_text, sep, slogan_text = TAGLINE.partition(" — ")
    styled_title = _gradient_line(title_text, color=True, bold=True)
    if sep:
        before_real, real_tok, after_real = slogan_text.partition("REAL")
        if real_tok:
            styled_slogan = (
                _fg_rgb((56, 189, 248), before_real, bold=True)
                + _fg_rgb((245, 158, 11), real_tok, bold=True)
                + _fg_rgb((56, 189, 248), after_real, bold=True)
            )
        else:
            styled_slogan = _fg_rgb((56, 189, 248), slogan_text, bold=True)
        core = f"{styled_title}{_fg_rgb((100, 116, 139), sep)}{styled_slogan}"
    else:
        core = styled_title

    if not framed:
        return core

    left_bar = _fg_rgb((245, 158, 11), "▪━━", bold=True)
    right_bar = _fg_rgb((59, 130, 246), "━━▪", bold=True)
    return f"{left_bar}  {core}  {right_bar}"


def render_logo(*, color: bool = True) -> str:
    """Render the gradient ``BRIEF`` ASCII wordmark and pixel-accent tagline."""
    rendered_logo = [_gradient_line(row, color=color, bold=True) for row in _LOGO_LINES]
    tagline = _render_tagline(color=color, framed=False)
    return "\n".join(rendered_logo + ["", tagline])


_TRUTHY_ENV_VALUES = frozenset({"1", "true", "yes", "on"})
_HOME_HERO_GAP = 6

# Additional 12x6 half-block arcade sprites for smooth Mario-style run & jump cycles
# (hard hat anchored on local cols 2..5, matching _PROGRESS_FRAMES_GRID[0, 2, 3]).
_HOME_RUN_FRAME_A: tuple[str, ...] = (
    "..HHHH......",
    "..BBBB......",
    "..SSES...M..",
    ".VVVVGGWWM..",
    "..TTTT...M..",
    "KK....KK....",
)

_HOME_RUN_FRAME_B: tuple[str, ...] = (
    "..HHHH......",
    "..BBBB......",
    "..SSES..MM..",
    ".VVVVGGWW...",
    "..TTTT......",
    "...KK.KK....",
)

_HOME_JUMP_FRAME: tuple[str, ...] = (
    "..HHHH..MMM.",
    "..BBBB..MWM.",
    "..SSES.GGW..",
    ".VVVVVV.....",
    "..TTTT......",
    ".KK...KK....",
)

# 13 crisp hammer-strike slices across the 35-col BRIEF brick wall
# (B: 3 hits, R: 3 hits, I: 1 snap hit, E: 3 hits, F: 3 hits).
_HOME_STRIKE_CHUNKS: tuple[tuple[int, int], ...] = (
    (0, 3),
    (3, 6),
    (6, 8),
    (8, 11),
    (11, 14),
    (14, 16),
    (16, 19),
    (19, 22),
    (22, 25),
    (25, 27),
    (27, 30),
    (30, 33),
    (33, 35),
)

# Deterministic Mario brick-shatter particle templates: (dx, start_py, vx, vy, kind, ttl)
# kind: 'brick' tumbles L/R along parabola; 'spark' flashes Y/O near hammer impact.
_HOME_SMASH_PARTICLES: tuple[tuple[float, float, float, float, str, int], ...] = (
    (0.0, 2.5, 0.85, -1.85, "brick", 6),
    (1.0, 4.5, 1.45, -1.45, "brick", 6),
    (0.5, 6.5, 0.55, -1.25, "brick", 5),
    (1.5, 8.0, 1.15, -1.05, "brick", 5),
    (0.5, 4.0, 0.70, -1.10, "spark", 2),
    (1.2, 5.5, 1.20, -0.35, "spark", 2),
    (-0.2, 7.0, -0.35, -0.80, "spark", 2),
)

_HOME_CRUMBLE_PARTICLES: tuple[tuple[float, float, float, float, str, int], ...] = (
    (0.2, 1.2, 0.80, -1.05, "brick", 5),
    (1.4, 2.8, 1.35, -0.75, "brick", 5),
)

_HOME_FINALE_PARTICLES: tuple[tuple[float, float, float, float, str, int], ...] = (
    (0.5, 1.5, 1.65, -2.05, "brick", 7),
    (1.0, 3.5, 2.15, -1.70, "brick", 7),
    (0.0, 5.5, 1.25, -1.55, "brick", 6),
    (1.5, 7.5, 1.85, -1.20, "brick", 6),
    (0.8, 2.5, 1.35, -1.35, "spark", 3),
    (1.6, 4.5, 1.80, -0.60, "spark", 3),
    (0.4, 6.5, 0.90, -0.90, "spark", 3),
)


def _env_is_truthy(env_map: Mapping[str, str], key: str) -> bool:
    return str(env_map.get(key) or "").strip().lower() in _TRUTHY_ENV_VALUES


def should_animate_home_screen(
    stream: Any = None,
    env: Mapping[str, str] | None = None,
    *,
    min_rows: int = 10,
    min_cols: int = 68,
) -> bool:
    """Return True when bare ``brief`` should play the Wall Breaker intro animation."""
    target = sys.stdout if stream is None else stream
    env_map = os.environ if env is None else env
    if not supports_color(target, env_map):
        return False
    if _env_is_truthy(env_map, "CI") or _env_is_truthy(env_map, "BUILDER_BRIEF_NO_ANIM"):
        return False
    try:
        size = shutil.get_terminal_size((84, 24))
        cols, rows = size.columns, size.lines
    except Exception:
        cols, rows = 84, 24
    return rows >= max(6, int(min_rows)) and cols >= max(57, int(min_cols))


def _render_home_hero_lines(*, color: bool = True, width: int = 72) -> list[str]:
    """Render the static 6-row ``BRIEF`` + perched Wall Breaker hero lockup."""
    box_w = max(68, int(width))
    logo_rows = [_gradient_line(row, color=color, bold=True) for row in _LOGO_LINES]
    logo_w = max(_display_width(row) for row in _LOGO_LINES)

    mascot_rows = (
        _render_halfblock_grid(_HOME_MASCOT_GRID, color=True)
        if color
        else list(_HOME_MASCOT_ASCII)
    )
    mascot_w = _display_width(mascot_rows[0])
    mascot_offset = max(0, len(logo_rows) - len(mascot_rows))

    # Align BRIEF (35 cols) + gap (6 cols) + Wall Breaker (16 cols) = 57 cols
    # horizontally so they match the 57-col framed pixel tagline underneath,
    # centered over the Commands box with a clean breathing row before the frame.
    hero_w = logo_w + _HOME_HERO_GAP + mascot_w
    hero_pad = " " * max(0, (box_w - hero_w) // 2)
    hero_lines: list[str] = []
    for idx, logo_row in enumerate(logo_rows):
        if idx >= mascot_offset:
            m_row = mascot_rows[idx - mascot_offset]
            hero_lines.append(f"{hero_pad}{logo_row}{' ' * _HOME_HERO_GAP}{m_row}")
        else:
            hero_lines.append(f"{hero_pad}{logo_row}")
    return hero_lines


def _render_brick_cell(row_idx: int, col_idx: int, *, color: bool) -> str:
    if not color:
        return "#"
    dark = _PALETTE["R"]
    light = _PALETTE["L"]
    is_light = ((col_idx + row_idx) % 2) == 0
    tr, tg, tb = light if is_light else dark
    br, bg, bb = dark if is_light else light
    return f"\033[38;2;{tr};{tg};{tb};48;2;{br};{bg};{bb}m▀\033[0m"


def _render_cracked_brick_cell(row_idx: int, col_idx: int, *, color: bool) -> str:
    if not color:
        return ":"
    dark = _PALETTE["R"]
    crack = _PALETTE["E"]
    is_top_brick = ((col_idx + row_idx) % 2) == 0
    tr, tg, tb = dark if is_top_brick else crack
    br, bg, bb = crack if is_top_brick else dark
    return f"\033[38;2;{tr};{tg};{tb};48;2;{br};{bg};{bb}m▀\033[0m"


def _composite_mario_hero_frame(
    *,
    wall_hp: Sequence[Sequence[int]],
    sprite_grid: Sequence[str] | None,
    sprite_x: int,
    sprite_y_offset: int,
    particles: Sequence[list[Any]],
    logo_x0: int,
    stage_w: int,
    logo_cells: Sequence[Sequence[str]],
    color: bool,
) -> list[str]:
    """Composite one 6-row Mario wall-carving frame using a 12-pixel-tall foreground layer."""
    term_rows = len(_LOGO_LINES)
    logo_w = len(_LOGO_LINES[0])
    px_rows = term_rows * 2

    # 1. Background layer: intact/cracked brick tilemap covering uncarved BRIEF glyphs.
    bg: list[list[str]] = [[" "] * stage_w for _ in range(term_rows)]
    for r in range(term_rows):
        hp_row = wall_hp[r]
        glyph_row = logo_cells[r]
        bg_row = bg[r]
        for c in range(logo_w):
            sx = logo_x0 + c
            if sx >= stage_w:
                break
            hp = hp_row[c]
            if hp >= 2:
                bg_row[sx] = _render_brick_cell(r, c, color=color)
            elif hp == 1:
                bg_row[sx] = _render_cracked_brick_cell(r, c, color=color)
            else:
                bg_row[sx] = glyph_row[c]

    # 2. 12-pixel-tall foreground layer: parabolic debris/sparks first, then mascot sprite on top.
    fg: list[list[str]] = [["."] * stage_w for _ in range(px_rows)]
    for part in particles:
        px = int(round(part[0]))
        py = int(round(part[1]))
        if 0 <= py < px_rows and 0 <= px < stage_w:
            kind = part[4]
            ttl = int(part[5])
            if kind == "brick":
                fg[py][px] = "L" if (ttl % 2 == 0) else "R"
            elif kind == "spark":
                fg[py][px] = "Y" if (ttl % 2 == 0) else "O"
            else:
                fg[py][px] = str(kind)

    if sprite_grid is not None:
        base_py = px_rows - len(sprite_grid) + sprite_y_offset
        for local_py, s_row in enumerate(sprite_grid):
            py = base_py + local_py
            if not (0 <= py < px_rows):
                continue
            fg_row = fg[py]
            for local_px, ch in enumerate(s_row):
                if ch == ".":
                    continue
                px = sprite_x + local_px
                if 0 <= px < stage_w:
                    fg_row[px] = ch

    # 3. Merge half-block foreground onto background and trim trailing plain spaces.
    lines: list[str] = []
    for r in range(term_rows):
        top_px = fg[r * 2]
        bot_px = fg[r * 2 + 1]
        bg_row = bg[r]
        merged: list[str] = []
        for c in range(stage_w):
            cell = _render_halfblock_cell(top_px[c], bot_px[c], color=color)
            merged.append(bg_row[c] if cell is None else cell)
        end = len(merged)
        while end > 0 and merged[end - 1] == " ":
            end -= 1
        lines.append("".join(merged[:end]))
    return lines


def build_home_intro_frames(*, width: int = 72, color: bool = True) -> list[tuple[list[str], float]]:
    """Build a smooth Mario-style Wall Breaker wall-carving intro storyboard (~2.9s).

    The mascot sprints in from the left runway, continuously hammers through the
    35-column pixel brick wall across 13 strikes with cracked-brick fractures and
    parabolic flying rubble, jogs across the gap, executes a victory jump into
    its final perched stance, and lands on the exact 6-row hero rendered by
    :func:`render_home_screen` with ``delay=0.0``.
    """
    box_w = max(68, int(width))
    logo_w = len(_LOGO_LINES[0])
    mascot_final_w = len(_HOME_MASCOT_GRID[0])
    hero_w = logo_w + _HOME_HERO_GAP + mascot_final_w
    logo_x0 = max(0, (box_w - hero_w) // 2)
    stage_w = min(box_w, logo_x0 + hero_w)
    denom = max(1, logo_w - 1)

    # Precompute styled BRIEF glyphs so revealed letters keep exact final gradient stops.
    logo_cells: list[list[str]] = []
    for raw_logo_row in _LOGO_LINES:
        row_glyphs: list[str] = []
        for col_idx, ch in enumerate(raw_logo_row):
            if ch == " ":
                row_glyphs.append(" ")
            elif color:
                r, g, b = _interpolate_gradient(col_idx / denom)
                row_glyphs.append(f"\033[1;38;2;{r};{g};{b}m{ch}\033[0m")
            else:
                row_glyphs.append(ch)
        logo_cells.append(row_glyphs)

    wall_hp: list[list[int]] = [[2] * logo_w for _ in range(len(_LOGO_LINES))]
    particles: list[list[Any]] = []
    frames: list[tuple[list[str], float]] = []

    def _tick_particles() -> None:
        nxt: list[list[Any]] = []
        for part in particles:
            part[0] += part[2]
            part[1] += part[3]
            part[3] += 0.48
            part[5] -= 1
            if part[5] > 0 and -1.0 <= part[1] < 12.5:
                nxt.append(part)
        particles[:] = nxt

    def _spawn(origin_x: float, templates: Sequence[tuple[float, float, float, float, str, int]]) -> None:
        for dx, py, vx, vy, kind, ttl in templates:
            particles.append([origin_x + dx, py, vx, vy, kind, ttl])

    def _emit(
        sprite_grid: Sequence[str] | None,
        sprite_rel_x: int,
        delay: float,
        *,
        y_offset: int = 0,
    ) -> None:
        frame_lines = _composite_mario_hero_frame(
            wall_hp=wall_hp,
            sprite_grid=sprite_grid,
            sprite_x=logo_x0 + sprite_rel_x,
            sprite_y_offset=y_offset,
            particles=particles,
            logo_x0=logo_x0,
            stage_w=stage_w,
            logo_cells=logo_cells,
            color=color,
        )
        frames.append((frame_lines, delay))
        _tick_particles()

    # Phase 1: Solid brick wall establishes, then Wall Breaker sprints in from the left.
    _emit(None, 0, 0.075)
    run_phase = 0
    body_rel_x = -14
    for step_x in range(-14, -6):
        body_rel_x = step_x
        sprite = _HOME_RUN_FRAME_A if (run_phase % 2 == 0) else _HOME_RUN_FRAME_B
        bounce = 0 if (run_phase % 2 == 0) else -1
        _emit(sprite, body_rel_x, 0.032, y_offset=bounce)
        run_phase += 1

    # Phase 2: Continuous Mario "凿凿凿" hammering across all 13 wall slices (B->R->I->E->F).
    for idx, (c_start, c_end) in enumerate(_HOME_STRIKE_CHUNKS):
        target_x = c_start - 7
        while body_rel_x < target_x:
            body_rel_x = min(target_x, body_rel_x + 2)
            sprite = _HOME_RUN_FRAME_A if (run_phase % 2 == 0) else _HOME_RUN_FRAME_B
            bounce = 0 if (run_phase % 2 == 0) else -1
            _emit(sprite, body_rel_x, 0.030, y_offset=bounce)
            run_phase += 1

        # 2a. Overhead wind-up (offset -2 keeps boots planted on exact same column).
        _emit(_PROGRESS_FRAMES_GRID[1], body_rel_x - 2, 0.034)

        # 2b. SMASH! Lower/mid bricks shatter immediately; upper rows and leading edge crack.
        for c in range(c_start, c_end):
            for r in range(2, len(_LOGO_LINES)):
                wall_hp[r][c] = 0
            for r in range(0, 2):
                wall_hp[r][c] = min(wall_hp[r][c], 1)
        if c_end < logo_w:
            for r in range(1, 5):
                wall_hp[r][c_end] = min(wall_hp[r][c_end], 1)
        is_final_slice = idx == len(_HOME_STRIKE_CHUNKS) - 1
        _spawn(float(logo_x0 + c_start), _HOME_FINALE_PARTICLES if is_final_slice else _HOME_SMASH_PARTICLES)
        _emit(_PROGRESS_FRAMES_GRID[2], body_rel_x, 0.040)

        # 2c. Crumble follow-through: upper cracked rows finish shattering with falling rubble.
        for c in range(c_start, c_end):
            for r in range(0, 2):
                wall_hp[r][c] = 0
        _spawn(float(logo_x0 + c_start), _HOME_CRUMBLE_PARTICLES)
        _emit(_PROGRESS_FRAMES_GRID[3], body_rel_x, 0.034)
        if is_final_slice:
            _emit(_HOME_RUN_FRAME_A, body_rel_x, 0.038)

    # Phase 3: Smooth victory jog across the right gap, then Mario victory jump into resting stance.
    jump_rel_x = 43
    while body_rel_x < jump_rel_x:
        body_rel_x = min(jump_rel_x, body_rel_x + 2)
        sprite = _HOME_RUN_FRAME_A if (run_phase % 2 == 0) else _HOME_RUN_FRAME_B
        bounce = 0 if (run_phase % 2 == 0) else -1
        _emit(sprite, body_rel_x, 0.030, y_offset=bounce)
        run_phase += 1

    # Classic Mario air-jump arc (-2 -> -4 -> -5 peak with stars -> -4 -> -2 -> landing thud).
    _emit(_HOME_JUMP_FRAME, jump_rel_x, 0.038, y_offset=-2)
    _spawn(
        float(logo_x0 + jump_rel_x + 4),
        (
            (-1.5, 2.0, -0.7, -0.9, "Y", 3),
            (0.0, 1.0, 0.0, -1.1, "Y", 3),
            (1.8, 2.0, 0.8, -0.9, "Y", 3),
        ),
    )
    _emit(_HOME_JUMP_FRAME, jump_rel_x, 0.042, y_offset=-4)
    _emit(_PROGRESS_COMPLETE_GRID, jump_rel_x, 0.052, y_offset=-5)
    _emit(_PROGRESS_COMPLETE_GRID, jump_rel_x, 0.038, y_offset=-4)
    _emit(_HOME_JUMP_FRAME, jump_rel_x, 0.038, y_offset=-2)

    # Touchdown in exact resting mascot position with subtle boot dust puffs.
    _spawn(
        float(logo_x0 + logo_w + _HOME_HERO_GAP),
        (
            (0.5, 11.0, -0.6, -0.5, "L", 2),
            (11.5, 11.0, 0.6, -0.5, "R", 2),
        ),
    )
    _emit(_HOME_MASCOT_GRID, logo_w + _HOME_HERO_GAP, 0.064, y_offset=0)

    # Exact final resting hero frame matching render_home_screen() character-for-character.
    frames.append((_render_home_hero_lines(color=color, width=width), 0.0))
    return frames


@contextlib.contextmanager
def _home_intro_key_waiter() -> Iterator[Callable[[float], bool]]:
    """Yield a cancellable ``wait(delay_s) -> skipped`` function for home intro playback."""
    stdin = sys.stdin
    isatty_fn = getattr(stdin, "isatty", None)
    stdin_is_tty = False
    if callable(isatty_fn):
        try:
            stdin_is_tty = bool(isatty_fn())
        except Exception:
            stdin_is_tty = False

    if stdin_is_tty and termios is not None:
        fd: int | None = None
        old_attrs: Any = None
        try:
            fd = stdin.fileno()
            old_attrs = termios.tcgetattr(fd)
            new_attrs = termios.tcgetattr(fd)
            # Non-canonical + no-echo so a single keypress skips cleanly without echoing,
            # while keeping ISIG intact so Ctrl+C still raises KeyboardInterrupt.
            new_attrs[3] = new_attrs[3] & ~(termios.ICANON | termios.ECHO)
            new_attrs[6][termios.VMIN] = 1
            new_attrs[6][termios.VTIME] = 0
            termios.tcsetattr(fd, termios.TCSADRAIN, new_attrs)
        except Exception:
            fd = None
            old_attrs = None

        if fd is not None and old_attrs is not None:
            def _wait_posix(delay: float) -> bool:
                remaining = max(0.0, float(delay))
                if remaining <= 0.0:
                    return False
                ready, _, _ = select.select([fd], [], [], remaining)
                if not ready:
                    return False
                try:
                    os.read(fd, 64)
                    while select.select([fd], [], [], 0.0)[0]:
                        if not os.read(fd, 64):
                            break
                except OSError:
                    pass
                return True

            try:
                yield _wait_posix
            finally:
                try:
                    termios.tcsetattr(fd, termios.TCSADRAIN, old_attrs)
                except Exception:
                    pass
            return

    if stdin_is_tty and msvcrt is not None:
        def _wait_windows(delay: float) -> bool:
            deadline = time.monotonic() + max(0.0, float(delay))
            while True:
                if msvcrt.kbhit():
                    saw_ctrl_c = False
                    while msvcrt.kbhit():
                        try:
                            ch = msvcrt.getwch()
                        except Exception:
                            break
                        if ch == "\x03":
                            saw_ctrl_c = True
                    if saw_ctrl_c:
                        raise KeyboardInterrupt
                    return True
                remaining = deadline - time.monotonic()
                if remaining <= 0.0:
                    return False
                time.sleep(min(0.015, remaining))

        yield _wait_windows
        return

    def _wait_sleep(delay: float) -> bool:
        if delay > 0.0:
            time.sleep(delay)
        return False

    yield _wait_sleep


def render_home_screen_interactive(
    *,
    stream: Any = None,
    width: int = 72,
    color: bool | None = None,
    animate: bool | None = None,
    env: Mapping[str, str] | None = None,
    sleep_or_wait: Callable[[float], bool] | None = None,
) -> None:
    """Render bare ``brief`` home screen, playing the Wall Breaker intro on color TTYs."""
    target = sys.stdout if stream is None else stream
    use_color = supports_color(target, env) if color is None else bool(color)
    box_w = max(68, int(width))
    hero_w = len(_LOGO_LINES[0]) + _HOME_HERO_GAP + len(_HOME_MASCOT_GRID[0])
    required_cols = max(68, ((box_w - hero_w) // 2) + hero_w)
    do_animate = (
        should_animate_home_screen(target, env, min_cols=required_cols) and use_color
        if animate is None
        else bool(animate and use_color)
    )
    full_screen = render_home_screen(color=use_color, width=width)

    def _flush() -> None:
        flush_fn = getattr(target, "flush", None)
        if callable(flush_fn):
            try:
                flush_fn()
            except Exception:
                pass

    if not do_animate:
        target.write(f"{full_screen}\n")
        _flush()
        return

    frames = build_home_intro_frames(width=width, color=True)
    final_hero = frames[-1][0]
    hero_height = len(final_hero)
    rest_lines = full_screen.splitlines()[hero_height:]
    rest_block = "\n".join(rest_lines) + "\n" if rest_lines else ""

    def _draw_hero(lines: Sequence[str], *, rewind: bool) -> None:
        prefix = f"\033[{hero_height}A\r" if rewind else ""
        payload = prefix + "".join(f"{line}\033[K\n" for line in lines)
        target.write(payload)
        _flush()

    rendered_hero = False
    drew_final_hero = False
    wrote_rest = False
    cursor_hidden = False

    wait_ctx = contextlib.nullcontext(sleep_or_wait) if sleep_or_wait is not None else _home_intro_key_waiter()
    try:
        cursor_hidden = True
        target.write("\033[?25l")
        _flush()
        with wait_ctx as wait_fn:
            for hero_lines, delay in frames[:-1]:
                _draw_hero(hero_lines, rewind=rendered_hero)
                rendered_hero = True
                if delay > 0.0 and wait_fn(delay):
                    break
        _draw_hero(final_hero, rewind=rendered_hero)
        rendered_hero = True
        drew_final_hero = True
        if rest_block:
            target.write(rest_block)
            wrote_rest = True
            _flush()
    except KeyboardInterrupt:
        if not drew_final_hero:
            _draw_hero(final_hero, rewind=rendered_hero)
            rendered_hero = True
            drew_final_hero = True
        if rest_block and not wrote_rest:
            target.write(rest_block)
            wrote_rest = True
            _flush()
        raise
    finally:
        if cursor_hidden:
            target.write("\033[?25h")
            _flush()


def render_home_screen(*, color: bool = True, width: int = 72) -> str:
    """Render the bare ``brief`` home screen with aligned Wall Breaker lockup and 6 commands."""
    box_w = max(68, int(width))
    hero_lines = _render_home_hero_lines(color=color, width=box_w)

    tagline_line = _render_tagline(color=color, framed=True)
    tag_pad = " " * max(0, (box_w - _display_width(tagline_line)) // 2)
    header_lines = [*hero_lines, "", f"{tag_pad}{tagline_line}", ""]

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
    cmd_w = max(len(ex_cmd) for ex_cmd, _ in _QUICK_START)
    for ex_cmd, ex_desc in _QUICK_START:
        cmd_part = f"  {ex_cmd:<{cmd_w}}"
        if color:
            qs_lines.append(f"{_fg_rgb((59, 130, 246), cmd_part)}  {_fg_rgb((148, 163, 184), ex_desc)}")
        else:
            qs_lines.append(f"{cmd_part}  {ex_desc}")

    return "\n".join([*header_lines, *box_lines, *qs_lines])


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
                ("Local Archive", _collapse_home_display(str(deliv_cfg.get("local_dir") or "~/.awesome-builder-brief/digests"))),
                ("Retention", f"{ret_days}d" if ret_days > 0 else "off"),
                ("Hook Command", cmd_set),
            ],
        ),
        (
            "Customize",
            [
                ("Interactive Setup", "brief config  (language, TZ, AI engine, model & YT fallback)"),
                ("Advanced / BYOK", "brief config set <key> <value>  (run `brief config set` for keys)"),
            ],
        ),
    ]
    return _build_sectioned_box(f"BRIEF Config (v{version})", sections, width=width, color=color)


def render_config_set_guide(*, version: str, color: bool = True, width: int = 80) -> str:
    """Render a clean grouped key guide when running bare ``brief config set``."""
    sections: list[tuple[str, list[tuple[str, str]]]] = [
        (
            "Usage",
            [
                ("Syntax", "brief config set <key> <value>"),
                ("Wizard", "Run `brief config` instead for language, TZ, AI engine & YT fallback"),
            ],
        ),
        (
            "BYOK & Delivery",
            [
                ("Custom X List", "x.list_id <id> | x.mode <central_feed|byok>"),
                ("Local / Obsidian", "delivery.mode local_file | delivery.local_dir <path>"),
                ("Push Hook", 'delivery.mode custom_command | delivery.command "<cmd>"'),
                ("Retention", "delivery.retention_days <days> (0 disables auto-prune)"),
            ],
        ),
        (
            "Pipelines & Schedule",
            [
                ("Frequencies", "x.frequency | podcast.frequency | blog.frequency | gh_hn.frequency"),
                ("Schedules", "morning.schedule_time <HH:MM> | morning.include_weekly_on_weekend <bool>"),
                ("Source Caps", "x.per_account_cap | podcast.per_channel_cap | blog.per_blog_cap"),
                ("GH/HN Cadence", "gh_hn.since <auto|daily|weekly>"),
            ],
        ),
        (
            "Profile & Examples",
            [
                ("Quick Overrides", "language <en|zh|bilingual:lang> | timezone <IANA> | platform <name>"),
                ("BYOK X List", "brief config set x.list_id 123456789 && brief config set x.mode byok"),
                ("Obsidian Vault", "brief config set delivery.local_dir ~/Obsidian/BuilderBrief"),
                ("Inspect All", "brief config show --json"),
            ],
        ),
    ]
    return _build_sectioned_box(f"BRIEF Config Set (v{version})", sections, width=width, color=color)


def _format_status_badge(ok: bool, text: str, *, color: bool) -> str:
    if not color:
        return f"[{'OK' if ok else 'WARN'}] {text}"
    rgb = (132, 204, 22) if ok else (239, 68, 68)
    tag = "OK" if ok else "FAIL"
    return f"{_fg_rgb(rgb, f'[{tag}]', bold=True)} {text}"


def _format_engine_badge(status: str, text: str, *, color: bool) -> str:
    is_ready = (status or "").strip().lower() == "ready"
    tag = "OK" if is_ready else "WARN"
    if not color:
        return f"[{tag}] {text}"
    rgb = (132, 204, 22) if is_ready else (245, 158, 11)
    return f"{_fg_rgb(rgb, f'[{tag}]', bold=True)} {text}"


def render_doctor_panel(report: Mapping[str, Any], *, version: str, color: bool = True, width: int = 72) -> str:
    """Render environment, AI engines, key readiness, and live connectivity diagnostics in a box."""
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
    ]
    update_info = report.get("update")
    if isinstance(update_info, Mapping) and update_info.get("update_available") and update_info.get("latest_version"):
        latest_ver = str(update_info.get("latest_version")).strip().lstrip("vV")
        env_rows.append(
            ("Update", _format_engine_badge("warn", f"v{latest_ver} available — run `brief update`", color=color))
        )
    env_rows.extend(
        [
            ("Python", _format_status_badge(py_ok, py_ver or "unknown", color=color)),
            ("User Dir", _collapse_home_display(str(report.get("user_dir") or "~/.awesome-builder-brief"))),
            ("Config", _format_status_badge(cfg_ok, _collapse_home_display(cfg_status), color=color)),
            ("Timezone / Lang", f"{tz_label} | {report.get('language', 'en')}"),
            ("Modes", mode_summary),
            ("Retention", str(report.get("retention_label") or "7d")),
        ]
    )

    engine_rows: list[tuple[str, str]] = []
    ai_engines = report.get("ai_engines") or []
    if isinstance(ai_engines, Sequence):
        for entry in ai_engines:
            if isinstance(entry, Mapping):
                lbl = str(entry.get("label") or entry.get("id") or "engine")
                st = str(entry.get("status") or "unauthenticated")
                det = str(entry.get("detail") or st)
                engine_rows.append((lbl, _format_engine_badge(st, det, color=color)))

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
    if engine_rows:
        sections.append(("AI Engines", engine_rows))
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


def render_update_panel(result: Mapping[str, Any], *, version: str, color: bool = True, width: int = 72) -> str:
    """Render ``brief update`` / ``brief update --check`` results in an aligned boxed panel."""
    ok = bool(result.get("ok", False))
    status = str(result.get("status") or "unknown").strip().lower()
    check_only = bool(result.get("check_only", False))
    is_git_repo = bool(result.get("is_git_repo", False))
    cur_ver = str(result.get("current_version") or version).strip().lstrip("vV")
    upd_ver = str(result.get("updated_version") or cur_ver).strip().lstrip("vV")
    latest_ver_raw = result.get("latest_version")
    latest_ver = str(latest_ver_raw).strip().lstrip("vV") if latest_ver_raw else ""

    if not ok:
        status_badge = _format_status_badge(False, status, color=color)
        title_status = "ACTION NEEDED"
        title_rgb = (239, 68, 68)
    elif status in ("update_available", "offline", "not_git_repo"):
        status_badge = _format_engine_badge("warn", status, color=color)
        title_status = "UPDATE AVAILABLE" if status == "update_available" else status.upper().replace("_", " ")
        title_rgb = (245, 158, 11)
    else:
        status_badge = _format_status_badge(True, status, color=color)
        title_status = "UPDATED" if status == "updated" else "UP TO DATE"
        title_rgb = (132, 204, 22)

    ver_display = f"v{cur_ver} -> v{upd_ver}" if upd_ver and upd_ver != cur_ver else f"v{cur_ver}"
    rows: list[tuple[str, str]] = [
        ("Status", status_badge),
        ("Version", ver_display),
    ]
    if latest_ver:
        rows.append(("Latest Release", f"v{latest_ver}"))
    repo_root = str(result.get("repo_root") or "").strip()
    if repo_root:
        rows.append(("Repository", _collapse_home_display(repo_root)))
    if is_git_repo:
        branch = str(result.get("branch") or "HEAD")
        before_sha = str(result.get("before_sha") or "").strip()
        after_sha = str(result.get("after_sha") or "").strip()
        remote_sha = str(result.get("remote_sha") or "").strip()
        if before_sha and after_sha and after_sha != before_sha:
            commit_part = f"{branch} @ {before_sha} -> {after_sha}"
        elif before_sha:
            commit_part = f"{branch} @ {before_sha}"
        else:
            commit_part = branch
        if remote_sha and remote_sha != (after_sha or before_sha):
            commit_part += f" (remote {remote_sha})"
        rows.append(("Branch / Commit", commit_part))
    if not check_only and is_git_repo and status in ("updated", "up_to_date", "pip_failed"):
        dep_label = "reinstalled (.venv)" if result.get("deps_reinstalled") else "unchanged"
        rows.append(("Dependencies", dep_label))
    message = str(result.get("message") or "").strip()
    if message:
        rows.append(("Details", message))

    panel_ver = upd_ver or cur_ver or version
    return _build_sectioned_box(
        f"BRIEF Update (v{panel_ver}) — {title_status}",
        [("Update", rows)],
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

    def update(
        self,
        completed: int,
        label: str,
        *,
        boost_velocity: float | None = None,
    ) -> None:
        """Monotonically update progress, label, and live mascot velocity."""
        now = time.monotonic()
        with self._lock:
            prev = self._completed
            target = max(prev, min(self.total_steps, int(completed)))
            self._completed = target
            delta = target - prev
            dt = max(0.01, now - self._last_progress_ts)
            if boost_velocity is not None and float(boost_velocity) > 0.0:
                v_boost = float(boost_velocity)
                self._velocity = v_boost if self._velocity <= 0.0 else (0.5 * self._velocity + 0.5 * v_boost)
                self._last_progress_ts = now
            elif delta > 0:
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


_MD_LINK_RE = re.compile(r"\[((?:[^\[\]`]|`[^`]*`)+)\]\((https?://[^\s)]+)\)")
_MD_CODE_RE = re.compile(r"`([^`]+)`")
_MD_BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")
_MD_ITALIC_RE = re.compile(r"(?<!\*)\*([^*\n]+)\*(?!\*)")
_MD_TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?\s*$")
_MD_SUBLABEL_RE = re.compile(r"^\*\*([^*]{1,48}?)\*\*\s*[:：]\s*(.*)$")
_MD_SUBLABEL_INSIDE_COLON_RE = re.compile(r"^\*\*([^*]{1,48}?)[:：]\*\*\s*(.*)$")


def _normalize_md_chars(text: str) -> str:
    return (
        str(text or "")
        .replace("\u00a0", " ")
        .replace("\u2011", "-")
        .replace("\\|", "|")
    )


def _style_inline_md(text: str, *, color: bool = True, osc8: bool = False) -> str:
    """Style inline Markdown (`code`, **bold**, *italic*, [label](url)) for TTY display."""
    raw = _normalize_md_chars(text)
    tokens: list[str] = []

    def _stash(styled: str) -> str:
        idx = len(tokens)
        tokens.append(styled)
        return f"\x00MDTOK{idx}\x00"

    def _repl_link(match: re.Match[str]) -> str:
        lbl_raw = match.group(1)
        url = match.group(2)
        lbl_clean = _MD_ITALIC_RE.sub(r"\1", lbl_raw.replace("`", "")).replace("**", "")
        if color:
            styled_lbl = _fg_rgb((56, 189, 248), lbl_clean)
            return _stash(_osc8_wrap(styled_lbl, url) if osc8 else styled_lbl)
        return _stash(lbl_clean)

    def _repl_code(match: re.Match[str]) -> str:
        code_txt = match.group(1)
        if color:
            return _stash(_fg_rgb((251, 191, 36), code_txt))
        return _stash(f"`{code_txt}`")

    def _repl_bold(match: re.Match[str]) -> str:
        b_txt = match.group(1)
        if color:
            return _stash(_fg_rgb((248, 250, 252), b_txt, bold=True))
        return _stash(b_txt)

    def _repl_italic(match: re.Match[str]) -> str:
        i_txt = match.group(1)
        if color:
            return _stash(f"\033[3;38;2;203;213;225m{i_txt}\033[0m")
        return _stash(i_txt)

    work = _MD_LINK_RE.sub(_repl_link, raw)
    work = _MD_CODE_RE.sub(_repl_code, work)
    work = _MD_BOLD_RE.sub(_repl_bold, work)
    work = _MD_ITALIC_RE.sub(_repl_italic, work)
    for idx, styled in enumerate(tokens):
        work = work.replace(f"\x00MDTOK{idx}\x00", styled)
    return work


def _split_md_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|") and not stripped.endswith("\\|"):
        stripped = stripped[:-1]
    return [_normalize_md_chars(c.strip()) for c in re.split(r"(?<!\\)\|", stripped)]


def _render_md_table(table_lines: Sequence[str], *, width: int, color: bool, osc8: bool = False) -> list[str]:
    """Render a GFM pipe table as a CJK-safe aligned Unicode grid with row dividers."""
    parsed_rows: list[list[str]] = []
    for idx, ln in enumerate(table_lines):
        if idx == 1 and _MD_TABLE_SEP_RE.match(ln):
            continue
        parsed_rows.append(_split_md_table_row(ln))
    if not parsed_rows:
        return []

    ncols = max(len(r) for r in parsed_rows)
    norm_rows = [r + [""] * (ncols - len(r)) for r in parsed_rows]

    # Plain visual text for width calculation (strip link URLs inside table cells; attach OSC-8 when supported)
    styled_rows: list[list[str]] = []
    plain_widths: list[int] = [1] * ncols
    for r_idx, row in enumerate(norm_rows):
        s_row: list[str] = []
        for c_idx, cell in enumerate(row):
            if r_idx == 0:
                cell_plain = _MD_LINK_RE.sub(lambda m: m.group(1).replace("`", ""), cell)
                s_cell = _fg_rgb((56, 189, 248), cell_plain, bold=True) if color else cell_plain
            elif c_idx == 0 and re.fullmatch(r"#?\d+", cell.strip()):
                s_cell = _fg_rgb((245, 158, 11), cell.strip(), bold=True) if color else cell.strip()
            else:
                s_cell = _style_inline_md(cell, color=color, osc8=osc8)
            s_row.append(s_cell)
            plain_widths[c_idx] = max(plain_widths[c_idx], _display_width(s_cell))
        styled_rows.append(s_row)

    # Budget: indent (2) + borders (ncols + 1) + cell padding (2 * ncols)
    indent = "  "
    avail = max(ncols * 4, (width - len(indent)) - (3 * ncols + 1))
    col_widths = list(plain_widths)

    if sum(col_widths) > avail:
        # Preserve compact columns (like #, Duration, Date) and shrink widest columns first
        min_cols = [min(w, 4 if i == 0 else (12 if w <= 16 else 18)) for i, w in enumerate(col_widths)]
        while sum(col_widths) > avail:
            # Find widest column still above its minimum
            candidates = [i for i in range(ncols) if col_widths[i] > min_cols[i]]
            if not candidates:
                candidates = [i for i in range(ncols) if col_widths[i] > 3]
            if not candidates:
                break
            widest = max(candidates, key=lambda i: col_widths[i])
            col_widths[widest] -= 1

    border_rgb = (71, 85, 105)

    def _b(ch: str) -> str:
        return _fg_rgb(border_rgb, ch) if color else ch

    def _rule(left: str, mid: str, right: str) -> str:
        segs = ["─" * (w + 2) for w in col_widths]
        return indent + _b(left + mid.join(segs) + right)

    out: list[str] = [_rule("┌", "┬", "┐")]
    for r_idx, s_row in enumerate(styled_rows):
        wrapped_cells = [_wrap_styled_text(s_row[c], col_widths[c]) for c in range(ncols)]
        row_h = max(len(wc) for wc in wrapped_cells)
        for line_i in range(row_h):
            pieces: list[str] = []
            for c in range(ncols):
                seg = wrapped_cells[c][line_i] if line_i < len(wrapped_cells[c]) else ""
                pad = " " * max(0, col_widths[c] - _display_width(seg))
                pieces.append(f" {seg}{pad} ")
            out.append(indent + _b("│") + _b("│").join(pieces) + _b("│"))
        if r_idx < len(styled_rows) - 1:
            out.append(_rule("├", "┼", "┤"))
    out.append(_rule("└", "┴", "┘"))
    return out


def render_markdown_for_terminal(
    markdown_text: str,
    *,
    width: int = 92,
    color: bool = True,
    osc8: bool | None = None,
) -> str:
    """Render standard Markdown digests cleanly for interactive TTY reading.

    Language-agnostic and CJK-width-safe: creates unmistakable visual sections
    for H1/H2/H3, aligns GFM tables in Unicode grids with per-row dividers,
    highlights labeled sub-blocks (e.g. ``**30-Second Summary**``,
    ``**Key Takeaways**``, or localized equivalents in any language), attaches
    OSC-8 clickable hyperlinks on supporting terminals, and puts primary URLs
    on dedicated dimmed lines so links stay clickable everywhere.
    """
    w = max(56, int(width))
    use_osc8 = bool(color and (supports_osc8() if osc8 is None else osc8))
    raw_lines = str(markdown_text or "").replace("\r\n", "\n").splitlines()
    out: list[str] = []

    def _ensure_blank() -> None:
        if out and out[-1] != "":
            out.append("")

    def _dim(txt: str) -> str:
        return _fg_rgb((100, 116, 139), txt) if color else txt

    def _cyan(txt: str, *, bold: bool = False) -> str:
        return _fg_rgb((56, 189, 248), txt, bold=bold) if color else txt

    def _amber(txt: str, *, bold: bool = False) -> str:
        return _fg_rgb((245, 158, 11), txt, bold=bold) if color else txt

    def _white(txt: str, *, bold: bool = False) -> str:
        return _fg_rgb((248, 250, 252), txt, bold=bold) if color else txt

    def _body_color(txt: str) -> str:
        return _fg_rgb((226, 232, 240), txt) if color else txt

    def _rule_grad() -> str:
        bar = "━" * w
        return _gradient_line(bar, color=color, bold=False) if color else bar

    def _rule_thin() -> str:
        bar = "─" * w
        return _fg_rgb((51, 65, 85), bar) if color else bar

    in_subblock_list = False
    i = 0
    n = len(raw_lines)
    while i < n:
        line = raw_lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        # Horizontal rule
        if re.fullmatch(r"(?:-{3,}|\*{3,}|_{3,})", stripped):
            in_subblock_list = False
            _ensure_blank()
            out.append(_rule_thin())
            out.append("")
            i += 1
            continue

        # Fenced code block
        if stripped.startswith(("```", "~~~")):
            fence = stripped[:3]
            i += 1
            code_lines: list[str] = []
            while i < n and not raw_lines[i].strip().startswith(fence):
                code_lines.append(raw_lines[i])
                i += 1
            if i < n:
                i += 1
            _ensure_blank()
            bar = _fg_rgb((71, 85, 105), "│") if color else "│"
            for cl in code_lines:
                styled_cl = _fg_rgb((251, 191, 36), cl) if color else cl
                out.append(f"  {bar} {styled_cl}")
            out.append("")
            continue

        # GFM pipe table
        if (
            "|" in stripped
            and i + 1 < n
            and _MD_TABLE_SEP_RE.match(raw_lines[i + 1])
        ):
            in_subblock_list = False
            tbl_lines = [raw_lines[i], raw_lines[i + 1]]
            i += 2
            while i < n and raw_lines[i].strip() and "|" in raw_lines[i]:
                tbl_lines.append(raw_lines[i])
                i += 1
            _ensure_blank()
            out.extend(_render_md_table(tbl_lines, width=w, color=color, osc8=use_osc8))
            out.append("")
            continue

        # H1 heading
        if stripped.startswith("# ") and not stripped.startswith("## "):
            in_subblock_list = False
            h1_raw = _normalize_md_chars(stripped[2:].strip())
            h1_url = ""
            m_link = _MD_LINK_RE.fullmatch(h1_raw)
            if m_link:
                h1_title = m_link.group(1).replace("`", "")
                h1_url = m_link.group(2)
            else:
                h1_title = _MD_LINK_RE.sub(lambda m: m.group(1).replace("`", ""), h1_raw)
            _ensure_blank()
            out.append(_rule_grad())
            for wl in _wrap_plain_text(h1_title, w - 4):
                out.append(f"  {_white(wl, bold=True)}")
            if h1_url:
                out.append(f"  {_dim('↳ ' + h1_url)}")
            out.append(_rule_grad())
            out.append("")
            i += 1
            continue

        # H2 major section heading
        if stripped.startswith("## ") and not stripped.startswith("### "):
            in_subblock_list = False
            h2_raw = _normalize_md_chars(stripped[3:].strip())
            _ensure_blank()
            # Check timestamp chapter heading: `## [04:47](https://youtu.be/...?t=287) Chapter Title`
            m_chap = re.match(r"^\[((?:\d+:)?\d{2}:\d{2})\]\((https?://[^\s)]+)\)\s*(.+)$", h2_raw)
            if m_chap:
                ts_lbl, chap_url, chap_title = m_chap.group(1), m_chap.group(2), m_chap.group(3)
                prefix = f"{_amber('▌', bold=True)} {_amber(f'[{ts_lbl}]', bold=True)} "
                wrapped = _wrap_plain_text(chap_title, max(20, w - _display_width(prefix)))
                out.append(f"{prefix}{_cyan(wrapped[0], bold=True)}")
                for cont in wrapped[1:]:
                    out.append(f"  {_cyan(cont, bold=True)}")
                out.append(f"  {_dim('↳ ' + chap_url)}")
            else:
                h2_clean = _MD_LINK_RE.sub(lambda m: m.group(1).replace("`", ""), h2_raw)
                out.append(f"{_amber('▌', bold=True)} {_cyan(h2_clean, bold=True)}")
            out.append(_rule_thin())
            out.append("")
            i += 1
            continue

        # H3 story / item heading
        if stripped.startswith("### "):
            in_subblock_list = False
            h3_raw = _normalize_md_chars(stripped[4:].strip())
            _ensure_blank()
            item_url = ""
            m_num_link = re.match(r"^(\d+\.\s*)\[((?:[^\[\]`]|`[^`]*`)+)\]\((https?://[^\s)]+)\)(.*)$", h3_raw)
            if m_num_link:
                num_tok = m_num_link.group(1).strip()
                title_txt = m_num_link.group(2).replace("`", "").strip()
                item_url = m_num_link.group(3).strip()
                tail_meta = m_num_link.group(4).strip()
                head_prefix = f"{_amber(num_tok, bold=True)} "
                styled_title = _white(title_txt, bold=True)
                if tail_meta:
                    styled_title = f"{styled_title} {_dim(tail_meta)}"
                wrapped = _wrap_styled_text(styled_title, max(20, w - _display_width(head_prefix)))
                out.append(f"{head_prefix}{wrapped[0]}")
                indent_sp = " " * _display_width(head_prefix)
                for cont in wrapped[1:]:
                    out.append(f"{indent_sp}{cont}")
                out.append(f"{indent_sp}{_dim('↳ ' + item_url)}")
            else:
                first_link = _MD_LINK_RE.search(h3_raw)
                if first_link:
                    item_url = first_link.group(2)
                h3_clean = _MD_LINK_RE.sub(lambda m: m.group(1).replace("`", ""), h3_raw)
                for wl in _wrap_plain_text(h3_clean, w - 2):
                    out.append(_white(wl, bold=True))
                if item_url:
                    out.append(f"  {_dim('↳ ' + item_url)}")
            out.append("")
            i += 1
            continue

        # Blockquote
        if stripped.startswith(">"):
            in_subblock_list = False
            bq_lines: list[str] = []
            while i < n and raw_lines[i].strip().startswith(">"):
                bq_lines.append(raw_lines[i].strip()[1:].strip())
                i += 1
            _ensure_blank()
            bq_bar = _cyan("│")
            bq_body = _style_inline_md(" ".join(bq_lines), color=color, osc8=use_osc8)
            for wl in _wrap_styled_text(bq_body, w - 6):
                out.append(f"  {bq_bar} {wl}")
            out.append("")
            continue

        # Language-agnostic labeled sub-blocks (`**30-Second Summary**: ...`, `**Key Takeaways**:`, `**核心要点**：`, etc.)
        m_sub = _MD_SUBLABEL_RE.match(stripped) or _MD_SUBLABEL_INSIDE_COLON_RE.match(stripped)
        if m_sub:
            label_txt = _normalize_md_chars(m_sub.group(1).strip())
            rest_txt = m_sub.group(2).strip()
            _ensure_blank()
            out.append(f"  {_amber('▸ ' + label_txt, bold=True)}")
            if rest_txt:
                in_subblock_list = False
                styled_rest = _style_inline_md(rest_txt, color=color, osc8=use_osc8)
                for wl in _wrap_styled_text(styled_rest, w - 4):
                    out.append(f"    {_body_color(wl)}")
                out.append("")
            else:
                in_subblock_list = True
            i += 1
            continue

        # Bullet list item
        m_bul = re.match(r"^[-*]\s+(.+)$", stripped)
        if m_bul:
            bul_raw = m_bul.group(1).strip()
            base_indent = "    " if in_subblock_list else "  "
            cont_indent = base_indent + "  "
            bullet_mark = _amber("•")

            # Extract leading link for clean Quick Radar / link-list rendering
            lead_url = ""
            m_lead_link = re.match(r"^\[((?:[^\[\]`]|`[^`]*`)+)\]\((https?://[^\s)]+)\)(.*)$", bul_raw)
            if m_lead_link:
                l_title = m_lead_link.group(1).replace("`", "").strip()
                lead_url = m_lead_link.group(2).strip()
                l_tail = m_lead_link.group(3)
                styled_lead = _cyan(l_title, bold=True)
                if use_osc8:
                    styled_lead = _osc8_wrap(styled_lead, lead_url)
                styled_bul = f"{styled_lead}{_style_inline_md(l_tail, color=color, osc8=use_osc8)}"
            else:
                styled_bul = _style_inline_md(bul_raw, color=color, osc8=use_osc8)

            wrapped = _wrap_styled_text(styled_bul, max(20, w - len(cont_indent)))
            out.append(f"{base_indent}{bullet_mark} {_body_color(wrapped[0])}")
            for cont in wrapped[1:]:
                out.append(f"{cont_indent}{_body_color(cont)}")
            if lead_url:
                out.append(f"{cont_indent}{_dim('↳ ' + lead_url)}")
            i += 1
            continue

        # Regular paragraph (merge consecutive plain lines until blank or block marker)
        in_subblock_list = False
        para_parts = [stripped]
        i += 1
        while i < n:
            nxt = raw_lines[i].strip()
            if (
                not nxt
                or nxt.startswith(("# ", "## ", "### ", ">", "- ", "* ", "```", "~~~", "|"))
                or re.fullmatch(r"(?:-{3,}|\*{3,}|_{3,})", nxt)
                or _MD_SUBLABEL_RE.match(nxt)
                or _MD_SUBLABEL_INSIDE_COLON_RE.match(nxt)
            ):
                break
            para_parts.append(nxt)
            i += 1
        para_text = " ".join(para_parts)
        styled_para = _style_inline_md(para_text, color=color, osc8=use_osc8)
        for wl in _wrap_styled_text(styled_para, w - 2):
            out.append(f"  {_body_color(wl)}")
        out.append("")

    while out and out[-1] == "":
        out.pop()
    return "\n".join(out)


_RADAR_HTML_TAG_RE = re.compile(r"</?[A-Za-z][A-Za-z0-9_-]*(?:\s+[^<>]*)?/?>")
_RADAR_HTML_ENTITY_RE = re.compile(r"&(?:#\d+|#x[0-9a-fA-F]+|[A-Za-z]{2,12});")
_RADAR_I18N: dict[str, dict[str, str]] = {
    "en": {
        "box_title": "Live Cloud Signal Radar (0-Key · No Local LLM Detected)",
        "k_status": "Status",
        "v_status": "No local Agent CLI (claude / codex) or LLM_API_KEY detected; rendering today's live cloud feed directly (read-only).",
        "k_lang": "Language",
        "v_lang": "Entries stay in source language without an LLM. Configure a model to compile full digests in '{lang}'.",
        "sec_upgrade": "Upgrade to AI-Compiled Brief",
        "k_agent": "Local Agent",
        "v_agent": "export AGENT_CMD=\"claude -p\"  (or \"codex exec -\", or install as a Skill in Antigravity / Claude Code / Cursor)",
        "k_api": "API Key",
        "v_api": "Set LLM_API_KEY (+ optional LLM_PROVIDER / LLM_MODEL) in ~/.awesome-builder-brief/.env",
        "k_demo": "AI Demo",
        "v_demo": "{demo_cmd}  (preview a full AI-compiled sample edition)",
        "h1": "Live Cloud Signal Radar · {date} ({scope_label})",
        "scope_morning": "Source-Language Feed",
        "scope_x": "X Live Radar",
        "scope_gh_hn": "GitHub & HN Live Radar",
        "scope_podcast": "Weekly Podcasts",
        "scope_blog": "Weekly Blogs",
        "sec_x": "X Deep Debates (Live Top {n})",
        "sec_x_radar": "Quick Radar",
        "sec_gh": "GitHub Trending Newcomers",
        "sec_gh_still": "Still Trending",
        "sec_hn": "Hacker News Top 8",
        "sec_pod": "Weekly Podcast Shortlist",
        "sec_blog": "Weekly Blog Shortlist",
        "sec_sources": "Sources",
        "col_channel": "Channel",
        "col_blog": "Blog",
        "col_title": "Title",
        "col_duration": "Duration",
        "col_published": "Published",
        "hn_link": "HN discussion",
        "first_featured": "first featured {date}",
        "degraded": "Source temporarily unavailable today ({err}).",
        "quote_notice": (
            "> **Live Cloud Signal Radar (0-Key · No LLM):** No local Agent CLI (`claude` / `codex`) or `LLM_API_KEY` was detected, "
            "so entries are shown directly in their original source language (read-only). "
            "Set `AGENT_CMD=\"claude -p\"` (or `LLM_API_KEY` in `~/.awesome-builder-brief/.env`) for full AI-compiled digests in `{lang}`, "
            "or run `{demo_cmd}` to preview an AI-compiled sample."
        ),
        "src_prefix": "Date",
        "src_x": "X items",
        "src_gh": "GitHub new",
        "src_hn": "HN stories",
        "src_weekly": "Weekly items",
        "src_pod": "podcasts",
        "src_blog": "blogs",
        "src_paywall": "Excerpt-only / paywalled",
        "src_feed": "Feed updated",
    },
    "zh": {
        "box_title": "云端实时信号雷达（0 密钥直读 · 未检测到本机模型）",
        "k_status": "状态",
        "v_status": "未检测到本机 Agent CLI（claude / codex）或 LLM_API_KEY，已自动为您直读 GitHub Actions 云端最新实时数据（只读，不写入去重账本）。",
        "k_lang": "语言说明",
        "v_lang": "未接入大模型编译与翻译，条目正文保持信源原语言（英文为主）；接入模型后将自动按配置语言（{lang}）深度精编。",
        "sec_upgrade": "升级 AI 深度编译版",
        "k_agent": "复用本机订阅",
        "v_agent": "export AGENT_CMD=\"claude -p\"  （或 \"codex exec -\"；亦可在 Antigravity / Claude Code / Cursor 中装为 Skill 直接用订阅）",
        "k_api": "配置 API Key",
        "v_api": "在 ~/.awesome-builder-brief/.env 设置 LLM_API_KEY（支持自定义 Gemini / Claude / OpenAI 等前沿模型）",
        "k_demo": "查看深度示例",
        "v_demo": "{demo_cmd}  （预览 AI 深度编译后的完整早报排版效果）",
        "h1": "云端实时信号雷达 · {date}（{scope_label}）",
        "scope_morning": "原文直出",
        "scope_x": "X 实时雷达",
        "scope_gh_hn": "GitHub 与 HN 实时雷达",
        "scope_podcast": "本周播客清单",
        "scope_blog": "本周博客清单",
        "sec_x": "X 热门原推（Top {n}）",
        "sec_x_radar": "短讯雷达",
        "sec_gh": "GitHub 今日飙升新星",
        "sec_gh_still": "仍在榜",
        "sec_hn": "Hacker News 热榜 Top 8",
        "sec_pod": "本周播客清单",
        "sec_blog": "本周博客清单",
        "sec_sources": "数据来源",
        "col_channel": "频道",
        "col_blog": "博客",
        "col_title": "标题",
        "col_duration": "时长",
        "col_published": "发布日期",
        "hn_link": "HN 讨论",
        "first_featured": "首次上榜 {date}",
        "degraded": "该信源今日暂时不可用（{err}）。",
        "quote_notice": (
            "> **云端实时信号雷达（0 密钥 · 未接入本地模型）：** 未检测到本机 Agent CLI（`claude` / `codex`）或 `LLM_API_KEY`，"
            "已自动直读今日云端原文数据（只读）。设置 `AGENT_CMD=\"claude -p\"` 或在 `~/.awesome-builder-brief/.env` 配置 `LLM_API_KEY` "
            "即可按 `{lang}` 生成 AI 深度编译版，或运行 `{demo_cmd}` 查看 AI 深度编译示例。"
        ),
        "src_prefix": "日期",
        "src_x": "X 条目",
        "src_gh": "GitHub 新星",
        "src_hn": "HN 热帖",
        "src_weekly": "本周清单",
        "src_pod": "播客",
        "src_blog": "博客",
        "src_paywall": "付费墙/仅摘录",
        "src_feed": "云端快照",
    },
    "zh-tw": {
        "box_title": "雲端即時訊號雷達（0 金鑰直讀 · 未偵測到本機模型）",
        "k_status": "狀態",
        "v_status": "未偵測到本機 Agent CLI（claude / codex）或 LLM_API_KEY，已自動直讀 GitHub Actions 雲端最新資料（唯讀，不寫入去重帳本）。",
        "k_lang": "語言說明",
        "v_lang": "未接入大模型編譯與翻譯，條目內文維持信源原語言；接入模型後將依設定語言（{lang}）自動產出深度精編版。",
        "sec_upgrade": "升級 AI 深度編譯版",
        "k_agent": "重用本機訂閱",
        "v_agent": "export AGENT_CMD=\"claude -p\"  （或 \"codex exec -\"；亦可在 Antigravity / Claude Code / Cursor 裝為 Skill）",
        "k_api": "設定 API Key",
        "v_api": "於 ~/.awesome-builder-brief/.env 設定 LLM_API_KEY（可自訂 Gemini / Claude / OpenAI 模型）",
        "k_demo": "查看深度範例",
        "v_demo": "{demo_cmd}  （預覽 AI 深度編譯後的完整早報範例）",
        "h1": "雲端即時訊號雷達 · {date}（{scope_label}）",
        "scope_morning": "原文直出",
        "scope_x": "X 即時雷達",
        "scope_gh_hn": "GitHub 與 HN 即時雷達",
        "scope_podcast": "本週 Podcast 清單",
        "scope_blog": "本週部落格清單",
        "sec_x": "X 熱門原貼（Top {n}）",
        "sec_x_radar": "短訊雷達",
        "sec_gh": "GitHub 今日飆升新星",
        "sec_gh_still": "仍在榜",
        "sec_hn": "Hacker News 熱榜 Top 8",
        "sec_pod": "本週 Podcast 清單",
        "sec_blog": "本週部落格清單",
        "sec_sources": "資料來源",
        "col_channel": "頻道",
        "col_blog": "部落格",
        "col_title": "標題",
        "col_duration": "時長",
        "col_published": "發布日期",
        "hn_link": "HN 討論",
        "first_featured": "首次上榜 {date}",
        "degraded": "該來源今日暫時無法存取（{err}）。",
        "quote_notice": (
            "> **雲端即時訊號雷達（0 金鑰 · 未接入本機模型）：** 未偵測到本機 Agent CLI（`claude` / `codex`）或 `LLM_API_KEY`，"
            "已自動直讀今日雲端原文資料（唯讀）。設定 `AGENT_CMD=\"claude -p\"` 或於 `~/.awesome-builder-brief/.env` 設定 `LLM_API_KEY` "
            "即可依 `{lang}` 產出 AI 深度編譯版，或執行 `{demo_cmd}` 預覽範例。"
        ),
        "src_prefix": "日期",
        "src_x": "X 條目",
        "src_gh": "GitHub 新星",
        "src_hn": "HN 熱帖",
        "src_weekly": "本週清單",
        "src_pod": "Podcast",
        "src_blog": "部落格",
        "src_paywall": "付費牆/僅摘錄",
        "src_feed": "雲端快照",
    },
    "ja": {
        "box_title": "クラウド最新シグナルレーダー（0 キー直読 · ローカルモデル未検出）",
        "k_status": "状態",
        "v_status": "ローカル Agent CLI（claude / codex）および LLM_API_KEY が未設定のため、GitHub Actions の最新フィードを直接表示しています（読み取り専用）。",
        "k_lang": "言語について",
        "v_lang": "LLM 未接続のため本文は元ソース言語（主に英語）のまま表示されます。モデル設定後は '{lang}' で要約・翻訳されます。",
        "sec_upgrade": "AI 要約版へアップグレード",
        "k_agent": "ローカル CLI",
        "v_agent": "export AGENT_CMD=\"claude -p\"  （または \"codex exec -\" / Antigravity・Claude Code・Cursor の Skill として利用）",
        "k_api": "API キー設定",
        "v_api": "~/.awesome-builder-brief/.env に LLM_API_KEY を設定（Gemini / Claude / OpenAI など任意モデル対応）",
        "k_demo": "AI 完成デモ",
        "v_demo": "{demo_cmd}  （AI 要約済みのサンプル出力を確認）",
        "h1": "クラウド最新シグナルレーダー · {date}（{scope_label}）",
        "scope_morning": "原文直読",
        "scope_x": "X レーダー",
        "scope_gh_hn": "GitHub & HN レーダー",
        "scope_podcast": "今週のポッドキャスト",
        "scope_blog": "今週のブログ",
        "sec_x": "X 注目ポスト（Top {n}）",
        "sec_x_radar": "クイックレーダー",
        "sec_gh": "GitHub Trending 新着",
        "sec_gh_still": "継続トレンド",
        "sec_hn": "Hacker News Top 8",
        "sec_pod": "今週のポッドキャスト一覧",
        "sec_blog": "今週のブログ一覧",
        "sec_sources": "ソース",
        "col_channel": "チャンネル",
        "col_blog": "ブログ",
        "col_title": "タイトル",
        "col_duration": "時間",
        "col_published": "公開日",
        "hn_link": "HN 議論",
        "first_featured": "初掲載 {date}",
        "degraded": "このソースは一時的に取得できませんでした（{err}）。",
        "quote_notice": (
            "> **クラウド最新シグナルレーダー（0 キー · LLM なし）：** ローカル Agent CLI（`claude` / `codex`）または `LLM_API_KEY` が未設定のため、"
            "最新クラウドフィードを原文のまま表示しています（読み取り専用）。`AGENT_CMD=\"claude -p\"` または `~/.awesome-builder-brief/.env` の `LLM_API_KEY` を設定すると "
            "`{lang}` で AI 要約版を生成できます。完成サンプルは `{demo_cmd}` で確認できます。"
        ),
        "src_prefix": "日付",
        "src_x": "X 件数",
        "src_gh": "GitHub 新着",
        "src_hn": "HN 記事",
        "src_weekly": "週次一覧",
        "src_pod": "ポッドキャスト",
        "src_blog": "ブログ",
        "src_paywall": "有料壁/抜粋のみ",
        "src_feed": "フィード更新",
    },
    "fr": {
        "box_title": "Radar Cloud en direct (0 clé · Aucun modèle local détecté)",
        "k_status": "Statut",
        "v_status": "Aucun Agent CLI local (claude / codex) ni LLM_API_KEY détecté : affichage direct du flux cloud GitHub Actions du jour (lecture seule).",
        "k_lang": "Langue",
        "v_lang": "Sans LLM pour traduire, les entrées restent en langue source. Configurez un modèle pour rédiger en '{lang}'.",
        "sec_upgrade": "Passer à l'édition rédigée par IA",
        "k_agent": "Agent local",
        "v_agent": "export AGENT_CMD=\"claude -p\"  (ou \"codex exec -\", ou via Skill Antigravity / Claude Code / Cursor)",
        "k_api": "Clé API",
        "v_api": "Définissez LLM_API_KEY (+ LLM_PROVIDER / LLM_MODEL) dans ~/.awesome-builder-brief/.env",
        "k_demo": "Démo IA",
        "v_demo": "{demo_cmd}  (prévisualiser un exemple complet rédigé par IA)",
        "h1": "Radar Cloud en direct · {date} ({scope_label})",
        "scope_morning": "Flux source direct",
        "scope_x": "Radar X",
        "scope_gh_hn": "Radar GitHub & HN",
        "scope_podcast": "Podcasts de la semaine",
        "scope_blog": "Blogs de la semaine",
        "sec_x": "X Discussions majeures (Top {n})",
        "sec_x_radar": "Radar rapide",
        "sec_gh": "GitHub Trending — Nouveaux dépôts",
        "sec_gh_still": "Toujours en tendance",
        "sec_hn": "Hacker News Top 8",
        "sec_pod": "Sélection Podcasts de la semaine",
        "sec_blog": "Sélection Blogs de la semaine",
        "sec_sources": "Sources",
        "col_channel": "Chaîne",
        "col_blog": "Blog",
        "col_title": "Titre",
        "col_duration": "Durée",
        "col_published": "Date",
        "hn_link": "Discussion HN",
        "first_featured": "première apparition {date}",
        "degraded": "Source temporairement indisponible aujourd'hui ({err}).",
        "quote_notice": (
            "> **Radar Cloud en direct (0 clé · sans LLM) :** Aucun Agent CLI local (`claude` / `codex`) ni `LLM_API_KEY` détecté ; "
            "les entrées sont affichées en langue d'origine (lecture seule). Définissez `AGENT_CMD=\"claude -p\"` ou `LLM_API_KEY` dans "
            "`~/.awesome-builder-brief/.env` pour générer un brief complet en `{lang}`, ou lancez `{demo_cmd}`."
        ),
        "src_prefix": "Date",
        "src_x": "Posts X",
        "src_gh": "Nouveaux GitHub",
        "src_hn": "Articles HN",
        "src_weekly": "Sélection hebdo",
        "src_pod": "podcasts",
        "src_blog": "blogs",
        "src_paywall": "Extrait / paywall",
        "src_feed": "Flux mis à jour",
    },
}


def _resolve_radar_locale(language: str) -> str:
    raw = (language or "en").strip().lower().replace("_", "-")
    if raw.startswith("bilingual:"):
        raw = raw.split(":", 1)[1].strip()
    elif raw == "bilingual":
        return "zh"
    if raw in ("zh-tw", "zh-hk", "zh-hant") or "traditional" in raw:
        return "zh-tw"
    if raw.startswith("zh") or "chinese" in raw or "中文" in raw:
        return "zh"
    if raw.startswith("ja") or "japanese" in raw or "日本" in raw:
        return "ja"
    if raw.startswith("fr") or "french" in raw or "français" in raw:
        return "fr"
    return "en"


def _clean_radar_prose(text: str, *, max_chars: int = 240) -> str:
    cleaned = _RADAR_HTML_TAG_RE.sub("", str(text or ""))
    cleaned = _RADAR_HTML_ENTITY_RE.sub(" ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    # Prevent accidental raw HN score leak strings in excerpts
    cleaned = re.sub(r"\b(\d+)\s+points?\b", r"\1 pts", cleaned, flags=re.IGNORECASE)
    if len(cleaned) > max_chars:
        cut = cleaned[: max_chars - 1]
        # Avoid chopping inside a word or bare URL; back off to last space when reasonable.
        last_sp = cut.rfind(" ")
        if last_sp >= max(24, int(max_chars * 0.55)):
            cut = cut[:last_sp]
        # Strip any dangling bare URL prefix left at the truncation boundary.
        cut = re.sub(r"\s*https?://\S*$", "", cut)
        cleaned = cut.rstrip(" ,;:-(") + "…"
    return cleaned


def _short_channel_label(name: str) -> str:
    raw = str(name or "").strip()
    if ":" in raw:
        raw = raw.split(":", 1)[0].strip()
    if '"' in raw:
        raw = raw.split('"', 1)[0].strip()
    if len(raw) > 22:
        raw = raw[:21].rstrip() + "…"
    return raw.replace(" ", "\u00a0") or "Podcast"


def _short_blog_label(name: str) -> str:
    raw = str(name or "").strip()
    if "(" in raw:
        raw = raw.split("(", 1)[0].strip()
    if len(raw) > 22:
        raw = raw[:21].rstrip() + "…"
    return raw.replace(" ", "\u00a0") or "Blog"


def _format_duration_nbsp(duration_seconds: Any) -> str:
    try:
        secs = max(0, int(duration_seconds or 0))
    except (TypeError, ValueError):
        return "—"
    mins = secs // 60
    h, m = divmod(mins, 60)
    if h:
        return f"{h}h\u00a0{m:02d}m"
    return f"{max(1, m)}m"


def _demo_cmd_for_scope(target: str) -> str:
    t = (target or "morning").strip().lower()
    if t in ("x", "gh-hn", "blog"):
        return f"brief morning {t} --demo"
    if t in ("podcast", "podcast-week"):
        return "brief morning podcast --demo"
    return "brief morning --demo"


def render_live_radar_notice(
    *,
    language: str = "en",
    target: str = "morning",
    width: int = 92,
    color: bool = True,
) -> str:
    """Render the upfront boxed notice when running in 0-key live cloud radar mode."""
    loc = _RADAR_I18N[_resolve_radar_locale(language)]
    demo_cmd = _demo_cmd_for_scope(target)
    lang_label = (language or "en").strip() or "en"
    sections: list[tuple[str, list[tuple[str, str]]]] = [
        (
            "",
            [
                (loc["k_status"], loc["v_status"]),
                (loc["k_lang"], loc["v_lang"].format(lang=lang_label)),
            ],
        ),
        (
            loc["sec_upgrade"],
            [
                (loc["k_agent"], loc["v_agent"]),
                (loc["k_api"], loc["v_api"]),
                (loc["k_demo"], loc["v_demo"].format(demo_cmd=demo_cmd)),
            ],
        ),
    ]
    wrap_keys = frozenset({loc["k_status"], loc["k_lang"], loc["k_agent"], loc["k_api"], loc["k_demo"]})
    return _build_sectioned_box(
        loc["box_title"],
        sections,
        width=max(68, int(width)),
        color=color,
        border_rgb=(71, 85, 105),
        title_rgb=(245, 158, 11),
        wrap_keys=wrap_keys,
    )


def build_live_signal_radar_markdown(
    target: str,
    payload: Mapping[str, Any],
    *,
    language: str = "en",
    include_notice_quote: bool = False,
) -> str:
    """Format a read-only prepared payload into pure standard Markdown live signal radar.

    Aligns item counts with ``SKILL.md`` / ``prompts/*.md`` (X Top 7 + Quick Radar,
    GitHub all newcomers + still trending, HN Top 8 without raw scores, full weekly
    podcast and blog tables), while preserving pure standard Markdown invariants.
    """
    t = (target or str(payload.get("kind") or "morning")).strip().lower()
    loc = _RADAR_I18N[_resolve_radar_locale(language)]
    lang_label = (language or "en").strip() or "en"
    date_str = str(payload.get("date") or "").strip() or "today"
    demo_cmd = _demo_cmd_for_scope(t)

    scope_map = {
        "morning": loc["scope_morning"],
        "x": loc["scope_x"],
        "gh-hn": loc["scope_gh_hn"],
        "podcast-week": loc["scope_podcast"],
        "podcast": loc["scope_podcast"],
        "blog": loc["scope_blog"],
    }
    scope_label = scope_map.get(t, loc["scope_morning"])

    lines: list[str] = [f"# {loc['h1'].format(date=date_str, scope_label=scope_label)}", ""]
    if include_notice_quote:
        lines.append(loc["quote_notice"].format(lang=lang_label, demo_cmd=demo_cmd))
        lines.append("")

    source_errors = payload.get("source_errors") if isinstance(payload.get("source_errors"), Mapping) else {}

    # Resolve sub-payloads uniformly for both unified morning and standalone scopes
    x_sec = payload.get("x") if t == "morning" else (payload if t == "x" else None)
    gh_hn_sec = payload.get("gh_hn") if t == "morning" else (payload if t == "gh-hn" else None)
    pod_sec = payload.get("podcast") if t == "morning" else (payload if t in ("podcast-week", "podcast") else None)
    blog_sec = payload.get("blog") if t == "morning" else (payload if t == "blog" else None)

    x_total = 0
    gh_new_total = 0
    hn_total = 0
    pod_total = 0
    blog_total = 0
    paywalled_ids: list[str] = []
    fetched_at_candidates: list[str] = []

    def _note_fetched_at(sec: Any) -> None:
        if isinstance(sec, Mapping):
            st = sec.get("stats") if isinstance(sec.get("stats"), Mapping) else {}
            ts = str(st.get("fetched_at") or st.get("pool_generated_at") or "").strip()
            if ts:
                fetched_at_candidates.append(ts[:19].replace("T", " ") + " UTC")

    # 1. X Deep Debates + Quick Radar
    if isinstance(x_sec, Mapping):
        _note_fetched_at(x_sec)
        x_items = [it for it in (x_sec.get("items") or []) if isinstance(it, Mapping)]
        x_total = len(x_items)
        main_cap = 10 if t == "x" else 7
        main_items = x_items[:main_cap]
        radar_items = x_items[main_cap : main_cap + 5]
        if main_items:
            lines.append(f"## {loc['sec_x'].format(n=len(main_items))}")
            lines.append("")
            for idx, it in enumerate(main_items, 1):
                handle = str(it.get("author_handle") or "builder").lstrip("@")
                url = str(it.get("url") or "").strip()
                art_title = _clean_radar_prose(str(it.get("article_title") or ""), max_chars=120)
                body_raw = str(it.get("text") or "").strip() or str(it.get("article_text") or "").strip()
                body = _clean_radar_prose(body_raw, max_chars=240)
                heading_title = f"@{handle}: {art_title}" if art_title else f"@{handle}"
                if url:
                    lines.append(f"### {idx}. [{heading_title}]({url})")
                else:
                    lines.append(f"### {idx}. {heading_title}")
                lines.append("")
                if body:
                    lines.append(body)
                    lines.append("")
        if radar_items:
            lines.append(f"## {loc['sec_x_radar']}")
            lines.append("")
            for it in radar_items:
                handle = str(it.get("author_handle") or "builder").lstrip("@")
                url = str(it.get("url") or "").strip()
                art_title = _clean_radar_prose(str(it.get("article_title") or ""), max_chars=90)
                snippet_src = art_title or str(it.get("text") or "")
                snippet = _clean_radar_prose(snippet_src, max_chars=150)
                if url:
                    lines.append(f"- [@{handle}]({url}): {snippet or 'See post.'}")
                else:
                    lines.append(f"- @{handle}: {snippet or 'See post.'}")
            lines.append("")
    elif t == "morning" and source_errors.get("x"):
        lines.append(f"## {loc['sec_x'].format(n=0)}")
        lines.append("")
        lines.append(loc["degraded"].format(err=_clean_radar_prose(str(source_errors["x"]), max_chars=120)))
        lines.append("")

    # 2. GitHub Trending + Hacker News Top 8
    if isinstance(gh_hn_sec, Mapping):
        _note_fetched_at(gh_hn_sec)
        gh_block = gh_hn_sec.get("github") if isinstance(gh_hn_sec.get("github"), Mapping) else {}
        hn_block = gh_hn_sec.get("hacker_news") if isinstance(gh_hn_sec.get("hacker_news"), Mapping) else {}
        fresh_repos = [r for r in (gh_block.get("fresh_repos") or []) if isinstance(r, Mapping)]
        recurring_repos = [r for r in (gh_block.get("recurring_repos") or []) if isinstance(r, Mapping)]
        if not fresh_repos and not recurring_repos:
            fresh_repos = [r for r in (gh_block.get("repos") or []) if isinstance(r, Mapping)]
        gh_new_total = len(fresh_repos)

        if fresh_repos:
            lines.append(f"## {loc['sec_gh']}")
            lines.append("")
            for idx, repo in enumerate(fresh_repos[:10], 1):
                rname = str(repo.get("repo") or "").strip()
                rurl = str(repo.get("url") or "").strip()
                rlang = str(repo.get("language") or "Other").strip() or "Other"
                stars = str(repo.get("total_stars") or "0").strip()
                delta = str(repo.get("period_stars") or "").strip()
                meta_parts = [rlang, f"★ {stars}"]
                if delta:
                    meta_parts.append(delta)
                meta_str = " · ".join(meta_parts)
                if rurl:
                    lines.append(f"### {idx}. [{rname}]({rurl}) ({meta_str})")
                else:
                    lines.append(f"### {idx}. {rname} ({meta_str})")
                lines.append("")
                desc = _clean_radar_prose(str(repo.get("description") or ""), max_chars=240)
                if desc:
                    lines.append(desc)
                    lines.append("")

        if recurring_repos:
            lines.append(f"## {loc['sec_gh_still']}")
            lines.append("")
            for repo in recurring_repos:
                rname = str(repo.get("repo") or "").strip()
                rurl = str(repo.get("url") or "").strip()
                rlang = str(repo.get("language") or "Other").strip() or "Other"
                stars = str(repo.get("total_stars") or "0").strip()
                delta = str(repo.get("period_stars") or "").strip()
                prev_d = str(repo.get("prev_date") or "").strip()
                desc = _clean_radar_prose(str(repo.get("description") or ""), max_chars=140)
                meta = f"{rlang} · ★ {stars}" + (f" · {delta}" if delta else "")
                suffix = f" ({loc['first_featured'].format(date=prev_d)})" if prev_d else ""
                if rurl:
                    lines.append(f"- [{rname}]({rurl}) ({meta}): {desc}{suffix}")
                else:
                    lines.append(f"- {rname} ({meta}): {desc}{suffix}")
            lines.append("")

        hn_items = [st for st in (hn_block.get("items") or []) if isinstance(st, Mapping)]
        hn_total = len(hn_items[:8])
        if hn_items:
            lines.append(f"## {loc['sec_hn']}")
            lines.append("")
            for idx, st in enumerate(hn_items[:8], 1):
                title = _clean_radar_prose(str(st.get("title") or "").strip(), max_chars=180)
                surl = str(st.get("url") or st.get("hn_url") or "").strip()
                hn_url = str(st.get("hn_url") or "").strip()
                if surl:
                    lines.append(f"### {idx}. [{title}]({surl})")
                else:
                    lines.append(f"### {idx}. {title}")
                lines.append("")
                excerpt = _clean_radar_prose(str(st.get("article_excerpt") or ""), max_chars=210)
                if excerpt and "javascript is disabled" not in excerpt.lower():
                    body_line = excerpt
                else:
                    top_comments = st.get("top_comments") if isinstance(st.get("top_comments"), list) else []
                    first_c = next((c for c in top_comments if isinstance(c, Mapping) and str(c.get("text") or "").strip()), None)
                    if first_c is not None:
                        c_author = str(first_c.get("author") or "").lstrip("@")
                        c_text = _clean_radar_prose(str(first_c.get("text") or ""), max_chars=180)
                        body_line = f"`@{c_author}`: {c_text}" if c_author else c_text
                    else:
                        body_line = ""
                if hn_url and hn_url != surl:
                    hn_ref = f"[{loc['hn_link']}]({hn_url})"
                    lines.append(f"{body_line} ({hn_ref})" if body_line else hn_ref)
                    lines.append("")
                elif body_line:
                    lines.append(body_line)
                    lines.append("")

    # 3. Weekly Podcast Shortlist (full #1..#P, zero creator analytics)
    if isinstance(pod_sec, Mapping):
        _note_fetched_at(pod_sec)
        episodes = [ep for ep in (pod_sec.get("episodes") or []) if isinstance(ep, Mapping)]
        pod_total = len(episodes)
        if episodes:
            lines.append(f"## {loc['sec_pod']}")
            lines.append("")
            lines.append(f"| # | {loc['col_channel']} | {loc['col_title']} | {loc['col_duration']} |")
            lines.append("| :--- | :--- | :--- | ---: |")
            for idx, ep in enumerate(episodes, 1):
                num = ep.get("radar_index") or idx
                ch = _short_channel_label(str(ep.get("channel_name") or ep.get("channel_handle") or "Podcast"))
                title = _clean_radar_prose(str(ep.get("title") or "Untitled"), max_chars=140).replace("|", "\\|")
                eurl = str(ep.get("url") or "").strip()
                dur = _format_duration_nbsp(ep.get("duration_seconds"))
                title_cell = f"[{title}]({eurl})" if eurl else title
                lines.append(f"| {num} | {ch} | {title_cell} | {dur} |")
            lines.append("")

    # 4. Weekly Blog Shortlist (full #(P+1)..#N)
    if isinstance(blog_sec, Mapping):
        _note_fetched_at(blog_sec)
        b_items = [b for b in (blog_sec.get("items") or []) if isinstance(b, Mapping)]
        blog_total = len(b_items)
        if b_items:
            lines.append(f"## {loc['sec_blog']}")
            lines.append("")
            lines.append(f"| # | {loc['col_blog']} | {loc['col_title']} | {loc['col_published']} |")
            lines.append("| :--- | :--- | :--- | ---: |")
            for idx, b in enumerate(b_items, 1):
                num = b.get("radar_index") or (pod_total + idx)
                if b.get("excerpt_only"):
                    paywalled_ids.append(f"#{num}")
                bname = _short_blog_label(str(b.get("blog_name") or b.get("blog_id") or "Blog"))
                title = _clean_radar_prose(str(b.get("title") or "Untitled"), max_chars=140).replace("|", "\\|")
                burl = str(b.get("url") or "").strip()
                pub_raw = str(b.get("published_at") or "")[:10]
                pub = pub_raw.replace("-", "\u2011") if pub_raw else "—"
                title_cell = f"[{title}]({burl})" if burl else title
                lines.append(f"| {num} | {bname} | {title_cell} | {pub} |")
            lines.append("")

    # 5. Sources footer
    src_parts = [f"{loc['src_prefix']}: `{date_str}`"]
    if x_total:
        src_parts.append(f"{loc['src_x']}: `{x_total}`")
    if gh_new_total:
        src_parts.append(f"{loc['src_gh']}: `{gh_new_total}`")
    if hn_total:
        src_parts.append(f"{loc['src_hn']}: `{hn_total}`")
    if pod_total or blog_total:
        src_parts.append(
            f"{loc['src_weekly']}: `{pod_total + blog_total}` (`{pod_total}` {loc['src_pod']}, `{blog_total}` {loc['src_blog']})"
        )
    if paywalled_ids:
        src_parts.append(f"{loc['src_paywall']}: `{len(paywalled_ids)}` (`{', '.join(paywalled_ids)}`)")
    if fetched_at_candidates:
        src_parts.append(f"{loc['src_feed']}: `{fetched_at_candidates[0]}`")

    lines.append(f"## {loc['sec_sources']}")
    lines.append("")
    lines.append(" · ".join(src_parts))
    return "\n".join(lines).rstrip() + "\n"


__all__ = [
    "TAGLINE",
    "WallBreakerProgress",
    "build_home_intro_frames",
    "build_live_signal_radar_markdown",
    "compute_frame_interval",
    "render_config_panel",
    "render_config_set_guide",
    "render_doctor_panel",
    "render_home_screen",
    "render_home_screen_interactive",
    "render_live_radar_notice",
    "render_logo",
    "render_markdown_for_terminal",
    "render_update_panel",
    "render_wall_breaker_frame",
    "resolve_terminal_width",
    "should_animate_home_screen",
    "strip_ansi",
    "supports_color",
    "supports_osc8",
]
