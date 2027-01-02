from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch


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


def _make_watch_html(
    *,
    video_id: str,
    title: str = "Deep Systems Talk",
    author: str = "Builder Channel",
    duration_seconds: int = 1200,
    description: str = "",
    view_count: int = 10000,
    like_count: int | None = 400,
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


def _make_rss_xml(channel_id: str, channel_name: str, entries: list[dict]) -> str:
    items_xml: list[str] = []
    for entry in entries:
        vid = entry["video_id"]
        title = entry.get("title", f"Episode {vid}")
        published = entry.get("published_at", "2026-12-15T12:00:00+00:00")
        desc = entry.get("description", "")
        views = entry.get("views", 1000)
        items_xml.append(
            f"""  <entry>
    <id>yt:video:{vid}</id>
    <yt:videoId>{vid}</yt:videoId>
    <yt:channelId>{channel_id}</yt:channelId>
    <title>{title}</title>
    <link rel="alternate" href="https://www.youtube.com/watch?v={vid}"/>
    <author><name>{channel_name}</name></author>
    <published>{published}</published>
    <updated>{published}</updated>
    <media:group>
      <media:description>{desc}</media:description>
      <media:community>
        <media:statistics views="{views}"/>
      </media:community>
    </media:group>
  </entry>"""
        )
    body = "\n".join(items_xml)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015" '
        'xmlns:media="http://search.yahoo.com/mrss/" '
        'xmlns="http://www.w3.org/2005/Atom">\n'
        f"  <yt:channelId>{channel_id}</yt:channelId>\n"
        f"  <title>{channel_name}</title>\n"
        f"{body}\n"
        "</feed>\n"
    )


def _starter_channels() -> list[dict]:
    from builder_brief.config import load_starter_sources

    return load_starter_sources(Path(__file__).resolve().parents[1])["youtube_channels"]


def _starter_guests() -> list[str]:
    from builder_brief.config import load_starter_sources

    return load_starter_sources(Path(__file__).resolve().parents[1])["guest_watchlist"]


def _make_video(
    *,
    video_id: str,
    channel_handle: str,
    channel_id: str = "",
    channel_name: str = "",
    title: str = "Technical Deep Dive",
    description: str = "Deep engineering discussion on LLM inference.",
    tags: list[str] | None = None,
    published_at: datetime,
    duration_seconds: int = 2400,
    views: int = 50_000,
    likes: int | None = 1_500,
    comments: int | None = 120,
    samples: list[dict] | None = None,
    true_velocity: float | None = None,
    chapters: list[dict] | None = None,
) -> dict:
    pub_iso = published_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    if samples is None:
        samples = [{"ts": pub_iso, "views": views}]
    return {
        "video_id": video_id,
        "channel_id": channel_id or f"UC_{channel_handle}",
        "channel_handle": channel_handle,
        "channel_name": channel_name or channel_handle,
        "title": title,
        "url": f"https://www.youtube.com/watch?v={video_id}",
        "published_at": pub_iso,
        "duration_seconds": duration_seconds,
        "views": views,
        "likes": likes,
        "comments": comments,
        "description": description,
        "tags": tags if tags is not None else [],
        "chapters": chapters if chapters is not None else [],
        "samples": samples,
        "true_velocity": true_velocity,
    }


@dataclass
class _FakeSnippet:
    text: str
    start: float
    duration: float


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


