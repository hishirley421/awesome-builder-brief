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
from urllib.parse import urlsplit

from builder_brief.io_utils import atomic_json_write, prune_user_local_artifacts

DEFAULT_USER_DIR = Path.home() / ".awesome-builder-brief"
DEFAULT_LOCAL_DIR = "~/.awesome-builder-brief/digests"
DEFAULT_LOCAL_RETENTION_DAYS = 7
CENTRAL_FEED_BASE = "https://raw.githubusercontent.com/hishirley421/awesome-builder-brief/feeds"
DEFAULT_X_LIST_ID = "2122626655709729074"

_ENV_LINE_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$")
_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_LIST_ID_URL_RE = re.compile(r"/lists/(\d+)")

_ENUM_SPECS: dict[str, tuple[str, ...]] = {
    "platform": ("openclaw", "claude-code", "antigravity", "cursor", "codex", "other"),
    "x.mode": ("central_feed", "byok"),
    "x.frequency": ("daily", "weekly", "on_demand", "off"),
    "podcast.mode": ("central_feed", "byok"),
    "podcast.frequency": ("weekly", "biweekly", "on_demand", "off"),
    "blog.mode": ("central_feed", "byok"),
    "blog.frequency": ("daily", "every_3_days", "weekly", "on_demand", "off"),
    "gh_hn.mode": ("central_feed", "byok"),
    "gh_hn.frequency": ("daily", "weekly", "on_demand", "off"),
    "gh_hn.since": ("auto", "daily", "weekly"),
    "delivery.mode": ("in_chat", "openclaw", "local_file", "custom_command", "mcp_guided"),
}
_BOOL_KEYS = frozenset(
    {
        "onboarding_complete",
        "x.enabled",
        "podcast.enabled",
        "blog.enabled",
        "gh_hn.enabled",
        "morning.enabled",
        "morning.include_weekly_on_weekend",
    }
)
_INT_MIN_SPECS: dict[str, int] = {
    "x.window_hours": 1,
    "x.per_account_cap": 1,
    "podcast.per_channel_cap": 1,
    "blog.window_days": 1,
    "blog.per_blog_cap": 1,
    "delivery.retention_days": 0,
}
_HHMM_KEYS = frozenset(
    {
        "x.schedule_time",
        "podcast.schedule_time",
        "blog.schedule_time",
        "gh_hn.schedule_time",
        "morning.schedule_time",
    }
)
_NULLABLE_STR_KEYS = frozenset(
    {"x.weekly_day", "podcast.weekly_day", "blog.weekly_day", "gh_hn.weekly_day", "delivery.local_dir", "delivery.command"}
)
_NONEMPTY_STR_KEYS = frozenset({"timezone", "x.list_id"})
_FREE_STR_KEYS = frozenset({"delivery.notes"})
_VALID_CHANNEL_CATEGORIES = ("podcast", "talk", "mixed", "vendor_filtered")
_VALID_BLOG_CATEGORIES = ("builder", "lab")
_VALID_WEEKDAYS = frozenset({"monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"})

