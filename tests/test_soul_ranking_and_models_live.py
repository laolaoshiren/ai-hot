import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from scripts import (
    agent_discover,
    ai_enhance,
    check_page_weight,
    daily_spotlight,
    generate_curated_models,
    generate_rising,
    keyword_collector,
    openrouter_providers,
)
from scripts.common import SH_TZ

ROOT = Path(__file__).resolve().parents[1]


class ModelsLiveAndCuratedTests(unittest.TestCase):
    def test_models_live_json_schema_and_size(self):
        live_path = ROOT / "site" / "static" / "models-live.json"
        self.assertTrue(live_path.exists(), "site/static/models-live.json missing")
        size_kb = live_path.stat().st_size / 1024
        self.assertLessEqual(size_kb, check_page_weight.ASSET_LIMITS_KB["models-live.json"])
        self.assertGreater(size_kb, 10.0)

        payload = json.loads(live_path.read_text(encoding="utf-8"))
        for key in ("updated_at", "usd_cny", "total_clean", "new_30d_count", "models"):
            self.assertIn(key, payload)
        self.assertEqual(payload["usd_cny"], 7.25)
        self.assertGreaterEqual(payload["total_clean"], 200)
        self.assertGreaterEqual(payload["new_30d_count"], 1)
        models = payload["models"]
        self.assertGreaterEqual(len(models), 150)

        required_keys = {"id", "n", "p", "pl", "d", "ctx", "in", "out", "im", "om", "caps"}
        forbidden_tokens = (":batch", ":tee", ":nitro", ":floor", ":exacto", ":extended")
        has_iq = False
        has_ca = False
        has_fr = False
        has_cn = False
        has_ow = False
        for m in models:
            self.assertTrue(required_keys.issubset(m.keys()), f"missing keys in {m}")
            self.assertFalse(m["id"].startswith("~"))
            self.assertFalse(any(tok in m["id"].lower() for tok in forbidden_tokens))
            self.assertGreaterEqual(m["in"], 0)
            self.assertGreaterEqual(m["out"], 0)
            for opt_bool in ("ow", "cn", "fr"):
                if opt_bool in m:
                    self.assertIs(m[opt_bool], True)
            for opt_null in ("mo", "cr", "iq", "ca", "hf"):
                if opt_null in m:
                    self.assertIsNotNone(m[opt_null])
            if "iq" in m:
                has_iq = True
            if "ca" in m:
                has_ca = True
            if m.get("fr"):
                has_fr = True
            if m.get("cn"):
                has_cn = True
            if m.get("ow"):
                has_ow = True

        self.assertTrue(has_iq and has_ca and has_fr and has_cn and has_ow)

    def test_models_curated_enriched_fields_and_upgraded_slots(self):
        curated = json.loads((ROOT / "data" / "models_curated.json").read_text(encoding="utf-8"))
        self.assertEqual(curated.get("usd_cny"), 7.25)
        cat_ids = [c["id"] for c in curated["categories"]]
        self.assertEqual(cat_ids, ["top", "coding", "multimodal", "image", "video", "open", "watch"])

        enriched_keys = (
            "model_id", "in_usd", "out_usd", "cache_read_usd", "max_output",
            "iq", "ca", "is_open_weight", "is_cn", "has_free", "caps",
        )
        for item in curated["items"]:
            for key in enriched_keys:
                self.assertIn(key, item, f"curated item {item.get('name')} missing {key}")
            self.assertIsInstance(item["is_open_weight"], bool)
            self.assertIsInstance(item["is_cn"], bool)
            self.assertIsInstance(item["has_free"], bool)
            self.assertIsInstance(item["caps"], list)

        names = {item["name"] for item in curated["items"]}
        for retired in ("GLM 5V Turbo", "sam3", "gpt-oss-120b", "Qwen3-Coder-Next", "Kimi K2.7 Code"):
            self.assertNotIn(retired, names, f"weak/aging model still in curated: {retired}")

        coding_providers = {item["provider"] for item in curated["items"] if item["category"] == "coding"}
        self.assertIn("Anthropic", coding_providers)
        self.assertIn("Google", coding_providers)
        self.assertIn("MoonshotAI", coding_providers)

    def test_build_models_live_payload_skips_negative_routers_and_marks_free_variants(self):
        or_map = {
            "openrouter/auto": {
                "id": "openrouter/auto", "name": "OpenRouter: Auto", "created": 1790000000,
                "context_length": 128000, "pricing": {"prompt": "-1", "completion": "-1"},
            },
            "z-ai/glm-5.3": {
                "id": "z-ai/glm-5.3", "name": "Z.ai: GLM 5.3", "created": 1790000000,
                "context_length": 1048576, "pricing": {"prompt": "0.000001", "completion": "0.000004"},
                "is_open_weight": True, "supported_parameters": ["tools", "reasoning"],
                "benchmarks": {"artificial_analysis": {"intelligence_index": 37, "coding_agent_index": 40}},
            },
            "z-ai/glm-5.3:free": {
                "id": "z-ai/glm-5.3:free", "name": "Z.ai: GLM 5.3 (free)", "created": 1790000000,
                "context_length": 1048576, "pricing": {"prompt": "0", "completion": "0"},
            },
            "z-ai/glm-5.3:batch": {
                "id": "z-ai/glm-5.3:batch", "name": "Z.ai: GLM 5.3 (batch)", "created": 1790000000,
                "context_length": 1048576, "pricing": {"prompt": "0.0000005", "completion": "0.000002"},
            },
        }
        res = generate_curated_models.build_models_live_payload(or_map)
        ids = [m["id"] for m in res["models"]]
        self.assertEqual(ids, ["z-ai/glm-5.3"])
        row = res["models"][0]
        self.assertTrue(row["fr"])
        self.assertTrue(row["cn"])
        self.assertTrue(row["ow"])
        self.assertEqual(row["iq"], 37)
        self.assertEqual(row["ca"], 40)
        self.assertEqual(row["in"], 1)
        self.assertEqual(row["out"], 4)


