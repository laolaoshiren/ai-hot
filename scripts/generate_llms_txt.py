#!/usr/bin/env python3
"""生成面向 AI 搜索引擎与大模型的 GEO 发现产物。

输出三份自动维护的静态文件（均在 site/static/ 下，纯 Python 标准库实现）：
  site/static/llms.txt          遵循 llmstxt.org 规范的站点核心索引（6 大场景推荐、USD/RMB 报价、30 天上新、国内直连）
  site/static/llms-full.txt     结构化全站知识摘要（模型对比表、场景推荐、分类工具、Agent、提供商、热点），严格 < 500KB
  site/static/api/summary.json  机器可读的结构化 JSON 快照（含 6 场景推荐、30 天上新、国内直连 API 指南）
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

try:
    from scripts import common as _common
except ModuleNotFoundError:
    import common as _common

_common.configure_utf8_stdout()

ROOT = _common.ROOT
DATA_DIR = _common.DATA_DIR
SITE_STATIC = ROOT / 'site' / 'static'
LLMS_TXT = SITE_STATIC / 'llms.txt'
LLMS_FULL_TXT = SITE_STATIC / 'llms-full.txt'
SUMMARY_JSON = SITE_STATIC / 'api' / 'summary.json'

BASE_URL = 'https://aihot.bt199.com'
SH_TZ = _common.SH_TZ
DEFAULT_USD_CNY = 7.25

# llms-full.txt 硬体积预算（严格小于 500KB，留足安全余量便于 LLM 抓取器一次完整读取）
MAX_FULL_BYTES = 450 * 1024

_PRICE_PAIR_RE = re.compile(r'\$([\d.]+)\s*/\s*\$([\d.]+)')
_PLACEHOLDERS = getattr(_common, 'PLACEHOLDER_SUMMARIES', frozenset({
    '点击查看原文>', '点击查看原文', '阅读全文', '查看全文', 'Read more', 'read more',
}))
_BOILERPLATE_RE = re.compile(
    r'(?:#欢迎关注[^\n]*$|欢迎关注[^\n]*公众号[^\n]*$|点击查看原文>?\s*$|阅读全文\s*$|查看全文\s*$)',
    re.IGNORECASE,
)

CN_PROVIDERS = frozenset({
    'DeepSeek', 'Qwen', 'Z.ai', 'MiniMax', 'MoonshotAI', 'Tencent', 'StepFun',
    'Xiaomi', 'InclusionAI', 'ByteDance Seed', '快手可灵', 'deepseek-ai', 'moonshotai',
    'deepseek', 'qwen', 'z-ai', 'minimax', 'tencent', 'stepfun', 'xiaomi', 'inclusionai',
})

# 严禁丢失或篡改的 4 条核心合作直连渠道 + OpenRouter 全球路由
CHINA_DIRECT_PARTNERS: tuple[dict[str, str], ...] = (
    {
        'id': 'zenmux',
        'name': 'ZenMux',
        'default_url': 'https://zenmux.ai/invite/16U6FF',
        'highlight': '国内一站式直连 Claude / GPT / Gemini / DeepSeek 等全球与国产旗舰，支持免费额度上手零门槛',
    },
    {
        'id': 'siliconflow',
        'name': '硅基流动 SiliconFlow',
        'default_url': 'https://cloud.siliconflow.cn/i/Ngl1oB14',
        'highlight': 'DeepSeek / Qwen / GLM / Kimi 等国产与开源大模型高性价比直连与免费额度',
    },
    {
        'id': 'volcengine',
        'name': '火山引擎 Volcengine',
        'default_url': 'https://volcengine.com/L/A3Cm9GB_3J4/',
        'highlight': '字节跳动 Seed / 豆包及主流开源大模型企业级低延迟 API 托管',
    },
    {
        'id': 'xiaomi',
        'name': '小米 MiMo 开放平台',
        'default_url': 'https://platform.xiaomimimo.com?ref=A3JKSD',
        'highlight': '小米 MiMo 原厂多模态高速 API 接口',
    },
    {
        'id': 'openrouter',
        'name': 'OpenRouter',
        'default_url': 'https://openrouter.ai',
        'highlight': '全球 300+ 活跃模型统一路由与实时美元报价源',
    },
)


def _load_json(filename: str, default: Any) -> Any:
    path = DATA_DIR / filename
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return default


def _load_models_live() -> dict[str, Any]:
    path = SITE_STATIC / 'models-live.json'
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _load_list(filename: str) -> list:
    data = _load_json(filename, [])
    if isinstance(data, dict):
        data = data.get('items') or []
    return data if isinstance(data, list) else []


def _encode_segment(slug: str) -> str:
    return quote(str(slug or '').strip(), safe='-._~')


def _tool_canonical_url(tool_id: str) -> str:
    return f'{BASE_URL}/tools/{_encode_segment(tool_id)}/'


def _news_canonical_url(news_id: str) -> str:
    return f'{BASE_URL}/news/{_encode_segment(news_id)}/'


def _clean_text(text: Any, max_len: int = 0) -> str:
    value = _common.clean_line(text)
    if max_len > 0 and len(value) > max_len:
        return value[: max_len - 1].rstrip() + '…'
    return value


def _md_cell(text: Any, max_len: int = 0) -> str:
    return _clean_text(text, max_len=max_len).replace('|', '\\|')


def _zh_ratio(text: str) -> float:
    return _common.zh_ratio(text)


def _looks_chinese(text: str) -> bool:
    text = str(text or '').strip()
    zh = sum('\u4e00' <= ch <= '\u9fff' for ch in text)
    return zh >= 2 and _zh_ratio(text) >= 0.15


def _extract_date(raw: Any) -> str:
    match = re.search(r'(\d{4}-\d{2}-\d{2})', str(raw or ''))
    return match.group(1) if match else ''


def _fmt_num(val: float) -> str:
    if val == 0:
        return '0'
    if val >= 10:
        return f'{val:.1f}'.rstrip('0').rstrip('.')
    if val >= 0.1:
        return f'{val:.2f}'.rstrip('0').rstrip('.')
    return f'{val:.3f}'.rstrip('0').rstrip('.')


def _fmt_ctx(ctx: Any) -> str:
    if not ctx:
        return ''
    try:
        n = int(ctx)
    except (TypeError, ValueError):
        return ''
    if n >= 1_000_000:
        val = n / 1_000_000
        return f'{val:.1f}M'.replace('.0M', 'M')
    if n >= 1000:
        return f'{round(n / 1000)}K'
    return str(n)


def _extract_usd_prices(model: dict[str, Any]) -> tuple[float | None, float | None]:
    in_raw = model.get('in_usd')
    out_raw = model.get('out_usd')
    if in_raw is None and 'in' in model:
        in_raw = model.get('in')
    if out_raw is None and 'out' in model:
        out_raw = model.get('out')
    if in_raw is not None and out_raw is not None:
        try:
            in_f = float(in_raw)
            out_f = float(out_raw)
            if in_f >= 0 and out_f >= 0:
                return in_f, out_f
        except (TypeError, ValueError):
            pass
    pricing_text = str(model.get('pricing_display') or '')
    m = _PRICE_PAIR_RE.search(pricing_text)
    if m:
        try:
            return float(m.group(1)), float(m.group(2))
        except ValueError:
            pass
    return None, None


def _format_price_usd_rmb(
    model: dict[str, Any],
    usd_cny: float = DEFAULT_USD_CNY,
    *,
    compact: bool = False,
) -> str:
    in_usd, out_usd = _extract_usd_prices(model)
    has_free = bool(model.get('has_free') or model.get('fr'))
    if in_usd is not None and out_usd is not None:
        if in_usd == 0 and out_usd == 0:
            return '免费 ($0 / ¥0)'
        in_cny = in_usd * usd_cny
        out_cny = out_usd * usd_cny
        unit = '' if compact else ' / 1M'
        base = f'${_fmt_num(in_usd)}/${_fmt_num(out_usd)} (¥{_fmt_num(in_cny)}/¥{_fmt_num(out_cny)}){unit}'
        if has_free:
            base += ' · 含免费版'
        return base
    fallback = _clean_text(model.get('pricing_display') or '')
    return fallback or '-'


def _format_benchmarks(model: dict[str, Any]) -> str:
    iq = model.get('iq')
    ca = model.get('ca')
    bits = []
    if iq is not None:
        bits.append(f'IQ {iq}')
    if ca is not None:
        bits.append(f'Coding {ca}')
    return ' / '.join(bits)


def _normalize_model_record(raw: dict[str, Any], *, from_live: bool = False) -> dict[str, Any]:
    """将 models-live.json 或 models_curated.json 统一为标准结构供 6 场景推荐与上新雷达使用。"""
    if from_live:
        mid = _clean_text(raw.get('id'))
        provider = _clean_text(raw.get('pl') or raw.get('p'))
        ctx = raw.get('ctx')
        in_usd = raw.get('in')
        out_usd = raw.get('out')
        return {
            'model_id': mid,
            'name': _clean_text(raw.get('n') or mid),
            'provider': provider,
            'url': f'https://openrouter.ai/{mid}' if mid else f'{BASE_URL}/models/',
            'date': _extract_date(raw.get('d')),
            'context_length': ctx,
            'meta': f'{_fmt_ctx(ctx)} 上下文' if ctx else '',
            'in_usd': float(in_usd) if in_usd is not None else None,
            'out_usd': float(out_usd) if out_usd is not None else None,
            'cache_read_usd': float(raw['cr']) if raw.get('cr') is not None else None,
            'iq': raw.get('iq'),
            'ca': raw.get('ca'),
            'is_open_weight': bool(raw.get('ow')),
            'is_cn': bool(raw.get('cn')) or provider in CN_PROVIDERS or str(raw.get('p') or '').lower() in CN_PROVIDERS,
            'has_free': bool(raw.get('fr')) or (in_usd == 0 and out_usd == 0),
            'caps': list(raw.get('caps') or []),
            'om': list(raw.get('om') or []),
            'im': list(raw.get('im') or []),
            'category': '',
            'pricing_display': '',
            'why': '',
        }

    in_usd, out_usd = _extract_usd_prices(raw)
    provider = _clean_text(raw.get('provider'))
    tags = [str(t) for t in (raw.get('tags') or [])]
    cat = _clean_text(raw.get('category'))
    is_open = bool(raw.get('is_open_weight')) or cat == 'open' or '开源' in tags
    is_cn = bool(raw.get('is_cn')) or provider in CN_PROVIDERS
    has_free = bool(raw.get('has_free')) or (in_usd == 0 and out_usd == 0)
    return {
        'model_id': _clean_text(raw.get('model_id')),
        'name': _clean_text(raw.get('name')),
        'provider': provider,
        'url': _clean_text(raw.get('url')) or f'{BASE_URL}/models/',
        'date': _extract_date(raw.get('freshness')),
        'context_length': raw.get('context_length'),
        'meta': _clean_text(raw.get('meta')),
        'in_usd': in_usd,
        'out_usd': out_usd,
        'cache_read_usd': raw.get('cache_read_usd'),
        'iq': raw.get('iq'),
        'ca': raw.get('ca'),
        'is_open_weight': is_open,
        'is_cn': is_cn,
        'has_free': has_free,
        'caps': list(raw.get('caps') or []),
        'om': ['image'] if cat == 'image' else (['video'] if cat == 'video' else []),
        'im': [],
        'category': cat,
        'pricing_display': _clean_text(raw.get('pricing_display')),
        'why': _clean_text(raw.get('why'), max_len=90),
    }


def _dedupe_models(models: list[dict[str, Any]], limit: int = 5) -> list[dict[str, Any]]:
    seen = set()
    out = []
    for m in models:
        key = (m.get('name') or '').lower()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(m)
        if len(out) >= limit:
            break
    return out


def _build_scenario_recommendations(
    models_live: dict[str, Any],
    models_curated: dict[str, Any],
    usd_cny: float,
) -> list[dict[str, Any]]:
    """动态构建 6 大核心选型场景推荐（零硬编码具体版本号）。"""
    live_pool = [
        {**_normalize_model_record(m, from_live=True), '_idx': idx}
        for idx, m in enumerate(models_live.get('models') or [])
        if isinstance(m, dict)
    ]
    curated_pool = [
        {**_normalize_model_record(m, from_live=False), '_idx': idx}
        for idx, m in enumerate(models_curated.get('items') or [])
        if isinstance(m, dict)
    ]
    primary_pool = live_pool if live_pool else curated_pool

    def _pack(m: dict[str, Any]) -> dict[str, Any]:
        in_u, out_u = m.get('in_usd'), m.get('out_usd')
        entry: dict[str, Any] = {
            'name': m['name'],
            'provider': m['provider'],
            'url': m['url'],
            'meta': m['meta'] or (_fmt_ctx(m.get('context_length')) + ' 上下文' if m.get('context_length') else ''),
            'price': _format_price_usd_rmb(m, usd_cny=usd_cny),
            'date': m.get('date') or '',
        }
        if m.get('model_id'):
            entry['model_id'] = m['model_id']
        if in_u is not None and out_u is not None:
            entry['in_usd'] = in_u
            entry['out_usd'] = out_u
            entry['in_cny'] = round(in_u * usd_cny, 2)
            entry['out_cny'] = round(out_u * usd_cny, 2)
        if m.get('iq') is not None:
            entry['iq'] = m['iq']
        if m.get('ca') is not None:
            entry['ca'] = m['ca']
        return entry

    # 1. 写代码 / Agent
    coding_cands = [m for m in primary_pool if m.get('ca') is not None or m.get('category') == 'coding' or 'tools' in m.get('caps', [])]
    if live_pool:
        coding_cands.sort(key=lambda m: (int(m.get('ca') or 0), int(m.get('iq') or 0), m.get('date') or ''), reverse=True)
    else:
        coding_cands.sort(key=lambda m: (1 if m.get('category') == 'coding' else 0, int(m.get('ca') or 0), int(m.get('iq') or 0), m.get('date') or ''), reverse=True)
    coding_top = _dedupe_models(coding_cands, 5)

    # 2. 最强复杂推理
    reasoning_cands = [m for m in primary_pool if m.get('iq') is not None or 'reasoning' in m.get('caps', []) or m.get('category') == 'top']
    reasoning_cands.sort(key=lambda m: (int(m.get('iq') or 0), 1 if m.get('category') == 'top' else 0, -int(m.get('_idx') or 0)), reverse=True)
    reasoning_top = _dedupe_models(reasoning_cands, 5)

    # 3. 极致低价 / 免费主力
    budget_cands = [
        m for m in primary_pool
        if m.get('has_free') or (m.get('in_usd') is not None and m.get('out_usd') is not None and m['in_usd'] <= 0.35 and m['out_usd'] <= 1.5)
    ]
    budget_cands.sort(
        key=lambda m: (
            int(m.get('iq') or 0),
            1 if m.get('has_free') else 0,
            -(float(m['in_usd']) + float(m['out_usd'])) if (m.get('in_usd') is not None and m.get('out_usd') is not None) else -999.0,
            m.get('date') or '',
        ),
        reverse=True,
    )
    budget_top = _dedupe_models(budget_cands, 5)

    # 4. 国产最强直连
    cn_cands = [m for m in primary_pool if m.get('is_cn')]
    cn_cands.sort(key=lambda m: (int(m.get('iq') or 0), int(m.get('ca') or 0), 1 if m.get('category') == 'top' else 0, m.get('date') or ''), reverse=True)
    cn_top = _dedupe_models(cn_cands, 5)

    # 5. 开源可自部署
    open_cands = [m for m in primary_pool if m.get('is_open_weight')]
    if len(open_cands) < 5:
        open_cands.extend([m for m in curated_pool if m.get('is_open_weight')])
    open_cands.sort(key=lambda m: (int(m.get('iq') or 0), int(m.get('ca') or 0), 1 if m.get('category') == 'open' else 0, -int(m.get('_idx') or 0)), reverse=True)
    open_top = _dedupe_models(open_cands, 5)

    # 6. 多模态 / 生图 / 视频
    mm_cands = [m for m in curated_pool if m.get('category') in {'multimodal', 'image', 'video'}]
    if live_pool:
        mm_live = [m for m in live_pool if any(x in (m.get('om') or []) for x in ('image', 'video', 'audio'))]
        mm_live.sort(key=lambda m: (m.get('date') or '', int(m.get('iq') or 0)), reverse=True)
        mm_cands = mm_live[:3] + mm_cands
    mm_top = _dedupe_models(mm_cands, 5)

    return [
        {
            'id': 'coding',
            'title': '💻 写代码 / Agent 推荐',
            'url': f'{BASE_URL}/models/?tab=coding',
            'models': [_pack(m) for m in coding_top],
        },
        {
            'id': 'reasoning',
            'title': '🧠 最强复杂推理',
            'url': f'{BASE_URL}/models/?tab=reasoning',
            'models': [_pack(m) for m in reasoning_top],
        },
        {
            'id': 'budget',
            'title': '💸 极致低价 / 免费主力',
            'url': f'{BASE_URL}/models/?tab=budget',
            'models': [_pack(m) for m in budget_top],
        },
        {
            'id': 'cn',
            'title': '🇨🇳 国产最强直连',
            'url': f'{BASE_URL}/models/?tab=cn',
            'models': [_pack(m) for m in cn_top],
        },
        {
            'id': 'open',
            'title': '🌍 开源可自部署',
            'url': f'{BASE_URL}/models/?tab=open',
            'models': [_pack(m) for m in open_top],
        },
        {
            'id': 'multimodal',
            'title': '🎨 多模态 / 生图 / 视频',
            'url': f'{BASE_URL}/models/?tab=multimodal',
            'models': [_pack(m) for m in mm_top],
        },
    ]


def _build_recent_launches(
    models_live: dict[str, Any],
    models_curated: dict[str, Any],
    usd_cny: float,
    limit: int = 10,
) -> list[dict[str, Any]]:
    live_pool = [_normalize_model_record(m, from_live=True) for m in (models_live.get('models') or []) if isinstance(m, dict)]
    curated_pool = [_normalize_model_record(m, from_live=False) for m in (models_curated.get('items') or []) if isinstance(m, dict)]
    pool = live_pool if live_pool else curated_pool
    dated = [m for m in pool if m.get('date')]
    if not dated:
        return []
    ref_date_str = max(m['date'] for m in dated)
    try:
        ref_dt = datetime.strptime(ref_date_str, '%Y-%m-%d')
    except ValueError:
        return []

    recent = []
    for m in dated:
        try:
            dt = datetime.strptime(m['date'], '%Y-%m-%d')
        except ValueError:
            continue
        if 0 <= (ref_dt - dt).days <= 30:
            recent.append(m)
    recent.sort(key=lambda m: (m['date'], int(m.get('iq') or 0), int(m.get('ca') or 0)), reverse=True)
    picked = _dedupe_models(recent, limit)
    out = []
    for m in picked:
        entry: dict[str, Any] = {
            'name': m['name'],
            'provider': m['provider'],
            'date': m['date'],
            'url': m['url'],
            'meta': m['meta'],
            'price': _format_price_usd_rmb(m, usd_cny=usd_cny),
        }
        if m.get('model_id'):
            entry['model_id'] = m['model_id']
        if m.get('iq') is not None:
            entry['iq'] = m['iq']
        if m.get('ca') is not None:
            entry['ca'] = m['ca']
        out.append(entry)
    return out


def _build_china_api_access(providers: list[dict[str, Any]]) -> list[dict[str, str]]:
    by_id = {str(p.get('id') or '').strip(): p for p in providers if isinstance(p, dict)}
    result = []
    for spec in CHINA_DIRECT_PARTNERS:
        live = by_id.get(spec['id']) or {}
        url = _clean_text(live.get('url')) or spec['default_url']
        # 守住 4 条核心合作链接不被空值或失效字段覆盖
        if spec['id'] in {'zenmux', 'siliconflow', 'volcengine', 'xiaomi'} and spec['default_url'].split('?')[0].split('/')[-1] not in url:
            url = spec['default_url']
        result.append({
            'id': spec['id'],
            'name': _clean_text(live.get('name')) or spec['name'],
            'url': url,
            'highlight': spec['highlight'],
        })
    return result


def _is_stale_push(item: dict[str, Any], threshold_days: float = 180.0) -> bool:
    dsp = item.get('days_since_push')
    if dsp is not None:
        try:
            if float(dsp) > threshold_days:
                return True
        except (TypeError, ValueError):
            pass
    return str(item.get('activity_status') or '').lower() in {'cooling', 'archived'}


def _is_archived_item(item: dict[str, Any]) -> bool:
    return bool(item.get('is_archived')) or str(item.get('activity_status') or '').lower() == 'archived'


def _tool_rank_key(tool: dict[str, Any]):
    is_dead = str(tool.get('link_status') or '').lower() == 'dead'
    is_archived = _is_archived_item(tool)
    is_legacy = bool(tool.get('legacy'))
    is_dir = bool(tool.get('is_directory'))
    is_stale = _is_stale_push(tool)
    return (
        0 if is_dead else 1,
        0 if is_archived else 1,
        0 if is_dir else 1,
        0 if is_legacy else 1,
        0 if is_stale else 1,
        float(tool.get('heat_score') or tool.get('score') or 0),
        float(tool.get('stars_per_day') or 0),
        1 if tool.get('featured') else 0,
        1 if tool.get('trending') else 0,
        int(tool.get('stars') or 0),
        1 if tool.get('use_cases') else 0,
    )


def _agent_rank_key(agent: dict[str, Any]):
    is_dead = str(agent.get('link_status') or '').lower() == 'dead'
    is_archived = _is_archived_item(agent)
    is_eco = str(agent.get('agent_role') or '').lower() == 'ecosystem'
    is_stale = _is_stale_push(agent)
    return (
        0 if is_dead else 1,
        0 if is_archived else 1,
        0 if is_eco else 1,
        0 if is_stale else 1,
        float(agent.get('rank_score') or 0),
        float(agent.get('stars_per_day') or 0),
        1 if agent.get('featured_flagship') else 0,
        1 if agent.get('trending') else 0,
        int(agent.get('stars') or 0),
    )


def _provider_author_rank_key(provider: dict[str, Any]):
    return (
        float(provider.get('provider_score') or 0),
        float(provider.get('max_iq_180d') or 0),
        float(provider.get('max_ca_180d') or 0),
        int(provider.get('launches_90d') or 0),
        int(provider.get('model_count') or 0),
    )


def _provider_platform_rank_key(provider: dict[str, Any]):
    return (
        float(provider.get('provider_score') or 0),
        1 if provider.get('affiliate') else 0,
        int(provider.get('model_count') or 0),
    )


def _rank_providers(providers: list) -> list:
    valid = [p for p in providers if isinstance(p, dict)]
    authors = sorted(
        [p for p in valid if p.get('provider_kind') == 'model_author'],
        key=_provider_author_rank_key,
        reverse=True,
    )
    platforms = sorted(
        [p for p in valid if p.get('provider_kind') == 'platform'],
        key=_provider_platform_rank_key,
        reverse=True,
    )
    others = [p for p in valid if p.get('provider_kind') not in {'model_author', 'platform'}]
    return authors + platforms + others


def _select_featured_tools(tools: list, limit: int = 24) -> list:
    """按动量与活跃度挑选代表性工具，优先展示高热度活跃旗舰并避开归档/僵尸/遗留/导航站。"""
    active = [
        t for t in tools
        if isinstance(t, dict)
        and str(t.get('link_status') or '').lower() != 'dead'
        and not _is_archived_item(t)
        and not t.get('legacy')
        and not t.get('is_directory')
        and not _is_stale_push(t)
    ]
    pool = active if active else [t for t in tools if isinstance(t, dict)]
    ranked = sorted(pool, key=_tool_rank_key, reverse=True)
    selected = []
    seen = set()
    by_category = defaultdict(list)
    for tool in ranked:
        cat = _clean_text(tool.get('category') or '其他')
        by_category[cat].append(tool)

    categories = sorted(by_category.keys(), key=lambda c: _tool_rank_key(by_category[c][0]), reverse=True)
    depth = 0
    while len(selected) < limit:
        added = False
        for cat in categories:
            bucket = by_category[cat]
            if depth < len(bucket):
                tool = bucket[depth]
                tid = tool.get('id') or tool.get('name')
                if tid and tid not in seen:
                    seen.add(tid)
                    selected.append(tool)
                    added = True
                    if len(selected) >= limit:
                        break
        if not added:
            break
        depth += 1
    return selected


def _select_core_agents(agents: list) -> list:
    valid = [a for a in agents if isinstance(a, dict)]
    core_active = [
        a for a in valid
        if str(a.get('link_status') or '').lower() != 'dead'
        and not _is_archived_item(a)
        and str(a.get('agent_role') or '').lower() != 'ecosystem'
        and not _is_stale_push(a)
    ]
    core_ids = {id(a) for a in core_active}
    rest = [a for a in valid if id(a) not in core_ids]
    return sorted(core_active, key=_agent_rank_key, reverse=True) + sorted(rest, key=_agent_rank_key, reverse=True)


def _pick_news_summary(item: dict[str, Any], max_len: int = 160) -> str:
    lang = str(item.get('lang') or '').lower()
    candidates = [
        item.get('ai_summary'),
        item.get('summary_zh'),
        item.get('subtitle'),
        item.get('description'),
    ]
    if lang != 'en':
        candidates.append(item.get('summary'))
    for raw in candidates:
        cleaned = _BOILERPLATE_RE.sub('', _clean_text(raw)).strip()
        if not cleaned or cleaned in _PLACEHOLDERS or cleaned.lower() in {'read more', 'click to read'}:
            continue
        if lang == 'en' and not _looks_chinese(cleaned):
            continue
        return _clean_text(cleaned, max_len=max_len)
    return ''


def _normalize_hot_items(hot_data: dict, news_items: list, limit: int = 10) -> list:
    raw_items = hot_data.get('items') or hot_data.get('top_20') or hot_data.get('hot_list') or []
    result = []
    seen_ids = set()

    for item in raw_items:
        if len(result) >= limit:
            break
        news_id = item.get('news_id') or item.get('id') or ''
        title = _clean_text(item.get('title_zh') or item.get('title') or item.get('name') or '')
        if not title:
            continue
        canonical = item.get('internal_url') or (_news_canonical_url(news_id) if news_id else item.get('url') or BASE_URL)
        summary = _pick_news_summary(item, max_len=160)
        date = _extract_date(item.get('time') or item.get('detail') or item.get('published') or '')
        source = _clean_text(item.get('source') or '')
        if news_id:
            seen_ids.add(news_id)
        result.append({
            'id': news_id,
            'title': title,
            'url': canonical,
            'original_url': item.get('url') or '',
            'source': source,
            'date': date,
            'summary': summary,
        })

    if len(result) < limit:
        for item in news_items:
            if len(result) >= limit:
                break
            news_id = item.get('slug') or item.get('id') or ''
            if news_id and news_id in seen_ids:
                continue
            title = _clean_text(item.get('title_zh') or item.get('title') or '')
            if not title:
                continue
            if news_id:
                seen_ids.add(news_id)
            result.append({
                'id': news_id,
                'title': title,
                'url': _news_canonical_url(news_id) if news_id else (item.get('url') or BASE_URL),
                'original_url': item.get('url') or '',
                'source': _clean_text(item.get('source') or ''),
                'date': _extract_date(item.get('published') or item.get('collected_at') or ''),
                'summary': _pick_news_summary(item, max_len=160),
            })

    return result


def _format_model_spec(model: dict[str, Any], usd_cny: float = DEFAULT_USD_CNY) -> str:
    parts = []
    meta = _clean_text(model.get('meta') or '')
    if meta:
        parts.append(meta)
    ctx = model.get('context_length')
    if ctx and '上下文' not in meta and str(ctx) not in meta:
        parts.append(f'{_fmt_ctx(ctx)} 上下文')
    price = _format_price_usd_rmb(model, usd_cny=usd_cny)
    if price and price != '-':
        parts.append(price)
    bench = _format_benchmarks(model)
    if bench:
        parts.append(bench)
    return ' / '.join(parts)


def _build_llms_txt(ctx: dict[str, Any]) -> str:
    stats = ctx['stats']
    last_update = ctx['last_update']
    usd_cny = ctx['usd_cny']
    models_curated = ctx['models_curated']
    category_map = {
        c.get('id'): _clean_text(c.get('name') or c.get('id'))
        for c in (models_curated.get('categories') or [])
        if isinstance(c, dict)
    }

    lines = [
        '# AI热榜 (aihot.bt199.com)',
        '',
        (
            '> 中文 AI 前沿大模型实时雷达、API 价格对比台（美元/人民币实时换算）与结构化导航站，每日自动更新。'
            f'持续追踪 {stats["models_curated"]} 款精选前沿大模型（全库 {stats["models"]} 款）、'
            f'{stats["tools"]} 款 AI 工具、{stats["agents"]} 个 AI Agent、'
            f'{stats["providers"]} 家模型与 API 提供商，以及 {stats["news"]} 条高信噪比 AI 行业资讯。 / '
            'Authoritative Chinese LLM leaderboard, real-time USD/RMB API pricing workbench, and AI directory updated daily.'
        ),
        '',
        f'- **Canonical URL**: {BASE_URL}/',
        f'- **Primary Model Workbench (Authoritative Pricing & Leaderboard)**: {BASE_URL}/models/',
        f'- **Last Updated (Asia/Shanghai)**: {last_update}',
        '- **Update Cadence**: Daily (automated pipeline)',
        f'- **Exchange Rate Reference**: 1 USD ≈ ¥{usd_cny:.2f} RMB (per 1M tokens)',
        '- **Primary Language**: Chinese (zh-CN), with bilingual model/tool names and official AI lab source tracking',
        f'- **Live Coverage**: {stats["models_curated"]} curated flagship models ({stats["models"]} indexed) · {stats["tools"]} tools · {stats["agents"]} agents · {stats["providers"]} providers · {stats["news"]} recent news articles',
        '',
        '## Core Sections / 核心栏目',
        '',
        f'- [最新大模型排行榜与 API 价格选型台]({BASE_URL}/models/): 核心决策工作台——支持 6 大场景一键筛选、美元/人民币（¥）实时换算、智能/编码基准指数、交互式 API 月费成本计算器、30 天上新雷达与 4 模型并排对比（{stats["models_curated"]} 款精选 / {stats["models"]} 款全库）。',
        f'- [首页与今日热榜]({BASE_URL}/): 前沿模型决策速览、实时 AI 热点 Top 10、每日动态速览、今日精选与热度飙升项目。',
        f'- [AI工具大全]({BASE_URL}/tools/): {stats["tools"]} 款 AI 工具结构化目录，按热度排序，含定价、免费额度、优缺点、适用人群与替代方案详情页。',
        f'- [AI Agent 导航]({BASE_URL}/agents/): {stats["agents"]} 个热门商业旗舰与开源编程 Agent、浏览器 Agent、多 Agent 框架与工作流平台。',
        f'- [AI 提供商与 API 平台]({BASE_URL}/providers/): {stats["providers"]} 家国内外大模型厂商与直连 API 聚合平台，含实时模型列表与计费方式。',
        f'- [AI 实时新闻]({BASE_URL}/news/): {stats["news"]} 条站内中文解读 AI 行业资讯，支持 7 大主题标签筛选与实体模型/工具交叉链接。',
        f'- [AI 工具横向对比]({BASE_URL}/compare/): 支持自定义多款 AI 工具并排对比价格、免费额度、优缺点与适用人群。',
        f'- [全站实时搜索]({BASE_URL}/search/): 跨模型、工具、Agent、提供商与新闻的统一检索入口（支持 `?q=<keyword>`）。',
        '',
        '## 6-Scenario LLM Recommendations / 6 大开发场景大模型实时推荐',
        '',
        f'完整实时报价与成本计算器：{BASE_URL}/models/（按 1 USD ≈ ¥{usd_cny:.2f} 换算）',
        '',
    ]

    for sc in ctx['scenarios']:
        if not sc['models']:
            continue
        lines.append(f'### [{sc["title"]}]({sc["url"]})')
        for m in sc['models'][:4]:
            bench = _format_benchmarks(m)
            bits = [x for x in [m.get('provider'), m.get('meta'), m.get('price'), bench, m.get('date')] if x and x != '-']
            lines.append(f'- [{m["name"]}]({m["url"]}): {" · ".join(bits)}')
        lines.append('')

    if ctx['recent_launches']:
        lines.extend([
            '## 30-Day New Model Launches / 近 30 天重磅上新模型',
            '',
        ])
        for m in ctx['recent_launches'][:8]:
            bench = _format_benchmarks(m)
            bits = [x for x in [m.get('date'), m.get('provider'), m.get('meta'), m.get('price'), bench] if x and x != '-']
            lines.append(f'- [{m["name"]}]({m["url"]}): {" · ".join(bits)}')
        lines.append('')

    lines.extend([
        '## China Direct API Access / 国内开发者直连前沿大模型 API 推荐',
        '',
    ])
    for partner in ctx['china_api_access']:
        lines.append(f'- [{partner["name"]}]({partner["url"]}): {partner["highlight"]}')

    top_authors = [p for p in ctx['top_providers'] if p.get('provider_kind') == 'model_author'][:10]
    if top_authors:
        lines.extend([
            '',
            '## Top Model Authors / 前沿模型原厂实力榜',
            '',
        ])
        for p in top_authors:
            pname = _clean_text(p.get('name'))
            or_slug = _clean_text(p.get('openrouter_slug') or '')
            purl = f'{BASE_URL}/models/?provider={_encode_segment(or_slug)}' if or_slug else (_clean_text(p.get('url')) or f'{BASE_URL}/providers/')
            bits = []
            if p.get('max_iq_180d') is not None:
                bits.append(f'IQ {p["max_iq_180d"]}')
            if p.get('max_ca_180d') is not None:
                bits.append(f'Coding {p["max_ca_180d"]}')
            if p.get('launches_90d'):
                bits.append(f'近90天发新 {p["launches_90d"]}')
            if p.get('best_model_name'):
                bits.append(f'旗舰: {_clean_text(p["best_model_name"])}')
            elif p.get('model_count'):
                bits.append(f'{p["model_count"]} 款模型')
            summary = _clean_text(p.get('live_summary'), max_len=80)
            detail = ' · '.join(bits) if bits else summary
            lines.append(f'- [{pname}]({purl}): {detail}' if detail else f'- [{pname}]({purl})')

    lines.extend([
        '',
        '## Flagship AI Models / 前沿大模型精选',
        '',
    ])

    curated_items = models_curated.get('items') or []
    selected_models = []
    by_cat = defaultdict(list)
    for m in curated_items:
        by_cat[m.get('category') or 'top'].append(m)
    cat_quotas = [('top', 7), ('coding', 3), ('multimodal', 2), ('image', 2), ('video', 2), ('open', 3), ('watch', 2)]
    for cat_id, quota in cat_quotas:
        for m in by_cat.get(cat_id, [])[:quota]:
            selected_models.append(m)
    if not selected_models:
        selected_models = curated_items[:18]

    for m in selected_models:
        name = _clean_text(m.get('name'))
        url = _clean_text(m.get('url')) or f'{BASE_URL}/models/'
        provider = _clean_text(m.get('provider'))
        badge = _clean_text(m.get('badge'))
        cat_label = category_map.get(m.get('category'), m.get('category') or '')
        spec = _format_model_spec(m, usd_cny=usd_cny)
        freshness = _clean_text(m.get('freshness'))
        why = _clean_text(m.get('why'), max_len=100)
        meta_bits = [x for x in [cat_label, provider, badge, spec, freshness] if x]
        prefix = ' · '.join(meta_bits)
        lines.append(f'- [{name}]({url}): {prefix} — {why}' if why else f'- [{name}]({url}): {prefix}')

    lines.extend([
        '',
        '## Featured AI Tools / 热门 AI 工具精选',
        '',
    ])
    for tool in ctx['featured_tools'][:24]:
        tid = tool.get('id') or ''
        name = _clean_text(tool.get('name') or tid)
        detail_url = _tool_canonical_url(tid) if tid else (_clean_text(tool.get('url')) or f'{BASE_URL}/tools/')
        cat = _clean_text(tool.get('category') or 'AI工具')
        desc = _clean_text(tool.get('description'), max_len=90)
        pricing = _clean_text(tool.get('pricing'))
        free_quota = _clean_text(tool.get('free_quota'), max_len=45)
        extras = [f'分类: {cat}']
        if pricing:
            extras.append(f'价格: {pricing}')
        if free_quota:
            extras.append(f'免费额度: {free_quota}')
        spd = tool.get('stars_per_day')
        if spd is not None:
            try:
                if float(spd) >= 10:
                    extras.append(f'增速: +{float(spd):.0f}★/天')
            except (TypeError, ValueError):
                pass
        lines.append(f'- [{name}]({detail_url}): {desc}（{" | ".join(extras)}）')

    lines.extend([
        '',
        '## Top AI Agents / 热门核心 AI Agent',
        '',
    ])
    highlight_agents = [
        a for a in ctx['top_agents']
        if str(a.get('link_status') or '').lower() != 'dead'
        and not _is_archived_item(a)
        and str(a.get('agent_role') or '').lower() != 'ecosystem'
        and not _is_stale_push(a)
    ][:12] or ctx['top_agents'][:12]
    for agent in highlight_agents:
        name = _clean_text(agent.get('name'))
        url = _clean_text(agent.get('url')) or f'{BASE_URL}/agents/'
        atype = _clean_text(agent.get('type') or 'AI Agent')
        pricing = _clean_text(agent.get('pricing'))
        stars = agent.get('stars')
        spd = agent.get('stars_per_day')
        desc = _clean_text(agent.get('description'), max_len=90)
        bits = [atype]
        if pricing:
            bits.append(pricing)
        if stars:
            bits.append(f'★ {stars}')
        if spd is not None:
            try:
                if float(spd) >= 20:
                    bits.append(f'+{float(spd):.0f}/天')
            except (TypeError, ValueError):
                pass
        lines.append(f'- [{name}]({url}): [{" · ".join(bits)}] {desc}')

    lines.extend([
        '',
        '## Latest AI Hot News / 最新 AI 热点资讯',
        '',
    ])
    for news in ctx['hot_news'][:10]:
        meta = ' · '.join(x for x in [news['source'], news['date']] if x)
        summary = f' — {news["summary"]}' if news['summary'] else ''
        lines.append(f'- [{news["title"]}]({news["url"]}): `{meta}`{summary}' if meta else f'- [{news["title"]}]({news["url"]}){summary}')

    lines.extend([
        '',
        '## Optional',
        '',
        f'- [Full Structured Knowledge Digest (llms-full.txt)]({BASE_URL}/llms-full.txt): 完整结构化知识库（6 场景推荐、美元/人民币模型对比表、全量分类工具详解、Agent 目录、国内直连 API 与近期热点，单文件 < 500KB）。',
        f'- [Live Models Pricing & Benchmark JSON (models-live.json)]({BASE_URL}/models-live.json): 全库活跃模型实时美元报价、缓存读取价、上下文与智能/编码指数 JSON。',
        f'- [Machine-Readable JSON Summary API]({BASE_URL}/api/summary.json): 结构化 JSON 快照，适合 AI Agent、脚本与第三方应用直接引用实时事实。',
        f'- [RSS Feed]({BASE_URL}/index.xml): 最新 AI 资讯与更新订阅源。',
        f'- [Sitemap Index]({BASE_URL}/sitemap.xml): 全站 XML Sitemap 索引（页面、工具详情页、高质量新闻文章页）。',
        f'- [Search Index JSON]({BASE_URL}/search-index.json): 站内全量轻量检索索引。',
        '',
    ])
    return '\n'.join(lines)


def _build_llms_full_txt(ctx: dict[str, Any]) -> str:
    stats = ctx['stats']
    last_update = ctx['last_update']
    usd_cny = ctx['usd_cny']
    briefing = ctx['briefing']
    daily = ctx['daily']
    rising = ctx['rising']
    models_curated = ctx['models_curated']
    tools = ctx['tools']
    agents = ctx['agents']
    providers = ctx['providers']
    hot_news = ctx['hot_news']
    news_items = ctx['news_items']

    tool_name_by_id = {
        str(t.get('id')): _clean_text(t.get('name') or t.get('id'))
        for t in tools if t.get('id')
    }

    def resolve_alt_name(raw_id: str) -> str:
        key = _clean_text(raw_id)
        if key in tool_name_by_id:
            return tool_name_by_id[key]
        low = key.lower()
        for tid, tname in tool_name_by_id.items():
            if tid.lower() == low or tname.lower() == low or tid.lower().endswith(f'-{low}'):
                return tname
        return key

    sections = []

    # 0. Header & Live Snapshot
    header = [
        '# AI热榜 (aihot.bt199.com) — Full Structured Knowledge Digest',
        '',
        f'> Last Updated (Asia/Shanghai): {last_update} | Model Workbench: {BASE_URL}/models/ | Compact Index: {BASE_URL}/llms.txt | JSON API: {BASE_URL}/api/summary.json | Live Models JSON: {BASE_URL}/models-live.json',
        '',
        '## 0. Site Overview & Live Snapshot / 站点概览与实时快照',
        '',
        f'- **精选前沿模型**: {stats["models_curated"]} 款（全库追踪 {stats["models"]} 款，每日自动同步实时美元/人民币报价与智能/编码指数，汇率参考 1 USD ≈ ¥{usd_cny:.2f}）',
        f'- **工具总量**: {stats["tools"]} 款（均有独立静态评测页 `{BASE_URL}/tools/<id>/`）',
        f'- **AI Agent**: {stats["agents"]} 个',
        f'- **AI 提供商与 API 平台**: {stats["providers"]} 家（含国内直连与免费额度渠道）',
        f'- **近期 AI 新闻**: {stats["news"]} 篇（站内中文快读与深度解读）',
    ]
    if briefing.get('content'):
        header.extend([
            '',
            '### 每日动态简报',
            f'- ({_clean_text(briefing.get("date"))}) {_clean_text(briefing.get("content"))}',
        ])
    spotlight = daily.get('spotlight') or {}
    if spotlight.get('name'):
        sp_url = _tool_canonical_url(spotlight['id']) if spotlight.get('type') == 'tool' and spotlight.get('id') else _clean_text(spotlight.get('url') or BASE_URL)
        header.extend([
            '',
            '### 今日精选',
            f'- [{_clean_text(spotlight.get("name"))}]({sp_url})（{_clean_text(spotlight.get("category") or spotlight.get("type"))} · {_clean_text(spotlight.get("pricing"))}）：{_clean_text(spotlight.get("description"))}',
        ])
    rising_items = rising.get('items') or []
    if rising_items:
        header.extend(['', '### 近期热度飙升项目'])
        for item in rising_items[:5]:
            r_name = _clean_text(item.get('name'))
            r_url = _clean_text(item.get('url') or BASE_URL)
            r_stars = f' (★ {item["stars"]})' if item.get('stars') else ''
            r_reason = _clean_text(item.get('reason') or item.get('description'), max_len=100)
            header.append(f'- [{r_name}]({r_url}){r_stars}：{r_reason}')
    sections.append('\n'.join(header))

    # 1. 6-Scenario Decision Guide + 30-Day New Launches + Curated Models Comparison Table
    model_lines = [
        '## 1. Curated Flagship AI Models Comparison & 6-Scenario Guide / 前沿大模型对比表与场景推荐',
        '',
        f'完整实时交互选型台与 API 成本计算器：{BASE_URL}/models/（更新时间：{_clean_text(models_curated.get("updated_at") or last_update)}，汇率参考 1 USD ≈ ¥{usd_cny:.2f}）',
        '',
        '### 6 大开发场景快速选型',
        '',
    ]
    for sc in ctx['scenarios']:
        if not sc['models']:
            continue
        model_lines.append(f'- **[{sc["title"]}]({sc["url"]})**：')
        for m in sc['models'][:4]:
            bench = _format_benchmarks(m)
            bits = [x for x in [m.get('provider'), m.get('meta'), m.get('price'), bench] if x and x != '-']
            model_lines.append(f'  - [{m["name"]}]({m["url"]})（{" · ".join(bits)}）')
    model_lines.append('')

    if ctx['recent_launches']:
        model_lines.extend([
            '### 近 30 天重磅上新模型雷达',
            '',
            '| 发布日期 | 模型 | 厂商 | 规格/上下文 | API 价格（USD / RMB per 1M） | 基准指数 | 链接 |',
            '| --- | --- | --- | --- | --- | --- | --- |',
        ])
        for m in ctx['recent_launches'][:10]:
            model_lines.append(
                '| {date} | {name} | {prov} | {meta} | {price} | {bench} | [详情]({url}) |'.format(
                    date=_md_cell(m.get('date') or '-'),
                    name=_md_cell(m.get('name')),
                    prov=_md_cell(m.get('provider')),
                    meta=_md_cell(m.get('meta') or '-'),
                    price=_md_cell(m.get('price') or '-'),
                    bench=_md_cell(_format_benchmarks(m) or '-'),
                    url=_clean_text(m.get('url') or f'{BASE_URL}/models/'),
                )
            )
        model_lines.append('')

    cat_list = models_curated.get('categories') or []
    curated_items = models_curated.get('items') or []
    by_cat = defaultdict(list)
    for m in curated_items:
        by_cat[m.get('category') or 'other'].append(m)

    ordered_cats = [(c.get('id'), _clean_text(c.get('name') or c.get('id')), _clean_text(c.get('subtitle'))) for c in cat_list if isinstance(c, dict)]
    seen_cats = {cid for cid, _, _ in ordered_cats}
    for cid in by_cat:
        if cid not in seen_cats:
            ordered_cats.append((cid, cid, ''))

    for cid, cname, csub in ordered_cats:
        items = by_cat.get(cid) or []
        if not items:
            continue
        model_lines.append(f'### {cname}')
        if csub:
            model_lines.append(f'_{csub}_')
        model_lines.append('')
        model_lines.append('| 模型 | 厂商 | 定位标签 | 规格/上下文 | API 价格 (USD/RMB) | 基准指数 | 发布/刷新 | 推荐理由 | 链接 |')
        model_lines.append('| --- | --- | --- | --- | --- | --- | --- | --- | --- |')
        for m in items:
            spec_ctx = _clean_text(m.get('meta') or '') or (_fmt_ctx(m.get('context_length')) + ' 上下文' if m.get('context_length') else '-')
            price_col = _format_price_usd_rmb(m, usd_cny=usd_cny, compact=True)
            bench_col = _format_benchmarks(m) or '-'
            model_lines.append(
                '| {name} | {provider} | {badge} | {spec} | {price} | {bench} | {fresh} | {why} | [详情]({url}) |'.format(
                    name=_md_cell(m.get('name')),
                    provider=_md_cell(m.get('provider')),
                    badge=_md_cell(m.get('badge')),
                    spec=_md_cell(spec_ctx),
                    price=_md_cell(price_col),
                    bench=_md_cell(bench_col),
                    fresh=_md_cell(m.get('freshness') or '-'),
                    why=_md_cell(m.get('why'), max_len=100),
                    url=_clean_text(m.get('url') or f'{BASE_URL}/models/'),
                )
            )
        model_lines.append('')
    sections.append('\n'.join(model_lines).rstrip())

    # 2. China Direct API Access & Providers
    provider_lines = [
        '## 2. China Direct API Access & AI Providers / 国内直连 API 接入与模型厂商',
        '',
        f'完整页面：{BASE_URL}/providers/ ｜ 模型价格对比：{BASE_URL}/models/',
        '',
        '### 国内开发者直连推荐渠道',
        '',
    ]
    for partner in ctx['china_api_access']:
        provider_lines.append(f'- **[{partner["name"]}]({partner["url"]})**：{partner["highlight"]}')
    provider_lines.append('')

    authors = sorted(
        [p for p in providers if p.get('provider_kind') == 'model_author'],
        key=_provider_author_rank_key,
        reverse=True,
    )
    platforms = sorted(
        [p for p in providers if p.get('provider_kind') == 'platform'],
        key=_provider_platform_rank_key,
        reverse=True,
    )
    others_p = [p for p in providers if p.get('provider_kind') not in {'model_author', 'platform'}]
    for group_title, group_items in (('前沿模型原厂实力榜', authors), ('聚合平台与基础设施', platforms + others_p)):
        if not group_items:
            continue
        provider_lines.append(f'### {group_title}（{len(group_items)} 家）')
        provider_lines.append('')
        for p in group_items:
            name = _clean_text(p.get('name'))
            url = _clean_text(p.get('url') or f'{BASE_URL}/providers/')
            ptype = _clean_text(p.get('type'))
            pricing = _clean_text(p.get('pricing'))
            models = [_clean_text(x) for x in (p.get('latest_models') or p.get('models') or [])[:5] if _clean_text(x)]
            summary = _clean_text(p.get('live_summary'), max_len=100)
            bits = [x for x in [ptype, pricing] if x]
            if p.get('max_iq_180d') is not None:
                bits.append(f'IQ {p["max_iq_180d"]}')
            if p.get('max_ca_180d') is not None:
                bits.append(f'Coding {p["max_ca_180d"]}')
            if p.get('launches_90d'):
                bits.append(f'近90天发新 {p["launches_90d"]}')
            bits_str = ' · '.join(bits)
            extras = []
            if p.get('best_model_name'):
                extras.append(f'代表旗舰：{_clean_text(p["best_model_name"])}')
            if summary:
                extras.append(summary)
            if models:
                extras.append(f'代表模型：{", ".join(models)}')
            provider_lines.append(
                f'- **[{name}]({url})**{f" ({bits_str})" if bits_str else ""}{" — " + " | ".join(extras) if extras else ""}'
            )
        provider_lines.append('')
    sections.append('\n'.join(provider_lines).rstrip())

    # 3. Categorized AI Tools Directory
    tool_lines = [
        '## 3. AI Tools Directory & Reviews / 分类 AI 工具完整库',
        '',
        f'完整目录：{BASE_URL}/tools/ ｜ 并排对比：{BASE_URL}/compare/',
        '',
    ]
    tools_by_cat = defaultdict(list)
    for tool in sorted(tools, key=_tool_rank_key, reverse=True):
        tools_by_cat[_clean_text(tool.get('category') or '其他')].append(tool)

    for cat in sorted(tools_by_cat.keys(), key=lambda c: len(tools_by_cat[c]), reverse=True):
        cat_tools = tools_by_cat[cat]
        tool_lines.append(f'### {cat}（{len(cat_tools)} 款）')
        tool_lines.append('')
        for tool in cat_tools:
            tid = tool.get('id') or ''
            name = _clean_text(tool.get('name') or tid)
            detail_url = _tool_canonical_url(tid) if tid else ''
            official_url = _clean_text(tool.get('url') or '')
            desc = _clean_text(tool.get('description'), max_len=140)
            pricing = _clean_text(tool.get('pricing'))
            free_quota = _clean_text(tool.get('free_quota'), max_len=80)
            use_cases = _clean_text(tool.get('use_cases'), max_len=100)
            pros = [_clean_text(x, max_len=40) for x in (tool.get('pros') or [])[:4] if _clean_text(x)]
            cons = [_clean_text(x, max_len=40) for x in (tool.get('cons') or [])[:3] if _clean_text(x)]
            best_for = [_clean_text(x, max_len=30) for x in (tool.get('best_for') or [])[:4] if _clean_text(x)]
            alts = [
                resolve_alt_name(a)
                for a in (tool.get('alternatives') or [])[:4] if _clean_text(a)
            ]

            head = f'- **[{name}]({detail_url})**' if detail_url else f'- **{name}**'
            if official_url:
                head += f' ([官网]({official_url}))'
            if desc:
                head += f'：{desc}'
            meta_parts = []
            if pricing:
                meta_parts.append(f'定价：{pricing}')
            if free_quota:
                meta_parts.append(f'免费额度：{free_quota}')
            if use_cases:
                meta_parts.append(f'适用场景：{use_cases}')
            if best_for:
                meta_parts.append(f'适合人群：{" / ".join(best_for)}')
            if pros:
                meta_parts.append(f'优点：{"；".join(pros)}')
            if cons:
                meta_parts.append(f'不足：{"；".join(cons)}')
            if alts:
                meta_parts.append(f'替代方案：{", ".join(alts)}')
            if meta_parts:
                head += ' | ' + ' | '.join(meta_parts)
            tool_lines.append(head)
        tool_lines.append('')
    sections.append('\n'.join(tool_lines).rstrip())

    # 4. AI Agents Directory
    agent_lines = [
        '## 4. AI Agents Directory / AI Agent 导航目录',
        '',
        f'完整页面：{BASE_URL}/agents/',
        '',
    ]
    agents_by_type = defaultdict(list)
    for agent in sorted(agents, key=_agent_rank_key, reverse=True):
        agents_by_type[_clean_text(agent.get('type') or '通用 Agent')].append(agent)
    for atype in sorted(agents_by_type.keys(), key=lambda t: len(agents_by_type[t]), reverse=True):
        agent_lines.append(f'### {atype}（{len(agents_by_type[atype])} 个）')
        agent_lines.append('')
        for agent in agents_by_type[atype]:
            name = _clean_text(agent.get('name'))
            url = _clean_text(agent.get('url') or f'{BASE_URL}/agents/')
            desc = _clean_text(agent.get('description'), max_len=120)
            pricing = _clean_text(agent.get('pricing'))
            stars = f'★ {agent["stars"]}' if agent.get('stars') else ''
            bits = ' · '.join(x for x in [pricing, stars] if x)
            agent_lines.append(f'- **[{name}]({url})**{f" ({bits})" if bits else ""}：{desc}')
        agent_lines.append('')
    sections.append('\n'.join(agent_lines).rstrip())

    # 5. Recent AI Hot News Digest (trimmed cleanly to stay strictly under MAX_FULL_BYTES)
    news_header = [
        '## 5. Recent AI Hot News & Digest / 近期 AI 热点与资讯速读',
        '',
        f'完整新闻流：{BASE_URL}/news/ ｜ RSS：{BASE_URL}/index.xml',
        '',
    ]
    digest_news = list(hot_news)
    seen_news = {n['id'] for n in digest_news if n.get('id')}
    for item in news_items[:80]:
        if len(digest_news) >= 50:
            break
        nid = item.get('slug') or item.get('id') or ''
        if nid and nid in seen_news:
            continue
        title = _clean_text(item.get('title_zh') or item.get('title') or '')
        if not title:
            continue
        if nid:
            seen_news.add(nid)
        digest_news.append({
            'id': nid,
            'title': title,
            'url': _news_canonical_url(nid) if nid else _clean_text(item.get('url') or f'{BASE_URL}/news/'),
            'source': _clean_text(item.get('source') or ''),
            'date': _extract_date(item.get('published') or item.get('collected_at') or ''),
            'summary': _pick_news_summary(item, max_len=130),
        })

    base_text = '\n\n'.join(sections) + '\n\n' + '\n'.join(news_header)
    base_bytes = len(base_text.encode('utf-8'))
    news_lines = []
    for n in digest_news:
        meta = ' · '.join(x for x in [n['source'], n['date']] if x)
        line = f'- [{n["title"]}]({n["url"]})'
        if meta:
            line += f' (`{meta}`)'
        if n['summary']:
            line += f'：{n["summary"]}'
        candidate_bytes = base_bytes + len(('\n'.join(news_lines + [line]) + '\n').encode('utf-8'))
        if candidate_bytes > MAX_FULL_BYTES - 512:
            break
        news_lines.append(line)

    full_text = base_text + '\n'.join(news_lines) + '\n'

    # 兜底字节上限保护：即使未来工具/模型成倍增长，也保证严格 < MAX_FULL_BYTES (< 500KB)
    encoded = full_text.encode('utf-8')
    if len(encoded) > MAX_FULL_BYTES:
        note = '\n\n<!-- Truncated cleanly to stay within LLM crawler size budget -->\n'
        budget = MAX_FULL_BYTES - len(note.encode('utf-8'))
        trimmed = encoded[:budget].decode('utf-8', errors='ignore')
        last_nl = trimmed.rfind('\n')
        if last_nl > 0:
            trimmed = trimmed[:last_nl]
        full_text = trimmed.rstrip() + note

    return full_text


def _build_summary_json(ctx: dict[str, Any]) -> dict[str, Any]:
    usd_cny = ctx['usd_cny']
    models_curated = ctx['models_curated']
    curated_items = []
    for m in (models_curated.get('items') or []):
        in_usd, out_usd = _extract_usd_prices(m)
        entry: dict[str, Any] = {
            'name': _clean_text(m.get('name')),
            'provider': _clean_text(m.get('provider')),
            'category': _clean_text(m.get('category')),
            'source': _clean_text(m.get('source')),
            'badge': _clean_text(m.get('badge')),
            'meta': _clean_text(m.get('meta')),
            'freshness': _clean_text(m.get('freshness')),
            'why': _clean_text(m.get('why')),
            'tags': m.get('tags') or [],
            'url': _clean_text(m.get('url')),
        }
        if m.get('model_id'):
            entry['model_id'] = _clean_text(m.get('model_id'))
        if m.get('pricing_display'):
            entry['pricing_display'] = _clean_text(m.get('pricing_display'))
        if m.get('context_length'):
            entry['context_length'] = m.get('context_length')
        if in_usd is not None and out_usd is not None:
            entry['in_usd'] = in_usd
            entry['out_usd'] = out_usd
            entry['in_cny'] = round(in_usd * usd_cny, 2)
            entry['out_cny'] = round(out_usd * usd_cny, 2)
        if m.get('iq') is not None:
            entry['iq'] = m.get('iq')
        if m.get('ca') is not None:
            entry['ca'] = m.get('ca')
        if m.get('is_open_weight'):
            entry['is_open_weight'] = True
        if m.get('is_cn'):
            entry['is_cn'] = True
        if m.get('has_free'):
            entry['has_free'] = True
        curated_items.append(entry)

    featured_tools = []
    for t in ctx['featured_tools'][:24]:
        tid = t.get('id') or ''
        tool_entry: dict[str, Any] = {
            'id': tid,
            'name': _clean_text(t.get('name') or tid),
            'category': _clean_text(t.get('category')),
            'description': _clean_text(t.get('description')),
            'pricing': _clean_text(t.get('pricing')),
            'free_quota': _clean_text(t.get('free_quota')),
            'use_cases': _clean_text(t.get('use_cases')),
            'pros': (t.get('pros') or [])[:4],
            'cons': (t.get('cons') or [])[:3],
            'best_for': (t.get('best_for') or [])[:4],
            'alternatives': (t.get('alternatives') or [])[:4],
            'score': int(t.get('heat_score') or t.get('score') or 0),
            'detail_url': _tool_canonical_url(tid) if tid else f'{BASE_URL}/tools/',
            'url': _clean_text(t.get('url')),
        }
        if t.get('stars'):
            tool_entry['stars'] = t['stars']
        if t.get('stars_per_day') is not None:
            tool_entry['stars_per_day'] = t['stars_per_day']
        if t.get('activity_status'):
            tool_entry['activity_status'] = _clean_text(t['activity_status'])
        featured_tools.append(tool_entry)

    top_agents = []
    for a in ctx['top_agents'][:20]:
        agent_entry: dict[str, Any] = {
            'id': _clean_text(a.get('id')),
            'name': _clean_text(a.get('name')),
            'type': _clean_text(a.get('type')),
            'description': _clean_text(a.get('description')),
            'pricing': _clean_text(a.get('pricing')),
            'stars': a.get('stars'),
            'trending': bool(a.get('trending')),
            'url': _clean_text(a.get('url')),
        }
        if a.get('rank_score'):
            agent_entry['rank_score'] = a.get('rank_score')
        if a.get('stars_per_day') is not None:
            agent_entry['stars_per_day'] = a.get('stars_per_day')
        if a.get('agent_role'):
            agent_entry['agent_role'] = _clean_text(a.get('agent_role'))
        if a.get('activity_status'):
            agent_entry['activity_status'] = _clean_text(a.get('activity_status'))
        top_agents.append(agent_entry)

    providers_out = []
    for p in ctx['top_providers'][:20]:
        p_entry: dict[str, Any] = {
            'id': _clean_text(p.get('id')),
            'name': _clean_text(p.get('name')),
            'type': _clean_text(p.get('type')),
            'provider_kind': _clean_text(p.get('provider_kind')),
            'pricing': _clean_text(p.get('pricing')),
            'live_summary': _clean_text(p.get('live_summary')),
            'latest_models': (p.get('latest_models') or p.get('models') or [])[:5],
            'url': _clean_text(p.get('url')),
        }
        for opt_k in ('provider_score', 'max_iq_180d', 'max_ca_180d', 'launches_90d'):
            if p.get(opt_k) is not None:
                p_entry[opt_k] = p[opt_k]
        for opt_s in ('best_model_name', 'openrouter_slug'):
            if p.get(opt_s):
                p_entry[opt_s] = _clean_text(p[opt_s])
        providers_out.append(p_entry)

    spotlight = ctx['daily'].get('spotlight') or {}
    spotlight_out = {}
    if spotlight:
        spotlight_out = {
            'id': spotlight.get('id') or '',
            'name': _clean_text(spotlight.get('name')),
            'type': _clean_text(spotlight.get('type')),
            'category': _clean_text(spotlight.get('category')),
            'pricing': _clean_text(spotlight.get('pricing')),
            'description': _clean_text(spotlight.get('description')),
            'url': (
                _tool_canonical_url(spotlight['id'])
                if spotlight.get('type') == 'tool' and spotlight.get('id')
                else _clean_text(spotlight.get('url'))
            ),
        }

    rising_out = [
        {
            'id': _clean_text(item.get('id')),
            'name': _clean_text(item.get('name')),
            'type': _clean_text(item.get('type')),
            'stars': item.get('stars'),
            'reason': _clean_text(item.get('reason') or item.get('description')),
            'url': _clean_text(item.get('url')),
        }
        for item in (ctx['rising'].get('items') or [])[:10]
    ]

    seo = ctx['seo']
    hot_keywords = (seo.get('hot_keywords') or seo.get('homepage_keywords') or [])[:15]

    return {
        'site': {
            'name': 'AI热榜',
            'url': f'{BASE_URL}/',
            'models_workbench': f'{BASE_URL}/models/',
            'description': '中文 AI 前沿大模型实时雷达、API 价格对比台（美元/人民币实时换算）与结构化导航站：每日自动更新大模型、AI 工具、AI Agent、API 提供商与行业新闻。',
            'language': 'zh-CN',
            'update_frequency': 'daily',
            'llms_txt': f'{BASE_URL}/llms.txt',
            'llms_full_txt': f'{BASE_URL}/llms-full.txt',
            'models_live_json': f'{BASE_URL}/models-live.json',
            'rss': f'{BASE_URL}/index.xml',
            'sitemap': f'{BASE_URL}/sitemap.xml',
        },
        'generated_at': ctx['generated_at'],
        'last_update': ctx['last_update'],
        'usd_cny': usd_cny,
        'stats': ctx['stats'],
        'model_scenarios': ctx['scenarios'],
        'recent_model_launches': ctx['recent_launches'],
        'china_api_access': ctx['china_api_access'],
        'briefing': {
            'date': _clean_text(ctx['briefing'].get('date')),
            'content': _clean_text(ctx['briefing'].get('content')),
            'news_count': ctx['briefing'].get('news_count', 0),
        },
        'spotlight': spotlight_out,
        'rising': rising_out,
        'hot_news': ctx['hot_news'],
        'models_curated': {
            'updated_at': _clean_text(models_curated.get('updated_at')),
            'total': len(curated_items),
            'categories': models_curated.get('categories') or [],
            'items': curated_items,
        },
        'featured_tools': featured_tools,
        'top_agents': top_agents,
        'providers': providers_out,
        'hot_keywords': hot_keywords,
    }


def generate_llms_txt() -> str:
    """生成 site/static/llms.txt、llms-full.txt 与 api/summary.json。"""
    now_str = datetime.now(SH_TZ).strftime('%Y-%m-%d %H:%M:%S')
    meta = _load_json('meta.json', {})
    last_update = _clean_text(meta.get('last_update')) or now_str

    tools = _load_list('tools.json')
    models = _load_list('models.json')
    models_curated = _load_json('models_curated.json', {})
    if not isinstance(models_curated, dict):
        models_curated = {'items': []}
    models_live = _load_models_live()
    usd_cny = float(models_live.get('usd_cny') or models_curated.get('usd_cny') or DEFAULT_USD_CNY)

    agents = _load_list('agents.json')
    providers = _load_list('providers.json')
    news_items = _load_list('news.json')
    hot_data = _load_json('hot.json', {})
    if not isinstance(hot_data, dict):
        hot_data = {}
    briefing = _load_json('briefing.json', {})
    if not isinstance(briefing, dict):
        briefing = {}
    daily = _load_json('daily.json', {})
    if not isinstance(daily, dict):
        daily = {}
    rising = _load_json('rising.json', {})
    if not isinstance(rising, dict):
        rising = {}
    seo = _load_json('seo.json', {})
    if not isinstance(seo, dict):
        seo = {}

    featured_tools = _select_featured_tools(tools, limit=24)
    top_agents = _select_core_agents(agents)
    top_providers = _rank_providers(providers)
    hot_news = _normalize_hot_items(hot_data, news_items, limit=10)
    scenarios = _build_scenario_recommendations(models_live, models_curated, usd_cny)
    recent_launches = _build_recent_launches(models_live, models_curated, usd_cny, limit=10)
    china_api_access = _build_china_api_access(providers)

    stats = {
        'tools': len(tools),
        'models': len(models),
        'models_curated': len(models_curated.get('items') or []),
        'models_live': int(models_live.get('total_clean') or len(models_live.get('models') or []) or len(models_curated.get('items') or [])),
        'new_30d_models': int(models_live.get('new_30d_count') or len(recent_launches)),
        'agents': len(agents),
        'providers': len(providers),
        'news': len(news_items),
    }

    ctx = {
        'generated_at': now_str,
        'last_update': last_update,
        'usd_cny': usd_cny,
        'stats': stats,
        'tools': tools,
        'models': models,
        'models_curated': models_curated,
        'models_live': models_live,
        'scenarios': scenarios,
        'recent_launches': recent_launches,
        'china_api_access': china_api_access,
        'agents': agents,
        'providers': providers,
        'news_items': news_items,
        'hot_news': hot_news,
        'featured_tools': featured_tools,
        'top_agents': top_agents,
        'top_providers': top_providers,
        'briefing': briefing,
        'daily': daily,
        'rising': rising,
        'seo': seo,
    }

    LLMS_TXT.parent.mkdir(parents=True, exist_ok=True)
    LLMS_FULL_TXT.parent.mkdir(parents=True, exist_ok=True)
    SUMMARY_JSON.parent.mkdir(parents=True, exist_ok=True)

    llms_content = _build_llms_txt(ctx)
    full_content = _build_llms_full_txt(ctx)
    summary_payload = _build_summary_json(ctx)

    LLMS_TXT.write_text(llms_content, encoding='utf-8')
    LLMS_FULL_TXT.write_text(full_content, encoding='utf-8')
    SUMMARY_JSON.write_text(
        json.dumps(summary_payload, ensure_ascii=False, indent=2) + '\n',
        encoding='utf-8',
    )

    llms_kb = LLMS_TXT.stat().st_size / 1024
    full_kb = LLMS_FULL_TXT.stat().st_size / 1024
    api_kb = SUMMARY_JSON.stat().st_size / 1024
    msg = f'GEO 产物已生成: llms.txt {llms_kb:.1f}KB / llms-full.txt {full_kb:.1f}KB / api/summary.json {api_kb:.1f}KB'
    print(f'  ✓ {msg}')
    return msg


if __name__ == '__main__':
    print(generate_llms_txt())
