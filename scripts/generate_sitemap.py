#!/usr/bin/env python3
"""生成 sitemap.xml 索引与分片（真实 lastmod、合规编码/转义与新闻抓取预算分层）。

抓取预算原则（零 404 保持不变）：
- generate_news_pages.py 仍全量构建 100% 活跃 + 历史归档 /news/<id>/ 静态页（HTTP 200）。
- sitemap-news.xml 仅向搜索引擎主推高质量中文资讯，按正文完整度分层：
  * priority 0.8：完整中文正文（>= 300 字）的高信噪比 Tier-1 活跃文章
  * priority 0.6：有效中文摘要（>= 60 字）或中等正文（>= 150 字）的常规活跃文章
  * 过滤排除：极薄/未译中文存根、已退役低信噪比社区源（HN / V2EX / Lobsters / 少数派 / Ars）
"""

from __future__ import annotations

import html
import json
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

try:
    from scripts import common as _common
except ModuleNotFoundError:
    import common as _common

_common.configure_utf8_stdout()

ROOT = _common.ROOT
DATA_DIR = _common.DATA_DIR
SITE_DIR = ROOT / 'site' / 'static'
BASE_URL = 'https://aihot.bt199.com'
SH_TZ = _common.SH_TZ

RETIRED_NOISY_SOURCES = frozenset({
    'Hacker News',
    'Hacker News AI',
    'V2EX',
    'Lobsters AI',
    '少数派',
    'Ars Technica AI',
})

TIER1_HIGH_SIGNAL_SOURCES = frozenset({
    'OpenAI News',
    'Anthropic News',
    'DeepMind Blog',
    'Google AI Blog',
    'HuggingFace Blog',
    'NVIDIA Blog',
    'NVIDIA Developer Blog',
    'PyTorch Blog',
    'Cloudflare AI Blog',
    'Meta Engineering ML',
    'MarkTechPost',
    'MIT Tech Review',
    'Simon Willison',
    'TechCrunch AI',
    'The Decoder',
    'VentureBeat AI',
    '量子位',
    '雷锋网',
    'InfoQ AI',
    'HF Daily Papers',
})

_PLACEHOLDERS = getattr(_common, 'PLACEHOLDER_SUMMARIES', frozenset({
    '点击查看原文>', '点击查看原文', '阅读全文', '查看全文', 'Read more', 'read more',
}))
_BOILERPLATE_RE = re.compile(
    r'(?:#欢迎关注[^\n]*$|欢迎关注[^\n]*公众号[^\n]*$|点击查看原文>?\s*$|阅读全文\s*$|查看全文\s*$)',
    re.IGNORECASE,
)


def today_str() -> str:
    return datetime.now(SH_TZ).strftime('%Y-%m-%d')


def extract_lastmod(raw, fallback: str) -> str:
    """从 ISO 时间或日期字符串提取合法 YYYY-MM-DD；失败时回退 fallback。"""
    match = re.search(r'(\d{4}-\d{2}-\d{2})', str(raw or ''))
    if not match:
        return fallback
    candidate = match.group(1)
    try:
        datetime.strptime(candidate, '%Y-%m-%d')
        return candidate
    except ValueError:
        return fallback


def encode_path(path: str) -> str:
    """对路径中的非 ASCII 与特殊字符按 RFC 3986 逐段编码，保留斜杠。"""
    raw = str(path or '/')
    if not raw.startswith('/'):
        raw = '/' + raw
    trailing_slash = raw.endswith('/') and raw != '/'
    parts = [quote(seg, safe='-._~') for seg in raw.split('/') if seg]
    if not parts:
        return '/'
    encoded = '/' + '/'.join(parts)
    if trailing_slash:
        encoded += '/'
    return encoded


def build_url(loc: str, priority: str, changefreq: str, lastmod: str) -> dict:
    return {
        'loc': BASE_URL + encode_path(loc),
        'lastmod': lastmod,
        'changefreq': changefreq,
        'priority': priority,
    }


def _dedupe_urls(urls: list) -> list:
    seen = set()
    unique = []
    for item in urls:
        loc = item.get('loc')
        if not loc or loc in seen:
            continue
        seen.add(loc)
        unique.append(item)
    return unique


