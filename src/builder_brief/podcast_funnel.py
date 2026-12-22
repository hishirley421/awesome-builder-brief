"""YouTube RSS sampler, 1-unit Data API batch enricher, 3-stage pre-transcript funnel, and Step-1 transcript budgeting."""

from __future__ import annotations

import copy
import inspect
import json
import math
import random
import re
import sqlite3
import statistics
import time
import unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

from builder_brief.io_utils import (
    DEFAULT_BROWSER_UA,
    DEFAULT_LOCAL_RETENTION_DAYS,
    get_thread_session,
    parallel_map,
    prune_transcript_cache,
    redact_secrets,
    tz_now,
)
from builder_brief.youtube_transcript import (
    TranscriptError,
    build_chapter_buckets,
    extract_video_id,
    fetch_transcript,
    fetch_watch_metadata,
    parse_chapters_from_description,
)

PODCAST_PER_CHANNEL_CAP = 5
STEP1_TOTAL_CHAR_BUDGET = 120_000
STEP1_TRANSCRIPT_MAX_WORKERS = 3

QUALITY_FLOOR = 0.75
SAMPLE_RETENTION_DAYS = 45
MATURE_AGE_DAYS = 21.0
MIN_MATURE_VIDEOS = 3
MIN_EXTRAPOLATE_AGE_DAYS = 0.5
MIN_VELOCITY_DELTA_HOURS = 1.0
MIN_GLOBAL_DURATION_SECONDS = 180
PODCAST_DURATION_FLOOR_SECONDS = 900
VENDOR_DURATION_FLOOR_SECONDS = 600
WATCH_FALLBACK_THROTTLE_STREAK_LIMIT = 3

YOUTUBE_ATOM_RSS_URL = "https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
YOUTUBE_VIDEOS_API_URL = "https://www.googleapis.com/youtube/v3/videos"
YOUTUBE_API_BATCH_SIZE = 50

RARE_CHANNEL_HANDLES = frozenset({"andrejkarpathy", "welchlabs", "dwarkeshpatel", "semianalysis"})

