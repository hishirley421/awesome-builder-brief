"""Maintainer central feed builder (X daily/weekly, 14d YouTube pool, blogs, GitHub Trending & HN)."""

from __future__ import annotations

import copy
import importlib
import inspect
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

from builder_brief.blog_fetcher import (
    BLOG_CONTENT_MAX_CHARS,
    BLOG_POOL_PER_SOURCE_CAP,
    filter_and_rank_blog_posts,
    poll_blogs_live,
)
from builder_brief.config import DEFAULT_X_LIST_ID, load_starter_sources
from builder_brief.gh_hn_fetcher import poll_gh_hn_live
from builder_brief.io_utils import atomic_json_write, redact_secrets, tz_now, url_key
from builder_brief.podcast_funnel import (
    compute_channel_baseline,
    enrich_videos_metadata,
    poll_channels_rss,
    resolve_channel_handle,
)
from builder_brief.x_fetcher import calc_discussion_heat, fetch_x_list
from builder_brief.x_providers import redact_secret_values, resolve_x_credentials

WEEKLY_X_WINDOW_DAYS = 7
WEEKLY_X_MAX_ITEMS = 30
WEEKLY_X_PER_ACCOUNT_CAP = 3
PODCAST_POOL_WINDOW_DAYS = 14
BLOG_POOL_WINDOW_DAYS = 14
GH_CENTRAL_POOL_MAX_REPOS = 25

_X_STATUS_ID_RE = re.compile(r"/status/(\d+)")
_LIST_ID_RE = re.compile(r"/lists/(\d+)")

_ORIG_RESOLVE_CHANNEL_HANDLE = resolve_channel_handle
_ORIG_FETCH_X_LIST = fetch_x_list
_ORIG_POLL_CHANNELS_RSS = poll_channels_rss
_ORIG_ENRICH_VIDEOS_METADATA = enrich_videos_metadata
_ORIG_POLL_BLOGS_LIVE = poll_blogs_live
_ORIG_POLL_GH_HN_LIVE = poll_gh_hn_live


def _resolve_client_callable(name: str, local_fn: Any, orig_fn: Any) -> Any:
    if local_fn is not orig_fn:
        return local_fn
    facade = sys.modules.get("builder_brief.feed_client")
    if facade is not None:
        candidate = getattr(facade, name, orig_fn)
        if candidate is not orig_fn:
            return candidate
    return local_fn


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


def _load_starter_sources_with_fallback(repo_root: Path | None = None) -> dict[str, Any]:
    if repo_root is not None:
        candidate = Path(repo_root) / "config" / "starter-sources.json"
        if candidate.is_file():
            return load_starter_sources(repo_root=Path(repo_root))
    return load_starter_sources()


