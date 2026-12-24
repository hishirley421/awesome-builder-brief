# Turnkey Delivery Recipes (`delivery.command` & Local Vault)

> [← Back to README](../README.md) · [简体中文主页](../README.zh-CN.md) · [Technical Reference](./REFERENCE.md)

Awesome Builder Brief keeps its Python core free of messaging SDK bloat by outputting **pure standard Markdown**. When you want automated push delivery from `brief auto` (or manual piping from `brief demo` / agent runs), attach any lightweight script to `delivery.command` in `~/.awesome-builder-brief/config.json`.

> **Push vs. Interactive Step-2 Deep-Dive**: One-way webhooks (Telegram Bot push, Feishu Custom Bot, Email, Slack, Discord) deliver full daily/weekly digests with clickable links straight to original X threads, YouTube videos, blogs, GitHub repos, and HN discussions. To trigger interactive **Step-2 Deep-Nav / Deep-Dive** (`#N` or pasting a new URL), reply inside your coding agent (Claude Code / Codex / Cursor / Antigravity) — or reply directly in chat when running inside a two-way persistent agent such as OpenClaw.

---

## Mobile Push Previews

Any mode (`x`, `podcast-week`, `blog`, `gh-hn`) pushes the same `SKILL.md` Markdown digest through `delivery.command` — shown below as interactive iPhone scroll previews of Mode 1 (click either card to open the full-length static capture):

<table>
<tr>
  <td align="center" width="50%" valign="top">
    <a href="./assets/mobile-telegram-en-full.webp"><img src="./assets/mobile-telegram-en-card.webp" alt="Telegram Mobile Push Preview (English)" width="320"></a>
    <br><sub><b>Telegram · English</b></sub>
  </td>
  <td align="center" width="50%" valign="top">
    <a href="./assets/mobile-feishu-zh-full.webp"><img src="./assets/mobile-feishu-zh-card.webp" alt="Feishu Card 2.0 Mobile Push Preview (Chinese)" width="320"></a>
    <br><sub><b>Feishu · 简体中文</b></sub>
  </td>
</tr>
</table>

---

## How `delivery.command` Works

When `delivery.mode` is `"custom_command"` (or `"local_file"` with a command set), `brief auto` executes `delivery.command` with `shell=False` and passes:

- **`stdin`**: the final pure standard Markdown digest (UTF-8)
- **`BRIEF_KIND`**: one of `x`, `podcast-week`, `yt`, `blog`, `blog-deep`, `gh-hn`
- **`BRIEF_TARGET_ID`**: optional target identifier (e.g., YouTube video ID or blog URL)
- **`BRIEF_FILE`**: path to the archived Markdown file (when local archiving is enabled)

For `x`, `blog`, and `gh-hn`, `brief auto` commits deduplication state (`record-x` / `record-blogs` / `record-gh-hn`) **only after `delivery.command` exits with status `0`**.

Create a private hooks directory first:

```bash
mkdir -p ~/.awesome-builder-brief/hooks
```

Every script below uses **Python 3.9+ standard library only** (`0` extra pip packages) and reads secrets strictly from `~/.awesome-builder-brief/.env` (`chmod 600`).

### Optional Attribution Footer (Default: Off)

Every push hook below supports an opt-in attribution line via `~/.awesome-builder-brief/.env`:

```dotenv
# Optional (default off): append a subtle repo credit line when sharing digests externally
BRIEF_ATTRIBUTION=1
```

Leave `BRIEF_ATTRIBUTION` unset (or `0`) for completely clean digests with zero footer.

---

## 1. Local Folder / Obsidian Vault (Zero Hook Needed)

If you read digests in Obsidian, Notion Import, or any Markdown folder, no hook script is required:

```bash
"$SKILL_DIR/.venv/bin/brief" config set delivery.mode local_file
"$SKILL_DIR/.venv/bin/brief" config set delivery.local_dir ~/Obsidian/BuilderBrief
# Optional: keep archives forever (default auto-prunes after 7 days)
"$SKILL_DIR/.venv/bin/brief" config set delivery.retention_days 0
```

---

## 2. Telegram Bot (Free, ~3 Minutes)

### Step A — Create a Bot & Find Your Chat ID

1. Open Telegram, search for `@BotFather`, and send `/newbot`.
2. Pick a display name (e.g., `My Builder Brief`) and a username ending in `bot`.
3. Copy the bot token `@BotFather` returns into `~/.awesome-builder-brief/.env`:
   ```dotenv
   TELEGRAM_BOT_TOKEN=<your_bot_token>
   ```
