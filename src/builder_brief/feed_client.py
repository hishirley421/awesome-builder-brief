"""Dual-source reader feed client (central orphan `feeds` branch vs BYOK) and feed builder re-exports."""

from __future__ import annotations

import copy
import inspect
import json
import os
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests

from builder_brief.blog_fetcher import (
    BLOG_CONTENT_MAX_CHARS,
    DEFAULT_BLOG_PER_SOURCE_CAP,
    filter_and_rank_blog_posts,
    format_blog_context,
    load_blog_state,
    poll_blogs_live,
    record_blog_digest,
)
from builder_brief.config import (
    CENTRAL_FEED_BASE,
    DEFAULT_USER_DIR,
    DEFAULT_X_LIST_ID,
    default_config,
    load_config,
    load_env_file,
    load_prompts,
    prune_configured_local_artifacts,
    resolve_retention_days,
)
from builder_brief.feed_builder import (
    BLOG_POOL_WINDOW_DAYS as BLOG_POOL_WINDOW_DAYS,
    GH_CENTRAL_POOL_MAX_REPOS as GH_CENTRAL_POOL_MAX_REPOS,
    PODCAST_POOL_WINDOW_DAYS as PODCAST_POOL_WINDOW_DAYS,
    WEEKLY_X_MAX_ITEMS as WEEKLY_X_MAX_ITEMS,
    WEEKLY_X_PER_ACCOUNT_CAP as WEEKLY_X_PER_ACCOUNT_CAP,
    WEEKLY_X_WINDOW_DAYS as WEEKLY_X_WINDOW_DAYS,
    _compute_pool_channel_baselines as _compute_pool_channel_baselines,
    _ensure_channel_ids as _ensure_channel_ids,
    _extract_cached_channel_ids as _extract_cached_channel_ids,
    _extract_list_id_digits as _extract_list_id_digits,
    _load_previous_feed_json as _load_previous_feed_json,
    _load_starter_sources_with_fallback as _load_starter_sources_with_fallback,
    _merge_enriched_into_state_videos as _merge_enriched_into_state_videos,
    _normalize_utc_now as _normalize_utc_now,
    _parse_datetime as _parse_datetime,
    _resolve_channel_id_with_patch as _resolve_channel_id_with_patch,
    _resolve_state_in as _resolve_state_in,
    _resolve_x_item_datetime as _resolve_x_item_datetime,
    _x_item_dedup_key as _x_item_dedup_key,
    build_central_feeds as build_central_feeds,
    merge_weekly_x_feed as merge_weekly_x_feed,
)
from builder_brief.gh_hn_fetcher import (
    apply_seen_history_to_snapshot,
    format_gh_hn_context,
    load_gh_hn_state,
    poll_gh_hn_live,
    record_gh_hn_digest,
    resolve_since,
)
from builder_brief.io_utils import (
    DEFAULT_BROWSER_UA,
    DEFAULT_LOCAL_RETENTION_DAYS,
    atomic_json_update,
    atomic_write_text,
    get_thread_session,
    prune_local_digests,
    redact_secret_values,
    redact_secrets,
    resolve_tz,
    tz_now,
    tz_today,
    url_key,
)
from builder_brief.podcast_funnel import (
    PODCAST_DESC_MAX_CHARS,
    PODCAST_PER_CHANNEL_CAP,
    attach_step1_transcripts,
    clean_podcast_description,
    enrich_videos_metadata,
    load_podcast_state,
    poll_channels_rss,
    resolve_channel_handle as resolve_channel_handle,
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
    record_x_digest,
)
from builder_brief.x_providers import resolve_x_credentials
from builder_brief.youtube_transcript import extract_video_id