class ToolsHeatRankingAndRedirectsTests(unittest.TestCase):
    def test_tools_cleaned_ranked_and_sentieo_redirected(self):
        tools = json.loads((ROOT / "data" / "tools.json").read_text(encoding="utf-8"))
        redirects = json.loads((ROOT / "data" / "tools_redirects.json").read_text(encoding="utf-8"))
        by_id = {t["id"]: t for t in tools}

        # Structural fixes
        self.assertNotIn("sentieo", by_id)
        self.assertIn("sentieo", redirects)
        self.assertEqual(redirects["sentieo"]["action"], "alias")
        self.assertEqual(redirects["sentieo"]["target_tool_id"], "alphasense")
        self.assertIn("alphasense", by_id)

        self.assertNotIn("free_qty", by_id["datarobot"])
        self.assertEqual(by_id["datarobot"]["free_quota"], "企业试用")
        self.assertIn("智谱清言", by_id["glm-4"]["description"])
        self.assertNotIn("GLM-4大模型", by_id["glm-4"]["description"])
        self.assertEqual(by_id["you-com"]["category"], "搜索")
        self.assertEqual(by_id["phind"]["category"], "搜索")

        for tid in ("midjourney", "stable-diffusion", "ollama"):
            alts = by_id[tid].get("alternatives") or []
            self.assertNotIn("dalle3", alts)
            self.assertNotIn("gpt4all", alts)

        for legacy_id in ("dalle3", "gpt4all", "codestral", "coqui-ai", "supermaven", "casetext", "donotpay", "drift", "babyagi", "autogpt", "pi-ai", "tgi"):
            self.assertTrue(by_id[legacy_id].get("legacy"), f"{legacy_id} should be tagged legacy")
        for dir_id in ("respawnstack", "falcoscan", "lynxflow"):
            self.assertTrue(by_id[dir_id].get("is_directory"), f"{dir_id} should be tagged is_directory")

        tier1_count = sum(1 for t in tools if t.get("tier") == 1)
        self.assertGreaterEqual(tier1_count, 34)

        for t in tools:
            self.assertIn("heat_score", t)
            self.assertEqual(t["heat_score"], t["score"])

        # Flagships outrank legacy / low-signal tools in key categories
        self.assertGreater(by_id["comfyui"]["heat_score"], by_id["dalle3"]["heat_score"])
        self.assertGreater(by_id["midjourney"]["heat_score"], by_id["dalle3"]["heat_score"])
        self.assertGreater(by_id["vllm"]["heat_score"], by_id["tgi"]["heat_score"])
        self.assertGreater(by_id["sglang"]["heat_score"], by_id["tgi"]["heat_score"])
        self.assertGreater(by_id["cursor"]["heat_score"], by_id["pi-n"]["heat_score"])
        self.assertGreater(by_id["dify"]["heat_score"], by_id["babyagi"]["heat_score"])
        self.assertGreater(by_id["可灵"]["heat_score"], by_id["pika"]["heat_score"])

    def test_daily_spotlight_excludes_legacy_and_directory_tools(self):
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td)
            (data_dir / "tools.json").write_text(json.dumps([
                {"id": "tgi", "name": "TGI", "url": "https://github.com/hf/tgi", "description": "HuggingFace 旧版推理服务", "heat_score": 88, "score": 88, "legacy": True},
                {"id": "lynxflow", "name": "LynxFlow", "url": "https://lynxflow.example", "description": "竞品 AI 工具导航站", "heat_score": 85, "score": 85, "is_directory": True},
                {"id": "low", "name": "LowTool", "url": "https://low.example", "description": "普通小众工具测试描述", "heat_score": 65, "score": 65},
                {"id": "cursor", "name": "Cursor", "url": "https://cursor.com", "description": "AI 原生代码编辑器，开发效率领先", "heat_score": 95, "score": 95, "tier": 1},
            ], ensure_ascii=False), encoding="utf-8")
            (data_dir / "agents.json").write_text("[]", encoding="utf-8")
            (data_dir / "models_curated.json").write_text('{"items": []}', encoding="utf-8")
            with patch.object(daily_spotlight, "DATA_DIR", str(data_dir)):
                pools = daily_spotlight.build_spotlight_pools()
            self.assertEqual([t["id"] for t in pools["tool"]], ["cursor"])

        shipped = json.loads((ROOT / "data" / "daily.json").read_text(encoding="utf-8"))
        self.assertNotEqual(shipped["spotlight"].get("id"), "tgi")

    def test_rising_enforces_unique_model_provider(self):
        curated = [
            {"name": "Claude Opus 5.6", "url": "https://openrouter.ai/anthropic/claude-opus-5.6", "freshness": "2026-12-21", "provider": "Anthropic", "why": "Anthropic 旗舰", "iq": 65},
            {"name": "Claude Sonnet 5.6", "url": "https://openrouter.ai/anthropic/claude-sonnet-5.6", "freshness": "2026-12-21", "provider": "Anthropic", "why": "Anthropic 编程主力", "iq": 59},
            {"name": "Kimi K3.2 Flash", "url": "https://openrouter.ai/moonshotai/kimi-k3.2-flash", "freshness": "2026-12-25", "provider": "MoonshotAI", "why": "Kimi 最新主力", "iq": 44},
        ]
        res = generate_rising.build_rising_candidates(
            projects=[{"id": "p1", "display_name": "Freefall", "name": "org/freefall", "url": "https://github.com/org/freefall", "description": "Voice agent", "stars": 15000, "created_at": "2026-12-20T00:00:00Z"}],
            tools=[{"id": "cursor", "name": "Cursor", "url": "https://cursor.com", "description": "AI IDE", "heat_score": 95, "score": 95, "featured": True}],
            agents=[{"id": "openclaw", "name": "OpenClaw", "url": "https://github.com/openclaw/openclaw", "description": "个人 AI 助手框架", "stars": 300000, "trending": True}],
            models=[],
            curated_models=curated,
            display_limit=5,
            now_iso="2026-12-29T12:00:00+08:00",
        )
        model_providers = [
            x["url"].split("openrouter.ai/", 1)[1].split("/", 1)[0]
            for x in res["items"]
            if x["type"] == "model" and "openrouter.ai/" in x["url"]
        ]
        self.assertEqual(len(model_providers), len(set(model_providers)))

        shipped = json.loads((ROOT / "data" / "rising.json").read_text(encoding="utf-8"))
        self.assertEqual(len(shipped["items"]), 5)
        shipped_providers = [
            x["url"].split("openrouter.ai/", 1)[1].split("/", 1)[0]
            for x in shipped["items"]
            if x["type"] == "model" and "openrouter.ai/" in x["url"]
        ]
        self.assertEqual(len(shipped_providers), len(set(shipped_providers)))


