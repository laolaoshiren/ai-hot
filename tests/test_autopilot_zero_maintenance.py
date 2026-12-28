import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from scripts import (
    agent_discover,
    ai_enhance,
    daily_spotlight,
    enrich_hot_data,
    generate_rising,
    news_rss,
    openrouter_providers,
    quality_gate,
    trending_scorer,
)

ROOT = Path(__file__).resolve().parents[1]


class ZeroMaintenanceBackendTests(unittest.TestCase):
    def test_news_rss_word_boundary_rejects_air_and_accepts_real_ai(self):
        mit_conf = {"name": "MIT Tech Review", "ai_only": False}
        self.assertFalse(
            news_rss.is_ai_related(
                "This invisible light could make indoor air safer",
                "Flu viruses travel in tiny airborne respiratory particles.",
                mit_conf,
            )
        )
        self.assertFalse(
            news_rss.is_ai_related(
                "Tiny trackers are unlocking the lives of insects",
                "Daily migration patterns across central Florida explained.",
                mit_conf,
            )
        )
        self.assertTrue(
            news_rss.is_ai_related(
                "OpenAI launches new reasoning model for coding agents",
                "Benchmarks show major gains on software engineering tasks.",
                mit_conf,
            )
        )
        self.assertTrue(
            news_rss.is_ai_related(
                "突发！谷歌给Gemini数学能力上锁，碰这三条红线直接拒答",
                "DeepMind 发布密码学防护新策略。",
                {"name": "量子位", "ai_only": True},
            )
        )

    def test_openrouter_providers_filters_variants_aliases_and_preserves_affiliates(self):
        models = [
            {"id": "~openai/gpt-latest", "name": "OpenAI GPT Latest", "created": 999},
            {"id": "~z-ai/glm-latest", "name": "GLM Latest", "created": 999},
            {"id": "openai/gpt-6.3-astra", "name": "OpenAI: GPT-6.3 Astra", "created": 500},
            {"id": "openai/gpt-6.3-astra:batch", "name": "OpenAI: GPT-6.3 Astra (batch)", "created": 600},
            {"id": "openai/gpt-6.3-astra:tee", "name": "OpenAI: GPT-6.3 Astra (TEE)", "created": 700},
            {"id": "meta/muse-glimmer-1.5", "name": "Meta: Muse Glimmer 1.5", "created": 800},
            {"id": "x-ai/grok-4.7", "name": "SpaceXSI: Grok 4.7", "created": 400},
        ]
        inferred = openrouter_providers.infer_provider_candidates(models)
        self.assertFalse(any(p["id"].startswith("~") for p in inferred))

        cleaned = openrouter_providers.filter_clean_models(
            [m for m in models if m["id"].startswith("openai/")]
        )
        self.assertEqual([m["id"] for m in cleaned], ["openai/gpt-6.3-astra"])
        self.assertEqual(openrouter_providers.clean_model_name("SpaceXSI: Grok 4.7"), "Grok 4.7")
        self.assertIn("meta", openrouter_providers.PROVIDER_PREFIX_MAP["meta"])
        self.assertIn("meta-llama", openrouter_providers.PROVIDER_PREFIX_MAP["meta"])
        self.assertIn("zenmux", openrouter_providers.PLATFORM_IDS)

        providers_data = json.loads((ROOT / "data" / "providers.json").read_text(encoding="utf-8"))
        by_id = {p["id"]: p for p in providers_data}
        for pid, expected_url in openrouter_providers.PROTECTED_AFFILIATE_URLS.items():
            self.assertIn(pid, by_id)
            self.assertEqual(by_id[pid]["url"], expected_url)

    def test_trending_scorer_has_no_hardcoded_breaking_keywords_and_scores_zh_and_en(self):
        src = (ROOT / "scripts" / "trending_scorer.py").read_text(encoding="utf-8")
        self.assertNotIn("BREAKING_MODEL_KEYWORDS", src)
        self.assertNotIn("gpt-5.5", src)
        self.assertNotIn("deepseek v4", src.lower())

        now = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
        news_items = [
            {
                "id": "zh1",
                "title": "量子位：全新开源多模态推理模型正式发布",
                "source": "量子位",
                "lang": "zh",
                "published": "2026-12-29T08:00:00",
                "summary": "国产新锐模型正式开源权重，支持百万上下文与多模态任务，在多项基准测试中刷新纪录。",
            },
            {
                "id": "en1",
                "title": "DeepMind introduces safeguards",
                "title_zh": "DeepMind 发布 Gemini 密码学安全防护措施",
                "source": "DeepMind Blog",
                "lang": "en",
                "published": "2026-12-28T20:00:00",
                "ai_summary": "谷歌 DeepMind 宣布为旗舰模型加入专用密码学安全护栏，防止模型被滥用于攻防漏洞利用。",
            },
        ]
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td)
            (data_dir / "news.json").write_text(json.dumps(news_items, ensure_ascii=False), encoding="utf-8")
            with patch.object(trending_scorer, "DATA_DIR", str(data_dir)):
                trending_scorer.compute_trending(now=now)
            hot = json.loads((data_dir / "hot.json").read_text(encoding="utf-8"))

        ids = [x["news_id"] for x in hot["top_20"]]
        self.assertIn("zh1", ids)
        self.assertIn("en1", ids)

    def test_enrich_hot_data_has_no_legacy_special_rules(self):
        src = (ROOT / "scripts" / "enrich_hot_data.py").read_text(encoding="utf-8")
        self.assertNotIn("special_rules", src)
        self.assertNotIn("d5c19f9f7a21", src)
        self.assertNotIn("john ternus", src)

    def test_score_tools_rewards_flagships_and_penalizes_dead_links(self):
        cursor = {
            "id": "cursor",
            "name": "Cursor",
            "pricing": "免费 + Pro $20/月",
            "free_quota": "免费版可用",
            "tier": 1,
            "featured": True,
            "trending": True,
            "use_cases": "代码补全、重构",
            "pros": ["快"],
            "cons": ["贵"],
            "best_for": ["开发者"],
            "alternatives": ["windsurf"],
        }
        dead = {
            "id": "dead-tool",
            "name": "DeadTool",
            "pricing": "$20/月",
            "free_quota": "无免费额度",
            "link_status": "dead",
        }
        self.assertGreaterEqual(ai_enhance.compute_tool_score(cursor), 80)
        self.assertLess(ai_enhance.compute_tool_score(dead), 40)

    def test_daily_spotlight_filters_dead_links_and_placeholders(self):
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td)
            (data_dir / "tools.json").write_text(json.dumps([
                {"id": "dead", "name": "Dead", "url": "https://dead.example", "description": "死链工具测试描述文字", "featured": True, "link_status": "dead"},
                {"id": "alive", "name": "Cursor", "url": "https://cursor.com", "description": "AI 原生代码编辑器，深受开发者喜爱", "featured": True, "score": 88},
            ], ensure_ascii=False), encoding="utf-8")
            (data_dir / "agents.json").write_text(json.dumps([
                {"id": "low", "name": "LowStar", "url": "https://github.com/a/b", "description": "GitHub 开源 编程 Agent 项目，提供自动化智能体能力", "stars": 10},
                {"id": "top", "name": "OpenClaw", "url": "https://github.com/openclaw/openclaw", "description": "跨平台开源个人 AI 助手智能体框架", "stars": 300000, "trending": True},
            ], ensure_ascii=False), encoding="utf-8")
            (data_dir / "models_curated.json").write_text(json.dumps({
                "items": [
                    {"category": "top", "name": "Claude Opus 5.6", "url": "https://openrouter.ai/anthropic/claude-opus-5.6", "why": "Anthropic 最新旗舰通用大模型"},
                ]
            }, ensure_ascii=False), encoding="utf-8")
            with patch.object(daily_spotlight, "DATA_DIR", str(data_dir)):
                daily_spotlight.select_daily_spotlight(now=datetime(2026, 12, 29, 10, 0, 0, tzinfo=timezone.utc))
            daily = json.loads((data_dir / "daily.json").read_text(encoding="utf-8"))

        all_names = [daily["spotlight"]["name"]] + [x["name"] for x in daily["alternates"]]
        self.assertNotIn("Dead", all_names)
        self.assertNotIn("LowStar", all_names)
        self.assertEqual(len(daily["alternates"]), 2)

    def test_rising_keeps_flash_models_skips_spam_and_yields_five(self):
        projects = [
            {"id": "spam", "name": "bad/free-ai-api", "url": "https://github.com/bad/free-ai-api", "description": "Free AI API key", "stars": 9000, "created_at": "2026-12-20T00:00:00Z"},
            {"id": "good", "name": "org/voice-agent", "display_name": "voice-agent", "url": "https://github.com/org/voice-agent", "description": "Voice screen agent for macOS", "stars": 5000, "created_at": "2026-12-20T00:00:00Z"},
        ]
        agents = [
            {"id": "a1", "name": "OpenClaw", "url": "https://github.com/openclaw/openclaw", "description": "个人 AI 助手框架", "stars": 300000, "trending": True},
        ]
        curated = [
            {"name": "Kimi K3.2 Flash", "url": "https://openrouter.ai/moonshotai/kimi-k3.2-flash", "freshness": "2026-12-25", "provider": "MoonshotAI", "why": "月之暗面最新主力（1M 上下文，API $0.3）"},
            {"name": "DeepSeek V4.1 Flash 1214", "url": "https://openrouter.ai/deepseek/deepseek-v4.1-flash-1214", "freshness": "2026-12-14", "provider": "DeepSeek", "why": "DeepSeek 最新旗舰"},
            {"name": "Qwen4 35B A3B", "url": "https://openrouter.ai/qwen/qwen4-35b-a3b", "freshness": "2026-12-04", "provider": "Qwen", "why": "通义千问开源主力"},
        ]
        tools = [
            {"id": "cursor", "name": "Cursor", "url": "https://cursor.com", "description": "AI 原生编程 IDE", "featured": True, "trending": True, "score": 90},
        ]
        res = generate_rising.build_rising_candidates(
            projects=projects, tools=tools, agents=agents, models=[],
            curated_models=curated, display_limit=5, now_iso="2026-12-29T12:00:00+08:00",
        )
        names = [x["name"] for x in res["items"]]
        self.assertEqual(len(names), 5)
        self.assertNotIn("bad/free-ai-api", names)
        self.assertIn("Kimi K3.2 Flash", names)

    def test_agent_discover_filters_spam_and_normalizes_types(self):
        self.assertTrue(agent_discover.is_spam_repo("user/virtual-card-usdt-browser-agent-applepay-vcc-sandbox"))
        self.assertFalse(agent_discover.is_spam_repo("openclaw/openclaw", "Personal AI assistant"))
        self.assertEqual(agent_discover.normalize_agent_type("多Agent Agent"), "多 Agent")
        self.assertEqual(agent_discover.normalize_agent_type("AI Agent", "ragflow", "rag search"), "通用 Agent")

    def test_quality_gate_has_no_hardcoded_version_traps_and_checks_affiliates(self):
        src = (ROOT / "scripts" / "quality_gate.py").read_text(encoding="utf-8")
        for trap in ("deepseek-v3", "qwen3.5", "qwen3.7", "claude-opus-4", "mimo-32b"):
            self.assertNotIn(trap, src)

        errors = []
        quality_gate.check_providers_integrity(errors, [
            {"id": "xiaomi", "url": "https://platform.xiaomimimo.com?ref=A3JKSD", "latest_models": ["MiMo-V2.6"]},
            {"id": "zenmux", "url": "https://zenmux.ai/invite/16U6FF", "latest_models": ["DeepSeek V4.1"]},
            {"id": "siliconflow", "url": "https://cloud.siliconflow.cn/i/Ngl1oB14", "latest_models": ["Qwen4"]},
            {"id": "volcengine", "url": "https://volcengine.com/L/A3Cm9GB_3J4/", "latest_models": ["Seed 2.1"]},
        ])
        self.assertEqual(errors, [])

        bad_errors = []
        quality_gate.check_providers_integrity(bad_errors, [
            {"id": "~openai", "url": "https://openrouter.ai/~openai", "latest_models": ["GPT (batch)"]},
        ])
        self.assertTrue(any("affiliate" in e for e in bad_errors))
        self.assertTrue(any("alias" in e for e in bad_errors))
        self.assertTrue(any("API variants" in e for e in bad_errors))

    def test_aggregate_wires_generate_llms_txt_gracefully(self):
        src = (ROOT / "scripts" / "aggregate.py").read_text(encoding="utf-8")
        self.assertIn("from generate_llms_txt import generate_llms_txt", src)
        self.assertIn("run_generate_llms_txt", src)


if __name__ == "__main__":
    unittest.main()
