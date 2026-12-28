"""Maintainer CLI entrypoint (`python -m builder_brief.maintainer`) for central feeds and README rosters."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from builder_brief.config import (
    DEFAULT_USER_DIR,
    DEFAULT_X_LIST_ID,
    _default_repo_root,
    apply_user_env,
    load_env_file,
    load_starter_sources,
)
from builder_brief.drafter import _collect_env_secrets, redact_with_secrets
from builder_brief.feed_builder import build_central_feeds
from builder_brief.io_utils import atomic_json_write
from builder_brief.roster_sync import (
    fetch_x_list_members,
    save_x_starter_roster,
    sync_readme_rosters,
)
from builder_brief.x_providers import resolve_x_credentials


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


def _write_json_output(data: Any, out_path: str | None) -> None:
    if out_path:
        atomic_json_write(Path(out_path).expanduser(), data, indent=2)
    else:
        print(json.dumps(data, ensure_ascii=False, indent=2))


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


def build_parser() -> argparse.ArgumentParser:
    """Construct the maintainer CLI parser (`feed-build` and `sync-roster`)."""
    parser = argparse.ArgumentParser(
        prog="python -m builder_brief.maintainer",
        description="Awesome Builder Brief maintainer CLI for central feeds and README rosters",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_sr = sub.add_parser("sync-roster", help="Update README clickable X List, YouTube, and Blog starter rosters")
    p_sr.add_argument("--list-id", default=None, help="Override X List ID or URL")
    p_sr.add_argument("--repo-root", default=None, help="Repository root containing README files")
    p_sr.add_argument("--members-json", default=None, help="Offline JSON file of X List members")
    p_sr.add_argument("--user-dir", default=None, help="Override user directory for .env lookup")
    p_sr.set_defaults(handler=_cmd_sync_roster)

    p_fb = sub.add_parser("feed-build", help="Build central orphan-branch JSON snapshots")
    p_fb.add_argument("--out-dir", required=True, help="Output directory for generated feed JSON files")
    p_fb.add_argument("--prev-feeds-dir", default=None, help="Directory with previous central feed snapshots")
    p_fb.add_argument("--prev-feeds-base-url", default=None, help="Base URL for previous central feed snapshots")
    p_fb.add_argument("--state-in", default=None, help="Path to previous feed-podcast-state.json")
    p_fb.add_argument("--list-id", default=None, help="Override X List ID")
    p_fb.add_argument(
        "--allow-partial-x",
        action="store_true",
        help="Preserve previous X feed and still publish YouTube on X failure",
    )
    p_fb.add_argument("--summary-out", default=None, help="Write build summary JSON atomically to FILE")
    p_fb.add_argument("--repo-root", default=None, help="Override repository root for starter sources")
    p_fb.add_argument("--user-dir", default=None, help="Override user directory for .env lookup")
    p_fb.set_defaults(handler=_cmd_feed_build)

    return parser


def main(argv: list[str] | None = None) -> int:
    """Maintainer CLI entrypoint returning an integer exit code."""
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


if __name__ == "__main__":
    raise SystemExit(main())
