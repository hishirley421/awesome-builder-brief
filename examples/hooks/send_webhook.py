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
            headers={"Content-Type": "application/json", "User-Agent": "awesome-builder-brief/1.2"},
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            resp.read()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
