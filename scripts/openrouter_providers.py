#!/usr/bin/env python3
"""自动同步 OpenRouter 模型提供商实时索引，按近180天前沿基准与发新动量客观排序，强保护核心合作链接。"""

from __future__ import annotations

import json
import math
import os
import re
import urllib.request
from datetime import datetime, timezone
from typing import Any

try:
    from scripts.common import configure_utf8_stdout
    from scripts.icon_resolver import resolve_icon
except ModuleNotFoundError:
    from common import configure_utf8_stdout
    from icon_resolver import resolve_icon

DATA_DIR = os.path.join(os.path.dirname(__file__), '..', 'data')
PROVIDERS_PATH = os.path.join(DATA_DIR, 'providers.json')
OPENROUTER_SNAPSHOT_PATH = os.path.join(DATA_DIR, 'openrouter_models_snapshot.json')
MODELS_LIVE_PATH = os.path.join(os.path.dirname(__file__), '..', 'site', 'static', 'models-live.json')
OPENROUTER_MODELS_URL = 'https://openrouter.ai/api/v1/models'

# 严禁改写或丢失的 4 条核心合作/邀请链接（按 provider id 强保护）
PROTECTED_AFFILIATE_URLS = {
    'xiaomi': 'https://platform.xiaomimimo.com?ref=A3JKSD',
    'zenmux': 'https://zenmux.ai/invite/16U6FF',
    'siliconflow': 'https://cloud.siliconflow.cn/i/Ngl1oB14',
    'volcengine': 'https://volcengine.com/L/A3Cm9GB_3J4/',
}

PROVIDER_PREFIX_MAP = {
    'openai': ['openai'],
    'anthropic': ['anthropic'],
    'google': ['google'],
    'deepseek': ['deepseek'],
    'alibaba': ['qwen', 'alibaba'],
    'baidu': ['baidu'],
    'bytedance': ['bytedance-seed', 'bytedance'],
    'tencent': ['tencent'],
    'moonshot': ['moonshotai'],
    'zhipu': ['z-ai'],
    'minimax': ['minimax'],
    'xiaomi': ['xiaomi'],
    'mistral': ['mistralai'],
    'meta': ['meta', 'meta-llama'],
    'xai': ['x-ai'],
    'nvidia': ['nvidia'],
    'stepfun': ['stepfun'],
    'inclusionai': ['inclusionai'],
    'amazon': ['amazon'],
    'perplexity': ['perplexity'],
    'cohere': ['cohere'],
    'microsoft': ['microsoft'],
    'allenai': ['allenai'],
    'upstage': ['upstage'],
    'liquid': ['liquid'],
    'nousresearch': ['nousresearch'],
    'arcee-ai': ['arcee-ai'],
    'aion-labs': ['aion-labs'],
    'rekaai': ['rekaai'],
    'sakana': ['sakana'],
    'thinkingmachines': ['thinkingmachines'],
    'inflection': ['inflection'],
    'morph': ['morph'],
    'relace': ['relace'],
    'thedrummer': ['thedrummer'],
    'sao10k': ['sao10k'],
    'poolside': ['poolside'],
    'ibm-granite': ['ibm-granite'],
    'inception': ['inception'],
    'kwaipilot': ['kwaipilot'],
    'nex-agi': ['nex-agi'],
    'prime-intellect': ['prime-intellect'],
    'moondream': ['moondream'],
    'particle-ai': ['particle-ai'],
    'prism-ml': ['prism-ml'],
    'scaledown': ['scaledown'],
    'perceptron': ['perceptron'],
    'inference-net': ['inference-net'],
    'aws-bedrock': [],
    'azure-openai': [],
    'google-vertex-ai': [],
    'aliyun-bailian': [],
    'modelscope': [],
    'openrouter': [],
    'together': [],
    'groq': [],
    'fireworks': [],
    'cerebras': [],
    'cloudflare-workers-ai': [],
    'deepinfra': [],
    'huggingface-inference': [],
    'replicate': [],
    'fal-ai': [],
    'github-models': [],
    'siliconflow': [],
    'volcengine': [],
    'zenmux': [],
    'opencode-zen': [],
    'ollama': [],
    'command-code': [],
}

