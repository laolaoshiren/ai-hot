import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import update_readme_links as readme_mod

SAMPLE = (
    '[![工具](https://img.shields.io/badge/工具-171-orange)](https://aihot.bt199.com/tools/) '
    '[![模型](https://img.shields.io/badge/模型-87-lightgrey)](https://aihot.bt199.com/models/) '
    '[![Agent](https://img.shields.io/badge/Agent-52-purple)](https://aihot.bt199.com/agents/) '
    '[![新闻](https://img.shields.io/badge/新闻-151-red)](https://aihot.bt199.com/news/)'
    '\n\n- [🛠️ AI工具（171）](https://aihot.bt199.com/tools/)'
    '\n- [🧠 AI模型（87）](https://aihot.bt199.com/models/)'
    '\n- [🤖 AI Agent（52）](https://aihot.bt199.com/agents/)'
    '\n- [📰 AI新闻（151）](https://aihot.bt199.com/news/)'
    '\n- [🏢 AI提供商（22）](https://aihot.bt199.com/providers/)'
)


class ReadmeCountSyncTests(unittest.TestCase):
    def _sync(self, counts):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        data_dir = Path(tmp.name)
        for filename, total in counts.items():
            items = [{'id': f'{filename}-{i}'} for i in range(total)]
            (data_dir / filename).write_text(
                json.dumps(items, ensure_ascii=False), encoding='utf-8'
            )
        with mock.patch.object(readme_mod, 'DATA_DIR', data_dir):
            return readme_mod._sync_counts(SAMPLE)

    def test_badges_and_category_entries_use_live_counts(self):
        text = self._sync({
            'tools.json': 3,
            'models.json': 12,
            'agents.json': 7,
            'news.json': 250,
            'providers.json': 5,
        })
        self.assertIn('badge/工具-3-orange', text)
        self.assertIn('badge/模型-12-lightgrey', text)
        self.assertIn('badge/Agent-7-purple', text)
        self.assertIn('badge/新闻-250-red', text)
        self.assertIn('AI工具（3）', text)
        self.assertIn('AI模型（12）', text)
        self.assertIn('AI Agent（7）', text)
        self.assertIn('AI新闻（250）', text)
        self.assertIn('AI提供商（5）', text)
        # 旧数字不能残留
        for stale in ('badge/模型-87', 'AI模型（87）', 'badge/新闻-151', 'AI新闻（151）'):
            self.assertNotIn(stale, text)

    def test_keeps_links_and_non_count_text(self):
        text = self._sync({'tools.json': 1})
        self.assertIn('](https://aihot.bt199.com/tools/)', text)
        # 未提供数据文件的分类保持原样，不会被清空
        self.assertIn('AI模型（87）', text)

    def test_supports_dict_wrapped_items(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        data_dir = Path(tmp.name)
        (data_dir / 'tools.json').write_text(
            json.dumps({'items': [{'id': 'a'}, {'id': 'b'}]}), encoding='utf-8'
        )
        with mock.patch.object(readme_mod, 'DATA_DIR', data_dir):
            text = readme_mod._sync_counts(SAMPLE)
        self.assertIn('badge/工具-2-orange', text)
        self.assertIn('AI工具（2）', text)

    def test_auto_syncs_model_radar_table_daily_tools_and_keywords_sections(self):
        template = (
            '🕐 **最近更新**：2026-01-01 00:00:00\n\n'
            '## 🏆 前沿大模型实时雷达 & 选型决策台\n\nold\n\n'
            '## 🔥 今日热点\n\nold\n\n'
            '## 🤖 AI 简报\n\nold\n\n'
            '## ⭐ 今日精选\n\n文心一言\n\n'
            '## 📈 热度飙升\n\nold\n\n'
            '## 🛠️ 值得先看的工具\n\nCodeium\n\n'
            '## 🔑 热搜关键词\n\nold\n'
        )
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            data_dir = root / 'data'
            data_dir.mkdir()
            readme = root / 'README.md'
            readme.write_text(template, encoding='utf-8')
            (data_dir / 'meta.json').write_text(json.dumps({'last_update': '2026-12-29 08:00:00'}), encoding='utf-8')
            (data_dir / 'hot.json').write_text(json.dumps({'items': [{
                'type': 'news',
                'title_zh': '热点新闻',
                'ai_summary': '有效热点摘要内容。#欢迎关注某公众号',
                'internal_url': 'https://aihot.bt199.com/news/1/',
            }]}, ensure_ascii=False), encoding='utf-8')
            (data_dir / 'briefing.json').write_text(json.dumps({'date': '2026-12-29', 'content': '今日简报', 'news_count': 10, 'emoji': '⚡'}), encoding='utf-8')
            (data_dir / 'rising.json').write_text(json.dumps({'items': [{'name': 'RiseRepo', 'url': 'https://github.com/a/b', 'reason': '飙升'}]}), encoding='utf-8')
            (data_dir / 'daily.json').write_text(json.dumps({'spotlight': {'id': 'cursor', 'name': 'Cursor', 'type': 'tool', 'category': '编程', 'pricing': '免费+Pro', 'description': 'AI 编辑器'}}), encoding='utf-8')
            (data_dir / 'models_curated.json').write_text(json.dumps({
                'usd_cny': 7.25,
                'items': [{
                    'category': 'top',
                    'name': 'Model-X',
                    'provider': 'OpenAI',
                    'badge': '旗舰',
                    'meta': '1M 上下文',
                    'in_usd': 4.0,
                    'out_usd': 20.0,
                    'iq': 65,
                    'ca': 60,
                    'freshness': '2026-12-25',
                    'why': '综合最强',
                    'url': 'https://example.com/m',
                }],
            }, ensure_ascii=False), encoding='utf-8')
            (data_dir / 'tools.json').write_text(json.dumps([
                {'id': 'dead-tool', 'name': 'DeadTool', 'category': '编程', 'description': '死链工具', 'pricing': '免费', 'featured': True, 'heat_score': 999, 'score': 999, 'link_status': 'dead'},
                {'id': 'windsurf', 'name': 'Windsurf', 'category': '编程', 'description': 'AI IDE', 'pricing': '免费 + Pro', 'featured': True, 'heat_score': 90, 'score': 90},
            ]), encoding='utf-8')
            (data_dir / 'seo.json').write_text(json.dumps({'hot_keywords': ['claude code', '豆包']}), encoding='utf-8')

            with mock.patch.object(readme_mod, 'DATA_DIR', data_dir), \
                 mock.patch.object(readme_mod, 'README', readme), \
                 mock.patch.object(readme_mod, 'HOT', data_dir / 'hot.json'), \
                 mock.patch.object(readme_mod, 'BRIEFING', data_dir / 'briefing.json'), \
                 mock.patch.object(readme_mod, 'RISING', data_dir / 'rising.json'), \
                 mock.patch.object(readme_mod, 'META', data_dir / 'meta.json'):
                readme_mod.update_readme_links()

            result = readme.read_text(encoding='utf-8')

        self.assertIn('## 🏆 前沿大模型实时雷达 & 选型决策台', result)
        self.assertIn('[Model-X](https://example.com/m)', result)
        self.assertIn('$4/$20 (¥29/¥145)', result)
        self.assertIn('IQ 65 / 编码 60', result)
        self.assertIn('https://aihot.bt199.com/models/?tab=coding', result)
        self.assertIn('[Cursor](https://aihot.bt199.com/tools/cursor/)', result)
        self.assertNotIn('文心一言', result)
        self.assertNotIn('#欢迎关注', result)
        self.assertIn('[Windsurf](https://aihot.bt199.com/tools/windsurf/)', result)
        self.assertIn('[claude code](https://aihot.bt199.com/search/?q=claude%20code)', result)
        self.assertIn('[豆包](https://aihot.bt199.com/search/?q=%E8%B1%86%E5%8C%85)', result)
        # 活链优先于死链排在前面
        self.assertLess(result.index('Windsurf'), result.index('DeadTool'))

    def test_shipped_readme_leads_with_model_radar_and_preserves_affiliate_links(self):
        readme_text = (Path(__file__).resolve().parents[1] / 'README.md').read_text(encoding='utf-8')
        self.assertIn('## 🏆 前沿大模型实时雷达 & 选型决策台', readme_text)
        self.assertLess(
            readme_text.index('## 🏆 前沿大模型实时雷达 & 选型决策台'),
            readme_text.index('## 🔥 今日热点'),
        )
        for url in (
            'https://platform.xiaomimimo.com?ref=A3JKSD',
            'https://zenmux.ai/invite/16U6FF',
            'https://cloud.siliconflow.cn/i/Ngl1oB14',
            'https://volcengine.com/L/A3Cm9GB_3J4/',
            'https://aihot.bt199.com/llms.txt',
            'https://aihot.bt199.com/llms-full.txt',
            'https://aihot.bt199.com/api/summary.json',
            'https://aihot.bt199.com/models-live.json',
        ):
            self.assertIn(url, readme_text)
        self.assertNotIn('**[文心一言]', readme_text)
        self.assertNotIn('[Codeium](https://aihot.bt199.com/tools/codeium/)', readme_text)
        self.assertNotIn('#欢迎关注', readme_text)


if __name__ == '__main__':
    unittest.main()
