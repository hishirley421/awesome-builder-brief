"""Normalize X post, Note Tweet, quote, thread cue, and X Article payloads across X backends."""

from __future__ import annotations

import html
import re
from typing import Any
from urllib.parse import urlsplit

from builder_brief.io_utils import url_key

_TCO_RE = re.compile(r"https?://t\.co/[A-Za-z0-9]+")
_X_ARTICLE_URL_RE = re.compile(
    r"https?://(?:www\.)?(?:x|twitter)\.com/i/article/\d+\S*",
    re.IGNORECASE,
)

_SKIP_EXT_HOSTS = (
    "x.com",
    "twitter.com",
    "t.co",
    "twimg.com",
    "youtube.com",
    "youtu.be",
    "instagram.com",
    "tiktok.com",
)
_SKIP_EXT_SUFFIXES = (
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".mp4",
    ".mov",
    ".pdf",
    ".zip",
)
_THREAD_CUE_RE = re.compile(
    r"(?:(?:^|[\s(])1/\d*\b|🧵|\ba\s+thread\b|\bthread\s*[:👇↓]|[👇↓]\s*$|"
    r"\b(?:here\s+goes\.|thread\s+below|breakdown\s+below|some\s+thoughts\s+below)\b)",
    re.IGNORECASE,
)


def extract_url_pairs(tweet_obj: dict[str, Any]) -> list[tuple[str, str]]:
    """Extract deduplicated (tco_url, expanded_url) pairs across tweet entity containers."""
    if not isinstance(tweet_obj, dict):
        return []

    entity_containers: list[dict[str, Any]] = []
    for key in ("entities", "extendedEntities", "extended_entities"):
        ent = tweet_obj.get(key)
        if isinstance(ent, dict):
            entity_containers.append(ent)

    for note_key in ("note_tweet", "noteTweet"):
        note = tweet_obj.get(note_key)
        if isinstance(note, dict):
            res = note.get("note_tweet_results") or note.get("noteTweetResults")
            if isinstance(res, dict) and isinstance(res.get("result"), dict):
                note = res["result"]
            for ek in ("entity_set", "entitySet", "entities"):
                ent = note.get(ek)
                if isinstance(ent, dict):
                    entity_containers.append(ent)

    for ext_key in ("extended_tweet", "extendedTweet"):
        ext = tweet_obj.get(ext_key)
        if isinstance(ext, dict) and isinstance(ext.get("entities"), dict):
            entity_containers.append(ext["entities"])

    pairs: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for ent in entity_containers:
        urls = ent.get("urls") or []
        if not isinstance(urls, list):
            continue
        for item in urls:
            if not isinstance(item, dict):
                continue
            tco = str(item.get("url") or "").strip()
            dest = str(item.get("expanded_url") or item.get("expandedUrl") or "").strip()
            if (tco or dest) and (tco, dest) not in seen:
                seen.add((tco, dest))
                pairs.append((tco, dest))
    return pairs


def _extract_note_tweet_text(tweet_obj: dict[str, Any]) -> str:
    """Extract the longest Note Tweet or extended tweet body when present."""
    if not isinstance(tweet_obj, dict):
        return ""
    candidates: list[str] = []
    for note_key in ("note_tweet", "noteTweet"):
        note = tweet_obj.get(note_key)
        if isinstance(note, str) and note.strip():
            candidates.append(note.strip())
        elif isinstance(note, dict):
            res = note.get("note_tweet_results") or note.get("noteTweetResults")
            if isinstance(res, dict) and isinstance(res.get("result"), dict):
                res_txt = res["result"].get("text")
                if isinstance(res_txt, str) and res_txt.strip():
                    candidates.append(res_txt.strip())
            for fk in ("text", "fullText", "full_text"):
                val = note.get(fk)
                if isinstance(val, str) and val.strip():
                    candidates.append(val.strip())
    for ext_key in ("extended_tweet", "extendedTweet"):
        ext = tweet_obj.get(ext_key)
        if isinstance(ext, dict):
            for fk in ("full_text", "fullText", "text"):
                val = ext.get(fk)
                if isinstance(val, str) and val.strip():
                    candidates.append(val.strip())
    return max(candidates, key=len) if candidates else ""


def extract_tweet_raw_text(tweet_obj: dict[str, Any]) -> str:
    """Return the fullest raw text across note_tweet, extended_tweet, fullText, and text."""
    if not isinstance(tweet_obj, dict):
        return ""
    candidates: list[str] = []
    note_txt = _extract_note_tweet_text(tweet_obj)
    if note_txt:
        candidates.append(note_txt)
    for fk in ("fullText", "full_text", "text"):
        val = tweet_obj.get(fk)
        if isinstance(val, str) and val.strip():
            candidates.append(val.strip())
    return max(candidates, key=len) if candidates else ""


