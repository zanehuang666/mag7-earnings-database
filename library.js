/* Public library view: the company files and Markdown metadata are authoritative. */
(async function loadLibrary() {
  let library;
  try {
    const response = await fetch('./data/library_index.json', {cache: 'no-store'});
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    library = await response.json();
  } catch (error) {
    const links = document.getElementById('databaseLinks');
    if (links) links.insertAdjacentHTML('beforeend', '<span>季度文件索引暂不可用，请从 GitHub 公司文件夹浏览。</span>');
    return;
  }
  for (let attempt = 0; attempt < 100 && !DATA; attempt++) {
    await new Promise(resolve => setTimeout(resolve, 100));
  }
  if (!DATA) return;
  let coverage = new Map();
  let updates = new Map();
  try {
    const response = await fetch('./data/html_coverage.json', {cache: 'no-store'});
    if (response.ok) coverage = new Map((await response.json()).companies.map(row => [row.ticker, row]));
  } catch (_) { /* The article library remains usable if coverage metadata is delayed. */ }
  try {
    const response = await fetch('./data/html_update_queue.json', {cache: 'no-store'});
    if (response.ok) updates = new Map((await response.json()).companies.map(row => [row.ticker, row]));
  } catch (_) { /* Optional freshness inventory. */ }

  let companyEntries = new Map();
  function syncLibraryCalendar() {
    const knownCompanies = new Set(DATA.companies.map(company => company.ticker));
    companyEntries = new Map(library.companies.map(company => [company.ticker, company]));
    for (const company of library.companies) {
      if (!knownCompanies.has(company.ticker)) {
        DATA.companies.push({ticker: company.ticker, company: company.company});
        knownCompanies.add(company.ticker);
      }
      FIRST_TIER_RESEARCH.add(company.ticker);
      if (company.html_path) {
        REPORT_META[company.ticker] = {...(REPORT_META[company.ticker] || {}), path: company.html_path};
      }
    }

    // A saved custom ticker is obsolete once the same company is in the library.
    const removedCustom = customTickers.filter(ticker => companyEntries.has(ticker));
    if (removedCustom.length) {
      customTickers = customTickers.filter(ticker => !companyEntries.has(ticker));
      for (const ticker of removedCustom) delete customCache[ticker];
      rebuildCustom();
    }
    const formal = DATA.calendar.formal.events;
    const sameQuarterEvent = (event, record) => event.ticker === record.ticker &&
      Math.abs(Date.parse(`${event.date}T00:00:00Z`) - Date.parse(`${record.date}T00:00:00Z`)) <= 45 * 86400000;
    for (const record of library.events) {
      QUARTER_RESEARCH[record.id] = record;
      if (!record.date) continue;
      const officialDate = record.date_confidence === 'confirmed' && Boolean(record.date_source);
      const aliases = formal.filter(event => sameQuarterEvent(event, record));
      // Never demote an already reported market event because a file is still pending.
      if (aliases.some(event => event.status === 'reported') && !record.released && !officialDate) continue;
      const existing = aliases.find(event => event.id === record.id) ||
        aliases.find(event => event.date === record.date) || aliases[0];
      const empty = {verdict: '等待官方资料', summary: '季度原始资料与研究稿见公司文件夹。',
                     points: ['核对官方财报与下一季指引'], risks: ['资料与日期仍需复核']};
      const source = record.released && record.date_source
        ? {label: '财报实绩来源', url: record.date_source}
        : record.released && record.stages.analysis?.source_packet
          ? {label: '财报原始材料', url: record.stages.analysis.source_packet}
          : officialDate
          ? {label: '公司 IR 已确认', url: record.date_source}
          : existing?.source || {label: record.date_basis === 'calendar' ? '财报日历' : '公司或监管资料',
                                 url: record.stages.analysis?.source_packet || record.stages.preview?.source_packet || '#'};
      const replacement = {...(existing || {}), id: record.id, ticker: record.ticker, company: record.company,
        date: record.date, fiscal_period: existing?.fiscal_period || record.quarter,
        release_date_review_pending: Boolean(record.release_date_review_pending),
        status: record.released ? 'reported' : officialDate ? 'confirmed' : existing?.status || 'estimated',
        date_confidence: record.released ? 'reported' : officialDate ? 'confirmed' : existing?.date_confidence || 'estimated',
        preview: existing?.preview || empty, aftercheck: existing?.aftercheck || empty, source};
      for (let i = formal.length - 1; i >= 0; i--) {
        if (sameQuarterEvent(formal[i], record)) formal.splice(i, 1);
      }
      formal.push(replacement);
      if (selected && sameQuarterEvent(selected, record)) {
        selected = replacement;
        selectedDate = replacement.date;
      }
    }
  }
  syncLibraryCalendar();

  const previousSelectCompany = selectCompany;
  selectCompany = function selectLibraryCompany(ticker) {
    previousSelectCompany(ticker);
    const info = coverage.get(ticker);
    if (info) {
      const labels = {diagnostic_draft: 'HTML 诊断草稿', periods_2021_onward_present: '已有 2021 年起期间数据',
        legacy_html_verified_current: 'HTML 人工核验',
        html_exists_but_history_incomplete: 'HTML 历史数据待补', html_missing: 'HTML 待制作'};
      const note = document.createElement('div');
      note.className = 'library-coverage';
      note.textContent = info.status === 'legacy_html_verified_current'
        ? `${labels[info.status]}至 ${info.last_period || '最新季度'}。`
        : `${labels[info.status] || 'HTML 状态待核'} · 已录入 ${info.sourced_revenue_quarters || 0} 季集团营收原始值；分部和图表仍以页面标注为准。`;
      document.getElementById('companyReport').appendChild(note);
    }
    const update = updates.get(ticker);
    if (update?.status === 'needs_source_mapping') {
      const note = document.createElement('div');
      note.className = 'library-coverage library-pending';
      note.textContent = `新增 ${update.pending_packets.length} 季官方资料尚待映射至分部图表；现有 HTML 保留原版本。`;
      document.getElementById('companyReport').appendChild(note);
    }
    const candidate = companyEntries.get(ticker)?.candidate_path;
    if (candidate) {
      const link = document.createElement('a');
      link.href = `./${encodeURI(candidate)}`;
      link.target = '_blank';
      link.rel = 'noopener';
      link.className = 'library-candidate';
      link.textContent = '查看官方资料自动更新草稿 ↗';
      document.getElementById('companyReport').appendChild(link);
    }
    if (!REPORT_META[ticker]) {
      document.getElementById('companyReport').insertAdjacentHTML('beforeend',
        ` <a href="https://github.com/zanehuang666/mag7-earnings-database/tree/main/database/${encodeURIComponent(ticker)}" target="_blank" rel="noopener">GitHub 公司文件夹 ↗</a>`);
    }
  };

  const previousRenderCalendar = renderCalendar;
  renderCalendar = function renderLibraryCalendar() {
    previousRenderCalendar();
    for (const button of document.querySelectorAll('.earnings')) {
      const event = DATA.calendar.formal.events.find(row => row.id === button.dataset.id);
      if (event?.release_date_review_pending) {
        button.textContent = `${event.ticker} · 已发布·日期待核`;
        button.classList.add('date-pending');
      }
    }
  };

  const previousRenderPanel = renderPanel;
  renderPanel = function renderLibraryPanel() {
    previousRenderPanel();
    if (mode !== 'formal' || !selected) return;
    const record = QUARTER_RESEARCH[selected.id];
    if (!record) return;
    if (record.release_date_review_pending) {
      document.getElementById('eventDate').textContent = `${selected.date} · 已发布·日期待核`;
    }
    const stage = kind === 'aftercheck' ? 'analysis' : 'preview';
    const item = record.stages[stage];
    if (item?.path) {
      document.getElementById('verdict').textContent = item.summary || '已保存 Markdown 研究稿';
    }
    const box = document.getElementById('quarterMarkdown');
    if (box && item?.versions?.length) {
      const links = item.versions.map(path => `<li><a href="./${encodeURI(path)}" download>${esc(path.split('/').pop())}</a></li>`).join('');
      box.insertAdjacentHTML('beforeend', `<details><summary>查看历史版本（${item.versions.length}）</summary><ul>${links}</ul></details>`);
    }
    if (record.date_basis !== 'calendar' && !['confirmed', 'reported'].includes(record.date_confidence)) {
      document.getElementById('researchMeta').textContent += ' · 日历日期待 IR 核对';
    }
  };

  const links = document.getElementById('databaseLinks');
  links.insertAdjacentHTML('beforeend',
    '<a href="./data/library_index.json" target="_blank">完整季度文件索引 ↗</a>' +
    '<a href="./data/html_coverage.json" target="_blank">HTML 历史覆盖状态 ↗</a>' +
    '<a href="./data/html_update_queue.json" target="_blank">HTML 更新队列 ↗</a>' +
    '<a href="https://github.com/zanehuang666/mag7-earnings-database/blob/main/HTML_AUTOMATION.md" target="_blank" rel="noopener">自动更新说明 ↗</a>' +
    '<a href="https://github.com/zanehuang666/mag7-earnings-database/blob/main/RESEARCH_EXPANSION_INDEX.md" target="_blank">GitHub 下载目录 ↗</a>');
  const previousCheckLatestData = checkLatestData;
  checkLatestData = async function checkLatestLibraryData() {
    const calendarState = rows => JSON.stringify(rows.map(row =>
      [row.ticker, row.quarter, row.date, row.released, row.date_confidence]).sort());
    const before = calendarState(library.events);
    await previousCheckLatestData();
    try {
      const response = await fetch(`./data/library_index.json?v=${Date.now()}`, {cache: 'no-store'});
      if (response.ok) library = await response.json();
    } catch (_) { /* Keep the last verified library when refresh is unavailable. */ }
    syncLibraryCalendar();
    renderCompanyButtons();
    renderCalendar();
    if (calendarState(library.events) !== before) {
      document.getElementById('syncResult').textContent = '季度日历的日期或发布状态已更新。';
    }
    if (selected && mode === 'formal') {
      kind = selected.status === 'reported' ? 'aftercheck' : 'preview';
      renderPanel();
    }
  };
  document.getElementById('checkUpdate').onclick = checkLatestData;
  renderCompanyButtons();
  renderCalendar();
})();
