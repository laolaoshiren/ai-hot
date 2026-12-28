#!/usr/bin/env python3
"""生成前端异步加载的数据文件（site/static/ 下）

页面原先用 Hugo 的 `jsonify` 把完整 data/*.json 内嵌进 HTML：news.json 涨到
35MB 后首页 HTML 接近 70MB、搜索页 36MB，移动端基本打不开。改成按需 fetch：
首屏 HTML 保持轻量，数据异步拉取，页面体积也就不再随数据量增长。

输出两类文件：
  search-index.json  首页/搜索页/Cmd+K 全局检索/新闻列表翻页与标签筛选用的精简字段索引
                     （涵盖 tools、models、models_curated、agents、providers、news）
  tools-full.json    对比页与工具跳转页需要的工具完整字段
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

try:
    from scripts import common as _common
except ModuleNotFoundError:
    import common as _common

_common.configure_utf8_stdout()

ROOT = _common.ROOT
DATA_DIR = _common.DATA_DIR
SITE_STATIC = ROOT / 'site' / 'static'
OUTPUT = SITE_STATIC / 'search-index.json'
TOOLS_FULL_OUTPUT = SITE_STATIC / 'tools-full.json'
SH_TZ = _common.SH_TZ

# 字段白名单：必须覆盖站内所有前端搜索脚本、Cmd+K 全局搜索、标签筛选与翻页逻辑读取的字段，
# 漏字段会直接导致搜索/筛选/随机推荐功能退化。
FIELD_KEYS = {
    'tools': (
        'id', 'name', 'description', 'category', 'pricing', 'free_quota',
        'tags', 'stars', 'stars_per_day', 'url', 'heat_score', 'legacy',
        'activity_status', 'is_archived',
    ),
    'models': ('name', 'display_name', 'author', 'pipeline_tag', 'url', 'likes'),
    'models_curated': (
        'model_id', 'name', 'provider', 'category', 'badge', 'why', 'url', 'meta',
        'freshness', 'tags', 'source', 'pricing_display', 'context_length',
        'in_usd', 'out_usd', 'iq', 'ca', 'is_open_weight', 'is_cn', 'has_free',
    ),
    'agents': (
        'name', 'description', 'type', 'pricing', 'url', 'stars',
        'stars_per_day', 'rank_score', 'agent_role', 'activity_status', 'is_archived',
    ),
    'providers': (
        'id', 'name', 'type', 'provider_kind', 'live_summary', 'url',
        'pricing', 'models', 'latest_models', 'provider_score', 'max_iq_180d',
        'openrouter_slug',
    ),
    # 新闻列表页翻页与主题标签筛选均依赖这份索引，字段与模板输出对齐
    'news': ('id', 'title', 'title_zh', 'summary', 'source', 'published', 'url', 'ai_summary', 'tags'),
}

# 索引里保留的新闻条数上限，保证 search-index.json 体积恒定。
# layouts/_default/list.html 的翻页范围依赖同一个数字（有测试校验一致性）。
NEWS_INDEX_LIMIT = 5000

# 单个文本摘要上限，避免个别长 RSS 摘要把 search-index.json 撑大（与 list.html 截断对齐）
NEWS_SUMMARY_MAX_CHARS = 180
PROVIDER_MODELS_MAX_ITEMS = 5

_FALLBACK_PLACEHOLDER_SUMMARIES = frozenset({
    '点击查看原文>', '点击查看原文', '阅读全文', '查看全文', 'Read more', 'read more',
})
PLACEHOLDER_SUMMARIES = getattr(_common, 'PLACEHOLDER_SUMMARIES', _FALLBACK_PLACEHOLDER_SUMMARIES)
_MEDIA_BOILERPLATE_RE = re.compile(
    r'(?:#欢迎关注[^\n]*$|欢迎关注[^\n]*公众号[^\n]*$|点击查看原文>?\s*$|阅读全文\s*$|查看全文\s*$)',
    re.IGNORECASE,
)


def load_items(filename: str):
    path = DATA_DIR / filename
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding='utf-8'))
    if isinstance(data, dict):
        data = data.get('items') or []
    return data if isinstance(data, list) else []


def _trim_text(value: str, max_chars: int) -> str:
    cleaned = re.sub(r'\s+', ' ', value).strip()
    if len(cleaned) <= max_chars:
        return cleaned
    return cleaned[: max_chars - 1].rstrip() + '…'


def clean_news_summary(value, max_chars: int = NEWS_SUMMARY_MAX_CHARS) -> str:
    """清理占位符（点击查看原文>/阅读全文/Read more）与公众号导流尾巴（#欢迎关注…）。"""
    if value is None:
        return ''
    cleaned_helper = getattr(_common, 'clean_summary_text', None)
    if callable(cleaned_helper):
        text = re.sub(r'\s+', ' ', str(cleaned_helper(value) or '')).strip()
    else:
        text = re.sub(r'\s+', ' ', str(value)).strip()
    text = _MEDIA_BOILERPLATE_RE.sub('', text).strip()
    if not text or text in PLACEHOLDER_SUMMARIES or text.lower() in {'read more', 'click to read'}:
        return ''
    return _trim_text(text, max_chars)


