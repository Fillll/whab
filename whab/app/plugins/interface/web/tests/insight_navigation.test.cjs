/* Exercise real chunk boundaries without timers, storage or a network. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../src/whab_plugin_web/static/insight-navigation.js'), 'utf8');
const address = 'https://localhost/budgets/demo/insights/2026-10/usd';
const context = {budgetId: 'demo', workspace: 'demo', currency: 'USD', uiGeneration: 'one'};
const summary = {...context, month: '2026-10', digits: 2, spent: '123450', income: '-45', trend: [1, 0, -1, 0, 20, 10]};

function setup(planner, scope = context) {
  const link = {dataset: {previewReport: 'plugin:transaction-calendar'}};
  const payees = {dataset: {previewReport: 'payees'}};
  const cash = {dataset: {previewReport: 'plugin:cash-flow', previewCurrent:''}};
  const spent = {}, income = {}, period = {}, line = {setAttribute(k, v) {this[k] = v;}};
  const trend = {hidden: true, querySelector: () => line};
  const fields = {spent, income, period, trend};
  const view = {isConnected: false, remove() {this.isConnected = false;}, querySelectorAll: () => [link, payees, cash],
    querySelector: key => fields[key.slice(14, -1)]};
  const template = {content: {firstElementChild: {cloneNode: () => view}}};
  const current = {classList: {add() {}, remove() {}}, after() {view.isConnected = true;},
    querySelector: () => ({dataset: planner})};
  const runtime = {URL, TextDecoder, window: {scrollTo() {}},
    document: {querySelector: key => key.startsWith('template') ? template : null}};
  vm.runInNewContext(source.replaceAll('export ', ''), runtime);
  const preview = runtime.beginInsights(address, current, scope, '2026-10');
  let stream;
  const body = new ReadableStream({start(controller) {stream = controller;}});
  const response = new Response(body, {headers: {'X-WHAB-Insights-Stream': '1'}});
  const send = text => stream.enqueue(new TextEncoder().encode(text));
  return {view, spent, period, income, trend, line, link, payees, cash, preview, stream, response, send};
}

test('report targets, planner totals, scoped refresh and UTF-8 fragment are available in order', async () => {
  const state = setup({...context, month: '2026-10', insightPeriod: 'Oct', insightSpent: '$9', insightIncome: '$12'});
  const {preview, response, link, spent, period, trend, line, income, stream} = state;
  assert.equal(new URL(link.href).searchParams.get('insight_report'), 'plugin:transaction-calendar');
  assert.equal(new URL(state.payees.href).searchParams.get('payee_period'), 'current');
  assert.equal(new URL(state.payees.href).pathname, '/budgets/demo/insights/current-month/usd');
  assert.equal(new URL(state.cash.href).searchParams.get('overview_period'), 'current');
  assert.equal(new URL(state.cash.href).searchParams.get('insight_report'), 'plugin:cash-flow');
  assert.equal(spent.textContent, '$9');
  const pending = preview.read(response);
  state.send(JSON.stringify({...summary, spent:'4500', trend: undefined}) + '\n');
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(spent.textContent, '$45');
  assert.equal(trend.hidden, true);
  const header = JSON.stringify(summary);
  state.send(header.slice(0, 16));
  state.send(header.slice(16) + '\n');
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(period.textContent, 'October 2026 · USD');
  assert.equal(spent.textContent, '$1,235');
  assert.equal(income.textContent, '$0');
  assert.equal(trend.hidden, false);
  assert.equal(line.points.split(' ').length, 6);
  const bytes = new TextEncoder().encode('{"html":"<div>⟩</div>"}\n');
  stream.enqueue(bytes.slice(0, 15));
  stream.enqueue(bytes.slice(15));
  stream.close();
  assert.equal(await pending, '<div>⟩</div>');
  assert.equal(response.body.locked, false);
  preview.dispose();
  assert.equal(state.view.isConnected, false);
});

test('foreign or invalid totals cannot populate the preview', async () => {
  for (const mismatch of [{budgetId:'other'}, {workspace:'personal'}, {month:'2026-09'},
    {uiGeneration:'old'}, {currency:'JPY'}, {digits:-1}]) {
    const state = setup({...context, month:'2026-08', insightPeriod:'Aug', insightSpent:'$123'});
    const pending = state.preview.read(state.response);
    state.send(JSON.stringify({...summary, ...mismatch}) + '\n{"html":"page"}');
    state.stream.close();
    await assert.rejects(pending, /context changed/);
    assert.equal(state.spent.textContent, undefined);
    assert.equal(state.trend.hidden, true);
  }
});

test('plain HTML fallback and cancellation do not mutate a disposed preview', async () => {
  const state = setup();
  assert.equal(await state.preview.read(new Response('old host')), 'old host');
  const pending = state.preview.read(state.response);
  state.preview.dispose();
  state.send(JSON.stringify(summary) + '\n{"html":"page"}');
  state.stream.close();
  assert.equal(await pending, 'page');
  assert.equal(state.spent.textContent, undefined);
});

test('a truncated response rejects instead of mounting partial markup', async () => {
  const state = setup();
  const pending = state.preview.read(state.response);
  state.send(JSON.stringify(summary) + '\n{}');
  state.stream.close();
  await assert.rejects(pending, /Incomplete/);
});
