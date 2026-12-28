#!/usr/bin/env python3
"""AI 增强模块 - 新闻摘要补齐、主题聚类每日快报、动量与活跃度多维工具评分"""

from __future__ import annotations

import json
import math
import os
from datetime import datetime
from pathlib import Path
from typing import Any

try:
    from scripts.common import DATA_DIR as DEFAULT_DATA_DIR, SH_TZ, configure_utf8_stdout, load_json
    from scripts.github_metrics import (
        GITHUB_METRICS_PATH,
        build_entity_names_map,
        classify_activity_status,
        compute_news_mentions_30d,
        extract_record_github_repo,
        load_github_metrics,
    )
except ImportError:
    from common import DATA_DIR as DEFAULT_DATA_DIR, SH_TZ, configure_utf8_stdout, load_json
    from github_metrics import (
        GITHUB_METRICS_PATH,
        build_entity_names_map,
        classify_activity_status,
        compute_news_mentions_30d,
        extract_record_github_repo,
        load_github_metrics,
    )

DATA_DIR = str(DEFAULT_DATA_DIR)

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


def _clean_text(text: Any) -> str:
    text = str(text or "").replace("\r", " ").replace("\n", " ").strip()
    return " ".join(text.split())


def summarize_news() -> str:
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


def _classify_theme(text: str) -> str:
    low = text.lower()
    for theme_name, keywords in BRIEFING_THEMES:
        if any(kw.lower() in low for kw in keywords):
            return theme_name
    return "行业与应用动态"


def _zh_count(text: Any) -> int:
    return sum("\u4e00" <= ch <= "\u9fff" for ch in str(text or ""))


def generate_daily_briefing() -> str:
    """基于最新一批真实新闻按主题聚类生成自然中文每日快报（零写死文案、零会务营销噪音）。"""
    news_path = os.path.join(DATA_DIR, "news.json")
    briefing_path = os.path.join(DATA_DIR, "briefing.json")

    if not os.path.exists(news_path):
        return "无新闻数据"

    with open(news_path, "r", encoding="utf-8") as f:
        news = json.load(f)

    def is_good_item(item: dict[str, Any]) -> bool:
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

    sources: dict[str, int] = {}
    theme_buckets: dict[str, list[dict[str, Any]]] = {}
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

    highlights: list[str] = []
    seen_sources: set[str] = set()
    seen_ids: set[Any] = set()

    def _pick_highlight(items_pool: list[dict[str, Any]], allow_same_source: bool = False) -> str | None:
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
    theme_text = (
        "、".join(top_theme_names[:2])
        if len(top_theme_names) >= 2
        else (top_theme_names[0] if top_theme_names else "AI 技术与行业")
    )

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
    "腾讯", "元宝", "百度", "月之暗面", "deepseek", "kimi", "豆包", "可灵", "秘塔",
    "哩布", "海螺", "即梦", "vidu", "百小应", "天工", "博查", "wps", "cosyvoice",
    "fish speech", "cherry studio", "lobehub", "ragflow", "dify",
)


