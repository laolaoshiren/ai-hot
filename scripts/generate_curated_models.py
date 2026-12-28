#!/usr/bin/env python3
"""生成精选模型榜单：全自动追踪各厂商最新旗舰与高口碑开源模型，零人工维护。"""

import json
import math
import os
import re
import urllib.request
from datetime import datetime, timezone

try:
    from scripts.icon_resolver import resolve_icon
except ModuleNotFoundError:  # script execution from repo root
    from icon_resolver import resolve_icon

DATA_DIR = os.path.join(os.path.dirname(__file__), '..', 'data')
MODELS_PATH = os.path.join(DATA_DIR, 'models.json')
OUTPUT_PATH = os.path.join(DATA_DIR, 'models_curated.json')
OPENROUTER_SNAPSHOT_PATH = os.path.join(DATA_DIR, 'openrouter_models_snapshot.json')
OPENROUTER_URL = 'https://openrouter.ai/api/v1/models'

CATEGORY_ORDER = [
    ('top', '🔥 顶级通用大模型', '现在最值得关注、综合能力最强的一线模型'),
    ('coding', '💻 编程最强模型', '写代码、改代码、做 Agent 开发最常用的一批模型'),
    ('multimodal', '👁️ 多模态主力模型', '图文理解、视觉问答、复杂输入处理的主力模型'),
    ('image', '🎨 图像生成主力', '当前最常用、效果最稳的一线生图模型'),
    ('video', '🎬 视频生成主力', '当下最值得关注的视频生成模型与工作流主力'),
    ('open', '🌍 开源旗舰模型', '社区采用度高、真正有人用的开源主力模型'),
    ('watch', '🧪 值得关注的新锐模型', '还在快速爬升、值得盯着看的新一代模型'),
]

