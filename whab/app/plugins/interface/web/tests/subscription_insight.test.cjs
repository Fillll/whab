const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {resolve} = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = readFileSync(resolve(__dirname, '../src/whab_plugin_web/static/subscription-insight.js'), 'utf8')
  .replace(/^import .*$/gm, '').replace('export function ', 'function ');

function element(tag, text = '') {
  return {
    tag, textContent: text, dataset: {}, style: {}, children: [], listeners: {}, isConnected: true,
    append(...items) { this.children.push(...items); },
    replaceChildren(...items) { this.textContent = ''; this.children = items; },
    setAttribute(name, value) { this[name] = value; },
    removeAttribute(name) { delete this[name]; },
    addEventListener(name, handler) { this.listeners[name] = handler; },
  };
}

const data = {
  report: 'subscriptions', month: '2024-02', currency: 'USD', estimatedMonthly: 1000, actualMonth: 12000,
  months: ['2023-09', '2023-10', '2023-11', '2023-12', '2024-01', '2024-02']
    .map((month, i) => ({month, amount: [0, 3000, 0, 6000, 0, 12000][i]})),
  activePlans: 1, unknownPlans: 0, asOfDate: '2024-02-29',
};
function mount(api, extra = {}) {
  const context = {el:element, api, getContext:() => ({...data, workspace:'personal', apiPrefix:'/sample', ...extra}),
    pageUrl:({month}) => 'subscriptions/' + month, money:value => '$' + value / 100};
  vm.runInNewContext(source, context);
  return context;
}
const tick = () => new Promise(resolve => setImmediate(resolve));

test('the gallery loads only aggregate estimates and posted charges, rejecting stale or unrelated results', async () => {
  let answer;
  const calls = [];
  const view = mount((path, body) => { calls.push({path, body}); return new Promise(resolve => { answer = resolve; }); });
  const tile = element('div');
  const root = {querySelector:s => s === '[data-subscription-preview]' ? tile : null};
  view.initSubscriptionInsight(root);
  assert.equal(calls[0].path, '/plugin-settings/subscriptions');
  assert.equal(calls[0].body.action, 'insight');
  assert.equal(calls[0].body.preview, true);
  assert.equal(calls[0].body.currency, 'USD');
  answer({data});
  await tick();
  const [estimate, charged] = tile.children[0].children;
  assert.equal(estimate.children[1].children[0].textContent, '$10');
  assert.equal(charged.children[1].children[0].textContent, '$120');
  assert.equal(estimate.children[1].children[0].dataset.privateAmount, '');
  assert.equal(calls.length, 1);
  const trend = tile.children[1];
  assert.equal(trend.dataset.privateContent, 'Monthly chart hidden');
  assert.equal(trend.children[0].textContent, 'Posted charges · 6 months · USD');
  const rows = trend.children[1].children;
  assert.deepEqual(rows.map(row => row.children[0].textContent),
    ['Sep 2023', 'Oct 2023', 'Nov 2023', 'Dec 2023', 'Jan 2024', 'Feb 2024']);
  assert.deepEqual(rows.map(row => row.children[1].children[0].style.width), ['0%', '25%', '0%', '50%', '0%', '100%']);
  assert.deepEqual(rows.map(row => row.children[2].textContent), ['$0', '$30', '$0', '$60', '$0', '$120']);
  view.initSubscriptionInsight(root);
  answer({data:{...data, currency:'JPY'}});
  await tick();
  assert.match(tile.textContent, /unavailable/);
  view.initSubscriptionInsight(root);
  tile.isConnected = false;
  tile.textContent = 'Detached';
  answer({data});
  await tick();
  assert.equal(tile.textContent, 'Detached');
  assert.equal(view.metrics({...data, unknownPlans:1}, true).children[0].children[1].textContent, 'Unknown');
});

test('zero months remain readable and older plugins keep the original summary', async () => {
  const tile = element('div');
  const root = {querySelector:s => s === '[data-subscription-preview]' ? tile : null};
  const empty = {...data, activePlans:0, actualMonth:0, estimatedMonthly:0,
    months:data.months.map(({month}) => ({month, amount:0}))};
  const view = mount(async () => ({data:empty}));
  view.initSubscriptionInsight(root);
  await tick();
  const rows = tile.children[1].children[1].children;
  assert.equal(rows.length, 6);
  assert.ok(rows.every(row => row.children[1].children[0].style.width === '0%' && row.children[2].textContent === '$0'));
  delete empty.months;
  view.initSubscriptionInsight(root);
  await tick();
  assert.equal(tile.children.length, 1);
  assert.equal(tile.children[0].tag, 'dl');
});

test('history links use the selected month, with pointer, keyboard and privacy support', () => {
  const view = mount(), readout = element('span');
  const chart = view.historyChart({...data, months:[{month:'2024-01', amount:0}, {month:'2024-02', amount:12000}]}, readout);
  const [january, february] = chart.children;
  assert.equal(chart.dataset.privateContent, 'Monthly chart hidden');
  assert.equal(february['aria-current'], 'date');
  assert.equal(january.href, 'subscriptions/2024-01');
  assert.equal(january.dataset.privateAmountAttributes, 'aria-label');
  assert.equal(february.children[0].style.height, '100%');
  january.listeners.pointerenter();
  assert.equal(readout.children[1].textContent, '$0');
  february.listeners.focus();
  assert.equal(readout.children[1].textContent, '$120');
  assert.equal(readout.children[1].dataset.privateAmount, '');
});

test('Apply sends the checked labels, an explicit empty list selects none and Reset restores all', () => {
  const view = mount();
  const picker = element('details'), reset = element('button'), all = element('button'), form = element('form');
  const options = [];
  picker.dataset.monthlyFilter = 'payee';
  const empty = {before:label => options.push(label.children[0])};
  all.click = () => options.forEach(input => { input.checked = true; });
  picker.querySelector = s => s === '[data-monthly-filter-empty]' ? empty : all;
  picker.querySelectorAll = s => s === 'button' ? [all] : options;
  form.querySelectorAll = () => [picker];
  form.querySelector = () => reset;
  const applied = [];
  view.initMonthlyFilter = () => {};
  view.initFilters(form, {payee:['Fictional music', 'Studio']}, filters => applied.push(JSON.stringify(filters)));
  const submit = () => form.listeners.submit({preventDefault() {}});
  assert.equal(form.hidden, false);
  options[0].checked = false;
  submit();
  options[1].checked = false;
  submit();
  reset.listeners.click();
  assert.deepEqual(applied, ['{"payee":["Studio"]}', '{"payee":[]}', '{}']);
  assert.ok(options.every(input => input.checked));
});

test('household previews use the manual report and reject another budget response', async () => {
  const calls = [];
  const view = mount(async (path, body) => {
    calls.push([path, body]);
    return {budgetId: calls.length === 1 ? 'garden' : 'other', data};
  }, {household:true, budgetId:'garden'});
  const tile = element('div');
  const root = {querySelector:selector => selector === '[data-subscription-preview]' ? tile : null};
  view.initSubscriptionInsight(root);
  await tick();
  assert.equal(calls[0][0], '/subscriptions/insight');
  assert.deepEqual(Object.keys(calls[0][1]).sort(), ['currency','filters','month','preview']);
  assert.equal(tile.children[0].children[0].children[1].children[0].textContent, '$10');
  assert.equal(tile.children[1].children[1].children.length, 6);
  view.initSubscriptionInsight(root);
  await tick();
  assert.match(tile.textContent, /unavailable/);
});
