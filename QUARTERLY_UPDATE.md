# 新季度更新核对

每家公司公布财报后，以**公司财季**为单位更新日历和三项研究资料，并核对网页显示。

## 每日自动运行

GitHub Actions 每天北京时间 **08:00 和 21:00** 启动 `sync-data.yml`（GitHub 排队可能使实际开始时间稍晚）。它先采集 SEC 8-K Item 2.02 业绩附件、10-Q／10-K 和可定位的公司 IR 公告，只有确认真实业绩稿及公司季度后才将日历改为 `reported`；发布日期来自业绩稿／8-K 的事件日期，改期时删除旧事件键。来源日期不明确的公司写入 `data/calendar_update_queue.json`。

`sync-watchdog.yml` 在 08:17、08:47、21:17 和 21:47 检查主任务是否排队、运行或成功；缺跑或已失败才补发一次 `workflow_dispatch`。补发的同步完成后显式启动 Pages 部署；正常定时同步仍由 `workflow_run` 部署。每次同步的 Actions 摘要列出 Analysis、EPS、HTML 的完成状态，未完成项显示警告。GitHub Actions 的成功只表示同步程序运行完毕，季度是否完整以 `data/quarterly_auto_update.json` 为准。

自 2026-12-10 起新发布的季度进入 `data/quarterly_auto_update.json`，自动重试三项更新：

- **Analysis**：从财报后的公开市场报道中取得至少两家独立媒体的可读文章，按 Broadcom 已验收稿的五节、850—1000 汉字标准写作、互检和修补。每节有直接来源链接；稿件与来源校验全通过才写正式 `analysis.md`，否则写入 `data/auto_market_analysis_queue.json`。只处理各公司最新已发布季度，不重写旧稿。
- **EPS**：用 Nasdaq 同一条财报结果记录核对实际 EPS 与一致预期、重新计算幅度，再写季度 `eps-surprise.json`；Nasdaq 尚未更新、公司不在该来源覆盖范围、口径不一致时写入 `data/eps_update_queue.json`，保留已有已验收数据。
- **HTML**：对新季度先形成带原件来源的候选补丁。正式五类 JSON 已完成分部、利润、现金流、指引及逐期研究覆盖后，重新生成单文件页面，并通过数据、静态和 Chrome 桌面／手机绘图检查才替换正式 HTML。资料不足时保留旧版并在季度队列标记待补。

同步任务重建 EPS 圆点、公司索引及 HTML 状态，运行日历与回归检查，提交通过门槛的资料；任务成功完成后由 Pages 部署工作流发布网页。待补季度下一次运行会重试。完整季度状态仅在 Analysis、EPS 和 HTML 三项均通过时标为 `complete`。自动任务不会以预计发布日期、只有 10-K 全年数值、或没有可比一致预期的材料冒充已完成研究。

**HTML 目前不能保证全公司无人工介入更新。** SEC 通用数据缺少分部维度，部分公司也缺少完整的五类结构化 JSON；这些季度会留下官方来源候选和待补状态。人工按云厂商或硬件报告标准补齐并核验数据后，定时任务再自动生成和发布最新页面。EPS 来源未覆盖或尚未公布一致预期的季度同样保留待补状态。

## 人工核对及补充

1. **日历日期和状态**：财报前核对公司 IR 公告，在该季 `event.json` 保存 `earnings_date`、`date_confidence=confirmed` 和 `date_source`。财报正式发布后核对实际发布日期，改为 `date_confidence=reported`，将 `date_source` 指向正式业绩公告，并补入有 `official_release_confirmed=true` 的 `materials/analysis.json`；仅有预计发布日期不得标“已发布”。若日期变更，删除 `data/research_index.json` 中旧日期的事件键并改用新日期，同步清理页面内嵌研究快照和旧预计事件；`data/us_earnings_candidates.json` 的市场候选日期随下次同步刷新。重建 `data/library_index.json` 后，核对日历中同一公司同一季度只显示一次、日期正确，运行 `python backend/check_calendar_consistency.py`。
2. **Analysis**：收集公司公告及电话会，并另外收集财报发布后的市场新闻或具名研究机构观点。正文以这些外部来源的结论为主，说明业务变化如何改变增长、利润、现金流预期及市场定价；公司材料只用于核对经营数字。不能用 Preview 或仅凭公司公告填充市场结论。证据不足时进入 `data/analysis_update_queue.json`，不要发表官方材料限定稿。
3. **HTML 季度研究**：按公司的云业务或硬件 skill，补最新已发布季度的 `html-research/data/` 及 `output/overview.html`。逐项核对分部收入、利润、现金流和图表；尚未披露的字段留空并标明待正式文件。运行 `backend/audit_html_coverage.py` 和 `backend/check_html_freshness.py`。旧版内嵌数据 HTML 的人工核验记录保存在 `data/legacy_html_period_audit.json`；页面哈希改变或新财报发布时重新核验。

   旧版页面人工更新后，核验记录必须写入对应季度、官方来源、收入与营业利润检查结果及 LF 规范化页面哈希。季度队列只在记录与正式页面完全一致时认定 HTML 为 `manual_verified`；后续新季度仍须重新核验。

   Broadcom 的 AI 半导体是半导体分部的产品子集。录入新季度官方事实后运行 `python research-tools/apply_avgo_income_split.py` 和 `python research-tools/build_avgo_html.py`，复核传统收入＝集团收入－AI 产品收入；分部利润保留完整分部口径，不分摊到 AI 产品。
4. **EPS 预期差**：用同一 EPS 口径核对实际值和财报前一致预期，在 `database/<ticker>/earnings/<YYYYQn>/eps-surprise.json` 记录两项数值、差额、幅度、结果、来源和财报日期。运行 `backend/build_eps_chart_index.py`，核对 `data/eps_chart_markers.json` 的新季度圆点及 `data/eps_surprise_coverage.json`。

自动来源未覆盖的季度按三项队列补充，运行对应的校验和浏览器检查，再由同步任务纳入发布。
