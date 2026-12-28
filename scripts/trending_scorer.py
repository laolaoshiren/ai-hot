#!/usr/bin/env python3
"""
热度评分 v7 - 首页今日热点只保留高质量 AI 新闻：
奖励 Tier-1A 官方 AI 实验室 + Tier-1B 主流 AI 媒体，阶段二 Jaccard >= 0.38 事件级去重，零广告/占位符/误译泄漏。
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from typing import Any

try:
    from scripts.common import (
        SH_TZ,
        canonicalize_url,
        classify_news_tags,
        clean_summary_text,
        configure_utf8_stdout,
        fix_ai_translation_terms,
        is_placeholder_summary,
        strip_media_boilerplate,
        title_jaccard,
        truncate_sentence_zh,
        zh_ratio,
    )
    from scripts.news_rss import NOISE_TITLE_PATTERNS, RETIRED_NOISY_SOURCES
except ModuleNotFoundError:
    from common import (
        SH_TZ,
        canonicalize_url,
        classify_news_tags,
        clean_summary_text,
        configure_utf8_stdout,
        fix_ai_translation_terms,
        is_placeholder_summary,
        strip_media_boilerplate,
        title_jaccard,
        truncate_sentence_zh,
        zh_ratio,
    )
    from news_rss import NOISE_TITLE_PATTERNS, RETIRED_NOISY_SOURCES

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
HOT_DEDUPE_JACCARD = 0.38

CATEGORY_MAP = {
    "tool": "🛠️ 工具",
    "project": "💻 项目",
    "model": "🧠 模型",
    "news": "📰 新闻",
}

# 权威来源权重（奖励 Tier-1A 官方 AI 实验室/基础设施 + Tier-1B 主流 AI 媒体 + 优质工程博客）
SOURCE_WEIGHTS = {
    # Tier 1A: 官方 AI 实验室与基础设施博客
    "OpenAI News": 15,
    "Anthropic News": 15,
    "DeepMind Blog": 15,
    "HuggingFace Blog": 14,
    "Google AI Blog": 13,
    "NVIDIA Blog": 13,
    "NVIDIA Developer Blog": 12,
    "PyTorch Blog": 12,
    "Cloudflare AI Blog": 12,
    "Meta Engineering ML": 12,
    # Tier 1B: 国内外高信噪比 AI 媒体与论文
    "量子位": 13,
    "The Decoder": 12,
    "TechCrunch AI": 12,
    "MarkTechPost": 12,
    "VentureBeat AI": 11,
    "雷锋网": 11,
    "InfoQ AI": 11,
    "HF Daily Papers": 11,
    # Tier 2: 深度科技博客与快讯补充
    "爱范儿": 10,
    "MIT Tech Review": 10,
    "The Verge AI": 10,
    "Simon Willison": 10,
    "GitHub Blog AI": 10,
    "AWS ML Blog": 9,
    "开源中国": 8,
    "IT之家": 8,
    # 兼容历史留存数据与回归测试
    "机器之心": 10,
    "36氪": 8,
}

TRUSTED_NEWS_SOURCES = set(SOURCE_WEIGHTS.keys())
NOISY_NEWS_SOURCES = set(RETIRED_NOISY_SOURCES)

BAD_DESC_PATTERNS = (
    "点击查看原文", "阅读全文", "阅读原文", "read more", "#欢迎关注",
    "文章网址：", "评论网址：", "reddit.com/", "v2ex.com/", "![图片", "```",
    "i hope they include it", "this is today's edition of the download", "introducing: the nature issue",
    "立即报名", "早鸟票", "大会报名", "大会成功举办", "节点增长大会", "喜加一",
    "中转站", "新人免费领", "无审查模型", "破甲", "首充", "返利", "无限玩", "100积分",
    "开启预订", "派早报", "马桶", "自杀", "诉讼", "起诉", "占星", "稀土",
    "suicide", "lawsuit", "astrology", "christmas carols", "rare earth",
)

# 通用高价值 AI 里程碑信号（不写死任何具体模型版本号）
HIGH_SIGNAL_PATTERNS = (
    (re.compile(r"发布|上线|推出|正式版|开源|开放权重|推出全新", re.I), 3.0),
    (re.compile(r"大模型|推理模型|多模态|智能体|Agent|MCP|编程助手", re.I), 2.5),
    (re.compile(r"芯片|算力|出口管制|安全|防护|密码学|漏洞|基准|论文|突破", re.I), 2.5),
    (re.compile(r"融资|收购|合作|架构|评测|实测", re.I), 1.5),
)


def parse_published_dt(value: Any):
    text = str(value or "").strip()
    if not text:
        return None
    normalized = text.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                return datetime.strptime(text[: len(fmt)], fmt).replace(tzinfo=timezone.utc)
            except ValueError:
                continue
    return None


def recency_bonus(published_str: str, now_utc: datetime) -> float:
    dt = parse_published_dt(published_str)
    if not dt:
        return 0.0
    age_hours = max((now_utc - dt).total_seconds() / 3600.0, 0.0)
    if age_hours <= 24:
        return 14.0
    if age_hours <= 48:
        return 11.0
    if age_hours <= 72:
        return 8.0
    if age_hours <= 168:
        return 4.0
    if age_hours <= 336:
        return 1.0
    return -3.0


def signal_bonus(title_zh: str, summary: str) -> float:
    blob = f"{title_zh} {summary}"
    bonus = 0.0
    for pattern, pts in HIGH_SIGNAL_PATTERNS:
        if pattern.search(blob):
            bonus += pts
    return min(bonus, 7.0)


def resolve_zh_fields(item: dict[str, Any]) -> tuple[str, str]:
    lang = str(item.get("lang") or "").lower()
    source_en = f"{item.get('title') or ''} {item.get('summary') or ''}"
    if lang == "zh":
        raw_title = (item.get("title_zh") or item.get("title") or "").strip()
        raw_summary = (
            clean_summary_text(item.get("ai_summary") or "")
            or clean_summary_text(item.get("summary_zh") or "")
            or clean_summary_text(item.get("summary") or "")
        )
    else:
        raw_title = (item.get("title_zh") or "").strip()
        raw_summary = (
            clean_summary_text(item.get("ai_summary") or "")
            or clean_summary_text(item.get("summary_zh") or "")
        )
    title_zh = fix_ai_translation_terms(strip_media_boilerplate(raw_title), source_en=source_en)
    ai_summary = fix_ai_translation_terms(raw_summary, source_en=source_en)
    return title_zh, ai_summary


def is_publishable_hot_news(item: dict[str, Any]) -> bool:
    raw_summary_fields = " ".join(str(item.get(k) or "") for k in ("title", "title_zh", "ai_summary", "summary_zh", "summary"))
    if "#欢迎关注" in raw_summary_fields:
        # 仍有原始尾注时继续使用清洗后的文本校验，但纯占位符条目绝不放行
        pass
    title_en = str(item.get("title") or "")
    for pat in NOISE_TITLE_PATTERNS:
        if pat.search(title_en):
            return False

    title_zh, ai_summary = resolve_zh_fields(item)
    news_id = item.get("id") or ""
    if not news_id or not title_zh or not ai_summary:
        return False
    if is_placeholder_summary(ai_summary):
        return False
    if len(title_zh) < 6 or len(ai_summary) < 12:
        return False
    if zh_ratio(title_zh) < 0.35 or zh_ratio(ai_summary) < 0.45:
        return False
    blob = f"{title_en} {title_zh} {ai_summary}".lower()
    if any(p in blob for p in BAD_DESC_PATTERNS):
        return False
    return True


def dedupe_hot_candidates(candidates: list[dict[str, Any]], jaccard_threshold: float = HOT_DEDUPE_JACCARD) -> list[dict[str, Any]]:
    """阶段二热点去重：按分数降序贪心去重，规范 URL 相同或标题+译文词元 Jaccard >= 0.38 只保留最高分。"""
    sorted_all = sorted(
        candidates,
        key=lambda x: (x["score"], x.get("published", "")),
        reverse=True,
    )
    kept: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    for item in sorted_all:
        canon_url = canonicalize_url(item.get("url") or "")
        if canon_url and canon_url in seen_urls:
            continue

        cur_zh = item.get("title_zh") or item.get("name") or ""
        cur_en = item.get("_title_en") or ""
        cur_all = f"{cur_zh} {cur_en}".strip()

        is_dup = False
        for existing in kept:
            ex_zh = existing.get("title_zh") or existing.get("name") or ""
            ex_en = existing.get("_title_en") or ""
            ex_all = f"{ex_zh} {ex_en}".strip()
            sim = max(
                title_jaccard(cur_zh, ex_zh),
                title_jaccard(cur_en, ex_en) if (cur_en and ex_en) else 0.0,
                title_jaccard(cur_all, ex_all),
            )
            if sim >= jaccard_threshold:
                is_dup = True
                break

        if is_dup:
            continue
        if canon_url:
            seen_urls.add(canon_url)
        kept.append(item)
    return kept


def compute_trending(now=None) -> str:
    now_utc = now or datetime.now(timezone.utc)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)

    candidates = []
    news_path = os.path.join(DATA_DIR, "news.json")
    if os.path.exists(news_path):
        with open(news_path, encoding="utf-8") as f:
            news = json.load(f)

        for n in news:
            src = n.get("source", "other")
            if src in NOISY_NEWS_SOURCES or src not in TRUSTED_NEWS_SOURCES:
                continue

            title_en = n.get("title") or ""
            if title_en.lower().startswith('the download:'):
                continue
            if not is_publishable_hot_news(n):
                continue

            title_zh, desc = resolve_zh_fields(n)
            desc = truncate_sentence_zh(desc, 120)
            published = str(n.get("published") or "")

            score = float(SOURCE_WEIGHTS.get(src, 5))
            score += recency_bonus(published, now_utc)
            if len(desc) >= 40:
                score += 4.0
            if len(desc) >= 80:
                score += 2.0
            body_len = len(str(n.get("content_zh") or n.get("content_text") or ""))
            if body_len >= 400:
                score += 3.0
            score += signal_bonus(title_zh, desc)
            # 轻度平衡中文一手优质资讯，避免全被英文翻译稿霸榜
            if (n.get("lang") or "").lower() == "zh":
                score += 1.5

            tags = n.get("tags") or classify_news_tags(n, max_tags=2)

            candidates.append(
                {
                    "title": title_zh,
                    "name": title_zh,
                    "title_zh": title_zh,
                    "_title_en": title_en,
                    "url": n.get("url", ""),
                    "type": "news",
                    "source": src,
                    "lang": n.get("lang", ""),
                    "score": round(score, 2),
                    "detail": published[:10],
                    "time": published[:10],
                    "published": published,
                    "description": desc,
                    "subtitle": desc,
                    "ai_summary": desc,
                    "category": "资讯",
                    "tags": tags,
                    "news_id": n.get("id"),
                    "internal_url": f"https://aihot.bt199.com/news/{n.get('id')}/" if n.get("id") else "",
                }
            )

    sorted_pool = dedupe_hot_candidates(candidates, jaccard_threshold=HOT_DEDUPE_JACCARD)

    # 每个来源最多入榜 2 条，确保多源视角均衡
    ranked = []
    source_counts: dict[str, int] = {}
    for item in sorted_pool:
        src = item.get("source", "")
        if source_counts.get(src, 0) >= 2:
            continue
        source_counts[src] = source_counts.get(src, 0) + 1
        ranked.append(item)

    # 若受单源上限限制不足 10 条，允许补足到 10 条
    if len(ranked) < 10:
        used_ids = {x.get("news_id") for x in ranked}
        for item in sorted_pool:
            if item.get("news_id") in used_ids:
                continue
            ranked.append(item)
            used_ids.add(item.get("news_id"))
            if len(ranked) >= 10:
                break

    final_list = [x for x in ranked if x.get('type') == 'news'][:10]
    type_counts = {"tool": 0, "project": 0, "news": len(final_list), "model": 0}

    for item in final_list:
        item["type_label"] = CATEGORY_MAP.get(item.get("type", ""), "其他")

    for item in ranked:
        item.pop("published", None)
        item.pop("_title_en", None)

    output = {
        "updated_at": datetime.now(SH_TZ).replace(tzinfo=None).isoformat(),
        "total": len(ranked),
        "hot_list": ranked[:50],
        "top_20": final_list[:20],
        "items": final_list[:20],
        "type_stats": type_counts,
    }

    with open(os.path.join(DATA_DIR, "hot.json"), "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    return f"生成 {len(final_list)} 条新闻热点 (新闻:{type_counts['news']})"


if __name__ == "__main__":
    configure_utf8_stdout()
    print(compute_trending())