def looks_truncated_tweet(tweet_obj: dict[str, Any]) -> bool:
    """Detect Note Tweets or long posts truncated around 280 chars in list responses."""
    if not isinstance(tweet_obj, dict) or has_x_article(tweet_obj):
        return False
    note_txt = _extract_note_tweet_text(tweet_obj)
    if len(note_txt) > 300:
        return False
    raw = extract_tweet_raw_text(tweet_obj)
    cleaned = _TCO_RE.sub("", raw).strip()
    if not cleaned:
        return False
    explicit_note = bool(
        tweet_obj.get("isNoteTweet")
        or tweet_obj.get("is_note_tweet")
        or tweet_obj.get("truncated")
    )
    if explicit_note and len(cleaned) <= 320:
        return True
    if (cleaned.endswith("…") or cleaned.endswith("...")) and 200 <= len(cleaned) <= 310:
        return True
    return False


def looks_like_thread_start(text: str) -> bool:
    """Detect explicit self-thread opening cues (1/, spool emoji, 'thread:', etc.)."""
    return bool(_THREAD_CUE_RE.search(text or ""))


def has_x_article(tweet_obj: dict[str, Any]) -> bool:
    """Return True if the tweet carries an embedded X Article object or article URL."""
    if not isinstance(tweet_obj, dict):
        return False
    if isinstance(tweet_obj.get("article"), dict) and tweet_obj["article"]:
        return True
    for _, dest in extract_url_pairs(tweet_obj):
        if _X_ARTICLE_URL_RE.search(dest):
            return True
    return False


def _collect_article_blocks(items: object) -> list[str]:
    """Recursively collect paragraph strings from X Article block structures."""
    if not isinstance(items, list):
        return []
    paras: list[str] = []
    for blk in items:
        if isinstance(blk, str):
            t = blk.strip()
            if t:
                paras.append(t)
        elif isinstance(blk, dict):
            heading = str(blk.get("heading") or blk.get("title") or "").strip()
            if heading:
                paras.append(heading)
            for fk in ("text", "content", "markdown", "value"):
                val = blk.get(fk)
                if isinstance(val, str) and val.strip():
                    paras.append(val.strip())
                    break
            for nested_key in ("blocks", "contents", "paragraphs", "children"):
                nested = blk.get(nested_key)
                if isinstance(nested, list):
                    paras.extend(_collect_article_blocks(nested))
            body_val = blk.get("body")
            if isinstance(body_val, str) and body_val.strip():
                paras.append(body_val.strip())
            elif isinstance(body_val, list):
                paras.extend(_collect_article_blocks(body_val))
    return paras


def _extract_article_body_only(article_obj: dict[str, Any] | None) -> tuple[str, str]:
    """Extract (title, body) strictly from full article content blocks without preview fallback."""
    if not isinstance(article_obj, dict):
        return "", ""
    title = str(article_obj.get("title") or "").strip()
    paras: list[str] = []
    for list_key in ("contents", "blocks", "paragraphs", "sections"):
        paras = _collect_article_blocks(article_obj.get(list_key))
        if paras:
            break
    if not paras:
        cs = article_obj.get("contentState") or article_obj.get("content_state")
        if isinstance(cs, dict):
            paras = _collect_article_blocks(cs.get("blocks"))
    if not paras:
        body_val = article_obj.get("body")
        if isinstance(body_val, list):
            paras = _collect_article_blocks(body_val)
        elif isinstance(body_val, str) and body_val.strip():
            return title, body_val.strip()
    if paras:
        return title, "\n".join(paras)
    for fk in ("fullText", "full_text", "plain_text", "plainText", "text", "markdown"):
        val = article_obj.get(fk)
        if isinstance(val, str) and val.strip():
            return title, val.strip()
    return title, ""


def has_complete_article_body(article_obj: dict[str, Any] | None, *, min_chars: int = 800) -> bool:
    """Return True only when inline article body contains non-preview content >= min_chars."""
    if not isinstance(article_obj, dict):
        return False
    _, body = _extract_article_body_only(article_obj)
    if not body:
        return False
    preview = str(article_obj.get("preview_text") or article_obj.get("previewText") or "").strip()
    if preview and body.strip() == preview:
        return False
    return len(body) >= min_chars


def extract_article_text(article_obj: dict[str, Any] | None) -> tuple[str, str]:
    """Extract (title, full_text) from an X Article object, falling back to preview_text."""
    if not isinstance(article_obj, dict):
        return "", ""
    title, body = _extract_article_body_only(article_obj)
    if body:
        return title, body
    fallback = article_obj.get("preview_text") or article_obj.get("previewText") or ""
    return title, str(fallback).strip()


