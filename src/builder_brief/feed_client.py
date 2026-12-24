"""Dual-source feed client (central orphan `feeds` branch vs BYOK) and rolling feed builder."""

from __future__ import annotations

import copy
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

import requests

from builder_brief.blog_fetcher import (
    BLOG_CONTENT_MAX_CHARS,
    BLOG_POOL_PER_SOURCE_CAP,
    DEFAULT_BLOG_PER_SOURCE_CAP,
    filter_and_rank_blog_posts,
    format_blog_context,
    load_blog_state,
    poll_blogs_live,
)
from builder_brief.gh_hn_fetcher import (
    apply_seen_history_to_snapshot,
    format_gh_hn_context,
    load_gh_hn_state,
    poll_gh_hn_live,
    resolve_since,
)
from builder_brief.config import (
    CENTRAL_FEED_BASE,
    DEFAULT_USER_DIR,
    DEFAULT_X_LIST_ID,
    default_config,
    load_config,
    load_env_file,
    load_prompts,
    load_starter_sources,
    prune_configured_local_artifacts,
    resolve_retention_days,
)
from builder_brief.io_utils import (
    DEFAULT_BROWSER_UA,
    atomic_json_write,
    get_thread_session,
    redact_secrets,
    resolve_tz,
    tz_now,
    tz_today,
    url_key,
)
from builder_brief import podcast_funnel as _podcast_funnel
from builder_brief.podcast_funnel import (
    PODCAST_PER_CHANNEL_CAP,
    attach_step1_transcripts,
    compute_channel_baseline,
    enrich_videos_metadata,
    load_podcast_state,
    poll_channels_rss,
    resolve_channel_handle,
    run_stage2_funnel,
    save_podcast_state,
)
from builder_brief.x_fetcher import (
    DEFAULT_ARTICLE_MAX_CHARS,
    DEFAULT_EXT_BLOG_MAX_CHARS,
    DEFAULT_PER_ACCOUNT_CAP,
    calc_discussion_heat,
    fetch_x_list,
    format_x_context,
    load_x_state,
)
from builder_brief.x_providers import redact_secret_values, resolve_x_credentials

_ORIG_RESOLVE_CHANNEL_HANDLE = resolve_channel_handle

WEEKLY_X_WINDOW_DAYS = 7
WEEKLY_X_MAX_ITEMS = 30
PODCAST_POOL_WINDOW_DAYS = 14
BLOG_POOL_WINDOW_DAYS = 14

_X_STATUS_ID_RE = re.compile(r"/status/(\d+)")
_LIST_ID_RE = re.compile(r"/lists/(\d+)")

_CREATOR_ANALYTICS_KEYS = frozenset(
    {
        "views",
        "likes",
        "comments",
        "score",
        "rel_adj",
        "eng_bonus",
        "channel_weight",
        "guest_mult",
        "channel_baseline",
        "mature_count",
        "true_velocity",
        "samples",
    }
)


def _normalize_utc_now(now: datetime | None) -> datetime:
    if now is None:
        return tz_now("UTC").astimezone(timezone.utc)
    return now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc)


def _parse_datetime(raw: Any) -> datetime | None:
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


def _resolve_x_item_datetime(row: dict[str, Any]) -> datetime | None:
    raw_ts = row.get("created_ts")
    if raw_ts is not None and raw_ts != "":
        try:
            ts_val = float(raw_ts)
            if ts_val > 0:
                return datetime.fromtimestamp(ts_val, tz=timezone.utc)
        except (TypeError, ValueError, OverflowError, OSError):
            pass
    for key in ("created_at", "createdAt"):
        dt = _parse_datetime(row.get(key))
        if dt is not None:
            return dt
    return None


def _x_item_dedup_key(row: dict[str, Any]) -> str:
    tid = str(row.get("id") or "").strip()
    if tid:
        return f"id:{tid}"
    uk = url_key(str(row.get("url") or ""))
    if uk:
        match = _X_STATUS_ID_RE.search(uk)
        if match:
            return f"id:{match.group(1)}"
        return f"url:{uk}"
    return ""


def _extract_list_id_digits(raw_list_id: Any) -> str:
    val = str(raw_list_id or "").strip()
    if val.isdigit():
        return val
    match = _LIST_ID_RE.search(val)
    return match.group(1) if match else val


