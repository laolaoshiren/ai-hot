import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from scripts import ai_enhance, news_article_enhance, news_rss, update_readme_links

ROOT = Path(__file__).resolve().parents[1]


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

        agg_yml = (ROOT / '.github' / 'workflows' / 'aggregate.yml').read_text(encoding='utf-8')
        git_add_lines = [line for line in agg_yml.splitlines() if line.strip().startswith('git add ')]
        self.assertTrue(git_add_lines)
        for line in git_add_lines:
            self.assertNotIn('site/content/news', line)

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


if __name__ == '__main__':
    unittest.main()
