"""YouTube handle resolution, Atom RSS polling, and Data API / watch-page metadata enrichment."""

from __future__ import annotations

import copy
import random
import re
import sqlite3
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from builder_brief.io_utils import DEFAULT_BROWSER_UA, get_thread_session, redact_secrets
from builder_brief.podcast_store import (
    SAMPLE_RETENTION_DAYS,
    _extract_channels_map,
    _extract_videos_map,
    _format_iso_utc,
    _load_sqlite_channels,
    _load_sqlite_videos,
    _normalize_handle_key,
    _normalize_now,
    _normalize_video_record,
    _parse_iso_datetime,
    _safe_int,
    _safe_int_opt,
    _save_sqlite_videos,
    _strip_at,
    compute_true_velocity,
)
from builder_brief.youtube_transcript import (
    extract_video_id,
    fetch_watch_metadata,
    parse_chapters_from_description,
)

YOUTUBE_ATOM_RSS_URL = "https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
YOUTUBE_VIDEOS_API_URL = "https://www.googleapis.com/youtube/v3/videos"
YOUTUBE_API_BATCH_SIZE = 50
WATCH_FALLBACK_THROTTLE_STREAK_LIMIT = 3

_ATOM_NS = {
    "atom": "http://www.w3.org/2005/Atom",
    "yt": "http://www.youtube.com/xml/schemas/2015",
    "media": "http://search.yahoo.com/mrss/",
}

_ISO8601_DURATION_RE = re.compile(
    r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$",
    re.IGNORECASE,
)
_HANDLE_CLEAN_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_CHANNEL_URL_HANDLE_RE = re.compile(r"youtube\.com/@([A-Za-z0-9._-]+)", re.IGNORECASE)

_CHANNEL_ID_PATTERNS = (
    re.compile(
        r"""<link[^>]+rel=["']canonical["'][^>]+href=["']https?://(?:www\.)?youtube\.com/channel/(UC[A-Za-z0-9_-]{4,})["']""",
        re.IGNORECASE,
    ),
    re.compile(r"""<meta[^>]+itemprop=["']channelId["'][^>]+content=["'](UC[A-Za-z0-9_-]{4,})["']""", re.IGNORECASE),
    re.compile(r'"externalId"\s*:\s*"(UC[A-Za-z0-9_-]{4,})"'),
    re.compile(r'"channelId"\s*:\s*"(UC[A-Za-z0-9_-]{4,})"'),
    re.compile(r"feeds/videos\.xml\?channel_id=(UC[A-Za-z0-9_-]{4,})"),
)

_ORIG_GET_THREAD_SESSION = get_thread_session
_ORIG_FETCH_WATCH_METADATA = fetch_watch_metadata


def _resolve_funnel_attr(name: str, local_fn: Any, orig_fn: Any) -> Any:
    if local_fn is not orig_fn:
        return local_fn
    facade = sys.modules.get("builder_brief.podcast_funnel")
    if facade is not None:
        candidate = getattr(facade, name, orig_fn)
        if candidate is not orig_fn:
            return candidate
    return local_fn


def parse_iso8601_duration(raw: str) -> int:
    """Parse an ISO-8601 YouTube duration string (e.g. PT1H23M15S) into integer seconds."""
    if not isinstance(raw, str):
        return 0
    cleaned = raw.strip()
    if not cleaned:
        return 0
    match = _ISO8601_DURATION_RE.fullmatch(cleaned)
    if not match or not any(match.groups()):
        return 0
    days = int(match.group(1) or 0)
    hours = int(match.group(2) or 0)
    minutes = int(match.group(3) or 0)
    seconds = int(match.group(4) or 0)
    return days * 86400 + hours * 3600 + minutes * 60 + seconds


