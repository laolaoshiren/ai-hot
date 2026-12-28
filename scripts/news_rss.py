#!/usr/bin/env python3
"""RSS 新闻采集器 v5 - 高信噪比官方实验室/主流 AI 源 + RSS 全文捕获 + 严格过滤 + 阶段一去重 + 零404归档"""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

try:
    from scripts.common import (
        AD_PATTERNS,
        SH_TZ,
        canonicalize_url,
        classify_news_tags,
        clean_line,
        clean_summary_text,
        configure_utf8_stdout,
        is_placeholder_summary,
        strip_media_boilerplate,
        title_jaccard,
        truncate_sentence_zh,
    )
    from scripts.news_archive import archive_items
except ModuleNotFoundError:
    from common import (
        AD_PATTERNS,
        SH_TZ,
        canonicalize_url,
        classify_news_tags,
        clean_line,
        clean_summary_text,
        configure_utf8_stdout,
        is_placeholder_summary,
        strip_media_boilerplate,
        title_jaccard,
        truncate_sentence_zh,
    )
    from news_archive import archive_items

try:
    import feedparser
except ImportError:
    feedparser = None

try:
    import requests
except ImportError:
    requests = None

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")

# 滚动保留最近 30 天的新闻，防止 news.json 与仓库体积无限膨胀
NEWS_RETENTION_DAYS = 30
NEWS_MAX_ITEMS = 600
NEWS_MIN_FALLBACK = 30
RSS_FULLTEXT_MIN_CHARS = 400
RSS_FULLTEXT_MAX_CHARS = 20000
INGEST_DEDUPE_DAYS = 7
INGEST_JACCARD_THRESHOLD = 0.50

FETCH_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "application/rss+xml, application/xml, application/atom+xml, text/xml;q=0.9, */*;q=0.8",
}

# 已淘汰的低信噪比 / 反爬 / 社区灌水源（存在历史记录时先归档再移出活跃窗口，保证零 404）
RETIRED_NOISY_SOURCES = frozenset({
    "Hacker News AI",
    "Hacker News",
    "V2EX",
    "Lobsters AI",
    "少数派",
    "Ars Technica AI",
    "r/LocalLLaMA",
    "r/MachineLearning",
    "r/artificial",
})

# 经 2026-12-29 实测验证的高信噪比中英文 AI RSS 源
RSS_SOURCES = [
    # Tier 1A: 官方 AI 实验室与基础设施工程博客 (Priority 1)
    {"name": "OpenAI News", "url": "https://openai.com/news/rss.xml", "lang": "en", "priority": 1, "ai_only": True, "official_ai": True},
    {"name": "Anthropic News", "url": "https://raw.githubusercontent.com/Olshansk/rss-feeds/main/feeds/feed_anthropic_news.xml", "lang": "en", "priority": 1, "ai_only": True, "official_ai": True},
    {"name": "DeepMind Blog", "url": "https://deepmind.google/blog/rss.xml", "lang": "en", "priority": 1, "ai_only": True, "official_ai": True},
    {"name": "HuggingFace Blog", "url": "https://huggingface.co/blog/feed.xml", "lang": "en", "priority": 1, "ai_only": True, "official_ai": True},
    {"name": "Google AI Blog", "url": "https://blog.google/technology/ai/rss/", "lang": "en", "priority": 1, "ai_only": True},
    {"name": "NVIDIA Blog", "url": "https://blogs.nvidia.com/blog/category/generative-ai/feed/", "lang": "en", "priority": 1, "ai_only": True},
    {"name": "NVIDIA Developer Blog", "url": "https://developer.nvidia.com/blog/feed/", "lang": "en", "priority": 1, "ai_only": False},
    {"name": "PyTorch Blog", "url": "https://pytorch.org/blog/feed.xml", "lang": "en", "priority": 1, "ai_only": False},
    {"name": "Cloudflare AI Blog", "url": "https://blog.cloudflare.com/tag/ai/rss/", "lang": "en", "priority": 1, "ai_only": True},
    {"name": "Meta Engineering ML", "url": "https://engineering.fb.com/category/ml-applications/feed/", "lang": "en", "priority": 1, "ai_only": False},

    # Tier 1B: 中文高信噪比 AI 科技媒体 (Priority 1)
    {"name": "量子位", "url": "https://www.qbitai.com/feed", "lang": "zh", "priority": 1, "ai_only": True},
    {"name": "雷锋网", "url": "https://www.leiphone.com/feed", "lang": "zh", "priority": 1, "ai_only": False, "skip_extract": True},
    {"name": "InfoQ AI", "url": "https://www.infoq.cn/feed", "lang": "zh", "priority": 1, "ai_only": False},

    # Tier 1B: 国际一线 AI 媒体 (Priority 1)
    {"name": "The Decoder", "url": "https://the-decoder.com/feed/", "lang": "en", "priority": 1, "ai_only": True},
    {"name": "MarkTechPost", "url": "https://www.marktechpost.com/feed/", "lang": "en", "priority": 1, "ai_only": True},
    {"name": "TechCrunch AI", "url": "https://techcrunch.com/category/artificial-intelligence/feed/", "lang": "en", "priority": 1, "ai_only": True},
    {"name": "VentureBeat AI", "url": "https://venturebeat.com/feed/", "lang": "en", "priority": 1, "ai_only": True},

    # Tier 2: 深度技术博客与补充快讯 (Priority 2)
    {"name": "爱范儿", "url": "https://www.ifanr.com/feed", "lang": "zh", "priority": 2, "ai_only": False},
    {"name": "IT之家", "url": "https://www.ithome.com/rss/", "lang": "zh", "priority": 2, "ai_only": False, "max_per_run": 4},
    {"name": "开源中国", "url": "https://www.oschina.net/news/rss", "lang": "zh", "priority": 2, "ai_only": False, "max_per_run": 4, "skip_extract": True},
    {"name": "MIT Tech Review", "url": "https://www.technologyreview.com/topic/artificial-intelligence/feed", "lang": "en", "priority": 2, "ai_only": True},
    {"name": "The Verge AI", "url": "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml", "lang": "en", "priority": 2, "ai_only": True},
    {"name": "Simon Willison", "url": "https://simonwillison.net/atom/entries/", "lang": "en", "priority": 2, "ai_only": False},
    {"name": "GitHub Blog AI", "url": "https://github.blog/ai-and-ml/feed/", "lang": "en", "priority": 2, "ai_only": False},
    {"name": "AWS ML Blog", "url": "https://aws.amazon.com/blogs/machine-learning/feed/", "lang": "en", "priority": 2, "ai_only": False, "max_per_run": 3},
]

