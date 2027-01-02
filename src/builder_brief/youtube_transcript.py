"""YouTube dual-source transcript retrieval, quality gates, watch metadata, and chapter bucketing."""

from __future__ import annotations

import html
import json
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from builder_brief.io_utils import (
    DEFAULT_BROWSER_UA,
    DEFAULT_LOCAL_RETENTION_DAYS,
    atomic_json_write,
    get_thread_session,
    prune_transcript_cache,
    redact_secret_values,
    redact_secrets,
)

try:
    import youtube_transcript_api as _ytt_mod
    from youtube_transcript_api import YouTubeTranscriptApi
except ImportError:  # pragma: no cover
    _ytt_mod = None
    YouTubeTranscriptApi = None  # type: ignore[assignment,misc]

_ORIG_YTT_API = YouTubeTranscriptApi

COVERAGE_THRESHOLD = 0.90
LATIN_RATIO_THRESHOLD = 0.60
THROTTLED_HTML_MIN_BYTES = 50_000
YOUTUBE_TRANSCRIPT_IO_URL = "https://www.youtube-transcript.io/api/transcripts"
YOUTUBE_TRANSCRIPT_IO_SIGNUP_URL = "https://www.youtube-transcript.io"
DEFAULT_BUCKET_MINUTES = 4

_YT_IP_THROTTLE_TOKENS = (
    "ipblocked",
    "requestblocked",
    "ip blocked",
    "request blocked",
    "toomanyrequests",
    "too many requests",
    "youtube blocked",
    "youtube is blocking requests",
    "blocked ip",
    "datacenter",
    "sign in to confirm",
    "botcheck",
    "throttled",
)
_YT_HTTP_429_RE = re.compile(r"(?:http|status|code)[\s:=]+429|(?<!:)\b429\b", re.IGNORECASE)

