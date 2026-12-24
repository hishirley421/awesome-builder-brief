"""X List fetcher, 4-stage HN-style discussion funnel, enrichment, context formatting, and post-draft state."""

from __future__ import annotations

import json
import re
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import requests

from builder_brief.io_utils import (
    DEFAULT_LOCAL_RETENTION_DAYS,
    atomic_json_update,
    atomic_write_text,
    fetch_public_article_text,
    get_thread_session,
    parallel_map,
    prune_local_digests,
    resolve_tz,
    tz_now,
    url_key,
)
from builder_brief.x_content import (
    expand_tweet_text,
    extract_article_text,
    extract_ext_urls,
    extract_quoted_tweet_info,
    extract_tweet_raw_text,
    extract_url_pairs,
    format_tweet_text,
    has_complete_article_body,
    has_x_article,
    looks_like_thread_start,
    looks_truncated_tweet,
)
from builder_brief.x_providers import (
    TWITTERAPI_IO_BASE as TWITTERAPI_IO_BASE,
    fetch_socialdata_article,
    fetch_socialdata_comments,
    fetch_socialdata_list_page,
    fetch_socialdata_thread,
    fetch_socialdata_tweet_by_id,
    fetch_x_v2_conversation_tweets,
    fetch_x_v2_list_page,
    format_http_error,
    provider_backend_label,
    redact_secret_values,
    resolve_x_credentials,
)

_TWITTERAPI_RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
_X_ARTICLE_ID_RE = re.compile(r"/i/article/(\d+)", re.IGNORECASE)

DEFAULT_LIST_SCAN_LIMIT = 500
WEEKLY_LIST_SCAN_LIMIT = 1500
WEEKLY_WINDOW_THRESHOLD_H = 72
DEFAULT_PER_ACCOUNT_CAP = 2
DEFAULT_CROSS_AUTHOR_TARGET_CAP = 2
DEFAULT_MAX_CONTEXT_TWEETS = 40
DEFAULT_ARTICLE_MAX_CHARS = 50000
DEFAULT_ARTICLE_FETCH_LIMIT = 12
DEFAULT_EXT_BLOG_MAX_CHARS = 6000
DEFAULT_EXT_BLOG_FETCH_LIMIT = 10
DEFAULT_SELF_THREAD_MAX_TWEETS = 15
DEFAULT_THREAD_FETCH_LIMIT = 12
DEFAULT_REPLY_FETCH_LIMIT = 16
DEFAULT_REPLY_MIN_REPLIES = 5
DEFAULT_MAX_REPLIES_PER_POST = 5
DEFAULT_REPLY_TEXT_MAX_CHARS = 800
MAX_AUTHOR_SELF_REPLIES = 1

SENT_URLS_KEEP_DAYS = 7
RECENT_HEADLINES_KEEP_DAYS = 5

_ICYMI_RE = re.compile(
    r"\b(?:icymi|in case you missed it|resurfacing|reposting|bumping this)\b",
    re.IGNORECASE,
)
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

_MD_LINK_RE = re.compile(r"(?<!!)\[([^\]]*)\]\(([^)\s]+)(?:\s+[\"'][^\"']*[\"'])?\)")
_HTML_HREF_RE = re.compile(r'href\s*=\s*["\'](https?://[^"\']+)["\']', re.IGNORECASE)
_BARE_URL_RE = re.compile(r"https?://[^\s<>()\[\]\"'`]+")
_HEADING_RE = re.compile(r"^(#{2,3})\s+(.+?)\s*$")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")

