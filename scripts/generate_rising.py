#!/usr/bin/env python3
"""生成首页热度飙升数据：综合 GitHub 新锐项目、热门 Agent、最新旗舰模型与工具，稳定输出 5 条高信号动态。"""

from __future__ import annotations

import json
import math
import os
import re
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
RISING_PATH = os.path.join(DATA_DIR, "rising.json")
PROJECTS_PATH = os.path.join(DATA_DIR, "projects.json")
TOOLS_PATH = os.path.join(DATA_DIR, "tools.json")
AGENTS_PATH = os.path.join(DATA_DIR, "agents.json")
MODELS_PATH = os.path.join(DATA_DIR, "models.json")
CURATED_MODELS_PATH = os.path.join(DATA_DIR, "models_curated.json")
MODELS_LIVE_PATH = os.path.join(os.path.dirname(__file__), "..", "site", "static", "models-live.json")
DEFAULT_WINDOWS = (7, 14, 30)

NOISY_MODEL_TERMS = (
    "gguf",
    "uncensored",
    "distill",
    "distilled",
    "merged",
    "merge",
    "quant",
    "awq",
    "gptq",
    "4bit",
    "8bit",
    "fp8",
    "nf4",
    "abliterated",
    ":batch",
    ":tee",
    "(batch)",
    "(tee)",
)
MAINSTREAM_MODEL_AUTHORS = {
    "openai",
    "anthropic",
    "google",
    "meta-llama",
    "meta",
    "mistralai",
    "mistral",
    "qwen",
    "deepseek-ai",
    "deepseek",
    "black-forest-labs",
    "stabilityai",
    "runwayml",
    "bytedance-seed",
    "bytedance",
    "zai-org",
    "z-ai",
    "minimax",
    "minimaxai",
    "moonshotai",
    "xiaomi",
    "x-ai",
    "xai",
    "tencent",
    "nvidia",
    "stepfun",
    "inclusionai",
    "lightricks",
    "tongyi-mai",
    "apple",
    "facebook",
    "baai",
    "microsoft",
    "coherelabs",
}
MAINSTREAM_MODEL_KEYWORDS = (
    "gpt",
    "claude",
    "gemini",
    "deepseek",
    "qwen",
    "glm",
    "minimax",
    "kimi",
    "mimo",
    "grok",
    "muse",
    "flux",
    "sdxl",
    "stable-diffusion",
    "runway",
    "seedance",
    "kling",
    "mistral",
    "llama",
    "nemotron",
    "step",
    "hy4",
    "hunyuan",
    "gemma",
    "ltx",
    "z-image",
    "ling",
    "nano banana",
    "depthpro",
    "vibevoice",
)
MIN_GITHUB_STARS = 200
MIN_MODEL_LIKES = 50
MIN_MODEL_DOWNLOADS = 1000
BLOCKED_MODEL_NAME_TERMS = (
    "aggressive",
    "dflash",
    "uncensored",
    "nsfw",
    "abliterated",
)
SPAM_PROJECT_TERMS = (
    "free-ai-api",
    "free-gpt-key",
    "free-openai-key",
    "usdt",
    "virtual-card",
    "applepay-vcc",
    "crack",
    "keygen",
)