class AgentsRankingAndCleanupTests(unittest.TestCase):
    def test_flagship_commercial_agents_rank_near_top_and_junk_pruned(self):
        agents = json.loads((ROOT / "data" / "agents.json").read_text(encoding="utf-8"))
        by_id = {a["id"]: a for a in agents}
        pos = {a["id"]: idx for idx, a in enumerate(agents)}

        for fid in ("openclaw", "hermes-agent", "cursor-agent", "opencode", "claude-code", "codex-agent", "devin", "manus", "coze", "genspark"):
            self.assertIn(fid, by_id)
            self.assertGreaterEqual(by_id[fid]["rank_score"], 500)
            self.assertLessEqual(by_id[fid]["rank_score"], 1000)
            self.assertLess(pos[fid], 16, f"flagship {fid} buried at #{pos[fid]}")

        self.assertNotIn("agentgpt", by_id, "2023 zombie AgentGPT should no longer be hardcoded")

        pruned = (
            "memora", "awesome-claw", "bua", "langgraph_browser_use", "cpprag",
            "agentbigbrain", "agent", "browser-use-agent", "agent-sdk-golang",
            "research-agent-llm", "opendeepresearcher-agentic-llm-research-framework",
            "ai-assistant-agent", "rl-env-use", "agent-benchmark",
            "system-prompts-and-models-of-ai-tools", "awesome-openclaw-skills",
            "ai-website-cloner-template",
        )
        for pid in pruned:
            self.assertNotIn(pid, by_id, f"junk/non-agent repo should be pruned: {pid}")

        garbled_snippets = ("原始特工安全带", "代理利用性能优化系统", "通过对 r 的显式控制", "在人工智能发布之前抓住它")
        for a in agents:
            desc = str(a.get("description") or "")
            self.assertFalse(desc.startswith("GitHub 开源 "), f"placeholder description in {a['id']}")
            for bad in garbled_snippets:
                self.assertNotIn(bad, desc, f"garbled text in {a['id']}: {desc}")

        # Verify agents.json is sorted descending by rank_score
        ranks = [int(a.get("rank_score") or 0) for a in agents]
        self.assertEqual(ranks, sorted(ranks, reverse=True))

    def test_agent_discover_blocklist_and_glossary(self):
        self.assertTrue(agent_discover.is_non_agent_repo("org/awesome-agent-skills"))
        self.assertTrue(agent_discover.is_non_agent_repo("x1xhlol/system-prompts-and-models-of-ai-tools"))
        self.assertTrue(agent_discover.is_non_agent_repo("user/ai-website-cloner-template"))
        self.assertTrue(agent_discover.is_non_agent_repo("reflex-dev/agent-benchmark"))
        self.assertFalse(agent_discover.is_non_agent_repo("bytedance/deer-flow", "SuperAgent framework"))
        fixed = agent_discover.normalize_agent_glossary("人工智能代理与多代理法学硕士工具，满足您的需求")
        self.assertIn("AI Agent", fixed)
        self.assertIn("多 Agent", fixed)
        self.assertIn("大模型", fixed)
        self.assertNotIn("法学硕士", fixed)