def _max_lastmod(urls: list, fallback: str) -> str:
    dates = [u['lastmod'] for u in urls if u.get('lastmod')]
    return max(dates) if dates else fallback


def _load_json(filename: str, default):
    path = DATA_DIR / filename
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return default


def _looks_chinese(text: str) -> bool:
    value = str(text or '').strip()
    zh = sum('\u4e00' <= ch <= '\u9fff' for ch in value)
    return zh >= 2 and _common.zh_ratio(value) >= 0.15


def _clean_text(text) -> str:
    value = _common.clean_line(text)
    value = _BOILERPLATE_RE.sub('', value).strip()
    if not value or value in _PLACEHOLDERS or value.lower() in {'read more', 'click to read'}:
        return ''
    return value


def news_sitemap_priority(item: dict) -> str | None:
    """按抓取预算对活跃新闻分层；返回 '0.8' / '0.6'，或 None（排除出 sitemap-news.xml）。"""
    source = _common.clean_line(item.get('source') or '')
    if source in RETIRED_NOISY_SOURCES:
        return None

    lang = str(item.get('lang') or '').lower()
    title_zh = _common.clean_line(item.get('title_zh') or ('' if lang == 'en' else item.get('title') or ''))
    if not title_zh or not _looks_chinese(title_zh):
        return None

    # 统计可用的中文正文长度（英文源仅计中文译文正文）
    zh_body_chars = max(
        int(item.get('content_zh_chars') or 0),
        len(_clean_text(item.get('content_zh') or '')),
    )
    if lang == 'en':
        body_chars = zh_body_chars
        summary_candidates = (item.get('ai_summary'), item.get('summary_zh'))
    else:
        body_chars = max(
            zh_body_chars,
            int(item.get('content_chars') or 0),
            len(_clean_text(item.get('content_text') or '')),
            len(_clean_text(item.get('content_excerpt') or '')),
        )
        summary_candidates = (item.get('ai_summary'), item.get('summary_zh'), item.get('summary'))

    best_summary = ''
    for cand in summary_candidates:
        cleaned = _clean_text(cand)
        if cleaned and _looks_chinese(cleaned):
            best_summary = cleaned
            break
    summary_chars = len(best_summary)

    # 极薄存根（无正文且摘要不足 60 字）不浪费爬虫抓取预算
    if body_chars < 150 and summary_chars < 60:
        return None

    raw_prio = item.get('priority')
    is_tier1 = (
        (raw_prio is not None and int(raw_prio) <= 1)
        or source in TIER1_HIGH_SIGNAL_SOURCES
    )
    if body_chars >= 300 and is_tier1:
        return '0.8'
    if body_chars >= 150 or summary_chars >= 60:
        return '0.6'
    return None


def write_sitemap(filename: str, urls: list) -> Path:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for url in urls:
        loc_escaped = html.escape(str(url['loc']), quote=False)
        lastmod_escaped = html.escape(str(url['lastmod']), quote=False)
        changefreq_escaped = html.escape(str(url['changefreq']), quote=False)
        priority_escaped = html.escape(str(url['priority']), quote=False)
        lines.extend([
            '  <url>',
            f'    <loc>{loc_escaped}</loc>',
            f'    <lastmod>{lastmod_escaped}</lastmod>',
            f'    <changefreq>{changefreq_escaped}</changefreq>',
            f'    <priority>{priority_escaped}</priority>',
            '  </url>',
        ])
    lines.append('</urlset>')
    out = SITE_DIR / filename
    out.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    return out


