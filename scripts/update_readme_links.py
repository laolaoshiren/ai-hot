#!/usr/bin/env python3
"""全自动维护 README.md：零硬编码同步热点、简报、精选、飙升、前沿模型、精选工具与热搜关键词。"""

import json
import re
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

SH_TZ = timezone(timedelta(hours=8))
BASE_URL = 'https://aihot.bt199.com'

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / 'data'
README = ROOT / 'README.md'
HOT = ROOT / 'data' / 'hot.json'
BRIEFING = ROOT / 'data' / 'briefing.json'
RISING = ROOT / 'data' / 'rising.json'
META = ROOT / 'data' / 'meta.json'

# (徽章标签, 分类入口标签, 数据文件)
COUNT_TARGETS = (
    ('工具', 'AI工具', 'tools.json'),
    ('模型', 'AI模型', 'models.json'),
    ('Agent', 'AI Agent', 'agents.json'),
    ('新闻', 'AI新闻', 'news.json'),
    ('提供商', 'AI提供商', 'providers.json'),
)


def _load_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return default


def _count_items(filename):
    path = DATA_DIR / filename
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding='utf-8'))
    if isinstance(data, dict):
        data = data.get('items') or []
    return len(data) if isinstance(data, list) else None


def _sync_counts(text):
    """刷新 README 顶部的数量徽章和分类入口数字。

    这些数字原先写死在 README 里，长期与数据脱节
    （模型徽章停在 87 时 models.json 已有 399 条），这里按数据文件同步。
    """
    for badge_label, entry_label, filename in COUNT_TARGETS:
        count = _count_items(filename)
        if count is None:
            continue
        text = re.sub(rf'(badge/{re.escape(badge_label)}-)\d+', rf'\g<1>{count}', text)
        # 分类入口形如 "- [🛠️ AI工具（171）](...)"，标签前还有 emoji，不能锚定方括号
        text = re.sub(rf'({re.escape(entry_label)}（)\d+(）)', rf'\g<1>{count}\g<2>', text)
    return text


def _clean_text(value, max_len: int = 0) -> str:
    text = re.sub(r'\s+', ' ', str(value or '')).strip()
    if max_len > 0 and len(text) > max_len:
        return text[: max_len - 1].rstrip() + '…'
    return text


def _tool_url(tool_id: str) -> str:
    return f'{BASE_URL}/tools/{quote(str(tool_id).strip(), safe="-._~")}/'


def _clean_hot_summary(item):
    text = (item.get('ai_summary') or item.get('subtitle') or item.get('description') or '').strip()
    text = re.sub(r'\s+', ' ', text)
    return text[:80]


def _format_hot_meta(item):
    source = item.get('source', '')
    time = item.get('time') or item.get('detail') or ''
    tags = item.get('tags') or []
    tags_text = ' / '.join(tags[:3])
    parts = [x for x in [source, time, tags_text] if x]
    return ' · '.join(parts)


def _replace_section(text: str, heading_pattern: str, block: str) -> str:
    pattern = rf'{heading_pattern}[\s\S]*?(?=\n## |\Z)'
    if not re.search(pattern, text):
        return text
    return re.sub(pattern, lambda _m: block + '\n', text, count=1)


def _build_daily_block(daily: dict) -> str:
    spotlight = daily.get('spotlight') if isinstance(daily, dict) else None
    if not isinstance(spotlight, dict) or not spotlight.get('name'):
        return ''
    name = _clean_text(spotlight.get('name'))
    if spotlight.get('type') == 'tool' and spotlight.get('id'):
        target = _tool_url(spotlight['id'])
    else:
        target = _clean_text(spotlight.get('url') or f'{BASE_URL}/tools/')
    desc = _clean_text(spotlight.get('description') or '今日推荐 AI 产品', max_len=120)
    meta_parts = [
        _clean_text(spotlight.get('category') or ''),
        _clean_text(spotlight.get('pricing') or ''),
    ]
    meta_line = ' · '.join(p for p in meta_parts if p)
    lines = [
        '## ⭐ 今日精选',
        '',
        f'**[{name}]({target})**',
        f'- {desc}',
    ]
    if meta_line:
        lines.append(f'- `{meta_line}`')
    lines.extend(['', f'👉 [去网站直接体验更多精选工具 →]({BASE_URL}/tools/)'])
    return '\n'.join(lines)


