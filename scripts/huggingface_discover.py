#!/usr/bin/env python3
"""HuggingFace 模型发现"""

import os
import json
from datetime import datetime

try:
    import requests
except ImportError:
    os.system("pip install requests -q")
    import requests

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")

HF_ENDPOINTS = [
    {"name": "trending", "url": "https://huggingface.co/api/models?sort=trendingScore&direction=-1&limit=50"},
    {"name": "likes7d", "url": "https://huggingface.co/api/models?sort=likes7d&limit=50"},
    {"name": "newest", "url": "https://huggingface.co/api/models?sort=createdAt&direction=-1&limit=50"},
    {"name": "text-gen", "url": "https://huggingface.co/api/models?pipeline_tag=text-generation&sort=trendingScore&direction=-1&limit=30"},
    {"name": "multimodal", "url": "https://huggingface.co/api/models?pipeline_tag=image-text-to-text&sort=trendingScore&direction=-1&limit=25"},
    {"name": "text-to-image", "url": "https://huggingface.co/api/models?pipeline_tag=text-to-image&sort=trendingScore&direction=-1&limit=25"},
    {"name": "image-to-video", "url": "https://huggingface.co/api/models?pipeline_tag=image-to-video&sort=trendingScore&direction=-1&limit=20"},
    {"name": "asr", "url": "https://huggingface.co/api/models?pipeline_tag=automatic-speech-recognition&sort=trendingScore&direction=-1&limit=15"},
]


def discover_hf_models():
    existing = []
    models_path = os.path.join(DATA_DIR, "models.json")
    if os.path.exists(models_path):
        with open(models_path, encoding="utf-8") as f:
            existing = json.load(f)

    by_id = {m["id"]: m for m in existing if m.get("id")}
    new_count = 0
    refreshed_count = 0
    headers = {"User-Agent": "AI-Hot-Bot/2.0 (https://aihot.bt199.com)"}

    for ep in HF_ENDPOINTS:
        try:
            resp = requests.get(ep["url"], headers=headers, timeout=20)
            if resp.status_code != 200:
                print(f"  ⚠️ HF {ep['name']} 返回 {resp.status_code}")
                continue
            for model in resp.json():
                raw_id = model.get("id", "")
                if not raw_id:
                    continue
                mid = f"hf-{raw_id.replace('/', '--')}"
                if mid in by_id:
                    rec = by_id[mid]
                    rec["likes"] = max(int(rec.get("likes") or 0), int(model.get("likes") or 0))
                    rec["downloads"] = int(model.get("downloads") or rec.get("downloads") or 0)
                    if model.get("pipeline_tag"):
                        rec["pipeline_tag"] = model["pipeline_tag"]
                    if model.get("createdAt") and not rec.get("created_at"):
                        rec["created_at"] = model["createdAt"]
                    if model.get("tags"):
                        rec["tags"] = model["tags"]
                    rec["collected_at"] = datetime.now().isoformat()
                    refreshed_count += 1
                    continue

                by_id[mid] = {
                    "id": mid,
                    "name": raw_id,
                    "display_name": raw_id.split("/")[-1],
                    "url": f"https://huggingface.co/{raw_id}",
                    "author": raw_id.split("/")[0] if "/" in raw_id else "",
                    "pipeline_tag": model.get("pipeline_tag", ""),
                    "likes": model.get("likes", 0),
                    "downloads": model.get("downloads", 0),
                    "tags": model.get("tags", []),
                    "created_at": model.get("createdAt", ""),
                    "source": f"hf-{ep['name']}",
                    "collected_at": datetime.now().isoformat(),
                }
                new_count += 1
        except Exception as e:
            print(f"  ⚠️ HF {ep['name']} 失败: {e}")

    combined = list(by_id.values())
    combined.sort(key=lambda x: x.get("likes", 0), reverse=True)
    combined = combined[:1000]

    with open(models_path, "w", encoding="utf-8") as f:
        json.dump(combined, f, ensure_ascii=False, indent=2)

    return f"{new_count} 个新模型，刷新 {refreshed_count} 条指标 (总计 {len(combined)})"
