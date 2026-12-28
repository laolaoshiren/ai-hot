#!/usr/bin/env python3
"""
AI热榜 - 主聚合器 v4.1
每日自动运行一次：全自动采集、动态精选、动量评分、AI 增强、GEO/SEO 生成与质量校验。
"""

from __future__ import annotations

import argparse
import shutil
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from common import (  # noqa: E402
    DATA_DIR as DEFAULT_DATA_DIR,
    SITE_DATA_DIR as DEFAULT_SITE_DATA_DIR,
    SH_TZ,
    configure_utf8_stdout,
    save_json,
    sh_now,
    sh_now_str,
)
from news_rss import collect_rss_news  # noqa: E402
from news_api import collect_api_news  # noqa: E402
from news_interleave import interleave_news  # noqa: E402
from github_discover import discover_github_projects  # noqa: E402
from github_trending import track_github_trending  # noqa: E402
from huggingface_discover import discover_hf_models  # noqa: E402
from refine_models import refine_models  # noqa: E402
from generate_curated_models import generate_curated_models  # noqa: E402
from generate_rising import generate_rising  # noqa: E402
from keyword_collector import collect_keywords  # noqa: E402
from agent_discover import discover_agents, rescore_agents  # noqa: E402
from github_metrics import refresh_all_github_metrics  # noqa: E402
from trending_scorer import compute_trending  # noqa: E402
from daily_spotlight import select_daily_spotlight  # noqa: E402
from link_checker import quick_check  # noqa: E402
from ai_enhance import summarize_news, generate_daily_briefing, score_tools  # noqa: E402
from generate_sitemap import generate_sitemap  # noqa: E402
from generate_search_index import generate_search_index  # noqa: E402
from generate_tool_pages import generate_tool_pages  # noqa: E402
from generate_news_pages import generate_news_pages  # noqa: E402
from news_content_extract import extract_news_content  # noqa: E402
from news_article_enhance import enhance_news  # noqa: E402
from openrouter_providers import update_providers  # noqa: E402
from enrich_hot_data import enrich_hot_data  # noqa: E402
from update_readme_links import update_readme_links  # noqa: E402

try:
    from generate_llms_txt import generate_llms_txt  # noqa: E402
except ImportError:
    generate_llms_txt = None

DATA_DIR = str(DEFAULT_DATA_DIR)
SITE_DATA_DIR = str(DEFAULT_SITE_DATA_DIR)


@dataclass(frozen=True)
class PipelineStep:
    label: str
    func: Callable[[], str]
    network: bool = False
    critical: bool = False
    offline_func: Callable[[], str] | None = None


def update_providers_offline() -> str:
    """离线模式基于本地 data/openrouter_models_snapshot.json 重算提供商实力分。"""
    return update_providers(skip_network=True)


def run_generate_llms_txt() -> str:
    """生成 GEO llms.txt / llms-full.txt / api/summary.json（模块缺失时优雅跳过）。"""
    if generate_llms_txt is None:
        return "跳过（generate_llms_txt 模块待合入）"
    return generate_llms_txt()


def sync_to_site() -> str:
    """仅同步顶层 data/*.json 到 Hugo site/data/，避免把 news_archive/ 复制进 site/data/。"""
    src_dir = Path(DATA_DIR)
    dst_dir = Path(SITE_DATA_DIR)
    dst_dir.mkdir(parents=True, exist_ok=True)

    count = 0
    for src in sorted(src_dir.glob("*.json")):
        if src.is_file():
            shutil.copy2(src, dst_dir / src.name)
            count += 1

    return f"同步 {count} 个 JSON 文件到 site/data/"


def write_meta(
    timestamp: str,
    results: dict[str, str],
    *,
    timings: dict[str, float] | None = None,
    duration_seconds: float | None = None,
) -> Path:
    meta: dict[str, object] = {
        "last_update": timestamp,
        "version": "4.1",
        "results": results,
    }
    if duration_seconds is not None:
        meta["duration_seconds"] = round(duration_seconds, 2)
    if timings:
        meta["timings"] = {k: round(v, 2) for k, v in timings.items()}

    meta_path = Path(DATA_DIR) / "meta.json"
    save_json(meta_path, meta)

    dst_dir = Path(SITE_DATA_DIR)
    dst_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(meta_path, dst_dir / "meta.json")
    return meta_path


