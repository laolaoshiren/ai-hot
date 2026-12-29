#!/usr/bin/env python3
"""零陷阱质量门禁：校验图标真实性、热门新闻中文化、归档与重定向完整性、核心模型家族、合作链接、数据新鲜度与页面不膨胀。"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

try:
    from scripts.common import (
        DATA_DIR as DATA,
        ROOT,
        SH_TZ,
        SITE_CONTENT_DIR as SITE_CONTENT,
        configure_utf8_stdout,
        load_json,
        title_jaccard,
        zh_ratio,
    )
except ImportError:
    from common import (
        DATA_DIR as DATA,
        ROOT,
        SH_TZ,
        SITE_CONTENT_DIR as SITE_CONTENT,
        configure_utf8_stdout,
        load_json,
        title_jaccard,
        zh_ratio,
    )

NEWS_PAGE_MARKER = '<!-- AUTO-GENERATED: news page -->'
NEWS_SOURCE_HEADING = '## 🔗 原始来源'

MIN_ACTIVE_NEWS_SOURCES = 6
FORBIDDEN_NEWS_JUNK_MARKERS = ('点击查看原文>', '#欢迎关注')
FORBIDDEN_HOT_MT_LEAKS = ('克劳德', '双子座', '格罗克', '米斯特拉尔', '人性员工', '法学硕士', 'SWE 替补')
RETIRED_NOISY_SOURCES = frozenset({
    'Hacker News AI',
    'Hacker News',
    'V2EX',
    'Lobsters AI',
    '少数派',
    'Ars Technica AI',
    'r/LocalLLaMA',
    'r/MachineLearning',
    'r/artificial',
})

# 严禁丢失的 4 条核心合作/邀请链接
REQUIRED_AFFILIATE_URLS = {
    'xiaomi': 'platform.xiaomimimo.com?ref=A3JKSD',
    'zenmux': 'zenmux.ai/invite/16U6FF',
    'siliconflow': 'cloud.siliconflow.cn/i/Ngl1oB14',
    'volcengine': 'volcengine.com/L/A3Cm9GB_3J4/',
}

# 按主流模型家族做存在性校验（零写死版本号，模型跨代/改后缀自动兼容）
REQUIRED_MODEL_FAMILIES = (
    ('openai-gpt', r'\bgpt[-\s]?\d'),
    ('z-ai-glm', r'\bglm[-\s]?\d'),
    ('minimax', r'\bminimax[-/\s]'),
    ('qwen', r'\bqwen[-\s]?\d'),
    ('deepseek', r'\bdeepseek[-/\s]'),
    ('anthropic-claude', r'\bclaude[-/\s]'),
    ('google-gemini', r'\bgemini'),
)

FORBIDDEN_MODEL_VARIANT_TOKENS = (':batch', '(batch)', ':tee', '(tee)', ':nitro', ':floor', ':exacto')

MIN_HEALTHY_COUNTS = {
    'tools.json': 50,
    'agents.json': 30,
    'providers.json': 20,
    'news.json': 30,
}

BAD_ICON_SUBSTRINGS = (
    'aihot.bt199.com/favicon',
    'github.com/favicon',
    'www.github.com/favicon',
)

INLINE_SEARCH_DATA_PATTERNS = (
    'site.Data.news | jsonify',
    'site.Data.tools | jsonify',
    'site.Data.models | jsonify',
    'site.Data.agents | jsonify',
)

ARCHIVE_FILENAME_RE = re.compile(r'^(?:\d{4}-\d{2}|unknown)\.jsonl$')
FORBIDDEN_ARCHIVE_KEYS = ('content_text', 'content_excerpt', 'content_zh', 'extract_error')

_EN_LANG_RE = re.compile(r'(?m)^lang = "en"$')
_MD_IMAGE_RE = re.compile(r'!\[[^\]]*\]\([^)]*\)')
_URL_KEEP_CJK_RE = re.compile(r'https?://[^\s\u4e00-\u9fff]*')


def fail(msg: str) -> int:
    print('❌', msg)
    return 1


def extract_generated_news_body(text: str) -> str:
    """从已读取的新闻 Markdown 文本中提取正文区（单次 IO，兼容活跃与归档页）。"""
    if NEWS_PAGE_MARKER not in text:
        return ''
    body = text.split(NEWS_PAGE_MARKER, 1)[1]
    body = body.split(NEWS_SOURCE_HEADING, 1)[0]
    body = _MD_IMAGE_RE.sub('', body)
    # Strip URLs but NOT CJK text that may be directly attached
    body = _URL_KEEP_CJK_RE.sub('', body)
    return body.strip()


def read_generated_news_body(path: Path) -> str:
    return extract_generated_news_body(path.read_text(encoding='utf-8'))


def check_english_news_bodies(errors: list[str], *, news_path: Path | None = None, content_dir: Path | None = None) -> None:
    """英文来源可以保留原始链接，但站内活跃页与归档页主体必须是中文（单次扫描，数千页 <1s）。"""
    path = news_path or (DATA / 'news.json')
    news_dir = content_dir or (SITE_CONTENT / 'news')
    if not path.exists():
        errors.append('news.json missing')
        return

    news = load_json(path)
    invalid: list[str] = []
    for item in news:
        if str(item.get('lang') or '').lower() != 'en':
            continue
        news_id = item.get('slug') or item.get('id')
        if not news_id:
            continue
        if not (news_dir / f'{news_id}.md').exists():
            invalid.append(f'{news_id}: missing page')

    if news_dir.exists():
        for page in news_dir.glob('*.md'):
            if page.name == '_index.md':
                continue
            text = page.read_text(encoding='utf-8')
            # 快速子串预筛选，避免对数千篇中文页运行正则与二次读盘
            if NEWS_PAGE_MARKER not in text or 'lang = "en"' not in text:
                continue
            if not _EN_LANG_RE.search(text):
                continue
            body = extract_generated_news_body(text)
            zh_chars = sum('\u4e00' <= ch <= '\u9fff' for ch in body)
            if zh_chars < 2 or zh_ratio(body) < 0.15:
                invalid.append(f'{page.stem}: zh_ratio={zh_ratio(body):.2f}')

    if invalid:
        errors.append(f'English-source news bodies not Chinese enough: {invalid[:10]}')


def check_news_archive_integrity(errors: list[str], *, archive_dir: Path | None = None) -> None:
    """校验 data/news_archive/*.jsonl 归档完整性（合法 JSONL、无重复 ID、无空文件、无全文冗余字段）。"""
    target_dir = archive_dir or (DATA / 'news_archive')
    if not target_dir.exists():
        return

    files = sorted(target_dir.glob('*.jsonl'))
    if not files:
        errors.append('news_archive directory exists but contains no .jsonl files')
        return

    issues: list[str] = []
    seen_global_ids: dict[str, str] = {}

    for jsonl_path in files:
        fname = jsonl_path.name
        if not ARCHIVE_FILENAME_RE.match(fname):
            issues.append(f'{fname}: invalid archive filename')

        try:
            raw_lines = jsonl_path.read_text(encoding='utf-8').splitlines()
        except (OSError, UnicodeDecodeError) as exc:
            issues.append(f'{fname}: unreadable ({exc})')
            continue

        non_empty = [(idx, line) for idx, line in enumerate(raw_lines, start=1) if line.strip()]
        if not non_empty:
            issues.append(f'{fname}: empty archive file')
            continue

        seen_file_ids: set[str] = set()
        file_issue_count = 0
        for line_no, line in non_empty:
            try:
                rec = json.loads(line)
            except json.JSONDecodeError as exc:
                issues.append(f'{fname}:{line_no}: invalid JSON ({exc.msg})')
                file_issue_count += 1
                if file_issue_count >= 3:
                    break
                continue

            if not isinstance(rec, dict):
                issues.append(f'{fname}:{line_no}: record is not a JSON object')
                file_issue_count += 1
                continue

            rec_id = rec.get('id')
            if not isinstance(rec_id, str) or not rec_id.strip():
                issues.append(f'{fname}:{line_no}: missing/empty id')
                file_issue_count += 1
                continue

            if rec_id in seen_file_ids:
                issues.append(f'{fname}:{line_no}: duplicate id in file ({rec_id})')
                file_issue_count += 1
            elif rec_id in seen_global_ids:
                issues.append(f'{fname}:{line_no}: duplicate id across files ({rec_id} also in {seen_global_ids[rec_id]})')
                file_issue_count += 1
            else:
                seen_file_ids.add(rec_id)
                seen_global_ids[rec_id] = fname

            bulky = [k for k in FORBIDDEN_ARCHIVE_KEYS if k in rec]
            if bulky:
                issues.append(f'{fname}:{line_no}: forbidden full-text keys {bulky}')
                file_issue_count += 1

            if file_issue_count >= 5:
                break

    if issues:
        errors.append(f'news_archive integrity errors: {issues[:10]}')


def check_tools_redirects(
    errors: list[str],
    tools: list[dict[str, Any]],
    *,
    redirects_path: Path | None = None,
) -> None:
    """校验 data/tools_redirects.json 结构合法且 alias 目标工具存在。"""
    path = redirects_path or (DATA / 'tools_redirects.json')
    if not path.exists():
        return

    try:
        redirects = load_json(path)
    except (OSError, json.JSONDecodeError) as exc:
        errors.append(f'tools_redirects.json invalid JSON: {exc}')
        return

    if not isinstance(redirects, dict):
        errors.append('tools_redirects.json must be a JSON object mapping slug -> rule')
        return

    active_ids = {str(t.get('id') or '').strip() for t in tools if isinstance(t, dict) and t.get('id')}
    issues: list[str] = []
    for slug, rule in redirects.items():
        if not isinstance(slug, str) or not slug.strip():
            issues.append('empty redirect slug')
            continue
        if not isinstance(rule, dict):
            issues.append(f'{slug}: rule must be an object')
            continue
        action = rule.get('action')
        if action == 'alias':
            target_id = str(rule.get('target_tool_id') or '').strip()
            if not target_id:
                issues.append(f'{slug}: alias missing target_tool_id')
            elif active_ids and target_id not in active_ids:
                issues.append(f'{slug}: alias target_tool_id not found ({target_id})')
        elif action == 'redirect':
            target_url = str(rule.get('target_url') or '').strip()
            if not target_url or not (target_url.startswith('/') or target_url.startswith('http')):
                issues.append(f'{slug}: redirect missing valid target_url')
        else:
            issues.append(f'{slug}: unsupported action ({action!r})')

    if issues:
        errors.append(f'tools_redirects.json invalid entries: {issues[:10]}')


def news_content_fingerprint(text: str) -> str:
    lines = []
    for line in str(text or '').splitlines():
        line = re.sub(r'\s+', ' ', line).strip()
        if line:
            lines.append(line)
    normalized = '\n'.join(lines)
    return hashlib.sha256(normalized.encode('utf-8')).hexdigest()[:16]


def recent_translation_problem(item: dict[str, Any]) -> str:
    source = str(item.get('content_excerpt') or '').strip()
    if not source:
        return ''
    translated = str(item.get('content_zh') or '').strip()
    min_length = min(120, max(40, int(len(source) * 0.2)))
    if len(translated) < min_length:
        return f'content_zh too short ({len(translated)} < {min_length})'
    if zh_ratio(translated) < 0.35:
        return f'content_zh ratio too low ({zh_ratio(translated):.2f})'
    if item.get('content_zh_source_hash') != news_content_fingerprint(source):
        return 'content_zh source hash stale'
    try:
        recorded_chars = int(item.get('content_zh_chars') or 0)
    except (TypeError, ValueError):
        return 'content_zh_chars invalid'
    if recorded_chars != len(translated):
        return 'content_zh_chars mismatch'
    if item.get('translation_error'):
        return 'translation_error present'
    return ''


def check_recent_english_translations(warnings: list[str], news: list[dict[str, Any]], limit: int = 40) -> None:
    recent = [item for item in news if str(item.get('lang') or '').lower() == 'en'][:limit]
    invalid = []
    for item in recent:
        problem = recent_translation_problem(item)
        if problem:
            invalid.append(f"{item.get('id')}: {problem}")
    if invalid:
        warnings.append(f'Recent English-source articles missing complete Chinese body: {invalid[:10]}')


def check_news_and_hot_quality(
    errors: list[str],
    news: list[dict[str, Any]],
    hot_items: list[dict[str, Any]],
    *,
    min_active_sources: int = MIN_ACTIVE_NEWS_SOURCES,
    recent_window: int = 100,
) -> None:
    """校验新闻源健康多样性，以及 hot.json Top 10 与近期 news.json 零占位符/关注尾注/低级误译/重复事件。"""
    active_sources = {
        str(item.get('source') or '').strip()
        for item in news
        if isinstance(item, dict)
        and str(item.get('source') or '').strip()
        and str(item.get('source') or '').strip() not in RETIRED_NOISY_SOURCES
    }
    if len(active_sources) < min_active_sources:
        errors.append(
            f'active Tier-1/2 news sources too few: {len(active_sources)} < {min_active_sources}'
        )

    junk_news: list[str] = []
    for item in news[:recent_window]:
        if not isinstance(item, dict):
            continue
        blob = f"{item.get('summary') or ''} {item.get('ai_summary') or ''}"
        for marker in FORBIDDEN_NEWS_JUNK_MARKERS:
            if marker in blob:
                junk_news.append(f"{item.get('id')}:{marker}")
                break
    if junk_news:
        errors.append(f'recent news.json contains forbidden placeholder/boilerplate: {junk_news[:10]}')

    top_hot = hot_items[:10]
    junk_hot: list[str] = []
    mt_leaks: list[str] = []
    seen_titles: list[tuple[int, str]] = []
    dup_hot: list[str] = []
    for idx, item in enumerate(top_hot, 1):
        title = str(item.get('title_zh') or item.get('title') or '')
        summary = str(item.get('ai_summary') or item.get('subtitle') or item.get('description') or '')
        blob = f'{title} {summary}'
        for marker in FORBIDDEN_NEWS_JUNK_MARKERS:
            if marker in blob:
                junk_hot.append(f'#{idx}:{marker}')
                break
        for leak in FORBIDDEN_HOT_MT_LEAKS:
            if leak in blob:
                mt_leaks.append(f'#{idx}:{leak}')
                break
        for prev_idx, prev_title in seen_titles:
            if title_jaccard(title, prev_title) >= 0.45:
                dup_hot.append(f'#{prev_idx}~#{idx}')
        seen_titles.append((idx, title))

    if junk_hot:
        errors.append(f'hot.json top 10 contains forbidden placeholder/boilerplate: {junk_hot[:10]}')
    if mt_leaks:
        errors.append(f'hot.json top 10 contains mistranslated AI terms: {mt_leaks[:10]}')
    if dup_hot:
        errors.append(f'hot.json top 10 contains duplicate stories: {dup_hot[:10]}')


def has_bad_icon(icon: Any, *, allow_openrouter: bool = False) -> bool:
    icon_str = str(icon or '').lower()
    if not icon_str:
        return False
    if any(bad in icon_str for bad in BAD_ICON_SUBSTRINGS):
        return True
    if not allow_openrouter and 'openrouter.ai/favicon' in icon_str:
        return True
    return False


def check_icon_url_records(errors: list[str], filename: str, *, allow_openrouter: bool = False) -> list[dict[str, Any]]:
    path = DATA / filename
    if not path.exists():
        errors.append(f'{filename} missing')
        return []
    data = load_json(path)
    records = data.get('items') if isinstance(data, dict) else data
    records = records or []
    missing_icon_url = []
    bad_icons = []
    for item in records:
        label = item.get('name') or item.get('id')
        icon_url = str(item.get('icon_url') or '')
        icon = str(item.get('icon') or item.get('logo') or item.get('logo_url') or '')
        if not icon_url:
            missing_icon_url.append(label)
        if has_bad_icon(icon_url, allow_openrouter=allow_openrouter) or has_bad_icon(icon, allow_openrouter=allow_openrouter):
            bad_icons.append(label)
    if missing_icon_url:
        errors.append(f'{filename} missing icon_url: {missing_icon_url[:10]}')
    if bad_icons:
        errors.append(f'{filename} fake/generic icons: {bad_icons[:10]}')
    return records


def check_models_curated(errors: list[str], warnings: list[str] | None = None) -> None:
    path = DATA / 'models_curated.json'
    if not path.exists():
        errors.append('models_curated.json missing')
        return
    data = load_json(path)
    items = data.get('items') or []
    if len(items) < 15:
        errors.append(f'models_curated.json too few items: {len(items)}')

    names = [str(x.get('name') or '') for x in items]
    urls = [str(x.get('url') or '') for x in items]
    blobs = [f"{n} {u}".lower() for n, u in zip(names, urls)]

    for family_label, pattern in REQUIRED_MODEL_FAMILIES:
        if not any(re.search(pattern, b) for b in blobs):
            errors.append(f'models missing required model family: {family_label}')

    variant_leaks = [
        n for n, b in zip(names, blobs)
        if any(tok in b for tok in FORBIDDEN_MODEL_VARIANT_TOKENS)
    ]
    if variant_leaks:
        errors.append(f'models contain non-model API variants: {variant_leaks[:10]}')

    # 零写死版本陷阱：若本地有 OpenRouter 快照，动态告警是否存在同产品线新版
    snapshot_path = DATA / 'openrouter_models_snapshot.json'
    if warnings is not None and snapshot_path.exists():
        try:
            scripts_dir = str(ROOT / 'scripts')
            if scripts_dir not in sys.path:
                sys.path.insert(0, scripts_dir)
            from generate_curated_models import find_superseded_items
            snap = load_json(snapshot_path)
            snap_models = snap.get('data', snap) if isinstance(snap, dict) else snap
            superseded = find_superseded_items(items, {m['id']: m for m in snap_models if m.get('id')})
            if superseded:
                warnings.append(f'models_curated has superseded OpenRouter items: {superseded[:5]}')
        except (ImportError, OSError, json.JSONDecodeError, KeyError, TypeError):
            pass

    model_bad_icons = []
    for x in items:
        icon = str(x.get('icon_url') or x.get('icon') or '')
        if not icon or has_bad_icon(icon):
            model_bad_icons.append(x.get('name'))
    if model_bad_icons:
        errors.append(f'models fake/missing icons: {model_bad_icons[:10]}')

    category_ids = [c.get('id') for c in data.get('categories') or []]
    expected = ['top', 'coding', 'multimodal', 'image', 'video', 'open', 'watch']
    ordered = [c for c in category_ids if c in expected]
    if ordered != expected[:len(ordered)]:
        errors.append(f'model category order unexpected: {category_ids}')


def check_providers_integrity(errors: list[str], providers: list[dict[str, Any]]) -> None:
    by_id = {p.get('id'): p for p in providers if isinstance(p, dict)}
    for pid, expected_sub in REQUIRED_AFFILIATE_URLS.items():
        rec = by_id.get(pid)
        if not rec or expected_sub not in str(rec.get('url') or ''):
            errors.append(f'providers missing protected affiliate URL for {pid}')

    alias_leaks = [p.get('id') for p in providers if str(p.get('id') or '').startswith('~')]
    if alias_leaks:
        errors.append(f'providers contain bogus OpenRouter alias IDs: {alias_leaks[:10]}')

    variant_leaks = []
    for p in providers:
        for m in p.get('latest_models') or []:
            low = str(m).lower()
            if any(tok in low for tok in FORBIDDEN_MODEL_VARIANT_TOKENS):
                variant_leaks.append(f"{p.get('id')}:{m}")
    if variant_leaks:
        errors.append(f'providers latest_models contain API variants: {variant_leaks[:10]}')

    # 动量实力榜顺序不变式：model_author 需按 provider_score 降序排列
    authors = [p for p in providers if isinstance(p, dict) and p.get('provider_kind') == 'model_author' and p.get('provider_score') is not None]
    if len(authors) >= 2:
        scores = [float(p['provider_score']) for p in authors]
        if scores != sorted(scores, reverse=True):
            errors.append('providers model_author entries are not sorted descending by provider_score')


def check_momentum_invariants(
    errors: list[str],
    tools: list[dict[str, Any]],
    agents: list[dict[str, Any]],
) -> None:
    """校验归档项目压制与 Agent 动量排序不变式。"""
    archived_high_tools = [
        f"{t.get('id')}:{t.get('heat_score')}"
        for t in tools
        if isinstance(t, dict) and t.get('is_archived') and int(t.get('heat_score') or 0) > 35
    ]
    if archived_high_tools:
        errors.append(f'archived tools exceed heat_score cap (<=35): {archived_high_tools[:10]}')

    archived_high_agents = [
        f"{a.get('id')}:{a.get('rank_score')}"
        for a in agents
        if isinstance(a, dict) and a.get('is_archived') and int(a.get('rank_score') or 0) > 60
    ]
    if archived_high_agents:
        errors.append(f'archived agents exceed rank_score cap (<=60): {archived_high_agents[:10]}')

    agent_ranks = [int(a.get('rank_score') or 0) for a in agents if isinstance(a, dict)]
    if agent_ranks and agent_ranks != sorted(agent_ranks, reverse=True):
        errors.append('agents.json is not sorted descending by rank_score')


def check_readme_sync(errors: list[str], expected_date: str) -> None:
    readme = ROOT / 'README.md'
    if not readme.exists():
        return
    text = readme.read_text(encoding='utf-8')
    if expected_date and expected_date not in text:
        errors.append(f'README date not synced with data date: missing {expected_date}')


def check_search_data_not_inlined(errors: list[str]) -> None:
    for name in ('index.html', '_default/search.html'):
        path = ROOT / 'site' / 'layouts' / name
        if not path.exists():
            errors.append(f'layout missing: {name}')
            continue
        text = path.read_text(encoding='utf-8')
        for pattern in INLINE_SEARCH_DATA_PATTERNS:
            if pattern in text:
                field = pattern.split(' | ')[0]
                errors.append(f'{name} inlines {field} into HTML again (page bloat)')
        if 'search-index.json' not in text:
            errors.append(f'{name} no longer loads search-index.json')

    index_json = ROOT / 'site' / 'static' / 'search-index.json'
    if not index_json.exists():
        errors.append('site/static/search-index.json missing')
    else:
        size_mb = index_json.stat().st_size / 1024 / 1024
        if size_mb > 6:
            errors.append(f'search-index.json too large: {size_mb:.1f}MB')


def main() -> int:
    configure_utf8_stdout()
    errors: list[str] = []
    warnings: list[str] = []
    check_models_curated(errors, warnings)
    check_search_data_not_inlined(errors)

    providers = check_icon_url_records(errors, 'providers.json', allow_openrouter=True)
    if providers[:5] and not all(str(p.get('icon_url') or '').strip() for p in providers[:5]):
        errors.append('providers first entries do not all expose icon_url')
    check_providers_integrity(errors, providers)

    check_icon_url_records(errors, 'models_curated.json')
    tools = check_icon_url_records(errors, 'tools.json')
    agents = check_icon_url_records(errors, 'agents.json')

    check_momentum_invariants(errors, tools, agents)
    check_tools_redirects(errors, tools)
    check_news_archive_integrity(errors)

    # 健康数量下限检查
    for fname, min_count in MIN_HEALTHY_COUNTS.items():
        path = DATA / fname
        if path.exists():
            payload = load_json(path)
            count = len(payload.get('items') or []) if isinstance(payload, dict) else len(payload)
            if count < min_count:
                errors.append(f'{fname} count too low: {count} < {min_count}')

    rising_path = DATA / 'rising.json'
    if rising_path.exists():
        rising_items = load_json(rising_path).get('items') or []
        if len(rising_items) < 5:
            errors.append(f'rising.json has fewer than 5 items: {len(rising_items)}')

    missing = [a.get('name') for a in agents if not (a.get('icon') or a.get('logo') or a.get('emoji') or a.get('icon_url'))]
    if missing:
        errors.append(f'agents missing icons: {missing[:10]}')
    english_agents = []
    for a in agents:
        desc = str(a.get('description') or '').strip()
        if len(desc) < 8 or zh_ratio(desc) < 0.35:
            english_agents.append(a.get('name') or a.get('id'))
    if english_agents:
        errors.append(f'agents descriptions not Chinese enough: {english_agents[:10]}')

    list_tpl = (ROOT / 'site' / 'layouts' / '_default' / 'list.html').read_text(encoding='utf-8')
    if 'https://www.google.com/s2/favicons?domain={{ $modelDomain }}' in list_tpl or 'https://www.google.com/s2/favicons?domain={{ $toolDomain }}' in list_tpl:
        errors.append('models/tools/agents templates still derive generic favicons from item URL instead of using icon_url')
    if '.icon_url' not in list_tpl:
        errors.append('list template does not render icon_url')
    if 'aihot.bt199.com/favicon' in list_tpl or 'github.com/favicon' in list_tpl:
        errors.append('list template contains forbidden favicon fallback')

    hot = load_json(DATA / 'hot.json')
    items = hot.get('top_20') or hot.get('items') or []
    if not items:
        errors.append('hot list is empty')
    for idx, item in enumerate(items[:10], 1):
        nid = item.get('news_id')
        title = item.get('title_zh') or item.get('title') or ''
        summary = item.get('ai_summary') or item.get('subtitle') or item.get('description') or ''
        if item.get('type') != 'news':
            errors.append(f'hot #{idx} not news: {title}')
        if not nid:
            errors.append(f'hot #{idx} missing news_id: {title}')
        elif not ((SITE_CONTENT / 'news' / f'{nid}.md').exists() or (SITE_CONTENT / 'news' / str(nid) / 'index.md').exists()):
            errors.append(f'hot #{idx} missing generated page: /news/{nid}/')
        if zh_ratio(title) < 0.35:
            errors.append(f'hot #{idx} title not Chinese enough: {title}')
        if zh_ratio(summary) < 0.45:
            errors.append(f'hot #{idx} summary not Chinese enough: {summary[:80]}')

    check_english_news_bodies(errors)
    news = load_json(DATA / 'news.json')
    check_news_and_hot_quality(errors, news, items)
    check_recent_english_translations(warnings, news)

    meta = load_json(DATA / 'meta.json')
    last_update_raw = str(meta.get('last_update') or '').strip()
    try:
        last_update = datetime.strptime(last_update_raw, '%Y-%m-%d %H:%M:%S').replace(tzinfo=SH_TZ)
    except ValueError:
        errors.append(f'meta last_update invalid: {last_update_raw}')
    else:
        age_hours = (datetime.now(SH_TZ) - last_update).total_seconds() / 3600
        # 每日一次（24h）调度预留 12h GitHub Actions 队列抖动缓冲
        if age_hours > 36:
            errors.append(f'data stale: last_update {last_update_raw}, age {age_hours:.1f}h')
        expected_date = last_update.strftime('%Y-%m-%d')
        check_readme_sync(errors, expected_date)

    for warning in warnings:
        print('⚠️', warning)
    if errors:
        for e in errors:
            print('❌', e)
        return 1
    print('✅ quality gate passed')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
