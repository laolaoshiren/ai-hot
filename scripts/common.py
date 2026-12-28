#!/usr/bin/env python3
"""Shared stdlib-only utilities for AI-Hot data & build scripts."""

from __future__ import annotations

import html
import json
import re
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping

ROOT: Path = Path(__file__).resolve().parents[1]
DATA_DIR: Path = ROOT / "data"
SITE_DIR: Path = ROOT / "site"
SITE_DATA_DIR: Path = SITE_DIR / "data"
SITE_CONTENT_DIR: Path = SITE_DIR / "content"
SITE_STATIC_DIR: Path = SITE_DIR / "static"

# Fixed UTC+8 avoids ZoneInfo("Asia/Shanghai") failures on Windows without tzdata;
# China does not observe daylight saving time.
SH_TZ: timezone = timezone(timedelta(hours=8))

DEFAULT_USER_AGENT: str = "AI-Hot-Bot/4.0 (https://aihot.bt199.com)"

_UNSET: object = object()
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]+")
_WHITESPACE_RE = re.compile(r"\s+")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_FOLLOW_TAIL_RE = re.compile(r"#欢迎关注.*$", re.S)
_PLACEHOLDER_RE = re.compile(
    r"^(?:点击查看原文|查看原文|阅读全文|阅读原文|查看详情|了解更多|read\s*more|click\s*to\s*(?:read|view))\s*[>»→…\.]*$",
    re.I,
)
_HN_META_RE = re.compile(r"(?:文章网址|Article URL)\s*[:：].*(?:评论网址|Comments URL)\s*[:：].*", re.I | re.S)
_DANGLING_OPEN_CHARS = "《「『（(“[【'\"`("
_TRAILING_CLAUSE_PUNCT = "，、：；,;·—–- "

PLACEHOLDER_SUMMARIES: frozenset[str] = frozenset({
    "点击查看原文>",
    "点击查看原文",
    "阅读全文",
    "阅读原文",
    "查看原文",
    "Read more",
    "read more",
    "Read more...",
    "Continue reading",
})

AD_PATTERNS: tuple[str, ...] = (
    r"#欢迎关注.*",
    r"欢迎关注.*微信公众号.*",
    r"长按(?:识别)?二维码关注.*",
    r"点击(?:下方)?卡片关注.*",
    r"Meet your next investor.*",
    r"Your next round\.?",
    r"Your next hire\.?",
    r"Your next breakout opportunity\.?",
    r"Find it at TechCrunch Disrupt.*",
    r"Register now to save.*",
    r"Subscribe to .* newsletter.*",
    r"Sign up for .* newsletter.*",
    r"The post .* appeared first on .*",
    r"This post was originally published on .*",
)
_AD_REGEXES: tuple[re.Pattern[str], ...] = tuple(re.compile(pat, re.I) for pat in AD_PATTERNS)

AI_TERM_FIXES: tuple[tuple[str, str], ...] = (
    ("大型法学硕士", "大语言模型"),
    ("小型法学硕士", "小型大模型"),
    ("开源法学硕士", "开源大模型"),
    ("法学硕士", "大语言模型"),
    ("基于变压器", "基于 Transformer "),
    ("变压器模型", "Transformer 模型"),
    ("变压器架构", "Transformer 架构"),
    ("元补丁", "Meta 修复"),
    ("元人工智能", "Meta AI"),
    ("人工智能编程 Agent", "AI 编程助手"),
    ("人工智能编程代理", "AI 编程助手"),
    ("代理编码工作流程", "Agent 编程工作流"),
    ("代理编码", "Agent 编程"),
    ("人工智能代理", "AI Agent"),
    ("AI 代理", "AI Agent"),
    ("AI代理", "AI Agent"),
    ("编码代理", "编程 Agent"),
    ("代理工作流程", "Agent 工作流"),
    ("代理工作流", "Agent 工作流"),
    ("自主代理", "自主 Agent"),
    ("开放重量模型", "开放权重模型"),
    ("开放重量", "开放权重"),
    ("拥抱脸", "Hugging Face"),
    ("开放人工智能", "OpenAI"),
    ("人择公司", "Anthropic"),
    ("人择", "Anthropic"),
    ("人性员工", "Anthropic 员工"),
    ("克劳德代码", "Claude Code"),
    ("克劳德", "Claude"),
    ("双子座", "Gemini"),
    ("格罗克", "Grok"),
    ("米斯特拉尔", "Mistral"),
    ("SWE 替补", "SWE-bench"),
    ("SWE替补", "SWE-bench"),
    ("模型上下文协议", "模型上下文协议（MCP）"),
    ("检索增强生成", "RAG 检索增强生成"),
    ("提示注入", "提示词注入"),
    ("百万代币", "百万 Token"),
    ("输入代币", "输入 Token"),
    ("输出代币", "输出 Token"),
    ("上下文代币", "上下文 Token"),
    ("个代币", "个 Token"),
    ("您的", "你的"),
)

