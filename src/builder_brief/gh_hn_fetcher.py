"""GitHub Trending & Hacker News fetcher, 30-day seen state, and context formatter."""

from __future__ import annotations

import copy
import html
import json
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

from builder_brief.io_utils import (
    DEFAULT_BROWSER_UA,
    DEFAULT_LOCAL_RETENTION_DAYS,
    atomic_json_update,
    atomic_write_text,
    fetch_public_article_text,
    get_thread_session,
    parallel_map,
    prune_local_digests,
    redact_secrets,
    resolve_tz,
    tz_now,
    url_key,
)

GH_HN_SEEN_KEEP_DAYS = 30
DEFAULT_GH_FRESH_MIN = 5
DEFAULT_GH_FRESH_MAX = 8
DEFAULT_HN_LIMIT = 8
DEFAULT_HN_WINDOW_HOURS = 36

_RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
_NON_REPO_PREFIXES = frozenset(
    {"sponsors", "topics", "collections", "orgs", "marketplace", "apps", "features"}
)
_README_CANDIDATES = ("README.md", "readme.md", "README.rst")
_README_RAW_CAP_CHARS = 200_000

_ARTICLE_RE = re.compile(
    r'<article\s+[^>]*class="(?:[^"]*\s)?Box-row(?:\s[^"]*)?"[^>]*>(.*?)</article>',
    re.DOTALL,
)
_H2_LINK_RE = re.compile(
    r'<h2\b[^>]*class="[^"]*\bh3\b[^"]*"[^>]*>.*?<a\s+[^>]*href="(/[^"]+)"',
    re.DOTALL,
)
_DESC_RE = re.compile(r'<p\s+class="col-9[^"]*"[^>]*>(.*?)</p>', re.DOTALL)
_LANG_RE = re.compile(r'itemprop="programmingLanguage"[^>]*>(.*?)</span>', re.DOTALL)
_STARGAZERS_RE = re.compile(r'href="/[^/]+/[^/]+/stargazers"[^>]*>(.*?)</a>', re.DOTALL)
_FORKS_RE = re.compile(r'href="/[^/]+/[^/]+/forks"[^>]*>(.*?)</a>', re.DOTALL)
_PERIOD_STARS_RE = re.compile(
    r'class="[^"]*d-inline-block\s+float-sm-right[^"]*"[^>]*>(.*?)</span>',
    re.DOTALL,
)
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_SCRIPT_STYLE_RE = re.compile(r"(?is)<(script|style)\b.*?</\1>")
_TAG_STRIP_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_DIVIDER_LINE_RE = re.compile(r"^[\-\=\|\:\s]+$")
_INLINE_BADGE_LINK_RE = re.compile(r"\[!\[[^\]]*\]\([^)]*\)\]\([^)]*\)")
_INLINE_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_INLINE_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")

_MD_LINK_RE = re.compile(r"(?<!!)\[([^\]]*)\]\((https?://[^)\s]+)(?:\s+[\"'][^\"']*[\"'])?\)")
_INLINE_CODE_RE = re.compile(r"`[^`]*`")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")


def _normalize_utc_now(now: datetime | None) -> datetime:
    if now is None:
        return tz_now("UTC").astimezone(timezone.utc)
    return now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc)


def _normalize_local_now(now: datetime | None, tz_name: str = "UTC") -> datetime:
    if now is None:
        return tz_now(tz_name)
    dt = now if now.tzinfo is not None else now.replace(tzinfo=timezone.utc)
    return dt.astimezone(resolve_tz(tz_name))


def _retry_sleep(seconds: float) -> None:
    time.sleep(max(0.0, float(seconds)))


def _clean_text(raw: str) -> str:
    if not raw:
        return ""
    txt = _TAG_STRIP_RE.sub(" ", raw)
    return _WS_RE.sub(" ", html.unescape(txt)).strip()


def _normalize_seen_map(seen_history: dict[str, str] | None) -> dict[str, str]:
    if not seen_history:
        return {}
    out: dict[str, str] = {}
    for k, v in seen_history.items():
        uk = url_key(str(k))
        val = str(v or "").strip()
        if uk and val:
            out[uk] = val
    return out


def _get_with_retry(url: str, *, timeout: float = 25.0, retries: int = 2) -> requests.Response:
    last_exc: Exception | None = None
    session = get_thread_session()
    headers = {"User-Agent": DEFAULT_BROWSER_UA}
    for attempt in range(retries + 1):
        try:
            resp = session.get(url, headers=headers, timeout=timeout)
            if resp.status_code in _RETRY_STATUSES and attempt < retries:
                resp_headers = getattr(resp, "headers", None) or {}
                retry_after = resp_headers.get("Retry-After") if hasattr(resp_headers, "get") else None
                delay = (
                    int(retry_after)
                    if isinstance(retry_after, str) and retry_after.isdigit()
                    else 2 * (attempt + 1)
                )
                close_fn = getattr(resp, "close", None)
                if callable(close_fn):
                    try:
                        close_fn()
                    except Exception:
                        pass
                _retry_sleep(min(delay, 10))
                continue
            resp.raise_for_status()
            return resp
        except Exception as exc:
            last_exc = exc
            if attempt < retries:
                _retry_sleep(2 * (attempt + 1))
                continue
            raise
    if last_exc is not None:
        raise last_exc
    raise RuntimeError(f"GET failed: {redact_secrets(url)}")


