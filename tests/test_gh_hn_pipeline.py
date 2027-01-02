from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

REPO_ROOT = Path(__file__).resolve().parents[1]

_FORBIDDEN_HTML_TAGS = ("<b>", "</b>", "<a href=", "<br>", "<br/>", "<i>", "<code>")


def _make_gh_row(
    href: str,
    *,
    desc: str = "",
    lang: str = "",
    stars: str = "",
    forks: str = "",
    period: str = "",
) -> str:
    parts = [
        '<article class="Box-row">',
        f'  <h2 class="h3 lh-condensed"><a href="{href}"> {href.strip("/")} </a></h2>',
    ]
    if desc:
        parts.append(f'  <p class="col-9 color-fg-muted my-1 pr-4">{desc}</p>')
    parts.append('  <div class="f6 color-fg-muted mt-2">')
    if lang:
        parts.append(f'    <span itemprop="programmingLanguage">{lang}</span>')
    if stars:
        parts.append(f'    <a href="{href}/stargazers">{stars}</a>')
    if forks:
        parts.append(f'    <a href="{href}/forks">{forks}</a>')
    if period:
        parts.append(f'    <span class="d-inline-block float-sm-right">{period}</span>')
    parts.append("  </div>")
    parts.append("</article>")
    return "\n".join(parts)


