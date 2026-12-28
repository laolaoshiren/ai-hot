#!/usr/bin/env python3
"""生成 sitemap.xml 索引与分片（使用真实 lastmod 与合规 URL 编码/XML 转义）。"""

import html
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / 'data'
SITE_DIR = ROOT / 'site' / 'static'
BASE_URL = 'https://aihot.bt199.com'
SH_TZ = timezone(timedelta(hours=8))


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


def _load_json(filename, default):
    path = DATA_DIR / filename
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return default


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
        tool_urls.append(build_url(f'/tools/{tool_id}/', '0.7', 'weekly', tool_lastmod))
    tool_urls = _dedupe_urls(tool_urls)

    news_raw = _load_json('news.json', [])
    news = news_raw.get('items', []) if isinstance(news_raw, dict) else (news_raw if isinstance(news_raw, list) else [])
    news_urls = []
    for item in news:
        if not isinstance(item, dict):
            continue
        news_slug = str(item.get('slug') or item.get('id') or '').strip()
        if not news_slug:
            continue
        news_lastmod = extract_lastmod(
            item.get('published') or item.get('collected_at') or '',
            meta_date,
        )
        news_urls.append(build_url(f'/news/{news_slug}/', '0.7', 'daily', news_lastmod))
    news_urls = _dedupe_urls(news_urls)

    news_latest_date = _max_lastmod(news_urls, meta_date)
    tools_latest_date = _max_lastmod(tool_urls, meta_date)

    page_urls = _dedupe_urls([
        build_url('/', '1.0', 'daily', meta_date),
        build_url('/models/', '0.9', 'daily', models_date),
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
    print(f'  ✓ 新闻 sitemap: {len(news_urls)} 个URL (lastmod={shards[2][1]})')
    print(f'\n✅ 生成 sitemap 索引: {total} 个URL')
    return total


if __name__ == '__main__':
    print(generate_sitemap())
