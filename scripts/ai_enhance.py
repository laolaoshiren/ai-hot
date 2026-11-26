#!/usr/bin/env python3
"""AI 增强模块 - 新闻摘要、每日快报、工具评分"""

import os
import json
from datetime import datetime, timedelta, timezone

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
SH_TZ = timezone(timedelta(hours=8))


def summarize_news():
    """为新闻生成 AI 摘要"""
    news_path = os.path.join(DATA_DIR, "news.json")
    if not os.path.exists(news_path):
        return "无新闻数据"
    
    with open(news_path, "r", encoding="utf-8") as f:
        news = json.load(f)
    
    # 这里应该调用 AI API 生成摘要
    # 暂时使用简单的截断作为摘要
    updated = 0
    for item in news:
        if not item.get("summary"):
            # 简单摘要：取前100字
            summary = item.get("title", "")[:100]
            item["summary"] = summary
            updated += 1
    
    with open(news_path, "w", encoding="utf-8") as f:
        json.dump(news, f, ensure_ascii=False, indent=2)
    
    return f"更新 {updated} 条新闻摘要"


def generate_daily_briefing():
    """基于最新一批真实新闻动态生成每日快报，不再使用写死文案。"""
    news_path = os.path.join(DATA_DIR, "news.json")
    briefing_path = os.path.join(DATA_DIR, "briefing.json")

    if not os.path.exists(news_path):
        return "无新闻数据"

    with open(news_path, "r", encoding="utf-8") as f:
        news = json.load(f)

    def clean_text(text):
        text = str(text or "").replace("\n", " ").strip()
        text = " ".join(text.split())
        return text

    def is_good_item(item):
        title = clean_text(item.get("title_zh") or item.get("title") or "")
        summary = clean_text(item.get("ai_summary") or item.get("summary_zh") or item.get("summary") or "")
        if not title or len(title) < 6:
            return False
        if summary in {"点击查看原文>", "点击查看原文", "阅读全文", "Read more"}:
            return False
        return True

    picked = [item for item in news[:40] if is_good_item(item)]
    sample = picked[:20] if picked else news[:20]

    sources = {}
    for item in sample:
        source = item.get("source", "未知")
        sources[source] = sources.get(source, 0) + 1

    top_sources = [src for src, _ in sorted(sources.items(), key=lambda kv: kv[1], reverse=True)[:3]]
    highlights = []
    seen_sources = set()
    noise_words = ("报名", "大会", "峰会", "论坛", "研讨会", "招聘", "实习生", "开幕")
    for item in sample:
        src = item.get("source", "")
        title = clean_text(item.get("title_zh") or item.get("title") or "")
        if not title or any(w in title for w in noise_words):
            continue
        # 优先挑不同来源的高信息量中文标题作为本期焦点
        zh_chars = sum("\u4e00" <= ch <= "\u9fff" for ch in title)
        if zh_chars < 4:
            continue
        if src in seen_sources and len(highlights) < 3:
            continue
        seen_sources.add(src)
        short_title = title[:36].rstrip("，。；：、 ") + ("…" if len(title) > 36 else "")
        highlights.append(f"「{short_title}」")
        if len(highlights) >= 3:
            break

    if not highlights:
        for item in sample[:3]:
            title = clean_text(item.get("title_zh") or item.get("title") or "")
            if title:
                short_title = title[:36].rstrip("，。；：、 ") + ("…" if len(title) > 36 else "")
                highlights.append(f"「{short_title}」")

    src_text = "、".join(top_sources) if top_sources else "多源科技媒体"
    if highlights:
        summary_line = f"本期汇总近 {len(sample)} 条最新 AI 动态（主要来自 {src_text}），关注焦点包括：{'、'.join(highlights)}。"
    else:
        summary_line = f"本期汇总 {len(sample)} 条最新 AI 动态（主要来自 {src_text}），涵盖模型发布、开源项目与行业进展。"

    briefing = {
        "date": datetime.now(SH_TZ).strftime("%Y-%m-%d"),
        "content": summary_line,
        "news_count": len(sample),
        "sources": sources,
        "emoji": "⚡",
    }

    with open(briefing_path, "w", encoding="utf-8") as f:
        json.dump(briefing, f, ensure_ascii=False, indent=2)

    return f"生成每日快报（基于 {len(sample)} 条真实动态）"


def score_tools():
    """为工具评分"""
    tools_path = os.path.join(DATA_DIR, "tools.json")
    if not os.path.exists(tools_path):
        return "无工具数据"
    
    with open(tools_path, "r", encoding="utf-8") as f:
        tools = json.load(f)
    
    # 简单评分：基于免费额度和价格
    for tool in tools:
        score = 50  # 基础分
        
        # 免费加分
        free_quota = tool.get("free_quota", "")
        if "免费" in free_quota or "free" in free_quota.lower():
            score += 20
        if "完全免费" in free_quota:
            score += 10
        
        # 价格扣分
        pricing = tool.get("pricing", "")
        if "$" in pricing or "¥" in pricing:
            score -= 10
        
        tool["score"] = min(100, max(0, score))
    
    with open(tools_path, "w", encoding="utf-8") as f:
        json.dump(tools, f, ensure_ascii=False, indent=2)
    
    return f"更新 {len(tools)} 个工具评分"