PODCAST_SENT_IDS_KEEP_DAYS = 30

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
                "(set SOCIALDATA_API_KEY or X_BEARER_TOKEN)"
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
        raw_desc = str(item.get("description") or "").strip()
        if raw_desc:
            item["description"] = clean_podcast_description(raw_desc, max_chars=PODCAST_DESC_MAX_CHARS)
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
    include_transcripts: bool = False,
    exclude_video_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Prepare weekly/biweekly Podcast shortlist payload (metadata-only by default) via central pool or local BYOK, stripping creator analytics."""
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

    dropped_sent = 0
    if exclude_video_ids:
        excluded_norm = {
            extract_video_id(str(v)) or str(v).strip()
            for v in exclude_video_ids
            if str(v).strip()
        }
        if excluded_norm:
            unsent_survivors: list[dict[str, Any]] = []
            for ep in survivors:
                vid = str(ep.get("video_id") or "").strip() if isinstance(ep, dict) else ""
                if vid and vid in excluded_norm:
                    dropped_sent += 1
                    continue
                unsent_survivors.append(ep)
            survivors = unsent_survivors

    cache_dir = u_dir / "cache" / "transcripts"
    resolved_paid_tx_key = ""
    if include_transcripts:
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
    else:
        episodes = _strip_creator_analytics(survivors, cache_dir=cache_dir)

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
        "dropped_sent": dropped_sent,
        "metadata_only": not include_transcripts,
        "transcripts_available": (
            sum(1 for ep in episodes if not ep.get("transcript_unavailable")) if include_transcripts else 0
        ),
        "transcripts_unavailable": (
            sum(1 for ep in episodes if ep.get("transcript_unavailable")) if include_transcripts else 0
        ),
    }
    if (
        include_transcripts
        and stats["transcripts_unavailable"] > 0
        and not resolved_paid_tx_key
        and not (os.environ.get("HTTPS_PROXY") or "").strip()
    ):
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


def _collect_runtime_secrets(user_dir: Path) -> list[str]:
    keys = (
        "SOCIALDATA_API_KEY",
        "X_BEARER_TOKEN",
        "YOUTUBE_DATA_API_KEY",
        "YOUTUBE_TRANSCRIPT_API_KEY",
        "LLM_API_KEY",
        "HTTPS_PROXY",
        "HTTP_PROXY",
    )
    secrets: list[str] = []
    file_env = load_env_file(user_dir / ".env")
    for k in keys:
        for src in (os.environ.get(k), file_env.get(k)):
            val = (src or "").strip()
            if val and val not in secrets:
                secrets.append(val)
    return secrets


def load_morning_podcast_state(
    state_dir: Path,
    *,
    tz_name: str = "UTC",
    now: datetime | None = None,
) -> set[str]:
    """Strictly read-only read of 30-day podcast_sent_ids.json (scoped to unified `brief morning`)."""
    base = Path(state_dir)
    now_dt = (_normalize_utc_now(now) if now is not None else tz_now(tz_name)).astimezone(resolve_tz(tz_name))
    cutoff = now_dt.date() - timedelta(days=PODCAST_SENT_IDS_KEEP_DAYS)

    sent_ids: set[str] = set()
    ids_path = base / "podcast_sent_ids.json"
    if ids_path.is_file():
        try:
            raw = json.loads(ids_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        if isinstance(raw, dict):
            for date_str, id_list in raw.items():
                try:
                    d = datetime.strptime(str(date_str), "%Y-%m-%d").date()
                except ValueError:
                    continue
                if d < cutoff or not isinstance(id_list, list):
                    continue
                for raw_id in id_list:
                    vid = extract_video_id(str(raw_id or "")) or str(raw_id or "").strip()
                    if vid:
                        sent_ids.add(vid)
    return sent_ids


def _extract_youtube_video_ids_from_markdown(markdown_text: str) -> list[str]:
    ids: list[str] = []
    seen: set[str] = set()
    in_fence = False
    fence_marker = ""
    for line in (markdown_text or "").splitlines():
        m_fence = _MORNING_FENCE_RE.match(line)
        if m_fence:
            marker = m_fence.group(1)
            if not in_fence:
                in_fence = True
                fence_marker = marker
            elif marker == fence_marker:
                in_fence = False
                fence_marker = ""
            continue
        if in_fence:
            continue
        for url in _MORNING_MD_LINK_RE.findall(line):
            vid = extract_video_id(url)
            if vid and vid not in seen:
                seen.add(vid)
                ids.append(vid)
    return ids


def record_morning_podcast_ids(
    markdown_text: str,
    state_dir: Path,
    *,
    tz_name: str = "UTC",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Commit published YouTube video IDs (30d) atomically AFTER `brief morning` delivery succeeds."""
    base = Path(state_dir)
    now_dt = (_normalize_utc_now(now) if now is not None else tz_now(tz_name)).astimezone(resolve_tz(tz_name))
    today_str = now_dt.strftime("%Y-%m-%d")
    cutoff = now_dt.date() - timedelta(days=PODCAST_SENT_IDS_KEEP_DAYS)

    video_ids = _extract_youtube_video_ids_from_markdown(markdown_text)

    def _update_ids(cur: dict) -> dict:
        pruned: dict[str, list[str]] = {}
        for k, v in cur.items():
            try:
                d = datetime.strptime(str(k), "%Y-%m-%d").date()
            except ValueError:
                continue
            if d >= cutoff and isinstance(v, list):
                pruned[str(k)] = [str(item) for item in v if str(item).strip()]
        existing = set(pruned.get(today_str, []))
        merged = list(pruned.get(today_str, []))
        for vid in video_ids:
            if vid not in existing:
                existing.add(vid)
                merged.append(vid)
        if merged:
            pruned[today_str] = merged
        return pruned

    if video_ids:
        atomic_json_update(base / "podcast_sent_ids.json", _update_ids)
    return {
        "date": today_str,
        "ids_recorded": len(video_ids),
    }


