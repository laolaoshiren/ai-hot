#!/usr/bin/env python3
"""为 news.json 提取正文：按优先级（官方 AI 实验室优先）抓取，跳过已知 WAF/SPA 域名，支持失败冷却。"""

from __future__ import annotations

import json
import re
import urllib.parse
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests
import trafilatura
from bs4 import BeautifulSoup
from readability import Document

try:
    from scripts.common import AD_PATTERNS, configure_utf8_stdout
    from scripts.news_rss import RETIRED_NOISY_SOURCES, parse_news_datetime
except ModuleNotFoundError:
    from common import AD_PATTERNS, configure_utf8_stdout
    from news_rss import RETIRED_NOISY_SOURCES, parse_news_datetime

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
NEWS_PATH = DATA_DIR / "news.json"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
}

TEXT_MIN_LEN = 280
EXTRACT_RETRY_HOURS = 24
SKIP_EXTRACT_DOMAINS: tuple[str, ...] = ("oschina.net", "leiphone.com")

_AD_LINE_REGEXES = tuple(re.compile(pat, re.I) for pat in AD_PATTERNS)


def clean_text(text: str) -> str:
    text = "" if text is None else str(text)
    text = text.replace("\r", " ")
    text = re.sub(r"#欢迎关注.*$", "", text, flags=re.S)
    lines: list[str] = []
    for raw_line in text.splitlines():
        line = re.sub(r"[ \t]+", " ", raw_line).strip()
        if not line:
            lines.append("")
            continue
        if any(rx.search(line) for rx in _AD_LINE_REGEXES):
            continue
        lines.append(line)
    joined = "\n".join(lines)
    joined = re.sub(r"\n\s*\n+", "\n\n", joined)
    return joined.strip()


def strip_text(text: str) -> str:
    text = clean_text(text)
    return re.sub(r"\s+", " ", text).strip()


def readability_extract(html: str) -> str:
    try:
        doc = Document(html)
        summary_html = doc.summary()
        text = BeautifulSoup(summary_html, "html.parser").get_text("\n", strip=True)
        return clean_text(text)
    except Exception:
        return ""


def trafilatura_extract(html: str) -> str:
    try:
        text = (
            trafilatura.extract(
                html,
                include_comments=False,
                include_tables=False,
                favor_precision=True,
            )
            or ""
        )
        return clean_text(text)
    except Exception:
        return ""


def choose_best_text(a: str, b: str) -> str:
    a = clean_text(a)
    b = clean_text(b)
    if len(b) >= len(a):
        return b
    return a


def is_skip_domain(url: str) -> bool:
    try:
        host = urllib.parse.urlsplit(str(url or "")).netloc.lower()
    except ValueError:
        return False
    return any(host == dom or host.endswith("." + dom) for dom in SKIP_EXTRACT_DOMAINS)


def extract_article(url: str, *, session: requests.Session | None = None) -> dict[str, Any]:
    client = session or requests
    resp = client.get(url, headers=HEADERS, timeout=(6, 15))
    resp.raise_for_status()
    html = resp.text
    read_text = readability_extract(html)
    traf_text = trafilatura_extract(html)
    best = choose_best_text(read_text, traf_text)
    return {
        "content_text": best,
        "content_source": "trafilatura" if len(traf_text) >= len(read_text) else "readability",
        "content_chars": len(best),
    }


def _extract_deferred(item: dict[str, Any], now: datetime) -> bool:
    raw = str(item.get("extract_retry_after") or "").strip()
    if not raw:
        return False
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return False
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt > now


def should_extract(item: dict[str, Any], now: datetime | None = None) -> bool:
    if item.get("skip_extract"):
        return False
    if str(item.get("source") or "") in RETIRED_NOISY_SOURCES:
        return False
    url = str(item.get("url") or "")
    if not url.startswith("http"):
        return False
    if is_skip_domain(url):
        return False
    existing = strip_text(item.get("content_text") or "")
    if len(existing) >= TEXT_MIN_LEN:
        return False
    if _extract_deferred(item, now or datetime.now(timezone.utc)):
        return False
    return True


def _extract_sort_key(item: dict[str, Any]) -> tuple[int, float]:
    prio = int(item.get("priority") or 3)
    dt = parse_news_datetime(item.get("published")) or parse_news_datetime(item.get("collected_at"))
    ts = dt.timestamp() if dt is not None else 0.0
    return (prio, -ts)


def extract_news_content(limit: int = 36) -> str:
    if not NEWS_PATH.exists():
        return "news.json 不存在"

    news = json.loads(NEWS_PATH.read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc)
    changed = 0
    attempted = 0
    failed = 0

    candidates = [item for item in news if isinstance(item, dict) and should_extract(item, now=now)]
    candidates.sort(key=_extract_sort_key)

    session = requests.Session()
    session.headers.update(HEADERS)

    for item in candidates[:limit]:
        attempted += 1
        try:
            result = extract_article(item["url"], session=session)
            if result["content_chars"] >= TEXT_MIN_LEN:
                item["content_text"] = result["content_text"]
                item["content_source"] = result["content_source"]
                item["content_chars"] = result["content_chars"]
                item.pop("extract_error", None)
                item.pop("extract_retry_after", None)
                changed += 1
            else:
                item["extract_retry_after"] = (now + timedelta(hours=EXTRACT_RETRY_HOURS)).isoformat(timespec="seconds")
        except Exception as e:
            item["extract_error"] = str(e)[:180]
            item["extract_retry_after"] = (now + timedelta(hours=EXTRACT_RETRY_HOURS)).isoformat(timespec="seconds")
            failed += 1

    NEWS_PATH.write_text(json.dumps(news, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return f"尝试 {attempted} 条（优先级排序），成功提取 {changed} 条正文，失败 {failed} 条"


if __name__ == "__main__":
    configure_utf8_stdout()
    print(extract_news_content())
