import io
import json
import tempfile
import unittest
import urllib.error
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from scripts import (
    common,
    news_api,
    news_archive,
    news_article_enhance,
    news_content_extract,
    news_rss,
    quality_gate,
    trending_scorer,
)


class CommonTextAndTagTests(unittest.TestCase):
    def test_placeholder_and_boilerplate_cleaning(self):
        for raw in ("点击查看原文>", "点击查看原文", "阅读全文", "Read more", "  "):
            self.assertTrue(common.is_placeholder_summary(raw), raw)
            self.assertEqual(common.clean_summary_text(raw), "")

        ifanr = "我们让 Opus 5.6 拍了一条视频，效果惊人。#欢迎关注爱范儿官方微信公众号：爱范儿（微信号：ifanr）获取更多资讯"
        cleaned = common.clean_summary_text(ifanr)
        self.assertNotIn("#欢迎关注", cleaned)
        self.assertIn("我们让 Opus 5.6 拍了一条视频", cleaned)

    def test_fix_ai_translation_terms_brand_and_source_aware_fixes(self):
        text = (
            "克劳德与《Claude Code》在双子座、格罗克、米斯特拉尔对比评测中领先，"
            "人择发布的新版人工智能编程 Agent 在 SWE 替补 上解决了模糊的提示问题，"
            "并帮助您的 AI 代理 降低推理成本。"
        )
        fixed = common.fix_ai_translation_terms(text)
        self.assertIn("Claude", fixed)
        self.assertNotIn("克劳德", fixed)
        self.assertNotIn("《Claude", fixed)
        self.assertIn("Gemini", fixed)
        self.assertIn("Grok", fixed)
        self.assertIn("Mistral", fixed)
        self.assertIn("Anthropic", fixed)
        self.assertIn("AI 编程助手", fixed)
        self.assertIn("SWE-bench", fixed)
        self.assertIn("模糊的提示词", fixed)
        self.assertNotIn("模糊的提示词词", fixed)
        self.assertIn("你的 AI Agent", fixed)
        self.assertNotIn("您的", fixed)

        # Source-aware Anthropic & Token & Drafter fixes
        anth = common.fix_ai_translation_terms(
            "人类工程师与人性员工表示，人类试图通过绘图器减少代币消耗。",
            source_en="Anthropic engineers use a fast drafter model to cut token usage.",
        )
        self.assertIn("Anthropic 工程师", anth)
        self.assertIn("Anthropic 员工", anth)
        self.assertIn("Anthropic 试图", anth)
        self.assertIn("草稿模型（Drafter）", anth)
        self.assertIn("Token", anth)
        self.assertNotIn("代币", anth)

        # Without anthropic/token context, normal '人类工程师' and crypto '代币' remain intact
        non_anth = common.fix_ai_translation_terms(
            "人类工程师正在审计加密货币代币合约。",
            source_en="Human engineers audit crypto blockchain token contract.",
        )
        self.assertIn("人类工程师", non_anth)
        self.assertIn("代币", non_anth)

    def test_truncate_sentence_zh_avoids_mid_word_and_dangling_marks(self):
        s1 = "新的 Senior SWE-bench 基准测试为 18 个领先模型提供了简要说明。研究人员对比了多个旗舰编程模型在真实代码仓库中的表现。"
        out1 = common.truncate_sentence_zh(s1, limit=50)
        self.assertEqual(out1, "新的 Senior SWE-bench 基准测试为 18 个领先模型提供了简要说明。")
        self.assertLessEqual(len(out1), 50)

        s2 = "基准报告展示了《Claude Fabricator》在复杂仓库重构任务中的最新评测结果与成本对比"
        out2 = common.truncate_sentence_zh(s2, limit=18)
        self.assertNotIn("Fab…", out2)
        self.assertNotIn("《Claude…", out2)
        self.assertLessEqual(len(out2), 18)

    def test_classify_news_tags_covers_all_seven_tags_deterministically(self):
        cases = [
            ({"title": "Anthropic launches Claude Opus 5.6 reasoning model", "source": "Anthropic News"}, "大模型发布"),
            ({"title": "Qwen open-weights checkpoint released on Hugging Face with LoRA fine-tuning", "source": "HuggingFace Blog"}, "开源权重"),
            ({"title": "GitHub Copilot and Cursor benchmarked on SWE-bench coding tasks", "source": "GitHub Blog AI"}, "AI编程"),
            ({"title": "Building multi-agent workflows with Model Context Protocol (MCP)", "source": "AWS ML Blog"}, "Agent与MCP"),
            ({"title": "Seedance & Kling text-to-video multimodal diffusion upgrade", "source": "量子位"}, "多模态生图视频"),
            ({"title": "NVIDIA Blackwell GPU cluster TensorRT FP4 inference throughput", "source": "NVIDIA Developer Blog"}, "算力与芯片"),
            ({"title": "DeepMind cryptographic safeguards and enterprise AI safety governance", "source": "DeepMind Blog"}, "行业与安全"),
        ]
        for item, expected_tag in cases:
            tags = common.classify_news_tags(item, max_tags=2)
            self.assertGreaterEqual(len(tags), 1)
            self.assertLessEqual(len(tags), 2)
            for tag in tags:
                self.assertIn(tag, common.TOPIC_TAGS)
            self.assertIn(expected_tag, tags, f"{item['title']} -> {tags}")

    def test_canonicalize_url_and_title_jaccard(self):
        u1 = common.canonicalize_url("https://www.Example.com/post/ai-launch/?utm_source=rss&ref=hn")
        u2 = common.canonicalize_url("http://example.com/post/ai-launch")
        self.assertEqual(u1, u2)

        sim = common.title_jaccard(
            "OpenAI 发布全新推理大模型 GPT Next",
            "OpenAI 正式发布全新推理大模型 GPT Next 评测",
        )
        self.assertGreaterEqual(sim, 0.50)


