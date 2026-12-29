# AI热榜（aihot.bt199.com）系统架构

本文档说明项目的目录约定、零维护数据聚合流水线、零 404 永久归档与重定向架构、GEO/SEO 发现产物、CI/CD 门禁、原生 Antigravity 工作流以及流量统计配置。

## 1. 整体架构

AI热榜是一个**零维护、全自动更新、零 404 的静态站点**（Hugo Extended + Python 3.11 + GitHub Actions + GitHub Pages）：

- **数据层（`data/`）**：每日（08:23 UTC+8）由 GitHub Actions 运行 `scripts/aggregate.py` 自动采集、清洗、增强并提交到 `main`。
  - 顶层 `data/*.json` 保存活跃窗口数据（最近 30 天 / 600 条新闻、工具、模型、Agent、提供商、热点、飙升榜、简报与元数据）。
  - `data/news_archive/<YYYY-MM>.jsonl` 按月分片永久保存过期滚出活跃窗口的历史新闻精简索引（仅保留核心字段，不含大段正文，历史月份不可变，零 Git 历史膨胀）。
  - `data/tools_redirects.json` 登记已更名或下线的历史工具 Slug，构建期自动输出 Hugo 别名跳转或归档提示页，保证历史 `/tools/<slug>/` 永不 404。
- **静态构建层（`site/`）**：Hugo 根据 `site/data/`、`site/content/`、`site/layouts/` 和 `site/static/` 构建全站静态文件并部署至 `gh-pages`。
- **防膨胀策略**：`site/data/*.json`（数据副本）和 `site/content/news/*.md`（新闻静态页）列入 `.gitignore`、**不入库**，在每次部署构建前由 `deploy.yml` 动态同步顶层 `data/*.json` 并为所有活跃 + 归档新闻生成静态页，避免每日自动聚合产生数千文件 diff 膨胀 Git 历史。

## 2. 目录结构

```text
.
├── AGENTS.md                # Antigravity 项目级核心规范（自动发现）
├── .agents/
│   ├── rules/
│   │   └── ai-hot-invariants.md  # 始终生效的工程红线与零 404/零维护不变量
│   └── skills/
│       ├── triage-submissions/   # 社区工具 Issue/PR 审核收录 Runbook
│       └── release-verify/       # 本地构建、门禁校验与线上发布验收 Runbook
├── .github/workflows/
│   ├── aggregate.yml        # 每日（08:23 UTC+8）自动采集、测试、脱敏、质量门禁、Step Summary 并提交
│   └── deploy.yml           # 动态生成静态页 -> 脱敏检查 -> Hugo 构建 -> 体积门禁 -> Step Summary -> Pages 发布
├── data/                    # 唯一数据源（顶层 *.json + news_archive/<YYYY-MM>.jsonl + tools_redirects.json）
├── docs/
│   └── ARCHITECTURE.md      # 本架构文档
├── scripts/                 # 共享标准库工具（common.py）、零维护采集、归档、GEO/SEO 生成与 CI 门禁脚本
├── site/
│   ├── hugo.toml            # Hugo 站点配置（含 disableKinds、RSS 限流与 [params.analytics]）
│   ├── content/             # 栏目 _index.md、工具静态页与归档存根（tools/*.md）；news/*.md 构建期动态生成
│   ├── layouts/             # Hugo 模板（含历史归档提示条）、SEO 结构化数据 partial、统计 partial
│   └── static/              # 静态资源（css/app.css、js/app.js、search-index.json、tools-full.json、llms*.txt、api/summary.json、sitemap*.xml、robots.txt）
└── tests/                   # 单元测试、归档测试与防回归门禁测试
```

## 3. 零维护数据聚合流水线（`scripts/aggregate.py`）

所有脚本共用零外部依赖的 `scripts/common.py`（统一 `ROOT`、`DATA_DIR`、固定 UTC+8 `SH_TZ`、UTF-8 JSON/控制台 I/O、`zh_ratio` 与标准库 HTTP 请求，杜绝运行时 `pip install` 黑客代码和 Windows `ZoneInfo` 崩溃）。

