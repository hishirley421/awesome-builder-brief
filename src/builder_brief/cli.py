"""Thin deterministic 6-command CLI (`brief` / `python3 -m builder_brief`)."""

from __future__ import annotations

import argparse
import concurrent.futures
import contextlib
import io
import json
import os
import platform
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlsplit

from builder_brief import __version__
from builder_brief.ai_discovery import PROVIDER_ENV_KEYS, discover_local_engines, probe_rest_models
from builder_brief.blog_fetcher import fetch_blog_feed, record_blog_digest
from builder_brief.config import (
    CENTRAL_FEED_BASE,
    DEFAULT_LOCAL_DIR,
    DEFAULT_USER_DIR,
    _extract_youtube_channel_id,
    add_custom_blog,
    add_custom_youtube_channel,
    apply_user_env,
    delete_source_by_url,
    find_starter_youtube_channel,
    load_config,
    load_env_file,
    resolve_bundled_text,
    resolve_retention_days,
    set_config_value,
)
from builder_brief.config_wizard import run_config_wizard
from builder_brief.drafter import (
    _DEFAULT_BASE_URLS,
    _collect_env_secrets,
    _infer_provider,
    draft_from_payload,
    prepare_blog_deep_payload,
    prepare_yt_payload,
    redact_with_secrets,
    resolve_effective_drafter,
    run_auto,
)
from builder_brief.feed_client import (
    prepare_blogs_payload,
    prepare_gh_hn_payload,
    prepare_morning_payload,
    prepare_podcast_week_payload,
    prepare_x_payload,
    record_morning_digest,
)
from builder_brief.gh_hn_fetcher import record_gh_hn_digest
from builder_brief.io_utils import (
    atomic_json_write,
    atomic_write_text,
    get_thread_session,
    redact_secret_values,
    resolve_tz,
)
from builder_brief.podcast_funnel import resolve_channel_handle
from builder_brief.terminal_ui import (
    WallBreakerProgress,
    build_live_signal_radar_markdown,
    render_config_panel,
    render_config_set_guide,
    render_doctor_panel,
    render_home_screen_interactive,
    render_live_radar_notice,
    render_markdown_for_terminal,
    render_update_panel,
    resolve_terminal_width,
    supports_color,
)
from builder_brief.updater import check_latest_release, run_update
from builder_brief.verify_digest import verify_digest_markdown
from builder_brief.x_fetcher import record_x_digest
from builder_brief.youtube_transcript import (
    YOUTUBE_TRANSCRIPT_IO_SIGNUP_URL,
    _fetch_from_free_source,
    extract_video_id,
    is_youtube_ip_throttled,
)

_REAL_RUN_AUTO = run_auto

_DEMO_SAMPLES = {
    "morning": "sample-morning-brief.md",
    "x": "sample-x-digest.md",
    "gh-hn": "sample-gh-hn.md",
    "blog": "sample-blog-weekly.md",
    "podcast": "sample-podcast-weekly.md",
    "yt": "sample-podcast-deep-nav.md",
    "blog-deep": "sample-blog-deep-dive.md",
}


def _resolve_demo_sample(
    sample_key: str,
    *,
    language: str = "en",
    repo_root: Path | None = None,
) -> tuple[str, str]:
    """Load offline demo sample matching ``language`` when bundled, else EN fallback.

    Returns ``(markdown_text, fallback_lang)`` where ``fallback_lang`` is non-empty
    only when the user requested a non-English language without a bundled offline sample.
    """
    base_file = _DEMO_SAMPLES[sample_key]
    raw_lang = (language or "en").strip()
    low_lang = raw_lang.lower().replace("_", "-")
    stem = base_file[:-3] if base_file.endswith(".md") else base_file

    candidates: list[str] = []
    if low_lang in {"zh", "zh-cn", "zh-hans", "bilingual", "bilingual:zh", "bilingual:zh-cn"}:
        candidates.append(f"{stem}.zh-CN.md")
    elif low_lang and low_lang != "en":
        safe_tag = re.sub(r"[^A-Za-z0-9_-]", "", raw_lang.split(":", 1)[-1])
        if safe_tag:
            candidates.append(f"{stem}.{safe_tag}.md")

    for cand in candidates:
        try:
            return resolve_bundled_text("samples", cand, repo_root=repo_root), ""
        except FileNotFoundError:
            continue

    fallback_lang = "" if low_lang in {"", "en"} else raw_lang
    return resolve_bundled_text("samples", base_file, repo_root=repo_root), fallback_lang

_DOCTOR_DISPLAY_KEYS = (
    "SOCIALDATA_API_KEY",
    "X_BEARER_TOKEN",
    "X_API_PROVIDER",
    "YOUTUBE_DATA_API_KEY",
    "YOUTUBE_TRANSCRIPT_API_KEY",
    "AGENT_CMD",
    "LLM_API_KEY",
    "HTTPS_PROXY",
)

_YT_SOURCE_HOSTS = frozenset(
    {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "music.youtube.com",
        "youtube-nocookie.com",
        "www.youtube-nocookie.com",
        "youtu.be",
        "www.youtu.be",
    }
)

_VALID_CHANNEL_CATEGORIES = ("podcast", "talk", "mixed", "vendor_filtered")
_VALID_BLOG_CATEGORIES = ("builder", "lab")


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
    if out_path:
        atomic_json_write(Path(out_path).expanduser(), data, indent=2)
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2))


def _write_text_output(text: str, out_path: str | None, *, raw: bool = False) -> None:
    if out_path:
        atomic_write_text(Path(out_path).expanduser(), text)
    elif not raw and supports_color(sys.stdout):
        w = resolve_terminal_width(sys.stdout, default=92, min_width=68, max_width=104)
        print(render_markdown_for_terminal(text, width=w, color=True))
    else:
        print(text.rstrip("\n"))


def _resolve_archive_dir(
    cfg: dict[str, Any],
    user_dir_arg: str | None,
    u_dir: Path,
    subdir: str | None = None,
) -> Path:
    local_dir_raw = str((cfg.get("delivery") or {}).get("local_dir") or "").strip()
    if not local_dir_raw or (local_dir_raw == DEFAULT_LOCAL_DIR and user_dir_arg):
        base = u_dir / "digests"
    else:
        base = Path(local_dir_raw).expanduser()
    return (base / subdir) if subdir else base


_BRACKETED_PASTE_RE = re.compile(r"\x1b\[20[01]~")


def _sanitize_pasted_url(raw: str) -> str:
    """Clean pasted or CLI-passed URLs (strip whitespace, paste escapes, accidental quotes or <...>)."""
    cleaned = _BRACKETED_PASTE_RE.sub("", str(raw or "")).strip()
    while len(cleaned) >= 2 and (
        (cleaned[0] == "<" and cleaned[-1] == ">")
        or (cleaned[0] == '"' and cleaned[-1] == '"')
        or (cleaned[0] == "'" and cleaned[-1] == "'")
    ):
        cleaned = cleaned[1:-1].strip()
    return cleaned


