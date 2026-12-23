"""Starter X List member fetcher and marker-bounded README roster synchronization."""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path
from typing import Any

import requests

from builder_brief.config import DEFAULT_X_LIST_ID, load_starter_sources
from builder_brief.io_utils import atomic_json_write, atomic_write_text, get_thread_session
from builder_brief.x_fetcher import TWITTERAPI_IO_BASE
from builder_brief.x_providers import (
    fetch_socialdata_list_members,
    fetch_x_v2_list_members,
    format_http_error,
    redact_secret_values,
    resolve_x_credentials,
)

X_ROSTER_START = "<!-- ROSTER:X:START -->"
X_ROSTER_END = "<!-- ROSTER:X:END -->"
YT_ROSTER_START = "<!-- ROSTER:YT:START -->"
YT_ROSTER_END = "<!-- ROSTER:YT:END -->"
BLOG_ROSTER_START = "<!-- ROSTER:BLOG:START -->"
BLOG_ROSTER_END = "<!-- ROSTER:BLOG:END -->"

_LIST_ID_RE = re.compile(r"/lists/(\d+)")
_RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})

_MIXED_RULES: dict[str, str] = {
    "a16z": "Drop `<15 min`; strict AI-only filter (drop crypto/macro/general VC)",
    "lexfridman": "Drop `<15 min`; strict AI/builder filter (drop politics/MMA/history)",
    "ryanlpeterman": "Drop `<15 min`; AI/engineering architecture filter (drop pure career/comp/interview-prep)",
    "lennyspodcast": "Drop `<15 min`; AI/builder topic or guest filter required",
    "sequoiacapital": "Drop `<15 min`; AI/training-data/builder filter required",
}


def _parse_list_id(raw_list_id: str | int) -> str:
    val = str(raw_list_id or "").strip()
    if val.isdigit():
        return val
    match = _LIST_ID_RE.search(val)
    if match:
        return match.group(1)
    raise ValueError(f"Invalid X list ID: {raw_list_id!r}")


