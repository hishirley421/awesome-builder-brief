"""Core I/O, locking, secret redaction, timezone, URL canonicalization, and SSRF-safe web fetching."""

from __future__ import annotations

import concurrent.futures
import html
from html.parser import HTMLParser
import inspect
import ipaddress
import json
import os
import re
import socket
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import requests
from requests.adapters import HTTPAdapter, TimeoutSauce
from urllib3.exceptions import InvalidHeader, MaxRetryError, ResponseError
from urllib3.util.retry import Retry

try:
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]
    ZoneInfoNotFoundError = KeyError  # type: ignore[assignment,misc]

try:
    import fcntl  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - Windows fallback
    fcntl = None  # type: ignore[assignment]

try:
    import msvcrt  # type: ignore[import-not-found]
except ImportError:
    msvcrt = None  # type: ignore[assignment]


DEFAULT_BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)

_THREAD_LOCAL = threading.local()
_THREAD_LOCKS_GUARD = threading.Lock()
_THREAD_LOCKS: dict[str, threading.Lock] = {}

_SHANGHAI_TZ = timezone(timedelta(hours=8))
_SHANGHAI_ALIASES = frozenset(
    {
        "Asia/Shanghai",
        "Asia/Chongqing",
        "Asia/Harbin",
        "Asia/Urumqi",
        "Asia/Hong_Kong",
        "Asia/Taipei",
        "Asia/Singapore",
        "PRC",
    }
)
_OFFSET_TZ_RE = re.compile(r"^(?:UTC|GMT)?\s*([+-])\s*(\d{1,2})(?::?(\d{2}))?$", re.IGNORECASE)

_URL_KEY_X_RE = re.compile(
    r"^https?://(?:(?:www|mobile|m)\.)?(?:x|twitter)\.com/([A-Za-z0-9_]+)/status/(\d+)",
    re.IGNORECASE,
)
_URL_KEY_REDDIT_RE = re.compile(
    r"^https?://(?:(?:www|old|new|np)\.)?reddit\.com/r/([A-Za-z0-9_]+)/comments/([A-Za-z0-9]+)",
    re.IGNORECASE,
)
_URL_KEY_YOUTU_BE_RE = re.compile(
    r"^https?://(?:www\.)?youtu\.be/([A-Za-z0-9_-]{6,})",
    re.IGNORECASE,
)
_TRACKING_QUERY_PARAMS = frozenset(
    {
        "s",
        "t",
        "ref",
        "ref_src",
        "fbclid",
        "gclid",
        "dclid",
        "msclkid",
        "mc_cid",
        "mc_eid",
        "igshid",
        "si",
        "rdt",
        "feature",
        "spm",
    }
)

_SECRET_URL_RE = re.compile(r"(/open-apis/bot/v2/hook/)[A-Za-z0-9_-]+")
_SECRET_USERINFO_RE = re.compile(r"((?:https?|socks(?:4a?|5h?))://)([^/\s:@]+):([^/\s@]+)@", re.IGNORECASE)
_SECRET_BEARER_RE = re.compile(
    r"(Authorization\s*:\s*Bearer\s+|Bearer\s+)[A-Za-z0-9._~+/|%-]+=*",
    re.IGNORECASE,
)
_SECRET_QUERY_RE = re.compile(
    r"([?&](?:exaApiKey|api_key|apikey|key|token|access_token|secret)=)[^&\s'\"]+",
    re.IGNORECASE,
)
_SECRET_HEADER_RE = re.compile(
    r"""(?<![?&])(\b(?:x-api-key|x-goog-api-key|anthropic-api-key|api-key|api_key|"""
    r"""SOCIALDATA_API_KEY|X_BEARER_TOKEN|"""
    r"""YOUTUBE_DATA_API_KEY|YOUTUBE_TRANSCRIPT_API_KEY|LLM_API_KEY|"""
    r"""GEMINI_API_KEY|GOOGLE_API_KEY|ANTHROPIC_API_KEY|OPENAI_API_KEY|"""
    r"""XAI_API_KEY|KIMI_API_KEY|MOONSHOT_API_KEY|ZAI_API_KEY|ZHIPU_API_KEY|"""
    r"""DEEPSEEK_API_KEY|MINIMAX_API_KEY)"""
    r"""['"]?\s*[:=]\s*['"]?)[^,\s'";}&]+""",
    re.IGNORECASE,
)
_BEARER_BASIC_PREFIX_RE = re.compile(r"^(?:bearer|basic)\s+(.+)$", re.IGNORECASE)
_RAW_TOKEN_RE = re.compile(
    r"\b(?:ntn_[A-Za-z0-9_-]+|secret_[A-Za-z0-9_-]+|"
    r"sk-(?:proj-|ant-)?[A-Za-z0-9_-]{16,}|"
    r"AIza[0-9A-Za-z_-]{30,}|"
    r"gh[pousr]_[A-Za-z0-9]{20,}|"
    r"xox[baprs]-[A-Za-z0-9-]{10,})\b"
)

_ARTICLE_A_RE = re.compile(r"""(?is)<a\b[^>]*\bhref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'<>`]+))[^>]*>(.*?)</a>""")
_ARTICLE_TAG_RE = re.compile(r"(?s)<[^>]+>")
_ARTICLE_WS_RE = re.compile(r"\s+")
_ARTICLE_SKIP_LINK_SUFFIXES = (
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".svg",
    ".mp4",
    ".mov",
    ".ico",
    ".css",
    ".js",
)
_ARTICLE_JSONLD_RE = re.compile(
    r'(?is)<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>'
)
_ARTICLE_MAX_BYTES = 2 * 1024 * 1024
_ARTICLE_ALLOWED_CT = ("text/html", "application/xhtml+xml", "text/plain")
_MAX_REDIRECT_HOPS = 5

DEFAULT_LOCAL_RETENTION_DAYS = 7
_MANAGED_DIGEST_SUBDIRS = ("x", "morning", "podcast-weekly", "podcast-deep-nav", "blog-weekly", "blog-deep-dive", "gh-hn")
_DIGEST_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})(?:-[A-Za-z0-9_-]+)?\.(?:md|txt)$")
_DIGEST_WEEK_RE = re.compile(r"^(\d{4})-W(\d{2})(?:-[A-Za-z0-9_-]+)?\.(?:md|txt)$")
_TRANSCRIPT_CACHE_RE = re.compile(r"^[A-Za-z0-9_-]{11}\.json$")
_BLOG_CACHE_RE = re.compile(r"^[0-9a-f]{16}\.json$")


