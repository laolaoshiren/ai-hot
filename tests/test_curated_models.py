import json
import re
import unittest
from pathlib import Path

from scripts import generate_curated_models as gcm
from scripts.quality_gate import REQUIRED_MODEL_FAMILIES

ROOT = Path(__file__).resolve().parents[1]


class ResolveLatestOpenRouterIdTests(unittest.TestCase):
    """OpenRouter 的 :batch 是批量 API 变体，不是独立模型，任何槽位都不能选中。"""

    def _models(self, *entries):
        return {
            mid: {'id': mid, 'name': name, 'created': created}
            for mid, name, created in entries
        }

    def test_base_slot_skips_batch_variant(self):
        models = self._models(
            ('openai/gpt-6-astra:batch', 'OpenAI: GPT-6 Astra (batch)', 200),
            ('openai/gpt-6-astra', 'OpenAI: GPT-6 Astra', 100),
        )
        self.assertEqual(
            gcm.resolve_latest_openrouter_id(models, 'openai', 'gpt', 'base'),
            'openai/gpt-6-astra',
        )

    def test_pro_slot_skips_batch_variant(self):
        models = self._models(
            ('openai/gpt-6-astra-pro:batch', 'OpenAI: GPT-6 Astra Pro (batch)', 200),
            ('openai/gpt-6-astra-pro', 'OpenAI: GPT-6 Astra Pro', 100),
        )
        self.assertEqual(
            gcm.resolve_latest_openrouter_id(models, 'openai', 'gpt', 'pro'),
            'openai/gpt-6-astra-pro',
        )

    def test_returns_none_when_only_batch_exists(self):
        models = self._models(
            ('openai/gpt-6-astra:batch', 'OpenAI: GPT-6 Astra (batch)', 200),
        )
        self.assertIsNone(gcm.resolve_latest_openrouter_id(models, 'openai', 'gpt', 'base'))

    def test_picks_newest_standard_variant(self):
        models = self._models(
            ('openai/gpt-5', 'OpenAI: GPT-5', 100),
            ('openai/gpt-6-astra', 'OpenAI: GPT-6 Astra', 300),
        )
        self.assertEqual(
            gcm.resolve_latest_openrouter_id(models, 'openai', 'gpt', 'base'),
            'openai/gpt-6-astra',
        )

    def test_mini_token_does_not_reject_gemini_flagship(self):
        models = self._models(
            ('google/gemini-3.8-flash', 'Google: Gemini 3.8 Flash', 100),
            ('google/gemini-helium', 'Google: Gemini Helium', 200),
        )
        self.assertEqual(
            gcm.resolve_latest_openrouter_id(models, 'google', 'gemini', 'flagship'),
            'google/gemini-helium',
        )

    def test_newer_lower_iq_model_never_overwrites_higher_iq_recent_flagship(self):
        # 真实时间戳：2026-11-18 vs 2026-12-18（均在 180 天滚动窗口内）
        models = {
            'google/gemini-4-neon': {
                'id': 'google/gemini-4-neon',
                'name': 'Google: Gemini 4 Neon',
                'created': 1794960000,
                'pricing': {'prompt': '0.000003', 'completion': '0.000015'},
                'benchmarks': {'artificial_analysis': {'intelligence_index': 59, 'coding_agent_index': 59}},
            },
            'google/gemini-helium': {
                'id': 'google/gemini-helium',
                'name': 'Google: Gemini Helium',
                'created': 1797552000,
                'pricing': {'prompt': '0.0000015', 'completion': '0.0000075'},
                'benchmarks': {'artificial_analysis': {'intelligence_index': 55, 'coding_agent_index': 50}},
            },
        }
        picked = gcm.resolve_latest_openrouter_id(
            models, 'google', 'gemini', 'flagship',
            prefer_benchmark='intelligence_index',
        )
        self.assertEqual(picked, 'google/gemini-4-neon')

    def test_benchmark_recency_tie_break_prefers_newer_within_one_point(self):
        models = {
            'acme/alpha-pro': {
                'id': 'acme/alpha-pro',
                'name': 'Acme: Alpha Pro',
                'created': 1794000000,
                'benchmarks': {'artificial_analysis': {'intelligence_index': 50.0}},
            },
            'acme/alpha-next': {
                'id': 'acme/alpha-next',
                'name': 'Acme: Alpha Next',
                'created': 1797500000,
                'benchmarks': {'artificial_analysis': {'intelligence_index': 49.2}},
            },
        }
        self.assertEqual(
            gcm.resolve_latest_openrouter_id(
                models, 'acme', 'alpha', 'any',
                prefer_benchmark='intelligence_index',
            ),
            'acme/alpha-next',
        )

    def test_niche_or_unbenchmarked_later_model_never_overwrites_benchmarked_flagship(self):
        models = {
            'openai/gpt-6.3-astra': {
                'id': 'openai/gpt-6.3-astra',
                'name': 'OpenAI: GPT-6.3 Astra',
                'created': 1796947200,
                'pricing': {'prompt': '0.000008', 'completion': '0.00004'},
                'benchmarks': {'artificial_analysis': {'intelligence_index': 61, 'coding_agent_index': 55}},
            },
            'openai/gpt-6.2-cyber': {
                'id': 'openai/gpt-6.2-cyber',
                'name': 'OpenAI: GPT-6.2 Cyber',
                'created': 1797811200,
                'pricing': {'prompt': '0.00004', 'completion': '0.0002'},
                'benchmarks': {'artificial_analysis': {}},
            },
            'xiaomi/mimo-v2.6-pro': {
                'id': 'xiaomi/mimo-v2.6-pro',
                'name': 'Xiaomi: MiMo-V2.6-Pro',
                'created': 1789948800,
                'pricing': {'prompt': '0.000000435', 'completion': '0.00000087'},
                'benchmarks': {'artificial_analysis': {'intelligence_index': 27}},
            },
            'xiaomi/mimo-v2.6-flash-mopd': {
                'id': 'xiaomi/mimo-v2.6-flash-mopd',
                'name': 'Xiaomi: MiMo-V2.6-Flash-MOPD',
                'created': 1795392000,
                'pricing': {'prompt': '0.0000005', 'completion': '0.000001'},
                'benchmarks': {'artificial_analysis': {}},
            },
        }
        self.assertEqual(
            gcm.resolve_latest_openrouter_id(
                models, 'openai', 'gpt', 'base',
                prefer_benchmark='intelligence_index',
            ),
            'openai/gpt-6.3-astra',
        )
        self.assertEqual(
            gcm.resolve_latest_openrouter_id(
                models, 'xiaomi', 'mimo', 'any',
                prefer_benchmark='intelligence_index',
            ),
            'xiaomi/mimo-v2.6-pro',
        )

    def test_unbenchmarked_fallback_prefers_pro_tier_over_later_flash_mopd(self):
        models = {
            'tencent/hy4': {
                'id': 'tencent/hy4',
                'name': 'Tencent: Hy4',
                'created': 1793750400,
                'pricing': {'prompt': '0.000000417', 'completion': '0.00000125'},
            },
            'tencent/hy4.1-flash': {
                'id': 'tencent/hy4.1-flash',
                'name': 'Tencent: Hy4.1 Flash',
                'created': 1798070400,
                'pricing': {'prompt': '0.000000035', 'completion': '0.00000014'},
            },
        }
        self.assertEqual(
            gcm.resolve_latest_openrouter_id(
                models, 'tencent', 'hy', 'any',
                prefer_benchmark='intelligence_index',
            ),
            'tencent/hy4',
        )

    def test_global_top_iq_safety_net_adds_missing_non_superseded_and_skips_superseded(self):
        or_map = {
            'anthropic/claude-opus-5.6': {
                'id': 'anthropic/claude-opus-5.6', 'name': 'Anthropic: Claude Opus 5.6',
                'created': 1797811200, 'benchmarks': {'artificial_analysis': {'intelligence_index': 65}},
            },
            'anthropic/claude-opus-5.5': {
                'id': 'anthropic/claude-opus-5.5', 'name': 'Anthropic: Claude Opus 5.5',
                'created': 1790035200, 'benchmarks': {'artificial_analysis': {'intelligence_index': 55}},
            },
            'anthropic/claude-fable-5.2': {
                'id': 'anthropic/claude-fable-5.2', 'name': 'Anthropic: Claude Fable 5.2',
                'created': 1794182400, 'benchmarks': {'artificial_analysis': {'intelligence_index': 62}},
            },
            'google/gemini-4-neon': {
                'id': 'google/gemini-4-neon', 'name': 'Google: Gemini 4 Neon',
                'created': 1794960000, 'benchmarks': {'artificial_analysis': {'intelligence_index': 59}},
            },
            'google/gemini-helium': {
                'id': 'google/gemini-helium', 'name': 'Google: Gemini Helium',
                'created': 1797552000, 'benchmarks': {'artificial_analysis': {'intelligence_index': 55}},
            },
        }
        existing = [
            {'category': 'top', 'source': 'openrouter', 'id': 'anthropic/claude-opus-5.6'},
            {'category': 'top', 'source': 'openrouter', 'id': 'google/gemini-4-neon'},
        ]
        added = gcm.build_global_top_iq_safety_net_specs(or_map, existing, top_k=6)
        added_ids = [s['id'] for s in added]
        self.assertIn('anthropic/claude-fable-5.2', added_ids)
        self.assertIn('google/gemini-helium', added_ids)
        self.assertNotIn('anthropic/claude-opus-5.5', added_ids)

    def test_sort_curated_items_sorts_top_by_iq_desc_and_coding_by_ca_desc(self):
        items = [
            {'category': 'top', 'name': 'Mid', 'iq': 40, 'ca': 49, 'freshness': '2026-12-14'},
            {'category': 'top', 'name': 'Best', 'iq': 65, 'ca': 60, 'freshness': '2026-12-21'},
            {'category': 'top', 'name': 'Second', 'iq': 59, 'ca': 59, 'freshness': '2026-11-18'},
            {'category': 'coding', 'name': 'CodeB', 'iq': 37, 'ca': 47, 'freshness': '2026-12-17'},
            {'category': 'coding', 'name': 'CodeA', 'iq': 59, 'ca': 57, 'freshness': '2026-12-21'},
        ]
        ordered = gcm.sort_curated_items(items)
        self.assertEqual([x['name'] for x in ordered if x['category'] == 'top'], ['Best', 'Second', 'Mid'])
        self.assertEqual([x['name'] for x in ordered if x['category'] == 'coding'], ['CodeA', 'CodeB'])

    def test_day0_unbenchmarked_major_flagship_surfaces_in_watch_without_hijacking_top(self):
        or_map = {
            'openai/gpt-6.3-astra': {
                'id': 'openai/gpt-6.3-astra', 'name': 'OpenAI: GPT-6.3 Astra',
                'created': 1796947200,
                'pricing': {'prompt': '0.000008', 'completion': '0.00004'},
                'architecture': {'output_modalities': ['text']},
                'benchmarks': {'artificial_analysis': {'intelligence_index': 61}},
            },
            'openai/gpt-7-frontier': {
                'id': 'openai/gpt-7-frontier', 'name': 'OpenAI: GPT-7 Frontier',
                'created': 1797984000,
                'pricing': {'prompt': '0.000006', 'completion': '0.00003'},
                'architecture': {'output_modalities': ['text']},
                'benchmarks': {'artificial_analysis': {}},
            },
            'openai/gpt-6.2-cyber': {
                'id': 'openai/gpt-6.2-cyber', 'name': 'OpenAI: GPT-6.2 Cyber',
                'created': 1798000000,
                'pricing': {'prompt': '0.00004', 'completion': '0.0002'},
                'architecture': {'output_modalities': ['text']},
                'benchmarks': {'artificial_analysis': {}},
            },
        }
        # top 槽位仍保持已验证的基准第一名
        top_pick = gcm.resolve_latest_openrouter_id(
            or_map, 'openai', 'gpt', 'base', prefer_benchmark='intelligence_index',
        )
        self.assertEqual(top_pick, 'openai/gpt-6.3-astra')
        # watch 自动发现立刻捕获 Day-0 新发主力，且忽略 cyber 垂类
        auto = gcm.build_auto_discovery_specs(or_map)
        auto_ids = [s['id'] for s in auto]
        self.assertIn('openai/gpt-7-frontier', auto_ids)
        self.assertNotIn('openai/gpt-6.2-cyber', auto_ids)

    def test_curated_specs_have_no_hardcoded_openrouter_versions_or_dates(self):
        for spec in gcm.CURATED_ITEMS:
            self.assertNotEqual(spec.get('source'), 'openrouter', f'发现写死 OpenRouter ID: {spec}')
            self.assertNotEqual(spec.get('source'), 'huggingface', f'发现写死 HF URL: {spec}')
            blob = f"{spec.get('why', '')} {spec.get('why_role', '')}"
            self.assertIsNone(re.search(r'202\d-\d{2}', blob), f'发现写死日期文案: {blob}')

    def test_hf_dynamic_selector_skips_gguf_and_picks_official_flagship(self):
        hf_map = {
            'https://huggingface.co/unsloth/Qwen4-35B-GGUF': {
                'name': 'unsloth/Qwen4-35B-GGUF', 'author': 'unsloth', 'likes': 9999,
                'pipeline_tag': 'text-generation', 'created_at': '2026-12-10T00:00:00Z',
            },
            'https://huggingface.co/Qwen/Qwen4-35B-A3B': {
                'name': 'Qwen/Qwen4-35B-A3B', 'author': 'Qwen', 'likes': 4500,
                'pipeline_tag': 'image-text-to-text', 'created_at': '2026-12-03T00:00:00Z',
            },
        }
        picked = gcm.resolve_latest_hf_url(hf_map, {'authors': ['qwen'], 'min_likes': 500})
        self.assertEqual(picked, 'https://huggingface.co/Qwen/Qwen4-35B-A3B')


