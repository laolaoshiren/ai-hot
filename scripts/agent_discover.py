#!/usr/bin/env python3
"""
AI Agent 自动发现、动量排序与元数据同步器
1. 从 GitHub 自动发现高星 AI Agent 项目（stdlib fetch_json + gh CLI 回退）
2. 过滤低星/垃圾/加密诈骗/已死停更仓库，自动区分 core 核心智能体与 ecosystem 生态技能工具
3. 通过 scripts/github_metrics.py 使用 GraphQL 批量刷新全部 Agent 与工具的 GitHub 实时遥测
4. 按动量、活跃度衰减与 30 天新闻讨论度计算 rank_score（0–1000），动态锚定闭源旗舰，同步 agent_type_order.json
"""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

try:
    from scripts.common import (
        DATA_DIR as DEFAULT_DATA_DIR,
        SH_TZ,
        build_url,
        configure_utf8_stdout,
        load_json,
        sh_now,
        zh_ratio,
    )
    from scripts.github_metrics import (
        GITHUB_METRICS_PATH,
        GITHUB_USER_AGENT,
        MIN_RATE_LIMIT_REMAINING,
        build_entity_names_map,
        classify_activity_status,
        compute_news_mentions_30d,
        extract_github_repo,
        extract_record_github_repo,
        load_github_metrics,
        resolve_github_token,
        sync_github_metrics,
    )
    from scripts.icon_resolver import resolve_icon
    from scripts.news_article_enhance import translate as translate_text
except ModuleNotFoundError:
    from common import (
        DATA_DIR as DEFAULT_DATA_DIR,
        SH_TZ,
        build_url,
        configure_utf8_stdout,
        load_json,
        sh_now,
        zh_ratio,
    )
    from github_metrics import (
        GITHUB_METRICS_PATH,
        GITHUB_USER_AGENT,
        MIN_RATE_LIMIT_REMAINING,
        build_entity_names_map,
        classify_activity_status,
        compute_news_mentions_30d,
        extract_github_repo,
        extract_record_github_repo,
        load_github_metrics,
        resolve_github_token,
        sync_github_metrics,
    )
    from icon_resolver import resolve_icon
    from news_article_enhance import translate as translate_text

DATA_DIR = str(DEFAULT_DATA_DIR)
AGENTS_FILE = os.path.join(DATA_DIR, "agents.json")
AGENT_ORDER_FILE = os.path.join(DATA_DIR, "agent_type_order.json")
TOOLS_FILE = os.path.join(DATA_DIR, "tools.json")

SEARCH_QUERIES = [
    "autonomous AI agent stars:>500",
    "AI coding agent stars:>500",
    "multi-agent framework stars:>500",
    "browser use agent stars:>500",
    "research agent LLM stars:>500",
    "mcp agent stars:>500",
]

MIN_DISCOVERY_STARS = 500
ICONIC_ARCHIVE_STAR_FLOOR = 50000
SEARCH_DELAY_SECONDS = 1.5

# 纯闭源商用旗舰 Agent：不再写死 260000 常量，改为动态锚定活跃开源 Top-10 的分位值 + 30天新闻讨论度
# （Claude Code / Codex / n8n 已绑定真实 GitHub 仓库，走客观开源动量计算；AgentGPT 历史僵尸已移除）
COMMERCIAL_FLAGSHIP_QUANTILES: dict[str, float] = {
    "cursor-agent": 0.85,
    "devin": 0.65,
    "manus": 0.65,
    "coze": 0.35,
    "genspark": 0.25,
}

# 早期演示性质的历史项目适当折减权重，避免长期压过现代主流工具
LEGACY_AGENT_IDS = {"autogpt", "babyagi", "agentgpt"}

