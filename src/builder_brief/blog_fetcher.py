"""Stdlib RSS 2.0 / Atom 1.0 blog fetcher, hygiene funnel, paywall guard, and post-delivery state."""

from __future__ import annotations

import copy
import hashlib
import html
import json
import re
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib.parse import urljoin, urlsplit

from builder_brief.io_utils import (
    DEFAULT_BROWSER_UA,
    DEFAULT_LOCAL_RETENTION_DAYS,
    _decode_http_bytes,
    atomic_json_update,
    atomic_json_write,
    atomic_write_text,
    fetch_public_article_text,
    get_thread_session,
    html_to_text_with_links,
    parallel_map,
    prune_blog_cache,
    prune_local_digests,
    redact_secrets,
    resolve_tz,
    tz_now,
    url_key,
    validate_public_url,
)

DEFAULT_BLOG_PER_SOURCE_CAP = 3
BLOG_POOL_PER_SOURCE_CAP = 5
BLOG_SENT_URLS_KEEP_DAYS = 30
BLOG_RECENT_HEADLINES_KEEP_DAYS = 14
BLOG_CONTENT_MAX_CHARS = 12_000
BLOG_DEEP_MAX_CHARS = 24_000
BLOG_STEP1_EXCERPT_CHARS = 4_500
BLOG_STEP1_TOTAL_CHAR_BUDGET = 90_000
BLOG_EXCERPT_MIN_CHARS = 1_200
BLOG_PAYWALL_CHECK_MAX_CHARS = 2_500
BLOG_BURST_THRESHOLD = 5
BLOG_FEED_MAX_BYTES = 4 * 1024 * 1024
_MAX_REDIRECT_HOPS = 5

_XML_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_XML_DTD_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_HTML_TAG_RE = re.compile(r"(?s)<[^>]+>")
_WS_RE = re.compile(r"\s+")
_TITLE_NORM_RE = re.compile(r"[^a-z0-9\u4e00-\u9fff]+")

_STRONG_PAYWALL_PATTERNS = (
    ("paid subscribers", re.compile(r"\b(?:this post is for paid subscribers|for paid subscribers only|already a paid subscriber|become a paid subscriber)\b", re.IGNORECASE)),
    ("subscribe to continue", re.compile(r"\b(?:subscribe to continue reading|subscribe to read the rest)\b", re.IGNORECASE)),
    ("upgrade to paid", re.compile(r"\b(?:upgrade to paid|unlock this post|members[- ]only (?:post|story))\b", re.IGNORECASE)),
)
_SHORT_PAYWALL_PATTERNS = _STRONG_PAYWALL_PATTERNS + (
    ("paid subscribers", re.compile(r"\bpaid subscribers\b", re.IGNORECASE)),
    ("read the rest", re.compile(r"\bread the rest of this (?:post|story|article)\b", re.IGNORECASE)),
)

_LAB_PR_TITLE_PATTERNS = (
    ("newsletter", re.compile(r"\bnewsletter\b", re.IGNORECASE)),
    ("whats_new", re.compile(r"^what['\u2019]s new in\b", re.IGNORECASE)),
    ("event_recap", re.compile(r"^everything we shipped at\b|\bhackathon\b|\bwebinar\b", re.IGNORECASE)),
    (
        "ga_or_beta_pr",
        re.compile(
            r"\bis now (?:generally available|in (?:public |private )?beta|available on)\b"
            r"|\bnow in (?:public |private )?beta\b|\bis generally available\b",
            re.IGNORECASE,
        ),
    ),
    (
        "partner_case_pr",
        re.compile(
            r"\bpartner network\b|\bpowered by\b.+\bat\b|\bjoins the\b.+\bleaderboard\b"
            r"|\baccelerating\b.+\bbeta development\b|\bbusiness value of\b",
            re.IGNORECASE,
        ),
    ),
    (
        "product_intro_pitch",
        re.compile(r"^(?:introducing|meet)\b.+\b(?:your ai|now in beta|for enterprise)\b", re.IGNORECASE),
    ),
)
_LAB_PR_SLUG_RE = re.compile(r"\b(?:hackathon|webinar|partner-network|newsletter)\b|powered-by-.+-at-", re.IGNORECASE)
_LAB_PR_BODY_PATTERNS = (
    ("ga_or_beta_pr", _LAB_PR_TITLE_PATTERNS[3][1]),
    ("partner_case_pr", _LAB_PR_TITLE_PATTERNS[4][1]),
)

_MD_LINK_RE = re.compile(r"(?<!!)\[([^\]]*)\]\((https?://[^)\s]+)(?:\s+[\"'][^\"']*[\"'])?\)")
_HEADING_RE = re.compile(r"^(#{2,3})\s+(.+?)\s*$")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")
_BOILERPLATE_HEADINGS = frozenset(
    {
        "weekly overview",
        "article briefs",
        "sources",
        "more from this week",
        "worth skimming",
        "30-second scan",
        "本周总览",
        "文章导读",
        "深度精读",
        "数据来源",
        "来源",
    }
)


def _normalize_utc_now(now: datetime | None) -> datetime:
    if now is None:
        return tz_now("UTC").astimezone(timezone.utc)
    return now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc)


def _strip_html(raw: str) -> str:
    if not raw:
        return ""
    return _WS_RE.sub(" ", html.unescape(_HTML_TAG_RE.sub(" ", raw))).strip()


def _plain_prose_len(text: str) -> int:
    """Measure visible prose length excluding Markdown hyperlink targets so URLs never mask short excerpts."""
    if not text:
        return 0
    return len(_MD_LINK_RE.sub(r"\1", text).strip())


