#!/usr/bin/env python3
"""
热度评分 v6 - 首页今日热点只保留高质量 AI 新闻，基于时间衰减 + 来源权威度 + 内容深度 + 通用事件信号自动排序（零写死版本号）。
"""

import json
import os
import re
from datetime import datetime, timezone

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")

CATEGORY_MAP = {
    "tool": "🛠️ 工具",
    "project": "💻 项目",
    "model": "🧠 模型",
    "news": "📰 新闻",
}

# 权威来源权重（覆盖官方实验室、中文一线 AI 媒体、国际主流 AI 媒体与工程博客）
SOURCE_WEIGHTS = {
    # 官方 AI 实验室 / 研究博客
    "OpenAI News": 14,
    "DeepMind Blog": 14,
    "HuggingFace Blog": 13,
    "Google AI Blog": 12,
    "NVIDIA Blog": 11,
    # 国内外主流 AI 科技媒体
    "量子位": 12,
    "爱范儿": 11,
    "TechCrunch AI": 12,
    "The Verge AI": 11,
    "The Decoder": 11,
    "VentureBeat AI": 10,
    "雷锋网": 10,
    "开源中国": 10,
    "InfoQ AI": 9,
    "MIT Tech Review": 10,
    "Ars Technica AI": 9,
    "Simon Willison": 10,
    "HF Daily Papers": 10,
    "IT之家": 8,
    "少数派": 8,
    # 兼容历史留存数据
    "机器之心": 10,
    "36氪": 8,
}

TRUSTED_NEWS_SOURCES = set(SOURCE_WEIGHTS.keys())
NOISY_NEWS_SOURCES = {
    "Hacker News AI", "Hacker News", "r/LocalLLaMA", "r/MachineLearning",
    "r/artificial", "V2EX", "Lobsters AI",
}

BAD_DESC_PATTERNS = (
    '点击查看原文', '文章网址：', '评论网址：', 'reddit.com/', 'v2ex.com/', '![图片', '```',
    'i hope they include it', "this is today's edition of the download", 'introducing: the nature issue',
    '立即报名', '早鸟票', '大会报名', '喜加一',
)

# 通用高价值 AI 里程碑信号（不写死任何具体模型版本号）
HIGH_SIGNAL_PATTERNS = (
    (re.compile(r'发布|上线|推出|正式版|开源|开放权重|推出全新', re.I), 3.0),
    (re.compile(r'大模型|推理模型|多模态|智能体|Agent|MCP|编程助手', re.I), 2.5),
    (re.compile(r'芯片|算力|出口管制|安全|防护|密码学|漏洞|基准|论文|突破', re.I), 2.5),
    (re.compile(r'融资|收购|合作|架构|评测|实测', re.I), 1.5),
)


def zh_ratio(text):
    text = str(text or '').strip()
    if not text:
        return 0.0
    zh = sum('\u4e00' <= c <= '\u9fff' for c in text)
    letters = sum(c.isalpha() or ('\u4e00' <= c <= '\u9fff') for c in text)
    return zh / max(letters, 1)


def parse_published_dt(value):
    text = str(value or '').strip()
    if not text:
        return None
    normalized = text.replace('Z', '+00:00')
    try:
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        for fmt in ('%Y-%m-%d %H:%M:%S', '%Y-%m-%d'):
            try:
                return datetime.strptime(text[:len(fmt)], fmt).replace(tzinfo=timezone.utc)
            except ValueError:
                continue
    return None


def recency_bonus(published_str, now_utc):
    dt = parse_published_dt(published_str)
    if not dt:
        return 0.0
    age_hours = max((now_utc - dt).total_seconds() / 3600.0, 0.0)
    if age_hours <= 24:
        return 14.0
    if age_hours <= 48:
        return 11.0
    if age_hours <= 72:
        return 8.0
    if age_hours <= 168:
        return 4.0
    if age_hours <= 336:
        return 1.0
    return -3.0


def signal_bonus(title_zh, summary):
    blob = f'{title_zh} {summary}'
    bonus = 0.0
    for pattern, pts in HIGH_SIGNAL_PATTERNS:
        if pattern.search(blob):
            bonus += pts
    return min(bonus, 7.0)


def resolve_zh_fields(item):
    lang = str(item.get('lang') or '').lower()
    if lang == 'zh':
        title_zh = (item.get('title_zh') or item.get('title') or '').strip()
        ai_summary = (item.get('ai_summary') or item.get('summary_zh') or item.get('summary') or '').strip()
    else:
        title_zh = (item.get('title_zh') or '').strip()
        ai_summary = (item.get('ai_summary') or item.get('summary_zh') or '').strip()
    return title_zh, ai_summary


