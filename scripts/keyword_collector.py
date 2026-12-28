#!/usr/bin/env python3
"""实时关键词采集与 2026 高意图动态词引擎（含 14 天衰减、过时低质词黑名单与模型/工具动态合成）。"""

from __future__ import annotations

import json
import math
import re
import time
import urllib.error
from datetime import datetime
from pathlib import Path
from typing import Any

try:
    from scripts.common import (
        DATA_DIR as DEFAULT_DATA_DIR,
        ROOT,
        SH_TZ,
        configure_utf8_stdout,
        fetch_json,
        fetch_text,
        load_json,
        save_json,
        sh_now,
        sh_now_iso,
    )
except ImportError:
    from common import (
        DATA_DIR as DEFAULT_DATA_DIR,
        ROOT,
        SH_TZ,
        configure_utf8_stdout,
        fetch_json,
        fetch_text,
        load_json,
        save_json,
        sh_now,
        sh_now_iso,
    )

DATA_DIR = str(DEFAULT_DATA_DIR)
MODELS_LIVE_PATH = ROOT / "site" / "static" / "models-live.json"

HALF_LIFE_DAYS = 14.0
MAX_UNSEEN_DAYS = 45.0
MAX_DECAYED_COUNT = 25.0

SEED_KEYWORDS = (
    "大模型API价格",
    "大模型排名",
    "AI编程模型",
    "开源大模型",
    "MCP协议",
    "AI Agent框架",
    "Claude Code",
    "DeepSeek API",
    "Qwen模型",
    "Kimi API",
    "本地部署大模型",
    "国产大模型",
    "免费大模型API",
    "Cursor",
    "多模态大模型",
    "AI视频模型",
    "Ollama",
    "vLLM",
    "GLM模型",
    "MiniMax API",
)

AI_HOT_KEYWORDS = (
    "AI", "人工智能", "GPT", "大模型", "智能体", "Agent", "MCP",
    "ChatGPT", "Claude", "DeepSeek", "Gemini", "Qwen", "Kimi", "GLM", "MiniMax",
    "机器人", "开源模型", "芯片", "算力",
)

# 屏蔽过时的 2024 低意图泛词与垃圾联想词
BLOCKED_KEYWORDS = {
    "ai绘画",
    "ai绘画软件",
    "ai绘画免费图生图",
    "ai工具软件排名前十",
    "ai软件下载",
    "claude是哪家公司的",
    "ai绘画哪个软件效果最好",
    "ai绘画网站",
    "ai绘图",
    "ai画图",
    "ai教程",
    "ai软件",
    "ai工具",
    "ai网站",
    "ai平台",
    "免费ai",
    "ai替代",
    "ai聊天",
    "ai写作",
    "ai翻译",
    "ai助手",
    "ai搜索",
    "文心一言",
    "ai生成图片",
    "ai工具排名前十",
}

BLOCKED_KEYWORD_SUBSTRINGS = (
    "软件排名前十",
    "软件下载",
    "是哪家公司的",
    "哪个软件效果最好",
    "免费图生图",
    "一键脱衣",
    "破解版",
    "去水印",
)

BROWSER_HEADERS = {"User-Agent": "Mozilla/5.0"}


def is_blocked_keyword(keyword: str) -> bool:
    norm = re.sub(r"\s+", " ", str(keyword or "")).strip().lower()
    if not norm or len(norm) < 2 or len(norm) > 36:
        return True
    compact = norm.replace(" ", "")
    if norm in BLOCKED_KEYWORDS or compact in BLOCKED_KEYWORDS:
        return True
    return any(sub in compact for sub in BLOCKED_KEYWORD_SUBSTRINGS)


def _parse_iso(value: Any) -> datetime | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=SH_TZ)
    return dt