def compute_tool_heat_score(tool: dict[str, Any]) -> int:
    """确定性零维护动量热度分（20-99）：
    旗舰层级 + GitHub 星标与增速 + 推送活跃度衰减/归档压制 + 30天新闻讨论度
    + 开源/免费门槛（不惩罚 Tier-1 付费旗舰）+ 上限+2评测完整度 - 过时/导航站/死链惩罚。
    """
    if tool.get("link_status") == "dead":
        return 10

    base = 40.0
    is_tier1 = int(tool.get("tier") or 0) == 1
    is_featured = bool(tool.get("featured"))

    has_gh = bool(extract_record_github_repo(tool)) or int(tool.get("stars") or 0) > 0
    stars = max(0, int(tool.get("stars") or 0))
    is_archived = bool(tool.get("is_archived"))

    dsp_raw = tool.get("days_since_push")
    dsp: float | None = float(dsp_raw) if dsp_raw is not None else None

    age_raw = tool.get("age_days")
    age_days: float | None = float(age_raw) if age_raw is not None else None

    spd_raw = tool.get("effective_spd")
    if spd_raw is None:
        spd_raw = tool.get("velocity_7d") if tool.get("velocity_7d") is not None else tool.get("stars_per_day")
    spd = max(0.0, float(spd_raw or 0.0))

    # 1. 旗舰层级 / 精选权重（对停更或已归档的开源仓库自动衰减，零维护防止历史旗舰霸榜）
    tier_pts = 28.0 if is_tier1 else (14.0 if is_featured else 0.0)
    if has_gh:
        if is_archived or (dsp is not None and dsp > 365.0):
            tier_pts *= 0.20
        elif dsp is not None and dsp > 180.0:
            tier_pts *= 0.45
        elif dsp is not None and dsp > 90.0:
            tier_pts *= 0.80
    elif is_tier1 and not tool.get("legacy"):
        # 纯闭源 Tier-1 商用旗舰（Cursor/ElevenLabs/Midjourney/Sora/Manus/Suno 等）无 GitHub 指标，
        # 补齐均衡的闭源规模基线，避免因无 stars 被任意开源仓库结构性压制 26 分。
        tier_pts += 12.0

    # 2. 静态 trending 仅对未归档且 180 天内有推送的项目生效
    is_stale_trend = is_archived or (dsp is not None and dsp > 180.0)
    trend_pts = 6.0 if (tool.get("trending") and not is_stale_trend) else 0.0

    # 3. GitHub 动量（星标 + 增速）* 活跃度乘子 * 老项目降温乘子 - 停更/归档惩罚
    gh_pts = 0.0
    if has_gh:
        star_pts = min(14.0, math.log10(stars + 1) * 2.7) if stars > 0 else 0.0
        vel_pts = min(12.0, math.log10(spd + 1) * 5.0) if spd > 0 else 0.0
        if is_archived:
            act_mult = 0.0
            stale_pen = 30.0
        elif dsp is None:
            act_mult = 0.85
            stale_pen = 0.0
        elif dsp <= 30.0:
            act_mult = 1.0
            stale_pen = 0.0
        elif dsp <= 90.0:
            act_mult = 0.85
            stale_pen = 0.0
        elif dsp <= 180.0:
            act_mult = 0.60
            stale_pen = 0.0
        elif dsp <= 365.0:
            act_mult = 0.30
            stale_pen = 12.0
        else:
            act_mult = 0.10
            stale_pen = 22.0

        # 仅对“既古老（>2年）又已放缓（>60天无推送）”的仓库叠加时代降温，
        # 不误伤每天持续迭代的常青基础设施（如 llama.cpp / n8n / ComfyUI / vLLM）。
        era_mult = 1.0
        if age_days is not None and age_days > 730.0 and dsp is not None and dsp > 60.0:
            era_mult = max(0.55, 1.0 - (age_days - 730.0) / 1800.0)

        gh_pts = (star_pts + vel_pts) * act_mult * era_mult - stale_pen

    # 4. 近 30 天站内实时新闻讨论度（提振 Claude Code / Codex / DeepSeek / vLLM 等真热点）
    mentions = max(0, int(tool.get("news_mentions_30d") or 0))
    buzz_pts = min(8.0, math.log1p(mentions) * 3.2)

    # 5. 免费/开源可用性（不再因付费门槛打压 Claude Code / Midjourney / Sora 等 Tier-1 旗舰）
    free_quota = str(tool.get("free_quota") or "").lower()
    pricing = str(tool.get("pricing") or "").lower()
    free_blob = f"{free_quota} {pricing}"
    has_no_free = any(k in free_quota for k in ("无免费", "no free"))
    has_free_or_oss = (
        not has_no_free
        and any(
            k in free_blob
            for k in (
                "完全免费", "开源免费", "永久免费", "open source", "免费", "free",
                "额度", "补全", "试用", "trial", "开源", "每月", "自部署",
            )
        )
    )
    is_enterprise_only = (
        any(k in free_blob for k in ("企业定价", "联系销售", "enterprise", "定制报价", "按需报价"))
        and not has_free_or_oss
    )
    if has_free_or_oss:
        access_pts = 4.0
    elif is_enterprise_only and not is_tier1:
        access_pts = -6.0
    else:
        access_pts = 0.0

    # 6. 结构化评测完整度封顶 +2（消除历史 +9 偏向导致小众投稿反超主流旗舰）
    ed_pts = 2.0 if (tool.get("pros") and tool.get("cons")) else 0.0

    # 7. 中文/国内友好度小加分
    cn_blob = (
        f"{tool.get('name', '')} {tool.get('description', '')} "
        f"{' '.join(str(x) for x in (tool.get('tags') or []))}"
    ).lower()
    cn_pts = 2.0 if any(k in cn_blob for k in CN_FRIENDLY_TOOL_HINTS) else 0.0

    # 8. 竞品导航站 / 历史遗留停服惩罚
    penalties = (24.0 if tool.get("is_directory") else 0.0) + (32.0 if tool.get("legacy") else 0.0)

    heat = int(round(base + tier_pts + trend_pts + gh_pts + buzz_pts + access_pts + ed_pts + cn_pts - penalties))
    heat = min(99, max(20, heat))
    if is_archived:
        heat = min(heat, 35)
    return heat