def resolve_channel_handle(handle: str, *, timeout: float = 15.0) -> str | None:
    """Resolve a YouTube @handle (or channel URL) to its UC... channel ID."""
    if not isinstance(handle, str):
        return None
    raw = handle.strip()
    url_match = _CHANNEL_URL_HANDLE_RE.search(raw)
    clean_handle = url_match.group(1) if url_match else _strip_at(raw)
    if not clean_handle or not _HANDLE_CLEAN_RE.fullmatch(clean_handle):
        return None

    session = _resolve_funnel_attr("get_thread_session", get_thread_session, _ORIG_GET_THREAD_SESSION)()
    headers = {"User-Agent": DEFAULT_BROWSER_UA, "Accept-Language": "en-US,en;q=0.9"}
    try:
        resp = session.get(
            f"https://www.youtube.com/@{clean_handle}",
            headers=headers,
            timeout=timeout,
        )
    except Exception:
        return None

    if getattr(resp, "status_code", 0) != 200:
        return None
    html_text = getattr(resp, "text", "") or ""
    if not html_text:
        return None

    for pattern in _CHANNEL_ID_PATTERNS:
        found = pattern.search(html_text)
        if found:
            return found.group(1)
    return None


def _parse_rss_entries(
    xml_text: str,
    *,
    channel_id: str,
    channel_handle: str,
    channel_name: str,
) -> list[dict[str, Any]]:
    root = ET.fromstring(xml_text)
    feed_author = channel_name
    title_el = root.find("atom:title", _ATOM_NS)
    if not feed_author and title_el is not None and title_el.text:
        feed_author = title_el.text.strip()

    entries: list[dict[str, Any]] = []
    for entry in root.findall("atom:entry", _ATOM_NS):
        vid_el = entry.find("yt:videoId", _ATOM_NS)
        vid = vid_el.text.strip() if vid_el is not None and vid_el.text else ""
        link_el = entry.find("atom:link[@rel='alternate']", _ATOM_NS)
        href = (link_el.attrib.get("href", "") if link_el is not None else "").strip()
        if not vid and href:
            vid = extract_video_id(href) or ""
        if not vid:
            continue

        cid_el = entry.find("yt:channelId", _ATOM_NS)
        entry_cid = cid_el.text.strip() if cid_el is not None and cid_el.text else channel_id

        title_node = entry.find("atom:title", _ATOM_NS)
        title = title_node.text.strip() if title_node is not None and title_node.text else ""

        author_node = entry.find("atom:author/atom:name", _ATOM_NS)
        author_name = (
            author_node.text.strip() if author_node is not None and author_node.text else feed_author or channel_handle
        )

        pub_node = entry.find("atom:published", _ATOM_NS)
        pub_raw = pub_node.text.strip() if pub_node is not None and pub_node.text else ""
        pub_dt = _parse_iso_datetime(pub_raw)
        pub_iso = _format_iso_utc(pub_dt) if pub_dt is not None else pub_raw

        desc_node = entry.find("media:group/media:description", _ATOM_NS)
        description = desc_node.text if desc_node is not None and desc_node.text else ""

        stats_node = entry.find("media:group/media:community/media:statistics", _ATOM_NS)
        views = _safe_int(stats_node.attrib.get("views") if stats_node is not None else None, 0)

        entries.append(
            {
                "video_id": vid,
                "channel_id": entry_cid,
                "channel_handle": channel_handle,
                "channel_name": author_name,
                "title": title,
                "url": href or f"https://www.youtube.com/watch?v={vid}",
                "published_at": pub_iso,
                "description": description,
                "views": max(0, views),
            }
        )
    return entries


def _merge_rss_entry(
    existing: dict[str, Any] | None,
    entry: dict[str, Any],
    *,
    now_iso: str,
) -> dict[str, Any]:
    if existing is None:
        base = dict(entry)
        base["samples"] = [{"ts": now_iso, "views": entry["views"]}]
        return _normalize_video_record(base)

    merged = dict(existing)
    merged["channel_id"] = entry["channel_id"] or merged.get("channel_id", "")
    merged["channel_handle"] = entry["channel_handle"] or merged.get("channel_handle", "")
    merged["channel_name"] = entry["channel_name"] or merged.get("channel_name", "")
    if entry["title"]:
        merged["title"] = entry["title"]
    if entry["url"]:
        merged["url"] = entry["url"]
    if entry["published_at"]:
        merged["published_at"] = entry["published_at"]
    # Keep richer Stage-1 description if it is already longer than RSS feed snippet
    if entry["description"] and len(entry["description"]) >= len(str(merged.get("description") or "")):
        merged["description"] = entry["description"]
    merged["views"] = max(_safe_int(merged.get("views"), 0), entry["views"])

    samples = list(merged.get("samples") or [])
    if samples and samples[-1].get("ts") == now_iso:
        samples[-1] = {"ts": now_iso, "views": entry["views"]}
    else:
        samples.append({"ts": now_iso, "views": entry["views"]})
    merged["samples"] = samples
    return _normalize_video_record(merged)


