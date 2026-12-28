"""X context rendering, read-only dedup state loading, and post-draft URL/headline recording."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from builder_brief.io_utils import (
    DEFAULT_LOCAL_RETENTION_DAYS,
    atomic_json_update,
    atomic_write_text,
    prune_local_digests,
    resolve_tz,
    tz_now,
    url_key,
)
from builder_brief.x_scoring import (
    DEFAULT_MAX_CONTEXT_TWEETS,
    _is_quote_row,
    _parse_datetime,
    _row_created_at,
    _row_handle,
    _row_heat,
    _row_name,
    select_diverse_context_rows,
)

DEFAULT_ARTICLE_MAX_CHARS = 50000
DEFAULT_EXT_BLOG_MAX_CHARS = 6000
DEFAULT_SELF_THREAD_MAX_TWEETS = 15

SENT_URLS_KEEP_DAYS = 7
RECENT_HEADLINES_KEEP_DAYS = 5

_X_ARTICLE_ID_RE = re.compile(r"/i/article/(\d+)", re.IGNORECASE)
_MD_LINK_RE = re.compile(r"(?<!!)\[([^\]]*)\]\(([^)\s]+)(?:\s+[\"'][^\"']*[\"'])?\)")
_HTML_HREF_RE = re.compile(r'href\s*=\s*["\'](https?://[^"\']+)["\']', re.IGNORECASE)
_BARE_URL_RE = re.compile(r"https?://[^\s<>()\[\]\"'`]+")
_HEADING_RE = re.compile(r"^(#{2,3})\s+(.+?)\s*$")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")

_BOILERPLATE_HEADINGS = frozenset(
    {
        "30-second scan",
        "30 second scan",
        "30秒速览",
        "quick radar",
        "radar",
        "快讯雷达",
        "sources",
        "references",
        "links",
        "来源",
        "参考链接",
        "参考来源",
        "deep debates",
        "deep discussions",
        "core discussions",
        "深度讨论",
        "核心讨论",
        "tldr",
        "summary",
    }
)


def _clip_article_text(text: str, *, limit: int = DEFAULT_ARTICLE_MAX_CHARS) -> tuple[str, int, bool]:
    """Clip X Article body when limit > 0, returning (text, total_chars, was_truncated)."""
    raw = (text or "").strip()
    total = len(raw)
    eff_limit = int(limit)
    if eff_limit > 0 and total > eff_limit:
        return raw[:eff_limit], total, True
    return raw, total, False


def _clean_extracted_url(raw_url: str) -> str:
    return raw_url.strip().strip("<>").rstrip(".,;:!?\"'")


def _collect_row_reference_urls(row: dict[str, Any]) -> list[str]:
    """Collect deduplicated non-primary URLs referenced across tweet text, quotes, and thread parts."""
    primary_uk = url_key(str(row.get("url") or ""))
    candidates: list[str] = []

    qt = row.get("quoted_tweet")
    if isinstance(qt, dict) and qt.get("url"):
        candidates.append(str(qt["url"]).strip())
    for u in row.get("ext_urls") or []:
        if u:
            candidates.append(str(u).strip())
    for u in _BARE_URL_RE.findall(str(row.get("text") or "")):
        candidates.append(_clean_extracted_url(u))
    for part in row.get("thread_parts") or []:
        if not isinstance(part, dict):
            continue
        for u in part.get("ext_urls") or []:
            if u:
                candidates.append(str(u).strip())
        for u in _BARE_URL_RE.findall(str(part.get("text") or "")):
            candidates.append(_clean_extracted_url(u))

    seen: set[str] = set()
    if primary_uk:
        seen.add(primary_uk)
    out: list[str] = []
    for raw_u in candidates:
        clean_u = _clean_extracted_url(raw_u)
        if not clean_u.lower().startswith(("http://", "https://")):
            continue
        if _X_ARTICLE_ID_RE.search(clean_u):
            continue
        uk = url_key(clean_u)
        if not uk or uk in seen:
            continue
        seen.add(uk)
        out.append(clean_u)
        if len(out) >= 12:
            break
    return out


def _format_recent_headlines_block(recent_headlines: list[dict[str, Any]] | None) -> str:
    """Format rolling 5-day self headlines into a dedup reminder header."""
    if not recent_headlines:
        return ""
    lines = [
        "=== RECENT_HEADLINES_BEGIN ===",
        "[Recently Covered Topics (Last 5 Days) — Skip Reposts/ICYMI Unless Materially New]",
    ]
    added = 0
    for entry in recent_headlines:
        if not isinstance(entry, dict):
            continue
        date_s = str(entry.get("date") or "").strip()
        heads = entry.get("headlines")
        if isinstance(heads, list):
            clean = [str(h).strip() for h in heads if str(h).strip()]
        elif entry.get("headline"):
            clean = [str(entry["headline"]).strip()]
        else:
            clean = []
        if clean:
            label = date_s or "recent"
            lines.append(f"- {label}: {' ; '.join(clean)}")
            added += 1
    if not added:
        return ""
    lines.append("=== RECENT_HEADLINES_END ===")
    return "\n".join(lines)


def format_x_context(
    rows: list[dict[str, Any]],
    stats: dict[str, Any],
    *,
    recent_headlines: list[dict[str, Any]] | None = None,
    article_max_chars: int = DEFAULT_ARTICLE_MAX_CHARS,
    ext_blog_max_chars: int = DEFAULT_EXT_BLOG_MAX_CHARS,
) -> str:
    """Render ranked X debate items, enrichment excerpts, and warnings for drafting."""
    times = [dt for dt in (_parse_datetime(_row_created_at(r)) for r in rows) if dt is not None]
    span = (
        f"{min(times).strftime('%Y-%m-%d %H:%M')} ~ {max(times).strftime('%Y-%m-%d %H:%M')} UTC"
        if times
        else "none"
    )

    raw_fetched = stats.get("fetched_at")
    if isinstance(raw_fetched, datetime):
        fetched_dt = raw_fetched.astimezone(timezone.utc)
    elif isinstance(raw_fetched, str):
        fetched_dt = _parse_datetime(raw_fetched) or tz_now("UTC").astimezone(timezone.utc)
    else:
        fetched_dt = tz_now("UTC").astimezone(timezone.utc)

    max_ctx = int(stats.get("max_context_tweets") or DEFAULT_MAX_CONTEXT_TWEETS)
    shown_rows = select_diverse_context_rows(rows, limit=max_ctx)
    omitted = len(rows) - len(shown_rows)

    lines: list[str] = []
    headlines_block = _format_recent_headlines_block(recent_headlines)
    if headlines_block:
        lines.append(headlines_block)
        lines.append("")

    lines.extend(
        [
            f"[Fetch Mode] X List / {stats.get('backend') or 'x_list'} "
            f"(List ID: {stats.get('list_id', '')}, window {stats.get('window_hours', 24)}h, "
            f"fetched {fetched_dt.strftime('%Y-%m-%d %H:%M')} UTC)",
            f"[Tweet Span] {span}",
            f"[Candidates] {len(rows)} tweets ({stats.get('builders', 0)} builders | "
            f"scanned {stats.get('scanned', len(rows))}, dropped rt={stats.get('dropped_rt', 0)} "
            f"reply={stats.get('dropped_reply', 0)} old={stats.get('dropped_old', 0)} "
            f"dup={stats.get('dropped_dup', 0)} low_signal={stats.get('dropped_low_signal', 0)} "
            f"cluster={stats.get('dropped_cluster', 0)} cap={stats.get('dropped_cap', 0)} | "
            f"enriched replies={stats.get('enriched_replies', 0)} articles={stats.get('enriched_articles', 0)} "
            f"blogs={stats.get('enriched_blogs', 0)} threads={stats.get('enriched_threads', 0)} "
            f"hydrated={stats.get('hydrated_long_tweets', 0)})",
            "",
            "Ranking: sorted by HN discussion heat (likes + replies*12 + retweets*3 + quotes*8 + 180*has_article; "
            "0.25x for ICYMI/repeat links) with breadth-first builder diversity.",
        ]
    )
    if omitted > 0:
        lines.append(f"(Showing top {len(shown_rows)} items; omitted {omitted} lower-heat items.)")
    lines.append("")

    for idx, row in enumerate(shown_rows, 1):
        handle = _row_handle(row)
        name = _row_name(row)
        when_dt = _parse_datetime(_row_created_at(row))
        when_s = when_dt.strftime("%m-%d %H:%M UTC") if when_dt else _row_created_at(row)

        flags: list[str] = []
        if _is_quote_row(row):
            flags.append("[Quoted]")
        if row.get("has_article"):
            flags.append("[X Article]")
        if row.get("thread_parts"):
            flags.append(f"[Thread +{len(row['thread_parts'])}]")
        if row.get("is_repeat_ext") or row.get("is_icymi"):
            flags.append("[ICYMI / Repeat External URL — Skip Unless Materially New]")
        flag_str = (" " + " ".join(flags)) if flags else ""

        lines.append(f"--- {idx}. @{handle} ({name})")
        lines.append(
            f"[Time] {when_s} | [Heat] {_row_heat(row)} | "
            f"likes={int(row.get('likes') or 0)} replies={int(row.get('replies') or 0)} "
            f"retweets={int(row.get('retweets') or 0)} quotes={int(row.get('quotes') or 0)}{flag_str}"
        )
        lines.append(f"[Tweet URL] {row.get('url', '')}")
        lines.append(f"[Text] {row.get('text', '')}")

        thread_parts = row.get("thread_parts") or []
        if thread_parts:
            lines.append(f"[Author Self-Thread ({len(thread_parts)} continuation tweets, chronological)]:")
            for idx_p, part in enumerate(thread_parts, 2):
                lines.append(f"  ({idx_p}) {part.get('text', '')}")
            if len(thread_parts) >= DEFAULT_SELF_THREAD_MAX_TWEETS:
                lines.append(
                    f"  [Note: reached self-thread cap ({DEFAULT_SELF_THREAD_MAX_TWEETS} continuation tweets); "
                    "additional posts may exist at [Tweet URL].]"
                )

        ref_urls = _collect_row_reference_urls(row)
        if ref_urls:
            lines.append("[Referenced Links (preserve relevant citations as inline Markdown links)]:")
            for ru in ref_urls:
                lines.append(f"  - {ru}")

        top_replies = row.get("top_replies") or []
        if top_replies:
            lines.append("[Top Community Replies (Relevance-ranked, ad-filtered)]:")
            for rep in top_replies:
                r_handle = str(rep.get("author_handle") or rep.get("handle") or "").lstrip("@")
                role_tag = " [Author Follow-up]" if rep.get("is_author") else ""
                lines.append(
                    f"  * @{r_handle}{role_tag} ({int(rep.get('likes') or 0)} likes, "
                    f"{int(rep.get('replies') or 0)} replies): {rep.get('text', '')}"
                )

        art_raw = str(row.get("article_text") or row.get("article_full_text") or "")
        if art_raw:
            a_title = str(row.get("article_title") or "X Article")
            art_body, art_total, art_trunc = _clip_article_text(art_raw, limit=article_max_chars)
            recorded_total = max(int(row.get("article_total_chars") or 0), art_total)
            was_trunc = bool(row.get("article_truncated")) or art_trunc
            lines.append(f"[X Article ({a_title}, {recorded_total} chars — attribute to [Tweet URL] above)]:")
            lines.append(art_body)
            if was_trunc:
                lines.append(
                    f"[TRUNCATION WARNING: X Article is {recorded_total} chars total; "
                    f"truncated to article_max_chars={article_max_chars} chars (set 0 for unlimited).]"
                )

        ext_items = row.get("ext_articles") or row.get("ext_excerpts") or []
        for item in ext_items:
            if isinstance(item, dict):
                ext_u = str(item.get("url") or "")
                ext_txt = str(item.get("text") or "")
            elif isinstance(item, (tuple, list)) and len(item) >= 2:
                ext_u = str(item[0])
                ext_txt = str(item[1])
            else:
                continue
            if not ext_txt:
                continue
            ext_out = ext_txt[:ext_blog_max_chars] if int(ext_blog_max_chars) > 0 else ext_txt
            lines.append(f"[External Link] {ext_u}")
            lines.append(f"[External Article Excerpt]:\n{ext_out}")

        lines.append("")

    return "\n".join(lines)


def _parse_ymd(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    cand = raw.strip()[:10]
    if len(cand) != 10:
        return None
    try:
        return datetime.strptime(cand, "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        return None


def _normalize_headlines_bucket(raw_val: Any) -> list[str]:
    items = raw_val.get("headlines") if isinstance(raw_val, dict) else raw_val
    if not isinstance(items, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        s = str(item).strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def _read_json_dict(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def load_x_state(
    state_dir: Path,
    *,
    tz_name: str = "UTC",
    now: datetime | None = None,
) -> tuple[set[str], list[dict[str, Any]]]:
    """Read-only load of 7-day sent URLs and 5-day recent headlines, pruning expired entries in memory."""
    base = Path(state_dir)
    if now is None:
        now_dt = tz_now(tz_name)
    else:
        utc_now = now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc)
        now_dt = utc_now.astimezone(resolve_tz(tz_name))
    url_cutoff = (now_dt - timedelta(days=SENT_URLS_KEEP_DAYS)).strftime("%Y-%m-%d")
    head_cutoff = (now_dt - timedelta(days=RECENT_HEADLINES_KEEP_DAYS)).strftime("%Y-%m-%d")

    sent_urls: set[str] = set()
    raw_sent = _read_json_dict(base / "x_sent_urls.json")
    for raw_u, raw_d in raw_sent.items():
        d = _parse_ymd(raw_d)
        uk = url_key(str(raw_u))
        if d and d >= url_cutoff and uk:
            sent_urls.add(uk)

    recent_headlines: list[dict[str, Any]] = []
    raw_heads = _read_json_dict(base / "x_recent_headlines.json")
    for raw_d in sorted(raw_heads.keys(), reverse=True):
        d = _parse_ymd(raw_d)
        if not d or d < head_cutoff:
            continue
        heads = _normalize_headlines_bucket(raw_heads[raw_d])
        if heads:
            recent_headlines.append({"date": d, "headlines": heads})

    return sent_urls, recent_headlines


def _extract_published_urls(draft_markdown: str) -> list[str]:
    """Extract and canonicalize all published HTTP(S) URLs from final Markdown."""
    if not draft_markdown:
        return []
    candidates: list[str] = []
    for _label, target in _MD_LINK_RE.findall(draft_markdown):
        cleaned = _clean_extracted_url(target)
        if cleaned.lower().startswith(("http://", "https://")):
            candidates.append(cleaned)
    for target in _HTML_HREF_RE.findall(draft_markdown):
        cleaned = _clean_extracted_url(target)
        candidates.append(cleaned)
    for target in _BARE_URL_RE.findall(draft_markdown):
        cleaned = _clean_extracted_url(target)
        if cleaned.lower().startswith(("http://", "https://")):
            candidates.append(cleaned)

    seen: set[str] = set()
    out: list[str] = []
    for u in candidates:
        uk = url_key(u)
        if uk and uk not in seen:
            seen.add(uk)
            out.append(uk)
    return out


def _clean_heading_text(raw_heading: str) -> str:
    text = raw_heading.strip().rstrip("#").strip()
    text = _MD_LINK_RE.sub(lambda m: m.group(1).strip(), text)
    text = re.sub(r"[*_`]+", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _extract_topic_headings(draft_markdown: str) -> list[str]:
    """Extract non-boilerplate ## / ### topic headings from published Markdown."""
    if not draft_markdown:
        return []
    headings: list[str] = []
    seen: set[str] = set()
    in_fence = False
    fence_marker = ""

    for line in draft_markdown.splitlines():
        fence_match = _FENCE_RE.match(line)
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

        match = _HEADING_RE.match(line)
        if not match:
            continue
        cleaned = _clean_heading_text(match.group(2))
        if not cleaned:
            continue
        norm = re.sub(r"[:：\-\u2014\s]+$", "", cleaned).strip().casefold()
        if norm in _BOILERPLATE_HEADINGS:
            continue
        if cleaned not in seen:
            seen.add(cleaned)
            headings.append(cleaned)
    return headings