_ANTHROPIC_CONTEXT_FIXES: tuple[tuple[str, str], ...] = (
    ("人类工程师", "Anthropic 工程师"),
    ("人性工程师", "Anthropic 工程师"),
    ("人类员工", "Anthropic 员工"),
    ("人性员工", "Anthropic 员工"),
    ("人类试图", "Anthropic 试图"),
    ("人类发布", "Anthropic 发布"),
    ("人类推出", "Anthropic 推出"),
    ("人类宣布", "Anthropic 宣布"),
    ("人类表示", "Anthropic 表示"),
    ("人类公司", "Anthropic"),
    ("人性公司", "Anthropic"),
)

_CLAUDE_BOOK_WRAP_RE = re.compile(r"《(Claude[^》]{0,28})》")
_VAGUE_PROMPT_RE = re.compile(r"模糊的提示(?!词)")
_DRAFTER_RE = re.compile(r"绘图器(?!（Drafter）)")

TOPIC_TAGS: tuple[str, ...] = (
    "大模型发布",
    "开源权重",
    "AI编程",
    "Agent与MCP",
    "多模态生图视频",
    "算力与芯片",
    "行业与安全",
)

# Each rule maps tag -> (zh_or_phrase_keywords, ascii_boundary_keywords)
TOPIC_TAG_RULES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "大模型发布": (
        (
            "大模型", "语言模型", "推理模型", "基座模型", "旗舰模型", "基础模型",
            "新模型", "模型发布", "模型上线", "上下文窗口", "基准测试", "跑分",
            "评测基准", "前沿论文", "千问", "豆包", "通义", "混元", "百灵",
            "智谱", "文心", "月之暗面", "阶跃星辰",
            "foundation model", "reasoning model", "frontier model", "large language model",
            "context window", "benchmark", "leaderboard", "daily papers",
        ),
        (
            "LLM", "LLMs", "GPT", "Claude", "Opus", "Sonnet", "Haiku",
            "Gemini", "Gemma", "DeepSeek", "Qwen", "GLM", "MiniMax", "Kimi",
            "MiMo", "Grok", "Llama", "Mistral", "Nemotron", "Ling",
        ),
    ),
    "开源权重": (
        (
            "开源", "开放权重", "开源权重", "权重", "微调", "本地部署", "自部署",
            "开源模型", "开源社区", "开源框架", "开源项目", "蒸馏",
            "open source", "open-source", "open-weight", "open weight", "open weights",
            "hugging face", "huggingface", "apache 2", "mit license", "fine-tuning",
            "fine-tune", "checkpoint", "transformers",
        ),
        (
            "GGUF", "LoRA", "QLoRA", "Ollama", "PyTorch", "vLLM", "SGLang", "HF",
        ),
    ),
    "AI编程": (
        (
            "编程", "写代码", "代码生成", "代码补全", "代码审查", "软件工程",
            "编程助手", "代码编辑器", "开发者工具", "重构", "调试", "研发效能",
            "claude code", "github copilot", "code generation", "code review",
            "coding agent", "software engineering", "swe-bench", "vibe coding",
            "pull request", "codebase", "developer tool",
        ),
        (
            "Cursor", "Windsurf", "Copilot", "Codex", "IDE", "Devin", "Cline",
            "Aider", "Trae", "GitHub", "coding", "programming", "compiler",
        ),
    ),
    "Agent与MCP": (
        (
            "智能体", "多智能体", "工作流", "工具调用", "函数调用", "自主执行",
            "浏览器控制", "计算机操作", "具身智能", "人形机器人", "机器人",
            "模型上下文协议", "自主代理",
            "model context protocol", "tool calling", "tool use", "function calling",
            "multi-agent", "computer use", "browser use", "ai agent", "coding agent",
            "autonomous agent", "workflow", "robotics", "embodied",
        ),
        (
            "Agent", "Agents", "Agentic", "MCP", "OpenClaw", "LangChain",
            "LangGraph", "CrewAI", "AutoGen", "Coze", "Dify", "Manus", "n8n",
        ),
    ),
    "多模态生图视频": (
        (
            "多模态", "文生图", "图生图", "文生视频", "图生视频", "生图", "生视频",
            "图像生成", "视频生成", "语音合成", "语音识别", "实时语音", "音频",
            "视觉", "绘画", "世界模型", "可灵", "即梦", "豆包视频",
            "multimodal", "image generation", "video generation", "text-to-image",
            "text-to-video", "diffusion", "stable diffusion", "world model",
            "nano banana", "computer vision",
        ),
        (
            "Sora", "Runway", "Kling", "Seedance", "Vidu", "Midjourney", "Flux",
            "DALL-E", "ComfyUI", "Veo", "Imagen", "Lyria", "Whisper", "TTS",
            "ASR", "DiT", "omni", "vision", "audio", "voice", "speech", "3D",
        ),
    ),
    "算力与芯片": (
        (
            "算力", "芯片", "显卡", "超算", "数据中心", "推理优化", "推理引擎",
            "吞吐", "显存", "训练集群", "英伟达", "摩尔线程", "平头哥", "昇腾",
            "博通", "晶圆", "液冷", "单卡", "草稿模型", "投机解码", "量化",
            "data center", "datacenter", "speculative decoding", "inference engine",
            "tensorrt", "throughput", "quantization",
        ),
        (
            "GPU", "GPUs", "TPU", "TPUs", "NPU", "CUDA", "Triton", "NVIDIA",
            "Blackwell", "Rubin", "Hopper", "AMD", "Intel", "Broadcom", "TSMC",
            "chip", "chips", "silicon", "compute", "inference", "latency",
            "FP8", "FP4", "cluster", "Dynamo", "kernel", "drafter", "hardware",
        ),
    ),
    "行业与安全": (
        (
            "安全", "对齐", "护栏", "防护", "红队", "漏洞", "隐私", "版权",
            "监管", "政策", "法案", "治理", "融资", "估值", "收购", "财报",
            "商业化", "定价", "算账", "预算", "企业级", "路线图", "战略",
            "出口管制", "密码学", "越狱", "提示词注入", "合规",
            "prompt injection", "red team", "token governance", "cybersecurity",
            "cryptography", "antitrust", "copyright", "regulation", "governance",
        ),
        (
            "safety", "alignment", "security", "safeguard", "guardrail",
            "vulnerability", "privacy", "policy", "funding", "valuation",
            "acquisition", "revenue", "pricing", "enterprise", "roadmap",
            "startup", "jailbreak",
        ),
    ),
}

