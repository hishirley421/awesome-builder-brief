#!/usr/bin/env python3
from __future__ import annotations

import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

MAX_LEN = 3800
ATTRIBUTION_MD = "\n\n---\n*Generated with [Awesome Builder Brief](https://github.com/hishirley421/awesome-builder-brief)*"
_CODE_HANDLE_RE = re.compile(r"`@([A-Za-z0-9_]{2,})`")
_BARE_HANDLE_RE = re.compile(r"(?<![A-Za-z0-9_./\u2060])@([A-Za-z0-9_]{2,})")
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_MD_CODE_RE = re.compile(r"`([^`]+)`")


def load_env(path: Path) -> dict[str, str]:
    env = dict(os.environ)
    if path.is_file():
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return env


def _escape_handles(text: str) -> str:
    return _BARE_HANDLE_RE.sub("@\u2060\\1", text)


def _render_link_label(label: str) -> str:
    # Render inline code inside link labels cleanly without nested token collisions
    label = _CODE_HANDLE_RE.sub("@\u2060\\1", label)
    parts: list[str] = []
    pos = 0
    for m in _MD_CODE_RE.finditer(label):
        if m.start() > pos:
            parts.append(_escape_handles(html.escape(label[pos : m.start()], quote=False)))
        parts.append(f"<code>{html.escape(m.group(1), quote=False)}</code>")
        pos = m.end()
    if pos < len(label):
        parts.append(_escape_handles(html.escape(label[pos:], quote=False)))
    return "".join(parts)


def _inline_to_html(text: str) -> str:
    tokens: list[str] = []

    def _stash(rendered: str) -> str:
        idx = len(tokens)
        tokens.append(rendered)
        return f"%%ABBTOK{idx}%%"

    # 1. Convert `@handle` to plain @\u2060handle (non-breaking) so only real links appear in blue
    text = _CODE_HANDLE_RE.sub("@\u2060\\1", text)

    # 2. Stash Markdown links FIRST (handling any `code` inside link labels inline)
    text = _MD_LINK_RE.sub(
        lambda m: _stash(
            f'<a href="{html.escape(m.group(2), quote=True)}">{_render_link_label(m.group(1))}</a>'
        ),
        text,
    )

    # 3. Stash remaining inline `code` spans
    text = _MD_CODE_RE.sub(
        lambda m: _stash(f"<code>{html.escape(m.group(1), quote=False)}</code>"),
        text,
    )

    # 4. Escape prose, neutralize bare @handles, apply bold/italic
    escaped = _escape_handles(html.escape(text, quote=False))
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", escaped)
    escaped = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", r"<i>\1</i>", escaped)

    # 5. Restore tokens in REVERSE order so nested placeholders never survive
    for idx in range(len(tokens) - 1, -1, -1):
        escaped = escaped.replace(f"%%ABBTOK{idx}%%", tokens[idx])
    return escaped


def _format_table_row(cells: list[str]) -> str:
    normalized = [c.replace("\u00a0", " ").replace("\u2011", "-").strip() for c in cells]
    non_empty = [c for c in normalized if c]
    if not non_empty:
        return ""
    rendered = [_inline_to_html(c) for c in non_empty]
    if len(rendered) >= 3 and re.fullmatch(r"\d+", non_empty[0]):
        idx_num, rest = rendered[0], rendered[1:]
        if len(rest) == 3:
            return f"<b>{idx_num}.</b> {rest[0]} — {rest[1]} ({rest[2]})"
        return f"<b>{idx_num}.</b> " + " · ".join(rest)
    return " · ".join(rendered)