def _stdin_is_tty() -> bool:
    isatty_fn = getattr(sys.stdin, "isatty", None)
    if not callable(isatty_fn):
        return False
    try:
        return bool(isatty_fn())
    except Exception:
        return False


def _resolve_or_prompt_url(
    raw_url: str | None,
    *,
    prompt_label: str,
    missing_error: str,
) -> tuple[str | None, int]:
    """Return ``(cleaned_url, 0)``, ``(None, 0)`` on user cancel, or ``(None, 2)`` on non-TTY missing URL."""
    provided = _sanitize_pasted_url(raw_url or "")
    if provided:
        return provided, 0
    if not _stdin_is_tty():
        print(f"[ERROR] {missing_error}", file=sys.stderr)
        return None, 2
    sys.stderr.write(f"{prompt_label} (no quotes needed, Enter to cancel): ")
    flush_err = getattr(sys.stderr, "flush", None)
    if callable(flush_err):
        flush_err()
    line = sys.stdin.readline()
    cleaned = _sanitize_pasted_url(line)
    if not cleaned:
        print("[INFO] Cancelled (no URL entered).", file=sys.stderr)
        return None, 0
    return cleaned, 0


def _detect_deep_target(raw: str) -> tuple[str, str]:
    """Detect whether a `brief deep` target is a YouTube video (`yt`) or blog post (`blog-deep`)."""
    cleaned = _sanitize_pasted_url(raw)
    if not cleaned:
        raise ValueError("Target URL or YouTube video ID must not be empty")
    if extract_video_id(cleaned):
        return ("yt", cleaned)
    return ("blog-deep", cleaned)


def _detect_source_target(raw: str) -> str:
    """Detect whether a `brief source` target is YouTube (`yt`) or Blog RSS/ID (`blog`)."""
    cleaned = _sanitize_pasted_url(raw)
    if not cleaned:
        raise ValueError("Source target must not be empty")
    if cleaned.startswith("@"):
        return "yt"
    if cleaned.startswith("UC") and len(cleaned) == 24 and cleaned[2:].replace("-", "").replace("_", "").isalnum():
        return "yt"
    low = cleaned.lower()
    if "://" in cleaned:
        candidate = cleaned
    elif "youtube.com/" in low or "youtu.be/" in low:
        candidate = f"https://{cleaned}"
    else:
        return "blog"
    try:
        host = (urlsplit(candidate).hostname or "").lower()
    except ValueError:
        return "blog"
    return "yt" if host in _YT_SOURCE_HOSTS else "blog"


def _classify_youtube_probe_error(exc_or_msg: str, *, has_proxy: bool) -> tuple[str, str]:
    """Classify YouTube probe errors into `proxy_or_network` vs `vps_ip_blocked` with remediation."""
    msg = str(exc_or_msg or "")
    if is_youtube_ip_throttled(msg):
        return (
            "vps_ip_blocked",
            "YouTube blocked or throttled this datacenter/VPS IP (HTTP 429 / IpBlocked). "
            f"Run `brief config` to add YOUTUBE_TRANSCRIPT_API_KEY (25 free videos/mo at "
            f"{YOUTUBE_TRANSCRIPT_IO_SIGNUP_URL}, only used on fallback), or configure HTTPS_PROXY / a residential IP.",
        )
    if has_proxy:
        return (
            "proxy_or_network",
            "YouTube connection timed out or reset through HTTPS_PROXY. "
            f"Verify your proxy/TUN tunnel, or run `brief config` to set YOUTUBE_TRANSCRIPT_API_KEY "
            f"(25 free videos/mo at {YOUTUBE_TRANSCRIPT_IO_SIGNUP_URL}).",
        )
    return (
        "proxy_or_network",
        "Network/timeout error reaching YouTube with no HTTPS_PROXY set. "
        "Configure HTTPS_PROXY or enable system TUN mode and retry.",
    )


def _probe_youtube_free(video_id: str = "dQw4w9WgXcQ") -> str:
    _segs, lang, _cov = _fetch_from_free_source(video_id, duration_seconds=0)
    return lang or "en"


def _run_live_signal_radar_with_progress(
    target: str,
    *,
    title: str,
    user_dir: Path,
    live: bool = False,
    include_weekly: bool = False,
    window_override: str | None = None,
    since_override: str | None = None,
    days_override: int | None = None,
    repo_root: Path | None = None,
    out_path: str | None = None,
    raw: bool = False,
    preloaded_payload: dict[str, Any] | None = None,
) -> int:
    """Fetch read-only live cloud JSON and render a localized zero-LLM signal radar."""
    real_stdout = sys.stdout
    real_stderr = sys.stderr

    apply_user_env(user_dir)
    cfg = load_config(user_dir)
    language = str(cfg.get("language") or "en").strip() or "en"

    payload: dict[str, Any]
    if preloaded_payload is not None:
        payload = preloaded_payload
    else:
        with WallBreakerProgress(total_steps=2, title=title, stream=real_stderr) as progress:
            progress.advance("Fetching live cloud feed (0-key, read-only)", completed=1)
            if target == "morning":
                payload = prepare_morning_payload(
                    cfg,
                    include_weekly=include_weekly,
                    live=live,
                    user_dir=user_dir,
                    repo_root=repo_root,
                )
            elif target == "x":
                payload = prepare_x_payload(
                    cfg,
                    user_dir=user_dir,
                    live=live,
                    window_override=window_override,
                    repo_root=repo_root,
                )
            elif target == "gh-hn":
                payload = prepare_gh_hn_payload(
                    cfg,
                    user_dir=user_dir,
                    live=live,
                    since_override=since_override,
                    repo_root=repo_root,
                )
            elif target == "blog":
                payload = prepare_blogs_payload(
                    cfg,
                    user_dir=user_dir,
                    live=live,
                    days_override=days_override,
                    repo_root=repo_root,
                )
            elif target == "podcast-week":
                if days_override is not None and days_override not in (7, 14):
                    raise ValueError("--days for morning podcast must be 7 or 14")
                payload = prepare_podcast_week_payload(
                    cfg,
                    user_dir=user_dir,
                    live=live,
                    days_override=days_override,
                    repo_root=repo_root,
                )
            else:
                raise ValueError(f"Unsupported live radar target: {target!r}")
            progress.finish("Live cloud radar ready")

    if out_path or raw or not supports_color(real_stdout):
        radar_md = build_live_signal_radar_markdown(
            target,
            payload,
            language=language,
            include_notice_quote=True,
        )
        if out_path:
            atomic_write_text(Path(out_path).expanduser(), radar_md)
        else:
            real_stdout.write(radar_md)
            flush_out = getattr(real_stdout, "flush", None)
            if callable(flush_out):
                flush_out()
        return 0

    w = resolve_terminal_width(real_stdout, default=92, min_width=68, max_width=104)
    notice_box = render_live_radar_notice(language=language, target=target, width=w, color=True)
    radar_md = build_live_signal_radar_markdown(
        target,
        payload,
        language=language,
        include_notice_quote=False,
    )
    rendered_md = render_markdown_for_terminal(radar_md, width=w, color=True)
    real_stdout.write(f"{notice_box}\n\n{rendered_md}\n")
    flush_out = getattr(real_stdout, "flush", None)
    if callable(flush_out):
        flush_out()
    return 0


