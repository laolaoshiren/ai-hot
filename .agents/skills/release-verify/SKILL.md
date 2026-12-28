---
name: release-verify
description: >-
  Run end-to-end local regeneration, unit tests, secret sanitization, quality gates,
  Hugo build, page-weight checks, zero-404 archive/redirect verification, and live
  GitHub Actions + GitHub Pages health checks for laolaoshiren/ai-hot. Use this skill
  when verifying changes before committing, merging, or after deploying to production.
---

# Release & Build Verification Runbook

Use this checklist to verify local builds before commit/merge and confirm live production health after push.

## Step 1: Git Hygiene Check

Verify no gitignored generated files are tracked or accidentally staged:

```powershell
git status -sb
git ls-files 'site/content/news/' 'site/data/'
```

Expected:
- `site/content/news/` lists **only** `site/content/news/_index.md`.
- `site/data/` lists **no** `.json` files (only `.gitkeep` if present).

## Step 2: Sync Data & Regenerate Derived Outputs

To test the local pipeline without network calls, run either the offline aggregator or the deploy-time generators:

```powershell
$env:PYTHONIOENCODING = 'utf-8'
New-Item -ItemType Directory -Force -Path site/data | Out-Null
Copy-Item data/*.json site/data/ -Force
uv run --python 3.11 python scripts/generate_news_pages.py
uv run --python 3.11 python scripts/generate_tool_pages.py
uv run --python 3.11 python scripts/generate_search_index.py
uv run --python 3.11 python scripts/generate_sitemap.py
uv run --python 3.11 python scripts/generate_llms_txt.py
uv run --python 3.11 python scripts/update_readme_links.py
```

(Optional full offline dry-run: `uv run --python 3.11 --with-requirements scripts/requirements.txt python scripts/aggregate.py --skip-network`.)

## Step 3: Run Test Suite, Secret Scan & Quality Gate

```powershell
$env:PYTHONIOENCODING = 'utf-8'
uv run --python 3.11 --with-requirements scripts/requirements.txt python -m unittest discover -s tests -p 'test_*.py'
uv run --python 3.11 python scripts/sanitize_secrets.py --check
uv run --python 3.11 python scripts/quality_gate.py
```

All three commands must exit `0`:
- Zero unittest failures.
- `OK: no secret-like strings found`.
- `✅ quality gate passed` (including `data/news_archive/` JSONL integrity, `data/tools_redirects.json` validation, and active+archived English news Chinese bodies).

## Step 4: Hugo Build, Page Weight & Zero-404 Spot-Check

```powershell
Push-Location site
hugo --minify
$hugoExit = $LASTEXITCODE
Pop-Location
if ($hugoExit -ne 0) { exit $hugoExit }
$env:PYTHONIOENCODING = 'utf-8'
uv run --python 3.11 python scripts/check_page_weight.py
```

Spot-check built zero-404 outputs in `site/public/`:
- Core pages exist: `index.html`, `news/index.html`, `tools/index.html`, `models/index.html`, `agents/index.html`, `providers/index.html`, `search/index.html`, `compare/index.html`.
- GEO/SEO outputs exist: `llms.txt`, `llms-full.txt`, `api/summary.json`, `sitemap.xml`, `robots.txt`, `search-index.json`, `tools-full.json`.
- Archived news & tool redirects exist: verify at least one historical archived `/news/<id>/index.html` renders valid Chinese HTML with archive badge, and retired/renamed `/tools/<slug>/index.html` pages exist (e.g., `/tools/codeium/index.html` redirects to `/tools/windsurf/`).

## Step 5: Post-Push CI & Live Site Verification

After pushing to `main`:

```powershell
gh run list --limit 5
gh run watch <run-id> --exit-status
```

Verify live endpoints return HTTP 200 with fresh content:
- `https://aihot.bt199.com/`
- `https://aihot.bt199.com/llms.txt`
- `https://aihot.bt199.com/api/summary.json`
- `https://aihot.bt199.com/sitemap.xml`
- `https://aihot.bt199.com/tools/codeium/` (redirect to `/tools/windsurf/`)
- One archived historical article URL `https://aihot.bt199.com/news/<archived-id>/`
