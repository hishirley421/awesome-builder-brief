#!/usr/bin/env python3
from __future__ import annotations

import ast
import os
import re
import subprocess
import sys
from pathlib import Path

FORBIDDEN_LLM_SDKS = (
    "openai",
    "anthropic",
    "google.genai",
    "google.generativeai",
    "litellm",
)

SECRET_PATTERNS = (
    ("OpenAI/Anthropic-style key", re.compile(r"\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{16,}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("URL with embedded credentials", re.compile(r"https?://[^/\s:@<>]+:[^/\s@<>]+@")),
)

HOME_PATH_PATTERNS = (
    re.compile(r"(?<![A-Za-z0-9_])/(?:Users|home)/[A-Za-z0-9._-]+(?:/|(?=\s|`|$|['\"),:\]]))"),
    re.compile(r"\bC:[\\/]Users[\\/][A-Za-z0-9._-]+"),
)

SKIP_DIRS = {
    ".git",
    ".venv",
    "__pycache__",
    ".superpowers",
    "_feeds_out",
    "dist",
    "build",
    ".pytest_cache",
    ".ruff_cache",
    "node_modules",
}

MD_LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)]+)\)")
HTML_MEDIA_TAG_RE = re.compile(r"<(?:img|source)\b[^>]*>", re.IGNORECASE)
HTML_MEDIA_ATTR_RE = re.compile(r"""\b(?:src|srcset)\s*=\s*(?:"([^"]+)"|'([^']+)')""", re.IGNORECASE)
INLINE_CODE_RE = re.compile(r"`[^`]*`")
FENCE_RE = re.compile(r"^\s*(```|~~~)")


def _discover_files(root: Path) -> list[Path]:
    if (root / ".git").exists():
        try:
            res = subprocess.run(
                ["git", "-C", str(root), "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
                capture_output=True,
                check=True,
            )
            raw = res.stdout.decode("utf-8", errors="replace")
            rels = [p for p in raw.split("\x00") if p]
            return [root / p for p in rels if (root / p).is_file()]
        except (OSError, subprocess.SubprocessError):
            pass

    discovered: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [
            d
            for d in sorted(dirnames)
            if d not in SKIP_DIRS and not d.endswith(".egg-info")
        ]
        for fname in sorted(filenames):
            if fname == ".DS_Store" or (fname.startswith(".env") and fname != ".env.example"):
                continue
            discovered.append(Path(dirpath) / fname)
    return discovered


def _check_python_imports(rel: str, text: str) -> list[str]:
    errors: list[str] = []
    try:
        tree = ast.parse(text, filename=rel)
    except SyntaxError as exc:
        return [f"{rel}:{exc.lineno or 1}: SyntaxError while checking imports: {exc.msg}"]

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.name
                for forbidden in FORBIDDEN_LLM_SDKS:
                    if name == forbidden or name.startswith(forbidden + "."):
                        errors.append(f"{rel}:{node.lineno}: forbidden LLM SDK import '{name}'")
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            for forbidden in FORBIDDEN_LLM_SDKS:
                if mod == forbidden or mod.startswith(forbidden + "."):
                    errors.append(f"{rel}:{node.lineno}: forbidden LLM SDK import from '{mod}'")
            if mod == "google":
                for alias in node.names:
                    if alias.name in {"genai", "generativeai"}:
                        errors.append(
                            f"{rel}:{node.lineno}: forbidden LLM SDK import 'google.{alias.name}'"
                        )
    return errors


def _check_secrets_and_paths(rel: str, text: str) -> list[str]:
    errors: list[str] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        for label, pattern in SECRET_PATTERNS:
            if pattern.search(line):
                errors.append(f"{rel}:{lineno}: potential secret ({label}) detected")
        for pattern in HOME_PATH_PATTERNS:
            match = pattern.search(line)
            if match:
                errors.append(f"{rel}:{lineno}: personal home path '{match.group(0)}' detected")
    return errors


def _strip_fences_and_inline_code(text: str) -> list[tuple[int, str]]:
    lines: list[tuple[int, str]] = []
    in_fence = False
    fence_marker = ""
    for lineno, line in enumerate(text.splitlines(), start=1):
        fence_match = FENCE_RE.match(line)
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
        cleaned = INLINE_CODE_RE.sub("", line)
        lines.append((lineno, cleaned))
    return lines


def _check_markdown_links(root: Path, md_path: Path, rel: str, text: str) -> list[str]:
    errors: list[str] = []
    root_resolved = root.resolve()

    def _validate_target(lineno: int, raw_target: str) -> None:
        raw_t = raw_target.strip()
        if not raw_t:
            return
        if raw_t.startswith("<") and ">" in raw_t:
            target = raw_t[1 : raw_t.index(">")].strip()
        else:
            target = raw_t.split()[0].strip()

        lower = target.lower()
        if (
            not target
            or target.startswith("#")
            or lower.startswith(("http://", "https://", "mailto:", "tel:", "data:"))
        ):
            return

        path_part = target.split("#", 1)[0].split("?", 1)[0]
        if not path_part:
            return

        resolved = (md_path.parent / path_part).resolve()
        try:
            resolved.relative_to(root_resolved)
        except ValueError:
            errors.append(f"{rel}:{lineno}: relative link escapes repo root: '{target}'")
            return

        if not resolved.exists():
            errors.append(f"{rel}:{lineno}: broken relative link: '{target}'")

    for lineno, line in _strip_fences_and_inline_code(text):
        for match in MD_LINK_RE.finditer(line):
            _validate_target(lineno, match.group(1))
        for tag_match in HTML_MEDIA_TAG_RE.finditer(line):
            for attr_match in HTML_MEDIA_ATTR_RE.finditer(tag_match.group(0)):
                raw_attr = attr_match.group(1) if attr_match.group(1) is not None else attr_match.group(2)
                for candidate in (raw_attr or "").split(","):
                    _validate_target(lineno, candidate)
    return errors


def check_repo(root: Path, files: list[str] | None = None) -> list[str]:
    root = Path(root)
    if files is not None:
        paths = [root / f for f in files if (root / f).is_file()]
    else:
        paths = _discover_files(root)

    errors: list[str] = []
    root_resolved = root.resolve()

    for path in paths:
        try:
            rel = path.resolve().relative_to(root_resolved).as_posix()
        except ValueError:
            rel = path.as_posix()

        try:
            raw_bytes = path.read_bytes()
        except OSError as exc:
            errors.append(f"{rel}: failed to read file: {exc}")
            continue

        if b"\x00" in raw_bytes:
            continue

        try:
            text = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            continue

        if path.suffix == ".py" and (
            rel.startswith("src/") or rel.startswith("scripts/") or rel.startswith("examples/")
        ):
            errors.extend(_check_python_imports(rel, text))

        errors.extend(_check_secrets_and_paths(rel, text))

        if path.suffix.lower() == ".md":
            errors.extend(_check_markdown_links(root, path, rel, text))

    return errors


def main() -> int:
    repo_root = Path(__file__).resolve().parents[1]
    errors = check_repo(repo_root)
    if errors:
        for err in errors:
            print(f"[FAIL] {err}", file=sys.stderr)
        return 1
    print("[OK] Repo hygiene checks passed (links, secrets/paths, zero-LLM-SDK guard).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