# 非 AI / 广告 / 灰产 / 诉讼八卦关键词黑名单
NON_AI_KEYWORDS = [
    "护发", "美妆", "护肤", "彩妆", "美容", "美甲", "美发",
    "汽车大灯", "车灯", "轮胎", "发动机", "变速箱",
    "美食", "菜谱", "烹饪", "餐厅", "外卖",
    "旅游", "酒店", "机票", "签证", "景点",
    "游戏攻略", "游戏评测", "手游", "网游", "电竞", "喜加一", "Epic 喜加一", "Steam 史低",
    "健康养生", "药品", "保健品", "中医",
    "房产", "装修", "家具", "家电",
    "股票", "基金", "理财", "保险",
    "体育", "足球", "篮球", "网球", "奥运",
    "娱乐", "明星", "八卦", "综艺", "电影票房",
    "时尚", "服装", "穿搭", "潮流",
    "感染", "肠胃", "胃肠", "蛋白质", "肿瘤", "癌症", "细胞治疗", "疫苗",
    "流感病毒", "室内空气", "昆虫的生活", "约会", "Tinder", "Airbnb", "诗歌相机", "Poetry Camera",
    "鞋公司", "Allbirds", "OkCupid",
    # 财经/纯股价新闻
    "A股", "B股", "港股", "美股", "股市", "涨跌", "涨幅", "跌幅",
    "沪指", "深成指", "创业板指", "三大指数", "集体收涨", "集体收跌",
    "中国移动", "中国联通", "中国电信", "工商银行", "建设银行",
    "兖矿能源", "岳阳兴长", "英维克", "寒武纪", "翠微股份",
    # 纯汽车营销 / 预售 PR
    "理想汽车", "蔚来", "小鹏", "比亚迪", "华为汽车",
    "问界", "极氪", "岚图", "零跑", "哪吒", "开启预订",
    # 灰产中转站 / 软文促销 / 会务推广 / 低质段子
    "中转站", "新人免费领", "无审查模型", "无道德", "破甲", "首充", "返利",
    "早鸟票", "大会报名", "立即报名", "大会成功举办", "节点增长大会",
    "派早报", "马桶", "无限玩", "100积分",
    "Tell HN", "Ask HN", "Show HN",
    # 泛政治 / 诉讼 / 占星 / 稀土 / 圣诞歌等非技术杂讯
    "自杀", "诉讼", "起诉", "占星", "稀土",
    "suicide", "lawsuit", "sued", "border deaths", "surveillance",
    "astrology", "Christmas carols", "rare earth", "rare-earth",
    "dating app", "dating apps", "Dune director",
]

