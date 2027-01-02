from __future__ import annotations

import contextlib
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch


def _make_http_resp(status_code: int, *, json_data: object = None, text: str = "") -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    if json_data is not None:
        resp.json.return_value = json_data
        resp.text = text or json.dumps(json_data)
    else:
        resp.text = text
        resp.json.side_effect = ValueError("No JSON body")
    return resp


def _write_temp_prompts(repo_root: Path) -> None:
    prompts_dir = repo_root / "prompts"
    prompts_dir.mkdir(parents=True, exist_ok=True)
    (prompts_dir / "x-digest.md").write_text("# X Digest Prompt\nStandard Markdown rules.\n", encoding="utf-8")
    (prompts_dir / "podcast-weekly.md").write_text("# Podcast Weekly Prompt\nZero creator stats.\n", encoding="utf-8")
    (prompts_dir / "blog-weekly.md").write_text("# Blog Weekly Prompt\nPaywall honesty.\n", encoding="utf-8")
    (prompts_dir / "blog-deep-dive.md").write_text("# Blog Deep Dive Prompt\nFull-text grounding.\n", encoding="utf-8")
    (prompts_dir / "gh-hn.md").write_text("# GH HN Prompt\nNo raw HN counts.\n", encoding="utf-8")
    (prompts_dir / "translate.md").write_text("# Translate Prompt\nSupport en/zh/bilingual.\n", encoding="utf-8")


def _make_x_row(
    tweet_id: str,
    handle: str,
    *,
    created_dt: datetime,
    heat_score: int,
    text: str = "Deep technical analysis of inference kernel scheduling and KV cache paging.",
    likes: int = 100,
    replies: int = 10,
    retweets: int = 5,
    quotes: int = 2,
    ext_urls: list[str] | None = None,
    quoted_tweet: dict | None = None,
    has_article: bool = False,
) -> dict:
    utc_dt = created_dt.astimezone(timezone.utc)
    return {
        "id": tweet_id,
        "url": f"https://x.com/{handle}/status/{tweet_id}",
        "author_handle": handle,
        "author_name": handle.title(),
        "created_at": utc_dt.isoformat(),
        "created_ts": int(utc_dt.timestamp()),
        "text": text,
        "heat_score": heat_score,
        "has_article": has_article,
        "article_title": "",
        "article_text": "",
        "article_total_chars": 0,
        "article_truncated": False,
        "thread_parts": [],
        "quoted_tweet": quoted_tweet,
        "top_replies": [],
        "ext_urls": list(ext_urls or []),
        "ext_articles": [],
        "likes": likes,
        "replies": replies,
        "retweets": retweets,
        "quotes": quotes,
        "is_icymi": False,
        "is_repeat_ext": False,
    }


def _make_podcast_video(
    video_id: str,
    handle: str,
    channel_id: str,
    channel_name: str,
    title: str,
    *,
    published_dt: datetime,
    duration_seconds: int = 3600,
    views: int = 20_000,
    likes: int = 800,
    comments: int = 80,
    description: str = "00:00 Intro\n15:00 Deep Dive",
    tags: list[str] | None = None,
    samples: list[dict] | None = None,
) -> dict:
    pub_iso = published_dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return {
        "video_id": video_id,
        "channel_id": channel_id,
        "channel_handle": handle,
        "channel_name": channel_name,
        "title": title,
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "published_at": pub_iso,
        "duration_seconds": duration_seconds,
        "views": views,
        "likes": likes,
        "comments": comments,
        "description": description,
        "tags": list(tags or ["ai", "engineering"]),
        "chapters": [{"title": "Intro", "start_seconds": 0, "timestamp": "00:00"}],
        "samples": list(samples if samples is not None else [{"ts": pub_iso, "views": views}]),
        "true_velocity": None,
    }


