"""Pluggable X API backends (SocialData, Official X API v2, legacy twitterapi.io compat) and normalizers."""

from __future__ import annotations

import os
import random
import sys
import time
from typing import Any, Callable, Mapping

import requests

from builder_brief.io_utils import get_thread_session, redact_secrets
from builder_brief.x_content import extract_article_text

SOCIALDATA_BASE = "https://api.socialdata.tools"
X_API_V2_BASE = "https://api.x.com/2"
TWITTERAPI_IO_BASE = "https://api.twitterapi.io"

_PROVIDER_ENV_KEYS = (
    ("socialdata", "SOCIALDATA_API_KEY"),
    ("x_api_v2", "X_BEARER_TOKEN"),
    ("twitterapi_io", "TWITTERAPI_IO_KEY"),
)
_PROVIDER_KEY_MAP = dict(_PROVIDER_ENV_KEYS)
_PROVIDER_LABELS = {
    "socialdata": "socialdata",
    "x_api_v2": "x_api_v2",
    "twitterapi_io": "twitterapi.io",
}
_PROVIDER_ALIASES = {
    "socialdata": "socialdata",
    "social_data": "socialdata",
    "x_api_v2": "x_api_v2",
    "xapiv2": "x_api_v2",
    "x_v2": "x_api_v2",
    "v2": "x_api_v2",
    "twitterapi_io": "twitterapi_io",
    "twitterapiio": "twitterapi_io",
}

_RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
_X_V2_TWEET_FIELDS = (
    "created_at,text,note_tweet,article,public_metrics,entities,"
    "conversation_id,in_reply_to_user_id,referenced_tweets"
)
_X_V2_EXPANSIONS = "author_id,referenced_tweets.id,referenced_tweets.id.author_id"
_X_V2_USER_FIELDS = "name,username,description,public_metrics"

_HTTP_410_MIGRATION_HINT = " (twitterapi.io was discontinued; set SOCIALDATA_API_KEY or X_BEARER_TOKEN)"


def normalize_x_provider(raw: str | None) -> str:
    """Normalize provider identifier; treat empty or 'auto' as unset."""
    clean = str(raw or "").strip().lower().replace("-", "_").replace(".", "_")
    if not clean or clean == "auto":
        return ""
    resolved = _PROVIDER_ALIASES.get(clean)
    if resolved is None:
        raise ValueError(
            f"Unsupported X_API_PROVIDER: {raw!r} (expected one of: socialdata, x_api_v2, twitterapi_io)"
        )
    return resolved


def provider_backend_label(provider: str) -> str:
    """Return canonical backend string recorded in stats['backend']."""
    return _PROVIDER_LABELS.get(provider, provider or "unknown")


def resolve_x_credentials(
    env: Mapping[str, str] | None = None,
    *,
    api_key: str | None = None,
    provider: str | None = None,
) -> tuple[str, str]:
    """Resolve (provider, secret) from explicit args or env (SocialData > X API v2 > twitterapi.io)."""
    env_map = env if env is not None else os.environ
    clean_key = (api_key or "").strip()
    explicit_provider = normalize_x_provider(provider)

    if explicit_provider:
        if clean_key:
            return explicit_provider, clean_key
        env_key_name = _PROVIDER_KEY_MAP[explicit_provider]
        return explicit_provider, str(env_map.get(env_key_name) or "").strip()

    if clean_key:
        # Preserve backwards compatibility for direct calls passing api_key without provider.
        return "twitterapi_io", clean_key

    env_provider = normalize_x_provider(env_map.get("X_API_PROVIDER"))
    if env_provider:
        env_key_name = _PROVIDER_KEY_MAP[env_provider]
        return env_provider, str(env_map.get(env_key_name) or "").strip()

    for cand_provider, env_key_name in _PROVIDER_ENV_KEYS:
        val = str(env_map.get(env_key_name) or "").strip()
        if val:
            return cand_provider, val

    return "", ""