NOISE_TITLE_PATTERNS = (
    re.compile(r"^\[.*(?:福利|推广|广告|特惠).*\]"),
    re.compile(r"^(?:Tell|Ask|Show)\s+HN\s*:", re.I),
    re.compile(r"^Quoting\s+", re.I),
    re.compile(r"(?:SUV|轿车|电动车|新车).*(?:开启预订|预售|正式上市)", re.I),
    re.compile(r"(?:免费领\s*[￥¥$]?\d+|积分一条|无限玩|\b0?\.\d+\s*折\b)"),
    re.compile(r"(?:大会|峰会|论坛).*(?:成功举办|圆满落幕|早鸟票|立即报名)"),
    re.compile(r"马桶"),
)

AI_KEYWORDS_ZH = [
    "人工智能", "大模型", "语言模型", "多模态", "推理模型", "开源模型", "基座模型",
    "开源权重", "开放权重", "深度学习", "机器学习", "神经网络", "自然语言", "计算机视觉",
    "强化学习", "微调", "蒸馏", "草稿模型", "投机解码", "词元",
    "生成式", "智能体", "扩散模型", "文生图", "文生视频", "语音合成", "语音识别",
    "通义", "千问", "文心", "豆包", "可灵", "即梦", "智谱", "百川", "零一万物", "阶跃星辰", "混元", "百灵",
    "具身智能", "人形机器人", "自动驾驶", "算力", "英伟达", "AI芯片", "芯片出口",
    "模型路由", "推理引擎", "基准测试", "代码生成", "编程助手",
    "AI编程", "AI工具", "AI助手", "AI应用", "AI搜索", "AI视频", "AI绘画",
    "微软 AI", "百度 AI", "阿里 AI", "腾讯 AI", "字节 AI", "华为 AI", "科大讯飞", "商汤",
]

# 英文关键词分两类：短缩写必须按词边界匹配，避免 "AI" 误命中 "air"/"daily"/"email"/"train"
AI_ASCII_BOUNDARY_KEYWORDS = [
    "AI", "LLM", "LLMs", "MLLM", "VLM", "GPT", "AIGC", "AGI", "NLP", "GPU", "GPUs", "TPU",
    "TTS", "ASR", "RLHF", "RAG", "MCP", "DiT", "MoE", "LoRA", "VAE", "vLLM", "SGLang", "GGUF",
    "Grok", "Kimi", "Qwen", "GLM", "MiMo", "Sora", "Kling", "Seedance", "Flux", "LFM", "Lyria",
    "Gemma", "Nemotron", "Opus", "Sonnet", "Haiku", "Agent", "Agents", "Agentic",
    "SWE-bench", "CUDA", "TensorRT", "PyTorch", "Triton", "Blackwell", "Rubin", "FP4", "FP8",
    "Dynamo", "Copilot",
]

AI_KEYWORDS_EN = [
    "artificial intelligence", "machine learning", "deep learning", "neural network",
    "large language model", "foundation model", "reasoning model", "multimodal",
    "ChatGPT", "Claude", "Gemini", "Llama", "DeepSeek", "MiniMax", "Mistral", "Ling-",
    "OpenAI", "Anthropic", "DeepMind", "Google AI", "Meta AI", "Microsoft AI", "Hugging Face", "HuggingFace",
    "NVIDIA", "Transformer", "diffusion model", "generative AI", "AI agent", "coding agent",
    "Claude Code", "Cursor", "Windsurf", "GitHub Copilot", "Codex", "Ollama", "OpenClaw",
    "Stable Diffusion", "Midjourney", "DALL-E", "Runway", "Seedance", "Whisper", "Nano Banana",
    "fine-tuning", "inference", "inference engine", "context window", "benchmark",
    "open-weight", "open weights", "speculative decoding", "model context protocol", "AI Gateway",
]

_BOUNDARY_REGEX = re.compile(
    r"(?<![A-Za-z0-9])(?:" + "|".join(re.escape(k) for k in AI_ASCII_BOUNDARY_KEYWORDS) + r")(?![A-Za-z0-9])",
    re.IGNORECASE,
)

