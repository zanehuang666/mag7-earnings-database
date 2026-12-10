const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '..', 'library.js'), 'utf8');
const oracleSource = 'https://investor.oracle.com/earnings-date';
const baseEvents = () => [
  {id: 'orcl-2026-09-10', ticker: 'ORCL', company: 'Oracle', date: '2026-09-10', status: 'reported'},
  {id: 'orcl-2026-12-09', ticker: 'ORCL', company: 'Oracle', date: '2026-12-09', status: 'reported'},
  {id: 'msft-2026-01-27', ticker: 'MSFT', company: 'Microsoft', date: '2026-01-27', status: 'reported'},
];
const newData = () => ({companies: [{ticker: 'MSFT', company: 'Microsoft'}],
  calendar: {formal: {events: baseEvents()}}});
const oracle = (date, released) => ({id: `orcl-${date}`, ticker: 'ORCL', company: 'Oracle',
  quarter: '2026Q4', date, released, date_confidence: released ? 'reported' : 'confirmed',
  date_source: oracleSource, stages: {preview: {}, analysis: {}}});
let library = {companies: [{ticker: 'ORCL', company: 'Oracle'}], events: [
  oracle('2026-12-14', false),
  {id: 'msft-2026-01-27', ticker: 'MSFT', company: 'Microsoft', quarter: '2026Q1',
    date: '2026-01-27', released: false, stages: {preview: {}, analysis: {}}},
]};
const element = {insertAdjacentHTML() {}, appendChild() {}, onclick: null};
let calendarButtons = [];
const context = {
  DATA: newData(), customTickers: ['ORCL'], customEvents: [
    {id: 'custom-orcl-2026-12-14', ticker: 'ORCL', date: '2026-12-14', status: 'estimated'}],
  customCompanies: [{ticker: 'ORCL'}], customCache: {ORCL: {date: '2026-12-09'}},
  FIRST_TIER_RESEARCH: new Set(), REPORT_META: {}, QUARTER_RESEARCH: {},
  selected: null, selectedDate: null, mode: 'formal', kind: 'preview',
  document: {getElementById: () => element,
    querySelectorAll: selector => selector === '.earnings' ? calendarButtons : []},
  fetch: async url => ({ok: true, json: async () => url.includes('library_index') ? library : {companies: []}}),
  rebuildCustom: () => {context.customEvents = []; context.customCompanies = [];},
  selectCompany() {}, renderPanel() {}, renderCompanyButtons() {}, renderCalendar() {
    calendarButtons = context.DATA.calendar.formal.events.map(event => ({dataset: {id: event.id},
      textContent: '', classList: {add(value) {this[value] = true;}}}));
  },
  checkLatestData: async () => {context.DATA = newData();},
  setTimeout,
};

(async () => {
  vm.runInNewContext(source, context, {filename: 'library.js'});
  await new Promise(resolve => setTimeout(resolve, 20));
  let events = context.DATA.calendar.formal.events;
  assert.equal(events.filter(event => event.ticker === 'ORCL' && event.date >= '2026-12-01').length, 1);
  assert.equal(events.find(event => event.id === 'orcl-2026-12-14').status, 'confirmed');
  assert.equal(context.customTickers.length, 0);
  assert.equal(context.customEvents.length, 0);
  assert.equal(events.find(event => event.id === 'msft-2026-01-27').status, 'reported');

  library = {...library, events: [oracle('2026-12-15', true), library.events[1]]};
  await context.checkLatestData();
  events = context.DATA.calendar.formal.events;
  assert.equal(events.filter(event => event.ticker === 'ORCL' && event.date >= '2026-12-01').length, 1);
  assert.equal(events.find(event => event.id === 'orcl-2026-12-15').status, 'reported');
  assert.equal(events.find(event => event.id === 'orcl-2026-12-15').source.url, oracleSource);
  assert.equal(events.some(event => event.id === 'orcl-2026-12-09'), false);
  assert.equal(events.find(event => event.id === 'msft-2026-01-27').status, 'reported');
  assert.match(element.textContent, /日期或发布状态已更新/);
  library = {...library, events: [{...oracle('2026-12-15', true), release_date_review_pending: true},
    library.events[1]]};
  await context.checkLatestData();
  const pendingButton = calendarButtons.find(button => button.dataset.id === 'orcl-2026-12-15');
  assert.match(pendingButton.textContent, /已发布·日期待核/);
  assert.equal(pendingButton.classList['date-pending'], true);
  console.log('calendar reconciliation passed');
})().catch(error => {console.error(error); process.exitCode = 1;});