class CleanNameTests(unittest.TestCase):
    def test_strips_arbitrary_provider_prefix(self):
        self.assertEqual(gcm.clean_name('OpenRouter: Fusion', 'OpenRouter'), 'Fusion')
        self.assertEqual(gcm.clean_name('StepFun: Step 3.7 Flash', 'StepFun'), 'Step 3.7 Flash')

    def test_keeps_name_without_prefix(self):
        self.assertEqual(gcm.clean_name('Kimi-K3', 'moonshotai'), 'Kimi-K3')

    def test_falls_back_to_known_prefix_list(self):
        self.assertEqual(gcm.clean_name('OpenAI: GPT-6 Astra'), 'GPT-6 Astra')


class CuratedOutputRegressionTests(unittest.TestCase):
    """守住已发布的精选榜：不再出现批量变体，也不残留 "<厂商>: " 前缀。"""

    def _items(self):
        path = ROOT / 'data' / 'models_curated.json'
        return json.loads(path.read_text(encoding='utf-8'))['items']

    def test_no_batch_variants(self):
        offenders = [i['name'] for i in self._items() if '(batch)' in i['name'] or ':batch' in i['url']]
        self.assertEqual(offenders, [])

    def test_no_uncooked_provider_prefix(self):
        offenders = [
            i['name'] for i in self._items()
            if re.match(r'^[A-Za-z0-9.\- ]+: ', i['name'])
        ]
        self.assertEqual(offenders, [])

    def test_no_duplicate_urls(self):
        urls = [i['url'] for i in self._items()]
        self.assertEqual(len(urls), len(set(urls)))

    def test_models_required_by_quality_gate_present(self):
        blobs = [f"{i['name']} {i['url']}".lower() for i in self._items()]
        for family_label, pattern in REQUIRED_MODEL_FAMILIES:
            self.assertTrue(
                any(re.search(pattern, b) for b in blobs),
                f'缺少 required 模型家族: {family_label}',
            )

    def test_top_category_sorted_by_iq_desc_and_google_flagship_is_highest_iq(self):
        items = self._items()
        top_items = [i for i in items if i.get('category') == 'top']
        self.assertGreaterEqual(len(top_items), 8)
        iqs = [i.get('iq') if i.get('iq') is not None else -1 for i in top_items]
        self.assertEqual(iqs, sorted(iqs, reverse=True))
        google_top = [i for i in top_items if i.get('provider') == 'Google']
        self.assertEqual(len(google_top), 1)
        self.assertGreaterEqual(google_top[0].get('iq') or 0, 59)