`aggregate.py` 支持 `--skip-network`（离线验证本地处理与产物生成）与 `--phase {collect,process,ai,deploy}`，记录每步耗时与状态写入 `data/meta.json`；外部网络源失败会自动隔离，而 Phase 4 关键本地构建步骤失败会以非零退出码显式阻断 CI：

| 阶段 | 核心脚本 | 职责 |
|---|---|---|
| **Phase 1：数据采集** | `news_rss.py`、`news_api.py`、`news_archive.py`、`news_interleave.py`、`github_discover.py`、`github_trending.py`、`huggingface_discover.py`、`keyword_collector.py`、`agent_discover.py` | 采集多源中英文 AI RSS/API 新闻（超过 30 天滚动窗口的新闻在裁剪前自动归档进 `data/news_archive/<YYYY-MM>.jsonl`）、GitHub 热门项目与趋势、HuggingFace 新模型、热点关键词与开源 Agent |
| **Phase 2：零维护处理** | `refine_models.py`、`generate_curated_models.py`、`generate_rising.py`、`openrouter_providers.py`、`daily_spotlight.py`、`link_checker.py`、`icon_resolver.py` | 通过动态家族槽位自动追踪 OpenRouter / HuggingFace 最新旗舰模型（不写死版本号与年份），自动更新提供商模型列表、热度飙升榜、每日精选、链接健康状态与真实品牌图标 |
| **Phase 3：内容增强** | `ai_enhance.py`、`news_content_extract.py`、`news_article_enhance.py` | 抽取原文正文、翻译并做 AI 术语校正（单篇失败自动冷却而不中断全量）、动态生成每日简报与工具多维评分（已永久移除模板式标题洗稿） |
| **Phase 4：静态产物与同步** | `trending_scorer.py`、`enrich_hot_data.py`、`generate_tool_pages.py`、`generate_news_pages.py`、`generate_search_index.py`、`generate_sitemap.py`、`generate_llms_txt.py`、`update_readme_links.py` | 计算今日热点并站内化链接、生成工具详情页与历史重定向/归档存根、生成全部活跃+归档新闻静态 Markdown、仅同步顶层 `data/*.json` 至 `site/data/`、生成异步搜索与对比 JSON、分片 Sitemap、GEO `llms*.txt` / `api/summary.json` 以及全自动同步 `README.md` |

## 4. 零 404 永久归档与工具重定向架构

- **新闻按月分片归档（`scripts/news_archive.py` + `data/news_archive/<YYYY-MM>.jsonl`）**：
  - `news_rss.py` 与 `news_api.py` 在执行 30 天滚动裁剪前，先调用 `archive_items(dropped)` 将滚出活跃窗口的新闻写入对应月份 `.jsonl` 分片（无日期则落入 `unknown.jsonl`）。
  - 每行只保存精简元数据（`id`、`title`、`title_zh`、`summary`、`ai_summary`、`source`、`published`、`url`、`lang`），剥离大段正文，按 `id` 确定性排序且历史月份不发生无意义重写。
  - `scripts/generate_news_pages.py` 在构建前同时为活跃新闻（`archived = false`）与历史归档新闻（`archived = true`）生成 `/news/<id>/` 页面，保持原 URL 永久可访问；`site/layouts/news/single.html` 为归档文章展示「历史归档」标识与最新资讯导航。
- **工具历史 Slug 保护（`data/tools_redirects.json` + `scripts/generate_tool_pages.py`）**：
  - **更名工具（`action: "alias"`）**：例如 `codeium -> windsurf`，自动在目标工具页 frontmatter 注入 `aliases = ["/tools/<slug>/"]`，由 Hugo 生成原生跳转页。
  - **下线/关停工具（`action: "redirect"`）**：生成带 `archived = true` 的轻量归档/跳转页并保留在 `site/content/tools/<slug>.md`，提供明确说明、同类替代工具与栏目入口，彻底消除 404。

## 5. GEO 与 SEO 发现产物

站点同时面向传统搜索引擎（Google / Bing / 百度）与 AI 搜索引擎 / LLM 检索器优化：

