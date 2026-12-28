# AI热榜（aihot.bt199.com）系统架构

本文档说明项目的目录约定、零维护数据聚合流水线、GEO/SEO 发现产物、CI/CD 门禁以及流量统计配置。

## 1. 整体架构

AI热榜是一个**零维护、全自动更新的静态站点**（Hugo Extended + Python 3.11 + GitHub Actions + GitHub Pages）：

- **数据层（`data/*.json`）**：每 6 小时由 GitHub Actions 运行 `scripts/aggregate.py` 自动采集、清洗、增强并提交到 `main`。
- **静态构建层（`site/`）**：Hugo 根据 `site/data/`、`site/content/`、`site/layouts/` 和 `site/static/` 构建全站静态文件并部署至 `gh-pages`。
- **防膨胀策略**：`site/data/*.json`（数据副本）和 `site/content/news/*.md`（新闻静态页）列入 `.gitignore`、**不入库**，在每次部署构建前由 `deploy.yml` 动态同步与生成，避免每轮 6 小时聚合产生数千文件 diff 膨胀 Git 历史。

## 2. 目录结构

```text
.
├── .github/workflows/
│   ├── aggregate.yml        # 每 6 小时自动采集、测试、脱敏、质量门禁并提交
│   └── deploy.yml           # 动态生成静态页 -> 脱敏检查 -> Hugo 构建 -> 体积门禁 -> Pages 发布
├── data/                    # 唯一数据源（news/tools/agents/models_curated/providers/hot/rising/daily/briefing/meta 等）
├── docs/
│   └── ARCHITECTURE.md      # 本架构文档
├── scripts/                 # 零维护采集、增强、GEO/SEO 生成与 CI 门禁脚本
├── site/
│   ├── hugo.toml            # Hugo 站点配置（含 disableKinds、RSS 限流与 [params.analytics]）
│   ├── content/             # 栏目 _index.md、工具静态页（tools/*.md）；news/*.md 构建期动态生成
│   ├── layouts/             # Hugo 模板、SEO 结构化数据 partial、统计 partial
│   └── static/              # 静态资源（css/app.css、js/app.js、search-index.json、tools-full.json、llms*.txt、api/summary.json、sitemap*.xml、robots.txt）
└── tests/                   # 单元测试与防回归门禁测试
```

## 3. 零维护数据聚合流水线（`scripts/aggregate.py`）

`aggregate.py` 按四个阶段顺序执行，所有步骤均带异常隔离并将状态写入 `data/meta.json`：

| 阶段 | 核心脚本 | 职责 |
|---|---|---|
| **Phase 1：数据采集** | `news_rss.py`、`news_api.py`、`news_interleave.py`、`github_discover.py`、`github_trending.py`、`huggingface_discover.py`、`keyword_collector.py`、`agent_discover.py` | 采集多源中英文 AI RSS/API 新闻（自动 30 天滚动留存与穿插）、GitHub 热门项目与趋势、HuggingFace 新模型、热点关键词与开源 Agent |
| **Phase 2：零维护处理** | `refine_models.py`、`generate_curated_models.py`、`generate_rising.py`、`openrouter_providers.py`、`daily_spotlight.py`、`link_checker.py`、`icon_resolver.py` | 通过动态家族槽位自动追踪 OpenRouter / HuggingFace 最新旗舰模型（不写死版本号），自动更新提供商模型列表、热度飙升榜、每日精选、链接健康状态与真实品牌图标 |
| **Phase 3：内容增强** | `ai_enhance.py`、`news_content_extract.py`、`news_article_enhance.py` | 抽取原文正文、翻译并做 AI 术语校正（单篇失败自动冷却而不中断全量）、动态生成每日简报与工具多维评分（已永久移除模板式标题洗稿） |
| **Phase 4：静态产物与同步** | `trending_scorer.py`、`enrich_hot_data.py`、`generate_tool_pages.py`、`generate_news_pages.py`、`generate_search_index.py`、`generate_sitemap.py`、`generate_llms_txt.py`、`update_readme_links.py` | 计算今日热点并站内化链接、生成工具/新闻静态 Markdown、同步 `site/data/`、生成异步搜索与对比 JSON、分片 Sitemap、GEO `llms*.txt` / `api/summary.json` 以及全自动同步 `README.md` |