class FindSupersededItemsTests(unittest.TestCase):
    """写死 id 的条目不会自动跟进发版，检测要准确报出来且不误报。"""

    def _map(self, *entries):
        return {
            mid: {'id': mid, 'name': name, 'created': created}
            for mid, name, created in entries
        }

    def test_flags_same_product_line_newer_version(self):
        models = self._map(
            ('anthropic/claude-opus-4.8', 'Anthropic: Claude Opus 4.8', 100),
            ('anthropic/claude-opus-5', 'Anthropic: Claude Opus 5', 200),
        )
        items = [{'name': 'Claude Opus 4.8', 'url': 'https://openrouter.ai/anthropic/claude-opus-4.8'}]
        stale = gcm.find_superseded_items(items, models)
        self.assertEqual(len(stale), 1)
        self.assertIn('claude-opus-5', stale[0])

    def test_does_not_flag_different_product_line(self):
        # Kimi K2.7 Code 是编码专用线，K3 是通用线，不能算作它的新版
        models = self._map(
            ('moonshotai/kimi-k2.7-code', 'MoonshotAI: Kimi K2.7 Code', 100),
            ('moonshotai/kimi-k3', 'MoonshotAI: Kimi K3', 200),
        )
        items = [{'name': 'Kimi K2.7 Code', 'url': 'https://openrouter.ai/moonshotai/kimi-k2.7-code'}]
        self.assertEqual(gcm.find_superseded_items(items, models), [])

    def test_does_not_flag_batch_variant(self):
        models = self._map(
            ('openai/gpt-6-astra', 'OpenAI: GPT-6 Astra', 100),
            ('openai/gpt-6-astra:batch', 'OpenAI: GPT-6 Astra (batch)', 200),
        )
        items = [{'name': 'GPT-6 Astra', 'url': 'https://openrouter.ai/openai/gpt-6-astra'}]
        self.assertEqual(gcm.find_superseded_items(items, models), [])

    def test_ignores_non_openrouter_items(self):
        items = [{'name': 'Qwen3.8-27B', 'url': 'https://huggingface.co/Qwen/Qwen3.8-27B'}]
        self.assertEqual(gcm.find_superseded_items(items, {}), [])

    def test_upgrade_superseded_openrouter_specs_upgrades_and_skips_variants(self):
        openrouter_map = {
            'minimax/minimax-m3': {'id': 'minimax/minimax-m3', 'name': 'MiniMax: MiniMax M3', 'created': 100},
            'minimax/minimax-m4': {'id': 'minimax/minimax-m4', 'name': 'MiniMax: MiniMax M4', 'created': 200},
            'minimax/minimax-m4:batch': {'id': 'minimax/minimax-m4:batch', 'name': 'MiniMax: MiniMax M4 (batch)', 'created': 300},
            'minimax/minimax-m4:tee': {'id': 'minimax/minimax-m4:tee', 'name': 'MiniMax: MiniMax M4 (tee)', 'created': 400},
        }
        specs = [{'category': 'top', 'source': 'openrouter', 'id': 'minimax/minimax-m3'}]
        upgraded = gcm.upgrade_superseded_openrouter_specs(specs, openrouter_map)
        self.assertEqual(upgraded[0]['id'], 'minimax/minimax-m4')

    def test_current_shipped_list_has_no_superseded_entries(self):
        """守住已发布的榜单：不应再有同产品线的新版本可用。"""
        snapshot = json.loads(
            (ROOT / 'data' / 'openrouter_models_snapshot.json').read_text(encoding='utf-8')
        )
        models = snapshot if isinstance(snapshot, list) else snapshot.get('data', [])
        openrouter_map = {m['id']: m for m in models}
        items = json.loads(
            (ROOT / 'data' / 'models_curated.json').read_text(encoding='utf-8')
        )['items']
        self.assertEqual(gcm.find_superseded_items(items, openrouter_map), [])


if __name__ == '__main__':
    unittest.main()
