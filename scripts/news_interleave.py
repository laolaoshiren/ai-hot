#!/usr/bin/env python3
"""新闻穿插排序 - 在有限时间窗内穿插来源，既避免同源刷屏又不让旧闻插队到今日新闻之前。"""

from __future__ import annotations

import json
import os

try:
    from scripts.common import configure_utf8_stdout
except ModuleNotFoundError:
    from common import configure_utf8_stdout

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
LOOKAHEAD_WINDOW = 12


def interleave_news():
    """按发布时间倒序为主（同时间段优先 Tier-1），在局部滑动窗口内错开同来源新闻。"""
    news_path = os.path.join(DATA_DIR, "news.json")
    if not os.path.exists(news_path):
        return "无新闻数据"

    with open(news_path, "r", encoding="utf-8") as f:
        news = json.load(f)

    news.sort(
        key=lambda x: (
            str(x.get("published") or x.get("collected_at") or ""),
            -int(x.get("priority") or 3),
        ),
        reverse=True,
    )

    result = []
    remaining = list(news)

    while remaining:
        last_source = result[-1].get("source", "") if result else ""
        prev_source = result[-2].get("source", "") if len(result) >= 2 else ""
        pick_idx = 0
        window = min(len(remaining), LOOKAHEAD_WINDOW)
        # 优先挑选与最近两篇来源均不同的条目，退而求其次挑选与上一篇来源不同的条目
        found = False
        for i in range(window):
            src = remaining[i].get("source", "")
            if src != last_source and src != prev_source:
                pick_idx = i
                found = True
                break
        if not found:
            for i in range(window):
                if remaining[i].get("source", "") != last_source:
                    pick_idx = i
                    break
        result.append(remaining.pop(pick_idx))

    with open(news_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    sources: dict[str, int] = {}
    for n in result[:20]:
        s = n.get("source", "?")
        sources[s] = sources.get(s, 0) + 1

    return f"穿插完成: {len(result)} 条, Top20 来源分布: {sources}"


if __name__ == "__main__":
    configure_utf8_stdout()
    print(interleave_news())
