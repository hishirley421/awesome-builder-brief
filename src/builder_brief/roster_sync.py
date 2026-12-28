"""Starter X List member fetcher and marker-bounded README roster synchronization."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from builder_brief.config import DEFAULT_X_LIST_ID, load_starter_sources
from builder_brief.io_utils import atomic_json_write, atomic_write_text, get_thread_session
from builder_brief.x_providers import (
    fetch_socialdata_list_members,
    fetch_x_v2_list_members,
    resolve_x_credentials,
)

X_ROSTER_START = "<!-- ROSTER:X:START -->"
X_ROSTER_END = "<!-- ROSTER:X:END -->"
YT_ROSTER_START = "<!-- ROSTER:YT:START -->"
YT_ROSTER_END = "<!-- ROSTER:YT:END -->"
BLOG_ROSTER_START = "<!-- ROSTER:BLOG:START -->"
BLOG_ROSTER_END = "<!-- ROSTER:BLOG:END -->"

_LIST_ID_RE = re.compile(r"/lists/(\d+)")
_TEMP_STATUS_PAREN_RE = re.compile(
    r"\s*\((?:"
    r"will\s+be\s+back\b[^)]*|"
    r"back\s+(?:on|in|soon)\b[^)]*|"
    r"ooo\b[^)]*|"
    r"out\s+of\s+office\b[^)]*|"
    r"on\s+(?:vacation|holiday|leave|break|pto|sabbatical)\b[^)]*|"
    r"away\s+until\b[^)]*|"
    r"taking\s+a\s+break\b[^)]*"
    r")\)",
    re.IGNORECASE,
)


def _clean_member_display_name(name: str) -> str:
    """Strip temporary OOO/vacation status parentheticals while keeping real subtitles."""
    text = str(name or "").strip()
    cleaned = _TEMP_STATUS_PAREN_RE.sub("", text).strip()
    return re.sub(r"\s+", " ", cleaned)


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
            "(set SOCIALDATA_API_KEY or X_BEARER_TOKEN)"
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

    raise ValueError(f"Unsupported X provider: {eff_provider!r}")


def save_x_starter_roster(repo_root: Path, members: list[dict[str, Any]], list_id: str) -> Path:
    """Persist fetched starter X List members into config/x-starter-roster.json."""
    parsed_id = _parse_list_id(list_id)
    cleaned_members: list[dict[str, Any]] = []
    for m in members:
        if not isinstance(m, dict):
            continue
        item = dict(m)
        raw_name = str(item.get("name") or "")
        if raw_name:
            cleaned_name = _clean_member_display_name(raw_name)
            item["name"] = cleaned_name or str(item.get("handle") or "").lstrip("@").strip()
        cleaned_members.append(item)
    target = Path(repo_root) / "config" / "x-starter-roster.json"
    atomic_json_write(target, {"list_id": parsed_id, "members": cleaned_members}, indent=2)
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
        name = _clean_member_display_name(str(m.get("name") or handle)) or handle
        unique.append({"handle": handle, "name": name})

    if not unique:
        return (
            f"Starter X List: [AI Builders Starter List ({clean_id})]({list_url}) "
            f"— run `python -m builder_brief.maintainer sync-roster` with `SOCIALDATA_API_KEY` or `X_BEARER_TOKEN` to expand full member links."
        )

    links = [f"[{_escape_md_label(m['name'])}](https://x.com/{m['handle']})" for m in unique]
    lines = [
        f"Starter X List: [{list_url}]({list_url}) ({len(unique)} builders)",
        "",
        " · ".join(links),
    ]
    return "\n".join(lines)


def render_youtube_roster_markdown(channels: list[dict[str, Any]]) -> str:
    """Render flat dot-separated clickable links for starter YouTube channels."""
    links: list[str] = []
    seen: set[str] = set()
    for ch in channels or []:
        if not isinstance(ch, dict):
            continue
        handle = str(ch.get("handle") or "").lstrip("@").strip()
        if not handle or handle.lower() in seen:
            continue
        seen.add(handle.lower())
        name = _escape_md_label(str(ch.get("name") or handle).strip() or handle)
        links.append(f"[{name}](https://www.youtube.com/@{handle})")
    return " · ".join(links)


def render_blog_roster_markdown(blogs: list[dict[str, Any]]) -> str:
    """Render flat dot-separated clickable links for starter RSS/Atom blogs."""
    links: list[str] = []
    seen: set[str] = set()
    for idx, blog in enumerate(blogs or [], 1):
        if not isinstance(blog, dict):
            continue
        feed_url = str(blog.get("feed_url") or "").strip()
        if not feed_url:
            continue
        bid = str(blog.get("id") or f"blog_{idx}").strip()
        key = bid.lower()
        if key in seen:
            continue
        seen.add(key)
        name = _escape_md_label(str(blog.get("name") or bid).strip() or bid)
        site_url = str(blog.get("site_url") or feed_url).strip()
        links.append(f"[{name}]({site_url})")
    return " · ".join(links)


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
    """Replace only X, YouTube, and Blog roster marker blocks inside README.md and README.zh-CN.md."""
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
