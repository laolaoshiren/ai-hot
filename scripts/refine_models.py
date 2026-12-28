#!/usr/bin/env python3
"""模型数据精简脚本：去重、过滤量化/二创/噪音版本，只保留核心模型。"""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path
from typing import Any

try:
    from scripts.common import (
        DATA_DIR as DEFAULT_DATA_DIR,
        configure_utf8_stdout,
        load_json,
        save_json,
        sh_now,
    )
except ImportError:
    from common import (
        DATA_DIR as DEFAULT_DATA_DIR,
        configure_utf8_stdout,
        load_json,
        save_json,
        sh_now,
    )

DATA_DIR = str(DEFAULT_DATA_DIR)
MODELS_PATH = str(DEFAULT_DATA_DIR / "models.json")

NOISE_PATTERNS = [
    r"gguf", r"gptq", r"awq", r"exl2", r"ggml", r"mlx", r"coreml",
    r"uncensored", r"distill", r"quant", r"int8", r"int4", r"fp8",
    r"mxfp4", r"4bit", r"6bit", r"8bit", r"crack", r"abliterated",
]
_NOISE_RE = re.compile("|".join(NOISE_PATTERNS))

PREFERRED_AUTHORS = {
    "openai", "openai-community", "meta-llama", "meta", "google", "qwen", "zai-org", "moonshotai",
    "black-forest-labs", "stabilityai", "deepseek-ai", "deepseek", "mistralai",
    "microsoft", "tencent", "baai", "tiiuae", "runwayml", "hunyuan", "nvidia",
    "tongyi-mai", "lightricks", "minimaxai", "inclusionai", "stepfun-ai", "xiaomi",
    "bytedance-seed", "apple", "facebook", "openbmb", "allenai", "wan-ai",
}

PIPELINE_LIMITS = {
    "text-generation": 24,
    "image-text-to-text": 20,
    "text-to-image": 18,
    "automatic-speech-recognition": 10,
    "text-to-speech": 8,
    "image-to-video": 8,
    "video-to-video": 8,
    "any-to-any": 8,
    "image-to-3d": 6,
    "translation": 6,
    "other": 12,
}


def is_noise_model(model: dict[str, Any]) -> bool:
    text = " ".join([
        model.get("name", "") or "",
        model.get("display_name", "") or "",
        model.get("author", "") or "",
        " ".join(model.get("tags", []) or []),
    ]).lower()
    return bool(_NOISE_RE.search(text))


def canonical_key(model: dict[str, Any]) -> str:
    name = (model.get("name") or "").strip().lower()
    author = (model.get("author") or "").strip().lower()
    url = (model.get("url") or "").strip().lower()

    if url:
        return url

    base = name.split("/")[-1] if name else (model.get("display_name") or "").strip().lower()
    base = re.sub(r"\s+", "-", base)
    base = re.sub(r"[^a-z0-9.+_-]+", "-", base)
    base = re.sub(r"-+", "-", base).strip("-")

    if author and base:
        return f"{author}/{base}"
    return name or base


def score_model(model: dict[str, Any], *, current_year: int | None = None) -> int:
    score = 0
    author = (model.get("author") or "").lower()
    url = (model.get("url") or "").lower()
    source = (model.get("source") or "").lower()
    likes = int(model.get("likes") or 0)
    downloads = int(model.get("downloads") or 0)

    if author in PREFERRED_AUTHORS:
        score += 100000
    if author and f"/{author}/" in url:
        score += 50000
    if source == "seed":
        score += 20000
    if source.startswith("hf-"):
        score += 5000

    score += likes * 10
    score += min(downloads // 100, 5000)

    # 动态按当前年份奖励近期发布的开源旗舰，避免老模型长期占满分类配额
    ref_year = current_year if current_year is not None else sh_now().year
    created = str(model.get("created_at") or "")
    if len(created) >= 4 and created[:4].isdigit():
        year = int(created[:4])
        if year >= ref_year:
            score += 25000
        elif year >= ref_year - 1:
            score += 12000

    if is_noise_model(model):
        score -= 200000

    return score


def normalize_model(model: dict[str, Any]) -> dict[str, Any]:
    if not model.get("display_name"):
        name = model.get("name", "")
        if "/" in name:
            name = name.split("/")[-1]
        model["display_name"] = name
    return model


def refine_models() -> str:
    models_path = Path(MODELS_PATH)
    models = load_json(models_path, default=[])
    if not models:
        return "无模型数据，跳过"

    print(f"原始模型数量: {len(models)}")
    ref_year = sh_now().year
    normalized = [normalize_model(dict(m)) for m in models]

    deduped: dict[str, dict[str, Any]] = {}
    removed_noise = 0
    replaced_by_better = 0

    for model in normalized:
        if is_noise_model(model):
            removed_noise += 1
            continue

        key = canonical_key(model)
        current_score = score_model(model, current_year=ref_year)
        existing = deduped.get(key)
        if not existing:
            deduped[key] = model
            continue

        if current_score > score_model(existing, current_year=ref_year):
            deduped[key] = model
            replaced_by_better += 1

    core_models = list(deduped.values())
    print(f"过滤噪音版本: {removed_noise} 个")
    print(f"去重后核心模型: {len(core_models)} 个")

    by_pipeline: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for model in core_models:
        tag = model.get("pipeline_tag") or "other"
        by_pipeline[tag].append(model)

    refined: list[dict[str, Any]] = []
    for tag, group in by_pipeline.items():
        limit = PIPELINE_LIMITS.get(tag, 10)
        sorted_group = sorted(group, key=lambda m: score_model(m, current_year=ref_year), reverse=True)
        kept = sorted_group[:limit]
        refined.extend(kept)
        print(f"  {tag}: {len(group)} → {len(kept)}")

    refined.sort(key=lambda m: score_model(m, current_year=ref_year), reverse=True)

    for idx, model in enumerate(refined, start=1):
        model["display_priority"] = idx
        model["is_core"] = True

    save_json(models_path, refined)

    print(f"\n✅ 模型精简完成: {len(models)} → {len(refined)}")
    print(f"✅ 去重替换更优版本: {replaced_by_better}")
    print("已保存到 models.json")
    return f"精简模型 {len(models)} → {len(refined)} 个（过滤噪音 {removed_noise} 个）"


if __name__ == "__main__":
    configure_utf8_stdout()
    refine_models()
