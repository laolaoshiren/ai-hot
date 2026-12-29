---
description: Project rules, architecture map, source-of-truth boundaries, tooling conventions, and mandatory verification gates for laolaoshiren/ai-hot.
---

# AI热榜 (`laolaoshiren/ai-hot`) — Workspace Guide

AI热榜 ([aihot.bt199.com](https://aihot.bt199.com/)) is a zero-maintenance, auto-updated Chinese AI radar built with **Python 3.11 + Hugo Extended + GitHub Actions + GitHub Pages**.

## Architecture Map

```text
data/                    # Single source of truth (JSON + data/news_archive/<YYYY-MM>.jsonl + tools_redirects.json)
scripts/                 # Aggregation, archive, page/GEO/SEO generators, quality & weight gates (shared helpers in scripts/common.py)
site/                    # Hugo static site (hugo.toml, layouts/, static/, content/tools/*.md; site/data/*.json & site/content/news/*.md are gitignored)
tests/                   # unittest regression & invariant test suite
.github/workflows/       # aggregate.yml (daily 08:23 UTC+8) & deploy.yml (dynamic build -> Hugo -> weight gate -> gh-pages)
.agents/                 # Native Antigravity rules (.agents/rules/) and operational skills (.agents/skills/)
docs/ARCHITECTURE.md     # Full system architecture reference
```

## Source of Truth (Never Hand-Edit Generated Outputs)

| Domain | Edit Here (Source of Truth) | Generated / Derived (Do NOT Hand-Edit) |
|---|---|---|
| AI Tools | `data/tools.json` | `site/content/tools/*.md`, `site/static/tools-full.json`, `site/data/tools.json` |
| Retired / Renamed Tools | `data/tools_redirects.json` | Hugo alias/stub files in `site/content/tools/` |
| Active & Archived News | `scripts/news_rss.py`, `scripts/news_api.py`, `scripts/news_archive.py` | `data/news.json`, `data/news_archive/*.jsonl`, `site/content/news/*.md` (gitignored) |
| Curated Models | `scripts/generate_curated_models.py` (dynamic family slots) | `data/models_curated.json` |
| API Providers | `data/providers.json`, `scripts/openrouter_providers.py` | `site/data/providers.json` |
| AI Agents | `data/agents.json`, `scripts/agent_discover.py` | `site/data/agents.json` |
| GEO / SEO / Search / README | `scripts/generate_{search_index,sitemap,llms_txt}.py`, `scripts/update_readme_links.py` | `site/static/search-index.json`, `site/static/llms*.txt`, `site/static/api/summary.json`, `site/static/sitemap*.xml`, dynamic sections of `README.md` |

## Runtime & Tooling Conventions

- **Windows PowerShell 5.1**: chain commands with `;` and check `$LASTEXITCODE` (never `&&` or `||`).
- **Python**: always set `$env:PYTHONIOENCODING = 'utf-8'` and use `uv run --python 3.11 --with-requirements scripts/requirements.txt python ...` (or `uv run --python 3.11 python ...` for stdlib-only scripts).
- **Shared stdlib utilities**: import `ROOT`, `DATA_DIR`, `SH_TZ`, `sh_now()`, `configure_utf8_stdout()`, `load_json()`, `save_json()`, `zh_ratio()`, `clean_line()`, `fetch_text()`, `fetch_json()` from `scripts/common.py`.
- **Timezone**: always use `SH_TZ = timezone(timedelta(hours=8))` — never `ZoneInfo("Asia/Shanghai")` (crashes on Windows without `tzdata`).
- **Dependencies**: never call `os.system("pip install ...")` at runtime; deploy/build/gate scripts should stay stdlib-only.
- **Offline dry-run**: run `python scripts/aggregate.py --skip-network` to test local processing and artifact generation without external network calls.

## Non-Negotiable Invariants

1. **Zero hardcoded model versions**: model selection (`generate_curated_models.py`) and checks (`quality_gate.py`) match dynamic model families, never pinned version strings.
2. **Zero-404 permanent URLs**:
   - Expired news items MUST be archived into monthly shards `data/news_archive/<YYYY-MM>.jsonl` before pruning from `data/news.json`; `generate_news_pages.py` emits `/news/<id>/` for both active and archived items.
   - Retired or renamed tools MUST be recorded in `data/tools_redirects.json` (`alias` or `redirect`) so `/tools/<slug>/` never returns 404.
3. **Zero Git bloat**: never commit `site/data/*.json` or generated `site/content/news/*.md` (only `site/content/news/_index.md` is tracked). Never use `force_orphan` in `deploy.yml`.
4. **Protected affiliate URLs**: never alter or drop the 4 partner URLs in `data/providers.json` / `scripts/openrouter_providers.py`:
   - `xiaomi`: `https://platform.xiaomimimo.com?ref=A3JKSD`
   - `zenmux`: `https://zenmux.ai/invite/16U6FF`
   - `siliconflow`: `https://cloud.siliconflow.cn/i/Ngl1oB14`
   - `volcengine`: `https://volcengine.com/L/A3Cm9GB_3J4/`
5. **No HTML bloat**: never inline `site.Data.{news,tools,models,agents} | jsonify` into templates; use async JSON (`search-index.json`, `tools-full.json`) and pass `scripts/check_page_weight.py`.
6. **Real brand icons**: every tool, model, agent, and provider must expose a valid `icon_url` (never `github.com/favicon` or `aihot.bt199.com/favicon`).
7. **Secret hygiene**: run `scripts/sanitize_secrets.py --check` before every commit/deploy.

## Mandatory Verification Commands

```powershell
$env:PYTHONIOENCODING = 'utf-8'
uv run --python 3.11 --with-requirements scripts/requirements.txt python -m unittest discover -s tests -p 'test_*.py'
uv run --python 3.11 python scripts/sanitize_secrets.py --check
uv run --python 3.11 python scripts/quality_gate.py
```

When touching Hugo templates, static assets, or page generators, also build and check page weights:

```powershell
uv run --python 3.11 python scripts/generate_news_pages.py
uv run --python 3.11 python scripts/generate_tool_pages.py
uv run --python 3.11 python scripts/generate_search_index.py
uv run --python 3.11 python scripts/generate_sitemap.py
uv run --python 3.11 python scripts/generate_llms_txt.py
Push-Location site; hugo --minify; Pop-Location
uv run --python 3.11 python scripts/check_page_weight.py
```

## Project Skills

- **`triage-submissions`** (`.agents/skills/triage-submissions/SKILL.md`): end-to-end runbook for reviewing community tool Issues/PRs, updating `data/tools.json`, regenerating outputs, and closing resolved items.
- **`release-verify`** (`.agents/skills/release-verify/SKILL.md`): full local + Hugo + page-weight + CI + live Pages release verification checklist.
