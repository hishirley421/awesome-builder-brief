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
                cells = [
                    c.replace(r"\|", "|").replace("\u00a0", " ").replace("\u2011", "-").strip()
                    for c in re.split(r"(?<!\\)\|", row_s.strip("|"))
                ]
                cells = [c for c in cells if c]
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
