#!/usr/bin/env python3
"""
AI热榜 - 主聚合器 v4.0
每6小时运行一次：全自动采集、动态精选、AI 增强、GEO/SEO 生成与质量校验
"""

import json
import os
import shutil
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(__file__))

from news_rss import collect_rss_news
from news_api import collect_api_news
from news_interleave import interleave_news
from github_discover import discover_github_projects
from github_trending import track_github_trending
from huggingface_discover import discover_hf_models
from refine_models import refine_models
from generate_curated_models import generate_curated_models
from generate_rising import generate_rising
from keyword_collector import collect_keywords
from agent_discover import discover_agents
from trending_scorer import compute_trending
from daily_spotlight import select_daily_spotlight
from link_checker import quick_check
from ai_enhance import summarize_news, generate_daily_briefing, score_tools
from generate_sitemap import generate_sitemap
from generate_search_index import generate_search_index
from generate_tool_pages import generate_tool_pages
from generate_news_pages import generate_news_pages
from news_content_extract import extract_news_content
from news_article_enhance import enhance_news
from openrouter_providers import update_providers
from enrich_hot_data import enrich_hot_data
from update_readme_links import update_readme_links

try:
    from generate_llms_txt import generate_llms_txt
except ImportError:
    generate_llms_txt = None

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
SITE_DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "site", "data")
SH_TZ = timezone(timedelta(hours=8))


def sh_now():
    return datetime.now(SH_TZ)


def run_generate_llms_txt():
    """生成 GEO llms.txt / llms-full.txt / api/summary.json（模块未合入前优雅跳过）。"""
    if generate_llms_txt is None:
        return "跳过（generate_llms_txt 模块待合入）"
    return generate_llms_txt()


def sync_to_site():
    """同步数据到 Hugo site/data 目录"""
    if not os.path.exists(SITE_DATA_DIR):
        os.makedirs(SITE_DATA_DIR)

    count = 0
    for filename in os.listdir(DATA_DIR):
        if filename.endswith(".json"):
            src = os.path.join(DATA_DIR, filename)
            dst = os.path.join(SITE_DATA_DIR, filename)
            shutil.copy2(src, dst)
            count += 1

    return f"同步 {count} 个文件到 site/data/"


def write_meta(now, results):
    meta = {
        "last_update": now,
        "version": "4.0",
        "results": results,
    }
    meta_path = os.path.join(DATA_DIR, "meta.json")
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    if not os.path.exists(SITE_DATA_DIR):
        os.makedirs(SITE_DATA_DIR)
    shutil.copy2(meta_path, os.path.join(SITE_DATA_DIR, "meta.json"))


def main():
    now = sh_now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"🚀 AI热榜数据采集 v4.0 - {now}")
    print("=" * 50)

    # Phase 1: 数据采集
    print("\n📡 Phase 1: 数据采集")
    steps_collect = [
        ("📰 RSS新闻", collect_rss_news),
        ("📰 API新闻", collect_api_news),
        ("🔀 新闻穿插", interleave_news),
        ("🔍 GitHub项目", discover_github_projects),
        ("📈 GitHub热度", track_github_trending),
        ("🤗 HF模型", discover_hf_models),
        ("🔑 关键词", collect_keywords),
        ("🤖 Agent发现", discover_agents),
    ]

    # Phase 2: 数据处理
    print("\n⚙️ Phase 2: 数据处理")
    steps_process = [
        ("🧹 模型精简", refine_models),
        ("🏆 模型精选榜", generate_curated_models),
        ("📈 热度飙升", generate_rising),
        ("🏢 提供商更新", update_providers),
        ("🔗 链接检查", quick_check),
        ("⭐ 工具评分", score_tools),
        ("⭐ 每日精选", select_daily_spotlight),
    ]

    # Phase 3: AI 增强（已移除模板式标题洗稿）
    print("\n🤖 Phase 3: AI 增强")
    steps_ai = [
        ("📝 新闻摘要", summarize_news),
        ("📄 正文抽取", extract_news_content),
        ("✍️ 新闻文章增强", enhance_news),
        ("📰 每日快报", generate_daily_briefing),
    ]

    # Phase 4: 同步部署
    print("\n🚀 Phase 4: 同步部署")
    steps_deploy = [
        ("🔥 今日热点", compute_trending),
        ("🔗 热点新闻站内化", enrich_hot_data),
        ("🧱 生成工具静态页", generate_tool_pages),
        ("📰 生成新闻静态页", generate_news_pages),
        ("📦 同步数据", sync_to_site),
        ("🔎 生成搜索索引", generate_search_index),
        ("🗺️ 生成Sitemap", generate_sitemap),
        ("🤖 生成LLMs.txt", run_generate_llms_txt),
        ("📘 更新README", update_readme_links),
    ]

    all_steps = [
        ("📡 数据采集", steps_collect),
        ("⚙️ 数据处理", steps_process),
        ("🤖 AI 增强", steps_ai),
        ("🚀 同步部署", steps_deploy),
    ]

    results = {}
    for phase_name, phase_steps in all_steps:
        for name, func in phase_steps:
            try:
                print(f"  {name}...")
                result = func()
                results[name] = f"✅ {result}"
                print(f"    → {result}")
            except Exception as e:
                results[name] = f"❌ {e}"
                print(f"    → ❌ {e}")

    # 汇总
    print("\n" + "=" * 50)
    success = sum(1 for v in results.values() if v.startswith("✅"))
    fail = sum(1 for v in results.values() if v.startswith("❌"))
    print(f"📊 结果: {success} 成功 / {fail} 失败 / {len(results)} 总计")

    # 写入元数据（同时同步到 site/data，确保首页更新时间立即可见）
    finish_time = sh_now().strftime('%Y-%m-%d %H:%M:%S')
    write_meta(finish_time, results)

    # README 与 llms.txt 依赖 meta.last_update，必须在最终 meta 写入后再刷新一次，
    # 否则质量门禁会看到 README 仍停留在上一轮日期。
    for label, fn in (("🤖 生成LLMs.txt", run_generate_llms_txt), ("📘 更新README", update_readme_links)):
        try:
            result = fn()
            results[label] = f"✅ {result}"
            print(f"  {label}（最终同步）...\n    → {result}")
        except Exception as e:
            results[label] = f"❌ {e}"
            print(f"  {label}（最终同步）...\n    → ❌ {e}")

    write_meta(finish_time, results)

    print(f"\n✅ 采集流程结束 - {finish_time}")


if __name__ == "__main__":
    main()