def _run_auto_with_progress(
    target: str,
    *,
    title: str,
    step_label: str,
    done_label: str,
    user_dir: Path,
    live: bool = False,
    url: str | None = None,
    include_weekly: bool = False,
    window_override: str | None = None,
    since_override: str | None = None,
    days_override: int | None = None,
    prefer_free: bool = True,
    repo_root: Path | None = None,
    out_path: str | None = None,
    raw: bool = False,
) -> int:
    real_stdout = sys.stdout
    real_stderr = sys.stderr

    # When running unmocked headless CLI with no drafter configured:
    # - `brief morning [scope]` seamlessly renders today's read-only Live Cloud Signal Radar
    #   with an upfront localized setup notice + `--demo` preview hint (exit 0).
    # - `brief deep <url>` fails fast before heavy transcript/article fetches (exit 1).
    drafter_info: tuple[str, str] | None = None
    if run_auto is _REAL_RUN_AUTO:
        drafter_info = resolve_effective_drafter(user_dir)
        if drafter_info is None:
            if target in ("morning", "x", "gh-hn", "blog", "podcast-week"):
                return _run_live_signal_radar_with_progress(
                    target,
                    title=title,
                    user_dir=user_dir,
                    live=live,
                    include_weekly=include_weekly,
                    window_override=window_override,
                    since_override=since_override,
                    days_override=days_override,
                    repo_root=repo_root,
                    out_path=out_path,
                    raw=raw,
                )
            print(
                "[ERROR] No headless drafter configured: run `brief config` to pick a local AI CLI or API key.\n"
                "  • Or set AGENT_CMD / LLM_API_KEY in ~/.awesome-builder-brief/.env\n"
                "  • Or fetch live zero-key data as JSON now: brief deep <url> --prepare\n"
                "  • Or preview an AI-compiled demo now: brief deep --demo",
                file=real_stderr,
            )
            return 1
        if drafter_info[0] == "auto_agent_cmd" and supports_color(real_stderr):
            print(
                f"[INFO] Auto-detected local agent CLI: {drafter_info[1]} "
                "(run `brief config` to choose a different engine/model).",
                file=real_stderr,
            )
        elif drafter_info[0] == "auto_env_key" and supports_color(real_stderr):
            print(
                f"[INFO] Auto-detected local API key provider: {drafter_info[1]} "
                "(run `brief config` to choose a different engine/model).",
                file=real_stderr,
            )

    out_buf = io.StringIO()
    err_buf = io.StringIO()
    rc = 1
    run_outcome: dict[str, Any] = {}

    try:
        with WallBreakerProgress(total_steps=100, title=title, stream=real_stderr) as progress:
            progress.update(5, step_label, boost_velocity=1.2)
            with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                auto_kwargs: dict[str, Any] = {
                    "user_dir": user_dir,
                    "live": live,
                    "url": url,
                    "include_weekly": include_weekly,
                    "repo_root": repo_root,
                }
                if window_override is not None:
                    auto_kwargs["window_override"] = window_override
                if since_override is not None:
                    auto_kwargs["since_override"] = since_override
                if days_override is not None:
                    auto_kwargs["days_override"] = days_override
                if not prefer_free:
                    auto_kwargs["prefer_free"] = False
                if run_auto is _REAL_RUN_AUTO:
                    auto_kwargs["outcome"] = run_outcome
                    auto_kwargs["on_progress"] = lambda pct, msg: progress.update(pct, msg, boost_velocity=1.8)
                rc = run_auto(target, **auto_kwargs)
            if rc == 0:
                progress.finish(done_label)
            else:
                progress.note("ERR", "Brief generation failed")
    finally:
        captured_err = err_buf.getvalue()
        if captured_err:
            real_stderr.write(captured_err)
            flush_err = getattr(real_stderr, "flush", None)
            if callable(flush_err):
                flush_err()

    if (
        rc != 0
        and drafter_info is not None
        and drafter_info[0] == "auto_agent_cmd"
        and run_outcome.get("stage") == "draft"
        and target in ("morning", "x", "gh-hn", "blog", "podcast-week")
    ):
        print(
            "[WARN] Auto-detected CLI failed; falling back to 0-key live cloud radar. "
            "Run 'brief config' to choose an active AI engine.",
            file=real_stderr,
        )
        return _run_live_signal_radar_with_progress(
            target,
            title=title,
            user_dir=user_dir,
            live=live,
            include_weekly=include_weekly,
            window_override=window_override,
            since_override=since_override,
            days_override=days_override,
            repo_root=repo_root,
            out_path=out_path,
            raw=raw,
            preloaded_payload=run_outcome.get("payload") if isinstance(run_outcome.get("payload"), dict) else None,
        )

    captured_out = out_buf.getvalue()
    if out_path:
        if rc == 0:
            atomic_write_text(Path(out_path).expanduser(), captured_out)
    elif captured_out:
        if not raw and supports_color(real_stdout):
            w = resolve_terminal_width(real_stdout, default=92, min_width=68, max_width=104)
            real_stdout.write(render_markdown_for_terminal(captured_out, width=w, color=True) + "\n")
        else:
            real_stdout.write(captured_out)
        flush_out = getattr(real_stdout, "flush", None)
        if callable(flush_out):
            flush_out()

    return rc


def _resolve_demo_language(args: argparse.Namespace) -> str:
    explicit = (getattr(args, "lang", None) or "").strip()
    if explicit:
        return explicit
    try:
        cfg = load_config(_resolve_user_dir(getattr(args, "user_dir", None)))
        return str(cfg.get("language") or "en").strip() or "en"
    except Exception:
        return "en"


