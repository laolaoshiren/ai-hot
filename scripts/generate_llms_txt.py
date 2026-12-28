#!/usr/bin/env python3
"""生成面向 AI 搜索引擎与大模型的 GEO 发现产物。

输出三份自动维护的静态文件（均在 site/static/ 下，纯 Python 标准库实现）：
  site/static/llms.txt          遵循 llmstxt.org 规范的站点核心索引（中英双语）
  site/static/llms-full.txt     结构化全站知识摘要（模型对比表、分类工具、Agent、提供商、热点），严格限制 < 500KB
  site/static/api/summary.json  机器可读的结构化 JSON 快照（统计、热点、精选模型、精选工具、提供商、飙升榜）
"""

import json
import re
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / 'data'
SITE_STATIC = ROOT / 'site' / 'static'
LLMS_TXT = SITE_STATIC / 'llms.txt'
LLMS_FULL_TXT = SITE_STATIC / 'llms-full.txt'
SUMMARY_JSON = SITE_STATIC / 'api' / 'summary.json'

BASE_URL = 'https://aihot.bt199.com'
SH_TZ = timezone(timedelta(hours=8))

# llms-full.txt 硬体积预算（严格小于 500KB，留足安全余量便于 LLM 抓取器一次完整读取）
MAX_FULL_BYTES = 450 * 1024


def _load_json(filename, default):
    path = DATA_DIR / filename
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return default


def _load_list(filename):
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


def _clean_text(text, max_len: int = 0) -> str:
    value = '' if text is None else str(text)
    value = re.sub(r'[\x00-\x1f\x7f]+', ' ', value)
    value = re.sub(r'\s+', ' ', value).strip()
    if max_len > 0 and len(value) > max_len:
        return value[: max_len - 1].rstrip() + '…'
    return value


def _md_cell(text, max_len: int = 0) -> str:
    return _clean_text(text, max_len=max_len).replace('|', '\\|')


def _zh_ratio(text: str) -> float:
    text = str(text or '')
    letters = sum(ch.isalpha() or ('\u4e00' <= ch <= '\u9fff') for ch in text)
    zh = sum('\u4e00' <= ch <= '\u9fff' for ch in text)
    return zh / max(letters, 1)


def _looks_chinese(text: str) -> bool:
    text = str(text or '').strip()
    zh = sum('\u4e00' <= ch <= '\u9fff' for ch in text)
    return zh >= 2 and _zh_ratio(text) >= 0.15


def _extract_date(raw: str) -> str:
    match = re.search(r'(\d{4}-\d{2}-\d{2})', str(raw or ''))
    return match.group(1) if match else ''


def _tool_rank_key(tool: dict):
    is_dead = str(tool.get('link_status') or '').lower() == 'dead'
    return (
        0 if is_dead else 1,
        1 if tool.get('featured') else 0,
        1 if tool.get('trending') else 0,
        int(tool.get('score') or 0),
        int(tool.get('stars') or 0),
        1 if tool.get('use_cases') else 0,
    )


def _agent_rank_key(agent: dict):
    is_dead = str(agent.get('link_status') or '').lower() == 'dead'
    return (
        0 if is_dead else 1,
        1 if agent.get('trending') else 0,
        int(agent.get('stars') or 0),
    )


def _select_featured_tools(tools: list, limit: int = 24) -> list:
    """按分类均衡挑选代表性工具，同时优先展示精选、热门与高分产品。"""
    ranked = sorted(tools, key=_tool_rank_key, reverse=True)
    selected = []
    seen = set()
    by_category = defaultdict(list)
    for tool in ranked:
        cat = _clean_text(tool.get('category') or '其他')
        by_category[cat].append(tool)

    # 先按分类轮询，确保每个主流分类都有代表工具
    categories = sorted(by_category.keys(), key=lambda c: len(by_category[c]), reverse=True)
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


def _pick_news_summary(item: dict, max_len: int = 160) -> str:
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
        cleaned = _clean_text(raw, max_len=max_len)
        if not cleaned or cleaned in {'点击查看原文>', '点击查看原文', '阅读全文', 'Read more'}:
            continue
        if lang == 'en' and not _looks_chinese(cleaned):
            continue
        return cleaned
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


