#!/usr/bin/env python3
"""API 新闻采集 (HN 热门实时 / HuggingFace Daily Papers / Lobsters AI / V2EX)"""

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    from scripts.news_rss import strip_html, is_ai_related, prune_old_news
except ModuleNotFoundError:
    from news_rss import strip_html, is_ai_related, prune_old_news

try:
    import requests
except ImportError:
    requests = None

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
HEADERS = {
    "User-Agent": "AI-Hot-Bot/2.0 (https://aihot.bt199.com)",
}


def normalize_published(value):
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


def sort_key(item):
    return normalize_published(item.get("published") or "")


def collect_hn():
    """采集近 7 天高分 Hacker News AI 讨论（使用 search_by_date 避免抓回陈年旧帖）。"""
    items = []
    seen_ids = set()
    try:
        since_ts = int((datetime.now(timezone.utc) - timedelta(days=7)).timestamp())
        url = "https://hn.algolia.com/api/v1/search_by_date"
        source_conf = {"name": "Hacker News", "ai_only": False}
        for q in ("AI", "LLM", "Claude"):
            params = {
                "query": q,
                "tags": "story",
                "numericFilters": f"points>60,created_at_i>{since_ts}",
                "hitsPerPage": 12,
            }
            resp = requests.get(url, params=params, headers=HEADERS, timeout=15)
            resp.raise_for_status()
            data = resp.json()
            for hit in data.get("hits", []):
                oid = hit.get("objectID")
                if not oid or oid in seen_ids:
                    continue
                seen_ids.add(oid)
                title = strip_html(hit.get("title", ""))
                summary = strip_html(hit.get("story_text", "") or "")
                if not title or not is_ai_related(title, summary, source_conf):
                    continue
                items.append({
                    "id": f"hn-{oid}",
                    "title": title,
                    "url": hit.get("url") or f"https://news.ycombinator.com/item?id={oid}",
                    "source": "Hacker News",
                    "lang": "en",
                    "published": normalize_published(hit.get("created_at", "")),
                    "summary": summary or title,
                    "points": int(hit.get("points") or 0),
                    "collected_at": datetime.now().isoformat(),
                })
        print(f"  ✓ Hacker News API: {len(items)} 条高赞 AI 动态")
    except Exception as e:
        print(f"  ⚠️ HN 失败: {e}")
    return items