def _get_thread_lock(path: Path) -> threading.Lock:
    key = str(path.resolve())
    with _THREAD_LOCKS_GUARD:
        lock = _THREAD_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _THREAD_LOCKS[key] = lock
        return lock


@contextmanager
def _file_lock(path: Path):
    """Acquire an in-process thread lock and cross-process advisory file lock."""
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_name = f"{path.name}.lock" if path.name.startswith(".") else f".{path.name}.lock"
    thread_lock = _get_thread_lock(path)
    with thread_lock:
        with path.with_name(lock_name).open("a+b") as lock_fh:
            if fcntl is not None:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
            elif msvcrt is not None:
                lock_fh.seek(0)
                msvcrt.locking(lock_fh.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                if fcntl is not None:
                    fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
                elif msvcrt is not None:
                    lock_fh.seek(0)
                    msvcrt.locking(lock_fh.fileno(), msvcrt.LK_UNLCK, 1)


def atomic_write_text(path: Path | str, text: str) -> Path:
    """Write UTF-8 text via a same-directory temp file and atomic os.replace."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(p.parent), prefix=f".{p.name}.", suffix=".tmp")
    fd_owned = True
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp_fh:
            fd_owned = False
            tmp_fh.write(text)
            tmp_fh.flush()
            os.fsync(tmp_fh.fileno())
        os.replace(tmp_name, p)
    except Exception:
        if fd_owned:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise
    return p


def atomic_json_write(path: Path | str, data: Any, *, indent: int | None = 2) -> None:
    """Serialize data as UTF-8 JSON and atomically replace path."""
    payload = json.dumps(data, ensure_ascii=False, indent=indent)
    atomic_write_text(path, payload)


def atomic_json_update(
    path: Path | str,
    updater: Callable[[dict], dict],
    *,
    indent: int | None = 2,
) -> dict:
    """Read, transform, and atomically replace a JSON object file under lock."""
    p = Path(path)
    with _file_lock(p):
        try:
            loaded = json.loads(p.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError, OSError):
            loaded = {}
        data = loaded if isinstance(loaded, dict) else {}
        new_data = updater(data)
        atomic_json_write(p, new_data, indent=indent)
        return new_data


def url_key(url: str) -> str:
    """Canonicalize a URL for cross-source and cross-day deduplication."""
    if not url or not isinstance(url, str):
        return ""
    raw = url.strip()
    if not raw:
        return ""

    m_x = _URL_KEY_X_RE.match(raw)
    if m_x:
        return f"https://x.com/{m_x.group(1).lower()}/status/{m_x.group(2)}"

    m_rd = _URL_KEY_REDDIT_RE.match(raw)
    if m_rd:
        return f"https://reddit.com/r/{m_rd.group(1).lower()}/comments/{m_rd.group(2).lower()}"

    m_yt = _URL_KEY_YOUTU_BE_RE.match(raw)
    if m_yt:
        return f"https://youtube.com/watch?v={m_yt.group(1)}"

    try:
        parts = urlsplit(raw)
        scheme = "https" if parts.scheme.lower() in ("http", "https") else parts.scheme.lower()
        host = (parts.hostname or parts.netloc).lower()
        for prefix in ("www.", "old.", "mobile.", "m."):
            if host.startswith(prefix):
                host = host[len(prefix) :]
                break
        if host == "twitter.com":
            host = "x.com"

        netloc = host
        try:
            port = parts.port
        except ValueError:
            port = None
        if port and not (parts.scheme.lower() in ("http", "https") and port in (80, 443)):
            formatted_host = f"[{host}]" if ":" in host else host
            netloc = f"{formatted_host}:{port}"

        path = parts.path.rstrip("/").lower()
        if host == "news.ycombinator.com" and path == "/item":
            qs_keep = [(k.lower(), v) for k, v in parse_qsl(parts.query) if k.lower() == "id" and v]
        elif host == "youtube.com" and path == "/watch":
            qs_keep = [("v", v) for k, v in parse_qsl(parts.query) if k.lower() == "v" and v]
        else:
            qs_keep = sorted(
                (k.lower(), v)
                for k, v in parse_qsl(parts.query, keep_blank_values=False)
                if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_QUERY_PARAMS
            )
        query = urlencode(qs_keep) if qs_keep else ""
        if scheme and netloc:
            return urlunsplit((scheme, netloc, path, query, ""))
    except Exception:
        pass

    u = raw.split("#", 1)[0].split("?", 1)[0]
    return u.rstrip("/").lower()


def redact_secrets(text: str) -> str:
    """Mask API keys, Bearer tokens, proxy credentials, and sensitive URL query params."""
    if not text:
        return ""
    s = str(text)
    s = _SECRET_URL_RE.sub(r"\1***", s)
    s = _SECRET_USERINFO_RE.sub(r"\1***:***@", s)
    s = _SECRET_BEARER_RE.sub(r"\1***", s)
    s = _SECRET_QUERY_RE.sub(r"\1***", s)
    s = _SECRET_HEADER_RE.sub(r"\1***", s)
    return _RAW_TOKEN_RE.sub("***", s)


def redact_secret_values(
    text: Any,
    *secrets: str,
    include_generic: bool = True,
) -> str:
    """Mask explicit secret values (and bare Bearer/Basic tokens) plus known token formats."""
    msg = "" if text is None else str(text)
    if not msg:
        return ""
    candidates: list[str] = []
    for secret in secrets:
        clean = (secret or "").strip()
        if len(clean) >= 4:
            candidates.append(clean)
            match = _BEARER_BASIC_PREFIX_RE.match(clean)
            if match:
                bare = match.group(1).strip()
                if len(bare) >= 4:
                    candidates.append(bare)
    for cand in sorted(set(candidates), key=len, reverse=True):
        msg = msg.replace(cand, "***")
    return redact_secrets(msg) if include_generic else msg


def resolve_tz(tz_name: str | None = None) -> tzinfo:
    """Resolve an IANA name or fixed offset string into a tzinfo (defaulting safely to UTC)."""
    raw = (os.getenv("BRIEF_TZ") or os.getenv("BOT_TZ") or "UTC" if tz_name is None else str(tz_name)).strip()
    if not raw:
        raw = "UTC"
    upper = raw.upper()
    if upper in ("UTC", "GMT", "Z"):
        return timezone.utc
    m_off = _OFFSET_TZ_RE.match(raw)
    if m_off:
        sign = 1 if m_off.group(1) == "+" else -1
        hours = int(m_off.group(2))
        mins = int(m_off.group(3) or "0")
        if hours < 24 and mins < 60:
            return timezone(timedelta(hours=hours, minutes=mins) * sign)
        return timezone.utc
    if ZoneInfo is not None:
        try:
            return ZoneInfo(raw)
        except (ZoneInfoNotFoundError, KeyError, ValueError):
            pass
    if raw in _SHANGHAI_ALIASES:
        return _SHANGHAI_TZ
    return timezone.utc


def tz_now(tz_name: str | None = None) -> datetime:
    """Return the current timezone-aware datetime in the configured timezone."""
    return datetime.now(resolve_tz(tz_name))


def tz_today(tz_name: str | None = None) -> str:
    """Return YYYY-MM-DD in the configured timezone."""
    return tz_now(tz_name).strftime("%Y-%m-%d")


def _remaining_timeout(timeout: float | None = None) -> float | None:
    deadline = getattr(_THREAD_LOCAL, "deadline", None)
    if deadline is None:
        return timeout
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError("Worker deadline expired")
    return left if timeout is None else min(timeout, left)


class _DeadlineAdapter(HTTPAdapter):
    def send(self, request, **kwargs):
        left = _remaining_timeout()
        if left is not None:
            timeout = kwargs.get("timeout")
            if isinstance(timeout, tuple):
                connect, read = timeout
            elif isinstance(timeout, TimeoutSauce):
                timeout = timeout.clone()
                timeout.start_connect()
                connect, read = timeout.connect_timeout, timeout.read_timeout
            else:
                connect = read = timeout
            kwargs["timeout"] = TimeoutSauce(
                total=left,
                connect=min(left, connect or left),
                read=min(left, read or left),
            )
        return super().send(request, **kwargs)


class _BoundedRetry(Retry):
    """Retry policy that bounds Retry-After / backoff sleeps and fails fast past budget or deadline."""

    def __init__(self, *args: Any, max_retry_after: float = 5.0, **kwargs: Any) -> None:
        self.max_retry_after = max(0.0, float(max_retry_after))
        super().__init__(*args, **kwargs)

    def new(self, **kw: Any) -> _BoundedRetry:
        kw.setdefault("max_retry_after", self.max_retry_after)
        return super().new(**kw)  # type: ignore[return-value]

    def _retry_after_within_budget(self, response: Any) -> tuple[bool, float | None]:
        retry_after: float | None = None
        try:
            retry_after = self.get_retry_after(response)
        except (InvalidHeader, ValueError):
            headers = getattr(response, "headers", None)
            raw_hdr = headers.get("Retry-After") if hasattr(headers, "get") else None
            if isinstance(raw_hdr, str):
                try:
                    parsed = float(raw_hdr.strip())
                    if parsed == parsed and parsed != float("inf") and parsed != float("-inf"):
                        retry_after = parsed
                except ValueError:
                    retry_after = None
        if retry_after is None:
            return True, None
        if retry_after <= 0:
            return True, 0.0
        if retry_after > self.max_retry_after:
            return False, float(retry_after)
        try:
            left = _remaining_timeout()
        except TimeoutError:
            return False, float(retry_after)
        if left is not None and retry_after >= left:
            return False, float(retry_after)
        return True, float(retry_after)

    def increment(
        self,
        method: str | None = None,
        url: str | None = None,
        response: Any = None,
        error: Exception | None = None,
        _pool: Any = None,
        _stacktrace: Any = None,
    ) -> _BoundedRetry:
        if response is not None and self.respect_retry_after_header:
            ok, retry_after = self._retry_after_within_budget(response)
            if not ok:
                raise MaxRetryError(
                    _pool,
                    str(url or ""),
                    reason=ResponseError(
                        f"Retry-After ({retry_after}s) exceeded bound ({self.max_retry_after}s)"
                    ),
                )
        try:
            left = _remaining_timeout()
        except TimeoutError as exc:
            raise MaxRetryError(_pool, str(url or ""), reason=exc) from exc
        if left is not None and left <= 0:
            raise MaxRetryError(_pool, str(url or ""), reason=TimeoutError("Worker deadline expired"))
        return super().increment(  # type: ignore[return-value]
            method=method,
            url=url,
            response=response,
            error=error,
            _pool=_pool,
            _stacktrace=_stacktrace,
        )

    def sleep_for_retry(self, response: Any = None) -> bool:
        if response is None:
            return False
        ok, retry_after = self._retry_after_within_budget(response)
        if not ok or retry_after is None or retry_after <= 0:
            return False
        time.sleep(retry_after)
        return True

    def _sleep_backoff(self) -> None:
        backoff = self.get_backoff_time()
        if backoff <= 0:
            return
        try:
            left = _remaining_timeout()
        except TimeoutError:
            return
        cap = self.max_retry_after if left is None else min(self.max_retry_after, max(0.0, left - 0.05))
        wait_s = min(backoff, cap)
        if wait_s > 0:
            time.sleep(wait_s)


def _build_session(
    *,
    proxy_url: str | None = None,
    direct: bool = False,
    headers: dict[str, str] | None = None,
    pool_size: int = 16,
    retry_429: bool = False,
    read_retries: int = 0,
) -> requests.Session:
    sess = requests.Session()
    eff_read = max(0, int(read_retries))
    if retry_429 or eff_read > 0:
        retry: Retry = _BoundedRetry(
            total=2,
            connect=2,
            read=eff_read,
            backoff_factor=0.5,
            status_forcelist=(429, 502, 503, 504) if retry_429 else (502, 503, 504),
            respect_retry_after_header=bool(retry_429),
            allowed_methods=frozenset(["GET", "HEAD"]),
            raise_on_status=False,
            max_retry_after=5.0,
        )
    else:
        retry = Retry(
            total=2,
            connect=2,
            read=0,
            backoff_factor=0.2,
            status_forcelist=(502, 503, 504),
            allowed_methods=frozenset(["GET", "HEAD"]),
            raise_on_status=False,
        )
    adapter = _DeadlineAdapter(pool_connections=pool_size, pool_maxsize=pool_size, max_retries=retry)
    sess.mount("http://", adapter)
    sess.mount("https://", adapter)
    sess.headers.setdefault("User-Agent", DEFAULT_BROWSER_UA)
    if direct:
        sess.trust_env = False
        sess.proxies = {}
    elif proxy_url:
        sess.trust_env = False
        sess.proxies = {"http": proxy_url, "https": proxy_url}
    else:
        sess.trust_env = True
    if headers:
        sess.headers.update(dict(headers))
    return sess


def get_thread_session(
    *,
    proxy_url: str | None = None,
    direct: bool = False,
    headers: dict[str, str] | None = None,
    pool_size: int = 16,
    retry_429: bool = False,
    read_retries: int = 0,
) -> requests.Session:
    """Return a thread-local pooled requests.Session with bounded transient GET retries.

    Callers passing custom ``headers`` receive an isolated session so credentials like
    ``X-API-Key`` or ``Authorization`` never persist on the shared thread-local session.
    """
    if headers:
        return _build_session(
            proxy_url=proxy_url,
            direct=direct,
            headers=headers,
            pool_size=pool_size,
            retry_429=retry_429,
            read_retries=read_retries,
        )

    store = getattr(_THREAD_LOCAL, "sessions", None)
    if store is None:
        store = {}
        _THREAD_LOCAL.sessions = store

    key = (bool(direct), proxy_url or "", bool(retry_429), max(0, int(read_retries)))
    sess = store.get(key)
    if sess is None:
        sess = _build_session(
            proxy_url=proxy_url,
            direct=direct,
            headers=None,
            pool_size=pool_size,
            retry_429=retry_429,
            read_retries=read_retries,
        )
        store[key] = sess
    return sess


def parallel_map(
    fn: Callable[[Any], Any],
    items: Iterable[Any],
    *,
    max_workers: int = 8,
    total_timeout: float | None = None,
    default: Any = None,
    on_error: Callable[[Any, Exception], None] | None = None,
) -> list[Any]:
    """Bounded concurrent map preserving input order with wall-clock timeout."""
    items_list = list(items)
    if not items_list:
        return []
    workers = max(1, min(int(max_workers), len(items_list)))
    outer_dl = getattr(_THREAD_LOCAL, "deadline", None)
    budget = _remaining_timeout(total_timeout)
    if outer_dl is not None and budget is not None:
        outer_rem = outer_dl - time.monotonic()
        reserve = min(1.5, max(0.2, outer_rem * 0.15))
        if outer_rem > reserve:
            budget = min(budget, outer_rem - reserve)
    deadline = None if budget is None else time.monotonic() + budget

    def run_item(item: Any) -> Any:
        _THREAD_LOCAL.deadline = deadline
        try:
            _remaining_timeout()
            return fn(item)
        finally:
            if hasattr(_THREAD_LOCAL, "deadline"):
                del _THREAD_LOCAL.deadline

    pool = ThreadPoolExecutor(max_workers=workers)
    results = [default] * len(items_list)
    try:
        fut_to_idx = {pool.submit(run_item, item): (idx, item) for idx, item in enumerate(items_list)}
        wait_time = None if deadline is None else max(0.0, deadline - time.monotonic())
        done, not_done = concurrent.futures.wait(fut_to_idx.keys(), timeout=wait_time)
        for fut in not_done:
            fut.cancel()
        ordered_futs = sorted(fut_to_idx.items(), key=lambda kv: kv[1][0])
        for fut, (idx, item) in ordered_futs:
            if fut in done:
                try:
                    results[idx] = fut.result()
                except Exception as exc:
                    if on_error is not None:
                        on_error(item, exc)
                    results[idx] = default
            else:
                if on_error is not None:
                    on_error(item, TimeoutError(f"parallel_map timed out after {total_timeout}s"))
                results[idx] = default
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return results


def _is_public_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if ip.version == 6 and (
        ip.ipv4_mapped is not None
        or ip.sixtofour is not None
        or ip.teredo is not None
        or getattr(ip, "is_site_local", False)
    ):
        return False
    return (
        ip.is_global
        and not ip.is_private
        and not ip.is_loopback
        and not ip.is_link_local
        and not ip.is_reserved
        and not ip.is_multicast
        and not ip.is_unspecified
    )


def _call_resolver(resolver: Callable[..., Any] | None, host: str, port: int) -> list[Any]:
    if resolver is None:
        return socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    try:
        params = list(inspect.signature(resolver).parameters.values())
        positional = [
            p
            for p in params
            if p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD)
        ]
        has_varargs = any(p.kind == inspect.Parameter.VAR_POSITIONAL for p in params)
        if not has_varargs and len(positional) == 1:
            return list(resolver(host))
    except (ValueError, TypeError):
        pass
    return list(resolver(host, port))


def _extract_ip_strings(records: Iterable[Any]) -> list[str]:
    ips: list[str] = []
    for record in records:
        if isinstance(record, (ipaddress.IPv4Address, ipaddress.IPv6Address)):
            ips.append(str(record))
        elif isinstance(record, str):
            ips.append(record)
        elif isinstance(record, (tuple, list)) and len(record) >= 5 and isinstance(record[4], (tuple, list)) and record[4]:
            ips.append(str(record[4][0]))
        else:
            raise ValueError(f"Unsupported DNS record format: {record!r}")
    return ips


def validate_public_url(url: str, *, resolver: Callable[..., Any] | None = None) -> tuple[bool, str]:
    """Validate that url is an http(s) URL resolving exclusively to public IP addresses."""
    if not isinstance(url, str) or not url:
        return False, "Empty URL"
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 or c in '\\<>"' for c in url):
        return False, "Invalid characters in URL"

    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        return False, f"Invalid URL: {exc}"

    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        return False, f"Unsupported URL scheme: {parts.scheme or '<empty>'}"
    if parts.username is not None or parts.password is not None:
        return False, "URL userinfo is not allowed"
    if not parts.hostname:
        return False, "Missing hostname"
    if port == 0:
        return False, "Invalid port 0"
    if "%" in parts.hostname:
        return False, "Scoped IPv6 zone ID is not allowed"

    host = parts.hostname.rstrip(".").lower()
    if not host or host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        return False, f"Blocked local hostname: {host}"

    # Direct IP literal check (avoid DNS lookup for literal IPs, including non-canonical IPv4 forms)
    try:
        literal_ip = ipaddress.ip_address(host)
    except ValueError:
        literal_ip = None

    if literal_ip is None:
        try:
            literal_ip = ipaddress.IPv4Address(socket.inet_aton(host))
        except OSError:
            literal_ip = None

    if literal_ip is not None:
        if not _is_public_ip(literal_ip):
            return False, f"Blocked non-public IP literal: {literal_ip}"
        return True, ""

    resolved_port = port or (443 if scheme == "https" else 80)
    try:
        records = _call_resolver(resolver, host, resolved_port)
        raw_ips = _extract_ip_strings(records)
    except Exception as exc:
        return False, f"DNS resolution failed for {host}: {exc}"

    if not raw_ips:
        return False, f"Host {host} did not resolve to any address"

    for ip_str in raw_ips:
        if "%" in ip_str:
            return False, f"Blocked scoped address {ip_str} for {host}"
        try:
            ip = ipaddress.ip_address(ip_str)
        except ValueError:
            return False, f"Invalid resolved IP {ip_str!r} for {host}"
        if not _is_public_ip(ip):
            return False, f"Blocked non-public resolved IP {ip} for {host}"

    return True, ""


def _decode_http_bytes(raw_bytes: bytes, content_type: str = "", resp_encoding: str | None = None) -> str:
    if not raw_bytes:
        return ""
    m_cs = re.search(r"charset\s*=\s*['\"]?([A-Za-z0-9._-]+)", content_type or "", re.IGNORECASE)
    if m_cs:
        enc = m_cs.group(1).strip()
        try:
            return raw_bytes.decode(enc)
        except Exception:
            pass
    try:
        return raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        pass
    if resp_encoding and resp_encoding.lower() not in ("iso-8859-1", "latin-1", "latin1"):
        try:
            return raw_bytes.decode(resp_encoding, errors="replace")
        except Exception:
            pass
    return raw_bytes.decode("utf-8", errors="replace")


def _article_norm(text: str) -> str:
    return _ARTICLE_WS_RE.sub(" ", html.unescape(text)).strip()


def _article_from_jsonld(raw_html: str) -> str:
    best = ""
    for block in _ARTICLE_JSONLD_RE.findall(raw_html):
        try:
            data = json.loads(block.strip())
        except Exception:
            continue
        stack: list[Any] = [data]
        while stack:
            node = stack.pop()
            if isinstance(node, dict):
                body = node.get("articleBody")
                if isinstance(body, str) and len(body) > len(best):
                    best = body
                stack.extend(node.values())
            elif isinstance(node, list):
                stack.extend(node)
    return _article_norm(best)


def html_to_text_with_links(raw_html: str, *, base_url: str = "", max_links: int = 40) -> str:
    """Strip HTML to clean prose while converting meaningful inline <a href> tags into [anchor](URL)."""
    if not raw_html:
        return ""
    base_clean = (base_url or "").strip()
    base_uk = url_key(base_clean) if base_clean else ""
    links_used = 0
    seen_pairs: set[tuple[str, str]] = set()

    def _replace_anchor(match: re.Match[str]) -> str:
        nonlocal links_used
        raw_href = html.unescape((match.group(1) or match.group(2) or match.group(3) or "").strip())
        inner_html = match.group(4) or ""
        label = _article_norm(_ARTICLE_TAG_RE.sub(" ", inner_html))
        if not label:
            return " "
        if not raw_href or raw_href.startswith("#"):
            return f" {label} "
        low_href = raw_href.lower()
        if low_href.startswith(("javascript:", "mailto:", "tel:", "data:")):
            return f" {label} "

        abs_url = urljoin(base_clean, raw_href) if base_clean else raw_href
        if not abs_url.lower().startswith(("http://", "https://")):
            return f" {label} "
        if any(c.isspace() or c in "()<>" for c in abs_url):
            return f" {label} "
        try:
            sp = urlsplit(abs_url)
            path_low = (sp.path or "").lower()
        except ValueError:
            return f" {label} "
        if path_low.endswith(_ARTICLE_SKIP_LINK_SUFFIXES):
            return f" {label} "

        target_uk = url_key(abs_url)
        if base_uk and target_uk and target_uk == base_uk:
            return f" {label} "
        if len(label) < 2:
            return f" {label} "
        if label.lower().startswith(("http://", "https://")):
            return f" {abs_url} "

        pair_key = (label.lower(), target_uk or abs_url)
        if links_used >= max_links or pair_key in seen_pairs:
            return f" {label} "
        seen_pairs.add(pair_key)
        links_used += 1
        safe_label = label.replace("[", "(").replace("]", ")")
        return f" [{safe_label}]({abs_url}) "

    converted = _ARTICLE_A_RE.sub(_replace_anchor, raw_html)
    return _article_norm(_ARTICLE_TAG_RE.sub(" ", converted))


_STRUCTURED_SKIP_TAGS = frozenset(
    {"script", "style", "noscript", "nav", "header", "footer", "aside", "form", "svg", "template", "iframe", "button"}
)
_STRUCTURED_HEADING_TAGS = frozenset({"h1", "h2", "h3", "h4"})
_STRUCTURED_TEXT_TAGS = frozenset({"p", "blockquote", "li", "h1", "h2", "h3", "h4"})
_STRUCTURED_CELL_TAGS = frozenset({"td", "th"})
_STRUCTURED_CLOSES_P_TAGS = frozenset(
    {"p", "h1", "h2", "h3", "h4", "blockquote", "li", "ul", "ol", "pre", "table", "div", "section", "article", "hr"}
)
_ARTICLE_PRE_MAX_CHARS = 600


class _StructuredArticleHTMLParser(HTMLParser):
    """Stdlib HTMLParser extracting headings, prose, lists, quotes, tables, and capped code blocks."""

    def __init__(self, *, base_url: str = "", max_links: int = 40) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = (base_url or "").strip()
        self.base_uk = url_key(self.base_url) if self.base_url else ""
        self.max_links = max(0, int(max_links))

        self.skip_depth = 0
        self.article_depth = 0
        self.main_depth = 0

        self.block_stack: list[tuple[str, list[str], bool, bool]] = []
        self.in_pre = False
        self.pre_parts: list[str] = []
        self.pre_in_article = False
        self.pre_in_main = False

        self.in_tr = False
        self.tr_cells: list[str] = []
        self.tr_in_article = False
        self.tr_in_main = False
        self.in_cell = False
        self.cell_parts: list[str] = []

        self.link_href: str | None = None
        self.link_parts: list[str] = []

        self.article_blocks: list[str] = []
        self.main_blocks: list[str] = []
        self.all_blocks: list[str] = []
        self._link_counts = {"article": 0, "main": 0, "all": 0}
        self._seen_links: dict[str, set[tuple[str, str]]] = {
            "article": set(),
            "main": set(),
            "all": set(),
        }

    def _format_anchor(self, raw_href: str, raw_label: str, *, in_article: bool, in_main: bool) -> str:
        label = _article_norm(raw_label)
        if not label:
            return ""
        href = (raw_href or "").strip()
        if not href or href.startswith("#"):
            return label
        low_href = href.lower()
        if low_href.startswith(("javascript:", "mailto:", "tel:", "data:")):
            return label
        abs_url = urljoin(self.base_url, href) if self.base_url else href
        if not abs_url.lower().startswith(("http://", "https://")):
            return label
        if any(c.isspace() or c in "()<>" for c in abs_url):
            return label
        try:
            path_low = (urlsplit(abs_url).path or "").lower()
        except ValueError:
            return label
        if path_low.endswith(_ARTICLE_SKIP_LINK_SUFFIXES):
            return label
        target_uk = url_key(abs_url)
        if self.base_uk and target_uk and target_uk == self.base_uk:
            return label
        if len(label) < 2:
            return label
        if label.lower().startswith(("http://", "https://")):
            return abs_url

        primary_bucket = "article" if in_article else ("main" if in_main else "all")
        pair_key = (label.lower(), target_uk or abs_url)
        if self._link_counts[primary_bucket] >= self.max_links or pair_key in self._seen_links[primary_bucket]:
            return label
        target_buckets = ["all"]
        if in_main:
            target_buckets.append("main")
        if in_article:
            target_buckets.append("article")
        for b in target_buckets:
            if pair_key not in self._seen_links[b]:
                self._seen_links[b].add(pair_key)
                self._link_counts[b] += 1
        safe_label = label.replace("[", "(").replace("]", ")")
        return f"[{safe_label}]({abs_url})"

    def _emit_block(self, text: str, *, in_article: bool, in_main: bool) -> None:
        if not text:
            return
        self.all_blocks.append(text)
        if in_main:
            self.main_blocks.append(text)
        if in_article:
            self.article_blocks.append(text)

    def _append_text(self, chunk: str) -> None:
        if not chunk:
            return
        if self.in_pre:
            self.pre_parts.append(chunk)
            return
        if self.link_href is not None:
            self.link_parts.append(chunk)
            return
        if self.in_cell:
            self.cell_parts.append(chunk)
            return
        if self.block_stack:
            self.block_stack[-1][1].append(chunk)

    def _flush_link(self) -> None:
        if self.link_href is None:
            return
        href = self.link_href
        raw_label = "".join(self.link_parts)
        self.link_href = None
        self.link_parts = []
        in_art = self.tr_in_article if self.in_cell else (self.block_stack[-1][2] if self.block_stack else self.article_depth > 0)
        in_m = self.tr_in_main if self.in_cell else (self.block_stack[-1][3] if self.block_stack else self.main_depth > 0)
        formatted = self._format_anchor(href, raw_label, in_article=in_art, in_main=in_m)
        if formatted:
            self._append_text(f" {formatted} ")

    def _flush_cell(self) -> None:
        if not self.in_cell:
            return
        self._flush_link()
        cell_txt = _article_norm("".join(self.cell_parts))
        self.in_cell = False
        self.cell_parts = []
        if cell_txt:
            self.tr_cells.append(cell_txt)

    def _flush_tr(self) -> None:
        if not self.in_tr:
            return
        self._flush_cell()
        cells = [c for c in self.tr_cells if c]
        self.in_tr = False
        self.tr_cells = []
        if cells:
            row_txt = " | ".join(cells)
            if len(row_txt) >= 3:
                self._emit_block(row_txt, in_article=self.tr_in_article, in_main=self.tr_in_main)

    def _flush_pre(self) -> None:
        if not self.in_pre:
            return
        raw_code = "".join(self.pre_parts).strip()
        self.in_pre = False
        self.pre_parts = []
        if raw_code:
            norm_code = re.sub(r"\n{3,}", "\n\n", raw_code.replace("\r\n", "\n"))
            if len(norm_code) > _ARTICLE_PRE_MAX_CHARS:
                norm_code = norm_code[: _ARTICLE_PRE_MAX_CHARS - 3].rstrip() + "..."
            self._emit_block(norm_code, in_article=self.pre_in_article, in_main=self.pre_in_main)

    def _flush_block_at(self, idx: int) -> None:
        self._flush_link()
        b_tag, parts, in_art, in_m = self.block_stack.pop(idx)
        txt = _article_norm("".join(parts))
        plain = re.sub(r"\[([^\]]+)\]\(https?://[^)\s]+\)", r"\1", txt)
        if b_tag in _STRUCTURED_HEADING_TAGS:
            if len(plain) >= 3:
                self._emit_block(txt, in_article=in_art, in_main=in_m)
        elif b_tag == "li":
            if len(plain) >= 12:
                self._emit_block(f"- {txt}", in_article=in_art, in_main=in_m)
        elif len(plain) >= 25:
            self._emit_block(txt, in_article=in_art, in_main=in_m)

    def _flush_top_prefix(self) -> None:
        self._flush_link()
        if not self.block_stack:
            return
        b_tag, parts, in_art, in_m = self.block_stack[-1]
        if not parts:
            return
        txt = _article_norm("".join(parts))
        parts.clear()
        plain = re.sub(r"\[([^\]]+)\]\(https?://[^)\s]+\)", r"\1", txt)
        if b_tag in _STRUCTURED_HEADING_TAGS:
            if len(plain) >= 3:
                self._emit_block(txt, in_article=in_art, in_main=in_m)
        elif b_tag == "li":
            if len(plain) >= 12:
                self._emit_block(f"- {txt}", in_article=in_art, in_main=in_m)
        elif len(plain) >= 25:
            self._emit_block(txt, in_article=in_art, in_main=in_m)

    def _flush_top_if(self, tag_name: str) -> None:
        if self.block_stack and self.block_stack[-1][0] == tag_name:
            self._flush_block_at(len(self.block_stack) - 1)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in _STRUCTURED_SKIP_TAGS:
            self.skip_depth += 1
            return
        if self.skip_depth > 0:
            return
        if t in _STRUCTURED_CLOSES_P_TAGS:
            self._flush_top_if("p")
        if t == "article":
            self.article_depth += 1
            return
        if t == "main":
            self.main_depth += 1
            return
        if t == "br":
            self._append_text(" ")
            return
        if t == "pre":
            self._flush_top_prefix()
            self.in_pre = True
            self.pre_parts = []
            self.pre_in_article = self.article_depth > 0
            self.pre_in_main = self.main_depth > 0
            return
        if self.in_pre:
            return
        if t == "tr":
            self._flush_tr()
            self.in_tr = True
            self.tr_cells = []
            self.tr_in_article = self.article_depth > 0
            self.tr_in_main = self.main_depth > 0
            return
        if t in _STRUCTURED_CELL_TAGS and self.in_tr:
            self._flush_cell()
            self.in_cell = True
            self.cell_parts = []
            return
        if t == "a" and (self.block_stack or self.in_cell):
            self._flush_link()
            href_val = ""
            for k, v in attrs:
                if k and k.lower() == "href" and v is not None:
                    href_val = v
                    break
            self.link_href = href_val
            self.link_parts = []
            return
        if t in _STRUCTURED_TEXT_TAGS and not self.in_tr:
            if t == "li":
                self._flush_top_if("li")
            if t == "p" and self.block_stack and self.block_stack[-1][0] in ("li", "blockquote"):
                if self.block_stack[-1][1]:
                    self.block_stack[-1][1].append(" ")
                return
            self.block_stack.append((t, [], self.article_depth > 0, self.main_depth > 0))

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in _STRUCTURED_SKIP_TAGS:
            if self.skip_depth > 0:
                self.skip_depth -= 1
            return
        if self.skip_depth > 0:
            return
        if t == "article":
            self._flush_top_if("p")
            if self.article_depth > 0:
                self.article_depth -= 1
            return
        if t == "main":
            self._flush_top_if("p")
            if self.main_depth > 0:
                self.main_depth -= 1
            return
        if t == "pre" and self.in_pre:
            self._flush_pre()
            return
        if self.in_pre:
            return
        if t == "a" and self.link_href is not None:
            self._flush_link()
            return
        if t in _STRUCTURED_CELL_TAGS and self.in_cell:
            self._flush_cell()
            return
        if t == "tr" and self.in_tr:
            self._flush_tr()
            return
        if t == "table":
            self._flush_tr()
            return
        if t in ("ul", "ol"):
            self._flush_top_if("p")
            self._flush_top_if("li")
            return
        if t in _STRUCTURED_TEXT_TAGS and self.block_stack:
            for idx in range(len(self.block_stack) - 1, -1, -1):
                if self.block_stack[idx][0] == t:
                    self._flush_block_at(idx)
                    break

    def close(self) -> None:
        super().close()
        self._flush_pre()
        self._flush_tr()
        while self.block_stack:
            self._flush_block_at(len(self.block_stack) - 1)

    def handle_data(self, data: str) -> None:
        if self.skip_depth > 0:
            return
        self._append_text(data)


def _plain_blocks_len(blocks: list[str]) -> int:
    if not blocks:
        return 0
    joined = "\n".join(blocks)
    return len(re.sub(r"\[([^\]]+)\]\(https?://[^)\s]+\)", r"\1", joined).strip())


def _extract_article_structured_html(raw_html: str, *, base_url: str = "") -> str:
    """Extract structured article text (headings, prose, lists, quotes, tables, capped code) via stdlib html.parser."""
    if not raw_html:
        return ""
    parser = _StructuredArticleHTMLParser(base_url=base_url, max_links=40)
    try:
        parser.feed(raw_html)
        parser.close()
    except Exception:
        pass
    if _plain_blocks_len(parser.article_blocks) >= 180:
        return "\n\n".join(parser.article_blocks).strip()
    if _plain_blocks_len(parser.main_blocks) >= 180:
        return "\n\n".join(parser.main_blocks).strip()
    return "\n\n".join(parser.all_blocks).strip()


def _article_from_paragraphs(raw_html: str, *, base_url: str = "") -> str:
    return _extract_article_structured_html(raw_html, base_url=base_url)


def _read_bounded_response(resp: Any, deadline: float) -> str:
    headers = getattr(resp, "headers", None) or {}
    ct = (headers.get("Content-Type") or headers.get("content-type") or "").lower() if hasattr(headers, "get") else ""
    mime = ct.partition(";")[0].strip()
    if mime and mime not in _ARTICLE_ALLOWED_CT:
        return ""

    raw_bytes = b""
    timed_out = False
    iter_fn = getattr(resp, "iter_content", None)
    if callable(iter_fn):
        chunks: list[bytes] = []
        total = 0
        saw_bytes = False
        for chunk in iter_fn(chunk_size=65536):
            if time.monotonic() >= deadline:
                timed_out = True
                break
            if not chunk or not isinstance(chunk, (bytes, bytearray)):
                continue
            saw_bytes = True
            take = bytes(chunk[: _ARTICLE_MAX_BYTES - total])
            chunks.append(take)
            total += len(take)
            if total >= _ARTICLE_MAX_BYTES:
                break
        if saw_bytes:
            raw_bytes = b"".join(chunks)

    if timed_out and not raw_bytes:
        return ""

    if not raw_bytes:
        fallback = getattr(resp, "content", b"")
        if isinstance(fallback, (bytes, bytearray)) and fallback:
            raw_bytes = bytes(fallback[:_ARTICLE_MAX_BYTES])
        else:
            fallback_text = getattr(resp, "text", "")
            if isinstance(fallback_text, str) and fallback_text:
                return fallback_text

    return _decode_http_bytes(raw_bytes, ct, getattr(resp, "encoding", None))


def fetch_public_article_text(
    url: str,
    *,
    timeout: float = 10.0,
    max_chars: int = 4000,
    min_chars: int = 180,
) -> str:
    """Fetch and extract article text while validating every redirect hop against SSRF."""
    try:
        budget = _remaining_timeout(float(timeout))
    except TimeoutError:
        return ""
    if budget is None or budget <= 0:
        return ""

    deadline = time.monotonic() + budget
    current_url = url
    session = get_thread_session(retry_429=True, read_retries=1)
    headers = {"User-Agent": DEFAULT_BROWSER_UA, "Accept-Language": "en-US,en;q=0.9"}
    raw = ""
    mime = ""

    try:
        for _ in range(_MAX_REDIRECT_HOPS + 1):
            ok, _reason = validate_public_url(current_url)
            if not ok:
                return ""
            rem = deadline - time.monotonic()
            if rem <= 0:
                return ""

            resp = session.get(
                current_url,
                headers=headers,
                timeout=rem,
                allow_redirects=False,
                stream=True,
            )
            try:
                status = getattr(resp, "status_code", 0)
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
                    return ""
                ct = (
                    (resp_headers.get("Content-Type") or resp_headers.get("content-type") or "").lower()
                    if hasattr(resp_headers, "get")
                    else ""
                )
                mime = ct.partition(";")[0].strip()
                if mime and mime not in _ARTICLE_ALLOWED_CT:
                    return ""
                raw = _read_bounded_response(resp, deadline)
                break
            finally:
                close_fn = getattr(resp, "close", None)
                if callable(close_fn):
                    try:
                        close_fn()
                    except Exception:
                        pass
        else:
            return ""
    except Exception:
        return ""

    if not raw:
        return ""

    if mime == "text/plain":
        text = _ARTICLE_WS_RE.sub(" ", raw).strip()
    else:
        para_text = _article_from_paragraphs(raw, base_url=current_url)
        jsonld_text = _article_from_jsonld(raw)
        if len(para_text) >= max(min_chars, 600) and len(para_text) >= int(len(jsonld_text) * 0.7):
            text = para_text
        else:
            text = jsonld_text if len(jsonld_text) >= len(para_text) else para_text

    if len(text) < min_chars:
        return ""
    return text[:max_chars] if max_chars > 0 else text


def _normalize_now_dt(now: datetime | None, tz_name: str = "UTC") -> datetime:
    if now is None:
        return tz_now(tz_name)
    dt = now if now.tzinfo is not None else now.replace(tzinfo=timezone.utc)
    return dt.astimezone(resolve_tz(tz_name))


def _parse_managed_digest_date(filename: str) -> date | None:
    m_date = _DIGEST_DATE_RE.match(filename)
    if m_date:
        try:
            return datetime.strptime(m_date.group(1), "%Y-%m-%d").date()
        except ValueError:
            return None
    m_week = _DIGEST_WEEK_RE.match(filename)
    if m_week:
        try:
            return date.fromisocalendar(int(m_week.group(1)), int(m_week.group(2)), 7)
        except ValueError:
            return None
    return None


def prune_local_digests(
    archive_root: Path | str,
    *,
    retention_days: int = DEFAULT_LOCAL_RETENTION_DAYS,
    tz_name: str = "UTC",
    now: datetime | None = None,
    leaf_subdir: bool = False,
) -> int:
    """Delete expired managed digest archives (> retention_days) without touching unrelated files."""
    if retention_days <= 0:
        return 0
    root = Path(archive_root).expanduser()
    if root.is_symlink() or not root.is_dir():
        return 0

    now_dt = _normalize_now_dt(now, tz_name=tz_name)
    cutoff_date = (now_dt - timedelta(days=int(retention_days))).date()

    target_dirs: list[Path] = []
    if leaf_subdir:
        target_dirs.append(root)
    else:
        for sub in _MANAGED_DIGEST_SUBDIRS:
            cand = root / sub
            if cand.is_dir() and not cand.is_symlink():
                target_dirs.append(cand)

    pruned = 0
    for d in target_dirs:
        try:
            entries = list(d.iterdir())
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_symlink() or not entry.is_file():
                    continue
                if not (_DIGEST_DATE_RE.match(entry.name) or _DIGEST_WEEK_RE.match(entry.name)):
                    continue
                file_date = _parse_managed_digest_date(entry.name)
                if file_date is None:
                    continue
                if file_date < cutoff_date:
                    entry.unlink()
                    pruned += 1
            except OSError:
                continue
    return pruned


def prune_transcript_cache(
    cache_dir: Path | str,
    *,
    retention_days: int = DEFAULT_LOCAL_RETENTION_DAYS,
    now: datetime | None = None,
) -> int:
    """Delete expired cached YouTube transcript JSON copies (> retention_days)."""
    if retention_days <= 0:
        return 0
    root = Path(cache_dir)
    if not root.is_dir() or root.is_symlink():
        return 0

    now_utc = _normalize_now_dt(now, tz_name="UTC")
    cutoff_ts = (now_utc - timedelta(days=int(retention_days))).timestamp()

    pruned = 0
    try:
        entries = list(root.iterdir())
    except OSError:
        return 0
    for entry in entries:
        try:
            if entry.is_symlink() or not entry.is_file():
                continue
            if not _TRANSCRIPT_CACHE_RE.match(entry.name):
                continue
            if entry.stat().st_mtime < cutoff_ts:
                entry.unlink()
                pruned += 1
        except OSError:
            continue
    return pruned


def prune_blog_cache(
    cache_dir: Path | str,
    *,
    retention_days: int = DEFAULT_LOCAL_RETENTION_DAYS,
    now: datetime | None = None,
) -> int:
    """Delete expired cached blog article JSON copies (> retention_days)."""
    if retention_days <= 0:
        return 0
    root = Path(cache_dir)
    if not root.is_dir() or root.is_symlink():
        return 0

    now_utc = _normalize_now_dt(now, tz_name="UTC")
    cutoff_ts = (now_utc - timedelta(days=int(retention_days))).timestamp()

    pruned = 0
    try:
        entries = list(root.iterdir())
    except OSError:
        return 0
    for entry in entries:
        try:
            if entry.is_symlink() or not entry.is_file():
                continue
            if not _BLOG_CACHE_RE.match(entry.name):
                continue
            if entry.stat().st_mtime < cutoff_ts:
                entry.unlink()
                pruned += 1
        except OSError:
            continue
    return pruned


def prune_user_local_artifacts(
    user_dir: Path | str,
    *,
    local_dir: Path | str | None = None,
    retention_days: int = DEFAULT_LOCAL_RETENTION_DAYS,
    tz_name: str = "UTC",
    now: datetime | None = None,
) -> dict[str, int]:
    """Sweep expired local digest archives, cached transcripts, and cached blog copies (> retention_days)."""
    if retention_days <= 0:
        return {"digests_pruned": 0, "transcripts_pruned": 0, "blogs_pruned": 0}
    u_dir = Path(user_dir).expanduser()
    digests_dirs: list[Path] = [u_dir / "digests"]
    seen: set[str] = {str((u_dir / "digests").resolve())}
    if local_dir is not None and str(local_dir).strip():
        custom = Path(local_dir).expanduser()
        try:
            resolved_custom = str(custom.resolve())
        except OSError:
            resolved_custom = str(custom)
        if resolved_custom not in seen:
            seen.add(resolved_custom)
            digests_dirs.append(custom)

    digests_pruned = sum(
        prune_local_digests(d, retention_days=retention_days, tz_name=tz_name, now=now)
        for d in digests_dirs
    )
    transcripts_pruned = prune_transcript_cache(
        u_dir / "cache" / "transcripts",
        retention_days=retention_days,
        now=now,
    )
    blogs_pruned = prune_blog_cache(
        u_dir / "cache" / "blogs",
        retention_days=retention_days,
        now=now,
    )
    return {
        "digests_pruned": digests_pruned,
        "transcripts_pruned": transcripts_pruned,
        "blogs_pruned": blogs_pruned,
    }