# 核心主力 Agent 白名单（避免描述中提到 MCP/记忆等词时被误归入生态工具）
CORE_AGENT_PROTECTED_IDS = {
    "openclaw", "hermes-agent", "opencode", "claude-code", "codex-agent",
    "cursor-agent", "gemini-cli", "devin", "manus", "coze", "genspark",
    "dify", "n8n-ai", "browser-use", "openhands", "cline", "deer-flow",
    "qwen-code", "goose", "langgraph", "crewai", "pydantic-ai", "agno",
    "mastra", "kilo-code", "stagehand", "google-adk", "claude-agent-sdk",
    "openai-agents-python", "smolagents", "open-deep-research", "swe-agent",
    "cherry-studio", "ragflow", "tradingagents", "paperclip", "ruflo",
    "cowagent", "weknora", "pentagi", "gpt-researcher", "freebuff",
    "nanobrowser", "noca", "voltagent", "openmontage", "browser-harness",
    "inkos", "paper-orchestra", "agentuniverse", "camel", "aider",
    "chatdev", "autogpt", "metagpt", "autogen", "flowise", "babyagi",
    "swarm", "autoresearch", "crucix", "ralph", "openmythos", "haystack",
}

# 明确识别为伴生技能库/提示词包/CLI切换器/记忆插件/MCP工具等生态辅助项目
ECOSYSTEM_ID_HINTS = (
    "superpowers", "ecc", "ponytail", "cc-switch", "taste-skill", "impeccable",
    "agent-skills", "claude-mem", "cmux", "figma-context-mcp", "agent-reach",
    "agentmemory", "mempalace", "agency-agents", "fabric", "onecli",
    "wecom-cli", "opencli", "openshell", "graphify", "hyperframes", "multica",
    "vibetest-use",
)

ECOSYSTEM_NAME_PATTERNS = (
    "-skill", "skill-", "skills", "-mcp", "mcp-", "-mem", "memory",
    "switch", "prompt", "cmux", "vault", "harness-config",
)

ECOSYSTEM_DESC_PATTERNS = (
    "技能库", "技能集", "技能框架", "角色库", "prompt模板", "提示词",
    "记忆系统", "记忆引擎", "持久化记忆", "持久化上下文", "mcp 服务",
    "凭证保险库", "切换模型", "终端工具", "沙箱运行时", "渲染视频框架",
    "知识图谱", "性能优化体系", "联网信息获取工具", "团队协作工作空间",
    "qa 测试工具", "命令行工具", "skill pack", "prompt pack", "mcp server",
    "memory layer", "terminal wrapper", "cli switcher",
)

# 已核实停更/归档且非核心或与 Agent 定位偏差严重的噪音项目
PRUNED_NOISE_AGENT_IDS = {
    "webvoyager", "llmstack", "superagi", "autodidact", "mindsearch",
    "storm", "plandex", "tabby", "lotti", "botsharp", "browserless", "khoj",
    "agentgpt",
}

SPAM_REPO_KEYWORDS = (
    "usdt", "vcc", "virtual-card", "applepay", "airdrop", "crypto-drainer",
    "casino", "gambling", "crack", "keygen", "free-gpt-key", "free-ai-api",
    "bypass-paywall", "carding", "phishing", "spam",
)

NON_AGENT_REPO_PATTERNS = (
    "awesome-",
    "system-prompts",
    "-template",
    "-benchmark",
    "curated-list",
    "prompt-list",
    "prompts-list",
)

AGENT_GLOSSARY_FIXES = (
    ("原始特工安全带", "开源多 Agent 运行框架"),
    ("代理利用性能优化系统", "Agent 性能优化体系"),
    ("人工智能编程 Agent", "AI 编程 Agent"),
    ("人工智能代理", "AI Agent"),
    ("AI 代理", "AI Agent"),
    ("AI代理", "AI Agent"),
    ("多代理", "多 Agent"),
    ("子代理", "子 Agent"),
    ("代理技能", "Agent 技能"),
    ("持久内存", "持久化记忆"),
    ("法学硕士", "大模型"),
    ("人工智能", "AI"),
    ("您的", "你的"),
)

TYPE_NORMALIZE = {
    "多Agent Agent": "多 Agent",
    "多Agent": "多 Agent",
    "AI Agent": "通用 Agent",
}

