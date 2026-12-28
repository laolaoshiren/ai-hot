#!/usr/bin/env python3
"""全自动维护 README.md：零硬编码同步前沿大模型决策台、热点、简报、精选、飙升、工具与热搜关键词。"""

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

SH_TZ = _common.SH_TZ
BASE_URL = 'https://aihot.bt199.com'
DEFAULT_USD_CNY = 7.25

ROOT = _common.ROOT
DATA_DIR = _common.DATA_DIR
README = ROOT / 'README.md'
HOT = DATA_DIR / 'hot.json'
BRIEFING = DATA_DIR / 'briefing.json'
RISING = DATA_DIR / 'rising.json'
META = DATA_DIR / 'meta.json'

# (徽章标签, 分类入口标签, 数据文件)
COUNT_TARGETS = (
    ('工具', 'AI工具', 'tools.json'),
    ('模型', 'AI模型', 'models.json'),
    ('Agent', 'AI Agent', 'agents.json'),
    ('新闻', 'AI新闻', 'news.json'),
    ('提供商', 'AI提供商', 'providers.json'),
)

_PRICE_PAIR_RE = re.compile(r'\$([\d.]+)\s*/\s*\$([\d.]+)')
_BOILERPLATE_RE = re.compile(
    r'(?:#欢迎关注[^\n]*$|欢迎关注[^\n]*公众号[^\n]*$|点击查看原文>?\s*$|阅读全文\s*$|查看全文\s*$)',
    re.IGNORECASE,
)
_PLACEHOLDERS = getattr(_common, 'PLACEHOLDER_SUMMARIES', frozenset({
    '点击查看原文>', '点击查看原文', '阅读全文', '查看全文', 'Read more', 'read more',
}))


def _load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return default


def _count_items(filename: str) -> int | None:
    path = DATA_DIR / filename
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding='utf-8'))
    if isinstance(data, dict):
        data = data.get('items') or []
    return len(data) if isinstance(data, list) else None


def _sync_counts(text: str) -> str:
    """刷新 README 顶部的数量徽章和分类入口数字。"""
    for badge_label, entry_label, filename in COUNT_TARGETS:
        count = _count_items(filename)
        if count is None:
            continue
        text = re.sub(rf'(badge/{re.escape(badge_label)}-)\d+', rf'\g<1>{count}', text)
        text = re.sub(rf'({re.escape(entry_label)}（)\d+(）)', rf'\g<1>{count}\g<2>', text)
    return text


def _clean_text(value: Any, max_len: int = 0) -> str:
    text = _common.clean_line(value)
    if max_len > 0 and len(text) > max_len:
        return text[: max_len - 1].rstrip() + '…'
    return text


def _md_cell(value: Any, max_len: int = 0) -> str:
    return _clean_text(value, max_len=max_len).replace('|', '\\|')


def _fmt_num(val: float) -> str:
    if val == 0:
        return '0'
    if val >= 10:
        return f'{val:.1f}'.rstrip('0').rstrip('.')
    if val >= 0.1:
        return f'{val:.2f}'.rstrip('0').rstrip('.')
    return f'{val:.3f}'.rstrip('0').rstrip('.')


def _extract_usd_prices(model: dict[str, Any]) -> tuple[float | None, float | None]:
    in_raw, out_raw = model.get('in_usd'), model.get('out_usd')
    if in_raw is not None and out_raw is not None:
        try:
            in_f, out_f = float(in_raw), float(out_raw)
            if in_f >= 0 and out_f >= 0:
                return in_f, out_f
        except (TypeError, ValueError):
            pass
    m = _PRICE_PAIR_RE.search(str(model.get('pricing_display') or ''))
    if m:
        try:
            return float(m.group(1)), float(m.group(2))
        except ValueError:
            pass
    return None, None


def _format_model_price(model: dict[str, Any], usd_cny: float = DEFAULT_USD_CNY) -> str:
    in_usd, out_usd = _extract_usd_prices(model)
    if in_usd is not None and out_usd is not None:
        if in_usd == 0 and out_usd == 0:
            return '免费 ($0 / ¥0)'
        return (
            f'${_fmt_num(in_usd)}/${_fmt_num(out_usd)} '
            f'(¥{_fmt_num(in_usd * usd_cny)}/¥{_fmt_num(out_usd * usd_cny)})'
        )
    return _clean_text(model.get('pricing_display') or '') or '-'


def _format_benchmark(model: dict[str, Any]) -> str:
    iq, ca = model.get('iq'), model.get('ca')
    bits = []
    if iq is not None:
        bits.append(f'IQ {iq}')
    if ca is not None:
        bits.append(f'编码 {ca}')
    return ' / '.join(bits) if bits else '-'


def _tool_url(tool_id: str) -> str:
    return f'{BASE_URL}/tools/{quote(str(tool_id).strip(), safe="-._~")}/'