def compact(items, keys, *, string_limits=None, list_limits=None):
    """按白名单裁剪字段，跳过空值与冗余 false 布尔值，同时保留数值 0。"""
    string_limits = string_limits or {}
    list_limits = list_limits or {}
    records = []
    for item in items:
        if not isinstance(item, dict):
            continue
        record = {}
        for key in keys:
            value = item.get(key)
            # 显式使用 `is False` 而非 `== False`，避免误删数值 0（如免费模型的 in_usd=0）
            if value is None or value is False or value == '' or value == [] or value == {}:
                continue
            if isinstance(value, str) and key in string_limits:
                value = _trim_text(value, string_limits[key])
                if not value:
                    continue
            elif isinstance(value, list) and key in list_limits:
                value = value[: list_limits[key]]
                if not value:
                    continue
            record[key] = value
        if record:
            records.append(record)
    return records


def compact_news(items):
    """精简并去重新闻索引字段，清洗占位符与广告尾巴，保持 search-index.json < 500KB。"""
    records = compact(
        items,
        FIELD_KEYS['news'],
        list_limits={'tags': 2},
    )
    for record in records:
        if 'summary' in record:
            cleaned_sum = clean_news_summary(record['summary'], NEWS_SUMMARY_MAX_CHARS)
            if cleaned_sum:
                record['summary'] = cleaned_sum
            else:
                record.pop('summary', None)
        if 'ai_summary' in record:
            cleaned_ai = clean_news_summary(record['ai_summary'], NEWS_SUMMARY_MAX_CHARS)
            if cleaned_ai:
                record['ai_summary'] = cleaned_ai
            else:
                record.pop('ai_summary', None)
        # 前端只渲染 ai_summary || summary，存在有效 ai_summary 时去掉重复 summary
        if record.get('ai_summary'):
            record.pop('summary', None)
        # 中文原稿 title_zh 与 title 相同，去重保留 title；英文译文两者不同则都保留
        title = str(record.get('title') or '').strip()
        title_zh = str(record.get('title_zh') or '').strip()
        if title and title_zh and title_zh == title:
            record.pop('title_zh', None)
        # 站内已有 /news/<id>/ 详情页，有 id 时无需重复存冗长外部 url
        if record.get('id'):
            record.pop('url', None)
    return records


def _sort_tools_momentum(items: list) -> list:
    valid = [x for x in items if isinstance(x, dict)]
    return [
        t for _, t in sorted(
            enumerate(valid),
            key=lambda pair: (
                0 if str(pair[1].get('link_status') or '').lower() == 'dead' else 1,
                0 if (pair[1].get('is_archived') or str(pair[1].get('activity_status') or '').lower() == 'archived') else 1,
                0 if pair[1].get('legacy') else 1,
                0 if pair[1].get('is_directory') else 1,
                float(pair[1].get('heat_score') or pair[1].get('score') or 0),
                float(pair[1].get('stars_per_day') or 0),
                int(pair[1].get('stars') or 0),
                -pair[0],
            ),
            reverse=True,
        )
    ]