def _parse_datetime(raw: Any) -> datetime | None:
    if isinstance(raw, datetime):
        return raw.astimezone(timezone.utc) if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    if not isinstance(raw, str):
        return None
    s = raw.strip()
    if not s:
        return None
    iso = s[:-1] + "+00:00" if s.endswith(("Z", "z")) else s
    try:
        dt = datetime.fromisoformat(iso)
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(s)
        return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        pass
    for fmt in ("%Y-%m-%d", "%B %d, %Y", "%b %d, %Y"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return None


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower() if "}" in tag else tag.lower()


def _title_from_slug(url: str) -> str:
    if not url:
        return ""
    try:
        path = urlsplit(url).path.strip("/")
    except ValueError:
        return ""
    if not path:
        return ""
    last = path.rsplit("/", 1)[-1]
    last = re.sub(r"\.(?:html?|php|aspx?|md)$", "", last, flags=re.IGNORECASE)
    words = [w for w in re.split(r"[-_]+", last) if w]
    if not words:
        return ""
    return " ".join(w.capitalize() if w.islower() else w for w in words)


def _normalize_title_key(title: str) -> str:
    return _TITLE_NORM_RE.sub("", (title or "").lower()).strip()


def _is_official_hf_style_path(url: str) -> bool:
    """Return True when path is /blog/<slug> or /blog/huggingface/<slug> vs third-party /blog/<org>/<slug>."""
    try:
        segments = [seg for seg in urlsplit(url).path.split("/") if seg]
    except ValueError:
        return False
    if not segments:
        return False
    if segments[0].lower() == "blog":
        if len(segments) <= 2:
            return True
        if len(segments) == 3 and segments[1].lower() == "huggingface":
            return True
        return False
    return len(segments) <= 2


def is_lab_pr_or_promo(item: dict[str, Any], *, blog_cfg: dict[str, Any] | None = None) -> tuple[bool, str]:
    """Conservative Layer-1 deterministic PR/product-update/category filter for official lab blogs only."""
    category = str(item.get("category") or (blog_cfg or {}).get("category") or "builder").strip().lower()
    if category != "lab":
        return False, ""

    cfg = blog_cfg or {}
    raw_cats = item.get("categories") or []
    item_cats = {str(c).strip().lower() for c in raw_cats if str(c).strip()}

    inc_cats = {str(c).strip().lower() for c in (cfg.get("include_categories") or []) if str(c).strip()}
    if inc_cats and item_cats and item_cats.isdisjoint(inc_cats):
        return True, f"category_excluded:{sorted(item_cats)[0]}"

    exc_cats = {str(c).strip().lower() for c in (cfg.get("exclude_categories") or []) if str(c).strip()}
    if exc_cats and not item_cats.isdisjoint(exc_cats):
        return True, f"category_excluded:{sorted(item_cats & exc_cats)[0]}"

    title = str(item.get("title") or "").strip()
    url = str(item.get("url") or "").strip()
    lead = str(item.get("rss_text") or item.get("content") or "").strip()[:260]

    for label, pat in _LAB_PR_TITLE_PATTERNS:
        if title and pat.search(title):
            return True, label

    if url:
        try:
            slug = urlsplit(url).path.lower()
        except ValueError:
            slug = url.lower()
        if _LAB_PR_SLUG_RE.search(slug):
            return True, "promo_url_slug"

    if lead:
        for label, pat in _LAB_PR_BODY_PATTERNS:
            if pat.search(lead):
                return True, label

    return False, ""


def _xml_element_text(elem: ET.Element) -> str:
    """Extract text/HTML content from an XML element, preserving nested XHTML children."""
    if len(elem) > 0:
        inner_parts: list[str] = []
        if elem.text:
            inner_parts.append(elem.text)
        for child in elem:
            inner_parts.append(ET.tostring(child, encoding="unicode", method="xml"))
        return "".join(inner_parts).strip()
    return (elem.text or "").strip()


def parse_feed_xml(xml_text: str, *, base_url: str = "") -> tuple[dict[str, str], list[dict[str, Any]]]:
    """Parse RSS 2.0, RDF, or Atom 1.0 XML into (feed_meta, entries) using Python stdlib only."""
    cleaned = _XML_CTRL_RE.sub("", xml_text or "").lstrip("\ufeff").strip()
    if not cleaned:
        raise ValueError("Empty feed XML")
    if _XML_DTD_RE.search(cleaned):
        raise ValueError("Feed XML must not contain DOCTYPE or ENTITY declarations")
    root = ET.fromstring(cleaned.encode("utf-8"))
    root_name = _local_name(root.tag)

    feed_meta = {"title": "", "site_url": ""}
    entries: list[dict[str, Any]] = []

    if root_name == "feed":
        for child in root:
            ln = _local_name(child.tag)
            if ln == "title" and not feed_meta["title"]:
                feed_meta["title"] = _strip_html(_xml_element_text(child))
            elif ln == "link":
                rel = (child.attrib.get("rel") or "alternate").strip().lower()
                href = (child.attrib.get("href") or "").strip()
                if href and (rel == "alternate" or not feed_meta["site_url"]):
                    feed_meta["site_url"] = urljoin(base_url, href) if base_url else href
            elif ln == "entry":
                title = link = pub = author = summary = content = ""
                categories: list[str] = []
                for sub in child:
                    sln = _local_name(sub.tag)
                    if sln == "title" and not title:
                        title = _strip_html(_xml_element_text(sub))
                    elif sln == "link":
                        rel = (sub.attrib.get("rel") or "alternate").strip().lower()
                        href = (sub.attrib.get("href") or "").strip()
                        if href and (rel == "alternate" or not link):
                            link = urljoin(base_url, href) if base_url else href
                    elif sln in ("published", "updated"):
                        if sln == "published" or not pub:
                            pub = (sub.text or "").strip()
                    elif sln == "author" and not author:
                        for a_sub in sub:
                            if _local_name(a_sub.tag) == "name" and (a_sub.text or "").strip():
                                author = _strip_html(a_sub.text or "")
                                break
                        if not author and (sub.text or "").strip():
                            author = _strip_html(sub.text or "")
                    elif sln == "category":
                        cat_val = _strip_html(sub.attrib.get("term") or sub.attrib.get("label") or sub.text or "")
                        if cat_val and cat_val not in categories:
                            categories.append(cat_val)
                    elif sln == "summary":
                        summary = _xml_element_text(sub)
                    elif sln == "content":
                        content = _xml_element_text(sub)

                if not link:
                    continue
                if not title:
                    title = _title_from_slug(link)
                if not title:
                    continue
                dt = _parse_datetime(pub)
                raw_body = content if len(content) >= len(summary) else summary
                rss_text = html_to_text_with_links(raw_body, base_url=link)
                entries.append(
                    {
                        "title": title,
                        "url": link,
                        "published_at": dt.isoformat() if dt else "",
                        "author": author,
                        "categories": categories,
                        "rss_text": rss_text,
                    }
                )
    else:
        channel = None
        for child in root:
            if _local_name(child.tag) == "channel":
                channel = child
                break
        if channel is not None:
            for child in channel:
                ln = _local_name(child.tag)
                if ln == "title" and not feed_meta["title"]:
                    feed_meta["title"] = _strip_html(child.text or "")
                elif ln == "link" and not feed_meta["site_url"] and (child.text or "").strip():
                    raw_site = (child.text or "").strip()
                    feed_meta["site_url"] = urljoin(base_url, raw_site) if base_url else raw_site

        item_nodes: list[ET.Element] = []
        if channel is not None:
            item_nodes.extend(c for c in channel if _local_name(c.tag) == "item")
        if not item_nodes:
            item_nodes.extend(c for c in root if _local_name(c.tag) == "item")

        for item in item_nodes:
            title = link = pub = author = desc = encoded = ""
            categories = []
            for sub in item:
                sln = _local_name(sub.tag)
                if sln == "title" and not title:
                    title = _strip_html(sub.text or "")
                elif sln == "link" and not link:
                    href = (sub.attrib.get("href") or sub.text or "").strip()
                    if href:
                        link = urljoin(base_url, href) if base_url else href
                elif sln in ("pubdate", "date", "published", "updated") and not pub:
                    pub = (sub.text or "").strip()
                elif sln in ("author", "creator") and not author:
                    author = _strip_html(sub.text or "")
                elif sln == "category":
                    cat_val = _strip_html(sub.attrib.get("term") or sub.text or "")
                    if cat_val and cat_val not in categories:
                        categories.append(cat_val)
                elif sln == "description":
                    desc = (sub.text or "").strip()
                elif sln == "encoded":
                    encoded = (sub.text or "").strip()

            if not link:
                continue
            if not title:
                title = _title_from_slug(link)
            if not title:
                continue
            dt = _parse_datetime(pub)
            raw_body = encoded if len(encoded) >= len(desc) else desc
            rss_text = html_to_text_with_links(raw_body, base_url=link)
            entries.append(
                {
                    "title": title,
                    "url": link,
                    "published_at": dt.isoformat() if dt else "",
                    "author": author,
                    "categories": categories,
                    "rss_text": rss_text,
                }
            )

    return feed_meta, entries


_NEXT_F_PUSH_RE = re.compile(r'self\.__next_f\.push\(\[\s*\d+\s*,\s*("(?:\\.|[^"\\])*")\s*\]\)', re.DOTALL)
_ANTHROPIC_ARTICLE_ANCHOR_RE = re.compile(
    r'<a\b[^>]*\bhref=["\'](/(?:research|engineering)/[A-Za-z0-9][A-Za-z0-9_-]{2,})["\'][^>]*>(.*?)</a>',
    re.IGNORECASE | re.DOTALL,
)
_ANTHROPIC_DATE_RE = re.compile(
    r"\b(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
    r"\s+\d{1,2},\s+20\d{2}\b|\b20\d{2}-\d{2}-\d{2}\b"
)
_ANTHROPIC_VALID_ARTICLE_TYPES = frozenset({"research", "engineering", "news"})


def _collect_anthropic_rsc_articles(
    node: Any,
    *,
    base_url: str,
    seen_keys: set[str],
    out: list[dict[str, Any]],
) -> None:
    stack: list[Any] = [node]
    while stack:
        cur = stack.pop()
        if isinstance(cur, list):
            stack.extend(reversed(cur))
            continue
        if not isinstance(cur, dict):
            continue
        if str(cur.get("_type") or "").strip().lower() == "article":
            cat_raw = cur.get("category")
            if isinstance(cat_raw, dict):
                cat_str = str(cat_raw.get("title") or cat_raw.get("name") or cat_raw.get("current") or "").strip().lower()
            else:
                cat_str = str(cat_raw or "").strip().lower()
            slug_raw = cur.get("slug")
            slug = (
                str(slug_raw.get("current") or "").strip()
                if isinstance(slug_raw, dict)
                else str(slug_raw or "").strip()
            )
            title = _strip_html(str(cur.get("title") or ""))
            pub_raw = str(cur.get("publishedOn") or cur.get("publishedAt") or "").strip()
            if cat_str == "engineering" and slug and title and pub_raw:
                art_type = str(cur.get("articleType") or "research").strip().lower()
                if art_type not in _ANTHROPIC_VALID_ARTICLE_TYPES:
                    art_type = "research"
                clean_slug = slug.lstrip("/")
                rel_path = f"/{clean_slug}" if clean_slug.startswith(("research/", "engineering/", "news/")) else f"/{art_type}/{clean_slug}"
                full_url = urljoin(base_url, rel_path)
                uk = url_key(full_url)
                if uk and uk not in seen_keys:
                    seen_keys.add(uk)
                    dt = _parse_datetime(pub_raw)
                    summary = _strip_html(str(cur.get("summary") or cur.get("description") or ""))
                    out.append(
                        {
                            "title": title,
                            "url": full_url,
                            "published_at": dt.isoformat() if dt else "",
                            "author": "",
                            "categories": ["Engineering"],
                            "rss_text": summary,
                        }
                    )
        stack.extend(cur.values())


def parse_anthropic_engineering_html(
    html_text: str,
    *,
    base_url: str = "https://www.anthropic.com/engineering",
) -> list[dict[str, Any]]:
    """Extract Engineering articles from Anthropic's official `/engineering` SSR/RSC HTML."""
    raw = str(html_text or "")
    if not raw.strip():
        return []

    seen_keys: set[str] = set()
    entries: list[dict[str, Any]] = []
    decoder = json.JSONDecoder()

    # 1. Primary: decode Next.js RSC self.__next_f.push([1,"..."]) chunks for Sanity article objects
    rsc_chunks: list[str] = []
    for m_push in _NEXT_F_PUSH_RE.finditer(raw):
        try:
            decoded_chunk = json.loads(m_push.group(1))
        except ValueError:
            continue
        if isinstance(decoded_chunk, str) and decoded_chunk:
            rsc_chunks.append(decoded_chunk)

    joined_rsc = "".join(rsc_chunks)
    if joined_rsc:
        for m_art in re.finditer(r'"_type"\s*:\s*"article"', joined_rsc):
            idx = m_art.start()
            search_end = idx
            floor = max(0, idx - 16_384)
            for _ in range(32):
                brace_start = joined_rsc.rfind("{", floor, search_end)
                if brace_start < 0:
                    break
                try:
                    obj, end_idx = decoder.raw_decode(joined_rsc, brace_start)
                except ValueError:
                    search_end = brace_start
                    continue
                if end_idx > idx:
                    _collect_anthropic_rsc_articles(obj, base_url=base_url, seen_keys=seen_keys, out=entries)
                    break
                search_end = brace_start

    if entries:
        return entries

    # 2. Secondary DOM fallback: scan rendered /research/ or /engineering/ anchor cards with nearby date
    for m_a in _ANTHROPIC_ARTICLE_ANCHOR_RE.finditer(raw):
        rel_href = m_a.group(1).strip()
        inner = m_a.group(2) or ""
        title = _strip_html(inner)
        if not title or len(title) < 4:
            continue
        full_url = urljoin(base_url, rel_href)
        uk = url_key(full_url)
        if not uk or uk in seen_keys:
            continue
        win_start = max(0, m_a.start() - 200)
        win_end = min(len(raw), m_a.end() + 300)
        m_date = _ANTHROPIC_DATE_RE.search(raw[win_start:win_end])
        dt = _parse_datetime(m_date.group(0)) if m_date else None
        if dt is None:
            continue
        seen_keys.add(uk)
        entries.append(
            {
                "title": title,
                "url": full_url,
                "published_at": dt.isoformat(),
                "author": "",
                "categories": ["Engineering"],
                "rss_text": "",
            }
        )
    return entries


def _fetch_public_document(
    url: str,
    *,
    accept: str,
    timeout: float = 15.0,
    max_bytes: int = BLOG_FEED_MAX_BYTES,
) -> tuple[str, str]:
    """Fetch a public RSS/Atom XML or HTML index document validating every redirect hop against SSRF."""
    deadline = time.monotonic() + float(timeout)
    current_url = (url or "").strip()
    session = get_thread_session(retry_429=True, read_retries=1)
    headers = {
        "User-Agent": DEFAULT_BROWSER_UA,
        "Accept": accept,
    }

    for _ in range(_MAX_REDIRECT_HOPS + 1):
        ok, reason = validate_public_url(current_url)
        if not ok:
            raise RuntimeError(f"Blocked feed URL {redact_secrets(current_url)}: {reason}")
        rem = deadline - time.monotonic()
        if rem <= 0:
            raise RuntimeError(f"Timed out fetching feed {redact_secrets(current_url)}")

        resp = session.get(
            current_url,
            headers=headers,
            timeout=rem,
            allow_redirects=False,
            stream=True,
        )
        try:
            status = int(getattr(resp, "status_code", 0) or 0)
            resp_headers = getattr(resp, "headers", None) or {}
            location = (
                (resp_headers.get("Location") or resp_headers.get("location"))
                if hasattr(resp_headers, "get")
                else None
            )
            if status in (301, 302, 303, 307, 308) and isinstance(location, str) and location.strip():
                current_url = urljoin(current_url, location.strip())
                continue
            if status != 200:
                raise RuntimeError(f"HTTP {status} fetching feed {redact_secrets(current_url)}")

            chunks: list[bytes] = []
            total = 0
            iter_fn = getattr(resp, "iter_content", None)
            if callable(iter_fn):
                for chunk in iter_fn(chunk_size=65536):
                    if time.monotonic() >= deadline:
                        raise RuntimeError(f"Timed out reading feed {redact_secrets(current_url)}")
                    if not chunk or not isinstance(chunk, (bytes, bytearray)):
                        continue
                    total += len(chunk)
                    if total > max_bytes:
                        raise RuntimeError(
                            f"Feed exceeded max size ({max_bytes} bytes) at {redact_secrets(current_url)}"
                        )
                    chunks.append(bytes(chunk))
            raw_bytes = b"".join(chunks)
            if not raw_bytes:
                fallback = getattr(resp, "content", b"")
                if isinstance(fallback, (bytes, bytearray)) and fallback:
                    if len(fallback) > max_bytes:
                        raise RuntimeError(
                            f"Feed exceeded max size ({max_bytes} bytes) at {redact_secrets(current_url)}"
                        )
                    raw_bytes = bytes(fallback)
                else:
                    fallback_text = getattr(resp, "text", "")
                    if isinstance(fallback_text, str) and fallback_text:
                        return fallback_text, current_url
            ct_header = (
                str(resp_headers.get("Content-Type") or resp_headers.get("content-type") or "")
                if hasattr(resp_headers, "get")
                else ""
            )
            return _decode_http_bytes(raw_bytes, ct_header), current_url
        finally:
            close_fn = getattr(resp, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception:
                    pass

    raise RuntimeError(f"Too many redirects fetching feed {redact_secrets(url)}")


def _fetch_public_xml(
    url: str,
    *,
    timeout: float = 15.0,
    max_bytes: int = BLOG_FEED_MAX_BYTES,
) -> tuple[str, str]:
    """Fetch a public RSS/Atom XML document validating every redirect hop against SSRF."""
    return _fetch_public_document(
        url,
        accept="application/rss+xml, application/atom+xml, application/xml, text/xml;q=0.9, */*;q=0.5",
        timeout=timeout,
        max_bytes=max_bytes,
    )


def fetch_blog_feed(
    blog: dict[str, Any],
    *,
    timeout: float = 15.0,
    max_bytes: int = BLOG_FEED_MAX_BYTES,
) -> tuple[dict[str, str], list[dict[str, Any]]]:
    """Fetch and parse a configured blog feed (optional official HTML index primary + RSS mirror fallback)."""
    blog_id = str(blog.get("id") or "").strip()
    html_index_url = str(blog.get("html_index_url") or "").strip()
    feed_url = str(blog.get("feed_url") or "").strip()
    if not html_index_url and not feed_url:
        raise ValueError("Blog entry is missing 'feed_url'")

    meta: dict[str, str] = {"title": str(blog.get("name") or blog_id).strip(), "site_url": str(blog.get("site_url") or html_index_url).strip()}
    raw_entries: list[dict[str, Any]] = []

    if html_index_url:
        try:
            html_text, final_html_url = _fetch_public_document(
                html_index_url,
                accept="text/html, application/xhtml+xml;q=0.9, */*;q=0.5",
                timeout=timeout,
                max_bytes=max_bytes,
            )
            raw_entries = parse_anthropic_engineering_html(html_text, base_url=final_html_url)
            if not raw_entries:
                raise RuntimeError(f"Parsed 0 entries from HTML index {redact_secrets(final_html_url)}")
        except Exception as exc:
            if not feed_url:
                raise
            print(
                f"[WARN] Primary HTML index failed for {redact_secrets(blog_id or html_index_url)} "
                f"({redact_secrets(str(exc))}); falling back to RSS feed_url",
                file=sys.stderr,
            )
            raw_entries = []

    if not raw_entries:
        xml_text, final_url = _fetch_public_xml(feed_url, timeout=timeout, max_bytes=max_bytes)
        meta, raw_entries = parse_feed_xml(xml_text, base_url=final_url)

    blog_name = str(blog.get("name") or meta.get("title") or blog_id).strip()
    category = str(blog.get("category") or "builder").strip().lower()
    if category not in ("builder", "lab"):
        category = "builder"

    out: list[dict[str, Any]] = []
    for entry in raw_entries:
        rec = dict(entry)
        rec["blog_id"] = blog_id
        rec["blog_name"] = blog_name
        rec["category"] = category
        rec["feed_url"] = feed_url or html_index_url
        rec["site_url"] = str(blog.get("site_url") or meta.get("site_url") or "").strip()
        out.append(rec)
    return meta, out


def detect_excerpt_only(text: str) -> tuple[bool, str]:
    """Identify paywalled or short-excerpt-only articles so drafters never fabricate content."""
    clean = (text or "").strip()
    prose_len = _plain_prose_len(clean)
    if prose_len == 0:
        return True, "No article body text available (RSS empty and full-text fetch unavailable)"
    if prose_len < BLOG_PAYWALL_CHECK_MAX_CHARS:
        for label, pat in _SHORT_PAYWALL_PATTERNS:
            if pat.search(clean):
                return True, f"Paywall/subscriber marker detected ({label}); only {prose_len} chars accessible"
    else:
        tail = clean[-1000:]
        for label, pat in _STRONG_PAYWALL_PATTERNS:
            if pat.search(tail):
                return True, f"Paywall/subscriber marker detected ({label}); only {prose_len} chars accessible"
    if prose_len < BLOG_EXCERPT_MIN_CHARS:
        return True, f"Only short public excerpt accessible ({prose_len} chars < {BLOG_EXCERPT_MIN_CHARS} chars)"
    return False, ""


def _best_text_len(item: dict[str, Any]) -> int:
    body = str(item.get("content") or item.get("rss_text") or "")
    return _plain_prose_len(body)


def filter_and_rank_blog_posts(
    items: list[dict[str, Any]],
    *,
    blogs_by_id: dict[str, dict[str, Any]],
    window_days: int = 7,
    per_blog_cap: int = DEFAULT_BLOG_PER_SOURCE_CAP,
    sent_urls: set[str] | None = None,
    now: datetime | None = None,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Filter blog entries by window, CMS migration bursts, URL/title dedup, sent URLs, and per-blog cap."""
    now_utc = _normalize_utc_now(now)
    cutoff = now_utc - timedelta(days=max(1, int(window_days)))
    future_limit = now_utc + timedelta(days=1)
    cap = max(1, int(per_blog_cap))
    sent_keys = {url_key(u) for u in (sent_urls or set()) if url_key(u)}

    stats: dict[str, int] = {
        "raw_count": len(items),
        "dropped_window": 0,
        "dropped_pr": 0,
        "dropped_sent": 0,
        "dropped_burst": 0,
        "dropped_url_dup": 0,
        "dropped_title_dup": 0,
        "dropped_cap": 0,
        "retained": 0,
    }

    # 1. Window + valid URL filter, grouped by blog_id for CMS burst guard
    by_blog: dict[str, list[tuple[datetime, dict[str, Any]]]] = {}
    for raw in items or []:
        if not isinstance(raw, dict):
            continue
        url = str(raw.get("url") or "").strip()
        title = str(raw.get("title") or "").strip() or _title_from_slug(url)
        dt = _parse_datetime(raw.get("published_at"))
        if not url or not title or dt is None or dt < cutoff or dt > future_limit:
            stats["dropped_window"] += 1
            continue

        rec = copy.deepcopy(raw)
        rec["title"] = title
        rec["published_at"] = dt.isoformat()
        rec["_published_ts"] = int(dt.timestamp())
        bid = str(rec.get("blog_id") or "").strip().lower() or "unknown"
        by_blog.setdefault(bid, []).append((dt, rec))

    # 2. Per-blog CMS migration timestamp-burst guard
    post_burst: list[tuple[datetime, dict[str, Any]]] = []
    for _bid, pairs in by_blog.items():
        ts_counts: dict[int, int] = {}
        for dt, _rec in pairs:
            sec = int(dt.timestamp())
            ts_counts[sec] = ts_counts.get(sec, 0) + 1

        burst_secs = {sec for sec, cnt in ts_counts.items() if cnt >= BLOG_BURST_THRESHOLD}
        if not burst_secs:
            post_burst.extend(pairs)
            continue

        non_burst = [(dt, rec) for dt, rec in pairs if int(dt.timestamp()) not in burst_secs]
        burst = [(dt, rec) for dt, rec in pairs if int(dt.timestamp()) in burst_secs]
        if non_burst:
            stats["dropped_burst"] += len(burst)
            post_burst.extend(non_burst)
        else:
            keep_n = min(cap, 2)
            burst_sorted = sorted(
                burst,
                key=lambda pair: (-_best_text_len(pair[1]), str(pair[1].get("url") or "")),
            )
            kept = burst_sorted[:keep_n]
            for _dt, rec in kept:
                rec["migration_burst_trimmed"] = True
            stats["dropped_burst"] += max(0, len(burst) - len(kept))
            post_burst.extend(kept)

    # 3. Dedup by url_key first, then by (blog_id, normalized_title), keeping longest body; apply Layer-1 lab PR filter
    by_url: dict[str, tuple[datetime, dict[str, Any]]] = {}
    for dt, rec in post_burst:
        uk = url_key(str(rec.get("url") or ""))
        if not uk:
            continue
        if uk in sent_keys:
            stats["dropped_sent"] += 1
            continue
        bid_low = str(rec.get("blog_id") or "").strip().lower()
        is_pr, _pr_reason = is_lab_pr_or_promo(rec, blog_cfg=blogs_by_id.get(bid_low))
        if is_pr:
            stats["dropped_pr"] += 1
            continue
        existing = by_url.get(uk)
        if existing is None:
            by_url[uk] = (dt, rec)
        else:
            stats["dropped_url_dup"] += 1
            if _best_text_len(rec) > _best_text_len(existing[1]):
                by_url[uk] = (dt, rec)

    by_title: dict[tuple[str, str], tuple[datetime, dict[str, Any]]] = {}
    for dt, rec in by_url.values():
        bid = str(rec.get("blog_id") or "").strip().lower()
        tkey = _normalize_title_key(str(rec.get("title") or ""))
        key = (bid, tkey) if tkey else (bid, url_key(str(rec.get("url") or "")))
        existing = by_title.get(key)
        if existing is None:
            by_title[key] = (dt, rec)
        else:
            stats["dropped_title_dup"] += 1
            if _best_text_len(rec) > _best_text_len(existing[1]):
                by_title[key] = (dt, rec)

    # 4. Per-blog cap with optional prefer_official_path priority (e.g. Hugging Face /blog/<slug>)
    grouped_clean: dict[str, list[tuple[datetime, dict[str, Any]]]] = {}
    for dt, rec in by_title.values():
        bid = str(rec.get("blog_id") or "").strip().lower()
        grouped_clean.setdefault(bid, []).append((dt, rec))

    survivors: list[dict[str, Any]] = []
    for bid, pairs in grouped_clean.items():
        b_meta = blogs_by_id.get(bid) or {}
        prefer_official = bool(b_meta.get("prefer_official_path"))

        if prefer_official:
            pairs.sort(
                key=lambda pair: (
                    1 if _is_official_hf_style_path(str(pair[1].get("url") or "")) else 0,
                    int(pair[0].timestamp()),
                    _best_text_len(pair[1]),
                ),
                reverse=True,
            )
        else:
            pairs.sort(
                key=lambda pair: (int(pair[0].timestamp()), _best_text_len(pair[1])),
                reverse=True,
            )

        kept = pairs[:cap]
        stats["dropped_cap"] += max(0, len(pairs) - len(kept))
        for _dt, rec in kept:
            rec.pop("_published_ts", None)
            survivors.append(rec)

    # 5. Final ordering: independent builders first (newest-first), then labs (newest-first)
    def _final_sort_key(rec: dict[str, Any]) -> tuple[int, str, str]:
        cat = str(rec.get("category") or "builder").strip().lower()
        is_builder = 1 if cat == "builder" else 0
        return (is_builder, str(rec.get("published_at") or ""), str(rec.get("url") or ""))

    survivors.sort(key=_final_sort_key, reverse=True)
    stats["retained"] = len(survivors)
    return survivors, stats


def enrich_blog_posts(
    posts: list[dict[str, Any]],
    *,
    max_chars: int = BLOG_CONTENT_MAX_CHARS,
    max_workers: int = 4,
    prev_items_by_url: Mapping[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Fetch full HTML article text for posts with short RSS bodies, reusing cached prior full text when available."""
    if not posts:
        return []

    def _lookup_prev(item_url: str) -> dict[str, Any] | None:
        if not prev_items_by_url or not item_url:
            return None
        uk = url_key(item_url)
        if not uk:
            return None
        cand = prev_items_by_url.get(uk)
        return cand if isinstance(cand, dict) else None

    def _enrich_one(raw: dict[str, Any]) -> dict[str, Any]:
        item = copy.deepcopy(raw)
        rss_text = str(item.get("rss_text") or "").strip()
        existing_content = str(item.get("content") or "").strip()
        best = existing_content if _plain_prose_len(existing_content) >= _plain_prose_len(rss_text) else rss_text
        fetched_text = ""
        reused_prev = False

        item_url = str(item.get("url") or "").strip()
        prev = _lookup_prev(item_url)
        prev_content = str(prev.get("content") or "").strip() if isinstance(prev, dict) else ""
        prev_is_full = bool(
            isinstance(prev, dict)
            and not prev.get("excerpt_only")
            and _plain_prose_len(prev_content) >= BLOG_EXCERPT_MIN_CHARS
        )

        if _plain_prose_len(best) < BLOG_EXCERPT_MIN_CHARS and item_url:
            if prev_is_full:
                best = prev_content
                reused_prev = bool(prev.get("fetched_html", True))
            else:
                fetched_text = fetch_public_article_text(
                    item_url,
                    timeout=12.0,
                    max_chars=max_chars,
                    min_chars=180,
                )
                if _plain_prose_len(fetched_text) > _plain_prose_len(best):
                    best = fetched_text
                if _plain_prose_len(prev_content) > _plain_prose_len(best):
                    best = prev_content
                    reused_prev = bool(prev.get("fetched_html", False)) if isinstance(prev, dict) else False

        if max_chars > 0 and len(best) > max_chars:
            best = best[:max_chars]

        excerpt_only, excerpt_reason = detect_excerpt_only(best)
        item["content"] = best
        item["content_chars"] = len(best)
        item["fetched_html"] = bool(reused_prev or (fetched_text and len(fetched_text) >= len(rss_text)))
        item["excerpt_only"] = excerpt_only
        item["excerpt_reason"] = excerpt_reason
        return item

    raw_results = parallel_map(
        _enrich_one,
        posts,
        max_workers=max_workers,
        total_timeout=90.0,
        default=None,
    )
    enriched_out: list[dict[str, Any]] = []
    for orig, res in zip(posts, raw_results):
        if isinstance(res, dict):
            enriched_out.append(res)
            continue
        fallback = copy.deepcopy(orig)
        rss_text = str(fallback.get("rss_text") or "").strip()
        existing_content = str(fallback.get("content") or "").strip()
        prev = _lookup_prev(str(fallback.get("url") or "").strip())
        prev_content = str(prev.get("content") or "").strip() if isinstance(prev, dict) else ""
        best = existing_content if _plain_prose_len(existing_content) >= _plain_prose_len(rss_text) else rss_text
        used_prev = False
        if _plain_prose_len(prev_content) > _plain_prose_len(best):
            best = prev_content
            used_prev = True
        if max_chars > 0 and len(best) > max_chars:
            best = best[:max_chars]
        excerpt_only, excerpt_reason = detect_excerpt_only(best)
        fallback["content"] = best
        fallback["content_chars"] = len(best)
        fallback["fetched_html"] = bool(used_prev and isinstance(prev, dict) and prev.get("fetched_html", True))
        fallback["excerpt_only"] = excerpt_only
        fallback["excerpt_reason"] = (
            (excerpt_reason or "Full-text enrichment timed out; using feed text") if excerpt_only else ""
        )
        enriched_out.append(fallback)
    return enriched_out


def poll_blogs_live(
    blogs: list[dict[str, Any]],
    *,
    window_days: int = 7,
    per_blog_cap: int = DEFAULT_BLOG_PER_SOURCE_CAP,
    sent_urls: set[str] | None = None,
    enrich: bool = True,
    max_chars: int = BLOG_CONTENT_MAX_CHARS,
    now: datetime | None = None,
    prev_items_by_url: Mapping[str, dict[str, Any]] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Concurrently fetch enabled RSS/Atom feeds, apply hygiene filters, and enrich short excerpts."""
    now_utc = _normalize_utc_now(now)
    valid_blogs = [
        b
        for b in (blogs or [])
        if isinstance(b, dict) and (str(b.get("feed_url") or "").strip() or str(b.get("html_index_url") or "").strip())
    ]
    blogs_by_id = {str(b.get("id") or "").strip().lower(): b for b in valid_blogs}

    errors: dict[str, str] = {}

    def _fetch_one(blog: dict[str, Any]) -> tuple[str, list[dict[str, Any]] | None, str | None]:
        bid = str(blog.get("id") or blog.get("feed_url") or "").strip()
        try:
            _meta, entries = fetch_blog_feed(blog, timeout=15.0)
            return bid, entries, None
        except Exception as exc:
            err_msg = redact_secrets(str(exc).strip() or repr(exc))
            print(f"[WARN] Blog feed fetch failed ({bid}): {err_msg}", file=sys.stderr)
            return bid, None, err_msg

    results = parallel_map(_fetch_one, valid_blogs, max_workers=6, total_timeout=60.0, default=None)

    raw_items: list[dict[str, Any]] = []
    succeeded_ids: list[str] = []
    failed_ids: list[str] = []

    for blog, res in zip(valid_blogs, results):
        bid = str(blog.get("id") or blog.get("feed_url") or "").strip()
        if res is None:
            failed_ids.append(bid)
            errors[bid] = "Timed out"
            continue
        _rid, entries, err = res
        if err is not None or entries is None:
            failed_ids.append(bid)
            errors[bid] = err or "Unknown error"
            continue
        succeeded_ids.append(bid)
        raw_items.extend(entries)

    survivors, filter_stats = filter_and_rank_blog_posts(
        raw_items,
        blogs_by_id=blogs_by_id,
        window_days=window_days,
        per_blog_cap=per_blog_cap,
        sent_urls=sent_urls,
        now=now_utc,
    )

    if enrich and survivors:
        enriched = [
            p
            for p in enrich_blog_posts(survivors, max_chars=max_chars, prev_items_by_url=prev_items_by_url)
            if isinstance(p, dict)
        ]
    else:
        enriched = []
        for item in survivors:
            copy_item = copy.deepcopy(item)
            body = str(copy_item.get("content") or copy_item.get("rss_text") or "").strip()
            if max_chars > 0 and len(body) > max_chars:
                body = body[:max_chars]
            exc_only, exc_reason = detect_excerpt_only(body)
            copy_item["content"] = body
            copy_item["content_chars"] = len(body)
            copy_item["excerpt_only"] = exc_only
            copy_item["excerpt_reason"] = exc_reason
            enriched.append(copy_item)

    stats: dict[str, Any] = {
        **filter_stats,
        "blogs_polled": len(valid_blogs),
        "blogs_succeeded": len(succeeded_ids),
        "blogs_failed_count": len(failed_ids),
        "failed_blogs": failed_ids,
        "errors": errors,
        "window_days": int(window_days),
        "per_blog_cap": int(per_blog_cap),
        "fetched_at": now_utc.isoformat(),
    }
    return enriched, stats


def load_blog_state(
    state_dir: Path,
    *,
    tz_name: str = "UTC",
    now: datetime | None = None,
) -> tuple[set[str], list[dict[str, str]]]:
    """Strictly read-only read of blog_sent_urls.json (30d) and blog_recent_headlines.json (14d)."""
    base = Path(state_dir)
    now_dt = (_normalize_utc_now(now) if now is not None else tz_now(tz_name)).astimezone(resolve_tz(tz_name))
    today = now_dt.date()
    url_cutoff = today - timedelta(days=BLOG_SENT_URLS_KEEP_DAYS)
    head_cutoff = today - timedelta(days=BLOG_RECENT_HEADLINES_KEEP_DAYS)

    sent_urls: set[str] = set()
    urls_path = base / "blog_sent_urls.json"
    if urls_path.is_file():
        try:
            raw = json.loads(urls_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        if isinstance(raw, dict):
            for date_str, url_list in raw.items():
                try:
                    d = datetime.strptime(str(date_str), "%Y-%m-%d").date()
                except ValueError:
                    continue
                if d < url_cutoff or not isinstance(url_list, list):
                    continue
                for u in url_list:
                    uk = url_key(str(u))
                    if uk:
                        sent_urls.add(uk)

    recent_headlines: list[dict[str, str]] = []
    heads_path = base / "blog_recent_headlines.json"
    if heads_path.is_file():
        try:
            raw_h = json.loads(heads_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw_h = {}
        if isinstance(raw_h, dict):
            for date_str in sorted(raw_h.keys(), reverse=True):
                try:
                    d = datetime.strptime(str(date_str), "%Y-%m-%d").date()
                except ValueError:
                    continue
                if d < head_cutoff:
                    continue
                entries = raw_h.get(date_str)
                if not isinstance(entries, list):
                    continue
                for title in entries:
                    t = str(title or "").strip()
                    if t:
                        recent_headlines.append({"date": str(date_str), "title": t})

    return sent_urls, recent_headlines


def _extract_urls_and_headlines_from_blog_markdown(draft_md: str) -> tuple[list[str], list[str]]:
    urls: list[str] = []
    seen_urls: set[str] = set()
    headlines: list[str] = []
    seen_heads: set[str] = set()

    in_fence = False
    for raw_line in (draft_md or "").splitlines():
        if _FENCE_RE.match(raw_line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue

        for match in _MD_LINK_RE.finditer(raw_line):
            uk = url_key(match.group(2))
            if uk and uk not in seen_urls:
                seen_urls.add(uk)
                urls.append(uk)

        h_match = _HEADING_RE.match(raw_line)
        if h_match:
            raw_title = h_match.group(2).strip()
            cleaned = re.sub(r"^\d+\.\s*", "", raw_title)
            cleaned = _MD_LINK_RE.sub(r"\1", cleaned).strip()
            if cleaned and cleaned.lower() not in _BOILERPLATE_HEADINGS:
                hkey = cleaned.lower()
                if hkey not in seen_heads:
                    seen_heads.add(hkey)
                    headlines.append(cleaned)

    return urls, headlines


def record_blog_digest(
    draft_md: str,
    state_dir: Path,
    *,
    tz_name: str = "UTC",
    archive_dir: Path | None = None,
    retention_days: int = DEFAULT_LOCAL_RETENTION_DAYS,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Commit published blog URLs (30d) and headlines (14d) atomically AFTER delivery succeeds."""
    base = Path(state_dir)
    now_dt = (_normalize_utc_now(now) if now is not None else tz_now(tz_name)).astimezone(resolve_tz(tz_name))
    today_str = now_dt.strftime("%Y-%m-%d")
    today = now_dt.date()
    url_cutoff = today - timedelta(days=BLOG_SENT_URLS_KEEP_DAYS)
    head_cutoff = today - timedelta(days=BLOG_RECENT_HEADLINES_KEEP_DAYS)

    urls, headlines = _extract_urls_and_headlines_from_blog_markdown(draft_md)

    def _update_urls(cur: dict) -> dict:
        pruned: dict[str, list[str]] = {}
        for k, v in cur.items():
            try:
                d = datetime.strptime(str(k), "%Y-%m-%d").date()
            except ValueError:
                continue
            if d >= url_cutoff and isinstance(v, list):
                pruned[str(k)] = [str(u) for u in v if str(u).strip()]
        existing = set(pruned.get(today_str, []))
        merged = list(pruned.get(today_str, []))
        for u in urls:
            if u not in existing:
                existing.add(u)
                merged.append(u)
        if merged:
            pruned[today_str] = merged
        return pruned

    def _update_heads(cur: dict) -> dict:
        pruned: dict[str, list[str]] = {}
        for k, v in cur.items():
            try:
                d = datetime.strptime(str(k), "%Y-%m-%d").date()
            except ValueError:
                continue
            if d >= head_cutoff and isinstance(v, list):
                pruned[str(k)] = [str(h) for h in v if str(h).strip()]
        existing = {h.lower() for h in pruned.get(today_str, [])}
        merged = list(pruned.get(today_str, []))
        for h in headlines:
            if h.lower() not in existing:
                existing.add(h.lower())
                merged.append(h)
        if merged:
            pruned[today_str] = merged
        return pruned

    atomic_json_update(base / "blog_sent_urls.json", _update_urls)
    atomic_json_update(base / "blog_recent_headlines.json", _update_heads)

    archived_path: str | None = None
    archives_pruned = 0
    if archive_dir is not None:
        a_dir = Path(archive_dir)
        iso_year, iso_week, _ = now_dt.isocalendar()
        target = a_dir / f"{iso_year}-W{iso_week:02d}.md"
        atomic_write_text(target, draft_md)
        archived_path = str(target)
        archives_pruned = prune_local_digests(
            a_dir,
            retention_days=retention_days,
            tz_name=tz_name,
            now=now_dt,
            leaf_subdir=True,
        )

    return {
        "date": today_str,
        "urls_recorded": len(urls),
        "headlines_recorded": len(headlines),
        "archived_path": archived_path,
        "archives_pruned": archives_pruned,
    }


def format_blog_context(
    posts: list[dict[str, Any]],
    stats: dict[str, Any],
    *,
    recent_headlines: list[dict[str, str]] | None = None,
    total_char_budget: int = BLOG_STEP1_TOTAL_CHAR_BUDGET,
) -> str:
    """Format surviving blog posts with grounded text and explicit paywall/excerpt-only flags."""
    lines: list[str] = [
        f"[Blog RSS Shortlist Context] mode={stats.get('mode', 'central_feed')} "
        f"window_days={stats.get('window_days', 7)} "
        f"blogs_polled={stats.get('blogs_polled', 0)} "
        f"posts_retained={len(posts)}"
    ]

    if recent_headlines:
        lines.append("")
        lines.append("RECENT_HEADLINES_BEGIN")
        for item in recent_headlines[:40]:
            lines.append(f"- [{item.get('date', '')}] {item.get('title', '')}")
        lines.append("RECENT_HEADLINES_END")

    if not posts:
        lines.append("")
        lines.append("No new qualifying blog posts found for this window.")
        return "\n".join(lines).strip()

    per_post_cap = min(
        BLOG_STEP1_EXCERPT_CHARS,
        max(1500, int(total_char_budget // max(1, len(posts)))),
    )

    lines.append("")
    for idx, post in enumerate(posts, 1):
        title = str(post.get("title") or "Untitled Post")
        blog_name = str(post.get("blog_name") or post.get("blog_id") or "")
        category = str(post.get("category") or "builder")
        url = str(post.get("url") or "")
        pub = str(post.get("published_at") or "")
        pub_date = pub[:10] if len(pub) >= 10 else pub
        content = str(post.get("content") or post.get("rss_text") or "").strip()
        excerpt_only = bool(post.get("excerpt_only"))
        excerpt_reason = str(post.get("excerpt_reason") or "").strip()

        lines.append(f"--- {idx}. {blog_name}: {title}")
        lines.append(f"[URL] {url} | [Published] {pub_date} | [Category] {category} | [Content Chars] {len(content)}")
        if excerpt_only:
            reason_note = excerpt_reason or "Full article text not publicly accessible"
            lines.append(f"[Paywalled / Excerpt Only: {reason_note}]")
        if content:
            clipped = content[:per_post_cap]
            if len(content) > per_post_cap:
                clipped += f"\n[... excerpt clipped to {per_post_cap} of {len(content)} chars for Step-1 shortlist]"
            lines.append("[Grounded Article Text]")
            lines.append(clipped)
        else:
            lines.append("[Grounded Article Text Unavailable]")
        lines.append("")

    return "\n".join(lines).strip()


def _blog_cache_path(cache_dir: Path, url: str) -> Path:
    digest = hashlib.sha256(url_key(url).encode("utf-8")).hexdigest()[:16]
    return Path(cache_dir) / f"{digest}.json"


def fetch_blog_article(
    url: str,
    *,
    cache_dir: Path | None = None,
    feed_items: list[dict[str, Any]] | None = None,
    feed_items_loader: Callable[[], list[dict[str, Any]]] | None = None,
    max_chars: int = BLOG_DEEP_MAX_CHARS,
    cache_retention_days: int = DEFAULT_LOCAL_RETENTION_DAYS,
    prune_cache: bool = True,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Fetch a single blog post for Step-2 Deep-Dive (disk cache -> live SSRF fetch -> central feed fallback)."""
    clean_url = (url or "").strip()
    if not clean_url:
        raise ValueError("Blog URL must not be empty")
    parsed = urlsplit(clean_url)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        raise ValueError(f"Invalid blog URL: {clean_url!r}")

    now_utc = _normalize_utc_now(now)
    uk = url_key(clean_url)

    cache_file: Path | None = None
    if cache_dir is not None:
        c_dir = Path(cache_dir)
        if prune_cache and cache_retention_days > 0:
            prune_blog_cache(c_dir, retention_days=cache_retention_days, now=now_utc)
        cache_file = _blog_cache_path(c_dir, clean_url)
        if cache_file.is_file():
            try:
                cached_doc = json.loads(cache_file.read_text(encoding="utf-8"))
                cached_body = str(cached_doc.get("content") or "").strip() if isinstance(cached_doc, dict) else ""
                if isinstance(cached_doc, dict) and cached_body:
                    if "excerpt_only" in cached_doc:
                        c_excerpt = bool(cached_doc.get("excerpt_only"))
                        c_reason = str(cached_doc.get("excerpt_reason") or "")
                    else:
                        c_excerpt, c_reason = detect_excerpt_only(cached_body)
                    return {
                        "url": str(cached_doc.get("url") or clean_url),
                        "title": str(cached_doc.get("title") or "").strip() or _title_from_slug(clean_url),
                        "blog_name": str(cached_doc.get("blog_name") or parsed.hostname or "").strip(),
                        "published_at": str(cached_doc.get("published_at") or "").strip(),
                        "content": cached_body,
                        "char_count": int(cached_doc.get("char_count") or len(cached_body)),
                        "excerpt_only": c_excerpt,
                        "excerpt_reason": c_reason,
                        "source": str(cached_doc.get("source") or "cache"),
                        "cached": True,
                        "fetched_at": str(cached_doc.get("fetched_at") or ""),
                    }
            except (OSError, ValueError):
                pass

    resolved_feed_items = feed_items
    if resolved_feed_items is None and feed_items_loader is not None:
        try:
            resolved_feed_items = feed_items_loader()
        except Exception:
            resolved_feed_items = []

    # Look up matching item in central feed (metadata + fallback content if live fetch blocked by TUN fake-IP)
    matched_feed: dict[str, Any] | None = None
    for item in resolved_feed_items or []:
        if not isinstance(item, dict):
            continue
        if url_key(str(item.get("url") or "")) == uk:
            matched_feed = item
            break

    live_text = fetch_public_article_text(clean_url, timeout=15.0, max_chars=max_chars, min_chars=180)
    feed_text = str((matched_feed or {}).get("content") or (matched_feed or {}).get("rss_text") or "").strip()

    if live_text and len(live_text) >= len(feed_text):
        content = live_text[:max_chars] if max_chars > 0 else live_text
        source = "live_html"
    elif feed_text:
        content = feed_text[:max_chars] if max_chars > 0 else feed_text
        source = "central_feed"
    else:
        raise RuntimeError(
            f"Could not fetch readable article text from {redact_secrets(clean_url)} "
            "(site may block automated requests, require a paid subscription, or DNS resolved to a non-public IP)"
        )

    excerpt_only, excerpt_reason = detect_excerpt_only(content)
    title = str((matched_feed or {}).get("title") or "").strip() or _title_from_slug(clean_url)
    blog_name = str((matched_feed or {}).get("blog_name") or parsed.hostname or "").strip()
    published_at = str((matched_feed or {}).get("published_at") or "").strip()

    result = {
        "url": clean_url,
        "title": title,
        "blog_name": blog_name,
        "published_at": published_at,
        "content": content,
        "char_count": len(content),
        "excerpt_only": excerpt_only,
        "excerpt_reason": excerpt_reason,
        "source": source,
        "cached": False,
        "fetched_at": now_utc.isoformat(),
    }

    if cache_file is not None:
        atomic_json_write(cache_file, result, indent=2)

    return result
