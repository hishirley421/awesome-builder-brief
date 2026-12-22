"""User configuration, .env loader, and package/user prompt & asset resolution."""

from __future__ import annotations

import copy
import json
import os
import re
from datetime import datetime
from importlib import resources
from pathlib import Path
from typing import Any, Sequence

from builder_brief.io_utils import atomic_json_write, prune_user_local_artifacts

DEFAULT_USER_DIR = Path.home() / ".awesome-builder-brief"
DEFAULT_LOCAL_DIR = "~/.awesome-builder-brief/digests"
DEFAULT_LOCAL_RETENTION_DAYS = 7
CENTRAL_FEED_BASE = "https://raw.githubusercontent.com/shirleyisdoingrightthings/awesome-builder-brief/feeds"
DEFAULT_X_LIST_ID = "2122626655709729074"

_ENV_LINE_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$")


def _default_repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged: dict[str, Any] = copy.deepcopy(base)
    for key, val in override.items():
        if isinstance(val, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], val)
        else:
            merged[key] = copy.deepcopy(val)
    return merged


def default_config() -> dict[str, Any]:
    """Return a fresh default user configuration matching config/config-schema.json."""
    return {
        "version": 1,
        "platform": "other",
        "onboarding_complete": False,
        "language": "en",
        "timezone": "UTC",
        "x": {
            "enabled": True,
            "mode": "central_feed",
            "frequency": "daily",
            "schedule_time": "09:00",
            "weekly_day": None,
            "list_id": DEFAULT_X_LIST_ID,
            "window_hours": 24,
            "per_account_cap": 2,
        },
        "podcast": {
            "enabled": True,
            "mode": "central_feed",
            "frequency": "weekly",
            "schedule_time": "09:00",
            "weekly_day": "sunday",
            "per_channel_cap": 5,
            "custom_channels": [],
            "disabled_starter_handles": [],
            "extra_guests": [],
        },
        "delivery": {
            "mode": "in_chat",
            "local_dir": DEFAULT_LOCAL_DIR,
            "command": None,
            "retention_days": DEFAULT_LOCAL_RETENTION_DAYS,
            "notes": "",
        },
    }


def resolve_retention_days(cfg: dict[str, Any] | None) -> int:
    """Resolve local archive & cache retention window in days (default 7; 0 disables auto-pruning)."""
    if not isinstance(cfg, dict):
        return DEFAULT_LOCAL_RETENTION_DAYS
    delivery_cfg = cfg.get("delivery")
    if not isinstance(delivery_cfg, dict):
        return DEFAULT_LOCAL_RETENTION_DAYS
    raw = delivery_cfg.get("retention_days")
    if raw is None or isinstance(raw, bool):
        return DEFAULT_LOCAL_RETENTION_DAYS
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return DEFAULT_LOCAL_RETENTION_DAYS
    return DEFAULT_LOCAL_RETENTION_DAYS if val < 0 else val


def prune_configured_local_artifacts(
    cfg: dict[str, Any] | None,
    *,
    user_dir: Path | None = None,
    now: datetime | None = None,
) -> dict[str, int]:
    """Sweep expired local digests & transcript cache copies using the effective user config."""
    eff_cfg = cfg if isinstance(cfg, dict) else {}
    u_dir = Path(user_dir).expanduser() if user_dir is not None else DEFAULT_USER_DIR
    tz_name = str(eff_cfg.get("timezone") or "UTC")
    retention_days = resolve_retention_days(eff_cfg)
    local_dir_raw = str((eff_cfg.get("delivery") or {}).get("local_dir") or "").strip()
    extra_local_dir = local_dir_raw if (local_dir_raw and local_dir_raw != DEFAULT_LOCAL_DIR) else None
    return prune_user_local_artifacts(
        u_dir,
        local_dir=extra_local_dir,
        retention_days=retention_days,
        tz_name=tz_name,
        now=now,
    )


def load_config(user_dir: Path | None = None) -> dict[str, Any]:
    """Load user_dir/config.json and merge onto default_config()."""
    base_dir = Path(user_dir) if user_dir is not None else DEFAULT_USER_DIR
    cfg_path = base_dir / "config.json"
    defaults = default_config()
    if not cfg_path.is_file():
        return defaults
    try:
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"Invalid configuration file {cfg_path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ValueError(f"Configuration file {cfg_path} must contain a JSON object")
    return _deep_merge(defaults, raw)


