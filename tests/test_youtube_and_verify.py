from __future__ import annotations

import json
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch


def _make_watch_html(
    *,
    video_id: str,
    title: str = "Deep Systems Talk",
    author: str = "Builder Channel",
    duration_seconds: int = 1000,
    description: str = "",
    view_count: int = 12345,
    like_count: int | None = 678,
    pad_bytes: int = 55_000,
) -> str:
    player_obj = {
        "videoDetails": {
            "videoId": video_id,
            "title": title,
            "lengthSeconds": str(duration_seconds),
            "shortDescription": description,
            "author": author,
            "viewCount": str(view_count),
        }
    }
    initial_data = {}
    if like_count is not None:
        initial_data = {
            "contents": {
                "twoColumnWatchNextResults": {
                    "results": {
                        "results": {
                            "contents": [
                                {
                                    "videoPrimaryInfoRenderer": {
                                        "videoActions": {
                                            "menuRenderer": {
                                                "topLevelButtons": [
                                                    {
                                                        "segmentedLikeDislikeButtonViewModel": {
                                                            "likeButtonViewModel": {
                                                                "likeButtonViewModel": {
                                                                    "likeCount": like_count
                                                                }
                                                            }
                                                        }
                                                    }
                                                ]
                                            }
                                        }
                                    }
                                }
                            ]
                        }
                    }
                }
            }
        }
    head = (
        "<html><head><title>YouTube</title></head><body>"
        f"<script>var ytInitialPlayerResponse = {json.dumps(player_obj)};</script>"
        f"<script>var ytInitialData = {json.dumps(initial_data)};</script>"
    )
    tail = "</body></html>"
    needed = max(0, pad_bytes - len(head.encode("utf-8")) - len(tail.encode("utf-8")))
    return head + (" " * needed) + tail


def _make_http_resp(status_code: int, *, text: str = "", json_data: object | None = None) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    if json_data is not None:
        resp.text = json.dumps(json_data)
        resp.content = resp.text.encode("utf-8")
        resp.json.return_value = json_data
    else:
        resp.text = text
        resp.content = text.encode("utf-8")
    return resp


class _FakeTranscript:
    def __init__(self, language_code: str, *, is_generated: bool, snippets: list[object]) -> None:
        self.language_code = language_code
        self.language = language_code
        self.is_generated = is_generated
        self._snippets = snippets

    def fetch(self) -> list[object]:
        return self._snippets


class _FakeTranscriptList:
    def __init__(self, tracks: list[_FakeTranscript]) -> None:
        self._tracks = tracks

    def __iter__(self):
        return iter(self._tracks)


@dataclass
class _FakeSnippet:
    text: str
    start: float
    duration: float


