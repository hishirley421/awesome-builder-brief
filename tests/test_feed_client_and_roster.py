from __future__ import annotations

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
                "stats": {"backend": "twitterapi.io", "list_id": DEFAULT_X_LIST_ID},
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

            with patch("builder_brief.feed_client.get_thread_session", return_value=session):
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
                "backend": "twitterapi.io",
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

            with (
                patch("builder_brief.feed_client.get_thread_session", return_value=session),
                patch("builder_brief.podcast_funnel.poll_channels_rss", side_effect=AssertionError("must not poll RSS")),
                patch("builder_brief.podcast_funnel.enrich_videos_metadata", side_effect=AssertionError("must not enrich metadata")),
                patch("builder_brief.youtube_transcript.fetch_watch_metadata", side_effect=AssertionError("must not touch watch pages")),
                patch("builder_brief.podcast_funnel.fetch_transcript", side_effect=_fake_fetch_transcript) as mock_tx,
            ):
                payload = prepare_podcast_week_payload(
                    cfg,
                    user_dir=user_dir,
                    repo_root=repo_root,
                    feed_base_url="https://feeds.example.test/feeds",
                    now=now,
                )

            self.assertEqual(session.get.call_count, 1)
            self.assertEqual(session.get.call_args.args[0], "https://feeds.example.test/feeds/feed-podcasts-pool.json")
            self.assertEqual(payload["kind"], "podcast-week")
            self.assertEqual(payload["mode"], "central_feed")
            self.assertEqual(payload["days"], 14)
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
            self.assertEqual(mock_tx.call_count, 4)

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
                self.assertIn("transcript_for_step1", ep)
                self.assertIn("Grounded transcript content", ep["transcript_for_step1"])
                self.assertIn("transcript_budgeted", ep)
                self.assertFalse(ep["transcript_unavailable"])
                self.assertEqual(ep["transcript_error"], "")
                self.assertTrue(ep["transcript_cached"])

            # Verify days_override=7 excludes 9d/11d uploads from the same 14d pool
            session.get.return_value = _make_http_resp(200, json_data=pool_doc)
            with (
                patch("builder_brief.feed_client.get_thread_session", return_value=session),
                patch("builder_brief.podcast_funnel.fetch_transcript", side_effect=_fake_fetch_transcript),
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
            self.assertEqual(payload_7d["episodes"], [])

            # Verify custom_channels routes to local BYOK (poll_channels_rss + enrich_videos_metadata)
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
            with (
                patch("builder_brief.feed_client.poll_channels_rss", return_value=(fake_state, fake_poll_stats)) as mock_poll,
                patch("builder_brief.feed_client.enrich_videos_metadata", side_effect=lambda vids, **kw: vids) as mock_enrich,
                patch("builder_brief.podcast_funnel.fetch_transcript", side_effect=_fake_fetch_transcript),
            ):
                payload_byok = prepare_podcast_week_payload(
                    cfg_byok,
                    user_dir=user_dir,
                    repo_root=repo_root,
                    youtube_api_key="yt_test_key",
                    now=now,
                )
            self.assertEqual(payload_byok["mode"], "byok")
            self.assertEqual(mock_poll.call_count, 1)
            self.assertEqual(mock_poll.call_args.kwargs["db_path"], user_dir / "state" / "podcast_radar.db")
            self.assertEqual(mock_enrich.call_count, 1)
            self.assertEqual([ep["video_id"] for ep in payload_byok["episodes"]], ["custom_ep_1"])
            self.assertNotIn("views", payload_byok["episodes"][0])
            self.assertNotIn("score", payload_byok["episodes"][0])

    def test_sync_readme_rosters_replaces_only_marker_blocks(self) -> None:
        from builder_brief.config import DEFAULT_X_LIST_ID, load_starter_sources
        from builder_brief.roster_sync import (
            fetch_x_list_members,
            render_x_roster_markdown,
            render_youtube_roster_markdown,
            save_x_starter_roster,
            sync_readme_rosters,
        )

        # Verify fetch_x_list_members pagination and per-request header
        session = MagicMock()
        session.get.side_effect = [
            _make_http_resp(
                200,
                json_data={
                    "members": [
                        {"id": "1", "userName": "karpathy", "name": "Andrej Karpathy"},
                        {"id": "2", "userName": "swyx", "name": "swyx"},
                    ],
                    "has_next_page": True,
                    "next_cursor": "cursor_page_2",
                },
            ),
            _make_http_resp(
                200,
                json_data={
                    "members": [
                        {"id": "3", "userName": "simonw", "name": "Simon Willison"},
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
        self.assertEqual(session.get.call_args_list[0].kwargs["headers"], {"X-API-Key": "test_x_api_key"})
        self.assertEqual(session.get.call_args_list[1].kwargs["params"]["cursor"], "cursor_page_2")

        starter = load_starter_sources()
        x_md = render_x_roster_markdown(members, DEFAULT_X_LIST_ID)
        yt_md = render_youtube_roster_markdown(starter["youtube_channels"])
        self.assertIn("[Andrej Karpathy](https://x.com/karpathy)", x_md)
        self.assertIn(f"https://x.com/i/lists/{DEFAULT_X_LIST_ID}", x_md)
        self.assertIn("[Dwarkesh Patel](https://www.youtube.com/@dwarkeshpatel)", yt_md)
        self.assertIn("[LangChain](https://www.youtube.com/@LangChain)", yt_md)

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
            en_path.write_text(en_template, encoding="utf-8")
            zh_path.write_text(zh_template, encoding="utf-8")

            updated = sync_readme_rosters(repo_dir, x_members=members)
            self.assertEqual(set(updated), {en_path, zh_path})

            en_after = en_path.read_text(encoding="utf-8")
            zh_after = zh_path.read_text(encoding="utf-8")

            for content in (en_after, zh_after):
                self.assertNotIn("OLD_X_STUFF", content)
                self.assertNotIn("OLD_YT_STUFF", content)
                self.assertNotIn("旧X列表", content)
                self.assertNotIn("旧YT列表", content)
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
            daily_x_stats = {"backend": "twitterapi.io", "list_id": DEFAULT_X_LIST_ID, "window_hours": 24, "builders": 1}

            def _fake_poll(channels, *, state=None, **kwargs):
                videos = dict((state or {}).get("videos") or {})
                return {"version": 1, "updated_at": now.isoformat(), "videos": videos}, {
                    "channels_total": len(channels),
                    "channels_polled": 1,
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

            with (
                patch("builder_brief.feed_client.fetch_x_list", return_value=(daily_x_rows, daily_x_stats)),
                patch("builder_brief.feed_client.poll_channels_rss", side_effect=_fake_poll),
                patch("builder_brief.feed_client.enrich_videos_metadata", side_effect=_fake_enrich) as mock_enrich,
            ):
                summary = build_central_feeds(
                    out_dir,
                    x_api_key="x_key",
                    x_list_id=DEFAULT_X_LIST_ID,
                    youtube_api_key="yt_key",
                    prev_feeds_dir=prev_dir,
                    state_in=state_in_file,
                    now=now,
                )

            self.assertEqual(summary["x_daily_count"], 1)
            self.assertEqual(summary["x_weekly_count"], 2)

            feed_x = json.loads((out_dir / "feed-x.json").read_text(encoding="utf-8"))
            feed_x_weekly = json.loads((out_dir / "feed-x-weekly.json").read_text(encoding="utf-8"))
            feed_p_state = json.loads((out_dir / "feed-podcast-state.json").read_text(encoding="utf-8"))
            feed_p_pool = json.loads((out_dir / "feed-podcasts-pool.json").read_text(encoding="utf-8"))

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
            with (
                patch("builder_brief.feed_client.get_thread_session", return_value=session_404),
                patch("builder_brief.feed_client.fetch_x_list", return_value=(daily_x_rows, daily_x_stats)),
                patch("builder_brief.feed_client.poll_channels_rss", side_effect=_fake_poll),
                patch("builder_brief.feed_client.enrich_videos_metadata", side_effect=_fake_enrich),
            ):
                summary_404 = build_central_feeds(
                    out_dir_404,
                    x_api_key="x_key",
                    x_list_id=DEFAULT_X_LIST_ID,
                    youtube_api_key="yt_key",
                    prev_feeds_base_url="https://feeds.example.test/feeds",
                    now=now,
                )
            self.assertEqual(summary_404["x_weekly_count"], 1)
            self.assertEqual(session_404.get.call_count, 2)


if __name__ == "__main__":
    unittest.main()
