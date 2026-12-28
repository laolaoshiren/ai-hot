import json
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from scripts import ai_enhance, check_page_weight, news_article_enhance, news_rss, update_readme_links

ROOT = Path(__file__).resolve().parents[1]

REMOVED_LEGACY_PATHS = (
    'scripts/chatgpt_gen.js',
    'scripts/news_rewrite.py',
    'scripts/add_tools.py',
    'scripts/enhance_tools.py',
    'scripts/fix_categories.py',
    'scripts/generate_news_cover_images.py',
    'scripts/news_cover_apply_from_result.py',
    'scripts/run_news_cover_pipeline.py',
    'tests/test_news_cover_images.py',
    'site/static/news-images',
    'site/static/icons',
    'docs/DEEP_ANALYSIS_REPORT_v3.md',
    'docs/DEEP_REVIEW_REPORT.md',
    'docs/REPORT_v2.1.md',
    'docs/UX_DESIGN_REVIEW_v4.md',
    'docs/V3_DEVELOPMENT_GUIDE.md',
    'docs/V4_COMPLETE_REPORT.md',
    'docs/V4_DEVELOPMENT_PLAN.md',
)

FORBIDDEN_LEGACY_TOKENS = (
    'news_rewrite',
    'chatgpt_gen',
    'generate_news_cover_images',
    'news_cover_apply_from_result',
    'run_news_cover_pipeline',
)


