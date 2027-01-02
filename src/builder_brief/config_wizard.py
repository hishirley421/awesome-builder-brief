"""Zero-dependency interactive keyboard setup wizard for `brief config`."""

from __future__ import annotations

import getpass
import os
import re
import select
import shutil
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import urlsplit

from builder_brief.ai_discovery import (
    PROVIDER_CATALOG,
    DetectedEngine,
    ModelFamily,
    ModelProbeResult,
    ProviderPreset,
    build_cli_agent_cmd,
    discover_local_engines,
    fetch_cli_models,
    fetch_rest_models,
    group_model_families,
    normalize_effort,
    probe_rest_models,
    resolve_model_effort_levels,
)
from builder_brief.config import _coerce_config_value, load_config, load_env_file, save_config
from builder_brief.io_utils import _OFFSET_TZ_RE, _SHANGHAI_ALIASES, atomic_write_text
from builder_brief.terminal_ui import _collapse_home_display, _fit_visible, supports_color

_ORIG_FETCH_REST_MODELS = fetch_rest_models

try:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]
    ZoneInfoNotFoundError = KeyError  # type: ignore[assignment,misc]

try:
    import termios  # type: ignore[import-not-found]
    import tty  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - Windows
    termios = None  # type: ignore[assignment]
    tty = None  # type: ignore[assignment]

try:
    import msvcrt  # type: ignore[import-not-found]
except ImportError:
    msvcrt = None  # type: ignore[assignment]

_ENV_KEY_LINE_RE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=")

_LANGUAGE_CHOICES: tuple[tuple[str, str, str], ...] = (
    ("zh", "简体中文 (zh)", "Chinese output"),
    ("en", "English (en)", "English output"),
    ("bilingual:zh", "Bilingual EN + 中文 (bilingual:zh)", "English + Chinese side-by-side"),
    ("zh-TW", "繁體中文 (zh-TW)", "Traditional Chinese"),
    ("ja", "日本語 (ja)", "Japanese output"),
    ("fr", "Français (fr)", "French output"),
    ("__custom__", "Custom language code...", "Any language or bilingual:<lang>"),
)

_CUSTOM_PROTOCOLS: tuple[tuple[str, str, str], ...] = (
    ("openai", "OpenAI-compatible (/chat/completions)", "Works with DeepSeek, xAI, Kimi, Z.ai, Ollama, vLLM, etc."),
    ("anthropic", "Anthropic Messages (/messages)", "Anthropic API or compatible proxy"),
    ("gemini", "Google Gemini (:generateContent)", "Google AI Studio / Gemini REST API"),
)

_DEFAULT_CUSTOM_EFFORTS: tuple[str, ...] = ("low", "medium", "high", "xhigh")
_PROVIDER_BY_ID: dict[str, ProviderPreset] = {p.id: p for p in PROVIDER_CATALOG}


@dataclass(frozen=True)
class MenuOption:
    value: str
    label: str
    hint: str = ""
    disabled: bool = False


def _style(text: str, code: str, *, color: bool) -> str:
    return f"\x1b[{code}m{text}\x1b[0m" if color else text


def _is_tty(stream: Any) -> bool:
    fn = getattr(stream, "isatty", None)
    if not callable(fn):
        return False
    try:
        return bool(fn())
    except Exception:
        return False


def _can_use_raw_keyboard(input_stream: Any, output_stream: Any) -> bool:
    if not (_is_tty(input_stream) and _is_tty(output_stream)):
        return False
    if os.name == "nt":
        return msvcrt is not None and input_stream is sys.stdin
    if termios is None or tty is None:
        return False
    fileno_fn = getattr(input_stream, "fileno", None)
    if not callable(fileno_fn):
        return False
    try:
        fd = int(fileno_fn())
        termios.tcgetattr(fd)
        return True
    except Exception:
        return False


def _first_enabled_index(options: Sequence[MenuOption], preferred: int = 0) -> int | None:
    if not options:
        return None
    if 0 <= preferred < len(options) and not options[preferred].disabled:
        return preferred
    for idx, opt in enumerate(options):
        if not opt.disabled:
            return idx
    return None


def _next_enabled_index(options: Sequence[MenuOption], current: int, delta: int) -> int:
    total = len(options)
    idx = current
    for _ in range(total):
        idx = (idx + delta) % total
        if not options[idx].disabled:
            return idx
    return current


def _drain_csi_tail(fd: int, first_byte: bytes) -> None:
    """Consume remaining ECMA-48 CSI bytes until final byte (0x40..0x7E) without eating next keypress."""
    if not first_byte:
        return
    if 0x40 <= first_byte[0] <= 0x7E:
        return
    for _ in range(16):
        ready, _, _ = select.select([fd], [], [], 0.01)
        if not ready:
            break
        nxt = os.read(fd, 1)
        if not nxt or (0x40 <= nxt[0] <= 0x7E):
            break


def _read_key_posix(fd: int) -> str:
    raw = os.read(fd, 1)
    if not raw:
        return "cancel"
    ch = raw.decode("utf-8", errors="ignore")
    if ch in ("\r", "\n"):
        return "enter"
    if ch == "\x03":
        raise KeyboardInterrupt
    if ch in ("q", "Q"):
        return "cancel"
    if ch in ("k", "K"):
        return "up"
    if ch in ("j", "J"):
        return "down"
    if ch == "\x1b":
        ready, _, _ = select.select([fd], [], [], 0.05)
        if not ready:
            return "cancel"
        b2 = os.read(fd, 1)
        if b2 in (b"[", b"O"):
            ready2, _, _ = select.select([fd], [], [], 0.05)
            if ready2:
                b3 = os.read(fd, 1)
                if b3 == b"A":
                    return "up"
                if b3 == b"B":
                    return "down"
                _drain_csi_tail(fd, b3)
        return "noop"
    return "noop"


def _read_key_windows() -> str:  # pragma: no cover - Windows TTY only
    assert msvcrt is not None
    ch = msvcrt.getwch()
    if ch in ("\r", "\n"):
        return "enter"
    if ch == "\x03":
        raise KeyboardInterrupt
    if ch in ("\x1b", "q", "Q"):
        return "cancel"
    if ch in ("k", "K"):
        return "up"
    if ch in ("j", "J"):
        return "down"
    if ch in ("\x00", "\xe0"):
        ch2 = msvcrt.getwch()
        if ch2 == "H":
            return "up"
        if ch2 == "P":
            return "down"
    return "noop"