PLATFORM_IDS = {
    'zenmux', 'siliconflow', 'volcengine', 'openrouter',
    'aliyun-bailian', 'aws-bedrock', 'azure-openai', 'google-vertex-ai',
    'groq', 'fireworks', 'together', 'cerebras', 'cloudflare-workers-ai', 'deepinfra',
    'ollama', 'opencode-zen', 'github-models', 'modelscope',
    'huggingface-inference', 'replicate', 'fal-ai', 'command-code',
}

MODEL_AUTHOR_IDS = {
    'openai', 'anthropic', 'google', 'deepseek', 'alibaba', 'baidu', 'bytedance',
    'tencent', 'moonshot', 'zhipu', 'minimax', 'xiaomi', 'mistral', 'meta', 'xai', 'nvidia',
    'stepfun', 'inclusionai', 'amazon', 'perplexity', 'cohere', 'microsoft', 'allenai',
    'upstage', 'liquid', 'nousresearch', 'arcee-ai', 'aion-labs', 'rekaai', 'sakana',
    'thinkingmachines', 'inflection', 'morph', 'relace',
}

DOMESTIC_PREFIXES = {
    'xiaomi', 'qwen', 'minimax', 'z-ai', 'moonshotai', 'deepseek', 'baidu',
    'bytedance-seed', 'tencent', 'stepfun', 'inclusionai', 'kwaipilot',
}

NON_MODEL_VARIANT_TOKENS = (
    ':batch', '(batch)', ':tee', '(tee)', ':nitro', ':floor', ':exacto', ':extended',
)

PLATFORM_DESCRIPTIONS = {
    'zenmux': '多模型 API 聚合平台，统一接入 DeepSeek、Claude、GPT 等主流旗舰并提供体验额度',
    'siliconflow': '国产高性价比开源与商用模型推理平台，支持快速 API 接入与免费额度',
    'volcengine': '字节跳动旗下云端大模型推理平台，提供豆包/Seed 与主流开源模型企业级托管',
    'openrouter': '全球主流 AI 模型统一路由网关，一套 OpenAI 兼容接口调用数百款前沿模型',
    'aliyun-bailian': '阿里云官方大模型服务平台（DashScope），一站式调用通义千问全系与多模态 API',
    'aws-bedrock': 'AWS 企业级托管基础模型平台，集成 Claude、Nova、Llama 等主流商用与开源模型',
    'azure-openai': '微软云企业级 OpenAI 与前沿模型托管平台，主打合规、SLA 与私有网络接入',
    'google-vertex-ai': 'Google Cloud 企业级 AI 开发与模型托管平台，统一接入 Gemini、Claude 与开源模型',
    'groq': '基于 LPU 硬件的超低延迟云端推理平台，提供免费额度与实时吞吐能力',
    'fireworks': '高性能开源模型推理与微调云平台，主打低延迟函数调用、结构化输出与高并发吞吐',
    'together': '面向开源大模型的云端高速推理与微调平台，覆盖最新开源旗舰权重',
    'cerebras': '基于晶圆级引擎（WSE）的超高速模型推理 API，提供数千 tokens/s 级别实时生成速度',
    'cloudflare-workers-ai': 'Cloudflare 全球边缘网络 Serverless AI 推理平台，低延迟免运维按用量计费',
    'deepinfra': '高性价比开源大语言模型与多模态 Serverless API 推理云，支持 OpenAI 兼容协议',
    'ollama': '本地与云端一体化开源模型运行平台，一条命令即可拉取和调用开源大模型',
    'opencode-zen': '面向 AI 编程场景精选路由的聚合 API，聚合高频编码旗舰与免费模型',
    'github-models': 'GitHub 官方开发者模型游乐场与免费原型 API，直接通过 GitHub Token 试用前沿模型',
    'modelscope': '阿里达摩院发起的中文开源模型社区（魔搭），提供免费推理 API 与海量国产权重托管',
    'huggingface-inference': 'Hugging Face 官方多路由推理入口，统一分发开源大模型与多模态任务至多家高速算力商',
    'replicate': '面向开发者的云端开源模型 API 平台，尤其擅长图像、视频、音频等多模态一键部署',
    'fal-ai': '专为实时生成式媒体打造的极速推理云，主打 FLUX、Kling、视频与语音模型低延迟 API',
    'command-code': '面向开发者的多模型编码 API 聚合入口，支持主流编程旗舰快速切换',
}

