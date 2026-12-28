"""SQLite/JSON podcast state persistence, sample normalization, and view-velocity helpers."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

from builder_brief.io_utils import tz_now
from builder_brief.youtube_transcript import extract_video_id, parse_chapters_from_description

SAMPLE_RETENTION_DAYS = 45
MIN_VELOCITY_DELTA_HOURS = 1.0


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
