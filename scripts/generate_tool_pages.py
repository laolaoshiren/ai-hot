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
REDIRECTS_JSON = ROOT / 'data' / 'tools_redirects.json'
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
    stars_val = tool.get('stars')
    spd_val = tool.get('stars_per_day')
    act_status = single_line(tool.get('activity_status') or '')
    is_arch = bool(tool.get('is_archived'))
    if stars_val:
        try:
            st_num = int(stars_val)
        except (TypeError, ValueError):
            st_num = 0
        if st_num > 0:
            oss_bits = [f'★ {st_num:,}']
            if spd_val is not None:
                try:
                    spd_f = float(spd_val)
                    if spd_f >= 10:
                        oss_bits.append(f'近期增速 +{spd_f:.0f}★/天')
                except (TypeError, ValueError):
                    pass
            if is_arch or act_status == 'archived':
                oss_bits.append('仓库已归档')
            elif act_status == 'hot':
                oss_bits.append('近期高热')
            elif act_status == 'cooling':
                oss_bits.append('更新放缓')
            facts.append(f'- **开源活跃度**：{" · ".join(oss_bits)}')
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


def load_redirects(path: Path = None) -> dict:
    """加载退役/更名工具的重定向与别名配置，文件缺失时安全返回空字典。"""
    target = Path(path) if path is not None else REDIRECTS_JSON
    if not target.exists():
        return {}
    try:
        data = json.loads(target.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def build_page(tool: dict, tools_by_id: dict = None, aliases: list = None) -> str:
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
    alias_paths = sorted({single_line(a) for a in (aliases or []) if single_line(a)})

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
    ]
    if alias_paths:
        lines.append(f'aliases = {toml_array(alias_paths)}')
    activity_status = single_line(tool.get('activity_status') or '')
    is_archived = bool(tool.get('is_archived'))
    if not activity_status and is_archived:
        activity_status = 'archived'
    try:
        spd_num = round(float(tool.get('stars_per_day')), 2) if tool.get('stars_per_day') is not None else 0.0
    except (TypeError, ValueError):
        spd_num = 0.0
    dsp_num = None
    if tool.get('days_since_push') is not None:
        try:
            dsp_num = round(float(tool.get('days_since_push')), 1)
        except (TypeError, ValueError):
            dsp_num = None

    lines.extend([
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
        f'activity_status = "{esc(activity_status)}"',
        f'is_archived = {str(is_archived).lower()}',
        f'stars_per_day = {spd_num}',
    ])
    if dsp_num is not None:
        lines.append(f'days_since_push = {dsp_num}')
    lines.extend([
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
    ])
    lines.extend(_build_body(tool, tools_by_id))
    return '\n'.join(lines).rstrip() + '\n'


