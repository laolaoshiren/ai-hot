#!/usr/bin/env python3
"""新闻文章增强 v5：优先级队列 + 合并译文防429退避 + 术语纠偏 + 句界截断 + 7类主题标签 + 零占位符。"""

from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

try:
    from scripts.common import (
        AD_PATTERNS,
        AI_TERM_FIXES,
        PLACEHOLDER_SUMMARIES,
        TOPIC_TAGS,
        classify_news_tags,
        clean_line,
        clean_summary_text,
        configure_utf8_stdout,
        fix_ai_translation_terms,
        is_placeholder_summary,
        strip_media_boilerplate,
        truncate_sentence_zh,
        zh_ratio,
    )
    from scripts.news_rss import derive_zh_ai_summary, parse_news_datetime
except ModuleNotFoundError:
    from common import (
        AD_PATTERNS,
        AI_TERM_FIXES,
        PLACEHOLDER_SUMMARIES,
        TOPIC_TAGS,
        classify_news_tags,
        clean_line,
        clean_summary_text,
        configure_utf8_stdout,
        fix_ai_translation_terms,
        is_placeholder_summary,
        strip_media_boilerplate,
        truncate_sentence_zh,
        zh_ratio,
    )
    from news_rss import derive_zh_ai_summary, parse_news_datetime

ROOT = Path(__file__).resolve().parents[1]
NEWS_PATH = ROOT / "data" / "news.json"
TRANSLATE_CHUNK_CHARS = 3800
TRANSLATION_RETRY_HOURS = 12
MAX_CONSECUTIVE_FAILURES = 5
TRANSLATE_MIN_INTERVAL = 0.35
HTTP_429_BACKOFFS = (1.5, 3.0, 6.0)
MYMEMORY_MAX_BYTES = 450
MYMEMORY_EMAIL = "bot@aihot.bt199.com"

_LAST_TRANSLATE_TS = 0.0
_GOOGLE_RATE_LIMITED_UNTIL = 0.0
_AD_LINE_REGEXES = tuple(re.compile(pat, re.I) for pat in AD_PATTERNS)
_BROKEN_ASCII_TAIL_RE = re.compile(r"[A-Za-z0-9《「（(]…$")


def clean_content_text(text: str) -> str:
    text = str(text or "")
    text = re.sub(r"#欢迎关注.*$", "", text, flags=re.S)
    lines = [clean_line(x) for x in text.splitlines()]
    kept = []
    for line in lines:
        if not line:
            continue
        if any(rx.search(line) for rx in _AD_LINE_REGEXES):
            continue
        if is_placeholder_summary(line):
            continue
        if line.startswith("< img") or line.startswith("img "):
            continue
        kept.append(line)
    return "\n".join(kept).strip()


def take_excerpt(text: str, max_paras: int = 12) -> str:
    paras = [clean_line(x) for x in text.splitlines() if clean_line(x)]
    return "\n".join(paras[:max_paras]).strip()


def strip_urls(text: str) -> str:
    """移除文本中的 URL，避免翻译 API 把 URL 和中文粘在一起返回。"""
    return re.sub(r"https?://\S+", "", str(text or "")).strip()


def _split_mymemory_segments(text: str, max_bytes: int = MYMEMORY_MAX_BYTES) -> list[str]:
    """按段落与句界把文本切分为不超过 MyMemory 单次字节上限的片段。"""
    segments: list[str] = []
    for para in text.split("\n"):
        para = para.strip()
        if not para:
            segments.append("")
            continue
        if len(para.encode("utf-8")) <= max_bytes:
            segments.append(para)
            continue
        # 按句号/问号/感叹号或空格安全切分
        words = re.split(r"(?<=[.!?])\s+", para)
        buf = ""
        for part in words:
            candidate = f"{buf} {part}".strip() if buf else part
            if len(candidate.encode("utf-8")) <= max_bytes:
                buf = candidate
                continue
            if buf:
                segments.append(buf)
                buf = ""
            if len(part.encode("utf-8")) <= max_bytes:
                buf = part
            else:
                # 极长单句按单词切分
                cur = ""
                for word in part.split(" "):
                    cand2 = f"{cur} {word}".strip() if cur else word
                    if len(cand2.encode("utf-8")) <= max_bytes:
                        cur = cand2
                    else:
                        if cur:
                            segments.append(cur)
                        cur = word[:200]
                if cur:
                    buf = cur
        if buf:
            segments.append(buf)
    return segments


