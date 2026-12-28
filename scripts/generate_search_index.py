#!/usr/bin/env python3
"""生成前端异步加载的数据文件（site/static/ 下）

页面原先用 Hugo 的 `jsonify` 把完整 data/*.json 内嵌进 HTML：news.json 涨到
35MB 后首页 HTML 接近 70MB、搜索页 36MB，移动端基本打不开。改成按需 fetch：
首屏 HTML 保持轻量，数据异步拉取，页面体积也就不再随数据量增长。

输出两类文件：
  search-index.json  首页/搜索页/Cmd+K 全局检索/新闻列表翻页用的精简字段索引
                     （涵盖 tools、models、models_curated、agents、providers、news）
  tools-full.json    对比页与工具跳转页需要的工具完整字段
"""

import json
import re
import sys
from pathlib import Path
from datetime import datetime, timedelta, timezone

# Windows 控制台默认 GBK，直接打印 ✓ 会抛 UnicodeEncodeError，
# 这里固定 UTF-8 输出，保证本地也能运行（Linux CI 行为不变）。
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / 'data'
SITE_STATIC = ROOT / 'site' / 'static'
OUTPUT = SITE_STATIC / 'search-index.json'
TOOLS_FULL_OUTPUT = SITE_STATIC / 'tools-full.json'
# 用固定 UTC+8 而不是 ZoneInfo("Asia/Shanghai")：中国不实行夏令时，
# 结果一致，同时避免 Windows 本地缺 tzdata 时脚本直接报错。
SH_TZ = timezone(timedelta(hours=8))

# 字段白名单：必须覆盖站内所有前端搜索脚本、Cmd+K 全局搜索与翻页逻辑读取的字段，
# 漏字段会直接导致搜索/随机推荐功能退化。
FIELD_KEYS = {
    'tools': ('id', 'name', 'description', 'category', 'pricing', 'free_quota', 'tags', 'stars', 'url'),
    'models': ('name', 'display_name', 'author', 'pipeline_tag', 'url', 'likes'),
    'models_curated': (
        'name', 'provider', 'category', 'badge', 'why', 'url', 'meta',
        'freshness', 'tags', 'source', 'pricing_display', 'context_length',
    ),
    'agents': ('name', 'description', 'type', 'pricing', 'url', 'stars'),
    'providers': (
        'id', 'name', 'type', 'provider_kind', 'live_summary', 'url',
        'pricing', 'models', 'latest_models',
    ),
    # 新闻列表页翻页时也用这份索引渲染后续页，字段要与模板输出对齐
    'news': ('id', 'title', 'title_zh', 'summary', 'source', 'published', 'url', 'ai_summary'),
}

# 索引里保留的新闻条数上限，保证 search-index.json 体积恒定。
# layouts/_default/list.html 的翻页范围依赖同一个数字（有测试校验一致性）。
NEWS_INDEX_LIMIT = 5000

# 单个文本摘要上限，避免个别长 RSS 摘要把 search-index.json 撑大（与 list.html 截断对齐）
NEWS_SUMMARY_MAX_CHARS = 180
PROVIDER_MODELS_MAX_ITEMS = 5
PLACEHOLDER_SUMMARIES = frozenset({'点击查看原文>', '点击查看原文', '阅读全文', 'Read more'})


def load_items(filename):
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


def compact(items, keys, *, string_limits=None, list_limits=None):
    """按白名单裁剪字段，跳过空值，避免把 null 写进索引。"""
    string_limits = string_limits or {}
    list_limits = list_limits or {}
    records = []
    for item in items:
        if not isinstance(item, dict):
            continue
        record = {}
        for key in keys:
            value = item.get(key)
            if value is None or value == '' or value == [] or value == {}:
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
    """精简并去重新闻索引字段，保持 search-index.json 长期稳定在 500KB 以内。"""
    records = compact(
        items,
        FIELD_KEYS['news'],
        string_limits={'summary': NEWS_SUMMARY_MAX_CHARS, 'ai_summary': NEWS_SUMMARY_MAX_CHARS},
    )
    for record in records:
        if record.get('summary') in PLACEHOLDER_SUMMARIES:
            record.pop('summary', None)
        # 前端只渲染 ai_summary || summary，存在 ai_summary 时去掉重复 summary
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


def generate_search_index():
    news_items = compact_news(load_items('news.json'))
    # 索引由前端异步加载，必须有个恒定上限：否则新闻累积会让它无限变大
    # （4400 条约 2MB，2 万条就是 10MB）。只保留最近的，旧新闻仍可通过
    # sitemap-news.xml 被搜索引擎发现。
    # 注意：layouts/_default/list.html 里的 $newsIndexLimit 必须与此一致。
    news_items = news_items[:NEWS_INDEX_LIMIT]

    index = {
        'generated_at': datetime.now(SH_TZ).strftime('%Y-%m-%d %H:%M:%S'),
        'tools': compact(load_items('tools.json'), FIELD_KEYS['tools']),
        'models': compact(load_items('models.json'), FIELD_KEYS['models']),
        'models_curated': compact(load_items('models_curated.json'), FIELD_KEYS['models_curated']),
        'agents': compact(load_items('agents.json'), FIELD_KEYS['agents']),
        'providers': compact(
            load_items('providers.json'),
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
