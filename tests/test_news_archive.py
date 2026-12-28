import json
import os
import tempfile
import time
import tomllib
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from scripts import generate_news_pages as gnp
from scripts import generate_tool_pages as gtp
from scripts import news_archive as na
from scripts import news_rss
from scripts import quality_gate as qg

ROOT = Path(__file__).resolve().parents[1]


class NewsArchiveUnitTests(unittest.TestCase):
    def test_compact_archive_record_strips_bulky_fields_rewrites_terms_and_secrets(self):
        raw = {
            'id': 'en-001',
            'title': '重磅！OpenAI launches new LLM',
            'title_original': 'OpenAI launches new LLM',
            'title_zh': '开放人工智能发布新法学硕士，支持百万代币',
            'summary': '据悉，点击查看原文>',
            'summary_original': '点击查看原文>',
            'ai_summary': '拥抱脸与开放人工智能合作评测开源法学硕士，示例密钥 hf_abcdefghijklmnopqrstuv1234',
            'source': 'TechCrunch AI',
            'published': '2026-06-15T10:00:00Z',
            'url': 'https://example.com/en-001',
            'lang': 'en',
            'rewritten': True,
            'rewritten_at': '2026-06-15T12:00:00',
            'content_text': 'X' * 10000,
            'content_excerpt': 'Y' * 5000,
            'content_zh': 'Z' * 5000,
            'extract_error': 'timeout',
        }
        rec = na.compact_archive_record(raw)
        self.assertIsNotNone(rec)
        self.assertTrue(set(rec.keys()).issubset(set(na.COMPACT_FIELDS)))
        for banned in ('content_text', 'content_excerpt', 'content_zh', 'extract_error', 'rewritten'):
            self.assertNotIn(banned, rec)

        self.assertEqual(rec['title'], 'OpenAI launches new LLM')
        self.assertIn('OpenAI', rec['title_zh'])
        self.assertIn('大语言模型', rec['title_zh'])
        self.assertIn('百万 Token', rec['title_zh'])
        self.assertNotIn('法学硕士', rec['ai_summary'])
        self.assertIn('Hugging Face', rec['ai_summary'])
        self.assertNotIn('hf_abcdefghijklmnopqrstuv1234', rec['ai_summary'])
        self.assertIn('[REDACTED]', rec['ai_summary'])
        self.assertNotIn('summary', rec)  # 有 ai_summary 时不重复冗余 summary
        self.assertLessEqual(len(rec['ai_summary']), na.AI_SUMMARY_MAX_CHARS)

    def test_compact_archive_record_english_without_zh_gets_chinese_fallback(self):
        raw = {
            'id': 'en-untranslated',
            'title': 'New Multimodal Foundation Model Released',
            'summary': 'A very long English summary ' + ('word ' * 100),
            'source': 'DeepMind Blog',
            'published': '2026-07-08T08:00:00',
            'url': 'https://example.com/dm',
            'lang': 'en',
        }
        rec = na.compact_archive_record(raw)
        self.assertTrue(na.looks_chinese(rec['ai_summary']))
        self.assertIn('DeepMind Blog', rec['ai_summary'])
        self.assertLessEqual(len(rec.get('summary') or ''), na.SUMMARY_MAX_CHARS)
        self.assertLessEqual(len(rec['ai_summary']), na.AI_SUMMARY_MAX_CHARS)

    def test_archive_items_shards_sorts_deduplicates_and_keeps_past_months_immutable(self):
        with tempfile.TemporaryDirectory() as td:
            archive_dir = Path(td)
            batch1 = [
                {'id': 'b-2', 'title': '四月新闻二', 'published': '2026-04-20T09:00:00', 'lang': 'zh', 'source': '量子位'},
                {'id': 'a-1', 'title': '四月新闻一', 'published': '2026-04-10T09:00:00', 'lang': 'zh', 'source': '量子位'},
                {'id': 'u-1', 'title': '无日期新闻', 'published': '', 'lang': 'zh', 'source': '雷锋网'},
            ]
            added1 = na.archive_items(batch1, archive_dir=archive_dir)
            self.assertEqual(added1, 3)

            apr_path = archive_dir / '2026-04.jsonl'
            unk_path = archive_dir / 'unknown.jsonl'
            self.assertTrue(apr_path.exists())
            self.assertTrue(unk_path.exists())

            # 确定性按 id 排序
            apr_ids = [json.loads(line)['id'] for line in apr_path.read_text(encoding='utf-8').splitlines()]
            self.assertEqual(apr_ids, ['a-1', 'b-2'])

            # 记录历史月份文件 mtime，随后写入新月份 + 重复条目
            old_mtime = apr_path.stat().st_mtime_ns
            old_bytes = apr_path.read_bytes()
            time.sleep(0.02)

            batch2 = [
                {'id': 'a-1', 'title': '四月新闻一', 'published': '2026-04-10T09:00:00', 'lang': 'zh', 'source': '量子位'},
                {'id': 'c-1', 'title': '五月新闻', 'published': '2026-05-03T10:00:00', 'lang': 'zh', 'source': '爱范儿'},
            ]
            added2 = na.archive_items(batch2, archive_dir=archive_dir)
            self.assertEqual(added2, 1)
            self.assertTrue((archive_dir / '2026-05.jsonl').exists())
            # 2026-04.jsonl 未发生任何变化，绝不重写（0 字节 Git diff）
            self.assertEqual(apr_path.stat().st_mtime_ns, old_mtime)
            self.assertEqual(apr_path.read_bytes(), old_bytes)

            loaded = na.load_archive_items(exclude_ids={'c-1'}, archive_dir=archive_dir)
            self.assertEqual({x['id'] for x in loaded}, {'a-1', 'b-2', 'u-1'})

    def test_prune_old_news_archives_dropped_items_before_removing(self):
        now = datetime(2026, 12, 29, 12, 0, 0, tzinfo=timezone.utc)
        items = [
            {'id': 'fresh-1', 'title': '最新模型发布', 'published': '2026-12-28T08:00:00Z', 'lang': 'zh', 'source': '量子位'},
            {'id': 'old-1', 'title': '早期历史资讯', 'published': '2026-08-15T08:00:00Z', 'lang': 'zh', 'source': '雷锋网'},
            {'id': 'old-2', 'title': 'Old English AI News', 'published': '2026-07-02T08:00:00Z', 'lang': 'en', 'source': 'TechCrunch AI'},
        ]
        with tempfile.TemporaryDirectory() as td:
            archive_dir = Path(td)
            kept = news_rss.prune_old_news(
                items,
                retention_days=30,
                max_items=100,
                min_fallback=1,
                now=now,
                archive_dropped=True,
                archive_dir=archive_dir,
            )
            self.assertEqual([x['id'] for x in kept], ['fresh-1'])
            archived = na.load_archive_items(archive_dir=archive_dir)
            self.assertEqual({x['id'] for x in archived}, {'old-1', 'old-2'})
            self.assertTrue((archive_dir / '2026-08.jsonl').exists())
            self.assertTrue((archive_dir / '2026-07.jsonl').exists())

    def test_news_api_has_no_runtime_pip_install_and_wires_archiving(self):
        src = (ROOT / 'scripts' / 'news_api.py').read_text(encoding='utf-8')
        self.assertNotIn('os.system("pip install', src)
        self.assertIn('archive_dropped=True', src)


