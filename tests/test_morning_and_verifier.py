from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


def _seed_prompts(user_dir: Path) -> None:
    p_dir = user_dir / "prompts"
    p_dir.mkdir(parents=True, exist_ok=True)
    for name in ("x-digest", "gh-hn", "podcast-weekly", "blog-weekly", "morning-brief", "translate"):
        (p_dir / f"{name}.md").write_text(f"# {name}\n", encoding="utf-8")


def _fake_central_get(url: str, *, allow_404: bool = False, timeout: float = 25.0) -> dict:
    if url.endswith("/feed-x.json"):
        return {
            "generated_at": "2026-12-26T08:00:00+00:00",
            "items": [
                {
                    "id": "2001",
                    "url": "https://x.com/builder1/status/2001",
                    "author_handle": "builder1",
                    "author_name": "Builder One",
                    "created_at": "2026-12-26T07:00:00+00:00",
                    "text": "Benchmarking FP8 KV cache in production.",
                    "likes": 150,
                    "replies": 20,
                    "retweets": 12,
                    "quotes": 4,
                    "heat_score": 458,
                }
            ],
            "stats": {"builders": 1, "scanned": 1},
        }
    if url.endswith("/feed-gh-hn.json"):
        return {
            "generated_at": "2026-12-26T08:00:00+00:00",
            "daily": {
                "since": "daily",
                "fetched_at": "2026-12-26T08:00:00+00:00",
                "github": {
                    "url": "https://github.com/trending?since=daily",
                    "repos": [
                        {
                            "rank": 1,
                            "repo": "vllm-project/vllm",
                            "url": "https://github.com/vllm-project/vllm",
                            "language": "Python",
                            "total_stars": "99,416",
                            "forks": "12,000",
                            "period_stars": "+55 today",
                            "description": "High-throughput LLM serving engine.",
                            "readme_excerpt": "PagedAttention and FP8 serving.",
                        }
                    ],
                },
                "hacker_news": {
                    "items": [
                        {
                            "id": "51025885",
                            "title": "Shellvetica: Running a Shell in a Font",
                            "url": "https://eieio.games/shellvetica/",
                            "hn_url": "https://news.ycombinator.com/item?id=51025885",
                            "points": 412,
                            "num_comments": 88,
                            "badge": "Top",
                            "author": "nolen",
                            "article_excerpt": "Interactive shell in TrueType.",
                            "top_comments": ["@datagreed: Impressive font shaping trick."],
                        }
                    ]
                },
            },
            "stats": {},
        }
    if url.endswith("/feed-podcasts-pool.json"):
        return {
            "generated_at": "2026-12-26T08:00:00+00:00",
            "channels": [
                {
                    "handle": "@dwarkeshpatel",
                    "channel_id": "UC_dwarkesh_test",
                    "name": "Dwarkesh Patel",
                    "category": "podcast",
                    "weight": 1.0,
                }
            ],
            "videos": [
                {
                    "video_id": "ZEheHVY89Iw",
                    "title": "Are the big labs about to eat robotics?",
                    "channel_handle": "@dwarkeshpatel",
                    "channel_id": "UC_dwarkesh_test",
                    "channel_name": "Dwarkesh Patel",
                    "url": "https://youtu.be/ZEheHVY89Iw",
                    "published_at": "2026-12-22T15:00:00+00:00",
                    "duration_seconds": 4246,
                    "views": 185000,
                    "likes": 7200,
                    "comments": 540,
                    "description": "Sergey Levine on robotics data flywheels.",
                    "chapters": [{"timestamp": "00:00", "title": "Intro", "start_seconds": 0}],
                    "channel_baseline": 50000.0,
                }
            ],
        }
    if url.endswith("/feed-blogs.json"):
        return {
            "generated_at": "2026-12-26T08:00:00+00:00",
            "items": [
                {
                    "blog_id": "simonwillison",
                    "blog_name": "Simon Willison",
                    "category": "builder",
                    "title": "Claude 5.6 Sonnet and Opus",
                    "url": "https://simonwillison.net/2026/Dec/21/claude-5-6/",
                    "published_at": "2026-12-21T12:00:00+00:00",
                    "content": "Detailed testing of Claude 5.6 Sonnet and Opus across code generation tasks. " * 25,
                    "excerpt_only": False,
                },
                {
                    "blog_id": "borischerny",
                    "blog_name": "Boris Cherny",
                    "category": "builder",
                    "title": "We are entering the software singularity",
                    "url": "https://borischerny.com/ai/2026/12/21/software-singularity.html",
                    "published_at": "2026-12-21T10:00:00+00:00",
                    "content": "Autonomous task lengths expanded from 50 minutes to 30-40 hours. " * 25,
                    "excerpt_only": False,
                },
            ],
            "stats": {},
        }
    raise AssertionError(f"Unexpected feed URL: {url}")