def collect_hf_daily_papers():
    """采集 HuggingFace Daily Papers 热门前沿论文（替换被 403 封禁的 Reddit）。"""
    items = []
    try:
        url = "https://huggingface.co/api/daily_papers"
        resp = requests.get(url, params={"limit": 15}, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        papers = resp.json()
        for entry in papers:
            paper = entry.get("paper") or {}
            pid = paper.get("id") or ""
            title = strip_html(entry.get("title") or paper.get("title") or "")
            summary = strip_html(entry.get("summary") or paper.get("summary") or "")
            upvotes = int(paper.get("upvotes") or 0)
            if not pid or not title or upvotes < 15:
                continue
            published = entry.get("publishedAt") or paper.get("publishedAt") or ""
            items.append({
                "id": f"hfpaper-{pid.replace('.', '-')}",
                "title": title,
                "url": f"https://huggingface.co/papers/{pid}",
                "source": "HF Daily Papers",
                "lang": "en",
                "published": normalize_published(published),
                "summary": summary[:300] if summary else title,
                "points": upvotes,
                "collected_at": datetime.now().isoformat(),
            })
        print(f"  ✓ HF Daily Papers: {len(items)} 篇高赞 AI 论文")
    except Exception as e:
        print(f"  ⚠️ HF Daily Papers 失败: {e}")
    return items


def collect_lobsters_ai():
    """采集 Lobsters AI 技术社区高信噪比工程讨论。"""
    items = []
    try:
        resp = requests.get("https://lobste.rs/t/ai.json", headers=HEADERS, timeout=15)
        resp.raise_for_status()
        source_conf = {"name": "Lobsters AI", "ai_only": True}
        for story in resp.json()[:15]:
            title = strip_html(story.get("title", ""))
            url = (story.get("url") or story.get("short_id_url") or "").strip()
            score = int(story.get("score") or 0)
            if not title or not url or score < 10:
                continue
            summary = strip_html(story.get("description_plain") or story.get("description") or "")
            if not is_ai_related(title, summary, source_conf):
                continue
            items.append({
                "id": f"lobsters-{story.get('short_id', '')}",
                "title": title,
                "url": url,
                "source": "Lobsters AI",
                "lang": "en",
                "published": normalize_published(story.get("created_at", "")),
                "summary": summary or title,
                "points": score,
                "collected_at": datetime.now().isoformat(),
            })
        print(f"  ✓ Lobsters AI: {len(items)} 条工程讨论")
    except Exception as e:
        print(f"  ⚠️ Lobsters AI 失败: {e}")
    return items


def collect_v2ex():
    items = []
    try:
        url = "https://www.v2ex.com/api/topics/hot.json"
        resp = requests.get(url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        source_conf = {"name": "V2EX", "ai_only": False}
        for topic in resp.json():
            title = strip_html(topic.get("title", ""))
            summary = strip_html(topic.get("content", "") or "")
            if is_ai_related(title, summary, source_conf):
                items.append({
                    "id": f"v2ex-{topic['id']}",
                    "title": title,
                    "title_zh": title,
                    "url": topic.get("url", ""),
                    "source": "V2EX",
                    "lang": "zh",
                    "published": normalize_published(topic.get("created", "")),
                    "summary": summary,
                    "ai_summary": (summary or title)[:120],
                    "collected_at": datetime.now().isoformat(),
                })
        print(f"  ✓ V2EX: {len(items)} 条中文社区讨论")
    except Exception as e:
        print(f"  ⚠️ V2EX 失败: {e}")
    return items


def collect_api_news():
    all_news = []
    all_news.extend(collect_hn())
    all_news.extend(collect_hf_daily_papers())
    all_news.extend(collect_lobsters_ai())
    all_news.extend(collect_v2ex())

    existing = []
    news_path = os.path.join(DATA_DIR, "news.json")
    if os.path.exists(news_path):
        with open(news_path, "r", encoding="utf-8") as f:
            existing = json.load(f)

    existing_ids = {n["id"] for n in existing if n.get("id")}
    new_items = [n for n in all_news if n["id"] not in existing_ids]

    combined = []
    seen_ids = set()
    for item in existing + new_items:
        item_id = item.get("id")
        if not item_id or item_id in seen_ids:
            continue
        title = strip_html(item.get("title", ""))
        summary = strip_html(item.get("summary", "") or item.get("ai_summary", ""))
        source_name = item.get("source", "API")
        ai_only = source_name in {"HF Daily Papers", "Lobsters AI", "OpenAI News", "DeepMind Blog", "HuggingFace Blog", "量子位", "TechCrunch AI", "The Verge AI", "VentureBeat AI", "The Decoder"}
        source_conf = {"name": source_name, "ai_only": ai_only}
        if not is_ai_related(title, summary, source_conf):
            continue
        item["title"] = title
        item["summary"] = summary
        combined.append(item)
        seen_ids.add(item_id)

    for item in combined:
        item["published"] = normalize_published(item.get("published") or "")

    combined.sort(key=sort_key, reverse=True)
    combined = prune_old_news(
        combined,
        archive_dropped=True,
        archive_dir=Path(DATA_DIR) / "news_archive",
    )

    with open(news_path, "w", encoding="utf-8") as f:
        json.dump(combined, f, ensure_ascii=False, indent=2)

    return f"{len(new_items)} 条新新闻 (总计 {len(combined)})"


if __name__ == "__main__":
    print(collect_api_news())