def _format_duration_compact(seconds: int) -> str:
    sec = max(0, int(seconds or 0))
    if sec <= 0:
        return "n/a"
    mins = sec // 60
    hours = mins // 60
    rem_mins = mins % 60
    if hours > 0:
        return f"{hours}h {rem_mins:02d}m"
    return f"{max(1, mins)}m"


def _format_morning_podcast_metadata_context(podcast_payload: dict[str, Any]) -> str:
    episodes = podcast_payload.get("episodes")
    if not isinstance(episodes, list) or not episodes:
        return "No qualifying podcast episodes found for this window."
    lines: list[str] = [
        f"[Podcast Shortlist Metadata-Only Context] mode={podcast_payload.get('mode', '')} "
        f"days={podcast_payload.get('days', 7)} episodes={len(episodes)} "
        "(metadata-only: no transcripts fetched; ground claims strictly in title, description, and chapters)"
    ]
    lines.append("")
    for idx, ep in enumerate(episodes, 1):
        if not isinstance(ep, dict):
            continue
        title = str(ep.get("title") or "Untitled Episode")
        channel = str(ep.get("channel_name") or ep.get("channel") or ep.get("channel_handle") or "")
        url = str(ep.get("url") or "")
        pub = str(ep.get("published_at") or "")
        dur = int(ep.get("duration_seconds") or 0)
        vid = str(ep.get("video_id") or "")
        radar_tag = f" [Radar #{ep['radar_index']}]" if ep.get("radar_index") else ""
        lines.append(f"--- {idx}.{radar_tag} {title} ({channel})")
        lines.append(f"[Video ID] {vid} | [URL] {url} | [Published] {pub} | [Duration] {_format_duration_compact(dur)}")
        desc = clean_podcast_description(str(ep.get("description") or ""), max_chars=PODCAST_DESC_MAX_CHARS)
        if desc:
            lines.append(f"[Description] {desc}")
        chapters = ep.get("chapters") or []
        if isinstance(chapters, list) and chapters:
            chap_str = ", ".join(
                f"{ch.get('timestamp', '')} {ch.get('title', '')}".strip()
                for ch in chapters
                if isinstance(ch, dict)
            )
            if chap_str:
                lines.append(f"[Chapters] {chap_str}")
        lines.append("")
    return "\n".join(lines).strip()


def _accepts_kwarg(fn: Any, kwarg: str) -> bool:
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return True
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return True
    return kwarg in params