def _build_curated_models_block(curated: dict) -> str:
    items = curated.get('items') if isinstance(curated, dict) else None
    if not isinstance(items, list) or not items:
        return ''
    by_cat = defaultdict(list)
    for item in items:
        if isinstance(item, dict):
            by_cat[item.get('category') or 'top'].append(item)

    picked = []
    for cat_id, quota in (('top', 4), ('coding', 2), ('multimodal', 1), ('open', 1)):
        picked.extend(by_cat.get(cat_id, [])[:quota])
    if len(picked) < 6:
        seen = {m.get('name') for m in picked}
        for m in items:
            if m.get('name') not in seen:
                picked.append(m)
                seen.add(m.get('name'))
            if len(picked) >= 8:
                break

    lines = ['## 🧠 前沿模型速览', '']
    for m in picked[:8]:
        name = _clean_text(m.get('name'))
        url = _clean_text(m.get('url') or f'{BASE_URL}/models/')
        provider = _clean_text(m.get('provider'))
        badge = _clean_text(m.get('badge'))
        meta = _clean_text(m.get('meta'))
        why = _clean_text(m.get('why'), max_len=72)
        tags = ' · '.join(x for x in [provider, badge, meta] if x)
        entry = f'- **[{name}]({url})**'
        if tags:
            entry += f'（`{tags}`）'
        if why:
            entry += f'：{why}'
        lines.append(entry)
    lines.extend(['', f'👉 [去网站查看全部前沿模型精选榜与开源模型 →]({BASE_URL}/models/)'])
    return '\n'.join(lines)


def _build_featured_tools_block(tools_raw) -> str:
    tools = tools_raw.get('items') if isinstance(tools_raw, dict) else tools_raw
    if not isinstance(tools, list) or not tools:
        return ''

    def rank_key(t):
        is_dead = str(t.get('link_status') or '').lower() == 'dead'
        return (
            0 if is_dead else 1,
            1 if t.get('featured') else 0,
            1 if t.get('trending') else 0,
            int(t.get('score') or 0),
            int(t.get('stars') or 0),
        )

    ranked = [t for t in sorted(tools, key=rank_key, reverse=True) if isinstance(t, dict) and t.get('id')]
    if not ranked:
        return ''

    # 优先多分类均衡挑选，避免全部挤在单一分类
    picked = []
    seen = set()
    by_cat = defaultdict(list)
    for t in ranked:
        by_cat[_clean_text(t.get('category') or '其他')].append(t)
    cats = sorted(by_cat.keys(), key=lambda c: rank_key(by_cat[c][0]), reverse=True)
    depth = 0
    while len(picked) < 8:
        added = False
        for cat in cats:
            if depth < len(by_cat[cat]):
                cand = by_cat[cat][depth]
                cid = cand.get('id')
                if cid not in seen:
                    seen.add(cid)
                    picked.append(cand)
                    added = True
                    if len(picked) >= 8:
                        break
        if not added:
            break
        depth += 1

    lines = ['## 🛠️ 值得先看的工具', '']
    for t in picked:
        name = _clean_text(t.get('name') or t.get('id'))
        url = _tool_url(t['id'])
        desc = _clean_text(t.get('description'), max_len=70)
        pricing = _clean_text(t.get('pricing'))
        entry = f'- [{name}]({url})：{desc}' if desc else f'- [{name}]({url})'
        if pricing:
            entry += f' · `{pricing}`'
        lines.append(entry)
    lines.extend(['', f'👉 [去网站看更多工具详情、对比和相关推荐 →]({BASE_URL}/tools/)'])
    return '\n'.join(lines)


