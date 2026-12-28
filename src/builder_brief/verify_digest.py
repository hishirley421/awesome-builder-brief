"""Zero-token deterministic Layer-3 validators and draft sanitizers for Builder Brief digests."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qs, urlsplit

from builder_brief.io_utils import url_key
from builder_brief.youtube_transcript import parse_timestamp

_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_HEADING_RE = re.compile(r"^\s*(#{1,6})\s+(.+)$")
_MD_LINK_RE = re.compile(r"(?<!!)\[([^\]]*)\]\(((?:[^()\s]+|\([^()\s]*\))+)(?:\s+[\"'][^\"']*[\"'])?\)")
_BARE_URL_RE = re.compile(r"https?://[^\s<>()\[\]\"'`]+")
_INLINE_CODE_RE = re.compile(r"`[^`]*`")
_TS_SHAPE_RE = re.compile(r"^\d+(?::\d+)+$")
_T_PARAM_RE = re.compile(r"^(-?\d+)s?$")
_PLACEHOLDER_TOKEN_RE = re.compile(r"(?:<VID>|<S>|VIDEO_ID|\bTBD\b)", re.IGNORECASE)
_BARE_YT_PLACEHOLDER_RE = re.compile(
    r"https?://(?:www\.|m\.)?(?:youtu\.be|youtube\.com)/\S*(?:<VID>|<S>|VIDEO_ID|\bTBD\b)",
    re.IGNORECASE,
)

_OUTER_FENCE_START_RE = re.compile(r"^\s*(```|~~~)[A-Za-z0-9_-]*\s*$")
_H1_RE = re.compile(r"^#\s+\S")
_TABLE_DATA_ROW_RE = re.compile(r"^\|\s*\d+\s*\|")
_ISO_DATE_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")

_FORBIDDEN_HTML_TAG_RE = re.compile(
    r"<(?:/?(?:b|a|br|i|code|span)\b[^>]*)>",
    re.IGNORECASE,
)
_FORBIDDEN_HTML_ENTITY_RE = re.compile(
    r"(?:&nbsp;|&#8209;|&#8288;|&#160;)",
    re.IGNORECASE,
)
_HN_SCORE_LEAK_RE = re.compile(
    r"(?:(?<!percentage\s)(?<!basis\s)\b\d+(?:,\d+)*\s+(?:points|comments)\b|\d+(?:,\d+)*\s*条评论)",
    re.IGNORECASE,
)
_CREATOR_METRIC_LEAK_RE = re.compile(
    r"(?:\b\d+(?:[.,]\d+)?\s*[kKmMbB]?\s*(?:views|likes)\b|"
    r"\d+(?:[.,]\d+)?\s*[kKmM万]?\s*(?:次观看|次播放|次浏览|点赞|个赞))",
    re.IGNORECASE,
)
_AI_CLICHE_EN_RE = re.compile(
    r"\b(?:paradigm shift|game-?changer|delve into|deep dive into|revolutionize|"
    r"it'?s worth noting|this marks|this signals|in a rapidly evolving|a testament to)\b",
    re.IGNORECASE,
)
_AI_CLICHE_ZH_RE = re.compile(
    r"(?:值得注意的是|坦诚复盘|最有反差的一点|强人工掌舵|范式转移|毫无疑问|"
    r"说白了|讲真|直接起飞|你品|令人振奋|赋能)"
)
_CHAT_CTA_RE = re.compile(
    r"(?:回复任意编号|Reply with any number|Reply with #\s*\d|/socratic-tutor)",
    re.IGNORECASE,
)
_STANDALONE_META_RE = re.compile(r"^\s*(?:\([^)\n]+\)|（[^）\n]+）)\s*$")

_PAYLOAD_URL_FIELDS = (
    "url",
    "items",
    "episodes",
    "github",
    "hacker_news",
    "deep_dive_index",
    "x",
    "gh_hn",
    "podcast",
    "blog",
    "context_text",
    "content",
    "description",
    "transcript",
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


def _strip_outer_markdown_fence(text: str) -> str:
    lines = text.strip().splitlines()
    if len(lines) < 2:
        return text.strip()
    m_open = _OUTER_FENCE_START_RE.match(lines[0])
    if m_open and lines[-1].strip() == m_open.group(1):
        return "\n".join(lines[1:-1]).strip()
    # Also handle preamble prose immediately before an outer ```markdown ... ``` block
    closing = lines[-1].strip()
    if closing in ("```", "~~~"):
        for idx, line in enumerate(lines[:-1]):
            m_mid = _OUTER_FENCE_START_RE.match(line)
            if m_mid and m_mid.group(1) == closing:
                prefix = "\n".join(lines[:idx]).strip()
                if prefix and not _H1_RE.search(prefix):
                    return "\n".join(lines[idx + 1 : -1]).strip()
                break
    return text.strip()


def _trim_preamble_before_h1(text: str) -> str:
    lines = text.splitlines()
    in_fence = False
    fence_marker = ""
    for idx, line in enumerate(lines):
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
        if not in_fence and _H1_RE.match(line.lstrip()):
            return "\n".join(lines[idx:]).strip()
    return text.strip()


def _sanitize_overview_table_row(line: str) -> str:
    parts = re.split(r"(?<!\\)\|", line.strip())
    if len(parts) < 5:
        return line
    cells = [c.strip() for c in parts[1:-1]]
    if len(cells) < 3:
        return line
    title_idx = next(
        (i for i, c in enumerate(cells) if _MD_LINK_RE.search(c)),
        2 if len(cells) >= 3 else -1,
    )
    new_cells: list[str] = []
    for idx, cell in enumerate(cells):
        if idx == 0 or idx == title_idx:
            new_cells.append(cell)
            continue
        updated = _ISO_DATE_RE.sub("\\1\u2011\\2\u2011\\3", cell)
        updated = re.sub(r" +", "\u00a0", updated)
        new_cells.append(updated)
    return "| " + " | ".join(new_cells) + " |"


def sanitize_draft_markdown(kind: str, markdown: str) -> str:
    """Strip outer fences/preamble and enforce non-breaking table cells across overview tables."""
    if not isinstance(markdown, str) or not markdown.strip():
        return ""
    norm = markdown.replace("\r\n", "\n").replace("\r", "\n")
    had_trailing_nl = norm.endswith("\n")
    text = _strip_outer_markdown_fence(norm)
    text = _trim_preamble_before_h1(text)
    text = _strip_outer_markdown_fence(text)

    kind_norm = (kind or "").strip().lower()
    if kind_norm in ("blog", "podcast-week", "morning"):
        out_lines: list[str] = []
        in_fence = False
        fence_marker = ""
        for line in text.splitlines():
            m_fence = _FENCE_RE.match(line)
            if m_fence:
                marker = m_fence.group(1)
                if not in_fence:
                    in_fence = True
                    fence_marker = marker
                elif marker == fence_marker:
                    in_fence = False
                    fence_marker = ""
                out_lines.append(line)
                continue
            if not in_fence and _TABLE_DATA_ROW_RE.match(line.strip()):
                out_lines.append(_sanitize_overview_table_row(line))
            else:
                out_lines.append(line)
        result = "\n".join(out_lines).strip()
    else:
        result = text.strip()

    if had_trailing_nl and result:
        return result + "\n"
    return result


def _clean_url_token(raw_url: str) -> str:
    return raw_url.strip().strip("<>").rstrip(".,;:!?\"'")


def _collect_urls_from_value(value: Any, out: set[str]) -> None:
    if isinstance(value, str):
        for _lbl, target in _MD_LINK_RE.findall(value):
            uk = url_key(_clean_url_token(target))
            if uk:
                out.add(uk)
        for bare in _BARE_URL_RE.findall(value):
            uk = url_key(_clean_url_token(bare))
            if uk:
                out.add(uk)
    elif isinstance(value, list):
        for item in value:
            _collect_urls_from_value(item, out)
    elif isinstance(value, dict):
        for k, v in value.items():
            if k in ("prompts", "config"):
                continue
            _collect_urls_from_value(v, out)


def extract_allowed_url_keys(payload: dict[str, Any] | None) -> set[str]:
    """Extract canonicalized allowed URL keys from payload items, episodes, github, hn, index, and context."""
    if not isinstance(payload, dict):
        return set()
    allowed: set[str] = set()
    for field in _PAYLOAD_URL_FIELDS:
        if field in payload:
            _collect_urls_from_value(payload[field], allowed)
    return allowed


def verify_digest_markdown(
    kind: str,
    markdown: str,
    payload: dict[str, Any],
    *,
    check_urls: bool = True,
) -> tuple[bool, list[str]]:
    """Generalized zero-token Layer-3 verifier across all digest modes."""
    if not isinstance(markdown, str) or not markdown.strip():
        return False, ["empty markdown draft"]

    eff_kind = (kind or str((payload or {}).get("kind") or "")).strip().lower()
    errors: list[str] = []

    if eff_kind == "yt":
        yt_ok, yt_errs = verify_deep_nav_markdown(
            markdown,
            video_id=str((payload or {}).get("video_id") or ""),
            duration_seconds=int((payload or {}).get("duration_seconds") or 0),
        )
        if not yt_ok:
            errors.extend(yt_errs)

    allowed_urls = extract_allowed_url_keys(payload) if (check_urls and eff_kind != "yt") else set()
    lines = markdown.splitlines()
    non_fence_lines: list[tuple[int, str]] = []
    in_fence = False
    fence_marker = ""

    for lineno, line in enumerate(lines, start=1):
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

        non_fence_lines.append((lineno, line))
        prose_only = _INLINE_CODE_RE.sub(" ", line)

        m_html = _FORBIDDEN_HTML_TAG_RE.search(prose_only)
        if m_html:
            errors.append(f"line {lineno}: forbidden raw HTML tag {m_html.group(0)!r}")

        m_ent = _FORBIDDEN_HTML_ENTITY_RE.search(prose_only)
        if m_ent:
            errors.append(f"line {lineno}: forbidden HTML entity {m_ent.group(0)!r}")

        m_hn = _HN_SCORE_LEAK_RE.search(prose_only)
        if m_hn:
            errors.append(f"line {lineno}: raw HN points/comments leak {m_hn.group(0)!r}")

        m_cr = _CREATOR_METRIC_LEAK_RE.search(prose_only)
        if m_cr:
            errors.append(f"line {lineno}: creator analytics metric leak {m_cr.group(0)!r}")

        m_cliche_en = _AI_CLICHE_EN_RE.search(prose_only)
        if m_cliche_en:
            errors.append(f"line {lineno}: AI cliché phrase {m_cliche_en.group(0)!r}")

        m_cliche_zh = _AI_CLICHE_ZH_RE.search(prose_only)
        if m_cliche_zh:
            errors.append(f"line {lineno}: AI cliché phrase {m_cliche_zh.group(0)!r}")

        m_cta = _CHAT_CTA_RE.search(prose_only)
        if m_cta:
            errors.append(f"line {lineno}: embedded chat CTA {m_cta.group(0)!r}")

        if check_urls and eff_kind != "yt":
            seen_on_line: list[str] = []
            for _lbl, raw_target in _MD_LINK_RE.findall(line):
                seen_on_line.append(_clean_url_token(raw_target))
            line_no_links = _MD_LINK_RE.sub(" ", prose_only)
            for bare_target in _BARE_URL_RE.findall(line_no_links):
                seen_on_line.append(_clean_url_token(bare_target))

            for raw_u in seen_on_line:
                if _PLACEHOLDER_TOKEN_RE.search(raw_u):
                    errors.append(f"line {lineno}: placeholder token in URL {raw_u!r}")
                    continue
                if raw_u.lower().startswith(("http://", "https://")):
                    uk = url_key(raw_u)
                    if not uk or uk not in allowed_urls:
                        errors.append(f"line {lineno}: unverified URL not present in payload: {raw_u!r}")

    for idx, (lineno, line) in enumerate(non_fence_lines):
        if re.match(r"^\s*###\s+", line):
            for next_lineno, next_line in non_fence_lines[idx + 1 :]:
                stripped_next = next_line.strip()
                if not stripped_next:
                    continue
                if re.match(r"^\s*#{1,6}\s+", stripped_next):
                    break
                if _STANDALONE_META_RE.match(stripped_next):
                    errors.append(
                        f"line {next_lineno}: standalone metadata line {stripped_next!r} below heading must be inline"
                    )
                break

    return len(errors) == 0, errors
