import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import generate_search_index as gsi

ROOT = Path(__file__).resolve().parents[1]


class SearchIndexTests(unittest.TestCase):
    def _generate(self, files):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        data_dir = root / 'data'
        data_dir.mkdir(parents=True, exist_ok=True)
        for name, payload in files.items():
            (data_dir / name).write_text(
                json.dumps(payload, ensure_ascii=False), encoding='utf-8'
            )
        output = root / 'site' / 'static' / 'search-index.json'
        tools_full = root / 'site' / 'static' / 'tools-full.json'
        # 两个输出路径都要 isolate：漏掉任何一个都会把仓库里的真实产物写坏
        with mock.patch.object(gsi, 'DATA_DIR', data_dir), \
                mock.patch.object(gsi, 'OUTPUT', output), \
                mock.patch.object(gsi, 'TOOLS_FULL_OUTPUT', tools_full):
            gsi.generate_search_index()
        return json.loads(output.read_text(encoding='utf-8'))

    def test_drops_heavy_fields_and_keeps_search_fields(self):
        index = self._generate({
            'news.json': [{
                'id': 'n1',
                'title': '标题',
                'summary': '摘要',
                'source': '来源',
                'published': '2026-01-01',
                'url': 'https://example.com/a',
                'ai_summary': 'AI 摘要',
                'tags': ['大模型发布', 'AI编程', '多余第三标签'],
                # 这些字段让 news.json 涨到 35MB，绝不能进索引
                'content_text': 'x' * 5000,
                'content_excerpt': 'y' * 5000,
                'content_zh': 'z' * 5000,
            }],
        })
        news = index['news'][0]
        self.assertEqual(news['title'], '标题')
        self.assertEqual(news['id'], 'n1')
        self.assertEqual(news['tags'], ['大模型发布', 'AI编程'])
        for heavy in ('content_text', 'content_excerpt', 'content_zh'):
            self.assertNotIn(heavy, news)

    def test_skips_empty_values_and_false_booleans_while_preserving_zero_prices(self):
        index = self._generate({
            'tools.json': [
                {'id': 't1', 'name': '工具', 'description': '', 'tags': [], 'pricing': None, 'legacy': False, 'heat_score': 88},
                {'id': 't2', 'name': '老工具', 'legacy': True, 'heat_score': 30},
            ],
            'models_curated.json': {
                'items': [{
                    'name': 'Free Model',
                    'provider': 'Open',
                    'in_usd': 0,
                    'out_usd': 0.0,
                    'iq': 45,
                    'ca': 42,
                    'is_cn': False,
                    'has_free': True,
                }],
            },
            'agents.json': [
                {'name': 'Claude Code', 'rank_score': 250000, 'stars': 0},
            ],
        })
        self.assertEqual(index['tools'][0], {'id': 't1', 'name': '工具', 'heat_score': 88})
        self.assertEqual(index['tools'][1], {'id': 't2', 'name': '老工具', 'heat_score': 30, 'legacy': True})
        model = index['models_curated'][0]
        self.assertEqual(model['in_usd'], 0)
        self.assertEqual(model['out_usd'], 0.0)
        self.assertEqual(model['iq'], 45)
        self.assertEqual(model['ca'], 42)
        self.assertTrue(model['has_free'])
        self.assertNotIn('is_cn', model)
        self.assertEqual(index['agents'][0]['rank_score'], 250000)

    def test_all_categories_present_even_when_data_missing(self):
        index = self._generate({})
        self.assertEqual(
            sorted(k for k in index if k != 'generated_at'),
            ['agents', 'models', 'models_curated', 'news', 'providers', 'tools'],
        )

    def test_includes_curated_models_and_providers_and_caps_payloads(self):
        index = self._generate({
            'models_curated.json': {
                'items': [{
                    'model_id': 'openai/gpt-6.2-cyber',
                    'name': 'GPT-6.2 Cyber',
                    'provider': 'OpenAI',
                    'category': 'top',
                    'badge': '综合王者',
                    'why': '主力模型',
                    'url': 'https://openrouter.ai/openai/gpt-6.2-cyber',
                    'meta': '1.1M 上下文',
                    'freshness': '2026-12-21',
                    'tags': ['文本'],
                    'source': 'OpenRouter',
                    'pricing_display': '$2/$8 / 1M',
                    'context_length': 1100000,
                    'in_usd': 2.0,
                    'out_usd': 8.0,
                    'iq': 61,
                    'ca': 58,
                    'icon_url': 'https://example.com/icon.png',
                }],
            },
            'providers.json': [{
                'id': 'xiaomi',
                'name': '小米 MiMo',
                'type': '国产',
                'provider_kind': 'model_author',
                'live_summary': '已收录 4 个模型',
                'url': 'https://platform.xiaomimimo.com?ref=A3JKSD',
                'pricing': '按量计费',
                'models': [f'M{i}' for i in range(10)],
                'latest_models': [f'L{i}' for i in range(10)],
                'icon_url': 'https://example.com/xiaomi.png',
            }],
            'news.json': [{
                'id': 'n-long',
                'title': 'Long news',
                'summary': 'A' * 400,
                'ai_summary': '中' * 400,
            }],
        })
        curated = index['models_curated'][0]
        self.assertEqual(curated['name'], 'GPT-6.2 Cyber')
        self.assertEqual(curated['pricing_display'], '$2/$8 / 1M')
        self.assertEqual(curated['in_usd'], 2.0)
        self.assertEqual(curated['out_usd'], 8.0)
        self.assertEqual(curated['iq'], 61)
        self.assertEqual(curated['ca'], 58)
        self.assertNotIn('icon_url', curated)

        prov = index['providers'][0]
        self.assertEqual(prov['name'], '小米 MiMo')
        self.assertEqual(len(prov['models']), 5)
        self.assertEqual(len(prov['latest_models']), 5)
        self.assertNotIn('icon_url', prov)

        news = index['news'][0]
        self.assertLessEqual(len(news['ai_summary']), gsi.NEWS_SUMMARY_MAX_CHARS)
        self.assertNotIn('summary', news)

    def test_strips_placeholders_and_media_boilerplate_from_both_summary_and_ai_summary(self):
        index = self._generate({
            'news.json': [
                {
                    'id': 'infoq-placeholder',
                    'title': 'InfoQ 文章',
                    'summary': '点击查看原文>',
                    'ai_summary': '点击查看原文>',
                },
                {
                    'id': 'infoq-fallback',
                    'title': 'InfoQ 有真摘要',
                    'summary': '这是一段有效的真实中文摘要内容。',
                    'ai_summary': '阅读全文',
                },
                {
                    'id': 'ifanr-tail',
                    'title': '爱范儿实测',
                    'summary': '实测内容很精彩。#欢迎关注爱范儿官方微信公众号：爱范儿（微信号：ifanr），更多精彩内容第一时间为您奉上。',
                    'ai_summary': '实测内容很精彩。#欢迎关注爱范儿官方微信公众号：爱范儿（微信号：ifanr），更多精彩内容第一时间为您奉上。',
                },
                {
                    'id': 'en-readmore',
                    'title': 'English stub',
                    'summary': 'Read more',
                    'ai_summary': 'Read more',
                },
            ],
        })
        n0, n1, n2, n3 = index['news']
        self.assertNotIn('summary', n0)
        self.assertNotIn('ai_summary', n0)
        self.assertNotIn('ai_summary', n1)
        self.assertEqual(n1['summary'], '这是一段有效的真实中文摘要内容。')
        self.assertEqual(n2['ai_summary'], '实测内容很精彩。')
        self.assertNotIn('#欢迎关注', n2['ai_summary'])
        self.assertNotIn('summary', n3)
        self.assertNotIn('ai_summary', n3)

    def test_news_deduplicates_summary_title_zh_and_url_when_redundant(self):
        index = self._generate({
            'news.json': [
                {
                    'id': 'zh-1',
                    'title': '国产大模型新进展',
                    'title_zh': '国产大模型新进展',
                    'summary': '原始摘要文本',
                    'ai_summary': '精简 AI 摘要',
                    'url': 'https://example.com/very/long/external/url',
                    'source': '量子位',
                    'published': '2026-12-29',
                },
                {
                    'id': 'en-1',
                    'title': 'OpenAI launches model',
                    'title_zh': 'OpenAI 发布新模型',
                    'summary': '只有原始摘要',
                    'url': 'https://example.com/en-post',
                    'source': 'TechCrunch AI',
                },
                {
                    'title': '无站内ID新闻',
                    'summary': '点击查看原文>',
                    'url': 'https://example.com/fallback',
                },
            ],
        })
        zh_item, en_item, no_id_item = index['news']
        # 中文同题去重 title_zh、有 ai_summary 去重 summary、有 id 去重外部 url
        self.assertEqual(zh_item['title'], '国产大模型新进展')
        self.assertNotIn('title_zh', zh_item)
        self.assertEqual(zh_item['ai_summary'], '精简 AI 摘要')
        self.assertNotIn('summary', zh_item)
        self.assertNotIn('url', zh_item)
        # 英文译文保留 title_zh，且无 ai_summary 时保留 summary
        self.assertEqual(en_item['title_zh'], 'OpenAI 发布新模型')
        self.assertEqual(en_item['summary'], '只有原始摘要')
        self.assertNotIn('url', en_item)
        # 无 id 时保留 url，占位摘要被清理
        self.assertEqual(no_id_item['url'], 'https://example.com/fallback')
        self.assertNotIn('summary', no_id_item)

    def test_shipped_search_index_includes_new_sections_is_clean_and_stays_under_750kb(self):
        path = ROOT / 'site' / 'static' / 'search-index.json'
        self.assertTrue(path.exists())
        self.assertLess(path.stat().st_size, 750 * 1024)
        raw = path.read_text(encoding='utf-8')
        self.assertNotIn('点击查看原文>', raw)
        self.assertNotIn('#欢迎关注', raw)
        payload = json.loads(raw)
        self.assertGreater(len(payload.get('models_curated') or []), 0)
        self.assertGreater(len(payload.get('providers') or []), 0)

    def test_supports_dict_wrapped_items(self):
        index = self._generate({
            'agents.json': {'items': [{'name': 'Agent', 'url': 'https://example.com'}]},
        })
        self.assertEqual(index['agents'][0]['name'], 'Agent')