class MorningAndVerifierTests(unittest.TestCase):
    def test_prepare_morning_weekday_vs_weekend_iso_week_dedup_and_force_flag(self) -> None:
        from builder_brief import config, feed_client

        with tempfile.TemporaryDirectory() as tmp:
            u_dir = Path(tmp) / "user"
            _seed_prompts(u_dir)
            cfg = config.default_config()
            cfg["delivery"]["local_dir"] = str(Path(tmp) / "digests")
            config.save_config(cfg, u_dir)

            wed_dt = datetime(2026, 12, 23, 9, 0, tzinfo=timezone.utc)  # Wednesday 2026-W52
            sat_dt = datetime(2026, 12, 26, 9, 0, tzinfo=timezone.utc)  # Saturday 2026-W52
            sun_dt = datetime(2026, 12, 27, 9, 0, tzinfo=timezone.utc)  # Sunday 2026-W52

            with patch("builder_brief.feed_client._http_get_json", side_effect=_fake_central_get), patch(
                "builder_brief.feed_client.attach_step1_transcripts",
                side_effect=AssertionError("morning mode must NOT call attach_step1_transcripts"),
            ):
                # 1. Weekday (Mon-Fri): only x + gh_hn
                wed_payload = feed_client.prepare_morning_payload(
                    cfg=cfg,
                    user_dir=u_dir,
                    repo_root=REPO_ROOT,
                    now=wed_dt,
                )
                self.assertEqual(wed_payload["kind"], "morning")
                self.assertFalse(wed_payload["included_weekly"])
                self.assertIsNotNone(wed_payload["x"])
                self.assertIsNotNone(wed_payload["gh_hn"])
                self.assertIsNone(wed_payload["podcast"])
                self.assertIsNone(wed_payload["blog"])
                self.assertEqual(wed_payload["deep_dive_index"], [])
                self.assertFalse((u_dir / "state" / "morning_state.json").exists())

                # 2. Saturday: includes all 4 + metadata-only podcast (0 creator analytics) + sequential deep_dive_index
                sat_payload = feed_client.prepare_morning_payload(
                    cfg=cfg,
                    user_dir=u_dir,
                    repo_root=REPO_ROOT,
                    now=sat_dt,
                )
                self.assertTrue(sat_payload["included_weekly"])
                self.assertIsNotNone(sat_payload["podcast"])
                self.assertIsNotNone(sat_payload["blog"])
                episodes = sat_payload["podcast"]["episodes"]
                self.assertEqual(len(episodes), 1)
                ep = episodes[0]
                for banned_key in (
                    "views",
                    "likes",
                    "comments",
                    "score",
                    "rel_adj",
                    "eng_bonus",
                    "channel_weight",
                    "guest_mult",
                    "channel_baseline",
                    "mature_count",
                    "true_velocity",
                    "samples",
                ):
                    self.assertNotIn(banned_key, ep, f"Creator analytics key {banned_key!r} leaked!")
                self.assertEqual(ep.get("transcript_for_step1"), "")

                idx_list = sat_payload["deep_dive_index"]
                self.assertEqual([item["index"] for item in idx_list], list(range(1, len(idx_list) + 1)))
                self.assertEqual(len(idx_list), 3)  # 1 podcast + 2 blogs
                self.assertEqual(idx_list[0]["kind"], "podcast")
                self.assertEqual(idx_list[1]["kind"], "blog")
                self.assertFalse((u_dir / "state" / "morning_state.json").exists())

                # 3. Record Saturday morning digest -> sets last_weekly_iso_week & records only drafted blog URLs
                stale_archive = Path(tmp) / "digests" / "morning" / "2026-12-01.md"
                stale_archive.parent.mkdir(parents=True, exist_ok=True)
                stale_archive.write_text("# Old\n", encoding="utf-8")

                sat_draft = (
                    "# Morning Brief · 2026-12-26\n\n"
                    "## X Deep Debates\n\n"
                    "### 1. [FP8 KV Cache](https://x.com/builder1/status/2001)\n\nNotes.\n\n"
                    "## GitHub Trending & Hacker News\n\n"
                    "### 1. [vllm-project/vllm](https://github.com/vllm-project/vllm) (Serving · Python · ★ 99,416 · +55 today)\n\nNotes.\n\n"
                    "### 1. [Shellvetica](https://eieio.games/shellvetica/)\n\nSee [HN discussion](https://news.ycombinator.com/item?id=51025885).\n\n"
                    "## Weekly Radar\n\n"
                    "| # | Source | Title | Format / Meta |\n"
                    "| :--- | :--- | :--- | ---: |\n"
                    "| 1 | Dwarkesh\u00a0Patel | [Are the big labs about to eat robotics?](https://youtu.be/ZEheHVY89Iw) | Podcast\u00a0·\u00a01h\u00a010m |\n"
                    "| 2 | Simon\u00a0Willison | [Claude 5.6 Sonnet and Opus](https://simonwillison.net/2026/Dec/21/claude-5-6/) | Blog\u00a0·\u00a02026\u201112\u201121 |\n\n"
                    "## Weekly Engineering Blogs\n\n"
                    "### 1. [Simon Willison: Claude 5.6 Sonnet and Opus](https://simonwillison.net/2026/Dec/21/claude-5-6/)\n\nNotes.\n"
                )
                rec = feed_client.record_morning_digest(
                    sat_draft,
                    u_dir / "state",
                    tz_name="UTC",
                    now=sat_dt,
                    archive_dir=Path(tmp) / "digests",
                    retention_days=7,
                    included_weekly=True,
                )
                self.assertEqual(rec["last_weekly_iso_week"], "2026-W52")
                self.assertTrue((Path(tmp) / "digests" / "morning" / "2026-12-26.md").is_file())
                self.assertFalse(stale_archive.exists())

                morning_state = json.loads((u_dir / "state" / "morning_state.json").read_text(encoding="utf-8"))
                self.assertEqual(morning_state["last_weekly_iso_week"], "2026-W52")

                # Only drafted blog URL was recorded, NOT undrafted borischerny URL
                blog_sent = json.dumps(
                    json.loads((u_dir / "state" / "blog_sent_urls.json").read_text(encoding="utf-8"))
                )
                self.assertIn("simonwillison.net/2026/dec/21/claude-5-6", blog_sent.lower())
                self.assertNotIn("borischerny.com", blog_sent.lower())

                # Drafted podcast video_id was recorded into podcast_sent_ids.json
                pod_sent = json.loads((u_dir / "state" / "podcast_sent_ids.json").read_text(encoding="utf-8"))
                self.assertIn("ZEheHVY89Iw", pod_sent.get("2026-12-26", []))

                # 4. Sunday after Saturday ran in same ISO week -> enters incremental weekly mode:
                # Saturday's podcast ZEheHVY89Iw is deduped out (0 remaining -> podcast=None),
                # while undrafted blog borischerny still surfaces as #1
                sun_after_sat = feed_client.prepare_morning_payload(
                    cfg=cfg,
                    user_dir=u_dir,
                    repo_root=REPO_ROOT,
                    now=sun_dt,
                )
                self.assertTrue(sun_after_sat["included_weekly"])
                self.assertIsNone(sun_after_sat["podcast"])
                self.assertIsNotNone(sun_after_sat["blog"])
                self.assertEqual([it["blog_id"] for it in sun_after_sat["blog"]["items"]], ["borischerny"])
                self.assertEqual([e["index"] for e in sun_after_sat["deep_dive_index"]], [1])
                self.assertEqual(sun_after_sat["deep_dive_index"][0]["kind"], "blog")
                self.assertNotIn("=== SECTION: WEEKLY PODCAST HIGHLIGHTS (METADATA-ONLY) ===", sun_after_sat["context_text"])
                self.assertIn("=== SECTION: WEEKLY ENGINEERING BLOGS ===", sun_after_sat["context_text"])

                # 5. Force flag include_weekly=True uses the same uniform incremental dedup on any day
                wed_forced = feed_client.prepare_morning_payload(
                    cfg=cfg,
                    include_weekly=True,
                    user_dir=u_dir,
                    repo_root=REPO_ROOT,
                    now=wed_dt,
                )
                self.assertTrue(wed_forced["included_weekly"])
                self.assertIsNone(wed_forced["podcast"])
                self.assertIsNotNone(wed_forced["blog"])
                self.assertEqual([it["blog_id"] for it in wed_forced["blog"]["items"]], ["borischerny"])

                # Record the remaining borischerny blog -> now BOTH podcasts and blogs have 0 unsent items
                sun_draft = (
                    "# Morning Brief · 2026-12-27\n\n"
                    "## Weekly Blog Shortlist\n\n"
                    "| # | Blog | Title | Published |\n"
                    "| :--- | :--- | :--- | ---: |\n"
                    "| 1 | Boris\u00a0Cherny | [We are entering the software singularity](https://borischerny.com/ai/2026/12/21/software-singularity.html) | 2026\u201112\u201121 |\n"
                )
                feed_client.record_morning_digest(
                    sun_draft,
                    u_dir / "state",
                    tz_name="UTC",
                    now=sun_dt,
                    included_weekly=True,
                )

                # With zero unsent podcasts AND zero unsent blogs, Sunday and --include-weekly collapse to included_weekly=False
                sun_all_sent = feed_client.prepare_morning_payload(
                    cfg=cfg,
                    user_dir=u_dir,
                    repo_root=REPO_ROOT,
                    now=sun_dt,
                )
                self.assertFalse(sun_all_sent["included_weekly"])
                self.assertIsNone(sun_all_sent["podcast"])
                self.assertIsNone(sun_all_sent["blog"])
                self.assertEqual(sun_all_sent["deep_dive_index"], [])
                self.assertNotIn("=== SECTION: WEEKLY PODCAST HIGHLIGHTS (METADATA-ONLY) ===", sun_all_sent["context_text"])
                self.assertNotIn("=== SECTION: WEEKLY ENGINEERING BLOGS ===", sun_all_sent["context_text"])

                sun_forced_all_sent = feed_client.prepare_morning_payload(
                    cfg=cfg,
                    include_weekly=True,
                    user_dir=u_dir,
                    repo_root=REPO_ROOT,
                    now=sun_dt,
                )
                self.assertFalse(sun_forced_all_sent["included_weekly"])
                self.assertIsNone(sun_forced_all_sent["podcast"])
                self.assertIsNone(sun_forced_all_sent["blog"])

                # Standalone `brief morning podcast` stays stateless and still returns ZEheHVY89Iw
                standalone_pod = feed_client.prepare_podcast_week_payload(
                    cfg=cfg,
                    user_dir=u_dir,
                    repo_root=REPO_ROOT,
                    now=sun_dt,
                )
                self.assertEqual([e["video_id"] for e in standalone_pod["episodes"]], ["ZEheHVY89Iw"])

            # 6. Fresh user_dir where Saturday was skipped -> Sunday automatically includes all 4
            u_dir_skip = Path(tmp) / "user_skip"
            _seed_prompts(u_dir_skip)
            config.save_config(cfg, u_dir_skip)
            with patch("builder_brief.feed_client._http_get_json", side_effect=_fake_central_get), patch(
                "builder_brief.feed_client.attach_step1_transcripts",
                side_effect=AssertionError("morning mode must NOT call attach_step1_transcripts"),
            ):
                sun_skipped_sat = feed_client.prepare_morning_payload(
                    cfg=cfg,
                    user_dir=u_dir_skip,
                    repo_root=REPO_ROOT,
                    now=sun_dt,
                )
            self.assertTrue(sun_skipped_sat["included_weekly"])
            self.assertIsNotNone(sun_skipped_sat["podcast"])
            self.assertIsNotNone(sun_skipped_sat["blog"])

    def test_prepare_morning_isolates_single_source_failure_and_aborts_if_all_fail(self) -> None:
        from builder_brief import config, feed_client

        with tempfile.TemporaryDirectory() as tmp:
            u_dir = Path(tmp) / "user"
            _seed_prompts(u_dir)
            cfg = config.default_config()
            wed_dt = datetime(2026, 12, 23, 9, 0, tzinfo=timezone.utc)

            secret_tok = "sk-" + "secret_leak_test_123456"

            def _x_fail_central(url: str, **kwargs):
                if url.endswith("/feed-x.json"):
                    raise RuntimeError(f"X upstream HTTP 503 Bearer {secret_tok}")
                return _fake_central_get(url, **kwargs)

            with patch("builder_brief.feed_client._http_get_json", side_effect=_x_fail_central):
                partial = feed_client.prepare_morning_payload(
                    cfg=cfg,
                    user_dir=u_dir,
                    repo_root=REPO_ROOT,
                    now=wed_dt,
                )
            self.assertIsNone(partial["x"])
            self.assertIsNotNone(partial["gh_hn"])
            self.assertIn("x", partial["source_errors"])
            self.assertNotIn(secret_tok, partial["source_errors"]["x"])
            self.assertIn("[WARNING — PARTIAL SOURCE DEGRADATION]", partial["context_text"])

            def _all_fail(url: str, **kwargs):
                raise RuntimeError("All feeds unreachable")

            with patch("builder_brief.feed_client._http_get_json", side_effect=_all_fail):
                with self.assertRaises(RuntimeError):
                    feed_client.prepare_morning_payload(
                        cfg=cfg,
                        user_dir=u_dir,
                        repo_root=REPO_ROOT,
                        now=wed_dt,
                    )

    def test_saturday_dual_weekly_outage_allows_sunday_automatic_weekly_retry(self) -> None:
        from builder_brief import config, drafter, feed_client

        with tempfile.TemporaryDirectory() as tmp:
            u_dir = Path(tmp) / "user"
            _seed_prompts(u_dir)
            cfg = config.default_config()
            config.save_config(cfg, u_dir)

            sat_dt = datetime(2026, 12, 26, 9, 0, tzinfo=timezone.utc)  # Saturday 2026-W52
            sun_dt = datetime(2026, 12, 27, 9, 0, tzinfo=timezone.utc)  # Sunday 2026-W52

            def _sat_weekly_fail(url: str, **kwargs):
                if url.endswith("/feed-podcasts-pool.json") or url.endswith("/feed-blogs.json"):
                    raise RuntimeError("Weekly upstream 503")
                return _fake_central_get(url, **kwargs)

            sat_daily_only_md = (
                "# Morning Brief · 2026-12-26\n\n"
                "## X Deep Debates\n\n"
                "### 1. [FP8 KV Cache](https://x.com/builder1/status/2001)\n\n"
                "Weekly podcast and blog sources were temporarily unavailable today.\n\n"
                "## GitHub Trending & Hacker News\n\n"
                "### 1. [vllm-project/vllm](https://github.com/vllm-project/vllm) (Serving · Python · ★ 99,416 · +55 today)\n\n"
                "PagedAttention engine.\n"
            )

            with patch("builder_brief.feed_client._http_get_json", side_effect=_sat_weekly_fail):
                sat_payload = feed_client.prepare_morning_payload(
                    cfg=cfg,
                    user_dir=u_dir,
                    repo_root=REPO_ROOT,
                    now=sat_dt,
                )
            self.assertFalse(sat_payload["included_weekly"])
            self.assertIsNone(sat_payload["podcast"])
            self.assertIsNone(sat_payload["blog"])
            self.assertIn("podcast", sat_payload["source_errors"])
            self.assertIn("blog", sat_payload["source_errors"])

            # End-to-end drafter.run_auto on Saturday must NOT record last_weekly_iso_week
            with patch("builder_brief.drafter.prepare_morning_payload", return_value=sat_payload), patch(
                "builder_brief.drafter.draft_from_payload", return_value=sat_daily_only_md
            ):
                with contextlib.redirect_stdout(io.StringIO()):
                    rc = drafter.run_auto("morning", user_dir=u_dir, repo_root=REPO_ROOT)
            self.assertEqual(rc, 0)
            self.assertFalse((u_dir / "state" / "morning_state.json").exists())

            # Sunday automatically retries weekly sources since Saturday delivered zero weekly content
            with patch("builder_brief.feed_client._http_get_json", side_effect=_fake_central_get), patch(
                "builder_brief.feed_client.attach_step1_transcripts",
                side_effect=AssertionError("morning mode must NOT call attach_step1_transcripts"),
            ):
                sun_payload = feed_client.prepare_morning_payload(
                    cfg=cfg,
                    user_dir=u_dir,
                    repo_root=REPO_ROOT,
                    now=sun_dt,
                )
            self.assertTrue(sun_payload["included_weekly"])
            self.assertIsNotNone(sun_payload["podcast"])
            self.assertIsNotNone(sun_payload["blog"])

    def test_verify_digest_markdown_enforces_url_whitelist_ir_leaks_and_table_sanitization(self) -> None:
        from builder_brief.verify_digest import sanitize_draft_markdown, verify_digest_markdown

        raw_wrapped = (
            "Here is the draft you requested:\n\n"
            "```markdown\n"
            "# Builder Blog Shortlist · 2026-12-24 (7d)\n\n"
            "## Weekly Overview\n\n"
            "| # | Blog | Title | Published |\n"
            "| :--- | :--- | :--- | ---: |\n"
            "| 1 | Simon Willison | [Claude 5.6 Sonnet](https://simonwillison.net/2026/Dec/21/claude-5-6/) | 2026-12-21 |\n"
            "| 2 | Hugging Face Blog | [Qwen4 Adapters](https://huggingface.co/blog/qwen4-harness-adapters) | 2026-12-18 |\n"
            "```\n"
        )
        sanitized = sanitize_draft_markdown("blog", raw_wrapped)
        self.assertTrue(sanitized.startswith("# Builder Blog Shortlist"))
        self.assertNotIn("```", sanitized)
        self.assertNotIn("Here is the draft", sanitized)
        self.assertIn("| 1 | Simon\u00a0Willison | [Claude 5.6 Sonnet](https://simonwillison.net/2026/Dec/21/claude-5-6/) | 2026\u201112\u201121 |", sanitized)
        self.assertIn("| 2 | Hugging\u00a0Face\u00a0Blog | [Qwen4 Adapters](https://huggingface.co/blog/qwen4-harness-adapters) | 2026\u201112\u201118 |", sanitized)

        pod_raw = (
            "```markdown\n"
            "# Builder Podcast Shortlist\n\n"
            "| # | Channel | Title | Duration |\n"
            "| :--- | :--- | :--- | ---: |\n"
            "| 1 | Dwarkesh Patel | [Robotics](https://youtu.be/ZEheHVY89Iw) | 1h 10m |\n"
            "```"
        )
        pod_san = sanitize_draft_markdown("podcast-week", pod_raw)
        self.assertIn("| 1 | Dwarkesh\u00a0Patel | [Robotics](https://youtu.be/ZEheHVY89Iw) | 1h\u00a010m |", pod_san)

        morning_raw = (
            "Preamble\n# Morning Brief\n\n"
            "| # | Source | Title | Meta |\n"
            "| :--- | :--- | :--- | ---: |\n"
            "| 1 | Dwarkesh Patel | [Robotics](https://youtu.be/ZEheHVY89Iw) | Podcast · 1h 10m |\n"
            "| 2 | Simon Willison | [Claude 5.6](https://simonwillison.net/2026/Dec/21/claude-5-6/) | Blog · 2026-12-21 |\n"
        )
        morning_san = sanitize_draft_markdown("morning", morning_raw)
        self.assertIn("| 1 | Dwarkesh\u00a0Patel | [Robotics](https://youtu.be/ZEheHVY89Iw) | Podcast\u00a0·\u00a01h\u00a010m |", morning_san)
        self.assertIn("| 2 | Simon\u00a0Willison | [Claude 5.6](https://simonwillison.net/2026/Dec/21/claude-5-6/) | Blog\u00a0·\u00a02026\u201112\u201121 |", morning_san)

        base_payload = {
            "kind": "morning",
            "items": [{"url": "https://x.com/builder1/status/2001"}],
            "episodes": [{"url": "https://youtu.be/ZEheHVY89Iw"}],
            "github": {"repos": [{"url": "https://github.com/vllm-project/vllm"}]},
            "hacker_news": {
                "items": [
                    {
                        "url": "https://eieio.games/shellvetica/",
                        "hn_url": "https://news.ycombinator.com/item?id=51025885",
                    }
                ]
            },
            "deep_dive_index": [
                {"index": 1, "kind": "podcast", "url": "https://youtu.be/ZEheHVY89Iw"},
                {"index": 2, "kind": "blog", "url": "https://simonwillison.net/2026/Dec/21/claude-5-6/"},
            ],
        }

        valid_morning = (
            "# Morning Brief · 2026-12-26\n\n"
            "## X Deep Debates\n\n"
            "### 1. [FP8 KV Cache](https://x.com/builder1/status/2001)\n\n"
            "Concrete production measurements.\n\n"
            "## GitHub Trending & Hacker News\n\n"
            "### 1. [vllm-project/vllm](https://github.com/vllm-project/vllm) (Serving · Python · ★ 99,416 · +55 today)\n\n"
            "PagedAttention engine.\n\n"
            "### 1. [Shellvetica](https://eieio.games/shellvetica/)\n\n"
            "See [HN discussion](https://news.ycombinator.com/item?id=51025885).\n"
        )
        ok, errs = verify_digest_markdown("morning", valid_morning, base_payload)
        self.assertTrue(ok, errs)

        # Partial degradation morning brief passes
        degraded_payload = {
            **base_payload,
            "x": None,
            "source_errors": {"x": "HTTP 503"},
        }
        degraded_md = (
            "# Morning Brief · 2026-12-26\n\n"
            "X Deep Debates was temporarily unavailable today due to an upstream outage.\n\n"
            "## GitHub Trending & Hacker News\n\n"
            "### 1. [vllm-project/vllm](https://github.com/vllm-project/vllm) (Serving · Python · ★ 99,416 · +55 today)\n\n"
            "PagedAttention engine.\n"
        )
        ok_deg, errs_deg = verify_digest_markdown("morning", degraded_md, degraded_payload)
        self.assertTrue(ok_deg, errs_deg)

        # Rejections
        rejection_cases = [
            ("invented_url", valid_morning + "\nSee [fake](https://invented.example.com/nope).\n"),
            ("mutated_url", valid_morning.replace("status/2001", "status/9999")),
            ("raw_html_tag", valid_morning + "\n<b>Bold HTML</b>\n"),
            ("raw_html_entity", valid_morning + "\nText&nbsp;here\n"),
            ("hn_points", valid_morning + "\nScored 412 points on HN.\n"),
            ("hn_zh_comments", valid_morning + "\n讨论区已有 88 条评论。\n"),
            ("podcast_views", valid_morning + "\nEpisode reached 120K views.\n"),
            ("ai_cliche_zh", valid_morning + "\n值得注意的是，这是一个重要进展。\n"),
            ("ai_cliche_en", valid_morning + "\nThis represents a paradigm shift in tooling.\n"),
            ("chat_cta", valid_morning + "\n回复任意编号获取深度拆解。\n"),
            (
                "standalone_gh_hn_meta",
                valid_morning.replace(
                    "### 1. [vllm-project/vllm](https://github.com/vllm-project/vllm) (Serving · Python · ★ 99,416 · +55 today)",
                    "### 1. [vllm-project/vllm](https://github.com/vllm-project/vllm)\n\n(Serving · Python · ★ 99,416 · +55 today)",
                ),
            ),
        ]
        for label, bad_md in rejection_cases:
            with self.subTest(label=label):
                ok_bad, errs_bad = verify_digest_markdown("morning", bad_md, base_payload)
                self.assertFalse(ok_bad, f"Expected {label} to fail verification")
                self.assertGreater(len(errs_bad), 0)

        # Existing bilingual samples must pass when backed by their own URLs
        for sample_name in (
            "sample-x-digest.md",
            "sample-x-digest.zh-CN.md",
            "sample-gh-hn.md",
            "sample-gh-hn.zh-CN.md",
            "sample-podcast-weekly.md",
            "sample-podcast-weekly.zh-CN.md",
            "sample-blog-weekly.md",
            "sample-blog-weekly.zh-CN.md",
            "sample-morning-brief.md",
            "sample-morning-brief.zh-CN.md",
        ):
            sample_text = (REPO_ROOT / "samples" / sample_name).read_text(encoding="utf-8")
            kind = (
                "x"
                if "x-digest" in sample_name
                else "gh-hn"
                if "gh-hn" in sample_name
                else "podcast-week"
                if "podcast-weekly" in sample_name
                else "morning"
                if "morning-brief" in sample_name
                else "blog"
            )
            ok_s, errs_s = verify_digest_markdown(kind, sample_text, {"context_text": sample_text})
            self.assertTrue(ok_s, f"Valid sample {sample_name} failed: {errs_s}")

    def test_rest_drafter_sets_low_temp_omits_for_reasoning_models_and_fail_closes_on_verify_error(self) -> None:
        from builder_brief import config, drafter

        payload = {
            "kind": "x",
            "date": "2026-12-26",
            "language": "en",
            "items": [{"url": "https://x.com/builder1/status/2001"}],
            "context_text": "https://x.com/builder1/status/2001",
            "prompts": {"x-digest": "# X", "translate": "# T"},
            "config": {"language": "en", "timezone": "UTC"},
        }

        captured_bodies: list[dict] = []

        def _fake_post(url: str, *, headers=None, json=None, timeout=None, **kwargs):
            captured_bodies.append(dict(json or {}))
            resp = MagicMock(status_code=200)
            if ":generateContent" in url:
                resp.json.return_value = {"candidates": [{"content": {"parts": [{"text": "# Ok"}]}}]}
            else:
                resp.json.return_value = {"choices": [{"message": {"content": "# Ok"}}]}
            return resp

        fake_oai_key = "sk-" + "test_1234567890"
        fake_gem_key = "AIza" + "DummyTestKey12345678901234567890"

        with patch("requests.Session.post", side_effect=_fake_post):
            # Standard OpenAI, DeepSeek-chat, and Gemini include temperature=0.2
            drafter.draft_from_payload(
                "x",
                payload,
                env={"LLM_PROVIDER": "openai", "LLM_API_KEY": fake_oai_key, "LLM_MODEL": "gpt-4o-mini"},
            )
            drafter.draft_from_payload(
                "x",
                payload,
                env={
                    "LLM_PROVIDER": "openai",
                    "LLM_API_KEY": fake_oai_key,
                    "LLM_MODEL": "deepseek-chat",
                    "LLM_BASE_URL": "https://api.deepseek.com/v1",
                },
            )
            drafter.draft_from_payload(
                "x",
                payload,
                env={"LLM_PROVIDER": "gemini", "LLM_API_KEY": fake_gem_key, "LLM_MODEL": "gemini-2.5-flash"},
            )
            # Reasoning models omit temperature
            drafter.draft_from_payload(
                "x",
                payload,
                env={
                    "LLM_PROVIDER": "openai",
                    "LLM_API_KEY": fake_oai_key,
                    "LLM_MODEL": "deepseek-reasoner",
                    "LLM_BASE_URL": "https://api.deepseek.com/v1",
                },
            )
            drafter.draft_from_payload(
                "x",
                payload,
                env={"LLM_PROVIDER": "openai", "LLM_API_KEY": fake_oai_key, "LLM_MODEL": "o3-mini"},
            )

        self.assertEqual(captured_bodies[0].get("temperature"), 0.2)
        self.assertEqual(captured_bodies[1].get("temperature"), 0.2)
        self.assertEqual((captured_bodies[2].get("generationConfig") or {}).get("temperature"), 0.2)
        self.assertNotIn("temperature", captured_bodies[3])
        self.assertNotIn("temperature", captured_bodies[4])

        # run_auto("morning") 1-retry repair & fail-closed gate
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            u_dir = tmp_path / "user"
            _seed_prompts(u_dir)
            hook_flag = tmp_path / "hook_called.txt"
            hook_script = tmp_path / "hook.py"
            hook_script.write_text(
                f"from pathlib import Path\nPath({str(hook_flag)!r}).write_text('delivered', encoding='utf-8')\n",
                encoding="utf-8",
            )
            cfg = config.default_config()
            cfg["delivery"]["mode"] = "local_file"
            cfg["delivery"]["local_dir"] = str(tmp_path / "digests")
            cfg["delivery"]["command"] = f'"{sys.executable}" "{hook_script}"'
            config.save_config(cfg, u_dir)

            morning_payload = {
                "kind": "morning",
                "date": "2026-12-26",
                "included_weekly": True,
                "language": "en",
                "items": [{"url": "https://x.com/builder1/status/2001"}],
                "episodes": [{"url": "https://youtu.be/ZEheHVY89Iw"}],
                "github": {"repos": [{"url": "https://github.com/vllm-project/vllm"}]},
                "hacker_news": {"items": [{"url": "https://eieio.games/shellvetica/", "hn_url": "https://news.ycombinator.com/item?id=51025885"}]},
                "deep_dive_index": [{"index": 1, "kind": "podcast", "url": "https://youtu.be/ZEheHVY89Iw"}],
                "context_text": "https://x.com/builder1/status/2001 https://youtu.be/ZEheHVY89Iw https://github.com/vllm-project/vllm",
                "prompts": {"morning-brief": "# Morning", "translate": "# Translate"},
                "config": cfg,
            }
            bad_draft = (
                "# Morning Brief · 2026-12-26\n\n"
                "### 1. [Invented](https://invented.example.com/nope)\n\nBad link.\n"
            )
            good_draft = (
                "# Morning Brief · 2026-12-26\n\n"
                "### 1. [FP8 KV Cache](https://x.com/builder1/status/2001)\n\nVerified link.\n"
            )

            # Case 1: both attempts fail -> non-zero return, zero delivery hook, zero archive, zero state files
            with patch("builder_brief.drafter.prepare_morning_payload", return_value=morning_payload), patch(
                "builder_brief.drafter.draft_from_payload", side_effect=[bad_draft, bad_draft]
            ):
                with contextlib.redirect_stderr(io.StringIO()):
                    rc_fail = drafter.run_auto("morning", include_weekly=True, user_dir=u_dir)

            self.assertNotEqual(rc_fail, 0)
            self.assertFalse(hook_flag.exists())
            self.assertFalse((tmp_path / "digests").exists())
            self.assertFalse((u_dir / "state" / "morning_state.json").exists())
            self.assertFalse((u_dir / "state" / "x_sent_urls.json").exists())

            # Case 2: attempt 1 fails, repair attempt 2 succeeds -> delivers and commits state
            with patch("builder_brief.drafter.prepare_morning_payload", return_value=morning_payload), patch(
                "builder_brief.drafter.draft_from_payload", side_effect=[bad_draft, good_draft]
            ) as draft_spy:
                with contextlib.redirect_stdout(io.StringIO()):
                    rc_ok = drafter.run_auto("morning", include_weekly=True, user_dir=u_dir)

            self.assertEqual(rc_ok, 0)
            self.assertEqual(draft_spy.call_count, 2)
            self.assertIn("invented.example.com", draft_spy.call_args_list[1].kwargs.get("repair_feedback") or "")
            self.assertTrue(hook_flag.is_file())
            self.assertTrue((u_dir / "state" / "morning_state.json").is_file())
            self.assertTrue((u_dir / "state" / "x_sent_urls.json").is_file())

    def test_morning_brief_samples_use_split_shortlists_and_pass_verifier(self) -> None:
        from builder_brief.verify_digest import verify_digest_markdown

        en_sample = (REPO_ROOT / "samples" / "sample-morning-brief.md").read_text(encoding="utf-8")
        zh_sample = (REPO_ROOT / "samples" / "sample-morning-brief.zh-CN.md").read_text(encoding="utf-8")

        for heading in (
            "## Weekly Podcast Shortlist",
            "## Podcast Highlights",
            "## Weekly Blog Shortlist",
            "## Blog Summaries",
        ):
            self.assertIn(heading, en_sample)
        self.assertNotIn("## Weekly Radar", en_sample)
        self.assertNotIn("**Metadata Summary:**", en_sample)
        self.assertIn("**Summary:**", en_sample)
        for n in range(1, 11):
            self.assertIn(f"### {n}. ", en_sample)
        for n in range(11, 16):
            self.assertIn(f"### {n}. ", en_sample)

        for heading in (
            "## 本周播客清单",
            "## 播客导读",
            "## 本周博客清单",
            "## 博客摘要",
        ):
            self.assertIn(heading, zh_sample)
        self.assertNotIn("## 本周雷达", zh_sample)
        self.assertNotIn("（元数据摘要）", zh_sample)
        self.assertNotIn("**元数据摘要：**", zh_sample)
        self.assertIn("**导读：**", zh_sample)
        for n in range(1, 11):
            self.assertIn(f"### {n}. ", zh_sample)
        for n in range(11, 16):
            self.assertIn(f"### {n}. ", zh_sample)

        for label, text in (("sample-morning-brief.md", en_sample), ("sample-morning-brief.zh-CN.md", zh_sample)):
            ok, errs = verify_digest_markdown("morning", text, {"context_text": text}, check_urls=False)
            self.assertTrue(ok, f"{label} failed verification: {errs}")

    def test_record_morning_digest_split_en_zh_and_multilang_url_fallback(self) -> None:
        from builder_brief import feed_client

        sat_dt = datetime(2026, 12, 26, 9, 0, tzinfo=timezone.utc)  # 2026-W52

        en_split_md = (
            "# Morning Brief · 2026-12-26\n\n"
            "## 30-Second Scan\n\n"
            "- Cross-source recap pointing to [ScanLink](https://scan.example.com/do-not-dedup).\n\n"
            "## X Deep Debates\n\n"
            "### 1. [FP8 KV Cache](https://x.com/builder1/status/2001)\n\nNotes.\n\n"
            "## Quick Radar\n\n"
            "- [@fchollet](https://x.com/fchollet/status/2002): Byte-level scaling.\n\n"
            "## GitHub Trending Newcomers\n\n"
            "### 1. [vllm-project/vllm](https://github.com/vllm-project/vllm) (Serving · Python · ★ 99,416 · +55 today)\n\nEngine.\n\n"
            "## Hacker News Top 8\n\n"
            "### 1. [Shellvetica](https://eieio.games/shellvetica/)\n\n"
            "See [HN discussion](https://news.ycombinator.com/item?id=51025885).\n\n"
            "## Weekly Podcast Shortlist\n\n"
            "| # | Channel | Title | Duration |\n"
            "| :--- | :--- | :--- | ---: |\n"
            "| 1 | Dwarkesh\u00a0Patel | [Robotics](https://youtu.be/ZEheHVY89Iw) | 1h\u00a010m |\n\n"
            "## Podcast Highlights\n\n"
            "### 1. [Dwarkesh Patel: Robotics](https://youtu.be/ZEheHVY89Iw)\n\n**Summary:** Chapters.\n\n"
            "## Weekly Blog Shortlist\n\n"
            "| # | Blog | Title | Published |\n"
            "| :--- | :--- | :--- | ---: |\n"
            "| 2 | Simon\u00a0Willison | [Claude 5.6](https://simonwillison.net/2026/Dec/21/claude-5-6/) | 2026\u201112\u201121 |\n\n"
            "## Blog Summaries\n\n"
            "### 2. [Simon Willison: Claude 5.6](https://simonwillison.net/2026/Dec/21/claude-5-6/)\n\n**30-Second Summary:** Review.\n\n"
            "## Sources\n\n"
            "Date: `2026-12-26` · See [Archive](https://sources.example.com/do-not-dedup)\n"
        )

        zh_split_md = (
            "# 晨报合辑 · 2026-12-26\n\n"
            "## 30 秒速览\n\n"
            "- 跨源摘要 [ScanLink](https://scan.example.com/do-not-dedup)。\n\n"
            "## X 深度讨论\n\n"
            "### 1. [FP8 讨论](https://x.com/builder1/status/2001)\n\n正文。\n\n"
            "## 速览雷达\n\n"
            "- [@fchollet](https://x.com/fchollet/status/2002)：字节训练。\n\n"
            "## GitHub 今日飙升新星\n\n"
            "### 1. [vllm-project/vllm](https://github.com/vllm-project/vllm) (推理 · Python · ★ 99,416 · 今日 +55)\n\n正文。\n\n"
            "## Hacker News 热榜 Top 8\n\n"
            "### 1. [Shellvetica](https://eieio.games/shellvetica/)\n\n"
            "见 [HN 讨论](https://news.ycombinator.com/item?id=51025885)。\n\n"
            "## 本周播客清单\n\n"
            "| # | 频道 | 标题 | 时长 |\n"
            "| :--- | :--- | :--- | ---: |\n"
            "| 1 | Dwarkesh\u00a0Patel | [Robotics](https://youtu.be/ZEheHVY89Iw) | 1h\u00a010m |\n\n"
            "## 播客导读\n\n"
            "### 1. [Dwarkesh Patel: Robotics](https://youtu.be/ZEheHVY89Iw)\n\n**导读：** 概要。\n\n"
            "## 本周博客清单\n\n"
            "| # | 博客 | 标题 | 发布日期 |\n"
            "| :--- | :--- | :--- | ---: |\n"
            "| 2 | Simon\u00a0Willison | [Claude 5.6](https://simonwillison.net/2026/Dec/21/claude-5-6/) | 2026\u201112\u201121 |\n\n"
            "## 博客摘要\n\n"
            "### 2. [Simon Willison: Claude 5.6](https://simonwillison.net/2026/Dec/21/claude-5-6/)\n\n**30 秒速览：** 实测。\n\n"
            "## 数据来源\n\n"
            "日期：`2026-12-26`\n"
        )

        zh_tw_md = (
            "# 晨報合輯 · 2026-12-26\n\n"
            "## 30 秒速覽\n\n"
            "- 跨源重點 [ScanLink](https://scan.example.com/do-not-dedup)。\n\n"
            "## X 深度討論\n\n"
            "### 1. [FP8 討論](https://x.com/builder1/status/2001)\n\n內文。\n\n"
            "## 速覽雷達\n\n"
            "- [@fchollet](https://x.com/fchollet/status/2002)：位元組訓練。\n\n"
            "## 持續霸榜\n\n"
            "### 1. [vllm-project/vllm](https://github.com/vllm-project/vllm) (推理 · Python · ★ 99,416 · 今日 +55)\n\n內文。\n\n"
            "## Hacker News 熱門 Top 8\n\n"
            "### 1. [Shellvetica](https://eieio.games/shellvetica/)\n\n"
            "見 [HN 討論](https://news.ycombinator.com/item?id=51025885)。\n\n"
            "## 本週播客清單\n\n"
            "| # | 頻道 | 標題 | 時長 |\n"
            "| :--- | :--- | :--- | ---: |\n"
            "| 1 | Dwarkesh\u00a0Patel | [Robotics](https://youtu.be/ZEheHVY89Iw) | 1h\u00a010m |\n\n"
            "## 播客導讀\n\n"
            "### 1. [Dwarkesh Patel: Robotics](https://youtu.be/ZEheHVY89Iw)\n\n**導讀：** 摘要。\n\n"
            "## 本週部落格清單\n\n"
            "| # | 部落格 | 標題 | 發佈日期 |\n"
            "| :--- | :--- | :--- | ---: |\n"
            "| 2 | Simon\u00a0Willison | [Claude 5.6](https://simonwillison.net/2026/Dec/21/claude-5-6/) | 2026\u201112\u201121 |\n\n"
            "## 部落格摘要\n\n"
            "### 2. [Simon Willison: Claude 5.6](https://simonwillison.net/2026/Dec/21/claude-5-6/)\n\n**30 秒速覽：** 實測。\n\n"
            "## 資料來源\n\n"
            "日期：`2026-12-26`\n"
        )

        ja_md = (
            "# モーニングブリーフ · 2026-12-26\n\n"
            "## 30秒サマリー\n\n"
            "- 要点 [ScanLink](https://scan.example.com/do-not-dedup)。\n\n"
            "## X の深い議論\n\n"
            "### 1. [FP8 の議論](https://x.com/builder1/status/2001)\n\n本文。\n\n"
            "## クイックレーダー\n\n"
            "- [@fchollet](https://x.com/fchollet/status/2002)：バイト単位スケーリング。\n\n"
            "## 継続トレンド\n\n"
            "### 1. [vllm-project/vllm](https://github.com/vllm-project/vllm) (Serving · Python · ★ 99,416 · +55)\n\n本文。\n\n"
            "## ハッカーニュース Top 8\n\n"
            "### 1. [Shellvetica](https://eieio.games/shellvetica/)\n\n"
            "[HN 議論](https://news.ycombinator.com/item?id=51025885) を参照。\n\n"
            "## 今週のポッドキャスト一覧\n\n"
            "| # | チャンネル | タイトル | 長さ |\n"
            "| :--- | :--- | :--- | ---: |\n"
            "| 1 | Dwarkesh\u00a0Patel | [Robotics](https://youtu.be/ZEheHVY89Iw) | 1h\u00a010m |\n\n"
            "## ポッドキャストハイライト\n\n"
            "### 1. [Dwarkesh Patel: Robotics](https://youtu.be/ZEheHVY89Iw)\n\n**要約：** 解説。\n\n"
            "## 今週のブログ一覧\n\n"
            "| # | ブログ | タイトル | 公開日 |\n"
            "| :--- | :--- | :--- | ---: |\n"
            "| 2 | Simon\u00a0Willison | [Claude 5.6](https://simonwillison.net/2026/Dec/21/claude-5-6/) | 2026\u201112\u201121 |\n\n"
            "## ブログ要約\n\n"
            "### 2. [Simon Willison: Claude 5.6](https://simonwillison.net/2026/Dec/21/claude-5-6/)\n\n**30秒要約：** レビュー。\n\n"
            "## ソース\n\n"
            "日付：`2026-12-26`\n"
        )

        fr_md = (
            "# Brief du matin · 2026-12-26\n\n"
            "## Aperçu en 30 secondes\n\n"
            "- Synthèse [ScanLink](https://scan.example.com/do-not-dedup).\n\n"
            "## Débats approfondis sur X\n\n"
            "### 1. [Cache KV FP8](https://x.com/builder1/status/2001)\n\nAnalyse.\n\n"
            "## Radar rapide\n\n"
            "- [@fchollet](https://x.com/fchollet/status/2002) : mise à l'échelle par octets.\n\n"
            "## Tendances persistantes\n\n"
            "### 1. [vllm-project/vllm](https://github.com/vllm-project/vllm) (Serving · Python · ★ 99,416 · +55)\n\nMoteur.\n\n"
            "## Top 8 Hacker News\n\n"
            "### 1. [Shellvetica](https://eieio.games/shellvetica/)\n\n"
            "Voir [discussion HN](https://news.ycombinator.com/item?id=51025885).\n\n"
            "## Podcasts de la semaine\n\n"
            "| # | Chaîne | Titre | Durée |\n"
            "| :--- | :--- | :--- | ---: |\n"
            "| 1 | Dwarkesh\u00a0Patel | [Robotics](https://youtu.be/ZEheHVY89Iw) | 1h\u00a010m |\n\n"
            "## Sélection d'articles de la semaine\n\n"
            "| # | Blog | Titre | Publication |\n"
            "| :--- | :--- | :--- | ---: |\n"
            "| 2 | Simon\u00a0Willison | [Claude 5.6](https://simonwillison.net/2026/Dec/21/claude-5-6/) | 2026\u201112\u201121 |\n\n"
            "## Résumés des articles\n\n"
            "### 2. [Simon Willison : Claude 5.6](https://simonwillison.net/2026/Dec/21/claude-5-6/)\n\n**Résumé :** Détails.\n\n"
            "## Sources\n\n"
            "Date : `2026-12-26`\n"
        )

        # Unseen language (Persian `fa`) with ZERO EN/ZH/JA/FR keywords in ## headings
        fa_md = (
            "# خلاصه صبحگاهی · 2026-12-26\n\n"
            "## مرور ۳۰ ثانیه‌ای\n\n"
            "- مرور کلی با لینک [ScanLink](https://scan.example.com/do-not-dedup).\n\n"
            "## بحث‌های عمیق\n\n"
            "### 1. [حافظه نهان FP8](https://x.com/builder1/status/2001)\n\n"
            "توضیحات همراه با ارجاع به [مخزن](https://github.com/google-gemini/demolab) و "
            "[یادداشت](https://thinkingmachines.ai/blog/taming-reward-seeking).\n\n"
            "## رادار سریع\n\n"
            "- [@fchollet](https://x.com/fchollet/status/2002): مقیاس‌بندی بایت.\n\n"
            "## مخازن داغ\n\n"
            "### 1. [vllm-project/vllm](https://github.com/vllm-project/vllm) (Serving · Python · ★ 99,416 · +55)\n\n"
            "موتور استنتاج.\n\n"
            "## برترین‌های گفتگو\n\n"
            "### 1. [Shellvetica](https://eieio.games/shellvetica/)\n\n"
            "بحث در [گفتگوی انجمن](https://news.ycombinator.com/item?id=51025885).\n\n"
            "## فهرست شنیداری هفته\n\n"
            "| # | کانال | عنوان | مدت |\n"
            "| :--- | :--- | :--- | ---: |\n"
            "| 1 | Dwarkesh\u00a0Patel | [Robotics](https://youtu.be/ZEheHVY89Iw) | 1h\u00a010m |\n\n"
            "## گزیده شنیداری\n\n"
            "### 1. [Dwarkesh Patel: Robotics](https://youtu.be/ZEheHVY89Iw)\n\n**خلاصه:** نکات.\n\n"
            "## فهرست نوشتارهای هفته\n\n"
            "| # | وبلاگ | عنوان | تاریخ |\n"
            "| :--- | :--- | :--- | ---: |\n"
            "| 2 | Simon\u00a0Willison | [Claude 5.6](https://simonwillison.net/2026/Dec/21/claude-5-6/) | 2026\u201112\u201121 |\n\n"
            "## خلاصه نوشتارها\n\n"
            "### 2. [Simon Willison: Claude 5.6](https://simonwillison.net/2026/Dec/21/claude-5-6/)\n\n"
            "**چکیده:** متن آزمایشی به همراه اشاره به [HN](https://news.ycombinator.com/item?id=50986383).\n\n"
            "### 3. [Boris Cherny: Software Singularity](https://borischerny.com/ai/2026/12/21/software-singularity.html)\n\n"
            "**چکیده:** افق زمانی.\n\n"
            "## منابع\n\n"
            "تاریخ: `2026-12-26` · [Metadata](https://sources.example.com/do-not-dedup)\n"
        )

        cases = (
            ("en_split", en_split_md, False),
            ("zh_split", zh_split_md, False),
            ("zh_tw", zh_tw_md, False),
            ("ja", ja_md, False),
            ("fr", fr_md, False),
            ("fa_unseen", fa_md, True),
        )

        for label, md_text, expect_boris in cases:
            with self.subTest(label=label):
                with tempfile.TemporaryDirectory() as tmp:
                    state_dir = Path(tmp) / "state"
                    rec = feed_client.record_morning_digest(
                        md_text,
                        state_dir,
                        tz_name="UTC",
                        now=sat_dt,
                    )
                    self.assertTrue(rec["weekly_delivered"])
                    self.assertEqual(rec["last_weekly_iso_week"], "2026-W52")

                    morning_state = json.loads((state_dir / "morning_state.json").read_text(encoding="utf-8"))
                    self.assertEqual(morning_state["last_weekly_iso_week"], "2026-W52")

                    x_sent = json.dumps(json.loads((state_dir / "x_sent_urls.json").read_text(encoding="utf-8")))
                    self.assertIn("x.com/builder1/status/2001", x_sent.lower())
                    self.assertIn("x.com/fchollet/status/2002", x_sent.lower())
                    self.assertNotIn("simonwillison.net", x_sent.lower())
                    self.assertNotIn("youtu.be", x_sent.lower())
                    self.assertNotIn("scan.example.com", x_sent.lower())

                    gh_hn_sent = json.dumps(
                        json.loads((state_dir / "gh_hn_seen_history.json").read_text(encoding="utf-8"))
                    )
                    self.assertIn("github.com/vllm-project/vllm", gh_hn_sent.lower())
                    self.assertIn("eieio.games/shellvetica", gh_hn_sent.lower())
                    self.assertIn("news.ycombinator.com/item?id=51025885", gh_hn_sent.lower())
                    self.assertNotIn("simonwillison.net", gh_hn_sent.lower())
                    self.assertNotIn("youtu.be", gh_hn_sent.lower())

                    blog_sent = json.dumps(
                        json.loads((state_dir / "blog_sent_urls.json").read_text(encoding="utf-8"))
                    )
                    self.assertIn("simonwillison.net/2026/dec/21/claude-5-6", blog_sent.lower())
                    if expect_boris:
                        self.assertIn("borischerny.com/ai/2026/12/21/software-singularity.html", blog_sent.lower())
                    self.assertNotIn("youtu.be", blog_sent.lower())
                    self.assertNotIn("scan.example.com", blog_sent.lower())
                    self.assertNotIn("sources.example.com", blog_sent.lower())

        # Unseen language with podcast-only weekly section (no blog section) still marks weekly_delivered
        fa_podcast_only_md = (
            "# خلاصه صبحگاهی · 2026-12-26\n\n"
            "## مرور ۳۰ ثانیه‌ای\n\n"
            "- مرور کلی.\n\n"
            "## فهرست شنیداری هفته\n\n"
            "| # | کانال | عنوان | مدت |\n"
            "| :--- | :--- | :--- | ---: |\n"
            "| 1 | Dwarkesh\u00a0Patel | [Robotics](https://youtu.be/ZEheHVY89Iw) | 1h\u00a010m |\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "state"
            rec_pod = feed_client.record_morning_digest(
                fa_podcast_only_md,
                state_dir,
                tz_name="UTC",
                now=sat_dt,
            )
            self.assertTrue(rec_pod["weekly_delivered"])
            self.assertEqual(rec_pod["last_weekly_iso_week"], "2026-W52")
            self.assertFalse((state_dir / "blog_sent_urls.json").exists())
            pod_sent_fa = json.loads((state_dir / "podcast_sent_ids.json").read_text(encoding="utf-8"))
            self.assertEqual(pod_sent_fa.get("2026-12-26"), ["ZEheHVY89Iw"])

    def test_sunday_incremental_podcast_dedup_variants_isolation_and_30d_pruning(self) -> None:
        from builder_brief import config, feed_client

        sat_dt = datetime(2026, 12, 26, 9, 0, tzinfo=timezone.utc)
        sun_dt = datetime(2026, 12, 27, 9, 0, tzinfo=timezone.utc)

        with tempfile.TemporaryDirectory() as tmp:
            u_dir = Path(tmp) / "user"
            _seed_prompts(u_dir)
            cfg = config.default_config()
            config.save_config(cfg, u_dir)
            state_dir = u_dir / "state"
            state_dir.mkdir(parents=True, exist_ok=True)

            # Seed an expired >30d entry alongside a fresh entry in podcast_sent_ids.json
            (state_dir / "podcast_sent_ids.json").write_text(
                json.dumps(
                    {
                        "2026-10-01": ["EXPIRED1234"],
                        "2026-12-20": ["RECENT12345"],
                    }
                ),
                encoding="utf-8",
            )
            loaded = feed_client.load_morning_podcast_state(state_dir, tz_name="UTC", now=sat_dt)
            self.assertEqual(loaded, {"RECENT12345"})
            self.assertNotIn("EXPIRED1234", loaded)

            # Draft contains YouTube URLs in 30-Second Scan / X (must NOT be recorded) and varied YouTube URLs in Podcast
            sat_md = (
                "# Morning Brief · 2026-12-26\n\n"
                "## 30-Second Scan\n\n"
                "- Mentioned clip [ScanClip](https://youtu.be/SCANCLIP123).\n\n"
                "## X Deep Debates\n\n"
                "### 1. [FP8 Debate](https://x.com/builder1/status/2001)\n\n"
                "Embedded tweet demo [Demo](https://www.youtube.com/watch?v=XCLIP123456&t=45).\n\n"
                "## Weekly Podcast Shortlist\n\n"
                "| # | Channel | Title | Duration |\n"
                "| :--- | :--- | :--- | ---: |\n"
                "| 1 | Dwarkesh\u00a0Patel | [Robotics](https://www.youtube.com/watch?v=ZEheHVY89Iw&t=120) | 1h\u00a010m |\n"
                "| 2 | Latent\u00a0Space | [Agents](https://m.youtube.com/watch?v=VARIENT9999&si=abc123) | 1h\u00a000m |\n\n"
                "## Podcast Highlights\n\n"
                "### 1. [Dwarkesh Patel: Robotics](https://youtu.be/ZEheHVY89Iw)\n\n**Summary:** Notes.\n"
            )
            rec = feed_client.record_morning_digest(sat_md, state_dir, tz_name="UTC", now=sat_dt)
            self.assertIsNotNone(rec.get("podcast"))
            self.assertEqual(rec["podcast"]["ids_recorded"], 2)

            stored = json.loads((state_dir / "podcast_sent_ids.json").read_text(encoding="utf-8"))
            self.assertNotIn("2026-10-01", stored)  # >30d pruned on write
            self.assertIn("2026-12-20", stored)
            self.assertEqual(stored["2026-12-26"], ["ZEheHVY89Iw", "VARIENT9999"])
            self.assertNotIn("SCANCLIP123", json.dumps(stored))
            self.assertNotIn("XCLIP123456", json.dumps(stored))

            # Sunday with 1 old podcast (ZEheHVY89Iw) + 1 brand-new Sunday podcast (NEWPOD00001) and 0 new blogs
            def _sun_new_pod_get(url: str, **kwargs):
                doc = _fake_central_get(url, **kwargs)
                if url.endswith("/feed-podcasts-pool.json"):
                    doc = json.loads(json.dumps(doc))
                    doc["videos"].append(
                        {
                            "video_id": "NEWPOD00001",
                            "title": "Sunday Breaking AI Architecture Talk",
                            "channel_handle": "@dwarkeshpatel",
                            "channel_id": "UC_dwarkesh_test",
                            "channel_name": "Dwarkesh Patel",
                            "url": "https://youtu.be/NEWPOD00001",
                            "published_at": "2026-12-27T04:00:00+00:00",
                            "duration_seconds": 3600,
                            "views": 190000,
                            "likes": 8000,
                            "comments": 600,
                            "description": "Brand new Sunday deep-dive episode.",
                            "chapters": [{"timestamp": "00:00", "title": "Intro", "start_seconds": 0}],
                            "channel_baseline": 50000.0,
                        }
                    )
                elif url.endswith("/feed-blogs.json"):
                    doc = {"generated_at": "2026-12-27T08:00:00+00:00", "items": [], "stats": {}}
                return doc

            before_bytes = (state_dir / "podcast_sent_ids.json").read_bytes()
            with patch("builder_brief.feed_client._http_get_json", side_effect=_sun_new_pod_get):
                sun_payload = feed_client.prepare_morning_payload(
                    cfg=cfg,
                    user_dir=u_dir,
                    repo_root=REPO_ROOT,
                    now=sun_dt,
                )
            # prepare_morning_payload MUST remain strictly read-only
            self.assertEqual((state_dir / "podcast_sent_ids.json").read_bytes(), before_bytes)
            self.assertTrue(sun_payload["included_weekly"])
            self.assertIsNotNone(sun_payload["podcast"])
            self.assertIsNone(sun_payload["blog"])
            self.assertEqual([e["video_id"] for e in sun_payload["podcast"]["episodes"]], ["NEWPOD00001"])
            self.assertEqual(sun_payload["podcast"]["stats"]["dropped_sent"], 1)
            self.assertEqual(len(sun_payload["deep_dive_index"]), 1)
            self.assertEqual(sun_payload["deep_dive_index"][0]["video_id"], "NEWPOD00001")
            self.assertIn("=== SECTION: WEEKLY PODCAST HIGHLIGHTS (METADATA-ONLY) ===", sun_payload["context_text"])
            self.assertNotIn("=== SECTION: WEEKLY ENGINEERING BLOGS ===", sun_payload["context_text"])

    def test_prepare_podcast_normalizes_exclude_urls_and_morning_omits_collapsed_sources_header(self) -> None:
        from builder_brief import config, feed_client

        with tempfile.TemporaryDirectory() as tmp:
            u_dir = Path(tmp) / "user"
            _seed_prompts(u_dir)
            cfg = config.default_config()
            config.save_config(cfg, u_dir)

            sun_dt = datetime(2026, 12, 27, 9, 0, tzinfo=timezone.utc)

            # 1. Direct caller passing full YouTube URLs in exclude_video_ids still excludes ZEheHVY89Iw
            with patch("builder_brief.feed_client._http_get_json", side_effect=_fake_central_get):
                pod_payload = feed_client.prepare_podcast_week_payload(
                    cfg=cfg,
                    user_dir=u_dir,
                    repo_root=REPO_ROOT,
                    now=sun_dt,
                    exclude_video_ids={"https://www.youtube.com/watch?v=ZEheHVY89Iw&t=42"},
                )
            self.assertEqual(pod_payload["episodes"], [])
            self.assertEqual(pod_payload["stats"]["dropped_sent"], 1)

            # 2. When Sunday weekly sides both collapse empty (no errors), [Enabled Sources] header omits podcast/blog
            def _empty_weekly_get(url: str, **kwargs):
                doc = _fake_central_get(url, **kwargs)
                if url.endswith("/feed-podcasts-pool.json"):
                    return {"generated_at": "2026-12-27T08:00:00+00:00", "channels": [], "videos": []}
                if url.endswith("/feed-blogs.json"):
                    return {"generated_at": "2026-12-27T08:00:00+00:00", "items": [], "stats": {}}
                return doc

            with patch("builder_brief.feed_client._http_get_json", side_effect=_empty_weekly_get):
                collapsed = feed_client.prepare_morning_payload(
                    cfg=cfg,
                    user_dir=u_dir,
                    repo_root=REPO_ROOT,
                    now=sun_dt,
                )
            self.assertFalse(collapsed["included_weekly"])
            header_lines = [
                ln for ln in collapsed["context_text"].splitlines() if ln.startswith("[Enabled Sources]")
            ]
            self.assertEqual(len(header_lines), 1)
            self.assertIn("x", header_lines[0])
            self.assertIn("gh_hn", header_lines[0])
            self.assertNotIn("podcast", header_lines[0])
            self.assertNotIn("blog", header_lines[0])


if __name__ == "__main__":
    unittest.main()
