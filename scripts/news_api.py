#!/usr/bin/env python3
"""API 新闻采集 v5 - 仅保留高信噪比 HuggingFace Daily Papers（永久移除 HN/V2EX/Lobsters 社区噪音）"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

try:
    from scripts.common import (
        SH_TZ,
        clean_summary_text,
        configure_utf8_stdout,
        truncate_sentence_zh,
    )
    from scripts.news_archive import archive_items
    from scripts.news_rss import (
        RETIRED_NOISY_SOURCES,
        RSS_FULLTEXT_MIN_CHARS,
        RSS_SOURCES,
        dedupe_news_items,
        is_ai_related,
        prune_old_news,
        sanitize_news_item_fields,
        strip_html,
    )
except ModuleNotFoundError:
    from common import (
        SH_TZ,
        clean_summary_text,
        configure_utf8_stdout,
        truncate_sentence_zh,
    )
    from news_archive import archive_items
    from news_rss import (
        RETIRED_NOISY_SOURCES,
        RSS_FULLTEXT_MIN_CHARS,
        RSS_SOURCES,
        dedupe_news_items,
        is_ai_related,
        prune_old_news,
        sanitize_news_item_fields,
        strip_html,
    )

try:
    import requests
except ImportError:
    requests = None

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
HEADERS = {
    "User-Agent": "AI-Hot-Bot/4.0 (https://aihot.bt199.com)",
    "Accept": "application/json",
}

HF_PAPERS_LIMIT = 50
HF_PAPERS_MIN_UPVOTES = 15
HF_PAPERS_TOP_N = 8


def normalize_published(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value, tz=timezone.utc).replace(tzinfo=None).isoformat()
        except Exception:
            return str(value)
    text = str(value).strip()
    if text.isdigit():
        try:
            return datetime.fromtimestamp(int(text), tz=timezone.utc).replace(tzinfo=None).isoformat()
        except Exception:
            return text
    return text


def sort_key(item: dict[str, Any]) -> str:
    return normalize_published(item.get("published") or "")


def _fetch_hf_papers_json(limit: int = HF_PAPERS_LIMIT, timeout=(5, 12), retries: int = 1) -> list[dict[str, Any]]:
    global requests
    if requests is None:
        import requests as _requests
        requests = _requests

    url = "https://huggingface.co/api/daily_papers"
    session = requests.Session()
    session.headers.update(HEADERS)
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            resp = session.get(url, params={"limit": limit}, timeout=timeout)
            if resp.status_code >= 500 and attempt < retries:
                time.sleep(0.8)
                continue
            resp.raise_for_status()
            data = resp.json()
            return data if isinstance(data, list) else []
        except Exception as exc:
            last_exc = exc
            is_retryable = isinstance(exc, (requests.exceptions.ConnectionError, requests.exceptions.Timeout))
            if attempt < retries and is_retryable:
                time.sleep(0.8)
                continue
            raise
    if last_exc is not None:
        raise last_exc
    return []


def collect_hf_daily_papers(
    limit: int = HF_PAPERS_LIMIT,
    min_upvotes: int = HF_PAPERS_MIN_UPVOTES,
    top_n: int = HF_PAPERS_TOP_N,
) -> list[dict[str, Any]]:
    """采集 HuggingFace Daily Papers 热门前沿论文：拉取 50 篇，按 upvotes 降序取 >=15 赞的 Top 8。"""
    candidates: list[dict[str, Any]] = []
    try:
        papers = _fetch_hf_papers_json(limit=limit)
        now_str = datetime.now(SH_TZ).replace(tzinfo=None).isoformat()
        for entry in papers:
            if not isinstance(entry, dict):
                continue
            paper = entry.get("paper") or {}
            pid = str(paper.get("id") or "").strip()
            title = strip_html(entry.get("title") or paper.get("title") or "")
            raw_abstract = clean_summary_text(entry.get("summary") or paper.get("summary") or "")
            upvotes = int(paper.get("upvotes") or 0)
            if not pid or not title or upvotes < min_upvotes:
                continue
            published = entry.get("publishedAt") or paper.get("publishedAt") or ""
            summary = truncate_sentence_zh(raw_abstract, 300) if raw_abstract else title
            record: dict[str, Any] = {
                "id": f"hfpaper-{pid.replace('.', '-')}",
                "title": title,
                "url": f"https://huggingface.co/papers/{pid}",
                "source": "HF Daily Papers",
                "lang": "en",
                "priority": 1,
                "published": normalize_published(published),
                "summary": summary,
                "points": upvotes,
                "tags": ["大模型发布", "开源权重"],
                "collected_at": now_str,
            }
            if len(raw_abstract) >= RSS_FULLTEXT_MIN_CHARS:
                record["content_text"] = raw_abstract
                record["content_source"] = "hf_api"
                record["content_chars"] = len(raw_abstract)
            candidates.append(record)

        candidates.sort(key=lambda x: (-int(x.get("points") or 0), x.get("published") or ""))
        picked = candidates[:top_n]
        print(f"  ✓ HF Daily Papers: {len(picked)} 篇高赞 AI 论文（候选 {len(candidates)} 篇，阈值 >= {min_upvotes} 赞）")
        return picked
    except Exception as e:
        print(f"  ⚠️ HF Daily Papers 失败: {e}")
        return []


def collect_api_news() -> str:
    all_news = collect_hf_daily_papers()

    existing: list[dict[str, Any]] = []
    news_path = os.path.join(DATA_DIR, "news.json")
    if os.path.exists(news_path):
        with open(news_path, "r", encoding="utf-8") as f:
            existing = json.load(f)

    existing_ids = {n["id"] for n in existing if isinstance(n, dict) and n.get("id")}
    new_items = [n for n in all_news if n["id"] not in existing_ids]

    source_map = {s["name"]: s for s in RSS_SOURCES}
    source_map["HF Daily Papers"] = {"name": "HF Daily Papers", "lang": "en", "priority": 1, "ai_only": True, "official_ai": True}

    combined: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for raw_item in existing + new_items:
        item = dict(raw_item)
        item_id = item.get("id")
        if not item_id or item_id in seen_ids:
            continue
        source_name = str(item.get("source") or "API")
        if source_name in RETIRED_NOISY_SOURCES:
            continue
        source_conf = source_map.get(source_name, {"name": source_name, "ai_only": False, "priority": int(item.get("priority") or 2)})
        sanitize_news_item_fields(item, source_conf)
        if source_name == "HF Daily Papers":
            item["tags"] = ["大模型发布", "开源权重"]
        filter_blob = item.get("summary") or item.get("ai_summary") or str(item.get("content_text") or "")[:600]
        if not is_ai_related(item.get("title", ""), filter_blob, source_conf):
            continue
        item["published"] = normalize_published(item.get("published") or "")
        combined.append(item)
        seen_ids.add(item_id)

    combined, _ = dedupe_news_items(combined)
    combined.sort(key=sort_key, reverse=True)

    archive_dir = Path(DATA_DIR) / "news_archive"
    combined = prune_old_news(
        combined,
        archive_dropped=True,
        archive_dir=archive_dir,
    )

    # 零 404 核心保证：所有移出活跃窗口的旧条目均先归档
    kept_ids = {x.get("id") for x in combined if x.get("id")}
    removed_existing = [item for item in existing if isinstance(item, dict) and item.get("id") and item["id"] not in kept_ids]
    if removed_existing:
        archived_removed = archive_items(removed_existing, archive_dir=archive_dir)
        if archived_removed > 0:
            print(f"  📦 零 404 永久归档 {archived_removed} 条被移出的历史活跃新闻")

    with open(news_path, "w", encoding="utf-8") as f:
        json.dump(combined, f, ensure_ascii=False, indent=2)

    return f"{len(new_items)} 篇 HF 论文新入库 (总计 {len(combined)})"


if __name__ == "__main__":
    configure_utf8_stdout()
    print(collect_api_news())
