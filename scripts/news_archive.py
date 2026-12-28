#!/usr/bin/env python3
"""月度分片永久新闻归档模块（stdlib-only，零 404 + 零 Git 膨胀）。

当新闻超出 data/news.json 的 30 天 / 600 条滚动窗口时，归档至
data/news_archive/<YYYY-MM>.jsonl（无日期条目落盘到 unknown.jsonl）。

设计原则：
1. 每条仅保留精简核心字段（去掉 content_text/content_excerpt/content_zh/extract_error），
   单条约 300-450 字节，数千条总计仍小于 3MB。
2. 每个月度文件内按 id 确定性排序，未发生字节变化的历史月份文件绝不重写（0 字节 Git diff）。
3. 自动剥离旧版模板洗稿前缀、纠偏常见 AI 术语误译、清洗占位摘要并脱敏潜在密钥串。
"""

import argparse
import html
import json
import re
import subprocess
import sys
import threading
import tomllib
from pathlib import Path

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE_DIR = ROOT / 'data' / 'news_archive'

SUMMARY_MAX_CHARS = 260
AI_SUMMARY_MAX_CHARS = 90
TITLE_MAX_CHARS = 240

COMPACT_FIELDS = (
    'id',
    'title',
    'title_zh',
    'summary',
    'ai_summary',
    'source',
    'published',
    'url',
    'lang',
)

PLACEHOLDER_SUMMARIES = frozenset({
    '点击查看原文>',
    '点击查看原文',
    '阅读全文',
    'Read more',
    '查看原文',
    '阅读原文',
})

BAD_DOWNLOAD_TITLE_TRANSLATIONS = frozenset({
    '下载：介绍自然问题',
    '下载：介绍目前人工智能中最重要的 10 件事',
})

AI_TERM_FIXES = (
    ('大型法学硕士', '大语言模型'),
    ('小型法学硕士', '小型大模型'),
    ('开源法学硕士', '开源大模型'),
    ('法学硕士', '大语言模型'),
    ('基于变压器', '基于 Transformer '),
    ('变压器模型', 'Transformer 模型'),
    ('变压器架构', 'Transformer 架构'),
    ('元补丁', 'Meta 修复'),
    ('元人工智能', 'Meta AI'),
    ('人工智能代理', 'AI Agent'),
    ('编码代理', '编程 Agent'),
    ('代理工作流程', 'Agent 工作流'),
    ('代理工作流', 'Agent 工作流'),
    ('自主代理', '自主 Agent'),
    ('开放重量模型', '开放权重模型'),
    ('开放重量', '开放权重'),
    ('拥抱脸', 'Hugging Face'),
    ('开放人工智能', 'OpenAI'),
    ('人择公司', 'Anthropic'),
    ('克劳德代码', 'Claude Code'),
    ('模型上下文协议', '模型上下文协议（MCP）'),
    ('检索增强生成', 'RAG 检索增强生成'),
    ('提示注入', '提示词注入'),
    ('百万代币', '百万 Token'),
    ('输入代币', '输入 Token'),
    ('输出代币', '输出 Token'),
    ('个代币', '个 Token'),
)

# 与 scripts/sanitize_secrets.py 保持一致，避免归档阶段带入任何疑似凭据串
_FALLBACK_SECRET_PATTERNS = (
    re.compile(r'hf_[A-Za-z0-9]{20,}'),
    re.compile(r'gh[pousr]_[A-Za-z0-9]{20,}'),
    re.compile(r'github_pat_[A-Za-z0-9_]{20,}'),
    re.compile(r'AKIA[0-9A-Z]{16}'),
    re.compile(r'sk-ant-(?:api\d{2}-)?[A-Za-z0-9_-]{20,}'),
    re.compile(r'sk-or-v1-[A-Za-z0-9]{32,}'),
    re.compile(r'sk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{20,}'),
    re.compile(r'AIza[0-9A-Za-z_-]{30,}'),
    re.compile(r'xox[baprs]-[A-Za-z0-9-]{10,}'),
    re.compile(r'glpat-[A-Za-z0-9_-]{15,}'),
)

