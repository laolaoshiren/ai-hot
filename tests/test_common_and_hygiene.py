import ast
import io
import json
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

from scripts import (
    aggregate,
    common,
    github_discover,
    github_trending,
    huggingface_discover,
    keyword_collector,
    quality_gate,
    refine_models,
)

ROOT = Path(__file__).resolve().parents[1]

REFACTORED_SCRIPTS = (
    "common.py",
    "github_discover.py",
    "github_trending.py",
    "keyword_collector.py",
    "refine_models.py",
    "huggingface_discover.py",
    "aggregate.py",
    "quality_gate.py",
)


def _extract_frontmatter(text: str) -> dict[str, str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        return {}
    fm: dict[str, str] = {}
    current_key = None
    for line in lines[1:end_idx]:
        if ":" in line and not line.startswith(" "):
            key, val = line.split(":", 1)
            current_key = key.strip()
            fm[current_key] = val.strip()
        elif current_key and line.startswith(" "):
            fm[current_key] = (fm[current_key] + " " + line.strip()).strip()
    return fm


class CommonUtilitiesTests(unittest.TestCase):
    def test_common_is_stdlib_only(self):
        tree = ast.parse((ROOT / "scripts" / "common.py").read_text(encoding="utf-8"))
        stdlib = sys.stdlib_module_names
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    self.assertIn(top, stdlib, f"non-stdlib import in common.py: {top}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".")[0]
                self.assertIn(top, stdlib, f"non-stdlib import in common.py: {top}")

    def test_shanghai_timezone_and_json_io(self):
        self.assertEqual(common.SH_TZ.utcoffset(None), timedelta(hours=8))
        now = common.sh_now()
        self.assertEqual(now.tzinfo, common.SH_TZ)
        self.assertRegex(common.sh_now_str(), r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
        self.assertIn("+08:00", common.sh_now_iso())

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "sub" / "sample.json"
            self.assertEqual(common.load_json(p, default=[]), [])
            with self.assertRaises(FileNotFoundError):
                common.load_json(p)

            common.save_json(p, {"名称": "测试工具", "count": 3})
            raw = p.read_text(encoding="utf-8")
            self.assertIn("测试工具", raw)
            self.assertTrue(raw.endswith("\n"))
            self.assertEqual(common.load_json(p), {"名称": "测试工具", "count": 3})

    def test_text_and_url_helpers(self):
        self.assertAlmostEqual(common.zh_ratio("中文测试"), 1.0)
        self.assertEqual(common.zh_ratio("OpenAI GPT"), 0.0)
        self.assertEqual(common.zh_ratio(""), 0.0)
        self.assertEqual(common.clean_line("  hello\r\n\tworld\x00  "), "hello world")
        self.assertEqual(
            common.build_url("https://example.com/api?a=1", {"b": "2", "skip": None}),
            "https://example.com/api?a=1&b=2",
        )

    def test_fetch_json_uses_stdlib_urlopen(self):
        class _FakeResp:
            def __init__(self, body: bytes):
                self._buf = io.BytesIO(body)
                self.headers = self

            def get_content_charset(self):
                return "utf-8"

            def read(self):
                return self._buf.read()

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        payload = json.dumps({"ok": True, "msg": "你好"}, ensure_ascii=False).encode("utf-8")
        with mock.patch("urllib.request.urlopen", return_value=_FakeResp(payload)) as open_mock:
            data = common.fetch_json("https://example.com/data", params={"q": "ai"})
            self.assertEqual(data, {"ok": True, "msg": "你好"})
            req = open_mock.call_args[0][0]
            self.assertIn("q=ai", req.full_url)
            self.assertIn("AI-Hot-Bot", req.get_header("User-agent"))


class RefactoredScriptsHygieneTests(unittest.TestCase):
    def test_no_pip_install_hacks_bare_except_or_zoneinfo(self):
        for fname in REFACTORED_SCRIPTS:
            path = ROOT / "scripts" / fname
            src = path.read_text(encoding="utf-8")
            self.assertNotIn("os.system", src, f"{fname} still calls os.system")
            self.assertNotIn("pip install", src, f"{fname} still shells out to pip install")

            tree = ast.parse(src, filename=fname)
            zoneinfo_refs = [
                node.lineno
                for node in ast.walk(tree)
                if (isinstance(node, ast.ImportFrom) and node.module == "zoneinfo")
                or (isinstance(node, ast.Import) and any(a.name == "zoneinfo" for a in node.names))
                or (isinstance(node, ast.Name) and node.id == "ZoneInfo")
            ]
            self.assertEqual(zoneinfo_refs, [], f"{fname} uses ZoneInfo at lines {zoneinfo_refs}")

            bare_excepts = [
                node.lineno
                for node in ast.walk(tree)
                if isinstance(node, ast.ExceptHandler) and node.type is None
            ]
            self.assertEqual(bare_excepts, [], f"{fname} has bare except at lines {bare_excepts}")

    def test_keyword_seeds_deduplicated(self):
        self.assertEqual(len(keyword_collector.SEED_KEYWORDS), len(set(keyword_collector.SEED_KEYWORDS)))

    def test_github_trending_handles_naive_and_aware_timestamps(self):
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td)
            common.save_json(
                data_dir / "projects.json",
                [
                    {
                        "id": "github-1",
                        "name": "org/ai-repo",
                        "display_name": "ai-repo",
                        "url": "https://github.com/org/ai-repo",
                        "description": "An AI repo",
                        "stars": 1240,
                        "language": "Python",
                    }
                ],
            )
            # Legacy naive timestamp in existing trending.json
            common.save_json(
                data_dir / "trending.json",
                {
                    "updated_at": "2026-12-28T00:00:00",
                    "rankings": [
                        {
                            "id": "github-1",
                            "stars": 1000,
                            "tracked_at": "2026-12-28T00:00:00",
                        }
                    ],
                },
            )
            with mock.patch.object(github_trending, "DATA_DIR", str(data_dir)):
                summary = github_trending.track_github_trending()
            self.assertIn("追踪 1 个项目", summary)
            out = common.load_json(data_dir / "trending.json")
            self.assertEqual(len(out["rankings"]), 1)
            self.assertGreater(out["rankings"][0]["velocity_per_day"], 0)

    def test_github_and_hf_discover_work_without_requests(self):
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td)
            fake_gh = {
                "items": [
                    {
                        "id": 42,
                        "full_name": "org/great-llm",
                        "name": "great-llm",
                        "html_url": "https://github.com/org/great-llm",
                        "description": "Fast AI inference runtime",
                        "stargazers_count": 500,
                        "forks_count": 20,
                        "language": "Python",
                        "topics": ["llm"],
                        "created_at": "2026-12-20T00:00:00Z",
                        "updated_at": "2026-12-28T00:00:00Z",
                        "license": {"spdx_id": "MIT"},
                    }
                ]
            }
            with mock.patch.object(github_discover, "DATA_DIR", str(data_dir)), mock.patch.object(
                github_discover, "fetch_json", return_value=fake_gh
            ):
                msg = github_discover.discover_github_projects()
            self.assertIn("1 个新项目", msg)

            fake_hf = [
                {
                    "id": "org/open-model-9b",
                    "pipeline_tag": "text-generation",
                    "likes": 320,
                    "downloads": 10000,
                    "tags": ["transformers"],
                    "createdAt": "2026-12-25T00:00:00Z",
                }
            ]
            with mock.patch.object(huggingface_discover, "DATA_DIR", str(data_dir)), mock.patch.object(
                huggingface_discover, "fetch_json", return_value=fake_hf
            ):
                msg = huggingface_discover.discover_hf_models()
            self.assertIn("1 个新模型", msg)

    def test_refine_models_uses_dynamic_year_and_filters_noise(self):
        recent = {"author": "qwen", "name": "Qwen/Qwen-Next", "created_at": "2028-02-01", "likes": 100}
        old = {"author": "qwen", "name": "Qwen/Qwen-Old", "created_at": "2025-02-01", "likes": 100}
        self.assertGreater(
            refine_models.score_model(recent, current_year=2028),
            refine_models.score_model(old, current_year=2028),
        )
        self.assertTrue(refine_models.is_noise_model({"name": "someone/model-GGUF", "tags": []}))
        self.assertFalse(refine_models.is_noise_model({"name": "Qwen/Qwen-Next", "tags": ["text-generation"]}))


class AggregatePipelineTests(unittest.TestCase):
    def test_sync_to_site_only_copies_top_level_json_not_archive(self):
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / "data"
            site_data_dir = Path(td) / "site_data"
            archive_dir = data_dir / "news_archive"
            archive_dir.mkdir(parents=True)
            common.save_json(data_dir / "news.json", [])
            (archive_dir / "2026-04.jsonl").write_text('{"id":"a1"}\n', encoding="utf-8")

            with mock.patch.object(aggregate, "DATA_DIR", str(data_dir)), mock.patch.object(
                aggregate, "SITE_DATA_DIR", str(site_data_dir)
            ):
                msg = aggregate.sync_to_site()

            self.assertIn("1 个 JSON", msg)
            self.assertTrue((site_data_dir / "news.json").exists())
            self.assertFalse((site_data_dir / "news_archive").exists())

    def test_run_pipeline_skip_network_and_critical_failure_isolation(self):
        fake_pipeline = [
            (
                "collect",
                "Phase 1",
                [
                    aggregate.PipelineStep("net-step", lambda: "net-ok", network=True),
                    aggregate.PipelineStep("opt-fail", lambda: (_ for _ in ()).throw(RuntimeError("flaky"))),
                ],
            ),
            (
                "deploy",
                "Phase 4",
                [
                    aggregate.PipelineStep("crit-ok", lambda: "built", critical=True),
                    aggregate.PipelineStep(
                        "crit-fail",
                        lambda: (_ for _ in ()).throw(ValueError("broken")),
                        critical=True,
                    ),
                ],
            ),
        ]
        with mock.patch.object(aggregate, "build_pipeline", return_value=fake_pipeline):
            results, timings, crit_failures, total_s = aggregate.run_pipeline(skip_network=True)

        self.assertTrue(results["net-step"].startswith("⏭️"))
        self.assertTrue(results["opt-fail"].startswith("❌"))
        self.assertTrue(results["crit-ok"].startswith("✅"))
        self.assertTrue(results["crit-fail"].startswith("❌"))
        self.assertEqual(len(crit_failures), 1)
        self.assertIn("crit-fail", crit_failures[0])
        self.assertGreaterEqual(total_s, 0.0)
        self.assertIn("crit-ok", timings)


class QualityGateArchiveAndRedirectTests(unittest.TestCase):
    def test_news_archive_integrity_passes_valid_and_catches_defects(self):
        with tempfile.TemporaryDirectory() as td:
            arch = Path(td) / "news_archive"
            arch.mkdir()
            (arch / "2026-04.jsonl").write_text(
                json.dumps({"id": "a1", "title": "T1", "title_zh": "标题一", "lang": "en"}, ensure_ascii=False) + "\n"
                + json.dumps({"id": "a2", "title": "T2", "title_zh": "标题二", "lang": "zh"}, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            (arch / "unknown.jsonl").write_text(
                json.dumps({"id": "u1", "title": "U1", "title_zh": "未知日期", "lang": "zh"}, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            errors: list[str] = []
            quality_gate.check_news_archive_integrity(errors, archive_dir=arch)
            self.assertEqual(errors, [])

            # Duplicate ID across files + bulky key + empty shard + invalid JSON
            (arch / "2026-05.jsonl").write_text(
                json.dumps({"id": "a1", "content_text": "bulky"}, ensure_ascii=False) + "\n"
                + "{not-json\n",
                encoding="utf-8",
            )
            (arch / "2026-06.jsonl").write_text("\n", encoding="utf-8")
            bad_errors: list[str] = []
            quality_gate.check_news_archive_integrity(bad_errors, archive_dir=arch)
            self.assertTrue(bad_errors)
            joined = " ".join(bad_errors)
            self.assertIn("duplicate id across files", joined)
            self.assertIn("forbidden full-text keys", joined)
            self.assertIn("invalid JSON", joined)
            self.assertIn("empty archive file", joined)

    def test_tools_redirects_validation(self):
        tools = [{"id": "windsurf", "name": "Windsurf"}]
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "tools_redirects.json"
            common.save_json(
                p,
                {
                    "codeium": {"action": "alias", "target_tool_id": "windsurf", "reason": "更名"},
                    "tome": {"action": "redirect", "target_url": "/tools/#cat-办公", "name": "Tome"},
                },
            )
            errors: list[str] = []
            quality_gate.check_tools_redirects(errors, tools, redirects_path=p)
            self.assertEqual(errors, [])

            common.save_json(
                p,
                {
                    "broken-alias": {"action": "alias", "target_tool_id": "nonexistent"},
                    "broken-action": {"action": "teleport"},
                },
            )
            bad_errors: list[str] = []
            quality_gate.check_tools_redirects(bad_errors, tools, redirects_path=p)
            self.assertTrue(bad_errors)
            self.assertIn("target_tool_id not found", bad_errors[0])
            self.assertIn("unsupported action", bad_errors[0])

    def test_check_english_news_bodies_covers_both_active_and_archived_pages(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            news_json = root / "news.json"
            content_dir = root / "news"
            content_dir.mkdir()

            common.save_json(news_json, [{"id": "active-en", "lang": "en"}])
            (content_dir / "active-en.md").write_text(
                '+++\nlang = "en"\narchived = false\n+++\n\n'
                f"{quality_gate.NEWS_PAGE_MARKER}\n\n"
                "这是一段中文正文内容，介绍了最新的开源模型突破。\n\n"
                f"{quality_gate.NEWS_SOURCE_HEADING}\n\n[原文](https://example.com)\n",
                encoding="utf-8",
            )
            (content_dir / "archived-en-ok.md").write_text(
                '+++\nlang = "en"\narchived = true\n+++\n\n'
                f"{quality_gate.NEWS_PAGE_MARKER}\n\n"
                "历史归档中文摘要：模型评测更新。\n\n"
                f"{quality_gate.NEWS_SOURCE_HEADING}\n\n[原文](https://example.com)\n",
                encoding="utf-8",
            )
            errors: list[str] = []
            quality_gate.check_english_news_bodies(errors, news_path=news_json, content_dir=content_dir)
            self.assertEqual(errors, [])

            # Adding an archived English-only page must fail
            (content_dir / "archived-en-bad.md").write_text(
                '+++\nlang = "en"\narchived = true\n+++\n\n'
                f"{quality_gate.NEWS_PAGE_MARKER}\n\n"
                "Pure English archived body without any Chinese characters.\n\n"
                f"{quality_gate.NEWS_SOURCE_HEADING}\n\n[原文](https://example.com)\n",
                encoding="utf-8",
            )
            bad_errors: list[str] = []
            quality_gate.check_english_news_bodies(bad_errors, news_path=news_json, content_dir=content_dir)
            self.assertTrue(bad_errors)
            self.assertIn("archived-en-bad", bad_errors[0])


class AntigravityWorkspaceAndWorkflowTests(unittest.TestCase):
    def test_antigravity_rules_and_skills_conform_to_spec(self):
        agents_md = ROOT / "AGENTS.md"
        self.assertTrue(agents_md.exists())
        agents_text = agents_md.read_text(encoding="utf-8")
        self.assertLess(len(agents_text.encode("utf-8")), 24000)
        for token in ("data/tools.json", "data/news_archive/", "data/tools_redirects.json", "scripts/common.py"):
            self.assertIn(token, agents_text)

        rule_path = ROOT / ".agents" / "rules" / "ai-hot-invariants.md"
        self.assertTrue(rule_path.exists())
        rule_text = rule_path.read_text(encoding="utf-8")
        self.assertLess(len(rule_text.encode("utf-8")), 24000)
        rule_fm = _extract_frontmatter(rule_text)
        self.assertEqual(rule_fm.get("trigger"), "always_on")
        self.assertTrue(rule_fm.get("description"))

        for skill_name in ("triage-submissions", "release-verify"):
            skill_md = ROOT / ".agents" / "skills" / skill_name / "SKILL.md"
            self.assertTrue(skill_md.exists(), f"missing skill: {skill_md}")
            fm = _extract_frontmatter(skill_md.read_text(encoding="utf-8"))
            self.assertEqual(fm.get("name"), skill_name)
            self.assertTrue(fm.get("description"))

        for legacy_dir in (".claude", ".cursor", ".codex", ".windsurf"):
            self.assertFalse((ROOT / legacy_dir).exists(), f"legacy harness dir found: {legacy_dir}")

    def test_workflows_emit_step_summary_and_avoid_zoneinfo_or_archive_copy(self):
        agg_yml = (ROOT / ".github" / "workflows" / "aggregate.yml").read_text(encoding="utf-8")
        deploy_yml = (ROOT / ".github" / "workflows" / "deploy.yml").read_text(encoding="utf-8")

        self.assertIn("GITHUB_STEP_SUMMARY", agg_yml)
        self.assertIn("GITHUB_STEP_SUMMARY", deploy_yml)
        self.assertNotIn("ZoneInfo", deploy_yml)
        self.assertNotIn("cp -r data/* site/data/", deploy_yml)
        self.assertIn("cp data/*.json site/data/", deploy_yml)
        self.assertNotIn("force_orphan", deploy_yml)


if __name__ == "__main__":
    unittest.main()
