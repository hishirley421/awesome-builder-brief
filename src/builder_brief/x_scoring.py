"""Discussion heat scoring, 4-stage quality funnel, and breadth-first builder diversity selection."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlsplit

from builder_brief.io_utils import url_key

DEFAULT_PER_ACCOUNT_CAP = 2
DEFAULT_CROSS_AUTHOR_TARGET_CAP = 2
DEFAULT_MAX_CONTEXT_TWEETS = 40

_QUOTE_BLOCK_SPLIT_RE = re.compile(r"\s*\[(?:Quoted|引用)\s+")
_URL_STRIP_RE = re.compile(r"https?://\S+")
_MENTION_STRIP_RE = re.compile(r"(?:^|\s)\.?@[A-Za-z0-9_]+")
_ALNUM_CJK_RE = re.compile(r"[A-Za-z0-9\u4e00-\u9fff]+")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_WORD_RE = re.compile(r"[A-Za-z0-9_]+")
_REACTION_QT_RE = re.compile(
    r"^(?:agree|agreed|this is (?:incredible|amazing|huge|wild|insane|great|awesome|cool|true|so good)|"
    r"cool|nice|wow|wild|huge|true|exactly|indeed|based|interesting|congrats|congratulations|"
    r"100%|same|yep|yes|lol|lmao|great thread|must read|worth reading|check this out|"
    r"very cool|love this|so true|big if true|spot on|well said)[!.,\s:)\U00010000-\U0010ffff]*$",
    re.IGNORECASE,
)


def _parse_datetime(raw: str) -> datetime | None:
    """Parse ISO-8601 or Twitter RFC2822 timestamp string into UTC-aware datetime."""
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        pass
    try:
        dt = parsedate_to_datetime(raw)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _row_handle(row: dict[str, Any]) -> str:
    return str(row.get("author_handle") or row.get("handle") or "").lstrip("@").strip()


def _row_name(row: dict[str, Any]) -> str:
    return str(row.get("author_name") or row.get("name") or _row_handle(row)).strip()


def _row_created_at(row: dict[str, Any]) -> str:
    return str(row.get("created_at") or row.get("createdAt") or "").strip()


def _row_qt_url(row: dict[str, Any]) -> str:
    qt = row.get("quoted_tweet")
    if isinstance(qt, dict) and qt.get("url"):
        return str(qt["url"]).strip()
    return str(row.get("qt_url") or "").strip()


def _is_quote_row(row: dict[str, Any]) -> bool:
    return bool(row.get("quoted_tweet") or row.get("isQuote") or row.get("is_quote") or row.get("qt_url"))


def _row_heat(row: dict[str, Any]) -> int:
    if row.get("heat_score") is not None:
        return int(row["heat_score"])
    return calc_discussion_heat(row)


def _discussion_rank(row: dict[str, Any]) -> tuple[int, int]:
    return (-_row_heat(row), -int(row.get("likes") or 0))


def calc_discussion_heat(row: dict[str, Any]) -> int:
    """Compute HN-style discussion heat score with 0.25x penalty for ICYMI/repeat external posts."""
    likes = int(row.get("likes") or 0)
    replies = int(row.get("replies") or 0)
    retweets = int(row.get("retweets") or 0)
    quotes = int(row.get("quotes") or 0)
    score = likes + replies * 12 + retweets * 3 + quotes * 8
    if row.get("has_article"):
        score += 180
    if row.get("is_repeat_ext") or row.get("is_icymi"):
        score = int(score * 0.25)
    return score


def _strip_own_tweet_text(text: str) -> str:
    """Remove appended quote block, URLs, and @mentions to measure author-written substance."""
    own = _QUOTE_BLOCK_SPLIT_RE.split(text or "", maxsplit=1)[0]
    own = _URL_STRIP_RE.sub(" ", own)
    own = _MENTION_STRIP_RE.sub(" ", own)
    return re.sub(r"\s+", " ", own).strip()


def _is_low_signal_tweet(row: dict[str, Any]) -> bool:
    """Stage 1 filter: drop empty reaction QTs and short low-engagement chatter."""
    if row.get("has_article") or row.get("ext_urls") or row.get("thread_parts"):
        return False
    own = _strip_own_tweet_text(str(row.get("text") or ""))
    cjk_cnt = len(_CJK_RE.findall(own))
    alnum_cjk_len = sum(len(m) for m in _ALNUM_CJK_RE.findall(own))
    wc = cjk_cnt + len(_WORD_RE.findall(own))
    likes = int(row.get("likes") or 0)
    replies = int(row.get("replies") or 0)

    if _is_quote_row(row):
        if cjk_cnt < 6 and alnum_cjk_len < 12 and likes < 500 and replies < 40:
            return True
        if _REACTION_QT_RE.match(own) and likes < 300 and replies < 30:
            return True
        return False

    if cjk_cnt >= 12:
        return False
    return (alnum_cjk_len < 30 or wc < 6) and likes < 1500 and replies < 100


def _is_specific_ext_url(url: str) -> bool:
    """True when URL points to a specific path/query rather than a bare domain homepage."""
    try:
        parts = urlsplit((url or "").strip())
    except Exception:
        return False
    return len((parts.path or "").strip("/")) >= 4 or bool(parts.query)


def apply_quality_funnel(
    raw_rows: list[dict[str, Any]],
    *,
    per_account_cap: int = DEFAULT_PER_ACCOUNT_CAP,
    cross_author_target_cap: int = DEFAULT_CROSS_AUTHOR_TARGET_CAP,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Run the 4-stage low-noise and diversity funnel over candidate tweet rows."""
    cap = max(1, int(per_account_cap))
    cross_cap = int(cross_author_target_cap)

    stage1: list[dict[str, Any]] = []
    dropped_low_signal = 0
    for row in raw_rows:
        if _is_low_signal_tweet(row):
            dropped_low_signal += 1
        else:
            stage1.append(row)

    stage1.sort(key=_discussion_rank)

    author_seen: dict[str, set[str]] = {}
    global_target_authors: dict[str, set[str]] = {}
    stage2: list[dict[str, Any]] = []
    dropped_cluster = 0
    for row in stage1:
        handle_l = _row_handle(row).lower()
        my_uk = url_key(str(row.get("url") or ""))
        qt_uk = url_key(_row_qt_url(row))
        a_keys: set[str] = set()
        shared_keys: set[str] = set()
        if my_uk:
            a_keys.add(f"self:{my_uk}")
        if qt_uk:
            a_keys.add(f"qt:{qt_uk}")
            shared_keys.add(f"qt:{qt_uk}")
            if handle_l and f"/{handle_l}/status/" in qt_uk.lower():
                a_keys.add(f"self:{qt_uk}")
        for eu in row.get("ext_urls") or []:
            e_uk = url_key(str(eu))
            if e_uk and _is_specific_ext_url(e_uk):
                a_keys.add(f"ext:{e_uk}")
                shared_keys.add(f"ext:{e_uk}")

        seen_a = author_seen.setdefault(handle_l, set())
        if not row.get("has_article"):
            if a_keys & seen_a:
                dropped_cluster += 1
                continue
            if cross_cap > 0 and any(
                len(global_target_authors.get(tk, set()) - {handle_l}) >= cross_cap
                for tk in shared_keys
            ):
                dropped_cluster += 1
                continue

        seen_a.update(a_keys)
        for tk in shared_keys:
            global_target_authors.setdefault(tk, set()).add(handle_l)
        stage2.append(row)

    by_author_cnt: dict[str, int] = {}
    kept: list[dict[str, Any]] = []
    dropped_cap = 0
    for row in stage2:
        handle_l = _row_handle(row).lower()
        cnt = by_author_cnt.get(handle_l, 0)
        if cnt >= cap:
            dropped_cap += 1
            continue
        by_author_cnt[handle_l] = cnt + 1
        kept.append(row)

    return kept, {
        "dropped_low_signal": dropped_low_signal,
        "dropped_cluster": dropped_cluster,
        "dropped_cap": dropped_cap,
    }