class FeedRosterFilterAndArchiveTests(unittest.TestCase):
    def test_rss_source_roster_drops_noisy_and_includes_vetted_tier1_sources(self):
        by_name = {s["name"]: s for s in news_rss.RSS_SOURCES}
        for dropped in ("少数派", "Ars Technica AI", "Hacker News", "Hacker News AI", "V2EX", "Lobsters AI"):
            self.assertNotIn(dropped, by_name)

        self.assertEqual(by_name["NVIDIA Blog"]["url"], "https://blogs.nvidia.com/blog/category/generative-ai/feed/")
        self.assertEqual(by_name["VentureBeat AI"]["url"], "https://venturebeat.com/feed/")
        self.assertEqual(by_name["MIT Tech Review"]["url"], "https://www.technologyreview.com/topic/artificial-intelligence/feed")
        self.assertEqual(by_name["Simon Willison"]["url"], "https://simonwillison.net/atom/entries/")

        for added in (
            "Anthropic News",
            "NVIDIA Developer Blog",
            "PyTorch Blog",
            "Cloudflare AI Blog",
            "Meta Engineering ML",
            "MarkTechPost",
            "GitHub Blog AI",
            "AWS ML Blog",
        ):
            self.assertIn(added, by_name)
        self.assertTrue(by_name["雷锋网"].get("skip_extract"))
        self.assertTrue(by_name["开源中国"].get("skip_extract"))

    def test_strict_signal_filter_blocks_ads_drama_and_offtopic(self):
        zh_conf = {"name": "量子位", "ai_only": True}
        en_conf = {"name": "TechCrunch AI", "ai_only": True}
        blocked_cases = [
            ("[XLLM 福利] 新人免费领 ￥6，国模自部署无限制无道德无审查模型!", "中转站福利", zh_conf),
            ("具身智能SUV AIVA ME7开启预订，续航 800 公里", "新车开启预订", {"name": "InfoQ AI", "ai_only": False}),
            ("2027节点增长大会成功举办，共探 AI 增长", "大会成功举办", zh_conf),
            ("刚刚，AI解决马桶水溅屁股难题", "趣味研究", zh_conf),
            ("为什么世界如此担心中国对稀土的控制？", "稀土供应链分析", {"name": "MIT Tech Review", "ai_only": True}),
            ("Astrology vs dating apps in India powered by AI", "astrology apps", en_conf),
            ("Family files lawsuit over chatbot suicide case", "lawsuit filed", en_conf),
            ("Quoting Boris Cherny", "Short quote", {"name": "Simon Willison", "ai_only": False}),
            ("Tell HN: Why I stopped using AI", "HN discussion", {"name": "Hacker News", "ai_only": False}),
        ]
        for title, summary, conf in blocked_cases:
            self.assertFalse(news_rss.is_ai_related(title, summary, conf), f"Should block: {title}")

        self.assertTrue(
            news_rss.is_ai_related(
                "蚂蚁百灵模型适配推理引擎，模型路由吞吐翻倍",
                "基准测试显示 Gemma 与 Nemotron 推理效率提升。",
                {"name": "InfoQ AI", "ai_only": False},
            )
        )

    def test_rss_fulltext_capture_and_zh_auto_summary(self):
        long_html = (
            "<p>作者 | AI编辑部</p>"
            "<p>腾讯云正式发布企业级大模型推理引擎新版本，针对多卡集群吞吐与延迟进行了深度优化，支持最新开源权重与混合专家模型架构。</p>"
            "<p>" + ("详细架构评测显示单卡吞吐提升超过三倍，适用于高并发生产环境。" * 12) + "</p>"
            "<p>#欢迎关注爱范儿官方微信公众号：爱范儿（微信号：ifanr）</p>"
        )
        entry = {
            "content": [{"value": long_html}],
            "summary": "点击查看原文>",
        }
        full_text = news_rss.extract_rss_full_text(entry)
        self.assertGreaterEqual(len(full_text), 400)
        self.assertNotIn("#欢迎关注", full_text)
        self.assertNotIn("点击查看原文>", full_text)

        ai_sum = news_rss.derive_zh_ai_summary("点击查看原文>", full_text, "腾讯云发布推理引擎")
        self.assertTrue(ai_sum)
        self.assertNotIn("点击查看原文>", ai_sum)
        self.assertNotIn("作者 |", ai_sum)
        self.assertIn("腾讯云正式发布企业级大模型推理引擎新版本", ai_sum)
        self.assertLessEqual(len(ai_sum), 140)

    def test_stage1_dedupe_prefers_higher_priority_and_longer_body(self):
        items = [
            {
                "id": "low-prio",
                "title": "Google releases Gemini Titanium for science research",
                "url": "https://blog.example.com/gemini-titanium?utm_source=x",
                "source": "The Verge AI",
                "priority": 2,
                "published": "2026-12-28T10:00:00",
                "content_text": "short",
            },
            {
                "id": "high-prio",
                "title": "Google releases Gemini Titanium for science",
                "url": "https://deepmind.google/blog/gemini-titanium/",
                "source": "DeepMind Blog",
                "priority": 1,
                "published": "2026-12-28T09:00:00",
                "content_text": "long official body " * 50,
            },
        ]
        kept, dropped = news_rss.dedupe_news_items(items)
        self.assertEqual(dropped, 1)
        self.assertEqual([x["id"] for x in kept], ["high-prio"])

    def test_purging_retired_noisy_sources_archives_before_removing(self):
        existing = [
            {
                "id": "v2ex-123",
                "title": "V2EX AI 讨论帖",
                "source": "V2EX",
                "lang": "zh",
                "published": "2026-12-27T08:00:00",
                "url": "https://www.v2ex.com/t/123",
            },
            {
                "id": "hn-456",
                "title": "Show HN: AI tool",
                "title_zh": "Show HN：AI 工具",
                "source": "Hacker News AI",
                "lang": "en",
                "published": "2026-12-27T09:00:00",
                "url": "https://news.ycombinator.com/item?id=456",
            },
            {
                "id": "keep-1",
                "title": "Anthropic 发布新推理模型",
                "title_zh": "Anthropic 发布新推理模型",
                "source": "量子位",
                "lang": "zh",
                "published": "2026-12-28T08:00:00",
                "summary": "Anthropic 发布全新推理模型并开放 API。",
                "url": "https://www.qbitai.com/2026/12/keep-1",
            },
        ]
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td)
            archive_dir = data_dir / "news_archive"
            (data_dir / "news.json").write_text(json.dumps(existing, ensure_ascii=False), encoding="utf-8")

            with mock.patch.object(news_api, "DATA_DIR", str(data_dir)), mock.patch.object(
                news_api, "collect_hf_daily_papers", return_value=[]
            ):
                news_api.collect_api_news()

            remaining = json.loads((data_dir / "news.json").read_text(encoding="utf-8"))
            self.assertEqual([x["id"] for x in remaining], ["keep-1"])
            archived = news_archive.load_archive_items(archive_dir=archive_dir)
            archived_ids = {x["id"] for x in archived}
            self.assertIn("v2ex-123", archived_ids)
            self.assertIn("hn-456", archived_ids)

    def test_hf_daily_papers_sorts_by_upvotes_filters_and_tags(self):
        fake_papers = [
            {
                "title": f"Paper {i}",
                "summary": f"Abstract about reasoning LLM benchmark number {i}.",
                "publishedAt": "2026-12-28T00:00:00Z",
                "paper": {"id": f"2612.{10000 + i}", "upvotes": 10 + i * 5},
            }
            for i in range(12)
        ]
        with mock.patch.object(news_api, "_fetch_hf_papers_json", return_value=fake_papers):
            picked = news_api.collect_hf_daily_papers()

        self.assertEqual(len(picked), 8)
        self.assertTrue(all(p["points"] >= 15 for p in picked))
        self.assertEqual(picked[0]["points"], 65)
        self.assertEqual(picked[0]["tags"], ["大模型发布", "开源权重"])
        self.assertEqual(picked[0]["priority"], 1)