def _clean_hot_summary(item: dict[str, Any]) -> str:
    raw = item.get('ai_summary') or item.get('subtitle') or item.get('description') or ''
    text = _BOILERPLATE_RE.sub('', _clean_text(raw)).strip()
    if not text or text in _PLACEHOLDERS:
        return ''
    trunc_helper = getattr(_common, 'truncate_sentence_zh', None)
    if callable(trunc_helper):
        return _clean_text(trunc_helper(text, limit=90))
    if len(text) <= 90:
        return text
    window = text[:90]
    for punct in ('。', '！', '？', '；', '，', ' '):
        pos = window.rfind(punct)
        if pos >= 52:
            return window[: pos + (1 if punct in '。！？；' else 0)].rstrip('， ') + ('' if punct in '。！？；' else '…')
    return window[:89].rstrip() + '…'


def _format_hot_meta(item: dict[str, Any]) -> str:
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
    usd_cny = float(curated.get('usd_cny') or DEFAULT_USD_CNY)
    by_cat = defaultdict(list)
    for item in items:
        if isinstance(item, dict):
            by_cat[item.get('category') or 'top'].append(item)

    picked = []
    seen = set()
    for cat_id, quota in (('top', 4), ('coding', 2), ('open', 1), ('watch', 1)):
        for m in by_cat.get(cat_id, []):
            mname = m.get('name')
            if mname and mname not in seen:
                picked.append(m)
                seen.add(mname)
                if sum(1 for x in picked if x.get('category') == cat_id) >= quota:
                    break
    if len(picked) < 8:
        for m in items:
            mname = m.get('name')
            if mname and mname not in seen:
                picked.append(m)
                seen.add(mname)
            if len(picked) >= 8:
                break

    has_bench = any(m.get('iq') is not None or m.get('ca') is not None for m in picked)
    lines = [
        '## 🏆 前沿大模型实时雷达 & 选型决策台',
        '',
        (
            '**场景直达：** '
            f'[💻 写代码 / Agent]({BASE_URL}/models/?tab=coding) · '
            f'[🧠 最强复杂推理]({BASE_URL}/models/?tab=reasoning) · '
            f'[💸 低价 / 免费主力]({BASE_URL}/models/?tab=budget) · '
            f'[🇨🇳 国产最强直连]({BASE_URL}/models/?tab=cn) · '
            f'[🌍 开源可自部署]({BASE_URL}/models/?tab=open) · '
            f'[🎨 多模态 / 生图 / 视频]({BASE_URL}/models/?tab=multimodal)'
        ),
        '',
    ]
    if has_bench:
        lines.extend([
            f'| 模型 | 厂商 | 定位 | 上下文 | API 价格（$/¥ per 1M，汇率 {usd_cny:.2f}） | 基准（IQ/编码） | 更新 |',
            '| --- | --- | --- | --- | --- | --- | --- |',
        ])
    else:
        lines.extend([
            f'| 模型 | 厂商 | 定位 | 上下文 | API 价格（$/¥ per 1M，汇率 {usd_cny:.2f}） | 更新 |',
            '| --- | --- | --- | --- | --- | --- |',
        ])

    for m in picked[:8]:
        name = _md_cell(m.get('name'))
        url = _clean_text(m.get('url') or f'{BASE_URL}/models/')
        provider = _md_cell(m.get('provider') or '-')
        badge = _md_cell(m.get('badge') or '-')
        meta = _md_cell(m.get('meta') or '-')
        price = _md_cell(_format_model_price(m, usd_cny=usd_cny))
        fresh = _md_cell(m.get('freshness') or '-')
        if has_bench:
            bench = _md_cell(_format_benchmark(m))
            lines.append(f'| **[{name}]({url})** | {provider} | {badge} | {meta} | {price} | {bench} | {fresh} |')
        else:
            lines.append(f'| **[{name}]({url})** | {provider} | {badge} | {meta} | {price} | {fresh} |')

    lines.extend([
        '',
        f'👉 [打开完整大模型选型台（USD/RMB 一键换算、交互式 API 月费计算器、30 天上新雷达与 4 模型对比）→]({BASE_URL}/models/)',
    ])
    return '\n'.join(lines)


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


