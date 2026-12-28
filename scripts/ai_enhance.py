#!/usr/bin/env python3
"""AI 增强模块 - 新闻摘要补齐、主题聚类每日快报、多维度工具评分"""

import json
import math
import os
import re
from datetime import datetime, timedelta, timezone

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
SH_TZ = timezone(timedelta(hours=8))

NOISE_TITLE_WORDS = (
    "报名", "大会", "峰会", "论坛", "研讨会", "招聘", "实习生", "开幕",
    "喜加一", "早鸟票", "限时优惠", "领券", "史低", "特惠",
)

BRIEFING_THEMES = (
    ("前沿模型与开源", ("模型", "开源", "发布", "权重", "Gemini", "Claude", "GPT", "DeepSeek", "Qwen", "Kimi", "GLM", "Llama", "Mistral", "LFM")),
    ("AI 编程与 Agent", ("Agent", "智能体", "编程", "代码", "Claude Code", "Cursor", "MCP", "工作流", "IDE", "Copilot")),
    ("算力芯片与政策安全", ("芯片", "算力", "GPU", "NVIDIA", "出口", "法案", "安全", "防护", "密码", "隐私", "漏洞", "监管")),
    ("产品应用与多模态", ("视频", "图像", "语音", "人声", "搜索", "收件箱", "办公", "直播", "应用", "机器人", "具身")),
)


def _clean_text(text):
    text = str(text or "").replace("\r", " ").replace("\n", " ").strip()
    return " ".join(text.split())


def summarize_news():
    """为缺少摘要/中文标题的新闻补齐干净摘要。"""
    news_path = os.path.join(DATA_DIR, "news.json")
    if not os.path.exists(news_path):
        return "无新闻数据"

    with open(news_path, "r", encoding="utf-8") as f:
        news = json.load(f)

    updated = 0
    for item in news:
        title = _clean_text(item.get("title") or "")
        summary = _clean_text(item.get("summary") or "")
        if not summary or summary in {"点击查看原文>", "点击查看原文", "阅读全文", "Read more"}:
            if title:
                item["summary"] = title[:120]
                summary = item["summary"]
                updated += 1
        if str(item.get("lang") or "").lower() == "zh":
            if title and not _clean_text(item.get("title_zh") or ""):
                item["title_zh"] = title
                updated += 1
            if summary and not _clean_text(item.get("ai_summary") or ""):
                item["ai_summary"] = summary[:120]
                updated += 1

    with open(news_path, "w", encoding="utf-8") as f:
        json.dump(news, f, ensure_ascii=False, indent=2)

    return f"更新 {updated} 条新闻摘要"


def _classify_theme(text):
    low = text.lower()
    for theme_name, keywords in BRIEFING_THEMES:
        if any(kw.lower() in low for kw in keywords):
            return theme_name
    return "行业与应用动态"


def _zh_count(text):
    return sum("\u4e00" <= ch <= "\u9fff" for ch in str(text or ""))


