# Turnkey Delivery Recipes (`delivery.command` & Local Vault)

> [← Back to README](../README.md) · [简体中文主页](../README.zh-CN.md) · [Technical Reference](./REFERENCE.md)

Awesome Builder Brief keeps its Python core free of messaging SDK bloat by outputting **pure standard Markdown**. When you want automated push delivery from `brief auto` (or manual piping from `brief demo` / agent runs), attach any lightweight script to `delivery.command` in `~/.awesome-builder-brief/config.json`.

> **Push vs. Interactive Step-2 Deep-Dive**: One-way webhooks (Telegram Bot push, Feishu Custom Bot, Email, Slack, Discord) deliver full daily/weekly digests with clickable links straight to original X threads, YouTube videos, blogs, GitHub repos, and HN discussions. To trigger interactive **Step-2 Deep-Nav / Deep-Dive** (`#N` or pasting a new URL), reply inside your coding agent (Claude Code / Codex / Cursor / Antigravity) — or reply directly in chat when running inside a two-way persistent agent such as OpenClaw.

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

This hook converts pure standard Markdown into clean **Telegram HTML** (bold headings, clickable links, inline code chips, blockquotes for community replies) so underscores in `@handles` or repo names never break parsing, and splits long digests cleanly across natural section/paragraph boundaries.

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


def load_env(path: Path) -> dict[str, str]:
    env = dict(os.environ)
    if path.is_file():
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return env


def _inline_to_html(text: str) -> str:
    tokens: list[str] = []

    def _stash(rendered: str) -> str:
        idx = len(tokens)
        tokens.append(rendered)
        return f"\x00T{idx}\x00"

    # Extract code spans and Markdown links before HTML-escaping prose
    text = re.sub(
        r"`([^`]+)`",
        lambda m: _stash(f"<code>{html.escape(m.group(1))}</code>"),
        text,
    )
    text = re.sub(
        r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
        lambda m: _stash(f'<a href="{html.escape(m.group(2), quote=True)}">{html.escape(m.group(1))}</a>'),
        text,
    )
    escaped = html.escape(text)
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", escaped)
    escaped = re.sub(r"(?<!\*)\*([^*]+?)\*(?!\*)", r"<i>\1</i>", escaped)
    for idx, rendered in enumerate(tokens):
        escaped = escaped.replace(f"\x00T{idx}\x00", rendered)
    return escaped


def md_to_telegram_html(md_text: str) -> str:
    out: list[str] = []
    quote_buf: list[str] = []

    def _flush_quote() -> None:
        if quote_buf:
            out.append("<blockquote>" + "\n".join(quote_buf) + "</blockquote>")
            quote_buf.clear()

    for raw_line in md_text.splitlines():
        line = raw_line.rstrip()
        stripped = line.strip()
        if stripped.startswith(">"):
            quote_buf.append(_inline_to_html(stripped[1:].lstrip()))
            continue
        _flush_quote()
        if not stripped:
            out.append("")
        elif stripped in ("---", "***", "___"):
            out.append("────────────")
        elif re.match(r"^#{1,3}\s+", stripped):
            heading = re.sub(r"^#{1,3}\s+", "", stripped)
            out.append(f"<b>{_inline_to_html(heading)}</b>")
        elif re.match(r"^[-*]\s+", stripped):
            out.append("• " + _inline_to_html(re.sub(r"^[-*]\s+", "", stripped)))
        elif stripped.startswith("|") and stripped.endswith("|"):
            cells = [c.strip() for c in stripped.strip("|").split("|")]
            if all(re.fullmatch(r":?-+:?", c) for c in cells if c):
                continue
            out.append(" · ".join(_inline_to_html(c) for c in cells if c))
        else:
            out.append(_inline_to_html(line))
    _flush_quote()
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def chunk_html_blocks(html_text: str, limit: int = MAX_LEN) -> list[str]:
    blocks = html_text.split("\n\n")
    chunks: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for blk in blocks:
        add_len = len(blk) + (2 if cur else 0)
        if cur and cur_len + add_len > limit:
            chunks.append("\n\n".join(cur))
            cur, cur_len = [blk], len(blk)
        elif len(blk) > limit:
            if cur:
                chunks.append("\n\n".join(cur))
                cur, cur_len = [], 0
            for part in blk.splitlines():
                if cur and cur_len + len(part) + 1 > limit:
                    chunks.append("\n".join(cur))
                    cur, cur_len = [part], len(part)
                else:
                    cur.append(part)
                    cur_len += len(part) + (1 if len(cur) > 1 else 0)
        else:
            cur.append(blk)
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
        resp.read()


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
    rendered = md_to_telegram_html(body)
    chunks = chunk_html_blocks(rendered)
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

```python
#!/usr/bin/env python3
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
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
    parts = chunk_md(content)
    for idx, part in enumerate(parts, start=1):
        suffix = f" ({idx}/{len(parts)})" if len(parts) > 1 else ""
        payload: dict[str, object] = {
            "msg_type": "interactive",
            "card": {
                "schema": "2.0",
                "header": {"title": {"tag": "plain_text", "content": f"{title}{suffix}"}, "template": "indigo"},
                "body": {"elements": [{"tag": "markdown", "content": part}]},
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
            resp.read()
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