def _render_tty_menu(
    out: Any,
    title: str,
    options: Sequence[MenuOption],
    cursor: int,
    *,
    color: bool,
    redraw_rows: int = 0,
    terminal_size: tuple[int, int] | None = None,
) -> int:
    if redraw_rows > 0:
        out.write(f"\x1b[{redraw_rows}A\x1b[J")

    if terminal_size is not None:
        term_cols, term_rows = terminal_size
    else:
        sz = shutil.get_terminal_size((80, 24))
        term_cols, term_rows = sz.columns, sz.lines
    max_cols = max(20, int(term_cols) - 1)
    total = len(options)
    max_visible = max(5, int(term_rows) - 4)

    if total > max_visible:
        start = max(0, min(cursor - max_visible // 2, total - max_visible))
        end = min(total, start + max_visible)
    else:
        start, end = 0, total

    header = f"{_style(title, '1;36', color=color)}  {_style('(↑/↓ move · Enter select · q cancel)', '2', color=color)}"
    lines = [_fit_visible(header, max_cols)]
    for idx in range(start, end):
        opt = options[idx]
        hint_suffix = f"  {_style(opt.hint, '2', color=color)}" if opt.hint else ""
        if opt.disabled:
            label = _style(f"    {opt.label}", "2", color=color)
            raw_line = f"{label}{hint_suffix}"
        elif idx == cursor:
            pointer = _style("  ❯", "1;33", color=color)
            label = _style(opt.label, "1;36", color=color)
            raw_line = f"{pointer} {label}{hint_suffix}"
        else:
            raw_line = f"    {opt.label}{hint_suffix}"
        lines.append(_fit_visible(raw_line, max_cols))

    if total > max_visible:
        scroll_hint = _style(f"  Showing {start + 1}-{end} of {total} (↑/↓ to scroll)", "2", color=color)
        lines.append(_fit_visible(scroll_hint, max_cols))

    for line in lines:
        out.write(f"\r\x1b[2K{line}\n")
    out.flush()
    return len(lines)


def _select_option_tty(
    title: str,
    options: Sequence[MenuOption],
    cursor: int,
    in_stream: Any,
    out_stream: Any,
    *,
    color: bool,
) -> int | None:
    rows = 0
    old_settings = None
    fd = -1
    if os.name != "nt":
        assert termios is not None and tty is not None
        fd = int(in_stream.fileno())
        old_settings = termios.tcgetattr(fd)
    try:
        if os.name != "nt":
            assert tty is not None
            tty.setcbreak(fd)
        out_stream.write("\x1b[?25l")
        rows = _render_tty_menu(out_stream, title, options, cursor, color=color, redraw_rows=0)
        while True:
            key = _read_key_windows() if os.name == "nt" else _read_key_posix(fd)
            if key == "up":
                cursor = _next_enabled_index(options, cursor, -1)
                rows = _render_tty_menu(out_stream, title, options, cursor, color=color, redraw_rows=rows)
            elif key == "down":
                cursor = _next_enabled_index(options, cursor, 1)
                rows = _render_tty_menu(out_stream, title, options, cursor, color=color, redraw_rows=rows)
            elif key == "enter":
                check = _style("✓", "1;32", color=color)
                out_stream.write(f"  {check} {options[cursor].label}\n\n")
                out_stream.flush()
                return cursor
            elif key == "cancel":
                return None
    finally:
        out_stream.write("\x1b[?25h")
        out_stream.flush()
        if os.name != "nt" and old_settings is not None and termios is not None:
            termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)


def select_option(
    title: str,
    options: Sequence[MenuOption],
    *,
    default_index: int = 0,
    input_stream: Any = None,
    output_stream: Any = None,
    color: bool | None = None,
) -> int | None:
    """Display an interactive keyboard menu on TTY, or numbered prompt fallback on non-TTY."""
    in_stream = sys.stdin if input_stream is None else input_stream
    out_stream = sys.stdout if output_stream is None else output_stream
    use_color = supports_color(out_stream) if color is None else bool(color)

    initial = _first_enabled_index(options, default_index)
    if initial is None:
        return None

    if _can_use_raw_keyboard(in_stream, out_stream):
        return _select_option_tty(title, options, initial, in_stream, out_stream, color=use_color)

    out_stream.write(f"{title}\n")
    for idx, opt in enumerate(options, start=1):
        hint = f" — {opt.hint}" if opt.hint else ""
        if opt.disabled:
            out_stream.write(f"  {idx}. [unavailable] {opt.label}{hint}\n")
        else:
            marker = " [default]" if (idx - 1) == initial else ""
            out_stream.write(f"  {idx}. {opt.label}{hint}{marker}\n")
    out_stream.flush()

    while True:
        out_stream.write(f"Select [1-{len(options)}, default={initial + 1}, q=cancel]: ")
        out_stream.flush()
        raw = in_stream.readline()
        if raw == "":
            return None
        choice = raw.strip()
        if not choice:
            return initial
        if choice.lower() in ("q", "quit", "cancel"):
            return None
        if choice.isdigit():
            picked = int(choice) - 1
            if 0 <= picked < len(options) and not options[picked].disabled:
                return picked
        out_stream.write("Please enter an available option number (or 'q' to cancel).\n")
        out_stream.flush()


_IANA_AREAS = frozenset(
    {
        "Africa",
        "America",
        "Antarctica",
        "Arctic",
        "Asia",
        "Atlantic",
        "Australia",
        "Etc",
        "Europe",
        "Indian",
        "Pacific",
    }
)
_IANA_PART_RE = re.compile(r"^[A-Za-z0-9_+-]+$")


def _validate_timezone_input(raw: str) -> str:
    clean = (raw or "").strip()
    if not clean or any(ord(c) < 32 or ord(c) == 127 for c in clean):
        raise ValueError("Timezone must be a valid IANA name (e.g. Asia/Shanghai, America/Los_Angeles) or UTC.")
    upper = clean.upper()
    if upper in ("UTC", "GMT", "Z"):
        return clean
    m_off = _OFFSET_TZ_RE.match(clean)
    if m_off:
        hours = int(m_off.group(2))
        mins = int(m_off.group(3) or "0")
        if hours < 24 and mins < 60:
            return clean
        raise ValueError(f"Invalid UTC offset timezone: {clean!r}")
    if clean in _SHANGHAI_ALIASES:
        return clean
    if ZoneInfo is not None:
        tzdata_available = True
        try:
            ZoneInfo("UTC")
        except (ZoneInfoNotFoundError, KeyError, ValueError):
            tzdata_available = False
        if tzdata_available:
            try:
                ZoneInfo(clean)
                return clean
            except (ZoneInfoNotFoundError, KeyError, ValueError) as exc:
                raise ValueError(
                    f"Unknown timezone {clean!r} (expected IANA name like Asia/Shanghai, America/Los_Angeles, or UTC)."
                ) from exc
    parts = clean.split("/")
    if 2 <= len(parts) <= 3 and parts[0] in _IANA_AREAS and all(_IANA_PART_RE.match(p) for p in parts[1:]):
        return clean
    raise ValueError(
        f"Unknown timezone {clean!r} (expected IANA name like Asia/Shanghai, America/Los_Angeles, or UTC)."
    )


def _validate_base_url_input(raw: str) -> str:
    clean = (raw or "").strip().rstrip("/")
    parsed = urlsplit(clean)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        raise ValueError("Base URL must start with http:// or https:// and include a valid hostname.")
    return clean


def _validate_language_input(raw: str) -> str:
    return str(_coerce_config_value("language", raw))


def _prompt_text(
    prompt: str,
    *,
    default: str = "",
    input_stream: Any = None,
    output_stream: Any = None,
    allow_empty: bool = False,
    validator: Callable[[str], str] | None = None,
) -> str | None:
    in_stream = sys.stdin if input_stream is None else input_stream
    out_stream = sys.stdout if output_stream is None else output_stream
    suffix = f" [{default}, q=cancel]" if default else " [q=cancel]"
    while True:
        out_stream.write(f"{prompt}{suffix}: ")
        out_stream.flush()
        raw = in_stream.readline()
        if raw == "":
            return None
        val = raw.strip()
        if not val:
            if default:
                return default
            if allow_empty:
                return ""
            out_stream.write("Value cannot be empty (type 'q' or press Ctrl+C to cancel).\n")
            out_stream.flush()
            continue
        if val.lower() in ("q", "quit"):
            return None
        if validator is not None:
            try:
                return validator(val)
            except ValueError as exc:
                out_stream.write(f"{exc}\n")
                out_stream.flush()
                continue
        return val


def _prompt_required_secret(
    prompt: str,
    *,
    existing_key: str = "",
    input_stream: Any = None,
    output_stream: Any = None,
) -> str | None:
    out_stream = sys.stdout if output_stream is None else output_stream
    while True:
        entered = prompt_secret(prompt, input_stream=input_stream, output_stream=output_stream)
        if entered.lower() in ("q", "quit"):
            return None
        if entered:
            return entered
        if existing_key:
            return existing_key
        in_stream = sys.stdin if input_stream is None else input_stream
        if not _is_tty(in_stream) and getattr(in_stream, "tell", None) is not None:
            pos = in_stream.tell()
            nxt = in_stream.read(1)
            if not nxt:
                return None
            in_stream.seek(pos)
        out_stream.write("API key cannot be empty (type 'q' or press Ctrl+C to cancel).\n")
        out_stream.flush()


def _read_masked_secret_posix(fd: int, out_stream: Any) -> str:
    """Read secret characters in cbreak mode echoing '*' per char and stripping bracketed-paste ANSI escapes."""
    chars: list[str] = []
    while True:
        raw = os.read(fd, 1)
        if not raw:
            break
        b = raw[0]
        if b in (10, 13):  # \n or \r
            out_stream.write("\n")
            out_stream.flush()
            break
        if b == 3:  # Ctrl+C
            out_stream.write("\n")
            out_stream.flush()
            raise KeyboardInterrupt
        if b == 4:  # Ctrl+D
            out_stream.write("\n")
            out_stream.flush()
            break
        if b in (8, 127):  # Backspace / Delete
            if chars:
                chars.pop()
                out_stream.write("\b \b")
                out_stream.flush()
            continue
        if b == 21:  # Ctrl+U clear line
            if chars:
                out_stream.write("\b \b" * len(chars))
                out_stream.flush()
                chars.clear()
            continue
        if b == 27:  # ESC (e.g., bracketed paste \x1b[200~ / \x1b[201~ or arrow keys)
            ready, _, _ = select.select([fd], [], [], 0.05)
            if ready:
                b2 = os.read(fd, 1)
                if b2 in (b"[", b"O"):
                    ready2, _, _ = select.select([fd], [], [], 0.05)
                    if ready2:
                        b3 = os.read(fd, 1)
                        _drain_csi_tail(fd, b3)
            continue
        ch = raw.decode("utf-8", errors="ignore")
        if ch and ord(ch) >= 32:
            chars.append(ch)
            out_stream.write("*")
            out_stream.flush()
    return "".join(chars).strip()


def _read_masked_secret_windows(out_stream: Any) -> str:  # pragma: no cover - Windows TTY only
    assert msvcrt is not None
    chars: list[str] = []
    while True:
        ch = msvcrt.getwch()
        if ch in ("\r", "\n"):
            out_stream.write("\n")
            out_stream.flush()
            break
        if ch == "\x03":
            out_stream.write("\n")
            out_stream.flush()
            raise KeyboardInterrupt
        if ch in ("\x08", "\x7f"):
            if chars:
                chars.pop()
                out_stream.write("\b \b")
                out_stream.flush()
            continue
        if ch in ("\x00", "\xe0"):
            msvcrt.getwch()
            continue
        if ch and ord(ch) >= 32:
            chars.append(ch)
            out_stream.write("*")
            out_stream.flush()
    return "".join(chars).strip()


def prompt_secret(
    prompt: str,
    *,
    input_stream: Any = None,
    output_stream: Any = None,
) -> str:
    """Read a secret string echoing '*' on TTY (preventing blind double-paste), or line read on non-TTY."""
    in_stream = sys.stdin if input_stream is None else input_stream
    out_stream = sys.stdout if output_stream is None else output_stream
    if _can_use_raw_keyboard(in_stream, out_stream):
        out_stream.write(f"{prompt}: ")
        out_stream.flush()
        if os.name == "nt":
            return _read_masked_secret_windows(out_stream)
        assert termios is not None and tty is not None
        fd = int(in_stream.fileno())
        old_settings = termios.tcgetattr(fd)
        try:
            tty.setcbreak(fd)
            return _read_masked_secret_posix(fd, out_stream)
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
    if in_stream is sys.stdin and _is_tty(sys.stdin) and out_stream in (sys.stdout, sys.stderr):
        try:
            return getpass.getpass(f"{prompt}: ", stream=out_stream).strip()
        except (EOFError, OSError):
            return ""
    out_stream.write(f"{prompt}: ")
    out_stream.flush()
    raw = in_stream.readline()
    return raw.strip() if raw else ""


def detect_local_timezone() -> str:
    """Best-effort stdlib detection of the local IANA timezone (fallback: 'UTC')."""
    env_tz = (os.environ.get("TZ") or "").strip().lstrip(":")
    if env_tz and not any(ord(c) < 32 for c in env_tz):
        return env_tz

    if os.name != "nt":
        try:
            real_lt = os.path.realpath("/etc/localtime")
            marker = "zoneinfo/"
            if marker in real_lt:
                tz_part = real_lt.split(marker, 1)[1].strip("/")
                for prefix in ("posix/", "right/"):
                    if tz_part.startswith(prefix):
                        tz_part = tz_part[len(prefix) :]
                if tz_part:
                    return tz_part
        except OSError:
            pass

    try:
        local_tz = datetime.now().astimezone().tzinfo
        tz_key = getattr(local_tz, "key", None)
        if isinstance(tz_key, str) and tz_key.strip():
            return tz_key.strip()
    except Exception:
        pass
    return "UTC"


def _format_env_line(key: str, value: str) -> str:
    clean_val = value.replace("\r", "").replace("\n", "").strip()
    needs_quotes = any(ch in clean_val for ch in (" ", "\t", "#", '"', "'"))
    if not needs_quotes:
        return f"{key}={clean_val}"
    if '"' not in clean_val:
        return f'{key}="{clean_val}"'
    if "'" not in clean_val:
        return f"{key}='{clean_val}'"
    safe_val = clean_val.replace('"', "")
    return f'{key}="{safe_val}"'


def update_env_file(user_dir: Path, updates: Mapping[str, str | None]) -> Path:
    """Atomically update user_dir/.env preserving unrelated keys/comments and enforcing chmod 600 on POSIX."""
    base_dir = Path(user_dir)
    base_dir.mkdir(parents=True, exist_ok=True)
    env_path = base_dir / ".env"

    existing_lines: list[str] = []
    if env_path.is_file():
        existing_lines = env_path.read_text(encoding="utf-8-sig", errors="replace").splitlines()

    written_keys: set[str] = set()
    output_lines: list[str] = []

    for line in existing_lines:
        match = _ENV_KEY_LINE_RE.match(line)
        if not match:
            output_lines.append(line)
            continue
        key = match.group(1)
        if key not in updates:
            output_lines.append(line)
            continue
        if key in written_keys:
            continue
        new_val = updates[key]
        written_keys.add(key)
        if new_val is not None and str(new_val).strip():
            output_lines.append(_format_env_line(key, str(new_val)))

    for key, new_val in updates.items():
        if key in written_keys:
            continue
        if new_val is not None and str(new_val).strip():
            output_lines.append(_format_env_line(key, str(new_val)))

    text = "\n".join(output_lines).rstrip("\n")
    final_text = f"{text}\n" if text else ""
    atomic_write_text(env_path, final_text)
    if os.name != "nt":
        os.chmod(env_path, 0o600)
    return env_path


def _format_family_hint(family: ModelFamily, *, show_model_id: bool = False) -> str:
    if family.effort_levels:
        eff_txt = f"efforts: {' / '.join(family.effort_levels)}"
        if show_model_id and not family.variant_ids and family.default_model_id != family.label:
            return f"{family.default_model_id} · {eff_txt}"
        return eff_txt
    if show_model_id and family.default_model_id != family.label:
        return f"{family.default_model_id} · fixed effort"
    return "fixed effort"


def _choose_thinking_effort(
    effort_levels: Sequence[str],
    *,
    model_label: str = "",
    variant_ids: Sequence[tuple[str, str]] = (),
    input_stream: Any,
    output_stream: Any,
    color: bool,
) -> tuple[str, str] | None:
    """Return ``(chosen_effort, resolved_variant_model_id)`` or ``None`` if cancelled."""
    if not effort_levels:
        return ("", "")

    title = f"Step 4/4 — Thinking Effort ({model_label})" if model_label else "Step 4/4 — Thinking Effort"

    if variant_ids:
        variant_map = dict(variant_ids)
        opts = [
            MenuOption(
                value=lvl,
                label=lvl,
                hint=variant_map.get(lvl, ""),
            )
            for lvl in effort_levels
        ]
        default_idx = 0
        for pref in ("high", "medium", "low"):
            if pref in effort_levels:
                default_idx = list(effort_levels).index(pref)
                break
        picked = select_option(
            title,
            opts,
            default_index=default_idx,
            input_stream=input_stream,
            output_stream=output_stream,
            color=color,
        )
        if picked is None:
            return None
        chosen_lvl = opts[picked].value
        return (chosen_lvl, variant_map.get(chosen_lvl, ""))

    opts = [
        MenuOption(
            value="",
            label="★ Follow CLI / model default",
            hint="Let the engine use its native default",
        ),
        *(MenuOption(value=lvl, label=lvl) for lvl in effort_levels),
    ]
    picked = select_option(
        title,
        opts,
        default_index=0,
        input_stream=input_stream,
        output_stream=output_stream,
        color=color,
    )
    if picked is None:
        return None
    return (normalize_effort(opts[picked].value), "")


def _looks_doubled_key(api_key: str) -> bool:
    clean = (api_key or "").strip()
    if len(clean) < 32 or len(clean) % 2 != 0:
        return False
    half = len(clean) // 2
    return clean[:half] == clean[half:]


def _probe_provider_models(
    rest_provider: str,
    api_key: str,
    base_url: str,
    *,
    alt_base_urls: Sequence[str] = (),
) -> ModelProbeResult:
    if fetch_rest_models is not _ORIG_FETCH_REST_MODELS:
        models = fetch_rest_models(rest_provider, api_key, base_url)
        return ModelProbeResult(
            ok=bool(models),
            models=tuple(models),
            resolved_base_url=base_url,
            status_code=200 if models else 0,
            auth_error=False,
            error="",
        )
    return probe_rest_models(rest_provider, api_key, base_url, alt_base_urls=alt_base_urls)


def _choose_rest_model(
    *,
    provider_id: str,
    rest_provider: str,
    api_key: str,
    base_url: str,
    fallback_models: Sequence[str],
    default_effort_levels: Sequence[str],
    input_stream: Any,
    output_stream: Any,
    color: bool,
    preloaded_models: Sequence[str] | None = None,
) -> ModelFamily | None:
    if preloaded_models is not None:
        live_models = list(preloaded_models)
    else:
        live_models = list(_probe_provider_models(rest_provider, api_key, base_url).models)
    candidates = live_models if live_models else list(fallback_models)

    if not candidates:
        manual = _prompt_text(
            "Step 3/4 — Model ID",
            input_stream=input_stream,
            output_stream=output_stream,
        )
        if not manual:
            return None
        effs = resolve_model_effort_levels(provider_id, manual, default_levels=default_effort_levels)
        return ModelFamily(label=manual, default_model_id=manual, effort_levels=effs)

    families = group_model_families(
        [(m, m) for m in candidates],
        provider_or_cli_id=provider_id,
        default_effort_levels=default_effort_levels,
    )
    opts = [
        *(
            MenuOption(
                value=f"fam:{idx}",
                label=fam.label,
                hint=_format_family_hint(fam, show_model_id=False),
            )
            for idx, fam in enumerate(families)
        ),
        MenuOption(value="__custom_model__", label="Enter custom model ID..."),
    ]
    picked = select_option(
        "Step 3/4 — Model",
        opts,
        default_index=0,
        input_stream=input_stream,
        output_stream=output_stream,
        color=color,
    )
    if picked is None:
        return None
    chosen = opts[picked].value
    if chosen == "__custom_model__":
        manual = _prompt_text(
            "Enter model ID",
            input_stream=input_stream,
            output_stream=output_stream,
        )
        if not manual:
            return None
        effs = resolve_model_effort_levels(provider_id, manual, default_levels=default_effort_levels)
        return ModelFamily(label=manual, default_model_id=manual, effort_levels=effs)
    return families[int(chosen.split(":", 1)[1])]


def _configure_api_provider(
    preset: ProviderPreset | None,
    *,
    eff_env: Mapping[str, str],
    input_stream: Any,
    output_stream: Any,
    color: bool,
) -> tuple[dict[str, str | None], str] | None:
    alt_base_urls: tuple[str, ...] = ()
    existing_key = ""
    if preset is not None:
        rest_provider = preset.rest_provider
        base_url = preset.base_url
        alt_base_urls = preset.alt_base_urls
        fallback_models = preset.fallback_models
        effort_levels = preset.effort_levels
        for var_name in preset.env_vars:
            if (eff_env.get(var_name) or "").strip():
                existing_key = (eff_env.get(var_name) or "").strip()
                break
        display_label = preset.label
    else:
        proto_opts = [MenuOption(value=v, label=lbl, hint=hint) for v, lbl, hint in _CUSTOM_PROTOCOLS]
        proto_idx = select_option(
            "API Protocol",
            proto_opts,
            default_index=0,
            input_stream=input_stream,
            output_stream=output_stream,
            color=color,
        )
        if proto_idx is None:
            return None
        rest_provider = proto_opts[proto_idx].value
        base_url_val = _prompt_text(
            "API Base URL (e.g. https://api.example.com/v1)",
            input_stream=input_stream,
            output_stream=output_stream,
            validator=_validate_base_url_input,
        )
        if not base_url_val:
            return None
        base_url = base_url_val
        fallback_models = ()
        effort_levels = _DEFAULT_CUSTOM_EFFORTS
        display_label = f"Custom ({rest_provider})"

    live_models: list[str] = []
    api_key = ""
    while True:
        if preset is not None:
            prompt_label = f"Paste {preset.label} API Key"
            if existing_key:
                prompt_label += " (Enter to reuse detected env key, q=cancel)"
            else:
                prompt_label += " (q=cancel)"
        else:
            prompt_label = "Paste API Key (q=cancel)"
        entered_key = _prompt_required_secret(
            prompt_label,
            existing_key=existing_key,
            input_stream=input_stream,
            output_stream=output_stream,
        )
        if not entered_key:
            return None

        output_stream.write(_style("Verifying API key & loading live models...\n", "2", color=color))
        output_stream.flush()
        probe = _probe_provider_models(rest_provider, entered_key, base_url, alt_base_urls=alt_base_urls)
        if probe.auth_error:
            host = (urlsplit(base_url).hostname or base_url).lower()
            err_badge = _style("✗", "1;31", color=color)
            output_stream.write(f"  {err_badge} API key rejected by {host} ({probe.error}).\n")
            if _looks_doubled_key(entered_key):
                output_stream.write(
                    f"  Hint: Your pasted key ({len(entered_key)} chars) appears to be pasted twice.\n"
                )
            output_stream.flush()
            existing_key = ""
            continue
        api_key = entered_key
        if probe.ok:
            if probe.resolved_base_url and probe.resolved_base_url != base_url:
                base_url = probe.resolved_base_url
                ok_mark = _style("✓", "1;32", color=color)
                output_stream.write(f"  {ok_mark} Verified endpoint: {base_url}\n")
                output_stream.flush()
            live_models = list(probe.models)
        elif probe.error:
            warn_mark = _style("⚠", "1;33", color=color)
            output_stream.write(
                f"  {warn_mark} Live /models lookup unavailable ({probe.error}); using preset/manual models.\n"
            )
            output_stream.flush()
        break

    chosen_family = _choose_rest_model(
        provider_id=preset.id if preset is not None else "custom",
        rest_provider=rest_provider,
        api_key=api_key,
        base_url=base_url,
        fallback_models=fallback_models,
        default_effort_levels=effort_levels,
        input_stream=input_stream,
        output_stream=output_stream,
        color=color,
        preloaded_models=live_models,
    )
    if chosen_family is None:
        return None

    effort_choice = _choose_thinking_effort(
        chosen_family.effort_levels,
        model_label=chosen_family.label,
        variant_ids=chosen_family.variant_ids,
        input_stream=input_stream,
        output_stream=output_stream,
        color=color,
    )
    if effort_choice is None:
        return None
    chosen_effort, resolved_variant_id = effort_choice
    if chosen_family.variant_ids and resolved_variant_id:
        chosen_model = resolved_variant_id
        saved_effort = ""
        effort_note = ""
    else:
        chosen_model = chosen_family.default_model_id
        saved_effort = chosen_effort
        effort_note = f", effort={chosen_effort}" if chosen_effort else ""

    env_updates: dict[str, str | None] = {
        "AGENT_CMD": None,
        "BUILDER_BRIEF_NO_AUTO_AGENT": None,
        "LLM_PROVIDER": rest_provider,
        "LLM_BASE_URL": base_url,
        "LLM_API_KEY": api_key,
        "LLM_MODEL": chosen_model,
        "LLM_REASONING_EFFORT": saved_effort or None,
    }
    summary = f"{display_label} ({chosen_model}{effort_note})"
    return env_updates, summary


def _configure_detected_engine(
    engine: DetectedEngine,
    *,
    eff_env: Mapping[str, str],
    input_stream: Any,
    output_stream: Any,
    color: bool,
) -> tuple[dict[str, str | None], str] | None:
    if engine.kind == "cli":
        if engine.id == "agy":
            output_stream.write(_style("Loading live models from agy...\n", "2", color=color))
            output_stream.flush()
        cli_models = fetch_cli_models(engine.id, env=eff_env)
        families = group_model_families(
            cli_models,
            provider_or_cli_id=engine.id,
            default_effort_levels=engine.effort_levels,
        )
        model_opts: list[MenuOption] = [
            MenuOption(
                value="__default__",
                label="★ Follow CLI default / recently used model",
                hint="Omits --model so CLI tracks your active choice",
            )
        ]
        for idx, fam in enumerate(families):
            model_opts.append(
                MenuOption(
                    value=f"fam:{idx}",
                    label=fam.label,
                    hint=_format_family_hint(fam, show_model_id=True),
                )
            )
        model_opts.append(MenuOption(value="__custom_model__", label="Enter custom model ID..."))

        picked = select_option(
            f"Step 3/4 — Model ({engine.label})",
            model_opts,
            default_index=0,
            input_stream=input_stream,
            output_stream=output_stream,
            color=color,
        )
        if picked is None:
            return None
        raw_model = model_opts[picked].value
        chosen_model = ""
        chosen_effort = ""
        if raw_model == "__default__":
            chosen_model = ""
            chosen_effort = ""
        elif raw_model == "__custom_model__":
            custom_m = _prompt_text("Enter model ID", input_stream=input_stream, output_stream=output_stream)
            if not custom_m:
                return None
            chosen_model = custom_m
            custom_effs = (
                ()
                if re.search(r"[-_](?:low|medium|high|xhigh|max)$", custom_m.strip(), re.IGNORECASE)
                else resolve_model_effort_levels(engine.id, custom_m, default_levels=engine.effort_levels)
            )
            eff_choice = _choose_thinking_effort(
                custom_effs,
                model_label=custom_m,
                input_stream=input_stream,
                output_stream=output_stream,
                color=color,
            )
            if eff_choice is None:
                return None
            chosen_effort = eff_choice[0]
        else:
            fam = families[int(raw_model.split(":", 1)[1])]
            eff_choice = _choose_thinking_effort(
                fam.effort_levels,
                model_label=fam.label,
                variant_ids=fam.variant_ids,
                input_stream=input_stream,
                output_stream=output_stream,
                color=color,
            )
            if eff_choice is None:
                return None
            picked_eff, resolved_variant_id = eff_choice
            if fam.variant_ids and resolved_variant_id:
                chosen_model = resolved_variant_id
                chosen_effort = ""
            else:
                chosen_model = fam.default_model_id
                chosen_effort = picked_eff

        agent_cmd = build_cli_agent_cmd(engine.id, model=chosen_model, effort=chosen_effort)
        env_updates: dict[str, str | None] = {
            "AGENT_CMD": agent_cmd,
            "BUILDER_BRIEF_NO_AUTO_AGENT": None,
            "LLM_API_KEY": None,
            "LLM_PROVIDER": None,
            "LLM_BASE_URL": None,
            "LLM_MODEL": None,
            "LLM_REASONING_EFFORT": None,
        }
        model_note = chosen_model or "CLI default"
        effort_note = f", effort={chosen_effort}" if chosen_effort else ""
        return env_updates, f"{engine.label} ({model_note}{effort_note})"

    # Detected local env_key
    api_key = (eff_env.get(engine.env_var) or "").strip()
    if not api_key:
        return None
    preset = _PROVIDER_BY_ID.get(engine.id)
    fallback = preset.fallback_models if preset is not None else ()
    chosen_family = _choose_rest_model(
        provider_id=engine.id,
        rest_provider=engine.rest_provider or "openai",
        api_key=api_key,
        base_url=engine.base_url,
        fallback_models=fallback,
        default_effort_levels=engine.effort_levels,
        input_stream=input_stream,
        output_stream=output_stream,
        color=color,
    )
    if chosen_family is None:
        return None

    effort_choice = _choose_thinking_effort(
        chosen_family.effort_levels,
        model_label=chosen_family.label,
        variant_ids=chosen_family.variant_ids,
        input_stream=input_stream,
        output_stream=output_stream,
        color=color,
    )
    if effort_choice is None:
        return None
    chosen_effort, resolved_variant_id = effort_choice
    if chosen_family.variant_ids and resolved_variant_id:
        chosen_model = resolved_variant_id
        saved_effort = ""
        effort_note = ""
    else:
        chosen_model = chosen_family.default_model_id
        saved_effort = chosen_effort
        effort_note = f", effort={chosen_effort}" if chosen_effort else ""

    env_updates = {
        "AGENT_CMD": None,
        "BUILDER_BRIEF_NO_AUTO_AGENT": None,
        "LLM_PROVIDER": engine.rest_provider or "openai",
        "LLM_BASE_URL": engine.base_url,
        "LLM_API_KEY": api_key,
        "LLM_MODEL": chosen_model,
        "LLM_REASONING_EFFORT": saved_effort or None,
    }
    return env_updates, f"{engine.label} ({chosen_model}{effort_note})"


def _build_youtube_fallback_menu(existing_yt_key: str) -> tuple[str, list[MenuOption]]:
    """Build compact YouTube fallback menu options that fit standard 80-column terminals without truncation."""
    title = "Optional — YouTube Transcript Fallback"
    if existing_yt_key.strip():
        return title, [
            MenuOption(
                value="__keep__",
                label="Keep existing YOUTUBE_TRANSCRIPT_API_KEY",
                hint="Fallback only",
            ),
            MenuOption(
                value="__set__",
                label="Replace YOUTUBE_TRANSCRIPT_API_KEY",
                hint="25 free/mo fallback",
            ),
            MenuOption(
                value="__remove__",
                label="Remove YOUTUBE_TRANSCRIPT_API_KEY",
                hint="Delete from .env",
            ),
        ]
    return title, [
        MenuOption(
            value="__skip__",
            label="Skip (free YouTube captions only)",
            hint="Works on residential IPs",
        ),
        MenuOption(
            value="__set__",
            label="Set YOUTUBE_TRANSCRIPT_API_KEY",
            hint="Recommended · 25 free/mo fallback",
        ),
    ]


def _configure_youtube_transcript_fallback(
    eff_env: Mapping[str, str],
    *,
    input_stream: Any,
    output_stream: Any,
    color: bool,
) -> tuple[dict[str, str | None], str] | None:
    """Optional `brief deep` YouTube transcript fallback configuration (zero-key safe)."""
    existing_yt_key = (eff_env.get("YOUTUBE_TRANSCRIPT_API_KEY") or "").strip()
    title, opts = _build_youtube_fallback_menu(existing_yt_key)
    output_stream.write(
        _style(
            "For `brief deep`: free captions run first; youtube-transcript.io (25 free/mo) is fallback only.\n",
            "2",
            color=color,
        )
    )
    output_stream.flush()

    picked = select_option(
        title,
        opts,
        default_index=0,
        input_stream=input_stream,
        output_stream=output_stream,
        color=color,
    )
    if picked is None:
        return None

    choice = opts[picked].value
    if choice == "__skip__":
        return {}, "free captions only (optional fallback skipped)"
    if choice == "__keep__":
        return {}, "free first + youtube-transcript.io fallback (configured)"
    if choice == "__remove__":
        return {"YOUTUBE_TRANSCRIPT_API_KEY": None}, "free captions only (fallback key removed)"

    output_stream.write(
        _style(
            "  Get a free API key (25 free videos/mo) at https://www.youtube-transcript.io\n"
            "  Only consumed by `brief deep` when free YouTube captions are blocked or fail.\n",
            "2",
            color=color,
        )
    )
    output_stream.flush()
    entered_key = _prompt_required_secret(
        "Paste YOUTUBE_TRANSCRIPT_API_KEY (q=cancel)",
        input_stream=input_stream,
        output_stream=output_stream,
    )
    if not entered_key:
        return None
    return (
        {"YOUTUBE_TRANSCRIPT_API_KEY": entered_key},
        "free first + youtube-transcript.io fallback (configured)",
    )


def run_config_wizard(
    user_dir: Path,
    *,
    input_stream: Any = None,
    output_stream: Any = None,
    env: Mapping[str, str] | None = None,
) -> int:
    """Run the interactive `brief config` wizard without mutating files on cancel."""
    in_stream = sys.stdin if input_stream is None else input_stream
    out_stream = sys.stdout if output_stream is None else output_stream
    use_color = supports_color(out_stream)

    base_dir = Path(user_dir)
    cfg = load_config(base_dir)
    existing_cfg_exists = (base_dir / "config.json").is_file()

    eff_env: dict[str, str] = dict(load_env_file(base_dir / ".env"))
    source_env = os.environ if env is None else env
    for k, v in source_env.items():
        if str(v or "").strip():
            eff_env[str(k)] = str(v)

    def _cancel(code: int = 0) -> int:
        out_stream.write("\nConfiguration cancelled. No files were modified.\n")
        out_stream.flush()
        return code

    try:
        header = _style("BRIEF Interactive Setup", "1;36", color=use_color)
        out_stream.write(f"\n{header}\n\n")
        out_stream.flush()

        # Step 1/4: Language & Timezone
        cur_lang = str(cfg.get("language") or "en").strip()
        if cur_lang == "bilingual":
            cur_lang = "bilingual:zh"
        lang_opts = [MenuOption(value=v, label=lbl, hint=hint) for v, lbl, hint in _LANGUAGE_CHOICES]
        lang_default = 0
        for idx, opt in enumerate(lang_opts):
            if opt.value.lower() == cur_lang.lower():
                lang_default = idx
                break
        lang_idx = select_option(
            "Step 1/4 — Output Language",
            lang_opts,
            default_index=lang_default,
            input_stream=in_stream,
            output_stream=out_stream,
            color=use_color,
        )
        if lang_idx is None:
            return _cancel(0)
        chosen_lang = lang_opts[lang_idx].value
        if chosen_lang == "__custom__":
            custom_lang = _prompt_text(
                "Enter language code (e.g. ko, de, bilingual:ja)",
                input_stream=in_stream,
                output_stream=out_stream,
                validator=_validate_language_input,
            )
            if not custom_lang:
                return _cancel(0)
            chosen_lang = custom_lang.strip()

        cur_tz = str(cfg.get("timezone") or "").strip()
        if existing_cfg_exists and (cfg.get("onboarding_complete") or (cur_tz and cur_tz.upper() != "UTC")):
            tz_default = cur_tz or detect_local_timezone()
        else:
            tz_default = detect_local_timezone()
        chosen_tz = _prompt_text(
            "Step 1/4 — Timezone (IANA name, e.g. Asia/Shanghai, America/Los_Angeles, UTC)",
            default=tz_default,
            input_stream=in_stream,
            output_stream=out_stream,
            validator=_validate_timezone_input,
        )
        if not chosen_tz:
            return _cancel(0)
        chosen_tz = chosen_tz.strip()
        out_stream.write("\n")
        out_stream.flush()

        # Step 2/4: AI Drafting Engine Discovery
        out_stream.write(_style("Scanning local AI engines...\n", "2", color=use_color))
        out_stream.flush()
        engines = discover_local_engines(eff_env, check_auth=True)
        ready_engines = [e for e in engines if e.status == "ready"]
        inactive_engines = [e for e in engines if e.status != "ready"]

        env_updates: dict[str, str | None]
        engine_summary: str

        if ready_engines:
            engine_opts: list[MenuOption] = []
            for idx, eng in enumerate(ready_engines):
                engine_opts.append(
                    MenuOption(
                        value=f"engine:{idx}",
                        label=eng.label,
                        hint=f"{eng.detail} [ready]",
                    )
                )
            for idx, eng in enumerate(inactive_engines):
                engine_opts.append(
                    MenuOption(
                        value=f"inactive:{idx}",
                        label=f"⚠ {eng.label}",
                        hint=f"{eng.status}: {eng.detail}",
                        disabled=True,
                    )
                )
            engine_opts.append(
                MenuOption(
                    value="__api_key__",
                    label="Configure another AI API Key (8 mainstream / Custom)",
                )
            )
            engine_opts.append(
                MenuOption(
                    value="__radar__",
                    label="Skip AI setup (0-key Live Cloud Signal Radar)",
                    hint="Zero API keys — read live signals directly",
                )
            )

            picked = select_option(
                "Step 2/4 — AI Drafting Engine (Detected Locally)",
                engine_opts,
                default_index=0,
                input_stream=in_stream,
                output_stream=out_stream,
                color=use_color,
            )
            if picked is None:
                return _cancel(0)
            sel_val = engine_opts[picked].value
            if sel_val.startswith("engine:"):
                eng = ready_engines[int(sel_val.split(":", 1)[1])]
                configured = _configure_detected_engine(
                    eng,
                    eff_env=eff_env,
                    input_stream=in_stream,
                    output_stream=out_stream,
                    color=use_color,
                )
                if configured is None:
                    return _cancel(0)
                env_updates, engine_summary = configured
            elif sel_val == "__api_key__":
                prov_opts = [
                    *(MenuOption(value=f"preset:{p.id}", label=p.label, hint=p.base_url) for p in PROVIDER_CATALOG),
                    MenuOption(value="__custom_api__", label="Custom API Key / Base URL"),
                ]
                p_idx = select_option(
                    "Step 2/4 — Select AI Provider",
                    prov_opts,
                    default_index=0,
                    input_stream=in_stream,
                    output_stream=out_stream,
                    color=use_color,
                )
                if p_idx is None:
                    return _cancel(0)
                p_val = prov_opts[p_idx].value
                preset = _PROVIDER_BY_ID.get(p_val.split(":", 1)[1]) if p_val.startswith("preset:") else None
                configured = _configure_api_provider(
                    preset,
                    eff_env=eff_env,
                    input_stream=in_stream,
                    output_stream=out_stream,
                    color=use_color,
                )
                if configured is None:
                    return _cancel(0)
                env_updates, engine_summary = configured
            else:
                env_updates = {
                    "AGENT_CMD": None,
                    "BUILDER_BRIEF_NO_AUTO_AGENT": "1",
                    "LLM_API_KEY": None,
                    "LLM_PROVIDER": None,
                    "LLM_BASE_URL": None,
                    "LLM_MODEL": None,
                    "LLM_REASONING_EFFORT": None,
                }
                engine_summary = "0-key Live Cloud Signal Radar"
        else:
            fallback_opts: list[MenuOption] = []
            for idx, eng in enumerate(inactive_engines):
                fallback_opts.append(
                    MenuOption(
                        value=f"inactive:{idx}",
                        label=f"⚠ {eng.label}",
                        hint=f"{eng.status}: {eng.detail}",
                        disabled=True,
                    )
                )
            for p in PROVIDER_CATALOG:
                fallback_opts.append(MenuOption(value=f"preset:{p.id}", label=p.label, hint=p.base_url))
            fallback_opts.append(MenuOption(value="__custom_api__", label="Custom API Key / Base URL"))
            fallback_opts.append(
                MenuOption(
                    value="__radar__",
                    label="Skip AI setup (0-key Live Cloud Signal Radar)",
                    hint="Zero API keys — read live signals directly",
                )
            )
            picked = select_option(
                "Step 2/4 — Choose AI Provider (No Signed-In Local CLI Found)",
                fallback_opts,
                default_index=len(inactive_engines),
                input_stream=in_stream,
                output_stream=out_stream,
                color=use_color,
            )
            if picked is None:
                return _cancel(0)
            sel_val = fallback_opts[picked].value
            if sel_val == "__radar__":
                env_updates = {
                    "AGENT_CMD": None,
                    "BUILDER_BRIEF_NO_AUTO_AGENT": "1",
                    "LLM_API_KEY": None,
                    "LLM_PROVIDER": None,
                    "LLM_BASE_URL": None,
                    "LLM_MODEL": None,
                    "LLM_REASONING_EFFORT": None,
                }
                engine_summary = "0-key Live Cloud Signal Radar"
            else:
                preset = _PROVIDER_BY_ID.get(sel_val.split(":", 1)[1]) if sel_val.startswith("preset:") else None
                configured = _configure_api_provider(
                    preset,
                    eff_env=eff_env,
                    input_stream=in_stream,
                    output_stream=out_stream,
                    color=use_color,
                )
                if configured is None:
                    return _cancel(0)
                env_updates, engine_summary = configured

        # Optional YouTube Transcript Fallback (`brief deep`)
        yt_configured = _configure_youtube_transcript_fallback(
            eff_env,
            input_stream=in_stream,
            output_stream=out_stream,
            color=use_color,
        )
        if yt_configured is None:
            return _cancel(0)
        yt_env_updates, yt_summary = yt_configured
        env_updates.update(yt_env_updates)

        # Atomic commit only after every step completes cleanly
        cfg["language"] = chosen_lang
        cfg["timezone"] = chosen_tz
        cfg["onboarding_complete"] = True
        cfg_path = save_config(cfg, base_dir)
        env_path = update_env_file(base_dir, env_updates)

        ok_badge = _style("[OK]", "1;32", color=use_color)
        cfg_display = _collapse_home_display(str(cfg_path))
        env_display = _collapse_home_display(str(env_path))
        out_stream.write(
            f"\n{ok_badge} Saved configuration:\n"
            f"  Language : {chosen_lang}\n"
            f"  Timezone : {chosen_tz}\n"
            f"  AI Engine: {engine_summary}\n"
            f"  YouTube  : {yt_summary}\n"
            f"  Files    : {cfg_display} & {env_display}\n"
            "\nNext: run `brief doctor` to verify live health & connectivity.\n"
        )
        out_stream.flush()
        return 0
    except KeyboardInterrupt:
        return _cancel(130)