def is_publishable_hot_news(item):
    title_zh, ai_summary = resolve_zh_fields(item)
    news_id = item.get('id') or ''
    if not news_id or not title_zh or not ai_summary:
        return False
    if len(title_zh) < 6 or len(ai_summary) < 12:
        return False
    if zh_ratio(title_zh) < 0.35 or zh_ratio(ai_summary) < 0.45:
        return False
    blob = f"{title_zh} {ai_summary}".lower()
    if any(p in blob for p in BAD_DESC_PATTERNS):
        return False
    return True


def compute_trending(now=None):
    now_utc = now or datetime.now(timezone.utc)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)

    candidates = []
    news_path = os.path.join(DATA_DIR, 'news.json')
    if os.path.exists(news_path):
        with open(news_path, encoding='utf-8') as f:
            news = json.load(f)

        for n in news:
            src = n.get('source', 'other')
            if src in NOISY_NEWS_SOURCES or src not in TRUSTED_NEWS_SOURCES:
                continue

            title_en = n.get('title') or ''
            if title_en.lower().startswith('the download:'):
                continue
            if not is_publishable_hot_news(n):
                continue

            title_zh, desc = resolve_zh_fields(n)
            published = str(n.get('published') or '')

            score = float(SOURCE_WEIGHTS.get(src, 5))
            score += recency_bonus(published, now_utc)
            if len(desc) >= 40:
                score += 4.0
            if len(desc) >= 80:
                score += 2.0
            body_len = len(str(n.get('content_zh') or n.get('content_text') or ''))
            if body_len >= 400:
                score += 3.0
            score += signal_bonus(title_zh, desc)
            # 轻度平衡中文一手优质资讯，避免全被英文翻译稿霸榜
            if (n.get('lang') or '').lower() == 'zh':
                score += 2.0

            candidates.append({
                'title': title_zh,
                'name': title_zh,
                'title_zh': title_zh,
                'url': n.get('url', ''),
                'type': 'news',
                'source': src,
                'lang': n.get('lang', ''),
                'score': round(score, 2),
                'detail': published[:10],
                'time': published[:10],
                'published': published,
                'description': desc[:120],
                'subtitle': desc[:120],
                'ai_summary': desc[:120],
                'category': '资讯',
                'news_id': n.get('id'),
                'internal_url': f"https://aihot.bt199.com/news/{n.get('id')}/" if n.get('id') else '',
            })

    # 去重（按前 24 字归一化标题，防止同一事件多篇重复占榜）
    seen = {}
    for item in candidates:
        key = re.sub(r'[\W_]+', '', item['name'].lower())[:24]
        if key not in seen or item['score'] > seen[key]['score']:
            seen[key] = item

    sorted_pool = sorted(
        seen.values(),
        key=lambda x: (x['score'], x.get('published', '')),
        reverse=True,
    )

    # 每个来源最多入榜 2 条，确保多源视角均衡
    ranked = []
    source_counts = {}
    for item in sorted_pool:
        src = item.get('source', '')
        if source_counts.get(src, 0) >= 2:
            continue
        source_counts[src] = source_counts.get(src, 0) + 1
        ranked.append(item)

    # 若受单源上限限制不足 10 条，允许补足到 10 条
    if len(ranked) < 10:
        used_ids = {x.get('news_id') for x in ranked}
        for item in sorted_pool:
            if item.get('news_id') in used_ids:
                continue
            ranked.append(item)
            used_ids.add(item.get('news_id'))
            if len(ranked) >= 10:
                break

    final_list = [x for x in ranked if x.get('type') == 'news'][:10]
    type_counts = {"tool": 0, "project": 0, "news": len(final_list), "model": 0}

    for item in final_list:
        item['type_label'] = CATEGORY_MAP.get(item.get('type', ''), '其他')
        item.pop('published', None)

    for item in ranked:
        item.pop('published', None)

    output = {
        'updated_at': datetime.now().isoformat(),
        'total': len(ranked),
        'hot_list': ranked[:50],
        'top_20': final_list[:20],
        'items': final_list[:20],
        'type_stats': type_counts,
    }

    with open(os.path.join(DATA_DIR, 'hot.json'), 'w', encoding='utf-8') as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    return f"生成 {len(final_list)} 条新闻热点 (新闻:{type_counts['news']})"


if __name__ == '__main__':
    print(compute_trending())