def _format_model_spec(model: dict) -> str:
    parts = []
    meta = _clean_text(model.get('meta') or '')
    if meta:
        parts.append(meta)
    ctx = model.get('context_length')
    if ctx and '上下文' not in meta and str(ctx) not in meta:
        parts.append(f'{ctx} ctx')
    pricing = _clean_text(model.get('pricing_display') or '')
    if pricing:
        parts.append(pricing)
    return ' / '.join(parts)


def _build_llms_txt(ctx: dict) -> str:
    stats = ctx['stats']
    last_update = ctx['last_update']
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
            '> 中文 AI 世界实时热榜与结构化导航站，每 6 小时自动同步更新。'
            f'持续追踪 {stats["models_curated"]} 款精选前沿大模型（全库 {stats["models"]} 款）、'
            f'{stats["tools"]} 款 AI 工具、{stats["agents"]} 个 AI Agent、'
            f'{stats["providers"]} 家模型与 API 提供商，以及 {stats["news"]} 条最新 AI 行业资讯。 / '
            'Real-time Chinese AI radar & structured directory updated every 6 hours, covering flagship LLMs, '
            'categorized AI tools with pricing & alternatives, AI Agents, API providers, and curated AI news.'
        ),
        '',
        f'- **Canonical URL**: {BASE_URL}/',
        f'- **Last Updated (Asia/Shanghai)**: {last_update}',
        '- **Update Cadence**: Every 6 hours (automated pipeline)',
        '- **Primary Language**: Chinese (zh-CN), with bilingual model/tool names and English source tracking',
        f'- **Live Coverage**: {stats["tools"]} tools · {stats["models_curated"]} curated flagship models ({stats["models"]} indexed) · {stats["agents"]} agents · {stats["providers"]} providers · {stats["news"]} recent news articles',
        '',
        '## Core Sections / 核心栏目',
        '',
        f'- [首页与今日热榜]({BASE_URL}/): 实时 AI 行业热点 Top 10、每日动态速览、今日精选、热度飙升项目与前沿模型速览。',
        f'- [AI模型精选榜]({BASE_URL}/models/): 覆盖通用旗舰、编程最强、多模态、图像生成、视频生成、开源旗舰与新锐模型的实时榜单（{stats["models_curated"]} 款精选 / {stats["models"]} 款全库）。',
        f'- [AI工具大全]({BASE_URL}/tools/): {stats["tools"]} 款 AI 工具结构化目录，含分类、价格、免费额度、优缺点、适用人群与替代方案详情页。',
        f'- [AI Agent 导航]({BASE_URL}/agents/): {stats["agents"]} 个热门编程 Agent、浏览器 Agent、多 Agent 框架与工作流平台。',
        f'- [AI 提供商与 API 平台]({BASE_URL}/providers/): {stats["providers"]} 家国内外大模型厂商与 API 聚合平台，含实时模型列表与计费方式。',
        f'- [AI 实时新闻]({BASE_URL}/news/): {stats["news"]} 条站内中文解读 AI 行业资讯，追踪模型发布、开源突破、投融资与技术论文。',
        f'- [AI 工具横向对比]({BASE_URL}/compare/): 支持自定义多款 AI 工具并排对比价格、免费额度、优缺点与适用人群。',
        f'- [全站实时搜索]({BASE_URL}/search/): 跨工具、精选模型、Agent、提供商与新闻的统一检索入口（支持 `?q=<keyword>`）。',
        '',
        '## Flagship AI Models / 前沿大模型精选',
        '',
    ]

    curated_items = models_curated.get('items') or []
    selected_models = []
    by_cat = defaultdict(list)
    for m in curated_items:
        by_cat[m.get('category') or 'top'].append(m)
    # 顶级通用多取几款，其他每个分类取前 2-3 款，保持简洁高信噪比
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
        spec = _format_model_spec(m)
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
        lines.append(f'- [{name}]({detail_url}): {desc}（{" | ".join(extras)}）')

    lines.extend([
        '',
        '## Top AI Agents / 热门 AI Agent',
        '',
    ])
    for agent in ctx['top_agents'][:12]:
        name = _clean_text(agent.get('name'))
        url = _clean_text(agent.get('url')) or f'{BASE_URL}/agents/'
        atype = _clean_text(agent.get('type') or 'AI Agent')
        pricing = _clean_text(agent.get('pricing'))
        stars = agent.get('stars')
        desc = _clean_text(agent.get('description'), max_len=90)
        bits = [atype]
        if pricing:
            bits.append(pricing)
        if stars:
            bits.append(f'★ {stars}')
        lines.append(f'- [{name}]({url}): [{" · ".join(bits)}] {desc}')

    lines.extend([
        '',
        '## Major AI API Providers / 主流模型与 API 提供商',
        '',
    ])
    for prov in ctx['top_providers'][:12]:
        name = _clean_text(prov.get('name'))
        url = _clean_text(prov.get('url')) or f'{BASE_URL}/providers/'
        ptype = _clean_text(prov.get('type'))
        pricing = _clean_text(prov.get('pricing'))
        models_preview = [
            _clean_text(x) for x in (prov.get('latest_models') or prov.get('models') or [])[:3] if _clean_text(x)
        ]
        summary = _clean_text(prov.get('live_summary'), max_len=80)
        bits = [x for x in [ptype, pricing] if x]
        detail = summary or (f'代表模型: {", ".join(models_preview)}' if models_preview else '')
        lines.append(f'- [{name}]({url}): {" · ".join(bits)}{" — " + detail if detail else ""}')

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
        f'- [Full Structured Knowledge Digest (llms-full.txt)]({BASE_URL}/llms-full.txt): 完整结构化知识库（精选模型对比表、全量分类工具详解、Agent 目录、提供商与近期热点，单文件 < 500KB）。',
        f'- [Machine-Readable JSON Summary API]({BASE_URL}/api/summary.json): 结构化 JSON 快照，适合 AI Agent、脚本与第三方应用直接引用实时事实。',
        f'- [RSS Feed]({BASE_URL}/index.xml): 最新 AI 资讯与更新订阅源。',
        f'- [Sitemap Index]({BASE_URL}/sitemap.xml): 全站 XML Sitemap 索引（页面、工具详情页、新闻文章页）。',
        f'- [Search Index JSON]({BASE_URL}/search-index.json): 站内全量轻量检索索引。',
        '',
    ])
    return '\n'.join(lines)