TYPE_KEYWORDS = {
    "编程 Agent": ["coding", "code", "program", "swe", "dev", "copilot", "aider", "opencode", "cline", "ide", "sdk"],
    "研究 Agent": ["research", "search", "analysis", "report", "paper", "rag"],
    "自动化 Agent": ["automation", "autonomous", "auto", "orchestrat", "workflow", "cli"],
    "助手 Agent": ["assistant", "chat", "personal", "openclaw", "hermes", "memory"],
    "浏览器 Agent": ["browser", "web", "scrape", "navigate", "computer use", "stagehand"],
    "多 Agent": ["multi-agent", "crew", "swarm", "team", "autogen", "langgraph", "agno", "mastra"],
    "平台 Agent": ["platform", "dify", "coze", "n8n", "build", "studio"],
}

TYPE_ICONS = {
    "编程 Agent": "🛠️",
    "研究 Agent": "📚",
    "自动化 Agent": "⚡",
    "助手 Agent": "🤖",
    "浏览器 Agent": "🌐",
    "多 Agent": "👥",
    "平台 Agent": "🏗️",
    "效率 Agent": "🧵",
    "创作 Agent": "✍️",
    "安全 Agent": "🔐",
    "通用 Agent": "⭐",
}

PLACEHOLDER_DESC_PREFIX = "GitHub 开源 "


def is_spam_repo(full_name: str, description: str = "") -> bool:
    blob = f"{full_name} {description}".lower()
    return any(kw in blob for kw in SPAM_REPO_KEYWORDS)


def is_non_agent_repo(full_name: str, description: str = "") -> bool:
    name_low = str(full_name or "").lower()
    desc_low = str(description or "").lower()
    if any(pat in name_low for pat in NON_AGENT_REPO_PATTERNS):
        return True
    if any(pat in desc_low for pat in ("curated list of", "awesome list", "system prompts and models")):
        return True
    return False


def classify_agent_role(agent: dict[str, Any]) -> str:
    """确定性划分 'core'（核心智能体/框架）与 'ecosystem'（技能库/提示词包/CLI包装/记忆/MCP辅助）。"""
    aid = str(agent.get("id") or "").lower().strip()
    if aid in CORE_AGENT_PROTECTED_IDS:
        return "core"
    if aid in ECOSYSTEM_ID_HINTS or any(aid.startswith(hint) for hint in ECOSYSTEM_ID_HINTS):
        return "ecosystem"

    name_low = str(agent.get("name") or "").lower()
    id_name = f"{aid} {name_low}"
    if any(pat in id_name for pat in ECOSYSTEM_NAME_PATTERNS):
        return "ecosystem"

    desc_low = str(agent.get("description") or "").lower()
    if any(pat in desc_low for pat in ECOSYSTEM_DESC_PATTERNS):
        return "ecosystem"

    return "core"


def _compute_quantile(sorted_desc: list[float], q: float) -> float:
    if not sorted_desc:
        return 600.0
    asc = sorted(sorted_desc)
    if len(asc) == 1:
        return asc[0]
    pos = max(0.0, min(1.0, q)) * (len(asc) - 1)
    lo = int(math.floor(pos))
    hi = min(len(asc) - 1, lo + 1)
    frac = pos - lo
    return asc[lo] + (asc[hi] - asc[lo]) * frac