def expand_tweet_text(
    raw_text: str,
    url_pairs: list[tuple[str, str]],
    *,
    strip_x_article: bool = False,
) -> str:
    """Expand t.co URLs, unescape HTML entities, strip leftover t.co tokens, and normalize whitespace."""
    text = (raw_text or "").strip()
    for tco, dest in url_pairs:
        if tco and dest and tco in text:
            text = text.replace(tco, dest)
    text = html.unescape(text)
    text = _TCO_RE.sub("", text)
    if strip_x_article:
        text = _X_ARTICLE_URL_RE.sub("", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    return "\n".join(ln.rstrip() for ln in text.splitlines()).strip()


def extract_quoted_tweet_info(tweet_obj: dict[str, Any]) -> dict[str, str] | None:
    """Extract normalized quoted tweet metadata and text, or None if absent."""
    if not isinstance(tweet_obj, dict):
        return None
    qt = tweet_obj.get("quoted_tweet") or tweet_obj.get("quotedTweet") or tweet_obj.get("quoted_status")
    if not isinstance(qt, dict):
        return None
    q_author = qt.get("author") or qt.get("user") or {}
    q_user = (
        str(q_author.get("userName") or q_author.get("username") or q_author.get("screen_name") or "")
        .lstrip("@")
        .strip()
        or "unknown"
    )
    q_name = str(q_author.get("name") or q_user).strip()
    q_id = str(qt.get("id") or qt.get("id_str") or "").strip()
    q_url = str(qt.get("url") or qt.get("twitterUrl") or "").strip()
    if not q_url and q_user != "unknown" and q_id:
        q_url = f"https://x.com/{q_user}/status/{q_id}"
    q_text = (
        expand_tweet_text(
            extract_tweet_raw_text(qt),
            extract_url_pairs(qt),
            strip_x_article=has_x_article(qt),
        )
        .replace("\n", " ")
        .strip()[:1600]
    )
    if not q_text and not q_url:
        return None
    return {
        "id": q_id,
        "url": q_url,
        "author_handle": q_user,
        "author_name": q_name,
        "text": q_text,
    }


def format_tweet_text(tweet_obj: dict[str, Any]) -> str:
    """Normalize tweet text with expanded URLs, X Article header/lead, and quoted context."""
    if not isinstance(tweet_obj, dict):
        return ""
    has_art = has_x_article(tweet_obj)
    art = tweet_obj.get("article") if isinstance(tweet_obj.get("article"), dict) else None
    text = expand_tweet_text(
        extract_tweet_raw_text(tweet_obj),
        extract_url_pairs(tweet_obj),
        strip_x_article=has_art,
    )
    if art:
        a_title = str(art.get("title") or "").strip()
        a_preview = str(art.get("preview_text") or art.get("previewText") or "").strip()
        header = f"[X Article: {a_title}]" if a_title else "[X Article]"
        if a_preview and a_preview not in text:
            preview_snip = a_preview.replace("\n", " ")[:240]
            if text:
                text = f"{header} {text} | Lead: {preview_snip}".strip()
            else:
                text = f"{header} Lead: {preview_snip}".strip()
        elif a_title:
            text = f"{header} {text}".strip()

    qt_info = extract_quoted_tweet_info(tweet_obj)
    if qt_info is not None:
        text = f"{text}\n[Quoted @{qt_info['author_handle']} ({qt_info['url']})]: {qt_info['text']}".strip()
    return text


def extract_ext_urls(tweet_obj: dict[str, Any]) -> list[str]:
    """Extract deduplicated non-social, non-media external URLs from tweet and quoted tweet."""
    if not isinstance(tweet_obj, dict):
        return []
    sources: list[dict[str, Any]] = [tweet_obj]
    qt = tweet_obj.get("quoted_tweet") or tweet_obj.get("quotedTweet") or tweet_obj.get("quoted_status")
    if isinstance(qt, dict):
        sources.append(qt)

    seen: set[str] = set()
    out: list[str] = []
    for obj in sources:
        for _, dest in extract_url_pairs(obj):
            if not dest.startswith(("http://", "https://")):
                continue
            try:
                sp = urlsplit(dest)
                host = (sp.hostname or "").lower()
                path_low = (sp.path or "").lower()
            except Exception:
                continue
            if not host or any(host == h or host.endswith("." + h) for h in _SKIP_EXT_HOSTS):
                continue
            if path_low.endswith(_SKIP_EXT_SUFFIXES):
                continue
            uk = url_key(dest)
            if uk and uk not in seen:
                seen.add(uk)
                out.append(dest)
    return out