def parse_dt(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S"):
            try:
                return datetime.strptime(text, fmt)
            except ValueError:
                continue
    return None


def load_json(path: str) -> Any:
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def age_days(created_at: Optional[str], now_dt: datetime) -> Optional[float]:
    dt = parse_dt(created_at)
    if not dt:
        return None
    if dt.tzinfo is not None and now_dt.tzinfo is None:
        now_ref = now_dt.replace(tzinfo=dt.tzinfo)
    elif dt.tzinfo is None and now_dt.tzinfo is not None:
        dt = dt.replace(tzinfo=now_dt.tzinfo)
        now_ref = now_dt
    else:
        now_ref = now_dt
    delta = now_ref - dt
    return max(delta.total_seconds() / 86400, 0.0)


def choose_window_days(candidates: List[Dict[str, Any]], preferred_days: int = 7, minimum_count: int = 5) -> int:
    windows = sorted({int(item.get("window_days", 0)) for item in candidates if item.get("window_days")})
    if not windows:
        return preferred_days

    eligible = [window for window in windows if window >= preferred_days]
    if preferred_days in windows:
        count = sum(1 for item in candidates if int(item.get("window_days", 0)) <= preferred_days)
        if count >= minimum_count:
            return preferred_days

    for window in eligible:
        count = sum(1 for item in candidates if int(item.get("window_days", 0)) <= window)
        if count >= minimum_count:
            return window

    return eligible[-1] if eligible else windows[-1]


def score_github_candidate(item: Dict[str, Any]) -> float:
    stars = max(float(item.get("stars") or 0), 0.0)
    window_days = max(float(item.get("window_days") or 1), 1.0)
    age = age_days(item.get("created_at") or item.get("added_at"), datetime.now())
    age_factor = 1.0
    if age is not None:
        age_factor = max(0.35, min(1.5, window_days / max(age, 1.0)))
    return (math.sqrt(stars + 1) * 12 + (stars / window_days)) * age_factor


def score_model_candidate(item: Dict[str, Any]) -> float:
    likes = max(float(item.get("likes") or 0), 0.0)
    downloads = max(float(item.get("downloads") or 0), 0.0)
    window_days = max(float(item.get("window_days") or 1), 1.0)
    age = age_days(item.get("created_at") or item.get("freshness"), datetime.now())
    age_factor = 1.0
    if age is not None:
        age_factor = max(0.4, min(1.6, window_days / max(age, 1.0)))
    openrouter_bonus = 180.0 if item.get("openrouter_available") else 0.0
    bench_bonus = (float(item.get("iq") or 0) * 18.0) + (float(item.get("ca") or 0) * 14.0)
    mainstream_bonus = 450.0 if item.get("mainstream_provider") else 0.0
    return (likes * 1.5 + math.sqrt(downloads + 1) * 2.5 + openrouter_bonus + bench_bonus + mainstream_bonus) * age_factor


def clean_intro(text: str, limit: int = 44) -> str:
    text = re.sub(r"\s+", " ", (text or "").strip())
    text = re.sub(r"^[^\w\u4e00-\u9fff]+", "", text)
    # 去掉末尾括号里的长参数附注，避免截断在半个括号里
    if len(text) > limit:
        without_paren = re.sub(r"（[^）]*）\s*$", "", text).strip()
        if without_paren and len(without_paren) >= 10:
            text = without_paren
    if not text:
        return "最近值得关注的一条新线"
    if len(text) > limit:
        text = text[: limit - 1].rstrip("，、；： ") + "…"
    return text


def localize_intro(name: str, description: str, kind: str, openrouter_available: bool = False) -> str:
    raw = re.sub(r"\s+", " ", (description or "").strip())
    lower = raw.lower()
    text = clean_intro(raw)
    name_low = (name or "").lower()

    if any("\u4e00" <= ch <= "\u9fff" for ch in text):
        return text

    if kind == "project":
        if "voice" in lower and ("screen" in lower or "click" in lower or "macos" in lower):
            return "开源语音+屏幕操控桌面 AI Agent，支持任意大模型接入"
        if "gguf" in lower or "local" in lower and "chat" in lower:
            return "轻量级本地模型桌面聊天工具，免配置直接运行本地权重"
        if "memory system" in lower:
            return "开源 AI 记忆系统，主打长期记忆与效果验证"
        if "job search system" in lower:
            return "基于 AI 编程助手的求职自动化工作流系统"
        if "curated list" in lower and "open-source ai" in lower:
            return "精选开源 AI 项目、模型与工具导航合集"
        if "mcp" in lower:
            return "高关注开源 MCP 生态项目，扩展 AI 智能体工具调用能力"
        if "coding" in lower or "code" in lower or "ide" in lower:
            return "近期星标增长迅速的开源 AI 编程项目"
        if "agent" in lower:
            return "近期社区讨论度很高的开源 AI Agent 项目"
        return "近期 GitHub 关注度快速攀升的开源 AI 项目"

    if kind == "agent":
        if "research" in lower:
            return "面向研究与信息整理的 Agent 代表项目"
        if "coding" in lower or "software" in lower:
            return "面向开发任务的 Agent 代表项目"
        return "近期热度领先的开源 AI Agent 代表"

    if kind == "model":
        if openrouter_available:
            return f"{name} 已上线 OpenRouter，近期备受关注的最新主力模型"
        if name_low.startswith("glm"):
            return "智谱新一代通用模型线，近期关注度明显抬头"
        if "qwen" in name_low:
            return "通义千问新一代开源/商用主力模型，社区热度走高"
        if "kimi" in name_low:
            return "月之暗面 Kimi 最新一代模型线，长上下文与推理关注度高"
        if "deepseek" in name_low:
            return "DeepSeek 最新迭代版本，高性价比推理备受关注"
        if "flux" in name_low:
            return "近期讨论度很高的图像生成模型新线"
        return "近期社区点赞与下载快速增长的新模型线"

    if kind == "tool":
        if "code editor" in lower or "ide" in lower:
            return "面向开发者的 AI 编码工具代表"
        return "近期被高频提及的热门 AI 工具"

    return text if text != "最近值得关注的一条新线" else "最近值得关注的一条新线"


def build_reason(item: Dict[str, Any]) -> str:
    name = item.get("name") or ""
    return localize_intro(
        name=name,
        description=item.get("why") or item.get("description") or "",
        kind=item.get("type") or "",
        openrouter_available=bool(item.get("openrouter_available")),
    )


def _is_spam_project(item: Dict[str, Any]) -> bool:
    blob = f"{item.get('name', '')} {item.get('url', '')} {item.get('description', '')}".lower()
    return any(term in blob for term in SPAM_PROJECT_TERMS)


def normalize_project(item: Dict[str, Any], now_dt: datetime, preferred_days: int) -> Optional[Dict[str, Any]]:
    if item.get("link_status") == "dead" or _is_spam_project(item):
        return None
    created = item.get("created_at")
    age = age_days(created, now_dt)
    if age is None:
        return None
    window = next((days for days in DEFAULT_WINDOWS if age <= days), None)
    if window is None:
        return None
    if int(item.get("stars") or 0) < MIN_GITHUB_STARS:
        return None
    return {
        "id": item.get("id"),
        "name": item.get("display_name") or item.get("name"),
        "url": item.get("url"),
        "description": item.get("description") or "",
        "type": "project",
        "stars": item.get("stars") or 0,
        "created_at": created,
        "window_days": window,
        "score": 0,
    }


def normalize_tool(item: Dict[str, Any], now_dt: datetime, preferred_days: int) -> Optional[Dict[str, Any]]:
    if item.get("link_status") == "dead" or item.get("legacy") or item.get("is_directory"):
        return None
    created = item.get("added_at") or item.get("created_at") or item.get("collected_at")
    age = age_days(created, now_dt)
    if age is None:
        return None
    window = next((days for days in DEFAULT_WINDOWS if age <= days), None)
    if window is None:
        return None
    stars = int(item.get("stars") or 0)
    if not (item.get("github_url") or "github.com" in str(item.get("url", "")) or stars):
        return None
    if stars < MIN_GITHUB_STARS:
        return None
    return {
        "id": item.get("id"),
        "name": item.get("name"),
        "url": item.get("github_url") or item.get("url"),
        "description": item.get("description") or "",
        "type": "tool",
        "stars": item.get("stars") or 0,
        "created_at": created,
        "window_days": window,
        "score": 0,
    }


def normalize_agent(item: Dict[str, Any], now_dt: datetime, preferred_days: int) -> Optional[Dict[str, Any]]:
    if item.get("link_status") == "dead" or _is_spam_project(item):
        return None
    created = item.get("created_at") or item.get("collected_at")
    age = age_days(created, now_dt)
    if age is None:
        return None
    window = next((days for days in DEFAULT_WINDOWS if age <= days), None)
    if window is None:
        return None
    stars = int(item.get("stars") or 0)
    if not ("github.com" in str(item.get("url", "")) or stars):
        return None
    if stars < MIN_GITHUB_STARS:
        return None
    return {
        "id": item.get("id"),
        "name": item.get("name"),
        "url": item.get("url"),
        "description": item.get("description") or "",
        "type": "agent",
        "stars": item.get("stars") or 0,
        "created_at": created,
        "window_days": window,
        "score": 0,
    }


def normalize_model(item: Dict[str, Any], now_dt: datetime, preferred_days: int) -> Optional[Dict[str, Any]]:
    created = item.get("created_at") or item.get("freshness")
    age = age_days(created, now_dt)
    if age is None:
        return None
    window = next((days for days in DEFAULT_WINDOWS if age <= days), None)
    if window is None:
        return None
    url = item.get("url") or ""
    name = item.get("display_name") or item.get("name") or ""
    source = (item.get("source") or "").lower()
    author = (item.get("author") or item.get("provider") or "").lower()
    haystack = f"{name} {author} {url}".lower()
    if any(term in haystack for term in NOISY_MODEL_TERMS):
        return None
    if any(term in name.lower() for term in BLOCKED_MODEL_NAME_TERMS):
        return None

    is_openrouter = "openrouter.ai" in url or source == "openrouter"
    likes = int(item.get("likes") or 0)
    downloads = int(item.get("downloads") or 0)

    if not is_openrouter:
        if likes < MIN_MODEL_LIKES:
            return None
        if downloads and downloads < MIN_MODEL_DOWNLOADS and likes < 300:
            return None
        if source.startswith("hf-"):
            if author not in MAINSTREAM_MODEL_AUTHORS:
                return None
            if not any(keyword in haystack for keyword in MAINSTREAM_MODEL_KEYWORDS):
                return None

    or_prefix = url.split("openrouter.ai/", 1)[1].split("/", 1)[0].lower() if "openrouter.ai/" in url else ""
    is_mainstream = (author in MAINSTREAM_MODEL_AUTHORS) or (or_prefix in MAINSTREAM_MODEL_AUTHORS)

    return {
        "id": item.get("id") or re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-"),
        "name": name,
        "url": url,
        "description": item.get("why") or item.get("author") or item.get("provider") or item.get("source") or "",
        "why": item.get("why") or "",
        "type": "model",
        "likes": likes or (1000 if is_openrouter else 0),
        "downloads": downloads or (50000 if is_openrouter else 0),
        "created_at": created,
        "window_days": window,
        "openrouter_available": is_openrouter,
        "mainstream_provider": is_mainstream,
        "iq": item.get("iq"),
        "ca": item.get("ca"),
        "score": 0,
    }


def _convert_live_models_to_candidates(live_models: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    converted: List[Dict[str, Any]] = []
    for row in (live_models or []):
        mid = str(row.get("id") or "").strip()
        name = str(row.get("n") or "").strip()
        date_str = str(row.get("d") or "").strip()
        if not mid or not name or not date_str:
            continue
        pl = str(row.get("pl") or row.get("p") or "").strip()
        ctx = int(row.get("ctx") or 0)
        ctx_label = f"{round(ctx / 1_000_000)}M 上下文" if ctx >= 1_000_000 else (f"{ctx // 1000}K 上下文" if ctx >= 1000 else "")
        in_p = row.get("in")
        out_p = row.get("out")
        if in_p == 0 and out_p == 0:
            price_label = "免费可用"
        elif in_p is not None and out_p is not None:
            price_label = f"API ${in_p}/${out_p}/1M"
        else:
            price_label = ""
        badges = [x for x in (ctx_label, price_label) if x]
        why = f"{pl} 新发布主力模型" + (f"（{'，'.join(badges)}）" if badges else "")
        converted.append({
            "id": re.sub(r"[^a-z0-9]+", "-", mid.split("/")[-1].lower()).strip("-"),
            "name": name,
            "url": f"https://openrouter.ai/{mid}",
            "provider": pl,
            "source": "openrouter",
            "freshness": date_str,
            "why": why,
            "iq": row.get("iq"),
            "ca": row.get("ca"),
        })
    return converted


def dedupe_items(items: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen = set()
    result = []
    for item in items:
        key = (item.get("type"), item.get("url") or item.get("name"))
        if key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def build_rising_candidates(
    projects: List[Dict[str, Any]],
    tools: List[Dict[str, Any]],
    agents: List[Dict[str, Any]],
    models: List[Dict[str, Any]],
    preferred_days: int = 7,
    candidate_limit: int = 12,
    display_limit: int = 5,
    now_iso: Optional[str] = None,
    curated_models: Optional[List[Dict[str, Any]]] = None,
    live_models: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    now_dt = parse_dt(now_iso) if now_iso else datetime.now().astimezone()
    if now_dt is None:
        now_dt = datetime.now().astimezone()

    live_candidates = _convert_live_models_to_candidates(live_models)
    curated_urls = {str(x.get("url") or "") for x in (curated_models or [])}
    merged_models = list(models) + list(curated_models or []) + [
        m for m in live_candidates if m["url"] not in curated_urls
    ]

    candidates: List[Dict[str, Any]] = []
    for row in projects:
        item = normalize_project(row, now_dt, preferred_days)
        if item:
            item["score"] = score_github_candidate(item)
            candidates.append(item)
    for row in tools:
        item = normalize_tool(row, now_dt, preferred_days)
        if item:
            item["score"] = score_github_candidate(item)
            candidates.append(item)
    for row in agents:
        item = normalize_agent(row, now_dt, preferred_days)
        if item:
            item["score"] = score_github_candidate(item)
            candidates.append(item)
    for row in merged_models:
        item = normalize_model(row, now_dt, preferred_days)
        if item:
            item["score"] = score_model_candidate(item)
            candidates.append(item)

    candidates = dedupe_items(sorted(candidates, key=lambda x: x.get("score", 0), reverse=True))
    active_window = choose_window_days(candidates, preferred_days=preferred_days, minimum_count=display_limit)
    filtered = [item for item in candidates if int(item.get("window_days") or 0) <= active_window]
    filtered = sorted(filtered, key=lambda x: x.get("score", 0), reverse=True)[:candidate_limit]

    def with_reason(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        result = []
        for item in items:
            enriched = dict(item)
            enriched["reason"] = build_reason(enriched)
            enriched.pop("why", None)
            result.append(enriched)
        return result

    def fallback_pool(kind: str) -> List[Dict[str, Any]]:
        pool: List[Dict[str, Any]] = []
        if kind == "agent":
            for row in agents:
                if row.get("link_status") == "dead" or _is_spam_project(row):
                    continue
                stars = int(row.get("stars") or 0)
                if stars < MIN_GITHUB_STARS:
                    continue
                url = str(row.get("url") or "")
                if "github.com" not in url:
                    continue
                pool.append({
                    "id": row.get("id"),
                    "name": row.get("name"),
                    "url": url,
                    "description": row.get("description") or "",
                    "type": "agent",
                    "stars": stars,
                    "score": stars + (50000 if row.get("trending") else 0),
                    "window_days": active_window,
                })
            pool.sort(key=lambda x: x.get("score", 0), reverse=True)
            return pool

        if kind == "model":
            for row in list(curated_models or []) + live_candidates + list(models):
                url = str(row.get("url") or "")
                name = row.get("display_name") or row.get("name") or ""
                if not name or not url or any(t in f"{name} {url}".lower() for t in NOISY_MODEL_TERMS):
                    continue
                created = str(row.get("freshness") or row.get("created_at") or "")
                if not created:
                    continue
                likes = int(row.get("likes") or 0)
                is_or = "openrouter.ai" in url
                if not is_or and likes < MIN_MODEL_LIKES:
                    continue
                pool.append({
                    "id": row.get("id") or re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-"),
                    "name": name,
                    "url": url,
                    "description": row.get("why") or row.get("provider") or row.get("author") or "",
                    "why": row.get("why") or "",
                    "type": "model",
                    "likes": likes or (1000 if is_or else 0),
                    "created_at": created,
                    "openrouter_available": is_or,
                    "iq": row.get("iq"),
                    "ca": row.get("ca"),
                    "score": (likes + (2000 if is_or else 0) + float(row.get("iq") or 0) * 30),
                    "window_days": active_window,
                })
            pool.sort(key=lambda x: (x.get("created_at", "")[:10], x.get("score", 0)), reverse=True)
            return dedupe_items(pool)

        if kind == "project":
            for row in projects:
                if row.get("link_status") == "dead" or _is_spam_project(row):
                    continue
                stars = int(row.get("stars") or 0)
                if stars < MIN_GITHUB_STARS:
                    continue
                created = str(row.get("created_at") or "")
                pool.append({
                    "id": row.get("id"),
                    "name": row.get("display_name") or row.get("name"),
                    "url": row.get("url"),
                    "description": row.get("description") or "",
                    "type": "project",
                    "stars": stars,
                    "created_at": created,
                    "score": stars,
                    "window_days": active_window,
                })
            recent_cutoff = f"{max(now_dt.year - 1, 2025)}-01-01"
            recent_pool = [p for p in pool if p.get("created_at", "") >= recent_cutoff]
            target_pool = recent_pool or pool
            target_pool.sort(key=lambda x: (x.get("created_at", "")[:7], x.get("score", 0)), reverse=True)
            return target_pool

        if kind == "tool":
            for row in tools:
                if row.get("link_status") == "dead" or row.get("legacy") or row.get("is_directory"):
                    continue
                heat = int(row.get("heat_score") or row.get("score") or 50)
                if not (row.get("trending") or row.get("featured") or heat >= 78):
                    continue
                pool.append({
                    "id": row.get("id"),
                    "name": row.get("name"),
                    "url": row.get("url"),
                    "description": row.get("description") or "",
                    "type": "tool",
                    "stars": int(row.get("stars") or 0),
                    "score": heat + (20 if row.get("trending") else 0),
                    "window_days": active_window,
                })
            pool.sort(key=lambda x: (x.get("score", 0), x.get("stars", 0)), reverse=True)
            return pool

        return pool

    final_items: List[Dict[str, Any]] = []
    used_keys = set()
    used_model_providers = set()
    type_counts: Dict[str, int] = {}

    def _model_provider_key(item: Dict[str, Any]) -> str:
        if item.get("type") != "model":
            return ""
        url = str(item.get("url") or "")
        if "openrouter.ai/" in url:
            return url.split("openrouter.ai/", 1)[1].split("/", 1)[0].lower()
        if "huggingface.co/" in url:
            return url.split("huggingface.co/", 1)[1].split("/", 1)[0].lower()
        return ""

    def try_add(item: Optional[Dict[str, Any]], max_per_type: int = 2, unique_provider: bool = True) -> bool:
        if not item:
            return False
        key = (item.get("type"), item.get("url") or item.get("name"))
        if key in used_keys:
            return False
        itype = item.get("type") or "other"
        if type_counts.get(itype, 0) >= max_per_type:
            return False
        prov_key = _model_provider_key(item)
        if unique_provider and prov_key and prov_key in used_model_providers:
            return False
        used_keys.add(key)
        if prov_key:
            used_model_providers.add(prov_key)
        type_counts[itype] = type_counts.get(itype, 0) + 1
        final_items.append(item)
        return True

    # 1. 确保 project / model / agent 三大核心维度各至少有 1 条代表
    for required_type in ("project", "model", "agent"):
        preferred = next((item for item in filtered if item.get("type") == required_type), None)
        if not preferred:
            fb = fallback_pool(required_type)
            preferred = fb[0] if fb else None
        try_add(preferred, max_per_type=2)

    # 2. 按热度分补满 display_limit，保持每厂商最多 1 条模型且同类型上限 2 条
    for item in filtered:
        if len(final_items) >= display_limit:
            break
        try_add(item, max_per_type=2, unique_provider=True)

    # 3. 若活跃窗口内仍不足 display_limit，先跨窗口从多维高热池补齐（严格保持 unique_provider=True）
    if len(final_items) < display_limit:
        for item in candidates:
            if len(final_items) >= display_limit:
                break
            try_add(item, max_per_type=2, unique_provider=True)

    if len(final_items) < display_limit:
        for kind in ("model", "tool", "project", "agent"):
            for item in fallback_pool(kind):
                if len(final_items) >= display_limit:
                    break
                if try_add(item, max_per_type=2, unique_provider=True):
                    break
            if len(final_items) >= display_limit:
                break

    if len(final_items) < display_limit:
        for item in candidates:
            if len(final_items) >= display_limit:
                break
            try_add(item, max_per_type=display_limit, unique_provider=True)

    final_items = with_reason(final_items[:display_limit])

    return {
        "updated_at": now_dt.isoformat(),
        "window_days": active_window,
        "candidate_count": len(filtered),
        "items": final_items[:display_limit],
    }


def generate_rising(preferred_days: int = 7, candidate_limit: int = 12, display_limit: int = 5) -> str:
    projects = load_json(PROJECTS_PATH)
    tools = load_json(TOOLS_PATH)
    agents = load_json(AGENTS_PATH)
    models = load_json(MODELS_PATH)
    curated_raw = load_json(CURATED_MODELS_PATH)
    curated_models = curated_raw.get("items", []) if isinstance(curated_raw, dict) else []
    live_raw = load_json(MODELS_LIVE_PATH)
    live_models = live_raw.get("models", []) if isinstance(live_raw, dict) else []

    rising = build_rising_candidates(
        projects=projects,
        tools=tools,
        agents=agents,
        models=models,
        curated_models=curated_models,
        live_models=live_models,
        preferred_days=preferred_days,
        candidate_limit=candidate_limit,
        display_limit=display_limit,
    )
    with open(RISING_PATH, "w", encoding="utf-8") as f:
        json.dump(rising, f, ensure_ascii=False, indent=2)
    return f"生成热度飙升 {len(rising['items'])} 条（窗口 {rising['window_days']} 天）"


if __name__ == "__main__":
    print(generate_rising())
