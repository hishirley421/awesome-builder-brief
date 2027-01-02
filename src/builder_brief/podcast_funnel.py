"""Stage-2 podcast funnel scoring, Step-1 transcript budgeting, and re-exports for store/RSS modules."""

from __future__ import annotations

import copy
import inspect
import math
import re
import statistics
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from builder_brief.io_utils import (
    DEFAULT_LOCAL_RETENTION_DAYS,
    get_thread_session as get_thread_session,
    parallel_map,
    prune_transcript_cache,
    redact_secret_values,
)
from builder_brief.podcast_rss import (
    WATCH_FALLBACK_THROTTLE_STREAK_LIMIT as WATCH_FALLBACK_THROTTLE_STREAK_LIMIT,
    YOUTUBE_API_BATCH_SIZE as YOUTUBE_API_BATCH_SIZE,
    YOUTUBE_ATOM_RSS_URL as YOUTUBE_ATOM_RSS_URL,
    YOUTUBE_VIDEOS_API_URL as YOUTUBE_VIDEOS_API_URL,
    _ATOM_NS as _ATOM_NS,
    _CHANNEL_ID_PATTERNS as _CHANNEL_ID_PATTERNS,
    _CHANNEL_URL_HANDLE_RE as _CHANNEL_URL_HANDLE_RE,
    _HANDLE_CLEAN_RE as _HANDLE_CLEAN_RE,
    _ISO8601_DURATION_RE as _ISO8601_DURATION_RE,
    _merge_api_item as _merge_api_item,
    _merge_rss_entry as _merge_rss_entry,
    _merge_watch_item as _merge_watch_item,
    _parse_rss_entries as _parse_rss_entries,
    enrich_videos_metadata as enrich_videos_metadata,
    parse_iso8601_duration as parse_iso8601_duration,
    poll_channels_rss as poll_channels_rss,
    resolve_channel_handle as resolve_channel_handle,
)
from builder_brief.podcast_store import (
    MIN_VELOCITY_DELTA_HOURS as MIN_VELOCITY_DELTA_HOURS,
    SAMPLE_RETENTION_DAYS as SAMPLE_RETENTION_DAYS,
    _ensure_sqlite_schema as _ensure_sqlite_schema,
    _extract_channels_map as _extract_channels_map,
    _extract_videos_map as _extract_videos_map,
    _format_iso_utc as _format_iso_utc,
    _load_sqlite_channels as _load_sqlite_channels,
    _load_sqlite_videos as _load_sqlite_videos,
    _normalize_handle_key as _normalize_handle_key,
    _normalize_now as _normalize_now,
    _normalize_samples as _normalize_samples,
    _normalize_video_record as _normalize_video_record,
    _parse_iso_datetime as _parse_iso_datetime,
    _safe_float as _safe_float,
    _safe_int as _safe_int,
    _safe_int_opt as _safe_int_opt,
    _save_sqlite_channels as _save_sqlite_channels,
    _save_sqlite_videos as _save_sqlite_videos,
    _strip_at as _strip_at,
    compute_true_velocity as compute_true_velocity,
    load_podcast_state as load_podcast_state,
    save_podcast_state as save_podcast_state,
)
from builder_brief.youtube_transcript import (
    TranscriptError,
    build_chapter_buckets,
    extract_video_id,
    fetch_transcript,
    fetch_watch_metadata as fetch_watch_metadata,
)

PODCAST_PER_CHANNEL_CAP = 5
PODCAST_DESC_MAX_CHARS = 4_000
STEP1_TOTAL_CHAR_BUDGET = 120_000
STEP1_TRANSCRIPT_MAX_WORKERS = 3

_DESC_EXPLICIT_NOISE_RE = re.compile(
    r"""^\s*[*_#\-•—–=]*\s*(?:
        in\s+this\s+episode,?\s+we\s+cover\b|
        brought\s+to\s+you\s+by\b|
        this\s+episode\s+is\s+(?:brought|sponsored)\b|
        sponsored\s+by\b|
        for\s+full\s+show\s+notes\b|
        to\s+sponsor\b|
        sponsorship\s+and\s+business\b|
        production\s+and\s+marketing\b|
        produced\s+by\b|
        for\s+inquiries\b|
        business\s+inquiries\b|
        mcp\s+of\s+all\b|
        episode\s+transcript\b|
        the\s+pragmatic\s+engineer\s+(?:deepdives|newsletter)\b
    )""",
    re.IGNORECASE | re.VERBOSE,
)
_DESC_HEADING_NOISE_RE = re.compile(
    r"""^\s*[*_#\-•—–=]*\s*(?:
        sponsors?|chapters?|timestamps?|outline|
        episode\s+links?|podcast\s+links?|social\s+links?|links?(?:\s+(?:mentioned|and\s+resources|from\s+the\s+episode))?|
        contact\s+\w+|follow\s+(?:us|me|the)|connect\s+with|where\s+to\s+find|find\s+.+\s+online|
        sources?|referenced|resources|show\s+notes|
        recommended\s+books?|books?\s+mentioned|
        transcript|highlights|listen\s+(?:on|to)|watch\s+(?:on|more)|
        subscribe|newsletter|
        more\s+(?:on|from)\s+|further\s+reading|related\s+episodes?|credits|disclosure|disclaimer
    )\b""",
    re.IGNORECASE | re.VERBOSE,
)
_DESC_EDITORIAL_HEADER_RE = re.compile(
    r"^\s*[*_#\-•]*\s*(?:in\s+this\s+episode|we\s+discuss|three\s+stories|since\s+we\s+recorded|"
    r"about\s+the\s+guest|overview|summary|topics\s+covered)\b",
    re.IGNORECASE,
)
_DESC_DIVIDER_RE = re.compile(r"^[\s\-—–_=*•~]+$")
_DESC_TIMESTAMP_LINE_RE = re.compile(
    r"^\s*(?:[\(\[]?\d{1,2}:\d{2}(?::\d{2})?[\)\]]?\s*[-–—|:]?\s*.+|"
    r".+\s+[-–—|]\s*[\(\[]?\d{1,2}:\d{2}(?::\d{2})?[\)\]]?)\s*$"
)
_DESC_INLINE_NOISE_RE = re.compile(
    r"(?:thank\s+you\s+for\s+listening|check\s+out\s+our\s+sponsors|see\s+below\s+for\s+timestamps|"
    r"utm_medium=sponsor|sponsored_podcast|use\s+code\s+\w+|promo\s+code|"
    r"for\s+inquiries\s+about\s+sponsoring|may\s+be\s+an\s+investor|not\s+financial\s+advice|"
    r"to\s+sponsor\s+a\s+future\s+episode|sponsorship\s+and\s+business\s+inquiries|"
    r"^\s*(?:•|\-|\*)?\s*(?:X|Twitter|LinkedIn|Instagram|YouTube|TikTok|Spotify|"
    r"Apple\s+Podcasts|Website|Substack|Newsletter)\s*:\s*https?://)",
    re.IGNORECASE,
)


