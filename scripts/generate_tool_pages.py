#!/usr/bin/env python3
"""根据 data/tools.json 生成可收录且面向 GEO 优化的静态工具详情页。"""

import json
import re
import sys
from pathlib import Path
from urllib.parse import quote

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

ROOT = Path(__file__).resolve().parents[1]
TOOLS_JSON = ROOT / 'data' / 'tools.json'
CONTENT_DIR = ROOT / 'site' / 'content' / 'tools'
GENERATED_MARKER = '<!-- AUTO-GENERATED: tool page -->\n'


def esc(value: str) -> str:
    value = '' if value is None else str(value)
    value = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', value)
    return value.replace('\\', '\\\\').replace('"', '\\"')


def single_line(value: str) -> str:
    value = '' if value is None else str(value)
    value = re.sub(r'[\x00-\x1f\x7f]+', ' ', value)
    return re.sub(r'\s+', ' ', value).strip()


def slugify(value: str) -> str:
    value = (value or '').strip().lower()
    value = re.sub(r'[^a-z0-9\u4e00-\u9fff]+', '-', value)
    value = re.sub(r'-+', '-', value).strip('-')
    return value or 'tool'


def encode_slug(slug: str) -> str:
    return quote(str(slug or '').strip(), safe='-._~')


def toml_array(items) -> str:
    cleaned = [single_line(x) for x in (items or []) if single_line(x)]
    if not cleaned:
        return '[]'
    return '[' + ', '.join(f'"{esc(x)}"' for x in cleaned) + ']'


def build_keywords(tool: dict) -> str:
    parts = [tool.get('name', ''), tool.get('category', ''), 'AI工具', 'AI热榜']
    parts.extend([str(t).lstrip('#') for t in (tool.get('tags') or [])][:6])
    if tool.get('free_quota'):
        parts.append('免费额度')
    if tool.get('alternatives'):
        parts.append('替代方案')
    seen = []
    for item in parts:
        item = single_line(item)
        if item and item not in seen:
            seen.append(item)
    return ', '.join(seen)


def _resolve_tool(alt_id: str, tools_by_id: dict):
    key = single_line(alt_id)
    if not key:
        return None
    if key in tools_by_id:
        return tools_by_id[key]
    low = key.lower()
    for tid, tool in tools_by_id.items():
        if tid.lower() == low or single_line(tool.get('name', '')).lower() == low:
            return tool
    for tid, tool in tools_by_id.items():
        if tid.lower().endswith(f'-{low}'):
            return tool
    return None


def _ensure_period(text: str) -> str:
    text = single_line(text)
    if not text:
        return ''
    if text[-1] in '。！？.!?':
        return text
    return text + '。'


def _build_body(tool: dict, tools_by_id: dict) -> list:
    name = single_line(tool.get('name') or tool.get('id') or '')
    category = single_line(tool.get('category') or 'AI工具')
    description = single_line(tool.get('description') or '')
    official_url = single_line(tool.get('url') or '')
    pricing = single_line(tool.get('pricing') or '')
    free_quota = single_line(tool.get('free_quota') or '')
    use_cases = single_line(tool.get('use_cases') or '')
    tags = [single_line(t) for t in (tool.get('tags') or []) if single_line(t)]
    pros = [single_line(x) for x in (tool.get('pros') or []) if single_line(x)]
    cons = [single_line(x) for x in (tool.get('cons') or []) if single_line(x)]
    best_for = [single_line(x) for x in (tool.get('best_for') or []) if single_line(x)]
    alternatives = [single_line(x) for x in (tool.get('alternatives') or []) if single_line(x)]

    lead = f'{name} 是一款面向「{category}」场景的 AI 工具。'
    if description:
        lead += _ensure_period(description)
    body = [lead, '']

    # 核心信息一览（便于搜索引擎摘要与 AI 引用）
    facts = [f'- **所属分类**：{category}']
    if pricing:
        facts.append(f'- **定价方式**：{pricing}')
    if free_quota:
        facts.append(f'- **免费额度**：{free_quota}')
    if official_url:
        facts.append(f'- **官方网站**：[{official_url}]({official_url})')
    if tags:
        facts.append(f'- **关键标签**：{" / ".join(tags[:8])}')
    body.extend(['## 核心信息一览', ''] + facts + [''])

    if use_cases or best_for:
        body.extend(['## 适用场景与人群', ''])
        if use_cases:
            body.append(f'- **典型场景**：{use_cases}')
        if best_for:
            body.append(f'- **适合人群**：{"、".join(best_for)}')
        body.append('')

    if pros or cons:
        body.extend(['## 核心优点与局限', ''])
        if pros:
            body.append(f'- **主要优点**：{"；".join(pros)}')
        if cons:
            body.append(f'- **主要不足**：{"；".join(cons)}')
        body.append('')

    if alternatives:
        body.extend(['## 常见替代方案', ''])
        for alt_id in alternatives:
            alt = _resolve_tool(alt_id, tools_by_id)
            if alt:
                resolved_id = single_line(alt.get('id') or alt_id)
                alt_name = single_line(alt.get('name') or resolved_id)
                alt_desc = single_line(alt.get('description') or '')
                alt_price = single_line(alt.get('pricing') or '')
                suffix = f'：{alt_desc}' if alt_desc else ''
                if alt_price:
                    suffix += f'（{alt_price}）'
                body.append(f'- [{alt_name}](/tools/{encode_slug(resolved_id)}/){suffix}')
            else:
                body.append(f'- {alt_id}')
        body.append('')

    return body