_TOPIC_BOUNDARY_REGEXES: dict[str, re.Pattern[str]] = {
    tag: re.compile(
        r"(?<![A-Za-z0-9])(?:" + "|".join(re.escape(k) for k in boundary_kws) + r")(?![A-Za-z0-9])",
        re.IGNORECASE,
    )
    for tag, (_, boundary_kws) in TOPIC_TAG_RULES.items()
    if boundary_kws
}

_SOURCE_DEFAULT_TAGS: dict[str, tuple[str, ...]] = {
    "OpenAI News": ("大模型发布",),
    "Anthropic News": ("大模型发布",),
    "DeepMind Blog": ("大模型发布",),
    "Google AI Blog": ("大模型发布",),
    "HuggingFace Blog": ("开源权重",),
    "HF Daily Papers": ("大模型发布", "开源权重"),
    "PyTorch Blog": ("开源权重",),
    "NVIDIA Blog": ("算力与芯片",),
    "NVIDIA Developer Blog": ("算力与芯片",),
    "Cloudflare AI Blog": ("算力与芯片",),
    "Meta Engineering ML": ("大模型发布",),
    "GitHub Blog AI": ("AI编程",),
    "AWS ML Blog": ("Agent与MCP",),
    "TechCrunch AI": ("行业与安全",),
    "The Verge AI": ("行业与安全",),
    "VentureBeat AI": ("行业与安全",),
}

_TRACKING_PARAM_PREFIXES = ("utm_", "fbclid", "gclid", "spm", "from", "ref", "source", "mc_", "yclid")
_LATIN_TOKEN_RE = re.compile(r"[a-z0-9]{2,}")
_CJK_RUN_RE = re.compile(r"[\u4e00-\u9fff]+")
_ASCII_WORD_CHAR_RE = re.compile(r"[A-Za-z0-9._-]")