def generate_daily_briefing():
    """基于最新一批真实新闻按主题聚类生成自然中文每日快报（零写死文案、零会务营销噪音）。"""
    news_path = os.path.join(DATA_DIR, "news.json")
    briefing_path = os.path.join(DATA_DIR, "briefing.json")

    if not os.path.exists(news_path):
        return "无新闻数据"

    with open(news_path, "r", encoding="utf-8") as f:
        news = json.load(f)

    def is_good_item(item):
        title = _clean_text(item.get("title_zh") or item.get("title") or "")
        summary = _clean_text(item.get("ai_summary") or item.get("summary_zh") or item.get("summary") or "")
        if not title or len(title) < 6:
            return False
        if any(w in title for w in NOISE_TITLE_WORDS):
            return False
        if summary in {"点击查看原文>", "点击查看原文", "阅读全文", "Read more"}:
            return False
        return True

    picked = [item for item in news[:60] if is_good_item(item)]
    sample = picked[:20] if picked else news[:20]

    sources = {}
    theme_buckets = {}
    for item in sample:
        source = item.get("source", "未知")
        sources[source] = sources.get(source, 0) + 1
        title = _clean_text(item.get("title_zh") or item.get("title") or "")
        summary = _clean_text(item.get("ai_summary") or item.get("summary_zh") or item.get("summary") or "")
        theme = _classify_theme(f"{title} {summary}")
        theme_buckets.setdefault(theme, []).append(item)

    top_sources = [src for src, _ in sorted(sources.items(), key=lambda kv: kv[1], reverse=True)[:3]]
    ranked_themes = sorted(theme_buckets.items(), key=lambda kv: len(kv[1]), reverse=True)
    top_theme_names = [name for name, _ in ranked_themes[:3]]

    # 每个主导主题优先挑 1 条中文可读且来源不同的代表新闻
    highlights = []
    seen_sources = set()
    seen_ids = set()

    def _pick_highlight(items_pool, allow_same_source=False):
        for item in items_pool:
            iid = item.get("id") or item.get("title")
            if iid in seen_ids:
                continue
            src = item.get("source", "")
            if not allow_same_source and src in seen_sources:
                continue
            title = _clean_text(item.get("title_zh") or item.get("title") or "")
            if not title or _zh_count(title) < 4:
                continue
            short_title = title[:38].rstrip("，。；：、 ") + ("…" if len(title) > 38 else "")
            seen_ids.add(iid)
            seen_sources.add(src)
            return f"「{short_title}」"
        return None

    for _, bucket in ranked_themes:
        if len(highlights) >= 3:
            break
        hl = _pick_highlight(bucket, allow_same_source=False)
        if hl:
            highlights.append(hl)

    if len(highlights) < 3:
        for allow_dup in (False, True):
            for item in sample:
                if len(highlights) >= 3:
                    break
                hl = _pick_highlight([item], allow_same_source=allow_dup)
                if hl:
                    highlights.append(hl)

    if not highlights:
        for item in sample[:3]:
            title = _clean_text(item.get("title_zh") or item.get("title") or "")
            if title:
                short_title = title[:38].rstrip("，。；：、 ") + ("…" if len(title) > 38 else "")
                highlights.append(f"「{short_title}」")

    src_text = "、".join(top_sources) if top_sources else "多源科技媒体"
    theme_text = "、".join(top_theme_names[:2]) if len(top_theme_names) >= 2 else (top_theme_names[0] if top_theme_names else "AI 技术与行业")

    if highlights:
        summary_line = (
            f"本期追踪近 {len(sample)} 条 AI 一线动态（主要来自 {src_text}），"
            f"核心聚焦{theme_text}，重点关注：{'、'.join(highlights)}。"
        )
    else:
        summary_line = (
            f"本期追踪 {len(sample)} 条 AI 动态（主要来自 {src_text}），"
            f"覆盖{theme_text}等最新进展。"
        )

    briefing = {
        "date": datetime.now(SH_TZ).strftime("%Y-%m-%d"),
        "content": summary_line,
        "news_count": len(sample),
        "sources": sources,
        "themes": [{"name": name, "count": len(bucket)} for name, bucket in ranked_themes[:4]],
        "emoji": "⚡",
    }

    with open(briefing_path, "w", encoding="utf-8") as f:
        json.dump(briefing, f, ensure_ascii=False, indent=2)

    return f"生成每日快报（基于 {len(sample)} 条真实动态，主题：{theme_text}）"


CN_FRIENDLY_TOOL_HINTS = (
    "国产", "中文", "国内直连", "字节", "阿里", "通义", "智谱", "快手",
    "腾讯", "百度", "月之暗面", "deepseek", "kimi", "豆包", "可灵", "秘塔",
    "哩布", "海螺", "即梦", "vidu", "百小应", "天工", "博查", "wps",
)


