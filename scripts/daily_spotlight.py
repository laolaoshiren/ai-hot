#!/usr/bin/env python3
"""每日精选 v3 - 从高分精选工具 + 高星 Agent + 前沿旗舰模型中按日轮换，自动过滤死链与低质占位条目。"""

import hashlib
import json
import os
from datetime import datetime, timedelta, timezone

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
SH_TZ = timezone(timedelta(hours=8))

MIN_TOOL_HEAT_SCORE = 78
MIN_AGENT_STARS = 5000
PLACEHOLDER_PREFIX = "GitHub 开源 "


def _is_valid_link(item):
    url = str(item.get("url") or "").strip()
    if not url.startswith("http"):
        return False
    if item.get("link_status") == "dead":
        return False
    return True


def _zh_chars(text):
    return sum("\u4e00" <= ch <= "\u9fff" for ch in str(text or ""))


def _load_json(filename):
    path = os.path.join(DATA_DIR, filename)
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def build_spotlight_pools():
    pools = {"tool": [], "model": [], "agent": []}

    tools = _load_json("tools.json") or []
    for t in tools:
        if not _is_valid_link(t):
            continue
        if t.get("legacy") or t.get("is_directory"):
            continue
        heat = int(t.get("heat_score") if t.get("heat_score") is not None else (t.get("score") or 0))
        if heat < MIN_TOOL_HEAT_SCORE:
            continue
        desc = str(t.get("description") or "").strip()
        if _zh_chars(desc) < 6:
            continue
        pools["tool"].append({
            "id": t.get("id", ""),
            "name": t["name"],
            "url": t.get("url", ""),
            "internal_url": f"/tools/{t.get('id')}/" if t.get("id") else "",
            "type": "tool",
            "description": desc,
            "pricing": t.get("pricing", ""),
            "category": t.get("category", ""),
            "icon_url": t.get("icon_url", ""),
            "score": heat,
            "heat_score": heat,
        })

    agents = _load_json("agents.json") or []
    for a in agents:
        if not _is_valid_link(a):
            continue
        stars = int(a.get("stars") or 0)
        rank_score = int(a.get("rank_score") or stars)
        if not (a.get("featured_flagship") or a.get("trending") or rank_score >= MIN_AGENT_STARS):
            continue
        desc = str(a.get("description") or "").strip()
        if _zh_chars(desc) < 6 or desc.startswith(PLACEHOLDER_PREFIX):
            continue
        pools["agent"].append({
            "id": a.get("id", ""),
            "name": a["name"],
            "url": a.get("url", ""),
            "type": "agent",
            "description": desc,
            "pricing": a.get("pricing", ""),
            "category": a.get("type", ""),
            "icon_url": a.get("icon_url", ""),
            "stars": stars,
            "rank_score": rank_score,
        })

    curated = _load_json("models_curated.json") or {}
    for m in curated.get("items", []):
        if not _is_valid_link(m):
            continue
        if m.get("category") not in ("top", "coding", "open", "multimodal"):
            continue
        why = str(m.get("why") or "").strip()
        if _zh_chars(why) < 6:
            continue
        pools["model"].append({
            "name": m["name"],
            "url": m.get("url", ""),
            "type": "model",
            "description": why,
            "pricing": m.get("pricing_display") or m.get("meta") or "",
            "category": m.get("badge") or m.get("category") or "",
            "provider": m.get("provider", ""),
            "icon_url": m.get("icon_url", ""),
        })

    # 固定排序确保同一天多次运行结果完全幂等
    pools["tool"].sort(key=lambda x: (-x["score"], x["name"]))
    pools["agent"].sort(key=lambda x: (-x["rank_score"], x["name"]))
    pools["model"].sort(key=lambda x: (x["name"],))
    return pools


def _pick_from_pool(pool, seed_str, exclude_names):
    eligible = [x for x in pool if x["name"] not in exclude_names]
    if not eligible:
        return None
    digest = int(hashlib.sha256(seed_str.encode("utf-8")).hexdigest()[:8], 16)
    return eligible[digest % len(eligible)]


def select_daily_spotlight(now=None):
    now_dt = now or datetime.now(SH_TZ)
    date_str = now_dt.strftime("%Y-%m-%d")
    day_num = now_dt.timetuple().tm_yday

    pools = build_spotlight_pools()
    non_empty_types = [t for t in ("tool", "model", "agent") if pools[t]]
    if not non_empty_types:
        return "无候选数据"

    # 按日轮换主角类型（tool -> model -> agent）
    primary_type = non_empty_types[day_num % len(non_empty_types)]
    selected = _pick_from_pool(pools[primary_type], f"{date_str}:primary:{primary_type}", set())
    if not selected:
        return "无候选数据"

    used_names = {selected["name"]}
    alternates = []
    # 3 个备选尽量覆盖所有不同类型，保证多元
    alt_order = [t for t in ("tool", "model", "agent") if t != primary_type and pools[t]] + [primary_type]
    for slot_idx, pool_type in enumerate(alt_order):
        if len(alternates) >= 3:
            break
        pick = _pick_from_pool(pools[pool_type], f"{date_str}:alt:{slot_idx}:{pool_type}", used_names)
        if pick:
            used_names.add(pick["name"])
            alternates.append(pick)

    # 若仍不足 3 个，从全部非空池补齐
    if len(alternates) < 3:
        combined = [x for t in non_empty_types for x in pools[t]]
        for extra_idx in range(len(combined)):
            if len(alternates) >= 3:
                break
            pick = _pick_from_pool(combined, f"{date_str}:extra:{extra_idx}", used_names)
            if pick:
                used_names.add(pick["name"])
                alternates.append(pick)

    output = {
        "updated_at": now_dt.isoformat(),
        "date": date_str,
        "spotlight": selected,
        "alternates": alternates,
    }

    spotlight_path = os.path.join(DATA_DIR, "daily.json")
    with open(spotlight_path, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    return f"今日精选: {selected['name']} ({selected['type']})，备选 {len(alternates)} 个"


if __name__ == "__main__":
    print(select_daily_spotlight())