_BLOCK_BREAK_RE = re.compile(r"</(?:p|div|li|h[1-6]|blockquote|pre|tr|section|article)>|<br\s*/?>", re.I)
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_AD_LINE_REGEXES = tuple(re.compile(pat, re.I) for pat in AD_PATTERNS)
_ZH_BOILERPLATE_PARA_RE = re.compile(
    r"^(?:作者\s*[|｜:：]|编辑\s*[|｜:：]|整理\s*[|｜:：]|来源\s*[|｜:：]|编者按|导语\s*[:：]?|"
    r"图片(?:来源|来自)|题图(?:来源|来自)|本文(?:来自|转自|授权)|点击(?:上方|下方|查看)|"
    r"关注.*公众号|#欢迎关注|雷峰网\s*原创|InfoQ\s*写作平台)",
    re.I,
)

LAST_FEED_HEALTH: dict[str, Any] = {}


def _matches_ai_keywords(text: str) -> bool:
    if not text:
        return False
    if _BOUNDARY_REGEX.search(text):
        return True
    upper = text.upper()
    for kw in AI_KEYWORDS_ZH:
        if kw.upper() in upper:
            return True
    for kw in AI_KEYWORDS_EN:
        if kw.upper() in upper:
            return True
    return False


def is_ai_related(title, summary, source_config):
    """检查新闻是否与 AI 相关（短英文缩写使用词边界，严格过滤广告/灰产/诉讼/杂讯）。"""
    title_str = str(title or "")
    summary_str = str(summary or "")
    combined = f"{title_str} {summary_str}"
    upper = combined.upper()

    # 0. 已淘汰社区噪音源直接拒收
    if source_config.get("name") in RETIRED_NOISY_SOURCES:
        return False

    # 1. 标题噪音正则 + 黑名单优先，任何来源都先过滤明显无关或营销内容
    for pat in NOISE_TITLE_PATTERNS:
        if pat.search(title_str):
            return False
    for keyword in NON_AI_KEYWORDS:
        if keyword.upper() in upper:
            return False

    # 2. 官方 AI 实验室博客与前沿论文默认高度相关（仍受上方黑名单约束）
    official_ai_sources = {"OpenAI News", "Anthropic News", "DeepMind Blog", "HuggingFace Blog", "HF Daily Papers"}
    if source_config.get("official_ai") or source_config.get("name") in official_ai_sources:
        return True

    # 3. AI 专用源：标题或摘要命中精确 AI 关键词即可
    if source_config.get("ai_only", False):
        return _matches_ai_keywords(combined)

    # 4. 综合科技源：要求标题命中或摘要多处命中，减少无关杂讯
    if _matches_ai_keywords(title_str):
        return True
    return len(_BOUNDARY_REGEX.findall(summary_str)) >= 2 or any(
        kw.upper() in summary_str.upper() for kw in AI_KEYWORDS_ZH + AI_KEYWORDS_EN
    )


def html_to_plain_paragraphs(raw_html: str) -> str:
    """将 RSS 富文本 HTML 转为保留段落换行的纯净正文（自动剥离广告与 #欢迎关注 尾注）。"""
    if not raw_html:
        return ""
    text = str(raw_html)
    text = re.sub(r"<(?:script|style)[^>]*>.*?</(?:script|style)>", " ", text, flags=re.I | re.S)
    text = _BLOCK_BREAK_RE.sub("\n", text)
    text = _HTML_TAG_RE.sub("", text)
    text = html.unescape(text)
    text = re.sub(r"#欢迎关注.*$", "", text, flags=re.S)

    paras: list[str] = []
    for raw_line in text.splitlines():
        line = clean_line(raw_line)
        if not line:
            continue
        if any(rx.search(line) for rx in _AD_LINE_REGEXES):
            continue
        if is_placeholder_summary(line):
            continue
        paras.append(line)
    return "\n\n".join(paras).strip()


def extract_rss_full_text(entry: Any) -> str:
    """在 [:320] 截断前优先提取 RSS 内嵌完整正文（content:encoded / content / description / summary）。"""
    candidates: list[str] = []
    content_list = entry.get("content") if hasattr(entry, "get") else getattr(entry, "content", None)
    if isinstance(content_list, list):
        for block in content_list:
            if isinstance(block, dict):
                val = block.get("value") or ""
            else:
                val = getattr(block, "value", "") or ""
            if val:
                candidates.append(str(val))
    for field in ("summary", "description"):
        val = entry.get(field) if hasattr(entry, "get") else getattr(entry, field, "")
        if val:
            candidates.append(str(val))

    best = ""
    for raw in candidates:
        plain = html_to_plain_paragraphs(raw)
        if len(plain) > len(best):
            best = plain
    if len(best) >= RSS_FULLTEXT_MIN_CHARS and not is_placeholder_summary(best):
        return best[:RSS_FULLTEXT_MAX_CHARS].strip()
    return ""