class YoutubeAndVerifyTests(unittest.TestCase):
    def test_extract_video_id_and_parse_official_chapters(self) -> None:
        from builder_brief.youtube_transcript import (
            extract_video_id,
            fetch_watch_metadata,
            parse_chapters_from_description,
        )

        self.assertEqual(extract_video_id("https://youtu.be/dQw4w9WgXcQ"), "dQw4w9WgXcQ")
        self.assertEqual(extract_video_id("https://youtu.be/dQw4w9WgXcQ?t=42&si=abc"), "dQw4w9WgXcQ")
        self.assertEqual(extract_video_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=120s"), "dQw4w9WgXcQ")
        self.assertEqual(extract_video_id("https://m.youtube.com/watch?app=desktop&v=dQw4w9WgXcQ"), "dQw4w9WgXcQ")
        self.assertEqual(extract_video_id("https://www.youtube.com/shorts/dQw4w9WgXcQ"), "dQw4w9WgXcQ")
        self.assertEqual(extract_video_id("https://www.youtube.com/embed/dQw4w9WgXcQ"), "dQw4w9WgXcQ")
        self.assertEqual(extract_video_id("https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ"), "dQw4w9WgXcQ")
        self.assertEqual(extract_video_id("dQw4w9WgXcQ"), "dQw4w9WgXcQ")

        self.assertIsNone(extract_video_id("https://example.com/watch?v=dQw4w9WgXcQ"))
        self.assertIsNone(extract_video_id("https://www.youtube.com/@AndrejKarpathy"))
        self.assertIsNone(extract_video_id("not-a-valid-video"))
        self.assertIsNone(extract_video_id(""))

        desc = (
            "Episode notes and links (see note 1:23).\n"
            "1. 00:00 Intro\n"
            "2. 14:22 Architecture\n"
            "3. 1:05:10 Q&A\n"
            "Subscribe for more!"
        )
        chapters = parse_chapters_from_description(desc)
        self.assertEqual(
            chapters,
            [
                {"title": "Intro", "start_seconds": 0, "timestamp": "00:00"},
                {"title": "Architecture", "start_seconds": 862, "timestamp": "14:22"},
                {"title": "Q&A", "start_seconds": 3910, "timestamp": "1:05:10"},
            ],
        )

        # Reject non-monotonic timestamp sequence and single-timestamp descriptions
        self.assertEqual(parse_chapters_from_description("00:00 Intro\n20:00 Late\n10:00 Early"), [])
        self.assertEqual(parse_chapters_from_description("00:00 Only one chapter"), [])
        # Filter out-of-bounds chapters when duration_seconds is known
        bounded = parse_chapters_from_description(desc, duration_seconds=2000)
        self.assertEqual(len(bounded), 2)
        self.assertEqual(bounded[-1]["start_seconds"], 862)

        # Watch page metadata & < 50KB soft-throttle detection
        full_html = _make_watch_html(
            video_id="dQw4w9WgXcQ",
            title="Systems Architecture",
            author="Builder Pod",
            duration_seconds=4500,
            description=desc,
            view_count=50000,
            like_count=1200,
            pad_bytes=55_000,
        )
        small_shell = "<html><body>Please enable JS</body></html>"
        session = MagicMock()
        session.get.side_effect = [
            _make_http_resp(200, text=full_html),
            _make_http_resp(200, text=small_shell),
        ]
        with patch("builder_brief.youtube_transcript.get_thread_session", return_value=session):
            meta_ok = fetch_watch_metadata("dQw4w9WgXcQ")
            meta_throttled = fetch_watch_metadata("dQw4w9WgXcQ")

        self.assertFalse(meta_ok["throttled"])
        self.assertEqual(meta_ok["title"], "Systems Architecture")
        self.assertEqual(meta_ok["duration_seconds"], 4500)
        self.assertEqual(len(meta_ok["chapters"]), 3)
        self.assertEqual(meta_ok["like_count"], 1200)
        self.assertTrue(meta_throttled["throttled"])
        self.assertEqual(meta_throttled["duration_seconds"], 0)

    def test_transcript_coverage_gate_switches_source_and_fails_when_both_partial(self) -> None:
        from builder_brief.youtube_transcript import (
            COVERAGE_THRESHOLD,
            TranscriptError,
            fetch_transcript,
        )

        self.assertEqual(COVERAGE_THRESHOLD, 0.90)
        vid = "covGate1234"
        watch_html = _make_watch_html(video_id=vid, title="Coverage Test", duration_seconds=1000)

        # Free source stops at 550s (55% < 90%) using v1.x dataclass snippets
        free_partial = _FakeTranscriptList(
            [
                _FakeTranscript(
                    "en",
                    is_generated=False,
                    snippets=[
                        _FakeSnippet(text="Opening discussion about CUDA kernels.", start=0.0, duration=10.0),
                        _FakeSnippet(text="Halfway cut off point here.", start=540.0, duration=10.0),
                    ],
                )
            ]
        )
        # Paid source covers 950s (95% >= 90%)
        paid_full_payload = [
            {
                "id": vid,
                "tracks": [
                    {
                        "languageCode": "en",
                        "transcript": [
                            {"text": "Opening discussion about CUDA kernels.", "start": "0.0", "dur": "10.0"},
                            {"text": "Closing remarks and Q&A summary.", "start": "940.0", "dur": "10.0"},
                        ],
                    }
                ],
            }
        ]

        session = MagicMock()
        session.get.return_value = _make_http_resp(200, text=watch_html)
        session.post.return_value = _make_http_resp(200, json_data=paid_full_payload)

        api_instance = MagicMock()
        api_instance.list.return_value = free_partial
        api_cls = MagicMock(return_value=api_instance)
        del api_cls.list_transcripts  # simulate youtube-transcript-api v1.x

        with patch("builder_brief.youtube_transcript.get_thread_session", return_value=session):
            with patch("builder_brief.youtube_transcript.YouTubeTranscriptApi", api_cls):
                res = fetch_transcript(
                    f"https://youtu.be/{vid}",
                    prefer_free=True,
                    paid_api_key="yt_paid_secret_999",
                )

        self.assertEqual(res["source"], "paid")
        self.assertGreaterEqual(res["coverage"], 0.90)
        self.assertIn("Closing remarks", res["transcript"])
        self.assertFalse(res["cached"])
        # Verify paid Basic auth header used
        post_kwargs = session.post.call_args.kwargs
        self.assertEqual(post_kwargs["headers"]["Authorization"], "Basic yt_paid_secret_999")

        # Now both free (55%) and paid (60%) fail coverage gate -> must raise TranscriptError
        paid_partial_payload = [
            {
                "id": vid,
                "tracks": [
                    {
                        "languageCode": "en",
                        "transcript": [
                            {"text": "Opening segment.", "start": 0.0, "duration": 10.0},
                            {"text": "Paid also truncated at 60%.", "start": 590.0, "duration": 10.0},
                        ],
                    }
                ],
            }
        ]
        session.get.return_value = _make_http_resp(200, text=watch_html)
        session.post.return_value = _make_http_resp(200, json_data=paid_partial_payload)

        with patch("builder_brief.youtube_transcript.get_thread_session", return_value=session):
            with patch("builder_brief.youtube_transcript.YouTubeTranscriptApi", api_cls):
                with self.assertRaises(TranscriptError) as ctx:
                    fetch_transcript(vid, prefer_free=True, paid_api_key="yt_paid_secret_999")
        self.assertIn("coverage", str(ctx.exception).lower())

        # Also check v0.6.x API compatibility + non-English video fallback
        v06_cls = SimpleNamespace(
            list_transcripts=MagicMock(
                return_value=_FakeTranscriptList(
                    [
                        _FakeTranscript(
                            "zh-Hans",
                            is_generated=False,
                            snippets=[
                                {"text": "大家好，今天聊模型推理优化。", "start": 0.0, "duration": 12.0},
                                {"text": "最后总结关键基准测试结果。", "start": 940.0, "duration": 10.0},
                            ],
                        )
                    ]
                )
            )
        )
        session.get.return_value = _make_http_resp(200, text=watch_html)
        with patch("builder_brief.youtube_transcript.get_thread_session", return_value=session):
            with patch("builder_brief.youtube_transcript.YouTubeTranscriptApi", v06_cls):
                zh_res = fetch_transcript(vid, prefer_free=True)
        self.assertEqual(zh_res["source"], "free")
        self.assertEqual(zh_res["language"], "zh-Hans")
        self.assertGreaterEqual(zh_res["coverage"], 0.90)

        # prefer_free=False tries paid first and falls back to free without leaking paid_api_key
        session.post.side_effect = RuntimeError("timeout with token yt_paid_secret_999")
        session.get.return_value = _make_http_resp(200, text=watch_html)
        full_free_v1 = _FakeTranscriptList(
            [
                _FakeTranscript(
                    "en",
                    is_generated=False,
                    snippets=[
                        {"text": "Opening talk.", "start": 0.0, "duration": 10.0},
                        {"text": "Closing talk.", "start": 940.0, "duration": 10.0},
                    ],
                )
            ]
        )
        api_instance.list.return_value = full_free_v1
        with patch("builder_brief.youtube_transcript.get_thread_session", return_value=session):
            with patch("builder_brief.youtube_transcript.YouTubeTranscriptApi", api_cls):
                fallback_res = fetch_transcript(vid, prefer_free=False, paid_api_key="yt_paid_secret_999")
        self.assertEqual(fallback_res["source"], "free")
        session.post.side_effect = None

        # Verify secret masked if both paid error and free fail
        session.post.return_value = _make_http_resp(500, text="bad auth yt_paid_secret_999")
        api_instance.list.return_value = free_partial
        with patch("builder_brief.youtube_transcript.get_thread_session", return_value=session):
            with patch("builder_brief.youtube_transcript.YouTubeTranscriptApi", api_cls):
                with self.assertRaises(TranscriptError) as err_ctx:
                    fetch_transcript(vid, prefer_free=False, paid_api_key="yt_paid_secret_999")
        self.assertNotIn("yt_paid_secret_999", str(err_ctx.exception))

    def test_language_spoof_gate_rejects_mislabeled_non_latin_en_track(self) -> None:
        from builder_brief.youtube_transcript import (
            LATIN_RATIO_THRESHOLD,
            TranscriptError,
            fetch_transcript,
        )

        self.assertEqual(LATIN_RATIO_THRESHOLD, 0.60)
        vid = "spoofVid123"
        watch_html = _make_watch_html(video_id=vid, title="Spoof Test", duration_seconds=600)

        # Free source returns Arabic/Cyrillic text mislabeled as 'en'
        spoofed_free = _FakeTranscriptList(
            [
                _FakeTranscript(
                    "en",
                    is_generated=True,
                    snippets=[
                        {"text": "مرحبا بكم في هذا اللقاء التقني حول الذكاء الاصطناعي", "start": 0.0, "duration": 10.0},
                        {"text": "Привет всем добро пожаловать на наш технический подкаст", "start": 560.0, "duration": 10.0},
                    ],
                )
            ]
        )
        paid_english = [
            {
                "id": vid,
                "tracks": [
                    {
                        "languageCode": "en",
                        "transcript": [
                            {"text": "Welcome to our technical podcast on inference kernels.", "start": 0.0, "duration": 10.0},
                            {"text": "Thanks for tuning in to the architecture breakdown.", "start": 570.0, "duration": 10.0},
                        ],
                    }
                ],
            }
        ]

        session = MagicMock()
        session.get.return_value = _make_http_resp(200, text=watch_html)
        session.post.return_value = _make_http_resp(200, json_data=paid_english)

        api_instance = MagicMock()
        api_instance.list.return_value = spoofed_free
        api_cls = MagicMock(return_value=api_instance)
        del api_cls.list_transcripts

        with patch("builder_brief.youtube_transcript.get_thread_session", return_value=session):
            with patch("builder_brief.youtube_transcript.YouTubeTranscriptApi", api_cls):
                res = fetch_transcript(vid, prefer_free=True, paid_api_key="paid_key_abc")

        self.assertEqual(res["source"], "paid")
        self.assertEqual(res["language"], "en")
        self.assertIn("inference kernels", res["transcript"])

        # Without paid fallback, spoofed 'en' track must fail explicitly
        session.get.return_value = _make_http_resp(200, text=watch_html)
        with patch("builder_brief.youtube_transcript.get_thread_session", return_value=session):
            with patch("builder_brief.youtube_transcript.YouTubeTranscriptApi", api_cls):
                with self.assertRaises(TranscriptError):
                    fetch_transcript(vid, prefer_free=True, paid_api_key="")

    def test_transcript_disk_cache_reused_without_refetch(self) -> None:
        from builder_brief.youtube_transcript import fetch_transcript

        vid = "cacheVid123"
        watch_html = _make_watch_html(
            video_id=vid,
            title="Cached Episode",
            author="Latent Space",
            duration_seconds=300,
            description="00:00 Intro\n02:30 Core",
        )
        free_ok = _FakeTranscriptList(
            [
                _FakeTranscript(
                    "en",
                    is_generated=False,
                    snippets=[
                        {"text": "Hello builders.", "start": 0.0, "duration": 5.0},
                        {"text": "Core architecture details.", "start": 150.0, "duration": 5.0},
                        {"text": "Wrap up.", "start": 285.0, "duration": 5.0},
                    ],
                )
            ]
        )
        api_instance = MagicMock()
        api_instance.list.return_value = free_ok
        api_cls = MagicMock(return_value=api_instance)
        del api_cls.list_transcripts

        session = MagicMock()
        session.get.return_value = _make_http_resp(200, text=watch_html)

        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp) / "cache" / "transcripts"
            with patch("builder_brief.youtube_transcript.get_thread_session", return_value=session):
                with patch("builder_brief.youtube_transcript.YouTubeTranscriptApi", api_cls):
                    first = fetch_transcript(vid, cache_dir=cache_dir)

            self.assertFalse(first["cached"])
            self.assertTrue((cache_dir / f"{vid}.json").is_file())
            self.assertEqual(session.get.call_count, 1)
            self.assertEqual(api_instance.list.call_count, 1)

            # Second call must perform ZERO network calls
            session_2 = MagicMock()
            session_2.get.side_effect = AssertionError("Network watch fetch called on cache hit")
            api_cls_2 = MagicMock(side_effect=AssertionError("Transcript API called on cache hit"))

            with patch("builder_brief.youtube_transcript.get_thread_session", return_value=session_2):
                with patch("builder_brief.youtube_transcript.YouTubeTranscriptApi", api_cls_2):
                    second = fetch_transcript(vid, cache_dir=cache_dir)

            self.assertTrue(second["cached"])
            self.assertEqual(second["video_id"], vid)
            self.assertEqual(second["title"], "Cached Episode")
            self.assertEqual(second["transcript"], first["transcript"])
            session_2.get.assert_not_called()
            api_cls_2.assert_not_called()

    def test_build_chapter_buckets_uses_official_chapters_or_minute_anchors(self) -> None:
        from builder_brief.youtube_transcript import build_chapter_buckets

        transcript = "\n".join(
            [
                "[00:00] Welcome and framing.",
                "[03:10] Background on memory hierarchy.",
                "[04:20] Quantization tradeoffs in FP8.",
                "[08:45] Serving scheduler design.",
                "[14:22] System architecture walkthrough.",
                "[1:05:10] Audience Q&A on deployment.",
            ]
        )
        official_chapters = [
            {"title": "Intro", "start_seconds": 0, "timestamp": "00:00"},
            {"title": "Architecture", "start_seconds": 862, "timestamp": "14:22"},
            {"title": "Q&A", "start_seconds": 3910, "timestamp": "1:05:10"},
        ]

        by_chapters = build_chapter_buckets(
            transcript,
            chapters=official_chapters,
            duration_seconds=4200,
            video_id="buckVid1234",
        )
        self.assertEqual(len(by_chapters), 3)
        self.assertEqual(by_chapters[0]["title"], "Intro")
        self.assertEqual(by_chapters[0]["start_seconds"], 0)
        self.assertEqual(by_chapters[0]["timestamp"], "00:00")
        self.assertIn("t=0", by_chapters[0]["jump_url"])
        self.assertIn("FP8", by_chapters[0]["text"])
        self.assertEqual(by_chapters[1]["start_seconds"], 862)
        self.assertEqual(by_chapters[1]["timestamp"], "14:22")
        self.assertIn("t=862", by_chapters[1]["jump_url"])
        self.assertIn("System architecture", by_chapters[1]["text"])
        self.assertEqual(by_chapters[2]["start_seconds"], 3910)
        self.assertEqual(by_chapters[2]["timestamp"], "1:05:10")
        self.assertIn("t=3910", by_chapters[2]["jump_url"])

        # Fallback to 4-minute (240s) deterministic anchors when chapters absent
        short_transcript = "\n".join(
            [
                "[00:00] Opening thesis.",
                "[02:30] First benchmark.",
                "[04:15] Kernel fusion.",
                "[08:05] Production takeaways.",
            ]
        )
        anchored = build_chapter_buckets(
            short_transcript,
            chapters=None,
            duration_seconds=600,
            bucket_minutes=4,
            video_id="buckVid1234",
        )
        self.assertEqual([b["start_seconds"] for b in anchored], [0, 240, 480])
        self.assertEqual([b["timestamp"] for b in anchored], ["00:00", "04:00", "08:00"])
        self.assertIn("t=240", anchored[1]["jump_url"])
        self.assertIn("Kernel fusion", anchored[1]["text"])

    def test_verify_deep_nav_markdown_catches_timestamp_drift_bounds_order_and_wrong_video(self) -> None:
        from builder_brief.verify_digest import verify_deep_nav_markdown

        valid_md = """# [Scaling Inference Kernels](https://youtu.be/VID12345678)

A deep look at serving bottlenecks.

## [00:00](https://youtu.be/VID12345678?t=0) Introduction
Framing the latency budget.

## [12:00](https://www.youtube.com/watch?v=VID12345678&t=720s) Memory Bandwidth
Why SRAM capacity dictates tile size.

## [20:00](https://youtu.be/VID12345678?t=1200) Scheduler Design
Continuous batching details.

## [1:05:10](https://youtu.be/VID12345678?t=3910) Q&A
Production failure modes.
"""
        ok, errs = verify_deep_nav_markdown(valid_md, video_id="VID12345678", duration_seconds=4500)
        self.assertTrue(ok, f"Expected valid markdown to pass, got errors: {errs}")
        self.assertEqual(errs, [])

        # 1. Timestamp label != t=seconds ([10:00] vs t=500)
        drift_md = valid_md.replace("[12:00](https://www.youtube.com/watch?v=VID12345678&t=720s)", "[10:00](https://youtu.be/VID12345678?t=500)")
        ok, errs = verify_deep_nav_markdown(drift_md, video_id="VID12345678", duration_seconds=4500)
        self.assertFalse(ok)
        self.assertTrue(any("500" in e or "drift" in e.lower() for e in errs), errs)

        # 2. Out of bounds (t >= duration_seconds)
        ok, errs = verify_deep_nav_markdown(valid_md, video_id="VID12345678", duration_seconds=3910)
        self.assertFalse(ok)
        self.assertTrue(any("bounds" in e.lower() or "3910" in e for e in errs), errs)

        # 3. Non-monotonic order ([20:00] before [12:00])
        non_monotonic_md = """# [Title](https://youtu.be/VID12345678)

## [00:00](https://youtu.be/VID12345678?t=0) Intro
## [20:00](https://youtu.be/VID12345678?t=1200) Late First
## [12:00](https://youtu.be/VID12345678?t=720) Early Second
"""
        ok, errs = verify_deep_nav_markdown(non_monotonic_md, video_id="VID12345678", duration_seconds=4500)
        self.assertFalse(ok)
        self.assertTrue(any("monotonic" in e.lower() or "order" in e.lower() for e in errs), errs)

        # 4. Fewer than 3 jump links
        too_few_md = """# [Title](https://youtu.be/VID12345678)

## [00:00](https://youtu.be/VID12345678?t=0) Intro
## [12:00](https://youtu.be/VID12345678?t=720) Only Two
"""
        ok, errs = verify_deep_nav_markdown(too_few_md, video_id="VID12345678", duration_seconds=4500)
        self.assertFalse(ok)
        self.assertTrue(any("3" in e for e in errs), errs)

        # 5. Wrong video_id and placeholder tokens
        wrong_vid_md = valid_md.replace("https://youtu.be/VID12345678?t=1200", "https://youtu.be/OTHERVIDEO1?t=1200")
        ok, errs = verify_deep_nav_markdown(wrong_vid_md, video_id="VID12345678", duration_seconds=4500)
        self.assertFalse(ok)
        self.assertTrue(any("OTHERVIDEO1" in e or "video_id" in e.lower() for e in errs), errs)

        placeholder_md = valid_md.replace("https://youtu.be/VID12345678?t=0", "https://youtu.be/<VID>?t=0")
        ok, errs = verify_deep_nav_markdown(placeholder_md, video_id="VID12345678", duration_seconds=4500)
        self.assertFalse(ok)
        self.assertTrue(any("placeholder" in e.lower() or "<vid>" in e.lower() for e in errs), errs)

        # 6. Inline back-reference link under later chapter is allowed when valid,
        #    while invalid timestamp label [10:75] or negative t=-5 is rejected
        with_backref_md = valid_md + "\nAs noted earlier at [00:00](https://youtu.be/VID12345678?t=0).\n"
        ok, errs = verify_deep_nav_markdown(with_backref_md, video_id="VID12345678", duration_seconds=4500)
        self.assertTrue(ok, errs)

        bad_label_md = valid_md + "\nSee [10:75](https://youtu.be/VID12345678?t=675).\n"
        ok, errs = verify_deep_nav_markdown(bad_label_md, video_id="VID12345678", duration_seconds=4500)
        self.assertFalse(ok)

        neg_t_md = valid_md.replace("?t=0)", "?t=-5)")
        ok, errs = verify_deep_nav_markdown(neg_t_md, video_id="VID12345678", duration_seconds=4500)
        self.assertFalse(ok)

        # 7. Real video ID containing "tbd" passes, while standalone TBD placeholder still fails
        tbd_vid = "abcTbd12345"
        tbd_vid_md = valid_md.replace("VID12345678", tbd_vid)
        ok, errs = verify_deep_nav_markdown(tbd_vid_md, video_id=tbd_vid, duration_seconds=4500)
        self.assertTrue(ok, f"Expected real video ID containing 'tbd' to pass, got: {errs}")

        bare_tbd_md = tbd_vid_md.replace(f"https://youtu.be/{tbd_vid}?t=0", "https://youtu.be/TBD?t=0")
        ok, errs = verify_deep_nav_markdown(bare_tbd_md, video_id=tbd_vid, duration_seconds=4500)
        self.assertFalse(ok)
        self.assertTrue(any("placeholder" in e.lower() for e in errs), errs)

        t_param_tbd_md = tbd_vid_md + f"\nWatch at https://youtu.be/{tbd_vid}?t=TBD\n"
        ok, errs = verify_deep_nav_markdown(t_param_tbd_md, video_id=tbd_vid, duration_seconds=4500)
        self.assertFalse(ok)
        self.assertTrue(any("placeholder" in e.lower() for e in errs), errs)

        # 8. Non-timestamp inline YouTube links: valid without t= or valid integer ?t=60 pass;
        #    malformed ?t=abc, ?t=1m30s, or ?t= fail loudly
        valid_inline_md = (
            valid_md
            + "\nSee the [full talk](https://youtu.be/VID12345678) and [this clip](https://youtu.be/VID12345678?t=60).\n"
        )
        ok, errs = verify_deep_nav_markdown(valid_inline_md, video_id="VID12345678", duration_seconds=4500)
        self.assertTrue(ok, f"Expected valid inline links to pass, got: {errs}")

        for bad_inline in (
            "[see clip](https://youtu.be/VID12345678?t=abc)",
            "[see clip](https://www.youtube.com/watch?v=VID12345678&t=1m30s)",
            "[see clip](https://youtu.be/VID12345678?t=)",
        ):
            bad_inline_md = valid_md + f"\n{bad_inline}\n"
            ok, errs = verify_deep_nav_markdown(bad_inline_md, video_id="VID12345678", duration_seconds=4500)
            self.assertFalse(ok, f"Expected malformed inline link {bad_inline} to fail")
            self.assertTrue(any("t=" in e or "invalid" in e.lower() for e in errs), errs)

    def test_paid_source_redacts_basic_bare_token_boundary_and_invalid_json_errors(self) -> None:
        from builder_brief.youtube_transcript import TranscriptError, fetch_transcript

        vid = "redactVid12"
        watch_html = _make_watch_html(video_id=vid, title="Redaction Test", duration_seconds=1000)
        bare_tok = "paid_bare_tok_987654"
        basic_key = f"Basic {bare_tok}"

        api_instance = MagicMock()
        api_instance.list.side_effect = RuntimeError("free source disabled")
        api_cls = MagicMock(return_value=api_instance)
        del api_cls.list_transcripts

        # 1. Bare token straddling the 200-char slice cutoff in paid HTTP error body
        session = MagicMock()
        session.get.return_value = _make_http_resp(200, text=watch_html)
        session.post.return_value = _make_http_resp(500, text=("X" * 195) + bare_tok + " trailing")
        with patch("builder_brief.youtube_transcript.get_thread_session", return_value=session):
            with patch("builder_brief.youtube_transcript.YouTubeTranscriptApi", api_cls):
                with self.assertRaises(TranscriptError) as http_ctx:
                    fetch_transcript(vid, prefer_free=False, paid_api_key=basic_key)
        http_err = str(http_ctx.exception)
        self.assertNotIn(bare_tok, http_err)
        self.assertNotIn("paid_bare", http_err)
        self.assertIn("***", http_err)

        # 2. Invalid JSON error containing Basic <token> and bare <token> is routed through _clean_err
        bad_json_resp = _make_http_resp(200, text="{invalid json")
        bad_json_resp.json.side_effect = ValueError(f"JSON error near {basic_key} and {bare_tok}")
        session.get.return_value = _make_http_resp(200, text=watch_html)
        session.post.return_value = bad_json_resp
        with patch("builder_brief.youtube_transcript.get_thread_session", return_value=session):
            with patch("builder_brief.youtube_transcript.YouTubeTranscriptApi", api_cls):
                with self.assertRaises(TranscriptError) as json_ctx:
                    fetch_transcript(vid, prefer_free=False, paid_api_key=basic_key)
        json_err = str(json_ctx.exception)
        self.assertNotIn(bare_tok, json_err)
        self.assertNotIn(basic_key, json_err)
        self.assertIn("***", json_err)

    def test_ip_throttled_free_failure_gives_actionable_remediation_without_boilerplate(self) -> None:
        from builder_brief.youtube_transcript import TranscriptError, fetch_transcript

        vid = "ipBlock1234"
        noisy_ip_block = (
            "Could not retrieve a transcript for the video https://www.youtube.com/watch?v=ipBlock1234! "
            "This is most likely caused by:\n\n"
            "YouTube is blocking requests from your IP. This usually is due to one of the following reasons:\n"
            "- You have done too many requests and your IP has been blocked by YouTube\n"
            "2. (NOT RECOMMENDED) If you authenticate your requests using cookies...\n"
            "please create an issue at https://github.com/jdepoix/youtube-transcript-api/issues"
        )
        watch_html = _make_watch_html(video_id=vid, title="Throttle Test", duration_seconds=600)
        session = MagicMock()
        session.get.return_value = _make_http_resp(200, text=watch_html)

        api_instance = MagicMock()
        api_instance.list.side_effect = RuntimeError(noisy_ip_block)
        api_cls = MagicMock(return_value=api_instance)
        del api_cls.list_transcripts

        # 1. No paid fallback configured -> concise cause + youtube-transcript.io (25 free) + brief config hint; no cookie/issue wall
        with patch("builder_brief.youtube_transcript.get_thread_session", return_value=session), patch(
            "builder_brief.youtube_transcript.YouTubeTranscriptApi", api_cls
        ):
            with self.assertRaises(TranscriptError) as ctx_free:
                fetch_transcript(vid, prefer_free=True, paid_api_key="")
        msg_free = str(ctx_free.exception)
        self.assertIn("https://www.youtube-transcript.io", msg_free)
        self.assertIn("25 free", msg_free.lower())
        self.assertIn("brief config", msg_free)
        self.assertIn("YOUTUBE_TRANSCRIPT_API_KEY", msg_free)
        self.assertIn("HTTPS_PROXY", msg_free)
        self.assertNotIn("jdepoix/youtube-transcript-api/issues", msg_free)
        self.assertNotIn("using cookies", msg_free.lower())

        # 2. Paid fallback configured and ALSO fails (401) -> reports redacted paid error without asking to register a new free key
        secret_key = "yt_paid_invalid_secret_777"
        session.post.return_value = _make_http_resp(401, text=f"Invalid key {secret_key}")
        with patch("builder_brief.youtube_transcript.get_thread_session", return_value=session), patch(
            "builder_brief.youtube_transcript.YouTubeTranscriptApi", api_cls
        ):
            with self.assertRaises(TranscriptError) as ctx_paid:
                fetch_transcript(vid, prefer_free=True, paid_api_key=secret_key)
        msg_paid = str(ctx_paid.exception)
        self.assertIn("HTTP 401", msg_paid)
        self.assertNotIn(secret_key, msg_paid)
        self.assertNotIn("Get a free key", msg_paid)


if __name__ == "__main__":
    unittest.main()
