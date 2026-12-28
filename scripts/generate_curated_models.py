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
MODELS_LIVE_PATH = os.path.join(os.path.dirname(__file__), '..', 'site', 'static', 'models-live.json')
OPENROUTER_SNAPSHOT_PATH = os.path.join(DATA_DIR, 'openrouter_models_snapshot.json')
OPENROUTER_URL = 'https://openrouter.ai/api/v1/models'
USD_CNY_RATE = 7.25

CN_PROVIDER_PREFIXES = {
    'deepseek', 'qwen', 'z-ai', 'minimax', 'moonshotai', 'xiaomi',
    'tencent', 'stepfun', 'inclusionai', 'bytedance-seed', 'bytedance',
    'baidu', 'kwaipilot', 'tongyi-mai', 'zai-org', 'minimaxai',
}

MAJOR_LIVE_PROVIDERS = {
    'openai', 'anthropic', 'google', 'deepseek', 'qwen', 'z-ai', 'minimax',
    'moonshotai', 'x-ai', 'meta', 'meta-llama', 'mistralai', 'nvidia',
    'tencent', 'stepfun', 'inclusionai', 'xiaomi', 'bytedance-seed',
    'bytedance', 'baidu', 'amazon', 'cohere', 'perplexity', 'microsoft',
    'upstage', 'thinkingmachines', 'prime-intellect', 'sakana', 'liquid',
    'subquadratic',
}

