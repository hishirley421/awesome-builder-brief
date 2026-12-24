# Turnkey Delivery Recipes (`delivery.command` & Local Vault)

> [← Back to README](../README.md) · [简体中文主页](../README.zh-CN.md) · [Technical Reference](./REFERENCE.md)

Awesome Builder Brief keeps its Python core free of messaging SDK bloat by outputting **pure standard Markdown**. When you want automated push delivery from `brief auto` (or manual piping from `brief demo` / agent runs), attach any lightweight script to `delivery.command` in `~/.awesome-builder-brief/config.json`.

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
6. Save `TELEGRAM_CHAT_ID=<your_chat_id>` in `~/.awesome-builder-brief/.env`.

### Step B — Save `~/.awesome-builder-brief/hooks/send_telegram.py`

```python
#!/usr/bin/env python3
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

MAX_LEN = 3900


def load_env(path: Path) -> dict[str, str]:
    env = dict(os.environ)
    if path.is_file():
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return env


def chunk_text(text: str, limit: int = MAX_LEN) -> list[str]:
    chunks: list[str] = []
    rest = text.strip()
    while rest:
        if len(rest) <= limit:
            chunks.append(rest)
            break
        cut = rest.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = limit
        chunks.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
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
    for chunk in chunk_text(body):
        try:
            post_chunk(token, chat_id, chunk, "Markdown")
        except urllib.error.HTTPError as exc:
            if exc.code == 400:
                post_chunk(token, chat_id, chunk, None)
            else:
                raise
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