def md_to_telegram_units(md_text: str) -> list[str]:
    """Convert Markdown into atomic Telegram HTML units so headings and replies never split across messages."""
    units: list[str] = []
    cur_lines: list[str] = []
    quote_buf: list[str] = []
    in_table_header = False

    def _flush_quote() -> None:
        if quote_buf:
            cur_lines.append("<blockquote>" + "\n".join(quote_buf) + "</blockquote>")
            quote_buf.clear()

    def _flush_unit() -> None:
        _flush_quote()
        joined = re.sub(r"\n{3,}", "\n\n", "\n".join(cur_lines)).strip()
        if joined:
            units.append(joined)
        cur_lines.clear()

    raw_lines = md_text.splitlines()
    for i, raw_line in enumerate(raw_lines):
        line = raw_line.rstrip()
        stripped = line.strip()

        if stripped.startswith(">"):
            quote_buf.append(_inline_to_html(stripped[1:].lstrip()))
            continue
        _flush_quote()

        if not stripped:
            in_table_header = False
            if cur_lines and cur_lines[-1] != "":
                cur_lines.append("")
            continue

        if stripped in ("---", "***", "___"):
            cur_lines.append("━━━━━━━━━━")
            continue

        if re.match(r"^#\s+", stripped):
            _flush_unit()
            title = re.sub(r"^#\s+", "", stripped)
            cur_lines.append(f"<b>{_inline_to_html(title)}</b>")
            continue

        if re.match(r"^##\s+", stripped):
            # Keep title attached to the very first ## section; start a fresh atomic unit for later sections
            has_only_title = len(cur_lines) <= 2 and all(
                (not ln or ln.startswith("<b>")) for ln in cur_lines
            )
            if cur_lines and not has_only_title:
                _flush_unit()
            sec = re.sub(r"^##\s+", "", stripped)
            if units or cur_lines:
                cur_lines.append("━━━━━━━━━━")
            cur_lines.append(f"<b>▌ {_inline_to_html(sec)}</b>")
            continue

        if re.match(r"^###\s+", stripped):
            # Keep the ## section header attached to item #1; start a fresh atomic unit for items #2+
            non_empty = [ln for ln in cur_lines if ln]
            only_section_hdr = bool(non_empty) and all(
                ln == "━━━━━━━━━━" or ln.startswith("<b>▌ ") for ln in non_empty
            )
            if cur_lines and not only_section_hdr:
                _flush_unit()
            heading = re.sub(r"^###\s+", "", stripped)
            cur_lines.append(f"<b>{_inline_to_html(heading)}</b>")
            continue

        if re.match(r"^[-*]\s+", stripped):
            cur_lines.append("• " + _inline_to_html(re.sub(r"^[-*]\s+", "", stripped)))
            continue

        if stripped.startswith("|") and stripped.endswith("|"):
            cells = [c.replace(r"\|", "|").strip() for c in re.split(r"(?<!\\)\|", stripped.strip("|"))]
            if all(re.fullmatch(r":?-+:?", c) for c in cells if c):
                in_table_header = False
                continue
            next_line = raw_lines[i + 1].strip() if i + 1 < len(raw_lines) else ""
            if next_line.startswith("|") and re.fullmatch(r"[\s|:-]+", next_line):
                in_table_header = True
                continue
            if not in_table_header:
                row_html = _format_table_row(cells)
                if row_html:
                    cur_lines.append(row_html)
            continue

        cur_lines.append(_inline_to_html(line))

    _flush_unit()
    return units


def md_to_telegram_html(md_text: str) -> str:
    return "\n\n".join(md_to_telegram_units(md_text))


def chunk_html_units(units: list[str], limit: int = MAX_LEN) -> list[str]:
    """Pack atomic HTML units into Telegram messages without splitting headings from bodies."""
    chunks: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for unit in units:
        add_len = len(unit) + (2 if cur else 0)
        if cur and cur_len + add_len > limit:
            chunks.append("\n\n".join(cur))
            cur, cur_len = [unit], len(unit)
        elif len(unit) > limit:
            if cur:
                chunks.append("\n\n".join(cur))
                cur, cur_len = [], 0
            for blk in unit.split("\n\n"):
                if cur and cur_len + len(blk) + 2 > limit:
                    chunks.append("\n\n".join(cur))
                    cur, cur_len = [blk], len(blk)
                else:
                    cur.append(blk)
                    cur_len += len(blk) + (2 if len(cur) > 1 else 0)
        else:
            cur.append(unit)
            cur_len += add_len
    if cur:
        chunks.append("\n\n".join(cur))
    return chunks


def post_chunk(token: str, chat_id: str, text: str, parse_mode: str | None) -> None:
    payload: dict[str, object] = {
        "chat_id": chat_id,
        "text": text,
        "disable_web_page_preview": True,
    }
    if parse_mode:
        payload["parse_mode"] = parse_mode
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        if not data.get("ok"):
            raise RuntimeError(f"Telegram API error: {data.get('description', data)}")


def main() -> int:
    env = load_env(Path.home() / ".awesome-builder-brief" / ".env")
    token = env.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = env.get("TELEGRAM_CHAT_ID", "")
    if not token or not chat_id:
        print("Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID in ~/.awesome-builder-brief/.env", file=sys.stderr)
        return 1
    body = sys.stdin.read().strip()
    if not body:
        return 0
    if env.get("BRIEF_ATTRIBUTION", "").strip().lower() in ("1", "true", "yes"):
        body += ATTRIBUTION_MD
    chunks = chunk_html_units(md_to_telegram_units(body))
    for idx, chunk in enumerate(chunks):
        try:
            post_chunk(token, chat_id, chunk, "HTML")
        except urllib.error.HTTPError as exc:
            if exc.code == 400:
                post_chunk(token, chat_id, re.sub(r"<[^>]+>", "", chunk), None)
            else:
                raise
        if idx + 1 < len(chunks):
            time.sleep(0.4)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