def compute_tool_score(tool: dict[str, Any]) -> int:
    """兼容旧入口，直接返回确定性动量热度综合分（20-99）。"""
    return compute_tool_heat_score(tool)


def score_tools(*, metrics_path: Path | str | None = None, now: datetime | None = None) -> str:
    """结合 data/github_metrics.json 与近 30 天新闻热度，刷新工具标准化遥测字段与 heat_score 并按分类排序。"""
    tools_path = os.path.join(DATA_DIR, "tools.json")
    if not os.path.exists(tools_path):
        return "无工具数据"

    with open(tools_path, "r", encoding="utf-8") as f:
        tools = json.load(f)

    resolved_metrics_path = Path(metrics_path) if metrics_path is not None else (Path(DATA_DIR) / "github_metrics.json")
    if not resolved_metrics_path.exists() and metrics_path is None:
        resolved_metrics_path = GITHUB_METRICS_PATH
    gh_metrics = load_github_metrics(resolved_metrics_path, now=now)

    news_path = Path(DATA_DIR) / "news.json"
    news_items = load_json(news_path, default=[])
    names_by_id = build_entity_names_map(tools)
    mentions_map = compute_news_mentions_30d(news_items, names_by_id, now=now)

    category_order: dict[str, int] = {}
    gh_linked = 0
    for tool in tools:
        cat = str(tool.get("category") or "")
        if cat not in category_order:
            category_order[cat] = len(category_order)

        tid = str(tool.get("id") or "")
        mentions = int(mentions_map.get(tid, 0))
        tool["news_mentions_30d"] = mentions

        slug = extract_record_github_repo(tool)
        meta = gh_metrics.get(slug.lower()) if slug else None
        if meta:
            gh_linked += 1
            tool["stars"] = int(meta["stars"])
            tool["stars_per_day"] = float(meta["stars_per_day"])
            tool["days_since_push"] = meta["days_since_push"]
            tool["is_archived"] = bool(meta["is_archived"])
            if meta.get("created_at"):
                tool["created_at"] = meta["created_at"]
            # Temporary scoring context fields (age_days / effective_spd) passed via shallow copy
            scoring_view = {
                **tool,
                "age_days": meta.get("age_days"),
                "effective_spd": meta.get("effective_spd"),
                "velocity_7d": meta.get("velocity_7d"),
            }
            dsp = meta["days_since_push"]
            if tool["is_archived"] or (dsp is not None and dsp > 180.0):
                if tool.get("trending"):
                    tool["trending"] = False
            tool["activity_status"] = classify_activity_status(
                is_archived=tool["is_archived"],
                days_since_push=dsp,
                stars_per_day=float(meta.get("effective_spd") or meta["stars_per_day"]),
                stars=tool["stars"],
                news_mentions_30d=mentions,
                has_github=True,
            )
            heat = compute_tool_heat_score(scoring_view)
        else:
            tool["stars"] = int(tool.get("stars") or 0)
            tool["stars_per_day"] = float(tool.get("stars_per_day") or 0.0)
            tool["days_since_push"] = tool.get("days_since_push")
            tool["is_archived"] = bool(tool.get("is_archived", False))
            has_gh = bool(slug) or tool["stars"] > 0
            tool["activity_status"] = classify_activity_status(
                is_archived=tool["is_archived"],
                days_since_push=tool["days_since_push"],
                stars_per_day=tool["stars_per_day"],
                stars=tool["stars"],
                news_mentions_30d=mentions,
                has_github=has_gh,
            )
            heat = compute_tool_heat_score(tool)

        tool["heat_score"] = heat
        tool["score"] = heat

    tools.sort(
        key=lambda t: (
            category_order.get(str(t.get("category") or ""), 999),
            1 if t.get("legacy") else 0,
            1 if t.get("is_archived") else 0,
            1 if t.get("is_directory") else 0,
            -int(t.get("heat_score") or 0),
            -float(t.get("stars_per_day") or 0.0),
            -int(t.get("stars") or 0),
            str(t.get("name") or "").lower(),
        )
    )

    with open(tools_path, "w", encoding="utf-8") as f:
        json.dump(tools, f, ensure_ascii=False, indent=2)

    avg = sum(t.get("heat_score", 0) for t in tools) / max(len(tools), 1)
    return f"更新 {len(tools)} 个工具动量热度分（匹配 GitHub 遥测 {gh_linked} 个，均分 {avg:.1f}）"


if __name__ == "__main__":
    configure_utf8_stdout()
    print(score_tools())
