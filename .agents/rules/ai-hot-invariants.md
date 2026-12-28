---
trigger: always_on
description: Non-negotiable engineering invariants for laolaoshiren/ai-hot covering zero-maintenance models, zero-404 archive and redirects, page weight limits, affiliate URL protection, and UTF-8 stdlib hygiene.
---

# AI-Hot Engineering Invariants

Follow these hard rules whenever editing code, templates, data, or workflows in this repository:

## 1. Zero-Maintenance & Dynamic Selection
- Never hardcode specific model versions (e.g., pinned release numbers) in `scripts/generate_curated_models.py`, `scripts/trending_scorer.py`, `scripts/quality_gate.py`, or templates. Always match by provider/model family patterns and freshness signals.
- Never hardcode calendar year cutoffs (e.g., `year >= 2026`); compute relative to `sh_now().year`.
- Never reintroduce template-based title/summary rewriting (`news_rewrite` / fake clickbait prefixes).

## 2. Zero-404 Permanent URLs & Compact Archive
- Every news item pruned from `data/news.json` MUST first be persisted into `data/news_archive/<YYYY-MM>.jsonl` via `scripts/news_archive.py`.
- Archived JSONL lines must remain compact (no `content_text`, `content_excerpt`, `content_zh`, or `extract_error` keys), deterministically sorted by `id`, deduplicated across all shards, and never mutate unchanged historical months.
- Never remove a tool from `data/tools.json` without registering its slug in `data/tools_redirects.json` (`action: "alias"` for renames, `action: "redirect"` for retired tools) so `/tools/<slug>/` never returns HTTP 404.
- Every English-source news page (active or archived) must render a readable Chinese body/fallback so `scripts/quality_gate.py`'s `check_english_news_bodies` passes.

## 3. Page Weight & Git Repository Hygiene
- Never inline large JSON payloads (`site.Data.{news,tools,models,agents} | jsonify`) into Hugo HTML templates. Keep search and comparison async via `site/static/search-index.json` and `site/static/tools-full.json`.
- Never commit `site/data/*.json` or generated `site/content/news/*.md` (only `site/content/news/_index.md` is tracked).
- In `deploy.yml`, copy only top-level `data/*.json` into `site/data/` (never copy `data/news_archive/` into Hugo's data dir) and never enable `force_orphan` on `gh-pages`.
- All built artifacts must pass `scripts/check_page_weight.py`.

## 4. Protected Partner Links, Icons & Secrets
- Preserve the 4 protected affiliate URLs in `data/providers.json` and `scripts/openrouter_providers.py`:
  - `xiaomi`: `platform.xiaomimimo.com?ref=A3JKSD`
  - `zenmux`: `zenmux.ai/invite/16U6FF`
  - `siliconflow`: `cloud.siliconflow.cn/i/Ngl1oB14`
  - `volcengine`: `volcengine.com/L/A3Cm9GB_3J4/`
- Never use `github.com/favicon`, `aihot.bt199.com/favicon`, or generic `openrouter.ai/favicon` (except for OpenRouter itself) as an item's `icon_url`.
- Always pass `scripts/sanitize_secrets.py --check` before committing or deploying.

## 5. Python Code Hygiene
- Always pass explicit `encoding="utf-8"` on every file read/write, and call `configure_utf8_stdout()` in CLI entry points.
- Reuse `scripts/common.py` for `ROOT`, `DATA_DIR`, `SH_TZ`, `load_json`, `save_json`, `zh_ratio`, `clean_line`, `fetch_text`, and `fetch_json`.
- Never use `os.system("pip install ...")`, bare `except:`, or `ZoneInfo("Asia/Shanghai")`.
- Keep all deploy-time, archive, and gate scripts stdlib-only so CI and local checks work without third-party installs.