def _build_featured_tools_block(tools_raw, agents_raw=None, providers_raw=None) -> str:
    tools = tools_raw.get('items') if isinstance(tools_raw, dict) else tools_raw
    if not isinstance(tools, list) or not tools:
        return ''

    def rank_key(t):
        is_dead = str(t.get('link_status') or '').lower() == 'dead'
        is_archived = _is_archived_item(t)
        is_legacy = bool(t.get('legacy'))
        is_dir = bool(t.get('is_directory'))
        is_stale = _is_stale_push(t)
        return (
            0 if is_dead else 1,
            0 if is_archived else 1,
            0 if is_dir else 1,
            0 if is_legacy else 1,
            0 if is_stale else 1,
            float(t.get('heat_score') or t.get('score') or 0),
            float(t.get('stars_per_day') or 0),
            1 if t.get('featured') else 0,
            1 if t.get('trending') else 0,
            int(t.get('stars') or 0),
        )

    ranked = [t for t in sorted(tools, key=rank_key, reverse=True) if isinstance(t, dict) and t.get('id')]
    if not ranked:
        return ''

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
        badges = []
        if pricing:
            badges.append(f'`{pricing}`')
        spd = t.get('stars_per_day')
        if spd is not None and not _is_archived_item(t):
            try:
                if float(spd) >= 10:
                    badges.append(f'`⚡+{float(spd):.0f}★/天`')
            except (TypeError, ValueError):
                pass
        if badges:
            entry += ' · ' + ' '.join(badges)
        lines.append(entry)

    # 动态附带核心高动量 Agent 与前沿模型原厂 Top 5 速览（数据存在时自动渲染）
    agents = agents_raw.get('items') if isinstance(agents_raw, dict) else (agents_raw or [])
    if isinstance(agents, list) and agents:
        core_agents = [
            a for a in agents
            if isinstance(a, dict)
            and a.get('name')
            and str(a.get('link_status') or '').lower() != 'dead'
            and not _is_archived_item(a)
            and str(a.get('agent_role') or '').lower() != 'ecosystem'
            and not _is_stale_push(a)
        ]
        core_agents.sort(
            key=lambda a: (
                float(a.get('rank_score') or 0),
                float(a.get('stars_per_day') or 0),
                int(a.get('stars') or 0),
            ),
            reverse=True,
        )
        if core_agents:
            a_links = [
                f'[{_clean_text(a["name"])}]({_clean_text(a.get("url") or f"{BASE_URL}/agents/")})'
                for a in core_agents[:5]
            ]
            lines.extend(['', f'**🤖 核心高动量 Agent：** {" · ".join(a_links)}'])

    providers = providers_raw.get('items') if isinstance(providers_raw, dict) else (providers_raw or [])
    if isinstance(providers, list) and providers:
        authors = [
            p for p in providers
            if isinstance(p, dict) and p.get('provider_kind') == 'model_author' and p.get('name')
        ]
        authors.sort(
            key=lambda p: (
                float(p.get('provider_score') or 0),
                float(p.get('max_iq_180d') or 0),
                int(p.get('model_count') or 0),
            ),
            reverse=True,
        )
        if authors:
            p_links = []
            for p in authors[:5]:
                pname = _clean_text(p['name'])
                or_slug = _clean_text(p.get('openrouter_slug') or '')
                purl = f'{BASE_URL}/models/?provider={quote(or_slug, safe="-._~")}' if or_slug else _clean_text(p.get('url') or f'{BASE_URL}/providers/')
                iq = p.get('max_iq_180d')
                label = f'{pname} (IQ {iq})' if iq is not None else pname
                p_links.append(f'[{label}]({purl})')
            lines.extend(['', f'**🏆 前沿模型原厂 Top 5：** {" · ".join(p_links)}'])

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


def update_readme_links() -> str:
    if not README.exists() or not HOT.exists():
        return '缺少 README.md 或 hot.json'

    text = README.read_text(encoding='utf-8')
    hot = _load_json(HOT, {})
    briefing = _load_json(BRIEFING, {})
    rising = _load_json(RISING, {})
    daily = _load_json(DATA_DIR / 'daily.json', {})
    models_curated = _load_json(DATA_DIR / 'models_curated.json', {})
    tools = _load_json(DATA_DIR / 'tools.json', [])
    agents = _load_json(DATA_DIR / 'agents.json', [])
    providers = _load_json(DATA_DIR / 'providers.json', [])
    seo = _load_json(DATA_DIR / 'seo.json', {})
    items = hot.get('items') or hot.get('top_20') or hot.get('hot_list') or []

    meta = _load_json(META, {})
    last_update = meta.get('last_update') or datetime.now(SH_TZ).strftime('%Y-%m-%d %H:%M:%S')
    text = re.sub(r'🕐 \*\*最近更新\*\*：.*', f'🕐 **最近更新**：{last_update}', text)
    text = re.sub(r'badge/更新频率-每\s*6\s*小时-', 'badge/更新频率-每日自动更新-', text)
    text = re.sub(r'每\s*6\s*小时自动(?:同步|更新)', '每日自动更新', text)
    text = re.sub(r'每\s*6\s*小时自动生成', '每日自动生成', text)
    text = _sync_counts(text)

    models_block = _build_curated_models_block(models_curated)
    if models_block:
        text = _replace_section(text, r'## (?:🏆 前沿大模型实时雷达 & 选型决策台|🧠 前沿模型速览)', models_block)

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

    tools_block = _build_featured_tools_block(tools, agents, providers)
    if tools_block:
        text = _replace_section(text, r'## 🛠️ 值得先看的工具', tools_block)

    keywords_block = _build_keywords_block(seo)
    if keywords_block:
        text = _replace_section(text, r'## 🔑 热搜关键词', keywords_block)

    README.write_text(text.rstrip() + '\n', encoding='utf-8')
    return 'README 全站动态板块（前沿大模型决策台、热点、简报、精选、飙升、工具、热搜词）已自动同步'


if __name__ == '__main__':
    print(update_readme_links())