def generate_sitemap() -> int:
    today = today_str()
    SITE_DIR.mkdir(parents=True, exist_ok=True)

    meta = _load_json('meta.json', {})
    meta_date = extract_lastmod(meta.get('last_update') if isinstance(meta, dict) else '', today)

    curated = _load_json('models_curated.json', {})
    models_date = extract_lastmod(curated.get('updated_at') if isinstance(curated, dict) else '', meta_date)

    tools_raw = _load_json('tools.json', [])
    tools = tools_raw.get('items', []) if isinstance(tools_raw, dict) else (tools_raw if isinstance(tools_raw, list) else [])
    tool_urls = []
    for tool in tools:
        if not isinstance(tool, dict):
            continue
        tool_id = str(tool.get('id') or '').strip()
        if not tool_id:
            continue
        tool_lastmod = extract_lastmod(
            tool.get('updated_at') or tool.get('last_updated') or '',
            meta_date,
        )
        tool_prio = '0.8' if tool.get('tier') == 1 else ('0.6' if tool.get('legacy') or tool.get('is_directory') else '0.7')
        tool_urls.append(build_url(f'/tools/{tool_id}/', tool_prio, 'weekly', tool_lastmod))
    tool_urls = _dedupe_urls(tool_urls)

    news_raw = _load_json('news.json', [])
    news = news_raw.get('items', []) if isinstance(news_raw, dict) else (news_raw if isinstance(news_raw, list) else [])
    news_urls = []
    tier1_count = 0
    tier2_count = 0
    excluded_count = 0
    for item in news:
        if not isinstance(item, dict):
            continue
        news_slug = str(item.get('slug') or item.get('id') or '').strip()
        if not news_slug:
            continue
        priority = news_sitemap_priority(item)
        if not priority:
            excluded_count += 1
            continue
        if priority == '0.8':
            tier1_count += 1
        else:
            tier2_count += 1
        news_lastmod = extract_lastmod(
            item.get('published') or item.get('collected_at') or '',
            meta_date,
        )
        news_urls.append(build_url(f'/news/{news_slug}/', priority, 'daily', news_lastmod))
    news_urls = _dedupe_urls(news_urls)

    news_latest_date = _max_lastmod(news_urls, meta_date)
    tools_latest_date = _max_lastmod(tool_urls, meta_date)

    page_urls = _dedupe_urls([
        build_url('/', '1.0', 'daily', meta_date),
        build_url('/models/', '0.95', 'daily', models_date),
        build_url('/tools/', '0.9', 'daily', tools_latest_date),
        build_url('/agents/', '0.8', 'daily', meta_date),
        build_url('/news/', '0.9', 'daily', news_latest_date),
        build_url('/providers/', '0.8', 'weekly', meta_date),
        build_url('/compare/', '0.8', 'weekly', tools_latest_date),
        build_url('/search/', '0.8', 'weekly', meta_date),
        build_url('/llms.txt', '0.8', 'daily', meta_date),
    ])

    write_sitemap('sitemap-pages.xml', page_urls)
    write_sitemap('sitemap-tools.xml', tool_urls)
    write_sitemap('sitemap-news.xml', news_urls)

    shards = [
        ('sitemap-pages.xml', _max_lastmod(page_urls, meta_date)),
        ('sitemap-tools.xml', tools_latest_date),
        ('sitemap-news.xml', news_latest_date),
    ]
    index_lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
    ]
    for name, shard_lastmod in shards:
        index_lines.extend([
            '  <sitemap>',
            f'    <loc>{html.escape(f"{BASE_URL}/{name}", quote=False)}</loc>',
            f'    <lastmod>{html.escape(shard_lastmod, quote=False)}</lastmod>',
            '  </sitemap>',
        ])
    index_lines.append('</sitemapindex>')
    (SITE_DIR / 'sitemap.xml').write_text('\n'.join(index_lines) + '\n', encoding='utf-8')

    total = len(page_urls) + len(tool_urls) + len(news_urls)
    print(f'  ✓ 页面 sitemap: {len(page_urls)} 个URL (lastmod={shards[0][1]})')
    print(f'  ✓ 工具 sitemap: {len(tool_urls)} 个URL (lastmod={shards[1][1]})')
    print(
        f'  ✓ 新闻 sitemap: {len(news_urls)} 个URL '
        f'(Tier-1[0.8]={tier1_count}, Standard[0.6]={tier2_count}, 过滤低质/存根={excluded_count}, lastmod={shards[2][1]})'
    )
    print(f'\n✅ 生成 sitemap 索引: {total} 个URL')
    return total


if __name__ == '__main__':
    print(generate_sitemap())