def resolve_since(
    since_override: str | None = None,
    *,
    tz_name: str = "UTC",
    now: datetime | None = None,
) -> str:
    """Resolve GitHub Trending cadence: 'daily' or 'weekly' (Sundays default to 'weekly')."""
    raw = (since_override or "").strip().lower()
    if raw in ("daily", "weekly"):
        return raw
    cur = _normalize_local_now(now, tz_name=tz_name)
    return "weekly" if cur.weekday() == 6 else "daily"


def clean_readme(md: str, max_chars: int = 1000) -> str:
    """Strip HTML tags, comments, scripts/styles, and badges from a README into concise plain text."""
    if not md:
        return ""
    body = md[:_README_RAW_CAP_CHARS]
    body = _HTML_COMMENT_RE.sub(" ", body)
    body = _SCRIPT_STYLE_RE.sub(" ", body)
    body = _TAG_STRIP_RE.sub(" ", body)
    body = html.unescape(body)

    lines: list[str] = []
    acc_len = 0
    budget = max_chars * 1.3 if max_chars > 0 else 1300
    for raw_line in body.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("[![") or line.startswith("!["):
            continue
        if _DIVIDER_LINE_RE.match(line):
            continue
        line = _INLINE_BADGE_LINK_RE.sub("", line)
        line = _INLINE_IMAGE_RE.sub("", line)
        line = _INLINE_LINK_RE.sub(r"\1", line)
        line = _WS_RE.sub(" ", line).strip()
        if len(line) >= 8:
            lines.append(line)
            acc_len += len(line)
        if acc_len >= budget:
            break

    joined = " / ".join(lines)
    return joined[:max_chars].strip() if max_chars > 0 else joined.strip()


def _fetch_repo_readme(repo: str, timeout: float = 8.0) -> str:
    """Fetch and clean README.md / readme.md / README.rst from raw.githubusercontent.com."""
    session = get_thread_session()
    headers = {"User-Agent": DEFAULT_BROWSER_UA}
    for filename in _README_CANDIDATES:
        url = f"https://raw.githubusercontent.com/{repo}/HEAD/{filename}"
        try:
            resp = session.get(url, headers=headers, timeout=timeout)
            if resp.status_code == 200 and resp.text:
                cleaned = clean_readme(resp.text)
                if cleaned:
                    return cleaned
        except Exception:
            continue
    return ""


def parse_trending_html(
    raw_html: str,
    seen_history: dict[str, str] | None = None,
    *,
    source_tag: str = "",
) -> list[dict[str, Any]]:
    """Parse GitHub Trending <article class='Box-row'> cards into normalized repository dicts."""
    seen_map = _normalize_seen_map(seen_history)
    articles = _ARTICLE_RE.findall(raw_html or "")
    parsed: list[dict[str, Any]] = []
    rank = 0

    for block in articles:
        m_link = _H2_LINK_RE.search(block)
        if not m_link:
            continue
        rel_path = m_link.group(1).split("?", 1)[0].split("#", 1)[0].strip().strip("/")
        parts = [p.strip() for p in rel_path.split("/") if p.strip()]
        if len(parts) != 2 or parts[0].lower() in _NON_REPO_PREFIXES:
            continue

        rank += 1
        repo_name = f"{parts[0]}/{parts[1]}"
        repo_url = f"https://github.com/{repo_name}"

        m_desc = _DESC_RE.search(block)
        desc = _clean_text(m_desc.group(1)) if m_desc else ""

        m_lang = _LANG_RE.search(block)
        lang = _clean_text(m_lang.group(1)) if m_lang else "Unknown"
        if not lang:
            lang = "Unknown"

        m_stars = _STARGAZERS_RE.search(block)
        total_stars = _clean_text(m_stars.group(1)) if m_stars else ""

        m_forks = _FORKS_RE.search(block)
        forks = _clean_text(m_forks.group(1)) if m_forks else ""

        m_period = _PERIOD_STARS_RE.search(block)
        period_stars = _clean_text(m_period.group(1)) if m_period else ""

        prev_date = seen_map.get(url_key(repo_url))

        parsed.append(
            {
                "rank": rank,
                "repo": repo_name,
                "url": repo_url,
                "description": desc,
                "language": lang,
                "total_stars": total_stars,
                "forks": forks,
                "period_stars": period_stars,
                "prev_date": prev_date,
                "source_tag": source_tag,
                "readme_excerpt": "",
            }
        )
    return parsed