_YEAR_MONTH_RE = re.compile(r'^(\d{4})-(\d{2})')
_HTML_TAG_RE = re.compile(r'<[^>]+>')
_CONTROL_CHAR_RE = re.compile(r'[\x00-\x1f\x7f]+')
_WHITESPACE_RE = re.compile(r'\s+')
_FOLLOW_TAIL_RE = re.compile(r'#欢迎关注.*$')
_LEGACY_REWRITE_PREFIX_RE = re.compile(r'^(?:重磅！|重磅消息：|突发！|突发：|据悉，|最新消息：)\s*')

try:
    from scripts.sanitize_secrets import sanitize_text as _external_sanitize_text
except ModuleNotFoundError:
    try:
        from sanitize_secrets import sanitize_text as _external_sanitize_text
    except ModuleNotFoundError:
        _external_sanitize_text = None


def scrub_secrets(text: str) -> str:
    """脱敏文本中的疑似密钥或 Token，防止历史归档污染仓库或触发 Push Protection。"""
    text = str(text or '')
    if not text:
        return ''
    if _external_sanitize_text is not None:
        cleaned, _ = _external_sanitize_text(text)
        return cleaned
    for rx in _FALLBACK_SECRET_PATTERNS:
        text = rx.sub('[REDACTED]', text)
    return text


def clean_line(text: str) -> str:
    if text is None:
        return ''
    text = str(text)
    text = _HTML_TAG_RE.sub('', text)
    text = _FOLLOW_TAIL_RE.sub('', text)
    text = html.unescape(text)
    text = _CONTROL_CHAR_RE.sub(' ', text)
    text = _WHITESPACE_RE.sub(' ', text).strip()
    return scrub_secrets(text)


def truncate_text(text: str, max_chars: int) -> str:
    text = clean_line(text)
    if len(text) <= max_chars:
        return text
    if max_chars <= 1:
        return text[:max_chars]
    return text[: max_chars - 1].rstrip('，。；：、 ') + '…'


def fix_ai_terms(text: str) -> str:
    out = str(text or '')
    if not out:
        return ''
    for wrong, right in AI_TERM_FIXES:
        out = out.replace(wrong, right)
    out = out.replace('（MCP）（MCP）', '（MCP）')
    out = out.replace('RAG RAG ', 'RAG ')
    return re.sub(r'[ \t]{2,}', ' ', out).strip()


def zh_ratio(text: str) -> float:
    text = str(text or '').strip()
    letters = sum(c.isalpha() or ('\u4e00' <= c <= '\u9fff') for c in text)
    zh = sum('\u4e00' <= c <= '\u9fff' for c in text)
    return zh / max(letters, 1)


def looks_chinese(text: str) -> bool:
    text = str(text or '').strip()
    zh = sum('\u4e00' <= c <= '\u9fff' for c in text)
    return zh >= 2 and zh_ratio(text) >= 0.15


def _mostly_ascii(text: str) -> bool:
    text = str(text or '')
    if not text:
        return False
    return sum(1 for ch in text if ord(ch) < 128) / max(len(text), 1) > 0.8


def _looks_bad_en_summary(text: str) -> bool:
    text = clean_line(text)
    if not text or text in PLACEHOLDER_SUMMARIES:
        return True
    low = text.lower()
    if text.startswith('AI领域最新动态：') or text.startswith('AI最新动态：'):
        return True
    if 'click to read' in low or 'click to view' in low:
        return True
    if _mostly_ascii(text) and len(text) < 40:
        return True
    if _mostly_ascii(text) and text.endswith('。'):
        return True
    return False


def _clean_summary_value(text: str) -> str:
    text = clean_line(text)
    if text in PLACEHOLDER_SUMMARIES:
        return ''
    return text


def _zh_fallback_summary(title_zh: str, source: str) -> str:
    title_zh = clean_line(title_zh)
    source = clean_line(source)
    if title_zh and looks_chinese(title_zh) and source:
        return truncate_text(f'{title_zh}。来源：{source}。', AI_SUMMARY_MAX_CHARS)
    if title_zh and looks_chinese(title_zh):
        return truncate_text(title_zh, AI_SUMMARY_MAX_CHARS)
    if source:
        return f'这是一条来自 {source} 的 AI 资讯，完整细节请查看下方原始来源。'
    return '这是一条 AI 资讯，完整细节请查看下方原始来源。'