def apply_keyword_decay(
    existing: dict[str, dict[str, Any]],
    now_dt: datetime,
    half_life_days: float = HALF_LIFE_DAYS,
) -> dict[str, dict[str, Any]]:
    """对历史关键词执行 14 天半衰期衰减，清除过时低质词与长期未出现词，防止榜单永久冻结。"""
    decayed: dict[str, dict[str, Any]] = {}
    for kw, info in existing.items():
        if not isinstance(info, dict) or is_blocked_keyword(kw):
            continue
        last_dt = _parse_iso(info.get("last_seen")) or _parse_iso(info.get("first_seen"))
        age_days = max((now_dt - last_dt).total_seconds() / 86400.0, 0.0) if last_dt else 30.0
        if age_days > MAX_UNSEEN_DAYS:
            continue

        raw_count = float(info.get("decayed_score") if info.get("decayed_score") is not None else info.get("count", 1))
        # 对历史未衰减前累积到数百/上千的旧值做对数封顶归一化
        if raw_count > MAX_DECAYED_COUNT:
            raw_count = min(MAX_DECAYED_COUNT, 4.0 + math.log2(raw_count))
        factor = 0.5 ** (age_days / max(half_life_days, 1.0))
        new_score = round(raw_count * factor, 3)
        if new_score < 0.35 and not info.get("hot"):
            continue

        updated_info = dict(info)
        updated_info["count"] = max(1, int(round(new_score)))
        updated_info["decayed_score"] = new_score
        # 超过 7 天未再上热搜的词取消 hot 标记
        if updated_info.get("hot") and age_days > 7.0:
            updated_info["hot"] = False
        decayed[kw] = updated_info
    return decayed


def synthesize_dynamic_keywords(
    data_dir: Path,
    *,
    models_live_path: Path | None = None,
) -> tuple[list[str], list[str]]:
    """基于实时 models_curated.json / models-live.json / tools.json 动态合成高意图搜索词（零写死模型版本）。"""
    curated = load_json(data_dir / "models_curated.json", default={})
    curated_items = curated.get("items", []) if isinstance(curated, dict) else []
    live_path = models_live_path if models_live_path is not None else MODELS_LIVE_PATH
    live_payload = load_json(live_path, default={})
    live_models = live_payload.get("models", []) if isinstance(live_payload, dict) else []
    tools = load_json(data_dir / "tools.json", default=[])
    if not isinstance(tools, list):
        tools = []

    top_models = [m for m in curated_items if m.get("category") == "top" and m.get("name")]
    top_models_ranked = sorted(
        top_models,
        key=lambda m: (m.get("iq") or 0, str(m.get("freshness") or "")),
        reverse=True,
    )

    coding_models = [m for m in curated_items if m.get("category") == "coding" and m.get("name")]
    coding_models_ranked = sorted(
        coding_models,
        key=lambda m: (m.get("ca") or 0, str(m.get("freshness") or "")),
        reverse=True,
    )

    # 优先从实时模型库取最新高分国产模型，其次回退 curated
    cn_candidates = [
        m for m in live_models
        if m.get("cn") and m.get("n") and (m.get("iq") or 0) >= 30
    ]
    cn_candidates.sort(key=lambda m: (str(m.get("d") or ""), m.get("iq") or 0), reverse=True)
    if cn_candidates:
        newest_cn_name = str(cn_candidates[0]["n"]).strip()
    else:
        cn_curated = [m for m in curated_items if m.get("is_cn") and m.get("name")]
        cn_curated.sort(key=lambda m: str(m.get("freshness") or ""), reverse=True)
        newest_cn_name = str(cn_curated[0]["name"]).strip() if cn_curated else ""

    top1_name = str(top_models_ranked[0]["name"]).strip() if len(top_models_ranked) >= 1 else ""
    top2_name = str(top_models_ranked[1]["name"]).strip() if len(top_models_ranked) >= 2 else ""
    top_coding_name = str(coding_models_ranked[0]["name"]).strip() if coding_models_ranked else ""

    hot_candidates: list[str] = [
        "大模型 API 价格对比",
        "最新旗舰大模型排行",
    ]
    if top1_name and top2_name:
        hot_candidates.append(f"{top1_name} vs {top2_name}")
    if newest_cn_name:
        hot_candidates.append(f"{newest_cn_name} API 价格")
    hot_candidates.extend([
        "写代码最强模型",
        "免费大模型 API",
        "国产大模型直连",
        "开源大模型部署",
        "Claude Code",
        "MCP 协议",
        "AI Agent 框架",
    ])

    homepage_candidates: list[str] = list(hot_candidates)
    if top_coding_name:
        homepage_candidates.append(f"{top_coding_name} 编程评测")

    # 追加最新 30 天内上新的旗舰模型名（不含过长后缀）
    for lm in live_models[:8]:
        name = str(lm.get("n") or "").strip()
        if name and len(name) <= 24 and (lm.get("iq") or lm.get("ca")):
            homepage_candidates.append(name)

    # 追加高热一线工具（跳过过时与竞品导航站）
    hot_tools = [
        t for t in tools
        if isinstance(t, dict)
        and not t.get("legacy")
        and not t.get("is_directory")
        and t.get("link_status") != "dead"
        and int(t.get("heat_score") or t.get("score") or 0) >= 78
    ]
    hot_tools.sort(key=lambda t: (-int(t.get("heat_score") or t.get("score") or 0), -int(t.get("stars") or 0), str(t.get("name") or "")))
    for tool in hot_tools[:12]:
        tname = str(tool.get("name") or "").strip()
        if tname and len(tname) <= 20:
            homepage_candidates.append(tname)

    def _dedupe(items: list[str]) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for item in items:
            clean = re.sub(r"\s+", " ", item).strip()
            key = clean.lower()
            if not clean or key in seen or is_blocked_keyword(clean):
                continue
            seen.add(key)
            out.append(clean)
        return out

    return _dedupe(hot_candidates), _dedupe(homepage_candidates)