- **LLMs 标准索引（`scripts/generate_llms_txt.py`）**：
  - `site/static/llms.txt`：站点权威概览、核心栏目、前沿模型、热门工具/Agent/提供商与近期热点的精简索引（`< 100KB`）。
  - `site/static/llms-full.txt`：结构化全量知识摘要，带严格体积预算（`< 500KB`），便于大模型一次性摄取。
  - `site/static/api/summary.json`：机器可读的实时 JSON 快照（统计指标、精选模型、热点、飙升榜、精选工具），供 AI Agent 与开发者直接引用。
  - 在页面 `<head>` 中通过 `<link rel="alternate" type="text/plain" title="LLMs.txt" href="https://aihot.bt199.com/llms.txt">` 声明发现入口。
- **爬虫协议（`site/static/robots.txt`）**：显式放行常规搜索引擎及主流 AI 检索爬虫（`GPTBot`、`OAI-SearchBot`、`ChatGPT-User`、`ClaudeBot`、`anthropic-ai`、`PerplexityBot`、`Google-Extended`、`Applebot-Extended`、`Bytespider`），并指向 `sitemap.xml` 与 `llms.txt`。
- **分片 Sitemap（`scripts/generate_sitemap.py`）**：`site/hugo.toml` 顶层配置 `disableKinds = ["sitemap"]`，由脚本生成 `sitemap.xml` 索引及 `sitemap-pages.xml`、`sitemap-tools.xml`、`sitemap-news.xml` 三个分片，携带真实 `lastmod` 并对 URL 做规范转义。
- **结构化数据（`site/layouts/partials/seo.html`）**：
  - 首页：`WebSite` + `SearchAction`（指向 `/search/?q={search_term_string}`）。
  - 工具详情页（`/tools/<id>/`）：`SoftwareApplication` + 基于真实字段生成的 `FAQPage` + `BreadcrumbList`。
  - 新闻详情页（`/news/<id>/`）：`NewsArticle`（含 `datePublished`、`isBasedOn` 等）+ `BreadcrumbList`。
  - 列表页（`/models/`、`/tools/`、`/agents/`、`/providers/`、`/news/`）：限长 `CollectionPage` + `ItemList`（上限防止 HTML 膨胀）。
- **前端异步索引（`scripts/generate_search_index.py`）**：
  - `site/static/search-index.json`：覆盖工具、模型、精选模型、Agent、提供商与最新新闻（`NEWS_INDEX_LIMIT = 5000`，与 `site/layouts/_default/list.html` 的 `$newsIndexLimit` 保持严格一致，且有单测守护）。
  - `site/static/tools-full.json`：供 `/compare/` 与工具跳转页按需拉取，杜绝 HTML 内联全量 JSON。

## 6. CI/CD 与质量门禁

### 数据聚合工作流（`.github/workflows/aggregate.yml` — `Daily AI Data Aggregation`）
- 触发：`cron: '23 0 * * *'`（每日 08:23 UTC+8，低频单次同步）与 `workflow_dispatch`。
- 稳定性：`concurrency`（`cancel-in-progress: false`）防止重叠提交、`timeout-minutes: 15` 防止任务挂死、推送前自动 `git pull --rebase --autostash origin main` 并重试以规避并发推送冲突。
- 校验链与可观测性：聚合前单测 → `aggregate.py` → `sanitize_secrets.py` 脱敏与 `--check` → 聚合后单测 → `quality_gate.py` → 输出 `$GITHUB_STEP_SUMMARY`（记录活跃/归档条数、耗时、静态产物体积与失败步骤）→ 仅提交 `data/`（含 `news_archive/` 与 `tools_redirects.json`）、`README.md`、`site/content/tools/`、`site/static/`。