_ATOM_NS = {"atom": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015", "media": "http://search.yahoo.com/mrss/"}

_ISO8601_DURATION_RE = re.compile(
    r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$",
    re.IGNORECASE,
)
_HANDLE_CLEAN_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_CHANNEL_URL_HANDLE_RE = re.compile(r"youtube\.com/@([A-Za-z0-9._-]+)", re.IGNORECASE)
_URL_STRIP_RE = re.compile(r"https?://\S+", re.IGNORECASE)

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

_STRONG_AI_RE = re.compile(
    r"\b(?:ai|a\.i\.|llm|llms|large language model(?:s)?|foundation model(?:s)?|frontier model(?:s)?|"
    r"generative ai|genai|gpt-?\d*(?:\.\d+)?|claude(?:\s+code)?|gemini|llama|mistral|deepseek|qwen|"
    r"openai|anthropic|deepmind|neural net(?:work)?s?|transformer(?:s)?|diffusion|multimodal|"
    r"machine learning|deep learning|reinforcement learning|rlhf|post-training|pre-training|"
    r"fine-?tun(?:e|ing)|rag|retrieval[- ]augmented|embedding(?:s)?|vector database(?:s)?|"
    r"ai agent(?:s)?|coding agent(?:s)?|agentic|mcp|model context protocol|inference|vllm|"
    r"cuda|tpu|gpu(?:s)?|(?:llm|model|agent|ai)\s+eval(?:s|uation(?:s)?)?|eval\s+(?:harness(?:es)?|benchmark(?:s)?|suite(?:s)?)|"
    r"synthetic data|mechanistic interpretability|(?:ai|model|llm|rlhf|safety)\s+alignment|"
    r"alignment\s+(?:research|science|faking|tax)|reasoning model(?:s)?|cursor|devin|copilot|vibe coding|"
    r"neural|tokenization|(?:context|input|output|reasoning|thinking|llm|model)\s+token(?:s)?|"
    r"token\s+(?:window|limit|budget|throughput|generation|prediction|efficiency|pricing)|"
    r"kv[- ]cache|speculative decoding|quantization|fp8|fp4)\b",
    re.IGNORECASE,
)

_BUILDER_ARCH_RE = re.compile(
    r"\b(?:engineering architecture|system(?:s)? design|distributed system(?:s)?|database internals|"
    r"compiler(?:s)?|kernel(?:s)?|gpu cluster(?:s)?|training data|compute cluster(?:s)?|"
    r"developer tool(?:s)?|devtools|open[- ]source|infrastructure|observability|latency|"
    r"throughput|scaling law(?:s)?|tech stack|staff engineer|principal engineer|"
    r"product engineering|ai product|production agent(?:s)?|software engineering|"
    r"robotics|humanoid|autonomous|semiconductor(?:s)?|chip(?:s)?|datacenter(?:s)?|"
    r"data center(?:s)?|silicon|foundry)\b",
    re.IGNORECASE,
)

_LIGHT_AI_RE = re.compile(
    r"(?:"
    + _STRONG_AI_RE.pattern
    + r"|"
    + _BUILDER_ARCH_RE.pattern
    + r"|\b(?:agent(?:s)?|software|developer(?:s)?|coding|programming|cloud|api(?:s)?|startup(?:s)?\s+(?:engineering|stack|infra))\b)",
    re.IGNORECASE,
)

_A16Z_EXCLUDE_RE = re.compile(
    r"\b(?:crypto|cryptocurrency|web3|blockchain|bitcoin|btc|ethereum|eth|solana|defi|"
    r"nft(?:s)?|tokenomics|stablecoin(?:s)?|dao|memecoin(?:s)?|macroeconomics|"
    r"interest rate(?:s)?|fed rate|housing market|consumer packaged goods)\b",
    re.IGNORECASE,
)

_LEX_EXCLUDE_RE = re.compile(
    r"\b(?:ufc|mma|jiu-jitsu|bjj|boxing|wrestling|cage fight(?:er|ing)?|octagon|"
    r"prime minister|presidential election|geopolitics|israel|gaza|ukraine|russia|"
    r"middle east|roman empire|world war|ancient history|conspiracy|ufo(?:s)?|aliens|"
    r"comedy tour|stand-up)\b",
    re.IGNORECASE,
)

_RYAN_EXCLUDE_RE = re.compile(
    r"\b(?:total comp(?:ensation)?|compensation|salary negotiation|negotiate\b.{0,20}\bsalary|"
    r"job offer|promotion(?:s)?|promo packet|staff promo|career ladder|career advice|"
    r"career alignment|performance evaluation|performance review|pip|leetcode|"
    r"system design interview|behavioral interview|coding interview|interview prep|"
    r"resume review|mock interview|job hunt|layoff(?:s)?)\b",
    re.IGNORECASE,
)

_VENDOR_INCLUDE_RE = re.compile(
    r"\b(?:interrupt|interview|how\b.{1,45}\bbuilt|architecture|in production|case study|fireside)\b",
    re.IGNORECASE,
)

_VENDOR_CONF_INTERVIEW_RE = re.compile(
    r"\b(?:interrupt|interview|how\b.{1,45}\bbuilt|in production|case study|fireside)\b",
    re.IGNORECASE,
)

_VENDOR_HARD_PROMO_RE = re.compile(
    r"\b(?:introducing langchain|changelog|release notes|new feature(?:s)?|product demo)\b",
    re.IGNORECASE,
)

_VENDOR_TITLE_PROMO_RE = re.compile(
    r"\b(?:quickstart|tutorial|getting started|crash course|how to use langchain)\b",
    re.IGNORECASE,
)

_VENDOR_VERSION_RE = re.compile(r"\bv[01]\.\d*", re.IGNORECASE)

_VENDOR_FOOTER_PROMO_RE = re.compile(
    r"(?:" + _VENDOR_TITLE_PROMO_RE.pattern + r"|" + _VENDOR_VERSION_RE.pattern + r")",
    re.IGNORECASE,
)


def _strip_at(handle: str) -> str:
    return (handle or "").strip().lstrip("@").strip()


def _normalize_handle_key(handle: str) -> str:
    return _strip_at(handle).lower()


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        if value is None or value == "":
            return default
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _safe_int_opt(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def _parse_iso_datetime(raw: Any) -> datetime | None:
    if isinstance(raw, datetime):
        return raw.astimezone(timezone.utc) if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    iso_candidate = cleaned[:-1] + "+00:00" if cleaned.endswith(("Z", "z")) else cleaned
    try:
        dt = datetime.fromisoformat(iso_candidate)
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(cleaned)
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _format_iso_utc(dt: datetime) -> str:
    utc_dt = dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return utc_dt.isoformat().replace("+00:00", "Z")


def _normalize_now(now: datetime | None) -> datetime:
    if now is None:
        return tz_now("UTC").astimezone(timezone.utc)
    return now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc)


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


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

    session = get_thread_session()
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


def _normalize_samples(raw_samples: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_samples, list):
        return []
    by_ts: dict[str, tuple[datetime, int]] = {}
    for item in raw_samples:
        if not isinstance(item, dict):
            continue
        dt = _parse_iso_datetime(item.get("ts"))
        if dt is None:
            continue
        ts_iso = _format_iso_utc(dt)
        views = max(0, _safe_int(item.get("views"), 0))
        by_ts[ts_iso] = (dt, views)
    ordered = sorted(by_ts.items(), key=lambda kv: kv[1][0])
    return [{"ts": ts_iso, "views": views} for ts_iso, (_dt, views) in ordered]


def compute_true_velocity(samples: list[dict[str, Any]]) -> float | None:
    """Compute recent view velocity (views/day) from >= 2 time-separated samples."""
    parsed: list[tuple[datetime, int]] = []
    for s in samples:
        if not isinstance(s, dict):
            continue
        dt = _parse_iso_datetime(s.get("ts"))
        if dt is None:
            continue
        parsed.append((dt, max(0, _safe_int(s.get("views"), 0))))
    if len(parsed) < 2:
        return None

    parsed.sort(key=lambda pair: pair[0])
    latest_dt, latest_views = parsed[-1]

    # Prefer the earliest sample within the trailing 7 days to reflect current momentum,
    # falling back to the earliest overall sample when samples are farther apart.
    recent_cutoff = latest_dt - timedelta(days=7)
    recent_points = [pair for pair in parsed if pair[0] >= recent_cutoff]
    anchor_dt, anchor_views = recent_points[0] if len(recent_points) >= 2 else parsed[0]

    delta_hours = (latest_dt - anchor_dt).total_seconds() / 3600.0
    if delta_hours < MIN_VELOCITY_DELTA_HOURS:
        anchor_dt, anchor_views = parsed[0]
        delta_hours = (latest_dt - anchor_dt).total_seconds() / 3600.0
        if delta_hours < MIN_VELOCITY_DELTA_HOURS:
            return None

    delta_days = delta_hours / 24.0
    return round(max(0.0, float(latest_views - anchor_views)) / delta_days, 2)


def _normalize_video_record(raw: dict[str, Any]) -> dict[str, Any]:
    vid = str(raw.get("video_id") or "").strip()
    if not vid:
        vid = extract_video_id(str(raw.get("url") or "")) or ""

    pub_dt = _parse_iso_datetime(raw.get("published_at"))
    pub_iso = _format_iso_utc(pub_dt) if pub_dt is not None else str(raw.get("published_at") or "").strip()

    duration_seconds = max(0, _safe_int(raw.get("duration_seconds"), 0))
    description = str(raw.get("description") or "")
    raw_chapters = raw.get("chapters")
    if isinstance(raw_chapters, list) and raw_chapters:
        chapters = list(raw_chapters)
    else:
        chapters = parse_chapters_from_description(description, duration_seconds or None)

    raw_tags = raw.get("tags")
    tags = [str(t).strip() for t in raw_tags if str(t).strip()] if isinstance(raw_tags, list) else []

    samples = _normalize_samples(raw.get("samples"))
    true_velocity = compute_true_velocity(samples)
    if true_velocity is None and raw.get("true_velocity") is not None:
        tv = _safe_float(raw.get("true_velocity"), -1.0)
        if tv >= 0.0:
            true_velocity = round(tv, 2)

    url = str(raw.get("url") or "").strip()
    if not url and vid:
        url = f"https://www.youtube.com/watch?v={vid}"

    out: dict[str, Any] = {
        "video_id": vid,
        "channel_id": str(raw.get("channel_id") or "").strip(),
        "channel_handle": _strip_at(str(raw.get("channel_handle") or "")),
        "channel_name": str(raw.get("channel_name") or "").strip(),
        "title": str(raw.get("title") or "").strip(),
        "url": url,
        "published_at": pub_iso,
        "duration_seconds": duration_seconds,
        "views": max(0, _safe_int(raw.get("views"), 0)),
        "likes": _safe_int_opt(raw.get("likes")),
        "comments": _safe_int_opt(raw.get("comments")),
        "description": description,
        "tags": tags,
        "chapters": chapters,
        "samples": samples,
        "true_velocity": true_velocity,
    }
    if raw.get("channel_baseline") is not None:
        out["channel_baseline"] = _safe_float(raw.get("channel_baseline"), 0.0)
    return out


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


def _ensure_sqlite_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS videos (
            video_id TEXT PRIMARY KEY,
            channel_id TEXT NOT NULL DEFAULT '',
            channel_handle TEXT NOT NULL DEFAULT '',
            channel_name TEXT NOT NULL DEFAULT '',
            title TEXT NOT NULL DEFAULT '',
            url TEXT NOT NULL DEFAULT '',
            published_at TEXT NOT NULL DEFAULT '',
            duration_seconds INTEGER NOT NULL DEFAULT 0,
            views INTEGER NOT NULL DEFAULT 0,
            likes INTEGER,
            comments INTEGER,
            description TEXT NOT NULL DEFAULT '',
            tags_json TEXT NOT NULL DEFAULT '[]',
            chapters_json TEXT NOT NULL DEFAULT '[]',
            last_seen_at TEXT NOT NULL DEFAULT ''
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS samples (
            video_id TEXT NOT NULL,
            ts TEXT NOT NULL,
            views INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (video_id, ts)
        )
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_samples_ts ON samples(ts)")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS channels (
            handle_key TEXT PRIMARY KEY,
            handle TEXT NOT NULL DEFAULT '',
            channel_id TEXT NOT NULL DEFAULT '',
            name TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT ''
        )
        """
    )


def _load_sqlite_channels(conn: sqlite3.Connection) -> dict[str, str]:
    _ensure_sqlite_schema(conn)
    channels: dict[str, str] = {}
    for handle_key, channel_id in conn.execute("SELECT handle_key, channel_id FROM channels"):
        hk = _normalize_handle_key(str(handle_key or ""))
        cid = str(channel_id or "").strip()
        if hk and cid:
            channels[hk] = cid
    return channels


def _save_sqlite_channels(
    conn: sqlite3.Connection,
    channels_map: dict[str, str],
    *,
    now_iso: str,
) -> None:
    _ensure_sqlite_schema(conn)
    for handle_key, channel_id in channels_map.items():
        hk = _normalize_handle_key(handle_key)
        cid = str(channel_id or "").strip()
        if not hk or not cid:
            continue
        conn.execute(
            """
            INSERT INTO channels (handle_key, handle, channel_id, name, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(handle_key) DO UPDATE SET
                channel_id = excluded.channel_id,
                updated_at = excluded.updated_at
            """,
            (hk, hk, cid, "", now_iso),
        )


def _extract_channels_map(raw_channels: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    if isinstance(raw_channels, dict):
        for k, v in raw_channels.items():
            hk = _normalize_handle_key(str(k or ""))
            cid = str((v.get("channel_id") if isinstance(v, dict) else v) or "").strip()
            if hk and cid:
                out[hk] = cid
    elif isinstance(raw_channels, list):
        for ch in raw_channels:
            if not isinstance(ch, dict):
                continue
            hk = _normalize_handle_key(str(ch.get("handle") or ch.get("channel_handle") or ""))
            cid = str(ch.get("channel_id") or "").strip()
            if hk and cid:
                out[hk] = cid
    return out


def _extract_videos_map(raw_videos: Any) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if isinstance(raw_videos, dict):
        for vid, vdict in raw_videos.items():
            if isinstance(vdict, dict):
                norm = _normalize_video_record(vdict)
                key = norm["video_id"] or str(vid)
                if key:
                    norm["video_id"] = key
                    out[key] = norm
    elif isinstance(raw_videos, list):
        for vdict in raw_videos:
            if isinstance(vdict, dict):
                norm = _normalize_video_record(vdict)
                if norm["video_id"]:
                    out[norm["video_id"]] = norm
    return out


def _load_sqlite_videos(conn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    _ensure_sqlite_schema(conn)
    videos: dict[str, dict[str, Any]] = {}
    samples_by_vid: dict[str, list[dict[str, Any]]] = {}

    for vid, ts, views in conn.execute("SELECT video_id, ts, views FROM samples ORDER BY ts ASC"):
        samples_by_vid.setdefault(str(vid), []).append({"ts": str(ts), "views": _safe_int(views, 0)})

    rows = conn.execute(
        """
        SELECT video_id, channel_id, channel_handle, channel_name, title, url,
               published_at, duration_seconds, views, likes, comments,
               description, tags_json, chapters_json
        FROM videos
        """
    )
    for row in rows:
        vid = str(row[0])
        try:
            tags = json.loads(row[12] or "[]")
        except ValueError:
            tags = []
        try:
            chapters = json.loads(row[13] or "[]")
        except ValueError:
            chapters = []
        videos[vid] = _normalize_video_record(
            {
                "video_id": vid,
                "channel_id": row[1],
                "channel_handle": row[2],
                "channel_name": row[3],
                "title": row[4],
                "url": row[5],
                "published_at": row[6],
                "duration_seconds": row[7],
                "views": row[8],
                "likes": row[9],
                "comments": row[10],
                "description": row[11],
                "tags": tags,
                "chapters": chapters,
                "samples": samples_by_vid.get(vid, []),
            }
        )
    return videos


def _save_sqlite_videos(
    conn: sqlite3.Connection,
    videos: dict[str, dict[str, Any]],
    *,
    now_iso: str,
    channels_map: dict[str, str] | None = None,
) -> None:
    _ensure_sqlite_schema(conn)
    with conn:
        conn.execute("DELETE FROM samples")
        conn.execute("DELETE FROM videos")
        for vid, rec in videos.items():
            conn.execute(
                """
                INSERT INTO videos (
                    video_id, channel_id, channel_handle, channel_name, title, url,
                    published_at, duration_seconds, views, likes, comments,
                    description, tags_json, chapters_json, last_seen_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    vid,
                    rec["channel_id"],
                    rec["channel_handle"],
                    rec["channel_name"],
                    rec["title"],
                    rec["url"],
                    rec["published_at"],
                    _safe_int(rec.get("duration_seconds"), 0),
                    _safe_int(rec.get("views"), 0),
                    rec.get("likes"),
                    rec.get("comments"),
                    rec.get("description", ""),
                    json.dumps(rec.get("tags") or [], ensure_ascii=False),
                    json.dumps(rec.get("chapters") or [], ensure_ascii=False),
                    now_iso,
                ),
            )
            for s in rec.get("samples") or []:
                conn.execute(
                    "INSERT OR REPLACE INTO samples (video_id, ts, views) VALUES (?, ?, ?)",
                    (vid, s["ts"], _safe_int(s.get("views"), 0)),
                )
        if channels_map:
            _save_sqlite_channels(conn, channels_map, now_iso=now_iso)


def load_podcast_state(
    db_path: Path | None = None,
    *,
    state: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Load persisted podcast videos and resolved channel IDs from SQLite or an in-memory state dict."""
    if db_path is not None:
        db_file = Path(db_path)
        if not db_file.is_file():
            return {"version": 1, "updated_at": "", "channels": {}, "videos": {}}
        conn = sqlite3.connect(str(db_file), timeout=30.0)
        try:
            videos = _load_sqlite_videos(conn)
            channels = _load_sqlite_channels(conn)
        finally:
            conn.close()
        return {"version": 1, "updated_at": "", "channels": channels, "videos": videos}

    if isinstance(state, dict):
        return {
            "version": int(state.get("version") or 1),
            "updated_at": str(state.get("updated_at") or ""),
            "channels": _extract_channels_map(state.get("channels")),
            "videos": _extract_videos_map(state.get("videos")),
        }

    return {"version": 1, "updated_at": "", "channels": {}, "videos": {}}


def save_podcast_state(
    state: dict[str, Any],
    *,
    db_path: Path | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Persist normalized podcast videos and resolved channel IDs back to SQLite (podcast_radar.db)."""
    now_utc = _normalize_now(now)
    now_iso = _format_iso_utc(now_utc)
    normalized_videos = _extract_videos_map(state.get("videos") if isinstance(state, dict) else {})
    channels_map = _extract_channels_map(state.get("channels") if isinstance(state, dict) else {})

    if db_path is not None:
        db_file = Path(db_path)
        db_file.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(db_file), timeout=30.0)
        try:
            existing_channels = _load_sqlite_channels(conn)
            merged_channels = {**existing_channels, **channels_map}
            _save_sqlite_videos(conn, normalized_videos, now_iso=now_iso, channels_map=merged_channels)
            channels_map = merged_channels
        finally:
            conn.close()

    return {
        "version": 1,
        "updated_at": now_iso,
        "channels": channels_map,
        "videos": normalized_videos,
    }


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

    session = get_thread_session()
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
        session = get_thread_session()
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

        throttle_streak = 0
        min_delay, max_delay = min(watch_delay), max(watch_delay)
        for idx, vid in enumerate(fallback_ids):
            if idx > 0 and max_delay > 0:
                time.sleep(random.uniform(max(0.0, min_delay), max_delay))
            meta = fetch_watch_metadata(vid, timeout=timeout)
            if meta.get("throttled"):
                throttle_streak += 1
                if throttle_streak >= WATCH_FALLBACK_THROTTLE_STREAK_LIMIT:
                    break
                continue
            throttle_streak = 0
            for rec in by_id[vid]:
                _merge_watch_item(rec, meta)

    return [_normalize_video_record(rec) for rec in records]


def maturity(age_days: float) -> float:
    """Monotonic view-accumulation maturity curve (~0.24 at 0.1d up to 1.0 at >= 21d)."""
    a = max(0.0, float(age_days))
    if a >= MATURE_AGE_DAYS:
        return 1.0
    return 0.22 + 0.78 * (math.log1p(a) / math.log1p(MATURE_AGE_DAYS))


def compute_channel_baseline(
    channel_videos: list[dict[str, Any]],
    *,
    now: datetime,
    exclude_video_id: str | None = None,
) -> tuple[float | None, int]:
    """Compute mature (>=21d) median baseline views or maturity-extrapolated cold-start baseline."""
    now_utc = _normalize_now(now)
    mature_views: list[float] = []
    extrapolated_views: list[float] = []

    for v in channel_videos:
        if not isinstance(v, dict):
            continue
        vid = str(v.get("video_id") or "").strip()
        if exclude_video_id and vid == exclude_video_id:
            continue

        # Exclude YouTube Shorts from channel podcast/talk baselines
        dur = _safe_int(v.get("duration_seconds"), 0)
        url = str(v.get("url") or "").lower()
        if (0 < dur < MIN_GLOBAL_DURATION_SECONDS) or "/shorts/" in url:
            continue

        views = _safe_int(v.get("views"), 0)
        if views <= 0:
            continue

        pub_dt = _parse_iso_datetime(v.get("published_at"))
        if pub_dt is None:
            continue
        age_days = (now_utc - pub_dt).total_seconds() / 86400.0
        if age_days < 0:
            continue

        if age_days >= MATURE_AGE_DAYS:
            mature_views.append(float(views))
        if age_days >= MIN_EXTRAPOLATE_AGE_DAYS:
            extrapolated_views.append(float(views) / maturity(age_days))

    mature_count = len(mature_views)
    if mature_count >= MIN_MATURE_VIDEOS:
        return float(statistics.median(mature_views)), mature_count
    if extrapolated_views:
        return float(statistics.median(extrapolated_views)), mature_count
    return None, mature_count


def _compile_guest_patterns(
    guest_watchlist: list[str],
) -> list[tuple[str, re.Pattern[str], re.Pattern[str]]]:
    compiled: list[tuple[str, re.Pattern[str], re.Pattern[str]]] = []
    seen_folded: set[str] = set()
    for guest in guest_watchlist or []:
        clean_guest = str(guest or "").strip()
        if not clean_guest:
            continue
        folded_guest = _strip_accents(clean_guest)
        folded_key = folded_guest.lower()
        if folded_key in seen_folded:
            continue
        seen_folded.add(folded_key)
        compiled.append(
            (
                clean_guest,
                re.compile(rf"(?<!\w){re.escape(clean_guest)}(?!\w)", re.IGNORECASE),
                re.compile(rf"(?<!\w){re.escape(folded_guest)}(?!\w)", re.IGNORECASE),
            )
        )
    return compiled


def _match_guest_watchlist(
    title: str,
    description: str,
    guest_watchlist: list[str],
    *,
    compiled_patterns: list[tuple[str, re.Pattern[str], re.Pattern[str]]] | None = None,
) -> list[str]:
    patterns = compiled_patterns if compiled_patterns is not None else _compile_guest_patterns(guest_watchlist)
    if not patterns:
        return []
    combined_raw = f"{title}\n{description}"
    combined_folded = _strip_accents(combined_raw)
    return [
        clean_guest
        for clean_guest, pattern_raw, pattern_folded in patterns
        if pattern_raw.search(combined_raw) or pattern_folded.search(combined_folded)
    ]


def _duration_floor_for_category(category: str) -> int:
    cat = (category or "podcast").strip().lower()
    if cat == "talk":
        return MIN_GLOBAL_DURATION_SECONDS
    if cat == "vendor_filtered":
        return VENDOR_DURATION_FLOOR_SECONDS
    return PODCAST_DURATION_FLOOR_SECONDS


def _passes_topic_filter(
    video: dict[str, Any],
    channel_cfg: dict[str, Any],
    *,
    guest_match: bool,
) -> bool:
    category = str(channel_cfg.get("category") or "podcast").strip().lower()
    handle_lower = _normalize_handle_key(str(channel_cfg.get("handle") or video.get("channel_handle") or ""))

    title = str(video.get("title") or "")
    description = str(video.get("description") or "")
    tags_text = " ".join(str(t) for t in (video.get("tags") or []))
    desc_no_urls = _URL_STRIP_RE.sub(" ", description)
    full_text = f"{title}\n{desc_no_urls}\n{tags_text}"

    if category == "talk":
        return True

    if category == "podcast":
        if not channel_cfg.get("light_ai_filter"):
            return True
        return guest_match or bool(_LIGHT_AI_RE.search(full_text))

    if category == "vendor_filtered":
        include_in_title = bool(_VENDOR_INCLUDE_RE.search(title))
        conf_interview_in_title = bool(_VENDOR_CONF_INTERVIEW_RE.search(title))
        include_anywhere = guest_match or include_in_title or bool(_VENDOR_INCLUDE_RE.search(full_text))

        if _VENDOR_HARD_PROMO_RE.search(title) or _VENDOR_TITLE_PROMO_RE.search(title):
            return False
        if _VENDOR_VERSION_RE.search(title) and not (guest_match or conf_interview_in_title):
            return False
        if not include_anywhere:
            return False

        body_or_tags_hard = bool(_VENDOR_HARD_PROMO_RE.search(desc_no_urls) or _VENDOR_HARD_PROMO_RE.search(tags_text))
        if body_or_tags_hard and not (guest_match or conf_interview_in_title):
            return False

        body_or_tags_footer = bool(_VENDOR_FOOTER_PROMO_RE.search(desc_no_urls) or _VENDOR_FOOTER_PROMO_RE.search(tags_text))
        if body_or_tags_footer and not (guest_match or include_in_title):
            return False

        return True

    if category == "mixed":
        strong_in_title = bool(_STRONG_AI_RE.search(title))
        strong_matches = _STRONG_AI_RE.findall(full_text)
        has_strong_ai = bool(strong_matches)
        has_builder_arch = bool(_BUILDER_ARCH_RE.search(full_text))

        exclude_re: re.Pattern[str] | None = None
        if handle_lower == "a16z":
            exclude_re = _A16Z_EXCLUDE_RE
            eligible_topic = guest_match or has_strong_ai
        elif handle_lower == "lexfridman":
            exclude_re = _LEX_EXCLUDE_RE
            eligible_topic = guest_match or has_strong_ai or has_builder_arch
        elif handle_lower == "ryanlpeterman":
            exclude_re = _RYAN_EXCLUDE_RE
            eligible_topic = guest_match or has_strong_ai or has_builder_arch
        else:
            eligible_topic = guest_match or has_strong_ai or has_builder_arch

        if not eligible_topic:
            return False

        if exclude_re is not None:
            excl_in_title = bool(exclude_re.search(title))
            excl_anywhere = excl_in_title or bool(exclude_re.search(desc_no_urls)) or bool(exclude_re.search(tags_text))
            if excl_in_title and not (strong_in_title or guest_match):
                return False
            if excl_anywhere and not (strong_in_title or guest_match or len({m.lower() for m in strong_matches}) >= 2):
                return False

        return True

    return True


def _resolve_channel_cfg(
    video: dict[str, Any],
    by_id: dict[str, dict[str, Any]],
    by_handle: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    cid = str(video.get("channel_id") or "").strip()
    handle_key = _normalize_handle_key(str(video.get("channel_handle") or ""))
    if cid and cid in by_id:
        return by_id[cid]
    if handle_key and handle_key in by_handle:
        return by_handle[handle_key]
    return None


def _compute_rel_adj(
    *,
    views: int,
    age_days: float,
    baseline: float | None,
    true_velocity: float | None,
) -> float:
    if baseline is None or baseline <= 0:
        return 1.0

    m = maturity(age_days)
    views_rel = (float(views) / float(baseline)) / m
    if true_velocity is not None:
        daily_baseline = float(baseline) / 7.0
        vel_rel = float(true_velocity) / daily_baseline if daily_baseline > 0 else views_rel
        raw_rel = 0.65 * views_rel + 0.35 * vel_rel
    else:
        raw_rel = views_rel

    raw_rel = max(0.0, raw_rel)
    if raw_rel <= 5.0:
        return raw_rel
    # Soft-compress runaway outliers while preserving monotonic ordering for true breakouts
    return min(12.0, 5.0 + 2.0 * math.log1p((raw_rel - 5.0) / 2.0))


def run_stage2_funnel(
    pool_videos: list[dict[str, Any]],
    *,
    channels: list[dict[str, Any]],
    guest_watchlist: list[str],
    days: int = 7,
    per_channel_cap: int = PODCAST_PER_CHANNEL_CAP,
    disabled_handles: set[str] | None = None,
    now: datetime | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Run deterministic Stage-2 hard gates, maturity-curved scoring, quality floor, and per-channel cap."""
    now_utc = _normalize_now(now)
    window_start = now_utc - timedelta(days=max(0.0, float(days)))
    window_end = now_utc + timedelta(minutes=15)

    disabled_keys = {_normalize_handle_key(h) for h in (disabled_handles or set()) if _normalize_handle_key(h)}
    compiled_guests = _compile_guest_patterns(guest_watchlist)

    by_id: dict[str, dict[str, Any]] = {}
    by_handle: dict[str, dict[str, Any]] = {}
    for ch in channels:
        if not isinstance(ch, dict):
            continue
        cid = str(ch.get("channel_id") or "").strip()
        hkey = _normalize_handle_key(str(ch.get("handle") or ""))
        if cid:
            by_id[cid] = ch
        if hkey:
            by_handle[hkey] = ch

    normalized_pool = [_normalize_video_record(copy.deepcopy(v)) for v in pool_videos if isinstance(v, dict)]

    # Group ALL pool history (including > days old) by resolved channel key so baseline calculation sees full history
    channel_history: dict[str, list[dict[str, Any]]] = {}
    resolved_pairs: list[tuple[dict[str, Any], dict[str, Any] | None, str]] = []
    for vid_rec in normalized_pool:
        cfg = _resolve_channel_cfg(vid_rec, by_id, by_handle)
        ch_key = ""
        if cfg is not None:
            ch_key = _normalize_handle_key(str(cfg.get("handle") or "")) or str(cfg.get("channel_id") or "").strip()
            if not vid_rec["channel_handle"] and cfg.get("handle"):
                vid_rec["channel_handle"] = _strip_at(str(cfg["handle"]))
            if not vid_rec["channel_name"] and cfg.get("name"):
                vid_rec["channel_name"] = str(cfg["name"])
        else:
            ch_key = _normalize_handle_key(vid_rec["channel_handle"]) or vid_rec["channel_id"]
        if ch_key:
            channel_history.setdefault(ch_key, []).append(vid_rec)
        resolved_pairs.append((vid_rec, cfg, ch_key))

    dropped_disabled = 0
    dropped_unconfigured = 0
    dropped_out_of_window = 0
    dropped_duration = 0
    dropped_topic_filter = 0
    dropped_quality_floor = 0
    candidates_in_window = 0

    candidates_by_channel: dict[str, list[dict[str, Any]]] = {}

    for vid_rec, cfg, ch_key in resolved_pairs:
        handle_key = _normalize_handle_key(vid_rec["channel_handle"]) or (
            _normalize_handle_key(str(cfg.get("handle") or "")) if cfg else ""
        )
        if handle_key and handle_key in disabled_keys:
            dropped_disabled += 1
            continue
        if cfg is None:
            dropped_unconfigured += 1
            continue

        pub_dt = _parse_iso_datetime(vid_rec.get("published_at"))
        if pub_dt is None or pub_dt < window_start or pub_dt > window_end:
            dropped_out_of_window += 1
            continue

        candidates_in_window += 1

        category = str(cfg.get("category") or "podcast").strip().lower()
        min_duration = _duration_floor_for_category(category)
        dur_sec = _safe_int(vid_rec.get("duration_seconds"), 0)
        if dur_sec < min_duration:
            dropped_duration += 1
            continue

        matched_guests = _match_guest_watchlist(
            vid_rec.get("title", ""),
            vid_rec.get("description", ""),
            guest_watchlist,
            compiled_patterns=compiled_guests,
        )
        guest_match = bool(matched_guests)

        if not _passes_topic_filter(vid_rec, cfg, guest_match=guest_match):
            dropped_topic_filter += 1
            continue

        hist = channel_history.get(ch_key, [])
        baseline, mature_count = compute_channel_baseline(
            hist,
            now=now_utc,
            exclude_video_id=vid_rec["video_id"] or None,
        )
        if baseline is None and _safe_float(vid_rec.get("channel_baseline"), 0.0) > 0:
            baseline = _safe_float(vid_rec.get("channel_baseline"), 0.0)

        age_days = max(0.0, (now_utc - pub_dt).total_seconds() / 86400.0)
        true_velocity = compute_true_velocity(vid_rec.get("samples") or [])
        if true_velocity is None and vid_rec.get("true_velocity") is not None:
            tv = _safe_float(vid_rec.get("true_velocity"), -1.0)
            if tv >= 0.0:
                true_velocity = round(tv, 2)

        views = max(0, _safe_int(vid_rec.get("views"), 0))
        rel_adj = _compute_rel_adj(
            views=views,
            age_days=age_days,
            baseline=baseline,
            true_velocity=true_velocity,
        )

        likes = vid_rec.get("likes")
        comments = vid_rec.get("comments")
        if likes is not None or comments is not None:
            likes_val = max(0, _safe_int(likes, 0))
            comments_val = max(0, _safe_int(comments, 0))
            eng_raw = (likes_val / max(views, 1)) * 12.0 + (comments_val / max(views, 1)) * 150.0
            eng_bonus = 1.0 + min(0.8, eng_raw)
        else:
            eng_bonus = 1.0

        channel_weight = max(0.1, _safe_float(cfg.get("weight"), 1.0))
        guest_mult = 1.25 if guest_match else 1.0
        score = round(rel_adj * eng_bonus * channel_weight * guest_mult, 4)

        rare_exempt = handle_key in RARE_CHANNEL_HANDLES or bool(cfg.get("rare_exempt"))
        if score < QUALITY_FLOOR and not guest_match and not rare_exempt:
            dropped_quality_floor += 1
            continue

        scored = dict(vid_rec)
        scored.update(
            {
                "category": category,
                "score": score,
                "rel_adj": round(rel_adj, 4),
                "eng_bonus": round(eng_bonus, 4),
                "channel_weight": channel_weight,
                "guest_mult": guest_mult,
                "guest_match": guest_match,
                "matched_guests": matched_guests,
                "rare_exempt": rare_exempt,
                "channel_baseline": round(baseline, 2) if baseline is not None else None,
                "mature_count": mature_count,
                "true_velocity": true_velocity,
                "age_days": round(age_days, 3),
            }
        )
        candidates_by_channel.setdefault(ch_key, []).append(scored)

    cap = max(0, int(per_channel_cap))
    survivors: list[dict[str, Any]] = []
    dropped_per_channel_cap = 0
    per_channel_survivors: dict[str, int] = {}

    for _ch_key, ch_items in candidates_by_channel.items():
        ranked = sorted(
            ch_items,
            key=lambda v: (v["score"], v.get("views", 0), v.get("published_at") or ""),
            reverse=True,
        )
        kept = ranked[:cap] if cap > 0 else []
        dropped_per_channel_cap += max(0, len(ranked) - len(kept))
        for item in kept:
            h_label = item.get("channel_handle") or item.get("channel_id") or _ch_key
            per_channel_survivors[h_label] = per_channel_survivors.get(h_label, 0) + 1
        survivors.extend(kept)

    survivors.sort(
        key=lambda v: (v["score"], v.get("views", 0), v.get("published_at") or ""),
        reverse=True,
    )

    stats: dict[str, Any] = {
        "total_input": len(pool_videos),
        "candidates_in_window": candidates_in_window,
        "survivors_count": len(survivors),
        "per_channel_cap": cap,
        "dropped_disabled": dropped_disabled,
        "dropped_unconfigured": dropped_unconfigured,
        "dropped_out_of_window": dropped_out_of_window,
        "dropped_duration": dropped_duration,
        "dropped_topic_filter": dropped_topic_filter,
        "dropped_quality_floor": dropped_quality_floor,
        "dropped_per_channel_cap": dropped_per_channel_cap,
        "per_channel_survivors": per_channel_survivors,
    }
    return survivors, stats


def _call_fetch_transcript(
    video_id: str,
    *,
    prefer_free: bool,
    cache_dir: Path,
    paid_api_key: str,
    episode: dict[str, Any],
    cache_retention_days: int = DEFAULT_LOCAL_RETENTION_DAYS,
    prune_cache: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "prefer_free": prefer_free,
        "cache_dir": cache_dir,
        "paid_api_key": paid_api_key,
    }
    try:
        params = inspect.signature(fetch_transcript).parameters
    except (TypeError, ValueError):
        params = {}
    accepts_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    if accepts_var_kw or "cache_retention_days" in params:
        kwargs["cache_retention_days"] = cache_retention_days
    if accepts_var_kw or "prune_cache" in params:
        kwargs["prune_cache"] = prune_cache
    if now is not None and (accepts_var_kw or "now" in params):
        kwargs["now"] = now

    dur = _safe_int(episode.get("duration_seconds"), 0)
    if dur > 0:
        if accepts_var_kw or "duration_seconds" in params:
            kwargs["duration_seconds"] = dur
        if accepts_var_kw or "metadata" in params:
            kwargs["metadata"] = {
                "video_id": video_id,
                "title": episode.get("title", ""),
                "channel": episode.get("channel_name", ""),
                "duration_seconds": dur,
                "description": episode.get("description", ""),
                "chapters": episode.get("chapters") or [],
            }
    return fetch_transcript(video_id, **kwargs)


def _trim_on_boundary(text: str, max_chars: int) -> str:
    if max_chars <= 0:
        return ""
    if len(text) <= max_chars:
        return text
    snippet = text[:max_chars]
    nl = snippet.rfind("\n")
    if nl >= int(max_chars * 0.5):
        return snippet[:nl].rstrip()
    sp = snippet.rfind(" ")
    if sp >= int(max_chars * 0.6):
        return snippet[:sp].rstrip()
    return snippet.rstrip()


def _allocate_waterfill(lengths: dict[int, int], total_budget: int) -> dict[int, int]:
    """Allocate total_budget across keyed lengths so short items stay intact and excess flows evenly."""
    allocations: dict[int, int] = {}
    ordered = sorted(lengths.keys(), key=lambda i: lengths[i])
    rem_budget = max(0, int(total_budget))
    rem_count = len(ordered)

    for pos, idx in enumerate(ordered):
        item_len = max(0, int(lengths[idx]))
        fair_share = rem_budget // max(1, rem_count)
        if item_len <= fair_share:
            allocations[idx] = item_len
            rem_budget -= item_len
            rem_count -= 1
        else:
            left = ordered[pos:]
            base_share = rem_budget // len(left)
            extra = rem_budget % len(left)
            for offset, rem_idx in enumerate(left):
                allocations[rem_idx] = base_share + (1 if offset < extra else 0)
            break
    return allocations


def _slice_transcript_to_budget(
    full_text: str,
    *,
    char_budget: int,
    chapters: list[dict[str, Any]] | None,
    duration_seconds: int | None,
    video_id: str | None,
) -> str:
    if char_budget <= 0 or not full_text:
        return ""
    if len(full_text) <= char_budget:
        return full_text

    buckets = build_chapter_buckets(
        full_text,
        chapters=chapters or None,
        duration_seconds=duration_seconds or None,
        video_id=video_id,
    )
    if not buckets:
        # Evenly spaced start/mid/end fallback windows
        windows = 3 if char_budget >= 600 else 1
        if windows == 1:
            return _trim_on_boundary(full_text, char_budget)
        sep = "\n...\n"
        per_win = max(1, (char_budget - len(sep) * (windows - 1)) // windows)
        starts = [0, max(0, len(full_text) // 2 - per_win // 2), max(0, len(full_text) - per_win)]
        parts = [_trim_on_boundary(full_text[s : s + per_win], per_win) for s in starts]
        return _trim_on_boundary(sep.join(p for p in parts if p), char_budget)

    non_empty = [b for b in buckets if str(b.get("text") or "").strip()]
    if not non_empty:
        non_empty = buckets

    # Down-sample evenly if per-bucket budget would leave too little body text per chapter
    selected = list(non_empty)
    min_chars_per_bucket = 300
    if len(selected) > 3 and (char_budget // len(selected)) < min_chars_per_bucket:
        target_count = max(2, min(len(selected), char_budget // min_chars_per_bucket))
        if target_count < len(selected):
            indices = [round(i * (len(selected) - 1) / (target_count - 1)) for i in range(target_count)]
            seen_idx: list[int] = []
            for idx in indices:
                if idx not in seen_idx:
                    seen_idx.append(idx)
            selected = [selected[i] for i in seen_idx]

    separator = "\n\n"
    sep_cost = separator if len(selected) > 1 else ""
    total_sep = len(sep_cost) * max(0, len(selected) - 1)
    remaining_budget = max(0, char_budget - total_sep)

    # Water-fill across selected buckets so short intros don't waste budget needed by dense chapters
    bucket_entries = [
        (f"### [{b['timestamp']}] {b['title']}\n", str(b.get("text") or "").strip())
        for b in selected
    ]
    bucket_lengths = {
        idx: len(hdr) + len(body)
        for idx, (hdr, body) in enumerate(bucket_entries)
    }
    bucket_allocs = _allocate_waterfill(bucket_lengths, remaining_budget)

    rendered_blocks: list[str] = []
    for idx, (header, body_text) in enumerate(bucket_entries):
        body_budget = bucket_allocs.get(idx, 0) - len(header)
        if body_budget <= 0:
            continue
        body_slice = _trim_on_boundary(body_text, body_budget)
        if body_slice:
            rendered_blocks.append(header + body_slice)

    joined = separator.join(rendered_blocks)
    if not joined:
        return _trim_on_boundary(full_text, char_budget)
    if len(joined) > char_budget:
        return _trim_on_boundary(joined, char_budget)
    return joined


def _clean_error(exc: Exception, *secrets: str) -> str:
    msg = redact_secrets(str(exc))
    for secret in secrets:
        clean = (secret or "").strip()
        if not clean:
            continue
        msg = msg.replace(clean, "***")
        if clean.lower().startswith("basic "):
            bare = clean[6:].strip()
            if bare:
                msg = msg.replace(bare, "***")
    return msg


def attach_step1_transcripts(
    survivors: list[dict[str, Any]],
    *,
    cache_dir: Path,
    paid_api_key: str = "",
    total_char_budget: int = STEP1_TOTAL_CHAR_BUDGET,
    prefer_free: bool = True,
    cache_retention_days: int = DEFAULT_LOCAL_RETENTION_DAYS,
    prune_cache: bool = True,
    now: datetime | None = None,
    max_workers: int = STEP1_TRANSCRIPT_MAX_WORKERS,
) -> list[dict[str, Any]]:
    """Fetch & cache full verified transcripts locally (with polite bounded concurrency), then budget Step-1 excerpts."""
    cache_path = Path(cache_dir)
    cache_path.mkdir(parents=True, exist_ok=True)
    if prune_cache:
        prune_transcript_cache(cache_path, retention_days=cache_retention_days, now=now)

    def _fetch_episode(item: tuple[int, Any]) -> tuple[int, dict[str, Any], str | None]:
        idx, ep = item
        out_ep = copy.deepcopy(ep) if isinstance(ep, dict) else {}
        vid = str(out_ep.get("video_id") or "").strip() or (extract_video_id(str(out_ep.get("url") or "")) or "")
        if not vid:
            out_ep["transcript"] = ""
            out_ep["transcript_chars"] = 0
            out_ep["transcript_total_chars"] = 0
            out_ep["transcript_budgeted"] = False
            out_ep["transcript_unavailable"] = True
            out_ep["transcript_error"] = "missing video_id"
            return idx, out_ep, None

        try:
            res = _call_fetch_transcript(
                vid,
                prefer_free=prefer_free,
                cache_dir=cache_path,
                paid_api_key=paid_api_key,
                episode=out_ep,
                cache_retention_days=cache_retention_days,
                prune_cache=False,
                now=now,
            )
        except TranscriptError as exc:
            out_ep["transcript"] = ""
            out_ep["transcript_chars"] = 0
            out_ep["transcript_total_chars"] = 0
            out_ep["transcript_budgeted"] = False
            out_ep["transcript_unavailable"] = True
            out_ep["transcript_error"] = _clean_error(exc, paid_api_key)
            return idx, out_ep, None

        full_text = str(res.get("transcript") or "")
        if not out_ep.get("chapters") and isinstance(res.get("chapters"), list):
            out_ep["chapters"] = list(res["chapters"])
        if not out_ep.get("duration_seconds") and res.get("duration_seconds"):
            out_ep["duration_seconds"] = _safe_int(res.get("duration_seconds"), 0)

        out_ep["transcript_language"] = str(res.get("language") or "")
        out_ep["transcript_source"] = str(res.get("source") or "")
        out_ep["transcript_coverage"] = _safe_float(res.get("coverage"), 0.0)
        out_ep["transcript_total_chars"] = len(full_text)
        out_ep["transcript_unavailable"] = False
        out_ep["transcript_error"] = ""
        return idx, out_ep, full_text

    indexed_survivors = list(enumerate(survivors))
    eff_workers = max(1, min(int(max_workers or 1), len(indexed_survivors))) if indexed_survivors else 1
    if eff_workers <= 1:
        fetched_results = [_fetch_episode(pair) for pair in indexed_survivors]
    else:
        raw_results = parallel_map(
            _fetch_episode,
            indexed_survivors,
            max_workers=eff_workers,
            total_timeout=180.0,
            default=None,
        )
        fetched_results = []
        for (idx, ep), res_item in zip(indexed_survivors, raw_results):
            if res_item is not None:
                fetched_results.append(res_item)
            else:
                out_ep = copy.deepcopy(ep) if isinstance(ep, dict) else {}
                out_ep["transcript"] = ""
                out_ep["transcript_chars"] = 0
                out_ep["transcript_total_chars"] = 0
                out_ep["transcript_budgeted"] = False
                out_ep["transcript_unavailable"] = True
                out_ep["transcript_error"] = "transcript fetch timed out or failed"
                fetched_results.append((idx, out_ep, None))

    prepared: list[dict[str, Any]] = []
    full_texts: dict[int, str] = {}
    for idx, out_ep, full_text in fetched_results:
        prepared.append(out_ep)
        if full_text is not None:
            full_texts[idx] = full_text

    budget = max(0, int(total_char_budget))
    total_chars = sum(len(text) for text in full_texts.values())

    if total_chars <= budget:
        for idx, full_text in full_texts.items():
            prepared[idx]["transcript"] = full_text
            prepared[idx]["transcript_chars"] = len(full_text)
            prepared[idx]["transcript_budgeted"] = False
        return prepared

    allocations = _allocate_waterfill({idx: len(text) for idx, text in full_texts.items()}, budget)

    for idx, full_text in full_texts.items():
        ep_budget = allocations.get(idx, 0)
        ep = prepared[idx]
        if len(full_text) <= ep_budget:
            ep["transcript"] = full_text
            ep["transcript_chars"] = len(full_text)
            ep["transcript_budgeted"] = False
        else:
            excerpt = _slice_transcript_to_budget(
                full_text,
                char_budget=ep_budget,
                chapters=ep.get("chapters"),
                duration_seconds=_safe_int(ep.get("duration_seconds"), 0) or None,
                video_id=str(ep.get("video_id") or "") or None,
            )
            ep["transcript"] = excerpt
            ep["transcript_chars"] = len(excerpt)
            ep["transcript_budgeted"] = True

    return prepared