def sh_now() -> datetime:
    """Return current datetime in Asia/Shanghai (UTC+8)."""
    return datetime.now(SH_TZ)


def sh_now_str(fmt: str = "%Y-%m-%d %H:%M:%S") -> str:
    """Return formatted current timestamp in Asia/Shanghai (UTC+8)."""
    return sh_now().strftime(fmt)


def sh_now_iso() -> str:
    """Return ISO-8601 current timestamp in Asia/Shanghai (UTC+8)."""
    return sh_now().isoformat(timespec="seconds")


def configure_utf8_stdout() -> None:
    """Ensure stdout/stderr use UTF-8 with replacement on Windows consoles."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def load_json(path: Path | str, default: Any = _UNSET) -> Any:
    """Read a UTF-8 JSON file, returning ``default`` if missing and provided."""
    file_path = Path(path)
    if not file_path.exists():
        if default is not _UNSET:
            return default
        raise FileNotFoundError(file_path)
    return json.loads(file_path.read_text(encoding="utf-8"))


def save_json(path: Path | str, data: Any, *, indent: int = 2) -> Path:
    """Write ``data`` as formatted UTF-8 JSON, creating parent directories."""
    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, indent=indent) + "\n"
    file_path.write_text(payload, encoding="utf-8")
    return file_path


def zh_ratio(text: Any) -> float:
    """Compute proportion of CJK ideographs among alphabetic characters."""
    value = str(text or "").strip()
    letters = sum(ch.isalpha() or ("\u4e00" <= ch <= "\u9fff") for ch in value)
    zh = sum("\u4e00" <= ch <= "\u9fff" for ch in value)
    return zh / max(letters, 1)


def clean_line(text: Any) -> str:
    """Collapse control characters and whitespace runs into a single line."""
    value = "" if text is None else str(text)
    value = _CONTROL_RE.sub(" ", value)
    return _WHITESPACE_RE.sub(" ", value).strip()


def is_placeholder_summary(text: Any) -> bool:
    """Return True if text is empty or a known RSS placeholder like '点击查看原文>'."""
    cleaned = clean_line(text)
    if not cleaned:
        return True
    if cleaned in PLACEHOLDER_SUMMARIES or cleaned.lower() in {p.lower() for p in PLACEHOLDER_SUMMARIES}:
        return True
    return bool(_PLACEHOLDER_RE.match(cleaned))


def strip_media_boilerplate(text: Any) -> str:
    """Remove HTML tags, media follow footers (#欢迎关注...), HN metadata, and ad lines."""
    value = "" if text is None else str(text)
    if not value:
        return ""
    value = _HTML_TAG_RE.sub("", value)
    value = html.unescape(value)
    value = _FOLLOW_TAIL_RE.sub("", value)
    value = _HN_META_RE.sub("", value)
    for rx in _AD_REGEXES:
        value = rx.sub("", value)
    # Strip trailing standalone placeholder markers appended to snippets
    value = re.sub(r"(?:\s*(?:点击查看原文|查看原文|阅读全文|阅读原文|Read\s*more)\s*[>»→…\.]*)+$", "", value, flags=re.I)
    return clean_line(value)


def clean_summary_text(text: Any) -> str:
    """Clean media boilerplate from a summary and return '' if it is only a placeholder."""
    cleaned = strip_media_boilerplate(text)
    if is_placeholder_summary(cleaned):
        return ""
    return cleaned


def fix_ai_translation_terms(text: Any, source_en: str = "") -> str:
    """Repair common MT mistranslations of AI brands/terms while preserving newlines."""
    out = "" if text is None else str(text)
    if not out:
        return ""

    # Unwrap accidental book-title marks around Claude (e.g. 《Claude Code》 / 《Claude)
    out = _CLAUDE_BOOK_WRAP_RE.sub(r"\1", out)
    out = out.replace("《Claude", "Claude")

    for wrong, right in AI_TERM_FIXES:
        out = out.replace(wrong, right)

    out = _VAGUE_PROMPT_RE.sub("模糊的提示词", out)

    src_low = str(source_en or "").lower()
    if "anthropic" in src_low:
        for wrong, right in _ANTHROPIC_CONTEXT_FIXES:
            out = out.replace(wrong, right)

    if "drafter" in src_low or not src_low:
        out = _DRAFTER_RE.sub("草稿模型（Drafter）", out)

    if "token" in src_low and "crypto" not in src_low and "blockchain" not in src_low:
        out = out.replace("代币", "Token")
        out = out.replace("令牌", "Token")

    # Clean duplicate expansions introduced by repeated passes
    out = out.replace("MCP（模型上下文协议（MCP））", "MCP（模型上下文协议）")
    out = out.replace("MCP (模型上下文协议（MCP）)", "MCP（模型上下文协议）")
    out = out.replace("（MCP）（MCP）", "（MCP）")
    out = out.replace("（Drafter）（Drafter）", "（Drafter）")
    out = out.replace("RAG RAG ", "RAG ")
    out = out.replace("提示词词", "提示词")
    out = out.replace("Token Token", "Token")
    out = out.replace("Anthropic Anthropic", "Anthropic")
    return re.sub(r"[ \t]{2,}", " ", out).strip()


def truncate_sentence_zh(text: Any, limit: int = 120) -> str:
    """Truncate Chinese/bilingual text cleanly at a sentence or clause boundary (never mid-word)."""
    cleaned = clean_line(text)
    if not cleaned or len(cleaned) <= limit:
        return cleaned
    if limit <= 2:
        return cleaned[:limit]

    min_sentence_pos = max(12, min(int(limit * 0.45), limit - 10))

    # 1. Prefer complete sentence boundary within limit (no ellipsis needed)
    sentence_window = cleaned[:limit]
    best_sent_end = -1
    for sep in ("。", "！", "？"):
        idx = sentence_window.rfind(sep)
        if idx >= 0 and idx + 1 >= min_sentence_pos:
            best_sent_end = max(best_sent_end, idx + 1)
    for sep in (". ", "! ", "? "):
        idx = sentence_window.rfind(sep)
        if idx >= 0 and idx + 1 >= min_sentence_pos:
            best_sent_end = max(best_sent_end, idx + 1)
    if best_sent_end > 0:
        return cleaned[:best_sent_end].strip()

    # 2. Prefer clause boundary within limit - 1 so ellipsis fits cleanly
    clause_window = cleaned[: limit - 1]
    best_clause_end = -1
    for sep in ("；", "，", "、", "：", "; ", ", "):
        idx = clause_window.rfind(sep)
        if idx >= min_sentence_pos:
            best_clause_end = max(best_clause_end, idx)
    if best_clause_end > 0:
        piece = cleaned[:best_clause_end].rstrip(_TRAILING_CLAUSE_PUNCT + _DANGLING_OPEN_CHARS)
        if piece:
            return piece + "…"

    # 3. Safe fallback: avoid splitting inside ASCII words or leaving dangling open punctuation
    cut = limit - 1
    min_safe = max(8, int(limit * 0.4))
    if cut < len(cleaned) and _ASCII_WORD_CHAR_RE.match(cleaned[cut - 1]) and _ASCII_WORD_CHAR_RE.match(cleaned[cut]):
        walk = cut - 1
        while walk > min_safe and _ASCII_WORD_CHAR_RE.match(cleaned[walk - 1]):
            walk -= 1
        if walk > min_safe:
            cut = walk
    piece = cleaned[:cut].rstrip(_TRAILING_CLAUSE_PUNCT + _DANGLING_OPEN_CHARS)
    # Also strip an unclosed trailing quote/bracket fragment like '《Claude' -> keep clean prefix
    min_quote_prefix = max(4, int(limit * 0.30))
    for open_ch, close_ch in (("《", "》"), ("「", "」"), ("（", "）"), ("(", ")")):
        last_open = piece.rfind(open_ch)
        if last_open >= min_quote_prefix and close_ch not in piece[last_open:]:
            candidate = piece[:last_open].rstrip(_TRAILING_CLAUSE_PUNCT + _DANGLING_OPEN_CHARS)
            if len(candidate) >= min_quote_prefix:
                piece = candidate
    if not piece:
        piece = cleaned[: limit - 1].rstrip()
    return piece + "…"


def classify_news_tags(item: Mapping[str, Any], max_tags: int = 2) -> list[str]:
    """Deterministically assign up to ``max_tags`` topic tags from TOPIC_TAGS."""
    title_blob = " ".join(
        str(item.get(k) or "") for k in ("title", "title_zh")
    )
    body_blob = " ".join(
        str(item.get(k) or "") for k in ("ai_summary", "summary_zh", "summary")
    )
    excerpt = str(item.get("content_excerpt") or item.get("content_text") or "")[:600]
    detail_blob = f"{body_blob} {excerpt}"
    title_low = title_blob.lower()
    detail_low = detail_blob.lower()

    scores: dict[str, int] = {}
    for idx, tag in enumerate(TOPIC_TAGS):
        phrase_kws, _ = TOPIC_TAG_RULES[tag]
        score = 0
        for kw in phrase_kws:
            kw_low = kw.lower()
            if kw_low in title_low:
                score += 3
            elif kw_low in detail_low:
                score += 1
        rx = _TOPIC_BOUNDARY_REGEXES.get(tag)
        if rx is not None:
            title_hits = len({m.group(0).lower() for m in rx.finditer(title_blob)})
            detail_hits = len({m.group(0).lower() for m in rx.finditer(detail_blob)})
            score += title_hits * 3 + min(detail_hits, 3)
        if score > 0:
            scores[tag] = score

    source = str(item.get("source") or "").strip()
    if source == "HF Daily Papers":
        scores["大模型发布"] = scores.get("大模型发布", 0) + 4
        scores["开源权重"] = scores.get("开源权重", 0) + 3

    if not scores:
        defaults = _SOURCE_DEFAULT_TAGS.get(source, ("大模型发布",))
        return list(defaults[:max_tags])

    tag_order = {tag: i for i, tag in enumerate(TOPIC_TAGS)}
    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], tag_order[kv[0]]))
    return [tag for tag, _ in ranked[:max_tags]]


