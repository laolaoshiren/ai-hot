#!/usr/bin/env python3
"""Stdlib-only GitHub GraphQL batch telemetry, rolling velocity snapshots, and 30d news-buzz counter."""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping
from urllib.parse import urlparse

try:
    from scripts.common import (
        DATA_DIR,
        DEFAULT_USER_AGENT,
        SH_TZ,
        clean_line,
        configure_utf8_stdout,
        load_json,
        save_json,
        sh_now,
    )
except ImportError:
    from common import (
        DATA_DIR,
        DEFAULT_USER_AGENT,
        SH_TZ,
        clean_line,
        configure_utf8_stdout,
        load_json,
        save_json,
        sh_now,
    )

GITHUB_METRICS_PATH: Path = DATA_DIR / "github_metrics.json"
GITHUB_GRAPHQL_URL: str = "https://api.github.com/graphql"
GITHUB_REST_REPO_URL: str = "https://api.github.com/repos/{slug}"
GITHUB_USER_AGENT: str = "ai-hot-daily-radar"
DEFAULT_CHUNK_SIZE: int = 35
REQUEST_DELAY_SECONDS: float = 1.0
MIN_RATE_LIMIT_REMAINING: int = 100
MAX_HISTORY_DAYS: int = 14

_SKIP_GH_OWNERS: frozenset[str] = frozenset({
    "about", "collections", "enterprise", "explore", "features",
    "marketplace", "orgs", "pricing", "settings", "sponsors", "topics",
})
_GH_SLUG_PART_RE = re.compile(r"^[A-Za-z0-9._-]+$")
_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")

# Single-word names that collide heavily with ordinary English / non-AI terms
AMBIGUOUS_ENTITY_NAMES: frozenset[str] = frozenset({
    "ada", "amp", "auto", "bolt", "camel", "continue", "cursor-agent",
    "drift", "echo", "ecc", "fabric", "felo", "flux", "goose", "grain",
    "jan", "kagi", "kiro", "kite", "knit", "lilt", "looka", "lotti",
    "morph", "orbi", "pi", "pika", "ralph", "remio", "ruflo", "storm",
    "swarm", "tabby", "teal", "v0", "zety",
})

