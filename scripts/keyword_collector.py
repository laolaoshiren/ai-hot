#!/usr/bin/env python3
"""实时关键词采集器 - 中文为主"""

from __future__ import annotations

import json
import re
import time
import urllib.error
from pathlib import Path
from typing import Any

try:
    from scripts.common import (
        DATA_DIR as DEFAULT_DATA_DIR,
        configure_utf8_stdout,
        fetch_json,
        fetch_text,
        load_json,
        save_json,
        sh_now_iso,
    )
except ImportError:
    from common import (
        DATA_DIR as DEFAULT_DATA_DIR,
        configure_utf8_stdout,
        fetch_json,
        fetch_text,
        load_json,
        save_json,
        sh_now_iso,
    )

DATA_DIR = str(DEFAULT_DATA_DIR)

SEED_KEYWORDS = (
    "AI工具", "AI软件", "AI网站", "AI平台",
    "AI写作", "AI绘画", "AI编程", "AI视频", "AI音乐", "AI翻译",
    "AI办公", "AI设计", "AI搜索", "AI聊天",
    "ChatGPT", "Claude", "DeepSeek", "大模型",
    "文心一言", "通义千问", "豆包", "Kimi",
    "AI Agent", "AI智能体", "AI助手",
    "免费AI", "AI替代", "AI教程",
    "Claude Code", "Cursor", "Copilot",
)

AI_HOT_KEYWORDS = (
    "AI", "人工智能", "GPT", "大模型", "智能", "算法",
    "ChatGPT", "Claude", "DeepSeek", "机器人", "深度学习", "机器学习",
)

BROWSER_HEADERS = {"User-Agent": "Mozilla/5.0"}


def get_baidu_suggestions(keyword: str) -> list[str]:
    """百度下拉联想词"""
    try:
        url = "https://suggestion.baidu.com/su"
        params = {"wd": keyword, "action": "opensearch", "cb": ""}
        body = fetch_text(url, params=params, headers=BROWSER_HEADERS, timeout=10.0)
        # 优先按标准 OpenSearch JSON 解析: ["keyword", ["sug1", "sug2", ...]]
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
            word = str(item.get("word", ""))
            if any(kw in word for kw in AI_HOT_KEYWORDS):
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
            title = str((item.get("target") or {}).get("title", ""))
            if any(kw in title for kw in AI_HOT_KEYWORDS):
                items.append(title)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        print(f"  ⚠️ 知乎热榜失败: {exc}")
    return items


def collect_keywords() -> str:
    all_keywords: dict[str, dict[str, Any]] = {}
    now = sh_now_iso()

    # 1. 百度下拉词
    print("  🔍 百度下拉词...")
    for seed in SEED_KEYWORDS:
        for sug in get_baidu_suggestions(seed):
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
        time.sleep(0.3)

    # 2. 微博热搜
    print("  📱 微博热搜...")
    for item in get_weibo_hot():
        all_keywords[item] = {
            "source": "weibo_hot",
            "first_seen": now,
            "last_seen": now,
            "hot": True,
        }

    # 3. 知乎热榜
    print("  📖 知乎热榜...")
    for item in get_zhihu_hot():
        all_keywords[item] = {
            "source": "zhihu_hot",
            "first_seen": now,
            "last_seen": now,
            "hot": True,
        }

    # 合并已有关键词
    data_dir = Path(DATA_DIR)
    kw_path = data_dir / "keywords.json"
    old_payload = load_json(kw_path, default={})
    existing: dict[str, dict[str, Any]] = (
        old_payload.get("keywords", {}) if isinstance(old_payload, dict) else {}
    )

    for kw, info in all_keywords.items():
        if kw in existing:
            existing[kw]["last_seen"] = now
            existing[kw]["count"] = existing[kw].get("count", 0) + info.get("count", 0)
            if info.get("hot"):
                existing[kw]["hot"] = True
        else:
            existing[kw] = info

    hot_kws = [k for k, v in existing.items() if v.get("hot")]
    top_kws = sorted(
        existing.items(),
        key=lambda x: x[1].get("count", 0),
        reverse=True,
    )[:100]

    # 如果微博/知乎没有抓到可用热点，就回退到百度下拉中的高频真实搜索词
    display_hot_kws = hot_kws[:10]
    if not display_hot_kws:
        display_hot_kws = [item[0] for item in top_kws[:10]]

    output = {
        "updated_at": now,
        "total_keywords": len(existing),
        "hot_keywords": display_hot_kws,
        "top_suggestions": top_kws,
        "keywords": existing,
    }
    save_json(kw_path, output)

    # 同时输出 SEO 数据供 Hugo 使用
    seo_data = {
        "updated_at": now,
        "homepage_keywords": [item[0] for item in top_kws[:20]],
        "hot_keywords": display_hot_kws,
    }
    save_json(data_dir / "seo.json", seo_data)

    return f"{len(all_keywords)} 个新关键词 (总计 {len(existing)}, 热点展示 {len(display_hot_kws)})"


if __name__ == "__main__":
    configure_utf8_stdout()
    print(collect_keywords())