def derive_zh_ai_summary(summary: str, content_text: str = "", title: str = "", limit: int = 135) -> str:
    """为中文文章自动生成干净、句子完整的中文摘要（100–140 字），绝不写入占位符或关注尾注。"""
    cleaned_summary = clean_summary_text(summary)
    cleaned_title = clean_line(title)
    if cleaned_summary and len(cleaned_summary) >= 24 and cleaned_summary != cleaned_title:
        return truncate_sentence_zh(cleaned_summary, limit)

    if content_text:
        picked_parts: list[str] = []
        total_len = 0
        for raw_para in str(content_text).splitlines():
            para = clean_summary_text(raw_para)
            if not para or len(para) < 18:
                continue
            if para == cleaned_title:
                continue
            if _ZH_BOILERPLATE_PARA_RE.match(para):
                continue
            picked_parts.append(para)
            total_len += len(para)
            if total_len >= 100:
                break
        if picked_parts:
            return truncate_sentence_zh(" ".join(picked_parts), limit)

    if cleaned_summary and len(cleaned_summary) >= 12:
        return truncate_sentence_zh(cleaned_summary, limit)
    return ""


def strip_html(text):
    """去除 HTML 标签及媒体尾部关注引流文案，保留干净纯文本（最多 320 字）。"""
    if not text:
        return ""
    cleaned = strip_media_boilerplate(text)
    if is_placeholder_summary(cleaned):
        return ""
    return truncate_sentence_zh(cleaned, 320)


def parse_news_datetime(value):
    """尽量把新闻中的 published / collected_at 解析为 UTC aware datetime。"""
    if not value:
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value, tz=timezone.utc)
        except Exception:
            return None
    text = str(value).strip()
    if not text:
        return None
    if text.isdigit():
        try:
            return datetime.fromtimestamp(int(text), tz=timezone.utc)
        except Exception:
            return None
    normalized = text.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text[: len(fmt)], fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def strip_fake_rewrite(item):
    """还原旧版模板洗稿留下的夸张前缀（重磅！/突发：/据悉，等）。"""
    if item.get("rewritten"):
        if item.get("title_original"):
            item["title"] = item["title_original"]
        if item.get("summary_original"):
            item["summary"] = item["summary_original"]
        for key in ("rewritten", "rewritten_at", "title_original", "summary_original"):
            item.pop(key, None)
    return item


def _item_dedupe_rank(item: dict[str, Any]) -> tuple[int, int, int, int, str]:
    """去重冲突时的保留优先级：priority 越小越好 > 正文越长越好 > 中文摘要完整 > 已有中文标题 > 更新时间。"""
    prio = int(item.get("priority") or 3)
    body_len = len(str(item.get("content_text") or ""))
    has_ai_summary = 1 if clean_summary_text(item.get("ai_summary") or "") else 0
    has_title_zh = 1 if clean_line(item.get("title_zh") or "") else 0
    pub = str(item.get("published") or "")
    return (-prio, body_len, has_ai_summary, has_title_zh, pub)


def dedupe_news_items(
    items: list[dict[str, Any]],
    *,
    window_days: int = INGEST_DEDUPE_DAYS,
    jaccard_threshold: float = INGEST_JACCARD_THRESHOLD,
) -> tuple[list[dict[str, Any]], int]:
    """阶段一入库去重：规范 URL 去重 + 7 天滚动窗口内标题词元 Jaccard >= 0.50 去重。"""
    # 优先排序：高优先级 + 长正文条目先入槽，保证冲突时稳定保留质量更高者
    ordered = sorted(items, key=_item_dedupe_rank, reverse=True)
    kept: list[dict[str, Any]] = []
    kept_meta: list[tuple[str, str, str, datetime | None]] = []
    seen_ids: set[str] = set()
    seen_urls: set[str] = set()
    dropped = 0

    for item in ordered:
        iid = str(item.get("id") or "").strip()
        if not iid or iid in seen_ids:
            dropped += 1
            continue
        canon_url = canonicalize_url(item.get("url") or "")
        if canon_url and canon_url in seen_urls:
            dropped += 1
            continue

        t_en = clean_line(item.get("title") or "")
        t_zh = clean_line(item.get("title_zh") or "")
        dt = parse_news_datetime(item.get("published")) or parse_news_datetime(item.get("collected_at"))

        is_dup = False
        for _, other_en, other_zh, other_dt in kept_meta:
            if dt is not None and other_dt is not None:
                if abs((dt - other_dt).total_seconds()) > window_days * 86400:
                    continue
            sim = max(
                title_jaccard(t_en, other_en) if (t_en and other_en) else 0.0,
                title_jaccard(t_zh, other_zh) if (t_zh and other_zh) else 0.0,
                title_jaccard(f"{t_en} {t_zh}", f"{other_en} {other_zh}"),
            )
            if sim >= jaccard_threshold:
                is_dup = True
                break

        if is_dup:
            dropped += 1
            continue

        seen_ids.add(iid)
        if canon_url:
            seen_urls.add(canon_url)
        kept.append(item)
        kept_meta.append((canon_url, t_en, t_zh, dt))

    kept.sort(key=lambda x: str(x.get("published") or x.get("collected_at") or ""), reverse=True)
    return kept, dropped


