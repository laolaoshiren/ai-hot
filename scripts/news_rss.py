#!/usr/bin/env python3
"""RSS 新闻采集器 v4 - 实测可用高信噪比中英文 AI 源 + 词边界精确过滤 + 30天滚动窗口"""

import hashlib
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    from scripts.news_archive import archive_items
except ModuleNotFoundError:
    from news_archive import archive_items

try:
    import feedparser
except ImportError:
    feedparser = None

try:
    import requests
except ImportError:
    requests = None

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")

# 滚动保留最近 30 天的新闻，防止 news.json 与仓库体积无限膨胀
NEWS_RETENTION_DAYS = 30
NEWS_MAX_ITEMS = 600
NEWS_MIN_FALLBACK = 30

FETCH_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept": "application/rss+xml, application/xml, application/atom+xml, text/xml;q=0.9, */*;q=0.8",
}

# 经实测稳定的高信噪比中英文 AI RSS 源（替换已失效/封禁的机器之心、新智元、36氪、LINUX DO、hnrss）
RSS_SOURCES = [
    # 中文高信噪比 AI / 科技源
    {"name": "量子位", "url": "https://www.qbitai.com/feed", "lang": "zh", "priority": 1, "ai_only": True},
    {"name": "爱范儿", "url": "https://www.ifanr.com/feed", "lang": "zh", "priority": 1, "ai_only": False},
    {"name": "雷锋网", "url": "https://www.leiphone.com/feed", "lang": "zh", "priority": 1, "ai_only": False},
    {"name": "开源中国", "url": "https://www.oschina.net/news/rss", "lang": "zh", "priority": 2, "ai_only": False},
    {"name": "InfoQ AI", "url": "https://www.infoq.cn/feed", "lang": "zh", "priority": 2, "ai_only": False},
    {"name": "IT之家", "url": "https://www.ithome.com/rss/", "lang": "zh", "priority": 3, "ai_only": False},
    {"name": "少数派", "url": "https://sspai.com/feed", "lang": "zh", "priority": 3, "ai_only": False},

    # 官方 AI 实验室与研究博客 (Priority 1)
    {"name": "OpenAI News", "url": "https://openai.com/news/rss.xml", "lang": "en", "priority": 1, "ai_only": True},
    {"name": "DeepMind Blog", "url": "https://deepmind.google/blog/rss.xml", "lang": "en", "priority": 1, "ai_only": True},
    {"name": "HuggingFace Blog", "url": "https://huggingface.co/blog/feed.xml", "lang": "en", "priority": 1, "ai_only": True},
    {"name": "Google AI Blog", "url": "https://blog.google/technology/ai/rss/", "lang": "en", "priority": 1, "ai_only": True},
    {"name": "NVIDIA Blog", "url": "https://blogs.nvidia.com/feed/", "lang": "en", "priority": 2, "ai_only": False},

    # 国际主流 AI 科技媒体 (Priority 1-2)
    {"name": "TechCrunch AI", "url": "https://techcrunch.com/category/artificial-intelligence/feed/", "lang": "en", "priority": 1, "ai_only": True},
    {"name": "The Verge AI", "url": "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml", "lang": "en", "priority": 1, "ai_only": True},
    {"name": "VentureBeat AI", "url": "https://venturebeat.com/category/ai/feed/", "lang": "en", "priority": 1, "ai_only": True},
    {"name": "The Decoder", "url": "https://the-decoder.com/feed/", "lang": "en", "priority": 1, "ai_only": True},
    {"name": "MIT Tech Review", "url": "https://www.technologyreview.com/feed/", "lang": "en", "priority": 2, "ai_only": False},
    {"name": "Ars Technica AI", "url": "https://feeds.arstechnica.com/arstechnica/technology-lab", "lang": "en", "priority": 2, "ai_only": False},
    {"name": "Simon Willison", "url": "https://simonwillison.net/atom/everything/", "lang": "en", "priority": 2, "ai_only": False},
]

# 非 AI 关键词黑名单（过滤明显无关的生活、游戏促销、股市行情、纯营销广告等）
NON_AI_KEYWORDS = [
    "护发", "美妆", "护肤", "彩妆", "美容", "美甲", "美发",
    "汽车大灯", "车灯", "轮胎", "发动机", "变速箱",
    "美食", "菜谱", "烹饪", "餐厅", "外卖",
    "旅游", "酒店", "机票", "签证", "景点",
    "游戏攻略", "游戏评测", "手游", "网游", "电竞", "喜加一", "Epic 喜加一", "Steam 史低",
    "健康养生", "药品", "保健品", "中医",
    "房产", "装修", "家具", "家电",
    "股票", "基金", "理财", "保险",
    "体育", "足球", "篮球", "网球", "奥运",
    "娱乐", "明星", "八卦", "综艺", "电影票房",
    "时尚", "服装", "穿搭", "潮流",
    "感染", "肠胃", "胃肠", "蛋白质", "肿瘤", "癌症", "细胞治疗", "疫苗",
    "流感病毒", "室内空气", "昆虫的生活", "约会", "Tinder", "Airbnb", "诗歌相机", "Poetry Camera",
    "鞋公司", "Allbirds", "OkCupid",
    # 财经/纯股价新闻
    "A股", "B股", "港股", "美股", "股市", "涨跌", "涨幅", "跌幅",
    "沪指", "深成指", "创业板指", "三大指数", "集体收涨", "集体收跌",
    "中国移动", "中国联通", "中国电信", "工商银行", "建设银行",
    "兖矿能源", "岳阳兴长", "英维克", "寒武纪", "翠微股份",
    # 纯汽车营销
    "理想汽车", "蔚来", "小鹏", "比亚迪", "华为汽车",
    "问界", "极氪", "岚图", "零跑", "哪吒",
    # 纯会务推广
    "早鸟票", "大会报名", "立即报名",
]

AI_KEYWORDS_ZH = [
    "人工智能", "大模型", "语言模型", "多模态", "推理模型", "开源模型", "基座模型",
    "深度学习", "机器学习", "神经网络", "自然语言", "计算机视觉",
    "生成式", "智能体", "扩散模型", "文生图", "文生视频", "语音合成", "语音识别",
    "通义", "千问", "文心", "豆包", "可灵", "智谱", "百川", "零一万物", "阶跃星辰", "混元",
    "具身智能", "人形机器人", "自动驾驶", "算力", "英伟达", "AI芯片", "芯片出口",
    "AI编程", "AI工具", "AI助手", "AI应用", "AI搜索", "AI视频", "AI绘画",
    "微软 AI", "百度 AI", "阿里 AI", "腾讯 AI", "字节 AI", "华为 AI", "科大讯飞", "商汤",
]

# 英文关键词分两类：短缩写必须按词边界匹配，避免 "AI" 误命中 "air"/"daily"/"email"/"train"
AI_ASCII_BOUNDARY_KEYWORDS = [
    "AI", "LLM", "LLMs", "GPT", "AIGC", "AGI", "NLP", "GPU", "GPUs", "TPU",
    "TTS", "ASR", "RLHF", "RAG", "MCP", "DiT", "MoE", "LoRA", "vLLM", "GGUF",
    "Grok", "Kimi", "Qwen", "GLM", "MiMo", "Sora", "Kling", "Flux", "LFM", "Lyria",
]

AI_KEYWORDS_EN = [
    "artificial intelligence", "machine learning", "deep learning", "neural network",
    "large language model", "foundation model", "reasoning model", "multimodal",
    "ChatGPT", "Claude", "Gemini", "Llama", "DeepSeek", "MiniMax", "Mistral",
    "OpenAI", "Anthropic", "DeepMind", "Google AI", "Meta AI", "Microsoft AI", "Hugging Face", "HuggingFace",
    "NVIDIA", "Transformer", "diffusion model", "generative AI", "AI agent", "coding agent",
    "Claude Code", "Cursor", "Windsurf", "GitHub Copilot", "Codex", "Ollama", "OpenClaw",
    "Stable Diffusion", "Midjourney", "DALL-E", "Runway", "Seedance", "Whisper", "Nano Banana",
    "fine-tuning", "inference", "context window", "benchmark", "open-weight", "open weights",
]

_BOUNDARY_REGEX = re.compile(
    r"(?<![A-Za-z0-9])(?:" + "|".join(re.escape(k) for k in AI_ASCII_BOUNDARY_KEYWORDS) + r")(?![A-Za-z0-9])",
    re.IGNORECASE,
)


def _matches_ai_keywords(text: str) -> bool:
    if not text:
        return False
    if _BOUNDARY_REGEX.search(text):
        return True
    upper = text.upper()
    for kw in AI_KEYWORDS_ZH:
        if kw.upper() in upper:
            return True
    for kw in AI_KEYWORDS_EN:
        if kw.upper() in upper:
            return True
    return False


def is_ai_related(title, summary, source_config):
    """检查新闻是否与 AI 相关（短英文缩写使用词边界，避免 'air'/'daily' 误判）。"""
    title_str = str(title or "")
    summary_str = str(summary or "")
    combined = f"{title_str} {summary_str}"
    upper = combined.upper()

    # 1. 黑名单优先，任何来源都先过滤明显无关内容
    for keyword in NON_AI_KEYWORDS:
        if keyword.upper() in upper:
            return False

    # 2. 官方 AI 实验室博客默认高度相关，但仍排除完全不沾边的生活文
    official_ai_sources = {"OpenAI News", "DeepMind Blog", "HuggingFace Blog"}
    if source_config.get("name") in official_ai_sources:
        return True

    # 3. AI 专用源：标题或摘要命中精确 AI 关键词即可
    if source_config.get("ai_only", False):
        return _matches_ai_keywords(combined)

    # 4. 综合科技源：要求标题命中或摘要多处命中，减少无关杂讯
    if _matches_ai_keywords(title_str):
        return True
    return len(_BOUNDARY_REGEX.findall(summary_str)) >= 2 or any(
        kw.upper() in summary_str.upper() for kw in AI_KEYWORDS_ZH + AI_KEYWORDS_EN
    )


def strip_html(text):
    """去除 HTML 标签及媒体尾部关注引流文案，保留纯文本"""
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", "", text)
    text = re.sub(r"#欢迎关注.*$", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    text = text.replace("&quot;", '"').replace("&#39;", "'").replace("&nbsp;", " ")
    return text[:320]


def parse_news_datetime(value):
    """尽量把新闻中的 published / collected_at 解析为 UTC aware datetime。"""
    if not value:
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value, tz=timezone.utc)
        except Exception:
            return None
    text = str(value).strip()
    if not text:
        return None
    if text.isdigit():
        try:
            return datetime.fromtimestamp(int(text), tz=timezone.utc)
        except Exception:
            return None
    normalized = text.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text[:len(fmt)], fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def strip_fake_rewrite(item):
    """还原旧版模板洗稿留下的夸张前缀（重磅！/突发：/据悉，等）。"""
    if item.get("rewritten"):
        if item.get("title_original"):
            item["title"] = item["title_original"]
        if item.get("summary_original"):
            item["summary"] = item["summary_original"]
        for key in ("rewritten", "rewritten_at", "title_original", "summary_original"):
            item.pop(key, None)
    return item


def prune_old_news(
    items,
    retention_days=NEWS_RETENTION_DAYS,
    max_items=NEWS_MAX_ITEMS,
    min_fallback=NEWS_MIN_FALLBACK,
    now=None,
    *,
    archive_dropped=False,
    archive_dir=None,
):
    """按时间窗口裁剪旧新闻，保留最近 retention_days 天，同时防止源故障时页面变空。

    当 archive_dropped=True 或显式传入 archive_dir 时，先将待淘汰条目归档至月度 JSONL
    （data/news_archive/<YYYY-MM>.jsonl），确保旧 URL 永不 404。
    """
    now_utc = now or datetime.now(timezone.utc)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    cutoff = now_utc - timedelta(days=retention_days)

    cleaned = [strip_fake_rewrite(dict(item)) for item in items]
    cleaned.sort(key=lambda x: str(x.get("published") or x.get("collected_at") or ""), reverse=True)

    kept = []
    for item in cleaned:
        dt = parse_news_datetime(item.get("published")) or parse_news_datetime(item.get("collected_at"))
        if dt is None or dt >= cutoff:
            kept.append(item)

    if len(kept) < min_fallback:
        seen = {x.get("id") for x in kept}
        for item in cleaned:
            if item.get("id") not in seen:
                kept.append(item)
                seen.add(item.get("id"))
            if len(kept) >= min_fallback:
                break

    if max_items and len(kept) > max_items:
        kept = kept[:max_items]

    if archive_dropped or archive_dir is not None:
        kept_ids = {x.get("id") for x in kept if x.get("id")}
        dropped = [item for item in cleaned if item.get("id") and item.get("id") not in kept_ids]
        if dropped:
            archived_count = archive_items(dropped, archive_dir=archive_dir)
            if archived_count > 0:
                print(f"  📦 永久归档 {archived_count} 条退出滚动窗口的历史新闻")

    return kept


def fetch_feed(url, timeout=15):
    """使用浏览器 UA + 明确超时拉取 RSS，避免反爬拦截或单源挂死。"""
    global feedparser, requests
    if feedparser is None:
        import feedparser as _feedparser
        feedparser = _feedparser
    if requests is None:
        import requests as _requests
        requests = _requests

    resp = requests.get(url, headers=FETCH_HEADERS, timeout=timeout, allow_redirects=True)
    resp.raise_for_status()
    return feedparser.parse(resp.content)


def collect_rss_news():
    all_news = []
    filtered_count = 0
    active_sources = 0
    now_utc = datetime.now(timezone.utc)
    ingest_cutoff = now_utc - timedelta(days=NEWS_RETENTION_DAYS)

    for source in RSS_SOURCES:
        try:
            feed = fetch_feed(source["url"])
            count = 0
            for entry in feed.entries[:30]:
                published = None
                if hasattr(entry, "published_parsed") and entry.published_parsed:
                    published = datetime(*entry.published_parsed[:6], tzinfo=timezone.utc)
                elif hasattr(entry, "updated_parsed") and entry.updated_parsed:
                    published = datetime(*entry.updated_parsed[:6], tzinfo=timezone.utc)

                if published and published < ingest_cutoff:
                    continue

                title = strip_html(entry.get("title", ""))
                link = (entry.get("link") or "").strip()
                if not title or not link:
                    continue

                summary = strip_html(entry.get("summary", "") or entry.get("description", ""))

                if not is_ai_related(title, summary, source):
                    filtered_count += 1
                    continue

                news_id = hashlib.md5(link.encode("utf-8")).hexdigest()[:12]
                item = {
                    "id": news_id,
                    "title": title,
                    "url": link,
                    "source": source["name"],
                    "lang": source["lang"],
                    "priority": source["priority"],
                    "published": published.replace(tzinfo=None).isoformat() if published else datetime.now().isoformat(),
                    "summary": summary,
                    "collected_at": datetime.now().isoformat(),
                }
                if source["lang"] == "zh":
                    item["title_zh"] = title
                    if summary:
                        item["ai_summary"] = summary[:120]
                all_news.append(item)
                count += 1
            if count > 0:
                active_sources += 1
            print(f"  ✓ {source['name']}: {count} 条 AI 新闻")
        except Exception as e:
            print(f"  ⚠️ {source['name']} 失败: {e}")

    if filtered_count > 0:
        print(f"  🔍 过滤掉 {filtered_count} 条非 AI 相关新闻")

    existing = []
    news_path = os.path.join(DATA_DIR, "news.json")
    if os.path.exists(news_path):
        with open(news_path, "r", encoding="utf-8") as f:
            existing = json.load(f)

    existing_ids = {n["id"] for n in existing if n.get("id")}
    new_items = [n for n in all_news if n["id"] not in existing_ids]

    combined = []
    seen_ids = set()
    source_map = {s["name"]: s for s in RSS_SOURCES}
    recleaned_count = 0

    for item in existing + new_items:
        item_id = item.get("id")
        if not item_id or item_id in seen_ids:
            continue
        title = strip_html(item.get("title", ""))
        summary = strip_html(item.get("summary", ""))
        source_conf = source_map.get(item.get("source"), {"name": item.get("source", ""), "ai_only": False})
        if not is_ai_related(title, summary, source_conf):
            recleaned_count += 1
            continue
        item["title"] = title
        item["summary"] = summary
        if (item.get("lang") or "").lower() == "zh":
            if not item.get("title_zh"):
                item["title_zh"] = title
            if not item.get("ai_summary") and summary:
                item["ai_summary"] = summary[:120]
        combined.append(item)
        seen_ids.add(item_id)

    combined.sort(key=lambda x: str(x.get("published") or ""), reverse=True)

    before_prune = len(combined)
    combined = prune_old_news(
        combined,
        archive_dropped=True,
        archive_dir=Path(DATA_DIR) / "news_archive",
    )
    pruned_count = before_prune - len(combined)
    if pruned_count > 0:
        print(f"  ✂️ 滚动清理 {pruned_count} 条超过 {NEWS_RETENTION_DAYS} 天的旧新闻")

    if recleaned_count > 0:
        print(f"  🧹 依据精确过滤规则清理 {recleaned_count} 条非 AI 噪音新闻")

    with open(news_path, "w", encoding="utf-8") as f:
        json.dump(combined, f, ensure_ascii=False, indent=2)

    return f"{len(new_items)} 条新新闻，活跃源 {active_sources}/{len(RSS_SOURCES)} (总计 {len(combined)})"


if __name__ == "__main__":
    print(collect_rss_news())