def strip_legacy_rewrite(item: dict) -> dict:
    """剥离旧版模板洗稿留下的夸张前缀并还原原始标题/摘要。"""
    cleaned = dict(item)
    if cleaned.get('rewritten'):
        if cleaned.get('title_original'):
            cleaned['title'] = cleaned['title_original']
        elif cleaned.get('title'):
            cleaned['title'] = _LEGACY_REWRITE_PREFIX_RE.sub('', str(cleaned['title']))
        if cleaned.get('summary_original'):
            cleaned['summary'] = cleaned['summary_original']
        elif cleaned.get('summary'):
            cleaned['summary'] = _LEGACY_REWRITE_PREFIX_RE.sub('', str(cleaned['summary']))
        for key in ('rewritten', 'rewritten_at', 'title_original', 'summary_original'):
            cleaned.pop(key, None)
    return cleaned


def _infer_lang(raw_lang: str, title: str, title_zh: str) -> str:
    lang = clean_line(raw_lang).lower()
    if lang in ('zh', 'en'):
        return lang
    if lang.startswith('zh'):
        return 'zh'
    if lang.startswith('en'):
        return 'en'
    if looks_chinese(title):
        return 'zh'
    if any('a' <= ch.lower() <= 'z' for ch in title):
        return 'en'
    return 'zh' if looks_chinese(title_zh) else 'zh'


def compact_archive_record(item: dict):
    """将任意新闻条目规整为精简归档结构；缺少有效 id 时返回 None。"""
    if not isinstance(item, dict):
        return None
    item = strip_legacy_rewrite(item)

    item_id = clean_line(item.get('id') or '')
    if not item_id:
        return None
    # 拒绝可能破坏文件路径的非法 id 字符
    if any(ch in item_id for ch in ('/', '\\', '..', '\0')):
        return None

    title = truncate_text(item.get('title') or '', TITLE_MAX_CHARS)
    raw_title_zh = truncate_text(item.get('title_zh') or '', TITLE_MAX_CHARS)
    source = clean_line(item.get('source') or '')
    published = clean_line(item.get('published') or item.get('collected_at') or '')
    url = clean_line(item.get('url') or '')
    lang = _infer_lang(item.get('lang') or '', title, raw_title_zh)

    if lang == 'zh' and title:
        title = fix_ai_terms(title)

    title_zh = fix_ai_terms(raw_title_zh) if raw_title_zh else ''
    if title.lower().startswith('the download:') and title_zh in BAD_DOWNLOAD_TITLE_TRANSLATIONS:
        title_zh = title

    raw_summary = _clean_summary_value(item.get('summary') or '')
    raw_summary_zh = _clean_summary_value(item.get('summary_zh') or '')
    raw_ai_summary = _clean_summary_value(item.get('ai_summary') or '')

    if raw_summary:
        raw_summary = fix_ai_terms(raw_summary)
    if raw_summary_zh:
        raw_summary_zh = fix_ai_terms(raw_summary_zh)
    if raw_ai_summary:
        raw_ai_summary = fix_ai_terms(raw_ai_summary)

    if lang == 'en':
        if not title_zh:
            title_zh = title
        if raw_ai_summary and looks_chinese(raw_ai_summary) and not _looks_bad_en_summary(raw_ai_summary):
            ai_summary = truncate_text(raw_ai_summary, AI_SUMMARY_MAX_CHARS)
        elif raw_summary_zh and looks_chinese(raw_summary_zh):
            ai_summary = truncate_text(raw_summary_zh, AI_SUMMARY_MAX_CHARS)
        else:
            ai_summary = _zh_fallback_summary(title_zh, source)

        if raw_summary and not _looks_bad_en_summary(raw_summary):
            summary = truncate_text(raw_summary, SUMMARY_MAX_CHARS)
        elif raw_summary and looks_chinese(raw_summary):
            summary = truncate_text(raw_summary, SUMMARY_MAX_CHARS)
        else:
            summary = truncate_text(raw_summary_zh or ai_summary, SUMMARY_MAX_CHARS)
    else:
        if not title_zh:
            title_zh = title
        if raw_ai_summary and not raw_ai_summary.startswith(('AI领域最新动态：', 'AI最新动态：')):
            ai_summary = truncate_text(raw_ai_summary, AI_SUMMARY_MAX_CHARS)
        elif raw_summary_zh:
            ai_summary = truncate_text(raw_summary_zh, AI_SUMMARY_MAX_CHARS)
        elif raw_summary:
            ai_summary = truncate_text(raw_summary, AI_SUMMARY_MAX_CHARS)
        else:
            ai_summary = truncate_text(title_zh or _zh_fallback_summary('', source), AI_SUMMARY_MAX_CHARS)

        if raw_summary:
            summary = truncate_text(raw_summary, SUMMARY_MAX_CHARS)
        else:
            summary = truncate_text(ai_summary or title_zh, SUMMARY_MAX_CHARS)

    if not title:
        title = title_zh or item_id
    if not title_zh:
        title_zh = title

    # 精简 published 时间精度（去微秒与多余零时区尾缀，保持合法 ISO-8601）
    if len(published) > 19 and re.match(r'^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}', published):
        published = published[:19].replace(' ', 'T')

    # 按紧凑原则去重冗余字段（避免 title==title_zh 与 summary==ai_summary 双倍占空间）：
    # 仅保留 COMPACT_FIELDS 白名单内的非冗余字段，单条约 350-420 字节
    final_ai = truncate_text(ai_summary, AI_SUMMARY_MAX_CHARS)
    final_summary = truncate_text(summary, SUMMARY_MAX_CHARS)

    # 中文条目若摘要与标题完全重复，则省略冗余摘要（页面生成时自动由标题与来源拼装导语）；
    # 英文条目始终保留中文 ai_summary（含中文回退），确保归档记录自带中文摘要
    if lang != 'en' and final_ai in {title, title_zh, f'{title_zh}。来源：{source}。'}:
        final_ai = ''
    if lang != 'en' and final_summary in {title, title_zh}:
        final_summary = ''

    record = {
        'id': item_id,
        'title': title,
    }
    if title_zh and title_zh != title:
        record['title_zh'] = title_zh
    if final_ai:
        record['ai_summary'] = final_ai
    elif final_summary:
        record['summary'] = final_summary
    if source:
        record['source'] = source
    if published:
        record['published'] = published
    if url:
        record['url'] = url
    if lang:
        record['lang'] = lang
    return record