def build_pipeline() -> list[tuple[str, str, list[PipelineStep]]]:
    """返回四阶段流水线定义：(phase_key, phase_title, steps)。"""
    return [
        (
            "collect",
            "📡 Phase 1: 数据采集",
            [
                PipelineStep("📰 RSS新闻", collect_rss_news, network=True),
                PipelineStep("📰 API新闻", collect_api_news, network=True),
                PipelineStep("🔀 新闻穿插", interleave_news),
                PipelineStep("🔍 GitHub项目", discover_github_projects, network=True),
                PipelineStep("📈 GitHub热度", track_github_trending),
                PipelineStep("🤗 HF模型", discover_hf_models, network=True),
                PipelineStep("🔑 关键词", collect_keywords, network=True),
                PipelineStep("🤖 Agent发现", discover_agents, network=True),
                PipelineStep("📊 GitHub动量同步", refresh_all_github_metrics, network=True),
            ],
        ),
        (
            "process",
            "⚙️ Phase 2: 数据处理",
            [
                PipelineStep("🧹 模型精简", refine_models),
                PipelineStep("🏆 模型精选榜", generate_curated_models, network=True),
                PipelineStep("📈 热度飙升", generate_rising),
                PipelineStep(
                    "🏢 提供商更新",
                    update_providers,
                    network=True,
                    offline_func=update_providers_offline,
                ),
                PipelineStep("🔗 链接检查", quick_check, network=True),
                PipelineStep("🤖 Agent动量排序", rescore_agents),
                PipelineStep("⭐ 工具评分", score_tools),
                PipelineStep("⭐ 每日精选", select_daily_spotlight),
            ],
        ),
        (
            "ai",
            "🤖 Phase 3: AI 增强",
            [
                PipelineStep("📝 新闻摘要", summarize_news, network=True),
                PipelineStep("📄 正文抽取", extract_news_content, network=True),
                PipelineStep("✍️ 新闻文章增强", enhance_news, network=True),
                PipelineStep("📰 每日快报", generate_daily_briefing),
            ],
        ),
        (
            "deploy",
            "🚀 Phase 4: 同步部署",
            [
                PipelineStep("🔥 今日热点", compute_trending, critical=True),
                PipelineStep("🔗 热点新闻站内化", enrich_hot_data, critical=True),
                PipelineStep("🧱 生成工具静态页", generate_tool_pages, critical=True),
                PipelineStep("📰 生成新闻静态页", generate_news_pages, critical=True),
                PipelineStep("📦 同步数据", sync_to_site, critical=True),
                PipelineStep("🔎 生成搜索索引", generate_search_index, critical=True),
                PipelineStep("🗺️ 生成Sitemap", generate_sitemap, critical=True),
                PipelineStep("🤖 生成LLMs.txt", run_generate_llms_txt, critical=True),
                PipelineStep("📘 更新README", update_readme_links, critical=True),
            ],
        ),
    ]


def run_pipeline(
    *,
    skip_network: bool = False,
    phases: set[str] | None = None,
) -> tuple[dict[str, str], dict[str, float], list[str], float]:
    """执行聚合流水线，返回 (results, timings, critical_failures, total_seconds)。"""
    start_all = time.perf_counter()
    results: dict[str, str] = {}
    timings: dict[str, float] = {}
    critical_failures: list[str] = []

    for phase_key, phase_title, steps in build_pipeline():
        if phases and phase_key not in phases:
            continue

        print(f"\n{phase_title}")
        phase_start = time.perf_counter()
        phase_ok = 0
        phase_skip = 0
        phase_fail = 0

        for step in steps:
            if skip_network and step.network and step.offline_func is None:
                results[step.label] = "⏭️ 跳过（--skip-network）"
                timings[step.label] = 0.0
                phase_skip += 1
                print(f"  {step.label}... ⏭️ 跳过（--skip-network）")
                continue

            # 在最终同步 LLMs.txt 与 README 前先落盘一次 meta.json，
            # 确保两者的日期与统计数字立即可见最新时间戳。
            if step.label == "🤖 生成LLMs.txt":
                write_meta(
                    sh_now_str(),
                    results,
                    timings=timings,
                    duration_seconds=time.perf_counter() - start_all,
                )

            step_func = step.offline_func if (skip_network and step.network and step.offline_func is not None) else step.func
            step_start = time.perf_counter()
            print(f"  {step.label}...")
            try:
                outcome = step_func()
                elapsed = time.perf_counter() - step_start
                results[step.label] = f"✅ {outcome}"
                timings[step.label] = elapsed
                phase_ok += 1
                print(f"    → {outcome} ({elapsed:.2f}s)")
            except Exception as exc:
                elapsed = time.perf_counter() - step_start
                results[step.label] = f"❌ {exc}"
                timings[step.label] = elapsed
                phase_fail += 1
                print(f"    → ❌ {exc} ({elapsed:.2f}s)")
                if step.critical:
                    critical_failures.append(f"{step.label}: {exc}")

        phase_elapsed = time.perf_counter() - phase_start
        print(
            f"  ── {phase_title} 小计: {phase_ok} 成功 / {phase_fail} 失败"
            + (f" / {phase_skip} 跳过" if phase_skip else "")
            + f" ({phase_elapsed:.2f}s)"
        )

    total_seconds = time.perf_counter() - start_all
    return results, timings, critical_failures, total_seconds


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="AI热榜数据聚合主流程")
    parser.add_argument(
        "--skip-network",
        action="store_true",
        help="跳过所有外部网络采集/请求步骤（仅运行本地处理与产物生成）",
    )
    parser.add_argument(
        "--phase",
        action="append",
        choices=("collect", "process", "ai", "deploy"),
        help="只执行指定阶段，可重复传入",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    configure_utf8_stdout()
    args = parse_args(argv)
    start_ts = sh_now_str()
    mode_tag = " [offline/--skip-network]" if args.skip_network else ""
    print(f"🚀 AI热榜数据采集 v4.1{mode_tag} - {start_ts}")
    print("=" * 60)

    selected_phases = set(args.phase) if args.phase else None
    results, timings, critical_failures, total_seconds = run_pipeline(
        skip_network=args.skip_network,
        phases=selected_phases,
    )

    print("\n" + "=" * 60)
    success = sum(1 for v in results.values() if v.startswith("✅"))
    skipped = sum(1 for v in results.values() if v.startswith("⏭️"))
    failed = sum(1 for v in results.values() if v.startswith("❌"))
    print(
        f"📊 总结: {success} 成功 / {failed} 失败"
        + (f" / {skipped} 跳过" if skipped else "")
        + f" / {len(results)} 总计 · 耗时 {total_seconds:.2f}s"
    )

    finish_ts = sh_now_str()
    write_meta(finish_ts, results, timings=timings, duration_seconds=total_seconds)

    if critical_failures:
        print("❌ 关键构建步骤失败：")
        for item in critical_failures:
            print(f"  - {item}")
        return 1

    print(f"\n✅ 采集流程结束 - {finish_ts}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
