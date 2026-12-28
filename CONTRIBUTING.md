# 贡献指南

感谢你愿意为 AI热榜（[aihot.bt199.com](https://aihot.bt199.com/)）补充内容或改进代码。先读这一页能省掉一轮返工；完整系统架构、GEO/SEO 产物和 CI/CD 流程请见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

## 收录 AI 工具 / Agent / 提供商

**改数据源，不要改生成产物。**

| 想加的东西 | 应该改 | 不要改（会被自动覆盖） |
|---|---|---|
| AI 工具 | `data/tools.json` | `site/content/tools/*.md`、`site/static/tools-full.json`、`site/data/*.json` |
| AI Agent | `data/agents.json` | `site/data/*.json`、`site/static/search-index.json` |
| API 提供商 | `data/providers.json` 或 `scripts/openrouter_providers.py` | `site/data/*.json` |
| 精选模型槽位 | `scripts/generate_curated_models.py`（动态家族槽位，勿写死具体版本） | `data/models_curated.json` |
| GEO / SEO / 索引 | 对应生成脚本（`generate_llms_txt.py` / `generate_sitemap.py` / `generate_search_index.py`） | `site/static/llms*.txt`、`site/static/api/summary.json`、`site/static/sitemap*.xml` |

原因：

- `site/content/tools/*.md` 由 `scripts/generate_tool_pages.py` 从 `data/tools.json` 生成；
- `site/content/news/*.md` 与 `site/data/*.json` 不入库（见 `.gitignore`），部署前动态生成与同步；
- `data/models_curated.json`、`site/static/llms*.txt`、`site/static/api/summary.json`、`site/static/search-index.json`、`site/static/sitemap*.xml` 与 `README.md` 的动态板块由每 6 小时运行的聚合流水线自动刷新。

手改生成产物会在下一次数据聚合时被覆盖。

## 工具条目字段

```json
{
  "id": "example-tool",
  "name": "Example Tool",
  "url": "https://example.com/",
  "description": "一句话说明它是什么、解决什么问题",
  "category": "编程",
  "pricing": "免费 + Pro $20/月",
  "free_quota": "每月 100 次",
  "difficulty": 1,
  "tags": ["#coding", "#cli"],
  "use_cases": "适用场景一、场景二",
  "pros": ["优点一", "优点二"],
  "cons": ["缺点一", "缺点二"],
  "best_for": ["目标用户"],
  "alternatives": ["cursor", "github-copilot"],
  "icon_url": "https://www.google.com/s2/favicons?domain=example.com&sz=64"
}
```

必填：`id` / `name` / `url` / `description` / `category` / `pricing` / `icon_url`

注意事项：

- `id` 用小写英文与短横线，且不能与现有条目重复；
- `category` 请**复用** `data/tools.json` 里已有的分类。如果要新增分类，必须同时在 `site/layouts/_default/list.html` 的 `$categories` 里登记图标，否则该分类下的工具不会出现在工具页上；
- `icon_url`：官网工具用 `https://www.google.com/s2/favicons?domain=<域名>&sz=64`，GitHub 开源项目用 `https://github.com/<owner>.png?size=128`（禁止使用 `github.com/favicon.ico` 或本站 favicon 兜底，详见 `scripts/icon_resolver.py`）；
- 描述与优缺点请用中文，写事实、不要写广告词。

## 提交前自检

建议使用 Python 3.11（`pip install -r scripts/requirements.txt` 或 `uv run --python 3.11 --with-requirements scripts/requirements.txt ...`）：

```bash
python -m unittest discover -s tests -p 'test_*.py'
python scripts/sanitize_secrets.py --check
python scripts/quality_gate.py
```

若改动了 Hugo 模板或静态资源，建议再跑一次本地构建与体积门禁：

```bash
cd site && hugo --minify && cd ..
python scripts/check_page_weight.py
```

## 只想提建议、不想改代码

直接开 Issue，写清「名称 + 官网 + 一句话介绍」即可，维护者会核验后录入。

本站会对收录建议做人工核验：链接需可访问、产品定位需在收录范围内。批量群发的外链推广类提交会被忽略。

## 关于页面体积与仓库卫生

- 站点有 CI 体积门禁（`scripts/check_page_weight.py`）把守：**页面体积不得随数据量线性增长**。如果你新增的模板需要渲染一批数据，请改为分页或异步加载（参考 `site/static/search-index.json` 与 `site/static/tools-full.json`），不要直接用 `jsonify` 内联进 HTML；
- 禁止向 Git 强行提交 `.gitignore` 排除的动态产物（`site/data/*.json`、`site/content/news/*.md`）或未被引用的静态图片资产；
- 聚合数据中包含公开抓取文本，`scripts/sanitize_secrets.py` 会在提交与部署前自动脱敏/拦截疑似密钥，避免触发 GitHub Push Protection。
