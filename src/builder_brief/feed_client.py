"""Dual-source reader feed client (central orphan `feeds` branch vs BYOK) and feed builder re-exports."""

from __future__ import annotations

import copy
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import requests

from builder_brief.blog_fetcher import (
    BLOG_CONTENT_MAX_CHARS,
    DEFAULT_BLOG_PER_SOURCE_CAP,
    filter_and_rank_blog_posts,
    format_blog_context,
    load_blog_state,
    poll_blogs_live,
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
    PODCAST_POOL_WINDOW_DAYS as PODCAST_POOL_WINDOW_DAYS,
    WEEKLY_X_MAX_ITEMS as WEEKLY_X_MAX_ITEMS,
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
    resolve_since,
)
from builder_brief.io_utils import (
    DEFAULT_BROWSER_UA,
    get_thread_session,
    redact_secrets,
    resolve_tz,
    tz_today,
    url_key,
)
from builder_brief.podcast_funnel import (
    PODCAST_PER_CHANNEL_CAP,
    attach_step1_transcripts,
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
)
from builder_brief.x_providers import resolve_x_credentials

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