# 平台型提供商分层实力评分（国内直连合作通道 + OpenRouter -> 顶级云厂商 -> 高速推理云 -> 开源/开发者生态）
PLATFORM_SCORES = {
    'zenmux': 96.0,
    'siliconflow': 95.0,
    'volcengine': 94.0,
    'openrouter': 93.0,
    'aliyun-bailian': 90.0,
    'aws-bedrock': 88.0,
    'azure-openai': 87.0,
    'google-vertex-ai': 86.0,
    'groq': 84.0,
    'fireworks': 83.0,
    'together': 82.0,
    'cerebras': 81.0,
    'cloudflare-workers-ai': 80.0,
    'deepinfra': 79.0,
    'ollama': 78.0,
    'opencode-zen': 77.0,
    'github-models': 76.0,
    'modelscope': 75.0,
    'huggingface-inference': 74.0,
    'replicate': 72.0,
    'fal-ai': 71.0,
    'command-code': 68.0,
}

# 平台自定义图标域名（避免依赖未修改的 icon_resolver 映射）
PLATFORM_ICON_URLS = {
    'aliyun-bailian': 'https://www.google.com/s2/favicons?domain=alibabacloud.com&sz=64',
    'google-vertex-ai': 'https://www.google.com/s2/favicons?domain=cloud.google.com&sz=64',
    'fireworks': 'https://www.google.com/s2/favicons?domain=fireworks.ai&sz=64',
    'cerebras': 'https://www.google.com/s2/favicons?domain=cerebras.ai&sz=64',
    'cloudflare-workers-ai': 'https://www.google.com/s2/favicons?domain=cloudflare.com&sz=64',
    'deepinfra': 'https://www.google.com/s2/favicons?domain=deepinfra.com&sz=64',
    'github-models': 'https://github.com/github.png?size=128',
    'modelscope': 'https://www.google.com/s2/favicons?domain=modelscope.cn&sz=64',
    'huggingface-inference': 'https://www.google.com/s2/favicons?domain=huggingface.co&sz=64',
    'replicate': 'https://www.google.com/s2/favicons?domain=replicate.com&sz=64',
    'fal-ai': 'https://www.google.com/s2/favicons?domain=fal.ai&sz=64',
}

BENCHMARK_WINDOW_DAYS = 180
RECENT_LAUNCH_DAYS = 90


def is_variant_model(model: dict[str, Any]) -> bool:
    mid = (model.get('id') or '').lower()
    name = (model.get('name') or '').lower()
    blob = f'{mid} {name}'
    return any(tok in blob for tok in NON_MODEL_VARIANT_TOKENS)


def is_alias_prefix(prefix: Any) -> bool:
    return not prefix or str(prefix).startswith('~')