# 所有主流闭源/API 旗舰均走 openrouter-latest 动态槽位，所有开源/HF 槽位均走 hf-latest 动态选择器，
# 不写死模型版本号与静态发布日期，新版本上线自动切换。
CURATED_ITEMS = [
    # 顶级通用（全动态 OpenRouter 槽位）
    {
        'category': 'top',
        'source': 'openrouter-latest',
        'provider_prefix': 'openai',
        'family': 'gpt',
        'variant': 'base',
        'label': '综合王者',
        'why_role': 'OpenAI 最新一代通用主力，推理、写作与复杂任务执行力全面领先',
    },
    {
        'category': 'top',
        'source': 'openrouter-latest',
        'provider_prefix': 'anthropic',
        'family': 'claude',
        'variant': 'opus',
        'fallback_variants': ['flagship', 'base'],
        'label': '长文与复杂任务',
        'why_role': 'Anthropic 最新旗舰线，擅长复杂推理、长文写作与深度工程分析',
    },
    {
        'category': 'top',
        'source': 'openrouter-latest',
        'provider_prefix': 'google',
        'family': 'gemini',
        'variant': 'flagship',
        'fallback_variants': ['flash', 'any'],
        'exclude_keywords': ['image', 'nano-banana', 'omni', 'lyria', 'gemma', 'embedding', 'lite'],
        'label': '谷歌主力',
        'why_role': 'Google 最新原生多模态主力，长上下文与音视频图文理解俱佳',
    },
    {
        'category': 'top',
        'source': 'openrouter-latest',
        'provider_prefix': 'deepseek',
        'family': 'deepseek',
        'variant': 'any',
        'exclude_keywords': ['distill', 'vision-exp', 'r1-zero', 'r1-0528'],
        'label': '国产高性价比旗舰',
        'why_role': 'DeepSeek 当前最新主力，推理与通用能力强且 API 定价极具性价比',
    },
    {
        'category': 'top',
        'source': 'openrouter-latest',
        'provider_prefix': 'qwen',
        'family': 'qwen',
        'variant': 'max',
        'fallback_variants': ['plus', 'any'],
        'exclude_keywords': ['coder', 'vl', 'omni', 'math', 'audio', 'mt', 'mini', 'nano'],
        'label': '通义旗舰',
        'why_role': '阿里云通义千问最新旗舰线，中文理解、推理与代码能力均衡',
    },
    {
        'category': 'top',
        'source': 'openrouter-latest',
        'provider_prefix': 'z-ai',
        'family': 'glm',
        'variant': 'base',
        'fallback_variants': ['any'],
        'exclude_keywords': ['legal', '5v', 'air', 'flash', 'mini'],
        'label': '国产主力',
        'why_role': '智谱最新一代通用旗舰模型，中文与 Agent 工具调用兼顾',
    },
    {
        'category': 'top',
        'source': 'openrouter-latest',
        'provider_prefix': 'minimax',
        'family': 'minimax',
        'variant': 'base',
        'fallback_variants': ['any'],
        'label': '国产长上下文主力',
        'why_role': 'MiniMax 最新旗舰通用线，主打长上下文与多模态任务处理',
    },
    {
        'category': 'top',
        'source': 'openrouter-latest',
        'provider_prefix': 'x-ai',
        'family': 'grok',
        'variant': 'base',
        'fallback_variants': ['any'],
        'exclude_keywords': ['mini', 'vision', 'fast'],
        'label': 'xAI 旗舰',
        'why_role': 'xAI 最新一代 Grok 旗舰模型，实时推理与复杂问答表现突出',
    },

    # 编程最强
    {
        'category': 'coding',
        'source': 'openrouter-latest',
        'provider_prefix': 'anthropic',
        'family': 'claude',
        'variant': 'sonnet',
        'label': '开发者高频',
        'why_role': 'Claude Code 与主流 IDE 的高频工程底座，代码质量与速度平衡极佳',
    },
    {
        'category': 'coding',
        'source': 'openrouter-latest',
        'provider_prefix': 'openai',
        'family': 'gpt',
        'variant': 'pro',
        'label': '重度编码',
        'why_role': 'OpenAI 最新 Pro 推理线，适合高难度架构设计与复杂工程重构',
    },
    {
        'category': 'coding',
        'source': 'openrouter-latest',
        'provider_prefix': 'moonshotai',
        'family': 'kimi',
        'variant': 'code',
        'fallback_variants': ['pro', 'any'],
        'label': 'Kimi 编程线',
        'why_role': '月之暗面面向代码生成与 Agent 工程优化的专用主力线',
    },
    {
        'category': 'coding',
        'source': 'hf-latest',
        'authors': ['qwen', 'deepseek-ai', 'mistralai'],
        'include_keywords': ['coder', 'code'],
        'pipeline_tags': ['text-generation', 'image-text-to-text'],
        'min_likes': 200,
        'label': '开源代码旗舰',
        'why_role': '开源社区实用度与关注度领先的代码大模型，适合本地与私有化部署',
    },

    # 多模态主力
    {
        'category': 'multimodal',
        'source': 'openrouter-latest',
        'provider_prefix': ('meta', 'meta-llama'),
        'family': 'muse',
        'fallback_families': ['llama'],
        'variant': 'any',
        'exclude_keywords': ['guard', '3.1', '3.2'],
        'require_input_modalities': ['image'],
        'label': 'Meta 多模态新线',
        'why_role': 'Meta 最新原生多模态系列，覆盖图文与视频理解工作流',
    },
    {
        'category': 'multimodal',
        'source': 'openrouter-latest',
        'provider_prefix': 'z-ai',
        'family': 'glm',
        'variant': 'vision',
        'include_keywords': ['v-', '5v', 'vl', 'vision'],
        'label': '视觉国产主力',
        'why_role': '智谱视觉多模态专用线，擅长图表解析、GUI 理解与多图推理',
    },
    {
        'category': 'multimodal',
        'source': 'hf-latest',
        'authors': ['google'],
        'pipeline_tags': ['image-text-to-text'],
        'min_likes': 300,
        'label': '开源多模态热门',
        'why_role': 'Google 开源多模态主力，轻量高质且社区生态完善',
    },
    {
        'category': 'multimodal',
        'source': 'hf-latest',
        'authors': ['tencent', 'openbmb', 'nvidia', 'apple', 'facebook'],
        'include_keywords': ['embodied', 'world', 'robot', 'depth', 'sam'],
        'min_likes': 150,
        'label': '具身与空间智能',
        'why_role': '具身智能与空间感知方向高关注开源代表模型',
    },

    # 图像生成主力
    {
        'category': 'image',
        'source': 'openrouter-latest',
        'provider_prefix': 'google',
        'family': 'gemini',
        'variant': 'image',
        'include_keywords': ['nano-banana', 'image'],
        'label': '谷歌图像主力',
        'why_role': 'Google 最新原生图像生成与编辑模型，中文与文字排版表现稳健',
    },
    {
        'category': 'image',
        'source': 'openrouter-latest',
        'provider_prefix': 'openai',
        'family': 'gpt',
        'variant': 'image',
        'label': 'GPT 图像主力',
        'why_role': 'OpenAI 最新图像生成模型，指令遵循与复杂文字渲染能力出色',
    },
    {
        'category': 'image',
        'source': 'hf-latest',
        'authors': ['black-forest-labs'],
        'pipeline_tags': ['text-to-image', 'image-to-image'],
        'min_likes': 300,
        'prefer_recent': True,
        'label': '开源生图编辑标杆',
        'why_role': 'Black Forest Labs 开源图像生成与编辑主力，工作流生态最成熟',
    },
    {
        'category': 'image',
        'source': 'hf-latest',
        'authors': ['tongyi-mai', 'qwen', 'inclusionai', 'hidream-ai'],
        'pipeline_tags': ['text-to-image', 'image-text-to-image', 'image-to-image'],
        'min_likes': 200,
        'prefer_recent': True,
        'label': '国产开源生图主力',
        'why_role': '国产开源图像生成主力线，出图速度与中文提示词贴合度高',
    },

    # 视频生成主力
    {
        'category': 'video',
        'source': 'manual',
        'name': 'Seedance 2.5',
        'provider': 'ByteDance Seed',
        'url': 'https://seed.bytedance.com/',
        'freshness': '',
        'badge': '字节视频旗舰',
        'why': '字节跳动 Seed 最新视频生成旗舰，支持长片段连续镜头与原生音画同步',
        'meta': '官方发布',
        'pricing_display': '官网体验 / API',
        'tags': ['视频生成', '原生音频'],
    },
    {
        'category': 'video',
        'source': 'manual',
        'name': 'Kling 3.0',
        'provider': '快手可灵',
        'url': 'https://kling.ai/',
        'freshness': '',
        'badge': '国内视频主力',
        'why': '快手可灵当前主力视频模型，支持智能分镜控制与原生音画同步，国内创作者常用',
        'meta': '官网可用',
        'pricing_display': '每日免费额度 + 订阅',
        'tags': ['视频生成', '原生音频'],
    },
    {
        'category': 'video',
        'source': 'manual',
        'name': 'Runway Gen-4.5',
        'provider': 'Runway',
        'url': 'https://runway.com/',
        'freshness': '',
        'badge': '国际视频主力',
        'why': 'Runway 最新视频生成主力，镜头运动质感、物理一致性与提示遵循度处于一线',
        'meta': '官方发布',
        'pricing_display': '订阅制',
        'tags': ['视频生成'],
    },
    {
        'category': 'video',
        'source': 'hf-latest',
        'authors': ['lightricks', 'wan-ai', 'tencent', 'minimaxai', 'zai-org'],
        'pipeline_tags': ['image-to-video', 'text-to-video', 'video-to-video'],
        'min_likes': 100,
        'prefer_recent': True,
        'label': '开源视频主力',
        'why_role': '开源社区热度领先的视频生成模型，支持本地 ComfyUI 与自定义工作流',
    },

    # 开源旗舰（全动态 HF 选择器）
    {
        'category': 'open',
        'source': 'hf-latest',
        'authors': ['qwen'],
        'pipeline_tags': ['image-text-to-text', 'text-generation'],
        'exclude_keywords': ['coder', 'forcedaligner', 'embed', 'rerank', 'qwen2'],
        'min_likes': 500,
        'prefer_recent': True,
        'label': '开源通用王者',
        'why_role': 'Qwen 最新一代开源旗舰权重，社区点赞与生态采用度长期领跑',
    },
    {
        'category': 'open',
        'source': 'hf-latest',
        'authors': ['moonshotai'],
        'pipeline_tags': ['image-text-to-text', 'text-generation'],
        'min_likes': 300,
        'prefer_recent': True,
        'label': 'Kimi 开源旗舰',
        'why_role': '月之暗面开源主力权重，长上下文推理与多模态表现备受开发者关注',
    },
    {
        'category': 'open',
        'source': 'hf-latest',
        'authors': ['deepseek-ai'],
        'pipeline_tags': ['text-generation', 'image-text-to-text'],
        'exclude_keywords': ['v2', 'v3', 'r1-distill'],
        'min_likes': 300,
        'prefer_recent': True,
        'label': 'DeepSeek 开源主力',
        'why_role': 'DeepSeek 最新开源权重主力，推理效率与私有化部署性价比突出',
    },
    {
        'category': 'open',
        'source': 'hf-latest',
        'authors': ['openai'],
        'pipeline_tags': ['text-generation'],
        'include_keywords': ['gpt-oss', 'oss'],
        'min_likes': 300,
        'label': 'OpenAI 开放权重',
        'why_role': 'OpenAI 官方开放权重系列，开源社区适配广泛、本地推理友好',
    },
    {
        'category': 'open',
        'source': 'hf-latest',
        'pipeline_tags': ['automatic-speech-recognition'],
        'exclude_keywords': ['whisper', 'diarization'],
        'min_likes': 200,
        'prefer_recent': True,
        'label': '开源语音识别新标杆',
        'why_role': '新一代高口碑开源语音识别模型，多语种转写与长音频稳定性优秀',
    },

    # 值得关注的新锐模型（全动态 OpenRouter 槽位）
    {
        'category': 'watch',
        'source': 'openrouter-latest',
        'provider_prefix': 'moonshotai',
        'family': 'kimi',
        'variant': 'any',
        'exclude_keywords': ['code'],
        'label': 'Kimi 最新主力',
        'why_role': '月之暗面最新上线版本，长上下文与多模态响应速度持续跃升',
    },
    {
        'category': 'watch',
        'source': 'openrouter-latest',
        'provider_prefix': 'mistralai',
        'family': 'mistral',
        'variant': 'any',
        'exclude_keywords': ['nano', 'ministral', 'embed', 'moderation', 'saba', 'nemo'],
        'label': '欧洲主力新代际',
        'why_role': 'Mistral 最新主力线，兼顾高速推理、多语种理解与低 API 成本',
    },
    {
        'category': 'watch',
        'source': 'openrouter-latest',
        'provider_prefix': 'stepfun',
        'family': 'step',
        'variant': 'any',
        'label': '阶跃星辰新旗舰',
        'why_role': '阶跃星辰最新一代多模态主力模型，值得持续关注',
    },
    {
        'category': 'watch',
        'source': 'openrouter-latest',
        'provider_prefix': 'nvidia',
        'family': 'nemotron',
        'variant': 'any',
        'exclude_keywords': ['embed', 'rerank', 'guard', 'parse'],
        'label': 'NVIDIA 开源新线',
        'why_role': 'NVIDIA 最新 Nemotron 系列，面向高效推理与常驻 Agent 场景',
    },
    {
        'category': 'watch',
        'source': 'openrouter-latest',
        'provider_prefix': 'tencent',
        'family': 'hy',
        'variant': 'any',
        'exclude_keywords': ['mt'],
        'label': '腾讯混元新锐',
        'why_role': '腾讯混元最新一代主力线，超低单价与长上下文能力突出',
    },
    {
        'category': 'watch',
        'source': 'openrouter-latest',
        'provider_prefix': 'inclusionai',
        'family': 'ling',
        'variant': 'any',
        'label': '蚂蚁百灵新线',
        'why_role': 'InclusionAI 最新百灵系列模型，高性价比国产开源/商用新锐',
    },
    {
        'category': 'watch',
        'source': 'openrouter-latest',
        'provider_prefix': 'xiaomi',
        'family': 'mimo',
        'variant': 'any',
        'label': '小米 MiMo 新锐',
        'why_role': '小米 MiMo 最新多模态主力线，支持音视频输入与高速推理',
    },
]

