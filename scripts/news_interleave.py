#!/usr/bin/env python3
"""新闻穿插排序 - 在有限时间窗内穿插来源，既避免同源刷屏又不让旧闻插队到今日新闻之前。"""

import json
import os

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
LOOKAHEAD_WINDOW = 12


def interleave_news():
    """按发布时间倒序为主，在局部滑动窗口内错开同来源新闻。"""
    news_path = os.path.join(DATA_DIR, "news.json")
    if not os.path.exists(news_path):
        return "无新闻数据"

    with open(news_path, "r", encoding="utf-8") as f:
        news = json.load(f)

    news.sort(key=lambda x: str(x.get("published") or x.get("collected_at") or ""), reverse=True)

    result = []
    remaining = list(news)

    while remaining:
        last_source = result[-1].get("source", "") if result else ""
        pick_idx = 0
        window = min(len(remaining), LOOKAHEAD_WINDOW)
        for i in range(window):
            if remaining[i].get("source", "") != last_source:
                pick_idx = i
                break
        result.append(remaining.pop(pick_idx))

    with open(news_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    sources = {}
    for n in result[:20]:
        s = n.get("source", "?")
        sources[s] = sources.get(s, 0) + 1

    return f"穿插完成: {len(result)} 条, Top20 来源分布: {sources}"


if __name__ == "__main__":
    print(interleave_news())