def record_x_digest(
    draft_markdown: str,
    state_dir: Path,
    *,
    tz_name: str = "UTC",
    archive_dir: Path | None = None,
    retention_days: int = DEFAULT_LOCAL_RETENTION_DAYS,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Commit published URLs (7d) and headings (5d) post-draft and optionally archive Markdown."""
    base = Path(state_dir)
    if now is not None:
        aware_now = now if now.tzinfo is not None else now.replace(tzinfo=timezone.utc)
        now_dt = aware_now.astimezone(resolve_tz(tz_name))
    else:
        now_dt = tz_now(tz_name)
    today = now_dt.strftime("%Y-%m-%d")
    url_cutoff = (now_dt - timedelta(days=SENT_URLS_KEEP_DAYS)).strftime("%Y-%m-%d")
    head_cutoff = (now_dt - timedelta(days=RECENT_HEADLINES_KEEP_DAYS)).strftime("%Y-%m-%d")

    urls = _extract_published_urls(draft_markdown)
    headlines = _extract_topic_headings(draft_markdown)

    def _mutate_urls(data: dict[str, Any]) -> dict[str, str]:
        cleaned: dict[str, str] = {}
        for raw_u, raw_d in data.items():
            d = _parse_ymd(raw_d)
            uk = url_key(str(raw_u))
            if d and d >= url_cutoff and uk:
                prev = cleaned.get(uk, "")
                cleaned[uk] = d if d > prev else prev
        for uk in urls:
            cleaned[uk] = today
        return cleaned

    def _mutate_headlines(data: dict[str, Any]) -> dict[str, list[str]]:
        cleaned: dict[str, list[str]] = {}
        for raw_d, raw_val in data.items():
            d = _parse_ymd(raw_d)
            if not d or d < head_cutoff:
                continue
            heads = _normalize_headlines_bucket(raw_val)
            if heads:
                existing = cleaned.setdefault(d, [])
                for h in heads:
                    if h not in existing:
                        existing.append(h)
        if headlines:
            bucket = cleaned.setdefault(today, [])
            for h in headlines:
                if h not in bucket:
                    bucket.append(h)
        return dict(sorted(cleaned.items(), reverse=True))

    saved_urls = atomic_json_update(base / "x_sent_urls.json", _mutate_urls, indent=2)
    saved_heads = atomic_json_update(base / "x_recent_headlines.json", _mutate_headlines, indent=2)

    archive_path_str = ""
    archives_pruned = 0
    if archive_dir is not None:
        archive_path = Path(archive_dir) / f"{today}.md"
        atomic_write_text(archive_path, draft_markdown)
        archive_path_str = str(archive_path)
        archives_pruned = prune_local_digests(
            archive_dir,
            retention_days=retention_days,
            tz_name=tz_name,
            now=now_dt,
            leaf_subdir=True,
        )

    return {
        "date": today,
        "urls_added": len(urls),
        "total_sent_urls": len(saved_urls),
        "headlines_added": len(headlines),
        "recent_days": len(saved_heads),
        "urls": urls,
        "headlines": headlines,
        "archive_path": archive_path_str,
        "archives_pruned": archives_pruned,
    }
