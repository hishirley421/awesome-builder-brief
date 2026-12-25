"""Thin deterministic CLI (`brief` / `python3 -m builder_brief`)."""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
from pathlib import Path
from typing import Any

from builder_brief.blog_fetcher import fetch_blog_feed, record_blog_digest
from builder_brief.config import (
    CENTRAL_FEED_BASE,
    DEFAULT_LOCAL_DIR,
    DEFAULT_USER_DIR,
    DEFAULT_X_LIST_ID,
    SETTABLE_CONFIG_KEYS,
    _default_repo_root,
    add_custom_blog,
    add_custom_youtube_channel,
    apply_user_env,
    load_config,
    load_env_file,
    load_starter_sources,
    resolve_bundled_text,
    resolve_retention_days,
    set_blog_muted,
    set_channel_muted,
    set_config_value,
)
from builder_brief.drafter import (
    _collect_env_secrets,
    draft_from_payload,
    prepare_blog_deep_payload,
    prepare_yt_payload,
    redact_with_secrets,
    run_auto,
)
from builder_brief.feed_client import (
    _merge_channel_lists,
    build_central_feeds,
    prepare_blogs_payload,
    prepare_gh_hn_payload,
    prepare_podcast_week_payload,
    prepare_x_payload,
)
from builder_brief.gh_hn_fetcher import record_gh_hn_digest
from builder_brief.io_utils import atomic_write_text, get_thread_session, resolve_tz
from builder_brief.podcast_funnel import (
    load_podcast_state,
    poll_channels_rss,
    resolve_channel_handle,
)
from builder_brief.roster_sync import (
    fetch_x_list_members,
    save_x_starter_roster,
    sync_readme_rosters,
)
from builder_brief.verify_digest import verify_deep_nav_markdown
from builder_brief.x_fetcher import record_x_digest
from builder_brief.x_providers import resolve_x_credentials

_DEMO_SAMPLES = {
    "x": "sample-x-digest.md",
    "podcast-week": "sample-podcast-weekly.md",
    "yt": "sample-podcast-deep-nav.md",
    "blog": "sample-blog-weekly.md",
    "blog-deep": "sample-blog-deep-dive.md",
    "gh-hn": "sample-gh-hn.md",
}

_DOCTOR_DISPLAY_KEYS = (
    "SOCIALDATA_API_KEY",
    "X_BEARER_TOKEN",
    "X_API_PROVIDER",
    "TWITTERAPI_IO_KEY",
    "YOUTUBE_DATA_API_KEY",
    "YOUTUBE_TRANSCRIPT_API_KEY",
    "AGENT_CMD",
    "LLM_API_KEY",
    "HTTPS_PROXY",
)