BANNED_HF_AUTHORS = {
    'alwaysgood', 'apocalypseparty', 'quixiai', 'mats-10-sprint-cs-jb', 'flwrlabs', 'rta-ailabs', 'z-lab',
}

HF_NOISE_PATTERNS = (
    'gguf', 'gptq', 'awq', 'exl2', 'ggml', 'mlx', 'coreml', 'quant',
    'int4', 'int8', 'fp8', '4bit', '6bit', '8bit', 'mxfp4',
    'uncensored', 'abliterated', 'distill', 'lora', 'dummy',
)

MIN_HF_LIKES = 100

OPENROUTER_ALLOWED_IDS = {item['id'] for item in CURATED_ITEMS if item['source'] == 'openrouter'}
HF_ALLOWED_URLS = {item['url'] for item in CURATED_ITEMS if item['source'] == 'huggingface'}

ARCHIVE_VARIANT_KEYWORDS = {
    'pro': ['pro'],
    'plus': ['plus'],
    'max': ['max'],
    'flash': ['flash'],
    'image': ['image', 'nano-banana'],
    'opus': ['opus'],
    'sonnet': ['sonnet'],
    'code': ['code', 'coder'],
    'vision': ['5v', 'vl', 'vision'],
    'flagship': [],
    'base': [],
    'any': [],
}