class FeedClientAndRosterTests(unittest.TestCase):
    def test_merge_weekly_x_feed_prunes_older_than_7d_dedups_and_caps_top_30(self) -> None:
        from builder_brief.feed_client import merge_weekly_x_feed

        now = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)

        # 25 previous items: 5 aged 8 days (even with huge heat_score -> must be pruned), 20 fresh within 7d
        prev_items: list[dict] = []
        for idx in range(5):
            prev_items.append(
                _make_x_row(
                    f"old_{idx}",
                    f"old_builder_{idx}",
                    created_dt=now - timedelta(days=8, hours=idx),
                    heat_score=999_999 - idx,
                    text=f"Expired high-heat post {idx}",
                )
            )
        for idx in range(20):
            tid = f"fresh_{idx}"
            prev_items.append(
                _make_x_row(
                    tid,
                    f"builder_{idx}",
                    created_dt=now - timedelta(days=2, hours=idx),
                    heat_score=500 + idx * 10,
                    text=f"Old version {tid}",
                )
            )

        previous_weekly = {"generated_at": (now - timedelta(days=1)).isoformat(), "items": prev_items}

        # 20 new daily items: 3 overlap with fresh_0, fresh_1, fresh_2 using fresher metrics & text
        daily_rows: list[dict] = []
        for overlap_idx in range(3):
            tid = f"fresh_{overlap_idx}"
            daily_rows.append(
                _make_x_row(
                    tid,
                    f"builder_{overlap_idx}",
                    created_dt=now - timedelta(days=2, hours=overlap_idx),
                    heat_score=9000 + overlap_idx,
                    text=f"Fresher updated {tid}",
                    likes=5000 + overlap_idx,
                )
            )
        for idx in range(17):
            daily_rows.append(
                _make_x_row(
                    f"daily_{idx}",
                    f"daily_builder_{idx}",
                    created_dt=now - timedelta(hours=idx + 1),
                    heat_score=1000 + idx * 15,
                    text=f"New daily post {idx}",
                )
            )

        merged = merge_weekly_x_feed(previous_weekly, daily_rows, now=now, max_items=30)

        self.assertEqual(merged["window_days"], 7)
        self.assertEqual(merged["max_items"], 30)
        self.assertIn("generated_at", merged)
        self.assertIn("stats", merged)

        items = merged["items"]
        self.assertEqual(len(items), 30)

        # Assert all 5 >7d entries are completely gone
        returned_ids = {item["id"] for item in items}
        for idx in range(5):
            self.assertNotIn(f"old_{idx}", returned_ids)

        # Assert duplicates keep the fresher daily version
        by_id = {item["id"]: item for item in items}
        for overlap_idx in range(3):
            tid = f"fresh_{overlap_idx}"
            self.assertIn(tid, by_id)
            self.assertEqual(by_id[tid]["text"], f"Fresher updated {tid}")
            self.assertEqual(by_id[tid]["heat_score"], 9000 + overlap_idx)

        # Assert sorted by heat_score descending
        heats = [item["heat_score"] for item in items]
        self.assertEqual(heats, sorted(heats, reverse=True))

        # Tie-breaking by created_ts descending + None previous_weekly handling
        tied_old = _make_x_row("t_old", "alice", created_dt=now - timedelta(days=3), heat_score=500)
        tied_new = _make_x_row("t_new", "bob", created_dt=now - timedelta(hours=1), heat_score=500)
        tied_res = merge_weekly_x_feed(None, [tied_old, tied_new], now=now, max_items=30)
        self.assertEqual([it["id"] for it in tied_res["items"]], ["t_new", "t_old"])

    def test_merge_weekly_x_feed_enforces_per_account_cap_for_builder_diversity(self) -> None:
        from collections import Counter
        from builder_brief.feed_client import merge_weekly_x_feed

        now = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)
        prev_items: list[dict] = []
        daily_rows: list[dict] = []

        # 2 hyper-active high-heat authors with 10 posts each (9000..9900 heat)
        for idx in range(10):
            prev_items.append(
                _make_x_row(
                    f"va_{idx}",
                    "viral_a",
                    created_dt=now - timedelta(days=idx % 5, hours=idx),
                    heat_score=9000 + idx * 10,
                )
            )
            daily_rows.append(
                _make_x_row(
                    f"vb_{idx}",
                    "viral_b",
                    created_dt=now - timedelta(hours=idx + 1),
                    heat_score=8000 + idx * 10,
                )
            )
        # 25 quieter builders with moderate heat (500..740)
        for idx in range(25):
            prev_items.append(
                _make_x_row(
                    f"quiet_{idx}",
                    f"builder_{idx}",
                    created_dt=now - timedelta(days=1, hours=idx),
                    heat_score=500 + idx * 10,
                )
            )

        merged = merge_weekly_x_feed({"items": prev_items}, daily_rows, now=now, max_items=30)
        items = merged["items"]
        self.assertEqual(len(items), 30)

        counts = Counter(str(it["author_handle"]).lower() for it in items)
        self.assertEqual(counts["viral_a"], 3)
        self.assertEqual(counts["viral_b"], 3)
        self.assertGreaterEqual(len(counts), 26)
        self.assertEqual(merged["stats"]["author_cap_dropped"], 14)
        # Retained posts for viral_a must be their top-3 highest-heat posts
        va_ids = [it["id"] for it in items if it["author_handle"] == "viral_a"]
        self.assertEqual(va_ids, ["va_9", "va_8", "va_7"])

        # Custom per_account_cap=2 and per_account_cap=0 (disabled)
        tight = merge_weekly_x_feed({"items": prev_items}, daily_rows, now=now, max_items=30, per_account_cap=2)
        tight_counts = Counter(str(it["author_handle"]).lower() for it in tight["items"])
        self.assertEqual(tight_counts["viral_a"], 2)
        self.assertEqual(tight_counts["viral_b"], 2)

        uncapped = merge_weekly_x_feed({"items": prev_items}, daily_rows, now=now, max_items=30, per_account_cap=0)
        uncapped_counts = Counter(str(it["author_handle"]).lower() for it in uncapped["items"])
        self.assertEqual(uncapped_counts["viral_a"], 10)
        self.assertEqual(uncapped_counts["viral_b"], 10)

    def test_prepare_x_payload_routes_central_daily_weekly_and_byok(self) -> None:
        from builder_brief.config import DEFAULT_X_LIST_ID, default_config
        from builder_brief.feed_client import prepare_x_payload

        now = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo_root = root / "repo"
            _write_temp_prompts(repo_root)
            user_dir = root / "user"
            state_dir = user_dir / "state"
            state_dir.mkdir(parents=True, exist_ok=True)

            sent_file = state_dir / "x_sent_urls.json"
            headlines_file = state_dir / "x_recent_headlines.json"
            sent_payload = {
                "https://x.com/alice/status/101": now.strftime("%Y-%m-%d"),
                "https://blog.example.com/posts/already-sent": now.strftime("%Y-%m-%d"),
            }
            headlines_payload = {
                now.strftime("%Y-%m-%d"): ["Speculative Decoding Benchmarks", "MCP Server Auth"]
            }
            sent_file.write_text(json.dumps(sent_payload), encoding="utf-8")
            headlines_file.write_text(json.dumps(headlines_payload), encoding="utf-8")

            daily_feed = {
                "generated_at": now.isoformat(),
                "items": [
                    _make_x_row("101", "alice", created_dt=now - timedelta(hours=3), heat_score=800, text="Already sent tweet"),
                    _make_x_row(
                        "102",
                        "bob",
                        created_dt=now - timedelta(hours=2),
                        heat_score=600,
                        text="Shares previously covered blog post with new benchmark chart.",
                        ext_urls=["https://blog.example.com/posts/already-sent?utm_source=x"],
                        likes=200,
                        replies=20,
                        retweets=10,
                        quotes=5,
                    ),
                    _make_x_row("103", "carol", created_dt=now - timedelta(hours=1), heat_score=450, text="Fresh kernel insight"),
                ],
                "stats": {"backend": "socialdata", "list_id": DEFAULT_X_LIST_ID},
            }
            weekly_feed = {
                "generated_at": now.isoformat(),
                "window_days": 7,
                "max_items": 30,
                "items": [
                    _make_x_row("201", "dave", created_dt=now - timedelta(days=3), heat_score=1200, text="Top weekly debate"),
                ],
                "stats": {"window_days": 7},
            }

            session = MagicMock()
            session.get.side_effect = [
                _make_http_resp(200, json_data=daily_feed),
                _make_http_resp(200, json_data=weekly_feed),
            ]

            cfg_daily = default_config()
            cfg_daily["language"] = "bilingual"

            with contextlib.ExitStack() as stack:
                stack.enter_context(patch("builder_brief.feed_client.get_thread_session", return_value=session))
                stack.enter_context(patch("builder_brief.x_state.tz_now", return_value=datetime(2027, 6, 1, 12, 0, tzinfo=timezone.utc)))
                stack.enter_context(patch("builder_brief.io_utils.tz_now", return_value=datetime(2027, 6, 1, 12, 0, tzinfo=timezone.utc)))
                res_daily = prepare_x_payload(
                    cfg_daily,
                    user_dir=user_dir,
                    repo_root=repo_root,
                    feed_base_url="https://feeds.example.test/feeds",
                    now=now,
                )
                res_weekly = prepare_x_payload(
                    cfg_daily,
                    user_dir=user_dir,
                    window_override="weekly",
                    repo_root=repo_root,
                    feed_base_url="https://feeds.example.test/feeds",
                    now=now,
                )

            # Verify central routing URLs
            self.assertEqual(session.get.call_count, 2)
            self.assertEqual(session.get.call_args_list[0].args[0], "https://feeds.example.test/feeds/feed-x.json")
            self.assertEqual(session.get.call_args_list[1].args[0], "https://feeds.example.test/feeds/feed-x-weekly.json")

            # Daily payload checks
            self.assertEqual(res_daily["kind"], "x")
            self.assertEqual(res_daily["mode"], "central_feed")
            self.assertEqual(res_daily["window"], "daily")
            self.assertEqual(res_daily["window_hours"], 24)
            self.assertEqual(res_daily["language"], "bilingual")
            self.assertIn("x-digest", res_daily["prompts"])
            self.assertIn("translate", res_daily["prompts"])
            self.assertEqual([it["id"] for it in res_daily["items"]], ["103", "102"])

            # Repeat external URL flagged and penalized read-only
            by_id_daily = {it["id"]: it for it in res_daily["items"]}
            self.assertTrue(by_id_daily["102"]["is_repeat_ext"])
            self.assertLess(by_id_daily["102"]["heat_score"], 600)
            self.assertIn("Speculative Decoding Benchmarks", res_daily["context_text"])
            self.assertEqual(res_daily["recent_headlines"][0]["headlines"], ["Speculative Decoding Benchmarks", "MCP Server Auth"])

            # Weekly central payload checks
            self.assertEqual(res_weekly["mode"], "central_feed")
            self.assertEqual(res_weekly["window"], "weekly")
            self.assertEqual(res_weekly["window_hours"], 168)
            self.assertEqual([it["id"] for it in res_weekly["items"]], ["201"])

            # State files remain completely untouched (read-only guarantee)
            self.assertEqual(json.loads(sent_file.read_text(encoding="utf-8")), sent_payload)
            self.assertEqual(json.loads(headlines_file.read_text(encoding="utf-8")), headlines_payload)

            # BYOK / live=True routing checks
            byok_rows = [_make_x_row("301", "eve", created_dt=now - timedelta(hours=4), heat_score=700)]
            byok_stats = {
                "backend": "socialdata",
                "list_id": DEFAULT_X_LIST_ID,
                "window_hours": 24,
                "builders": 1,
                "fetched_at": now.isoformat(),
            }
            with patch("builder_brief.feed_client.fetch_x_list", return_value=(byok_rows, byok_stats)) as mock_fetch:
                res_live = prepare_x_payload(
                    cfg_daily,
                    user_dir=user_dir,
                    live=True,
                    repo_root=repo_root,
                    api_key="x_test_secret_key",
                    now=now,
                )
            self.assertEqual(res_live["mode"], "byok")
            self.assertEqual(mock_fetch.call_count, 1)
            self.assertEqual(mock_fetch.call_args.kwargs["window_hours"], 24)

            cfg_byok = default_config()
            cfg_byok["x"]["mode"] = "byok"
            cfg_byok["x"]["frequency"] = "weekly"
            cfg_byok["x"]["list_id"] = "9876543210"
            with patch("builder_brief.feed_client.fetch_x_list", return_value=(byok_rows, {**byok_stats, "window_hours": 168})) as mock_fetch_wk:
                res_byok_wk = prepare_x_payload(
                    cfg_byok,
                    user_dir=user_dir,
                    repo_root=repo_root,
                    api_key="x_test_secret_key",
                    now=now,
                )
            self.assertEqual(res_byok_wk["mode"], "byok")
            self.assertEqual(res_byok_wk["window"], "weekly")
            self.assertEqual(res_byok_wk["window_hours"], 168)
            self.assertEqual(mock_fetch_wk.call_args.args[0], "9876543210")
            self.assertEqual(mock_fetch_wk.call_args.kwargs["window_hours"], 168)

    def test_prepare_podcast_week_central_pool_runs_stage2_locally_with_user_overrides(self) -> None:
        from builder_brief.config import default_config, load_starter_sources
        from builder_brief.feed_client import prepare_podcast_week_payload

        now = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)
        starter = load_starter_sources()
        starter_channels = starter["youtube_channels"]

        # Build mature baseline history (>= 21d) + 14-day candidate pool
        pool_videos: list[dict] = []
        for idx in range(3):
            age_dt = now - timedelta(days=25 + idx)
            pool_videos.append(
                _make_podcast_video(
                    f"hist_ai_{idx}",
                    "aiDotEngineer",
                    "UCLKPca3kwwd-B59HNr-_lvA",
                    "AI Engineer",
                    f"Older Talk {idx}",
                    published_dt=age_dt,
                    duration_seconds=1200,
                    views=15_000,
                )
            )
            pool_videos.append(
                _make_podcast_video(
                    f"hist_lenny_{idx}",
                    "LennysPodcast",
                    "UC6t1O76G0jYXOAoYCm153dA",
                    "Lenny's Podcast",
                    f"Older Product Episode {idx}",
                    published_dt=age_dt,
                    duration_seconds=3600,
                    views=50_000,
                )
            )
            pool_videos.append(
                _make_podcast_video(
                    f"hist_a16z_{idx}",
                    "a16z",
                    "UC9cn0TuPq4dnbTY-CBsm8XA",
                    "a16z",
                    f"Older AI Panel {idx}",
                    published_dt=age_dt,
                    duration_seconds=3000,
                    views=20_000,
                )
            )

        # 5 AI Engineer talks within 14d (11 days ago -> included only when days=14) -> capped to per_channel_cap=3
        for idx in range(5):
            pool_videos.append(
                _make_podcast_video(
                    f"aie_talk_{idx}",
                    "aiDotEngineer",
                    "UCLKPca3kwwd-B59HNr-_lvA",
                    "AI Engineer",
                    f"Production Agent Evaluation Talk {idx}",
                    published_dt=now - timedelta(days=11, hours=idx),
                    duration_seconds=1500,
                    views=30_000 + idx * 5_000,
                    likes=1800 + idx * 200,
                    comments=140,
                    description="00:00 Intro\n05:00 Architecture",
                )
            )

        # a16z strong AI episode -> must be dropped because disabled_starter_handles={"a16z"}
        pool_videos.append(
            _make_podcast_video(
                "a16z_ai_ep",
                "a16z",
                "UC9cn0TuPq4dnbTY-CBsm8XA",
                "a16z",
                "Frontier AI Reasoning Systems",
                published_dt=now - timedelta(days=2),
                duration_seconds=3600,
                views=120_000,
                likes=5000,
                comments=300,
                description="00:00 Intro\n10:00 Reasoning",
            )
        )

        # Lenny's Podcast with extra_guests=["Lauren Tan"] and non-AI title -> kept ONLY via user extra_guests!
        pool_videos.append(
            _make_podcast_video(
                "lenny_lauren",
                "LennysPodcast",
                "UC6t1O76G0jYXOAoYCm153dA",
                "Lenny's Podcast",
                "How Lauren Tan Ships Products Fast",
                published_dt=now - timedelta(days=9),
                duration_seconds=3600,
                views=45_000,
                likes=1200,
                comments=90,
                description="00:00 Intro\n12:00 Execution",
                tags=["product", "leadership"],
            )
        )

        pool_doc = {
            "generated_at": now.isoformat(),
            "window_days": 14,
            "channels": starter_channels,
            "videos": pool_videos,
            "stats": {"channels_polled": len(starter_channels)},
        }

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo_root = root / "repo"
            _write_temp_prompts(repo_root)
            user_dir = root / "user"
            cache_dir = user_dir / "cache" / "transcripts"
            cache_dir.mkdir(parents=True, exist_ok=True)

            session = MagicMock()
            session.get.return_value = _make_http_resp(200, json_data=pool_doc)

            def _fake_fetch_transcript(vid: str, **kwargs):
                cdir = Path(kwargs["cache_dir"])
                payload = {
                    "video_id": vid,
                    "url": f"https://youtu.be/{vid}",
                    "title": f"Title {vid}",
                    "channel": "Test Channel",
                    "duration_seconds": 1800,
                    "chapters": [{"title": "Intro", "start_seconds": 0, "timestamp": "00:00"}],
                    "transcript": f"[00:00] Grounded transcript content for {vid}.",
                    "language": "en",
                    "source": "free",
                    "coverage": 0.98,
                    "cached": False,
                }
                (cdir / f"{vid}.json").write_text(json.dumps(payload), encoding="utf-8")
                return payload

            cfg = default_config()
            cfg["podcast"]["frequency"] = "biweekly"
            cfg["podcast"]["per_channel_cap"] = 3
            cfg["podcast"]["disabled_starter_handles"] = ["a16z"]
            cfg["podcast"]["extra_guests"] = ["Lauren Tan"]

            with contextlib.ExitStack() as stack:
                stack.enter_context(patch("builder_brief.feed_client.get_thread_session", return_value=session))
                stack.enter_context(patch("builder_brief.podcast_funnel.poll_channels_rss", side_effect=AssertionError("must not poll RSS")))
                stack.enter_context(patch("builder_brief.podcast_funnel.enrich_videos_metadata", side_effect=AssertionError("must not enrich metadata")))
                stack.enter_context(patch("builder_brief.youtube_transcript.fetch_watch_metadata", side_effect=AssertionError("must not touch watch pages")))
                stack.enter_context(
                    patch(
                        "builder_brief.feed_client.attach_step1_transcripts",
                        side_effect=AssertionError("Step 1 podcast shortlist must be metadata-only by default"),
                    )
                )
                stack.enter_context(
                    patch(
                        "builder_brief.podcast_funnel.fetch_transcript",
                        side_effect=AssertionError("Step 1 podcast shortlist must not fetch transcripts by default"),
                    )
                )
                payload = prepare_podcast_week_payload(
                    cfg,
                    user_dir=user_dir,
                    repo_root=repo_root,
                    feed_base_url="https://feeds.example.test/feeds",
                    paid_transcript_api_key="paid_quota_must_not_be_spent",
                    now=now,
                )

            self.assertEqual(session.get.call_count, 1)
            self.assertEqual(session.get.call_args.args[0], "https://feeds.example.test/feeds/feed-podcasts-pool.json")
            self.assertEqual(payload["kind"], "podcast-week")
            self.assertEqual(payload["mode"], "central_feed")
            self.assertEqual(payload["days"], 14)
            self.assertTrue(payload["stats"]["metadata_only"])
            self.assertEqual(payload["stats"]["transcripts_available"], 0)
            self.assertEqual(payload["stats"]["transcripts_unavailable"], 0)
            self.assertNotIn("transcript_hint", payload["stats"])
            self.assertIn("podcast-weekly", payload["prompts"])
            self.assertIn("translate", payload["prompts"])

            ep_ids = [ep["video_id"] for ep in payload["episodes"]]
            # a16z disabled -> gone
            self.assertNotIn("a16z_ai_ep", ep_ids)
            # Lauren Tan extra guest in 14d window -> kept
            self.assertIn("lenny_lauren", ep_ids)
            # AI Engineer capped at 3 (top 3: aie_talk_4, aie_talk_3, aie_talk_2)
            aie_ids = [eid for eid in ep_ids if eid.startswith("aie_talk_")]
            self.assertEqual(aie_ids, ["aie_talk_4", "aie_talk_3", "aie_talk_2"])

            # Raw creator analytics MUST be stripped from reader-facing episodes
            forbidden_keys = {
                "views",
                "likes",
                "comments",
                "score",
                "channel_baseline",
                "true_velocity",
                "samples",
                "rel_adj",
                "eng_bonus",
                "channel_weight",
                "guest_mult",
                "mature_count",
            }
            for ep in payload["episodes"]:
                for fk in forbidden_keys:
                    self.assertNotIn(fk, ep, f"Creator analytics key {fk!r} leaked into episode payload")
                self.assertIn("chapters", ep)
                self.assertEqual(ep["transcript_for_step1"], "")
                self.assertIn("transcript_budgeted", ep)
                self.assertFalse(ep["transcript_unavailable"])
                self.assertEqual(ep["transcript_error"], "")
                self.assertFalse(ep["transcript_cached"])

            # Explicit include_transcripts=True opt-in still attaches transcripts when requested programmatically
            session.get.return_value = _make_http_resp(200, json_data=pool_doc)
            with contextlib.ExitStack() as stack:
                stack.enter_context(patch("builder_brief.feed_client.get_thread_session", return_value=session))
                mock_tx = stack.enter_context(
                    patch("builder_brief.podcast_funnel.fetch_transcript", side_effect=_fake_fetch_transcript)
                )
                payload_with_tx = prepare_podcast_week_payload(
                    cfg,
                    user_dir=user_dir,
                    repo_root=repo_root,
                    feed_base_url="https://feeds.example.test/feeds",
                    include_transcripts=True,
                    now=now,
                )
            self.assertEqual(mock_tx.call_count, 4)
            self.assertFalse(payload_with_tx["stats"]["metadata_only"])
            for ep in payload_with_tx["episodes"]:
                self.assertIn("Grounded transcript content", ep["transcript_for_step1"])
                self.assertTrue(ep["transcript_cached"])

            # Verify days_override=7 excludes 9d/11d uploads from the same 14d pool (metadata-only)
            session.get.return_value = _make_http_resp(200, json_data=pool_doc)
            with patch("builder_brief.feed_client.get_thread_session", return_value=session):
                with patch(
                    "builder_brief.podcast_funnel.fetch_transcript",
                    side_effect=AssertionError("must not fetch transcripts"),
                ):
                    payload_7d = prepare_podcast_week_payload(
                        cfg,
                        user_dir=user_dir,
                        days_override=7,
                        repo_root=repo_root,
                        feed_base_url="https://feeds.example.test/feeds",
                        now=now,
                    )
            self.assertEqual(payload_7d["days"], 7)
            self.assertTrue(payload_7d["stats"]["metadata_only"])
            self.assertEqual(payload_7d["episodes"], [])

            # Verify custom_channels routes to local BYOK (poll_channels_rss + enrich_videos_metadata, metadata-only)
            cfg_byok = default_config()
            cfg_byok["podcast"]["custom_channels"] = [
                {
                    "handle": "CustomBuilderPod",
                    "channel_id": "UCCustomBuilder0001",
                    "name": "Custom Builder Pod",
                    "category": "podcast",
                    "weight": 1.5,
                }
            ]
            custom_video = _make_podcast_video(
                "custom_ep_1",
                "CustomBuilderPod",
                "UCCustomBuilder0001",
                "Custom Builder Pod",
                "Deep Kernel Tuning Episode",
                published_dt=now - timedelta(days=2),
                duration_seconds=3600,
                views=25_000,
            )
            fake_state = {"version": 1, "videos": {"custom_ep_1": custom_video}}
            fake_poll_stats = {"channels_polled": 1, "videos_count": 1, "videos": [custom_video]}
            with contextlib.ExitStack() as stack:
                stack.enter_context(patch("builder_brief.feed_client.resolve_channel_handle", return_value="UCResolvedMock00001"))
                mock_poll = stack.enter_context(patch("builder_brief.feed_client.poll_channels_rss", return_value=(fake_state, fake_poll_stats)))
                mock_enrich = stack.enter_context(patch("builder_brief.feed_client.enrich_videos_metadata", side_effect=lambda vids, **kw: vids))
                stack.enter_context(
                    patch(
                        "builder_brief.podcast_funnel.fetch_transcript",
                        side_effect=AssertionError("BYOK Step 1 must not fetch transcripts by default"),
                    )
                )
                payload_byok = prepare_podcast_week_payload(
                    cfg_byok,
                    user_dir=user_dir,
                    repo_root=repo_root,
                    youtube_api_key="yt_test_key",
                    now=now,
                )
            self.assertEqual(payload_byok["mode"], "byok")
            self.assertTrue(payload_byok["stats"]["metadata_only"])
            self.assertEqual(mock_poll.call_count, 1)
            self.assertEqual(mock_poll.call_args.kwargs["db_path"], user_dir / "state" / "podcast_radar.db")
            self.assertEqual(mock_enrich.call_count, 1)
            self.assertEqual([ep["video_id"] for ep in payload_byok["episodes"]], ["custom_ep_1"])
            self.assertNotIn("views", payload_byok["episodes"][0])
            self.assertNotIn("score", payload_byok["episodes"][0])

    def test_sync_readme_rosters_replaces_only_marker_blocks(self) -> None:
        from builder_brief.config import DEFAULT_X_LIST_ID, load_starter_sources
        from builder_brief.roster_sync import (
            README_FILENAMES,
            fetch_x_list_members,
            render_x_roster_markdown,
            render_youtube_roster_markdown,
            save_x_starter_roster,
            sync_readme_rosters,
        )

        # Verify fetch_x_list_members pagination and per-request header (SocialData)
        session = MagicMock()
        session.get.side_effect = [
            _make_http_resp(
                200,
                json_data={
                    "users": [
                        {"id_str": "1", "screen_name": "karpathy", "name": "Andrej Karpathy"},
                        {"id_str": "2", "screen_name": "swyx", "name": "swyx"},
                    ],
                    "has_next_page": True,
                    "next_cursor": "cursor_page_2",
                },
            ),
            _make_http_resp(
                200,
                json_data={
                    "users": [
                        {"id_str": "3", "screen_name": "simonw", "name": "Simon Willison"},
                    ],
                    "has_next_page": False,
                    "next_cursor": "",
                },
            ),
        ]

        with patch("builder_brief.roster_sync.get_thread_session", return_value=session):
            members = fetch_x_list_members(DEFAULT_X_LIST_ID, "test_x_api_key")

        self.assertEqual([m["handle"] for m in members], ["karpathy", "swyx", "simonw"])
        self.assertEqual(session.get.call_count, 2)
        self.assertEqual(
            session.get.call_args_list[0].kwargs["headers"],
            {"Authorization": "Bearer test_x_api_key", "Accept": "application/json"},
        )
        self.assertEqual(session.get.call_args_list[0].kwargs["params"], {})
        self.assertEqual(session.get.call_args_list[1].kwargs["params"], {"cursor": "cursor_page_2"})

        starter = load_starter_sources()
        x_md = render_x_roster_markdown(members, DEFAULT_X_LIST_ID)
        yt_md = render_youtube_roster_markdown(starter["youtube_channels"])
        self.assertEqual(
            x_md,
            "[Andrej Karpathy](https://x.com/karpathy) · [swyx](https://x.com/swyx) · [Simon Willison](https://x.com/simonw)",
        )
        self.assertNotIn("x.com/i/lists/", x_md)
        self.assertNotIn("Starter X List:", x_md)
        empty_x_md = render_x_roster_markdown([], DEFAULT_X_LIST_ID)
        self.assertNotIn("x.com/i/lists/", empty_x_md)
        self.assertIn("sync-roster", empty_x_md)
        self.assertIn("[Dwarkesh Patel](https://www.youtube.com/@dwarkeshpatel)", yt_md)
        self.assertIn("[LangChain](https://www.youtube.com/@LangChain)", yt_md)
        self.assertEqual(
            README_FILENAMES,
            ("README.md", "README.zh-CN.md", "README.zh-TW.md", "README.ja.md", "README.fr.md"),
        )

        en_template = (
            "# Awesome Builder Brief\n\nIntro top section.\n\n"
            "## X Builders\n<!-- ROSTER:X:START -->\nOLD_X_STUFF\n<!-- ROSTER:X:END -->\n\n"
            "Middle prose preserved.\n\n"
            "## YouTube Channels\n<!-- ROSTER:YT:START -->\nOLD_YT_STUFF\n<!-- ROSTER:YT:END -->\n\n"
            "Footer bottom section.\n"
        )
        zh_template = (
            "# 开发者精选简报\n\n顶部说明。\n\n"
            "<!-- ROSTER:X:START -->\n旧X列表\n<!-- ROSTER:X:END -->\n\n"
            "<!-- ROSTER:YT:START -->\n旧YT列表\n<!-- ROSTER:YT:END -->\n\n"
            "底部保留文字。\n"
        )

        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = Path(tmp)
            en_path = repo_dir / "README.md"
            zh_path = repo_dir / "README.zh-CN.md"
            tw_path = repo_dir / "README.zh-TW.md"
            ja_path = repo_dir / "README.ja.md"
            fr_path = repo_dir / "README.fr.md"
            en_path.write_text(en_template, encoding="utf-8")
            zh_path.write_text(zh_template, encoding="utf-8")
            tw_path.write_text(zh_template, encoding="utf-8")
            ja_path.write_text(zh_template, encoding="utf-8")
            fr_path.write_text(en_template, encoding="utf-8")

            updated = sync_readme_rosters(repo_dir, x_members=members)
            self.assertEqual(set(updated), {en_path, zh_path, tw_path, ja_path, fr_path})

            en_after = en_path.read_text(encoding="utf-8")
            zh_after = zh_path.read_text(encoding="utf-8")
            tw_after = tw_path.read_text(encoding="utf-8")
            ja_after = ja_path.read_text(encoding="utf-8")
            fr_after = fr_path.read_text(encoding="utf-8")

            for content in (en_after, zh_after, tw_after, ja_after, fr_after):
                self.assertNotIn("OLD_X_STUFF", content)
                self.assertNotIn("OLD_YT_STUFF", content)
                self.assertNotIn("旧X列表", content)
                self.assertNotIn("旧YT列表", content)
                self.assertNotIn("x.com/i/lists/", content)
                self.assertIn("[Andrej Karpathy](https://x.com/karpathy)", content)
                self.assertIn("[AI Engineer](https://www.youtube.com/@aiDotEngineer)", content)
                self.assertIn("<!-- ROSTER:X:START -->", content)
                self.assertIn("<!-- ROSTER:X:END -->", content)
                self.assertIn("<!-- ROSTER:YT:START -->", content)
                self.assertIn("<!-- ROSTER:YT:END -->", content)

            self.assertTrue(en_after.startswith("# Awesome Builder Brief\n\nIntro top section.\n\n"))
            self.assertIn("\nMiddle prose preserved.\n", en_after)
            self.assertTrue(en_after.endswith("\nFooter bottom section.\n"))
            self.assertTrue(zh_after.startswith("# 开发者精选简报\n\n顶部说明。\n\n"))
            self.assertTrue(zh_after.endswith("\n底部保留文字。\n"))

            # Verify x-starter-roster.json persistence fallback when x_members=None
            en_path.write_text(en_template, encoding="utf-8")
            save_x_starter_roster(repo_dir, members, DEFAULT_X_LIST_ID)
            updated_from_cache = sync_readme_rosters(repo_dir, x_members=None)
            self.assertIn(en_path, updated_from_cache)
            self.assertIn("[Simon Willison](https://x.com/simonw)", en_path.read_text(encoding="utf-8"))

    def test_build_central_feeds_end_to_end_offline(self) -> None:
        from builder_brief.config import DEFAULT_X_LIST_ID
        from builder_brief.feed_client import build_central_feeds

        now = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prev_dir = root / "prev"
            prev_dir.mkdir()
            out_dir = root / "out"

            # Build an isolated starter-sources fixture with 6 blank channel IDs to exercise resolution + caching
            real_starter = json.loads(
                (Path(__file__).resolve().parents[1] / "config" / "starter-sources.json").read_text(encoding="utf-8")
            )
            blank_handles = {"AndrejKarpathy", "pragmaticengineer", "SemiAnalysis", "lexfridman", "RyanLPeterman", "LangChain"}
            for ch in real_starter.get("youtube_channels") or []:
                if ch.get("handle") in blank_handles:
                    ch["channel_id"] = ""
            repo_fixture = root / "repo_fixture"
            (repo_fixture / "config").mkdir(parents=True, exist_ok=True)
            (repo_fixture / "config" / "starter-sources.json").write_text(json.dumps(real_starter), encoding="utf-8")

            # Seed previous weekly X feed with 1 expired (>7d) and 1 fresh (<7d) item
            prev_weekly = {
                "generated_at": (now - timedelta(days=1)).isoformat(),
                "items": [
                    _make_x_row("old_exp", "old_author", created_dt=now - timedelta(days=9), heat_score=9999),
                    _make_x_row("prev_keep", "prev_author", created_dt=now - timedelta(days=2), heat_score=300),
                ],
            }
            (prev_dir / "feed-x-weekly.json").write_text(json.dumps(prev_weekly), encoding="utf-8")

            # Seed previous podcast state with 1 >14d history video + 1 recent 3d video
            hist_video = _make_podcast_video(
                "hist_v1",
                "dwarkeshpatel",
                "UCXl4i9dYBrFOabk0xGmbkRA",
                "Dwarkesh Patel",
                "Mature Historical Episode",
                published_dt=now - timedelta(days=25),
                duration_seconds=3600,
                views=100_000,
                samples=[{"ts": (now - timedelta(days=25)).isoformat().replace("+00:00", "Z"), "views": 100_000}],
            )
            recent_video = _make_podcast_video(
                "recent_v1",
                "dwarkeshpatel",
                "UCXl4i9dYBrFOabk0xGmbkRA",
                "Dwarkesh Patel",
                "Recent Frontier Episode",
                published_dt=now - timedelta(days=3),
                duration_seconds=0,
                views=40_000,
                samples=[{"ts": (now - timedelta(days=3)).isoformat().replace("+00:00", "Z"), "views": 40_000}],
            )
            state_override = {
                "version": 1,
                "videos": {
                    "hist_v1": hist_video,
                    "recent_v1": recent_video,
                },
            }
            state_in_file = root / "state_in.json"
            state_in_file.write_text(json.dumps(state_override), encoding="utf-8")

            daily_x_rows = [_make_x_row("new_1", "karpathy", created_dt=now - timedelta(hours=2), heat_score=750)]
            daily_x_stats = {"backend": "socialdata", "list_id": DEFAULT_X_LIST_ID, "window_hours": 24, "builders": 1}

            def _fake_poll(channels, *, state=None, **kwargs):
                videos = dict((state or {}).get("videos") or {})
                skipped = [ch.get("handle", "") for ch in channels if not str(ch.get("channel_id") or "").strip()]
                return {"version": 1, "updated_at": now.isoformat(), "videos": videos}, {
                    "channels_total": len(channels),
                    "channels_polled": len(channels) - len(skipped),
                    "channels_skipped_no_id": len(skipped),
                    "skipped_handles": skipped,
                    "videos_count": len(videos),
                    "videos": list(videos.values()),
                }

            def _fake_enrich(videos, *, api_key="", **kwargs):
                enriched = []
                for v in videos:
                    copy_v = dict(v)
                    copy_v["duration_seconds"] = 4200
                    copy_v["likes"] = 2500
                    copy_v["comments"] = 200
                    enriched.append(copy_v)
                return enriched

            def _fake_resolve(handle: str) -> str | None:
                clean = handle.lstrip("@")
                if clean.lower() == "langchain":
                    return None
                return f"UC_RESOLVED_{clean}"

            _ok_blog_stats = {"blogs_polled": 14, "blogs_succeeded": 14, "blogs_failed_count": 0, "failed_blogs": []}
            def _fake_gh_hn(*, since="daily", include_hn=True, **kwargs):
                gh_obj = {
                    "since": since,
                    "url": f"https://github.com/trending?since={since}",
                    "repos": [{"repo": f"org/{since}-repo", "url": f"https://github.com/org/{since}-repo", "prev_date": None}],
                    "fresh_repos": [{"repo": f"org/{since}-repo", "url": f"https://github.com/org/{since}-repo", "prev_date": None}],
                    "recurring_repos": [],
                    "raw_count": 1,
                }
                hn_obj = {
                    "items": [{"id": "1", "title": "HN Story", "url": "https://example.com/hn", "hn_url": "https://news.ycombinator.com/item?id=1"}] if include_hn else [],
                    "raw_count": 1 if include_hn else 0,
                    "window_hours": 36,
                    "limit": 8,
                }
                return {"since": since, "github": gh_obj, "hacker_news": hn_obj, "fetched_at": now.isoformat()}, {"gh_error": "", "hn_error": ""}

            with contextlib.ExitStack() as stack:
                stack.enter_context(patch("builder_brief.feed_client.fetch_x_list", return_value=(daily_x_rows, daily_x_stats)))
                mock_resolve = stack.enter_context(patch("builder_brief.podcast_funnel.resolve_channel_handle", side_effect=_fake_resolve))
                mock_poll_fn = stack.enter_context(patch("builder_brief.feed_client.poll_channels_rss", side_effect=_fake_poll))
                mock_enrich = stack.enter_context(patch("builder_brief.feed_client.enrich_videos_metadata", side_effect=_fake_enrich))
                stack.enter_context(patch("builder_brief.feed_client.poll_blogs_live", return_value=([], _ok_blog_stats)))
                stack.enter_context(patch("builder_brief.feed_client.poll_gh_hn_live", side_effect=_fake_gh_hn))
                summary = build_central_feeds(
                    out_dir,
                    x_api_key="x_key",
                    x_list_id=DEFAULT_X_LIST_ID,
                    youtube_api_key="yt_key",
                    prev_feeds_dir=prev_dir,
                    state_in=state_in_file,
                    now=now,
                    repo_root=repo_fixture,
                )

            # 6 blank starter channels -> 5 resolved via resolve_channel_handle, 1 unresolvable (LangChain) surfaced
            self.assertEqual(mock_resolve.call_count, 6)
            self.assertEqual(summary["channels_skipped_no_id"], 1)
            self.assertEqual(summary["skipped_handles"], ["LangChain"])
            polled_channels = mock_poll_fn.call_args.args[0]
            by_handle = {ch["handle"]: ch["channel_id"] for ch in polled_channels}
            self.assertEqual(by_handle["AndrejKarpathy"], "UC_RESOLVED_AndrejKarpathy")
            self.assertEqual(by_handle["LangChain"], "")

            self.assertEqual(summary["x_daily_count"], 1)
            self.assertEqual(summary["x_weekly_count"], 2)

            feed_x = json.loads((out_dir / "feed-x.json").read_text(encoding="utf-8"))
            feed_x_weekly = json.loads((out_dir / "feed-x-weekly.json").read_text(encoding="utf-8"))
            feed_p_state = json.loads((out_dir / "feed-podcast-state.json").read_text(encoding="utf-8"))
            feed_p_pool = json.loads((out_dir / "feed-podcasts-pool.json").read_text(encoding="utf-8"))

            self.assertEqual(feed_p_state["channels"]["andrejkarpathy"], "UC_RESOLVED_AndrejKarpathy")
            # Second run pointing prev_feeds_dir at out_dir reuses cached channel IDs without re-resolving them
            out_dir_2 = root / "out_2"
            with contextlib.ExitStack() as stack:
                stack.enter_context(patch("builder_brief.feed_client.fetch_x_list", return_value=(daily_x_rows, daily_x_stats)))
                mock_resolve_2 = stack.enter_context(patch("builder_brief.podcast_funnel.resolve_channel_handle", return_value=None))
                stack.enter_context(patch("builder_brief.feed_client.poll_channels_rss", side_effect=_fake_poll))
                stack.enter_context(patch("builder_brief.feed_client.enrich_videos_metadata", side_effect=_fake_enrich))
                stack.enter_context(patch("builder_brief.feed_client.poll_blogs_live", return_value=([], _ok_blog_stats)))
                stack.enter_context(patch("builder_brief.feed_client.poll_gh_hn_live", side_effect=_fake_gh_hn))
                summary_2 = build_central_feeds(
                    out_dir_2,
                    x_api_key="x_key",
                    x_list_id=DEFAULT_X_LIST_ID,
                    youtube_api_key="yt_key",
                    prev_feeds_dir=out_dir,
                    now=now,
                    repo_root=repo_fixture,
                )
            # Only the still-missing LangChain handle was attempted on run 2; all 5 cached IDs were reused
            self.assertEqual(mock_resolve_2.call_count, 1)
            self.assertEqual(mock_resolve_2.call_args.args[0], "LangChain")
            self.assertEqual(summary_2["channels_skipped_no_id"], 1)

            self.assertEqual([it["id"] for it in feed_x["items"]], ["new_1"])
            self.assertEqual([it["id"] for it in feed_x_weekly["items"]], ["new_1", "prev_keep"])
            self.assertIn("hist_v1", feed_p_state["videos"])
            self.assertIn("recent_v1", feed_p_state["videos"])

            # Only 14-day candidate sent to enrich_videos_metadata (not >14d hist_v1)
            self.assertEqual([v["video_id"] for v in mock_enrich.call_args.args[0]], ["recent_v1"])

            # Pool retains both enriched 14d candidate AND older history video for baseline calculation, with ZERO transcripts
            self.assertEqual(feed_p_pool["window_days"], 14)
            pool_by_id = {v["video_id"]: v for v in feed_p_pool["videos"]}
            self.assertEqual(set(pool_by_id.keys()), {"hist_v1", "recent_v1"})
            self.assertEqual(pool_by_id["recent_v1"]["duration_seconds"], 4200)
            self.assertNotIn("transcript", pool_by_id["recent_v1"])
            self.assertNotIn("videos", feed_p_pool["stats"])
            self.assertIn("channel_baselines", feed_p_pool)

            # Also verify prev_feeds_base_url treats HTTP 404 cleanly as initial empty state
            out_dir_404 = root / "out_404"
            session_404 = MagicMock()
            session_404.get.return_value = _make_http_resp(404, text="Not Found")
            with contextlib.ExitStack() as stack:
                stack.enter_context(patch("builder_brief.feed_client.get_thread_session", return_value=session_404))
                stack.enter_context(patch("builder_brief.feed_client.fetch_x_list", return_value=(daily_x_rows, daily_x_stats)))
                stack.enter_context(patch("builder_brief.podcast_funnel.resolve_channel_handle", side_effect=_fake_resolve))
                stack.enter_context(patch("builder_brief.feed_client.poll_channels_rss", side_effect=_fake_poll))
                stack.enter_context(patch("builder_brief.feed_client.enrich_videos_metadata", side_effect=_fake_enrich))
                stack.enter_context(patch("builder_brief.feed_client.poll_blogs_live", return_value=([], _ok_blog_stats)))
                stack.enter_context(patch("builder_brief.feed_client.poll_gh_hn_live", side_effect=_fake_gh_hn))
                summary_404 = build_central_feeds(
                    out_dir_404,
                    x_api_key="x_key",
                    x_list_id=DEFAULT_X_LIST_ID,
                    youtube_api_key="yt_key",
                    prev_feeds_base_url="https://feeds.example.test/feeds",
                    now=now,
                    repo_root=repo_fixture,
                )
            self.assertEqual(summary_404["x_weekly_count"], 1)
            self.assertEqual(session_404.get.call_count, 4)

    def test_byok_podcast_resolves_channel_ids_and_persists_enriched_metadata_in_sqlite(self) -> None:
        import sqlite3

        from builder_brief.config import default_config
        from builder_brief.feed_client import prepare_podcast_week_payload
        from builder_brief.podcast_funnel import load_podcast_state

        now = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)
        pub_iso = (now - timedelta(days=2)).isoformat().replace("+00:00", "Z")

        def _make_rss_xml(channel_id: str, channel_name: str, video_id: str, title: str, views: int) -> str:
            return (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" '
                'xmlns:media="http://search.yahoo.com/mrss/" '
                'xmlns="http://www.w3.org/2005/Atom">'
                f"<title>{channel_name}</title>"
                "<entry>"
                f"<yt:videoId>{video_id}</yt:videoId>"
                f"<yt:channelId>{channel_id}</yt:channelId>"
                f"<title>{title}</title>"
                f'<link rel="alternate" href="https://www.youtube.com/watch?v={video_id}"/>'
                f"<author><name>{channel_name}</name></author>"
                f"<published>{pub_iso}</published>"
                "<media:group>"
                "<media:description>Short RSS snippet</media:description>"
                f'<media:community><media:statistics views="{views}"/></media:community>'
                "</media:group>"
                "</entry>"
                "</feed>"
            )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo_root = root / "repo"
            _write_temp_prompts(repo_root)
            (repo_root / "config").mkdir(parents=True, exist_ok=True)
            (repo_root / "config" / "starter-sources.json").write_text(
                json.dumps(
                    {
                        "version": 1,
                        "x": {"list_id": "2122626655709729074"},
                        "youtube_channels": [
                            {
                                "handle": "AndrejKarpathy",
                                "channel_id": "",
                                "name": "Andrej Karpathy",
                                "category": "talk",
                                "weight": 1.3,
                            }
                        ],
                        "guest_watchlist": ["Andrej Karpathy"],
                    }
                ),
                encoding="utf-8",
            )
            user_dir = root / "user"

            rss_session_1 = MagicMock()
            rss_session_1.get.return_value = _make_http_resp(
                200,
                text=_make_rss_xml(
                    "UCXUPKJO5MZQN11PqgIvyuvQ",
                    "Andrej Karpathy",
                    "vid_karpathy_01",
                    "Deep Dive into LLM Training",
                    30_000,
                ),
            )
            watch_meta = {
                "title": "Deep Dive into LLM Training",
                "channel": "Andrej Karpathy",
                "duration_seconds": 2700,
                "description": "00:00 Intro\n15:00 Pretraining\n35:00 Post-training",
                "view_count": 31_000,
                "like_count": 1900,
                "chapters": [
                    {"title": "Intro", "start_seconds": 0, "timestamp": "00:00"},
                    {"title": "Pretraining", "start_seconds": 900, "timestamp": "15:00"},
                    {"title": "Post-training", "start_seconds": 2100, "timestamp": "35:00"},
                ],
                "throttled": False,
            }

            def _fake_fetch_transcript(vid: str, **kwargs):
                cdir = Path(kwargs["cache_dir"])
                payload = {
                    "video_id": vid,
                    "url": f"https://youtu.be/{vid}",
                    "title": "Deep Dive into LLM Training",
                    "channel": "Andrej Karpathy",
                    "duration_seconds": 2700,
                    "chapters": watch_meta["chapters"],
                    "transcript": "[00:00] Welcome to the LLM deep dive.",
                    "language": "en",
                    "source": "free",
                    "coverage": 0.99,
                    "cached": False,
                }
                (cdir / f"{vid}.json").write_text(json.dumps(payload), encoding="utf-8")
                return payload

            cfg = default_config()
            cfg["podcast"]["mode"] = "byok"

            with contextlib.ExitStack() as stack:
                mock_resolve = stack.enter_context(patch("builder_brief.podcast_funnel.resolve_channel_handle", return_value="UCXUPKJO5MZQN11PqgIvyuvQ"))
                stack.enter_context(patch("builder_brief.podcast_funnel.get_thread_session", return_value=rss_session_1))
                mock_watch = stack.enter_context(patch("builder_brief.podcast_funnel.fetch_watch_metadata", return_value=watch_meta))
                stack.enter_context(
                    patch(
                        "builder_brief.podcast_funnel.fetch_transcript",
                        side_effect=AssertionError("Step 1 BYOK must not fetch transcripts"),
                    )
                )
                payload_1 = prepare_podcast_week_payload(
                    cfg,
                    user_dir=user_dir,
                    repo_root=repo_root,
                    youtube_api_key="",
                    now=now,
                )

            self.assertEqual(mock_resolve.call_count, 1)
            self.assertEqual(mock_watch.call_count, 1)
            self.assertEqual([ep["video_id"] for ep in payload_1["episodes"]], ["vid_karpathy_01"])
            self.assertEqual(payload_1["episodes"][0]["duration_seconds"], 2700)

            db_path = user_dir / "state" / "podcast_radar.db"
            self.assertTrue(db_path.is_file())
            conn = sqlite3.connect(str(db_path))
            try:
                vid_row = conn.execute(
                    "SELECT duration_seconds, likes, description, chapters_json FROM videos WHERE video_id = ?",
                    ("vid_karpathy_01",),
                ).fetchone()
                ch_row = conn.execute(
                    "SELECT channel_id FROM channels WHERE handle_key = ?",
                    ("andrejkarpathy",),
                ).fetchone()
            finally:
                conn.close()

            self.assertIsNotNone(vid_row)
            self.assertEqual(vid_row[0], 2700)
            self.assertEqual(vid_row[1], 1900)
            self.assertIn("15:00 Pretraining", vid_row[2])
            self.assertEqual(len(json.loads(vid_row[3])), 3)
            self.assertEqual(ch_row, ("UCXUPKJO5MZQN11PqgIvyuvQ",))

            # Run 2 (1 hour later, 0-key BYOK): reuses cached channel_id AND skips watch-page scraping!
            now_2 = now + timedelta(hours=1)
            rss_session_2 = MagicMock()
            rss_session_2.get.return_value = _make_http_resp(
                200,
                text=_make_rss_xml(
                    "UCXUPKJO5MZQN11PqgIvyuvQ",
                    "Andrej Karpathy",
                    "vid_karpathy_01",
                    "Deep Dive into LLM Training",
                    45_000,
                ),
            )
            with contextlib.ExitStack() as stack:
                mock_resolve_2 = stack.enter_context(
                    patch("builder_brief.podcast_funnel.resolve_channel_handle", side_effect=AssertionError("must reuse cached channel_id"))
                )
                stack.enter_context(patch("builder_brief.podcast_funnel.get_thread_session", return_value=rss_session_2))
                mock_watch_2 = stack.enter_context(
                    patch("builder_brief.podcast_funnel.fetch_watch_metadata", side_effect=AssertionError("must not re-scrape enriched video"))
                )
                stack.enter_context(
                    patch(
                        "builder_brief.podcast_funnel.fetch_transcript",
                        side_effect=AssertionError("Step 1 BYOK run 2 must not fetch transcripts"),
                    )
                )
                payload_2 = prepare_podcast_week_payload(
                    cfg,
                    user_dir=user_dir,
                    repo_root=repo_root,
                    youtube_api_key="",
                    now=now_2,
                )

            self.assertEqual(mock_resolve_2.call_count, 0)
            self.assertEqual(mock_watch_2.call_count, 0)
            self.assertEqual([ep["video_id"] for ep in payload_2["episodes"]], ["vid_karpathy_01"])

            persisted = load_podcast_state(db_path=db_path)
            self.assertEqual(persisted["channels"]["andrejkarpathy"], "UCXUPKJO5MZQN11PqgIvyuvQ")
            self.assertEqual(persisted["videos"]["vid_karpathy_01"]["duration_seconds"], 2700)
            self.assertEqual(len(persisted["videos"]["vid_karpathy_01"]["samples"]), 2)

    def test_extract_channels_treats_none_channel_id_as_blank(self) -> None:
        from builder_brief.feed_client import _extract_cached_channel_ids
        from builder_brief.podcast_funnel import _extract_channels_map

        raw_channels = {
            "@noneDict": {"channel_id": None},
            "@noneScalar": None,
            "@validDict": {"channel_id": "UCvalidChannelId123456"},
        }
        self.assertEqual(
            _extract_cached_channel_ids({"channels": raw_channels}),
            {"validdict": "UCvalidChannelId123456"},
        )
        self.assertEqual(
            _extract_channels_map(raw_channels),
            {"validdict": "UCvalidChannelId123456"},
        )

    def test_fetch_x_list_members_redacts_boundary_straddling_secret_in_http_error(self) -> None:
        from builder_brief.config import DEFAULT_X_LIST_ID
        from builder_brief.roster_sync import fetch_x_list_members

        tok = "sk-" + "roster_boundary_token_123456"
        err_sess = MagicMock()
        err_sess.get.return_value = _make_http_resp(401, text=("X" * 231) + " " + tok + " trailing")
        with patch("builder_brief.roster_sync.get_thread_session", return_value=err_sess):
            with self.assertRaises(RuntimeError) as ctx:
                fetch_x_list_members(DEFAULT_X_LIST_ID, "test_x_api_key")
        msg = str(ctx.exception)
        self.assertNotIn(tok, msg)
        self.assertNotIn("sk-roste", msg)
        self.assertIn("***", msg)

    def test_build_central_feeds_decouples_x_failure_from_youtube_pool(self) -> None:
        from builder_brief.config import DEFAULT_X_LIST_ID
        from builder_brief.feed_client import build_central_feeds

        now = datetime(2026, 12, 21, 12, 0, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prev_dir = root / "prev"
            prev_dir.mkdir()
            out_dir = root / "out"

            prev_x = {
                "generated_at": (now - timedelta(days=1)).isoformat(),
                "list_id": DEFAULT_X_LIST_ID,
                "window_hours": 24,
                "items": [_make_x_row("prev_x_1", "alice", created_dt=now - timedelta(days=1), heat_score=400)],
                "stats": {"backend": "socialdata"},
            }
            prev_weekly = {
                "generated_at": (now - timedelta(days=1)).isoformat(),
                "items": [
                    _make_x_row("old_x_9d", "stale", created_dt=now - timedelta(days=9), heat_score=9999),
                    _make_x_row("keep_x_2d", "bob", created_dt=now - timedelta(days=2), heat_score=500),
                ],
            }
            (prev_dir / "feed-x.json").write_text(json.dumps(prev_x), encoding="utf-8")
            (prev_dir / "feed-x-weekly.json").write_text(json.dumps(prev_weekly), encoding="utf-8")

            recent_video = _make_podcast_video(
                "yt_fresh_1",
                "dwarkeshpatel",
                "UCXl4i9dYBrFOabk0xGmbkRA",
                "Dwarkesh Patel",
                "Fresh Episode During X Outage",
                published_dt=now - timedelta(days=1),
                duration_seconds=3600,
                views=50_000,
            )

            def _fake_poll(channels, *, state=None, **kwargs):
                return (
                    {"version": 1, "updated_at": now.isoformat(), "videos": {"yt_fresh_1": recent_video}},
                    {"channels_total": len(channels), "channels_polled": len(channels), "channels_skipped_no_id": 0, "skipped_handles": []},
                )

            secret_x_key = "tw_secret_410_key_99999"
            with contextlib.ExitStack() as stack:
                stack.enter_context(
                    patch(
                        "builder_brief.feed_client.fetch_x_list",
                        side_effect=RuntimeError(f"socialdata HTTP 503: Unavailable {secret_x_key} (set SOCIALDATA_API_KEY or X_BEARER_TOKEN)"),
                    )
                )
                stack.enter_context(patch("builder_brief.podcast_funnel.resolve_channel_handle", return_value="UCresolved"))
                stack.enter_context(patch("builder_brief.feed_client.poll_channels_rss", side_effect=_fake_poll))
                stack.enter_context(patch("builder_brief.feed_client.enrich_videos_metadata", side_effect=lambda vids, **kw: vids))
                stack.enter_context(
                    patch(
                        "builder_brief.feed_client.poll_blogs_live",
                        return_value=([], {"blogs_polled": 14, "blogs_succeeded": 14, "blogs_failed_count": 0, "failed_blogs": []}),
                    )
                )
                stack.enter_context(
                    patch(
                        "builder_brief.feed_client.poll_gh_hn_live",
                        return_value=(
                            {"since": "daily", "github": {"repos": [{"repo": "a/b", "url": "https://github.com/a/b"}]}, "hacker_news": {"items": [{"id": "1"}]}},
                            {"gh_error": "", "hn_error": ""},
                        ),
                    )
                )
                summary = build_central_feeds(
                    out_dir,
                    x_api_key=secret_x_key,
                    x_list_id=DEFAULT_X_LIST_ID,
                    prev_feeds_dir=prev_dir,
                    allow_partial_x=True,
                    now=now,
                )

            self.assertEqual(summary["x_status"], "error")
            self.assertEqual(summary["youtube_status"], "ok")
            self.assertNotIn(secret_x_key, summary["x_error"])
            self.assertIn("503", summary["x_error"])
            self.assertEqual(summary["podcast_pool_count"], 1)

            saved_x = json.loads((out_dir / "feed-x.json").read_text(encoding="utf-8"))
            self.assertEqual([it["id"] for it in saved_x["items"]], ["prev_x_1"])

            saved_weekly = json.loads((out_dir / "feed-x-weekly.json").read_text(encoding="utf-8"))
            self.assertEqual([it["id"] for it in saved_weekly["items"]], ["keep_x_2d"])

            saved_pool = json.loads((out_dir / "feed-podcasts-pool.json").read_text(encoding="utf-8"))
            self.assertEqual([v["video_id"] for v in saved_pool["videos"]], ["yt_fresh_1"])
            self.assertTrue((out_dir / "feed-podcast-state.json").is_file())

    def test_fetch_x_list_members_supports_socialdata_and_x_api_v2(self) -> None:
        from builder_brief.config import DEFAULT_X_LIST_ID
        from builder_brief.roster_sync import fetch_x_list_members

        # SocialData pagination
        sd_sess = MagicMock()
        sd_sess.get.side_effect = [
            _make_http_resp(
                200,
                json_data={
                    "users": [
                        {"id_str": "1", "screen_name": "karpathy", "name": "Andrej Karpathy", "description": "AI", "followers_count": 1000},
                    ],
                    "next_cursor": "sd_m2",
                },
            ),
            _make_http_resp(
                200,
                json_data={
                    "users": [
                        {"id_str": "1", "screen_name": "karpathy", "name": "Andrej Karpathy", "description": "AI", "followers_count": 1000},
                        {"id_str": "2", "screen_name": "simonw", "name": "Simon Willison", "description": "Tools", "followers_count": 500},
                    ],
                    "next_cursor": "",
                },
            ),
        ]
        with patch("builder_brief.roster_sync.get_thread_session", return_value=sd_sess):
            sd_members = fetch_x_list_members(DEFAULT_X_LIST_ID, "sd_key", provider="socialdata")

        self.assertEqual([m["handle"] for m in sd_members], ["karpathy", "simonw"])
        self.assertEqual(sd_members[0]["followers"], 1000)
        self.assertEqual(sd_members[0]["description"], "AI")
        self.assertEqual(sd_sess.get.call_args_list[0].kwargs["headers"]["Authorization"], "Bearer sd_key")
        self.assertTrue(sd_sess.get.call_args_list[0].args[0].endswith(f"/twitter/list/{DEFAULT_X_LIST_ID}/members"))

        # Official X API v2 pagination
        v2_sess = MagicMock()
        v2_sess.get.side_effect = [
            _make_http_resp(
                200,
                json_data={
                    "data": [
                        {"id": "10", "username": "swyx", "name": "swyx", "description": "Latent Space", "public_metrics": {"followers_count": 2000}},
                    ],
                    "meta": {"next_token": "tok_2"},
                },
            ),
            _make_http_resp(
                200,
                json_data={
                    "data": [
                        {"id": "11", "username": "hamel", "name": "Hamel", "description": "Evals", "public_metrics": {"followers_count": 800}},
                    ],
                    "meta": {},
                },
            ),
        ]
        with patch("builder_brief.roster_sync.get_thread_session", return_value=v2_sess):
            v2_members = fetch_x_list_members(DEFAULT_X_LIST_ID, "xv2_tok", provider="x_api_v2")

        self.assertEqual([m["handle"] for m in v2_members], ["swyx", "hamel"])
        self.assertEqual(v2_members[0]["followers"], 2000)
        self.assertEqual(v2_members[0]["description"], "Latent Space")
        self.assertEqual(v2_sess.get.call_args_list[0].kwargs["headers"]["Authorization"], "Bearer xv2_tok")
        self.assertTrue(v2_sess.get.call_args_list[0].args[0].endswith(f"/2/lists/{DEFAULT_X_LIST_ID}/members"))
        self.assertEqual(v2_sess.get.call_args_list[1].kwargs["params"]["pagination_token"], "tok_2")

    def test_allow_partial_x_isolates_invalid_provider_and_weekly_merge_strips_article_id(self) -> None:
        from builder_brief.config import DEFAULT_X_LIST_ID
        from builder_brief.feed_client import build_central_feeds, merge_weekly_x_feed

        now = datetime(2026, 12, 21, 12, 0, 0, tzinfo=timezone.utc)

        # 1. merge_weekly_x_feed strips transient _article_id
        row_with_transient = _make_x_row("x_art_1", "alice", created_dt=now - timedelta(hours=2), heat_score=600)
        row_with_transient["_article_id"] = "998877"
        merged_doc = merge_weekly_x_feed(None, [row_with_transient], now=now)
        merged_items = merged_doc["items"]
        self.assertEqual(len(merged_items), 1)
        self.assertNotIn("_article_id", merged_items[0])

        # 2. Invalid X_API_PROVIDER under --allow-partial-x still publishes YouTube podcast pool cleanly
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "out"
            recent_video = _make_podcast_video(
                "yt_ok_during_bad_provider",
                "dwarkeshpatel",
                "UCXl4i9dYBrFOabk0xGmbkRA",
                "Dwarkesh Patel",
                "Episode Published Despite Bad X_API_PROVIDER",
                published_dt=now - timedelta(days=1),
                duration_seconds=3600,
                views=50_000,
            )

            def _fake_poll(channels, *, state=None, **kwargs):
                return (
                    {"version": 1, "updated_at": now.isoformat(), "videos": {"yt_ok_during_bad_provider": recent_video}},
                    {"channels_total": len(channels), "channels_polled": len(channels), "channels_skipped_no_id": 0, "skipped_handles": []},
                )

            with patch("builder_brief.podcast_funnel.resolve_channel_handle", return_value="UCresolved"), patch(
                "builder_brief.feed_client.poll_channels_rss", side_effect=_fake_poll
            ), patch("builder_brief.feed_client.enrich_videos_metadata", side_effect=lambda vids, **kw: vids), patch(
                "builder_brief.feed_client.poll_blogs_live",
                return_value=([], {"blogs_polled": 14, "blogs_succeeded": 14, "blogs_failed_count": 0, "failed_blogs": []}),
            ), patch(
                "builder_brief.feed_client.poll_gh_hn_live",
                return_value=(
                    {"since": "daily", "github": {"repos": [{"repo": "a/b", "url": "https://github.com/a/b"}]}, "hacker_news": {"items": [{"id": "1"}]}},
                    {"gh_error": "", "hn_error": ""},
                ),
            ):
                summary = build_central_feeds(
                    out_dir,
                    x_api_key="",
                    x_list_id=DEFAULT_X_LIST_ID,
                    x_provider="typo_provider_name",
                    allow_partial_x=True,
                    now=now,
                )

            self.assertEqual(summary["x_status"], "error")
            self.assertIn("Unsupported X_API_PROVIDER", summary["x_error"])
            self.assertTrue((out_dir / "feed-podcasts-pool.json").is_file())
            pool = json.loads((out_dir / "feed-podcasts-pool.json").read_text(encoding="utf-8"))
            self.assertEqual(len(pool["videos"]), 1)

    def test_prepare_podcast_week_emits_transcript_hint_only_when_unconfigured_unavailable(self) -> None:
        import os
        from builder_brief.config import default_config, load_starter_sources
        from builder_brief.feed_client import prepare_podcast_week_payload
        from builder_brief.youtube_transcript import TranscriptError

        now = datetime(2026, 12, 21, 12, 0, 0, tzinfo=timezone.utc)
        starter = load_starter_sources()
        ep = _make_podcast_video(
            "hint_ep_001",
            "dwarkeshpatel",
            "UCXl4i9dYBrFOabk0xGmbkRA",
            "Dwarkesh Patel",
            "Frontier Scaling Podcast",
            published_dt=now - timedelta(days=1),
            duration_seconds=3600,
            views=120_000,
        )
        pool_doc = {
            "generated_at": now.isoformat(),
            "window_days": 14,
            "channels": starter["youtube_channels"],
            "videos": [ep],
            "stats": {"channels_polled": 1},
        }

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo_root = root / "repo"
            _write_temp_prompts(repo_root)
            u_dir = root / "user"
            cfg = default_config()

            # 0. Default metadata-only mode skips transcript fetching completely and emits no transcript_hint
            sess = MagicMock()
            sess.get.return_value = _make_http_resp(200, json_data=pool_doc)
            with patch.dict(os.environ, {}, clear=True), patch(
                "builder_brief.feed_client.get_thread_session", return_value=sess
            ), patch(
                "builder_brief.podcast_funnel.fetch_transcript",
                side_effect=AssertionError("default Step 1 must not fetch transcripts"),
            ):
                p_meta = prepare_podcast_week_payload(
                    cfg,
                    user_dir=u_dir,
                    repo_root=repo_root,
                    feed_base_url="https://feeds.example.test/feeds",
                    now=now,
                )
            self.assertTrue(p_meta["stats"]["metadata_only"])
            self.assertEqual(p_meta["stats"]["transcripts_unavailable"], 0)
            self.assertNotIn("transcript_hint", p_meta["stats"])

            # 1. Opt-in include_transcripts=True + unavailable + no proxy/paid key -> emits transcript_hint
            sess.get.return_value = _make_http_resp(200, json_data=pool_doc)
            with patch.dict(os.environ, {}, clear=True), patch(
                "builder_brief.feed_client.get_thread_session", return_value=sess
            ), patch(
                "builder_brief.podcast_funnel.fetch_transcript",
                side_effect=TranscriptError("YouTube blocked IP"),
            ):
                p_hint = prepare_podcast_week_payload(
                    cfg,
                    user_dir=u_dir,
                    repo_root=repo_root,
                    feed_base_url="https://feeds.example.test/feeds",
                    include_transcripts=True,
                    now=now,
                )
            self.assertEqual(p_hint["stats"]["transcripts_unavailable"], 1)
            self.assertIn("HTTPS_PROXY", p_hint["stats"].get("transcript_hint", ""))

            # 2. Same opt-in failure with paid_api_key configured -> omits transcript_hint
            sess.get.return_value = _make_http_resp(200, json_data=pool_doc)
            with patch.dict(os.environ, {}, clear=True), patch(
                "builder_brief.feed_client.get_thread_session", return_value=sess
            ), patch(
                "builder_brief.podcast_funnel.fetch_transcript",
                side_effect=TranscriptError("paid timeout"),
            ):
                p_paid = prepare_podcast_week_payload(
                    cfg,
                    user_dir=u_dir,
                    repo_root=repo_root,
                    feed_base_url="https://feeds.example.test/feeds",
                    paid_transcript_api_key="paid_key_123",
                    include_transcripts=True,
                    now=now,
                )
            self.assertNotIn("transcript_hint", p_paid["stats"])

    def test_build_central_feeds_builds_feed_blogs_with_partial_and_total_failure_resilience(self) -> None:
        from builder_brief.config import DEFAULT_X_LIST_ID
        from builder_brief.feed_client import build_central_feeds

        now = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc)
        fresh_post = {
            "blog_id": "borischerny",
            "blog_name": "Boris Cherny",
            "category": "builder",
            "title": "Software Singularity",
            "url": "https://borischerny.com/ai/2026/12/21/software-singularity.html",
            "published_at": "2026-12-21T00:00:00+00:00",
            "content": "Full essay content " * 100,
            "content_chars": 1900,
            "excerpt_only": False,
            "excerpt_reason": "",
        }
        prev_failed_blog_post = {
            "blog_id": "huggingface",
            "blog_name": "Hugging Face Blog",
            "category": "lab",
            "title": "SmolSwarm Carried Forward",
            "url": "https://huggingface.co/blog/smolswarm",
            "published_at": "2026-12-17T00:00:00+00:00",
            "content": "Previous snapshot full text " * 80,
            "content_chars": 2240,
            "excerpt_only": False,
            "excerpt_reason": "",
        }
        stale_prev_post = {
            "blog_id": "huggingface",
            "blog_name": "Hugging Face Blog",
            "category": "lab",
            "title": "Expired Old Post",
            "url": "https://huggingface.co/blog/old-expired",
            "published_at": "2026-11-01T00:00:00+00:00",
            "content": "Old text " * 80,
            "content_chars": 720,
            "excerpt_only": True,
            "excerpt_reason": "short",
        }

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prev_dir = root / "prev"
            out_partial = root / "out_partial"
            out_error = root / "out_error"
            prev_dir.mkdir(parents=True)
            (prev_dir / "feed-blogs.json").write_text(
                json.dumps({"generated_at": (now - timedelta(days=1)).isoformat(), "items": [prev_failed_blog_post, stale_prev_post]}),
                encoding="utf-8",
            )

            def _fake_poll_yt(channels, state=None, now=None):
                return {"version": 1, "updated_at": now.isoformat(), "videos": {}}, {"channels_polled": len(channels)}

            # Partial failure: borischerny succeeded, huggingface failed -> carry forward fresh <=14d huggingface item
            partial_stats = {
                "blogs_polled": 2,
                "blogs_succeeded": 1,
                "blogs_failed_count": 1,
                "failed_blogs": ["huggingface"],
                "errors": {"huggingface": "timeout"},
            }
            with patch("builder_brief.feed_client.fetch_x_list", return_value=([], {"scanned": 0})), patch(
                "builder_brief.feed_client.poll_channels_rss", side_effect=_fake_poll_yt
            ), patch("builder_brief.feed_client.enrich_videos_metadata", return_value=[]), patch(
                "builder_brief.feed_client.poll_blogs_live", return_value=([fresh_post], partial_stats)
            ), patch(
                "builder_brief.feed_client.poll_gh_hn_live",
                return_value=(
                    {"since": "daily", "github": {"repos": [{"repo": "a/b", "url": "https://github.com/a/b"}]}, "hacker_news": {"items": [{"id": "1"}]}},
                    {"gh_error": "", "hn_error": ""},
                ),
            ):
                summary = build_central_feeds(
                    out_partial,
                    x_api_key="x_key",
                    x_list_id=DEFAULT_X_LIST_ID,
                    prev_feeds_dir=prev_dir,
                    now=now,
                )

            self.assertEqual(summary["blogs_status"], "partial")
            self.assertEqual(summary["blogs_failed"], ["huggingface"])
            blogs_doc = json.loads((out_partial / "feed-blogs.json").read_text(encoding="utf-8"))
            urls = {p["url"] for p in blogs_doc["items"]}
            self.assertIn(fresh_post["url"], urls)
            self.assertIn(prev_failed_blog_post["url"], urls)
            self.assertNotIn(stale_prev_post["url"], urls)

            # Total failure: 0 blogs succeeded -> preserve previous feed-blogs.json and mark blogs_status="error"
            error_stats = {
                "blogs_polled": 14,
                "blogs_succeeded": 0,
                "blogs_failed_count": 14,
                "failed_blogs": ["borischerny", "huggingface"],
                "errors": {"borischerny": "down"},
            }
            with patch("builder_brief.feed_client.fetch_x_list", return_value=([], {"scanned": 0})), patch(
                "builder_brief.feed_client.poll_channels_rss", side_effect=_fake_poll_yt
            ), patch("builder_brief.feed_client.enrich_videos_metadata", return_value=[]), patch(
                "builder_brief.feed_client.poll_blogs_live", return_value=([], error_stats)
            ), patch(
                "builder_brief.feed_client.poll_gh_hn_live",
                return_value=(
                    {"since": "daily", "github": {"repos": [{"repo": "a/b", "url": "https://github.com/a/b"}]}, "hacker_news": {"items": [{"id": "1"}]}},
                    {"gh_error": "", "hn_error": ""},
                ),
            ):
                err_summary = build_central_feeds(
                    out_error,
                    x_api_key="x_key",
                    x_list_id=DEFAULT_X_LIST_ID,
                    prev_feeds_dir=prev_dir,
                    now=now,
                )
            self.assertEqual(err_summary["blogs_status"], "error")
            preserved_doc = json.loads((out_error / "feed-blogs.json").read_text(encoding="utf-8"))
            self.assertEqual(len(preserved_doc["items"]), 2)

    def test_prepare_blogs_payload_merges_central_and_custom_and_roster_syncs_blog_markers(self) -> None:
        from builder_brief.blog_fetcher import record_blog_digest
        from builder_brief.config import default_config
        from builder_brief.feed_client import prepare_blogs_payload
        from builder_brief.roster_sync import BLOG_ROSTER_END, BLOG_ROSTER_START, sync_readme_rosters

        now = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc)
        feed_doc = {
            "generated_at": now.isoformat(),
            "items": [
                {
                    "blog_id": "borischerny",
                    "blog_name": "Boris Cherny",
                    "category": "builder",
                    "title": "Software Singularity",
                    "url": "https://borischerny.com/ai/2026/12/21/software-singularity.html",
                    "published_at": "2026-12-21T00:00:00+00:00",
                    "content": "Full body " * 200,
                    "excerpt_only": False,
                    "excerpt_reason": "",
                },
                {
                    "blog_id": "huggingface",
                    "blog_name": "Hugging Face Blog",
                    "category": "lab",
                    "title": "Muted HF Post",
                    "url": "https://huggingface.co/blog/smolswarm",
                    "published_at": "2026-12-17T00:00:00+00:00",
                    "content": "HF body " * 200,
                    "excerpt_only": False,
                    "excerpt_reason": "",
                },
            ],
        }
        custom_post = {
            "blog_id": "myblog",
            "blog_name": "My Custom Blog",
            "category": "builder",
            "title": "Custom Engineering Essay",
            "url": "https://myblog.example/post-1",
            "published_at": "2026-12-22T00:00:00+00:00",
            "content": "Custom body " * 200,
            "excerpt_only": False,
            "excerpt_reason": "",
        }

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo_root = root / "repo"
            _write_temp_prompts(repo_root)
            u_dir = root / "user"

            cfg = default_config()
            cfg["blog"]["disabled_starter_ids"] = ["huggingface"]
            cfg["blog"]["custom_blogs"] = [
                {"id": "myblog", "name": "My Custom Blog", "feed_url": "https://myblog.example/rss.xml", "category": "builder"}
            ]

            sess = MagicMock()
            sess.get.return_value = _make_http_resp(200, json_data=feed_doc)

            with patch("builder_brief.feed_client.get_thread_session", return_value=sess), patch(
                "builder_brief.feed_client.poll_blogs_live",
                return_value=([custom_post], {"blogs_polled": 1, "blogs_succeeded": 1, "blogs_failed_count": 0}),
            ):
                p1 = prepare_blogs_payload(
                    cfg,
                    user_dir=u_dir,
                    repo_root=repo_root,
                    feed_base_url="https://feeds.example.test/feeds",
                    now=now,
                )
                # Strictly read-only: calling a second time returns identical items
                p2 = prepare_blogs_payload(
                    cfg,
                    user_dir=u_dir,
                    repo_root=repo_root,
                    feed_base_url="https://feeds.example.test/feeds",
                    now=now,
                )

            self.assertEqual(p1["kind"], "blog")
            self.assertEqual([i["blog_id"] for i in p1["items"]], ["myblog", "borischerny"])
            self.assertEqual(len(p2["items"]), 2)
            self.assertFalse((u_dir / "state" / "blog_sent_urls.json").exists())

            # After record_blog_digest commits Boris's URL, next prepare_blogs filters it out
            record_blog_digest(
                "### 1. [Boris Cherny: Software Singularity](https://borischerny.com/ai/2026/12/21/software-singularity.html)\n",
                u_dir / "state",
                now=now,
            )
            with patch("builder_brief.feed_client.get_thread_session", return_value=sess), patch(
                "builder_brief.feed_client.poll_blogs_live",
                return_value=([custom_post], {"blogs_polled": 1, "blogs_succeeded": 1, "blogs_failed_count": 0}),
            ):
                p3 = prepare_blogs_payload(
                    cfg,
                    user_dir=u_dir,
                    repo_root=repo_root,
                    feed_base_url="https://feeds.example.test/feeds",
                    now=now,
                )
            self.assertEqual([i["blog_id"] for i in p3["items"]], ["myblog"])

            # Roster sync updates ROSTER:BLOG markers cleanly
            readme = repo_root / "README.md"
            readme.write_text(
                f"# Demo\n\n{BLOG_ROSTER_START}\nold\n{BLOG_ROSTER_END}\n",
                encoding="utf-8",
            )
            updated = sync_readme_rosters(repo_root)
            self.assertIn(readme, updated)
            rendered = readme.read_text(encoding="utf-8")
            self.assertIn("Boris Cherny", rendered)
            self.assertIn("[LangChain Blog](https://www.langchain.com/blog)", rendered)
            self.assertIn("[Anthropic Engineering](https://www.anthropic.com/engineering)", rendered)
            self.assertNotIn("| # |", rendered)

    def test_prepare_blogs_excludes_overridden_starter_id_and_honors_explicit_window_days(self) -> None:
        from builder_brief.feed_client import prepare_blogs_payload

        repo_root = Path(__file__).resolve().parents[1]
        fixed_now = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc)
        central_feed = {
            "generated_at": "2026-12-23T06:00:00Z",
            "items": [
                {
                    "blog_id": "anthropic_engineering",
                    "blog_name": "Anthropic Engineering",
                    "category": "lab",
                    "title": "Starter Central Post (Should Be Overridden)",
                    "url": "https://www.anthropic.com/research/old-mirror",
                    "published_at": "2026-12-21T12:00:00Z",
                    "content": "Central starter body. " * 100,
                },
                {
                    "blog_id": "borischerny",
                    "blog_name": "Boris Cherny",
                    "category": "builder",
                    "title": "Ten Day Old Essay",
                    "url": "https://borischerny.com/ai/2026/12/13/older.html",
                    "published_at": "2026-12-13T12:00:00Z",
                    "content": "Ten-day-old deep engineering essay. " * 100,
                },
            ],
        }
        custom_replacement = [
            {
                "blog_id": "anthropic_engineering",
                "blog_name": "Anthropic Custom Mirror",
                "category": "lab",
                "title": "Custom Mirror Post",
                "url": "https://mirror.example/anthropic/custom-post",
                "published_at": "2026-12-22T12:00:00Z",
                "content": "Custom mirror full body. " * 100,
                "content_chars": 2500,
                "excerpt_only": False,
                "excerpt_reason": "",
            }
        ]
        with tempfile.TemporaryDirectory() as tmp:
            u_dir = Path(tmp)
            cfg = {
                "timezone": "UTC",
                "language": "en",
                "blog": {
                    "enabled": True,
                    "mode": "central_feed",
                    "frequency": "weekly",
                    "window_days": 14,
                    "custom_blogs": [
                        {
                            "id": "anthropic_engineering",
                            "name": "Anthropic Custom Mirror",
                            "feed_url": "https://mirror.example/feed.xml",
                            "category": "lab",
                        }
                    ],
                },
            }
            with patch("builder_brief.feed_client._http_get_json", return_value=central_feed), patch(
                "builder_brief.feed_client.poll_blogs_live",
                return_value=(custom_replacement, {"blogs_polled": 1, "blogs_succeeded": 1, "blogs_failed_count": 0}),
            ):
                payload = prepare_blogs_payload(
                    cfg=cfg,
                    user_dir=u_dir,
                    repo_root=repo_root,
                    now=fixed_now,
                )

        urls = {item["url"] for item in payload["items"]}
        self.assertEqual(payload["window_days"], 14)
        self.assertIn("https://borischerny.com/ai/2026/12/13/older.html", urls)
        self.assertIn("https://mirror.example/anthropic/custom-post", urls)
        self.assertNotIn("https://www.anthropic.com/research/old-mirror", urls)

    def test_build_central_feeds_gh_hn_resilience_and_prepare_gh_hn_payload(self) -> None:
        from builder_brief.config import DEFAULT_X_LIST_ID, default_config
        from builder_brief.feed_client import build_central_feeds, prepare_gh_hn_payload
        from builder_brief.gh_hn_fetcher import record_gh_hn_digest

        # Thursday 2026-12-24 -> auto selects daily; Sunday 2026-12-27 -> auto selects weekly
        thu = datetime(2026, 12, 24, 10, 0, tzinfo=timezone.utc)
        sun = datetime(2026, 12, 27, 10, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo_root = root / "repo"
            _write_temp_prompts(repo_root)
            prev_dir = root / "prev"
            out_dir = root / "out"
            u_dir = root / "user"
            prev_dir.mkdir(parents=True)

            prev_gh_hn = {
                "generated_at": (thu - timedelta(days=1)).isoformat(),
                "daily": {
                    "since": "daily",
                    "github": {
                        "since": "daily",
                        "repos": [{"repo": "prev/daily", "url": "https://github.com/prev/daily", "prev_date": None}],
                        "fresh_repos": [{"repo": "prev/daily", "url": "https://github.com/prev/daily", "prev_date": None}],
                        "recurring_repos": [],
                    },
                    "hacker_news": {
                        "items": [{"id": "99", "title": "Carried HN", "url": "https://example.com/hn99", "hn_url": "https://news.ycombinator.com/item?id=99"}]
                    },
                },
                "weekly": {
                    "since": "weekly",
                    "github": {
                        "since": "weekly",
                        "repos": [{"repo": "prev/weekly", "url": "https://github.com/prev/weekly", "prev_date": None}],
                        "fresh_repos": [{"repo": "prev/weekly", "url": "https://github.com/prev/weekly", "prev_date": None}],
                        "recurring_repos": [],
                    },
                    "hacker_news": {"items": []},
                },
            }
            (prev_dir / "feed-gh-hn.json").write_text(json.dumps(prev_gh_hn), encoding="utf-8")

            def _fake_poll_yt(channels, state=None, now=None):
                return {"version": 1, "updated_at": now.isoformat(), "videos": {}}, {"channels_polled": len(channels)}

            # Partial GH-HN: daily GH succeeds, HN fails (carried forward), weekly GH succeeds
            def _partial_gh_hn(*, since="daily", include_hn=True, **kwargs):
                gh = {
                    "since": since,
                    "url": f"https://github.com/trending?since={since}",
                    "repos": [
                        {"repo": f"fresh/{since}-1", "url": f"https://github.com/fresh/{since}-1", "prev_date": None},
                        {"repo": f"fresh/{since}-2", "url": f"https://github.com/fresh/{since}-2", "prev_date": None},
                    ],
                    "fresh_repos": [
                        {"repo": f"fresh/{since}-1", "url": f"https://github.com/fresh/{since}-1", "prev_date": None},
                        {"repo": f"fresh/{since}-2", "url": f"https://github.com/fresh/{since}-2", "prev_date": None},
                    ],
                    "recurring_repos": [],
                    "raw_count": 2,
                }
                return (
                    {"since": since, "github": gh, "hacker_news": {"items": [], "raw_count": 0}, "fetched_at": thu.isoformat()},
                    {"gh_error": "", "hn_error": "HN timeout" if include_hn else ""},
                )

            with patch("builder_brief.feed_client.fetch_x_list", return_value=([], {"scanned": 0})), patch(
                "builder_brief.feed_client.poll_channels_rss", side_effect=_fake_poll_yt
            ), patch("builder_brief.feed_client.enrich_videos_metadata", return_value=[]), patch(
                "builder_brief.feed_client.poll_blogs_live",
                return_value=([], {"blogs_polled": 14, "blogs_succeeded": 14, "blogs_failed_count": 0, "failed_blogs": []}),
            ), patch("builder_brief.feed_client.poll_gh_hn_live", side_effect=_partial_gh_hn) as mock_gh_build:
                summary = build_central_feeds(
                    out_dir,
                    x_api_key="x_key",
                    x_list_id=DEFAULT_X_LIST_ID,
                    prev_feeds_dir=prev_dir,
                    now=thu,
                )

            self.assertEqual(mock_gh_build.call_count, 2)
            for call in mock_gh_build.call_args_list:
                self.assertGreaterEqual(int(call.kwargs.get("gh_max_fresh") or 0), 20)
                self.assertTrue(call.kwargs.get("gh_include_backfill"))

            self.assertEqual(summary["gh_hn_status"], "partial")
            self.assertIn("HN timeout", summary["gh_hn_error"])
            self.assertEqual(summary["gh_daily_count"], 2)
            self.assertEqual(summary["gh_weekly_count"], 2)
            self.assertEqual(summary["hn_count"], 1)  # Carried forward from prev_gh_hn!

            built_doc = json.loads((out_dir / "feed-gh-hn.json").read_text(encoding="utf-8"))
            self.assertEqual(built_doc["weekly"]["hacker_news"]["items"][0]["id"], "99")

            # Seed local seen history (yesterday) for fresh/daily-1 -> central_feed splits dynamically & stays read-only
            record_gh_hn_digest(
                "### 1. [fresh/daily-1](https://github.com/fresh/daily-1)\n",
                u_dir / "state",
                now=thu - timedelta(days=1),
            )
            cfg = default_config()
            sess = MagicMock()
            sess.get.return_value = _make_http_resp(200, json_data=built_doc)
            with patch("builder_brief.feed_client.get_thread_session", return_value=sess):
                p_thu = prepare_gh_hn_payload(
                    cfg,
                    user_dir=u_dir,
                    repo_root=repo_root,
                    feed_base_url="https://feeds.example.test/feeds",
                    now=thu,
                )
                p_sun = prepare_gh_hn_payload(
                    cfg,
                    user_dir=u_dir,
                    repo_root=repo_root,
                    feed_base_url="https://feeds.example.test/feeds",
                    now=sun,
                )

            self.assertEqual(p_thu["kind"], "gh-hn")
            self.assertEqual(p_thu["mode"], "central_feed")
            self.assertEqual(p_thu["since"], "daily")
            self.assertEqual([r["repo"] for r in p_thu["github"]["fresh_repos"]], ["fresh/daily-2"])
            self.assertEqual([r["repo"] for r in p_thu["github"]["recurring_repos"]], ["fresh/daily-1"])
            self.assertIn("gh-hn", p_thu["prompts"])
            self.assertEqual(p_sun["since"], "weekly")
            self.assertEqual(len(p_sun["github"]["fresh_repos"]), 2)

            # Live zero-key routing (--live)
            with patch("builder_brief.feed_client.poll_gh_hn_live", side_effect=_partial_gh_hn) as mock_live:
                p_live = prepare_gh_hn_payload(cfg, user_dir=u_dir, live=True, since_override="weekly", repo_root=repo_root, now=thu)
            self.assertEqual(p_live["mode"], "byok")
            self.assertEqual(p_live["since"], "weekly")
            self.assertEqual(mock_live.call_count, 1)

    def test_render_x_roster_strips_temporary_status_parentheticals(self) -> None:
        from builder_brief.config import DEFAULT_X_LIST_ID
        from builder_brief.roster_sync import _clean_member_display_name, render_x_roster_markdown

        self.assertEqual(_clean_member_display_name("Matt Pocock (will be back 1st Jan)"), "Matt Pocock")
        self.assertEqual(_clean_member_display_name("Alice Builder (OOO until Monday)"), "Alice Builder")
        self.assertEqual(_clean_member_display_name("Bob Dev (out of office)"), "Bob Dev")
        self.assertEqual(_clean_member_display_name("Carol Eng (on vacation)"), "Carol Eng")
        self.assertEqual(_clean_member_display_name("Lilian Weng (Lil'Log)"), "Lilian Weng (Lil'Log)")

        members = [
            {"id": "1", "handle": "mattpocockuk", "name": "Matt Pocock (will be back 1st Jan)"},
            {"id": "2", "handle": "lilianweng", "name": "Lilian Weng (Lil'Log)"},
        ]
        rendered = render_x_roster_markdown(members, DEFAULT_X_LIST_ID)
        self.assertIn("[Matt Pocock](https://x.com/mattpocockuk)", rendered)
        self.assertNotIn("will be back", rendered)
        self.assertIn("[Lilian Weng (Lil'Log)](https://x.com/lilianweng)", rendered)

    def test_build_central_feeds_reuses_prev_full_html_in_feed_blogs(self) -> None:
        from builder_brief.config import DEFAULT_X_LIST_ID
        from builder_brief.feed_client import build_central_feeds
        from builder_brief.io_utils import url_key

        now = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc)
        post_url = "https://huggingface.co/blog/reused-full-essay"
        prev_full = "Full cached engineering essay from yesterday's build. " * 30

        captured_prev_maps: list[dict] = []

        def _fake_poll_blogs(blogs, **kwargs):
            captured_prev_maps.append(dict(kwargs.get("prev_items_by_url") or {}))
            return (
                [
                    {
                        "blog_id": "huggingface",
                        "blog_name": "Hugging Face Blog",
                        "category": "lab",
                        "title": "Reused Full Essay",
                        "url": post_url,
                        "published_at": "2026-12-22T00:00:00+00:00",
                        "content": prev_full,
                        "excerpt_only": False,
                    }
                ],
                {"blogs_polled": len(blogs), "blogs_succeeded": len(blogs), "failed_blogs": [], "retained": 1},
            )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            prev_dir = root / "prev"
            out_dir = root / "out"
            prev_dir.mkdir(parents=True, exist_ok=True)
            (prev_dir / "feed-blogs.json").write_text(
                json.dumps(
                    {
                        "generated_at": (now - timedelta(days=1)).isoformat(),
                        "items": [
                            {
                                "blog_id": "huggingface",
                                "url": post_url,
                                "title": "Reused Full Essay",
                                "published_at": "2026-12-22T00:00:00+00:00",
                                "content": prev_full,
                                "excerpt_only": False,
                                "fetched_html": True,
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            with patch("builder_brief.feed_client.poll_channels_rss", return_value=({"version": 1, "videos": {}}, {"channels_polled": 0})), patch(
                "builder_brief.feed_client.enrich_videos_metadata", return_value=[]
            ), patch("builder_brief.feed_client.poll_blogs_live", side_effect=_fake_poll_blogs), patch(
                "builder_brief.feed_client.poll_gh_hn_live",
                return_value=({"github": {"repos": []}, "hacker_news": {"items": []}}, {}),
            ):
                build_central_feeds(
                    out_dir,
                    x_list_id=DEFAULT_X_LIST_ID,
                    allow_partial_x=True,
                    prev_feeds_dir=prev_dir,
                    now=now,
                    repo_root=Path(__file__).resolve().parents[1],
                )

        self.assertEqual(len(captured_prev_maps), 1)
        self.assertIn(url_key(post_url), captured_prev_maps[0])
        self.assertEqual(captured_prev_maps[0][url_key(post_url)]["content"], prev_full)


if __name__ == "__main__":
    unittest.main()
