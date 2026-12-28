#!/usr/bin/env python3
"""GitHub AI 项目发现"""

from __future__ import annotations

import json
import os
import urllib.error
from datetime import timedelta
from pathlib import Path
from typing import Any

try:
    from scripts.common import (
        DATA_DIR as DEFAULT_DATA_DIR,
        configure_utf8_stdout,
        fetch_json,
        load_json,
        save_json,
        sh_now,
        sh_now_iso,
    )
except ImportError:
    from common import (
        DATA_DIR as DEFAULT_DATA_DIR,
        configure_utf8_stdout,
        fetch_json,
        load_json,
        save_json,
        sh_now,
        sh_now_iso,
    )

DATA_DIR = str(DEFAULT_DATA_DIR)

SEARCH_QUERIES = (
    "topic:artificial-intelligence created:>{}",
    "topic:machine-learning stars:>100 pushed:>{}",
    "topic:llm stars:>50",
    "topic:ai-agent stars:>50",
    "topic:large-language-models stars:>50",
)

AI_TOPICS = frozenset({
    "ai",
    "artificial-intelligence",
    "machine-learning",
    "llm",
    "deep-learning",
    "nlp",
    "computer-vision",
    "generative-ai",
    "ai-agent",
    "chatgpt",
    "gpt",
    "transformer",
})

SPAM_REPO_KEYWORDS = (
    "free-ai-api",
    "free-gpt-key",
    "usdt",
    "virtual-card",
    "applepay-vcc",
    "crack",
    "keygen",
    "airdrop",
    "casino",
)


def search_repos(query: str, per_page: int = 30) -> list[dict[str, Any]]:
    headers = {"Accept": "application/vnd.github.v3+json"}
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"token {token}"
    url = "https://api.github.com/search/repositories"
    params = {"q": query, "sort": "stars", "order": "desc", "per_page": per_page}
    try:
        payload = fetch_json(url, params=params, headers=headers, timeout=20.0)
        items = payload.get("items", []) if isinstance(payload, dict) else []
        return items if isinstance(items, list) else []
    except urllib.error.HTTPError as exc:
        print(f"  ⚠️ GitHub API {exc.code}")
        return []
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        print(f"  ⚠️ GitHub搜索失败: {exc}")
        return []


def _is_spam_repo(repo: dict[str, Any]) -> bool:
    blob = f"{repo.get('full_name', '')} {repo.get('description') or ''}".lower()
    return any(kw in blob for kw in SPAM_REPO_KEYWORDS)


def discover_github_projects() -> str:
    projects_path = Path(DATA_DIR) / "projects.json"
    existing = load_json(projects_path, default=[])

    existing = [
        p
        for p in existing
        if not _is_spam_repo({"full_name": p.get("name", ""), "description": p.get("description", "")})
    ]
    existing_ids = {p["id"] for p in existing if isinstance(p, dict) and p.get("id")}
    thirty_days_ago = (sh_now() - timedelta(days=30)).strftime("%Y-%m-%d")
    collected_at = sh_now_iso()
    new_projects: list[dict[str, Any]] = []

    for query_tpl in SEARCH_QUERIES:
        query = query_tpl.format(thirty_days_ago)
        for repo in search_repos(query):
            if not isinstance(repo, dict) or not repo.get("id"):
                continue
            repo_id = f"github-{repo['id']}"
            if repo_id in existing_ids or _is_spam_repo(repo):
                continue

            topics = repo.get("topics") or []
            desc = repo.get("description") or ""
            if not (set(topics) & AI_TOPICS) and "ai" not in desc.lower():
                continue

            new_projects.append({
                "id": repo_id,
                "name": repo["full_name"],
                "display_name": repo["name"],
                "url": repo["html_url"],
                "description": desc,
                "stars": repo.get("stargazers_count", 0),
                "forks": repo.get("forks_count", 0),
                "language": repo.get("language") or "",
                "topics": topics,
                "created_at": repo.get("created_at", ""),
                "updated_at": repo.get("updated_at", ""),
                "license": (repo.get("license") or {}).get("spdx_id", ""),
                "source": "github-search",
                "collected_at": collected_at,
            })
            existing_ids.add(repo_id)

    combined = existing + new_projects
    combined.sort(key=lambda x: x.get("stars", 0), reverse=True)
    combined = combined[:2000]
    save_json(projects_path, combined)

    return f"{len(new_projects)} 个新项目 (总计 {len(combined)})"


if __name__ == "__main__":
    configure_utf8_stdout()
    print(discover_github_projects())