def _build_llms_full_txt(ctx: dict) -> str:
    stats = ctx['stats']
    last_update = ctx['last_update']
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
        f'> Last Updated (Asia/Shanghai): {last_update} | Canonical Site: {BASE_URL}/ | Compact Index: {BASE_URL}/llms.txt | JSON API: {BASE_URL}/api/summary.json',
        '',
        '## 0. Site Overview & Live Snapshot / 站点概览与实时快照',
        '',
        f'- **工具总量**: {stats["tools"]} 款（均有独立静态评测页 `{BASE_URL}/tools/<id>/`）',
        f'- **精选前沿模型**: {stats["models_curated"]} 款（覆盖 OpenRouter / HuggingFace / 官方旗舰；全库收录 {stats["models"]} 款模型）',
        f'- **AI Agent**: {stats["agents"]} 个',
        f'- **AI 提供商与 API 平台**: {stats["providers"]} 家',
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

    # 1. Curated Models Comparison Table
    model_lines = [
        '## 1. Curated Flagship AI Models Comparison / 前沿大模型对比表',
        '',
        f'完整页面：{BASE_URL}/models/（更新时间：{_clean_text(models_curated.get("updated_at") or last_update)}）',
        '',
    ]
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
        model_lines.append('| 模型 | 厂商 | 定位标签 | 规格/上下文 | 发布/刷新 | 推荐理由 | 链接 |')
        model_lines.append('| --- | --- | --- | --- | --- | --- | --- |')
        for m in items:
            model_lines.append(
                '| {name} | {provider} | {badge} | {spec} | {fresh} | {why} | [详情]({url}) |'.format(
                    name=_md_cell(m.get('name')),
                    provider=_md_cell(m.get('provider')),
                    badge=_md_cell(m.get('badge')),
                    spec=_md_cell(_format_model_spec(m) or '-'),
                    fresh=_md_cell(m.get('freshness') or '-'),
                    why=_md_cell(m.get('why'), max_len=110),
                    url=_clean_text(m.get('url') or f'{BASE_URL}/models/'),
                )
            )
        model_lines.append('')
    sections.append('\n'.join(model_lines).rstrip())

    # 2. Categorized AI Tools Directory (with pricing, free_quota, use_cases, pros, cons, alternatives)
    tool_lines = [
        '## 2. AI Tools Directory & Reviews / 分类 AI 工具完整库',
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

    # 3. AI Agents Directory
    agent_lines = [
        '## 3. AI Agents Directory / AI Agent 导航目录',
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

    # 4. AI Providers & API Platforms
    provider_lines = [
        '## 4. AI Providers & API Platforms / AI 模型厂商与 API 平台',
        '',
        f'完整页面：{BASE_URL}/providers/',
        '',
    ]
    authors = [p for p in providers if p.get('provider_kind') == 'model_author']
    platforms = [p for p in providers if p.get('provider_kind') != 'model_author']
    for group_title, group_items in (('模型原生厂商', authors), ('聚合平台与基础设施', platforms)):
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
            bits = ' · '.join(x for x in [ptype, pricing] if x)
            extras = []
            if summary:
                extras.append(summary)
            if models:
                extras.append(f'代表模型：{", ".join(models)}')
            provider_lines.append(
                f'- **[{name}]({url})**{f" ({bits})" if bits else ""}{" — " + " | ".join(extras) if extras else ""}'
            )
        provider_lines.append('')
    sections.append('\n'.join(provider_lines).rstrip())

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


def _build_summary_json(ctx: dict) -> dict:
    models_curated = ctx['models_curated']
    curated_items = []
    for m in (models_curated.get('items') or []):
        entry = {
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
        if m.get('pricing_display'):
            entry['pricing_display'] = _clean_text(m.get('pricing_display'))
        if m.get('context_length'):
            entry['context_length'] = m.get('context_length')
        curated_items.append(entry)

    featured_tools = []
    for t in ctx['featured_tools'][:24]:
        tid = t.get('id') or ''
        featured_tools.append({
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
            'score': int(t.get('score') or 0),
            'detail_url': _tool_canonical_url(tid) if tid else f'{BASE_URL}/tools/',
            'url': _clean_text(t.get('url')),
        })

    top_agents = []
    for a in ctx['top_agents'][:20]:
        top_agents.append({
            'id': _clean_text(a.get('id')),
            'name': _clean_text(a.get('name')),
            'type': _clean_text(a.get('type')),
            'description': _clean_text(a.get('description')),
            'pricing': _clean_text(a.get('pricing')),
            'stars': a.get('stars'),
            'trending': bool(a.get('trending')),
            'url': _clean_text(a.get('url')),
        })

    providers_out = []
    for p in ctx['top_providers'][:20]:
        providers_out.append({
            'id': _clean_text(p.get('id')),
            'name': _clean_text(p.get('name')),
            'type': _clean_text(p.get('type')),
            'provider_kind': _clean_text(p.get('provider_kind')),
            'pricing': _clean_text(p.get('pricing')),
            'live_summary': _clean_text(p.get('live_summary')),
            'latest_models': (p.get('latest_models') or p.get('models') or [])[:5],
            'url': _clean_text(p.get('url')),
        })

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
            'description': '中文 AI 世界实时热榜与结构化目录：每 6 小时自动更新大模型、AI 工具、AI Agent、API 提供商与行业新闻。',
            'language': 'zh-CN',
            'update_frequency': 'every_6_hours',
            'llms_txt': f'{BASE_URL}/llms.txt',
            'llms_full_txt': f'{BASE_URL}/llms-full.txt',
            'rss': f'{BASE_URL}/index.xml',
            'sitemap': f'{BASE_URL}/sitemap.xml',
        },
        'generated_at': ctx['generated_at'],
        'last_update': ctx['last_update'],
        'stats': ctx['stats'],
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

    # 提供商排序：保留 providers.json 的策展顺序（前排为重点/合作厂商）并优先模型作者
    featured_tools = _select_featured_tools(tools, limit=24)
    top_agents = sorted(agents, key=_agent_rank_key, reverse=True)
    top_providers = providers
    hot_news = _normalize_hot_items(hot_data, news_items, limit=10)

    stats = {
        'tools': len(tools),
        'models': len(models),
        'models_curated': len(models_curated.get('items') or []),
        'agents': len(agents),
        'providers': len(providers),
        'news': len(news_items),
    }

    ctx = {
        'generated_at': now_str,
        'last_update': last_update,
        'stats': stats,
        'tools': tools,
        'models': models,
        'models_curated': models_curated,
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
