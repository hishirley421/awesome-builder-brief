"""Safe git self-update and 24h-cached GitHub Release check for Awesome Builder Brief."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable

from builder_brief import __version__
from builder_brief.config import DEFAULT_USER_DIR, _default_repo_root
from builder_brief.io_utils import atomic_json_write, get_thread_session

GITHUB_REPO_SLUG = "hishirley421/awesome-builder-brief"
GITHUB_CLONE_URL = f"https://github.com/{GITHUB_REPO_SLUG}.git"
GITHUB_CLONE_CMD = f"git clone --depth 1 --single-branch {GITHUB_CLONE_URL}"
GITHUB_LATEST_RELEASE_URL = f"https://api.github.com/repos/{GITHUB_REPO_SLUG}/releases/latest"
GITHUB_RELEASES_PAGE_URL = f"https://github.com/{GITHUB_REPO_SLUG}/releases/latest"
UPDATE_CACHE_TTL_SECONDS = 24 * 3600
UPDATE_CACHE_FILENAME = "update_check.json"

_SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$")
_VERSION_ASSIGN_RE = re.compile(r"""^__version__\s*=\s*["']([^"']+)["']""", re.MULTILINE)
_HEX_SHA_RE = re.compile(r"^[0-9a-fA-F]{40}$")


def parse_semver(raw: str) -> tuple[int, int, int, int] | None:
    """Parse a semantic version string (with optional leading 'v') into a sortable 4-tuple."""
    if not isinstance(raw, str):
        return None
    cleaned = raw.strip()
    if cleaned.startswith(("v", "V")):
        cleaned = cleaned[1:]
    match = _SEMVER_RE.match(cleaned)
    if not match:
        return None
    major, minor, patch = int(match.group(1)), int(match.group(2)), int(match.group(3))
    prerelease = match.group(4)
    return (major, minor, patch, 0 if prerelease else 1)


def is_newer_version(current: str, latest: str) -> bool:
    """Return True iff both strings parse as semver and ``latest > current``."""
    parsed_current = parse_semver(current)
    parsed_latest = parse_semver(latest)
    if parsed_current is None or parsed_latest is None:
        return False
    return parsed_latest > parsed_current


def read_version_from_repo(repo_root: Path, fallback: str = __version__) -> str:
    """Read ``__version__`` from ``src/builder_brief/__init__.py`` on disk."""
    init_path = repo_root / "src" / "builder_brief" / "__init__.py"
    try:
        text = init_path.read_text(encoding="utf-8")
    except OSError:
        return fallback
    match = _VERSION_ASSIGN_RE.search(text)
    return match.group(1).strip() if match else fallback


def _read_update_cache(cache_path: Path) -> dict[str, Any] | None:
    try:
        if not cache_path.is_file():
            return None
        loaded = json.loads(cache_path.read_text(encoding="utf-8"))
        return loaded if isinstance(loaded, dict) else None
    except (OSError, ValueError, TypeError):
        return None


def _update_cache_after_pull(cache_path: Path, after_ver: str) -> None:
    cached = _read_update_cache(cache_path)
    if not cached:
        return
    cached_latest = cached.get("latest_version")
    if not isinstance(cached_latest, str) or parse_semver(cached_latest) is None:
        return
    if is_newer_version(after_ver, cached_latest):
        return
    release_url = str(cached.get("release_url") or GITHUB_RELEASES_PAGE_URL)
    if not release_url.startswith("https://"):
        release_url = GITHUB_RELEASES_PAGE_URL
    try:
        atomic_json_write(
            cache_path,
            {
                "checked_at": time.time(),
                "latest_version": after_ver.strip().lstrip("vV"),
                "release_url": release_url,
            },
        )
    except OSError:
        pass


def check_latest_release(
    *,
    user_dir: Path,
    current_version: str = __version__,
    allow_network: bool = True,
    force_refresh: bool = False,
    ttl_seconds: int = UPDATE_CACHE_TTL_SECONDS,
    timeout: float = 4.0,
    session_factory: Callable[[], Any] | None = None,
    now_ts: float | None = None,
) -> dict[str, Any]:
    """Check the latest GitHub Release with a 24h local cache; never raises."""
    cache_path = user_dir / "state" / UPDATE_CACHE_FILENAME
    now = time.time() if now_ts is None else float(now_ts)

    if not force_refresh:
        cached = _read_update_cache(cache_path)
        if cached is not None:
            raw_checked = cached.get("checked_at")
            raw_latest = cached.get("latest_version")
            if (
                isinstance(raw_checked, (int, float))
                and not isinstance(raw_checked, bool)
                and 0 <= (now - float(raw_checked)) < ttl_seconds
                and isinstance(raw_latest, str)
                and parse_semver(raw_latest) is not None
            ):
                latest_norm = raw_latest.strip().lstrip("vV")
                update_avail = is_newer_version(current_version, latest_norm)
                rel_url = str(cached.get("release_url") or GITHUB_RELEASES_PAGE_URL)
                if not rel_url.startswith("https://"):
                    rel_url = GITHUB_RELEASES_PAGE_URL
                return {
                    "status": "update_available" if update_avail else "up_to_date",
                    "current_version": current_version,
                    "latest_version": latest_norm,
                    "update_available": update_avail,
                    "release_url": rel_url,
                    "cached": True,
                    "checked_at": float(raw_checked),
                }

    if not allow_network:
        return {
            "status": "offline",
            "current_version": current_version,
            "latest_version": None,
            "update_available": False,
            "release_url": GITHUB_RELEASES_PAGE_URL,
            "cached": False,
            "checked_at": None,
        }

    resp = None
    try:
        sess = (session_factory or get_thread_session)()
        resp = sess.get(
            GITHUB_LATEST_RELEASE_URL,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": f"awesome-builder-brief/{current_version}",
            },
            timeout=timeout,
        )
        if int(getattr(resp, "status_code", 0) or 0) != 200:
            raise ValueError("non-200 release check response")
        data = resp.json()
        if not isinstance(data, dict):
            raise ValueError("release response is not a JSON object")
        tag = data.get("tag_name")
        if not isinstance(tag, str) or parse_semver(tag) is None:
            raise ValueError("invalid release tag_name")
        latest_version = tag.strip().lstrip("vV")
        html_url = data.get("html_url")
        release_url = html_url if isinstance(html_url, str) and html_url.startswith("https://") else GITHUB_RELEASES_PAGE_URL
    except Exception:
        return {
            "status": "unavailable",
            "current_version": current_version,
            "latest_version": None,
            "update_available": False,
            "release_url": GITHUB_RELEASES_PAGE_URL,
            "cached": False,
            "checked_at": None,
        }
    finally:
        close_fn = getattr(resp, "close", None)
        if callable(close_fn):
            try:
                close_fn()
            except Exception:
                pass

    try:
        atomic_json_write(
            cache_path,
            {
                "checked_at": now,
                "latest_version": latest_version,
                "release_url": release_url,
            },
        )
    except OSError:
        pass

    update_avail = is_newer_version(current_version, latest_version)
    return {
        "status": "update_available" if update_avail else "up_to_date",
        "current_version": current_version,
        "latest_version": latest_version,
        "update_available": update_avail,
        "release_url": release_url,
        "cached": False,
        "checked_at": now,
    }


def _run_cmd(args: list[str], *, timeout: float) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def _resolve_git_repo(base_dir: Path) -> tuple[bool, Path | None, str]:
    real_base = base_dir.resolve()
    if not shutil.which("git"):
        return (False, None, "git_not_found")
    try:
        res = _run_cmd(["git", "-C", str(real_base), "rev-parse", "--show-toplevel"], timeout=10.0)
    except (OSError, subprocess.SubprocessError):
        return (False, None, "not_git_repo")
    if res.returncode != 0:
        return (False, None, "not_git_repo")
    top_raw = (res.stdout or "").strip()
    if not top_raw:
        return (False, None, "not_git_repo")
    try:
        top_resolved = Path(top_raw).resolve()
    except OSError:
        return (False, None, "not_git_repo")
    if top_resolved != real_base:
        return (False, None, "not_git_repo")
    return (True, top_resolved, "")


def _file_sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    try:
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def _resolve_venv_python(repo_dir: Path) -> str:
    candidates = (
        repo_dir / ".venv" / "bin" / "python",
        repo_dir / ".venv" / "Scripts" / "python.exe",
    )
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return sys.executable


def _check_remote_head_sha(repo_dir: Path, branch: str, timeout: float = 10.0) -> str | None:
    try:
        res = _run_cmd(
            ["git", "-C", str(repo_dir), "ls-remote", "origin", f"refs/heads/{branch}"],
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if res.returncode != 0:
        return None
    first_line = next((ln.strip() for ln in (res.stdout or "").splitlines() if ln.strip()), "")
    if not first_line:
        return None
    sha = first_line.split()[0].strip()
    return sha if _HEX_SHA_RE.match(sha) else None


def _collect_git_state(repo_dir: Path) -> tuple[str | None, str | None, list[str]]:
    branch: str | None = None
    full_sha: str | None = None
    dirty_files: list[str] = []
    try:
        br_res = _run_cmd(["git", "-C", str(repo_dir), "rev-parse", "--abbrev-ref", "HEAD"], timeout=10.0)
        if br_res.returncode == 0:
            branch = (br_res.stdout or "").strip() or None
    except (OSError, subprocess.SubprocessError):
        branch = None

    try:
        sha_res = _run_cmd(["git", "-C", str(repo_dir), "rev-parse", "HEAD"], timeout=10.0)
        if sha_res.returncode == 0:
            cand_sha = (sha_res.stdout or "").strip()
            if cand_sha:
                full_sha = cand_sha
    except (OSError, subprocess.SubprocessError):
        full_sha = None

    try:
        st_res = _run_cmd(["git", "-C", str(repo_dir), "status", "--porcelain"], timeout=10.0)
        if st_res.returncode == 0:
            dirty_files = [ln.strip() for ln in (st_res.stdout or "").splitlines() if ln.strip()]
    except (OSError, subprocess.SubprocessError):
        dirty_files = []

    return branch, full_sha, dirty_files


def _trim_error_text(raw: str, limit: int = 240) -> str:
    cleaned = " ".join((raw or "").strip().split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 3] + "..."


def run_update(
    *,
    repo_root: Path | None = None,
    user_dir: Path | None = None,
    check_only: bool = False,
    allow_network: bool = True,
    timeout: float = 15.0,
    session_factory: Callable[[], Any] | None = None,
) -> dict[str, Any]:
    """Check for updates or safely fast-forward a local git clone of Awesome Builder Brief."""
    base_dir = (repo_root or _default_repo_root()).resolve()
    u_dir = user_dir or DEFAULT_USER_DIR
    current_ver = read_version_from_repo(base_dir, fallback=__version__)

    is_git_repo, resolved_repo, git_err = _resolve_git_repo(base_dir)
    repo_dir = resolved_repo if is_git_repo and resolved_repo is not None else base_dir
    branch: str | None = None
    before_full_sha: str | None = None
    dirty_files: list[str] = []
    if is_git_repo:
        branch, before_full_sha, dirty_files = _collect_git_state(repo_dir)
    before_sha = before_full_sha[:7] if before_full_sha else None

    def _result(
        *,
        ok: bool,
        status: str,
        message: str,
        updated_version: str | None = None,
        latest_version: str | None = None,
        update_available: bool = False,
        release_url: str = GITHUB_RELEASES_PAGE_URL,
        after_sha: str | None = None,
        remote_sha: str | None = None,
        changed: bool = False,
        deps_reinstalled: bool = False,
    ) -> dict[str, Any]:
        return {
            "ok": ok,
            "status": status,
            "check_only": check_only,
            "is_git_repo": is_git_repo,
            "repo_root": str(repo_dir),
            "branch": branch,
            "current_version": current_ver,
            "updated_version": updated_version if updated_version is not None else current_ver,
            "latest_version": latest_version,
            "update_available": update_available,
            "release_url": release_url,
            "before_sha": before_sha,
            "after_sha": after_sha if after_sha is not None else before_sha,
            "remote_sha": remote_sha[:7] if remote_sha else None,
            "changed": changed,
            "deps_reinstalled": deps_reinstalled,
            "dirty_files": dirty_files,
            "message": message,
        }

    if check_only:
        rel = check_latest_release(
            user_dir=u_dir,
            current_version=current_ver,
            allow_network=allow_network,
            force_refresh=True,
            session_factory=session_factory,
        )
        remote_full_sha: str | None = None
        if is_git_repo and allow_network and branch and branch != "HEAD":
            remote_full_sha = _check_remote_head_sha(repo_dir, branch, timeout=timeout)
        remote_ahead = bool(remote_full_sha and before_full_sha and remote_full_sha != before_full_sha)
        latest_ver = rel.get("latest_version")
        rel_url = str(rel.get("release_url") or GITHUB_RELEASES_PAGE_URL)
        update_avail = bool(rel.get("update_available") or remote_ahead)

        if not allow_network:
            return _result(
                ok=True,
                status="offline",
                latest_version=latest_ver,
                update_available=False,
                release_url=rel_url,
                message="Update check skipped (CI or BUILDER_BRIEF_OFFLINE is set).",
            )
        if not is_git_repo:
            if git_err == "git_not_found":
                msg = f"git not found on PATH; reinstall via `{GITHUB_CLONE_CMD}`."
            elif update_avail and latest_ver:
                msg = (
                    f"v{latest_ver} is available, but this install has no .git directory. "
                    f"Reinstall via `{GITHUB_CLONE_CMD}` to enable `brief update`."
                )
            else:
                msg = (
                    f"This install is a static copy without .git. "
                    f"Reinstall via `{GITHUB_CLONE_CMD}` to enable `brief update`."
                )
            return _result(
                ok=True,
                status="not_git_repo",
                latest_version=latest_ver,
                update_available=update_avail,
                release_url=rel_url,
                message=msg,
            )
        if update_avail:
            if rel.get("update_available") and latest_ver:
                msg = f"Update available: v{current_ver} -> v{latest_ver}. Run `brief update` to fast-forward."
            else:
                short_remote = remote_full_sha[:7] if remote_full_sha else "remote"
                msg = (
                    f"New commits found on origin/{branch} ({before_sha or 'local'} -> {short_remote}). "
                    "Run `brief update` to fast-forward."
                )
            return _result(
                ok=True,
                status="update_available",
                latest_version=latest_ver,
                update_available=True,
                release_url=rel_url,
                remote_sha=remote_full_sha,
                message=msg,
            )
        if rel.get("status") == "unavailable" and remote_full_sha is None:
            return _result(
                ok=False,
                status="check_failed",
                latest_version=None,
                update_available=False,
                release_url=rel_url,
                message="Could not reach GitHub Releases or origin remote to check for updates.",
            )
        return _result(
            ok=True,
            status="up_to_date",
            latest_version=latest_ver,
            update_available=False,
            release_url=rel_url,
            remote_sha=remote_full_sha,
            message=f"Already up to date (v{current_ver}).",
        )

    # Apply mode (`check_only=False`)
    if not is_git_repo:
        if git_err == "git_not_found":
            return _result(
                ok=False,
                status="git_not_found",
                message="`git` is required for `brief update`. Install git and retry.",
            )
        return _result(
            ok=False,
            status="not_git_repo",
            message=(
                "Cannot update a static copy without .git. "
                f"Reinstall via `{GITHUB_CLONE_CMD}` (or symlink your clone into your skills directory)."
            ),
        )
    if not allow_network:
        return _result(
            ok=False,
            status="offline",
            message="Updates are disabled while CI or BUILDER_BRIEF_OFFLINE is set.",
        )
    if branch == "HEAD" or not branch:
        return _result(
            ok=False,
            status="detached_head",
            message="Repository is in detached HEAD state. Run `git checkout main` before running `brief update`.",
        )
    if dirty_files:
        preview = ", ".join(dirty_files[:3])
        if len(dirty_files) > 3:
            preview += f" (+{len(dirty_files) - 3} more)"
        return _result(
            ok=False,
            status="dirty_worktree",
            message=(
                f"Working tree has uncommitted changes ({preview}). Commit or stash them before running `brief update`. "
                "Note: your config, .env, and custom prompts live separately in ~/.awesome-builder-brief/."
            ),
        )

    pyproject_path = repo_dir / "pyproject.toml"
    pyproject_before = _file_sha256(pyproject_path)

    try:
        pull_res = _run_cmd(["git", "-C", str(repo_dir), "pull", "--ff-only"], timeout=max(30.0, timeout))
    except (OSError, subprocess.SubprocessError) as exc:
        return _result(
            ok=False,
            status="pull_failed",
            message=f"`git pull --ff-only` failed: {_trim_error_text(str(exc))}",
        )
    if pull_res.returncode != 0:
        detail = _trim_error_text(pull_res.stderr or pull_res.stdout or "non-zero exit status")
        return _result(
            ok=False,
            status="pull_failed",
            message=f"`git pull --ff-only` failed: {detail}",
        )

    after_full_sha = before_full_sha
    try:
        sha_res = _run_cmd(["git", "-C", str(repo_dir), "rev-parse", "HEAD"], timeout=10.0)
        if sha_res.returncode == 0 and (sha_res.stdout or "").strip():
            after_full_sha = (sha_res.stdout or "").strip()
    except (OSError, subprocess.SubprocessError):
        pass

    after_sha = after_full_sha[:7] if after_full_sha else before_sha
    changed = bool(after_full_sha and before_full_sha and after_full_sha != before_full_sha)
    after_ver = read_version_from_repo(repo_dir, fallback=current_ver)
    pyproject_after = _file_sha256(pyproject_path)
    deps_reinstalled = False

    if changed and pyproject_before != pyproject_after:
        py_exe = _resolve_venv_python(repo_dir)
        try:
            pip_res = _run_cmd([py_exe, "-m", "pip", "install", "-e", str(repo_dir)], timeout=120.0)
        except (OSError, subprocess.SubprocessError) as exc:
            return _result(
                ok=False,
                status="pip_failed",
                updated_version=after_ver,
                after_sha=after_sha,
                changed=True,
                deps_reinstalled=False,
                message=(
                    f"Code updated ({before_sha} -> {after_sha}), but reinstalling dependencies failed: "
                    f"{_trim_error_text(str(exc))}. Run `{py_exe} -m pip install -e {repo_dir}` manually."
                ),
            )
        if pip_res.returncode != 0:
            detail = _trim_error_text(pip_res.stderr or pip_res.stdout or "pip returned non-zero status")
            return _result(
                ok=False,
                status="pip_failed",
                updated_version=after_ver,
                after_sha=after_sha,
                changed=True,
                deps_reinstalled=False,
                message=(
                    f"Code updated ({before_sha} -> {after_sha}), but reinstalling dependencies failed: "
                    f"{detail}. Run `{py_exe} -m pip install -e {repo_dir}` manually."
                ),
            )
        deps_reinstalled = True

    _update_cache_after_pull(u_dir / "state" / UPDATE_CACHE_FILENAME, after_ver)

    if changed:
        dep_note = " Dependencies reinstalled in .venv." if deps_reinstalled else " Dependencies unchanged."
        if after_ver != current_ver:
            ver_note = f"v{current_ver} -> v{after_ver}"
        else:
            ver_note = f"v{after_ver} ({before_sha} -> {after_sha})"
        return _result(
            ok=True,
            status="updated",
            updated_version=after_ver,
            after_sha=after_sha,
            changed=True,
            deps_reinstalled=deps_reinstalled,
            message=f"Updated {ver_note}.{dep_note}",
        )

    return _result(
        ok=True,
        status="up_to_date",
        updated_version=after_ver,
        after_sha=after_sha,
        changed=False,
        deps_reinstalled=False,
        message=f"Already up to date (v{after_ver} @ {after_sha or 'HEAD'}).",
    )


__all__ = [
    "GITHUB_CLONE_URL",
    "GITHUB_LATEST_RELEASE_URL",
    "GITHUB_RELEASES_PAGE_URL",
    "GITHUB_REPO_SLUG",
    "UPDATE_CACHE_FILENAME",
    "UPDATE_CACHE_TTL_SECONDS",
    "check_latest_release",
    "is_newer_version",
    "parse_semver",
    "read_version_from_repo",
    "run_update",
]