def month_shard_for_record(record: dict) -> str:
    """根据 published 字段决定月度分片文件名：<YYYY-MM>.jsonl 或 unknown.jsonl。"""
    published = str(record.get('published') or '').strip()
    match = _YEAR_MONTH_RE.match(published)
    if match:
        year = int(match.group(1))
        month = int(match.group(2))
        if 1990 <= year <= 2100 and 1 <= month <= 12:
            return f'{year:04d}-{month:02d}.jsonl'
    return 'unknown.jsonl'


def _record_quality_score(record: dict) -> tuple:
    """用于去重时优先保留信息更完整、中文翻译更优质的记录。"""
    title_zh = record.get('title_zh') or record.get('title') or ''
    ai_summary = record.get('ai_summary') or record.get('summary') or ''
    is_fallback = ai_summary.startswith('这是一条')
    return (
        1 if looks_chinese(title_zh) else 0,
        1 if (looks_chinese(ai_summary) and not is_fallback) else 0,
        1 if record.get('url') else 0,
        1 if record.get('published') else 0,
        len(ai_summary),
        len(record.get('summary') or ''),
    )


def _serialize_shard(records_by_id: dict) -> bytes:
    lines = [
        json.dumps(records_by_id[key], ensure_ascii=False, separators=(',', ':'))
        for key in sorted(records_by_id.keys())
    ]
    return ('\n'.join(lines) + '\n').encode('utf-8')


def _load_existing_shards(target_dir: Path):
    shards = {}
    original_bytes = {}
    id_to_shard = {}
    if not target_dir.exists():
        return shards, original_bytes, id_to_shard

    for path in sorted(target_dir.glob('*.jsonl')):
        raw = path.read_bytes()
        original_bytes[path.name] = raw
        records = {}
        for line in raw.decode('utf-8', errors='replace').splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(obj, dict):
                continue
            rid = str(obj.get('id') or '').strip()
            if not rid or rid in id_to_shard:
                continue
            records[rid] = obj
            id_to_shard[rid] = path.name
        if records:
            shards[path.name] = records
    return shards, original_bytes, id_to_shard