SETTABLE_CONFIG_KEYS = tuple(
    sorted(
        set(_ENUM_SPECS)
        | _BOOL_KEYS
        | set(_INT_MIN_SPECS)
        | _HHMM_KEYS
        | _NULLABLE_STR_KEYS
        | _NONEMPTY_STR_KEYS
        | _FREE_STR_KEYS
        | {"language"}
    )
)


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
        "blog": {
            "enabled": True,
            "mode": "central_feed",
            "frequency": "weekly",
            "schedule_time": "10:00",
            "weekly_day": "saturday",
            "window_days": 7,
            "per_blog_cap": 3,
            "custom_blogs": [],
            "disabled_starter_ids": [],
        },
        "gh_hn": {
            "enabled": True,
            "mode": "central_feed",
            "frequency": "daily",
            "schedule_time": "09:00",
            "weekly_day": None,
            "since": "auto",
        },
        "morning": {
            "enabled": True,
            "schedule_time": "09:00",
            "include_weekly_on_weekend": True,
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


def _parse_bool_str(raw: str, key: str) -> bool:
    low = raw.strip().lower()
    if low in ("true", "1", "yes", "on"):
        return True
    if low in ("false", "0", "no", "off"):
        return False
    raise ValueError(f"Invalid boolean for {key}: {raw!r} (expected true/false)")


def _coerce_config_value(key: str, raw_value: str) -> Any:
    raw = str(raw_value)
    stripped = raw.strip()
    if key == "language":
        if any(ord(c) < 32 or ord(c) == 127 for c in raw):
            raise ValueError(f"Invalid control characters in {key}: {raw!r}")
        if not stripped:
            raise ValueError(f"Value for {key} must not be empty")
        if len(stripped) > 64:
            raise ValueError(f"Value for {key} must be <= 64 characters (got {len(stripped)})")
        low = stripped.lower()
        if low in ("en", "zh", "bilingual"):
            return low
        if low.startswith("bilingual:"):
            pair_lang = stripped[len("bilingual:") :].strip()
            if not pair_lang:
                raise ValueError(f"Invalid value for {key}: {raw!r} (expected bilingual:<lang>)")
            return f"bilingual:{pair_lang}"
        return stripped
    if key in _ENUM_SPECS:
        allowed = _ENUM_SPECS[key]
        low = stripped.lower()
        if low not in allowed:
            raise ValueError(f"Invalid value for {key}: {raw!r} (expected one of: {', '.join(allowed)})")
        return low
    if key in _BOOL_KEYS:
        return _parse_bool_str(stripped, key)
    if key in _INT_MIN_SPECS:
        min_v = _INT_MIN_SPECS[key]
        try:
            ival = int(stripped)
        except ValueError as exc:
            raise ValueError(f"Invalid integer for {key}: {raw!r}") from exc
        if ival < min_v:
            raise ValueError(f"Value for {key} must be >= {min_v} (got {ival})")
        return ival
    if key in _HHMM_KEYS:
        if not _HHMM_RE.match(stripped):
            raise ValueError(f"Invalid HH:MM time for {key}: {raw!r} (expected 00:00–23:59)")
        return stripped
    if key in _NULLABLE_STR_KEYS:
        if stripped.lower() in ("null", "none", ""):
            return None
        if key.endswith(".weekly_day"):
            low_day = stripped.lower()
            if low_day not in _VALID_WEEKDAYS:
                raise ValueError(
                    f"Invalid weekday for {key}: {raw!r} (expected one of: {', '.join(sorted(_VALID_WEEKDAYS))} or null)"
                )
            return low_day
        return stripped
    if key in _NONEMPTY_STR_KEYS:
        if not stripped:
            raise ValueError(f"Value for {key} must not be empty")
        if key == "x.list_id":
            m = _LIST_ID_URL_RE.search(stripped)
            if m:
                return m.group(1)
        return stripped
    if key in _FREE_STR_KEYS:
        return raw
    raise ValueError(f"Unsupported config key {key!r} (supported: {', '.join(SETTABLE_CONFIG_KEYS)})")


def set_config_value(
    key: str,
    raw_value: str,
    *,
    user_dir: Path | None = None,
) -> tuple[dict[str, Any], Any, Path]:
    """Validate, coerce, and atomically persist a single dot-path setting in config.json."""
    clean_key = (key or "").strip()
    coerced = _coerce_config_value(clean_key, raw_value)
    cfg = load_config(user_dir)
    if "." in clean_key:
        section, field = clean_key.split(".", 1)
        cfg.setdefault(section, {})[field] = coerced
        if clean_key == "blog.frequency":
            freq_days = {"daily": 1, "every_3_days": 3, "weekly": 7}.get(str(coerced))
            if freq_days is not None:
                cfg["blog"]["window_days"] = freq_days
    else:
        cfg[clean_key] = coerced
    saved_path = save_config(cfg, user_dir)
    return cfg, coerced, saved_path


def _extract_youtube_channel_id(raw: str) -> str:
    cleaned = (raw or "").strip()
    if not cleaned:
        return ""
    if cleaned.startswith("UC") and len(cleaned) == 24 and cleaned[2:].replace("-", "").replace("_", "").isalnum():
        return cleaned
    parsed = urlsplit(cleaned if "://" in cleaned else f"https://{cleaned}")
    host = (parsed.hostname or "").strip().lower()
    for prefix in ("www.", "m.", "music."):
        if host.startswith(prefix):
            host = host[len(prefix) :]
            break
    if host == "youtube.com":
        path = (parsed.path or "").strip("/")
        if path.lower().startswith("channel/"):
            parts = path.split("/")
            if len(parts) > 1 and parts[1].strip():
                return parts[1].strip()
    return ""


def _normalize_handle(raw: str) -> str:
    cleaned = (raw or "").strip().rstrip("/")
    if "/@" in cleaned:
        cleaned = cleaned.split("/@", 1)[1].split("/", 1)[0].split("?", 1)[0]
    else:
        cid = _extract_youtube_channel_id(cleaned)
        if cid:
            return f"@{cid}"
    cleaned = cleaned.lstrip("@").strip()
    if not cleaned:
        raise ValueError(f"Invalid YouTube handle: {raw!r}")
    return f"@{cleaned}"


def find_starter_youtube_channel(
    handle_or_url: str,
    *,
    channel_id: str = "",
    repo_root: Path | None = None,
) -> dict[str, Any] | None:
    """Match a YouTube @handle, channel URL, or UC... channel_id against starter-sources.json."""
    url_cid = _extract_youtube_channel_id(handle_or_url)
    eff_cid = (channel_id or "").strip() or url_cid
    handle_low = ""
    if not url_cid:
        try:
            handle_low = _normalize_handle(handle_or_url).lstrip("@").lower()
        except ValueError:
            handle_low = ""
    try:
        starter = load_starter_sources(repo_root=repo_root)
    except (FileNotFoundError, ValueError, OSError):
        return None
    for ch in starter.get("youtube_channels") or []:
        if not isinstance(ch, dict):
            continue
        st_h = str(ch.get("handle") or "").lstrip("@").strip().lower()
        st_cid = str(ch.get("channel_id") or "").strip()
        if (handle_low and st_h == handle_low) or (eff_cid and st_cid == eff_cid):
            return dict(ch)
    return None


def add_custom_youtube_channel(
    handle_or_url: str,
    *,
    channel_id: str = "",
    name: str = "",
    category: str | None = None,
    weight: float | None = None,
    light_ai_filter: bool = False,
    user_dir: Path | None = None,
    repo_root: Path | None = None,
) -> tuple[dict[str, Any], dict[str, Any], Path]:
    """Atomically upsert a resolved YouTube channel or cleanly restore a disabled starter channel."""
    starter_match = find_starter_youtube_channel(handle_or_url, channel_id=channel_id, repo_root=repo_root)
    url_cid = _extract_youtube_channel_id(handle_or_url)
    cid = (channel_id or "").strip() or url_cid or (
        str(starter_match.get("channel_id") or "").strip() if starter_match else ""
    )
    if not cid:
        raise ValueError("channel_id must not be empty")

    if starter_match is not None:
        st_h_clean = str(starter_match.get("handle") or "").lstrip("@").strip()
        handle = f"@{st_h_clean}" if st_h_clean else _normalize_handle(handle_or_url)
    else:
        handle = _normalize_handle(handle_or_url)

    eff_cat_raw = category if category is not None else (
        str(starter_match.get("category") or "podcast") if starter_match else "podcast"
    )
    cat = (eff_cat_raw or "podcast").strip().lower()
    if cat not in _VALID_CHANNEL_CATEGORIES:
        raise ValueError(f"Invalid category {category!r} (expected one of: {', '.join(_VALID_CHANNEL_CATEGORIES)})")

    eff_weight_raw = weight if weight is not None else (
        float(starter_match.get("weight", 1.0)) if starter_match else 1.0
    )
    wt = float(eff_weight_raw)
    if wt < 0.1:
        raise ValueError(f"weight must be >= 0.1 (got {wt})")

    cfg = load_config(user_dir)
    p_cfg = cfg.setdefault("podcast", {})
    custom: list[dict[str, Any]] = [c for c in (p_cfg.get("custom_channels") or []) if isinstance(c, dict)]
    h_low = handle.lstrip("@").lower()

    if starter_match is not None:
        st_name = str(starter_match.get("name") or "").strip()
        st_cat = str(starter_match.get("category") or "podcast").strip().lower()
        st_wt = float(starter_match.get("weight", 1.0))
        st_light = bool(starter_match.get("light_ai_filter", False))
        has_custom_override = bool(
            (name.strip() and name.strip() != st_name)
            or (category is not None and cat != st_cat)
            or (weight is not None and wt != st_wt)
            or (light_ai_filter and not st_light)
        )
        if not has_custom_override:
            st_h_low = str(starter_match.get("handle") or "").lstrip("@").strip().lower()
            clear_handles = {h for h in (h_low, st_h_low) if h}
            p_cfg["disabled_starter_handles"] = [
                h for h in (p_cfg.get("disabled_starter_handles") or [])
                if str(h).lstrip("@").strip().lower() not in clear_handles
            ]
            p_cfg["custom_channels"] = [
                c for c in custom
                if str(c.get("handle") or "").lstrip("@").strip().lower() not in clear_handles
                and str(c.get("channel_id") or "").strip() != cid
            ]
            p_cfg["enabled"] = True
            saved_path = save_config(cfg, user_dir)
            restored_entry = dict(starter_match)
            restored_entry["handle"] = handle
            return cfg, restored_entry, saved_path

    entry: dict[str, Any] = {
        "handle": handle,
        "channel_id": cid,
        "name": (name or "").strip() or handle.lstrip("@"),
        "category": cat,
        "weight": wt,
    }
    if light_ai_filter:
        entry["light_ai_filter"] = True

    replaced = False
    for idx, cur in enumerate(custom):
        cur_h = str(cur.get("handle") or "").lstrip("@").strip().lower()
        cur_cid = str(cur.get("channel_id") or "").strip()
        if cur_h == h_low or (cur_cid and cur_cid == cid):
            custom[idx] = entry
            replaced = True
            break
    if not replaced:
        custom.append(entry)
    p_cfg["custom_channels"] = custom

    clear_handles = {h_low}
    if starter_match is not None:
        st_h_low = str(starter_match.get("handle") or "").lstrip("@").strip().lower()
        if st_h_low:
            clear_handles.add(st_h_low)

    disabled = [
        h for h in (p_cfg.get("disabled_starter_handles") or [])
        if str(h).lstrip("@").strip().lower() not in clear_handles
    ]
    p_cfg["disabled_starter_handles"] = disabled
    p_cfg["enabled"] = True

    saved_path = save_config(cfg, user_dir)
    return cfg, entry, saved_path


def set_channel_muted(
    handle_or_url: str,
    *,
    muted: bool = True,
    user_dir: Path | None = None,
) -> tuple[dict[str, Any], str, Path]:
    """Mute or unmute a YouTube handle cleanly in user config.json."""
    handle = _normalize_handle(handle_or_url)
    h_low = handle.lstrip("@").lower()

    cfg = load_config(user_dir)
    p_cfg = cfg.setdefault("podcast", {})
    disabled: list[str] = [str(h) for h in (p_cfg.get("disabled_starter_handles") or []) if str(h).strip()]
    disabled_filtered = [h for h in disabled if h.lstrip("@").strip().lower() != h_low]
    if muted:
        disabled_filtered.append(handle)
        custom = [
            c for c in (p_cfg.get("custom_channels") or [])
            if isinstance(c, dict) and str(c.get("handle") or "").lstrip("@").strip().lower() != h_low
        ]
        p_cfg["custom_channels"] = custom
    p_cfg["disabled_starter_handles"] = disabled_filtered

    saved_path = save_config(cfg, user_dir)
    return cfg, handle, saved_path


def _normalize_blog_id(raw: str) -> str:
    cleaned = re.sub(r"[^a-z0-9_-]+", "_", (raw or "").strip().lower()).strip("_")
    if not cleaned:
        raise ValueError(f"Invalid blog id: {raw!r}")
    return cleaned


def _derive_blog_defaults(feed_url: str) -> tuple[str, str, str]:
    parsed = urlsplit(feed_url)
    host = (parsed.hostname or "").strip().lower()
    for prefix in ("www.", "blog.", "feeds.", "feed.", "magazine."):
        if host.startswith(prefix) and len(host) > len(prefix):
            host = host[len(prefix) :]
            break
    root_label = host.split(".", 1)[0] if host else "blog"
    slug = _normalize_blog_id(root_label)
    display_name = host or slug
    scheme = parsed.scheme.lower() or "https"
    netloc = parsed.netloc
    site_url = f"{scheme}://{netloc}/" if netloc else ""
    return slug, display_name, site_url


_SHARED_HOST_DOMAINS = frozenset(
    {
        "github.com",
        "raw.githubusercontent.com",
        "gist.githubusercontent.com",
        "medium.com",
        "substack.com",
        "dev.to",
        "hashnode.dev",
        "wordpress.com",
        "blogspot.com",
    }
)


def _canonical_source_url(raw: str) -> tuple[str, str]:
    parsed = urlsplit((raw or "").strip())
    host = (parsed.hostname or "").strip().lower()
    if host.startswith("www.") and len(host) > 4:
        host = host[4:]
    path = (parsed.path or "").rstrip("/").lower()
    return host, path


def _blog_entry_matches_url(entry: dict[str, Any], target_host: str, target_path: str) -> bool:
    if not target_host:
        return False
    for field in ("feed_url", "site_url"):
        raw_val = str(entry.get(field) or "").strip()
        if not raw_val:
            continue
        e_host, e_path = _canonical_source_url(raw_val)
        if not e_host:
            continue
        if e_host == target_host and e_path == target_path:
            return True
        if e_host == target_host and target_host not in _SHARED_HOST_DOMAINS:
            return True
    return False


def add_custom_blog(
    feed_url: str,
    *,
    name: str = "",
    site_url: str = "",
    category: str | None = None,
    blog_id: str = "",
    prefer_official_path: bool = False,
    user_dir: Path | None = None,
    repo_root: Path | None = None,
) -> tuple[dict[str, Any], dict[str, Any], Path]:
    """Atomically upsert a custom RSS/Atom blog or cleanly restore a disabled starter blog."""
    clean_url = (feed_url or "").strip()
    parsed = urlsplit(clean_url)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        raise ValueError(f"Invalid blog feed URL (expected http/https with hostname): {feed_url!r}")

    target_host, target_path = _canonical_source_url(clean_url)
    matched_starter: dict[str, Any] | None = None
    try:
        starter = load_starter_sources(repo_root=repo_root)
        for st_blog in starter.get("blogs") or []:
            if isinstance(st_blog, dict) and _blog_entry_matches_url(st_blog, target_host, target_path):
                matched_starter = dict(st_blog)
                break
    except (FileNotFoundError, ValueError, OSError):
        matched_starter = None

    eff_cat_raw = category if category is not None else (
        str(matched_starter.get("category") or "builder") if matched_starter else "builder"
    )
    cat = (eff_cat_raw or "builder").strip().lower()
    if cat not in _VALID_BLOG_CATEGORIES:
        raise ValueError(f"Invalid blog category {category!r} (expected one of: {', '.join(_VALID_BLOG_CATEGORIES)})")

    default_id, default_name, default_site = _derive_blog_defaults(clean_url)
    st_id = str(matched_starter.get("id") or "").strip().lower() if matched_starter else ""
    eff_id = _normalize_blog_id(blog_id) if (blog_id or "").strip() else (st_id or default_id)
    eff_name = (name or "").strip() or default_name
    eff_site = (site_url or "").strip() or default_site

    cfg = load_config(user_dir)
    b_cfg = cfg.setdefault("blog", {})
    custom: list[dict[str, Any]] = [b for b in (b_cfg.get("custom_blogs") or []) if isinstance(b, dict)]

    if matched_starter is not None and st_id:
        st_feed_canon = _canonical_source_url(str(matched_starter.get("feed_url") or ""))
        st_site_canon = _canonical_source_url(str(matched_starter.get("site_url") or ""))
        is_starter_url = (target_host, target_path) in (st_feed_canon, st_site_canon)
        st_name = str(matched_starter.get("name") or "").strip()
        st_cat = str(matched_starter.get("category") or "builder").strip().lower()
        has_custom_override = bool(
            (name.strip() and name.strip() != st_name)
            or (site_url.strip() and _canonical_source_url(site_url.strip()) != st_site_canon)
            or (blog_id.strip() and _normalize_blog_id(blog_id) != st_id)
            or (category is not None and cat != st_cat)
            or (prefer_official_path and not bool(matched_starter.get("prefer_official_path", False)))
        )
        if is_starter_url and not has_custom_override:
            b_cfg["disabled_starter_ids"] = [
                bid for bid in (b_cfg.get("disabled_starter_ids") or [])
                if str(bid).strip().lower() not in {st_id, eff_id}
            ]
            b_cfg["custom_blogs"] = [
                b for b in custom
                if str(b.get("id") or "").strip().lower() != st_id
            ]
            b_cfg["enabled"] = True
            saved_path = save_config(cfg, user_dir)
            return cfg, dict(matched_starter), saved_path

    entry: dict[str, Any] = {
        "id": eff_id,
        "name": eff_name,
        "feed_url": clean_url,
        "site_url": eff_site,
        "category": cat,
    }
    if prefer_official_path:
        entry["prefer_official_path"] = True

    replaced = False
    for idx, cur in enumerate(custom):
        cur_id = str(cur.get("id") or "").strip().lower()
        cur_url = str(cur.get("feed_url") or "").strip().rstrip("/").lower()
        if cur_id == eff_id or (cur_url and cur_url == clean_url.rstrip("/").lower()):
            custom[idx] = entry
            replaced = True
            break
    if not replaced:
        custom.append(entry)
    b_cfg["custom_blogs"] = custom

    clear_ids = {eff_id}
    if st_id:
        clear_ids.add(st_id)
    disabled = [
        bid for bid in (b_cfg.get("disabled_starter_ids") or [])
        if str(bid).strip().lower() not in clear_ids
    ]
    b_cfg["disabled_starter_ids"] = disabled
    b_cfg["enabled"] = True

    saved_path = save_config(cfg, user_dir)
    return cfg, entry, saved_path


def _parse_youtube_url_target(raw: str) -> tuple[str, str] | None:
    clean = (raw or "").strip()
    if not clean:
        return None
    if clean.startswith("@"):
        return (_normalize_handle(clean).lstrip("@").lower(), "")
    parsed = urlsplit(clean)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        return None
    host = parsed.hostname.strip().lower()
    for prefix in ("www.", "m.", "music."):
        if host.startswith(prefix):
            host = host[len(prefix) :]
            break
    if host != "youtube.com":
        return None
    path = (parsed.path or "").strip("/")
    if path.startswith("@"):
        handle_part = path.split("/", 1)[0]
        return (_normalize_handle(handle_part).lstrip("@").lower(), "")
    if path.lower().startswith("channel/"):
        parts = path.split("/")
        cid = parts[1].strip() if len(parts) > 1 else ""
        if cid:
            return ("", cid)
    raise ValueError(
        f"Expected a YouTube channel URL (youtube.com/@handle or youtube.com/channel/UC...): {raw!r}"
    )


def delete_source_by_url(
    url: str,
    *,
    user_dir: Path | None = None,
    repo_root: Path | None = None,
) -> tuple[dict[str, Any], dict[str, Any], Path]:
    """Delete a custom YouTube/blog source or disable a matching starter source by URL."""
    clean_url = (url or "").strip()
    if not clean_url:
        raise ValueError("Expected a full http(s):// URL (or YouTube channel URL / @handle).")

    yt_target = _parse_youtube_url_target(clean_url)
    cfg = load_config(user_dir)
    starter = load_starter_sources(repo_root=repo_root)

    if yt_target is not None:
        handle_low, cid = yt_target
        p_cfg = cfg.setdefault("podcast", {})
        custom_channels = [c for c in (p_cfg.get("custom_channels") or []) if isinstance(c, dict)]
        remaining_custom: list[dict[str, Any]] = []
        removed_custom = False
        matched_target = ""

        for ch in custom_channels:
            ch_h = str(ch.get("handle") or "").lstrip("@").strip().lower()
            ch_cid = str(ch.get("channel_id") or "").strip()
            is_match = (bool(handle_low) and ch_h == handle_low) or (bool(cid) and ch_cid == cid)
            if is_match:
                removed_custom = True
                if not matched_target:
                    matched_target = str(ch.get("handle") or ch_cid or clean_url)
            else:
                remaining_custom.append(ch)
        p_cfg["custom_channels"] = remaining_custom

        disabled_starter = False
        starter_handle = ""
        for st_ch in starter.get("youtube_channels") or []:
            if not isinstance(st_ch, dict):
                continue
            st_h = str(st_ch.get("handle") or "").lstrip("@").strip()
            st_cid = str(st_ch.get("channel_id") or "").strip()
            if (bool(handle_low) and st_h.lower() == handle_low) or (bool(cid) and st_cid == cid):
                starter_handle = f"@{st_h}" if st_h else st_cid
                break

        if starter_handle:
            disabled_starter = True
            matched_target = matched_target or starter_handle
            disabled = [str(h).strip() for h in (p_cfg.get("disabled_starter_handles") or []) if str(h).strip()]
            st_low = starter_handle.lstrip("@").lower()
            if not any(h.lstrip("@").lower() == st_low for h in disabled):
                disabled.append(starter_handle)
            p_cfg["disabled_starter_handles"] = disabled

        if not removed_custom and not disabled_starter:
            raise ValueError(f"No configured or starter source matched URL: {clean_url}")

        saved_path = save_config(cfg, user_dir)
        return (
            cfg,
            {
                "kind": "youtube",
                "url": clean_url,
                "target": matched_target,
                "removed_custom": removed_custom,
                "disabled_starter": disabled_starter,
            },
            saved_path,
        )

    parsed = urlsplit(clean_url)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        raise ValueError(
            f"Expected a full http(s):// blog or YouTube channel URL (or @handle): {clean_url!r}"
        )

    target_host, target_path = _canonical_source_url(clean_url)
    b_cfg = cfg.setdefault("blog", {})
    custom_blogs = [b for b in (b_cfg.get("custom_blogs") or []) if isinstance(b, dict)]
    remaining_blogs: list[dict[str, Any]] = []
    removed_custom = False
    matched_target = ""

    for blog in custom_blogs:
        if _blog_entry_matches_url(blog, target_host, target_path):
            removed_custom = True
            if not matched_target:
                matched_target = str(blog.get("name") or blog.get("id") or clean_url)
        else:
            remaining_blogs.append(blog)
    b_cfg["custom_blogs"] = remaining_blogs

    disabled_starter = False
    matched_starter_ids: list[str] = []
    for st_blog in starter.get("blogs") or []:
        if not isinstance(st_blog, dict):
            continue
        if _blog_entry_matches_url(st_blog, target_host, target_path):
            st_id = str(st_blog.get("id") or "").strip()
            if st_id:
                matched_starter_ids.append(st_id)
                if not matched_target:
                    matched_target = str(st_blog.get("name") or st_id)

    if matched_starter_ids:
        disabled_starter = True
        disabled_ids = [str(bid).strip() for bid in (b_cfg.get("disabled_starter_ids") or []) if str(bid).strip()]
        existing_low = {bid.lower() for bid in disabled_ids}
        for st_id in matched_starter_ids:
            if st_id.lower() not in existing_low:
                disabled_ids.append(st_id)
                existing_low.add(st_id.lower())
        b_cfg["disabled_starter_ids"] = disabled_ids

    if not removed_custom and not disabled_starter:
        raise ValueError(f"No configured or starter source matched URL: {clean_url}")

    saved_path = save_config(cfg, user_dir)
    return (
        cfg,
        {
            "kind": "blog",
            "url": clean_url,
            "target": matched_target,
            "removed_custom": removed_custom,
            "disabled_starter": disabled_starter,
        },
        saved_path,
    )


def set_blog_muted(
    blog_id: str,
    *,
    muted: bool = True,
    user_dir: Path | None = None,
) -> tuple[dict[str, Any], str, Path]:
    """Mute or unmute a blog ID cleanly in user config.json."""
    eff_id = _normalize_blog_id(blog_id)

    cfg = load_config(user_dir)
    b_cfg = cfg.setdefault("blog", {})
    disabled: list[str] = [str(bid).strip() for bid in (b_cfg.get("disabled_starter_ids") or []) if str(bid).strip()]
    disabled_filtered = [bid for bid in disabled if bid.lower() != eff_id]
    if muted:
        disabled_filtered.append(eff_id)
        custom = [
            b for b in (b_cfg.get("custom_blogs") or [])
            if isinstance(b, dict) and str(b.get("id") or "").strip().lower() != eff_id
        ]
        b_cfg["custom_blogs"] = custom
    b_cfg["disabled_starter_ids"] = disabled_filtered

    saved_path = save_config(cfg, user_dir)
    return cfg, eff_id, saved_path