def compute_tool_heat_score(tool):
    """确定性零维护热度分（0-99）：旗舰层级 + 社区星标 + 免费/开源可用性 + 评测完整度 + 中文友好度 - 过时/导航站/死链惩罚。"""
    if tool.get("link_status") == "dead":
        return 10

    heat = 42.0

    # 1. 旗舰层级 / 精选 / 趋势权重
    is_tier1 = int(tool.get("tier") or 0) == 1
    if is_tier1:
        heat += 30.0
    elif tool.get("featured"):
        heat += 18.0
    if tool.get("trending"):
        heat += 8.0

    # 2. GitHub 社区星标（对数平滑：150K→23, 40K→21, 5K→17, 18→6）
    stars = int(tool.get("stars") or 0)
    if stars > 0:
        heat += min(23.0, round(math.log10(stars + 1) * 4.5, 1))

    # 3. 免费/开源门槛 vs 纯企业付费
    free_quota = str(tool.get("free_quota") or "").lower()
    pricing = str(tool.get("pricing") or "").lower()
    free_blob = f"{free_quota} {pricing}"
    has_no_free = any(k in free_quota for k in ("无免费", "no free"))
    has_free_or_oss = (
        not has_no_free
        and any(k in free_blob for k in ("完全免费", "开源免费", "永久免费", "open source", "免费", "free", "额度", "补全", "试用", "trial", "开源", "每月"))
    )
    is_enterprise_only = (
        any(k in free_blob for k in ("企业定价", "联系销售", "enterprise", "定制报价", "按需报价"))
        and not has_free_or_oss
    )

    if not has_no_free and any(k in free_blob for k in ("完全免费", "开源免费", "永久免费", "open source")):
        heat += 8.0
    elif has_free_or_oss:
        heat += 6.0
    elif is_enterprise_only:
        heat -= 8.0
    elif has_no_free and not is_tier1:
        heat -= 4.0

    # 4. 结构化评测完整度
    if tool.get("pros") and tool.get("cons"):
        heat += 5.0
    if tool.get("use_cases"):
        heat += 2.0
    if tool.get("best_for") and tool.get("alternatives"):
        heat += 2.0

    # 5. 中文/国内友好度小加分
    cn_blob = f"{tool.get('name', '')} {tool.get('description', '')} {' '.join(str(x) for x in (tool.get('tags') or []))}".lower()
    if any(k in cn_blob for k in CN_FRIENDLY_TOOL_HINTS):
        heat += 3.0

    # 6. 竞品导航站 / 过时停服惩罚
    if tool.get("is_directory"):
        heat -= 24.0
    if tool.get("legacy"):
        heat -= 32.0

    return min(99, max(20, int(round(heat))))


def compute_tool_score(tool):
    """兼容旧入口，直接返回确定性热度综合分（0-99）。"""
    return compute_tool_heat_score(tool)


def score_tools():
    """计算确定性 heat_score（同步到 score），并按分类内热度从高到低稳定排序。"""
    tools_path = os.path.join(DATA_DIR, "tools.json")
    if not os.path.exists(tools_path):
        return "无工具数据"

    with open(tools_path, "r", encoding="utf-8") as f:
        tools = json.load(f)

    category_order = {}
    for tool in tools:
        cat = str(tool.get("category") or "")
        if cat not in category_order:
            category_order[cat] = len(category_order)
        heat = compute_tool_heat_score(tool)
        tool["heat_score"] = heat
        tool["score"] = heat

    tools.sort(
        key=lambda t: (
            category_order.get(str(t.get("category") or ""), 999),
            1 if t.get("legacy") else 0,
            1 if t.get("is_directory") else 0,
            -int(t.get("heat_score") or 0),
            -int(t.get("stars") or 0),
            str(t.get("name") or "").lower(),
        )
    )

    with open(tools_path, "w", encoding="utf-8") as f:
        json.dump(tools, f, ensure_ascii=False, indent=2)

    avg = sum(t.get("heat_score", 0) for t in tools) / max(len(tools), 1)
    return f"更新 {len(tools)} 个工具多维热度分并按分类排序（均分 {avg:.1f}）"
