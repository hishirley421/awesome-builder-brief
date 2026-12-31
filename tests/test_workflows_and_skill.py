from __future__ import annotations

import argparse
import re
import sys
import unittest
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
SCRIPTS_DIR = REPO_ROOT / "scripts"
for _p in (str(SRC_DIR), str(SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from builder_brief import cli
from check_repo_hygiene import check_repo


def _strip_yaml_comment(text: str) -> str:
    in_single = False
    in_double = False
    for idx, ch in enumerate(text):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            if idx == 0 or text[idx - 1].isspace():
                return text[:idx].rstrip()
    return text.rstrip()


def _parse_yaml_scalar(raw: str) -> Any:
    val = raw.strip()
    if not val:
        return None
    if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
        return val[1:-1]
    low = val.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in ("null", "~"):
        return None
    if val.startswith("[") and val.endswith("]"):
        inner = val[1:-1].strip()
        if not inner:
            return []
        return [_parse_yaml_scalar(part) for part in inner.split(",")]
    if re.fullmatch(r"-?\d+", val):
        return int(val)
    return val


def _split_yaml_key_val(text: str) -> tuple[str, str] | None:
    in_single = False
    in_double = False
    for idx, ch in enumerate(text):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == ":" and not in_single and not in_double:
            if idx + 1 == len(text) or text[idx + 1].isspace():
                key = text[:idx].strip().strip('"').strip("'")
                rest = text[idx + 1 :].strip()
                return key, rest
    return None


def _parse_yaml_lite(text: str) -> Any:
    """Minimal stdlib-only YAML subset parser for GitHub Actions workflow files."""
    raw_lines = text.splitlines()
    entries: list[tuple[int, str]] = []
    for line in raw_lines:
        stripped = line.lstrip(" ")
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(line) - len(stripped)
        entries.append((indent, stripped))

    def _collect_block_scalar(start_idx: int, parent_indent: int) -> tuple[str, int]:
        collected: list[str] = []
        idx = start_idx
        block_indent: int | None = None
        # Walk raw_lines around matching line so blank lines inside `run: |` stay intact
        seen = 0
        raw_pos = 0
        for raw_pos, raw_line in enumerate(raw_lines):
            s = raw_line.lstrip(" ")
            if not s or s.startswith("#"):
                continue
            if seen == start_idx - 1:
                raw_pos += 1
                break
            seen += 1

        while raw_pos < len(raw_lines):
            rl = raw_lines[raw_pos]
            if not rl.strip():
                collected.append("")
                raw_pos += 1
                continue
            ind = len(rl) - len(rl.lstrip(" "))
            if ind <= parent_indent:
                break
            if block_indent is None:
                block_indent = ind
            collected.append(rl[block_indent:] if len(rl) >= block_indent else rl.lstrip(" "))
            raw_pos += 1

        # Advance entry cursor past all non-empty/non-comment lines consumed inside block scalar
        while idx < len(entries) and entries[idx][0] > parent_indent:
            idx += 1
        return "\n".join(collected).rstrip("\n"), idx

    def _parse_block(idx: int, min_indent: int) -> tuple[Any, int]:
        if idx >= len(entries):
            return None, idx
        cur_indent, cur_text = entries[idx]
        if cur_indent < min_indent:
            return None, idx

        if cur_text == "-" or cur_text.startswith("- "):
            seq: list[Any] = []
            list_indent = cur_indent
            while idx < len(entries) and entries[idx][0] == list_indent:
                _, item_text = entries[idx]
                if not (item_text == "-" or item_text.startswith("- ")):
                    break
                after_dash = _strip_yaml_comment(item_text[1:].strip())
                idx += 1
                if not after_dash:
                    val, idx = _parse_block(idx, list_indent + 1)
                    seq.append(val)
                    continue
                kv = _split_yaml_key_val(after_dash)
                if kv is not None:
                    key, val_str = kv
                    item_map: dict[str, Any] = {}
                    inline_indent = list_indent + 2
                    if val_str in ("|", "|-", ">", ">-"):
                        block_val, idx = _collect_block_scalar(idx, list_indent)
                        item_map[key] = block_val
                    elif val_str:
                        item_map[key] = _parse_yaml_scalar(val_str)
                    else:
                        sub_val, idx = _parse_block(idx, inline_indent + 1)
                        item_map[key] = sub_val
                    while idx < len(entries) and entries[idx][0] >= inline_indent:
                        if entries[idx][0] > inline_indent:
                            break
                        sub_kv = _split_yaml_key_val(_strip_yaml_comment(entries[idx][1]))
                        if sub_kv is None:
                            break
                        sk, sv = sub_kv
                        idx += 1
                        if sv in ("|", "|-", ">", ">-"):
                            item_map[sk], idx = _collect_block_scalar(idx, inline_indent)
                        elif sv:
                            item_map[sk] = _parse_yaml_scalar(sv)
                        else:
                            item_map[sk], idx = _parse_block(idx, inline_indent + 1)
                    seq.append(item_map)
                else:
                    seq.append(_parse_yaml_scalar(after_dash))
            return seq, idx

        mapping: dict[str, Any] = {}
        map_indent = cur_indent
        while idx < len(entries) and entries[idx][0] == map_indent:
            _, line_text = entries[idx]
            if line_text == "-" or line_text.startswith("- "):
                break
            cleaned = _strip_yaml_comment(line_text)
            kv = _split_yaml_key_val(cleaned)
            if kv is None:
                raise AssertionError(f"Unexpected YAML line at indent {map_indent}: {line_text!r}")
            key, val_str = kv
            idx += 1
            if val_str in ("|", "|-", ">", ">-"):
                mapping[key], idx = _collect_block_scalar(idx, map_indent)
            elif val_str:
                mapping[key] = _parse_yaml_scalar(val_str)
            else:
                if idx < len(entries) and entries[idx][0] > map_indent:
                    mapping[key], idx = _parse_block(idx, map_indent + 1)
                else:
                    mapping[key] = None
        return mapping, idx

    parsed, _ = _parse_block(0, 0)
    return parsed


def _parse_frontmatter(md_text: str) -> tuple[dict[str, str], str]:
    lines = md_text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise AssertionError("SKILL.md must begin with YAML frontmatter '---'")
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        raise AssertionError("SKILL.md YAML frontmatter missing closing '---'")

    fm_lines = lines[1:end_idx]
    fm_text = "\n".join(fm_lines)
    if len(fm_text) > 1024:
        raise AssertionError(f"YAML frontmatter exceeds 1024 chars ({len(fm_text)})")

    fields: dict[str, str] = {}
    for line in fm_lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        kv = _split_yaml_key_val(stripped)
        if kv is None:
            raise AssertionError(f"Invalid YAML frontmatter line: {line!r}")
        k, v = kv
        fields[k] = str(_parse_yaml_scalar(v) or "")
    body = "\n".join(lines[end_idx + 1 :])
    return fields, body


def _subparser_choices_and_flags() -> dict[str, set[str]]:
    parser = cli.build_parser()
    sub_action = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    result: dict[str, set[str]] = {}
    for name, subp in sub_action.choices.items():
        flags: set[str] = set()
        for act in subp._actions:
            flags.update(act.option_strings)
            if isinstance(act, argparse._SubParsersAction):
                for nested in act.choices.values():
                    for nested_act in nested._actions:
                        flags.update(nested_act.option_strings)
        result[name] = flags
    return result


class WorkflowsAndSkillTests(unittest.TestCase):
    def test_skill_md_frontmatter_and_cli_command_alignment(self) -> None:
        skill_path = REPO_ROOT / "SKILL.md"
        self.assertTrue(skill_path.is_file(), f"Missing root SKILL.md at {skill_path}")
        skill_text = skill_path.read_text(encoding="utf-8")

        fields, body = _parse_frontmatter(skill_text)
        self.assertEqual(fields.get("name"), "awesome-builder-brief")
        desc = fields.get("description", "")
        self.assertTrue(desc.startswith("Use when "), f"description must start with 'Use when ': {desc!r}")
        self.assertLessEqual(len(desc), 500)
        self.assertNotIn("I ", desc)
        self.assertNotIn("we ", desc.lower())
        for workflow_leak in ("prepare-x", "record-x", "verify-yt", "fetch-yt", "prepare-blogs", "record-blogs", "fetch-blog", "prepare-gh-hn", "record-gh-hn", "5-step"):
            self.assertNotIn(workflow_leak, desc.lower(), f"description must stay trigger-only: {desc!r}")

        valid_map = _subparser_choices_and_flags()
        self.assertEqual(len(valid_map), 6)
        self.assertEqual(set(valid_map.keys()), {"morning", "deep", "source", "config", "doctor", "update"})

        # Every `brief <subcmd>` reference anywhere in SKILL.md must be a real CLI subcommand
        cmd_matches = re.findall(r"(?<![A-Za-z0-9_/-])brief\s+([a-z][a-z0-9-]*)", body)
        self.assertGreater(len(cmd_matches), 0, "Expected brief CLI commands in SKILL.md")
        for subcmd in cmd_matches:
            self.assertIn(subcmd, valid_map, f"SKILL.md references unknown brief subcommand: {subcmd!r}")

        # Verify long flags cited on concrete `brief <subcmd> ...` command invocations also exist
        for line in body.splitlines():
            for match in re.finditer(r"`([^`]*\bbrief\s+[a-z][a-z0-9-]*[^`]*)`", line):
                snippet = match.group(1)
                parts = snippet.split()
                for i, tok in enumerate(parts):
                    if tok.endswith("brief") and i + 1 < len(parts) and parts[i + 1] in valid_map:
                        subcmd = parts[i + 1]
                        for flag in re.findall(r"--[a-z][a-z0-9-]*", snippet):
                            self.assertIn(
                                flag,
                                valid_map[subcmd],
                                f"Unknown flag {flag!r} for `brief {subcmd}` in snippet {snippet!r}",
                            )

        # Ensure zero legacy command names or twitterapi_io remain in SKILL.md or core docs
        legacy_tokens = (
            "prepare-x",
            "record-x",
            "prepare-podcast-week",
            "fetch-yt",
            "verify-yt",
            "prepare-blogs",
            "record-blogs",
            "fetch-blog",
            "add-blog",
            "mute-blog",
            "prepare-gh-hn",
            "record-gh-hn",
            "resolve-channel",
            "add-channel",
            "mute-channel",
            "poll-podcasts",
            "brief auto",
            "brief demo",
            "brief draft",
            "brief feed-build",
            "brief sync-roster",
            "twitterapi_io",
            "TWITTERAPI_IO_KEY",
        )
        for doc_rel in ("SKILL.md", "AGENTS.md", "CLAUDE.md", "docs/REFERENCE.md", "docs/DELIVERY_RECIPES.md", "CONTRIBUTING.md"):
            doc_text = (REPO_ROOT / doc_rel).read_text(encoding="utf-8")
            for legacy in legacy_tokens:
                self.assertNotIn(legacy, doc_text, f"{doc_rel} must not contain legacy token {legacy!r}")

        # Mandatory 5-command workflow commands & gates
        for required_cmd in (
            "brief morning --prepare",
            "brief morning --record",
            "brief morning x --prepare",
            "brief morning x --record",
            "brief morning podcast --prepare",
            "brief morning blog --prepare",
            "brief morning blog --record",
            "brief morning gh-hn --prepare",
            "brief morning gh-hn --record",
            "brief morning --demo",
            "brief deep",
            "brief deep --verify",
            "brief source add",
            "brief source delete",
            "brief config",
            "brief config show",
            "brief config set",
            "brief doctor",
            "brief update",
            "python -m builder_brief.maintainer",
        ):
            self.assertIn(required_cmd, body, f"SKILL.md missing mandatory command {required_cmd!r}")

        for removed_cmd in (
            "doctor --online",
            "brief config setup",
            "brief source mute",
            "brief source resolve",
            "brief source poll",
        ):
            self.assertNotIn(removed_cmd, body, f"SKILL.md must not instruct removed command {removed_cmd!r}")

        # Platform detection + cross-directory SKILL_DIR + .venv bootstrap
        self.assertIn("SKILL_DIR", body)
        self.assertIn(".venv", body)
        self.assertIn("docs/DELIVERY_RECIPES.md", body)
        self.assertTrue((REPO_ROOT / "docs" / "DELIVERY_RECIPES.md").is_file())
        self.assertIn("openclaw", body.lower())
        for agent in ("claude code", "cursor", "codex", "antigravity"):
            self.assertIn(agent, body.lower())

        # Onboarding + starter sources as optional inspiration + languages + delivery freedom
        self.assertIn("2122626655709729074", body)
        for lang in ("en", "zh", "bilingual"):
            self.assertIn(f"`{lang}`", body)
        for d_mode in ("in_chat", "local_file", "openclaw", "mcp_guided", "custom_command"):
            self.assertIn(d_mode, body)
        self.assertIn("delivery.command", body)
        self.assertIn("--channel", body)
        self.assertIn("--to", body)
        self.assertIn("--channel last", body)
        self.assertIn("~/.awesome-builder-brief/prompts/", body)
        self.assertIn("~/.awesome-builder-brief/config.json", body)

        # Mode 1 & Mode 2 gates
        self.assertIn("read-only", body.lower())
        self.assertIn("after delivery", body.lower())
        self.assertIn("before delivering", body.lower())
        self.assertIn("creator analytics", body.lower())

        hygiene_errors = check_repo(REPO_ROOT, files=["SKILL.md"])
        self.assertEqual(hygiene_errors, [], msg="\n".join(hygiene_errors))

    def test_github_workflows_cover_ci_matrix_and_orphan_feeds_branch(self) -> None:
        ci_path = REPO_ROOT / ".github" / "workflows" / "ci.yml"
        feeds_path = REPO_ROOT / ".github" / "workflows" / "generate-feeds.yml"
        self.assertTrue(ci_path.is_file(), f"Missing CI workflow: {ci_path}")
        self.assertTrue(feeds_path.is_file(), f"Missing feeds workflow: {feeds_path}")

        ci = _parse_yaml_lite(ci_path.read_text(encoding="utf-8"))
        self.assertIsInstance(ci, dict)
        ci_on = ci.get("on")
        self.assertIsInstance(ci_on, dict)
        self.assertIn("main", ci_on["push"]["branches"])
        self.assertIn("main", ci_on["pull_request"]["branches"])

        ci_jobs = ci.get("jobs") or {}
        self.assertTrue(ci_jobs, "ci.yml must define at least one job")
        test_job = next(iter(ci_jobs.values()))
        strategy = test_job.get("strategy") or {}
        self.assertIs(strategy.get("fail-fast"), False)
        matrix = strategy.get("matrix") or {}

        combos: list[tuple[str, str]] = []
        if isinstance(matrix.get("include"), list):
            for entry in matrix["include"]:
                combos.append((str(entry["os"]), str(entry["python-version"])))
        else:
            for os_name in matrix.get("os") or []:
                for py_ver in matrix.get("python-version") or []:
                    combos.append((str(os_name), str(py_ver)))

        oses = {os_name for os_name, _ in combos}
        py_versions = {py for _, py in combos}
        self.assertTrue({"ubuntu-latest", "windows-latest"}.issubset(oses), combos)
        self.assertNotIn("macos-latest", oses, "macos-latest belongs in dedicated ci-macos.yml to isolate arm64 queue timeouts")
        self.assertTrue({"3.9", "3.10", "3.11", "3.12", "3.13"}.issubset(py_versions), combos)

        macos_ci_path = REPO_ROOT / ".github" / "workflows" / "ci-macos.yml"
        self.assertTrue(macos_ci_path.is_file(), f"Missing dedicated macOS CI workflow: {macos_ci_path}")
        macos_ci = _parse_yaml_lite(macos_ci_path.read_text(encoding="utf-8"))
        self.assertIn("workflow_dispatch", macos_ci.get("on") or {})
        self.assertTrue((macos_ci.get("on") or {}).get("schedule"), "ci-macos.yml must include weekly schedule")
        macos_job = next(iter((macos_ci.get("jobs") or {}).values()))
        self.assertEqual(macos_job.get("runs-on"), "macos-latest")
        macos_runs = "\n".join(str(s.get("run") or "") for s in (macos_job.get("steps") or []))
        self.assertIn("compileall -q src scripts tests examples", macos_runs)
        self.assertIn("unittest discover -s tests", macos_runs)
        self.assertIn("scripts/check_repo_hygiene.py", macos_runs)

        steps = test_job.get("steps") or []
        all_runs = "\n".join(str(s.get("run") or "") for s in steps)
        self.assertIn("requirements.txt", all_runs)
        self.assertIn("ruff check .", all_runs)
        self.assertIn("compileall -q src scripts tests examples", all_runs)
        self.assertIn("scripts/check_repo_hygiene.py", all_runs)
        self.assertIn("unittest discover -s tests", all_runs)
        self.assertIn("pip install --no-deps -e .", all_runs)

        expected_smokes = (
            "brief",
            "brief morning --demo",
            "brief morning x --demo",
            "brief morning blog --demo",
            "brief morning gh-hn --demo",
            "brief morning podcast --demo",
            "brief deep --demo yt",
            "brief deep --demo blog",
            "brief doctor",
            "brief update --check",
        )
        for workflow_name, run_text in (("ci.yml", all_runs), ("ci-macos.yml", macos_runs)):
            run_lines = [ln.strip() for ln in run_text.splitlines()]
            for smoke in expected_smokes:
                self.assertIn(smoke, run_lines, f"{workflow_name} missing smoke check {smoke!r}")

        # Ensure PYTHONUTF8=1 is set for cross-OS unittest/Windows safety
        job_env = test_job.get("env") or {}
        step_envs = [s.get("env") or {} for s in steps]
        has_utf8 = str(job_env.get("PYTHONUTF8") or "") == "1" or any(
            str(e.get("PYTHONUTF8") or "") == "1" for e in step_envs
        )
        self.assertTrue(has_utf8, "ci.yml must set PYTHONUTF8=1 for Windows subprocess safety")

        # Validate generate-feeds.yml
        feeds = _parse_yaml_lite(feeds_path.read_text(encoding="utf-8"))
        self.assertIsInstance(feeds, dict)
        feeds_on = feeds.get("on")
        self.assertIsInstance(feeds_on, dict)
        self.assertIn("workflow_dispatch", feeds_on)
        schedules = feeds_on.get("schedule") or []
        self.assertTrue(any(str(item.get("cron") or "") == "0 18 * * *" for item in schedules), schedules)

        perms = feeds.get("permissions") or {}
        self.assertEqual(perms.get("contents"), "write")
        self.assertTrue(feeds.get("concurrency"), "generate-feeds.yml must define concurrency")

        feeds_jobs = feeds.get("jobs") or {}
        self.assertTrue(feeds_jobs)
        feed_job = next(iter(feeds_jobs.values()))
        feed_steps = feed_job.get("steps") or []
        feed_runs = "\n".join(str(s.get("run") or "") for s in feed_steps)

        checkout_steps = [s for s in feed_steps if str(s.get("uses") or "").startswith("actions/checkout")]
        self.assertTrue(checkout_steps, "generate-feeds.yml must use actions/checkout")
        self.assertEqual((checkout_steps[0].get("with") or {}).get("ref"), "main")

        merged_env: dict[str, Any] = {}
        merged_env.update(feed_job.get("env") or {})
        for s in feed_steps:
            merged_env.update(s.get("env") or {})
        self.assertEqual(merged_env.get("SOCIALDATA_API_KEY"), "${{ secrets.SOCIALDATA_API_KEY }}")
        self.assertEqual(merged_env.get("X_BEARER_TOKEN"), "${{ secrets.X_BEARER_TOKEN }}")
        self.assertNotIn("TWITTERAPI_IO_KEY", merged_env)
        self.assertEqual(merged_env.get("X_API_PROVIDER"), "${{ vars.X_API_PROVIDER }}")
        self.assertEqual(merged_env.get("YOUTUBE_DATA_API_KEY"), "${{ secrets.YOUTUBE_DATA_API_KEY }}")

        self.assertIn("pip install .", feed_runs)
        self.assertIn("python -m builder_brief.maintainer feed-build", feed_runs)
        self.assertNotIn("brief feed-build", feed_runs)
        self.assertIn("--out-dir _feeds_out", feed_runs)
        self.assertIn("--prev-feeds-dir _prev_feeds", feed_runs)
        self.assertIn("--allow-partial-x", feed_runs)
        self.assertIn("--summary-out _feed_build_summary.json", feed_runs)
        self.assertIn("git ls-remote --exit-code --heads origin feeds", feed_runs)
        self.assertIn("set +e", feed_runs)
        self.assertIn("rc=$?", feed_runs)
        self.assertIn("set -e", feed_runs)
        self.assertIn("-eq 0", feed_runs)
        self.assertIn("-eq 2", feed_runs)
        self.assertIn('exit "$rc"', feed_runs)
        self.assertIn("git init -b feeds", feed_runs)
        self.assertIn("git push --force origin HEAD:refs/heads/feeds", feed_runs)
        self.assertIn("GITHUB_STEP_SUMMARY", feed_runs)
        self.assertIn("generated_at", feed_runs)
        self.assertIn("SocialData", feed_runs)
        self.assertIn("x_status", feed_runs)
        self.assertIn("feed-blogs.json", feed_runs)
        self.assertIn("blogs_status", feed_runs)
        self.assertIn("feed-gh-hn.json", feed_runs)
        self.assertIn("gh_hn_status", feed_runs)
        self.assertNotIn("refs/heads/main", feed_runs)

        hygiene_errors = check_repo(
            REPO_ROOT,
            files=[
                ".github/workflows/ci.yml",
                ".github/workflows/ci-macos.yml",
                ".github/workflows/generate-feeds.yml",
                ".github/workflows/release.yml",
                ".github/ISSUE_TEMPLATE/recommend-source.yml",
                ".github/ISSUE_TEMPLATE/bug-report.yml",
                "CONTRIBUTING.md",
                "AGENTS.md",
                "CLAUDE.md",
                "docs/REFERENCE.md",
                "docs/DELIVERY_RECIPES.md",
                "examples/hooks/send_telegram.py",
                "examples/hooks/send_email.py",
                "examples/hooks/send_feishu.py",
                "examples/hooks/send_webhook.py",
            ],
        )
        self.assertEqual(hygiene_errors, [], msg="\n".join(hygiene_errors))

        release_path = REPO_ROOT / ".github" / "workflows" / "release.yml"
        self.assertTrue(release_path.is_file(), f"Missing release workflow: {release_path}")
        release_doc = _parse_yaml_lite(release_path.read_text(encoding="utf-8"))
        self.assertIn("v*", release_doc["on"]["push"]["tags"])
        self.assertEqual((release_doc.get("permissions") or {}).get("contents"), "write")
        rel_steps = next(iter((release_doc.get("jobs") or {}).values())).get("steps") or []
        rel_runs = "\n".join(str(s.get("run") or "") for s in rel_steps)
        self.assertIn("gh release view", rel_runs)
        self.assertIn("--verify-tag", rel_runs)

        for template_name, min_body in (
            ("recommend-source.yml", 3),
            ("bug-report.yml", 4),
        ):
            issue_form_path = REPO_ROOT / ".github" / "ISSUE_TEMPLATE" / template_name
            self.assertTrue(issue_form_path.is_file(), f"Missing issue form: {issue_form_path}")
            issue_form = _parse_yaml_lite(issue_form_path.read_text(encoding="utf-8"))
            self.assertIsInstance(issue_form, dict)
            self.assertIn("body", issue_form)
            self.assertGreaterEqual(len(issue_form["body"]), min_body)


if __name__ == "__main__":
    unittest.main()