_BOILERPLATE_HEADINGS = frozenset(
    {
        "30-second scan",
        "30 second scan",
        "30秒速览",
        "quick radar",
        "radar",
        "快讯雷达",
        "sources",
        "references",
        "links",
        "来源",
        "参考链接",
        "参考来源",
        "deep debates",
        "deep discussions",
        "core discussions",
        "深度讨论",
        "核心讨论",
        "tldr",
        "summary",
    }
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


def _parse_list_id(raw: str | int) -> str:
    """Extract numeric X List ID from raw digits or an x.com/i/lists/<id> URL."""
    val = str(raw or "").strip()
    if val.isdigit():
        return val
    match = re.search(r"/lists/(\d+)", val)
    if match:
        return match.group(1)
    raise ValueError(f"Invalid X list ID: {raw!r}")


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


def _twitterapi_get(
    path: str,
    *,
    params: dict[str, Any],
    api_key: str,
    timeout: int = 25,
    max_attempts: int = 4,
) -> requests.Response:
    """Execute a bounded retry GET request to twitterapi.io using per-call X-API-Key header."""
    url = f"{TWITTERAPI_IO_BASE}{path}"
    headers = {"X-API-Key": api_key}
    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            resp = get_thread_session().get(
                url,
                params=params,
                headers=headers,
                timeout=timeout,
            )
            if resp.status_code in _TWITTERAPI_RETRY_STATUSES and attempt < max_attempts:
                delay = 2 * (2 ** (attempt - 1))
                print(
                    f"[WARN] twitterapi.io HTTP {resp.status_code} (attempt {attempt}/{max_attempts}); retrying in {delay}s",
                    file=sys.stderr,
                )
                time.sleep(delay)
                continue
            return resp
        except requests.RequestException as exc:
            last_exc = exc
            if attempt < max_attempts:
                delay = 2 * (2 ** (attempt - 1))
                print(
                    f"[WARN] twitterapi.io network error (attempt {attempt}/{max_attempts}): "
                    f"{redact_secret_values(str(exc), api_key)}; retrying in {delay}s",
                    file=sys.stderr,
                )
                time.sleep(delay)
                continue
            raise
    if last_exc is not None:
        raise last_exc
    raise RuntimeError("twitterapi.io request failed")


def _clip_article_text(text: str, *, limit: int = DEFAULT_ARTICLE_MAX_CHARS) -> tuple[str, int, bool]:
    """Clip X Article body when limit > 0, returning (text, total_chars, was_truncated)."""
    raw = (text or "").strip()
    total = len(raw)
    eff_limit = int(limit)
    if eff_limit > 0 and total > eff_limit:
        return raw[:eff_limit], total, True
    return raw, total, False


def _fetch_tweets_by_ids(tweet_ids: list[str], api_key: str) -> dict[str, dict[str, Any]]:
    """Batch-hydrate truncated Note Tweets via /twitter/tweets?tweet_ids=... (chunks of 20)."""
    clean_ids = [str(tid).strip() for tid in tweet_ids if str(tid).strip()]
    if not clean_ids:
        return {}
    out: dict[str, dict[str, Any]] = {}
    for start in range(0, len(clean_ids), 20):
        batch = clean_ids[start : start + 20]
        try:
            resp = _twitterapi_get(
                "/twitter/tweets",
                params={"tweet_ids": ",".join(batch)},
                api_key=api_key,
                timeout=20,
                max_attempts=2,
            )
            if resp.status_code >= 400:
                continue
            payload = resp.json()
        except Exception as exc:
            print(
                f"[WARN] Batch tweet hydration failed ({len(batch)} items): {redact_secret_values(str(exc), api_key)}",
                file=sys.stderr,
            )
            continue
        tweets = (
            payload.get("tweets") or payload.get("data") or []
            if isinstance(payload, dict)
            else (payload if isinstance(payload, list) else [])
        )
        for item in tweets:
            if not isinstance(item, dict):
                continue
            tid = str(item.get("id") or "").strip()
            if tid:
                out[tid] = item
    return out


def _chrono_id_sort_key(raw_ts: str, item_id: str) -> tuple[float, int, str]:
    dt = _parse_datetime(raw_ts.strip())
    ts_val = dt.timestamp() if dt is not None else float("inf")
    pid = item_id.strip()
    return (ts_val, int(pid) if pid.isdigit() else 0, pid)


def _merge_row_ext_urls(row: dict[str, Any], new_urls: list[str], *, sent_set: set[str] | None = None) -> None:
    ext_list = row.setdefault("ext_urls", [])
    seen_eu = {url_key(u) for u in ext_list if url_key(u)}
    for eu in new_urls:
        uk = url_key(eu)
        if uk and uk not in seen_eu:
            seen_eu.add(uk)
            ext_list.append(eu)
            if sent_set and uk in sent_set:
                row["is_repeat_ext"] = True


def _merge_thread_parts(
    existing: list[dict[str, Any]],
    incoming: list[dict[str, Any]],
    *,
    root_id: str,
    max_parts: int = DEFAULT_SELF_THREAD_MAX_TWEETS,
) -> list[dict[str, Any]]:
    """Deduplicate and chronologically merge self-thread continuation tweets."""
    cap = max(0, int(max_parts))
    if cap <= 0:
        return []
    root_s = str(root_id).strip()
    by_id: dict[str, dict[str, Any]] = {}
    for part in list(existing or []) + list(incoming or []):
        if not isinstance(part, dict):
            continue
        pid = str(part.get("id") or "").strip()
        txt = str(part.get("text") or "").strip()
        if not pid or pid == root_s or not txt:
            continue
        created_raw = str(part.get("created_at") or part.get("createdAt") or "").strip()
        dt = _parse_datetime(created_raw)
        created_iso = dt.astimezone(timezone.utc).isoformat() if dt is not None else created_raw
        prev = by_id.get(pid)
        if prev is None or len(txt) > len(str(prev.get("text") or "")):
            by_id[pid] = {
                "id": pid,
                "text": txt,
                "url": str(part.get("url") or "").strip(),
                "created_at": created_iso,
                "ext_urls": list(part.get("ext_urls") or []),
            }
    merged = sorted(
        by_id.values(),
        key=lambda p: _chrono_id_sort_key(str(p.get("created_at") or ""), str(p.get("id") or "")),
    )
    return merged[:cap]


def _filter_self_thread_tweets(
    raw_tweets: list[dict[str, Any]],
    tweet_id: str,
    root_handle: str,
    *,
    conversation_id: str | None = None,
    max_parts: int = DEFAULT_SELF_THREAD_MAX_TWEETS,
    seed_chain_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Filter and chronologically stitch same-author continuation tweets from any provider."""
    root_id_s = str(tweet_id).strip()
    expected_conv = str(conversation_id or tweet_id).strip()
    root_handle_l = (root_handle or "").strip().lower()
    if not root_handle_l:
        return []

    same_author_items: list[dict[str, Any]] = []
    for item in raw_tweets:
        if not isinstance(item, dict):
            continue
        rid = str(item.get("id") or "").strip()
        if not rid or rid == root_id_s:
            continue
        author = item.get("author") or {}
        handle = str(author.get("userName") or author.get("username") or "").lstrip("@").strip()
        if handle.lower() != root_handle_l:
            continue
        conv_id = str(item.get("conversationId") or "").strip()
        if conv_id and conv_id not in (root_id_s, expected_conv):
            continue
        reply_to_user = str(item.get("inReplyToUsername") or "").lstrip("@").strip().lower()
        if reply_to_user and reply_to_user != root_handle_l:
            continue
        same_author_items.append(item)

    same_author_items.sort(
        key=lambda t: _chrono_id_sort_key(str(t.get("createdAt") or ""), str(t.get("id") or ""))
    )

    chain_ids: set[str] = {root_id_s} | {str(x).strip() for x in (seed_chain_ids or set()) if str(x).strip()}
    parts: list[dict[str, Any]] = []
    for item in same_author_items:
        rid = str(item.get("id") or "").strip()
        parent_id = str(item.get("inReplyToId") or "").strip()
        if parent_id and parent_id not in chain_ids:
            continue
        txt = format_tweet_text(item).strip()
        if not txt:
            continue
        chain_ids.add(rid)
        author = item.get("author") or {}
        handle = str(author.get("userName") or author.get("username") or root_handle).lstrip("@").strip()
        t_dt = _parse_datetime(str(item.get("createdAt") or ""))
        parts.append(
            {
                "id": rid,
                "text": txt,
                "url": f"https://x.com/{handle}/status/{rid}",
                "created_at": t_dt.astimezone(timezone.utc).isoformat() if t_dt else str(item.get("createdAt") or ""),
                "ext_urls": extract_ext_urls(item),
            }
        )
    return _merge_thread_parts([], parts, root_id=root_id_s, max_parts=max_parts)


def _fetch_author_self_thread(
    tweet_id: str,
    root_handle: str,
    api_key: str,
    *,
    provider: str = "twitterapi_io",
    conversation_id: str | None = None,
    max_parts: int = DEFAULT_SELF_THREAD_MAX_TWEETS,
    seed_chain_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Fetch chronological author self-thread continuation tweets for the active backend."""
    if provider == "socialdata":
        raw_tweets = fetch_socialdata_thread(
            str(tweet_id),
            api_key,
            author_handle=root_handle,
            conversation_id=str(conversation_id or tweet_id),
            session_getter=lambda: get_thread_session(),
        )
    elif provider == "x_api_v2":
        raw_tweets = fetch_x_v2_conversation_tweets(
            str(conversation_id or tweet_id),
            api_key,
            author_handle=root_handle,
            session_getter=lambda: get_thread_session(),
        )
    else:
        resp = _twitterapi_get(
            "/twitter/tweet/thread_context",
            params={"tweetId": str(tweet_id)},
            api_key=api_key,
            timeout=18,
            max_attempts=2,
        )
        if resp.status_code >= 400:
            return []
        payload = resp.json()
        raw_tweets = (
            payload.get("tweets") or payload.get("data") or []
            if isinstance(payload, dict)
            else (payload if isinstance(payload, list) else [])
        )
    return _filter_self_thread_tweets(
        raw_tweets,
        tweet_id,
        root_handle,
        conversation_id=conversation_id,
        max_parts=max_parts,
        seed_chain_ids=seed_chain_ids,
    )


def _select_top_replies(
    candidates: list[dict[str, Any]],
    *,
    max_replies: int = DEFAULT_MAX_REPLIES_PER_POST,
    max_author_replies: int = MAX_AUTHOR_SELF_REPLIES,
) -> list[dict[str, Any]]:
    """Select top replies while strictly capping author self-replies at `max_author_replies`."""
    ranked = sorted(candidates, key=lambda d: (-int(d.get("_score", 0)), -int(d.get("likes", 0))))
    author_reps = [d for d in ranked if d.get("is_author")][:max_author_replies]
    other_reps = [d for d in ranked if not d.get("is_author")]
    picked = author_reps + other_reps[: max(0, max_replies - len(author_reps))]
    picked.sort(key=lambda d: (-int(d.get("_score", 0)), -int(d.get("likes", 0))))
    return [{k: v for k, v in d.items() if k != "_score"} for d in picked[:max_replies]]


def _filter_and_score_replies(
    raw_replies: list[dict[str, Any]],
    tweet_id: str,
    root_handle: str,
    *,
    max_replies: int = DEFAULT_MAX_REPLIES_PER_POST,
    conversation_id: str | None = None,
    exclude_ids: set[str] | None = None,
    apply_cap: bool = True,
) -> list[dict[str, Any]]:
    """Strip ads/mismatched conversations, filter short chatter, and rank replies."""
    cleaned: list[dict[str, Any]] = []
    seen_ids: set[str] = {str(tweet_id)} | {str(x).strip() for x in (exclude_ids or set()) if str(x).strip()}
    expected_conv = str(conversation_id or tweet_id).strip()

    for item in raw_replies:
        if not isinstance(item, dict):
            continue
        rid = str(item.get("id") or "").strip()
        if not rid or rid in seen_ids:
            continue
        # Strictly strip promoted non-reply ads and mismatched conversations injected by Relevance feeds.
        if item.get("isReply") is False:
            continue
        if not item.get("isReply") and not item.get("inReplyToId"):
            continue
        conv_id = str(item.get("conversationId") or "").strip()
        if conv_id and conv_id not in (str(tweet_id), expected_conv):
            continue
        seen_ids.add(rid)

        author = item.get("author") or {}
        handle = str(author.get("userName") or author.get("username") or "").lstrip("@").strip()
        if not handle:
            continue
        txt = expand_tweet_text(
            extract_tweet_raw_text(item),
            extract_url_pairs(item),
        )
        body_no_mentions = re.sub(r"^(?:@[A-Za-z0-9_]+\s+)+", "", txt).strip()
        if len(body_no_mentions) < 20:
            continue

        likes = int(item.get("likeCount") or item.get("favoriteCount") or 0)
        reps = int(item.get("replyCount") or 0)
        is_author_self = handle.lower() == (root_handle or "").lower()
        r_score = likes * 3 + reps * 5 + (60 if is_author_self else 0) + min(len(body_no_mentions), 160) // 4
        cleaned.append(
            {
                "id": rid,
                "author_handle": handle,
                "author_name": str(author.get("name") or handle).strip(),
                "likes": likes,
                "replies": reps,
                "is_author": is_author_self,
                "text": body_no_mentions.replace("\n", " ")[:DEFAULT_REPLY_TEXT_MAX_CHARS],
                "url": f"https://x.com/{handle}/status/{rid}",
                "_score": r_score,
            }
        )

    if apply_cap:
        return _select_top_replies(cleaned, max_replies=max_replies, max_author_replies=MAX_AUTHOR_SELF_REPLIES)
    return cleaned


def _fetch_tweet_top_replies(
    tweet_id: str,
    root_handle: str,
    api_key: str,
    *,
    provider: str = "twitterapi_io",
    max_replies: int = DEFAULT_MAX_REPLIES_PER_POST,
    conversation_id: str | None = None,
    exclude_ids: set[str] | None = None,
    apply_cap: bool = True,
) -> list[dict[str, Any]]:
    """Fetch ad-filtered replies for the active X backend."""
    if provider == "socialdata":
        raw_replies = fetch_socialdata_comments(
            str(tweet_id),
            api_key,
            conversation_id=str(conversation_id or tweet_id),
            session_getter=lambda: get_thread_session(),
        )
    elif provider == "x_api_v2":
        raw_replies = fetch_x_v2_conversation_tweets(
            str(conversation_id or tweet_id),
            api_key,
            author_handle=None,
            session_getter=lambda: get_thread_session(),
        )
    else:
        resp = _twitterapi_get(
            "/twitter/tweet/replies/v2",
            params={"tweetId": str(tweet_id), "queryType": "Relevance"},
            api_key=api_key,
            timeout=18,
            max_attempts=2,
        )
        if resp.status_code >= 400:
            return []
        payload = resp.json()
        raw_replies = (
            payload.get("tweets") or payload.get("replies") or payload.get("data") or []
            if isinstance(payload, dict)
            else []
        )
    return _filter_and_score_replies(
        raw_replies,
        tweet_id,
        root_handle,
        max_replies=max_replies,
        conversation_id=conversation_id,
        exclude_ids=exclude_ids,
        apply_cap=apply_cap,
    )


def _fetch_twitterapi_article(tweet_id: str, api_key: str) -> tuple[str, str]:
    """Fetch complete X Article body via /twitter/article?tweet_id=..."""
    resp = _twitterapi_get(
        "/twitter/article",
        params={"tweet_id": str(tweet_id)},
        api_key=api_key,
        timeout=25,
        max_attempts=3,
    )
    resp.raise_for_status()
    payload = resp.json()
    art = None
    if isinstance(payload, dict):
        for key in ("article", "data"):
            cand = payload.get(key)
            if isinstance(cand, dict) and cand:
                art = cand
                break
        if art is None and any(
            payload.get(k)
            for k in (
                "contents",
                "contentState",
                "content_state",
                "body",
                "blocks",
                "title",
                "fullText",
                "full_text",
                "text",
                "markdown",
            )
        ):
            art = payload
    return extract_article_text(art)


def _pick_diverse_reply_candidates(
    rows: list[dict[str, Any]],
    *,
    limit: int = DEFAULT_REPLY_FETCH_LIMIT,
    min_replies: int = DEFAULT_REPLY_MIN_REPLIES,
) -> list[dict[str, Any]]:
    """Select reply-enrichment candidates breadth-first: max 1 slot per author before 2nd slot."""
    eff_limit = max(0, int(limit))
    eff_min = int(min_replies)
    eligible = [
        r
        for r in rows
        if int(r.get("replies") or 0) >= eff_min and not r.get("is_repeat_ext") and not r.get("is_icymi")
    ]
    picked: list[dict[str, Any]] = []
    picked_ids: set[int] = set()
    author_cnt: dict[str, int] = {}

    for slot_cap in (1, 2):
        for idx, row in enumerate(eligible):
            if idx in picked_ids:
                continue
            ah = _row_handle(row).lower()
            if author_cnt.get(ah, 0) >= slot_cap:
                continue
            author_cnt[ah] = author_cnt.get(ah, 0) + 1
            picked.append(row)
            picked_ids.add(idx)
            if len(picked) >= eff_limit:
                return picked
    return picked


def _extract_article_id_from_tweet(tweet_obj: dict[str, Any]) -> str:
    art_obj = tweet_obj.get("article") if isinstance(tweet_obj.get("article"), dict) else None
    if art_obj and str(art_obj.get("id") or "").strip():
        return str(art_obj["id"]).strip()
    for _, dest in extract_url_pairs(tweet_obj):
        match = _X_ARTICLE_ID_RE.search(dest)
        if match:
            return match.group(1)
    return ""


def _build_tweet_row(
    t: dict[str, Any],
    *,
    t_id: str,
    handle: str,
    author: dict[str, Any],
    t_dt: datetime,
    conv_id: str,
    sent_set: set[str],
    article_max_chars: int,
    provider: str = "twitterapi_io",
) -> dict[str, Any]:
    """Build a pinned-schema X row dictionary from a canonical tweet payload."""
    url = f"https://x.com/{handle}/status/{t_id}"
    has_art = has_x_article(t)
    art_obj = t.get("article") if isinstance(t.get("article"), dict) else None
    art_id = _extract_article_id_from_tweet(t) if has_art else ""
    art_title = str(art_obj.get("title") or "").strip() if art_obj else ""
    art_complete = has_complete_article_body(art_obj)
    _, initial_raw = extract_article_text(art_obj) if art_obj else ("", "")
    inline_ready = bool(art_complete or (provider == "x_api_v2" and initial_raw))
    if inline_ready:
        art_complete = True
    initial_full, initial_total, initial_trunc = (
        _clip_article_text(initial_raw, limit=article_max_chars) if inline_ready else ("", 0, False)
    )

    formatted_text = format_tweet_text(t)
    ext_urls = extract_ext_urls(t)
    qt_info = extract_quoted_tweet_info(t)
    qt_url = qt_info["url"] if qt_info else ""
    is_repeat_ext = any(url_key(u) in sent_set for u in ext_urls) or bool(qt_url and url_key(qt_url) in sent_set)
    is_icymi = bool(_ICYMI_RE.search(formatted_text))
    utc_dt = t_dt.astimezone(timezone.utc)

    row: dict[str, Any] = {
        "id": t_id,
        "url": url,
        "author_handle": handle,
        "author_name": str(author.get("name") or handle).strip(),
        "created_at": utc_dt.isoformat(),
        "created_ts": int(utc_dt.timestamp()),
        "text": formatted_text,
        "heat_score": 0,
        "has_article": has_art,
        "article_title": art_title,
        "article_text": initial_full,
        "article_total_chars": initial_total,
        "article_truncated": initial_trunc,
        "thread_parts": [],
        "quoted_tweet": qt_info,
        "top_replies": [],
        "ext_urls": ext_urls,
        "ext_articles": [],
        "likes": int(t.get("likeCount") or t.get("favoriteCount") or 0),
        "replies": int(t.get("replyCount") or 0),
        "retweets": int(t.get("retweetCount") or 0),
        "quotes": int(t.get("quoteCount") or 0),
        "is_icymi": is_icymi,
        "is_repeat_ext": is_repeat_ext,
        "_conv_id": conv_id,
        "_needs_hydrate": looks_truncated_tweet(t),
        "_article_complete": art_complete,
        "_article_id": art_id,
    }
    row["heat_score"] = calc_discussion_heat(row)
    return row


def _stitch_in_memory_threads(
    by_author: dict[str, list[dict[str, Any]]],
    self_replies_by_conv: dict[str, list[dict[str, Any]]],
    *,
    self_thread_max_tweets: int,
    sent_set: set[str],
) -> None:
    """Stitch same-author self-replies found in the list stream onto their root tweet before caps."""
    root_by_conv: dict[str, dict[str, Any]] = {}
    for handle_rows in by_author.values():
        for row in handle_rows:
            cid = str(row.get("_conv_id") or row.get("id") or "").strip()
            if cid and (cid not in root_by_conv or str(row["id"]) == cid):
                root_by_conv[cid] = row

    for conv_id, self_rows in self_replies_by_conv.items():
        root = root_by_conv.get(conv_id)
        if root is None:
            for sr in self_rows:
                by_author.setdefault(sr["author_handle"], []).append(sr)
            continue

        root_hl = _row_handle(root).lower()
        matching = [sr for sr in self_rows if _row_handle(sr).lower() == root_hl]
        orphans = [sr for sr in self_rows if _row_handle(sr).lower() != root_hl]
        if matching:
            root["thread_parts"] = _merge_thread_parts(
                root.get("thread_parts") or [],
                [
                    {
                        "id": sr["id"],
                        "text": sr["text"],
                        "url": sr["url"],
                        "created_at": sr["created_at"],
                        "ext_urls": sr.get("ext_urls") or [],
                    }
                    for sr in matching
                ],
                root_id=str(root["id"]),
                max_parts=self_thread_max_tweets,
            )
            for sr in matching:
                _merge_row_ext_urls(root, sr.get("ext_urls") or [], sent_set=sent_set)
                if sr.get("is_repeat_ext"):
                    root["is_repeat_ext"] = True
                if sr.get("has_article") and not root.get("has_article"):
                    root["has_article"] = True
                    root["article_title"] = sr.get("article_title") or root.get("article_title", "")
                    if sr.get("article_text"):
                        root["article_text"] = sr["article_text"]
                        root["article_total_chars"] = sr.get("article_total_chars", len(sr["article_text"]))
                        root["article_truncated"] = bool(sr.get("article_truncated"))
                        root["_article_complete"] = bool(sr.get("_article_complete"))
            if any(url_key(u) in sent_set for u in (root.get("ext_urls") or [])):
                root["is_repeat_ext"] = True
            root["heat_score"] = calc_discussion_heat(root)

        for sr in orphans:
            by_author.setdefault(sr["author_handle"], []).append(sr)


def _hydrate_note_tweets(
    rows: list[dict[str, Any]],
    api_key: str,
    *,
    provider: str = "twitterapi_io",
    article_max_chars: int,
    sent_set: set[str],
) -> int:
    """Hydrate truncated Note Tweets for twitterapi.io (batch) or socialdata (per-ID); skipped on x_api_v2."""
    if provider == "x_api_v2":
        return 0
    hydrate_rows = [r for r in rows if r.get("_needs_hydrate")][:30]
    if not hydrate_rows:
        return 0
    if provider == "socialdata":
        hydrated_map: dict[str, dict[str, Any]] = {}
        tids = [str(row["id"]) for row in hydrate_rows]

        def _fetch_one_sd(tid: str) -> tuple[str, dict[str, Any] | None]:
            item = fetch_socialdata_tweet_by_id(
                tid,
                api_key,
                session_getter=lambda: get_thread_session(),
            )
            return tid, item

        def _on_sd_hydrate_err(tid: str, exc: Exception) -> None:
            print(
                f"[WARN] SocialData tweet hydration failed for {tid}: {redact_secret_values(str(exc), api_key)}",
                file=sys.stderr,
            )

        if len(tids) == 1:
            try:
                tid0, item0 = _fetch_one_sd(tids[0])
                if item0:
                    hydrated_map[tid0] = item0
            except Exception as exc:
                _on_sd_hydrate_err(tids[0], exc)
        else:
            results = parallel_map(
                _fetch_one_sd,
                tids,
                max_workers=4,
                total_timeout=30.0,
                default=None,
                on_error=_on_sd_hydrate_err,
            )
            for res in results:
                if res and res[1]:
                    hydrated_map[res[0]] = res[1]
    else:
        hydrated_map = _fetch_tweets_by_ids([str(r["id"]) for r in hydrate_rows], api_key)
    hydrated_count = 0
    for row in hydrate_rows:
        full_obj = hydrated_map.get(str(row["id"]))
        if not full_obj:
            continue
        old_text = str(row.get("text") or "")
        new_text = format_tweet_text(full_obj)
        if new_text and (
            len(new_text) > len(old_text)
            or (old_text.rstrip().endswith(("…", "...")) and not new_text.rstrip().endswith(("…", "...")))
        ):
            row["text"] = new_text
            hydrated_count += 1
        _merge_row_ext_urls(row, extract_ext_urls(full_obj), sent_set=sent_set)
        if row.get("quoted_tweet") is None:
            qt_info = extract_quoted_tweet_info(full_obj)
            if qt_info is not None:
                row["quoted_tweet"] = qt_info
        if has_x_article(full_obj) and not row.get("has_article"):
            row["has_article"] = True
            art_o = full_obj.get("article") if isinstance(full_obj.get("article"), dict) else None
            if art_o:
                row["article_title"] = str(art_o.get("title") or "").strip() or row.get("article_title", "")
                if has_complete_article_body(art_o):
                    _, body_raw = extract_article_text(art_o)
                    clipped, total_c, is_trunc = _clip_article_text(body_raw, limit=article_max_chars)
                    row["article_text"] = clipped
                    row["article_total_chars"] = total_c
                    row["article_truncated"] = is_trunc
                    row["_article_complete"] = True
                if not row.get("_article_id"):
                    row["_article_id"] = _extract_article_id_from_tweet(full_obj)
        row["heat_score"] = calc_discussion_heat(row)
    return hydrated_count


def _enrich_rows_concurrently(
    rows: list[dict[str, Any]],
    api_key: str,
    *,
    provider: str = "twitterapi_io",
    article_max_chars: int,
    ext_blog_max_chars: int,
    article_fetch_limit: int,
    thread_fetch_limit: int,
    self_thread_max_tweets: int,
    reply_fetch_limit: int,
    reply_min_replies: int,
    ext_blog_fetch_limit: int,
) -> tuple[int, int]:
    """Run 4-way concurrent enrichment: X Articles, self-threads, replies, external blogs."""
    article_rows = (
        []
        if provider == "x_api_v2"
        else [r for r in rows if r.get("has_article") and not r.get("_article_complete")][:article_fetch_limit]
    )

    thread_candidates = [
        r
        for r in rows
        if not r.get("is_repeat_ext")
        and not r.get("is_icymi")
        and (
            looks_like_thread_start(str(r.get("text") or ""))
            or bool(r.get("thread_parts"))
            or (int(r.get("replies") or 0) >= 50 and not r.get("has_article"))
        )
        and (int(r.get("replies") or 0) >= 1 or bool(r.get("thread_parts")))
    ][:thread_fetch_limit]

    reply_candidates = _pick_diverse_reply_candidates(
        rows,
        limit=reply_fetch_limit,
        min_replies=reply_min_replies,
    )

    ext_tasks: list[tuple[dict[str, Any], str]] = []
    seen_ext: set[str] = set()
    for row in rows:
        if row.get("is_repeat_ext"):
            continue
        for u in row.get("ext_urls") or []:
            uk = url_key(u)
            if uk and uk not in seen_ext:
                seen_ext.add(uk)
                ext_tasks.append((row, u))
            if len(ext_tasks) >= ext_blog_fetch_limit:
                break
        if len(ext_tasks) >= ext_blog_fetch_limit:
            break

    if not (article_rows or thread_candidates or reply_candidates or ext_tasks):
        return 0, 0

    twitter_sem = threading.Semaphore(4 if provider == "socialdata" else 5)
    reply_pace_lock = threading.Lock()
    reply_last_ts = [0.0]
    core_tasks: list[tuple[str, dict[str, Any], str]] = (
        [("article", r, "") for r in article_rows]
        + [("thread", r, "") for r in thread_candidates]
        + [("ext", r, u) for r, u in ext_tasks]
    )
    reply_tasks: list[tuple[str, dict[str, Any], str]] = [
        ("replies", r, "") for r in reply_candidates
    ]

    def _run_task(task: tuple[str, dict[str, Any], str]) -> Any:
        kind, row_obj, ext_u = task
        if kind == "article":
            with twitter_sem:
                if provider == "socialdata":
                    candidate_ids = [str(row_obj["id"]).strip()]
                    alt_art_id = str(row_obj.get("_article_id") or "").strip()
                    if alt_art_id and alt_art_id not in candidate_ids:
                        candidate_ids.append(alt_art_id)
                    last_exc: Exception | None = None
                    for target_id in candidate_ids:
                        try:
                            art_obj = fetch_socialdata_article(
                                target_id,
                                api_key,
                                session_getter=lambda: get_thread_session(),
                            )
                        except (RuntimeError, requests.RequestException, ValueError) as exc:
                            last_exc = exc
                            continue
                        if art_obj:
                            title_txt, body_txt = extract_article_text(art_obj)
                            if body_txt:
                                return title_txt, body_txt
                    if last_exc is not None:
                        raise last_exc
                    return "", ""
                return _fetch_twitterapi_article(str(row_obj["id"]), api_key)
        if kind == "thread":
            with twitter_sem:
                seed_ids = {str(p.get("id") or "") for p in (row_obj.get("thread_parts") or []) if p.get("id")}
                return _fetch_author_self_thread(
                    str(row_obj["id"]),
                    row_obj["author_handle"],
                    api_key,
                    provider=provider,
                    conversation_id=str(row_obj.get("_conv_id") or row_obj["id"]),
                    max_parts=self_thread_max_tweets,
                    seed_chain_ids=seed_ids,
                )
        if kind == "replies":
            if provider == "socialdata":
                with reply_pace_lock:
                    now_m = time.monotonic()
                    wait_s = 0.35 - (now_m - reply_last_ts[0])
                    if wait_s > 0:
                        time.sleep(wait_s)
                    reply_last_ts[0] = time.monotonic()
            with twitter_sem:
                return _fetch_tweet_top_replies(
                    str(row_obj["id"]),
                    row_obj["author_handle"],
                    api_key,
                    provider=provider,
                    conversation_id=str(row_obj.get("_conv_id") or row_obj["id"]),
                    apply_cap=False,
                )
        return fetch_public_article_text(ext_u, timeout=10.0, max_chars=ext_blog_max_chars, min_chars=180)

    def _on_err(task: tuple[str, dict[str, Any], str], exc: Exception) -> None:
        kind, row_obj, _ = task
        if kind in ("article", "thread", "replies"):
            print(
                f"[WARN] Enrichment ({kind}) failed for {row_obj['url']}: {redact_secret_values(str(exc), api_key)}",
                file=sys.stderr,
            )

    # Stage 1: prioritize X Articles, author self-threads, and external blogs so
    # slow/failing upstream reply endpoints can never starve core content.
    enriched_blogs = 0
    if core_tasks:
        core_results = parallel_map(
            _run_task,
            core_tasks,
            max_workers=8,
            total_timeout=45.0,
            default=None,
            on_error=_on_err,
        )
        for (kind, row_obj, ext_u), res in zip(core_tasks, core_results):
            if not res:
                continue
            if kind == "article":
                a_title, full_art = res
                if full_art:
                    best_art = (
                        full_art
                        if len(full_art) >= len(str(row_obj.get("article_text") or ""))
                        else str(row_obj["article_text"])
                    )
                    clipped, total_c, is_trunc = _clip_article_text(best_art, limit=article_max_chars)
                    row_obj["article_text"] = clipped
                    row_obj["article_total_chars"] = total_c
                    row_obj["article_truncated"] = is_trunc
                    if a_title and not row_obj.get("article_title"):
                        row_obj["article_title"] = a_title
            elif kind == "thread":
                row_obj["thread_parts"] = _merge_thread_parts(
                    row_obj.get("thread_parts") or [],
                    res,
                    root_id=str(row_obj["id"]),
                    max_parts=self_thread_max_tweets,
                )
                for part in row_obj["thread_parts"]:
                    _merge_row_ext_urls(row_obj, part.get("ext_urls") or [])
            else:
                txt = str(res).strip()
                if txt:
                    row_obj["ext_articles"].append({"url": ext_u, "text": txt})
                    enriched_blogs += 1

    # Stage 2: best-effort community replies, gently paced on SocialData and filtered
    # against stitched self-thread IDs.
    enriched_replies = 0
    if reply_tasks:
        reply_results = parallel_map(
            _run_task,
            reply_tasks,
            max_workers=2 if provider == "socialdata" else 4,
            total_timeout=75.0,
            default=None,
            on_error=_on_err,
        )
        for (_kind, row_obj, _ext_u), reps in zip(reply_tasks, reply_results):
            if not reps:
                continue
            thread_ids = {str(p.get("id") or "") for p in (row_obj.get("thread_parts") or []) if p.get("id")}
            thread_urls = {url_key(str(p.get("url") or "")) for p in (row_obj.get("thread_parts") or []) if p.get("url")}
            filtered = [
                rep
                for rep in reps
                if str(rep.get("id") or "") not in thread_ids
                and url_key(str(rep.get("url") or "")) not in thread_urls
            ]
            selected = _select_top_replies(
                filtered,
                max_replies=DEFAULT_MAX_REPLIES_PER_POST,
                max_author_replies=MAX_AUTHOR_SELF_REPLIES,
            )
            if selected:
                row_obj["top_replies"] = selected
                enriched_replies += 1

    return enriched_blogs, enriched_replies


def fetch_x_list(
    list_id: str,
    api_key: str,
    *,
    provider: str | None = None,
    sent_before: set[str] | None = None,
    window_hours: int = 24,
    per_account_cap: int = DEFAULT_PER_ACCOUNT_CAP,
    article_max_chars: int = DEFAULT_ARTICLE_MAX_CHARS,
    ext_blog_max_chars: int = DEFAULT_EXT_BLOG_MAX_CHARS,
    enrich_details: bool = True,
    list_scan_limit: int | None = None,
    include_replies: bool = False,
    max_context_tweets: int = DEFAULT_MAX_CONTEXT_TWEETS,
    article_fetch_limit: int = DEFAULT_ARTICLE_FETCH_LIMIT,
    thread_fetch_limit: int = DEFAULT_THREAD_FETCH_LIMIT,
    self_thread_max_tweets: int = DEFAULT_SELF_THREAD_MAX_TWEETS,
    reply_fetch_limit: int | None = None,
    reply_min_replies: int = DEFAULT_REPLY_MIN_REPLIES,
    ext_blog_fetch_limit: int = DEFAULT_EXT_BLOG_FETCH_LIMIT,
    cross_author_target_cap: int = DEFAULT_CROSS_AUTHOR_TARGET_CAP,
    now: datetime | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch, stitch, score, filter, and enrich X List discussions (strictly read-only on disk)."""
    eff_provider, clean_api_key = resolve_x_credentials(api_key=api_key, provider=provider)
    if not clean_api_key:
        raise ValueError(
            "X API key is required for live X List fetching "
            "(set SOCIALDATA_API_KEY, X_BEARER_TOKEN, or TWITTERAPI_IO_KEY)"
        )
    parsed_list_id = _parse_list_id(list_id)
    eff_reply_fetch_limit = (
        int(reply_fetch_limit)
        if reply_fetch_limit is not None
        else (min(DEFAULT_REPLY_FETCH_LIMIT, 4) if eff_provider == "x_api_v2" else DEFAULT_REPLY_FETCH_LIMIT)
    )

    now_utc = now.astimezone(timezone.utc) if now is not None else tz_now("UTC").astimezone(timezone.utc)
    cutoff = now_utc - timedelta(hours=int(window_hours))
    since_ts = int(cutoff.timestamp())
    eff_scan_limit = (
        max(1, int(list_scan_limit))
        if list_scan_limit is not None
        else (WEEKLY_LIST_SCAN_LIMIT if int(window_hours) >= WEEKLY_WINDOW_THRESHOLD_H else DEFAULT_LIST_SCAN_LIMIT)
    )
    sent_set = {url_key(u) for u in (sent_before or set()) if url_key(u)}

    by_author: dict[str, list[dict[str, Any]]] = {}
    self_replies_by_conv: dict[str, list[dict[str, Any]]] = {}
    seen_in_run: set[str] = set()
    seen_cursors: set[str] = set()
    dropped_rt = dropped_reply = dropped_old = dropped_dup = 0
    old_streak = 0
    scanned = 0
    cursor = ""

    for _ in range(eff_scan_limit):
        if eff_provider == "socialdata":
            tweets, next_cursor, has_next = fetch_socialdata_list_page(
                parsed_list_id,
                clean_api_key,
                cursor=cursor,
                session_getter=lambda: get_thread_session(),
            )
        elif eff_provider == "x_api_v2":
            tweets, next_cursor, has_next = fetch_x_v2_list_page(
                parsed_list_id,
                clean_api_key,
                pagination_token=cursor,
                session_getter=lambda: get_thread_session(),
            )
        else:
            params: dict[str, str | int] = {
                "listId": parsed_list_id,
                "sinceTime": since_ts,
                "includeReplies": "true" if include_replies else "false",
            }
            if cursor:
                params["cursor"] = cursor

            resp = _twitterapi_get(
                "/twitter/list/tweets",
                params=params,
                api_key=clean_api_key,
                timeout=25,
                max_attempts=4,
            )
            if resp.status_code >= 400:
                raise RuntimeError(format_http_error("twitterapi_io", resp.status_code, resp.text, clean_api_key))
            data = resp.json()
            if not isinstance(data, dict):
                raise RuntimeError(
                    f"twitterapi.io returned non-object JSON: {redact_secret_values(str(data)[:4000], clean_api_key)[:200]}"
                )
            if str(data.get("status", "")).lower() == "error":
                err_detail = data.get("msg") or data.get("message") or data
                raise RuntimeError(f"twitterapi.io error: {redact_secret_values(str(err_detail), clean_api_key)}")

            tweets = data.get("tweets") or []
            next_cursor = str(data.get("next_cursor") or data.get("nextCursor") or "").strip()
            has_next = bool(data.get("has_next_page", data.get("hasNextPage", bool(next_cursor))))

        if not tweets:
            break

        stop_early = False
        for t in tweets:
            if not isinstance(t, dict):
                continue
            if scanned >= eff_scan_limit:
                stop_early = True
                break
            scanned += 1

            t_date = _parse_datetime(str(t.get("createdAt") or ""))
            if t_date is not None and t_date < cutoff:
                dropped_old += 1
                old_streak += 1
                if old_streak >= 8:
                    stop_early = True
                    break
                continue
            old_streak = 0

            raw_text = extract_tweet_raw_text(t)
            if t.get("retweeted_tweet") or t.get("retweetedTweet") or raw_text.startswith("RT @"):
                dropped_rt += 1
                continue

            author = t.get("author") or {}
            handle = str(author.get("userName") or author.get("username") or "").lstrip("@").strip()
            if not handle:
                continue

            is_reply = bool(t.get("isReply") or t.get("inReplyToId"))
            reply_user = str(t.get("inReplyToUsername") or "").lstrip("@").strip()
            reply_uid = str(t.get("inReplyToUserId") or "").strip()
            author_uid = str(author.get("id") or "").strip()
            is_self_reply = is_reply and (
                (bool(reply_user) and reply_user.lower() == handle.lower())
                or (bool(reply_uid) and bool(author_uid) and reply_uid == author_uid)
            )
            if not include_replies and is_reply and not is_self_reply:
                dropped_reply += 1
                continue

            t_id = str(t.get("id") or "").strip()
            if not t_id:
                continue
            url = f"https://x.com/{handle}/status/{t_id}"
            uk = url_key(url)
            if uk in sent_set or uk in seen_in_run:
                dropped_dup += 1
                continue
            seen_in_run.add(uk)

            conv_id = str(t.get("conversationId") or t_id).strip()
            row_obj = _build_tweet_row(
                t,
                t_id=t_id,
                handle=handle,
                author=author,
                t_dt=t_date or now_utc,
                conv_id=conv_id,
                sent_set=sent_set,
                article_max_chars=article_max_chars,
                provider=eff_provider,
            )
            if is_self_reply and conv_id and conv_id != t_id:
                self_replies_by_conv.setdefault(conv_id, []).append(row_obj)
            else:
                by_author.setdefault(handle, []).append(row_obj)

        if stop_early or scanned >= eff_scan_limit:
            break

        if not has_next or not next_cursor or next_cursor in seen_cursors:
            break
        seen_cursors.add(next_cursor)
        cursor = next_cursor

    _stitch_in_memory_threads(
        by_author,
        self_replies_by_conv,
        self_thread_max_tweets=self_thread_max_tweets,
        sent_set=sent_set,
    )

    candidates: list[dict[str, Any]] = []
    for handle_rows in by_author.values():
        candidates.extend(handle_rows)

    rows, funnel_drops = apply_quality_funnel(
        candidates,
        per_account_cap=per_account_cap,
        cross_author_target_cap=cross_author_target_cap,
    )

    hydrated_long_tweets = 0
    enriched_blogs = 0
    enriched_replies = 0
    if enrich_details and rows:
        hydrated_long_tweets = _hydrate_note_tweets(
            rows,
            clean_api_key,
            provider=eff_provider,
            article_max_chars=article_max_chars,
            sent_set=sent_set,
        )
        enriched_blogs, enriched_replies = _enrich_rows_concurrently(
            rows,
            clean_api_key,
            provider=eff_provider,
            article_max_chars=article_max_chars,
            ext_blog_max_chars=ext_blog_max_chars,
            article_fetch_limit=article_fetch_limit,
            thread_fetch_limit=thread_fetch_limit,
            self_thread_max_tweets=self_thread_max_tweets,
            reply_fetch_limit=eff_reply_fetch_limit,
            reply_min_replies=reply_min_replies,
            ext_blog_fetch_limit=ext_blog_fetch_limit,
        )

    enriched_articles = sum(1 for r in rows if r.get("has_article") and r.get("article_text"))
    enriched_threads = sum(1 for r in rows if r.get("thread_parts"))
    for row in rows:
        row.pop("_conv_id", None)
        row.pop("_needs_hydrate", None)
        row.pop("_article_complete", None)
        row.pop("_article_id", None)

    stats: dict[str, Any] = {
        "backend": provider_backend_label(eff_provider),
        "list_id": parsed_list_id,
        "window_hours": int(window_hours),
        "list_scan_limit": eff_scan_limit,
        "max_context_tweets": int(max_context_tweets),
        "scanned": scanned,
        "builders": len({_row_handle(r).lower() for r in rows if _row_handle(r)}),
        "dropped_rt": dropped_rt,
        "dropped_reply": dropped_reply,
        "dropped_old": dropped_old,
        "dropped_dup": dropped_dup,
        "dropped_low_signal": funnel_drops["dropped_low_signal"],
        "dropped_cluster": funnel_drops["dropped_cluster"],
        "dropped_cap": funnel_drops["dropped_cap"],
        "enriched_articles": enriched_articles,
        "enriched_blogs": enriched_blogs,
        "enriched_replies": enriched_replies,
        "enriched_threads": enriched_threads,
        "hydrated_long_tweets": hydrated_long_tweets,
        "fetched_at": now_utc.isoformat(),
    }
    return rows, stats


def _collect_row_reference_urls(row: dict[str, Any]) -> list[str]:
    """Collect deduplicated non-primary URLs referenced across tweet text, quotes, and thread parts."""
    primary_uk = url_key(str(row.get("url") or ""))
    candidates: list[str] = []

    qt = row.get("quoted_tweet")
    if isinstance(qt, dict) and qt.get("url"):
        candidates.append(str(qt["url"]).strip())
    for u in row.get("ext_urls") or []:
        if u:
            candidates.append(str(u).strip())
    for u in _BARE_URL_RE.findall(str(row.get("text") or "")):
        candidates.append(_clean_extracted_url(u))
    for part in row.get("thread_parts") or []:
        if not isinstance(part, dict):
            continue
        for u in part.get("ext_urls") or []:
            if u:
                candidates.append(str(u).strip())
        for u in _BARE_URL_RE.findall(str(part.get("text") or "")):
            candidates.append(_clean_extracted_url(u))

    seen: set[str] = set()
    if primary_uk:
        seen.add(primary_uk)
    out: list[str] = []
    for raw_u in candidates:
        clean_u = _clean_extracted_url(raw_u)
        if not clean_u.lower().startswith(("http://", "https://")):
            continue
        if _X_ARTICLE_ID_RE.search(clean_u):
            continue
        uk = url_key(clean_u)
        if not uk or uk in seen:
            continue
        seen.add(uk)
        out.append(clean_u)
        if len(out) >= 12:
            break
    return out


def _format_recent_headlines_block(recent_headlines: list[dict[str, Any]] | None) -> str:
    """Format rolling 5-day self headlines into a dedup reminder header."""
    if not recent_headlines:
        return ""
    lines = [
        "=== RECENT_HEADLINES_BEGIN ===",
        "[Recently Covered Topics (Last 5 Days) — Skip Reposts/ICYMI Unless Materially New]",
    ]
    added = 0
    for entry in recent_headlines:
        if not isinstance(entry, dict):
            continue
        date_s = str(entry.get("date") or "").strip()
        heads = entry.get("headlines")
        if isinstance(heads, list):
            clean = [str(h).strip() for h in heads if str(h).strip()]
        elif entry.get("headline"):
            clean = [str(entry["headline"]).strip()]
        else:
            clean = []
        if clean:
            label = date_s or "recent"
            lines.append(f"- {label}: {' ; '.join(clean)}")
            added += 1
    if not added:
        return ""
    lines.append("=== RECENT_HEADLINES_END ===")
    return "\n".join(lines)


def format_x_context(
    rows: list[dict[str, Any]],
    stats: dict[str, Any],
    *,
    recent_headlines: list[dict[str, Any]] | None = None,
    article_max_chars: int = DEFAULT_ARTICLE_MAX_CHARS,
    ext_blog_max_chars: int = DEFAULT_EXT_BLOG_MAX_CHARS,
) -> str:
    """Render ranked X debate items, enrichment excerpts, and warnings for drafting."""
    times = [dt for dt in (_parse_datetime(_row_created_at(r)) for r in rows) if dt is not None]
    span = (
        f"{min(times).strftime('%Y-%m-%d %H:%M')} ~ {max(times).strftime('%Y-%m-%d %H:%M')} UTC"
        if times
        else "none"
    )

    raw_fetched = stats.get("fetched_at")
    if isinstance(raw_fetched, datetime):
        fetched_dt = raw_fetched.astimezone(timezone.utc)
    elif isinstance(raw_fetched, str):
        fetched_dt = _parse_datetime(raw_fetched) or tz_now("UTC").astimezone(timezone.utc)
    else:
        fetched_dt = tz_now("UTC").astimezone(timezone.utc)

    max_ctx = int(stats.get("max_context_tweets") or DEFAULT_MAX_CONTEXT_TWEETS)
    shown_rows = select_diverse_context_rows(rows, limit=max_ctx)
    omitted = len(rows) - len(shown_rows)

    lines: list[str] = []
    headlines_block = _format_recent_headlines_block(recent_headlines)
    if headlines_block:
        lines.append(headlines_block)
        lines.append("")

    lines.extend(
        [
            f"[Fetch Mode] X List / {stats.get('backend') or 'x_list'} "
            f"(List ID: {stats.get('list_id', '')}, window {stats.get('window_hours', 24)}h, "
            f"fetched {fetched_dt.strftime('%Y-%m-%d %H:%M')} UTC)",
            f"[Tweet Span] {span}",
            f"[Candidates] {len(rows)} tweets ({stats.get('builders', 0)} builders | "
            f"scanned {stats.get('scanned', len(rows))}, dropped rt={stats.get('dropped_rt', 0)} "
            f"reply={stats.get('dropped_reply', 0)} old={stats.get('dropped_old', 0)} "
            f"dup={stats.get('dropped_dup', 0)} low_signal={stats.get('dropped_low_signal', 0)} "
            f"cluster={stats.get('dropped_cluster', 0)} cap={stats.get('dropped_cap', 0)} | "
            f"enriched replies={stats.get('enriched_replies', 0)} articles={stats.get('enriched_articles', 0)} "
            f"blogs={stats.get('enriched_blogs', 0)} threads={stats.get('enriched_threads', 0)} "
            f"hydrated={stats.get('hydrated_long_tweets', 0)})",
            "",
            "Ranking: sorted by HN discussion heat (likes + replies*12 + retweets*3 + quotes*8 + 180*has_article; "
            "0.25x for ICYMI/repeat links) with breadth-first builder diversity.",
        ]
    )
    if omitted > 0:
        lines.append(f"(Showing top {len(shown_rows)} items; omitted {omitted} lower-heat items.)")
    lines.append("")

    for idx, row in enumerate(shown_rows, 1):
        handle = _row_handle(row)
        name = _row_name(row)
        when_dt = _parse_datetime(_row_created_at(row))
        when_s = when_dt.strftime("%m-%d %H:%M UTC") if when_dt else _row_created_at(row)

        flags: list[str] = []
        if _is_quote_row(row):
            flags.append("[Quoted]")
        if row.get("has_article"):
            flags.append("[X Article]")
        if row.get("thread_parts"):
            flags.append(f"[Thread +{len(row['thread_parts'])}]")
        if row.get("is_repeat_ext") or row.get("is_icymi"):
            flags.append("[ICYMI / Repeat External URL — Skip Unless Materially New]")
        flag_str = (" " + " ".join(flags)) if flags else ""

        lines.append(f"--- {idx}. @{handle} ({name})")
        lines.append(
            f"[Time] {when_s} | [Heat] {_row_heat(row)} | "
            f"likes={int(row.get('likes') or 0)} replies={int(row.get('replies') or 0)} "
            f"retweets={int(row.get('retweets') or 0)} quotes={int(row.get('quotes') or 0)}{flag_str}"
        )
        lines.append(f"[Tweet URL] {row.get('url', '')}")
        lines.append(f"[Text] {row.get('text', '')}")

        thread_parts = row.get("thread_parts") or []
        if thread_parts:
            lines.append(f"[Author Self-Thread ({len(thread_parts)} continuation tweets, chronological)]:")
            for idx_p, part in enumerate(thread_parts, 2):
                lines.append(f"  ({idx_p}) {part.get('text', '')}")
            if len(thread_parts) >= DEFAULT_SELF_THREAD_MAX_TWEETS:
                lines.append(
                    f"  [Note: reached self-thread cap ({DEFAULT_SELF_THREAD_MAX_TWEETS} continuation tweets); "
                    "additional posts may exist at [Tweet URL].]"
                )

        ref_urls = _collect_row_reference_urls(row)
        if ref_urls:
            lines.append("[Referenced Links (preserve relevant citations as inline Markdown links)]:")
            for ru in ref_urls:
                lines.append(f"  - {ru}")

        top_replies = row.get("top_replies") or []
        if top_replies:
            lines.append("[Top Community Replies (Relevance-ranked, ad-filtered)]:")
            for rep in top_replies:
                r_handle = str(rep.get("author_handle") or rep.get("handle") or "").lstrip("@")
                role_tag = " [Author Follow-up]" if rep.get("is_author") else ""
                lines.append(
                    f"  * @{r_handle}{role_tag} ({int(rep.get('likes') or 0)} likes, "
                    f"{int(rep.get('replies') or 0)} replies): {rep.get('text', '')}"
                )

        art_raw = str(row.get("article_text") or row.get("article_full_text") or "")
        if art_raw:
            a_title = str(row.get("article_title") or "X Article")
            art_body, art_total, art_trunc = _clip_article_text(art_raw, limit=article_max_chars)
            recorded_total = max(int(row.get("article_total_chars") or 0), art_total)
            was_trunc = bool(row.get("article_truncated")) or art_trunc
            lines.append(f"[X Article ({a_title}, {recorded_total} chars — attribute to [Tweet URL] above)]:")
            lines.append(art_body)
            if was_trunc:
                lines.append(
                    f"[TRUNCATION WARNING: X Article is {recorded_total} chars total; "
                    f"truncated to article_max_chars={article_max_chars} chars (set 0 for unlimited).]"
                )

        ext_items = row.get("ext_articles") or row.get("ext_excerpts") or []
        for item in ext_items:
            if isinstance(item, dict):
                ext_u = str(item.get("url") or "")
                ext_txt = str(item.get("text") or "")
            elif isinstance(item, (tuple, list)) and len(item) >= 2:
                ext_u = str(item[0])
                ext_txt = str(item[1])
            else:
                continue
            if not ext_txt:
                continue
            ext_out = ext_txt[:ext_blog_max_chars] if int(ext_blog_max_chars) > 0 else ext_txt
            lines.append(f"[External Link] {ext_u}")
            lines.append(f"[External Article Excerpt]:\n{ext_out}")

        lines.append("")

    return "\n".join(lines)


def _parse_ymd(raw: Any) -> str | None:
    if not isinstance(raw, str):
        return None
    cand = raw.strip()[:10]
    if len(cand) != 10:
        return None
    try:
        return datetime.strptime(cand, "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        return None


def _normalize_headlines_bucket(raw_val: Any) -> list[str]:
    items = raw_val.get("headlines") if isinstance(raw_val, dict) else raw_val
    if not isinstance(items, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        s = str(item).strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def _read_json_dict(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return loaded if isinstance(loaded, dict) else {}


def load_x_state(
    state_dir: Path,
    *,
    tz_name: str = "UTC",
    now: datetime | None = None,
) -> tuple[set[str], list[dict[str, Any]]]:
    """Read-only load of 7-day sent URLs and 5-day recent headlines, pruning expired entries in memory."""
    base = Path(state_dir)
    if now is None:
        now_dt = tz_now(tz_name)
    else:
        utc_now = now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc)
        now_dt = utc_now.astimezone(resolve_tz(tz_name))
    url_cutoff = (now_dt - timedelta(days=SENT_URLS_KEEP_DAYS)).strftime("%Y-%m-%d")
    head_cutoff = (now_dt - timedelta(days=RECENT_HEADLINES_KEEP_DAYS)).strftime("%Y-%m-%d")

    sent_urls: set[str] = set()
    raw_sent = _read_json_dict(base / "x_sent_urls.json")
    for raw_u, raw_d in raw_sent.items():
        d = _parse_ymd(raw_d)
        uk = url_key(str(raw_u))
        if d and d >= url_cutoff and uk:
            sent_urls.add(uk)

    recent_headlines: list[dict[str, Any]] = []
    raw_heads = _read_json_dict(base / "x_recent_headlines.json")
    for raw_d in sorted(raw_heads.keys(), reverse=True):
        d = _parse_ymd(raw_d)
        if not d or d < head_cutoff:
            continue
        heads = _normalize_headlines_bucket(raw_heads[raw_d])
        if heads:
            recent_headlines.append({"date": d, "headlines": heads})

    return sent_urls, recent_headlines


def _clean_extracted_url(raw_url: str) -> str:
    return raw_url.strip().strip("<>").rstrip(".,;:!?\"'")


def _extract_published_urls(draft_markdown: str) -> list[str]:
    """Extract and canonicalize all published HTTP(S) URLs from final Markdown."""
    if not draft_markdown:
        return []
    candidates: list[str] = []
    for _label, target in _MD_LINK_RE.findall(draft_markdown):
        cleaned = _clean_extracted_url(target)
        if cleaned.lower().startswith(("http://", "https://")):
            candidates.append(cleaned)
    for target in _HTML_HREF_RE.findall(draft_markdown):
        cleaned = _clean_extracted_url(target)
        candidates.append(cleaned)
    for target in _BARE_URL_RE.findall(draft_markdown):
        cleaned = _clean_extracted_url(target)
        if cleaned.lower().startswith(("http://", "https://")):
            candidates.append(cleaned)

    seen: set[str] = set()
    out: list[str] = []
    for u in candidates:
        uk = url_key(u)
        if uk and uk not in seen:
            seen.add(uk)
            out.append(uk)
    return out


def _clean_heading_text(raw_heading: str) -> str:
    text = raw_heading.strip().rstrip("#").strip()
    text = _MD_LINK_RE.sub(lambda m: m.group(1).strip(), text)
    text = re.sub(r"[*_`]+", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _extract_topic_headings(draft_markdown: str) -> list[str]:
    """Extract non-boilerplate ## / ### topic headings from published Markdown."""
    if not draft_markdown:
        return []
    headings: list[str] = []
    seen: set[str] = set()
    in_fence = False
    fence_marker = ""

    for line in draft_markdown.splitlines():
        fence_match = _FENCE_RE.match(line)
        if fence_match:
            marker = fence_match.group(1)
            if not in_fence:
                in_fence = True
                fence_marker = marker
            elif marker == fence_marker:
                in_fence = False
                fence_marker = ""
            continue
        if in_fence:
            continue

        match = _HEADING_RE.match(line)
        if not match:
            continue
        cleaned = _clean_heading_text(match.group(2))
        if not cleaned:
            continue
        norm = re.sub(r"[:：\-\u2014\s]+$", "", cleaned).strip().casefold()
        if norm in _BOILERPLATE_HEADINGS:
            continue
        if cleaned not in seen:
            seen.add(cleaned)
            headings.append(cleaned)
    return headings


def record_x_digest(
    draft_markdown: str,
    state_dir: Path,
    *,
    tz_name: str = "UTC",
    archive_dir: Path | None = None,
    retention_days: int = DEFAULT_LOCAL_RETENTION_DAYS,
) -> dict[str, Any]:
    """Commit published URLs (7d) and headings (5d) post-draft and optionally archive Markdown."""
    base = Path(state_dir)
    now_dt = tz_now(tz_name)
    today = now_dt.strftime("%Y-%m-%d")
    url_cutoff = (now_dt - timedelta(days=SENT_URLS_KEEP_DAYS)).strftime("%Y-%m-%d")
    head_cutoff = (now_dt - timedelta(days=RECENT_HEADLINES_KEEP_DAYS)).strftime("%Y-%m-%d")

    urls = _extract_published_urls(draft_markdown)
    headlines = _extract_topic_headings(draft_markdown)

    def _mutate_urls(data: dict[str, Any]) -> dict[str, str]:
        cleaned: dict[str, str] = {}
        for raw_u, raw_d in data.items():
            d = _parse_ymd(raw_d)
            uk = url_key(str(raw_u))
            if d and d >= url_cutoff and uk:
                prev = cleaned.get(uk, "")
                cleaned[uk] = d if d > prev else prev
        for uk in urls:
            cleaned[uk] = today
        return cleaned

    def _mutate_headlines(data: dict[str, Any]) -> dict[str, list[str]]:
        cleaned: dict[str, list[str]] = {}
        for raw_d, raw_val in data.items():
            d = _parse_ymd(raw_d)
            if not d or d < head_cutoff:
                continue
            heads = _normalize_headlines_bucket(raw_val)
            if heads:
                existing = cleaned.setdefault(d, [])
                for h in heads:
                    if h not in existing:
                        existing.append(h)
        if headlines:
            bucket = cleaned.setdefault(today, [])
            for h in headlines:
                if h not in bucket:
                    bucket.append(h)
        return dict(sorted(cleaned.items(), reverse=True))

    saved_urls = atomic_json_update(base / "x_sent_urls.json", _mutate_urls, indent=2)
    saved_heads = atomic_json_update(base / "x_recent_headlines.json", _mutate_headlines, indent=2)

    archive_path_str = ""
    archives_pruned = 0
    if archive_dir is not None:
        archive_path = Path(archive_dir) / f"{today}.md"
        atomic_write_text(archive_path, draft_markdown)
        archive_path_str = str(archive_path)
        archives_pruned = prune_local_digests(
            archive_dir,
            retention_days=retention_days,
            tz_name=tz_name,
            now=now_dt,
            leaf_subdir=True,
        )

    return {
        "date": today,
        "urls_added": len(urls),
        "total_sent_urls": len(saved_urls),
        "headlines_added": len(headlines),
        "recent_days": len(saved_heads),
        "urls": urls,
        "headlines": headlines,
        "archive_path": archive_path_str,
        "archives_pruned": archives_pruned,
    }