def fetch_github_trending(
    since: str = "daily",
    *,
    limit: int = 10,
    seen_history: dict[str, str] | None = None,
    min_fresh: int = DEFAULT_GH_FRESH_MIN,
    max_fresh: int = DEFAULT_GH_FRESH_MAX,
    include_backfill: bool = False,
) -> dict[str, Any]:
    """Fetch GitHub Trending with newcomer prioritization, Python/TypeScript backfill, and fresh READMEs."""
    since_norm = since.strip().lower() if isinstance(since, str) and since.strip().lower() in ("daily", "weekly") else "daily"
    seen_map = _normalize_seen_map(seen_history)
    url = f"https://github.com/trending?since={since_norm}"

    resp = _get_with_retry(url, timeout=25.0, retries=2)
    main_repos = parse_trending_html(resp.text, seen_map, source_tag="")

    if not main_repos:
        print(f"[WARN] GitHub Trending parsed 0 repositories from {redact_secrets(url)}", file=sys.stderr)
        return {
            "since": since_norm,
            "url": url,
            "repos": [],
            "fresh_repos": [],
            "recurring_repos": [],
            "raw_count": 0,
        }

    eff_limit = max(1, int(limit))
    eff_min_fresh = max(0, int(min_fresh))
    eff_max_fresh = max(1, int(max_fresh))

    seen_repo_names = {r["repo"].lower() for r in main_repos}
    fresh_repos = [r for r in main_repos if not r.get("prev_date")]
    recurring_repos = [r for r in main_repos[:eff_limit] if r.get("prev_date")]

    need_backfill = (len(fresh_repos) < eff_max_fresh) and (
        bool(include_backfill) or len(fresh_repos) < eff_min_fresh
    )
    if need_backfill:
        lang_specs = (("python", "Python backfill"), ("typescript", "TypeScript backfill"))

        def _fetch_lang_sub(spec: tuple[str, str]) -> list[dict[str, Any]]:
            lang_slug, tag = spec
            sub_url = f"https://github.com/trending/{lang_slug}?since={since_norm}"
            sub_resp = _get_with_retry(sub_url, timeout=20.0, retries=1)
            return parse_trending_html(sub_resp.text, seen_map, source_tag=tag)

        lang_results = parallel_map(
            _fetch_lang_sub,
            lang_specs,
            max_workers=2,
            total_timeout=25.0,
            default=[],
            on_error=lambda spec, exc: print(
                f"[WARN] GitHub {spec[0]} backfill fetch failed: {redact_secrets(str(exc))}",
                file=sys.stderr,
            ),
        )
        for sub_repos in lang_results:
            for sr in sub_repos or []:
                rk = sr["repo"].lower()
                if rk in seen_repo_names or sr.get("prev_date"):
                    continue
                seen_repo_names.add(rk)
                fresh_repos.append(sr)
                if len(fresh_repos) >= eff_max_fresh:
                    break
            if len(fresh_repos) >= eff_max_fresh:
                break

    fresh_repos = fresh_repos[:eff_max_fresh]
    for idx, repo_item in enumerate(fresh_repos, 1):
        repo_item["rank"] = idx

    readme_targets = fresh_repos if fresh_repos else recurring_repos[:3]
    if readme_targets:
        readmes = parallel_map(
            lambda r: _fetch_repo_readme(r["repo"]),
            readme_targets,
            max_workers=5,
            total_timeout=35.0 if len(readme_targets) > 10 else 25.0,
            default="",
        )
        for r_item, txt in zip(readme_targets, readmes):
            r_item["readme_excerpt"] = txt or ""

    combined = fresh_repos + recurring_repos
    return {
        "since": since_norm,
        "url": url,
        "repos": combined,
        "fresh_repos": fresh_repos,
        "recurring_repos": recurring_repos,
        "raw_count": len(main_repos),
    }


def _score_and_format_hn_comments(raw_comments: list[Any], *, limit: int = 5) -> list[str]:
    scored: list[tuple[int, int, str]] = []
    for idx, ch in enumerate(raw_comments or []):
        if not isinstance(ch, dict) or ch.get("deleted") or ch.get("dead"):
            continue
        c_text = _clean_text(str(ch.get("text") or ch.get("comment_text") or ""))
        if len(c_text) < 50:
            continue
        author = str(ch.get("author") or ch.get("by") or "anon").strip() or "anon"
        sub_replies = len(ch.get("kids") or ch.get("children") or [])
        points = ch.get("points")
        pts_bonus = int(points) * 5 if isinstance(points, (int, float)) and points > 0 else 0
        reply_tag = (
            f" ({sub_replies} {'reply' if sub_replies == 1 else 'replies'})"
            if sub_replies > 0
            else ""
        )
        weight = sub_replies * 100 + pts_bonus + min(len(c_text), 300) // 10 - idx * 3
        scored.append((weight, idx, f"@{author}{reply_tag}: {c_text[:360]}"))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [entry[2] for entry in scored[:limit]]


def _fetch_hn_comments_firebase(oid: str, max_kids: int = 10) -> tuple[str, list[str]]:
    session = get_thread_session()
    headers = {"User-Agent": DEFAULT_BROWSER_UA}
    try:
        resp = session.get(
            f"https://hacker-news.firebaseio.com/v0/item/{oid}.json",
            headers=headers,
            timeout=6.0,
        )
        if resp.status_code != 200:
            return "", []
        story = resp.json()
        if not isinstance(story, dict):
            return "", []
    except Exception:
        return "", []

    story_text = _clean_text(str(story.get("text") or ""))[:1000]
    kids = [str(k) for k in (story.get("kids") or [])[:max_kids] if k]
    if not kids:
        return story_text, []

    def _fetch_kid(kid: str) -> dict[str, Any] | None:
        r = get_thread_session().get(
            f"https://hacker-news.firebaseio.com/v0/item/{kid}.json",
            headers=headers,
            timeout=6.0,
        )
        if r.status_code == 200:
            obj = r.json()
            return obj if isinstance(obj, dict) else None
        return None

    kid_items = parallel_map(_fetch_kid, kids, max_workers=5, total_timeout=8.0, default=None)
    return story_text, _score_and_format_hn_comments(kid_items, limit=5)


def _fetch_hn_comments_algolia_search(oid: str) -> list[str]:
    session = get_thread_session()
    headers = {"User-Agent": DEFAULT_BROWSER_UA}
    try:
        resp = session.get(
            f"https://hn.algolia.com/api/v1/search?tags=comment,story_{oid}&hitsPerPage=15",
            headers=headers,
            timeout=8.0,
        )
        if resp.status_code != 200:
            return []
        data = resp.json()
        hits = data.get("hits") if isinstance(data, dict) else None
        if not isinstance(hits, list):
            return []
        return _score_and_format_hn_comments(hits, limit=5)
    except Exception:
        return []