def save_config(cfg: dict[str, Any], user_dir: Path | None = None) -> Path:
    """Atomically write user configuration to user_dir/config.json."""
    base_dir = Path(user_dir) if user_dir is not None else DEFAULT_USER_DIR
    cfg_path = base_dir / "config.json"
    atomic_json_write(cfg_path, cfg, indent=2)
    return cfg_path


def load_env_file(path: Path) -> dict[str, str]:
    """Parse a .env file (supporting comments, export prefixes, and quotes) without mutating os.environ."""
    p = Path(path)
    if not p.is_file():
        return {}
    out: dict[str, str] = {}
    for raw_line in p.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        match = _ENV_LINE_RE.match(line)
        if not match:
            continue
        key, val = match.group(1), match.group(2).strip()
        if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
            val = val[1:-1]
        out[key] = val
    return out


def apply_user_env(user_dir: Path | None = None) -> dict[str, str]:
    """Load user_dir/.env into os.environ without overwriting existing environment variables."""
    base_dir = Path(user_dir) if user_dir is not None else DEFAULT_USER_DIR
    parsed = load_env_file(base_dir / ".env")
    applied: dict[str, str] = {}
    for key, val in parsed.items():
        if key not in os.environ and val.strip():
            os.environ[key] = val
            applied[key] = val
    return applied


def _validate_asset_segment(value: str, label: str) -> str:
    if not value or "/" in value or "\\" in value or ".." in value:
        raise ValueError(f"Invalid {label}: {value!r}")
    return value


def resolve_bundled_text(subdir: str, filename: str, *, repo_root: Path | None = None) -> str:
    """Resolve a bundled text asset from repo_root first, falling back to importlib.resources."""
    safe_sub = _validate_asset_segment(subdir, "asset directory")
    safe_file = _validate_asset_segment(filename, "asset filename")

    if repo_root is not None:
        candidate = Path(repo_root) / safe_sub / safe_file
        if candidate.is_file():
            return candidate.read_text(encoding="utf-8")
        raise FileNotFoundError(f"Bundled resource not found: {candidate}")

    default_candidate = _default_repo_root() / safe_sub / safe_file
    if default_candidate.is_file():
        return default_candidate.read_text(encoding="utf-8")

    try:
        pkg_res = resources.files("builder_brief").joinpath(safe_sub).joinpath(safe_file)
        if pkg_res.is_file():
            return pkg_res.read_text(encoding="utf-8")
    except (ModuleNotFoundError, FileNotFoundError, NotADirectoryError, KeyError, OSError):
        pass

    raise FileNotFoundError(f"Bundled resource not found: {safe_sub}/{safe_file}")


def load_starter_sources(repo_root: Path | None = None) -> dict[str, Any]:
    """Load config/starter-sources.json from repo_root or bundled package resources."""
    raw = resolve_bundled_text("config", "starter-sources.json", repo_root=repo_root)
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("starter-sources.json must contain a JSON object")
    return data


def resolve_prompt(
    name: str,
    *,
    user_dir: Path | None = None,
    repo_root: Path | None = None,
) -> str:
    """Resolve a Markdown prompt by name, preferring user_dir/prompts/ over repo/package prompts."""
    _validate_asset_segment(name, "prompt name")
    filename = name if name.endswith(".md") else f"{name}.md"
    u_dir = Path(user_dir) if user_dir is not None else DEFAULT_USER_DIR
    user_prompt = u_dir / "prompts" / filename
    if user_prompt.is_file():
        return user_prompt.read_text(encoding="utf-8")
    return resolve_bundled_text("prompts", filename, repo_root=repo_root)


def load_prompts(
    names: Sequence[str],
    *,
    user_dir: Path | None = None,
    repo_root: Path | None = None,
) -> dict[str, str]:
    """Load multiple prompts by name using user_dir overrides first."""
    return {name: resolve_prompt(name, user_dir=user_dir, repo_root=repo_root) for name in names}