class GhHnPipelineTests(unittest.TestCase):
    def test_constants_and_resolve_since_with_timezone(self) -> None:
        from builder_brief.gh_hn_fetcher import (
            DEFAULT_GH_FRESH_MAX,
            DEFAULT_GH_FRESH_MIN,
            DEFAULT_HN_LIMIT,
            DEFAULT_HN_WINDOW_HOURS,
            GH_HN_SEEN_KEEP_DAYS,
            resolve_since,
        )

        self.assertEqual(GH_HN_SEEN_KEEP_DAYS, 30)
        self.assertEqual(DEFAULT_GH_FRESH_MIN, 5)
        self.assertEqual(DEFAULT_GH_FRESH_MAX, 8)
        self.assertEqual(DEFAULT_HN_LIMIT, 8)
        self.assertEqual(DEFAULT_HN_WINDOW_HOURS, 36)

        # 2026-12-26 is Saturday (weekday=5); 2026-12-27 is Sunday (weekday=6)
        sat_utc = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
        sun_utc = datetime(2026, 12, 27, 12, 0, tzinfo=timezone.utc)
        sat_late_utc = datetime(2026, 12, 26, 23, 0, tzinfo=timezone.utc)  # Sun 07:00 in Asia/Shanghai

        self.assertEqual(resolve_since("daily", now=sun_utc), "daily")
        self.assertEqual(resolve_since("WEEKLY", now=sat_utc), "weekly")
        self.assertEqual(resolve_since("auto", tz_name="UTC", now=sat_utc), "daily")
        self.assertEqual(resolve_since("auto", tz_name="UTC", now=sun_utc), "weekly")
        self.assertEqual(resolve_since(None, tz_name="UTC", now=sun_utc), "weekly")
        self.assertEqual(resolve_since("", tz_name="UTC", now=sat_utc), "daily")
        # Timezone crossover check
        self.assertEqual(resolve_since("auto", tz_name="UTC", now=sat_late_utc), "daily")
        self.assertEqual(resolve_since("auto", tz_name="Asia/Shanghai", now=sat_late_utc), "weekly")

    def test_parse_trending_html_filters_non_repos_and_tags_seen_history(self) -> None:
        from builder_brief.gh_hn_fetcher import parse_trending_html

        raw_html = "\n".join(
            [
                _make_gh_row("/sponsors/acme-corp", desc="Sponsor card"),
                _make_gh_row("/topics/agents", desc="Topic card"),
                _make_gh_row("/collections/ml-tools", desc="Collection card"),
                _make_gh_row("/orgs/open-lab", desc="Org card"),
                _make_gh_row("/marketplace/ci-app", desc="Marketplace card"),
                _make_gh_row("/apps/bot-app", desc="Apps card"),
                _make_gh_row("/features/actions", desc="Features card"),
                _make_gh_row("/single-segment", desc="Not owner/repo"),
                _make_gh_row(
                    "/acme/FastKernel",
                    desc="Low-latency &amp; <b>Triton</b> kernels for inference",
                    lang="Python",
                    stars="12,345",
                    forks="890",
                    period="1,200 stars today",
                ),
                _make_gh_row(
                    "/builder/tiny-db",
                    desc="",
                    lang="",
                    stars="420",
                    forks="15",
                    period="95 stars today",
                ),
            ]
        )

        seen = {"https://github.com/acme/fastkernel/": "2026-12-18"}
        repos = parse_trending_html(raw_html, seen_history=seen, source_tag="Python backfill")

        self.assertEqual(len(repos), 2)
        self.assertEqual(repos[0]["rank"], 1)
        self.assertEqual(repos[0]["repo"], "acme/FastKernel")
        self.assertEqual(repos[0]["url"], "https://github.com/acme/FastKernel")
        self.assertEqual(repos[0]["description"], "Low-latency & Triton kernels for inference")
        self.assertEqual(repos[0]["language"], "Python")
        self.assertEqual(repos[0]["total_stars"], "12,345")
        self.assertEqual(repos[0]["forks"], "890")
        self.assertEqual(repos[0]["period_stars"], "1,200 stars today")
        self.assertEqual(repos[0]["prev_date"], "2026-12-18")
        self.assertEqual(repos[0]["source_tag"], "Python backfill")
        self.assertEqual(repos[0]["readme_excerpt"], "")

        self.assertEqual(repos[1]["rank"], 2)
        self.assertEqual(repos[1]["repo"], "builder/tiny-db")
        self.assertEqual(repos[1]["language"], "Unknown")
        self.assertEqual(repos[1]["description"], "")
        self.assertIsNone(repos[1]["prev_date"])

    def test_clean_readme_strips_html_comments_badges_and_caps_length(self) -> None:
        from builder_brief.gh_hn_fetcher import clean_readme

        raw_md = (
            "<!-- hidden banner comment -->\n"
            "<script>alert('x')</script>\n"
            "<style>.x { color: red; }</style>\n"
            '<p align="center"><img src="logo.png" /></p>\n'
            "[![Build](https://img.shields.io/ci.svg)](https://ci.example)\n"
            "![Banner](banner.png)\n"
            "---\n"
            "# FastKernel &amp; Runtime\n"
            "Zero-copy [KV cache](https://docs.example/kv) engine for local GPUs.\n"
            "Supports FP8 &lt; 1ms p99 latency on consumer cards.\n"
        )
        cleaned = clean_readme(raw_md, max_chars=200)
        self.assertNotIn("hidden banner", cleaned)
        self.assertNotIn("alert", cleaned)
        self.assertNotIn("shields.io", cleaned)
        self.assertNotIn("<p", cleaned)
        self.assertIn("FastKernel & Runtime", cleaned)
        self.assertIn("Zero-copy KV cache engine for local GPUs.", cleaned)
        self.assertIn("FP8 < 1ms p99 latency", cleaned)
        self.assertLessEqual(len(cleaned), 200)

    def test_fetch_github_trending_retries_backfills_and_fetches_fresh_readmes_only(self) -> None:
        from builder_brief import gh_hn_fetcher

        main_html = "\n".join(
            [
                _make_gh_row("/org/old-one", desc="Seen earlier", lang="Go", stars="5,000", period="300 stars today"),
                _make_gh_row("/org/old-two", desc="Also seen", lang="Rust", stars="8,000", period="250 stars today"),
                _make_gh_row("/org/fresh-main", desc="Main newcomer", lang="C++", stars="900", period="410 stars today"),
            ]
        )
        py_html = "\n".join(
            [
                _make_gh_row("/org/fresh-main", desc="Dup from main", lang="Python", stars="900", period="410 stars today"),
                _make_gh_row("/org/old-one", desc="Seen in py", lang="Python", stars="5,000", period="300 stars today"),
                _make_gh_row("/py/new-1", desc="Py fresh 1", lang="Python", stars="700", period="210 stars today"),
                _make_gh_row("/py/new-2", desc="Py fresh 2", lang="Python", stars="600", period="190 stars today"),
            ]
        )
        ts_html = "\n".join(
            [
                _make_gh_row("/ts/new-1", desc="TS fresh 1", lang="TypeScript", stars="500", period="180 stars today"),
                _make_gh_row("/ts/new-2", desc="TS fresh 2", lang="TypeScript", stars="450", period="160 stars today"),
                _make_gh_row("/ts/new-3", desc="TS fresh 3", lang="TypeScript", stars="400", period="150 stars today"),
            ]
        )

        main_calls = {"count": 0}
        readme_urls_requested: list[str] = []

        def _fake_get(url: str, **_kwargs):
            resp = MagicMock()
            resp.headers = {}
            resp.raise_for_status = MagicMock()
            if url == "https://github.com/trending?since=daily":
                main_calls["count"] += 1
                if main_calls["count"] == 1:
                    resp.status_code = 429
                    resp.headers = {"Retry-After": "1"}
                    resp.text = "rate limited"
                    return resp
                resp.status_code = 200
                resp.text = main_html
                return resp
            if url == "https://github.com/trending/python?since=daily":
                resp.status_code = 200
                resp.text = py_html
                return resp
            if url == "https://github.com/trending/typescript?since=daily":
                resp.status_code = 200
                resp.text = ts_html
                return resp
            if url.startswith("https://raw.githubusercontent.com/"):
                readme_urls_requested.append(url)
                if "/py/new-2/HEAD/README.md" in url:
                    resp.status_code = 404
                    resp.text = ""
                    return resp
                if "/py/new-2/HEAD/readme.md" in url:
                    resp.status_code = 200
                    resp.text = "Lowercase readme content with real architecture benchmarks."
                    return resp
                resp.status_code = 200
                resp.text = f"README details for {url} describing mechanism and latency."
                return resp
            resp.status_code = 404
            resp.text = ""
            return resp

        sess = MagicMock()
        sess.get.side_effect = _fake_get

        seen = {
            "https://github.com/org/old-one": "2026-12-10",
            "https://github.com/org/old-two": "2026-12-12",
        }
        with patch.object(gh_hn_fetcher, "get_thread_session", return_value=sess), patch.object(
            gh_hn_fetcher, "_retry_sleep", return_value=None
        ):
            data = gh_hn_fetcher.fetch_github_trending(
                since="daily",
                limit=10,
                seen_history=seen,
                min_fresh=5,
                max_fresh=5,
            )

        self.assertEqual(main_calls["count"], 2)
        self.assertEqual(data["since"], "daily")
        self.assertEqual(data["raw_count"], 3)
        self.assertEqual(len(data["fresh_repos"]), 5)
        self.assertEqual(len(data["recurring_repos"]), 2)
        self.assertEqual([r["rank"] for r in data["fresh_repos"]], [1, 2, 3, 4, 5])

        fresh_names = [r["repo"] for r in data["fresh_repos"]]
        self.assertEqual(fresh_names, ["org/fresh-main", "py/new-1", "py/new-2", "ts/new-1", "ts/new-2"])
        self.assertEqual(data["fresh_repos"][0]["source_tag"], "")
        self.assertEqual(data["fresh_repos"][1]["source_tag"], "Python backfill")
        self.assertEqual(data["fresh_repos"][3]["source_tag"], "TypeScript backfill")

        # READMEs fetched ONLY for fresh repos, with readme.md fallback working
        for r in data["fresh_repos"]:
            self.assertTrue(r["readme_excerpt"], f"missing readme for {r['repo']}")
        self.assertIn("Lowercase readme content", data["fresh_repos"][2]["readme_excerpt"])
        for r in data["recurring_repos"]:
            self.assertEqual(r["readme_excerpt"], "")
        self.assertFalse(any("old-one" in u or "old-two" in u for u in readme_urls_requested))

    def test_fetch_github_trending_zero_fresh_falls_back_to_top3_recurring_readmes(self) -> None:
        from builder_brief import gh_hn_fetcher

        main_html = "\n".join(
            _make_gh_row(f"/org/seen-{i}", desc=f"Seen {i}", lang="Rust", stars="1,000", period="100 stars today")
            for i in range(1, 5)
        )
        seen = {f"https://github.com/org/seen-{i}": "2026-12-15" for i in range(1, 5)}

        readme_targets: list[str] = []

        def _fake_get(url: str, **_kwargs):
            resp = MagicMock()
            resp.headers = {}
            resp.raise_for_status = MagicMock()
            if "github.com/trending" in url:
                resp.status_code = 200
                resp.text = main_html
                return resp
            if "raw.githubusercontent.com" in url:
                readme_targets.append(url)
                resp.status_code = 200
                resp.text = "Fallback README summary for recurring trending repository."
                return resp
            resp.status_code = 404
            resp.text = ""
            return resp

        sess = MagicMock()
        sess.get.side_effect = _fake_get

        with patch.object(gh_hn_fetcher, "get_thread_session", return_value=sess):
            data = gh_hn_fetcher.fetch_github_trending(since="daily", seen_history=seen)

        self.assertEqual(len(data["fresh_repos"]), 0)
        self.assertEqual(len(data["recurring_repos"]), 4)
        self.assertEqual(len(readme_targets), 3)
        self.assertTrue(all(r["readme_excerpt"] for r in data["recurring_repos"][:3]))
        self.assertEqual(data["recurring_repos"][3]["readme_excerpt"], "")

    def test_fetch_hn_top_fuses_sources_dedups_and_enriches_with_3_tier_comment_fallback(self) -> None:
        from builder_brief import gh_hn_fetcher

        fixed_now = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)
        now_ts = int(fixed_now.timestamp())

        algolia_story_resp = {
            "hits": [
                # Story 101: Best + Top, Firebase comments primary
                {
                    "objectID": "101",
                    "title": "PostgreSQL 19 Async IO Benchmarks",
                    "url": "https://db.example.com/pg19-io",
                    "points": 320,
                    "num_comments": 150,
                    "author": "pgdev",
                    "created_at_i": now_ts - 3600,
                },
                # Story 102: Duplicate external URL of 101 with lower heat -> should be deduped!
                {
                    "objectID": "102",
                    "title": "PG 19 Async IO (repost)",
                    "url": "https://www.db.example.com/pg19-io/?utm_source=hn",
                    "points": 40,
                    "num_comments": 10,
                    "author": "reposter",
                    "created_at_i": now_ts - 1800,
                },
                # Story 103: Previously seen -> triggers backup candidate inclusion; Algolia flat fallback
                {
                    "objectID": "103",
                    "title": "SQLite WAL Locking Deep Dive",
                    "url": "https://sqlite.example.com/wal",
                    "points": 280,
                    "num_comments": 90,
                    "author": "sqlfan",
                    "created_at_i": now_ts - 7200,
                },
                # Story 104: Self-post (Ask HN) -> Algolia tree fallback + story_text as excerpt
                {
                    "objectID": "104",
                    "title": "Ask HN: Best local LLM inference profiler?",
                    "url": "",
                    "points": 200,
                    "num_comments": 80,
                    "author": "asker",
                    "created_at_i": now_ts - 5400,
                },
                # Story 105: Stale (>48h) -> should be filtered out
                {
                    "objectID": "105",
                    "title": "Old News From Last Week",
                    "url": "https://old.example.com/news",
                    "points": 900,
                    "num_comments": 400,
                    "author": "oldie",
                    "created_at_i": now_ts - 60 * 3600,
                },
            ]
        }

        def _fake_get(url: str, **_kwargs):
            resp = MagicMock()
            resp.status_code = 200
            resp.raise_for_status = MagicMock()
            if url.endswith("/topstories.json"):
                resp.json.return_value = [101, 104]
            elif url.endswith("/beststories.json"):
                resp.json.return_value = [101, 103]
            elif "tags=story" in url:
                resp.json.return_value = algolia_story_resp
            elif "tags=front_page" in url:
                resp.json.return_value = {"hits": []}
            elif url.endswith("/item/101.json"):
                resp.json.return_value = {"id": 101, "kids": [201, 202, 203, 204]}
            elif url.endswith("/item/201.json"):
                resp.json.return_value = {"id": 201, "deleted": True, "text": "deleted comment"}
            elif url.endswith("/item/202.json"):
                resp.json.return_value = {"id": 202, "by": "shorty", "text": "Too short"}
            elif url.endswith("/item/203.json"):
                resp.json.return_value = {
                    "id": 203,
                    "by": "alice",
                    "kids": [301, 302],
                    "text": "io_uring cuts syscalls by 40% on NVMe arrays under heavy random reads in our production cluster.",
                }
            elif url.endswith("/item/204.json"):
                resp.json.return_value = {
                    "id": 204,
                    "by": "bob",
                    "kids": [303],
                    "text": "Watch out for kernel memory pinning limits when enabling io_uring inside multi-tenant containers.",
                }
            elif url.endswith("/item/103.json"):
                # Firebase returns empty kids -> should fall back to Algolia flat search
                resp.json.return_value = {"id": 103, "kids": []}
            elif "tags=comment,story_103" in url:
                resp.json.return_value = {
                    "hits": [
                        {
                            "author": "wal_expert",
                            "points": 12,
                            "children": [1, 2, 3],
                            "comment_text": "Checkpointing stalls happen whenever a long-running read transaction pins the WAL frame index.",
                        },
                        {
                            "author": "ops_eng",
                            "points": 5,
                            "children": [],
                            "comment_text": "Setting busy_timeout plus WAL auto-checkpointing solved 99% of our write contention spikes.",
                        },
                    ]
                }
            elif url.endswith("/item/104.json"):
                # Firebase returns 500 -> triggers Algolia flat (empty) -> Algolia tree fallback
                resp.status_code = 500
                resp.json.return_value = {}
            elif "tags=comment,story_104" in url:
                resp.json.return_value = {"hits": []}
            elif url.endswith("/api/v1/items/104"):
                resp.json.return_value = {
                    "id": 104,
                    "text": "Looking for a lightweight profiler for KV cache bandwidth and token latency on local GPUs.",
                    "children": [
                        {
                            "author": "cuda_dev",
                            "children": [1],
                            "text": "Nsight Systems paired with llama.cpp trace markers gives exact kernel overlap timelines.",
                        }
                    ],
                }
            else:
                resp.status_code = 404
                resp.json.return_value = {}
            return resp

        sess = MagicMock()
        sess.get.side_effect = _fake_get

        article_calls: list[str] = []

        def _fake_article(url: str, **kwargs) -> str:
            article_calls.append(url)
            self.assertEqual(kwargs.get("max_chars"), 1000)
            self.assertEqual(kwargs.get("min_chars"), 120)
            return f"Article summary extracted safely from {url} with detailed engineering metrics."

        seen = {"https://sqlite.example.com/wal": "2026-12-20"}
        with patch.object(gh_hn_fetcher, "get_thread_session", return_value=sess), patch.object(
            gh_hn_fetcher, "fetch_public_article_text", side_effect=_fake_article
        ):
            data = gh_hn_fetcher.fetch_hn_top(
                window_hours=36,
                limit=2,
                seen_history=seen,
                now=fixed_now,
            )

        items = data["items"]
        # limit=2 + 1 seen overlap in top 2 -> expands to 3 items (101, 103, 104), excluding dup 102 and stale 105
        self.assertEqual([it["id"] for it in items], ["101", "103", "104"])

        # Story 101: Firebase primary + external article
        self.assertEqual(items[0]["badge"], "Best/Top")
        self.assertIsNone(items[0]["prev_date"])
        self.assertIn("db.example.com/pg19-io", items[0]["article_excerpt"])
        self.assertEqual(len(items[0]["top_comments"]), 2)
        self.assertTrue(items[0]["top_comments"][0].startswith("@alice (2 replies): "))
        self.assertTrue(items[0]["top_comments"][1].startswith("@bob (1 reply): "))

        # Story 103: prev_date tagged + Algolia flat comment fallback
        self.assertEqual(items[1]["prev_date"], "2026-12-20")
        self.assertTrue(any(c.startswith("@wal_expert (3 replies): ") for c in items[1]["top_comments"]))

        # Story 104: Ask HN self-post -> NO external article fetch; uses tree story_text + tree comment
        self.assertEqual(items[2]["url"], "https://news.ycombinator.com/item?id=104")
        self.assertNotIn("https://news.ycombinator.com/item?id=104", article_calls)
        self.assertIn("lightweight profiler", items[2]["article_excerpt"])
        self.assertTrue(items[2]["top_comments"][0].startswith("@cuda_dev (1 reply): "))

    def test_fetch_hn_top_firebase_fallback_when_algolia_fails_and_raises_on_total_outage(self) -> None:
        from builder_brief import gh_hn_fetcher

        fixed_now = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)
        now_ts = int(fixed_now.timestamp())

        def _algolia_down_get(url: str, **_kwargs):
            if "algolia.com" in url:
                raise RuntimeError("Algolia 503")
            resp = MagicMock()
            resp.status_code = 200
            resp.raise_for_status = MagicMock()
            if url.endswith("/topstories.json"):
                resp.json.return_value = [701]
            elif url.endswith("/beststories.json"):
                resp.json.return_value = [701]
            elif url.endswith("/item/701.json"):
                resp.json.return_value = {
                    "id": 701,
                    "type": "story",
                    "title": "Firebase Hydrated Story",
                    "url": "https://fb.example.com/story",
                    "score": 250,
                    "descendants": 60,
                    "by": "fbuser",
                    "time": now_ts - 1800,
                    "kids": [],
                }
            else:
                resp.status_code = 404
                resp.json.return_value = {}
            return resp

        sess = MagicMock()
        sess.get.side_effect = _algolia_down_get
        with patch.object(gh_hn_fetcher, "get_thread_session", return_value=sess), patch.object(
            gh_hn_fetcher, "fetch_public_article_text", return_value=""
        ):
            data = gh_hn_fetcher.fetch_hn_top(limit=5, now=fixed_now)

        self.assertEqual(len(data["items"]), 1)
        self.assertEqual(data["items"][0]["id"], "701")
        self.assertEqual(data["items"][0]["badge"], "Best/Top")
        self.assertEqual(data["items"][0]["title"], "Firebase Hydrated Story")

        # When ALL 4 HN API endpoints fail, fetch_hn_top raises RuntimeError for upstream isolation
        down_sess = MagicMock()
        down_sess.get.side_effect = RuntimeError("Network unreachable")
        with patch.object(gh_hn_fetcher, "get_thread_session", return_value=down_sess):
            with self.assertRaisesRegex(RuntimeError, "All Hacker News API requests failed"):
                gh_hn_fetcher.fetch_hn_top(limit=5, now=fixed_now)

    def test_poll_gh_hn_live_isolates_per_source_failures(self) -> None:
        from builder_brief import gh_hn_fetcher

        fixed_now = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
        sample_gh = {
            "since": "daily",
            "url": "https://github.com/trending?since=daily",
            "repos": [{"repo": "acme/demo", "url": "https://github.com/acme/demo", "prev_date": None}],
            "fresh_repos": [{"repo": "acme/demo", "url": "https://github.com/acme/demo", "prev_date": None}],
            "recurring_repos": [],
            "raw_count": 1,
        }
        sample_hn = {
            "items": [{"id": "99", "title": "Demo", "url": "https://demo.example", "hn_url": "https://news.ycombinator.com/item?id=99", "prev_date": None}],
            "raw_count": 1,
        }

        # 1) GitHub fails, HN still succeeds
        with patch.object(
            gh_hn_fetcher,
            "fetch_github_trending",
            side_effect=RuntimeError("GH failed with Bearer secret_tok_123456"),
        ), patch.object(gh_hn_fetcher, "fetch_hn_top", return_value=sample_hn):
            snap, stats = gh_hn_fetcher.poll_gh_hn_live(since="daily", now=fixed_now)

        self.assertEqual(snap["since"], "daily")
        self.assertEqual(snap["fetched_at"], fixed_now.isoformat())
        self.assertEqual(snap["github"]["repos"], [])
        self.assertEqual(len(snap["hacker_news"]["items"]), 1)
        self.assertIn("GH failed", stats["gh_error"])
        self.assertNotIn("secret_tok_123456", stats["gh_error"])
        self.assertEqual(stats["hn_error"], "")

        # 2) HN fails, GitHub still succeeds
        with patch.object(gh_hn_fetcher, "fetch_github_trending", return_value=sample_gh), patch.object(
            gh_hn_fetcher, "fetch_hn_top", side_effect=RuntimeError("HN outage")
        ):
            snap2, stats2 = gh_hn_fetcher.poll_gh_hn_live(since="daily", now=fixed_now)

        self.assertEqual(len(snap2["github"]["fresh_repos"]), 1)
        self.assertEqual(snap2["hacker_news"]["items"], [])
        self.assertEqual(stats2["gh_error"], "")
        self.assertIn("HN outage", stats2["hn_error"])

    def test_apply_seen_history_to_snapshot_deep_copies_and_resplits(self) -> None:
        from builder_brief.gh_hn_fetcher import apply_seen_history_to_snapshot

        central_snapshot = {
            "since": "daily",
            "fetched_at": "2026-12-24T00:00:00+00:00",
            "github": {
                "since": "daily",
                "url": "https://github.com/trending?since=daily",
                "repos": [
                    {"rank": 1, "repo": "acme/seen-repo", "url": "https://github.com/acme/seen-repo", "prev_date": None},
                    {"rank": 2, "repo": "acme/new-repo", "url": "https://github.com/acme/new-repo", "prev_date": None},
                ],
                "fresh_repos": [
                    {"rank": 1, "repo": "acme/seen-repo", "url": "https://github.com/acme/seen-repo", "prev_date": None},
                    {"rank": 2, "repo": "acme/new-repo", "url": "https://github.com/acme/new-repo", "prev_date": None},
                ],
                "recurring_repos": [],
                "raw_count": 2,
            },
            "hacker_news": {
                "items": [
                    {
                        "id": "501",
                        "title": "Old HN Story",
                        "url": "https://blog.example.com/post-1",
                        "hn_url": "https://news.ycombinator.com/item?id=501",
                        "prev_date": None,
                    },
                    {
                        "id": "502",
                        "title": "Fresh HN Story",
                        "url": "https://blog.example.com/post-2",
                        "hn_url": "https://news.ycombinator.com/item?id=502",
                        "prev_date": None,
                    },
                ],
                "raw_count": 2,
            },
        }

        user_seen = {
            "https://github.com/ACME/seen-repo/": "2026-12-19",
            "https://news.ycombinator.com/item?id=501": "2026-12-21",
        }
        updated = apply_seen_history_to_snapshot(central_snapshot, user_seen)

        # Original central snapshot must remain completely untouched
        self.assertIsNone(central_snapshot["github"]["fresh_repos"][0]["prev_date"])
        self.assertEqual(len(central_snapshot["github"]["fresh_repos"]), 2)
        self.assertIsNone(central_snapshot["hacker_news"]["items"][0]["prev_date"])

        # Re-split GitHub repos
        self.assertEqual([r["repo"] for r in updated["github"]["fresh_repos"]], ["acme/new-repo"])
        self.assertEqual(updated["github"]["fresh_repos"][0]["rank"], 1)
        self.assertEqual([r["repo"] for r in updated["github"]["recurring_repos"]], ["acme/seen-repo"])
        self.assertEqual(updated["github"]["recurring_repos"][0]["prev_date"], "2026-12-19")
        self.assertEqual(
            [r["repo"] for r in updated["github"]["repos"]],
            ["acme/new-repo", "acme/seen-repo"],
        )

        # Tagged HN items (matched via hn_url)
        self.assertEqual(updated["hacker_news"]["items"][0]["prev_date"], "2026-12-21")
        self.assertIsNone(updated["hacker_news"]["items"][1]["prev_date"])

        # Also verify matching HN via external story URL and preserving deep copy when seen_history is None
        updated_ext = apply_seen_history_to_snapshot(
            central_snapshot,
            {"https://blog.example.com/post-2": "2026-12-20"},
        )
        self.assertIsNone(updated_ext["hacker_news"]["items"][0]["prev_date"])
        self.assertEqual(updated_ext["hacker_news"]["items"][1]["prev_date"], "2026-12-20")

        unchanged_copy = apply_seen_history_to_snapshot(updated, None)
        self.assertEqual(unchanged_copy["github"]["recurring_repos"][0]["prev_date"], "2026-12-19")
        unchanged_copy["github"]["recurring_repos"][0]["prev_date"] = "mutated"
        self.assertEqual(updated["github"]["recurring_repos"][0]["prev_date"], "2026-12-19")

    def test_fetch_github_trending_include_backfill_builds_wide_central_pool(self) -> None:
        from builder_brief import gh_hn_fetcher

        main_html = "\n".join(
            _make_gh_row(f"/main/repo-{i}", desc=f"Main repo {i}", lang="Rust", stars="1,000", period="100 stars today")
            for i in range(1, 13)
        )
        py_html = "\n".join(
            [
                _make_gh_row("/main/repo-1", desc="Dup main 1", lang="Python", stars="1,000", period="100 stars today"),
                *[
                    _make_gh_row(f"/py/repo-{i}", desc=f"Python repo {i}", lang="Python", stars="500", period="80 stars today")
                    for i in range(1, 6)
                ],
            ]
        )
        ts_html = "\n".join(
            _make_gh_row(f"/ts/repo-{i}", desc=f"TS repo {i}", lang="TypeScript", stars="400", period="60 stars today")
            for i in range(1, 6)
        )

        def _fake_get(url: str, *, timeout: float = 25.0, retries: int = 2):
            if "/trending/python" in url:
                return MagicMock(status_code=200, text=py_html)
            if "/trending/typescript" in url:
                return MagicMock(status_code=200, text=ts_html)
            return MagicMock(status_code=200, text=main_html)

        with patch("builder_brief.gh_hn_fetcher._get_with_retry", side_effect=_fake_get), patch(
            "builder_brief.gh_hn_fetcher._fetch_repo_readme", side_effect=lambda repo: f"README for {repo}"
        ):
            data = gh_hn_fetcher.fetch_github_trending(
                since="daily",
                seen_history=None,
                max_fresh=20,
                include_backfill=True,
            )

        self.assertEqual(len(data["repos"]), 20)
        main_items = [r for r in data["repos"] if not r.get("source_tag")]
        py_items = [r for r in data["repos"] if r.get("source_tag") == "Python backfill"]
        ts_items = [r for r in data["repos"] if r.get("source_tag") == "TypeScript backfill"]
        self.assertEqual(len(main_items), 12)
        self.assertEqual(len(py_items), 5)
        self.assertEqual(len(ts_items), 3)
        self.assertTrue(all(r["readme_excerpt"] == f"README for {r['repo']}" for r in data["repos"]))

    def test_apply_seen_history_to_snapshot_caps_fresh_and_promotes_backfill(self) -> None:
        from builder_brief.gh_hn_fetcher import apply_seen_history_to_snapshot

        repos = [
            {"rank": i, "repo": f"main/repo-{i}", "url": f"https://github.com/main/repo-{i}", "source_tag": "", "prev_date": None}
            for i in range(1, 13)
        ] + [
            {"rank": 12 + i, "repo": f"py/repo-{i}", "url": f"https://github.com/py/repo-{i}", "source_tag": "Python backfill", "prev_date": None}
            for i in range(1, 6)
        ] + [
            {"rank": 17 + i, "repo": f"ts/repo-{i}", "url": f"https://github.com/ts/repo-{i}", "source_tag": "TypeScript backfill", "prev_date": None}
            for i in range(1, 4)
        ]
        wide_snapshot = {
            "since": "daily",
            "fetched_at": "2026-12-24T00:00:00+00:00",
            "github": {
                "since": "daily",
                "url": "https://github.com/trending?since=daily",
                "repos": repos,
                "fresh_repos": list(repos),
                "recurring_repos": [],
                "raw_count": 12,
            },
            "hacker_news": {"items": [], "raw_count": 0},
        }

        # Day-1 empty seen_history -> caps fresh_repos at 8 main repos (no backfill spam)
        day1 = apply_seen_history_to_snapshot(wide_snapshot, {})
        self.assertEqual(len(day1["github"]["fresh_repos"]), 8)
        self.assertEqual([r["repo"] for r in day1["github"]["fresh_repos"]], [f"main/repo-{i}" for i in range(1, 9)])
        self.assertEqual(day1["github"]["recurring_repos"], [])

        # Heavy 30d seen_history: 9 of 12 main seen + py/repo-1 seen -> 3 main fresh (<5) promotes 5 unseen backfill to reach 8
        heavy_seen = {f"https://github.com/main/repo-{i}": "2026-12-20" for i in range(1, 10)}
        heavy_seen["https://github.com/py/repo-1"] = "2026-12-21"
        day14 = apply_seen_history_to_snapshot(wide_snapshot, heavy_seen)
        self.assertEqual(
            [r["repo"] for r in day14["github"]["fresh_repos"]],
            [
                "main/repo-10",
                "main/repo-11",
                "main/repo-12",
                "py/repo-2",
                "py/repo-3",
                "py/repo-4",
                "py/repo-5",
                "ts/repo-1",
            ],
        )
        self.assertEqual([r["rank"] for r in day14["github"]["fresh_repos"]], list(range(1, 9)))
        # Recurring includes only seen main repos (never backfill)
        self.assertEqual(
            [r["repo"] for r in day14["github"]["recurring_repos"]],
            [f"main/repo-{i}" for i in range(1, 10)],
        )
        self.assertNotIn("py/repo-1", [r["repo"] for r in day14["github"]["recurring_repos"]])

    def test_state_readonly_same_day_idempotent_earliest_date_and_archive_prune(self) -> None:
        from builder_brief.gh_hn_fetcher import load_gh_hn_state, record_gh_hn_digest

        day0 = datetime(2026, 12, 24, 9, 0, tzinfo=timezone.utc)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_dir = root / "state"
            arch_dir = root / "digests" / "gh-hn"
            arch_dir.mkdir(parents=True)
            stale_archive = arch_dir / "2020-01-01.md"
            stale_archive.write_text("# stale\n", encoding="utf-8")

            # Strictly read-only load creates nothing
            initial = load_gh_hn_state(state_dir, tz_name="UTC", now=day0)
            self.assertEqual(initial, {})
            self.assertFalse(state_dir.exists())

            draft = (
                "# GitHub Trending & Hacker News · 2026-12-24 (Daily)\n\n"
                "## GitHub Trending Newcomers\n\n"
                "### 1. [acme/fast-llm](https://github.com/acme/fast-llm)\n\n"
                "Concrete mechanism details. Inline `[code-link](https://github.com/ignored/inline-code)` and ![img](https://img.example/x.png).\n\n"
                "```markdown\n"
                "[ignored-code-link](https://github.com/ignored/in-code-fence)\n"
                "```\n\n"
                "## Hacker News Top 8\n\n"
                "### 1. [Async IO Benchmarks](https://db.example.com/pg19?utm_source=hn)\n\n"
                "See [HN discussion](https://news.ycombinator.com/item?id=101).\n"
            )
            res0 = record_gh_hn_digest(
                draft,
                state_dir,
                tz_name="UTC",
                archive_dir=arch_dir,
                retention_days=7,
                now=day0,
            )
            self.assertEqual(res0["date"], "2026-12-24")
            self.assertEqual(res0["urls_recorded"], 3)
            self.assertTrue((arch_dir / "2026-12-24.md").is_file())
            self.assertFalse(stale_archive.exists())
            self.assertEqual(res0["archives_pruned"], 1)

            # Same-day reload excludes today's entries for idempotent reruns
            same_day = load_gh_hn_state(state_dir, tz_name="UTC", now=day0 + timedelta(hours=4))
            self.assertEqual(same_day, {})

            # Next-day reload sees all 3 canonical URLs (and NOT the fenced code URL)
            next_day = load_gh_hn_state(state_dir, tz_name="UTC", now=day0 + timedelta(days=1))
            self.assertEqual(next_day["https://github.com/acme/fast-llm"], "2026-12-24")
            self.assertEqual(next_day["https://db.example.com/pg19"], "2026-12-24")
            self.assertEqual(next_day["https://news.ycombinator.com/item?id=101"], "2026-12-24")
            self.assertNotIn("https://github.com/ignored/in-code-fence", next_day)
            self.assertNotIn("https://github.com/ignored/inline-code", next_day)
            self.assertNotIn("https://img.example/x.png", next_day)

            # Re-recording on day + 5 preserves earliest first_seen date
            day5 = day0 + timedelta(days=5)
            record_gh_hn_digest(draft, state_dir, tz_name="UTC", now=day5)
            stored = json.loads((state_dir / "gh_hn_seen_history.json").read_text(encoding="utf-8"))
            self.assertEqual(stored["https://github.com/acme/fast-llm"]["first_seen"], "2026-12-24")
            self.assertEqual(stored["https://github.com/acme/fast-llm"]["last_seen"], "2026-12-29")

            # After 31 days, expired entries are excluded on load and pruned on next record
            day31 = day0 + timedelta(days=31)
            expired_load = load_gh_hn_state(state_dir, tz_name="UTC", now=day31)
            self.assertEqual(expired_load, {})

            draft2 = "### 1. [new/repo](https://github.com/new/repo)\n"
            record_gh_hn_digest(draft2, state_dir, tz_name="UTC", now=day31)
            stored_after = json.loads((state_dir / "gh_hn_seen_history.json").read_text(encoding="utf-8"))
            self.assertNotIn("https://github.com/acme/fast-llm", stored_after)
            self.assertIn("https://github.com/new/repo", stored_after)

    def test_format_gh_hn_context_normal_and_degraded_modes(self) -> None:
        from builder_brief.gh_hn_fetcher import format_gh_hn_context

        snapshot = {
            "since": "weekly",
            "fetched_at": "2026-12-27T08:00:00+00:00",
            "github": {
                "since": "weekly",
                "url": "https://github.com/trending?since=weekly",
                "fresh_repos": [
                    {
                        "rank": 1,
                        "repo": "acme/fast-kernel",
                        "url": "https://github.com/acme/fast-kernel",
                        "description": "Fast FP8 attention kernels",
                        "language": "Python",
                        "total_stars": "3,400",
                        "forks": "180",
                        "period_stars": "1,500 stars this week",
                        "prev_date": None,
                        "source_tag": "Python backfill",
                        "readme_excerpt": "Benchmarks show 1.8x speedup on Hopper GPUs.",
                    }
                ],
                "recurring_repos": [
                    {
                        "rank": 2,
                        "repo": "acme/classic-agent",
                        "url": "https://github.com/acme/classic-agent",
                        "description": "Agent runner",
                        "language": "TypeScript",
                        "total_stars": "19,000",
                        "forks": "2,100",
                        "period_stars": "900 stars this week",
                        "prev_date": "2026-12-10",
                        "source_tag": "",
                        "readme_excerpt": "",
                    }
                ],
                "repos": [
                    {"repo": "acme/fast-kernel"},
                    {"repo": "acme/classic-agent"},
                ],
                "raw_count": 2,
            },
            "hacker_news": {
                "items": [
                    {
                        "id": "888",
                        "title": "Building a Lock-Free Queue in Zig",
                        "url": "https://zig.example.com/lockfree",
                        "hn_url": "https://news.ycombinator.com/item?id=888",
                        "badge": "Best/Top",
                        "points": 410,
                        "num_comments": 140,
                        "author": "zigdev",
                        "prev_date": "2026-12-22",
                        "article_excerpt": "Explains ABA hazard pointers and acquire/release fences.",
                        "top_comments": ["@memmodel (4 replies): Great comparison of hazard pointers vs epoch reclamation."],
                    }
                ],
                "raw_count": 1,
            },
        }
        ctx = format_gh_hn_context(snapshot, {"mode": "live", "gh_error": "", "hn_error": ""})
        self.assertIn("NEW REPOSITORIES", ctx)
        self.assertIn("STILL TRENDING", ctx)
        self.assertIn("HACKER NEWS TOP", ctx)
        self.assertIn("Python backfill", ctx)
        self.assertIn("[Story URL] https://zig.example.com/lockfree", ctx)
        self.assertIn("[HN Discussion URL] https://news.ycombinator.com/item?id=888", ctx)
        self.assertIn("[Article Excerpt] Explains ABA hazard pointers", ctx)
        self.assertIn("[Top HN Comments]", ctx)
        self.assertIn("[Previously Featured: 2026-12-22]", ctx)
        self.assertIn("[Previously Featured: 2026-12-10]", ctx)

        # Single-source degradation warnings
        degraded_gh = {
            "since": "daily",
            "fetched_at": "2026-12-24T08:00:00+00:00",
            "github": {"since": "daily", "url": "https://github.com/trending?since=daily", "repos": [], "fresh_repos": [], "recurring_repos": []},
            "hacker_news": snapshot["hacker_news"],
        }
        ctx_no_gh = format_gh_hn_context(degraded_gh, {"gh_error": "HTTP 503", "hn_error": ""})
        self.assertIn("SINGLE-SOURCE DEGRADATION", ctx_no_gh)
        self.assertIn("GitHub Trending", ctx_no_gh)

        degraded_hn = {
            "since": "daily",
            "fetched_at": "2026-12-24T08:00:00+00:00",
            "github": snapshot["github"],
            "hacker_news": {"items": [], "raw_count": 0},
        }
        ctx_no_hn = format_gh_hn_context(degraded_hn, {"gh_error": "", "hn_error": "API timeout"})
        self.assertIn("SINGLE-SOURCE DEGRADATION", ctx_no_hn)
        self.assertIn("Hacker News", ctx_no_hn)

    def test_gh_hn_prompt_pure_markdown_and_contract_sections(self) -> None:
        prompt_path = REPO_ROOT / "prompts" / "gh-hn.md"
        self.assertTrue(prompt_path.is_file(), "prompts/gh-hn.md must exist")
        content = prompt_path.read_text(encoding="utf-8")
        self.assertTrue(content.strip())

        lowered = content.lower()
        for tag in _FORBIDDEN_HTML_TAGS:
            self.assertNotIn(tag, lowered, f"prompts/gh-hn.md must not contain raw HTML tag {tag!r}")

        for required in (
            "translate.md",
            "## 30-Second Scan",
            "## GitHub Trending Newcomers",
            "## Still Trending",
            "## Hacker News Top 8",
            "## Sources",
            "Daily",
            "Weekly",
            "[Top HN Comments]",
            "first featured",
        ):
            self.assertIn(required, content)

        self.assertIn("blank line", lowered)
        self.assertIn("comment count", lowered)
        self.assertNotIn("Reply with any number", content)


if __name__ == "__main__":
    unittest.main()