def _build_keywords_block(seo: dict) -> str:
    if not isinstance(seo, dict):
        return ''
    keywords = seo.get('hot_keywords') or seo.get('homepage_keywords') or []
    cleaned = [_clean_text(k) for k in keywords if _clean_text(k)][:10]
    if not cleaned:
        return ''
    links = [f'[{kw}]({BASE_URL}/search/?q={quote(kw)})' for kw in cleaned]
    return (
        '## 🔑 热搜关键词\n\n'
        + ' · '.join(links)
        + f'\n\n👉 [去网站直接搜索这些关键词 →]({BASE_URL}/search/)'
    )


def update_readme_links():
    if not README.exists() or not HOT.exists():
        return '缺少 README.md 或 hot.json'

    text = README.read_text(encoding='utf-8')
    hot = _load_json(HOT, {})
    briefing = _load_json(BRIEFING, {})
    rising = _load_json(RISING, {})
    daily = _load_json(DATA_DIR / 'daily.json', {})
    models_curated = _load_json(DATA_DIR / 'models_curated.json', {})
    tools = _load_json(DATA_DIR / 'tools.json', [])
    seo = _load_json(DATA_DIR / 'seo.json', {})
    items = hot.get('items') or hot.get('top_20') or hot.get('hot_list') or []

    meta = _load_json(META, {})
    last_update = meta.get('last_update') or datetime.now(SH_TZ).strftime('%Y-%m-%d %H:%M:%S')
    text = re.sub(r'🕐 \*\*最近更新\*\*：.*', f'🕐 **最近更新**：{last_update}', text)
    text = _sync_counts(text)

    hot_lines = ['## 🔥 今日热点', '']
    for rank, item in enumerate(items[:10], start=1):
        target = item.get('internal_url') if item.get('type') == 'news' and item.get('internal_url') else item.get('url')
        title = item.get('title_zh') or item.get('title') or item.get('name') or '未命名'
        summary_line = _clean_hot_summary(item)
        meta_line = _format_hot_meta(item)
        hot_lines.append(f'{rank}. [{title}]({target})')
        if summary_line:
            hot_lines.append(f'   - {summary_line}')
        if meta_line:
            hot_lines.append(f'   - `{meta_line}`')
        hot_lines.append('')
    hot_block = '\n'.join(hot_lines).rstrip()
    text = _replace_section(text, r'## 🔥 今日热点', hot_block)

    summary = briefing.get('content', '').strip()
    emoji = briefing.get('emoji', '⚡')
    date = briefing.get('date', '')
    news_count = briefing.get('news_count', '')
    briefing_block = (
        f'## 🤖 AI 简报\n\n> {emoji} {summary}\n\n'
        f'`基于 {news_count} 条新闻 · {date}`\n\n'
        f'👉 [去网站看完整 AI 新闻与站内文章 →]({BASE_URL}/news/)'
    )
    text = _replace_section(text, r'## 🤖 (?:每日 AI 快报|AI 简报)', briefing_block)

    daily_block = _build_daily_block(daily)
    if daily_block:
        text = _replace_section(text, r'## ⭐ 今日精选', daily_block)

    rising_items = rising.get('items') or []
    rising_lines = []
    for item in rising_items[:5]:
        rising_lines.append(
            f"- [{item.get('name', '未命名')}]({item.get('url', f'{BASE_URL}/')})：{item.get('reason', '最近值得关注')}"
        )
    rising_block = (
        '## 📈 热度飙升\n\n'
        + '\n'.join(rising_lines)
        + f'\n\n👉 [去网站看完整热度飙升榜单 →]({BASE_URL}/)'
    )
    text = _replace_section(text, r'## 📈 热度飙升', rising_block)

    models_block = _build_curated_models_block(models_curated)
    if models_block:
        text = _replace_section(text, r'## 🧠 前沿模型速览', models_block)

    tools_block = _build_featured_tools_block(tools)
    if tools_block:
        text = _replace_section(text, r'## 🛠️ 值得先看的工具', tools_block)

    keywords_block = _build_keywords_block(seo)
    if keywords_block:
        text = _replace_section(text, r'## 🔑 热搜关键词', keywords_block)

    README.write_text(text.rstrip() + '\n', encoding='utf-8')
    return 'README 全站动态板块（热点、简报、精选、飙升、前沿模型、工具、热搜词）已自动同步'


if __name__ == '__main__':
    print(update_readme_links())