def merge_weekly_x_feed(
    previous_weekly: dict[str, Any] | list[dict[str, Any]] | None,
    daily_rows: list[dict[str, Any]],
    *,
    now: datetime | None = None,
    max_items: int = WEEKLY_X_MAX_ITEMS,
    per_account_cap: int = WEEKLY_X_PER_ACCOUNT_CAP,
) -> dict[str, Any]:
    """Merge previous rolling weekly X items with daily rows, pruning >7d, deduping, capping per-author, and keeping Top N."""
    now_utc = _normalize_utc_now(now)
    cutoff = now_utc - timedelta(days=WEEKLY_X_WINDOW_DAYS)
    eff_max = max(0, int(max_items))
    eff_per_cap = max(0, int(per_account_cap))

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
    author_cap_dropped = 0
    if eff_per_cap > 0:
        author_counts: dict[str, int] = {}
        diverse_ranked: list[dict[str, Any]] = []
        for item in ranked:
            handle_key = str(item.get("author_handle") or item.get("handle") or "").lstrip("@").strip().lower()
            if handle_key:
                cnt = author_counts.get(handle_key, 0)
                if cnt >= eff_per_cap:
                    author_cap_dropped += 1
                    continue
                author_counts[handle_key] = cnt + 1
            diverse_ranked.append(item)
    else:
        diverse_ranked = ranked

    final_items = diverse_ranked[:eff_max] if eff_max > 0 else []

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
            "author_cap_dropped": author_cap_dropped,
            "capped_dropped": max(0, len(diverse_ranked) - len(final_items)),
            "total_items": len(final_items),
            "window_days": WEEKLY_X_WINDOW_DAYS,
            "max_items": eff_max,
            "per_account_cap": eff_per_cap,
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
        feed_client_mod = sys.modules.get("builder_brief.feed_client") or importlib.import_module("builder_brief.feed_client")
        return feed_client_mod._http_get_json(url, allow_404=True)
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
        client_mod = sys.modules.get("builder_brief.feed_client")
        if client_mod is not None:
            candidate = getattr(client_mod, "resolve_channel_handle", _ORIG_RESOLVE_CHANNEL_HANDLE)
            if candidate is not _ORIG_RESOLVE_CHANNEL_HANDLE:
                fn = candidate
    if fn is _ORIG_RESOLVE_CHANNEL_HANDLE:
        funnel_mod = sys.modules.get("builder_brief.podcast_funnel")
        if funnel_mod is not None:
            candidate = getattr(funnel_mod, "resolve_channel_handle", _ORIG_RESOLVE_CHANNEL_HANDLE)
            if candidate is not _ORIG_RESOLVE_CHANNEL_HANDLE:
                fn = candidate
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
            x_error = "No X API key configured (set SOCIALDATA_API_KEY or X_BEARER_TOKEN)"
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
            x_fetcher_fn = _resolve_client_callable("fetch_x_list", fetch_x_list, _ORIG_FETCH_X_LIST)
            x_rows, x_stats = x_fetcher_fn(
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
    poll_yt_fn = _resolve_client_callable("poll_channels_rss", poll_channels_rss, _ORIG_POLL_CHANNELS_RSS)
    new_podcast_state, poll_stats = poll_yt_fn(channels, state=prev_podcast_state, now=now_utc)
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
    enrich_yt_fn = _resolve_client_callable(
        "enrich_videos_metadata", enrich_videos_metadata, _ORIG_ENRICH_VIDEOS_METADATA
    )
    enriched_14d = enrich_yt_fn(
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
            poll_blogs_fn = _resolve_client_callable("poll_blogs_live", poll_blogs_live, _ORIG_POLL_BLOGS_LIVE)
            prev_blogs_by_url: dict[str, dict[str, Any]] = {}
            if isinstance(prev_blogs_doc, dict):
                for prev_item in prev_blogs_doc.get("items") or []:
                    if not isinstance(prev_item, dict):
                        continue
                    uk = url_key(str(prev_item.get("url") or ""))
                    if uk and str(prev_item.get("content") or "").strip():
                        prev_blogs_by_url[uk] = prev_item

            poll_blog_kwargs: dict[str, Any] = {
                "window_days": BLOG_POOL_WINDOW_DAYS,
                "per_blog_cap": BLOG_POOL_PER_SOURCE_CAP,
                "enrich": True,
                "max_chars": BLOG_CONTENT_MAX_CHARS,
                "now": now_utc,
            }
            try:
                sig_params = inspect.signature(poll_blogs_fn).parameters
                accepts_prev = "prev_items_by_url" in sig_params or any(
                    p.kind == inspect.Parameter.VAR_KEYWORD for p in sig_params.values()
                )
            except (TypeError, ValueError):
                accepts_prev = True
            if accepts_prev and prev_blogs_by_url:
                poll_blog_kwargs["prev_items_by_url"] = prev_blogs_by_url

            fresh_blogs, poll_b_stats = poll_blogs_fn(starter_blogs, **poll_blog_kwargs)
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

    poll_gh_hn_fn = _resolve_client_callable("poll_gh_hn_live", poll_gh_hn_live, _ORIG_POLL_GH_HN_LIVE)
    gh_pool_kwargs: dict[str, Any] = {}
    try:
        gh_sig_params = inspect.signature(poll_gh_hn_fn).parameters
        has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in gh_sig_params.values())
        if has_var_kw or "gh_max_fresh" in gh_sig_params:
            gh_pool_kwargs["gh_max_fresh"] = GH_CENTRAL_POOL_MAX_REPOS
        if has_var_kw or "gh_include_backfill" in gh_sig_params:
            gh_pool_kwargs["gh_include_backfill"] = True
    except (TypeError, ValueError):
        gh_pool_kwargs = {
            "gh_max_fresh": GH_CENTRAL_POOL_MAX_REPOS,
            "gh_include_backfill": True,
        }

    try:
        d_snap, d_stats = poll_gh_hn_fn(since="daily", now=now_utc, **gh_pool_kwargs)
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
        w_snap, w_stats = poll_gh_hn_fn(since="weekly", include_hn=False, now=now_utc, **gh_pool_kwargs)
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