def _deep_merge_dicts(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged: dict[str, Any] = copy.deepcopy(base)
    for key, val in override.items():
        if isinstance(val, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge_dicts(merged[key], val)
        else:
            merged[key] = copy.deepcopy(val)
    return merged


def _resolve_env_value(key: str, *, user_dir: Path, explicit: str | None = None, default: str = "") -> str:
    if explicit is not None and str(explicit).strip():
        return str(explicit).strip()
    env_val = os.environ.get(key, "").strip()
    if env_val:
        return env_val
    file_val = load_env_file(user_dir / ".env").get(key, "").strip()
    return file_val or default


def _resolve_int_env(key: str, *, user_dir: Path, default: int) -> int:
    raw = _resolve_env_value(key, user_dir=user_dir, default="")
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _load_starter_sources_with_fallback(repo_root: Path | None = None) -> dict[str, Any]:
    if repo_root is not None:
        candidate = Path(repo_root) / "config" / "starter-sources.json"
        if candidate.is_file():
            return load_starter_sources(repo_root=Path(repo_root))
    return load_starter_sources()


def _http_get_json(url: str, *, allow_404: bool = False, timeout: float = 25.0) -> dict[str, Any] | None:
    session = get_thread_session()
    headers = {"User-Agent": DEFAULT_BROWSER_UA}
    try:
        resp = session.get(url, headers=headers, timeout=timeout)
    except requests.RequestException as exc:
        raise RuntimeError(f"Network error fetching {redact_secrets(url)}: {redact_secrets(str(exc))}") from exc
    status = getattr(resp, "status_code", 0)
    if allow_404 and status == 404:
        return None
    if status >= 400:
        raise RuntimeError(f"HTTP {status} fetching {redact_secrets(url)}")
    try:
        data = resp.json()
    except ValueError as exc:
        raise RuntimeError(f"Invalid JSON from {redact_secrets(url)}: {exc}") from exc
    if not isinstance(data, dict):
        raise RuntimeError(f"Expected JSON object from {redact_secrets(url)}")
    return data


def merge_weekly_x_feed(
    previous_weekly: dict[str, Any] | list[dict[str, Any]] | None,
    daily_rows: list[dict[str, Any]],
    *,
    now: datetime | None = None,
    max_items: int = WEEKLY_X_MAX_ITEMS,
) -> dict[str, Any]:
    """Merge previous rolling weekly X items with daily rows, pruning >7d, deduping, and keeping Top N."""
    now_utc = _normalize_utc_now(now)
    cutoff = now_utc - timedelta(days=WEEKLY_X_WINDOW_DAYS)
    eff_max = max(0, int(max_items))

    if isinstance(previous_weekly, dict):
        raw_prev = previous_weekly.get("items") or previous_weekly.get("rows") or []
    elif isinstance(previous_weekly, list):
        raw_prev = previous_weekly
    else:
        raw_prev = []

    prev_items = [r for r in raw_prev if isinstance(r, dict)]
    new_items = [r for r in (daily_rows or []) if isinstance(r, dict)]

    by_key: dict[str, dict[str, Any]] = {}
    pruned_expired = 0
    dedup_replaced = 0

    def _ingest(rows: list[dict[str, Any]], *, is_daily: bool) -> None:
        nonlocal pruned_expired, dedup_replaced
        for row in rows:
            dt = _resolve_x_item_datetime(row)
            if dt is None or dt < cutoff:
                pruned_expired += 1
                continue

            item = copy.deepcopy(row)
            for transient_key in ("_conv_id", "_needs_hydrate", "_article_complete", "_article_id"):
                item.pop(transient_key, None)
            item["created_ts"] = int(dt.timestamp())
            if not item.get("created_at"):
                item["created_at"] = dt.isoformat()
            if item.get("heat_score") is None:
                item["heat_score"] = calc_discussion_heat(item)
            else:
                item["heat_score"] = int(item["heat_score"])

            dedup_key = _x_item_dedup_key(item)
            if not dedup_key:
                dedup_key = f"anon:{len(by_key)}:{item['created_ts']}"

            if dedup_key in by_key:
                if is_daily:
                    dedup_replaced += 1
                    by_key[dedup_key] = item
                else:
                    # Prefer higher heat_score if duplicates already existed inside previous_weekly
                    prev_score = int(by_key[dedup_key].get("heat_score") or 0)
                    if item["heat_score"] > prev_score:
                        by_key[dedup_key] = item
            else:
                by_key[dedup_key] = item

    _ingest(prev_items, is_daily=False)
    _ingest(new_items, is_daily=True)

    ranked = sorted(
        by_key.values(),
        key=lambda r: (int(r.get("heat_score") or 0), int(r.get("created_ts") or 0), str(r.get("id") or "")),
        reverse=True,
    )
    final_items = ranked[:eff_max] if eff_max > 0 else []

    return {
        "generated_at": now_utc.isoformat(),
        "window_days": WEEKLY_X_WINDOW_DAYS,
        "max_items": eff_max,
        "items": final_items,
        "stats": {
            "previous_count": len(prev_items),
            "daily_count": len(new_items),
            "pruned_expired": pruned_expired,
            "dedup_replaced": dedup_replaced,
            "capped_dropped": max(0, len(ranked) - len(final_items)),
            "total_items": len(final_items),
            "window_days": WEEKLY_X_WINDOW_DAYS,
            "max_items": eff_max,
        },
    }


def _load_previous_feed_json(
    filename: str,
    *,
    prev_feeds_dir: Path | None,
    prev_feeds_base_url: str | None,
) -> dict[str, Any] | None:
    if prev_feeds_dir is not None:
        local_path = Path(prev_feeds_dir) / filename
        if local_path.is_file():
            try:
                loaded = json.loads(local_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    return loaded
            except (OSError, ValueError) as exc:
                raise RuntimeError(f"Invalid previous feed JSON {local_path}: {exc}") from exc
    if prev_feeds_base_url:
        url = f"{str(prev_feeds_base_url).rstrip('/')}/{filename}"
        return _http_get_json(url, allow_404=True)
    return None


def _resolve_state_in(
    state_in: Path | dict[str, Any] | None,
    *,
    prev_feeds_dir: Path | None,
    prev_feeds_base_url: str | None,
) -> dict[str, Any] | None:
    if isinstance(state_in, dict):
        return state_in
    if state_in is not None:
        p = Path(state_in)
        if p.is_dir():
            p = p / "feed-podcast-state.json"
        if p.is_file():
            try:
                loaded = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    return loaded
            except (OSError, ValueError) as exc:
                raise RuntimeError(f"Invalid podcast state JSON {p}: {exc}") from exc
    return _load_previous_feed_json(
        "feed-podcast-state.json",
        prev_feeds_dir=prev_feeds_dir,
        prev_feeds_base_url=prev_feeds_base_url,
    )


def _resolve_channel_id_with_patch(handle: str) -> str | None:
    fn = resolve_channel_handle
    if fn is _ORIG_RESOLVE_CHANNEL_HANDLE:
        fn = _podcast_funnel.resolve_channel_handle
    return fn(handle)


def _extract_cached_channel_ids(prev_state: dict[str, Any] | None) -> dict[str, str]:
    cached: dict[str, str] = {}
    if not isinstance(prev_state, dict):
        return cached

    raw_channels = prev_state.get("channels")
    if isinstance(raw_channels, dict):
        for k, v in raw_channels.items():
            hk = str(k or "").lstrip("@").strip().lower()
            cid = str((v.get("channel_id") if isinstance(v, dict) else v) or "").strip()
            if hk and cid:
                cached[hk] = cid
    elif isinstance(raw_channels, list):
        for ch in raw_channels:
            if not isinstance(ch, dict):
                continue
            hk = str(ch.get("handle") or ch.get("channel_handle") or "").lstrip("@").strip().lower()
            cid = str(ch.get("channel_id") or "").strip()
            if hk and cid:
                cached[hk] = cid

    raw_videos = prev_state.get("videos")
    video_items = raw_videos.values() if isinstance(raw_videos, dict) else (raw_videos if isinstance(raw_videos, list) else [])
    for v in video_items:
        if not isinstance(v, dict):
            continue
        hk = str(v.get("channel_handle") or "").lstrip("@").strip().lower()
        cid = str(v.get("channel_id") or "").strip()
        if hk and cid:
            cached.setdefault(hk, cid)

    return cached


def _ensure_channel_ids(
    channels: list[dict[str, Any]],
    *,
    prev_state: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Populate blank channel_id entries from cached state first, then resolve_channel_handle."""
    cached_ids = _extract_cached_channel_ids(prev_state)
    resolved_map: dict[str, str] = dict(cached_ids)
    attempted: dict[str, str | None] = {}
    updated: list[dict[str, Any]] = []

    for raw in channels or []:
        if not isinstance(raw, dict):
            continue
        ch = copy.deepcopy(raw)
        handle = str(ch.get("handle") or "").lstrip("@").strip()
        hkey = handle.lower()
        cid = str(ch.get("channel_id") or "").strip()

        if cid:
            if hkey:
                resolved_map[hkey] = cid
        elif hkey and cached_ids.get(hkey):
            ch["channel_id"] = cached_ids[hkey]
            resolved_map[hkey] = cached_ids[hkey]
        elif handle:
            if hkey not in attempted:
                attempted[hkey] = _resolve_channel_id_with_patch(handle)
            found = str(attempted[hkey] or "").strip()
            if found:
                ch["channel_id"] = found
                resolved_map[hkey] = found
        updated.append(ch)

    return updated, resolved_map


def _merge_enriched_into_state_videos(
    state_videos: dict[str, dict[str, Any]],
    enriched_videos: list[dict[str, Any]],
) -> None:
    for rec in enriched_videos:
        if not isinstance(rec, dict):
            continue
        vid = str(rec.get("video_id") or "").strip()
        if vid and vid in state_videos:
            merged_rec = copy.deepcopy(rec)
            if not merged_rec.get("samples") and state_videos[vid].get("samples"):
                merged_rec["samples"] = copy.deepcopy(state_videos[vid]["samples"])
            state_videos[vid] = merged_rec


def _compute_pool_channel_baselines(
    channels: list[dict[str, Any]],
    videos: list[dict[str, Any]],
    *,
    now_utc: datetime,
) -> dict[str, dict[str, Any]]:
    by_channel: dict[str, list[dict[str, Any]]] = {}
    for rec in videos:
        if not isinstance(rec, dict):
            continue
        handle_key = str(rec.get("channel_handle") or "").lstrip("@").strip().lower()
        cid = str(rec.get("channel_id") or "").strip()
        key = handle_key or cid
        if key:
            by_channel.setdefault(key, []).append(rec)

    baselines: dict[str, dict[str, Any]] = {}
    for ch in channels:
        if not isinstance(ch, dict):
            continue
        handle = str(ch.get("handle") or "").lstrip("@").strip()
        cid = str(ch.get("channel_id") or "").strip()
        key = handle.lower() or cid
        if not key:
            continue
        hist = list(by_channel.get(handle.lower(), []))
        if cid and cid != handle.lower():
            seen_vids = {str(v.get("video_id") or "") for v in hist}
            for item in by_channel.get(cid, []):
                if str(item.get("video_id") or "") not in seen_vids:
                    hist.append(item)
        baseline, mature_count = compute_channel_baseline(hist, now=now_utc)
        baselines[handle or cid] = {
            "baseline": round(baseline, 2) if baseline is not None else None,
            "mature_count": mature_count,
        }
    return baselines


def build_central_feeds(
    out_dir: Path,
    *,
    x_api_key: str = "",
    x_list_id: str,
    x_provider: str | None = None,
    allow_partial_x: bool = False,
    youtube_api_key: str = "",
    prev_feeds_dir: Path | None = None,
    prev_feeds_base_url: str | None = None,
    state_in: Path | dict[str, Any] | None = None,
    now: datetime | None = None,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Build central orphan-branch snapshots (feed-x, feed-x-weekly, feed-podcast-state, feed-podcasts-pool, feed-blogs, feed-gh-hn)."""
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    now_utc = _normalize_utc_now(now)
    now_iso = now_utc.isoformat()

    starter = _load_starter_sources_with_fallback(repo_root=repo_root)
    channels = copy.deepcopy(starter.get("youtube_channels") or [])
    effective_x_list_id = (
        _extract_list_id_digits(x_list_id)
        or _extract_list_id_digits((starter.get("x") or {}).get("list_id"))
        or DEFAULT_X_LIST_ID
    )

    prev_weekly = _load_previous_feed_json(
        "feed-x-weekly.json",
        prev_feeds_dir=prev_feeds_dir,
        prev_feeds_base_url=prev_feeds_base_url,
    )
    prev_podcast_state = _resolve_state_in(
        state_in,
        prev_feeds_dir=prev_feeds_dir,
        prev_feeds_base_url=prev_feeds_base_url,
    )

    # 1. X daily 24h snapshot + rolling 7d Top-30 snapshot
    x_rows: list[dict[str, Any]] = []
    x_status = "ok"
    x_error = ""
    feed_x_doc: dict[str, Any] | None = None
    resolved_x_provider = (x_provider or "").strip()
    resolved_x_key = (x_api_key or "").strip()

    try:
        resolved_x_provider, resolved_x_key = resolve_x_credentials(api_key=x_api_key, provider=x_provider)
        if allow_partial_x and not resolved_x_key:
            x_status = "skipped"
            x_error = "No X API key configured (set SOCIALDATA_API_KEY, X_BEARER_TOKEN, or TWITTERAPI_IO_KEY)"
            print(f"[WARN] Skipping X feed build: {x_error}", file=sys.stderr)
            prev_x = _load_previous_feed_json(
                "feed-x.json",
                prev_feeds_dir=prev_feeds_dir,
                prev_feeds_base_url=prev_feeds_base_url,
            )
            feed_x_doc = prev_x if isinstance(prev_x, dict) else {
                "generated_at": now_iso,
                "list_id": effective_x_list_id,
                "window_hours": 24,
                "items": [],
                "stats": {"backend": resolved_x_provider or "unconfigured", "status": x_status, "error": x_error},
            }
        else:
            x_rows, x_stats = fetch_x_list(
                effective_x_list_id,
                resolved_x_key,
                window_hours=24,
                now=now_utc,
                provider=resolved_x_provider or None,
            )
            feed_x_doc = {
                "generated_at": now_iso,
                "list_id": effective_x_list_id,
                "window_hours": 24,
                "items": x_rows,
                "stats": x_stats,
            }
    except Exception as exc:
        if not allow_partial_x:
            raise
        x_status = "error"
        x_error = redact_secret_values(str(exc).strip() or repr(exc), resolved_x_key, x_api_key)
        print(f"[WARN] X feed build failed ({resolved_x_provider or 'auto'}): {x_error}", file=sys.stderr)
        prev_x = _load_previous_feed_json(
            "feed-x.json",
            prev_feeds_dir=prev_feeds_dir,
            prev_feeds_base_url=prev_feeds_base_url,
        )
        feed_x_doc = prev_x if isinstance(prev_x, dict) else {
            "generated_at": now_iso,
            "list_id": effective_x_list_id,
            "window_hours": 24,
            "items": [],
            "stats": {"backend": resolved_x_provider or "unknown", "status": x_status, "error": x_error},
        }

    feed_x_path = out_path / "feed-x.json"
    atomic_json_write(feed_x_path, feed_x_doc)

    weekly_doc = merge_weekly_x_feed(prev_weekly, x_rows, now=now_utc, max_items=WEEKLY_X_MAX_ITEMS)
    weekly_doc["list_id"] = effective_x_list_id
    feed_x_weekly_path = out_path / "feed-x-weekly.json"
    atomic_json_write(feed_x_weekly_path, weekly_doc)

    # 2. Podcast daily RSS sample + 14-day pre-Stage-2 enriched metadata pool (NO transcripts)
    channels, resolved_channel_map = _ensure_channel_ids(channels, prev_state=prev_podcast_state)
    new_podcast_state, poll_stats = poll_channels_rss(channels, state=prev_podcast_state, now=now_utc)
    if not isinstance(new_podcast_state, dict):
        new_podcast_state = {"version": 1, "updated_at": now_iso, "videos": {}}
    new_podcast_state["channels"] = resolved_channel_map
    state_videos = new_podcast_state.get("videos") if isinstance(new_podcast_state.get("videos"), dict) else {}

    cutoff_14d = now_utc - timedelta(days=PODCAST_POOL_WINDOW_DAYS)
    recent_14d: list[dict[str, Any]] = []
    older_history: list[dict[str, Any]] = []
    for vid_rec in state_videos.values():
        if not isinstance(vid_rec, dict):
            continue
        pub_dt = _parse_datetime(vid_rec.get("published_at"))
        if pub_dt is not None and pub_dt >= cutoff_14d:
            recent_14d.append(copy.deepcopy(vid_rec))
        else:
            older_history.append(copy.deepcopy(vid_rec))

    clean_yt_key = (youtube_api_key or "").strip()
    enriched_14d = enrich_videos_metadata(
        recent_14d,
        api_key=clean_yt_key,
        allow_watch_fallback=not bool(clean_yt_key),
    )

    _merge_enriched_into_state_videos(state_videos, enriched_14d)

    feed_podcast_state_path = out_path / "feed-podcast-state.json"
    atomic_json_write(feed_podcast_state_path, new_podcast_state)

    pool_videos: list[dict[str, Any]] = []
    for rec in enriched_14d + older_history:
        clean_rec = copy.deepcopy(rec)
        clean_rec.pop("transcript", None)
        pool_videos.append(clean_rec)
    pool_videos.sort(
        key=lambda v: (str(v.get("published_at") or ""), str(v.get("video_id") or "")),
        reverse=True,
    )

    channel_baselines = _compute_pool_channel_baselines(channels, pool_videos, now_utc=now_utc)
    clean_poll_stats = {k: v for k, v in (poll_stats or {}).items() if k != "videos"}
    clean_poll_stats["enriched_14d_count"] = len(enriched_14d)
    clean_poll_stats["history_retained_count"] = len(older_history)
    clean_poll_stats["pool_videos_count"] = len(pool_videos)

    pool_doc = {
        "generated_at": now_iso,
        "window_days": PODCAST_POOL_WINDOW_DAYS,
        "channels": channels,
        "channel_baselines": channel_baselines,
        "videos": pool_videos,
        "stats": clean_poll_stats,
    }
    feed_podcasts_pool_path = out_path / "feed-podcasts-pool.json"
    atomic_json_write(feed_podcasts_pool_path, pool_doc)

    # 3. Blog RSS 14-day pre-enriched pool (isolated from X & YouTube; carries forward failed blogs)
    starter_blogs = [copy.deepcopy(b) for b in (starter.get("blogs") or []) if isinstance(b, dict)]
    prev_blogs_doc = _load_previous_feed_json(
        "feed-blogs.json",
        prev_feeds_dir=prev_feeds_dir,
        prev_feeds_base_url=prev_feeds_base_url,
    )
    blogs_status = "skipped"
    blogs_error = ""
    blogs_failed: list[str] = []
    blog_items_out: list[dict[str, Any]] = []
    blog_stats_out: dict[str, Any] = {}

    if starter_blogs:
        try:
            fresh_blogs, poll_b_stats = poll_blogs_live(
                starter_blogs,
                window_days=BLOG_POOL_WINDOW_DAYS,
                per_blog_cap=BLOG_POOL_PER_SOURCE_CAP,
                enrich=True,
                max_chars=BLOG_CONTENT_MAX_CHARS,
                now=now_utc,
            )
            blogs_succeeded = int(poll_b_stats.get("blogs_succeeded") or 0)
            blogs_failed = list(poll_b_stats.get("failed_blogs") or [])
            blog_stats_out = dict(poll_b_stats)

            if blogs_succeeded == 0:
                blogs_status = "error"
                blogs_error = "All starter blog RSS feeds failed"
                if isinstance(prev_blogs_doc, dict) and isinstance(prev_blogs_doc.get("items"), list):
                    blog_items_out = copy.deepcopy(prev_blogs_doc["items"])
                else:
                    blog_items_out = []
            else:
                failed_set = {bid.lower() for bid in blogs_failed}
                combined_raw = list(fresh_blogs)
                carried_forward = 0
                if failed_set and isinstance(prev_blogs_doc, dict):
                    cutoff_blogs = now_utc - timedelta(days=BLOG_POOL_WINDOW_DAYS)
                    for prev_item in prev_blogs_doc.get("items") or []:
                        if not isinstance(prev_item, dict):
                            continue
                        p_bid = str(prev_item.get("blog_id") or "").strip().lower()
                        if p_bid not in failed_set:
                            continue
                        pub_dt = _parse_datetime(prev_item.get("published_at"))
                        if pub_dt is not None and pub_dt >= cutoff_blogs:
                            combined_raw.append(copy.deepcopy(prev_item))
                            carried_forward += 1
                blogs_by_id = {str(b.get("id") or "").strip().lower(): b for b in starter_blogs}
                blog_items_out, merge_stats = filter_and_rank_blog_posts(
                    combined_raw,
                    blogs_by_id=blogs_by_id,
                    window_days=BLOG_POOL_WINDOW_DAYS,
                    per_blog_cap=BLOG_POOL_PER_SOURCE_CAP,
                    now=now_utc,
                )
                blog_stats_out["carried_forward"] = carried_forward
                blog_stats_out["retained"] = merge_stats["retained"]
                if blogs_failed:
                    blogs_status = "partial"
                    blogs_error = f"{len(blogs_failed)} blog feed(s) failed: {', '.join(blogs_failed)}"
                else:
                    blogs_status = "ok"
        except Exception as exc:
            blogs_status = "error"
            blogs_error = redact_secrets(str(exc).strip() or repr(exc))
            print(f"[WARN] Blog feed build failed: {blogs_error}", file=sys.stderr)
            if isinstance(prev_blogs_doc, dict) and isinstance(prev_blogs_doc.get("items"), list):
                blog_items_out = copy.deepcopy(prev_blogs_doc["items"])

    feed_blogs_doc = {
        "generated_at": now_iso,
        "window_days": BLOG_POOL_WINDOW_DAYS,
        "blogs": starter_blogs,
        "items": blog_items_out,
        "stats": {
            **blog_stats_out,
            "status": blogs_status,
            "error": blogs_error,
            "failed_blogs": blogs_failed,
            "total_items": len(blog_items_out),
        },
    }
    feed_blogs_path = out_path / "feed-blogs.json"
    atomic_json_write(feed_blogs_path, feed_blogs_doc)

    # 4. GitHub Trending (daily & weekly) + Hacker News Top snapshot (zero-key, per-source isolated)
    prev_gh_hn_doc = _load_previous_feed_json(
        "feed-gh-hn.json",
        prev_feeds_dir=prev_feeds_dir,
        prev_feeds_base_url=prev_feeds_base_url,
    )
    default_gh_daily: dict[str, Any] = {
        "since": "daily",
        "url": "https://github.com/trending?since=daily",
        "repos": [],
        "fresh_repos": [],
        "recurring_repos": [],
        "raw_count": 0,
    }
    default_gh_weekly: dict[str, Any] = {
        "since": "weekly",
        "url": "https://github.com/trending?since=weekly",
        "repos": [],
        "fresh_repos": [],
        "recurring_repos": [],
        "raw_count": 0,
    }
    default_hn_empty: dict[str, Any] = {"items": [], "raw_count": 0, "window_hours": 36, "limit": 8}

    gh_daily_data = copy.deepcopy(default_gh_daily)
    gh_weekly_data = copy.deepcopy(default_gh_weekly)
    hn_data = copy.deepcopy(default_hn_empty)
    gh_daily_err = ""
    gh_weekly_err = ""
    hn_err = ""

    try:
        d_snap, d_stats = poll_gh_hn_live(since="daily", now=now_utc)
        if isinstance(d_snap.get("github"), dict):
            gh_daily_data = copy.deepcopy(d_snap["github"])
        if isinstance(d_snap.get("hacker_news"), dict):
            hn_data = copy.deepcopy(d_snap["hacker_news"])
        gh_daily_err = str(d_stats.get("gh_error") or "").strip()
        hn_err = str(d_stats.get("hn_error") or "").strip()
    except Exception as exc:
        err_msg = redact_secrets(str(exc).strip() or repr(exc))
        gh_daily_err = err_msg
        hn_err = err_msg
        print(f"[WARN] GitHub/HN daily feed build failed: {err_msg}", file=sys.stderr)

    try:
        w_snap, w_stats = poll_gh_hn_live(since="weekly", include_hn=False, now=now_utc)
        if isinstance(w_snap.get("github"), dict):
            gh_weekly_data = copy.deepcopy(w_snap["github"])
        gh_weekly_err = str(w_stats.get("gh_error") or "").strip()
    except Exception as exc:
        gh_weekly_err = redact_secrets(str(exc).strip() or repr(exc))
        print(f"[WARN] GitHub weekly feed build failed: {gh_weekly_err}", file=sys.stderr)

    gh_daily_ok = bool(gh_daily_data.get("repos")) and not gh_daily_err
    gh_weekly_ok = bool(gh_weekly_data.get("repos")) and not gh_weekly_err
    hn_ok = bool(hn_data.get("items")) and not hn_err

    if not gh_daily_ok and isinstance(prev_gh_hn_doc, dict):
        prev_d = prev_gh_hn_doc.get("daily") if isinstance(prev_gh_hn_doc.get("daily"), dict) else {}
        if isinstance(prev_d.get("github"), dict) and prev_d["github"].get("repos"):
            gh_daily_data = copy.deepcopy(prev_d["github"])
    if not gh_weekly_ok and isinstance(prev_gh_hn_doc, dict):
        prev_w = prev_gh_hn_doc.get("weekly") if isinstance(prev_gh_hn_doc.get("weekly"), dict) else {}
        if isinstance(prev_w.get("github"), dict) and prev_w["github"].get("repos"):
            gh_weekly_data = copy.deepcopy(prev_w["github"])
    if not hn_ok and isinstance(prev_gh_hn_doc, dict):
        prev_d = prev_gh_hn_doc.get("daily") if isinstance(prev_gh_hn_doc.get("daily"), dict) else {}
        if isinstance(prev_d.get("hacker_news"), dict) and prev_d["hacker_news"].get("items"):
            hn_data = copy.deepcopy(prev_d["hacker_news"])

    gh_hn_err_parts: list[str] = []
    if not gh_daily_ok:
        gh_hn_err_parts.append(f"gh_daily: {gh_daily_err or 'empty'}")
    if not gh_weekly_ok:
        gh_hn_err_parts.append(f"gh_weekly: {gh_weekly_err or 'empty'}")
    if not hn_ok:
        gh_hn_err_parts.append(f"hn: {hn_err or 'empty'}")
    gh_hn_error = "; ".join(gh_hn_err_parts)

    if gh_daily_ok and gh_weekly_ok and hn_ok:
        gh_hn_status = "ok"
    elif gh_daily_ok or gh_weekly_ok or hn_ok:
        gh_hn_status = "partial"
    else:
        gh_hn_status = "error"

    gh_hn_daily_snap = {
        "since": "daily",
        "github": gh_daily_data,
        "hacker_news": copy.deepcopy(hn_data),
        "fetched_at": now_iso,
    }
    gh_hn_weekly_snap = {
        "since": "weekly",
        "github": gh_weekly_data,
        "hacker_news": copy.deepcopy(hn_data),
        "fetched_at": now_iso,
    }
    gh_daily_count = len(gh_daily_data.get("repos") or [])
    gh_weekly_count = len(gh_weekly_data.get("repos") or [])
    hn_count = len(hn_data.get("items") or [])
    feed_gh_hn_doc = {
        "generated_at": now_iso,
        "daily": gh_hn_daily_snap,
        "weekly": gh_hn_weekly_snap,
        "stats": {
            "status": gh_hn_status,
            "error": gh_hn_error,
            "gh_daily_count": gh_daily_count,
            "gh_weekly_count": gh_weekly_count,
            "hn_count": hn_count,
            "gh_error": "; ".join(e for e in (gh_daily_err, gh_weekly_err) if e),
            "hn_error": hn_err,
        },
    }
    feed_gh_hn_path = out_path / "feed-gh-hn.json"
    atomic_json_write(feed_gh_hn_path, feed_gh_hn_doc)

    return {
        "generated_at": now_iso,
        "out_dir": str(out_path),
        "files": {
            "feed_x": str(feed_x_path),
            "feed_x_weekly": str(feed_x_weekly_path),
            "feed_podcast_state": str(feed_podcast_state_path),
            "feed_podcasts_pool": str(feed_podcasts_pool_path),
            "feed_blogs": str(feed_blogs_path),
            "feed_gh_hn": str(feed_gh_hn_path),
        },
        "x_provider": resolved_x_provider,
        "x_status": x_status,
        "x_error": x_error,
        "youtube_status": "ok",
        "blogs_status": blogs_status,
        "blogs_error": blogs_error,
        "blogs_failed": blogs_failed,
        "blog_posts_count": len(blog_items_out),
        "gh_hn_status": gh_hn_status,
        "gh_hn_error": gh_hn_error,
        "gh_daily_count": gh_daily_count,
        "gh_weekly_count": gh_weekly_count,
        "hn_count": hn_count,
        "x_daily_count": len(x_rows),
        "x_weekly_count": len(weekly_doc["items"]),
        "podcast_state_count": len(state_videos),
        "podcast_pool_count": len(pool_videos),
        "podcast_enriched_14d_count": len(enriched_14d),
        "channels_skipped_no_id": int((poll_stats or {}).get("channels_skipped_no_id") or 0),
        "skipped_handles": list((poll_stats or {}).get("skipped_handles") or []),
    }


def _apply_local_sent_filter(items: list[dict[str, Any]], sent_urls: set[str]) -> tuple[list[dict[str, Any]], int]:
    sent_set = {url_key(u) for u in sent_urls if url_key(u)}
    filtered: list[dict[str, Any]] = []
    dropped_sent = 0
    for raw in items:
        if not isinstance(raw, dict):
            continue
        item = copy.deepcopy(raw)
        uk = url_key(str(item.get("url") or ""))
        if uk and uk in sent_set:
            dropped_sent += 1
            continue

        ext_urls = item.get("ext_urls") or []
        qt = item.get("quoted_tweet")
        qt_url = str(qt.get("url") or "") if isinstance(qt, dict) else str(item.get("qt_url") or "")
        newly_repeat = any(url_key(str(u)) in sent_set for u in ext_urls) or bool(qt_url and url_key(qt_url) in sent_set)
        if newly_repeat and not item.get("is_repeat_ext"):
            item["is_repeat_ext"] = True
            item["heat_score"] = calc_discussion_heat(item)
        elif item.get("heat_score") is None:
            item["heat_score"] = calc_discussion_heat(item)
        filtered.append(item)

    filtered.sort(
        key=lambda r: (int(r.get("heat_score") or 0), int(r.get("likes") or 0)),
        reverse=True,
    )
    return filtered, dropped_sent


def prepare_x_payload(
    cfg: dict[str, Any] | None = None,
    *,
    user_dir: Path | None = None,
    live: bool = False,
    window_override: str | None = None,
    repo_root: Path | None = None,
    feed_base_url: str | None = None,
    api_key: str | None = None,
    provider: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Prepare X Deep Debates payload via central_feed or live BYOK (strictly read-only on sent state)."""
    u_dir = Path(user_dir) if user_dir is not None else DEFAULT_USER_DIR
    base_cfg = cfg if cfg is not None else load_config(u_dir)
    eff_cfg = _deep_merge_dicts(default_config(), base_cfg)
    x_cfg = eff_cfg["x"]

    tz_name = str(eff_cfg.get("timezone") or "UTC")
    language = str(eff_cfg.get("language") or "en")
    prune_configured_local_artifacts(eff_cfg, user_dir=u_dir, now=now)
    raw_list_id = str(x_cfg.get("list_id") or DEFAULT_X_LIST_ID).strip() or DEFAULT_X_LIST_ID
    list_id = _extract_list_id_digits(raw_list_id) or DEFAULT_X_LIST_ID
    per_account_cap = max(1, int(x_cfg.get("per_account_cap") or DEFAULT_PER_ACCOUNT_CAP))

    article_max_chars = _resolve_int_env("BUILDER_ARTICLE_MAX_CHARS", user_dir=u_dir, default=DEFAULT_ARTICLE_MAX_CHARS)
    ext_blog_max_chars = _resolve_int_env("BUILDER_EXT_BLOG_MAX_CHARS", user_dir=u_dir, default=DEFAULT_EXT_BLOG_MAX_CHARS)

    win_raw = (window_override or "").strip().lower()
    if not win_raw:
        win_raw = "weekly" if str(x_cfg.get("frequency") or "").lower() == "weekly" else "daily"
    if win_raw in ("weekly", "7d", "168h"):
        window = "weekly"
        window_hours = 168
    else:
        window = "daily"
        window_hours = max(1, int(x_cfg.get("window_hours") or 24))

    is_custom_list = list_id != DEFAULT_X_LIST_ID
    use_byok = bool(live or str(x_cfg.get("mode") or "") == "byok" or is_custom_list)
    mode = "byok" if use_byok else "central_feed"

    sent_urls, recent_headlines = load_x_state(u_dir / "state", tz_name=tz_name, now=now)

    if use_byok:
        env_merged = dict(load_env_file(u_dir / ".env"))
        for k, v in os.environ.items():
            if v.strip():
                env_merged[k] = v
        resolved_provider, resolved_key = resolve_x_credentials(
            env_merged,
            api_key=api_key,
            provider=provider,
        )
        if not resolved_key:
            raise ValueError(
                "X API key is required when X mode is 'byok' or --live is enabled "
                "(set SOCIALDATA_API_KEY, X_BEARER_TOKEN, or TWITTERAPI_IO_KEY)"
            )
        fetch_kwargs: dict[str, Any] = {
            "provider": resolved_provider,
            "sent_before": sent_urls,
            "window_hours": window_hours,
            "per_account_cap": per_account_cap,
            "article_max_chars": article_max_chars,
            "ext_blog_max_chars": ext_blog_max_chars,
        }
        if now is not None:
            fetch_kwargs["now"] = _normalize_utc_now(now)
        items, stats = fetch_x_list(list_id, resolved_key, **fetch_kwargs)
    else:
        base_url = (feed_base_url or CENTRAL_FEED_BASE).rstrip("/")
        feed_file = "feed-x-weekly.json" if window == "weekly" else "feed-x.json"
        feed_doc = _http_get_json(f"{base_url}/{feed_file}", allow_404=False)
        assert feed_doc is not None
        raw_items = feed_doc.get("items") or []
        feed_stats = dict(feed_doc.get("stats") or {})
        items, dropped_local_sent = _apply_local_sent_filter(raw_items, sent_urls)
        now_iso = _normalize_utc_now(now).isoformat()
        stats = {
            **feed_stats,
            "backend": "central_feed",
            "feed_file": feed_file,
            "list_id": list_id,
            "window_hours": window_hours,
            "builders": len(
                {
                    str(r.get("author_handle") or r.get("handle") or "").lstrip("@").strip().lower()
                    for r in items
                    if r.get("author_handle") or r.get("handle")
                }
            ),
            "dropped_dup": int(feed_stats.get("dropped_dup") or 0) + dropped_local_sent,
            "dropped_local_sent": dropped_local_sent,
            "fetched_at": feed_doc.get("generated_at") or now_iso,
        }

    context_text = format_x_context(
        items,
        stats,
        recent_headlines=recent_headlines,
        article_max_chars=article_max_chars,
        ext_blog_max_chars=ext_blog_max_chars,
    )
    prompts = load_prompts(["x-digest", "translate"], user_dir=u_dir, repo_root=repo_root)
    date_str = (
        _normalize_utc_now(now).astimezone(resolve_tz(tz_name)).strftime("%Y-%m-%d")
        if now is not None
        else tz_today(tz_name)
    )

    return {
        "kind": "x",
        "mode": mode,
        "window": window,
        "window_hours": window_hours,
        "date": date_str,
        "language": language,
        "items": items,
        "stats": stats,
        "recent_headlines": recent_headlines,
        "context_text": context_text,
        "prompts": prompts,
        "config": eff_cfg,
    }


def _merge_channel_lists(
    base_channels: list[dict[str, Any]],
    extra_channels: list[dict[str, Any]],
    *,
    prefer_override: bool = False,
) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    by_handle: dict[str, int] = {}

    for raw in base_channels:
        if not isinstance(raw, dict):
            continue
        ch = copy.deepcopy(raw)
        hkey = str(ch.get("handle") or "").lstrip("@").strip().lower()
        if hkey:
            by_handle[hkey] = len(merged)
        merged.append(ch)

    for raw in extra_channels:
        if not isinstance(raw, dict):
            continue
        ch = copy.deepcopy(raw)
        hkey = str(ch.get("handle") or "").lstrip("@").strip().lower()
        if hkey and hkey in by_handle:
            existing = merged[by_handle[hkey]]
            for k, v in ch.items():
                if v not in (None, "", []):
                    if prefer_override or not existing.get(k):
                        existing[k] = v
        else:
            if hkey:
                by_handle[hkey] = len(merged)
            merged.append(ch)
    return merged


def _strip_creator_analytics(
    episodes: list[dict[str, Any]],
    *,
    cache_dir: Path,
) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    for ep in episodes:
        item = copy.deepcopy(ep)
        for key in _CREATOR_ANALYTICS_KEYS:
            item.pop(key, None)
        transcript_text = item.pop("transcript", None)
        if "transcript_for_step1" not in item:
            item["transcript_for_step1"] = str(transcript_text or "")
        vid = str(item.get("video_id") or "").strip()
        unavailable = bool(item.get("transcript_unavailable"))
        disk_cached = bool(vid and (cache_dir / f"{vid}.json").is_file())
        item["transcript_cached"] = bool(item.get("transcript_cached") or (not unavailable and disk_cached))
        item.setdefault("chapters", [])
        item.setdefault("transcript_budgeted", False)
        item.setdefault("transcript_unavailable", unavailable)
        item.setdefault("transcript_error", "")
        cleaned.append(item)
    return cleaned


def prepare_podcast_week_payload(
    cfg: dict[str, Any] | None = None,
    *,
    user_dir: Path | None = None,
    live: bool = False,
    days_override: int | None = None,
    repo_root: Path | None = None,
    feed_base_url: str | None = None,
    youtube_api_key: str | None = None,
    paid_transcript_api_key: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Prepare weekly/biweekly Podcast shortlist payload via central pool or local BYOK, stripping creator analytics."""
    u_dir = Path(user_dir) if user_dir is not None else DEFAULT_USER_DIR
    base_cfg = cfg if cfg is not None else load_config(u_dir)
    eff_cfg = _deep_merge_dicts(default_config(), base_cfg)
    p_cfg = eff_cfg["podcast"]

    tz_name = str(eff_cfg.get("timezone") or "UTC")
    language = str(eff_cfg.get("language") or "en")
    retention_days = resolve_retention_days(eff_cfg)
    prune_configured_local_artifacts(eff_cfg, user_dir=u_dir, now=now)

    if days_override is not None:
        days = max(1, int(days_override))
    elif str(p_cfg.get("frequency") or "").lower() == "biweekly":
        days = 14
    else:
        days = 7

    per_channel_cap = max(1, int(p_cfg.get("per_channel_cap") or PODCAST_PER_CHANNEL_CAP))
    custom_channels = [copy.deepcopy(ch) for ch in (p_cfg.get("custom_channels") or []) if isinstance(ch, dict)]
    disabled_handles = {
        str(h).lstrip("@").strip().lower()
        for h in (p_cfg.get("disabled_starter_handles") or [])
        if str(h).strip()
    }
    extra_guests = [str(g).strip() for g in (p_cfg.get("extra_guests") or []) if str(g).strip()]

    starter = _load_starter_sources_with_fallback(repo_root=repo_root)
    starter_channels = list(starter.get("youtube_channels") or [])
    starter_guests = [str(g).strip() for g in (starter.get("guest_watchlist") or []) if str(g).strip()]

    guest_watchlist: list[str] = []
    seen_guests: set[str] = set()
    for g in starter_guests + extra_guests:
        gk = g.lower()
        if gk not in seen_guests:
            seen_guests.add(gk)
            guest_watchlist.append(g)

    use_byok = bool(live or str(p_cfg.get("mode") or "") == "byok" or custom_channels)
    mode = "byok" if use_byok else "central_feed"
    now_utc = _normalize_utc_now(now)

    extra_stats: dict[str, Any] = {}
    if use_byok:
        db_path = u_dir / "state" / "podcast_radar.db"
        existing_db_state = load_podcast_state(db_path=db_path)
        all_channels = _merge_channel_lists(starter_channels, custom_channels, prefer_override=True)
        active_channels = [
            ch
            for ch in all_channels
            if str(ch.get("handle") or "").lstrip("@").strip().lower() not in disabled_handles
        ]
        active_channels, resolved_channel_map = _ensure_channel_ids(active_channels, prev_state=existing_db_state)
        for ch in all_channels:
            hk = str(ch.get("handle") or "").lstrip("@").strip().lower()
            if hk and not str(ch.get("channel_id") or "").strip() and resolved_channel_map.get(hk):
                ch["channel_id"] = resolved_channel_map[hk]

        state, poll_stats = poll_channels_rss(
            active_channels,
            db_path=db_path,
            now=now_utc,
        )
        state_videos = dict(state.get("videos") or {}) if isinstance(state.get("videos"), dict) else {}
        cutoff = now_utc - timedelta(days=days)
        recent_videos: list[dict[str, Any]] = []
        for rec in state_videos.values():
            if not isinstance(rec, dict):
                continue
            pub_dt = _parse_datetime(rec.get("published_at"))
            if pub_dt is not None and pub_dt >= cutoff:
                recent_videos.append(copy.deepcopy(rec))

        resolved_yt_key = _resolve_env_value("YOUTUBE_DATA_API_KEY", user_dir=u_dir, explicit=youtube_api_key)
        enriched_recent = enrich_videos_metadata(recent_videos, api_key=resolved_yt_key)
        _merge_enriched_into_state_videos(state_videos, enriched_recent)
        save_podcast_state(
            {
                "version": 1,
                "updated_at": state.get("updated_at") or now_utc.isoformat(),
                "channels": resolved_channel_map,
                "videos": state_videos,
            },
            db_path=db_path,
            now=now_utc,
        )
        pool_videos = list(state_videos.values())
        effective_channels = all_channels
        extra_stats["poll"] = {k: v for k, v in (poll_stats or {}).items() if k != "videos"}
    else:
        base_url = (feed_base_url or CENTRAL_FEED_BASE).rstrip("/")
        pool_doc = _http_get_json(f"{base_url}/feed-podcasts-pool.json", allow_404=False)
        assert pool_doc is not None
        pool_channels = list(pool_doc.get("channels") or [])
        effective_channels = _merge_channel_lists(starter_channels, pool_channels)
        pool_videos = list(pool_doc.get("videos") or [])
        extra_stats["pool_generated_at"] = pool_doc.get("generated_at")

    survivors, stage2_stats = run_stage2_funnel(
        pool_videos,
        channels=effective_channels,
        guest_watchlist=guest_watchlist,
        days=days,
        per_channel_cap=per_channel_cap,
        disabled_handles=disabled_handles,
        now=now_utc,
    )

    cache_dir = u_dir / "cache" / "transcripts"
    resolved_paid_tx_key = _resolve_env_value(
        "YOUTUBE_TRANSCRIPT_API_KEY",
        user_dir=u_dir,
        explicit=paid_transcript_api_key,
    )
    grounded = attach_step1_transcripts(
        survivors,
        cache_dir=cache_dir,
        paid_api_key=resolved_paid_tx_key,
        prefer_free=True,
        cache_retention_days=retention_days,
        prune_cache=False,
        now=now_utc,
    )
    episodes = _strip_creator_analytics(grounded, cache_dir=cache_dir)

    prompts = load_prompts(["podcast-weekly", "translate"], user_dir=u_dir, repo_root=repo_root)
    date_str = (
        _normalize_utc_now(now).astimezone(resolve_tz(tz_name)).strftime("%Y-%m-%d")
        if now is not None
        else tz_today(tz_name)
    )

    stats: dict[str, Any] = {
        **stage2_stats,
        **extra_stats,
        "mode": mode,
        "days": days,
        "transcripts_available": sum(1 for ep in episodes if not ep.get("transcript_unavailable")),
        "transcripts_unavailable": sum(1 for ep in episodes if ep.get("transcript_unavailable")),
    }
    if stats["transcripts_unavailable"] > 0 and not resolved_paid_tx_key and not (os.environ.get("HTTPS_PROXY") or "").strip():
        stats["transcript_hint"] = (
            "Some free YouTube captions failed; on cloud/VPS IPs set HTTPS_PROXY or "
            "YOUTUBE_TRANSCRIPT_API_KEY in ~/.awesome-builder-brief/.env for reliable fallback."
        )

    return {
        "kind": "podcast-week",
        "mode": mode,
        "days": days,
        "date": date_str,
        "language": language,
        "episodes": episodes,
        "stats": stats,
        "prompts": prompts,
        "config": eff_cfg,
    }


def _merge_blog_lists(
    starter_blogs: list[dict[str, Any]],
    custom_blogs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    by_id: dict[str, int] = {}
    for raw in starter_blogs:
        if not isinstance(raw, dict):
            continue
        item = copy.deepcopy(raw)
        bid = str(item.get("id") or "").strip().lower()
        if bid:
            by_id[bid] = len(merged)
        merged.append(item)
    for raw in custom_blogs:
        if not isinstance(raw, dict):
            continue
        item = copy.deepcopy(raw)
        bid = str(item.get("id") or "").strip().lower()
        if bid and bid in by_id:
            merged[by_id[bid]] = item
        else:
            if bid:
                by_id[bid] = len(merged)
            merged.append(item)
    return merged


def _resolve_blog_window_days(
    raw_b_cfg: dict[str, Any] | None,
    eff_b_cfg: dict[str, Any],
    days_override: int | None,
) -> int:
    if days_override is not None:
        return max(1, int(days_override))
    if isinstance(raw_b_cfg, dict) and raw_b_cfg.get("window_days") is not None:
        return max(1, int(raw_b_cfg["window_days"]))
    freq = str(eff_b_cfg.get("frequency") or "weekly").strip().lower()
    if freq == "daily":
        return 1
    if freq == "every_3_days":
        return 3
    if freq == "weekly":
        return 7
    return max(1, int(eff_b_cfg.get("window_days") or 7))


def prepare_blogs_payload(
    cfg: dict[str, Any] | None = None,
    *,
    user_dir: Path | None = None,
    live: bool = False,
    days_override: int | None = None,
    repo_root: Path | None = None,
    feed_base_url: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Prepare Blog RSS Step-1 shortlist payload (strictly read-only on sent state)."""
    u_dir = Path(user_dir) if user_dir is not None else DEFAULT_USER_DIR
    base_cfg = cfg if cfg is not None else load_config(u_dir)
    eff_cfg = _deep_merge_dicts(default_config(), base_cfg)
    b_cfg = eff_cfg["blog"]

    tz_name = str(eff_cfg.get("timezone") or "UTC")
    language = str(eff_cfg.get("language") or "en")
    prune_configured_local_artifacts(eff_cfg, user_dir=u_dir, now=now)

    raw_b_cfg = base_cfg.get("blog") if isinstance(base_cfg, dict) else None
    window_days = _resolve_blog_window_days(raw_b_cfg, b_cfg, days_override)
    per_blog_cap = max(1, int(b_cfg.get("per_blog_cap") or DEFAULT_BLOG_PER_SOURCE_CAP))
    disabled_ids = {
        str(bid).strip().lower()
        for bid in (b_cfg.get("disabled_starter_ids") or [])
        if str(bid).strip()
    }
    custom_blogs = [copy.deepcopy(b) for b in (b_cfg.get("custom_blogs") or []) if isinstance(b, dict)]

    starter = _load_starter_sources_with_fallback(repo_root=repo_root)
    starter_blogs = [copy.deepcopy(b) for b in (starter.get("blogs") or []) if isinstance(b, dict)]
    all_blogs = _merge_blog_lists(starter_blogs, custom_blogs)
    active_blogs = [
        b for b in all_blogs if str(b.get("id") or "").strip().lower() not in disabled_ids
    ]
    blogs_by_id = {str(b.get("id") or "").strip().lower(): b for b in active_blogs}

    now_utc = _normalize_utc_now(now)
    sent_urls, recent_headlines = load_blog_state(u_dir / "state", tz_name=tz_name, now=now_utc)

    use_live = bool(live or str(b_cfg.get("mode") or "") == "byok")
    mode = "byok" if use_live else "central_feed"

    if use_live:
        items, stats = poll_blogs_live(
            active_blogs,
            window_days=window_days,
            per_blog_cap=per_blog_cap,
            sent_urls=sent_urls,
            enrich=True,
            max_chars=BLOG_CONTENT_MAX_CHARS,
            now=now_utc,
        )
        stats["mode"] = mode
    else:
        base_url = (feed_base_url or CENTRAL_FEED_BASE).rstrip("/")
        feed_doc = _http_get_json(f"{base_url}/feed-blogs.json", allow_404=False)
        assert feed_doc is not None
        active_custom = [
            b for b in custom_blogs if str(b.get("id") or "").strip().lower() not in disabled_ids
        ]
        override_ids = {
            str(b.get("id") or "").strip().lower()
            for b in active_custom
            if str(b.get("id") or "").strip()
        }
        excluded_central_ids = disabled_ids | override_ids
        raw_central = [
            copy.deepcopy(item)
            for item in (feed_doc.get("items") or [])
            if isinstance(item, dict) and str(item.get("blog_id") or "").strip().lower() not in excluded_central_ids
        ]

        custom_items: list[dict[str, Any]] = []
        custom_stats: dict[str, Any] = {}
        if active_custom:
            custom_items, custom_stats = poll_blogs_live(
                active_custom,
                window_days=window_days,
                per_blog_cap=per_blog_cap,
                sent_urls=sent_urls,
                enrich=True,
                max_chars=BLOG_CONTENT_MAX_CHARS,
                now=now_utc,
            )

        items, filter_stats = filter_and_rank_blog_posts(
            raw_central + custom_items,
            blogs_by_id=blogs_by_id,
            window_days=window_days,
            per_blog_cap=per_blog_cap,
            sent_urls=sent_urls,
            now=now_utc,
        )
        feed_stats = dict(feed_doc.get("stats") or {})
        stats = {
            **feed_stats,
            **filter_stats,
            "mode": mode,
            "window_days": window_days,
            "per_blog_cap": per_blog_cap,
            "blogs_polled": len(active_blogs),
            "custom_blogs_polled": len(active_custom),
            "fetched_at": feed_doc.get("generated_at") or now_utc.isoformat(),
        }
        if custom_stats.get("failed_blogs"):
            stats["custom_failed_blogs"] = custom_stats["failed_blogs"]

    context_text = format_blog_context(items, stats, recent_headlines=recent_headlines)
    prompts = load_prompts(["blog-weekly", "translate"], user_dir=u_dir, repo_root=repo_root)
    date_str = (
        now_utc.astimezone(resolve_tz(tz_name)).strftime("%Y-%m-%d")
        if now is not None
        else tz_today(tz_name)
    )

    return {
        "kind": "blog",
        "mode": mode,
        "window_days": window_days,
        "date": date_str,
        "language": language,
        "items": items,
        "stats": stats,
        "recent_headlines": recent_headlines,
        "context_text": context_text,
        "prompts": prompts,
        "config": eff_cfg,
    }


def prepare_gh_hn_payload(
    cfg: dict[str, Any] | None = None,
    *,
    user_dir: Path | None = None,
    live: bool = False,
    since_override: str | None = None,
    repo_root: Path | None = None,
    feed_base_url: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Prepare GitHub Trending & Hacker News payload (central feed or live zero-key; strictly read-only)."""
    u_dir = Path(user_dir) if user_dir is not None else DEFAULT_USER_DIR
    base_cfg = cfg if cfg is not None else load_config(u_dir)
    eff_cfg = _deep_merge_dicts(default_config(), base_cfg)
    gh_cfg = eff_cfg["gh_hn"]

    tz_name = str(eff_cfg.get("timezone") or "UTC")
    language = str(eff_cfg.get("language") or "en")
    prune_configured_local_artifacts(eff_cfg, user_dir=u_dir, now=now)

    now_utc = _normalize_utc_now(now)
    override_norm = (since_override or "").strip().lower()
    if override_norm in ("daily", "weekly"):
        since = override_norm
    elif override_norm == "auto":
        since = resolve_since("auto", tz_name=tz_name, now=now_utc)
    else:
        cfg_since = str(gh_cfg.get("since") or "auto").strip().lower()
        if cfg_since in ("daily", "weekly"):
            since = cfg_since
        elif str(gh_cfg.get("frequency") or "").strip().lower() == "weekly":
            since = "weekly"
        else:
            since = resolve_since("auto", tz_name=tz_name, now=now_utc)

    seen_history = load_gh_hn_state(u_dir / "state", tz_name=tz_name, now=now_utc)
    use_live = bool(live or str(gh_cfg.get("mode") or "") == "byok")
    mode = "byok" if use_live else "central_feed"

    if use_live:
        snapshot, stats = poll_gh_hn_live(since=since, seen_history=seen_history, now=now_utc)
        stats["mode"] = mode
    else:
        base_url = (feed_base_url or CENTRAL_FEED_BASE).rstrip("/")
        feed_doc = _http_get_json(f"{base_url}/feed-gh-hn.json", allow_404=False)
        assert feed_doc is not None
        raw_snap = feed_doc.get(since)
        if not isinstance(raw_snap, dict):
            raw_snap = feed_doc.get("daily") if isinstance(feed_doc.get("daily"), dict) else {}
        snapshot = apply_seen_history_to_snapshot(raw_snap, seen_history)
        snapshot.setdefault("since", since)
        gh_block = snapshot.get("github") if isinstance(snapshot.get("github"), dict) else {}
        hn_block = snapshot.get("hacker_news") if isinstance(snapshot.get("hacker_news"), dict) else {}
        hn_items = hn_block.get("items") if isinstance(hn_block.get("items"), list) else []
        feed_stats = dict(feed_doc.get("stats") or {})
        stats = {
            **feed_stats,
            "mode": mode,
            "since": since,
            "gh_fresh_count": len(gh_block.get("fresh_repos") or []),
            "gh_recurring_count": len(gh_block.get("recurring_repos") or []),
            "gh_total_count": len(gh_block.get("repos") or []),
            "hn_count": len(hn_items),
            "hn_repeat_count": sum(1 for it in hn_items if isinstance(it, dict) and it.get("prev_date")),
            "fetched_at": snapshot.get("fetched_at") or feed_doc.get("generated_at") or now_utc.isoformat(),
        }

    context_text = format_gh_hn_context(snapshot, stats)
    prompts = load_prompts(["gh-hn", "translate"], user_dir=u_dir, repo_root=repo_root)
    date_str = (
        now_utc.astimezone(resolve_tz(tz_name)).strftime("%Y-%m-%d")
        if now is not None
        else tz_today(tz_name)
    )

    return {
        "kind": "gh-hn",
        "mode": mode,
        "since": since,
        "date": date_str,
        "language": language,
        "github": snapshot.get("github") or {},
        "hacker_news": snapshot.get("hacker_news") or {},
        "stats": stats,
        "context_text": context_text,
        "prompts": prompts,
        "config": eff_cfg,
    }