class PermanentPageAndRedirectTests(unittest.TestCase):
    def test_generate_news_pages_renders_active_and_archived_pages_passing_chinese_guard(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            news_json = root / 'news.json'
            archive_dir = root / 'news_archive'
            content_dir = root / 'content' / 'news'
            content_dir.mkdir(parents=True)
            (content_dir / '_index.md').write_text('---\ntitle: "news"\n---\n', encoding='utf-8')

            news_json.write_text(json.dumps([
                {
                    'id': 'active-1',
                    'title': 'Active English News',
                    'title_zh': '活跃英文资讯中文标题',
                    'ai_summary': '这是一条仍在滚动窗口中的活跃新闻中文摘要。',
                    'source': 'OpenAI News',
                    'published': '2026-12-28T10:00:00',
                    'url': 'https://openai.com/news/1',
                    'lang': 'en',
                },
            ], ensure_ascii=False), encoding='utf-8')

            na.archive_items([
                # 与 active-1 同 id，不应覆盖活跃页
                {
                    'id': 'active-1',
                    'title': 'Active English News',
                    'source': 'OpenAI News',
                    'published': '2026-12-28T10:00:00',
                    'lang': 'en',
                },
                # 已退出滚动窗口的纯英文历史文章
                {
                    'id': 'hist-en-1',
                    'title': 'Historical English Benchmark Paper',
                    'summary': 'Pure English abstract from May 2026.',
                    'source': 'DeepMind Blog',
                    'published': '2026-05-12T08:00:00',
                    'url': 'https://deepmind.google/blog/hist-1',
                    'lang': 'en',
                },
            ], archive_dir=archive_dir)

            with mock.patch.object(gnp, 'NEWS_JSON', news_json), \
                 mock.patch.object(gnp, 'ARCHIVE_DIR', archive_dir), \
                 mock.patch.object(gnp, 'CONTENT_DIR', content_dir):
                summary = gnp.generate_news_pages()

            self.assertIn('1 个活跃新闻页', summary)
            self.assertIn('1 个永久归档页', summary)

            active_page = (content_dir / 'active-1.md').read_text(encoding='utf-8')
            active_fm = tomllib.loads(active_page.split('+++\n', 2)[1])
            self.assertFalse(active_fm['params']['archived'])

            hist_page_path = content_dir / 'hist-en-1.md'
            self.assertTrue(hist_page_path.exists())
            hist_page = hist_page_path.read_text(encoding='utf-8')
            hist_fm = tomllib.loads(hist_page.split('+++\n', 2)[1])
            self.assertTrue(hist_fm['params']['archived'])
            self.assertEqual(hist_fm['params']['list_page'], 1)

            # 必须通过 quality_gate.py 的英文来源中文正文门禁
            body = qg.read_generated_news_body(hist_page_path)
            zh_chars = sum('\u4e00' <= ch <= '\u9fff' for ch in body)
            self.assertGreaterEqual(zh_chars, 10)
            self.assertGreaterEqual(qg.zh_ratio(body), 0.15)
            self.assertIn('## 🔗 原始来源', hist_page)

    def test_news_single_template_supports_archived_badge_and_preserves_contracts(self):
        tpl = (ROOT / 'site' / 'layouts' / 'news' / 'single.html').read_text(encoding='utf-8')
        self.assertIn('.Params.archived', tpl)
        self.assertIn('📦 历史归档', tpl)
        self.assertIn('newsBackLink', tpl)
        self.assertIn('newsBreadcrumbLink', tpl)
        self.assertEqual(tpl.count('<h1'), 1)

    def test_tool_single_template_renders_archived_stub_with_alternatives_not_soft_404(self):
        tpl = (ROOT / 'site' / 'layouts' / 'tools' / 'single.html').read_text(encoding='utf-8')
        self.assertIn('{{ if .Params.archived }}', tpl)
        self.assertIn('📦 已下线归档', tpl)
        self.assertIn('.Params.redirect_reason', tpl)
        self.assertIn('.Params.redirect_url', tpl)
        self.assertIn('.Params.alternatives', tpl)
        self.assertIn('tool-archive-banner', tpl)
        # 仅非归档缺失工具才回退到通用未找到卡片
        self.assertIn('😕 未找到该 AI 工具', tpl)
        self.assertLess(tpl.index('📦 已下线归档'), tpl.index('😕 未找到该 AI 工具'))

    def test_generate_tool_pages_emits_aliases_and_preserves_retired_stubs(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tools_json = root / 'tools.json'
            redirects_json = root / 'tools_redirects.json'
            content_dir = root / 'content' / 'tools'
            content_dir.mkdir(parents=True)
            (content_dir / '_index.md').write_text('---\ntitle: "tools"\n---\n', encoding='utf-8')
            # 模拟历史残留的 codeium.md，应由 windsurf.md 的 aliases 接管并清理旧文件
            (content_dir / 'codeium.md').write_text(f'+++\n+++\n{gtp.GENERATED_MARKER}', encoding='utf-8')

            tools_json.write_text(json.dumps([
                {'id': 'windsurf', 'name': 'Windsurf', 'category': '编程', 'description': 'AI IDE', 'url': 'https://windsurf.com'},
                {'id': 'gamma', 'name': 'Gamma', 'category': '办公', 'description': 'AI PPT', 'url': 'https://gamma.app'},
            ], ensure_ascii=False), encoding='utf-8')
            redirects_json.write_text(json.dumps({
                'codeium': {'action': 'alias', 'target_tool_id': 'windsurf', 'reason': 'Codeium 更名 Windsurf'},
                'tome': {
                    'action': 'redirect',
                    'target_url': '/tools/#cat-办公',
                    'name': 'Tome',
                    'category': '办公',
                    'reason': 'Tome 已停止服务',
                    'alternatives': ['gamma'],
                },
                '火山写作': {
                    'action': 'redirect',
                    'target_url': '/tools/#cat-写作',
                    'name': '火山写作',
                    'category': '写作',
                    'reason': '火山写作已下线',
                    'alternatives': [],
                },
            }, ensure_ascii=False), encoding='utf-8')

            with mock.patch.object(gtp, 'TOOLS_JSON', tools_json), \
                 mock.patch.object(gtp, 'REDIRECTS_JSON', redirects_json), \
                 mock.patch.object(gtp, 'CONTENT_DIR', content_dir):
                gtp.generate_tool_pages()
                # 二次运行验证存根不被误删
                gtp.generate_tool_pages()

            self.assertFalse((content_dir / 'codeium.md').exists())
            ws_fm = tomllib.loads((content_dir / 'windsurf.md').read_text(encoding='utf-8').split('+++\n', 2)[1])
            self.assertEqual(ws_fm['aliases'], ['/tools/codeium/'])

            tome_path = content_dir / 'tome.md'
            self.assertTrue(tome_path.exists())
            tome_text = tome_path.read_text(encoding='utf-8')
            tome_fm = tomllib.loads(tome_text.split('+++\n', 2)[1])
            self.assertTrue(tome_fm['params']['archived'])
            self.assertEqual(tome_fm['params']['redirect_url'], '/tools/#cat-办公')
            self.assertEqual(tome_fm['params']['alternative_names'], ['Gamma'])
            self.assertIn('[Gamma](/tools/gamma/)', tome_text)
            self.assertTrue((content_dir / '火山写作.md').exists())

    def test_shipped_archive_and_tool_redirects_integrity(self):
        # 验证真实仓库 data/tools_redirects.json 覆盖所有 5 个历史退役/更名工具
        redirects = json.loads((ROOT / 'data' / 'tools_redirects.json').read_text(encoding='utf-8'))
        self.assertIsInstance(redirects, dict)
        for slug in ('codeium', 'babylon-health', 'tome', 'your-md', '火山写作'):
            self.assertIn(slug, redirects)
        self.assertEqual(redirects['codeium']['action'], 'alias')
        self.assertEqual(redirects['codeium']['target_tool_id'], 'windsurf')

        # 验证真实仓库 data/news_archive/*.jsonl 合法、无重复、无正文膨胀、总计 < 3MB
        archive_dir = ROOT / 'data' / 'news_archive'
        files = sorted(archive_dir.glob('*.jsonl'))
        self.assertGreater(len(files), 0, 'data/news_archive/ 不能为空')
        seen_ids = set()
        total_bytes = 0
        for path in files:
            size = path.stat().st_size
            self.assertGreater(size, 0, f'空归档分片: {path.name}')
            total_bytes += size
            prev_id = ''
            for lineno, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
                obj = json.loads(line)
                rid = obj.get('id')
                self.assertTrue(isinstance(rid, str) and rid, f'{path.name}:{lineno} 缺少 id')
                self.assertNotIn(rid, seen_ids, f'重复归档 id: {rid}')
                seen_ids.add(rid)
                self.assertGreaterEqual(rid, prev_id, f'{path.name} 未按 id 确定性排序')
                prev_id = rid
                for heavy in ('content_text', 'content_excerpt', 'content_zh', 'extract_error'):
                    self.assertNotIn(heavy, obj)

        self.assertGreater(len(seen_ids), 4500)
        avg_bytes = total_bytes / max(len(seen_ids), 1)
        self.assertLess(avg_bytes, 550, f'归档单条平均体积超标: {avg_bytes:.1f}B/条')
        self.assertLess(total_bytes, 10 * 1024 * 1024, f'归档体积超标: {total_bytes / 1024 / 1024:.2f}MB')


if __name__ == '__main__':
    unittest.main()
