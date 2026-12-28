#!/usr/bin/env python3
"""自动同步 OpenRouter 模型提供商实时索引，保留合作/邀请链接与零维护更新。"""

import json
import os
import re
import urllib.request
from datetime import datetime, timezone

try:
    from scripts.icon_resolver import resolve_icon
except ModuleNotFoundError:
    from icon_resolver import resolve_icon

DATA_DIR = os.path.join(os.path.dirname(__file__), '..', 'data')
PROVIDERS_PATH = os.path.join(DATA_DIR, 'providers.json')
OPENROUTER_SNAPSHOT_PATH = os.path.join(DATA_DIR, 'openrouter_models_snapshot.json')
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
    'openrouter': [],
    'together': [],
    'groq': [],
    'siliconflow': [],
    'volcengine': [],
    'zenmux': [],
}

PLATFORM_IDS = {
    'aws-bedrock', 'azure-openai', 'together', 'groq', 'siliconflow', 'volcengine', 'openrouter',
    'zenmux',
    # 编码/本地推理方向的平台型提供商，需在此登记，否则每轮聚合会被降级成 manual
    'opencode-zen', 'ollama', 'command-code',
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
    'aws-bedrock': 'AWS 企业级托管基础模型平台，集成 Claude、Nova、Llama 等主流商用与开源模型',
    'azure-openai': '微软云企业级 OpenAI 与前沿模型托管平台，主打合规、SLA 与私有网络接入',
    'together': '面向开源大模型的云端高速推理与微调平台，覆盖最新开源旗舰权重',
    'groq': '基于 LPU 硬件的超低延迟云端推理平台，提供免费额度与实时吞吐能力',
    'opencode-zen': '面向 AI 编程场景精选路由的聚合 API，聚合高频编码旗舰与免费模型',
    'ollama': '本地与云端一体化开源模型运行平台，一条命令即可拉取和调用开源大模型',
    'command-code': '面向开发者的多模型编码 API 聚合入口，支持主流编程旗舰快速切换',
}


def is_variant_model(model):
    mid = (model.get('id') or '').lower()
    name = (model.get('name') or '').lower()
    blob = f'{mid} {name}'
    return any(tok in blob for tok in NON_MODEL_VARIANT_TOKENS)


def is_alias_prefix(prefix):
    return not prefix or prefix.startswith('~')


def fetch_openrouter_models():
    fixture = os.environ.get('OPENROUTER_MODELS_FIXTURE')
    if fixture and os.path.exists(fixture):
        with open(fixture, 'r', encoding='utf-8') as f:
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


def ts_to_date(ts):
    if not ts:
        return ''
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime('%Y-%m-%d')


def clean_model_name(name):
    if not name:
        return ''
    out = str(name).strip()
    # 剥离任意 "<Provider>: " 前缀（含 SpaceXSI:、StepFun:、inclusionAI: 等）
    if re.match(r'^[A-Za-z0-9._\- ]{2,32}:\s+', out):
        out = out.split(':', 1)[1].strip()
    out = re.sub(r'\s*\((?:batch|tee|free)\)\s*$', '', out, flags=re.I)
    return re.sub(r'\s{2,}', ' ', out).strip()


def filter_clean_models(models):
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


def derive_modalities(models):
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


def classify_provider(provider, has_live_models=False):
    pid = provider.get('id')
    if pid in PLATFORM_IDS:
        return 'platform'
    if pid in MODEL_AUTHOR_IDS or has_live_models:
        return 'model_author'
    return 'manual'


def is_domestic_provider(provider_id, prefixes=None):
    pid = str(provider_id or '').lower()
    if pid in DOMESTIC_PREFIXES:
        return True
    for pref in (prefixes or PROVIDER_PREFIX_MAP.get(pid) or []):
        if str(pref).lower() in DOMESTIC_PREFIXES:
            return True
    return False