def get_baidu_suggestions(keyword: str) -> list[str]:
    """百度下拉联想词"""
    try:
        url = "https://suggestion.baidu.com/su"
        params = {"wd": keyword, "action": "opensearch", "cb": ""}
        body = fetch_text(url, params=params, headers=BROWSER_HEADERS, timeout=10.0)
        try:
            parsed = json.loads(body)
            if isinstance(parsed, list) and len(parsed) >= 2 and isinstance(parsed[1], list):
                return [str(x).strip() for x in parsed[1] if str(x).strip()]
        except json.JSONDecodeError:
            pass
        match = re.search(r"\[(.*?)\]", body)
        if match:
            return re.findall(r'"([^"]+)"', match.group(1))
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        print(f"  ⚠️ 百度下拉失败 [{keyword}]: {exc}")
    return []


def get_weibo_hot() -> list[str]:
    """微博热搜 AI 相关"""
    items: list[str] = []
    try:
        payload = fetch_json("https://weibo.com/ajax/side/hotSearch", headers=BROWSER_HEADERS, timeout=10.0)
        data = payload.get("data", {}).get("realtime", []) if isinstance(payload, dict) else []
        for item in data:
            word = str(item.get("word", "")).strip()
            if word and not is_blocked_keyword(word) and any(kw.lower() in word.lower() for kw in AI_HOT_KEYWORDS):
                items.append(word)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        print(f"  ⚠️ 微博热搜失败: {exc}")
    return items


def get_zhihu_hot() -> list[str]:
    """知乎热榜 AI 相关"""
    items: list[str] = []
    try:
        url = "https://www.zhihu.com/api/v3/feed/topstory/hot-lists/total?limit=50"
        payload = fetch_json(url, headers=BROWSER_HEADERS, timeout=10.0)
        data = payload.get("data", []) if isinstance(payload, dict) else []
        for item in data:
            title = str((item.get("target") or {}).get("title", "")).strip()
            if title and not is_blocked_keyword(title) and any(kw.lower() in title.lower() for kw in AI_HOT_KEYWORDS):
                items.append(title)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        print(f"  ⚠️ 知乎热榜失败: {exc}")
    return items


