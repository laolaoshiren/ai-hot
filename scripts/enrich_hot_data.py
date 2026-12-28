#!/usr/bin/env python3
"""将 hot.json 中的新闻条目与 news.json 站内详情页精确关联（无写死历史规则，句界安全截断）。"""

from __future__ import annotations

import json
import re
from pathlib import Path

try:
    from scripts.common import (
        canonicalize_url,
        classify_news_tags,
        clean_summary_text,
        configure_utf8_stdout,
        fix_ai_translation_terms,
        truncate_sentence_zh,
    )
except ModuleNotFoundError:
    from common import (
        canonicalize_url,
        classify_news_tags,
        clean_summary_text,
        configure_utf8_stdout,
        fix_ai_translation_terms,
        truncate_sentence_zh,
    )

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
HOT_PATH = DATA_DIR / "hot.json"
NEWS_PATH = DATA_DIR / "news.json"


def norm(text: str) -> str:
    text = str(text or "").lower().strip()
    text = re.sub(r"^[^\w\u4e00-\u9fff]+", "", text)
    text = re.sub(r"[\W_]+", "", text)
    return text


def token_overlap(a: str, b: str) -> int:
    a_tokens = [x for x in re.split(r"[^a-z0-9\u4e00-\u9fff]+", a.lower()) if len(x) >= 2]
    b_tokens = [x for x in re.split(r"[^a-z0-9\u4e00-\u9fff]+", b.lower()) if len(x) >= 2]
    return len(set(a_tokens) & set(b_tokens))


def enrich_hot_data() -> str:
    if not HOT_PATH.exists() or not NEWS_PATH.exists():
        return "缺少 hot.json 或 news.json"

    hot = json.loads(HOT_PATH.read_text(encoding="utf-8"))
    news = json.loads(NEWS_PATH.read_text(encoding="utf-8"))

    news_by_id = {n.get("id"): n for n in news if n.get("id")}
    by_url = {canonicalize_url(n.get("url", "")): n for n in news if n.get("id") and n.get("url")}
    items = hot.get("items") or hot.get("top_20") or hot.get("hot_list") or []
    matched = 0

    for item in items:
        if item.get("type") != "news":
            continue
        candidate = None
        existing_id = item.get("news_id")
        if existing_id and existing_id in news_by_id:
            candidate = news_by_id[existing_id]
        canon = canonicalize_url(item.get("url", ""))
        if canon and not candidate:
            candidate = by_url.get(canon)
        if not candidate:
            item_title = norm(item.get("title_zh") or item.get("title"))
            raw_item_title = str(item.get("title_zh") or item.get("title") or "")
            best = None
            best_score = 0
            for n in news:
                raw_title = str(n.get("title") or "")
                raw_title_zh = str(n.get("title_zh") or "")
                t1 = norm(raw_title)
                t2 = norm(raw_title_zh)
                if item_title and ((t1 and (item_title in t1 or t1 in item_title)) or (t2 and (item_title in t2 or t2 in item_title))):
                    candidate = n
                    break
                score = max(token_overlap(raw_item_title, raw_title), token_overlap(raw_item_title, raw_title_zh))
                if score > best_score:
                    best = n
                    best_score = score
            if not candidate and best_score >= 3:
                candidate = best
        if candidate:
            cid = candidate.get("id")
            source_en = f"{candidate.get('title') or ''} {candidate.get('summary') or ''}"
            raw_summary = (
                clean_summary_text(candidate.get("ai_summary") or "")
                or clean_summary_text(candidate.get("summary_zh") or "")
                or clean_summary_text(candidate.get("summary") or "")
                or clean_summary_text(item.get("subtitle") or "")
            )
            clean_summary = truncate_sentence_zh(
                fix_ai_translation_terms(raw_summary, source_en=source_en),
                120,
            )
            clean_title_zh = fix_ai_translation_terms(
                candidate.get("title_zh") or candidate.get("title") or item.get("title", ""),
                source_en=source_en,
            )
            item["news_id"] = cid
            item["internal_url"] = f"https://aihot.bt199.com/news/{cid}/"
            item["ai_summary"] = clean_summary
            item["subtitle"] = clean_summary
            item["description"] = clean_summary
            item["title_zh"] = clean_title_zh
            item["title"] = clean_title_zh
            item["name"] = clean_title_zh
            item["tags"] = candidate.get("tags") or classify_news_tags(candidate, max_tags=2)
            matched += 1

    hot["items"] = items
    if "top_20" in hot:
        hot["top_20"] = items[:20]
    HOT_PATH.write_text(json.dumps(hot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return f"热点新闻站内化补全 {matched} 条"


if __name__ == "__main__":
    configure_utf8_stdout()
    print(enrich_hot_data())
