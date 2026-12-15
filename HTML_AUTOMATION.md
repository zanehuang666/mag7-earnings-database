# HTML 报告更新流程

公开日历：[网页](https://zanehuang666.github.io/mag7-earnings-database/calendar.html)。报告、五类数据和原始来源都放在 `database/<公司>/html-research/`；季度 Preview／Analysis 放在同公司 `earnings/<季度>/`。

## 定时执行

`.github/workflows/sync-data.yml` 每天北京时间 08:00 和 21:00 检查快照，依次执行：

GitHub 定时任务可能延迟或漏跑。`.github/workflows/sync-watchdog.yml` 在北京时间 08:17、08:47、21:17 和 21:47 检查对应时段是否已有同步任务排队、运行或成功；若没有，则通过 `workflow_dispatch` 补跑。备用任务不会跳过来源和质量检查；每次同步成功后由同步工作流显式启动 Pages 部署。若连备用任务也未触发，需在 GitHub Actions 核对运行记录并手动启动 `Sync earnings data`。

1. 从 SEC 及公司官网发现已发布财报，保存原件链接、日期和可核查资料包。2021—2024 年 SEC 摘要存入 `html-research/materials/official-filings/`，2025 年以来的季度资料存入 `earnings/`。
2. 通过 `research-tools/generate_budgeted.py` 生成 Preview 草稿；费用计入 `data/generation_budget_2025_2026.json`。另由 `auto_market_analysis.py` 以财报后市场报道生成最新 Analysis，通过来源、结构和字数校验后才写入正式路径。人工稿或被人工修改的文件不会自动覆盖。
3. 运行 `research-tools/build_diagnostic_html.py`。只有带 `auto_generated_from_official_packets` 标记、且页面哈希未被人工修改的诊断报告才会自动重建。新增资料无变化时跳过。报告以五类 JSON 和单文件 HTML 保存，模板运行器在 `research-tools/report-renderer/`。
4. 重建 `data/library_index.json`、`data/html_coverage.json` 和 `data/html_update_queue.json`，网页从索引显示现行报告、自动候选稿、原始 Markdown 与更新状态。

新季度的完整 HTML 使用 `html_quarter_candidate.py` 和 `publish_latest_html.py`：SEC 10-K 若在同一申报中明确提供三个月的 Q4 单季 XBRL 值，会将它与全年值分开存入官方资料包，并提取为集团指标候选；全年值仍不能代替 Q4。先于 10-Q 发布的公司业绩稿或 SEC 8-K 附件会保存带来源定位的数字摘录，供分部、利润、现金流、指引和量价逐项核对；摘录不会自动进入正式图表。五类 JSON 和逐期来源核验都齐全时才运行静态与 Chrome 检查并替换正式页面；状态保存在 `data/quarterly_auto_update.json`。

## 资料与验收边界

诊断 HTML 仅绘制官方原件中能定位的集团季度数据。10-K 全年值不会当作第四季度单季值；公司财年与日历季度分别标注。分部收入、产品量价、指引及公司自定义自由现金流缺乏逐季证据时留空。诊断页不得标记为 `verified`。

已有人工研究页保持原版。新官方资料尚未映射到原页面时，`html_update_queue.json` 标记 `needs_source_mapping`；人工补齐分部与产品的来源、五类 JSON 和浏览器验收后再采用新版本。SanDisk 的自动资料候选稿保存在 `database/SNDK/html-research/output/auto-update-candidate.html`，不覆盖原页面。

旧版内嵌 HTML 缺少结构化报告基线时，自动候选不会直接改写正式页面。人工补更须更新 `data/legacy_html_period_audit.json` 的季度、官方来源、收入与利润核验及页面哈希；季度队列仅在审定季度和页面字节都匹配时记为 `manual_verified`。下一期发布后会重新进入待处理状态。

自动任务运行成功只能证明脚本和静态检查通过。浏览器图表、移动端布局和逐值来源仍要单独核验；用户可在网页的 HTML 覆盖状态和更新队列查看当前缺口。
