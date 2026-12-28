#!/usr/bin/env python3
"""链接健康检查：轮询检测 tools/agents/projects/models 链接状态，隔离确认死链（404/410）而不破坏构建。"""

import json
import os
from datetime import datetime

try:
    import requests
except ImportError:
    os.system("pip install requests -q")
    import requests

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")

# 只有明确的「页面不存在」才算死链。
# 403 是目标站反爬、429 是限流、5xx 可能是瞬时抖动，不误判为死链。
DEAD_STATUS = {404, 410}
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
}


def check_url(url, timeout=10):
    """先尝试 HEAD，遇到 405/403/400/404/5xx 再用流式 GET 复核，避免误报。"""
    try:
        resp = requests.head(url, timeout=timeout, allow_redirects=True, headers=HEADERS)
        if resp.status_code in (400, 403, 404, 405, 500, 501, 503):
            get_resp = requests.get(url, timeout=timeout, allow_redirects=True, headers=HEADERS, stream=True)
            status = get_resp.status_code
            get_resp.close()
            return status
        return resp.status_code
    except Exception:
        return 0


def _pick_batch(items, batch_size):
    """优先检查从未检查过、之前标记异常、或最久未检查的条目。"""
    indexed = []
    for idx, item in enumerate(items):
        url = str(item.get("url") or "").strip()
        if not url.startswith("http"):
            continue
        last_checked = str(item.get("link_checked_at") or "")
        is_flagged = 0 if item.get("link_status") == "dead" else 1
        indexed.append((is_flagged, last_checked, idx, item))
    indexed.sort(key=lambda x: (x[0], x[1], x[2]))
    return [entry[3] for entry in indexed[:batch_size]]


def quick_check(per_file_limit=15):
    """轮询检查 tools/agents/projects/models 的链接健康度，并写回 link_status。"""
    files_to_check = ["tools.json", "agents.json", "projects.json", "models.json"]
    broken = []
    checked_total = 0
    now_iso = datetime.now().isoformat(timespec="seconds")

    for fname in files_to_check:
        fpath = os.path.join(DATA_DIR, fname)
        if not os.path.exists(fpath):
            continue
        with open(fpath, encoding="utf-8") as f:
            items = json.load(f)
        if not isinstance(items, list):
            continue

        batch = _pick_batch(items, per_file_limit)
        changed = False
        for item in batch:
            url = item.get("url", "")
            if not url:
                continue
            status = check_url(url)
            checked_total += 1
            item["link_checked_at"] = now_iso
            changed = True

            if status in DEAD_STATUS:
                item["link_status"] = "dead"
                item["link_http_status"] = status
                broken.append({
                    "id": item.get("id", ""),
                    "name": item.get("name", ""),
                    "url": url,
                    "status": status,
                    "file": fname,
                    "checked_at": now_iso,
                })
            elif 200 <= status < 400 or status in (401, 403, 429):
                item["link_status"] = "ok"
                item.pop("link_http_status", None)

        if changed:
            with open(fpath, "w", encoding="utf-8") as f:
                json.dump(items, f, ensure_ascii=False, indent=2)

    broken_path = os.path.join(DATA_DIR, "broken_links.json")
    existing_broken = []
    if os.path.exists(broken_path):
        with open(broken_path, encoding="utf-8") as f:
            existing_broken = json.load(f)

    # 清除已恢复正常的链接记录
    recovered_urls = set()
    for fname in ("tools.json", "agents.json"):
        fpath = os.path.join(DATA_DIR, fname)
        if os.path.exists(fpath):
            with open(fpath, encoding="utf-8") as f:
                for it in json.load(f):
                    if it.get("link_status") == "ok" and it.get("url"):
                        recovered_urls.add(it["url"])

    merged = [b for b in existing_broken if b.get("url") not in recovered_urls]
    merged.extend(broken)
    seen = {}
    for entry in merged:
        seen[(entry.get("id", ""), entry.get("url", ""))] = entry
    merged = list(seen.values())[-200:]
    with open(broken_path, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)

    return f"抽检 {checked_total} 条链接，发现 {len(broken)} 个确认死链（累计记录 {len(merged)}）"


if __name__ == "__main__":
    print(quick_check())
