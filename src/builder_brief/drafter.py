"""Optional zero-LLM-SDK headless drafter (AGENT_CMD or pure-requests REST) and delivery hook."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Mapping, Sequence
from urllib.parse import urlsplit

import requests

from builder_brief.ai_discovery import (
    CLI_SPECS,
    PROVIDER_CATALOG,
    PROVIDER_ENV_KEYS,
    discover_local_engines,
    normalize_effort,
)
from builder_brief.blog_fetcher import fetch_blog_article, record_blog_digest
from builder_brief.config import (
    CENTRAL_FEED_BASE,
    DEFAULT_LOCAL_DIR,
    DEFAULT_USER_DIR,
    apply_user_env,
    load_config,
    load_prompts,
    prune_configured_local_artifacts,
    resolve_retention_days,
)
from builder_brief.feed_client import (
    _http_get_json,
    prepare_blogs_payload,
    prepare_gh_hn_payload,
    prepare_morning_payload,
    prepare_podcast_week_payload,
    prepare_x_payload,
    record_morning_digest,
)
from builder_brief.gh_hn_fetcher import record_gh_hn_digest
from builder_brief.io_utils import (
    atomic_write_text,
    get_thread_session,
    prune_local_digests,
    redact_secret_values,
    tz_now,
)
from builder_brief.verify_digest import (
    extract_allowed_url_keys,
    sanitize_draft_markdown,
    verify_digest_markdown,
)
from builder_brief.x_fetcher import record_x_digest
from builder_brief.youtube_transcript import build_chapter_buckets, fetch_transcript

_SUPPORTED_KINDS = frozenset({"x", "podcast-week", "yt", "blog", "blog-deep", "gh-hn", "morning"})
_REASONING_MODEL_PREFIX_RE = re.compile(r"^(?:.*/)?o[134](?:$|[-_])", re.IGNORECASE)
_SUPPORTED_PROVIDERS = frozenset({"openai", "gemini", "anthropic"})

_DEFAULT_BASE_URLS = {
    "openai": "https://api.openai.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta",
    "anthropic": "https://api.anthropic.com/v1",
}
_DEFAULT_MODELS = {
    "openai": "gpt-4o-mini",
    "gemini": "gemini-2.5-flash",
    "anthropic": "claude-sonnet-4-20250514",
}
_SECRET_ENV_KEYS = (
    "SOCIALDATA_API_KEY",
    "X_BEARER_TOKEN",
    "YOUTUBE_DATA_API_KEY",
    "YOUTUBE_TRANSCRIPT_API_KEY",
    "LLM_API_KEY",
    *PROVIDER_ENV_KEYS,
    "HTTPS_PROXY",
    "HTTP_PROXY",
)
_PROVIDER_PRESET_BY_ID = {preset.id: preset for preset in PROVIDER_CATALOG}
_CLI_SPEC_IDS = frozenset(spec.id for spec in CLI_SPECS)


def _collect_env_secrets(env_map: Mapping[str, str] | None = None) -> list[str]:
    source = env_map if env_map is not None else os.environ
    secrets: list[str] = []
    for key in _SECRET_ENV_KEYS:
        val = (source.get(key) or "").strip()
        if val:
            secrets.append(val)
    return secrets


redact_with_secrets = redact_secret_values


def _split_command(raw_cmd: str, *, posix: bool | None = None) -> list[str]:
    """Tokenize a command string safely across POSIX and Windows without shell=True."""
    text = (raw_cmd or "").strip()
    if not text:
        raise ValueError("Command string is empty")
    if text.startswith("["):
        try:
            parsed = json.loads(text)
        except ValueError:
            parsed = None
        if isinstance(parsed, list) and parsed and all(isinstance(x, str) and bool(x.strip()) for x in parsed):
            return [str(x) for x in parsed]
    use_posix = (os.name != "nt") if posix is None else posix
    tokens = shlex.split(text, posix=use_posix)
    if not use_posix:
        cleaned: list[str] = []
        for tok in tokens:
            if len(tok) >= 2 and ((tok[0] == '"' and tok[-1] == '"') or (tok[0] == "'" and tok[-1] == "'")):
                tok = tok[1:-1]
            cleaned.append(tok)
        tokens = cleaned
    if not tokens:
        raise ValueError("Command string produced no tokens")
    return tokens


def prepare_yt_payload(
    url_or_id: str,
    *,
    prefer_free: bool = True,
    user_dir: Path | None = None,
    repo_root: Path | None = None,
    paid_api_key: str | None = None,
    cfg: dict[str, Any] | None = None,
    env: Mapping[str, str] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Fetch verified YouTube transcript, chapter buckets, and prompts into a uniform payload dict."""
    u_dir = Path(user_dir) if user_dir is not None else DEFAULT_USER_DIR
    eff_cfg = copy.deepcopy(cfg) if cfg is not None else load_config(u_dir)
    language = str(eff_cfg.get("language") or "en")
    retention_days = resolve_retention_days(eff_cfg)
    prune_configured_local_artifacts(eff_cfg, user_dir=u_dir, now=now)

    env_map = env if env is not None else os.environ
    resolved_paid = (
        paid_api_key
        if paid_api_key is not None
        else (env_map.get("YOUTUBE_TRANSCRIPT_API_KEY") or os.environ.get("YOUTUBE_TRANSCRIPT_API_KEY") or "")
    ).strip()

    tx_data = fetch_transcript(
        url_or_id,
        prefer_free=prefer_free,
        cache_dir=u_dir / "cache" / "transcripts",
        paid_api_key=resolved_paid,
        cache_retention_days=retention_days,
        prune_cache=False,
        now=now,
    )
    video_id = str(tx_data.get("video_id") or "")
    duration_seconds = int(tx_data.get("duration_seconds") or 0)
    transcript_text = str(tx_data.get("transcript") or "")
    chapters = list(tx_data.get("chapters") or [])

    buckets = build_chapter_buckets(
        transcript_text,
        chapters=chapters,
        duration_seconds=duration_seconds or None,
        video_id=video_id,
    )
    prompts = load_prompts(["podcast-deep-nav", "translate"], user_dir=u_dir, repo_root=repo_root)

    return {
        "kind": "yt",
        "video_id": video_id,
        "url": str(tx_data.get("url") or (f"https://youtu.be/{video_id}" if video_id else "")),
        "title": str(tx_data.get("title") or ""),
        "channel": str(tx_data.get("channel") or ""),
        "duration_seconds": duration_seconds,
        "description": str(tx_data.get("description") or ""),
        "chapters": chapters,
        "buckets": buckets,
        "transcript": transcript_text,
        "language": language,
        "transcript_language": str(tx_data.get("language") or ""),
        "source": str(tx_data.get("source") or ""),
        "coverage": float(tx_data.get("coverage") or 0.0),
        "cached": bool(tx_data.get("cached", False)),
        "prompts": prompts,
        "config": eff_cfg,
    }