def _cmd_morning(args: argparse.Namespace) -> int:
    scope = (args.scope or "").strip().lower() or None
    repo_root = _resolve_repo_root(args.repo_root)
    raw_flag = bool(getattr(args, "raw", False))

    if args.demo:
        sample_key = scope or "morning"
        demo_lang = _resolve_demo_language(args)
        text, fallback_lang = _resolve_demo_sample(sample_key, language=demo_lang, repo_root=repo_root)
        if fallback_lang and supports_color(sys.stderr):
            print(
                f"[INFO] Offline --demo ships bundled EN/ZH samples; live runs draft in your configured language ({fallback_lang}).",
                file=sys.stderr,
            )
        _write_text_output(text, args.out, raw=raw_flag)
        return 0

    u_dir = _resolve_user_dir(args.user_dir)
    if args.prepare:
        apply_user_env(u_dir)
        cfg = load_config(u_dir)
        if scope is None:
            payload = prepare_morning_payload(
                cfg,
                include_weekly=bool(args.include_weekly),
                live=bool(args.live),
                user_dir=u_dir,
                repo_root=repo_root,
            )
        elif scope == "x":
            payload = prepare_x_payload(
                cfg,
                user_dir=u_dir,
                live=bool(args.live),
                window_override=args.window,
                repo_root=repo_root,
            )
        elif scope == "gh-hn":
            payload = prepare_gh_hn_payload(
                cfg,
                user_dir=u_dir,
                live=bool(args.live),
                since_override=args.since,
                repo_root=repo_root,
            )
        elif scope == "blog":
            payload = prepare_blogs_payload(
                cfg,
                user_dir=u_dir,
                live=bool(args.live),
                days_override=args.days,
                repo_root=repo_root,
            )
        elif scope == "podcast":
            if args.days is not None and args.days not in (7, 14):
                raise ValueError("--days for morning podcast must be 7 or 14")
            payload = prepare_podcast_week_payload(
                cfg,
                user_dir=u_dir,
                live=bool(args.live),
                days_override=args.days,
                repo_root=repo_root,
            )
        else:
            raise ValueError(f"Unsupported morning scope: {scope!r}")
        _write_json_output(payload, args.out)
        return 0

    if args.record:
        if not args.input:
            raise ValueError("--input is required with --record (use '-' for stdin)")
        cfg = load_config(u_dir)
        draft_text = _read_text_input(args.input)
        tz_name = str(cfg.get("timezone") or "UTC")
        retention_days = resolve_retention_days(cfg)
        if scope is None:
            archive_dir = _resolve_archive_dir(cfg, args.user_dir, u_dir) if args.archive else None
            summary = record_morning_digest(
                draft_text,
                u_dir / "state",
                tz_name=tz_name,
                archive_dir=archive_dir,
                retention_days=retention_days,
                included_weekly=True if args.include_weekly else None,
            )
        elif scope == "x":
            archive_dir = _resolve_archive_dir(cfg, args.user_dir, u_dir, "x") if args.archive else None
            summary = record_x_digest(
                draft_text,
                u_dir / "state",
                tz_name=tz_name,
                archive_dir=archive_dir,
                retention_days=retention_days,
            )
        elif scope == "gh-hn":
            archive_dir = _resolve_archive_dir(cfg, args.user_dir, u_dir, "gh-hn") if args.archive else None
            summary = record_gh_hn_digest(
                draft_text,
                u_dir / "state",
                tz_name=tz_name,
                archive_dir=archive_dir,
                retention_days=retention_days,
            )
        elif scope == "blog":
            archive_dir = _resolve_archive_dir(cfg, args.user_dir, u_dir, "blog-weekly") if args.archive else None
            summary = record_blog_digest(
                draft_text,
                u_dir / "state",
                tz_name=tz_name,
                archive_dir=archive_dir,
                retention_days=retention_days,
            )
        elif scope == "podcast":
            summary = {"recorded": 0, "scope": "podcast"}
        else:
            raise ValueError(f"Unsupported morning scope: {scope!r}")
        _write_json_output(summary, args.out)
        return 0

    if args.input:
        apply_user_env(u_dir)
        payload = json.loads(_read_text_input(args.input))
        if not isinstance(payload, dict):
            raise ValueError("Input payload must be a JSON object")
        draft_kind = "podcast-week" if scope == "podcast" else (scope or str(payload.get("kind") or "morning"))
        draft_md = draft_from_payload(draft_kind, payload)
        _write_text_output(draft_md, args.out, raw=raw_flag)
        return 0

    target = "podcast-week" if scope == "podcast" else (scope or "morning")
    return _run_auto_with_progress(
        target,
        title=f"Morning Brief ({target})",
        step_label="Preparing, drafting & verifying brief",
        done_label="Brief ready",
        user_dir=u_dir,
        live=bool(args.live),
        include_weekly=bool(args.include_weekly),
        window_override=args.window,
        since_override=args.since,
        days_override=args.days,
        repo_root=repo_root,
        out_path=args.out,
        raw=raw_flag,
    )


def _cmd_deep(args: argparse.Namespace) -> int:
    repo_root = _resolve_repo_root(args.repo_root)
    raw_flag = bool(getattr(args, "raw", False))

    if args.demo:
        if args.url is None:
            kind = "yt"
        else:
            raw_demo = args.url.strip()
            low_demo = raw_demo.lower()
            if low_demo in {"yt", "youtube"}:
                kind = "yt"
            elif low_demo in {"blog", "blog-deep"}:
                kind = "blog-deep"
            elif "://" in raw_demo or extract_video_id(raw_demo) is not None:
                kind = _detect_deep_target(raw_demo)[0]
            else:
                raise ValueError(f"Unsupported demo target: {args.url!r}. Use 'yt' or 'blog'.")
        demo_lang = _resolve_demo_language(args)
        text, fallback_lang = _resolve_demo_sample(kind, language=demo_lang, repo_root=repo_root)
        if fallback_lang and supports_color(sys.stderr):
            print(
                f"[INFO] Offline --demo ships bundled EN/ZH samples; live runs draft in your configured language ({fallback_lang}).",
                file=sys.stderr,
            )
        _write_text_output(text, args.out, raw=raw_flag)
        return 0

    if args.verify:
        if not args.meta:
            raise ValueError("--meta is required with --verify")
        if not args.input:
            raise ValueError("--input is required with --verify (use '-' for stdin)")
        draft_text = _read_text_input(args.input)
        meta = json.loads(Path(args.meta).expanduser().read_text(encoding="utf-8"))
        if not isinstance(meta, dict):
            raise ValueError("Metadata file must contain a JSON object")

        meta_kind = str(meta.get("kind") or "").strip().lower()
        if meta_kind == "blog-deep" or (not meta.get("video_id") and meta.get("url")):
            ok, errors = verify_digest_markdown("blog-deep", draft_text, meta)
            ident = str(meta.get("url") or "")
        else:
            ok, errors = verify_digest_markdown("yt", draft_text, meta)
            ident = str(meta.get("video_id") or "").strip()

        if ok:
            _write_json_output(
                {
                    "ok": True,
                    "target": ident,
                    "video_id": str(meta.get("video_id") or ""),
                    "errors": [],
                },
                args.out,
            )
            return 0
        for err in errors:
            print(f"[FAIL] {redact_with_secrets(err)}", file=sys.stderr)
        return 1

    u_dir = _resolve_user_dir(args.user_dir)
    if args.prepare:
        if not args.url:
            raise ValueError("A YouTube URL/ID or blog URL is required with --prepare")
        apply_user_env(u_dir)
        kind, target_url = _detect_deep_target(args.url)
        if kind == "yt":
            payload = prepare_yt_payload(
                target_url,
                prefer_free=bool(args.prefer_free),
                user_dir=u_dir,
                repo_root=repo_root,
            )
        else:
            payload = prepare_blog_deep_payload(
                target_url,
                user_dir=u_dir,
                repo_root=repo_root,
            )
        _write_json_output(payload, args.out)
        return 0

    if args.input:
        apply_user_env(u_dir)
        payload = json.loads(_read_text_input(args.input))
        if not isinstance(payload, dict):
            raise ValueError("Input payload must be a JSON object")
        kind = str(payload.get("kind") or "").strip().lower()
        if kind not in ("yt", "blog-deep"):
            if args.url:
                kind, _ = _detect_deep_target(args.url)
            else:
                kind = "yt" if payload.get("video_id") else "blog-deep"
        draft_md = draft_from_payload(kind, payload)
        _write_text_output(draft_md, args.out, raw=raw_flag)
        return 0

    raw_target, rc = _resolve_or_prompt_url(
        args.url,
        prompt_label="Paste a YouTube or blog URL",
        missing_error=(
            'A YouTube URL/ID or blog URL is required for `brief deep` '
            '(tip: quote URLs containing "?" in zsh, e.g. brief deep "https://...", '
            "or run bare `brief deep` interactively to paste)"
        ),
    )
    if raw_target is None:
        return rc

    kind, target_url = _detect_deep_target(raw_target)
    return _run_auto_with_progress(
        kind,
        title=f"Deep Dive ({kind})",
        step_label="Fetching & analyzing target",
        done_label="Deep dive ready",
        user_dir=u_dir,
        url=target_url,
        prefer_free=bool(args.prefer_free),
        repo_root=repo_root,
        out_path=args.out,
        raw=raw_flag,
    )