# High-value disambiguated aliases for well-known tools/agents whose canonical names
# are either short/ambiguous or frequently mentioned in Chinese/English news under variants.
KNOWN_ENTITY_ALIASES: dict[str, tuple[str, ...]] = {
    "claude-code": ("claude code",),
    "codex-cli": ("codex cli", "openai codex", "codex"),
    "codex-agent": ("codex cli", "openai codex", "codex"),
    "cursor": ("cursor",),
    "cursor-agent": ("cursor", "cursor agent"),
    "github-copilot": ("github copilot",),
    "windsurf": ("windsurf",),
    "trae": ("trae",),
    "opencode": ("opencode",),
    "cline": ("cline",),
    "gemini-cli": ("gemini cli",),
    "kilo-code": ("kilo code", "kilocode"),
    "kiro": ("aws kiro", "kiro ide", "kiro.dev"),
    "lovable": ("lovable",),
    "bolt-new": ("bolt.new",),
    "v0": ("v0.dev", "vercel v0"),
    "devin": ("devin",),
    "deepseek": ("deepseek", "深度求索"),
    "kimi": ("kimi", "月之暗面"),
    "chatgpt": ("chatgpt",),
    "claude": ("claude",),
    "豆包": ("豆包", "doubao"),
    "通义千问": ("通义千问", "qwen", "千问"),
    "gemini": ("gemini",),
    "yuanbao": ("腾讯元宝", "元宝"),
    "grok": ("grok",),
    "glm-4": ("智谱清言", "智谱", "chatglm"),
    "可灵": ("可灵", "kling"),
    "vidu": ("vidu",),
    "doubao-seedance": ("即梦", "seedance"),
    "sora": ("sora",),
    "runway-ml": ("runway",),
    "hailuo": ("海螺ai", "海螺视频", "hailuo"),
    "heygen": ("heygen",),
    "midjourney": ("midjourney",),
    "comfyui": ("comfyui",),
    "flux": ("black forest labs", "flux.1", "flux 2", "flux.2"),
    "ideogram": ("ideogram",),
    "ollama": ("ollama",),
    "lmstudio": ("lm studio", "lmstudio"),
    "llama-cpp": ("llama.cpp",),
    "open-webui": ("open webui", "open-webui"),
    "lobehub": ("lobehub", "lobechat"),
    "cherry-studio": ("cherry studio",),
    "litellm": ("litellm",),
    "jan-ai": ("jan.ai", "jan ai"),
    "vllm": ("vllm",),
    "sglang": ("sglang",),
    "tensorrt-llm": ("tensorrt-llm", "tensorrt llm"),
    "openclaw": ("openclaw",),
    "hermes-agent": ("hermes agent", "hermes-agent"),
    "dify": ("dify",),
    "n8n": ("n8n",),
    "n8n-ai": ("n8n",),
    "manus": ("manus",),
    "coze": ("coze", "扣子"),
    "openhands": ("openhands",),
    "browser-use": ("browser-use", "browser use"),
    "ragflow": ("ragflow",),
    "mcp-servers": ("model context protocol", "mcp server", "mcp servers"),
    "langchain": ("langchain",),
    "langgraph": ("langgraph",),
    "crewai": ("crewai",),
    "firecrawl": ("firecrawl",),
    "pydantic-ai": ("pydanticai", "pydantic-ai", "pydantic ai"),
    "deer-flow": ("deerflow", "deer-flow", "deer flow"),
    "agno": ("agno",),
    "mastra": ("mastra",),
    "stagehand": ("stagehand",),
    "google-adk": ("google adk", "adk-python", "agent development kit"),
    "claude-agent-sdk": ("claude agent sdk",),
    "elevenlabs": ("elevenlabs",),
    "fish-speech": ("fish speech", "fish audio"),
    "cosyvoice": ("cosyvoice",),
    "whisper": ("whisper",),
    "suno": ("suno",),
    "udio": ("udio",),
    "perplexity": ("perplexity",),
    "genspark": ("genspark",),
    "felo": ("felo ai", "felo search", "felo.ai"),
    "秘塔搜索": ("秘塔",),
    "notebooklm": ("notebooklm",),
    "gamma": ("gamma.app", "gamma ai"),
    "wps-ai": ("wps ai",),
    "wispr-flow": ("wispr flow", "wisprflow"),
    "qwen-code": ("qwen code", "qwen-code"),
    "goose": ("codename goose", "block goose", "aaif-goose"),
}


def extract_github_repo(url: Any) -> str | None:
    """Extract canonical 'owner/repo' from a GitHub repository URL, or None."""
    raw = clean_line(url)
    if not raw:
        return None
    try:
        parsed = urlparse(raw)
    except ValueError:
        return None
    if parsed.netloc.lower() not in {"github.com", "www.github.com"}:
        return None
    parts = [p for p in parsed.path.strip("/").split("/") if p]
    if len(parts) < 2:
        return None
    owner, repo = parts[0], parts[1]
    if owner.lower() in _SKIP_GH_OWNERS:
        return None
    repo = re.sub(r"\.git$", "", repo, flags=re.IGNORECASE)
    if not (_GH_SLUG_PART_RE.match(owner) and _GH_SLUG_PART_RE.match(repo)):
        return None
    return f"{owner}/{repo}"


def extract_record_github_repo(record: Mapping[str, Any]) -> str | None:
    """Return 'owner/repo' from a tool or agent record (preferring explicit github_url)."""
    return extract_github_repo(record.get("github_url")) or extract_github_repo(record.get("url"))