def prune_old_news(
    items,
    retention_days=NEWS_RETENTION_DAYS,
    max_items=NEWS_MAX_ITEMS,
    min_fallback=NEWS_MIN_FALLBACK,
    now=None,
    *,
    archive_dropped=False,
    archive_dir=None,
):
    """按时间窗口裁剪旧新闻，保留最近 retention_days 天，同时防止源故障时页面变空。

    当 archive_dropped=True 或显式传入 archive_dir 时，先将待淘汰条目归档至月度 JSONL
    （data/news_archive/<YYYY-MM>.jsonl），确保旧 URL 永不 404。
    """
    now_utc = now or datetime.now(timezone.utc)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    cutoff = now_utc - timedelta(days=retention_days)

    cleaned = [strip_fake_rewrite(dict(item)) for item in items]
    cleaned.sort(key=lambda x: str(x.get("published") or x.get("collected_at") or ""), reverse=True)

    kept = []
    for item in cleaned:
        dt = parse_news_datetime(item.get("published")) or parse_news_datetime(item.get("collected_at"))
        if dt is None or dt >= cutoff:
            kept.append(item)

    if len(kept) < min_fallback:
        seen = {x.get("id") for x in kept}
        for item in cleaned:
            if item.get("id") not in seen:
                kept.append(item)
                seen.add(item.get("id"))
            if len(kept) >= min_fallback:
                break

    if max_items and len(kept) > max_items:
        kept = kept[:max_items]

    if archive_dropped or archive_dir is not None:
        kept_ids = {x.get("id") for x in kept if x.get("id")}
        dropped = [item for item in cleaned if item.get("id") and item.get("id") not in kept_ids]
        if dropped:
            archived_count = archive_items(dropped, archive_dir=archive_dir)
            if archived_count > 0:
                print(f"  📦 永久归档 {archived_count} 条退出滚动窗口的历史新闻")

    return kept


def _create_http_session():
    global requests
    if requests is None:
        import requests as _requests
        requests = _requests
    session = requests.Session()
    session.headers.update(FETCH_HEADERS)
    return session


def fetch_feed(url, timeout=(5, 12), session=None, retries: int = 1):
    """使用 requests.Session + 分段超时 (5s 连接 / 12s 读取) + 5xx/连接异常单次重试拉取 RSS。"""
    global feedparser, requests
    if feedparser is None:
        import feedparser as _feedparser
        feedparser = _feedparser
    if requests is None:
        import requests as _requests
        requests = _requests

    client = session or _create_http_session()
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            resp = client.get(url, headers=FETCH_HEADERS, timeout=timeout, allow_redirects=True)
            if resp.status_code >= 500 and attempt < retries:
                time.sleep(0.8)
                continue
            resp.raise_for_status()
            return feedparser.parse(resp.content)
        except Exception as exc:
            last_exc = exc
            is_retryable = isinstance(exc, (requests.exceptions.ConnectionError, requests.exceptions.Timeout))
            if attempt < retries and is_retryable:
                time.sleep(0.8)
                continue
            raise
    if last_exc is not None:
        raise last_exc
    return feedparser.parse(b"")


