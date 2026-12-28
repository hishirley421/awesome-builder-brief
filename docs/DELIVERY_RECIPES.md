# Turnkey Delivery Recipes (`delivery.command` & Local Vault)

> [← Back to README](../README.md) · [简体中文主页](../README.zh-CN.md) · [Technical Reference](./REFERENCE.md)

Awesome Builder Brief keeps its Python core free of messaging SDK bloat by outputting **pure standard Markdown**. When you want automated push delivery from `brief morning` or `brief deep` (or manual piping from `brief morning --demo`), attach any standalone script in [`examples/hooks/`](../examples/hooks/send_telegram.py) to `delivery.command` in `~/.awesome-builder-brief/config.json`.

> **Push vs. Interactive Step-2 Deep-Dive**: One-way hooks (Telegram, Feishu, Email, Slack, Discord) deliver full daily/weekly digests with clickable links straight to X threads, YouTube videos, blogs, GitHub repos, and HN discussions. To trigger interactive **Step-2 Deep-Dive** (`#N` or pasting a new URL), reply inside your coding agent (Claude Code / Codex / Cursor / Antigravity) — or reply directly in chat when running inside a persistent agent such as OpenClaw.

---

## How `delivery.command` Works

When `delivery.mode` is `"custom_command"` (or `"local_file"` with a command set), headless runs of `brief morning` and `brief deep` execute `delivery.command` with `shell=False` and pass:

- **`stdin`**: the final pure standard Markdown digest (UTF-8)
- **`BRIEF_KIND`**: one of `morning`, `x`, `podcast-week`, `yt`, `blog`, `blog-deep`, `gh-hn`
- **`BRIEF_TARGET_ID`**: optional target identifier (YouTube video ID or sanitized blog slug/hash)
- **`BRIEF_FILE`**: path to the archived Markdown file (when local archiving is enabled)

For `morning`, `x`, `blog`, and `gh-hn`, deduplication state (`--record`) commits **only after `delivery.command` exits with status `0`**.

Create a private hooks directory and copy the bundled hook scripts (all **Python 3.9+ standard library only**, `0` extra packages, reading secrets strictly from `~/.awesome-builder-brief/.env`):

```bash
mkdir -p ~/.awesome-builder-brief/hooks
cp examples/hooks/send_*.py ~/.awesome-builder-brief/hooks/
chmod 0755 ~/.awesome-builder-brief/hooks/send_*.py
```

### Optional Attribution Footer (Default: Off)

Every push hook supports an opt-in attribution line via `~/.awesome-builder-brief/.env`:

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

## 2. Telegram Bot ([`send_telegram.py`](../examples/hooks/send_telegram.py))

Converts pure standard Markdown into clean **Telegram HTML** with nested-code link protection, `━━━━━━━━━━` section dividers, non-breaking `@\u2060handle` text (so only real links appear in blue), atomic `### N.` chunking, and numbered table rows.

1. Open Telegram, message `@BotFather` with `/newbot`, and save the token to `~/.awesome-builder-brief/.env`:
   ```dotenv
   TELEGRAM_BOT_TOKEN=<your_bot_token>
   ```
2. Send any message (e.g., `hi`) to your new bot, then fetch your numeric `chat_id` (read token from `.env` so it stays out of shell history):
   ```bash
   python3 -c 'import json, os, urllib.request; env=dict(l.split("=",1) for l in open(os.path.expanduser("~/.awesome-builder-brief/.env")) if "=" in l and not l.startswith("#")); tok=env["TELEGRAM_BOT_TOKEN"].strip(); data=json.loads(urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/getUpdates").read()); print(data["result"][-1]["message"]["chat"]["id"])'
   ```
3. Add `TELEGRAM_CHAT_ID=<your_numeric_chat_id>` to `~/.awesome-builder-brief/.env`.
4. Copy the hook, dry-run, and enable it:
   ```bash
   cp examples/hooks/send_telegram.py ~/.awesome-builder-brief/hooks/
   "$SKILL_DIR/.venv/bin/brief" morning --demo | ~/.awesome-builder-brief/hooks/send_telegram.py
   "$SKILL_DIR/.venv/bin/brief" config set delivery.mode custom_command
   "$SKILL_DIR/.venv/bin/brief" config set delivery.command '["python3", "/ABS/HOME/.awesome-builder-brief/hooks/send_telegram.py"]'
   ```