def resolve_github_token(token: str | None = None) -> str:
    """Resolve GitHub API token from explicit arg, GITHUB_TOKEN, GH_TOKEN, or local `gh auth token`."""
    if token and str(token).strip():
        return str(token).strip()
    for env_key in ("GITHUB_TOKEN", "GH_TOKEN"):
        val = os.environ.get(env_key, "").strip()
        if val:
            return val
    try:
        proc = subprocess.run(
            ["gh", "auth", "token"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    except (FileNotFoundError, OSError, subprocess.SubprocessError):
        pass
    return ""


def _to_utc(dt: datetime | None) -> datetime:
    if dt is None:
        return sh_now().astimezone(timezone.utc)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=SH_TZ).astimezone(timezone.utc)
    return dt.astimezone(timezone.utc)


def _parse_iso_dt(value: Any) -> datetime | None:
    raw = clean_line(value)
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d"):
        try:
            return datetime.strptime(raw[:19], fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _compute_repo_derived(
    stars: int,
    pushed_at: str,
    created_at: str,
    now_utc: datetime,
) -> tuple[float | None, float, float]:
    pushed_dt = _parse_iso_dt(pushed_at)
    created_dt = _parse_iso_dt(created_at)
    days_since_push: float | None = None
    if pushed_dt is not None:
        days_since_push = round(max(0.0, (now_utc - pushed_dt).total_seconds() / 86400.0), 1)
    if created_dt is not None:
        age_days = round(max(1.0, (now_utc - created_dt).total_seconds() / 86400.0), 1)
    else:
        age_days = 365.0
    stars_per_day = round(max(0, stars) / max(age_days, 30.0), 2)
    return days_since_push, age_days, stars_per_day


def _parse_rate_limit_remaining(headers: Any) -> int | None:
    if headers is None:
        return None
    raw = headers.get("X-RateLimit-Remaining") or headers.get("x-ratelimit-remaining")
    if raw is None:
        return None
    try:
        return int(str(raw).strip())
    except ValueError:
        return None


def _graphql_fetch_chunk(
    chunk: list[str],
    token: str,
    timeout: float = 25.0,
) -> tuple[dict[str, dict[str, Any]], set[str], int | None]:
    """Fetch a single GraphQL batch (up to ~35 repos). Returns (found_by_lower, not_found_lower, remaining)."""
    alias_to_slug: dict[str, str] = {}
    fields: list[str] = []
    for idx, slug in enumerate(chunk):
        owner, repo = slug.split("/", 1)
        alias = f"r{idx}"
        alias_to_slug[alias] = slug.lower()
        fields.append(
            f"{alias}: repository(owner: {json.dumps(owner)}, name: {json.dumps(repo)}) "
            "{ nameWithOwner stargazerCount forkCount pushedAt createdAt isArchived description }"
        )
    query = "query { " + " ".join(fields) + " }"
    payload = json.dumps({"query": query}).encode("utf-8")
    req = urllib.request.Request(
        GITHUB_GRAPHQL_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": GITHUB_USER_AGENT,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        remaining = _parse_rate_limit_remaining(getattr(resp, "headers", None))
        body = json.loads(resp.read().decode("utf-8", errors="replace"))

    data = body.get("data") or {}
    errors = body.get("errors") or []

    not_found: set[str] = set()
    for err in errors:
        if not isinstance(err, dict):
            continue
        if err.get("type") == "NOT_FOUND":
            path = err.get("path") or []
            if path and isinstance(path[0], str) and path[0] in alias_to_slug:
                not_found.add(alias_to_slug[path[0]])

    found: dict[str, dict[str, Any]] = {}
    for alias, slug_lower in alias_to_slug.items():
        node = data.get(alias)
        if not isinstance(node, dict):
            continue
        found[slug_lower] = {
            "canonical_slug": str(node.get("nameWithOwner") or slug_lower),
            "stars": int(node.get("stargazerCount") or 0),
            "forks": int(node.get("forkCount") or 0),
            "pushed_at": str(node.get("pushedAt") or ""),
            "created_at": str(node.get("createdAt") or ""),
            "is_archived": bool(node.get("isArchived")),
            "description": clean_line(node.get("description") or ""),
        }
    return found, not_found, remaining


def _rest_fetch_repos(
    slugs: list[str],
    token: str,
    *,
    max_requests: int = 15,
    request_delay: float = REQUEST_DELAY_SECONDS,
    timeout: float = 15.0,
) -> tuple[dict[str, dict[str, Any]], set[str]]:
    """Graceful REST fallback when no GraphQL token is available (strict rate-limit abort, zero retry loops)."""
    headers = {
        "Accept": "application/vnd.github.v3+json",
        "User-Agent": GITHUB_USER_AGENT,
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    found: dict[str, dict[str, Any]] = {}
    not_found: set[str] = set()
    for idx, slug in enumerate(slugs[:max_requests]):
        if idx > 0 and request_delay > 0:
            time.sleep(request_delay)
        url = GITHUB_REST_REPO_URL.format(slug=slug)
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                remaining = _parse_rate_limit_remaining(getattr(resp, "headers", None))
                node = json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            if exc.code in (404, 410):
                not_found.add(slug.lower())
                continue
            if exc.code in (403, 429):
                # Secondary/primary rate limit: abort immediately with zero retries
                break
            continue
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError):
            continue

        if isinstance(node, dict):
            found[slug.lower()] = {
                "canonical_slug": str(node.get("full_name") or slug),
                "stars": int(node.get("stargazers_count") or 0),
                "forks": int(node.get("forks_count") or 0),
                "pushed_at": str(node.get("pushed_at") or ""),
                "created_at": str(node.get("created_at") or ""),
                "is_archived": bool(node.get("archived")),
                "description": clean_line(node.get("description") or ""),
            }
        if remaining is not None and remaining < MIN_RATE_LIMIT_REMAINING:
            break
    return found, not_found


def batch_fetch_github_repos(
    repo_slugs: Iterable[str],
    token: str | None = None,
    *,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    request_delay: float = REQUEST_DELAY_SECONDS,
    now: datetime | None = None,
) -> dict[str, dict[str, Any]]:
    """Batch-fetch GitHub repository metadata via GraphQL (with strict rate-limit hygiene and REST fallback).

    Returns ``{slug_lower: {stars, forks, pushed_at, created_at, is_archived,
    days_since_push, age_days, stars_per_day, canonical_slug, description}}``.
    Deleted/missing repositories (HTTP 404 / GraphQL NOT_FOUND) include ``not_found: True``.
    """
    deduped: dict[str, str] = {}
    for raw in repo_slugs:
        cleaned = clean_line(raw).strip("/")
        if not cleaned or "/" not in cleaned:
            continue
        parts = cleaned.split("/")
        if len(parts) < 2:
            continue
        owner, repo = parts[0], re.sub(r"\.git$", "", parts[1], flags=re.IGNORECASE)
        if not (_GH_SLUG_PART_RE.match(owner) and _GH_SLUG_PART_RE.match(repo)):
            continue
        slug = f"{owner}/{repo}"
        deduped.setdefault(slug.lower(), slug)

    if not deduped:
        return {}

    now_utc = _to_utc(now)
    resolved_token = resolve_github_token(token)
    slug_list = list(deduped.values())
    raw_found: dict[str, dict[str, Any]] = {}
    raw_not_found: set[str] = set()

    if resolved_token:
        step = max(1, min(chunk_size, 50))
        chunks = [slug_list[start : start + step] for start in range(0, len(slug_list), step)]
        for idx, chunk in enumerate(chunks):
            if idx > 0 and request_delay > 0:
                time.sleep(request_delay)
            try:
                found, nf, remaining = _graphql_fetch_chunk(chunk, resolved_token)
                raw_found.update(found)
                raw_not_found.update(nf)
                if remaining is not None and remaining < MIN_RATE_LIMIT_REMAINING:
                    break
            except urllib.error.HTTPError as exc:
                if exc.code in (403, 429):
                    # Primary or secondary rate limit: abort immediately, zero retries, preserve cached metrics
                    break
                # Non-rate-limit HTTP failure (e.g., 5xx): skip remaining batch politely
                break
            except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError):
                break
    else:
        found, nf = _rest_fetch_repos(
            slug_list,
            "",
            max_requests=min(len(slug_list), 15),
            request_delay=request_delay,
        )
        raw_found.update(found)
        raw_not_found.update(nf)

    results: dict[str, dict[str, Any]] = {}
    for slug_lower, info in raw_found.items():
        dsp, age_days, spd = _compute_repo_derived(
            info["stars"],
            info["pushed_at"],
            info["created_at"],
            now_utc,
        )
        results[slug_lower] = {
            **info,
            "days_since_push": dsp,
            "age_days": age_days,
            "stars_per_day": spd,
        }

    for slug_lower in raw_not_found:
        if slug_lower not in results:
            results[slug_lower] = {"not_found": True}

    return results


def update_repo_history(
    history: list[dict[str, Any]] | None,
    stars: int,
    now_utc: datetime,
    *,
    max_days: int = MAX_HISTORY_DAYS,
) -> list[dict[str, Any]]:
    """Maintain a compact daily-checkpoint history (max 14 days) so git diffs stay tiny."""
    day_key = now_utc.strftime("%Y-%m-%d")
    by_day: dict[str, int] = {}
    for pt in history or []:
        if not isinstance(pt, dict):
            continue
        ts_raw = clean_line(pt.get("ts"))
        if not ts_raw:
            continue
        day = ts_raw[:10]
        try:
            by_day[day] = int(pt.get("stars") or 0)
        except (TypeError, ValueError):
            continue
    by_day[day_key] = int(stars)
    ordered_days = sorted(by_day.keys())[-max_days:]
    return [{"ts": d, "stars": by_day[d]} for d in ordered_days]


def compute_velocity_7d(
    entry: Mapping[str, Any],
    *,
    now: datetime | None = None,
) -> tuple[float, float, bool]:
    """Return ``(velocity_7d, lifetime_stars_per_day, has_recent_window)``.

    Falls back to ``lifetime_stars_per_day`` whenever fewer than 24 hours of
    snapshot history exist.
    """
    now_utc = _to_utc(now)
    stars = int(entry.get("stars") or 0)
    _, age_days, lifetime_spd = _compute_repo_derived(
        stars,
        str(entry.get("pushed_at") or ""),
        str(entry.get("created_at") or ""),
        now_utc,
    )

    history = entry.get("history") or []
    parsed_pts: list[tuple[datetime, int]] = []
    for pt in history:
        if not isinstance(pt, dict):
            continue
        dt = _parse_iso_dt(pt.get("ts"))
        if dt is None:
            continue
        try:
            pt_stars = int(pt.get("stars") or 0)
        except (TypeError, ValueError):
            continue
        parsed_pts.append((dt, pt_stars))

    if len(parsed_pts) >= 2:
        parsed_pts.sort(key=lambda x: x[0])
        latest_dt, latest_stars = parsed_pts[-1]
        best_ref: tuple[float, float, int] | None = None
        for dt, ref_stars in parsed_pts[:-1]:
            dt_days = (latest_dt - dt).total_seconds() / 86400.0
            if dt_days < 1.0:
                continue
            dist_from_7d = abs(dt_days - 7.0)
            if best_ref is None or dist_from_7d < best_ref[0]:
                best_ref = (dist_from_7d, dt_days, ref_stars)
        if best_ref is not None:
            _, dt_days, ref_stars = best_ref
            recent_spd = max(0.0, (latest_stars - ref_stars) / dt_days)
            return round(recent_spd, 2), lifetime_spd, True

    return lifetime_spd, lifetime_spd, False


def enrich_snapshot_entry(entry: Mapping[str, Any], *, now: datetime | None = None) -> dict[str, Any]:
    """Compute live derived fields for a single cached github_metrics entry."""
    now_utc = _to_utc(now)
    stars = int(entry.get("stars") or 0)
    forks = int(entry.get("forks") or 0)
    pushed_at = str(entry.get("pushed_at") or "")
    created_at = str(entry.get("created_at") or "")
    is_archived = bool(entry.get("is_archived"))
    dsp, age_days, lifetime_spd = _compute_repo_derived(stars, pushed_at, created_at, now_utc)
    vel_7d, _, has_window = compute_velocity_7d(entry, now=now_utc)
    effective_spd = round(0.6 * vel_7d + 0.4 * lifetime_spd, 2) if has_window else lifetime_spd

    out = {
        "canonical_slug": str(entry.get("canonical_slug") or ""),
        "stars": stars,
        "forks": forks,
        "pushed_at": pushed_at,
        "created_at": created_at,
        "is_archived": is_archived,
        "days_since_push": dsp,
        "age_days": age_days,
        "stars_per_day": lifetime_spd,
        "velocity_7d": vel_7d,
        "has_recent_velocity": has_window,
        "effective_spd": effective_spd,
    }
    if entry.get("description"):
        out["description"] = str(entry["description"])
    return out


def load_github_metrics(
    metrics_path: Path | str | None = None,
    *,
    now: datetime | None = None,
) -> dict[str, dict[str, Any]]:
    """Load cached ``data/github_metrics.json`` and return enriched metrics keyed by ``owner/repo`` lowercase."""
    path = Path(metrics_path) if metrics_path is not None else GITHUB_METRICS_PATH
    payload = load_json(path, default={})
    repos = payload.get("repos") if isinstance(payload, dict) else {}
    if not isinstance(repos, dict):
        return {}
    now_utc = _to_utc(now)
    return {
        str(slug).lower(): enrich_snapshot_entry(entry, now=now_utc)
        for slug, entry in repos.items()
        if isinstance(entry, dict)
    }


def sync_github_metrics(
    repo_slugs: Iterable[str],
    *,
    metrics_path: Path | str | None = None,
    token: str | None = None,
    skip_network: bool = False,
    now: datetime | None = None,
) -> tuple[dict[str, dict[str, Any]], set[str]]:
    """Refresh ``data/github_metrics.json`` via batch GraphQL (or read cached offline).

    Returns ``(enriched_metrics_by_slug_lower, not_found_slugs_lower)``.
    """
    path = Path(metrics_path) if metrics_path is not None else GITHUB_METRICS_PATH
    now_dt = now if now is not None else sh_now()
    now_utc = _to_utc(now_dt)

    existing_payload = load_json(path, default={})
    repos_store: dict[str, dict[str, Any]] = {}
    if isinstance(existing_payload, dict) and isinstance(existing_payload.get("repos"), dict):
        for k, v in existing_payload["repos"].items():
            if isinstance(v, dict):
                repos_store[str(k).lower()] = dict(v)

    not_found_slugs: set[str] = set()
    descriptions: dict[str, str] = {}

    if not skip_network:
        fetched = batch_fetch_github_repos(repo_slugs, token=token, now=now_utc)
        for slug_lower, info in fetched.items():
            if info.get("not_found"):
                not_found_slugs.add(slug_lower)
                continue
            prev = repos_store.get(slug_lower) or {}
            history = update_repo_history(prev.get("history"), info["stars"], now_utc)
            repos_store[slug_lower] = {
                "stars": info["stars"],
                "forks": info["forks"],
                "pushed_at": info["pushed_at"],
                "created_at": info["created_at"],
                "is_archived": info["is_archived"],
                "history": history,
            }
            if info.get("description"):
                descriptions[slug_lower] = info["description"]

        ordered_repos = {k: repos_store[k] for k in sorted(repos_store.keys())}
        updated_iso = now_dt.astimezone(SH_TZ).isoformat(timespec="seconds") if now_dt.tzinfo else now_dt.replace(tzinfo=SH_TZ).isoformat(timespec="seconds")
        save_json(path, {"updated_at": updated_iso, "repos": ordered_repos})

    enriched: dict[str, dict[str, Any]] = {}
    for slug_lower, entry in repos_store.items():
        item = enrich_snapshot_entry(entry, now=now_utc)
        if slug_lower in descriptions:
            item["description"] = descriptions[slug_lower]
        enriched[slug_lower] = item

    return enriched, not_found_slugs


def classify_activity_status(
    *,
    is_archived: bool = False,
    days_since_push: float | None = None,
    stars_per_day: float = 0.0,
    stars: int = 0,
    news_mentions_30d: int = 0,
    has_github: bool = True,
) -> str:
    """Classify standardized activity_status: 'hot' | 'active' | 'cooling' | 'archived' | ''."""
    if is_archived:
        return "archived"
    if has_github and days_since_push is not None:
        if days_since_push > 180.0:
            return "cooling"
        if days_since_push <= 30.0 and (
            stars_per_day >= 25.0
            or (stars >= 5000 and stars_per_day >= 12.0)
            or news_mentions_30d >= 2
        ):
            return "hot"
        return "active"
    if news_mentions_30d >= 2:
        return "hot"
    return ""


def _is_cjk_term(term: str) -> bool:
    return len(_CJK_CHAR_RE.findall(term)) >= 2


def _normalize_aliases(item_id: str, raw_names: str | Iterable[str]) -> list[str]:
    candidates: list[str] = []
    if isinstance(raw_names, str):
        candidates.append(raw_names)
    else:
        for val in raw_names:
            if val:
                candidates.append(str(val))
    for known in KNOWN_ENTITY_ALIASES.get(str(item_id or "").lower(), ()):
        candidates.append(known)

    cleaned: list[str] = []
    seen: set[str] = set()
    for cand in candidates:
        term = clean_line(cand)
        if not term:
            continue
        low = term.lower()
        if low in seen:
            continue
        if _is_cjk_term(term):
            seen.add(low)
            cleaned.append(term)
            continue
        # Strip pure punctuation and guard against short (<3 ASCII chars) or ambiguous English words
        alnum_len = sum(ch.isalnum() for ch in low)
        if alnum_len < 3:
            continue
        if low in AMBIGUOUS_ENTITY_NAMES:
            continue
        seen.add(low)
        cleaned.append(term)
    return cleaned


def build_entity_names_map(
    records: Iterable[Mapping[str, Any]],
) -> dict[str, list[str]]:
    """Build ``{id: [matchable_names]}`` from tools or agents records."""
    names_by_id: dict[str, list[str]] = {}
    for rec in records:
        rid = str(rec.get("id") or "").strip()
        if not rid:
            continue
        raw_list: list[str] = []
        name = clean_line(rec.get("name") or "")
        if name:
            # Strip parenthetical subtitles like "Codex (ChatGPT)" or "小蓝助手 Blue（BlueDoAI）"
            primary = re.split(r"[（(]", name, maxsplit=1)[0].strip()
            if primary:
                raw_list.append(primary)
            if name != primary:
                raw_list.append(name)
        names_by_id[rid] = _normalize_aliases(rid, raw_list)
    return names_by_id


def compute_news_mentions_30d(
    news_items: Iterable[Mapping[str, Any]],
    names_by_id: Mapping[str, str | Iterable[str]],
    *,
    now: datetime | None = None,
    days: int = 30,
) -> dict[str, int]:
    """Count distinct news items from the last ``days`` days mentioning each entity ID."""
    now_utc = _to_utc(now)
    cutoff = now_utc - timedelta(days=days)

    recent_blobs: list[str] = []
    for item in news_items or []:
        if not isinstance(item, Mapping):
            continue
        pub_dt = _parse_iso_dt(item.get("published")) or _parse_iso_dt(item.get("collected_at"))
        if pub_dt is not None and pub_dt < cutoff:
            continue
        parts = [
            clean_line(item.get("title") or ""),
            clean_line(item.get("title_zh") or ""),
            clean_line(item.get("ai_summary") or ""),
            clean_line(item.get("summary_zh") or ""),
            clean_line(item.get("summary") or ""),
        ]
        blob = " ".join(p for p in parts if p)
        if blob:
            recent_blobs.append(blob)

    counts: dict[str, int] = {str(eid): 0 for eid in names_by_id}
    if not recent_blobs:
        return counts

    compiled: dict[str, tuple[list[str], re.Pattern[str] | None]] = {}
    for eid, raw_names in names_by_id.items():
        aliases = _normalize_aliases(str(eid), raw_names)
        cjk_terms: list[str] = []
        ascii_terms: list[str] = []
        for alias in aliases:
            if _is_cjk_term(alias):
                cjk_terms.append(alias.lower())
            else:
                ascii_terms.append(alias)
        rx = (
            re.compile(
                r"(?<![A-Za-z0-9])(?:" + "|".join(re.escape(t) for t in ascii_terms) + r")(?![A-Za-z0-9])",
                re.IGNORECASE,
            )
            if ascii_terms
            else None
        )
        compiled[str(eid)] = (cjk_terms, rx)

    for blob in recent_blobs:
        blob_low = blob.lower()
        for eid, (cjk_terms, rx) in compiled.items():
            matched = False
            if cjk_terms and any(term in blob_low for term in cjk_terms):
                matched = True
            elif rx is not None and rx.search(blob):
                matched = True
            if matched:
                counts[eid] += 1

    return counts


def collect_repo_slugs_from_files(
    tools_path: Path | str | None = None,
    agents_path: Path | str | None = None,
) -> list[str]:
    """Collect all GitHub repo slugs referenced across tools.json and agents.json."""
    slugs: list[str] = []
    for path in (
        Path(tools_path) if tools_path is not None else DATA_DIR / "tools.json",
        Path(agents_path) if agents_path is not None else DATA_DIR / "agents.json",
    ):
        records = load_json(path, default=[])
        if not isinstance(records, list):
            continue
        for rec in records:
            if not isinstance(rec, Mapping):
                continue
            slug = extract_record_github_repo(rec)
            if slug:
                slugs.append(slug)
    return slugs


def refresh_all_github_metrics(*, skip_network: bool = False) -> str:
    """Pipeline entrypoint: sync GitHub GraphQL telemetry for all tools + agents."""
    slugs = collect_repo_slugs_from_files()
    enriched, not_found = sync_github_metrics(slugs, skip_network=skip_network)
    mode = "离线缓存" if skip_network else "GraphQL 实时同步"
    return f"{mode} {len(enriched)} 个 GitHub 仓库指标（失效 {len(not_found)} 个）"


if __name__ == "__main__":
    configure_utf8_stdout()
    print(refresh_all_github_metrics())
