#!/usr/bin/env python3
"""根据 data/news.json 与 data/news_archive/*.jsonl 生成站内可收录的新闻文章页。

特性：
- 零 404 永久 URL：全量生成活跃新闻与历史归档页（/news/<id>/）
- 2–3 句可读段落聚合（150–240 字），告别逐句换行碎片化阅读
- 构建期实体交叉链接（related_models / related_tools），将新闻 SEO 流量导入 /models/ 与 /tools/<id>/
- 7 类主题标签 + 句子安全 seo_description + 智能 seo_title + word_count
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

try:
    from scripts import common as _common
    from scripts.news_archive import load_archive_items
except ModuleNotFoundError:
    import common as _common
    from news_archive import load_archive_items

_common.configure_utf8_stdout()

ROOT = _common.ROOT
DATA_DIR = _common.DATA_DIR
NEWS_JSON = DATA_DIR / 'news.json'
MODELS_CURATED_JSON = DATA_DIR / 'models_curated.json'
TOOLS_JSON = DATA_DIR / 'tools.json'
ARCHIVE_DIR = DATA_DIR / 'news_archive'
CONTENT_DIR = ROOT / 'site' / 'content' / 'news'
GENERATED_MARKER = '<!-- AUTO-GENERATED: news page -->\n'
SOURCE_HEADING = '## 🔗 原始来源'

BAD_DOWNLOAD_TITLE_TRANSLATIONS = {
    '下载：介绍自然问题',
    '下载：介绍目前人工智能中最重要的 10 件事',
}

_FALLBACK_PLACEHOLDER_SUMMARIES = frozenset({
    '点击查看原文>', '点击查看原文', '阅读全文', '查看全文', 'read more', 'Read more',
})
PLACEHOLDER_SUMMARIES = getattr(_common, 'PLACEHOLDER_SUMMARIES', _FALLBACK_PLACEHOLDER_SUMMARIES)

_MEDIA_BOILERPLATE_RE = re.compile(
    r'(?:#欢迎关注[^\n]*$|欢迎关注[^\n]*公众号[^\n]*$|点击查看原文>?\s*$|阅读全文\s*$|查看全文\s*$)',
    re.IGNORECASE,
)

TOPIC_TAGS = getattr(_common, 'TOPIC_TAGS', (
    '大模型发布',
    '开源权重',
    'AI编程',
    'Agent与MCP',
    '多模态生图视频',
    '算力与芯片',
    '行业与安全',
))

_FALLBACK_TAG_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ('AI编程', (
        'cursor', 'windsurf', 'claude code', 'codex', 'copilot', 'trae', 'swe-bench',
        'coding agent', 'code generation', 'programming', 'ide', '编程', '写代码', '代码生成', '代码编辑器',
    )),
    ('Agent与MCP', (
        'mcp', 'model context protocol', 'agent', 'agentic', 'openclaw', 'manus', 'browser-use',
        'workflow', '智能体', '工作流', '多智能体', '工具调用',
    )),
    ('开源权重', (
        'open-weight', 'open weight', 'open source', 'open-source', 'huggingface', 'hugging face',
        'weights', 'apache 2.0', 'mit license', 'lora', 'ollama', 'vllm', 'sglang', '开源', '开放权重', '权重发布',
    )),
    ('多模态生图视频', (
        'video generation', 'image generation', 'multimodal', 'vision', 'audio', 'tts', 'voice',
        'sora', 'kling', 'seedance', 'runway', 'midjourney', 'flux', 'comfyui', 'nano banana', 'veo',
        '多模态', '生图', '视频生成', '图像生成', '文生视频', '语音合成', '可灵', '即梦',
    )),
    ('算力与芯片', (
        'nvidia', 'cuda', 'gpu', 'tpu', 'npu', 'hbm', 'blackwell', 'rubin', 'chip', 'semiconductor',
        'inference', 'datacenter', 'data center', '算力', '芯片', '显卡', '推理优化', '摩尔线程', '平头哥', '昇腾',
    )),
    ('大模型发布', (
        'llm', 'model', 'gpt-', 'claude', 'gemini', 'deepseek', 'qwen', 'glm', 'kimi', 'minimax',
        'grok', 'mistral', 'llama', 'gemma', 'mimo', 'hunyuan', 'step-', 'nemotron', 'benchmark',
        '大模型', '模型发布', '旗舰模型', '推理模型', '上下文', '基准测试', 'token',
    )),
    ('行业与安全', (
        'safety', 'security', 'policy', 'regulation', 'lawsuit', 'copyright', 'funding', 'valuation',
        'acquisition', 'export control', 'alignment', 'safeguard', 'privacy', 'governance', 'startup', 'founder',
        '融资', '估值', '收购', '安全', '监管', '合规', '版权', '出口管制', '治理', '法案', '初创', '创业',
    )),
)

_URL_RE = re.compile(r'https?://[^\s\u4e00-\u9fff]+')
_MARKDOWN_BLOCK_RE = re.compile(r'^\s*(?:#{1,6}\s+|>\s*|[-*+]\s+|\d+\.\s+|!\[[^\]]*\]\([^)]*\)\s*$)')
_SENTENCE_SPLIT_RE = re.compile(r'(?<=[。！？!?])(?=[”’」』）\)]*\S)|(?<=\.)\s+(?=[A-Z0-9\u4e00-\u9fff])')
_CN_PROVIDERS = frozenset({
    'DeepSeek', 'Qwen', 'Z.ai', 'MiniMax', 'MoonshotAI', 'Tencent', 'StepFun',
    'Xiaomi', 'InclusionAI', 'ByteDance Seed', '快手可灵', 'deepseek-ai', 'moonshotai',
})

# 高精度品牌/模型家族匹配规则（零写死具体版本号）
_MODEL_FAMILY_PATTERNS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ('Anthropic', r'(?:claude|anthropic|opus|sonnet|haiku)', ('coding', 'top')),
    ('OpenAI', r'(?:openai|chatgpt|gpt-\d|codex|\bo[134]\b)', ('top', 'coding')),
    ('Google', r'(?:gemini|deepmind|gemma|nano\s+banana)', ('top', 'multimodal', 'image')),
    ('DeepSeek', r'(?:deepseek|深度求索)', ('top', 'coding', 'open')),
    ('Qwen', r'(?:qwen|通义千问|通义)', ('top', 'open', 'coding')),
    ('Z.ai', r'(?:\bglm\b|glm-\d|智谱|z\.ai)', ('top', 'multimodal', 'open')),
    ('MoonshotAI', r'(?:\bkimi\b|月之暗面|moonshot)', ('watch', 'coding', 'open')),
    ('MiniMax', r'(?:minimax|海螺)', ('top',)),
    ('xAI', r'(?:\bgrok\b|\bxai\b)', ('top',)),
    ('Mistral', r'(?:mistral)', ('watch', 'open')),
    ('StepFun', r'(?:stepfun|阶跃星辰)', ('watch',)),
    ('Tencent', r'(?:hunyuan|混元|\bhy\d)', ('watch',)),
    ('Xiaomi', r'(?:\bmimo\b)', ('watch',)),
    ('InclusionAI', r'(?:inclusionai|蚂蚁百灵|百灵)', ('watch',)),
    ('NVIDIA', r'(?:nemotron)', ('watch',)),
    ('ByteDance Seed', r'(?:seedance)', ('video',)),
    ('快手可灵', r'(?:kling|可灵)', ('video',)),
    ('Runway', r'(?:runway)', ('video',)),
    ('black-forest-labs', r'(?:\bflux\b)', ('image',)),
)

# 高精度工具别名表（仅保留真实存在于 data/tools.json 中的 ID）
_CURATED_TOOL_ALIASES: tuple[tuple[str, str, int], ...] = (
    ('claude-code', r'claude\s*code', 10),
    ('codex-cli', r'codex\s*cli|openai\s+codex', 10),
    ('github-copilot', r'github\s+copilot|\bcopilot\b', 9),
    ('cursor', r'\bcursor\b', 9),
    ('windsurf', r'\bwindsurf\b', 9),
    ('trae', r'\btrae\b', 7),
    ('claude', r'\bclaude\b|anthropic', 7),
    ('chatgpt', r'\bchatgpt\b|\bopenai\b', 6),
    ('gemini', r'\bgemini\b', 7),
    ('deepseek', r'\bdeepseek\b|深度求索', 8),
    ('kimi', r'\bkimi\b|月之暗面', 8),
    ('通义千问', r'\bqwen\b|通义千问', 8),
    ('豆包', r'豆包|\bdoubao\b', 8),
    ('glm-4', r'智谱清言|智谱|\bglm-\d', 7),
    ('文心一言', r'文心一言|百度文心', 7),
    ('perplexity', r'\bperplexity\b', 8),
    ('notebooklm', r'\bnotebooklm\b', 8),
    ('ollama', r'\bollama\b', 9),
    ('lmstudio', r'lm\s*studio|\blmstudio\b', 9),
    ('vllm', r'\bvllm\b', 9),
    ('sglang', r'\bsglang\b', 9),
    ('comfyui', r'\bcomfyui\b', 9),
    ('midjourney', r'\bmidjourney\b', 9),
    ('flux', r'\bflux(?:\.\d|\s*\d|-\d)?\b', 8),
    ('可灵', r'可灵|\bkling\b', 8),
    ('sora', r'\bsora\b', 8),
    ('runway', r'\brunway\b', 8),
    ('dify', r'\bdify\b', 9),
    ('coze', r'\bcoze\b|扣子', 8),
    ('langchain', r'\blangchain\b|\blanggraph\b', 8),
    ('autogen', r'\bautogen\b', 8),
    ('crewai', r'\bcrewai\b', 8),
    ('n8n', r'\bn8n\b', 8),
    ('whisper', r'\bwhisper\b', 7),
    ('elevenlabs', r'\belevenlabs\b', 9),
    ('suno', r'\bsuno\b', 8),
)

_AMBIGUOUS_TOOL_NAMES = frozenset({
    'continue', 'pi', 'arc', 'run', 'flow', 'agent', 'chat', 'code', 'search', 'meta',
    'open', 'voice', 'video', 'image', 'music', 'design', 'write', 'read', 'copy',
    'tome', 'drift', 'gamma', 'jasper', 'poe', 'you', 'bolt', 'v0', 'trae', 'ray',
})

_DEFAULT_ENTITY_LINKER: EntityCrossLinker | None = None


def _sanitize_pipe(value: Any) -> str:
    return single_line(value).replace('|', '/')


def clean_title_zh(title_zh: str, title_en: str) -> str:
    title_zh = single_line(title_zh)
    title_en = single_line(title_en)
    if title_en.lower().startswith('the download:') and title_zh in BAD_DOWNLOAD_TITLE_TRANSLATIONS:
        return title_en
    return title_zh or title_en


def esc(value: Any) -> str:
    value = '' if value is None else str(value)
    # Filter control chars except CR LF TAB and DEL
    value = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', value)
    return value.replace('\\', '\\\\').replace('"', '\\"')


def slugify(value: str) -> str:
    value = (value or '').strip().lower()
    value = re.sub(r'[^a-z0-9\u4e00-\u9fff]+', '-', value)
    value = re.sub(r'-+', '-', value).strip('-')
    return value or 'news'


def toml_array(items) -> str:
    if not items:
        return '[]'
    return '[' + ', '.join(f'"{esc(x)}"' for x in items) + ']'


def normalize_iso_datetime(raw: str) -> str:
    """将 published 规范为合法 ISO-8601 时间（供 NewsArticle JSON-LD 与 article:published_time 使用）。"""
    value = single_line(raw)
    if not value:
        return ''
    match = re.match(r'^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(?:\.\d+)?(Z|[+-]\d{2}:?\d{2})?$', value)
    if match:
        date_part, time_part, tz_part = match.groups()
        if not tz_part:
            tz_part = '+08:00'
        elif tz_part != 'Z' and ':' not in tz_part and len(tz_part) == 5:
            tz_part = f'{tz_part[:3]}:{tz_part[3:]}'
        return f'{date_part}T{time_part}{tz_part}'
    date_match = re.search(r'(\d{4}-\d{2}-\d{2})', value)
    if date_match:
        return f'{date_match.group(1)}T00:00:00+08:00'
    return ''


def single_line(text: Any) -> str:
    return _common.clean_line(text)


def clean_summary(text: Any) -> str:
    cleaned_helper = getattr(_common, 'clean_summary_text', None)
    if callable(cleaned_helper):
        text = single_line(cleaned_helper(text))
    else:
        text = single_line(text)
        text = _MEDIA_BOILERPLATE_RE.sub('', text).strip()
    if not text or text in PLACEHOLDER_SUMMARIES or text.lower() in {'read more', 'click to read'}:
        return ''
    return text


def mostly_ascii(text: str) -> bool:
    text = text or ''
    if not text:
        return False
    ascii_chars = sum(1 for ch in text if ord(ch) < 128)
    return ascii_chars / max(len(text), 1) > 0.8


def zh_ratio(text: Any) -> float:
    return _common.zh_ratio(text)


def looks_chinese(text: Any) -> bool:
    text = str(text or '').strip()
    zh = sum('\u4e00' <= ch <= '\u9fff' for ch in text)
    return zh >= 2 and zh_ratio(text) >= 0.15


def looks_chinese_body(text: Any) -> bool:
    text = str(text or '').strip()
    zh = sum('\u4e00' <= ch <= '\u9fff' for ch in text)
    return zh >= 4 and zh_ratio(text) >= 0.35


def looks_bad_en_summary(text: Any) -> bool:
    text = clean_summary(text)
    if not text:
        return True
    low = text.lower()
    if text.startswith('AI领域最新动态：') or text.startswith('AI最新动态：'):
        return True
    if 'click to read' in low or 'click to view' in low:
        return True
    if mostly_ascii(text) and len(text) < 40:
        return True
    if mostly_ascii(text) and text.endswith('。'):
        return True
    return False


def truncate_sentence_zh(text: str, limit: int = 130) -> str:
    helper = getattr(_common, 'truncate_sentence_zh', None)
    if callable(helper):
        return single_line(helper(text, limit=limit))
    text = single_line(text)
    if len(text) <= limit:
        return text
    window = text[:limit]
    # 优先在句末标点截断
    for punct in ('。', '！', '？', '；'):
        pos = window.rfind(punct)
        if pos >= int(limit * 0.52):
            return window[: pos + 1].strip()
    # 其次在逗号或英文空格边界截断，避免劈断英文单词
    for punct in ('，', '、', ',', ' '):
        pos = window.rfind(punct)
        if pos >= int(limit * 0.62):
            return window[:pos].rstrip('，、, ；:：') + '…'
    return window[: limit - 1].rstrip() + '…'


def classify_article_tags(item: dict[str, Any], *, max_tags: int = 2) -> list[str]:
    """保留已有合法标签；无标签时使用 7 类确定性主题规则归类。"""
    existing = [single_line(t) for t in (item.get('tags') or []) if single_line(t)]
    if existing:
        deduped = []
        for t in existing:
            if t not in deduped:
                deduped.append(t)
        return deduped[:4]

    shared_classifier = getattr(_common, 'classify_news_tags', None)
    if callable(shared_classifier):
        result = [single_line(t) for t in (shared_classifier(item, max_tags=max_tags) or []) if single_line(t)]
        if result:
            return result[:max_tags]

    blob = ' '.join(
        single_line(item.get(k) or '')
        for k in ('title_zh', 'title', 'ai_summary', 'summary_zh', 'summary')
    ).lower()
    if not blob:
        return []

    scored: list[tuple[int, int, str]] = []
    for idx, (tag, keywords) in enumerate(_FALLBACK_TAG_RULES):
        hits = 0
        for kw in keywords:
            if kw.isascii():
                if re.search(rf'(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])', blob):
                    hits += 1
            elif kw in blob:
                hits += 1
        if hits > 0:
            scored.append((hits, -idx, tag))
    scored.sort(reverse=True)
    return [tag for _, _, tag in scored[:max_tags]]


def zh_fast_read_fallback(title_zh: str, source: str, require_chinese_title: bool = False) -> str:
    title_is_usable = bool(single_line(title_zh)) and (
        not require_chinese_title or looks_chinese(title_zh)
    )
    if title_is_usable and source:
        return f'{title_zh}。来源：{source}。'
    if title_is_usable:
        return title_zh
    if source:
        return f'这是一条来自 {source} 的 AI 资讯，完整细节请查看下方原始来源。'
    return '这是一条 AI 资讯，完整细节请查看下方原始来源。'


def build_intro(item: dict[str, Any], title_zh: str, source: str) -> str:
    ai_summary = clean_summary(item.get('ai_summary') or '')
    summary_zh = clean_summary(item.get('summary_zh') or '')
    summary = clean_summary(item.get('summary') or '')
    lang = (item.get('lang') or '').lower()
    if lang == 'en':
        if ai_summary and looks_chinese(ai_summary) and not looks_bad_en_summary(ai_summary):
            return ai_summary
        if summary_zh and looks_chinese(summary_zh):
            return summary_zh
        return zh_fast_read_fallback(title_zh, source, require_chinese_title=True)
    if ai_summary:
        return ai_summary
    if summary_zh:
        return summary_zh
    if summary:
        return summary
    return zh_fast_read_fallback(title_zh, source)


def normalize_body(text: Any) -> str:
    text = str(text or '').replace('\r', '\n')
    text = _MEDIA_BOILERPLATE_RE.sub('', text)
    return re.sub(r'\n{3,}', '\n\n', text).strip()


def select_article_body(item: dict[str, Any], intro: str) -> str:
    """选择页面正文；英文来源只允许中文候选，禁止回退到英文原文。"""
    lang = str(item.get('lang') or '').lower()
    if lang == 'en':
        candidates = (
            item.get('content_zh'),
            item.get('article_body_zh'),
            item.get('content_excerpt_zh'),
            item.get('rewrite_body'),
            item.get('content_rewrite'),
            item.get('article_body'),
        )
        for candidate in candidates:
            body = normalize_body(candidate)
            if body and looks_chinese_body(body):
                return body
        return normalize_body(intro) or zh_fast_read_fallback('', item.get('source', ''))

    candidates = (
        item.get('rewrite_body'),
        item.get('article_body'),
        item.get('content_rewrite'),
        item.get('content_zh'),
        item.get('content_excerpt'),
        item.get('content_text'),
    )
    for candidate in candidates:
        body = normalize_body(candidate)
        if body:
            return body
    return normalize_body(intro)


def _split_sentences(block: str) -> list[str]:
    """将中文/中英混排正文切分为自然句子，保留引号与括号完整性。"""
    compact = re.sub(r'\s*\n\s*', ' ', block).strip()
    compact = re.sub(r'([。！？；，、：])\s+(?=[\u4e00-\u9fff])', r'\1', compact)
    if not compact:
        return []
    parts = [s.strip() for s in _SENTENCE_SPLIT_RE.split(compact) if s and s.strip()]
    merged: list[str] = []
    for seg in parts:
        # 将孤立收引号/右括号并回前一句
        if merged and re.fullmatch(r'[”’」』）\)\]]+', seg):
            merged[-1] += seg
        elif merged and seg[0] in '”’」』）)]' and not merged[-1].endswith(('”', '’', '」', '』')):
            m = re.match(r'^([”’」』）\)\]]+)(.*)$', seg)
            if m:
                merged[-1] += m.group(1)
                rest = m.group(2).strip()
                if rest:
                    merged.append(rest)
            else:
                merged.append(seg)
        else:
            merged.append(seg)
    return merged


def _group_sentences_into_paragraphs(sentences: list[str], min_chars: int = 150, max_chars: int = 240) -> list[str]:
    """每 2–3 句（约 150–240 字）合并为一个易读自然段。"""
    if not sentences:
        return []
    if len(sentences) <= 2 and sum(len(s) for s in sentences) <= max_chars + 40:
        return [''.join(sentences) if not sentences[0][-1:].isascii() else ' '.join(sentences)]

    paragraphs: list[str] = []
    buf: list[str] = []
    buf_len = 0

    def _join(parts: list[str]) -> str:
        out = ''
        for part in parts:
            if not out:
                out = part
            elif out[-1].isascii() and part[0].isascii():
                out += ' ' + part
            else:
                out += part
        return out

    for sent in sentences:
        sent_len = len(sent)
        if buf and (
            (len(buf) >= 2 and buf_len >= min_chars)
            or (buf_len + sent_len > max_chars and buf_len >= 90)
            or len(buf) >= 3
        ):
            paragraphs.append(_join(buf))
            buf = [sent]
            buf_len = sent_len
        else:
            buf.append(sent)
            buf_len += sent_len

    if buf:
        tail = _join(buf)
        if paragraphs and len(tail) < 48 and len(paragraphs[-1]) + len(tail) <= max_chars + 60:
            paragraphs[-1] = _join([paragraphs[-1], tail])
        else:
            paragraphs.append(tail)
    return paragraphs


def format_readable_paragraphs(raw_body: str, *, min_chars: int = 150, max_chars: int = 240) -> str:
    """将正文规范为 2–3 句（~150–240 字）自然段，保留 Markdown 标题/引用/列表/图片。"""
    text = normalize_body(raw_body)
    if not text:
        return ''

    if '\n\n' in text:
        blocks = [b.strip() for b in text.split('\n\n') if b.strip()]
    else:
        # 逐行扫描，将 Markdown 特殊块独立出来，连续正文行聚成段落再按句分组
        blocks = []
        prose_lines: list[str] = []
        for line in text.splitlines():
            stripped = line.strip()
            if not stripped:
                if prose_lines:
                    blocks.append('\n'.join(prose_lines))
                    prose_lines = []
                continue
            if _MARKDOWN_BLOCK_RE.match(stripped):
                if prose_lines:
                    blocks.append('\n'.join(prose_lines))
                    prose_lines = []
                blocks.append(stripped)
            else:
                prose_lines.append(stripped)
        if prose_lines:
            blocks.append('\n'.join(prose_lines))

    formatted: list[str] = []
    for block in blocks:
        if _MARKDOWN_BLOCK_RE.match(block):
            formatted.append(block)
            continue
        if '\n' not in block and len(block) <= min_chars:
            formatted.append(block)
            continue
        sentences = _split_sentences(block)
        if len(sentences) <= 1:
            formatted.append(re.sub(r'\s*\n\s*', ' ', block).strip())
        elif '\n' not in block and len(sentences) <= 2 and len(block) <= max_chars:
            formatted.append(block)
        else:
            formatted.extend(_group_sentences_into_paragraphs(sentences, min_chars=min_chars, max_chars=max_chars))

    return '\n\n'.join(p for p in formatted if p).strip()


def count_article_words(text: str) -> int:
    """统计中文字符数 + 英文词数，用于 NewsArticle JSON-LD wordCount。"""
    cleaned = _URL_RE.sub(' ', str(text or ''))
    cleaned = re.sub(r'!\[[^\]]*\]\([^)]*\)', ' ', cleaned)
    cjk_count = sum('\u4e00' <= ch <= '\u9fff' for ch in cleaned)
    ascii_words = len(re.findall(r'[A-Za-z0-9]+(?:[-_.][A-Za-z0-9]+)*', cleaned))
    return cjk_count + ascii_words


def build_seo_title(title_zh: str, primary_tag: str, *, archived: bool = False) -> str:
    title_zh = single_line(title_zh)
    if archived:
        if len(title_zh) > 34:
            return f'{title_zh} - AI热榜'
        return f'{title_zh}｜历史归档资讯 - AI热榜'
    if len(title_zh) > 34:
        return f'{title_zh} - AI热榜'
    if primary_tag:
        return f'{title_zh}｜{primary_tag} - AI热榜'
    return f'{title_zh}｜AI资讯解读 - AI热榜'


def build_seo_description(intro: str, title_zh: str, source: str) -> str:
    """生成 80–140 字、句子完整且带来源归属的 SEO 描述。"""
    clean_intro = clean_summary(intro)
    suffix = f'（来源：{source}）' if source and source not in clean_intro else ''
    if not clean_intro:
        base = f'{title_zh}：AI热榜整理的中文快读与要点解析，快速掌握这条 AI 行业动态的核心进展。'
        return truncate_sentence_zh(base + suffix, limit=140)

    candidate = clean_intro
    # 摘要偏短时补充标题上下文以增强搜索摘要信息量
    if len(candidate) < 55 and title_zh and title_zh not in candidate:
        candidate = f'{title_zh}。{candidate}'
    if source and source not in candidate:
        budget = max(60, 140 - len(suffix))
        candidate = truncate_sentence_zh(candidate, limit=budget).rstrip('。；， ') + f'（来源：{source}）'
        return candidate[:140]
    return truncate_sentence_zh(candidate, limit=140)


def _model_workbench_tab(model: dict[str, Any]) -> str:
    cat = str(model.get('category') or '').lower()
    if cat == 'coding':
        return 'coding'
    if cat == 'open' or model.get('is_open_weight'):
        return 'open'
    if cat in {'multimodal', 'image', 'video'}:
        return 'multimodal'
    if model.get('is_cn') or str(model.get('provider') or '') in _CN_PROVIDERS:
        return 'cn'
    if model.get('has_free'):
        return 'budget'
    if cat == 'top':
        return 'reasoning'
    return ''


def _format_related_model_entry(model: dict[str, Any]) -> str:
    name = _sanitize_pipe(model.get('name') or '')
    url = _sanitize_pipe(model.get('url') or 'https://aihot.bt199.com/models/')
    provider = _sanitize_pipe(model.get('provider') or '')
    meta = _sanitize_pipe(model.get('meta') or '')
    pricing = _sanitize_pipe(model.get('pricing_display') or '')
    meta_bits = [b for b in (provider, meta) if b]
    if pricing and pricing not in meta and len(' · '.join(meta_bits)) < 26:
        meta_bits.append(pricing)
    meta_str = ' · '.join(meta_bits)
    tab = _sanitize_pipe(_model_workbench_tab(model))
    return f'{name}|{url}|{meta_str}|{tab}'


def _format_related_tool_entry(tool: dict[str, Any]) -> str:
    tid = _sanitize_pipe(tool.get('id') or '')
    name = _sanitize_pipe(tool.get('name') or tid)
    cat = _sanitize_pipe(tool.get('category') or 'AI工具')
    return f'{tid}|{name}|{cat}'


class EntityCrossLinker:
    """构建期预编译实体交叉链接器（O(1) 启动，数千篇文章毫秒级匹配）。"""

    def __init__(self, models: list[dict[str, Any]], tools: list[dict[str, Any]]):
        self.models = [m for m in models if isinstance(m, dict) and m.get('name')]
        self.tools_by_id: dict[str, dict[str, Any]] = {}
        for t in tools:
            if not isinstance(t, dict) or not t.get('id'):
                continue
            if str(t.get('link_status') or '').lower() == 'dead':
                continue
            if t.get('is_directory'):
                continue
            self.tools_by_id[str(t['id']).strip()] = t

        # 按 provider 建索引，供家族动态映射使用
        self.models_by_provider: dict[str, list[dict[str, Any]]] = {}
        for m in self.models:
            prov = str(m.get('provider') or '').strip()
            self.models_by_provider.setdefault(prov.lower(), []).append(m)

        # 精确模型名正则（优先匹配）
        self.exact_model_patterns: list[tuple[re.Pattern[str], dict[str, Any]]] = []
        for m in self.models:
            name = single_line(m.get('name') or '')
            if len(name) < 4:
                continue
            pat = rf'(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])' if name.isascii() else re.escape(name)
            self.exact_model_patterns.append((re.compile(pat, re.IGNORECASE), m))

        self.family_patterns: list[tuple[str, re.Pattern[str], tuple[str, ...]]] = [
            (prov.lower(), re.compile(pattern, re.IGNORECASE), pref_cats)
            for prov, pattern, pref_cats in _MODEL_FAMILY_PATTERNS
            if prov.lower() in self.models_by_provider
        ]

        # 编译工具匹配规则（仅限已验证存在于 data/tools.json 中的工具）
        self.tool_patterns: list[tuple[str, re.Pattern[str], int]] = []
        covered_tool_ids: set[str] = set()
        for tid, pattern, weight in _CURATED_TOOL_ALIASES:
            if tid in self.tools_by_id:
                self.tool_patterns.append((tid, re.compile(pattern, re.IGNORECASE), weight))
                covered_tool_ids.add(tid)

        # 动态补充其余非遗留热门工具（避免歧义短英文词）
        for tid, tool in self.tools_by_id.items():
            if tid in covered_tool_ids or tool.get('legacy'):
                continue
            name = single_line(tool.get('name') or '')
            low = name.lower()
            if not name or low in _AMBIGUOUS_TOOL_NAMES:
                continue
            if name.isascii():
                if len(name) < 5 or ' ' not in name and not re.search(r'[A-Z].*[A-Z]|ai$|gpt|llm|ui$|db$', name, re.IGNORECASE):
                    continue
                pat = rf'(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])'
            else:
                if len(name) < 2:
                    continue
                pat = re.escape(name)
            self.tool_patterns.append((tid, re.compile(pat, re.IGNORECASE), 5))

    @classmethod
    def from_data_dir(cls, data_dir: Path | None = None) -> 'EntityCrossLinker':
        base = data_dir or DATA_DIR
        curated = _common.load_json(base / 'models_curated.json', {})
        models = curated.get('items', []) if isinstance(curated, dict) else []
        tools_raw = _common.load_json(base / 'tools.json', [])
        tools = tools_raw.get('items', []) if isinstance(tools_raw, dict) else (tools_raw if isinstance(tools_raw, list) else [])
        return cls(models, tools)

    def match(self, text: str, *, max_models: int = 3, max_tools: int = 4) -> tuple[list[str], list[str]]:
        if not text:
            return [], []
        clean_text = _URL_RE.sub(' ', text)
        is_coding_context = bool(re.search(r'(?:coding|code|编程|代码|ide|swe-bench|claude\s*code|agent|智能体)', clean_text, re.IGNORECASE))

        # 1. 匹配关联模型
        model_scores: dict[str, tuple[int, dict[str, Any]]] = {}
        for rx, m in self.exact_model_patterns:
            if rx.search(clean_text):
                mname = str(m['name'])
                prev = model_scores.get(mname, (0, m))[0]
                model_scores[mname] = (max(prev, 20), m)

        for prov_key, rx, pref_cats in self.family_patterns:
            if not rx.search(clean_text):
                continue
            candidates = self.models_by_provider.get(prov_key) or []
            if not candidates:
                continue
            ordered_cats = (('coding',) + pref_cats) if is_coding_context else pref_cats
            picked = None
            for cat in ordered_cats:
                for cand in candidates:
                    if cand.get('category') == cat:
                        picked = cand
                        break
                if picked:
                    break
            if not picked:
                picked = candidates[0]
            mname = str(picked['name'])
            if mname not in model_scores:
                model_scores[mname] = (10, picked)

        ranked_models = sorted(
            model_scores.values(),
            key=lambda pair: (pair[0], int(pair[1].get('iq') or 0), str(pair[1].get('freshness') or '')),
            reverse=True,
        )
        related_models = [_format_related_model_entry(m) for _, m in ranked_models[:max_models]]

        # 2. 匹配关联工具（全部经过 tools_by_id 校验）
        tool_scores: dict[str, int] = {}
        for tid, rx, weight in self.tool_patterns:
            if rx.search(clean_text):
                tool_scores[tid] = max(tool_scores.get(tid, 0), weight)

        # 上下文联动增强：提到 Claude + 编程/CLI 自动关联 claude-code；OpenAI + Codex/CLI 关联 codex-cli
        if is_coding_context and 'claude' in tool_scores and 'claude-code' in self.tools_by_id:
            tool_scores['claude-code'] = max(tool_scores.get('claude-code', 0), 8)

        ranked_tool_ids = sorted(
            tool_scores.keys(),
            key=lambda tid: (
                tool_scores[tid],
                int(self.tools_by_id[tid].get('heat_score') or self.tools_by_id[tid].get('score') or 0),
                int(self.tools_by_id[tid].get('stars') or 0),
            ),
            reverse=True,
        )
        related_tools = [
            _format_related_tool_entry(self.tools_by_id[tid])
            for tid in ranked_tool_ids[:max_tools]
        ]
        return related_models, related_tools


def _get_default_entity_linker() -> EntityCrossLinker:
    global _DEFAULT_ENTITY_LINKER
    if _DEFAULT_ENTITY_LINKER is None:
        _DEFAULT_ENTITY_LINKER = EntityCrossLinker.from_data_dir(DATA_DIR)
    return _DEFAULT_ENTITY_LINKER


def build_keywords(item: dict[str, Any], *, tags: list[str] | None = None, related_models: list[str] | None = None, related_tools: list[str] | None = None) -> str:
    parts = [
        item.get('title_zh') or item.get('title', ''),
        item.get('source', ''),
        'AI新闻',
        'AI资讯',
        'AI热榜',
    ]
    parts.extend((tags if tags is not None else (item.get('tags') or []))[:4])
    for entry in (related_models or [])[:3]:
        parts.append(entry.split('|', 1)[0])
    for entry in (related_tools or [])[:3]:
        segs = entry.split('|')
        if len(segs) > 1:
            parts.append(segs[1])
    seen = []
    for part in parts:
        part = single_line(part)
        if part and part not in seen:
            seen.append(part)
    return ', '.join(seen)


def build_page(item: dict[str, Any], list_page: int = 1, archived: bool = False, *, entity_linker: EntityCrossLinker | None = None) -> str:
    news_id = item.get('id') or slugify(item.get('title_zh') or item.get('title') or 'news')
    slug = item.get('slug') or news_id
    title = single_line(item.get('title') or slug)
    title_zh = clean_title_zh(item.get('title_zh') or title, title)
    source = single_line(item.get('source', ''))
    published = single_line(item.get('published', ''))
    date_published = normalize_iso_datetime(published or item.get('collected_at', ''))
    url = single_line(item.get('url', ''))
    ai_summary = clean_summary(item.get('ai_summary') or '')
    summary_zh = clean_summary(item.get('summary_zh') or '')
    summary = clean_summary(item.get('summary') or '')
    lang = single_line(item.get('lang', ''))
    if str(lang).lower() == 'en' and looks_bad_en_summary(ai_summary):
        ai_summary = ''
    tags = classify_article_tags(item)
    primary_tag = tags[0] if tags else ''
    cover_image = single_line(item.get('cover_image', ''))
    intro = single_line(build_intro(item, title_zh, source))
    seo_title = build_seo_title(title_zh, primary_tag, archived=archived)
    seo_description = build_seo_description(intro, title_zh, source)

    raw_body = select_article_body(item, intro)
    if not raw_body:
        raw_body = intro
    if str(lang).lower() == 'en' and not looks_chinese(raw_body):
        raw_body = zh_fast_read_fallback(title_zh, source, require_chinese_title=True)
        if not looks_chinese(raw_body):
            raw_body = zh_fast_read_fallback('', source)

    formatted_body = format_readable_paragraphs(raw_body)
    word_count = count_article_words(formatted_body)

    linker = entity_linker if entity_linker is not None else _get_default_entity_linker()
    search_context = f'{title} {title_zh} {summary} {intro} {formatted_body[:1500]}'
    related_models, related_tools = linker.match(search_context)

    body_sections = [formatted_body]
    if archived:
        body_sections.append(
            '> 📦 **永久历史归档**：本文已归档保存核心中文摘要与原始出处。如需了解近期前沿动态，请访问 [最新 AI 资讯](/news/) 或使用 [全站搜索](/search/)。'
        )
    rendered_body = '\n\n'.join(part for part in body_sections if part)

    params_lines = [
        '[params]',
        f'id = "{esc(news_id)}"',
        f'name = "{esc(title_zh)}"',
        f'title_en = "{esc(title)}"',
        f'original_url = "{esc(url)}"',
        f'source = "{esc(source)}"',
        f'published = "{esc(published)}"',
        f'datePublished = "{esc(date_published)}"',
        f'lang = "{esc(lang)}"',
        f'intro = "{esc(intro)}"',
        f'ai_summary = "{esc(ai_summary)}"',
        f'summary = "{esc(summary)}"',
        f'summary_zh = "{esc(summary_zh)}"',
        f'tags = {toml_array(tags)}',
        f'primary_tag = "{esc(primary_tag)}"',
        f'word_count = {int(word_count)}',
        f'related_models = {toml_array(related_models)}',
        f'related_tools = {toml_array(related_tools)}',
        f'list_page = {int(list_page)}',
        f'archived = {"true" if archived else "false"}',
    ]
    if cover_image:
        params_lines.append(f'cover_image = "{esc(cover_image)}"')

    keywords = build_keywords(item, tags=tags, related_models=related_models, related_tools=related_tools)
    lines = [
        '+++',
        f'title = "{esc(title_zh)}"',
        f'description = "{esc(seo_description)}"',
        f'seo_title = "{esc(seo_title)}"',
        f'seo_description = "{esc(seo_description)}"',
        f'seo_keywords = "{esc(keywords)}"',
        f'slug = "{esc(slug)}"',
        'type = "news"',
        '',
        *params_lines,
        '+++',
        '',
        GENERATED_MARKER.rstrip(),
        '',
        rendered_body,
        '',
        '## 🔗 原始来源',
        '',
        '如果你要核对细节，可以再看原文：',
        f'[{source or "原文链接"}原文链接]({url})' if url else '原文链接暂不可用。',
        '',
    ]
    return '\n'.join(lines) + '\n'


def frontmatter_string(text: str, key: str) -> str:
    match = re.search(rf'(?m)^{re.escape(key)} = "(.*)"$', text)
    if not match:
        return ''
    return match.group(1).replace('\\"', '"').replace('\\\\', '\\')


def sanitize_legacy_english_page(path: Path) -> bool:
    """清理已脱离 news.json、但仍永久保留的旧英文正文页。"""
    text = path.read_text(encoding='utf-8')
    marker = GENERATED_MARKER.rstrip()
    if marker not in text or not re.search(r'(?m)^lang = "en"$', text):
        return False

    before, after = text.split(marker, 1)
    if SOURCE_HEADING not in after:
        return False
    body, source_section = after.split(SOURCE_HEADING, 1)
    body_without_images = re.sub(r'(?m)^!\[[^\]]*\]\([^)]*\)\s*$', '', body)
    if looks_chinese(body_without_images):
        return False

    intro = frontmatter_string(text, 'intro')
    if not looks_chinese(intro):
        title = frontmatter_string(text, 'title')
        source = frontmatter_string(text, 'source')
        intro = zh_fast_read_fallback(title, source, require_chinese_title=True)

    images = re.findall(r'(?m)^!\[[^\]]*\]\([^)]*\)\s*$', body)
    replacement_parts = [intro] + images
    replacement = '\n\n'.join(part for part in replacement_parts if part).strip()
    updated = f'{before}{marker}\n\n{replacement}\n\n{SOURCE_HEADING}{source_section}'
    path.write_text(updated, encoding='utf-8')
    return True


def _write_if_changed(path: Path, content: str) -> None:
    if path.exists():
        try:
            if path.read_text(encoding='utf-8') == content:
                return
        except OSError:
            pass
    path.write_text(content, encoding='utf-8')


def _safe_page_slug(raw_slug: str) -> str:
    slug = single_line(raw_slug)
    if not slug or any(ch in slug for ch in ('/', '\\', ':', '*', '?', '"', '<', '>', '|')):
        return slugify(slug)
    return slug


def generate_news_pages() -> str:
    news = json.loads(NEWS_JSON.read_text(encoding='utf-8')) if NEWS_JSON.exists() else []
    CONTENT_DIR.mkdir(parents=True, exist_ok=True)
    linker = EntityCrossLinker.from_data_dir(DATA_DIR)

    active_generated = 0
    active_ids = set()
    active_paths = set()
    for index, item in enumerate(news):
        news_id = str(item.get('id') or slugify(item.get('title_zh') or item.get('title') or 'news')).strip()
        slug = _safe_page_slug(item.get('slug') or news_id)
        path = CONTENT_DIR / f'{slug}.md'
        _write_if_changed(
            path,
            build_page(
                {**item, 'id': news_id, 'slug': slug},
                list_page=(index // 10) + 1,
                archived=False,
                entity_linker=linker,
            ),
        )
        active_ids.add(news_id)
        active_ids.add(slug)
        active_paths.add(path.resolve())
        active_generated += 1

    archive_generated = 0
    for item in load_archive_items(exclude_ids=active_ids, archive_dir=ARCHIVE_DIR):
        news_id = str(item.get('id') or '').strip()
        if not news_id:
            continue
        slug = _safe_page_slug(item.get('slug') or news_id)
        path = CONTENT_DIR / f'{slug}.md'
        if path.resolve() in active_paths:
            continue
        _write_if_changed(
            path,
            build_page(
                {**item, 'id': news_id, 'slug': slug},
                list_page=1,
                archived=True,
                entity_linker=linker,
            ),
        )
        active_paths.add(path.resolve())
        archive_generated += 1

    # 清理不再属于活跃新闻或永久归档的过期自动生成页（绝不删除 _index.md 或手工页面）
    removed = 0
    sanitized = 0
    for path in CONTENT_DIR.glob('*.md'):
        if path.name == '_index.md' or path.resolve() in active_paths:
            continue
        text = path.read_text(encoding='utf-8', errors='ignore')
        if GENERATED_MARKER.rstrip() in text:
            path.unlink()
            removed += 1
        elif sanitize_legacy_english_page(path):
            sanitized += 1

    return (
        f'生成 {active_generated} 个活跃新闻页 + {archive_generated} 个永久归档页'
        f'（共 {active_generated + archive_generated} 页），清理 {removed} 个过期页，修复 {sanitized} 个历史英文页'
    )


if __name__ == '__main__':
    print(generate_news_pages())