def canonicalize_url(url: Any) -> str:
    """Normalize a URL for deduplication (strip scheme, www., tracking params, trailing slash)."""
    raw = clean_line(url)
    if not raw:
        return ""
    try:
        parsed = urllib.parse.urlsplit(raw)
    except ValueError:
        return raw.lower().rstrip("/")
    host = parsed.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    path = re.sub(r"/+", "/", parsed.path).rstrip("/")
    kept_params = [
        (k, v)
        for k, v in urllib.parse.parse_qsl(parsed.query, keep_blank_values=False)
        if not any(k.lower().startswith(p) for p in _TRACKING_PARAM_PREFIXES)
    ]
    kept_params.sort()
    query = urllib.parse.urlencode(kept_params)
    return f"{host}{path}" + (f"?{query}" if query else "")


def title_tokens(text: Any) -> set[str]:
    """Extract Latin tokens (>=2 chars) and CJK bigrams for cross-source story deduplication."""
    raw = clean_line(text).lower()
    if not raw:
        return set()
    tokens: set[str] = set(_LATIN_TOKEN_RE.findall(raw))
    for run in _CJK_RUN_RE.findall(raw):
        if len(run) == 1:
            tokens.add(run)
        else:
            for i in range(len(run) - 1):
                tokens.add(run[i : i + 2])
    return tokens