def _fetch_hn_comments_algolia_tree(oid: str) -> tuple[str, list[str]]:
    session = get_thread_session()
    headers = {"User-Agent": DEFAULT_BROWSER_UA}
    try:
        resp = session.get(
            f"https://hn.algolia.com/api/v1/items/{oid}",
            headers=headers,
            timeout=10.0,
        )
        if resp.status_code == 200:
            data = resp.json()
            if isinstance(data, dict):
                story_text = _clean_text(str(data.get("text") or ""))[:1000]
                return story_text, _score_and_format_hn_comments(data.get("children") or [], limit=5)
    except Exception:
        pass
    return "", []


def _fetch_hn_item_details(item: dict[str, Any]) -> None:
    oid = str(item["id"])
    ext_url = str(item.get("url") or "")
    ext_key = url_key(ext_url)
    need_article = bool(ext_url and not ext_key.startswith("https://news.ycombinator.com"))

    def _get_article() -> str:
        try:
            return fetch_public_article_text(ext_url, timeout=8.0, max_chars=1000, min_chars=120)
        except Exception:
            return ""

    def _get_comments() -> tuple[str, list[str]]:
        story_text, comments = _fetch_hn_comments_firebase(oid, max_kids=10)
        if len(comments) < 2:
            fallback_flat = _fetch_hn_comments_algolia_search(oid)
            if len(fallback_flat) > len(comments):
                comments = fallback_flat
        if not comments:
            tree_text, tree_comments = _fetch_hn_comments_algolia_tree(oid)
            if not story_text and tree_text:
                story_text = tree_text
            comments = tree_comments
        return story_text, comments[:5]

    story_text = ""
    comments: list[str] = []
    if need_article:
        article, discussion = parallel_map(
            lambda job: job(),
            [_get_article, _get_comments],
            max_workers=2,
            total_timeout=16.0,
            default=None,
        )
        item["article_excerpt"] = article if isinstance(article, str) else ""
        if isinstance(discussion, tuple) and len(discussion) == 2:
            story_text, comments = discussion
    else:
        story_text, comments = _get_comments()

    if not item.get("article_excerpt") and story_text:
        item["article_excerpt"] = story_text
    if comments:
        item["top_comments"] = comments[:5]


