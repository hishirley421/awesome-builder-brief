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