def collect_keywords(*, skip_network: bool = False) -> str:
    all_keywords: dict[str, dict[str, Any]] = {}
    now_dt = sh_now()
    now = sh_now_iso()

    if not skip_network:
        # 1. 百度下拉词
        print("  🔍 百度下拉词...")
        for seed in SEED_KEYWORDS:
            for sug in get_baidu_suggestions(seed):
                if is_blocked_keyword(sug):
                    continue
                if sug in all_keywords:
                    all_keywords[sug]["count"] = all_keywords[sug].get("count", 0) + 1
                else:
                    all_keywords[sug] = {
                        "source": "baidu_suggestion",
                        "seed": seed,
                        "first_seen": now,
                        "last_seen": now,
                        "count": 1,
                    }
            time.sleep(0.2)

        # 2. 微博热搜
        print("  📱 微博热搜...")
        for item in get_weibo_hot():
            all_keywords[item] = {
                "source": "weibo_hot",
                "first_seen": now,
                "last_seen": now,
                "count": 3,
                "hot": True,
            }

        # 3. 知乎热榜
        print("  📖 知乎热榜...")
        for item in get_zhihu_hot():
            all_keywords[item] = {
                "source": "zhihu_hot",
                "first_seen": now,
                "last_seen": now,
                "count": 3,
                "hot": True,
            }

    # 合并已有关键词并执行 14 天半衰期衰减
    data_dir = Path(DATA_DIR)
    kw_path = data_dir / "keywords.json"
    old_payload = load_json(kw_path, default={})
    raw_existing: dict[str, dict[str, Any]] = (
        old_payload.get("keywords", {}) if isinstance(old_payload, dict) else {}
    )
    existing = apply_keyword_decay(raw_existing, now_dt)

    for kw, info in all_keywords.items():
        if is_blocked_keyword(kw):
            continue
        if kw in existing:
            prev_score = float(existing[kw].get("decayed_score") or existing[kw].get("count") or 0)
            new_score = round(min(MAX_DECAYED_COUNT, prev_score + float(info.get("count", 1))), 3)
            existing[kw]["last_seen"] = now
            existing[kw]["decayed_score"] = new_score
            existing[kw]["count"] = max(1, int(round(new_score)))
            if info.get("hot"):
                existing[kw]["hot"] = True
        else:
            entry = dict(info)
            entry["decayed_score"] = float(entry.get("count", 1))
            existing[kw] = entry

    # 基于实时模型库与工具库动态合成高意图 2026 词
    synth_hot, synth_home = synthesize_dynamic_keywords(data_dir)
    for kw in synth_home[:16]:
        if kw not in existing:
            existing[kw] = {
                "source": "dynamic_catalog",
                "first_seen": now,
                "last_seen": now,
                "count": 5,
                "decayed_score": 5.0,
            }
        else:
            existing[kw]["last_seen"] = now
            existing[kw]["decayed_score"] = max(float(existing[kw].get("decayed_score") or 0), 5.0)
            existing[kw]["count"] = max(int(existing[kw].get("count") or 0), 5)

    live_hot_kws = [
        k for k, v in sorted(
            existing.items(),
            key=lambda kv: (kv[1].get("decayed_score", 0), kv[1].get("last_seen", "")),
            reverse=True,
        )
        if v.get("hot") and not is_blocked_keyword(k)
    ]

    top_kws = sorted(
        ((k, v) for k, v in existing.items() if not is_blocked_keyword(k)),
        key=lambda x: (x[1].get("decayed_score", x[1].get("count", 0)), x[1].get("last_seen", "")),
        reverse=True,
    )[:100]

    def _merge_unique(groups: list[list[str]], limit: int) -> list[str]:
        seen: set[str] = set()
        merged: list[str] = []
        for grp in groups:
            for item in grp:
                key = item.strip().lower()
                if not key or key in seen or is_blocked_keyword(item):
                    continue
                seen.add(key)
                merged.append(item.strip())
                if len(merged) >= limit:
                    return merged
        return merged

    display_hot_kws = _merge_unique(
        [live_hot_kws[:3], synth_hot, [item[0] for item in top_kws]],
        limit=10,
    )
    homepage_kws = _merge_unique(
        [display_hot_kws, synth_home, [item[0] for item in top_kws]],
        limit=20,
    )

    output = {
        "updated_at": now,
        "total_keywords": len(existing),
        "hot_keywords": display_hot_kws,
        "top_suggestions": top_kws,
        "keywords": existing,
    }
    save_json(kw_path, output)

    seo_data = {
        "updated_at": now,
        "homepage_keywords": homepage_kws,
        "hot_keywords": display_hot_kws,
    }
    save_json(data_dir / "seo.json", seo_data)

    return f"{len(all_keywords)} 个新关键词 (总计 {len(existing)}, 热点展示 {len(display_hot_kws)})"


if __name__ == "__main__":
    configure_utf8_stdout()
    print(collect_keywords())