class KeywordsProvidersAndWeightTests(unittest.TestCase):
    def test_keyword_decay_and_blocklist(self):
        now = datetime(2026, 12, 29, 12, 0, 0, tzinfo=SH_TZ)
        old_ts = (now - timedelta(days=28)).isoformat()
        existing = {
            "ai绘画软件": {"count": 2346, "last_seen": now.isoformat()},
            "ai工具软件排名前十": {"count": 900, "last_seen": now.isoformat()},
            "MCP协议": {"count": 20, "last_seen": old_ts},
        }
        decayed = keyword_collector.apply_keyword_decay(existing, now)
        self.assertNotIn("ai绘画软件", decayed)
        self.assertNotIn("ai工具软件排名前十", decayed)
        self.assertIn("MCP协议", decayed)
        # 28 days = 2 half-lives (20 -> 5.0)
        self.assertAlmostEqual(decayed["MCP协议"]["decayed_score"], 5.0, places=1)

    def test_shipped_seo_keywords_are_2026_high_intent(self):
        seo = json.loads((ROOT / "data" / "seo.json").read_text(encoding="utf-8"))
        all_kws = seo["hot_keywords"] + seo["homepage_keywords"]
        self.assertGreaterEqual(len(seo["hot_keywords"]), 8)
        self.assertGreaterEqual(len(seo["homepage_keywords"]), 15)
        for bad in ("ai绘画软件", "ai绘画免费图生图", "ai工具软件排名前十", "ai软件下载", "claude是哪家公司的", "ai绘画哪个软件效果最好"):
            self.assertNotIn(bad, [k.lower() for k in all_kws])
        self.assertTrue(any("价格" in k or "大模型" in k for k in seo["hot_keywords"]))

    def test_providers_domestic_classification_sorting_and_affiliates(self):
        providers = json.loads((ROOT / "data" / "providers.json").read_text(encoding="utf-8"))
        by_id = {p["id"]: p for p in providers}
        self.assertEqual(by_id["stepfun"]["type"], "国产")
        self.assertEqual(by_id["inclusionai"]["type"], "国产")

        for pid, expected_url in openrouter_providers.PROTECTED_AFFILIATE_URLS.items():
            self.assertEqual(by_id[pid]["url"], expected_url)
            self.assertTrue(by_id[pid].get("affiliate"), f"{pid} should preserve affiliate=True")

        authors = [p for p in providers if p.get("provider_kind") == "model_author"]
        scores = [float(p.get("provider_score") or 0.0) for p in authors]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_check_page_weight_limits_updated(self):
        self.assertEqual(check_page_weight.ASSET_LIMITS_KB["models-live.json"], 100)
        self.assertEqual(check_page_weight.PAGE_LIMITS_KB["models/index.html"], 220)


if __name__ == "__main__":
    unittest.main()
