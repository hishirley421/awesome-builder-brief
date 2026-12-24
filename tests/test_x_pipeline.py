from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch


def _make_response(status_code: int, payload: object) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.text = json.dumps(payload)
    resp.json.return_value = payload
    return resp


def _make_tweet(
    tweet_id: str,
    handle: str,
    text: str,
    *,
    name: str | None = None,
    created_at: str = "2026-12-16T10:00:00+00:00",
    likes: int = 100,
    replies: int = 10,
    retweets: int = 5,
    quotes: int = 2,
    conversation_id: str | None = None,
    is_reply: bool = False,
    in_reply_to_id: str = "",
    in_reply_to_username: str = "",
    is_note_tweet: bool = False,
    note_tweet: dict | None = None,
    entities_urls: list[dict] | None = None,
    article: dict | None = None,
    quoted_tweet: dict | None = None,
) -> dict:
    obj: dict = {
        "id": tweet_id,
        "url": f"https://x.com/{handle}/status/{tweet_id}",
        "text": text,
        "createdAt": created_at,
        "likeCount": likes,
        "replyCount": replies,
        "retweetCount": retweets,
        "quoteCount": quotes,
        "conversationId": conversation_id or tweet_id,
        "isReply": is_reply,
        "author": {
            "userName": handle,
            "name": name or handle.title(),
            "description": "AI systems builder",
        },
    }
    if in_reply_to_id:
        obj["inReplyToId"] = in_reply_to_id
    if in_reply_to_username:
        obj["inReplyToUsername"] = in_reply_to_username
    if is_note_tweet:
        obj["isNoteTweet"] = True
    if note_tweet is not None:
        obj["note_tweet"] = note_tweet
    if entities_urls is not None:
        obj["entities"] = {"urls": entities_urls}
    if article is not None:
        obj["article"] = article
    if quoted_tweet is not None:
        obj["quoted_tweet"] = quoted_tweet
    return obj