STALE_VARIANT_KEYWORDS = ['mini', 'nano', 'chat', 'audio', 'codex', 'flash', 'flashx', 'cyber', 'legal', 'guard', 'lite', 'micro']

# OpenRouter 用 ":batch"、":tee"、":nitro"、":floor"、":exacto" 表示路由/批处理变体，不是独立模型。
NON_MODEL_VARIANT_KEYWORDS = [':batch', '(batch)', ':tee', '(tee)', ':nitro', ':floor', ':exacto', ':extended']


def fetch_openrouter_models():
    fixture = os.environ.get('OPENROUTER_MODELS_FIXTURE')
    if fixture:
        with open(fixture, 'r', encoding='utf-8') as f:
            payload = json.load(f)
        data = payload.get('data', payload) if isinstance(payload, dict) else payload
        return {m['id']: m for m in data}

    try:
        req = urllib.request.Request(OPENROUTER_URL, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.load(resp)['data']
        # Keep a local snapshot so deployment/cron runs never regress when OpenRouter is briefly unavailable.
        with open(OPENROUTER_SNAPSHOT_PATH, 'w', encoding='utf-8') as f:
            json.dump({'data': data, 'updated_at': datetime.now(timezone.utc).isoformat()}, f, ensure_ascii=False, indent=2)
        return {m['id']: m for m in data}
    except Exception as exc:
        if os.path.exists(OPENROUTER_SNAPSHOT_PATH):
            print(f'  ⚠️ OpenRouter 在线拉取失败，回退本地快照: {exc}')
            with open(OPENROUTER_SNAPSHOT_PATH, 'r', encoding='utf-8') as f:
                payload = json.load(f)
            data = payload.get('data', payload) if isinstance(payload, dict) else payload
            return {m['id']: m for m in data}
        raise


def load_local_models():
    with open(MODELS_PATH, 'r', encoding='utf-8') as f:
        items = json.load(f)

    filtered = []
    for m in items:
        author = (m.get('author') or '').lower()
        likes = m.get('likes', 0) or 0
        url = m.get('url')
        if url in HF_ALLOWED_URLS:
            filtered.append(m)
            continue
        if author in BANNED_HF_AUTHORS:
            continue
        if likes < MIN_HF_LIKES:
            continue
        filtered.append(m)

    return {m.get('url'): m for m in filtered if m.get('url')}


def fmt_date(ts):
    if not ts:
        return ''
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime('%Y-%m-%d')


def clean_name(name, provider=None):
    out = (name or '').strip()
    if provider and out.lower().startswith(provider.lower() + ':'):
        out = out[len(provider) + 1:].strip()
    elif re.match(r'^[A-Za-z0-9._\- ]{2,32}:\s+', out):
        out = out.split(':', 1)[1].strip()
    out = re.sub(r'\s*\((?:batch|tee)\)\s*$', '', out, flags=re.I)
    return re.sub(r'\s{2,}', ' ', out).strip()


def provider_label_from_model(model):
    model_id = model.get('id') or ''
    prefix = model_id.split('/')[0].lower() if '/' in model_id else ''
    canonical_map = {
        'x-ai': 'xAI',
        'openai': 'OpenAI',
        'anthropic': 'Anthropic',
        'google': 'Google',
        'deepseek': 'DeepSeek',
        'qwen': 'Qwen',
        'z-ai': 'Z.ai',
        'minimax': 'MiniMax',
        'moonshotai': 'MoonshotAI',
        'xiaomi': 'Xiaomi',
        'meta': 'Meta',
        'meta-llama': 'Meta',
        'mistralai': 'Mistral',
        'nvidia': 'NVIDIA',
        'stepfun': 'StepFun',
        'tencent': 'Tencent',
        'bytedance-seed': 'ByteDance Seed',
        'baidu': 'Baidu',
        'inclusionai': 'InclusionAI',
        'openrouter': 'OpenRouter',
    }
    if prefix in canonical_map:
        return canonical_map[prefix]
    name = model.get('name') or ''
    if ':' in name:
        return name.split(':', 1)[0].strip()
    return prefix.replace('-', ' ').title()


def openrouter_created(model):
    return model.get('created') or 0


def _is_non_model_variant(model_id, model_name=''):
    low_id = (model_id or '').lower()
    low_name = (model_name or '').lower()
    if low_id.startswith('~'):
        return True
    blob = f'{low_id} {low_name}'
    if any(k in blob for k in NON_MODEL_VARIANT_KEYWORDS):
        return True
    return False


def _matches_openrouter_prefix(low_id, provider_prefix):
    if isinstance(provider_prefix, (list, tuple, set)):
        prefixes = [str(p).lower().rstrip('/') for p in provider_prefix]
    else:
        prefixes = [str(provider_prefix).lower().rstrip('/')]
    return any(low_id.startswith(p + '/') for p in prefixes)


def _has_token(blob, keyword):
    """按词边界匹配变体关键词，避免 'mini' 误命中 'gemini'、'ling' 误命中 'lingsante'。"""
    kw = (keyword or '').lower().strip()
    if not kw:
        return False
    if ':' in kw or '(' in kw or ')' in kw:
        return kw in blob
    return bool(re.search(rf'(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])', blob))


def _matches_family(blob, family):
    fam = (family or '').lower().strip()
    if not fam:
        return True
    # 支持 qwen4 / glm-5 / gpt-6 / deepseek-v4 / kimi-k3 等字母后紧跟版本号的家族名
    return bool(re.search(rf'(?<![a-z]){re.escape(fam)}(?=$|[^a-z])', blob))


def resolve_latest_openrouter_id(
    openrouter_map,
    provider_prefix,
    family='gpt',
    variant='base',
    *,
    exclude_keywords=None,
    include_keywords=None,
    require_input_modalities=None,
    require_output_modalities=None,
    exclude_ids=None,
):
    family = (family or '').lower()
    variant = (variant or 'base').lower()
    wanted = ARCHIVE_VARIANT_KEYWORDS.get(variant, [])
    extra_excludes = [k.lower() for k in (exclude_keywords or [])]
    extra_includes = [k.lower() for k in (include_keywords or [])]
    req_in = {m.lower() for m in (require_input_modalities or [])}
    req_out = {m.lower() for m in (require_output_modalities or [])}
    excluded_set = set(exclude_ids or ())

    # 收集标准模型（无 :free 后缀），若某模型同时有付费和 :free，跳过 :free 副本
    non_free_ids = {
        mid.lower() for mid in openrouter_map
        if not mid.lower().endswith(':free')
    }

    candidates = []
    for model_id, model in openrouter_map.items():
        if model_id in excluded_set:
            continue
        low_id = model_id.lower()
        low_name = (model.get('name') or '').lower()
        if not _matches_openrouter_prefix(low_id, provider_prefix):
            continue
        if _is_non_model_variant(low_id, low_name):
            continue
        if low_id.endswith(':free') and low_id[:-5] in non_free_ids:
            continue

        blob = f'{low_id} {low_name}'
        if family and not _matches_family(blob, family):
            continue
        if extra_excludes and any(_has_token(blob, k) for k in extra_excludes):
            continue
        if extra_includes and not any(_has_token(blob, k) for k in extra_includes):
            continue

        arch = model.get('architecture') or {}
        in_mods = {m.lower() for m in (arch.get('input_modalities') or [])}
        out_mods = {m.lower() for m in (arch.get('output_modalities') or [])}
        if req_in and not req_in.issubset(in_mods):
            continue
        if req_out and not req_out.issubset(out_mods):
            continue

        if variant == 'base' and any(_has_token(blob, k) for k in STALE_VARIANT_KEYWORDS + ['pro', 'image']):
            continue
        if variant == 'flagship' and any(_has_token(blob, k) for k in STALE_VARIANT_KEYWORDS + ['haiku', 'sonnet', 'image', 'pro-image']):
            continue
        if variant == 'image':
            if 'image' not in out_mods and not any(_has_token(blob, k) for k in wanted):
                continue
        elif wanted and not any(_has_token(blob, k) for k in wanted):
            continue

        candidates.append((openrouter_created(model), model_id))

    if not candidates:
        return None
    return max(candidates)[1]


def _is_hf_noise(model):
    blob = ' '.join([
        str(model.get('name') or ''),
        str(model.get('display_name') or ''),
        str(model.get('author') or ''),
        ' '.join(model.get('tags') or []),
    ]).lower()
    return any(p in blob for p in HF_NOISE_PATTERNS)


def resolve_latest_hf_url(hf_map, spec, used_urls=None):
    used = set(used_urls or ())
    authors = {a.lower() for a in (spec.get('authors') or [])}
    pipelines = {p.lower() for p in (spec.get('pipeline_tags') or [])}
    includes = [k.lower() for k in (spec.get('include_keywords') or [])]
    excludes = [k.lower() for k in (spec.get('exclude_keywords') or [])]
    min_likes = int(spec.get('min_likes', MIN_HF_LIKES))
    prefer_recent = bool(spec.get('prefer_recent', False))

    def _collect(strict_likes=True, strict_pipeline=True):
        scored = []
        for url, model in hf_map.items():
            if not url or url in used:
                continue
            if _is_hf_noise(model):
                continue
            author = (model.get('author') or '').lower()
            if author in BANNED_HF_AUTHORS:
                continue
            if authors and author not in authors:
                continue
            ptag = (model.get('pipeline_tag') or '').lower()
            if strict_pipeline and pipelines and ptag not in pipelines:
                continue
            likes = int(model.get('likes') or 0)
            if strict_likes and likes < min_likes:
                continue
            blob = f"{model.get('name', '')} {model.get('display_name', '')} {url}".lower()
            if includes and not any(k in blob for k in includes):
                continue
            if excludes and any(k in blob for k in excludes):
                continue

            created = str(model.get('created_at') or '')[:10]
            year_bonus = 0.0
            if len(created) >= 7 and created[:4].isdigit() and created[5:7].isdigit():
                months = int(created[:4]) * 12 + int(created[5:7])
                # 越新的模型权重越高，避免 2023/2024 老模型永远压住新旗舰
                year_bonus = (months - 2024 * 12) * (4.0 if prefer_recent else 1.8)
            score = math.log1p(max(likes, 0)) * 14.0 + year_bonus
            scored.append((score, likes, created, url))
        scored.sort(reverse=True)
        return scored

    candidates = _collect(strict_likes=True, strict_pipeline=True)
    if not candidates:
        candidates = _collect(strict_likes=False, strict_pipeline=True)
    if not candidates and pipelines:
        candidates = _collect(strict_likes=False, strict_pipeline=False)
    if candidates:
        return candidates[0][3]

    for fb_url in (spec.get('fallback_urls') or []):
        if fb_url in hf_map and fb_url not in used:
            return fb_url
    return None


def materialize_latest_specs(specs, openrouter_map, hf_map=None):
    out = []
    used_or_ids = set()
    used_hf_urls = set()

    for spec in specs:
        source = spec.get('source')
        if source == 'openrouter-latest':
            families = [spec.get('family', '')] + list(spec.get('fallback_families') or [])
            variants = [spec.get('variant', 'base')] + list(spec.get('fallback_variants') or [])
            model_id = None
            for fam in families:
                for var in variants:
                    model_id = resolve_latest_openrouter_id(
                        openrouter_map,
                        spec['provider_prefix'],
                        fam,
                        var,
                        exclude_keywords=spec.get('exclude_keywords'),
                        include_keywords=spec.get('include_keywords'),
                        require_input_modalities=spec.get('require_input_modalities'),
                        require_output_modalities=spec.get('require_output_modalities'),
                        exclude_ids=used_or_ids,
                    )
                    if model_id:
                        break
                if model_id:
                    break
            if not model_id:
                continue
            used_or_ids.add(model_id)
            resolved = dict(spec)
            resolved['source'] = 'openrouter'
            resolved['id'] = model_id
            resolved['auto_resolved'] = True
            out.append(resolved)
        elif source == 'hf-latest':
            if not hf_map:
                continue
            hf_url = resolve_latest_hf_url(hf_map, spec, used_urls=used_hf_urls)
            if not hf_url:
                continue
            used_hf_urls.add(hf_url)
            resolved = dict(spec)
            resolved['source'] = 'huggingface'
            resolved['url'] = hf_url
            resolved['auto_resolved'] = True
            out.append(resolved)
        else:
            if source == 'openrouter' and spec.get('id'):
                used_or_ids.add(spec['id'])
            if source == 'huggingface' and spec.get('url'):
                used_hf_urls.add(spec['url'])
            out.append(spec)
    return out


def archive_superseded_openrouter_specs(specs, openrouter_map):
    latest_by_slot = {}
    for spec in specs:
        if spec.get('source') != 'openrouter':
            continue
        mid = spec.get('id', '')
        provider = mid.split('/')[0] if '/' in mid else ''
        name_blob = f"{mid} {(openrouter_map.get(mid) or {}).get('name', '')}".lower()
        if provider == 'openai' and 'gpt' in name_blob:
            if 'image' in name_blob:
                slot = ('openai', 'gpt', 'image')
            elif 'pro' in name_blob:
                slot = ('openai', 'gpt', 'pro')
            elif any(k in name_blob for k in STALE_VARIANT_KEYWORDS):
                continue
            else:
                slot = ('openai', 'gpt', 'base')
            current = latest_by_slot.get(slot)
            if current is None or openrouter_created(openrouter_map.get(mid, {})) > openrouter_created(openrouter_map.get(current, {})):
                latest_by_slot[slot] = mid
    archived = []
    for spec in specs:
        mid = spec.get('id', '')
        if spec.get('source') != 'openrouter' or not mid.startswith('openai/'):
            archived.append(spec)
            continue
        name_blob = f"{mid} {(openrouter_map.get(mid) or {}).get('name', '')}".lower()
        slot = None
        if 'gpt' in name_blob:
            if 'image' in name_blob:
                slot = ('openai', 'gpt', 'image')
            elif 'pro' in name_blob:
                slot = ('openai', 'gpt', 'pro')
            elif any(k in name_blob for k in STALE_VARIANT_KEYWORDS):
                slot = None
            else:
                slot = ('openai', 'gpt', 'base')
        if slot and latest_by_slot.get(slot) and latest_by_slot[slot] != mid:
            continue
        archived.append(spec)
    return archived


def _variant_signature(model_id):
    """抹掉版本号，只保留厂商与产品线结构，用于判断两个模型是否属于同一条线。"""
    return re.sub(r'\d+(\.\d+)*', '', model_id.split('/')[-1].lower())


def find_superseded_items(items, openrouter_map):
    """列出已被同厂商同产品线更新版本取代的榜单条目。"""
    stale = []
    for item in items:
        url = item.get('url') or ''
        if 'openrouter.ai/' not in url:
            continue
        mid = url.split('openrouter.ai/', 1)[1]
        current = openrouter_map.get(mid)
        if not current:
            continue
        provider = mid.split('/')[0]
        signature = _variant_signature(mid)
        newer = [
            model for model in openrouter_map.values()
            if model['id'].startswith(provider + '/')
            and _variant_signature(model['id']) == signature
            and (model.get('created') or 0) > (current.get('created') or 0)
            and not _is_non_model_variant(model['id'], model.get('name', ''))
            and not model['id'].lower().endswith(':free')
        ]
        if newer:
            newest = max(newer, key=lambda model: model.get('created') or 0)
            stale.append(f"{item['name']} → {newest['id']} ({fmt_date(newest.get('created'))})")
    return stale


def auto_discovery_series_key(model_id, model):
    low = f"{model_id} {(model.get('name') or '')}".lower()
    prefix = model_id.split('/')[0] if '/' in model_id else model_id
    if prefix == 'xiaomi' or 'mimo' in low:
        return ('xiaomi', 'mimo')
    return (prefix, model_id.split('/')[-1].split('-')[0])


def build_auto_discovery_specs(openrouter_map):
    specs = []
    for model_id, model in openrouter_map.items():
        if _is_non_model_variant(model_id, model.get('name', '')):
            continue
        low = f"{model_id} {(model.get('name') or '')}".lower()
        if 'xiaomi/' in model_id or 'mimo' in low:
            specs.append({
                'category': 'watch',
                'source': 'openrouter',
                'id': model_id,
                'label': '自动发现',
                'why_role': '从 OpenRouter 自动发现的小米 MiMo 高关注国产模型',
            })
    specs.sort(key=lambda x: openrouter_map[x['id']].get('created', 0), reverse=True)
    dedup = []
    seen_ids = set()
    seen_series = set()
    for spec in specs:
        if spec['id'] in seen_ids:
            continue
        seen_ids.add(spec['id'])
        series = auto_discovery_series_key(spec['id'], openrouter_map[spec['id']])
        if series in seen_series:
            continue
        seen_series.add(series)
        dedup.append(spec)
    return dedup


def merge_curated_items(base_items, auto_items):
    merged = list(base_items)
    existing_or_ids = {item.get('id') for item in base_items if item.get('source') == 'openrouter'}
    existing_urls = {item.get('url') for item in base_items if item.get('source') == 'huggingface'}
    for item in auto_items:
        if item.get('source') == 'openrouter' and item.get('id') in existing_or_ids:
            continue
        if item.get('source') == 'huggingface' and item.get('url') in existing_urls:
            continue
        merged.append(item)
    return merged


def modalities_from_or(model):
    arch = model.get('architecture') or {}
    merged = set((arch.get('input_modalities') or []) + (arch.get('output_modalities') or []))
    labels = []
    if 'text' in merged:
        labels.append('文本')
    if 'image' in merged:
        labels.append('图像')
    if 'video' in merged:
        labels.append('视频')
    if 'audio' in merged:
        labels.append('音频')
    if len(merged) >= 2:
        labels.insert(0, '多模态')
    seen = set()
    out = []
    for x in labels:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out[:4]


def format_context_meta(context_length):
    if not context_length:
        return '商用主力模型'
    if context_length >= 1_000_000:
        m = context_length / 1_000_000
        if abs(m - round(m)) < 0.05:
            return f'{int(round(m))}M 上下文'
        return f'{m:.1f}M 上下文'
    return f'{context_length // 1000}K 上下文'


def format_pricing_display(model):
    pricing = model.get('pricing') or {}
    try:
        prompt_p = float(pricing.get('prompt', -1))
        comp_p = float(pricing.get('completion', -1))
    except (TypeError, ValueError):
        return ''
    if prompt_p < 0 or comp_p < 0:
        return '动态路由计费'
    if prompt_p == 0 and comp_p == 0:
        return '免费'
    p_per_m = prompt_p * 1_000_000
    c_per_m = comp_p * 1_000_000

    def _fmt(val):
        if val >= 10:
            return f'{val:.0f}'
        if val >= 1:
            return f'{val:.2f}'.rstrip('0').rstrip('.')
        return f'{val:.3f}'.rstrip('0').rstrip('.')

    return f'${_fmt(p_per_m)} / ${_fmt(c_per_m)} per 1M'


def build_dynamic_or_why(spec, model, meta_ctx, pricing_display, freshness):
    if spec.get('why'):
        return spec['why']
    role = spec.get('why_role') or '当前一线主力模型'
    extras = []
    if meta_ctx and '上下文' in meta_ctx:
        extras.append(meta_ctx)
    if pricing_display and pricing_display not in ('动态路由计费',):
        extras.append(f'API {pricing_display}')
    if freshness and len(freshness) >= 7:
        extras.append(f'{freshness[:7]} 上线')
    if extras:
        return f"{role}（{'，'.join(extras[:2])}）"
    return role


def build_dynamic_hf_why(spec, hf):
    if spec.get('why'):
        return spec['why']
    role = spec.get('why_role') or '开源社区高口碑主力模型'
    likes = int(hf.get('likes') or 0)
    created = (hf.get('created_at') or '')[:7]
    extras = []
    if likes >= 100:
        extras.append(f'HF {likes:,} 赞')
    if created:
        extras.append(f'{created} 开源')
    if extras:
        return f"{role}（{'，'.join(extras)}）"
    return role


def build_item(spec, openrouter_map, hf_map):
    if spec['source'] == 'openrouter':
        model = openrouter_map[spec['id']]
        provider = provider_label_from_model(model)
        ctx = model.get('context_length') or 0
        meta_ctx = format_context_meta(ctx)
        freshness = fmt_date(model.get('created'))
        pricing_display = format_pricing_display(model)
        item = {
            'category': spec['category'],
            'source': 'OpenRouter',
            'name': clean_name(model.get('name') or spec['id'], provider),
            'provider': provider,
            'url': f"https://openrouter.ai/{spec['id']}",
            'freshness': freshness,
            'badge': spec['label'],
            'why': build_dynamic_or_why(spec, model, meta_ctx, pricing_display, freshness),
            'meta': meta_ctx,
            'tags': modalities_from_or(model),
        }
        if ctx:
            item['context_length'] = int(ctx)
        if pricing_display:
            item['pricing_display'] = pricing_display
        item['icon_url'] = resolve_icon(item, 'model')
        return item

    if spec['source'] == 'manual':
        item = {
            'category': spec['category'],
            'source': '官方补充',
            'name': spec['name'],
            'provider': spec['provider'],
            'url': spec['url'],
            'freshness': spec.get('freshness', ''),
            'badge': spec['badge'],
            'why': spec['why'],
            'meta': spec.get('meta', '官方发布'),
            'tags': spec.get('tags', []),
        }
        if spec.get('pricing_display'):
            item['pricing_display'] = spec['pricing_display']
        item['icon_url'] = resolve_icon(item, 'model')
        return item

    hf = hf_map[spec['url']]
    tag_map = {
        'text-generation': '文本',
        'text-to-image': '图像生成',
        'image-to-image': '图像编辑',
        'image-text-to-image': '图像生成',
        'image-text-to-text': '多模态',
        'automatic-speech-recognition': '语音识别',
        'image-to-video': '视频生成',
        'text-to-video': '视频生成',
        'video-to-video': '视频生成',
        'image-to-3d': '3D',
        'robotics': '具身智能',
        'depth-estimation': '空间感知',
    }
    tags = []
    ptag = hf.get('pipeline_tag') or ''
    if ptag in tag_map:
        tags.append(tag_map[ptag])
    tags.append('开源')

    item = {
        'category': spec['category'],
        'source': 'HuggingFace',
        'name': hf.get('display_name') or hf.get('name', '').split('/')[-1],
        'provider': hf.get('author', ''),
        'url': hf.get('url'),
        'freshness': (hf.get('created_at') or '')[:10],
        'badge': spec['label'],
        'why': build_dynamic_hf_why(spec, hf),
        'meta': f"❤️ {hf.get('likes', 0)}" if hf.get('likes') else '开源热门模型',
        'pricing_display': '开源免费',
        'tags': tags,
    }
    item['icon_url'] = resolve_icon(item, 'model')
    return item


def upgrade_superseded_openrouter_specs(specs, openrouter_map):
    """自动把写死 id 的 OpenRouter 条目平滑升级到同厂商同产品线的最新版。"""
    upgraded = []
    for spec in specs:
        if spec.get('source') != 'openrouter':
            upgraded.append(spec)
            continue
        mid = spec.get('id', '')
        current = openrouter_map.get(mid)
        if not current or '/' not in mid:
            upgraded.append(spec)
            continue
        provider = mid.split('/')[0]
        signature = _variant_signature(mid)
        newer = [
            model for model in openrouter_map.values()
            if model['id'].startswith(provider + '/')
            and _variant_signature(model['id']) == signature
            and (model.get('created') or 0) > (current.get('created') or 0)
            and not _is_non_model_variant(model['id'], model.get('name', ''))
            and not model['id'].lower().endswith(':free')
        ]
        if newer:
            newest = max(newer, key=lambda model: model.get('created') or 0)
            updated = dict(spec)
            updated['id'] = newest['id']
            upgraded.append(updated)
        else:
            upgraded.append(spec)
    return upgraded


def generate_curated_models():
    openrouter_map = fetch_openrouter_models()
    hf_map = load_local_models()

    base_specs = materialize_latest_specs(CURATED_ITEMS, openrouter_map, hf_map=hf_map)
    curated_specs = merge_curated_items(base_specs, build_auto_discovery_specs(openrouter_map))
    curated_specs = upgrade_superseded_openrouter_specs(curated_specs, openrouter_map)
    curated_specs = archive_superseded_openrouter_specs(curated_specs, openrouter_map)

    items = []
    for spec in curated_specs:
        try:
            items.append(build_item(spec, openrouter_map, hf_map))
        except KeyError:
            continue

    seen_urls = set()
    deduped = []
    for item in items:
        url = item.get('url')
        if url in seen_urls:
            continue
        seen_urls.add(url)
        deduped.append(item)
    items = deduped

    superseded = find_superseded_items(items, openrouter_map)
    if superseded:
        print(f'  ⚠️ {len(superseded)} 条已被同厂商更新版本取代，建议跟进：')
        for line in superseded[:8]:
            print(f'     - {line}')

    out = {
        'updated_at': datetime.now().isoformat(),
        'total': len(items),
        'categories': [
            {
                'id': cid,
                'name': name,
                'subtitle': subtitle,
                'count': sum(1 for x in items if x['category'] == cid),
            }
            for cid, name, subtitle in CATEGORY_ORDER
            if any(x['category'] == cid for x in items)
        ],
        'items': items,
    }

    with open(OUTPUT_PATH, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, indent=2)

    summary = f'生成精选模型榜单 {len(items)} 条'
    if superseded:
        summary += f'（{len(superseded)} 条待跟进新版）'
    return summary


if __name__ == '__main__':
    print(generate_curated_models())
