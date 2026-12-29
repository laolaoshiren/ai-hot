import ast
import io
import json
import sys
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from scripts import (
    agent_discover,
    aggregate,
    ai_enhance,
    github_metrics,
    openrouter_providers,
    quality_gate,
)
from scripts.common import SH_TZ

ROOT = Path(__file__).resolve().parents[1]


class _FakeHTTPResp:
    def __init__(self, body: dict, headers: dict[str, str] | None = None):
        self._raw = json.dumps(body).encode("utf-8")
        self.headers = headers or {}

    def read(self) -> bytes:
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class GitHubMetricsTelemetryTests(unittest.TestCase):
    def test_github_metrics_is_stdlib_only(self):
        tree = ast.parse((ROOT / "scripts" / "github_metrics.py").read_text(encoding="utf-8"))
        stdlib = sys.stdlib_module_names
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    self.assertIn(top, stdlib, f"non-stdlib import in github_metrics.py: {top}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".")[0]
                if top not in ("scripts", "common"):
                    self.assertIn(top, stdlib, f"non-stdlib import in github_metrics.py: {top}")

    def test_graphql_batch_sends_polite_user_agent_and_respects_rate_limit_remaining(self):
        now = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
        resp1 = _FakeHTTPResp(
            {
                "data": {
                    "r0": {
                        "nameWithOwner": "org/repo-a",
                        "stargazerCount": 50000,
                        "forkCount": 2000,
                        "pushedAt": "2026-12-29T00:00:00Z",
                        "createdAt": "2026-01-01T00:00:00Z",
                        "isArchived": False,
                        "description": "Active agent",
                    }
                }
            },
            headers={"X-RateLimit-Remaining": "42"},  # < 100 -> must stop before chunk 2!
        )
        with mock.patch("urllib.request.urlopen", return_value=resp1) as open_mock:
            res = github_metrics.batch_fetch_github_repos(
                ["org/repo-a", "org/repo-b"],
                token="fake-token",
                chunk_size=1,
                request_delay=0.0,
                now=now,
            )
            # Only chunk 1 executed; chunk 2 skipped politely because remaining < 100
            self.assertEqual(open_mock.call_count, 1)
            req = open_mock.call_args[0][0]
            self.assertEqual(req.get_header("User-agent"), github_metrics.GITHUB_USER_AGENT)
            self.assertIn("org/repo-a", res)
            self.assertNotIn("org/repo-b", res)
            self.assertAlmostEqual(res["org/repo-a"]["days_since_push"], 0.5, places=1)
            self.assertGreater(res["org/repo-a"]["stars_per_day"], 100.0)

    def test_rate_limit_403_429_aborts_immediately_without_retries_and_preserves_cache(self):
        now = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
        http_429 = urllib.error.HTTPError(
            github_metrics.GITHUB_GRAPHQL_URL, 429, "Too Many Requests", {}, io.BytesIO(b"")
        )
        with tempfile.TemporaryDirectory() as td:
            metrics_path = Path(td) / "github_metrics.json"
            metrics_path.write_text(
                json.dumps(
                    {
                        "updated_at": "2026-12-28T08:23:00+08:00",
                        "repos": {
                            "org/cached": {
                                "stars": 12345,
                                "forks": 500,
                                "pushed_at": "2026-12-28T00:00:00Z",
                                "created_at": "2025-12-28T00:00:00Z",
                                "is_archived": False,
                                "history": [{"ts": "2026-12-28", "stars": 12345}],
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            with mock.patch("urllib.request.urlopen", side_effect=http_429) as open_mock, \
                 mock.patch.object(github_metrics, "REQUEST_DELAY_SECONDS", 0.0):
                enriched, not_found = github_metrics.sync_github_metrics(
                    ["org/cached", "org/second"],
                    metrics_path=metrics_path,
                    token="fake-token",
                    skip_network=False,
                    now=now,
                )
            # Zero retry loops: exactly 1 call then immediate abort
            self.assertEqual(open_mock.call_count, 1)
            self.assertEqual(not_found, set())
            # Cached metrics are preserved intact
            self.assertIn("org/cached", enriched)
            self.assertEqual(enriched["org/cached"]["stars"], 12345)

    def test_rolling_history_deduplicates_daily_caps_at_14_and_computes_velocity_7d(self):
        now = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
        # 20 days of snapshots -> must cap at last 14 daily checkpoints
        hist = []
        for i in range(20):
            day = (now - timedelta(days=19 - i)).strftime("%Y-%m-%d")
            hist = github_metrics.update_repo_history(hist, 10000 + i * 100, datetime.fromisoformat(day + "T01:00:00+00:00"))
        # Running again on the same day updates today's entry in-place rather than duplicating
        hist = github_metrics.update_repo_history(hist, 12000, now)
        self.assertEqual(len(hist), 14)
        self.assertEqual(hist[-1], {"ts": "2026-12-29", "stars": 12000})

        entry = {
            "stars": 12000,
            "pushed_at": "2026-12-29T00:00:00Z",
            "created_at": "2024-12-29T00:00:00Z",
            "history": [
                {"ts": "2026-12-22", "stars": 10600},
                {"ts": "2026-12-29", "stars": 12000},
            ],
        }
        vel_7d, lifetime_spd, has_window = github_metrics.compute_velocity_7d(entry, now=now)
        self.assertTrue(has_window)
        self.assertAlmostEqual(vel_7d, 200.0, places=1)
        self.assertLess(lifetime_spd, 20.0)

        # Fewer than 24h history falls back cleanly to lifetime stars_per_day
        short_entry = {**entry, "history": [{"ts": "2026-12-29", "stars": 12000}]}
        vel_fb, lifetime_fb, has_fb = github_metrics.compute_velocity_7d(short_entry, now=now)
        self.assertFalse(has_fb)
        self.assertEqual(vel_fb, lifetime_fb)

    def test_news_mentions_30d_word_boundary_cjk_and_ambiguity_guards(self):
        now = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
        news = [
            {"title": "Claude Code 2.0 ships with OpenCode benchmark", "published": "2026-12-28T08:00:00Z"},
            {"title": "腾讯元宝与豆包竞争白热化", "published": "2026-12-20T08:00:00Z"},
            {"title": "Jan 2026 report mentions Raspberry Pi and v0.1 release", "published": "2026-12-25T08:00:00Z"},
            {"title": "Claude Code old story from 45 days ago", "published": "2026-11-10T08:00:00Z"},
        ]
        names_by_id = {
            "claude-code": ["Claude Code"],
            "opencode": ["OpenCode"],
            "yuanbao": ["腾讯元宝"],
            "jan-ai": ["Jan"],
            "pi-ai": ["Pi"],
            "v0": ["v0"],
        }
        counts = github_metrics.compute_news_mentions_30d(news, names_by_id, now=now, days=30)
        self.assertEqual(counts["claude-code"], 1)  # 45-day-old story excluded
        self.assertEqual(counts["opencode"], 1)
        self.assertEqual(counts["yuanbao"], 1)
        self.assertEqual(counts["jan-ai"], 0)  # 'Jan 2026' must NOT match Jan AI
        self.assertEqual(counts["pi-ai"], 0)   # 'Pi' too short/ambiguous
        self.assertEqual(counts["v0"], 0)      # 'v0.1' must NOT match Vercel v0


class ToolsMomentumRankingTests(unittest.TestCase):
    def test_archived_and_stale_high_star_zombies_rank_far_below_active_velocity_tools(self):
        active_hot = {
            "id": "opencode",
            "name": "OpenCode",
            "url": "https://opencode.ai",
            "github_url": "https://github.com/anomalyco/opencode",
            "tier": 1,
            "featured": True,
            "pricing": "开源免费",
            "free_quota": "开源免费",
            "stars": 237000,
            "stars_per_day": 390.0,
            "days_since_push": 0.1,
            "is_archived": False,
            "news_mentions_30d": 3,
        }
        archived_zombie = {
            "id": "autogen",
            "name": "AutoGen",
            "url": "https://github.com/microsoft/autogen",
            "tier": 1,
            "featured": True,
            "trending": True,
            "pricing": "开源免费",
            "free_quota": "完全免费",
            "stars": 180000,
            "stars_per_day": 150.0,
            "days_since_push": 40.0,
            "is_archived": True,
        }
        stale_zombie = {
            "id": "metagpt",
            "name": "MetaGPT",
            "url": "https://github.com/geekan/MetaGPT",
            "featured": True,
            "trending": True,
            "pricing": "开源免费",
            "free_quota": "完全免费",
            "stars": 85000,
            "stars_per_day": 60.0,
            "days_since_push": 400.0,
            "is_archived": False,
        }
        active_score = ai_enhance.compute_tool_heat_score(active_hot)
        archived_score = ai_enhance.compute_tool_heat_score(archived_zombie)
        stale_score = ai_enhance.compute_tool_heat_score(stale_zombie)

        self.assertGreaterEqual(active_score, 95)
        self.assertLessEqual(archived_score, 35)
        self.assertLess(stale_score, 45)
        self.assertGreater(active_score - archived_score, 55)
        self.assertGreater(active_score - stale_score, 45)

    def test_editorial_bonus_capped_and_tier1_paid_leaders_not_penalized(self):
        paid_tier1 = {
            "id": "claude-code",
            "name": "Claude Code",
            "url": "https://code.claude.com",
            "github_url": "https://github.com/anthropics/claude-code",
            "tier": 1,
            "pricing": "Pro $20/月",
            "free_quota": "无免费额度",
            "stars": 160000,
            "stars_per_day": 230.0,
            "days_since_push": 0.2,
            "news_mentions_30d": 10,
        }
        niche_with_full_editorial = {
            "id": "niche-sub",
            "name": "Niche Tool",
            "url": "https://niche.example",
            "pricing": "免费",
            "free_quota": "完全免费",
            "pros": ["a"], "cons": ["b"], "use_cases": "c", "best_for": ["d"], "alternatives": ["e"],
        }
        niche_plain = {
            "id": "niche-plain",
            "name": "Niche Plain",
            "url": "https://plain.example",
            "pricing": "免费",
            "free_quota": "完全免费",
        }
        self.assertGreaterEqual(ai_enhance.compute_tool_heat_score(paid_tier1), 95)
        # Editorial delta strictly <= +2 (no longer +9!)
        delta = ai_enhance.compute_tool_heat_score(niche_with_full_editorial) - ai_enhance.compute_tool_heat_score(niche_plain)
        self.assertLessEqual(delta, 2)

    def test_shipped_tools_momentum_coverage_and_category_ordering(self):
        tools = json.loads((ROOT / "data" / "tools.json").read_text(encoding="utf-8"))
        by_id = {t["id"]: t for t in tools}
        self.assertEqual(len(by_id), len(tools), "duplicate tool IDs detected")

        required_fields = (
            "heat_score", "stars", "stars_per_day", "days_since_push",
            "is_archived", "news_mentions_30d", "activity_status",
        )
        for t in tools:
            for field in required_fields:
                self.assertIn(field, t, f"tool {t['id']} missing standardized field {field}")
            self.assertIn(t["activity_status"], ("hot", "active", "cooling", "archived", ""))

        # Misclassifications fixed
        self.assertEqual(by_id["runway-ml"]["category"], "视频")
        self.assertEqual(by_id["hailuo"]["category"], "视频")

        # Key 2025-2026 additions present
        for new_id in (
            "opencode", "cline", "gemini-cli", "kilo-code", "kiro", "lovable",
            "bolt-new", "v0", "devin", "yuanbao", "grok", "open-webui",
            "lobehub", "cherry-studio", "llama-cpp", "litellm", "openclaw",
            "n8n", "manus", "openhands", "browser-use", "ragflow",
            "mcp-servers", "langgraph", "firecrawl", "pydantic-ai",
            "heygen", "cosyvoice", "genspark", "felo", "wispr-flow",
        ):
            self.assertIn(new_id, by_id, f"missing hot tool: {new_id}")

        # Category ranking invariants
        self.assertGreater(by_id["claude-code"]["heat_score"], 90)
        self.assertGreater(by_id["opencode"]["heat_score"], 90)
        self.assertGreater(by_id["openclaw"]["heat_score"], by_id["metagpt"]["heat_score"])
        self.assertGreater(by_id["dify"]["heat_score"], by_id["autogen"]["heat_score"])
        self.assertLessEqual(by_id["autogen"]["heat_score"], 35)
        self.assertGreater(by_id["elevenlabs"]["heat_score"], by_id["whisper"]["heat_score"])
        self.assertGreater(by_id["fish-speech"]["heat_score"], by_id["whisper"]["heat_score"])
        self.assertGreater(by_id["cosyvoice"]["heat_score"], by_id["chat-tts"]["heat_score"])
        self.assertFalse(by_id["chat-tts"].get("trending"))

        music = [t["id"] for t in tools if t["category"] == "音乐"]
        self.assertEqual(set(music[:2]), {"suno", "udio"})
        office = [t["id"] for t in tools if t["category"] == "办公"]
        self.assertTrue({"notebooklm", "gamma", "wps-ai"}.issubset(set(office[:4])))


class AgentsMomentumAndRoleTests(unittest.TestCase):
    def test_archived_and_stale_agents_rank_far_below_active_and_ecosystem_does_not_crowd_out_core(self):
        active_core = {
            "id": "openclaw",
            "name": "OpenClaw",
            "url": "https://github.com/openclaw/openclaw",
            "agent_role": "core",
            "stars": 300000,
            "stars_per_day": 600.0,
            "days_since_push": 0.2,
            "age_days": 400.0,
            "is_archived": False,
            "news_mentions_30d": 2,
        }
        ecosystem_skill = {
            "id": "superpowers",
            "name": "Superpowers",
            "url": "https://github.com/obra/superpowers",
            "description": "面向 AI 编程智能体的工程技能框架与技能库",
            "stars": 345000,
            "stars_per_day": 700.0,
            "days_since_push": 1.0,
            "age_days": 400.0,
            "is_archived": False,
        }
        archived_agent = {
            "id": "autogen",
            "name": "AutoGen",
            "url": "https://github.com/microsoft/autogen",
            "agent_role": "core",
            "stars": 150000,
            "stars_per_day": 100.0,
            "days_since_push": 30.0,
            "age_days": 900.0,
            "is_archived": True,
        }
        stale_agent = {
            "id": "metagpt",
            "name": "MetaGPT",
            "url": "https://github.com/geekan/MetaGPT",
            "agent_role": "core",
            "stars": 100000,
            "stars_per_day": 80.0,
            "days_since_push": 400.0,
            "age_days": 1000.0,
            "is_archived": False,
        }

        self.assertEqual(agent_discover.classify_agent_role(ecosystem_skill), "ecosystem")
        ecosystem_skill["agent_role"] = "ecosystem"

        core_s = agent_discover.compute_agent_rank_score(active_core)
        eco_s = agent_discover.compute_agent_rank_score(ecosystem_skill)
        arch_s = agent_discover.compute_agent_rank_score(archived_agent)
        stale_s = agent_discover.compute_agent_rank_score(stale_agent)

        self.assertGreater(core_s, eco_s + 150)
        self.assertLessEqual(arch_s, 60)
        self.assertLess(stale_s, 60)

    def test_shipped_agents_schema_opencode_fix_and_type_order(self):
        agents = json.loads((ROOT / "data" / "agents.json").read_text(encoding="utf-8"))
        order = json.loads((ROOT / "data" / "agent_type_order.json").read_text(encoding="utf-8"))
        by_id = {a["id"]: a for a in agents}

        self.assertEqual(by_id["opencode"]["url"], "https://github.com/anomalyco/opencode")
        self.assertGreater(by_id["opencode"]["stars"], 100000)
        self.assertFalse(by_id["opencode"]["is_archived"])

        # Real GitHub links attached & missing hot agents added
        self.assertEqual(by_id["claude-code"].get("github_url"), "https://github.com/anthropics/claude-code")
        self.assertEqual(by_id["codex-agent"].get("github_url"), "https://github.com/openai/codex")
        self.assertEqual(by_id["n8n-ai"].get("github_url"), "https://github.com/n8n-io/n8n")
        for aid in ("openhands", "cline", "agno", "mastra", "kilo-code", "stagehand", "google-adk", "claude-agent-sdk"):
            self.assertIn(aid, by_id, f"missing hot agent: {aid}")

        # Top 15 contains ZERO ecosystem companion packs and ZERO archived zombies
        for top_agent in agents[:15]:
            self.assertEqual(top_agent["agent_role"], "core", f"ecosystem item crowded Top 15: {top_agent['id']}")
            self.assertFalse(top_agent["is_archived"], f"archived item in Top 15: {top_agent['id']}")

        # Dead/archived noise pruned
        for pruned in ("agentgpt", "webvoyager", "llmstack", "superagi", "autodidact", "mindsearch", "storm", "plandex", "tabby", "lotti", "botsharp", "browserless", "khoj"):
            self.assertNotIn(pruned, by_id)

        # Iconic archived/stale projects naturally demoted far below core leaders
        self.assertLess(by_id["autogen"]["rank_score"], 60)
        self.assertLess(by_id["metagpt"]["rank_score"], 60)
        self.assertLess(by_id["flowise"]["rank_score"], 60)

        # Dynamic category order puts 编程 Agent #1 by top3_rank_sum
        self.assertEqual(order[0]["type"], "编程 Agent")
        self.assertIn("top3_rank_sum", order[0])

        # Standardized fields present on every agent
        for a in agents:
            for field in ("rank_score", "stars", "stars_per_day", "days_since_push", "is_archived", "news_mentions_30d", "agent_role", "activity_status"):
                self.assertIn(field, a, f"agent {a['id']} missing {field}")


class ProvidersFrontierPowerTests(unittest.TestCase):
    def test_top_iq_labs_outrank_high_model_count_stale_or_unbenchmarked_labs(self):
        now_ts = int(datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc).timestamp())
        frontier_models = [
            {
                "id": "anthropic/claude-opus-5.6",
                "name": "Anthropic: Claude Opus 5.6",
                "created": now_ts - 7 * 86400,
                "benchmarks": {"artificial_analysis": {"intelligence_index": 65, "coding_agent_index": 60}},
            },
            {
                "id": "anthropic/claude-sonnet-5.6",
                "name": "Anthropic: Claude Sonnet 5.6",
                "created": now_ts - 14 * 86400,
                "benchmarks": {"artificial_analysis": {"intelligence_index": 59, "coding_agent_index": 57}},
            },
        ]
        stale_bloated_models = [
            {
                "id": f"legacy/old-model-{i}",
                "name": f"Legacy: Old Model {i}",
                "created": now_ts - (220 + i) * 86400,
                "benchmarks": {},
            }
            for i in range(40)
        ]

        frontier_m = openrouter_providers.compute_author_frontier_metrics(frontier_models, now_ts=now_ts)
        stale_m = openrouter_providers.compute_author_frontier_metrics(stale_bloated_models, now_ts=now_ts)
        empty_m = openrouter_providers.compute_author_frontier_metrics([], now_ts=now_ts)

        self.assertGreater(frontier_m["provider_score"], 90.0)
        self.assertLess(stale_m["provider_score"], 20.0)
        self.assertEqual(empty_m["provider_score"], 0.0)
        self.assertEqual(frontier_m["openrouter_slug"], "anthropic")
        self.assertEqual(frontier_m["max_iq_180d"], 65)
        self.assertEqual(frontier_m["max_ca_180d"], 60)

        # When live_prefixes is supplied, openrouter_slug must exist in live_prefixes (zero empty drilldowns)
        filtered_miss = openrouter_providers.compute_author_frontier_metrics(
            frontier_models, now_ts=now_ts, live_prefixes={"openai", "google"}
        )
        self.assertEqual(filtered_miss["openrouter_slug"], "")
        mixed_meta = [
            {"id": "meta-llama/llama-4-scout", "name": "Meta: Llama 4 Scout", "created": now_ts - 20 * 86400, "benchmarks": {}},
            {"id": "meta/muse-spark", "name": "Meta: Muse Spark", "created": now_ts - 5 * 86400, "benchmarks": {}},
        ]
        filtered_hit = openrouter_providers.compute_author_frontier_metrics(
            mixed_meta, now_ts=now_ts, live_prefixes={"meta-llama"}
        )
        self.assertEqual(filtered_hit["openrouter_slug"], "meta-llama")

    def test_shipped_providers_frontier_top10_platforms_and_protected_affiliates(self):
        providers = json.loads((ROOT / "data" / "providers.json").read_text(encoding="utf-8"))
        by_id = {p["id"]: p for p in providers}

        # All 4 protected affiliate URLs strictly verbatim with affiliate=True
        for pid, expected_url in openrouter_providers.PROTECTED_AFFILIATE_URLS.items():
            self.assertIn(pid, by_id)
            self.assertEqual(by_id[pid]["url"], expected_url)
            self.assertIs(by_id[pid].get("affiliate"), True)

        # Model authors sorted purely by provider_score desc; top 3 are Anthropic / OpenAI / Google
        authors = [p for p in providers if p.get("provider_kind") == "model_author"]
        self.assertEqual([a["id"] for a in authors[:3]], ["anthropic", "openai", "google"])
        top12_ids = {a["id"] for a in authors[:12]}
        for key_lab in ("anthropic", "openai", "google", "meta", "mistral", "moonshot", "deepseek", "alibaba", "zhipu", "minimax"):
            self.assertIn(key_lab, top12_ids, f"frontier lab missing from Top 12: {key_lab}")

        models_live = json.loads((ROOT / "site" / "static" / "models-live.json").read_text(encoding="utf-8"))
        live_prefixes = {str(m.get("p") or "").lower() for m in models_live.get("models", []) if m.get("p")}
        self.assertGreater(len(live_prefixes), 20)

        for p in providers:
            slug = str(p.get("openrouter_slug") or "").lower()
            if slug:
                self.assertIn(slug, live_prefixes, f"openrouter_slug {slug!r} on {p['id']} has 0 models in models-live.json")

        for a in authors:
            self.assertGreater(a["model_count"], 0, f"0-model author should be demoted to manual: {a['id']}")
            if a["id"] in top12_ids:
                self.assertTrue(a.get("openrouter_slug"), f"top-12 frontier author missing openrouter_slug: {a['id']}")
            for field in ("provider_score", "max_iq_180d", "max_ca_180d", "launches_90d", "latest_launch_date", "best_model_name", "openrouter_slug"):
                self.assertIn(field, a)

        # New developer platforms present and ordered by provider_score desc
        platforms = [p for p in providers if p.get("provider_kind") == "platform"]
        plat_ids = {p["id"] for p in platforms}
        for req_plat in (
            "zenmux", "siliconflow", "volcengine", "openrouter",
            "fireworks", "cloudflare-workers-ai", "google-vertex-ai", "cerebras",
            "deepinfra", "aliyun-bailian", "modelscope", "huggingface-inference",
            "replicate", "fal-ai", "github-models",
        ):
            self.assertIn(req_plat, plat_ids, f"missing platform: {req_plat}")
        plat_scores = [float(p.get("provider_score") or 0.0) for p in platforms]
        self.assertEqual(plat_scores, sorted(plat_scores, reverse=True))

        # Quality gate momentum check passes on shipped data
        tools = json.loads((ROOT / "data" / "tools.json").read_text(encoding="utf-8"))
        agents = json.loads((ROOT / "data" / "agents.json").read_text(encoding="utf-8"))
        errors: list[str] = []
        quality_gate.check_providers_integrity(errors, providers)
        quality_gate.check_momentum_invariants(errors, tools, agents)
        self.assertEqual(errors, [])


class DailyScheduleAndAntiAbuseWorkflowTests(unittest.TestCase):
    def test_workflows_run_daily_once_and_pass_ephemeral_github_token(self):
        agg_yml = (ROOT / ".github" / "workflows" / "aggregate.yml").read_text(encoding="utf-8")
        deploy_yml = (ROOT / ".github" / "workflows" / "deploy.yml").read_text(encoding="utf-8")

        self.assertIn("name: Daily AI Data Aggregation", agg_yml)
        self.assertIn("cron: '23 0 * * *'", agg_yml)
        self.assertNotIn("0 */6 * * *", agg_yml)
        self.assertIn("GITHUB_TOKEN: ${{ secrets.GITHUB_TOKEN }}", agg_yml)
        self.assertIn('workflows: ["Daily AI Data Aggregation"]', deploy_yml)
        self.assertNotIn("6-Hour AI Data Aggregation", deploy_yml)

    def test_agent_search_aborts_immediately_on_403_or_low_rate_limit(self):
        http_403 = urllib.error.HTTPError(
            "https://api.github.com/search/repositories", 403, "Forbidden", {}, io.BytesIO(b"")
        )
        with mock.patch("urllib.request.urlopen", side_effect=http_403):
            repos, should_abort = agent_discover._search_github_repos_polite("autonomous AI agent")
        self.assertEqual(repos, [])
        self.assertTrue(should_abort)

        low_rem = _FakeHTTPResp({"items": []}, headers={"X-RateLimit-Remaining": "50"})
        with mock.patch("urllib.request.urlopen", return_value=low_rem):
            repos2, should_abort2 = agent_discover._search_github_repos_polite("autonomous AI agent")
        self.assertEqual(repos2, [])
        self.assertTrue(should_abort2)

    def test_aggregate_skip_network_invokes_offline_provider_and_momentum_steps(self):
        called: list[str] = []
        fake_pipeline = [
            (
                "process",
                "Phase 2",
                [
                    aggregate.PipelineStep(
                        "🏢 提供商更新",
                        lambda: called.append("online") or "online",
                        network=True,
                        offline_func=lambda: called.append("offline_providers") or "offline-ok",
                    ),
                    aggregate.PipelineStep(
                        "🤖 Agent动量排序",
                        lambda: called.append("rescore_agents") or "agents-ok",
                    ),
                    aggregate.PipelineStep(
                        "⭐ 工具评分",
                        lambda: called.append("score_tools") or "tools-ok",
                    ),
                ],
            )
        ]
        with mock.patch.object(aggregate, "build_pipeline", return_value=fake_pipeline):
            results, _, crit, _ = aggregate.run_pipeline(skip_network=True, phases={"process"})
        self.assertEqual(crit, [])
        self.assertEqual(called, ["offline_providers", "rescore_agents", "score_tools"])
        self.assertIn("offline-ok", results["🏢 提供商更新"])


if __name__ == "__main__":
    unittest.main()