### 站点部署工作流（`.github/workflows/deploy.yml`）
- 触发：`main` 分支变动（`site/**`、`data/**` 及构建期核心脚本）、聚合工作流成功后的 `workflow_run` 或 `workflow_dispatch`。
- 稳定性：`concurrency`（`cancel-in-progress: true`）与 `timeout-minutes: 15`。
- 构建链：刷新 `data/meta.json` 北京时间（纯标准库 UTC+8）→ 仅同步顶层 `data/*.json` 到 `site/data/` → 动态执行 `generate_news_pages.py`、`generate_tool_pages.py`、`generate_search_index.py`、`generate_sitemap.py`、`generate_llms_txt.py` → `sanitize_secrets.py --check` → `hugo --minify` → `check_page_weight.py` 体积门禁 → 输出 `$GITHUB_STEP_SUMMARY` → 写入 `CNAME` → `peaceiris/actions-gh-pages@v4` 发布至 `gh-pages`（保留历史，不使用 `force_orphan`）。

### 核心安全与质量门禁
- **`scripts/sanitize_secrets.py`**：清理/校验抓取文本与归档中偶发的疑似凭据（HF / GitHub / AWS / OpenAI / Anthropic / OpenRouter / Google / Slack / GitLab Token），防止触发 GitHub Push Protection。
- **`scripts/quality_gate.py`**：单次快速扫描活跃与归档英文新闻中文化质量，校验 `data/news_archive/*.jsonl` 完整性（合法 JSONL、无重复 ID、无空文件、无冗余正文）、`data/tools_redirects.json` 合法性、图标有效性、主流模型家族存在性、合作链接完整性、数据新鲜度、HTML 非内联约束与 `README.md` 同步状态。
- **`scripts/check_page_weight.py`**：对核心 HTML/XML 页面与关键静态资源（`search-index.json`、`tools-full.json`、`llms.txt`、`llms-full.txt`、`api/summary.json`、`css/app.css`、`js/app.js`）实施硬体积上限，超标直接阻断上线。

## 7. 原生 Antigravity 工作流

仓库采用原生 Antigravity 定制规范，无需额外第三方 harness 配置：

- **`AGENTS.md`**：根目录项目总规则，定义架构边界、数据源表、Windows/uv 命令约定与验收命令。
- **`.agents/rules/ai-hot-invariants.md`**：`trigger: always_on` 规则，强制守护零维护、零 404、防膨胀、合作链接与 UTF-8/stdlib 代码规范。
- **`.agents/skills/triage-submissions/SKILL.md`**：社区工具提交 Issue/PR 的端到端审核、查重、录入、生成与关闭流程。
- **`.agents/skills/release-verify/SKILL.md`**：本地离线构建、门禁自检、零 404 抽查与线上发布验收流程。

## 8. 流量统计配置

统计配置位于 `site/hugo.toml` 的 `[params.analytics]`，由 `site/layouts/partials/analytics.html` 注入。**默认全部留空时不输出任何外部统计脚本**，填入任意一项即自动启用：

| 配置项 | 对应服务 | 示例 / 说明 |
|---|---|---|
| `cloudflare_token` | Cloudflare Web Analytics | Beacon Token（推荐，轻量无 Cookie） |
| `ga4_id` | Google Analytics 4 | 如 `G-XXXXXXXXXX` |
| `umami_website_id` | Umami Analytics | Website ID，配合 `umami_script_url`（默认 `https://cloud.umami.is/script.js`） |
| `baidu_id` | 百度统计 | `hm.js?` 后的 32 位站点 ID |

## 9. 本地开发与验证

```bash
# 安装 Python 依赖（Python 3.11+）
pip install -r scripts/requirements.txt

# 运行全量单元测试
python -m unittest discover -s tests -p 'test_*.py'

# 离线跑通本地处理与静态产物生成（不发起外部网络请求）
python scripts/aggregate.py --skip-network

# 凭据脱敏检查与数据质量门禁
python scripts/sanitize_secrets.py --check
python scripts/quality_gate.py

# 本地构建并执行页面体积门禁
mkdir -p site/data && cp data/*.json site/data/
python scripts/generate_news_pages.py
python scripts/generate_tool_pages.py
python scripts/generate_search_index.py
python scripts/generate_sitemap.py
python scripts/generate_llms_txt.py
cd site && hugo --minify && cd ..
python scripts/check_page_weight.py
```