def sanitize_news_item_fields(item: dict[str, Any], source_conf: dict[str, Any]) -> dict[str, Any]:
    """统一清洗单条新闻的标题、摘要、ai_summary 与 priority/skip_extract 元数据。"""
    title = clean_line(strip_media_boilerplate(item.get("title", "")))
    summary = strip_html(item.get("summary", ""))
    item["title"] = title
    item["summary"] = summary

    if "priority" in source_conf:
        item["priority"] = source_conf["priority"]
    if source_conf.get("skip_extract"):
        item["skip_extract"] = True

    if item.get("content_text"):
        cleaned_body = html_to_plain_paragraphs(item["content_text"]) if "<" in str(item["content_text"]) else strip_media_boilerplate_multiline(item["content_text"])
        if cleaned_body:
            item["content_text"] = cleaned_body
            item["content_chars"] = len(cleaned_body)

    if (item.get("lang") or "").lower() == "zh":
        if not clean_line(item.get("title_zh") or ""):
            item["title_zh"] = title
        existing_ai = clean_summary_text(item.get("ai_summary") or "")
        if existing_ai:
            item["ai_summary"] = truncate_sentence_zh(existing_ai, 135)
        else:
            derived = derive_zh_ai_summary(summary, item.get("content_text") or "", title)
            if derived:
                item["ai_summary"] = derived
            else:
                item.pop("ai_summary", None)
    else:
        # 英文条目也清理任何混入的占位符或 #欢迎关注 尾注
        for field in ("ai_summary", "summary_zh"):
            val = item.get(field)
            if isinstance(val, str) and (is_placeholder_summary(val) or "#欢迎关注" in val):
                cleaned_val = clean_summary_text(val)
                if cleaned_val:
                    item[field] = truncate_sentence_zh(cleaned_val, 135)
                else:
                    item.pop(field, None)

    item["tags"] = classify_news_tags(item, max_tags=2)
    return item


def strip_media_boilerplate_multiline(text: Any) -> str:
    """保留段落换行的多行正文清洗，剥离 #欢迎关注 与广告行。"""
    raw = str(text or "")
    raw = re.sub(r"#欢迎关注.*$", "", raw, flags=re.S)
    lines: list[str] = []
    for line in raw.splitlines():
        cleaned = clean_line(line)
        if not cleaned:
            continue
        if any(rx.search(cleaned) for rx in _AD_LINE_REGEXES):
            continue
        if is_placeholder_summary(cleaned):
            continue
        lines.append(cleaned)
    return "\n".join(lines).strip()


