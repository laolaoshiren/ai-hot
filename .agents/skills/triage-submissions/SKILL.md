---
name: triage-submissions
description: >-
  Review, validate, accept, or reject community AI tool submission Issues and PRs for
  laolaoshiren/ai-hot, update data/tools.json, regenerate derived pages and indices,
  run verification gates, and close resolved GitHub Issues/PRs. Use this skill when the
  user asks to triage community submissions, process tool-request issues/PRs, or add
  submitted AI tools to the directory.
---

# Triage Community Tool Submissions

Follow this procedure when processing open GitHub Issues or Pull Requests proposing new AI tools for AI热榜.

## Step 1: Collect Open Submissions

List open Issues and PRs (requires authenticated `gh` CLI):

```powershell
gh issue list --state open --limit 50 --json number,title,author,labels,createdAt,body
gh pr list --state open --limit 50 --json number,title,author,headRefName,files,body
```

## Step 2: Screen & Verify Each Candidate

Evaluate every candidate against these acceptance criteria:

1. **Live & Accessible URL**: verify the homepage resolves over HTTPS (HTTP 200/3xx, not parked, dead, or auth-walled spam). Strip tracking/referral query parameters (`utm_*`, `ref=`, `aff=`, etc.) to keep the canonical homepage URL.
2. **Real AI Relevance & Quality**: accept genuine AI products, developer tools, or open-source AI projects with real utility. Reject link-farm/SEO spam, pure promo pages, non-AI products, or unmaintained broken clones.
3. **Deduplication**: check `data/tools.json` for matching `id`, normalized hostname, or product name. If already listed, note the existing `/tools/<id>/` URL and close politely as duplicate.
4. **Category Match**: choose an existing category from `$orderedCats` in `site/layouts/_default/list.html` (e.g., `编程`, `对话`, `Agent`, `绘画`, `视频`, `写作`, `搜索`, `办公`, `本地模型`, `推理引擎`, `语音`, `音乐`, `设计`, `数据分析`, `效率`, `翻译`, `会议`, `教育`, `金融`, `简历`, `营销`, `电商`, `客服`, `法律`, `健康`). If adding a new category, register its icon in `site/layouts/_default/list.html` too.

## Step 3: Add Accepted Tools to `data/tools.json`

Edit **only** `data/tools.json` (never hand-edit `site/content/tools/*.md`). Follow the schema:

- Required fields: `id` (lowercase kebab-case), `name`, `url` (clean canonical HTTPS), `description` (concise, neutral Chinese — no marketing hype), `category`, `pricing`, `icon_url`.
- Recommended fields: `free_quota`, `difficulty` (1–3), `tags` (`#tag`), `use_cases`, `pros` (list), `cons` (list), `best_for` (list), `alternatives` (list of existing tool `id`s).
- `icon_url` rules:
  - Official website: `https://www.google.com/s2/favicons?domain=<domain>&sz=64`
  - GitHub open-source repo: `https://github.com/<owner>.png?size=128`
  - Never use `github.com/favicon`, `aihot.bt199.com/favicon`, or `openrouter.ai/favicon`.
- If a submission renames or retires an existing tool, also add an `alias` or `redirect` entry in `data/tools_redirects.json` to preserve zero-404 URLs.

## Step 4: Regenerate Derived Artifacts

Run all tool-dependent generators:

```powershell
$env:PYTHONIOENCODING = 'utf-8'
uv run --python 3.11 python scripts/generate_tool_pages.py
uv run --python 3.11 python scripts/generate_search_index.py
uv run --python 3.11 python scripts/generate_sitemap.py
uv run --python 3.11 python scripts/generate_llms_txt.py
uv run --python 3.11 python scripts/update_readme_links.py
```

## Step 5: Verify Gates Before Committing

```powershell
$env:PYTHONIOENCODING = 'utf-8'
uv run --python 3.11 --with-requirements scripts/requirements.txt python -m unittest discover -s tests -p 'test_*.py'
uv run --python 3.11 python scripts/sanitize_secrets.py --check
uv run --python 3.11 python scripts/quality_gate.py
```

Confirm `git status --short` contains **no** `site/data/*.json` and **no** `site/content/news/*.md` (other than `_index.md`).

## Step 6: Respond & Close Issues / PRs

Only after the change is merged and pushed (when requested by the user):

- **Accepted**: reply with the tool's live page link (`https://aihot.bt199.com/tools/<id>/`) and close as completed (`gh issue close <num> --reason completed --comment "..."`).
- **Duplicate**: reply linking the existing entry (`https://aihot.bt199.com/tools/<existing-id>/`) and close as `not planned`.
- **Rejected**: reply concisely and politely with the factual reason (dead URL / out of scope / spam) and close as `not planned` (or close PR with explanation).