def _translate_via_mymemory(text: str, source: str = "en", target: str = "zh-CN") -> str:
    """Google 触发 HTTP 429 时的免费 stdlib 备用翻译通道（MyMemory，自动分块保持段落结构）。"""
    global _LAST_TRANSLATE_TS
    out_parts: list[str] = []
    for seg in _split_mymemory_segments(text):
        if seg == "":
            out_parts.append("")
            continue
        elapsed = time.monotonic() - _LAST_TRANSLATE_TS
        if _LAST_TRANSLATE_TS > 0 and elapsed < TRANSLATE_MIN_INTERVAL:
            time.sleep(TRANSLATE_MIN_INTERVAL - elapsed)
        query = urllib.parse.urlencode(
            {
                "q": seg,
                "langpair": f"{source}|{target}",
                "de": MYMEMORY_EMAIL,
            }
        )
        req = urllib.request.Request(
            f"https://api.mymemory.translated.net/get?{query}",
            headers={"User-Agent": "AI-Hot-Bot/4.0 (https://aihot.bt199.com)"},
        )
        _LAST_TRANSLATE_TS = time.monotonic()
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if data.get("quotaFinished") or int(data.get("responseStatus") or 0) == 429:
            raise RuntimeError("MyMemory 每日免费配额已用尽")
        translated = str((data.get("responseData") or {}).get("translatedText") or "").strip()
        if not translated or translated.upper().startswith("MYMEMORY WARNING:"):
            raise RuntimeError(f"MyMemory 返回异常: {translated[:120]}")
        out_parts.append(translated)
    return "\n".join(out_parts).strip()


def translate(text: str, source: str = "en", target: str = "zh-CN") -> str:
    """调用 Google 翻译端点：0.35s 节流 + HTTP 429 指数退避 (1.5s/3s/6s) + 限流时自动切换 MyMemory 备用通道。"""
    global _LAST_TRANSLATE_TS, _GOOGLE_RATE_LIMITED_UNTIL
    cleaned_input = strip_urls((text or "").strip())
    if not cleaned_input:
        return ""

    payload = urllib.parse.urlencode(
        {
            "client": "gtx",
            "sl": source,
            "tl": target,
            "dt": "t",
            "q": cleaned_input,
        }
    ).encode("utf-8")

    last_exc: Exception | None = None
    google_rate_limited = time.monotonic() < _GOOGLE_RATE_LIMITED_UNTIL

    if not google_rate_limited:
        for attempt in range(len(HTTP_429_BACKOFFS) + 1):
            elapsed = time.monotonic() - _LAST_TRANSLATE_TS
            if _LAST_TRANSLATE_TS > 0 and elapsed < TRANSLATE_MIN_INTERVAL:
                time.sleep(TRANSLATE_MIN_INTERVAL - elapsed)

            request = urllib.request.Request(
                "https://translate.googleapis.com/translate_a/single",
                data=payload,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
            )
            try:
                _LAST_TRANSLATE_TS = time.monotonic()
                with urllib.request.urlopen(request, timeout=20) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                raw = "".join(part[0] for part in data[0] if part and part[0]).strip()
                return fix_ai_translation_terms(raw, source_en=cleaned_input) if target.lower().startswith("zh") else raw
            except urllib.error.HTTPError as exc:
                last_exc = exc
                if exc.code in (429, 503):
                    if attempt < len(HTTP_429_BACKOFFS):
                        time.sleep(HTTP_429_BACKOFFS[attempt])
                        continue
                    google_rate_limited = True
                    _GOOGLE_RATE_LIMITED_UNTIL = time.monotonic() + 300.0
                    break
                raise
            except Exception as exc:
                last_exc = exc
                if attempt < 1:
                    time.sleep(1.0)
                    continue
                raise

    if google_rate_limited:
        raw_fallback = _translate_via_mymemory(cleaned_input, source=source, target=target)
        return (
            fix_ai_translation_terms(raw_fallback, source_en=cleaned_input)
            if target.lower().startswith("zh")
            else raw_fallback
        )

    if last_exc is not None:
        raise last_exc
    return ""