def _ensure_utf8_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        enc = (getattr(stream, "encoding", None) or "").lower()
        if callable(reconf) and enc not in ("utf-8", "utf8"):
            try:
                reconf(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _resolve_user_dir(raw: str | None) -> Path:
    return Path(raw).expanduser() if raw else DEFAULT_USER_DIR


def _resolve_repo_root(raw: str | None) -> Path | None:
    return Path(raw).expanduser() if raw else None


def _read_text_input(path_str: str) -> str:
    if path_str == "-":
        return sys.stdin.read()
    return Path(path_str).expanduser().read_text(encoding="utf-8")


def _write_json_output(data: Any, out_path: str | None) -> None:
    rendered = json.dumps(data, ensure_ascii=False, indent=2)
    if out_path:
        atomic_write_text(Path(out_path).expanduser(), rendered + "\n")
    else:
        print(rendered)


def _write_text_output(text: str, out_path: str | None) -> None:
    if out_path:
        atomic_write_text(Path(out_path).expanduser(), text)
    else:
        print(text)


def _cmd_prepare_x(args: argparse.Namespace) -> int:
    u_dir = _resolve_user_dir(args.user_dir)
    apply_user_env(u_dir)
    cfg = load_config(u_dir)
    payload = prepare_x_payload(
        cfg,
        user_dir=u_dir,
        live=bool(args.live),
        window_override=args.window,
        repo_root=_resolve_repo_root(args.repo_root),
    )
    _write_json_output(payload, args.out)
    return 0


def _cmd_record_x(args: argparse.Namespace) -> int:
    u_dir = _resolve_user_dir(args.user_dir)
    cfg = load_config(u_dir)
    draft_text = _read_text_input(args.draft_file)
    tz_name = str(cfg.get("timezone") or "UTC")

    archive_dir: Path | None = None
    if args.archive:
        local_dir_raw = str((cfg.get("delivery") or {}).get("local_dir") or "").strip()
        if not local_dir_raw or (local_dir_raw == DEFAULT_LOCAL_DIR and args.user_dir):
            archive_dir = u_dir / "digests" / "x"
        else:
            archive_dir = Path(local_dir_raw).expanduser() / "x"

    summary = record_x_digest(
        draft_text,
        u_dir / "state",
        tz_name=tz_name,
        archive_dir=archive_dir,
        retention_days=resolve_retention_days(cfg),
    )
    _write_json_output(summary, None)
    return 0


def _cmd_poll_podcasts(args: argparse.Namespace) -> int:
    u_dir = _resolve_user_dir(args.user_dir)
    apply_user_env(u_dir)
    cfg = load_config(u_dir)
    repo_root = _resolve_repo_root(args.repo_root)
    starter = load_starter_sources(repo_root=repo_root)

    p_cfg = cfg.get("podcast") if isinstance(cfg.get("podcast"), dict) else {}
    disabled = {
        str(h).lstrip("@").strip().lower()
        for h in (p_cfg.get("disabled_starter_handles") or [])
        if str(h).strip()
    }
    base_channels = list(starter.get("youtube_channels") or [])
    custom_channels = [ch for ch in (p_cfg.get("custom_channels") or []) if isinstance(ch, dict)]

    all_channels = _merge_channel_lists(base_channels, custom_channels, prefer_override=True)
    merged = [
        ch
        for ch in all_channels
        if str(ch.get("handle") or "").lstrip("@").strip().lower() not in disabled
    ]

    db_path = u_dir / "state" / "podcast_radar.db"
    prev_state = load_podcast_state(db_path=db_path)
    prev_channels = prev_state.get("channels") if isinstance(prev_state.get("channels"), dict) else {}

    for ch in merged:
        if str(ch.get("channel_id") or "").strip():
            continue
        h_low = str(ch.get("handle") or "").lstrip("@").strip().lower()
        cached_val = prev_channels.get(h_low)
        if isinstance(cached_val, str) and cached_val.strip():
            ch["channel_id"] = cached_val.strip()
        elif h_low:
            resolved = resolve_channel_handle(h_low)
            if resolved:
                ch["channel_id"] = resolved

    _state, stats = poll_channels_rss(merged, db_path=db_path)
    compact_stats = {k: v for k, v in (stats or {}).items() if k != "videos"}
    _write_json_output(compact_stats, None)
    return 0


def _cmd_prepare_podcast_week(args: argparse.Namespace) -> int:
    u_dir = _resolve_user_dir(args.user_dir)
    apply_user_env(u_dir)
    cfg = load_config(u_dir)
    payload = prepare_podcast_week_payload(
        cfg,
        user_dir=u_dir,
        live=bool(args.live),
        days_override=args.days,
        repo_root=_resolve_repo_root(args.repo_root),
    )
    _write_json_output(payload, args.out)
    return 0


def _cmd_fetch_yt(args: argparse.Namespace) -> int:
    u_dir = _resolve_user_dir(args.user_dir)
    apply_user_env(u_dir)
    payload = prepare_yt_payload(
        args.url,
        prefer_free=bool(args.prefer_free),
        user_dir=u_dir,
        repo_root=_resolve_repo_root(args.repo_root),
    )
    _write_json_output(payload, args.out)
    return 0


def _cmd_verify_yt(args: argparse.Namespace) -> int:
    draft_text = _read_text_input(args.draft_file)
    meta_raw = Path(args.meta).expanduser().read_text(encoding="utf-8")
    meta = json.loads(meta_raw)
    if not isinstance(meta, dict):
        raise ValueError("Metadata file must contain a JSON object")

    video_id = str(meta.get("video_id") or "").strip()
    duration_seconds = int(meta.get("duration_seconds") or 0)
    ok, errors = verify_deep_nav_markdown(
        draft_text,
        video_id=video_id,
        duration_seconds=duration_seconds,
    )
    if ok:
        print(json.dumps({"ok": True, "video_id": video_id, "errors": []}, ensure_ascii=False))
        return 0

    for err in errors:
        print(f"[FAIL] {redact_with_secrets(err)}", file=sys.stderr)
    return 1


def _cmd_draft(args: argparse.Namespace) -> int:
    u_dir = _resolve_user_dir(args.user_dir)
    apply_user_env(u_dir)
    raw_json = _read_text_input(args.input)
    payload = json.loads(raw_json)
    if not isinstance(payload, dict):
        raise ValueError("Input payload must be a JSON object")
    draft_md = draft_from_payload(args.kind, payload)
    _write_text_output(draft_md, args.out)
    return 0


def _cmd_auto(args: argparse.Namespace) -> int:
    u_dir = _resolve_user_dir(args.user_dir)
    return run_auto(
        args.target,
        user_dir=u_dir,
        live=bool(args.live),
        url=args.url,
        repo_root=_resolve_repo_root(args.repo_root),
    )


def _cmd_resolve_channel(args: argparse.Namespace) -> int:
    results: dict[str, str | None] = {}
    any_missing = False
    for raw_handle in args.handles:
        cid = resolve_channel_handle(raw_handle)
        results[raw_handle] = cid
        if cid is None:
            any_missing = True
    _write_json_output(results, None)
    return 1 if any_missing else 0


def _cmd_sync_roster(args: argparse.Namespace) -> int:
    u_dir = _resolve_user_dir(args.user_dir)
    apply_user_env(u_dir)
    repo_root = _resolve_repo_root(args.repo_root) or _default_repo_root()
    starter_file = repo_root / "config" / "starter-sources.json"
    starter = load_starter_sources(repo_root=repo_root) if starter_file.is_file() else load_starter_sources()
    list_id = str(args.list_id or (starter.get("x") or {}).get("list_id") or DEFAULT_X_LIST_ID).strip()

    members: list[dict[str, Any]] | None = None
    if args.members_json:
        loaded = json.loads(Path(args.members_json).expanduser().read_text(encoding="utf-8"))
        if isinstance(loaded, dict) and isinstance(loaded.get("members"), list):
            members = [m for m in loaded["members"] if isinstance(m, dict)]
        elif isinstance(loaded, list):
            members = [m for m in loaded if isinstance(m, dict)]
        else:
            raise ValueError("--members-json must contain a list or {'members': [...]} object")
    else:
        x_provider, api_key = resolve_x_credentials()
        if api_key:
            members = fetch_x_list_members(list_id, api_key, provider=x_provider or None)
            save_x_starter_roster(repo_root, members, list_id)

    updated = sync_readme_rosters(repo_root, x_members=members, list_id=list_id)
    _write_json_output(
        {
            "list_id": list_id,
            "members_count": len(members) if members is not None else None,
            "updated_files": [str(p) for p in updated],
        },
        None,
    )
    return 0


def _cmd_feed_build(args: argparse.Namespace) -> int:
    u_dir = _resolve_user_dir(args.user_dir)
    apply_user_env(u_dir)
    x_provider_raw = (os.environ.get("X_API_PROVIDER") or "").strip() or None
    youtube_api_key = (os.environ.get("YOUTUBE_DATA_API_KEY") or "").strip()
    x_list_id = str(args.list_id or os.environ.get("X_LIST_ID") or DEFAULT_X_LIST_ID).strip()

    summary = build_central_feeds(
        Path(args.out_dir).expanduser(),
        x_api_key="",
        x_list_id=x_list_id,
        x_provider=x_provider_raw,
        allow_partial_x=bool(args.allow_partial_x),
        youtube_api_key=youtube_api_key,
        prev_feeds_dir=Path(args.prev_feeds_dir).expanduser() if args.prev_feeds_dir else None,
        prev_feeds_base_url=args.prev_feeds_base_url,
        state_in=Path(args.state_in).expanduser() if args.state_in else None,
        repo_root=_resolve_repo_root(args.repo_root),
    )
    if args.summary_out:
        _write_json_output(summary, args.summary_out)
    _write_json_output(summary, None)
    return 0


def _cmd_demo(args: argparse.Namespace) -> int:
    mode = (args.mode or "x").strip().lower()
    sample_file = _DEMO_SAMPLES[mode]
    text = resolve_bundled_text("samples", sample_file, repo_root=_resolve_repo_root(args.repo_root))
    print(text.rstrip("\n"))
    return 0


def _cmd_doctor(args: argparse.Namespace) -> int:
    u_dir = _resolve_user_dir(args.user_dir)
    parsed_env = load_env_file(u_dir / ".env")
    eff_env: dict[str, str] = {k: v for k, v in parsed_env.items() if v.strip()}
    for k, v in os.environ.items():
        if v.strip():
            eff_env[k] = v

    secret_values = list(
        {
            *_collect_env_secrets(parsed_env),
            *_collect_env_secrets(os.environ),
        }
    )

    py_ok = sys.version_info >= (3, 9)
    cfg_path = u_dir / "config.json"
    cfg_status = "default (no config.json)"
    cfg_ok = True
    cfg: dict[str, Any] = {}
    try:
        cfg = load_config(u_dir)
        if cfg_path.is_file():
            cfg_status = f"valid ({redact_with_secrets(cfg_path, *secret_values)})"
    except Exception as exc:
        cfg_ok = False
        cfg_status = f"INVALID ({redact_with_secrets(exc, *secret_values)})"

    tz_name = str(cfg.get("timezone") or "UTC")
    resolved_tz = resolve_tz(tz_name)
    language = str(cfg.get("language") or "en")
    x_mode = str((cfg.get("x") or {}).get("mode") or "central_feed")
    p_mode = str((cfg.get("podcast") or {}).get("mode") or "central_feed")
    b_mode = str((cfg.get("blog") or {}).get("mode") or "central_feed")
    g_mode = str((cfg.get("gh_hn") or {}).get("mode") or "central_feed")
    d_mode = str((cfg.get("delivery") or {}).get("mode") or "in_chat")
    retention_days = resolve_retention_days(cfg)
    retention_label = f"{retention_days}d" if retention_days > 0 else "off"

    lines = [
        f"Python: {platform.python_version()} ({'ok' if py_ok else 'requires >=3.9'})",
        f"User Dir: {redact_with_secrets(u_dir, *secret_values)}",
        f"Config: {cfg_status}",
        f"Timezone: {tz_name} ({resolved_tz})",
        f"Language: {language}",
        f"Modes: x={x_mode} podcast={p_mode} blog={b_mode} gh_hn={g_mode} delivery={d_mode}",
        f"Local Retention: {retention_label} (auto-prune digests & transcript cache)",
        "Optional Keys:",
    ]
    for key in _DOCTOR_DISPLAY_KEYS:
        state = "set" if (eff_env.get(key) or "").strip() else "not set"
        lines.append(f"  {key}: {state}")

    llm_provider = (eff_env.get("LLM_PROVIDER") or "").strip() or "auto"
    llm_model = (eff_env.get("LLM_MODEL") or "").strip() or "default"
    llm_base = (eff_env.get("LLM_BASE_URL") or "").strip() or "default"
    lines.append(f"  LLM_PROVIDER: {redact_with_secrets(llm_provider, *secret_values)}")
    lines.append(f"  LLM_MODEL: {redact_with_secrets(llm_model, *secret_values)}")
    lines.append(f"  LLM_BASE_URL: {redact_with_secrets(llm_base, *secret_values)}")
    if not (eff_env.get("YOUTUBE_TRANSCRIPT_API_KEY") or "").strip() and not (eff_env.get("HTTPS_PROXY") or "").strip():
        lines.append(
            "YouTube Captions Note: Free captions work directly on residential IPs; "
            "on cloud/VPS IPs set HTTPS_PROXY or YOUTUBE_TRANSCRIPT_API_KEY if fetches throttle."
        )

    online_ok = True
    if args.online:
        lines.append("Connectivity:")
        sess = get_thread_session()
        checks = (
            ("central_feed", f"{CENTRAL_FEED_BASE}/feed-x.json"),
            ("central_blogs", f"{CENTRAL_FEED_BASE}/feed-blogs.json"),
            ("central_gh_hn", f"{CENTRAL_FEED_BASE}/feed-gh-hn.json"),
            ("youtube", "https://www.youtube.com/"),
        )
        for label, check_url in checks:
            resp = None
            try:
                resp = sess.get(check_url, timeout=10, stream=True)
                status = int(getattr(resp, "status_code", 0) or 0)
                if 200 <= status < 400:
                    lines.append(f"  {label}: ok (HTTP {status})")
                else:
                    online_ok = False
                    lines.append(f"  {label}: HTTP {status}")
            except Exception as exc:
                online_ok = False
                lines.append(f"  {label}: error ({redact_with_secrets(exc, *secret_values)})")
            finally:
                close_fn = getattr(resp, "close", None)
                if callable(close_fn):
                    try:
                        close_fn()
                    except Exception:
                        pass

    # Scrub explicit secret values only; generic regex redaction would mask "KEY: set" status lines.
    report = "\n".join(lines)
    for secret in secret_values:
        clean = (secret or "").strip()
        if len(clean) >= 4:
            report = report.replace(clean, "***")
            if clean.lower().startswith(("bearer ", "basic ")):
                bare = clean[6:].strip()
                if len(bare) >= 4:
                    report = report.replace(bare, "***")
    print(report)
    return 0 if (py_ok and cfg_ok and online_ok) else 1


def _cmd_config(args: argparse.Namespace) -> int:
    u_dir = _resolve_user_dir(args.user_dir)
    if args.config_action == "show":
        cfg = load_config(u_dir)
        _write_json_output(cfg, None)
        return 0
    if args.config_action == "set":
        _cfg, coerced, saved_path = set_config_value(args.key, args.value, user_dir=u_dir)
        _write_json_output(
            {
                "updated": args.key,
                "value": coerced,
                "path": str(saved_path),
            },
            None,
        )
        return 0
    raise ValueError(f"Unsupported config action: {args.config_action!r}")


def _cmd_add_channel(args: argparse.Namespace) -> int:
    u_dir = _resolve_user_dir(args.user_dir)
    apply_user_env(u_dir)
    cid = (args.channel_id or "").strip()
    if not cid:
        resolved = resolve_channel_handle(args.handle)
        if not resolved:
            raise RuntimeError(f"Could not resolve YouTube channel ID for {args.handle!r}")
        cid = resolved
    _cfg, entry, saved_path = add_custom_youtube_channel(
        args.handle,
        channel_id=cid,
        name=args.name or "",
        category=args.category,
        weight=args.weight,
        light_ai_filter=bool(args.light_ai_filter),
        user_dir=u_dir,
    )
    _write_json_output({"added": entry, "path": str(saved_path)}, None)
    return 0


def _cmd_mute_channel(args: argparse.Namespace) -> int:
    u_dir = _resolve_user_dir(args.user_dir)
    muted = not bool(args.unmute)
    _cfg, handle, saved_path = set_channel_muted(args.handle, muted=muted, user_dir=u_dir)
    _write_json_output(
        {
            "handle": handle,
            "muted": muted,
            "path": str(saved_path),
        },
        None,
    )
    return 0


def _cmd_prepare_blogs(args: argparse.Namespace) -> int:
    u_dir = _resolve_user_dir(args.user_dir)
    apply_user_env(u_dir)
    cfg = load_config(u_dir)
    payload = prepare_blogs_payload(
        cfg,
        user_dir=u_dir,
        live=bool(args.live),
        days_override=args.days,
        repo_root=_resolve_repo_root(args.repo_root),
    )
    _write_json_output(payload, args.out)
    return 0


def _cmd_record_blogs(args: argparse.Namespace) -> int:
    u_dir = _resolve_user_dir(args.user_dir)
    cfg = load_config(u_dir)
    draft_text = _read_text_input(args.draft_file)
    tz_name = str(cfg.get("timezone") or "UTC")

    archive_dir: Path | None = None
    if args.archive:
        local_dir_raw = str((cfg.get("delivery") or {}).get("local_dir") or "").strip()
        if not local_dir_raw or (local_dir_raw == DEFAULT_LOCAL_DIR and args.user_dir):
            archive_dir = u_dir / "digests" / "blog-weekly"
        else:
            archive_dir = Path(local_dir_raw).expanduser() / "blog-weekly"

    summary = record_blog_digest(
        draft_text,
        u_dir / "state",
        tz_name=tz_name,
        archive_dir=archive_dir,
        retention_days=resolve_retention_days(cfg),
    )
    _write_json_output(summary, None)
    return 0


def _cmd_fetch_blog(args: argparse.Namespace) -> int:
    u_dir = _resolve_user_dir(args.user_dir)
    apply_user_env(u_dir)
    payload = prepare_blog_deep_payload(
        args.url,
        user_dir=u_dir,
        repo_root=_resolve_repo_root(args.repo_root),
    )
    _write_json_output(payload, args.out)
    return 0


def _cmd_add_blog(args: argparse.Namespace) -> int:
    u_dir = _resolve_user_dir(args.user_dir)
    apply_user_env(u_dir)
    name = (args.name or "").strip()
    site_url = (args.site_url or "").strip()
    if args.probe:
        meta, _entries = fetch_blog_feed({"id": args.id or "probe", "feed_url": args.feed_url, "category": args.category})
        if not name and meta.get("title"):
            name = meta["title"]
        if not site_url and meta.get("site_url"):
            site_url = meta["site_url"]
    _cfg, entry, saved_path = add_custom_blog(
        args.feed_url,
        name=name,
        site_url=site_url,
        category=args.category,
        blog_id=args.id or "",
        prefer_official_path=bool(args.prefer_official_path),
        user_dir=u_dir,
    )
    _write_json_output({"added": entry, "path": str(saved_path)}, None)
    return 0


def _cmd_mute_blog(args: argparse.Namespace) -> int:
    u_dir = _resolve_user_dir(args.user_dir)
    muted = not bool(args.unmute)
    _cfg, bid, saved_path = set_blog_muted(args.blog_id, muted=muted, user_dir=u_dir)
    _write_json_output(
        {
            "blog_id": bid,
            "muted": muted,
            "path": str(saved_path),
        },
        None,
    )
    return 0


def _cmd_prepare_gh_hn(args: argparse.Namespace) -> int:
    u_dir = _resolve_user_dir(args.user_dir)
    apply_user_env(u_dir)
    cfg = load_config(u_dir)
    payload = prepare_gh_hn_payload(
        cfg,
        user_dir=u_dir,
        live=bool(args.live),
        since_override=args.since,
        repo_root=_resolve_repo_root(args.repo_root),
    )
    _write_json_output(payload, args.out)
    return 0


def _cmd_record_gh_hn(args: argparse.Namespace) -> int:
    u_dir = _resolve_user_dir(args.user_dir)
    cfg = load_config(u_dir)
    draft_text = _read_text_input(args.draft_file)
    tz_name = str(cfg.get("timezone") or "UTC")

    archive_dir: Path | None = None
    if args.archive:
        local_dir_raw = str((cfg.get("delivery") or {}).get("local_dir") or "").strip()
        if not local_dir_raw or (local_dir_raw == DEFAULT_LOCAL_DIR and args.user_dir):
            archive_dir = u_dir / "digests" / "gh-hn"
        else:
            archive_dir = Path(local_dir_raw).expanduser() / "gh-hn"

    summary = record_gh_hn_digest(
        draft_text,
        u_dir / "state",
        tz_name=tz_name,
        archive_dir=archive_dir,
        retention_days=resolve_retention_days(cfg),
    )
    _write_json_output(summary, None)
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Construct the thin deterministic `brief` CLI parser with all 23 subcommands."""
    parser = argparse.ArgumentParser(
        prog="brief",
        description="Awesome Builder Brief deterministic pipeline CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # 1. prepare-x
    p_px = sub.add_parser("prepare-x", help="Fetch X context (central feed or BYOK) and resolve prompts")
    p_px.add_argument(
        "--live",
        action="store_true",
        help="Force live BYOK fetch using SOCIALDATA_API_KEY, X_BEARER_TOKEN, or TWITTERAPI_IO_KEY",
    )
    p_px.add_argument("--window", choices=("daily", "weekly"), default=None, help="Override X window")
    p_px.add_argument("--out", default=None, help="Write JSON payload atomically to FILE")
    p_px.add_argument("--user-dir", default=None, help="Override user state directory")
    p_px.add_argument("--repo-root", default=None, help="Override repository root for bundled prompts")
    p_px.set_defaults(handler=_cmd_prepare_x)

    # 2. record-x
    p_rx = sub.add_parser("record-x", help="Record published X URLs and headlines post-draft")
    p_rx.add_argument("draft_file", help="Path to drafted Markdown file (or '-' for stdin)")
    p_rx.add_argument("--archive", action="store_true", help="Also archive Markdown digest locally")
    p_rx.add_argument("--user-dir", default=None, help="Override user state directory")
    p_rx.set_defaults(handler=_cmd_record_x)

    # 3. poll-podcasts
    p_pp = sub.add_parser("poll-podcasts", help="Poll YouTube Atom RSS feeds into local podcast_radar.db")
    p_pp.add_argument("--user-dir", default=None, help="Override user state directory")
    p_pp.add_argument("--repo-root", default=None, help="Override repository root for starter sources")
    p_pp.set_defaults(handler=_cmd_poll_podcasts)

    # 4. prepare-podcast-week
    p_pw = sub.add_parser("prepare-podcast-week", help="Prepare weekly/biweekly podcast shortlist payload")
    p_pw.add_argument("--live", action="store_true", help="Force local BYOK RSS/API poll")
    p_pw.add_argument("--days", type=int, choices=(7, 14), default=None, help="Override shortlist window days")
    p_pw.add_argument("--out", default=None, help="Write JSON payload atomically to FILE")
    p_pw.add_argument("--user-dir", default=None, help="Override user state directory")
    p_pw.add_argument("--repo-root", default=None, help="Override repository root for bundled prompts/sources")
    p_pw.set_defaults(handler=_cmd_prepare_podcast_week)

    # 5. fetch-yt
    p_fy = sub.add_parser("fetch-yt", help="Fetch YouTube metadata, verified transcript, and chapter buckets")
    p_fy.add_argument("url", help="YouTube video URL or 11-char video ID")
    tx_grp = p_fy.add_mutually_exclusive_group()
    tx_grp.add_argument("--prefer-free", dest="prefer_free", action="store_true", help="Try free transcript API first")
    tx_grp.add_argument("--prefer-paid", dest="prefer_free", action="store_false", help="Try paid transcript API first")
    p_fy.set_defaults(prefer_free=True, handler=_cmd_fetch_yt)
    p_fy.add_argument("--out", default=None, help="Write JSON payload atomically to FILE")
    p_fy.add_argument("--user-dir", default=None, help="Override user state directory")
    p_fy.add_argument("--repo-root", default=None, help="Override repository root for bundled prompts")

    # 6. verify-yt
    p_vy = sub.add_parser("verify-yt", help="Verify Step-2 Deep-Nav YouTube timestamps and links")
    p_vy.add_argument("draft_file", help="Path to Deep-Nav Markdown draft (or '-' for stdin)")
    p_vy.add_argument("--meta", required=True, help="Path to fetch-yt JSON metadata file")
    p_vy.set_defaults(handler=_cmd_verify_yt)

    # 7. draft
    p_dr = sub.add_parser("draft", help="Headless zero-SDK draft via AGENT_CMD or pure-requests REST")
    p_dr.add_argument("--kind", required=True, choices=("x", "podcast-week", "yt", "blog", "blog-deep", "gh-hn"), help="Payload kind")
    p_dr.add_argument("--input", required=True, help="Path to prepared JSON payload (or '-' for stdin)")
    p_dr.add_argument("--out", default=None, help="Write Markdown draft atomically to FILE")
    p_dr.add_argument("--user-dir", default=None, help="Override user directory for .env lookup")
    p_dr.set_defaults(handler=_cmd_draft)

    # 8. auto
    p_au = sub.add_parser("auto", help="Headless end-to-end cron entrypoint")
    p_au.add_argument("target", choices=("x", "podcast-week", "yt", "blog", "blog-deep", "gh-hn"), help="Pipeline target")
    p_au.add_argument("--url", default=None, help="Target URL (required when target is 'yt' or 'blog-deep')")
    p_au.add_argument("--live", action="store_true", help="Force live BYOK fetch")
    p_au.add_argument("--user-dir", default=None, help="Override user state directory")
    p_au.add_argument("--repo-root", default=None, help="Override repository root for bundled prompts/sources")
    p_au.set_defaults(handler=_cmd_auto)

    # 9. resolve-channel
    p_rc = sub.add_parser("resolve-channel", help="Resolve YouTube @handles to UC... channel IDs")
    p_rc.add_argument("handles", nargs="+", help="One or more YouTube @handles or channel URLs")
    p_rc.set_defaults(handler=_cmd_resolve_channel)

    # 10. sync-roster
    p_sr = sub.add_parser("sync-roster", help="Update README clickable X List, YouTube, and Blog starter rosters")
    p_sr.add_argument("--list-id", default=None, help="Override X List ID or URL")
    p_sr.add_argument("--repo-root", default=None, help="Repository root containing README files")
    p_sr.add_argument("--members-json", default=None, help="Offline JSON file of X List members")
    p_sr.add_argument("--user-dir", default=None, help="Override user directory for .env lookup")
    p_sr.set_defaults(handler=_cmd_sync_roster)

    # 11. feed-build
    p_fb = sub.add_parser("feed-build", help="Build central orphan-branch JSON snapshots")
    p_fb.add_argument("--out-dir", required=True, help="Output directory for generated feed JSON files")
    p_fb.add_argument("--prev-feeds-dir", default=None, help="Directory with previous central feed snapshots")
    p_fb.add_argument("--prev-feeds-base-url", default=None, help="Base URL for previous central feed snapshots")
    p_fb.add_argument("--state-in", default=None, help="Path to previous feed-podcast-state.json")
    p_fb.add_argument("--list-id", default=None, help="Override X List ID")
    p_fb.add_argument("--allow-partial-x", action="store_true", help="Preserve previous X feed and still publish YouTube on X failure")
    p_fb.add_argument("--summary-out", default=None, help="Write build summary JSON atomically to FILE")
    p_fb.add_argument("--repo-root", default=None, help="Override repository root for starter sources")
    p_fb.add_argument("--user-dir", default=None, help="Override user directory for .env lookup")
    p_fb.set_defaults(handler=_cmd_feed_build)

    # 12. demo
    p_dm = sub.add_parser("demo", help="Print bundled offline sample Markdown brief")
    p_dm.add_argument("mode", nargs="?", default="x", choices=("x", "podcast-week", "yt", "blog", "blog-deep", "gh-hn"), help="Sample mode")
    p_dm.add_argument("--repo-root", default=None, help="Override repository root for samples")
    p_dm.set_defaults(handler=_cmd_demo)

    # 13. doctor
    p_dc = sub.add_parser("doctor", help="Inspect Python, config, timezone, and optional key readiness")
    p_dc.add_argument("--online", action="store_true", help="Check central feed and YouTube connectivity")
    p_dc.add_argument("--user-dir", default=None, help="Override user state directory")
    p_dc.set_defaults(handler=_cmd_doctor)

    # 14. config
    p_cf = sub.add_parser("config", help="Inspect or safely update schema-validated user config.json")
    cf_sub = p_cf.add_subparsers(dest="config_action", required=True)
    p_cf_show = cf_sub.add_parser("show", help="Print effective user configuration JSON")
    p_cf_show.add_argument("--user-dir", default=None, help="Override user state directory")
    p_cf_show.set_defaults(handler=_cmd_config)
    p_cf_set = cf_sub.add_parser("set", help="Validate and update a single dot-path setting")
    p_cf_set.add_argument("key", choices=SETTABLE_CONFIG_KEYS, help="Dot-path config key")
    p_cf_set.add_argument("value", help="New value (coerced and validated against config schema)")
    p_cf_set.add_argument("--user-dir", default=None, help="Override user state directory")
    p_cf_set.set_defaults(handler=_cmd_config)

    # 15. add-channel
    p_ac = sub.add_parser("add-channel", help="Resolve and add a custom YouTube channel to config.json")
    p_ac.add_argument("handle", help="YouTube @handle or channel URL")
    p_ac.add_argument("--name", default="", help="Display name (defaults to handle)")
    p_ac.add_argument(
        "--category",
        choices=("podcast", "talk", "mixed", "vendor_filtered"),
        default="podcast",
        help="Channel filter category",
    )
    p_ac.add_argument("--weight", type=float, default=1.0, help="Scoring weight (>= 0.1)")
    p_ac.add_argument("--light-ai-filter", action="store_true", help="Enable light AI/builder topic filter")
    p_ac.add_argument("--channel-id", default="", help="Optional pre-resolved UC... channel ID")
    p_ac.add_argument("--user-dir", default=None, help="Override user state directory")
    p_ac.set_defaults(handler=_cmd_add_channel)

    # 16. mute-channel
    p_mc = sub.add_parser("mute-channel", help="Mute (or --unmute) a YouTube channel handle in config.json")
    p_mc.add_argument("handle", help="YouTube @handle or channel URL")
    p_mc.add_argument("--unmute", action="store_true", help="Remove handle from disabled_starter_handles")
    p_mc.add_argument("--user-dir", default=None, help="Override user state directory")
    p_mc.set_defaults(handler=_cmd_mute_channel)

    # 17. prepare-blogs
    p_pb = sub.add_parser("prepare-blogs", help="Prepare Blog RSS shortlist payload (central feed or live RSS)")
    p_pb.add_argument("--live", action="store_true", help="Force live zero-key local RSS/Atom fetch")
    p_pb.add_argument("--days", type=int, choices=(1, 3, 7, 14), default=None, help="Override blog window days")
    p_pb.add_argument("--out", default=None, help="Write JSON payload atomically to FILE")
    p_pb.add_argument("--user-dir", default=None, help="Override user state directory")
    p_pb.add_argument("--repo-root", default=None, help="Override repository root for bundled prompts/sources")
    p_pb.set_defaults(handler=_cmd_prepare_blogs)

    # 18. record-blogs
    p_rb = sub.add_parser("record-blogs", help="Record published blog URLs (30d) and headlines (14d) post-draft")
    p_rb.add_argument("draft_file", help="Path to drafted Blog Markdown file (or '-' for stdin)")
    p_rb.add_argument("--archive", action="store_true", help="Also archive Markdown digest locally")
    p_rb.add_argument("--user-dir", default=None, help="Override user state directory")
    p_rb.set_defaults(handler=_cmd_record_blogs)

    # 19. fetch-blog
    p_fbl = sub.add_parser("fetch-blog", help="Fetch single blog article full text for Step-2 Deep-Dive")
    p_fbl.add_argument("url", help="Public blog article URL")
    p_fbl.add_argument("--out", default=None, help="Write JSON payload atomically to FILE")
    p_fbl.add_argument("--user-dir", default=None, help="Override user state directory")
    p_fbl.add_argument("--repo-root", default=None, help="Override repository root for bundled prompts")
    p_fbl.set_defaults(handler=_cmd_fetch_blog)

    # 20. add-blog
    p_ab = sub.add_parser("add-blog", help="Add a custom RSS/Atom blog feed to config.json (offline-first)")
    p_ab.add_argument("feed_url", help="RSS 2.0 or Atom 1.0 feed URL")
    p_ab.add_argument("--name", default="", help="Display name (defaults to feed domain or probed title)")
    p_ab.add_argument("--site-url", default="", help="Homepage URL (defaults to feed origin or probed link)")
    p_ab.add_argument("--category", choices=("builder", "lab"), default="builder", help="Blog category")
    p_ab.add_argument("--id", default="", help="Optional custom slug ID")
    p_ab.add_argument("--prefer-official-path", action="store_true", help="Prefer 2-segment /blog/<slug> paths when capping")
    p_ab.add_argument("--probe", action="store_true", help="Live-fetch feed XML to validate and auto-fill title/site")
    p_ab.add_argument("--user-dir", default=None, help="Override user state directory")
    p_ab.set_defaults(handler=_cmd_add_blog)

    # 21. mute-blog
    p_mb = sub.add_parser("mute-blog", help="Mute (or --unmute) a blog ID in config.json")
    p_mb.add_argument("blog_id", help="Blog ID slug (e.g. huggingface)")
    p_mb.add_argument("--unmute", action="store_true", help="Remove blog ID from disabled_starter_ids")
    p_mb.add_argument("--user-dir", default=None, help="Override user state directory")
    p_mb.set_defaults(handler=_cmd_mute_blog)

    # 22. prepare-gh-hn
    p_pg = sub.add_parser("prepare-gh-hn", help="Prepare GitHub Trending & Hacker News payload (central feed or live)")
    p_pg.add_argument("--live", action="store_true", help="Force live zero-key fetch from GitHub Trending & HN")
    p_pg.add_argument("--since", choices=("auto", "daily", "weekly"), default=None, help="Override GitHub Trending cadence")
    p_pg.add_argument("--out", default=None, help="Write JSON payload atomically to FILE")
    p_pg.add_argument("--user-dir", default=None, help="Override user state directory")
    p_pg.add_argument("--repo-root", default=None, help="Override repository root for bundled prompts")
    p_pg.set_defaults(handler=_cmd_prepare_gh_hn)

    # 23. record-gh-hn
    p_rg = sub.add_parser("record-gh-hn", help="Record published GitHub/HN URLs (30d) post-draft")
    p_rg.add_argument("draft_file", help="Path to drafted GH-HN Markdown file (or '-' for stdin)")
    p_rg.add_argument("--archive", action="store_true", help="Also archive Markdown digest locally")
    p_rg.add_argument("--user-dir", default=None, help="Override user state directory")
    p_rg.set_defaults(handler=_cmd_record_gh_hn)

    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint returning an integer exit code."""
    _ensure_utf8_streams()
    parser = build_parser()
    args = parser.parse_args(argv)
    handler = getattr(args, "handler", None)
    if not callable(handler):
        parser.print_help()
        return 2
    try:
        return int(handler(args))
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        secrets = _collect_env_secrets()
        raw_u_dir = getattr(args, "user_dir", None)
        try:
            secrets.extend(_collect_env_secrets(load_env_file(_resolve_user_dir(raw_u_dir) / ".env")))
        except Exception:
            pass
        msg = str(exc).strip() or repr(exc)
        print(f"[ERROR] {redact_with_secrets(msg, *secrets)}", file=sys.stderr)
        return 1
