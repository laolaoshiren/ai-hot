#!/usr/bin/env python3
"""GitHub 热度追踪 - 记录 stars 变化计算加速度"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

try:
    from scripts.common import (
        DATA_DIR as DEFAULT_DATA_DIR,
        SH_TZ,
        configure_utf8_stdout,
        load_json,
        save_json,
        sh_now,
    )
except ImportError:
    from common import (
        DATA_DIR as DEFAULT_DATA_DIR,
        SH_TZ,
        configure_utf8_stdout,
        load_json,
        save_json,
        sh_now,
    )

DATA_DIR = str(DEFAULT_DATA_DIR)


def _parse_tracked_at(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=SH_TZ)
    return dt


def track_github_trending() -> str:
    data_dir = Path(DATA_DIR)
    projects_path = data_dir / "projects.json"
    trending_path = data_dir / "trending.json"

    if not projects_path.exists():
        return "无项目数据，跳过"

    projects = load_json(projects_path, default=[])
    prev_payload = load_json(trending_path, default={})
    prev_trending = {
        t["id"]: t
        for t in (prev_payload.get("rankings", []) if isinstance(prev_payload, dict) else [])
        if isinstance(t, dict) and t.get("id")
    }

    now_dt = sh_now()
    now_iso = now_dt.isoformat(timespec="seconds")
    rankings: list[dict[str, Any]] = []

    for proj in projects[:200]:  # 只追踪 top 200
        pid = proj["id"]
        current_stars = proj.get("stars", 0) or 0
        prev = prev_trending.get(pid, {})

        prev_stars = prev.get("stars", current_stars) or 0
        prev_dt = _parse_tracked_at(prev.get("tracked_at"))

        velocity = 0.0
        if prev_dt is not None and prev_stars:
            hours = max(1.0, (now_dt - prev_dt).total_seconds() / 3600.0)
            velocity = (current_stars - prev_stars) / hours

        rankings.append({
            "id": pid,
            "name": proj["name"],
            "display_name": proj.get("display_name", ""),
            "url": proj["url"],
            "description": proj.get("description", ""),
            "stars": current_stars,
            "prev_stars": prev_stars,
            "velocity_per_hour": round(velocity, 2),
            "velocity_per_day": round(velocity * 24, 1),
            "language": proj.get("language", ""),
            "tracked_at": now_iso,
        })

    rankings.sort(key=lambda x: x["velocity_per_day"], reverse=True)

    trending = {
        "updated_at": now_iso,
        "rankings": rankings[:100],
        "top_risers": [r for r in rankings if r["velocity_per_day"] > 10][:20],
    }

    save_json(trending_path, trending)

    hot_count = len(trending["top_risers"])
    return f"追踪 {len(rankings)} 个项目, {hot_count} 个热度飙升"


if __name__ == "__main__":
    configure_utf8_stdout()
    print(track_github_trending())