def _sort_agents_momentum(items: list) -> list:
    valid = [x for x in items if isinstance(x, dict)]
    return [
        a for _, a in sorted(
            enumerate(valid),
            key=lambda pair: (
                0 if str(pair[1].get('link_status') or '').lower() == 'dead' else 1,
                0 if (pair[1].get('is_archived') or str(pair[1].get('activity_status') or '').lower() == 'archived') else 1,
                float(pair[1].get('rank_score') or 0),
                float(pair[1].get('stars_per_day') or 0),
                int(pair[1].get('stars') or 0),
                -pair[0],
            ),
            reverse=True,
        )
    ]


def _sort_providers_momentum(items: list) -> list:
    valid = [x for x in items if isinstance(x, dict)]
    if not any(p.get('provider_score') is not None for p in valid):
        return valid
    return [
        p for _, p in sorted(
            enumerate(valid),
            key=lambda pair: (
                1 if str(pair[1].get('provider_kind') or '') in ('model_author', 'platform') else 0,
                float(pair[1].get('provider_score') or 0),
                float(pair[1].get('max_iq_180d') or 0),
                int(pair[1].get('model_count') or 0),
                -pair[0],
            ),
            reverse=True,
        )
    ]


def generate_search_index() -> str:
    news_items = compact_news(load_items('news.json'))
    # 索引由前端异步加载，必须有个恒定上限：否则新闻累积会让它无限变大。
    # 注意：layouts/_default/list.html 里的 $newsIndexLimit 必须与此一致。
    news_items = news_items[:NEWS_INDEX_LIMIT]

    index = {
        'generated_at': datetime.now(SH_TZ).strftime('%Y-%m-%d %H:%M:%S'),
        'tools': compact(_sort_tools_momentum(load_items('tools.json')), FIELD_KEYS['tools']),
        'models': compact(load_items('models.json'), FIELD_KEYS['models']),
        'models_curated': compact(load_items('models_curated.json'), FIELD_KEYS['models_curated']),
        'agents': compact(_sort_agents_momentum(load_items('agents.json')), FIELD_KEYS['agents']),
        'providers': compact(
            _sort_providers_momentum(load_items('providers.json')),
            FIELD_KEYS['providers'],
            list_limits={'models': PROVIDER_MODELS_MAX_ITEMS, 'latest_models': PROVIDER_MODELS_MAX_ITEMS},
        ),
        'news': news_items,
    }

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(
        json.dumps(index, ensure_ascii=False, separators=(',', ':')),
        encoding='utf-8',
    )

    # 对比页 / 工具跳转页需要工具的完整字段（优缺点、免费额度、适用人群等），
    # 同样走异步加载，避免内嵌进 HTML 后随工具数量增长把页面撑大。
    tools_full = load_items('tools.json')
    TOOLS_FULL_OUTPUT.write_text(
        json.dumps(tools_full, ensure_ascii=False, separators=(',', ':')),
        encoding='utf-8',
    )

    size_kb = OUTPUT.stat().st_size / 1024
    print(
        f'  ✓ 搜索索引: 工具 {len(index["tools"])} / 模型 {len(index["models"])} '
        f'/ 精选模型 {len(index["models_curated"])} / Agent {len(index["agents"])} '
        f'/ 提供商 {len(index["providers"])} / 新闻 {len(index["news"])} ({size_kb:.0f}KB)'
    )
    print(
        f'  ✓ 工具完整数据 tools-full.json: {len(tools_full)} 条 '
        f'({TOOLS_FULL_OUTPUT.stat().st_size / 1024:.0f}KB)'
    )
    return (
        f'搜索索引 {size_kb:.0f}KB（工具 {len(index["tools"])} 模型 {len(index["models"])} '
        f'精选模型 {len(index["models_curated"])} Agent {len(index["agents"])} '
        f'提供商 {len(index["providers"])} 新闻 {len(index["news"])}）'
    )


if __name__ == '__main__':
    print(generate_search_index())