def poll_channels_rss(
    channels: list[dict[str, Any]],
    *,
    state: dict[str, Any] | None = None,
    db_path: Path | None = None,
    now: datetime | None = None,
    retention_days: int = SAMPLE_RETENTION_DAYS,
    timeout: float = 15.0,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Poll YouTube Atom RSS feeds across channels, recording view samples in JSON state or SQLite."""
    now_utc = _normalize_now(now)
    now_iso = _format_iso_utc(now_utc)
    cutoff_dt = now_utc - timedelta(days=max(1, int(retention_days)))

    working_videos: dict[str, dict[str, Any]] = {}
    cached_channels: dict[str, str] = {}
    if db_path is not None:
        db_file = Path(db_path)
        db_file.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db_file), timeout=30.0)
        try:
            working_videos = _load_sqlite_videos(conn)
            cached_channels = _load_sqlite_channels(conn)
        finally:
            conn.close()
    elif isinstance(state, dict):
        cached_channels = _extract_channels_map(state.get("channels"))
        working_videos = _extract_videos_map(state.get("videos"))

    for ch in channels:
        if not isinstance(ch, dict):
            continue
        hk = _normalize_handle_key(str(ch.get("handle") or ""))
        cid = str(ch.get("channel_id") or "").strip()
        if hk and cid:
            cached_channels[hk] = cid

    session = _resolve_funnel_attr("get_thread_session", get_thread_session, _ORIG_GET_THREAD_SESSION)()
    headers = {"User-Agent": DEFAULT_BROWSER_UA, "Accept-Language": "en-US,en;q=0.9"}

    channels_polled = 0
    channels_skipped_no_id = 0
    channels_failed = 0
    skipped_handles: list[str] = []
    failed_channels: list[dict[str, str]] = []
    entries_parsed = 0
    samples_recorded = 0

    for ch in channels:
        if not isinstance(ch, dict):
            continue
        cid = str(ch.get("channel_id") or "").strip()
        handle = _strip_at(str(ch.get("handle") or ""))
        name = str(ch.get("name") or handle or cid).strip()

        if not cid:
            channels_skipped_no_id += 1
            if handle:
                skipped_handles.append(handle)
            continue

        rss_url = YOUTUBE_ATOM_RSS_URL.format(channel_id=cid)
        try:
            resp = session.get(rss_url, headers=headers, timeout=timeout)
            status = getattr(resp, "status_code", 0)
            if status != 200:
                channels_failed += 1
                failed_channels.append({"handle": handle, "error": f"HTTP {status}"})
                continue
            parsed_entries = _parse_rss_entries(
                getattr(resp, "text", "") or "",
                channel_id=cid,
                channel_handle=handle,
                channel_name=name,
            )
        except Exception as exc:
            channels_failed += 1
            failed_channels.append({"handle": handle, "error": redact_secrets(str(exc))})
            continue

        channels_polled += 1
        entries_parsed += len(parsed_entries)
        for entry in parsed_entries:
            vid = entry["video_id"]
            working_videos[vid] = _merge_rss_entry(working_videos.get(vid), entry, now_iso=now_iso)
            samples_recorded += 1

    # Prune samples older than retention_days and drop videos with zero remaining samples
    retained_videos: dict[str, dict[str, Any]] = {}
    samples_pruned = 0
    videos_pruned = 0

    for vid, rec in working_videos.items():
        kept_samples: list[dict[str, Any]] = []
        for s in rec.get("samples") or []:
            s_dt = _parse_iso_datetime(s.get("ts"))
            if s_dt is None or s_dt < cutoff_dt:
                samples_pruned += 1
                continue
            kept_samples.append({"ts": _format_iso_utc(s_dt), "views": _safe_int(s.get("views"), 0)})

        if not kept_samples:
            videos_pruned += 1
            continue

        updated = dict(rec)
        updated["samples"] = kept_samples
        updated["true_velocity"] = compute_true_velocity(kept_samples)
        retained_videos[vid] = updated

    if db_path is not None:
        conn = sqlite3.connect(str(db_path), timeout=30.0)
        try:
            _save_sqlite_videos(conn, retained_videos, now_iso=now_iso, channels_map=cached_channels)
        finally:
            conn.close()

    videos_list = sorted(
        (copy.deepcopy(v) for v in retained_videos.values()),
        key=lambda v: (v.get("published_at") or "", v.get("video_id") or ""),
        reverse=True,
    )
    new_state: dict[str, Any] = {
        "version": 1,
        "updated_at": now_iso,
        "channels": cached_channels,
        "videos": retained_videos,
    }
    stats: dict[str, Any] = {
        "updated_at": now_iso,
        "channels_total": len(channels),
        "channels_polled": channels_polled,
        "channels_skipped_no_id": channels_skipped_no_id,
        "skipped_handles": skipped_handles,
        "channels_failed": channels_failed,
        "failed_channels": failed_channels,
        "entries_parsed": entries_parsed,
        "samples_recorded": samples_recorded,
        "samples_pruned": samples_pruned,
        "videos_pruned": videos_pruned,
        "videos_count": len(videos_list),
        "videos": videos_list,
    }
    return new_state, stats


def _merge_api_item(record: dict[str, Any], item: dict[str, Any]) -> None:
    snippet = item.get("snippet") if isinstance(item.get("snippet"), dict) else {}
    content_details = item.get("contentDetails") if isinstance(item.get("contentDetails"), dict) else {}
    statistics_obj = item.get("statistics") if isinstance(item.get("statistics"), dict) else {}

    if snippet.get("title"):
        record["title"] = str(snippet["title"]).strip()
    if snippet.get("channelId"):
        record["channel_id"] = str(snippet["channelId"]).strip()
    if snippet.get("channelTitle"):
        record["channel_name"] = str(snippet["channelTitle"]).strip()
    if snippet.get("publishedAt"):
        pub_dt = _parse_iso_datetime(snippet["publishedAt"])
        if pub_dt is not None:
            record["published_at"] = _format_iso_utc(pub_dt)

    if isinstance(snippet.get("description"), str) and (snippet["description"] or not record.get("description")):
        record["description"] = snippet["description"]
    if isinstance(snippet.get("tags"), list):
        record["tags"] = [str(t).strip() for t in snippet["tags"] if str(t).strip()]

    dur_sec = parse_iso8601_duration(str(content_details.get("duration") or ""))
    if dur_sec > 0:
        record["duration_seconds"] = dur_sec

    api_views = _safe_int_opt(statistics_obj.get("viewCount"))
    if api_views is not None:
        record["views"] = max(0, api_views)
    if "likeCount" in statistics_obj:
        record["likes"] = _safe_int_opt(statistics_obj.get("likeCount"))
    if "commentCount" in statistics_obj:
        record["comments"] = _safe_int_opt(statistics_obj.get("commentCount"))

    parsed_chapters = parse_chapters_from_description(
        record.get("description", ""),
        record.get("duration_seconds") or None,
    )
    if parsed_chapters:
        record["chapters"] = parsed_chapters


def _merge_watch_item(record: dict[str, Any], meta: dict[str, Any]) -> None:
    if meta.get("throttled"):
        return
    if meta.get("title"):
        record["title"] = str(meta["title"]).strip()
    if meta.get("channel") and not record.get("channel_name"):
        record["channel_name"] = str(meta["channel"]).strip()
    dur_sec = _safe_int(meta.get("duration_seconds"), 0)
    if dur_sec > 0:
        record["duration_seconds"] = dur_sec
    desc = str(meta.get("description") or "")
    if desc and len(desc) >= len(str(record.get("description") or "")):
        record["description"] = desc
    watch_views = _safe_int(meta.get("view_count"), 0)
    if watch_views > 0:
        record["views"] = max(_safe_int(record.get("views"), 0), watch_views)
    if meta.get("like_count") is not None:
        record["likes"] = _safe_int_opt(meta.get("like_count"))
    if isinstance(meta.get("chapters"), list) and meta["chapters"]:
        record["chapters"] = list(meta["chapters"])
    elif record.get("description"):
        parsed = parse_chapters_from_description(record["description"], record.get("duration_seconds") or None)
        if parsed:
            record["chapters"] = parsed


def enrich_videos_metadata(
    videos: list[dict[str, Any]],
    *,
    api_key: str = "",
    allow_watch_fallback: bool = True,
    max_watch_fetches: int = 40,
    watch_delay: tuple[float, float] = (3.0, 5.0),
    timeout: float = 15.0,
) -> list[dict[str, Any]]:
    """Enrich videos via 1-unit YouTube Data API v3 batches (50 IDs/call) or polite watch-page fallback."""
    if not videos:
        return []

    records = [_normalize_video_record(copy.deepcopy(v)) for v in videos if isinstance(v, dict)]
    by_id: dict[str, list[dict[str, Any]]] = {}
    ordered_ids: list[str] = []
    for rec in records:
        vid = rec["video_id"]
        if not vid:
            continue
        if vid not in by_id:
            ordered_ids.append(vid)
        by_id.setdefault(vid, []).append(rec)

    clean_key = (api_key or "").strip()
    api_enriched_ids: set[str] = set()

    if clean_key and ordered_ids:
        session = _resolve_funnel_attr("get_thread_session", get_thread_session, _ORIG_GET_THREAD_SESSION)()
        headers = {"User-Agent": DEFAULT_BROWSER_UA, "Accept-Language": "en-US,en;q=0.9"}
        for start in range(0, len(ordered_ids), YOUTUBE_API_BATCH_SIZE):
            batch_ids = ordered_ids[start : start + YOUTUBE_API_BATCH_SIZE]
            try:
                resp = session.get(
                    YOUTUBE_VIDEOS_API_URL,
                    params={
                        "part": "snippet,contentDetails,statistics",
                        "id": ",".join(batch_ids),
                        "key": clean_key,
                    },
                    headers=headers,
                    timeout=timeout,
                )
            except Exception:
                continue

            if getattr(resp, "status_code", 0) != 200:
                continue
            try:
                payload = resp.json()
            except Exception:
                continue

            for item in payload.get("items") or []:
                if not isinstance(item, dict):
                    continue
                item_id = str(item.get("id") or "").strip()
                if not item_id or item_id not in by_id:
                    continue
                for rec in by_id[item_id]:
                    _merge_api_item(rec, item)
                api_enriched_ids.add(item_id)

    if allow_watch_fallback and max_watch_fetches > 0:
        fallback_ids = [
            vid
            for vid in ordered_ids
            if vid not in api_enriched_ids
            and any(_safe_int(r.get("duration_seconds"), 0) <= 0 for r in by_id[vid])
        ][: max(0, int(max_watch_fetches))]

        watch_fetcher = _resolve_funnel_attr("fetch_watch_metadata", fetch_watch_metadata, _ORIG_FETCH_WATCH_METADATA)
        throttle_streak = 0
        min_delay, max_delay = min(watch_delay), max(watch_delay)
        for idx, vid in enumerate(fallback_ids):
            if idx > 0 and max_delay > 0:
                time.sleep(random.uniform(max(0.0, min_delay), max_delay))
            meta = watch_fetcher(vid, timeout=timeout)
            if meta.get("throttled"):
                throttle_streak += 1
                if throttle_streak >= WATCH_FALLBACK_THROTTLE_STREAK_LIMIT:
                    break
                continue
            throttle_streak = 0
            for rec in by_id[vid]:
                _merge_watch_item(rec, meta)

    return [_normalize_video_record(rec) for rec in records]