def fetch_openrouter_models(*, skip_network: bool = False) -> list[dict[str, Any]]:
    fixture = os.environ.get('OPENROUTER_MODELS_FIXTURE')
    if fixture and os.path.exists(fixture):
        with open(fixture, 'r', encoding='utf-8') as f:
            payload = json.load(f)
        return payload.get('data', payload) if isinstance(payload, dict) else payload

    if skip_network and os.path.exists(OPENROUTER_SNAPSHOT_PATH):
        with open(OPENROUTER_SNAPSHOT_PATH, 'r', encoding='utf-8') as f:
            payload = json.load(f)
        return payload.get('data', payload) if isinstance(payload, dict) else payload

    try:
        req = urllib.request.Request(OPENROUTER_MODELS_URL, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.load(resp).get('data', [])
    except Exception:
        if os.path.exists(OPENROUTER_SNAPSHOT_PATH):
            with open(OPENROUTER_SNAPSHOT_PATH, 'r', encoding='utf-8') as f:
                payload = json.load(f)
            return payload.get('data', payload) if isinstance(payload, dict) else payload
        raise


def ts_to_date(ts: Any) -> str:
    if not ts:
        return ''
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime('%Y-%m-%d')


def clean_model_name(name: Any) -> str:
    if not name:
        return ''
    out = str(name).strip()
    # 剥离任意 "<Provider>: " 前缀（含 SpaceXSI:、StepFun:、inclusionAI: 等）
    if re.match(r'^[A-Za-z0-9._\- ]{2,32}:\s+', out):
        out = out.split(':', 1)[1].strip()
    out = re.sub(r'\s*\((?:batch|tee|free)\)\s*$', '', out, flags=re.I)
    return re.sub(r'\s{2,}', ' ', out).strip()


def filter_clean_models(models: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """过滤掉 :batch/:tee/:nitro 等非独立变体，并在有标准版时跳过 :free 重复项。"""
    non_variants = [m for m in models if not is_variant_model(m)]
    base_ids = {
        (m.get('id') or '').lower()
        for m in non_variants
        if not (m.get('id') or '').lower().endswith(':free')
    }
    cleaned = []
    seen_names = set()
    for m in sorted(non_variants, key=lambda x: x.get('created', 0), reverse=True):
        mid = (m.get('id') or '').lower()
        if mid.endswith(':free') and mid[:-5] in base_ids:
            continue
        cname = clean_model_name(m.get('name') or mid)
        key = cname.lower()
        if key in seen_names:
            continue
        seen_names.add(key)
        cleaned.append(m)
    return cleaned


def derive_modalities(models: list[dict[str, Any]]) -> list[str]:
    labels = []
    seen = set()
    for m in models[:8]:
        arch = m.get('architecture') or {}
        inputs = arch.get('input_modalities') or []
        outputs = arch.get('output_modalities') or []
        merged = set(inputs) | set(outputs)
        for mod, label in (
            ('text', '文本'),
            ('image', '图像'),
            ('video', '视频'),
            ('audio', '音频'),
        ):
            if mod in merged and label not in seen:
                seen.add(label)
                labels.append(label)
        if len(merged) >= 2 and '多模态' not in seen:
            seen.add('多模态')
            labels.insert(0, '多模态')
    return labels[:4]


def classify_provider(provider: dict[str, Any], has_live_models: bool = False) -> str:
    pid = provider.get('id')
    if pid in PLATFORM_IDS:
        return 'platform'
    if has_live_models:
        return 'model_author'
    # 0 实时活跃模型的厂商自动降级到 manual，避免空壳作者混在前沿榜单中
    return 'manual'


def is_domestic_provider(provider_id: Any, prefixes: list[str] | None = None) -> bool:
    pid = str(provider_id or '').lower()
    if pid in DOMESTIC_PREFIXES:
        return True
    for pref in (prefixes or PROVIDER_PREFIX_MAP.get(pid) or []):
        if str(pref).lower() in DOMESTIC_PREFIXES:
            return True
    return False


def _as_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def load_live_model_prefixes(path: str = MODELS_LIVE_PATH) -> set[str] | None:
    """读取 site/static/models-live.json 中实际可筛选的厂商前缀集合，保证 /models/?provider= 零空跳转。"""
    if not path or not os.path.exists(path):
        return None
    try:
        with open(path, 'r', encoding='utf-8') as f:
            payload = json.load(f)
    except (OSError, json.JSONDecodeError):
        return None
    models = payload.get('models', payload) if isinstance(payload, dict) else payload
    if not isinstance(models, list) or not models:
        return None
    prefixes: set[str] = set()
    for m in models:
        if not isinstance(m, dict):
            continue
        p = str(m.get('p') or '').strip().lower()
        if not p:
            mid = str(m.get('id') or '')
            if '/' in mid:
                p = mid.split('/', 1)[0].strip().lower()
        if p:
            prefixes.add(p)
    return prefixes or None


def compute_author_frontier_metrics(
    clean_matched: list[dict[str, Any]],
    *,
    now_ts: int | None = None,
    live_prefixes: set[str] | None = None,
) -> dict[str, Any]:
    """基于近 180 天 OpenRouter 实时基准（IQ / Coding Agent / Engineering）与发新节奏计算客观实力分。"""
    if not clean_matched:
        return {
            'provider_score': 0.0,
            'max_iq_180d': None,
            'max_ca_180d': None,
            'launches_90d': 0,
            'latest_launch_date': '',
            'best_model_name': '',
            'openrouter_slug': '',
        }

    timestamps = [int(m.get('created') or 0) for m in clean_matched if m.get('created')]
    latest_ts = max(timestamps) if timestamps else 0
    real_timestamps = latest_ts > 1_000_000_000

    if now_ts is None:
        now_ts = int(datetime.now(timezone.utc).timestamp())

    if real_timestamps:
        ref_ts = max(now_ts, latest_ts)
        cutoff_180 = ref_ts - BENCHMARK_WINDOW_DAYS * 86400
        cutoff_90 = ref_ts - RECENT_LAUNCH_DAYS * 86400
        days_since_last = max(0.0, (ref_ts - latest_ts) / 86400.0)
    else:
        cutoff_180 = 0
        cutoff_90 = 0
        days_since_last = 0.0

    recent_180 = [m for m in clean_matched if int(m.get('created') or 0) >= cutoff_180]
    launches_180d = len(recent_180)
    launches_90d = sum(1 for m in clean_matched if int(m.get('created') or 0) >= cutoff_90)

    max_iq: float | None = None
    max_ca: float | None = None
    max_eng: float | None = None
    best_model: dict[str, Any] | None = None
    best_key: tuple[float, float, int] = (-1.0, -1.0, 0)

    for m in recent_180:
        aa = ((m.get('benchmarks') or {}).get('artificial_analysis')) or {}
        iq = _as_float(aa.get('intelligence_index'))
        ca = _as_float(aa.get('coding_agent_index'))
        eng = _as_float(aa.get('engineering_index'))
        if iq is not None and (max_iq is None or iq > max_iq):
            max_iq = iq
        if ca is not None and (max_ca is None or ca > max_ca):
            max_ca = ca
        if eng is not None and (max_eng is None or eng > max_eng):
            max_eng = eng
        rank_tuple = (
            iq if iq is not None else -1.0,
            ca if ca is not None else (eng if eng is not None else -1.0),
            int(m.get('created') or 0),
        )
        if rank_tuple > best_key:
            best_key = rank_tuple
            best_model = m

    if best_model is None:
        best_model = clean_matched[0]

    best_model_name = clean_model_name(best_model.get('name') or best_model.get('id'))
    eff_ca = (
        max_ca
        if max_ca is not None
        else (max_eng if max_eng is not None else (0.85 * max_iq if max_iq is not None else 0.0))
    )
    recency = (22.0 * math.exp(-days_since_last / 75.0)) if latest_ts else 0.0
    cadence = min(14.0, launches_90d * 2.5 + launches_180d * 0.8)
    breadth = min(8.0, math.log1p(len(clean_matched)) * 2.2)

    score = 0.65 * (max_iq or 0.0) + 0.45 * eff_ca + recency + cadence + breadth
    if real_timestamps and days_since_last > 180.0:
        score *= 0.55

    # 选择与 /models/?provider=<slug>（models-live.json `p` 字段）完全匹配的主力前缀
    pref_counts: dict[str, int] = {}
    for m in clean_matched:
        mid = str(m.get('id') or '')
        if '/' in mid:
            pref = mid.split('/', 1)[0].lower()
            pref_counts[pref] = pref_counts.get(pref, 0) + 1

    candidate_prefixes: list[str] = []
    best_mid = str(best_model.get('id') or '')
    if '/' in best_mid:
        candidate_prefixes.append(best_mid.split('/', 1)[0].lower())
    for pref, _ in sorted(pref_counts.items(), key=lambda kv: (-kv[1], kv[0])):
        if pref not in candidate_prefixes:
            candidate_prefixes.append(pref)

    openrouter_slug = ''
    if live_prefixes is not None:
        for pref in candidate_prefixes:
            if pref in live_prefixes:
                openrouter_slug = pref
                break
    elif candidate_prefixes:
        openrouter_slug = candidate_prefixes[0]

    return {
        'provider_score': round(score, 1),
        'max_iq_180d': int(round(max_iq)) if max_iq is not None else None,
        'max_ca_180d': int(round(max_ca)) if max_ca is not None else None,
        'launches_90d': launches_90d,
        'latest_launch_date': ts_to_date(latest_ts),
        'best_model_name': best_model_name,
        'openrouter_slug': openrouter_slug,
    }


def summarize_provider(
    provider: dict[str, Any],
    matched_models: list[dict[str, Any]],
    total_openrouter_models: int = 0,
    *,
    now_ts: int | None = None,
    live_prefixes: set[str] | None = None,
) -> dict[str, Any]:
    pid = provider.get('id')
    if pid in PROTECTED_AFFILIATE_URLS:
        provider['url'] = PROTECTED_AFFILIATE_URLS[pid]
        provider['affiliate'] = True

    clean_matched = filter_clean_models(matched_models)
    provider_kind = classify_provider(provider, has_live_models=bool(clean_matched))
    provider['provider_kind'] = provider_kind

    if provider_kind != 'platform' and is_domestic_provider(pid):
        provider['type'] = '国产'

    if provider_kind == 'platform':
        provider['source'] = 'manual'
        if pid == 'openrouter' and total_openrouter_models > 0:
            rounded = (total_openrouter_models // 50) * 50
            provider['models'] = [f'{rounded}+ 模型', '统一路由']
        provider['latest_models'] = list(provider.get('models', []))[:3]
        provider['model_count'] = total_openrouter_models if pid == 'openrouter' else 0
        provider['last_updated'] = ''
        provider['modalities'] = []
        provider['provider_score'] = float(PLATFORM_SCORES.get(str(pid), 65.0))
        provider['max_iq_180d'] = None
        provider['max_ca_180d'] = None
        provider['launches_90d'] = 0
        provider['latest_launch_date'] = ''
        provider['best_model_name'] = ''
        provider['openrouter_slug'] = ''
        provider['live_summary'] = PLATFORM_DESCRIPTIONS.get(
            str(pid),
            '平台型提供商，展示的是接入能力与生态，不直接等同于某个模型作者',
        )
        icon_url = PLATFORM_ICON_URLS.get(str(pid)) or resolve_icon(provider, 'provider')
        if icon_url:
            provider['icon_url'] = icon_url
        return provider

    if not clean_matched:
        provider['source'] = 'manual'
        cleaned_static = [clean_model_name(x) for x in provider.get('models', [])[:3] if x]
        provider['latest_models'] = cleaned_static
        provider['model_count'] = 0
        provider['last_updated'] = ''
        provider['modalities'] = []
        provider['provider_score'] = 0.0
        provider['max_iq_180d'] = None
        provider['max_ca_180d'] = None
        provider['launches_90d'] = 0
        provider['latest_launch_date'] = ''
        provider['best_model_name'] = ''
        provider['openrouter_slug'] = ''
        provider['live_summary'] = '站内手工维护，待补充实时模型索引'
        icon_url = resolve_icon(provider, 'provider')
        if icon_url:
            provider['icon_url'] = icon_url
        return provider

    latest = clean_matched[:3]
    latest_names = [clean_model_name(m.get('name') or m.get('id')) for m in latest]
    metrics = compute_author_frontier_metrics(clean_matched, now_ts=now_ts, live_prefixes=live_prefixes)

    provider['source'] = 'openrouter'
    provider['models'] = latest_names
    provider['latest_models'] = latest_names
    provider['model_count'] = len(clean_matched)
    provider['last_updated'] = metrics['latest_launch_date'] or ts_to_date(latest[0].get('created'))
    provider['modalities'] = derive_modalities(clean_matched)
    provider.update(metrics)
    provider['live_summary'] = (
        f"OpenRouter 已收录 {len(clean_matched)} 个独立模型，"
        f"最新上线 {latest_names[0]}（{provider['last_updated']}）"
        if provider['last_updated']
        else f"OpenRouter 已收录 {len(clean_matched)} 个独立模型，最近更新为 {latest_names[0]}"
    )
    icon_url = resolve_icon(provider, 'provider')
    if icon_url:
        provider['icon_url'] = icon_url
    return provider


def infer_provider_candidates(
    models: list[dict[str, Any]],
    *,
    now_ts: int | None = None,
    live_prefixes: set[str] | None = None,
) -> list[dict[str, Any]]:
    by_prefix: dict[str, list[dict[str, Any]]] = {}
    for model in models:
        model_id = model.get('id', '')
        prefix = model_id.split('/')[0] if '/' in model_id else model_id
        if is_alias_prefix(prefix) or prefix == 'openrouter':
            continue
        by_prefix.setdefault(prefix, []).append(model)

    candidates = []
    for prefix, matched in by_prefix.items():
        clean_matched = filter_clean_models(matched)
        if len(clean_matched) < 2:
            continue
        raw_name = (clean_matched[0].get('name') or prefix)
        name = raw_name.split(':', 1)[0].strip() if ':' in raw_name else prefix.replace('-', ' ').title()
        if not name:
            name = prefix.title()
        provider = {
            'id': prefix,
            'name': name,
            'url': f'https://openrouter.ai/{prefix}',
            'logo': '🆕',
            'models': [clean_model_name(m.get('name') or m.get('id')) for m in clean_matched[:3]],
            'type': '国产' if prefix in DOMESTIC_PREFIXES else '国际',
            'pricing': '按量计费',
            'api': True,
        }
        provider['icon_url'] = resolve_icon(provider, 'provider') or f'https://www.google.com/s2/favicons?domain={prefix}.com&sz=64'
        candidates.append(summarize_provider(provider, clean_matched, now_ts=now_ts, live_prefixes=live_prefixes))
    return candidates


def merge_provider_records(existing: list[dict[str, Any]], inferred: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged = {}
    for p in existing:
        pid = p.get('id')
        if is_alias_prefix(pid):
            continue
        merged[pid] = p

    known_prefix_to_id = {}
    for provider_id, prefixes in PROVIDER_PREFIX_MAP.items():
        for prefix in prefixes:
            known_prefix_to_id[prefix] = provider_id

    for provider in inferred:
        raw_id = provider.get('id')
        if is_alias_prefix(raw_id):
            continue
        target_id = known_prefix_to_id.get(raw_id, raw_id)
        if target_id in merged:
            continue
        provider = dict(provider)
        provider['id'] = target_id
        if target_id == 'xiaomi':
            provider['name'] = '小米 MiMo'
            provider['logo'] = '🟠'
            provider['url'] = PROTECTED_AFFILIATE_URLS['xiaomi']
            provider['affiliate'] = True
        merged[target_id] = provider
    return list(merged.values())


def update_providers(
    *,
    skip_network: bool = False,
    now_ts: int | None = None,
    live_prefixes: set[str] | None = None,
) -> str:
    with open(PROVIDERS_PATH, 'r', encoding='utf-8') as f:
        providers = json.load(f)

    if live_prefixes is None:
        live_prefixes = load_live_model_prefixes()

    models = fetch_openrouter_models(skip_network=skip_network)
    by_prefix: dict[str, list[dict[str, Any]]] = {}
    for model in models:
        model_id = model.get('id', '')
        prefix = model_id.split('/')[0] if '/' in model_id else model_id
        if is_alias_prefix(prefix):
            continue
        by_prefix.setdefault(prefix, []).append(model)

    total_clean = len(filter_clean_models([m for m in models if not is_alias_prefix((m.get('id') or '').split('/')[0])]))

    updated = []
    live_count = 0
    for provider in providers:
        pid = provider.get('id')
        if is_alias_prefix(pid):
            continue
        prefixes = PROVIDER_PREFIX_MAP.get(pid)
        if prefixes is None:
            prefixes = [] if pid in PLATFORM_IDS else [pid]
        matched = []
        for prefix in prefixes:
            matched.extend(by_prefix.get(prefix, []))
        summarize_provider(
            provider,
            matched,
            total_openrouter_models=total_clean,
            now_ts=now_ts,
            live_prefixes=live_prefixes,
        )
        if matched and provider.get('source') == 'openrouter':
            live_count += 1
        updated.append(provider)

    inferred = infer_provider_candidates(models, now_ts=now_ts, live_prefixes=live_prefixes)
    updated = merge_provider_records(updated, inferred)

    # 强制复核 4 条合作/邀请链接完好无损并保留 affiliate=True，规范国产标签
    for provider in updated:
        pid = provider.get('id')
        if pid in PROTECTED_AFFILIATE_URLS:
            provider['url'] = PROTECTED_AFFILIATE_URLS[pid]
            provider['affiliate'] = True
        if provider.get('provider_kind') != 'platform' and is_domestic_provider(pid):
            provider['type'] = '国产'

    # 分块客观排序：
    # - model_author: 纯粹按 provider_score 降序（近180天前沿 IQ/Coding + 发新节奏），0 模型自动下沉到 manual
    # - platform: 按 provider_score 降序（国内直连合作通道 + OpenRouter + 云厂商 + 高速推理云 + 开发者生态）
    # - manual: 兜底手工项
    kind_rank = {'model_author': 0, 'platform': 1, 'manual': 2}
    updated.sort(
        key=lambda p: (
            kind_rank.get(p.get('provider_kind', 'manual'), 2),
            -float(p.get('provider_score') or 0.0),
            -int(p.get('model_count') or 0),
            str(p.get('name') or '').lower(),
        )
    )

    with open(PROVIDERS_PATH, 'w', encoding='utf-8') as f:
        json.dump(updated, f, ensure_ascii=False, indent=2)

    return f'更新 {len(updated)} 家提供商，其中 {live_count} 家为模型作者型实时实力榜，自动补充 {len(inferred)} 家候选提供商'


if __name__ == '__main__':
    configure_utf8_stdout()
    print(update_providers())