def fetch_hn_top(
    window_hours: int = DEFAULT_HN_WINDOW_HOURS,
    *,
    limit: int = DEFAULT_HN_LIMIT,
    seen_history: dict[str, str] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Fuse Firebase top/best and Algolia story/front_page feeds, then enrich excerpts and comments."""
    seen_map = _normalize_seen_map(seen_history)
    eff_window_h = max(1, int(window_hours))
    eff_limit = max(1, int(limit))
    now_ts = int(_normalize_utc_now(now).timestamp()) if now is not None else int(time.time())
    cutoff = now_ts - eff_window_h * 3600
    max_age_cutoff = now_ts - max(48, eff_window_h) * 3600

    headers = {"User-Agent": DEFAULT_BROWSER_UA}

    def _get_json(url: str, timeout_s: float) -> Any:
        resp = get_thread_session().get(url, headers=headers, timeout=timeout_s)
        resp.raise_for_status()
        return resp.json()

    api_tasks = [
        ("top", "https://hacker-news.firebaseio.com/v0/topstories.json", 8.0),
        ("best", "https://hacker-news.firebaseio.com/v0/beststories.json", 8.0),
        (
            "story",
            f"https://hn.algolia.com/api/v1/search?tags=story&numericFilters=created_at_i>{cutoff}&hitsPerPage=30",
            15.0,
        ),
        ("front", "https://hn.algolia.com/api/v1/search?tags=front_page&hitsPerPage=30", 15.0),
    ]

    api_errors: list[str] = []

    def _on_api_err(task: tuple[str, str, float], exc: Exception) -> None:
        msg = redact_secrets(str(exc).strip() or repr(exc))
        api_errors.append(f"{task[0]}: {msg}")
        print(f"[WARN] HN API request failed ({task[0]}): {msg}", file=sys.stderr)

    api_results = parallel_map(
        lambda t: _get_json(t[1], t[2]),
        api_tasks,
        max_workers=4,
        total_timeout=25.0,
        default=None,
        on_error=_on_api_err,
    )

    succeeded_endpoints = sum(1 for res in api_results if res is not None)
    if succeeded_endpoints == 0:
        detail = api_errors[0] if api_errors else "unknown error"
        raise RuntimeError(f"All Hacker News API requests failed ({detail})")

    top_ids_list: list[str] = []
    best_ids_list: list[str] = []
    top_ids: set[str] = set()
    best_ids: set[str] = set()
    algolia_hits: list[dict[str, Any]] = []

    for (kind, _url, _to), data in zip(api_tasks, api_results):
        if data is None:
            continue
        if kind == "top" and isinstance(data, list):
            top_ids_list = [str(x) for x in data[:25]]
            top_ids = set(top_ids_list)
        elif kind == "best" and isinstance(data, list):
            best_ids_list = [str(x) for x in data[:25]]
            best_ids = set(best_ids_list)
        elif isinstance(data, dict):
            hits = data.get("hits")
            if isinstance(hits, list):
                algolia_hits.extend(h for h in hits if isinstance(h, dict))

    if not algolia_hits and (top_ids_list or best_ids_list):
        fallback_ids: list[str] = []
        for oid in best_ids_list[:12] + top_ids_list[:12]:
            if oid not in fallback_ids:
                fallback_ids.append(oid)
        fb_items = parallel_map(
            lambda oid: _get_json(f"https://hacker-news.firebaseio.com/v0/item/{oid}.json", 6.0),
            fallback_ids[:20],
            max_workers=6,
            total_timeout=15.0,
            default=None,
        )
        for item_obj in fb_items:
            if not isinstance(item_obj, dict) or item_obj.get("type") not in (None, "story"):
                continue
            algolia_hits.append(
                {
                    "objectID": str(item_obj.get("id") or ""),
                    "title": item_obj.get("title") or "",
                    "url": item_obj.get("url") or "",
                    "points": item_obj.get("score") or 0,
                    "num_comments": item_obj.get("descendants") or 0,
                    "author": item_obj.get("by") or "",
                    "created_at_i": item_obj.get("time") or 0,
                }
            )

    by_id: dict[str, dict[str, Any]] = {}
    for hit in algolia_hits:
        oid = str(hit.get("objectID") or "").strip()
        if not oid:
            continue
        created_i = int(hit.get("created_at_i") or 0)
        if created_i and created_i < max_age_cutoff:
            continue
        pts = int(hit.get("points") or 0)
        n_comments = int(hit.get("num_comments") or 0)
        if oid not in by_id or pts > by_id[oid]["points"]:
            hn_url = f"https://news.ycombinator.com/item?id={oid}"
            ext_url = str(hit.get("url") or "").strip() or hn_url
            prev_date = seen_map.get(url_key(hn_url)) or seen_map.get(url_key(ext_url))

            badges: list[str] = []
            if oid in best_ids:
                badges.append("Best")
            if oid in top_ids:
                badges.append("Top")
            badge_str = "/".join(badges) if badges else "24h"

            heat_score = (
                pts
                + int(n_comments * 1.2)
                + (80 if oid in top_ids else 0)
                + (60 if oid in best_ids else 0)
            )
            by_id[oid] = {
                "id": oid,
                "title": str(hit.get("title") or "").strip(),
                "url": ext_url,
                "hn_url": hn_url,
                "points": pts,
                "num_comments": n_comments,
                "badge": badge_str,
                "heat_score": heat_score,
                "author": str(hit.get("author") or "").strip(),
                "created_at": str(hit.get("created_at") or "").strip(),
                "prev_date": prev_date,
                "article_excerpt": "",
                "top_comments": [],
            }

    deduped: list[dict[str, Any]] = []
    seen_ext_keys: set[str] = set()
    ranked = sorted(
        by_id.values(),
        key=lambda x: (-int(x["heat_score"]), -int(x["points"]), str(x["id"])),
    )
    for item in ranked:
        ek = url_key(str(item["url"]))
        if ek and not ek.startswith("https://news.ycombinator.com/item") and ek in seen_ext_keys:
            continue
        if ek:
            seen_ext_keys.add(ek)
        deduped.append(item)

    prev_overlap = sum(1 for it in deduped[:eff_limit] if it.get("prev_date"))
    fetch_cap = min(len(deduped), eff_limit + min(prev_overlap, 4))
    top_items = deduped[:fetch_cap]

    if top_items:
        def _enrich(item: dict[str, Any]) -> dict[str, Any]:
            enriched = copy.deepcopy(item)
            _fetch_hn_item_details(enriched)
            return enriched

        details = parallel_map(_enrich, top_items, max_workers=6, total_timeout=30.0, default=None)
        top_items = [detail if isinstance(detail, dict) else item for item, detail in zip(top_items, details)]

    return {
        "items": top_items,
        "raw_count": len(by_id),
        "window_hours": eff_window_h,
        "limit": eff_limit,
    }


def poll_gh_hn_live(
    *,
    since: str = "daily",
    seen_history: dict[str, str] | None = None,
    gh_limit: int = 10,
    hn_limit: int = DEFAULT_HN_LIMIT,
    gh_min_fresh: int = DEFAULT_GH_FRESH_MIN,
    gh_max_fresh: int = DEFAULT_GH_FRESH_MAX,
    gh_include_backfill: bool = False,
    hn_window_hours: int = DEFAULT_HN_WINDOW_HOURS,
    include_hn: bool = True,
    now: datetime | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Concurrently poll GitHub Trending and Hacker News with per-source error isolation."""
    now_utc = _normalize_utc_now(now)
    since_norm = since.strip().lower() if isinstance(since, str) and since.strip().lower() in ("daily", "weekly") else "daily"

    default_gh: dict[str, Any] = {
        "since": since_norm,
        "url": f"https://github.com/trending?since={since_norm}",
        "repos": [],
        "fresh_repos": [],
        "recurring_repos": [],
        "raw_count": 0,
    }
    default_hn: dict[str, Any] = {
        "items": [],
        "raw_count": 0,
        "window_hours": int(hn_window_hours),
        "limit": int(hn_limit),
    }

    errors: dict[str, str] = {"gh": "", "hn": ""}

    def _run_job(name: str) -> dict[str, Any]:
        if name == "gh":
            return fetch_github_trending(
                since=since_norm,
                limit=gh_limit,
                seen_history=seen_history,
                min_fresh=gh_min_fresh,
                max_fresh=gh_max_fresh,
                include_backfill=gh_include_backfill,
            )
        return fetch_hn_top(
            window_hours=hn_window_hours,
            limit=hn_limit,
            seen_history=seen_history,
            now=now_utc,
        )

    def _on_err(name: str, exc: Exception) -> None:
        msg = redact_secrets(str(exc).strip() or repr(exc))
        errors[name] = msg
        label = "GitHub Trending" if name == "gh" else "Hacker News"
        print(f"[WARN] {label} fetch failed: {msg}", file=sys.stderr)

    if include_hn:
        results = parallel_map(
            _run_job,
            ("gh", "hn"),
            max_workers=2,
            total_timeout=60.0,
            default=None,
            on_error=_on_err,
        )
        gh_data = results[0] if isinstance(results[0], dict) else default_gh
        hn_data = results[1] if isinstance(results[1], dict) else default_hn
    else:
        try:
            raw_gh = _run_job("gh")
            gh_data = raw_gh if isinstance(raw_gh, dict) else default_gh
        except Exception as exc:
            _on_err("gh", exc)
            gh_data = default_gh
        hn_data = default_hn

    snapshot: dict[str, Any] = {
        "since": since_norm,
        "github": gh_data,
        "hacker_news": hn_data,
        "fetched_at": now_utc.isoformat(),
    }
    hn_items = hn_data.get("items") or []
    stats: dict[str, Any] = {
        "since": since_norm,
        "gh_raw_count": int(gh_data.get("raw_count") or 0),
        "gh_fresh_count": len(gh_data.get("fresh_repos") or []),
        "gh_recurring_count": len(gh_data.get("recurring_repos") or []),
        "gh_total_count": len(gh_data.get("repos") or []),
        "hn_raw_count": int(hn_data.get("raw_count") or 0),
        "hn_count": len(hn_items),
        "hn_repeat_count": sum(1 for it in hn_items if isinstance(it, dict) and it.get("prev_date")),
        "gh_error": errors["gh"],
        "hn_error": errors["hn"],
        "fetched_at": now_utc.isoformat(),
    }
    return snapshot, stats


def apply_seen_history_to_snapshot(
    snapshot: dict[str, Any],
    seen_history: dict[str, str] | None,
    *,
    min_fresh: int = DEFAULT_GH_FRESH_MIN,
    max_fresh: int = DEFAULT_GH_FRESH_MAX,
    max_recurring: int = 10,
) -> dict[str, Any]:
    """Deep-copy a snapshot, tag prev_date, cap fresh newcomers, and promote pre-fetched backfill if needed."""
    out = copy.deepcopy(snapshot)
    if seen_history is None:
        return out

    seen_map = _normalize_seen_map(seen_history)
    eff_min_fresh = max(0, int(min_fresh))
    eff_max_fresh = max(1, int(max_fresh))
    eff_max_recurring = max(0, int(max_recurring))

    gh = out.get("github")
    if isinstance(gh, dict):
        ordered_repos: list[dict[str, Any]] = []
        dedup_keys: set[str] = set()
        for bucket_name in ("repos", "fresh_repos", "recurring_repos"):
            bucket = gh.get(bucket_name)
            if not isinstance(bucket, list):
                continue
            for rec in bucket:
                if not isinstance(rec, dict):
                    continue
                uk = url_key(str(rec.get("url") or ""))
                key = uk or str(rec.get("repo") or "").strip().lower()
                if not key or key in dedup_keys:
                    continue
                dedup_keys.add(key)
                ordered_repos.append(rec)

        main_fresh: list[dict[str, Any]] = []
        backfill_fresh: list[dict[str, Any]] = []
        main_recurring: list[dict[str, Any]] = []
        for rec in ordered_repos:
            uk = url_key(str(rec.get("url") or ""))
            prev = seen_map.get(uk) if uk else None
            rec["prev_date"] = prev
            is_backfill = bool(str(rec.get("source_tag") or "").strip())
            if prev:
                if not is_backfill:
                    main_recurring.append(rec)
            else:
                if is_backfill:
                    backfill_fresh.append(rec)
                else:
                    main_fresh.append(rec)

        fresh = main_fresh[:eff_max_fresh]
        if len(fresh) < eff_min_fresh and len(fresh) < eff_max_fresh:
            for rec in backfill_fresh:
                fresh.append(rec)
                if len(fresh) >= eff_max_fresh:
                    break

        recurring = main_recurring[:eff_max_recurring] if eff_max_recurring > 0 else []
        for idx, rec in enumerate(fresh, 1):
            rec["rank"] = idx

        gh["fresh_repos"] = fresh
        gh["recurring_repos"] = recurring
        gh["repos"] = fresh + recurring

    hn = out.get("hacker_news")
    if isinstance(hn, dict) and isinstance(hn.get("items"), list):
        for item in hn["items"]:
            if not isinstance(item, dict):
                continue
            uk_hn = url_key(str(item.get("hn_url") or ""))
            uk_ext = url_key(str(item.get("url") or ""))
            item["prev_date"] = (seen_map.get(uk_hn) if uk_hn else None) or (
                seen_map.get(uk_ext) if uk_ext else None
            )

    return out


def _extract_first_seen_str(entry: Any) -> str:
    if isinstance(entry, str):
        return entry.strip()
    if isinstance(entry, dict):
        return str(entry.get("first_seen") or entry.get("iso_date") or "").strip()
    return ""


def load_gh_hn_state(
    state_dir: Path,
    *,
    tz_name: str = "UTC",
    now: datetime | None = None,
) -> dict[str, str]:
    """Strictly read-only read of gh_hn_seen_history.json (30-day window, excluding today)."""
    path = Path(state_dir) / "gh_hn_seen_history.json"
    if not path.is_file():
        return {}

    now_dt = _normalize_local_now(now, tz_name=tz_name)
    today = now_dt.date()
    cutoff = today - timedelta(days=GH_HN_SEEN_KEEP_DAYS)

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}

    result: dict[str, str] = {}
    for raw_key, raw_val in raw.items():
        uk = url_key(str(raw_key))
        first_str = _extract_first_seen_str(raw_val)
        if not uk or not first_str:
            continue
        try:
            seen_date = datetime.strptime(first_str, "%Y-%m-%d").date()
        except ValueError:
            continue
        if cutoff <= seen_date < today:
            result[uk] = first_str
    return result


