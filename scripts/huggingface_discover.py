#!/usr/bin/env python3
"""HuggingFace 模型发现"""

from __future__ import annotations

import json
import urllib.error
from pathlib import Path
from typing import Any

try:
    from scripts.common import (
        DATA_DIR as DEFAULT_DATA_DIR,
        configure_utf8_stdout,
        fetch_json,
        load_json,
        save_json,
        sh_now_iso,
    )
except ImportError:
    from common import (
        DATA_DIR as DEFAULT_DATA_DIR,
        configure_utf8_stdout,
        fetch_json,
        load_json,
        save_json,
        sh_now_iso,
    )

DATA_DIR = str(DEFAULT_DATA_DIR)

HF_ENDPOINTS = (
    {"name": "trending", "url": "https://huggingface.co/api/models?sort=trendingScore&direction=-1&limit=50"},
    {"name": "likes7d", "url": "https://huggingface.co/api/models?sort=likes7d&limit=50"},
    {"name": "newest", "url": "https://huggingface.co/api/models?sort=createdAt&direction=-1&limit=50"},
    {"name": "text-gen", "url": "https://huggingface.co/api/models?pipeline_tag=text-generation&sort=trendingScore&direction=-1&limit=30"},
    {"name": "multimodal", "url": "https://huggingface.co/api/models?pipeline_tag=image-text-to-text&sort=trendingScore&direction=-1&limit=25"},
    {"name": "text-to-image", "url": "https://huggingface.co/api/models?pipeline_tag=text-to-image&sort=trendingScore&direction=-1&limit=25"},
    {"name": "image-to-video", "url": "https://huggingface.co/api/models?pipeline_tag=image-to-video&sort=trendingScore&direction=-1&limit=20"},
    {"name": "asr", "url": "https://huggingface.co/api/models?pipeline_tag=automatic-speech-recognition&sort=trendingScore&direction=-1&limit=15"},
)


def discover_hf_models() -> str:
    models_path = Path(DATA_DIR) / "models.json"
    existing = load_json(models_path, default=[])

    by_id: dict[str, dict[str, Any]] = {
        m["id"]: m for m in existing if isinstance(m, dict) and m.get("id")
    }
    new_count = 0
    refreshed_count = 0
    collected_at = sh_now_iso()

    for ep in HF_ENDPOINTS:
        try:
            payload = fetch_json(ep["url"], timeout=20.0)
            if not isinstance(payload, list):
                print(f"  ⚠️ HF {ep['name']} 返回非列表响应")
                continue
            for model in payload:
                if not isinstance(model, dict):
                    continue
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
                    rec["collected_at"] = collected_at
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
                    "collected_at": collected_at,
                }
                new_count += 1
        except urllib.error.HTTPError as exc:
            print(f"  ⚠️ HF {ep['name']} 返回 {exc.code}")
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
            print(f"  ⚠️ HF {ep['name']} 失败: {exc}")

    combined = list(by_id.values())
    combined.sort(key=lambda x: x.get("likes", 0), reverse=True)
    combined = combined[:1000]
    save_json(models_path, combined)

    return f"{new_count} 个新模型，刷新 {refreshed_count} 条指标 (总计 {len(combined)})"


if __name__ == "__main__":
    configure_utf8_stdout()
    print(discover_hf_models())