def _cmd_source_add(args: argparse.Namespace) -> int:
    source_url, rc = _resolve_or_prompt_url(
        args.url,
        prompt_label="Paste a YouTube channel or blog RSS URL to add",
        missing_error=(
            'A YouTube channel URL or blog URL is required for `brief source add` '
            '(tip: quote URLs containing "?" in zsh, or run bare `brief source add` interactively)'
        ),
    )
    if source_url is None:
        return rc

    u_dir = _resolve_user_dir(args.user_dir)
    repo_root = _resolve_repo_root(getattr(args, "repo_root", None))
    apply_user_env(u_dir)
    kind = args.source_type or _detect_source_target(source_url)

    if kind == "yt":
        cat_arg: str | None = None
        if args.category is not None:
            cat_arg = args.category.strip().lower()
            if cat_arg not in _VALID_CHANNEL_CATEGORIES:
                raise ValueError(
                    f"Invalid YouTube channel category {args.category!r} "
                    f"(expected one of: {', '.join(_VALID_CHANNEL_CATEGORIES)})"
                )
        starter_yt = find_starter_youtube_channel(
            source_url,
            channel_id=args.channel_id or "",
            repo_root=repo_root,
        )
        cid = (args.channel_id or "").strip() or _extract_youtube_channel_id(source_url)
        if not cid and starter_yt is not None:
            cid = str(starter_yt.get("channel_id") or "").strip()
        if not cid:
            resolved = resolve_channel_handle(source_url)
            if not resolved:
                raise RuntimeError(f"Could not resolve YouTube channel ID for {source_url!r}")
            cid = resolved
        _cfg, entry, saved_path = add_custom_youtube_channel(
            source_url,
            channel_id=cid,
            name=args.name or "",
            category=cat_arg,
            weight=args.weight,
            light_ai_filter=bool(args.light_ai_filter),
            user_dir=u_dir,
            repo_root=repo_root,
        )
        _write_json_output({"kind": "yt", "added": entry, "path": str(saved_path)}, None)
        return 0

    cat_blog_arg: str | None = None
    if args.category is not None:
        cat_blog_arg = args.category.strip().lower()
        if cat_blog_arg not in _VALID_BLOG_CATEGORIES:
            raise ValueError(
                f"Invalid blog category {args.category!r} (expected one of: {', '.join(_VALID_BLOG_CATEGORIES)})"
            )
    name = (args.name or "").strip()
    site_url = (args.site_url or "").strip()
    if args.probe:
        meta, _entries = fetch_blog_feed(
            {"id": args.id or "probe", "feed_url": source_url, "category": cat_blog_arg or "builder"}
        )
        if not name and meta.get("title"):
            name = meta["title"]
        if not site_url and meta.get("site_url"):
            site_url = meta["site_url"]
    _cfg, entry, saved_path = add_custom_blog(
        source_url,
        name=name,
        site_url=site_url,
        category=cat_blog_arg,
        blog_id=args.id or "",
        prefer_official_path=bool(args.prefer_official_path),
        user_dir=u_dir,
        repo_root=repo_root,
    )
    _write_json_output({"kind": "blog", "added": entry, "path": str(saved_path)}, None)
    return 0


def _cmd_source_delete(args: argparse.Namespace) -> int:
    source_url, rc = _resolve_or_prompt_url(
        args.url,
        prompt_label="Paste a YouTube channel or blog URL to delete",
        missing_error=(
            'A YouTube channel URL or blog URL is required for `brief source delete` '
            '(tip: quote URLs containing "?" in zsh, or run bare `brief source delete` interactively)'
        ),
    )
    if source_url is None:
        return rc

    u_dir = _resolve_user_dir(args.user_dir)
    repo_root = _resolve_repo_root(getattr(args, "repo_root", None))
    _cfg, result, saved_path = delete_source_by_url(source_url, user_dir=u_dir, repo_root=repo_root)
    _write_json_output({"deleted": result, "path": str(saved_path)}, None)
    return 0


def _cmd_config(args: argparse.Namespace) -> int:
    u_dir = _resolve_user_dir(args.user_dir)
    if args.config_action is None:
        return run_config_wizard(u_dir)
    if args.config_action == "show":
        cfg = load_config(u_dir)
        if args.json:
            _write_json_output(cfg, None)
        else:
            w = resolve_terminal_width(sys.stdout, default=88, min_width=72, max_width=104)
            print(render_config_panel(cfg, version=__version__, color=supports_color(sys.stdout), width=w))
        return 0
    if args.config_action == "set":
        if not args.key:
            w = resolve_terminal_width(sys.stdout, default=88, min_width=72, max_width=104)
            print(render_config_set_guide(version=__version__, color=supports_color(sys.stdout), width=w))
            return 0
        if args.value is None:
            print(
                f"[ERROR] Missing value for '{args.key}'. "
                "Usage: brief config set <key> <value> (run `brief config set` to view supported keys).",
                file=sys.stderr,
            )
            return 2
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


def _scrub_doctor_text(val: Any, secret_values: list[str]) -> str:
    return redact_secret_values(str(val), *secret_values, include_generic=False)