4. Open a chat with your new bot and send any message (e.g., `hi`) — Telegram requires an initial message before bots can push to you.
5. Fetch your numeric `chat_id` (read token from `.env` so it stays out of shell history):
   ```bash
   python3 -c 'import json, os, urllib.request; env=dict(l.split("=",1) for l in open(os.path.expanduser("~/.awesome-builder-brief/.env")) if "=" in l and not l.startswith("#")); tok=env["TELEGRAM_BOT_TOKEN"].strip(); data=json.loads(urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/getUpdates").read()); print(data["result"][-1]["message"]["chat"]["id"])'
   ```
6. Save `TELEGRAM_CHAT_ID=<your_numeric_chat_id>` in `~/.awesome-builder-brief/.env` (note: use the numeric ID, not the bot's `@username`).

### Step B — Save `~/.awesome-builder-brief/hooks/send_telegram.py`

This hook converts pure standard Markdown into clean **Telegram HTML**:
- Preserves nested code tokens inside clickable links (`[`GLM-5.4-BF16`](...)`, `` `research-visuals` ``) without placeholder collisions;
- Inserts clear section dividers (`━━━━━━━━━━`) and `<b>▌ SECTION</b>` headers for mobile hierarchy;
- Renders `@handle` with a zero-width non-breaking word joiner (`@\u2060handle`) instead of blue monospace `<code>` so **only real clickable links appear in blue**, Telegram never auto-links random handles, and `@` never wraps separately from the username;
- Keeps every `### N.` topic (heading + body + replies) atomic inside one message so headings are never orphaned across message boundaries, and formats Mode 2/3 Markdown tables as crisp numbered rows.

```python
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
    rendered = [_inline_to_html(c) for c in cells if c]
    if not rendered:
        return ""
    if len(rendered) >= 3 and re.fullmatch(r"\d+", cells[0].strip()):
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
            cells = [c.strip() for c in stripped.strip("|").split("|")]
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
```

### Step C — Enable & Dry-Run

```bash
chmod +x ~/.awesome-builder-brief/hooks/send_telegram.py
"$SKILL_DIR/.venv/bin/brief" demo x | ~/.awesome-builder-brief/hooks/send_telegram.py
"$SKILL_DIR/.venv/bin/brief" config set delivery.mode custom_command
"$SKILL_DIR/.venv/bin/brief" config set delivery.command '["python3", "~/.awesome-builder-brief/hooks/send_telegram.py"]'
```

*(Replace `~` in `delivery.command` with your expanded home path if your runner does not expand `~`, or wrap via a PATH script.)*

---

## 3. Email via Resend (Free Tier: 100 Emails / Day)

### Step A — Get an API Key

1. Sign up at [resend.com](https://resend.com) and create an API key.
2. Add credentials to `~/.awesome-builder-brief/.env`:
   ```dotenv
   RESEND_API_KEY=<your_resend_api_key>
   BRIEF_EMAIL_TO=you@example.com
   BRIEF_EMAIL_FROM="Awesome Builder Brief <onboarding@resend.dev>"
   ```

### Step B — Save `~/.awesome-builder-brief/hooks/send_email.py`

```python
#!/usr/bin/env python3
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import urllib.request
from pathlib import Path

ATTRIBUTION_MD = "\n\n---\nGenerated with Awesome Builder Brief: https://github.com/hishirley421/awesome-builder-brief"


def load_env(path: Path) -> dict[str, str]:
    env = dict(os.environ)
    if path.is_file():
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return env


def main() -> int:
    env = load_env(Path.home() / ".awesome-builder-brief" / ".env")
    api_key = env.get("RESEND_API_KEY", "")
    to_addr = env.get("BRIEF_EMAIL_TO", "")
    from_addr = env.get("BRIEF_EMAIL_FROM", "Awesome Builder Brief <onboarding@resend.dev>")
    if not api_key or not to_addr:
        print("Missing RESEND_API_KEY or BRIEF_EMAIL_TO in ~/.awesome-builder-brief/.env", file=sys.stderr)
        return 1
    body = sys.stdin.read().strip()
    if not body:
        return 0
    if env.get("BRIEF_ATTRIBUTION", "").strip().lower() in ("1", "true", "yes"):
        body += ATTRIBUTION_MD
    kind = os.environ.get("BRIEF_KIND", "digest")
    today = dt.date.today().isoformat()
    payload = {
        "from": from_addr,
        "to": [to_addr],
        "subject": f"Awesome Builder Brief ({kind}) — {today}",
        "text": body,
    }
    req = urllib.request.Request(
        "https://api.resend.com/emails",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        resp.read()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

Dry-run: `chmod +x ~/.awesome-builder-brief/hooks/send_email.py && "$SKILL_DIR/.venv/bin/brief" demo x | ~/.awesome-builder-brief/hooks/send_email.py`.

---

## 4. Feishu / Lark Custom Bot Webhook (Card 2.0 Markdown)

### Step A — Create a Group Custom Bot

1. In your Feishu / Lark group: **Settings → Bots → Add Bot → Custom Bot**.
2. Copy the Webhook URL (and optional signature secret) into `~/.awesome-builder-brief/.env`:
   ```dotenv
   FEISHU_WEBHOOK_URL=https://open.feishu.cn/open-apis/bot/v2/hook/<your_hook_id>
   # Optional if "Signature Verification" is enabled:
   FEISHU_WEBHOOK_SECRET=<your_secret>
   ```

### Step B — Save `~/.awesome-builder-brief/hooks/send_feishu.py`

This hook converts Mode 2/3 GFM pipe tables into clean Feishu-compatible numbered rows, inserts native Card 2.0 `{"tag": "hr"}` dividers between `##` sections, and strictly fails on non-zero Feishu JSON business error codes (so `brief auto` never commits dedup state on a rejected push).

```python
#!/usr/bin/env python3
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

MAX_BYTES = 18000
ATTRIBUTION_MD = "\n\n---\n*Generated with [Awesome Builder Brief](https://github.com/hishirley421/awesome-builder-brief)*"


def load_env(path: Path) -> dict[str, str]:
    env = dict(os.environ)
    if path.is_file():
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return env


def sign(timestamp: str, secret: str) -> str:
    digest = hmac.new(f"{timestamp}\n{secret}".encode("utf-8"), digestmod=hashlib.sha256).digest()
    return base64.b64encode(digest).decode("ascii")


def normalize_feishu_markdown(md_text: str) -> str:
    """Convert GFM pipe tables into clean numbered lines compatible with Feishu Card 2.0 mobile & desktop."""
    raw_lines = md_text.splitlines()
    out: list[str] = []
    i = 0
    while i < len(raw_lines):
        stripped = raw_lines[i].strip()
        next_stripped = raw_lines[i + 1].strip() if i + 1 < len(raw_lines) else ""
        if (
            stripped.startswith("|")
            and stripped.endswith("|")
            and next_stripped.startswith("|")
            and re.fullmatch(r"[\s|:-]+", next_stripped)
        ):
            i += 2  # skip header + separator
            while i < len(raw_lines):
                row_s = raw_lines[i].strip()
                if not (row_s.startswith("|") and row_s.endswith("|")):
                    break
                cells = [c.strip() for c in row_s.strip("|").split("|") if c.strip()]
                if len(cells) >= 3 and re.fullmatch(r"\d+", cells[0]):
                    if len(cells) == 4:
                        out.append(f"{cells[0]}. **{cells[1]}** · {cells[2]} (`{cells[3]}`)")
                    else:
                        out.append(f"{cells[0]}. " + " · ".join(cells[1:]))
                elif cells:
                    out.append("- " + " · ".join(cells))
                i += 1
            continue
        out.append(raw_lines[i])
        i += 1
    return "\n".join(out)


def build_feishu_elements(md_part: str) -> list[dict[str, object]]:
    """Split a card body into markdown blocks separated by native Feishu Card 2.0 hr dividers at ## headings."""
    sections: list[str] = []
    cur: list[str] = []
    for line in md_part.splitlines():
        if re.match(r"^##\s+", line.strip()) and any(ln.strip() for ln in cur):
            sections.append("\n".join(cur).strip())
            cur = [line]
        else:
            cur.append(line)
    if any(ln.strip() for ln in cur):
        sections.append("\n".join(cur).strip())

    elements: list[dict[str, object]] = []
    for idx, sec in enumerate(sections):
        if idx > 0:
            elements.append({"tag": "hr"})
        elements.append({"tag": "markdown", "content": sec})
    return elements


def chunk_md(text: str, max_bytes: int = MAX_BYTES) -> list[str]:
    parts: list[str] = []
    cur: list[str] = []
    cur_bytes = 0
    for line in text.splitlines(keepends=True):
        lb = len(line.encode("utf-8"))
        if cur and cur_bytes + lb > max_bytes:
            parts.append("".join(cur).strip())
            cur, cur_bytes = [line], lb
        else:
            cur.append(line)
            cur_bytes += lb
    if cur:
        parts.append("".join(cur).strip())
    return parts


def main() -> int:
    env = load_env(Path.home() / ".awesome-builder-brief" / ".env")
    url = env.get("FEISHU_WEBHOOK_URL", "")
    secret = env.get("FEISHU_WEBHOOK_SECRET", "")
    if not url:
        print("Missing FEISHU_WEBHOOK_URL in ~/.awesome-builder-brief/.env", file=sys.stderr)
        return 1
    body = sys.stdin.read().strip()
    if not body:
        return 0
    if env.get("BRIEF_ATTRIBUTION", "").strip().lower() in ("1", "true", "yes"):
        body += ATTRIBUTION_MD
    lines = body.splitlines()
    title = lines[0].lstrip("# ").strip() if lines and lines[0].startswith("#") else "Awesome Builder Brief"
    content = "\n".join(lines[1:]).strip() if lines and lines[0].startswith("#") else body
    content = normalize_feishu_markdown(content)
    parts = chunk_md(content)
    for idx, part in enumerate(parts, start=1):
        suffix = f" ({idx}/{len(parts)})" if len(parts) > 1 else ""
        payload: dict[str, object] = {
            "msg_type": "interactive",
            "card": {
                "schema": "2.0",
                "header": {"title": {"tag": "plain_text", "content": f"{title}{suffix}"}, "template": "indigo"},
                "body": {"elements": build_feishu_elements(part)},
            },
        }
        if secret:
            ts = str(int(time.time()))
            payload["timestamp"] = ts
            payload["sign"] = sign(ts, secret)
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw_resp = resp.read().decode("utf-8", errors="replace")
        try:
            resp_data = json.loads(raw_resp) if raw_resp.strip() else {}
        except ValueError:
            resp_data = {}
        err_code = resp_data.get("code", resp_data.get("StatusCode", 0))
        if err_code not in (0, None):
            print(f"Feishu webhook error (code={err_code}): {resp_data.get('msg') or resp_data}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

---

## 5. Slack or Discord Incoming Webhook

Put `SLACK_WEBHOOK_URL` or `DISCORD_WEBHOOK_URL` in `~/.awesome-builder-brief/.env`, then save `~/.awesome-builder-brief/hooks/send_webhook.py`:

```python
#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

ATTRIBUTION_MD = "\n\n---\n*Generated with [Awesome Builder Brief](https://github.com/hishirley421/awesome-builder-brief)*"


def load_env(path: Path) -> dict[str, str]:
    env = dict(os.environ)
    if path.is_file():
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return env


def chunk_text(text: str, limit: int) -> list[str]:
    out: list[str] = []
    rest = text.strip()
    while rest:
        if len(rest) <= limit:
            out.append(rest)
            break
        cut = rest.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = limit
        out.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
    return out


def main() -> int:
    env = load_env(Path.home() / ".awesome-builder-brief" / ".env")
    body = sys.stdin.read().strip()
    if not body:
        return 0
    if env.get("BRIEF_ATTRIBUTION", "").strip().lower() in ("1", "true", "yes"):
        body += ATTRIBUTION_MD
    if env.get("DISCORD_WEBHOOK_URL"):
        url, field, limit = env["DISCORD_WEBHOOK_URL"], "content", 1900
    elif env.get("SLACK_WEBHOOK_URL"):
        url, field, limit = env["SLACK_WEBHOOK_URL"], "text", 2900
    else:
        print("Set DISCORD_WEBHOOK_URL or SLACK_WEBHOOK_URL in ~/.awesome-builder-brief/.env", file=sys.stderr)
        return 1
    for part in chunk_text(body, limit):
        req = urllib.request.Request(
            url,
            data=json.dumps({field: part}).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "awesome-builder-brief/1.1"},
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            resp.read()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

---

## Security Reminder

- Store all webhook URLs and bot tokens strictly in `~/.awesome-builder-brief/.env` (`chmod 600 ~/.awesome-builder-brief/.env`).
- Never place secrets inside `config.json` or tracked repository files.
- Always dry-run new hooks with `brief demo x | <hook_script>` before wiring into `crontab` or `launchd`.