def redact_secret_values(text: Any, *secrets: str) -> str:
    """Mask explicit secret values (and bare Bearer/Basic tokens) plus known token formats."""
    msg = str(text or "")
    for secret in secrets:
        clean = (secret or "").strip()
        if len(clean) >= 4:
            msg = msg.replace(clean, "***")
            lower = clean.lower()
            if lower.startswith(("bearer ", "basic ")):
                bare = clean[6:].strip()
                if len(bare) >= 4:
                    msg = msg.replace(bare, "***")
    return redact_secrets(msg)


def format_http_error(provider: str, status_code: int, raw_text: Any, api_key: str = "") -> str:
    """Build a bounded, secret-redacted HTTP error string with HTTP 410 migration guidance."""
    label = provider_backend_label(provider)
    bounded = str(raw_text or "")[:4000]
    redacted = redact_secret_values(bounded, api_key)[:240]
    hint = _HTTP_410_MIGRATION_HINT if int(status_code) == 410 and label == "twitterapi.io" else ""
    return f"{label} HTTP {int(status_code)}: {redacted}{hint}"


def _int_or_zero(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _pick_first_present(obj: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in obj and obj[key] is not None:
            return obj[key]
    return None


def _get_session(session_getter: Callable[[], requests.Session] | None) -> requests.Session:
    if session_getter is not None:
        return session_getter()
    return get_thread_session()


def _compute_retry_delay(attempt: int, retry_after: str | None = None) -> float:
    """Compute jittered exponential backoff delay, honoring numeric Retry-After headers."""
    if retry_after:
        try:
            ra = float(retry_after.strip())
            if ra > 0:
                return min(ra, 15.0)
        except (TypeError, ValueError):
            pass
    base = float(min(2 * (2 ** (attempt - 1)), 12))
    return round(base * (0.75 + random.uniform(0.0, 0.5)), 2)


def _provider_get(
    url: str,
    *,
    provider: str,
    headers: dict[str, str],
    api_key: str,
    params: dict[str, Any] | None = None,
    timeout: int = 25,
    max_attempts: int = 4,
    session_getter: Callable[[], requests.Session] | None = None,
) -> requests.Response:
    """Execute bounded jittered-retry GET using per-request auth headers (never mutating shared session)."""
    label = provider_backend_label(provider)
    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            resp = _get_session(session_getter).get(
                url,
                params=params,
                headers=headers,
                timeout=timeout,
            )
            if resp.status_code in _RETRY_STATUSES and attempt < max_attempts:
                ra_hdr = resp.headers.get("Retry-After") if hasattr(resp, "headers") and isinstance(resp.headers, Mapping) else None
                delay = _compute_retry_delay(attempt, ra_hdr)
                print(
                    f"[WARN] {label} HTTP {resp.status_code} (attempt {attempt}/{max_attempts}); retrying in {delay:.2f}s",
                    file=sys.stderr,
                )
                time.sleep(delay)
                continue
            return resp
        except requests.RequestException as exc:
            last_exc = exc
            if attempt < max_attempts:
                delay = _compute_retry_delay(attempt)
                print(
                    f"[WARN] {label} network error (attempt {attempt}/{max_attempts}): "
                    f"{redact_secret_values(str(exc), api_key)}; retrying in {delay:.2f}s",
                    file=sys.stderr,
                )
                time.sleep(delay)
                continue
            raise
    if last_exc is not None:
        raise last_exc
    raise RuntimeError(f"{label} request failed")


def _socialdata_headers(api_key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}


def _x_v2_headers(bearer_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {bearer_token}"}


def _normalize_article_dict(raw_article: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key in (
        "id",
        "title",
        "content_state",
        "contentState",
        "contents",
        "blocks",
        "body",
        "markdown",
        "markdown_source",
        "plain_text",
        "plainText",
        "preview_text",
        "previewText",
        "full_text",
        "fullText",
        "text",
    ):
        val = raw_article.get(key)
        if val is not None and val != "":
            out[key] = val
    return out


def normalize_socialdata_tweet(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize a SocialData tweet payload into the canonical tweet dict consumed by x_content/x_fetcher."""
    if not isinstance(raw, dict):
        return {}

    tid = str(_pick_first_present(raw, "id_str", "id") or "").strip()
    created_at = str(_pick_first_present(raw, "tweet_created_at", "created_at", "createdAt") or "").strip()
    text = str(_pick_first_present(raw, "full_text", "fullText", "text") or "")

    raw_user = raw.get("user") if isinstance(raw.get("user"), dict) else raw.get("author")
    user = raw_user if isinstance(raw_user, dict) else {}
    handle = str(_pick_first_present(user, "screen_name", "userName", "username") or "").lstrip("@").strip()
    user_id = str(_pick_first_present(user, "id_str", "id") or "").strip()
    author = {
        "id": user_id,
        "userName": handle,
        "name": str(user.get("name") or handle).strip(),
        "description": str(user.get("description") or "").strip(),
    }

    in_reply_to_id = str(
        _pick_first_present(raw, "in_reply_to_status_id_str", "in_reply_to_status_id", "inReplyToId") or ""
    ).strip()
    in_reply_to_uid = str(
        _pick_first_present(raw, "in_reply_to_user_id_str", "in_reply_to_user_id", "inReplyToUserId") or ""
    ).strip()
    in_reply_to_username = str(
        _pick_first_present(raw, "in_reply_to_screen_name", "inReplyToUsername") or ""
    ).lstrip("@").strip()
    conv_id = str(
        _pick_first_present(raw, "conversation_id_str", "conversation_id", "conversationId") or tid
    ).strip()
    is_reply = bool(raw.get("isReply")) if "isReply" in raw else bool(in_reply_to_id)

    url = str(
        _pick_first_present(raw, "url", "twitterUrl")
        or (f"https://x.com/{handle}/status/{tid}" if handle and tid else "")
    ).strip()

    normalized: dict[str, Any] = {
        "id": tid,
        "url": url,
        "text": text,
        "createdAt": created_at,
        "author": author,
        "likeCount": _int_or_zero(_pick_first_present(raw, "favorite_count", "likeCount")),
        "replyCount": _int_or_zero(_pick_first_present(raw, "reply_count", "replyCount")),
        "retweetCount": _int_or_zero(_pick_first_present(raw, "retweet_count", "retweetCount")),
        "quoteCount": _int_or_zero(_pick_first_present(raw, "quote_count", "quoteCount")),
        "conversationId": conv_id,
        "isReply": is_reply,
        "entities": raw.get("entities") if isinstance(raw.get("entities"), dict) else {},
    }
    if in_reply_to_id:
        normalized["inReplyToId"] = in_reply_to_id
    if in_reply_to_uid:
        normalized["inReplyToUserId"] = in_reply_to_uid
    if in_reply_to_username:
        normalized["inReplyToUsername"] = in_reply_to_username
    if raw.get("truncated") is not None:
        normalized["truncated"] = bool(raw.get("truncated"))
    if raw.get("isNoteTweet") or raw.get("is_note_tweet"):
        normalized["isNoteTweet"] = True

    for key in ("note_tweet", "noteTweet", "extended_tweet", "extendedTweet", "extended_entities", "extendedEntities"):
        val = raw.get(key)
        if isinstance(val, dict) and val:
            normalized[key] = val

    rt_raw = raw.get("retweeted_status") or raw.get("retweeted_tweet") or raw.get("retweetedTweet")
    if isinstance(rt_raw, dict):
        normalized["retweeted_tweet"] = normalize_socialdata_tweet(rt_raw)

    qt_raw = raw.get("quoted_status") or raw.get("quoted_tweet") or raw.get("quotedTweet")
    if isinstance(qt_raw, dict):
        normalized["quoted_tweet"] = normalize_socialdata_tweet(qt_raw)

    art_raw = raw.get("article")
    if isinstance(art_raw, dict) and art_raw:
        normalized["article"] = _normalize_article_dict(art_raw)

    return normalized


def _extract_tweet_list(payload: Any, *keys: str) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        for key in keys:
            val = payload.get(key)
            if isinstance(val, list):
                return [item for item in val if isinstance(item, dict)]
    return []


def _normalize_member_dict(item: dict[str, Any]) -> dict[str, Any] | None:
    handle = str(
        _pick_first_present(item, "screen_name", "userName", "username", "handle") or ""
    ).lstrip("@").strip()
    if not handle:
        return None
    metrics = item.get("public_metrics") if isinstance(item.get("public_metrics"), dict) else {}
    followers = _int_or_zero(
        _pick_first_present(item, "followers_count", "followersCount", "followers")
        if _pick_first_present(item, "followers_count", "followersCount", "followers") is not None
        else metrics.get("followers_count")
    )
    name = str(_pick_first_present(item, "name", "display_name") or handle).strip() or handle
    return {
        "id": str(_pick_first_present(item, "id_str", "id", "rest_id") or "").strip(),
        "handle": handle,
        "name": name,
        "bio": str(_pick_first_present(item, "description", "bio") or "").strip(),
        "followers": followers,
    }


def fetch_socialdata_list_page(
    list_id: str,
    api_key: str,
    *,
    cursor: str = "",
    session_getter: Callable[[], requests.Session] | None = None,
) -> tuple[list[dict[str, Any]], str, bool]:
    """Fetch one page of tweets from a SocialData list endpoint."""
    params: dict[str, str] = {"cursor": cursor} if cursor else {}
    resp = _provider_get(
        f"{SOCIALDATA_BASE}/twitter/list/{list_id}/tweets",
        provider="socialdata",
        headers=_socialdata_headers(api_key),
        api_key=api_key,
        params=params,
        timeout=25,
        max_attempts=4,
        session_getter=session_getter,
    )
    if resp.status_code >= 400:
        raise RuntimeError(format_http_error("socialdata", resp.status_code, resp.text, api_key))
    data = resp.json()
    raw_tweets = _extract_tweet_list(data, "tweets", "data")
    normalized = [normalize_socialdata_tweet(t) for t in raw_tweets]
    if not isinstance(data, dict):
        return normalized, "", False
    next_cursor = str(data.get("next_cursor") or data.get("nextCursor") or "").strip()
    has_next = bool(data.get("has_next_page", data.get("hasNextPage", bool(next_cursor)))) and bool(next_cursor)
    return normalized, next_cursor, has_next


def fetch_socialdata_list_members(
    list_id: str,
    api_key: str,
    *,
    max_pages: int = 50,
    session_getter: Callable[[], requests.Session] | None = None,
) -> list[dict[str, Any]]:
    """Fetch and deduplicate all members of a public X List via SocialData."""
    members: list[dict[str, Any]] = []
    seen_handles: set[str] = set()
    seen_cursors: set[str] = set()
    cursor = ""

    for _ in range(max(1, int(max_pages))):
        params: dict[str, str] = {"cursor": cursor} if cursor else {}
        resp = _provider_get(
            f"{SOCIALDATA_BASE}/twitter/list/{list_id}/members",
            provider="socialdata",
            headers=_socialdata_headers(api_key),
            api_key=api_key,
            params=params,
            timeout=25,
            max_attempts=4,
            session_getter=session_getter,
        )
        if resp.status_code >= 400:
            raise RuntimeError(format_http_error("socialdata", resp.status_code, resp.text, api_key))
        data = resp.json()
        raw_members = _extract_tweet_list(data, "users", "members", "data")
        if not raw_members:
            break
        for item in raw_members:
            norm = _normalize_member_dict(item)
            if not norm:
                continue
            h_low = norm["handle"].lower()
            if h_low in seen_handles:
                continue
            seen_handles.add(h_low)
            members.append(norm)
        if not isinstance(data, dict):
            break
        next_cursor = str(data.get("next_cursor") or data.get("nextCursor") or "").strip()
        has_next = bool(data.get("has_next_page", data.get("hasNextPage", bool(next_cursor))))
        if not has_next or not next_cursor or next_cursor in seen_cursors:
            break
        seen_cursors.add(next_cursor)
        cursor = next_cursor

    return members


def fetch_socialdata_tweet_by_id(
    tweet_id: str,
    api_key: str,
    *,
    session_getter: Callable[[], requests.Session] | None = None,
) -> dict[str, Any] | None:
    """Hydrate a single tweet via SocialData (/twitter/tweets/{id}, fallback /twitter/tweet/{id} on 404)."""
    headers = _socialdata_headers(api_key)
    for path in (f"/twitter/tweets/{tweet_id}", f"/twitter/tweet/{tweet_id}"):
        resp = _provider_get(
            f"{SOCIALDATA_BASE}{path}",
            provider="socialdata",
            headers=headers,
            api_key=api_key,
            timeout=20,
            max_attempts=2,
            session_getter=session_getter,
        )
        if resp.status_code == 404:
            continue
        if resp.status_code >= 400:
            raise RuntimeError(format_http_error("socialdata", resp.status_code, resp.text, api_key))
        data = resp.json()
        if isinstance(data, dict):
            raw_obj = data.get("tweet") if isinstance(data.get("tweet"), dict) else data.get("data")
            target = raw_obj if isinstance(raw_obj, dict) else data
            return normalize_socialdata_tweet(target)
        return None
    return None


def fetch_socialdata_article(
    article_or_tweet_id: str,
    api_key: str,
    *,
    session_getter: Callable[[], requests.Session] | None = None,
) -> dict[str, Any] | None:
    """Fetch X Article via SocialData v2 Markdown endpoint first, falling back to v1."""
    headers = _socialdata_headers(api_key)

    try:
        resp_v2 = _provider_get(
            f"{SOCIALDATA_BASE}/v2/twitter/article/{article_or_tweet_id}",
            provider="socialdata",
            headers=headers,
            api_key=api_key,
            timeout=25,
            max_attempts=2,
            session_getter=session_getter,
        )
        if resp_v2.status_code == 200:
            data_v2 = resp_v2.json()
            if isinstance(data_v2, dict):
                inner = data_v2.get("article") if isinstance(data_v2.get("article"), dict) else data_v2.get("data")
                cand = dict(inner) if isinstance(inner, dict) else dict(data_v2)
                for top_key in ("title", "markdown", "plain_text", "plainText", "body", "content_state", "contentState", "contents", "blocks"):
                    if data_v2.get(top_key) and not cand.get(top_key):
                        cand[top_key] = data_v2[top_key]
                norm = _normalize_article_dict(cand)
                if extract_article_text(norm)[1]:
                    return norm
    except (requests.RequestException, ValueError, RuntimeError):
        pass

    resp_v1 = _provider_get(
        f"{SOCIALDATA_BASE}/twitter/article/{article_or_tweet_id}",
        provider="socialdata",
        headers=headers,
        api_key=api_key,
        timeout=25,
        max_attempts=2,
        session_getter=session_getter,
    )
    if resp_v1.status_code == 404:
        return None
    if resp_v1.status_code >= 400:
        raise RuntimeError(format_http_error("socialdata", resp_v1.status_code, resp_v1.text, api_key))
    data_v1 = resp_v1.json()
    if isinstance(data_v1, dict):
        inner = data_v1.get("article") if isinstance(data_v1.get("article"), dict) else data_v1.get("data")
        cand = inner if isinstance(inner, dict) else data_v1
        return _normalize_article_dict(cand) if cand else None
    return None


def fetch_socialdata_thread(
    tweet_id: str,
    api_key: str,
    *,
    author_handle: str | None = None,
    conversation_id: str | None = None,
    session_getter: Callable[[], requests.Session] | None = None,
) -> list[dict[str, Any]]:
    """Fetch chronological thread tweets via SocialData, falling back to conversation search on 404/5xx."""
    headers = _socialdata_headers(api_key)
    resp = _provider_get(
        f"{SOCIALDATA_BASE}/twitter/thread/{tweet_id}",
        provider="socialdata",
        headers=headers,
        api_key=api_key,
        timeout=18,
        max_attempts=3,
        session_getter=session_getter,
    )
    if resp.status_code == 200:
        raw_items = _extract_tweet_list(resp.json(), "tweets", "thread", "data")
        return [normalize_socialdata_tweet(item) for item in raw_items]

    if resp.status_code >= 500 or resp.status_code == 404:
        conv_target = str(conversation_id or tweet_id).strip()
        clean_handle = str(author_handle or "").lstrip("@").strip()
        if conv_target:
            query = (
                f"conversation_id:{conv_target} from:{clean_handle}"
                if clean_handle
                else f"conversation_id:{conv_target}"
            )
            search_resp = _provider_get(
                f"{SOCIALDATA_BASE}/twitter/search",
                provider="socialdata",
                headers=headers,
                api_key=api_key,
                params={"query": query, "type": "Latest"},
                timeout=18,
                max_attempts=2,
                session_getter=session_getter,
            )
            if search_resp.status_code == 200:
                raw_items = _extract_tweet_list(search_resp.json(), "tweets", "data")
                return [normalize_socialdata_tweet(item) for item in raw_items]
    return []


def fetch_socialdata_comments(
    tweet_id: str,
    api_key: str,
    *,
    conversation_id: str | None = None,
    session_getter: Callable[[], requests.Session] | None = None,
) -> list[dict[str, Any]]:
    """Fetch reply comments via SocialData, falling back to conversation_id search on upstream 5xx."""
    headers = _socialdata_headers(api_key)
    resp = _provider_get(
        f"{SOCIALDATA_BASE}/twitter/tweets/{tweet_id}/comments",
        provider="socialdata",
        headers=headers,
        api_key=api_key,
        timeout=18,
        max_attempts=3,
        session_getter=session_getter,
    )
    if resp.status_code == 200:
        raw_items = _extract_tweet_list(resp.json(), "tweets", "comments", "replies", "data")
        return [normalize_socialdata_tweet(item) for item in raw_items]

    # Secondary route: X SearchTimeline backend often stays healthy when TweetDetail /comments hits 500.
    if resp.status_code >= 500 or resp.status_code == 404:
        conv_target = str(conversation_id or tweet_id).strip()
        if conv_target:
            search_resp = _provider_get(
                f"{SOCIALDATA_BASE}/twitter/search",
                provider="socialdata",
                headers=headers,
                api_key=api_key,
                params={"query": f"conversation_id:{conv_target}", "type": "Top"},
                timeout=18,
                max_attempts=2,
                session_getter=session_getter,
            )
            if search_resp.status_code == 200:
                raw_items = _extract_tweet_list(search_resp.json(), "tweets", "data")
                return [normalize_socialdata_tweet(item) for item in raw_items]
    return []


def normalize_x_v2_tweets(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize an Official X API v2 response payload (joining includes.users and includes.tweets)."""
    if not isinstance(payload, dict):
        return []
    raw_data = payload.get("data")
    if not isinstance(raw_data, list):
        return []

    includes = payload.get("includes") if isinstance(payload.get("includes"), dict) else {}
    users_by_id: dict[str, dict[str, Any]] = {}
    for user in includes.get("users") or []:
        if isinstance(user, dict) and user.get("id"):
            users_by_id[str(user["id"])] = user

    tweets_by_id: dict[str, dict[str, Any]] = {}
    for tw in includes.get("tweets") or []:
        if isinstance(tw, dict) and tw.get("id"):
            tweets_by_id[str(tw["id"])] = tw

    def _norm_one(raw: dict[str, Any], depth: int = 0) -> dict[str, Any]:
        tid = str(raw.get("id") or "").strip()
        author_id = str(raw.get("author_id") or "").strip()
        user = users_by_id.get(author_id) or {}
        handle = str(user.get("username") or "").lstrip("@").strip()
        author = {
            "id": author_id,
            "userName": handle,
            "name": str(user.get("name") or handle).strip(),
            "description": str(user.get("description") or "").strip(),
        }

        note_obj = raw.get("note_tweet") if isinstance(raw.get("note_tweet"), dict) else None
        note_text = str(note_obj.get("text") or "").strip() if note_obj else ""
        raw_text = str(raw.get("text") or "")
        full_text = note_text if len(note_text) > len(raw_text) else raw_text

        metrics = raw.get("public_metrics") if isinstance(raw.get("public_metrics"), dict) else {}
        refs = raw.get("referenced_tweets") if isinstance(raw.get("referenced_tweets"), list) else []

        retweeted_obj: dict[str, Any] | None = None
        quoted_obj: dict[str, Any] | None = None
        in_reply_to_id = ""
        is_reply = False
        for ref in refs:
            if not isinstance(ref, dict):
                continue
            r_type = str(ref.get("type") or "")
            r_id = str(ref.get("id") or "").strip()
            if not r_id:
                continue
            if r_type == "retweeted":
                inc = tweets_by_id.get(r_id)
                retweeted_obj = _norm_one(inc, depth + 1) if (inc and depth < 2) else {"id": r_id}
            elif r_type == "quoted":
                inc = tweets_by_id.get(r_id)
                quoted_obj = _norm_one(inc, depth + 1) if (inc and depth < 2) else {"id": r_id}
            elif r_type == "replied_to":
                in_reply_to_id = r_id
                is_reply = True

        in_reply_to_uid = str(raw.get("in_reply_to_user_id") or "").strip()
        in_reply_to_user = users_by_id.get(in_reply_to_uid) or {}
        in_reply_to_username = str(in_reply_to_user.get("username") or "").lstrip("@").strip()
        conv_id = str(raw.get("conversation_id") or tid).strip()
        url = f"https://x.com/{handle}/status/{tid}" if handle and tid else ""

        normalized: dict[str, Any] = {
            "id": tid,
            "url": url,
            "text": full_text,
            "createdAt": str(raw.get("created_at") or "").strip(),
            "author": author,
            "likeCount": _int_or_zero(metrics.get("like_count")),
            "replyCount": _int_or_zero(metrics.get("reply_count")),
            "retweetCount": _int_or_zero(metrics.get("retweet_count")),
            "quoteCount": _int_or_zero(metrics.get("quote_count")),
            "conversationId": conv_id,
            "isReply": is_reply,
            "entities": raw.get("entities") if isinstance(raw.get("entities"), dict) else {},
        }
        if in_reply_to_id:
            normalized["inReplyToId"] = in_reply_to_id
        if in_reply_to_uid:
            normalized["inReplyToUserId"] = in_reply_to_uid
        if in_reply_to_username:
            normalized["inReplyToUsername"] = in_reply_to_username
        if note_obj:
            normalized["note_tweet"] = note_obj
        if retweeted_obj is not None:
            normalized["retweeted_tweet"] = retweeted_obj
        if quoted_obj is not None:
            normalized["quoted_tweet"] = quoted_obj
        art_raw = raw.get("article")
        if isinstance(art_raw, dict) and art_raw:
            normalized["article"] = _normalize_article_dict(art_raw)
        return normalized

    return [_norm_one(item) for item in raw_data if isinstance(item, dict)]


def fetch_x_v2_list_page(
    list_id: str,
    bearer_token: str,
    *,
    pagination_token: str = "",
    max_results: int = 100,
    session_getter: Callable[[], requests.Session] | None = None,
) -> tuple[list[dict[str, Any]], str, bool]:
    """Fetch one page of tweets from Official X API v2 /2/lists/{list_id}/tweets."""
    params: dict[str, Any] = {
        "max_results": max(1, min(100, int(max_results))),
        "tweet.fields": _X_V2_TWEET_FIELDS,
        "expansions": _X_V2_EXPANSIONS,
        "user.fields": _X_V2_USER_FIELDS,
    }
    if pagination_token:
        params["pagination_token"] = pagination_token

    resp = _provider_get(
        f"{X_API_V2_BASE}/lists/{list_id}/tweets",
        provider="x_api_v2",
        headers=_x_v2_headers(bearer_token),
        api_key=bearer_token,
        params=params,
        timeout=25,
        max_attempts=4,
        session_getter=session_getter,
    )
    if resp.status_code >= 400:
        raise RuntimeError(format_http_error("x_api_v2", resp.status_code, resp.text, bearer_token))
    data = resp.json()
    normalized = normalize_x_v2_tweets(data)
    meta = data.get("meta") if isinstance(data, dict) and isinstance(data.get("meta"), dict) else {}
    next_token = str(meta.get("next_token") or "").strip()
    return normalized, next_token, bool(next_token)


def fetch_x_v2_list_members(
    list_id: str,
    bearer_token: str,
    *,
    max_pages: int = 50,
    session_getter: Callable[[], requests.Session] | None = None,
) -> list[dict[str, Any]]:
    """Fetch and deduplicate all members of a public X List via Official X API v2."""
    members: list[dict[str, Any]] = []
    seen_handles: set[str] = set()
    seen_tokens: set[str] = set()
    pagination_token = ""

    for _ in range(max(1, int(max_pages))):
        params: dict[str, Any] = {
            "max_results": 100,
            "user.fields": _X_V2_USER_FIELDS,
        }
        if pagination_token:
            params["pagination_token"] = pagination_token
        resp = _provider_get(
            f"{X_API_V2_BASE}/lists/{list_id}/members",
            provider="x_api_v2",
            headers=_x_v2_headers(bearer_token),
            api_key=bearer_token,
            params=params,
            timeout=25,
            max_attempts=4,
            session_getter=session_getter,
        )
        if resp.status_code >= 400:
            raise RuntimeError(format_http_error("x_api_v2", resp.status_code, resp.text, bearer_token))
        data = resp.json()
        raw_members = _extract_tweet_list(data, "data")
        if not raw_members:
            break
        for item in raw_members:
            norm = _normalize_member_dict(item)
            if not norm:
                continue
            h_low = norm["handle"].lower()
            if h_low in seen_handles:
                continue
            seen_handles.add(h_low)
            members.append(norm)
        meta = data.get("meta") if isinstance(data, dict) and isinstance(data.get("meta"), dict) else {}
        next_token = str(meta.get("next_token") or "").strip()
        if not next_token or next_token in seen_tokens:
            break
        seen_tokens.add(next_token)
        pagination_token = next_token

    return members


def fetch_x_v2_conversation_tweets(
    conversation_id: str,
    bearer_token: str,
    *,
    author_handle: str | None = None,
    max_results: int = 20,
    session_getter: Callable[[], requests.Session] | None = None,
) -> list[dict[str, Any]]:
    """Search recent conversation tweets via Official X API v2 /2/tweets/search/recent."""
    clean_handle = str(author_handle or "").lstrip("@").strip()
    if clean_handle:
        query = f"conversation_id:{conversation_id} from:{clean_handle}"
    else:
        query = f"conversation_id:{conversation_id} -is:retweet"
    params: dict[str, Any] = {
        "query": query,
        "max_results": max(10, min(100, int(max_results))),
        "tweet.fields": _X_V2_TWEET_FIELDS,
        "expansions": _X_V2_EXPANSIONS,
        "user.fields": _X_V2_USER_FIELDS,
    }
    resp = _provider_get(
        f"{X_API_V2_BASE}/tweets/search/recent",
        provider="x_api_v2",
        headers=_x_v2_headers(bearer_token),
        api_key=bearer_token,
        params=params,
        timeout=18,
        max_attempts=2,
        session_getter=session_getter,
    )
    if resp.status_code >= 400:
        return []
    return normalize_x_v2_tweets(resp.json())