def looks_chinese(text: str) -> bool:
    text = str(text or "").strip()
    zh = sum("\u4e00" <= ch <= "\u9fff" for ch in text)
    return zh >= 2 and zh_ratio(text) >= 0.15


def looks_chinese_body(text: str) -> bool:
    text = str(text or "").strip()
    zh = sum("\u4e00" <= ch <= "\u9fff" for ch in text)
    return zh >= 4 and zh_ratio(text) >= 0.35


def content_fingerprint(text: str) -> str:
    normalized = clean_content_text(text)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:16]


def retry_is_deferred(item: dict[str, Any], now: datetime | None = None) -> bool:
    raw = str(item.get("translation_retry_after") or "").strip()
    if not raw:
        return False
    try:
        retry_after = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return False
    if retry_after.tzinfo is None:
        retry_after = retry_after.replace(tzinfo=timezone.utc)
    now = now or datetime.now(timezone.utc)
    return retry_after > now


def _split_long_line(line: str, max_chars: int) -> list[str]:
    parts = []
    remaining = line.strip()
    while len(remaining) > max_chars:
        window = remaining[: max_chars + 1]
        cut = -1
        for separator in (". ", "? ", "! ", "; ", ", ", " "):
            index = window.rfind(separator, max_chars // 2)
            if index > cut:
                cut = index + len(separator)
        if cut <= 0:
            cut = max_chars
        parts.append(remaining[:cut].strip())
        remaining = remaining[cut:].strip()
    if remaining:
        parts.append(remaining)
    return parts


def split_translation_chunks(text: str, max_chars: int = TRANSLATE_CHUNK_CHARS) -> list[str]:
    """按段落聚合正文，确保每个翻译请求不超过服务端文本上限。"""
    if max_chars < 100:
        raise ValueError("max_chars 不能小于 100")

    lines = [clean_line(line) for line in clean_content_text(text).splitlines() if clean_line(line)]
    segments = []
    for line in lines:
        if len(line) > max_chars:
            segments.extend(_split_long_line(line, max_chars))
        else:
            segments.append(line)

    chunks = []
    current: list[str] = []
    current_len = 0
    for segment in segments:
        added_len = len(segment) + (1 if current else 0)
        if current and current_len + added_len > max_chars:
            chunks.append("\n".join(current))
            current = []
            current_len = 0
        current.append(segment)
        current_len += len(segment) + (1 if len(current) > 1 else 0)
    if current:
        chunks.append("\n".join(current))
    return chunks


def translate_content(text: str, max_chars: int = TRANSLATE_CHUNK_CHARS, retries: int = 2) -> str:
    """分块翻译正文并保留块之间的段落边界，同时应用基于原文的术语纠偏。"""
    translated_chunks = []
    for chunk in split_translation_chunks(text, max_chars=max_chars):
        last_error: Exception | None = None
        translated = ""
        for attempt in range(max(retries, 1)):
            try:
                raw_out = translate(chunk)
                fixed_out = fix_ai_translation_terms(raw_out, source_en=chunk)
                candidate = clean_content_text(fixed_out)
                if candidate and looks_chinese_body(candidate):
                    translated = candidate
                    break
                last_error = RuntimeError("翻译结果为空或仍不是中文")
            except Exception as exc:
                last_error = exc
            if attempt + 1 < max(retries, 1):
                time.sleep(0.4 * (attempt + 1))
        if not translated:
            raise RuntimeError(f"正文翻译失败: {last_error}")
        translated_chunks.append(translated)

    result = "\n".join(translated_chunks).strip()
    if result and not looks_chinese_body(result):
        raise RuntimeError("正文翻译结果未通过中文检测")
    return result


def shorten_zh(text: str, limit: int = 80) -> str:
    """句界/从句边界安全截断中文摘要，杜绝腰斩英文词或未闭合书名号。"""
    return truncate_sentence_zh(text, limit)


def _priority_sort_key(item: dict[str, Any]) -> tuple[int, float]:
    prio = int(item.get("priority") or 3)
    dt = parse_news_datetime(item.get("published")) or parse_news_datetime(item.get("collected_at"))
    ts = dt.timestamp() if dt is not None else 0.0
    return (prio, -ts)


def _repair_truncated_ai_summary(ai_summary: str, summary_zh: str, limit: int = 115) -> str:
    """修复旧数据中因 [:80]/[:120] 硬截断造成的残词（如 《Claude Fab…）。"""
    clean_ai = clean_summary_text(ai_summary)
    clean_sum_zh = clean_summary_text(summary_zh)
    if clean_sum_zh and looks_chinese(clean_sum_zh):
        if (not clean_ai) or _BROKEN_ASCII_TAIL_RE.search(clean_ai) or len(clean_ai) > 140:
            return truncate_sentence_zh(clean_sum_zh, limit)
    if clean_ai and _BROKEN_ASCII_TAIL_RE.search(clean_ai):
        # 去掉末尾截断的半个英文词或未闭合符号，回到上一个安全停顿
        trimmed = re.sub(r"[A-Za-z0-9._-]*…$", "", clean_ai).rstrip("《「『（(“，、：；,; ")
        if len(trimmed) >= 16:
            return trimmed + "…"
    return truncate_sentence_zh(clean_ai, limit) if clean_ai else ""


def _try_combined_title_summary_translate(title: str, summary_source: str) -> tuple[str, str] | None:
    """合并 title + '\\n\\n' + summary 为单次翻译调用（请求减半，显著降低 429 概率）。"""
    combined_en = f"{title}\n\n{summary_source}"
    translated = translate(combined_en)
    if not translated:
        return None
    if "\n\n" in translated:
        first, rest = translated.split("\n\n", 1)
    elif "\n" in translated:
        first, rest = translated.split("\n", 1)
    else:
        return None
    title_zh = clean_line(fix_ai_translation_terms(first, source_en=title))
    summary_zh = clean_line(fix_ai_translation_terms(rest, source_en=summary_source))
    if looks_chinese(title_zh) and looks_chinese(summary_zh):
        return title_zh, summary_zh
    return None


def enhance_news(limit: int = 40, *, raise_on_failure: bool = False) -> str:
    """增强 news.json：本地全量清洗 + 术语纠偏 + 主题打标 + 优先级排序节流翻译。

    单篇翻译瞬时失败时记录告警并写入冷却时间，默认不抛出未捕获异常污染 aggregate.py 结果；
    若需严格模式（测试/手动排查）可显式传入 raise_on_failure=True。
    """
    news = json.loads(NEWS_PATH.read_text(encoding="utf-8"))
    now = datetime.now(timezone.utc)
    attempted = 0
    changed = 0
    body_done = 0
    failed = 0
    consecutive_failures = 0
    circuit_open = False

    changed_indices: set[int] = set()
    en_pending_indices: list[int] = []

    # 阶段 1：对全部条目做零网络本地清洗（去占位符、去 #欢迎关注、补齐中文摘要、术语纠偏、打 7 类标签）
    for idx, item in enumerate(news):
        if not isinstance(item, dict):
            continue
        item_changed = False

        content = clean_content_text(item.get("content_text") or "")
        if content:
            old_content = item.get("content_text") or ""
            old_excerpt = item.get("content_excerpt") or ""
            item["content_text"] = content
            item["content_excerpt"] = take_excerpt(content, max_paras=10)
            item["content_chars"] = len(content)
            if old_content != item["content_text"] or old_excerpt != item["content_excerpt"]:
                item_changed = True

        lang = str(item.get("lang") or "").lower()

        # 中文新闻：彻底清理占位符与 #欢迎关注，利用正文自动补齐 100-140 字完整中文摘要
        if lang != "en":
            title_raw = clean_line(strip_media_boilerplate(item.get("title") or ""))
            summary_raw = clean_summary_text(item.get("summary") or "")
            if title_raw and title_raw != (item.get("title") or ""):
                item["title"] = title_raw
                item_changed = True
            if summary_raw != (item.get("summary") or ""):
                item["summary"] = truncate_sentence_zh(summary_raw, 280) if summary_raw else ""
                item_changed = True
            if title_raw and not clean_line(item.get("title_zh") or ""):
                item["title_zh"] = title_raw
                item_changed = True

            raw_ai = str(item.get("ai_summary") or "")
            cleaned_ai = clean_summary_text(raw_ai)
            needs_zh_ai = (
                (not cleaned_ai)
                or is_placeholder_summary(raw_ai)
                or ("#欢迎关注" in raw_ai)
                or bool(_BROKEN_ASCII_TAIL_RE.search(cleaned_ai))
                or len(cleaned_ai) > 140
            )
            if needs_zh_ai:
                derived = derive_zh_ai_summary(
                    item.get("summary") or "",
                    item.get("content_text") or item.get("content_excerpt") or "",
                    title_raw,
                    limit=135,
                )
                if derived and derived != raw_ai:
                    item["ai_summary"] = derived
                    item_changed = True
                elif not derived and raw_ai:
                    item.pop("ai_summary", None)
                    item_changed = True

            # 顺手修复中文翻译稿里偶现的机械术语（如 人工智能代理 / 法学硕士）
            for field in ("title_zh", "ai_summary"):
                val = item.get(field)
                if isinstance(val, str) and val:
                    fixed = fix_ai_translation_terms(val, source_en=title_raw)
                    if fixed != val:
                        item[field] = fixed
                        item_changed = True

            new_tags = classify_news_tags(item, max_tags=2)
            if item.get("tags") != new_tags:
                item["tags"] = new_tags
                item_changed = True

            if item_changed:
                changed_indices.add(idx)
            continue

        # 英文新闻本地清洗 + 术语纠偏 + 残词修复
        title = clean_line(strip_media_boilerplate(item.get("title") or ""))
        summary = clean_summary_text(item.get("summary") or "")
        if title != (item.get("title") or ""):
            item["title"] = title
            item_changed = True
        if summary != (item.get("summary") or ""):
            item["summary"] = summary
            item_changed = True

        content_excerpt = item.get("content_excerpt") or ""
        summary_source = summary or (content_excerpt.splitlines()[0] if content_excerpt.splitlines() else "")
        source_en_blob = f"{title} {summary_source}"

        for field in ("title_zh", "summary_zh", "ai_summary", "content_zh"):
            val = item.get(field)
            if isinstance(val, str) and val:
                cleaned_val = val
                if field != "content_zh":
                    cleaned_val = clean_summary_text(val) if field in ("summary_zh", "ai_summary") else strip_media_boilerplate(val)
                src_hint = content_excerpt if field == "content_zh" else source_en_blob
                fixed = fix_ai_translation_terms(cleaned_val, source_en=src_hint)
                if fixed != val:
                    if fixed:
                        item[field] = fixed
                        if field == "content_zh":
                            item["content_zh_chars"] = len(fixed)
                    else:
                        item.pop(field, None)
                    item_changed = True

        if item.get("ai_summary"):
            repaired_ai = _repair_truncated_ai_summary(
                item.get("ai_summary") or "",
                item.get("summary_zh") or "",
                limit=115,
            )
            if repaired_ai and repaired_ai != item.get("ai_summary"):
                item["ai_summary"] = repaired_ai
                item_changed = True

        source_hash = content_fingerprint(content_excerpt) if content_excerpt else ""
        current_ai = clean_summary_text(item.get("ai_summary") or "")
        stale_ai = (
            (not current_ai)
            or current_ai.startswith("AI领域最新动态：")
            or current_ai.startswith("AI最新动态：")
            or not looks_chinese(current_ai)
        )
        needs_title = bool(title) and not clean_line(item.get("title_zh") or "")
        needs_summary = bool(summary_source) and not looks_chinese(item.get("summary_zh") or "")
        needs_ai = bool(summary_source) and stale_ai
        needs_body = bool(content_excerpt) and (
            not looks_chinese_body(item.get("content_zh") or "")
            or item.get("content_zh_source_hash") != source_hash
        )

        new_tags = classify_news_tags(item, max_tags=2)
        if item.get("tags") != new_tags:
            item["tags"] = new_tags
            item_changed = True

        if not (needs_title or needs_summary or needs_ai or needs_body):
            for key in ("translation_error", "translation_retry_after", "translation_failures"):
                if item.pop(key, None) is not None:
                    item_changed = True
            if item_changed:
                changed_indices.add(idx)
            continue

        if item_changed:
            changed_indices.add(idx)
        if not retry_is_deferred(item, now=now):
            en_pending_indices.append(idx)

    # 阶段 2：按 (priority ASC, published DESC) 对待翻译英文队列排序，官方 AI 实验室永不饿死
    en_pending_indices.sort(key=lambda i: _priority_sort_key(news[i]))
    fallback_body_budget = 10

    for idx in en_pending_indices:
        if circuit_open or attempted >= limit:
            break
        item = news[idx]
        item_changed = False
        attempted += 1

        title = clean_line(item.get("title") or "")
        summary = clean_summary_text(item.get("summary") or "")
        content_excerpt = item.get("content_excerpt") or ""
        summary_source = summary or (content_excerpt.splitlines()[0] if content_excerpt.splitlines() else "")
        source_hash = content_fingerprint(content_excerpt) if content_excerpt else ""

        current_ai = clean_summary_text(item.get("ai_summary") or "")
        stale_ai = (
            (not current_ai)
            or current_ai.startswith("AI领域最新动态：")
            or current_ai.startswith("AI最新动态：")
            or not looks_chinese(current_ai)
        )
        needs_title = bool(title) and not clean_line(item.get("title_zh") or "")
        needs_summary = bool(summary_source) and not looks_chinese(item.get("summary_zh") or "")
        needs_ai = bool(summary_source) and stale_ai
        needs_body = bool(content_excerpt) and (
            not looks_chinese_body(item.get("content_zh") or "")
            or item.get("content_zh_source_hash") != source_hash
        )

        errors: list[str] = []
        zh_base = ""
        existing_summary_zh = clean_summary_text(item.get("summary_zh") or "")
        can_combine = (
            needs_title
            and (needs_summary or needs_ai)
            and bool(summary_source)
            and summary_source != title
            and not (existing_summary_zh and looks_chinese(existing_summary_zh))
        )

        combined_ok = False
        if can_combine:
            try:
                pair = _try_combined_title_summary_translate(title, summary_source)
                if pair is not None:
                    item["title_zh"], zh_base = pair
                    item_changed = True
                    combined_ok = True
            except Exception:
                # 回退到分步翻译以便精确记录失败字段或使用标题回退
                combined_ok = False

        if needs_title and not combined_ok:
            try:
                translated_title = clean_line(fix_ai_translation_terms(translate(title), source_en=title))
                if not looks_chinese(translated_title):
                    raise RuntimeError("标题翻译结果仍不是中文")
                item["title_zh"] = translated_title
                item_changed = True
            except Exception as exc:
                errors.append(f"标题: {exc}")

        if (needs_summary or needs_ai) and not combined_ok:
            if existing_summary_zh and looks_chinese(existing_summary_zh):
                zh_base = existing_summary_zh
            else:
                try:
                    translated_summary = clean_line(
                        fix_ai_translation_terms(translate(summary_source), source_en=f"{title} {summary_source}")
                    )
                    if not looks_chinese(translated_summary):
                        raise RuntimeError("摘要翻译结果仍不是中文")
                    zh_base = translated_summary
                except Exception as exc:
                    title_fallback = clean_line(item.get("title_zh") or "")
                    if looks_chinese(title_fallback):
                        source = clean_line(item.get("source") or "")
                        zh_base = f"{title_fallback}。" + (f"来源：{source}。" if source else "")
                    else:
                        zh_base = ""
                        errors.append(f"摘要: {exc}")

        if zh_base and needs_summary:
            item["summary_zh"] = truncate_sentence_zh(zh_base, 130)
            item_changed = True
        if zh_base and needs_ai:
            item["ai_summary"] = truncate_sentence_zh(zh_base, 115)
            item_changed = True

        if needs_body:
            using_fallback = time.monotonic() < _GOOGLE_RATE_LIMITED_UNTIL
            if using_fallback and body_done >= fallback_body_budget:
                # Google 限流回退 MyMemory 时，优先保证所有高优条目的中文标题与摘要，长正文留待下一轮
                pass
            else:
                try:
                    if looks_chinese_body(content_excerpt):
                        content_zh = content_excerpt
                    else:
                        content_zh = translate_content(content_excerpt)
                    item["content_zh"] = content_zh
                    item["content_zh_chars"] = len(content_zh)
                    item["content_zh_source_hash"] = source_hash
                    body_done += 1
                    item_changed = True
                except Exception as exc:
                    errors.append(f"正文: {exc}")

        # 译文补齐后重算一次标签，保证中英文信号都被捕捉
        new_tags = classify_news_tags(item, max_tags=2)
        if item.get("tags") != new_tags:
            item["tags"] = new_tags
            item_changed = True

        if errors:
            item["translation_error"] = "; ".join(errors)[:500]
            item["translation_failures"] = int(item.get("translation_failures") or 0) + 1
            item["translation_retry_after"] = (
                now + timedelta(hours=TRANSLATION_RETRY_HOURS)
            ).isoformat(timespec="seconds")
            failed += 1
            consecutive_failures += 1
            print(
                f"  ⚠️ 翻译失败 [{item.get('id')}]: {item['translation_error'][:120]}"
                f"（已冷却 {TRANSLATION_RETRY_HOURS}h）"
            )
            if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                circuit_open = True
                print(f"  ⚠️ 连续失败 {consecutive_failures} 次，本轮触发熔断跳过剩余翻译")
            item_changed = True
        else:
            consecutive_failures = 0
            for key in ("translation_error", "translation_retry_after", "translation_failures"):
                if item.pop(key, None) is not None:
                    item_changed = True

        if item_changed:
            changed_indices.add(idx)

    changed = len(changed_indices)
    NEWS_PATH.write_text(json.dumps(news, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    summary_msg = f"尝试增强 {attempted} 条英文新闻，更新 {changed} 条，翻译正文 {body_done} 条，失败 {failed} 条"
    if failed:
        summary_msg += "（失败项已写入冷却状态）"
        if raise_on_failure:
            raise RuntimeError(f"英文新闻增强存在失败：{summary_msg}")
    return summary_msg


if __name__ == "__main__":
    configure_utf8_stdout()
    print(enhance_news())