def archive_items(items, archive_dir=None) -> int:
    """将新闻列表归档至月度分片 JSONL；返回本次新增归档条数。

    未发生字节变化的月度分片绝不重写，确保历史月份 0 字节 Git diff。
    """
    if not items:
        return 0
    target_dir = Path(archive_dir) if archive_dir is not None else ARCHIVE_DIR
    shards, original_bytes, id_to_shard = _load_existing_shards(target_dir)

    newly_archived = 0
    touched_shards = set()

    for raw_item in items:
        rec = compact_archive_record(raw_item)
        if rec is None:
            continue
        rid = rec['id']
        existing_shard = id_to_shard.get(rid)
        if existing_shard is None:
            shard_name = month_shard_for_record(rec)
            shards.setdefault(shard_name, {})[rid] = rec
            id_to_shard[rid] = shard_name
            touched_shards.add(shard_name)
            newly_archived += 1
        else:
            existing_rec = shards[existing_shard][rid]
            if _record_quality_score(rec) > _record_quality_score(existing_rec):
                shards[existing_shard][rid] = rec
                touched_shards.add(existing_shard)

    if not touched_shards:
        return 0

    target_dir.mkdir(parents=True, exist_ok=True)
    for shard_name in sorted(touched_shards):
        records_by_id = shards.get(shard_name) or {}
        if not records_by_id:
            continue
        payload = _serialize_shard(records_by_id)
        if payload != original_bytes.get(shard_name):
            (target_dir / shard_name).write_bytes(payload)

    return newly_archived


def load_archive_items(exclude_ids=None, archive_dir=None) -> list:
    """加载所有月度归档记录（按新到旧月份排序，排除 exclude_ids 中已存在的 id）。"""
    target_dir = Path(archive_dir) if archive_dir is not None else ARCHIVE_DIR
    if not target_dir.exists():
        return []

    excluded = {str(x) for x in (exclude_ids or ()) if x}
    seen = set()
    results = []

    shard_files = sorted(target_dir.glob('*.jsonl'), key=lambda p: (p.name == 'unknown.jsonl', p.name), reverse=False)
    # 倒序：最新月份在前，unknown.jsonl 在最后
    dated_files = [p for p in shard_files if p.name != 'unknown.jsonl']
    unknown_files = [p for p in shard_files if p.name == 'unknown.jsonl']
    ordered_files = list(reversed(dated_files)) + unknown_files

    for path in ordered_files:
        for line in path.read_text(encoding='utf-8').splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(obj, dict):
                continue
            rid = str(obj.get('id') or '').strip()
            if not rid or rid in excluded or rid in seen:
                continue
            seen.add(rid)
            results.append(obj)
    return results


def get_archive_stats(archive_dir=None) -> dict:
    """返回归档目录的统计摘要（文件数、总条数、总字节数与各分片明细）。"""
    target_dir = Path(archive_dir) if archive_dir is not None else ARCHIVE_DIR
    if not target_dir.exists():
        return {'files': 0, 'total_items': 0, 'total_bytes': 0, 'shards': {}}

    shards_info = {}
    total_items = 0
    total_bytes = 0
    for path in sorted(target_dir.glob('*.jsonl')):
        size = path.stat().st_size
        count = sum(1 for line in path.read_text(encoding='utf-8').splitlines() if line.strip())
        shards_info[path.name] = {'items': count, 'bytes': size}
        total_items += count
        total_bytes += size
    return {
        'files': len(shards_info),
        'total_items': total_items,
        'total_bytes': total_bytes,
        'shards': shards_info,
    }