class PriorityExtractEnhanceAndScoringTests(unittest.TestCase):
    def test_extract_prioritizes_tier1_and_skips_waf_spa_domains(self):
        items = [
            {
                "id": "oschina-1",
                "source": "开源中国",
                "url": "https://www.oschina.net/news/999",
                "priority": 2,
                "published": "2026-12-29T10:00:00",
            },
            {
                "id": "leiphone-1",
                "source": "雷锋网",
                "url": "https://www.leiphone.com/category/ai/999.html",
                "priority": 1,
                "published": "2026-12-29T09:00:00",
            },
            {
                "id": "tier2-newer",
                "source": "MIT Tech Review",
                "url": "https://www.technologyreview.com/2026/12/29/a",
                "priority": 2,
                "published": "2026-12-29T08:00:00",
            },
            {
                "id": "openai-older",
                "source": "OpenAI News",
                "url": "https://openai.com/index/new-model/",
                "priority": 1,
                "published": "2026-12-25T08:00:00",
            },
        ]
        extracted_urls = []

        def fake_extract(url, session=None):
            extracted_urls.append(url)
            return {"content_text": "Official AI article content " * 30, "content_source": "trafilatura", "content_chars": 840}

        with tempfile.TemporaryDirectory() as td:
            news_path = Path(td) / "news.json"
            news_path.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
            with mock.patch.object(news_content_extract, "NEWS_PATH", news_path), mock.patch.object(
                news_content_extract, "extract_article", side_effect=fake_extract
            ):
                news_content_extract.extract_news_content(limit=1)
            updated = json.loads(news_path.read_text(encoding="utf-8"))

        self.assertEqual(extracted_urls, ["https://openai.com/index/new-model/"])
        self.assertGreater(updated[3].get("content_chars", 0), 400)
        self.assertNotIn("content_text", updated[0])
        self.assertNotIn("content_text", updated[1])

    def test_enhance_combines_title_summary_call_and_assigns_tags_and_repairs_infoq(self):
        items = [
            {
                "id": "infoq-1",
                "lang": "zh",
                "source": "InfoQ AI",
                "priority": 1,
                "title": "InfoQ：开源大模型推理引擎全面升级",
                "summary": "点击查看原文>",
                "ai_summary": "点击查看原文>",
                "content_text": "编辑｜技术部\n最新开源推理引擎针对多卡集群进行了内核级重构，支持主流开放权重模型与 FP8 量化加速，吞吐量提升 2.4 倍。",
                "published": "2026-12-28T10:00:00",
            },
            {
                "id": "tier2-en",
                "lang": "en",
                "source": "MIT Tech Review",
                "priority": 2,
                "title": "Tier 2 article about AI policy",
                "summary": "A policy summary for testing priority order.",
                "published": "2026-12-29T10:00:00",
            },
            {
                "id": "tier1-en",
                "lang": "en",
                "source": "Anthropic News",
                "priority": 1,
                "title": "Anthropic engineers launch Claude Code MCP update",
                "summary": "Anthropic engineers explain how token caching improves coding agents.",
                "published": "2026-12-26T10:00:00",
            },
        ]

        calls = []

        def fake_translate(text):
            calls.append(text)
            return "人类工程师发布克劳德代码 MCP 更新\n\n人类工程师介绍代币缓存如何提升人工智能编程 Agent 效率。"

        with tempfile.TemporaryDirectory() as td:
            news_path = Path(td) / "news.json"
            news_path.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
            with mock.patch.object(news_article_enhance, "NEWS_PATH", news_path), mock.patch.object(
                news_article_enhance, "translate", side_effect=fake_translate
            ):
                news_article_enhance.enhance_news(limit=1)
            updated = json.loads(news_path.read_text(encoding="utf-8"))

        # InfoQ placeholder repaired from body
        self.assertNotIn("点击查看原文", updated[0].get("ai_summary", ""))
        self.assertIn("最新开源推理引擎", updated[0]["ai_summary"])
        # Priority 1 translated before Priority 2, in ONE combined call
        self.assertEqual(len(calls), 1)
        self.assertIn("\n\n", calls[0])
        self.assertIn("Anthropic 工程师", updated[2]["title_zh"])
        self.assertIn("Claude Code", updated[2]["title_zh"])
        self.assertIn("Token", updated[2]["ai_summary"])
        self.assertIn("AI 编程助手", updated[2]["ai_summary"])
        # Every item gets deterministic tags from the 7 tags
        for item in updated:
            self.assertTrue(item.get("tags"))
            self.assertTrue(all(t in common.TOPIC_TAGS for t in item["tags"]))

    def test_translate_retries_on_http_429_with_exponential_backoff(self):
        class _FakeResp:
            def read(self):
                return json.dumps([[["测试成功", "test ok", None, None, 1]]]).encode("utf-8")

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        err429 = urllib.error.HTTPError("https://translate.googleapis.com", 429, "Too Many Requests", {}, io.BytesIO(b""))
        sleep_calls = []
        with mock.patch.object(news_article_enhance, "_LAST_TRANSLATE_TS", 0.0), mock.patch.object(
            news_article_enhance, "_GOOGLE_RATE_LIMITED_UNTIL", 0.0
        ), mock.patch.object(
            urllib.request, "urlopen", side_effect=[err429, err429, _FakeResp()]
        ), mock.patch.object(news_article_enhance.time, "sleep", side_effect=lambda s: sleep_calls.append(s)):
            result = news_article_enhance.translate("test ok")

        self.assertEqual(result, "测试成功")
        self.assertIn(1.5, sleep_calls)
        self.assertIn(3.0, sleep_calls)

    def test_trending_scorer_stage2_jaccard_dedupes_same_story_and_quality_gate_checks_junk(self):
        now = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
        news_items = [
            {
                "id": "dup-1",
                "title": "DeepMind introduces Gemini Titanium safeguards",
                "title_zh": "DeepMind 正式发布 Gemini 新一代安全护栏技术方案",
                "source": "DeepMind Blog",
                "lang": "en",
                "published": "2026-12-29T09:00:00",
                "ai_summary": "谷歌 DeepMind 发布全新安全护栏机制，显著强化前沿模型的密码学与安全防线。",
                "url": "https://deepmind.google/blog/gemini-titanium",
            },
            {
                "id": "dup-2",
                "title": "Google AI explains Gemini Titanium safeguards",
                "title_zh": "谷歌正式解读 Gemini 新一代安全护栏技术方案详解",
                "source": "Google AI Blog",
                "lang": "en",
                "published": "2026-12-29T08:00:00",
                "ai_summary": "谷歌正式解读 Gemini 新一代安全护栏机制，强化前沿模型安全防线。",
                "url": "https://blog.google/technology/ai/gemini-titanium",
            },
            {
                "id": "junk-infoq",
                "title": "某文章",
                "title_zh": "某文章标题很长测试",
                "source": "InfoQ AI",
                "lang": "zh",
                "published": "2026-12-29T10:00:00",
                "summary": "点击查看原文>",
                "ai_summary": "点击查看原文>",
                "url": "https://www.infoq.cn/article/junk",
            },
        ]
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td)
            (data_dir / "news.json").write_text(json.dumps(news_items, ensure_ascii=False), encoding="utf-8")
            with mock.patch.object(trending_scorer, "DATA_DIR", str(data_dir)):
                trending_scorer.compute_trending(now=now)
            hot = json.loads((data_dir / "hot.json").read_text(encoding="utf-8"))

        ids = [x["news_id"] for x in hot["top_20"]]
        self.assertEqual(ids, ["dup-1"])

        # Quality gate catches junk markers, low source count, and MT leaks
        errors: list[str] = []
        quality_gate.check_news_and_hot_quality(
            errors,
            [{"id": "a", "source": "量子位", "summary": "点击查看原文>"}],
            [{"title_zh": "克劳德新发布", "ai_summary": "内容 #欢迎关注"}],
        )
        joined = " ".join(errors)
        self.assertIn("active Tier-1/2 news sources too few", joined)
        self.assertIn("forbidden placeholder/boilerplate", joined)
        self.assertIn("mistranslated AI terms", joined)


if __name__ == "__main__":
    unittest.main()
