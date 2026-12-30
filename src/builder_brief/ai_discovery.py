"""Local AI subscription/CLI discovery, 8-vendor preset catalog, live model listing, and effort flags."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

import requests

from builder_brief.io_utils import get_thread_session, redact_secret_values

_VALID_EFFORTS = frozenset({"none", "low", "medium", "high", "xhigh", "max"})
_EFFORT_ORDER: tuple[str, ...] = ("none", "low", "medium", "high", "xhigh", "max")
_EFFORT_LABEL_SUFFIX_RE = re.compile(
    r"^(?P<base>.+?)\s*\((?P<effort>none|minimal|low|medium|high|xhigh|max)\)\s*$",
    re.IGNORECASE,
)
_EFFORT_ID_SUFFIX_RE = re.compile(
    r"^(?P<base>.+?)[-_](?P<effort>low|medium|high|xhigh|max)$",
    re.IGNORECASE,
)

_NON_TEXT_MODEL_TOKENS = (
    "embedding",
    "whisper",
    "tts",
    "dall-e",
    "imagen",
    "veo",
    "moderation",
    "audio",
    "realtime",
    "transcribe",
    "aqa",
    "bison",
)

_AUTH_NEGATIVE_HINTS = (
    "expired",
    "not logged in",
    "not signed in",
    "unauthenticated",
    "logged out",
    "signed out",
    "logged in: false",
    "login required",
)

_ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_TABLE_SEP_RE = re.compile(r"^[\s\-=_|+]+$")
_BULLET_PREFIX_RE = re.compile(r"^[\s*•▸→✓✔-]+")
_MODEL_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]*$")
_CODEX_UNSUPPORTED_SUBCMD_HINTS = (
    "unrecognized subcommand",
    "unknown command",
    "unknown subcommand",
    "unexpected argument",
    "no such subcommand",
    "usage:",
)
_KIMI_AUTH_KEYS = frozenset(
    {
        "api_key",
        "apikey",
        "access_token",
        "refresh_token",
        "token",
        "oauth_token",
        "auth_token",
        "kimi_api_key",
        "moonshot_api_key",
    }
)


@dataclass(frozen=True)
class ProviderPreset:
    id: str
    vendor: str
    label: str
    env_vars: tuple[str, ...]
    rest_provider: str
    base_url: str
    fallback_models: tuple[str, ...]
    effort_levels: tuple[str, ...]
    alt_base_urls: tuple[str, ...] = ()


@dataclass(frozen=True)
class ModelFamily:
    label: str
    default_model_id: str
    effort_levels: tuple[str, ...]
    variant_ids: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class ModelProbeResult:
    ok: bool
    models: tuple[str, ...]
    resolved_base_url: str
    status_code: int
    auth_error: bool
    error: str


@dataclass(frozen=True)
class CliSpec:
    id: str
    vendor: str
    label: str
    binary: str
    base_cmd: str
    model_flag: str
    effort_levels: tuple[str, ...]
    effort_style: str


@dataclass(frozen=True)
class DetectedEngine:
    kind: str
    id: str
    vendor: str
    label: str
    status: str
    detail: str
    command: str
    env_var: str
    rest_provider: str
    base_url: str
    supports_effort: bool
    effort_levels: tuple[str, ...]


PROVIDER_CATALOG: tuple[ProviderPreset, ...] = (
    ProviderPreset(
        id="google",
        vendor="Google",
        label="Google Gemini",
        env_vars=("GEMINI_API_KEY", "GOOGLE_API_KEY"),
        rest_provider="gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        fallback_models=("gemini-2.5-pro", "gemini-2.5-flash"),
        effort_levels=("low", "medium", "high"),
    ),
    ProviderPreset(
        id="anthropic",
        vendor="Anthropic",
        label="Anthropic Claude",
        env_vars=("ANTHROPIC_API_KEY",),
        rest_provider="anthropic",
        base_url="https://api.anthropic.com/v1",
        fallback_models=("claude-sonnet-4-20250514", "claude-opus-4-20250514"),
        effort_levels=("low", "medium", "high", "max"),
    ),
    ProviderPreset(
        id="openai",
        vendor="OpenAI",
        label="OpenAI",
        env_vars=("OPENAI_API_KEY",),
        rest_provider="openai",
        base_url="https://api.openai.com/v1",
        fallback_models=("gpt-4.1", "o3", "gpt-4o-mini"),
        effort_levels=("low", "medium", "high", "xhigh"),
    ),
    ProviderPreset(
        id="xai",
        vendor="xAI",
        label="xAI Grok",
        env_vars=("XAI_API_KEY",),
        rest_provider="openai",
        base_url="https://api.x.ai/v1",
        fallback_models=("grok-4", "grok-3"),
        effort_levels=("low", "medium", "high"),
    ),
    ProviderPreset(
        id="kimi",
        vendor="Kimi",
        label="Kimi (Moonshot)",
        env_vars=("KIMI_API_KEY", "MOONSHOT_API_KEY"),
        rest_provider="openai",
        base_url="https://api.moonshot.ai/v1",
        fallback_models=("kimi-k2.5", "kimi-k2-thinking"),
        effort_levels=("low", "medium", "high"),
        alt_base_urls=("https://api.moonshot.cn/v1",),
    ),
    ProviderPreset(
        id="zai",
        vendor="Z.ai",
        label="Z.ai (GLM)",
        env_vars=("ZAI_API_KEY", "ZHIPU_API_KEY"),
        rest_provider="openai",
        base_url="https://api.z.ai/api/paas/v4",
        fallback_models=("glm-4.7", "glm-4.5"),
        effort_levels=("low", "medium", "high"),
        alt_base_urls=("https://open.bigmodel.cn/api/paas/v4",),
    ),
    ProviderPreset(
        id="deepseek",
        vendor="DeepSeek",
        label="DeepSeek",
        env_vars=("DEEPSEEK_API_KEY",),
        rest_provider="openai",
        base_url="https://api.deepseek.com/v1",
        fallback_models=("deepseek-chat", "deepseek-reasoner", "deepseek-v4-pro", "deepseek-flash"),
        effort_levels=("low", "medium", "high"),
    ),
    ProviderPreset(
        id="minimax",
        vendor="MiniMax",
        label="MiniMax",
        env_vars=("MINIMAX_API_KEY",),
        rest_provider="openai",
        base_url="https://api.minimax.io/v1",
        fallback_models=("MiniMax-M2.5", "MiniMax-M1"),
        effort_levels=("low", "medium", "high"),
        alt_base_urls=("https://api.minimaxi.com/v1",),
    ),
)

CLI_SPECS: tuple[CliSpec, ...] = (
    CliSpec(
        id="agy",
        vendor="Google",
        label="Google Antigravity (agy)",
        binary="agy",
        base_cmd="agy --input-format stream-json --output-format stream-json --disable-slash-commands",
        model_flag="--model",
        effort_levels=("low", "medium", "high", "xhigh"),
        effort_style="--effort",
    ),
    CliSpec(
        id="claude",
        vendor="Anthropic",
        label="Claude Code (claude)",
        binary="claude",
        base_cmd="claude -p",
        model_flag="--model",
        effort_levels=("low", "medium", "high", "max"),
        effort_style="--effort",
    ),
    CliSpec(
        id="codex",
        vendor="OpenAI",
        label="OpenAI Codex (codex)",
        binary="codex",
        base_cmd="codex exec -",
        model_flag="-m",
        effort_levels=("low", "medium", "high", "xhigh"),
        effort_style="-c model_reasoning_effort=",
    ),
    CliSpec(
        id="gemini",
        vendor="Google",
        label="Gemini CLI (gemini)",
        binary="gemini",
        base_cmd="gemini -p",
        model_flag="-m",
        effort_levels=(),
        effort_style="",
    ),
    CliSpec(
        id="kimi",
        vendor="Kimi",
        label="Kimi CLI (kimi)",
        binary="kimi",
        base_cmd="kimi --print",
        model_flag="-m",
        effort_levels=(),
        effort_style="",
    ),
)

PROVIDER_ENV_KEYS: tuple[str, ...] = tuple(
    dict.fromkeys(var for preset in PROVIDER_CATALOG for var in preset.env_vars)
)

_CLI_BY_ID: dict[str, CliSpec] = {spec.id: spec for spec in CLI_SPECS}
_PROVIDER_BY_ID: dict[str, ProviderPreset] = {preset.id: preset for preset in PROVIDER_CATALOG}


def normalize_effort(raw: str) -> str:
    """Validate and normalize a reasoning/thinking effort level ('' or 'default' -> '')."""
    clean = (raw or "").strip().lower()
    if not clean or clean == "default":
        return ""
    if clean not in _VALID_EFFORTS:
        raise ValueError(
            f"Unsupported thinking effort {raw!r} (expected one of: default, none, low, medium, high, xhigh, max)"
        )
    return clean


def _sort_effort_levels(levels: Sequence[str]) -> tuple[str, ...]:
    rank = {lvl: idx for idx, lvl in enumerate(_EFFORT_ORDER)}
    unique = {lvl for lvl in levels if lvl in rank}
    return tuple(sorted(unique, key=lambda x: rank[x]))


def resolve_model_effort_levels(
    provider_or_cli_id: str,
    model_id: str,
    *,
    default_levels: Sequence[str] = (),
) -> tuple[str, ...]:
    """Return exact official thinking-effort levels supported by ``(provider_or_cli_id, model_id)``."""
    pid = (provider_or_cli_id or "").strip().lower()
    mid = (model_id or "").strip().lower()
    if mid.startswith("models/"):
        mid = mid[len("models/") :]
    if not mid:
        return ()

    if pid in ("gemini_cli", "gemini-cli", "kimi_cli", "kimi-cli"):
        return ()

    # 1. Google Gemini API
    if pid in ("google", "gemini"):
        if pid == "gemini" and not mid.startswith("gemini"):
            return ()
        if re.match(r"^gemini-(?:[3-9]|\d{2,})", mid):
            return ("low", "medium", "high", "xhigh")
        if mid.startswith("gemini-2.5") or mid.startswith("gemini-2-5"):
            return ("low", "medium", "high")
        if re.match(r"^gemini-(?:1|2\.0|2-0|pro$|flash$)", mid):
            return ()
        return ("low", "medium", "high")

    # 2. Anthropic Claude API / Claude Code CLI
    if pid in ("anthropic", "claude"):
        if re.search(r"claude-(?:3(?:[.-]0|[.-]5)?|2)", mid) and "3-7" not in mid and "3.7" not in mid:
            return ()
        if re.search(r"claude-(?:[5-9]|(?:opus|sonnet|haiku)-(?:4[.-][7-9]|[5-9]))", mid):
            return ("low", "medium", "high", "xhigh", "max")
        if "claude" in mid or mid in ("opus", "sonnet", "haiku"):
            return ("low", "medium", "high", "max")
        return ("low", "medium", "high", "max")

    # 3. OpenAI API / Codex CLI
    if pid in ("openai", "codex"):
        if re.match(r"^gpt-(?:[5-9]|\d{2,})", mid) or "codex" in mid:
            return ("low", "medium", "high", "xhigh")
        if re.match(r"^o[134](?:[-.]|$)", mid):
            return ("low", "medium", "high")
        if re.match(r"^(?:gpt-4|gpt-3\.5|chatgpt|davinci|babbage)", mid):
            return ()
        return ("low", "medium", "high", "xhigh")

    # 4. xAI Grok API
    if pid == "xai":
        if re.match(r"^grok-(?:4\.[5-9]|4-[5-9]|[5-9])", mid):
            return ("low", "medium", "high", "xhigh")
        if re.match(r"^grok-4(?:[-.]|$)", mid):
            return ("low", "medium", "high")
        if re.match(r"^grok-3(?:[-.]|$)", mid):
            return ("low", "high")
        if re.match(r"^grok-2(?:[-.]|$)", mid):
            return ()
        return ("low", "medium", "high")

    # 5. Kimi (Moonshot AI)
    if pid == "kimi":
        if re.match(r"^kimi-k(?:[3-9]|\d{2,})", mid):
            return ("low", "medium", "high", "xhigh", "max")
        if mid.startswith("kimi-k2") or mid.startswith("moonshot-v1"):
            return ()
        return ("low", "medium", "high")

    # 6. Z.ai (Zhipu GLM)
    if pid == "zai":
        if re.match(r"^glm-(?:[5-9]|\d{2,})", mid):
            return ("low", "high", "max")
        if mid.startswith("glm-4") or mid.startswith("glm-3"):
            return ()
        return ("low", "high", "max")

    # 7. DeepSeek (live verified on api.deepseek.com/v1)
    if pid == "deepseek":
        if re.match(r"^deepseek-(?:v[4-9]|flash|r[2-9])", mid):
            return ("none", "low", "high", "max")
        if mid in ("deepseek-chat", "deepseek-coder") or mid.startswith("deepseek-v3"):
            return ()
        if "reasoner" in mid:
            return ("low", "high", "max")
        return ("none", "low", "high", "max")

    # 8. MiniMax
    if pid == "minimax":
        if re.match(r"^minimax-m(?:[3-9]|\d{2,})", mid):
            return ("low", "medium", "high", "xhigh", "max")
        if re.match(r"^(?:minimax-m[12]|abab)", mid):
            return ()
        return ("low", "medium", "high")

    # Agy standalone (non-variant) models like Orchestrator (Neon) have fixed effort
    if pid == "agy":
        return ()

    return _sort_effort_levels([str(x).strip().lower() for x in default_levels])


def _extract_label_effort(label: str) -> tuple[str, str] | None:
    m = _EFFORT_LABEL_SUFFIX_RE.match((label or "").strip())
    if not m:
        return None
    base = m.group("base").strip()
    eff = m.group("effort").strip().lower()
    if eff == "minimal":
        eff = "low"
    if not base or eff not in _VALID_EFFORTS:
        return None
    return base, eff


def _pick_default_variant(variants: Mapping[str, str]) -> str:
    for pref in ("high", "medium", "low", "xhigh", "max", "none"):
        if pref in variants:
            return variants[pref]
    return next(iter(variants.values()), "")


def group_model_families(
    entries: Sequence[tuple[str, str]],
    *,
    provider_or_cli_id: str = "",
    default_effort_levels: Sequence[str] = (),
) -> list[ModelFamily]:
    """Group effort-suffixed variants into clean model families and resolve exact effort tiers."""
    normalized_entries: list[tuple[str, str]] = []
    for raw_id, raw_lbl in entries:
        mid = (raw_id or "").strip()
        lbl = (raw_lbl or mid).strip()
        if mid:
            normalized_entries.append((mid, lbl))
    if not normalized_entries:
        return []

    # Check ID-only effort sibling groups (only group bare IDs when >=2 distinct effort levels share a base)
    id_base_efforts: dict[str, set[str]] = {}
    for mid, lbl in normalized_entries:
        if _extract_label_effort(lbl) is None:
            m_id = _EFFORT_ID_SUFFIX_RE.match(mid)
            if m_id:
                id_base_efforts.setdefault(m_id.group("base").lower(), set()).add(m_id.group("effort").lower())

    order: list[str] = []
    grouped_variants: dict[str, dict[str, str]] = {}
    grouped_labels: dict[str, str] = {}
    standalone: dict[str, tuple[str, str]] = {}

    for mid, lbl in normalized_entries:
        parsed_lbl = _extract_label_effort(lbl)
        if parsed_lbl is not None:
            base_lbl, eff = parsed_lbl
            key = f"fam:{base_lbl.lower()}"
            if key not in grouped_variants:
                order.append(key)
                grouped_variants[key] = {}
                grouped_labels[key] = base_lbl
            grouped_variants[key].setdefault(eff, mid)
            continue

        m_id = _EFFORT_ID_SUFFIX_RE.match(mid)
        if m_id and len(id_base_efforts.get(m_id.group("base").lower(), ())) >= 2:
            base_id = m_id.group("base")
            eff = m_id.group("effort").lower()
            key = f"fam:{base_id.lower()}"
            if key not in grouped_variants:
                order.append(key)
                grouped_variants[key] = {}
                grouped_labels[key] = base_id
            grouped_variants[key].setdefault(eff, mid)
            continue

        key = f"solo:{mid.lower()}"
        if key not in standalone:
            order.append(key)
            standalone[key] = (mid, lbl)

    families: list[ModelFamily] = []
    for key in order:
        if key in grouped_variants:
            variants = grouped_variants[key]
            sorted_effs = _sort_effort_levels(list(variants.keys()))
            ordered_pairs = tuple((eff, variants[eff]) for eff in sorted_effs)
            families.append(
                ModelFamily(
                    label=grouped_labels[key],
                    default_model_id=_pick_default_variant(variants),
                    effort_levels=sorted_effs,
                    variant_ids=ordered_pairs,
                )
            )
        else:
            mid, lbl = standalone[key]
            effs = resolve_model_effort_levels(
                provider_or_cli_id,
                mid,
                default_levels=default_effort_levels,
            )
            families.append(
                ModelFamily(
                    label=lbl,
                    default_model_id=mid,
                    effort_levels=effs,
                    variant_ids=(),
                )
            )
    return families


def _map_cli_effort(effort: str, supported: tuple[str, ...]) -> str:
    if not effort or not supported:
        return ""
    if effort in supported:
        return effort
    if effort == "xhigh" and "max" in supported:
        return "max"
    if effort == "max" and "xhigh" in supported:
        return "xhigh"
    return ""


def build_cli_agent_cmd(cli_id: str, *, model: str = "", effort: str = "") -> str:
    """Build an AGENT_CMD command string for a supported local CLI subscription."""
    spec = _CLI_BY_ID.get((cli_id or "").strip().lower())
    if spec is None:
        supported = ", ".join(s.id for s in CLI_SPECS)
        raise ValueError(f"Unsupported CLI id {cli_id!r} (expected one of: {supported})")

    parts = [spec.base_cmd]
    clean_model = (model or "").strip()
    if clean_model and spec.model_flag:
        parts.append(f"{spec.model_flag} {shlex.quote(clean_model)}")

    norm_effort = normalize_effort(effort)
    mapped_effort = _map_cli_effort(norm_effort, spec.effort_levels)
    if mapped_effort and spec.effort_style:
        if spec.effort_style.endswith("="):
            parts.append(f"{spec.effort_style}{mapped_effort}")
        else:
            parts.append(f"{spec.effort_style} {mapped_effort}")

    return " ".join(parts)


def _clean_single_line(text: str, secrets: tuple[str, ...], *, limit: int = 120) -> str:
    stripped = _ANSI_ESCAPE_RE.sub("", text or "")
    for line in stripped.splitlines():
        clean = " ".join(line.split()).strip()
        if clean:
            redacted = redact_secret_values(clean, *secrets)
            return redacted[:limit]
    return ""


def _has_nonempty_file(path: Path) -> bool:
    try:
        if not path.is_file():
            return False
        raw = path.read_text(encoding="utf-8", errors="replace").strip()
        return bool(raw) and raw not in ("{}", "[]", "null")
    except OSError:
        return False


def _dict_has_auth_credential(obj: Any) -> bool:
    if isinstance(obj, dict):
        for k, v in obj.items():
            k_low = str(k).strip().lower()
            if k_low in _KIMI_AUTH_KEYS and isinstance(v, str) and v.strip():
                return True
            if isinstance(v, (dict, list)) and _dict_has_auth_credential(v):
                return True
    elif isinstance(obj, list):
        for item in obj:
            if isinstance(item, (dict, list)) and _dict_has_auth_credential(item):
                return True
    return False


def _kimi_config_has_auth(path: Path) -> bool:
    try:
        if not path.is_file():
            return False
        raw = path.read_text(encoding="utf-8", errors="replace").strip()
        if not raw:
            return False
        parsed = json.loads(raw)
        return _dict_has_auth_credential(parsed)
    except (OSError, ValueError):
        return False


def _resolve_home_dir(env_map: Mapping[str, str]) -> Path | None:
    raw = (env_map.get("HOME") or env_map.get("USERPROFILE") or "").strip()
    if raw:
        try:
            return Path(raw).expanduser()
        except RuntimeError:
            return Path(raw)
    try:
        return Path.home()
    except RuntimeError:
        return None


def _collect_provider_secrets(env_map: Mapping[str, str]) -> tuple[str, ...]:
    vals: list[str] = []
    for key in (*PROVIDER_ENV_KEYS, "LLM_API_KEY", "SOCIALDATA_API_KEY", "X_BEARER_TOKEN"):
        val = (env_map.get(key) or "").strip()
        if val:
            vals.append(val)
    return tuple(vals)


def _run_auth_probe(
    cmd: list[str],
    *,
    env_map: Mapping[str, str],
    timeout: float,
) -> subprocess.CompletedProcess[str] | None:
    proc_env = {str(k): str(v) for k, v in env_map.items()}
    proc_env.setdefault("PYTHONUTF8", "1")
    try:
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdin=subprocess.DEVNULL,
            timeout=timeout,
            env=proc_env,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def _probe_cli_auth(
    spec: CliSpec,
    binary_path: str,
    env_map: Mapping[str, str],
    home_dir: Path | None,
    timeout: float,
    secrets: tuple[str, ...],
) -> tuple[str, str]:
    if spec.id == "agy":
        res = _run_auth_probe([binary_path, "login", "--status"], env_map=env_map, timeout=timeout)
        if res is None:
            return ("expired", "Auth status check timed out or failed")
        combined = f"{res.stdout or ''}\n{res.stderr or ''}"
        low = combined.lower()
        summary = _clean_single_line(combined, secrets)
        if res.returncode == 0 and not any(tok in low for tok in _AUTH_NEGATIVE_HINTS):
            return ("ready", summary or "Signed in")
        return ("expired", summary or "Not signed in (run `agy login`)")

    if spec.id == "claude":
        res = _run_auth_probe([binary_path, "auth", "status"], env_map=env_map, timeout=timeout)
        if res is None:
            return ("expired", "Auth status check timed out or failed")
        stdout_text = (res.stdout or "").strip()
        if stdout_text.startswith("{"):
            try:
                parsed = json.loads(stdout_text)
            except ValueError:
                parsed = None
            if isinstance(parsed, dict) and "loggedIn" in parsed:
                if parsed.get("loggedIn") is True:
                    method = str(parsed.get("authMethod") or "").strip()
                    detail = f"Signed in ({method})" if method else "Signed in"
                    return ("ready", redact_secret_values(detail, *secrets))
                return ("expired", "Session expired or not logged in (run `claude auth login`)")
        combined = f"{res.stdout or ''}\n{res.stderr or ''}"
        low = combined.lower()
        summary = _clean_single_line(combined, secrets)
        if res.returncode == 0 and not any(tok in low for tok in _AUTH_NEGATIVE_HINTS):
            return ("ready", summary or "Signed in")
        return ("expired", summary or "Session expired (run `claude auth login`)")

    if spec.id == "codex":
        res = _run_auth_probe([binary_path, "login", "status"], env_map=env_map, timeout=timeout)
        if res is not None:
            combined = f"{res.stdout or ''}\n{res.stderr or ''}"
            low = combined.lower()
            summary = _clean_single_line(combined, secrets)
            if res.returncode == 0 and not any(tok in low for tok in _AUTH_NEGATIVE_HINTS):
                return ("ready", summary or "Signed in")
            if not any(tok in low for tok in _CODEX_UNSUPPORTED_SUBCMD_HINTS):
                return ("expired", summary or "Not signed in (run `codex login`)")
        if home_dir is not None and _has_nonempty_file(home_dir / ".codex" / "auth.json"):
            return ("ready", "Credentials found (~/.codex/auth.json)")
        return ("expired", "Not signed in (run `codex login`)")

    if spec.id == "gemini":
        if home_dir is not None and _has_nonempty_file(home_dir / ".gemini" / "oauth_creds.json"):
            return ("ready", "Signed in (~/.gemini/oauth_creds.json)")
        if (env_map.get("GEMINI_API_KEY") or env_map.get("GOOGLE_API_KEY") or "").strip():
            return ("ready", "Authenticated via Gemini API key")
        return ("unauthenticated", "Not signed in (run `gemini` or set GEMINI_API_KEY)")

    if spec.id == "kimi":
        if home_dir is not None and (
            _has_nonempty_file(home_dir / ".kimi" / "credentials.json")
            or _kimi_config_has_auth(home_dir / ".kimi" / "config.json")
        ):
            return ("ready", "Credentials found (~/.kimi)")
        if (env_map.get("KIMI_API_KEY") or env_map.get("MOONSHOT_API_KEY") or "").strip():
            return ("ready", "Authenticated via Kimi API key")
        return ("unauthenticated", "Not signed in (run `kimi` or set KIMI_API_KEY)")

    return ("unauthenticated", "Auth check not configured")


def discover_local_engines(
    env: Mapping[str, str] | None = None,
    *,
    check_auth: bool = True,
    timeout: float = 10.0,
) -> list[DetectedEngine]:
    """Scan local PATH CLIs and mainstream provider env keys without reading keychains/cookies."""
    env_map = os.environ if env is None else env
    search_path = (env_map.get("PATH") or "").strip()
    home_dir = _resolve_home_dir(env_map)
    secrets = _collect_provider_secrets(env_map)

    ready_clis: list[DetectedEngine] = []
    inactive_clis: list[DetectedEngine] = []

    if search_path:
        installed_specs: list[tuple[CliSpec, str]] = []
        for spec in CLI_SPECS:
            binary_path = shutil.which(spec.binary, path=search_path)
            if binary_path:
                installed_specs.append((spec, binary_path))

        if check_auth and len(installed_specs) > 1:
            def _probe_one(item: tuple[CliSpec, str]) -> tuple[str, str]:
                sp, bp = item
                return _probe_cli_auth(sp, bp, env_map, home_dir, timeout, secrets)

            with ThreadPoolExecutor(max_workers=min(5, len(installed_specs))) as pool:
                probe_results = list(pool.map(_probe_one, installed_specs))
        else:
            probe_results = [
                (
                    _probe_cli_auth(sp, bp, env_map, home_dir, timeout, secrets)
                    if check_auth
                    else ("ready", f"Installed on PATH ({sp.binary})")
                )
                for sp, bp in installed_specs
            ]

        for (spec, _bp), (status, detail) in zip(installed_specs, probe_results):
            engine = DetectedEngine(
                kind="cli",
                id=spec.id,
                vendor=spec.vendor,
                label=spec.label,
                status=status,
                detail=detail,
                command=spec.base_cmd,
                env_var="",
                rest_provider="",
                base_url="",
                supports_effort=bool(spec.effort_levels),
                effort_levels=spec.effort_levels,
            )
            if status == "ready":
                ready_clis.append(engine)
            else:
                inactive_clis.append(engine)

    ready_env_keys: list[DetectedEngine] = []
    for preset in PROVIDER_CATALOG:
        matched_var = ""
        for var_name in preset.env_vars:
            if (env_map.get(var_name) or "").strip():
                matched_var = var_name
                break
        if not matched_var:
            continue
        ready_env_keys.append(
            DetectedEngine(
                kind="env_key",
                id=preset.id,
                vendor=preset.vendor,
                label=f"{preset.label} ({matched_var})",
                status="ready",
                detail=f"Detected from {matched_var}",
                command="",
                env_var=matched_var,
                rest_provider=preset.rest_provider,
                base_url=preset.base_url,
                supports_effort=bool(preset.effort_levels),
                effort_levels=preset.effort_levels,
            )
        )

    return [*ready_clis, *ready_env_keys, *inactive_clis]


def _parse_cli_models_output(stdout_text: str) -> list[tuple[str, str]]:
    text = _ANSI_ESCAPE_RE.sub("", stdout_text or "").strip()
    if not text:
        return []

    if text.startswith("[") or text.startswith("{"):
        try:
            parsed = json.loads(text)
        except ValueError:
            parsed = None
        items = parsed if isinstance(parsed, list) else (parsed.get("models") if isinstance(parsed, dict) else None)
        if isinstance(items, list):
            json_models: list[tuple[str, str]] = []
            seen_ids: set[str] = set()
            for item in items:
                if isinstance(item, str) and item.strip():
                    mid = item.strip()
                    label = mid
                elif isinstance(item, dict):
                    mid = str(item.get("id") or item.get("model") or item.get("name") or "").strip()
                    label = str(item.get("displayName") or item.get("label") or item.get("name") or mid).strip()
                else:
                    continue
                if mid and mid not in seen_ids:
                    seen_ids.add(mid)
                    json_models.append((mid, label or mid))
            if json_models:
                return json_models

    results: list[tuple[str, str]] = []
    seen: set[str] = set()
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or _TABLE_SEP_RE.match(line):
            continue
        cleaned = _BULLET_PREFIX_RE.sub("", line).strip()
        if not cleaned:
            continue
        cols = re.split(r"\t+|\s{2,}", cleaned, maxsplit=1)
        raw_first = cols[0].strip()
        if len(cols) == 1 and " " in raw_first:
            first_tok, rest = raw_first.split(" ", 1)
            rest_clean = rest.strip()
            if _MODEL_ID_RE.match(first_tok) and rest_clean.startswith("(") and rest_clean.endswith(")"):
                model_id = first_tok
                label = cleaned
            else:
                continue
        else:
            model_id = raw_first
            label = cols[1].strip() if len(cols) > 1 and cols[1].strip() else model_id
        if not model_id or not _MODEL_ID_RE.match(model_id):
            continue
        low_id = model_id.lower()
        low_label = label.lower()
        if low_id in ("id", "model", "models", "model_id") and low_label in (
            "name",
            "display name",
            "label",
            "description",
            "status",
            low_id,
        ):
            continue
        if model_id.lower().startswith(("available ", "supported ", "total:", "usage:")):
            continue
        if model_id not in seen:
            seen.add(model_id)
            results.append((model_id, label))
    return results


def fetch_cli_models(
    cli_id: str,
    *,
    env: Mapping[str, str] | None = None,
    timeout: float = 20.0,
) -> list[tuple[str, str]]:
    """Query live available models from a local CLI (currently supported for `agy models`)."""
    clean_id = (cli_id or "").strip().lower()
    if clean_id != "agy":
        return []
    env_map = os.environ if env is None else env
    search_path = (env_map.get("PATH") or "").strip()
    binary_path = shutil.which("agy", path=search_path) if search_path else None
    if not binary_path:
        return []
    res = _run_auth_probe([binary_path, "models"], env_map=env_map, timeout=timeout)
    if res is None or res.returncode != 0:
        return []
    return _parse_cli_models_output(res.stdout or "")


def _is_text_model_id(model_id: str) -> bool:
    low = model_id.lower()
    return not any(tok in low for tok in _NON_TEXT_MODEL_TOKENS)


_REST_AUTH_ERROR_HINTS = (
    "api key",
    "api_key",
    "invalid key",
    "incorrect api key",
    "authentication",
    "unauthorized",
    "invalid x-api-key",
    "login fail",
    "token expired",
    "authorized_error",
)


def _extract_rest_error_summary(resp: Any, api_key: str) -> str:
    raw = str(getattr(resp, "text", "") or "").strip()
    msg = ""
    if raw.startswith("{"):
        try:
            parsed = json.loads(raw)
        except ValueError:
            parsed = None
        if isinstance(parsed, dict):
            err = parsed.get("error")
            if isinstance(err, dict):
                msg = str(err.get("message") or err.get("error") or "").strip()
            elif isinstance(err, str):
                msg = err.strip()
            if not msg:
                msg = str(parsed.get("message") or "").strip()
    summary = msg or " ".join(raw.split())[:180]
    return redact_secret_values(summary, api_key)[:200]


def _is_rest_auth_error(status: int, summary: str) -> bool:
    if status in (401, 403):
        return True
    if status == 400:
        low = (summary or "").lower()
        return any(tok in low for tok in _REST_AUTH_ERROR_HINTS)
    return False


def probe_rest_models(
    rest_provider: str,
    api_key: str,
    base_url: str,
    *,
    alt_base_urls: Sequence[str] = (),
    timeout: float = 15.0,
) -> ModelProbeResult:
    """Probe GET <base_url>/models (and optional alternate regional URLs) with header-only auth."""
    provider = (rest_provider or "openai").strip().lower()
    clean_key = (api_key or "").strip()
    clean_base = (base_url or "").strip().rstrip("/")
    if not clean_key or not clean_base:
        return ModelProbeResult(
            ok=False,
            models=(),
            resolved_base_url=clean_base,
            status_code=0,
            auth_error=False,
            error="Missing API key or base URL",
        )

    candidates: list[str] = []
    for raw_u in (clean_base, *alt_base_urls):
        norm_u = (raw_u or "").strip().rstrip("/")
        if norm_u and norm_u not in candidates:
            candidates.append(norm_u)

    if provider == "gemini":
        headers = {"x-goog-api-key": clean_key}
    elif provider == "anthropic":
        headers = {
            "x-api-key": clean_key,
            "anthropic-version": "2023-06-01",
        }
    else:
        headers = {"Authorization": f"Bearer {clean_key}"}

    session = get_thread_session()
    first_failure: ModelProbeResult | None = None

    for cand_base in candidates:
        endpoint = f"{cand_base}/models"
        try:
            resp = session.get(endpoint, headers=headers, timeout=timeout)
        except requests.RequestException as exc:
            err_txt = redact_secret_values(str(exc), clean_key)[:200]
            fail = ModelProbeResult(
                ok=False,
                models=(),
                resolved_base_url=cand_base,
                status_code=0,
                auth_error=False,
                error=err_txt or "Connection failed",
            )
            if first_failure is None:
                first_failure = fail
            continue

        status = int(getattr(resp, "status_code", 0) or 0)
        if status >= 400 or status <= 0:
            summary = _extract_rest_error_summary(resp, clean_key)
            err_msg = f"HTTP {status}: {summary}" if summary else f"HTTP {status}"
            fail = ModelProbeResult(
                ok=False,
                models=(),
                resolved_base_url=cand_base,
                status_code=status,
                auth_error=_is_rest_auth_error(status, summary),
                error=err_msg,
            )
            if first_failure is None:
                first_failure = fail
            continue

        try:
            data: Any = resp.json()
        except ValueError:
            fail = ModelProbeResult(
                ok=False,
                models=(),
                resolved_base_url=cand_base,
                status_code=status,
                auth_error=False,
                error="Invalid JSON from /models",
            )
            if first_failure is None:
                first_failure = fail
            continue

        if not isinstance(data, dict):
            fail = ModelProbeResult(
                ok=False,
                models=(),
                resolved_base_url=cand_base,
                status_code=status,
                auth_error=False,
                error="Unexpected /models response format",
            )
            if first_failure is None:
                first_failure = fail
            continue

        raw_items = data.get("models") if provider == "gemini" else (data.get("data") or data.get("models"))
        if not isinstance(raw_items, list):
            raw_items = []

        models: list[str] = []
        seen: set[str] = set()
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            if provider == "gemini":
                methods = item.get("supportedGenerationMethods")
                if isinstance(methods, list) and methods and "generateContent" not in methods:
                    continue
                raw_id = str(item.get("name") or item.get("id") or "").strip()
                if raw_id.startswith("models/"):
                    raw_id = raw_id[len("models/") :]
            else:
                raw_id = str(item.get("id") or item.get("name") or "").strip()
            if not raw_id or not _is_text_model_id(raw_id):
                continue
            if raw_id not in seen:
                seen.add(raw_id)
                models.append(raw_id)

        return ModelProbeResult(
            ok=True,
            models=tuple(models),
            resolved_base_url=cand_base,
            status_code=status,
            auth_error=False,
            error="",
        )

    assert first_failure is not None
    return first_failure


def fetch_rest_models(
    rest_provider: str,
    api_key: str,
    base_url: str,
    *,
    timeout: float = 15.0,
) -> list[str]:
    """Query GET <base_url>/models using header-only auth, filtering out non-text models."""
    res = probe_rest_models(rest_provider, api_key, base_url, timeout=timeout)
    return list(res.models) if res.ok else []
