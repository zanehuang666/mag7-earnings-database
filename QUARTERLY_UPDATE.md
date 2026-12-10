# 新季度更新核对

每家公司公布财报后，以**公司财季**为单位更新日历和三项研究资料，并核对网页显示。

1. **日历日期和状态**：财报前核对公司 IR 公告，在该季 `event.json` 保存 `earnings_date`、`date_confidence=confirmed` 和 `date_source`。财报正式发布后核对实际发布日期，改为 `date_confidence=reported`，将 `date_source` 指向正式业绩公告，并补入有 `official_release_confirmed=true` 的 `materials/analysis.json`；仅有预计发布日期不得标“已发布”。若日期变更，删除 `data/research_index.json` 中旧日期的事件键并改用新日期，同步清理页面内嵌研究快照和旧预计事件；`data/us_earnings_candidates.json` 的市场候选日期随下次同步刷新。重建 `data/library_index.json` 后，核对日历中同一公司同一季度只显示一次、日期正确，运行 `python backend/check_calendar_consistency.py`。
2. **Analysis**：收集公司公告及电话会，并另外收集财报发布后的市场新闻或具名研究机构观点。正文以这些外部来源的结论为主，说明业务变化如何改变增长、利润、现金流预期及市场定价；公司材料只用于核对经营数字。不能用 Preview 或仅凭公司公告填充市场结论。证据不足时进入 `data/analysis_update_queue.json`，不要发表官方材料限定稿。
3. **HTML 季度研究**：按公司的云业务或硬件 skill，补最新已发布季度的 `html-research/data/` 及 `output/overview.html`。逐项核对分部收入、利润、现金流和图表；尚未披露的字段留空并标明待正式文件。运行 `backend/audit_html_coverage.py` 和 `backend/check_html_freshness.py`。旧版内嵌数据 HTML 的人工核验记录保存在 `data/legacy_html_period_audit.json`；页面哈希改变或新财报发布时重新核验。

   Broadcom 的 AI 半导体是半导体分部的产品子集。录入新季度官方事实后运行 `python research-tools/apply_avgo_income_split.py` 和 `python research-tools/build_avgo_html.py`，复核传统收入＝集团收入－AI 产品收入；分部利润保留完整分部口径，不分摊到 AI 产品。
4. **EPS 预期差**：用同一 EPS 口径核对实际值和财报前一致预期，在 `database/<ticker>/earnings/<YYYYQn>/eps-surprise.json` 记录两项数值、差额、幅度、结果、来源和财报日期。运行 `backend/build_eps_chart_index.py`，核对 `data/eps_chart_markers.json` 的新季度圆点及 `data/eps_surprise_coverage.json`。

定时 `sync-data.yml` 会收集可取得的资料、重建索引与检查队列；它不会自动取得可靠的一致预期或财报后市场研究，也不会替旧版手工 HTML 补齐新季度。季度报告和 EPS JSON 完成来源复核后再发布。