def prepare_blog_deep_payload(
    url: str,
    *,
    user_dir: Path | None = None,
    repo_root: Path | None = None,
    cfg: dict[str, Any] | None = None,
    feed_base_url: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Fetch a single blog post (cache -> live SSRF HTML -> central feed fallback) for Step-2 Deep-Dive."""
    u_dir = Path(user_dir) if user_dir is not None else DEFAULT_USER_DIR
    eff_cfg = copy.deepcopy(cfg) if cfg is not None else load_config(u_dir)
    language = str(eff_cfg.get("language") or "en")
    retention_days = resolve_retention_days(eff_cfg)
    prune_configured_local_artifacts(eff_cfg, user_dir=u_dir, now=now)

    b_mode = str((eff_cfg.get("blog") or {}).get("mode") or "central_feed")

    def _load_central_feed_items() -> list[dict[str, Any]]:
        if not (b_mode == "central_feed" or feed_base_url):
            return []
        try:
            base_url = (feed_base_url or CENTRAL_FEED_BASE).rstrip("/")
            feed_doc = _http_get_json(f"{base_url}/feed-blogs.json", allow_404=True, timeout=12.0)
            if isinstance(feed_doc, dict) and isinstance(feed_doc.get("items"), list):
                return [i for i in feed_doc["items"] if isinstance(i, dict)]
        except Exception:
            return []
        return []

    article = fetch_blog_article(
        url,
        cache_dir=u_dir / "cache" / "blogs",
        feed_items_loader=_load_central_feed_items,
        cache_retention_days=retention_days,
        prune_cache=False,
        now=now,
    )
    prompts = load_prompts(["blog-deep-dive", "translate"], user_dir=u_dir, repo_root=repo_root)

    return {
        "kind": "blog-deep",
        "url": article["url"],
        "title": article["title"],
        "blog_name": article["blog_name"],
        "published_at": article["published_at"],
        "content": article["content"],
        "char_count": article["char_count"],
        "excerpt_only": article["excerpt_only"],
        "excerpt_reason": article["excerpt_reason"],
        "source": article["source"],
        "cached": article["cached"],
        "language": language,
        "prompts": prompts,
        "config": eff_cfg,
    }


def _format_podcast_episodes_context(payload: dict[str, Any]) -> str:
    episodes = payload.get("episodes")
    if not isinstance(episodes, list) or not episodes:
        return "No qualifying podcast episodes found for this window."

    lines: list[str] = []
    stats = payload.get("stats") if isinstance(payload.get("stats"), dict) else {}
    if stats:
        lines.append(
            f"[Podcast Shortlist Context] mode={stats.get('mode', payload.get('mode', ''))} "
            f"days={payload.get('days', stats.get('days', 7))} "
            f"date={payload.get('date', '')} "
            f"episodes={len(episodes)}"
        )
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
        lines.append(f"--- {idx}. {title} ({channel})")
        lines.append(f"[Video ID] {vid} | [URL] {url} | [Published] {pub} | [Duration] {dur}s")
        desc = str(ep.get("description") or "").strip()
        if desc:
            lines.append(f"[Description] {desc[:1200]}")
        chapters = ep.get("chapters") or []
        if isinstance(chapters, list) and chapters:
            chap_str = ", ".join(
                f"{ch.get('timestamp', '')} {ch.get('title', '')}".strip()
                for ch in chapters
                if isinstance(ch, dict)
            )
            if chap_str:
                lines.append(f"[Chapters] {chap_str}")
        tx = str(ep.get("transcript_for_step1") or ep.get("transcript") or "").strip()
        if tx:
            lines.append("[Grounded Transcript Excerpt]")
            lines.append(tx)
        else:
            err = str(ep.get("transcript_error") or "unavailable")
            lines.append(f"[Transcript Unavailable: {err}]")
        lines.append("")
    return "\n".join(lines).strip()


def _format_yt_context(payload: dict[str, Any]) -> str:
    lines = [
        "[YouTube Deep-Nav Video Metadata]",
        f"video_id: {payload.get('video_id', '')}",
        f"url: {payload.get('url', '')}",
        f"title: {payload.get('title', '')}",
        f"channel: {payload.get('channel', '')}",
        f"duration_seconds: {payload.get('duration_seconds', 0)}",
    ]
    desc = str(payload.get("description") or "").strip()
    if desc:
        lines.append(f"description:\n{desc[:2000]}")

    chapters = payload.get("chapters") or []
    if isinstance(chapters, list) and chapters:
        lines.append("")
        lines.append("[Official Chapters]")
        for ch in chapters:
            if isinstance(ch, dict):
                lines.append(f"- {ch.get('timestamp', '')} (t={ch.get('start_seconds', 0)}) {ch.get('title', '')}")

    buckets = payload.get("buckets") or []
    if isinstance(buckets, list) and buckets:
        lines.append("")
        lines.append("[Timestamped Chapter / Segment Buckets]")
        for b in buckets:
            if not isinstance(b, dict):
                continue
            lines.append(
                f"=== {b.get('title', '')} | timestamp={b.get('timestamp', '')} | "
                f"start_seconds={b.get('start_seconds', 0)} | jump_url={b.get('jump_url', '')} ==="
            )
            lines.append(str(b.get("text") or ""))
            lines.append("")
    elif payload.get("transcript"):
        lines.append("")
        lines.append("[Grounded Timestamped Transcript]")
        lines.append(str(payload.get("transcript") or ""))

    return "\n".join(lines).strip()


def _format_blog_deep_context(payload: dict[str, Any]) -> str:
    lines = [
        "[Blog Deep-Dive Article Metadata]",
        f"url: {payload.get('url', '')}",
        f"title: {payload.get('title', '')}",
        f"blog_name: {payload.get('blog_name', '')}",
        f"published_at: {payload.get('published_at', '')}",
        f"char_count: {payload.get('char_count', 0)}",
        f"source: {payload.get('source', '')}",
    ]
    if payload.get("excerpt_only"):
        reason = str(payload.get("excerpt_reason") or "Full article text not publicly accessible")
        lines.append(f"[Paywalled / Excerpt Only: {reason}]")
    lines.append("")
    lines.append("[Grounded Article Text]")
    lines.append(str(payload.get("content") or ""))
    return "\n".join(lines).strip()


def _build_prompts(
    kind: str,
    payload: dict[str, Any],
    *,
    repair_feedback: str | None = None,
) -> tuple[str, str]:
    eff_kind = (kind or str(payload.get("kind") or "")).strip().lower()
    if eff_kind not in _SUPPORTED_KINDS:
        raise ValueError(f"Unsupported draft kind: {kind!r} (expected one of: {', '.join(sorted(_SUPPORTED_KINDS))})")

    cfg = payload.get("config") if isinstance(payload.get("config"), dict) else {}
    language = str(payload.get("language") or cfg.get("language") or "en")
    tz_name = str(cfg.get("timezone") or "UTC")
    date_str = str(payload.get("date") or "")

    sys_parts = [
        "You are Awesome Builder Brief, a factual technical digest editor.",
        "Output ONLY clean standard Markdown ready for delivery.",
        "Ground every claim, link, quote, and timestamp strictly in the input data; never invent missing details.",
        f"Target language: {language} | Timezone: {tz_name}" + (f" | Date: {date_str}" if date_str else ""),
    ]

    prompts_map = payload.get("prompts") if isinstance(payload.get("prompts"), dict) else {}
    for p_name, p_text in prompts_map.items():
        if isinstance(p_text, str) and p_text.strip():
            sys_parts.append(f"\n### Editorial Specification ({p_name})\n{p_text.strip()}")

    system_prompt = "\n".join(sys_parts).strip()

    if eff_kind == "x":
        ctx = str(payload.get("context_text") or "").strip()
        if not ctx:
            fallback_obj = {"items": payload.get("items") or [], "stats": payload.get("stats") or {}}
            ctx = json.dumps(fallback_obj, ensure_ascii=False, indent=2)
        user_prompt = f"[Mode: x]\n\n{ctx}"
    elif eff_kind == "podcast-week":
        user_prompt = f"[Mode: podcast-week]\n\n{_format_podcast_episodes_context(payload)}"
    elif eff_kind == "blog":
        ctx = str(payload.get("context_text") or "").strip()
        if not ctx:
            fallback_obj = {"items": payload.get("items") or [], "stats": payload.get("stats") or {}}
            ctx = json.dumps(fallback_obj, ensure_ascii=False, indent=2)
        user_prompt = f"[Mode: blog]\n\n{ctx}"
    elif eff_kind == "blog-deep":
        user_prompt = f"[Mode: blog-deep]\n\n{_format_blog_deep_context(payload)}"
    elif eff_kind == "gh-hn":
        ctx = str(payload.get("context_text") or "").strip()
        if not ctx:
            fallback_obj = {
                "github": payload.get("github") or {},
                "hacker_news": payload.get("hacker_news") or {},
                "stats": payload.get("stats") or {},
            }
            ctx = json.dumps(fallback_obj, ensure_ascii=False, indent=2)
        user_prompt = f"[Mode: gh-hn]\n\n{ctx}"
    elif eff_kind == "morning":
        ctx = str(payload.get("context_text") or "").strip()
        if not ctx:
            fallback_obj = {
                "date": payload.get("date") or "",
                "included_weekly": bool(payload.get("included_weekly")),
                "source_errors": payload.get("source_errors") or {},
                "deep_dive_index": payload.get("deep_dive_index") or [],
                "x": payload.get("x"),
                "gh_hn": payload.get("gh_hn"),
                "podcast": payload.get("podcast"),
                "blog": payload.get("blog"),
            }
            ctx = json.dumps(fallback_obj, ensure_ascii=False, indent=2)
        user_prompt = f"[Mode: morning]\n\n{ctx}"
    else:
        user_prompt = f"[Mode: yt]\n\n{_format_yt_context(payload)}"

    if repair_feedback and repair_feedback.strip():
        user_prompt += (
            "\n\n[VERIFICATION REPAIR FEEDBACK]\n"
            "Your previous draft failed deterministic verification. "
            "Fix every issue listed below strictly using verified URLs, metadata, and grounded input context:\n"
            f"{repair_feedback.strip()}"
        )

    return system_prompt, user_prompt


def _uses_stream_json_input(tokens: Sequence[str]) -> bool:
    for idx, tok in enumerate(tokens):
        clean = tok.strip().lower()
        if clean == "--input-format=stream-json":
            return True
        if clean == "--input-format" and idx + 1 < len(tokens):
            if tokens[idx + 1].strip().lower() == "stream-json":
                return True
    return False


def _uses_stream_json_output(tokens: Sequence[str]) -> bool:
    for idx, tok in enumerate(tokens):
        clean = tok.strip().lower()
        if clean == "--output-format=stream-json":
            return True
        if clean == "--output-format" and idx + 1 < len(tokens):
            if tokens[idx + 1].strip().lower() == "stream-json":
                return True
    return False


def _extract_stream_json_response(stdout_text: str, *, secrets: Sequence[str] = ()) -> str:
    result_obj: dict[str, Any] | None = None
    assistant_chunks: list[str] = []

    for raw_line in (stdout_text or "").splitlines():
        line = raw_line.strip()
        if not line or not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        event = str(obj.get("event") or obj.get("type") or "").strip().lower()
        if event == "result":
            result_obj = obj
        elif event in ("assistant", "message", "delta"):
            msg = obj.get("message")
            if isinstance(msg, dict) and isinstance(msg.get("content"), str):
                assistant_chunks.append(msg["content"])
            elif isinstance(obj.get("text"), str):
                assistant_chunks.append(obj["text"])

    if result_obj is not None:
        inner = result_obj.get("result")
        if result_obj.get("is_error") is True:
            raw_err = str(inner if isinstance(inner, str) else (result_obj.get("error") or result_obj.get("message") or ""))
            err_detail = redact_with_secrets(raw_err[:4000], *secrets)[:400]
            raise RuntimeError(f"AGENT_CMD stream-json returned error: {err_detail}")
        if isinstance(inner, str) and inner.strip():
            return inner.strip()
        res = inner if isinstance(inner, dict) else result_obj
        status = str(res.get("status") or "").strip().upper()
        if status and status != "SUCCESS":
            raw_err = str(res.get("error") or res.get("message") or res.get("response") or "")
            err_detail = redact_with_secrets(raw_err[:4000], *secrets)[:400]
            raise RuntimeError(f"AGENT_CMD stream-json returned status {status}: {err_detail}")
        response = res.get("response") or res.get("text") or res.get("content") or ""
        if isinstance(response, str) and response.strip():
            return response.strip()

    joined = "".join(assistant_chunks).strip()
    if joined:
        return joined
    raise RuntimeError("AGENT_CMD stream-json output contained no response content")


def _draft_via_agent_cmd(
    agent_cmd: str,
    prompt_text: str,
    *,
    env: Mapping[str, str] | None = None,
    timeout: int = 300,
) -> str:
    tokens = _split_command(agent_cmd)
    stream_json_in = _uses_stream_json_input(tokens)
    stream_json_out = _uses_stream_json_output(tokens)
    has_placeholder = any("{prompt}" in tok for tok in tokens)
    if has_placeholder:
        final_cmd = [tok.replace("{prompt}", prompt_text) for tok in tokens]
        stdin_text = None
    elif stream_json_in:
        final_cmd = tokens
        stdin_text = (
            json.dumps({"event": "user", "message": {"content": prompt_text}}, ensure_ascii=False)
            + "\n"
        )
    else:
        final_cmd = tokens
        stdin_text = prompt_text

    child_env = dict(os.environ)
    if env is not None:
        child_env.update({str(k): str(v) for k, v in env.items()})
    secrets = _collect_env_secrets(child_env)

    try:
        proc = subprocess.run(
            final_cmd,
            input=stdin_text,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            timeout=timeout,
            shell=False,
            env=child_env,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"AGENT_CMD timed out after {timeout}s: {redact_with_secrets(exc, *secrets)}") from exc
    except OSError as exc:
        raise RuntimeError(f"AGENT_CMD execution failed: {redact_with_secrets(exc, *secrets)}") from exc

    if proc.returncode != 0:
        raw_err = (proc.stderr or proc.stdout or "").strip()
        err_detail = redact_with_secrets(raw_err[:4000], *secrets)[:500]
        raise RuntimeError(f"AGENT_CMD exited with code {proc.returncode}: {err_detail}")

    output = (proc.stdout or "").strip()
    if not output:
        raw_err = (proc.stderr or "").strip()
        err_detail = redact_with_secrets(raw_err[:4000], *secrets)[:300]
        raise RuntimeError(f"AGENT_CMD returned empty output{': ' + err_detail if err_detail else ''}")
    if stream_json_out:
        return _extract_stream_json_response(output, secrets=secrets)
    return output


def _infer_provider(provider_raw: str, base_url: str, model: str) -> str:
    clean = (provider_raw or "").strip().lower()
    if clean:
        if clean not in _SUPPORTED_PROVIDERS:
            raise ValueError(
                f"Unsupported LLM_PROVIDER: {provider_raw!r} (expected one of: {', '.join(sorted(_SUPPORTED_PROVIDERS))})"
            )
        return clean
    base_low = (base_url or "").lower()
    model_low = (model or "").lower()
    if "anthropic" in base_low or model_low.startswith("claude"):
        return "anthropic"
    if "generativelanguage.googleapis.com" in base_low or model_low.startswith("gemini"):
        return "gemini"
    return "openai"


def _join_endpoint(base: str, suffix: str) -> str:
    b = base.rstrip("/")
    if b.endswith(suffix):
        return b
    return f"{b}{suffix}"


def _extract_rest_text(provider: str, data: Any) -> str:
    if not isinstance(data, dict):
        return ""
    if provider == "openai":
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            return ""
        msg = choices[0].get("message") if isinstance(choices[0], dict) else None
        if not isinstance(msg, dict):
            return ""
        content = msg.get("content")
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            parts = [
                str(part.get("text") or "")
                for part in content
                if isinstance(part, dict) and part.get("text")
            ]
            return "".join(parts).strip()
        return ""
    if provider == "gemini":
        candidates = data.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            return ""
        content = candidates[0].get("content") if isinstance(candidates[0], dict) else None
        parts = content.get("parts") if isinstance(content, dict) else None
        if not isinstance(parts, list):
            return ""
        texts = [str(p.get("text") or "") for p in parts if isinstance(p, dict) and p.get("text")]
        return "".join(texts).strip()
    if provider == "anthropic":
        blocks = data.get("content")
        if not isinstance(blocks, list):
            return ""
        texts: list[str] = []
        for blk in blocks:
            if not isinstance(blk, dict):
                continue
            b_type = blk.get("type")
            if b_type in (None, "text") and blk.get("text"):
                texts.append(str(blk.get("text")))
        return "".join(texts).strip()
    return ""


def _resolve_rest_temperature(cfg_env: Mapping[str, str], model: str) -> float | None:
    raw = (cfg_env.get("LLM_TEMPERATURE") or "").strip()
    if raw:
        if raw.lower() in ("unset", "none", "off", "omit", "null"):
            return None
        try:
            return float(raw)
        except ValueError as exc:
            raise ValueError(f"Invalid LLM_TEMPERATURE: {raw!r}") from exc

    clean_model = (model or "").strip().lower()
    if clean_model.startswith("models/"):
        clean_model = clean_model[len("models/") :]
    if _REASONING_MODEL_PREFIX_RE.match(clean_model) or "reasoner" in clean_model:
        return None
    return 0.2


def _apply_rest_effort(provider: str, body: dict[str, Any], effort: str) -> bool:
    norm = normalize_effort(effort)
    if not norm:
        return False
    if provider == "openai":
        body["reasoning_effort"] = "xhigh" if norm == "max" else norm
        return True
    if provider == "gemini":
        level_map = {
            "low": "LOW",
            "medium": "MEDIUM",
            "high": "HIGH",
            "xhigh": "HIGH",
            "max": "HIGH",
        }
        gen_cfg = body.setdefault("generationConfig", {})
        if isinstance(gen_cfg, dict):
            gen_cfg["thinkingConfig"] = {"thinkingLevel": level_map[norm]}
            return True
        return False
    if provider == "anthropic":
        body["output_config"] = {"effort": "max" if norm == "xhigh" else norm}
        return True
    return False


def _strip_rest_effort(provider: str, body: dict[str, Any]) -> bool:
    if provider == "openai":
        return body.pop("reasoning_effort", None) is not None
    if provider == "gemini":
        gen_cfg = body.get("generationConfig")
        if isinstance(gen_cfg, dict) and "thinkingConfig" in gen_cfg:
            gen_cfg.pop("thinkingConfig", None)
            if not gen_cfg:
                body.pop("generationConfig", None)
            return True
        return False
    if provider == "anthropic":
        return body.pop("output_config", None) is not None
    return False


def _is_effort_rejected_400(status: int, raw_detail: str) -> bool:
    if status not in (400, 422):
        return False
    low = (raw_detail or "").lower()
    return any(
        tok in low
        for tok in (
            "reasoning_effort",
            "thinkingconfig",
            "thinking_config",
            "thinkinglevel",
            "thinking_level",
            "thinking",
            "output_config",
            "effort",
        )
    )


def _format_rest_target(provider: str, base_url: str) -> str:
    host = (urlsplit(base_url).hostname or "").strip().lower()
    return f"{provider} @ {host}" if host else provider


def _draft_via_rest(
    cfg_env: Mapping[str, str],
    system_prompt: str,
    user_prompt: str,
    *,
    timeout: int = 300,
) -> str:
    api_key = (cfg_env.get("LLM_API_KEY") or "").strip()
    if not api_key:
        raise RuntimeError("LLM_API_KEY is required for REST drafting")

    base_raw = (cfg_env.get("LLM_BASE_URL") or "").strip()
    model_raw = (cfg_env.get("LLM_MODEL") or "").strip()
    provider = _infer_provider(cfg_env.get("LLM_PROVIDER") or "", base_raw, model_raw)
    base_url = base_raw.rstrip("/") or _DEFAULT_BASE_URLS[provider]
    target_label = _format_rest_target(provider, base_url)
    model = model_raw or _DEFAULT_MODELS[provider]
    temperature = _resolve_rest_temperature(cfg_env, model)
    effort_raw = (cfg_env.get("LLM_REASONING_EFFORT") or "").strip()

    if provider == "openai":
        endpoint = _join_endpoint(base_url, "/chat/completions")
        headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": user_prompt})
        body: dict[str, Any] = {"model": model, "messages": messages}
        if temperature is not None:
            body["temperature"] = temperature
    elif provider == "gemini":
        clean_model = model[len("models/") :] if model.startswith("models/") else model
        suffix = f"/models/{clean_model}:generateContent"
        endpoint = _join_endpoint(base_url, suffix)
        headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}
        combined = f"{system_prompt}\n\n---\n\n{user_prompt}" if system_prompt else user_prompt
        body = {"contents": [{"role": "user", "parts": [{"text": combined}]}]}
        if temperature is not None:
            body["generationConfig"] = {"temperature": temperature}
    else:
        endpoint = _join_endpoint(base_url, "/messages")
        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        try:
            max_tokens = max(1, int(cfg_env.get("LLM_MAX_TOKENS") or 8192))
        except ValueError:
            max_tokens = 8192
        body = {
            "model": model,
            "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        if temperature is not None:
            body["temperature"] = temperature
        if system_prompt:
            body["system"] = system_prompt

    effort_applied = _apply_rest_effort(provider, body, effort_raw) if effort_raw else False
    secrets = [api_key, *_collect_env_secrets(cfg_env)]
    session = get_thread_session()

    def _post(req_body: dict[str, Any]) -> Any:
        try:
            return session.post(endpoint, headers=headers, json=req_body, timeout=timeout)
        except requests.exceptions.ConnectionError:
            retry_headers = {**headers, "Connection": "close"}
            try:
                return session.post(endpoint, headers=retry_headers, json=req_body, timeout=timeout)
            except requests.RequestException as exc2:
                raise RuntimeError(
                    f"LLM REST request error ({target_label}): {redact_with_secrets(exc2, *secrets)}. "
                    "Verify LLM_API_KEY and LLM_BASE_URL with `brief doctor` or re-run `brief config`."
                ) from exc2
        except requests.RequestException as exc:
            raise RuntimeError(
                f"LLM REST request error ({target_label}): {redact_with_secrets(exc, *secrets)}. "
                "Verify LLM_API_KEY and LLM_BASE_URL with `brief doctor` or re-run `brief config`."
            ) from exc

    resp = _post(body)
    status = int(getattr(resp, "status_code", 0) or 0)
    raw_detail = str(getattr(resp, "text", "") or "") if status >= 400 else ""
    if effort_applied and _is_effort_rejected_400(status, raw_detail):
        retry_body = copy.deepcopy(body)
        if _strip_rest_effort(provider, retry_body):
            resp = _post(retry_body)
            status = int(getattr(resp, "status_code", 0) or 0)
            raw_detail = str(getattr(resp, "text", "") or "") if status >= 400 else ""

    if status >= 400:
        detail = redact_with_secrets(raw_detail[:4000], *secrets)[:400]
        raise RuntimeError(f"LLM REST HTTP {status} ({target_label}): {detail}")

    try:
        data = resp.json()
    except ValueError as exc:
        raise RuntimeError(f"LLM REST invalid JSON ({target_label}): {redact_with_secrets(exc, *secrets)}") from exc

    text = _extract_rest_text(provider, data)
    if not text:
        raise RuntimeError(f"LLM REST response contained no text content ({target_label})")
    return text


def _is_auto_agent_disabled(env_map: Mapping[str, str]) -> bool:
    return (env_map.get("BUILDER_BRIEF_NO_AUTO_AGENT") or "").strip().lower() in ("1", "true", "yes", "on")


def detect_local_agent_cmd(
    env: Mapping[str, str] | None = None,
    *,
    verify_auth: bool = True,
) -> tuple[str, str] | None:
    """Detect a healthy local agent CLI on PATH (agy / claude / codex / gemini / kimi).

    Returns ``(cli_id, command_string)`` or ``None``. Disabled when
    ``BUILDER_BRIEF_NO_AUTO_AGENT`` is set to a truthy value or when ``PATH`` is empty.
    """
    env_map = os.environ if env is None else env
    if _is_auto_agent_disabled(env_map):
        return None
    if not (env_map.get("PATH") or "").strip():
        return None
    for eng in discover_local_engines(env_map, check_auth=verify_auth):
        if eng.kind == "cli" and eng.status == "ready" and eng.id in _CLI_SPEC_IDS:
            return (eng.id, eng.command)
    return None


def resolve_effective_drafter(
    user_dir: Path | None = None,
    *,
    env: Mapping[str, str] | None = None,
    verify_auth: bool = True,
) -> tuple[str, str] | None:
    """Resolve the active drafter: ``('agent_cmd'|'llm_api_key'|'auto_agent_cmd'|'auto_env_key', detail)``."""
    base_env: dict[str, str] = {}
    if user_dir is not None:
        from builder_brief.config import load_env_file

        for k, v in load_env_file(Path(user_dir) / ".env").items():
            if v.strip():
                base_env[k] = v
    source_env = os.environ if env is None else env
    for k, v in source_env.items():
        if str(v or "").strip():
            base_env[str(k)] = str(v)

    agent_cmd = (base_env.get("AGENT_CMD") or "").strip()
    if agent_cmd:
        return ("agent_cmd", agent_cmd)
    if (base_env.get("LLM_API_KEY") or "").strip():
        provider = (base_env.get("LLM_PROVIDER") or "auto").strip() or "auto"
        return ("llm_api_key", provider)
    if _is_auto_agent_disabled(base_env):
        return None

    engines = discover_local_engines(base_env, check_auth=verify_auth)
    for eng in engines:
        if eng.kind == "cli" and eng.status == "ready":
            return ("auto_agent_cmd", eng.command)
    for eng in engines:
        if eng.kind == "env_key" and eng.status == "ready":
            return ("auto_env_key", eng.id)
    return None


def draft_from_payload(
    kind: str,
    payload: dict[str, Any],
    *,
    env: dict[str, str] | None = None,
    timeout: int = 300,
    repair_feedback: str | None = None,
) -> str:
    """Draft a Markdown brief via AGENT_CMD, pure-requests REST, or auto-detected local engine."""
    cfg_env: Mapping[str, str] = env if env is not None else os.environ
    system_prompt, user_prompt = _build_prompts(kind, payload, repair_feedback=repair_feedback)

    agent_cmd = (cfg_env.get("AGENT_CMD") or "").strip()
    if agent_cmd:
        full_prompt = f"{system_prompt}\n\n---\n\n{user_prompt}" if system_prompt else user_prompt
        return _draft_via_agent_cmd(agent_cmd, full_prompt, env=env, timeout=timeout)

    if (cfg_env.get("LLM_API_KEY") or "").strip():
        return _draft_via_rest(cfg_env, system_prompt, user_prompt, timeout=timeout)

    if not _is_auto_agent_disabled(cfg_env):
        engines = discover_local_engines(cfg_env, check_auth=True)
        for eng in engines:
            if eng.kind == "cli" and eng.status == "ready":
                full_prompt = f"{system_prompt}\n\n---\n\n{user_prompt}" if system_prompt else user_prompt
                return _draft_via_agent_cmd(eng.command, full_prompt, env=env, timeout=timeout)
        for eng in engines:
            if eng.kind == "env_key" and eng.status == "ready":
                key_val = (cfg_env.get(eng.env_var) or "").strip()
                if not key_val:
                    continue
                preset = _PROVIDER_PRESET_BY_ID.get(eng.id)
                rest_env = dict(cfg_env)
                rest_env["LLM_API_KEY"] = key_val
                rest_env["LLM_PROVIDER"] = eng.rest_provider or "openai"
                rest_env["LLM_BASE_URL"] = eng.base_url
                if not (rest_env.get("LLM_MODEL") or "").strip() and preset and preset.fallback_models:
                    rest_env["LLM_MODEL"] = preset.fallback_models[0]
                return _draft_via_rest(rest_env, system_prompt, user_prompt, timeout=timeout)

    raise RuntimeError(
        "No headless drafter configured: run `brief config` to pick a local AI CLI or API key.\n"
        "  • Or set AGENT_CMD / LLM_API_KEY in ~/.awesome-builder-brief/.env\n"
        "  • Or fetch today's live zero-key central feed JSON now: brief morning --prepare"
    )


def _resolve_digest_subpath(kind: str, target_id: str, tz_name: str) -> tuple[str, str]:
    now_dt = tz_now(tz_name)
    date_str = now_dt.strftime("%Y-%m-%d")
    if kind == "x":
        return "x", f"{date_str}.md"
    if kind == "podcast-week":
        iso_year, iso_week, _ = now_dt.isocalendar()
        return "podcast-weekly", f"{iso_year}-W{iso_week:02d}.md"
    if kind == "blog":
        iso_year, iso_week, _ = now_dt.isocalendar()
        return "blog-weekly", f"{iso_year}-W{iso_week:02d}.md"
    if kind == "blog-deep":
        safe_id = re.sub(r"[^A-Za-z0-9_-]", "", (target_id or "").strip())[:40]
        fname = f"{date_str}-{safe_id}.md" if safe_id else f"{date_str}.md"
        return "blog-deep-dive", fname
    if kind == "gh-hn":
        return "gh-hn", f"{date_str}.md"
    if kind == "morning":
        return "morning", f"{date_str}.md"
    safe_id = re.sub(r"[^A-Za-z0-9_-]", "", (target_id or "").strip())
    fname = f"{date_str}-{safe_id}.md" if safe_id else f"{date_str}.md"
    return "podcast-deep-nav", fname


def _resolve_local_archive_root(
    delivery_cfg: dict[str, Any],
    *,
    user_dir: Path | None = None,
) -> Path | None:
    mode = str(delivery_cfg.get("mode") or "in_chat").strip().lower()
    local_dir_raw = delivery_cfg.get("local_dir")
    local_dir_str = str(local_dir_raw).strip() if isinstance(local_dir_raw, str) else ""
    has_custom_dir = bool(local_dir_str and local_dir_str != DEFAULT_LOCAL_DIR)

    if mode != "local_file" and not has_custom_dir:
        return None

    if not local_dir_str or (local_dir_str == DEFAULT_LOCAL_DIR and user_dir is not None):
        base = Path(user_dir) if user_dir is not None else DEFAULT_USER_DIR
        return base / "digests"
    return Path(local_dir_str).expanduser()


def dispatch_delivery_hook(
    markdown_text: str,
    *,
    cfg: dict[str, Any],
    kind: str,
    target_id: str = "",
    user_dir: Path | None = None,
    timeout: int = 120,
) -> dict[str, Any]:
    """Optionally archive Markdown locally and/or pipe it to user-configured delivery.command."""
    eff_cfg = cfg if isinstance(cfg, dict) else {}
    delivery_cfg = eff_cfg.get("delivery") if isinstance(eff_cfg.get("delivery"), dict) else {}
    tz_name = str(eff_cfg.get("timezone") or "UTC")

    saved_path: Path | None = None
    archives_pruned = 0
    retention_days = resolve_retention_days(eff_cfg)
    archive_root = _resolve_local_archive_root(delivery_cfg, user_dir=user_dir)
    if archive_root is not None:
        subdir, filename = _resolve_digest_subpath(kind, target_id, tz_name)
        saved_path = atomic_write_text(archive_root / subdir / filename, markdown_text)
        archives_pruned = prune_local_digests(
            archive_root,
            retention_days=retention_days,
            tz_name=tz_name,
        )

    raw_cmd = delivery_cfg.get("command")
    cmd_tokens: list[str] = []
    if isinstance(raw_cmd, str) and raw_cmd.strip():
        cmd_tokens = _split_command(raw_cmd)
    elif isinstance(raw_cmd, (list, tuple)):
        cmd_tokens = [str(item) for item in raw_cmd if str(item).strip()]

    hook_ran = False
    hook_returncode: int | None = None
    if cmd_tokens:
        child_env = dict(os.environ)
        child_env["BRIEF_KIND"] = kind
        child_env["BRIEF_TARGET_ID"] = target_id
        if saved_path is not None:
            child_env["BRIEF_FILE"] = str(saved_path)
        secrets = _collect_env_secrets(child_env)
        try:
            proc = subprocess.run(
                cmd_tokens,
                input=markdown_text,
                text=True,
                encoding="utf-8",
                errors="replace",
                capture_output=True,
                timeout=timeout,
                shell=False,
                env=child_env,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"delivery.command timed out after {timeout}s: {redact_with_secrets(exc, *secrets)}") from exc
        except OSError as exc:
            raise RuntimeError(f"delivery.command failed: {redact_with_secrets(exc, *secrets)}") from exc
        hook_ran = True
        hook_returncode = int(proc.returncode)

    return {
        "saved_path": str(saved_path) if saved_path is not None else None,
        "archives_pruned": archives_pruned,
        "hook_ran": hook_ran,
        "hook_returncode": hook_returncode,
    }


def _emit_error(msg: str, env_map: Mapping[str, str] | None = None) -> None:
    secrets = _collect_env_secrets(env_map)
    print(f"[ERROR] {redact_with_secrets(msg, *secrets)}", file=sys.stderr)


def _is_minimal_empty_mock_payload(payload: dict[str, Any]) -> bool:
    if not isinstance(payload, dict):
        return False
    if extract_allowed_url_keys(payload):
        return False
    if payload.get("items") or payload.get("episodes") or payload.get("deep_dive_index"):
        return False
    if payload.get("stats") or payload.get("source_errors"):
        return False
    return len(str(payload.get("context_text") or "").strip()) < 40


def run_auto(
    target: str,
    *,
    user_dir: Path | None = None,
    live: bool = False,
    url: str | None = None,
    include_weekly: bool = False,
    repo_root: Path | None = None,
    env: dict[str, str] | None = None,
    outcome: dict[str, Any] | None = None,
) -> int:
    """Headless end-to-end runner for morning, x, podcast-week, yt, blog, blog-deep, or gh-hn."""
    target_norm = (target or "").strip().lower()
    if target_norm not in _SUPPORTED_KINDS:
        raise ValueError(f"Unsupported auto target: {target!r} (expected one of: {', '.join(sorted(_SUPPORTED_KINDS))})")

    u_dir = Path(user_dir) if user_dir is not None else DEFAULT_USER_DIR
    if env is None:
        apply_user_env(u_dir)

    cfg = load_config(u_dir)
    tz_name = str(cfg.get("timezone") or "UTC")
    eff_env: Mapping[str, str] = env if env is not None else os.environ

    if target_norm in ("yt", "blog-deep") and (not url or not str(url).strip()):
        if outcome is not None:
            outcome["stage"] = "prepare"
        _emit_error(f"--url is required when running auto {target_norm}", eff_env)
        return 2

    target_id = ""
    try:
        if target_norm == "x":
            payload = prepare_x_payload(cfg, user_dir=u_dir, live=live, repo_root=repo_root)
        elif target_norm == "podcast-week":
            payload = prepare_podcast_week_payload(cfg, user_dir=u_dir, live=live, repo_root=repo_root)
        elif target_norm == "blog":
            payload = prepare_blogs_payload(cfg, user_dir=u_dir, live=live, repo_root=repo_root)
        elif target_norm == "gh-hn":
            payload = prepare_gh_hn_payload(cfg, user_dir=u_dir, live=live, repo_root=repo_root)
        elif target_norm == "morning":
            payload = prepare_morning_payload(
                cfg,
                include_weekly=include_weekly,
                live=live,
                user_dir=u_dir,
                repo_root=repo_root,
            )
        elif target_norm == "blog-deep":
            payload = prepare_blog_deep_payload(
                str(url).strip(),
                user_dir=u_dir,
                repo_root=repo_root,
                cfg=cfg,
            )
            target_id = re.sub(r"[^A-Za-z0-9_-]+", "-", str(payload.get("title") or "").lower()).strip("-")[:32]
            if not target_id:
                target_id = hashlib.sha256(str(url).strip().encode("utf-8")).hexdigest()[:10]
        else:
            payload = prepare_yt_payload(
                str(url).strip(),
                prefer_free=True,
                user_dir=u_dir,
                repo_root=repo_root,
                cfg=cfg,
                env=eff_env,
            )
            target_id = str(payload.get("video_id") or "")
        if outcome is not None:
            outcome["payload"] = payload
    except Exception as exc:
        if outcome is not None:
            outcome["stage"] = "prepare"
        _emit_error(str(exc).strip() or repr(exc), eff_env)
        return 1

    try:
        draft_md = sanitize_draft_markdown(target_norm, draft_from_payload(target_norm, payload, env=env))
        check_urls = (target_norm != "yt") and (not _is_minimal_empty_mock_payload(payload))
        ok, errors = verify_digest_markdown(target_norm, draft_md, payload, check_urls=check_urls)

        if not ok:
            diagnostics = "\n".join(errors)
            draft_md = sanitize_draft_markdown(
                target_norm,
                draft_from_payload(target_norm, payload, env=env, repair_feedback=diagnostics),
            )
            ok, errors = verify_digest_markdown(target_norm, draft_md, payload, check_urls=check_urls)

        if not ok:
            if outcome is not None:
                outcome["stage"] = "draft"
            prefix = "Deep-Nav verification failed after retry:\n" if target_norm == "yt" else "Digest verification failed after retry:\n"
            _emit_error(prefix + "\n".join(errors), eff_env)
            return 1
    except Exception as exc:
        if outcome is not None:
            outcome["stage"] = "draft"
        _emit_error(str(exc).strip() or repr(exc), eff_env)
        return 1

    try:
        receipt = dispatch_delivery_hook(draft_md, cfg=cfg, kind=target_norm, target_id=target_id, user_dir=u_dir)
    except Exception as exc:
        if outcome is not None:
            outcome["stage"] = "delivery"
        _emit_error(str(exc).strip() or repr(exc), eff_env)
        return 1

    hook_rc = receipt.get("hook_returncode")
    if hook_rc not in (None, 0):
        if outcome is not None:
            outcome["stage"] = "delivery"
        _emit_error(f"delivery.command exited with code {hook_rc}", eff_env)
        return int(hook_rc) or 1

    if target_norm == "x":
        try:
            record_x_digest(
                draft_md,
                u_dir / "state",
                tz_name=tz_name,
                retention_days=resolve_retention_days(cfg),
            )
        except Exception as exc:
            if outcome is not None:
                outcome["stage"] = "record"
            _emit_error(str(exc).strip() or repr(exc), eff_env)
            return 1
    elif target_norm == "blog":
        try:
            record_blog_digest(
                draft_md,
                u_dir / "state",
                tz_name=tz_name,
                retention_days=resolve_retention_days(cfg),
            )
        except Exception as exc:
            if outcome is not None:
                outcome["stage"] = "record"
            _emit_error(str(exc).strip() or repr(exc), eff_env)
            return 1
    elif target_norm == "gh-hn":
        try:
            record_gh_hn_digest(
                draft_md,
                u_dir / "state",
                tz_name=tz_name,
                retention_days=resolve_retention_days(cfg),
            )
        except Exception as exc:
            if outcome is not None:
                outcome["stage"] = "record"
            _emit_error(str(exc).strip() or repr(exc), eff_env)
            return 1
    elif target_norm == "morning":
        try:
            has_weekly_data = bool(payload.get("included_weekly")) and (
                (payload.get("podcast") is not None)
                or (payload.get("blog") is not None)
                or bool(payload.get("episodes"))
                or bool(payload.get("deep_dive_index"))
            )
            record_morning_digest(
                draft_md,
                u_dir / "state",
                tz_name=tz_name,
                retention_days=resolve_retention_days(cfg),
                included_weekly=has_weekly_data,
            )
        except Exception as exc:
            if outcome is not None:
                outcome["stage"] = "record"
            _emit_error(str(exc).strip() or repr(exc), eff_env)
            return 1

    if outcome is not None:
        outcome["stage"] = "ok"
    print(draft_md)
    return 0