def prepare_morning_payload(
    cfg: dict[str, Any] | None = None,
    *,
    include_weekly: bool = False,
    live: bool = False,
    user_dir: Path | None = None,
    repo_root: Path | None = None,
    feed_base_url: str | None = None,
    api_key: str | None = None,
    provider: str | None = None,
    youtube_api_key: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Compose unified Morning Brief payload (X + GH/HN daily; metadata-only Podcast + Blog on weekend/forced)."""
    u_dir = Path(user_dir) if user_dir is not None else DEFAULT_USER_DIR
    base_cfg = cfg if cfg is not None else load_config(u_dir)
    eff_cfg = _deep_merge_dicts(default_config(), base_cfg)

    tz_name = str(eff_cfg.get("timezone") or "UTC")
    language = str(eff_cfg.get("language") or "en")
    prune_configured_local_artifacts(eff_cfg, user_dir=u_dir, now=now)

    now_utc = _normalize_utc_now(now)
    now_local = now_utc.astimezone(resolve_tz(tz_name))
    date_str = now_local.strftime("%Y-%m-%d")
    weekday_name = now_local.strftime("%A").lower()
    iso_year, iso_week, iso_weekday = now_local.isocalendar()
    iso_week_str = f"{iso_year}-W{iso_week:02d}"

    m_cfg = eff_cfg.get("morning") if isinstance(eff_cfg.get("morning"), dict) else {}
    include_on_weekend = bool(m_cfg.get("include_weekly_on_weekend", True))

    if include_weekly:
        eff_include_weekly = True
    elif include_on_weekend and iso_weekday in (6, 7):
        eff_include_weekly = True
    else:
        eff_include_weekly = False

    want_x = bool((eff_cfg.get("x") or {}).get("enabled", True))
    want_gh_hn = bool((eff_cfg.get("gh_hn") or {}).get("enabled", True))
    want_podcast = eff_include_weekly and bool((eff_cfg.get("podcast") or {}).get("enabled", True))
    want_blog = eff_include_weekly and bool((eff_cfg.get("blog") or {}).get("enabled", True))

    enabled_sources: list[str] = []
    if want_x:
        enabled_sources.append("x")
    if want_gh_hn:
        enabled_sources.append("gh_hn")
    if want_podcast:
        enabled_sources.append("podcast")
    if want_blog:
        enabled_sources.append("blog")

    secrets = _collect_runtime_secrets(u_dir)
    source_errors: dict[str, str] = {}
    succeeded_sources: list[str] = []

    x_payload: dict[str, Any] | None = None
    gh_hn_payload: dict[str, Any] | None = None
    podcast_payload: dict[str, Any] | None = None
    blog_payload: dict[str, Any] | None = None

    if want_x:
        try:
            x_kw: dict[str, Any] = {
                "user_dir": u_dir,
                "live": live,
                "repo_root": repo_root,
                "now": now_utc,
            }
            if feed_base_url is not None:
                x_kw["feed_base_url"] = feed_base_url
            if api_key is not None:
                x_kw["api_key"] = api_key
            if provider is not None:
                x_kw["provider"] = provider
            x_payload = prepare_x_payload(eff_cfg, **x_kw)
            succeeded_sources.append("x")
        except Exception as exc:
            source_errors["x"] = redact_secret_values(str(exc).strip() or repr(exc), *secrets)

    if want_gh_hn:
        try:
            gh_kw: dict[str, Any] = {
                "user_dir": u_dir,
                "live": live,
                "repo_root": repo_root,
                "now": now_utc,
            }
            if feed_base_url is not None:
                gh_kw["feed_base_url"] = feed_base_url
            gh_hn_payload = prepare_gh_hn_payload(eff_cfg, **gh_kw)
            succeeded_sources.append("gh_hn")
        except Exception as exc:
            source_errors["gh_hn"] = redact_secret_values(str(exc).strip() or repr(exc), *secrets)

    if want_podcast:
        try:
            sent_podcast_ids = load_morning_podcast_state(u_dir / "state", tz_name=tz_name, now=now_utc)
            p_kw: dict[str, Any] = {
                "user_dir": u_dir,
                "live": live,
                "repo_root": repo_root,
                "now": now_utc,
            }
            if feed_base_url is not None:
                p_kw["feed_base_url"] = feed_base_url
            if youtube_api_key is not None:
                p_kw["youtube_api_key"] = youtube_api_key
            if _accepts_kwarg(prepare_podcast_week_payload, "include_transcripts"):
                p_kw["include_transcripts"] = False
            if sent_podcast_ids and _accepts_kwarg(prepare_podcast_week_payload, "exclude_video_ids"):
                p_kw["exclude_video_ids"] = sent_podcast_ids
            podcast_payload = prepare_podcast_week_payload(eff_cfg, **p_kw)
            succeeded_sources.append("podcast")
            if isinstance(podcast_payload, dict) and not (podcast_payload.get("episodes") or []):
                podcast_payload = None
        except Exception as exc:
            source_errors["podcast"] = redact_secret_values(str(exc).strip() or repr(exc), *secrets)

    if want_blog:
        try:
            b_kw: dict[str, Any] = {
                "user_dir": u_dir,
                "live": live,
                "repo_root": repo_root,
                "now": now_utc,
            }
            if feed_base_url is not None:
                b_kw["feed_base_url"] = feed_base_url
            blog_payload = prepare_blogs_payload(eff_cfg, **b_kw)
            succeeded_sources.append("blog")
            if isinstance(blog_payload, dict) and not (blog_payload.get("items") or []):
                blog_payload = None
        except Exception as exc:
            source_errors["blog"] = redact_secret_values(str(exc).strip() or repr(exc), *secrets)

    if not succeeded_sources:
        raise RuntimeError(f"All enabled morning brief sources failed: {source_errors}")

    deep_dive_index: list[dict[str, Any]] = []
    if eff_include_weekly:
        next_idx = 1
        if isinstance(podcast_payload, dict):
            for ep in podcast_payload.get("episodes") or []:
                if not isinstance(ep, dict):
                    continue
                ep["radar_index"] = next_idx
                deep_dive_index.append(
                    {
                        "index": next_idx,
                        "kind": "podcast",
                        "source": str(ep.get("channel_name") or ep.get("channel") or ep.get("channel_handle") or ""),
                        "title": str(ep.get("title") or "Untitled Episode"),
                        "url": str(ep.get("url") or ""),
                        "video_id": str(ep.get("video_id") or ""),
                        "published_at": str(ep.get("published_at") or ""),
                        "duration_seconds": int(ep.get("duration_seconds") or 0),
                    }
                )
                next_idx += 1
        if isinstance(blog_payload, dict):
            for post in blog_payload.get("items") or []:
                if not isinstance(post, dict):
                    continue
                post["radar_index"] = next_idx
                deep_dive_index.append(
                    {
                        "index": next_idx,
                        "kind": "blog",
                        "source": str(post.get("blog_name") or post.get("blog_id") or ""),
                        "title": str(post.get("title") or "Untitled Post"),
                        "url": str(post.get("url") or ""),
                        "published_at": str(post.get("published_at") or "")[:10],
                        "excerpt_only": bool(post.get("excerpt_only")),
                    }
                )
                next_idx += 1

    has_weekly_data = (podcast_payload is not None) or (blog_payload is not None)
    collapsed_weekly: set[str] = set()
    if podcast_payload is None and "podcast" not in source_errors:
        collapsed_weekly.add("podcast")
    if blog_payload is None and "blog" not in source_errors:
        collapsed_weekly.add("blog")
    context_enabled = [s for s in enabled_sources if s not in collapsed_weekly]
    context_succeeded = [s for s in succeeded_sources if s not in collapsed_weekly]

    ctx_parts: list[str] = [
        f"[Morning Brief Context] date={date_str} weekday={weekday_name} iso_week={iso_week_str} "
        f"included_weekly={str(has_weekly_data).lower()} language={language}",
        f"[Enabled Sources] {', '.join(context_enabled)} | [Succeeded Sources] {', '.join(context_succeeded)}",
    ]

    if source_errors:
        ctx_parts.append("")
        ctx_parts.append("[WARNING — PARTIAL SOURCE DEGRADATION]")
        ctx_parts.append(
            "One or more morning brief sources failed to load. State honestly that those sources are "
            "temporarily unavailable today and NEVER invent missing items:"
        )
        for src_name, err_msg in source_errors.items():
            ctx_parts.append(f"- {src_name}: {err_msg}")

    if isinstance(x_payload, dict) and x_payload.get("context_text"):
        ctx_parts.extend(["", "=== SECTION: X DEEP DEBATES ===", str(x_payload["context_text"]).strip()])

    if isinstance(gh_hn_payload, dict) and gh_hn_payload.get("context_text"):
        ctx_parts.extend(["", "=== SECTION: GITHUB TRENDING & HACKER NEWS ===", str(gh_hn_payload["context_text"]).strip()])

    if deep_dive_index:
        ctx_parts.extend(["", "=== WEEKLY RADAR DEEP-DIVE INDEX (#1–#N) ==="])
        for entry in deep_dive_index:
            meta = (
                _format_duration_compact(entry.get("duration_seconds", 0))
                if entry["kind"] == "podcast"
                else str(entry.get("published_at") or "")
            )
            ctx_parts.append(
                f"#{entry['index']} [{entry['kind']}] {entry['source']} | {entry['title']} | {entry['url']} | {meta}"
            )

    if isinstance(podcast_payload, dict):
        ctx_parts.extend(
            [
                "",
                "=== SECTION: WEEKLY PODCAST HIGHLIGHTS (METADATA-ONLY) ===",
                _format_morning_podcast_metadata_context(podcast_payload),
            ]
        )

    if isinstance(blog_payload, dict) and blog_payload.get("context_text"):
        ctx_parts.extend(["", "=== SECTION: WEEKLY ENGINEERING BLOGS ===", str(blog_payload["context_text"]).strip()])

    prompts = load_prompts(["morning-brief", "translate"], user_dir=u_dir, repo_root=repo_root)

    return {
        "kind": "morning",
        "date": date_str,
        "weekday": weekday_name,
        "iso_week": iso_week_str,
        "included_weekly": has_weekly_data,
        "language": language,
        "enabled_sources": enabled_sources,
        "succeeded_sources": succeeded_sources,
        "source_errors": source_errors,
        "x": x_payload,
        "gh_hn": gh_hn_payload,
        "podcast": podcast_payload,
        "blog": blog_payload,
        "deep_dive_index": deep_dive_index,
        "context_text": "\n".join(ctx_parts).strip(),
        "prompts": prompts,
        "config": eff_cfg,
    }


_MORNING_H2_RE = re.compile(r"^##\s+(.+?)\s*$")
_MORNING_H3_RE = re.compile(r"^###\s+(.+?)\s*$")
_MORNING_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_MORNING_YT_URL_RE = re.compile(r"https?://(?:www\.|m\.)?(?:youtu\.be|youtube\.com)/", re.IGNORECASE)
_MORNING_MD_LINK_RE = re.compile(r"(?<!!)\[[^\]]*\]\((https?://[^)\s]+)(?:\s+[\"'][^\"']*[\"'])?\)")
_MORNING_X_STATUS_RE = re.compile(
    r"https?://(?:www\.|m\.|mobile\.)?(?:x\.com|twitter\.com)/[^/\s]+/status/\d+",
    re.IGNORECASE,
)
_MORNING_X_AUTHOR_BULLET_RE = re.compile(
    r"^[-*]\s+\[@[^\]]+\]\(https?://(?:www\.|m\.|mobile\.)?(?:x\.com|twitter\.com)/",
    re.IGNORECASE,
)
_MORNING_X_WORD_RE = re.compile(r"(?:^|[^a-z0-9])x(?:$|[^a-z0-9])")
_MORNING_ARTICLES_WORD_RE = re.compile(r"(?:^|[^a-z])articles(?:$|[^a-z])")
_MORNING_TABLE_SEP_RE = re.compile(r"^\|\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?$")
_MORNING_SKIP_HEADINGS = frozenset(
    {
        "30-second scan",
        "30 second scan",
        "30秒速览",
        "30 秒速览",
        "30秒速覽",
        "30 秒速覽",
        "sources",
        "references",
        "links",
        "数据来源",
        "資料來源",
        "来源",
        "來源",
        "出典",
        "ソース",
    }
)
_MORNING_WEEKLY_HEADING_KEYWORDS = (
    "weekly radar",
    "本周雷达",
    "本週雷達",
    "深挖雷达",
    "深挖雷達",
    "podcast",
    "播客",
    "ポッドキャスト",
    "blog",
    "博客",
    "部落格",
    "ブログ",
    "article briefs",
)


def _match_morning_h2_bucket(heading_text: str) -> str | None:
    """Map known localized Morning Brief ## headings to a source bucket or '_skip'."""
    h_low = heading_text.strip().lower()
    h_norm = re.sub(r"[:：\-\u2014\s]+$", "", h_low).strip()
    if (
        h_norm in _MORNING_SKIP_HEADINGS
        or "30-second" in h_norm
        or "30 second" in h_norm
        or "30秒" in h_norm
        or "30 秒" in h_norm
        or "aperçu" in h_norm
        or h_norm.startswith(("sources", "数据来源", "資料來源", "出典", "ソース", "références"))
    ):
        return "_skip"
    if any(k in h_low for k in ("weekly radar", "本周雷达", "本週雷達", "深挖雷达", "深挖雷達")):
        return "radar"
    if any(k in h_low for k in ("podcast", "播客", "ポッドキャスト")):
        return "podcast"
    if (
        any(k in h_low for k in ("blog", "博客", "部落格", "ブログ", "article briefs"))
        or _MORNING_ARTICLES_WORD_RE.search(h_low)
    ):
        return "blog"
    if any(
        k in h_low
        for k in (
            "github",
            "hacker news",
            "still trending",
            "持续霸榜",
            "持續霸榜",
            "ハッカーニュース",
            "トレンド",
            "tendance",
        )
    ):
        return "gh_hn"
    if _MORNING_X_WORD_RE.search(h_low) or any(
        k in h_low for k in ("quick radar", "速览雷达", "速覽雷達", "クイックレーダー", "radar rapide", "débats")
    ):
        return "x"
    return None


def _classify_morning_url_host(url: str) -> str:
    """Classify an HTTP(S) URL by host into x, gh_hn, podcast, or blog."""
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return ""
    if parsed.scheme.lower() not in {"http", "https"}:
        return ""
    host = (parsed.hostname or "").lower()
    if not host:
        return ""
    for prefix in ("www.", "m.", "mobile."):
        if host.startswith(prefix):
            host = host[len(prefix) :]
    if host in {"x.com", "twitter.com"}:
        return "x"
    if host in {"github.com", "news.ycombinator.com"}:
        return "gh_hn"
    if host in {"youtu.be", "youtube.com"}:
        return "podcast"
    return "blog"


def _classify_unmatched_morning_section(section_lines: list[str], *, section_index: int) -> str | None:
    """Language-agnostic fallback classifier for unmatched ## sections using URL hosts."""
    h3_items: list[tuple[list[str], list[str]]] = []
    table_row_urls: list[list[str]] = []
    bullet_lines: list[str] = []
    in_fence = False
    fence_marker = ""

    for line in section_lines[1:]:
        m_fence = _MORNING_FENCE_RE.match(line)
        if m_fence:
            marker = m_fence.group(1)
            if not in_fence:
                in_fence = True
                fence_marker = marker
            elif marker == fence_marker:
                in_fence = False
                fence_marker = ""
            continue
        if in_fence:
            continue

        if _MORNING_H3_RE.match(line):
            h3_items.append((_MORNING_MD_LINK_RE.findall(line), []))
            continue
        urls = _MORNING_MD_LINK_RE.findall(line)
        if h3_items:
            h3_items[-1][1].extend(urls)
            continue

        stripped = line.strip()
        if stripped.startswith("|") and not _MORNING_TABLE_SEP_RE.match(stripped) and urls:
            table_row_urls.append(urls)
        elif stripped.startswith(("- ", "* ")):
            bullet_lines.append(stripped)

    if h3_items:
        counts = {"x": 0, "podcast": 0, "gh_hn": 0, "gh_hn_candidate": 0, "blog": 0}
        for h3_urls, body_urls in h3_items:
            h3_kinds = [_classify_morning_url_host(u) for u in h3_urls]
            has_hn_body = any("news.ycombinator.com" in u.lower() for u in body_urls)
            if "podcast" in h3_kinds:
                counts["podcast"] += 1
            elif "x" in h3_kinds:
                counts["x"] += 1
            elif "gh_hn" in h3_kinds:
                counts["gh_hn"] += 1
            elif has_hn_body and "blog" in h3_kinds:
                counts["gh_hn_candidate"] += 1
            elif "blog" in h3_kinds:
                counts["blog"] += 1

        gh_total = counts["gh_hn"] + counts["gh_hn_candidate"]
        if counts["podcast"] > 0 and counts["podcast"] >= max(counts["x"], gh_total, counts["blog"]):
            return "podcast"
        if counts["x"] > 0 and counts["x"] >= max(gh_total, counts["blog"]):
            return "x"
        if gh_total > 0 and (
            (counts["gh_hn"] > 0 and gh_total >= counts["blog"]) or counts["gh_hn_candidate"] > counts["blog"]
        ):
            return "gh_hn"
        if counts["blog"] > 0:
            return "blog"
        return None

    if table_row_urls:
        seen_kinds: set[str] = set()
        for row_urls in table_row_urls:
            row_kinds = {_classify_morning_url_host(u) for u in row_urls} - {""}
            if "podcast" in row_kinds:
                seen_kinds.add("podcast")
            elif "x" in row_kinds:
                seen_kinds.add("x")
            elif "gh_hn" in row_kinds:
                seen_kinds.add("gh_hn")
            elif "blog" in row_kinds:
                seen_kinds.add("blog")
        if "podcast" in seen_kinds and "blog" in seen_kinds:
            return "radar"
        for kind in ("podcast", "blog", "x", "gh_hn"):
            if kind in seen_kinds:
                return kind
        return None

    if any(
        _MORNING_X_AUTHOR_BULLET_RE.match(b) or (section_index > 0 and _MORNING_X_STATUS_RE.search(b))
        for b in bullet_lines
    ):
        return "x"
    return None


def _split_morning_sections(markdown_text: str) -> tuple[bool, dict[str, str]]:
    """Split morning brief Markdown into source buckets by ## headings with URL-host fallback."""
    buckets: dict[str, list[str]] = {"x": [], "gh_hn": [], "radar": [], "blog": [], "podcast": []}
    sections: list[tuple[str | None, list[str]]] = []
    saw_h2 = False
    in_fence = False
    fence_marker = ""

    for line in (markdown_text or "").splitlines():
        m_fence = _MORNING_FENCE_RE.match(line)
        if m_fence:
            marker = m_fence.group(1)
            if not in_fence:
                in_fence = True
                fence_marker = marker
            elif marker == fence_marker:
                in_fence = False
                fence_marker = ""
            if sections:
                sections[-1][1].append(line)
            continue
        if in_fence:
            if sections:
                sections[-1][1].append(line)
            continue

        m_h2 = _MORNING_H2_RE.match(line)
        if m_h2:
            saw_h2 = True
            sections.append((_match_morning_h2_bucket(m_h2.group(1)), [line]))
            continue

        if sections:
            sections[-1][1].append(line)

    for idx, (matched_bucket, sec_lines) in enumerate(sections):
        if matched_bucket == "_skip":
            continue
        target = (
            matched_bucket
            if matched_bucket is not None
            else _classify_unmatched_morning_section(sec_lines, section_index=idx)
        )
        if target in buckets:
            buckets[target].extend(sec_lines)

    return saw_h2, {k: "\n".join(v).strip() for k, v in buckets.items()}


def _draft_contains_weekly_content(markdown_text: str, buckets: dict[str, str]) -> bool:
    if buckets.get("radar") or buckets.get("blog") or buckets.get("podcast"):
        return True
    in_fence = False
    fence_marker = ""
    for line in (markdown_text or "").splitlines():
        m_fence = _MORNING_FENCE_RE.match(line)
        if m_fence:
            marker = m_fence.group(1)
            if not in_fence:
                in_fence = True
                fence_marker = marker
            elif marker == fence_marker:
                in_fence = False
                fence_marker = ""
            continue
        if in_fence:
            continue
        m_h2 = _MORNING_H2_RE.match(line)
        if m_h2:
            h_low = m_h2.group(1).strip().lower()
            if any(k in h_low for k in _MORNING_WEEKLY_HEADING_KEYWORDS) or _MORNING_ARTICLES_WORD_RE.search(h_low):
                return True
    return bool(_MORNING_YT_URL_RE.search(markdown_text or ""))


def record_morning_digest(
    markdown_text: str,
    state_dir: Path,
    *,
    tz_name: str = "UTC",
    now: datetime | None = None,
    archive_dir: Path | None = None,
    retention_days: int = DEFAULT_LOCAL_RETENTION_DAYS,
    included_weekly: bool | None = None,
) -> dict[str, Any]:
    """Commit per-source dedup state and morning_state.json strictly AFTER draft & delivery succeed."""
    base = Path(state_dir)
    now_dt = (_normalize_utc_now(now) if now is not None else tz_now(tz_name)).astimezone(resolve_tz(tz_name))
    today_str = now_dt.strftime("%Y-%m-%d")
    iso_year, iso_week, _ = now_dt.isocalendar()
    iso_week_str = f"{iso_year}-W{iso_week:02d}"

    saw_h2, buckets = _split_morning_sections(markdown_text)
    has_draft_weekly = _draft_contains_weekly_content(markdown_text, buckets)
    weekly_delivered = (
        (bool(included_weekly) and (has_draft_weekly or not saw_h2))
        if included_weekly is not None
        else has_draft_weekly
    )

    if saw_h2:
        x_md = buckets["x"]
        gh_hn_md = buckets["gh_hn"]
        radar_non_yt = "\n".join(
            ln for ln in buckets["radar"].splitlines() if not _MORNING_YT_URL_RE.search(ln)
        ).strip()
        blog_md = "\n\n".join(part for part in (buckets["blog"], radar_non_yt) if part).strip()
        radar_yt = "\n".join(
            ln for ln in buckets["radar"].splitlines() if _MORNING_YT_URL_RE.search(ln)
        ).strip()
        podcast_md = "\n\n".join(part for part in (buckets["podcast"], radar_yt) if part).strip()
    else:
        x_md = markdown_text
        gh_hn_md = markdown_text
        blog_md = markdown_text if weekly_delivered else ""
        podcast_md = markdown_text if weekly_delivered else ""

    x_summary = record_x_digest(x_md, base, tz_name=tz_name, now=now_dt) if x_md.strip() else None
    gh_hn_summary = record_gh_hn_digest(gh_hn_md, base, tz_name=tz_name, now=now_dt) if gh_hn_md.strip() else None
    blog_summary = (
        record_blog_digest(blog_md, base, tz_name=tz_name, now=now_dt)
        if (weekly_delivered and blog_md.strip())
        else None
    )
    podcast_summary = (
        record_morning_podcast_ids(podcast_md, base, tz_name=tz_name, now=now_dt)
        if (weekly_delivered and podcast_md.strip())
        else None
    )

    recorded_iso_week: str | None = None
    if weekly_delivered:
        def _mutate_morning(cur: dict[str, Any]) -> dict[str, Any]:
            updated = dict(cur)
            updated["last_weekly_iso_week"] = iso_week_str
            updated["last_weekly_date"] = today_str
            updated["updated_at"] = now_dt.isoformat()
            return updated

        saved_morning = atomic_json_update(base / "morning_state.json", _mutate_morning, indent=2)
        recorded_iso_week = str(saved_morning.get("last_weekly_iso_week") or "")

    archived_path: str | None = None
    archives_pruned = 0
    if archive_dir is not None:
        a_dir = Path(archive_dir)
        leaf_dir = a_dir if a_dir.name == "morning" else (a_dir / "morning")
        target = leaf_dir / f"{today_str}.md"
        atomic_write_text(target, markdown_text)
        archived_path = str(target)
        archives_pruned = prune_local_digests(
            leaf_dir,
            retention_days=retention_days,
            tz_name=tz_name,
            now=now_dt,
            leaf_subdir=True,
        )

    return {
        "date": today_str,
        "iso_week": iso_week_str,
        "weekly_delivered": weekly_delivered,
        "last_weekly_iso_week": recorded_iso_week,
        "x": x_summary,
        "gh_hn": gh_hn_summary,
        "blog": blog_summary,
        "podcast": podcast_summary,
        "archived_path": archived_path,
        "archives_pruned": archives_pruned,
    }