LIVE_CAP_KEYS = ('reasoning', 'tools', 'structured_outputs')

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
    # 顶级通用（全动态 OpenRouter 槽位，基准优先 + 180天滚动新鲜度窗口）
    {
        'category': 'top',
        'source': 'openrouter-latest',
        'provider_prefix': 'openai',
        'family': 'gpt',
        'variant': 'base',
        'prefer_benchmark': 'intelligence_index',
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
        'prefer_benchmark': 'intelligence_index',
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
        'prefer_benchmark': 'intelligence_index',
        'exclude_keywords': ['image', 'nano-banana', 'omni', 'lyria', 'gemma', 'embedding', 'lite'],
        'label': '谷歌主力',
        'why_role': 'Google 最新原生多模态主力，长上下文与音视频图文理解俱佳',
    },
    {
        'category': 'top',
        'source': 'openrouter-latest',
        'provider_prefix': 'moonshotai',
        'family': 'kimi',
        'variant': 'any',
        'prefer_benchmark': 'intelligence_index',
        'exclude_keywords': ['code'],
        'label': 'Kimi 旗舰',
        'why_role': '月之暗面最新通用旗舰，百万上下文推理与多模态响应速度处于国产一线',
    },
    {
        'category': 'top',
        'source': 'openrouter-latest',
        'provider_prefix': 'deepseek',
        'family': 'deepseek',
        'variant': 'any',
        'prefer_benchmark': 'intelligence_index',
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
        'prefer_benchmark': 'intelligence_index',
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
        'prefer_benchmark': 'intelligence_index',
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
        'prefer_benchmark': 'intelligence_index',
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
        'prefer_benchmark': 'intelligence_index',
        'exclude_keywords': ['mini', 'vision', 'fast'],
        'label': 'xAI 旗舰',
        'why_role': 'xAI 最新一代 Grok 旗舰模型，实时推理与复杂问答表现突出',
    },

    # 编程最强（动态追踪最新编码/Agent 高分旗舰，零写死版本号）
    {
        'category': 'coding',
        'source': 'openrouter-latest',
        'provider_prefix': 'anthropic',
        'family': 'claude',
        'variant': 'sonnet',
        'prefer_benchmark': 'coding_agent_index',
        'label': '开发者高频',
        'why_role': 'Claude Code 与主流 IDE 的高频工程底座，代码质量与速度平衡极佳',
    },
    {
        'category': 'coding',
        'source': 'openrouter-latest',
        'provider_prefix': 'google',
        'family': 'gemini',
        'variant': 'flagship',
        'fallback_variants': ['any'],
        'prefer_benchmark': 'coding_agent_index',
        'exclude_keywords': ['image', 'nano-banana', 'omni', 'lyria', 'gemma', 'embedding', 'lite'],
        'label': '谷歌编码主力',
        'why_role': 'Google 编码与 Agent 基准领先线，长上下文多文件重构表现出色',
    },
    {
        'category': 'coding',
        'source': 'openrouter-latest',
        'provider_prefix': 'moonshotai',
        'family': 'kimi',
        'variant': 'pro',
        'fallback_variants': ['code', 'any'],
        'prefer_benchmark': 'coding_agent_index',
        'label': 'Kimi 编程主力',
        'why_role': '月之暗面长上下文代码生成与 Agent 工程主力线，开源开放权重友好',
    },
    {
        'category': 'coding',
        'source': 'openrouter-latest',
        'provider_prefix': 'mistralai',
        'family': 'mistral',
        'variant': 'any',
        'prefer_benchmark': 'coding_agent_index',
        'exclude_keywords': ['nano', 'ministral', 'embed', 'moderation', 'saba', 'nemo'],
        'label': '高性价比编码',
        'why_role': 'Mistral 最新高性价比开源权重编码主力，Agent 工具调用与响应速度俱佳',
    },
    {
        'category': 'coding',
        'source': 'hf-latest',
        'authors': ['qwen', 'deepseek-ai', 'mistralai'],
        'include_keywords': ['coder', 'code'],
        'exclude_keywords': ['embed', 'rerank', 'qwen2', 'v2', 'v3', 'r1-distill', 'mt', 'asr', 'tts', 'image'],
        'pipeline_tags': ['text-generation', 'image-text-to-text'],
        'min_likes': 200,
        'prefer_recent': True,
        'max_age_days': 180,
        'fallback_without_include_keywords': True,
        'label': '开源代码主力',
        'why_role': '开源社区近期高关注的可自部署代码与推理主力，适合本地与私有化编码环境',
    },

    # 多模态主力
    {
        'category': 'multimodal',
        'source': 'openrouter-latest',
        'provider_prefix': ('meta', 'meta-llama'),
        'family': 'muse',
        'fallback_families': ['llama'],
        'variant': 'any',
        'prefer_benchmark': 'intelligence_index',
        'exclude_keywords': ['guard', '3.1', '3.2'],
        'require_input_modalities': ['image'],
        'label': 'Meta 多模态新线',
        'why_role': 'Meta 最新原生多模态系列，覆盖图文与视频理解工作流',
    },
    {
        'category': 'multimodal',
        'source': 'openrouter-latest',
        'provider_prefix': 'google',
        'family': 'gemini',
        'variant': 'any',
        'require_output_modalities': ['video'],
        'fallback_output_modalities': ['image'],
        'include_keywords': ['omni'],
        'exclude_keywords': ['nano-banana', 'lyria', 'gemma', 'embedding'],
        'label': '原生全模态交互',
        'why_role': 'Google 原生全模态旗舰线，支持图文视频多模态输入与实时视频输出',
    },
    {
        'category': 'multimodal',
        'source': 'openrouter-latest',
        'provider_prefix': 'qwen',
        'family': 'qwen',
        'variant': 'any',
        'require_input_modalities': ['image', 'video', 'audio'],
        'fallback_input_modalities': ['image', 'video'],
        'exclude_keywords': ['coder', 'max', 'math', 'mt', 'mini', 'nano', 'prime'],
        'label': '通义全模态主力',
        'why_role': '通义千问原生全模态理解线，原生覆盖文本、图像、音频与视频多源输入',
    },
    {
        'category': 'multimodal',
        'source': 'hf-latest',
        'authors': ['google'],
        'pipeline_tags': ['image-text-to-text'],
        'exclude_keywords': ['medgemma', 'shield', 'paligemma'],
        'min_likes': 300,
        'label': '开源多模态热门',
        'why_role': 'Google 开源多模态主力，轻量高质且社区生态完善',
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

    # 开源旗舰（全动态 HF 选择器，优先最新一代高口碑开源权重）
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
        'authors': ['mistralai'],
        'pipeline_tags': ['image-text-to-text', 'text-generation'],
        'exclude_keywords': ['embed', 'moderation'],
        'min_likes': 300,
        'prefer_recent': True,
        'label': 'Mistral 开源旗舰',
        'why_role': 'Mistral 最新一代开放权重主力，高吞吐推理与多语种能力兼备',
    },
    {
        'category': 'open',
        'source': 'hf-latest',
        'authors': ['deepseek-ai', 'nvidia', 'tencent', 'zai-org'],
        'pipeline_tags': ['text-generation', 'image-text-to-text'],
        'exclude_keywords': ['v2', 'v3', 'r1-distill', 'mt', 'dory', 'world', 'embodied'],
        'min_likes': 300,
        'prefer_recent': True,
        'max_age_days': 180,
        'label': '开源推理新旗舰',
        'why_role': '近半年社区热度领先的开源推理权重，适合 vLLM/SGLang 私有化部署',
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

    # 值得关注的新锐模型（全动态 OpenRouter 槽位，基准优先防轻量化新模反客为主）
    {
        'category': 'watch',
        'source': 'openrouter-latest',
        'provider_prefix': 'amazon',
        'family': 'ergo',
        'fallback_families': ['nova'],
        'variant': 'any',
        'prefer_benchmark': 'intelligence_index',
        'exclude_keywords': ['embed', 'micro', 'lite'],
        'label': 'AWS 开源新锐',
        'why_role': 'Amazon 最新百万上下文开放权重主力，推理性价比与企业集成度突出',
    },
    {
        'category': 'watch',
        'source': 'openrouter-latest',
        'provider_prefix': 'stepfun',
        'family': 'step',
        'variant': 'any',
        'prefer_benchmark': 'intelligence_index',
        'label': '阶跃星辰新旗舰',
        'why_role': '阶跃星辰最新一代多模态主力模型，值得持续关注',
    },
    {
        'category': 'watch',
        'source': 'openrouter-latest',
        'provider_prefix': 'nvidia',
        'family': 'nemotron',
        'variant': 'any',
        'prefer_benchmark': 'intelligence_index',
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
        'prefer_benchmark': 'intelligence_index',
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
        'prefer_benchmark': 'intelligence_index',
        'label': '蚂蚁百灵新线',
        'why_role': 'InclusionAI 最新百灵系列模型，高性价比国产开源/商用新锐',
    },
    {
        'category': 'watch',
        'source': 'openrouter-latest',
        'provider_prefix': 'xiaomi',
        'family': 'mimo',
        'variant': 'any',
        'prefer_benchmark': 'intelligence_index',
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

# 通用轻量化/高速变体词（无基准回退时优先标准旗舰/Pro 档，而非后发的轻量化/加速变体）
LIGHTWEIGHT_VARIANT_KEYWORDS = (
    'mini', 'nano', 'lite', 'micro', 'flash', 'flashx', 'air', 'mopd',
    'fast', 'haiku', 'small', 'tiny', 'distill', 'turbo', 'ultraspeed',
)

# 垂类/非通用文本发射过滤词（用于新发速递守护）
NICHE_LAUNCH_KEYWORDS = (
    'cyber', 'legal', 'guard', 'embed', 'embedding', 'moderation',
    'rerank', 'image', 'nano-banana', 'lyria', 'audio', 'tts', 'asr',
    'transcribe', 'mt',
)

# 基准选型与全球 Top 保底的滚动新鲜度窗口（天）及近同分优先更新容差
BENCHMARK_WINDOW_DAYS = 180
BENCHMARK_RECENCY_TIE_TOLERANCE = 1.0
FRESH_UNBENCHMARKED_WINDOW_DAYS = 14
GLOBAL_TOP_IQ_GUARD_COUNT = 6

TIER1_FRESH_LAUNCH_PROVIDERS = {
    'openai', 'anthropic', 'google', 'deepseek', 'qwen', 'z-ai',
    'minimax', 'moonshotai', 'x-ai',
}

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


def _is_lightweight_variant(model_id, model_name=''):
    blob = f"{(model_id or '').lower()} {(model_name or '').lower()}"
    return any(_has_token(blob, kw) for kw in LIGHTWEIGHT_VARIANT_KEYWORDS)


def _prompt_price_per_m(model):
    pricing = model.get('pricing') or {}
    raw = pricing.get('prompt')
    if raw is None:
        return -1.0
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return -1.0
    if val < 0:
        return -1.0
    return val * 1_000_000


def _prompt_price_tier(model):
    """把输入单价映射为 0(未知)/1(经济)/2(中档)/3(旗舰档)，用于无基准时的档位保底。"""
    per_m = _prompt_price_per_m(model)
    if per_m < 0:
        return 0
    if per_m < 0.25:
        return 1
    if per_m < 1.0:
        return 2
    return 3


def _get_benchmark(model, benchmark_key):
    if not benchmark_key:
        return None
    aa = (model.get('benchmarks') or {}).get('artificial_analysis') or {}
    raw_val = aa.get(benchmark_key)
    if isinstance(raw_val, (int, float)):
        return round(float(raw_val), 1)
    return None


def _latest_ts_by_provider_sig(openrouter_map):
    latest = {}
    for mid, model in openrouter_map.items():
        if '/' not in mid or _is_non_model_variant(mid, model.get('name', '')):
            continue
        if mid.lower().endswith(':free'):
            continue
        key = (mid.split('/')[0], _variant_signature(mid))
        ts = openrouter_created(model)
        if ts > latest.get(key, -1):
            latest[key] = ts
    return latest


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
    prefer_benchmark=None,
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

    max_ts = max((openrouter_created(m) for m in openrouter_map.values()), default=0)
    real_timestamps = max_ts > 1_000_000_000
    # 仅在真实时间戳场景下启用 180 天滚动新鲜度窗口，兼容测试夹具中的小整数时间戳
    bench_fresh_cutoff = (max_ts - BENCHMARK_WINDOW_DAYS * 86400) if real_timestamps else 0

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

        created_ts = openrouter_created(model)
        bench_score = _get_benchmark(model, prefer_benchmark) if (prefer_benchmark and created_ts >= bench_fresh_cutoff) else None
        candidates.append({
            'model_id': model_id,
            'bench': bench_score,
            'created_ts': created_ts,
            'is_lw': _is_lightweight_variant(low_id, low_name),
            'price_tier': _prompt_price_tier(model),
        })

    if not candidates:
        return None

    if prefer_benchmark:
        benchmarked = [c for c in candidates if c['bench'] is not None]
        if benchmarked:
            best_score = max(c['bench'] for c in benchmarked)
            # 基准优先；若两个候选差距 <= 1.0 分，则优先发布时间更新的一代
            near_best = [
                c for c in benchmarked
                if (best_score - c['bench']) <= BENCHMARK_RECENCY_TIE_TOLERANCE + 1e-9
            ]
            return max(
                near_best,
                key=lambda c: (c['created_ts'], c['bench'], c['model_id']),
            )['model_id']

        # 窗口内无任何基准分时：标准旗舰/Pro 与更高价格档优先于后发轻量化变体
        pool = candidates
        if real_timestamps:
            provider_max_ts = max(c['created_ts'] for c in candidates)
            recent_pool = [
                c for c in candidates
                if c['created_ts'] >= provider_max_ts - BENCHMARK_WINDOW_DAYS * 86400
            ]
            if recent_pool:
                pool = recent_pool
        if real_timestamps or any(c['price_tier'] > 0 for c in pool):
            return max(
                pool,
                key=lambda c: (0 if c['is_lw'] else 1, c['price_tier'], c['created_ts'], c['model_id']),
            )['model_id']

    return max(candidates, key=lambda c: (c['created_ts'], c['model_id']))['model_id']


def _is_hf_noise(model):
    blob = ' '.join([
        str(model.get('name') or ''),
        str(model.get('display_name') or ''),
        str(model.get('author') or ''),
        ' '.join(model.get('tags') or []),
    ]).lower()
    return any(p in blob for p in HF_NOISE_PATTERNS)


def _parse_iso_date(date_str):
    raw = str(date_str or '').strip()[:10]
    if len(raw) != 10:
        return None
    try:
        return datetime.strptime(raw, '%Y-%m-%d').replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def resolve_latest_hf_url(hf_map, spec, used_urls=None):
    used = set(used_urls or ())
    authors = {a.lower() for a in (spec.get('authors') or [])}
    pipelines = {p.lower() for p in (spec.get('pipeline_tags') or [])}
    includes = [k.lower() for k in (spec.get('include_keywords') or [])]
    excludes = [k.lower() for k in (spec.get('exclude_keywords') or [])]
    min_likes = int(spec.get('min_likes', MIN_HF_LIKES))
    prefer_recent = bool(spec.get('prefer_recent', False))
    max_age_days = spec.get('max_age_days')
    fallback_no_includes = bool(spec.get('fallback_without_include_keywords', False))

    # 以数据集中最新模型日期为参考时间，保证离线/历史快照下同样稳定可复现
    parsed_dates = [dt for m in hf_map.values() if (dt := _parse_iso_date(m.get('created_at'))) is not None]
    ref_dt = max(parsed_dates) if parsed_dates else datetime.now(timezone.utc)

    def _collect(strict_likes=True, strict_pipeline=True, use_includes=True, enforce_age=True):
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
            if use_includes and includes and not any(k in blob for k in includes):
                continue
            if excludes and any(k in blob for k in excludes):
                continue

            created = str(model.get('created_at') or '')[:10]
            if enforce_age and max_age_days:
                dt = _parse_iso_date(created)
                if dt is not None and (ref_dt - dt).days > int(max_age_days):
                    continue

            year_bonus = 0.0
            if len(created) >= 7 and created[:4].isdigit() and created[5:7].isdigit():
                months = int(created[:4]) * 12 + int(created[5:7])
                # 越新的模型权重越高，避免老模型长期压住新旗舰
                year_bonus = (months - (ref_dt.year - 2) * 12) * (4.0 if prefer_recent else 1.8)
            score = math.log1p(max(likes, 0)) * 14.0 + year_bonus
            scored.append((score, likes, created, url))
        scored.sort(reverse=True)
        return scored

    candidates = _collect(strict_likes=True, strict_pipeline=True, use_includes=True, enforce_age=True)
    if not candidates and fallback_no_includes and includes:
        candidates = _collect(strict_likes=True, strict_pipeline=True, use_includes=False, enforce_age=True)
    if not candidates and max_age_days:
        candidates = _collect(strict_likes=True, strict_pipeline=True, use_includes=True, enforce_age=False)
    if not candidates:
        candidates = _collect(strict_likes=False, strict_pipeline=True, use_includes=True, enforce_age=False)
    if not candidates and fallback_no_includes and includes:
        candidates = _collect(strict_likes=False, strict_pipeline=True, use_includes=False, enforce_age=False)
    if not candidates and pipelines:
        candidates = _collect(strict_likes=False, strict_pipeline=False, use_includes=False, enforce_age=False)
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

    # 先让 open 分类中精确锁定厂商的 HF 旗舰优先占位，防止 coding 的无关键词回退抢走 Qwen 开源通用王者
    reserved_hf_by_index = {}
    if hf_map:
        for idx, spec in enumerate(specs):
            if spec.get('source') == 'hf-latest' and spec.get('category') == 'open':
                hf_url = resolve_latest_hf_url(hf_map, spec, used_urls=used_hf_urls)
                if hf_url:
                    used_hf_urls.add(hf_url)
                    reserved_hf_by_index[idx] = hf_url

    for idx, spec in enumerate(specs):
        source = spec.get('source')
        if source == 'openrouter-latest':
            families = [spec.get('family', '')] + list(spec.get('fallback_families') or [])
            variants = [spec.get('variant', 'base')] + list(spec.get('fallback_variants') or [])
            in_mod_options = [spec.get('require_input_modalities')]
            if spec.get('fallback_input_modalities'):
                in_mod_options.append(spec.get('fallback_input_modalities'))
            out_mod_options = [spec.get('require_output_modalities')]
            if spec.get('fallback_output_modalities'):
                out_mod_options.append(spec.get('fallback_output_modalities'))

            model_id = None
            for req_in in in_mod_options:
                for req_out in out_mod_options:
                    for fam in families:
                        for var in variants:
                            model_id = resolve_latest_openrouter_id(
                                openrouter_map,
                                spec['provider_prefix'],
                                fam,
                                var,
                                exclude_keywords=spec.get('exclude_keywords'),
                                include_keywords=spec.get('include_keywords'),
                                require_input_modalities=req_in,
                                require_output_modalities=req_out,
                                exclude_ids=used_or_ids,
                                prefer_benchmark=spec.get('prefer_benchmark'),
                            )
                            if model_id:
                                break
                        if model_id:
                            break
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
            hf_url = reserved_hf_by_index.get(idx) or resolve_latest_hf_url(hf_map, spec, used_urls=used_hf_urls)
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
    max_ts = max((openrouter_created(m) for m in openrouter_map.values()), default=0)
    real_timestamps = max_ts > 1_000_000_000
    bench_cutoff = (max_ts - BENCHMARK_WINDOW_DAYS * 86400) if real_timestamps else 0
    fresh_cutoff = (max_ts - FRESH_UNBENCHMARKED_WINDOW_DAYS * 86400) if real_timestamps else 0
    latest_by_sig = _latest_ts_by_provider_sig(openrouter_map)
    non_free_ids = {
        mid.lower() for mid in openrouter_map
        if not mid.lower().endswith(':free')
    }

    xiaomi_candidates = []
    fresh_major_by_provider = {}
    for model_id, model in openrouter_map.items():
        name = model.get('name', '')
        if _is_non_model_variant(model_id, name):
            continue
        low_id = model_id.lower()
        if low_id.endswith(':free') and low_id[:-5] in non_free_ids:
            continue
        low = f'{low_id} {name.lower()}'
        created_ts = openrouter_created(model)
        prefix = low_id.split('/')[0] if '/' in low_id else ''

        if 'xiaomi/' in low_id or 'mimo' in low:
            iq = _get_benchmark(model, 'intelligence_index') if created_ts >= bench_cutoff else None
            xiaomi_candidates.append({
                'id': model_id,
                'iq': iq,
                'is_lw': _is_lightweight_variant(low_id, name),
                'price_tier': _prompt_price_tier(model),
                'created_ts': created_ts,
            })

        # Day-0 新发旗舰守护：一线大厂近 14 天刚发布且尚未有基准分的主力文本模型，即时进入 watch 新发速递
        if (
            real_timestamps
            and prefix in TIER1_FRESH_LAUNCH_PROVIDERS
            and created_ts >= fresh_cutoff
            and _get_benchmark(model, 'intelligence_index') is None
            and created_ts >= latest_by_sig.get((prefix, _variant_signature(model_id)), 0)
            and not _is_lightweight_variant(low_id, name)
            and not any(_has_token(low, kw) for kw in NICHE_LAUNCH_KEYWORDS)
            and _prompt_price_per_m(model) >= 0.5
        ):
            arch = model.get('architecture') or {}
            out_mods = {m.lower() for m in (arch.get('output_modalities') or ['text'])}
            if 'text' in out_mods and not (out_mods & {'image', 'audio', 'video'}):
                prev = fresh_major_by_provider.get(prefix)
                if prev is None or created_ts > prev[0]:
                    fresh_major_by_provider[prefix] = (created_ts, model_id, model)

    specs = []
    if xiaomi_candidates:
        has_any_bench = any(c['iq'] is not None for c in xiaomi_candidates)
        has_any_price = any(c['price_tier'] > 0 for c in xiaomi_candidates)
        xiaomi_candidates.sort(
            key=lambda c: (
                (1 if c['iq'] is not None else 0) if has_any_bench else 0,
                (c['iq'] if c['iq'] is not None else -1.0) if has_any_bench else 0.0,
                (0 if c['is_lw'] else 1) if (has_any_bench or has_any_price) else 0,
                c['price_tier'] if (has_any_bench or has_any_price) else 0,
                c['created_ts'],
                c['id'],
            ),
            reverse=True,
        )
        seen_series = set()
        for c in xiaomi_candidates:
            series = auto_discovery_series_key(c['id'], openrouter_map[c['id']])
            if series in seen_series:
                continue
            seen_series.add(series)
            specs.append({
                'category': 'watch',
                'source': 'openrouter',
                'id': c['id'],
                'label': '自动发现',
                'why_role': '从 OpenRouter 自动发现的小米 MiMo 高关注国产模型',
            })

    for _, (_, model_id, model) in sorted(fresh_major_by_provider.items(), key=lambda kv: kv[1][0], reverse=True):
        provider_label = provider_label_from_model(model)
        specs.append({
            'category': 'watch',
            'source': 'openrouter',
            'id': model_id,
            'label': '新发速递',
            'why_role': f'{provider_label} 近两周新发布主力模型，基准评分更新中',
        })

    return specs


def build_global_top_iq_safety_net_specs(openrouter_map, existing_specs, *, top_k=GLOBAL_TOP_IQ_GUARD_COUNT):
    """全球 Top-IQ 保底机制：确保近 180 天内全球智能基准前排的非过时模型无一遗漏。"""
    max_ts = max((openrouter_created(m) for m in openrouter_map.values()), default=0)
    real_timestamps = max_ts > 1_000_000_000
    cutoff_ts = (max_ts - BENCHMARK_WINDOW_DAYS * 86400) if real_timestamps else 0
    latest_by_sig = _latest_ts_by_provider_sig(openrouter_map)
    non_free_ids = {
        mid.lower() for mid in openrouter_map
        if not mid.lower().endswith(':free')
    }

    ranked = []
    for model_id, model in openrouter_map.items():
        if '/' not in model_id or _is_non_model_variant(model_id, model.get('name', '')):
            continue
        low_id = model_id.lower()
        if low_id.endswith(':free') and low_id[:-5] in non_free_ids:
            continue
        created_ts = openrouter_created(model)
        if created_ts < cutoff_ts:
            continue
        iq = _get_benchmark(model, 'intelligence_index')
        if iq is None:
            continue
        provider = model_id.split('/')[0]
        if created_ts < latest_by_sig.get((provider, _variant_signature(model_id)), 0):
            continue
        ranked.append((iq, created_ts, model_id))

    if not ranked:
        return []

    ranked.sort(reverse=True)
    existing_ids = {
        s.get('id') for s in existing_specs
        if s.get('source') == 'openrouter' and s.get('id')
    }
    top_providers = {
        s['id'].split('/')[0].lower()
        for s in existing_specs
        if s.get('category') == 'top' and s.get('source') == 'openrouter' and '/' in (s.get('id') or '')
    }

    added = []
    for iq, _, model_id in ranked[:top_k]:
        if model_id in existing_ids:
            continue
        model = openrouter_map[model_id]
        prefix = model_id.split('/')[0].lower()
        provider_label = provider_label_from_model(model)
        iq_txt = int(iq) if float(iq).is_integer() else iq
        if prefix not in top_providers:
            category = 'top'
            label = '全球高分旗舰'
            why_role = f'{provider_label} 全球智能基准前排旗舰主力（IQ {iq_txt}）'
            top_providers.add(prefix)
        else:
            category = 'watch'
            label = '全球 Top 高分线'
            why_role = f'{provider_label} 全球智能基准前排高分主力线（IQ {iq_txt}）'
        existing_ids.add(model_id)
        added.append({
            'category': category,
            'source': 'openrouter',
            'id': model_id,
            'label': label,
            'why_role': why_role,
            'auto_resolved': True,
        })
    return added


def sort_curated_items(items):
    """按客观基准分动态排序 top / coding / watch，并保持 CATEGORY_ORDER 分类顺序。"""
    cat_rank = {cid: idx for idx, (cid, _, _) in enumerate(CATEGORY_ORDER)}
    by_cat = {}
    for item in items:
        by_cat.setdefault(item.get('category'), []).append(item)

    ordered = []
    for cid in sorted(by_cat, key=lambda c: cat_rank.get(c, 999)):
        group = by_cat[cid]
        if cid in ('top', 'watch'):
            group.sort(
                key=lambda x: (
                    x.get('iq') if x.get('iq') is not None else -1,
                    x.get('ca') if x.get('ca') is not None else -1,
                    x.get('freshness') or '',
                    x.get('name') or '',
                ),
                reverse=True,
            )
        elif cid == 'coding':
            group.sort(
                key=lambda x: (
                    x.get('ca') if x.get('ca') is not None else -1,
                    x.get('iq') if x.get('iq') is not None else -1,
                    x.get('freshness') or '',
                    x.get('name') or '',
                ),
                reverse=True,
            )
        ordered.extend(group)
    return ordered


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


def _round_price_per_m(raw_val):
    if raw_val is None:
        return None
    try:
        val = float(raw_val)
    except (TypeError, ValueError):
        return None
    if val < 0:
        return None
    per_m = val * 1_000_000
    if per_m == 0:
        return 0
    rounded = round(per_m, 4)
    return int(rounded) if rounded.is_integer() else rounded


def _clean_bench_score(raw_val):
    if not isinstance(raw_val, (int, float)):
        return None
    rounded = round(float(raw_val), 1)
    return int(rounded) if rounded.is_integer() else rounded


def _extract_or_structured_fields(model, free_base_ids):
    mid = model.get('id') or ''
    low = mid.lower()
    prefix = low.split('/')[0] if '/' in low else ''
    pricing = model.get('pricing') or {}
    in_usd = _round_price_per_m(pricing.get('prompt'))
    out_usd = _round_price_per_m(pricing.get('completion'))
    cache_read_usd = _round_price_per_m(pricing.get('input_cache_read'))

    top_provider = model.get('top_provider') or {}
    raw_mo = top_provider.get('max_completion_tokens')
    max_output = int(raw_mo) if isinstance(raw_mo, (int, float)) and raw_mo > 0 else None

    aa = (model.get('benchmarks') or {}).get('artificial_analysis') or {}
    iq = _clean_bench_score(aa.get('intelligence_index'))
    ca = _clean_bench_score(aa.get('coding_agent_index'))

    supported = set(model.get('supported_parameters') or [])
    caps = [c for c in LIVE_CAP_KEYS if c in supported]

    is_open_weight = bool(model.get('is_open_weight'))
    is_cn = prefix in CN_PROVIDER_PREFIXES
    has_free = (
        low in free_base_ids
        or low.endswith(':free')
        or (in_usd == 0 and out_usd == 0)
    )
    hf_id = str(model.get('hugging_face_id') or '').strip()

    return {
        'model_id': mid,
        'in_usd': in_usd,
        'out_usd': out_usd,
        'cache_read_usd': cache_read_usd,
        'max_output': max_output,
        'iq': iq,
        'ca': ca,
        'is_open_weight': is_open_weight,
        'is_cn': is_cn,
        'has_free': has_free,
        'caps': caps,
        'hf_id': hf_id,
    }


def _collect_free_base_ids(openrouter_map):
    return {
        mid.lower()[:-5]
        for mid in openrouter_map
        if mid.lower().endswith(':free')
    }


def _build_hf_to_or_map(openrouter_map):
    mapping = {}
    for mid, model in sorted(
        openrouter_map.items(),
        key=lambda kv: (kv[0].lower().endswith(':free'), -openrouter_created(kv[1])),
    ):
        if _is_non_model_variant(mid, model.get('name', '')):
            continue
        hf_id = str(model.get('hugging_face_id') or '').strip().lower()
        if hf_id and hf_id not in mapping:
            mapping[hf_id] = model
    return mapping


def build_models_live_payload(openrouter_map, *, updated_at=None, now_dt=None, max_kb=92.0):
    """基于实时 OpenRouter 快照生成轻量化 site/static/models-live.json（<= 100KB）。"""
    free_base_ids = _collect_free_base_ids(openrouter_map)
    non_free_ids = {
        mid.lower() for mid in openrouter_map
        if not mid.lower().endswith(':free')
    }

    clean_models = []
    for mid, model in openrouter_map.items():
        if _is_non_model_variant(mid, model.get('name', '')):
            continue
        low = mid.lower()
        if low.endswith(':free') and low[:-5] in non_free_ids:
            continue
        clean_models.append(model)

    total_clean = len(clean_models)

    max_created = max((openrouter_created(m) for m in clean_models), default=0)
    real_timestamps = max_created > 1_000_000_000
    if now_dt is not None:
        ref_dt = now_dt if now_dt.tzinfo else now_dt.replace(tzinfo=timezone.utc)
    elif real_timestamps:
        ref_dt = max(datetime.now(timezone.utc), datetime.fromtimestamp(max_created, tz=timezone.utc))
    else:
        ref_dt = datetime.now(timezone.utc)

    cutoff_year = max(2025, ref_dt.year - 1)
    cutoff_ts = datetime(cutoff_year, 1, 1, tzinfo=timezone.utc).timestamp() if real_timestamps else 0
    cutoff_30d_ts = (ref_dt.timestamp() - 30 * 86400) if real_timestamps else 0

    new_30d_count = 0
    rows_with_meta = []
    for model in clean_models:
        mid = model.get('id') or ''
        pricing = model.get('pricing') or {}
        try:
            raw_in = float(pricing.get('prompt', -1))
            raw_out = float(pricing.get('completion', -1))
        except (TypeError, ValueError):
            continue
        # 跳过负数动态路由模型（如 openrouter/auto 的 -1）
        if raw_in < 0 or raw_out < 0:
            continue

        created_ts = openrouter_created(model)
        is_new_30d = bool(real_timestamps and created_ts >= cutoff_30d_ts)
        if is_new_30d:
            new_30d_count += 1

        if real_timestamps and created_ts < cutoff_ts:
            continue

        fields = _extract_or_structured_fields(model, free_base_ids)
        prefix = mid.split('/')[0].lower() if '/' in mid else ''
        is_major = prefix in MAJOR_LIVE_PROVIDERS
        has_signal = (
            fields['iq'] is not None
            or fields['ca'] is not None
            or fields['has_free']
            or is_new_30d
        )
        if not (is_major or has_signal):
            continue

        provider_label = provider_label_from_model(model)
        arch = model.get('architecture') or {}
        im = list(arch.get('input_modalities') or ['text'])
        om = list(arch.get('output_modalities') or ['text'])

        row = {
            'id': mid,
            'n': clean_name(model.get('name') or mid, provider_label),
            'p': prefix,
            'pl': provider_label,
            'd': fmt_date(created_ts),
            'ctx': int(model.get('context_length') or 0),
            'in': fields['in_usd'] if fields['in_usd'] is not None else 0,
            'out': fields['out_usd'] if fields['out_usd'] is not None else 0,
            'im': im,
            'om': om,
            'caps': fields['caps'],
        }
        if fields['max_output']:
            row['mo'] = fields['max_output']
        if fields['cache_read_usd'] is not None:
            row['cr'] = fields['cache_read_usd']
        if fields['is_open_weight']:
            row['ow'] = True
        if fields['is_cn']:
            row['cn'] = True
        if fields['has_free']:
            row['fr'] = True
        if fields['iq'] is not None:
            row['iq'] = fields['iq']
        if fields['ca'] is not None:
            row['ca'] = fields['ca']
        if fields['hf_id']:
            row['hf'] = fields['hf_id']

        rows_with_meta.append((created_ts, is_major, has_signal, row))

    rows_with_meta.sort(
        key=lambda x: (
            x[3].get('d') or '',
            x[3].get('iq') or 0,
            x[3].get('ca') or 0,
            x[3]['id'],
        ),
        reverse=True,
    )

    models_list = [x[3] for x in rows_with_meta]

    # 体积安全阀：若未来模型增长导致体积接近上限，按最旧无基准非免费条目裁剪，确保始终 <= 92KB
    payload = {
        'updated_at': updated_at or ref_dt.strftime('%Y-%m-%dT%H:%M:%SZ'),
        'usd_cny': USD_CNY_RATE,
        'total_clean': total_clean,
        'new_30d_count': new_30d_count,
        'models': models_list,
    }
    encoded = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    if len(encoded) / 1024 > max_kb:
        prioritized = sorted(
            rows_with_meta,
            key=lambda x: (
                1 if (x[3].get('iq') is not None or x[3].get('ca') is not None or x[3].get('fr')) else 0,
                1 if x[1] else 0,
                x[0],
            ),
            reverse=True,
        )
        kept = []
        for entry in prioritized:
            kept.append(entry)
            if len(kept) % 10 == 0:
                test_payload = dict(payload, models=[e[3] for e in kept])
                if len(json.dumps(test_payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')) / 1024 > max_kb:
                    kept = kept[:-10]
                    break
        kept.sort(key=lambda x: (x[3].get('d') or '', x[3].get('iq') or 0, x[3].get('ca') or 0), reverse=True)
        payload['models'] = [e[3] for e in kept]

    return payload


def build_item(spec, openrouter_map, hf_map, *, free_base_ids=None, hf_to_or=None):
    free_bases = free_base_ids if free_base_ids is not None else _collect_free_base_ids(openrouter_map)
    hf_match_map = hf_to_or if hf_to_or is not None else _build_hf_to_or_map(openrouter_map)

    if spec['source'] == 'openrouter':
        model = openrouter_map[spec['id']]
        provider = provider_label_from_model(model)
        ctx = model.get('context_length') or 0
        meta_ctx = format_context_meta(ctx)
        freshness = fmt_date(model.get('created'))
        pricing_display = format_pricing_display(model)
        fields = _extract_or_structured_fields(model, free_bases)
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
            'model_id': fields['model_id'],
            'in_usd': fields['in_usd'],
            'out_usd': fields['out_usd'],
            'cache_read_usd': fields['cache_read_usd'],
            'max_output': fields['max_output'],
            'iq': fields['iq'],
            'ca': fields['ca'],
            'is_open_weight': fields['is_open_weight'],
            'is_cn': fields['is_cn'],
            'has_free': fields['has_free'],
            'caps': fields['caps'],
        }
        if ctx:
            item['context_length'] = int(ctx)
        if pricing_display:
            item['pricing_display'] = pricing_display
        item['icon_url'] = resolve_icon(item, 'model')
        return item

    if spec['source'] == 'manual':
        provider_str = str(spec.get('provider') or '')
        pricing_str = str(spec.get('pricing_display') or '')
        is_cn = (
            provider_str.lower() in {'bytedance seed', '快手可灵', 'zhipu', 'deepseek', 'qwen', 'minimax', 'moonshotai'}
            or any('\u4e00' <= ch <= '\u9fff' for ch in provider_str)
        )
        item = {
            'category': spec['category'],
            'source': '官方补充',
            'name': spec['name'],
            'provider': provider_str,
            'url': spec['url'],
            'freshness': spec.get('freshness', ''),
            'badge': spec['badge'],
            'why': spec['why'],
            'meta': spec.get('meta', '官方发布'),
            'tags': spec.get('tags', []),
            'model_id': '',
            'in_usd': None,
            'out_usd': None,
            'cache_read_usd': None,
            'max_output': None,
            'iq': None,
            'ca': None,
            'is_open_weight': False,
            'is_cn': is_cn,
            'has_free': '免费' in pricing_str,
            'caps': [],
        }
        if pricing_str:
            item['pricing_display'] = pricing_str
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

    hf_repo_id = str(hf.get('name') or '').strip()
    if not hf_repo_id and hf.get('url') and 'huggingface.co/' in hf['url']:
        hf_repo_id = hf['url'].split('huggingface.co/', 1)[1].strip('/')
    author_low = str(hf.get('author') or '').lower()
    or_match = hf_match_map.get(hf_repo_id.lower()) if hf_repo_id else None
    or_fields = _extract_or_structured_fields(or_match, free_bases) if or_match else None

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
        'model_id': or_fields['model_id'] if or_fields else hf_repo_id,
        'in_usd': or_fields['in_usd'] if or_fields else None,
        'out_usd': or_fields['out_usd'] if or_fields else None,
        'cache_read_usd': or_fields['cache_read_usd'] if or_fields else None,
        'max_output': or_fields['max_output'] if or_fields else None,
        'iq': or_fields['iq'] if or_fields else None,
        'ca': or_fields['ca'] if or_fields else None,
        'is_open_weight': True,
        'is_cn': (or_fields['is_cn'] if or_fields else False) or (author_low in CN_PROVIDER_PREFIXES),
        'has_free': True,
        'caps': or_fields['caps'] if or_fields else [],
    }
    if or_match and or_match.get('context_length'):
        item['context_length'] = int(or_match['context_length'])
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


def _read_snapshot_updated_at():
    if os.path.exists(OPENROUTER_SNAPSHOT_PATH):
        try:
            with open(OPENROUTER_SNAPSHOT_PATH, 'r', encoding='utf-8') as f:
                payload = json.load(f)
            if isinstance(payload, dict) and payload.get('updated_at'):
                return str(payload['updated_at'])
        except (OSError, json.JSONDecodeError):
            pass
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def generate_curated_models():
    openrouter_map = fetch_openrouter_models()
    hf_map = load_local_models()
    free_base_ids = _collect_free_base_ids(openrouter_map)
    hf_to_or = _build_hf_to_or_map(openrouter_map)

    live_payload = build_models_live_payload(
        openrouter_map,
        updated_at=_read_snapshot_updated_at(),
    )
    os.makedirs(os.path.dirname(MODELS_LIVE_PATH), exist_ok=True)
    with open(MODELS_LIVE_PATH, 'w', encoding='utf-8') as f:
        json.dump(live_payload, f, ensure_ascii=False, separators=(',', ':'))

    base_specs = materialize_latest_specs(CURATED_ITEMS, openrouter_map, hf_map=hf_map)
    safety_specs = build_global_top_iq_safety_net_specs(openrouter_map, base_specs)
    curated_specs = merge_curated_items(base_specs, safety_specs)
    curated_specs = merge_curated_items(curated_specs, build_auto_discovery_specs(openrouter_map))
    curated_specs = upgrade_superseded_openrouter_specs(curated_specs, openrouter_map)
    curated_specs = archive_superseded_openrouter_specs(curated_specs, openrouter_map)

    items = []
    for spec in curated_specs:
        try:
            items.append(build_item(spec, openrouter_map, hf_map, free_base_ids=free_base_ids, hf_to_or=hf_to_or))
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
    items = sort_curated_items(deduped)

    superseded = find_superseded_items(items, openrouter_map)
    if superseded:
        print(f'  ⚠️ {len(superseded)} 条已被同厂商更新版本取代，建议跟进：')
        for line in superseded[:8]:
            print(f'     - {line}')

    out = {
        'updated_at': datetime.now().isoformat(),
        'usd_cny': USD_CNY_RATE,
        'total_clean': live_payload['total_clean'],
        'new_30d_count': live_payload['new_30d_count'],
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

    live_kb = os.path.getsize(MODELS_LIVE_PATH) / 1024
    summary = (
        f"生成精选模型榜单 {len(items)} 条，"
        f"导出实时模型库 {len(live_payload['models'])} 条（{live_kb:.1f}KB）"
    )
    if superseded:
        summary += f'（{len(superseded)} 条待跟进新版）'
    return summary


if __name__ == '__main__':
    print(generate_curated_models())