def summarize_provider(provider, matched_models, total_openrouter_models=0):
    pid = provider.get('id')
    if pid in PROTECTED_AFFILIATE_URLS:
        provider['url'] = PROTECTED_AFFILIATE_URLS[pid]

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
        provider['live_summary'] = PLATFORM_DESCRIPTIONS.get(
            pid,
            '平台型提供商，展示的是接入能力与生态，不直接等同于某个模型作者',
        )
        icon_url = resolve_icon(provider, 'provider')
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
        provider['live_summary'] = '站内手工维护，待补充实时模型索引'
        icon_url = resolve_icon(provider, 'provider')
        if icon_url:
            provider['icon_url'] = icon_url
        return provider

    latest = clean_matched[:3]
    latest_names = [clean_model_name(m.get('name') or m.get('id')) for m in latest]

    provider['source'] = 'openrouter'
    provider['models'] = latest_names
    provider['latest_models'] = latest_names
    provider['model_count'] = len(clean_matched)
    provider['last_updated'] = ts_to_date(latest[0].get('created'))
    provider['modalities'] = derive_modalities(clean_matched)
    provider['live_summary'] = (
        f"OpenRouter 已收录 {len(clean_matched)} 个该厂商独立模型，"
        f"最新上线 {latest_names[0]}（{provider['last_updated']}）"
        if provider['last_updated']
        else f"OpenRouter 已收录 {len(clean_matched)} 个该厂商独立模型，最近更新为 {latest_names[0]}"
    )
    icon_url = resolve_icon(provider, 'provider')
    if icon_url:
        provider['icon_url'] = icon_url
    return provider


def infer_provider_candidates(models):
    by_prefix = {}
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
        candidates.append(summarize_provider(provider, clean_matched))
    return candidates


def merge_provider_records(existing, inferred):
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
        merged[target_id] = provider
    return list(merged.values())


def update_providers():
    with open(PROVIDERS_PATH, 'r', encoding='utf-8') as f:
        providers = json.load(f)

    models = fetch_openrouter_models()
    by_prefix = {}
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
        summarize_provider(provider, matched, total_openrouter_models=total_clean)
        if matched and provider.get('source') == 'openrouter':
            live_count += 1
        updated.append(provider)

    inferred = infer_provider_candidates(models)
    updated = merge_provider_records(updated, inferred)

    # 强制复核 4 条合作/邀请链接完好无损，并规范国产标签
    for provider in updated:
        pid = provider.get('id')
        if pid in PROTECTED_AFFILIATE_URLS:
            provider['url'] = PROTECTED_AFFILIATE_URLS[pid]
        if provider.get('provider_kind') != 'platform' and is_domestic_provider(pid):
            provider['type'] = '国产'

    # 平台型与模型作者型分块稳定排序：model_author 按 model_count 降序，让 0 模型陈旧项自然下沉
    kind_rank = {'model_author': 0, 'platform': 1, 'manual': 2}
    platform_priority = {
        'zenmux': 0, 'siliconflow': 1, 'volcengine': 2, 'openrouter': 3,
        'aws-bedrock': 4, 'azure-openai': 5, 'together': 6, 'groq': 7,
    }
    updated.sort(
        key=lambda p: (
            kind_rank.get(p.get('provider_kind', 'manual'), 2),
            0 if (p.get('provider_kind') == 'model_author' and p.get('id') in PROTECTED_AFFILIATE_URLS) else 1,
            -int(p.get('model_count') or 0) if p.get('provider_kind') == 'model_author' else platform_priority.get(p.get('id'), 50),
            str(p.get('name') or '').lower(),
        )
    )

    with open(PROVIDERS_PATH, 'w', encoding='utf-8') as f:
        json.dump(updated, f, ensure_ascii=False, indent=2)

    return f'更新 {len(updated)} 家提供商，其中 {live_count} 家为模型作者型实时索引，自动补充 {len(inferred)} 家候选提供商'


if __name__ == '__main__':
    print(update_providers())