def _looks_like_section_heading(norm_line: str) -> bool:
    """Return True when a normalized line has heading shape rather than prose sentence shape."""
    s = (norm_line or "").strip()
    if not s:
        return False
    if s.startswith("#"):
        return True
    if (s.startswith("*") and s.endswith("*")) or (s.startswith("_") and s.endswith("_")):
        return True
    if s.endswith(":"):
        return len(s) <= 75
    if re.search(r":\s*https?://", s, re.IGNORECASE):
        return True
    if len(s) <= 65 and not s.endswith((".", "!", "?")):
        return True
    return False


def _truncate_at_boundary(text: str, max_chars: int) -> str:
    clean = (text or "").strip()
    if max_chars <= 0 or len(clean) <= max_chars:
        return clean
    if max_chars <= 3:
        return clean[:max_chars]
    limit = max_chars - 3
    prefix = clean[:limit]
    para_cut = prefix.rfind("\n\n")
    if para_cut >= int(limit * 0.45):
        return prefix[:para_cut].rstrip() + "..."
    line_cut = prefix.rfind("\n")
    if line_cut >= int(limit * 0.6):
        return prefix[:line_cut].rstrip() + "..."
    space_cut = prefix.rfind(" ")
    if space_cut >= int(limit * 0.7):
        return prefix[:space_cut].rstrip() + "..."
    return prefix.rstrip() + "..."