def build_redirect_page(slug: str, entry: dict, tools_by_id: dict = None) -> str:
    """为已下线/停止服务的工具生成永久归档存根页，确保旧索引 URL 永不 404。"""
    tools_by_id = tools_by_id or {}
    slug = single_line(slug)
    name = single_line(entry.get('name') or slug)
    category = single_line(entry.get('category') or 'AI工具')
    target_url = single_line(entry.get('target_url') or f'/tools/#cat-{category}')
    reason = single_line(entry.get('reason') or f'{name} 已停止原有服务或下架，推荐浏览同类活跃 AI 工具。')
    alternatives = [single_line(x) for x in (entry.get('alternatives') or []) if single_line(x)]
    alternative_names = []
    for alt_id in alternatives:
        alt = _resolve_tool(alt_id, tools_by_id)
        alternative_names.append(single_line((alt or {}).get('name') or alt_id))

    alt_hint = f'推荐替代方案：{"、".join(alternative_names)}。' if alternative_names else ''
    seo_title = f'{name}（已下线归档）｜替代工具推荐 - AI热榜'
    seo_description = single_line(f'{_ensure_period(reason)} {alt_hint}可前往 AI热榜工具库查看活跃替代品。')[:165]
    keywords = ', '.join(dict.fromkeys(
        x for x in [name, category, 'AI工具', '替代方案', '已下线归档', 'AI热榜', *alternative_names[:4]] if x
    ))

    body = [
        f'> 📦 **工具归档提示**：{_ensure_period(reason)}',
        '',
    ]
    if alternatives:
        body.extend(['## 推荐替代方案', ''])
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
    body.append(f'👉 [浏览全部「{category}」分类 AI 工具]({target_url})')

    lines = [
        '+++',
        f'title = "{esc(name)}（已下线归档）"',
        f'description = "{esc(reason)}"',
        f'seo_title = "{esc(seo_title)}"',
        f'seo_description = "{esc(seo_description)}"',
        f'seo_keywords = "{esc(keywords)}"',
        f'slug = "{esc(slug)}"',
        'type = "tools"',
        '',
        '[params]',
        f'id = "{esc(slug)}"',
        f'name = "{esc(name)}"',
        f'category = "{esc(category)}"',
        'archived = true',
        f'redirect_url = "{esc(target_url)}"',
        f'redirect_reason = "{esc(reason)}"',
        f'alternatives = {toml_array(alternatives)}',
        f'alternative_names = {toml_array(alternative_names)}',
        '+++',
        '',
        GENERATED_MARKER.rstrip(),
        '',
        *body,
    ]
    return '\n'.join(lines).rstrip() + '\n'


def generate_tool_pages() -> str:
    tools = json.loads(TOOLS_JSON.read_text(encoding='utf-8'))
    redirects = load_redirects()
    CONTENT_DIR.mkdir(parents=True, exist_ok=True)
    tools_by_id = {
        single_line(t.get('id') or slugify(t.get('name', ''))): t
        for t in tools if isinstance(t, dict)
    }

    aliases_by_target = {}
    alias_count = 0
    for raw_slug, entry in sorted(redirects.items()):
        if not isinstance(entry, dict):
            continue
        if single_line(entry.get('action') or '').lower() != 'alias':
            continue
        slug = single_line(raw_slug)
        target_id = single_line(entry.get('target_tool_id') or '')
        if not slug or not target_id or slug in tools_by_id or target_id not in tools_by_id:
            continue
        aliases_by_target.setdefault(target_id, []).append(f'/tools/{slug}/')
        alias_count += 1

    keep = {'_index.md'}
    generated = 0
    for tool in tools:
        tool_id = single_line(tool.get('id') or slugify(tool.get('name', '')))
        path = CONTENT_DIR / f'{tool_id}.md'
        path.write_text(
            build_page(tool, tools_by_id=tools_by_id, aliases=aliases_by_target.get(tool_id)),
            encoding='utf-8',
        )
        keep.add(path.name)
        generated += 1

    redirect_count = 0
    for raw_slug, entry in sorted(redirects.items()):
        if not isinstance(entry, dict):
            continue
        if single_line(entry.get('action') or '').lower() != 'redirect':
            continue
        slug = single_line(raw_slug)
        if not slug or slug in tools_by_id:
            continue
        path = CONTENT_DIR / f'{slug}.md'
        path.write_text(build_redirect_page(slug, entry, tools_by_id=tools_by_id), encoding='utf-8')
        keep.add(path.name)
        redirect_count += 1

    for path in CONTENT_DIR.glob('*.md'):
        if path.name not in keep:
            text = path.read_text(encoding='utf-8', errors='ignore')
            if GENERATED_MARKER in text:
                path.unlink()

    if alias_count or redirect_count:
        return f'生成 {generated} 个静态工具详情页（含 {alias_count} 条别名重定向、{redirect_count} 个已下线归档页）'
    return f'生成 {generated} 个静态工具详情页'


if __name__ == '__main__':
    print(generate_tool_pages())