def title_jaccard(a: Any, b: Any) -> float:
    """Compute Jaccard similarity between token sets of two titles/strings."""
    ta = title_tokens(a)
    tb = title_tokens(b)
    if not ta or not tb:
        return 0.0
    inter = len(ta & tb)
    if inter == 0:
        return 0.0
    union = len(ta | tb)
    return inter / max(union, 1)


def build_url(url: str, params: Mapping[str, Any] | None = None) -> str:
    """Append query parameters to ``url`` without duplicating ``?``."""
    if not params:
        return url
    parsed = urllib.parse.urlsplit(url)
    existing = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
    merged = existing + [(str(k), str(v)) for k, v in params.items() if v is not None]
    query = urllib.parse.urlencode(merged)
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, query, parsed.fragment))


def fetch_text(
    url: str,
    *,
    params: Mapping[str, Any] | None = None,
    headers: Mapping[str, str] | None = None,
    timeout: float = 20.0,
    encoding: str | None = None,
) -> str:
    """Perform a GET request using stdlib ``urllib`` and decode the response."""
    full_url = build_url(url, params)
    req_headers: dict[str, str] = {"User-Agent": DEFAULT_USER_AGENT}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(full_url, headers=req_headers, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        charset = encoding or resp.headers.get_content_charset() or "utf-8"
        return raw.decode(charset, errors="replace")


def fetch_json(
    url: str,
    *,
    params: Mapping[str, Any] | None = None,
    headers: Mapping[str, str] | None = None,
    timeout: float = 20.0,
) -> Any:
    """Perform a GET request using stdlib ``urllib`` and parse JSON."""
    req_headers: dict[str, str] = {"Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    text = fetch_text(url, params=params, headers=req_headers, timeout=timeout)
    return json.loads(text)