class SearchIndexTemplateGuardTests(unittest.TestCase):
    """首页/搜索页内嵌完整 news.json 会让页面膨胀到 70MB，这里守住回归。"""

    TEMPLATES = ('index.html', '_default/search.html')

    def _read(self, name):
        return (ROOT / 'site' / 'layouts' / name).read_text(encoding='utf-8')

    def test_templates_do_not_inline_data_files(self):
        for name in self.TEMPLATES:
            text = self._read(name)
            for pattern in ('site.Data.news | jsonify', 'site.Data.tools | jsonify',
                            'site.Data.models | jsonify', 'site.Data.agents | jsonify'):
                self.assertNotIn(pattern, text, f'{name} 又把大数据内嵌进 HTML 了')

    def test_templates_load_search_index(self):
        for name in self.TEMPLATES:
            self.assertIn('search-index.json', self._read(name))
            self.assertIn('ensureSearchIndex', self._read(name))


class PageWeightGuardTests(unittest.TestCase):
    """守住两个曾经把页面撑大的回归点。"""

    def _list_template(self):
        return (ROOT / 'site' / 'layouts' / '_default' / 'list.html').read_text(encoding='utf-8')

    def _hugo_config(self):
        return (ROOT / 'site' / 'hugo.toml').read_text(encoding='utf-8')

    def test_news_list_only_renders_initial_pages_server_side(self):
        """4000+ 条新闻全量渲染会让 /news/ 达到 2MB 以上。"""
        text = self._list_template()
        self.assertIn('first $initialCount hugo.Data.news', text)
        self.assertNotIn('range $index, $item := hugo.Data.news', text)

    def test_news_list_falls_back_to_search_index(self):
        text = self._list_template()
        self.assertIn('ensureNewsIndex', text)
        self.assertIn('search-index.json', text)

    def test_news_index_carries_title_zh_for_later_pages(self):
        """翻页时用索引渲染，字段缺了会和首屏内容不一致。"""
        index = json.loads(
            (ROOT / 'site' / 'static' / 'search-index.json').read_text(encoding='utf-8')
        )
        self.assertGreater(sum(1 for x in index['news'] if x.get('title_zh')), 0)

    def test_hugo_config_disables_builtin_sitemap(self):
        """static/sitemap.xml（脚本生成的 sitemapindex）不能被 Hugo 自动 sitemap 覆盖。"""
        config = self._hugo_config()
        self.assertIn('disableKinds', config)
        top_level = []
        for line in config.splitlines():
            if line.lstrip().startswith('['):
                break
            top_level.append(line)
        self.assertIn('disableKinds', '\n'.join(top_level))


if __name__ == '__main__':
    unittest.main()