def _escape_md_label(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().replace("[", "\\[").replace("]", "\\]").replace("|", "\\|")


def _extract_member_items(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [m for m in payload if isinstance(m, dict)]
    if isinstance(payload, dict):
        for key in ("members", "users", "data"):
            val = payload.get(key)
            if isinstance(val, list):
                return [m for m in val if isinstance(m, dict)]
    return []


def fetch_x_list_members(
    list_id: str,
    api_key: str,
    *,
    max_pages: int = 50,
    provider: str | None = None,
) -> list[dict[str, Any]]:
    """Fetch and deduplicate all members of a public X List across supported X backends."""
    eff_provider, clean_key = resolve_x_credentials(api_key=api_key, provider=provider)
    if not clean_key:
        raise ValueError(
            "X API key is required to fetch X List members "
            "(set SOCIALDATA_API_KEY, X_BEARER_TOKEN, or TWITTERAPI_IO_KEY)"
        )
    parsed_list_id = _parse_list_id(list_id)

    if eff_provider == "socialdata":
        raw_sd = fetch_socialdata_list_members(
            parsed_list_id,
            clean_key,
            max_pages=max_pages,
            session_getter=lambda: get_thread_session(),
        )
        return [
            {
                "id": str(m.get("id") or ""),
                "handle": str(m.get("handle") or ""),
                "name": str(m.get("name") or ""),
                "description": str(m.get("description") if m.get("description") is not None else m.get("bio") or ""),
                "followers": int(m.get("followers") or 0),
            }
            for m in raw_sd
        ]

    if eff_provider == "x_api_v2":
        raw_v2 = fetch_x_v2_list_members(
            parsed_list_id,
            clean_key,
            max_pages=max_pages,
            session_getter=lambda: get_thread_session(),
        )
        return [
            {
                "id": str(m.get("id") or ""),
                "handle": str(m.get("handle") or ""),
                "name": str(m.get("name") or ""),
                "description": str(m.get("description") if m.get("description") is not None else m.get("bio") or ""),
                "followers": int(m.get("followers") or 0),
            }
            for m in raw_v2
        ]

    url = f"{TWITTERAPI_IO_BASE}/twitter/list/members"
    headers = {"X-API-Key": clean_key}
    members: list[dict[str, Any]] = []
    seen_handles: set[str] = set()
    seen_cursors: set[str] = set()
    cursor = ""

    for _ in range(max(1, int(max_pages))):
        params: dict[str, str] = {"list_id": parsed_list_id}
        if cursor:
            params["cursor"] = cursor

        resp = None
        last_exc: Exception | None = None
        for attempt in range(1, 5):
            try:
                resp = get_thread_session().get(url, params=params, headers=headers, timeout=25)
                if resp.status_code in _RETRY_STATUSES and attempt < 4:
                    delay = 2 * (2 ** (attempt - 1))
                    print(
                        f"[WARN] twitterapi.io list/members HTTP {resp.status_code} "
                        f"(attempt {attempt}/4); retrying in {delay}s",
                        file=sys.stderr,
                    )
                    time.sleep(delay)
                    continue
                break
            except requests.RequestException as exc:
                last_exc = exc
                if attempt < 4:
                    time.sleep(2 * (2 ** (attempt - 1)))
                    continue
                raise RuntimeError(
                    f"twitterapi.io list/members network error: {redact_secret_values(str(exc), clean_key)}"
                ) from exc
        if resp is None:
            if last_exc is not None:
                raise RuntimeError(
                    f"twitterapi.io list/members network error: {redact_secret_values(str(last_exc), clean_key)}"
                ) from last_exc
            raise RuntimeError("twitterapi.io list/members request failed")

        if resp.status_code >= 400:
            raise RuntimeError(format_http_error("twitterapi_io", resp.status_code, resp.text, clean_key))

        try:
            data = resp.json()
        except ValueError as exc:
            raise RuntimeError(
                f"twitterapi.io list/members returned invalid JSON: {redact_secret_values(str(exc), clean_key)}"
            ) from exc
        if isinstance(data, dict) and str(data.get("status", "")).lower() == "error":
            err_detail = data.get("msg") or data.get("message") or data
            raise RuntimeError(f"twitterapi.io error: {redact_secret_values(str(err_detail), clean_key)}")

        raw_members = _extract_member_items(data)
        if not raw_members:
            break

        for item in raw_members:
            handle = str(
                item.get("userName")
                or item.get("username")
                or item.get("screen_name")
                or item.get("handle")
                or ""
            ).lstrip("@").strip()
            if not handle:
                continue
            h_low = handle.lower()
            if h_low in seen_handles:
                continue
            seen_handles.add(h_low)

            name = str(item.get("name") or item.get("display_name") or handle).strip() or handle
            members.append(
                {
                    "id": str(item.get("id") or item.get("rest_id") or "").strip(),
                    "handle": handle,
                    "name": name,
                    "description": str(item.get("description") or item.get("bio") or "").strip(),
                    "followers": int(item.get("followers") or item.get("followersCount") or item.get("followers_count") or 0),
                }
            )

        if not isinstance(data, dict):
            break
        next_cursor = str(data.get("next_cursor") or data.get("nextCursor") or "").strip()
        has_next = bool(data.get("has_next_page", data.get("hasNextPage", bool(next_cursor))))
        if not has_next or not next_cursor or next_cursor in seen_cursors:
            break
        seen_cursors.add(next_cursor)
        cursor = next_cursor

    return members


def save_x_starter_roster(repo_root: Path, members: list[dict[str, Any]], list_id: str) -> Path:
    """Persist fetched starter X List members into config/x-starter-roster.json."""
    parsed_id = _parse_list_id(list_id)
    target = Path(repo_root) / "config" / "x-starter-roster.json"
    atomic_json_write(target, {"list_id": parsed_id, "members": list(members)}, indent=2)
    return target


def render_x_roster_markdown(members: list[dict[str, Any]], list_id: str) -> str:
    """Render clickable Markdown roster for the starter X List."""
    clean_id = _parse_list_id(list_id)
    list_url = f"https://x.com/i/lists/{clean_id}"

    unique: list[dict[str, str]] = []
    seen: set[str] = set()
    for m in members or []:
        if not isinstance(m, dict):
            continue
        handle = str(m.get("handle") or m.get("userName") or m.get("username") or "").lstrip("@").strip()
        if not handle or handle.lower() in seen:
            continue
        seen.add(handle.lower())
        name = str(m.get("name") or handle).strip() or handle
        unique.append({"handle": handle, "name": name})

    if not unique:
        return (
            f"Starter X List: [AI Builders Starter List ({clean_id})]({list_url}) "
            f"— run `brief sync-roster` with `SOCIALDATA_API_KEY`, `X_BEARER_TOKEN`, or `TWITTERAPI_IO_KEY` to expand full member links."
        )

    links = [f"[{_escape_md_label(m['name'])}](https://x.com/{m['handle']})" for m in unique]
    lines = [
        f"Starter X List: [{list_url}]({list_url}) ({len(unique)} builders)",
        "",
        " · ".join(links),
    ]
    return "\n".join(lines)


def _describe_channel_filter_rule(ch: dict[str, Any]) -> str:
    explicit = str(ch.get("filter_rule") or "").strip()
    if explicit:
        return explicit
    cat = str(ch.get("category") or "podcast").strip().lower()
    handle_low = str(ch.get("handle") or "").lstrip("@").strip().lower()
    if cat == "talk":
        return "Exempt from 15-min floor (drop `<3 min` Shorts)"
    if cat == "vendor_filtered":
        return "Drop `<10 min` & promos/tutorials; keep Interrupt & architecture interviews"
    if cat == "mixed":
        return _MIXED_RULES.get(handle_low, "Drop `<15 min`; AI/builder topic or guest filter required")
    if ch.get("light_ai_filter"):
        return "Drop `<15 min` clips/Shorts; light AI/builder relevance filter"
    return "Drop `<15 min` clips/Shorts"


def render_youtube_roster_markdown(channels: list[dict[str, Any]]) -> str:
    """Render clickable Markdown table for the starter YouTube channels."""
    lines = [
        "| # | Channel | Handle | Category | Filter Rule |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ]
    for idx, ch in enumerate(channels or [], 1):
        if not isinstance(ch, dict):
            continue
        handle = str(ch.get("handle") or "").lstrip("@").strip()
        if not handle:
            continue
        name = _escape_md_label(str(ch.get("name") or handle).strip() or handle)
        cat = str(ch.get("category") or "podcast").strip()
        rule = _escape_md_label(_describe_channel_filter_rule(ch))
        url = f"https://www.youtube.com/@{handle}"
        lines.append(f"| {idx} | [{name}]({url}) | `@{handle}` | `{cat}` | {rule} |")
    return "\n".join(lines)


def _describe_blog_filter_rule(blog: dict[str, Any]) -> str:
    explicit = str(blog.get("filter_rule") or "").strip()
    if explicit:
        return explicit
    return "Full RSS/Atom text or SSRF-safe HTML fetch; cap `3`/blog"


def render_blog_roster_markdown(blogs: list[dict[str, Any]]) -> str:
    """Render clickable Markdown table for the starter RSS/Atom blogs."""
    lines = [
        "| # | Blog | Category | Feed | Filter Rule |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ]
    for idx, blog in enumerate(blogs or [], 1):
        if not isinstance(blog, dict):
            continue
        feed_url = str(blog.get("feed_url") or "").strip()
        if not feed_url:
            continue
        bid = str(blog.get("id") or f"blog_{idx}").strip()
        name = _escape_md_label(str(blog.get("name") or bid).strip() or bid)
        site_url = str(blog.get("site_url") or feed_url).strip()
        cat = str(blog.get("category") or "builder").strip()
        rule = _escape_md_label(_describe_blog_filter_rule(blog))
        lines.append(f"| {idx} | [{name}]({site_url}) | `{cat}` | [RSS/Atom]({feed_url}) | {rule} |")
    return "\n".join(lines)


def _replace_marker_block(text: str, start_marker: str, end_marker: str, body: str) -> tuple[str, bool]:
    pattern = re.compile(rf"({re.escape(start_marker)})(.*?)({re.escape(end_marker)})", re.DOTALL)
    matched = False

    def _repl(match: re.Match[str]) -> str:
        nonlocal matched
        matched = True
        return f"{match.group(1)}\n{body.strip()}\n{match.group(3)}"

    updated = pattern.sub(_repl, text, count=1)
    return updated, matched


def _load_x_members_for_sync(root: Path, x_members: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    if x_members is not None:
        return list(x_members)
    roster_file = root / "config" / "x-starter-roster.json"
    if roster_file.is_file():
        try:
            loaded = json.loads(roster_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if isinstance(loaded, dict) and isinstance(loaded.get("members"), list):
            return [m for m in loaded["members"] if isinstance(m, dict)]
        if isinstance(loaded, list):
            return [m for m in loaded if isinstance(m, dict)]
    return []


def sync_readme_rosters(
    repo_root: Path,
    *,
    x_members: list[dict[str, Any]] | None = None,
    list_id: str | None = None,
) -> list[Path]:
    """Replace only X and YouTube roster marker blocks inside README.md and README.zh-CN.md."""
    root = Path(repo_root)
    starter_candidate = root / "config" / "starter-sources.json"
    starter = load_starter_sources(repo_root=root) if starter_candidate.is_file() else load_starter_sources()

    eff_list_id = (
        _parse_list_id(list_id)
        if list_id is not None and str(list_id).strip()
        else _parse_list_id((starter.get("x") or {}).get("list_id") or DEFAULT_X_LIST_ID)
    )
    yt_channels = list(starter.get("youtube_channels") or [])
    starter_blogs = list(starter.get("blogs") or [])
    resolved_members = _load_x_members_for_sync(root, x_members)

    x_block = render_x_roster_markdown(resolved_members, eff_list_id)
    yt_block = render_youtube_roster_markdown(yt_channels)
    blog_block = render_blog_roster_markdown(starter_blogs)

    updated_paths: list[Path] = []
    for fname in ("README.md", "README.zh-CN.md"):
        target = root / fname
        if not target.is_file():
            continue
        original = target.read_text(encoding="utf-8")
        new_text, x_matched = _replace_marker_block(original, X_ROSTER_START, X_ROSTER_END, x_block)
        new_text, yt_matched = _replace_marker_block(new_text, YT_ROSTER_START, YT_ROSTER_END, yt_block)
        new_text, blog_matched = _replace_marker_block(new_text, BLOG_ROSTER_START, BLOG_ROSTER_END, blog_block)
        if (x_matched or yt_matched or blog_matched) and new_text != original:
            atomic_write_text(target, new_text)
            updated_paths.append(target)

    return updated_paths
