"""Zero-token deterministic Layer-3 validator for Step-2 Deep-Nav Markdown digests."""

from __future__ import annotations

import re
from urllib.parse import parse_qs, urlsplit

from builder_brief.youtube_transcript import parse_timestamp

_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_HEADING_RE = re.compile(r"^\s*(#{1,6})\s+(.+)$")
_MD_LINK_RE = re.compile(r"(?<!!)\[([^\]]*)\]\(([^)\s]+)(?:\s+[\"'][^\"']*[\"'])?\)")
_TS_SHAPE_RE = re.compile(r"^\d+(?::\d+)+$")
_T_PARAM_RE = re.compile(r"^(-?\d+)s?$")
_PLACEHOLDER_TOKEN_RE = re.compile(r"(?:<VID>|<S>|VIDEO_ID|\bTBD\b)", re.IGNORECASE)
_BARE_YT_PLACEHOLDER_RE = re.compile(
    r"https?://(?:www\.|m\.)?(?:youtu\.be|youtube\.com)/\S*(?:<VID>|<S>|VIDEO_ID|\bTBD\b)",
    re.IGNORECASE,
)


def _extract_yt_target(url: str) -> tuple[str | None, int | None, bool, bool]:
    """Return (target_video_id, t_seconds_or_None, is_valid_youtube_watch_or_short_url, has_t_param)."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return None, None, False, False

    qs = parse_qs(parts.query, keep_blank_values=True)
    has_t_param = "t" in qs

    if parts.scheme.lower() != "https":
        return None, None, False, has_t_param
    host = (parts.hostname or "").lower()

    target_vid: str | None = None
    if host in ("youtu.be", "www.youtu.be"):
        seg = parts.path.strip("/")
        if seg and "/" not in seg:
            target_vid = seg
    elif host in ("youtube.com", "www.youtube.com", "m.youtube.com") and parts.path == "/watch":
        v_vals = qs.get("v") or []
        if v_vals and v_vals[0].strip():
            target_vid = v_vals[0].strip()

    if target_vid is None:
        return None, None, False, has_t_param

    t_vals = qs.get("t") or []
    t_seconds: int | None = None
    if t_vals:
        m_t = _T_PARAM_RE.match(t_vals[0].strip())
        if m_t:
            t_seconds = int(m_t.group(1))
        else:
            return target_vid, None, False, has_t_param

    return target_vid, t_seconds, True, has_t_param


def verify_deep_nav_markdown(
    markdown_text: str,
    *,
    video_id: str,
    duration_seconds: int,
) -> tuple[bool, list[str]]:
    """Validate Step-2 Deep-Nav YouTube jump links, timestamp labels, bounds, and chapter order."""
    errors: list[str] = []
    expected_vid = (video_id or "").strip()
    if not expected_vid:
        return False, ["missing expected video_id for verification"]
    if not isinstance(markdown_text, str) or not markdown_text.strip():
        return False, ["empty markdown draft"]

    all_ts_links: list[tuple[int, str, int | None, bool]] = []
    heading_ts_links: list[tuple[int, str, int | None, bool]] = []

    in_fence = False
    fence_marker = ""

    for lineno, line in enumerate(markdown_text.splitlines(), start=1):
        m_fence = _FENCE_RE.match(line)
        if m_fence:
            marker = m_fence.group(1)
            if not in_fence:
                in_fence = True
                fence_marker = marker
            elif marker == fence_marker:
                in_fence = False
                fence_marker = ""
            continue
        if in_fence:
            continue

        if _BARE_YT_PLACEHOLDER_RE.search(line):
            errors.append(f"line {lineno}: placeholder token found in YouTube URL")

        m_head = _HEADING_RE.match(line)
        heading_level = len(m_head.group(1)) if m_head else 0

        for m_link in _MD_LINK_RE.finditer(line):
            label = m_link.group(1).strip()
            url = m_link.group(2).strip()
            is_ts_label = bool(_TS_SHAPE_RE.match(label))

            has_placeholder = bool(_PLACEHOLDER_TOKEN_RE.search(url))
            target_vid, t_sec, yt_ok, has_t_param = _extract_yt_target(url)

            if is_ts_label:
                link_valid = True
                if has_placeholder:
                    errors.append(f"line {lineno}: placeholder token in jump link URL {url!r}")
                    link_valid = False

                label_sec = parse_timestamp(label)
                if label_sec is None:
                    errors.append(f"line {lineno}: invalid timestamp label [{label}]")
                    link_valid = False

                if not yt_ok or target_vid is None:
                    errors.append(
                        f"line {lineno}: invalid YouTube jump URL {url!r} "
                        f"(expected https://youtu.be/{expected_vid}?t=<S> or https://www.youtube.com/watch?v={expected_vid}&t=<S>s)"
                    )
                    link_valid = False
                else:
                    if target_vid != expected_vid:
                        errors.append(
                            f"line {lineno}: jump link targets wrong video_id {target_vid!r} (expected {expected_vid!r})"
                        )
                        link_valid = False
                    if t_sec is None:
                        errors.append(f"line {lineno}: jump link missing integer 't=' parameter in {url!r}")
                        link_valid = False
                    else:
                        if label_sec is not None and label_sec != t_sec:
                            errors.append(
                                f"line {lineno}: timestamp drift — label [{label}] is {label_sec}s but URL has t={t_sec}s"
                            )
                            link_valid = False
                        if t_sec < 0:
                            errors.append(f"line {lineno}: negative timestamp t={t_sec}s is out of bounds")
                            link_valid = False
                        elif duration_seconds > 0 and t_sec >= duration_seconds:
                            errors.append(
                                f"line {lineno}: timestamp t={t_sec}s is out of bounds (>= duration_seconds {duration_seconds})"
                            )
                            link_valid = False

                rec = (lineno, label, t_sec, link_valid)
                all_ts_links.append(rec)
                if heading_level >= 2:
                    heading_ts_links.append(rec)
                continue

            # Non-timestamp YouTube links (e.g. main title link or inline ?t= link)
            lower_url = url.lower()
            if "youtu.be/" in lower_url or "youtube.com/" in lower_url:
                if has_placeholder:
                    errors.append(f"line {lineno}: placeholder token in YouTube URL {url!r}")
                elif heading_level == 1 and (not yt_ok or target_vid != expected_vid):
                    errors.append(
                        f"line {lineno}: title link targets invalid or wrong YouTube video {url!r} (expected {expected_vid!r})"
                    )
                elif has_t_param:
                    if not yt_ok or target_vid is None or t_sec is None:
                        errors.append(
                            f"line {lineno}: invalid YouTube jump URL or 't=' timestamp parameter in {url!r}"
                        )
                    else:
                        if target_vid != expected_vid:
                            errors.append(
                                f"line {lineno}: YouTube link targets wrong video_id {target_vid!r} (expected {expected_vid!r})"
                            )
                        if t_sec < 0:
                            errors.append(f"line {lineno}: negative timestamp t={t_sec}s is out of bounds")
                        elif duration_seconds > 0 and t_sec >= duration_seconds:
                            errors.append(
                                f"line {lineno}: timestamp t={t_sec}s is out of bounds (>= duration_seconds {duration_seconds})"
                            )

    chapter_links = heading_ts_links if heading_ts_links else all_ts_links
    prev_sec: int | None = None
    prev_lineno: int | None = None
    valid_chapter_count = 0

    for lineno, label, t_sec, is_valid in chapter_links:
        if is_valid:
            valid_chapter_count += 1
        if t_sec is None:
            continue
        if prev_sec is not None and t_sec <= prev_sec:
            errors.append(
                f"line {lineno}: non-monotonic chapter order — [{label}] ({t_sec}s) must be strictly greater than "
                f"previous chapter ({prev_sec}s at line {prev_lineno})"
            )
        prev_sec = t_sec
        prev_lineno = lineno

    if valid_chapter_count < 3:
        errors.append(f"expected at least 3 valid chapter jump links, found {valid_chapter_count}")

    return len(errors) == 0, errors
