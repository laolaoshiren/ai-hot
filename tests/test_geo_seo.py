import json
import re
import tempfile
import tomllib
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

from scripts import generate_llms_txt as glt
from scripts import generate_news_pages as gnp
from scripts import generate_sitemap as gs
from scripts import generate_tool_pages as gtp

ROOT = Path(__file__).resolve().parents[1]


class LlmsTxtGeneratorTests(unittest.TestCase):
    def _run_isolated(self, files, max_full_bytes=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        data_dir = root / 'data'
        data_dir.mkdir(parents=True, exist_ok=True)
        for name, payload in files.items():
            (data_dir / name).write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
        static_dir = root / 'site' / 'static'
        llms_path = static_dir / 'llms.txt'
        full_path = static_dir / 'llms-full.txt'
        api_path = static_dir / 'api' / 'summary.json'

        patches = [
            mock.patch.object(glt, 'DATA_DIR', data_dir),
            mock.patch.object(glt, 'SITE_STATIC', static_dir),
            mock.patch.object(glt, 'LLMS_TXT', llms_path),
            mock.patch.object(glt, 'LLMS_FULL_TXT', full_path),
            mock.patch.object(glt, 'SUMMARY_JSON', api_path),
        ]
        if max_full_bytes is not None:
            patches.append(mock.patch.object(glt, 'MAX_FULL_BYTES', max_full_bytes))
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

        msg = glt.generate_llms_txt()
        return msg, llms_path, full_path, api_path

    def test_generates_spec_compliant_llms_full_and_summary_json(self):
        msg, llms_path, full_path, api_path = self._run_isolated({
            'meta.json': {'last_update': '2026-12-29 06:00:00'},
            'models_curated.json': {
                'updated_at': '2026-12-29T06:00:00',
                'categories': [{'id': 'top', 'name': '🔥 顶级通用大模型', 'subtitle': '综合最强'}],
                'items': [{
                    'category': 'top',
                    'source': 'OpenRouter',
                    'name': 'GPT-6.2 Cyber',
                    'provider': 'OpenAI',
                    'url': 'https://openrouter.ai/openai/gpt-6.2-cyber',
                    'freshness': '2026-12-21',
                    'badge': '综合王者',
                    'why': '综合旗舰模型',
                    'meta': '1.1M 上下文',
                    'pricing_display': '$2/$8 / 1M',
                    'tags': ['文本'],
                }],
            },
            'tools.json': [
                {
                    'id': '豆包',
                    'name': '豆包',
                    'url': 'https://www.doubao.com',
                    'category': '对话',
                    'description': '字节跳动 AI 助手',
                    'pricing': '免费',
                    'free_quota': '完全免费',
                    'use_cases': '日常问答与写作',
                    'pros': ['中文自然'],
                    'cons': ['生态相对封闭'],
                    'best_for': ['中文用户'],
                    'alternatives': ['cursor'],
                    'featured': True,
                    'score': 90,
                },
                {
                    'id': 'cursor',
                    'name': 'Cursor',
                    'url': 'https://cursor.sh',
                    'category': '编程',
                    'description': 'AI 编辑器',
                    'pricing': '免费 + $20/月',
                },
            ],
            'agents.json': [{'id': 'openclaw', 'name': 'OpenClaw', 'type': '助手 Agent', 'pricing': '开源免费', 'stars': 1000, 'description': '跨平台助手', 'url': 'https://github.com/openclaw/openclaw'}],
            'providers.json': [{'id': 'xiaomi', 'name': '小米 MiMo', 'type': '国产', 'provider_kind': 'model_author', 'pricing': '按量计费', 'live_summary': '收录 4 款模型', 'latest_models': ['MiMo-V2.6'], 'url': 'https://platform.xiaomimimo.com?ref=A3JKSD'}],
            'hot.json': {'items': [{'news_id': 'abc123', 'title_zh': '测试热点', 'source': '量子位', 'time': '2026-12-29', 'ai_summary': '热点中文摘要', 'internal_url': 'https://aihot.bt199.com/news/abc123/'}]},
            'briefing.json': {'date': '2026-12-29', 'content': '今日 AI 简报内容', 'news_count': 20},
            'daily.json': {'spotlight': {'id': 'cursor', 'name': 'Cursor', 'type': 'tool', 'category': '编程', 'pricing': '免费+Pro', 'description': 'AI IDE'}},
            'rising.json': {'items': [{'id': 'r1', 'name': 'RiseAI', 'type': 'project', 'stars': 500, 'reason': '近期飙升', 'url': 'https://github.com/example/rise'}]},
            'seo.json': {'hot_keywords': ['ai编程', '豆包']},
        })

        self.assertIn('llms.txt', msg)
        llms = llms_path.read_text(encoding='utf-8')
        self.assertTrue(llms.startswith('# AI热榜 (aihot.bt199.com)'))
        self.assertIn('2026-12-29 06:00:00', llms)
        self.assertIn('## Core Sections', llms)
        self.assertIn('## Optional', llms)
        self.assertIn('https://aihot.bt199.com/tools/%E8%B1%86%E5%8C%85/', llms)
        self.assertIn('GPT-6.2 Cyber', llms)
        self.assertIn('$2/$8 / 1M', llms)

        full = full_path.read_text(encoding='utf-8')
        self.assertIn('| 模型 | 厂商 | 定位标签 |', full)
        self.assertIn('适用场景：日常问答与写作', full)
        self.assertIn('替代方案：Cursor', full)
        self.assertLess(len(full.encode('utf-8')), 500 * 1024)

        summary = json.loads(api_path.read_text(encoding='utf-8'))
        self.assertEqual(summary['last_update'], '2026-12-29 06:00:00')
        self.assertEqual(summary['stats']['tools'], 2)
        self.assertEqual(summary['models_curated']['total'], 1)
        self.assertEqual(summary['hot_news'][0]['id'], 'abc123')
        self.assertEqual(summary['spotlight']['url'], 'https://aihot.bt199.com/tools/cursor/')

    def test_llms_full_strictly_respects_size_budget(self):
        big_tools = [
            {
                'id': f'tool-{i}',
                'name': f'Tool {i}',
                'category': '编程',
                'description': '测试描述' * 30,
                'pricing': '免费',
                'use_cases': '场景' * 30,
            }
            for i in range(400)
        ]
        _, _, full_path, _ = self._run_isolated({'tools.json': big_tools}, max_full_bytes=16 * 1024)
        self.assertLessEqual(full_path.stat().st_size, 16 * 1024)

    def test_shipped_geo_artifacts_exist_and_stay_within_bounds(self):
        llms = ROOT / 'site' / 'static' / 'llms.txt'
        full = ROOT / 'site' / 'static' / 'llms-full.txt'
        api = ROOT / 'site' / 'static' / 'api' / 'summary.json'
        for path in (llms, full, api):
            self.assertTrue(path.exists(), f'Missing shipped artifact: {path}')
        self.assertLess(llms.stat().st_size, 100 * 1024)
        self.assertLess(full.stat().st_size, 500 * 1024)
        self.assertLess(api.stat().st_size, 250 * 1024)
        parsed = json.loads(api.read_text(encoding='utf-8'))
        self.assertGreater(parsed['stats']['tools'], 0)
        self.assertGreater(parsed['models_curated']['total'], 0)


class RobotsAndSitemapTests(unittest.TestCase):
    def test_robots_txt_allows_ai_crawlers_and_declares_sitemap_and_llms(self):
        robots = (ROOT / 'site' / 'static' / 'robots.txt').read_text(encoding='utf-8')
        for token in (
            'User-agent: *',
            'GPTBot',
            'OAI-SearchBot',
            'ChatGPT-User',
            'ClaudeBot',
            'anthropic-ai',
            'PerplexityBot',
            'Google-Extended',
            'Applebot-Extended',
            'Bytespider',
            'Sitemap: https://aihot.bt199.com/sitemap.xml',
            'https://aihot.bt199.com/llms.txt',
        ):
            self.assertIn(token, robots)

    def test_sitemap_uses_real_lastmod_and_encodes_non_ascii_and_xml_chars(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data_dir = root / 'data'
            site_dir = root / 'static'
            data_dir.mkdir()
            (data_dir / 'meta.json').write_text(json.dumps({'last_update': '2026-12-20 12:00:00'}), encoding='utf-8')
            (data_dir / 'models_curated.json').write_text(json.dumps({'updated_at': '2026-12-19T08:00:00'}), encoding='utf-8')
            (data_dir / 'tools.json').write_text(json.dumps([
                {'id': '豆包', 'name': '豆包'},
                {'id': 'a&b', 'name': 'A&B', 'updated_at': '2026-12-18'},
            ], ensure_ascii=False), encoding='utf-8')
            (data_dir / 'news.json').write_text(json.dumps([
                {'id': 'n1', 'published': '2026-12-10T09:00:00Z'},
                {'id': 'n2', 'published': '2026-12-15'},
            ]), encoding='utf-8')

            with mock.patch.object(gs, 'DATA_DIR', data_dir), mock.patch.object(gs, 'SITE_DIR', site_dir):
                total = gs.generate_sitemap()

            self.assertEqual(total, 9 + 2 + 2)
            pages_xml = (site_dir / 'sitemap-pages.xml').read_text(encoding='utf-8')
            tools_xml = (site_dir / 'sitemap-tools.xml').read_text(encoding='utf-8')
            news_xml = (site_dir / 'sitemap-news.xml').read_text(encoding='utf-8')
            index_xml = (site_dir / 'sitemap.xml').read_text(encoding='utf-8')

            for name, raw in (
                ('pages', pages_xml),
                ('tools', tools_xml),
                ('news', news_xml),
                ('index', index_xml),
            ):
                ET.fromstring(raw)  # 必须是合法 XML

            self.assertIn('https://aihot.bt199.com/llms.txt', pages_xml)
            self.assertIn('<lastmod>2026-12-19</lastmod>', pages_xml)
            self.assertIn('https://aihot.bt199.com/tools/%E8%B1%86%E5%8C%85/', tools_xml)
            self.assertIn('https://aihot.bt199.com/tools/a%26b/', tools_xml)
            self.assertIn('<lastmod>2026-12-18</lastmod>', tools_xml)
            self.assertIn('<lastmod>2026-12-10</lastmod>', news_xml)
            self.assertIn('<lastmod>2026-12-15</lastmod>', news_xml)
            self.assertIn('<lastmod>2026-12-15</lastmod>', index_xml)

    def test_shipped_sitemaps_are_valid_xml(self):
        static = ROOT / 'site' / 'static'
        for name in ('sitemap.xml', 'sitemap-pages.xml', 'sitemap-tools.xml', 'sitemap-news.xml'):
            raw = (static / name).read_text(encoding='utf-8')
            ET.fromstring(raw)


class HugoConfigAndSeoPartialTests(unittest.TestCase):
    def test_hugo_toml_valid_and_keeps_required_settings(self):
        raw = (ROOT / 'site' / 'hugo.toml').read_text(encoding='utf-8')
        parsed = tomllib.loads(raw)
        self.assertIn('sitemap', parsed.get('disableKinds', []))
        self.assertEqual(parsed['services']['rss']['limit'], 30)
        analytics = parsed['params']['analytics']
        for key in ('cloudflare_token', 'ga4_id', 'umami_website_id', 'umami_script_url', 'baidu_id'):
            self.assertIn(key, analytics)

    def test_seo_partial_has_rich_json_ld_and_alternate_links(self):
        seo = (ROOT / 'site' / 'layouts' / 'partials' / 'seo.html').read_text(encoding='utf-8')
        for required in (
            '"WebSite"',
            '"SearchAction"',
            'https://aihot.bt199.com/search/?q={search_term_string}',
            '"SoftwareApplication"',
            '"FAQPage"',
            '"NewsArticle"',
            '"datePublished"',
            '"dateModified"',
            '"mainEntityOfPage"',
            '"isBasedOn"',
            '"CollectionPage"',
            '"ItemList"',
            'first 20',
            '"BreadcrumbList"',
            'application/rss+xml',
            'type="text/plain" title="LLMs.txt" href="https://aihot.bt199.com/llms.txt"',
            'og:site_name',
            'article:published_time',
        ):
            self.assertIn(required, seo)

        # 基础模板括号平衡检查
        self.assertEqual(seo.count('{{'), seo.count('}}'))

    def test_section_and_utility_markdown_files_have_seo_frontmatter(self):
        targets = [
            ROOT / 'site' / 'content' / 'tools' / '_index.md',
            ROOT / 'site' / 'content' / 'models' / '_index.md',
            ROOT / 'site' / 'content' / 'agents' / '_index.md',
            ROOT / 'site' / 'content' / 'news' / '_index.md',
            ROOT / 'site' / 'content' / 'providers' / '_index.md',
            ROOT / 'site' / 'content' / 'search.md',
            ROOT / 'site' / 'content' / 'compare.md',
        ]
        for path in targets:
            text = path.read_text(encoding='utf-8')
            for field in ('title:', 'description:', 'seo_title:', 'seo_description:', 'seo_keywords:'):
                self.assertIn(field, text, f'{path.name} missing {field}')


class StaticPageGeneratorTests(unittest.TestCase):
    def test_tool_page_has_valid_toml_and_geo_body_sections(self):
        tools_by_id = {
            'github-copilot': {'id': 'github-copilot', 'name': 'GitHub Copilot', 'description': 'GitHub AI 编程助手', 'pricing': '$10/月'},
        }
        page = gtp.build_page({
            'id': 'cursor',
            'name': 'Cursor',
            'url': 'https://cursor.sh',
            'category': '编程',
            'description': 'AI 代码编辑器',
            'pricing': '免费 + Pro $20/月',
            'free_quota': '2000 次补全/月',
            'use_cases': '多文件重构',
            'pros': ['智能补全'],
            'cons': ['高级功能收费'],
            'best_for': ['开发者'],
            'alternatives': ['copilot'],
            'tags': ['#coding'],
        }, tools_by_id=tools_by_id)

        fm_raw = page.split('+++\n', 2)[1]
        fm = tomllib.loads(fm_raw)
        self.assertEqual(fm['params']['alternative_names'], ['GitHub Copilot'])
        self.assertIn(gtp.GENERATED_MARKER.strip(), page)
        self.assertIn('## 核心信息一览', page)
        self.assertIn('## 适用场景与人群', page)
        self.assertIn('## 核心优点与局限', page)
        self.assertIn('[GitHub Copilot](/tools/github-copilot/)', page)

    def test_news_page_has_valid_toml_and_normalized_date_published(self):
        page = gnp.build_page({
            'id': 'news-1',
            'title': 'OpenAI launches new model',
            'title_zh': 'OpenAI 发布新一代模型',
            'source': 'TechCrunch AI',
            'published': '2026-12-28T18:36:52',
            'url': 'https://example.com/post',
            'lang': 'en',
            'ai_summary': '这是一条详细的中文摘要，介绍新一代模型的能力提升与上下文扩展。',
            'tags': ['大模型'],
        })
        fm_raw = page.split('+++\n', 2)[1]
        fm = tomllib.loads(fm_raw)
        self.assertEqual(fm['params']['datePublished'], '2026-12-28T18:36:52+08:00')
        self.assertEqual(fm['params']['original_url'], 'https://example.com/post')
        self.assertEqual(fm['params']['source'], 'TechCrunch AI')


if __name__ == '__main__':
    unittest.main()