def _extract_published_urls_from_markdown(draft_md: str) -> list[str]:
    urls: list[str] = []
    seen: set[str] = set()
    in_fence = False
    fence_marker = ""

    for raw_line in (draft_md or "").splitlines():
        fence_match = _FENCE_RE.match(raw_line)
        if fence_match:
            marker = fence_match.group(1)
            if not in_fence:
                in_fence = True
                fence_marker = marker
            elif marker == fence_marker:
                in_fence = False
                fence_marker = ""
            continue
        if in_fence:
            continue

        cleaned_line = _INLINE_CODE_RE.sub("", raw_line)
        for match in _MD_LINK_RE.finditer(cleaned_line):
            uk = url_key(match.group(2))
            if uk and uk not in seen:
                seen.add(uk)
                urls.append(uk)

    return urls


def record_gh_hn_digest(
    draft_md: str,
    state_dir: Path,
    *,
    tz_name: str = "UTC",
    archive_dir: Path | None = None,
    retention_days: int = DEFAULT_LOCAL_RETENTION_DAYS,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Commit published GitHub/HN URLs atomically after delivery, preserving earliest first_seen."""
    base = Path(state_dir)
    now_dt = _normalize_local_now(now, tz_name=tz_name)
    today_str = now_dt.strftime("%Y-%m-%d")
    today = now_dt.date()
    cutoff = today - timedelta(days=GH_HN_SEEN_KEEP_DAYS)

    urls = _extract_published_urls_from_markdown(draft_md)

    def _mutate(cur: dict[str, Any]) -> dict[str, dict[str, str]]:
        pruned: dict[str, dict[str, str]] = {}
        for raw_key, raw_val in cur.items():
            uk = url_key(str(raw_key))
            first_str = _extract_first_seen_str(raw_val)
            if not uk or not first_str:
                continue
            try:
                seen_date = datetime.strptime(first_str, "%Y-%m-%d").date()
            except ValueError:
                continue
            if seen_date < cutoff:
                continue
            last_str = (
                str(raw_val.get("last_seen") or raw_val.get("last_iso_date") or first_str).strip()
                if isinstance(raw_val, dict)
                else first_str
            )
            existing = pruned.get(uk)
            if existing is None:
                pruned[uk] = {"first_seen": first_str, "last_seen": last_str or first_str}
            else:
                if first_str < existing["first_seen"]:
                    existing["first_seen"] = first_str
                if last_str > existing["last_seen"]:
                    existing["last_seen"] = last_str

        for uk in urls:
            if uk not in pruned:
                pruned[uk] = {"first_seen": today_str, "last_seen": today_str}
            else:
                if today_str < pruned[uk]["first_seen"]:
                    pruned[uk]["first_seen"] = today_str
                if today_str > pruned[uk]["last_seen"]:
                    pruned[uk]["last_seen"] = today_str
        return pruned

    saved = atomic_json_update(base / "gh_hn_seen_history.json", _mutate, indent=2)

    archived_path: str | None = None
    archives_pruned = 0
    if archive_dir is not None:
        a_dir = Path(archive_dir)
        target = a_dir / f"{today_str}.md"
        atomic_write_text(target, draft_md)
        archived_path = str(target)
        archives_pruned = prune_local_digests(
            a_dir,
            retention_days=retention_days,
            tz_name=tz_name,
            now=now_dt,
            leaf_subdir=True,
        )

    return {
        "date": today_str,
        "urls_recorded": len(urls),
        "total_tracked": len(saved),
        "archived_path": archived_path,
        "archives_pruned": archives_pruned,
    }


def format_gh_hn_context(snapshot: dict[str, Any], stats: dict[str, Any]) -> str:
    """Format GitHub Trending and Hacker News snapshot into structured context for prompts/gh-hn.md."""
    since = str(snapshot.get("since") or stats.get("since") or "daily").strip().lower()
    if since not in ("daily", "weekly"):
        since = "daily"
    since_label = "Weekly" if since == "weekly" else "Daily"
    mode = str(stats.get("mode") or "live").strip()

    gh = snapshot.get("github") if isinstance(snapshot.get("github"), dict) else {}
    hn = snapshot.get("hacker_news") if isinstance(snapshot.get("hacker_news"), dict) else {}

    all_gh_repos = gh.get("repos") if isinstance(gh.get("repos"), list) else []
    fresh_repos = (
        gh.get("fresh_repos")
        if isinstance(gh.get("fresh_repos"), list)
        else [r for r in all_gh_repos if isinstance(r, dict) and not r.get("prev_date")]
    )
    recurring_repos = (
        gh.get("recurring_repos")
        if isinstance(gh.get("recurring_repos"), list)
        else [r for r in all_gh_repos if isinstance(r, dict) and r.get("prev_date")]
    )
    has_gh = bool(fresh_repos or recurring_repos or all_gh_repos)

    hn_items = [it for it in (hn.get("items") or []) if isinstance(it, dict)]
    has_hn = bool(hn_items)

    gh_url = str(gh.get("url") or f"https://github.com/trending?since={since}")
    gh_err = str(stats.get("gh_error") or "").strip()
    hn_err = str(stats.get("hn_error") or "").strip()

    lines: list[str] = [
        f"[GitHub Trending & Hacker News Context] mode={mode} cadence={since_label} "
        f"since={since} gh_new={len(fresh_repos)} gh_recurring={len(recurring_repos)} "
        f"hn_stories={len(hn_items)}",
        f"[GitHub Source URL] {gh_url}",
    ]
    if snapshot.get("fetched_at"):
        lines.append(f"[Fetched At] {snapshot['fetched_at']}")

    if not has_gh and not has_hn:
        lines.append("")
        lines.append(
            "[WARNING — SINGLE-SOURCE DEGRADATION / FULL OUTAGE] Both GitHub Trending and Hacker News "
            "returned 0 items. State the outage honestly and do NOT fabricate repositories or stories."
        )
    elif not has_gh:
        reason = gh_err or "0 repositories parsed"
        lines.append("")
        lines.append(
            f"[WARNING — SINGLE-SOURCE DEGRADATION] GitHub Trending is unavailable ({reason}). "
            "State honestly that GitHub Trending is temporarily unavailable and do NOT fabricate repositories."
        )
    elif not has_hn:
        reason = hn_err or "0 stories returned"
        lines.append("")
        lines.append(
            f"[WARNING — SINGLE-SOURCE DEGRADATION] Hacker News is unavailable ({reason}). "
            "State honestly that Hacker News is temporarily unavailable and do NOT fabricate stories."
        )

    lines.append("")
    lines.append(f"=== GITHUB TRENDING ({since.upper()}) ===")
    lines.append(f"--- NEW REPOSITORIES ({len(fresh_repos)}) ---")
    if fresh_repos:
        for idx, repo in enumerate(fresh_repos, 1):
            rank = repo.get("rank") or idx
            name = str(repo.get("repo") or "").strip()
            r_url = str(repo.get("url") or "").strip()
            lang = str(repo.get("language") or "Unknown").strip()
            stars = str(repo.get("total_stars") or "").strip()
            forks = str(repo.get("forks") or "").strip()
            period = str(repo.get("period_stars") or "").strip()
            desc = str(repo.get("description") or "").strip() or "(no description)"
            source_tag = str(repo.get("source_tag") or "").strip()
            readme = str(repo.get("readme_excerpt") or "").strip()

            lines.append("")
            lines.append(f"[GH New #{rank}] {name}")
            lines.append(f"[Repo URL] {r_url}")
            lines.append(
                f"[Language] {lang} | [Total Stars] {stars or 'n/a'} | "
                f"[Forks] {forks or 'n/a'} | [Period Stars] {period or 'n/a'}"
            )
            if source_tag:
                lines.append(f"[Source Tag] {source_tag}")
            lines.append(f"[Description] {desc}")
            if readme:
                lines.append(f"[README Excerpt] {readme}")
    else:
        lines.append("(No new repositories outside the 30-day seen window.)")

    lines.append("")
    lines.append(f"--- STILL TRENDING ({len(recurring_repos)}) ---")
    if recurring_repos:
        for repo in recurring_repos:
            name = str(repo.get("repo") or "").strip()
            r_url = str(repo.get("url") or "").strip()
            lang = str(repo.get("language") or "Unknown").strip()
            stars = str(repo.get("total_stars") or "").strip()
            period = str(repo.get("period_stars") or "").strip()
            prev_date = str(repo.get("prev_date") or "").strip()
            desc = str(repo.get("description") or "").strip() or "(no description)"
            readme = str(repo.get("readme_excerpt") or "").strip()

            lines.append("")
            prev_tag = f" | [Previously Featured: {prev_date}]" if prev_date else ""
            lines.append(
                f"[GH Recurring] {name} | [Repo URL] {r_url} | [Language] {lang} | "
                f"[Total Stars] {stars or 'n/a'} | [Period Stars] {period or 'n/a'}{prev_tag}"
            )
            lines.append(f"[Description] {desc}")
            if readme:
                lines.append(f"[README Excerpt] {readme}")
    else:
        lines.append("(None)")

    lines.append("")
    lines.append(f"=== HACKER NEWS TOP ({len(hn_items)}) ===")
    if hn_items:
        for idx, item in enumerate(hn_items, 1):
            title = str(item.get("title") or "Untitled Story").strip()
            story_url = str(item.get("url") or "").strip()
            hn_url = str(item.get("hn_url") or "").strip()
            badge = str(item.get("badge") or "24h").strip()
            author = str(item.get("author") or "unknown").strip()
            points = item.get("points", 0)
            num_comments = item.get("num_comments", 0)
            prev_date = str(item.get("prev_date") or "").strip()
            excerpt = str(item.get("article_excerpt") or "").strip()
            comments = [str(c).strip() for c in (item.get("top_comments") or []) if str(c).strip()]

            lines.append("")
            lines.append(f"[HN #{idx}] {title}")
            lines.append(f"[Story URL] {story_url}")
            lines.append(f"[HN Discussion URL] {hn_url}")
            lines.append(
                f"[Feed Badge] {badge} | [Author] {author} | "
                f"[Points] {points} | [Comments] {num_comments}"
            )
            if prev_date:
                lines.append(f"[Previously Featured: {prev_date}]")
            if excerpt:
                lines.append(f"[Article Excerpt] {excerpt}")
            if comments:
                lines.append("[Top HN Comments]")
                for comment in comments:
                    lines.append(f"- {comment}")
            else:
                lines.append(
                    "[Top HN Comments] (none fetched — do NOT fabricate commenter views or write generic filler)"
                )
    else:
        lines.append("(No Hacker News stories available.)")

    return "\n".join(lines).strip()