class XPipelineTests(unittest.TestCase):
    def test_discussion_heat_and_four_stage_funnel_diversity(self) -> None:
        from builder_brief.x_fetcher import (
            apply_quality_funnel,
            calc_discussion_heat,
            select_diverse_context_rows,
        )

        # Exact HN-style formula: likes + replies*12 + retweets*3 + quotes*8 + 180*has_article
        base_row = {
            "likes": 100,
            "replies": 10,
            "retweets": 5,
            "quotes": 2,
            "has_article": False,
            "is_icymi": False,
            "is_repeat_ext": False,
        }
        expected_base = 100 + 10 * 12 + 5 * 3 + 2 * 8
        self.assertEqual(calc_discussion_heat(base_row), expected_base)

        article_row = {**base_row, "has_article": True}
        self.assertEqual(calc_discussion_heat(article_row), expected_base + 180)

        icymi_row = {**article_row, "is_icymi": True}
        self.assertEqual(calc_discussion_heat(icymi_row), int((expected_base + 180) * 0.25))

        repeat_row = {**base_row, "is_repeat_ext": True}
        self.assertEqual(calc_discussion_heat(repeat_row), int(expected_base * 0.25))

        shared_ext = "https://example.org/engineering/kv-cache-benchmark?utm_source=x"
        shared_qt = "https://x.com/target/status/999"

        raw_rows = [
            # Empty reaction QT -> dropped in Stage 1
            {
                "id": "1",
                "url": "https://x.com/chatter/status/1",
                "author_handle": "chatter",
                "text": "Agree!\n[Quoted @someone (https://x.com/someone/status/88)]: Deep kernel post",
                "quoted_tweet": {"url": "https://x.com/someone/status/88"},
                "likes": 50,
                "replies": 2,
                "retweets": 1,
                "quotes": 0,
                "has_article": False,
                "ext_urls": [],
            },
            # Low-signal short chatter without links -> dropped in Stage 1
            {
                "id": "2",
                "url": "https://x.com/chatter/status/2",
                "author_handle": "chatter",
                "text": "gm builders",
                "likes": 40,
                "replies": 3,
                "retweets": 0,
                "quotes": 0,
                "has_article": False,
                "ext_urls": [],
            },
            # 3 authors quoting the same target/external URL -> cross_author_target_cap=2 drops 3rd
            {
                "id": "3",
                "url": "https://x.com/alice/status/3",
                "author_handle": "alice",
                "text": "Detailed breakdown of KV cache memory hierarchy and GPU occupancy tradeoffs.",
                "quoted_tweet": {"url": shared_qt},
                "ext_urls": [shared_ext],
                "likes": 400,
                "replies": 30,
                "retweets": 20,
                "quotes": 5,
                "has_article": False,
            },
            {
                "id": "4",
                "url": "https://x.com/bob/status/4",
                "author_handle": "bob",
                "text": "We reproduced the KV cache latency numbers across H100 nodes in production.",
                "quoted_tweet": {"url": shared_qt},
                "ext_urls": [shared_ext],
                "likes": 300,
                "replies": 25,
                "retweets": 15,
                "quotes": 4,
                "has_article": False,
            },
            {
                "id": "5",
                "url": "https://x.com/carol/status/5",
                "author_handle": "carol",
                "text": "Another independent check on the same KV cache benchmark and quantization setup.",
                "quoted_tweet": {"url": shared_qt},
                "ext_urls": [shared_ext],
                "likes": 200,
                "replies": 20,
                "retweets": 10,
                "quotes": 3,
                "has_article": False,
            },
            # Author alice has 2 more independent high-signal posts -> total 3 for alice -> cap 2 drops 1
            {
                "id": "6",
                "url": "https://x.com/alice/status/6",
                "author_handle": "alice",
                "text": "Open-sourcing our deterministic CUDA graph capture profiler for vLLM workloads.",
                "ext_urls": ["https://github.com/org/cuda-graph-profiler"],
                "likes": 350,
                "replies": 22,
                "retweets": 18,
                "quotes": 4,
                "has_article": False,
            },
            {
                "id": "7",
                "url": "https://x.com/alice/status/7",
                "author_handle": "alice",
                "text": "Benchmarking FP8 vs BF16 attention kernels on long-context tool-calling evals.",
                "ext_urls": [],
                "likes": 120,
                "replies": 8,
                "retweets": 5,
                "quotes": 1,
                "has_article": False,
            },
            # Non-stale lower-heat builder dave vs stale high-heat ICYMI builder eve
            {
                "id": "8",
                "url": "https://x.com/dave/status/8",
                "author_handle": "dave",
                "text": "Post-mortem on distributed checkpointing stalls at 1024-GPU scale and how we fixed it.",
                "ext_urls": [],
                "likes": 80,
                "replies": 4,
                "retweets": 2,
                "quotes": 1,
                "has_article": False,
            },
            {
                "id": "9",
                "url": "https://x.com/eve/status/9",
                "author_handle": "eve",
                "text": "ICYMI: reposting our runtime architecture blog from last week with updated benchmarks.",
                "ext_urls": [],
                "likes": 900,
                "replies": 30,
                "retweets": 20,
                "quotes": 5,
                "has_article": False,
                "is_icymi": True,
            },
        ]
        for r in raw_rows:
            r["heat_score"] = calc_discussion_heat(r)

        kept, drops = apply_quality_funnel(raw_rows, per_account_cap=2, cross_author_target_cap=2)
        kept_ids = {r["id"] for r in kept}
        self.assertEqual(drops["dropped_low_signal"], 2)
        self.assertEqual(drops["dropped_cluster"], 1)
        self.assertEqual(drops["dropped_cap"], 1)
        self.assertEqual(kept_ids, {"3", "4", "6", "8", "9"})

        # Breadth-first selection (limit=3):
        # alice (2 posts), bob (1 post), dave (1 post), eve (1 ICYMI post)
        # Wave 1 picks 1 non-stale post per unique builder: alice(#3), bob(#4), dave(#8) -> before alice's 2nd(#6) or eve(#9)
        diverse = select_diverse_context_rows(kept, limit=3)
        self.assertEqual([r["id"] for r in diverse], ["3", "4", "8"])

    def test_partial_inline_x_article_triggers_full_fetch_and_explicit_cap_warning(self) -> None:
        from builder_brief.x_content import has_complete_article_body
        from builder_brief.x_fetcher import fetch_x_list, format_x_context

        teaser_contents = [
            {"text": "Paragraph 1: Why speculative decoding plateaus on memory-bound batch sizes."},
            {"text": "Paragraph 2: Here is our benchmark setup across four inference engines."},
        ]
        partial_article = {
            "title": "Deep Speculative Decoding Analysis",
            "preview_text": "Why speculative decoding plateaus on memory-bound batch sizes.",
            "contents": teaser_contents,
        }
        self.assertFalse(has_complete_article_body(partial_article, min_chars=800))

        now_dt = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
        tweet = _make_tweet(
            "1001",
            "researcher",
            "Published a long-form breakdown of speculative decoding throughput. https://t.co/art1",
            created_at="2026-12-16T10:00:00+00:00",
            likes=450,
            replies=42,
            retweets=60,
            quotes=12,
            entities_urls=[{"url": "https://t.co/art1", "expanded_url": "https://x.com/i/article/555"}],
            article=partial_article,
        )

        body_12k = (("Section detail: kernel occupancy and acceptance length telemetry. " * 200)[:11999] + ".")
        body_35k = (("Longform analysis paragraph with quantitative profiling traces. " * 600)[:34999] + ".")
        self.assertEqual(len(body_12k), 12000)
        self.assertEqual(len(body_35k), 35000)

        def _run_case(full_body: str, *, article_max_chars: int):
            article_calls: list[dict] = []

            def _fake_get(url: str, *, params=None, headers=None, timeout=None, **_kwargs):
                self.assertEqual((headers or {}).get("X-API-Key"), "test_api_key")
                if url.endswith("/twitter/list/tweets"):
                    return _make_response(200, {"tweets": [tweet], "has_next_page": False})
                if url.endswith("/twitter/article"):
                    article_calls.append(dict(params or {}))
                    return _make_response(
                        200,
                        {
                            "article": {
                                "title": "Deep Speculative Decoding Analysis",
                                "contents": [{"text": full_body}],
                            }
                        },
                    )
                if url.endswith("/twitter/tweet/replies/v2"):
                    return _make_response(200, {"tweets": []})
                raise AssertionError(f"Unexpected URL: {url}")

            fake_sess = MagicMock()
            fake_sess.get.side_effect = _fake_get
            with patch("builder_brief.x_fetcher.get_thread_session", return_value=fake_sess):
                rows, stats = fetch_x_list(
                    "2122626655709729074",
                    "test_api_key",
                    article_max_chars=article_max_chars,
                    now=now_dt,
                )
            self.assertEqual(article_calls, [{"tweet_id": "1001"}])
            self.assertEqual(len(rows), 1)
            return rows, stats

        # Default cap is 50,000; 12,000 chars kept completely intact under explicit 30,000 test cap
        from builder_brief.x_fetcher import DEFAULT_ARTICLE_MAX_CHARS

        self.assertEqual(DEFAULT_ARTICLE_MAX_CHARS, 50000)
        rows_12k, stats_12k = _run_case(body_12k, article_max_chars=30000)
        r12 = rows_12k[0]
        self.assertTrue(r12["has_article"])
        self.assertEqual(r12["article_total_chars"], 12000)
        self.assertFalse(r12["article_truncated"])
        self.assertEqual(len(r12["article_text"]), 12000)
        ctx_12k = format_x_context(rows_12k, stats_12k, article_max_chars=30000)
        self.assertIn(body_12k, ctx_12k)
        self.assertNotIn("TRUNCATION WARNING", ctx_12k)

        # 35,000 chars capped at 30,000 with explicit truncation warning
        rows_35k_cap, stats_35k_cap = _run_case(body_35k, article_max_chars=30000)
        r35_cap = rows_35k_cap[0]
        self.assertEqual(r35_cap["article_total_chars"], 35000)
        self.assertTrue(r35_cap["article_truncated"])
        self.assertEqual(len(r35_cap["article_text"]), 30000)
        ctx_35k_cap = format_x_context(rows_35k_cap, stats_35k_cap, article_max_chars=30000)
        self.assertIn("TRUNCATION WARNING", ctx_35k_cap)
        self.assertIn("35000", ctx_35k_cap)
        self.assertIn("30000", ctx_35k_cap)

        # article_max_chars=0 keeps all 35,000 chars intact with no warning
        rows_35k_full, stats_35k_full = _run_case(body_35k, article_max_chars=0)
        r35_full = rows_35k_full[0]
        self.assertEqual(r35_full["article_total_chars"], 35000)
        self.assertFalse(r35_full["article_truncated"])
        self.assertEqual(len(r35_full["article_text"]), 35000)
        ctx_35k_full = format_x_context(rows_35k_full, stats_35k_full, article_max_chars=0)
        self.assertIn(body_35k, ctx_35k_full)
        self.assertNotIn("TRUNCATION WARNING", ctx_35k_full)

    def test_note_tweet_hydration_self_thread_stitching_and_reply_dedup(self) -> None:
        from builder_brief.x_fetcher import fetch_x_list, format_x_context

        now_dt = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)

        # 265-char truncated isNoteTweet ending in ellipsis
        note_prefix = "Architecture deep dive on paged KV cache eviction across multi-node clusters. " * 4
        truncated_body = note_prefix[:264] + "…"
        self.assertEqual(len(truncated_body), 265)
        hydrated_body = "Full hydrated Note Tweet architecture post: " + ("detail " * 80) + " https://t.co/doc1"

        t_note = _make_tweet(
            "2001",
            "alice",
            truncated_body,
            created_at="2026-12-16T11:00:00+00:00",
            likes=300,
            replies=2,
            retweets=20,
            quotes=3,
            is_note_tweet=True,
        )

        # 3-part author self-thread from bob: root + part 2 in list + part 3 via thread_context
        t_thread_root = _make_tweet(
            "3001",
            "bob",
            "1/ How we eliminated tail-latency spikes in our multi-tenant agent sandbox 🧵",
            created_at="2026-12-16T09:00:00+00:00",
            likes=600,
            replies=25,
            retweets=45,
            quotes=10,
            conversation_id="3001",
        )
        t_thread_part2 = _make_tweet(
            "3002",
            "bob",
            "2/ First, cgroup v2 memory pressure throttled background compaction workers.",
            created_at="2026-12-16T09:02:00+00:00",
            likes=120,
            replies=1,
            conversation_id="3001",
            is_reply=True,
            in_reply_to_id="3001",
            in_reply_to_username="bob",
        )
        t_thread_part3 = _make_tweet(
            "3003",
            "bob",
            "3/ Moving snapshot diffing to io_uring cut p99 latency from 420ms to 38ms.",
            created_at="2026-12-16T09:04:00+00:00",
            likes=150,
            replies=2,
            conversation_id="3001",
            is_reply=True,
            in_reply_to_id="3002",
            in_reply_to_username="bob",
        )
        # Second independent post by bob (must survive per_account_cap=2 because 3-part thread counts as 1!)
        t_bob_second = _make_tweet(
            "3010",
            "bob",
            "2nd independent post by Bob: releasing open benchmarks for tool-use evaluation suites.",
            created_at="2026-12-16T10:30:00+00:00",
            likes=220,
            replies=2,
            retweets=10,
            quotes=2,
        )

        batch_calls: list[str] = []

        def _fake_get(url: str, *, params=None, headers=None, timeout=None, **_kwargs):
            if url.endswith("/twitter/list/tweets"):
                return _make_response(
                    200,
                    # Intentionally put part2 before root to verify order-independent chronological stitching
                    {"tweets": [t_thread_part2, t_note, t_thread_root, t_bob_second], "has_next_page": False},
                )
            if url.endswith("/twitter/tweets"):
                batch_calls.append(str((params or {}).get("tweet_ids") or ""))
                hydrated_note = _make_tweet(
                    "2001",
                    "alice",
                    hydrated_body,
                    created_at="2026-12-16T11:00:00+00:00",
                    likes=300,
                    replies=2,
                    is_note_tweet=True,
                    note_tweet={"text": hydrated_body},
                    entities_urls=[{"url": "https://t.co/doc1", "expanded_url": "https://docs.example.org/spec"}],
                )
                return _make_response(200, {"tweets": [hydrated_note]})
            if url.endswith("/twitter/tweet/thread_context"):
                self.assertEqual((params or {}).get("tweetId"), "3001")
                return _make_response(200, {"tweets": [t_thread_root, t_thread_part3, t_thread_part2]})
            if url.endswith("/twitter/tweet/replies/v2"):
                self.assertEqual((params or {}).get("tweetId"), "3001")
                return _make_response(
                    200,
                    {
                        "tweets": [
                            # Thread continuation already stitched -> must be stripped from top_replies
                            t_thread_part2,
                            t_thread_part3,
                            # Promoted non-reply ad injected into Relevance feed -> must be stripped
                            _make_tweet(
                                "9991",
                                "ad_sponsor",
                                "Buy our enterprise cloud credits today with zero commitment and big discounts!",
                                likes=5000,
                                replies=50,
                                conversation_id="9991",
                                is_reply=False,
                            ),
                            # Another promoted tweet with mismatched conversationId -> must be stripped
                            _make_tweet(
                                "9992",
                                "other_promo",
                                "Check out this completely unrelated webinar on growth hacking pipelines.",
                                likes=3000,
                                replies=20,
                                conversation_id="88888",
                                is_reply=True,
                                in_reply_to_id="88888",
                            ),
                            # Two standalone author self-replies (outside thread_parts) -> capped at 1!
                            _make_tweet(
                                "3004",
                                "bob",
                                "@bob Quick addendum: kernel 6.8+ is required for the async ring buffers here.",
                                likes=90,
                                replies=4,
                                conversation_id="3001",
                                is_reply=True,
                                in_reply_to_id="3001",
                                in_reply_to_username="bob",
                            ),
                            _make_tweet(
                                "3005",
                                "bob",
                                "@bob Second addendum: full patch series will land upstream next Tuesday.",
                                likes=75,
                                replies=3,
                                conversation_id="3001",
                                is_reply=True,
                                in_reply_to_id="3001",
                                in_reply_to_username="bob",
                            ),
                            # Two external community pushbacks
                            _make_tweet(
                                "4001",
                                "reviewer_a",
                                "@bob Wait: did io_uring bypass cgroup writeback accounting in your benchmarks?",
                                likes=140,
                                replies=8,
                                conversation_id="3001",
                                is_reply=True,
                                in_reply_to_id="3001",
                                in_reply_to_username="bob",
                            ),
                            _make_tweet(
                                "4002",
                                "reviewer_b",
                                "@bob We tested the same pattern on ext4 and saw page-cache contention under bursts.",
                                likes=85,
                                replies=2,
                                conversation_id="3001",
                                is_reply=True,
                                in_reply_to_id="3001",
                                in_reply_to_username="bob",
                            ),
                        ]
                    },
                )
            raise AssertionError(f"Unexpected URL: {url}")

        ext_excerpt = (
            "External engineering specification covering distributed lock-free ring buffers and cache coherence. " * 3
        ).strip()
        fake_sess = MagicMock()
        fake_sess.get.side_effect = _fake_get
        with patch("builder_brief.x_fetcher.get_thread_session", return_value=fake_sess), patch(
            "builder_brief.x_fetcher.fetch_public_article_text", return_value=ext_excerpt
        ):
            rows, stats = fetch_x_list(
                "2122626655709729074",
                "test_api_key",
                per_account_cap=2,
                now=now_dt,
            )

        self.assertEqual(batch_calls, ["2001"])
        self.assertEqual(stats["hydrated_long_tweets"], 1)
        self.assertEqual(stats["enriched_blogs"], 1)
        by_id = {r["id"]: r for r in rows}

        # Verify Pre-flight Ruling 3 pinned JSON-serializable schema keys
        pinned_keys = {
            "id",
            "url",
            "author_handle",
            "author_name",
            "created_at",
            "created_ts",
            "text",
            "heat_score",
            "has_article",
            "article_title",
            "article_text",
            "article_total_chars",
            "article_truncated",
            "thread_parts",
            "quoted_tweet",
            "top_replies",
            "ext_urls",
            "ext_articles",
            "likes",
            "replies",
            "retweets",
            "quotes",
            "is_icymi",
            "is_repeat_ext",
        }
        for r in rows:
            self.assertEqual(set(r.keys()), pinned_keys)
            json.dumps(r)
        json.dumps(stats)

        # Bob's 3-part thread counted as 1 post, so both 3001 and 3010 survived per_account_cap=2
        self.assertEqual(set(by_id.keys()), {"2001", "3001", "3010"})

        # Note tweet hydrated with expanded URL and external blog excerpt
        self.assertIn("Full hydrated Note Tweet architecture post:", by_id["2001"]["text"])
        self.assertIn("https://docs.example.org/spec", by_id["2001"]["text"])
        self.assertIn("https://docs.example.org/spec", by_id["2001"]["ext_urls"])
        self.assertEqual(
            by_id["2001"]["ext_articles"],
            [{"url": "https://docs.example.org/spec", "text": ext_excerpt}],
        )

        # Self-thread stitched chronologically: 3002 -> 3003
        thread_parts = by_id["3001"]["thread_parts"]
        self.assertEqual([p["id"] for p in thread_parts], ["3002", "3003"])

        # top_replies stripped thread IDs (3002, 3003) and ads (9991, 9992), and capped author self-replies at 1
        top_replies = by_id["3001"]["top_replies"]
        reply_ids = {r["id"] for r in top_replies}
        self.assertTrue(reply_ids.isdisjoint({"3002", "3003", "9991", "9992"}))
        author_self_count = sum(1 for r in top_replies if r["is_author"])
        self.assertEqual(author_self_count, 1)
        self.assertEqual(reply_ids, {"3004", "4001", "4002"})

        ctx = format_x_context(
            rows,
            stats,
            recent_headlines=[{"date": "2026-12-15", "headlines": ["Prior Topic"]}],
        )
        self.assertIn("RECENT_HEADLINES_BEGIN", ctx)
        self.assertIn("Prior Topic", ctx)
        self.assertIn("Author Self-Thread", ctx)
        self.assertIn("@reviewer_a", ctx)
        self.assertIn("External Article Excerpt", ctx)

    def test_weekly_window_scales_list_scan_limit_to_1500(self) -> None:
        from builder_brief.x_fetcher import fetch_x_list

        now_dt = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)

        # Build 1,600 synthetic tweets across 80 pages (20 per page) within the 7-day window
        all_tweets = [
            _make_tweet(
                str(10000 + i),
                f"builder_{i % 50}",
                f"Detailed technical benchmark #{i} measuring compiler scheduling throughput on GPUs.",
                created_at=(now_dt - timedelta(minutes=i * 2 + 1)).isoformat(),
                likes=50 + (i % 100),
                replies=5,
            )
            for i in range(1600)
        ]

        def _make_fake_get():
            def _fake_get(url: str, *, params=None, **_kwargs):
                if url.endswith("/twitter/list/tweets"):
                    cursor = str((params or {}).get("cursor") or "0")
                    page = int(cursor)
                    chunk = all_tweets[page * 20 : (page + 1) * 20]
                    has_next = (page + 1) * 20 < len(all_tweets)
                    return _make_response(
                        200,
                        {"tweets": chunk, "has_next_page": has_next, "next_cursor": str(page + 1) if has_next else ""},
                    )
                raise AssertionError(f"Unexpected URL: {url}")

            return _fake_get

        fake_sess_24 = MagicMock()
        fake_sess_24.get.side_effect = _make_fake_get()
        with patch("builder_brief.x_fetcher.get_thread_session", return_value=fake_sess_24):
            _rows_24, stats_24 = fetch_x_list(
                "2122626655709729074",
                "test_api_key",
                window_hours=24,
                enrich_details=False,
                now=now_dt,
            )
        self.assertEqual(stats_24["list_scan_limit"], 500)
        self.assertEqual(stats_24["scanned"], 500)

        fake_sess_168 = MagicMock()
        fake_sess_168.get.side_effect = _make_fake_get()
        with patch("builder_brief.x_fetcher.get_thread_session", return_value=fake_sess_168):
            _rows_168, stats_168 = fetch_x_list(
                "2122626655709729074",
                "test_api_key",
                window_hours=168,
                enrich_details=False,
                now=now_dt,
            )
        self.assertEqual(stats_168["list_scan_limit"], 1500)
        self.assertEqual(stats_168["scanned"], 1500)

    def test_record_x_digest_extracts_published_urls_and_headlines_only_post_draft(self) -> None:
        from builder_brief.x_fetcher import fetch_x_list, load_x_state, record_x_digest

        now_dt = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
        today_str = "2026-12-16"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_dir = root / "state"
            archive_dir = root / "digests" / "x"
            state_dir.mkdir(parents=True)

            # Seed stale (>7d URL, >5d headline) and fresh entries
            sent_urls_path = state_dir / "x_sent_urls.json"
            recent_headlines_path = state_dir / "x_recent_headlines.json"
            sent_urls_path.write_text(
                json.dumps(
                    {
                        "https://x.com/stale/status/1": "2026-12-08",  # 8 days old -> prune
                        "https://x.com/recent/status/2": "2026-12-12",  # 4 days old -> keep
                    }
                ),
                encoding="utf-8",
            )
            recent_headlines_path.write_text(
                json.dumps(
                    {
                        "2026-12-10": ["Stale Headline 6 Days Ago"],  # 6 days old -> prune
                        "2026-12-14": ["Recent Headline 2 Days Ago"],  # 2 days old -> keep
                    }
                ),
                encoding="utf-8",
            )

            before_urls = sent_urls_path.read_text(encoding="utf-8")
            before_heads = recent_headlines_path.read_text(encoding="utf-8")

            # load_x_state returns pruned views in memory without mutating disk
            with patch("builder_brief.x_fetcher.tz_now", return_value=now_dt):
                sent_set, recent_list = load_x_state(state_dir, tz_name="UTC")
            self.assertEqual(sent_set, {"https://x.com/recent/status/2"})
            self.assertEqual(recent_list, [{"date": "2026-12-14", "headlines": ["Recent Headline 2 Days Ago"]}])
            self.assertEqual(sent_urls_path.read_text(encoding="utf-8"), before_urls)
            self.assertEqual(recent_headlines_path.read_text(encoding="utf-8"), before_heads)

            # fetch_x_list must also remain strictly read-only on state_dir
            t_kept = _make_tweet(
                "5001",
                "alice",
                "Published benchmark on compiler graph fusion across heterogeneous accelerators.",
                created_at="2026-12-16T08:00:00+00:00",
                likes=200,
                replies=2,
            )
            t_omitted = _make_tweet(
                "5002",
                "bob",
                "Another candidate post that the editor ultimately chooses not to publish today.",
                created_at="2026-12-16T08:30:00+00:00",
                likes=180,
                replies=2,
            )
            fake_sess = MagicMock()
            fake_sess.get.return_value = _make_response(200, {"tweets": [t_kept, t_omitted], "has_next_page": False})
            with patch("builder_brief.x_fetcher.get_thread_session", return_value=fake_sess):
                rows, _stats = fetch_x_list(
                    "2122626655709729074",
                    "test_api_key",
                    sent_before=sent_set,
                    enrich_details=False,
                    now=now_dt,
                )
            self.assertEqual(len(rows), 2)
            self.assertEqual(sent_urls_path.read_text(encoding="utf-8"), before_urls)
            self.assertEqual(recent_headlines_path.read_text(encoding="utf-8"), before_heads)

            # Draft includes ONLY 5001 + external blog URL, NOT 5002
            draft_md = """# X Deep Debates — 2026-12-16

## 30-Second Scan

- Compiler graph fusion cuts kernel launch overhead by 35%.

## Deep Debates

### [Compiler Graph Fusion Across Heterogeneous Accelerators](https://twitter.com/Alice/status/5001?s=20&t=xyz)

Alice detailed the scheduling pass and shared benchmarks in https://blog.example.org/fusion?utm_source=x.

### Speculative Decoding Memory Roofline

Community benchmarks showed mixed gains at batch size 64.

## Quick Radar

- Quick note without dedicated deep dive.

## Sources

- [Alice Post](https://x.com/alice/status/5001)
"""
            with patch("builder_brief.x_fetcher.tz_now", return_value=now_dt):
                rec = record_x_digest(draft_md, state_dir, tz_name="UTC", archive_dir=archive_dir)

            self.assertEqual(rec["date"], today_str)
            saved_urls = json.loads(sent_urls_path.read_text(encoding="utf-8"))
            self.assertNotIn("https://x.com/stale/status/1", saved_urls)
            self.assertEqual(saved_urls["https://x.com/recent/status/2"], "2026-12-12")
            self.assertEqual(saved_urls["https://x.com/alice/status/5001"], today_str)
            self.assertEqual(saved_urls["https://blog.example.org/fusion"], today_str)
            self.assertNotIn("https://x.com/bob/status/5002", saved_urls)

            saved_heads = json.loads(recent_headlines_path.read_text(encoding="utf-8"))
            self.assertNotIn("2026-12-10", saved_heads)
            self.assertEqual(saved_heads["2026-12-14"], ["Recent Headline 2 Days Ago"])
            self.assertEqual(
                saved_heads[today_str],
                [
                    "Compiler Graph Fusion Across Heterogeneous Accelerators",
                    "Speculative Decoding Memory Roofline",
                ],
            )

            archived_file = archive_dir / f"{today_str}.md"
            self.assertTrue(archived_file.is_file())
            self.assertEqual(archived_file.read_text(encoding="utf-8"), draft_md)

    def test_fetch_x_list_redacts_boundary_straddling_secret_in_http_error(self) -> None:
        from builder_brief.x_fetcher import fetch_x_list

        tok = "sk-" + "twitter_boundary_token_123456"
        err_resp = MagicMock()
        err_resp.status_code = 401
        err_resp.text = ("X" * 231) + " " + tok + " trailing"
        sess = MagicMock()
        sess.get.return_value = err_resp

        with patch("builder_brief.x_fetcher.get_thread_session", return_value=sess):
            with self.assertRaises(RuntimeError) as ctx:
                fetch_x_list("2122626655709729074", "test_api_key", enrich_details=False)
        msg = str(ctx.exception)
        self.assertNotIn(tok, msg)
        self.assertNotIn("sk-twitt", msg)
        self.assertIn("***", msg)

    def test_socialdata_backend_list_article_v2_thread_and_comments(self) -> None:
        from builder_brief.x_fetcher import fetch_x_list, format_x_context

        now_dt = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
        sd_key = "sd_test_bearer_token_99999"

        sd_page_1 = {
            "tweets": [
                # Retweet -> must be dropped
                {
                    "id_str": "8000",
                    "tweet_created_at": "2026-12-21T11:30:00.000000Z",
                    "full_text": "RT @someone: retweeted noise",
                    "user": {"id_str": "10", "screen_name": "rt_user", "name": "RT User", "description": "desc"},
                    "retweeted_status": {
                        "id_str": "7999",
                        "full_text": "Original post",
                        "user": {"id_str": "11", "screen_name": "someone", "name": "Someone"},
                    },
                },
                # Truncated Note Tweet with quoted_status -> hydrated via /twitter/tweets/{id}
                {
                    "id_str": "8001",
                    "tweet_created_at": "2026-12-21T11:00:00.000000Z",
                    "full_text": ("Long technical breakdown on distributed KV cache eviction policies across clusters. " * 4)[:264] + "…",
                    "truncated": True,
                    "user": {"id_str": "20", "screen_name": "alice", "name": "Alice", "description": "Infra"},
                    "favorite_count": 320,
                    "reply_count": 2,
                    "retweet_count": 25,
                    "quote_count": 4,
                    "conversation_id_str": "8001",
                    "quoted_status": {
                        "id_str": "7001",
                        "full_text": "Baseline numbers from vLLM 0.8 on H200 nodes https://t.co/qtlink",
                        "user": {"id_str": "21", "screen_name": "bench_org", "name": "Bench Org"},
                        "entities": {"urls": [{"url": "https://t.co/qtlink", "expanded_url": "https://bench.example.org/vllm"}]},
                    },
                },
            ],
            "next_cursor": "sd_cur_2",
        }
        sd_page_2 = {
            "tweets": [
                # X Article with teaser body + /i/article/987654 URL -> triggers /v2/twitter/article/987654
                {
                    "id_str": "8002",
                    "tweet_created_at": "2026-12-21T10:00:00.000000Z",
                    "full_text": "Deep dive article on FP8 tensor core pipelines https://t.co/sdart",
                    "user": {"id_str": "30", "screen_name": "bob", "name": "Bob", "description": "Kernels"},
                    "favorite_count": 500,
                    "reply_count": 18,
                    "retweet_count": 40,
                    "quote_count": 8,
                    "conversation_id_str": "8002",
                    "entities": {"urls": [{"url": "https://t.co/sdart", "expanded_url": "https://x.com/i/article/987654"}]},
                    "article": {
                        "id": "987654",
                        "title": "FP8 Pipeline Engineering",
                        "preview_text": "Teaser preview only.",
                    },
                },
                # Thread opener -> fetches /twitter/thread/8003 and /twitter/tweets/8003/comments
                {
                    "id_str": "8003",
                    "tweet_created_at": "2026-12-21T09:00:00.000000Z",
                    "full_text": "1/ How we cut sandbox cold-start latency from 900ms to 45ms 🧵",
                    "user": {"id_str": "40", "screen_name": "carol", "name": "Carol", "description": "Sandboxes"},
                    "favorite_count": 410,
                    "reply_count": 12,
                    "retweet_count": 30,
                    "quote_count": 5,
                    "conversation_id_str": "8003",
                },
            ],
            "next_cursor": "",
        }
        sd_article_md = "# FP8 Pipeline Engineering\n\n" + ("Detailed warp-level scheduling trace and roofline measurements. " * 25)
        sd_hydrated_note = {
            "id_str": "8001",
            "tweet_created_at": "2026-12-21T11:00:00.000000Z",
            "full_text": "Full SocialData hydrated Note Tweet: " + ("eviction policy trace " * 30),
            "user": {"id_str": "20", "screen_name": "alice", "name": "Alice"},
            "favorite_count": 320,
            "reply_count": 2,
            "conversation_id_str": "8001",
        }
        seen_urls: list[str] = []

        def _fake_get(url: str, *, params=None, headers=None, timeout=None, **_kwargs):
            self.assertEqual((headers or {}).get("Authorization"), f"Bearer {sd_key}")
            self.assertEqual((headers or {}).get("Accept"), "application/json")
            seen_urls.append(url)
            if url.endswith("/twitter/list/2122626655709729074/tweets"):
                cur = (params or {}).get("cursor") or ""
                return _make_response(200, sd_page_2 if cur == "sd_cur_2" else sd_page_1)
            if url.endswith("/twitter/tweets/8001"):
                return _make_response(200, sd_hydrated_note)
            if url.endswith("/v2/twitter/article/8002") or url.endswith("/twitter/article/8002"):
                return _make_response(404, {"status": "error", "message": "not found"})
            if url.endswith("/v2/twitter/article/987654"):
                return _make_response(
                    200,
                    {
                        "title": "FP8 Pipeline Engineering",
                        "markdown": sd_article_md,
                        "markdown_source": "blocks",
                    },
                )
            if url.endswith("/twitter/thread/8003"):
                return _make_response(
                    200,
                    {
                        "tweets": [
                            {
                                "id_str": "8004",
                                "tweet_created_at": "2026-12-21T09:02:00.000000Z",
                                "full_text": "2/ Replacing overlayfs diffing with pre-warmed ext4 snapshots saved 600ms.",
                                "user": {"id_str": "40", "screen_name": "carol", "name": "Carol"},
                                "conversation_id_str": "8003",
                                "in_reply_to_status_id_str": "8003",
                                "in_reply_to_screen_name": "carol",
                            }
                        ]
                    },
                )
            if url.endswith("/twitter/tweets/8002/comments"):
                return _make_response(200, {"tweets": []})
            if url.endswith("/twitter/tweets/8003/comments"):
                return _make_response(
                    200,
                    {
                        "tweets": [
                            {
                                "id_str": "8004",
                                "tweet_created_at": "2026-12-21T09:02:00.000000Z",
                                "full_text": "2/ Replacing overlayfs diffing with pre-warmed ext4 snapshots saved 600ms.",
                                "user": {"id_str": "40", "screen_name": "carol", "name": "Carol"},
                                "conversation_id_str": "8003",
                                "in_reply_to_status_id_str": "8003",
                                "in_reply_to_screen_name": "carol",
                            },
                            {
                                "id_str": "9001",
                                "tweet_created_at": "2026-12-21T09:10:00.000000Z",
                                "full_text": "@carol Did you hit page-cache eviction spikes under multi-tenant bursts?",
                                "user": {"id_str": "50", "screen_name": "critic", "name": "Critic"},
                                "favorite_count": 75,
                                "reply_count": 3,
                                "conversation_id_str": "8003",
                                "in_reply_to_status_id_str": "8003",
                                "in_reply_to_screen_name": "carol",
                            },
                        ]
                    },
                )
            raise AssertionError(f"Unexpected SocialData URL: {url}")

        fake_sess = MagicMock()
        fake_sess.get.side_effect = _fake_get
        with patch("builder_brief.x_fetcher.get_thread_session", return_value=fake_sess), patch(
            "builder_brief.x_fetcher.fetch_public_article_text", return_value=""
        ):
            rows, stats = fetch_x_list(
                "2122626655709729074",
                sd_key,
                provider="socialdata",
                now=now_dt,
            )

        self.assertEqual(stats["backend"], "socialdata")
        self.assertEqual(stats["dropped_rt"], 1)
        self.assertEqual(stats["hydrated_long_tweets"], 1)
        self.assertEqual(stats["enriched_articles"], 1)
        self.assertEqual(stats["enriched_threads"], 1)
        self.assertEqual(stats["enriched_replies"], 1)
        self.assertTrue(any(u.endswith("/v2/twitter/article/987654") for u in seen_urls))

        pinned_keys = {
            "id", "url", "author_handle", "author_name", "created_at", "created_ts",
            "text", "heat_score", "has_article", "article_title", "article_text",
            "article_total_chars", "article_truncated", "thread_parts", "quoted_tweet",
            "top_replies", "ext_urls", "ext_articles", "likes", "replies", "retweets",
            "quotes", "is_icymi", "is_repeat_ext",
        }
        for r in rows:
            self.assertEqual(set(r.keys()), pinned_keys)
            json.dumps(r)

        by_id = {r["id"]: r for r in rows}
        self.assertEqual(set(by_id.keys()), {"8001", "8002", "8003"})
        self.assertIn("Full SocialData hydrated Note Tweet:", by_id["8001"]["text"])
        self.assertEqual(by_id["8001"]["quoted_tweet"]["author_handle"], "bench_org")
        self.assertIn("https://bench.example.org/vllm", by_id["8001"]["ext_urls"])
        self.assertEqual(by_id["8002"]["article_title"], "FP8 Pipeline Engineering")
        self.assertIn("warp-level scheduling trace", by_id["8002"]["article_text"])
        self.assertEqual([p["id"] for p in by_id["8003"]["thread_parts"]], ["8004"])
        self.assertEqual([r["id"] for r in by_id["8003"]["top_replies"]], ["9001"])

        ctx = format_x_context(rows, stats)
        self.assertIn("X List / socialdata", ctx)
        self.assertIn("FP8 Pipeline Engineering", ctx)

    def test_x_api_v2_backend_lists_note_tweet_article_and_replies(self) -> None:
        from builder_brief.x_fetcher import fetch_x_list, format_x_context

        now_dt = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
        bearer = "xv2_test_bearer_token_77777"
        article_plain = "Official X API v2 inline article body. " * 30
        self.assertGreaterEqual(len(article_plain), 800)

        v2_list_payload = {
            "data": [
                # Retweet -> dropped
                {
                    "id": "9100",
                    "author_id": "u1",
                    "created_at": "2026-12-21T11:30:00.000Z",
                    "text": "RT @u2: old post",
                    "conversation_id": "9100",
                    "referenced_tweets": [{"type": "retweeted", "id": "9099"}],
                    "public_metrics": {"like_count": 0, "reply_count": 0, "retweet_count": 5, "quote_count": 0},
                },
                # Inline note_tweet + quoted tweet -> zero extra hydration call needed
                {
                    "id": "9101",
                    "author_id": "u1",
                    "created_at": "2026-12-21T11:00:00.000Z",
                    "text": "Short preview...",
                    "note_tweet": {
                        "text": "Complete inline Note Tweet body on kernel autotuning and compiler IR lowering passes.",
                        "entities": {
                            "urls": [{"url": "https://t.co/v2doc", "expanded_url": "https://docs.example.org/ir-lowering"}]
                        },
                    },
                    "conversation_id": "9101",
                    "referenced_tweets": [{"type": "quoted", "id": "9050"}],
                    "public_metrics": {"like_count": 280, "reply_count": 14, "retweet_count": 18, "quote_count": 3},
                },
                # Inline article.plain_text >= 800 chars -> zero article fetch call needed
                {
                    "id": "9102",
                    "author_id": "u2",
                    "created_at": "2026-12-21T10:00:00.000Z",
                    "text": "1/ Long-form article thread on inference routing 🧵",
                    "conversation_id": "9102",
                    "article": {
                        "id": "art_v2_1",
                        "title": "Inference Routing at Scale",
                        "plain_text": article_plain,
                        "preview_text": "Short preview.",
                    },
                    "public_metrics": {"like_count": 600, "reply_count": 22, "retweet_count": 45, "quote_count": 9},
                },
            ],
            "includes": {
                "users": [
                    {"id": "u1", "username": "alice", "name": "Alice", "description": "Compilers"},
                    {"id": "u2", "username": "bob", "name": "Bob", "description": "Inference"},
                    {"id": "u3", "username": "quoted_dev", "name": "Quoted Dev", "description": "Systems"},
                ],
                "tweets": [
                    {
                        "id": "9099",
                        "author_id": "u2",
                        "created_at": "2026-12-21T08:00:00.000Z",
                        "text": "Original retweeted text",
                    },
                    {
                        "id": "9050",
                        "author_id": "u3",
                        "created_at": "2026-12-21T09:00:00.000Z",
                        "text": "Original quoted benchmark numbers",
                    },
                ],
            },
            "meta": {"result_count": 3},
        }
        v2_thread_payload = {
            "data": [
                {
                    "id": "9103",
                    "author_id": "u2",
                    "created_at": "2026-12-21T10:02:00.000Z",
                    "text": "2/ Second part of the routing thread detailing tail-latency hedging.",
                    "conversation_id": "9102",
                    "in_reply_to_user_id": "u2",
                    "referenced_tweets": [{"type": "replied_to", "id": "9102"}],
                    "public_metrics": {"like_count": 90, "reply_count": 1, "retweet_count": 2, "quote_count": 0},
                }
            ],
            "includes": {"users": [{"id": "u2", "username": "bob", "name": "Bob"}]},
            "meta": {"result_count": 1},
        }
        v2_replies_payload = {
            "data": [
                {
                    "id": "9103",
                    "author_id": "u2",
                    "created_at": "2026-12-21T10:02:00.000Z",
                    "text": "2/ Second part of the routing thread detailing tail-latency hedging.",
                    "conversation_id": "9102",
                    "in_reply_to_user_id": "u2",
                    "referenced_tweets": [{"type": "replied_to", "id": "9102"}],
                    "public_metrics": {"like_count": 90, "reply_count": 1, "retweet_count": 2, "quote_count": 0},
                },
                {
                    "id": "9201",
                    "author_id": "u4",
                    "created_at": "2026-12-21T10:15:00.000Z",
                    "text": "@bob Hedge requests amplify GPU memory waste when queues are saturated.",
                    "conversation_id": "9102",
                    "in_reply_to_user_id": "u2",
                    "referenced_tweets": [{"type": "replied_to", "id": "9102"}],
                    "public_metrics": {"like_count": 120, "reply_count": 4, "retweet_count": 3, "quote_count": 0},
                },
            ],
            "includes": {
                "users": [
                    {"id": "u2", "username": "bob", "name": "Bob"},
                    {"id": "u4", "username": "reviewer", "name": "Reviewer"},
                ]
            },
            "meta": {"result_count": 2},
        }

        calls: list[tuple[str, dict]] = []

        def _fake_get(url: str, *, params=None, headers=None, timeout=None, **_kwargs):
            self.assertEqual((headers or {}).get("Authorization"), f"Bearer {bearer}")
            p = dict(params or {})
            calls.append((url, p))
            if url.endswith("/2/lists/2122626655709729074/tweets"):
                self.assertIn("note_tweet", p.get("tweet.fields", ""))
                self.assertIn("article", p.get("tweet.fields", ""))
                return _make_response(200, v2_list_payload)
            if url.endswith("/2/tweets/search/recent"):
                q = p.get("query", "")
                if "from:bob" in q:
                    return _make_response(200, v2_thread_payload)
                return _make_response(200, v2_replies_payload)
            raise AssertionError(f"Unexpected X API v2 URL: {url}")

        fake_sess = MagicMock()
        fake_sess.get.side_effect = _fake_get
        with patch("builder_brief.x_fetcher.get_thread_session", return_value=fake_sess), patch(
            "builder_brief.x_fetcher.fetch_public_article_text", return_value=""
        ):
            rows, stats = fetch_x_list(
                "2122626655709729074",
                bearer,
                provider="x_api_v2",
                now=now_dt,
            )

        self.assertEqual(stats["backend"], "x_api_v2")
        self.assertEqual(stats["dropped_rt"], 1)
        self.assertEqual(stats["hydrated_long_tweets"], 0)
        self.assertEqual(stats["enriched_articles"], 1)
        self.assertEqual(stats["enriched_threads"], 1)
        self.assertEqual(stats["enriched_replies"], 1)

        pinned_keys = {
            "id", "url", "author_handle", "author_name", "created_at", "created_ts",
            "text", "heat_score", "has_article", "article_title", "article_text",
            "article_total_chars", "article_truncated", "thread_parts", "quoted_tweet",
            "top_replies", "ext_urls", "ext_articles", "likes", "replies", "retweets",
            "quotes", "is_icymi", "is_repeat_ext",
        }
        for r in rows:
            self.assertEqual(set(r.keys()), pinned_keys)
            json.dumps(r)

        by_id = {r["id"]: r for r in rows}
        self.assertEqual(set(by_id.keys()), {"9101", "9102"})
        self.assertIn("Complete inline Note Tweet body", by_id["9101"]["text"])
        self.assertEqual(by_id["9101"]["quoted_tweet"]["author_handle"], "quoted_dev")
        self.assertIn("https://docs.example.org/ir-lowering", by_id["9101"]["ext_urls"])
        self.assertEqual(by_id["9102"]["article_title"], "Inference Routing at Scale")
        self.assertIn("Official X API v2 inline article body.", by_id["9102"]["article_text"])
        self.assertEqual([p["id"] for p in by_id["9102"]["thread_parts"]], ["9103"])
        self.assertEqual([r["id"] for r in by_id["9102"]["top_replies"]], ["9201"])

        ctx = format_x_context(rows, stats)
        self.assertIn("X List / x_api_v2", ctx)
        self.assertIn("Inference Routing at Scale", ctx)

    def test_resolve_x_credentials_priority_and_http_410_guidance(self) -> None:
        from builder_brief.x_fetcher import fetch_x_list
        from builder_brief.x_providers import resolve_x_credentials

        self.assertEqual(resolve_x_credentials({}), ("", ""))
        self.assertEqual(
            resolve_x_credentials(
                {
                    "SOCIALDATA_API_KEY": "sd_key",
                    "X_BEARER_TOKEN": "xb_tok",
                    "TWITTERAPI_IO_KEY": "tw_key",
                }
            ),
            ("socialdata", "sd_key"),
        )
        self.assertEqual(
            resolve_x_credentials(
                {
                    "X_BEARER_TOKEN": "xb_tok",
                    "TWITTERAPI_IO_KEY": "tw_key",
                }
            ),
            ("x_api_v2", "xb_tok"),
        )
        self.assertEqual(
            resolve_x_credentials({"TWITTERAPI_IO_KEY": "tw_key"}),
            ("twitterapi_io", "tw_key"),
        )
        self.assertEqual(
            resolve_x_credentials(
                {
                    "X_API_PROVIDER": "x_api_v2",
                    "SOCIALDATA_API_KEY": "sd_key",
                    "X_BEARER_TOKEN": "xb_tok",
                }
            ),
            ("x_api_v2", "xb_tok"),
        )
        self.assertEqual(
            resolve_x_credentials(
                {
                    "X_API_PROVIDER": "auto",
                    "SOCIALDATA_API_KEY": "sd_key",
                }
            ),
            ("socialdata", "sd_key"),
        )
        # Explicit api_key without provider stays backwards compatible on twitterapi_io
        self.assertEqual(
            resolve_x_credentials({"SOCIALDATA_API_KEY": "sd_key"}, api_key="legacy_key"),
            ("twitterapi_io", "legacy_key"),
        )

        gone_resp = MagicMock()
        gone_resp.status_code = 410
        gone_resp.text = "Gone: API endpoint retired"
        sess = MagicMock()
        sess.get.return_value = gone_resp
        with patch("builder_brief.x_fetcher.get_thread_session", return_value=sess):
            with self.assertRaises(RuntimeError) as ctx:
                fetch_x_list("2122626655709729074", "legacy_key", enrich_details=False)
        msg = str(ctx.exception)
        self.assertIn("410", msg)
        self.assertIn("SOCIALDATA_API_KEY", msg)
        self.assertIn("X_BEARER_TOKEN", msg)

    def test_socialdata_reply_failures_never_starve_articles_or_threads(self) -> None:
        from builder_brief.x_fetcher import fetch_x_list

        now_dt = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
        sd_key = "sd_stage_isolation_key_999"
        art_md = "# Top AI Papers\n\n" + ("Concrete ablations and kernel throughput metrics. " * 25)
        call_order: list[str] = []

        sd_page = {
            "tweets": [
                {
                    "id_str": "7001",
                    "tweet_created_at": "2026-12-21T10:00:00.000000Z",
                    "full_text": "Weekly X Article roundup https://t.co/art7001",
                    "user": {"id_str": "1", "screen_name": "dair_ai", "name": "DAIR.AI"},
                    "favorite_count": 600,
                    "reply_count": 20,
                    "retweet_count": 100,
                    "conversation_id_str": "7001",
                    "entities": {"urls": [{"url": "https://t.co/art7001", "expanded_url": "https://x.com/i/article/700100"}]},
                    "article": {"id": "700100", "title": "Top AI Papers", "preview_text": "Preview only."},
                },
                {
                    "id_str": "7002",
                    "tweet_created_at": "2026-12-21T09:00:00.000000Z",
                    "full_text": "1/ Production thread on inference scheduling 🧵",
                    "user": {"id_str": "2", "screen_name": "semianalysis", "name": "SemiAnalysis"},
                    "favorite_count": 500,
                    "reply_count": 15,
                    "retweet_count": 60,
                    "conversation_id_str": "7002",
                },
            ],
            "next_cursor": "",
        }

        def _fake_get(url: str, *, params=None, headers=None, timeout=None, **_kwargs):
            if url.endswith("/twitter/list/2122626655709729074/tweets"):
                return _make_response(200, sd_page)
            if url.endswith("/v2/twitter/article/7001"):
                call_order.append("article")
                return _make_response(200, {"title": "Top AI Papers", "markdown": art_md})
            if url.endswith("/twitter/thread/7002"):
                call_order.append("thread")
                return _make_response(
                    200,
                    {
                        "tweets": [
                            {
                                "id_str": "7003",
                                "tweet_created_at": "2026-12-21T09:02:00.000000Z",
                                "full_text": "2/ Second part with disaggregated prefill numbers.",
                                "user": {"id_str": "2", "screen_name": "semianalysis", "name": "SemiAnalysis"},
                                "conversation_id_str": "7002",
                                "in_reply_to_status_id_str": "7002",
                                "in_reply_to_screen_name": "semianalysis",
                            }
                        ]
                    },
                )
            if url.endswith("/comments"):
                call_order.append("comments")
                return _make_response(500, {"status": "error", "message": "temporary upstream failure"})
            if url.endswith("/twitter/search"):
                call_order.append("search_fallback")
                return _make_response(500, {"status": "error", "message": "temporary upstream failure"})
            raise AssertionError(f"Unexpected URL: {url}")

        fake_sess = MagicMock()
        fake_sess.get.side_effect = _fake_get
        with patch("builder_brief.x_fetcher.get_thread_session", return_value=fake_sess), patch(
            "builder_brief.x_providers.time.sleep", return_value=None
        ), patch("builder_brief.x_fetcher.time.sleep", return_value=None), patch(
            "builder_brief.x_fetcher.fetch_public_article_text", return_value=""
        ):
            rows, stats = fetch_x_list(
                "2122626655709729074",
                sd_key,
                provider="socialdata",
                now=now_dt,
            )

        self.assertEqual(stats["enriched_articles"], 1)
        self.assertEqual(stats["enriched_threads"], 1)
        self.assertEqual(stats["enriched_replies"], 0)
        by_id = {r["id"]: r for r in rows}
        self.assertIn("Concrete ablations", by_id["7001"]["article_text"])
        self.assertEqual([p["id"] for p in by_id["7002"]["thread_parts"]], ["7003"])
        # Stage 1 (article + thread) must complete strictly before Stage 2 (comments + search fallback)
        first_comment_idx = call_order.index("comments")
        self.assertLess(call_order.index("article"), first_comment_idx)
        self.assertLess(call_order.index("thread"), first_comment_idx)
        self.assertIn("search_fallback", call_order)

    def test_socialdata_comments_fallback_to_conversation_search_and_long_quote_and_reply(self) -> None:
        from builder_brief.x_content import extract_quoted_tweet_info
        from builder_brief.x_fetcher import fetch_x_list

        now_dt = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)
        sd_key = "sd_search_fallback_key_888"
        long_quote = "Detailed policy statement " * 45  # > 1000 chars (would be clipped at old 600 cap)
        long_reply = "Empirical benchmark breakdown with latency traces " * 14  # > 600 chars (would be clipped at old 400 cap)
        self.assertGreater(len(long_quote), 1000)
        self.assertGreater(len(long_reply), 600)

        q_info = extract_quoted_tweet_info(
            {
                "quoted_status": {
                    "id_str": "555",
                    "full_text": long_quote,
                    "user": {"screen_name": "author_q", "name": "Author Q"},
                }
            }
        )
        assert q_info is not None
        self.assertGreater(len(q_info["text"]), 900)

        sd_page = {
            "tweets": [
                {
                    "id_str": "7101",
                    "tweet_created_at": "2026-12-21T10:00:00.000000Z",
                    "full_text": "Sharing our disaggregated serving measurements from production.",
                    "user": {"id_str": "11", "screen_name": "infra_eng", "name": "Infra Eng"},
                    "favorite_count": 400,
                    "reply_count": 15,
                    "retweet_count": 30,
                    "conversation_id_str": "7101",
                }
            ],
            "next_cursor": "",
        }
        seen_search_params: list[dict] = []

        def _fake_get(url: str, *, params=None, headers=None, timeout=None, **_kwargs):
            if url.endswith("/twitter/list/2122626655709729074/tweets"):
                return _make_response(200, sd_page)
            if url.endswith("/twitter/tweets/7101/comments"):
                return _make_response(500, {"status": "error", "message": "temporary upstream failure"})
            if url.endswith("/twitter/search"):
                seen_search_params.append(dict(params or {}))
                return _make_response(
                    200,
                    {
                        "tweets": [
                            {
                                "id_str": "7199",
                                "tweet_created_at": "2026-12-21T10:05:00.000000Z",
                                "full_text": f"@infra_eng {long_reply}",
                                "user": {"id_str": "12", "screen_name": "reviewer", "name": "Reviewer"},
                                "favorite_count": 88,
                                "reply_count": 4,
                                "conversation_id_str": "7101",
                                "in_reply_to_status_id_str": "7101",
                                "in_reply_to_screen_name": "infra_eng",
                            }
                        ]
                    },
                )
            raise AssertionError(f"Unexpected URL: {url}")

        fake_sess = MagicMock()
        fake_sess.get.side_effect = _fake_get
        with patch("builder_brief.x_fetcher.get_thread_session", return_value=fake_sess), patch(
            "builder_brief.x_providers.time.sleep", return_value=None
        ), patch("builder_brief.x_fetcher.time.sleep", return_value=None):
            rows, stats = fetch_x_list(
                "2122626655709729074",
                sd_key,
                provider="socialdata",
                now=now_dt,
            )

        self.assertEqual(stats["enriched_replies"], 1)
        self.assertEqual(seen_search_params[0]["query"], "conversation_id:7101")
        self.assertEqual(seen_search_params[0]["type"], "Top")
        rep_text = rows[0]["top_replies"][0]["text"]
        self.assertGreater(len(rep_text), 500)

    def test_x_api_v2_preserves_short_inline_article_and_socialdata_article_falls_back_across_ids_and_v1(self) -> None:
        import requests
        from builder_brief.x_fetcher import fetch_x_list

        now_dt = datetime(2026, 12, 21, 12, 0, 0, tzinfo=timezone.utc)

        # 1. X API v2 short inline article (< 800 chars) must NOT be wiped to empty string
        short_body = "Concise engineering note under 800 characters explaining our kernel scheduling change."
        v2_sess = MagicMock()
        v2_sess.get.return_value = _make_response(
            200,
            {
                "data": [
                    {
                        "id": "8101",
                        "author_id": "u1",
                        "conversation_id": "8101",
                        "created_at": "2026-12-21T10:00:00Z",
                        "text": "Short X Article https://x.com/i/article/99001",
                        "article": {"title": "Short Architecture Note", "plain_text": short_body},
                        "public_metrics": {"like_count": 200, "reply_count": 2, "retweet_count": 10, "quote_count": 3},
                    }
                ],
                "includes": {"users": [{"id": "u1", "username": "karpathy", "name": "Andrej"}]},
                "meta": {},
            },
        )
        with patch("builder_brief.x_fetcher.get_thread_session", return_value=v2_sess):
            v2_rows, _ = fetch_x_list("2122626655709729074", "xv2_tok", provider="x_api_v2", now=now_dt)
        self.assertEqual(len(v2_rows), 1)
        self.assertTrue(v2_rows[0]["has_article"])
        self.assertEqual(v2_rows[0]["article_text"], short_body)

        # 2. SocialData article probe falls back from tweet_id error (500) to _article_id AND v2 error -> v1
        seen_article_urls: list[str] = []

        def _sd_get(url: str, headers=None, params=None, timeout=None):
            if "/twitter/list/" in url:
                return _make_response(
                    200,
                    {
                        "tweets": [
                            {
                                "id_str": "8201",
                                "tweet_created_at": "2026-12-21T10:00:00.000000Z",
                                "full_text": "Read full writeup https://t.co/art1",
                                "user": {"id_str": "u2", "screen_name": "builder", "name": "Builder"},
                                "favorite_count": 300,
                                "reply_count": 2,
                                "entities": {
                                    "urls": [
                                        {
                                            "url": "https://t.co/art1",
                                            "expanded_url": "https://x.com/i/article/99887766",
                                        }
                                    ]
                                },
                            }
                        ]
                    },
                )
            if "/article/" in url:
                seen_article_urls.append(url)
                if url.endswith("/v2/twitter/article/8201"):
                    raise requests.Timeout("v2 timed out")
                if url.endswith("/twitter/article/8201"):
                    return _make_response(500, {"error": "tweet_id lookup failed"})
                if url.endswith("/v2/twitter/article/99887766"):
                    return _make_response(200, {"title": "Empty v2"})
                if url.endswith("/twitter/article/99887766"):
                    return _make_response(
                        200,
                        {"article": {"title": "Recovered Article", "plain_text": "Recovered body via _article_id v1 fallback. " * 25}},
                    )
            raise AssertionError(f"Unexpected URL: {url}")

        sd_sess = MagicMock()
        sd_sess.get.side_effect = _sd_get
        with patch("builder_brief.x_fetcher.get_thread_session", return_value=sd_sess), patch(
            "builder_brief.x_providers.time.sleep", return_value=None
        ):
            sd_rows, sd_stats = fetch_x_list("2122626655709729074", "15744|sd_key", provider="socialdata", now=now_dt)

        self.assertEqual(sd_stats["enriched_articles"], 1)
        self.assertIn("Recovered body via _article_id v1 fallback", sd_rows[0]["article_text"])
        self.assertTrue(any(u.endswith("/twitter/article/99887766") for u in seen_article_urls))

    def test_socialdata_thread_5xx_fallback_silent_start_probe_html_unescape_and_ref_links(self) -> None:
        from builder_brief.x_content import expand_tweet_text
        from builder_brief.x_fetcher import fetch_x_list, format_x_context

        # 1. HTML entities unescaped cleanly
        unescaped = expand_tweet_text(
            "Healthcare &amp; Medical Index &gt; 70 for @A &amp; @B https://t.co/x1",
            [("https://t.co/x1", "https://example.org/report")],
        )
        self.assertIn("Healthcare & Medical Index > 70 for @A & @B", unescaped)
        self.assertNotIn("&amp;", unescaped)
        self.assertIn("https://example.org/report", unescaped)

        # 2. High-reply silent-start post (no '1/' or spool cue) probes /twitter/thread/{id},
        #    falls back on HTTP 500 to /twitter/search (conversation_id:... from:...),
        #    and surfaces [Referenced Links] cleanly without breaking the 24-key row schema.
        now_dt = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
        sd_page = {
            "tweets": [
                {
                    "id_str": "9501",
                    "tweet_created_at": "2026-12-24T10:00:00.000000Z",
                    "full_text": "How our team uses Claude Code in production this year.",
                    "user": {"id_str": "99", "screen_name": "bcherny", "name": "Boris Cherny"},
                    "favorite_count": 2500,
                    "reply_count": 120,
                    "retweet_count": 300,
                    "conversation_id_str": "9501",
                }
            ],
            "next_cursor": "",
        }
        seen_thread_search: list[dict] = []

        def _fake_get(url: str, *, params=None, headers=None, timeout=None, **_kwargs):
            if url.endswith("/twitter/list/2122626655709729074/tweets"):
                return _make_response(200, sd_page)
            if url.endswith("/twitter/thread/9501"):
                return _make_response(500, {"error": "thread endpoint down"})
            if url.endswith("/twitter/tweets/9501/comments"):
                return _make_response(200, {"tweets": []})
            if url.endswith("/twitter/search"):
                p = dict(params or {})
                seen_thread_search.append(p)
                return _make_response(
                    200,
                    {
                        "tweets": [
                            {
                                "id_str": "9502",
                                "tweet_created_at": "2026-12-24T10:01:00.000000Z",
                                "full_text": "1/ Auto mode &amp; docs: https://t.co/doc9502",
                                "user": {"id_str": "99", "screen_name": "bcherny", "name": "Boris Cherny"},
                                "conversation_id_str": "9501",
                                "in_reply_to_status_id_str": "9501",
                                "in_reply_to_screen_name": "bcherny",
                                "entities": {
                                    "urls": [
                                        {
                                            "url": "https://t.co/doc9502",
                                            "expanded_url": "https://claude.com/docs/auto-mode",
                                        }
                                    ]
                                },
                            },
                            {
                                "id_str": "9503",
                                "tweet_created_at": "2026-12-24T10:02:00.000000Z",
                                "full_text": "2/ Companion repo: https://t.co/repo9503",
                                "user": {"id_str": "99", "screen_name": "bcherny", "name": "Boris Cherny"},
                                "conversation_id_str": "9501",
                                "in_reply_to_status_id_str": "9502",
                                "in_reply_to_screen_name": "bcherny",
                                "entities": {
                                    "urls": [
                                        {
                                            "url": "https://t.co/repo9503",
                                            "expanded_url": "https://github.com/org/verify-skill",
                                        }
                                    ]
                                },
                            },
                        ]
                    },
                )
            raise AssertionError(f"Unexpected URL: {url}")

        fake_sess = MagicMock()
        fake_sess.get.side_effect = _fake_get
        with patch("builder_brief.x_fetcher.get_thread_session", return_value=fake_sess), patch(
            "builder_brief.x_providers.time.sleep", return_value=None
        ), patch("builder_brief.x_fetcher.time.sleep", return_value=None), patch(
            "builder_brief.x_fetcher.fetch_public_article_text", return_value=""
        ):
            rows, stats = fetch_x_list(
                "2122626655709729074",
                "sd_thread_fb_key",
                provider="socialdata",
                now=now_dt,
            )

        self.assertEqual(stats["enriched_threads"], 1)
        self.assertTrue(
            any(
                p.get("query") == "conversation_id:9501 from:bcherny" and p.get("type") == "Latest"
                for p in seen_thread_search
            ),
            seen_thread_search,
        )
        self.assertEqual([p["id"] for p in rows[0]["thread_parts"]], ["9502", "9503"])
        self.assertIn("Auto mode & docs:", rows[0]["thread_parts"][0]["text"])
        self.assertNotIn("&amp;", rows[0]["thread_parts"][0]["text"])
        ctx = format_x_context(rows, stats)
        self.assertIn("[Referenced Links", ctx)
        self.assertIn("https://claude.com/docs/auto-mode", ctx)
        self.assertIn("https://github.com/org/verify-skill", ctx)

        from builder_brief.x_content import looks_like_thread_start

        self.assertTrue(looks_like_thread_start("Updated workflow. Here goes."))
        self.assertTrue(looks_like_thread_start("Full breakdown below"))


if __name__ == "__main__":
    unittest.main()