## 4. GEO 与 SEO 发现产物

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

## 5. CI/CD 与质量门禁

### 数据聚合工作流（`.github/workflows/aggregate.yml`）
- 触发：`cron: '0 */6 * * *'` 与 `workflow_dispatch`。
- 稳定性：`concurrency`（`cancel-in-progress: false`）防止重叠提交、`timeout-minutes: 15` 防止任务挂死、推送前自动 `git pull --rebase --autostash origin main` 并重试以规避并发推送冲突。
- 校验链：聚合前单测 → `aggregate.py` → `sanitize_secrets.py` 脱敏与 `--check` → 聚合后单测 → `quality_gate.py`。

### 站点部署工作流（`.github/workflows/deploy.yml`）
- 触发：`main` 分支变动（`site/**`、`data/**` 及构建期脚本）、聚合工作流成功后的 `workflow_run` 或 `workflow_dispatch`。
- 稳定性：`concurrency`（`cancel-in-progress: true`）与 `timeout-minutes: 15`。
- 构建链：刷新 `data/meta.json` 北京时间 → 同步 `data/*` 到 `site/data/` → 动态执行 `generate_news_pages.py`、`generate_tool_pages.py`、`generate_search_index.py`、`generate_sitemap.py`、`generate_llms_txt.py` → `sanitize_secrets.py --check` → `hugo --minify` → `check_page_weight.py` 体积门禁 → 写入 `CNAME` → `peaceiris/actions-gh-pages@v4` 发布至 `gh-pages`（保留历史，不使用 `force_orphan`）。

### 核心安全与质量门禁
- **`scripts/sanitize_secrets.py`**：清理/校验抓取文本中偶发的疑似凭据（HF / GitHub / AWS / OpenAI / Anthropic / OpenRouter / Google / Slack / GitLab Token），防止触发 GitHub Push Protection。
- **`scripts/quality_gate.py`**：校验图标有效性、中文化质量、主流模型家族存在性（无版本号写死陷阱）、数据新鲜度、HTML 非内联约束与 `README.md` 同步状态。
- **`scripts/check_page_weight.py`**：对核心 HTML/XML 页面与关键静态资源（`search-index.json`、`tools-full.json`、`llms.txt`、`llms-full.txt`、`api/summary.json`、`css/app.css`、`js/app.js`）实施硬体积上限，超标直接阻断上线。

## 6. 流量统计配置

统计配置位于 `site/hugo.toml` 的 `[params.analytics]`，由 `site/layouts/partials/analytics.html` 注入。**默认全部留空时不输出任何外部统计脚本**，填入任意一项即自动启用：

| 配置项 | 对应服务 | 示例 / 说明 |
|---|---|---|
| `cloudflare_token` | Cloudflare Web Analytics | Beacon Token（推荐，轻量无 Cookie） |
| `ga4_id` | Google Analytics 4 | 如 `G-XXXXXXXXXX` |
| `umami_website_id` | Umami Analytics | Website ID，配合 `umami_script_url`（默认 `https://cloud.umami.is/script.js`） |
| `baidu_id` | 百度统计 | `hm.js?` 后的 32 位站点 ID |

## 7. 本地开发与验证

```bash
# 安装 Python 依赖（Python 3.11+）
pip install -r scripts/requirements.txt

# 运行全量单元测试
python -m unittest discover -s tests -p 'test_*.py'

# 凭据脱敏检查与数据质量门禁
python scripts/sanitize_secrets.py --check
python scripts/quality_gate.py

# 本地构建并执行页面体积门禁
mkdir -p site/data && cp -r data/* site/data/
python scripts/generate_news_pages.py
python scripts/generate_tool_pages.py
python scripts/generate_llms_txt.py
cd site && hugo --minify && cd ..
python scripts/check_page_weight.py
```