def compute_agent_rank_score(
    agent: dict[str, Any],
    *,
    active_core_oss_scores: list[float] | None = None,
) -> int:
    """计算 Agent 动量综合分（0–1000）：
    - 开源项目：星标 + 增速(7天滚动优先) * 推送活跃度指数衰减 * 时代系数 * 历史折减 + 30天新闻热度，再乘以角色权重(core=1.0, ecosystem=0.62)。
    - 纯闭源商用旗舰：动态锚定当前活跃核心开源 Top-10 的 p95/p85 分位 + 30天新闻热度（零写死 260000 常量）。
    """
    if agent.get("link_status") == "dead":
        return 0

    aid = str(agent.get("id") or "").lower()
    role = str(agent.get("agent_role") or classify_agent_role(agent))
    mentions = max(0, int(agent.get("news_mentions_30d") or 0))
    buzz = min(60.0, math.log1p(mentions) * 24.0)

    has_gh = bool(extract_record_github_repo(agent)) or int(agent.get("stars") or 0) > 0

    if not has_gh and aid in COMMERCIAL_FLAGSHIP_QUANTILES:
        agent["featured_flagship"] = True
        top10 = sorted((active_core_oss_scores or [680.0, 620.0, 560.0]), reverse=True)[:10]
        anchor = _compute_quantile(top10, COMMERCIAL_FLAGSHIP_QUANTILES[aid])
        score = int(round(anchor + buzz * 0.7))
        return min(1000, max(1, score))

    stars = max(0, int(agent.get("stars") or 0))
    if stars <= 0 and not has_gh:
        return min(1000, max(1, int(round(120.0 + buzz))))

    is_archived = bool(agent.get("is_archived"))
    dsp_raw = agent.get("days_since_push")
    dsp: float | None = float(dsp_raw) if dsp_raw is not None else None
    age_raw = agent.get("age_days")
    age_days: float = float(age_raw) if age_raw is not None else 365.0

    spd_raw = agent.get("effective_spd")
    if spd_raw is None:
        spd_raw = agent.get("velocity_7d") if agent.get("velocity_7d") is not None else agent.get("stars_per_day")
    if spd_raw is None:
        spd = stars / max(age_days, 30.0)
    else:
        spd = max(0.0, float(spd_raw))

    if is_archived:
        act_decay = 0.08
    elif dsp is None:
        act_decay = 0.85
    elif dsp <= 30.0:
        act_decay = 1.00
    elif dsp <= 90.0:
        act_decay = math.exp(-(dsp - 30.0) / 90.0)
    elif dsp <= 180.0:
        act_decay = 0.50 * math.exp(-(dsp - 90.0) / 90.0)
    else:
        act_decay = 0.15 * math.exp(-(dsp - 180.0) / 180.0)

    # 活跃常青项目（近30天持续迭代）保留更温和的下限，陈旧项目衰减更强
    if age_days <= 540.0:
        era_mult = 1.0
    elif dsp is not None and dsp <= 30.0:
        era_mult = max(0.75, 1.0 - (age_days - 540.0) / 3600.0)
    else:
        era_mult = max(0.55, 1.0 - (age_days - 540.0) / 2000.0)

    legacy_m = 0.55 if aid in LEGACY_AGENT_IDS else 1.0
    role_mult = 0.60 if role == "ecosystem" else 1.0

    base_gh = math.log10(stars + 1) * 55.0 + math.log10(spd + 1) * 145.0
    raw_score = (base_gh * act_decay * era_mult * legacy_m + buzz) * role_mult
    score = int(round(raw_score))
    if is_archived:
        score = min(score, 60)
    return min(1000, max(1, score))


def normalize_agent_glossary(text: Any) -> str:
    out = " ".join(str(text or "").split()).strip()
    for bad, good in AGENT_GLOSSARY_FIXES:
        out = out.replace(bad, good)
    return re.sub(r"\s{2,}", " ", out).strip()


def truncate_agent_desc(text: Any, limit: int = 110) -> str:
    text = normalize_agent_glossary(text)
    if len(text) <= limit:
        return text
    cut = text[:limit]
    for sep in ("。", "！", "？", "；", "，", " "):
        idx = cut.rfind(sep)
        if idx >= int(limit * 0.6):
            return cut[:idx].rstrip("，、；： ") + ("。" if sep == "。" else "")
    return cut.rstrip("，、；： ")


def normalize_agent_type(raw_type: Any, name: str = "", description: str = "") -> str:
    t = TYPE_NORMALIZE.get(str(raw_type or "").strip(), str(raw_type or "").strip())
    if t and t in TYPE_ICONS:
        return t
    return classify_agent(name, description)


def localize_agent_description(name: str, raw_desc: str, agent_type: str) -> str:
    """确保自动发现的 Agent 描述为可读中文，并修正常见机翻术语与避免截断在半词处。"""
    desc = " ".join(str(raw_desc or "").split()).strip()[:200]
    if len(desc) >= 8 and zh_ratio(desc) >= 0.4:
        return truncate_agent_desc(desc, 110)
    if desc:
        try:
            translated = " ".join(str(translate_text(desc) or "").split()).strip()
            if len(translated) >= 8 and zh_ratio(translated) >= 0.4:
                return truncate_agent_desc(translated, 110)
        except Exception:
            pass
    return f"面向大模型任务的开源 {agent_type}，支持自主任务规划、工具调用与可扩展工作流"