def build_page(tool: dict, tools_by_id: dict = None) -> str:
    tools_by_id = tools_by_id or {}
    tool_id = single_line(tool.get('id') or slugify(tool.get('name', '')))
    name = single_line(tool.get('name') or tool_id)
    category = single_line(tool.get('category') or 'AI工具')
    description = single_line(tool.get('description') or f'{name} 的价格、功能、优缺点与替代方案。')
    pricing = single_line(tool.get('pricing') or '')
    free_quota = single_line(tool.get('free_quota') or '')
    alternatives = [single_line(x) for x in (tool.get('alternatives') or []) if single_line(x)]
    alternative_names = []
    for alt_id in alternatives:
        alt = _resolve_tool(alt_id, tools_by_id)
        alternative_names.append(single_line((alt or {}).get('name') or alt_id))

    seo_title = f'{name} 是什么？价格、免费额度、优缺点与替代方案 - AI热榜'
    desc_parts = [f'{name}：{description}']
    if pricing:
        desc_parts.append(f'定价：{pricing}。')
    if free_quota:
        desc_parts.append(f'免费额度：{free_quota}。')
    desc_parts.append('提供适用场景、核心优缺点与常见替代方案对比，助你快速选型。')
    seo_description = single_line(' '.join(desc_parts))[:165]

    lines = [
        '+++',
        f'title = "{esc(name)}"',
        f'description = "{esc(description)}"',
        f'seo_title = "{esc(seo_title)}"',
        f'seo_description = "{esc(seo_description)}"',
        f'seo_keywords = "{esc(build_keywords(tool))}"',
        f'slug = "{esc(tool_id)}"',
        'type = "tools"',
        '',
        '[params]',
        f'id = "{esc(tool_id)}"',
        f'name = "{esc(name)}"',
        f'url = "{esc(single_line(tool.get("url", "")))}"',
        f'category = "{esc(category)}"',
        f'pricing = "{esc(pricing)}"',
        f'free_quota = "{esc(free_quota)}"',
        f'difficulty = {int(tool.get("difficulty", 0) or 0)}',
        f'trending = {str(bool(tool.get("trending"))).lower()}',
        f'featured = {str(bool(tool.get("featured"))).lower()}',
        f'use_cases = "{esc(single_line(tool.get("use_cases", "")))}"',
        f'score = {int(tool.get("score", 0) or 0)}',
        f'tags = {toml_array(tool.get("tags") or [])}',
        f'pros = {toml_array(tool.get("pros") or [])}',
        f'cons = {toml_array(tool.get("cons") or [])}',
        f'best_for = {toml_array(tool.get("best_for") or [])}',
        f'alternatives = {toml_array(alternatives)}',
        f'alternative_names = {toml_array(alternative_names)}',
        '+++',
        '',
        GENERATED_MARKER.rstrip(),
        '',
    ]
    lines.extend(_build_body(tool, tools_by_id))
    return '\n'.join(lines).rstrip() + '\n'


def generate_tool_pages() -> str:
    tools = json.loads(TOOLS_JSON.read_text(encoding='utf-8'))
    CONTENT_DIR.mkdir(parents=True, exist_ok=True)
    tools_by_id = {
        single_line(t.get('id') or slugify(t.get('name', ''))): t
        for t in tools if isinstance(t, dict)
    }

    keep = {'_index.md'}
    generated = 0
    for tool in tools:
        tool_id = single_line(tool.get('id') or slugify(tool.get('name', '')))
        path = CONTENT_DIR / f'{tool_id}.md'
        path.write_text(build_page(tool, tools_by_id=tools_by_id), encoding='utf-8')
        keep.add(path.name)
        generated += 1

    for path in CONTENT_DIR.glob('*.md'):
        if path.name not in keep:
            text = path.read_text(encoding='utf-8', errors='ignore')
            if GENERATED_MARKER in text:
                path.unlink()

    return f'生成 {generated} 个静态工具详情页'


if __name__ == '__main__':
    print(generate_tool_pages())
