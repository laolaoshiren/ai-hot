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
    def _run_isolated(self, files, *, static_files=None, max_full_bytes=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        data_dir = root / 'data'
        data_dir.mkdir(parents=True, exist_ok=True)
        for name, payload in files.items():
            (data_dir / name).write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
        static_dir = root / 'site' / 'static'
        static_dir.mkdir(parents=True, exist_ok=True)
        for name, payload in (static_files or {}).items():
            (static_dir / name).write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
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
        msg, llms_path, full_path, api_path = self._run_isolated(
            {
                'meta.json': {'last_update': '2026-12-29 06:00:00'},
                'models_curated.json': {
                    'updated_at': '2026-12-29T06:00:00',
                    'usd_cny': 7.25,
                    'categories': [
                        {'id': 'top', 'name': '🔥 顶级通用大模型', 'subtitle': '综合最强'},
                        {'id': 'coding', 'name': '💻 编程最强模型', 'subtitle': '代码与 Agent'},
                        {'id': 'open', 'name': '🌍 开源旗舰模型', 'subtitle': '自部署权重'},
                    ],
                    'items': [
                        {
                            'category': 'top',
                            'source': 'OpenRouter',
                            'model_id': 'openai/gpt-6.2-cyber',
                            'name': 'GPT-6.2 Cyber',
                            'provider': 'OpenAI',
                            'url': 'https://openrouter.ai/openai/gpt-6.2-cyber',
                            'freshness': '2026-12-21',
                            'badge': '综合王者',
                            'why': '综合旗舰模型',
                            'meta': '1.1M 上下文',
                            'pricing_display': '$2/$8 / 1M',
                            'in_usd': 2.0,
                            'out_usd': 8.0,
                            'iq': 62,
                            'ca': 58,
                            'tags': ['文本'],
                        },
                        {
                            'category': 'coding',
                            'source': 'OpenRouter',
                            'model_id': 'deepseek/deepseek-v4.1-flash',
                            'name': 'DeepSeek V4.1 Flash',
                            'provider': 'DeepSeek',
                            'url': 'https://openrouter.ai/deepseek/deepseek-v4.1-flash',
                            'freshness': '2026-12-14',
                            'badge': '高性价比编码',
                            'why': '国产极速低价编码主力',
                            'meta': '1M 上下文',
                            'in_usd': 0.02,
                            'out_usd': 0.1,
                            'iq': 40,
                            'ca': 49,
                            'is_cn': True,
                            'is_open_weight': True,
                            'tags': ['文本', '开源'],
                        },
                    ],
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
                        'heat_score': 92,
                        'score': 90,
                    },
                    {
                        'id': 'cursor',
                        'name': 'Cursor',
                        'url': 'https://cursor.sh',
                        'category': '编程',
                        'description': 'AI 编辑器',
                        'pricing': '免费 + $20/月',
                        'heat_score': 95,
                    },
                ],
                'agents.json': [
                    {'id': 'claude-code', 'name': 'Claude Code', 'type': '编程 Agent', 'pricing': '订阅/API', 'stars': 0, 'rank_score': 250000, 'description': 'Anthropic 官方终端编程 Agent', 'url': 'https://code.claude.com/'},
                    {'id': 'openclaw', 'name': 'OpenClaw', 'type': '助手 Agent', 'pricing': '开源免费', 'stars': 1000, 'rank_score': 1000, 'description': '跨平台助手', 'url': 'https://github.com/openclaw/openclaw'},
                ],
                'providers.json': [
                    {'id': 'xiaomi', 'name': '小米 MiMo', 'type': '国产', 'provider_kind': 'model_author', 'pricing': '按量计费', 'live_summary': '收录 4 款模型', 'latest_models': ['MiMo-V2.6'], 'url': 'https://platform.xiaomimimo.com?ref=A3JKSD'},
                    {'id': 'zenmux', 'name': 'ZenMux', 'type': '聚合平台', 'provider_kind': 'platform', 'pricing': '按量计费', 'url': 'https://zenmux.ai/invite/16U6FF'},
                    {'id': 'siliconflow', 'name': '硅基流动', 'type': '国产', 'provider_kind': 'platform', 'pricing': '免费额度+按量', 'url': 'https://cloud.siliconflow.cn/i/Ngl1oB14'},
                    {'id': 'volcengine', 'name': '火山引擎', 'type': '国产', 'provider_kind': 'platform', 'pricing': '企业级按量', 'url': 'https://volcengine.com/L/A3Cm9GB_3J4/'},
                ],
                'hot.json': {'items': [{'news_id': 'abc123', 'title_zh': '测试热点', 'source': '量子位', 'time': '2026-12-29', 'ai_summary': '热点中文摘要#欢迎关注测试公众号', 'internal_url': 'https://aihot.bt199.com/news/abc123/'}]},
                'briefing.json': {'date': '2026-12-29', 'content': '今日 AI 简报内容', 'news_count': 20},
                'daily.json': {'spotlight': {'id': 'cursor', 'name': 'Cursor', 'type': 'tool', 'category': '编程', 'pricing': '免费+Pro', 'description': 'AI IDE'}},
                'rising.json': {'items': [{'id': 'r1', 'name': 'RiseAI', 'type': 'project', 'stars': 500, 'reason': '近期飙升', 'url': 'https://github.com/example/rise'}]},
                'seo.json': {'hot_keywords': ['ai编程', '豆包']},
            },
            static_files={
                'models-live.json': {
                    'updated_at': '2026-12-29T05:00:00Z',
                    'usd_cny': 7.25,
                    'total_clean': 337,
                    'new_30d_count': 26,
                    'models': [
                        {
                            'id': 'anthropic/claude-opus-5.6',
                            'n': 'Claude Opus 5.6',
                            'p': 'anthropic',
                            'pl': 'Anthropic',
                            'd': '2026-12-21',
                            'ctx': 1000000,
                            'in': 4.0,
                            'out': 20.0,
                            'im': ['text', 'image'],
                            'om': ['text'],
                            'caps': ['reasoning', 'tools'],
                            'iq': 65,
                            'ca': 60,
                        },
                        {
                            'id': 'deepseek/deepseek-v4.1-flash',
                            'n': 'DeepSeek V4.1 Flash',
                            'p': 'deepseek',
                            'pl': 'DeepSeek',
                            'd': '2026-12-14',
                            'ctx': 1048576,
                            'in': 0.02,
                            'out': 0.1,
                            'im': ['text'],
                            'om': ['text'],
                            'caps': ['reasoning', 'tools'],
                            'ow': True,
                            'cn': True,
                            'iq': 40,
                            'ca': 49,
                        },
                    ],
                },
            },
        )

        self.assertIn('llms.txt', msg)
        llms = llms_path.read_text(encoding='utf-8')
        self.assertTrue(llms.startswith('# AI热榜 (aihot.bt199.com)'))
        self.assertIn('2026-12-29 06:00:00', llms)
        self.assertIn('## Core Sections', llms)
        self.assertIn('## 6-Scenario LLM Recommendations', llms)
        self.assertIn('## 30-Day New Model Launches', llms)
        self.assertIn('## China Direct API Access', llms)
        self.assertIn('## Optional', llms)
        self.assertIn('https://aihot.bt199.com/tools/%E8%B1%86%E5%8C%85/', llms)
        self.assertIn('GPT-6.2 Cyber', llms)
        self.assertIn('¥14.5/¥58', llms)
        self.assertIn('IQ 65 / Coding 60', llms)
        self.assertNotIn('#欢迎关注', llms)
        # 4 条核心合作直连链接全部保留
        for url in (
            'https://platform.xiaomimimo.com?ref=A3JKSD',
            'https://zenmux.ai/invite/16U6FF',
            'https://cloud.siliconflow.cn/i/Ngl1oB14',
            'https://volcengine.com/L/A3Cm9GB_3J4/',
        ):
            self.assertIn(url, llms)

        full = full_path.read_text(encoding='utf-8')
        self.assertIn('| 模型 | 厂商 | 定位标签 |', full)
        self.assertIn('API 价格 (USD/RMB)', full)
        self.assertIn('基准指数', full)
        self.assertIn('适用场景：日常问答与写作', full)
        self.assertIn('替代方案：Cursor', full)
        self.assertLess(len(full.encode('utf-8')), 500 * 1024)

        summary = json.loads(api_path.read_text(encoding='utf-8'))
        self.assertEqual(summary['last_update'], '2026-12-29 06:00:00')
        self.assertEqual(summary['stats']['tools'], 2)
        self.assertEqual(summary['models_curated']['total'], 2)
        self.assertEqual(summary['hot_news'][0]['id'], 'abc123')
        self.assertNotIn('#欢迎关注', summary['hot_news'][0]['summary'])
        self.assertEqual(summary['spotlight']['url'], 'https://aihot.bt199.com/tools/cursor/')
        self.assertEqual(len(summary['model_scenarios']), 6)
        self.assertGreater(len(summary['recent_model_launches']), 0)
        self.assertGreaterEqual(len(summary['china_api_access']), 4)
        self.assertEqual(summary['top_agents'][0]['id'], 'claude-code')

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
        llms_text = llms.read_text(encoding='utf-8')
        for partner_url in (
            'https://platform.xiaomimimo.com?ref=A3JKSD',
            'https://zenmux.ai/invite/16U6FF',
            'https://cloud.siliconflow.cn/i/Ngl1oB14',
            'https://volcengine.com/L/A3Cm9GB_3J4/',
        ):
            self.assertIn(partner_url, llms_text)
        parsed = json.loads(api.read_text(encoding='utf-8'))
        self.assertGreater(parsed['stats']['tools'], 0)
        self.assertGreater(parsed['models_curated']['total'], 0)
        self.assertEqual(len(parsed.get('model_scenarios') or []), 6)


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

    def test_sitemap_uses_real_lastmod_encodes_urls_and_applies_crawl_budget_tiering(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data_dir = root / 'data'
            site_dir = root / 'static'
            data_dir.mkdir()
            (data_dir / 'meta.json').write_text(json.dumps({'last_update': '2026-12-20 12:00:00'}), encoding='utf-8')
            (data_dir / 'models_curated.json').write_text(json.dumps({'updated_at': '2026-12-19T08:00:00'}), encoding='utf-8')
            (data_dir / 'tools.json').write_text(json.dumps([
                {'id': '豆包', 'name': '豆包', 'tier': 1},
                {'id': 'a&b', 'name': 'A&B', 'updated_at': '2026-12-18'},
            ], ensure_ascii=False), encoding='utf-8')
            (data_dir / 'news.json').write_text(json.dumps([
                {
                    'id': 'tier1-full',
                    'title_zh': '官方发布新一代开源推理模型并公开技术报告',
                    'source': 'OpenAI News',
                    'lang': 'en',
                    'priority': 1,
                    'published': '2026-12-15',
                    'ai_summary': '官方今日正式发布新一代前沿推理大模型，支持超长上下文与原生工具调用，多项工程与科学基准测试大幅提升。',
                    'content_zh': '这是一段超过三百字的完整中文深度解读正文，详细说明模型架构、上下文扩展与实际开发者落地案例。' * 12,
                },
                {
                    'id': 'standard-valid',
                    'title_zh': '国产大模型推理优化新进展公布',
                    'source': 'IT之家',
                    'lang': 'zh',
                    'priority': 2,
                    'published': '2026-12-10T09:00:00Z',
                    'ai_summary': '据官方披露，新一代开源模型已完成国产芯片推理栈深度适配，在单卡并发与首字延迟等关键指标上实现显著提升，面向企业级场景开放部署。',
                },
                {
                    'id': 'thin-stub',
                    'title_zh': '短存根',
                    'source': 'InfoQ AI',
                    'lang': 'zh',
                    'published': '2026-12-16',
                    'ai_summary': '点击查看原文>',
                },
                {
                    'id': 'untranslated-en',
                    'title': 'Untranslated English post',
                    'title_zh': '',
                    'source': 'TechCrunch AI',
                    'lang': 'en',
                    'published': '2026-12-16',
                    'summary': 'English only summary that was not translated into Chinese.',
                },
                {
                    'id': 'noisy-v2ex',
                    'title_zh': '某中转站广告推广贴',
                    'source': 'V2EX',
                    'lang': 'zh',
                    'published': '2026-12-16',
                    'ai_summary': '这是一个超长的社区推广帖摘要内容，长度超过六十个字，但来自已退役的社区噪声源，不应进入新闻站点地图占用抓取预算。',
                },
            ], ensure_ascii=False), encoding='utf-8')

            with mock.patch.object(gs, 'DATA_DIR', data_dir), mock.patch.object(gs, 'SITE_DIR', site_dir):
                total = gs.generate_sitemap()

            self.assertEqual(total, 9 + 2 + 2)
            pages_xml = (site_dir / 'sitemap-pages.xml').read_text(encoding='utf-8')
            tools_xml = (site_dir / 'sitemap-tools.xml').read_text(encoding='utf-8')
            news_xml = (site_dir / 'sitemap-news.xml').read_text(encoding='utf-8')
            index_xml = (site_dir / 'sitemap.xml').read_text(encoding='utf-8')

            for raw in (pages_xml, tools_xml, news_xml, index_xml):
                ET.fromstring(raw)

            self.assertIn('https://aihot.bt199.com/llms.txt', pages_xml)
            self.assertIn('<lastmod>2026-12-19</lastmod>', pages_xml)
            self.assertIn('https://aihot.bt199.com/tools/%E8%B1%86%E5%8C%85/', tools_xml)
            self.assertIn('https://aihot.bt199.com/tools/a%26b/', tools_xml)
            self.assertIn('<lastmod>2026-12-18</lastmod>', tools_xml)

            # 新闻分层：Tier-1 全文 0.8，标准中文 0.6，排除薄存根/未译/噪声源
            news_root = ET.fromstring(news_xml)
            ns = {'sm': 'http://www.sitemaps.org/schemas/sitemap/0.9'}
            by_loc = {
                u.find('sm:loc', ns).text: (u.find('sm:priority', ns).text, u.find('sm:lastmod', ns).text)
                for u in news_root.findall('sm:url', ns)
            }
            self.assertEqual(by_loc['https://aihot.bt199.com/news/tier1-full/'], ('0.8', '2026-12-15'))
            self.assertEqual(by_loc['https://aihot.bt199.com/news/standard-valid/'], ('0.6', '2026-12-10'))
            for dropped in ('thin-stub', 'untranslated-en', 'noisy-v2ex'):
                self.assertNotIn(f'https://aihot.bt199.com/news/{dropped}/', by_loc)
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

    def test_seo_partial_has_rich_json_ld_models_faq_dataset_and_news_about(self):
        seo = (ROOT / 'site' / 'layouts' / 'partials' / 'seo.html').read_text(encoding='utf-8')
        for required in (
            '"WebSite"',
            '"SearchAction"',
            'https://aihot.bt199.com/search/?q={search_term_string}',
            '"SoftwareApplication"',
            '"FAQPage"',
            '"Dataset"',
            'https://aihot.bt199.com/models-live.json',
            'https://aihot.bt199.com/api/summary.json',
            'now.Year',
            '"NewsArticle"',
            '"articleSection"',
            '"wordCount"',
            '"about"',
            '.Params.related_models',
            '.Params.related_tools',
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
            'article:tag',
        ):
            self.assertIn(required, seo)

        # 零硬编码模型版本或写死年份
        for forbidden in ('gpt-5', 'gpt-6', 'claude-opus-5', 'deepseek-v4', '2026 年'):
            self.assertNotIn(forbidden, seo.lower())

        # 基础模板括号平衡检查
        self.assertEqual(seo.count('{{'), seo.count('}}'))

    def test_models_index_has_high_intent_seo_and_zero_hardcoded_versions(self):
        models_md = (ROOT / 'site' / 'content' / 'models' / '_index.md').read_text(encoding='utf-8')
        self.assertIn('最新大模型排行榜与 API 价格对比（美元/人民币实时换算）', models_md)
        for forbidden in ('gpt-5', 'gpt-6', 'claude-opus-5', 'deepseek-v4', 'qwen4'):
            self.assertNotIn(forbidden, models_md.lower())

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

    def test_news_page_has_valid_toml_paragraphs_tags_and_entity_cross_links(self):
        linker = gnp.EntityCrossLinker(
            models=[
                {
                    'name': 'Claude Sonnet 5.6',
                    'provider': 'Anthropic',
                    'category': 'coding',
                    'url': 'https://openrouter.ai/anthropic/claude-sonnet-5.6',
                    'meta': '1M 上下文',
                    'pricing_display': '$2/$10 / 1M',
                },
                {
                    'name': 'DeepSeek V4.1 Flash',
                    'provider': 'DeepSeek',
                    'category': 'top',
                    'url': 'https://openrouter.ai/deepseek/deepseek-v4.1-flash',
                    'meta': '1M 上下文',
                    'is_cn': True,
                },
            ],
            tools=[
                {'id': 'cursor', 'name': 'Cursor', 'category': '编程', 'heat_score': 96},
                {'id': 'claude-code', 'name': 'Claude Code', 'category': '编程', 'heat_score': 95},
                {'id': 'claude', 'name': 'Claude', 'category': '对话', 'heat_score': 94},
                {'id': 'deepseek', 'name': 'DeepSeek', 'category': '对话', 'heat_score': 93},
                {'id': 'dead-cursor', 'name': 'DeadCursor', 'category': '编程', 'link_status': 'dead'},
            ],
        )

        # 6 个短句，验证聚合为 2–3 句自然段而不是每句独立分段
        body_text = (
            'Anthropic 今日更新了面向开发者的编程工作流能力，重点强化长上下文多文件修改。'
            '实测显示在 Cursor 与 Claude Code 中调用 Claude Sonnet 5.6 完成复杂重构任务耗时显著下降。'
            '与此同时，DeepSeek 也公布了新一代低延迟推理方案以进一步压缩 API 成本。'
            '研发团队指出，规范化上下文与明确测试用例比单纯堆叠提示词更能提升 Agent 成功率。'
            '在开源生态中，越来越多团队开始将本地推理与云端旗舰模型混合编排。'
            '业内预计未来半年内自动化代码审查与回归测试将成为工程标配。'
        )
        page = gnp.build_page({
            'id': 'news-1',
            'title': 'Claude Code and Cursor coding benchmark with DeepSeek',
            'title_zh': 'Claude Code 与 Cursor 编程实测对比',
            'source': 'TechCrunch AI',
            'published': '2026-12-28T18:36:52',
            'url': 'https://example.com/post',
            'lang': 'en',
            'ai_summary': 'Anthropic 更新编程工作流，实测对比 Cursor、Claude Code 与 DeepSeek 在长上下文代码重构中的表现。',
            'content_zh': body_text,
        }, entity_linker=linker)

        fm_raw = page.split('+++\n', 2)[1]
        fm = tomllib.loads(fm_raw)
        params = fm['params']
        self.assertEqual(params['datePublished'], '2026-12-28T18:36:52+08:00')
        self.assertEqual(params['original_url'], 'https://example.com/post')
        self.assertEqual(params['source'], 'TechCrunch AI')
        self.assertIn('AI编程', params['tags'])
        self.assertEqual(params['primary_tag'], params['tags'][0])
        self.assertGreater(params['word_count'], 100)

        # 验证 related_models ("Name|URL|Meta|tab") 与 related_tools ("id|Name|Category") 契约
        self.assertGreaterEqual(len(params['related_models']), 1)
        self.assertLessEqual(len(params['related_models']), 3)
        for entry in params['related_models']:
            parts = entry.split('|')
            self.assertEqual(len(parts), 4, f'Invalid related_models format: {entry}')
            self.assertTrue(parts[0] and parts[1].startswith('http'))
        self.assertTrue(any(e.startswith('Claude Sonnet 5.6|') and e.endswith('|coding') for e in params['related_models']))

        self.assertGreaterEqual(len(params['related_tools']), 2)
        self.assertLessEqual(len(params['related_tools']), 4)
        tool_ids = [e.split('|')[0] for e in params['related_tools']]
        self.assertIn('cursor', tool_ids)
        self.assertIn('claude-code', tool_ids)
        self.assertNotIn('dead-cursor', tool_ids)

        # 智能 seo_title（<=34字带 primary_tag）与来源归属 seo_description
        self.assertIn(f'｜{params["primary_tag"]} - AI热榜', fm['seo_title'])
        self.assertIn('来源：TechCrunch AI', fm['seo_description'])
        self.assertLessEqual(len(fm['seo_description']), 140)

        # 验证正文不是每句一行（6 句应聚合成 2–3 个段落）
        rendered_body = page.split(gnp.GENERATED_MARKER.strip(), 1)[1].split('## 🔗 原始来源', 1)[0].strip()
        paras = [p for p in rendered_body.split('\n\n') if p.strip()]
        self.assertGreaterEqual(len(paras), 2)
        self.assertLessEqual(len(paras), 3)

    def test_news_page_omits_tag_suffix_for_long_titles_and_avoids_ascii_false_matches(self):
        linker = gnp.EntityCrossLinker(
            models=[],
            tools=[{'id': 'cursor', 'name': 'Cursor', 'category': '编程', 'heat_score': 90}],
        )
        long_title = '这是一个超过三十四个字符的长标题用来验证搜索引擎标题不会因为追加标签而被截断显示'
        page = gnp.build_page({
            'id': 'long-title',
            'title': 'Precursor study about general tech',
            'title_zh': long_title,
            'source': '量子位',
            'lang': 'zh',
            'ai_summary': '这是一篇讨论 precursor 技术的行业文章，与编辑器无关。',
            'tags': ['行业与安全'],
        }, entity_linker=linker)
        fm = tomllib.loads(page.split('+++\n', 2)[1])
        self.assertEqual(fm['seo_title'], f'{long_title} - AI热榜')
        # "precursor" 不应误匹配 "cursor"
        self.assertEqual(fm['params']['related_tools'], [])


if __name__ == '__main__':
    unittest.main()