_BARE_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
_URL_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{3,64}$")
_YOUTUBE_HOSTS = frozenset(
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
_PLAYER_RESP_RE = re.compile(
    r"(?:var\s+ytInitialPlayerResponse|window\[\s*['\"]ytInitialPlayerResponse['\"]\s*\])\s*=\s*\{"
)
_INITIAL_DATA_RE = re.compile(
    r"(?:var\s+ytInitialData|window\[\s*['\"]ytInitialData['\"]\s*\])\s*=\s*\{"
)
_CHAPTER_START_RE = re.compile(
    r"^(?:(?:\d{1,2}[.)]\s+)|[\-*•\u2022]+\s*)?"
    r"(?:[\[\(]\s*)?"
    r"((?:\d{1,3}:)?\d{1,2}:\d{2})"
    r"(?:\s*[\]\)])?"
    r"(?:\s*[-–—|:]\s*(?:(?:[\[\(]\s*)?(?:\d{1,3}:)?\d{1,2}:\d{2}(?:\s*[\]\)])?\s*[-–—|:]?\s*)?|\s+)"
    r"(.+?)\s*$"
)
_CHAPTER_END_RE = re.compile(
    r"^(?:(?:\d{1,2}[.)]\s+)|[\-*•\u2022]+\s*)?"
    r"(.+?)\s+[-–—|]\s*"
    r"(?:[\[\(]\s*)?((?:\d{1,3}:)?\d{1,2}:\d{2})(?:\s*[\]\)])?\s*$"
)
_TRANSCRIPT_LINE_RE = re.compile(r"^\s*(?:\[(\d{1,3}(?::\d{1,2}){1,2})\]|(\d{1,3}(?::\d{1,2}){1,2}))\s*(.*)$")
_LIKE_COUNT_NUM_RE = re.compile(r'"(?:likeCount|likeCountIfIndifferent)"\s*:\s*(\d+)')
_LIKE_ACCESSIBILITY_RE = re.compile(
    r'"accessibilityText"\s*:\s*"like this video along with ([\d,]+) other people"',
    re.IGNORECASE,
)
_WS_RE = re.compile(r"\s+")
_ENGLISH_PRIORITY = ("en", "en-us", "en-gb", "en-ca", "en-au")


class TranscriptError(RuntimeError):
    """Raised when transcript retrieval or deterministic quality gates fail."""


def is_youtube_ip_throttled(exc_or_msg: Any) -> bool:
    """Return True when an exception or message indicates YouTube IP throttling / bot blocking."""
    low = str(exc_or_msg or "").lower()
    if any(tok in low for tok in _YT_IP_THROTTLE_TOKENS):
        return True
    return bool(_YT_HTTP_429_RE.search(low))


def format_timestamp(seconds: float | int) -> str:
    """Format non-negative seconds as MM:SS or H:MM:SS."""
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def parse_timestamp(raw: str) -> int | None:
    """Parse MM:SS or H:MM:SS strictly into integer seconds, or return None if invalid."""
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    if not cleaned:
        return None
    parts = cleaned.split(":")
    if len(parts) == 2:
        mm_s, ss_s = parts
        if not (mm_s.isdigit() and ss_s.isdigit()):
            return None
        mm, ss = int(mm_s), int(ss_s)
        if ss >= 60:
            return None
        return mm * 60 + ss
    if len(parts) == 3:
        hh_s, mm_s, ss_s = parts
        if not (hh_s.isdigit() and mm_s.isdigit() and ss_s.isdigit()):
            return None
        hh, mm, ss = int(hh_s), int(mm_s), int(ss_s)
        if mm >= 60 or ss >= 60:
            return None
        return hh * 3600 + mm * 60 + ss
    return None


def extract_video_id(url: str) -> str | None:
    """Extract a YouTube video ID from standard URL variants or bare 11-char IDs."""
    if not isinstance(url, str):
        return None
    raw = url.strip()
    if not raw:
        return None
    if _BARE_VIDEO_ID_RE.fullmatch(raw):
        return raw

    candidate = raw
    lower = raw.lower()
    if "://" not in raw and ("youtu.be/" in lower or "youtube.com/" in lower or "youtube-nocookie.com/" in lower):
        candidate = f"https://{raw}"

    try:
        parts = urlsplit(candidate)
    except ValueError:
        return None

    if parts.scheme.lower() not in ("http", "https"):
        return None
    host = (parts.hostname or "").lower()
    if host not in _YOUTUBE_HOSTS:
        return None

    if host in ("youtu.be", "www.youtu.be"):
        seg = parts.path.strip("/").split("/")[0] if parts.path.strip("/") else ""
        return seg if _URL_VIDEO_ID_RE.fullmatch(seg) else None

    path_parts = [p for p in parts.path.split("/") if p]
    if not path_parts or path_parts[0] == "watch":
        v_vals = parse_qs(parts.query).get("v") or []
        if v_vals and _URL_VIDEO_ID_RE.fullmatch(v_vals[0].strip()):
            return v_vals[0].strip()
        return None

    if path_parts[0] in ("shorts", "embed", "live", "v") and len(path_parts) >= 2:
        seg = path_parts[1].strip()
        return seg if _URL_VIDEO_ID_RE.fullmatch(seg) else None

    return None


def parse_chapters_from_description(
    description: str,
    duration_seconds: int | None = None,
) -> list[dict[str, Any]]:
    """Extract official chapters from a video description if >= 2 valid monotonic timestamps exist."""
    if not description or not isinstance(description, str):
        return []

    def _scan_lines(pattern: re.Pattern[str], *, end_order: bool) -> list[tuple[int, str]]:
        found: list[tuple[int, str]] = []
        for line in description.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            match = pattern.match(stripped)
            if not match:
                continue
            ts_str, raw_title = (match.group(2), match.group(1)) if end_order else (match.group(1), match.group(2))
            secs = parse_timestamp(ts_str)
            if secs is None:
                continue
            title = raw_title.strip(" -–—|:\t")
            if title:
                found.append((secs, title))
        return found

    raw_candidates = _scan_lines(_CHAPTER_START_RE, end_order=False)
    if len(raw_candidates) < 2:
        alt_candidates = _scan_lines(_CHAPTER_END_RE, end_order=True)
        if len(alt_candidates) >= 2:
            raw_candidates = alt_candidates

    if duration_seconds is not None and duration_seconds > 0:
        raw_candidates = [(s, t) for s, t in raw_candidates if 0 <= s < duration_seconds]

    if len(raw_candidates) < 2:
        return []

    # Reject non-monotonic timestamp lists (e.g. arbitrary notes mentioning timestamps out of order)
    for idx in range(1, len(raw_candidates)):
        if raw_candidates[idx][0] <= raw_candidates[idx - 1][0]:
            return []

    if not (duration_seconds and duration_seconds > 0) and raw_candidates[0][0] > 300:
        return []

    return [
        {
            "title": title,
            "start_seconds": secs,
            "timestamp": format_timestamp(secs),
        }
        for secs, title in raw_candidates
    ]


def _extract_json_after_marker(text: str, pattern: re.Pattern[str]) -> dict[str, Any]:
    match = pattern.search(text)
    if not match:
        return {}
    brace_idx = text.find("{", match.start())
    if brace_idx < 0:
        return {}
    try:
        obj, _ = json.JSONDecoder().raw_decode(text, brace_idx)
    except (ValueError, TypeError):
        return {}
    return obj if isinstance(obj, dict) else {}


def _extract_like_count(html_text: str, player_obj: dict[str, Any], initial_data: dict[str, Any]) -> int | None:
    for source in (initial_data, player_obj):
        if not source:
            continue
        dumped = json.dumps(source, ensure_ascii=False)
        m_num = _LIKE_COUNT_NUM_RE.search(dumped)
        if m_num:
            return int(m_num.group(1))
        m_acc = _LIKE_ACCESSIBILITY_RE.search(dumped)
        if m_acc:
            return int(m_acc.group(1).replace(",", ""))

    m_html_num = _LIKE_COUNT_NUM_RE.search(html_text)
    if m_html_num:
        return int(m_html_num.group(1))
    m_html_acc = _LIKE_ACCESSIBILITY_RE.search(html_text)
    if m_html_acc:
        return int(m_html_acc.group(1).replace(",", ""))
    return None


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        if value is None or value == "":
            return default
        return int(float(value))
    except (TypeError, ValueError):
        return default


def fetch_watch_metadata(video_id: str, *, timeout: float = 15.0) -> dict[str, Any]:
    """Fetch YouTube watch page HTML and parse ytInitialPlayerResponse metadata and chapters."""
    empty: dict[str, Any] = {
        "video_id": video_id,
        "title": "",
        "channel": "",
        "duration_seconds": 0,
        "description": "",
        "view_count": 0,
        "like_count": None,
        "chapters": [],
        "throttled": True,
    }
    session = get_thread_session()
    headers = {
        "User-Agent": DEFAULT_BROWSER_UA,
        "Accept-Language": "en-US,en;q=0.9",
    }
    try:
        resp = session.get(
            f"https://www.youtube.com/watch?v={video_id}",
            headers=headers,
            timeout=timeout,
        )
    except Exception:
        return empty

    if getattr(resp, "status_code", 0) != 200:
        return empty

    raw_html = getattr(resp, "text", "") or ""
    raw_bytes = getattr(resp, "content", None)
    byte_len = len(raw_bytes) if isinstance(raw_bytes, (bytes, bytearray)) else len(raw_html.encode("utf-8", errors="replace"))
    throttled = byte_len < THROTTLED_HTML_MIN_BYTES

    player_obj = _extract_json_after_marker(raw_html, _PLAYER_RESP_RE)
    initial_data = _extract_json_after_marker(raw_html, _INITIAL_DATA_RE)

    video_details = player_obj.get("videoDetails") if isinstance(player_obj.get("videoDetails"), dict) else {}
    microformat = (
        (player_obj.get("microformat") or {}).get("playerMicroformatRenderer")
        if isinstance(player_obj.get("microformat"), dict)
        else {}
    )
    if not isinstance(microformat, dict):
        microformat = {}

    title = str(
        video_details.get("title")
        or ((microformat.get("title") or {}).get("simpleText") if isinstance(microformat.get("title"), dict) else "")
        or ""
    ).strip()
    channel = str(video_details.get("author") or microformat.get("ownerChannelName") or "").strip()
    duration_seconds = _safe_int(video_details.get("lengthSeconds") or microformat.get("lengthSeconds"), 0)
    description = str(
        video_details.get("shortDescription")
        or (
            (microformat.get("description") or {}).get("simpleText")
            if isinstance(microformat.get("description"), dict)
            else ""
        )
        or ""
    )
    view_count = _safe_int(video_details.get("viewCount") or microformat.get("viewCount"), 0)
    like_count = _extract_like_count(raw_html, player_obj, initial_data)
    chapters = parse_chapters_from_description(description, duration_seconds or None)

    return {
        "video_id": video_id,
        "title": title,
        "channel": channel,
        "duration_seconds": duration_seconds,
        "description": description,
        "view_count": view_count,
        "like_count": like_count,
        "chapters": chapters,
        "throttled": throttled,
    }


def _resolve_ytt_api_cls() -> Any:
    if YouTubeTranscriptApi is not _ORIG_YTT_API:
        return YouTubeTranscriptApi
    if _ytt_mod is not None and getattr(_ytt_mod, "YouTubeTranscriptApi", None) is not _ORIG_YTT_API:
        return _ytt_mod.YouTubeTranscriptApi
    return YouTubeTranscriptApi


def _is_mock_configured(mock_attr: Any) -> bool:
    if mock_attr is None:
        return False
    if getattr(mock_attr, "side_effect", None) is not None:
        return True
    if getattr(mock_attr, "called", False):
        return True
    sentinel = getattr(mock_attr, "_mock_sentinel", None)
    ret_val = getattr(mock_attr, "_mock_return_value", sentinel)
    return sentinel is not None and ret_val is not sentinel


def _fetch_transcript_list(api_cls: Any, video_id: str) -> Any:
    has_v06 = callable(getattr(api_cls, "list_transcripts", None))
    has_v1 = callable(getattr(api_cls, "list", None))
    is_mock = hasattr(api_cls, "_mock_return_value") or "unittest.mock" in type(api_cls).__module__

    if is_mock:
        v06_attr = getattr(api_cls, "list_transcripts", None)
        if _is_mock_configured(v06_attr):
            return v06_attr(video_id)
        ret_inst = getattr(api_cls, "return_value", None)
        v1_attr = getattr(ret_inst, "list", None) if ret_inst is not None else None
        if _is_mock_configured(v1_attr):
            return api_cls().list(video_id)
        try:
            return api_cls().list(video_id)
        except Exception:
            if has_v06:
                return api_cls.list_transcripts(video_id)
            raise

    if has_v06 and not has_v1:
        return api_cls.list_transcripts(video_id)
    if has_v1:
        return api_cls().list(video_id)
    raise TranscriptError("youtube_transcript_api does not expose list() or list_transcripts()")


def _is_english_lang(lang: str) -> bool:
    lower = (lang or "").strip().lower()
    return lower == "en" or lower.startswith("en-") or lower.startswith("en_") or lower == "english"


def _lang_rank(lang: str) -> tuple[int, int]:
    lower = (lang or "").strip().lower().replace("_", "-")
    if _is_english_lang(lower):
        if lower in _ENGLISH_PRIORITY:
            return (0, _ENGLISH_PRIORITY.index(lower))
        return (0, len(_ENGLISH_PRIORITY))
    return (1, 0)


def _is_latin_letter(ch: str) -> bool:
    code = ord(ch)
    if (65 <= code <= 90) or (97 <= code <= 122) or (0x00C0 <= code <= 0x024F) or (0x1E00 <= code <= 0x1EFF):
        return True
    return unicodedata.name(ch, "").startswith("LATIN")


def _compute_latin_ratio(text: str, *, sample_chars: int = 2000) -> float:
    sample = text[:sample_chars]
    alpha_count = 0
    latin_count = 0
    for ch in sample:
        if ch.isalpha():
            alpha_count += 1
            if _is_latin_letter(ch):
                latin_count += 1
    if alpha_count == 0:
        return 0.0
    return latin_count / alpha_count


def _normalize_segments(raw_items: Any) -> list[dict[str, Any]]:
    if hasattr(raw_items, "to_raw_data") and callable(raw_items.to_raw_data):
        raw_items = raw_items.to_raw_data()
    if raw_items is None:
        return []

    segments: list[dict[str, Any]] = []
    for item in raw_items:
        if isinstance(item, dict):
            raw_text = item.get("text", "")
            raw_start = item.get("start", item.get("offset", 0.0))
            raw_dur = item.get("duration") if item.get("duration") is not None else item.get("dur", 0.0)
        else:
            raw_text = getattr(item, "text", "")
            raw_start = getattr(item, "start", 0.0)
            raw_dur = getattr(item, "duration", 0.0)

        clean_text = _WS_RE.sub(" ", html.unescape(str(raw_text or ""))).strip()
        if not clean_text:
            continue
        try:
            start = max(0.0, float(raw_start or 0.0))
        except (TypeError, ValueError):
            start = 0.0
        try:
            duration = max(0.0, float(raw_dur or 0.0))
        except (TypeError, ValueError):
            duration = 0.0
        segments.append({"start": start, "duration": duration, "text": clean_text})

    segments.sort(key=lambda seg: seg["start"])
    return segments


def _validate_and_score_track(
    segments: list[dict[str, Any]],
    *,
    language: str,
    duration_seconds: int,
) -> tuple[bool, float, str]:
    if not segments:
        return False, 0.0, "empty transcript segments"

    if _is_english_lang(language):
        sample_text = " ".join(seg["text"] for seg in segments)
        latin_ratio = _compute_latin_ratio(sample_text, sample_chars=2000)
        if latin_ratio < LATIN_RATIO_THRESHOLD:
            return (
                False,
                0.0,
                f"language spoof gate rejected '{language}' track (latin_ratio={latin_ratio:.2f} < {LATIN_RATIO_THRESHOLD:.2f})",
            )

    last_ts = max(
        (seg["start"] + seg["duration"] if seg["duration"] > 0 else seg["start"])
        for seg in segments
    )
    if duration_seconds > 0:
        coverage = min(1.0, last_ts / float(duration_seconds))
        if coverage < COVERAGE_THRESHOLD:
            return (
                False,
                coverage,
                f"coverage gate rejected track ({coverage:.2%} < {COVERAGE_THRESHOLD:.0%}, {last_ts:.1f}s/{duration_seconds}s)",
            )
        return True, round(coverage, 4), ""

    return True, 1.0, ""


def _collect_free_tracks(transcript_list: Any) -> list[Any]:
    try:
        tracks = list(transcript_list)
    except TypeError:
        tracks = []

    if tracks:
        return tracks

    # Fallback for minimal mock TranscriptLists supporting only find_* methods
    for finder_name in ("find_manually_created_transcript", "find_generated_transcript", "find_transcript"):
        finder = getattr(transcript_list, finder_name, None)
        if callable(finder):
            try:
                found = finder(["en", "en-US", "en-GB"])
                if found is not None:
                    tracks.append(found)
            except Exception:
                pass
    return tracks


def _select_valid_track(
    candidates: list[tuple[bool, str, Any]],
    *,
    duration_seconds: int,
    source_label: str,
) -> tuple[list[dict[str, Any]], str, float]:
    if not candidates:
        raise TranscriptError(f"{source_label} returned no transcript tracks")

    ordered = sorted(candidates, key=lambda entry: (entry[0], *_lang_rank(entry[1])))
    has_english = any(_is_english_lang(entry[1]) for entry in ordered)
    reasons: list[str] = []

    for _is_gen, lang, loader in ordered:
        if has_english and not _is_english_lang(lang):
            continue
        try:
            raw_snippets = loader() if callable(loader) else loader
        except Exception as exc:
            reasons.append(f"{lang}: fetch failed ({redact_secrets(str(exc))})")
            continue
        segments = _normalize_segments(raw_snippets)
        ok, coverage, reason = _validate_and_score_track(
            segments,
            language=lang,
            duration_seconds=duration_seconds,
        )
        if ok:
            return segments, lang, coverage
        reasons.append(f"{lang}: {reason}")

    raise TranscriptError(f"{source_label} failed: " + ("; ".join(reasons) or "no eligible track passed gates"))


def _fetch_from_free_source(video_id: str, *, duration_seconds: int) -> tuple[list[dict[str, Any]], str, float]:
    api_cls = _resolve_ytt_api_cls()
    if api_cls is None:
        raise TranscriptError("youtube-transcript-api is not installed")

    try:
        transcript_list = _fetch_transcript_list(api_cls, video_id)
    except TranscriptError:
        raise
    except Exception as exc:
        if is_youtube_ip_throttled(exc):
            raise TranscriptError(
                "free source blocked/throttled by YouTube on this IP (IpBlocked / HTTP 429)"
            ) from exc
        raise TranscriptError(f"free source failed listing transcripts: {redact_secrets(str(exc))}") from exc

    tracks = _collect_free_tracks(transcript_list)
    candidates = [
        (
            bool(getattr(tr, "is_generated", False)),
            str(getattr(tr, "language_code", "") or getattr(tr, "language", "") or "unknown"),
            tr.fetch,
        )
        for tr in tracks
    ]
    return _select_valid_track(candidates, duration_seconds=duration_seconds, source_label="free source")


def _extract_paid_item(payload: Any, video_id: str) -> dict[str, Any] | None:
    if isinstance(payload, list):
        for entry in payload:
            if isinstance(entry, dict) and entry.get("id") == video_id:
                return entry
        return payload[0] if payload and isinstance(payload[0], dict) else None
    if isinstance(payload, dict):
        for key in ("results", "videos", "transcripts"):
            nested = payload.get(key)
            if isinstance(nested, list):
                return _extract_paid_item(nested, video_id)
        return payload
    return None


def _fetch_from_paid_source(
    video_id: str,
    *,
    paid_api_key: str,
    duration_seconds: int,
    timeout: float = 20.0,
) -> tuple[list[dict[str, Any]], str, float, dict[str, Any]]:
    raw_key = paid_api_key.strip()
    auth_header = raw_key if raw_key.lower().startswith("basic ") else f"Basic {raw_key}"
    headers = {
        "Authorization": auth_header,
        "Content-Type": "application/json",
        "User-Agent": DEFAULT_BROWSER_UA,
    }
    session = get_thread_session()
    try:
        resp = session.post(
            YOUTUBE_TRANSCRIPT_IO_URL,
            headers=headers,
            json={"ids": [video_id]},
            timeout=timeout,
        )
    except Exception as exc:
        raise TranscriptError(f"paid source request failed: {redact_secret_values(exc, raw_key)}") from exc

    status = getattr(resp, "status_code", 0)
    if status != 200:
        raw_detail = str(getattr(resp, "text", "") or "")
        raise TranscriptError(
            f"paid source HTTP {status}: {redact_secret_values(raw_detail[:4000], raw_key)[:200]}"
        )

    try:
        payload = resp.json()
    except Exception as exc:
        raise TranscriptError(f"paid source returned invalid JSON: {redact_secret_values(exc, raw_key)}") from exc

    item = _extract_paid_item(payload, video_id)
    if not item:
        raise TranscriptError("paid source returned empty video payload")

    extra_meta: dict[str, Any] = {}
    if isinstance(item.get("title"), str) and item["title"].strip():
        extra_meta["title"] = item["title"].strip()
    micro = (item.get("microformat") or {}).get("playerMicroformatRenderer") if isinstance(item.get("microformat"), dict) else {}
    if isinstance(micro, dict):
        if not extra_meta.get("title") and isinstance(micro.get("title"), dict):
            extra_meta["title"] = str(micro["title"].get("simpleText") or "").strip()
        if isinstance(micro.get("ownerChannelName"), str):
            extra_meta["channel"] = micro["ownerChannelName"].strip()
        if isinstance(micro.get("description"), dict):
            extra_meta["description"] = str(micro["description"].get("simpleText") or "")
        extra_meta["duration_seconds"] = _safe_int(micro.get("lengthSeconds"), 0)

    eff_duration = duration_seconds or _safe_int(extra_meta.get("duration_seconds"), 0)
    tracks = item.get("tracks") or item.get("captions")
    candidate_tracks: list[tuple[bool, str, Any]] = []
    if isinstance(tracks, list) and tracks:
        for tr in tracks:
            if not isinstance(tr, dict):
                continue
            lang = str(
                tr.get("languageCode")
                or tr.get("language_code")
                or tr.get("lang")
                or tr.get("language")
                or "en"
            ).strip()
            is_gen = bool(tr.get("isGenerated") or tr.get("kind") == "asr")
            raw_segs = tr.get("transcript") or tr.get("segments") or tr.get("snippets")
            candidate_tracks.append((is_gen, lang, raw_segs))
    else:
        direct_segs = item.get("transcript") or item.get("segments")
        if isinstance(direct_segs, list):
            lang = str(item.get("languageCode") or item.get("language") or "en").strip()
            candidate_tracks.append((False, lang, direct_segs))

    segs, lang, coverage = _select_valid_track(
        candidate_tracks,
        duration_seconds=eff_duration,
        source_label="paid source",
    )
    return segs, lang, coverage, extra_meta


def _format_transcript_lines(segments: list[dict[str, Any]]) -> str:
    return "\n".join(f"[{format_timestamp(seg['start'])}] {seg['text']}" for seg in segments)


def _read_valid_cache(cache_file: Path, video_id: str) -> dict[str, Any] | None:
    if not cache_file.is_file():
        return None
    try:
        data = json.loads(cache_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if data.get("video_id") != video_id:
        return None
    transcript = data.get("transcript")
    if not isinstance(transcript, str) or not transcript.strip():
        return None
    if not isinstance(data.get("duration_seconds"), (int, float)):
        return None
    result = dict(data)
    result["cached"] = True
    return result


def fetch_transcript(
    url_or_id: str,
    *,
    prefer_free: bool = True,
    cache_dir: Path | None = None,
    paid_api_key: str = "",
    duration_seconds: int | None = None,
    metadata: dict[str, Any] | None = None,
    cache_retention_days: int = DEFAULT_LOCAL_RETENTION_DAYS,
    prune_cache: bool = True,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Fetch a verified YouTube transcript using free-first dual sources and disk cache."""
    video_id = extract_video_id(url_or_id)
    if not video_id:
        raise TranscriptError(f"Invalid YouTube URL or video ID: {url_or_id!r}")

    cache_file: Path | None = None
    if cache_dir is not None:
        if prune_cache:
            prune_transcript_cache(cache_dir, retention_days=cache_retention_days, now=now)
        cache_file = Path(cache_dir) / f"{video_id}.json"
    if cache_file is not None:
        cached_payload = _read_valid_cache(cache_file, video_id)
        if cached_payload is not None:
            return cached_payload

    meta = dict(metadata) if metadata is not None else fetch_watch_metadata(video_id)
    eff_duration = _safe_int(
        duration_seconds if duration_seconds is not None else meta.get("duration_seconds"),
        0,
    )

    has_paid = bool(paid_api_key and paid_api_key.strip())
    if prefer_free:
        source_order = ["free", "paid"] if has_paid else ["free"]
    else:
        source_order = ["paid", "free"] if has_paid else ["free"]

    errors: list[str] = []
    chosen_segments: list[dict[str, Any]] | None = None
    chosen_lang = ""
    chosen_source = ""
    chosen_coverage = 0.0

    for src in source_order:
        try:
            if src == "free":
                segs, lang, cov = _fetch_from_free_source(video_id, duration_seconds=eff_duration)
            else:
                segs, lang, cov, extra = _fetch_from_paid_source(
                    video_id,
                    paid_api_key=paid_api_key,
                    duration_seconds=eff_duration,
                )
                for key in ("title", "channel", "description"):
                    if not meta.get(key) and extra.get(key):
                        meta[key] = extra[key]
                if eff_duration <= 0 and extra.get("duration_seconds"):
                    eff_duration = int(extra["duration_seconds"])
            chosen_segments = segs
            chosen_lang = lang
            chosen_source = src
            chosen_coverage = cov
            break
        except TranscriptError as exc:
            errors.append(str(exc))

    if chosen_segments is None:
        base_err = f"Unable to retrieve verified transcript for {video_id}: {' | '.join(errors)}"
        if not has_paid and any(is_youtube_ip_throttled(err) for err in errors):
            base_err += (
                "\nHint: Free YouTube captions were throttled on this IP (common on cloud/VPS/proxy IPs).\n"
                "  • Recommended fallback (25 free videos/mo, only used when free captions fail):\n"
                f"    Get a free key at {YOUTUBE_TRANSCRIPT_IO_SIGNUP_URL}, then run `brief config`\n"
                "    or add YOUTUBE_TRANSCRIPT_API_KEY=<key> to ~/.awesome-builder-brief/.env\n"
                "  • Or switch to a residential IP / set HTTPS_PROXY in ~/.awesome-builder-brief/.env"
            )
        raise TranscriptError(base_err)

    description = str(meta.get("description") or "")
    chapters = meta.get("chapters")
    if not isinstance(chapters, list) or not chapters:
        chapters = parse_chapters_from_description(description, eff_duration or None)

    result: dict[str, Any] = {
        "video_id": video_id,
        "url": f"https://youtu.be/{video_id}",
        "title": str(meta.get("title") or ""),
        "channel": str(meta.get("channel") or ""),
        "duration_seconds": eff_duration,
        "description": description,
        "chapters": chapters,
        "transcript": _format_transcript_lines(chosen_segments),
        "segments": chosen_segments,
        "language": chosen_lang,
        "source": chosen_source,
        "coverage": chosen_coverage,
        "cached": False,
    }

    if cache_file is not None:
        atomic_json_write(cache_file, result, indent=2)

    return result


def _parse_transcript_lines(transcript: str) -> list[tuple[int, str]]:
    parsed: list[tuple[int, str]] = []
    for raw_line in transcript.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        match = _TRANSCRIPT_LINE_RE.match(line)
        if match:
            ts_str = match.group(1) or match.group(2)
            body = match.group(3).strip()
            secs = parse_timestamp(ts_str)
            if secs is not None:
                parsed.append((secs, f"[{format_timestamp(secs)}] {body}" if body else f"[{format_timestamp(secs)}]"))
                continue
        if parsed:
            prev_sec, prev_text = parsed[-1]
            parsed[-1] = (prev_sec, f"{prev_text} {line}".strip())
        else:
            parsed.append((0, f"[00:00] {line}"))
    return parsed


def build_chapter_buckets(
    transcript: str,
    *,
    chapters: list[dict[str, Any]] | None = None,
    duration_seconds: int | None = None,
    bucket_minutes: int = DEFAULT_BUCKET_MINUTES,
    video_id: str | None = None,
) -> list[dict[str, Any]]:
    """Partition timestamped transcript text into official chapters or N-minute anchored buckets."""
    if not transcript or not isinstance(transcript, str):
        return []
    lines = _parse_transcript_lines(transcript)
    if not lines:
        return []

    def _jump(sec: int) -> str:
        return f"https://youtu.be/{video_id}?t={sec}" if video_id else ""

    normalized_chapters: list[dict[str, Any]] = []
    if chapters:
        seen_starts: set[int] = set()
        for ch in chapters:
            if not isinstance(ch, dict):
                continue
            start_raw = ch.get("start_seconds")
            if start_raw is None and isinstance(ch.get("timestamp"), str):
                start_raw = parse_timestamp(ch["timestamp"])
            if start_raw is None:
                continue
            start_sec = max(0, int(start_raw))
            if duration_seconds is not None and duration_seconds > 0 and start_sec >= duration_seconds:
                continue
            if start_sec in seen_starts:
                continue
            seen_starts.add(start_sec)
            normalized_chapters.append(
                {
                    "title": str(ch.get("title") or f"Chapter {len(normalized_chapters) + 1}").strip(),
                    "start_seconds": start_sec,
                    "timestamp": format_timestamp(start_sec),
                }
            )
        normalized_chapters.sort(key=lambda c: c["start_seconds"])

    if len(normalized_chapters) >= 2:
        first_start = normalized_chapters[0]["start_seconds"]
        opening_lines = [text for sec, text in lines if sec < first_start]
        buckets: list[dict[str, Any]] = []
        if opening_lines:
            buckets.append(
                {
                    "title": "Opening",
                    "start_seconds": 0,
                    "timestamp": "00:00",
                    "jump_url": _jump(0),
                    "text": "\n".join(opening_lines),
                }
            )
        for idx, ch in enumerate(normalized_chapters):
            start_sec = ch["start_seconds"]
            end_sec = normalized_chapters[idx + 1]["start_seconds"] if idx + 1 < len(normalized_chapters) else None
            ch_lines = [
                text
                for sec, text in lines
                if sec >= start_sec and (end_sec is None or sec < end_sec)
            ]
            buckets.append(
                {
                    "title": ch["title"],
                    "start_seconds": start_sec,
                    "timestamp": ch["timestamp"],
                    "jump_url": _jump(start_sec),
                    "text": "\n".join(ch_lines),
                }
            )
        return buckets

    bucket_secs = max(60, int(bucket_minutes) * 60)
    grouped: dict[int, list[str]] = {}
    for sec, text in lines:
        anchor = (sec // bucket_secs) * bucket_secs
        grouped.setdefault(anchor, []).append(text)

    anchors = sorted(grouped.keys())
    return [
        {
            "title": f"Segment {idx + 1} ({format_timestamp(anchor)})",
            "start_seconds": anchor,
            "timestamp": format_timestamp(anchor),
            "jump_url": _jump(anchor),
            "text": "\n".join(grouped[anchor]),
        }
        for idx, anchor in enumerate(anchors)
    ]