def _should_run_doctor_online(env: Mapping[str, str] | None = None) -> bool:
    """Return True unless CI or BUILDER_BRIEF_OFFLINE is truthy."""
    env_map = os.environ if env is None else env
    for flag in ("CI", "BUILDER_BRIEF_OFFLINE"):
        if (env_map.get(flag) or "").strip().lower() in ("1", "true", "yes", "on"):
            return False
    return True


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
            cfg_status = f"valid ({_scrub_doctor_text(cfg_path, secret_values)})"
    except Exception as exc:
        cfg_ok = False
        cfg_status = f"INVALID ({_scrub_doctor_text(exc, secret_values)})"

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

    run_online = _should_run_doctor_online(eff_env)
    has_paid_yt = bool((eff_env.get("YOUTUBE_TRANSCRIPT_API_KEY") or "").strip())
    has_proxy = bool((eff_env.get("HTTPS_PROXY") or eff_env.get("HTTP_PROXY") or "").strip())
    has_drafter = bool((eff_env.get("AGENT_CMD") or "").strip() or (eff_env.get("LLM_API_KEY") or "").strip())
    no_auto = (eff_env.get("BUILDER_BRIEF_NO_AUTO_AGENT") or "").strip().lower() in ("1", "true", "yes", "on")

    discovered: list[Any] = []
    connectivity: list[dict[str, Any]] = []
    update_info: dict[str, Any] = {}
    online_ok = True

    if not run_online:
        discovered = discover_local_engines(eff_env, check_auth=False)
        update_info = check_latest_release(user_dir=u_dir, current_version=__version__, allow_network=False)
    else:
        http_checks = (
            ("central_feed", f"{CENTRAL_FEED_BASE}/feed-x.json"),
            ("central_blogs", f"{CENTRAL_FEED_BASE}/feed-blogs.json"),
            ("central_gh_hn", f"{CENTRAL_FEED_BASE}/feed-gh-hn.json"),
            ("youtube", "https://www.youtube.com/"),
        )
        llm_key = (eff_env.get("LLM_API_KEY") or "").strip()

        def _check_http_probe(label: str, check_url: str) -> dict[str, Any]:
            sess = get_thread_session()
            resp = None
            try:
                resp = sess.get(check_url, timeout=10, stream=True)
                status = int(getattr(resp, "status_code", 0) or 0)
                if 200 <= status < 400:
                    return {"label": label, "ok": True, "detail": f"HTTP {status}"}
                entry: dict[str, Any] = {"label": label, "ok": False, "detail": f"HTTP {status}"}
                if label == "youtube":
                    cat, rem = _classify_youtube_probe_error(f"HTTP {status}", has_proxy=has_proxy)
                    entry["category"] = cat
                    entry["remediation"] = rem
                return entry
            except Exception as exc:
                err_str = _scrub_doctor_text(exc, secret_values)
                entry = {"label": label, "ok": False, "detail": err_str}
                if label == "youtube":
                    cat, rem = _classify_youtube_probe_error(err_str, has_proxy=has_proxy)
                    entry["category"] = cat
                    entry["remediation"] = rem
                return entry
            finally:
                close_fn = getattr(resp, "close", None)
                if callable(close_fn):
                    try:
                        close_fn()
                    except Exception:
                        pass

        def _check_yt_captions_probe() -> dict[str, Any]:
            try:
                lang = _probe_youtube_free()
                return {"label": "youtube_captions", "ok": True, "detail": f"free captions ok ({lang})"}
            except Exception as exc:
                err_str = _scrub_doctor_text(exc, secret_values)
                cat, rem = _classify_youtube_probe_error(err_str, has_proxy=has_proxy)
                if cat == "vps_ip_blocked" and has_paid_yt:
                    return {
                        "label": "youtube_captions",
                        "ok": True,
                        "detail": "free captions throttled on this IP; YOUTUBE_TRANSCRIPT_API_KEY fallback configured",
                        "category": "vps_ip_blocked_with_fallback",
                    }
                detail_str = (
                    "free captions blocked/throttled by YouTube on this IP (IpBlocked / HTTP 429)"
                    if cat == "vps_ip_blocked"
                    else err_str
                )
                return {
                    "label": "youtube_captions",
                    "ok": False,
                    "detail": detail_str,
                    "category": cat,
                    "remediation": rem,
                }

        def _check_llm_endpoint_probe() -> dict[str, Any]:
            try:
                llm_prov = _infer_provider(
                    eff_env.get("LLM_PROVIDER") or "",
                    eff_env.get("LLM_BASE_URL") or "",
                    eff_env.get("LLM_MODEL") or "",
                )
            except ValueError:
                llm_prov = "openai"
            llm_base = (eff_env.get("LLM_BASE_URL") or "").strip().rstrip("/") or _DEFAULT_BASE_URLS[llm_prov]
            llm_host = (urlsplit(llm_base).hostname or llm_base).lower()
            probe = probe_rest_models(llm_prov, llm_key, llm_base, timeout=15.0)
            if probe.ok:
                count_note = f"{len(probe.models)} models" if probe.models else "HTTP 200"
                return {"label": "llm_endpoint", "ok": True, "detail": f"{llm_host} ({count_note})"}
            return {
                "label": "llm_endpoint",
                "ok": False,
                "detail": f"{llm_host} {_scrub_doctor_text(probe.error, secret_values)}",
                "remediation": "Verify LLM_API_KEY and LLM_BASE_URL by re-running `brief config`.",
            }

        conn_order = [lbl for lbl, _ in http_checks] + ["youtube_captions"]
        if llm_key:
            conn_order.append("llm_endpoint")
        pending_order = ["ai_engines", "update_check", *conn_order]
        pending_tags: set[str] = set(pending_order)
        total_probes = len(pending_order)
        conn_results: dict[str, dict[str, Any]] = {}

        show_doctor_progress = (not args.json) and supports_color(sys.stderr)
        progress_ctx: Any = (
            WallBreakerProgress(total_steps=total_probes, title="BRIEF Doctor", stream=sys.stderr)
            if show_doctor_progress
            else contextlib.nullcontext(None)
        )

        with progress_ctx as doc_progress:
            if doc_progress is not None:
                doc_progress.update(0, "Checking AI engines & live connectivity", boost_velocity=1.0)
            with ThreadPoolExecutor(max_workers=min(9, total_probes)) as pool:
                fut_map: dict[concurrent.futures.Future[Any], str] = {}
                fut_map[pool.submit(discover_local_engines, eff_env, check_auth=True)] = "ai_engines"
                fut_map[
                    pool.submit(
                        check_latest_release,
                        user_dir=u_dir,
                        current_version=__version__,
                        allow_network=True,
                        session_factory=get_thread_session,
                    )
                ] = "update_check"
                for lbl, check_url in http_checks:
                    fut_map[pool.submit(_check_http_probe, lbl, check_url)] = lbl
                fut_map[pool.submit(_check_yt_captions_probe)] = "youtube_captions"
                if llm_key:
                    fut_map[pool.submit(_check_llm_endpoint_probe)] = "llm_endpoint"

                done_count = 0
                for fut in concurrent.futures.as_completed(fut_map):
                    tag = fut_map[fut]
                    done_count += 1
                    pending_tags.discard(tag)
                    try:
                        res_val = fut.result()
                    except Exception as exc:
                        if tag == "ai_engines":
                            res_val = []
                        elif tag == "update_check":
                            res_val = {
                                "status": "unavailable",
                                "current_version": __version__,
                                "latest_version": None,
                                "update_available": False,
                                "cached": False,
                                "checked_at": None,
                            }
                        else:
                            res_val = {"label": tag, "ok": False, "detail": _scrub_doctor_text(exc, secret_values)}
                    if tag == "ai_engines":
                        discovered = list(res_val)
                    elif tag == "update_check":
                        update_info = res_val if isinstance(res_val, dict) else {}
                    else:
                        conn_results[tag] = res_val
                    if doc_progress is not None:
                        remaining = [t for t in pending_order if t in pending_tags]
                        if remaining and len(remaining) <= 2:
                            status_lbl = f"Waiting on {', '.join(remaining)} ({done_count}/{total_probes})"
                        elif remaining:
                            status_lbl = f"Checked {tag} ({done_count}/{total_probes})"
                        else:
                            status_lbl = f"All {total_probes} checks done"
                        doc_progress.advance(status_lbl, completed=done_count)
            if doc_progress is not None:
                doc_progress.finish("Doctor scan complete")

        for lbl in conn_order:
            entry = conn_results.get(lbl)
            if entry is not None:
                connectivity.append(entry)
                if not entry.get("ok"):
                    online_ok = False

    ai_engines: list[dict[str, Any]] = [
        {
            "kind": eng.kind,
            "id": eng.id,
            "vendor": eng.vendor,
            "label": eng.label,
            "status": eng.status,
            "detail": _scrub_doctor_text(eng.detail, secret_values),
        }
        for eng in discovered
    ]

    optional_keys = {key: bool((eff_env.get(key) or "").strip()) for key in _DOCTOR_DISPLAY_KEYS}
    for v_key in PROVIDER_ENV_KEYS:
        if (eff_env.get(v_key) or "").strip():
            optional_keys[v_key] = True

    llm_info = {
        "LLM_PROVIDER": _scrub_doctor_text((eff_env.get("LLM_PROVIDER") or "").strip() or "auto", secret_values),
        "LLM_MODEL": _scrub_doctor_text((eff_env.get("LLM_MODEL") or "").strip() or "default", secret_values),
        "LLM_REASONING_EFFORT": _scrub_doctor_text(
            (eff_env.get("LLM_REASONING_EFFORT") or "").strip() or "default", secret_values
        ),
        "LLM_BASE_URL": _scrub_doctor_text((eff_env.get("LLM_BASE_URL") or "").strip() or "default", secret_values),
    }

    notes: list[str] = []
    if not has_paid_yt and not has_proxy:
        notes.append(
            "Free YouTube captions work directly on residential IPs; for `brief deep` on cloud/VPS/proxy IPs, "
            f"run `brief config` to add YOUTUBE_TRANSCRIPT_API_KEY (25 free videos/mo at {YOUTUBE_TRANSCRIPT_IO_SIGNUP_URL}, "
            "only used on fallback) or set HTTPS_PROXY."
        )
    if not has_drafter:
        ready_cli = None if no_auto else next((e for e in discovered if e.kind == "cli" and e.status == "ready"), None)
        ready_key = None if no_auto else next((e for e in discovered if e.kind == "env_key" and e.status == "ready"), None)
        if ready_cli is not None:
            notes.append(
                f"Auto-detected local CLI '{ready_cli.id}' (`{ready_cli.command}`); "
                "standalone `brief morning` / `brief deep` reuse it automatically "
                "(run `brief config` to pin a model, effort, or API key)."
            )
        elif ready_key is not None:
            notes.append(
                f"Auto-detected local API key ({ready_key.env_var}) for {ready_key.vendor}; "
                "run `brief config` to pick a model & Thinking Effort or switch engines."
            )
        else:
            notes.append(
                "0-key mode ready (`brief morning` renders live cloud signal radar). "
                "For AI-compiled digests, run `brief config` to connect a local AI subscription or API key "
                "(or set AGENT_CMD / LLM_API_KEY in ~/.awesome-builder-brief/.env)."
            )
    if not cfg_path.is_file():
        notes.append(
            f"Output language is '{language}' ({tz_name}). Run `brief config` for interactive setup "
            "(or `brief config set language <lang>`)."
        )

    overall_ok = py_ok and cfg_ok and online_ok
    report: dict[str, Any] = {
        "version": __version__,
        "python_version": platform.python_version(),
        "python_ok": py_ok,
        "user_dir": _scrub_doctor_text(u_dir, secret_values),
        "config_status": cfg_status,
        "config_ok": cfg_ok,
        "timezone": tz_name,
        "resolved_tz": str(resolved_tz),
        "language": language,
        "modes": {
            "x": x_mode,
            "podcast": p_mode,
            "blog": b_mode,
            "gh_hn": g_mode,
            "delivery": d_mode,
        },
        "retention_days": retention_days,
        "retention_label": retention_label,
        "ai_engines": ai_engines,
        "optional_keys": optional_keys,
        "llm": llm_info,
        "connectivity": connectivity,
        "update": update_info,
        "notes": notes,
        "overall_ok": overall_ok,
    }

    if args.json:
        _write_json_output(report, None)
    else:
        w = resolve_terminal_width(sys.stdout, default=88, min_width=72, max_width=104)
        print(render_doctor_panel(report, version=__version__, color=supports_color(sys.stdout), width=w))
    return 0 if overall_ok else 1


