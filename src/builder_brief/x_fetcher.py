"""X List fetcher, thread stitching, concurrent enrichment, and re-exports for scoring/state."""

from __future__ import annotations

import re
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import requests

from builder_brief.io_utils import (
    fetch_public_article_text,
    get_thread_session,
    parallel_map,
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
    fetch_socialdata_article,
    fetch_socialdata_comments,
    fetch_socialdata_list_page,
    fetch_socialdata_thread,
    fetch_socialdata_tweet_by_id,
    fetch_x_v2_conversation_tweets,
    fetch_x_v2_list_page,
    provider_backend_label,
    redact_secret_values,
    resolve_x_credentials,
)
from builder_brief.x_scoring import (
    DEFAULT_CROSS_AUTHOR_TARGET_CAP as DEFAULT_CROSS_AUTHOR_TARGET_CAP,
    DEFAULT_MAX_CONTEXT_TWEETS as DEFAULT_MAX_CONTEXT_TWEETS,
    DEFAULT_PER_ACCOUNT_CAP as DEFAULT_PER_ACCOUNT_CAP,
    _discussion_rank as _discussion_rank,
    _is_low_signal_tweet as _is_low_signal_tweet,
    _is_quote_row as _is_quote_row,
    _is_specific_ext_url as _is_specific_ext_url,
    _parse_datetime as _parse_datetime,
    _row_created_at as _row_created_at,
    _row_handle as _row_handle,
    _row_heat as _row_heat,
    _row_name as _row_name,
    _row_qt_url as _row_qt_url,
    _strip_own_tweet_text as _strip_own_tweet_text,
    apply_quality_funnel as apply_quality_funnel,
    calc_discussion_heat as calc_discussion_heat,
    select_diverse_context_rows as select_diverse_context_rows,
)
from builder_brief.x_state import (
    DEFAULT_ARTICLE_MAX_CHARS as DEFAULT_ARTICLE_MAX_CHARS,
    DEFAULT_EXT_BLOG_MAX_CHARS as DEFAULT_EXT_BLOG_MAX_CHARS,
    DEFAULT_SELF_THREAD_MAX_TWEETS as DEFAULT_SELF_THREAD_MAX_TWEETS,
    RECENT_HEADLINES_KEEP_DAYS as RECENT_HEADLINES_KEEP_DAYS,
    SENT_URLS_KEEP_DAYS as SENT_URLS_KEEP_DAYS,
    _X_ARTICLE_ID_RE,
    _clean_extracted_url as _clean_extracted_url,
    _clean_heading_text as _clean_heading_text,
    _clip_article_text,
    _collect_row_reference_urls as _collect_row_reference_urls,
    _extract_published_urls as _extract_published_urls,
    _extract_topic_headings as _extract_topic_headings,
    _format_recent_headlines_block as _format_recent_headlines_block,
    format_x_context as format_x_context,
    load_x_state as load_x_state,
    record_x_digest as record_x_digest,
)

DEFAULT_LIST_SCAN_LIMIT = 500
WEEKLY_LIST_SCAN_LIMIT = 1500
WEEKLY_WINDOW_THRESHOLD_H = 72
DEFAULT_ARTICLE_FETCH_LIMIT = 12
DEFAULT_EXT_BLOG_FETCH_LIMIT = 10
DEFAULT_THREAD_FETCH_LIMIT = 12
DEFAULT_REPLY_FETCH_LIMIT = 16
DEFAULT_REPLY_MIN_REPLIES = 5
DEFAULT_MAX_REPLIES_PER_POST = 5
DEFAULT_REPLY_TEXT_MAX_CHARS = 800
MAX_AUTHOR_SELF_REPLIES = 1

_ICYMI_RE = re.compile(
    r"\b(?:icymi|in case you missed it|resurfacing|reposting|bumping this)\b",
    re.IGNORECASE,
)


def _parse_list_id(raw: str | int) -> str:
    """Extract numeric X List ID from raw digits or an x.com/i/lists/<id> URL."""
    val = str(raw or "").strip()
    if val.isdigit():
        return val
    match = re.search(r"/lists/(\d+)", val)
    if match:
        return match.group(1)
    raise ValueError(f"Invalid X list ID: {raw!r}")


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
    provider: str = "socialdata",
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
        raise ValueError(f"Unsupported X provider: {provider!r}")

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
    provider: str = "socialdata",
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
        raise ValueError(f"Unsupported X provider: {provider!r}")

    return _filter_and_score_replies(
        raw_replies,
        tweet_id,
        root_handle,
        max_replies=max_replies,
        conversation_id=conversation_id,
        exclude_ids=exclude_ids,
        apply_cap=apply_cap,
    )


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
    provider: str = "socialdata",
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
    provider: str = "socialdata",
    article_max_chars: int,
    sent_set: set[str],
) -> int:
    """Hydrate truncated Note Tweets for socialdata (per-ID); skipped on x_api_v2."""
    if provider == "x_api_v2":
        return 0
    if provider != "socialdata":
        raise ValueError(f"Unsupported X provider: {provider!r}")

    hydrate_rows = [r for r in rows if r.get("_needs_hydrate")][:30]
    if not hydrate_rows:
        return 0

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
    provider: str = "socialdata",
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
            "(set SOCIALDATA_API_KEY or X_BEARER_TOKEN)"
        )
    if eff_provider not in ("socialdata", "x_api_v2"):
        raise ValueError(f"Unsupported X provider: {eff_provider!r}")

    parsed_list_id = _parse_list_id(list_id)
    eff_reply_fetch_limit = (
        int(reply_fetch_limit)
        if reply_fetch_limit is not None
        else (min(DEFAULT_REPLY_FETCH_LIMIT, 4) if eff_provider == "x_api_v2" else DEFAULT_REPLY_FETCH_LIMIT)
    )

    now_utc = now.astimezone(timezone.utc) if now is not None else tz_now("UTC").astimezone(timezone.utc)
    cutoff = now_utc - timedelta(hours=int(window_hours))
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
        else:
            tweets, next_cursor, has_next = fetch_x_v2_list_page(
                parsed_list_id,
                clean_api_key,
                pagination_token=cursor,
                session_getter=lambda: get_thread_session(),
            )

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
