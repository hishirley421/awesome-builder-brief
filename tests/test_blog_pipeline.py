from __future__ import annotations

import os
import socket
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch


class BlogPipelineTests(unittest.TestCase):
    def test_parse_feed_xml_handles_rss_atom_relative_links_and_control_chars(self) -> None:
        from builder_brief.blog_fetcher import parse_feed_xml

        rss_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">'
            "<channel><title>Builder\x08 Blog</title><link>https://builder.example/</link>"
            "<item><title>KV Cache Tricks\x0c</title>"
            "<link>https://builder.example/posts/kv-cache</link>"
            "<pubDate>Mon, 21 Dec 2026 10:00:00 GMT</pubDate>"
            "<description>Short blurb</description>"
            "<content:encoded><![CDATA[<p>Full body with <b>details</b> and numbers.</p>]]></content:encoded>"
            "</item>"
            "<item><title></title>"
            "<link>https://builder.example/posts/evaluation-at-expedia-group</link>"
            "<pubDate>Mon, 21 Dec 2026 09:00:00 GMT</pubDate>"
            "<description>Fallback title test</description>"
            "</item>"
            "</channel></rss>"
        )
        meta, items = parse_feed_xml(rss_xml, base_url="https://builder.example/rss.xml")
        self.assertEqual(meta["title"], "Builder Blog")
        self.assertEqual(meta["site_url"], "https://builder.example/")
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["title"], "KV Cache Tricks")
        self.assertIn("Full body with details and numbers.", items[0]["rss_text"])
        self.assertEqual(items[1]["title"], "Evaluation At Expedia Group")

        atom_xml = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<feed xmlns="http://www.w3.org/2005/Atom">'
            "<title>Atom Builder</title>"
            '<link rel="alternate" href="https://atom.example/"/>'
            "<entry>"
            "<title>Relative Link Entry</title>"
            '<link rel="alternate" href="/posts/relative-entry"/>'
            "<published>2026-12-21T12:00:00Z</published>"
            "<content type=\"html\">&lt;p&gt;Atom content body.&lt;/p&gt;</content>"
            "</entry></feed>"
        )
        atom_meta, atom_items = parse_feed_xml(atom_xml, base_url="https://atom.example/feed.atom")
        self.assertEqual(atom_meta["title"], "Atom Builder")
        self.assertEqual(len(atom_items), 1)
        self.assertEqual(atom_items[0]["url"], "https://atom.example/posts/relative-entry")
        self.assertIn("Atom content body.", atom_items[0]["rss_text"])

    def test_fetch_blog_feed_blocks_ssrf_redirect_to_loopback(self) -> None:
        from builder_brief import blog_fetcher, io_utils

        def _dns_record(ip: str) -> tuple:
            return (socket.AF_INET, socket.SOCK_STREAM, 0, "", (ip, 443))

        sess = MagicMock()
        hop1 = MagicMock(status_code=302, headers={"Location": "http://127.0.0.1/secret.xml"})
        hop1.iter_content.return_value = iter(())
        sess.get.return_value = hop1

        blog = {"id": "evil", "name": "Evil Feed", "feed_url": "https://public.example/rss.xml", "category": "builder"}
        with patch.object(io_utils.socket, "getaddrinfo", return_value=[_dns_record("93.184.216.34")]), patch.object(
            blog_fetcher, "get_thread_session", return_value=sess
        ):
            with self.assertRaises(RuntimeError):
                blog_fetcher.fetch_blog_feed(blog)
        self.assertEqual(sess.get.call_count, 1)
        self.assertIs(sess.get.call_args.kwargs.get("allow_redirects"), False)

    def test_filter_and_rank_dedups_substack_guards_cms_burst_and_prioritizes_official_hf_and_builders(self) -> None:
        from builder_brief.blog_fetcher import filter_and_rank_blog_posts

        now = datetime(2026, 12, 23, 3, 0, tzinfo=timezone.utc)
        blogs_by_id = {
            "sebastianraschka": {"id": "sebastianraschka", "name": "Sebastian Raschka", "category": "builder"},
            "langchain": {"id": "langchain", "name": "LangChain Blog", "category": "lab"},
            "huggingface": {
                "id": "huggingface",
                "name": "Hugging Face Blog",
                "category": "lab",
                "prefer_official_path": True,
            },
        }
        items = [
            # Substack duplicate title: short cross-post (newer) vs full essay (older) -> keep full essay!
            {
                "blog_id": "sebastianraschka",
                "blog_name": "Sebastian Raschka",
                "category": "builder",
                "title": "Looped Transformers, Qwen4 on the DGX Spark",
                "url": "https://magazine.sebastianraschka.com/p/looped-short-c1d704e3",
                "published_at": "2026-12-21T22:53:28+00:00",
                "rss_text": "Short companion summary " * 20,
            },
            {
                "blog_id": "sebastianraschka",
                "blog_name": "Sebastian Raschka",
                "category": "builder",
                "title": "Looped Transformers, Qwen4 on the DGX Spark",
                "url": "https://magazine.sebastianraschka.com/p/roundup-looped-transformers-qwen4",
                "published_at": "2026-12-19T12:51:30+00:00",
                "rss_text": "Full deep engineering essay body " * 200,
            },
            # LangChain: 2 genuine new posts + 6 Webflow bulk-migration posts sharing exact same second
            {
                "blog_id": "langchain",
                "blog_name": "LangChain Blog",
                "category": "lab",
                "title": "Building Persistent Agents",
                "url": "https://www.langchain.com/blog/building-persistent-agents",
                "published_at": "2026-12-23T00:58:55+00:00",
                "rss_text": "Persistent agents overview " * 10,
            },
            {
                "blog_id": "langchain",
                "blog_name": "LangChain Blog",
                "category": "lab",
                "title": "Patterns for Building Persistent Agents",
                "url": "https://www.langchain.com/blog/patterns-for-building-persistent-agents",
                "published_at": "2026-12-21T17:50:40+00:00",
                "rss_text": "Patterns overview " * 10,
            },
            *[
                {
                    "blog_id": "langchain",
                    "blog_name": "LangChain Blog",
                    "category": "lab",
                    "title": f"Backfilled Post {i}",
                    "url": f"https://www.langchain.com/blog/backfill-{i}",
                    "published_at": "2026-12-20T21:47:18+00:00",
                    "rss_text": "Migrated content",
                }
                for i in range(6)
            ],
            # Hugging Face: 2 newer partner posts (/blog/<org>/<slug>) + 3 official posts (/blog/<slug>)
            {
                "blog_id": "huggingface",
                "blog_name": "Hugging Face Blog",
                "category": "lab",
                "title": "Partner Post A",
                "url": "https://huggingface.co/blog/vendorA/post-a",
                "published_at": "2026-12-22T18:00:00+00:00",
                "rss_text": "",
            },
            {
                "blog_id": "huggingface",
                "blog_name": "Hugging Face Blog",
                "category": "lab",
                "title": "Partner Post B",
                "url": "https://huggingface.co/blog/vendorB/post-b",
                "published_at": "2026-12-22T17:00:00+00:00",
                "rss_text": "",
            },
            {
                "blog_id": "huggingface",
                "blog_name": "Hugging Face Blog",
                "category": "lab",
                "title": "Official HF 1",
                "url": "https://huggingface.co/blog/qwen4-harness-adapters",
                "published_at": "2026-12-18T10:00:00+00:00",
                "rss_text": "",
            },
            {
                "blog_id": "huggingface",
                "blog_name": "Hugging Face Blog",
                "category": "lab",
                "title": "Official HF 2",
                "url": "https://huggingface.co/blog/smolswarm",
                "published_at": "2026-12-17T10:00:00+00:00",
                "rss_text": "",
            },
            {
                "blog_id": "huggingface",
                "blog_name": "Hugging Face Blog",
                "category": "lab",
                "title": "Official HF 3",
                "url": "https://huggingface.co/blog/mapping-evaluation-ecosystem",
                "published_at": "2026-12-17T09:00:00+00:00",
                "rss_text": "",
            },
        ]

        survivors, stats = filter_and_rank_blog_posts(
            items,
            blogs_by_id=blogs_by_id,
            window_days=7,
            per_blog_cap=3,
            now=now,
        )
        # 1 Raschka (deduped) + 2 LangChain (burst dropped) + 3 Official HF (prioritized over partner posts) = 6
        self.assertEqual(len(survivors), 6)
        self.assertEqual(stats["dropped_title_dup"], 1)
        self.assertEqual(stats["dropped_burst"], 6)

        # Independent builder ranked ahead of lab posts
        self.assertEqual(survivors[0]["blog_id"], "sebastianraschka")
        self.assertIn("roundup-looped-transformers-qwen4", survivors[0]["url"])

        hf_urls = [p["url"] for p in survivors if p["blog_id"] == "huggingface"]
        self.assertEqual(
            hf_urls,
            [
                "https://huggingface.co/blog/qwen4-harness-adapters",
                "https://huggingface.co/blog/smolswarm",
                "https://huggingface.co/blog/mapping-evaluation-ecosystem",
            ],
        )

    def test_enrichment_paywall_detection_and_context_formatting(self) -> None:
        from builder_brief import blog_fetcher

        posts = [
            {
                "blog_id": "anthropic_research",
                "blog_name": "Anthropic Research",
                "category": "lab",
                "title": "FlashProve Efficiency",
                "url": "https://www.anthropic.com/research/progress-on-flashprove",
                "published_at": "2026-12-17T00:00:00+00:00",
                "rss_text": "Short RSS abstract.",
            },
            {
                "blog_id": "sebastianraschka",
                "blog_name": "Sebastian Raschka",
                "category": "builder",
                "title": "Is It Still Worth Learning to Code?",
                "url": "https://magazine.sebastianraschka.com/p/worth-coding",
                "published_at": "2026-12-21T23:10:40+00:00",
                "rss_text": "Short preview paragraph. This post is for paid subscribers only.",
            },
        ]

        def _fake_fetch(url: str, **_kwargs) -> str:
            if "flashprove" in url:
                return "FlashProve cryptographic proof benchmarks and memory bounds. " * 40
            return "Short preview paragraph. This post is for paid subscribers only."

        with patch.object(blog_fetcher, "fetch_public_article_text", side_effect=_fake_fetch):
            enriched = blog_fetcher.enrich_blog_posts(posts, max_chars=12000)

        self.assertFalse(enriched[0]["excerpt_only"])
        self.assertGreater(len(enriched[0]["content"]), 1200)
        self.assertTrue(enriched[1]["excerpt_only"])
        self.assertTrue(enriched[1]["excerpt_reason"])

        ctx = blog_fetcher.format_blog_context(
            enriched,
            {"mode": "central_feed", "window_days": 7, "blogs_polled": 14},
            recent_headlines=[{"date": "2026-12-16", "title": "Old Headline"}],
        )
        self.assertIn("[Paywalled / Excerpt Only:", ctx)
        self.assertIn("RECENT_HEADLINES_BEGIN", ctx)
        self.assertIn("Old Headline", ctx)
        self.assertIn("FlashProve cryptographic proof benchmarks", ctx)

    def test_blog_state_is_read_only_until_record_blog_digest_and_prunes_archives(self) -> None:
        from builder_brief.blog_fetcher import load_blog_state, record_blog_digest

        fixed_now = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state_dir = root / "state"
            arch_dir = root / "digests" / "blog-weekly"
            arch_dir.mkdir(parents=True)
            stale_file = arch_dir / "2020-W01.md"
            stale_file.write_text("# stale\n", encoding="utf-8")

            # Read-only load on empty dir creates no state files
            sent0, heads0 = load_blog_state(state_dir, tz_name="UTC", now=fixed_now)
            self.assertEqual(sent0, set())
            self.assertEqual(heads0, [])
            self.assertFalse((state_dir / "blog_sent_urls.json").exists())

            draft = (
                "# Builder Blog Shortlist · 2026-12-23 (7d)\n\n"
                "## Weekly Overview\n\n"
                "| # | Blog | Post | Published | One-Line Focus |\n"
                "| :--- | :--- | :--- | :--- | :--- |\n"
                "| 1 | Boris Cherny | [We are entering the software singularity](https://borischerny.com/ai/2026/12/21/software-singularity.html) | 2026-12-21 | Singularity thesis |\n\n"
                "## Article Briefs\n\n"
                "### 1. [Boris Cherny: We are entering the software singularity](https://borischerny.com/ai/2026/12/21/software-singularity.html)\n\n"
                "**30-Second Summary:** Concrete summary.\n"
            )
            summary = record_blog_digest(
                draft,
                state_dir,
                tz_name="UTC",
                archive_dir=arch_dir,
                retention_days=7,
                now=fixed_now,
            )
            self.assertGreaterEqual(summary["urls_recorded"], 1)
            self.assertGreaterEqual(summary["headlines_recorded"], 1)
            self.assertFalse(stale_file.exists())

            # Immediately visible within 30d window
            sent1, heads1 = load_blog_state(state_dir, tz_name="UTC", now=fixed_now + timedelta(days=10))
            self.assertIn("https://borischerny.com/ai/2026/12/21/software-singularity.html", sent1)
            self.assertEqual(len(heads1), 1)

            # Headlines expire after 14d; URLs expire after 30d
            sent2, heads2 = load_blog_state(state_dir, tz_name="UTC", now=fixed_now + timedelta(days=20))
            self.assertIn("https://borischerny.com/ai/2026/12/21/software-singularity.html", sent2)
            self.assertEqual(heads2, [])

            sent3, _ = load_blog_state(state_dir, tz_name="UTC", now=fixed_now + timedelta(days=35))
            self.assertEqual(sent3, set())

    def test_fetch_blog_article_caches_falls_back_to_central_feed_and_prunes_cache(self) -> None:
        from builder_brief import blog_fetcher, io_utils

        fixed_now = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc)
        target_url = "https://www.anthropic.com/research/will-claude-discover-dark-matter"
        feed_items = [
            {
                "blog_id": "anthropic_research",
                "blog_name": "Anthropic Research",
                "title": "Will Claude discover dark matter?",
                "url": target_url,
                "published_at": "2026-12-22T00:00:00+00:00",
                "content": "Cal Axion LC dark matter search accelerated by Claude. " * 40,
                "excerpt_only": False,
                "excerpt_reason": "",
            }
        ]

        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = Path(tmp) / "cache" / "blogs"
            # Live fetch returns empty (simulating macOS TUN fake-IP SSRF block) -> central feed fallback succeeds!
            with patch.object(blog_fetcher, "fetch_public_article_text", return_value=""):
                res1 = blog_fetcher.fetch_blog_article(
                    target_url,
                    cache_dir=cache_dir,
                    feed_items=feed_items,
                    now=fixed_now,
                )
            self.assertEqual(res1["source"], "central_feed")
            self.assertFalse(res1["cached"])
            self.assertFalse(res1["excerpt_only"])
            self.assertIn("Cal Axion LC", res1["content"])

            # Second call hits disk cache cleanly without needing feed_items or live fetch
            with patch.object(blog_fetcher, "fetch_public_article_text", side_effect=AssertionError("should use cache")):
                res2 = blog_fetcher.fetch_blog_article(
                    target_url,
                    cache_dir=cache_dir,
                    feed_items=[],
                    now=fixed_now + timedelta(days=1),
                )
            self.assertTrue(res2["cached"])
            self.assertIn("Cal Axion LC", res2["content"])

            # Prune expired blog cache entries (>7d) safely
            stale = cache_dir / "deadbeef01234567.json"
            stale.write_text("{}", encoding="utf-8")
            old_ts = (fixed_now - timedelta(days=10)).timestamp()
            os.utime(stale, (old_ts, old_ts))
            pruned = io_utils.prune_blog_cache(cache_dir, retention_days=7, now=fixed_now)
            self.assertEqual(pruned, 1)
            self.assertFalse(stale.exists())

    def test_parse_feed_xml_rejects_doctype_and_entity_declarations(self) -> None:
        from builder_brief import blog_fetcher

        dtd_xml = """<?xml version="1.0" encoding="UTF-8"?>
        <!DOCTYPE lolz [
          <!ENTITY lol "lol">
          <!ENTITY lol2 "&lol;&lol;">
        ]>
        <rss version="2.0"><channel><item><title>&lol2;</title><link>https://example.com/a</link></item></channel></rss>
        """
        with self.assertRaises(ValueError):
            blog_fetcher.parse_feed_xml(dtd_xml)

    def test_parse_feed_xml_handles_atom_xhtml_nested_elements(self) -> None:
        from builder_brief import blog_fetcher

        atom_xhtml = """<?xml version="1.0" encoding="utf-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom">
          <title>XHTML Lab</title>
          <entry>
            <title type="xhtml"><div xmlns="http://www.w3.org/1999/xhtml">Nested <em>XHTML</em> Title</div></title>
            <link rel="alternate" href="https://example.com/xhtml-post" />
            <published>2026-12-21T10:00:00Z</published>
            <content type="xhtml">
              <div xmlns="http://www.w3.org/1999/xhtml">
                <p>First paragraph of a standards-compliant Atom XHTML essay.</p>
                <p>Second paragraph with real engineering benchmarks.</p>
              </div>
            </content>
          </entry>
        </feed>
        """
        _meta, entries = blog_fetcher.parse_feed_xml(atom_xhtml)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["title"], "Nested XHTML Title")
        self.assertIn("First paragraph", entries[0]["rss_text"])
        self.assertIn("Second paragraph", entries[0]["rss_text"])

    def test_enrich_blog_posts_preserves_timed_out_post_instead_of_dropping(self) -> None:
        from builder_brief import blog_fetcher

        posts = [
            {"blog_id": "a", "title": "Kept 1", "url": "https://example.com/1", "rss_text": "Short preview 1"},
            {"blog_id": "b", "title": "Timed Out 2", "url": "https://example.com/2", "rss_text": "Short preview 2"},
        ]
        with patch(
            "builder_brief.blog_fetcher.parallel_map",
            return_value=[
                {**posts[0], "content": "Full body " * 200, "content_chars": 2000, "excerpt_only": False, "excerpt_reason": ""},
                None,
            ],
        ):
            enriched = blog_fetcher.enrich_blog_posts(posts)

        self.assertEqual(len(enriched), 2)
        self.assertTrue(all(isinstance(item, dict) for item in enriched))
        self.assertEqual(enriched[1]["url"], "https://example.com/2")
        self.assertTrue(enriched[1]["excerpt_only"])
        self.assertEqual(enriched[1]["content"], "Short preview 2")

    def test_detect_excerpt_only_flags_trailing_paywall_beyond_2500_chars_and_avoids_broad_false_positive(self) -> None:
        from builder_brief import blog_fetcher
        long_substack_preview = ("Intro paragraph about LLM systems and kernels. " * 70) + (
            "\n\nThis post is for paid subscribers only. Subscribe to continue reading."
        )
        self.assertGreater(len(long_substack_preview), 2500)
        flagged, reason = blog_fetcher.detect_excerpt_only(long_substack_preview)
        self.assertTrue(flagged)
        self.assertIn("paid", reason.lower())

        free_essay_with_reference = (
            "Full open essay discussing compiler passes and benchmarks. " * 35
            + "For background notes, continue reading on our GitHub wiki."
        )
        flagged_free, _ = blog_fetcher.detect_excerpt_only(free_essay_with_reference)
        self.assertFalse(flagged_free)

    def test_fetch_public_xml_rejects_oversized_feed_and_honors_charset(self) -> None:
        from builder_brief import blog_fetcher

        # 1) Oversized stream raises explicit RuntimeError instead of silently truncating XML
        big_resp = MagicMock()
        big_resp.status_code = 200
        big_resp.headers = {"Content-Type": "application/xml; charset=utf-8"}
        big_resp.iter_content.return_value = [b"<rss>" + b"x" * 600, b"y" * 600]
        big_resp.close = MagicMock()
        sess = MagicMock()
        sess.get.return_value = big_resp
        with patch("builder_brief.blog_fetcher.validate_public_url", return_value=(True, "")), patch(
            "builder_brief.blog_fetcher.get_thread_session", return_value=sess
        ):
            with self.assertRaisesRegex(RuntimeError, "max size"):
                blog_fetcher._fetch_public_xml("https://example.com/big.xml", max_bytes=1024)

        # 2) Non-UTF-8 Latin-1 feed decoded via response charset cleanly
        latin1_xml = '<?xml version="1.0" encoding="ISO-8859-1"?><rss><channel><title>Caf\xe9</title></channel></rss>'.encode(
            "iso-8859-1"
        )
        l1_resp = MagicMock()
        l1_resp.status_code = 200
        l1_resp.headers = {"Content-Type": "application/xml; charset=iso-8859-1"}
        l1_resp.encoding = "iso-8859-1"
        l1_resp.iter_content.return_value = [latin1_xml]
        l1_resp.close = MagicMock()
        sess.get.return_value = l1_resp
        with patch("builder_brief.blog_fetcher.validate_public_url", return_value=(True, "")), patch(
            "builder_brief.blog_fetcher.get_thread_session", return_value=sess
        ):
            decoded, _final = blog_fetcher._fetch_public_xml("https://example.com/latin1.xml")
        self.assertIn("Café", decoded)

    def test_all_burst_fallback_sorts_deterministically_and_partial_cache_normalizes_keys(self) -> None:
        from builder_brief import blog_fetcher

        fixed_now = datetime(2026, 12, 23, 10, 0, tzinfo=timezone.utc)
        same_ts = "2026-12-20T21:47:18+00:00"
        burst_items = [
            {"blog_id": "lc", "blog_name": "LC", "category": "lab", "title": f"Post {i}", "url": f"https://lc.example/{i}", "published_at": same_ts, "rss_text": "x" * length}
            for i, length in enumerate((100, 3000, 500, 2500, 200, 1500))
        ]
        kept, _stats = blog_fetcher.filter_and_rank_blog_posts(
            burst_items,
            blogs_by_id={"lc": {"id": "lc", "name": "LC", "category": "lab"}},
            window_days=7,
            per_blog_cap=3,
            now=fixed_now,
        )
        self.assertEqual({item["url"] for item in kept}, {"https://lc.example/1", "https://lc.example/3"})

        # Partial cache JSON missing optional keys still returns a normalized complete dict
        with tempfile.TemporaryDirectory() as tmp:
            c_dir = Path(tmp)
            target_url = "https://example.com/partial-cache"
            cache_path = blog_fetcher._blog_cache_path(c_dir, target_url)
            cache_path.write_text('{"content": "Cached body text here."}', encoding="utf-8")
            doc = blog_fetcher.fetch_blog_article(target_url, cache_dir=c_dir, now=fixed_now)
            for req_key in ("url", "title", "blog_name", "published_at", "content", "char_count", "excerpt_only", "excerpt_reason", "source"):
                self.assertIn(req_key, doc)
            self.assertTrue(doc["cached"])
            self.assertFalse(hasattr(blog_fetcher, "_HTML_TITLE_RE"))

    def test_lab_pr_filter_rss_categories_and_hf_org_official_path_leave_builders_untouched(self) -> None:
        from builder_brief.blog_fetcher import filter_and_rank_blog_posts, parse_feed_xml

        # 1) parse_feed_xml captures RSS <category> and Atom <category term=...>
        rss_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            "<rss version=\"2.0\"><channel><title>Lab</title><item>"
            "<title>Messages API to Rust</title>"
            "<link>https://www.anthropic.com/research/migrating-api-to-rust</link>"
            "<pubDate>Wed, 23 Dec 2026 00:00:00 GMT</pubDate>"
            "<category>Engineering</category>"
            "</item></channel></rss>"
        )
        _, rss_items = parse_feed_xml(rss_xml)
        self.assertEqual(rss_items[0]["categories"], ["Engineering"])

        atom_xml = (
            '<?xml version="1.0" encoding="utf-8"?>'
            '<feed xmlns="http://www.w3.org/2005/Atom"><title>Atom</title><entry>'
            "<title>Eval Post</title>"
            '<link rel="alternate" href="https://example.com/eval"/>'
            "<published>2026-12-23T00:00:00Z</published>"
            '<category term="Best practices"/>'
            "</entry></feed>"
        )
        _, atom_items = parse_feed_xml(atom_xml)
        self.assertEqual(atom_items[0]["categories"], ["Best practices"])

        # 2) Layer-1 deterministic PR/promo/category filtering runs on lab feeds only, never builders
        now = datetime(2026, 12, 24, 3, 0, tzinfo=timezone.utc)
        blogs_by_id = {
            "langchain": {"id": "langchain", "name": "LangChain Blog", "category": "lab"},
            "huggingface": {"id": "huggingface", "name": "Hugging Face Blog", "category": "lab", "prefer_official_path": True},
            "custom_lab": {
                "id": "custom_lab",
                "name": "Custom Lab",
                "category": "lab",
                "include_categories": ["Engineering", "Best practices"],
            },
            "simonwillison": {"id": "simonwillison", "name": "Simon Willison", "category": "builder"},
        }
        items = [
            # Real lab engineering -> KEEP
            {
                "blog_id": "langchain",
                "blog_name": "LangChain Blog",
                "category": "lab",
                "title": "How current models misbehave",
                "url": "https://www.langchain.com/blog/how-current-models-misbehave",
                "published_at": "2026-12-23T12:00:00+00:00",
                "rss_text": "We ran 13 models through four realistic agent scenarios.",
            },
            # Obvious lab PR/GA/newsletter/changelog/customer-case -> DROP
            {
                "blog_id": "langchain",
                "blog_name": "LangChain Blog",
                "category": "lab",
                "title": "LangSmith BYOC is now available on AWS, Azure, and Google Cloud",
                "url": "https://www.langchain.com/blog/langsmith-byoc-aws-gc-azure",
                "published_at": "2026-12-23T11:00:00+00:00",
                "rss_text": "LangSmith BYOC now runs on AWS (GA).",
            },
            {
                "blog_id": "langchain",
                "blog_name": "LangChain Blog",
                "category": "lab",
                "title": "August 2026: LangChain Newsletter — Managed Agents, LLM Gateway, and More",
                "url": "https://www.langchain.com/blog/august-2026-langchain-newsletter",
                "published_at": "2026-12-23T10:00:00+00:00",
                "rss_text": "Monthly newsletter recap.",
            },
            {
                "blog_id": "langchain",
                "blog_name": "LangChain Blog",
                "category": "lab",
                "title": "What's New in Managed Agents: schedules and Slack reactions",
                "url": "https://www.langchain.com/blog/managed-deep-agents-whats-new",
                "published_at": "2026-12-23T09:00:00+00:00",
                "rss_text": "Release notes.",
            },
            {
                "blog_id": "langchain",
                "blog_name": "LangChain Blog",
                "category": "lab",
                "title": "Introducing Polly: Your AI Agent Engineer",
                "url": "https://www.langchain.com/blog/introducing-polly-your-ai-agent-engineer",
                "published_at": "2026-12-23T08:00:00+00:00",
                "rss_text": "Meet Polly, your AI agent engineer in LangSmith.",
            },
            # HF hackathon URL slug -> DROP; /blog/huggingface/<slug> treated as official ahead of third-party vendor
            {
                "blog_id": "huggingface",
                "blog_name": "Hugging Face Blog",
                "category": "lab",
                "title": "What You Can Build in 24 Hours on Lenovo ThinkStation",
                "url": "https://huggingface.co/blog/Dharma-AI/lenovo-nvidia-hackathon-thinkstation-pgx",
                "published_at": "2026-12-23T15:00:00+00:00",
                "rss_text": "",
            },
            {
                "blog_id": "huggingface",
                "blog_name": "Hugging Face Blog",
                "category": "lab",
                "title": "Third-Party Partner Post",
                "url": "https://huggingface.co/blog/vendorX/partner-post",
                "published_at": "2026-12-23T14:00:00+00:00",
                "rss_text": "",
            },
            {
                "blog_id": "huggingface",
                "blog_name": "Hugging Face Blog",
                "category": "lab",
                "title": "Hugging Face Memo Series",
                "url": "https://huggingface.co/blog/huggingface/hugging-face-memo-series-security",
                "published_at": "2026-12-22T10:00:00+00:00",
                "rss_text": "",
            },
            # Category allowlist on custom_lab: drop Product updates, keep Engineering
            {
                "blog_id": "custom_lab",
                "blog_name": "Custom Lab",
                "category": "lab",
                "title": "New Enterprise Plugin Button",
                "url": "https://custom.lab/product-update",
                "published_at": "2026-12-23T10:00:00+00:00",
                "categories": ["Product updates"],
                "rss_text": "Product update.",
            },
            {
                "blog_id": "custom_lab",
                "blog_name": "Custom Lab",
                "category": "lab",
                "title": "Scaling Kernel Verification",
                "url": "https://custom.lab/kernel-verify",
                "published_at": "2026-12-23T09:00:00+00:00",
                "categories": ["Engineering"],
                "rss_text": "Deep engineering note.",
            },
            # Independent builder with "Newsletter" in title -> NEVER filtered by lab PR rules!
            {
                "blog_id": "simonwillison",
                "blog_name": "Simon Willison",
                "category": "builder",
                "title": "What's New in My Agent Newsletter Architecture",
                "url": "https://simonwillison.net/2026/Dec/23/newsletter-arch/",
                "published_at": "2026-12-23T10:00:00+00:00",
                "rss_text": "Independent builder engineering note.",
            },
        ]

        survivors, stats = filter_and_rank_blog_posts(
            items,
            blogs_by_id=blogs_by_id,
            window_days=7,
            per_blog_cap=1,
            now=now,
        )
        kept_urls = {p["url"] for p in survivors}
        self.assertEqual(stats["dropped_pr"], 6)
        self.assertIn("https://simonwillison.net/2026/Dec/23/newsletter-arch/", kept_urls)
        self.assertIn("https://www.langchain.com/blog/how-current-models-misbehave", kept_urls)
        self.assertIn("https://custom.lab/kernel-verify", kept_urls)
        self.assertNotIn("https://custom.lab/product-update", kept_urls)
        # With per_blog_cap=1, official /blog/huggingface/<slug> beats newer third-party /blog/vendorX/...
        self.assertIn("https://huggingface.co/blog/huggingface/hugging-face-memo-series-security", kept_urls)
        self.assertNotIn("https://huggingface.co/blog/vendorX/partner-post", kept_urls)

    def test_blog_rss_and_html_preserve_inline_links_without_inflating_paywall_prose_length(self) -> None:
        from builder_brief import blog_fetcher, io_utils

        rss_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">'
            "<channel><title>Builder Blog</title><link>https://builder.example/</link>"
            "<item><title>Software Singularity</title>"
            "<link>https://builder.example/posts/singularity</link>"
            "<pubDate>Mon, 21 Dec 2026 10:00:00 GMT</pubDate>"
            "<content:encoded><![CDATA["
            '<p>Read the <a href="https://metr.org/blog/2026-q4/">METR Q4 report</a> and '
            '<a href="/notes/evals">our eval notes</a>, plus <a href="#top">jump top</a>, '
            '<a href="javascript:void(0)">bad js</a>, and '
            '<a href="https://builder.example/posts/singularity">self link</a>.</p>'
            "]]></content:encoded></item></channel></rss>"
        )
        _meta, entries = blog_fetcher.parse_feed_xml(rss_xml, base_url="https://builder.example/feed.xml")
        body = entries[0]["rss_text"]
        self.assertIn("[METR Q4 report](https://metr.org/blog/2026-q4/)", body)
        self.assertIn("[our eval notes](https://builder.example/notes/evals)", body)
        self.assertNotIn("(#top)", body)
        self.assertNotIn("javascript:", body)
        self.assertNotIn("[self link](https://builder.example/posts/singularity)", body)

        # Inline URLs inside a short paywalled teaser must NOT push prose length past 1,200 chars
        short_teaser = (
            "Short teaser linking "
            + " ".join(
                f"[paper {i}](https://arxiv.org/abs/2612.{10000 + i}?very_long_ref_path=abcdefghij1234567890)"
                for i in range(20)
            )
        )
        self.assertGreater(len(short_teaser), 1500)
        is_exc, reason = blog_fetcher.detect_excerpt_only(short_teaser)
        self.assertTrue(is_exc, msg=f"Expected excerpt_only=True despite long URLs; got reason={reason!r}")

        # fetch_public_article_text prefers paragraph HTML with inline links over plain JSON-LD when comparable
        para_html = (
            '<html><head><script type="application/ld+json">'
            '{"articleBody": "' + ("Plain jsonld sentence without links. " * 30) + '"}'
            "</script></head><body>"
            + "".join(
                f'<p>Detailed systems analysis paragraph {i} citing '
                f'<a href="https://github.com/org/repo-{i}">repo {i}</a> and benchmarks for serving.</p>'
                for i in range(18)
            )
            + "</body></html>"
        ).encode("utf-8")
        sess = MagicMock()
        resp = MagicMock(
            status_code=200,
            headers={"Content-Type": "text/html; charset=utf-8"},
            encoding="utf-8",
            content=para_html,
        )
        resp.iter_content.return_value = iter([para_html])
        sess.get.return_value = resp
        with patch.object(
            io_utils.socket,
            "getaddrinfo",
            return_value=[(socket.AF_INET, socket.SOCK_STREAM, 0, "", ("93.184.216.34", 443))],
        ), patch.object(io_utils, "get_thread_session", return_value=sess):
            extracted = io_utils.fetch_public_article_text("https://public.example/essay", min_chars=100)
        self.assertIn("[repo 0](https://github.com/org/repo-0)", extracted)

    def test_enrich_blog_posts_reuses_prev_full_html_and_prevents_403_downgrade(self) -> None:
        from builder_brief import blog_fetcher, io_utils

        cached_full_url = "https://langchain.com/blog/cached-full-post"
        paywalled_prev_url = "https://example.com/blog/prev-excerpt"
        prev_full_text = ("Previously fetched full engineering article body with architecture benchmarks. " * 25).strip()
        prev_excerpt_text = ("Previously fetched 700-char excerpt that is longer than the short RSS teaser. " * 10).strip()

        prev_items_by_url = {
            io_utils.url_key(cached_full_url): {
                "url": cached_full_url,
                "content": prev_full_text,
                "fetched_html": True,
                "excerpt_only": False,
            },
            io_utils.url_key(paywalled_prev_url): {
                "url": paywalled_prev_url,
                "content": prev_excerpt_text,
                "fetched_html": True,
                "excerpt_only": True,
            },
        }
        posts = [
            {
                "blog_id": "langchain",
                "title": "Cached Full Post",
                "url": cached_full_url,
                "rss_text": "Short 40-char RSS teaser.",
            },
            {
                "blog_id": "custom",
                "title": "Prev Excerpt Post",
                "url": paywalled_prev_url,
                "rss_text": "Tiny teaser.",
            },
        ]

        called_urls: list[str] = []

        def _fake_fetch_html(url: str, **_kwargs) -> str:
            called_urls.append(url)
            return ""  # Simulate transient 403 / timeout

        with patch.object(blog_fetcher, "fetch_public_article_text", side_effect=_fake_fetch_html):
            enriched = blog_fetcher.enrich_blog_posts(posts, prev_items_by_url=prev_items_by_url)

        # Full cached post must be reused directly without re-fetching origin HTML
        self.assertEqual(called_urls, [paywalled_prev_url])
        self.assertEqual(enriched[0]["content"], prev_full_text)
        self.assertFalse(enriched[0]["excerpt_only"])
        self.assertTrue(enriched[0]["fetched_html"])
        # Excerpt-only post re-tried live fetch, failed (""), and preserved prior longer text without downgrade
        self.assertEqual(enriched[1]["content"], prev_excerpt_text)
        self.assertTrue(enriched[1]["excerpt_only"])

    def test_parse_anthropic_engineering_html_extracts_engineering_rsc_and_dom_fallback(self) -> None:
        import json

        from builder_brief import blog_fetcher

        rsc_chunk = (
            '1a:["$","div",null,{"posts":['
            '{"_id":"art-1","_type":"article","title":"Migrating our Messages API to Rust",'
            '"slug":{"current":"migrating-api-to-rust"},"articleType":"research",'
            '"publishedOn":"2026-11-25","category":"Engineering","summary":"How we ported hot paths to Rust."},'
            '{"_id":"art-dup","_type":"article","title":"Migrating our Messages API to Rust",'
            '"slug":{"current":"migrating-api-to-rust"},"articleType":"research",'
            '"publishedOn":"2026-11-25","category":"Engineering"},'
            '{"_id":"art-2","_type":"article","title":"Introducing Claude Opus 4.5",'
            '"slug":{"current":"claude-opus-4-5"},"articleType":"news",'
            '"publishedOn":"2026-11-24","category":"Models"},'
            '{"_id":"art-3","_type":"article","title":"Building effective harnesses",'
            '"slug":{"current":"effective-harnesses"},"articleType":"engineering",'
            '"publishedOn":"2026-11-13","category":"Engineering"}'
            "]}]"
        )
        rsc_html = (
            "<html><body><script>"
            f"self.__next_f.push([1,{json.dumps(rsc_chunk)}])"
            "</script></body></html>"
        )
        parsed = blog_fetcher.parse_anthropic_engineering_html(rsc_html)
        self.assertEqual(len(parsed), 2)
        by_url = {e["url"]: e for e in parsed}
        self.assertIn("https://www.anthropic.com/research/migrating-api-to-rust", by_url)
        self.assertIn("https://www.anthropic.com/engineering/effective-harnesses", by_url)
        self.assertNotIn("https://www.anthropic.com/news/claude-opus-4-5", by_url)
        self.assertEqual(
            by_url["https://www.anthropic.com/research/migrating-api-to-rust"]["title"],
            "Migrating our Messages API to Rust",
        )
        self.assertTrue(
            by_url["https://www.anthropic.com/research/migrating-api-to-rust"]["published_at"].startswith("2026-11-25")
        )
        self.assertIn(
            "ported hot paths to Rust",
            by_url["https://www.anthropic.com/research/migrating-api-to-rust"]["rss_text"],
        )

        # DOM-only fallback when __next_f payload is absent
        dom_html = (
            "<html><body><main>"
            '<article><a href="/research/agent-harness"><h2>Agent Harness Design</h2></a>'
            "<time>Nov 13, 2026</time></article>"
            "</main></body></html>"
        )
        dom_parsed = blog_fetcher.parse_anthropic_engineering_html(dom_html)
        self.assertEqual(len(dom_parsed), 1)
        self.assertEqual(dom_parsed[0]["url"], "https://www.anthropic.com/research/agent-harness")
        self.assertEqual(dom_parsed[0]["title"], "Agent Harness Design")
        self.assertTrue(dom_parsed[0]["published_at"].startswith("2026-11-13"))

    def test_fetch_blog_feed_prefers_html_index_and_falls_back_to_rss_mirror(self) -> None:
        import contextlib
        import io as _io
        import json

        from builder_brief import blog_fetcher

        blog_cfg = {
            "id": "anthropic_engineering",
            "name": "Anthropic Engineering",
            "html_index_url": "https://www.anthropic.com/engineering",
            "feed_url": "https://raw.githubusercontent.com/Olshansk/rss-feeds/main/feeds/feed_anthropic_engineering.xml",
            "site_url": "https://www.anthropic.com/engineering",
            "category": "lab",
        }
        rsc_payload = (
            '[{"_type":"article","title":"Direct Official Essay","slug":{"current":"direct-official"},'
            '"articleType":"research","publishedOn":"2026-12-20","category":"Engineering"}]'
        )
        valid_html = f"<html><script>self.__next_f.push([1,{json.dumps(rsc_payload)}])</script></html>"
        mirror_xml = (
            '<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel>'
            "<title>Anthropic Engineering Blog</title><link>https://www.anthropic.com/engineering</link>"
            "<item><title>Mirror Fallback Essay</title>"
            "<link>https://www.anthropic.com/research/mirror-fallback</link>"
            "<pubDate>Sat, 19 Dec 2026 00:00:00 +0000</pubDate></item></channel></rss>"
        )

        # Case A: Primary official HTML succeeds -> RSS mirror is NOT fetched
        called: list[str] = []

        def _primary_ok(url: str, **_kwargs):
            called.append(url)
            return valid_html, url

        with patch.object(blog_fetcher, "_fetch_public_document", side_effect=_primary_ok):
            _meta, entries = blog_fetcher.fetch_blog_feed(blog_cfg)
        self.assertEqual(called, ["https://www.anthropic.com/engineering"])
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["title"], "Direct Official Essay")
        self.assertEqual(entries[0]["blog_id"], "anthropic_engineering")
        self.assertEqual(entries[0]["category"], "lab")

        # Case B: Primary official HTML raises HTTP 403 -> warns & falls back to RSS mirror
        called_b: list[str] = []

        def _primary_403(url: str, **_kwargs):
            called_b.append(url)
            if "anthropic.com/engineering" in url:
                raise RuntimeError("HTTP 403 fetching https://www.anthropic.com/engineering")
            return mirror_xml, url

        err_buf_b = _io.StringIO()
        with patch.object(blog_fetcher, "_fetch_public_document", side_effect=_primary_403), contextlib.redirect_stderr(err_buf_b):
            _meta_b, entries_b = blog_fetcher.fetch_blog_feed(blog_cfg)
        self.assertEqual(len(called_b), 2)
        self.assertEqual(entries_b[0]["title"], "Mirror Fallback Essay")
        self.assertIn("falling back", err_buf_b.getvalue().lower())

        # Case C: Primary official HTML returns 200 with 0 parsed entries -> warns & falls back to RSS mirror
        called_c: list[str] = []

        def _primary_empty(url: str, **_kwargs):
            called_c.append(url)
            if "anthropic.com/engineering" in url:
                return "<html><body><div>Redesigned page</div></body></html>", url
            return mirror_xml, url

        err_buf_c = _io.StringIO()
        with patch.object(blog_fetcher, "_fetch_public_document", side_effect=_primary_empty), contextlib.redirect_stderr(err_buf_c):
            _meta_c, entries_c = blog_fetcher.fetch_blog_feed(blog_cfg)
        self.assertEqual(len(called_c), 2)
        self.assertEqual(entries_c[0]["title"], "Mirror Fallback Essay")
        self.assertIn("falling back", err_buf_c.getvalue().lower())

    def test_parse_anthropic_engineering_html_handles_nested_preceding_objects_and_split_chunks(self) -> None:
        import json

        from builder_brief import blog_fetcher

        # 1. Nested sub-object ("slug", "mainImage") serialized BEFORE "_type":"article"
        nested_payload = (
            '1b:["$","div",null,{"items":[{'
            '"slug":{"_type":"slug","current":"nested-before-type"},'
            '"mainImage":{"asset":{"_ref":"img-123"}},'
            '"_type":"article",'
            '"title":"Nested Object Before Type",'
            '"articleType":"research",'
            '"publishedOn":"2026-12-28",'
            '"category":"Engineering"'
            "}]}]"
        )
        nested_html = f"<html><script>self.__next_f.push([1,{json.dumps(nested_payload)}])</script></html>"
        nested_entries = blog_fetcher.parse_anthropic_engineering_html(nested_html)
        self.assertEqual(len(nested_entries), 1)
        self.assertEqual(nested_entries[0]["url"], "https://www.anthropic.com/research/nested-before-type")
        self.assertEqual(nested_entries[0]["title"], "Nested Object Before Type")

        # 2. Article JSON split mid-string across two self.__next_f.push([1, ...]) chunks
        full_chunk = (
            '1c:[{"_type":"article","title":"Split Across Streaming Chunks",'
            '"slug":{"current":"split-stream-chunk"},"articleType":"research",'
            '"publishedOn":"2026-12-29","category":"Engineering"}]'
        )
        split_at = full_chunk.index("Streaming")
        part1, part2 = full_chunk[:split_at], full_chunk[split_at:]
        split_html = (
            "<html>"
            f"<script>self.__next_f.push([1,{json.dumps(part1)}])</script>"
            f"<script>self.__next_f.push([1,{json.dumps(part2)}])</script>"
            "</html>"
        )
        split_entries = blog_fetcher.parse_anthropic_engineering_html(split_html)
        self.assertEqual(len(split_entries), 1)
        self.assertEqual(split_entries[0]["url"], "https://www.anthropic.com/research/split-stream-chunk")
        self.assertEqual(split_entries[0]["title"], "Split Across Streaming Chunks")

    def test_fetch_blog_feed_redacts_secrets_in_html_fallback_warning(self) -> None:
        import contextlib
        import io
        from builder_brief import blog_fetcher

        secret_tok = "sk-" + "secret1234567890abcdef"
        rss_xml = (
            '<?xml version="1.0"?><rss version="2.0"><channel><title>Eng</title>'
            "<item><title>Post</title><link>https://example.com/p1</link>"
            "<pubDate>Tue, 29 Dec 2026 10:00:00 GMT</pubDate><description>Body text</description></item>"
            "</channel></rss>"
        )
        blog = {
            "id": "",
            "name": "SecretTest",
            "category": "lab",
            "html_index_url": f"https://example.com/eng?token={secret_tok}",
            "feed_url": "https://mirror.example.com/feed.xml",
        }
        buf = io.StringIO()
        with patch("builder_brief.blog_fetcher._fetch_public_document", side_effect=RuntimeError("boom")), patch(
            "builder_brief.blog_fetcher._fetch_public_xml", return_value=(rss_xml, blog["feed_url"])
        ), contextlib.redirect_stderr(buf):
            _meta, entries = blog_fetcher.fetch_blog_feed(blog)
        self.assertEqual(len(entries), 1)
        self.assertNotIn(secret_tok, buf.getvalue())

    def test_enrich_blog_posts_timeout_fallback_preserves_fetched_html_and_empty_reason(self) -> None:
        from builder_brief import blog_fetcher

        post_url = "https://example.com/deep-systems"
        post = {
            "blog_id": "simons",
            "title": "Deep Systems",
            "url": post_url,
            "rss_text": "Short RSS teaser only.",
            "content": "Short RSS teaser only.",
        }
        prev_full = ("Full cached engineering analysis of memory allocators. " * 60).strip()
        self.assertGreater(len(prev_full), 2000)
        prev_map = {
            post_url: {
                "url": post_url,
                "content": prev_full,
                "fetched_html": True,
                "excerpt_only": False,
            }
        }
        with patch("builder_brief.blog_fetcher.parallel_map", return_value=[None]):
            enriched = blog_fetcher.enrich_blog_posts([post], max_chars=2000, prev_items_by_url=prev_map)

        self.assertEqual(len(enriched), 1)
        self.assertEqual(len(enriched[0]["content"]), 2000)
        self.assertTrue(enriched[0]["fetched_html"])
        self.assertFalse(enriched[0]["excerpt_only"])
        self.assertEqual(enriched[0]["excerpt_reason"], "")


if __name__ == "__main__":
    unittest.main()