def clean_podcast_description(description: str, *, max_chars: int = PODCAST_DESC_MAX_CHARS) -> str:
    """Strip sponsor reads, social/contact boilerplate, and duplicate chapter lists while keeping editorial prose."""
    raw = str(description or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not raw:
        return ""

    paras = [p.strip() for p in re.split(r"\n\s*\n", raw) if p.strip()]
    kept: list[str] = []
    in_noise_section = False

    for para in paras:
        raw_lines = [ln.strip() for ln in para.splitlines() if ln.strip()]
        while raw_lines and _DESC_DIVIDER_RE.match(raw_lines[0]):
            raw_lines.pop(0)
        if not raw_lines:
            continue

        norm_first = unicodedata.normalize("NFKC", raw_lines[0]).strip()
        ts_lines = sum(
            1 for ln in raw_lines if _DESC_TIMESTAMP_LINE_RE.match(unicodedata.normalize("NFKC", ln))
        )
        if ts_lines >= 2 and ts_lines >= len(raw_lines) * 0.5:
            in_noise_section = True
            continue

        if _DESC_EXPLICIT_NOISE_RE.match(norm_first):
            in_noise_section = True
            continue

        if _DESC_EDITORIAL_HEADER_RE.match(norm_first):
            in_noise_section = False
        elif _looks_like_section_heading(norm_first) and _DESC_HEADING_NOISE_RE.match(norm_first):
            in_noise_section = True
            continue

        if in_noise_section:
            continue

        clean_lines = [
            ln
            for ln in raw_lines
            if not _DESC_INLINE_NOISE_RE.search(unicodedata.normalize("NFKC", ln))
        ]
        if clean_lines:
            kept.append("\n".join(clean_lines))

    cleaned = "\n\n".join(kept).strip()
    if not cleaned:
        return _truncate_at_boundary(raw, max_chars)
    return _truncate_at_boundary(cleaned, max_chars)

QUALITY_FLOOR = 0.75
MATURE_AGE_DAYS = 21.0
MIN_MATURE_VIDEOS = 3
MIN_EXTRAPOLATE_AGE_DAYS = 0.5
MIN_GLOBAL_DURATION_SECONDS = 180
PODCAST_DURATION_FLOOR_SECONDS = 900
VENDOR_DURATION_FLOOR_SECONDS = 600

RARE_CHANNEL_HANDLES = frozenset({"andrejkarpathy", "welchlabs", "dwarkeshpatel", "semianalysis"})

_URL_STRIP_RE = re.compile(r"https?://\S+", re.IGNORECASE)

_STRONG_AI_RE = re.compile(
    r"\b(?:ai|a\.i\.|llm|llms|large language model(?:s)?|foundation model(?:s)?|frontier model(?:s)?|"
    r"generative ai|genai|gpt-?\d*(?:\.\d+)?|claude(?:\s+code)?|gemini|llama|mistral|deepseek|qwen|"
    r"openai|anthropic|deepmind|neural net(?:work)?s?|transformer(?:s)?|diffusion|multimodal|"
    r"machine learning|deep learning|reinforcement learning|rlhf|post-training|pre-training|"
    r"fine-?tun(?:e|ing)|rag|retrieval[- ]augmented|embedding(?:s)?|vector database(?:s)?|"
    r"ai agent(?:s)?|coding agent(?:s)?|agentic|mcp|model context protocol|inference|vllm|"
    r"cuda|tpu|gpu(?:s)?|(?:llm|model|agent|ai)\s+eval(?:s|uation(?:s)?)?|eval\s+(?:harness(?:es)?|benchmark(?:s)?|suite(?:s)?)|"
    r"synthetic data|mechanistic interpretability|(?:ai|model|llm|rlhf|safety)\s+alignment|"
    r"alignment\s+(?:research|science|faking|tax)|reasoning model(?:s)?|cursor|devin|copilot|vibe coding|"
    r"neural|tokenization|(?:context|input|output|reasoning|thinking|llm|model)\s+token(?:s)?|"
    r"token\s+(?:window|limit|budget|throughput|generation|prediction|efficiency|pricing)|"
    r"kv[- ]cache|speculative decoding|quantization|fp8|fp4)\b",
    re.IGNORECASE,
)

_BUILDER_ARCH_RE = re.compile(
    r"\b(?:engineering architecture|system(?:s)? design|distributed system(?:s)?|database internals|"
    r"compiler(?:s)?|kernel(?:s)?|gpu cluster(?:s)?|training data|compute cluster(?:s)?|"
    r"developer tool(?:s)?|devtools|open[- ]source|infrastructure|observability|latency|"
    r"throughput|scaling law(?:s)?|tech stack|staff engineer|principal engineer|"
    r"product engineering|ai product|production agent(?:s)?|software engineering|"
    r"robotics|humanoid|autonomous|semiconductor(?:s)?|chip(?:s)?|datacenter(?:s)?|"
    r"data center(?:s)?|silicon|foundry)\b",
    re.IGNORECASE,
)

_LIGHT_AI_RE = re.compile(
    r"(?:"
    + _STRONG_AI_RE.pattern
    + r"|"
    + _BUILDER_ARCH_RE.pattern
    + r"|\b(?:agent(?:s)?|software|developer(?:s)?|coding|programming|cloud|api(?:s)?|startup(?:s)?\s+(?:engineering|stack|infra))\b)",
    re.IGNORECASE,
)

_A16Z_EXCLUDE_RE = re.compile(
    r"\b(?:crypto|cryptocurrency|web3|blockchain|bitcoin|btc|ethereum|eth|solana|defi|"
    r"nft(?:s)?|tokenomics|stablecoin(?:s)?|dao|memecoin(?:s)?|macroeconomics|"
    r"interest rate(?:s)?|fed rate|housing market|consumer packaged goods)\b",
    re.IGNORECASE,
)

_LEX_EXCLUDE_RE = re.compile(
    r"\b(?:ufc|mma|jiu-jitsu|bjj|boxing|wrestling|cage fight(?:er|ing)?|octagon|"
    r"prime minister|presidential election|geopolitics|israel|gaza|ukraine|russia|"
    r"middle east|roman empire|world war|ancient history|conspiracy|ufo(?:s)?|aliens|"
    r"comedy tour|stand-up)\b",
    re.IGNORECASE,
)

_RYAN_EXCLUDE_RE = re.compile(
    r"\b(?:total comp(?:ensation)?|compensation|salary negotiation|negotiate\b.{0,20}\bsalary|"
    r"job offer|promotion(?:s)?|promo packet|staff promo|career ladder|career advice|"
    r"career alignment|performance evaluation|performance review|pip|leetcode|"
    r"system design interview|behavioral interview|coding interview|interview prep|"
    r"resume review|mock interview|job hunt|layoff(?:s)?)\b",
    re.IGNORECASE,
)

_VENDOR_INCLUDE_RE = re.compile(
    r"\b(?:interrupt|interview|how\b.{1,45}\bbuilt|architecture|in production|case study|fireside)\b",
    re.IGNORECASE,
)

_VENDOR_CONF_INTERVIEW_RE = re.compile(
    r"\b(?:interrupt|interview|how\b.{1,45}\bbuilt|in production|case study|fireside)\b",
    re.IGNORECASE,
)

_VENDOR_HARD_PROMO_RE = re.compile(
    r"\b(?:introducing langchain|changelog|release notes|new feature(?:s)?|product demo)\b",
    re.IGNORECASE,
)

_VENDOR_TITLE_PROMO_RE = re.compile(
    r"\b(?:quickstart|tutorial|getting started|crash course|how to use langchain)\b",
    re.IGNORECASE,
)

_VENDOR_VERSION_RE = re.compile(r"\bv[01]\.\d*", re.IGNORECASE)

_VENDOR_FOOTER_PROMO_RE = re.compile(
    r"(?:" + _VENDOR_TITLE_PROMO_RE.pattern + r"|" + _VENDOR_VERSION_RE.pattern + r")",
    re.IGNORECASE,
)


def _strip_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def maturity(age_days: float) -> float:
    """Monotonic view-accumulation maturity curve (~0.24 at 0.1d up to 1.0 at >= 21d)."""
    a = max(0.0, float(age_days))
    if a >= MATURE_AGE_DAYS:
        return 1.0
    return 0.22 + 0.78 * (math.log1p(a) / math.log1p(MATURE_AGE_DAYS))


def compute_channel_baseline(
    channel_videos: list[dict[str, Any]],
    *,
    now: datetime,
    exclude_video_id: str | None = None,
) -> tuple[float | None, int]:
    """Compute mature (>=21d) median baseline views or maturity-extrapolated cold-start baseline."""
    now_utc = _normalize_now(now)
    mature_views: list[float] = []
    extrapolated_views: list[float] = []

    for v in channel_videos:
        if not isinstance(v, dict):
            continue
        vid = str(v.get("video_id") or "").strip()
        if exclude_video_id and vid == exclude_video_id:
            continue

        # Exclude YouTube Shorts from channel podcast/talk baselines
        dur = _safe_int(v.get("duration_seconds"), 0)
        url = str(v.get("url") or "").lower()
        if (0 < dur < MIN_GLOBAL_DURATION_SECONDS) or "/shorts/" in url:
            continue

        views = _safe_int(v.get("views"), 0)
        if views <= 0:
            continue

        pub_dt = _parse_iso_datetime(v.get("published_at"))
        if pub_dt is None:
            continue
        age_days = (now_utc - pub_dt).total_seconds() / 86400.0
        if age_days < 0:
            continue

        if age_days >= MATURE_AGE_DAYS:
            mature_views.append(float(views))
        if age_days >= MIN_EXTRAPOLATE_AGE_DAYS:
            extrapolated_views.append(float(views) / maturity(age_days))

    mature_count = len(mature_views)
    if mature_count >= MIN_MATURE_VIDEOS:
        return float(statistics.median(mature_views)), mature_count
    if extrapolated_views:
        return float(statistics.median(extrapolated_views)), mature_count
    return None, mature_count


def _compile_guest_patterns(
    guest_watchlist: list[str],
) -> list[tuple[str, re.Pattern[str], re.Pattern[str]]]:
    compiled: list[tuple[str, re.Pattern[str], re.Pattern[str]]] = []
    seen_folded: set[str] = set()
    for guest in guest_watchlist or []:
        clean_guest = str(guest or "").strip()
        if not clean_guest:
            continue
        folded_guest = _strip_accents(clean_guest)
        folded_key = folded_guest.lower()
        if folded_key in seen_folded:
            continue
        seen_folded.add(folded_key)
        compiled.append(
            (
                clean_guest,
                re.compile(rf"(?<!\w){re.escape(clean_guest)}(?!\w)", re.IGNORECASE),
                re.compile(rf"(?<!\w){re.escape(folded_guest)}(?!\w)", re.IGNORECASE),
            )
        )
    return compiled


def _match_guest_watchlist(
    title: str,
    description: str,
    guest_watchlist: list[str],
    *,
    compiled_patterns: list[tuple[str, re.Pattern[str], re.Pattern[str]]] | None = None,
) -> list[str]:
    patterns = compiled_patterns if compiled_patterns is not None else _compile_guest_patterns(guest_watchlist)
    if not patterns:
        return []
    combined_raw = f"{title}\n{description}"
    combined_folded = _strip_accents(combined_raw)
    return [
        clean_guest
        for clean_guest, pattern_raw, pattern_folded in patterns
        if pattern_raw.search(combined_raw) or pattern_folded.search(combined_folded)
    ]


def _duration_floor_for_category(category: str) -> int:
    cat = (category or "podcast").strip().lower()
    if cat == "talk":
        return MIN_GLOBAL_DURATION_SECONDS
    if cat == "vendor_filtered":
        return VENDOR_DURATION_FLOOR_SECONDS
    return PODCAST_DURATION_FLOOR_SECONDS


def _passes_topic_filter(
    video: dict[str, Any],
    channel_cfg: dict[str, Any],
    *,
    guest_match: bool,
) -> bool:
    category = str(channel_cfg.get("category") or "podcast").strip().lower()
    handle_lower = _normalize_handle_key(str(channel_cfg.get("handle") or video.get("channel_handle") or ""))

    title = str(video.get("title") or "")
    description = str(video.get("description") or "")
    tags_text = " ".join(str(t) for t in (video.get("tags") or []))
    desc_no_urls = _URL_STRIP_RE.sub(" ", description)
    full_text = f"{title}\n{desc_no_urls}\n{tags_text}"

    if category == "talk":
        return True

    if category == "podcast":
        if not channel_cfg.get("light_ai_filter"):
            return True
        return guest_match or bool(_LIGHT_AI_RE.search(full_text))

    if category == "vendor_filtered":
        include_in_title = bool(_VENDOR_INCLUDE_RE.search(title))
        conf_interview_in_title = bool(_VENDOR_CONF_INTERVIEW_RE.search(title))
        include_anywhere = guest_match or include_in_title or bool(_VENDOR_INCLUDE_RE.search(full_text))

        if _VENDOR_HARD_PROMO_RE.search(title) or _VENDOR_TITLE_PROMO_RE.search(title):
            return False
        if _VENDOR_VERSION_RE.search(title) and not (guest_match or conf_interview_in_title):
            return False
        if not include_anywhere:
            return False

        body_or_tags_hard = bool(_VENDOR_HARD_PROMO_RE.search(desc_no_urls) or _VENDOR_HARD_PROMO_RE.search(tags_text))
        if body_or_tags_hard and not (guest_match or conf_interview_in_title):
            return False

        body_or_tags_footer = bool(_VENDOR_FOOTER_PROMO_RE.search(desc_no_urls) or _VENDOR_FOOTER_PROMO_RE.search(tags_text))
        if body_or_tags_footer and not (guest_match or include_in_title):
            return False

        return True

    if category == "mixed":
        strong_in_title = bool(_STRONG_AI_RE.search(title))
        strong_matches = _STRONG_AI_RE.findall(full_text)
        has_strong_ai = bool(strong_matches)
        has_builder_arch = bool(_BUILDER_ARCH_RE.search(full_text))

        exclude_re: re.Pattern[str] | None = None
        if handle_lower == "a16z":
            exclude_re = _A16Z_EXCLUDE_RE
            eligible_topic = guest_match or has_strong_ai
        elif handle_lower == "lexfridman":
            exclude_re = _LEX_EXCLUDE_RE
            eligible_topic = guest_match or has_strong_ai or has_builder_arch
        elif handle_lower == "ryanlpeterman":
            exclude_re = _RYAN_EXCLUDE_RE
            eligible_topic = guest_match or has_strong_ai or has_builder_arch
        else:
            eligible_topic = guest_match or has_strong_ai or has_builder_arch

        if not eligible_topic:
            return False

        if exclude_re is not None:
            excl_in_title = bool(exclude_re.search(title))
            excl_anywhere = excl_in_title or bool(exclude_re.search(desc_no_urls)) or bool(exclude_re.search(tags_text))
            if excl_in_title and not (strong_in_title or guest_match):
                return False
            if excl_anywhere and not (strong_in_title or guest_match or len({m.lower() for m in strong_matches}) >= 2):
                return False

        return True

    return True


def _resolve_channel_cfg(
    video: dict[str, Any],
    by_id: dict[str, dict[str, Any]],
    by_handle: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    cid = str(video.get("channel_id") or "").strip()
    handle_key = _normalize_handle_key(str(video.get("channel_handle") or ""))
    if cid and cid in by_id:
        return by_id[cid]
    if handle_key and handle_key in by_handle:
        return by_handle[handle_key]
    return None


def _compute_rel_adj(
    *,
    views: int,
    age_days: float,
    baseline: float | None,
    true_velocity: float | None,
) -> float:
    if baseline is None or baseline <= 0:
        return 1.0

    m = maturity(age_days)
    views_rel = (float(views) / float(baseline)) / m
    if true_velocity is not None:
        daily_baseline = float(baseline) / 7.0
        vel_rel = float(true_velocity) / daily_baseline if daily_baseline > 0 else views_rel
        raw_rel = 0.65 * views_rel + 0.35 * vel_rel
    else:
        raw_rel = views_rel

    raw_rel = max(0.0, raw_rel)
    if raw_rel <= 5.0:
        return raw_rel
    # Soft-compress runaway outliers while preserving monotonic ordering for true breakouts
    return min(12.0, 5.0 + 2.0 * math.log1p((raw_rel - 5.0) / 2.0))


def run_stage2_funnel(
    pool_videos: list[dict[str, Any]],
    *,
    channels: list[dict[str, Any]],
    guest_watchlist: list[str],
    days: int = 7,
    per_channel_cap: int = PODCAST_PER_CHANNEL_CAP,
    disabled_handles: set[str] | None = None,
    now: datetime | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Run deterministic Stage-2 hard gates, maturity-curved scoring, quality floor, and per-channel cap."""
    now_utc = _normalize_now(now)
    window_start = now_utc - timedelta(days=max(0.0, float(days)))
    window_end = now_utc + timedelta(minutes=15)

    disabled_keys = {_normalize_handle_key(h) for h in (disabled_handles or set()) if _normalize_handle_key(h)}
    compiled_guests = _compile_guest_patterns(guest_watchlist)

    by_id: dict[str, dict[str, Any]] = {}
    by_handle: dict[str, dict[str, Any]] = {}
    for ch in channels:
        if not isinstance(ch, dict):
            continue
        cid = str(ch.get("channel_id") or "").strip()
        hkey = _normalize_handle_key(str(ch.get("handle") or ""))
        if cid:
            by_id[cid] = ch
        if hkey:
            by_handle[hkey] = ch

    normalized_pool = [_normalize_video_record(copy.deepcopy(v)) for v in pool_videos if isinstance(v, dict)]

    # Group ALL pool history (including > days old) by resolved channel key so baseline calculation sees full history
    channel_history: dict[str, list[dict[str, Any]]] = {}
    resolved_pairs: list[tuple[dict[str, Any], dict[str, Any] | None, str]] = []
    for vid_rec in normalized_pool:
        cfg = _resolve_channel_cfg(vid_rec, by_id, by_handle)
        ch_key = ""
        if cfg is not None:
            ch_key = _normalize_handle_key(str(cfg.get("handle") or "")) or str(cfg.get("channel_id") or "").strip()
            if not vid_rec["channel_handle"] and cfg.get("handle"):
                vid_rec["channel_handle"] = _strip_at(str(cfg["handle"]))
            if not vid_rec["channel_name"] and cfg.get("name"):
                vid_rec["channel_name"] = str(cfg["name"])
        else:
            ch_key = _normalize_handle_key(vid_rec["channel_handle"]) or vid_rec["channel_id"]
        if ch_key:
            channel_history.setdefault(ch_key, []).append(vid_rec)
        resolved_pairs.append((vid_rec, cfg, ch_key))

    dropped_disabled = 0
    dropped_unconfigured = 0
    dropped_out_of_window = 0
    dropped_duration = 0
    dropped_topic_filter = 0
    dropped_quality_floor = 0
    candidates_in_window = 0

    candidates_by_channel: dict[str, list[dict[str, Any]]] = {}

    for vid_rec, cfg, ch_key in resolved_pairs:
        handle_key = _normalize_handle_key(vid_rec["channel_handle"]) or (
            _normalize_handle_key(str(cfg.get("handle") or "")) if cfg else ""
        )
        if handle_key and handle_key in disabled_keys:
            dropped_disabled += 1
            continue
        if cfg is None:
            dropped_unconfigured += 1
            continue

        pub_dt = _parse_iso_datetime(vid_rec.get("published_at"))
        if pub_dt is None or pub_dt < window_start or pub_dt > window_end:
            dropped_out_of_window += 1
            continue

        candidates_in_window += 1

        category = str(cfg.get("category") or "podcast").strip().lower()
        min_duration = _duration_floor_for_category(category)
        dur_sec = _safe_int(vid_rec.get("duration_seconds"), 0)
        if dur_sec < min_duration:
            dropped_duration += 1
            continue

        matched_guests = _match_guest_watchlist(
            vid_rec.get("title", ""),
            vid_rec.get("description", ""),
            guest_watchlist,
            compiled_patterns=compiled_guests,
        )
        guest_match = bool(matched_guests)

        if not _passes_topic_filter(vid_rec, cfg, guest_match=guest_match):
            dropped_topic_filter += 1
            continue

        hist = channel_history.get(ch_key, [])
        baseline, mature_count = compute_channel_baseline(
            hist,
            now=now_utc,
            exclude_video_id=vid_rec["video_id"] or None,
        )
        if baseline is None and _safe_float(vid_rec.get("channel_baseline"), 0.0) > 0:
            baseline = _safe_float(vid_rec.get("channel_baseline"), 0.0)

        age_days = max(0.0, (now_utc - pub_dt).total_seconds() / 86400.0)
        true_velocity = compute_true_velocity(vid_rec.get("samples") or [])
        if true_velocity is None and vid_rec.get("true_velocity") is not None:
            tv = _safe_float(vid_rec.get("true_velocity"), -1.0)
            if tv >= 0.0:
                true_velocity = round(tv, 2)

        views = max(0, _safe_int(vid_rec.get("views"), 0))
        rel_adj = _compute_rel_adj(
            views=views,
            age_days=age_days,
            baseline=baseline,
            true_velocity=true_velocity,
        )

        likes = vid_rec.get("likes")
        comments = vid_rec.get("comments")
        if likes is not None or comments is not None:
            likes_val = max(0, _safe_int(likes, 0))
            comments_val = max(0, _safe_int(comments, 0))
            eng_raw = (likes_val / max(views, 1)) * 12.0 + (comments_val / max(views, 1)) * 150.0
            eng_bonus = 1.0 + min(0.8, eng_raw)
        else:
            eng_bonus = 1.0

        channel_weight = max(0.1, _safe_float(cfg.get("weight"), 1.0))
        guest_mult = 1.25 if guest_match else 1.0
        score = round(rel_adj * eng_bonus * channel_weight * guest_mult, 4)

        rare_exempt = handle_key in RARE_CHANNEL_HANDLES or bool(cfg.get("rare_exempt"))
        if score < QUALITY_FLOOR and not guest_match and not rare_exempt:
            dropped_quality_floor += 1
            continue

        scored = dict(vid_rec)
        scored.update(
            {
                "category": category,
                "score": score,
                "rel_adj": round(rel_adj, 4),
                "eng_bonus": round(eng_bonus, 4),
                "channel_weight": channel_weight,
                "guest_mult": guest_mult,
                "guest_match": guest_match,
                "matched_guests": matched_guests,
                "rare_exempt": rare_exempt,
                "channel_baseline": round(baseline, 2) if baseline is not None else None,
                "mature_count": mature_count,
                "true_velocity": true_velocity,
                "age_days": round(age_days, 3),
            }
        )
        candidates_by_channel.setdefault(ch_key, []).append(scored)

    cap = max(0, int(per_channel_cap))
    survivors: list[dict[str, Any]] = []
    dropped_per_channel_cap = 0
    per_channel_survivors: dict[str, int] = {}

    for _ch_key, ch_items in candidates_by_channel.items():
        ranked = sorted(
            ch_items,
            key=lambda v: (v["score"], v.get("views", 0), v.get("published_at") or ""),
            reverse=True,
        )
        kept = ranked[:cap] if cap > 0 else []
        dropped_per_channel_cap += max(0, len(ranked) - len(kept))
        for item in kept:
            h_label = item.get("channel_handle") or item.get("channel_id") or _ch_key
            per_channel_survivors[h_label] = per_channel_survivors.get(h_label, 0) + 1
        survivors.extend(kept)

    survivors.sort(
        key=lambda v: (v["score"], v.get("views", 0), v.get("published_at") or ""),
        reverse=True,
    )

    stats: dict[str, Any] = {
        "total_input": len(pool_videos),
        "candidates_in_window": candidates_in_window,
        "survivors_count": len(survivors),
        "per_channel_cap": cap,
        "dropped_disabled": dropped_disabled,
        "dropped_unconfigured": dropped_unconfigured,
        "dropped_out_of_window": dropped_out_of_window,
        "dropped_duration": dropped_duration,
        "dropped_topic_filter": dropped_topic_filter,
        "dropped_quality_floor": dropped_quality_floor,
        "dropped_per_channel_cap": dropped_per_channel_cap,
        "per_channel_survivors": per_channel_survivors,
    }
    return survivors, stats


def _call_fetch_transcript(
    video_id: str,
    *,
    prefer_free: bool,
    cache_dir: Path,
    paid_api_key: str,
    episode: dict[str, Any],
    cache_retention_days: int = DEFAULT_LOCAL_RETENTION_DAYS,
    prune_cache: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    kwargs: dict[str, Any] = {
        "prefer_free": prefer_free,
        "cache_dir": cache_dir,
        "paid_api_key": paid_api_key,
    }
    try:
        params = inspect.signature(fetch_transcript).parameters
    except (TypeError, ValueError):
        params = {}
    accepts_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    if accepts_var_kw or "cache_retention_days" in params:
        kwargs["cache_retention_days"] = cache_retention_days
    if accepts_var_kw or "prune_cache" in params:
        kwargs["prune_cache"] = prune_cache
    if now is not None and (accepts_var_kw or "now" in params):
        kwargs["now"] = now

    dur = _safe_int(episode.get("duration_seconds"), 0)
    if dur > 0:
        if accepts_var_kw or "duration_seconds" in params:
            kwargs["duration_seconds"] = dur
        if accepts_var_kw or "metadata" in params:
            kwargs["metadata"] = {
                "video_id": video_id,
                "title": episode.get("title", ""),
                "channel": episode.get("channel_name", ""),
                "duration_seconds": dur,
                "description": episode.get("description", ""),
                "chapters": episode.get("chapters") or [],
            }
    return fetch_transcript(video_id, **kwargs)


def _trim_on_boundary(text: str, max_chars: int) -> str:
    if max_chars <= 0:
        return ""
    if len(text) <= max_chars:
        return text
    snippet = text[:max_chars]
    nl = snippet.rfind("\n")
    if nl >= int(max_chars * 0.5):
        return snippet[:nl].rstrip()
    sp = snippet.rfind(" ")
    if sp >= int(max_chars * 0.6):
        return snippet[:sp].rstrip()
    return snippet.rstrip()


def _allocate_waterfill(lengths: dict[int, int], total_budget: int) -> dict[int, int]:
    """Allocate total_budget across keyed lengths so short items stay intact and excess flows evenly."""
    allocations: dict[int, int] = {}
    ordered = sorted(lengths.keys(), key=lambda i: lengths[i])
    rem_budget = max(0, int(total_budget))
    rem_count = len(ordered)

    for pos, idx in enumerate(ordered):
        item_len = max(0, int(lengths[idx]))
        fair_share = rem_budget // max(1, rem_count)
        if item_len <= fair_share:
            allocations[idx] = item_len
            rem_budget -= item_len
            rem_count -= 1
        else:
            left = ordered[pos:]
            base_share = rem_budget // len(left)
            extra = rem_budget % len(left)
            for offset, rem_idx in enumerate(left):
                allocations[rem_idx] = base_share + (1 if offset < extra else 0)
            break
    return allocations


def _slice_transcript_to_budget(
    full_text: str,
    *,
    char_budget: int,
    chapters: list[dict[str, Any]] | None,
    duration_seconds: int | None,
    video_id: str | None,
) -> str:
    if char_budget <= 0 or not full_text:
        return ""
    if len(full_text) <= char_budget:
        return full_text

    buckets = build_chapter_buckets(
        full_text,
        chapters=chapters or None,
        duration_seconds=duration_seconds or None,
        video_id=video_id,
    )
    if not buckets:
        # Evenly spaced start/mid/end fallback windows
        windows = 3 if char_budget >= 600 else 1
        if windows == 1:
            return _trim_on_boundary(full_text, char_budget)
        sep = "\n...\n"
        per_win = max(1, (char_budget - len(sep) * (windows - 1)) // windows)
        starts = [0, max(0, len(full_text) // 2 - per_win // 2), max(0, len(full_text) - per_win)]
        parts = [_trim_on_boundary(full_text[s : s + per_win], per_win) for s in starts]
        return _trim_on_boundary(sep.join(p for p in parts if p), char_budget)

    non_empty = [b for b in buckets if str(b.get("text") or "").strip()]
    if not non_empty:
        non_empty = buckets

    # Down-sample evenly if per-bucket budget would leave too little body text per chapter
    selected = list(non_empty)
    min_chars_per_bucket = 300
    if len(selected) > 3 and (char_budget // len(selected)) < min_chars_per_bucket:
        target_count = max(2, min(len(selected), char_budget // min_chars_per_bucket))
        if target_count < len(selected):
            indices = [round(i * (len(selected) - 1) / (target_count - 1)) for i in range(target_count)]
            seen_idx: list[int] = []
            for idx in indices:
                if idx not in seen_idx:
                    seen_idx.append(idx)
            selected = [selected[i] for i in seen_idx]

    separator = "\n\n"
    sep_cost = separator if len(selected) > 1 else ""
    total_sep = len(sep_cost) * max(0, len(selected) - 1)
    remaining_budget = max(0, char_budget - total_sep)

    # Water-fill across selected buckets so short intros don't waste budget needed by dense chapters
    bucket_entries = [
        (f"### [{b['timestamp']}] {b['title']}\n", str(b.get("text") or "").strip())
        for b in selected
    ]
    bucket_lengths = {
        idx: len(hdr) + len(body)
        for idx, (hdr, body) in enumerate(bucket_entries)
    }
    bucket_allocs = _allocate_waterfill(bucket_lengths, remaining_budget)

    rendered_blocks: list[str] = []
    for idx, (header, body_text) in enumerate(bucket_entries):
        body_budget = bucket_allocs.get(idx, 0) - len(header)
        if body_budget <= 0:
            continue
        body_slice = _trim_on_boundary(body_text, body_budget)
        if body_slice:
            rendered_blocks.append(header + body_slice)

    joined = separator.join(rendered_blocks)
    if not joined:
        return _trim_on_boundary(full_text, char_budget)
    if len(joined) > char_budget:
        return _trim_on_boundary(joined, char_budget)
    return joined


def attach_step1_transcripts(
    survivors: list[dict[str, Any]],
    *,
    cache_dir: Path,
    paid_api_key: str = "",
    total_char_budget: int = STEP1_TOTAL_CHAR_BUDGET,
    prefer_free: bool = True,
    cache_retention_days: int = DEFAULT_LOCAL_RETENTION_DAYS,
    prune_cache: bool = True,
    now: datetime | None = None,
    max_workers: int = STEP1_TRANSCRIPT_MAX_WORKERS,
) -> list[dict[str, Any]]:
    """Fetch & cache full verified transcripts locally (with polite bounded concurrency), then budget Step-1 excerpts."""
    cache_path = Path(cache_dir)
    cache_path.mkdir(parents=True, exist_ok=True)
    if prune_cache:
        prune_transcript_cache(cache_path, retention_days=cache_retention_days, now=now)

    def _fetch_episode(item: tuple[int, Any]) -> tuple[int, dict[str, Any], str | None]:
        idx, ep = item
        out_ep = copy.deepcopy(ep) if isinstance(ep, dict) else {}
        vid = str(out_ep.get("video_id") or "").strip() or (extract_video_id(str(out_ep.get("url") or "")) or "")
        if not vid:
            out_ep["transcript"] = ""
            out_ep["transcript_chars"] = 0
            out_ep["transcript_total_chars"] = 0
            out_ep["transcript_budgeted"] = False
            out_ep["transcript_unavailable"] = True
            out_ep["transcript_error"] = "missing video_id"
            return idx, out_ep, None

        try:
            res = _call_fetch_transcript(
                vid,
                prefer_free=prefer_free,
                cache_dir=cache_path,
                paid_api_key=paid_api_key,
                episode=out_ep,
                cache_retention_days=cache_retention_days,
                prune_cache=False,
                now=now,
            )
        except TranscriptError as exc:
            out_ep["transcript"] = ""
            out_ep["transcript_chars"] = 0
            out_ep["transcript_total_chars"] = 0
            out_ep["transcript_budgeted"] = False
            out_ep["transcript_unavailable"] = True
            out_ep["transcript_error"] = redact_secret_values(exc, paid_api_key)
            return idx, out_ep, None

        full_text = str(res.get("transcript") or "")
        if not out_ep.get("chapters") and isinstance(res.get("chapters"), list):
            out_ep["chapters"] = list(res["chapters"])
        if not out_ep.get("duration_seconds") and res.get("duration_seconds"):
            out_ep["duration_seconds"] = _safe_int(res.get("duration_seconds"), 0)

        out_ep["transcript_language"] = str(res.get("language") or "")
        out_ep["transcript_source"] = str(res.get("source") or "")
        out_ep["transcript_coverage"] = _safe_float(res.get("coverage"), 0.0)
        out_ep["transcript_total_chars"] = len(full_text)
        out_ep["transcript_unavailable"] = False
        out_ep["transcript_error"] = ""
        return idx, out_ep, full_text

    indexed_survivors = list(enumerate(survivors))
    eff_workers = max(1, min(int(max_workers or 1), len(indexed_survivors))) if indexed_survivors else 1
    if eff_workers <= 1:
        fetched_results = [_fetch_episode(pair) for pair in indexed_survivors]
    else:
        raw_results = parallel_map(
            _fetch_episode,
            indexed_survivors,
            max_workers=eff_workers,
            total_timeout=180.0,
            default=None,
        )
        fetched_results = []
        for (idx, ep), res_item in zip(indexed_survivors, raw_results):
            if res_item is not None:
                fetched_results.append(res_item)
            else:
                out_ep = copy.deepcopy(ep) if isinstance(ep, dict) else {}
                out_ep["transcript"] = ""
                out_ep["transcript_chars"] = 0
                out_ep["transcript_total_chars"] = 0
                out_ep["transcript_budgeted"] = False
                out_ep["transcript_unavailable"] = True
                out_ep["transcript_error"] = "transcript fetch timed out or failed"
                fetched_results.append((idx, out_ep, None))

    prepared: list[dict[str, Any]] = []
    full_texts: dict[int, str] = {}
    for idx, out_ep, full_text in fetched_results:
        prepared.append(out_ep)
        if full_text is not None:
            full_texts[idx] = full_text

    budget = max(0, int(total_char_budget))
    total_chars = sum(len(text) for text in full_texts.values())

    if total_chars <= budget:
        for idx, full_text in full_texts.items():
            prepared[idx]["transcript"] = full_text
            prepared[idx]["transcript_chars"] = len(full_text)
            prepared[idx]["transcript_budgeted"] = False
        return prepared

    allocations = _allocate_waterfill({idx: len(text) for idx, text in full_texts.items()}, budget)

    for idx, full_text in full_texts.items():
        ep_budget = allocations.get(idx, 0)
        ep = prepared[idx]
        if len(full_text) <= ep_budget:
            ep["transcript"] = full_text
            ep["transcript_chars"] = len(full_text)
            ep["transcript_budgeted"] = False
        else:
            excerpt = _slice_transcript_to_budget(
                full_text,
                char_budget=ep_budget,
                chapters=ep.get("chapters"),
                duration_seconds=_safe_int(ep.get("duration_seconds"), 0) or None,
                video_id=str(ep.get("video_id") or "") or None,
            )
            ep["transcript"] = excerpt
            ep["transcript_chars"] = len(excerpt)
            ep["transcript_budgeted"] = True

    return prepared
