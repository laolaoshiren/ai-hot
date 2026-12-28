#!/usr/bin/env python3
"""
AI Agent 自动发现与元数据同步器
1. 从 GitHub 自动发现高星 AI Agent 项目（支持 GitHub REST API + gh CLI 回退）
2. 过滤低星/垃圾/加密诈骗仓库，确保中文描述质量
3. 自动刷新 agents.json 与 tools.json 中 GitHub 项目的最新 stars
4. 自动同步 data/agent_type_order.json 分类排序与数量统计
"""

import json
import os
import re
import subprocess
from datetime import datetime
from urllib.parse import urlparse

import requests

try:
    from scripts.icon_resolver import resolve_icon
    from scripts.news_article_enhance import translate as translate_text
except ModuleNotFoundError:
    from icon_resolver import resolve_icon
    from news_article_enhance import translate as translate_text

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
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

# 9 个非 GitHub 旗舰商用 Agent 的确定性排名权重，避免因无 stars 被埋在末尾
FLAGSHIP_AGENT_RANK_SCORES = {
    "claude-code": 260000,
    "cursor-agent": 250000,
    "codex-agent": 240000,
    "devin": 225000,
    "coze": 220000,
    "n8n-ai": 215000,
    "manus": 210000,
    "genspark": 195000,
    "agentgpt": 180000,
}

# 早期演示性质的历史项目适当折减权重，避免长期压过现代主流工具
LEGACY_AGENT_IDS = {"autogpt", "babyagi"}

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
    "编程 Agent": ["coding", "code", "program", "swe", "dev", "copilot", "aider", "opencode", "ide"],
    "研究 Agent": ["research", "search", "analysis", "report", "storm", "paper", "rag"],
    "自动化 Agent": ["automation", "autonomous", "auto", "orchestrat", "workflow", "cli"],
    "助手 Agent": ["assistant", "chat", "personal", "openclaw", "hermes", "memory"],
    "浏览器 Agent": ["browser", "web", "scrape", "navigate", "computer use"],
    "多 Agent": ["multi-agent", "crew", "swarm", "team", "autogen", "langgraph"],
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


def zh_ratio(text):
    text = str(text or "").strip()
    letters = sum(c.isalpha() or ("\u4e00" <= c <= "\u9fff") for c in text)
    zh = sum("\u4e00" <= c <= "\u9fff" for c in text)
    return zh / max(letters, 1)


def is_spam_repo(full_name, description=""):
    blob = f"{full_name} {description}".lower()
    return any(kw in blob for kw in SPAM_REPO_KEYWORDS)


def is_non_agent_repo(full_name, description=""):
    name_low = str(full_name or "").lower()
    desc_low = str(description or "").lower()
    if any(pat in name_low for pat in NON_AGENT_REPO_PATTERNS):
        return True
    if any(pat in desc_low for pat in ("curated list of", "awesome list", "system prompts and models")):
        return True
    return False


def compute_agent_rank_score(agent):
    """计算 Agent 综合排名分：旗舰商用 Agent 置顶（180K–260K），开源项目按 stars 与质量系数计算。"""
    if agent.get("link_status") == "dead":
        return 0
    aid = str(agent.get("id") or "").lower()
    if aid in FLAGSHIP_AGENT_RANK_SCORES:
        agent["featured_flagship"] = True
        return FLAGSHIP_AGENT_RANK_SCORES[aid]
    stars = int(agent.get("stars") or 0)
    multiplier = 0.85 if aid in LEGACY_AGENT_IDS else 1.0
    if agent.get("trending"):
        multiplier += 0.05
    return int(round(stars * multiplier))


def normalize_agent_glossary(text):
    out = " ".join(str(text or "").split()).strip()
    for bad, good in AGENT_GLOSSARY_FIXES:
        out = out.replace(bad, good)
    return re.sub(r"\s{2,}", " ", out).strip()


def truncate_agent_desc(text, limit=110):
    text = normalize_agent_glossary(text)
    if len(text) <= limit:
        return text
    cut = text[:limit]
    for sep in ("。", "！", "？", "；", "，", " "):
        idx = cut.rfind(sep)
        if idx >= int(limit * 0.6):
            return cut[:idx].rstrip("，、；： ") + ("。" if sep == "。" else "")
    return cut.rstrip("，、；： ")


def normalize_agent_type(raw_type, name="", description=""):
    t = TYPE_NORMALIZE.get(str(raw_type or "").strip(), str(raw_type or "").strip())
    if t and t in TYPE_ICONS:
        return t
    return classify_agent(name, description)


def localize_agent_description(name, raw_desc, agent_type):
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
    return f"GitHub 开源 {agent_type} 项目，支持基于大模型的自主任务执行与可扩展工作流"


def icon_for_type(agent_type):
    return TYPE_ICONS.get(agent_type, "🤖")


def classify_agent(name, description):
    text = f"{name} {description}".lower()
    for agent_type, keywords in TYPE_KEYWORDS.items():
        if any(kw in text for kw in keywords):
            return agent_type
    return "通用 Agent"