def icon_for_type(agent_type: str) -> str:
    return TYPE_ICONS.get(agent_type, "🤖")


def classify_agent(name: str, description: str) -> str:
    text = f"{name} {description}".lower()
    for agent_type, keywords in TYPE_KEYWORDS.items():
        if any(kw in text for kw in keywords):
            return agent_type
    return "通用 Agent"


def github_headers() -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": GITHUB_USER_AGENT,
    }
    token = resolve_github_token()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _search_github_repos_polite(query: str, limit: int = 5) -> tuple[list[dict[str, Any]], bool]:
    """查询 GitHub Search API 并遵循限流礼仪。返回 (repos, should_abort_remaining)。"""
    url = build_url(
        "https://api.github.com/search/repositories",
        {"q": query, "sort": "stars", "order": "desc", "per_page": limit},
    )
    req = urllib.request.Request(url, headers=github_headers(), method="GET")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            rem_raw = resp.headers.get("X-RateLimit-Remaining") or resp.headers.get("x-ratelimit-remaining")
            remaining = int(rem_raw) if rem_raw is not None and str(rem_raw).strip().isdigit() else None
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
        items = payload.get("items", []) if isinstance(payload, dict) else []
        repos = [
            {
                "full_name": item.get("full_name", ""),
                "description": item.get("description") or "",
                "stars": int(item.get("stargazers_count") or 0),
                "created_at": item.get("created_at") or "",
            }
            for item in items
            if item.get("full_name")
        ]
        should_abort = remaining is not None and remaining < MIN_RATE_LIMIT_REMAINING
        return repos, should_abort
    except urllib.error.HTTPError as exc:
        if exc.code in (403, 429):
            # 触发主/次级限流时立即终止后续搜索，零重试，保护账号与配额
            return [], True
        return [], False
    except Exception:
        return [], False


def run_gh_search(query: str, limit: int = 5) -> list[dict[str, Any]]:
    """兼容旧入口：执行单条 GitHub 仓库搜索。"""
    repos, _ = _search_github_repos_polite(query, limit=limit)
    return repos


def sync_agent_type_order(agents: list[dict[str, Any]], *, order_file: str | None = None) -> int:
    """根据 agents.json 自动生成 data/agent_type_order.json，按分类内 Top-3 rank_score 之和动态排序。"""
    buckets: dict[str, list[dict[str, Any]]] = {}
    for a in agents:
        if a.get("link_status") == "dead":
            continue
        atype = normalize_agent_type(a.get("type"), a.get("name", ""), a.get("description", ""))
        a["type"] = atype
        buckets.setdefault(atype, []).append(a)

    rows: list[dict[str, Any]] = []
    for atype, items in buckets.items():
        ranks = sorted((int(x.get("rank_score") or 0) for x in items), reverse=True)
        core_ranks = sorted(
            (int(x.get("rank_score") or 0) for x in items if x.get("agent_role", "core") == "core"),
            reverse=True,
        )
        top3_source = core_ranks if core_ranks else ranks
        top3_sum = sum(top3_source[:3])
        max_rank = ranks[0] if ranks else 0
        max_stars = max((int(x.get("stars") or 0) for x in items), default=0)
        rows.append({
            "type": atype,
            "top3_rank_sum": top3_sum,
            "max_stars": max_stars,
            "max_rank_score": max_rank,
            "count": len(items),
        })

    ordered = sorted(
        rows,
        key=lambda x: (x["top3_rank_sum"], x["max_rank_score"], x["max_stars"], x["count"]),
        reverse=True,
    )
    target = order_file or AGENT_ORDER_FILE
    with open(target, "w", encoding="utf-8") as f:
        json.dump(ordered, f, ensure_ascii=False, indent=2)
    return len(ordered)