def _select_historical_news_blobs(repo_root: Path) -> list:
    """选取覆盖全部历史发布新闻的 data/news.json git blob 列表。"""
    out = subprocess.check_output(
        ['git', 'log', '--all', '--reverse', '--raw', '--no-abbrev',
         '--format=COMMIT:%H %ad', '--date=short', '--', 'data/news.json'],
        cwd=repo_root,
        text=True,
        encoding='utf-8',
    )
    blobs = []
    seen = set()
    cur_date = ''
    for line in out.splitlines():
        if line.startswith('COMMIT:'):
            parts = line[7:].split()
            cur_date = parts[1] if len(parts) > 1 else ''
        elif line.startswith(':') and '\tdata/news.json' in line:
            new_sha = line.split()[3]
            if new_sha != '0' * 40 and new_sha not in seen:
                seen.add(new_sha)
                blobs.append((cur_date, new_sha))

    if not blobs:
        return []

    check_proc = subprocess.Popen(
        ['git', 'cat-file', '--batch-check=%(objectsize) %(objectname)'],
        cwd=repo_root,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    sizes_out, _ = check_proc.communicate('\n'.join(sha for _, sha in blobs) + '\n')
    sizes = {}
    for line in sizes_out.splitlines():
        parts = line.split()
        if len(parts) == 2:
            sizes[parts[1]] = int(parts[0])

    selected = []
    selected_set = set()

    def add(sha: str):
        if sha not in selected_set:
            selected_set.add(sha)
            selected.append(sha)

    prev_size = 0
    prev_sha = None
    for idx, (dt, sha) in enumerate(blobs):
        sz = sizes.get(sha, 0)
        # 2026-06-25 之前每次自动任务都可能淘汰旧闻且单文件很小，全量纳入
        if dt <= '2026-06-25':
            add(sha)
        # 2026-11-01 之后启用了 30 天 / 600 条滚动窗口，全量纳入
        elif dt >= '2026-11-01':
            add(sha)
        else:
            # 2026-06-26 ~ 2026-10-31 之间基本单调增长，捕获每次回落前的峰值与最后一个提交
            if prev_sha and sz < prev_size * 0.999:
                add(prev_sha)
            if idx == len(blobs) - 1 or (idx + 1 < len(blobs) and blobs[idx + 1][0] >= '2026-11-01'):
                add(sha)
        prev_size = sz
        prev_sha = sha

    if prev_sha:
        add(prev_sha)
    return selected


def _recover_missing_deleted_md_pages(repo: Path, existing_ids: set) -> list:
    """从历史已删除的 site/content/news/*.md 页面补齐未在 news.json 快照中出现的残缺条目。"""
    try:
        out = subprocess.check_output(
            ['git', 'log', '--diff-filter=D', '--raw', '--no-abbrev', '--format=', '--', 'site/content/news/'],
            cwd=repo,
            text=True,
            encoding='utf-8',
        )
    except (OSError, subprocess.CalledProcessError):
        return []

    missing_blobs = {}
    for line in out.splitlines():
        if not line.startswith(':') or '\tsite/content/news/' not in line:
            continue
        meta_part, rel_path = line.split('\t', 1)
        if not rel_path.endswith('.md') or rel_path.endswith('_index.md'):
            continue
        slug = rel_path[len('site/content/news/'):-3]
        if slug in existing_ids or slug in missing_blobs:
            continue
        old_sha = meta_part.split()[2]
        if old_sha and old_sha != '0' * 40:
            missing_blobs[slug] = old_sha

    if not missing_blobs:
        return []

    items = list(missing_blobs.items())
    proc = subprocess.Popen(
        ['git', 'cat-file', '--batch'],
        cwd=repo,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )

    def _feed():
        try:
            assert proc.stdin is not None
            for _, sha in items:
                proc.stdin.write((sha + '\n').encode('ascii'))
            proc.stdin.close()
        except OSError:
            pass

    writer = threading.Thread(target=_feed, daemon=True)
    writer.start()

    recovered = []
    assert proc.stdout is not None
    for slug, _ in items:
        header = proc.stdout.readline().decode('utf-8', errors='replace').strip()
        if not header:
            break
        parts = header.split()
        if len(parts) < 3 or parts[1] == 'missing':
            continue
        size = int(parts[2])
        payload = proc.stdout.read(size)
        proc.stdout.read(1)
        try:
            text = payload.decode('utf-8')
            if not text.startswith('+++'):
                continue
            fm_raw = text.split('+++\n', 2)[1]
            fm = tomllib.loads(fm_raw)
            params = fm.get('params') or {}
            rec = compact_archive_record({
                'id': params.get('id') or slug,
                'title': params.get('title_en') or fm.get('title') or slug,
                'title_zh': fm.get('title') or params.get('name') or '',
                'summary': params.get('summary') or '',
                'summary_zh': params.get('summary_zh') or '',
                'ai_summary': params.get('ai_summary') or params.get('intro') or '',
                'source': params.get('source') or '',
                'published': params.get('published') or '',
                'url': params.get('original_url') or '',
                'lang': params.get('lang') or '',
            })
            if rec is not None:
                recovered.append(rec)
        except Exception:
            continue

    writer.join(timeout=5)
    proc.wait()
    return recovered


def backfill_from_git_history(repo_root=None, archive_dir=None, *, include_active=False) -> dict:
    """一次性从 Git 历史回溯所有曾发布过的 news.json 文章与历史页面并写入月度归档。"""
    repo = Path(repo_root) if repo_root is not None else ROOT
    target_dir = Path(archive_dir) if archive_dir is not None else ARCHIVE_DIR
    selected_shas = _select_historical_news_blobs(repo)
    if not selected_shas:
        return {'blobs_scanned': 0, 'unique_recovered': 0, 'newly_archived': 0, 'stats': get_archive_stats(target_dir)}

    proc = subprocess.Popen(
        ['git', 'cat-file', '--batch'],
        cwd=repo,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )

    def _feed_stdin():
        try:
            assert proc.stdin is not None
            for sha in selected_shas:
                proc.stdin.write((sha + '\n').encode('ascii'))
            proc.stdin.close()
        except OSError:
            pass

    writer = threading.Thread(target=_feed_stdin, daemon=True)
    writer.start()

    merged_by_id = {}
    assert proc.stdout is not None
    for _ in selected_shas:
        header = proc.stdout.readline().decode('utf-8', errors='replace').strip()
        if not header:
            break
        parts = header.split()
        if len(parts) < 3 or parts[1] == 'missing':
            continue
        size = int(parts[2])
        payload = proc.stdout.read(size)
        proc.stdout.read(1)  # trailing LF
        try:
            arr = json.loads(payload.decode('utf-8'))
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        if not isinstance(arr, list):
            continue
        for raw_item in arr:
            rec = compact_archive_record(raw_item)
            if rec is None:
                continue
            rid = rec['id']
            prev = merged_by_id.get(rid)
            if prev is None or _record_quality_score(rec) > _record_quality_score(prev):
                merged_by_id[rid] = rec

    writer.join(timeout=5)
    proc.wait()

    # 补齐任何仅曾在历史 site/content/news/*.md 存在、但被跳过的极少数残缺 slug
    for rec in _recover_missing_deleted_md_pages(repo, set(merged_by_id.keys())):
        rid = rec['id']
        if rid not in merged_by_id:
            merged_by_id[rid] = rec

    # 默认排除当前仍在 data/news.json 滚动窗口中的活跃条目（它们退出窗口时会自动归档，避免双份存储）
    active_ids = set()
    current_news = repo / 'data' / 'news.json'
    if not include_active and current_news.exists():
        try:
            cur_arr = json.loads(current_news.read_text(encoding='utf-8'))
            if isinstance(cur_arr, list):
                active_ids = {str(x.get('id') or '').strip() for x in cur_arr if isinstance(x, dict) and x.get('id')}
        except (OSError, json.JSONDecodeError):
            pass

    to_archive = [rec for rid, rec in merged_by_id.items() if rid not in active_ids]
    newly_archived = archive_items(to_archive, archive_dir=target_dir)
    return {
        'blobs_scanned': len(selected_shas),
        'unique_recovered': len(to_archive),
        'newly_archived': newly_archived,
        'stats': get_archive_stats(target_dir),
    }


def main():
    parser = argparse.ArgumentParser(description='AI热榜月度分片永久新闻归档工具')
    parser.add_argument('--backfill-git', action='store_true', help='从 Git 历史回填所有曾发布过的新闻到月度归档')
    parser.add_argument('--stats', action='store_true', help='打印当前归档统计信息')
    args = parser.parse_args()

    if args.backfill_git:
        result = backfill_from_git_history()
        stats = result['stats']
        print(
            f"✅ 历史回填完成：扫描 {result['blobs_scanned']} 个快照，恢复 {result['unique_recovered']} 篇唯一新闻，"
            f"本次新增归档 {result['newly_archived']} 篇"
        )
        print(
            f"📦 归档总计：{stats['total_items']} 篇 / {stats['files']} 个月度分片 / "
            f"{stats['total_bytes'] / 1024 / 1024:.2f} MB"
        )
        for name, info in sorted(stats['shards'].items()):
            print(f"  - {name}: {info['items']} 篇 ({info['bytes'] / 1024:.1f} KB)")
        return 0

    stats = get_archive_stats()
    print(
        f"📦 归档统计：{stats['total_items']} 篇 / {stats['files']} 个月度分片 / "
        f"{stats['total_bytes'] / 1024 / 1024:.2f} MB"
    )
    for name, info in sorted(stats['shards'].items()):
        print(f"  - {name}: {info['items']} 篇 ({info['bytes'] / 1024:.1f} KB)")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