---

## 3. Email via Resend ([`send_email.py`](../examples/hooks/send_email.py))

Free tier includes 100 emails/day at [resend.com](https://resend.com).

1. Add your Resend API key and addresses to `~/.awesome-builder-brief/.env`:
   ```dotenv
   RESEND_API_KEY=<your_resend_api_key>
   BRIEF_EMAIL_TO=you@example.com
   BRIEF_EMAIL_FROM="Awesome Builder Brief <onboarding@resend.dev>"
   ```
2. Copy the hook, dry-run, and enable it:
   ```bash
   cp examples/hooks/send_email.py ~/.awesome-builder-brief/hooks/
   "$SKILL_DIR/.venv/bin/brief" morning --demo | ~/.awesome-builder-brief/hooks/send_email.py
   "$SKILL_DIR/.venv/bin/brief" config set delivery.mode custom_command
   "$SKILL_DIR/.venv/bin/brief" config set delivery.command '["python3", "/ABS/HOME/.awesome-builder-brief/hooks/send_email.py"]'
   ```

---

## 4. Feishu / Lark Custom Bot ([`send_feishu.py`](../examples/hooks/send_feishu.py))

Converts GFM pipe tables into crisp numbered rows, inserts native Card 2.0 `{"tag": "hr"}` dividers between `##` sections, and fails loudly on non-zero Feishu business error codes so dedup state is never burned on a rejected push.

1. In your Feishu / Lark group (**Settings → Bots → Add Bot → Custom Bot**), copy the webhook URL (and optional secret) to `~/.awesome-builder-brief/.env`:
   ```dotenv
   FEISHU_WEBHOOK_URL=https://open.feishu.cn/open-apis/bot/v2/hook/<your_hook_id>
   # Optional if Signature Verification is enabled:
   FEISHU_WEBHOOK_SECRET=<your_secret>
   ```
2. Copy the hook, dry-run, and enable it:
   ```bash
   cp examples/hooks/send_feishu.py ~/.awesome-builder-brief/hooks/
   "$SKILL_DIR/.venv/bin/brief" morning --demo | ~/.awesome-builder-brief/hooks/send_feishu.py
   "$SKILL_DIR/.venv/bin/brief" config set delivery.mode custom_command
   "$SKILL_DIR/.venv/bin/brief" config set delivery.command '["python3", "/ABS/HOME/.awesome-builder-brief/hooks/send_feishu.py"]'
   ```

---

## 5. Slack or Discord Webhook ([`send_webhook.py`](../examples/hooks/send_webhook.py))

1. Add either webhook URL to `~/.awesome-builder-brief/.env`:
   ```dotenv
   DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/<id>/<token>
   # OR:
   SLACK_WEBHOOK_URL=https://hooks.slack.com/services/<T>/<B>/<X>
   ```
2. Copy the hook, dry-run, and enable it:
   ```bash
   cp examples/hooks/send_webhook.py ~/.awesome-builder-brief/hooks/
   "$SKILL_DIR/.venv/bin/brief" morning --demo | ~/.awesome-builder-brief/hooks/send_webhook.py
   "$SKILL_DIR/.venv/bin/brief" config set delivery.mode custom_command
   "$SKILL_DIR/.venv/bin/brief" config set delivery.command '["python3", "/ABS/HOME/.awesome-builder-brief/hooks/send_webhook.py"]'
   ```

*(Replace `/ABS/HOME` in `delivery.command` with your expanded home directory, because `shell=False` does not expand `~`.)*

---

## Security Reminder

- Store all webhook URLs and bot tokens strictly in `~/.awesome-builder-brief/.env` (`chmod 600 ~/.awesome-builder-brief/.env`).
- Never place secrets inside `config.json` or tracked repository files.
- Always dry-run new hooks with `brief morning --demo | <hook_script>` (or `brief morning x --demo | <hook_script>`) before wiring into `crontab` or `launchd`.