def github_headers():
    headers = {
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": "AI-Hot-Bot/2.0 (https://aihot.bt199.com)",
    }
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"token {token}"
    return headers


def extract_github_repo(url):
    try:
        p = urlparse(str(url or ""))
    except Exception:
        return None
    if p.netloc.lower() not in {"github.com", "www.github.com"}:
        return None
    parts = [x for x in p.path.strip("/").split("/") if x]
    if len(parts) < 2:
        return None
    owner, repo = parts[0], parts[1]
    if owner.lower() in {"features", "marketplace", "topics", "collections", "orgs", "sponsors"}:
        return None
    repo = re.sub(r"\.git$", "", repo)
    return f"{owner}/{repo}"


def run_gh_search(query, limit=5):
    """优先走 GitHub REST Search API（可拿完整 stars/description/created_at），失败时回退 gh CLI。"""
    try:
        resp = requests.get(
            "https://api.github.com/search/repositories",
            params={"q": query, "sort": "stars", "order": "desc", "per_page": limit},
            headers=github_headers(),
            timeout=15,
        )
        if resp.status_code == 200:
            repos = []
            for item in resp.json().get("items", []):
                repos.append({
                    "full_name": item.get("full_name", ""),
                    "description": item.get("description") or "",
                    "stars": int(item.get("stargazers_count") or 0),
                    "created_at": item.get("created_at") or "",
                })
            return repos
    except Exception:
        pass

    try:
        result = subprocess.run(
            [
                "gh", "search", "repos", query,
                "--sort", "stars", "--limit", str(limit),
                "--json", "fullName,description,stargazersCount,createdAt",
            ],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
        )
        if result.returncode == 0 and result.stdout.strip():
            payload = json.loads(result.stdout)
            return [
                {
                    "full_name": item.get("fullName", ""),
                    "description": item.get("description") or "",
                    "stars": int(item.get("stargazersCount") or 0),
                    "created_at": item.get("createdAt") or "",
                }
                for item in payload
                if item.get("fullName")
            ]
    except Exception:
        pass
    return []


def fetch_github_repo_meta(full_name):
    """获取单个 GitHub 仓库的 stars、description、created_at 及 404 状态。"""
    try:
        resp = requests.get(
            f"https://api.github.com/repos/{full_name}",
            headers=github_headers(),
            timeout=12,
        )
        if resp.status_code == 200:
            data = resp.json()
            return {
                "status": 200,
                "stars": int(data.get("stargazers_count") or 0),
                "description": data.get("description") or "",
                "created_at": data.get("created_at") or "",
                "archived": bool(data.get("archived")),
            }
        if resp.status_code in (404, 410):
            return {"status": resp.status_code}
        if resp.status_code == 403:
            return {"status": 403, "rate_limited": True}
    except Exception:
        pass
    return None


def refresh_github_stars(records, max_requests=20, localize_placeholders=False):
    """增量刷新 GitHub 项目的 stars 与占位描述，遵守 API 速率限制。"""
    candidates = []
    for idx, item in enumerate(records):
        repo = extract_github_repo(item.get("github_url") or item.get("url"))
        if not repo:
            continue
        missing_stars = item.get("stars") is None or int(item.get("stars") or 0) == 0
        has_placeholder = localize_placeholders and str(item.get("description") or "").startswith(PLACEHOLDER_DESC_PREFIX)
        last_refreshed = str(item.get("stars_updated_at") or "")
        priority = (0 if (missing_stars or has_placeholder) else 1, last_refreshed, idx)
        candidates.append((priority, item, repo, has_placeholder))

    candidates.sort(key=lambda x: x[0])
    updated = 0
    now_iso = datetime.now().isoformat(timespec="seconds")

    for _, item, repo, has_placeholder in candidates[:max_requests]:
        meta = fetch_github_repo_meta(repo)
        if not meta:
            continue
        if meta.get("rate_limited"):
            break
        if meta.get("status") in (404, 410):
            item["link_status"] = "dead"
            item["stars_updated_at"] = now_iso
            updated += 1
            continue
        item["stars"] = meta["stars"]
        item["stars_updated_at"] = now_iso
        item["link_status"] = "ok"
        if meta.get("created_at") and not item.get("created_at"):
            item["created_at"] = meta["created_at"]
        if has_placeholder and meta.get("description"):
            localized = localize_agent_description(
                item.get("name", ""),
                meta["description"],
                item.get("type", "通用 Agent"),
            )
            if localized and not localized.startswith(PLACEHOLDER_DESC_PREFIX):
                item["description"] = localized
        updated += 1

    return updated


def sync_agent_type_order(agents):
    """根据 agents.json 自动生成 data/agent_type_order.json，按最高 rank_score、stars 与数量排序。"""
    stats = {}
    for a in agents:
        if a.get("link_status") == "dead":
            continue
        atype = normalize_agent_type(a.get("type"), a.get("name", ""), a.get("description", ""))
        a["type"] = atype
        rank_score = compute_agent_rank_score(a)
        a["rank_score"] = rank_score
        entry = stats.setdefault(atype, {"type": atype, "max_stars": 0, "max_rank_score": 0, "count": 0})
        entry["count"] += 1
        stars = int(a.get("stars") or 0)
        if stars > entry["max_stars"]:
            entry["max_stars"] = stars
        if rank_score > entry["max_rank_score"]:
            entry["max_rank_score"] = rank_score

    ordered = sorted(
        stats.values(),
        key=lambda x: (x["max_rank_score"], x["max_stars"], x["count"]),
        reverse=True,
    )
    with open(AGENT_ORDER_FILE, "w", encoding="utf-8") as f:
        json.dump(ordered, f, ensure_ascii=False, indent=2)
    return len(ordered)


def load_existing():
    if os.path.exists(AGENTS_FILE):
        with open(AGENTS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


def discover_agents():
    """主入口函数，供 aggregate.py 调用"""
    existing = load_existing()

    # 清理垃圾/非 Agent/已核实低星仓库并标准化 type / icon_url / rank_score
    cleaned_existing = []
    for a in existing:
        url = str(a.get("url") or "")
        desc = str(a.get("description") or "")
        aid = str(a.get("id") or "").lower()
        if is_spam_repo(url, desc) or is_non_agent_repo(f"{aid} {url}", desc):
            continue
        is_gh = "github.com/" in url.lower()
        stars = a.get("stars")
        if is_gh and aid not in FLAGSHIP_AGENT_RANK_SCORES:
            if isinstance(stars, int) and 0 < stars < MIN_DISCOVERY_STARS:
                continue
            if stars == 0 and a.get("stars_updated_at"):
                continue
        a["type"] = normalize_agent_type(a.get("type"), a.get("name", ""), desc)
        if not a.get("icon"):
            a["icon"] = icon_for_type(a["type"])
        icon_url = resolve_icon(a, "agent")
        if icon_url:
            a["icon_url"] = icon_url
        cleaned_existing.append(a)
    existing = cleaned_existing

    existing_ids = {a["id"] for a in existing}
    existing_urls = {str(a.get("url") or "").rstrip("/").lower() for a in existing}

    agent_keywords = [
        "agent", "assistant", "copilot", "autonomous", "openclaw",
        "hermes", "autogpt", "crew", "swarm", "browser use", "mcp",
    ]

    new_agents = []
    seen = set()

    for query in SEARCH_QUERIES:
        repos = run_gh_search(query, limit=5)
        for repo in repos:
            full_name = repo.get("full_name", "")
            if not full_name or "/" not in full_name:
                continue
            repo_name = full_name.split("/")[-1].lower()
            url = f"https://github.com/{full_name}"
            if repo_name in seen or repo_name in existing_ids or url.lower() in existing_urls:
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
                "last_seen": datetime.now().isoformat(),
            }
            new_agents.append(agent)

    all_agents = existing + new_agents
    budget = 40 if os.environ.get("GITHUB_TOKEN") else 15
    refreshed_agents = refresh_github_stars(all_agents, max_requests=budget, localize_placeholders=True)

    # 再次淘汰刷新后确认低于门槛或死链的纯 GitHub 仓库
    filtered_agents = []
    for a in all_agents:
        aid = str(a.get("id") or "").lower()
        is_gh = "github.com/" in str(a.get("url") or "").lower()
        stars = a.get("stars")
        if is_gh and aid not in FLAGSHIP_AGENT_RANK_SCORES:
            if a.get("link_status") == "dead":
                continue
            if isinstance(stars, int) and stars < MIN_DISCOVERY_STARS and (stars > 0 or a.get("stars_updated_at")):
                continue
        a["rank_score"] = compute_agent_rank_score(a)
        filtered_agents.append(a)
    all_agents = sorted(
        filtered_agents,
        key=lambda x: (-int(x.get("rank_score") or 0), -int(x.get("stars") or 0), str(x.get("name") or "").lower()),
    )
    order_count = sync_agent_type_order(all_agents)

    with open(AGENTS_FILE, "w", encoding="utf-8") as f:
        json.dump(all_agents, f, ensure_ascii=False, indent=2)

    # 同时刷新 tools.json 中的 GitHub stars
    refreshed_tools = 0
    if os.path.exists(TOOLS_FILE):
        with open(TOOLS_FILE, "r", encoding="utf-8") as f:
            tools = json.load(f)
        refreshed_tools = refresh_github_stars(tools, max_requests=10, localize_placeholders=False)
        if refreshed_tools:
            with open(TOOLS_FILE, "w", encoding="utf-8") as f:
                json.dump(tools, f, ensure_ascii=False, indent=2)

    return (
        f"发现 {len(new_agents)} 个新Agent，总计 {len(all_agents)} 个"
        f"（刷新 stars: Agent {refreshed_agents} / 工具 {refreshed_tools}，分类排序 {order_count} 类）"
    )


if __name__ == "__main__":
    print(discover_agents())