class SlimAutopilotGuardTests(unittest.TestCase):
    def test_prune_old_news_keeps_recent_30_days_and_strips_fake_rewrite(self):
        now = datetime(2026, 11, 26, 12, 0, 0, tzinfo=timezone.utc)
        items = [
            {
                'id': 'recent-1',
                'title': '重磅！OpenAI 发布新模型',
                'title_original': 'OpenAI 发布新模型',
                'summary': '据悉，这是一条真实摘要。',
                'summary_original': '这是一条真实摘要。',
                'rewritten': True,
                'rewritten_at': '2026-11-20T00:00:00',
                'published': '2026-11-20T08:00:00Z',
            },
            {
                'id': 'old-1',
                'title': '旧闻',
                'summary': '两个月前的新闻',
                'published': '2026-09-01T08:00:00Z',
            },
        ]
        pruned = news_rss.prune_old_news(items, retention_days=30, max_items=100, min_fallback=1, now=now)
        self.assertEqual([x['id'] for x in pruned], ['recent-1'])
        self.assertEqual(pruned[0]['title'], 'OpenAI 发布新模型')
        self.assertEqual(pruned[0]['summary'], '这是一条真实摘要。')
        self.assertNotIn('rewritten', pruned[0])

    def test_prune_old_news_uses_fallback_when_all_items_expired(self):
        now = datetime(2026, 11, 26, 12, 0, 0, tzinfo=timezone.utc)
        items = [
            {'id': f'old-{i}', 'title': f'旧闻 {i}', 'published': f'2026-09-{10 + i:02d}T00:00:00Z'}
            for i in range(5)
        ]
        pruned = news_rss.prune_old_news(items, retention_days=30, max_items=100, min_fallback=2, now=now)
        self.assertEqual(len(pruned), 2)
        self.assertEqual(pruned[0]['id'], 'old-4')

    def test_daily_briefing_is_dynamic_and_not_hardcoded(self):
        sample_news = [
            {'id': '1', 'source': '机器之心', 'title_zh': '测试模型 A 正式开源发布', 'summary': '开源详情'},
            {'id': '2', 'source': '量子位', 'title_zh': '测试框架 B 支持多端 Agent 协作', 'summary': '框架详情'},
        ]
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td)
            (data_dir / 'news.json').write_text(json.dumps(sample_news, ensure_ascii=False), encoding='utf-8')
            with mock.patch.object(ai_enhance, 'DATA_DIR', str(data_dir)):
                ai_enhance.generate_daily_briefing()
            briefing = json.loads((data_dir / 'briefing.json').read_text(encoding='utf-8'))

        self.assertNotIn('今天 AI 的主线已经很清楚', briefing['content'])
        self.assertIn('测试模型 A 正式开源发布', briefing['content'])
        self.assertEqual(briefing['news_count'], 2)

    def test_fix_ai_translation_terms_repairs_known_mistranslations(self):
        fixed = news_article_enhance.fix_ai_translation_terms(
            '元补丁了基于变压器的小型法学硕士和人工智能代理漏洞'
        )
        self.assertNotIn('法学硕士', fixed)
        self.assertNotIn('元补丁', fixed)
        self.assertNotIn('变压器', fixed)
        self.assertIn('小型大模型', fixed)
        self.assertIn('Meta 修复', fixed)
        self.assertIn('AI Agent', fixed)

    def test_update_readme_refreshes_briefing_and_rising_without_trailing_blank_lines(self):
        sample_readme = (
            '🕐 **最近更新**：2026-04-22 00:00:00\n\n'
            '## 🔥 今日热点\n\nold hot\n\n'
            '## 🤖 AI 简报\n\n> ⚡ old briefing\n\n`基于 20 条新闻 · 2026-04-22`\n\n'
            '👉 [去网站看完整 AI 新闻与站内文章 →](https://aihot.bt199.com/news/)\n\n'
            '## ⭐ 今日精选\n\nkeep\n\n'
            '## 📈 热度飙升\n\n- old rising\n\n'
            '👉 [去网站看完整热度飙升榜单 →](https://aihot.bt199.com/)\n\n'
            '## 🛠️ 值得先看的工具\n\nkeep\n\n\n\n\n'
        )
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data_dir = root / 'data'
            data_dir.mkdir()
            readme = root / 'README.md'
            readme.write_text(sample_readme, encoding='utf-8')
            (data_dir / 'hot.json').write_text(json.dumps({'items': [{'type': 'news', 'title_zh': '新热点', 'url': 'https://example.com', 'internal_url': 'https://aihot.bt199.com/news/1/'}]}), encoding='utf-8')
            (data_dir / 'briefing.json').write_text(json.dumps({'date': '2026-11-26', 'content': '动态新简报', 'news_count': 12, 'emoji': '⚡'}), encoding='utf-8')
            (data_dir / 'rising.json').write_text(json.dumps({'window_days': 7, 'items': [{'name': 'NewRepo', 'url': 'https://github.com/a/b', 'reason': '测试理由'}]}), encoding='utf-8')
            (data_dir / 'meta.json').write_text(json.dumps({'last_update': '2026-11-26 18:00:00'}), encoding='utf-8')

            with mock.patch.object(update_readme_links, 'DATA_DIR', data_dir), \
                 mock.patch.object(update_readme_links, 'README', readme), \
                 mock.patch.object(update_readme_links, 'HOT', data_dir / 'hot.json'), \
                 mock.patch.object(update_readme_links, 'BRIEFING', data_dir / 'briefing.json'), \
                 mock.patch.object(update_readme_links, 'RISING', data_dir / 'rising.json'), \
                 mock.patch.object(update_readme_links, 'META', data_dir / 'meta.json'):
                update_readme_links.update_readme_links()

            result = readme.read_text(encoding='utf-8')

        self.assertIn('动态新简报', result)
        self.assertIn('2026-11-26', result)
        self.assertIn('NewRepo', result)
        self.assertFalse(result.endswith('\n\n'))

    def test_workflow_and_gitignore_keep_generated_news_out_of_git(self):
        gitignore = (ROOT / '.gitignore').read_text(encoding='utf-8')
        self.assertIn('site/content/news/*.md', gitignore)
        self.assertIn('!site/content/news/_index.md', gitignore)
        self.assertIn('site/data/*.json', gitignore)

        agg_yml = (ROOT / '.github' / 'workflows' / 'aggregate.yml').read_text(encoding='utf-8')
        git_add_lines = [line for line in agg_yml.splitlines() if line.strip().startswith('git add ')]
        self.assertTrue(git_add_lines)
        for line in git_add_lines:
            self.assertNotIn('site/content/news', line)
            self.assertNotIn('site/data', line)

        deploy_yml = (ROOT / '.github' / 'workflows' / 'deploy.yml').read_text(encoding='utf-8')
        self.assertIn('generate_news_pages.py', deploy_yml)

        agg_py = (ROOT / 'scripts' / 'aggregate.py').read_text(encoding='utf-8')
        self.assertNotIn('process_news', agg_py)

    def test_analytics_partial_wired_to_hugo_config(self):
        baseof = (ROOT / 'site' / 'layouts' / '_default' / 'baseof.html').read_text(encoding='utf-8')
        self.assertIn('partial "analytics.html"', baseof)
        hugo_toml = (ROOT / 'site' / 'hugo.toml').read_text(encoding='utf-8')
        self.assertIn('[params.analytics]', hugo_toml)
        partial = (ROOT / 'site' / 'layouts' / 'partials' / 'analytics.html').read_text(encoding='utf-8')
        self.assertIn('cloudflare_token', partial)
        self.assertIn('ga4_id', partial)
        self.assertIn('umami_website_id', partial)
        self.assertIn('baidu_id', partial)

    def test_removed_legacy_baggage_stays_deleted(self):
        for rel in REMOVED_LEGACY_PATHS:
            self.assertFalse((ROOT / rel).exists(), f'已清理的历史遗留路径不应再出现: {rel}')

        self.assertTrue((ROOT / 'docs' / 'ARCHITECTURE.md').exists())

        for script_path in (ROOT / 'scripts').glob('*.py'):
            text = script_path.read_text(encoding='utf-8')
            for token in FORBIDDEN_LEGACY_TOKENS:
                self.assertNotIn(token, text, f'{script_path.name} 不应引用已废弃模块 {token}')

    def test_workflows_are_hardened_and_modernized(self):
        agg_yml = (ROOT / '.github' / 'workflows' / 'aggregate.yml').read_text(encoding='utf-8')
        self.assertIn('concurrency:', agg_yml)
        self.assertIn('cancel-in-progress: false', agg_yml)
        self.assertIn('timeout-minutes:', agg_yml)
        self.assertNotIn('actions/checkout@v4', agg_yml)
        self.assertNotIn('actions/setup-python@v5', agg_yml)
        self.assertIn('git pull --rebase', agg_yml)
        self.assertIn('sanitize_secrets.py', agg_yml)
        self.assertIn('quality_gate.py', agg_yml)

        deploy_yml = (ROOT / '.github' / 'workflows' / 'deploy.yml').read_text(encoding='utf-8')
        self.assertIn('concurrency:', deploy_yml)
        self.assertIn('timeout-minutes:', deploy_yml)
        self.assertNotIn('actions/checkout@v4', deploy_yml)
        self.assertNotIn('force_orphan', deploy_yml)
        for required_step in (
            'generate_news_pages.py',
            'generate_tool_pages.py',
            'generate_search_index.py',
            'generate_sitemap.py',
            'generate_llms_txt.py',
            'sanitize_secrets.py --check',
            'hugo --minify',
            'check_page_weight.py',
        ):
            self.assertIn(required_step, deploy_yml, f'deploy.yml 缺少关键步骤: {required_step}')

    def test_no_generated_news_or_site_data_tracked_in_git(self):
        if not (ROOT / '.git').exists():
            self.skipTest('not a git checkout')
        result = subprocess.run(
            ['git', 'ls-files', 'site/content/news/', 'site/data/'],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        )
        tracked = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        news_tracked = [p for p in tracked if p.startswith('site/content/news/')]
        self.assertEqual(news_tracked, ['site/content/news/_index.md'])
        site_data_json = [p for p in tracked if p.startswith('site/data/') and p.endswith('.json')]
        self.assertEqual(site_data_json, [])

    def test_check_page_weight_guards_geo_and_frontend_assets(self):
        for asset in ('llms.txt', 'llms-full.txt', 'api/summary.json', 'css/app.css', 'js/app.js'):
            self.assertIn(asset, check_page_weight.ASSET_LIMITS_KB)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            all_paths = list(check_page_weight.PAGE_LIMITS_KB) + list(check_page_weight.ASSET_LIMITS_KB)
            for rel in all_paths:
                p = root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text('ok', encoding='utf-8')

            errors, _ = check_page_weight.check(root)
            self.assertEqual(errors, [])

            # Oversized llms-full.txt should fail
            limit = check_page_weight.ASSET_LIMITS_KB['llms-full.txt']
            (root / 'llms-full.txt').write_text('x' * int((limit + 20) * 1024), encoding='utf-8')
            errors, _ = check_page_weight.check(root)
            self.assertTrue(any('llms-full.txt' in err for err in errors), errors)

            # Missing css/app.css should fail
            (root / 'llms-full.txt').write_text('ok', encoding='utf-8')
            (root / 'css/app.css').unlink()
            errors, _ = check_page_weight.check(root)
            self.assertTrue(any('css/app.css' in err for err in errors), errors)


if __name__ == '__main__':
    unittest.main()