def select_diverse_context_rows(rows: list[dict[str, Any]], *, limit: int = DEFAULT_MAX_CONTEXT_TWEETS) -> list[dict[str, Any]]:
    """Select up to `limit` rows breadth-first: 1 non-stale post per builder first, then fill."""
    max_n = max(0, int(limit))
    if max_n <= 0:
        return []
    if len(rows) <= max_n:
        return sorted(rows, key=_discussion_rank)

    ranked = sorted(enumerate(rows), key=lambda pair: _discussion_rank(pair[1]))
    picked_indices: set[int] = set()
    picked: list[dict[str, Any]] = []
    seen_handles: set[str] = set()

    for idx, row in ranked:
        if row.get("is_repeat_ext") or row.get("is_icymi"):
            continue
        hl = _row_handle(row).lower()
        if hl and hl in seen_handles:
            continue
        if hl:
            seen_handles.add(hl)
        picked.append(row)
        picked_indices.add(idx)
        if len(picked) >= max_n:
            break

    for include_stale in (False, True):
        if len(picked) >= max_n:
            break
        for idx, row in ranked:
            if idx in picked_indices:
                continue
            if not include_stale and (row.get("is_repeat_ext") or row.get("is_icymi")):
                continue
            picked.append(row)
            picked_indices.add(idx)
            if len(picked) >= max_n:
                break

    picked.sort(key=_discussion_rank)
    return picked