def load_existing(agents_file: str | None = None) -> list[dict[str, Any]]:
    target = agents_file or AGENTS_FILE
    if os.path.exists(target):
        with open(target, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


def _apply_telemetry_and_rank_agents(
    agents: list[dict[str, Any]],
    gh_metrics: dict[str, dict[str, Any]],
    not_found_slugs: set[str],
    mentions_map: dict[str, int],
    *,
    now_iso: str,
    localize_placeholders: bool = False,
) -> list[dict[str, Any]]:
    """将 GitHub 遥测与新闻讨论度写入 Agent 记录，自动淘汰失效/死寂低星项目并按动量降序排列。"""
    staged: list[tuple[dict[str, Any], dict[str, Any]]] = []

    for a in agents:
        aid = str(a.get("id") or "").lower().strip()
        if aid in PRUNED_NOISE_AGENT_IDS:
            continue
        url = str(a.get("url") or "")
        desc = str(a.get("description") or "")
        if is_spam_repo(url, desc) or is_non_agent_repo(f"{aid} {url}", desc):
            continue

        a["type"] = normalize_agent_type(a.get("type"), a.get("name", ""), desc)
        if not a.get("icon"):
            a["icon"] = icon_for_type(a["type"])
        icon_url = resolve_icon(a, "agent")
        if icon_url:
            a["icon_url"] = icon_url

        a["agent_role"] = classify_agent_role(a)
        mentions = int(mentions_map.get(str(a.get("id") or ""), 0))
        a["news_mentions_30d"] = mentions

        slug = extract_record_github_repo(a)
        meta = gh_metrics.get(slug.lower()) if slug else None

        if slug and slug.lower() in not_found_slugs and not meta:
            a["link_status"] = "dead"
            continue

        scoring_ctx = dict(a)
        if meta:
            a["stars"] = int(meta["stars"])
            a["stars_per_day"] = float(meta["stars_per_day"])
            a["days_since_push"] = meta["days_since_push"]
            a["is_archived"] = bool(meta["is_archived"])
            a["stars_updated_at"] = now_iso
            a["link_status"] = "ok"
            if meta.get("created_at"):
                a["created_at"] = meta["created_at"]
            if (
                localize_placeholders
                and str(a.get("description") or "").startswith(PLACEHOLDER_DESC_PREFIX)
                and meta.get("description")
            ):
                localized = localize_agent_description(a.get("name", ""), meta["description"], a["type"])
                if localized and not localized.startswith(PLACEHOLDER_DESC_PREFIX):
                    a["description"] = localized

            dsp = meta["days_since_push"]
            # 自动清理低星已归档或 >365 天无更新的僵尸仓库（保留 >=50K 历史地标项目自然沉底）
            if a["is_archived"] and a["stars"] < ICONIC_ARCHIVE_STAR_FLOOR:
                continue
            if dsp is not None and dsp > 365.0 and a["stars"] < ICONIC_ARCHIVE_STAR_FLOOR:
                continue
            if a["stars"] < MIN_DISCOVERY_STARS and aid not in COMMERCIAL_FLAGSHIP_QUANTILES:
                continue

            if a["is_archived"] or (dsp is not None and dsp > 180.0):
                if a.get("trending"):
                    a["trending"] = False

            a["activity_status"] = classify_activity_status(
                is_archived=a["is_archived"],
                days_since_push=dsp,
                stars_per_day=float(meta.get("effective_spd") or meta["stars_per_day"]),
                stars=a["stars"],
                news_mentions_30d=mentions,
                has_github=True,
            )
            scoring_ctx.update(a)
            scoring_ctx["age_days"] = meta.get("age_days")
            scoring_ctx["effective_spd"] = meta.get("effective_spd")
            scoring_ctx["velocity_7d"] = meta.get("velocity_7d")
        else:
            stars = int(a.get("stars") or 0)
            is_gh = bool(slug)
            if is_gh and aid not in COMMERCIAL_FLAGSHIP_QUANTILES:
                if a.get("link_status") == "dead":
                    continue
                if stars < MIN_DISCOVERY_STARS and (stars > 0 or a.get("stars_updated_at")):
                    continue
            a["stars"] = stars
            a["stars_per_day"] = float(a.get("stars_per_day") or 0.0)
            a["days_since_push"] = a.get("days_since_push")
            a["is_archived"] = bool(a.get("is_archived", False))
            a["activity_status"] = classify_activity_status(
                is_archived=a["is_archived"],
                days_since_push=a["days_since_push"],
                stars_per_day=a["stars_per_day"],
                stars=stars,
                news_mentions_30d=mentions,
                has_github=is_gh,
            )
            scoring_ctx.update(a)

        staged.append((a, scoring_ctx))

    # 第一遍：计算所有开源项目的客观动量分，并收集活跃 core OSS 分数池用于动态锚定闭源商用旗舰
    active_core_oss_scores: list[float] = []
    for a, ctx in staged:
        aid = str(a.get("id") or "").lower()
        has_gh = bool(extract_record_github_repo(a)) or int(a.get("stars") or 0) > 0
        if not has_gh and aid in COMMERCIAL_FLAGSHIP_QUANTILES:
            continue
        score = compute_agent_rank_score(ctx)
        a["rank_score"] = score
        if (
            a.get("agent_role") == "core"
            and not a.get("is_archived")
            and (a.get("days_since_push") is None or float(a["days_since_push"]) <= 90.0)
            and aid not in LEGACY_AGENT_IDS
        ):
            active_core_oss_scores.append(float(score))

    # 第二遍：动态锚定闭源商用旗舰（Cursor Agent / Devin / Manus / Coze / Genspark）
    for a, ctx in staged:
        aid = str(a.get("id") or "").lower()
        has_gh = bool(extract_record_github_repo(a)) or int(a.get("stars") or 0) > 0
        if not has_gh and aid in COMMERCIAL_FLAGSHIP_QUANTILES:
            a["rank_score"] = compute_agent_rank_score(
                ctx, active_core_oss_scores=active_core_oss_scores
            )
            a["featured_flagship"] = True
        elif "featured_flagship" in a:
            a.pop("featured_flagship", None)

    result = [a for a, _ in staged]
    result.sort(
        key=lambda x: (
            -int(x.get("rank_score") or 0),
            -float(x.get("stars_per_day") or 0.0),
            -int(x.get("stars") or 0),
            str(x.get("name") or "").lower(),
        )
    )
    return result


def rescore_agents(*, metrics_path: Path | str | None = None, now: datetime | None = None) -> str:
    """离线重算全部 Agent 的动量排名、角色与分类顺序（基于本地 github_metrics.json 与 news.json）。"""
    agents = load_existing()
    if not agents:
        return "无 Agent 数据"

    resolved_metrics = Path(metrics_path) if metrics_path is not None else (Path(DATA_DIR) / "github_metrics.json")
    if not resolved_metrics.exists() and metrics_path is None:
        resolved_metrics = GITHUB_METRICS_PATH
    gh_metrics = load_github_metrics(resolved_metrics, now=now)

    news_items = load_json(Path(DATA_DIR) / "news.json", default=[])
    mentions_map = compute_news_mentions_30d(news_items, build_entity_names_map(agents), now=now)
    now_iso = (now or sh_now()).astimezone(SH_TZ).isoformat(timespec="seconds")

    ranked = _apply_telemetry_and_rank_agents(
        agents,
        gh_metrics,
        set(),
        mentions_map,
        now_iso=now_iso,
        localize_placeholders=False,
    )
    order_count = sync_agent_type_order(ranked)
    with open(AGENTS_FILE, "w", encoding="utf-8") as f:
        json.dump(ranked, f, ensure_ascii=False, indent=2)

    core_cnt = sum(1 for a in ranked if a.get("agent_role") == "core")
    eco_cnt = len(ranked) - core_cnt
    return f"离线重算 {len(ranked)} 个 Agent 动量排名（核心 {core_cnt} / 生态 {eco_cnt}，{order_count} 类）"


def discover_agents(*, skip_network: bool = False) -> str:
    """主入口函数：发现新 Agent、全量 GraphQL 刷新全部 Agent + 工具遥测并按动量排序。"""
    if skip_network:
        return rescore_agents()

    existing = load_existing()
    existing_ids = {str(a.get("id") or "").lower() for a in existing}
    existing_urls = {str(a.get("url") or "").rstrip("/").lower() for a in existing}
    existing_repos = {
        slug.lower()
        for a in existing
        for slug in (extract_record_github_repo(a),)
        if slug
    }

    agent_keywords = (
        "agent", "assistant", "copilot", "autonomous", "openclaw",
        "hermes", "crew", "browser use", "mcp",
    )

    new_agents: list[dict[str, Any]] = []
    seen: set[str] = set()

    for q_idx, query in enumerate(SEARCH_QUERIES[:6]):
        if q_idx > 0 and SEARCH_DELAY_SECONDS > 0:
            time.sleep(SEARCH_DELAY_SECONDS)
        repos, should_abort = _search_github_repos_polite(query, limit=5)
        for repo in repos:
            full_name = repo.get("full_name", "")
            if not full_name or "/" not in full_name:
                continue
            repo_name = full_name.split("/")[-1].lower()
            url = f"https://github.com/{full_name}"
            if (
                repo_name in seen
                or repo_name in existing_ids
                or repo_name in PRUNED_NOISE_AGENT_IDS
                or url.lower() in existing_urls
                or full_name.lower() in existing_repos
            ):
                continue
            seen.add(repo_name)

            raw_desc = repo.get("description") or ""
            stars = int(repo.get("stars") or 0)
            if stars < MIN_DISCOVERY_STARS:
                continue
            if is_spam_repo(full_name, raw_desc) or is_non_agent_repo(full_name, raw_desc):
                continue

            desc_low = raw_desc.lower()
            if not any(kw in repo_name or kw in desc_low for kw in agent_keywords):
                continue

            display_name = repo_name.replace("-", " ").replace("_", " ").title()
            agent_type = classify_agent(repo_name, raw_desc)
            agent = {
                "id": repo_name,
                "name": display_name,
                "url": url,
                "description": localize_agent_description(display_name, raw_desc, agent_type),
                "type": agent_type,
                "icon": icon_for_type(agent_type),
                "icon_url": resolve_icon({"name": display_name, "url": url}, "agent"),
                "pricing": "开源免费",
                "difficulty": 2,
                "stars": stars,
                "created_at": repo.get("created_at") or "",
                "source": "github",
                "last_seen": sh_now().isoformat(timespec="seconds"),
            }
            new_agents.append(agent)
        if should_abort:
            break

    all_agents = existing + new_agents

    # 收集全部 Agent 与 tools.json 的 GitHub 仓库，一次 GraphQL 批量刷新 100% 覆盖
    all_slugs: list[str] = []
    for rec in all_agents:
        slug = extract_record_github_repo(rec)
        if slug:
            all_slugs.append(slug)

    tools_records = load_json(TOOLS_FILE, default=[])
    for rec in tools_records if isinstance(tools_records, list) else []:
        slug = extract_record_github_repo(rec)
        if slug:
            all_slugs.append(slug)

    now_dt = sh_now()
    gh_metrics, not_found = sync_github_metrics(
        all_slugs,
        metrics_path=Path(DATA_DIR) / "github_metrics.json",
        skip_network=False,
        now=now_dt,
    )

    news_items = load_json(Path(DATA_DIR) / "news.json", default=[])
    mentions_map = compute_news_mentions_30d(news_items, build_entity_names_map(all_agents), now=now_dt)

    ranked_agents = _apply_telemetry_and_rank_agents(
        all_agents,
        gh_metrics,
        not_found,
        mentions_map,
        now_iso=now_dt.isoformat(timespec="seconds"),
        localize_placeholders=True,
    )
    order_count = sync_agent_type_order(ranked_agents)

    with open(AGENTS_FILE, "w", encoding="utf-8") as f:
        json.dump(ranked_agents, f, ensure_ascii=False, indent=2)

    core_cnt = sum(1 for a in ranked_agents if a.get("agent_role") == "core")
    return (
        f"发现 {len(new_agents)} 个新Agent，总计 {len(ranked_agents)} 个（核心 {core_cnt} / 生态 {len(ranked_agents) - core_cnt}，"
        f"GraphQL 同步 {len(gh_metrics)} 个仓库，分类排序 {order_count} 类）"
    )


if __name__ == "__main__":
    configure_utf8_stdout()
    print(discover_agents())