def collect_rss_news():
    global LAST_FEED_HEALTH
    all_news = []
    filtered_count = 0
    active_sources = 0
    failed_sources = 0
    fulltext_captured = 0
    per_source_health: dict[str, dict[str, Any]] = {}
    now_utc = datetime.now(timezone.utc)
    ingest_cutoff = now_utc - timedelta(days=NEWS_RETENTION_DAYS)
    session = _create_http_session()

    for source in RSS_SOURCES:
        sname = source["name"]
        max_per_run = int(source.get("max_per_run") or 30)
        try:
            feed = fetch_feed(source["url"], session=session)
            count = 0
            for entry in feed.entries[:30]:
                if count >= max_per_run:
                    break
                published = None
                if hasattr(entry, "published_parsed") and entry.published_parsed:
                    published = datetime(*entry.published_parsed[:6], tzinfo=timezone.utc)
                elif hasattr(entry, "updated_parsed") and entry.updated_parsed:
                    published = datetime(*entry.updated_parsed[:6], tzinfo=timezone.utc)

                if published and published < ingest_cutoff:
                    continue

                title = clean_line(strip_media_boilerplate(entry.get("title", "")))
                link = (entry.get("link") or "").strip()
                if not title or not link:
                    continue

                # 先在截断前捕获 RSS 完整正文，再生成干净短摘要
                rss_full_text = extract_rss_full_text(entry)
                raw_summary = entry.get("summary", "") or entry.get("description", "")
                summary = strip_html(raw_summary)
                if not summary and rss_full_text:
                    summary = truncate_sentence_zh(rss_full_text.splitlines()[0], 280)

                filter_blob = summary or rss_full_text[:600]
                if not is_ai_related(title, filter_blob, source):
                    filtered_count += 1
                    continue

                news_id = hashlib.md5(link.encode("utf-8")).hexdigest()[:12]
                item: dict[str, Any] = {
                    "id": news_id,
                    "title": title,
                    "url": link,
                    "source": sname,
                    "lang": source["lang"],
                    "priority": source["priority"],
                    "published": published.replace(tzinfo=None).isoformat() if published else datetime.now(SH_TZ).replace(tzinfo=None).isoformat(),
                    "summary": summary,
                    "collected_at": datetime.now(SH_TZ).replace(tzinfo=None).isoformat(),
                }
                if source.get("skip_extract"):
                    item["skip_extract"] = True
                if rss_full_text:
                    item["content_text"] = rss_full_text
                    item["content_source"] = "rss"
                    item["content_chars"] = len(rss_full_text)
                    fulltext_captured += 1

                sanitize_news_item_fields(item, source)
                all_news.append(item)
                count += 1

            if count > 0:
                active_sources += 1
            per_source_health[sname] = {"status": "ok", "count": count}
            print(f"  ✓ {sname}: {count} 条 AI 新闻")
        except Exception as e:
            failed_sources += 1
            per_source_health[sname] = {"status": "error", "error": str(e)[:120]}
            print(f"  ⚠️ {sname} 失败: {e}")

    LAST_FEED_HEALTH = {
        "total_sources": len(RSS_SOURCES),
        "active_sources": active_sources,
        "failed_sources": failed_sources,
        "fulltext_captured": fulltext_captured,
        "sources": per_source_health,
    }

    if filtered_count > 0:
        print(f"  🔍 过滤掉 {filtered_count} 条非 AI / 营销噪音新闻")
    if fulltext_captured > 0:
        print(f"  📄 RSS 直采全文 {fulltext_captured} 篇（零额外 HTTP 请求）")

    existing = []
    news_path = os.path.join(DATA_DIR, "news.json")
    if os.path.exists(news_path):
        with open(news_path, "r", encoding="utf-8") as f:
            existing = json.load(f)

    existing_by_id = {n["id"]: n for n in existing if isinstance(n, dict) and n.get("id")}
    # 若新采集到 RSS 内嵌全文而旧条目缺正文，回填进已有条目
    fresh_new_items = []
    for n in all_news:
        nid = n["id"]
        if nid in existing_by_id:
            old = existing_by_id[nid]
            if n.get("content_text") and len(str(old.get("content_text") or "")) < RSS_FULLTEXT_MIN_CHARS:
                old["content_text"] = n["content_text"]
                old["content_source"] = n.get("content_source", "rss")
                old["content_chars"] = len(n["content_text"])
                old.pop("extract_error", None)
                old.pop("extract_retry_after", None)
        else:
            fresh_new_items.append(n)

    source_map = {s["name"]: s for s in RSS_SOURCES}
    source_map["HF Daily Papers"] = {"name": "HF Daily Papers", "lang": "en", "priority": 1, "ai_only": True}

    combined = []
    seen_ids = set()
    recleaned_count = 0
    retired_purged_count = 0

    for raw_item in existing + fresh_new_items:
        item = strip_fake_rewrite(dict(raw_item))
        item_id = item.get("id")
        if not item_id or item_id in seen_ids:
            continue
        src_name = str(item.get("source") or "")
        if src_name in RETIRED_NOISY_SOURCES:
            retired_purged_count += 1
            continue
        source_conf = source_map.get(src_name, {"name": src_name, "ai_only": False, "priority": int(item.get("priority") or 2)})
        sanitize_news_item_fields(item, source_conf)
        filter_blob = item.get("summary") or item.get("ai_summary") or str(item.get("content_text") or "")[:600]
        if not is_ai_related(item.get("title", ""), filter_blob, source_conf):
            recleaned_count += 1
            continue
        combined.append(item)
        seen_ids.add(item_id)

    combined, deduped_count = dedupe_news_items(combined)

    archive_dir = Path(DATA_DIR) / "news_archive"
    before_prune = len(combined)
    combined = prune_old_news(
        combined,
        archive_dropped=True,
        archive_dir=archive_dir,
    )
    pruned_count = before_prune - len(combined)

    # 零 404 核心保证：所有曾存在于 data/news.json 但因淘汰源/过滤/去重移出的条目必须先归档！
    kept_ids = {x.get("id") for x in combined if x.get("id")}
    removed_existing = [item for item in existing if isinstance(item, dict) and item.get("id") and item["id"] not in kept_ids]
    if removed_existing:
        archived_removed = archive_items(removed_existing, archive_dir=archive_dir)
        if archived_removed > 0:
            print(f"  📦 零 404 永久归档 {archived_removed} 条被清理/去重/淘汰的历史活跃新闻")

    if retired_purged_count > 0:
        print(f"  🧹 移出并归档 {retired_purged_count} 条已淘汰低信噪比社区源新闻")
    if recleaned_count > 0:
        print(f"  🧹 依据严格过滤规则移出 {recleaned_count} 条非 AI / 广告噪音新闻")
    if deduped_count > 0:
        print(f"  🧬 阶段一去重合并 {deduped_count} 条重复新闻")
    if pruned_count > 0:
        print(f"  ✂️ 滚动清理 {pruned_count} 条超过 {NEWS_RETENTION_DAYS} 天的旧新闻")

    with open(news_path, "w", encoding="utf-8") as f:
        json.dump(combined, f, ensure_ascii=False, indent=2)

    return (
        f"{len(fresh_new_items)} 条新新闻，活跃源 {active_sources}/{len(RSS_SOURCES)}"
        f"（失败 {failed_sources}，RSS全文 {fulltext_captured}，总计 {len(combined)}）"
    )


if __name__ == "__main__":
    configure_utf8_stdout()
    print(collect_rss_news())