class PodcastFunnelTests(unittest.TestCase):
    def test_resolve_channel_handle_and_iso8601_duration_parser(self) -> None:
        from builder_brief.podcast_funnel import (
            parse_iso8601_duration,
            resolve_channel_handle,
        )

        self.assertEqual(parse_iso8601_duration("PT1H23M15S"), 4995)
        self.assertEqual(parse_iso8601_duration("PT18M4S"), 1084)
        self.assertEqual(parse_iso8601_duration("PT55S"), 55)
        self.assertEqual(parse_iso8601_duration("PT2H"), 7200)
        self.assertEqual(parse_iso8601_duration("P1DT1H2M3S"), 90123)
        self.assertEqual(parse_iso8601_duration(""), 0)
        self.assertEqual(parse_iso8601_duration("INVALID"), 0)

        html_external = '<html><script>var ytInitialData = {"metadata":{"channelMetadataRenderer":{"externalId":"UCXUPKJO5MZQN11PqgIvyuvQ"}}};</script></html>'
        html_channel_id = '<html><script>{"header":{"channelId":"UCSHZKyawb77ixDdsGog4iWA"}}</script></html>'
        session = MagicMock()
        session.get.side_effect = [
            _make_http_resp(200, text=html_external),
            _make_http_resp(200, text=html_channel_id),
            _make_http_resp(404, text="Not Found"),
        ]

        with patch("builder_brief.podcast_funnel.get_thread_session", return_value=session):
            uc1 = resolve_channel_handle("@AndrejKarpathy")
            uc2 = resolve_channel_handle("lexfridman")
            uc3 = resolve_channel_handle("@MissingHandle999")

        self.assertEqual(uc1, "UCXUPKJO5MZQN11PqgIvyuvQ")
        self.assertEqual(uc2, "UCSHZKyawb77ixDdsGog4iWA")
        self.assertIsNone(uc3)
        self.assertEqual(session.get.call_args_list[0].args[0], "https://www.youtube.com/@AndrejKarpathy")
        self.assertEqual(session.get.call_args_list[1].args[0], "https://www.youtube.com/@lexfridman")

    def test_poll_channels_rss_dual_backend_skips_empty_id_and_prunes_45d(self) -> None:
        from builder_brief.podcast_funnel import poll_channels_rss

        now = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)
        channels = [
            {"handle": "dwarkeshpatel", "channel_id": "UCXl4i9dYBrFOabk0xGmbkRA", "name": "Dwarkesh Patel"},
            {"handle": "AndrejKarpathy", "channel_id": "", "name": "Andrej Karpathy"},
        ]
        rss_xml = _make_rss_xml(
            "UCXl4i9dYBrFOabk0xGmbkRA",
            "Dwarkesh Patel",
            [
                {
                    "video_id": "vidFresh001",
                    "title": "New Interview",
                    "published_at": "2026-12-15T10:00:00+00:00",
                    "views": 25000,
                }
            ],
        )

        # Pre-seed a >45d expired sample/video and a 25d mature retained video
        old_50d = (now - timedelta(days=50)).isoformat().replace("+00:00", "Z")
        old_25d = (now - timedelta(days=25)).isoformat().replace("+00:00", "Z")
        prev_state = {
            "version": 1,
            "videos": {
                "vidExpired50": {
                    "video_id": "vidExpired50",
                    "channel_id": "UCXl4i9dYBrFOabk0xGmbkRA",
                    "channel_handle": "dwarkeshpatel",
                    "channel_name": "Dwarkesh Patel",
                    "title": "Expired Video",
                    "url": "https://www.youtube.com/watch?v=vidExpired50",
                    "published_at": old_50d,
                    "views": 90000,
                    "samples": [{"ts": old_50d, "views": 90000}],
                },
                "vidMature25": {
                    "video_id": "vidMature25",
                    "channel_id": "UCXl4i9dYBrFOabk0xGmbkRA",
                    "channel_handle": "dwarkeshpatel",
                    "channel_name": "Dwarkesh Patel",
                    "title": "Mature Retained Video",
                    "url": "https://www.youtube.com/watch?v=vidMature25",
                    "published_at": old_25d,
                    "views": 110000,
                    "samples": [{"ts": old_50d, "views": 1000}, {"ts": old_25d, "views": 110000}],
                },
            },
        }

        session = MagicMock()
        session.get.return_value = _make_http_resp(200, text=rss_xml)
        with patch("builder_brief.podcast_funnel.get_thread_session", return_value=session):
            new_state, stats = poll_channels_rss(channels, state=prev_state, now=now)

        # Empty channel_id was skipped without HTTP call
        self.assertEqual(session.get.call_count, 1)
        self.assertEqual(stats["channels_polled"], 1)
        self.assertEqual(stats["channels_skipped_no_id"], 1)
        self.assertNotIn("vidExpired50", new_state["videos"])
        self.assertIn("vidMature25", new_state["videos"])
        self.assertIn("vidFresh001", new_state["videos"])
        # Old 50d sample inside vidMature25 was pruned while 25d sample remained
        self.assertEqual(len(new_state["videos"]["vidMature25"]["samples"]), 1)
        self.assertEqual(new_state["videos"]["vidFresh001"]["views"], 25000)

        # Now verify SQLite backend persistence & 45-day pruning
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "podcast_radar.db"
            conn = sqlite3.connect(str(db_path))
            with conn:
                conn.execute(
                    """CREATE TABLE IF NOT EXISTS videos (
                        video_id TEXT PRIMARY KEY, channel_id TEXT, channel_handle TEXT, channel_name TEXT,
                        title TEXT, url TEXT, published_at TEXT, duration_seconds INTEGER DEFAULT 0,
                        views INTEGER DEFAULT 0, likes INTEGER, comments INTEGER,
                        description TEXT DEFAULT '', tags_json TEXT DEFAULT '[]',
                        chapters_json TEXT DEFAULT '[]', last_seen_at TEXT DEFAULT ''
                    )"""
                )
                conn.execute(
                    """CREATE TABLE IF NOT EXISTS samples (
                        video_id TEXT NOT NULL, ts TEXT NOT NULL, views INTEGER NOT NULL,
                        PRIMARY KEY (video_id, ts)
                    )"""
                )
                conn.execute(
                    "INSERT INTO videos (video_id, channel_id, channel_handle, channel_name, title, url, published_at, views, last_seen_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    ("vidExpired50", "UCXl4i9dYBrFOabk0xGmbkRA", "dwarkeshpatel", "Dwarkesh Patel", "Old", "https://www.youtube.com/watch?v=vidExpired50", old_50d, 90000, old_50d),
                )
                conn.execute("INSERT INTO samples (video_id, ts, views) VALUES (?, ?, ?)", ("vidExpired50", old_50d, 90000))
            conn.close()

            session.get.return_value = _make_http_resp(200, text=rss_xml)
            with patch("builder_brief.podcast_funnel.get_thread_session", return_value=session):
                db_state, db_stats = poll_channels_rss(channels, db_path=db_path, now=now)

            self.assertEqual(db_stats["channels_skipped_no_id"], 1)
            self.assertIn("vidFresh001", db_state["videos"])
            self.assertNotIn("vidExpired50", db_state["videos"])

    def test_enrich_videos_metadata_batches_50_ids_in_single_api_call(self) -> None:
        from builder_brief.podcast_funnel import enrich_videos_metadata

        now = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)
        videos = [
            {
                "video_id": f"vid_{idx:03d}_aaaa",
                "channel_id": "UCXl4i9dYBrFOabk0xGmbkRA",
                "channel_handle": "dwarkeshpatel",
                "channel_name": "Dwarkesh Patel",
                "title": f"Stub {idx}",
                "url": f"https://www.youtube.com/watch?v=vid_{idx:03d}_aaaa",
                "published_at": (now - timedelta(days=1)).isoformat().replace("+00:00", "Z"),
                "views": 1000,
                "samples": [{"ts": (now - timedelta(days=1)).isoformat().replace("+00:00", "Z"), "views": 1000}],
            }
            for idx in range(65)
        ]

        def _make_api_items(batch: list[dict]) -> dict:
            items = []
            for v in batch:
                vid = v["video_id"]
                items.append(
                    {
                        "id": vid,
                        "snippet": {
                            "title": f"Enriched {vid}",
                            "channelId": "UCXl4i9dYBrFOabk0xGmbkRA",
                            "channelTitle": "Dwarkesh Patel",
                            "description": "00:00 Intro\n12:30 Kernels\n45:00 Wrap-up",
                            "tags": ["ai", "inference", "systems"],
                            "publishedAt": v["published_at"],
                        },
                        "contentDetails": {"duration": "PT1H02M05S"},
                        "statistics": {
                            "viewCount": "54321",
                            "likeCount": "2100",
                            "commentCount": "185",
                        },
                    }
                )
            return {"items": items}

        session = MagicMock()
        session.get.side_effect = [
            _make_http_resp(200, json_data=_make_api_items(videos[:50])),
            _make_http_resp(200, json_data=_make_api_items(videos[50:])),
        ]

        with patch("builder_brief.podcast_funnel.get_thread_session", return_value=session):
            enriched = enrich_videos_metadata(videos, api_key="AIza" + "_fake_test_key_12345678901234567890")

        self.assertEqual(session.get.call_count, 2)
        first_call = session.get.call_args_list[0]
        second_call = session.get.call_args_list[1]
        self.assertIn("youtube/v3/videos", first_call.args[0])
        self.assertEqual(len(first_call.kwargs["params"]["id"].split(",")), 50)
        self.assertEqual(len(second_call.kwargs["params"]["id"].split(",")), 15)

        self.assertEqual(len(enriched), 65)
        sample = enriched[0]
        self.assertEqual(sample["duration_seconds"], 3725)
        self.assertEqual(sample["views"], 54321)
        self.assertEqual(sample["likes"], 2100)
        self.assertEqual(sample["comments"], 185)
        self.assertIn("12:30 Kernels", sample["description"])
        self.assertEqual(sample["tags"], ["ai", "inference", "systems"])
        self.assertEqual(len(sample["chapters"]), 3)
        self.assertEqual(sample["chapters"][1]["start_seconds"], 750)

        # Also test 0-key watch-page fallback when api_key is empty
        watch_stub = [
            {
                "video_id": "watchOnly01",
                "channel_id": "UCLKPca3kwwd-B59HNr-_lvA",
                "channel_handle": "aiDotEngineer",
                "channel_name": "AI Engineer",
                "title": "Watch Fallback Talk",
                "url": "https://www.youtube.com/watch?v=watchOnly01",
                "published_at": now.isoformat().replace("+00:00", "Z"),
                "views": 3000,
                "samples": [{"ts": now.isoformat().replace("+00:00", "Z"), "views": 3000}],
            }
        ]
        watch_meta = {
            "video_id": "watchOnly01",
            "title": "Watch Fallback Talk Full",
            "channel": "AI Engineer",
            "duration_seconds": 600,
            "description": "00:00 Start\n05:00 Demo",
            "view_count": 4200,
            "like_count": 320,
            "chapters": [
                {"title": "Start", "start_seconds": 0, "timestamp": "00:00"},
                {"title": "Demo", "start_seconds": 300, "timestamp": "05:00"},
            ],
            "throttled": False,
        }
        with patch("builder_brief.podcast_funnel.fetch_watch_metadata", return_value=watch_meta):
            fallback_enriched = enrich_videos_metadata(watch_stub, api_key="", watch_delay=(0.0, 0.0))
        self.assertEqual(fallback_enriched[0]["duration_seconds"], 600)
        self.assertEqual(fallback_enriched[0]["likes"], 320)
        self.assertIsNone(fallback_enriched[0]["comments"])
        self.assertEqual(fallback_enriched[0]["views"], 4200)
        self.assertEqual(len(fallback_enriched[0]["chapters"]), 2)

    def test_stage2_funnel_ai_engineer_conference_cap_and_short_talk_exemption(self) -> None:
        from builder_brief.podcast_funnel import PODCAST_PER_CHANNEL_CAP, run_stage2_funnel

        self.assertEqual(PODCAST_PER_CHANNEL_CAP, 5)
        now = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)
        channels = _starter_channels()
        guests = _starter_guests()

        pool_videos: list[dict] = []
        # Historical mature videos (>=21d) for AI Engineer baseline (~40k)
        for m_idx in range(3):
            pool_videos.append(
                _make_video(
                    video_id=f"aie_mat_{m_idx}",
                    channel_handle="aiDotEngineer",
                    channel_id="UCLKPca3kwwd-B59HNr-_lvA",
                    title=f"Mature Talk {m_idx}",
                    published_at=now - timedelta(days=25 + m_idx),
                    duration_seconds=1200,
                    views=40_000,
                    likes=1_000,
                    comments=50,
                )
            )

        # 15 new conference talks in this week's 7d window:
        # - 1 Short (120s < 3 min) with high views -> must be DROPPED
        # - 1 8-min (480s) high-engagement talk -> must SURVIVE (exempt from 15-min podcast floor!)
        # - 13 talks (15-25 min) -> top 5 overall from AI Engineer survive
        pool_videos.append(
            _make_video(
                video_id="aie_short_2m",
                channel_handle="aiDotEngineer",
                channel_id="UCLKPca3kwwd-B59HNr-_lvA",
                title="AI Engineer 2-Min Teaser",
                published_at=now - timedelta(days=2),
                duration_seconds=120,
                views=300_000,
                likes=15_000,
                comments=500,
            )
        )
        pool_videos.append(
            _make_video(
                video_id="aie_8m_star",
                channel_handle="aiDotEngineer",
                channel_id="UCLKPca3kwwd-B59HNr-_lvA",
                title="8-Min Production Agent Evals by Simon Willison",
                description="Simon Willison breaks down practical LLM agent evaluation harnesses.",
                published_at=now - timedelta(days=2),
                duration_seconds=480,
                views=85_000,
                likes=6_000,
                comments=400,
            )
        )
        for idx in range(13):
            pool_videos.append(
                _make_video(
                    video_id=f"aie_talk_{idx:02d}",
                    channel_handle="aiDotEngineer",
                    channel_id="UCLKPca3kwwd-B59HNr-_lvA",
                    title=f"Conference Talk {idx}",
                    published_at=now - timedelta(days=2),
                    duration_seconds=1100,
                    views=30_000 + idx * 5_000,
                    likes=800 + idx * 150,
                    comments=40 + idx * 10,
                )
            )

        # Plus Dwarkesh & Karpathy uploads in the same week -> must BOTH survive (no global episode cap!)
        pool_videos.append(
            _make_video(
                video_id="dwarkesh_new",
                channel_handle="dwarkeshpatel",
                channel_id="UCXl4i9dYBrFOabk0xGmbkRA",
                title="Dario Amodei on Scaling & Safety",
                published_at=now - timedelta(days=2),
                duration_seconds=5400,
                views=250_000,
                likes=12_000,
                comments=900,
            )
        )
        pool_videos.append(
            _make_video(
                video_id="karpathy_new",
                channel_handle="AndrejKarpathy",
                channel_id="UCXUPKJO5MZQN11PqgIvyuvQ",
                title="Deep Dive into LLMs",
                published_at=now - timedelta(days=2),
                duration_seconds=7200,
                views=400_000,
                likes=25_000,
                comments=1_500,
            )
        )

        survivors, stats = run_stage2_funnel(
            pool_videos,
            channels=channels,
            guest_watchlist=guests,
            days=7,
            per_channel_cap=PODCAST_PER_CHANNEL_CAP,
            now=now,
        )

        survivor_ids = {v["video_id"] for v in survivors}
        aie_survivors = [v for v in survivors if v["channel_handle"] == "aiDotEngineer"]

        self.assertNotIn("aie_short_2m", survivor_ids)
        self.assertIn("aie_8m_star", survivor_ids)
        self.assertEqual(len(aie_survivors), 5)
        # Ensure the highest-ranked AI Engineer talks won (8m star + top 4 of talks 9..12)
        self.assertIn("aie_talk_12", survivor_ids)
        self.assertNotIn("aie_talk_00", survivor_ids)
        # No global weekly episode ceiling: Dwarkesh and Karpathy also survive (7 total!)
        self.assertIn("dwarkesh_new", survivor_ids)
        self.assertIn("karpathy_new", survivor_ids)
        self.assertEqual(len(survivors), 7)
        self.assertGreaterEqual(stats["dropped_per_channel_cap"], 9)

    def test_stage2_funnel_mixed_and_langchain_vendor_filters(self) -> None:
        from builder_brief.podcast_funnel import run_stage2_funnel

        now = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)
        channels = _starter_channels()
        guests = _starter_guests()

        pool_videos = [
            # Should DROP: a16z crypto episode
            _make_video(
                video_id="a16z_crypto",
                channel_handle="a16z",
                channel_id="UC9cn0TuPq4dnbTY-CBsm8XA",
                title="Crypto & Web3 DeFi Market Outlook",
                description="Tokenomics, stablecoins, and Ethereum rollups.",
                published_at=now - timedelta(days=1),
                duration_seconds=2400,
                views=60_000,
            ),
            # Should DROP: a16z crypto tokens episode (must not match bare "tokens")
            _make_video(
                video_id="a16z_crypto_tokens",
                channel_handle="a16z",
                channel_id="UC9cn0TuPq4dnbTY-CBsm8XA",
                title="Crypto Tokens & DeFi Governance",
                description="Layer-1 governance, staking rewards, and DAO treasury.",
                published_at=now - timedelta(days=1),
                duration_seconds=2400,
                views=60_000,
            ),
            # Should KEEP: a16z AI episode
            _make_video(
                video_id="a16z_ai",
                channel_handle="a16z",
                channel_id="UC9cn0TuPq4dnbTY-CBsm8XA",
                title="Scaling AI Agents and LLM Inference in Enterprise",
                description="Deep look at model routing, RAG, and agent evals.",
                published_at=now - timedelta(days=1),
                duration_seconds=2400,
                views=60_000,
            ),
            # Should KEEP: genuine AI compound terms (LLM Evals & Tokenization)
            _make_video(
                video_id="a16z_llm_evals",
                channel_handle="a16z",
                channel_id="UC9cn0TuPq4dnbTY-CBsm8XA",
                title="LLM Evals & Tokenization Benchmarks",
                description="Context token budgets and evaluation suites for models.",
                published_at=now - timedelta(days=1),
                duration_seconds=2400,
                views=60_000,
            ),
            # Should DROP: Lex Fridman MMA episode
            _make_video(
                video_id="lex_mma",
                channel_handle="lexfridman",
                channel_id="UCSHZKyawb77ixDdsGog4iWA",
                title="UFC Champion on MMA Training & Fighting",
                description="BJJ, octagon strategy, and boxing.",
                published_at=now - timedelta(days=1),
                duration_seconds=7200,
                views=400_000,
            ),
            # Should KEEP: Lex Fridman AI episode
            _make_video(
                video_id="lex_ai",
                channel_handle="lexfridman",
                channel_id="UCSHZKyawb77ixDdsGog4iWA",
                title="Dylan Patel on Frontier AI Clusters & GPUs",
                description="SemiAnalysis founder unpacks training compute and inference.",
                published_at=now - timedelta(days=1),
                duration_seconds=7200,
                views=400_000,
            ),
            # Should DROP: LangChain promo / tutorial
            _make_video(
                video_id="lc_promo",
                channel_handle="LangChain",
                channel_id="UC_langchain",
                title="Introducing LangChain v0.3 Quickstart Tutorial",
                description="Step-by-step release notes and SDK changelog.",
                published_at=now - timedelta(days=1),
                duration_seconds=900,
                views=80_000,
            ),
            # Should KEEP: LangChain Interrupt talk / production architecture interview
            _make_video(
                video_id="lc_interrupt",
                channel_handle="LangChain",
                channel_id="UC_langchain",
                title="Interrupt: How Stripe Built Production Agents",
                description="Stripe engineering architecture deep dive into agent reliability in production.",
                published_at=now - timedelta(days=1),
                duration_seconds=1800,
                views=45_000,
            ),
            # Should KEEP: LangChain Interrupt talk with footer quickstart CTA & tutorial tag
            _make_video(
                video_id="lc_interrupt_footer",
                channel_handle="LangChain",
                channel_id="UC_langchain",
                title="Interrupt: How Klarna Built Production Agents (v1.0 Architecture)",
                description="Klarna engineers unpack production agent architecture. Check our quickstart in the link below.",
                tags=["LangChain tutorial", "agents", "production"],
                published_at=now - timedelta(days=1),
                duration_seconds=1800,
                views=45_000,
            ),
            # Should DROP: Lenny non-AI business/career episode (must not match bare "alignment"/"evaluation")
            _make_video(
                video_id="lenny_non_ai_align",
                channel_handle="LennysPodcast",
                channel_id="UC6t1O76G0jYXOAoYCm153dA",
                title="Career Alignment & Performance Evaluation Frameworks",
                description="Executive team alignment and quarterly evaluation rubrics.",
                published_at=now - timedelta(days=1),
                duration_seconds=3600,
                views=90_000,
            ),
            # Should KEEP: Lenny's Podcast AI/builder guest
            _make_video(
                video_id="lenny_ai",
                channel_handle="LennysPodcast",
                channel_id="UC6t1O76G0jYXOAoYCm153dA",
                title="Building Claude Code with Boris Cherny",
                description="How Anthropic builds coding agents.",
                published_at=now - timedelta(days=1),
                duration_seconds=3600,
                views=90_000,
            ),
            # Should DROP: Ryan Peterman non-AI career alignment & evaluation episode
            _make_video(
                video_id="ryan_non_ai_eval",
                channel_handle="RyanLPeterman",
                channel_id="UC_ryan",
                title="Career Alignment & Performance Evaluation",
                description="How managers calibrate annual performance evaluation ratings.",
                published_at=now - timedelta(days=1),
                duration_seconds=1800,
                views=50_000,
            ),
            # Should KEEP: Ryan Peterman genuine AI Alignment episode
            _make_video(
                video_id="ryan_ai_alignment",
                channel_handle="RyanLPeterman",
                channel_id="UC_ryan",
                title="AI Alignment & RLHF Systems at Frontier Labs",
                description="Post-training alignment research and safety eval harnesses.",
                published_at=now - timedelta(days=1),
                duration_seconds=2200,
                views=50_000,
            ),
            # Should DROP: Ryan Peterman pure comp/career prep
            _make_video(
                video_id="ryan_career",
                channel_handle="RyanLPeterman",
                channel_id="UC_ryan",
                title="How to Negotiate Total Comp and Ace Your System Design Interview",
                description="Salary negotiation and promotion packet tips.",
                published_at=now - timedelta(days=1),
                duration_seconds=1800,
                views=50_000,
            ),
            # Should KEEP: Ryan Peterman AI / distributed engineering architecture
            _make_video(
                video_id="ryan_ai",
                channel_handle="RyanLPeterman",
                channel_id="UC_ryan",
                title="How Meta Built Distributed AI Training Infrastructure",
                description="GPU cluster architecture and inference scaling.",
                published_at=now - timedelta(days=1),
                duration_seconds=2200,
                views=50_000,
            ),
            # Should DROP: YC non-tech clip (light_ai_filter=true)
            _make_video(
                video_id="yc_non_ai",
                channel_handle="ycombinator",
                channel_id="UCcefcZRL2oaA_uBNeo5UOWg",
                title="How to Launch a Consumer Beverage Brand",
                description="Retail supply chain and grocery distribution.",
                published_at=now - timedelta(days=1),
                duration_seconds=1500,
                views=70_000,
            ),
            # Should KEEP: YC AI builder episode
            _make_video(
                video_id="yc_ai",
                channel_handle="ycombinator",
                channel_id="UCcefcZRL2oaA_uBNeo5UOWg",
                title="Vertical AI Agents in Production",
                description="How startups evaluate LLM agents.",
                published_at=now - timedelta(days=1),
                duration_seconds=1500,
                views=70_000,
            ),
        ]

        survivors, _stats = run_stage2_funnel(
            pool_videos,
            channels=channels,
            guest_watchlist=guests,
            days=7,
            now=now,
        )
        survivor_ids = {v["video_id"] for v in survivors}

        for expected_drop in (
            "a16z_crypto",
            "a16z_crypto_tokens",
            "lex_mma",
            "lc_promo",
            "lenny_non_ai_align",
            "ryan_career",
            "ryan_non_ai_eval",
            "yc_non_ai",
        ):
            self.assertNotIn(expected_drop, survivor_ids)
        for expected_keep in (
            "a16z_ai",
            "a16z_llm_evals",
            "lex_ai",
            "lc_interrupt",
            "lc_interrupt_footer",
            "lenny_ai",
            "ryan_ai",
            "ryan_ai_alignment",
            "yc_ai",
        ):
            self.assertIn(expected_keep, survivor_ids)

        # Also verify case-insensitive disabled_handles filtering (with leading '@')
        survivors_no_a16z, stats_no_a16z = run_stage2_funnel(
            pool_videos,
            channels=channels,
            guest_watchlist=guests,
            days=7,
            disabled_handles={"@A16Z"},
            now=now,
        )
        self.assertNotIn("a16z_ai", {v["video_id"] for v in survivors_no_a16z})
        self.assertGreaterEqual(stats_no_a16z["dropped_disabled"], 2)

    def test_single_sample_cold_start_and_multiday_velocity_scoring(self) -> None:
        from builder_brief.podcast_funnel import (
            compute_channel_baseline,
            run_stage2_funnel,
        )

        now = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)
        channels = _starter_channels()
        guests = _starter_guests()

        # 1. Baseline with < 3 mature videos uses maturity-curve extrapolation
        #    on >=0.5d videos and excludes exclude_video_id
        cold_hist = [
            _make_video(
                video_id="hist_3d",
                channel_handle="latentspacepod",
                channel_id="UCxBcwypKK-W3GHd_RZ9FZrQ",
                published_at=now - timedelta(days=3),
                views=57_000,
            ),
            _make_video(
                video_id="target_1d",
                channel_handle="latentspacepod",
                channel_id="UCxBcwypKK-W3GHd_RZ9FZrQ",
                published_at=now - timedelta(days=1),
                views=40_000,
            ),
        ]
        baseline, mature_cnt = compute_channel_baseline(cold_hist, now=now, exclude_video_id="target_1d")
        self.assertEqual(mature_cnt, 0)
        self.assertIsNotNone(baseline)
        # 57k at day 3 (~0.57 maturity) extrapolates near ~100k
        self.assertGreater(baseline, 80_000)
        self.assertLess(baseline, 120_000)

        # Single video brand-new cold start returns (None, 0) safely when no other >=0.5d videos exist
        none_base, none_cnt = compute_channel_baseline([cold_hist[1]], now=now, exclude_video_id="target_1d")
        self.assertIsNone(none_base)
        self.assertEqual(none_cnt, 0)

        # 2. Single-sample cold start survives cleanly; multi-sample velocity boosts score smoothly
        single_sample_video = _make_video(
            video_id="ls_cold",
            channel_handle="latentspacepod",
            channel_id="UCxBcwypKK-W3GHd_RZ9FZrQ",
            title="Inference Systems Deep Dive",
            published_at=now - timedelta(days=2),
            views=50_000,
            likes=1_500,
            comments=80,
            samples=[{"ts": (now - timedelta(minutes=10)).isoformat().replace("+00:00", "Z"), "views": 50_000}],
        )
        multi_sample_video = _make_video(
            video_id="ls_hot_vel",
            channel_handle="latentspacepod",
            channel_id="UCxBcwypKK-W3GHd_RZ9FZrQ",
            title="Accelerating Inference Systems",
            published_at=now - timedelta(days=2),
            views=50_000,
            likes=1_500,
            comments=80,
            samples=[
                {"ts": (now - timedelta(days=1)).isoformat().replace("+00:00", "Z"), "views": 10_000},
                {"ts": now.isoformat().replace("+00:00", "Z"), "views": 50_000},
            ],
        )

        res_single, _ = run_stage2_funnel(
            [cold_hist[0], single_sample_video],
            channels=channels,
            guest_watchlist=guests,
            days=7,
            now=now,
        )
        res_multi, _ = run_stage2_funnel(
            [cold_hist[0], multi_sample_video],
            channels=channels,
            guest_watchlist=guests,
            days=7,
            now=now,
        )

        cold_scored = next(v for v in res_single if v["video_id"] == "ls_cold")
        hot_scored = next(v for v in res_multi if v["video_id"] == "ls_hot_vel")
        self.assertIsNone(cold_scored["true_velocity"])
        self.assertAlmostEqual(hot_scored["true_velocity"], 40_000.0, delta=100.0)
        self.assertGreater(hot_scored["score"], cold_scored["score"])

        # 3. Quality floor=0.75 drops mediocre filler while preserving rare channels & watchlist guests
        mature_np = [
            _make_video(
                video_id=f"np_mat_{i}",
                channel_handle="NoPriorsPodcast",
                channel_id="UCSI7h9hydQ40K5MJHnCrQvw",
                published_at=now - timedelta(days=25 + i),
                views=100_000,
            )
            for i in range(3)
        ]
        np_filler = _make_video(
            video_id="np_filler",
            channel_handle="NoPriorsPodcast",
            channel_id="UCSI7h9hydQ40K5MJHnCrQvw",
            title="Routine Weekly Roundup",
            description="Casual panel chat.",
            published_at=now - timedelta(days=3),
            views=10_000,
            likes=50,
            comments=2,
        )
        np_guest_low = _make_video(
            video_id="np_guest_low",
            channel_handle="NoPriorsPodcast",
            channel_id="UCSI7h9hydQ40K5MJHnCrQvw",
            title="Interview with François Chollet on ARC-AGI",
            description="François Chollet discusses reasoning benchmarks.",
            published_at=now - timedelta(days=3),
            views=10_000,
            likes=50,
            comments=2,
        )
        rare_mat = [
            _make_video(
                video_id=f"wl_mat_{i}",
                channel_handle="WelchLabs",
                channel_id="UConVfxXodg78Tzh5nNu85Ew",
                published_at=now - timedelta(days=25 + i),
                views=300_000,
            )
            for i in range(3)
        ]
        rare_low = _make_video(
            video_id="wl_low",
            channel_handle="WelchLabs",
            channel_id="UConVfxXodg78Tzh5nNu85Ew",
            title="Attention Mechanism Visualization",
            published_at=now - timedelta(days=3),
            views=25_000,
            likes=500,
            comments=20,
        )

        floor_survivors, floor_stats = run_stage2_funnel(
            mature_np + [np_filler, np_guest_low] + rare_mat + [rare_low],
            channels=channels,
            guest_watchlist=guests,
            days=7,
            now=now,
        )
        floor_ids = {v["video_id"] for v in floor_survivors}
        self.assertNotIn("np_filler", floor_ids)
        self.assertIn("np_guest_low", floor_ids)
        self.assertIn("wl_low", floor_ids)
        self.assertGreaterEqual(floor_stats["dropped_quality_floor"], 1)

    def test_attach_step1_transcripts_budgets_mega_week_while_caching_full_transcripts(self) -> None:
        from builder_brief.podcast_funnel import STEP1_TOTAL_CHAR_BUDGET, attach_step1_transcripts

        self.assertEqual(STEP1_TOTAL_CHAR_BUDGET, 120_000)
        now = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)

        # Build 10 episodes each yielding ~20,000 transcript chars (200,000 total > 120,000 budget)
        survivors: list[dict] = []
        snippets_by_vid: dict[str, list[_FakeSnippet]] = {}
        for i in range(10):
            vid = f"megaVid{i:04d}"
            chapters = [
                {"title": "Intro", "start_seconds": 0, "timestamp": "00:00"},
                {"title": "Architecture", "start_seconds": 600, "timestamp": "10:00"},
                {"title": "Benchmarks", "start_seconds": 1200, "timestamp": "20:00"},
            ]
            survivors.append(
                _make_video(
                    video_id=vid,
                    channel_handle="aiDotEngineer",
                    channel_id="UCLKPca3kwwd-B59HNr-_lvA",
                    title=f"Mega Week Talk {i}",
                    published_at=now - timedelta(days=1),
                    duration_seconds=1800,
                    chapters=chapters,
                )
            )
            chunk = ("Deep technical benchmark architecture kernel memory detail. " * 115).strip()
            snippets_by_vid[vid] = [
                _FakeSnippet(text=f"Intro part {i}: {chunk}", start=0.0, duration=300.0),
                _FakeSnippet(text=f"Arch part {i}: {chunk}", start=600.0, duration=300.0),
                _FakeSnippet(text=f"Bench part {i}: {chunk}", start=1200.0, duration=550.0),
            ]

        def _fake_api_factory():
            inst = MagicMock()
            inst.list.side_effect = lambda vid: _FakeTranscriptList(
                [_FakeTranscript("en", is_generated=False, snippets=snippets_by_vid[vid])]
            )
            return inst

        api_cls = MagicMock(side_effect=_fake_api_factory)
        del api_cls.list_transcripts

        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp) / "cache" / "transcripts"
            with patch("builder_brief.youtube_transcript.YouTubeTranscriptApi", api_cls):
                attached = attach_step1_transcripts(
                    survivors,
                    cache_dir=cache_dir,
                    total_char_budget=STEP1_TOTAL_CHAR_BUDGET,
                )

            self.assertEqual(len(attached), 10)
            total_step1_chars = sum(len(ep["transcript"]) for ep in attached)
            self.assertLessEqual(total_step1_chars, STEP1_TOTAL_CHAR_BUDGET)
            self.assertGreater(total_step1_chars, 60_000)

            for i, ep in enumerate(attached):
                vid = f"megaVid{i:04d}"
                self.assertTrue(ep["transcript_budgeted"])
                self.assertFalse(ep["transcript_unavailable"])
                # Verify Step 1 excerpt retains multi-chapter coverage (Intro + Arch/Bench)
                self.assertIn("Intro", ep["transcript"])
                self.assertIn("Architecture", ep["transcript"])

                # Verify full raw transcript (>19k chars) was cached intact on disk for Step 2
                cached_file = cache_dir / f"{vid}.json"
                self.assertTrue(cached_file.is_file())
                cached_data = json.loads(cached_file.read_text(encoding="utf-8"))
                self.assertGreater(len(cached_data["transcript"]), 18_000)
                self.assertGreater(len(cached_data["transcript"]), len(ep["transcript"]))

        # Also verify TranscriptError degrades gracefully without crashing & redacts secrets
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp) / "cache" / "transcripts"
            from builder_brief.youtube_transcript import TranscriptError

            with patch(
                "builder_brief.podcast_funnel.fetch_transcript",
                side_effect=TranscriptError(
                    "paid source HTTP 500 key=super_secret_999 url=https://example.com?token=query_secret_888"
                ),
            ):
                err_out = attach_step1_transcripts(
                    [survivors[0]],
                    cache_dir=cache_dir,
                    paid_api_key="super_secret_999",
                )
            self.assertTrue(err_out[0]["transcript_unavailable"])
            self.assertEqual(err_out[0]["transcript"], "")
            self.assertNotIn("super_secret_999", err_out[0]["transcript_error"])
            self.assertNotIn("query_secret_888", err_out[0]["transcript_error"])

        # Also verify small week (<= budget) attaches full transcripts without budgeting
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp) / "cache" / "transcripts"
            with patch("builder_brief.youtube_transcript.YouTubeTranscriptApi", api_cls):
                small_out = attach_step1_transcripts(
                    [survivors[0]],
                    cache_dir=cache_dir,
                    total_char_budget=STEP1_TOTAL_CHAR_BUDGET,
                )
            self.assertFalse(small_out[0]["transcript_budgeted"])
            self.assertEqual(small_out[0]["transcript_chars"], small_out[0]["transcript_total_chars"])
            self.assertGreater(small_out[0]["transcript_chars"], 18_000)

        # Verify duration_seconds == 0 with non-empty title does NOT pass metadata(duration_seconds=0),
        # so fetch_watch_metadata runs and enforces the 90% coverage gate
        zero_dur_ep = _make_video(
            video_id="zeroDurVid1",
            channel_handle="dwarkeshpatel",
            channel_id="UCXl4i9dYBrFOabk0xGmbkRA",
            title="Unenriched RSS Episode",
            published_at=now - timedelta(days=1),
            duration_seconds=0,
            chapters=[],
        )
        partial_snippets = [
            _FakeSnippet(text="Opening discussion.", start=0.0, duration=10.0),
            _FakeSnippet(text="Stops halfway at 50 percent.", start=490.0, duration=10.0),
        ]
        partial_api = MagicMock(
            side_effect=lambda: MagicMock(
                list=MagicMock(
                    return_value=_FakeTranscriptList(
                        [_FakeTranscript("en", is_generated=False, snippets=partial_snippets)]
                    )
                )
            )
        )
        del partial_api.list_transcripts
        watch_session = MagicMock()
        watch_session.get.return_value = _make_http_resp(
            200,
            text=_make_watch_html(video_id="zeroDurVid1", title="Unenriched RSS Episode", duration_seconds=1000),
        )
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp) / "cache" / "transcripts"
            with patch("builder_brief.youtube_transcript.get_thread_session", return_value=watch_session):
                with patch("builder_brief.youtube_transcript.YouTubeTranscriptApi", partial_api):
                    zero_dur_out = attach_step1_transcripts([zero_dur_ep], cache_dir=cache_dir)

        self.assertEqual(watch_session.get.call_count, 1)
        self.assertTrue(zero_dur_out[0]["transcript_unavailable"])
        self.assertIn("coverage", zero_dur_out[0]["transcript_error"].lower())

    def test_attach_step1_transcripts_concurrent_order_and_partial_failure(self) -> None:
        import time
        from builder_brief.podcast_funnel import attach_step1_transcripts
        from builder_brief.youtube_transcript import TranscriptError

        now = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)
        survivors = [
            _make_video(
                video_id=f"concVid{i:04d}",
                channel_handle="dwarkeshpatel",
                channel_id="UCXl4i9dYBrFOabk0xGmbkRA",
                title=f"Concurrent Ep {i}",
                published_at=now - timedelta(days=1),
                duration_seconds=1800,
            )
            for i in range(5)
        ]

        # Reverse completion latency so later items finish earlier, plus 1 failure in the middle
        def _fake_fetch(vid: str, **_kwargs):
            idx = int(vid[-1])
            time.sleep((5 - idx) * 0.015)
            if idx == 2:
                raise TranscriptError("captions blocked from cloud IP")
            return {
                "video_id": vid,
                "url": f"https://youtu.be/{vid}",
                "title": f"Concurrent Ep {idx}",
                "channel": "Dwarkesh Patel",
                "duration_seconds": 1800,
                "chapters": [],
                "transcript": f"[00:00] Transcript text for {vid}.",
                "language": "en",
                "source": "free",
                "coverage": 1.0,
                "cached": False,
            }

        with tempfile.TemporaryDirectory() as tmp:
            with patch("builder_brief.podcast_funnel.fetch_transcript", side_effect=_fake_fetch):
                attached = attach_step1_transcripts(survivors, cache_dir=Path(tmp), max_workers=3)

        self.assertEqual([ep["video_id"] for ep in attached], [f"concVid{i:04d}" for i in range(5)])
        self.assertTrue(attached[2]["transcript_unavailable"])
        self.assertIn("captions blocked", attached[2]["transcript_error"])
        for ok_idx in (0, 1, 3, 4):
            self.assertFalse(attached[ok_idx]["transcript_unavailable"])
            self.assertIn(f"concVid{ok_idx:04d}", attached[ok_idx]["transcript"])

    def test_clean_podcast_description_strips_sponsors_nfkc_lex_and_caps_at_4000(self) -> None:
        from builder_brief import drafter, feed_client
        from builder_brief.podcast_funnel import PODCAST_DESC_MAX_CHARS, clean_podcast_description

        self.assertEqual(PODCAST_DESC_MAX_CHARS, 4000)

        # 1. Dwarkesh-style Unicode mathematical bold headers + >2000-char editorial prose
        dwarkesh_intro = (
            "Sergey Levine is a co-founder of Physical Intelligence and a professor at UC Berkeley.\n\n"
            + ("Simulation helps iterate fast, but physical robot data remains the ultimate bottleneck. " * 25).strip()
        )
        dwarkesh_raw = (
            dwarkesh_intro
            + "\n\n𝐄𝐏𝐈𝐒𝐎𝐃𝐄 𝐋𝐈𝐍𝐊𝐒\nhttps://physicalintelligence.company\n\n"
            + "𝐒𝐏𝐎𝐍𝐒𝐎𝐑𝐒\n* WorkOS Atlas helps enterprises ship auth fast.\n\n"
            + "* Jane Street builds quantitative trading systems.\n\n"
            + "To sponsor a future episode, visit https://dwarkesh.com/advertise.\n\n"
            + "𝐓𝐈𝐌𝐄𝐒𝐓𝐀𝐌𝐏𝐒\n00:00 Intro\n12:30 Simulation\n45:00 Real-world data"
        )
        dwarkesh_clean = clean_podcast_description(dwarkesh_raw)
        self.assertGreater(len(dwarkesh_clean), 2000)
        self.assertIn("Sergey Levine", dwarkesh_clean)
        self.assertNotIn("WorkOS", dwarkesh_clean)
        self.assertNotIn("Jane Street", dwarkesh_clean)
        self.assertNotIn("dwarkesh.com/advertise", dwarkesh_clean)
        self.assertNotIn("00:00 Intro", dwarkesh_clean)

        # 2. Pragmatic Engineer-style leading "—" divider paragraphs
        pe_raw = (
            "Shawn Wang co-founded the AI Engineer conference and Latent Space.\n\n"
            "We discuss career luck, engineering mental models, and generational fumbles.\n\n"
            "—\n*Brought to you by:*\n• turbopuffer – vector and full-text search engine.\n\n"
            "—\n*Where to find swyx:*\n• Website: https://swyx.io/\n\n"
            "—\n*Timestamps:*\n00:00 Intro\n05:10 Career luck\n18:40 AI Engineer"
        )
        pe_clean = clean_podcast_description(pe_raw)
        self.assertIn("Shawn Wang", pe_clean)
        self.assertIn("generational fumbles", pe_clean)
        self.assertNotIn("turbopuffer", pe_clean)
        self.assertNotIn("Where to find", pe_clean)
        self.assertNotIn("05:10 Career luck", pe_clean)

        # 3. Lex Fridman-style single-newline promo inside P00 + *CONTACT LEX:* / *SPONSORS:* / *OUTLINE:*
        lex_raw = (
            "Boris Cherny is the creator & lead of Claude Code at Anthropic. "
            "Katelyn Lesse leads Claude platform engineering.\n"
            "Thank you for listening ❤ Check out our sponsors: https://lexfridman.com/sponsors/ep507-sb\n"
            "See below for timestamps, transcript, and to give feedback, submit questions, contact Lex, etc.\n\n"
            "*CONTACT LEX:*\n*Feedback* - https://lexfridman.com/survey\n\n"
            "*EPISODE LINKS:*\nBoris's X: https://x.com/bcherny\n\n"
            "*SPONSORS:*\n*LMNT:* Zero-sugar electrolyte drink mix.\n\n"
            "*OUTLINE:*\n0:00 - Introduction\n15:20 - Claude Code\n2:23:07 - Future\n\n"
            "*PODCAST LINKS:*\n- Apple Podcasts: https://apple.co/2lwqZIr\n\n"
            "*SOCIAL LINKS:*\n- X: https://x.com/lexfridman"
        )
        lex_clean = clean_podcast_description(lex_raw)
        self.assertEqual(
            lex_clean,
            "Boris Cherny is the creator & lead of Claude Code at Anthropic. "
            "Katelyn Lesse leads Claude platform engineering.",
        )

        # 4. Latent Space-style editorial resumption after noise + Sources/Chapters stripping
        ls_raw = (
            "Daniel Balsam (Goodfire CTO) discusses activation probes for reward hacking.\n\n"
            "Sponsors\nAcme Cloud gives you $500 free credits.\n\n"
            "In this episode\n• How to test alignment with open loopholes\n• Compressing activations 100x\n\n"
            "Sources\nReplay experiment — https://goodfire.com/research/replay\n\n"
            "Chapters\n00:00 Intro\n10:00 Probes\n40:49 Attention"
        )
        ls_clean = clean_podcast_description(ls_raw)
        self.assertIn("activation probes", ls_clean)
        self.assertIn("In this episode", ls_clean)
        self.assertIn("Compressing activations 100x", ls_clean)
        self.assertNotIn("Acme Cloud", ls_clean)
        self.assertNotIn("goodfire.com/research/replay", ls_clean)
        self.assertNotIn("40:49 Attention", ls_clean)

        # 5. All-noise input falls back to bounded raw description instead of empty string
        all_noise = "SPONSORS:\nOnly sponsor text with no editorial paragraph."
        fallback = clean_podcast_description(all_noise)
        self.assertTrue(fallback)
        self.assertIn("Only sponsor text", fallback)

        # 6. Oversized editorial prose (>4500 chars) truncates cleanly at paragraph boundary <=4000 with ...
        long_paras = "\n\n".join(
            f"Paragraph {i}: " + ("Detailed engineering architecture analysis. " * 14).strip()
            for i in range(1, 11)
        )
        self.assertGreater(len(long_paras), 4500)
        capped = clean_podcast_description(long_paras, max_chars=4000)
        self.assertLessEqual(len(capped), 4000)
        self.assertTrue(capped.endswith("..."))
        self.assertIn("Paragraph 1:", capped)

        # 7. Wiring: _strip_creator_analytics, _format_morning_podcast_metadata_context, and drafter keep >1200 clean chars
        with tempfile.TemporaryDirectory() as tmp:
            ep = {
                "video_id": "dwarkesh123",
                "title": "Robotics Deep Dive",
                "channel_name": "Dwarkesh Patel",
                "url": "https://youtu.be/dwarkesh123",
                "published_at": "2026-12-22T12:00:00+00:00",
                "duration_seconds": 4200,
                "description": dwarkesh_raw,
                "chapters": [{"timestamp": "00:00", "title": "Intro"}],
                "views": 100000,
            }
            stripped = feed_client._strip_creator_analytics([ep], cache_dir=Path(tmp))
            self.assertNotIn("views", stripped[0])
            self.assertGreater(len(stripped[0]["description"]), 2000)
            self.assertNotIn("WorkOS", stripped[0]["description"])

            morning_ctx = feed_client._format_morning_podcast_metadata_context(
                {"mode": "central_feed", "days": 7, "episodes": [ep]}
            )
            self.assertIn("Sergey Levine", morning_ctx)
            self.assertNotIn("WorkOS", morning_ctx)
            self.assertGreater(len(morning_ctx), 2000)

            drafter_ctx = drafter._format_podcast_episodes_context(
                {"mode": "central_feed", "days": 7, "date": "2026-12-26", "stats": {"metadata_only": True}, "episodes": [ep]}
            )
            self.assertIn("Sergey Levine", drafter_ctx)
            self.assertNotIn("WorkOS", drafter_ctx)
            self.assertGreater(len(drafter_ctx), 2000)

    def test_clean_podcast_description_preserves_prose_and_catches_lenny_and_inline_sponsors(self) -> None:
        from builder_brief.podcast_funnel import clean_podcast_description

        # 1. Realistic AI/engineering prose starting with generic words must NOT be dropped or truncate trailing paragraphs
        prose_raw = (
            "Highlights from the paper include a 3x throughput jump on H100 clusters.\n\n"
            "Sources of high-quality verifiable trajectories remain the main RL bottleneck.\n\n"
            "Contact centers are adopting low-latency voice agents for tier-1 triage.\n\n"
            "Follow the power grid constraints that dictate next-gen datacenter buildouts.\n\n"
            "More on how FlashAttention-3 overlaps GEMM and softmax across warpgroups."
        )
        prose_clean = clean_podcast_description(prose_raw)
        self.assertIn("Highlights from the paper", prose_clean)
        self.assertIn("Sources of high-quality verifiable trajectories", prose_clean)
        self.assertIn("Contact centers are adopting", prose_clean)
        self.assertIn("Follow the power grid constraints", prose_clean)
        self.assertIn("FlashAttention-3 overlaps GEMM", prose_clean)

        # 2. Lenny/Pragmatic "*In this episode, we cover:*" followed by blank line + timestamps must be stripped, not shadowed
        lenny_raw = (
            "Jeff Patton explains user story mapping and product discovery.\n\n"
            "*In this episode, we cover:*\n\n"
            "(00:00) Teaser\n(02:30) Product culture\n(14:41) Outcomes vs output"
        )
        lenny_clean = clean_podcast_description(lenny_raw)
        self.assertIn("Jeff Patton explains", lenny_clean)
        self.assertNotIn("we cover", lenny_clean)
        self.assertNotIn("Product culture", lenny_clean)

        # 3. Single-newline sponsor line inside an editorial-header paragraph must still be stripped
        inline_sponsor_raw = (
            "In this episode\n"
            "• How activation probes catch reward hacking\n"
            "Thank you for listening ❤ Check out our sponsors: https://example.com/sponsors"
        )
        inline_clean = clean_podcast_description(inline_sponsor_raw)
        self.assertIn("activation probes catch reward hacking", inline_clean)
        self.assertNotIn("Check out our sponsors", inline_clean)


if __name__ == "__main__":
    unittest.main()