def _cmd_update(args: argparse.Namespace) -> int:
    u_dir = _resolve_user_dir(args.user_dir)
    repo_root = _resolve_repo_root(args.repo_root)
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
    allow_network = _should_run_doctor_online(eff_env)
    result = run_update(
        repo_root=repo_root,
        user_dir=u_dir,
        check_only=bool(args.check),
        allow_network=allow_network,
        session_factory=get_thread_session,
    )
    result["message"] = _scrub_doctor_text(result.get("message", ""), secret_values)
    if args.json:
        _write_json_output(result, None)
    else:
        w = resolve_terminal_width(sys.stdout, default=88, min_width=72, max_width=104)
        print(render_update_panel(result, version=__version__, color=supports_color(sys.stdout), width=w))
    return 0 if result.get("ok") else 1


def build_parser() -> argparse.ArgumentParser:
    """Construct the clean 6-command `brief` CLI parser."""
    parser = argparse.ArgumentParser(
        prog="brief",
        description="Awesome Builder Brief CLI (morning, deep, source, config, doctor, update)",
    )
    sub = parser.add_subparsers(dest="command", required=False)

    # 1. morning
    p_mo = sub.add_parser("morning", help="Run or demo the Morning Brief (or a single source)")
    p_mo.add_argument(
        "scope",
        nargs="?",
        choices=("x", "gh-hn", "blog", "podcast"),
        default=None,
        help="Optional single-source scope (omit for unified Morning Brief)",
    )
    p_mo.add_argument("--include-weekly", action="store_true", help="Include weekly Podcast + Blog radar on any day")
    p_mo.add_argument("--live", action="store_true", help="Force live BYOK fetch")
    p_mo.add_argument("--window", choices=("daily", "weekly"), default=None, help=argparse.SUPPRESS)
    p_mo.add_argument("--days", type=int, choices=(1, 3, 7, 14), default=None, help=argparse.SUPPRESS)
    p_mo.add_argument("--since", choices=("auto", "daily", "weekly"), default=None, help=argparse.SUPPRESS)
    mo_mode = p_mo.add_mutually_exclusive_group()
    mo_mode.add_argument("--demo", action="store_true", help="Print bundled offline sample Markdown brief")
    mo_mode.add_argument("--prepare", action="store_true", help=argparse.SUPPRESS)
    mo_mode.add_argument("--record", action="store_true", help=argparse.SUPPRESS)
    p_mo.add_argument("--archive", action="store_true", help=argparse.SUPPRESS)
    p_mo.add_argument("--input", default=None, help=argparse.SUPPRESS)
    p_mo.add_argument("--out", default=None, help="Write output atomically to FILE")
    p_mo.add_argument("--lang", default=None, help=argparse.SUPPRESS)
    p_mo.add_argument("--raw", action="store_true", help=argparse.SUPPRESS)
    p_mo.add_argument("--user-dir", default=None, help=argparse.SUPPRESS)
    p_mo.add_argument("--repo-root", default=None, help=argparse.SUPPRESS)
    p_mo.set_defaults(handler=_cmd_morning)

    # 2. deep
    p_dp = sub.add_parser("deep", help="Deep-dive a YouTube video or engineering blog URL")
    p_dp.add_argument("url", nargs="?", default=None, help="YouTube video URL/ID or public engineering blog URL")
    tx_grp = p_dp.add_mutually_exclusive_group()
    tx_grp.add_argument("--prefer-free", dest="prefer_free", action="store_true", help=argparse.SUPPRESS)
    tx_grp.add_argument("--prefer-paid", dest="prefer_free", action="store_false", help=argparse.SUPPRESS)
    p_dp.set_defaults(prefer_free=True)
    dp_mode = p_dp.add_mutually_exclusive_group()
    dp_mode.add_argument("--demo", action="store_true", help="Print bundled offline Deep-Dive sample Markdown")
    dp_mode.add_argument("--prepare", action="store_true", help=argparse.SUPPRESS)
    dp_mode.add_argument("--verify", action="store_true", help=argparse.SUPPRESS)
    p_dp.add_argument("--meta", default=None, help=argparse.SUPPRESS)
    p_dp.add_argument("--input", default=None, help=argparse.SUPPRESS)
    p_dp.add_argument("--out", default=None, help="Write output atomically to FILE")
    p_dp.add_argument("--lang", default=None, help=argparse.SUPPRESS)
    p_dp.add_argument("--raw", action="store_true", help=argparse.SUPPRESS)
    p_dp.add_argument("--user-dir", default=None, help=argparse.SUPPRESS)
    p_dp.add_argument("--repo-root", default=None, help=argparse.SUPPRESS)
    p_dp.set_defaults(handler=_cmd_deep)

    # 3. source
    p_src = sub.add_parser("source", help="Add or delete custom YouTube / blog URLs")
    src_sub = p_src.add_subparsers(dest="source_action", required=True)

    p_sa = src_sub.add_parser("add", help="Add a YouTube channel URL or RSS/Atom blog URL")
    p_sa.add_argument("url", nargs="?", default=None, help="YouTube channel URL (or @handle) or RSS/Atom blog URL (omit to paste)")
    p_sa.add_argument("--type", dest="source_type", choices=("yt", "blog"), default=None, help=argparse.SUPPRESS)
    p_sa.add_argument("--name", default="", help="Optional display name")
    p_sa.add_argument("--category", default=None, help="Optional category (yt: podcast|talk|mixed|vendor_filtered; blog: builder|lab)")
    p_sa.add_argument("--weight", type=float, default=None, help=argparse.SUPPRESS)
    p_sa.add_argument("--light-ai-filter", action="store_true", help=argparse.SUPPRESS)
    p_sa.add_argument("--channel-id", default="", help=argparse.SUPPRESS)
    p_sa.add_argument("--site-url", default="", help=argparse.SUPPRESS)
    p_sa.add_argument("--id", default="", help=argparse.SUPPRESS)
    p_sa.add_argument("--prefer-official-path", action="store_true", help=argparse.SUPPRESS)
    p_sa.add_argument("--probe", action="store_true", help="Live-fetch blog feed XML to validate and auto-fill metadata")
    p_sa.add_argument("--user-dir", default=None, help=argparse.SUPPRESS)
    p_sa.add_argument("--repo-root", default=None, help=argparse.SUPPRESS)
    p_sa.set_defaults(handler=_cmd_source_add)

    p_sd = src_sub.add_parser("delete", help="Delete a custom source or disable a starter source by URL")
    p_sd.add_argument("url", nargs="?", default=None, help="YouTube channel URL (or @handle) or blog homepage/feed URL (omit to paste)")
    p_sd.add_argument("--user-dir", default=None, help=argparse.SUPPRESS)
    p_sd.add_argument("--repo-root", default=None, help=argparse.SUPPRESS)
    p_sd.set_defaults(handler=_cmd_source_delete)

    # 4. config
    p_cf = sub.add_parser("config", help="Interactive setup wizard, or show/set user config")
    p_cf.add_argument("--user-dir", default=None, help=argparse.SUPPRESS)
    p_cf.set_defaults(handler=_cmd_config)
    cf_sub = p_cf.add_subparsers(dest="config_action", required=False)

    p_cf_show = cf_sub.add_parser("show", help="Print effective user configuration panel (or --json)")
    p_cf_show.add_argument("--json", action="store_true", help="Emit pure machine-readable JSON")
    p_cf_show.add_argument("--user-dir", default=None, help=argparse.SUPPRESS)
    p_cf_show.set_defaults(handler=_cmd_config)

    p_cf_set = cf_sub.add_parser("set", help="Validate and update a single dot-path setting (omit args for key guide)")
    p_cf_set.add_argument("key", nargs="?", default=None, metavar="KEY", help="Dot-path config key (omit to print grouped key guide)")
    p_cf_set.add_argument("value", nargs="?", default=None, metavar="VALUE", help="New value (coerced and validated against config schema)")
    p_cf_set.add_argument("--user-dir", default=None, help=argparse.SUPPRESS)
    p_cf_set.set_defaults(handler=_cmd_config)

    # 5. doctor
    p_dc = sub.add_parser("doctor", help="Live health scan: config, AI engines, keys & connectivity")
    p_dc.add_argument("--json", action="store_true", help="Emit pure machine-readable JSON")
    p_dc.add_argument("--user-dir", default=None, help=argparse.SUPPRESS)
    p_dc.set_defaults(handler=_cmd_doctor)

    # 6. update
    p_up = sub.add_parser("update", help="Check for updates or safely fast-forward local git clone")
    p_up.add_argument("--check", action="store_true", help="Check for available updates without modifying files")
    p_up.add_argument("--json", action="store_true", help="Emit pure machine-readable JSON")
    p_up.add_argument("--user-dir", default=None, help=argparse.SUPPRESS)
    p_up.add_argument("--repo-root", default=None, help=argparse.SUPPRESS)
    p_up.set_defaults(handler=_cmd_update)

    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint returning an integer exit code."""
    _ensure_utf8_streams()
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "command", None):
        w = resolve_terminal_width(sys.stdout, default=84, min_width=72, max_width=96)
        try:
            render_home_screen_interactive(stream=sys.stdout, width=w)
        except KeyboardInterrupt:
            return 130
        return 0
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
